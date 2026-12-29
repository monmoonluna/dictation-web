# Báo cáo kiểm thử và coverage

Deliverable **tuần 10** ("Báo cáo coverage") và mục 8.6 của
`PLAN_Dictation_App.md`. Mọi số liệu dưới đây là kết quả chạy thật trên nhánh
`develop`, không phải mục tiêu.

| | |
|---|---|
| **Ngày đo** | **2026-12-29** (bản trước: 2026-12-06) |
| **Nhánh** | `develop` tại `59b9d40` (merge PR #90); bản trước đo tại `10aeead` |
| **Backend** | Python 3.13, pytest 9 + pytest-asyncio + pytest-cov, Windows |
| **Frontend** | vitest 5 + @vitest/coverage-v8 (provider v8), Node 24, Windows |
| **Hạ tầng khi đo** | **không** có PostgreSQL/Redis cho test → test tích hợp tự bỏ qua. CI thì có (xem mục 5) |

Bản đo trước (2026-12-04, tại merge PR #43) có 1565 test backend và 307 test
frontend; phần chênh là code vào `develop` sau đó (đợt merge #54–#77: ingestion
API + upload, job control đợt 5, `PodcastSource` + SSRF guard, admin audit log
UI, rate limiting, practice/audit/bảo mật, chuẩn hóa NFC).

---

## 1. Cách chạy lại

### Backend

```powershell
cd backend
pytest --cov=app --cov-report=term-missing
```

Kèm test tích hợp (cần PostgreSQL và Redis **dùng riêng cho test** — test
migration xóa và dựng lại schema `public` của DB đó):

```powershell
cd backend
$env:TEST_DATABASE_URL = "postgresql+asyncpg://test:test@localhost:5432/test"; $env:TEST_REDIS_URL = "redis://localhost:6379/15"; pytest --cov=app --cov-report=term-missing
```

### Frontend

```powershell
cd frontend
npm run test:coverage
```

---

## 2. Kết quả tổng hợp

| Thành phần | Test file | Test | Pass | Skip | Fail | Coverage (statements) |
|---|---|---|---|---|---|---|
| Backend (`backend/app`) | 130 | **2771** | 2565 | 206 | **0** | **91,8 %** (8759/9539 dòng lệnh) |
| Frontend (`frontend/src`) | 26 | **328** | 328 | 0 | **0** | **89,5 %** |
| **Tổng** | 156 | **3099** | 2893 | 206 | **0** | — |

Chi tiết frontend: statements 89,51 % · branches 79,44 % · functions 91,24 % ·
lines 89,58 %. Thời gian chạy frontend 1 phút 50 giây; backend chạy nền nên lần
này không ghi lại được con số (bản 6/12 là 4 phút 20 giây).

So với bản 6/12 (2423 pass / 194 skip backend, 313 frontend): phần tăng là các
PR merge sau đó — #84/#85 (phụ đề YouTube + gộp cue ngắn), #87 (UI upload, +15
test `CreateLessonPage`), #88 (route media, +34 test), #90 (seed ghi audio thật,
+30 test). Coverage backend đi từ 92 % xuống **91,8 %** vì #88 và #90 thêm code
ở `app/infrastructure` (lưu và đọc media) — tầng vốn chỉ phủ hết khi chạy test
tích hợp, mà lần đo này vẫn chạy khan.

**206 test backend bị skip không phải test lỗi**: đó là test tích hợp (marker
`integration`, tự bỏ qua khi thiếu `TEST_DATABASE_URL` / `TEST_REDIS_URL`) và
test chạy model Whisper thật (marker `whisper`, cần `RUN_WHISPER_TESTS=1`). Đây
là lý do của những con số thấp ở bảng mục 4.

**Ghi chú về thời gian chờ của test frontend.** Bản đo 2026-12-04 từng phải nới
bốn ngưỡng chờ vì jsdom chiếm ~70 % thời gian dựng môi trường và các test trang
dài hết thời gian chờ chứ không sai logic (chi tiết trong lịch sử file này).
Lần đo này giữ nguyên các ngưỡng đó và xanh ngay một lượt: 328/328.

---

## 3. Coverage backend theo tầng kiến trúc

| Tầng | Dòng lệnh | Coverage | Nhận xét |
|---|---|---|---|
| `app/domain` | 1715/1748 | **98 %** | Toàn bộ logic nghiệp vụ: entity, value object, scoring, state của Job, khung ingest |
| `app/api` | 1207/1224 | **99 %** | Endpoint, schema, middleware, dependency (gồm rate limit, admin, audit, route media) |
| `app/application` | 2048/2084 | **98 %** | Use case, facade, command, handler, decorator, pipeline tách câu |
| `app/container.py` | 54/54 | 100 % | Composition root |
| `app/main.py` | 19/19 | 100 % | |
| `app/worker` | 168/176 | **95 %** | Đã có test wiring cho `__main__.py` (PR #76) |
| `app/infrastructure` | 3548/4234 | **84 %** | Phần thiếu chủ yếu là các repository SQLAlchemy (chỉ chạy trong test tích hợp) + nhánh mạng của `ssrf_guard`/`_ytdlp_runner` |
| **Tổng** | **8759/9539** | **91,8 %** | |

Hình dạng này đúng như Hexagonal Architecture mong đợi: **phần giá trị nhất
(domain, application) gần 100 % và test được không cần hạ tầng**, phần phụ thuộc
công nghệ mới cần container để kiểm.

### Các pattern đã có test riêng

| Pattern | Test | Coverage file liên quan |
|---|---|---|
| Repository (#1) | `test_repository_contract.py`, `test_ports.py` | port 100 %; adapter in-memory 85–100 % |
| Singleton (#2) | `test_singleton.py` | `config/settings.py` 100 %, `queue_client.py` 89 % |
| Decorator (#3) | `test_cached_transcriber.py`, `test_transcription_options.py`, `test_timed_use_case.py`, `test_prune_transcript_cache.py` | `cached_transcriber.py` **100 %**, `decorators/timed.py` 100 % |
| Factory (#4) | `tests/ingestion/test_factory.py` | `application/factory.py` 100 % |
| Adapter (#5) | `test_local_file_source.py`, `test_validation.py`, `test_media_hash.py`, `test_ffmpeg_adapter.py` | `local_file_source.py` **97 %**, `ffmpeg_adapter.py` 94 % |
| Template Method (#6) | `tests/ingestion/test_template_method.py`, `test_ingestion_media_preparer.py` | `ingestion_template.py` **100 %**, `ingestion_media_preparer.py` 94 % |
| Command (#7) | `test_process_media_command.py`, `test_process_media_handler.py`, `test_command_queue.py` | `commands/process_media.py` 100 %, `process_media_handler.py` 97 %, `redis_command_queue.py` 100 % |
| State – Job (#8) | `test_job_state.py` (ma trận trạng thái × hành động), `test_job_invariants.py`, `test_job_error_status.py` | `job.py` 99 %, `job_states.py` 100 % |
| Chain of Responsibility (#9) | `tests/pipeline/test_pipeline_chain.py`, `tests/integration/test_segmenting_sql.py` | pipeline tách câu trong `app/application/pipeline/` (tầng application 98 %) |
| Strategy (#10) | `tests/scoring/` | 4 file strategy + `registry.py` **100 %** |
| Facade (#11), Builder (#12) | `tests/practice/`, `tests/stats/test_stats_filter_builder.py` | `feedback_report_builder.py` 100 %, `stats_filter_builder.py` 82 % |
| Observer (#13) | `JobProgressSubject.test.ts`, `JobTransports.test.ts`, `useJobProgress.test.tsx` | `patterns/observer` 88,6 % |
| State – Player (#14) | `PlayerStateMachine.test.ts`, `usePlayerStateMachine.test.tsx` | `patterns/state` 89,1 % |
| Proxy (#15) | `ApiClientProxy.test.ts`, `RealHttpClient.test.ts` | `patterns/proxy` 93,2 % |

Cả 15 vị trí pattern đều đã có code và test (bản đo 2026-12-04 còn thiếu
Chain of Responsibility; PR #52 đã bổ sung).

### Test kiến trúc và hợp đồng (không đo coverage nhưng quan trọng khi bảo vệ)

| Test | Bảo đảm điều gì |
|---|---|
| `test_architecture.py` | `domain/` không import `sqlalchemy`, `fastapi`, `pydantic`, `redis` — mục tiêu Decoupling |
| `test_ports.py` | mọi port (`ABC`) khai báo `async def`, nên adapter không thể là đồng bộ |
| `test_repository_contract.py` | bản in-memory và bản SQLAlchemy tuân cùng một hợp đồng |
| `test_error_status_coverage.py` | mọi `DomainError` đều có HTTP status trong `STATUS_BY_ERROR` |
| `test_openapi_contract.py` | OpenAPI sinh ra khớp `docs/openapi.json` đã chốt tuần 1 |
| `test_migration_chain.py` | 8 migration alembic nối liền một chuỗi (head `0008_audit_logs`), không nhánh mồ côi |
| `test_ci_services.py` | cấu hình service của CI khớp những gì test cần |

---

## 4. Những file coverage thấp và lý do

| File | Coverage | Lý do |
|---|---|---|
| `sqlalchemy_job_repository.py` | 24 % | Chỉ chạy trong test tích hợp (`tests/integration/test_sqlalchemy_job_repository.py`) — bị skip khi không có DB |
| `sqlalchemy_lesson_repository.py` | 33 % | như trên |
| `sqlalchemy_practice_session_repository.py` | 34 % | như trên |
| `sqlalchemy_user_repository.py` | 41 % | như trên |
| `sqlalchemy_user_settings_repository.py` | 50 % | như trên |
| `sqlalchemy_attempt_repository.py` | 52 % | như trên |
| `sqlalchemy_sentence_reader.py` | 52 % | như trên |
| `sqlalchemy_audit_log.py` | 55 % | như trên (mới có từ PR #63) |
| `sqlalchemy_stats_repository.py` | 68 % | như trên |
| `database/job_transactions.py` | 72 % | Cần session DB thật (`tests/integration/test_worker_end_to_end.py`) |
| `adapters/_ytdlp_runner.py` | 78 % | Bọc tiến trình yt-dlp; nhánh gọi mạng thật không chạy trên máy local |
| `adapters/ssrf_guard.py` | 84 % | Nhánh lỗi mạng/transient chỉ chạy với kết nối thật |
| `pages/CreateLessonPage.tsx` | 67 % | Nhánh upload và lỗi của form chưa có test (UI chưa gọi upload API) |
| `pages/AdminPage.tsx` | 70 % | Nhánh lỗi và phân trang của các tab (gồm tab Audit Log mới ở PR #70) chưa phủ hết |

**Kết luận.** Mọi chỗ coverage thấp ở backend đều thuộc một trong hai loại:
(a) adapter chỉ kiểm được bằng hạ tầng thật (DB hoặc mạng), (b) code khởi động
tiến trình. Không có logic nghiệp vụ nào bị bỏ trống. Ở frontend,
`CreateLessonPage` và `AdminPage` vẫn là hai chỗ còn thiếu test thật sự, như
bản đo trước.

---

## 5. Kiểm thử theo mục 7.4 của PLAN

| Loại | Phạm vi | Trạng thái |
|---|---|---|
| Unit test | scoring strategies, segmentation, state transitions, factory | **đủ** — 2565 test backend pass, domain 98 % |
| Integration test | API + DB, pipeline với adapter giả | **có 20 file**, và **đã chạy trong CI**: job backend của `.github/workflows/ci.yml` dựng service PostgreSQL 17 + Redis 7 và đặt `TEST_DATABASE_URL` / `TEST_REDIS_URL` trước khi chạy `pytest` |
| Test decoupling | chạy core với `FakeTranscriber`, không cần Whisper | **đủ** — `test_cached_transcriber.py`, `test_transcription_wiring.py`, `test_architecture.py` |
| E2E (nhẹ) | luồng chính trên UI bằng Playwright/Cypress | **chưa có** |

`test_api_worker_practice_stats_flow.py` (đã merge ở PR #70, chạy trong CI) có
hai kiểm tra live-service: đăng ký → tạo bài → worker → practice → stats và
12 lần nộp job đồng thời (2,6 giây trên máy đo trước). Chúng dùng
PostgreSQL/Redis thật nhưng media và transcriber giả, nên không thay thế
browser E2E. Phần Whisper thật đã được kiểm tay một lần ở PR #76 (FFmpeg +
Whisper `tiny` local: upload mp3 → DONE); chưa có test tự động cho đường này
ngoài marker `whisper`.

---

## 6. Việc còn lại để báo cáo kiểm thử đạt đủ mục 8.6

1. **Đo coverage ngay trong CI.** CI đã chạy cả test tích hợp nhưng gọi `pytest`
   không kèm `--cov`, nên con số 91,8 % ở đây (đo local, không có DB) **thấp hơn**
   những gì CI thật sự chạy qua. Thêm `--cov=app --cov-report=term` vào bước
   test của `ci.yml` sẽ cho con số đúng của `app/infrastructure` mà không cần
   viết thêm test nào.
2. Bộ test frontend vẫn chậm vì dựng jsdom cho từng file; tách các test trang
   dài thành test nhỏ hơn mới là cách giảm thời gian chạy.
3. Thêm E2E nhẹ cho luồng "upload → xử lý → luyện tập → xem điểm".
4. Bổ sung test cho `CreateLessonPage` và `AdminPage` (mục 4).
5. Nâng coverage branch frontend (hiện 78,9 %), tập trung vào `pages/` (70,5 %)
   và `patterns/state` (73,3 %).

---

## 7. Phụ lục — môi trường và phụ thuộc test

| Gói | Vai trò |
|---|---|
| `pytest`, `pytest-asyncio` | chạy test đồng bộ và async (`asyncio_mode = "auto"`) |
| `pytest-cov` | đo coverage backend (thêm vào `backend/requirements-dev.txt` cho báo cáo này) |
| `httpx` | `TestClient` của FastAPI |
| `ruff` | lint, chạy trong CI |
| `vitest`, `@testing-library/react` | test frontend |
| `@vitest/coverage-v8` | đo coverage frontend (thêm vào `frontend/package.json`) |

Cấu hình pytest ở `backend/pyproject.toml`
(`testpaths = ["tests"]`, `asyncio_mode = "auto"`, marker `integration` và
`whisper`). Cấu hình vitest ở `frontend/vite.config.ts` và
`frontend/src/test/setup.ts`.
