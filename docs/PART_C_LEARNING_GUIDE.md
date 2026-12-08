# Hướng dẫn học và bảo vệ phần C — Processing Pipeline

Tài liệu này được cập nhật cùng với từng phần code C hoàn thành. Phân biệt rõ
**đã triển khai** và **dự kiến** để bạn không học nhầm một thiết kế chưa có trong repo.
Các mục theo đợt cũ giữ nguyên lời lúc viết: chỗ nào ghi "để đợt 5" thì xem mục 19 để biết hiện trạng.
Thiết kế tổng thể và các quyết định đã duyệt nằm ở [PART_C_DESIGN.md](PART_C_DESIGN.md).

## 1. Phạm vi và vị trí trong kiến trúc

Phần C phụ trách M3: tạo job, chạy xử lý media ở worker, phiên âm, tách câu,
đồng bộ timestamp, theo dõi tiến độ, retry và hủy job. Ba design pattern cần
trình bày là **Command**, **State (Job)** và **Chain of Responsibility/Pipeline**.

```mermaid
flowchart LR
    API[API: nhận yêu cầu] --> APP[Application: điều phối job]
    WORKER[Worker: nhận tác vụ nền] --> APP
    APP --> JOB[Domain: Job và luật trạng thái]
    APP --> PORT[Ports: giao diện cần dùng]
    PORT --> REDIS[Adapter: Redis queue]
    PORT --> DB[Adapter: lưu trữ]
    PORT --> STT[Adapter: Whisper hoặc FakeTranscriber]
```

`Job` là thực thể nghiệp vụ ở Domain. Queue vận chuyển yêu cầu; worker thực thi
yêu cầu. Domain không phụ thuộc trực tiếp vào Redis hoặc Whisper.

## 2. Hiện trạng

| Thành phần | Trạng thái | Vị trí |
|---|---|---|
| `Job` + State pattern (đợt 1) | **Đã triển khai, có test** | [job.py](../backend/app/domain/entities/job.py), [job_states.py](../backend/app/domain/entities/job_states.py) |
| `JobStatus`, `JobErrorKind` | **Đã triển khai** | [job_status.py](../backend/app/domain/value_objects/job_status.py), [job_error_kind.py](../backend/app/domain/value_objects/job_error_kind.py) |
| `InvalidJobTransitionError`, `InvalidJobError` | **Đã triển khai** | [errors.py](../backend/app/domain/exceptions/errors.py) |
| `TranscriberPort` | Đã có interface (từ trước) | `backend/app/domain/ports/transcriber.py` |
| Redis client | Đã có kết nối và hàm kiểm tra | `backend/app/infrastructure/messaging/queue_client.py` |
| `ProcessMediaCommand` (đợt 2, bước 2a) | **Đã triển khai, có test** | [process_media.py](../backend/app/application/commands/process_media.py) |
| `JobRepository` + `InMemoryJobRepository` (bước 2a) | **Đã triển khai, có test** | [job_repository.py](../backend/app/domain/repositories/job_repository.py), [in_memory_job_repository.py](../backend/app/infrastructure/memory/in_memory_job_repository.py) |
| `CommandQueue` (cổng) + `FakeCommandQueue` + `SubmitMediaJob` (bước 2b) | **Đã triển khai, có test** | [command_queue.py](../backend/app/application/ports/command_queue.py), [fake_command_queue.py](../backend/app/infrastructure/messaging/fake_command_queue.py), [submit_media_job.py](../backend/app/application/use_cases/submit_media_job.py) |
| `JobRepository.claim` + `ProcessMediaHandler` (bước 2c) | **Đã triển khai, có test** | [job_repository.py](../backend/app/domain/repositories/job_repository.py), [in_memory_job_repository.py](../backend/app/infrastructure/memory/in_memory_job_repository.py), [process_media_handler.py](../backend/app/application/handlers/process_media_handler.py) |
| `CommandQueue.receive`, `RedisCommandQueue`, `WorkerLoop` (bước 2d) | **Đã triển khai, có test** (Redis thật qua `TEST_REDIS_URL`) | [command_queue.py](../backend/app/application/ports/command_queue.py), [redis_command_queue.py](../backend/app/infrastructure/messaging/redis_command_queue.py), [loop.py](../backend/app/worker/loop.py) |
| Bảng `jobs`: `JobModel` + migration `0004` (bước 2e-1) | **Đã triển khai, có test** (migration thật trên PostgreSQL) | [job_model.py](../backend/app/infrastructure/database/models/job_model.py), [0004](../backend/alembic/versions/20261201_0004_create_jobs.py) |
| `SqlAlchemyJobRepository` (bước 2e-2) | **Đã triển khai, có test** (PostgreSQL thật) | [sqlalchemy_job_repository.py](../backend/app/infrastructure/database/repositories/sqlalchemy_job_repository.py) |
| `UnitOfWork` + commit trước khi gửi command (bước 2e-3) | **Đã triển khai, có test** (PostgreSQL thật) | [unit_of_work.py](../backend/app/application/ports/unit_of_work.py) |
| Worker thật: `build_worker`, `main()` (bước 2e-4) | **Đã triển khai, có test** (đầu-cuối PostgreSQL + Redis, chạy tiến trình thật). `SessionPerCommandHandler` của 2e-4 **đã được thay** bằng `JobTransactions` ở bước 3c (mục 14) | [__main__.py](../backend/app/worker/__main__.py) |
| `LessonRepository.lock()` — thêm vào code của A (bước 2e-3, cần A review) | **Đã triển khai, có test** (PostgreSQL thật) | [lesson_repository.py](../backend/app/domain/repositories/lesson_repository.py), mục 10.3b, 10.3c |
| Worker cũ chỉ chạy chờ | *Đã thay* bằng worker thật ở bước 2e-4 | — |
| Cổng `MediaPreparer` + `PreparedMedia` + `FakeMediaPreparer`, lỗi `MediaPreparationError` (đợt 3, bước 3a) | **Đã triển khai, có test** (fake cho test; code thật của B nối qua `IngestionMediaPreparer`, bước 3f / mục 16) | [media_preparer.py](../backend/app/application/ports/media_preparer.py), [fake_media_preparer.py](../backend/app/infrastructure/media/fake_media_preparer.py), mục 12 |
| `JobRepository.advance` + `fail_running` (đợt 3, bước 3b) | **Đã triển khai, có test** (in-memory + PostgreSQL thật) | [job_repository.py](../backend/app/domain/repositories/job_repository.py), [sqlalchemy_job_repository.py](../backend/app/infrastructure/database/repositories/sqlalchemy_job_repository.py), mục 13 |
| `ProcessMediaHandler` (claim → prepare → phiên âm → `SEGMENTING`; từ đợt 4 chạy tiếp tới `DONE`, mục 18), cổng `JobTransactions` (bước 3c) | **Đã triển khai, có test** (fake + đầu-cuối PostgreSQL/Redis) | [process_media_handler.py](../backend/app/application/handlers/process_media_handler.py), [job_transactions.py](../backend/app/application/ports/job_transactions.py), mục 14 |
| `WhisperTranscriber` (faster-whisper) + `build_base_transcriber` (bước 3d) | **Đã triển khai, có test** (model giả; Whisper thật chạy được khi bật `RUN_WHISPER_TESTS=1`) | [whisper_transcriber.py](../backend/app/infrastructure/ai/whisper_transcriber.py), [transcriber_factory.py](../backend/app/infrastructure/ai/transcriber_factory.py), mục 15 |
| `IngestionMediaPreparer`: adapter nối ingestion của B (bước 3f) | **Đã triển khai, có test** (fake mang hình dạng của B; đã chạy thử với code thật của B). **Đã nối vào `main()` của worker** (PR #76, mục 21); chế độ demo bật bằng `WORKER_DEMO_MODE` | [ingestion_media_preparer.py](../backend/app/infrastructure/media/ingestion_media_preparer.py), mục 16 |
| Pipeline tách câu (Chain of Responsibility), `JobRepository.complete`, lưu câu và đưa job tới `DONE` (đợt 4, bước 4a–4g) | **Đã triển khai, có test** (fake + PostgreSQL/Redis thật + một lần chạy Whisper thật) | [pipeline/](../backend/app/application/pipeline/__init__.py), mục 18 |
| Mốc từng từ (`words`), bước 4h | **Đã triển khai, có test** (PR #52, đã merge). Dùng port và cache từ PR #45 của A (đã merge vào `develop`) | mục 18.10, 18.11 |
| Retry, hủy, bộ quét, tiến độ, SSE (đợt 5) | **Đã triển khai, có test** (fake + PostgreSQL/Redis thật), đã merge (PR #67) | mục 19 |

---

## 3. Đợt 1 — `Job` và State pattern (ĐÃ TRIỂN KHAI)

### 3.1 Mục đích

`Job` là "phiếu theo dõi" một lần xử lý media. Nó trả lời: *job đang ở bước nào, được
phép làm gì tiếp, đã lỗi chưa, có retry được không, có bị yêu cầu hủy không*.
Toàn bộ luật này nằm ở **Domain**, nên không cần Redis, Whisper hay DB để test.

### 3.2 Vị trí trong Hexagonal Architecture

- Nằm hoàn toàn trong **Domain** (`app/domain/...`), không import SQLAlchemy, Celery, Redis.
- Giống `Lesson`: dataclass thuần Python, id do domain sinh (`uuid4`).
- Sau này repository (adapter đầu ra) sẽ chuyển `Job` ↔ bảng DB; worker (adapter đầu vào)
  chỉ gọi `job.start()`, `job.advance(...)`… mà không biết luật bên trong.

### 3.3 Đầu vào / đầu ra

| Hành động | Đầu vào | Kết quả |
|---|---|---|
| `Job.create(lesson_id, owner_id, max_attempts=3)` | id bài học, id chủ sở hữu | Job `PENDING`, `attempt = 1` |
| `start()` | — | `PENDING → DOWNLOADING` |
| `advance(target)` | `TRANSCRIBING` hoặc `SEGMENTING` (nhận cả dạng chuỗi) | sang bước đó nếu hợp lệ; giá trị lạ (`"NOPE"`, `None`, `7`) → `InvalidJobError`, job giữ nguyên |
| `complete()` | — | `SEGMENTING → DONE` (bị từ chối nếu đã có yêu cầu hủy) |
| `fail(reason, kind)` | lý do (chuỗi), `TRANSIENT` hoặc `PERMANENT` (nhận cả dạng chuỗi) | sang `FAILED`, lưu lỗi; nếu đã có cờ hủy thì sang `CANCELLED` (vẫn lưu lỗi). Lý do không phải chuỗi, rỗng hoặc chỉ có khoảng trắng, hoặc `kind` lạ → `InvalidJobError`, job giữ nguyên |
| `retry()` | — | `FAILED → PENDING`, `attempt + 1`, xóa lỗi. Không có nhánh hủy: `FAILED` không bao giờ còn cờ hủy (luật nằm ở `fail()`) |
| `cancel()` | — | `PENDING → CANCELLED` ngay; job đang chạy thì **chỉ bật cờ** `cancel_requested` (tăng `version`, làm mới `updated_at`); job `FAILED` còn retry được thì `→ CANCELLED`; nếu đã có cờ hủy mà job lỗi thì `fail()` chốt luôn `CANCELLED`; job đã `CANCELLED` thì `cancel()` lần nữa được chấp nhận và không đổi gì (idempotent); job `DONE` thì vẫn từ chối |
| `confirm_cancel()` | — | job đang chạy + có cờ → `CANCELLED`; job đã `CANCELLED` (ví dụ `fail()` đã chốt trước) thì chấp nhận, không đổi gì, để thông điệp giao lại không gây lỗi |

Hành động sai luật chuyển trạng thái ném `InvalidJobTransitionError`; đầu vào sai (target hoặc lý do lỗi không hợp lệ) ném `InvalidJobError`. Cả hai đều **không đổi** trạng thái, lượt, lỗi, cờ hủy hay `version`.

Mỗi thay đổi quan sát được (trạng thái, cờ hủy, lượt, lỗi) tăng `version` đúng 1; hành động lặp lại hoặc bị từ chối thì không.

**Kiểm tra dữ liệu khi tạo hoặc dựng lại từ DB:** giống `Lesson`, `Job.__post_init__` ném `InvalidJobError` cho mọi dữ liệu
vô lý: giới hạn `attempt`/`max_attempts`/`version`, kiểu sai, và tổ hợp mà các hàm chuyển tiếp không bao giờ tạo ra. Bảng
đầy đủ ở mục 3.15.

### 3.4 Sơ đồ trạng thái (khớp code đã triển khai)

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> DOWNLOADING : start
    PENDING --> CANCELLED : cancel
    PENDING --> FAILED : fail
    DOWNLOADING --> TRANSCRIBING : advance
    DOWNLOADING --> SEGMENTING : advance (đã có caption có thời gian)
    TRANSCRIBING --> SEGMENTING : advance
    SEGMENTING --> DONE : complete (không có cờ hủy)
    DOWNLOADING --> FAILED : fail
    TRANSCRIBING --> FAILED : fail
    SEGMENTING --> FAILED : fail
    DOWNLOADING --> CANCELLED : confirm_cancel (sau cancel)
    TRANSCRIBING --> CANCELLED : confirm_cancel (sau cancel)
    SEGMENTING --> CANCELLED : confirm_cancel (sau cancel)
    DOWNLOADING --> CANCELLED : fail (đã có cờ hủy: hủy thắng lỗi)
    TRANSCRIBING --> CANCELLED : fail (đã có cờ hủy)
    SEGMENTING --> CANCELLED : fail (đã có cờ hủy)
    FAILED --> PENDING : retry (TRANSIENT, attempt < max_attempts)
    FAILED --> CANCELLED : cancel (TRANSIENT và attempt < max_attempts)
    DONE --> [*]
    CANCELLED --> CANCELLED : cancel / confirm_cancel (idempotent, không đổi gì)
    CANCELLED --> [*]
```

### 3.5 Sơ đồ lớp — nơi State pattern hiện ra

```mermaid
classDiagram
    class Job {
        +id, lesson_id, owner_id
        +status: JobStatus
        +attempt, max_attempts
        +error, error_kind
        +cancel_requested
        +version
        +start() advance() complete()
        +fail() retry() cancel() confirm_cancel()
        -_touch() _set_status() _request_cancel() _record_failure() _begin_next_attempt()
    }
    class JobState {
        <<abstract>>
        +status
        +start() advance() complete()
        +fail() retry() cancel() confirm_cancel()
    }
    class _ActiveState { +fail() }
    class PendingState { +start() +cancel() }
    class _RunningState { +advance() +cancel() +confirm_cancel() }
    class DownloadingState
    class TranscribingState
    class SegmentingState { +complete() }
    class FailedState { +retry() +cancel() }
    class DoneState
    class CancelledState
    Job --> JobState : state (tra bằng STATE_FOR_STATUS)
    JobState <|-- _ActiveState
    _ActiveState <|-- PendingState
    _ActiveState <|-- _RunningState
    _RunningState <|-- DownloadingState
    _RunningState <|-- TranscribingState
    _RunningState <|-- SegmentingState
    JobState <|-- FailedState
    JobState <|-- DoneState
    JobState <|-- CancelledState
```

Vai trò theo thuật ngữ State pattern:

| Vai trò | Class | Việc của nó |
|---|---|---|
| **Context** | `Job` | giữ dữ liệu, chuyển mọi hành động cho state hiện tại; **các hành động không rẽ nhánh theo `status`** (chỉ `__post_init__` xem `status` để validate dữ liệu) |
| **State (trừu tượng)** | `JobState` | mọi hành động mặc định bị từ chối |
| **ConcreteState** | `PendingState`, `DownloadingState`, … | chỉ ghi đè hành động mà trạng thái đó cho phép |

### 3.6 Luồng chạy từng bước (ví dụ `job.advance(TRANSCRIBING)`)

1. `Job.advance(target)` ép `target` thành `JobStatus` (giá trị lạ → `InvalidJobError`), rồi gọi `self.state.advance(self, target)`.
2. `state` là property: tra `STATE_FOR_STATUS[self.status]` ra đối tượng state hiện tại
   (ở đây là `DownloadingState`).
3. `_RunningState.advance` kiểm tra `target in self.allowed`. `DownloadingState.allowed`
   là `{TRANSCRIBING, SEGMENTING}`.
4. Hợp lệ → gọi `job._set_status(target)` (đổi `status`, rồi `_touch()` tăng `version` và làm mới `updated_at`).
   Không hợp lệ → ném `InvalidJobTransitionError`, **chưa sửa gì**.

### 3.7 Vì sao dùng State, và điểm nào của thiết kế đáng nói

- **Không dùng `if/elif` khổng lồ** trong `Job`: thêm trạng thái mới = thêm một class, không
  sửa các class cũ (Open/Closed).
- **Enum vs đối tượng state:** `JobStatus` (enum) để lưu DB và gửi frontend (khớp
  `JOB_STATUS` ở `frontend/src/types/job.types.ts`); đối tượng state giữ *luật*.
- **Hủy kiểu hợp tác:** worker đang chạy không thể bị "ngắt" an toàn, nên `cancel()` chỉ bật
  cờ; worker kiểm tra giữa các bước rồi gọi `confirm_cancel()`.
- **Hủy thắng kết quả:** `SegmentingState.complete()` từ chối nếu `cancel_requested`, để
  worker không ghi kết quả của job đã bị hủy.
- **Phân loại lỗi:** `TRANSIENT` (mạng, Redis) retry được; `PERMANENT` (file hỏng) thì không.
  `max_attempts` chặn retry vô hạn.
- **Yêu cầu hủy không được mất.** Nếu người dùng hủy khi job đang chạy rồi job lỗi trước khi worker kịp
  xác nhận, `fail()` **chốt luôn `CANCELLED`** (ý muốn hủy thắng lỗi), nên `FAILED` không bao giờ mang cờ hủy và `retry()` không
  cần xử lý cờ; nếu không, job đã bị hủy vẫn có thể chạy lại tới `DONE`.
- **`FAILED` còn retry được thì chưa phải trạng thái cuối** (nó còn quay về `PENDING`), nên người dùng
  phải hủy được; `FAILED` vĩnh viễn hoặc hết lượt thì đã kết thúc, không có gì để hủy.
- **Yêu cầu hủy phải để lại dấu vết:** `_request_cancel()` gọi `_touch()` (tăng `version` và làm mới `updated_at`), để bên
  đọc (SSE, so sánh phiên bản) thấy được thay đổi; hỏi hủy lần hai không đổi gì.

### 3.8 Cách viết lại từ đầu nếu bị xóa

1. Viết **test trước** (`tests/test_job_state.py`): tạo job → `PENDING`, `attempt == 1`.
2. Tạo `JobStatus` (7 giá trị chữ hoa) và `JobErrorKind` (2 giá trị).
3. Tạo `InvalidJobTransitionError(DomainError)` (sai luật chuyển trạng thái) và `InvalidJobError(DomainError)` (dữ liệu hoặc đầu vào sai).
4. Viết `JobState` với mọi hành động `raise self._illegal(...)`.
5. Viết từng state con, **mỗi lần một hành động** và test tương ứng:
   `PendingState.start` → `_RunningState.advance` + `allowed` → `SegmentingState.complete`
   → `fail` (qua `_ActiveState`) → `FailedState.retry` → `cancel/confirm_cancel`.
6. Viết `Job`: dataclass + `create` + `state` property + các hàm chuyển tiếp (`advance` ép `target`, `_record_failure` kiểm `reason` và ép `kind` trước khi đổi gì) + `__post_init__` (ép kiểu mọi field, kiểm giới hạn, từ chối tổ hợp bất khả thi — mục 3.15) và các hook
   `_touch`, `_set_status`, `_request_cancel`, `_record_failure`, `_begin_next_attempt`.
7. Viết **test ma trận** (bảng `LEGAL`): mọi cặp (trạng thái × hành động) không có
   trong bảng phải bị từ chối và không làm đổi job.
8. Cuối cùng viết **test chuỗi ngẫu nhiên** (`tests/test_job_invariants.py`): sinh nhiều chuỗi hành động bằng
   `random.Random(seed)` cố định, sau **mỗi** bước kiểm bất biến (cờ hủy thì không `DONE`, `FAILED` không mang cờ,
   `version` tăng đúng 1 khi có thay đổi) và dựng lại job từ dạng lưu trữ phải giống hệt. Ma trận chỉ thử một hành động
   từ trạng thái không có cờ hủy, nên lỗi do **thứ tự sự kiện** chỉ test này bắt được.

### 3.9 Kiểm chứng

```bash
cd backend
python -m pytest tests/test_job_state.py     # chỉ phần Job
python -m pytest                             # cả dự án
ruff check app tests && ruff format --check app tests
```

Kết quả quan sát được (cần Python 3.12 theo `pyproject.toml`; Python 3.9 mặc định của máy
không đủ nên đã dùng một venv 3.12 riêng):

- `tests/test_job_state.py`: **159 passed**; `tests/test_job_invariants.py`: 300 ca.
- Cả dự án, không có database (số liệu **hiện tại**, sau khi merge develop và thêm `test_job_invariants.py`):
  **621 passed, 25 skipped**. Lúc mới xong đợt 1 là 220 passed, 15 skipped;
  các test bỏ qua là test tích hợp cần PostgreSQL, không liên quan đến `Job`).
- Cả dự án, có PostgreSQL 16 local (`TEST_DATABASE_URL=postgresql+asyncpg://test:test@localhost:55432/test`):
  **235 passed, 0 skipped** khi đó (chưa chạy lại với PG sau lần merge develop cuối; CI sẽ chạy).
- `ruff check` và `ruff format --check`: sạch.
- **Đã thử phá luật** (cho `DoneState` nhận `start()`): ma trận báo 2 test đỏ, khôi phục thì xanh
  lại — chứng tỏ test thật sự bắt được lỗi, không phải test "luôn xanh". Sau khi sửa theo review (3.12)
  đã phá thêm 3 luật mới (cho hủy mọi job `FAILED`; làm mới `updated_at` mỗi lần hỏi hủy; `retry` bỏ qua cờ
  hủy), mỗi lần test đỏ đúng chỗ.

Test này kiểm: luật chuyển trạng thái đúng như bảng `LEGAL`, trạng thái cuối
(`DONE`, `CANCELLED`) không thoát ra được, và hành động sai không đổi trạng thái, lượt, lỗi hay cờ hủy.

### 3.10 Giới hạn (chưa kiểm chứng / chưa làm)

> Viết lúc đợt 1. Nay **đã làm**: bảng `jobs`, repository và `claim` (đợt 2, mục 8–9); `DONE` cùng lúc với Lesson `READY`
> (đợt 4, mục 18.4). `progress`/`message` và SSE: **đã làm ở đợt 5** (mục 19).

- `Job` mới tồn tại **trong bộ nhớ**; chưa có bảng DB, repository, migration (đợt 2, cần thống
  nhất với A).
- Chưa có **atomic claim** giữa hai worker (cập nhật có điều kiện trong DB) — đó là việc của
  tầng repository, không phải của entity thuần.
- Entity `Job` đã có `updated_at` và `version`; **chưa có** `progress`/`message` và việc phát sự kiện SSE theo hợp đồng
  (đợt 5 cùng E). Theo thỏa thuận với A, progress lưu ở Redis chứ không nằm trong bảng `jobs`.
- **`version` chỉ là bộ đếm trong bộ nhớ** của từng bản `Job`. Worker và API có thể mỗi bên giữ một bản và cùng tăng từ N lên
  N+1 cho hai thay đổi khác nhau. Chỉ khi repository lưu `version` và tuần tự hóa mọi lần ghi trạng thái
  thì nó mới là thứ tự thật; SSE phải đọc `version` từ DB, không từ bản trong bộ nhớ. **Đợt 2 đã làm:** `claim`/`fail_pending`
  khóa dòng (`SELECT … FOR UPDATE`) rồi mới tăng `version` (mục 9); viết lúc đợt 1 nên ở đây còn nhắc khóa lạc quan.
- Job `CANCELLED` do `fail()` chốt vẫn **giữ `error`/`error_kind`** của lần lỗi (để truy vết); chưa chốt với E
  việc API có gửi `error` khi `status = CANCELLED` hay không, nếu không thì UI sẽ không hiện dòng lỗi.
- Job `FAILED` vĩnh viễn hoặc hết lượt **không hủy được** (đã kết thúc); giao diện nên ẩn nút Hủy ở các job này.
- Ràng buộc "`DONE` chỉ khi `Lesson` đã `READY`" thuộc **Application** (đợt 2/4), vì cần cả hai
  aggregate trong một giao dịch. Đợt 1 mới bảo đảm `DONE` chỉ đến từ `complete()` ở `SEGMENTING`.

### 3.11 Câu hỏi vấn đáp có thể gặp

**Hỏi:** Người dùng hủy khi job đang chạy, nhưng job lỗi mạng trước khi worker xác nhận. Chuyện gì xảy ra?
**Đáp:** `fail()` thấy `cancel_requested` đang bật nên chốt luôn `CANCELLED` (vẫn lưu lý do lỗi). Ý muốn
dừng của người dùng thắng "lỗi", nên không có job `FAILED` mang cờ hủy treo và không thể retry nó. Trước
đây `retry()` mới xử lý việc này; review độc lập chỉ ra `retry()` không ném lỗi nhưng kết quả là `CANCELLED`
(dễ khiến caller đẩy job đã hủy vào queue), nên đã chuyển luật lên `fail()`.

**Hỏi:** State pattern ở đâu trong code của em?
**Đáp:** `Job.start()` chỉ gọi `self.state.start(self)`. Mỗi trạng thái là một class kế thừa
`JobState` và chỉ cho phép hành động hợp lệ của nó; hành động khác rơi về mặc định ném
`InvalidJobTransitionError`.

**Hỏi:** Sao không dùng enum cộng `if`?
**Đáp:** `if` sẽ dồn mọi luật vào một chỗ và phải sửa khi thêm trạng thái. Với State, thêm trạng
thái là thêm class; luật của từng trạng thái nằm riêng, dễ test từng cái.

**Hỏi:** Vậy enum `JobStatus` còn để làm gì?
**Đáp:** Để lưu DB và trả cho frontend. Đối tượng state giữ hành vi; enum chỉ là mã trạng thái.

**Hỏi:** Hủy job đang chạy thế nào?
**Đáp:** `cancel()` chỉ bật `cancel_requested`. Worker kiểm tra giữa các bước, thấy cờ thì gọi
`confirm_cancel()`. Nếu job tới bước hoàn tất mà cờ đã bật, `complete()` bị từ chối nên kết quả
bị bỏ — hủy thắng.

**Hỏi:** Khi nào được retry?
**Đáp:** Chỉ khi `FAILED`, lỗi là `TRANSIENT` và `attempt < max_attempts`. Lỗi `PERMANENT` thì
retry vô ích nên bị từ chối.

**Hỏi:** Làm sao chứng minh không có đường đi sai?
**Đáp:** Ba lớp test. (1) Ma trận duyệt mọi cặp 7 trạng thái × 8 hành động: cặp không nằm trong bảng `LEGAL`
phải ném lỗi và giữ nguyên job, trừ hai cặp idempotent có chủ đích (`cancel`/`confirm_cancel` trên job đã `CANCELLED`) và `confirm_cancel` ở ba trạng thái đang
chạy (chỉ hợp lệ sau `cancel()`, nên được kiểm ở test riêng).
(2) Ma trận chỉ dựng job **không** có cờ hủy, nên còn 300 chuỗi hành động ngẫu nhiên kiểm bất biến sau mỗi bước, đây là
chỗ bắt được lỗi về cờ hủy mà ma trận bỏ sót. (3) Sau mỗi bước, job được dựng lại như khi đọc từ DB và phải giống hệt.
Em không nói là "chứng minh tuyệt đối": test ngẫu nhiên chỉ thăm dò nhiều thứ tự, không thử hết.

**Hỏi:** Vì sao `Job` nằm ở Domain mà không biết Redis?
**Đáp:** Để đúng Hexagonal: Domain không import hạ tầng. Queue và worker là adapter gọi vào
`Job`; thay Redis bằng thứ khác không sửa `Job`.

### 3.12 Sửa theo review của A (PR #15)

| Góp ý | Cách sửa | Test |
|---|---|---|
| `retry()` xóa yêu cầu hủy đang treo, job đã hủy vẫn có thể chạy lại | `Job._record_failure`: nếu có cờ hủy thì `fail()` chốt `→ CANCELLED` (sau review độc lập; trước đó sửa ở `retry`). `_begin_next_attempt` không còn reset cờ | `test_a_job_that_fails_after_cancellation_was_requested_ends_cancelled`, `test_a_permanent_failure_after_cancellation_was_requested_also_ends_cancelled` |
| `cancel()` trên job đang chạy không cập nhật `updated_at` | thêm `Job._request_cancel()` bật cờ và làm mới `updated_at` (chỉ khi cờ mới bật) | `test_a_cancellation_request_refreshes_updated_at`, `test_asking_again_to_cancel_does_not_touch_updated_at` |
| Job `FAILED` còn retry được thì không hủy được | `FailedState.cancel`: cho `→ CANCELLED` khi `TRANSIENT` và còn lượt; ngược lại từ chối | `test_a_failed_job_that_can_still_be_retried_can_be_cancelled` và hai test từ chối |

Cả ba lỗi đã được **tái hiện bằng test đỏ trước khi sửa**.

**Review độc lập + test chuỗi hành động.** Sau đó chạy `/code-review` và thêm
[test_job_invariants.py](../backend/tests/test_job_invariants.py): 300 chuỗi hành động ngẫu nhiên (seed cố định),
kiểm tra sau MỖI bước: `attempt` trong giới hạn; cờ hủy thì không bao giờ `DONE`; `FAILED` không mang cờ hủy;
`DONE`/`CANCELLED` bất biến; mọi thay đổi quan sát được (status, cờ hủy, attempt, error, error_kind) đều tăng `version` đúng 1 (và hành động lặp lại/bị từ chối không tăng); hành động bị từ chối không
làm đổi gì. Kết quả đỏ ban đầu: 13/300 chuỗi vi phạm "FAILED còn cờ hủy" → sửa → xanh; gỡ bản sửa thì đỏ lại.
**Hủy lặp lại là idempotent.** `CancelledState.cancel()` không làm gì và không ném lỗi, để bấm Hủy hai lần
(double click, client gửi lại) không hiện lỗi; khớp với `POST /jobs/{id}/cancel → 202 "xin hủy"` trong
[api-contract.md](api-contract.md) mục 4.2. `DONE` vẫn từ chối vì "hủy job đã xong" là yêu cầu vô nghĩa. Test:
`test_cancelling_an_already_cancelled_job_is_accepted_and_changes_nothing` (đỏ trước, xanh sau; gỡ bản sửa thì đỏ lại).
Kết quả: xem mục 3.15 (số liệu cuối).
Giới hạn: test ngẫu nhiên không chứng minh tuyệt đối, chỉ thăm dò nhiều thứ tự; job FAILED vĩnh viễn
(PERMANENT hoặc hết lượt) vẫn không hủy được — cần chốt với A.

### 3.13 Review vòng 2: `version` thay cho so sánh thời gian

**Lỗi:** test chuỗi ngẫu nhiên so `updated_at > cũ`, nhưng đồng hồ Windows (CPython < 3.13) chỉ nhảy mỗi ~15,6 ms,
nên hai lần đổi trạng thái cùng một tick cho hai timestamp bằng nhau → đỏ 288/300 trên Windows, còn Linux/macOS
(độ phân giải 1 µs) và CI đều xanh nên lỗi ẩn đi. Bài học: một test dựa vào đồng hồ thật thì không đáng tin.

**Sửa:** thêm `Job.version: int = 1` ([job.py](../backend/app/domain/entities/job.py)). Hook `_touch()` tăng `version` và đóng dấu
`updated_at`; `_set_status` và `_request_cancel` đều gọi nó, nên **mỗi thay đổi quan sát được tăng `version` đúng 1** (lỗi
rồi chốt trạng thái là một thay đổi, không phải hai). Test assert trên `version`, không phụ thuộc đồng hồ; `version`
sau này còn dùng được cho optimistic locking ở repository. **Chưa ra tới client:** `updated_at` vẫn do Python đóng dấu nên SSE
có thể có hai sự kiện cùng `updated_at` trên Windows; `version` đã được ghi vào payload SSE ở `api-contract.md` mục 4.2 (C quyết, chỉ thêm field). `version` chỉ đếm thay đổi của job, còn `progress`/`message` ở Redis, nên mỗi sự kiện SSE có thêm `seq` riêng để chống trùng (xem mục 3.15). `job.types.ts` của E chưa có hai field này: việc số 11 trong contract mục 5. Kiểm chứng: đồng hồ bị đóng băng thì test vẫn xanh; gỡ bước
tăng ở `_request_cancel` thì test đỏ.

Cùng đợt: `confirm_cancel()` trên job `CANCELLED` cũng idempotent (đường nhận thông điệp giao lại), sửa dòng `retry()` ở
bảng 3.3 cho khớp code, thêm cạnh `Failed → Cancelled` vào sơ đồ ở `PART_C_DESIGN.md`, và viết điều kiện partial unique
index dạng `NOT IN ('DONE','FAILED','CANCELLED')` để trạng thái đang chạy thêm sau này mặc định được tính.
Kết quả lúc đó: `test_job_state.py` 107 ca và `test_job_invariants.py` 300 ca đều xanh; toàn backend 569 passed, 25 skipped.

**Hỏi:** Vì sao dùng `version` mà không so `updated_at`?
**Đáp:** Đồng hồ hệ thống có độ phân giải thô (Windows ~15,6 ms) và có thể lùi (NTP), nên hai thay đổi liên tiếp có thể
cùng timestamp. `version` là bộ đếm đơn điệu, không phụ thuộc đồng hồ.

### 3.14 Rà soát độc lập sau vòng 4

Một lượt `/code-review` độc lập trên toàn PR và một lượt quét chéo code ↔ tài liệu ↔ hợp đồng. Đã sửa:

- **Dựng `Job` từ DB phải hợp lệ:** `__post_init__` ép chuỗi thành enum (`"TRANSIENT"` không còn bị coi là vĩnh viễn), từ chối
  trạng thái lạ, và từ chối tổ hợp mà các hàm chuyển tiếp không bao giờ tạo ra (`DONE`/`FAILED` mang cờ hủy, `FAILED` không có
  `error_kind`). Test đỏ trước; gỡ luật thì test đỏ lại.
- **Test "DONE chỉ đến từ SEGMENTING" chạy job thật:** thử mọi hành động (kể cả `advance(DONE)`) trên job ở mọi trạng thái,
  thay vì đọc lại bảng `LEGAL`. Thử cho `TranscribingState` được `advance` tới `DONE` thì test đỏ.
- **Tài liệu:** bỏ câu cũ "`retry()` hủy luôn", thống nhất số test, đưa mục 3.13 lên trước mục 4, sơ đồ lớp thêm `version`/`_touch`.
- **Hợp đồng:** quy tắc xếp thứ tự SSE (về sau thay bằng `seq`, mục 3.15); việc cho E thêm field vào DTO (việc 11 ở contract mục 5).

Số liệu lúc đó: `test_job_state.py` 113 passed, toàn backend 575 passed, 25 skipped (số liệu cuối ở mục 3.15).

**Hỏi:** Vì sao `Job` kiểm tra lại dữ liệu trong `__post_init__` dù các hàm chuyển tiếp đã đúng?
**Đáp:** Hàm chuyển tiếp chỉ bảo vệ đường đi từ trạng thái hợp lệ. Job dựng từ DB (rehydrate) bỏ qua chúng, nên entity tự
từ chối tổ hợp không thể có để một dòng DB hỏng không âm thầm phá luật "đã hủy thì không chạy lại".

### 3.15 Review vòng 5: validate mọi field và `seq` cho sự kiện SSE

**Validate đầy đủ khi dựng `Job` từ DB** ([job.py](../backend/app/domain/entities/job.py)). Vòng 5 chỉ ra phần validate vừa thêm còn
sót, nên lần này `__post_init__` kiểm **mọi field** thay vì vá từng chỗ:

| Nhóm | Luật |
|---|---|
| Ép kiểu (`_coerce_fields`) | id dạng chuỗi → `UUID`; `status`/`error_kind` → enum; `attempt`/`max_attempts`/`version` từ chuỗi **chữ số ASCII** → `int` (từ chối `" 3"`, `"+3"`, `"1_0"`, chữ số không phải ASCII, `bool`, số thực, `None`); `error` (nếu có) phải là chuỗi không rỗng, không chỉ có khoảng trắng; `cancel_requested` phải sẵn là `bool` và thời gian phải là `datetime` có múi giờ, đúng như một dòng DB có kiểu trả về (chuỗi `"false"` sẽ bị đọc thành đúng nên không ép) |
| Giới hạn | `max_attempts ≥ 1`; `1 ≤ attempt ≤ max_attempts`; `version ≥ 1` (khớp contract "bắt đầu từ 1"). Không ràng buộc `version` theo `attempt` (xem vòng 6 bên dưới). Không kiểm `updated_at < created_at` vì đồng hồ có thể lùi |
| Tổ hợp bất khả thi (`_reject_impossible_combinations`) | cờ hủy chỉ có ở DOWNLOADING/TRANSCRIBING/SEGMENTING/CANCELLED; `error` và `error_kind` luôn đi cùng nhau và chỉ có ở FAILED/CANCELLED; FAILED phải có `error_kind` |

Mọi giá trị sai đều thành `InvalidJobError`, không để `TypeError`/`ValueError` lọt khỏi Domain. Dữ liệu DB hỏng là lỗi phía server: ở đợt 2
repository bắt `InvalidJobError` khi đọc, ghi log và trả 500, còn `INVALID_JOB` (400) chỉ dành cho dữ liệu client gửi. `JSON`/Redis phải
được adapter chuyển `cancel_requested` và thời gian về đúng kiểu trước khi dựng `Job`.

**Hàm chuyển tiếp cũng không được tạo ra thứ mà lúc đọc lại bị từ chối:** `_record_failure` kiểm `reason` là chuỗi và ép `kind`
thành enum **trước khi** đổi gì. `fail("x", "TRANSIENT")` vẫn retry được, còn `fail(None, ...)` bị từ chối và job giữ nguyên.

**Canh cả chiều ngược lại:** test chuỗi ngẫu nhiên giờ dựng lại job từ dạng chuỗi (như đọc từ DB) sau **mỗi** bước và đòi bản dựng lại
bằng hệt bản gốc. Như vậy luật không thể chặt hơn những gì các hàm chuyển tiếp tạo ra. Mutation theo cả hai chiều: quá chặt (cấm
CANCELLED giữ lỗi hay giữ cờ) thì test chuỗi đỏ; quá lỏng (cho lỗi ở mọi trạng thái, nhận `version = 0`, nhận `bool` làm số) thì unit
test đỏ.

**`seq` cho sự kiện SSE** ([api-contract.md](api-contract.md) mục 4.2). Cặp `(version, progress)` vẫn coi hai sự kiện chỉ khác `message` là
trùng, mà `progress` lại đứng yên trong cả một giai đoạn. Nên mỗi sự kiện có `seq` riêng (Redis `INCR`, cũng là `id:` của SSE), và
client chỉ dùng **một luật**: xếp theo cặp `(version, seq)`, cặp lớn hơn thì áp dụng toàn bộ sự kiện, ngược lại bỏ cả sự kiện.
Một luật này xử lý ba trường hợp: sự kiện chỉ đổi tiến độ (cùng `version`, `seq` tăng); API và worker phát lệch thứ tự (sự kiện
`version` cũ bị bỏ hẳn, kể cả `message`); và sự kiện worker tới sau snapshot khi kết nối lại (`version` mới hơn nên vẫn nhận).
Client xóa cặp đang giữ mỗi khi mở kết nối mới. Key `seq` không bị xóa khi job còn đổi được (`FAILED` còn retry vẫn chưa kết
thúc), chỉ đặt TTL sau sự kiện cuối; nếu vẫn mất, server thấy `seq` lùi thì đóng luồng để client nhận snapshot mới.
Lúc đó đây mới là hợp đồng; code đã làm ở đợt 5 (mục 19), trong đó key `seq` đổi thành gia hạn 24 giờ mỗi sự kiện (mục 19.7).

Trước khi push, thêm hai lượt `/code-review` độc lập tìm ra 12 điểm (luật SSE còn kẽ hở, `fail()` nhận đầu vào sai, `_as_int` nhận
`" 3"`, một ca test bị luật khác chặn trước nên không kiểm gì, key `seq` bị xóa sau `FAILED` còn retry, docstring nói quá phạm vi).
Tất cả đã được sửa như trên.

**Vòng 6 — gỡ một luật sai và chốt phạm vi.** Lúc trước có thêm luật `version ≥ 1 + 2 × (attempt − 1)`. Moonluna chỉ ra luật này đoán về
**lịch sử** chứ không phải **trạng thái**: design cho phép `UPDATE` có điều kiện (ví dụ gửi queue thất bại → `FAILED`) đổi trạng thái
mà không qua entity nên không tăng `version`; sau một lần retry, dòng DB đó không đọc lên được nữa và job kẹt ở lỗi 500. Đã gỡ luật
(test tái hiện đúng kịch bản, đỏ trước, xanh sau). Cùng vòng: `fail()` từ chối lý do rỗng hoặc chỉ có khoảng trắng.

**Vòng 7 — `advance()` kiểm đầu vào.** `advance("SEGMENTING")` từng ghi thẳng chuỗi vào `status` (vì `StrEnum` lọt qua `in allowed`),
làm mọi phép `is` rẽ nhầm; `advance("NOPE")` thì ném `AttributeError` ngay trong câu thông báo lỗi. Giờ `Job.advance` ép kiểu trước,
giống `fail()` ép `kind`. Cùng lúc, dòng DB có `error` rỗng cũng bị từ chối, cho khớp với `fail()`. Sau đó một reviewer độc lập,
chỉ được báo lỗi trong phạm vi đợt 1 và phải tự chạy code để tái hiện, **không tìm thấy lỗi nào trong code**. Giờ mọi hàm public của
`Job` nhận tham số (`create`, `advance`, `fail`) đều kiểm đầu vào; các hàm còn lại không nhận tham số.

Bài học: test dựng lại job sau mỗi bước chỉ phát lại các chuyển tiếp **trong bộ nhớ**, nên không bắt được luật phụ thuộc vào cách tầng
dưới ghi dữ liệu. Luật validate chỉ nên nói về trạng thái hiện tại.

**Chốt phạm vi PR #15:** đợt 1 dừng ở entity, State pattern, test và tài liệu. Hợp đồng SSE ở `api-contract.md` mục 4.2 (`seq`,
`version`, luật xếp thứ tự) giữ nguyên để E làm song song và cần E xác nhận; chi tiết bên trong (Redis key, TTL, đóng luồng) là cam
kết của C khi làm đợt 5. Vấn đề repository (lưu `version`, map dữ liệu hỏng ra 500) làm ở đợt 2.

Số liệu cuối: `test_job_state.py` **159 passed**, `test_job_invariants.py` 300 ca, toàn backend **621 passed, 25 skipped**, `ruff` sạch.

**Hỏi:** `seq` và `version` khác nhau thế nào?
**Đáp:** `version` là phiên bản đã lưu của job, chỉ tăng khi job đổi (trạng thái, cờ hủy, lượt) nên là thứ tự thật của trạng thái.
`seq` là số thứ tự của từng sự kiện phát ra, kể cả sự kiện chỉ đổi tiến độ. Client xếp theo cặp `(version, seq)`: `version` trước vì
nó là thứ tự thật của trạng thái, `seq` để phân thứ tự các sự kiện tiến độ trong cùng một `version`.

**Hỏi:** Vì sao validate ở `__post_init__` mà không để repository lo?
**Đáp:** Entity là nơi biết luật. Repository nào (SQL, bộ nhớ, đọc từ Redis/JSON) dựng `Job` cũng đi qua cùng một cửa, nên dữ liệu hỏng
không thể âm thầm phá luật "đã hủy thì không chạy lại".

---

## 4. Đợt 2, bước 2a — Command và Repository cho Job (ĐÃ TRIỂN KHAI)

> Quyết định: hàng đợi dùng **Redis list + asyncio** (tự viết adapter), không dùng Celery. Celery
> chỉ là hạ tầng bên ngoài; dù chọn gì thì `ProcessMediaCommand` vẫn do mình viết. PLAN ghi
> "Celery" nhưng ở dòng 4 nó chỉ là *stack đề xuất (có thể đổi)*. Cần báo nhóm trong PR.

### 4.1 Command pattern bằng ví dụ nhà hàng

Khách gọi món → nhân viên viết **phiếu order** → đưa cho bếp → bếp làm sau (có thể làm lại hoặc hủy).

| Vai trò | Trong dự án | Bước |
|---|---|---|
| **Command** (phiếu order) | `ProcessMediaCommand(job_id, attempt)` | 2a (xong) |
| **Invoker** (người đưa phiếu) | use case `SubmitMediaJob` + cổng `CommandQueue` | 2b |
| **Receiver/Handler** (bếp) | `ProcessMediaHandler` | 2c (xong) |

### 4.2 `ProcessMediaCommand`

- **Vị trí:** tầng Application, cùng phong cách `UpdateSettingsCommand` có sẵn trong repo.
- **Dữ liệu:** chỉ `job_id` và `attempt`, **không** chứa cả `Job`. Lý do: lúc worker nhận, `Job` có thể
  đã bị hủy hoặc đổi trạng thái, nên worker đọc trạng thái mới nhất rồi mới quyết định.
  `attempt` giúp bỏ qua phiếu cũ (phiếu lượt 1 còn trong hàng đợi khi job đã retry sang lượt 2).
- **Bất biến:** `@dataclass(frozen=True)`, không sửa được sau khi tạo; hai command cùng dữ liệu thì bằng nhau.
- **Kiểm tra:** `job_id` phải là `UUID`, `attempt` phải là số nguyên thật (không nhận `bool`, số thực, chuỗi) và `>= 1`;
  sai thì ném `InvalidJobError`. Cùng luật với `Job` ở đợt 1, để giá trị sai là lỗi nghiệp vụ chứ không phải `TypeError`.
- **`for_job(job)`:** cách tạo chuẩn, lấy `job.id` và `job.attempt` hiện tại.

### 4.3 `JobRepository` và `InMemoryJobRepository`

- `JobRepository` kế thừa `BaseRepository[Job, UUID]` (như `LessonRepository`), thêm `find_by_owner`.
- `InMemoryJobRepository` lưu trong dict, **sao chép khi đọc và khi ghi** (`deepcopy`): sửa một `Job` đã
  đọc ra không làm đổi dữ liệu đã lưu cho tới khi ghi lại bằng `update`. `save` là **insert** đúng như cổng
  `BaseRepository` ghi ("Insert the entity"), nên lưu trùng id bị từ chối như khóa chính của bảng SQL. `update` dựng
  một `Job` mới từ bản cũ + thay đổi (để `Job.__post_init__` validate); trường lạ, đổi định danh (`id`, `lesson_id`,
  `owner_id`, `created_at`) hoặc đổi **trạng thái** (`status`, `attempt`, `error`, `error_kind`, `cancel_requested`,
  `version`) đều bị từ chối. **Luật của mọi adapter:** trạng thái job chỉ được ghi qua các thao tác chuyên biệt
  (`claim`, `fail_pending`; sau này thêm `advance`, `fail_running` ở đợt 3 và `complete` ở đợt 4), và các thao tác đó tự gọi hành động của `Job` (`start()`, `fail()`) trên bản sao của job
  đang lưu, nên luật State và việc tăng `version` không thể bị bỏ qua
  và **bản đã lưu không đổi chút nào**.
- Mục đích: test queue, handler, worker mà **không cần database**. Adapter SQLAlchemy thật làm sau khi
  chốt migration `jobs` với A, và sẽ phải qua cùng bộ test hợp đồng này.

```mermaid
classDiagram
    class ProcessMediaCommand {
        <<frozen dataclass>>
        +job_id: UUID
        +attempt: int
        +for_job(job)$
    }
    class BaseRepository {
        <<abstract>>
        +find_by_id() find_all() save() update() delete()
    }
    class JobRepository {
        <<abstract>>
        +find_by_owner(owner_id)
    }
    class InMemoryJobRepository
    BaseRepository <|-- JobRepository
    JobRepository <|-- InMemoryJobRepository
    ProcessMediaCommand ..> Job : for_job đọc id và attempt
    InMemoryJobRepository ..> Job : lưu bản sao
```

### 4.4 Cách viết lại từ đầu

1. Test: command mang `job_id`, `attempt`; bất biến; so sánh bằng; `attempt >= 1`; `for_job`.
2. Code: dataclass `frozen=True` + `__post_init__` + classmethod `for_job`.
3. Test repository qua **cổng**: lưu và tìm, không thấy thì `None`, sửa bản đọc không đổi bản lưu, `save` trùng
   id bị từ chối (insert), `update` ghi trạng thái mới, `update` sai thì không đổi gì, `find_by_owner`, `delete` id
   không tồn tại không lỗi.
4. Code: cổng `JobRepository(BaseRepository)`, rồi `InMemoryJobRepository` với `deepcopy`.

### 4.5 Kiểm chứng

```bash
cd backend
python -m pytest tests/test_process_media_command.py tests/test_in_memory_job_repository.py
ruff check . && ruff format --check .
```

Kết quả quan sát được (lúc làm bước này, trước khi gộp với đợt 1 đã merge): **13 passed** cho hai file này; cả dự án (không có database) **226 passed,
15 skipped**; `ruff` sạch.

### 4.6 Giới hạn

> Viết lúc bước 2a. Cả ba điểm dưới đây nay **đã làm** ở các bước 2b–2e.

- Chưa có cổng `CommandQueue`, chưa gửi/nhận gì qua Redis (2b–2d).
- `InMemoryJobRepository` chưa có thao tác "nhận lượt có điều kiện" (atomic claim); thêm ở 2c.
- Chưa có repository SQLAlchemy và migration; chờ thống nhất với A.

### 4.7 Câu hỏi vấn đáp có thể gặp

**Hỏi:** Command pattern ở đâu trong code của em?
**Đáp:** `ProcessMediaCommand` là phiếu bất biến chứa `job_id` và `attempt`. API tạo và gửi nó vào
hàng đợi, worker lấy ra và giao cho handler xử lý sau. Command chỉ mang dữ liệu, không chứa logic.

**Hỏi:** Vì sao command không chứa cả `Job`?
**Đáp:** Vì lúc worker nhận, job có thể đã đổi hoặc bị hủy. Worker đọc trạng thái mới nhất từ kho dữ liệu.

**Hỏi:** `attempt` để làm gì?
**Đáp:** Để bỏ qua phiếu cũ sau khi retry, tránh một job bị xử lý hai lần.

**Hỏi:** Nếu dùng Celery thì Command pattern có còn của em không?
**Đáp:** Có. Celery chỉ là ống dẫn bên ngoài (adapter). Em vẫn tự viết `ProcessMediaCommand` và handler;
adapter chỉ bọc command để chở và gọi handler khi nhận.

**Hỏi:** Vì sao có `InMemoryJobRepository`?
**Đáp:** Để test logic queue và worker mà không cần database, đúng mục đích của Repository pattern.

---

## 5. Đợt 2, bước 2b — Gửi command vào hàng đợi (ĐÃ TRIỂN KHAI)

### 5.1 Mục đích và vị trí

`SubmitMediaJob` là **Invoker** của Command pattern: viết phiếu (`ProcessMediaCommand`) rồi bỏ vào hộp
thư (`CommandQueue`). Nó **không xử lý media**; API trả `job_id` ngay, worker làm việc nặng sau.

| Thành phần | Tầng | Vai trò |
|---|---|---|
| `CommandQueue` | Application (cổng) | hợp đồng `publish(command)`; lỗi thì ném `QueueUnavailableError` |
| `FakeCommandQueue` | Infrastructure (adapter giả) | dùng `asyncio.Queue` (chờ khi `timeout > 0`, không chờ khi `timeout <= 0`), lưu `published`, giả lập sự cố bằng `go_down()` / `come_back()` |
| `SubmitMediaJob` | Application (use case) | điều phối: kiểm tra, tạo `Job`, lưu, gửi command, xử lý khi queue hỏng |
| `QueueUnavailableError` | Domain (lỗi) | để use case bắt lỗi mà không biết Redis; lỗi phía server, API sẽ trả 503 |
| `JobAlreadyRunningError` | Domain (lỗi) | bài học đã có job đang chạy; mã `JOB_ALREADY_RUNNING`, API trả 409 theo contract |

**Vì sao cổng đặt ở Application, không phải Domain?** `ProcessMediaCommand` là đối tượng của Application,
mà Domain không được import Application (phụ thuộc phải đi vào trong). Cổng đã mang command thì cũng
thuộc Application.

### 5.2 Luồng chạy

```mermaid
sequenceDiagram
    participant API
    participant S as SubmitMediaJob
    participant L as LessonRepository
    participant J as JobRepository
    participant U as UnitOfWork
    participant Q as CommandQueue
    API->>S: execute(lesson_id, requested_by)
    S->>L: lock (SELECT … FOR UPDATE)
    S->>S: đọc được? (404) · là chủ? (403) · đã có job chạy? (409) · đã ready? (409) · mark_processing
    S->>J: lưu Job (PENDING)
    S->>L: cập nhật Lesson (PROCESSING)
    S->>U: commit() (để worker ở session khác thấy job)
    S->>Q: publish(ProcessMediaCommand)
    alt queue hoạt động
        S-->>API: Job (trả job_id)
    else QueueUnavailableError
        S->>L: lock(lesson_id) — khóa Lesson trước (tránh deadlock với DELETE CASCADE)
        S->>J: fail_pending(job_id, attempt, lý do, TRANSIENT) — khóa Job sau (chỉ khi Lesson còn)
        alt fail_pending trả về Job
            S->>L: lesson.mark_failed, cập nhật Lesson FAILED
            S->>U: commit()
        else Lesson đã bị xóa, hoặc job đã đổi (None)
            S->>U: rollback() — nhả khóa Lesson ngay
        end
        S-->>API: ném lại QueueUnavailableError (API sẽ trả 503)
    end
```

1. Tìm bài học. Không có hoặc người gọi **không đọc được** thì `LessonNotFoundError` (404, không lộ id có tồn tại);
   đọc được (công khai) nhưng không phải chủ thì `ForbiddenError` (403); đã có job đang chạy thì `JobAlreadyRunningError`
   (409); bài đã `READY` thì `InvalidJobTransitionError` (409, thêm ở đợt 4, mục 18.14). Cùng quy tắc với các use case bài học của A (`api-contract.md`, "404 thay vì 403").
2. `lesson.mark_processing()`: từ chối nếu bài đang xử lý (chặn bấm hai lần).
3. Tạo `Job` (PENDING), lưu job và bài học, rồi **`uow.commit()`** trước khi gửi command (worker đọc bằng session riêng nên chỉ thấy dữ liệu đã commit).
4. Gửi `ProcessMediaCommand.for_job(job)` vào hàng đợi.
5. Nếu queue hỏng: gọi `lessons.lock(lesson.id)` trước để giữ đúng thứ tự khóa **Lesson → Job** như `DELETE FROM lessons` + `ON DELETE CASCADE` (tránh deadlock AB-BA) mà **chưa ghi** `Lesson FAILED`.
   - Nếu bài học đã bị xóa (`None`): không ghi gì, `uow.rollback()` để nhả khóa ngay, ném lại `QueueUnavailableError`.
   - Nếu bài học còn: gọi **cập nhật có điều kiện** `jobs.fail_pending(job_id, attempt, reason, TRANSIENT)` (trả về `Job | None`). Chỉ khi trả về `Job` mới gọi `mark_failed`, cập nhật `Lesson FAILED` và `uow.commit()`. Nếu trả về `None` (job đã bị hủy/claim ở lượt khác), `Lesson` không bị đụng tới và `uow.rollback()` nhả khóa ngay. Cuối cùng ném lại `QueueUnavailableError`.

**Thứ tự quan trọng:** mọi thứ có thể bị từ chối đều được kiểm tra **trước** khi lưu hoặc gửi, nên yêu
cầu bị từ chối không để lại dấu vết nào (có test kiểm tra).

### 5.3 Vì sao như vậy

- **Fake thay vì Redis:** test không cần hạ tầng; đổi sang Redis chỉ là thêm adapter ở 2d.
- **Dùng `update` cho thực thể đã có:** `BaseRepository.save` ghi là *insert*, nên để đúng hợp đồng khi
  sau này có SQLAlchemy, thực thể đã tồn tại được cập nhật bằng `update(id, các_trường_đổi)`.
- **Riêng lần ghi khi queue hỏng là có điều kiện** (`fail_pending`, nhận giá trị thô chứ không nhận một `Job`, để người
  gọi không lén ghi thêm gì), theo design: giữa lúc lưu job và lúc gửi
  thất bại, người khác có thể đã xóa hoặc hủy job; ghi đè không điều kiện sẽ ném `KeyError` hoặc biến
  `CANCELLED` thành `FAILED`.
- **Lỗi queue là `TRANSIENT`:** hạ tầng tạm hỏng, thử lại hợp lý; `job.retry()` hoạt động được (có test).

### 5.4 Cách viết lại từ đầu

1. Test cổng: `CommandQueue` là ABC, không khởi tạo được, `publish` là coroutine.
2. Test fake: lưu command theo thứ tự; `go_down()` thì ném `QueueUnavailableError` và không lưu gì.
3. Viết `QueueUnavailableError`, cổng, rồi fake.
4. Test use case theo kịch bản: thành công; bài lạ; sai chủ; đang xử lý; đã `READY` (bài `failed` vẫn gửi được); queue hỏng (job FAILED/TRANSIENT,
   bài FAILED); job hỏng vẫn retry được.
5. Viết `SubmitMediaJob` theo thứ tự: `lessons.lock` → kiểm tra (404, 403, đang chạy, đã `READY`) → `mark_processing` → lưu `Job` và `Lesson` → `uow.commit()` → `publish` → nếu lỗi queue: `lessons.lock(lesson.id)` → nếu còn bài học: `fail_pending` → nếu trả về `Job`: cập nhật `Lesson FAILED` + `uow.commit()` → ném lại lỗi queue.

### 5.5 Kiểm chứng

```bash
cd backend
python -m pytest tests/test_command_queue.py tests/test_submit_media_job.py
ruff check . && ruff format --check .
```

Kết quả quan sát được (lúc làm bước này, trước khi gộp với đợt 1 đã merge): **12 passed** cho hai file này; cả dự án không database **238 passed, 15 skipped**;
có PostgreSQL local **253 passed, 0 skipped**; `ruff` sạch. **Đã thử phá luật:** bỏ `lesson.mark_failed`
thì đúng 1 test đỏ, khôi phục thì xanh lại.

### 5.6 Giới hạn

- Lúc làm bước này chưa có adapter Redis thật; `FakeCommandQueue` không chứng minh gì về Redis (đã làm ở bước 2d).
- Chưa có cơ chế phục hồi nếu tiến trình chết giữa "lưu job" và "gửi command" (job kẹt PENDING). Thiết kế
  xếp transactional outbox vào *hướng mở rộng*.
- Chưa có lớp API: khi thêm endpoint phải map `QueueUnavailableError` → 503 và `JobAlreadyRunningError` → 409 trong
  `STATUS_BY_ERROR` (file của A) — *đã map sớm ở vòng review 4, mục 11.5b*. Chưa kiểm tra quyền admin.
- Lúc làm bước này, hai lần lưu (job rồi bài học) chưa nằm trong một giao dịch DB. Đã làm ở bước 2e-3 (mục 10):
  cả hai dùng chung session và được commit một lần, **trước** khi gửi command.

### 5.7 Câu hỏi vấn đáp có thể gặp

**Hỏi:** `SubmitMediaJob` đóng vai gì trong Command pattern?
**Đáp:** Invoker: tạo `ProcessMediaCommand` và đưa vào hàng đợi qua cổng `CommandQueue`; không xử lý media.

**Hỏi:** Vì sao `CommandQueue` nằm ở Application mà không ở Domain?
**Đáp:** Vì nó mang `ProcessMediaCommand` của Application; Domain không được phụ thuộc Application.

**Hỏi:** Queue hỏng thì sao?
**Đáp:** Adapter ném `QueueUnavailableError`; use case đánh dấu job `FAILED` loại `TRANSIENT` và bài học
`FAILED` bằng cập nhật có điều kiện (chỉ khi job vẫn `PENDING` ở lượt đó), rồi ném lại lỗi. Job vẫn retry được.
Nếu job đã bị xóa hoặc hủy trong lúc đó thì không ghi gì: đó là quy ước "0 dòng", không phải lỗi.

**Hỏi:** Làm sao chứng minh yêu cầu bị từ chối không để lại dấu vết?
**Đáp:** Các test kiểm tra queue không có command nào và kho job rỗng sau khi bị từ chối.

**Hỏi:** Vì sao dùng Fake thay vì Redis khi test?
**Đáp:** Để test nhanh, không cần hạ tầng, và chứng minh use case chỉ phụ thuộc cổng. Đó là Hexagonal.

---

## 6. Đợt 2, bước 2c — Handler và nhận lượt `claim` (ĐÃ TRIỂN KHAI)

### 6.1 Vấn đề cần giải quyết

Một phiếu (`ProcessMediaCommand`) có thể: có **hai bản** (cùng một command bị publish hai lần, ví dụ client gửi lại;
Redis list tạo hai phần tử riêng, `BRPOP` lấy và xóa từng phần tử nên mỗi bản đến một worker),
đến **muộn** (phiếu lượt 1 còn trong queue khi job đã retry sang lượt 2), hoặc ứng với job đã **bị hủy**.
Cách giải quyết: **nhận lượt (claim)** — chỉ một bên làm được `PENDING → DOWNLOADING` cho đúng lượt đó,
những bên còn lại nhận `None` và bỏ phiếu.

### 6.2 Thành phần

| Thành phần | Tầng | Vai trò |
|---|---|---|
| `JobRepository.claim(job_id, attempt)` | Domain (cổng) | nhận lượt **nguyên tử**; trả `Job` cho người thắng, `None` cho người khác |
| `InMemoryJobRepository.claim` | Infrastructure | kiểm tra và đổi trạng thái không có `await` xen giữa; gọi `job.start()` |
| `ProcessMediaHandler.handle(command)` | Application | **Receiver**: gọi `claim`; trả job đã bắt đầu hoặc `None` nếu phải bỏ qua |

**Luật ở đâu:** repository chỉ lo tính nguyên tử và điều kiện (đúng lượt, đang `PENDING`); việc "bắt đầu"
là `job.start()` của `Job` (State pattern). Handler **mỏng**, chỉ điều phối.

### 6.3 Luồng chạy

```mermaid
flowchart TD
    W[Worker lấy phiếu từ queue] --> H[ProcessMediaHandler.handle]
    H --> C{repo.claim job_id, attempt}
    C -->|job có, đúng lượt, đang PENDING| S[job.start: PENDING → DOWNLOADING<br/>trả Job cho người thắng]
    C -->|không có job / sai lượt / đã nhận / đã hủy| N[trả None<br/>worker bỏ phiếu]
```

### 6.4 Vì sao `claim` phải nguyên tử

Nếu làm hai bước tách rời — "đọc trạng thái" rồi "ghi DOWNLOADING" — hai worker cùng đọc thấy `PENDING`
trước khi ai kịp ghi, và **cả hai cùng xử lý** một job. Phải gộp "kiểm tra + đổi" thành một thao tác không
bị xen ngang.

- **Bản in-memory:** asyncio chạy từng coroutine một và chỉ nhường ở `await`. Vì không có `await` giữa
  kiểm tra và đổi, thao tác không bị xen. Test `asyncio.gather` mô phỏng hai worker chạy đua.
- **Bản SQL (đã làm ở bước 2e-2, mục 9):** lúc viết bước này dự định một câu `UPDATE … WHERE status='PENDING' AND
  attempt=:a RETURNING …`. Bản cuối dùng **khóa dòng** `SELECT … WHERE status='PENDING' AND attempt=:a FOR UPDATE`,
  rồi gọi `job.start()` để luật State nằm trong entity (lý do ở mục 9, câu hỏi "Sao không viết `claim` bằng một câu
  `UPDATE`…"). Có test hai session tranh nhau trên PostgreSQL thật.

### 6.5 Cách viết lại từ đầu

1. Test repository: claim job `PENDING` thì thành `DOWNLOADING`; claim lần hai trả `None`; sai `attempt` trả
   `None`; job đã hủy trả `None`; id lạ trả `None`; hai claim đồng thời chỉ một thắng.
2. Thêm `claim` vào cổng (abstract, có docstring nói rõ điều kiện), rồi cài vào bản in-memory.
3. Test handler với các tình huống giống trên (qua `ProcessMediaCommand`).
4. Viết `ProcessMediaHandler.handle` = `return await jobs.claim(command.job_id, command.attempt)`.

### 6.6 Kiểm chứng

```bash
cd backend
python -m pytest tests/test_process_media_handler.py tests/test_in_memory_job_repository.py
ruff check . && ruff format --check .
```

Kết quả quan sát được (lúc làm bước này, trước khi gộp với đợt 1 đã merge): **19 passed** cho hai file này; cả dự án không database **250 passed, 15 skipped**;
có PostgreSQL local **265 passed, 0 skipped**; `ruff` sạch. **Đã thử phá luật hai lần:** bỏ kiểm tra
`attempt` thì 2 test đỏ; bỏ kiểm tra trạng thái thì 6 test đỏ; khôi phục thì xanh lại.

### 6.7 Giới hạn

> Viết lúc bước 2c. Nay **đã làm**: phiên âm (mục 14), tách câu (mục 18), repository SQL (mục 9).

- Handler **mới chỉ nhận lượt**; chưa phiên âm, chưa tách câu (đợt 3, 4).
- Nếu worker **chết sau khi nhận lượt**, job kẹt ở `DOWNLOADING`. Thiết kế xếp lease và phục hồi vào
  *hướng mở rộng*.
- Tính nguyên tử mới được chứng minh cho bản in-memory trong một tiến trình. Chưa có repository SQLAlchemy
  nên chưa kiểm chứng cạnh tranh giữa nhiều tiến trình thật.
- Chưa kiểm tra `cancel_requested` ở bước này vì job `PENDING` bị hủy thì đã chuyển thẳng `CANCELLED`.

### 6.8 Câu hỏi vấn đáp có thể gặp

**Hỏi:** Handler trong Command pattern đóng vai gì?
**Đáp:** Receiver: nhận `ProcessMediaCommand` từ worker và thực hiện. Ở bước này nó nhận lượt (claim); các
bước xử lý thật sẽ nối vào sau.

**Hỏi:** Nếu hai worker nhận cùng một phiếu thì sao?
**Đáp:** Cả hai gọi `claim`; chỉ một người đổi được `PENDING → DOWNLOADING`, người còn lại nhận `None` và bỏ phiếu.

**Hỏi:** Vì sao `claim` phải nguyên tử?
**Đáp:** Nếu tách "đọc" và "ghi", hai worker cùng đọc `PENDING` rồi cùng ghi, và cùng xử lý một job.

**Hỏi:** Phiếu cũ sau retry được xử lý thế nào?
**Đáp:** Phiếu mang `attempt`. `claim` chỉ chấp nhận đúng lượt hiện tại nên phiếu lượt 1 bị bỏ khi job đã sang lượt 2.

**Hỏi:** Vì sao `claim` gọi `job.start()` mà không tự gán trạng thái?
**Đáp:** Để luật chuyển trạng thái chỉ nằm ở `Job` (State pattern). Repository chỉ bảo đảm tính nguyên tử.

---

## 7. Đợt 2, bước 2d — Adapter Redis và vòng lặp worker (ĐÃ TRIỂN KHAI)

### 7.1 Mục đích và vị trí

Nối hộp thư thật: API **gửi** phiếu vào Redis, worker **lấy** phiếu ra và giao cho handler.

| Thành phần | Tầng | Vai trò |
|---|---|---|
| `CommandQueue.receive(timeout)` | Application (cổng) | phía nhận; trả `None` nếu hết giờ chờ mà không có phiếu |
| `RedisCommandQueue` | Infrastructure (adapter đầu ra) | `LPUSH` để gửi, `BRPOP` để nhận; đổi lỗi Redis thành `QueueUnavailableError` |
| `WorkerLoop` | Worker (adapter đầu vào) | lấy phiếu → giao `ProcessMediaHandler`; không chết khi queue hỏng hoặc handler lỗi |

```mermaid
flowchart LR
    API[SubmitMediaJob] -->|publish: LPUSH| R[(Redis list)]
    R -->|receive: BRPOP| WL[WorkerLoop]
    WL --> H[ProcessMediaHandler]
    H --> CL{claim}
    CL -->|thắng| J[Job: PENDING → DOWNLOADING]
    CL -->|thua / phiếu cũ / đã hủy| X[bỏ phiếu]
```

### 7.2 Những điểm đáng nói khi vấn đáp

- **Thứ tự vào trước ra trước:** `LPUSH` đẩy vào đầu danh sách, `BRPOP` lấy từ cuối.
- **Cái bẫy `timeout 0`:** với Redis, `BRPOP ... 0` nghĩa là **chờ mãi mãi**; còn cổng của mình quy ước
  `0` là "không chờ". Adapter dùng `RPOP` (không chặn) khi `timeout <= 0`. Có test riêng; khi cố ý bỏ nhánh
  này thì test đỏ.
- **Phiếu rác:** tin nhắn không đọc được (không phải UTF-8, không phải JSON, `job_id` không phải chuỗi UUID, `attempt`
  không phải số nguyên hoặc lớn hơn cột `INTEGER` chứa được) bị **bỏ và ghi log**, không ném lỗi, để
  một phiếu hỏng không chặn các phiếu phía sau.
- **Chỉ ngủ khi queue hỏng.** Khi queue rỗng thì `receive` đã chờ `poll_seconds` rồi, nên worker không ngủ thêm;
  nếu ngủ cả `retry_delay` (5 giây) thì phiếu đến đúng lúc đó phải đợi vô ích. Có test riêng (đã thấy đỏ trước
  khi sửa, vì worker ngủ 10 giây mà không nhận được phiếu mới).
- **Worker không được chết:** queue hỏng thì ghi log, chờ `retry_delay`, thử lại; handler ném lỗi bất ngờ
  thì ghi log rồi tiếp tục phục vụ phiếu sau (có test, và phá luật thì test đỏ). *Đây là bản bước 2d; review PR #23
  chỉ ra cách này làm mất phiếu, nay phiếu được đẩy lại hàng đợi và worker nghỉ back-off — xem mục 11.5b.*
- **Adapter ẩn Redis:** `WorkerLoop` và use case chỉ biết cổng; đổi sang Celery sau này chỉ cần viết một adapter.

### 7.3 Luồng chạy từng bước

1. `SubmitMediaJob` tạo job, gọi `queue.publish(command)` → adapter mã hóa JSON `{"job_id", "attempt"}` rồi `LPUSH`.
2. `WorkerLoop.run_once` gọi `queue.receive(poll_seconds)` → `BRPOP` chờ tối đa vài giây.
3. Có phiếu → giải mã thành `ProcessMediaCommand` → `handler.handle` → `claim`.
4. Thắng claim → job sang `DOWNLOADING`, ghi log. Thua → ghi log "ignored".
5. `run(stop)` lặp bước 2–4 cho tới khi `stop` được đặt.

### 7.4 Cách viết lại từ đầu

1. Thêm `receive` vào cổng (test trước: là abstract và là coroutine), rồi cập nhật `FakeCommandQueue` (hàng
   chờ `deque` + lịch sử `published`).
2. Test adapter trên Redis thật: ra y nguyên, đúng thứ tự, hết giờ thì `None`, `timeout 0` không treo, phiếu
   đến lúc đang chờ vẫn nhận được, phiếu rác bị bỏ, Redis không kết nối được thì `QueueUnavailableError`.
3. Viết `RedisCommandQueue`: `publish` = `lpush` + bọc lỗi; `receive` = `rpop` hoặc `brpop` + bọc lỗi + giải mã.
4. Test `WorkerLoop` với bản giả: một bước, queue rỗng, phiếu cũ, queue hỏng, handler nổ, `run` dừng khi được
   yêu cầu, tự hồi phục khi queue sống lại.
5. Viết `WorkerLoop` (`run_once` rồi `run`).
6. Test đầu-cuối trên Redis thật: `SubmitMediaJob` → Redis → `WorkerLoop` → job `DOWNLOADING`.

### 7.5 Kiểm chứng

```bash
cd backend
# Bật một Redis dùng một lần, ví dụ:
redis-server --port 56379 --save "" --appendonly no --daemonize yes
TEST_REDIS_URL=redis://127.0.0.1:56379/0 python -m pytest tests/integration/test_redis_command_queue.py tests/integration/test_job_flow_redis.py tests/test_worker_loop.py tests/test_command_queue.py
ruff check . && ruff format --check .
```

Kết quả quan sát được:
- Adapter Redis: **9 passed** trên Redis 8.10 thật (không đặt `TEST_REDIS_URL` thì 3 chạy, 6 bỏ qua).
- Đầu-cuối qua Redis: **2 passed** (job được worker nhận; phiếu của job đã hủy bị bỏ).
- `WorkerLoop`: **8 passed** (ổn định qua 8 lần chạy liên tiếp).
- Cả dự án (lúc làm bước này): **273 passed, 23 skipped** (không hạ tầng); **288 passed, 8 skipped** (chỉ PostgreSQL, giống CI hiện tại);
  **296 passed, 0 skipped** (PostgreSQL + Redis). `ruff` sạch.
- **Đã phá luật hai lần:** bỏ nhánh `timeout <= 0` thì test "không treo" đỏ; bỏ việc chặn lỗi handler thì test
  worker đỏ; khôi phục thì xanh lại.

### 7.6 Giới hạn (nói thật)

> Viết lúc bước 2d. Nay **đã làm**: repository SQL (mục 9), chặn gửi trùng bằng khóa Lesson và index (mục 8, 10.3c), Redis
> trong CI (PR #24), phiên âm và tách câu (mục 14, 18). **Vẫn còn:** worker chết thì mất phiếu; chưa có luồng retry.

- **(Trạng thái lúc bước 2d — nay đã xử lý, xem [mục 11](#11-đợt-2-bước-2e-4--nối-worker-thật-với-db-đã-triển-khai).)**
  **Worker thật chưa được nối.** `app/worker/__main__.py` vẫn chỉ chờ. Lý do có chủ ý: chưa có
  `JobRepository` SQL, mà bản in-memory là riêng của mỗi tiến trình, nên worker chạy trong Docker sẽ không
  thấy job của API; nối bây giờ chỉ làm worker **nuốt và bỏ** phiếu. Chỉ nối khi có repository SQL (cần chốt
  migration với A).
- Vì vậy luồng đầu-cuối mới chứng minh được **trong một tiến trình** (API và worker dùng chung bộ nhớ), với
  Redis thật ở giữa. Chưa chứng minh được hai tiến trình/hai container.
- **CI hiện chưa có dịch vụ Redis**, nên trong CI các test Redis bị bỏ qua (chỉ 3 test không cần server chạy).
  Cần nhờ A thêm service Redis vào `.github/workflows/ci.yml` và đặt `TEST_REDIS_URL`.
- Phiếu **đã lấy ra khỏi Redis mà worker chết trước khi xử lý** thì mất (`BRPOP` xóa ngay). Muốn không mất cần
  cơ chế xác nhận (ví dụ `BLMOVE` sang danh sách đang xử lý); xếp vào *hướng mở rộng*.
- Handler vẫn chỉ nhận lượt, chưa phiên âm hay tách câu.
- `job.retry()` mới đặt job về `PENDING`; **chưa có use case nào gửi lại command và đưa bài học về
  `PROCESSING`**. Đó là việc của đợt 5 (điều khiển job).
- **Gửi trùng cùng lúc** cho một bài học: trên bản in-memory thử hai lần gửi đồng thời cho đúng 1 job và
  1 phiếu, nhưng đó là do bản in-memory không nhường quyền giữa lúc đọc và ghi. Với SQL thật, "đọc rồi ghi" có
  thể bị xen; cần cập nhật có điều kiện trên bài học (ví dụ chỉ chuyển sang `processing` khi chưa
  `processing`) hoặc ràng buộc duy nhất. **Chưa kiểm chứng**, ghi lại để làm cùng repository SQL.

### 7.7 Câu hỏi vấn đáp có thể gặp

**Hỏi:** Vì sao dùng Redis list mà không dùng Celery?
**Đáp:** Redis đã có trong dự án, tự viết adapter chỉ khoảng chục dòng, dễ giải thích; PLAN ghi Celery là *stack
đề xuất (có thể đổi)*. Nhờ cổng `CommandQueue`, đổi sang Celery chỉ cần thêm một adapter, Command và Handler giữ nguyên.

**Hỏi:** `LPUSH` với `BRPOP` đảm bảo thứ tự gì?
**Đáp:** Vào trước ra trước (FIFO): đẩy vào đầu danh sách, lấy từ cuối.

**Hỏi:** `BRPOP` với timeout 0 có vấn đề gì?
**Đáp:** Redis hiểu là chờ vô hạn, còn cổng của em quy ước 0 là không chờ. Adapter dùng `RPOP` khi timeout <= 0
và có test bảo vệ.

**Hỏi:** Worker xử lý thế nào khi Redis chết?
**Đáp:** Adapter đổi lỗi thành `QueueUnavailableError`; `WorkerLoop` ghi log, chờ rồi thử lại, không thoát.

**Hỏi:** Phiếu hỏng định dạng thì sao?
**Đáp:** Bị bỏ và ghi log, để không chặn các phiếu phía sau.

**Hỏi:** Em kiểm chứng luồng với Redis thật thế nào?
**Đáp:** Test tích hợp bật Redis thật qua `TEST_REDIS_URL`: gửi bằng `SubmitMediaJob`, worker lấy ra và job sang
`DOWNLOADING`. Điểm yếu em tự nêu: mới chạy trong một tiến trình vì chưa có repository SQL.

### 7.8 Test bảo vệ kiến trúc Hexagonal

[test_architecture.py](../backend/tests/test_architecture.py) đọc import của **mọi file** trong `app/domain` và
`app/application` bằng `ast` rồi kiểm tra:

| Tầng | Không được import |
|---|---|
| `domain` | Redis, SQLAlchemy, Celery, FastAPI, Whisper, FFmpeg, yt-dlp; `app.infrastructure`, `app.api`, `app.worker`, **và cả `app.application`** |
| `application` | cùng các công nghệ và tầng adapter ở trên (được import `domain`) |

Vì sao đáng làm: câu "Domain không biết hạ tầng" trong báo cáo trở thành thứ **test chứng minh được**, thay vì
dựa vào lời nói; ai vô tình thêm `import redis` vào Domain sẽ làm test đỏ. Có thêm test để chắc bộ quét thật sự
nhìn thấy vi phạm (kể cả import nằm trong hàm) và không nhầm tên giống nhau. **Đã phá luật:** thêm `import redis`
vào Domain, thêm `app.application` vào Domain, thêm `sqlalchemy` vào Application — mỗi lần test đỏ đúng chỗ.
Bộ quét đọc cả dạng `from app import infrastructure` (tên module nằm ở phần import) và **import tương đối** (`from
...infrastructure import x`, quy về tên tuyệt đối theo vị trí file). Kết quả hiện tại: **9 passed**.
Giới hạn: chỉ kiểm tra import viết trong code, không bắt được import động (`importlib`) hay phụ thuộc gián tiếp.

**Hỏi:** Làm sao em chứng minh Domain độc lập hạ tầng?
**Đáp:** Có test duyệt mọi file của `domain` và `application`, đảm bảo không import Redis, SQLAlchemy,
FastAPI hay tầng adapter; và Domain không import cả Application.

---

### 7.9 Gộp với đợt 1 đã merge

Đợt 2 được viết khi đợt 1 còn đang review, rồi cất tạm (stash). Sau khi PR #15 merge, nhánh `feature/m3-job-worker` được tạo lại
từ `develop` mới và lấy phần đợt 2 ra. Chỉ `PART_C_DESIGN.md` bị conflict (bảng kiến trúc: lấy bản đợt 2 vì đây là lúc chốt Redis list).

Vì `Job` đã thay đổi nhiều qua 9 vòng review (thêm `version`, validate đầu vào), code đợt 2 được soát lại theo luật mới:

- **Lỗi thật, đã sửa:** khi gửi queue thất bại, `SubmitMediaJob` gọi `job.fail()` (tăng `version`) nhưng lệnh `update` chỉ ghi
  `status`/`error`/`error_kind`/`updated_at`, nên bản đã lưu giữ `version` cũ. Đây đúng là kiểu "đổi trạng thái mà không tăng
  `version`" đã bàn ở vòng 6. Test `test_the_stored_failed_job_keeps_the_version_the_entity_reached` đỏ trước, sửa xong xanh.
- **Hợp đồng `claim`:** docstring ghi rõ `claim` phải tăng `version` giống `Job.start()` trong bộ nhớ (bản SQL khóa dòng, gọi `Job.start()` trên entity rồi ghi `version` của entity xuống DB). Thêm test
  canh `test_a_claim_records_one_change_like_job_start` (bản in-memory đúng sẵn nên test xanh ngay; nó dành cho adapter SQL sau này).

- **Theo tài liệu đã chốt ở PR #15**, ba chỗ code đợt 2 viết theo tài liệu cũ đã được sửa (mỗi chỗ có test đỏ trước):
  1. Quy tắc **404 thay vì 403**: bài học riêng tư của người khác giờ là `LessonNotFoundError`, chỉ bài công khai mới
     là `ForbiddenError`, giống `manage_lessons` của A.
  2. "Đã có job đang chạy" giờ là `JobAlreadyRunningError` (`JOB_ALREADY_RUNNING`, 409 theo contract), không để
     `InvalidLessonError` (400) của `mark_processing` lọt ra.
  3. `ProcessMediaCommand` và bộ giải mã Redis chỉ nhận `attempt` là số nguyên thật: bỏ `int(...)`, vốn đọc `true`,
     `2.5`, `"3"` thành số. Cùng luật với `Job`.
  4. Lần ghi khi gửi queue thất bại giờ là **cập nhật có điều kiện** (`JobRepository.fail_pending`) như design yêu cầu:
     job bị xóa trong lúc đó không còn gây `KeyError`, job vừa bị hủy không bị ghi đè thành `FAILED`. Điểm này do một
     reviewer độc lập tìm ra và tái hiện bằng code.

- **Review của Codex (đọc chỉ, rồi Claude kiểm lại bằng code):**
  1. *Lỗi chặn, đúng và còn rộng hơn báo cáo:* thông điệp có `job_id` là số, `true`, mảng hay object làm `UUID()` ném
     `AttributeError`, lỗi này lọt qua bộ giải mã và **giết worker**. Bộ giải mã giờ kiểm `job_id` là chuỗi trước khi gọi
     `UUID()`, nên thông điệp đó bị bỏ như mọi thông điệp rác. Test tái hiện đúng kịch bản của Codex qua `WorkerLoop`.
  2. *Thêm lớp phòng thủ (Claude đề xuất khi kiểm):* `WorkerLoop` đã bọc lỗi bất ngờ của handler nhưng chưa bọc lỗi bất
     ngờ của `receive`. Giờ lỗi đó được ghi log kèm traceback và chờ như khi queue sập, worker không thoát. Mutation: gỡ
     lớp này thì 2 test mới đỏ.
  3. *Tài liệu:* sơ đồ mục 5.2 vẽ "cập nhật Lesson FAILED" vô điều kiện; giờ chỉ commit khi `fail_pending` trả về `Job` (khác `None`), và
     bước kiểm tra ghi đủ 404/403/409.
  Codex vòng 2 xác nhận cả ba điểm, không thấy lỗi mới.

- **Review độc lập thứ hai** (5 điểm, Claude tái hiện được cả 5 bằng code):
  1. `InMemoryJobRepository.update` ghi dở khi gặp trường lạ, và còn **bỏ qua validate của `Job`** (ghi được `status="DONE"`
     dạng chuỗi, `cancel_requested="yes"`). Giờ dựng `Job` mới rồi mới thay, sai thì không đổi gì.
  2. Guide nói "`save` lại thì cập nhật", trái hợp đồng `save` = insert. Giờ `save` trùng id bị từ chối; luật này bắt luôn
     hai test đang dùng `save` để ghi đè (đã chuyển sang `update`).
  3. Byte không phải UTF-8 làm `receive` ném `UnicodeDecodeError` (trông như queue sập). Giờ bị bỏ và ghi cảnh báo.
  4. Test kiến trúc bỏ sót `from app import infrastructure` và import tương đối. Đã xử lý cả hai, có test cho bộ quét.
  5. "Redis giao trùng, hai worker cùng bốc" sai với Redis list (`BRPOP` lấy và xóa nguyên tử); trùng là do publish hai lần.
  Codex vòng 3: `update` còn cho đổi `id` (lưu dưới khóa cũ, đọc bằng id nào cũng sai). Giờ các trường định danh
  (`id`, `lesson_id`, `owner_id`, `created_at`) không cập nhật được; test đỏ trước.

- **Review độc lập vòng tiếp theo** (3 điểm, đều tái hiện được). Gốc chung của hai điểm đầu: repository cho người gọi
  **ghi trạng thái job tùy ý**. `update(id, {"status": DONE})` nhảy `PENDING → DONE` mà `version` đứng yên, và
  `fail_pending(job)` nhận cả một `Job` nên đổi được cả `owner_id`. Cách sửa ở gốc, không vá từng chỗ: `update` từ chối
  mọi trường trạng thái; `fail_pending(job_id, attempt, reason, kind)` nhận giá trị thô và tự gọi `job.fail()` trên bản
  sao của job đang lưu, giống `claim` gọi `start()`. Đây cũng là cách adapter SQL phải viết. Điểm thứ ba: JSON lồng quá
  sâu làm `json.loads` ném `RecursionError`, giờ bị bỏ như mọi thông điệp hỏng. Mutation: cho `fail_pending` ghi tay các
  trường thay vì gọi `fail()` thì test đỏ (thiếu `version`).

Số liệu hiện tại: không hạ tầng **722 passed, 33 skipped**; có PostgreSQL + Redis thật **755 passed**; `ruff` sạch.

## 8. Đợt 2, bước 2e-1 — Bảng `jobs`: model + migration `0004` (ĐÃ TRIỂN KHAI)

### 8.1 Mục đích và vị trí

Từ đầu đợt 2, `Job` chỉ được lưu trong bộ nhớ (`InMemoryJobRepository`). Bước này tạo **bảng thật** trong PostgreSQL
để bước sau viết `JobRepository` bằng SQL. Nằm hoàn toàn ở **Infrastructure** (adapter đầu ra): Domain và Application
không biết bảng này tồn tại.

| Thành phần | File | Vai trò |
|---|---|---|
| `JobModel` | [job_model.py](../backend/app/infrastructure/database/models/job_model.py) | mô tả bảng `jobs` cho SQLAlchemy (code đọc/ghi qua nó) |
| Migration `0004_jobs` | [20261201_0004_create_jobs.py](../backend/alembic/versions/20261201_0004_create_jobs.py) | lệnh tạo/xóa bảng thật trong DB |

### 8.2 Schema (đã chốt với A ở PR #15)

| Cột | Kiểu | Vì sao |
|---|---|---|
| `id` | UUID, khóa chính | id do Domain sinh (`Job.create`), như `lessons` |
| `lesson_id` | UUID NOT NULL, FK `lessons.id` **ON DELETE CASCADE** | luồng là tạo bài học trước rồi mới có job; xóa bài học thì xóa luôn job |
| `owner_id` | UUID NOT NULL, FK `users.id` ON DELETE CASCADE | giống `lessons.owner_id` |
| `status`, `error_kind` | `String(20)` | không dùng ENUM của Postgres: thêm trạng thái sau này không cần `ALTER TYPE` |
| `attempt`, `max_attempts`, `version` | Integer NOT NULL | `version` dùng cho thứ tự sự kiện và khóa lạc quan |
| `error` | Text NULL | lý do lỗi |
| `cancel_requested` | Boolean NOT NULL | cờ hủy của State pattern |
| `created_at`, `updated_at` | timestamptz NOT NULL | **không** có `onupdate`: entity tự đóng dấu `updated_at` cùng lúc tăng `version` |

**Không có cột `progress`:** tiến độ nằm ở Redis; `status` mới là sự thật bền.

**Partial unique index** `uq_jobs_one_running_per_lesson` trên `lesson_id` với điều kiện
`status NOT IN ('DONE', 'FAILED', 'CANCELLED')`: mỗi bài học tối đa **một** job đang chạy, chặn ngay ở DB nên hai request
đến cùng lúc cũng không lọt. Viết dạng **phủ định** (theo góp ý của A) để trạng thái đang chạy thêm sau này (ví dụ
`ALIGNING`) tự được tính, luật không âm thầm mất hiệu lực.

### 8.3 Chuỗi migration

```mermaid
flowchart LR
    m3["0003_lessons_sentences"] --> m5["0005_lesson_visibility (A)"] --> m4["0004_jobs (C)"]
```

Số `0004` để dành cho C, nhưng `0005` của A merge trước. Theo thỏa thuận ghi trong file `0005`, `0004` đặt
`down_revision = "0005_lesson_visibility"`. Tên số không theo thứ tự, nhưng chuỗi chỉ có **một head**; hai head thì
`alembic upgrade head` sẽ lỗi.

### 8.4 Cách viết lại từ đầu

1. Test chuỗi migration (không cần DB): `ScriptDirectory.get_heads() == ["0004_jobs"]`, `down_revision` là `0005`.
2. Test tích hợp: xóa schema, chạy `alembic upgrade head` **thật** (subprocess), rồi kiểm index, CASCADE, so model với
   bảng, và `downgrade`/`upgrade` lại.
3. Viết `JobModel` (kế thừa `Base`, khai báo index bằng `Index(..., unique=True, postgresql_where=...)`), đăng ký trong
   `models/__init__.py` để Alembic thấy.
4. Viết migration: `op.create_table` với đủ cột và FK, `op.create_index` cho từng index; `downgrade` xóa ngược lại.

### 8.5 Kiểm chứng

```bash
cd backend
python -m pytest tests/test_migration_chain.py
TEST_DATABASE_URL=postgresql+asyncpg://test:test@localhost:55432/test python -m pytest tests/integration/test_jobs_migration.py
```

Kết quả: **10 passed** (2 không cần DB + 8 trên PostgreSQL 16 thật). Test quan trọng nhất là
`test_the_model_agrees_with_the_migration`: dùng chính bộ so sánh autogenerate của Alembic, yêu cầu không có khác biệt
nào giữa `JobModel` và bảng do migration tạo ra.

**Đã thử phá ba lần, mỗi lần test đỏ đúng chỗ:** đổi index sang danh sách dương (`IN ('PENDING', ...)`) thì test "trạng
thái mới tính là đang chạy" đỏ; bỏ `ON DELETE CASCADE` thì test xóa bài học và test so model đỏ; đổi `error_kind` của
model thành `String(40)` thì test so model đỏ.

Toàn dự án: không hạ tầng **724 passed, 41 skipped**; có PostgreSQL + Redis thật **765 passed**.

### 8.6 Giới hạn

- Test migration xóa và dựng lại schema `public`, nên chỉ chạy trên DB thử nghiệm (`TEST_DATABASE_URL`).
- CI dùng PostgreSQL 17, máy local dùng 16; partial index và CASCADE là tính năng có từ lâu nên không khác biệt, nhưng
  chưa chạy riêng trên 17 ở máy local.
- Lúc làm bước này chưa có `JobRepository` SQL (đã làm ở bước 2e-2, mục 9).

### 8.7 Câu hỏi vấn đáp có thể gặp

**Hỏi:** Vì sao chặn "một job đang chạy" bằng index ở DB mà không kiểm tra bằng code?
**Đáp:** Kiểm bằng code (`SELECT` rồi `INSERT`) vẫn có khe hở: hai request đến cùng lúc đều thấy "chưa có" rồi cùng chèn.
Unique index do DB bảo đảm nguyên tử, nên request thứ hai luôn bị từ chối; repository sẽ đổi lỗi đó thành
`JobAlreadyRunningError` (409).

**Hỏi:** Vì sao migration số 0004 lại chạy sau 0005?
**Đáp:** Số 0004 được giữ chỗ cho C, nhưng A merge 0005 trước. Alembic không xếp theo số mà theo `down_revision`, nên
0004 trỏ vào 0005 để chuỗi chỉ có một head.

**Hỏi:** Làm sao em chắc model khớp với bảng thật?
**Đáp:** Có test chạy migration thật rồi dùng bộ so sánh của Alembic giữa `JobModel` và DB; có khác biệt là test đỏ.

## 9. Đợt 2, bước 2e-2 — `SqlAlchemyJobRepository` (ĐÃ TRIỂN KHAI)

### 9.1 Mục đích và vị trí

Adapter đầu ra thật cho cổng `JobRepository`, ở **Infrastructure**:
[sqlalchemy_job_repository.py](../backend/app/infrastructure/database/repositories/sqlalchemy_job_repository.py). Đây là nơi
**duy nhất** biết bảng `jobs`; phía trên chỉ thấy `Job`. Cùng hợp đồng với `InMemoryJobRepository`, nên Application
không cần đổi một dòng khi thay bản giả bằng bản thật (đó chính là lợi ích của Repository pattern + Hexagonal).

*Sơ đồ ở thời điểm 2e-2. Sau đó cổng có thêm `find_by_id_for_owner` (A), `advance`, `fail_running` (đợt 3) và `complete` (đợt 4).*

```mermaid
classDiagram
    class JobRepository {
        <<port (Domain)>>
        +save() find_by_id() find_by_owner() update() delete()
        +claim(job_id, attempt)
        +fail_pending(job_id, attempt, reason, kind)
    }
    class InMemoryJobRepository { dict + deepcopy }
    class SqlAlchemyJobRepository { AsyncSession, bảng jobs }
    JobRepository <|.. InMemoryJobRepository
    JobRepository <|.. SqlAlchemyJobRepository
    SqlAlchemyJobRepository ..> JobModel
    SqlAlchemyJobRepository ..> Job : dựng lại và gọi start()/fail()
```

### 9.2 Bốn quyết định đáng nói khi vấn đáp

1. **Chỉ `flush`, không `commit`** (giống repository của A). Người gọi quyết ranh giới transaction (bước 2e-3, 2e-4).
2. **`claim` / `fail_pending` = khóa dòng + hành động của `Job`.** `SELECT ... WHERE id AND status='PENDING' AND
   attempt=:a FOR UPDATE` khóa dòng; repository dựng `Job`, gọi `start()` hoặc `fail()`, ghi lại. Luật State và việc
   tăng `version` vẫn nằm trong `Job`, không viết lại bằng SQL.
3. **`save` chạy trong savepoint** (`begin_nested`). Vi phạm partial index → `JobAlreadyRunningError` (409); trùng khóa
   chính → `ValueError` (như bản in-memory). Savepoint giúp transaction của người gọi vẫn dùng tiếp được.
4. **Dòng DB hỏng** (bị `Job.__post_init__` từ chối) → ghi log mức error kèm `job_id`, ném `CorruptJobDataError`. Lỗi
   này **không phải** `DomainError`, nên API trả 500 (lỗi phía server) chứ không trả 400. Repository đưa **giá trị thô**
   của cột cho `Job` (không tự đổi sang enum): `Job` đã ép kiểu và kiểm tra, nên chỉ có một bộ luật đọc dữ liệu. Bản đầu
   tự đổi `error_kind` bằng `if model.error_kind`, nên chuỗi rỗng bị đọc thành "không có lỗi" và dòng hỏng lọt qua
   (Codex tìm ra; test với `error_kind = ''`, `status = ''`, `FAILED` thiếu loại lỗi).

Bản in-memory cũng được thêm luật "một job đang chạy mỗi bài học" giống partial index, để test chạy trên bản giả nói
đúng về bản thật.

### 9.3 Vì sao hai worker không cùng thắng

```mermaid
sequenceDiagram
    participant A as Worker A
    participant DB as PostgreSQL
    participant B as Worker B
    A->>DB: SELECT ... status='PENDING' FOR UPDATE (khóa dòng)
    B->>DB: SELECT ... status='PENDING' FOR UPDATE
    Note over B,DB: B phải chờ khóa của A
    A->>A: job.start() (DOWNLOADING, version+1)
    A->>DB: UPDATE + COMMIT (nhả khóa)
    DB-->>B: kiểm lại WHERE: status giờ là DOWNLOADING
    DB-->>B: không có dòng nào → claim trả None
```

### 9.4 Cách viết lại từ đầu

1. Test tích hợp trước (PostgreSQL thật): lưu rồi đọc lại bằng hệt; trùng id; job thứ hai đang chạy → 409; `update`
   từ chối trường lạ/định danh/trạng thái; `claim` tăng `version`; worker thứ hai chờ khóa rồi thua; `fail_pending`;
   dòng hỏng → `CorruptJobDataError`.
2. `_to_entity(model)`: dựng `Job` từ cột (chuỗi → enum); bắt `InvalidJobError` → `CorruptJobDataError`.
3. `_write(model, job)`: chép mọi trường không phải định danh từ entity sang cột.
4. `_lock_pending(job_id, attempt)`: `select(...).where(...).with_for_update()`.
5. `claim` / `fail_pending`: khóa → dựng `Job` → gọi hành động → `_write` → `flush`.
6. `save`: `begin_nested()` + `add` + `flush`; đổi `IntegrityError` theo tên ràng buộc.

### 9.5 Kiểm chứng

```bash
cd backend
TEST_DATABASE_URL=postgresql+asyncpg://test:test@localhost:55432/test \
  python -m pytest tests/integration/test_sqlalchemy_job_repository.py
```

Kết quả: **20 passed**. Toàn dự án: không hạ tầng **728 passed, 61 skipped**; có PostgreSQL + Redis thật
**789 passed**.

**Đã thử phá bốn lần:** bỏ `FOR UPDATE`, cho `claim` gán `status` thay vì gọi `job.start()`, bỏ savepoint, bỏ bước đổi
lỗi dòng hỏng. Mỗi lần có test đỏ đúng chỗ.

**Một bài học khi viết test:** test đầu tiên cho "hai worker tranh nhau" dùng `asyncio.gather` năm worker và **vẫn xanh
khi bỏ khóa**: các coroutine không thật sự chen vào nhau đúng lúc. Test đua ngẫu nhiên không đáng tin. Đã thay bằng test
có **thứ tự cố định**: A claim và giữ transaction; B phải đứng chờ; A commit; B nhận `None`. Có khóa thì xanh 3/3 lần,
bỏ khóa thì đỏ 3/3 lần.

### 9.6 Giới hạn

- Lúc làm bước này, repository chưa được dùng ngoài test. Đã nối ở bước 2e-3 (use case, mục 10) và 2e-4 (worker thật
  dựng nó trong `SessionPerCommandHandler`, mục 11).
- Đổi `IntegrityError` dựa vào tên ràng buộc trong thông báo lỗi của PostgreSQL; nếu đổi tên index thì phải sửa hằng số
  `ONE_RUNNING_JOB_INDEX` (test 409 sẽ báo).
- `CorruptJobDataError` chưa được map riêng ở API; hiện rơi vào handler lỗi chung (500), đúng ý nhưng chưa có mã riêng.

### 9.7 Câu hỏi vấn đáp có thể gặp

**Hỏi:** Sao không viết `claim` bằng một câu `UPDATE ... WHERE status='PENDING'` cho gọn?
**Đáp:** Làm được và cũng nguyên tử, nhưng khi đó luật "bắt đầu job" (đổi trạng thái, tăng `version`, đóng dấu thời
gian) bị viết lại bằng SQL, tách khỏi `Job`. Khóa dòng rồi gọi `job.start()` giữ luật ở một chỗ duy nhất.

**Hỏi:** Dòng DB hỏng thì người dùng thấy gì?
**Đáp:** Lỗi 500, vì đó là lỗi phía server; log có `job_id` để người vận hành lần ra. Nếu để `InvalidJobError` lọt ra,
API sẽ trả 400 như thể người dùng gửi sai.

**Hỏi:** Vì sao `save` cần savepoint?
**Đáp:** Lỗi ràng buộc làm hỏng cả transaction của PostgreSQL. Savepoint chỉ hủy phần insert hỏng, transaction của
người gọi vẫn tiếp tục được.

## 10. Đợt 2, bước 2e-3 — Ranh giới transaction: `UnitOfWork` (ĐÃ TRIỂN KHAI)

### 10.1 Vấn đề

Redis và PostgreSQL là **hai hệ thống riêng**. Trước bước này, `SubmitMediaJob` lưu job rồi gửi command vào Redis, còn
commit xảy ra ở cuối request. Một worker nhanh lấy command ngay, đọc job bằng **session riêng** (chỉ thấy dữ liệu đã
commit), không thấy job → `claim` trả `None` → command bị bỏ → job kẹt `PENDING` mãi. Bản in-memory không có transaction
nên không bao giờ lộ lỗi này.

### 10.2 Cách giải: cổng `UnitOfWork`

| Thành phần | Tầng | Vai trò |
|---|---|---|
| [`UnitOfWork`](../backend/app/application/ports/unit_of_work.py) | Application (cổng) | `commit()` ("làm cho những gì đã lưu trở nên bền và người khác thấy được") và `rollback()` (hoàn tác giao dịch bù trừ dở dang) |
| [`InMemoryUnitOfWork`](../backend/app/infrastructure/memory/in_memory_unit_of_work.py) | Infrastructure (giả) | đếm `commits` và `rollbacks` để test biết **lúc nào** use case commit hoặc hoàn tác |
| [`SqlAlchemyUnitOfWork`](../backend/app/infrastructure/database/unit_of_work.py) | Infrastructure (thật) | `session.commit()` / `session.rollback()` trên session mà các repository dùng chung |

Đây là **Unit of Work pattern** rút gọn: use case quyết định *khi nào* công việc phải bền vững (hoặc hoàn tác), nhưng không biết session
hay SQL là gì (đúng Hexagonal).

```mermaid
sequenceDiagram
    participant S as SubmitMediaJob
    participant DB as PostgreSQL (qua repository + UoW)
    participant Q as Redis
    participant W as Worker (session riêng)
    S->>DB: lưu Job (PENDING), cập nhật Lesson (PROCESSING)
    S->>DB: uow.commit()
    S->>Q: publish(ProcessMediaCommand)
    alt publish thành công
        W->>Q: nhận command
        W->>DB: claim (thấy job vì đã commit)
    else QueueUnavailableError
        S->>DB: lessons.lock(lesson_id) (khóa Lesson trước để tránh deadlock với DELETE CASCADE)
        S->>DB: fail_pending(job_id, attempt, lý do, TRANSIENT) (chỉ khi Lesson còn)
        alt fail_pending trả về Job
            S->>DB: cập nhật Lesson FAILED + uow.commit()
        else Lesson đã bị xóa, hoặc job đã đổi
            S->>DB: uow.rollback() (nhả khóa ngay)
        end
        S-->>S: ném lại QueueUnavailableError
    end
```

### 10.3 Thêm một lỗi chỉ lộ ra trên DB thật

Test tích hợp còn bắt được lỗi thứ hai: `SubmitMediaJob` gửi `updated_at` khi cập nhật bài học. `SqlAlchemyLessonRepository`
của A **không nhận** trường này (bảng `lessons` tự đóng dấu bằng `onupdate`), còn bản in-memory nhận mọi trường. Nối API
thật thì mọi lần gửi job sẽ chết vì `KeyError`. Đã bỏ `updated_at` khỏi lệnh cập nhật bài học, theo đúng quy ước của A.

### 10.3b Deadlock khi xóa bài học trong lúc ghi bù (review toàn đợt 2)

Bản đầu khóa **Job** (`fail_pending`) rồi mới cập nhật **Lesson**. Xóa bài học thì ngược lại: khóa Lesson, rồi CASCADE
cần khóa Job. Hai giao dịch chen nhau đúng lúc thì PostgreSQL báo `deadlock detected` và hủy một bên (một request lỗi
500). Đã tái hiện **cố định** bằng một repository bọc ngoài cho bên xóa chạy đúng lúc bên kia đang giữ khóa Job.

Sửa: luôn khóa theo **một thứ tự Lesson → Job**, giống CASCADE. Ghi bù gọi `lessons.lock(lesson_id)` (`SELECT … FOR UPDATE`)
trước `fail_pending`; không có gì để ghi thì `uow.rollback()` để nhả khóa ngay. Hàm `lock()` là **phần thêm vào cổng
`LessonRepository` của A** (cùng hai adapter): đã ghi vào `PART_C_DESIGN.md` mục A ↔ C và cần A review trong PR.
Test của `lock()` nằm cạnh test repository bài học của A; bỏ `FOR UPDATE` thì cả test đó lẫn test deadlock đều đỏ.

Phần sửa do một agent khác (Antigravity) viết rồi Claude kiểm lại: giữ cách khóa Lesson trước; bổ sung `rollback()`
(bản đó bỏ trống nhánh không ghi gì và xóa hai phép kiểm `rollbacks == 1`); gỡ phần đổi `StaleDataError` → `KeyError`
trong `update` của A, vì đã khóa Lesson trước nên không có đường đi nào tới đó (không test được, không cần).

### 10.3c Xóa bài học giữa lúc đọc và lúc tạo job (review độc lập đợt 2)

Bản trước `execute()` đọc bài học bằng `find_by_id()` (không khóa) rồi mới chèn `Job`. Nếu request xóa bài học commit
**chen giữa** hai bước, lệnh chèn job vi phạm khóa ngoại `jobs_lesson_id_fkey` → `IntegrityError` → **500**, thay vì 404.
Đã tái hiện cố định bằng `DeletesTheLessonAfterTheFirstRead` (cho session khác xóa ngay sau lần đọc đầu) trong
[test_submit_media_job_sql.py](../backend/tests/integration/test_submit_media_job_sql.py): đỏ đúng lỗi khóa ngoại.

Sửa: đọc bằng `lessons.lock(lesson_id)` ngay từ đầu. Bên xóa phải chờ ta commit, rồi CASCADE xóa luôn job (test kiểm
còn 0 bài học, 0 job). Nếu bên xóa thắng trước, `lock()` trả `None` → nhánh 404 sẵn có. Cùng lúc giữ thứ tự Lesson → Job
và tuần tự hóa hai request tạo job cho cùng bài học. Toàn dự án sau sửa: **814 passed** (PostgreSQL + Redis thật).

**Hỏi:** Sao không bắt `IntegrityError` rồi đổi thành 404?
**Đáp:** Đó là chữa triệu chứng ở adapter và phải đoán tên ràng buộc. Khóa dòng bài học ngăn cuộc đua xảy ra, dùng lại
đúng nhánh 404 có sẵn.

### 10.4 Cách viết lại từ đầu

1. Test unit: một queue giả ghi lại `uow.commits` **lúc** `publish` được gọi; phải bằng 1. Queue hỏng thì commit 2 lần
   (job, rồi lỗi) **nếu** `fail_pending` trả về job; nếu nó trả `None` (job đã bị xóa hoặc đổi), chỉ có lần commit đầu
   rồi ném lại lỗi queue. Yêu cầu bị từ chối thì 0 lần.
2. Test tích hợp: một queue giả đóng vai worker nhanh, ngay khi `publish` thì mở **session khác** và `claim`; phải tìm thấy job.
3. Viết cổng `UnitOfWork(ABC)` với `commit()` và `rollback()`, hai adapter, thêm tham số `uow` vào `SubmitMediaJob`.
4. Trong `execute`: `lessons.lock(lesson_id)` → kiểm 404/403/409 → `save` job → cập nhật bài học → `commit()` → `publish`. Trong nhánh lỗi: `lessons.lock(lesson.id)` → nếu còn bài học thì `fail_pending` → trả về `Job` mới cập nhật bài học `FAILED` và `commit()` → ném lại lỗi.

### 10.5 Kiểm chứng

Test được viết khi use case **đã nhận** `UnitOfWork` nhưng **chưa gọi** `commit()`: đỏ đúng vì lỗi thật (worker không thấy
job). Sửa xong thì xanh. **Đã thử phá:** đổi thứ tự thành commit **sau** khi gửi thì 3 test đỏ, gồm test worker thật trên
PostgreSQL.

Toàn dự án: không hạ tầng **731 passed, 63 skipped**; có PostgreSQL + Redis thật **794 passed**.

### 10.6 Giới hạn

> Nay **đã có** endpoint `POST /lessons/{id}/jobs` gọi `SubmitMediaJob` (PR #29 của A).

- Nếu tiến trình chết **giữa** `commit()` và `publish`, job đã commit nhưng không có command: kẹt `PENDING`. Cách triệt để
  là transactional outbox (ghi command vào bảng trong cùng transaction rồi một tiến trình khác chuyển sang Redis); thiết
  kế xếp nó vào *hướng mở rộng*. Khoảng hở này hẹp hơn nhiều so với trước (trước đây lỗi xảy ra **mỗi lần** worker nhanh).
- Chưa có endpoint gọi `SubmitMediaJob`; khi có, API truyền `SqlAlchemyUnitOfWork(session)` cùng session với các repository.

### 10.7 Câu hỏi vấn đáp có thể gặp

**Hỏi:** Vì sao phải commit trước khi gửi command?
**Đáp:** Worker đọc job bằng session riêng, chỉ thấy dữ liệu đã commit. Gửi trước khi commit thì worker có thể không thấy
job và bỏ command.

**Hỏi:** Sao use case không gọi thẳng `session.commit()`?
**Đáp:** Application không được biết SQLAlchemy. Cổng `UnitOfWork` cho use case nói "lúc này phải bền vững" mà không biết
cách làm; adapter SQL mới gọi `session.commit()`.

**Hỏi:** Còn trường hợp nào job vẫn kẹt `PENDING` không?
**Đáp:** Có, nếu tiến trình chết đúng giữa commit và publish. Giải triệt để cần transactional outbox, em ghi là hướng mở rộng.

## 11. Đợt 2, bước 2e-4 — Nối worker thật với DB (ĐÃ TRIỂN KHAI)

> **Cập nhật đợt 3 (bước 3c):** `SessionPerCommandHandler` mô tả dưới đây đã bị xóa. Nó bọc cả command trong **một**
> transaction, ổn khi chỉ `claim`, nhưng sẽ giữ khóa dòng suốt lúc phiên âm. Thay bằng cổng `JobTransactions`: mỗi lần
> đổi trạng thái một transaction ngắn (mục 14). Phần còn lại của mục này giữ để hiểu lịch sử thiết kế.

### 11.1 Mục đích và vị trí

`python -m app.worker` giờ là worker thật: lấy command từ Redis, mỗi command một **session DB riêng**, `claim` job trong
một transaction ngắn và commit ngay. Với bước này, đợt 2 đạt điều kiện nghiệm thu trong design: **tạo job trả ID, worker
nhận job, đọc lại trạng thái**.

| Thành phần | File | Vai trò |
|---|---|---|
| `SessionPerCommandHandler` | `session_per_command.py` (đã xóa ở đợt 3) | mỗi command: mở session từ `get_session_factory()`, `session.begin()` (tự commit khi xong, rollback khi lỗi), chạy `ProcessMediaHandler` + `SqlAlchemyJobRepository` |
| `build_worker(...)` | [__main__.py](../backend/app/worker/__main__.py) | **composition root**: ráp `RedisCommandQueue` + `SessionPerCommandHandler` thành `WorkerLoop` |
| `main()` | [__main__.py](../backend/app/worker/__main__.py) | đọc cấu hình, gọi `build_worker`, chạy tới khi có SIGINT/SIGTERM, đóng Redis và engine |
| `CommandHandler` | [loop.py](../backend/app/worker/loop.py) | `Protocol`: vòng lặp chỉ cần "thứ có `handle(command)`", nên vẫn không biết DB |

Theo thỏa thuận với A: worker **không** dùng `get_db()` (dependency của FastAPI, gắn với vòng đời request), và mỗi lần
đổi trạng thái là một transaction ngắn, để hủy/retry không bị chặn sau cả phút phiên âm.

```mermaid
sequenceDiagram
    participant W as WorkerLoop
    participant Q as Redis
    participant H as SessionPerCommandHandler
    participant DB as PostgreSQL
    W->>Q: receive (BRPOP, tối đa 4 giây)
    Q-->>W: ProcessMediaCommand
    W->>H: handle(command)
    H->>DB: session mới + BEGIN
    H->>DB: claim: SELECT ... FOR UPDATE, job.start(), UPDATE
    H->>DB: COMMIT (khi khối session.begin() kết thúc)
    H-->>W: job đã DOWNLOADING (hoặc None nếu phiếu cũ/trùng)
```

### 11.2 Hai lỗi chỉ lộ ra khi chạy tiến trình thật

Test tích hợp đều xanh, nhưng chạy thử `python -m app.worker` lộ ra hai lỗi (test dùng `poll_seconds=1` và `run_once()`
nên không thấy):

1. **Worker rảnh bị tưởng là Redis sập.** redis-py 8 đặt sẵn **timeout đọc socket 5 giây** cho mỗi kết nối. `BRPOP` chờ
   từ 5 giây trở lên luôn ra `TimeoutError`, bị đổi thành `QueueUnavailableError`: hàng đợi rỗng là ghi cảnh báo rồi nghỉ
   thêm 5 giây. Sửa: mỗi lần `BRPOP` chờ tối đa `MAX_BLOCK_SECONDS = 4`; rỗng thì trả `None` và vòng lặp hỏi lại.
2. **SIGTERM không dừng được worker kịp.** `run()` chỉ kiểm cờ dừng giữa các bước; lúc đang nghỉ sau sự cố thì không ai
   đánh thức. `docker compose stop` chỉ chờ 10 giây rồi giết hẳn. Sửa: nghỉ bằng `asyncio.wait_for(stop.wait(), ...)`,
   có lệnh dừng là thức ngay.

Mỗi lỗi có test đỏ trước (Redis thật: chờ 6 giây trên hàng rỗng phải trả `None`; vòng lặp: đang nghỉ 30 giây mà dừng
phải xong trong 1 giây). Chạy lại tiến trình thật: rảnh 7 giây không cảnh báo, SIGTERM dừng trong khoảng 2 giây.

### 11.3 Cách viết lại từ đầu

1. Test đầu-cuối (PostgreSQL + Redis thật): gửi job qua `SubmitMediaJob` thật, `build_worker(...).run_once()`, session
   khác đọc lại thấy `DOWNLOADING`, `version` 2. Thêm ca command bị gửi hai lần: lần hai bị bỏ, job không đổi.
2. Viết `SessionPerCommandHandler` **chưa** có `session.begin()` để thấy test đỏ (session khác vẫn thấy `PENDING`), rồi
   thêm `session.begin()`.
3. Viết `build_worker(session_factory, redis, queue_name, poll_seconds)` và `main()`; tín hiệu dừng qua
   `install_stop_handlers` (`loop.add_signal_handler`, Windows thì lùi về `signal.signal`).
4. Đổi kiểu tham số `handler` của `WorkerLoop` thành `Protocol` `CommandHandler`.

### 11.4 Kiểm chứng và cách demo

Toàn dự án: không hạ tầng **732 passed, 69 skipped**; có PostgreSQL + Redis thật **801 passed**.

Demo bằng tiến trình thật (đã chạy): khởi động `python -m app.worker`, gửi một job qua `SubmitMediaJob` với repository
SQL và Redis thật; log worker in `started job <id> (attempt 1)` (từ mục 17.16 câu này đổi thành `handled job …: now …`), đọc lại job thấy `DOWNLOADING`, `version 2`. Với Docker:
container API chạy `alembic upgrade head` lúc khởi động (tạo bảng `jobs`), container worker chạy `python -m app.worker`.

### 11.5 Giới hạn

> Viết lúc đợt 2. Nay **đã làm**: phiên âm và tách câu tới `DONE` (mục 14, 18), endpoint gửi job (PR #29), Redis trong CI
> (PR #24). Worker mặc định từng dùng media giả (từ PR #76 là media thật, mục 21). **Vẫn còn lúc đó:** job kẹt khi worker chết, chưa có hàng "thư chết" (đợt 5).

- Worker mới **nhận lượt** (`PENDING → DOWNLOADING`); tải media, phiên âm, tách câu là đợt 3, 4. Job sẽ đứng ở
  `DOWNLOADING` cho tới khi có các bước đó.
- Chưa có endpoint gọi `SubmitMediaJob` (`POST /lessons` đổi sang 202 là breaking change với E, chờ `MediaSource` của B).
- Job kẹt nếu worker chết giữa chừng (đã `claim` nhưng chưa xong): cần cơ chế phát hiện job treo (`GET /admin/jobs` ở
  contract mục 4.4), chưa làm.
- CI chưa có dịch vụ Redis, nên trên CI các test cần Redis bị bỏ qua cho tới khi A thêm vào.
- Dòng job hỏng (`CorruptJobDataError`) thì command bị **bỏ** với một log `ERROR` (vòng review 4). Một command lỗi mọi
  lần vì nguyên nhân **khác** vẫn quay lại hàng đợi mỗi lần back-off, cho tới khi có người sửa (chưa có bộ đếm số lần /
  hàng "thư chết" — đợt 5).

### 11.5b Ba lỗi từ review PR #23 (đã sửa)

1. **Handler lỗi làm mất command.** `BRPOP` đã lấy command ra khỏi Redis; bản cũ chỉ log rồi đi tiếp, nên một lần
   PostgreSQL khởi động lại là job kẹt `PENDING` mãi, bài học kẹt `processing`. Sửa: `WorkerLoop` **đẩy command trở lại**
   cuối hàng đợi (`publish`) rồi **nghỉ back-off** như khi queue hỏng (bước `HANDLER_FAILED`). Test:
   `test_a_handler_failure_puts_the_command_back_on_the_queue` (đỏ trước) và `test_running_backs_off_after_a_handler_failure`
   (bỏ back-off thì đỏ).
2. **Windows không có `add_signal_handler`** (`NotImplementedError`), mà README hướng dẫn chạy worker local. Sửa:
   `install_stop_handlers` thử `add_signal_handler`, lỗi thì dùng `signal.signal` + `call_soon_threadsafe(stop.set)`.
   Test: [test_worker_signals.py](../backend/tests/test_worker_signals.py) (bỏ nhánh dự phòng thì đỏ).
3. **`BRPOP` với timeout dưới 1 ms.** Redis cắt timeout về mili-giây nguyên; ra 0 nghĩa là **chờ mãi**. Phần còn lại cực nhỏ
   do lệch lịch có thể rơi vào đó. Sửa: còn dưới `MIN_BLOCK_SECONDS = 0.01` thì trả `None`. Ghi chú trung thực: trên Redis
   8.10 local, timeout 0,0004 s **không** treo (trả ngay); chưa kiểm trên `redis:7-alpine` của Compose. Ngưỡng này không
   tốn gì nên vẫn thêm.

**Vòng review thứ hai (sửa tiếp ba điểm trên):**

- **Đẩy lại cũng có thể lỗi.** Handler lỗi đúng lúc Redis cũng hỏng thì `publish` thất bại; bản trước log rồi bỏ.
  Nay command được giữ trong `WorkerLoop._unsent` (vòng 4 đổi thành danh sách `_held` có giới hạn); mỗi bước, trước khi `receive`, worker thử đẩy lại, vẫn lỗi thì nghỉ
  back-off và giữ nguyên. Test `test_a_command_is_kept_until_the_queue_takes_it_back` (đỏ trước). Giới hạn: nếu worker
  bị **tắt** khi Redis vẫn hỏng thì command đó mất (có log `ERROR`) — đây là lúc cần reliable queue (`BLMOVE`).
- **Ngưỡng làm bỏ sót việc.** Với `receive(0.005)` bản trước trả `None` mà không đọc Redis. Nay thời gian chờ **ban đầu**
  dưới ngưỡng thì đọc một lần không chặn (`RPOP`); ngưỡng chỉ áp cho từng lượt `BRPOP`. Test
  `test_redis_receive_with_a_tiny_timeout_still_takes_a_waiting_command` (đỏ trước).
- **Test tín hiệu thật chỉ chạy trên POSIX** (`skipif win32`), vì trên Windows `remove_signal_handler` cũng không có; test
  giả lập Windows vẫn chạy mọi nơi. Chưa chạy trên Windows thật.

Toàn dự án sau sửa: **821 passed** (PostgreSQL + Redis thật).

**Vòng review thứ ba:**

- **Dừng đúng lúc Redis vừa hồi.** Worker đang nghỉ thì Redis hồi, rồi tín hiệu dừng tới trước lượt thử tiếp: bản trước
  thoát luôn dù đã gửi lại được. Nay khi dừng mà còn command đang giữ (`_unsent`, nay là `_held`), worker thử đẩy lại **một lần nữa** (tối đa
  `SHUTDOWN_PUT_BACK_SECONDS = 2`), vẫn lỗi mới ghi `ERROR`. Test `test_stopping_tries_once_more_to_put_back_a_held_command`.
- **`attempt` quá lớn cho cột `INTEGER`.** `attempt = 2147483648` qua được bộ giải mã nhưng `claim()` lỗi mỗi lần, nên
  worker cứ đẩy lại mãi và làm chậm job khác. Nay bộ giải mã bỏ thông điệp có `attempt > 2**31 - 1` như mọi thông
  điệp hỏng khác. Test `test_the_redis_decoder_drops_an_attempt_postgresql_cannot_store`.

**Vòng review thứ tư (PR #23, vòng 2 của reviewer):**

- **Giữ command làm đứng cả worker.** Bản trước, khi đang giữ command, `_step` dừng trước `receive` nên không nhận job
  nào nữa. Nhưng Redis có thể chặn `LPUSH` mà vẫn cho `BRPOP`: khi `maxmemory` + `noeviction`, lệnh mang cờ `denyoom` (như
  `LPUSH`) bị từ chối, còn `BRPOP` thì không. (Replica chỉ đọc **không** phải ví dụ đúng: `BRPOP` xóa phần tử nên cũng là
  lệnh ghi.) Nay `_held` là danh sách có giới hạn `MAX_HELD_COMMANDS = 10`: thử đẩy lại trước mỗi
  bước nhưng vẫn nhận việc; chỉ ngừng khi đầy (để bộ nhớ không tăng mãi). Test
  `test_a_held_command_does_not_stop_the_worker_taking_other_jobs`, `test_the_worker_stops_taking_work_once_it_holds_too_many_commands`.
- **Dòng job hỏng bị đẩy lại mãi.** `CorruptJobDataError` không tự lành; mỗi 5 giây lại một traceback. Nay
  `SessionPerCommandHandler` (lớp worker, vốn biết DB; *đợt 3 chuyển sang `ProcessMediaHandler` qua `StoredJobUnreadableError`, xem mục 14*) bắt lỗi này, ghi **một** log `ERROR` và bỏ command; vòng lặp vẫn
  không biết gì về DB. Test PostgreSQL thật `test_a_corrupt_job_row_drops_its_command_instead_of_requeueing_it`.
- **Va chạm với PR #24 của A.** PR #24 thêm test bắt mọi lỗi domain phải có status; gộp thử hai PR thì
  `JobAlreadyRunningError`, `QueueUnavailableError` đỏ. Đã map 409 / 503 trong `STATUS_BY_ERROR` (file của A, cần A
  review). Gộp thử lại: `error_handlers.py` tự gộp, chỉ còn xung đột "cùng thêm test cuối file" ở
  `test_sqlalchemy_lesson_repository.py` (giữ cả hai), **873 passed**.

**Hỏi:** Sao không đặt giới hạn số lần thử cho mọi command?
**Đáp:** Lỗi tạm (DB khởi động lại) phải được thử tiếp, còn lỗi vĩnh viễn mà em biết là dữ liệu hỏng thì bỏ ngay ở nơi
nhận ra nó. Bộ đếm/danh sách "thư chết" chung là hướng mở rộng, đi cùng bộ quét job kẹt ở đợt 5.

**Vòng review thứ năm (đã phân loại phạm vi trước khi sửa, cả ba thuộc đợt 2):**

- **Lỗi Redis lộ địa chỉ nội bộ.** `QueueUnavailableError` từng mang nguyên `str(redis_error)` (hostname, cổng); chuỗi này
  đi ra body 503 và được lưu vào lỗi của job và `error_message` của bài học (API bài học trả về). Nay adapter dùng câu cố
  định `PUBLIC_UNAVAILABLE_MESSAGE`, chi tiết chỉ ghi log phía server. Test `test_redis_errors_do_not_leak_the_server_address`.
- **Test dòng job hỏng đi qua worker thật** (`build_worker(...).run_once()`): command rời Redis hẳn (`LLEN` còn 1, là job
  lành), rồi job lành vẫn được nhận. Cho handler ném lại thay vì bỏ thì test đỏ.
- **Sửa ví dụ replica** như trên.

**Hỏi:** Sao không trả nguyên lỗi Redis cho dễ gỡ lỗi?
**Đáp:** Thông báo lỗi đi tới người dùng và được lưu lại; lộ hostname/cổng là rò thông tin hạ tầng. Người dùng chỉ cần
biết "tạm thời không gửi được", còn kỹ sư xem chi tiết trong log.

**Vòng review thứ sáu (cả hai thuộc đợt 2, sửa nhỏ):** dời chú thích `INTEGER` về đúng `MAX_STORED_ATTEMPT`; đẩy lại bị
từ chối (`QueueUnavailableError`) chỉ ghi `warning` không traceback (lỗi đã biết, thử lại mỗi bước; adapter đã log chi
tiết), lỗi bất ngờ khác vẫn `exception`. Test `test_a_refused_put_back_is_a_warning_without_a_traceback`.

Toàn dự án sau vòng ba: **823 passed**; sau vòng bốn: **828 passed**; sau vòng năm: **829 passed**; sau vòng sáu: **830 passed**. Giới hạn còn lại không đổi: Redis vẫn sập suốt lúc worker tắt thì command đang
giữ bị mất (có log); hướng xử lý chung là bộ quét job `PENDING` quá lâu rồi gửi lại command (an toàn vì `claim` chống trùng).

### 11.6 Câu hỏi vấn đáp có thể gặp

**Hỏi:** Worker lấy command ra rồi mà xử lý lỗi thì sao?
**Đáp:** Đẩy command trở lại cuối hàng đợi rồi nghỉ một lúc, để lỗi tạm thời (DB khởi động lại) không làm mất việc. Cách
chắc hơn là `BLMOVE` sang một danh sách "đang xử lý" rồi xóa khi xong (reliable queue); em ghi là hướng mở rộng.


**Hỏi:** Vì sao worker không dùng `get_db()` như API?
**Đáp:** `get_db()` là dependency của FastAPI, mở và đóng theo từng HTTP request. Worker không có request; nó lấy session
từ `get_session_factory()`. Từ đợt 3, mỗi lần `JobTransactions.begin()` mở một session và một transaction ngắn (mục 14).

**Hỏi:** Composition root là gì, ở đâu trong code của em?
**Đáp:** Là nơi duy nhất ráp các adapter thật vào các cổng. Với worker là `build_worker` trong `app/worker/__main__.py`;
phần còn lại (vòng lặp, handler, repository) chỉ nhận đối tượng qua constructor (dependency injection).

**Hỏi:** Sao test xanh hết mà vẫn còn lỗi?
**Đáp:** Test dùng thời gian chờ ngắn và gọi `run_once()`. Chạy tiến trình thật mới lộ timeout mặc định 5 giây của redis-py
và việc dừng chậm. Em đã viết test cho đúng hai trường hợp đó.

## 12. Đợt 3, bước 3a — Cổng `MediaPreparer` (ĐÃ TRIỂN KHAI)

### 12.1 Mục đích
Worker cần đúng ba thứ từ phần nhận media của B: **audio đã chuẩn hóa** (16 kHz mono), **thời lượng**, và **caption có
mốc thời gian nếu nguồn có**. Phần của B nằm ở nhiều chỗ, mới có một phần trên `develop` (PR #11 `MediaSourceFactory`/`LocalFileSource` đã vào lại ở PR #38,
nhánh `feature/ffmpeg-adapter` có `AudioProcessorPort` + `MediaIngestionTemplate`), và chưa ai làm caption. Vì vậy C tự
định nghĩa một cổng theo đúng nhu cầu của mình.

### 12.2 Vị trí trong Hexagonal Architecture
- `MediaPreparer`, `PreparedMedia`: **cổng đầu ra (driven port)** ở tầng Application, nằm cạnh `CommandQueue`. Lý do
  không đặt ở Domain: cổng nhận `Lesson` và trả đúng thứ một use case cần, không phải khái niệm nghiệp vụ chung.
- `FakeMediaPreparer`: adapter giả ở Infrastructure, dùng cho test và cho worker trong lúc chờ B. *(Từ PR #76, worker chỉ dùng nó khi `WORKER_DEMO_MODE=true`, mục 21.)*
- `MediaPreparationError(permanent=...)`: lỗi Domain do C định nghĩa. Adapter thật (bước 3f, đã có) **dịch** lỗi của B
  (`InvalidMediaError`, `MediaTooLargeError`, …) sang lỗi này, nên handler không import lớp nào của B. Phần còn chờ lúc viết mục này là **nối** adapter vào `main()` của worker. *(Đã nối ở PR #76, xem mục 21.)*

```mermaid
classDiagram
    class MediaPreparer {
        <<abstract>>
        +prepare(lesson) PreparedMedia
    }
    class PreparedMedia {
        +audio: MediaFile
        +duration_seconds: float
        +captions: tuple~TranscriptSegment~ | None
        +has_timed_captions: bool
    }
    class FakeMediaPreparer
    class IngestionMediaPreparer {
        <<đã nối vào main() của worker, PR #76>>
    }
    class ProcessMediaHandler {
        <<đã có 3c, chạy trong worker>>
    }
    MediaPreparer <|.. FakeMediaPreparer
    MediaPreparer <|.. IngestionMediaPreparer
    ProcessMediaHandler --> MediaPreparer
    MediaPreparer ..> PreparedMedia
    IngestionMediaPreparer ..> MediaSourceFactory_B : gọi code của B
```

### 12.3 Đầu vào, đầu ra, luồng chạy
1. Đầu vào: `Lesson` (có `source_type`, `media_path`).
2. `prepare()` trả `PreparedMedia`. `__post_init__` từ chối thời lượng không phải số, âm, NaN, vô cực hoặc quá lớn bằng
   `MediaPreparationError(permanent=True)`, vì dữ liệu sai thì có retry cũng không tự hết sai.
3. `has_timed_captions` trả `True` khi có ít nhất một caption. Handler (3c) dựa vào đó để đi
   `DOWNLOADING → SEGMENTING` (bỏ qua phiên âm), ngược lại đi `DOWNLOADING → TRANSCRIBING`. Tuple rỗng được xem như
   không có caption.
4. Lỗi: `permanent=True` → job `FAILED` với `PERMANENT` (không retry); mặc định `False` → `TRANSIENT`.

### 12.4 Cách tự viết lại
- `PreparedMedia`: `@dataclass(frozen=True)` có 3 field, `captions` mặc định `None`; `__post_init__` gọi
  `_is_possible_duration(d)`: không phải `int`/`float`, hoặc là `bool` → `False`; rồi `math.isfinite(d) and d >= 0`, gặp
  `OverflowError` → `False`. Sai thì ghi log giá trị rồi ném lỗi PERMANENT (mục 17.14, 17.15); property `has_timed_captions = bool(self.captions)`.
- `MediaPreparer(ABC)` có một `@abstractmethod async def prepare(self, lesson) -> PreparedMedia`.
- `FakeMediaPreparer`: nhận `prepared` và `error` tùy chọn; có `error` thì ném, không thì trả `prepared`. Fake **không**
  giữ lịch sử lời gọi: worker demo dùng một fake suốt vòng đời tiến trình, nên một danh sách sẽ tăng theo từng job
  (review đợt 3). Test ghi lại lời gọi bằng `SpyMediaPreparer` (lớp con trong `tests/test_process_media_handler.py`).
- `MediaPreparationError(DomainError)`: `code = "MEDIA_PREPARATION_FAILED"`, `__init__(message, *, permanent=False)`.

### 12.5 Kiểm thử
`cd backend && .venv/bin/pytest tests/test_media_preparer.py -q` → 10 passed lúc làm bước 3a (hiện 19). Cả bộ (không có DB/Redis):
757 passed, 76 skipped (các test tích hợp cần `TEST_DATABASE_URL`/`TEST_REDIS_URL`). `ruff check` và
`ruff format --check` sạch. **Chưa kiểm:** chưa có adapter thật nên chưa chứng minh code của B khớp cổng này.

### 12.6 Câu hỏi vấn đáp
- *Sao không gọi thẳng `MediaSource` của B?* `MediaSource` trả bytes gốc chưa chuẩn hóa và không có caption. Gọi
  thẳng thì C bị chặn tới khi B merge, và B đổi tên thì handler vỡ. Cổng do bên dùng định nghĩa (DIP), B cắm vào qua adapter.
- *Sao C có lỗi riêng thay vì dùng `InvalidMediaError` của B?* Để handler không phụ thuộc B, và cờ `permanent` cho biết
  ngay nên retry hay không mà không phải liệt kê từng lỗi của B.
- *Đánh đổi?* Thêm một lớp trừu tượng; nếu B làm sẵn đúng use case này thì adapter chỉ còn vài dòng.

## 13. Đợt 3, bước 3b — Chuyển bước có điều kiện: `advance` và `fail_running` (ĐÃ TRIỂN KHAI)

### 13.1 Mục đích
Sau `claim` (`PENDING → DOWNLOADING`), worker phải ghi xuống DB mỗi lần sang bước mới (`TRANSCRIBING`, `SEGMENTING`)
và khi lỗi. Hai thao tác mới mở rộng đúng kiểu của `claim`/`fail_pending`, nên luật State và `version` vẫn chỉ đổi
qua hành động của `Job`.

### 13.2 Hợp đồng (cổng `JobRepository`, Domain)
- `advance(job_id, attempt, current, target) → Job | None`
- `fail_running(job_id, attempt, current, reason, kind) → Job | None`

Cả hai nhận **giá trị thuần**, không nhận `Job`, để người gọi không lén ghi thay đổi khác.

### 13.3 Luồng chạy của `advance` (bản SQL)
0. `require_claimed_step("advance", current)`: `current` phải là bước đã claim, không thì `InvalidJobError` trước khi
   chạm DB (mục 17.17).
1. `SELECT … FROM jobs WHERE id = :id AND status = :current AND attempt = :attempt FOR UPDATE` (hàm `_lock`, dùng chung
   với `claim`).
2. Không có dòng nào → trả `None`: job đã bị xóa, đã bị hủy/đổi bước, hoặc là lượt cũ (quy ước **0 dòng**, mục thiết kế).
3. Dựng `Job` từ dòng. **Có cờ hủy** → `job.confirm_cancel()` (`CANCELLED`); không có → `job.advance(target)`.
4. `_write` + `flush`. Người gọi commit. Handler thấy `status != target` thì dừng.

Vì bước 3 nằm **dưới cùng khóa dòng**, yêu cầu hủy đến lúc này phải chờ, và sẽ được thấy ở checkpoint sau. Không có
kẽ hở giữa "đọc cờ" và "đổi trạng thái". Khi dòng còn khớp và **chưa có yêu cầu hủy**, `target` sai luật (ví dụ `DONE`) thì `Job` ném `InvalidJobTransitionError`
trước khi ghi gì. `fail_running` giống hệt nhưng gọi `job.fail()`. Luật "hủy thắng lỗi" vẫn nằm trong `Job`.

```mermaid
sequenceDiagram
    participant W as Worker (handler 3c)
    participant R as SqlAlchemyJobRepository
    participant DB as PostgreSQL
    W->>R: advance(id, attempt, DOWNLOADING, TRANSCRIBING)
    R->>DB: SELECT … FOR UPDATE (id, status, attempt)
    alt 0 dòng
        R-->>W: None (bỏ lượt)
    else có cờ hủy
        R->>R: job.confirm_cancel()
        R-->>W: Job CANCELLED (dừng)
    else bình thường
        R->>R: job.advance(TRANSCRIBING), version + 1
        R-->>W: Job TRANSCRIBING (làm bước tiếp)
    end
```

### 13.4 Cách tự viết lại
- Bản in-memory: hàm `_running(job_id, attempt, current)` trả job đang lưu nếu khớp cả ba, không thì `None`. Thay đổi
  trên **bản sao** (`deepcopy`), xong mới ghi đè, để hành động bị từ chối không làm hỏng job đang lưu.
- Bản SQL: tổng quát `_lock_pending` thành `_lock(job_id, attempt, status)`; `advance` = `require_claimed_step` → `_lock` → `_to_entity` →
  if cờ hủy `confirm_cancel()` else `advance(target)` → `_write` → `flush`.

### 13.5 Kiểm thử
- `pytest tests/test_in_memory_job_repository.py`: sang bước, hủy được xác nhận, lượt/bước không khớp, job đã xóa,
  `target` sai luật, `fail_running` (kể cả khi có cờ hủy).
- `tests/integration/test_sqlalchemy_job_repository.py` trên PostgreSQL thật, gồm test **xếp thứ tự cố định**: worker giữ
  khóa khi `advance`, lệnh bật cờ hủy phải chờ; checkpoint sau trả `CANCELLED`, `version` tăng đúng 3.
- Cả bộ với `TEST_DATABASE_URL` + `TEST_REDIS_URL`: **849 passed**; `ruff check` và `ruff format --check` sạch.
- **Giới hạn:** chưa có API bật cờ hủy (đợt 5), nên test bật cờ bằng SQL trực tiếp.

### 13.6 Câu hỏi vấn đáp
- *Sao không đọc job, kiểm cờ hủy rồi mới gọi `update`?* Giữa lúc đọc và lúc ghi, người khác có thể bật cờ hoặc đổi
  trạng thái. Khóa dòng làm hai việc thành một bước không chen được.
- *Sao trả `None` thay vì ném lỗi?* Lượt chạy hết hiệu lực là chuyện bình thường (hủy, xóa, gửi trùng). Worker chỉ cần bỏ
  kết quả, không retry, không log error.
- *Sao `advance` lại xác nhận hủy?* Thiết kế yêu cầu worker kiểm cờ giữa các bước. Đặt việc này trong cùng thao tác khóa
  dòng là cách an toàn nhất.

## 14. Đợt 3, bước 3c — Handler xử lý: claim → chuẩn bị media → phiên âm (ĐÃ TRIỂN KHAI)

> Mục này mô tả code ở đợt 3. Từ đợt 4, sau `SEGMENTING` handler chạy tiếp pipeline và tới `DONE` (mục 18).

### 14.1 Mục đích
`ProcessMediaHandler` (người nhận của Command pattern) giờ làm việc thật thay vì chỉ `claim`. Ở đợt 3 job dừng ở
`SEGMENTING`; tách câu và `complete()` đã làm ở đợt 4 (mục 18).

### 14.2 Các thành phần và phụ thuộc
| Thành phần | Tầng | Trách nhiệm |
|---|---|---|
| `ProcessMediaHandler` | Application | Điều phối các bước, phân loại lỗi. Chỉ biết cổng, không biết SQL, Redis, Whisper hay code của B. |
| `JobTransactions` + `JobStore(jobs, lessons)` | Application (cổng) | `begin()` mở **một transaction ngắn**: commit khi xong, rollback khi lỗi. |
| `SqlAlchemyJobTransactions` | Infrastructure | Mỗi `begin()` một session mới từ `session_factory`. Repository bài học là `WorkerLessonRepository` (lớp con của repository của A): dòng Lesson hỏng thành `StoredLessonUnreadableError` (mục 17.11). |
| `InMemoryJobTransactions` | Infrastructure | Dùng lại repository trong bộ nhớ, đếm `begun`/`open` để test kiểm việc dài nằm ngoài transaction. |
| `build_worker` | Composition root | Ráp `SqlAlchemyJobTransactions` + preparer + transcriber **theo cặp**: không có preparer, hoặc chỉ có `FakeMediaPreparer`, thì chạy demo (`FakeMediaPreparer` + `CachedTranscriber(FakeTranscriber)`), và chỉ nhận transcriber truyền vào nếu là `FakeTranscriber` (mục 17.14); có preparer thật và `transcriber=None` thì transcriber theo `TRANSCRIBER_PROVIDER` qua `build_base_transcriber`, bọc `CachedTranscriber`; có preparer thật và transcriber truyền vào thì dùng thẳng transcriber đó, bỏ qua `TRANSCRIBER_PROVIDER`. |

**Vì sao bỏ `SessionPerCommandHandler`?** Nó bọc **cả command** trong một transaction. Khi `prepare` và `transcribe`
chạy vài phút bên trong, khóa `FOR UPDATE` của `claim` bị giữ suốt, làm hủy và retry bị chặn. Điều này trái với điều đã
chốt với A ("mỗi lần đổi trạng thái là một giao dịch ngắn").

**Gộp `develop` sau khi PR #23 merge:** đợt 2 (sau review) đã đặt luật "dòng job hỏng thì bỏ command" vào chính
`SessionPerCommandHandler`. Xóa lớp đó mà không chuyển luật sang thì test đầu-cuối gộp từ `develop` đỏ (command bị đẩy
lại, Redis còn 2 thay vì 1). Đã chuyển: `StoredJobUnreadableError` trong cổng `JobRepository`, `ProcessMediaHandler` bắt
quanh `claim`. Phá thử (bỏ `except`) thì cả test đơn vị lẫn test đầu-cuối đều đỏ. Cũng khi gộp: test của PR #24 đòi mọi
lỗi domain có status, nên `MediaPreparationError` được xếp vào `DELIBERATELY_DEFAULT` như `TranscriptionFailedError`
(chỉ ghi lên job, không trả về người gọi). Toàn dự án sau gộp: **998 passed**.

### 14.3 Luồng chạy
```mermaid
sequenceDiagram
    participant L as WorkerLoop
    participant H as ProcessMediaHandler
    participant T as JobTransactions
    participant P as MediaPreparer
    participant X as TranscriberPort
    L->>H: handle(command)
    H->>T: tx1: claim + đọc Lesson
    alt claim trả None, hoặc dòng Job hỏng
        H-->>L: None (bỏ command)
    else dòng Lesson hỏng (mục 17.11)
        H->>T: vẫn tx1: fail_running(PERMANENT)
        H-->>L: Job FAILED
    end
    H->>P: prepare(lesson)  [ngoài transaction]
    alt có caption có mốc
        H->>T: tx2: advance(DOWNLOADING → SEGMENTING)
    else không caption
        H->>T: tx2: advance(DOWNLOADING → TRANSCRIBING)
        Note over H: dừng nếu job trả về không ở TRANSCRIBING (đã hủy / mất)
        H->>X: transcribe(audio, language, with_timestamps)  [ngoài transaction]
        H->>T: tx3: advance(TRANSCRIBING → SEGMENTING)
    end
    H-->>L: Job (SEGMENTING / CANCELLED / FAILED)
```

**Phân loại lỗi** (ghi bằng `fail_running`, transaction riêng):
| Lỗi | `error_kind` | Lý do |
|---|---|---|
| `MediaPreparationError(permanent=True)` | PERMANENT | file hỏng, quá dài: thử lại vẫn hỏng |
| `MediaPreparationError(permanent=False)` | TRANSIENT | lỗi lưu trữ tạm thời |
| `TranscriptionFailedError` | PERMANENT | audio không nhận dạng được |
| Lỗi bất ngờ khác từ preparer/transcriber | TRANSIENT (có log) | mạng, timeout, model server sập |
| `Lesson` không còn | PERMANENT | không có gì để xử lý |
| Dòng `Lesson` hỏng (`StoredLessonUnreadableError`) | PERMANENT: ghi ngay trong tx1, hoặc trong `_fail` nếu hỏng sau `claim` (thay loại lỗi ban đầu, bỏ qua cập nhật Lesson) | dữ liệu hỏng không tự khỏi (mục 17.11) |
| Dòng `Job` hỏng (`StoredJobUnreadableError`) | không ghi được | bỏ command, log `ERROR` |
| Lỗi DB khi ghi trạng thái sau `claim` | thử lại có giới hạn (mục 17) | hết lượt thử thì nổi lên `WorkerLoop`, đẩy command lại hàng đợi |

### 14.4 Cách tự viết lại
1. `handle`: `async with tx.begin() as s: job = await s.jobs.claim(...); lesson = await s.lessons.find_by_id(...)`;
   `job is None` → `return None`. Bắt `StoredJobUnreadableError` quanh cả khối → `return None`; bắt
   `StoredLessonUnreadableError` quanh `find_by_id` → `return await s.jobs.fail_running(..., PERMANENT)` trong cùng khối.
2. `try: prepared = await preparer.prepare(lesson)`, bắt `MediaPreparationError` → `_fail(kind theo permanent)`,
   bắt `Exception` → `_fail_unexpected` (TRANSIENT). `_fail` ghi một dòng log rồi mới ghi DB (mục 17.16).
3. `has_timed_captions` → `return _advance(SEGMENTING)`.
4. `job = _advance(TRANSCRIBING)`; `job is None or job.status is not TRANSCRIBING` → `return job`.
5. `try: transcribe(...)`, bắt lỗi như bước 2 → cuối cùng `return _advance(SEGMENTING)`.
6. `_advance`/`_fail` mỗi hàm mở một `tx.begin()` riêng và gọi `advance`/`fail_running` với `job.status` hiện tại làm
   `current`.

### 14.5 Kiểm thử
- `tests/test_process_media_handler.py` (14 test, toàn fake): không caption → `SEGMENTING`, `version + 3`, transcriber
  nhận `language` của bài học; có caption → bỏ qua phiên âm; **`prepare` và `transcribe` chạy khi `open == 0`**; command
  trùng/lạc lượt/hai worker đua chỉ xử lý một lần; hủy trong lúc chuẩn bị → `CANCELLED`, không phiên âm; từng loại lỗi.
- Kiểm bằng **mutation thủ công**: tôi cố tình làm hỏng 4 chỗ trong handler (bỏ điểm dừng khi hủy, gọi `prepare` trong
  transaction, đảo loại lỗi, đổi lỗi phiên âm thành TRANSIENT) và lần nào cũng có test đỏ. Ghi chú trung thực: test được
  viết trước code nhưng không chạy để thấy đỏ trước khi viết code, nên mutation là cách bù để chứng minh test có giá trị.
- `tests/test_worker_loop.py` và `test_job_flow_redis.py` dùng `ClaimOnlyHandler` (chỉ claim), vì chúng kiểm vòng lặp,
  không kiểm xử lý.
- Đầu-cuối `test_worker_end_to_end.py` (PostgreSQL + Redis thật, `build_worker` thật): job kết thúc `SEGMENTING`,
  `version + 3`.
- Cả bộ: **857 passed**; `ruff check`, `ruff format --check` sạch.

### 14.6 Giới hạn (chưa làm)
- *(Đã xong ở đợt 4.)* Lúc viết mục này transcript chưa được dùng và job dừng ở `SEGMENTING`.
- Worker chết giữa chừng (sau `claim`) thì job kẹt ở `DOWNLOADING`/`TRANSCRIBING`/`SEGMENTING`; gửi lại command cũng không `claim`
  được nữa. Lỗi DB ngắn khi ghi đã được thử lại (mục 17); DB sập lâu hơn số lần thử vẫn dẫn tới tình trạng này. Bộ quét job kẹt ở đợt 5 cần quét cả các trạng
  thái đang chạy, không chỉ `PENDING`. *(Đã xong ở đợt 5: bộ quét theo `updated_at` và `reported_at`, không dùng lease; xem 5d.)*
- Chưa có rollback test riêng cho `SqlAlchemyJobTransactions`; dựa vào `session.begin()` của SQLAlchemy.

### 14.7 Câu hỏi vấn đáp
- *Handler ở đâu trong Command pattern?* `ProcessMediaCommand` là dữ liệu (phiếu yêu cầu), `ProcessMediaHandler` là
  receiver biết cách thực thi, `WorkerLoop` là invoker lấy phiếu từ hàng đợi.
- *Sao mỗi bước một transaction?* Để khóa dòng chỉ giữ trong mili giây; người dùng hủy hoặc API đọc tiến độ không phải
  chờ phiên âm xong.
- *Sao lỗi bất ngờ lại là TRANSIENT?* Không biết chắc nguyên nhân thì cho cơ hội retry; retry vẫn bị giới hạn
  `max_attempts`. Lỗi biết chắc là vĩnh viễn thì gắn PERMANENT để không phí lượt.

## 15. Đợt 3, bước 3d — `WhisperTranscriber` (faster-whisper) (ĐÃ TRIỂN KHAI)

### 15.1 Mục đích và vị trí
`WhisperTranscriber` là **adapter đầu ra** cài `TranscriberPort` bằng faster-whisper. Handler, worker và decorator cache
của A chỉ biết port, nên đổi giữa `FakeTranscriber` và Whisper không phải sửa các lớp đó.
Biến `TRANSCRIBER_PROVIDER` chọn engine cho API, và cho worker khi có preparer thật mà không truyền transcriber. Worker mặc định (media thật, từ PR #76) theo biến này; chỉ chế độ demo
(`WORKER_DEMO_MODE=true`) luôn dùng fake, dù biến này ghi gì (mục 15.3).

```mermaid
classDiagram
    class TranscriberPort {
        <<abstract>>
        +transcribe(media, options) TranscriptionResult
    }
    class WhisperTranscriber {
        -_load: ModelLoader
        -_decode: AudioDecoder
        -_model (nạp lười)
    }
    class FakeTranscriber
    class CachedTranscriber {
        <<Decorator, của A>>
        -inner: TranscriberPort
    }
    TranscriberPort <|.. WhisperTranscriber
    TranscriberPort <|.. FakeTranscriber
    TranscriberPort <|.. CachedTranscriber
    CachedTranscriber o-- TranscriberPort : bọc
    ProcessMediaHandler --> TranscriberPort
```

### 15.2 Luồng chạy của `transcribe`
0. Nếu biết sẵn danh sách ngôn ngữ (model `.en` chỉ có `en`): kiểm mã ngôn ngữ ngay, sai thì dừng trước khi nạp model.
1. `_loaded_model()`: lần đầu mới nạp model (trong `asyncio.to_thread`, có `asyncio.Lock` để hai lần gọi đầu không nạp
   hai lần). Không nạp lúc import, nên API và test đơn vị không tốn chi phí.
2. `asyncio.to_thread(self._run, ...)`: giải mã và suy luận là việc CPU chặn nhiều giây; chạy ở thread khác để vòng lặp
   asyncio của worker (và tín hiệu dừng) vẫn phản hồi.
3. `_run`: nếu bước 0 chưa kiểm và bài học có ngôn ngữ, kiểm theo `model.supported_languages` → `decode_audio` (16 kHz mono) → `model.transcribe(audio, language, vad_filter=True)` → duyệt generator
   (việc nặng xảy ra lúc duyệt) → bỏ segment rỗng → `TranscriptionResult` (giây).

**Ý nghĩa lỗi:**
| Tình huống | Kết quả | Handler ghi |
|---|---|---|
| Audio hỏng (PyAV `InvalidDataError`, là `ValueError`) | `TranscriptionFailedError` | PERMANENT |
| Mã ngôn ngữ không hỗ trợ | `TranscriptionFailedError` | PERMANENT |
| Không có lời nói | `TranscriptionFailedError` | PERMANENT |
| Lỗi khác (lệch phiên bản thư viện, hết bộ nhớ) | để nguyên | TRANSIENT |

### 15.3 Chọn provider và đóng gói
- `build_base_transcriber(settings)`: `fake` → `FakeTranscriber`, `whisper` → `WhisperTranscriber(TRANSCRIBER_MODEL)`,
  khác → `ValueError` **lúc factory được gọi** (với API là lúc có request, không phải lúc tiến trình khởi động; worker gọi trong `build_worker` nên ở đó đúng là lúc khởi động). API gọi nó khi dependency
  `get_base_transcriber` dựng transcriber cho một request. Worker chỉ gọi nó khi `build_worker` nhận preparer thật và `transcriber=None`;
  worker mặc định (`python -m app.worker`, từ PR #76 có preparer thật) đi nhánh này nên giá trị lạ làm `ValueError` ngay lúc
  khởi động; chỉ chế độ demo (`WORKER_DEMO_MODE=true`) dùng thẳng `FakeTranscriber`, nên giá trị lạ không bị phát hiện ở đó. Dùng chung cho API (`get_base_transcriber` của A, **có sửa code của A**: docstring
  của A đã chờ C thêm nhánh này) và `build_worker`. Mỗi composition root tự bọc `CachedTranscriber`.
- `requirements-worker.txt` = `requirements.txt` + `faster-whisper` + `av<16`; chỉ `Dockerfile.worker` cài. Adapter import
  `faster_whisper` lười nên API và CI không cần thư viện này.

### 15.4 Cách tự viết lại
1. Constructor nhận `model_size` và hai hàm tiêm vào được: `model_loader(size)` và `audio_decoder(bytes)`; mặc định gọi
   faster-whisper (import bên trong hàm).
2. `transcribe`: có `_supported_languages` thì gọi `_language(language, _supported_languages)`; rồi `model = await _loaded_model()`; `return await asyncio.to_thread(_run, model, buffer, language)`.
3. `_run`: chưa có danh sách thì gọi `_language(language, model.supported_languages)` (bỏ qua nếu `language` là `None`);
   `try decode except ValueError → TranscriptionFailedError`; `segments, info = model.transcribe(...)`; list
   comprehension với `text := s.text.strip()`; rỗng → `TranscriptionFailedError`.

### 15.5 Kiểm thử và demo
- `pytest tests/test_whisper_transcriber.py`: lúc làm bước 3d có 12 test (hiện 34, kể cả các vòng review) với model/decoder giả (giây, cắt khoảng trắng, ngôn ngữ + VAD tới
  model, bỏ segment rỗng, không có lời, audio hỏng, lỗi môi trường **không** bị đổ cho audio, lỗi model không bị giấu,
  nạp model một lần) và chọn provider.
- **Whisper thật:** `pip install -r requirements-worker.txt`, rồi
  `RUN_WHISPER_TESTS=1 pytest tests/test_whisper_transcriber.py -k real` → 1 passed (model `tiny`, audio tạo bằng `say`
  của macOS; lần đầu tải trọng số từ HuggingFace).
- **Demo handler + Whisper thật** (repository in-memory, câu "Practice makes perfect. Listen to each sentence, then type
  what you hear."): job tới `SEGMENTING`, version 4, kết quả:
  `[0.00–2.00] Practice makes perfect.` và `[2.00–5.00] Listen to each sentence, then type what you hear.`
- Cả bộ với PostgreSQL + Redis: **869 passed, 1 skipped** (test Whisper thật); ruff sạch.

### 15.6 Phát hiện khi chạy thật
- **Lệch phiên bản:** faster-whisper 1.2.1 gọi `av.open(..., metadata_errors=...)`, PyAV 19 không còn nhận →
  `TypeError` mọi lần giải mã. Ghim `av>=11,<16` (đã thử 15.1). Bản đầu của adapter bắt `Exception` khi giải mã nên biến
  lỗi môi trường này thành PERMANENT (job hỏng oan, không retry); đã thu hẹp về `ValueError` và thêm test hồi quy.
- **Mốc vượt thời lượng:** segment cuối kết thúc 5.00 s trong khi audio dài 4.52 s. Đợt 4, bước `ValidateTimestamps`
  **đã làm** việc cắt `end` về thời lượng audio để giữ `0 ≤ start < end ≤ duration`.
- Giới hạn: chưa đo tốc độ trên audio dài; chưa thử `device="mps"`; mốc từng từ có từ đợt 4 (mục 18.10).

### 15.7 Câu hỏi vấn đáp
- *Sao phải `to_thread`?* `transcribe` của faster-whisper là hàm đồng bộ chạy CPU lâu; gọi thẳng trong `async def` sẽ
  chặn cả vòng lặp sự kiện.
- *Sao nạp model lười?* Nạp model tốn RAM và thời gian; API dựng transcriber nhưng không bao giờ phiên âm.
- *Sao không bắt mọi lỗi khi giải mã?* Vì loại lỗi quyết định có retry hay không. Đổ lỗi môi trường cho audio sẽ đánh
  dấu PERMANENT oan; chính lần chạy thật đã chứng minh điều này.
- *Đổi sang engine khác thì sửa gì?* Viết adapter mới cài `TranscriberPort`, thêm một nhánh trong `build_base_transcriber`.

## 16. Đợt 3, bước 3f — `IngestionMediaPreparer`: nối ingestion của B (ĐÃ TRIỂN KHAI; ĐÃ NỐI VÀO WORKER Ở PR #76, MỤC 21)

### 16.1 Mục đích
Adapter cài cổng `MediaPreparer` của C (mục 12) bằng code của B: `MediaSourceFactory` chọn nguồn theo `source_type`,
`MediaIngestionTemplate.ingest` kiểm tra, đọc và chuẩn hóa audio bằng FFmpeg.

### 16.2 Vì sao dùng `Protocol` thay vì import lớp của B
Lúc viết adapter, code của B mới có một phần (`MediaSourceFactory` và `LocalFileSource`, PR #38). `MediaIngestionTemplate` đã vào `develop` qua PR #42. Adapter khai báo hai
`Protocol` mô tả đúng **hai phương thức C dùng**: `create(kind, *args) → MediaSource` và
`ingest(source) → … .processed_audio(buffer, format, duration_seconds)`. Lớp thật của B khớp theo cấu trúc (duck typing),
không cần kế thừa. Hệ quả: adapter biên dịch và test được ngay; B đổi chi tiết bên trong mà giữ hai phương thức này thì
C không phải sửa.

```mermaid
flowchart LR
    L[Lesson<br/>source_type, media_path] --> A[IngestionMediaPreparer]
    A -- "local_file: media_root/owner_id/…<br/>khác: URL công khai, nguyên văn" --> F[MediaSourceFactory của B]
    F --> S[MediaSource<br/>LocalFileSource…]
    S --> T[MediaIngestionTemplate.ingest của B<br/>validate → fetch → FFmpeg 16 kHz mono]
    T --> A
    A --> P[PreparedMedia<br/>audio/wav, duration, captions=None]
```

### 16.3 Luồng chạy và dịch lỗi
1. `kind = str(lesson.source_type)` (hiện là `str`, sau PR của B là `SourceType`, một `StrEnum`).
2. `local_file`: `(media_root / media_path).resolve()` phải nằm trong thư mục của chủ bài học,
   `media_root/<owner_id>/`; `validate_owned_media_path` còn yêu cầu dạng
   `<owner_id>/<filename>` trước khi resolve (chặn dữ liệu cũ của owner khác, `../`, đường dẫn tuyệt đối,
   symlink sang thư mục khác và file của người khác: issue #49) → nếu không,
   `MediaPreparationError(permanent=True)` và không gọi B. `media_path` của `local_file` do server cấp khi upload
   (dạng `<owner_id>/<tên file>`); `POST /lessons` từ chối `local_file` do client gửi (422).
   Nguồn khác: `media_path` phải là URL `http(s)` công khai. Adapter kiểm lại bằng
   `validate_remote_media_url`, phân giải tên miền và từ chối (PERMANENT) nếu có địa chỉ nội bộ
   (`is_public_address`); DNS lỗi là TRANSIENT. Sau đó truyền `media_path` nguyên văn cho B. **B vẫn phải kiểm
   địa chỉ ở kết nối thật và sau mỗi lần chuyển hướng** (adapter không thấy redirect).
3. `factory.create(kind, ref)` → `ingestion.ingest(source)` → `PreparedMedia(MediaFile(buffer, "audio/<format>",
   "<lesson_id>.<format>"), duration, captions=None)`.

| Lỗi | Dịch thành |
|---|---|
| `OSError` (đĩa, mạng), `MediaUnreadableError`, `AudioProcessingError`, `AudioProcessorBusyError` (hai lỗi sau do B thêm ở PR #42) | `MediaPreparationError(permanent=False)` |
| Mọi lớp con `DomainError` khác của B (sai định dạng, quá lớn, không thấy file, quá dài, nguồn chưa đăng ký) | `MediaPreparationError(permanent=True)` |
| Lỗi khác | để nguyên; handler ghi TRANSIENT |

### 16.4 Cách tự viết lại
- Hai `Protocol` (`SourceFactory.create`, `Ingestion.ingest`); constructor lưu `factory`, `ingestion`,
  `media_root.resolve()`.
- `prepare`: tính `reference`; `try create + ingest`; `except MediaPreparationError: raise`; `except` nhóm lỗi tạm thời
  `→ transient` (phải đứng **trước**, vì chúng cũng là `DomainError`); `except DomainError → permanent`; trả `PreparedMedia`.
- `_local_path`: xác thực prefix owner, resolve owner directory và file, rồi kiểm tra file vẫn nằm trong owner directory và media root.

### 16.5 Kiểm thử
- `pytest tests/test_ingestion_media_preparer.py` (**37 passed, 2 skipped** trên Windows do không có quyền tạo symlink; fake có hình dạng của B): file owner hợp lệ, path legacy của owner khác,
  traversal/absolute path và symlink sang owner khác bị chặn; nguồn từ xa nhận nguyên tham chiếu, lỗi B → permanent, lỗi I/O → transient,
  thời lượng vô lý → permanent. Làm hỏng thử (bỏ chặn đường dẫn, đảo permanent) đều làm test đỏ.
- **Chạy thử với code thật của B** (worktree tạm của `origin/feature/ffmpeg-adapter`, `MediaSourceFactory` +
  `LocalFileSource` + `StandardMediaIngestion` thật, `FakeAudioProcessor` của B vì máy không có `ffmpeg`): file wav thật →
  `audio/wav`, thời lượng 12.5; file thiếu → permanent (`MediaNotFoundError`); đuôi `.txt` → permanent
  (`UnsupportedMediaFormatError`); YouTube chưa đăng ký → permanent (`UnsupportedSourceError`).
- Cả bộ với PostgreSQL + Redis: **877 passed, 1 skipped**; ruff sạch.

### 16.6 Chưa làm và cần chốt với B
- *(Đã nối ở PR #76: `main()` truyền `preparer=choose_preparer(settings)`, xem mục 21. Đoạn sau là lời lúc viết mục này.)*

  **Chưa nối vào `build_worker`**: worker vẫn dùng `FakeMediaPreparer`. `MediaIngestionTemplate` của B đã có (PR #42);
  cần truyền `preparer=IngestionMediaPreparer(get_media_source_factory(settings), get_media_ingestion(...),
  settings.media_storage_path)`, làm ở PR sau.
- **File thiếu bị coi là permanent**: nếu worker chưa được gắn volume chung với API, mọi job sẽ hỏng vĩnh viễn thay vì
  retry. `docker-compose.yml` hiện chưa có volume media dùng chung cho `api` và `worker`. Cần chốt với B: volume đó, và có nên coi `MediaNotFoundError` là transient một lần không.
- **Lỗi hạ tầng FFmpeg: đã xong (PR #42).** B tách lớp lỗi và sửa adapter để lỗi quá giờ, crash, đang bận là TRANSIENT.
- `media_path` là đường dẫn tương đối trong `MEDIA_STORAGE_PATH` (giả định của C); nguồn YouTube/podcast nhận gì từ
  `media_path` cần B xác nhận. Chưa có nguồn caption. C chưa tự chạy với FFmpeg thật.

### 16.7 Câu hỏi vấn đáp
- *Sao adapter không kế thừa interface của B?* Không cần: `Protocol` kiểm theo cấu trúc. Adapter chỉ phụ thuộc đúng hai
  phương thức nó gọi (Interface Segregation), và test được trước khi B merge.
- *Chặn path traversal để làm gì?* `media_path` đến từ dữ liệu người dùng; không chặn thì worker có thể bị lừa đọc file
  ngoài thư mục media.
- *Sao lỗi của B lại là permanent?* Các lỗi đó mô tả file (sai định dạng, quá lớn): thử lại vẫn sai. Lỗi I/O có thể tự hết.

## 17. Sửa sau review đợt 3 (Codex, trước PR)

Bốn điểm, đều được tái hiện hoặc kiểm bằng code trước khi sửa. Cách sửa theo TDD: test đỏ vì đúng hành vi, rồi mới code.

| # | Vấn đề | Tái hiện | Sửa |
|---|---|---|---|
| 1 | Lỗi DB tạm thời ở một lần ghi **sau** `claim` làm job kẹt: command được giao lại nhưng `claim` chỉ nhận `PENDING` | `advance` lỗi một lần → lần giao lại trả `None`, job ở `DOWNLOADING` | `_write_with_retries`: thử lại lần ghi đó tối đa 3 lần (nghỉ 0,5 s, 2 s). Lỗi `DomainError` (chuyển trạng thái sai luật) **không** thử lại. Nếu commit đã thành công mà câu trả lời bị mất, lần thử lại thấy 0 dòng; handler đọc lại job, cùng `attempt` và đã rời bước cũ thì đi tiếp. DB sập lâu hơn vẫn kẹt (đợt 5: bộ quét) |
| 2 | Worker mặc định ghép **Whisper thật** với **byte giả** của `FakeMediaPreparer` | Mọi job `FAILED PERMANENT` ("Invalid data") | `build_worker` chọn **theo cặp**: không có preparer thật → chế độ demo (`FakeMediaPreparer` + `FakeTranscriber`, có log cảnh báo; lúc sửa điểm này chưa qua cache, từ PR #30 thì qua cache, xem 17.5); có preparer thật → transcriber theo `TRANSCRIBER_PROVIDER`, bọc cache của A |
| 3 | Job `FAILED` nhưng bài học vẫn `PROCESSING`, nên `SubmitMediaJob` từ chối gửi lại | Kiểm bằng code: design ghi "Khi lỗi, gọi `Lesson.mark_failed()`" | `_fail`: một transaction, khóa **Lesson → Job** (như `SubmitMediaJob`), `fail_running`, nếu job thật sự `FAILED` thì `lesson.mark_failed(reason)`. Job `CANCELLED` chưa đụng bài học (còn chờ A, E) |
| 4 | Đổi provider hoặc model vẫn đọc transcript cũ từ cache | Khóa `transcript:v1:{sha}:{lang}:{ts}` không có provider/model | **Phạm vi A**: đề xuất thêm provider + model vào khóa. Phía C đã giảm rủi ro: cặp demo không ghi vào cache |

```mermaid
flowchart TD
    W[write: advance / fail] -->|ok| R[kết quả]
    W -->|DomainError| X[ném ngay: lỗi lập trình]
    W -->|lỗi khác| D{còn lượt thử?}
    D -->|có| S[nghỉ 0,5 s / 2 s] --> W
    D -->|hết| E[ném → WorkerLoop đẩy command lại; job kẹt, chờ đợt 5]
    R -->|None sau khi đã thử lại| Q[đọc lại job]
    Q -->|cùng attempt, đã rời bước cũ| R2[đi tiếp với job đọc được]
    Q -->|khác| N[None: bỏ lượt]
```

**Kiểm thử:** 7 test mới trong `test_process_media_handler.py` (thử lại rồi đi tiếp, commit đã xong mà mất câu trả lời,
giới hạn 3 lần, không thử lại lỗi `DomainError`, bài học `FAILED`, thứ tự khóa Lesson → Job, job bị hủy không đụng bài
học); `test_worker_composition.py` (cặp demo, cặp thật); đầu-cuối PostgreSQL: job lỗi → bài học `FAILED` → gửi lại được.
Gỡ phần "đọc lại" thì test tương ứng đỏ. Cả bộ: **887 passed, 1 skipped**; ruff sạch.

**Review vòng 2 — giới hạn còn lại (để đợt 5):** transaction `claim()` đầu tiên nằm ngoài phần thử lại. Nếu commit
`DOWNLOADING` thành công mà câu trả lời bị mất, handler ném lỗi, command được giao lại, `claim` thấy 0 dòng: job kẹt
`DOWNLOADING`. Không vá bằng "đọc lại thấy cùng `attempt` + `DOWNLOADING` thì đi tiếp", vì không phân biệt được với lần
nhận của **worker khác**. Cần mã nhận việc riêng mỗi lượt (`claim_token`/lease, có migration), đây là hướng lease. *(Đợt 5
chọn không làm lease: bộ quét đánh `FAILED` job kẹt quá 60 phút, nên lỗi này được dọn sau thời hạn đó chứ không phát hiện ngay.)*

**Câu hỏi vấn đáp:**
- *Sao không để command giao lại tự "tiếp tục" job đang chạy?* Vì command trùng (client gửi hai lần) cũng là giao lại;
  cho tiếp tục thì hai worker cùng xử lý một job. Chống trùng dựa vào `claim` chỉ nhận `PENDING`.
- *Sao lần ghi sau `claim` đọc lại được mà `claim` thì không?* Sau `claim`, job ở bước mà chỉ lượt chạy này có thể đưa
  tới (cùng `attempt`, chỉ một worker thắng `claim`). Còn `DOWNLOADING` sau `claim` có thể do bất kỳ worker nào ghi.
- *Thử lại một lần ghi có an toàn không?* Có, vì lần ghi có điều kiện (`status` + `attempt`): ghi lần hai không làm đổi hai
  lần; ca "đã ghi mà mất trả lời" được nhận ra bằng cách đọc lại.

### 17.1 Review vòng 3 (bốn điểm, đều tái hiện được rồi sửa theo TDD)

| # | Vấn đề | Tái hiện | Sửa |
|---|---|---|---|
| 1 | Lần **đọc lại xác nhận** (sau commit mất phản hồi) nằm ngoài vòng thử lại | Đọc lại gặp lỗi kết nối → handler thoát dù còn lượt; job kẹt `TRANSCRIBING` | Đưa `_already_written` vào trong `try` của `_write_with_retries`: lỗi lúc đọc lại được thử lại như lỗi lúc ghi |
| 2 | Lỗi không có message (`TranscriptionFailedError()`) | `Job` từ chối lý do rỗng (`InvalidJobError`) → job kẹt `TRANSCRIBING` | `_reason(error, mặc định)`: dùng message nếu có chữ, không thì câu mặc định; áp dụng cho cả nhánh chuẩn bị media và phiên âm |
| 3 | Mã ngôn ngữ Whisper không hỗ trợ (`en-US`, `EN`) bị ghi TRANSIENT | Model thật: `ValueError: 'en-US' is not a valid language code`, ngoài khối bắt lỗi giải mã | Adapter chuẩn hóa (`normalize_language`: chữ thường, lấy phần trước `-`/`_`) và kiểm theo danh sách của faster-whisper **trước khi nạp model**; mã không hỗ trợ → `TranscriptionFailedError` (PERMANENT: người dùng sửa ngôn ngữ của bài học rồi gửi lại) |
| 4 | Video không có track audio → `IndexError` từ faster-whisper → TRANSIENT | Decoder thật với mp4 chỉ có hình | Tại biên giải mã: mở bằng PyAV, không có `streams.audio` → `ValueError` → `TranscriptionFailedError`. **Không** bắt mọi `IndexError` (sẽ che lỗi thư viện) |

**Kiểm thử:** 12 test mới (đọc lại bị lỗi một lần; hai kiểu lỗi phiên âm rỗng; lỗi chuẩn bị media rỗng; 4 dạng mã ngôn
ngữ được chuẩn hóa; 3 mã không hỗ trợ không chạm tới model; video không audio với decoder thật, tự bỏ qua nếu không cài
PyAV/faster-whisper). Test Whisper thật vẫn qua. Cả bộ với PostgreSQL + Redis: **899 passed, 1 skipped**; ruff và
`git diff --check` sạch.

**Cập nhật (mục 17.13):** danh sách mã giờ lấy từ `model.supported_languages`, nên model nhiều ngôn ngữ được kiểm **sau**
khi nạp. Nên kiểm mã ngôn ngữ ngay ở API khi tạo bài học (phần của A) để người dùng biết
sớm, thay vì chờ worker báo lỗi.

**Câu hỏi vấn đáp:** *Sao mã ngôn ngữ sai là PERMANENT?* Retry với cùng dữ liệu sẽ lỗi y hệt; muốn khỏi lỗi thì phải đổi
dữ liệu (ngôn ngữ của bài học), nên đó là lỗi của đầu vào, không phải sự cố tạm thời.

### 17.2 Review vòng 4–5

- **CI không cài faster-whisper:** hai test dùng model giả vẫn để adapter tự đọc danh sách ngôn ngữ của faster-whisper →
  `ModuleNotFoundError` trên CI. Sửa trong helper `adapter()` của test: mặc định `supported_languages={"en", "vi"}`. Từ đây
  mỗi lần kiểm đều chạy thêm một lượt giả lập không có `faster_whisper`/`av` (chặn import rồi chạy pytest).
- **`fail_running` nhận cả bước chưa claim:** gọi với `current=PENDING` thì job `PENDING → FAILED`, trái hợp đồng "job đã
  được nhận". Sửa: `CLAIMED_STATUSES = {DOWNLOADING, TRANSCRIBING, SEGMENTING}` và `require_claimed_step()` đặt **một lần
  trong cổng** `JobRepository`, cả hai adapter gọi trước khi khóa dòng. Bước khác → `InvalidJobError` (lỗi của người
  gọi), **không** trả `None`, vì `None` nghĩa là "lượt chạy hết hiệu lực, bỏ qua lặng lẽ" và sẽ che lỗi lập trình. Test:
  in-memory với `PENDING`/`DONE`/`FAILED`/`CANCELLED`, PostgreSQL với `PENDING`; job giữ nguyên trạng thái và `version`.
- Kết quả: giả lập CI (không Whisper) **903 passed, 2 skipped**; có Whisper **904 passed, 1 skipped**; ruff và
  `git diff --check` sạch.

**Câu hỏi vấn đáp:** *Sao `advance` không cần kiểm như vậy?* `PendingState` không cho `advance`, nên `Job` đã ném lỗi
trước khi ghi; còn `fail()` ở `PENDING` là hợp lệ (đường của `fail_pending`), nên repository phải tự chặn.
**Cập nhật (mục 17.17):** giờ `advance` cũng kiểm bằng cùng luật.

### 17.3 Review vòng 6

- **[P2→ thực tế nặng hơn] Codec không mở được làm sập worker.** WAV có mã định dạng lạ (`0x1234`, `0xFFFE`) vẫn được
  PyAV liệt kê một audio stream nhưng `codec_context` là `None`; `decode_audio` làm tiến trình chết **SIGBUS (exit 138)**
  (PyAV 15.1, faster-whisper 1.2.1). Sập tiến trình thì mất cả command đã `BRPOP`, job kẹt. Sửa ở biên giải mã: nếu
  không audio stream nào có `codec_context` → `ValueError` → `TranscriptionFailedError` (PERMANENT). Test RED chạy riêng
  thấy pytest chết exit 138, sau khi sửa thì xanh. Trong luồng thật B chuẩn hóa về WAV PCM bằng FFmpeg nên khó gặp, chưa
  xác nhận file như vậy có lọt qua B hay không.
- **[P3] Test Whisper thật phụ thuộc `say`.** Test giờ nhận `WHISPER_TEST_AUDIO` (đường dẫn tới bản ghi câu
  `SPOKEN_SENTENCE`) để kết quả giống nhau trên mọi máy; không có thì dùng `say`, và nếu `say` sinh file 0 frame thì
  skip với lý do rõ ràng thay vì thất bại khó hiểu. Hai đường `say` và file cố định đều qua; nhánh "file rỗng" chưa tái
  hiện được trên máy này. Chưa commit mẫu ghi âm vào repo (xem 17.4).
- Kết quả: giả lập CI **903 passed, 4 skipped**; có Whisper **906 passed, 1 skipped**; ruff và `git diff --check` sạch.

- **Vòng 7: kiểm đúng stream được giải mã.** faster-whisper chỉ giải mã stream audio **đầu tiên**
  (`container.decode(audio=0)`, `faster_whisper/audio.py`), nhưng điều kiện cũ chỉ từ chối khi *mọi* stream thiếu codec.
  Stream đầu hỏng + stream sau tốt sẽ lọt. Tách `check_first_audio_stream(container)` và kiểm `streams[0].codec_context`.
  Test bằng container giả (khó tạo file thật có hai stream như vậy): ca hỗn hợp đỏ với điều kiện cũ, xanh sau khi sửa.
  Chưa tái hiện SIGBUS với file nhiều stream thật. Kết quả: giả lập CI **907 passed, 4 skipped**; có Whisper
  **910 passed, 1 skipped**; test adapter khi bật Whisper thật 27 passed.

### 17.4 Mẫu ghi âm cố định (đã chốt)
Kiểm chứng chính dùng bản ghi cố định qua `WHISPER_TEST_AUDIO`; `say` chỉ là cách chạy nhanh trên macOS. **Không commit
file ghi âm vào repo** (quyết định của tác giả phần C): mỗi người tự ghi câu `SPOKEN_SENTENCE` và trỏ biến môi trường tới
file đó, ví dụ `RUN_WHISPER_TESTS=1 WHISPER_TEST_AUDIO=/đường/dẫn/mau.wav pytest tests/test_whisper_transcriber.py -k real`.

### 17.5 Phối hợp với PR #25 của A: `fingerprint` trong khóa cache

A thêm property trừu tượng `TranscriberPort.fingerprint` và đưa nó vào khóa `transcript:v2:{fingerprint}:…`, để đổi
provider/model không còn đọc nhầm transcript cũ. Vì là trừu tượng, lớp nào thiếu thì **không tạo được đối tượng**; merge
thử PR #25 vào nhánh đợt 3 làm vỡ `WhisperTranscriber` và hai transcriber giả trong test handler.

- `WhisperTranscriber.fingerprint` = `whisper:{model}:{device}:{compute_type}:{vad|novad}:{POSTPROCESS_VERSION}`, ví dụ
  `whisper:base:cpu:int8:vad:v1` (thêm thiết bị ở mục 17.13). A gợi ý `whisper:{model}`; C thêm các thành phần cũng làm đổi kết quả, đúng nguyên tắc
  trong docstring của port. Tạo từ giá trị constructor nên đọc nó **không nạp model**. Sửa cách `_run` làm sạch segment
  thì tăng `POSTPROCESS_VERSION`.
- Transcriber giả trong test: `fingerprint = "test:v1"` (thuộc tính lớp ghi đè được property trừu tượng).
- Thêm trước khi PR #25 merge: trước đó thừa nhưng vô hại, sau đó là bắt buộc.
- **Kiểm:** merge thử PR #25 trong worktree tạm: 923 passed (giả lập CI) và 926 passed (có Whisper), test Whisper thật và
  test cache của A cùng qua (test tích hợp bỏ qua vì không đặt DB, tránh va chạm với tiến trình khác dùng chung DB). Trên
  nhánh thật với PostgreSQL + Redis: **1000 passed, 8 skipped** (giả lập CI) và **1003 passed, 5 skipped** (có Whisper).
- **PR #25 đã được merge vào nhánh đợt 3 ở local** (`3feabee`), và sau đó trên GitHub.
- **Chế độ demo: tạm tắt cache rồi bật lại.** Review sau PR #25 chỉ ra (đã kiểm trên Redis thật): `CachedTranscriber`
  không bắt lỗi của `cache.get`/`cache.set`, nên Redis lỗi thì job `FAILED` (kể cả khi đã phiên âm xong), và
  `TRANSCRIPT_CACHE_TTL_SECONDS=0` bị gửi thành `SET EX 0` mà Redis từ chối. C tạm cho demo chạy không cache và mở issue
  #28 cho A. **PR #30 của A** sửa hai điểm đó (lỗi cache thành cache miss/bỏ qua ghi, `0` thành `ex=None`); đã kiểm bằng
  chính các kịch bản tái hiện (job đi tới `SEGMENTING`). Sau khi merge PR #30 vào nhánh đợt 3 ở local (`b287fbf`), demo
  đi qua `CachedTranscriber(FakeTranscriber)` trở lại: Decorator chạy trong luồng thật khi demo. Test đầu-cuối
  `test_the_demo_worker_runs_through_the_transcript_cache` dùng **một mã ngôn ngữ riêng cho mỗi lượt chạy** (`FakeTranscriber`
  nhận mọi mã, và mã ngôn ngữ nằm trong khóa), nên khóa của test là duy nhất: test kiểm đúng khóa đó có được ghi và chỉ
  xóa khóa đó trong `finally`. Bản đầu quét và xóa cả `transcript:v2:fake:v1:*` rồi chỉ kiểm "có khóa nào đó": một lượt
  chạy khác có thể bị xóa mất cache hoặc tạo khóa làm test xanh nhầm (review). Test về dòng job hỏng cũng được truyền
  `FakeTranscriber` trực tiếp để không ghi khóa vào Redis dùng chung.
- **Giới hạn (review):** điểm 3 của issue #28 **có xảy ra trong chế độ demo**: bài học `"auto"` có thể nhận kết quả cache
  của bài học `""` (cùng khóa `auto`), với `result.language = "en"`. Handler (cả đợt 4) chưa dùng `result.language` nên chưa
  gây hại; trước đợt 4 cần A sửa khóa. **Cập nhật:** A đã sửa ở PR #31 (`None` thành đoạn khóa `detect`, chuỗi khác thành `lang=…`) và PR #32 (chuẩn hóa `""` thành `None`, mục 17.8); nhánh đợt 3 đã có cả hai. Trước đó tôi khẳng định "không có đường chạy nào" là sai: chỉ đúng với Whisper. Cả bộ: giả lập CI **1026 passed,
  8 skipped**; có Whisper **1029 passed, 5 skipped**.

**Câu hỏi vấn đáp:** *Sao `fingerprint` lấy từ adapter mà không từ `Settings`?* Settings nói cái gì *nên* chạy, khóa cache
cần cái gì *đã* chạy; hai thứ lệch nhau khi test hoặc khi có decorator ở giữa (lập luận của A trong PR #25).

### 17.6 Không để chi tiết hạ tầng tới người dùng

`job.error` và `Lesson.error_message` được API trả về (`schemas/lessons.py`), nên chúng là **thông báo công khai**. Trước
đây có bốn chỗ ghi nguyên văn lỗi nội bộ vào đó:

| Chỗ | Trước | Sau |
|---|---|---|
| `_fail_unexpected` (handler) | `"{TênLỗi}: {nội dung exception}"` (có thể chứa host, đường dẫn, mật khẩu) | `UNEXPECTED_FAILURE_MESSAGE` cố định; exception kèm traceback vào log |
| `IngestionMediaPreparer`, `OSError` | `"Media could not be read: {lỗi}"` (đường dẫn server) | `"The media could not be read"`; chi tiết vào log |
| `IngestionMediaPreparer`, lỗi của B | message của B (vd. `Media file not found: /đường/dẫn/tuyệt/đối`) | `"The media was rejected ({mã lỗi của B})"`, ví dụ `MEDIA_TOO_LARGE`: mã là hằng số công khai mà vẫn nói lý do |
| `WhisperTranscriber`, lỗi giải mã | kèm thông báo của PyAV/FFmpeg | `"The audio cannot be decoded"`; chi tiết vào log |

Giống nguyên tắc đợt 2 đã làm với lỗi hàng đợi. Phần còn lại người dùng thấy là dữ liệu chính họ nhập (mã ngôn ngữ,
`media_path`). Ghi chú: logger của dự án tự che `password=…` thành `[REDACTED]`. Test kiểm lý do lỗi công khai không chứa
chi tiết, còn log thì có (4 test, đỏ trước khi sửa). Cả bộ: giả lập CI **1013 passed, 8 skipped**; có Whisper
**1016 passed, 5 skipped**; Whisper thật 29 passed.

**Câu hỏi vấn đáp:** *Sao không hiện nguyên lỗi cho dễ gỡ?* Người gỡ lỗi là người vận hành, đọc log server; người dùng chỉ
cần biết có nên thử lại không. Lộ host, đường dẫn hay chuỗi kết nối là rò rỉ thông tin.

### 17.7 Cấu hình Whisper sai không được âm thầm chạy tiếp

- **Model chỉ hỗ trợ tiếng Anh (`tiny.en`, `base.en`…).** faster-whisper gặp ngôn ngữ khác `en` thì chỉ ghi warning rồi
  tự đổi sang `en` (`faster_whisper/transcribe.py`, dòng 498–503): bài học tiếng Việt nhận transcript tiếng Anh, còn bị
  cache dưới khóa `vi`. Sửa: với model tên kết thúc `.en`, danh sách ngôn ngữ hỗ trợ là `{"en"}`, nên yêu cầu `vi` bị
  từ chối **trước khi nạp model** bằng `TranscriptionFailedError` (PERMANENT), dùng lại đúng cơ chế kiểm mã ngôn ngữ đã
  có. Không cấm model `.en` vì một bản triển khai chỉ dạy tiếng Anh vẫn có thể dùng. Chưa chạy phiên âm thật với `base.en`.
- **`build_worker(transcriber=Whisper)` mà thiếu `preparer`.** Trước đây worker tự thêm `FakeMediaPreparer`, ghép Whisper
  với byte giả. Nay thiếu preparer thì chỉ nhận transcriber có `fingerprint` bắt đầu bằng `fake:` (đúng cả khi được bọc
  `CachedTranscriber`, vì decorator chuyển tiếp `fingerprint`); tổ hợp khác → `ValueError` ngay khi dựng worker.
  **Cập nhật (mục 17.13):** luật `fake:` đã bỏ; luật hiện tại ở mục 17.14.
- Test: 4 test mới (đỏ trước khi sửa). Giả lập CI **1031 passed, 8 skipped**; có Whisper **1034 passed, 5 skipped**;
  Whisper thật 31 passed; ruff và `git diff --check` sạch.

**Câu hỏi vấn đáp:** *Sao từ chối ở adapter mà không để faster-whisper tự xử lý?* Thư viện "xử lý" bằng cách đổi ngôn ngữ
trong im lặng, kết quả sai mà job vẫn `SEGMENTING`. Lỗi rõ ràng sớm tốt hơn dữ liệu sai âm thầm.

### 17.8 Gộp PR #32 của A: ngôn ngữ được chuẩn hóa ở port

**Thay đổi:** `TranscriptionOptions.__post_init__` (file `backend/app/domain/ports/transcriber.py`, code của A) bỏ khoảng trắng hai đầu và chuyển `language` sang chữ thường. Chuỗi rỗng hoặc toàn khoảng trắng thành `None`.

**Ảnh hưởng tới C:** trước đây bài học có `language=""` bị `WhisperTranscriber` từ chối như một mã không hỗ trợ (lỗi PERMANENT). Giờ `""` thành `None` ngay ở port, nên Whisper tự nhận diện ngôn ngữ. Code của C không cần sửa, chỉ cần sửa test:
- bỏ `""` khỏi `test_an_unsupported_language_is_a_transcription_failure`;
- thêm `test_a_blank_lesson_language_is_detected_not_rejected` cho `""` và `"   "`, khẳng định model nhận `language=None`.

**Kiểm chứng:** sau khi merge PR #32 vào nhánh local, cả bộ test chạy với PostgreSQL và Redis thật cho kết quả `1097 passed, 5 skipped`.

**Câu hỏi vấn đáp:** *Vì sao chuẩn hóa ở port mà không ở adapter?* Port là ranh giới chung. Chuẩn hóa một lần ở đó thì Whisper, Fake và lớp cache đều nhận cùng một giá trị, không caller nào phải nhớ chuẩn hóa.

### 17.9 Đường dẫn bị từ chối không lộ ra người dùng

**Lỗi (review đợt 3 tại `6a62103`):** `IngestionMediaPreparer._local_path` từ chối đường dẫn nằm ngoài thư mục media bằng thông báo chứa nguyên `media_path`. Thông báo này được lưu vào `job.error` và `lesson.error_message`, nên một đường dẫn tuyệt đối trên server có thể hiện ra cho người dùng. Đây là cùng quy tắc với mục 17.6: thông báo công khai phải cố định.

**Sửa:** lỗi giờ là `MediaPreparationError("The media path is not allowed", permanent=True)`. Đường dẫn gốc chỉ được ghi vào log server qua `logger.warning`.

**Kiểm chứng:** test `test_a_path_outside_the_media_root_is_refused` trong [test_ingestion_media_preparer.py](../backend/tests/test_ingestion_media_preparer.py) khẳng định thông báo đúng bằng chuỗi cố định. Test đỏ khi chưa sửa code và xanh sau khi sửa. Cả bộ test chạy với PostgreSQL và Redis thật cho `1097 passed, 5 skipped`.

**Giới hạn** *(lúc viết mục này; từ PR #76 adapter là mặc định của worker nên lỗi này có thể xảy ra trong luồng chạy thật, mục 21)*: adapter này chưa được bật trong worker mặc định (worker vẫn ở chế độ demo), nên lỗi chưa xảy ra trong luồng chạy thật.

**Câu hỏi vấn đáp:** *Vì sao không đưa đường dẫn vào thông báo lỗi cho dễ gỡ lỗi?* Thông báo lỗi là dữ liệu người dùng đọc được. Chi tiết gỡ lỗi để trong log server, nơi chỉ người vận hành xem.

### 17.10 Hai điểm review không sửa trong code của C

*(Đã nối ở PR #76: `main()` chọn preparer thật, demo bật bằng `WORKER_DEMO_MODE`, xem mục 21. Đoạn dưới là lời lúc viết mục này.)*

**Worker mặc định chỉ chạy demo.** `main()` dựng worker không có preparer thật, nên (*đợt 3; từ đợt 4 job tới `DONE` và bài học `READY`, nhưng câu là dữ liệu demo*) job gửi qua API dùng media giả, dừng ở `SEGMENTING`, và bài học kẹt `PROCESSING` (lần gửi tiếp bị 409). Đây là ranh giới đợt 3: `DONE` thuộc đợt 4, preparer thật chờ B chốt. Khi nối preparer thật, chế độ demo phải được bật bằng biến môi trường. Chi tiết trong [PART_C_DESIGN.md](PART_C_DESIGN.md).

**`GET /jobs/{id}` trả 500 cho dòng hỏng của người khác** (issue #33, code của A). Endpoint từng dựng entity trước khi kiểm tra quyền, nên job hỏng của người khác trả 500 còn ID không tồn tại trả 404. C báo cho A thay vì tự sửa. **Đã sửa ở PR #34 của A:** `JobRepository.find_by_id_for_owner` lọc chủ sở hữu ngay trong câu truy vấn. PR #34 thêm phương thức trừu tượng vào cổng của C, nên C ghép thử trước rồi merge vào nhánh đợt 3 (`0529197`): `1104 passed, 5 skipped`. PR #34 nay đã vào `develop`, issue #33 đã đóng.

**Câu hỏi vấn đáp:** *Sao biết lỗi mà không sửa?* Mỗi lỗi có chủ sở hữu. Sửa endpoint của A hoặc chặn nhận job sẽ vượt phạm vi C và làm hỏng demo. Ghi lại kèm điều kiện đóng thì người review thấy rõ giới hạn và ai xử lý.

### 17.11 Dòng Lesson hỏng không còn làm command quay vòng mãi

**Lỗi (review đợt 3, đã tái hiện trên PostgreSQL):** đặt `lessons.title` thành chuỗi toàn dấu cách. Khi worker đọc
Lesson trong transaction `claim`, `InvalidLessonError` làm transaction rollback, job về lại `PENDING`, và `WorkerLoop`
đẩy command lại hàng đợi ở mỗi lượt. Cùng loại lỗi với "dòng job hỏng" (mục 17), nhưng cho Lesson.

**Sửa (chỉ trong code của C, không đổi repository của A):**
1. Cổng `JobTransactions` khai báo `StoredLessonUnreadableError` ([job_transactions.py](../backend/app/application/ports/job_transactions.py)).
   Không phải `DomainError`, giống `StoredJobUnreadableError`.
2. Adapter SQL dùng `WorkerLessonRepository`, lớp con của repository của A
   ([database/job_transactions.py](../backend/app/infrastructure/database/job_transactions.py)). Nó chỉ bọc `_to_entity`:
   `DomainError` (vi phạm luật của Lesson) hoặc `ValueError` (giá trị enum lạ) thành `StoredLessonUnreadableError`. Lỗi
   kết nối do câu truy vấn ném ra, không đi qua `_to_entity`, nên vẫn là lỗi thường và được thử lại.
3. `ProcessMediaHandler` bắt lỗi này ngay sau `claim`, trong **cùng transaction**, và gọi `fail_running(...,
   PERMANENT)` với thông báo cố định `"The lesson data cannot be read"`. Không khóa và không sửa Lesson, vì không đọc
   được nó.

```mermaid
sequenceDiagram
    participant L as WorkerLoop
    participant H as ProcessMediaHandler
    participant T as JobTransactions (1 transaction)
    L->>H: handle(command)
    H->>T: jobs.claim → DOWNLOADING
    H->>T: lessons.find_by_id
    T-->>H: StoredLessonUnreadableError
    H->>T: jobs.fail_running(PERMANENT)
    T-->>L: commit; job FAILED, command không quay lại
```

**Kiểm chứng:** `test_a_job_whose_lesson_row_is_corrupt_fails_permanently_in_the_claim` (unit) và
`test_a_corrupt_lesson_row_fails_the_job_instead_of_requeueing_it` (PostgreSQL + Redis thật) đỏ trước khi sửa (job còn
`PENDING`, log "putting it back"), xanh sau khi sửa. Cả bộ: `1106 passed, 5 skipped`.

**Vòng review sau (đã tái hiện trên PostgreSQL):** Lesson đọc được lúc `claim` nhưng hỏng **sau đó**, rồi bước chuẩn
bị media báo lỗi. `_fail` khóa Lesson trước (thứ tự Lesson → Job), `lock()` cũng dựng entity nên vấp
`StoredLessonUnreadableError`. Lỗi này bị thử lại rồi nổi lên vòng lặp; lần giao lại `claim` thấy 0 dòng và bỏ command, nên
job kẹt `DOWNLOADING`. **Sửa:** `_fail` bắt lỗi này ngay quanh `lessons.lock()`, coi như không có Lesson, và vẫn ghi job
`FAILED`. Thứ tự khóa vẫn giữ: `lock()` chạy `SELECT … FOR UPDATE` trước khi dựng entity, nên dòng đã bị khóa khi lỗi xảy
ra. Test: `test_a_lesson_corrupted_after_the_claim_still_lets_the_job_fail` (unit) và
`test_a_lesson_corrupted_after_the_claim_does_not_leave_the_job_running` (PostgreSQL + Redis thật; preparer giả làm hỏng
dòng rồi báo lỗi). Cả hai đỏ khi chưa sửa, xanh sau khi sửa.

**Loại lỗi khi Lesson hỏng sau `claim`:** bản sửa đầu giữ lỗi media ban đầu, nên timeout tạm thời cho ra `TRANSIENT`.
Thử lại cũng gặp đúng dòng Lesson hỏng đó, nên `_fail` giờ luôn ghi `PERMANENT` với `"The lesson data cannot be read"`.
Test cũ không bắt được vì lỗi media trong test vốn đã `PERMANENT`; giờ test unit chạy cả hai loại, test đầu-cuối dùng
lỗi tạm thời. Cả bộ: `1109 passed, 5 skipped`.

**Giới hạn:** bài học hỏng vẫn ở trạng thái `PROCESSING`, vì không đọc được thì không ghi `FAILED` cho nó qua entity.
Cần người sửa dữ liệu bằng tay (có log `ERROR`).

**Câu hỏi vấn đáp:** *Sao không bắt mọi `Exception` khi đọc Lesson?* Lỗi kết nối là tạm thời, thử lại thì khỏi; dữ
liệu hỏng thì không bao giờ tự khỏi. Bắt mọi lỗi sẽ đánh FAILED cả job chỉ vì mạng chập chờn. Vì vậy chỉ bọc bước dựng
entity, nơi chỉ có lỗi dữ liệu.

### 17.12 Gộp PR #38 của B: lỗi ổ đĩa vẫn là lỗi tạm thời

**Vấn đề:** B bọc `OSError` khi đọc file thành `MediaUnreadableError`, một `DomainError`. Adapter của C coi mọi
`DomainError` của B là PERMANENT, nên lỗi ổ đĩa tạm thời bị ghi sai. Merge không báo conflict ở chỗ này.

**Sửa:** `IngestionMediaPreparer` bắt `MediaUnreadableError` cùng `OSError`, **trước** `DomainError`, và báo TRANSIENT.
Thứ tự quan trọng: Python dùng nhánh `except` khớp đầu tiên.

**Kiểm chứng:** `test_b_s_unreadable_media_is_transient` đỏ trước, xanh sau. Cả bộ: `1246 passed, 5 skipped`.

**Câu hỏi vấn đáp:** *Sao merge sạch mà vẫn sai?* Git chỉ so chữ. Ý nghĩa của lỗi mới phải được đọc và kiểm bằng test.

### 17.13 Review PR #39 của leader

| # | Vấn đề | Xử lý |
|---|---|---|
| 1 | Lần đầu kiểm ngôn ngữ, import `faster_whisper` chạy ngay trên event loop (đo được chặn 0,74 giây) | Chuyển việc kiểm vào `_run`, đã nằm trong thread |
| 2 | Dùng tên nội bộ `_LANGUAGE_CODES` | Dùng thuộc tính công khai `model.supported_languages` sau khi nạp model |
| 3 | Đoán transcriber thật/giả bằng chữ `fake:` | Không đoán nữa: truyền `transcriber` thì phải truyền cả `preparer` (luật này đã thay ở mục 17.14) |
| 4 | Docstring nói transcriber nào cũng có cache | Sửa: chỉ transcriber do `build_worker` tự tạo mới được bọc cache |
| 5 | Lỗi TRANSIENT cũng đánh bài học FAILED | Chưa đổi, thuộc đợt 5: chưa có nơi nào gọi `job.retry()` (mục "Chưa chốt" của design) |
| 6 | `fingerprint` thiếu thiết bị | Thêm `device`: `whisper:base:cpu:int8:vad:v1` |
| 7 | `format` của B có thể không phải MIME | Ghi rõ yêu cầu trong Protocol; code nhánh B hiện mặc định `"wav"` |

**Review Codex sau đó:** chỉ truyền `FakeMediaPreparer()` vẫn ghép byte giả với Whisper. Nay `build_worker` coi đó là cặp
demo và chọn `FakeTranscriber`. Nhận kiểu bằng `isinstance` được vì composition root vốn biết các lớp cụ thể. (Luật
này và điểm 3 được gộp lại ở mục 17.14.) Test: `test_a_fake_preparer_alone_gets_the_fake_transcriber`.

Đổi lại ở điểm 1–2: với model nhiều ngôn ngữ, mã sai chỉ bị từ chối sau khi model đã nạp (chỉ nạp một lần). Model `.en`
vẫn từ chối trước khi nạp, vì danh sách `{"en"}` biết sẵn.

**Kiểm chứng:** test mới trong `test_whisper_transcriber.py` và `test_worker_composition.py` đỏ trước, xanh sau.
Cả bộ với PostgreSQL + Redis: `1250 passed, 5 skipped`; Whisper thật (`RUN_WHISPER_TESTS=1`) cũng xanh.

**Câu hỏi vấn đáp:** *Sao điểm 5 chưa sửa?* Nếu không đánh FAILED, bài học kẹt `PROCESSING` và gửi lại bị 409, trong khi
chưa có chức năng thử lại để gỡ. Đợt 5 làm thử lại thì phải đưa bài học về `PROCESSING` trong cùng transaction.

### 17.14 Review PR #39, vòng 2

**Điểm 1, cặp fake/thật.** Truyền cả `FakeMediaPreparer()` lẫn Whisper vẫn được nhận. Giờ `build_worker` có một luật chung:
media giả (không có preparer, hoặc là `FakeMediaPreparer`) thì transcriber truyền vào phải là `FakeTranscriber`, nếu không
thì `ValueError`. Media thật thì nhận mọi transcriber. Kiểm bằng kiểu (`isinstance`), không bằng fingerprint. Fake bọc
trong `CachedTranscriber` cũng bị từ chối, để khỏi đọc thuộc tính riêng của decorator; cần cache thì đừng truyền transcriber.

**Điểm 2, kiểu của thời lượng.** Gợi ý kiểu không được Python kiểm lúc chạy. `None` hay `"42.5"` làm `math.isfinite` ném
`TypeError`, và handler ghi nhầm TRANSIENT. Giờ `PreparedMedia` từ chối giá trị không phải số bằng lỗi PERMANENT. `bool`
cũng bị từ chối (trong Python nó là `int`), số nguyên quá lớn cũng vậy (`OverflowError`).

**Tự viết lại:** kiểm kiểu trước, rồi mới kiểm `isfinite` và `>= 0`; mọi trường hợp sai đều ra cùng một lỗi PERMANENT.

**Kiểm chứng:** `test_worker_composition.py`, `test_media_preparer.py` đỏ trước, xanh sau. Cả bộ: `1259 passed, 5 skipped`.

**Câu hỏi vấn đáp:** *Sao có `duration_seconds: float` rồi còn phải kiểm?* Gợi ý kiểu chỉ để người và công cụ đọc. Dữ liệu
từ code khác đi vào nên phải kiểm ở biên.

### 17.15 Review PR #39, vòng 3

1. **Giá trị thời lượng sai bị mất dấu.** Thông báo cho người dùng vẫn không có giá trị. Giờ `PreparedMedia` ghi kiểu và
   giá trị vào log máy chủ bằng `logger.warning`, cắt còn 80 ký tự, rồi mới ném lỗi PERMANENT. Hàm `_short_repr` không bao giờ ném
   lỗi: `repr(10**5000)` ném `ValueError`, nên khi đó log chỉ ghi kiểu và `<no repr>` (Codex tìm ra).
2. **Ba chỗ kiểm số gần giống nhau.** Chưa gộp: một chỗ là cache của A (PR #36, nay đã merge), một chỗ là `LocalFileSource` của B.
3. **Docstring của `build_worker`.** Đã nói rõ: ở demo chỉ nhận `FakeTranscriber` trần; muốn có cache thì để
   `transcriber` là `None`.
4. **Docstring đầu file worker (Codex).** Nó ghi "mỗi command một session", là thiết kế cũ của đợt 2. Thực tế mỗi lần
   `JobTransactions.begin()` mở một session và một transaction ngắn. Nhờ vậy worker không giữ khóa DB lúc phiên âm.

**Câu hỏi vấn đáp:** *Sao log có giá trị mà thông báo lỗi thì không?* Người dùng đọc thông báo lỗi, còn log chỉ người
vận hành đọc. Log cần giá trị để tìm nguyên nhân.

**Kiểm chứng:** `test_an_impossible_duration_is_logged_but_not_shown_to_the_user` và
`test_a_long_impossible_duration_is_cut_in_the_log`,
`test_an_impossible_duration_without_a_repr_is_logged_by_type` đỏ trước, xanh sau. Cả bộ: `1264 passed, 5 skipped`.

### 17.16 Review PR #39, vòng 4

1. **Log không biết job nào.** `PreparedMedia` ghi được giá trị sai nhưng không biết `job.id`; lỗi media và lỗi phiên âm
   đã lường trước thì handler không ghi log. Giờ `_fail` ghi **một dòng** cho mọi lỗi đi qua nó: job, lượt, bước, lý do,
   loại lỗi. Lỗi bất ngờ có thêm traceback (`exc_info`), và không bị ghi hai lần.
   Log được ghi **trước** khi ghi DB, nên DB hỏng thì vẫn còn dấu vết. Câu log là "cannot continue", không phải
   "failed", vì lệnh hủy có thể thắng và job thành `CANCELLED`.
2. **Test quá chặt.** Test `<no repr>` so cả danh sách log, nên thêm một log không liên quan cũng đỏ. Giờ chỉ kiểm có dòng đó.
3. **Log của vòng lặp (Codex).** `WorkerLoop` ghi `started job` cả khi job đã `FAILED` hay `CANCELLED`. Giờ ghi
   `handled job <id> (attempt 1): now <trạng thái>`. Test: `test_the_log_gives_the_status_the_job_was_left_in`.
4. **Docstring của dependency API (Codex, file của A).** Nơi chọn Fake hay Whisper là `build_base_transcriber`; dependency chỉ
   gọi hàm đó và bọc cache. Sửa ở đây vì chính PR này đã chuyển chỗ chọn.

**Câu hỏi vấn đáp:** *Sao không truyền `job_id` vào `PreparedMedia`?* Nó chỉ chứa dữ liệu media, không cần biết job.
Handler biết job, nên handler ghi log.

**Kiểm chứng:** `test_a_media_failure_is_logged_with_its_job`, `test_a_transcription_failure_is_logged_with_its_job`,
`test_an_unexpected_failure_is_logged_once_with_its_traceback` đỏ trước, xanh sau. Cả bộ: `1268 passed, 5 skipped`.

### 17.17 Review PR #39, vòng 5

**Vấn đề:** `fail_running` kiểm `current` bằng `require_claimed_step` trước khi chạm DB, `advance` thì không. Gọi `advance`
với `PENDING` vẫn bị `Job` từ chối, nhưng chỉ sau khi đã đọc và khóa dòng; nếu job không tồn tại thì trả `None`, che lỗi
của người gọi.

**Sửa:** cả hai hàm, ở cả hai adapter, gọi `require_claimed_step(tên_hàm, current)`. Thông báo lỗi ghi đúng tên hàm.

**Câu hỏi vấn đáp:** *State đã chặn rồi, sao còn kiểm ở repository?* State kiểm "job có được chuyển bước không". Luật này
kiểm "người gọi có gọi đúng hàm không", và kiểm sớm thì không phải khóa dòng DB.

**Kiểm chứng:** `test_advance_refuses_a_step_that_is_not_a_running_one` (bốn trạng thái) và
`test_advance_refuses_a_pending_step_before_touching_the_database` đỏ trước, xanh sau.
`test_fail_running_names_itself_when_it_refuses_a_step` giữ đúng tên hàm. `test_a_cancel_request_wins_over_an_illegal_target` (Codex) xác
nhận hủy được xét trước `target`; hành vi này có sẵn, chỉ docstring nói chưa đủ. Cả bộ: `1276 passed, 5 skipped`.

## 18. Đợt 4 — Pipeline tách câu và lưu kết quả (ĐÃ TRIỂN KHAI)

### 18.1 Mục đích

Đợt 3 dừng ở `SEGMENTING` và bỏ transcript. Đợt 4 biến transcript (hoặc caption có mốc) thành các câu, lưu vào bài
học, rồi đưa job tới `DONE`.

- **Đầu vào:** danh sách segment (chữ, bắt đầu, kết thúc) và thời lượng audio.
- **Đầu ra:** Lesson `READY` có các câu đánh số từ 0, và Job `DONE`.
- **Vị trí:** tầng Application, thư mục [pipeline/](../backend/app/application/pipeline/__init__.py). Không import
  Whisper, Redis hay SQLAlchemy; `test_architecture.py` kiểm điều này.

### 18.2 Sơ đồ lớp: nhìn thấy Chain of Responsibility ở đâu

```mermaid
classDiagram
    class PipelineHandler {
        -_next
        +set_next(following)
        +handle(context)
        +applies_to(context) bool
        +process(context)*
    }
    class PipelineContext {
        duration_seconds
        pieces
        sentences
        warnings
    }
    PipelineHandler --> PipelineHandler : _next
    PipelineHandler ..> PipelineContext : đọc và sửa
    PipelineHandler <|-- CleanText
    PipelineHandler <|-- DropMusicTags
    PipelineHandler <|-- SplitSentences
    PipelineHandler <|-- MergeShortOrSplitLong
    PipelineHandler <|-- AlignTimestamps
    PipelineHandler <|-- ValidateTimestamps
    ProcessMediaHandler --> PipelineHandler : chỉ biết bước đầu
```

Pattern nằm ở hàm `handle` trong [handler.py](../backend/app/application/pipeline/handler.py):

```python
def handle(self, context):
    if self.applies_to(context):      # bước tự quyết định
        self.process(context)
    if self._next is not None:        # làm hay bỏ qua đều gọi bước kế
        self._next.handle(context)
```

**Vì sao dùng?** Mỗi bước một việc, test riêng được. Thêm hay bỏ bước chỉ sửa `build_segmenting_pipeline()`.
`ProcessMediaHandler` không có `if` nào về `words`.

### 18.3 Sáu bước (4a–4d)

| Bước | Làm gì | Khi nào bỏ qua |
|---|---|---|
| `CleanText` | Chuẩn hóa NFC, gom khoảng trắng, xóa NUL và ký tự không lưu được hay vô hình, bỏ đoạn rỗng. Khoảng trắng cuối từ được chuyển sang đầu từ sau, kể cả qua segment | Không có đoạn nào |
| `DropMusicTags` | Xóa `[nhãn]` đã biết và `♪` ở mọi nơi; `(nhãn)`, `*nhãn*` chỉ xóa khi cả đoạn toàn nhãn; bỏ đoạn không còn chữ hay số, trừ dấu câu đứng riêng có mốc từ (vòng 7) | Không có đoạn nào |
| `SplitSentences` | Gom từ thành câu: ngắt ở dấu hết câu (`. ? ! …` và dấu kiểu Trung, Nhật) hoặc khoảng lặng từ 0,7 s (từ viết tắt trong danh sách ngắn như `Mr.` không tính là hết câu); thêm dấu cách còn thiếu giữa hai segment; gắn dấu câu đứng riêng vào câu trước; mốc từ vô lý thì giữ cả segment | Không có `words` |
| `MergeShortOrSplitLong` | Tách trước: trên 15 s hoặc 25 từ thì tách ở dấu phẩy gần giữa, nếu không có thì ở khoảng lặng dài nhất (bằng nhau, kể cả không có khoảng lặng nào, thì chỗ gần giữa). Chỉ cắt ở chỗ mà cả hai nửa đều có chữ hoặc số. Gộp sau: câu dưới 1,5 s gộp với câu sau; còn ngắn thì thử gộp với câu trước. Cả hai chiều chỉ gộp nếu đúng thứ tự thời gian, nghỉ giữa hai câu dưới 0,7 s và không thành câu quá dài | Không có `words` |
| `MergeShortCaptions` *(thêm sau, mục 22)* | Cue phụ đề không có `words`, ngắn dưới 1,5 s và không kết thúc bằng dấu hết câu thì nối với cue kế (cuối danh sách thì nối cue trước); không nối qua khoảng lặng từ 0,7 s, không tạo câu quá 15 s hoặc 25 từ | Mọi đoạn đều có `words` |
| `AlignTimestamps` | Bắt đầu ở từ đầu, kết thúc ở từ kết thúc muộn nhất; nếu khoảng đó rỗng thì giữ mốc segment | Không có `words` |
| `ValidateTimestamps` | Cắt mốc về trong audio, kéo dài đoạn 0 giây nằm trong audio (0,5–1 s), bỏ đoạn không cứu được, xếp theo thời gian, đánh số | Không có đoạn nào |

Không có `words` thì mỗi segment còn lại (có chữ hoặc số) là một câu và giữ mốc của nó. Ta **không đoán** mốc ở giữa segment. *(Từ mục 22, một cue ngắn và dở dang vẫn được nối với cue kế; ta vẫn không cắt hay đoán mốc bên trong cue.)*

`Piece` là một đoạn đang trên đường thành câu. `words` nằm trong `Piece`, nên bỏ một đoạn nhạc thì từ của nó cũng mất.

### 18.4 Luồng lưu kết quả (4e–4f)

```mermaid
sequenceDiagram
    participant H as ProcessMediaHandler
    participant P as Pipeline
    participant T as 1 transaction
    H->>P: handle(context) — ngoài transaction
    alt không còn câu, hoặc pipeline lỗi
        H->>T: Job FAILED (PERMANENT) + Lesson FAILED
    else có câu
        H->>T: lessons.lock
        H->>T: jobs.complete (khóa Job, kiểm cờ hủy)
        alt có yêu cầu hủy
            T-->>H: CANCELLED, không ghi câu
        else
            H->>T: attach_sentences, replace_sentences, Lesson READY
            T-->>H: commit: DONE và READY cùng lúc
        end
    end
```

- **Vì sao một transaction?** Nếu ghi `DONE` trước rồi lỗi khi ghi câu, người dùng thấy "xong" mà không có câu nào.
- **Vì sao khóa Lesson trước Job?** Xóa bài học cũng khóa theo thứ tự đó. Khóa ngược nhau thì hai bên chờ nhau mãi (deadlock).
- **Vì sao kiểm hủy bên trong `complete`?** Kiểm và ghi nằm dưới cùng một khóa, nên lệnh hủy không chen vào giữa được.
- **Mất phản hồi commit:** lần thử lại thấy 0 dòng, đọc lại job thấy đã `DONE`, nên không ghi lần hai.
- **Lesson bị xóa:** job cũng bị xóa theo, kết thúc êm. **Lesson hỏng:** Job `FAILED`, loại `PERMANENT`.

### 18.5 Cách tự viết lại

1. `PipelineContext`: thời lượng, `pieces`, `sentences`, `warnings`.
2. `PipelineHandler`: `_next`, `set_next`, `handle` (đoạn code ở mục 18.2), `applies_to`, `process` trừu tượng.
3. Mỗi bước là một lớp con, chỉ viết `process` và nếu cần thì `applies_to`.
4. `SplitSentences` (mở code, viết theo thứ tự này):
   - Giữ `current` (các từ của câu đang dở) và `spoken_until` (lúc câu đó nói xong).
   - Với mỗi segment: thiếu dấu cách ở chỗ nối thì thêm vào từ đầu (`_needs_space`, `_opens_by_itself`).
   - Mốc từ không dùng được (`_usable`) hoặc không có từ: đóng câu đang dở, giữ nguyên cả segment nếu có chữ.
   - Với mỗi từ: cần tách khỏi từ trước (`_must_separate`) thì `close()`; thêm từ; từ hết câu thì `close()`.
   - `close()`: có lời nói thì thành một câu; chỉ có dấu câu thì gắn vào câu ngay trước, không gắn được thì bỏ.
   - Hết vòng lặp, `close()` lần cuối.
5. `ValidateTimestamps`: bỏ `NaN`/vô cực → `start = max(0, start)`, `end = min(thời lượng, end)` → đoạn có `start == end >= 0` thì kéo `end` tới đầu đoạn sau (tìm bằng `bisect`), ít nhất 0,5 s, nhiều nhất 1 s, không quá audio → chỉ giữ khi
   `start < end` → sắp xếp → `enumerate` thành `Sentence`.
6. `complete()` của SQL: khóa dòng đúng `attempt` và `SEGMENTING` → có cờ hủy thì `confirm_cancel()`, không thì `job.complete()` → ghi.
7. `_complete` của handler: mở transaction → khóa Lesson → `jobs.complete` → chưa `DONE` thì dừng → `attach_sentences` → lưu.

### 18.6 Kiểm chứng

Chạy trong `backend/` (đặt `TEST_DATABASE_URL`, `TEST_REDIS_URL` trước):

```bash
.venv/bin/python -m pytest -p no:cacheprovider tests/pipeline tests/test_process_media_handler.py tests/integration/test_segmenting_sql.py
```

- **Số mới nhất** (sau review lần hai của PR #52, mục 18.15, chạy với PostgreSQL, Redis và Whisper thật): **1776 passed, 16 skipped** (đã gộp `develop` có PR #42, #53; 12 test FFmpeg thật bị bỏ qua vì máy không cài `ffmpeg`). Ruff sạch.
- Sau đó `develop` có thêm PR #43 và #21, chưa gộp vào nhánh; gộp thử trên bản chép: **1793 passed, 16 skipped**.
- Lúc xong 4a–4g: 1352 passed, 5 skipped (mốc ban đầu 1250).
- **Đỏ trước:** mỗi bước đều chạy test đỏ trước khi viết code. Ở 4a–4d, lần đỏ đầu là lỗi import vì file chưa có, nên
  không chứng minh từng test bắt được lỗi.
- **Vì vậy làm hỏng thử 13 chỗ:** 12 chỗ bị bắt ngay. Một chỗ lọt (bỏ bước gộp khỏi chuỗi); đã thêm test
  `test_the_chain_also_merges_short_sentences` và giờ bị bắt.
- **Whisper thật** (model `base`, giọng macOS `say`): audio 6,048 s, Whisper trả `end` 6,18 s, câu lưu ra có `end` 6,048 s, job `DONE`.
  Lần này dùng kho bộ nhớ, không dùng PostgreSQL.

### 18.7 Phát hiện trong lúc làm

| Phát hiện | Xử lý |
|---|---|
| Ký tự NUL, surrogate lẻ: PostgreSQL không lưu được, thử lại vẫn lỗi, job kẹt | `CleanText` xóa; có test với PostgreSQL thật (NUL) |
| `Sentence` cho phép `start == end` và `NaN` | `ValidateTimestamps` chặn; không sửa entity của A |
| Hai segment chồng thời gian có thể bị gộp ngược chiều | Đã sửa, có test: từ đi lùi thời gian thì bắt đầu câu mới |
| Từ không khớp với chữ của segment (nhãn bị chẻ thành nhiều từ nay đã giữ được, mục 18.11) | Bỏ `words`, dùng mốc segment, ghi cảnh báo |
| Bài làm cũ của D nhớ số thứ tự câu, xử lý lại bài có thể trỏ sang câu khác | Tạm chặn xử lý lại bài `READY` (mục 18.14). Sửa tận gốc chưa làm, issue #50 |
| Đoạn chỉ có dấu câu (`...`) | Không bao giờ thành một câu riêng, vì không có gì để nghe. Có mốc từ thì gắn vào câu trước hoặc câu đang dở, không thì bỏ (vòng 7, mục 18.11) |

**Gộp `develop` sau khi PR #39 merge:** đợt 3 thêm luật "mỗi lỗi ghi một dòng log có tên job" (mục 17.16). Merge không báo
xung đột ở chỗ này, nhưng hai lỗi của đợt 4 chưa theo luật: pipeline lỗi bị ghi hai lần, và Lesson mất lúc lưu không ghi
dòng nào. Đã sửa bằng hàm chung `_log_failure`. Hai test đỏ trước, xanh sau:
`test_a_pipeline_bug_is_logged_once_with_its_traceback`, `test_a_lesson_missing_at_the_save_is_logged_with_its_job`.
Cả bộ: **1394 passed, 5 skipped**.

**Gộp `develop` sau khi PR #36 của A merge:** không xung đột, code của C không phải sửa. Cả bộ với PostgreSQL + Redis:
**1411 passed, 5 skipped** (số lúc đó; số hiện tại ở mục 18.6). Whisper thật: 34 passed. Ruff và kiểm OpenAPI sạch. Chưa chạy test frontend.

PR #36 ảnh hưởng tới C:

- Cache kiểm dữ liệu cả khi **đọc** và khi **ghi**. Entry hỏng thì bỏ và phiên âm lại, job không còn thất bại vì cache.
- Nếu Whisper trả mốc âm, kết quả không được lưu vào cache, nhưng câu vẫn đúng vì `ValidateTimestamps` nâng mốc về 0.
  Nay `WhisperTranscriber` đã nâng mốc âm về 0, nên kết quả được cache (mục 18.10).
- Cache không chặn `end < start`. A đồng ý để `ValidateTimestamps` của C bỏ các đoạn đó.
- `segments: []` trong cache vẫn được coi là hợp lệ. Khi đó job `FAILED` với lý do không có câu nào.

### 18.8 Giới hạn

- Phụ đề không có mốc từng từ, nên mỗi đoạn phụ đề vẫn là một câu.
- Luật 25 từ đếm theo "từ" của Whisper. Tiếng Nhật, tiếng Trung thường ra từng chữ một, nên câu bị coi là dài sớm hơn.
- Chỉ vài từ viết tắt (`Mr. Mrs. Ms. Dr. Prof. St. Mt. vs. e.g. i.e. U.S.`) không bị coi là hết câu; từ khác (`etc.`, `p.m.`) vẫn ngắt.
- `U.S.` hay `St.` (sau tên đường) đứng cuối câu thì hai câu dính làm một, vẫn trong giới hạn 15 s hoặc 25 từ.
- `(laughs)` nằm lẫn trong lời nói được giữ lại trong câu. Thẻ HTML trong caption (`<i>`) chưa được xóa.
- Một câu quá dài không có chỗ ngắt an toàn thì giữ nguyên và ghi cảnh báo.
- Dấu nháy đứng riêng ngay sau lời nói, không có dấu cách đầu, bị coi là dấu đóng: `He said` | `'` | `hello.'` thành
  `He said' hello.'`. Dừng sửa ở đây: ca viết tay, chưa thấy Whisper thật trả như vậy, thêm luật thì code khó viết lại.
- Dấu câu không có mốc từ, hoặc đứng sau segment không có mốc từ, bị bỏ.
- Đoạn 0 giây nằm đúng cuối audio vẫn bị bỏ, có ghi cảnh báo.
- Người nói chậm, các từ cách nhau từ 0,7 s, thì mỗi từ thành một câu. Chưa thử giọng thật để chỉnh ngưỡng.
- Hàng chục nghìn token dấu câu liên tiếp thì `SplitSentences` chậm (20.000 token mất khoảng 12 s).
- Segment cắt giữa một từ (`Hel` + `lo`) vẫn bị thêm dấu cách.
- Bài `ready` không gửi xử lý lại được (409), để câu không đổi giữa phiên luyện (issue #50, mục 18.14).
- Đoạn 0 giây được kéo dài ít nhất 0,5 s có thể chồng lên câu sau, nên phát câu đó nghe lẫn một chút.
- Tiếng Việt: pipeline giữ đúng dấu, nhưng model `base` nghe sai nhiều, `small` khá hơn. Chưa thử giọng người thật.
- Lúc viết mục này worker mặc định vẫn chạy demo (từ PR #76 là media thật, mục 21). Database sập lâu hơn số lần thử thì job vẫn kẹt (đợt 5).

### 18.9 Câu hỏi vấn đáp

- *Khác gì gọi sáu hàm liên tiếp?* Mỗi bước tự quyết định làm hay bỏ qua, và tự chuyển tiếp. Nơi gọi chỉ biết bước đầu.
- *Trong CoR gốc, bước xử lý xong thì dừng. Sao ở đây đi tiếp?* Đây là biến thể pipeline: dữ liệu cần qua mọi bước. Phần
  giữ lại của CoR là quyền quyết định của từng bước và liên kết `_next`.
- *Một chuỗi dùng cho nhiều job có lẫn dữ liệu không?* Không. Bước không giữ dữ liệu; mọi thứ nằm trong context của từng job.
- *Vì sao pipeline lỗi là PERMANENT?* Nó chỉ tính toán. Cùng dữ liệu thì lần sau lỗi y hệt.
- *Sao phải có Validate khi `Sentence` đã kiểm?* `Sentence` không biết thời lượng audio, và chấp nhận `NaN`.
- *Chạy lại có trùng câu không?* Không. `replace_sentences` thay cả danh sách; test chạy lại với ít câu hơn và nhiều câu hơn.
  Người dùng thì không gửi lại được bài đã `READY` (mục 18.14).

### 18.10 Mốc từng từ (4h)

**Mục đích.** Whisper trả thời gian của từng từ, nên pipeline biết cắt câu ở đâu cho đúng.

```mermaid
flowchart LR
    W["Whisper thật<br/>word, start, end"] --> T["WhisperTranscriber<br/>TranscriptWord"]
    T --> C["CachedTranscriber (A)<br/>khóa transcript:v4"]
    C --> X["PipelineContext.from_segments<br/>Word trong Piece"]
    X --> S["CleanText → DropMusicTags → SplitSentences<br/>→ MergeShortOrSplitLong → Align → Validate"]
```

| Nơi | Ai làm | Việc |
|---|---|---|
| `TranscriptSegment.words`, cache v4 | A (PR #45) | Chỗ chứa và lưu mốc từng từ |
| `WhisperTranscriber._run` | C | Bật `word_timestamps=True`, đổi từ của Whisper thành `TranscriptWord` |
| `PipelineContext.from_segments` | C | Đổi `TranscriptWord` thành `Word` của pipeline |

**Các quyết định:**

- **Không cắt khoảng trắng đầu của từ.** Nối bằng `"".join(...)` thì tiếng Anh có cách, tiếng Nhật không bị thêm cách.
- **Mốc âm thành 0.** Cache của A từ chối mốc âm; không sửa thì lần nào cũng phải phiên âm lại. `NaN` và vô cực giữ
  nguyên, vì đó là dữ liệu hỏng: đổi thành 0 sẽ che lỗi. `SplitSentences` gặp chúng thì dùng mốc của segment.
- **`POSTPROCESS_VERSION` từ `v1` lên `v2`.** Số này nằm trong khóa cache, nên kết quả cũ không có từ sẽ không bị đọc lại.
- **Tách trước, gộp sau.** Chạy thật thấy "Yes," đứng riêng: câu sau quá dài nên không gộp được, dù nó sắp bị tách. Nay
  tách câu dài trước, rồi "Yes," gộp với phần đầu. Gộp không bao giờ tạo câu quá dài, nên không cần tách lại.

**Tự viết lại:**

1. `_seconds(x)`: đổi ra `float`; hữu hạn và âm thì trả 0, còn lại trả nguyên.
2. `_words(segment)`: với mỗi từ, tạo `TranscriptWord(w.word, _seconds(w.start), _seconds(w.end))`. `segment.words` có thể là `None`.
3. Gọi `model.transcribe(..., word_timestamps=True)`, truyền `_words(s)` vào `TranscriptSegment`.
4. `from_segments`: chép từng `TranscriptWord` sang `Word`.

**Kiểm chứng:** cả bộ (PostgreSQL, Redis, Whisper thật): **1436 passed, 4 skipped** (số lúc đó; số mới ở mục 18.6). Ruff, OpenAPI sạch. 8 test đỏ trước khi có code; làm hỏng thử 8 chỗ, cả 8 bị bắt.
Whisper `tiny` thật với giọng máy (Anh, Việt, Nhật, Trung, Pháp): nối các từ khớp chữ của đoạn, đọc lại từ cache giống hệt.

**Chưa kiểm:** giọng người thật, file dài, tốc độ khi bật mốc từng từ, frontend.

**Câu hỏi vấn đáp:**

- *Vì sao có cả `TranscriptWord` và `Word`?* `TranscriptWord` là hợp đồng của cổng phiên âm (A). `Word` là dữ liệu riêng của
  pipeline. Cổng đổi thì chỉ sửa một chỗ: `from_segments`.
- *Quên tăng `POSTPROCESS_VERSION` thì sao?* Cache có thể trả kết quả cũ không có từ, câu không được tách mà không báo lỗi.
- *Pipeline có phụ thuộc Whisper không?* Không. Nó chỉ nhận `TranscriptSegment`; không có từ thì các bước tự bỏ qua.

### 18.11 Codex review đợt 4

| Điểm | Xử lý |
|---|---|
| Từ đầu kết thúc sau từ cuối: câu bị cắt sớm | Sửa: `last_end` lấy từ kết thúc muộn nhất, dùng ở cả Align và khi đo độ dài |
| Mốc từ rỗng (`2–2`): câu bị bỏ | Sửa: giữ mốc của segment |
| Nhãn dính vào từ, hoặc trải qua nhiều từ: mất mốc của mọi từ | Sửa: tìm nhãn trên chuỗi đã nối, chỉ xóa phần chữ thuộc nhãn |
| Làm tròn 3 số cho phép câu 15,0004 s | Sửa: làm tròn 6 số, chỉ để bỏ sai số của số thực |
| Dấu kết hợp nằm riêng một từ: lệch sau chuẩn hóa NFC | Không sửa: câu vẫn đúng chữ, dùng mốc segment; chưa thấy Whisper trả như vậy |

**Cách xóa nhãn:** nối chữ của mọi từ → tìm nhãn → đánh dấu vị trí thuộc nhãn → với mỗi từ, thay phần đó bằng khoảng
trắng. Từ rỗng thì bỏ; từ sau nhãn có khoảng trắng đầu để không dính vào từ trước.

**Kiểm chứng:** 9 ca đỏ trước, rồi xanh; làm hỏng thử 7 chỗ, cả 7 bị bắt. Cả bộ: **1446 passed, 4 skipped**.

**Vòng 2:**

| Điểm | Xử lý |
|---|---|
| Khoảng trắng ở cuối từ, hoặc là một từ riêng: hai từ bị dính | Sửa: `CleanText` chuyển khoảng trắng đó sang đầu từ kế tiếp |
| Mốc từ nằm sau khi audio kết thúc: mất câu | Sửa: `SplitSentences._usable` bỏ mốc từ, giữ cả segment |
| Nhiều câu không có thời gian cùng phát cả segment | Sửa: `_usable` thấy một câu không có khoảng nào thì giữ cả segment một lần |
| Hai câu cùng mốc bắt đầu bị đảo thứ tự | Sửa: `ValidateTimestamps` chỉ xếp theo mốc bắt đầu |

`_usable` chia thử các từ thành câu. Câu nào cũng phải có một khoảng trong audio; không thì dùng segment. Một từ rỗng
nằm trong câu bình thường không sao. Đổi lại: một câu lỗi làm cả segment đó không được tách, nhưng không mất chữ.

**Kiểm chứng vòng 2:** 7 ca đỏ trước, rồi xanh (`tests/pipeline/test_odd_word_times.py`). Cả bộ lúc đó: **1456 passed, 4 skipped**.

**Vòng 3:**

| Điểm | Xử lý |
|---|---|
| Khoảng trắng cuối segment mất khi nối sang segment sau | Sửa: `CleanText` mang khoảng trắng đang chờ qua cả segment kế tiếp |
| Nhãn nhạc ở cuối segment, hoặc cả segment là nhãn: hai bên dính nhau (tự tìm thấy) | Sửa: `DropMusicTags` cũng mang `gap` qua segment |
| Từ trước còn đang nói bị coi là khoảng lặng | Sửa: đo khoảng lặng từ `last_end` của nhóm từ, ở cả bước tách câu và tách câu dài |

Vòng 3 chỉ mang khoảng trắng **có sẵn** (vòng 5 thêm dấu cách theo loại chữ): tiếng Nhật nối hai segment vẫn liền.
Cả bộ sau vòng 3: **1462 passed, 4 skipped**.

**Vòng 4:**

| Điểm | Xử lý |
|---|---|
| Đoạn nhạc không có mốc từ làm hai bên dính chữ | Sửa: xem cả nhãn trong `piece.text`, không chỉ trong `words` |
| Chữ và từ khác nhau ở dấu cách (tự tìm thấy) | Sửa: so cả dấu cách; khác thì giữ chữ và mốc của segment |
| Tính lại mốc kết thúc cho cả nhóm ở mỗi từ, rất chậm | Sửa: nhớ mốc lớn nhất trong `spoken_until`, cập nhật khi thêm từ |
| Tách câu dài cũng chậm, và cắt vụn khi các khoảng lặng bằng nhau (tự tìm thấy) | Sửa: tính sẵn bằng `accumulate`; khoảng lặng bằng nhau thì chọn chỗ gần giữa; dùng ngăn xếp thay đệ quy |

*Vì sao đặt lại `spoken_until` ở câu mới?* Câu trước nói chồng lên câu sau không được che khoảng lặng của câu sau.

Đo trên dữ liệu giả không dấu câu: 8.000 từ mất khoảng 0,13 giây, thời gian tăng gần theo số từ. Trường hợp khoảng lặng
dài dần vẫn chậm hơn: 3.000 từ mất khoảng 0,6 giây. Cả bộ sau vòng 4: **1473 passed, 4 skipped**.

**Vòng 5:** hai segment `Hello` và `world.` đều không có dấu cách sẵn thì ra `Helloworld.`. Sửa: `_needs_space` trong
`SplitSentences` xét hai ký tự ở chỗ nối. Có thêm dấu cách, **trừ khi** một bên là chữ không dùng dấu cách (Trung, Nhật,
Thái, Lào, Khmer, Miến Điện), hoặc là dấu câu phải dính liền (`,` `'s` `well-`). Chỉ áp dụng giữa hai segment; bên trong segment tin
dấu cách của bộ phiên âm. Giới hạn: nếu segment cắt giữa một từ (`Hel` + `lo`) thì vẫn thêm dấu cách, vì không có cách nào
biết. Cả bộ sau vòng 5: **1487 passed, 4 skipped**.

**Vòng 6:** vòng 5 coi mọi dấu nháy là phải dính liền, nên `He said` + `'go now.'` ra `He said'go now.'`. Sửa: phân biệt theo
chữ xung quanh. Trước dấu nháy là khoảng trắng: nháy mở. Sau dấu nháy không có chữ: nháy đóng. `'s`, `'ll`, `l'`, `qu'`: dính liền.
Giới hạn: dấu nháy dùng kiểu khác (phương ngữ, ngôn ngữ khác) có thể bị thêm dấu cách. Cả bộ sau vòng 6: **1504 passed, 4 skipped**.

**Vòng 7 (Codex): dấu câu nằm riêng một segment.** `Hello` | `.` | `Next.` thành `Hello Next.`, vì `DropMusicTags` xóa
mọi đoạn không có chữ. Bốn test đỏ trước khi sửa. Cách sửa:

1. `DropMusicTags` giữ dấu câu có mốc từ. Phần thừa sau khi xóa nhãn (`[music].` còn `.`) vẫn bị bỏ.
2. `SplitSentences` gắn dấu câu vào câu đang dở, hoặc câu ngay trước nếu chưa nghỉ 0,7 giây. Không có câu nào thì bỏ.
3. Dấu câu được phép dài 0 giây, vì nó không bao giờ đứng thành một câu.

Không dùng cách "chỉ bỏ đoạn rỗng": segment `...` sẽ thành một câu không có gì để nghe.
Giới hạn: dấu câu không có mốc từ, hoặc đứng sau segment không có mốc từ, vẫn bị bỏ. Dấu nháy đứng riêng ngay
sau lời nói mà không có dấu cách đầu thì không biết là mở hay đóng: `He said` | `'` | `hello.'` thành `He said' hello.'`.
Cả bộ sau vòng 7: **1514 passed, 4 skipped**.

**Vòng 8 (Codex): dấu nháy đứng riêng ở đầu transcript.** `"` | `Hello.` thành `" Hello.`, vì code chỉ coi dấu nháy là
mở khi có dấu cách phía trước. Sáu test đỏ trước khi sửa, gồm hai ca tự tìm thêm: sau khoảng nghỉ và sau segment không có mốc từ.
Cách sửa: `_opens_by_itself` xem ngay trước dấu nháy có lời nói không. Không có thì chắc chắn là dấu mở, nên thêm dấu cách
trước nó; luật cũ lo phần còn lại, dấu cách thừa ở đầu câu được cắt. Cả bộ sau vòng 8: **1523 passed, 4 skipped**.

- *Vì sao tìm nhãn trên chuỗi nối?* `[background` và ` music]` đứng riêng thì không giống nhãn nào; nối lại mới thấy.
- *Vì sao không lấy luôn từ cuối?* Mốc các từ có thể chồng nhau; lấy mốc muộn nhất thì không mất tiếng.

### 18.12 Review PR #52

Người review chạy transcript ngẫu nhiên qua cả chuỗi và tìm ra ba lỗi. Test đỏ trước, rồi sửa.

| Lỗi | Cách sửa |
|---|---|
| Đoạn có `start == end` (phụ đề vào bằng ra, hoặc một từ dài 0 giây) bị bỏ cả chữ | `ValidateTimestamps` kéo `end` tới đầu đoạn sau, trong khoảng 0,5–1 s (xem mục 18.13), không quá audio. Hết chỗ mới bỏ. Đoạn có `end < start` vẫn bị bỏ |
| Gộp câu ngắn qua khoảng lặng dài: "Yes." + 8 s im lặng + "Now listen." | `MergeShortOrSplitLong` chỉ gộp khi khoảng nghỉ dưới `PAUSE_SECONDS` = 0,7 s |
| `PreparedMedia` nhận thời lượng 0, mọi câu bị cắt hết | Cổng từ chối 0, báo `MediaPreparationError` (PERMANENT), đúng cho cả Whisper và phụ đề |

- **Cái giá của luật khoảng nghỉ:** `It` | nghỉ 1 s | `'s me.` nay thành hai câu `It` và `'s me.`. Câu ngắn đứng sau khoảng nghỉ dài cũng giữ nguyên là câu ngắn.
- **Vì sao không dùng thời lượng của Whisper khi bằng 0?** Đường phụ đề không qua Whisper. Chặn ở cổng thì lỗi hiện ra đúng chỗ, với thông báo đúng. B cần trả thời lượng lớn hơn 0.
- **Câu hỏi vấn đáp:** *Sao nhiều nhất 1 giây?* Đó là số C chọn: đủ nghe một câu ngắn. Mốc này là ước lượng, không phải số đo.
- **Kiểm chứng:** 8 test đỏ trước; phá thử 9 chỗ, cả 9 bị bắt; cả bộ **1533 passed, 4 skipped**.

### 18.13 Review lại toàn bộ đợt 4

Một reviewer riêng đọc cả nhánh và chạy 150.000 ca ngẫu nhiên. Năm test đỏ trước khi sửa.

| Lỗi | Cách sửa |
|---|---|
| Tách câu dài tạo câu chỉ có `...` hoặc `(` | `_cut_point` chỉ cắt giữa từ có chữ đầu tiên và từ có chữ cuối cùng. Không có chỗ cắt thì giữ nguyên, ghi cảnh báo |
| Đoạn 0 giây nằm trước audio được đặt vào audio | Chỉ kéo dài khi `start >= 0` |
| Kéo dài ra clip 1 ms | Ít nhất `EMPTY_SPAN_MIN_SECONDS` = 0,5 s, kể cả khi chồng lên đoạn sau |
| Đoạn sẽ bị bỏ vẫn chặn việc kéo dài | Danh sách mốc bắt đầu chỉ lấy đoạn dùng được |
| 40.000 đoạn 0 giây mất 7,5 s | `bisect_right` thay cho quét lần lượt: còn 0,35 s |

Thêm test cho các chỗ làm hỏng mà trước đó không bị bắt: nghỉ đúng 0,7 s (kể cả sai số số thực), đo khoảng nghỉ từ mốc
kết thúc muộn nhất, đầu vào sai thứ tự. Cả bộ sau khi gộp `develop`: **1555 passed, 4 skipped**.

- *Sao cho phép hai câu chồng thời gian?* Clip quá ngắn thì không nghe được. Pipeline vốn đã giữ các câu chồng nhau.
- *`bisect_right` làm gì?* Tìm nhị phân vị trí mốc bắt đầu đầu tiên lớn hơn `start` trong danh sách đã sắp xếp.

### 18.14 Chặn xử lý lại bài `ready` (issue #50)

**Lỗi.** Bài `ready` gửi xử lý lại được. Job xong thì `replace_sentences` thay câu, còn phiên luyện (D) tìm câu theo
`sentence_index`. Đã tái hiện bằng use case thật với kho bộ nhớ: người học gõ đúng câu cũ, bị chấm theo câu mới, 0 điểm.

**Cách sửa (tạm).** `SubmitMediaJob` ném `InvalidJobTransitionError` khi bài đã `READY`: API trả 409, mã
`INVALID_JOB_TRANSITION`. Kiểm tra nằm sau `lessons.lock`, trước khi lưu hay gửi gì. Bài `failed` và `draft` vẫn gửi được.

- **Giới hạn:** chưa xử lý lại được bài đã xong. Sửa tận gốc (phiên bản câu) cần C và D, còn ở issue #50.
- **Kiểm chứng:** test đỏ trước; tắt điều kiện thì test bắt được; cả bộ **1557 passed, 4 skipped** (commit `edfa4f4`).
- **Cần báo:** A (`api-contract.md` chưa ghi trường hợp 409 này), E (chưa kiểm giao diện khi gặp lỗi này).
- **Vì sao không thêm mã lỗi riêng?** Lớp lỗi mới phải khai trong bảng status của API (phần A).
- *Vì sao phải khóa bài trước khi kiểm?* Để trạng thái không đổi giữa lúc đọc và lúc ghi.

### 18.15 Review lần hai của PR #52

20 test đỏ trước khi sửa (một test cũ đòi câu ngắn cuối bài đứng riêng đã được bỏ).

| Lỗi | Cách sửa |
|---|---|
| Nói liền mạch, không dấu câu: 300 từ thành một câu | `_cut_point` bỏ điều kiện "khoảng lặng phải > 0": không có chỗ nghỉ thì cắt gần giữa |
| `I love *music* a lot` mất chữ `music` | `tags_for(text)` chọn mẫu: đoạn còn lời nói thì chỉ xóa `[nhãn]` và `♪`; đoạn toàn nhãn thì xóa cả `(…)`, `*…*` |
| Câu ngắn ở cuối bài hay trước khoảng nghỉ đứng riêng | `_merged` thêm lượt thứ hai gộp ngược; điều kiện chung nằm trong `_joined` |
| `Mr.`, `Dr.` bị coi là hết câu | `_ABBREVIATIONS`, kiểm trong `_ends_sentence` |
| 1.000 đoạn hỏng ghi 1.000 dòng log | Handler dùng `Counter`: mỗi loại một dòng kèm số lần |

- **Giá phải trả:** cắt giữa lời nói liền mạch có thể rơi vào giữa một cụm từ.
- **Vì sao danh sách viết tắt ngắn?** Dễ nhớ, dễ giải thích. Thiếu một từ thì chỉ bị ngắt sớm, không mất chữ.
- **Vì sao gộp ngược là lượt riêng?** Ưu tiên gộp xuôi trước; chỉ câu nào vẫn ngắn mới gộp ngược.
- *`Counter` làm gì?* Đếm số lần xuất hiện của từng cảnh báo giống nhau.
- **Review lần ba:** `I grew up in the U.S. My brother…` ra một câu. Giữ danh sách, ghi vào giới hạn: bỏ `u.s.`/`st.` thì
  `the U.S. embassy` và `St. Mary's` bị cắt giữa câu. Chỉ có danh sách từ thì không phân biệt được hai trường hợp.

## 19. Đợt 5 — Điều khiển job: retry, hủy, quét, tiến độ (ĐÃ TRIỂN KHAI)

### 19.1 Mục đích

Trước đợt 5, job lỗi thì không chạy lại được, không hủy được, người dùng không thấy tiến độ, và job có thể kẹt mãi. Đợt 5 sửa bốn điều đó.

| Bước | Việc | File chính |
|---|---|---|
| 5a | Retry | [retry_media_job.py](../backend/app/application/use_cases/retry_media_job.py), [publish_job.py](../backend/app/application/use_cases/publish_job.py) |
| 5b | Hủy | [cancel_media_job.py](../backend/app/application/use_cases/cancel_media_job.py), [process_media_handler.py](../backend/app/application/handlers/process_media_handler.py) |
| 5c, 5d | Quét job bị quên và job kẹt | [sweep_jobs.py](../backend/app/application/use_cases/sweep_jobs.py), [sweeper.py](../backend/app/worker/sweeper.py) |
| 5e | Tiến độ | [job_progress.py](../backend/app/application/ports/job_progress.py), [redis_job_progress.py](../backend/app/infrastructure/messaging/redis_job_progress.py) |
| 5f | Theo dõi (SSE) | [watch_job.py](../backend/app/application/use_cases/watch_job.py) |
| 5g | API | [job_control.py](../backend/app/api/endpoints/job_control.py) |

### 19.2 Vị trí trong Hexagonal Architecture

```mermaid
flowchart LR
  API[API job_control] --> R[RetryMediaJob] & C[CancelMediaJob] & W[WatchJob]
  Timer[run_sweeper trong worker] --> S[SweepJobs]
  Loop[WorkerLoop] --> H[ProcessMediaHandler]
  R & C & S & W & H --> JR([cổng JobRepository])
  API --> RL([cổng RateLimiter của A])
  API --> SS([cổng StreamSlots])
  SS --> Redis
  R & S --> Q([cổng CommandQueue])
  H & W & S --> P([cổng JobProgressStore])
  RL --> Redis
  JR --> PG[(PostgreSQL)]
  Q --> Redis[(Redis)]
  P --> Redis
```

Các lớp ở giữa chỉ biết **cổng**. Chúng không import Redis, SQLAlchemy hay FastAPI.

### 19.3 5a — Retry

```mermaid
sequenceDiagram
  participant U as Người dùng
  participant R as RetryMediaJob
  participant DB as PostgreSQL
  participant Q as Hàng đợi
  U->>R: POST /jobs/{id}/retry
  R->>DB: tìm job theo id và chủ sở hữu (không có: 404)
  R->>DB: khóa Lesson (không FAILED: 409)
  R->>DB: khóa Job, job.retry() → PENDING, attempt + 1
  R->>DB: Lesson PROCESSING, commit
  R->>Q: ProcessMediaCommand(job_id, attempt mới)
  R-->>U: 202
```

- **Command:** lệnh mang số lượt mới. Lệnh cũ còn trong hàng đợi mang số lượt cũ, nên `claim` bỏ qua.
- **State:** `FailedState.retry` quyết định job được chạy lại không: lỗi phải là `TRANSIENT` và còn lượt.
- **Commit trước, gửi sau:** worker dùng kết nối database khác, chỉ thấy dữ liệu đã commit.
- **Bài học phải `FAILED`:** nếu không, job 1 đã lỗi có thể ghi đè bài mà job 2 đã làm xong. Index của database không chặn được trường hợp này.
- **Gửi lệnh thất bại:** `publish_job` ghi job và bài học `FAILED`, API trả 503. Lượt đó vẫn bị tính. Đoạn này tách từ `SubmitMediaJob` để hai nơi dùng chung.

**Tự viết lại:** tìm → khóa Lesson → kiểm trạng thái bài → `jobs.retry` → `mark_processing` → commit → gửi. Trong SQL, `retry` ghi bên trong một savepoint, để lỗi index không làm hỏng cả transaction.

### 19.4 5b — Hủy

| Job đang | `job.cancel()` làm gì | Bài học |
|---|---|---|
| `PENDING` | `CANCELLED` ngay | `FAILED`, "Processing was cancelled" |
| Đang chạy | Bật cờ | Giữ nguyên; đổi khi worker xác nhận |
| `FAILED` còn retry được | `CANCELLED` | Không đụng |
| `CANCELLED` | Không đổi gì | Không đụng |
| `DONE`, hoặc lỗi hết đường retry | Từ chối, 409 | Không đụng |

Worker xác nhận hủy ở ba chỗ: `_advance`, `_complete`, `_fail`. Cả ba khóa Lesson trước Job, rồi gọi `_release_if_cancelled`. Thiếu bước này thì bài học ở `PROCESSING` mãi và lần nộp sau luôn bị 409.

`CancelMediaJob` đọc lại job **sau khi** khóa bài học. Nó chỉ đổi bài học nếu job đi từ `PENDING` sang `CANCELLED`. Job cũ không được đụng bài học, vì bài có thể đang chạy job khác.

Bài học bị hủy thành `FAILED`: đã chốt với A và E ở issue #58.

**Tự viết lại:** tìm → khóa Lesson → đọc lại job → `jobs.cancel` → nếu `PENDING` thành `CANCELLED` thì `mark_failed` → commit.

Bổ sung sau review: đang phiên âm thì worker cũng dừng giữa chừng, và chỉ job mới nhất của bài được retry (mục 19.8e).

### 19.5 5c, 5d — Bộ quét

`run_sweeper` gọi `SweepJobs.execute()` lúc worker khởi động, sau đó 5 phút một lần.

1. **Job `PENDING` quá 5 phút:** gửi lại lệnh. Nếu bản trước còn nằm chờ trong hàng đợi thì không thêm bản mới (xem "Review lần bốn" ở 19.8b). Nếu vẫn lọt một bản trùng thì cũng an toàn, vì `claim` chỉ cho một lần nhận.
2. **Job đang chạy mà 60 phút không đổi trạng thái và cũng không báo tiến độ:** ghi `FAILED` loại `TRANSIENT` để người dùng retry. Nếu người dùng đã xin hủy thì thành `CANCELLED`.

- **Vì sao không cần lease (hợp đồng giữ job có thời hạn) hay migration?** `attempt` đã làm việc đó. Retry tăng `attempt`, nên worker cũ tỉnh lại sẽ ghi vào 0 dòng.
- **Vì sao nhớ vị trí trang?** Nếu luôn lấy 100 job đầu, job thứ 101 có thể không bao giờ tới lượt.
- **Vì sao trả về `StaleJob`, không trả `Job`?** Một dòng hỏng sẽ làm việc dựng `Job` lỗi và chặn cả danh sách.

Với job đang chạy, bộ quét đọc `JobProgressStore` trước: có báo cáo mới của đúng lượt và đúng bước thì bỏ qua (`_still_reporting`).

**Tự viết lại:** lấy một trang job cũ → với `PENDING` thì gửi lệnh; với job đang chạy thì kiểm báo cáo tiến độ, không còn sống thì khóa Lesson rồi gọi `fail_running` (tự kiểm lại trạng thái và lượt).

### 19.6 5e — Tiến độ

| Lúc | Phần trăm |
|---|---|
| `PENDING`, `DOWNLOADING` | 0 |
| Vào `TRANSCRIBING` | 10 |
| Mỗi đoạn phiên âm xong | 11–69 |
| Vào `SEGMENTING` | 70 |
| Trước khi lưu | 90 |
| Sau khi commit `DONE` | 100 |

Bản ghi Redis mang theo `attempt`, `status` và `reported_at` (giờ báo cáo, bộ quét dùng). Bản ghi của lượt cũ không ghi đè được lượt mới. Bản ghi của lượt cũ hay bước cũ bị bỏ, và phần trăm được suy ra từ trạng thái trong database. Redis hỏng thì job vẫn chạy.

`ProcessMediaHandler._transcribe` truyền hàm `on_progress` cho `TranscriberPort`. Mỗi lần adapter báo một đoạn, hàm lấy `progress.fraction` (số giây đã xử lý / tổng số giây), đổi thành phần trăm 11–69 và gọi `_report` để lưu `JobProgress` với thông điệp `Transcribing segment N`. Giữ phần trăm không giảm nếu timestamp của một đoạn lùi; 70 chỉ được ghi sau khi chuyển trạng thái thành công. Callback chạy ngoài transaction, nên không giữ khóa database trong lúc Whisper xử lý. `CachedTranscriber` chuyển tiếp callback khi cache miss; cache hit không báo đoạn, và handler vẫn tới mốc 70.

**Vị trí và phụ thuộc:** Handler là application receiver của `ProcessMediaCommand`; nó chỉ biết `TranscriberPort` và `JobProgressStore`. Adapter Whisper/Fake tạo `TranscriptionProgress`, adapter Redis lưu tiến độ. Đây là Ports & Adapters: thay Whisper bằng Fake hoặc Redis bằng in-memory mà không sửa handler. Pipeline tách câu vẫn bắt đầu sau phiên âm; State của `Job` kiểm tra bước chuyển trước mốc 70.

**Tự viết lại:** thêm `job` vào `_transcribe` → tạo callback async trong hàm → tính `max(11, min(69, 10 + int(60 * fraction)))`, giữ giá trị lớn nhất đã báo → `_report(job, percent, message)` → truyền `on_progress=callback` cho cổng. Không đưa callback vào `TranscriptionOptions`, vì người nghe không làm đổi kết quả hay cache key.

**Kiểm chứng:** từ gốc repo chạy `DEBUG=false backend/.venv/bin/python -m pytest -q backend/tests/test_job_progress.py::test_transcription_segments_report_progress_before_segmenting -p no:cacheprovider` — đã thấy test đỏ trước khi nối callback (`len(reports) == 1`), rồi xanh sau khi nối. Test chứng minh callback ghi nhiều mốc trong `TRANSCRIBING`, ngoài transaction, trước mốc 70. Giới hạn: cache hit không có đoạn để báo; SSE lấy mẫu mỗi giây nên có thể bỏ qua một số đoạn ngắn.

**Hỏi đáp vấn đáp:** Vì sao 69 chứ không 70? Vì 70 là mốc của trạng thái `SEGMENTING` đã commit. Vì sao callback nằm trong handler? Handler nối hai cổng application; domain không phụ thuộc Whisper hay Redis. Vì sao cache hit không báo từng đoạn? Không có phiên âm thực đang chạy.

### 19.7 5f, 5g — SSE và API

SSE là một kết nối mở lâu để máy chủ gửi tin dần. `WatchJob` mỗi giây đọc job (transaction ngắn) và tiến độ, chỉ gửi khi có thay đổi. Tin đầu tiên là ảnh chụp hiện tại, nên kết nối lại không cần lịch sử.

- `version` đọc từ database, `seq` từ Redis `INCR`. Nếu `seq` lùi, máy chủ đóng kết nối. Nếu Redis hỏng, máy chủ tự đếm tiếp trong kết nối đó: trình duyệt xóa cặp `(version, seq)` mỗi lần nối lại, nên số chỉ cần tăng trong một kết nối. Redis trở lại với số đã dùng thì đóng kết nối để nối lại.
- Khóa `job:seq` hết hạn 24 giờ sau sự kiện cuối. `INCR` và `EXPIRE` gửi cùng nhau trong một transaction của Redis, nên khóa không bao giờ thiếu thời hạn.
- Endpoint đóng session của request trước khi gửi. Phiên bản FastAPI này chỉ đóng session sau khi phản hồi xong, nên nếu không tự đóng thì mỗi người xem giữ một kết nối database.
- Kết nối đóng sau 10 phút; trình duyệt nối lại và token được kiểm lại.
- Admin xem được mọi job, nhưng chỉ chủ job mới retry hay hủy.
- Giới hạn tần suất: retry đếm chung với nộp bài (10 lần/60 giây); mở luồng SSE 30 lần/60 giây mỗi user. Vượt thì 429 kèm `Retry-After`.
- Mỗi user giữ tối đa 10 luồng cùng lúc (xem 19.8d).

**Tự viết lại:** lặp: có thay đổi thì lấy `seq` và gửi → job đã dừng thì kết thúc → ngủ 1 giây → đọc lại.

### 19.8 Kiểm chứng

Lệnh (trong `backend/`, cần `TEST_DATABASE_URL` và `TEST_REDIS_URL`):

```bash
.venv/bin/python -m pytest -p no:cacheprovider tests/test_job_control.py tests/test_job_sweeper.py \
  tests/test_job_progress.py tests/test_job_control_api.py tests/test_worker_main.py \
  tests/integration/test_job_control_sql.py tests/integration/test_job_control_end_to_end.py
```

- Sau khi gộp `develop` tới `c97c525` và sửa lượt review đầu của PR #67: **2205 passed, 18 skipped** (nhóm chỉ chạy trong CI, Whisper thật, máy thiếu ffmpeg); frontend 310 passed. Các số ghi trong 19.8b là số tại thời điểm từng lượt sửa.
- Test tranh chấp có thứ tự cố định: một bên giữ khóa, test chờ PostgreSQL báo bên kia đang đợi khóa, rồi mới cho đi tiếp.
- Cố ý làm hỏng code 14 chỗ: cuối cùng test bắt được cả 14. Lần đầu sót một chỗ (bỏ kiểm `attempt` của tiến độ), đã thêm test.
- Chạy máy chủ và worker thật: SSE gửi `PENDING` rồi `DONE`, bài học `ready`; hủy trả 202; retry job đã hủy trả 409.

### 19.8b Codex review lần cuối (hai lỗi, đã sửa)

| Lỗi | Cách sửa |
|---|---|
| Hàng đợi hỏng giữa lượt quét: lượt sau nhảy qua cả trang, job chưa gửi phải chờ quay vòng | Chỉ dời vị trí qua các job đã gửi được. Không gửi được job nào thì giữ nguyên vị trí cũ |
| Khóa `job:seq` chỉ có thời hạn khi một kết nối SSE thấy trạng thái cuối, nên job bị xóa hay không ai xem để lại khóa mãi | Mỗi lần tăng số thì gia hạn 24 giờ |

- **Phản bác một ý:** Codex muốn giữ khóa cho job `FAILED` còn retry. Không cần: số chỉ phải tăng trong một kết nối, vì trình duyệt xóa cặp `(version, seq)` mỗi lần nối lại. Retry sau một ngày thì số bắt đầu lại từ 1, trên một kết nối mới.
- **Bỏ `Job.is_final`:** không còn ai dùng, nên `job.py` và `job_states.py` trở về như trên `develop`.
- **Kiểm chứng:** 3 test đỏ trước khi sửa; cố ý làm hỏng 3 chỗ, cả 3 bị bắt.
- **Review lần ba: đổi riêng `message` không tạo sự kiện.** Hợp đồng 4.2 nói "Transcribing segment 12" → "Transcribing segment 13" là một sự kiện mới, dù `version` và `progress` có thể không đổi. Trước đây bản ghi tiến độ không có `message`, và `WatchJob` chỉ so `(version, percent)`. Sửa: `JobProgress` có thêm `message` (không bắt buộc), `WatchJob` so `(version, percent, message)`. `message` của lượt khác hoặc bước khác bị bỏ, giống `percent`. 5 test đỏ trước khi sửa; cố ý làm hỏng 7 chỗ, cả 7 bị bắt.
- **Đã nối lời nhắn từng đoạn:** A đã thêm callback vào `TranscriberPort`, Whisper/Fake và cache; C truyền callback trong `_transcribe`. Vì Whisper không biết trước tổng số đoạn, lời nhắn thật là `Transcribing segment N` chứ không có `/28` như ví dụ hợp đồng.
- **Review lần bốn: bộ quét nhân bản lệnh khi worker bận.** Job còn `PENDING` qua 3 lượt quét thì Redis có 3 lệnh giống nhau (đã tái hiện trên Redis thật). `claim` vẫn chặn xử lý trùng, nhưng hàng đợi dài ra mãi nếu worker bận lâu.
  - **Sửa ở adapter hàng đợi** ([redis_command_queue.py](../backend/app/infrastructure/messaging/redis_command_queue.py)). Mỗi lệnh đang chờ có một "dấu" `<hàng đợi>:waiting:<job_id>:<attempt>`.
  - `publish` chạy một đoạn Lua: đặt dấu nếu chưa có (`SET NX`), chỉ khi đặt được mới `LPUSH`. Lua chạy liền một khối trong Redis, nên không bao giờ có dấu mà thiếu lệnh hay ngược lại.
  - `receive` lấy lệnh và xóa dấu (từ "Review lần sáu": trong cùng một đoạn Lua).
  - Dấu tự hết hạn sau 1 giờ. Nếu dấu bị kẹt (xóa dấu lỗi, mất danh sách) thì job chỉ bị chặn gửi lại tối đa 1 giờ. Đổi lại, khi hàng chờ dài hơn 1 giờ thì có thể thêm 1 bản mỗi giờ, vẫn an toàn nhờ `claim`.
  - Cổng `CommandQueue` ghi rõ luật mới. `FakeCommandQueue` làm giống hệt, nên test không cần Redis vẫn thấy đúng hành vi.
  - **Kiểm chứng:** 5 test đỏ trước khi sửa. Cố ý làm hỏng 7 chỗ (bỏ `NX`, bỏ hạn dùng, không xóa dấu, dấu thiếu `attempt`, fake bỏ kiểm, fake không xóa, lỗi xóa dấu làm hỏng `receive`): cả 7 bị bắt. Test cũ "lệnh trùng không đổi gì" giờ tự đẩy bản thứ hai bằng `LPUSH`, vì `publish` không tạo bản trùng nữa.
  - **Review lần năm: dấu bị kẹt làm mất lệnh.** Nếu xóa dấu lỗi, rồi handler lỗi, worker gửi trả lệnh bằng `publish`. `publish` thấy dấu cũ nên không thêm gì, mà vẫn báo thành công. Worker không giữ lệnh nữa, và bộ quét cũng bị dấu chặn tới 1 giờ.
  - **Sửa:** thêm hàm `put_back` vào cổng `CommandQueue`. Worker ([loop.py](../backend/app/worker/loop.py)) dùng `put_back` thay cho `publish`. `put_back` luôn đẩy lệnh vào và đặt lại dấu, vì worker đang cầm bản duy nhất. Bộ quét vẫn dùng `publish`, nên vẫn không tạo bản trùng.
  - **Kiểm chứng:** 3 test đỏ trước khi sửa, trong đó 1 test trên Redis thật có lệnh `DEL` luôn lỗi. Cố ý làm hỏng 4 chỗ: lúc đầu bắt được 3. Chỗ lọt là hàng đợi giả bỏ qua lệnh trả về; thêm test thì bắt được cả 4.
  - *Vì sao không cho `publish` tự đoán là lệnh trả về?* Nó không biết ai gọi. Hai việc khác nhau thì dùng hai hàm, mỗi hàm một luật.
  - *Vì sao không dùng `LPOS` để tìm lệnh trong danh sách?* Phải duyệt cả danh sách mỗi lần gửi. Dấu chỉ là một khóa, kiểm ngay.
- **Review lần sáu: hai lỗi về thứ tự thao tác Redis.**

| Lỗi | Cách sửa |
|---|---|
| `receive` lấy lệnh rồi mới xóa dấu bằng lệnh thứ hai. Worker chết ở giữa thì danh sách rỗng mà dấu còn, bộ quét bị chặn tới 1 giờ | Đoạn Lua `_TAKE` làm `RPOP` và `DEL` dấu liền một khối |
| `save` tiến độ ghi đè mù. Worker cũ (job bị bộ quét đánh lỗi, người dùng đã retry) ghi đè tiến độ lượt mới, làm thanh tiến độ lùi | Đoạn Lua `_SAVE_UNLESS_OLDER` so `attempt` rồi mới ghi. `InMemoryJobProgressStore` theo cùng luật |

  - **Lua không chờ được trên danh sách rỗng.** Vì vậy adapter thử `_TAKE`; nếu rỗng thì chờ bằng `BLMOVE hàng_đợi hàng_đợi RIGHT RIGHT` (chuyển phần tử cuối về đúng chỗ cũ, tức là chờ mà không lấy gì ra), rồi gọi `_TAKE` lại. Worker khác nhanh tay hơn thì `_TAKE` trả rỗng và chờ tiếp.
  - **Tự viết lại:** hạn chót = bây giờ + timeout → `_TAKE` → còn rỗng và còn ít nhất 10 ms thì `BLMOVE` tối đa 4 giây → có phần tử thì `_TAKE`.
  - **Giới hạn:** `_TAKE` tự dựng tên khóa dấu từ nội dung lệnh, chạy được trên một Redis, không dùng được cho Redis Cluster. Lệnh chờ quá 1 giờ có thể có thêm 1 bản mỗi giờ; giữ nguyên, vì gia hạn dấu mỗi lần gửi lại sẽ khiến dấu mồ côi (mất danh sách) sống mãi. `claim` bỏ qua bản trùng.
  - **Test:** `test_a_worker_dying_while_taking_a_command_leaves_it_recoverable`, `test_an_old_attempt_cannot_overwrite_a_newer_one` ([test_redis_job_progress.py](../backend/tests/integration/test_redis_job_progress.py)) và bản in-memory: cả ba đỏ trước khi sửa. Toàn bộ backend với PostgreSQL và Redis: **2194 passed, 18 skipped**. Chạy thử 4 consumer cùng nhận 200 lệnh trên Redis 8.10: mỗi lệnh đúng một lần, không còn khóa thừa.
  - *Vì sao không `GET` rồi `SET` trong Python?* Giữa hai lệnh, worker khác có thể ghi; kiểm và ghi phải là một bước.
  - *Vì sao so `attempt` ở cả lúc ghi lẫn lúc đọc?* Lúc đọc bỏ bản ghi cũ; lúc ghi ngăn bản cũ xóa mất bản mới.
- **Review lại:** không còn lỗi chặn. Dọn thêm một transaction rỗng trong `SweepJobs._page` (test đếm transaction đỏ trước).
- *Vì sao `INCR` và `EXPIRE` phải đi cùng nhau?* Nếu gửi riêng và Redis lỗi giữa hai lệnh, khóa sẽ không có thời hạn.

### 19.8c Review PR #67 (4 góp ý, đều đã sửa)

| Góp ý | Cách sửa |
|---|---|
| `retry` không có rate limit | Thêm `JobRateLimitDep`, đếm chung scope `jobs` với nộp bài |
| Mở SSE không giới hạn | Thêm `JobStreamRateLimitDep`, scope `job-streams`, 30 lần/60 giây |
| Bộ quét bỏ qua bằng chứng job còn sống | `JobProgress.reported_at` do store đóng dấu. `SweepJobs._still_reporting` bỏ qua job có báo cáo mới của đúng `attempt` và `status` |
| Thiết kế còn câu "Dự kiến (đợt 5)" về khóa | Đổi thành "Đã làm", khóa bi quan |

- **Pattern:** bộ quét đọc qua cổng `JobProgressStore` (Ports & Adapters), nên test được bằng bản in-memory.
- **Vì sao `reported_at` có `compare=False`?** Hai báo cáo cùng nội dung vẫn là cùng một tiến độ; SSE không được coi mốc giờ là thay đổi.
- **Tự viết lại:** đọc bản ghi → không có hoặc không có giờ: coi là kẹt → khác lượt hay khác bước: coi là kẹt → giờ báo cáo cách hiện tại dưới `stuck_after`: bỏ qua.
- **Hỏi đáp:** *Whisper treo thì sao?* Không còn đoạn mới, không còn báo cáo, sau 60 phút vẫn bị đánh lỗi. *Redis hỏng thì sao?* Không đọc được bản ghi, quay về luật cũ.

Lượt review thứ hai chỉ có ba chỗ tài liệu lệch code: trường của `JobProgressEvent` (đều bắt buộc có mặt) và các mốc phần trăm; mục "Chưa chốt" về bài bị hủy đã chốt ở issue #58; việc #13 trong `api-contract.md` mục 5 đã xong.

### 19.8d Review PR #67 lượt ba: giới hạn luồng SSE đồng thời

Lượt một chỉ giới hạn số lần **mở**, nên một user vẫn giữ được khoảng 300 luồng, tức khoảng 300 lượt đọc database mỗi giây. Nay mỗi user giữ tối đa `RATE_LIMIT_JOB_STREAMS_CONCURRENT` (10) luồng.

| Lớp | Trách nhiệm | File |
|---|---|---|
| `StreamSlots` (cổng) | lấy, gia hạn, trả chỗ | [stream_slots.py](../backend/app/application/ports/stream_slots.py) |
| `StreamLease` | một chỗ đang giữ, gia hạn tối đa mỗi 10 giây | cùng file |
| `RedisStreamSlots` | sorted set `stream_slots:{user}`, điểm là giờ hết hạn, ba thao tác an toàn giữa nhiều tiến trình | [redis_stream_slots.py](../backend/app/infrastructure/messaging/redis_stream_slots.py) |
| `StreamCap` | hết chỗ thì 429 | [job_control.py](../backend/app/api/dependencies/job_control.py) |
| `ReleasingStreamingResponse` | trả chỗ dù response kết thúc kiểu nào | [responses.py](../backend/app/api/responses.py) |

```mermaid
sequenceDiagram
  participant C as Client
  participant API
  participant S as StreamSlots (Redis)
  C->>API: GET /jobs/{id}/events
  API->>API: kiểm tần suất, đọc snapshot (404 thì không lấy chỗ)
  API->>S: acquire(user, 10)
  alt hết chỗ
    API-->>C: 429, Retry-After 30
  else còn chỗ
    loop mỗi giây, trước khi đọc database
      API->>S: renew (tối đa mỗi 10 giây)
    end
    API->>S: release khi xong, lỗi, hoặc client ngắt
  end
```

- **Pattern:** Ports & Adapters, test được bằng `InMemoryStreamSlots`.
- **Vì sao không trả chỗ bằng `finally` trong generator?** Client ngắt trước byte đầu thì generator chưa chạy, `finally` không bao giờ tới. Bọc ở response thì luôn tới. Khi bị hủy do ngắt kết nối, lệnh trả chỗ được che (shield) khỏi việc hủy.
- **Vì sao cần TTL?** Tiến trình API chết thì không ai trả chỗ.
- **Vì sao Lua?** Đếm và thêm phải liền một bước, nếu không 20 luồng mở cùng lúc đều thấy còn chỗ.
- **Vì sao `renew` thất bại thì đóng luồng?** Chỗ đã hết hạn có thể đã thuộc về luồng mới.
- **Tự viết lại:** sorted set → xóa mục hết hạn → đếm → còn chỗ thì thêm → gia hạn trong vòng lặp → xóa khi đóng.
- **Kiểm chứng:** test viết trước, lúc đó lỗi vì chưa có module. Toàn bộ backend với PostgreSQL và Redis: **2439 passed, 18 skipped**; frontend 310 passed. Chạy uvicorn thật với giới hạn 2: luồng thứ ba nhận 429, sau 12 giây vẫn giữ 2 chỗ, client đóng thì còn 0 chỗ và mở lại được.

- Gộp `develop` tới `aa5aa2f` (PR #66 test tích hợp auth và lesson, PR #70 audit log ở trang admin và test luồng API–worker–practice): xung đột ở `backend/requirements.txt` (cả hai bên cùng chặn `opentelemetry-api` dưới 1.46, giữ một dòng) và `docs/api-contract.md` (câu cũ nói các endpoint job còn lại chưa có, đã bỏ). Sau khi gộp: backend với PostgreSQL và Redis **2443 passed, 18 skipped**; frontend **311 passed**; ruff, kiểm OpenAPI, tsc, eslint sạch.

### 19.8e Review PR #67: hủy giữa lúc phiên âm, retry job cũ, ghi tiến độ

| Góp ý | Xử lý |
|---|---|
| Hủy không dừng bước phiên âm | Sửa |
| Ghi tiến độ ở mỗi đoạn | Thêm throttle (timeout 2 giây đã có sẵn trong `_Reporter`) |
| Retry được job cũ của bài | Sửa: chỉ job mới nhất |
| Message quá 200 ký tự bị mất | Cắt ngay trong `JobProgress` |
| Hủy thiếu kiểm trạng thái bài | Không đổi: nhánh đó chỉ chạy khi job vừa còn `PENDING`, dưới khóa Lesson, mà mỗi bài chỉ có một job đang chạy. Thêm test hai lệnh hủy cùng lúc trên PostgreSQL |
| `requirements.txt` | Trả về đúng bản `develop` (đã có cùng giới hạn) |

**Hủy giữa lúc phiên âm** ([process_media_handler.py](../backend/app/application/handlers/process_media_handler.py), `_transcribe_while_wanted`):

```mermaid
sequenceDiagram
    participant H as Handler
    participant T as Task phiên âm
    participant DB as Database
    H->>T: create_task(transcribe)
    loop mỗi 2 giây khi task chưa xong
        H->>DB: đọc job
    end
    DB-->>H: cancel_requested
    H->>T: task.cancel()
    H->>DB: advance → CANCELLED, bài FAILED
```

- Không dừng bằng cách ném lỗi từ `on_progress`: hợp đồng của `TranscriberPort` bỏ qua lỗi của callback. Hủy task là cách mọi bản cài đặt đều hiểu.
- Hủy task không giết được luồng của `asyncio.to_thread`. Vì vậy [whisper_transcriber.py](../backend/app/infrastructure/ai/whisper_transcriber.py) đặt cờ `stop`, vòng lặp đoạn thấy cờ thì `break`.
- Đọc job lỗi thì coi như chưa hủy; điểm kiểm tra sau vẫn bảo vệ kết quả.
- **Command và State** không đổi: handler chỉ quan sát, còn luật hủy vẫn nằm trong `Job`.

**Tự viết lại:** tạo task → `asyncio.wait` với timeout → hết giờ thì đọc job → không cần nữa thì `cancel` và `await` task → `finally` hủy task nếu chính handler bị hủy.

**Retry job mới nhất:** thêm `find_latest_id_for_lesson` vào port `JobRepository` (bản SQL và in-memory). Chỉ trả id để một dòng hỏng không làm lỗi request.

**Kiểm chứng:** 8 test viết trước đều đỏ, thêm test trên PostgreSQL cho retry job cũ và hai lệnh hủy cùng lúc. Một test cũ phải sửa dữ liệu (job còn lại là job cũ hơn) để vẫn kiểm luật index. Sau khi gộp `develop` tới `643d493` (PR #72, chấm điểm; không xung đột), backend với PostgreSQL và Redis: **2459 passed, 18 skipped**.

**Vấn đáp:**

- *Bấm hủy thì bao lâu dừng?* Khoảng 2 giây ở bước phiên âm; luồng Whisper còn chạy nốt đoạn đang làm.
- *Vì sao chỉ retry job mới nhất?* Job mới hơn là lần thử người dùng đang thấy; chạy lại job cũ còn cho thêm lượt ngoài giới hạn.
- *Vì sao throttle 1 giây?* SSE đọc 1 giây một lần, ghi dày hơn cũng không ai thấy.

### 19.8f Review PR #67: xác nhận chỉ mục và luồng Whisper bị bỏ

Review không có điểm chặn merge.

- **Chỉ mục:** bảng `jobs` đã có `ix_jobs_lesson_id` (migration 0004). `EXPLAIN ANALYZE` trên PostgreSQL tạm (5.000 bài, 25.000 job): `Bitmap Index Scan on ix_jobs_lesson_id`, sắp xếp 5 dòng, 0,04 ms. Không thêm chỉ mục `(lesson_id, created_at)`: mỗi bài chỉ có ít job.
- **Luồng bị bỏ:** worker xử lý từng lệnh một, nhưng sau khi hủy, luồng cũ còn giải mã nốt đoạn trong khi job kế tiếp dùng chung model. Thử với faster-whisper 1.2.1, model `tiny`, CPU, âm thanh tạo bằng `say`: hủy giữa đoạn rồi phiên âm lại ngay, luồng cũ chạy thêm 5,5–7,4 giây; 6/6 lần không lỗi và văn bản giống bản chuẩn. Số đoạn của Whisper vốn dao động giữa các lần chạy không chồng nhau (65, 67, 71), và một lần thử không có chồng lấn cho văn bản khác, nên so sánh này không chứng minh tuyệt đối. Chưa thử model lớn hơn, GPU hay Linux.
- **Phòng thủ trong `handle()`:** nếu phiên âm bị dừng mà job vẫn sang `SEGMENTING` (theo luật của `Job` thì không xảy ra), handler ghi `logger.error` và đánh `FAILED` (`TRANSIENT`). Test viết trước, ép `_no_longer_wanted` trả sai.
- **Hủy lúc `DOWNLOADING`:** ghi vào `api-contract.md` 4.2.

**Kiểm chứng:** backend với PostgreSQL và Redis: **2460 passed, 18 skipped**; ruff, kiểm OpenAPI sạch. Số mới nhất là số này.

**Vấn đáp:** *Hủy xong worker nhận job mới ngay thì sao?* Luồng cũ chỉ còn nốt một đoạn; job mới có thể chậm hơn trong vài giây đó vì dùng chung model và CPU.

### 19.9 Giới hạn

- Một bước chạy lâu hơn 60 phút mà không báo tiến độ (hoặc đúng lúc Redis hỏng) vẫn bị coi là kẹt và mất kết quả. Phiên âm có báo từng đoạn nên không bị.
- Giới hạn luồng SSE bị bỏ qua khi Redis hỏng (giống rate limiter). Frontend không đọc `Retry-After`: người theo dõi hơn 10 job cùng lúc sẽ thấy lỗi mất kết nối ở luồng thừa.
- Job kẹt mà người dùng bấm hủy phải chờ thêm tối đa khoảng 65 phút, vì bấm hủy làm mới `updated_at`.
- Hủy hoặc lỗi không kiểm trạng thái bài trước khi đánh `FAILED`. API không tạo được job chạy trên bài `READY`; chỉ dữ liệu bị sửa tay mới gặp.
- Redis đầy bộ nhớ (`noeviction`): lệnh đang chờ vẫn lấy được, nhưng chờ trên hàng rỗng và `put_back` bị từ chối; worker nghỉ rồi thử lại (đã thử trên Redis 8.10).
- Bước chuẩn bị media chưa dừng giữa chừng khi hủy; chỉ phiên âm. Whisper còn chạy nốt đoạn đang làm, chồng lên job kế tiếp (mục 19.8f). Chưa thử hủy giữa lúc Whisper thật chạy qua worker.
- Redis hỏng thì không còn giới hạn nào cho tải polling của SSE.
- SSE hỏi database mỗi giây cho mỗi người xem. Job nhanh hơn 1 giây thì người xem có thể không thấy các bước giữa.
- Chưa chạy: frontend với SSE thật. Whisper thật mới chạy riêng, chưa chạy qua worker đợt 5.
- SSE không gửi `attempt`, nên giao diện không biết trước job đã hết lượt chạy. Job hỏng đủ 3 lần thì nút Retry vẫn hiện, bấm vào nhận 409. Đã cân nhắc thêm trường `can_retry` nhưng để sau, vì phải sửa file schema của A và backend giả của E.

### 19.10 Câu hỏi vấn đáp

- **Vì sao khóa Lesson trước Job?** Xóa bài học cũng khóa theo thứ tự đó. Hai nơi khóa ngược nhau sẽ chờ nhau mãi (deadlock).
- **Bấm retry hai lần thì sao?** Lần hai chờ khóa, rồi thấy bài `PROCESSING` và nhận 409. Chỉ một lệnh được gửi.
- **Hủy và lưu kết quả cùng lúc thì ai thắng?** Ai khóa dòng Job trước. Hủy trước: kết quả bị bỏ. Lưu trước: job đã `DONE`, hủy nhận 409.
- **Vì sao hủy job đang chạy chỉ bật cờ?** API không dừng được việc đang chạy trong worker. Worker tự dừng ở điểm kiểm tra kế tiếp; riêng lúc phiên âm, nó xem cờ 2 giây một lần (mục 19.8e).
- **Vì sao job của người khác trả 404, không phải 403?** 403 cho biết id đó có tồn tại.
- **Worker chết giữa chừng thì sao?** Sau 60 phút không đổi trạng thái và không báo tiến độ, bộ quét ghi `FAILED`, người dùng retry.
- **Vì sao 100% chỉ gửi sau commit?** Commit có thể thất bại; báo trước là báo sai.

## 20. Trạng thái và bước tiếp theo

**Đã xong:** đợt 2 (PR #23) đã merge vào `develop`. Đợt 3 (PR #39, bước
3a–3f, mục 12–17) cũng đã merge (`17b3090`), cùng PR #25, #29, #30, #31, #32, #34, #36 của A và #38 của B. Đợt 4 (PR #52) đã merge vào `develop` (`c24a2ab`) đưa job tới `DONE` (mục 18). Luật "dòng job hỏng thì bỏ command" nằm ở `ProcessMediaHandler` (mục 17), không ở `WorkerLoop`.

Đợt 5 (PR #67) đã merge vào `develop` ngày 05/12/2026 (`7c1d013`); CI trên `develop` sau khi merge đạt.

Còn lại:

- **Nối media thật:** `main()` dùng `IngestionMediaPreparer` và chế độ demo bật bằng `WORKER_DEMO_MODE` (mục 21, nhánh `feature/m3-wire-ingestion`).
  Còn: nguồn phụ đề (`captions=None`).
- **Sơ đồ sequence từ URL đến bài tập:** nên làm sau khi nối media thật, để khớp code.
- **Chưa kiểm:** giao diện React trong trình duyệt với SSE thật (hủy với Whisper thật, SSE thật và đo tải đã có ở mục 21.1).

## 21. Nối media thật vào worker (`choose_preparer`)

**Mục đích.** Trước đây `main()` gọi `build_worker` không có preparer nên worker luôn chạy media giả. Giờ `main()` mặc định dùng code ingestion của B, và chế độ demo phải bật bằng biến môi trường.

**Vị trí trong kiến trúc.** Composition root của worker ([__main__.py](../backend/app/worker/__main__.py)). Handler vẫn chỉ biết cổng `MediaPreparer`; `IngestionMediaPreparer` ([ingestion_media_preparer.py](../backend/app/infrastructure/media/ingestion_media_preparer.py)) là adapter cắm vào cổng (Ports & Adapters): đổi bên cắm mà không sửa handler.

```mermaid
flowchart LR
    M[main] -->|settings| C{choose_preparer}
    C -->|WORKER_DEMO_MODE=true| N[FakeMediaPreparer]
    C -->|mặc định, thư mục media không có| X[RuntimeError: worker không khởi động]
    C -->|mặc định| I[IngestionMediaPreparer<br/>factory + ingestion của B]
    N --> B[build_worker]
    I --> B
    B -->|Fake, hoặc None khi gọi trực tiếp| D[cặp giả: FakeMediaPreparer + FakeTranscriber]
    B -->|preparer thật| R[transcriber theo TRANSCRIBER_PROVIDER, qua CachedTranscriber]
```

**Luồng.**
1. `choose_preparer(settings)` đọc `worker_demo_mode` ([settings.py](../backend/app/infrastructure/config/settings.py)).
2. Demo: ghi log info `WORKER_DEMO_MODE=true` và trả `FakeMediaPreparer()`. `build_worker` thấy preparer giả nên chạy cặp giả (luật cũ giữ nguyên) và **không** ghi cảnh báo "no media preparer configured", vì demo ở đây là lựa chọn của người vận hành, không phải cấu hình thiếu.
3. Không demo: đổi `MEDIA_STORAGE_PATH` thành đường dẫn tuyệt đối. Nếu đó không phải thư mục có thật thì ném `RuntimeError` nói rõ thư mục nào và cách chạy không cần media; worker dừng ngay lúc khởi động. Có thì ghi log đường dẫn đã resolve.
4. Dựng `IngestionMediaPreparer` từ `get_media_source_factory` và `get_media_ingestion` trong `app/container.py` (cùng hàm API dùng) và thư mục trên (volume chung).
5. `main()` truyền kết quả vào `build_worker(..., preparer=...)`.

**Vì sao kiểm thư mục lúc khởi động.** `IngestionMediaPreparer` coi file không thấy (`MediaNotFoundError`) là lỗi *vĩnh viễn*. Nếu worker chạy mà thiếu volume hoặc gõ sai đường dẫn, mọi job sẽ `FAILED` và không retry được, kể cả sau khi gắn lại volume. Dừng ngay lúc khởi động thì lỗi chỉ xảy ra một lần và nói rõ nguyên nhân. Việc đổi `MediaNotFoundError` thành lỗi tạm thời là đổi hợp đồng với B, nên để mục "cần chốt với B" trong `PART_C_DESIGN.md`. Đường dẫn tương đối (`./storage/media`) được tính theo thư mục chạy của worker; log `media root: ...` cho biết thư mục thật để so với API.

**Tự dựng lại.** Viết test trước ([test_worker_media_wiring.py](../backend/tests/test_worker_media_wiring.py)): mặc định là `IngestionMediaPreparer` với đúng thư mục media; demo trả `FakeMediaPreparer` và không cần thư mục media; thư mục thiếu (hoặc là file) thì `RuntimeError`; log có đường dẫn đã resolve. Test cô lập môi trường: `Settings(..., _env_file=None)` và `monkeypatch.delenv("WORKER_DEMO_MODE")`, vì máy chạy demo đặt sẵn biến này (kiểm: `WORKER_DEMO_MODE=true pytest tests/test_worker_media_wiring.py` vẫn xanh). Rồi thêm một trường `bool` vào `Settings` và một hàm ngắn. [test_worker_main.py](../backend/tests/test_worker_main.py) kiểm `main()` truyền đúng preparer.

**Kiểm chứng.** `cd backend && .venv/bin/python -m pytest tests/test_worker_media_wiring.py tests/test_worker_main.py tests/test_worker_composition.py -q`, rồi cả bộ test: đạt. Chứng minh việc **chọn và ghép** đúng. Chạy thật (06/12/2026, macOS, FFmpeg 9.1, Whisper `tiny` trên CPU, PostgreSQL và Redis tạm): API và worker là hai tiến trình riêng, không đặt `WORKER_DEMO_MODE`. Đăng ký, đăng nhập, `POST /lessons/upload` một file mp3 giọng nói tổng hợp (macOS `say`, 4,8 giây), `POST /lessons/{id}/jobs`. Job đi `DOWNLOADING` → `TRANSCRIBING` → `DONE`, bài học `ready` với duration 4,81 giây và một câu: "Good morning, today we will practice listening, please type every sentence that you hear." Cùng quy trình với `WORKER_DEMO_MODE=true`: log "demo mode", job `DONE` với câu giả. Chứng minh luồng upload → FFmpeg → Whisper → câu chạy qua worker thật. **Cấu hình Compose (PR #83):** service `worker` có volume `whisper-models` gắn vào `/models` và `HF_HOME=/models/huggingface` (faster-whisper không truyền `download_root` nên model nằm ở `$HF_HOME/hub`), nên tạo lại container không tải lại model; `docker compose down -v` xóa volume này cùng database và media. `WORKER_DEMO_MODE` tới worker qua `env_file: .env`, không khai báo riêng, để `.env` là nguồn duy nhất. CI chỉ chứng minh compose parse và image build được.

**Giới hạn.** Thư mục media rỗng (volume đã gắn nhưng chưa có file) không bị kiểm ở đây, nên job trỏ tới file không có vẫn `FAILED` vĩnh viễn. Chạy cục bộ cần thư mục `MEDIA_STORAGE_PATH` có sẵn (API chỉ tạo nó khi có upload đầu tiên). Mới thử một file ngắn, tiếng Anh, mô hình `tiny`, một job; chưa thử YouTube. Hủy với Whisper thật, file dài và SSE đã kiểm ở mục 21.1. `captions=None` nên YouTube vẫn chạy Whisper (cần chốt với B). Cache model Whisper chưa kiểm trên Docker thật: chưa chạy một job Whisper rồi tạo lại container để xem log không tải lại model. Mặc định đã đổi: máy không có FFmpeg phải đặt `WORKER_DEMO_MODE=true`.

**Hỏi đáp thi vấn đáp.**
- *Vì sao demo trả `FakeMediaPreparer` rõ ràng, không trả `None`?* `None` trong `build_worker` nghĩa là "chưa cấu hình preparer" và bị cảnh báo. Demo do người vận hành chọn nên phải là một giá trị tường minh; luật chọn cặp preparer và transcriber vẫn nằm một chỗ (`build_worker`), vì nó nhận ra preparer giả theo kiểu.
- *Vì sao worker dừng nếu thư mục media không có?* Thiếu file là lỗi vĩnh viễn, nên không có thư mục thì mọi job hỏng không cứu được. Dừng lúc khởi động thì sửa một lần là xong.
- *Vì sao handler không đổi?* Nó phụ thuộc cổng `MediaPreparer`, không phụ thuộc lớp của B.
- *Vì sao mặc định là thật?* Mặc định demo thì triển khai quên đặt biến sẽ lặng lẽ tạo bài học giả.

### 21.1 Kiểm chứng trên worker thật: hủy, tải SSE, frontend (06/12/2026)

Cùng thiết lập với mục 21 (macOS, FFmpeg 9.1, Whisper `tiny` trên CPU, PostgreSQL và Redis tạm, API và worker là hai tiến trình riêng, một worker, một tiến trình API). Mọi file âm thanh là giọng tổng hợp bằng `say`, tiếng Anh.

**1. Hủy khi Whisper đang phiên âm.** File 235 giây; Whisper xử lý hết trong khoảng 40 giây. Gửi `POST /jobs/{id}/cancel` sau khi job vào `TRANSCRIBING` được 4 giây: API trả 202 với `cancel_requested=true`, job thành `CANCELLED` sau khoảng 1 giây, log worker ghi "stopping its transcription", bài học `failed` với "Processing was cancelled" và không có câu nào được lưu. CPU của worker về 0% ngay sau đó (đo ba lần liên tiếp), nên luồng giải mã đã dừng thật, không chạy mồ côi. Hủy xong thì `POST /jobs/{id}/retry` trả 409 "Cannot retry a job that is CANCELLED" (đúng thiết kế: hủy là kết thúc); tạo job mới cho cùng bài học (`POST /lessons/{id}/jobs`) chạy tới `DONE` sau 41 giây với 58 câu. Chứng minh: hủy giữa Whisper thật qua worker dừng được việc, không lưu kết quả dở và không làm kẹt worker.

**2. Tải SSE.** Mỗi người dùng mở 10 luồng `GET /jobs/{id}/events` (job đang `PENDING`, nên luồng giữ mở), giữ 20 giây, đo sau 5 giây đầu:

| Luồng mở | Giao dịch PostgreSQL/giây | Lệnh Redis/giây | RSS của API | `GET /jobs/{id}` trung vị |
|---|---|---|---|---|
| 10 (1 người) | 22 | 14 | 99 MB | 8,0 ms |
| 50 (5 người) | 100 | 70 | 97 MB | 11,2 ms |
| 200 (20 người) | 398 | 280 | 123 MB | 7,8 ms |

Chi phí tỉ lệ tuyến tính: khoảng 2 giao dịch PostgreSQL và 1,4 lệnh Redis mỗi giây cho mỗi luồng mở. Thử 11 luồng của một người: luồng thứ 11 bị 429, 10 luồng còn lại mở; hai người mỗi người 12 luồng thì 20 mở, 4 bị 429. Chứng minh: giới hạn đồng thời hoạt động, và 200 luồng không làm các yêu cầu khác chậm đi trên máy này. **Giới hạn của phép đo:** một máy, localhost (không có độ trễ mạng), tải sinh bởi một tiến trình Python, không đo CPU của API (số `ps` trên macOS là trung bình dài hạn, không dùng được), chưa đo luồng sống đủ 10 phút hay nhiều tiến trình API. Số trên không thay cho kiểm tải thật trước khi triển khai.

**3. Frontend với SSE thật.** Chạy chính lớp `SseJobTransport` của frontend (mã thật, trong Node, không phải mock) với backend thật: (a) job chưa có cache chạy tới `DONE`: nhận `PENDING 0%` → `TRANSCRIBING 10%` → 18% → 28% → 37% → 47% → 57% → 67% → `DONE 100%`, các sự kiện cách nhau khoảng 5–6 giây theo từng nhóm đoạn, một kết nối, không lỗi; (b) hủy giữa phiên âm: `TRANSCRIBING 10%` → `TRANSCRIBING 17%` "Cancelling" → `CANCELLED`, khoảng 1 giây sau khi bấm hủy, không lỗi. Một file đã có transcript trong cache của A thì bỏ qua `TRANSCRIBING` và `DONE` sau khoảng 1 giây (cache hoạt động). **Không kiểm:** giao diện React trong trình duyệt. Trang tạo bài học của frontend chưa gửi file upload (`CreateLessonPage` báo "server chưa nhận upload") và liên kết YouTube cần mạng, nên chưa đi hết đường từ giao diện.

**Hỏi đáp thi vấn đáp.**
- *Làm sao biết luồng Whisper dừng thật khi hủy?* Hủy thì handler ngừng chờ và `stop` đặt cờ cho luồng giải mã; đo CPU worker về 0% ngay sau khi `CANCELLED`, và worker nhận tiếp job mới hoàn tất bình thường.
- *Vì sao job đã hủy không retry được?* Hủy là quyết định của người dùng, không phải lỗi tạm thời; `retry` chỉ nhận lỗi `TRANSIENT` còn lượt. Muốn chạy lại thì tạo job mới.
- *Chi phí của mỗi luồng SSE là gì?* Mỗi giây đọc một lần database và Redis (khoảng 2 giao dịch và 1,4 lệnh); vì vậy mới có giới hạn 10 luồng đồng thời mỗi người và 10 phút mỗi luồng.

## 22. `MergeShortCaptions`: gộp cue phụ đề quá ngắn (ĐÃ TRIỂN KHAI, CHƯA MERGE)

**Vì sao có bước này.** PR #84 của B nối phụ đề YouTube vào `PreparedMedia.captions`, nên lần đầu có video bỏ qua Whisper. Log thật của B cho thấy phụ đề **tự động** cho ra câu dài 0,01 giây ("rain is wet droplets that fall from the") và câu cụt ("clouds in the"). Nguyên nhân: phụ đề không có mốc từng từ nên `MergeShortOrSplitLong` tự bỏ qua, và phụ đề tự động không có dấu câu nên `SplitSentences` không có chỗ cắt. Học viên không nghe được clip 0,01 giây.

**Vị trí.** Thuộc Application, trong chuỗi Chain of Responsibility, ngay sau `MergeShortOrSplitLong`. File: [merge_short_captions.py](../backend/app/application/pipeline/merge_short_captions.py), đăng ký ở [__init__.py](../backend/app/application/pipeline/__init__.py). Không import thư viện ngoài; chỉ dùng `Piece`, `PipelineContext` và hằng số của các bước cũ (`MIN_SECONDS` 1,5, `MAX_SECONDS` 15, `MAX_WORDS` 25, `PAUSE_SECONDS` 0,7).

**Luồng.**
1. `applies_to`: có ít nhất một đoạn không có `words`. Nếu mọi đoạn đều có từ thì bước tự bỏ qua (đúng ý "mỗi bước tự quyết").
2. `process` đi qua từng đoạn. Đoạn đứng trước còn "ngắn và dở dang" (dưới 1,5 s, không kết thúc bằng `. ? ! …`) thì nối với đoạn hiện tại; nối xong vẫn ngắn thì nối tiếp cue kế.
3. Không nối khi: một bên có `words`, thứ tự ngược, khoảng lặng từ 0,7 s, hoặc nối xong vượt 15 s hay 25 từ.
4. Đoạn dở dang ngắn nằm cuối danh sách thì nối vào đoạn trước.
5. Cue ngắn nhưng kết thúc câu ("Yes.") **giữ nguyên**, vì đó đã là một câu trọn.

**Vì sao dựa vào dấu câu.** Test cũ `test_segments_without_words_become_one_sentence_each` quy định transcript không có từ giữ mỗi segment là một câu ("Hello. You." dài 1 s). Chỉ nối cue *dở dang* thì hành vi đó còn nguyên, mà vẫn xử lý được mảnh cụt của phụ đề tự động.

**Tự dựng lại.** Viết test trước ([test_merge_short_captions.py](../backend/tests/pipeline/test_merge_short_captions.py), 10 test): cue 0,01 s nối cue kế; nối liên tiếp tới đủ dài; cue kết thúc câu giữ nguyên; cue đủ dài giữ nguyên; khoảng lặng chặn nối; không vượt 15 s; cue ngắn ở cuối nối vào trước; đoạn có `words` không đụng; danh sách rỗng; cả chuỗi với ba cue lấy từ log của B. Rồi viết một lớp kế thừa `PipelineHandler` với `applies_to`, `process` và hàm `_joined` kiểm các điều kiện ở bước 3.

**Kiểm chứng.** `cd backend && .venv/bin/python -m pytest tests/pipeline/test_merge_short_captions.py -q`: 10 test đạt; bỏ bước khỏi chuỗi thì test cả chuỗi hỏng (đã thử). Cả bộ test đạt (không lỗi), `ruff check` và `ruff format --check` sạch.

**Giới hạn (chưa kiểm).**
- Chưa chạy với video YouTube thật qua worker; chỉ dùng ba cue lấy từ log của B (phụ đề tự động). Phụ đề thủ công mới có log của B, chưa tự chạy.
- Chỉ xử lý cue **ngắn** (dưới 1,5 s). Cue 2 giây như "clouds in the" vẫn cụt: không có dấu câu thì không có chỗ cắt đúng. Vì vậy hai bên **chốt** (comment trên PR #85): worker chỉ dùng phụ đề **thủ công**; video chỉ có phụ đề tự động thì rơi về Whisper, vốn có dấu câu và mốc từng từ. `MergeShortCaptions` ở lại làm lưới an toàn cho cue ngắn của phụ đề thủ công. **B đã làm trên nhánh PR #84** (chưa merge): `IngestionMediaPreparer._fetch_captions()` bỏ qua track `is_auto_generated=True`, ghi log và trả `None` để worker rơi về Whisper; có test `test_auto_generated_captions_are_skipped_so_worker_falls_back_to_stt`. Đến khi #84 merge thì trên `develop` đây vẫn là *kế hoạch*, và phụ đề tự động vẫn đi vào bước này.
- Cái giá của quyết định đó: video chỉ có phụ đề tự động phải chạy Whisper nên chậm hơn.
- Log phụ đề thủ công của B (127 câu, `en-GB`) cho câu tự nhiên, có dấu câu; mình chỉ đọc log, chưa tự chạy.
- Nối bằng dấu cách, nên chưa đúng cho tiếng Trung, Nhật, Thái (không dùng dấu cách).

**Hỏi đáp thi vấn đáp.**
- *Vì sao thêm một bước mà không sửa `MergeShortOrSplitLong`?* Bước cũ dựa vào mốc từng từ; bước mới chỉ dựa vào mốc cue. Hai bước độc lập, mỗi bước tự quyết có chạy hay không (Open/Closed): thêm bước không phải đổi bước đã có test.
- *Vì sao cue "Yes." ngắn mà không bị nối?* Nó kết thúc bằng dấu câu: đã là một câu. Nối vào cue kế sẽ gộp hai câu thành một.
- *Bỏ bước này thì sao?* Câu 0,01 giây của phụ đề tự động đi thẳng vào bài dictation; test cả chuỗi hỏng đúng chỗ đó.
