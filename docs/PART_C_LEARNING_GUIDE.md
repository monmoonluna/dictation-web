# Hướng dẫn học và bảo vệ phần C — Processing Pipeline

Tài liệu này được cập nhật cùng với từng phần code C hoàn thành. Phân biệt rõ
**đã triển khai** và **dự kiến** để bạn không học nhầm một thiết kế chưa có trong repo.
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
| Worker | Mới chạy chờ; chưa nhận task | `backend/app/worker/__main__.py` |
| `ProcessMediaCommand`, queue, lưu `Job` vào DB | *Dự kiến* — đợt 2 | — |
| Pipeline CoR, Whisper | *Dự kiến* — đợt 3, 4 | — |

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
| `advance(target)` | `TRANSCRIBING` hoặc `SEGMENTING` | sang bước đó nếu hợp lệ |
| `complete()` | — | `SEGMENTING → DONE` (bị từ chối nếu đã có yêu cầu hủy) |
| `fail(reason, kind)` | lý do, `TRANSIENT` hoặc `PERMANENT` | sang `FAILED`, lưu lỗi |
| `retry()` | — | `FAILED → PENDING`, `attempt + 1`, xóa lỗi |
| `cancel()` | — | `PENDING → CANCELLED` ngay; job đang chạy thì **chỉ bật cờ** `cancel_requested` |
| `confirm_cancel()` | — | job đang chạy + có cờ → `CANCELLED` |

Hành động sai ném `InvalidJobTransitionError` và **không đổi** bất cứ trường nào.

**Kiểm tra dữ liệu khi tạo:** giống `Lesson`, `Job.__post_init__` ném `InvalidJobError` nếu
`max_attempts < 1` hoặc `attempt` nằm ngoài `1..max_attempts`. Nhờ vậy không thể tạo ra một job
vô lý ngay từ đầu (ví dụ cho phép 0 lượt).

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
    FAILED --> PENDING : retry (TRANSIENT và attempt < max_attempts)
    DONE --> [*]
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
        +start() advance() complete()
        +fail() retry() cancel() confirm_cancel()
        -_set_status() _record_failure() _begin_next_attempt()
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
    class FailedState { +retry() }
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
| **Context** | `Job` | giữ dữ liệu, chuyển mọi hành động cho state hiện tại; **không có `if status == ...`** |
| **State (trừu tượng)** | `JobState` | mọi hành động mặc định bị từ chối |
| **ConcreteState** | `PendingState`, `DownloadingState`, … | chỉ ghi đè hành động mà trạng thái đó cho phép |

### 3.6 Luồng chạy từng bước (ví dụ `job.advance(TRANSCRIBING)`)

1. `Job.advance(target)` gọi `self.state.advance(self, target)`.
2. `state` là property: tra `STATE_FOR_STATUS[self.status]` ra đối tượng state hiện tại
   (ở đây là `DownloadingState`).
3. `_RunningState.advance` kiểm tra `target in self.allowed`. `DownloadingState.allowed`
   là `{TRANSCRIBING, SEGMENTING}`.
4. Hợp lệ → gọi `job._set_status(target)` (cập nhật `status` và `updated_at`).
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

### 3.8 Cách viết lại từ đầu nếu bị xóa

1. Viết **test trước** (`tests/test_job_state.py`): tạo job → `PENDING`, `attempt == 1`.
2. Tạo `JobStatus` (7 giá trị chữ hoa) và `JobErrorKind` (2 giá trị).
3. Tạo `InvalidJobTransitionError(DomainError)`.
4. Viết `JobState` với mọi hành động `raise self._illegal(...)`.
5. Viết từng state con, **mỗi lần một hành động** và test tương ứng:
   `PendingState.start` → `_RunningState.advance` + `allowed` → `SegmentingState.complete`
   → `fail` (qua `_ActiveState`) → `FailedState.retry` → `cancel/confirm_cancel`.
6. Viết `Job`: dataclass + `create` + `state` property + các hàm chuyển tiếp + 3 hook
   `_set_status`, `_record_failure`, `_begin_next_attempt`.
7. Cuối cùng viết **test ma trận** (bảng `LEGAL`): mọi cặp (trạng thái × hành động) không có
   trong bảng phải bị từ chối và không làm đổi job.

### 3.9 Kiểm chứng

```bash
cd backend
python -m pytest tests/test_job_state.py     # chỉ phần Job
python -m pytest                             # cả dự án
ruff check app tests && ruff format --check app tests
```

Kết quả quan sát được (cần Python 3.12 theo `pyproject.toml`; Python 3.9 mặc định của máy
không đủ nên đã dùng một venv 3.12 riêng):

- `tests/test_job_state.py`: **94 passed**.
- Cả dự án, không có database: **213 passed, 15 skipped** (trước khi thêm: 119 passed, 15 skipped;
  15 test bỏ qua là test tích hợp cần PostgreSQL, không liên quan đến `Job`).
- Cả dự án, có PostgreSQL 16 local (`TEST_DATABASE_URL=postgresql+asyncpg://test:test@localhost:55432/test`):
  **228 passed, 0 skipped** — đúng điều kiện CI.
- `ruff check` và `ruff format --check`: sạch.
- **Đã thử phá luật** (cho `DoneState` nhận `start()`): ma trận báo 2 test đỏ, khôi phục thì xanh
  lại — chứng tỏ test thật sự bắt được lỗi, không phải test "luôn xanh".

Test này chứng minh: luật chuyển trạng thái đúng như bảng `LEGAL`, trạng thái cuối
(`DONE`, `CANCELLED`) không thoát ra được, và hành động sai không để lại tác dụng phụ.

### 3.10 Giới hạn (chưa kiểm chứng / chưa làm)

- `Job` mới tồn tại **trong bộ nhớ**; chưa có bảng DB, repository, migration (đợt 2, cần thống
  nhất với A).
- Chưa có **atomic claim** giữa hai worker (cập nhật có điều kiện trong DB) — đó là việc của
  tầng repository, không phải của entity thuần.
- Chưa có `progress`/`message`/`updated_at` theo hợp đồng SSE — dự kiến đợt 5 cùng E.
- Ràng buộc "`DONE` chỉ khi `Lesson` đã `READY`" thuộc **Application** (đợt 2/4), vì cần cả hai
  aggregate trong một giao dịch. Đợt 1 mới bảo đảm `DONE` chỉ đến từ `complete()` ở `SEGMENTING`.

### 3.11 Câu hỏi vấn đáp có thể gặp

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
**Đáp:** Test ma trận duyệt mọi cặp (7 trạng thái × 8 hành động); cặp không nằm trong bảng
`LEGAL` phải ném lỗi và giữ nguyên job.

**Hỏi:** Vì sao `Job` nằm ở Domain mà không biết Redis?
**Đáp:** Để đúng Hexagonal: Domain không import hạ tầng. Queue và worker là adapter gọi vào
`Job`; thay Redis bằng thứ khác không sửa `Job`.

---

## 4. Bước dự kiến tiếp theo (chưa triển khai)

Đợt 2 `feature/m3-job-worker`: `ProcessMediaCommand`, lưu `Job` (cần thống nhất migration với A),
queue và worker nhận job demo. Đây là **kế hoạch**, chưa phải chức năng đã hoàn thành.
