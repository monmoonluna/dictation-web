"""Tests for Issue #49 runtime SSRF guard (connection IP pinning + redirect checks)."""

from __future__ import annotations

import asyncio
import base64
import socket
from urllib.parse import urlsplit

import pytest

from app.domain.exceptions import InvalidMediaError
from app.infrastructure.adapters.caption_adapter import CaptionAdapter
from app.infrastructure.adapters.sources.youtube_source import extract_youtube_video_id
from app.infrastructure.adapters.ssrf_guard import SafeEgressProxy
from app.infrastructure.adapters.ytdlp_adapter import YtDlpAdapter


def _proxy_auth_header(proxy_url: str) -> str:
    parsed = urlsplit(proxy_url)
    raw = f"{parsed.username}:{parsed.password}".encode()
    return f"Basic {base64.b64encode(raw).decode('ascii')}"


async def _send_raw_proxy_request(proxy_url: str, raw_request: bytes) -> bytes:
    parsed = urlsplit(proxy_url)
    assert parsed.hostname is not None
    assert parsed.port is not None
    reader, writer = await asyncio.open_connection(parsed.hostname, parsed.port)
    try:
        writer.write(raw_request)
        await writer.drain()
        return await asyncio.wait_for(reader.read(65536), timeout=5.0)
    finally:
        writer.close()
        await writer.wait_closed()


async def _start_http_server(
    handler: asyncio.StreamReaderProtocol | object,
) -> tuple[asyncio.Server, int]:
    server = await asyncio.start_server(handler, "127.0.0.1", 0)  # type: ignore[arg-type]
    sock = server.sockets[0]
    return server, sock.getsockname()[1]


async def test_proxy_rejects_missing_or_invalid_proxy_auth() -> None:
    dialed: list[tuple[str, int]] = []

    async def fake_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        dialed.append((ip, port))
        raise AssertionError("dial must not be called for unauthorized proxy clients")

    async with SafeEgressProxy(dial=fake_dial) as proxy:
        response = await _send_raw_proxy_request(
            proxy.proxy_url,
            b"CONNECT www.youtube.com:443 HTTP/1.1\r\nHost: www.youtube.com:443\r\n\r\n",
        )

    assert response.startswith(b"HTTP/1.1 407 ")
    assert dialed == []
    assert proxy.blocked_ssrf is False


@pytest.mark.parametrize(
    "target_host",
    [
        "127.0.0.1:80",
        "169.254.169.254:80",
        "10.0.0.1:443",
        "[::1]:443",
        "[::ffff:127.0.0.1]:443",
        "localhost:80",
        "metadata.internal:80",
        "redis:6379",
    ],
)
async def test_proxy_blocks_connect_to_internal_hosts_and_ips(target_host: str) -> None:
    dialed: list[tuple[str, int]] = []

    async def fake_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        dialed.append((ip, port))
        raise AssertionError("dial must not be called for blocked internal host")

    async with SafeEgressProxy(dial=fake_dial) as proxy:
        auth = _proxy_auth_header(proxy.proxy_url)
        raw = (
            f"CONNECT {target_host} HTTP/1.1\r\n"
            f"Host: {target_host}\r\n"
            f"Proxy-Authorization: {auth}\r\n\r\n"
        ).encode()
        response = await _send_raw_proxy_request(proxy.proxy_url, raw)

    assert response.startswith(b"HTTP/1.1 403 ")
    assert proxy.blocked_ssrf is True
    assert dialed == []


async def test_proxy_blocks_dns_rebinding_and_dual_record_internal_ip() -> None:
    dialed: list[tuple[str, int]] = []

    async def dual_record_resolver(host: str, port: int) -> list[str]:
        assert host == "dual.example.com"
        return ["93.184.216.34", "10.0.0.5"]

    async def fake_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        dialed.append((ip, port))
        raise AssertionError("dial must not be called when any resolved IP is non-public")

    async with SafeEgressProxy(resolve=dual_record_resolver, dial=fake_dial) as proxy:
        auth = _proxy_auth_header(proxy.proxy_url)
        raw = (
            "CONNECT dual.example.com:443 HTTP/1.1\r\n"
            "Host: dual.example.com:443\r\n"
            f"Proxy-Authorization: {auth}\r\n\r\n"
        ).encode()
        response = await _send_raw_proxy_request(proxy.proxy_url, raw)

    assert response.startswith(b"HTTP/1.1 403 ")
    assert proxy.blocked_ssrf is True
    assert dialed == []


async def test_proxy_dns_failure_returns_502_without_marking_ssrf() -> None:
    async def failing_resolver(host: str, port: int) -> list[str]:
        raise socket.gaierror("temporary failure in name resolution")

    async with SafeEgressProxy(resolve=failing_resolver) as proxy:
        auth = _proxy_auth_header(proxy.proxy_url)
        raw = (
            "CONNECT missing.example.com:443 HTTP/1.1\r\n"
            "Host: missing.example.com:443\r\n"
            f"Proxy-Authorization: {auth}\r\n\r\n"
        ).encode()
        response = await _send_raw_proxy_request(proxy.proxy_url, raw)

    assert response.startswith(b"HTTP/1.1 502 ")
    assert proxy.blocked_ssrf is False


async def test_proxy_pins_validated_public_ip_and_blocks_subsequent_dns_rebind() -> None:
    async def origin_handler(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server, origin_port = await _start_http_server(origin_handler)
    dialed_targets: list[tuple[str, int]] = []
    dns_calls = 0

    async def rebinding_resolver(host: str, port: int) -> list[str]:
        nonlocal dns_calls
        dns_calls += 1
        if dns_calls == 1:
            return ["93.184.216.34"]
        return ["127.0.0.1"]

    async def pinned_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        dialed_targets.append((ip, port))
        assert ip == "93.184.216.34"
        return await asyncio.open_connection("127.0.0.1", origin_port)

    try:
        async with SafeEgressProxy(resolve=rebinding_resolver, dial=pinned_dial) as proxy:
            auth = _proxy_auth_header(proxy.proxy_url)
            req = (
                "GET http://rebind.example.com/media.mp3 HTTP/1.1\r\n"
                "Host: rebind.example.com\r\n"
                f"Proxy-Authorization: {auth}\r\n"
                "Connection: close\r\n\r\n"
            ).encode()

            first_resp = await _send_raw_proxy_request(proxy.proxy_url, req)
            assert first_resp.startswith(b"HTTP/1.1 200 OK")
            assert first_resp.endswith(b"\r\n\r\nok")
            assert dialed_targets == [("93.184.216.34", 80)]
            assert proxy.blocked_ssrf is False

            second_resp = await _send_raw_proxy_request(proxy.proxy_url, req)
            assert second_resp.startswith(b"HTTP/1.1 403 ")
            assert proxy.blocked_ssrf is True
            assert len(dialed_targets) == 1
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.parametrize(
    "redirect_location",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/internal",
        "http://internal-target.example.com/secret",
        "file:///etc/passwd",
        "http://user:pass@public.example.com/secret",
    ],
)
async def test_proxy_blocks_http_redirect_to_internal_or_disallowed_target(
    redirect_location: str,
) -> None:
    async def redirecting_origin(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        await reader.readuntil(b"\r\n\r\n")
        payload = (
            "HTTP/1.1 302 Found\r\n"
            f"Location: {redirect_location}\r\n"
            "Content-Length: 0\r\n"
            "Connection: close\r\n\r\n"
        ).encode()
        writer.write(payload)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server, origin_port = await _start_http_server(redirecting_origin)

    async def resolver(host: str, port: int) -> list[str]:
        if host == "public.example.com":
            return ["93.184.216.34"]
        if host == "internal-target.example.com":
            return ["10.20.30.40"]
        raise AssertionError(f"Unexpected host lookup: {host}")

    async def pinned_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        assert ip == "93.184.216.34"
        return await asyncio.open_connection("127.0.0.1", origin_port)

    try:
        async with SafeEgressProxy(resolve=resolver, dial=pinned_dial) as proxy:
            auth = _proxy_auth_header(proxy.proxy_url)
            req = (
                "GET http://public.example.com/watch HTTP/1.1\r\n"
                "Host: public.example.com\r\n"
                f"Proxy-Authorization: {auth}\r\n"
                "Connection: close\r\n\r\n"
            ).encode()
            resp = await _send_raw_proxy_request(proxy.proxy_url, req)

        assert resp.startswith(b"HTTP/1.1 403 ")
        assert proxy.blocked_ssrf is True
    finally:
        server.close()
        await server.wait_closed()


async def test_proxy_allows_connect_tunnel_to_validated_public_ip() -> None:
    async def echo_server(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        data = await reader.read(1024)
        writer.write(b"ECHO:" + data)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server, echo_port = await _start_http_server(echo_server)
    dialed: list[tuple[str, int]] = []

    async def resolver(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    async def pinned_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        dialed.append((ip, port))
        return await asyncio.open_connection("127.0.0.1", echo_port)

    try:
        async with SafeEgressProxy(resolve=resolver, dial=pinned_dial) as proxy:
            parsed = urlsplit(proxy.proxy_url)
            assert parsed.hostname is not None and parsed.port is not None
            auth = _proxy_auth_header(proxy.proxy_url)
            reader, writer = await asyncio.open_connection(parsed.hostname, parsed.port)
            try:
                writer.write(
                    (
                        "CONNECT www.youtube.com:443 HTTP/1.1\r\n"
                        "Host: www.youtube.com:443\r\n"
                        f"Proxy-Authorization: {auth}\r\n\r\n"
                    ).encode()
                )
                await writer.drain()
                header = await reader.readuntil(b"\r\n\r\n")
                assert header.startswith(b"HTTP/1.1 200 ")
                writer.write(b"hello-tunnel")
                await writer.drain()
                tunnel_reply = await asyncio.wait_for(reader.read(1024), timeout=5.0)
                assert tunnel_reply == b"ECHO:hello-tunnel"
            finally:
                writer.close()
                await writer.wait_closed()
        assert dialed == [("93.184.216.34", 443)]
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://user:pass@www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com\\evil.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ\r\nX-Injected: 1",
    ],
)
def test_extract_youtube_video_id_reuses_media_source_guard_rules(bad_url: str) -> None:
    with pytest.raises(InvalidMediaError):
        extract_youtube_video_id(bad_url)


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/watch?v=dQw4w9WgXcQ",
        "http://localhost/watch?v=dQw4w9WgXcQ",
        "file:///etc/passwd",
        "https://user:pass@www.youtube.com/watch?v=dQw4w9WgXcQ",
    ],
)
async def test_ytdlp_and_caption_adapters_reject_disallowed_urls_before_exec(
    monkeypatch: pytest.MonkeyPatch,
    bad_url: str,
) -> None:
    async def forbidden_exec(*args: str, **kwargs: object) -> object:
        raise AssertionError("subprocess must not run for disallowed URLs")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", forbidden_exec)

    ytdlp = YtDlpAdapter(max_retries=0, base_backoff_seconds=0.0)
    captions = CaptionAdapter(max_retries=0, base_backoff_seconds=0.0)

    with pytest.raises(InvalidMediaError):
        await ytdlp.fetch_metadata(bad_url)
    with pytest.raises(InvalidMediaError):
        await ytdlp.download_audio(bad_url)
    with pytest.raises(InvalidMediaError):
        await captions.fetch_captions(bad_url)


async def test_ytdlp_adapter_wires_safe_proxy_and_aborts_without_retry_on_ssrf_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    seen_args: list[tuple[str, ...]] = []
    seen_envs: list[dict[str, str] | None] = []

    class _Proc:
        def __init__(self, proxy_url: str) -> None:
            self.returncode = 1
            self._proxy_url = proxy_url

        async def communicate(self) -> tuple[bytes, bytes]:
            auth = _proxy_auth_header(self._proxy_url)
            resp = await _send_raw_proxy_request(
                self._proxy_url,
                (
                    "CONNECT 169.254.169.254:443 HTTP/1.1\r\n"
                    "Host: 169.254.169.254:443\r\n"
                    f"Proxy-Authorization: {auth}\r\n\r\n"
                ).encode(),
            )
            assert resp.startswith(b"HTTP/1.1 403 ")
            return b"", b"ERROR: ProxyError 403 Forbidden"

        def kill(self) -> None:
            pass

    async def fake_exec(*args: str, **kwargs: object) -> _Proc:
        nonlocal calls
        calls += 1
        seen_args.append(args)
        env = kwargs.get("env")
        seen_envs.append(env if isinstance(env, dict) else None)
        proxy_idx = args.index("--proxy") + 1
        return _Proc(args[proxy_idx])

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = YtDlpAdapter(max_retries=2, base_backoff_seconds=0.0)
    with pytest.raises(InvalidMediaError, match="not allowed"):
        await adapter.fetch_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert calls == 1
    assert "--proto" not in seen_args[0]
    assert "--no-config" in seen_args[0]
    assert "--use-extractors" in seen_args[0]
    assert "--downloader" in seen_args[0]
    assert seen_envs[0] is not None
    assert "HTTP_PROXY" not in seen_envs[0]
    assert "HTTPS_PROXY" not in seen_envs[0]
    assert "NO_PROXY" not in seen_envs[0]


async def test_caption_adapter_wires_safe_proxy_and_aborts_without_fallback_on_ssrf_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    class _Proc:
        def __init__(self, proxy_url: str) -> None:
            self.returncode = 1
            self._proxy_url = proxy_url

        async def communicate(self) -> tuple[bytes, bytes]:
            auth = _proxy_auth_header(self._proxy_url)
            resp = await _send_raw_proxy_request(
                self._proxy_url,
                (
                    "CONNECT 127.0.0.1:443 HTTP/1.1\r\n"
                    "Host: 127.0.0.1:443\r\n"
                    f"Proxy-Authorization: {auth}\r\n\r\n"
                ).encode(),
            )
            assert resp.startswith(b"HTTP/1.1 403 ")
            return b"", b"ERROR: ProxyError 403 Forbidden"

        def kill(self) -> None:
            pass

    async def fake_exec(*args: str, **kwargs: object) -> _Proc:
        nonlocal calls
        calls += 1
        proxy_idx = args.index("--proxy") + 1
        return _Proc(args[proxy_idx])

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = CaptionAdapter(include_auto_captions=True, max_retries=2, base_backoff_seconds=0.0)
    with pytest.raises(InvalidMediaError, match="not allowed"):
        await adapter.fetch_captions("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert calls == 1


@pytest.mark.parametrize(
    "bad_connect_target",
    [
        "www.youtube.com/evil:443",
        "user@www.youtube.com:443",
        "www.youtube.com?foo=1:443",
        "www.youtube.com:0",
        "93.184.216.34:22",
    ],
)
async def test_proxy_rejects_malformed_connect_authority_and_disallowed_ports(
    bad_connect_target: str,
) -> None:
    dialed: list[tuple[str, int]] = []

    async def fake_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        dialed.append((ip, port))
        raise AssertionError("dial must not be called")

    async with SafeEgressProxy(dial=fake_dial) as proxy:
        auth = _proxy_auth_header(proxy.proxy_url)
        raw = (
            f"CONNECT {bad_connect_target} HTTP/1.1\r\n"
            f"Host: {bad_connect_target}\r\n"
            f"Proxy-Authorization: {auth}\r\n\r\n"
        ).encode()
        resp = await _send_raw_proxy_request(proxy.proxy_url, raw)

    assert resp.startswith(b"HTTP/1.1 403 ")
    assert proxy.blocked_ssrf is True
    assert dialed == []


@pytest.mark.parametrize(
    "bad_http_target",
    [
        "http://93.184.216.34:0/watch",
        "https://93.184.216.34/watch",
        "http://93.184.216.34:8080/watch",
    ],
)
async def test_proxy_rejects_port_zero_https_over_plain_http_and_nonstandard_ports(
    bad_http_target: str,
) -> None:
    dialed: list[tuple[str, int]] = []

    async def fake_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        dialed.append((ip, port))
        raise AssertionError("dial must not be called")

    async with SafeEgressProxy(dial=fake_dial) as proxy:
        auth = _proxy_auth_header(proxy.proxy_url)
        raw = (
            f"GET {bad_http_target} HTTP/1.1\r\n"
            "Host: 93.184.216.34\r\n"
            f"Proxy-Authorization: {auth}\r\n"
            "Connection: close\r\n\r\n"
        ).encode()
        resp = await _send_raw_proxy_request(proxy.proxy_url, raw)

    assert resp.startswith(b"HTTP/1.1 403 ")
    assert proxy.blocked_ssrf is True
    assert dialed == []


async def test_proxy_handles_oversized_header_line_without_unhandled_error() -> None:
    async with SafeEgressProxy() as proxy:
        auth = _proxy_auth_header(proxy.proxy_url)
        huge_header = "X-Pad: " + ("a" * 70_000)
        raw = (
            "GET http://93.184.216.34/ HTTP/1.1\r\n"
            f"Proxy-Authorization: {auth}\r\n"
            f"{huge_header}\r\n\r\n"
        ).encode()
        resp = await _send_raw_proxy_request(proxy.proxy_url, raw)

    assert resp == b"" or resp.startswith(b"HTTP/1.1 431 ") or resp.startswith(b"HTTP/1.1 400 ")


@pytest.mark.parametrize(
    "raw_response",
    [
        (
            b"HTTP/1.1 100 Continue\r\n\r\n"
            b"HTTP/1.1 302 Found\r\n"
            b"Location: https://public.example.com/ok\r\n"
            b"Location: http://169.254.169.254/latest/meta-data/\r\n"
            b"Content-Length: 0\r\nConnection: close\r\n\r\n"
        ),
        (
            b"HTTP/1.1 302 Found\r\n"
            b"Location: //169.254.169.254/latest/meta-data/\r\n"
            b"Content-Length: 0\r\nConnection: close\r\n\r\n"
        ),
    ],
)
async def test_proxy_blocks_multi_location_and_scheme_relative_redirects_after_1xx(
    raw_response: bytes,
) -> None:
    async def origin(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(raw_response)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server, origin_port = await _start_http_server(origin)

    async def resolver(host: str, port: int) -> list[str]:
        if host == "public.example.com":
            return ["93.184.216.34"]
        raise AssertionError(f"Unexpected host lookup: {host}")

    async def pinned_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        assert ip == "93.184.216.34"
        return await asyncio.open_connection("127.0.0.1", origin_port)

    try:
        async with SafeEgressProxy(resolve=resolver, dial=pinned_dial) as proxy:
            auth = _proxy_auth_header(proxy.proxy_url)
            req = (
                "GET http://public.example.com/start HTTP/1.1\r\n"
                "Host: public.example.com\r\n"
                f"Proxy-Authorization: {auth}\r\n"
                "Connection: close\r\n\r\n"
            ).encode()
            resp = await _send_raw_proxy_request(proxy.proxy_url, req)

        assert resp.startswith(b"HTTP/1.1 403 ")
        assert proxy.blocked_ssrf is True
    finally:
        server.close()
        await server.wait_closed()


async def test_proxy_returns_407_for_non_ascii_proxy_authorization_header() -> None:
    dialed: list[tuple[str, int]] = []

    async def fake_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        dialed.append((ip, port))
        raise AssertionError("dial must not be called for unauthorized non-ASCII auth header")

    async with SafeEgressProxy(dial=fake_dial) as proxy:
        raw = (
            b"CONNECT www.youtube.com:443 HTTP/1.1\r\n"
            b"Host: www.youtube.com:443\r\n"
            b"Proxy-Authorization: Basic \xe9\xff\x80\r\n\r\n"
        )
        response = await _send_raw_proxy_request(proxy.proxy_url, raw)

    assert response.startswith(b"HTTP/1.1 407 ")
    assert proxy.blocked_ssrf is False
    assert dialed == []


async def test_proxy_connect_tunnel_survives_one_way_transfer_longer_than_io_timeout() -> None:
    premature_eof = False

    async def streaming_origin(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        nonlocal premature_eof
        trigger = await reader.readexactly(2)
        assert trigger == b"GO"

        async def watch_for_eof() -> None:
            nonlocal premature_eof
            data = await reader.read(16)
            if data == b"":
                premature_eof = True

        eof_watcher = asyncio.create_task(watch_for_eof())
        try:
            for idx in range(6):
                await asyncio.sleep(0.06)
                assert not premature_eof, f"origin received premature EOF before chunk {idx}"
                writer.write(f"chunk-{idx}|".encode())
                await writer.drain()
            writer.write_eof()
        finally:
            eof_watcher.cancel()
            await asyncio.gather(eof_watcher, return_exceptions=True)
            writer.close()
            await writer.wait_closed()

    server, origin_port = await _start_http_server(streaming_origin)

    async def resolver(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    async def pinned_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return await asyncio.open_connection("127.0.0.1", origin_port)

    try:
        # Total one-way transfer is ~0.36s (> 2x io_timeout_seconds=0.15s) while client sends nothing.
        async with SafeEgressProxy(
            resolve=resolver,
            dial=pinned_dial,
            io_timeout_seconds=0.15,
        ) as proxy:
            parsed = urlsplit(proxy.proxy_url)
            assert parsed.hostname is not None and parsed.port is not None
            auth = _proxy_auth_header(proxy.proxy_url)
            reader, writer = await asyncio.open_connection(parsed.hostname, parsed.port)
            try:
                writer.write(
                    (
                        "CONNECT www.youtube.com:443 HTTP/1.1\r\n"
                        "Host: www.youtube.com:443\r\n"
                        f"Proxy-Authorization: {auth}\r\n\r\n"
                    ).encode()
                )
                await writer.drain()
                header = await reader.readuntil(b"\r\n\r\n")
                assert header.startswith(b"HTTP/1.1 200 ")

                writer.write(b"GO")
                await writer.drain()

                received = await asyncio.wait_for(reader.read(), timeout=2.0)
                assert received == b"chunk-0|chunk-1|chunk-2|chunk-3|chunk-4|chunk-5|"
            finally:
                writer.close()
                await writer.wait_closed()
        assert premature_eof is False
    finally:
        server.close()
        await server.wait_closed()


async def test_pipe_stream_does_not_send_write_eof_on_timeout() -> None:
    from app.infrastructure.adapters.ssrf_guard import _pipe_stream

    class _HangingReader:
        async def read(self, _n: int) -> bytes:
            await asyncio.sleep(5.0)
            return b""

    class _SpyWriter:
        def __init__(self) -> None:
            self.eof_sent = False

        def write(self, _data: bytes) -> None:
            pass

        async def drain(self) -> None:
            pass

        def can_write_eof(self) -> bool:
            return True

        def write_eof(self) -> None:
            self.eof_sent = True

    writer = _SpyWriter()
    result = await _pipe_stream(_HangingReader(), writer, idle_timeout=0.05)  # type: ignore[arg-type]
    assert result is False
    assert writer.eof_sent is False


async def test_relay_tunnel_aborts_immediately_when_upstream_resets_mid_transfer() -> None:
    import time

    from app.infrastructure.adapters.ssrf_guard import _relay_tunnel

    class _IdleClientReader:
        async def read(self, _n: int) -> bytes:
            await asyncio.sleep(10.0)
            return b""

    class _ResettingUpstreamReader:
        def __init__(self) -> None:
            self._calls = 0

        async def read(self, _n: int) -> bytes:
            self._calls += 1
            if self._calls == 1:
                return b"partial-data"
            raise ConnectionResetError("upstream reset mid-stream")

    class _SpyWriter:
        def __init__(self) -> None:
            self.chunks: list[bytes] = []
            self.eof_sent = False

        def write(self, data: bytes) -> None:
            self.chunks.append(data)

        async def drain(self) -> None:
            pass

        def can_write_eof(self) -> bool:
            return True

        def write_eof(self) -> None:
            self.eof_sent = True

    client_writer = _SpyWriter()
    up_writer = _SpyWriter()

    started = time.monotonic()
    await asyncio.wait_for(
        _relay_tunnel(
            _IdleClientReader(),  # type: ignore[arg-type]
            client_writer,  # type: ignore[arg-type]
            _ResettingUpstreamReader(),  # type: ignore[arg-type]
            up_writer,  # type: ignore[arg-type]
            idle_timeout=5.0,
        ),
        timeout=1.0,
    )
    elapsed = time.monotonic() - started

    assert elapsed < 0.5
    assert client_writer.chunks == [b"partial-data"]
    assert client_writer.eof_sent is False
    assert up_writer.eof_sent is False
