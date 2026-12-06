# Báo cáo kiểm thử và coverage

Deliverable **tuần 10** ("Báo cáo coverage") và mục 8.6 của
`PLAN_Dictation_App.md`. Mọi số liệu dưới đây là kết quả chạy thật trên nhánh
`develop`, không phải mục tiêu.

| | |
|---|---|
| **Ngày đo** | 2026-12-04 |
| **Nhánh** | `develop` tại `cfad445` (merge PR #43) |
| **Backend** | Python 3.13, pytest 9 + pytest-asyncio + pytest-cov, Windows |
| **Frontend** | vitest 5 + @vitest/coverage-v8 (provider v8), Node 24, Windows |
| **Hạ tầng khi đo** | **không** có PostgreSQL/Redis cho test → test tích hợp tự bỏ qua. CI thì có (xem mục 5) |

Bản đo trước (2026-12-02, tại merge PR #38) có 1142 test backend và 237 test
frontend; phần chênh là code vào `develop` sau đó (FFmpeg adapter, Template
Method, Whisper, stats API, trang Dashboard/Admin/Library).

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
| Backend (`backend/app`) | 90 | **1565** | 1448 | 117 | **0** | **91 %** (4821/5278 dòng lệnh) |
| Frontend (`frontend/src`) | 25 | **307** | 307 | 0 | **0** | **89,1 %** (4537/5092) |
| **Tổng** | 115 | **1872** | 1755 | 117 | **0** | — |

Chi tiết frontend: branches 78,83 % (3147/3992) · functions 91,58 % (980/1070) ·
lines 89,12 % (4385/4920). Thời gian chạy frontend: khoảng 130 giây.

**117 test backend bị skip không phải test lỗi**: đó là test tích hợp (marker
`integration`, tự bỏ qua khi thiếu `TEST_DATABASE_URL` / `TEST_REDIS_URL`) và
test chạy model Whisper thật (marker `whisper`, cần `RUN_WHISPER_TESTS=1`). Đây
là lý do của những con số thấp ở bảng mục 4.

**Ghi chú về thời gian chờ của test frontend.** Trước lần đo này, bộ test
frontend không xanh trên máy đo: bốn lần chạy liên tiếp fail từ 1 đến 4 test,
**mỗi lần một tập khác nhau**, đều là test trang dài (`AppRouter`,
`PracticePage`, `LessonLibraryActions`) hết thời gian chờ chứ không sai logic;
vitest báo ~70 % thời gian là dựng môi trường jsdom. Cùng bộ test đó vẫn xanh
trên CI. Đã nới bốn ngưỡng chờ: `testTimeout` 15 s → 30 s
(`vite.config.ts`), `asyncUtilTimeout` của Testing Library 1 s → 5 s
(`src/test/setup.ts`), ngưỡng riêng của test vòng đời trong
`PracticePage.test.tsx` 15 s → 30 s, và các `waitFor` 1,5 s → 5 s trong
`LessonLibraryActions.test.tsx`. Sau đó hai lần `npm run test:coverage` liên
tiếp đều 307/307; số liệu ở trên là của lần thứ hai.

---

## 3. Coverage backend theo tầng kiến trúc

| Tầng | Dòng lệnh | Coverage | Nhận xét |
|---|---|---|---|
| `app/domain` | 1394/1426 | **98 %** | Toàn bộ logic nghiệp vụ: entity, value object, scoring, state của Job, khung ingest |
| `app/api` | 793/807 | **98 %** | Endpoint, schema, middleware, dependency |
| `app/application` | 934/956 | **98 %** | Use case, facade, command, handler, decorator |
| `app/container.py` | 28/28 | 100 % | Composition root |
| `app/main.py` | 19/19 | 100 % | |
| `app/worker` | 122/141 | **87 %** | Phần thiếu là `__main__.py` (vòng khởi động tiến trình) |
| `app/infrastructure` | 1531/1901 | **81 %** | Phần thiếu chủ yếu là 7 repository SQLAlchemy + sentence reader |
| **Tổng** | **4821/5278** | **91 %** | |

Hình dạng này đúng như Hexagonal Architecture mong đợi: **phần giá trị nhất
(domain, application) gần 100 % và test được không cần hạ tầng**, phần phụ thuộc
công nghệ mới cần container để kiểm.

### Các pattern đã có test riêng

| Pattern | Test | Coverage file liên quan |
|---|---|---|
| Repository (#1) | `test_repository_contract.py`, `test_ports.py` | port 100 %; adapter in-memory 85–100 % |
| Singleton (#2) | `test_singleton.py` | `config/settings.py` 100 %, `queue_client.py` 67 % |
| Decorator (#3) | `test_cached_transcriber.py`, `test_transcription_options.py`, `test_timed_use_case.py`, `test_prune_transcript_cache.py` | `cached_transcriber.py` **100 %**, `decorators/timed.py` 100 % |
| Factory (#4) | `tests/unit/ingestion/test_factory.py` | `application/factory.py` 100 % |
| Adapter (#5) | `test_local_file_source.py`, `test_validation.py`, `test_media_hash.py`, `test_ffmpeg_adapter.py` | `local_file_source.py` **98 %**, `ffmpeg_adapter.py` 94 % |
| Template Method (#6) | `tests/unit/ingestion/test_template_method.py`, `test_ingestion_media_preparer.py` | `ingestion_template.py` **100 %**, `ingestion_media_preparer.py` 98 % |
| Command (#7) | `test_process_media_command.py`, `test_process_media_handler.py`, `test_command_queue.py` | `commands/process_media.py` 100 %, `process_media_handler.py` 97 %, `redis_command_queue.py` 100 % |
| State – Job (#8) | `test_job_state.py` (ma trận trạng thái × hành động), `test_job_invariants.py`, `test_job_error_status.py` | `job.py` 99 %, `job_states.py` 100 % |
| Strategy (#10) | `tests/scoring/` | 4 file strategy + `registry.py` **100 %** |
| Facade (#11), Builder (#12) | `tests/practice/`, `tests/stats/test_stats_filter_builder.py` | `feedback_report_builder.py` 100 %, `stats_filter_builder.py` 82 % |
| Observer (#13) | `JobProgressSubject.test.ts`, `JobTransports.test.ts`, `useJobProgress.test.tsx` | `patterns/observer` 88,4 % |
| State – Player (#14) | `PlayerStateMachine.test.ts`, `usePlayerStateMachine.test.tsx` | `patterns/state` 89,1 % |
| Proxy (#15) | `ApiClientProxy.test.ts`, `RealHttpClient.test.ts` | `patterns/proxy` 92,9 % |

Chain of Responsibility (#9) **chưa có code nên chưa có test** — xem
`PART_C_DESIGN.md`.

### Test kiến trúc và hợp đồng (không đo coverage nhưng quan trọng khi bảo vệ)

| Test | Bảo đảm điều gì |
|---|---|
| `test_architecture.py` | `domain/` không import `sqlalchemy`, `fastapi`, `pydantic`, `redis` — mục tiêu Decoupling |
| `test_ports.py` | mọi port (`ABC`) khai báo `async def`, nên adapter không thể là đồng bộ |
| `test_repository_contract.py` | bản in-memory và bản SQLAlchemy tuân cùng một hợp đồng |
| `test_error_status_coverage.py` | mọi `DomainError` đều có HTTP status trong `STATUS_BY_ERROR` |
| `test_openapi_contract.py` | OpenAPI sinh ra khớp `docs/openapi.json` đã chốt tuần 1 |
| `test_migration_chain.py` | 7 migration alembic nối liền một chuỗi, không nhánh mồ côi |
| `test_ci_services.py` | cấu hình service của CI khớp những gì test cần |

---

## 4. Những file coverage thấp và lý do

| File | Coverage | Lý do |
|---|---|---|
| `sqlalchemy_job_repository.py` | 28 % | Chỉ chạy trong test tích hợp (`tests/integration/test_sqlalchemy_job_repository.py`) — bị skip khi không có DB |
| `sqlalchemy_lesson_repository.py` | 33 % | như trên |
| `sqlalchemy_practice_session_repository.py` | 34 % | như trên |
| `sqlalchemy_user_repository.py` | 42 % | như trên |
| `sqlalchemy_user_settings_repository.py` | 50 % | như trên |
| `sqlalchemy_attempt_repository.py` | 52 % | như trên |
| `sqlalchemy_sentence_reader.py` | 52 % | như trên |
| `sqlalchemy_stats_repository.py` | 68 % | như trên |
| `database/job_transactions.py` | 72 % | Cần session DB thật (`tests/integration/test_worker_end_to_end.py`) |
| `worker/__main__.py` | 74 % | Vòng khởi động tiến trình: đọc env, bắt SIGTERM, chạy mãi |
| `database/unit_of_work.py`, `messaging/queue_client.py` | 67 % | Lớp mỏng quanh SQLAlchemy/Redis |
| `pages/CreateLessonPage.tsx` | 67 % | Nhánh upload và lỗi của form chưa có test |
| `pages/AdminPage.tsx` | 72 % | Mới có nội dung ở PR #43; nhánh lỗi và phân trang của ba tab chưa phủ hết |

**Kết luận.** Mọi chỗ coverage thấp ở backend đều thuộc một trong hai loại:
(a) adapter chỉ kiểm được bằng hạ tầng thật, (b) code khởi động tiến trình.
Không có logic nghiệp vụ nào bị bỏ trống. Ở frontend, hai trang trên là chỗ còn
thiếu test thật sự.

---

## 5. Kiểm thử theo mục 7.4 của PLAN

| Loại | Phạm vi | Trạng thái |
|---|---|---|
| Unit test | scoring strategies, segmentation, state transitions, factory | **đủ** — 1448 test backend pass, domain 98 % |
| Integration test | API + DB, pipeline với adapter giả | **có 20 file**, và **đã chạy trong CI**: job backend của `.github/workflows/ci.yml` dựng service PostgreSQL 17 + Redis 7 và đặt `TEST_DATABASE_URL` / `TEST_REDIS_URL` trước khi chạy `pytest` |
| Test decoupling | chạy core với `FakeTranscriber`, không cần Whisper | **đủ** — `test_cached_transcriber.py`, `test_transcription_wiring.py`, `test_architecture.py` |
| E2E (nhẹ) | luồng chính trên UI bằng Playwright/Cypress | **chưa có** |

Trên nhánh tích hợp admin, `test_api_worker_practice_stats_flow.py` bổ sung
hai kiểm tra live-service: đăng ký → tạo bài → worker → practice → stats và
12 lần nộp job đồng thời. Chúng dùng PostgreSQL/Redis thật nhưng media và
transcriber giả; cả hai đã pass cục bộ với PostgreSQL 17/Redis 7 dùng riêng.
Chúng không thay thế browser E2E hoặc kiểm thử Whisper thật.
`AdminPage` cũng có test quyền truy cập và audit log trong mock mode; kiểm tra
giao diện với API đang chạy vẫn là xác minh thủ công riêng.

---

## 6. Việc còn lại để báo cáo kiểm thử đạt đủ mục 8.6

1. **Đo coverage ngay trong CI.** CI đã chạy cả test tích hợp nhưng gọi `pytest`
   không kèm `--cov`, nên con số 91 % ở đây (đo local, không có DB) **thấp hơn**
   những gì CI thật sự chạy qua. Thêm `--cov=app --cov-report=term` vào bước
   test của `ci.yml` sẽ cho con số đúng của `app/infrastructure` mà không cần
   viết thêm test nào.
2. Bộ test frontend vẫn chậm vì dựng jsdom cho từng file (~70 % thời gian).
   Ngưỡng chờ đã nới nên không còn fail, nhưng tách các test trang dài thành
   test nhỏ hơn mới là cách giảm thời gian chạy.
3. Thêm E2E nhẹ cho luồng "upload → xử lý → luyện tập → xem điểm".
4. Bổ sung test cho `CreateLessonPage` và `AdminPage` (mục 4).
5. Nâng coverage branch frontend (hiện 78,8 %), tập trung vào `pages/` (71 %)
   và `patterns/state` (73 %).
6. Khi C làm xong Chain of Responsibility, bổ sung test rồi cập nhật lại bảng
   mục 3.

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
