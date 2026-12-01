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

- `Job` mới tồn tại **trong bộ nhớ**; chưa có bảng DB, repository, migration (đợt 2, cần thống
  nhất với A).
- Chưa có **atomic claim** giữa hai worker (cập nhật có điều kiện trong DB) — đó là việc của
  tầng repository, không phải của entity thuần.
- Entity `Job` đã có `updated_at` và `version`; **chưa có** `progress`/`message` và việc phát sự kiện SSE theo hợp đồng
  (đợt 5 cùng E). Theo thỏa thuận với A, progress lưu ở Redis chứ không nằm trong bảng `jobs`.
- **`version` chỉ là bộ đếm trong bộ nhớ** của từng bản `Job`. Worker và API có thể mỗi bên giữ một bản và cùng tăng từ N lên
  N+1 cho hai thay đổi khác nhau. Chỉ khi repository lưu `version` và ghi bằng `UPDATE ... WHERE version = :đã_đọc`
  (khóa lạc quan, đợt 2) thì nó mới là thứ tự thật; SSE phải đọc `version` từ DB, không từ bản trong bộ nhớ.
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
Đây là hợp đồng, chưa có code (đợt 5).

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

## 4. Bước dự kiến tiếp theo (chưa triển khai)

Đợt 2 `feature/m3-job-worker`: `ProcessMediaCommand`, lưu `Job` (cần thống nhất migration với A),
queue và worker nhận job demo. Đây là **kế hoạch**, chưa phải chức năng đã hoàn thành.
