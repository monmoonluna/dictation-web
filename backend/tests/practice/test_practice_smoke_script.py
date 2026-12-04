"""Unit tests for scripts.smoke_practice using httpx.MockTransport."""

import json
from uuid import uuid4

import httpx

from scripts.smoke_practice import run_smoke, summarize


def test_smoke_practice_passes_with_expected_responses() -> None:
    session_id = str(uuid4())

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/practice/strategies"):
            return httpx.Response(
                200, json={"strategies": ["word_by_word"], "default": "word_by_word"}
            )
        if path.endswith("/practice/sessions"):
            return httpx.Response(
                201,
                json={
                    "session_id": session_id,
                    "sentences": [{"index": 0}, {"index": 1}, {"index": 2}],
                },
            )
        if path.endswith("/hint"):
            level = int(request.url.params["level"])
            texts = {
                1: "8 words",
                2: "s** s**** s** s***** b* t** s** s****",
                3: "sells",
            }
            return httpx.Response(
                200, json={"level": level, "text": texts[level], "hints_used": level}
            )
        if path.endswith("/attempts"):
            body = json.loads(request.content.decode())
            if body["sentence_index"] == 0:
                return httpx.Response(
                    200,
                    json={
                        "score": 0.75,
                        "error_summary": {"correct": 6, "wrong": 1, "missing": 1, "extra": 0},
                    },
                )
            return httpx.Response(200, json={"score": 1.0})
        if path.endswith("/skip"):
            return httpx.Response(200, json={"status": "skipped", "score": 0.0})
        if path.endswith("/finish"):
            return httpx.Response(
                200, json={"session_id": session_id, "finished_at": "2026-11-28T00:00:00Z"}
            )
        if path.endswith("/result"):
            return httpx.Response(200, json={"session_id": session_id})
        if path.endswith("/stats/overview"):
            return httpx.Response(
                200,
                json={
                    "total_attempts": 2,
                    "skipped_count": 1,
                    "average_score": 0.875,
                    "best_score": 1.0,
                    "total_sessions": 1,
                    "finished_sessions": 1,
                    "current_streak": 1,
                    "longest_streak": 1,
                },
            )
        if path.endswith("/stats/history"):
            return httpx.Response(
                200,
                json={"points": [{"date": "2026-11-28", "average_score": 0.875, "attempts": 2}]},
            )
        if path.endswith("/stats/mistakes"):
            return httpx.Response(
                200,
                json={
                    "mistakes": [{"word": "sells", "count": 1, "top_error_type": "wrong"}],
                    "error_breakdown": {"wrong": 1, "missing": 0, "extra": 0},
                },
            )
        return httpx.Response(404)

    results = run_smoke(
        "http://test/api/v1",
        "dummy-token",
        transport=httpx.MockTransport(handler),
    )
    assert len(results) == 13
    assert summarize(results) == 0
