# Thiết kế phần C — M3 xử lý media

**Trạng thái:** tác giả phần C đã duyệt 3 quyết định (luồng xử lý, vòng đời `Job`, phạm vi PR đầu `feature/m3-job-state`). Bản thiết kế được review cùng đợt 1 trong PR #15 (không mở PR riêng cho đợt 0); vòng đời `Job` đã triển khai, các phần khác vẫn là kế hoạch. Mục tiêu là biến một nguồn media thành danh sách câu có thời gian bắt đầu và kết thúc để player phát lại từng câu. Các tên interface, chính sách retry và hợp đồng API dưới đây là đề xuất cần thống nhất khi tích hợp.

## Luồng và ranh giới trách nhiệm

1. API xác thực người dùng, kiểm tra quyền trên bài học và nhận tham chiếu media. Application tạo Job ở trạng thái Pending, lưu job và gửi ProcessMediaCommand chứa job_id vào hàng đợi. API trả HTTP 202 cùng job_id.
2. Worker nhận command, đọc job và gọi use case xử lý. Phần B cung cấp media đã chuẩn hóa bằng adapter nguồn media/FFmpeg và caption nếu có. C điều phối qua interface đã thống nhất với B.
3. Nếu caption có timestamp dùng được, chuyển sang tách câu. Nếu cần phiên âm, worker gọi TranscriberPort, dùng FakeTranscriber khi test và WhisperAdapter khi chạy thật.
4. Pipeline làm sạch văn bản, loại đoạn chỉ có ký hiệu nhạc, tách câu, ghép timestamp và lưu kết quả vào bài học. Chỉ đánh dấu Done sau khi lưu thành công. D và E dùng kết quả để luyện tập và phát từng câu.
5. API cho E đọc trạng thái và nhận sự kiện tiến độ. C cung cấp dữ liệu, E phụ trách hiển thị.

| Vị trí trong Hexagonal Architecture | Thành phần và trách nhiệm |
|---|---|
| Domain | Job giữ định danh, trạng thái, lỗi và luật chuyển trạng thái. Lesson và Sentence là kết quả nghiệp vụ đã có trong repo. |
| Application | Handler thực thi ProcessMediaCommand, phối hợp repository, nguồn media, transcriber và pipeline qua interface. |
| Adapter đầu vào | FastAPI nhận yêu cầu. Worker asyncio (`WorkerLoop`) lấy thông điệp từ hàng đợi và gọi handler. |
| Adapter đầu ra | Redis list (`LPUSH`/`BRPOP`) vận chuyển thông điệp qua cổng `CommandQueue`, repository lưu dữ liệu, WhisperAdapter thực hiện phiên âm. Domain không import các thư viện này (có test kiến trúc bảo vệ). |

**Quyết định hàng đợi.** Dùng Redis list và worker asyncio tự viết thay vì Celery. PLAN ghi Celery là *stack đề xuất (có thể đổi)*, Redis đã có trong dự án và worker hiện đã là asyncio. Cổng `CommandQueue` giữ Command, Handler và `Job` độc lập với công nghệ; nếu nhóm muốn Celery thì chỉ viết thêm một adapter.

## Ba pattern cần bảo vệ

- **Command:** ProcessMediaCommand biểu diễn yêu cầu xử lý một job cụ thể. API gửi command, worker gọi handler sau. Payload mang job_id và số lượt attempt để worker đọc trạng thái mới nhất trước khi làm.
- **State:** Job giao các hành động `start()`, `advance()`, `complete()`, `fail()`, `retry()`, `cancel()` và `confirm_cancel()` cho đối tượng trạng thái hiện tại. Mỗi trạng thái có một class riêng, ví dụ `PendingState` hoặc `DownloadingState`. Hành động sai luật chuyển trạng thái ném `InvalidJobTransitionError`; đầu vào sai (target của `advance`, lý do hoặc loại lỗi của `fail`) ném `InvalidJobError`. Cả hai đều giữ nguyên job. Enum dùng để lưu và truyền mã trạng thái.
- **Chain of Responsibility:** mỗi handler nhận `PipelineContext` chứa transcript, từ có timestamp, câu và cảnh báo. Handler tự quyết định áp dụng hay bỏ qua bước rồi gọi handler kế tiếp. Pipeline cố định mô tả thứ tự các bước, còn CoR thể hiện ở quyền quyết định của từng handler.
- Chuỗi đề xuất gồm `CleanText → DropMusicTags → SplitSentences → MergeShortOrSplitLong → AlignTimestamps → ValidateTimestamps`. Ví dụ nói khi vấn đáp: `MergeShortOrSplitLong` tự bỏ qua khi transcript không có từ có mốc thời gian, lúc đó mỗi segment giữ nguyên làm một câu với mốc của segment, rồi chuyển sang handler kế tiếp. Application kiểm tra có ít nhất một câu hợp lệ trước khi lưu.

~~~mermaid
stateDiagram-v2
    [*] --> Pending
    Pending --> Downloading
    Downloading --> Transcribing
    Downloading --> Segmenting : caption có thời gian
    Transcribing --> Segmenting
    Segmenting --> Done
    Pending --> Cancelled
    Pending --> Failed
    Downloading --> Failed
    Transcribing --> Failed
    Segmenting --> Failed
    Downloading --> Cancelled
    Transcribing --> Cancelled
    Segmenting --> Cancelled
    Failed --> Pending : retry (error_kind = TRANSIENT và attempt < max_attempts)
    Failed --> Cancelled : cancel (error_kind = TRANSIENT và attempt < max_attempts)
    Done --> [*]
    Cancelled --> [*]
~~~

**Lỗi, retry và hủy.** Job đang chạy lưu cờ `cancel_requested`. Hành động `cancel()` ở trạng thái đang chạy chỉ đặt cờ và giữ nguyên trạng thái. Worker kiểm tra cờ giữa các bước và trước giao dịch ghi kết quả, rồi mới chuyển `CANCELLED` (mũi tên từ bước đang chạy đến `Cancelled` xảy ra tại thời điểm này, hoặc khi `fail()` được gọi lúc đã có cờ). Job còn Pending được hủy ngay.

Khi `fail()` được gọi, Job lưu `error_kind` là `TRANSIENT` (mạng, Redis, hết thời gian chờ) hoặc `PERMANENT` (file hỏng, vượt giới hạn media). `retry()` chỉ hợp lệ khi `error_kind = TRANSIENT` và `attempt < max_attempts`; mặc định đề xuất `max_attempts` = 3, tính cả lượt đầu. Nếu vi phạm, ném `InvalidJobTransitionError` và giữ nguyên job. Retry tăng attempt, xóa lỗi rồi quay về Pending. Nếu job lỗi khi đã có `cancel_requested`, `fail()` chốt luôn `CANCELLED` (ý muốn hủy thắng lỗi), nên job `FAILED` không bao giờ mang cờ hủy. `cancel()` và `confirm_cancel()` lặp lại trên job đã `CANCELLED` là idempotent (chấp nhận, không đổi gì), khớp `POST /jobs/{id}/cancel → 202` và thông điệp giao lại. Luật này nằm trong Domain nên test được ở đợt 1 mà không cần queue.

**Bất biến đã test ở đợt 1** (`test_job_state.py`, `test_job_invariants.py`):
- `DONE` chỉ đạt được bằng `complete()` từ `Segmenting`.
- `DONE` và `CANCELLED` là trạng thái cuối, không hành động nào rời khỏi chúng (hủy lặp lại trên `CANCELLED` được chấp nhận nhưng không đổi gì).
- Hành động sai (sai luật hoặc đầu vào sai) không làm đổi trạng thái, lượt, lỗi, cờ hủy hay `version` của job.
- Đã yêu cầu hủy thì không bao giờ tới `DONE`; `FAILED` không bao giờ mang cờ hủy.
- Mỗi thay đổi quan sát được tăng `version` đúng 1.
- Job dựng lại từ dữ liệu đã lưu phải hợp lệ và giống hệt; dữ liệu vô lý bị `InvalidJobError` từ chối.

## Hợp đồng cần chốt cùng nhóm

- **B → C:** B chuẩn hóa audio 16 kHz mono qua FFmpeg. Với file upload, API và worker cần dùng chung volume hoặc storage key vì hiện Compose chưa chia sẻ thư mục media giữa hai container. Dùng FakeMediaSource để test trước khi tích hợp B. Chốt cách truy xuất MediaFile và caption, đơn vị thời gian là giây, quyền truy cập file giữa tiến trình API và worker.
- **Phiên âm → pipeline:** TranscriberPort hiện trả segment. Whisper phải trả timestamp từng từ theo M3. Đề xuất mở rộng kết quả của port bằng danh sách từ có mốc thời gian, giữ tương thích kết quả cũ. Cần A xác nhận cache giữ được mốc từ và xử lý dữ liệu cache cũ. Việc sửa cache thuộc phạm vi A. Gom từ theo dấu câu hoặc khoảng lặng, lấy đầu từ đầu tiên và cuối từ cuối cùng. Khi chỉ có timestamp cấp segment, giữ nguyên segment làm đơn vị luyện để tránh gán mốc thời gian sai.
- **C → player:** mỗi câu có thứ tự, text, start_seconds và end_seconds. Văn bản phải có nội dung và thời gian thỏa mãn 0 ≤ start < end ≤ thời lượng audio.
- **C → E:** thống nhất endpoint tạo/tra cứu job, retry, hủy và SSE với frontend trước khi triển khai. Dùng JobProgressEventDto ở frontend/src/types/job.types.ts; DTO này hiện **chưa có** `seq` và `version`, E cần thêm (việc số 11 ở `api-contract.md` mục 5). Bắt buộc có job_id, status viết hoa, progress dạng số và updated_at. **Đã chốt thêm `version` (số nguyên tăng đúng 1 mỗi thay đổi của job) vào payload SSE** (review PR #15): `updated_at` do Python đóng dấu nên hai thay đổi cùng một tick đồng hồ (Windows ~15,6 ms) có thể trùng, mỗi sự kiện SSE còn có `seq` riêng (Redis `INCR`, cũng là `id:` của SSE), kể cả sự kiện chỉ đổi `progress`/`message`. Client chỉ dùng một luật: xếp theo cặp `(version, seq)`, sự kiện có cặp lớn hơn thì áp dụng toàn bộ, ngược lại bỏ cả sự kiện; `updated_at` chỉ để hiển thị. Kết nối lại: server gửi snapshot với `seq` mới, không phát lại lịch sử; client xóa cặp đang giữ mỗi khi mở kết nối mới; key `seq` không bị xóa và không có TTL khi job còn đổi được (kể cả `FAILED` còn retry), và server đóng luồng nếu thấy `seq` lùi (chi tiết ở `api-contract.md` mục 4.2). Đã ghi vào `api-contract.md` mục 4.2 (phần của C, chỉ thêm field nên không phá client). **Điều kiện:** `version` chỉ là thứ tự thật khi mọi lần ghi trạng thái được tuần tự hóa trên DB, vì worker và API mỗi bên có thể giữ một bản `Job`; SSE phải đọc `version` từ DB. **Đã làm (đợt 2):** `claim()` và `fail_pending()` dùng khóa bi quan `SELECT … FOR UPDATE` (lọc theo `status = 'PENDING'` và `attempt`), đọc lại dòng rồi mới tăng `version`, nên hai lần ghi không thể cùng dựa trên một `version` cũ. **Dự kiến (đợt sau):** các thao tác chuyển trạng thái của pipeline, hủy và retry sẽ chọn giữa cùng cách khóa dòng này hoặc khóa lạc quan `UPDATE … WHERE version = :đã_đọc`, chốt khi làm. Các trường message, lesson_id, error là tùy chọn. Đề xuất quy ước progress từ 0 đến 100, với các mốc 10 khi tải, 70 khi phiên âm xong, 90 khi tách câu xong. Đây là mốc theo giai đoạn. Chỉ gửi 100 sau khi commit thành công. Khi mất kết nối, frontend có thể đọc lại trạng thái đã lưu.
- **A ↔ C:** thống nhất migration cho job, khóa liên kết bài học, quyền truy cập và cách phục hồi job Pending nếu gửi vào queue thất bại. **Đã chốt với A:**
  - **Xóa bài học thì xóa job:** `jobs.lesson_id` là khóa ngoại tới `lessons` với `ON DELETE CASCADE`.
  - **Mỗi bài học tối đa một job đang chạy, bảo đảm ở mức DB:** chỉ mục duy nhất một phần trên `lesson_id`, áp dụng với `WHERE status NOT IN ('DONE', 'FAILED', 'CANCELLED')` (viết dạng phủ định để trạng thái đang chạy thêm sau này mặc định được tính là đang chạy). Hệ quả: `retry()` của một job cũ khi bài học đã có job đang chạy sẽ vi phạm chỉ mục, và phải được đổi thành lỗi nghiệp vụ thay vì để lỗi DB lọt ra.
  - **Progress không nằm trong bảng `jobs`:** progress lưu ở Redis (dữ liệu tạm, có thời hạn). Khi Redis không có dữ liệu thì suy ra từ `status` đã lưu trong DB. Bảng `jobs` không có cột progress.
  - **Worker dùng session riêng, không dùng chung với request của API:** nhận lượt là một giao dịch ngắn commit ngay để worker khác thấy; việc xử lý dài không nằm trong giao dịch đó; bước ghi kết quả cuối là một giao dịch riêng.
  - **Thay đổi vào code của A (đợt 2, cần A review):** thêm `LessonRepository.lock(lesson_id)` (cổng + hai adapter; SQL là `SELECT … FOR UPDATE`) để ghi bù khi gửi queue thất bại luôn khóa theo thứ tự **Lesson → Job** như `ON DELETE CASCADE`; thứ tự ngược lại gây deadlock khi bài học bị xóa cùng lúc. `SubmitMediaJob.execute()` cũng đọc bài học bằng `lock()` (không phải `find_by_id()`), để việc xóa bài học đồng thời phải chờ commit thay vì làm lệnh chèn job vi phạm khóa ngoại (500). Có test trong `tests/integration/test_sqlalchemy_lesson_repository.py`.
  - **Status HTTP cho lỗi job:** map `JobAlreadyRunningError` → 409 `JOB_ALREADY_RUNNING` và `QueueUnavailableError` → 503 `QUEUE_UNAVAILABLE` trong `STATUS_BY_ERROR` của A. **Đã map ở đợt 2** (review PR #23: test kiểm mọi lỗi domain có status của PR #24 sẽ đỏ nếu thiếu), có test `test_job_error_status.py`. Còn lại khi nối endpoint chỉ là gọi use case. SQL adapter đổi vi phạm partial unique index thành `JobAlreadyRunningError`.
  - **Chưa chốt:** E thêm `seq` và `version` vào `job.types.ts` trước đợt 5; cách hiển thị bài học bị hủy khi `Lesson` chưa có trạng thái CANCELLED; việc thêm dịch vụ Redis vào CI.

## Nhất quán dữ liệu và kiểm thử tích hợp

- Khi xếp hàng, gọi Lesson.mark_processing(). Khi hoàn tất, pipeline kiểm tra mốc thời gian và gọi Lesson.attach_sentences() với ít nhất một câu, index liên tục từ 0. Ghi Lesson READY và Job DONE trong cùng giao dịch. Khi lỗi, gọi Lesson.mark_failed(). Lesson hiện không có CANCELLED. Đề xuất dùng mark_failed với lý do hủy cho bài đang tạo, trong khi Job lưu CANCELLED. Chốt cách hiển thị với A và E.
- Khi gửi queue thất bại, cập nhật có điều kiện để đưa lượt Pending hiện tại sang FAILED với lỗi có thể retry. Worker dùng cập nhật có điều kiện để nhận lượt và kiểm tra lại attempt khi ghi kết quả. Nếu yêu cầu hủy thắng trước khi ghi, bỏ kết quả. Khi lưu, thay thế bộ câu cũ trong cùng giao dịch với Lesson READY và Job DONE. Transactional outbox, lease và phục hồi tự động khi worker chết là hướng mở rộng trong báo cáo.
- **Worker gặp lỗi khi xử lý một command (đã làm, đợt 2).** `BRPOP` đã lấy command ra khỏi Redis, nên handler lỗi (ví dụ PostgreSQL khởi động lại) thì worker đẩy command trở lại cuối hàng đợi và nghỉ back-off; nếu Redis cũng từ chối thì giữ command trong một danh sách nhỏ có giới hạn (`MAX_HELD_COMMANDS = 10`), thử đẩy lại trước mỗi lần lấy việc nhưng **vẫn nhận việc mới** (Redis có thể chặn `LPUSH` mà vẫn cho `BRPOP`: `maxmemory` + `noeviction` chặn lệnh mang cờ `denyoom`), chỉ ngừng nhận khi danh sách đầy, và thử thêm một lần khi dừng. Dòng job hỏng (`CorruptJobDataError`) thì bỏ command ngay ở `SessionPerCommandHandler` với một log `ERROR`, vì chờ không bao giờ sửa được dữ liệu hỏng. **Cho đợt 3/4:** quy tắc này nằm ở handler, không ở `WorkerLoop`; handler pipeline phải tự ghi job `FAILED` (`PERMANENT`) cho lỗi vĩnh viễn thay vì ném ra vòng lặp. Thông điệp không đọc được (kể cả `attempt` vượt `INTEGER`) bị bỏ và ghi log. **Còn hở:** tiến trình chết giữa commit và publish, hoặc worker tắt khi Redis vẫn sập lúc đang giữ command, thì job kẹt `PENDING` (có log). **Dự kiến đợt 5:** bộ quét job `PENDING` quá lâu rồi gửi lại command; an toàn vì `claim` lọc theo `PENDING` và `attempt`.
- **Dữ liệu job hỏng là lỗi phía server.** `Job.__post_init__` ném `InvalidJobError` khi dòng DB không hợp lệ. Lỗi này hiện map ra 400 như mọi `DomainError`, nhưng người dùng không gây ra nó. Ở đợt 2, repository bắt `InvalidJobError` lúc **đọc** job, ghi log mức error kèm `job_id`, và ném `CorruptJobDataError` (không phải `DomainError`) để API trả 500 (đã làm trong `SqlAlchemyJobRepository`). `INVALID_JOB` (400) chỉ dành cho dữ liệu do client gửi lên.
- **Trạng thái job chỉ ghi qua thao tác chuyên biệt.** Repository không cho `update` chung ghi `status`, `attempt`, lỗi, cờ hủy hay `version`; chỉ `claim` và `fail_pending` (và các thao tác có điều kiện sau này) đổi trạng thái, bằng cách gọi hành động của `Job` trên bản đang lưu, nên luật State và `version` luôn được giữ.
- **Quy ước kết quả 0 dòng.** Worker giữ job trong bộ nhớ và chỉ ghi xuống DB khi xong việc. Nếu bản ghi đã bị xóa (ví dụ người dùng xóa bài học khi job đang chạy) hoặc `attempt`/trạng thái không còn khớp, lệnh ghi có điều kiện không tìm thấy dòng nào khớp (**0 dòng**; ở đợt 2 là `SELECT … FOR UPDATE` lọc theo `status` và `attempt` trả về rỗng, repository trả `None`). Mọi trường hợp 0 dòng đều được hiểu là "lượt chạy này không còn hiệu lực": worker bỏ kết quả và kết thúc lượt, không ném exception, không retry và không ghi log mức error. Đây cũng là cơ chế của cập nhật có điều kiện ở trên, nên một quy ước dùng chung cho cả hủy, xóa và trùng lượt.
- Đề xuất ghép câu dưới 1,5 giây với câu kế nếu vẫn vừa nghe. Với câu trên 15 giây hoặc 25 từ, ưu tiên tách ở dấu phẩy hoặc khoảng lặng có mốc từ. Khi thiếu mốc từ, bỏ qua bước chỉnh độ dài và giữ mốc segment thay vì đoán. Đề xuất giới hạn media 10 phút và thống nhất với B trước khi tích hợp.
- Phân biệt lọc nhãn transcript như “[music]” với xử lý nhiễu trên tín hiệu audio. Thử VAD và ngưỡng xác suất không có lời trong adapter Whisper để giảm transcript ở đoạn im lặng hoặc thiếu lời nói. Kiểm tra với mẫu có nhạc và giọng, vì các bộ lọc này không bảo đảm loại nhạc nền. Nếu yêu cầu môn học bao gồm lọc nhạc nền trong audio, thống nhất bước tiền xử lý với B và dùng mẫu giọng nói có nhạc để nghiệm thu.
- Test tích hợp qua API, DB và worker với adapter giả. Kiểm tra hai đường caption/STT, bất biến DONE chỉ xuất hiện cùng Lesson READY, chạy lại không trùng câu, trạng thái của Job và Lesson khi hủy, và quyền đọc/hủy/retry/SSE của người dùng khác. Demo thật từ một file upload đến phát được từng câu. Đây là tiêu chí dự kiến, chưa phải kết quả test.
- Đối chiếu tiến độ với kế hoạch nhóm: tuần 3 demo queue/worker, tuần 4 Whisper và State, tuần 5 upload ra câu, tuần 6 tiến độ realtime, tuần 8 retry/hủy. Tách phần SSE khỏi PR điều khiển job nếu cần để E tích hợp đúng tuần 6. Báo cáo cần sơ đồ lớp cho từng pattern, sơ đồ trạng thái, sequence từ URL đến bài tập và phần Job trong ERD/component diagram chung.

## Chia đợt để leader review

Mỗi hàng là một nhánh công việc và một PR vào develop. Một PR có thể gồm nhiều commit nhỏ. Sau khi PR được review và merge, cập nhật develop rồi tạo nhánh tiếp theo từ develop.

| Đợt | Nhánh đề xuất | Phạm vi và điều kiện nghiệm thu |
|---|---|---|
| 0 | docs/m3-pipeline-design (giữ ở local) | Review bản thiết kế này, chốt dữ liệu trao đổi với A, B, E. Đã gộp vào PR #15 của đợt 1. |
| 1 | feature/m3-job-state | Entity Job và State. Unit test theo ma trận trạng thái × hành động, gồm lỗi và giới hạn retry. Cập nhật tài liệu học. |
| 2 | feature/m3-job-worker | Command, lưu job, queue và worker. Tạo job trả ID, worker nhận job demo, đọc lại trạng thái. Kiểm thử lỗi gửi queue và thông điệp trùng bằng cập nhật có điều kiện và kiểm tra attempt. |
| 3 | feature/m3-transcription | Nối nguồn media, caption và WhisperAdapter qua port. Test bằng fake, demo thêm một audio ngắn với Whisper thật. |
| 4 | feature/m3-processing-pipeline | Các bước xử lý transcript và lưu Sentence. Kiểm thử timestamp, caption, dữ liệu rỗng và chạy lại không trùng câu. |
| 5 | feature/m3-job-control | API tiến độ, retry, hủy và xử lý thông điệp trùng. Demo hủy giữa hai bước, retry sau lỗi và đọc lại tiến độ khi kết nối lại. |

Bản thiết kế đi cùng PR #15 (đợt 1) thay cho một PR tài liệu riêng.

Mỗi PR mô tả phần đã làm, pattern liên quan, lệnh test và kết quả thực tế. Cập nhật PART_C_LEARNING_GUIDE.md cùng code với sơ đồ lớp, lý do dùng pattern, cách tự viết lại và câu hỏi vấn đáp. Theo PLAN_Dictation_App.md mục 7.1, cần ít nhất một người review. Có thể mời leader làm reviewer từng đợt.
