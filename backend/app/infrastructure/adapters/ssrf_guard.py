"""Runtime SSRF egress guard for remote media downloaders (issue #49).

Reuses `validate_remote_media_url` and `is_public_address` from
`app.domain.services.media_source_guard` to enforce IP-pinned public egress on
every outbound connection and HTTP redirect made by external tools such as
`yt-dlp`.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hmac
import ipaddress
import logging
import os
import secrets
import socket
from collections.abc import Awaitable, Callable
from types import TracebackType
from urllib.parse import urljoin, urlsplit

from app.domain.exceptions import InvalidMediaError
from app.domain.services.media_source_guard import (
    is_public_address,
    validate_remote_media_url,
)

logger = logging.getLogger(__name__)

_PROXY_ENV_KEYS: frozenset[str] = frozenset(
    {
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    }
)

_REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})
_MAX_HEADER_BYTES: int = 64 * 1024
_DEFAULT_IO_TIMEOUT_SECONDS: float = 30.0
_RELAY_CHUNK_BYTES: int = 64 * 1024
_NOT_ALLOWED_MSG = "The media URL is not allowed"

HostPortResolver = Callable[[str, int], Awaitable[list[str]]]
Dialer = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


def sanitized_subprocess_env() -> dict[str, str]:
    """Return process env without proxy overrides so `--proxy` cannot be bypassed."""
    return {key: value for key, value in os.environ.items() if key not in _PROXY_ENV_KEYS}


async def default_resolve_host(host: str, port: int) -> list[str]:
    """Resolve a host via the running event loop without blocking it."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


async def default_dial(ip: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open a TCP connection directly to an already-validated IP address."""
    return await asyncio.open_connection(host=ip, port=port)


def _format_host_for_url(host: str) -> str:
    stripped = host.strip("[]")
    if ":" in stripped:
        return f"[{stripped}]"
    return stripped


def _parse_connect_authority(authority: str) -> tuple[str, int]:
    if not authority or any(char <= " " for char in authority):
        raise InvalidMediaError(_NOT_ALLOWED_MSG)
    if authority.startswith("["):
        end_bracket = authority.find("]")
        if end_bracket == -1 or end_bracket + 1 >= len(authority):
            raise InvalidMediaError(_NOT_ALLOWED_MSG)
        host = authority[1:end_bracket]
        port_part = authority[end_bracket + 1 :]
        if not port_part.startswith(":"):
            raise InvalidMediaError(_NOT_ALLOWED_MSG)
        raw_port = port_part[1:]
    else:
        if ":" not in authority:
            raise InvalidMediaError(_NOT_ALLOWED_MSG)
        host, raw_port = authority.rsplit(":", 1)

    if not raw_port.isdigit():
        raise InvalidMediaError(_NOT_ALLOWED_MSG)
    port = int(raw_port)
    if port < 1 or port > 65535:
        raise InvalidMediaError(_NOT_ALLOWED_MSG)
    return host, port


async def resolve_and_validate_public_ips(
    url: str,
    *,
    resolve: HostPortResolver = default_resolve_host,
) -> tuple[str, int, list[str]]:
    """Validate URL syntax/policy, resolve host once, and require every IP to be public.

    Raises:
        InvalidMediaError: when the URL is malformed, disallowed, or resolves to
            any non-public address (permanent).
        OSError: when DNS resolution itself fails (transient).
    """
    host = validate_remote_media_url(url)
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme.lower() == "https" else 80)

    try:
        ipaddress.ip_address(host)
    except ValueError:
        addresses = await resolve(host, port)
        if not addresses or not all(is_public_address(addr) for addr in addresses):
            logger.warning("Refused outbound connection resolving to non-public address: %r", host)
            raise InvalidMediaError(_NOT_ALLOWED_MSG)
        return host, port, addresses

    if not is_public_address(host):
        raise InvalidMediaError(_NOT_ALLOWED_MSG)
    return host, port, [host]


async def _read_http_head(
    reader: asyncio.StreamReader,
    *,
    timeout: float = _DEFAULT_IO_TIMEOUT_SECONDS,
) -> bytes:
    buf = bytearray()
    while True:
        chunk = await asyncio.wait_for(reader.readuntil(b"\r\n"), timeout=timeout)
        buf.extend(chunk)
        if len(buf) > _MAX_HEADER_BYTES:
            raise ValueError("HTTP header block too large")
        if buf.endswith(b"\r\n\r\n"):
            return bytes(buf)


def _parse_headers(raw_head: bytes) -> tuple[str, list[tuple[str, str]]]:
    text = raw_head.decode("iso-8859-1")
    lines = text.split("\r\n")
    start_line = lines[0]
    headers: list[tuple[str, str]] = []
    for line in lines[1:]:
        if not line:
            break
        if ":" not in line:
            continue
        name, value = line.split(":", 1)
        headers.append((name.strip(), value.strip()))
    return start_line, headers


async def _pipe_stream(
    src: asyncio.StreamReader,
    dst: asyncio.StreamWriter,
) -> None:
    try:
        while True:
            chunk = await src.read(_RELAY_CHUNK_BYTES)
            if not chunk:
                break
            dst.write(chunk)
            await dst.drain()
    except (OSError, asyncio.CancelledError):
        pass
    finally:
        with contextlib.suppress(OSError):
            if dst.can_write_eof():
                dst.write_eof()


class SafeEgressProxy:
    """Loopback HTTP/CONNECT proxy that enforces Issue #49 IP checks per connection and redirect.

    Every request (initial fetch, HTTPS `CONNECT`, plain HTTP request, and HTTP 3xx
    redirect `Location`) is validated via `validate_remote_media_url` + a single DNS
    lookup + `is_public_address` on all resolved IPs, and dialed directly by IP to
    prevent TOCTOU DNS rebinding.
    """

    def __init__(
        self,
        *,
        resolve: HostPortResolver = default_resolve_host,
        dial: Dialer = default_dial,
        io_timeout_seconds: float = _DEFAULT_IO_TIMEOUT_SECONDS,
    ) -> None:
        self._resolve = resolve
        self._dial = dial
        self._io_timeout = io_timeout_seconds
        self._username = "guard"
        self._password = secrets.token_urlsafe(24)
        raw_creds = f"{self._username}:{self._password}".encode()
        self._expected_auth = f"Basic {base64.b64encode(raw_creds).decode('ascii')}"
        self._server: asyncio.Server | None = None
        self._port: int | None = None
        self._blocked_ssrf = False
        self._client_tasks: set[asyncio.Task[None]] = set()

    @property
    def blocked_ssrf(self) -> bool:
        return self._blocked_ssrf

    @property
    def proxy_url(self) -> str:
        if self._port is None:
            raise RuntimeError("SafeEgressProxy is not started")
        return f"http://{self._username}:{self._password}@127.0.0.1:{self._port}"

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._spawn_client_handler,
            host="127.0.0.1",
            port=0,
        )
        sock = self._server.sockets[0]
        self._port = int(sock.getsockname()[1])

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
        for task in list(self._client_tasks):
            task.cancel()
        if self._client_tasks:
            await asyncio.gather(*self._client_tasks, return_exceptions=True)
        if self._server is not None:
            await self._server.wait_closed()
            self._server = None
        self._port = None

    async def __aenter__(self) -> SafeEgressProxy:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    def _spawn_client_handler(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        task = asyncio.create_task(self._handle_client(reader, writer))
        self._client_tasks.add(task)
        task.add_done_callback(self._client_tasks.discard)

    async def _send_error(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        reason: str,
        *,
        extra_headers: str = "",
    ) -> None:
        payload = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"{extra_headers}"
            "Content-Length: 0\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        with contextlib.suppress(OSError):
            writer.write(payload)
            await writer.drain()

    def _is_authorized(self, headers: list[tuple[str, str]]) -> bool:
        for name, value in headers:
            if name.lower() == "proxy-authorization":
                return hmac.compare_digest(value, self._expected_auth)
        return False

    async def _dial_validated_ips(
        self,
        ips: list[str],
        port: int,
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        last_error: OSError | None = None
        for ip in ips:
            try:
                return await asyncio.wait_for(self._dial(ip, port), timeout=self._io_timeout)
            except OSError as exc:
                last_error = exc
        if last_error is not None:
            raise last_error
        raise OSError("No addresses available")

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            try:
                raw_head = await _read_http_head(reader, timeout=self._io_timeout)
            except (asyncio.IncompleteReadError, TimeoutError, ValueError, OSError):
                return

            start_line, headers = _parse_headers(raw_head)
            if not self._is_authorized(headers):
                await self._send_error(
                    writer,
                    407,
                    "Proxy Authentication Required",
                    extra_headers='Proxy-Authenticate: Basic realm="ssrf-guard"\r\n',
                )
                return

            parts = start_line.split(" ")
            if len(parts) != 3:
                await self._send_error(writer, 400, "Bad Request")
                return
            method, target, _version = parts

            if method.upper() == "CONNECT":
                await self._handle_connect(target, reader, writer)
            else:
                await self._handle_http_request(method, target, headers, reader, writer)
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def _handle_connect(
        self,
        authority: str,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        try:
            host, port = _parse_connect_authority(authority)
            synthetic_url = f"https://{_format_host_for_url(host)}:{port}/"
            _, resolved_port, ips = await resolve_and_validate_public_ips(
                synthetic_url,
                resolve=self._resolve,
            )
        except InvalidMediaError:
            self._blocked_ssrf = True
            await self._send_error(client_writer, 403, "Forbidden")
            return
        except OSError:
            await self._send_error(client_writer, 502, "Bad Gateway")
            return

        try:
            up_reader, up_writer = await self._dial_validated_ips(ips, resolved_port)
        except (OSError, TimeoutError):
            await self._send_error(client_writer, 502, "Bad Gateway")
            return

        try:
            client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await client_writer.drain()
            t1 = asyncio.create_task(_pipe_stream(client_reader, up_writer))
            t2 = asyncio.create_task(_pipe_stream(up_reader, client_writer))
            try:
                await asyncio.gather(t1, t2)
            finally:
                for task in (t1, t2):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(t1, t2, return_exceptions=True)
        finally:
            up_writer.close()
            with contextlib.suppress(OSError):
                await up_writer.wait_closed()

    async def _handle_http_request(
        self,
        method: str,
        target: str,
        headers: list[tuple[str, str]],
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        try:
            _, port, ips = await resolve_and_validate_public_ips(target, resolve=self._resolve)
        except InvalidMediaError:
            self._blocked_ssrf = True
            await self._send_error(client_writer, 403, "Forbidden")
            return
        except OSError:
            await self._send_error(client_writer, 502, "Bad Gateway")
            return

        parsed = urlsplit(target)
        origin_path = parsed.path or "/"
        if parsed.query:
            origin_path = f"{origin_path}?{parsed.query}"

        content_length = 0
        forward_headers: list[tuple[str, str]] = []
        has_host = False
        for name, value in headers:
            lower = name.lower()
            if lower in {"proxy-authorization", "proxy-connection", "connection"}:
                continue
            if lower == "host":
                has_host = True
            if lower == "content-length" and value.isdigit():
                content_length = int(value)
            forward_headers.append((name, value))

        if not has_host and parsed.netloc:
            forward_headers.append(("Host", parsed.netloc))
        forward_headers.append(("Connection", "close"))

        request_body = b""
        if content_length > 0:
            try:
                request_body = await asyncio.wait_for(
                    client_reader.readexactly(content_length),
                    timeout=self._io_timeout,
                )
            except (asyncio.IncompleteReadError, TimeoutError, OSError):
                await self._send_error(client_writer, 400, "Bad Request")
                return

        try:
            up_reader, up_writer = await self._dial_validated_ips(ips, port)
        except (OSError, TimeoutError):
            await self._send_error(client_writer, 502, "Bad Gateway")
            return

        try:
            header_lines = [f"{method} {origin_path} HTTP/1.1"]
            header_lines.extend(f"{name}: {value}" for name, value in forward_headers)
            raw_req = ("\r\n".join(header_lines) + "\r\n\r\n").encode("iso-8859-1")
            up_writer.write(raw_req)
            if request_body:
                up_writer.write(request_body)
            await up_writer.drain()

            try:
                resp_head = await _read_http_head(up_reader, timeout=self._io_timeout)
            except (asyncio.IncompleteReadError, TimeoutError, ValueError, OSError):
                await self._send_error(client_writer, 502, "Bad Gateway")
                return

            status_line, resp_headers = _parse_headers(resp_head)
            status_parts = status_line.split(" ", 2)
            status_code = (
                int(status_parts[1])
                if len(status_parts) >= 2 and status_parts[1].isdigit()
                else 0
            )

            if status_code in _REDIRECT_STATUSES:
                location = next(
                    (val for name, val in resp_headers if name.lower() == "location"),
                    None,
                )
                if location:
                    redirect_target = urljoin(target, location)
                    try:
                        await resolve_and_validate_public_ips(
                            redirect_target,
                            resolve=self._resolve,
                        )
                    except InvalidMediaError:
                        self._blocked_ssrf = True
                        await self._send_error(client_writer, 403, "Forbidden")
                        return
                    except OSError:
                        await self._send_error(client_writer, 502, "Bad Gateway")
                        return

            client_writer.write(resp_head)
            await client_writer.drain()
            await _pipe_stream(up_reader, client_writer)
        finally:
            up_writer.close()
            with contextlib.suppress(OSError):
                await up_writer.wait_closed()
