# Practice & Scoring Design Specification (Module M5 + M6)

**Owner:** Member D (Backend Practice/Scoring)  
**Architecture:** Hexagonal Architecture (Ports & Adapters)  
**Patterns:** Strategy, Facade, Builder  

---

## 1. Design Decisions (v1)

| # | Topic | Decision |
|---|---|---|
| 1 | `ScoringStrategy` Port | Keep `async def calculate(reference: str, hypothesis: str) -> ScoringResult(score, details)` as defined in `app/domain/ports/scoring_strategy.py`. |
| 2 | Text Normalization | Applied **before** calling `ScoringStrategy` (in `SubmitAttempt`). Strategies compare already-normalized strings and split words using `.split()`. |
| 3 | Score Scale | `score` is in `[0.0, 1.0]`. API also returns `score_percent` (`round(score * 100)`). |
| 4 | Multiple Attempts | Learners can retry a sentence multiple times; all attempts are persisted. Lesson total score uses the **latest** attempt per sentence. Skipped or unattempted sentences count as `0.0`. |
| 5 | Lesson Total Score | Average score across **all sentences in the lesson** (not only attempted ones). |
| 6 | Scoring Formulas | `exact_match`: `1.0` or `0.0`. `levenshtein`: `1 - dist / max(len_ref, len_hyp)` (char-level). `wer`: `max(0.0, 1 - (S + D + I) / N)`. `word_by_word`: `correct / max(N_ref, N_hyp)`. `cer` *(planned — Branch 6)*: `max(0.0, 1 - dist / len_ref)` (char-level). Both empty = `1.0`; empty reference with non-empty hypothesis = `0.0`. |
| 7 | Word Diff Operations | `correct`, `wrong` (substitution), `missing` (deletion), `extra` (insertion). |
| 8 | Default Strategy | `word_by_word` (ideal for per-word color highlighting). Learners can choose another strategy via API. |
| 9 | Strategy Auto-Registration | `@scoring_strategy("name")` decorator + automatic package scan. Adding a new strategy = 1 new file, 0 edits to existing files (Open/Closed Principle). |
| 10 | Hints | Built from normalized text. Level 1: `"<N> words"`. Level 2: first letter + asterisks (`s** s****`). Level 3: first non-correct `reference` word from latest diff (or first word if none). Each call increments `hints_used` for that sentence in the session. |
| 11 | Access Control | Sessions belong to the creator `user_id`. Access by another user returns `404 SESSION_NOT_FOUND`. Lessons follow `is_readable_by` (`owner_id` or `public`), returning `404 LESSON_NOT_FOUND` otherwise. |
| 12 | Statistics Timezone | **UTC**. Streak counts consecutive UTC dates with at least one `submitted` attempt (`skipped` excluded). If today has no submission yet, a streak ending yesterday remains active. |
| 13 | Cloze Mode | Supported. `mode: "full" \| "cloze"` returns `cloze_indexes` (0-based indexes over raw whitespace-delimited tokens) in practice responses (`[]` for `"full"`). Invalid modes return `422 MODE_NOT_SUPPORTED`. |
| 14 | Attempt `hints_used` | Tracks hints requested for that sentence in the session up to submission time via `practice_sessions.hint_counts`. |

---

## 2. Database Design (ERD)

```mermaid
erDiagram
    users ||--o{ practice_sessions : "has"
    users ||--o{ attempts : "makes"
    practice_sessions ||--o{ attempts : "contains"
    attempts ||--o{ attempt_word_errors : "has"

    users {
        uuid id PK
    }
    practice_sessions {
        uuid id PK
        uuid user_id FK
        uuid lesson_id "FK to lessons added in integration"
        varchar mode
        varchar strategy_name
        varchar difficulty "nullable"
        jsonb hint_counts "sentence_id to count"
        timestamptz started_at
        timestamptz finished_at "nullable"
        float total_score "nullable"
    }
    attempts {
        uuid id PK
        uuid session_id FK
        uuid user_id FK
        uuid sentence_id "FK to sentences added in integration"
        text reference_text
        text typed_text
        float score
        varchar strategy_name
        varchar status
        int hints_used
        jsonb word_diff
        timestamptz created_at
    }
    attempt_word_errors {
        uuid id PK
        uuid attempt_id FK
        varchar expected_word "nullable"
        varchar typed_word "nullable"
        varchar error_type
    }
```

### Table Notes & Constraints
- All `id` columns are `UUID` generated in the domain layer (`uuid4`). `started_at` and `created_at` have `server_default=func.now()`.
- `mode`, `status`, and `error_type` use `VARCHAR` instead of Postgres `ENUM` to avoid migration friction.
- `practice_sessions.hint_counts` stores `{sentence_index: count}` as JSONB.
- `attempts.user_id` is denormalized from `practice_sessions` so stats queries do not require extra joins.
- `attempts.reference_text` is a snapshot of the expected text so history remains accurate if the lesson is edited later.
- `attempts.word_diff` stores the full diff JSONB for result rendering; `attempt_word_errors` stores only non-`correct` words for fast mistake aggregation.
- Constraints: `ck_attempts_score_range` (`score BETWEEN 0 AND 1`). Foreign keys to `users` and `practice_sessions` use `ON DELETE CASCADE`; foreign keys to `lessons.id` use `ON DELETE SET NULL` so deleting a lesson preserves learners' attempt history and `reference_text` snapshots.
- Indexes:
  - `ix_practice_sessions_user_started` on `practice_sessions (user_id, started_at)`
  - `ix_attempts_user_created` on `attempts (user_id, created_at)`
  - `ix_attempts_session_sentence_created` on `attempts (session_id, sentence_index, created_at)`
  - `ix_attempt_word_errors_attempt` on `attempt_word_errors (attempt_id)`
  - `ix_attempt_word_errors_expected` on `attempt_word_errors (expected_word)`

---

## 3. Shared Domain Signatures (Summary)

- `WordOp(StrEnum)`: `correct`, `wrong`, `missing`, `extra`
- `WordDiffItem(op, expected, actual, position)`
- `WordAligner.align(reference, hypothesis) -> list[WordDiffItem]` & `count_ops(diff) -> dict[str, int]`
- `levenshtein_distance[T](a: Sequence[T], b: Sequence[T]) -> int`
- `TextNormalizer(options)` with `.normalize(text) -> str` and `.tokenize(text) -> list[str]`
- `@scoring_strategy(name)` & `ScoringStrategyRegistry.create(name)` / `.available()`
- `PracticeError` subclasses with `.code`: `SESSION_NOT_FOUND`, `SENTENCE_NOT_FOUND`, `SESSION_FINISHED`, `UNKNOWN_STRATEGY`, `LESSON_EMPTY`, `MODE_NOT_SUPPORTED`, `INCOMPLETE_FEEDBACK`

### Strategy `details` Keys

| Strategy | `details` Keys |
|---|---|
| `exact_match` | `exact` |
| `levenshtein` | `distance`, `max_length` |
| `wer` | `wer`, `substitutions`, `deletions`, `insertions`, `reference_words` |
| `word_by_word` | `correct`, `wrong`, `missing`, `extra` |
| `cer` | `distance`, `reference_chars` |

---

## 4. Golden Test Case

- Reference: `She sells sea shells by the sea shore.` → normalized: `she sells sea shells by the sea shore` (8 words, 37 chars)
- Hypothesis: `she sell sea shells by sea shore` → normalized: `she sell sea shells by sea shore` (7 words, 32 chars)
- Expected Scores:
  - `exact_match`: `0.0` (`exact=0`)
  - `levenshtein`: `1 - 5/37 ≈ 0.8649` (`distance=5`, `max_length=37`)
  - `wer`: `0.75` (`wer=0.25`, `substitutions=1`, `deletions=1`, `insertions=0`, `reference_words=8`)
  - `word_by_word`: `0.75` (`correct=6`, `wrong=1`, `missing=1`, `extra=0`)
- Expected Hints: Level 1 = `"8 words"`, Level 2 = `"s** s**** s** s***** b* t** s** s****"`, Level 3 = `"sells"`

---

## 5. API Contract v1 (Prefix: `/api/v1`)

All endpoints require an authenticated user.

| Method | Path | Request / Query | Response |
|---|---|---|---|
| `POST` | `/lessons/{lesson_id}/attempts` | `sentence_index`, `typed_text`, `mode="full"`, `strategy="word_by_word"`, `difficulty?`, `session_id?` | `201` attempt scoring, diff, and `cloze_indexes` |
| `GET` | `/lessons/{lesson_id}/attempts` | — | `200` caller's attempt history for the lesson |
| `POST` | `/practice/sessions` | `lesson_id`, `mode="full"`, `strategy="word_by_word"`, `difficulty?` | `201` session + sentences (`index`, `start_seconds`, `end_seconds`, `cloze_indexes`; reference `text` omitted) |
| `POST` | `/practice/sessions/{id}/attempts` | `sentence_index`, `typed_text` | `200` attempt scoring, diff, and `cloze_indexes` |
| `POST` | `/practice/sessions/{id}/skip` | `sentence_index` | `200` `{attempt_id, sentence_index, score: 0, status: "skipped"}` |
| `GET` | `/practice/sessions/{id}/hint` | `sentence_index`, `level` (1–3) | `200` `{level, text, hints_used}` |
| `POST` | `/practice/sessions/{id}/finish` | — | `200` full session result |
| `GET` | `/practice/sessions/{id}/result` | — | `200` full session result |
| `GET` | `/practice/strategies` | — | `200` `{strategies: [...], default: "word_by_word"}` |
| `GET` | `/stats/me` | — | `200` overview metrics & streaks |
| `GET` | `/stats/overview` | — | `200` overview metrics |
| `GET` | `/stats/history` | `from?`, `to?`, `lesson_id?` | `200` daily average scores |
| `GET` | `/stats/mistakes` | `limit=20` (1–100), `error_type?` | `200` top mistakes & breakdown |

### Sample Payloads

**`POST /practice/sessions/{id}/attempts` response:**
```json
{
  "attempt_id": "11111111-1111-1111-1111-111111111111",
  "lesson_id": "00000000-0000-0000-0000-0000000000a1",
  "sentence_index": 0,
  "score": 0.75,
  "score_percent": 75,
  "strategy": "word_by_word",
  "status": "submitted",
  "word_diff": [
    {"op": "correct", "expected": "she",    "actual": "she",    "position": 0},
    {"op": "wrong",   "expected": "sells",  "actual": "sell",   "position": 1},
    {"op": "correct", "expected": "sea",    "actual": "sea",    "position": 2},
    {"op": "correct", "expected": "shells", "actual": "shells", "position": 3},
    {"op": "correct", "expected": "by",     "actual": "by",     "position": 4},
    {"op": "missing", "expected": "the",    "actual": null,     "position": 5},
    {"op": "correct", "expected": "sea",    "actual": "sea",    "position": 6},
    {"op": "correct", "expected": "shore",  "actual": "shore",  "position": 7}
  ],
  "error_summary": {"correct": 6, "wrong": 1, "missing": 1, "extra": 0},
  "details": {"correct": 6, "wrong": 1, "missing": 1, "extra": 0},
  "hints_used": 0
}
```

**`POST /practice/sessions/{id}/finish` & `GET /practice/sessions/{id}/result` response:**
```json
{
  "session_id": "22222222-2222-2222-2222-222222222222",
  "lesson_id": "00000000-0000-0000-0000-0000000000a1",
  "strategy": "word_by_word",
  "total_score": 0.62,
  "total_score_percent": 62,
  "finished_at": "2026-12-01T10:00:00Z",
  "sentences": [
    {
      "sentence_id": "00000000-0000-0000-0000-00000000a101",
      "score": 0.75,
      "status": "submitted",
      "attempts": 2,
      "word_diff": []
    }
  ],
  "weakest_sentence_id": "00000000-0000-0000-0000-00000000a101"
}
```

**Stats responses:**
```json
// GET /stats/overview
{
  "total_attempts": 120,
  "skipped_count": 8,
  "average_score": 0.81,
  "best_score": 1.0,
  "total_sessions": 14,
  "finished_sessions": 12,
  "current_streak": 3,
  "longest_streak": 9
}

// GET /stats/history
{
  "points": [
    {"date": "2026-12-01", "average_score": 0.78, "attempts": 15}
  ]
}

// GET /stats/mistakes
{
  "mistakes": [
    {"word": "receive", "count": 7, "top_error_type": "wrong"}
  ],
  "error_breakdown": {"wrong": 40, "missing": 22, "extra": 9}
}
```

### Error Format & Mapping
Error payload: `{"detail": "<description>", "code": "<CODE>"}`

| HTTP | `code` | Meaning |
|---|---|---|
| `400` | `UNKNOWN_STRATEGY` | Unknown scoring strategy name |
| `401` | `UNAUTHORIZED` | Missing or invalid identity |
| `404` | `SESSION_NOT_FOUND`, `SENTENCE_NOT_FOUND` | Resource missing or owned by another user |
| `409` | `SESSION_FINISHED`, `LESSON_EMPTY` | Session already finished or lesson has no sentences |
| `422` | `MODE_NOT_SUPPORTED`, Pydantic validation | Unsupported practice mode or invalid payload |

> Errors are caught via a custom `APIRoute` on D's routers so `app/main.py` remains untouched.

---

## 6. Temporary Auth & Sample Data (Until Integration)

- **Temporary Auth:** `api/dependencies/current_user.py` reads `X-Debug-User-Id` (`Header(alias="X-Debug-User-Id")`) only when `APP_ENV` is `development` or `test`. Other environments return `401 UNAUTHORIZED`.
- **Sample Sentence Data:** `SampleSentenceReader` provides deterministic lessons (`00000000-0000-0000-0000-0000000000a1`, `...a2`, and later `...a3`) with fixed sentence UUIDs (`...a101` etc.) so all features are testable without waiting for Module C.

---

## 7. Pattern Class Diagrams (Initial)

### 7.1 Strategy Pattern (`ScoringStrategy`)
```mermaid
classDiagram
    class ScoringStrategy {
        <<interface>>
        +calculate(reference: str, hypothesis: str) ScoringResult
    }
    class ExactMatchScoring
    class LevenshteinScoring
    class WerScoring
    class WordByWordScoring
    class CharacterErrorRateScoring

    ScoringStrategy <|.. ExactMatchScoring
    ScoringStrategy <|.. LevenshteinScoring
    ScoringStrategy <|.. WerScoring
    ScoringStrategy <|.. WordByWordScoring
    ScoringStrategy <|.. CharacterErrorRateScoring

    class ScoringStrategyRegistry {
        +create(name: str) ScoringStrategy
        +available() list~str~
    }
    ScoringStrategyRegistry --> ScoringStrategy : creates
```

### 7.2 Facade Pattern (`PracticeFacade`, `LessonFacade`)
```mermaid
classDiagram
    class PracticeController
    class PracticeFacade {
        +start(...)
        +submit(...)
        +skip(...)
        +hint(...)
        +finish(...)
    }
    class LessonFacade {
        +get_result(...)
    }
    PracticeController --> PracticeFacade
    PracticeController --> LessonFacade
    PracticeFacade --> StartSession
    PracticeFacade --> SubmitAttempt
    PracticeFacade --> SkipSentence
    PracticeFacade --> GetHint
    PracticeFacade --> FinishSession
    LessonFacade --> GetSessionResult
```

### 7.3 Builder Pattern (`FeedbackReportBuilder`, `StatsFilterBuilder`)
```mermaid
classDiagram
    class FeedbackReportBuilder {
        +with_word_diff(diff) Self
        +with_score(score) Self
        +with_hints(hints) Self
        +build() FeedbackReport
    }
    class StatsFilterBuilder {
        +for_user(user_id) Self
        +between(start, end) Self
        +for_lesson(lesson_id) Self
        +error_type(op) Self
        +limit(n) Self
        +build() StatsFilter
    }
    FeedbackReportBuilder ..> FeedbackReport : builds
    StatsFilterBuilder ..> StatsFilter : builds
```

---

## 8. Contract Refinement Process

- **Non-breaking changes** (new optional fields or new endpoints): update this document, Pydantic schemas, and tests; add an entry to the Changelog below.
- **Breaking changes** (renaming/removing fields or changing error codes): mark `[BREAKING]` in the Changelog, notify Frontend Lead (E), and update this document, schemas, tests, and `smoke_practice.py` in the same PR.

## 9. Changelog

- `v1` – initial contract (self-finalized by Member D to unblock parallel development).
