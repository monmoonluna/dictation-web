# Kịch bản demo extensibility (tuần 10, mục 10.5)

Mục demo số 4 của `PLAN_Dictation_App.md`: *"Chứng minh Extensibility (3 phút):
thêm một `ScoringStrategy` / `MediaSource` mới ngay trên màn hình bằng 1 class,
không sửa code cũ."* Tài liệu này là kịch bản chạy thật, kèm lời thoại gợi ý và
phương án dự phòng.

## Chuẩn bị trước buổi demo

Chạy API ngoài Docker nên **không có bước nào tự động** như container `api`
(container tự `alembic upgrade head` và tự lấy biến môi trường từ compose). Làm
đúng thứ tự dưới đây, trước buổi demo chứ không phải lúc đang trình bày.

1. **Tạo `backend/.env`:**

   ```bash
   cp backend/.env.example backend/.env
   ```

   Rồi sửa mật khẩu trong `DATABASE_URL` của `backend/.env` cho khớp
   `POSTGRES_PASSWORD` trong `.env` ở gốc repo — hai file mẫu để hai giá trị
   khác nhau (`change_me` và `change_this_password`), cứ copy xong là lệch.
   Settings đọc `.env` theo thư mục đang chạy
   (`env_file=".env"` trong `app/infrastructure/config/settings.py`), nên file
   phải nằm ở `backend/`, không phải ở gốc repo.

2. **Dựng DB và Redis:** `docker compose up -d postgres redis` (hoặc Postgres và
   Redis cài sẵn trên máy, miễn là `DATABASE_URL` / `REDIS_URL` trỏ đúng).

3. **Migrate:** từ `backend/`, `alembic upgrade head`. Container `api` tự chạy
   bước này khi khởi động, đường ngoài Docker thì **không**: schema trống thì
   `POST /auth/register` và `POST /auth/login` trả 500.

4. **Seed dữ liệu demo:** từ `backend/`, `python -m scripts.seed_demo_data`
   (PR #80) để có tài khoản `admin@example.com` / `learner@example.com` và 3 bài
   học đã xử lý sẵn.

5. **Chạy API:** từ `backend/`, `uvicorn app.main:app --reload`. `--reload` là
   điều kiện bắt buộc của kịch bản 1, và đó cũng là lý do demo không chạy API
   trong Docker: `docker-compose.yml` chỉ mount volume `media-data` chứ không
   mount mã nguồn, còn `backend/Dockerfile` bake code bằng `COPY . .` với `CMD`
   không có `--reload` — file tạo trên máy không vào được container đang chạy.

6. **Đăng nhập trên Swagger trước:** mở `http://localhost:8000/docs`, gọi
   `POST /api/v1/auth/login` bằng một tài khoản seed, copy `access_token`, bấm
   **Authorize** rồi dán token vào. `GET /api/v1/practice/strategies` nhận
   `CurrentUserDep` (`HTTPBearer`), nên chưa Authorize là 401
   `INVALID_TOKEN` — làm trước để bước 2 của kịch bản không vướng. Mở sẵn luôn
   endpoint này trên Swagger để lúc demo chỉ cần bấm **Execute**.

Chuẩn bị thêm:

- Mở sẵn 3 file trong editor:
  - `backend/app/domain/ports/scoring_strategy.py` (port, 1 method),
  - `backend/app/domain/services/scoring/word_by_word.py` (một strategy có sẵn),
  - `backend/app/domain/services/scoring/registry.py` (decorator `@scoring_strategy`).
- Phương án dự phòng: video quay sẵn toàn bộ kịch bản (nhiệm vụ 12.3), và kịch
  bản 3 ở dưới — nó đọc registry trực tiếp bằng `python -c`, không cần Swagger,
  không cần token, không cần DB.

## Kịch bản 1 — thêm `ScoringStrategy` bằng 1 class (live, ~3 phút)

**Bước 1 (30s) — cho hội đồng xem hợp đồng.** Mở
`scoring_strategy.py`: mọi thuật toán chấm chỉ phải cài một method
`async calculate(reference, hypothesis) -> ScoringResult`. Use case, API và DB
không biết thuật toán nào tồn tại.

**Bước 2 (30s) — chứng minh trạng thái trước.** Gọi
`GET /api/v1/practice/strategies` trên Swagger (đã Authorize ở bước 6 phần
chuẩn bị; chưa có token thì endpoint này trả 401 `INVALID_TOKEN`) → 4 strategy:
`exact_match`, `levenshtein`, `wer`, `word_by_word`.

**Bước 3 (90s) — viết class mới.** Tạo file
`backend/app/domain/services/scoring/first_word.py`:

```python
from app.domain.ports.scoring_strategy import ScoringResult, ScoringStrategy
from app.domain.services.scoring._bounds import validate_scoring_bounds
from app.domain.services.scoring.registry import scoring_strategy


@scoring_strategy("first_word")
class FirstWordStrategy(ScoringStrategy):
    """Demo: score 1.0 when the answer starts with the reference's first word."""

    async def calculate(self, reference: str, hypothesis: str) -> ScoringResult:
        ref_tokens, hyp_tokens = validate_scoring_bounds(reference, hypothesis)
        if not ref_tokens:
            return ScoringResult(score=0.0)
        hit = bool(hyp_tokens) and hyp_tokens[0].lower() == ref_tokens[0].lower()
        return ScoringResult(score=1.0 if hit else 0.0, details={"first_word": float(hit)})
```

Dòng `validate_scoring_bounds` là một phần của hợp đồng:
`test_all_strategies_enforce_identical_length_budget` chạy **mọi** strategy
trong registry qua input quá dài và đòi `InputTooLongError`.

**Bước 4 (30s) — chứng minh không sửa code cũ.** Lưu file là `--reload` nạp
lại; gọi lại `GET /api/v1/practice/strategies` → danh sách có thêm
`first_word`. Nộp một attempt với `"strategy": "first_word"` nếu còn thời gian.

**Nếu API đang chạy trong Docker** thì `docker compose restart api` **không**
đủ (lý do ở mục chuẩn bị: không mount mã nguồn, không `--reload`): phải copy
file vào container rồi restart.

```bash
docker compose cp backend/app/domain/services/scoring/first_word.py api:/app/app/domain/services/scoring/first_word.py
docker compose restart api
```

Live-code ngoài Docker với `--reload` gọn hơn, nên demo đi đường đó.

**Lời thoại chốt:** *"Registry tự quét package bằng `pkgutil`
(`discover_strategies` trong `scoring/__init__.py`), nên thêm thuật toán là thêm
đúng một file. Không use case, endpoint hay bảng DB nào phải sửa — đây là
Strategy + auto-discovery, và là lý do nhóm tách port khỏi hạ tầng."*

**Dọn sau demo:** xóa `first_word.py`. Nếu quên,
`tests/scoring/test_scoring_golden_cases.py` sẽ fail vì nó pin danh sách
strategy — nhắc luôn với hội đồng: hợp đồng được test giữ, thêm thuật toán
"chui" cũng bị CI bắt.

## Kịch bản 2 — `MediaSource` mới: kể bằng PR đã merge (~1 phút)

Không live-code phần này (cần media thật), mà chỉ vào PR #71 (`PodcastSource`)
và PR #55 (adapter YouTube) như bằng chứng đã xảy ra hai lần:

- Class mới cài port `MediaSource` (`get_media`, `get_metadata`) —
  `app/infrastructure/adapters/sources/podcast_source.py`.
- Đăng ký một dòng vào `MediaSourceFactory` tại composition root
  (`app/container.py`) — factory có registry nên **không sửa class factory**
  (xem docstring `app/application/factory.py`).
- Thêm giá trị enum `SourceType.PODCAST` **và** một migration mở rộng CHECK
  `ck_lessons_source_type` (hiện do
  `alembic/versions/20261202_0007_lesson_source_type_check.py` dựng, liệt kê
  `'local_file', 'youtube', 'podcast'`). Không có migration thì
  `test_head_migration_check_matches_source_type_enum` fail: nó so danh sách
  trong CHECK ở head với các giá trị của `SourceType`.

**Lời thoại chốt:** *"Lõi xử lý job, worker và API không đổi một dòng nào khi
thêm nguồn podcast — diff của PR #71 là bằng chứng. Ba điểm nối được thiết kế
để mở là enum `SourceType`, một dòng đăng ký ở composition root và một migration
cập nhật CHECK của DB."*

## Kịch bản 3 — dự phòng khi không có mạng/máy yếu

- Thay vì Swagger: chạy
  `python -c "from app.domain.services.scoring.registry import ScoringStrategyRegistry; print(ScoringStrategyRegistry.available())"`
  (từ `backend/`, venv đã kích hoạt) trước và sau khi thêm file.
- Thay vì thêm strategy: bật `WORKER_DEMO_MODE=true` rồi chỉ vào
  `choose_preparer` trong `app/worker/__main__.py` — cùng một port
  `MediaPreparer`/`Transcriber`, hai bộ cài đặt (thật và giả) tráo cho nhau
  bằng một biến môi trường, không sửa handler.

## Câu hỏi hội đồng có thể hỏi

| Câu hỏi | Trả lời ngắn |
|---|---|
| Vì sao registry không hardcode danh sách? | `pkgutil.iter_modules` quét package; decorator tự đăng ký khi module được import. Thêm file là đủ, và golden test vẫn pin danh sách để không ai thêm "chui". |
| Thêm nguồn media có phải sửa enum không? | Có, và đúng ba chỗ: giá trị mới trong `SourceType`, một dòng `factory.register(...)` ở `container.py`, và một migration mở rộng CHECK `ck_lessons_source_type` — `SourceType` là hợp đồng với cả API và DB. Ba điểm mở có chủ ý, phần lõi (use case, worker, API) không đổi; `test_head_migration_check_matches_source_type_enum` canh để không ai quên migration. |
| Nếu strategy mới chấm sai thì sao? | Hai tầng: `test_golden_case_all_four_strategies` pin danh sách và số điểm của 4 strategy chính thức, còn `test_all_strategies_enforce_identical_length_budget` ép **mọi** strategy trong registry tôn trọng giới hạn input. Strategy mới muốn thành chính thức phải có case vàng riêng. |
