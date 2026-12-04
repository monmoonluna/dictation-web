"""Rate limiting (task 7.6): login and job submission.

The limiter is exercised three ways: the window rule on the in-memory adapter,
the Redis adapter against a stand-in client (the real one is in
tests/integration/test_redis_rate_limiter.py), and the two endpoints.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.dependencies.auth import get_audit_log, get_current_user, get_user_repository
from app.api.dependencies.jobs import get_command_queue, get_job_repository, get_unit_of_work
from app.api.dependencies.rate_limit import RateLimit, get_rate_limiter
from app.api.dependencies.transcription import get_lesson_repository
from app.application.ports.rate_limiter import RateLimitDecision, RateLimiter
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.infrastructure.messaging.fake_command_queue import FakeCommandQueue
from app.infrastructure.rate_limit.in_memory_rate_limiter import InMemoryRateLimiter
from app.infrastructure.rate_limit.redis_rate_limiter import RedisRateLimiter
from app.main import create_app

CREDENTIALS = {"email": "learner@example.com", "password": "password123"}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# --- the window rule ---------------------------------------------------------


async def test_calls_within_the_limit_pass_and_the_next_is_refused() -> None:
    limiter = InMemoryRateLimiter(Clock())

    decisions = [await limiter.hit("k", limit=3, window_seconds=60) for _ in range(4)]

    assert [d.allowed for d in decisions] == [True, True, True, False]
    assert decisions[3].retry_after_seconds == 60


async def test_the_window_opens_at_the_first_call_and_does_not_slide() -> None:
    clock = Clock()
    limiter = InMemoryRateLimiter(clock)
    await limiter.hit("k", limit=1, window_seconds=60)

    clock.now += 45
    refused = await limiter.hit("k", limit=1, window_seconds=60)
    clock.now += 14.5
    still_refused = await limiter.hit("k", limit=1, window_seconds=60)
    clock.now += 0.5
    allowed_again = await limiter.hit("k", limit=1, window_seconds=60)

    assert (refused.allowed, refused.retry_after_seconds) == (False, 15)
    # Refused calls did not push the end of the window back.
    assert (still_refused.allowed, still_refused.retry_after_seconds) == (False, 1)
    assert allowed_again.allowed is True


async def test_keys_are_counted_apart() -> None:
    limiter = InMemoryRateLimiter(Clock())
    await limiter.hit("a", limit=1, window_seconds=60)

    assert (await limiter.hit("a", limit=1, window_seconds=60)).allowed is False
    assert (await limiter.hit("b", limit=1, window_seconds=60)).allowed is True


# --- the Redis adapter, against a stand-in ----------------------------------


class ScriptedRedis:
    def __init__(self, reply: list[int] | Exception) -> None:
        self.reply = reply
        self.calls: list[tuple[object, ...]] = []

    async def eval(self, script: str, numkeys: int, *args: object) -> list[int]:
        self.calls.append((numkeys, *args))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_both_adapters_implement_the_port() -> None:
    assert issubclass(RedisRateLimiter, RateLimiter)
    assert issubclass(InMemoryRateLimiter, RateLimiter)


async def test_the_redis_adapter_sends_one_key_and_the_window() -> None:
    client = ScriptedRedis([1, 60])

    decision = await RedisRateLimiter(client).hit("ratelimit:login:abc", 5, 60)  # type: ignore[arg-type]

    assert decision == RateLimitDecision(allowed=True)
    assert client.calls == [(1, "ratelimit:login:abc", 60)]


async def test_the_redis_adapter_refuses_past_the_limit_with_the_time_left() -> None:
    client = ScriptedRedis([6, 42])

    decision = await RedisRateLimiter(client).hit("k", 5, 60)  # type: ignore[arg-type]

    assert decision == RateLimitDecision(allowed=False, retry_after_seconds=42)


@pytest.mark.parametrize("failure", [RedisConnectionError("down"), OSError("no route")])
async def test_redis_being_down_lets_the_call_through_and_logs_it(failure, caplog) -> None:
    client = ScriptedRedis(failure)

    decision = await RedisRateLimiter(client).hit("k", 5, 60)  # type: ignore[arg-type]

    assert decision.allowed is True
    assert "rate limiter unavailable" in caplog.text


# --- the limit object --------------------------------------------------------


class CountingLimiter(RateLimiter):
    def __init__(self) -> None:
        self.keys: list[str] = []

    async def hit(self, key: str, limit: int, window_seconds: int) -> RateLimitDecision:
        self.keys.append(key)
        return RateLimitDecision(allowed=True)


async def test_a_limit_of_zero_is_off_and_never_asks_the_limiter() -> None:
    limiter = CountingLimiter()

    await RateLimit(limiter, "login", limit=0, window_seconds=60).check("anyone")

    assert limiter.keys == []


async def test_the_key_holds_the_scope_and_a_hash_never_the_subject() -> None:
    limiter = CountingLimiter()

    await RateLimit(limiter, "login", limit=5, window_seconds=60).check(
        "10.0.0.1|learner@example.com"
    )

    [key] = limiter.keys
    assert key.startswith("ratelimit:login:")
    assert "learner" not in key
    assert len(key) == len("ratelimit:login:") + 32


# --- POST /auth/login --------------------------------------------------------


@pytest.fixture
def login_client(monkeypatch) -> TestClient:
    return make_login_client(monkeypatch, pair_limit=3)


def make_login_client(monkeypatch, *, pair_limit: int, address_limit: int = 100) -> TestClient:
    monkeypatch.setenv("RATE_LIMIT_LOGIN_ATTEMPTS", str(pair_limit))
    monkeypatch.setenv("RATE_LIMIT_LOGIN_ADDRESS_ATTEMPTS", str(address_limit))
    monkeypatch.setenv("RATE_LIMIT_LOGIN_WINDOW_SECONDS", "60")
    app = create_app()
    users = InMemoryUserRepository()
    limiter = InMemoryRateLimiter()
    audit = InMemoryAuditLog()
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_audit_log] = lambda: audit
    client = TestClient(app)
    client.post("/api/v1/auth/register", json=CREDENTIALS)
    return client


def wrong_password(email: str = CREDENTIALS["email"]) -> dict[str, str]:
    return {"email": email, "password": "not-the-password"}


def test_the_fourth_login_in_a_window_is_429_with_retry_after(login_client) -> None:
    statuses = [
        login_client.post("/api/v1/auth/login", json=wrong_password()).status_code for _ in range(3)
    ]
    response = login_client.post("/api/v1/auth/login", json=wrong_password())

    assert statuses == [401, 401, 401]
    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "TOO_MANY_REQUESTS"
    assert 1 <= int(response.headers["Retry-After"]) <= 60


def test_the_right_password_is_refused_too_once_the_limit_is_reached(login_client) -> None:
    """Otherwise the limit would not slow a guesser down at all: the guess
    that is right would still get through."""
    for _ in range(3):
        login_client.post("/api/v1/auth/login", json=wrong_password())

    response = login_client.post("/api/v1/auth/login", json=CREDENTIALS)

    assert response.status_code == 429
    assert "access_token" not in response.text


def test_one_email_being_limited_leaves_another_alone(login_client) -> None:
    for _ in range(4):
        login_client.post("/api/v1/auth/login", json=wrong_password())

    other = login_client.post("/api/v1/auth/login", json=wrong_password("other@example.com"))

    assert other.status_code == 401


def test_rotating_emails_still_hits_the_address_limit(monkeypatch) -> None:
    client = make_login_client(monkeypatch, pair_limit=100, address_limit=3)

    responses = [
        client.post(
            "/api/v1/auth/login",
            json=wrong_password(f"account{index}@example.com"),
        )
        for index in range(4)
    ]

    assert [response.status_code for response in responses] == [401, 401, 401, 429]
    assert responses[-1].json()["detail"]["code"] == "TOO_MANY_REQUESTS"


def test_one_limited_email_does_not_consume_the_shared_address_budget(monkeypatch) -> None:
    client = make_login_client(monkeypatch, pair_limit=10, address_limit=100)
    other_credentials = {"email": "other@example.com", "password": "password123"}
    assert client.post("/api/v1/auth/register", json=other_credentials).status_code == 201

    responses = [client.post("/api/v1/auth/login", json=wrong_password()) for _ in range(100)]
    other_login = client.post("/api/v1/auth/login", json=other_credentials)

    assert [response.status_code for response in responses] == [401] * 10 + [429] * 90
    assert other_login.status_code == 200


def test_the_email_is_counted_whatever_its_case(login_client) -> None:
    for _ in range(3):
        login_client.post("/api/v1/auth/login", json=wrong_password())

    response = login_client.post("/api/v1/auth/login", json=wrong_password("Learner@Example.com"))

    assert response.status_code == 429


def test_a_body_that_fails_validation_is_not_counted(login_client) -> None:
    for _ in range(5):
        assert login_client.post("/api/v1/auth/login", json={"email": "nope"}).status_code == 422

    assert login_client.post("/api/v1/auth/login", json=CREDENTIALS).status_code == 200


def test_login_is_not_limited_when_the_limit_is_zero(monkeypatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_LOGIN_ATTEMPTS", "0")
    monkeypatch.setenv("RATE_LIMIT_LOGIN_ADDRESS_ATTEMPTS", "0")
    app = create_app()
    users = InMemoryUserRepository()
    limiter = InMemoryRateLimiter()
    audit = InMemoryAuditLog()
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_audit_log] = lambda: audit
    client = TestClient(app)

    statuses = {
        client.post("/api/v1/auth/login", json=wrong_password()).status_code for _ in range(15)
    }

    assert statuses == {401}


def test_a_401_keeps_its_www_authenticate_header(client) -> None:
    """The handler used to drop the headers of an error that already had a
    code, which would have cost the 429 its Retry-After as well."""
    response = client.get("/api/v1/users/me")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


# --- POST /lessons/{id}/jobs -------------------------------------------------


def a_user() -> User:
    return User(
        id=uuid.uuid4(),
        email=Email(f"{uuid.uuid4().hex[:8]}@example.com"),
        password_hash=PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60),
    )


def test_job_submissions_are_limited_per_user(monkeypatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_JOB_SUBMISSIONS", "2")
    limiter = InMemoryRateLimiter()
    lessons, jobs = InMemoryLessonRepository(), InMemoryJobRepository()

    def client_for(user: User) -> TestClient:
        app = create_app()
        app.dependency_overrides[get_lesson_repository] = lambda: lessons
        app.dependency_overrides[get_job_repository] = lambda: jobs
        app.dependency_overrides[get_command_queue] = lambda: FakeCommandQueue()
        app.dependency_overrides[get_unit_of_work] = lambda: InMemoryUnitOfWork()
        app.dependency_overrides[get_rate_limiter] = lambda: limiter
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app)

    first, second = client_for(a_user()), client_for(a_user())
    path = f"/api/v1/lessons/{uuid.uuid4()}/jobs"

    statuses = [first.post(path).status_code for _ in range(3)]
    limited = first.post(path)

    # The lesson does not exist, so a call that is let through answers 404.
    assert statuses == [404, 404, 429]
    assert limited.json()["detail"]["code"] == "TOO_MANY_REQUESTS"
    assert "Retry-After" in limited.headers
    assert second.post(path).status_code == 404
