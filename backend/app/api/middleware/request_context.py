"""Request-scoped context and the one access log line per request."""

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

REQUEST_ID_HEADER = "X-Request-ID"

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
user_id_var: ContextVar[str] = ContextVar("user_id", default="-")

logger = logging.getLogger("app.access")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attaches a request id, then logs how the request ended."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        request_id_var.set(request_id)
        user_id_var.set("-")
        request.state.request_id = request_id

        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - started) * 1000
            logger.exception(
                "%s %s failed after %.1fms",
                request.method,
                request.url.path,
                duration_ms,
            )
            raise

        duration_ms = (time.perf_counter() - started) * 1000
        response.headers[REQUEST_ID_HEADER] = request_id

        logger.info(
            "%s %s -> %s in %.1fms",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response


class ContextFilter(logging.Filter):
    """Puts request_id and user_id on every record so the format can use them."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        record.user_id = user_id_var.get()
        return True


# Matches `password=x`, `"password": "x"`, `token: x` and friends. Matching a
# key followed by a value rather than the bare word keeps the access log line
# for POST /users/me/password readable.
SECRET_PATTERN = re.compile(
    r"(password|token|authorization|secret|api[_-]?key)[\"']?\s*[=:]\s*\S+",
    re.IGNORECASE,
)


class RedactingFilter(logging.Filter):
    """Last line of defence against a credential reaching the log.

    Nothing should log a password in the first place; this turns a mistake
    into a visible marker instead of a silent leak.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if SECRET_PATTERN.search(message):
            record.msg = SECRET_PATTERN.sub(lambda match: f"{match.group(1)}=[REDACTED]", message)
            record.args = ()
        return True


def configure_logging(level: str, log_sql: bool = False) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s [%(request_id)s] [user=%(user_id)s] %(name)s: %(message)s"
        )
    )
    handler.addFilter(ContextFilter())
    handler.addFilter(RedactingFilter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())

    # Statement logging goes through the handler above, so it carries the
    # request id and passes the redacting filter.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO if log_sql else logging.WARNING)
