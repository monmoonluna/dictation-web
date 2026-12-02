# Báo cáo kiểm thử và coverage

Deliverable **tuần 10** ("Báo cáo coverage") và mục 8.6 của
`PLAN_Dictation_App.md`. Mọi số liệu dưới đây là kết quả chạy thật trên nhánh
`develop`, không phải mục tiêu.

| | |
|---|---|
| **Ngày đo** | 2026-12-02 |
| **Nhánh** | `develop` (commit gần nhất: merge PR #38) |
| **Backend** | Python 3.13, pytest 8.x + pytest-asyncio + pytest-cov, Windows |
| **Frontend** | vitest 5 + @vitest/coverage-v8 (provider v8) |
| **Hạ tầng khi đo** | **không** có PostgreSQL/Redis cho test → test tích hợp tự bỏ qua |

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
| Backend (`backend/app`) | 74 | **1142** | 1056 | 86 | **0** | **91 %** (3645/4020 dòng lệnh) |
| Frontend (`frontend/src`) | 20 | **237** | 237 | 0 | **0** | **88,28 %** (3390/3840) |
| **Tổng** | 94 | **1379** | 1293 | 86 | **0** | — |

Chi tiết frontend: branches 77,48 % (2299/2967) · functions 89,96 % (735/817) ·
lines 88,22 % (3274/3711). Thời gian chạy: backend 42 s, frontend 25 s.

**86 test bị skip là test tích hợp**, không phải test lỗi: chúng có marker
`integration` và tự bỏ qua khi thiếu `TEST_DATABASE_URL` / `TEST_REDIS_URL`
(xem `backend/tests/conftest.py`). Đây là lý do duy nhất của những con số thấp ở
bảng mục 4.

---

## 3. Coverage backend theo tầng kiến trúc

| Tầng | Dòng lệnh | Coverage | Nhận xét |
|---|---|---|---|
| `app/domain` | 1153/1175 | **98 %** | Toàn bộ logic nghiệp vụ: entity, value object, scoring, state của Job |
| `app/api` | 695/708 | **98 %** | Endpoint, schema, middleware, dependency |
| `app/application` | 721/740 | **97 %** | Use case, facade, command, handler, decorator |
| `app/container.py` | 17/17 | 100 % | Composition root |
| `app/main.py` | 19/19 | 100 % | |
| `app/worker` | 110/138 | **80 %** | Phần thiếu là `__main__.py` (vòng khởi động tiến trình) |
| `app/infrastructure` | 930/1223 | **76 %** | Phần thiếu **chỉ là** 6 repository SQLAlchemy + sentence reader |
| **Tổng** | **3645/4020** | **91 %** | |

Hình dạng này đúng như Hexagonal Architecture mong đợi: **phần giá trị nhất
(domain, application) gần 100 % và test được không cần hạ tầng**, phần phụ thuộc
công nghệ mới cần container để kiểm.

### Các pattern đã có test riêng

| Pattern | Test | Coverage file liên quan |
|---|---|---|
| Repository (#1) | `test_repository_contract.py`, `test_ports.py` | port 100 %; adapter in-memory 85–95 % |
| Singleton (#2) | `test_singleton.py` | `config/settings.py` 100 %, `queue_client.py` 67 % |
| Decorator (#3) | `test_cached_transcriber.py`, `test_transcription_options.py`, `test_timed_use_case.py`, `test_prune_transcript_cache.py` | `cached_transcriber.py` **100 %**, `decorators/timed.py` 100 % |
| Factory (#4) | `tests/unit/ingestion/test_factory.py` | `application/factory.py` 100 % |
| Adapter (#5) | `test_local_file_source.py`, `test_validation.py`, `test_media_hash.py` | `local_file_source.py` **98 %** |
| Command (#7) | `test_process_media_command.py`, `test_process_media_handler.py`, `test_command_queue.py` | `commands/process_media.py` 100 %, `redis_command_queue.py` 100 % |
| State – Job (#8) | `test_job_state.py` (ma trận trạng thái × hành động), `test_job_invariants.py`, `test_job_error_status.py` | `job.py`, `job_states.py` 100 % |
| Strategy (#10) | `tests/scoring/` | 4 file strategy + `registry.py` **100 %** |
| Facade (#11), Builder (#12) | `tests/practice/` | `feedback_report_builder.py` 100 % |
| Observer (#13) | `JobProgressSubject.test.ts`, `JobTransports.test.ts`, `useJobProgress.test.tsx` | `patterns/observer` 88,4 % |
| State – Player (#14) | `PlayerStateMachine.test.ts`, `usePlayerStateMachine.test.tsx` | `patterns/state` 89,1 % |
| Proxy (#15) | `ApiClientProxy.test.ts`, `RealHttpClient.test.ts` | `patterns/proxy` 88,7 % |

Template Method (#6) và Chain of Responsibility (#9) **chưa có code nên chưa có
test** — xem `PART_B_DESIGN.md` mục 3 và `PART_C_DESIGN.md`.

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
| `sqlalchemy_job_repository.py` | 31 % | Chỉ chạy trong test tích hợp (`tests/integration/test_sqlalchemy_job_repository.py`) — bị skip khi không có DB |
| `sqlalchemy_lesson_repository.py` | 33 % | như trên |
| `sqlalchemy_practice_session_repository.py` | 34 % | như trên |
| `sqlalchemy_user_repository.py` | 42 % | như trên |
| `sqlalchemy_user_settings_repository.py` | 50 % | như trên |
| `sqlalchemy_attempt_repository.py` | 52 % | như trên |
| `sqlalchemy_sentence_reader.py` | 52 % | như trên |
| `worker/session_per_command.py` | 56 % | Cần session DB thật (`tests/integration/test_worker_end_to_end.py`) |
| `worker/__main__.py` | 57 % | Vòng khởi động tiến trình: đọc env, bắt SIGTERM, chạy mãi |
| `database/unit_of_work.py`, `messaging/queue_client.py` | 67 % | Lớp mỏng quanh SQLAlchemy/Redis |
| `pages/AdminPage.tsx`, `pages/DashboardPage.tsx` | 0 % | Còn là khung trống, chờ admin API (A) và `feature/stats-api` (D) |
| `features/library/LibraryFilterSidebar.tsx` | 67 % | Nhánh lọc nâng cao chưa có test |

**Kết luận.** Mọi chỗ coverage thấp đều thuộc một trong ba loại: (a) adapter chỉ
kiểm được bằng hạ tầng thật, (b) code khởi động tiến trình, (c) UI chưa có nội
dung. Không có logic nghiệp vụ nào bị bỏ trống.

---

## 5. Kiểm thử theo mục 7.4 của PLAN

| Loại | Phạm vi | Trạng thái |
|---|---|---|
| Unit test | scoring strategies, segmentation, state transitions, factory | **đủ** — 1056 test backend pass, domain 98 % |
| Integration test | API + DB, pipeline với adapter giả | **có 10 file**, chạy được nhưng **chưa có trong CI** (cần thêm service PostgreSQL/Redis vào `ci.yml` — việc còn mở, đã nêu trong `PART_C_DESIGN.md`) |
| Test decoupling | chạy core với `FakeTranscriber`, không cần Whisper | **đủ** — `test_cached_transcriber.py`, `test_transcription_wiring.py`, `test_architecture.py` |
| E2E (nhẹ) | luồng chính trên UI bằng Playwright/Cypress | **chưa có** |

---

## 6. Việc còn lại để báo cáo kiểm thử đạt đủ mục 8.6

1. **Thêm PostgreSQL và Redis vào `.github/workflows/ci.yml`** để 86 test tích
   hợp chạy trong CI. Đây là việc có ảnh hưởng lớn nhất: nó kéo
   `app/infrastructure` từ 76 % lên khoảng 95 % mà **không cần viết thêm test
   nào**.
2. Thêm E2E nhẹ cho luồng "upload → xử lý → luyện tập → xem điểm".
3. Viết test cho `DashboardPage` và `AdminPage` khi hai trang có nội dung.
4. Nâng coverage branch frontend (hiện 77,5 %), tập trung vào
   `ApiClientProxy.ts` và `features/practice/audioEngine.ts`.
5. Khi B và C làm xong Template Method và Chain of Responsibility, bổ sung test
   cho hai pattern đó rồi cập nhật lại bảng mục 3.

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
(`testpaths = ["tests"]`, `asyncio_mode = "auto"`, marker `integration`).
Cấu hình vitest ở `frontend/vite.config.ts` và `frontend/src/test/setup.ts`.
