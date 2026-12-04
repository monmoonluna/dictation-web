# Mô Tả Phần D (Backend – Practice / Scoring) & Chi Tiết 7 Nhánh Triển Khai

Tài liệu này tóm tắt **vai trò, phạm vi nghiệp vụ, kiến trúc, 3 Design Pattern** của thành viên **D** trong đồ án `dictation-web`, kèm **chi tiết chức năng cần triển khai trên từng nhánh** (7 nhánh từ tuần 2 đến tuần 12).

---

## Phần 1. Mô Tả Nhiệm Vụ Phần D

### 1.1 Vai trò trong hệ thống
Bạn phụ trách **"bộ não chấm điểm, phản hồi và thống kê"** của ứng dụng luyện nghe chép chính tả:
* Nhận **câu chuẩn** (từ module Lesson/Sentence của C, hoặc dữ liệu mẫu khi C chưa xong) và **câu người học gõ** (từ Frontend của E gửi lên).
* Chuẩn hóa văn bản, chấm điểm theo thuật toán được chọn, phân tích lỗi đến từng từ (`correct`, `wrong`, `missing`, `extra`), sinh gợi ý theo 3 mức.
* Lưu lại lịch sử luyện tập, tính điểm toàn bài, và tổng hợp số liệu tiến độ (streak, điểm theo thời gian, từ hay sai) cho Dashboard.

```text
(B) Ingestion ─► (C) Tạo câu + timestamp ─► [D] Chấm điểm + Phản hồi + Thống kê ─► (E) Tô màu & Dashboard
```

### 1.2 Hai module phụ trách
| Module | Nội dung chính |
|---|---|
| **M5. Chấm điểm & Phản hồi** | - Chuẩn hóa văn bản trước khi chấm (chữ thường, dấu câu, mở rộng từ viết tắt như `don't` → `do not`).<br>- Căn hàng và so sánh từng từ, phân loại đúng / sai / thiếu / thừa.<br>- Hỗ trợ nhiều thuật toán chấm điểm hoán đổi được.<br>- Quản lý phiên luyện tập (bắt đầu, nộp từng câu, gõ lại nhiều lần, gợi ý 3 mức, bỏ qua câu, kết thúc và tính điểm cả bài). |
| **M6. Tiến độ & Thống kê** | - Tổng quan kết quả (tổng số lần nộp, số câu bỏ qua, điểm trung bình, điểm cao nhất, số phiên hoàn thành).<br>- Chuỗi ngày luyện tập liên tiếp (`current_streak`, `longest_streak` tính theo UTC).<br>- Biểu đồ điểm trung bình theo ngày (lọc theo khoảng thời gian, theo bài học).<br>- Thống kê các từ hay gõ sai nhất và phân bổ loại lỗi. |

### 1.3 Ba Design Pattern của Phần D
1. **Strategy (`ScoringStrategy` + `ScoringStrategyRegistry`):**
   * *Vấn đề:* Cần hỗ trợ nhiều thuật toán chấm (`exact_match`, `levenshtein`, `wer`, `word_by_word`, `cer`) mà không dùng chuỗi `if/else` dài và không sửa code cũ khi thêm thuật toán mới.
   * *Cách làm:* Mỗi thuật toán là 1 class kế thừa `ScoringStrategy` (`async calculate(reference, hypothesis) -> ScoringResult`) và gắn decorator `@scoring_strategy("tên")`. Hệ thống tự động quét package để đăng ký.
2. **Facade (`PracticeFacade`, `LessonFacade`):**
   * *Vấn đề:* Một thao tác như nộp bài cần phối hợp nhiều bước (kiểm tra quyền session → lấy câu → chuẩn hóa → chấm điểm → căn hàng từ → dựng feedback → lưu DB).
   * *Cách làm:* Controller API chỉ gọi 1 phương thức gọn nhẹ trên Facade; Facade điều phối các Use Case bên dưới.
3. **Builder (`FeedbackReportBuilder`, `StatsFilterBuilder`):**
   * *Vấn đề:* Đối tượng `FeedbackReport` và bộ lọc thống kê `StatsFilter` có nhiều thành phần tùy chọn và cần kiểm tra ràng buộc trước khi tạo.
   * *Cách làm:* Dựng từng phần qua các method nối chuỗi (`.with_word_diff().with_score().with_hints().build()` hoặc `.for_user().between().limit().build()`), trả về đối tượng bất biến (immutable).

### 1.4 Nguyên tắc kiến trúc & Chống xung đột
* **Hexagonal Architecture:** Tầng `domain/` và `application/` **chỉ dùng thư viện chuẩn Python**, tuyệt đối không import `sqlalchemy`, `fastapi`, `pydantic`.
* **Port bất đồng bộ:** Mọi Port (`ABC`) phải dùng `async def` (để `tests/test_ports.py` luôn pass).
* **Độc lập với A và C:** Dùng auth tạm (`X-Debug-User-Id` ở dev/test) và `SampleSentenceReader` (dữ liệu câu cố định) để toàn bộ tính năng chạy và test được ngay, không chờ người khác.
* **Không chạm file chung của người khác:** Chỉ thêm dòng khi cần đăng ký ở `domain/ports/__init__.py`, `database/models/__init__.py`, `api/router.py`.

---

## Phần 2. Chi Tiết Chức Năng Ở 7 Nhánh

| # | Tên nhánh | Tuần | Trạng thái hiện tại | Mục tiêu chính |
|---|---|---|---|---|
| 1 | `docs/practice-scoring-design` | 2 | **Đã hoàn thành (local)** | Chốt thiết kế DB, API contract v1, sơ đồ pattern |
| 2 | `feature/scoring-strategies` | 3–4 | **Đã hoàn thành (local)** | Bộ chấm điểm độc lập & công cụ CLI thử chấm |
| 3 | `feature/practice-core` | 5–6 | **Đã hoàn thành (local)** | Lõi Practice, DB + Migration, Practice API, Smoke test |
| 4 | `feature/stats-api` | 7 | Chưa làm | Domain thống kê, truy vấn DB, Stats API |
| 5 | `feature/practice-demo-data` | 8–9 | Chưa làm | Dữ liệu demo nhiều ngày, test E2E, checklist nối thật |
| 6 | `feature/scoring-cer-strategy` | 10 | Chưa làm | Thêm thuật toán `cer` (demo Open/Closed), đo coverage |
| 7 | `docs/practice-scoring-patterns` | 11–12 | Chưa làm | Tài liệu 3 pattern nộp báo cáo & kịch bản demo |

---

### Nhánh 1: `docs/practice-scoring-design` *(Tuần 2 — Đã xong)*
* **Mục tiêu:** Chốt toàn bộ thiết kế kỹ thuật (v1) làm nguồn sự thật cho các nhánh sau và để Frontend (E) ghép giao diện.
* **Chức năng / Nội dung triển khai:**
  * Định nghĩa 14 quyết định thiết kế (thang điểm `[0, 1]`, điểm bài lấy attempt mới nhất mỗi câu chia đều cho tổng số câu trong bài, quy tắc gợi ý 3 mức, múi giờ UTC cho streak...).
  * Thiết kế **ERD** cho 3 bảng: `practice_sessions`, `attempts`, `attempt_word_errors` (kèm constraint và index).
  * Chốt **API Contract v1** cho 7 endpoint Practice + 3 endpoint Stats, payload mẫu, và bảng mã lỗi HTTP (`400`, `401`, `404`, `409`, `422`).
  * Chốt bộ **Golden Test Case** (`"She sells sea shells by the sea shore."` vs `"she sell sea shells by sea shore"`) để đối chiếu nhất quán giữa unit test, CLI và HTTP.
  * Vẽ sơ đồ lớp Mermaid ban đầu cho Strategy, Facade, Builder.
* **File chính:** `docs/design/practice-scoring.md`.

---

### Nhánh 2: `feature/scoring-strategies` *(Tuần 3–4 — Đã xong)*
* **Mục tiêu:** Xây dựng trọn vẹn bộ máy chấm điểm thuần túy ở tầng Domain, chạy không cần DB hay Web API.
* **Chức năng chi tiết:**
  1. **Strategy Registry (`registry.py`, `__init__.py`):** Cơ chế `@scoring_strategy("tên")` và `discover_strategies()` tự quét package; ném `UnknownScoringStrategyError` (`400 UNKNOWN_STRATEGY`) nếu tên không tồn tại.
  2. **Chuẩn hóa văn bản (`TextNormalizer`):** Lowercase, bỏ dấu câu, gộp khoảng trắng, giữ Unicode (`café`), và mở rộng bảng từ viết tắt (`don't` → `do not`, `can't` → `cannot`, `i'm` → `i am`, `gonna` → `going to`...). Hỗ trợ tắt/bật từng tùy chọn.
  3. **Căn hàng từ (`WordAligner` + `count_ops`):** Quy hoạch động căn hàng chuỗi từ chuẩn và chuỗi gõ với tie-break cố định (`diagonal` → `missing` → `extra`) để kết quả luôn xác định; trả về `list[WordDiffItem]` và bộ đếm 4 loại thao tác.
  4. **4 Chiến lược chấm điểm đầu tiên:**
     * `exact_match`: Khớp tuyệt đối chuỗi đã chuẩn hóa (`1.0` hoặc `0.0`).
     * `levenshtein`: Tương đồng ký tự `1 - dist / max(len_ref, len_hyp)` (dùng `levenshtein_distance` tự cài).
     * `wer`: Word Error Rate `max(0.0, 1 - (S + D + I) / N)`.
     * `word_by_word` *(mặc định)*: `correct / max(N_ref, N_hyp)`.
  5. **Công cụ thử chấm CLI (`scripts/try_scoring.py`):** Nhập 2 câu từ dòng lệnh để xem chuỗi sau chuẩn hóa, điểm của mọi strategy và bảng word diff từng dòng.
* **Kiểm thử:** 6 file unit test trong `backend/tests/scoring/` (bao gồm Golden Test cho cả 4 strategy).

---

### Nhánh 3: `feature/practice-core` *(Tuần 5–6 — Đã xong)*
* **Mục tiêu:** Đạt **Milestone 2** — thực hiện được trọn vẹn một phiên luyện nghe chép chính tả qua REST API và lưu xuống PostgreSQL.
* **Chức năng chi tiết:**
  1. **Entities & Ports:** `PracticeSession`, `Attempt`, `ReferenceSentence`; các Port async `PracticeSessionRepository`, `AttemptRepository`, `SentenceReader` cùng bản giả `InMemory*` để unit test không cần DB.
  2. **Feedback Builder & Hint Service:**
     * `FeedbackReportBuilder` dựng `FeedbackReport` bất biến (bắt buộc có `word_diff` và `score`).
     * `HintService` tạo gợi ý 3 mức (Mức 1: số từ; Mức 2: chữ cái đầu + `*`; Mức 3: từ chuẩn đầu tiên chưa đúng).
  3. **6 Use Cases + 2 Facades:**
     * `StartSession`: Kiểm tra mode (`full`), strategy, lesson có câu → tạo session (chỉ trả `id` và mốc thời gian, **giấu text đáp án**).
     * `SubmitAttempt`: Chuẩn hóa → chấm điểm → căn hàng → dựng feedback → lưu attempt kèm `hints_used`.
     * `SkipSentence`: Lưu attempt `skipped` với điểm `0.0`.
     * `GetHint`: Sinh gợi ý và tăng bộ đếm `hint_counts[sentence_id]` trên session.
     * `FinishSession` & `GetSessionResult`: Tính điểm trung bình toàn bài từ attempt **mới nhất** của mỗi câu (câu bỏ qua hoặc chưa làm = `0.0`), xác định `weakest_sentence_id`.
     * `PracticeFacade` & `LessonFacade` gom các use case cho tầng API.
  4. **Persistence & Migration:**
     * 3 ORM Model (`PracticeSessionModel`, `AttemptModel`, `AttemptWordErrorModel`) và 2 Repository SQLAlchemy (tự tách các từ sai/thiếu/thừa vào `attempt_word_errors` để phục vụ thống kê ở nhánh 4).
     * Migration `0002_create_practice_tables` (có sẵn toàn bộ index để nhánh 4 không cần migration mới).
  5. **Practice API (7 endpoints):**
     * `GET /api/v1/practice/strategies`
     * `POST /api/v1/practice/sessions`
     * `POST /api/v1/practice/sessions/{id}/attempts`
     * `POST /api/v1/practice/sessions/{id}/skip`
     * `GET /api/v1/practice/sessions/{id}/hint`
     * `POST /api/v1/practice/sessions/{id}/finish`
     * `GET /api/v1/practice/sessions/{id}/result`
     * Bắt lỗi `PracticeError` qua `PracticeErrorRoute` tùy biến (không sửa `main.py`).
     * Tạm dùng `get_current_user_id` (`X-Debug-User-Id`) và `SampleSentenceReader` (2 lesson mẫu `a1`, `a2`).
  6. **Script hỗ trợ:** `seed_dev_user.py` (tạo user thử trong DB) và `smoke_practice.py` (chạy kiểm tra cả luồng qua HTTP).

---

### Nhánh 4: `feature/stats-api` *(Tuần 7 — Chưa làm)*
* **Mục tiêu:** Cung cấp đầy đủ API thống kê cho Dashboard của người học (không cần tạo thêm migration DB).
* **Chức năng chi tiết:**
  1. **Builder thứ hai (`StatsFilterBuilder`):** Xây dựng `StatsFilter` với `.for_user()`, `.between(from, to)`, `.for_lesson()`, `.error_type()`, `.limit()` (validate `from <= to`, `limit` trong `1..100`).
  2. **Thuật toán tính Streak (`streak.py`):** Hàm thuần `compute_streak(days, today)` tính `current_streak` và `longest_streak` theo ngày UTC (chỉ tính attempt `submitted`; nếu hôm nay chưa luyện thì chuỗi kết thúc hôm qua vẫn giữ).
  3. **Use Cases & Port (`StatsRepository`):** `GetOverviewStats`, `GetProgressHistory`, `GetMistakeStats`, kèm bản giả `InMemoryStatsRepository`.
  4. **Truy vấn SQLAlchemy (`SqlAlchemyStatsRepository`):** Dùng `GROUP BY` trên bảng `attempts` và `attempt_word_errors`, lọc chặt theo `user_id` để cô lập dữ liệu giữa các user; `top_mistakes` hỗ trợ `wrong`/`missing`/`extra` qua `coalesce(expected_word, typed_word)`.
  5. **3 Stats Endpoints:**
     * `GET /api/v1/stats/overview`
     * `GET /api/v1/stats/history`
     * `GET /api/v1/stats/mistakes`
  6. **Mở rộng `smoke_practice.py`:** Tự động kiểm tra thêm 3 API thống kê sau khi chạy xong luồng luyện tập.

---

### Nhánh 5: `feature/practice-demo-data` *(Tuần 8–9 — Chưa làm)*
* **Mục tiêu:** Giúp kiểm thử và demo trọn vẹn mọi kịch bản (kể cả biểu đồ 14 ngày, đứt streak, từ hay sai lặp lại) **mà không phụ thuộc vào tiến độ của A và C**.
* **Chức năng chi tiết:**
  1. **Mở rộng dữ liệu mẫu (`demo_data.py`):** Bổ sung bài học mẫu `a3` gồm 6 câu có nhiều dạng viết tắt để test khả năng chuẩn hóa.
  2. **Sinh lịch sử luyện tập (`demo_history.py` + `scripts/seed_practice_demo.py`):** Hàm thuần sinh dữ liệu 14 ngày có chủ đích (điểm tăng dần, có 1 ngày nghỉ để test đứt chuỗi streak, các từ sai lặp lại). Hỗ trợ cờ `--reset` để dọn dữ liệu mẫu của user trước khi seed lại.
  3. **Test End-to-End (`test_practice_end_to_end.py`):** Kiểm tra toàn bộ vòng đời từ `start` → `submit` → `hint` → `skip` → gõ lại câu → `finish` → `result` → `stats` qua `TestClient`.
  4. **Tài liệu nối dữ liệu thật (`practice-integration-checklist.md`):** Checklist 5 bước và code mẫu để gắn auth của A và bảng `lessons`/`sentences` của C ngay khi họ merge.

---

### Nhánh 6: `feature/scoring-cer-strategy` *(Tuần 10 — Chưa làm)*
* **Mục tiêu:** Chứng minh nguyên lý **Open/Closed** (mở rộng không sửa code cũ) khi bảo vệ đồ án và nâng độ phủ test.
* **Chức năng chi tiết:**
  1. **Thêm thuật toán mới `cer` (`CharacterErrorRateScoring`):**
     * Tính `max(0.0, 1 - dist / len_ref)` theo ký tự, dùng lại `levenshtein_distance`.
     * Đặt `@scoring_strategy("cer")`.
     * **Yêu cầu đặc biệt:** Commit này **chỉ thêm 1 file mới** (và file test), không sửa bất kỳ file nào khác; API `GET /practice/strategies` tự động nhận diện thêm `cer`.
  2. **Test Extensibility & Decoupling:** Chứng minh có thể đăng ký strategy mới lúc runtime và chạy toàn bộ luồng practice chỉ với repository giả (không DB, không mạng).
  3. **Đo Coverage (`pytest-cov`):** Thêm `pytest-cov` vào `requirements-dev.txt`, bổ sung test để đạt **≥ 90% coverage** cho `app/domain/services` và `app/application`.

---

### Nhánh 7: `docs/practice-scoring-patterns` *(Tuần 11–12 — Chưa làm)*
* **Mục tiêu:** Hoàn thiện hồ sơ tài liệu báo cáo và kịch bản demo thực tế.
* **Chức năng chi tiết:**
  1. **Tài liệu 3 Design Pattern (`docs/patterns/strategy.md`, `facade.md`, `builder.md`):** Trình bày bài toán, lý do chọn, class diagram Mermaid khớp code thực tế, đoạn code trích từ repo, và câu trả lời mẫu cho phần hỏi đáp bảo vệ.
  2. **Cập nhật thiết kế theo thực tế (`practice-scoring.md`):** Đối chiếu và đồng bộ lại ERD, mã lỗi, payload sau khi code hoàn thiện.
  3. **Kịch bản Demo phần D (`practice-demo-script.md`):** Hướng dẫn từng bước chạy demo trong 4–5 phút (seed dữ liệu → luyện câu → tô màu diff → đổi strategy → thêm `cer` trực tiếp → xem dashboard).

---

## Phần 3. Việc Bổ Sung Sau Khi Nhóm Hoàn Thành (Ngoài 7 Nhánh)

Khi **A** merge xong Auth và **C** merge xong `lessons`/`sentences` vào `develop`, bạn tạo thêm 1 nhánh nhỏ **`feature/practice-real-data-wiring`** để nối hệ thống thật:
1. Thay `get_current_user_id` tạm bằng dependency Auth của A và xóa file `current_user.py` (kiểm tra không còn chuỗi `X-Debug-User-Id`).
2. Viết `SqlAlchemySentenceReader` ánh xạ từ bảng của C sang `ReferenceSentence` (không sửa tầng Domain).
3. Tạo migration thêm Foreign Key cho `practice_sessions.lesson_id → lessons.id` và `attempts.sentence_id → sentences.id`.
4. Chạy lại `smoke_practice.py` trên dữ liệu video/bài học thật.
