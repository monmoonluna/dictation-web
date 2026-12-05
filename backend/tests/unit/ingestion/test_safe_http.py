"""Unit and integration tests for SSRF-guarded SafeHttpFetcher."""

from __future__ import annotations

import asyncio
import gzip
import zlib

import pytest

from app.domain.exceptions import (
    InvalidMediaError,
    MediaDownloadError,
    MediaTooLargeError,
)
from app.infrastructure.adapters._safe_http import (
    SafeHttpFetcher,
    validate_egress_url,
)

PUBLIC_IP = "93.184.216.34"


async def _start_local_server(
    handler: object,
) -> tuple[asyncio.Server, int]:
    server = await asyncio.start_server(handler, "127.0.0.1", 0)  # type: ignore[arg-type]
    sock = server.sockets[0]
    return server, int(sock.getsockname()[1])


def _make_local_fetcher(
    server_port: int,
    *,
    resolved_ips: dict[str, list[str]] | None = None,
    timeout_seconds: float = 5.0,
    io_timeout_seconds: float = 5.0,
    max_redirects: int = 5,
    dial_log: list[tuple[str, int]] | None = None,
) -> SafeHttpFetcher:
    """Route validated public IPs to the local test HTTP server through real SafeEgressProxy."""
    ip_map = resolved_ips or {}

    async def fake_resolve(host: str, _port: int) -> list[str]:
        return ip_map.get(host, [PUBLIC_IP])

    async def fake_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        if dial_log is not None:
            dial_log.append((ip, port))
        return await asyncio.open_connection("127.0.0.1", server_port)

    return SafeHttpFetcher(
        timeout_seconds=timeout_seconds,
        io_timeout_seconds=io_timeout_seconds,
        max_redirects=max_redirects,
        resolve=fake_resolve,
        dial=fake_dial,
    )


async def _read_request_line_and_headers(
    reader: asyncio.StreamReader,
) -> tuple[str, str, dict[str, str]]:
    raw = await reader.readuntil(b"\r\n\r\n")
    lines = raw.decode("iso-8859-1").split("\r\n")
    method, path, _ = lines[0].split(" ", 2)
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return method, path, headers


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "file:///etc/passwd",
        "ftp://feeds.example.com/show.xml",
        "http://127.0.0.1/show.xml",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/ep1.mp3",
        "http://[::1]/ep1.mp3",
        "http://[::ffff:127.0.0.1]/ep1.mp3",
        "http://localhost/show.xml",
        "http://service.internal/show.xml",
        "http://user:pass@feeds.example.com/show.xml",
        "http://feeds.example.com:8080/show.xml",
        "https://feeds.example.com:8443/show.xml",
    ],
)
def test_validate_egress_url_rejects_disallowed_urls_and_ports(bad_url: str) -> None:
    with pytest.raises(InvalidMediaError):
        validate_egress_url(bad_url)


@pytest.mark.parametrize(
    "good_url",
    [
        "http://feeds.example.com/show.xml",
        "https://feeds.example.com/show.xml",
        "http://feeds.example.com:80/show.xml",
        "https://feeds.example.com:443/show.xml",
    ],
)
def test_validate_egress_url_accepts_public_http_https(good_url: str) -> None:
    assert validate_egress_url(f"  {good_url}  ") == good_url


async def test_fetcher_follows_relative_redirect_and_blocks_ssrf_redirects() -> None:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _method, path, _headers = await _read_request_line_and_headers(reader)
            if path == "/start":
                resp = b"HTTP/1.1 302 Found\r\nLocation: /v2/audio.mp3\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            elif path == "/v2/audio.mp3":
                body = b"ID3hello-world"
                resp = (
                    f"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
                ).encode("ascii") + body
            elif path == "/redir-internal":
                resp = b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/secret\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            elif path == "/redir-proto-rel":
                resp = b"HTTP/1.1 302 Found\r\nLocation: //127.0.0.1/secret\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            elif path == "/redir-no-location":
                resp = b"HTTP/1.1 302 Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            elif path == "/loop":
                resp = b"HTTP/1.1 302 Found\r\nLocation: /loop\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            else:
                resp = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            writer.write(resp)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server, port = await _start_local_server(handle)
    try:
        fetcher = _make_local_fetcher(port, max_redirects=2)

        res = await fetcher.get_bytes("http://feeds.example.com/start", max_bytes=1024)
        assert res.url == "http://feeds.example.com/v2/audio.mp3"
        assert res.body == b"ID3hello-world"
        assert res.truncated is False

        with pytest.raises(InvalidMediaError, match="The media URL is not allowed"):
            await fetcher.get_bytes("http://feeds.example.com/redir-internal", max_bytes=1024)

        with pytest.raises(InvalidMediaError, match="The media URL is not allowed"):
            await fetcher.get_bytes("http://feeds.example.com/redir-proto-rel", max_bytes=1024)

        with pytest.raises(MediaDownloadError):
            await fetcher.get_bytes("http://feeds.example.com/redir-no-location", max_bytes=1024)

        with pytest.raises(InvalidMediaError, match="Too many redirects"):
            await fetcher.get_bytes("http://feeds.example.com/loop", max_bytes=1024)
    finally:
        server.close()
        await server.wait_closed()


async def test_fetcher_blocks_dns_rebinding_via_safe_egress_proxy() -> None:
    dial_log: list[tuple[str, int]] = []
    fetcher = _make_local_fetcher(
        server_port=1,
        resolved_ips={"rebind.example.com": ["10.0.0.5"]},
        dial_log=dial_log,
    )

    with pytest.raises(InvalidMediaError, match="The media URL is not allowed"):
        await fetcher.get_bytes("http://rebind.example.com/feed.xml", max_bytes=1024)

    assert dial_log == []


async def test_fetcher_enforces_size_limit_for_content_length_chunked_and_gzip_bomb() -> None:
    # Real gzip bomb: ~1 KiB compressed expands to 512 KiB of zeros
    bomb_raw = b"\x00" * (512 * 1024)
    bomb_gzip = gzip.compress(bomb_raw, compresslevel=9)
    assert len(bomb_gzip) < 2048

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _method, path, _headers = await _read_request_line_and_headers(reader)
            if path == "/huge-header":
                resp = b"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nContent-Length: 999999\r\nConnection: close\r\n\r\n"
                writer.write(resp)
            elif path == "/chunked-oversize":
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                )
                chunk = b"A" * 600
                writer.write(f"{len(chunk):x}\r\n".encode("ascii") + chunk + b"\r\n")
                writer.write(f"{len(chunk):x}\r\n".encode("ascii") + chunk + b"\r\n0\r\n\r\n")
            elif path == "/eof-oversize":
                # No Content-Length and no Transfer-Encoding: EOF-delimited body > max_bytes
                body = b"B" * 2000
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nConnection: close\r\n\r\n"
                    + body
                )
            elif path == "/gzip-bomb":
                resp = (
                    f"HTTP/1.1 200 OK\r\nContent-Type: application/rss+xml\r\nContent-Encoding: gzip\r\nContent-Length: {len(bomb_gzip)}\r\nConnection: close\r\n\r\n"
                ).encode("ascii") + bomb_gzip
                writer.write(resp)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server, port = await _start_local_server(handle)
    try:
        fetcher = _make_local_fetcher(port)

        with pytest.raises(MediaTooLargeError):
            await fetcher.get_bytes("http://feeds.example.com/huge-header", max_bytes=1000)

        with pytest.raises(MediaTooLargeError):
            await fetcher.get_bytes("http://feeds.example.com/chunked-oversize", max_bytes=1000)

        with pytest.raises(MediaTooLargeError):
            await fetcher.get_bytes("http://feeds.example.com/eof-oversize", max_bytes=1000)

        with pytest.raises(MediaTooLargeError):
            await fetcher.get_bytes(
                "http://feeds.example.com/gzip-bomb",
                max_bytes=4096,
                accept_encoding="gzip, deflate, identity",
            )

        # Even if audio requested identity, a server ignoring it and sending a gzip bomb is blocked
        with pytest.raises(MediaTooLargeError):
            await fetcher.get_bytes(
                "http://feeds.example.com/gzip-bomb",
                max_bytes=4096,
                accept_encoding="identity",
            )
    finally:
        server.close()
        await server.wait_closed()


async def test_fetcher_handles_valid_gzip_deflate_and_rejects_corrupt_or_unsupported_encoding() -> (
    None
):
    payload = b"<rss><channel><title>Valid</title></channel></rss>"
    gzipped = gzip.compress(payload)
    # Raw RFC 1951 deflate (no zlib wrapper)
    raw_deflater = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    raw_deflated = raw_deflater.compress(payload) + raw_deflater.flush()
    zlib_deflated = zlib.compress(payload)

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _method, path, _headers = await _read_request_line_and_headers(reader)
            if path == "/gzip":
                body, enc = gzipped, "gzip"
            elif path == "/deflate-zlib":
                body, enc = zlib_deflated, "deflate"
            elif path == "/deflate-raw":
                body, enc = raw_deflated, "deflate"
            elif path == "/corrupt-gzip":
                body, enc = b"not-valid-gzip-bytes", "gzip"
            elif path == "/brotli":
                body, enc = b"brotli-bytes", "br"
            else:
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                return
            resp = (
                f"HTTP/1.1 200 OK\r\nContent-Type: application/rss+xml\r\nContent-Encoding: {enc}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
            ).encode("ascii") + body
            writer.write(resp)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server, port = await _start_local_server(handle)
    try:
        fetcher = _make_local_fetcher(port)

        res_gz = await fetcher.get_bytes(
            "http://feeds.example.com/gzip", max_bytes=4096, accept_encoding="gzip, deflate"
        )
        assert res_gz.body == payload

        res_zlib = await fetcher.get_bytes(
            "http://feeds.example.com/deflate-zlib", max_bytes=4096, accept_encoding="gzip, deflate"
        )
        assert res_zlib.body == payload

        res_raw = await fetcher.get_bytes(
            "http://feeds.example.com/deflate-raw", max_bytes=4096, accept_encoding="gzip, deflate"
        )
        assert res_raw.body == payload

        with pytest.raises(InvalidMediaError):
            await fetcher.get_bytes("http://feeds.example.com/corrupt-gzip", max_bytes=4096)

        with pytest.raises(InvalidMediaError):
            await fetcher.get_bytes("http://feeds.example.com/brotli", max_bytes=4096)
    finally:
        server.close()
        await server.wait_closed()


async def test_fetcher_classifies_http_status_and_dual_timeouts() -> None:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _method, path, _headers = await _read_request_line_and_headers(reader)
            if path == "/429":
                writer.write(
                    b"HTTP/1.1 429 Too Many Requests\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
            elif path == "/408":
                writer.write(
                    b"HTTP/1.1 408 Request Timeout\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
            elif path == "/503":
                writer.write(
                    b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
            elif path == "/404":
                writer.write(
                    b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
            elif path == "/405":
                writer.write(
                    b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
            elif path == "/trickle":
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                )
                await writer.drain()
                for _ in range(20):
                    await asyncio.sleep(0.06)
                    writer.write(b"1\r\na\r\n")
                    await writer.drain()
                writer.write(b"0\r\n\r\n")
            elif path == "/stall":
                await asyncio.sleep(1.0)
            await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()

    server, port = await _start_local_server(handle)
    try:
        fetcher = _make_local_fetcher(port)

        for transient_path in ("/429", "/408", "/503"):
            with pytest.raises(MediaDownloadError):
                await fetcher.get_bytes(f"http://feeds.example.com{transient_path}", max_bytes=1024)

        with pytest.raises(InvalidMediaError):
            await fetcher.get_bytes("http://feeds.example.com/404", max_bytes=1024)

        # HEAD 405 returns HttpHeadResult cleanly so caller can fall back to probe_get
        head_res = await fetcher.head("http://feeds.example.com/405")
        assert head_res.status_code == 405

        # Trickle server: each chunk arrives in 0.06s (< io_timeout=1.0s),
        # but total wall-clock exceeds timeout_seconds=0.25s -> MediaDownloadError
        trickle_fetcher = _make_local_fetcher(port, timeout_seconds=0.25, io_timeout_seconds=1.0)
        with pytest.raises(MediaDownloadError):
            await trickle_fetcher.get_bytes("http://feeds.example.com/trickle", max_bytes=1024)

        # Idle stall exceeding io_timeout_seconds -> MediaDownloadError
        idle_fetcher = _make_local_fetcher(port, timeout_seconds=5.0, io_timeout_seconds=0.15)
        with pytest.raises(MediaDownloadError):
            await idle_fetcher.get_bytes("http://feeds.example.com/stall", max_bytes=1024)
    finally:
        server.close()
        await server.wait_closed()


async def test_probe_get_stops_early_when_callback_returns_false() -> None:
    chunks_sent = 0

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal chunks_sent
        try:
            _method, path, _headers = await _read_request_line_and_headers(reader)
            if path == "/big-audio.mp3":
                total = 512 * 1024
                writer.write(
                    f"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nContent-Length: {total}\r\nConnection: close\r\n\r\n".encode(
                        "ascii"
                    )
                )
                await writer.drain()
                # Send in 8 KiB pieces so server can observe early close
                for i in range(64):
                    piece = (b"ID3" + b"\x00" * 8189) if i == 0 else (b"\x00" * 8192)
                    writer.write(piece)
                    chunks_sent += 1
                    await writer.drain()
                    await asyncio.sleep(0.01)
            elif path == "/feed.xml":
                body = b"<?xml version='1.0'?><rss><channel/></rss>"
                writer.write(
                    f"HTTP/1.1 200 OK\r\nContent-Type: application/rss+xml\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode(
                        "ascii"
                    )
                    + body
                )
                await writer.drain()
        except (ConnectionError, BrokenPipeError, OSError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()

    server, port = await _start_local_server(handle)
    try:
        fetcher = _make_local_fetcher(port)

        probe_audio = await fetcher.probe_get(
            "http://feeds.example.com/big-audio.mp3",
            max_bytes=1024 * 1024,
            sniff_bytes=16,
            should_read_full=lambda ctype, _head: "xml" in ctype,
        )
        assert probe_audio.truncated is True
        assert probe_audio.content_length == 512 * 1024
        assert probe_audio.body.startswith(b"ID3")
        assert chunks_sent < 64

        probe_xml = await fetcher.probe_get(
            "http://feeds.example.com/feed.xml",
            max_bytes=4096,
            sniff_bytes=16,
            should_read_full=lambda ctype, _head: "xml" in ctype,
        )
        assert probe_xml.truncated is False
        assert probe_xml.body == b"<?xml version='1.0'?><rss><channel/></rss>"
    finally:
        server.close()
        await server.wait_closed()
