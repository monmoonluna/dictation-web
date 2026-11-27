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
| 6 | Scoring Formulas | `exact_match`: `1.0` or `0.0`. `levenshtein`: `1 - dist / max(len_ref, len_hyp)` (char-level). `wer`: `max(0.0, 1 - (S + D + I) / N)`. `word_by_word`: `correct / max(N_ref, N_hyp)`. `cer`: `max(0.0, 1 - dist / len_ref)` (char-level). Both empty = `1.0`; empty reference with non-empty hypothesis = `0.0`. |
| 7 | Word Diff Operations | `correct`, `wrong` (substitution), `missing` (deletion), `extra` (insertion). |
| 8 | Default Strategy | `word_by_word` (ideal for per-word color highlighting). Learners can choose another strategy via API. |
| 9 | Strategy Auto-Registration | `@scoring_strategy("name")` decorator + automatic package scan. Adding a new strategy = 1 new file, 0 edits to existing files (Open/Closed Principle). |
| 10 | Hints | Built from normalized text. Level 1: `"<N> words"`. Level 2: first letter + asterisks (`s** s****`). Level 3: first non-correct `reference` word from latest diff (or first word if none). Each call increments `hints_used` for that sentence in the session. |
| 11 | Access Control | Sessions belong to the creator `user_id`. Access by another user returns `404 SESSION_NOT_FOUND`. |
| 12 | Statistics Timezone | **UTC**. Streak counts consecutive UTC dates with at least one `submitted` attempt (`skipped` excluded). If today has no submission yet, a streak ending yesterday remains active. |
| 13 | Cloze Mode | Deferred. Contract accepts `mode: "full" \| "cloze"`, returning `422 MODE_NOT_SUPPORTED` for `"cloze"` until implemented. |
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
- `practice_sessions.hint_counts` stores `{sentence_id: count}` as JSONB.
- `attempts.user_id` is denormalized from `practice_sessions` so stats queries do not require extra joins.
- `attempts.reference_text` is a snapshot of the expected text so history remains accurate if the lesson is edited later.
- `attempts.word_diff` stores the full diff JSONB for result rendering; `attempt_word_errors` stores only non-`correct` words for fast mistake aggregation.
- Constraints: `ck_attempts_score_range` (`score BETWEEN 0 AND 1`). Foreign keys to `users` and `practice_sessions` use `ON DELETE CASCADE`.
- Indexes:
  - `ix_practice_sessions_user_started` on `practice_sessions (user_id, started_at)`
  - `ix_attempts_user_created` on `attempts (user_id, created_at)`
  - `ix_attempts_session_sentence_created` on `attempts (session_id, sentence_id, created_at)`
  - `ix_attempt_word_errors_attempt` on `attempt_word_errors (attempt_id)`
  - `ix_attempt_word_errors_expected` on `attempt_word_errors (expected_word)`
