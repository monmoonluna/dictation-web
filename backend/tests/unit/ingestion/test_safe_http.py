"""Unit and integration tests for SSRF-guarded SafeHttpFetcher."""

from __future__ import annotations

import asyncio
import gzip
import struct
import tracemalloc
import zlib

import httpx
import pytest

from app.domain.exceptions import (
    InvalidMediaError,
    MediaDownloadError,
    MediaTooLargeError,
)
from app.infrastructure.adapters._safe_http import (
    SafeHttpFetcher,
    _BoundedDecompressor,
    _looks_like_zlib_header,
    _parse_content_length,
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
        "http://feeds.example.com/\x7ffeed.xml",
        "http://xn--invalid---.com/feed.xml",
        "http://ex\u200bample.com/feed.xml",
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

    # HTTPS CONNECT path raises httpx.ProxyError inside httpx, which must still map
    # to permanent InvalidMediaError via proxy.blocked_ssrf (both HEAD and GET).
    with pytest.raises(InvalidMediaError, match="The media URL is not allowed"):
        await fetcher.head("https://rebind.example.com/feed.xml")

    with pytest.raises(InvalidMediaError, match="The media URL is not allowed"):
        await fetcher.get_bytes("https://rebind.example.com/feed.xml", max_bytes=1024)

    assert dial_log == []


async def test_fetcher_handles_same_origin_redirect_without_connection_close_header() -> None:
    """Server omits `Connection: close` on 302; fetcher must not reuse dead proxy socket."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _method, path, _headers = await _read_request_line_and_headers(reader)
            if path == "/hop1":
                resp = b"HTTP/1.1 302 Found\r\nLocation: /hop2\r\nContent-Length: 0\r\n\r\n"
            elif path == "/hop2":
                body = b"ID3ok"
                resp = (
                    f"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nContent-Length: {len(body)}\r\n\r\n"
                ).encode("ascii") + body
            else:
                resp = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n"
            writer.write(resp)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server, port = await _start_local_server(handle)
    try:
        fetcher = _make_local_fetcher(port)
        res = await fetcher.get_bytes("http://feeds.example.com/hop1", max_bytes=1024)
        assert res.url == "http://feeds.example.com/hop2"
        assert res.body == b"ID3ok"
    finally:
        server.close()
        await server.wait_closed()


async def test_fetcher_probe_get_caps_zero_output_gzip_and_allows_compressed_direct_audio() -> None:
    # 1. Hostile gzip stream with a huge extra/comment header (> max_bytes raw, 0 output bytes)
    #    must hit MediaTooLargeError during sniff instead of streaming unbounded wire bytes.
    huge_comment_gzip = b"\x1f\x8b\x08\x10\x00\x00\x00\x00\x00\x03" + (b"A" * 4096) + b"\x00"
    # 2. Legitimate compressed direct audio (e.g. compressible WAV larger than max_rss_bytes
    #    after decompression, but smaller than max_size_bytes): probe_get must stop at sniff_bytes
    #    without raising MediaTooLargeError!
    large_wav_payload = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * (20 * 1024)
    compressed_wav = gzip.compress(large_wav_payload, compresslevel=9)
    # 3. Crafted non-ASCII Content-Length (`²`, byte 0xb2 in latin-1) & >4300-digit Content-Length
    #    must NOT crash with unhandled ValueError.
    huge_digits = "9" * 5000

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _method, path, _headers = await _read_request_line_and_headers(reader)
            if path == "/zero-output-gzip":
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Encoding: gzip\r\n"
                    b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                )
                writer.write(
                    f"{len(huge_comment_gzip):x}\r\n".encode("ascii")
                    + huge_comment_gzip
                    + b"\r\n0\r\n\r\n"
                )
            elif path == "/compressed-wav":
                writer.write(
                    f"HTTP/1.1 200 OK\r\nContent-Type: audio/wav\r\nContent-Encoding: gzip\r\nContent-Length: {len(compressed_wav)}\r\nConnection: close\r\n\r\n".encode(
                        "ascii"
                    )
                    + compressed_wav
                )
            elif path == "/crafted-cl-unicode":
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nContent-Length: \xb2\r\nConnection: close\r\n\r\n"
                )
            elif path == "/crafted-cl-huge":
                writer.write(
                    f"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nContent-Length: {huge_digits}\r\nConnection: close\r\n\r\n".encode(
                        "ascii"
                    )
                )
            elif path == "/crafted-cl-25-digits":
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nContent-Length: 9999999999999999999999999\r\nConnection: close\r\n\r\n"
                )
            await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()

    server, port = await _start_local_server(handle)
    try:
        fetcher = _make_local_fetcher(port)

        with pytest.raises(MediaTooLargeError):
            await fetcher.probe_get(
                "http://feeds.example.com/zero-output-gzip",
                max_bytes=1024,
                sniff_bytes=16,
                should_read_full=lambda _ctype, _head: True,
            )

        # Compressed WAV decompresses to 20 KiB (> max_bytes=1024 for RSS),
        # yet should_read_full returns False after sniffing 16 bytes -> must NOT raise MediaTooLargeError!
        probe_wav = await fetcher.probe_get(
            "http://feeds.example.com/compressed-wav",
            max_bytes=1024,
            sniff_bytes=16,
            should_read_full=lambda ctype, _head: "xml" in ctype,
        )
        assert probe_wav.truncated is True
        assert probe_wav.body[:12] == b"RIFF\x24\x00\x00\x00WAVE"

        # Crafted Content-Length headers: h11 rejects non-ASCII and >20-digit Content-Length
        # on the wire (mapped to MediaDownloadError), and `_parse_content_length` + MockTransport
        # gracefully return None without raising ValueError.
        with pytest.raises(MediaDownloadError):
            await fetcher.head("http://feeds.example.com/crafted-cl-unicode")
        with pytest.raises(MediaDownloadError):
            await fetcher.head("http://feeds.example.com/crafted-cl-huge")
        with pytest.raises(MediaDownloadError):
            await fetcher.head("http://feeds.example.com/crafted-cl-25-digits")
        assert _parse_content_length("\u00b2") is None
        assert _parse_content_length(huge_digits) is None
        assert _parse_content_length("9" * 25) is None
        mock_fetcher = SafeHttpFetcher(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(200, headers={"Content-Length": huge_digits})
            )
        )
        head_mock = await mock_fetcher.head("http://feeds.example.com/mock")
        assert head_mock.content_length is None
    finally:
        server.close()
        await server.wait_closed()


async def test_fetcher_handles_multi_member_gzip_and_one_byte_chunk_raw_deflate() -> None:
    part1 = b"<rss><channel>"
    part2 = b"<title>TwoMembers</title></channel></rss>"
    multi_gzip = gzip.compress(part1) + gzip.compress(part2)
    raw_deflater = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    raw_deflated = raw_deflater.compress(part1 + part2) + raw_deflater.flush()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _method, path, _headers = await _read_request_line_and_headers(reader)
            if path == "/multi-gzip":
                writer.write(
                    f"HTTP/1.1 200 OK\r\nContent-Type: application/rss+xml\r\nContent-Encoding: gzip\r\nContent-Length: {len(multi_gzip)}\r\nConnection: close\r\n\r\n".encode(
                        "ascii"
                    )
                    + multi_gzip
                )
            elif path == "/one-byte-raw-deflate":
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/rss+xml\r\nContent-Encoding: deflate\r\n"
                    b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                )
                # First chunk is a single byte to test 2-byte header detection
                writer.write(b"1\r\n" + raw_deflated[:1] + b"\r\n")
                await writer.drain()
                rest = raw_deflated[1:]
                writer.write(f"{len(rest):x}\r\n".encode("ascii") + rest + b"\r\n0\r\n\r\n")
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server, port = await _start_local_server(handle)
    try:
        fetcher = _make_local_fetcher(port)
        res_multi = await fetcher.get_bytes(
            "http://feeds.example.com/multi-gzip",
            max_bytes=4096,
            accept_encoding="gzip, deflate",
        )
        assert res_multi.body == part1 + part2

        res_raw = await fetcher.get_bytes(
            "http://feeds.example.com/one-byte-raw-deflate",
            max_bytes=4096,
            accept_encoding="gzip, deflate",
        )
        assert res_raw.body == part1 + part2
    finally:
        server.close()
        await server.wait_closed()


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


@pytest.mark.parametrize("unexpected_status", [206, 204])
async def test_fetcher_rejects_partial_content_and_non_200_2xx_as_download_error(
    unexpected_status: int,
) -> None:
    """Fetcher never sends Range, so 206 Partial Content (or 204) must fail as MediaDownloadError."""

    def handler(_request: httpx.Request) -> httpx.Response:
        headers = {"Content-Type": "audio/mpeg"}
        if unexpected_status == 206:
            headers["Content-Range"] = "bytes 0-15/1024"
            return httpx.Response(206, headers=headers, content=b"ID3" + b"\x00" * 13)
        return httpx.Response(unexpected_status, headers=headers)

    fetcher = SafeHttpFetcher(transport=httpx.MockTransport(handler))

    with pytest.raises(MediaDownloadError, match=f"HTTP {unexpected_status}"):
        await fetcher.head("https://cdn.example.com/ep1.mp3")

    with pytest.raises(MediaDownloadError, match=f"HTTP {unexpected_status}"):
        await fetcher.get_bytes("https://cdn.example.com/ep1.mp3", max_bytes=4096)

    with pytest.raises(MediaDownloadError, match=f"HTTP {unexpected_status}"):
        await fetcher.probe_get(
            "https://cdn.example.com/ep1.mp3",
            max_bytes=4096,
            sniff_bytes=16,
            should_read_full=lambda _ctype, _head: True,
        )


def test_bounded_decompressor_finish_does_not_preallocate_max_bytes() -> None:
    """C1: finish() must not pass remaining+1 (~50 MiB) as zlib.flush()'s initial buffer size."""
    payload = b"<rss><channel><title>Tiny</title></channel></rss>"
    gz = gzip.compress(payload)
    fifty_mib = 50 * 1024 * 1024

    dec = _BoundedDecompressor("gzip")
    out = dec.feed(gz, max_bytes=fifty_mib, fail_on_excess=True)
    assert out == payload

    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        tail = dec.finish(max_bytes=fifty_mib)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert tail == b""
    assert peak < 256 * 1024


async def test_fetcher_rejects_redirect_to_invalid_idna_or_del_url_as_invalid_media() -> None:
    """C3: malformed redirect targets with DEL or invalid punycode map to InvalidMediaError."""
    for bad_location in (
        "http://feeds.example.com/\x7fbad.xml",
        "http://xn--invalid---.com/bad.xml",
    ):
        fetcher = SafeHttpFetcher(
            transport=httpx.MockTransport(
                lambda _req, loc=bad_location: httpx.Response(302, headers={"Location": loc})
            )
        )
        with pytest.raises(InvalidMediaError):
            await fetcher.get_bytes("https://feeds.example.com/start", max_bytes=4096)


async def test_probe_get_allows_identity_direct_audio_larger_than_rss_cap() -> None:
    """I4/M7: probe_get stops early on direct audio even if first chunk > max_bytes, closing stream."""
    audio_payload = b"ID3" + b"\x00" * 4096
    closed_flag = False

    class _TrackingStream(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            yield audio_payload

        async def aclose(self) -> None:
            nonlocal closed_flag
            closed_flag = True

    fetcher = SafeHttpFetcher(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                headers={"Content-Type": "audio/mpeg", "Content-Length": str(len(audio_payload))},
                stream=_TrackingStream(),
            )
        )
    )
    res = await fetcher.probe_get(
        "https://cdn.example.com/ep1.mp3",
        max_bytes=1024,
        sniff_bytes=16,
        should_read_full=lambda ctype, _head: "xml" in ctype,
    )
    assert res.truncated is True
    assert res.body[:3] == b"ID3"
    assert closed_flag is True


def test_bounded_decompressor_raw_deflate_fallback_on_accidental_zlib_header_and_clears_buffer() -> (
    None
):
    """M6: 2-byte first chunk matching zlib checksum still falls back to raw deflate and clears buffer."""
    # Valid RFC 1951 raw deflate: non-final stored block (BFINAL=0, BTYPE=00, ignored pad=1 -> 0x08)
    # with LEN=29 (0x1D), so first 2 bytes 0x081D satisfy _looks_like_zlib_header (2077 % 31 == 0).
    part1 = b"<rss><channel><t/></channel></rss>"[:29]
    part2 = b"</rss>"
    final_block = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    raw_deflated = (
        bytes([0x08])
        + struct.pack("<HH", len(part1), len(part1) ^ 0xFFFF)
        + part1
        + final_block.compress(part2)
        + final_block.flush()
    )
    assert _looks_like_zlib_header(raw_deflated[:2])

    dec = _BoundedDecompressor("deflate")
    out1 = dec.feed(raw_deflated[:2], max_bytes=4096, fail_on_excess=True)
    out2 = dec.feed(raw_deflated[2:], max_bytes=4096, fail_on_excess=True)
    tail = dec.finish(max_bytes=4096)
    assert out1 + out2 + tail == part1 + part2
    assert dec._deflate_initial is None


async def test_fetcher_maps_client_teardown_close_error_to_media_download_error() -> None:
    """M8: httpx.CloseError during client pool teardown maps to MediaDownloadError."""

    class _CloseErrorTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, headers={"Content-Type": "audio/mpeg"}, content=b"ID3ok")

        async def aclose(self) -> None:
            raise httpx.CloseError("teardown socket error")

    fetcher = SafeHttpFetcher(transport=_CloseErrorTransport())
    with pytest.raises(MediaDownloadError):
        await fetcher.head("https://cdn.example.com/ep1.mp3")
    with pytest.raises(MediaDownloadError):
        await fetcher.get_bytes("https://cdn.example.com/ep1.mp3", max_bytes=1024)
