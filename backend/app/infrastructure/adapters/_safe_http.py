"""SSRF-guarded async HTTP fetcher with bounded streaming decompression (issue #49).

Routes every outbound HTTP/HTTPS request through `SafeEgressProxy` (IP-pinned
single DNS resolution) with `trust_env=False`, manual redirect validation on
every hop, dual timeouts (wall-clock total + per-I/O idle), and raw-stream
decompression capped via `zlib.decompressobj(..., max_length=...)` to defeat
gzip/deflate bombs.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import zlib
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.domain.exceptions import (
    InvalidMediaError,
    MediaDownloadError,
    MediaTooLargeError,
)
from app.domain.services.media_source_guard import validate_remote_media_url
from app.infrastructure.adapters.ssrf_guard import (
    DEFAULT_ALLOWED_EGRESS_PORTS,
    Dialer,
    HostPortResolver,
    SafeEgressProxy,
    default_dial,
    default_resolve_host,
)

logger = logging.getLogger(__name__)

DEFAULT_HTTP_TIMEOUT_SECONDS: float = 180.0
DEFAULT_HTTP_IO_TIMEOUT_SECONDS: float = 30.0
DEFAULT_MAX_REDIRECTS: int = 5
DEFAULT_USER_AGENT: str = "DictationWeb-PodcastIngestion/1.0"

_REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})
_TRANSIENT_HTTP_STATUSES: frozenset[int] = frozenset({408, 429})
_HEAD_FALLBACK_STATUSES: frozenset[int] = frozenset({403, 405, 501})
_RAW_CHUNK_SIZE: int = 64 * 1024
_MAX_CONTENT_LENGTH_DIGITS: int = 20
_NOT_ALLOWED_MSG: str = "The media URL is not allowed"
_UNAVAILABLE_MSG: str = "Remote podcast media is unavailable"
_DOWNLOAD_FAILED_MSG: str = "Remote media download failed"


def validate_egress_url(
    url: str,
    *,
    allowed_ports: frozenset[int] | None = DEFAULT_ALLOWED_EGRESS_PORTS,
) -> str:
    """Validate URL syntax, public host policy, and allowed egress port."""
    if not url or not url.strip():
        raise InvalidMediaError("The media URL must be an http or https URL")
    cleaned = url.strip()
    validate_remote_media_url(cleaned)
    parts = urlsplit(cleaned)
    port = (
        parts.port if parts.port is not None else (443 if parts.scheme.lower() == "https" else 80)
    )
    if port < 1 or port > 65535:
        raise InvalidMediaError(_NOT_ALLOWED_MSG)
    if allowed_ports is not None and port not in allowed_ports:
        raise InvalidMediaError(_NOT_ALLOWED_MSG)
    try:
        parsed_httpx = httpx.URL(cleaned)
        _ = parsed_httpx.host
    except (httpx.InvalidURL, UnicodeError, ValueError) as exc:
        raise InvalidMediaError("The media URL must be an http or https URL") from exc
    return cleaned


def _parse_content_length(raw_value: str | None) -> int | None:
    if raw_value is None:
        return None
    stripped = raw_value.strip()
    if not stripped or len(stripped) > _MAX_CONTENT_LENGTH_DIGITS:
        return None
    if not (stripped.isascii() and stripped.isdigit()):
        return None
    try:
        return int(stripped)
    except ValueError:
        return None


def _normalize_content_type(raw_value: str | None) -> str:
    if not raw_value:
        return ""
    return raw_value.split(";", 1)[0].strip().lower()


async def _iter_raw_chunks(response: httpx.Response) -> AsyncIterator[bytes]:
    if not response.is_stream_consumed:
        # Use chunk_size=None so each network chunk yields immediately without
        # waiting to fill a 64 KiB buffer (critical for early probe stop & bomb caps).
        async for raw_chunk in response.aiter_raw():
            yield raw_chunk
        return
    # Pre-buffered responses (e.g. httpx.MockTransport with `content=...`) already
    # have their raw bytes in memory and mark the stream consumed on construction.
    data = response.content
    for offset in range(0, len(data), _RAW_CHUNK_SIZE):
        yield data[offset : offset + _RAW_CHUNK_SIZE]


@dataclass(frozen=True)
class HttpHeadResult:
    """Metadata extracted from an HTTP HEAD response."""

    url: str
    status_code: int
    content_type: str
    content_length: int | None


@dataclass(frozen=True)
class HttpBodyResult:
    """Result of a bounded HTTP GET or probe request."""

    url: str
    status_code: int
    content_type: str
    content_length: int | None
    body: bytes
    truncated: bool = False


def _looks_like_zlib_header(header: bytes) -> bool:
    if len(header) < 2:
        return False
    cmf, flg = header[0], header[1]
    return (cmf & 0x0F) == 8 and (cmf >> 4) <= 7 and ((cmf * 256 + flg) % 31) == 0


class _BoundedDecompressor:
    """Stream raw HTTP bytes into bounded decompressed output to block gzip bombs."""

    def __init__(self, content_encoding: str | None) -> None:
        normalized = (content_encoding or "").strip().lower()
        if not normalized or normalized == "identity":
            self._mode = "identity"
            self._decompressor: zlib._Decompress | None = None
        elif normalized in {"gzip", "x-gzip"}:
            self._mode = "gzip"
            self._decompressor = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
        elif normalized == "deflate":
            self._mode = "deflate"
            self._decompressor = None
        else:
            raise InvalidMediaError("Unsupported content encoding")

        self._deflate_header_buf = bytearray()
        self._deflate_initial: bytearray | None = None
        self._deflate_tried_raw = False
        self._pending_input: bytes = b""
        self._saw_any_raw = False
        self._raw_total = 0
        self._out_total = 0

    @property
    def raw_total(self) -> int:
        return self._raw_total

    @property
    def out_total(self) -> int:
        return self._out_total

    def _init_deflate_if_ready(self, data: bytes, *, final: bool = False) -> bytes | None:
        """Buffer up to 2 bytes in deflate mode to pick zlib vs raw RFC 1951 wbits."""
        if self._decompressor is not None:
            return data
        self._deflate_header_buf.extend(data)
        if not final and len(self._deflate_header_buf) < 2:
            return None
        if not self._deflate_header_buf:
            return b""
        initial = bytes(self._deflate_header_buf)
        self._deflate_header_buf.clear()
        if _looks_like_zlib_header(initial):
            self._decompressor = zlib.decompressobj(wbits=zlib.MAX_WBITS)
            self._deflate_initial = bytearray()
        else:
            self._deflate_tried_raw = True
            self._decompressor = zlib.decompressobj(wbits=-zlib.MAX_WBITS)
        return initial

    def _decompress_loop(
        self,
        data: bytes,
        *,
        max_output: int,
        fail_on_excess: bool,
    ) -> bytes:
        assert self._decompressor is not None
        chunks: list[bytes] = []
        current = data

        while current:
            remaining = max_output - self._out_total
            if remaining <= 0:
                if fail_on_excess:
                    raise MediaTooLargeError(f"Downloaded media exceeds limit ({max_output} bytes)")
                self._pending_input = current
                break

            limit = (remaining + 1) if fail_on_excess else remaining
            try:
                out = self._decompressor.decompress(current, limit)
            except zlib.error as exc:
                if (
                    self._mode == "deflate"
                    and not self._deflate_tried_raw
                    and self._deflate_initial is not None
                ):
                    replay = bytes(self._deflate_initial) + current
                    self._deflate_tried_raw = True
                    self._deflate_initial = None
                    self._decompressor = zlib.decompressobj(wbits=-zlib.MAX_WBITS)
                    try:
                        out = self._decompressor.decompress(replay, limit)
                    except zlib.error as raw_exc:
                        raise InvalidMediaError("Corrupted compressed response") from raw_exc
                else:
                    raise InvalidMediaError("Corrupted compressed response") from exc

            self._saw_any_raw = True
            self._out_total += len(out)
            if out:
                self._deflate_initial = None
                chunks.append(out)
            elif self._deflate_initial is not None:
                self._deflate_initial.extend(current)
                if len(self._deflate_initial) > 64:
                    self._deflate_initial = None

            if fail_on_excess and (
                self._out_total > max_output or bool(self._decompressor.unconsumed_tail)
            ):
                raise MediaTooLargeError(f"Downloaded media exceeds limit ({max_output} bytes)")

            if self._decompressor.unconsumed_tail:
                # Sniff mode reached max_output cleanly; preserve tail for drain_pending().
                self._pending_input = self._decompressor.unconsumed_tail
                break

            if self._mode == "gzip" and self._decompressor.eof:
                trailing = self._decompressor.unused_data
                if trailing:
                    self._decompressor = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
                    current = trailing
                    continue
                break

            break

        return b"".join(chunks)

    def feed(
        self,
        raw_chunk: bytes,
        *,
        max_bytes: int,
        max_raw_bytes: int | None = None,
        fail_on_excess: bool = True,
    ) -> bytes:
        if not raw_chunk:
            return b""
        raw_cap = max_raw_bytes if max_raw_bytes is not None else max_bytes

        if self._mode == "identity":
            self._raw_total += len(raw_chunk)
            self._out_total += len(raw_chunk)
            if fail_on_excess and (self._raw_total > raw_cap or self._out_total > max_bytes):
                raise MediaTooLargeError(f"Downloaded media exceeds limit ({max_bytes} bytes)")
            self._saw_any_raw = True
            return raw_chunk

        prev_raw = self._raw_total
        self._raw_total += len(raw_chunk)
        if fail_on_excess and self._raw_total > raw_cap:
            raise MediaTooLargeError(f"Downloaded media exceeds limit ({raw_cap} bytes)")

        if not fail_on_excess and self._raw_total > raw_cap:
            allowed_slice = max(raw_cap - prev_raw, 0)
            head_slice = raw_chunk[:allowed_slice]
            out = b""
            if head_slice:
                data = self._pending_input + head_slice
                self._pending_input = b""
                if self._mode == "deflate":
                    ready = self._init_deflate_if_ready(data, final=False)
                    if ready is not None:
                        out = self._decompress_loop(
                            ready, max_output=max_bytes, fail_on_excess=False
                        )
                else:
                    out = self._decompress_loop(data, max_output=max_bytes, fail_on_excess=False)
            # If sniffing produced enough bytes, let caller decide before failing on raw_cap;
            # otherwise a zero-output/header bomb exceeded raw_cap without emitting sniff_bytes.
            if self._out_total < max_bytes:
                raise MediaTooLargeError(f"Downloaded media exceeds limit ({raw_cap} bytes)")
            return out

        data = self._pending_input + raw_chunk
        self._pending_input = b""
        if self._mode == "deflate":
            ready = self._init_deflate_if_ready(data, final=False)
            if ready is None:
                return b""
            data = ready

        return self._decompress_loop(data, max_output=max_bytes, fail_on_excess=fail_on_excess)

    def drain_pending(self, *, max_bytes: int) -> bytes:
        """Drain buffered sniff tail under strict `max_bytes` caps when reading full body."""
        if self._raw_total > max_bytes or self._out_total > max_bytes:
            raise MediaTooLargeError(f"Downloaded media exceeds limit ({max_bytes} bytes)")
        if self._mode == "identity" or not self._pending_input:
            return b""
        pending = self._pending_input
        self._pending_input = b""
        if self._mode == "deflate" and self._decompressor is None:
            ready = self._init_deflate_if_ready(pending, final=False)
            if ready is None:
                return b""
            pending = ready
        return self._decompress_loop(pending, max_output=max_bytes, fail_on_excess=True)

    def finish(self, *, max_bytes: int) -> bytes:
        if self._mode == "identity":
            if self._out_total > max_bytes:
                raise MediaTooLargeError(f"Downloaded media exceeds limit ({max_bytes} bytes)")
            return b""

        chunks: list[bytes] = []
        if self._mode == "deflate" and self._decompressor is None:
            ready = self._init_deflate_if_ready(self._pending_input, final=True)
            self._pending_input = b""
            if ready:
                chunks.append(
                    self._decompress_loop(ready, max_output=max_bytes, fail_on_excess=True)
                )
            elif self._decompressor is None:
                return b""
        elif self._pending_input:
            chunks.append(self.drain_pending(max_bytes=max_bytes))

        assert self._decompressor is not None
        remaining = max_bytes - self._out_total
        if remaining < 0 or self._decompressor.unconsumed_tail:
            raise MediaTooLargeError(f"Downloaded media exceeds limit ({max_bytes} bytes)")
        if self._decompressor.eof:
            tail = b""
        else:
            try:
                # zlib.Decompress.flush(length) takes an initial allocation size, NOT a cap;
                # bound it to DEF_BUF_SIZE to avoid pre-allocating max_bytes (e.g. 50 MiB).
                tail = self._decompressor.flush(min(remaining + 1, zlib.DEF_BUF_SIZE))
            except zlib.error as exc:
                raise InvalidMediaError("Corrupted compressed response") from exc
        self._deflate_initial = None
        self._out_total += len(tail)
        if self._out_total > max_bytes:
            raise MediaTooLargeError(f"Downloaded media exceeds limit ({max_bytes} bytes)")
        if tail:
            chunks.append(tail)
        if self._saw_any_raw and not self._decompressor.eof:
            raise InvalidMediaError("Corrupted compressed response")
        return b"".join(chunks)


class SafeHttpFetcher:
    """Async HTTP client enforcing Issue #49 SSRF, redirect, size, and timeout rules."""

    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_HTTP_TIMEOUT_SECONDS,
        io_timeout_seconds: float = DEFAULT_HTTP_IO_TIMEOUT_SECONDS,
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        allowed_ports: frozenset[int] | None = DEFAULT_ALLOWED_EGRESS_PORTS,
        resolve: HostPortResolver = default_resolve_host,
        dial: Dialer = default_dial,
        transport: httpx.AsyncBaseTransport | None = None,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be a positive finite number")
        if not math.isfinite(io_timeout_seconds) or io_timeout_seconds <= 0:
            raise ValueError("io_timeout_seconds must be a positive finite number")
        if max_redirects < 0:
            raise ValueError("max_redirects cannot be negative")

        self._timeout_seconds = float(timeout_seconds)
        self._io_timeout_seconds = float(io_timeout_seconds)
        self._max_redirects = max_redirects
        self._allowed_ports = allowed_ports
        self._resolve = resolve
        self._dial = dial
        self._transport = transport
        self._user_agent = user_agent

    @property
    def _effective_io_timeout(self) -> float:
        return min(self._io_timeout_seconds, self._timeout_seconds)

    @contextlib.asynccontextmanager
    async def _open_client(
        self,
    ) -> AsyncIterator[tuple[httpx.AsyncClient, SafeEgressProxy | None]]:
        io_timeout = self._effective_io_timeout
        timeout = httpx.Timeout(io_timeout)
        headers = {"User-Agent": self._user_agent, "Connection": "close"}
        # Disable keep-alive so every hop opens a fresh connection through SafeEgressProxy
        # (which closes after one request) and re-runs DNS validation per hop.
        limits = httpx.Limits(max_keepalive_connections=0)

        if self._transport is not None:
            async with httpx.AsyncClient(
                transport=self._transport,
                trust_env=False,
                follow_redirects=False,
                timeout=timeout,
                headers=headers,
                limits=limits,
            ) as client:
                yield client, None
            return

        async with (
            SafeEgressProxy(
                resolve=self._resolve,
                dial=self._dial,
                io_timeout_seconds=io_timeout,
                allowed_ports=self._allowed_ports,
            ) as proxy,
            httpx.AsyncClient(
                proxy=proxy.proxy_url,
                trust_env=False,
                follow_redirects=False,
                timeout=timeout,
                headers=headers,
                limits=limits,
            ) as client,
        ):
            yield client, proxy

    def _check_proxy_ssrf(self, proxy: SafeEgressProxy | None) -> None:
        if proxy is not None and proxy.blocked_ssrf:
            raise InvalidMediaError(_NOT_ALLOWED_MSG)

    def _resolve_redirect_target(self, current_url: str, response: httpx.Response) -> str:
        location = response.headers.get("location")
        if not location or not location.strip():
            raise MediaDownloadError("Remote server returned redirect without Location")
        next_url = urljoin(current_url, location.strip())
        return validate_egress_url(next_url, allowed_ports=self._allowed_ports)

    def _raise_for_status(self, status_code: int, *, allow_head_fallback: bool = False) -> None:
        if status_code == 200:
            return
        if allow_head_fallback and status_code in _HEAD_FALLBACK_STATUSES:
            return
        if 400 <= status_code < 500 and status_code not in _TRANSIENT_HTTP_STATUSES:
            raise InvalidMediaError(_UNAVAILABLE_MSG)
        raise MediaDownloadError(f"{_DOWNLOAD_FAILED_MSG} (HTTP {status_code})")

    async def head(self, url: str) -> HttpHeadResult:
        """Send an SSRF-guarded HTTP HEAD request, following validated redirects."""
        current_url = validate_egress_url(url, allowed_ports=self._allowed_ports)
        proxy_ref: SafeEgressProxy | None = None
        try:
            async with (
                asyncio.timeout(self._timeout_seconds),
                self._open_client() as (
                    client,
                    proxy,
                ),
            ):
                proxy_ref = proxy
                for hop in range(self._max_redirects + 1):
                    current_url = validate_egress_url(
                        current_url, allowed_ports=self._allowed_ports
                    )
                    response = await client.head(
                        current_url,
                        headers={"Accept-Encoding": "identity"},
                    )

                    self._check_proxy_ssrf(proxy)
                    if response.status_code in _REDIRECT_STATUSES:
                        if hop >= self._max_redirects:
                            raise InvalidMediaError("Too many redirects")
                        current_url = self._resolve_redirect_target(current_url, response)
                        continue

                    self._raise_for_status(response.status_code, allow_head_fallback=True)
                    return HttpHeadResult(
                        url=current_url,
                        status_code=response.status_code,
                        content_type=_normalize_content_type(response.headers.get("content-type")),
                        content_length=_parse_content_length(
                            response.headers.get("content-length")
                        ),
                    )
        except TimeoutError as exc:
            raise MediaDownloadError("Remote media request timed out") from exc
        except (httpx.InvalidURL, UnicodeError) as exc:
            raise InvalidMediaError("The media URL must be an http or https URL") from exc
        except (httpx.HTTPError, httpx.StreamError) as exc:
            self._check_proxy_ssrf(proxy_ref)
            if (
                isinstance(exc, httpx.RemoteProtocolError)
                and "invalid url in location header" in str(exc).lower()
            ):
                raise InvalidMediaError("The media URL must be an http or https URL") from exc
            logger.warning("HTTP HEAD failed: %r", exc)
            raise MediaDownloadError(_DOWNLOAD_FAILED_MSG) from exc

        raise InvalidMediaError("Too many redirects")

    async def get_bytes(
        self,
        url: str,
        *,
        max_bytes: int,
        accept_encoding: str = "identity",
    ) -> HttpBodyResult:
        """Download a remote response with strict byte and decompression-bomb caps."""
        if max_bytes <= 0:
            raise ValueError("max_bytes must be a positive integer")
        return await self._stream_get(
            url,
            max_bytes=max_bytes,
            accept_encoding=accept_encoding,
            sniff_bytes=None,
            should_read_full=None,
        )

    async def probe_get(
        self,
        url: str,
        *,
        max_bytes: int,
        sniff_bytes: int = 16,
        should_read_full: Callable[[str, bytes], bool],
        accept_encoding: str = "gzip, deflate, identity",
    ) -> HttpBodyResult:
        """Stream a GET, sniff leading bytes, and stop early when full read is unneeded."""
        if max_bytes <= 0:
            raise ValueError("max_bytes must be a positive integer")
        if sniff_bytes <= 0:
            raise ValueError("sniff_bytes must be a positive integer")
        return await self._stream_get(
            url,
            max_bytes=max_bytes,
            accept_encoding=accept_encoding,
            sniff_bytes=sniff_bytes,
            should_read_full=should_read_full,
        )

    async def _stream_get(
        self,
        url: str,
        *,
        max_bytes: int,
        accept_encoding: str,
        sniff_bytes: int | None,
        should_read_full: Callable[[str, bytes], bool] | None,
    ) -> HttpBodyResult:
        current_url = validate_egress_url(url, allowed_ports=self._allowed_ports)
        proxy_ref: SafeEgressProxy | None = None
        try:
            async with (
                asyncio.timeout(self._timeout_seconds),
                self._open_client() as (
                    client,
                    proxy,
                ),
            ):
                proxy_ref = proxy
                for hop in range(self._max_redirects + 1):
                    current_url = validate_egress_url(
                        current_url, allowed_ports=self._allowed_ports
                    )
                    async with client.stream(
                        "GET",
                        current_url,
                        headers={"Accept-Encoding": accept_encoding},
                    ) as response:
                        self._check_proxy_ssrf(proxy)
                        if response.status_code in _REDIRECT_STATUSES:
                            if hop >= self._max_redirects:
                                raise InvalidMediaError("Too many redirects")
                            current_url = self._resolve_redirect_target(current_url, response)
                            continue

                        self._raise_for_status(response.status_code)
                        content_type = _normalize_content_type(response.headers.get("content-type"))
                        content_length = _parse_content_length(
                            response.headers.get("content-length")
                        )

                        if should_read_full is None:
                            if content_length is not None and content_length > max_bytes:
                                raise MediaTooLargeError(
                                    f"Media size ({content_length} bytes) exceeds limit "
                                    f"({max_bytes} bytes)"
                                )
                            body = await self._read_full_bounded(response, max_bytes=max_bytes)
                            return HttpBodyResult(
                                url=current_url,
                                status_code=response.status_code,
                                content_type=content_type,
                                content_length=content_length,
                                body=body,
                                truncated=False,
                            )

                        assert sniff_bytes is not None
                        body, truncated = await self._read_probe_or_full(
                            response,
                            content_type=content_type,
                            content_length=content_length,
                            max_bytes=max_bytes,
                            sniff_bytes=sniff_bytes,
                            should_read_full=should_read_full,
                        )
                        return HttpBodyResult(
                            url=current_url,
                            status_code=response.status_code,
                            content_type=content_type,
                            content_length=content_length,
                            body=body,
                            truncated=truncated,
                        )
        except TimeoutError as exc:
            raise MediaDownloadError("Remote media download timed out") from exc
        except (httpx.InvalidURL, UnicodeError) as exc:
            raise InvalidMediaError("The media URL must be an http or https URL") from exc
        except (httpx.HTTPError, httpx.StreamError) as exc:
            self._check_proxy_ssrf(proxy_ref)
            if (
                isinstance(exc, httpx.RemoteProtocolError)
                and "invalid url in location header" in str(exc).lower()
            ):
                raise InvalidMediaError("The media URL must be an http or https URL") from exc
            logger.warning("HTTP GET failed: %r", exc)
            raise MediaDownloadError(_DOWNLOAD_FAILED_MSG) from exc

        raise InvalidMediaError("Too many redirects")

    async def _read_full_bounded(self, response: httpx.Response, *, max_bytes: int) -> bytes:
        decompressor = _BoundedDecompressor(response.headers.get("content-encoding"))
        buf = bytearray()
        async with contextlib.aclosing(_iter_raw_chunks(response)) as raw_iter:
            async for raw_chunk in raw_iter:
                out = decompressor.feed(raw_chunk, max_bytes=max_bytes, fail_on_excess=True)
                buf.extend(out)
        buf.extend(decompressor.finish(max_bytes=max_bytes))
        return bytes(buf)

    async def _read_probe_or_full(
        self,
        response: httpx.Response,
        *,
        content_type: str,
        content_length: int | None,
        max_bytes: int,
        sniff_bytes: int,
        should_read_full: Callable[[str, bytes], bool],
    ) -> tuple[bytes, bool]:
        decompressor = _BoundedDecompressor(response.headers.get("content-encoding"))
        buf = bytearray()
        decided = False
        read_full = False

        async with contextlib.aclosing(_iter_raw_chunks(response)) as raw_iter:
            async for raw_chunk in raw_iter:
                if not decided:
                    out = decompressor.feed(
                        raw_chunk,
                        max_bytes=sniff_bytes,
                        max_raw_bytes=max_bytes,
                        fail_on_excess=False,
                    )
                    buf.extend(out)
                    if len(buf) >= sniff_bytes:
                        decided = True
                        read_full = should_read_full(content_type, bytes(buf[:sniff_bytes]))
                        if not read_full:
                            return bytes(buf), True
                        if content_length is not None and content_length > max_bytes:
                            raise MediaTooLargeError(
                                f"Media size ({content_length} bytes) exceeds limit "
                                f"({max_bytes} bytes)"
                            )
                        buf.extend(decompressor.drain_pending(max_bytes=max_bytes))
                else:
                    out = decompressor.feed(raw_chunk, max_bytes=max_bytes, fail_on_excess=True)
                    buf.extend(out)

        if not decided:
            finish_cap = max(max_bytes, sniff_bytes)
            buf.extend(decompressor.finish(max_bytes=finish_cap))
            read_full = should_read_full(content_type, bytes(buf[:sniff_bytes]))
            if read_full and len(buf) > max_bytes:
                raise MediaTooLargeError(f"Downloaded media exceeds limit ({max_bytes} bytes)")
            return bytes(buf), False

        buf.extend(decompressor.finish(max_bytes=max_bytes))
        return bytes(buf), False
