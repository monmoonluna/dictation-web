"""End-to-end HTTP smoke test for practice endpoints."""

import argparse
from collections.abc import Callable
from dataclasses import dataclass

import httpx

LESSON_A1_ID = "00000000-0000-0000-0000-0000000000a1"


@dataclass(frozen=True)
class CheckResult:
    """Single smoke check outcome."""

    name: str
    passed: bool
    detail: str = ""


def _record(
    results: list[CheckResult],
    name: str,
    condition: bool,
    detail: str = "",
) -> None:
    results.append(CheckResult(name=name, passed=condition, detail=detail))
    label = "PASS" if condition else "FAIL"
    suffix = f" ({detail})" if detail else ""
    print(f"[{label}] {name}{suffix}")


def run_smoke(
    base_url: str,
    token: str,
    lesson_id: str = LESSON_A1_ID,
    transport: httpx.BaseTransport | None = None,
) -> list[CheckResult]:
    """Run full practice flow checks against `base_url` and return per-step results."""
    results: list[CheckResult] = []
    headers = {"Authorization": f"Bearer {token}"}
    base = base_url.rstrip("/")

    with httpx.Client(base_url=base, headers=headers, transport=transport, timeout=15.0) as client:
        strat_res = client.get("/practice/strategies")
        strat_ok = strat_res.status_code == 200 and "word_by_word" in strat_res.json().get(
            "strategies", []
        )
        _record(results, "GET /practice/strategies", strat_ok, f"status={strat_res.status_code}")

        before_res = client.get("/stats/overview")
        before_body = before_res.json() if before_res.status_code == 200 else {}

        start_res = client.post("/practice/sessions", json={"lesson_id": lesson_id})
        start_data = start_res.json() if start_res.status_code == 201 else {}
        sentences = start_data.get("sentences", [])
        start_ok = start_res.status_code == 201 and len(sentences) == 3
        _record(results, "POST /practice/sessions", start_ok, f"status={start_res.status_code}")
        if not start_ok:
            return results

        session_id = start_data["session_id"]
        idx0, idx1, idx2 = sentences[0]["index"], sentences[1]["index"], sentences[2]["index"]

        for level, expected_hints in [
            (1, {"8 words"}),
            (2, {"s** s**** s** s***** b* t** s** s****"}),
            (3, {"she", "sells"}),
        ]:
            hint_res = client.get(
                f"/practice/sessions/{session_id}/hint",
                params={"sentence_index": idx0, "level": level},
            )
            hint_text = hint_res.json().get("text") if hint_res.status_code == 200 else None
            hint_ok = hint_res.status_code == 200 and hint_text in expected_hints
            _record(results, f"GET /hint level={level}", hint_ok, f"status={hint_res.status_code}")

        att1 = client.post(
            f"/practice/sessions/{session_id}/attempts",
            json={"sentence_index": idx0, "typed_text": "she sell sea shells by sea shore"},
        )
        att1_body = att1.json() if att1.status_code == 200 else {}
        att1_ok = (
            att1.status_code == 200
            and abs(att1_body.get("score", -1) - 0.75) < 1e-6
            and att1_body.get("error_summary")
            == {"correct": 6, "wrong": 1, "missing": 1, "extra": 0}
        )
        _record(results, "POST /attempts (golden)", att1_ok, f"score={att1_body.get('score')}")

        skip_res = client.post(
            f"/practice/sessions/{session_id}/skip",
            json={"sentence_index": idx1},
        )
        skip_ok = skip_res.status_code == 200 and skip_res.json().get("status") == "skipped"
        _record(results, "POST /skip", skip_ok, f"status={skip_res.status_code}")

        att3 = client.post(
            f"/practice/sessions/{session_id}/attempts",
            json={"sentence_index": idx2, "typed_text": "I do not know what to say"},
        )
        att3_ok = att3.status_code == 200 and abs(att3.json().get("score", -1) - 1.0) < 1e-6
        _record(results, "POST /attempts (exact)", att3_ok, f"status={att3.status_code}")

        fin_res = client.post(f"/practice/sessions/{session_id}/finish")
        fin_ok = fin_res.status_code == 200 and fin_res.json().get("finished_at") is not None
        _record(results, "POST /finish", fin_ok, f"status={fin_res.status_code}")

        res_res = client.get(f"/practice/sessions/{session_id}/result")
        res_ok = res_res.status_code == 200 and res_res.json().get("session_id") == session_id
        _record(results, "GET /result", res_ok, f"status={res_res.status_code}")

        ov_res = client.get("/stats/overview")
        ov_body = ov_res.json() if ov_res.status_code == 200 else {}
        n0 = int(before_body.get("total_attempts", 0))
        n1 = int(ov_body.get("total_attempts", 0))
        run_sum = float(ov_body.get("average_score", 0.0)) * n1 - (
            float(before_body.get("average_score", 0.0)) * n0
        )
        ov_ok = (
            before_res.status_code == 200
            and ov_res.status_code == 200
            and n1 - n0 == 2
            and int(ov_body.get("skipped_count", 0)) - int(before_body.get("skipped_count", 0)) == 1
            and abs(run_sum - 1.75) < 1e-6
            and ov_body.get("current_streak", 0) >= 1
        )
        _record(results, "GET /stats/overview", ov_ok, f"status={ov_res.status_code}")

        hist_res = client.get("/stats/history")
        hist_body = hist_res.json() if hist_res.status_code == 200 else {}
        hist_ok = hist_res.status_code == 200 and len(hist_body.get("points", [])) >= 1
        _record(results, "GET /stats/history", hist_ok, f"status={hist_res.status_code}")

        mis_res = client.get("/stats/mistakes", params={"limit": 10})
        mis_body = mis_res.json() if mis_res.status_code == 200 else {}
        mistake_words = [m.get("word") for m in mis_body.get("mistakes", [])]
        mis_ok = mis_res.status_code == 200 and "sells" in mistake_words
        _record(results, "GET /stats/mistakes", mis_ok, f"status={mis_res.status_code}")

    return results


def summarize(results: list[CheckResult], printer: Callable[[str], None] = print) -> int:
    """Print summary line and return process exit code (0 = all passed, 1 = any failed)."""
    failed = sum(1 for item in results if not item.passed)
    if failed == 0:
        printer("ALL CHECKS PASSED")
        return 0
    printer(f"{failed} CHECK(S) FAILED")
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Smoke test practice API over HTTP.")
    parser.add_argument("--base-url", default="http://localhost:8000/api/v1")
    parser.add_argument("--token", required=True, help="Bearer access token")
    parser.add_argument("--lesson-id", default=LESSON_A1_ID)
    args = parser.parse_args()

    results = run_smoke(args.base_url, args.token, lesson_id=args.lesson_id)
    raise SystemExit(summarize(results))


if __name__ == "__main__":
    main()
