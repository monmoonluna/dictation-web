# API Contract — Dictation

> **Hai nửa của contract:**
>
> - [`docs/openapi.json`](openapi.json) — **sinh tự động** từ code đang chạy. Đây là nguồn sự thật cho endpoint **đã tồn tại**. CI chặn PR nếu nó lệch với code (`python -m scripts.export_openapi --check`). Đừng sửa tay.
> - File này — **viết tay**. Quy ước chung, các quyết định đã chốt, cùng contract và trạng thái triển khai của từng nhóm endpoint.
>
> Xem giao diện: `http://localhost:8000/docs`
>
> Cập nhật lần cuối: 2026-12-05. Chốt bởi A.

---

## 1. Quy ước chung

| Hạng mục | Quy ước |
|---|---|
| Base path | `/api/v1` — khai một lần ở `app/main.py`, route **không** tự thêm prefix |
| Định danh | UUID dạng string. **Không** dùng số tự tăng ở bất cứ đâu |
| Thời gian | ISO-8601 có offset, UTC: `2026-12-01T02:28:25.499000Z` |
| Tên field | `snake_case` trong JSON. Frontend tự map sang camelCase |
| Số giây | Luôn là `float`, đơn vị giây, hậu tố `_seconds` |
| Xác thực | `Authorization: Bearer <access_token>` |
| Request id | Mọi response có `X-Request-ID`. Gửi header này để được echo lại |

### Vỏ lỗi — giống nhau cho mọi lỗi

```json
{"detail": {"code": "INVALID_TOKEN", "message": "Invalid or expired token"}}
```

Riêng 422 có thêm `fields`:

```json
{"detail": {"code": "VALIDATION_ERROR", "message": "The request body is not valid",
            "fields": [{"field": "email", "message": "value is not a valid email address"}]}}
```

**Client phân nhánh theo `code`, không theo `message`.** `message` có thể đổi câu chữ bất cứ lúc nào, `code` thì không.

Đây từng là chỗ contract nói sai: OpenAPI khai 422 theo `HTTPValidationError` của FastAPI (`detail` là **array**) trong khi handler trả **object**. E đã phải viết parser 3 nhánh trong `ApiError.ts` để sống sót. Giờ contract khai đúng, và `tests/test_openapi_contract.py` so contract với response thật nên không lệch lại được.

### Bảng mã lỗi

| HTTP | `code` | Khi nào |
|---|---|---|
| 400 | `DOMAIN_ERROR` | Lỗi nghiệp vụ chưa map riêng (mặc định) |
| 400 | `INVALID_LESSON` | Dữ liệu bài học không hợp lệ (ví dụ tiêu đề chỉ toàn khoảng trắng hoặc chuyển trạng thái không hợp lệ) |
| 400 | `INVALID_MEDIA` | Media không hợp lệ (ví dụ file upload rỗng hoặc tên file không an toàn; URL nội bộ ở `POST /lessons` bị schema từ chối bằng 422) |
| 400 | `MEDIA_DURATION_EXCEEDED` | Thời lượng media vượt giới hạn cấu hình (mặc định 900s) |
| 400 | `MEDIA_UNDECODABLE` | File media hỏng hoặc không giải mã được bởi FFmpeg/FFprobe (dùng 400 thay vì 422 vì 422 dành riêng cho lỗi validation có `fields`) |
| 401 | `INVALID_CREDENTIALS` | Sai email hoặc mật khẩu |
| 401 | `INVALID_TOKEN` | Token thiếu, sai, hết hạn, hoặc sai `type` |
| 403 | `USER_INACTIVE` | Tài khoản bị khóa |
| 403 | `FORBIDDEN` | Thiếu quyền (RBAC) |
| 404 | `NOT_FOUND` | Route không tồn tại |
| 404 | `USER_NOT_FOUND` / `LESSON_NOT_FOUND` | Tài nguyên không tồn tại **hoặc không thuộc về người gọi** |
| 405 | `METHOD_NOT_ALLOWED` | |
| 409 | `EMAIL_ALREADY_EXISTS` | Email đã dùng |
| 409 | `JOB_ALREADY_RUNNING` | Bài học đã có job đang chạy |
| 413 | `MEDIA_TOO_LARGE` | Dung lượng file media vượt `max_upload_size_mb` (mặc định 50 MB) |
| 415 | `UNSUPPORTED_MEDIA_FORMAT` | Phần mở rộng hoặc magic bytes của file media không thuộc định dạng hỗ trợ (`mp3`, `wav`, `mp4`, `m4a`) |
| 429 | `TOO_MANY_REQUESTS` | Vượt giới hạn tần suất của `POST /auth/login`, `POST /lessons/{id}/jobs`, `POST /jobs/{id}/retry` hoặc `GET /jobs/{id}/events` (xem "Giới hạn tần suất"). Kèm header `Retry-After` (giây) |
| 502 | `AUDIO_PROCESSING_ERROR` | Lỗi phía server khi xử lý audio bằng FFmpeg/FFprobe (thiếu binary, quá thời gian xử lý, crash do signal, hoặc lỗi I/O tạm thời). Trong worker được xem là lỗi tạm thời (retry được) |
| 502 | `MEDIA_DOWNLOAD_ERROR` | Lỗi phía server khi tải media hoặc metadata từ nguồn từ xa (`yt-dlp`, podcast RSS/audio: thiếu binary, quá thời gian, bị rate-limit HTTP 429, hoặc lỗi mạng/upstream tạm thời). Trong worker được xem là lỗi tạm thời (retry được) |
| 502 | `CAPTION_UNAVAILABLE` | Không thể tải phụ đề từ nguồn từ xa qua `yt-dlp` (thiếu binary, quá thời gian, hoặc lỗi upstream). Có thể fallback sang STT |
| 503 | `QUEUE_UNAVAILABLE` | Không gửi được job vào hàng đợi; nếu bài học còn tồn tại và job vẫn `PENDING` ở đúng lượt thì job được ghi `FAILED` (`TRANSIENT`) **và bài học thành `failed` theo** (xem 4.1), nộp lại được. Job đã hủy hoặc đã được worker nhận thì bài học giữ nguyên. `message` là câu cố định, không lộ địa chỉ Redis (chi tiết chỉ ở log server). Mã và status HTTP đã có trong code (C, đợt 2, `STATUS_BY_ERROR`). Trả bởi `POST /lessons/{id}/jobs` (PR #29 của A) và `POST /jobs/{id}/retry` (C, đợt 5) |
| 503 | `AUDIO_PROCESSOR_BUSY` | Hết thời gian chờ concurrency slot của bộ xử lý FFmpeg khi hệ thống đang bận (`ffmpeg_queue_timeout_seconds`). Phân biệt với `QUEUE_UNAVAILABLE` (lỗi hàng đợi Redis khi nộp job). Trong worker được xem là lỗi tạm thời (retry được) |
| 422 | `VALIDATION_ERROR` | Body không hợp lệ, có `fields` |
| 500 | `INTERNAL_ERROR` | Không bao giờ kèm stack trace |

> `LessonNotFoundError`, `InvalidLessonError` và `ForbiddenError` trước đây **không** có
> trong `STATUS_BY_ERROR`, nên đều rơi về 400 mặc định. Đã map ở tuần 6; bảng trên là
> trạng thái đúng hiện tại.

**Quy tắc 404 thay vì 403.** Tài nguyên của người khác trả **404**, không phải 403. Trả 403 là tiết lộ rằng id đó tồn tại.

Ngoại lệ: bài học **công khai** của người khác thì người gọi đã biết nó tồn tại, nên
sửa/xóa nó trả **403 `FORBIDDEN`**, không phải 404. Đọc thì vẫn được.

### Giới hạn tần suất

Các lệnh sau có giới hạn, đếm theo cửa sổ cố định (mở ở lần gọi đầu, đóng sau `*_WINDOW_SECONDS` giây):

| Lệnh | Đếm theo | Mặc định | Biến môi trường |
|---|---|---|---|
| `POST /auth/login` | cặp địa chỉ + email (`RATE_LIMIT_LOGIN_ATTEMPTS`, 10 lần), đồng thời theo địa chỉ riêng (`RATE_LIMIT_LOGIN_ADDRESS_ATTEMPTS`, 100 lần) | 10 / 100 lần / 60s | `RATE_LIMIT_LOGIN_WINDOW_SECONDS` |
| `POST /lessons/{id}/jobs` và `POST /jobs/{id}/retry` (đếm chung) | user đang đăng nhập | 10 lần / 60s | `RATE_LIMIT_JOB_SUBMISSIONS`, `RATE_LIMIT_JOB_WINDOW_SECONDS` |
| `GET /jobs/{id}/events` (số lần **mở**) | user đang đăng nhập | 30 lần / 60s | `RATE_LIMIT_JOB_STREAMS`, `RATE_LIMIT_JOB_STREAM_WINDOW_SECONDS` |
| `GET /jobs/{id}/events` (số stream **đang mở cùng lúc**) | user đang đăng nhập | 10 stream | `RATE_LIMIT_JOB_STREAMS_CONCURRENT` |

- Vượt giới hạn → **429 `TOO_MANY_REQUESTS`** với header `Retry-After: <giây>`. Client nên khóa nút trong chừng đó giây, không tự thử lại.
- Login đếm **mọi** lần gọi, đúng hay sai mật khẩu. Khi đã chạm giới hạn thì mật khẩu đúng cũng nhận 429, nếu không thì giới hạn chẳng làm chậm được người đang dò.
- Giới hạn theo cặp địa chỉ/email được kiểm tra trước; request đã bị giới hạn ở cặp đó không tiêu ngân sách địa chỉ dùng chung.
- Giới hạn theo địa chỉ riêng ngăn việc xoay email để ghi audit log không kiểm soát; ngưỡng cao hơn giảm ảnh hưởng tới người dùng dùng chung NAT.
- Khi có lần thất bại mới, các bản ghi `auth.login_failed` cũ hơn 90 ngày được dọn; nếu không có lần thất bại mới, chúng có thể còn hiển thị lâu hơn. Các loại audit event khác không bị ảnh hưởng.
- Body sai định dạng (422) không bị đếm.
- Đặt số lần = `0` là tắt giới hạn đó.
- Giới hạn stream đồng thời không theo cửa sổ: chỗ được trả khi stream đóng. Vượt thì 429 với `Retry-After: 30`, là thời gian lâu nhất để một chỗ bỏ rơi tự hết hạn; chỗ có thể trống sớm hơn khi một stream khác đóng. Stream không được client đọc quá thời hạn đó sẽ bị server đóng, client nối lại.
- Redis không truy cập được thì **không giới hạn** (server ghi một dòng warning): bộ đếm hỏng không được kéo sập đăng nhập. Với SSE, lúc đó cả giới hạn mở lẫn giới hạn đồng thời đều mất, trong khi mỗi stream đang mở đọc database 1 lần/giây; tải này không có trần nào khác.

### Phân trang

Query: `?limit=20&offset=0`. `limit` mặc định 20, **chặn trên 100**.

```json
{"items": [], "total": 0, "limit": 20, "offset": 0}
```

### Vòng đời token

`POST /auth/login` → cặp access + refresh. Access hết hạn thì `POST /auth/refresh`. Refresh token có claim `type: "refresh"` nên **không dùng được** làm access token. Đổi mật khẩu làm **mọi token cấp trước đó** hết hiệu lực.

---

## 2. Endpoint đã có

39 operation, xem [`openapi.json`](openapi.json). Bảng dưới tóm tắt phần auth, user, lesson, job và admin; practice và stats của D xem mục 4.3:

| | Endpoint | Auth |
|---|---|---|
| `GET` | `/health`, `/health/db` | không |
| `POST` | `/auth/register`, `/auth/login`, `/auth/refresh` | không |
| `GET` | `/auth/me` | ✔ |
| `GET` `PATCH` | `/users/me` | ✔ |
| `POST` | `/users/me/password` | ✔ |
| `GET` `PUT` | `/users/me/settings` | ✔ |
| `GET` `POST` | `/lessons` | ✔ |
| `POST` | `/lessons/upload` | ✔ |
| `GET` | `/lessons/public` | ✔ |
| `GET` `PATCH` `DELETE` | `/lessons/{id}` | ✔ |
| `PUT` | `/lessons/{id}/visibility` | ✔ |
| `POST` | `/lessons/{id}/jobs` | ✔ |
| `GET` | `/jobs/{id}` | ✔ |
| `GET` `PATCH` | `/admin/users`, `/admin/users/{id}` | admin |
| `GET` `POST` | `/admin/lessons`, `/admin/lessons/{id}/approve` | admin |
| `GET` | `/admin/jobs`, `/admin/audit-logs` | admin |

---

## 3. Tám điểm lệch — đã chốt

So `frontend/src/types/*.ts` với backend thật thì có 8 chỗ hai bên hiểu khác nhau. Dưới đây là quyết định, kèm việc phải sửa.

### 3.1 `difficulty` — hai khái niệm bị trộn làm một

E khai `A1..C1`, backend khai `easy|normal|hard`. **Cả hai đều đúng, nhưng là hai thứ khác nhau:**

- **Trình độ ngôn ngữ của bài học** (CEFR): thuộc tính của bài, do người tạo chọn
- **Độ khó khi luyện** (bỏ trống bao nhiêu từ): thuộc tính của *người dùng*, đã có trong `user_settings`

→ **Chốt:** đặt tên khác nhau.

| Thuộc về | Field | Giá trị |
|---|---|---|
| Lesson | `level` | `A1` `A2` `B1` `B2` `C1` |
| User settings | `difficulty` | `easy` `normal` `hard` (giữ nguyên, đã chạy) |

**Việc:** A thêm `level` vào `Lesson` + migration. E đổi `difficulty` trên `LessonResponseDto` thành `level`, bỏ `DIFFICULTY_LEVELS` khỏi lesson và giữ nó cho settings.

### 3.2 Riêng tư / công khai

E khai `visibility: 'private' | 'public'`, bản nháp của A dùng `is_public: bool`.

→ **Chốt: `visibility`, dạng chuỗi.** Tôi đổi so với hướng dẫn tuần 6 của mình: task 7.2 là "API duyệt bài học công khai", nên cần trạng thái thứ ba, mà boolean không diễn đạt được "đang chờ duyệt".

```
visibility: "private" | "pending_review" | "public"
```

**Việc:** A bỏ `is_public` khỏi `Lesson` entity, dùng value object `LessonVisibility`.

### 3.3 Phân trang

E khai `{items, total, page, pageSize}`, A dùng `limit`/`offset`.

→ **Chốt: `limit`/`offset`**, vì nó map 1-1 với SQL và không có chuyện trang bắt đầu từ 0 hay 1.

**Việc:** E map một dòng — `offset = (page - 1) * pageSize`.

### 3.4 `content` trên lesson

E khai `content?: string`. Backend **không có** field này. Nội dung bài học là `sentences[].text`.

→ **Chốt: bỏ `content`.** Nó là di sản từ schema nháp `{id, title, content, difficulty}` — schema đó không khớp entity nào và sẽ bị xóa.

### 3.5 `sentences` trong danh sách

→ **Chốt:** endpoint danh sách trả `sentence_count` (số), **không** trả `sentences`. Chỉ `GET /lessons/{id}` trả đủ câu. Một bài 10 phút có ~150 câu; trả kèm trong danh sách 20 bài là 3000 câu mỗi lần gọi.

### 3.6 `id` của câu

E khai `id?: string | number`. Câu **không có id**: khóa chính là `(lesson_id, index)`.

→ **Chốt: bỏ `id`, dùng `index`.** `index` chạy `0..n-1` liên tục, không có lỗ — entity `Lesson` ép điều này.

`cloze_indexes` cũng bỏ khỏi lesson response: đó là dữ liệu lúc luyện, thuộc phần D, nằm trong response của practice.

### 3.7 `role` trong phản hồi người dùng — ✅ đã triển khai

`UserResponse` có `role`, nên frontend có thể phân biệt user/admin và bảo vệ
giao diện quản trị. Các endpoint trả kiểu này gồm `/users/me` và
`/admin/users`.

### 3.8 `/auth/me` và `/users/me` trùng nhau

Hai endpoint trả **cùng một** `UserResponse`.

→ **Chốt: `/users/me` là chuẩn. `/auth/me` đánh deprecated**, giữ đến tuần 8 rồi bỏ. E chỉ dùng `/users/me`.

---

## 4. Contract chi tiết và trạng thái triển khai

Các endpoint đã triển khai phải khớp với [`openapi.json`](openapi.json).
Phần dưới giữ lại các quyết định tích hợp và trạng thái của từng nhóm.

### 4.1 Lessons — A, tuần 6 ✅ đã build

Đã có trong `openapi.json`, trừ mục stream audio còn chờ B:

```
POST   /lessons                 → 201  đăng ký bài học từ URL; 400 `INVALID_LESSON`, 422 nếu URL không hợp lệ  ✅
POST   /lessons/upload          → 201  tạo bài từ file upload; 400 `INVALID_MEDIA` / `INVALID_LESSON`  ✅
GET    /lessons                 → 200  danh sách CỦA MÌNH, phân trang, lọc  ✅
GET    /lessons/public          → 200  danh sách công khai đã duyệt  ✅
GET    /lessons/{id}            → 200  chi tiết, có sentences  ✅
PATCH  /lessons/{id}            → 200  đổi title, level, tags  ✅
PUT    /lessons/{id}/visibility → 200  chia sẻ / thu hồi  ✅
DELETE /lessons/{id}            → 204  xóa (kéo theo sentences)  ✅
GET    /lessons/{id}/media      → 200  stream audio gốc  ✅
```

**Nguồn media của bài học (issue #49).** Client chỉ được đặt tên một URL công khai, không bao giờ đặt tên một file trên server:

- `POST /lessons` (JSON) chỉ dành cho `youtube` / `podcast`. `media_path` phải là URL `http`/`https` tới host công khai; URL nội bộ (`169.254.169.254`, `localhost`, dải private, host một nhãn, có `user:pass@`) → **422 `VALIDATION_ERROR`**. `source_type=local_file` → **422 `VALIDATION_ERROR`** với mọi `media_path`. Lỗi quy tắc domain như tiêu đề chỉ có khoảng trắng → **400 `INVALID_LESSON`**.
- `POST /lessons/upload` (`multipart/form-data`) là đường duy nhất tạo bài `local_file`:

  | Field | Bắt buộc | Ghi chú |
  |---|---|---|
  | `file` | có | mp3, wav, mp4, m4a; tối đa `max_upload_size_mb` |
  | `title` | có | như `POST /lessons` |
  | `language` | không | mặc định `en` |
  | `level` | không | |
  | `tags` | không | lặp lại field cho mỗi tag |

  Không có field `media_path` hay `source_type`. Server lấy đường dẫn từ `issue_local_media_path(owner_id, ext)` (`<owner_id>/<uuid>.<ext>`, tên file của client không chạm tới đĩa), ghi file vào `media_root/<đường dẫn đó>`, rồi gọi `CreateLesson` với đúng chuỗi ấy. Use case tạo bài thất bại thì endpoint xóa file vừa ghi.

  Trả **201** + `LessonDetail` giống `POST /lessons`; nộp xử lý vẫn là `POST /lessons/{id}/jobs`. Lỗi: 400 `INVALID_MEDIA` / `INVALID_LESSON`, 413 `MEDIA_TOO_LARGE`, 415 `UNSUPPORTED_MEDIA_FORMAT`, 422 `VALIDATION_ERROR`.
- `CreateLesson` kiểm lại nguồn cho mọi nơi gọi nó: `local_file` phải đúng `<id người gọi>/<file>`, URL phải qua `validate_remote_media_url`. Request JSON không hợp lệ bị schema chặn bằng 422; worker (`IngestionMediaPreparer`) kiểm tra lại file thật trên đĩa và DNS trước khi xử lý, từ chối dữ liệu cũ không an toàn.

**Hai chỗ khác với bản cam kết trước:**

1. **`POST /lessons` giữ 201 vĩnh viễn — không còn breaking change cho E.** Thay vì đổi nó sang 202, việc nộp bài để xử lý tách thành `POST /lessons/{id}/jobs` → 202 (xem 4.2). Hai lý do: E không phải sửa `CreateLessonPage` trong tuần feature freeze; và nộp lại một bài `failed` chính là gọi lại đúng endpoint đó (tạo job **mới**). Chạy lại **cùng** job là việc khác và có endpoint riêng, `POST /jobs/{id}/retry` — xem bảng "Nộp lại và chạy lại" bên dưới.

   **Khi hàng đợi chết, bài học thành `failed`, không giữ `draft`.** Bản cam kết trước ghi ngược lại; code (`SubmitMediaJob`) mới là bản đúng và tài liệu này theo nó. Lý do: job chết thì không còn gì nhặt nó lên, nên bài học không thực sự là bản nháp chờ nộp — nó là bài học đã nộp và thất bại, giống đúng trường hợp worker làm job thất bại. Một trạng thái cho hai đường thất bại thì E chỉ phải hiển thị một thứ. Nộp lại vẫn là `POST /lessons/{id}/jobs` và tạo job **mới**; chạy lại **cùng** job là `POST /jobs/{id}/retry` (đợt 5). Lesson chỉ được đánh `failed` khi ghi job FAILED thành công trong cùng giao dịch, nên trên đường này (hàng đợi chết) một job đã bị hủy hoặc đã được worker nhận sẽ không kéo bài học theo.

   **Nộp lại và chạy lại là hai việc khác nhau** (issue #59):

   | | Nộp lại: `POST /lessons/{id}/jobs` | Chạy lại: `POST /jobs/{id}/retry` |
   |---|---|---|
   | Job | tạo job **mới** (`job_id` mới) | **cùng** job, `attempt` tăng 1 |
   | Dùng khi | bài học `draft` hoặc `failed` | job `FAILED`, lỗi `TRANSIENT`, còn lượt (`attempt < max_attempts`, mặc định 3) |
   | Bị từ chối | 409 `JOB_ALREADY_RUNNING` nếu bài học đang có job chạy; 409 `INVALID_JOB_TRANSITION` nếu bài học đã `ready` | 409 `INVALID_JOB_TRANSITION` nếu thiếu một điều kiện ở trên hoặc không phải job mới nhất của bài học; 409 `JOB_ALREADY_RUNNING` nếu bài học đang xử lý |
   | Job `CANCELLED` | được (bài học đã `failed`, xem dưới) | **409** — hủy là ý của người dùng, không tự chạy lại |
   | Trả về | 202 + `JobResponse` + header `Location: /api/v1/jobs/{id}` | 202 + `JobResponse` + header `Location: /api/v1/jobs/{id}` |

   **Bài học bị hủy cũng thành `failed`** (chốt ở issue #58, A và E đồng ý với cách C làm): hủy job còn `PENDING` hay job đang chạy thì bài học đều thành `failed` với `error_message` cố định là `"Processing was cancelled"`. Không thêm `cancelled` vào `LessonStatus` (phải đổi enum và migration) và không trả bài học về `draft` (bài đã nộp rồi, giống hai đường thất bại ở trên). E nhận ra trường hợp hủy bằng đúng chuỗi `error_message` đó để hiện nhãn "Đã hủy" thay cho "Lỗi"; chuỗi này vì thế là một phần của hợp đồng, đổi nó phải báo E. Bài học bị hủy nộp lại được như mọi bài `failed`.
2. Đổi visibility tách thành `PUT /lessons/{id}/visibility` thay vì gộp vào `PATCH`. Lý do: chuyển `private → pending_review → public` có luật riêng (chỉ admin được đặt `public`, bài `draft` không được chia sẻ), trộn vào PATCH thì một request vừa đổi tên vừa đổi quyền, khó kiểm.

Lọc trên `GET /lessons`: `?q=` (tìm trong title), `?level=`, `?tags=a,b`, `?status=`, `?limit=`, `?offset=`.

**`LessonSummary`** (trong danh sách):

```json
{
  "id": "uuid", "owner_id": "uuid", "title": "Weather report",
  "source_type": "local_file", "source_url": null,
  "language": "en", "level": "B1", "visibility": "private",
  "tags": ["news"], "status": "ready",
  "duration_seconds": 612.5, "sentence_count": 148,
  "created_at": "...", "updated_at": "..."
}
```

**`LessonDetail`** = `LessonSummary` + `audio_url` + `sentences[]` + `error_message`.

`audio_url` = `/api/v1/lessons/{id}/media`, gọi kèm bearer token — **không** phải URL công khai.

**`audio_url` là `null` với bài `youtube` / `podcast`.** Worker stream media từ URL, chuẩn hóa, bóc text rồi **không giữ lại byte nào**, nên chỉ bài `local_file` mới có file để phục vụ. E đọc `null` là "dùng engine đọc máy" và **không gọi** `/media`. Để bài YouTube cũng phát được audio gốc thì worker phải lưu WAV đã chuẩn hóa lại — chưa làm, xem slide "còn hở chỗ nào" trong `docs/slides-architecture.md`.

**`GET /lessons/{id}/media`** — quyền đọc giống hệt `GET /lessons/{id}`: chủ sở hứu, admin, hoặc bất kỳ ai nếu bài `public`; bài riêng tư của người khác là **404, không phải 403**. Response là byte audio thô (`audio/mpeg` | `audio/wav` | `audio/mp4` | `video/mp4`) + `Content-Length` + `Accept-Ranges: none` + `Cache-Control: private, max-age=3600`.

| Mã | Khi nào |
|---|---|
| 400 `INVALID_MEDIA` | `media_path` trong DB không phải dạng `<owner_id>/<file>` server tự cấp (hàng bị sửa tay) |
| 404 `LESSON_NOT_FOUND` | không có bài đó, hoặc caller không được đọc nó |
| 404 `MEDIA_NOT_FOUND` | có hàng nhưng file không còn trên đĩa (volume bị xóa, DB restore, bài seed demo) |
| 409 `MEDIA_NOT_STORED` | bài `youtube` / `podcast`: bài có thật, chỉ là không có byte ở đây |

**Không hỗ trợ `Range`** (nên `Accept-Ranges: none`): E tải trọn file một lần thành blob rồi seek trong blob, nên byte range là code không ai gọi. Dán URL này vào thanh địa chỉ cũng không ra gì vì không có bearer token.

`source_type`: `local_file` | `youtube` | `podcast` (khớp `MEDIA_SOURCE_KINDS` của E và `MediaSourceFactory` của B). `source_url` chỉ khác null với youtube/podcast.

`status` (`LessonStatus`): `draft` | `processing` | `ready` | `failed` — **chữ thường**.

### 4.2 Jobs — C (endpoint nộp bài và đọc job: A) ✅ đã triển khai

```
POST /lessons/{id}/jobs    → 202  nộp bài để xử lý        ✅ A
GET  /jobs/{id}            → 200  trạng thái job          ✅ A
GET  /jobs/{id}/events     → SSE  stream tiến độ         ✅ C
POST /jobs/{id}/cancel     → 202  xin hủy                ✅ C
POST /jobs/{id}/retry      → 202  chạy lại job FAILED     ✅ C
```

**`cancel` trả 202 nghĩa là "đã nhận yêu cầu", chưa phải "đã dừng"** (issue #58). Job `PENDING` hủy ngay; job đang phiên âm dừng sau vài giây (worker xem cờ hủy 2 giây một lần), job ở bước khác dừng ở điểm kiểm tra sau bước đó (ở `DOWNLOADING`, tức đang chuẩn bị media, "Cancelling" có thể kéo dài đến khi bước này xong), và trong lúc đó SSE gửi `message: "Cancelling"` với `status` chưa đổi. Sau 202, giao diện hiện "Đang hủy…" và **không** tự chuyển sang `CANCELLED` hay đóng stream; chỉ khi SSE (hoặc `GET /jobs/{id}`) báo `status` là `CANCELLED`, `FAILED` hoặc `DONE` mới kết thúc — job có thể xong hoặc lỗi trước khi lệnh hủy kịp có hiệu lực.

**`retry` chỉ nhận job `FAILED` có lỗi `TRANSIENT` và còn lượt** (`attempt < max_attempts`), là **job mới nhất** của bài học (job cũ hơn trả 409 `INVALID_JOB_TRANSITION`), và chạy lại **cùng** job (`job_id` giữ nguyên, `attempt` tăng 1), nên client theo dõi tiếp đúng stream `GET /jobs/{id}/events` đó. Job `CANCELLED` trả 409. Khác với nộp lại bằng `POST /lessons/{id}/jobs` — xem bảng ở 4.1.

**`JobProgressEvent`** — khớp `JobProgressEventDto` của E:

```json
{
  "job_id": "uuid", "lesson_id": "uuid",
  "status": "TRANSCRIBING", "progress": 43,
  "message": "Transcribing segment 12",
  "error": null, "error_kind": null,
  "seq": 42,
  "version": 7,
  "updated_at": "..."
}
```

`version` (int, bắt đầu từ 1) tăng đúng 1 mỗi lần **job** đổi trạng thái, bật cờ hủy hoặc bắt đầu lượt mới. Nó chỉ đếm thay đổi của entity: `progress` và `message` nằm ở Redis nên **không** làm `version` tăng.

**`seq` — số thứ tự của sự kiện.** Mỗi sự kiện phát ra cho một job (đổi trạng thái, đổi `progress`, hay chỉ đổi `message`) nhận một `seq` mới từ Redis `INCR job:seq:{id}`, và server gửi nó cả ở dòng SSE `id:`. Nhờ vậy các sự kiện chỉ khác `progress` hay `message` (ví dụ "Transcribing segment 12" → "Transcribing segment 13" khi hai đoạn cùng được làm tròn đến một phần trăm) không bao giờ bị coi là trùng. Whisper không biết trước tổng số đoạn, nên thông điệp không có mẫu số.

**Client chỉ dùng một luật:** xếp mỗi sự kiện theo cặp **`(version, seq)`** — so `version` trước, bằng nhau thì so `seq`. Sự kiện có cặp **lớn hơn** cặp của sự kiện đang hiển thị thì áp dụng **toàn bộ** (trạng thái, `progress`, `message`, lỗi); ngược lại thì bỏ cả sự kiện. `updated_at` chỉ để hiển thị.

- `version` đứng trước vì nó là thứ tự thật của trạng thái (đã lưu, ghi bằng khóa lạc quan). API (hủy) và worker (đổi trạng thái) cùng phát được nên sự kiện có thể tới lệch thứ tự; sự kiện thuộc `version` cũ hơn bị bỏ hẳn, kể cả `message` của nó.
- `seq` chỉ phân thứ tự **trong cùng một `version`** (các sự kiện tiến độ).

**Kết nối lại:** mỗi khi mở một kết nối SSE mới, client **xóa cặp `(version, seq)` đang giữ**, nên sự kiện đầu tiên luôn được nhận. Trình duyệt vẫn gửi `Last-Event-ID`, nhưng server **không phát lại** lịch sử: sự kiện đầu tiên là một snapshot (trạng thái và `version` từ DB, `progress` từ Redis hoặc suy ra từ `status` nếu Redis không có) với `seq` mới. Một sự kiện của worker phát ngay trước snapshot nhưng tới sau vẫn được nhận nếu nó có `version` mới hơn, vì `version` được so trước `seq`.

**Giữ `seq` không lùi** (cách C làm bên trong; client không phụ thuộc vào phần này): `seq` chỉ cần tăng **trong một kết nối**, vì client xóa cặp đang giữ mỗi lần kết nối lại. Key `job:seq:{id}` hết hạn 24 giờ sau sự kiện cuối, nên job bị xóa hay không ai xem cũng không để lại key mãi. Key không hết hạn được giữa một kết nối: kết nối dài nhất 10 phút, và mỗi sự kiện gia hạn lại key. Redis hỏng thì server tự đếm tiếp trong kết nối đó. Nếu server thấy `seq` không lớn hơn số nó đã gửi trên kết nối đó (key mất, Redis bị xóa dữ liệu), server **đóng luồng**; client kết nối lại, xóa cặp đang giữ, và nhận snapshot mới.

**Tải của SSE:** mỗi stream đọc database và Redis 1 lần/giây, tức tối đa khoảng 10 lần đọc database/giây cho mỗi user với giới hạn mặc định. Chưa đo tải. Client gọi SSE bằng `fetch` kèm header `Authorization` (`SseJobTransport`), vì `EventSource` không gửi được header.

`status` (`JobStatus`): `PENDING` `DOWNLOADING` `TRANSCRIBING` `SEGMENTING` `DONE` `FAILED` `CANCELLED` — **CHỮ HOA**.

> **Vết xấu đã biết:** `lesson.status` chữ thường, `job.status` chữ HOA. Lệch nhau thật, nhưng C và E đều đã viết theo `PLAN_Dictation_App.md`; đổi bây giờ tốn hơn là được. **Contract chốt giữ nguyên hai kiểu**, và client không được dùng chung hàm so sánh cho cả hai.

Ba điểm đã chốt cho bảng `jobs` (xem thêm quyết định chi tiết đã trao đổi với C):

- `lesson_id` **NOT NULL** — luồng tạo `Lesson` trước, đẩy job sau. E bỏ `| null` trong DTO.
- `progress` lấy từ **Redis** (`job:progress:{id}`), **không** là cột trong bảng `jobs`. Cột `status` mới là sự thật bền.
- Mỗi bài học chỉ một job đang chạy, chặn bằng **partial unique index**. Vi phạm → **409 `JOB_ALREADY_RUNNING`**.

**Đã triển khai (PR đợt 2 của C):** migration `0004_jobs` tạo bảng theo đúng ba điểm trên (index viết dạng `status NOT IN ('DONE','FAILED','CANCELLED')`), thêm `owner_id` (FK `users`, CASCADE) và `version`.

### 4.3 Practice và thống kê — D ✅ đã triển khai

```
GET  /practice/strategies                    → 200  chiến lược chấm điểm
POST /practice/sessions                      → 201  bắt đầu phiên luyện
POST /practice/sessions/{id}/attempts        → 200  nộp câu trả lời
POST /practice/sessions/{id}/skip            → 200  bỏ qua câu
GET  /practice/sessions/{id}/hint            → 200  lấy gợi ý
POST /practice/sessions/{id}/finish          → 200  kết thúc phiên
GET  /practice/sessions/{id}/result          → 200  xem kết quả
POST /lessons/{id}/attempts                  → 201  nộp một lần luyện
GET  /lessons/{id}/attempts                  → 200  lịch sử luyện của mình
GET  /stats/me, /stats/overview              → 200  thống kê tổng quan
GET  /stats/history                          → 200  lịch sử tiến độ
GET  /stats/mistakes                         → 200  thống kê lỗi
```

Các endpoint đã triển khai và được mô tả trong [`openapi.json`](openapi.json). Câu trong phiên được định danh bằng `index` (không id), và `cloze_indexes` thuộc response của practice chứ không của lesson.

### 4.4 Admin — A, tuần 7 ✅ đã triển khai

```
GET   /admin/users                     → 200  phân trang
PATCH /admin/users/{id}                → 200  khóa/mở, đổi role
GET   /admin/lessons?visibility=pending_review
POST  /admin/lessons/{id}/approve      → 200
GET   /admin/jobs                      → 200  job đang chạy và job treo
GET   /admin/audit-logs                → 200  nhật ký hành động, mới nhất trước
```

Mọi route cần `role=admin`, thiếu quyền → **403 `FORBIDDEN`**.

Đã có trong backend (`app/api/endpoints/admin.py`). Chi tiết chốt khi cài:

- Cả bốn danh sách trả `{ items, total, limit, offset }` như mục 3.3 (`limit` 1–100, mặc định 20).
- `GET /admin/users`: cũ nhất trước. Mỗi phần tử là `UserResponse`.
- `PATCH /admin/users/{id}`: thân `{ "is_active"?: bool, "role"?: "user" | "admin" }`, cần ít nhất một trường (không thì 422). Trả `UserResponse`. Không có user → 404 `USER_NOT_FOUND`. Admin tự khóa hoặc tự hạ quyền chính mình → 403 `FORBIDDEN`: việc đó phải do một admin khác làm. Khi thay đổi làm mất một admin đang hoạt động, server khóa các dòng admin trước khi ghi, nên hai admin hạ quyền lẫn nhau cùng lúc thì người đến sau nhận 403 và hệ thống luôn còn ít nhất một admin. Tài khoản bị khóa bị từ chối ngay ở request kế tiếp, không cần chờ token hết hạn.
- `GET /admin/lessons`: nhận các bộ lọc của thư viện (`q`, `status`, `level`, `tags`) cộng `visibility`. Không gửi `visibility` thì trả bài của mọi mức.
- `POST /admin/lessons/{id}/approve`: chỉ bài đang `pending_review` mới duyệt được, trả `LessonDetailResponse` với `visibility = public`. Bài `private` hoặc đã `public` → 400 `INVALID_LESSON`, không đổi gì. Bài được khóa dòng khi kiểm tra, nên chủ bài vừa rút về `private` sẽ không bị duyệt đè thành `public`. Không có bài → 404 `LESSON_NOT_FOUND`.
- `GET /admin/jobs`: chỉ job chưa kết thúc (`PENDING`, `DOWNLOADING`, `TRANSCRIBING`, `SEGMENTING`), job lâu chưa cập nhật nhất đứng đầu. Mỗi phần tử là `JobResponse` cộng `lesson_title`, `owner_email`, `is_stalled`. `is_stalled = true` khi job chưa đổi gì trong `JOB_STALLED_AFTER_SECONDS` giây (mặc định 900). `?stalled=true` chỉ trả job treo và `total` cũng chỉ đếm job treo. `is_stalled` nghĩa là "im lặng quá lâu", **không** phải "worker đã chết": dòng job chỉ đổi khi chuyển bước, nên một bước phiên âm dài hoặc job chờ lâu trong hàng đợi cũng bị đánh dấu. Response có thêm `unreadable_job_ids`: id các job trong trang mà dòng lưu bị hỏng nên không đọc được; chúng vẫn được đếm trong `total` nhưng không nằm trong `items`, và request không còn trả 500 vì một dòng hỏng.
- `GET /admin/audit-logs`: mới nhất trước, lọc được bằng `?action=`. Mỗi phần tử: `{ id, occurred_at, action, actor_id, actor_email, target_type, target_id, target_label, details, request_id }`. Các `action` hiện có:

  | `action` | Ghi khi | `details` |
  |---|---|---|
  | `user.access_changed` | Admin khóa/mở khóa hoặc đổi role qua `PATCH /admin/users/{id}` | `{ "is_active"?: {from, to}, "role"?: {from, to} }` — chỉ trường thật sự đổi |
  | `lesson.approved` | `POST /admin/lessons/{id}/approve` thành công | `{ "owner_id": "<uuid>" }` |
  | `user.password_changed` | `POST /users/me/password` thành công | `{}` — không bao giờ chứa mật khẩu hay hash |
  | `lesson.deleted` | `DELETE /lessons/{id}` thành công | `{ "owner_id": "<uuid>" }` |
  | `auth.login_failed` | Đăng nhập bị từ chối vì email/mật khẩu sai hoặc tài khoản bị khóa | `{}` — không lưu password; email thử đăng nhập là `target_label`, actor để `null` |

  Khi ghi nhận `auth.login_failed`, bản ghi cùng loại cũ hơn 90 ngày được dọn; nếu không có lần đăng nhập thất bại mới, bản ghi cũ có thể còn hiển thị lâu hơn. Các loại audit khác được giữ nguyên.

  Dòng nhật ký được ghi **cùng transaction** với thay đổi; nếu không ghi được log thì thay đổi cũng rollback. Một thay đổi bị từ chối hoặc không làm đổi dữ liệu không sinh log, ngoại trừ `auth.login_failed` là sự kiện từ chối đăng nhập được ghi có chủ đích. `actor_email` và `target_label` (email của user, tiêu đề bài học) là bản chụp lúc ghi, nên vẫn đọc được sau khi tài khoản đổi tên hay bài học bị xóa. `request_id` là `X-Request-ID` của request đó, dùng để tìm đúng dòng trong log server. Không có route cho phép sửa/xóa audit log; chỉ `auth.login_failed` được dọn tự động theo thời hạn lưu giữ. `action` lạ → 422.

---

## 5. Việc phải làm từ contract này

| # | Việc | Ai | Hạn |
|---|---|---|---|
| 1 | ~~Bỏ `is_public`, thêm `visibility` + `level`, migration 0005~~ | A | ✅ T6 |
| 2 | ~~Thêm `role` vào `UserResponse`~~ | A | ✅ T6 |
| 3 | ~~Xóa `schemas/lessons.py` bản nháp~~ — đã viết lại đúng entity | A | ✅ T6 |
| 4 | ~~Đánh deprecated `/auth/me`~~ — `deprecated=True`, hiện gạch ngang trong `/docs` | A | ✅ T6 |
| 5 | Sửa `LessonResponseDto`: `difficulty`→`level`, bỏ `content`, bỏ `id` của câu, `visibility` thay boolean | E | T6 |
| 6 | Map `page/pageSize` → `limit/offset` | E | T6 |
| 7 | Bỏ `\| null` khỏi `lesson_id` trong `JobProgressEventDto` | E | T6 |
| 8 | Dùng `/users/me`, bỏ `/auth/me` | E | T6 |
| 9 | ~~Bảng `jobs` theo 3 quyết định ở 4.2, migration **0004**~~ — PR đợt 2 của C | C | ✅ T6 |
| 10 | Chốt response của practice theo 4.3 | D | T6 |
| 12 | ~~Nối `SubmitMediaJob` vào endpoint, chốt thân 202~~ — `POST /lessons/{id}/jobs` + `GET /jobs/{id}`, xem 4.2 | A | ✅ T7 |
| 13 | ~~`GET /jobs/{id}/events` (SSE), `cancel`, `retry`~~ — PR đợt 5 của C, xem 4.2 | C | ✅ T7 |
| 14 | Gọi `POST /lessons/{id}/jobs` sau khi tạo bài học; đọc `version` làm mốc cho SSE | E | T7 |
| 11 | Thêm `seq: number` và `version: number` vào `JobProgressEventDto` và `JobProgressEvent` trong `job.types.ts` (hiện chưa có), xếp sự kiện theo cặp `(version, seq)` như 4.2 | E | trước đợt 5 (SSE) |

**Số migration đã chia** để không có hai head: `0004` của C (jobs), `0005` của A (lesson visibility + level). `0005` merge trước, nên theo ghi chú trong file `0005`, `0004` đặt `down_revision = "0005_lesson_visibility"`: chuỗi thật là `0003 → 0005 → 0004`, một head.

---

## 6. Khi đổi API

1. Sửa code.
2. `cd backend && python -m scripts.export_openapi` → commit cả `docs/openapi.json`.
3. Nếu là breaking change, sửa mục 3 hoặc 4 của file này **trong cùng PR**.
4. CI fail nếu quên bước 2.
