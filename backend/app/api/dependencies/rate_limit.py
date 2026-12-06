"""Rate limits for the calls worth abusing (task 7.6).

- `POST /auth/login`: every call is a password guess.
- `POST /lessons/{id}/jobs` and `POST /jobs/{id}/retry`: every call can start a
  transcription, the most expensive thing this system does. One shared count.
- `GET /jobs/{id}/events`: every open stream reads the database once a second.

A limit of 0 turns that limit off.
"""

import hashlib
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis

from app.application.ports.rate_limiter import RateLimiter
from app.infrastructure.config.settings import Settings, get_settings
from app.infrastructure.messaging.queue_client import get_queue_client
from app.infrastructure.rate_limit.redis_rate_limiter import RedisRateLimiter


def get_rate_limiter(client: Annotated[Redis, Depends(get_queue_client)]) -> RateLimiter:
    return RedisRateLimiter(client)


class RateLimit:
    """One named limit. `check(subject)` counts a call or raises 429."""

    def __init__(self, limiter: RateLimiter, scope: str, limit: int, window_seconds: int) -> None:
        self._limiter = limiter
        self._scope = scope
        self._limit = limit
        self._window_seconds = window_seconds

    async def check(self, subject: str) -> None:
        if self._limit <= 0:
            return

        # Hashed: the subject may hold an email address, which has no business
        # sitting in Redis key names, and a hash keeps the key a fixed length.
        digest = hashlib.sha256(subject.encode("utf-8")).hexdigest()[:32]
        decision = await self._limiter.hit(
            f"ratelimit:{self._scope}:{digest}", self._limit, self._window_seconds
        )
        if decision.allowed:
            return

        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "TOO_MANY_REQUESTS",
                "message": f"Too many requests. Try again in {decision.retry_after_seconds}s",
            },
            headers={"Retry-After": str(decision.retry_after_seconds)},
        )


def client_address(request: Request) -> str:
    """The peer the connection came from.

    Not `X-Forwarded-For`: the API is reached directly (the frontend's nginx
    serves files and proxies nothing), so that header would be whatever the
    caller chose to send, and a limit keyed on it could be dodged at will.
    """
    return request.client.host if request.client else "unknown"


def get_login_rate_limit(
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RateLimit:
    return RateLimit(
        limiter,
        "login",
        settings.rate_limit_login_attempts,
        settings.rate_limit_login_window_seconds,
    )


def get_login_address_rate_limit(
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RateLimit:
    return RateLimit(
        limiter,
        "login-address",
        settings.rate_limit_login_address_attempts,
        settings.rate_limit_login_window_seconds,
    )


def get_job_rate_limit(
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RateLimit:
    return RateLimit(
        limiter,
        "jobs",
        settings.rate_limit_job_submissions,
        settings.rate_limit_job_window_seconds,
    )


def get_job_stream_rate_limit(
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RateLimit:
    return RateLimit(
        limiter,
        "job-streams",
        settings.rate_limit_job_streams,
        settings.rate_limit_job_stream_window_seconds,
    )


LoginRateLimitDep = Annotated[RateLimit, Depends(get_login_rate_limit)]
LoginAddressRateLimitDep = Annotated[RateLimit, Depends(get_login_address_rate_limit)]
JobRateLimitDep = Annotated[RateLimit, Depends(get_job_rate_limit)]
JobStreamRateLimitDep = Annotated[RateLimit, Depends(get_job_stream_rate_limit)]
