# Kế hoạch thực hiện phần D – 7 branch (bản hoàn chỉnh)

**Phạm vi:** Backend Practice/Scoring (M5 chấm điểm, M6 thống kê). **Pattern:** Strategy, Facade, Builder.
**Căn cứ:** `PLAN_Dictation_App.md`, `CONTRIBUTING.md`, skeleton trên `main` (Hexagonal, port `async`, CI chạy `ruff check`, `ruff format --check`, `pytest`).

> [!IMPORTANT]
> **Thay đổi so với bản trước, theo 2 nhận xét của bạn:**
> 1. **Contract tự chốt trước** (mục 3), không chờ E. Sau này tinh chỉnh với E bằng quy trình nhỏ ở mục 3.9.
> 2. **Mọi chức năng test được ngay bằng dữ liệu mẫu**, không chờ A (auth) hay C (lessons/sentences). Branch 5 đổi từ "tích hợp" thành `feature/practice-demo-data`. Phần nối dữ liệu thật của A và C được gom vào một danh sách việc riêng (mục 8), làm khi họ xong.

---

## 0. Cách làm việc với AI

> [!CAUTION]
> **AI chỉ được: tạo branch cục bộ, viết code, chạy test. AI KHÔNG `git commit`, KHÔNG `git push`, KHÔNG merge/rebase/reset.**
> Sau mỗi bước, AI dừng lại, báo kết quả test, và đưa sẵn lệnh `git add` và `git commit` để **bạn** tự chạy sau khi bạn test tay xong.

Vòng lặp cho mỗi commit trong plan:

```text
1. Bạn giao AI một commit (dùng prompt ở mục 7).
2. AI viết code + test, chạy test, báo kết quả và hướng dẫn test tay.
3. Bạn đọc code, chạy thử theo hướng dẫn.
4. Ổn thì bạn tự chạy lệnh git add / git commit mà AI đưa sẵn.
5. Bạn giao commit kế tiếp. Hết branch thì bạn tự push và mở PR.
```

Vì AI không commit, **chỉ giao commit kế tiếp sau khi bạn đã commit commit trước**. Như vậy code luôn nằm gọn trong từng commit.

---

## 1. Tổng quan 7 branch

| # | Branch | Tuần | Gốc để tạo branch | Chặn bởi người khác? | Kết quả |
|---|---|---|---|---|---|
| 1 | `docs/practice-scoring-design` | 2 | `develop` | Không | Thiết kế và contract v1 |
| 2 | `feature/scoring-strategies` | 3–4 | Branch 1 | Không | Bộ chấm điểm hoàn chỉnh + công cụ thử chấm |
| 3 | `feature/practice-core` | 5–6 | Branch 2 | Không | **Milestone 2**: một bài luyện chạy qua API |
| 4 | `feature/stats-api` | 7 | Branch 3 | Không | Thống kê cho dashboard |
| 5 | `feature/practice-demo-data` | 8–9 | Branch 4 | Không | Dữ liệu mẫu, seed lịch sử, test end-to-end, checklist tích hợp |
| 6 | `feature/scoring-cer-strategy` | 10 | Branch 5 | Không | Demo Open/Closed, coverage |
| 7 | `docs/practice-scoring-patterns` | 11–12 | Branch 6 | Không | Tài liệu pattern, kịch bản demo |

**Quy tắc chọn gốc:** nếu branch trước đã merge vào `develop` thì tạo từ `develop` mới nhất. Nếu chưa merge thì tạo từ **chính branch trước** (stacked), sau đó khi nó merge, bạn tự rebase và đổi target PR về `develop`. Nhờ vậy bạn không bị chặn khi chờ review.

```mermaid
flowchart LR
    B1["1 design"] --> B2["2 scoring-strategies"]
    B2 --> B3["3 practice-core"]
    B3 --> B4["4 stats-api"]
    B4 --> B5["5 demo-data"]
    B5 --> B6["6 scoring-cer"]
    B6 --> B7["7 docs"]
    B5 -.->|"khi A và C xong"| W["Nối dữ liệu thật (mục 8)"]
```

**Ngoài 7 branch:**
- Nối dữ liệu thật của A và C: danh sách việc ở mục 8, làm bằng 1 branch nhỏ **khi họ đã merge**.
- Cloze mode: không làm. Contract đã chừa sẵn (mục 3.1 quyết định 13).
- Giao diện kết quả và dashboard: làm cùng E, commit vào branch của E.
- Lỗi phát sinh ở tuần 9: sửa bằng commit `fix(...)` ngay trong branch 5.

---

## 2. Quy tắc chung

### 2.1 Git
- Branch tạo **cục bộ**, đặt tên `<type>/<module>-<mô tả>`, chữ thường, nối bằng dấu gạch ngang.
- Mỗi commit trong plan ứng với một lần bạn commit. Message theo Conventional Commits (tiếng Anh, động từ nguyên mẫu, chữ thường, không dấu chấm cuối).
- Khi bạn push: PR vào `develop`, tiêu đề cùng kiểu commit, cần ≥ 1 review. Không commit thẳng `main`/`develop`. Không force-push branch đã chia sẻ.
- Branch lớn (3 và 5): mở PR **Draft** sớm để người review theo dõi từng commit.

### 2.2 Kiến trúc
- `domain/` chỉ dùng thư viện chuẩn. Không import SQLAlchemy, FastAPI, Pydantic. Levenshtein và alignment tự cài.
- Port là `ABC` với method `async def` (test `test_ports.py` bắt buộc).
- Python 3.12, dòng tối đa 100 ký tự, type hint đầy đủ cho hàm public, comment bằng tiếng Anh.
- `application/` chỉ phụ thuộc `domain/`. `api/` và `infrastructure/` phụ thuộc vào trong, không ngược lại.
- Dependency truyền qua constructor. Ngoại lệ duy nhất: registry của Strategy.

### 2.3 Test
- **Mọi commit có test tự động đi kèm** và hướng dẫn test tay (cột "Lệnh test" và mục "Test tay" của từng branch).
- Test không cần database: dùng bản giả (in-memory) trong `tests/fakes/`.
- **Tên file test phải duy nhất** trong toàn repo (`tests/` không có `__init__.py`, trùng tên làm pytest lỗi import).
- `asyncio_mode = "auto"`: viết `async def test_...` không cần decorator.
- Trước mỗi lần bạn commit, trong `backend`: `ruff format .`, `ruff check .`, `pytest` đều phải pass. Trước khi push chạy thêm `ruff format --check .` (CI chạy lệnh này).

### 2.4 Chống xung đột với A, B, C, E

| Vùng | Quy tắc |
|---|---|
| File mới trong vùng D | Nguồn tránh xung đột chính. Mọi tính năng là file mới (bảng 2.5). |
| `__init__.py` đã có của người khác | **Không sửa**, trừ 3 file dưới. Thư mục mới của D tự tạo `__init__.py` riêng. |
| `domain/ports/__init__.py`, `database/models/__init__.py`, `api/router.py` | Chỉ **thêm dòng**. Khi conflict thì giữ **cả hai** bên. |
| `base.py`, `session.py`, `settings.py`, `main.py`, `container.py`, `docker-compose.yml`, `ci.yml`, `test_ports.py`, `conftest.py` | **Không sửa** (thuộc A). Cần đổi thì nhờ A. |
| Alembic | Trước khi viết migration: `git fetch origin`, so sánh thư mục `backend/alembic/versions` của `origin/develop` với working tree. Nếu có migration lạ, **AI dừng và báo bạn** để bạn tự `git merge origin/develop` trước. Sau đó chạy `alembic heads` lấy head hiện tại làm `down_revision`. Không sửa migration đã merge. Chỉ một head. Viết migration bằng tay, đặt tên ràng buộc kiểu `pk_`, `fk_`, `ix_`, `ck_` như migration `0001` (vì `Base` chưa có `naming_convention`). |
| Bảng của người khác | D không tạo FK sang `lessons`, `sentences` cho tới khi nối dữ liệu thật (mục 8). FK sang `users` thì được. |
| Auth | Dùng dependency tạm (mục 3.7). Một điểm thay duy nhất, ghi ở mục 8. |
| Dữ liệu câu | D tự định nghĩa port `SentenceReader` và dữ liệu mẫu (mục 3.8). Điểm thay duy nhất, ghi ở mục 8. |
| `scripts/` | Tạo `backend/scripts/__init__.py` (file rỗng). Nếu người khác cũng tạo file rỗng đó thì git gộp được, không conflict. Đặt tên script có tiền tố `practice`/`scoring` để khỏi trùng. |

### 2.5 Vùng file của D

```
backend/app/
├── domain/
│   ├── entities/            practice_session.py, attempt.py
│   ├── value_objects/       word_diff.py, feedback_report.py, hint.py, reference_sentence.py, stats.py
│   ├── exceptions/          practice_errors.py
│   ├── ports/               practice_session_repository.py, attempt_repository.py,
│   │                        sentence_reader.py, stats_repository.py
│   └── services/            text_normalizer.py, word_aligner.py, edit_distance.py,
│       │                    feedback_report_builder.py, hint_service.py,
│       │                    stats_filter_builder.py, streak.py
│       └── scoring/         registry.py, exact_match.py, levenshtein.py, wer.py, word_by_word.py
├── application/
│   ├── dto/                 practice_dto.py, stats_dto.py
│   ├── use_cases/practice/  start_session.py, submit_attempt.py, skip_sentence.py, get_hint.py,
│   │                        finish_session.py, get_session_result.py
│   ├── use_cases/stats/     get_overview.py, get_history.py, get_mistakes.py
│   └── facades/             practice_facade.py, lesson_facade.py
├── api/
│   ├── endpoints/           practice.py, stats.py
│   ├── schemas/             practice_schemas.py, stats_schemas.py
│   └── dependencies/        current_user.py (tạm), practice.py, stats.py
└── infrastructure/
    ├── database/models/     practice_session_model.py, attempt_model.py, attempt_word_error_model.py
    ├── database/repositories/  sqlalchemy_practice_session_repository.py,
    │                           sqlalchemy_attempt_repository.py, sqlalchemy_stats_repository.py
    └── practice/            sample_sentence_reader.py, demo_data.py, demo_history.py
backend/scripts/   try_scoring.py, seed_dev_user.py, smoke_practice.py, seed_practice_demo.py
backend/tests/     scoring/ practice/ stats/ fakes/
backend/alembic/versions/   <ngày>_<số>_create_practice_tables.py
docs/design/  docs/patterns/
```

---

## 3. Thiết kế dùng chung (contract v1, đã tự chốt)

### 3.1 Quyết định thiết kế

| # | Vấn đề | Quyết định |
|---|---|---|
| 1 | Port `ScoringStrategy` | Giữ nguyên `async calculate(reference, hypothesis) -> ScoringResult(score, details)` (đang có test). Plan gốc mục 11 ghi `score()` đồng bộ nhưng code thực tế khác, theo code. |
| 2 | Chuẩn hóa văn bản | Làm **trước** khi gọi strategy (trong `SubmitAttempt`). Strategy chỉ so hai chuỗi đã sạch, tách từ bằng `.split()`. |
| 3 | Thang điểm | `score` thuộc [0, 1]. API trả thêm `score_percent` (0–100, làm tròn). |
| 4 | Gõ lại cùng câu | Cho phép, mọi lần đều lưu. Điểm bài = lần **mới nhất** của mỗi câu. Câu bỏ qua hoặc chưa làm = 0. |
| 5 | Điểm cả bài | Trung bình điểm của **tất cả câu trong lesson** (không chỉ câu đã làm). |
| 6 | Công thức | `exact_match`: 1 hoặc 0. `levenshtein`: `1 − dist/max(len_ref, len_hyp)` theo ký tự. `wer`: `max(0, 1 − (S+D+I)/N)`. `word_by_word`: `correct / max(N_ref, N_hyp)`. `cer` (branch 6): `max(0, 1 − dist/len_ref)` theo ký tự. Hai chuỗi rỗng = 1.0. Reference rỗng mà hypothesis không rỗng = 0.0. |
| 7 | Loại lỗi từ | `correct`, `wrong` (thay sai), `missing` (thiếu), `extra` (thừa). |
| 8 | Strategy mặc định | `word_by_word` (hợp với tô màu từng từ). Người học chọn được qua API. |
| 9 | Strategy tự đăng ký | Decorator `@scoring_strategy("tên")` và tự quét package. Thêm thuật toán = 1 file mới, 0 dòng sửa file cũ. |
| 10 | Gợi ý | Dựa trên chuỗi đã chuẩn hóa. Mức 1: `"8 words"`. Mức 2: giữ chữ cái đầu, các chữ còn lại thành `*` (`s** s**** s**`). Mức 3: từ `reference` đầu tiên chưa `correct` theo diff của lần gõ gần nhất (nếu chưa gõ thì từ đầu tiên). Mỗi lần gọi tăng `hints_used` của câu đó trong session. |
| 11 | Quyền truy cập | Session thuộc về user tạo ra nó. User khác truy cập thì trả `404 SESSION_NOT_FOUND`. |
| 12 | Múi giờ thống kê | **UTC**. Streak tính qua các ngày UTC liên tiếp có ít nhất một attempt đã nộp (không tính câu bỏ qua). Hôm nay chưa luyện thì chuỗi tới hôm qua vẫn còn. |
| 13 | Cloze mode | Chưa làm. Contract có `mode: "full" \| "cloze"`, nhưng `cloze` trả `422 MODE_NOT_SUPPORTED`. |
| 14 | `hints_used` của attempt | Số lần gợi ý đã dùng cho câu đó trong session **tính đến lúc nộp** (đếm từ bộ nhớ session, xem 3.3 `HintCounter`). |

### 3.2 ERD

```mermaid
erDiagram
    users ||--o{ practice_sessions : "has"
    users ||--o{ attempts : "makes"
    practice_sessions ||--o{ attempts : "contains"
    attempts ||--o{ attempt_word_errors : "has"
    users { uuid id PK }
    practice_sessions {
        uuid id PK
        uuid user_id FK
        uuid lesson_id "FK to lessons later"
        string mode
        string strategy_name
        string difficulty "nullable"
        jsonb hint_counts "sentence_id to count"
        timestamptz started_at
        timestamptz finished_at "nullable"
        float total_score "nullable"
    }
    attempts {
        uuid id PK
        uuid session_id FK
        uuid user_id FK
        uuid sentence_id "FK to sentences later"
        text reference_text
        text typed_text
        float score
        string strategy_name
        string status
        int hints_used
        jsonb word_diff
        timestamptz created_at
    }
    attempt_word_errors {
        uuid id PK
        uuid attempt_id FK
        string expected_word "nullable"
        string typed_word "nullable"
        string error_type
    }
```

Ghi chú bảng:
- Mọi `id` là UUID, sinh ở tầng domain (`uuid4`). `created_at`, `started_at` có `server_default=now()`.
- `mode`, `status`, `error_type` lưu `varchar`, không dùng enum Postgres.
- `practice_sessions.hint_counts` là JSONB `{sentence_id: số lần}` để biết số gợi ý đã dùng mà không cần bảng riêng.
- `attempts.user_id` lặp từ session để thống kê không phải join. `reference_text` là bản chụp để lịch sử không đổi khi lesson bị sửa.
- `attempts.word_diff` lưu toàn bộ diff (cho màn kết quả). `attempt_word_errors` chỉ lưu từ **không đúng** (cho thống kê từ hay sai).
- Ràng buộc: `ck_attempts_score_range` (`score BETWEEN 0 AND 1`). FK tới `users` và `practice_sessions` dùng `ON DELETE CASCADE`.
- Index (tạo hết ở branch 3 để branch 4 không cần migration): `ix_practice_sessions_user_started (user_id, started_at)`, `ix_attempts_user_created (user_id, created_at)`, `ix_attempts_session_sentence_created (session_id, sentence_id, created_at)`, `ix_attempt_word_errors_attempt (attempt_id)`, `ix_attempt_word_errors_expected (expected_word)`.

### 3.3 Chữ ký chung (các branch sau dựa vào đây)

```python
# domain/value_objects/word_diff.py
class WordOp(StrEnum): CORRECT="correct"; WRONG="wrong"; MISSING="missing"; EXTRA="extra"
@dataclass(frozen=True)
class WordDiffItem: op: WordOp; expected: str | None; actual: str | None; position: int

# domain/services/word_aligner.py
class WordAligner:
    def align(self, reference: Sequence[str], hypothesis: Sequence[str]) -> list[WordDiffItem]: ...
def count_ops(diff: Sequence[WordDiffItem]) -> dict[str, int]: ...   # đủ 4 khóa, 0 nếu không có

# domain/services/edit_distance.py
def levenshtein_distance[T](a: Sequence[T], b: Sequence[T]) -> int: ...

# domain/services/text_normalizer.py
@dataclass(frozen=True)
class NormalizationOptions:
    lowercase: bool = True; strip_punctuation: bool = True
    expand_contractions: bool = True; collapse_whitespace: bool = True
class TextNormalizer:
    def __init__(self, options: NormalizationOptions | None = None) -> None: ...
    def normalize(self, text: str) -> str: ...
    def tokenize(self, text: str) -> list[str]: ...

# domain/services/scoring/registry.py
def scoring_strategy(name: str) -> Callable[[type[ScoringStrategy]], type[ScoringStrategy]]: ...
class ScoringStrategyRegistry:
    @staticmethod
    def create(name: str) -> ScoringStrategy: ...      # ném UnknownScoringStrategyError
    @staticmethod
    def available() -> list[str]: ...                  # sắp xếp theo tên

# domain/exceptions/practice_errors.py   (mỗi lỗi có thuộc tính lớp `code`)
class PracticeError(Exception): code: str = "PRACTICE_ERROR"
# SessionNotFoundError(SESSION_NOT_FOUND)  SentenceNotFoundError(SENTENCE_NOT_FOUND)
# SessionAlreadyFinishedError(SESSION_FINISHED)  UnknownScoringStrategyError(UNKNOWN_STRATEGY)
# LessonEmptyError(LESSON_EMPTY)  ModeNotSupportedError(MODE_NOT_SUPPORTED)
# IncompleteFeedbackError(INCOMPLETE_FEEDBACK)
```

`details` của từng strategy (khóa cố định):

| Strategy | Khóa `details` |
|---|---|
| `exact_match` | `exact` |
| `levenshtein` | `distance`, `max_length` |
| `wer` | `wer`, `substitutions`, `deletions`, `insertions`, `reference_words` |
| `word_by_word` | `correct`, `wrong`, `missing`, `extra` |
| `cer` | `distance`, `reference_chars` |

### 3.4 Golden test (số liệu mẫu, dùng ở mọi chỗ)

Câu chuẩn: `She sells sea shells by the sea shore.`  Người học gõ: `she sell sea shells by sea shore`
Sau chuẩn hóa: chuẩn = `she sells sea shells by the sea shore` (8 từ, 37 ký tự); gõ = `she sell sea shells by sea shore` (7 từ, 32 ký tự).

| Strategy | Score | `details` |
|---|---|---|
| `exact_match` | `0.0` | `exact=0` |
| `levenshtein` | `1 − 5/37 ≈ 0.8649` | `distance=5`, `max_length=37` |
| `wer` | `0.75` | `wer=0.25`, `substitutions=1`, `deletions=1`, `insertions=0`, `reference_words=8` |
| `word_by_word` | `0.75` | `correct=6`, `wrong=1`, `missing=1`, `extra=0` |

Diff mong đợi (8 phần tử): `she`✓, `sells`→`sell` (wrong), `sea`✓, `shells`✓, `by`✓, `the` (missing), `sea`✓, `shore`✓.
Gợi ý: mức 1 = `"8 words"`; mức 2 = `"s** s**** s** s***** b* t** s** s****"`; mức 3 = `"sells"`.

### 3.5 API contract v1 (tiền tố `/api/v1`, mọi endpoint cần user hiện tại)

| Method | Path | Body / query | Trả về |
|---|---|---|---|
| POST | `/practice/sessions` | `lesson_id`, `mode="full"`, `strategy="word_by_word"`, `difficulty?` | `201` session + danh sách câu (`id`, `start_seconds`, `end_seconds`) |
| POST | `/practice/sessions/{id}/attempts` | `sentence_id`, `typed_text` | `200` kết quả chấm |
| POST | `/practice/sessions/{id}/skip` | `sentence_id` | `200` `{attempt_id, sentence_id, score: 0, status: "skipped"}` |
| GET | `/practice/sessions/{id}/hint` | `sentence_id`, `level` (1–3) | `200` `{level, text, hints_used}` |
| POST | `/practice/sessions/{id}/finish` | không | `200` kết quả cả bài |
| GET | `/practice/sessions/{id}/result` | không | `200` kết quả cả bài |
| GET | `/practice/strategies` | không | `200` `{strategies: [...], default: "word_by_word"}` |
| GET | `/stats/overview` | không | tổng quan |
| GET | `/stats/history` | `from?`, `to?`, `lesson_id?` | điểm theo ngày |
| GET | `/stats/mistakes` | `limit=20` (1–100), `error_type?` | từ hay sai |

> [!NOTE]
> API tạo session **không** trả nội dung câu chuẩn, nếu không người học xem được đáp án. Chỉ trả `id` và mốc thời gian để player phát audio. Nội dung câu chuẩn chỉ xuất hiện sau khi nộp (`word_diff`) hoặc khi xem kết quả.

Kết quả chấm một câu (khớp golden test mục 3.4):

```json
{
  "attempt_id": "uuid",
  "sentence_id": "00000000-0000-0000-0000-00000000a101",
  "score": 0.75,
  "score_percent": 75,
  "strategy": "word_by_word",
  "status": "submitted",
  "word_diff": [
    {"op": "correct", "expected": "she",    "actual": "she",  "position": 0},
    {"op": "wrong",   "expected": "sells",  "actual": "sell", "position": 1},
    {"op": "correct", "expected": "sea",    "actual": "sea",  "position": 2},
    {"op": "correct", "expected": "shells", "actual": "shells", "position": 3},
    {"op": "correct", "expected": "by",     "actual": "by",   "position": 4},
    {"op": "missing", "expected": "the",    "actual": null,   "position": 5},
    {"op": "correct", "expected": "sea",    "actual": "sea",  "position": 6},
    {"op": "correct", "expected": "shore",  "actual": "shore", "position": 7}
  ],
  "error_summary": {"correct": 6, "wrong": 1, "missing": 1, "extra": 0},
  "details": {"correct": 6, "wrong": 1, "missing": 1, "extra": 0},
  "hints_used": 0
}
```

Kết quả cả bài (`finish`, `result`):

```json
{
  "session_id": "uuid", "lesson_id": "uuid", "strategy": "word_by_word",
  "total_score": 0.62, "total_score_percent": 62,
  "finished_at": "2026-12-01T10:00:00Z",
  "sentences": [
    {"sentence_id": "uuid", "score": 0.75, "status": "submitted", "attempts": 2, "word_diff": []}
  ],
  "weakest_sentence_id": "uuid"
}
```

Mã lỗi, thân lỗi `{"detail": "<mô tả>", "code": "<MÃ>"}`:

| HTTP | `code` | Khi nào |
|---|---|---|
| 400 | `UNKNOWN_STRATEGY` | Tên strategy không tồn tại |
| 401 | `UNAUTHORIZED` | Thiếu hoặc sai danh tính |
| 404 | `SESSION_NOT_FOUND`, `SENTENCE_NOT_FOUND` | Không tồn tại hoặc không thuộc user |
| 409 | `SESSION_FINISHED`, `LESSON_EMPTY` | Session đã kết thúc; lesson không có câu |
| 422 | `MODE_NOT_SUPPORTED`, và lỗi validate Pydantic | Dữ liệu sai |

Thống kê:

```json
// GET /stats/overview
{"total_attempts": 120, "skipped_count": 8, "average_score": 0.81, "best_score": 1.0,
 "total_sessions": 14, "finished_sessions": 12, "current_streak": 3, "longest_streak": 9}
// GET /stats/history
{"points": [{"date": "2026-12-01", "average_score": 0.78, "attempts": 15}]}
// GET /stats/mistakes
{"mistakes": [{"word": "receive", "count": 7, "top_error_type": "wrong"}],
 "error_breakdown": {"wrong": 40, "missing": 22, "extra": 9}}
```

### 3.6 Lỗi nghiệp vụ → HTTP

Router của D dùng một `APIRoute` tùy biến bắt `PracticeError` rồi trả `JSONResponse` theo bảng mã lỗi (đọc `exc.code`). Nhờ đó **không phải sửa `main.py`**.

### 3.7 Auth tạm (dùng tới khi nối auth thật, mục 8)

`api/dependencies/current_user.py`: hàm `get_current_user_id` đọc header `X-Debug-User-Id` (UUID) qua `Header(alias="X-Debug-User-Id")` để Swagger hiện ô nhập header. Chỉ chạy khi `settings.app_env` là `development` hoặc `test`; môi trường khác trả `401 UNAUTHORIZED`. Đây là **điểm thay duy nhất** khi A xong auth: các endpoint chỉ phụ thuộc vào hàm này.

> [!WARNING]
> `Settings.app_env` mặc định là `"development"`. Nếu triển khai mà quên đặt `APP_ENV=production` thì auth tạm vẫn bật. Phải thay trước khi demo cuối (mục 8).

Do `attempts.user_id` có FK sang `users`, cần một user thật trong database để test: script `seed_dev_user.py` (commit 3.7) tạo user `dev@example.com` và in ra UUID.

### 3.8 Dữ liệu câu mẫu (thay thế C trong lúc chờ)

`SampleSentenceReader` (cài `SentenceReader`) trả dữ liệu cố định, không cần database. Dùng UUID cố định để test lặp lại được.

| Lesson | Câu | Nội dung | Thời gian (giây) |
|---|---|---|---|
| `00000000-0000-0000-0000-0000000000a1` | `...00000000a101` | She sells sea shells by the sea shore. | 0.0–3.5 |
| | `...00000000a102` | The quick brown fox jumps over the lazy dog. | 3.5–7.0 |
| | `...00000000a103` | I don't know what to say. | 7.0–9.5 |
| `00000000-0000-0000-0000-0000000000a2` | `...00000000a201` | Practice makes perfect. | 0.0–2.0 |
| | `...00000000a202` | Learning English is fun and rewarding. | 2.0–5.0 |
| | `...00000000a203` | Can you help me with this problem? | 5.0–8.0 |
| `00000000-0000-0000-0000-0000000000a3` (thêm ở branch 5) | `...00000000a301` | I can't believe it's already December. | 0.0–3.0 |
| | `...00000000a302` | They're going to visit their grandparents next week. | 3.0–6.5 |
| | `...00000000a303` | We've been learning English for three years. | 6.5–10.0 |
| | `...00000000a304` | What time does the train leave tomorrow morning? | 10.0–14.0 |
| | `...00000000a305` | He said he'd call me back, but he never did. | 14.0–18.0 |
| | `...00000000a306` | Thank you very much for your help today. | 18.0–21.0 |

(Viết đầy đủ UUID: `00000000-0000-0000-0000-00000000a101`, ... Phần `...` ở trên chỉ để rút gọn bảng.)

### 3.9 Tinh chỉnh contract với E sau này

Contract trên là **v1 do D tự chốt**. Khi E góp ý:
- Thêm trường mới hoặc endpoint mới (không phá cái cũ): sửa thẳng `docs/design/practice-scoring.md`, schema Pydantic, test; ghi một dòng vào mục "Lịch sử thay đổi" cuối tài liệu.
- Đổi hoặc xóa trường đang có (**phá vỡ**): ghi `[BREAKING]` trong lịch sử thay đổi, báo E, sửa tài liệu, schema, test, `smoke_practice.py` trong **cùng một PR** (đặt tên `fix/practice-contract-<mô tả>` hoặc thêm commit vào branch đang mở).
- Test golden (mục 3.4) và `smoke_practice.py` là nơi phát hiện nhanh contract bị lệch.

---

## 4. Hướng dẫn test chung

### 4.1 Chuẩn bị môi trường (làm một lần, trong `backend`)

> [!WARNING]
> Máy bạn có `python` là 3.12 nhưng `pip` thuộc Python 3.10. **Luôn gọi `python -m pip`**, đừng gọi `pip` trần, nếu không thư viện sẽ cài nhầm phiên bản.

```powershell
cd d:\KTPM\CK\dictation-web\backend
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements-dev.txt
& $py -m pytest            # baseline: các test có sẵn phải pass trước khi bắt đầu
```

Dùng `& $py ...` thay vì kích hoạt venv (tránh lỗi chính sách PowerShell). Trong plan, `$py` luôn là `.\.venv\Scripts\python.exe`.

### 4.2 Lệnh test thường dùng

| Mục đích | Lệnh (trong `backend`) |
|---|---|
| Toàn bộ test | `& $py -m pytest` |
| Một file | `& $py -m pytest tests/scoring/test_scoring_wer.py -v` |
| Một thư mục | `& $py -m pytest tests/scoring -v` |
| Một test theo tên | `& $py -m pytest -k "golden" -v` |
| Lint và format | `& $py -m ruff format .` rồi `& $py -m ruff check .` |
| Giống CI | `& $py -m ruff check .; & $py -m ruff format --check .; & $py -m pytest` |
| Domain không import thư viện ngoài | Dùng lệnh "Kiểm tra domain sạch" ngay dưới bảng (**không được in ra gì**) |

Kiểm tra domain sạch (trong `backend`, kết quả phải **rỗng**):

```powershell
Get-ChildItem app\domain, app\application -Recurse -Filter *.py | Select-String -Pattern "sqlalchemy|fastapi|pydantic"
```

### 4.3 Chạy hệ thống trên Docker (từ branch 3)

Image **không có bind mount**, nên mỗi lần đổi code phải build lại. API tự chạy `alembic upgrade head` khi khởi động.

```powershell
cd d:\KTPM\CK\dictation-web
if (!(Test-Path .env)) { Copy-Item .env.example .env }   # nhớ đổi POSTGRES_PASSWORD và SECRET_KEY
docker compose up -d --build postgres redis api
docker compose logs -f api            # chờ "Application startup complete"
docker compose exec api alembic heads # phải đúng một dòng
```

Tạo user thử (từ commit 3.7):

```powershell
docker compose exec api python -m scripts.seed_dev_user    # in ra UUID, ví dụ 3f2c...
$uid = "<UUID vừa in>"
```

### 4.4 Test tay bằng PowerShell (từ branch 3)

```powershell
$api = "http://localhost:8000/api/v1"
$h = @{ "X-Debug-User-Id" = $uid }
Invoke-RestMethod "$api/practice/strategies" -Headers $h

$body = '{"lesson_id":"00000000-0000-0000-0000-0000000000a1"}'
$s = Invoke-RestMethod -Method Post "$api/practice/sessions" -Headers $h -ContentType "application/json" -Body $body
$sid = $s.session_id

$att = '{"sentence_id":"00000000-0000-0000-0000-00000000a101","typed_text":"she sell sea shells by sea shore"}'
Invoke-RestMethod -Method Post "$api/practice/sessions/$sid/attempts" -Headers $h -ContentType "application/json" -Body $att
# Kỳ vọng: score 0.75, error_summary {correct 6, wrong 1, missing 1, extra 0}
```

Hoặc dùng Swagger tại `http://localhost:8000/docs`: vì `get_current_user_id` khai báo header bằng `Header(alias="X-Debug-User-Id")`, ô `X-Debug-User-Id` hiện sẵn trong "Try it out" của từng endpoint; dán UUID user vào đó.

### 4.5 Smoke test tự động (từ commit 3.7)

`backend/scripts/smoke_practice.py` chạy cả luồng qua HTTP và in `PASS` hoặc `FAIL` từng bước. Chạy trên máy bạn (dùng `httpx` có sẵn trong `requirements-dev.txt`):

```powershell
cd backend
& $py -m scripts.smoke_practice --base-url http://localhost:8000/api/v1 --user-id $uid
```

Kết thúc bằng `ALL CHECKS PASSED` (thoát mã 0) hoặc `N CHECK(S) FAILED` (thoát mã 1). Mỗi branch từ 3 trở đi **mở rộng** script này.

---

## 5. Chi tiết từng branch

### Branch 1 – `docs/practice-scoring-design` (tuần 2)

**Mục tiêu:** ghi lại contract v1 để mọi branch sau dựa vào, và để E đọc khi rảnh. **Không cần chờ E duyệt.**
**Chạm file chung:** không.

| Commit | Tạo | Nội dung | Lệnh test |
|---|---|---|---|
| 1.1 `docs(practice): add practice and stats database design` | `docs/design/practice-scoring.md` | Mục 3.1, 3.2 | Xem tay |
| 1.2 `docs(practice): add practice and stats api contract` | cùng file | Mục 3.3 (tóm tắt), 3.4, 3.5, 3.6, 3.7, 3.8 | Xem tay |
| 1.3 `docs(practice): add pattern class diagrams and changelog` | cùng file | Class diagram mermaid cho Strategy, Facade, Builder; mục "Lịch sử thay đổi" (dòng đầu: `v1 – initial contract`); mục 3.9 | Xem tay |

**Test tay:** mở file trong trình xem Markdown, kiểm tra mermaid (ERD và class diagram) hiển thị, JSON mẫu hợp lệ (copy từng khối vào một công cụ kiểm tra JSON hoặc chạy `& $py -c "import json,sys; json.loads(sys.stdin.read())"` rồi dán).
**Xong khi:** tài liệu đủ các mục trên. **Bàn giao:** `docs/design/practice-scoring.md` là nguồn sự thật cho branch 2–5.

---

### Branch 2 – `feature/scoring-strategies` (tuần 3–4)

**Mục tiêu:** bộ chấm điểm độc lập, không phụ thuộc database hay API.
**Chạm file chung:** không (chỉ file mới trong `domain/`, `scripts/`, `tests/`).

| Commit | Tạo | Nội dung chính | Test tự động | Lệnh test |
|---|---|---|---|---|
| 2.1 `feat(scoring): add strategy registry and exact match` | `domain/exceptions/practice_errors.py` (chỉ `PracticeError`, `UnknownScoringStrategyError`); `domain/services/scoring/__init__.py`, `registry.py`, `exact_match.py` | Registry theo mục 3.3. `__init__.py` có `discover_strategies()` quét module bằng `pkgutil`, idempotent, được `create()` và `available()` gọi tự động. `ExactMatchScoring` tên `exact_match`. | `tests/scoring/test_scoring_exact_match.py`, `test_scoring_registry.py`: giống 1.0, khác 0.0, hai rỗng 1.0; tên lạ ném lỗi; strategy giả đăng ký trong test được tạo ra (fixture dọn registry sau test) | `& $py -m pytest tests/scoring -v` |
| 2.2 `feat(scoring): add text normalizer` | `domain/services/text_normalizer.py` | `NormalizationOptions`, `TextNormalizer`. Bảng viết tắt: `don't→do not`, `can't→cannot`, `won't→will not`, `it's→it is`, `i'm→i am`, `we're/they're/you're→... are`, `i've/we've→... have`, `he'd→he would`, `gonna→going to`, `wanna→want to`. Khi tắt `expand_contractions` thì giữ `'` trong từ. | `test_scoring_text_normalizer.py`: hoa thường, dấu câu, khoảng trắng thừa, Unicode (`café`), chuỗi rỗng, từng viết tắt, tắt từng tùy chọn | `& $py -m pytest tests/scoring/test_scoring_text_normalizer.py -v` |
| 2.3 `feat(scoring): add word aligner` | `domain/value_objects/word_diff.py`; `domain/services/word_aligner.py` | `WordOp`, `WordDiffItem`, `WordAligner.align`, `count_ops`. Quy hoạch động, chi phí thay/xóa/thêm = 1. Tie-break cố định: đường chéo trước, rồi `missing`, rồi `extra`. `position` là chỉ số trong danh sách diff. | `test_scoring_word_aligner.py`: giống hệt, thiếu từ, thừa từ, sai một từ, đảo thứ tự, hai rỗng, một bên rỗng, 200 từ chạy dưới 1 giây, kết quả lặp lại giống nhau, **diff của golden test mục 3.4** | `& $py -m pytest tests/scoring/test_scoring_word_aligner.py -v` |
| 2.4 `feat(scoring): add levenshtein strategy` | `domain/services/edit_distance.py`; `domain/services/scoring/levenshtein.py` | `levenshtein_distance` dùng chung (cho `cer` ở branch 6). Strategy `levenshtein`. | `test_scoring_levenshtein.py`: `kitten`/`sitting` = 3, rỗng, giống nhau, điểm trong [0, 1] | `& $py -m pytest tests/scoring/test_scoring_levenshtein.py -v` |
| 2.5 `feat(scoring): add wer strategy` | `domain/services/scoring/wer.py` | Dùng `WordAligner`. `details` gồm S, D, I. | `test_scoring_wer.py`: S, D, I riêng lẻ; WER > 1 thì score 0; reference rỗng | `& $py -m pytest tests/scoring/test_scoring_wer.py -v` |
| 2.6 `feat(scoring): add word by word strategy and try-scoring tool` | `domain/services/scoring/word_by_word.py`; `backend/scripts/__init__.py`; `backend/scripts/try_scoring.py` | Strategy `word_by_word`. `try_scoring.py`: nhận câu chuẩn, câu gõ, tùy chọn `--strategy`; in câu sau chuẩn hóa, điểm của từng strategy, bảng diff từng từ. | `test_scoring_word_by_word.py`; **`test_scoring_golden_cases.py`**: kiểm đúng toàn bộ bảng golden mục 3.4 cho cả 4 strategy | `& $py -m pytest tests/scoring -v` |

**Test tay của branch 2 (công cụ thử chấm):**

```powershell
cd backend
& $py -m scripts.try_scoring "She sells sea shells by the sea shore." "she sell sea shells by sea shore"
```

Kỳ vọng in ra (định dạng có thể khác chút, nhưng các số phải đúng):
- `exact_match: 0.0000`, `levenshtein: 0.8649`, `wer: 0.7500`, `word_by_word: 0.7500`
- Bảng diff có đúng 8 dòng, trong đó `sells → sell` là `wrong` và `the` là `missing`.

Thử thêm: câu giống hệt (mọi strategy ra `1.0000`); câu gõ rỗng (mọi strategy ra `0.0000`); `--strategy wer` chỉ in một strategy; tên lạ in thông báo lỗi dễ hiểu.

**Test tay bổ sung:** thử một câu có viết tắt `"I don't know"` với gõ `"i do not know"` → mọi strategy ra `1.0000` (nhờ chuẩn hóa).
**Xong khi:** `ScoringStrategyRegistry.available()` = `["exact_match", "levenshtein", "wer", "word_by_word"]`; toàn bộ test pass; `git status` chỉ có file mới (không file ngoài vùng D bị sửa).
**Bàn giao cho branch 3:** `TextNormalizer`, `WordAligner`, `count_ops`, `WordDiffItem`, `ScoringStrategyRegistry`, `PracticeError`, `try_scoring.py` (để kiểm tra nhanh khi gỡ lỗi chấm điểm).

---

### Branch 3 – `feature/practice-core` (tuần 5–6)

**Mục tiêu:** một bài luyện chạy hoàn chỉnh qua API: bắt đầu → nộp → gợi ý → bỏ qua → kết thúc → xem kết quả, có lưu database. Chạy bằng dữ liệu mẫu, **không phụ thuộc A hay C**.
**Chạm file chung (chỉ thêm dòng):** `domain/ports/__init__.py`, `database/models/__init__.py`, `api/router.py`; thêm 1 file migration.
**Thứ tự đi từ trong ra ngoài.** Migration để gần cuối.

| Commit | Tạo | Nội dung chính | Test tự động | Lệnh test |
|---|---|---|---|---|
| 3.1 `feat(practice): add practice entities and ports` | `domain/entities/practice_session.py`, `attempt.py`; `domain/value_objects/reference_sentence.py`; `domain/ports/practice_session_repository.py`, `attempt_repository.py`, `sentence_reader.py`; thêm lỗi vào `practice_errors.py`; `tests/fakes/in_memory_practice.py` | Entity dataclass thuần (xem dưới). Port kế thừa `BaseRepository`, thêm `list_by_session`, `find_latest_by_session_and_sentence`; `SentenceReader`: `get_sentence`, `list_by_lesson`. Fake in-memory cho cả ba. Thêm export vào `ports/__init__.py`. | `tests/practice/test_practice_ports.py`: port abstract, method async, fake thỏa contract | `& $py -m pytest tests/practice/test_practice_ports.py tests/test_ports.py -v` |
| 3.2 `feat(practice): add feedback report builder and hint service` | `domain/value_objects/feedback_report.py`, `hint.py`; `domain/services/feedback_report_builder.py`, `hint_service.py` | `FeedbackReport` bất biến. `FeedbackReportBuilder`: `with_word_diff()`, `with_score()`, `with_hints()`, `build()`; thiếu `word_diff` hoặc `score` thì ném `IncompleteFeedbackError`. `error_summary` tính bằng `count_ops`. `HintService.build_hint(reference_text, typed_text, level) -> Hint` theo quyết định 10. | `test_practice_feedback_builder.py` (đủ phần, thiếu phần, dùng lại sau `build()`, `error_summary` đúng); `test_practice_hint_service.py` (**gợi ý golden mục 3.4**, mức sai ném lỗi) | `& $py -m pytest tests/practice -v` |
| 3.3 `feat(practice): add practice use cases` | `application/dto/practice_dto.py`; `application/use_cases/practice/*.py` (6 file); `__init__.py` cho thư mục mới | Xem "Luồng use case" bên dưới. | Mỗi use case một file: `test_practice_start_session.py`, `test_practice_submit_attempt.py`, `test_practice_skip_sentence.py`, `test_practice_get_hint.py`, `test_practice_finish_session.py`, `test_practice_get_session_result.py` | `& $py -m pytest tests/practice -v` |
| 3.4 `feat(practice): add practice and lesson facades` | `application/facades/practice_facade.py`, `lesson_facade.py` | `PracticeFacade`: `start`, `submit`, `skip`, `hint`, `finish`. `LessonFacade.get_result(user_id, session_id)`. | `test_practice_facade.py`, `test_practice_lesson_facade.py`: chạy cả luồng với fake và kiểm điểm bài | `& $py -m pytest tests/practice -v` |
| 3.5 `feat(practice): add practice persistence` | `infrastructure/database/models/practice_session_model.py`, `attempt_model.py`, `attempt_word_error_model.py`; `database/repositories/sqlalchemy_practice_session_repository.py`, `sqlalchemy_attempt_repository.py`; migration; import trong `models/__init__.py` | **Kiểm tra migration lạ trước (mục 2.4).** Migration tạo 3 bảng và index theo mục 3.2, `down_revision` = head hiện tại. Mapper entity ↔ model nằm trong repository. `attempt_word_errors` ghi mỗi từ không phải `correct`. | `test_practice_mappers.py`: mapper hai chiều, không cần DB | `& $py -m pytest tests/practice/test_practice_mappers.py -v` |
| 3.6 `feat(practice): add practice api` | `infrastructure/practice/sample_sentence_reader.py` (lesson a1, a2); `api/dependencies/current_user.py`, `practice.py`; `api/schemas/practice_schemas.py`; `api/endpoints/practice.py`; thêm 1 dòng vào `api/router.py` | Schema Pydantic đúng contract mục 3.5. Router dùng `APIRoute` tùy biến (mục 3.6). `get_practice_facade` dựng từ `get_db` và `SampleSentenceReader`. `mode="cloze"` trả `422 MODE_NOT_SUPPORTED`. | `test_practice_api.py`, `test_practice_api_errors.py`: `TestClient` + `dependency_overrides` (facade chạy trên fake). Gồm: đủ luồng, từng mã lỗi ở bảng 3.5, user khác không xem được session, thiếu header → 401 | `& $py -m pytest tests/practice -v` |
| 3.7 `chore(practice): add dev user seed and smoke test scripts` | `backend/scripts/seed_dev_user.py`, `smoke_practice.py` | `seed_dev_user.py`: từ chối chạy nếu `app_env` không phải `development`/`test`; tạo user `dev@example.com` nếu chưa có (idempotent), in UUID. `smoke_practice.py`: chạy cả luồng qua HTTP (strategies → start → submit golden → hint 1,2,3 → skip → submit các câu còn lại → finish → result) và kiểm các số golden mục 3.4. | `tests/practice/test_practice_smoke_script.py`: kiểm hàm kiểm tra của script bằng `httpx.MockTransport` (không cần server) | `& $py -m pytest tests/practice/test_practice_smoke_script.py -v` |

**Entity chính (3.1):**

```python
@dataclass
class PracticeSession:
    id: UUID; user_id: UUID; lesson_id: UUID
    mode: PracticeMode; strategy_name: str; difficulty: str | None
    hint_counts: dict[UUID, int]            # sentence_id -> số lần gợi ý
    started_at: datetime; finished_at: datetime | None = None
    total_score: float | None = None

@dataclass
class Attempt:
    id: UUID; session_id: UUID; user_id: UUID; sentence_id: UUID
    reference_text: str; typed_text: str; score: float
    strategy_name: str; status: AttemptStatus; hints_used: int
    word_diff: list[WordDiffItem]; created_at: datetime
```

**Luồng use case (3.3):**
- `StartSession`: kiểm strategy có trong registry (`UnknownScoringStrategyError`), `mode == full` (`ModeNotSupportedError`), lesson có câu (`LessonEmptyError`), tạo session.
- `SubmitAttempt`: lấy session (thuộc user, chưa kết thúc) → lấy câu → `normalizer.tokenize` cả hai → `registry.create(strategy).calculate(chuỗi sạch)` → `aligner.align` → `builder` dựng báo cáo → lưu attempt kèm lỗi từ. `hints_used` lấy từ `session.hint_counts[sentence_id]`.
- `SkipSentence`: lưu attempt `status=skipped`, `score=0`, `typed_text=""`.
- `GetHint`: tăng `session.hint_counts[sentence_id]`, trả `Hint`.
- `FinishSession`: tính điểm theo quyết định 4 và 5, đặt `finished_at`, `total_score`. Gọi lần hai ném `SessionAlreadyFinishedError`.
- `GetSessionResult`: dựng kết quả cả bài (session đã kết thúc hay chưa đều xem được).

**Test tay của branch 3** (sau commit 3.7; chạy theo mục 4.3, 4.4, 4.5):
1. `docker compose up -d --build postgres redis api`, rồi `docker compose exec api alembic heads` phải ra **một** dòng.
2. Kiểm tra migration đảo ngược được:
   ```powershell
   docker compose exec api alembic downgrade -1
   docker compose exec api alembic upgrade head
   ```
3. Seed user, chạy smoke test: `ALL CHECKS PASSED`.
4. Kiểm tra dữ liệu thật đã vào bảng:
   ```powershell
   docker compose exec postgres psql -U app_user -d dictation_db -c "select status, score, hints_used from attempts order by created_at;"
   docker compose exec postgres psql -U app_user -d dictation_db -c "select error_type, count(*) from attempt_word_errors group by 1;"
   ```
5. Thử các lỗi bằng PowerShell: không có header → 401; `strategy` sai → 400 `UNKNOWN_STRATEGY`; nộp vào session đã `finish` → 409 `SESSION_FINISHED`; `mode` `cloze` → 422.

**Xong khi:** toàn bộ test pass; lệnh "Kiểm tra domain sạch" (mục 4.2) không in gì; smoke test pass; `alembic heads` một head.
**Bàn giao cho branch 4:** bảng `attempts`, `practice_sessions`, `attempt_word_errors` và index; `PracticeError` + router; auth tạm; `SampleSentenceReader`; `smoke_practice.py`.

---

### Branch 4 – `feature/stats-api` (tuần 7)

**Mục tiêu:** số liệu cho dashboard của E, **không cần migration** và không chờ ai.
**Chạm file chung (chỉ thêm dòng):** `domain/ports/__init__.py`, `api/router.py`.

| Commit | Tạo | Nội dung chính | Test tự động | Lệnh test |
|---|---|---|---|---|
| 4.1 `feat(stats): add stats domain and use cases` | `domain/value_objects/stats.py` (`StatsFilter`, `ProgressPoint`, `MistakeStat`, `OverviewStats`); `domain/services/stats_filter_builder.py`; `domain/services/streak.py`; `domain/ports/stats_repository.py`; `application/dto/stats_dto.py`; `application/use_cases/stats/get_overview.py`, `get_history.py`, `get_mistakes.py`; `tests/fakes/in_memory_stats.py` | **Builder thứ hai:** `StatsFilterBuilder`: `for_user()`, `between()`, `for_lesson()`, `error_type()`, `limit()`, `build()`; `build()` bắt buộc có `user_id`, kiểm `from <= to`, `limit` 1–100. `compute_streak(days: Sequence[date], today: date) -> tuple[int, int]` (hiện tại, dài nhất) là hàm thuần. Port `StatsRepository`: `overview`, `progress_over_time`, `top_mistakes`, `error_breakdown`, `practice_days`. Fake `InMemoryStatsRepository(attempts_repo)` tính từ chính attempts đã lưu trong fake. | `test_stats_filter_builder.py`; `test_stats_streak.py` (qua ngày, đứt chuỗi, hôm nay chưa luyện, rỗng, nhiều attempt cùng ngày); `test_stats_use_cases.py` (tính trên fake: điểm trung bình, bỏ qua câu `skipped` khi tính điểm, `top_mistakes` tính `wrong`/`missing`/`extra`) | `& $py -m pytest tests/stats -v` |
| 4.2 `feat(stats): add sqlalchemy stats repository` | `infrastructure/database/repositories/sqlalchemy_stats_repository.py` | Truy vấn `GROUP BY` trên `attempts` (chỉ `status=submitted` cho điểm) và `attempt_word_errors`. Nhóm theo ngày UTC. `top_mistakes` dùng `coalesce(expected_word, typed_word)` cho `wrong`/`missing`/`extra` (hoặc lọc theo `error_type`). Mọi truy vấn lọc theo `user_id`. | `test_stats_queries.py`: biên dịch từng câu SQL với dialect PostgreSQL, kiểm có điều kiện `user_id` và `status` (không cần DB thật) | `& $py -m pytest tests/stats/test_stats_queries.py -v` |
| 4.3 `feat(stats): add stats api` | `api/schemas/stats_schemas.py`; `api/endpoints/stats.py`; `api/dependencies/stats.py`; thêm 1 dòng vào `api/router.py` | Ba endpoint theo mục 3.5. Dùng lại `get_current_user_id`. | `test_stats_api.py`: `TestClient` + `dependency_overrides` (tham số `limit` sai → 422, `from > to` → 422, thiếu header → 401, mỗi user chỉ thấy dữ liệu của mình) | `& $py -m pytest tests/stats -v` |
| 4.4 `test(stats): extend smoke script with stats checks` | Sửa `scripts/smoke_practice.py` | Sau luồng practice, gọi 3 endpoint stats và kiểm: `total_attempts` tăng đúng số câu đã nộp, `average_score` hợp lý, `mistakes` chứa `sells` (từ golden), `current_streak >= 1`. | Mở rộng `test_practice_smoke_script.py` | `& $py -m pytest tests/practice/test_practice_smoke_script.py -v` |

**Test tay của branch 4:**
1. Build lại: `docker compose up -d --build api` (**không** có migration mới; `alembic heads` vẫn một dòng, giữ nguyên head của branch 3).
2. Chạy `smoke_practice` vài lần (tạo dữ liệu), rồi:
   ```powershell
   Invoke-RestMethod "$api/stats/overview" -Headers $h
   Invoke-RestMethod "$api/stats/history" -Headers $h
   Invoke-RestMethod "$api/stats/mistakes?limit=5" -Headers $h
   ```
3. Đối chiếu bằng SQL:
   ```powershell
   docker compose exec postgres psql -U app_user -d dictation_db -c "select count(*), round(avg(score)::numeric,3) from attempts where status='submitted';"
   ```
   Số này phải khớp `total_attempts` và `average_score` của API.
4. Tạo user thứ hai (`seed_dev_user.py --email other@example.com`) và gọi stats bằng UUID đó: phải ra **0 dữ liệu**, không thấy của user thứ nhất.
5. `stats/mistakes?limit=0` và `limit=101` phải trả 422.

**Xong khi:** test pass, số liệu API khớp SQL, cô lập giữa các user đúng.
**Bàn giao cho branch 5:** toàn bộ API practice và stats chạy bằng dữ liệu mẫu.

---

### Branch 5 – `feature/practice-demo-data` (tuần 8–9)

> [!NOTE]
> Branch này **thay** cho "lesson-integration" bản trước. Mục tiêu: có đủ dữ liệu mẫu và công cụ để **test và demo mọi chức năng mà không cần A hay C**. Việc nối dữ liệu thật để sang mục 8.

**Chạm file chung:** không.

| Commit | Tạo / sửa | Nội dung chính | Test tự động | Lệnh test |
|---|---|---|---|---|
| 5.1 `feat(practice): add demo lessons to sample sentence reader` | `infrastructure/practice/demo_data.py`; sửa `sample_sentence_reader.py` | Chuyển dữ liệu câu mẫu sang `demo_data.py` và thêm lesson `a3` (6 câu có viết tắt, mục 3.8). `SampleSentenceReader` đọc từ `demo_data`. Hàm `get_sentence_reader` trong `api/dependencies/practice.py` là **điểm thay duy nhất** sang dữ liệu thật. | `test_practice_sample_sentence_reader.py`: lesson a1/a2/a3 đủ câu, thứ tự và mốc thời gian đúng, UUID cố định, câu không tồn tại trả `None` | `& $py -m pytest tests/practice/test_practice_sample_sentence_reader.py -v` |
| 5.2 `feat(practice): add demo history generator and seed script` | `infrastructure/practice/demo_history.py`; `scripts/seed_practice_demo.py` | `generate_demo_attempts(user_id, lesson, days=14, seed=42)`: hàm **thuần**, sinh lịch sử luyện nhiều ngày (một ngày nghỉ để thử đứt streak, điểm tăng dần theo thời gian, vài từ hay sai lặp lại). Script: từ chối chạy nếu `app_env` không phải `development`/`test`; dùng `seed_dev_user` để lấy user; ghi vào DB qua repository; có `--reset` để xóa dữ liệu demo của user đó. | `test_practice_demo_history.py`: cùng `seed` ra cùng dữ liệu; có đúng một ngày nghỉ; điểm trong [0, 1]; từ sai xuất hiện lặp | `& $py -m pytest tests/practice/test_practice_demo_history.py -v` |
| 5.3 `test(practice): add end-to-end practice and stats flow test` | `tests/practice/test_practice_end_to_end.py` | Qua `TestClient` với repository in-memory: start → submit (golden) → hint → skip → submit lại câu đã nộp → finish → result → stats. Kiểm: điểm bài đúng quyết định 4 và 5, `hints_used`, gõ lại thì lấy lần mới nhất, stats khớp. Thêm trường hợp lesson `a3` (viết tắt) gõ đúng cho điểm 1.0. | chính file này | `& $py -m pytest tests/practice/test_practice_end_to_end.py -v` |
| 5.4 `docs(practice): add real data integration checklist` | `docs/design/practice-integration-checklist.md` | Nội dung mục 8 của plan này, kèm khung code `SqlAlchemySentenceReader` và mẫu migration FK. | Xem tay | Xem tay |
| 5.5+ `fix(practice): <mô tả lỗi>` | Tùy lỗi | Mỗi lỗi một commit, có test tái hiện lỗi. | Theo lỗi | Theo lỗi |

**Test tay của branch 5:**
1. `docker compose up -d --build api`, rồi seed lịch sử:
   ```powershell
   docker compose exec api python -m scripts.seed_practice_demo
   Invoke-RestMethod "$api/stats/overview" -Headers $h
   Invoke-RestMethod "$api/stats/history" -Headers $h
   ```
   Kỳ vọng: `history` có nhiều điểm trong 14 ngày với điểm tăng dần, `current_streak` nhỏ hơn `longest_streak` (do có ngày nghỉ), `mistakes` có các từ lặp lại.
2. Thử `--reset` rồi seed lại: số liệu không bị nhân đôi.
3. Luyện thử lesson `a3` qua PowerShell: gõ `i cannot believe it is already december` cho câu `a301`, kỳ vọng điểm `1.0` (chuẩn hóa viết tắt).
4. Chạy `smoke_practice` vẫn `ALL CHECKS PASSED`.

**Xong khi:** test pass; seed và smoke chạy được trên Docker; `docs/design/practice-integration-checklist.md` đủ nội dung.
**Bàn giao cho branch 6:** hệ thống ổn định, có test end-to-end và dữ liệu mẫu.

---

### Branch 6 – `feature/scoring-cer-strategy` (tuần 10)

**Mục tiêu:** chứng minh Open/Closed và đạt độ phủ test.
**Chạm file chung:** chỉ thêm 1 dòng vào `backend/requirements-dev.txt` (`pytest-cov`).

| Commit | Tạo / sửa | Nội dung chính | Test tự động | Lệnh test |
|---|---|---|---|---|
| 6.1 `feat(scoring): add character error rate strategy` | `domain/services/scoring/cer.py` | `CharacterErrorRateScoring`, tên `cer`, `@scoring_strategy("cer")`, dùng `levenshtein_distance`. **Commit này chỉ được có file mới.** | `tests/scoring/test_scoring_cer.py`: golden mục 3.4 (`distance=5`, `reference_chars=37`, score `≈ 0.8649`), rỗng, giống nhau, gõ quá dài thì score vẫn ≥ 0 | `& $py -m pytest tests/scoring/test_scoring_cer.py -v` |
| 6.2 `test(scoring): add extensibility and decoupling tests` | `tests/practice/test_practice_extensibility.py` | `available()` có đủ 5 tên; chạy luồng practice với strategy đăng ký ngay trong test; chạy luồng với repository giả, không DB, không mạng. | chính file này | `& $py -m pytest tests/practice/test_practice_extensibility.py -v` |
| 6.3 `build: add pytest-cov for coverage reports` | Sửa `requirements-dev.txt` | Thêm `pytest-cov>=5`. | Cài lại và chạy lệnh coverage | `& $py -m pip install -r requirements-dev.txt` |
| 6.4 `test(practice): raise coverage of scoring and practice` | Test bổ sung theo kết quả đo | Mục tiêu ≥ 90% cho `app/domain/services` và `app/application`. | Theo phần thiếu | Lệnh coverage dưới đây |

```powershell
& $py -m pytest --cov=app/domain/services --cov=app/application --cov-report=term-missing
```

**Test tay của branch 6:**
1. `& $py -m scripts.try_scoring "She sells sea shells by the sea shore." "she sell sea shells by sea shore"` giờ in thêm `cer: 0.8649`.
2. Kiểm tra "một file mới, không sửa file cũ": sau khi **bạn commit** 6.1, chạy `git show --stat --name-status HEAD`: chỉ có dòng `A` (thêm file mới), không có `M`.
3. Build lại API rồi `Invoke-RestMethod "$api/practice/strategies" -Headers $h`: danh sách tự có `cer`. Tạo session với `"strategy":"cer"` và nộp bài thử.

**Xong khi:** test pass, coverage đạt mục tiêu, bằng chứng `git show` chỉ có `A`.

---

### Branch 7 – `docs/practice-scoring-patterns` (tuần 11–12)

**Mục tiêu:** tài liệu nộp và kịch bản demo. **Chạm file chung:** không.

| Commit | Tạo / sửa | Nội dung chính |
|---|---|---|
| 7.1 `docs(practice): document strategy facade and builder patterns` | `docs/patterns/strategy.md`, `facade.md`, `builder.md` | Mỗi file: vấn đề, vì sao chọn, class diagram (mermaid) khớp code thật, đoạn code lấy từ repo, cách trả lời "vì sao dùng pattern này ở đây?". Mục Builder nêu cả `FeedbackReportBuilder` và `StatsFilterBuilder`. |
| 7.2 `docs(practice): update design doc with as built details` | Sửa `docs/design/practice-scoring.md` | Cập nhật theo thực tế (số liệu, mã lỗi, ERD cuối), thêm dòng vào "Lịch sử thay đổi". |
| 7.3 `docs(practice): add practice demo script` | `docs/design/practice-demo-script.md` | Kịch bản demo phần D 4–5 phút: chạy `seed_practice_demo`, luyện một câu rồi tô màu từng từ, đổi strategy, thêm strategy mới `cer` ngay trên màn hình, dashboard. Kèm lệnh PowerShell cho từng bước và câu hỏi dự phòng. |

**Test tay:** đọc tài liệu, kiểm mermaid hiển thị; tập chạy đúng từng lệnh trong kịch bản demo từ môi trường sạch (`docker compose down -v`, rồi `up`, seed, demo). Mỗi lệnh phải chạy đúng như ghi.
**Xong khi:** đủ 3 file pattern; kịch bản demo đã tập chạy trọn một lần.

---

## 6. Rủi ro và cách xử lý

| Rủi ro | Xử lý |
|---|---|
| Migration của người khác trùng `down_revision` với D | Quy tắc Alembic mục 2.4. Branch 3 để migration gần cuối. Branch 4 không có migration. |
| Branch 3 lớn, khó review | PR Draft sớm, review từng commit; mỗi commit tự chứa test. |
| C đổi tên cột sentence | Chỉ sửa mapper ở bước nối dữ liệu (mục 8); domain giữ nguyên. |
| A/C chưa xong khi tới tuần 10 | Không chặn gì: mọi thứ chạy bằng dữ liệu mẫu và auth tạm. |
| Auth tạm lọt vào bản demo cuối | Mục 8 bước 1 và bước 5 (kiểm không còn chuỗi `X-Debug-User-Id` trong `app/`). |
| Contract lệch với E | Mục 3.9; golden test và `smoke_practice.py` phát hiện sớm. |
| `pip` nhầm Python 3.10 | Mục 4.1: luôn dùng `python -m pip` và `$py`. |
| Docker không thấy code mới | Không có bind mount: luôn `docker compose up -d --build api` sau khi đổi code. |
| Test trùng tên file | Quy tắc 2.3; pytest báo lỗi import ngay nếu trùng. |

---

## 7. Prompt mẫu giao AI

Giao **từng commit một**, chỉ giao commit kế tiếp sau khi bạn đã tự commit commit trước. Thay `<BRANCH>`, `<BASE>`, `<COMMIT>`.
`<BASE>` là `develop` nếu branch trước đã merge, ngược lại là tên branch trước (xem mục 1).

```text
Bạn đang làm phần D (Backend Practice/Scoring) của dự án dictation-web
(d:\KTPM\CK\dictation-web). Nguồn sự thật: plan_phan_D.md — mục 0 (cách làm việc),
2 (quy tắc chung), 3 (thiết kế dùng chung), 4 (hướng dẫn test) và phần của branch <BRANCH>.

Việc cần làm: commit <COMMIT> của branch <BRANCH>.

QUY TẮC GIT (bắt buộc):
- Chỉ được tạo branch cục bộ. KHÔNG git commit, KHÔNG git push, KHÔNG merge/rebase/reset/
  stash/checkout file. Để thay đổi ở trạng thái chưa commit trong working tree.
- Nếu branch <BRANCH> chưa tồn tại: git switch <BASE>; git switch -c <BRANCH>.
  Nếu đã tồn tại thì git switch <BRANCH>. Nếu working tree đang có thay đổi chưa commit
  không thuộc commit này thì DỪNG và hỏi tôi.

QUY TRÌNH:
1. Đọc CONTRIBUTING.md, plan_phan_D.md (các mục nêu trên), và các file đã có mà commit này
   phụ thuộc.
2. Chỉ tạo hoặc sửa đúng các file được liệt kê cho commit này. Không sửa file của A/B/C/E,
   trừ các dòng thêm vào file chung được phép (mục 2.4).
3. domain/ và application/ chỉ dùng thư viện chuẩn. Port là ABC với async def. Dùng đúng chữ
   ký ở mục 3.3 và số liệu golden ở mục 3.4.
4. Viết test tự động theo cột "Test tự động". Tên file test phải duy nhất.
5. Trong backend/ chạy (dùng .\.venv\Scripts\python.exe, KHÔNG dùng pip trần):
   ruff format . ; ruff check . ; pytest. Sửa đến khi pass hết. Chạy riêng lệnh test của
   commit này và dán kết quả.
6. Với commit có migration: làm theo quy tắc Alembic mục 2.4 (git fetch, so sánh migration
   của origin/develop; nếu lạ thì dừng và báo tôi).
7. KHÔNG tự chạy docker compose down -v hoặc bất kỳ lệnh xóa dữ liệu nào.

BÁO CÁO CUỐI (bắt buộc):
- Danh sách file đã tạo/sửa.
- Kết quả từng lệnh test (số test pass).
- Hướng dẫn test tay cho commit này, chép đúng lệnh từ plan và nêu kết quả kỳ vọng.
- Điểm lệch so với plan (nếu có) và điều tôi cần review.
- Lệnh git để tôi tự chạy sau khi test xong:
    git add <các đường dẫn cụ thể, không dùng git add .>
    git commit -m "<message đúng như trong plan>"
```

Prompt riêng cho commit 3.5 và các commit có chạy Docker, thêm đoạn:

```text
Sau khi viết code, hướng dẫn tôi chạy trên Docker theo mục 4.3, 4.4, 4.5 và mục "Test tay"
của branch. Với migration: hướng dẫn tôi chạy alembic heads (phải một dòng), downgrade -1,
rồi upgrade head. Nếu bạn tự chạy Docker được thì chạy và báo kết quả; nếu không thì để tôi chạy.
```

---

## 8. Nối dữ liệu thật khi A và C xong (không thuộc 7 branch)

Làm khi A đã merge auth và C đã merge bảng lesson/sentence vào `develop`. Dùng 1 branch nhỏ: `feature/practice-real-data-wiring` (tạo từ `develop`). Mỗi bước là một commit, có test:

| Bước | Việc | Test |
|---|---|---|
| 1 | Thay `get_current_user_id` bằng dependency auth của A (sửa `api/dependencies/practice.py`, `stats.py`); **xóa** `current_user.py` và header `X-Debug-User-Id`; cập nhật `dependency_overrides` trong test | `& $py -m pytest tests/practice tests/stats -v`; gọi API không token → 401 thật |
| 2 | Viết `SqlAlchemySentenceReader`: đọc model của C, ánh xạ sang `ReferenceSentence` (nếu tên cột khác thì xử lý trong mapper, **không đổi domain**); đổi `get_sentence_reader` sang bản SQL, giữ `SampleSentenceReader` cho dev/test | `test_practice_sentence_reader_mapper.py` |
| 3 | Migration thêm FK `practice_sessions.lesson_id → lessons.id` và `attempts.sentence_id → sentences.id` (`ON DELETE RESTRICT`: lesson đã có lịch sử không xóa cứng được, cần thống nhất với C về xóa mềm). Kiểm migration lạ trước (mục 2.4). Dữ liệu demo cũ không khớp thì chạy `seed_practice_demo --reset` hoặc xóa ở môi trường dev | `alembic heads` một dòng; `upgrade → downgrade -1 → upgrade` qua |
| 4 | Cập nhật `smoke_practice.py` và `seed_practice_demo.py` dùng lesson thật; chạy luồng từ giao diện của E với video thật | `smoke_practice` pass trên dữ liệu thật |
| 5 | Kiểm `Get-ChildItem app -Recurse -Filter *.py \| Select-String -Pattern "X-Debug-User-Id"` **không còn kết quả**; cập nhật `docs/design/practice-scoring.md` | Thủ công |

---

## 9. Lịch tham chiếu

| Tuần | Branch | Mốc |
|---|---|---|
| 2 | 1 | Contract v1 |
| 3–4 | 2 | Bộ chấm điểm + công cụ thử chấm |
| 5–6 | 3 | **Milestone 2**: một bài luyện hoàn chỉnh |
| 7 | 4 | Dashboard thống kê |
| 8–9 | 5 | Dữ liệu mẫu, test end-to-end |
| 10 | 6 | Demo Open/Closed, coverage |
| 11–12 | 7 | Tài liệu pattern, demo |
| Khi A và C xong | Mục 8 | Nối dữ liệu thật |

> [!TIP]
> Nếu trễ tiến độ, giữ 1, 2, 3, 6 (lõi chấm điểm, luyện tập, demo mở rộng). Cắt hoặc rút gọn branch 4 (còn `/stats/overview` và `/stats/mistakes`) và branch 5 trước.

## 10. Các quyết định đã chốt (có thể đổi nếu bạn muốn)

- Công thức điểm theo mục 3.1 (quyết định 4, 5, 6): điểm bài lấy lần mới nhất mỗi câu và chia cho tất cả câu trong lesson.
- Auth tạm bằng header `X-Debug-User-Id` (chỉ dev/test) cho đến mục 8.
- Dữ liệu câu mẫu cố định (mục 3.8) cho đến mục 8.
- Không làm cloze mode.
- FK `ON DELETE RESTRICT` sẽ quyết định cùng C ở mục 8 bước 3.
- AI chỉ tạo branch và viết code. Bạn tự commit và push. Nếu muốn AI commit cục bộ (vẫn không push), sửa dòng "KHÔNG git commit" trong prompt ở mục 7.
