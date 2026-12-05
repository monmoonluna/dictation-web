"""Live API-to-worker-to-practice flows; TEST_DATABASE_URL must be disposable."""

import asyncio
import os
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.api.dependencies.jobs import get_command_queue
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.database import models  # noqa: F401 (registers every model)
from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer
from app.infrastructure.messaging.queue_client import get_queue_client
from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue
from app.main import create_app
from app.worker.__main__ import build_worker

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL")
JOB_COUNT = 12

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (TEST_DATABASE_URL and TEST_REDIS_URL),
        reason="TEST_DATABASE_URL and TEST_REDIS_URL are both needed",
    ),
]


@dataclass
class LiveApi:
    app: FastAPI
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    queue_name: str


@pytest.fixture
def live_api() -> Iterator[LiveApi]:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)

    async def reset_database() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)

    asyncio.run(reset_database())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    queue_name = f"test:api-flow:{uuid.uuid4()}"
    app = create_app()

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def override_queue_client() -> AsyncIterator[Redis]:
        client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
        try:
            yield client
        finally:
            await client.aclose()

    def override_command_queue(
        client: Redis = Depends(get_queue_client),
    ) -> RedisCommandQueue:
        return RedisCommandQueue(client, queue_name)

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_queue_client] = override_queue_client
    app.dependency_overrides[get_command_queue] = override_command_queue

    try:
        yield LiveApi(app, engine, session_factory, queue_name)
    finally:
        app.dependency_overrides.clear()

        async def cleanup() -> None:
            redis = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
            try:
                await redis.delete(queue_name)
            finally:
                await redis.aclose()
                await engine.dispose()

        asyncio.run(cleanup())


def register_and_login(client: TestClient) -> tuple[str, dict[str, str]]:
    email = f"flow-{uuid.uuid4()}@example.com"
    credentials = {"email": email, "password": "valid-password-123"}
    registered = client.post(
        "/api/v1/auth/register",
        json={**credentials, "full_name": "Flow Learner"},
    )
    assert registered.status_code == 201, registered.text

    logged_in = client.post("/api/v1/auth/login", json=credentials)
    assert logged_in.status_code == 200, logged_in.text
    return email, {"Authorization": f"Bearer {logged_in.json()['access_token']}"}


def create_lesson(client, headers: dict[str, str], title: str) -> str:
    response = client.post(
        "/api/v1/lessons",
        headers=headers,
        json={
            "title": title,
            "source_type": "youtube",
            "media_path": "https://www.youtube.com/watch?v=integration-fixture",
            "language": "en",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def process_jobs(live_api: LiveApi, count: int) -> int:
    redis = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    try:
        worker = build_worker(
            live_api.session_factory,
            redis,
            live_api.queue_name,
            poll_seconds=0,
            preparer=FakeMediaPreparer(),
            transcriber=FakeTranscriber(),
        )
        processed = 0
        for _ in range(count):
            if await worker.run_once():
                processed += 1
        return processed
    finally:
        await redis.aclose()


def test_register_lesson_worker_practice_and_stats_flow(live_api: LiveApi) -> None:
    with TestClient(live_api.app) as client:
        _, headers = register_and_login(client)
        lesson_id = create_lesson(client, headers, "End-to-end integration lesson")

        submitted = client.post(
            f"/api/v1/lessons/{lesson_id}/jobs",
            headers=headers,
        )
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]

        assert asyncio.run(process_jobs(live_api, 1)) == 1

        job = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        lesson = client.get(f"/api/v1/lessons/{lesson_id}", headers=headers)
        assert job.status_code == 200, job.text
        assert job.json()["status"] == "DONE"
        assert lesson.status_code == 200, lesson.text
        assert lesson.json()["status"] == "ready"
        assert lesson.json()["sentences"]

        started = client.post(
            "/api/v1/practice/sessions",
            headers=headers,
            json={"lesson_id": lesson_id},
        )
        assert started.status_code == 201, started.text
        session_id = started.json()["session_id"]
        sentence = lesson.json()["sentences"][0]

        attempt = client.post(
            f"/api/v1/practice/sessions/{session_id}/attempts",
            headers=headers,
            json={
                "sentence_index": sentence["index"],
                "typed_text": sentence["text"],
            },
        )
        assert attempt.status_code == 200, attempt.text
        assert attempt.json()["score"] == pytest.approx(1.0)

        finished = client.post(
            f"/api/v1/practice/sessions/{session_id}/finish",
            headers=headers,
        )
        assert finished.status_code == 200, finished.text

        overview = client.get("/api/v1/stats/overview", headers=headers)
        history = client.get("/api/v1/stats/history", headers=headers)
        assert overview.status_code == 200, overview.text
        assert overview.json()["total_attempts"] == 1
        assert overview.json()["finished_sessions"] == 1
        assert history.status_code == 200, history.text
        assert history.json()["points"]


@pytest.mark.asyncio
async def test_twelve_jobs_can_be_submitted_concurrently(
    live_api: LiveApi,
    record_property: Callable[[str, object], None],
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=live_api.app),
        base_url="http://test",
    ) as client:
        email = f"parallel-{uuid.uuid4()}@example.com"
        credentials = {"email": email, "password": "valid-password-123"}
        registered = await client.post(
            "/api/v1/auth/register",
            json={**credentials, "full_name": "Parallel Learner"},
        )
        assert registered.status_code == 201, registered.text
        logged_in = await client.post("/api/v1/auth/login", json=credentials)
        assert logged_in.status_code == 200, logged_in.text
        headers = {"Authorization": f"Bearer {logged_in.json()['access_token']}"}

        lesson_ids = []
        for index in range(JOB_COUNT):
            lesson_id = await client.post(
                "/api/v1/lessons",
                headers=headers,
                json={
                    "title": f"Parallel lesson {index}",
                    "source_type": "youtube",
                    "media_path": "https://www.youtube.com/watch?v=integration-fixture",
                    "language": "en",
                },
            )
            assert lesson_id.status_code == 201, lesson_id.text
            lesson_ids.append(lesson_id.json()["id"])

        started_at = time.perf_counter()
        responses = await asyncio.gather(
            *(
                client.post(f"/api/v1/lessons/{lesson_id}/jobs", headers=headers)
                for lesson_id in lesson_ids
            )
        )
        elapsed_seconds = time.perf_counter() - started_at
        record_property("parallel_job_submission_count", JOB_COUNT)
        record_property("parallel_job_submission_seconds", elapsed_seconds)

        assert elapsed_seconds < 20, (
            f"{JOB_COUNT} concurrent job submissions took {elapsed_seconds:.2f}s"
        )
        assert all(response.status_code == 202 for response in responses), [
            response.text for response in responses if response.status_code != 202
        ]
        job_ids = [response.json()["job_id"] for response in responses]

    redis = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    try:
        assert await redis.llen(live_api.queue_name) == JOB_COUNT
    finally:
        await redis.aclose()

    assert await process_jobs(live_api, JOB_COUNT) == JOB_COUNT

    async with AsyncClient(
        transport=ASGITransport(app=live_api.app),
        base_url="http://test",
    ) as client:
        jobs = await asyncio.gather(
            *(
                client.get(f"/api/v1/jobs/{job_id}", headers=headers)
                for job_id in job_ids
            )
        )

    assert all(response.status_code == 200 for response in jobs), [
        response.text for response in jobs if response.status_code != 200
    ]
    assert [response.json()["status"] for response in jobs] == ["DONE"] * JOB_COUNT

    redis = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    try:
        assert await redis.llen(live_api.queue_name) == 0
    finally:
        await redis.aclose()
