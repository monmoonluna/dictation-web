# Thiết kế phần A — khung hệ thống, M1 (Auth/User) và M7 (quản trị)

Tài liệu pattern của **A** theo mục 8.3 của `PLAN_Dictation_App.md`: ba pattern
**Repository, Singleton, Decorator**, kèm lý do dùng, sơ đồ lớp và chỗ xem code.
Sơ đồ lớp chi tiết nằm ở
[diagrams/class-diagrams-patterns.md](diagrams/class-diagrams-patterns.md) mục
#1, #2, #3; tài liệu này giải thích **quyết định thiết kế** và những cái bẫy đã
tránh.

**Trạng thái:** cả ba pattern đã triển khai và có test. Phần còn lại của A là
M7 (admin API) và phục hồi job `PENDING` quá lâu (đợt 5, chốt cùng C).

---

## 0. Phạm vi của A

| Nhóm | Thành phần |
|---|---|
| Khung hệ thống | `app/main.py` (`create_app`), `app/container.py`, `api/router.py`, `api/middleware/*` |
| M1 — Auth & user | `use_cases/register_user.py`, `authenticate_user.py`, `refresh_tokens.py`, `manage_profile.py`, `manage_settings.py`, `api/endpoints/auth.py`, `users.py`, `api/dependencies/auth.py` |
| Hạ tầng dùng chung | `infrastructure/config`, `infrastructure/database` (session, UoW, 7 repository), `infrastructure/memory`, `infrastructure/security`, `infrastructure/cache` |
| Vận hành | `docker-compose.yml`, `backend/Dockerfile`, `Dockerfile.worker`, `alembic/versions/*`, `.github/workflows/ci.yml` |

Hai quyết định chung mà cả nhóm dựa vào:

1. **Khuôn lỗi thống nhất.** Mọi thất bại — kể cả 422 — trả cùng một thân:
   `{"detail": {"code": ..., "message": ...}}`, 422 thêm `fields`, 500 luôn là
   `INTERNAL_ERROR` và **không bao giờ** trả stack trace. `resolve_status_code`
   trong `api/middleware/error_handlers.py` là bảng duy nhất map
   `DomainError → HTTP status`; `tests/test_error_status_coverage.py` sẽ đỏ nếu
   ai thêm một lỗi domain mà quên map.
2. **Request id xuyên suốt.** `RequestContextMiddleware` đặt request id vào một
   `contextvar`, `ContextFilter` gắn vào mọi dòng log, và response mang
   `X-Request-ID`. Nhờ vậy `TimedUseCase` (pattern #3) không cần cấu hình log
   riêng, và `RedactingFilter` chặn token/email lọt vào log.

---

## 1. Repository

### Vấn đề
Use case cần đọc/ghi dữ liệu. Nếu chúng gọi trực tiếp SQLAlchemy thì:
- `domain/` và `application/` phụ thuộc vào thư viện ngoài, trái Hexagonal;
- mọi test cần một PostgreSQL thật, nên B/C/D/E không làm song song được.

### Cách giải
`BaseRepository[T, ID]` là một ABC generic trong `domain/ports/repository.py` với
5 phương thức CRUD. Mỗi aggregate có một interface con thêm truy vấn riêng
(`find_by_email`, `search`, `replace_sentences`, `claim`...). Mỗi interface có
**hai** adapter: SQLAlchemy cho production, in-memory cho test và dev.

### Những quyết định đáng bảo vệ khi vấn đáp

- **`save()` chỉ insert, không upsert.** Lưu một entity có id đã tồn tại là lỗi
  lập trình, không phải update: dùng `update()`. Mỗi adapter báo theo cách của
  nó (`IntegrityError` ở SQLAlchemy, `ValueError` ở in-memory) — bắt
  `IntegrityError` ngay trong repository sẽ nuốt luôn mọi vi phạm ràng buộc khác.
- **`delete()` không được ném khi bản ghi đã biến mất** (idempotent), để lệnh
  xóa lặp lại không thành 500.
- **Một test hợp đồng cho mọi adapter.** `tests/test_repository_contract.py`
  chạy cùng bộ assert cho bản SQLAlchemy và bản in-memory, nên bản in-memory
  không thể "dễ tính" hơn bản thật.
- **Trạng thái job không ghi qua `update()` chung.** Theo yêu cầu của C,
  `JobRepository` chỉ cho `claim()` và `fail_pending()` đổi `status`, `attempt`,
  lỗi, cờ hủy và `version`; cả hai gọi hành động của `Job` trên bản đang lưu nên
  luật State luôn được giữ.
- **`LessonRepository.lock()`** (`SELECT … FOR UPDATE`) được thêm cho C, để mọi
  đường ghi đều khóa theo thứ tự **Lesson → Job**, cùng chiều với
  `ON DELETE CASCADE`. Khóa chiều ngược lại gây deadlock khi bài học bị xóa đồng
  thời.
- **Lỗi dữ liệu hỏng không phải lỗi client.** Khi đọc một dòng job không hợp lệ,
  repository ghi log mức error và ném `CorruptJobDataError` (không phải
  `DomainError`) để API trả 500; `INVALID_JOB` (400) chỉ dành cho dữ liệu do
  client gửi lên.

### Unit of Work
`application/ports/unit_of_work.py` tách việc **commit** khỏi repository:
repository chỉ thêm/sửa trong session, use case quyết định ranh giới giao dịch.
`get_db` (một session mỗi request) commit khi handler trả về và rollback khi có
exception. Worker **không** dùng session của API: `SqlAlchemyJobTransactions`
(port `application/ports/job_transactions.py`) mở một giao dịch ngắn cho **mỗi
lần đổi trạng thái** của job, để việc chậm (chuẩn bị media, phiên âm) không giữ
khóa dòng.

Code: `domain/ports/repository.py`, `domain/repositories/*`,
`infrastructure/database/repositories/*`, `infrastructure/memory/*`,
`infrastructure/database/unit_of_work.py`,
`infrastructure/database/job_transactions.py`.

---

## 2. Singleton

### Vấn đề
`Settings` (đọc `.env`), engine SQLAlchemy và client Redis đều **đắt** và phải
tạo đúng một lần cho mỗi tiến trình. Nhưng Singleton kiểu kinh điển
(`instance = MyClass()` ở mức module, hoặc `__new__` trả về chính nó) có hai
nhược điểm thật trong dự án này:
- test không reset được, nên một test đổi `SECRET_KEY` làm hỏng test sau;
- import module là đã phải có DB cấu hình đúng, nên `pytest --help` cũng chết.

### Cách giải
`@lru_cache(maxsize=1)` trên **hàm khởi tạo**, và FastAPI lấy nó qua `Depends`:

| Hàm | Trả về | File |
|---|---|---|
| `get_settings()` | `Settings` | `infrastructure/config/settings.py` |
| `get_engine()` | `AsyncEngine` | `infrastructure/database/session.py` |
| `get_session_factory()` | `async_sessionmaker` | `infrastructure/database/session.py` |
| `get_queue_client()` | `redis.asyncio.Redis` | `infrastructure/messaging/queue_client.py` |

Ba tính chất đi kèm:

1. **Một instance mỗi tiến trình** — đúng mục tiêu của Singleton.
2. **Reset được**: test gọi `get_settings.cache_clear()`.
3. **Lazy**: engine chỉ được tạo ở lần gọi đầu, nên import module không đòi
   `DATABASE_URL`.

Và vì mọi nơi nhận nó **qua dependency injection** chứ không `import` biến
global, không có gì trong `domain/` hay `application/` với tay vào một đối tượng
toàn cục — điều kiện để test kiến trúc (`tests/test_architecture.py`) pass.

> Câu hỏi hay bị hỏi: "`lru_cache` thì còn là Singleton không?" Có: tính chất
> cần bảo đảm là *đúng một instance dùng chung*, không phải *cấm tạo instance
> thứ hai*. Phần cấm là tác dụng phụ của `__new__`, và chính nó làm test khó
> viết. Test `tests/test_singleton.py` kiểm hai lần gọi trả về cùng một object.

### Một chi tiết nhỏ nhưng cố ý
`get_engine()` **không** truyền `echo=settings.debug`. SQLAlchemy khi bật `echo`
sẽ tự cài một log handler riêng, làm mỗi dòng log in hai lần và bỏ qua
`RedactingFilter`. Thay vào đó `configure_logging` nâng mức
`sqlalchemy.engine`, nên SQL đi qua đúng một handler của dự án.

---

## 3. Decorator

### Vấn đề
Hai nhu cầu cắt ngang: (a) **cache** kết quả transcribe theo hash media, vì đây
là lời gọi đắt nhất của hệ thống; (b) **đo thời gian** use case. Cả hai không
được sửa vào class gốc, và phải xếp chồng được theo thứ tự tùy ý.

### Cách giải 1 — `CachedTranscriber` (Decorator đúng sách)
`CachedTranscriber` **cài đặt chính `TranscriberPort` mà nó bọc**. Mọi caller —
worker, use case, test — không phân biệt được, nên có thể xếp
`Cached(Timed(Whisper))` theo thứ tự nào cũng được, điều kế thừa thường không
làm được.

Những chi tiết quyết định chất lượng:

| Quyết định | Vì sao |
|---|---|
| Khóa băm **nội dung audio** (sha256 của `media.buffer`), không băm tên file | Hai người upload cùng tên `lesson1.mp3` không được dùng chung kết quả |
| Khóa gộp cả `fingerprint` engine, ngôn ngữ, có/không timestamp | Cùng audio xin tiếng Anh và tiếng Việt là hai bản phiên âm khác nhau |
| `fingerprint` trả về của **inner**, không của decorator | `Cached(Timed(Whisper))` vẫn báo `whisper:base`, khóa nêu tên engine chứ không nêu đống wrapper |
| `None` / `""` / `"auto"` cho ngôn ngữ là **ba** khóa khác nhau (`detect`, `lang=`, `lang=auto`) | Gộp lại từng làm một bài xin "auto" được trả kết quả của bài không nêu ngôn ngữ, và trả về `"en"` |
| Prefix có version (`transcript:v3`) | Khi C thêm `words` vào `TranscriptionResult`, bump prefix là cách duy nhất loại các entry cũ |
| Lỗi đọc **và** lỗi ghi cache đều chỉ ghi `warning` | Cache là tối ưu hóa: Redis sập phải trả giá bằng một lần tính lại, không phải bằng cả request. Ghi lỗi vào cache thì nó sẽ lỗi suốt TTL |
| Entry không còn khớp schema → coi như miss | Ném exception biến chi tiết cache thành request lỗi; decode một phần thì trả về kết quả thiếu field một cách im lặng |
| Bắt `Exception` chứ không `RedisError` | `CachePort` không nêu kiểu lỗi của nó; nêu lỗi của Redis ở đây là buộc decorator vào một adapter. `CancelledError` là `BaseException` nên request bị hủy vẫn thoát đúng |

### Cách giải 2 — `TimedUseCase` (biến thể duck-typed)
Use case **không có interface chung** (mỗi cái có `execute` với tham số khác
nhau), nên đây không phải Decorator kiểu sách: nó forward `execute` và trả mọi
thứ còn lại qua `__getattr__`, nên wrapper vẫn là drop-in replacement.
Khi thất bại, nó log **tên class của exception**, không log message — message có
thể chứa email hoặc token.

Code: `infrastructure/ai/cached_transcriber.py`,
`application/decorators/timed.py`, `infrastructure/cache/*`.
Test: `tests/test_cached_transcriber.py`, `tests/test_timed_use_case.py`,
`tests/test_transcription_options.py`, `tests/test_prune_transcript_cache.py`.

---

## 4. Bảo mật của M1 (ngoài ba pattern)

| Quyết định | Nơi thực thi | Lý do |
|---|---|---|
| Role đọc từ DB mỗi request, **không** nằm trong JWT | `require_role` trong `api/dependencies/auth.py` | Admin vừa bị hạ quyền sẽ hết quyền ngay, không phải chờ token hết hạn |
| Token mang `type` (`access`/`refresh`) và được kiểm khi decode | `JWTService.decode` | Nếu không, refresh token dùng được như access token |
| Đổi mật khẩu vô hiệu mọi token cũ | `user.was_issued_before_password_change(claims.issued_at)` | Áp dụng cho cả access và refresh |
| Email sai định dạng, email không tồn tại, mật khẩu sai → cùng một lỗi | `AuthenticateUser.execute` | Không tiết lộ email nào đã đăng ký |
| `/auth/register` không trả token | `api/endpoints/auth.py` | Chỉ có một đường duy nhất phát hành token pair |
| Hash mật khẩu bằng Argon2 | `Argon2PasswordHasher` | Theo khuyến nghị hiện hành, thay vì bcrypt |
| `debug=True` không bao giờ bật trên app | `create_app()` | Starlette khi debug trả traceback cho client và bỏ qua error handler |
| Giới hạn tần suất cho login và nộp job | `api/dependencies/rate_limit.py`, port `RateLimiter` | Mỗi lần login là một lần đoán mật khẩu; mỗi lần nộp job có thể khởi động một lượt phiên âm |
| Nhật ký hành động | port `AuditLog`, bảng `audit_logs` | Khóa tài khoản, đổi role, duyệt/xóa bài, đổi mật khẩu; cả đăng nhập thất bại (không lưu mật khẩu) |

### Giới hạn tần suất (task 7.6)

- **Không thêm thư viện.** `RedisRateLimiter` dùng lại client Redis của Singleton `get_queue_client`: một key đếm cho mỗi đối tượng, TTL bằng độ dài cửa sổ. `INCR` và `EXPIRE` chạy trong một script Lua, vì tách hai lệnh thì tiến trình chết ở giữa sẽ để lại key không có TTL và đối tượng đó bị từ chối mãi mãi.
- **Login đếm theo cặp (địa chỉ client, email), rồi theo địa chỉ riêng.** Kiểm tra cặp trước để các lần vượt giới hạn cho một email không tiêu ngân sách chung của NAT; giới hạn địa chỉ riêng vẫn chặn xoay email để spam audit. Địa chỉ lấy từ kết nối, không đọc `X-Forwarded-For`: API được gọi trực tiếp nên header đó là thứ client tự điền.
- **Hỏng thì mở.** Redis không truy cập được → cho qua và ghi warning. Đánh đổi có chủ ý: mất Redis thì mất giới hạn, nhưng không mất đăng nhập.
- **Key là hash.** Email không nằm trong tên key Redis.
- Giới hạn: cửa sổ cố định cho phép tối đa gấp đôi số lần ở ranh giới hai cửa sổ. Chấp nhận được với mục đích làm chậm dò mật khẩu; muốn chặt hơn thì đổi adapter sang sliding window, port không đổi.

### Nhật ký hành động (task 7.4)

- **Vì sao `AuditLog` không kế thừa `BaseRepository`.** `BaseRepository` hứa có `update` và `delete`; người gọi không được sửa/xóa lịch sử. Port chỉ có `record` và `list_page`; việc dọn `auth.login_failed` quá 90 ngày là retention nội bộ của adapter.
- **Không khóa ngoài, có bản chụp.** Xem [erd.md](erd.md). `actor_email` và `target_label` được chép lúc ghi.
- **Thay đổi nghiệp vụ ghi ở use case.** `UpdateUserAccess`, `ApproveLesson`, `DeleteLesson` và `ChangePassword` nhận `AuditLog` qua constructor để mọi đường gọi đều để lại dấu. Ngoại lệ là `auth.login_failed`: endpoint ghi sự kiện rồi trả response lỗi (không raise) để transaction commit; response vẫn dùng chung mapper/envelope với exception handler.
- **Cùng session với thay đổi**, nên hoặc cả hai được commit hoặc không cái nào. Thay đổi bị từ chối/không đổi dữ liệu không sinh log; `auth.login_failed` được ghi có chủ đích. Loại log này được dọn khi có lần thất bại mới nếu bản ghi cũ hơn 90 ngày (không phải lịch dọn định kỳ).

Sequence diagram của luồng đăng nhập, đăng ký và refresh:
[diagrams/sequence-login.md](diagrams/sequence-login.md).

---

## 5. Hợp đồng A đã chốt với các thành viên khác

| Với ai | Nội dung |
|---|---|
| **C** | `jobs.lesson_id` FK `ON DELETE CASCADE`; partial unique index bảo đảm mỗi bài học tối đa một job đang chạy; progress ở Redis, không có cột trong bảng `jobs`; worker dùng session riêng; map `JobAlreadyRunningError → 409`, `QueueUnavailableError → 503`; thêm `LessonRepository.lock()` |
| **B** | `MediaSourceFactory` được đăng ký ở `container.py` với `max_size_bytes` lấy từ `Settings.max_upload_size_mb`; lỗi media map sang HTTP trong `STATUS_BY_ERROR` |
| **D** | `CurrentUserDep` là đường lấy `user_id` chính thức cho practice API; các endpoint của D hiện nhận `user_id` qua tham số nên đổi sang `CurrentUserDep` không ảnh hưởng facade |
| **E** | Khuôn lỗi `{code, message}` + `X-Request-ID`; `/auth/login`, `/auth/refresh`, `/users/me` theo `api-contract.md` |

---

## 6. Test và coverage phần A

| Chủ đề | Test |
|---|---|
| Kiến trúc: `domain/` không import thư viện ngoài | `tests/test_architecture.py` |
| Mọi `DomainError` đều có HTTP status | `tests/test_error_status_coverage.py`, `tests/test_error_handlers.py` |
| Hợp đồng repository cho cả hai adapter | `tests/test_repository_contract.py` |
| Singleton trả cùng instance, reset được | `tests/test_singleton.py` |
| Decorator cache: hit/miss, khóa, lỗi cache, schema cũ | `tests/test_cached_transcriber.py`, `tests/test_transcription_options.py` |
| Decorator đo thời gian | `tests/test_timed_use_case.py` |
| Auth API, RBAC, JWT, hash mật khẩu | `tests/test_auth_api.py`, `test_rbac.py`, `test_jwt_service.py`, `test_password_hasher.py` |
| Chuỗi migration alembic liên tục | `tests/test_migration_chain.py` |
| Nhật ký hành động: ghi gì, không ghi gì, ai đọc được | `tests/test_audit_log.py`, `tests/integration/test_sqlalchemy_audit_log.py` |
| Giới hạn tần suất: luật cửa sổ, adapter Redis, hai endpoint | `tests/test_rate_limit.py`, `tests/integration/test_redis_rate_limiter.py` |
| OpenAPI khớp `openapi.json` đã chốt | `tests/test_openapi_contract.py` |

Số liệu coverage mới nhất: [test-coverage-report.md](test-coverage-report.md).
