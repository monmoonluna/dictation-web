# Sơ đồ lớp cho 15 vị trí áp dụng Design Pattern

Deliverable của **tuần 11** ("sơ đồ cuối") và mục 8.3 trong `PLAN_Dictation_App.md`:
mỗi pattern có (1) sơ đồ lớp, (2) lý do dùng, (3) chỗ xem code.

Đánh số và người phụ trách theo bảng mục 3 của `PLAN_Dictation_App.md`.
**14 pattern khác nhau, 15 vị trí áp dụng** (State dùng hai lần: Job ở backend,
Player ở frontend).

| # | Pattern | Người | Trạng thái code | Mục |
|---|---|---|---|---|
| 1 | Repository | A | đã làm | [#1](#1-repository--a) |
| 2 | Singleton | A | đã làm | [#2](#2-singleton--a) |
| 3 | Decorator | A | đã làm | [#3](#3-decorator--a) |
| 4 | Factory | B | đã làm | [#4](#4-factory--b) |
| 5 | Adapter | B | `LocalFileSource`, `FFmpegAdapter` đã làm; YouTube/caption còn lại | [#5](#5-adapter--b) |
| 6 | Template Method | B | đã làm (`MediaIngestionTemplate`), **đã nối vào worker** (PR #76) | [#6](#6-template-method--b) |
| 7 | Command | C | đã làm | [#7](#7-command--c) |
| 8 | State (Job) | C | đã làm | [#8](#8-state-job--c) |
| 9 | Chain of Responsibility | C | **thiết kế, chưa code** (đợt 4) | [#9](#9-chain-of-responsibility--c) |
| 10 | Strategy | D | đã làm (4 thuật toán) | [#10](#10-strategy--d) |
| 11 | Facade | D | đã làm | [#11](#11-facade--d) |
| 12 | Builder | D | đã làm (`FeedbackReportBuilder`, `StatsFilterBuilder`) | [#12](#12-builder--d) |
| 13 | Observer | E | đã làm | [#13](#13-observer--e) |
| 14 | State (Player) | E | đã làm | [#14](#14-state-player--e) |
| 15 | Proxy | E | đã làm | [#15](#15-proxy--e) |

Tài liệu đi kèm: [component-diagram.md](component-diagram.md) ·
[sequence-login.md](sequence-login.md) · [../PART_A_DESIGN.md](../PART_A_DESIGN.md) ·
[../PART_B_DESIGN.md](../PART_B_DESIGN.md) · [../PART_C_DESIGN.md](../PART_C_DESIGN.md) ·
[../design/practice-scoring.md](../design/practice-scoring.md) ·
[../PART_E_DESIGN.md](../PART_E_DESIGN.md)

> Quy ước đọc sơ đồ: `<<interface>>` là port trong `domain/` (hoặc
> `application/ports`), lớp không nhãn là lớp cụ thể. Mũi tên nét liền tam giác
> rỗng = kế thừa / cài đặt; nét liền mũi tên = phụ thuộc; kim cương = chứa.

---

## 1. Repository — A

**Vấn đề.** Use case cần đọc/ghi dữ liệu nhưng không được biết SQLAlchemy.
**Cách giải.** Một interface generic trong `domain/`, mỗi phương tiện lưu trữ là
một adapter. Test chạy bằng bản in-memory, production dùng bản SQLAlchemy, code
nghiệp vụ không đổi một dòng.

~~~mermaid
classDiagram
    class BaseRepository~T, ID~ {
        <<interface>>
        +find_by_id(entity_id: ID) T?
        +find_all() list~T~
        +save(entity: T) T
        +update(entity_id: ID, changes: dict) T
        +delete(entity_id: ID) None
    }

    class UserRepository {
        <<interface>>
        +find_by_email(email: Email) User?
        +exists_by_email(email: Email) bool
    }
    class LessonRepository {
        <<interface>>
        +find_by_owner(owner_id: UUID) list~Lesson~
        +search(query: LessonQuery) LessonPage
        +replace_sentences(lesson_id, sentences) Lesson
        +lock(lesson_id: UUID) Lesson?
    }
    class JobRepository {
        <<interface>>
        +claim(job_id, attempt) Job?
        +fail_pending(job_id, reason, kind) Job?
        +find_latest_id_for_lesson(lesson_id) UUID?
    }

    class SqlAlchemyUserRepository
    class SqlAlchemyLessonRepository
    class SqlAlchemyJobRepository
    class InMemoryUserRepository
    class InMemoryLessonRepository
    class InMemoryJobRepository

    class AuthenticateUser
    class ListLessons

    BaseRepository <|-- UserRepository
    BaseRepository <|-- LessonRepository
    BaseRepository <|-- JobRepository
    UserRepository <|.. SqlAlchemyUserRepository
    UserRepository <|.. InMemoryUserRepository
    LessonRepository <|.. SqlAlchemyLessonRepository
    LessonRepository <|.. InMemoryLessonRepository
    JobRepository <|.. SqlAlchemyJobRepository
    JobRepository <|.. InMemoryJobRepository

    AuthenticateUser --> UserRepository
    ListLessons --> LessonRepository
~~~

`ListLessons` là một trong bảy use case của `use_cases/manage_lessons.py`
(`ListLessons`, `ListPublicLessons`, `GetLesson`, `CreateLesson`, `UpdateLesson`,
`SetVisibility`, `DeleteLesson`); cả bảy cùng nhận `LessonRepository`.

Code: `app/domain/ports/repository.py`, `app/domain/repositories/*`,
`app/infrastructure/database/repositories/*`, `app/infrastructure/memory/*`.
Test hợp đồng dùng chung cho mọi adapter: `tests/test_repository_contract.py`.

---

## 2. Singleton — A

**Vấn đề.** `Settings`, engine DB và client Redis phải tạo đúng một lần mỗi tiến
trình, nhưng một biến global ở mức module thì test không dọn được.
**Cách giải.** `@lru_cache(maxsize=1)` trên hàm khởi tạo, và FastAPI lấy nó qua
`Depends`. Một instance duy nhất, nhưng test gọi `cache_clear()` là reset được —
đây là điểm khác biệt so với Singleton kiểu kinh điển.

~~~mermaid
classDiagram
    class get_settings {
        <<lru_cache(1)>>
        +() Settings
    }
    class get_engine {
        <<lru_cache(1)>>
        +() AsyncEngine
    }
    class get_session_factory {
        <<lru_cache(1)>>
        +() async_sessionmaker
    }
    class get_queue_client {
        <<lru_cache(1)>>
        +() Redis
    }

    class Settings {
        +database_url: str
        +redis_url: str
        +secret_key: str
        +access_token_expire_minutes: int
        +transcript_cache_ttl_seconds: int
        +cors_origin_list: list~str~
    }

    class container {
        <<composition root>>
        +get_media_source_factory(settings) MediaSourceFactory
    }
    class get_db {
        <<FastAPI dependency>>
        +() AsyncIterator~AsyncSession~
    }

    get_settings --> Settings : tạo 1 lần
    get_engine --> get_settings
    get_session_factory --> get_engine
    get_queue_client --> get_settings
    get_db --> get_session_factory
    container --> get_settings
~~~

Code: `app/infrastructure/config/settings.py`,
`app/infrastructure/database/session.py`,
`app/infrastructure/messaging/queue_client.py`, `app/container.py`.
Test: `tests/test_singleton.py`.

---

## 3. Decorator — A

**Vấn đề.** Cần thêm cache và đo thời gian quanh dịch vụ sẵn có mà không sửa
dịch vụ đó, và phải xếp chồng được theo thứ tự tùy ý.
**Cách giải.** `CachedTranscriber` cài **đúng interface** mà nó bọc, nên mọi
caller không phân biệt được. `TimedUseCase` là biến thể duck-typed (use case
không có interface chung) nên forward `execute` và `__getattr__`.

~~~mermaid
classDiagram
    class TranscriberPort {
        <<interface>>
        +fingerprint: str
        +transcribe(media, options) TranscriptionResult
    }

    class CachedTranscriber {
        -_inner: TranscriberPort
        -_cache: CachePort
        -_ttl: int
        +fingerprint: str
        +transcribe(media, options) TranscriptionResult
        -_key(media, options) str
        -_serialize / _deserialize
    }

    class WhisperTranscriber {
        faster-whisper
    }
    class FakeTranscriber

    class CachePort {
        <<interface>>
        +get(key) str?
        +set(key, value, ttl_seconds) None
        +delete(key) None
    }
    class RedisCache
    class InMemoryCache

    class TimedUseCase {
        -_inner: Any
        -_name: str
        +execute(*args, **kwargs) Any
        +__getattr__(item) Any
    }

    TranscriberPort <|.. CachedTranscriber
    TranscriberPort <|.. WhisperTranscriber
    TranscriberPort <|.. FakeTranscriber
    CachedTranscriber o-- TranscriberPort : bọc
    CachedTranscriber --> CachePort
    CachePort <|.. RedisCache
    CachePort <|.. InMemoryCache
    TimedUseCase o-- AuthenticateUser : bọc (duck typing)
~~~

Khóa cache băm **nội dung audio**, không băm tên file, và gộp cả
`fingerprint` của engine + ngôn ngữ + có/không timestamp — hai người upload
cùng tên `lesson1.mp3` không dùng chung kết quả.

Code: `app/infrastructure/ai/cached_transcriber.py`,
`app/infrastructure/ai/whisper_transcriber.py`,
`app/application/decorators/timed.py`.
Test: `tests/test_cached_transcriber.py`, `tests/test_timed_use_case.py`,
`tests/test_prune_transcript_cache.py`.

---

## 4. Factory — B

**Vấn đề.** Thêm nguồn media mới (YouTube, podcast) không được sửa code lõi.
**Cách giải.** Factory có **registry**: `register(kind, builder)` được gọi ở
composition root; `create(kind, ...)` chỉ tra bảng. Thêm nguồn = thêm một class
+ một dòng đăng ký, bản thân `MediaSourceFactory` không đổi (Open/Closed).

~~~mermaid
classDiagram
    class MediaSourceFactory {
        -_builders: dict~str, SourceBuilder~
        +register(kind: str, builder: SourceBuilder) None
        +create(kind: str, *args, **kwargs) MediaSource
        +is_registered(kind: str) bool
        +kinds() list~str~
    }

    class MediaSource {
        <<interface>>
        +get_media() MediaFile
        +get_metadata() MediaMetadata
    }

    class SourceType {
        <<enumeration>>
        LOCAL_FILE
        YOUTUBE
        PODCAST
    }

    class LocalFileSource
    class YouTubeSource
    class PodcastSource

    class container {
        <<composition root>>
        +get_media_source_factory(settings, downloader, caption_port) MediaSourceFactory
    }
    class UnsupportedSourceError

    MediaSourceFactory ..> MediaSource : tạo
    MediaSourceFactory ..> UnsupportedSourceError : kind lạ
    MediaSource <|.. LocalFileSource
    MediaSource <|.. YouTubeSource
    MediaSource <|.. PodcastSource
    container --> MediaSourceFactory : register(LOCAL_FILE, YOUTUBE, PODCAST)
    MediaSourceFactory ..> SourceType
~~~

Code: `app/application/factory.py`, đăng ký ở `app/container.py`.

---

## 5. Adapter — B

**Vấn đề.** Domain không được biết filesystem, `yt-dlp`, `httpx` hay FFmpeg.
**Cách giải.** Mỗi thư viện/giao thức bên ngoài được bọc trong một adapter cài
đặt port của domain hoặc application:
- `LocalFileSource`, `YouTubeSource`, `PodcastSource` cài `MediaSource`;
- `FFmpegAdapter` cài `AudioProcessorPort`;
- `YtDlpAdapter` cài `DownloaderPort` và `CaptionAdapter` cài `CaptionPort` (cả hai dùng chung `YtDlpSubprocessRunner` + `SafeEgressProxy`);
- `LocalMediaStorage` cài `MediaStoragePort`.

~~~mermaid
classDiagram
    class MediaSource {
        <<interface>>
        +get_media() MediaFile
        +get_metadata() MediaMetadata
    }
    class MediaFile {
        <<frozen dataclass>>
        +buffer: bytes
        +mime_type: str
        +filename: str
    }
    class MediaMetadata {
        <<frozen dataclass>>
        +duration_seconds: float
        +size_bytes: int
        +format: str
    }

    class LocalFileSource {
        -_file_path: Path?
        -_content: bytes?
        -_max_size_bytes: int
        -_verify_signature: bool
        +filename: str
        +get_media() MediaFile
        +get_metadata() MediaMetadata
        +compute_hash() str
    }
    class _BoundedBinaryReader {
        -_max_size_bytes: int
        +read(size) bytes
    }

    class YouTubeSource {
        -_video_id: str
        -_url: str
        +get_media() MediaFile
        +get_metadata() MediaMetadata
        +get_captions(language) CaptionTrack?
    }
    class PodcastSource {
        -_url: str
        -_episode_index: int
        +get_media() MediaFile
        +get_metadata() MediaMetadata
    }

    class DownloaderPort {
        <<interface>>
        +fetch_metadata(url) MediaMetadata
        +download_audio(url) MediaFile
    }
    class YtDlpAdapter {
        +fetch_metadata(url) MediaMetadata
        +download_audio(url) MediaFile
    }

    class CaptionPort {
        <<interface>>
        +fetch_captions(url, language) CaptionTrack?
    }
    class CaptionAdapter {
        +fetch_captions(url, language) CaptionTrack?
    }

    class SafeHttpFetcher {
        +head(url) HttpHeadResult
        +get_bytes(url, max_bytes) HttpBodyResult
        +probe_get(url, probe_bytes, max_bytes) HttpBodyResult
    }
    class SafeEgressProxy {
        +proxy_url: str
        +blocked_ssrf: bool
    }

    class AudioProcessorPort {
        <<interface>>
        +extract_and_normalize(media, target_sample_rate, target_channels, target_format, max_duration_seconds) ProcessedAudio
    }
    class ProcessedAudio {
        <<frozen dataclass>>
        +buffer: bytes
        +sample_rate: int
        +channels: int
        +format: str
        +duration_seconds: float
    }
    class FFmpegAdapter {
        ffprobe + ffmpeg → WAV 16 kHz mono
        +extract_and_normalize(...) ProcessedAudio
    }

    class MediaStoragePort {
        <<interface>>
        +save_stream(relative_path, chunks, max_size_bytes) int
        +delete(relative_path) None
    }
    class LocalMediaStorage {
        +save_stream(...) int
        +delete(relative_path) None
    }

    class MediaDomainErrors {
        MediaNotFoundError
        MediaTooLargeError
        MediaUnreadableError
        InvalidMediaError
        UnsupportedMediaFormatError
        MediaDownloadError
        CaptionUnavailableError
        AudioProcessingError
    }

    MediaSource <|.. LocalFileSource
    MediaSource <|.. YouTubeSource
    MediaSource <|.. PodcastSource
    MediaSource ..> MediaFile
    MediaSource ..> MediaMetadata
    LocalFileSource --> _BoundedBinaryReader : băm không nạp cả file
    LocalFileSource ..> MediaDomainErrors : map OSError → lỗi domain
    YouTubeSource --> DownloaderPort
    YouTubeSource --> CaptionPort
    DownloaderPort <|.. YtDlpAdapter
    CaptionPort <|.. CaptionAdapter
    YtDlpAdapter --> SafeEgressProxy : qua YtDlpSubprocessRunner
    CaptionAdapter --> SafeEgressProxy : qua YtDlpSubprocessRunner
    PodcastSource --> SafeHttpFetcher
    SafeHttpFetcher --> SafeEgressProxy
    AudioProcessorPort <|.. FFmpegAdapter
    AudioProcessorPort ..> ProcessedAudio
    AudioProcessorPort ..> MediaFile
    MediaStoragePort <|.. LocalMediaStorage
~~~

`MediaDomainErrors` trong sơ đồ là **nhóm** các lớp lỗi ở
`app/domain/exceptions/ingestion.py`, không phải một class.

Điểm then chốt của Adapter ở đây: **mọi lỗi của thư viện ngoài được dịch sang lỗi
domain**. `FileNotFoundError` → `MediaNotFoundError`, `OSError` khác →
`MediaUnreadableError`. Nhờ vậy use case không bắt `OSError` bao giờ.

`FFmpegAdapter` làm cùng việc đó cho tiến trình con: không tìm thấy binary, quá
thời gian, FFmpeg trả mã lỗi đều thành `AudioProcessingError` (502), hết slot
chờ thành `AudioProcessorBusyError` (503), media dài quá giới hạn thành
`MediaDurationExceededError` (400). Tương tự, `YtDlpAdapter`, `CaptionAdapter`
và `PodcastSource` chuyển lỗi mạng/rate-limit thành `MediaDownloadError` /
`CaptionUnavailableError` (502) và lỗi vi phạm SSRF hoặc media không tồn tại
thành `InvalidMediaError` (400).

Code: `app/infrastructure/adapters/sources/local_file_source.py`,
`app/infrastructure/adapters/sources/youtube_source.py`,
`app/infrastructure/adapters/sources/podcast_source.py`,
`app/infrastructure/adapters/ffmpeg_adapter.py`,
`app/infrastructure/adapters/ytdlp_adapter.py`,
`app/infrastructure/adapters/caption_adapter.py`,
`app/infrastructure/adapters/ssrf_guard.py`,
`app/infrastructure/adapters/_safe_http.py`,
`app/infrastructure/storage/local_media_storage.py`,
`app/domain/ports/{media_source,audio_processor,downloader,caption}.py`,
`app/application/ports/media_storage.py`.
Test: `tests/unit/ingestion/*`.

---

## 6. Template Method — B

**Trạng thái: đã có trong code và có test** (`MediaIngestionTemplate`,
`StandardMediaIngestion`). Đã nối vào đường chạy thật từ PR #76: `main()` của worker gọi
`choose_preparer`, truyền `get_media_ingestion(...)` của `container.py` vào
`IngestionMediaPreparer`. Chỉ khi `WORKER_DEMO_MODE=true` thì `main()` truyền
`FakeMediaPreparer` và `build_worker` chạy cặp giả (`FakeMediaPreparer` +
`FakeTranscriber`).

**Vấn đề.** Mọi nguồn media đều phải validate, lấy dữ liệu rồi chuẩn hóa audio,
và thứ tự đó không được phép khác nhau giữa các nguồn.
**Cách giải.** Lớp cơ sở giữ **khung thuật toán** (`ingest()` là template
method); lớp con chỉ cài bước `fetch()` của mình. Khác bản thiết kế ban đầu ở
một điểm: khung **nhận** `MediaSource` làm tham số thay vì mỗi nguồn kế thừa
khung, nên Factory (#4) chọn nguồn còn Template Method giữ thứ tự, hai thứ không
dính vào nhau.

~~~mermaid
classDiagram
    class MediaIngestionTemplate {
        <<abstract>>
        -_audio_processor: AudioProcessorPort
        -_allowed_formats: frozenset~str~
        -_max_size_bytes: int
        -_max_duration_seconds: float
        +ingest(source: MediaSource) IngestedMedia
        +validate(source) MediaMetadata
        +fetch(source)* MediaFile
        +extract_audio(media) ProcessedAudio
        -_validate_size(size_bytes) None
        -_validate_duration(duration_seconds, allow_zero) None
    }

    class StandardMediaIngestion {
        +fetch(source) MediaFile
    }

    class IngestedMedia {
        <<frozen dataclass>>
        +media: MediaFile
        +source_format: str
        +source_size_bytes: int
        +processed_audio: ProcessedAudio
        +content_hash: str
        +duration_seconds: float
    }

    class MediaSource {
        <<interface>>
        +get_media() MediaFile
        +get_metadata() MediaMetadata
    }
    class AudioProcessorPort {
        <<interface>>
        +extract_and_normalize(media, ...) ProcessedAudio
    }
    class FFmpegAdapter

    class IngestionMediaPreparer {
        <<adapter của C>>
        +prepare(lesson) PreparedMedia
    }

    MediaIngestionTemplate <|-- StandardMediaIngestion
    MediaIngestionTemplate ..> MediaSource : validate, fetch
    MediaIngestionTemplate --> AudioProcessorPort : dùng ở extract_audio
    MediaIngestionTemplate ..> IngestedMedia : trả về
    AudioProcessorPort <|.. FFmpegAdapter
    IngestionMediaPreparer --> MediaIngestionTemplate : ingest(source)
~~~

`ingest()` chạy theo thứ tự cố định: `validate()` (định dạng, kích thước, thời
lượng khai báo) → `fetch()` → kiểm lại kích thước thật → băm nội dung
(`compute_media_sha256`) → `extract_audio()` → kiểm thời lượng thật của audio đã
chuẩn hóa. Lớp con **không** override `ingest()`: đó là điều phân biệt Template
Method với kế thừa thông thường. `StandardMediaIngestion.fetch()` chỉ gọi
`source.get_media()`; nguồn cần lấy dữ liệu theo cách khác (ví dụ thử caption
trước) sẽ là một lớp con khác của khung.

Code: `app/domain/services/ingestion_template.py`, dựng ở `app/container.py`
(`get_media_ingestion`), nối với pipeline của C qua
`app/infrastructure/media/ingestion_media_preparer.py`.
Test: `tests/unit/ingestion/test_template_method.py`,
`tests/test_ingestion_media_preparer.py`.

---

## 7. Command — C

**Vấn đề.** API phải trả `202 + job_id` ngay, việc nặng làm sau ở tiến trình
khác.
**Cách giải.** Đóng gói yêu cầu thành một **đối tượng dữ liệu bất biến** đi qua
hàng đợi. Command chỉ chứa dữ liệu; "làm thế nào" nằm ở handler, "khi nào được
chuyển trạng thái" nằm ở `Job`.

~~~mermaid
classDiagram
    class ProcessMediaCommand {
        <<frozen dataclass>>
        +job_id: UUID
        +attempt: int
        +for_job(job: Job) ProcessMediaCommand
        -__post_init__() None
    }

    class CommandQueue {
        <<interface>>
        +publish(command) None
        +put_back(command) None
        +receive(timeout_seconds) ProcessMediaCommand?
    }
    class RedisCommandQueue {
        Lua + BLMOVE
    }
    class FakeCommandQueue

    class SubmitMediaJob {
        +execute(...) Job
    }
    class RetryMediaJob {
        +execute(job_id, requested_by) Job
    }
    class SweepJobs {
        +execute() None
    }
    class JobProgressStore {
        <<interface>>
        +save(job_id, progress) None
        +load(job_id) JobProgress?
        +next_seq(job_id) int?
    }
    class WorkerLoop {
        +run_once() bool
        +run(stop: Event) None
        -_put_back(command) bool
    }
    class CommandHandler {
        <<Protocol>>
        +handle(command) Job?
    }
    class ProcessMediaHandler {
        +handle(command) Job?
    }
    class JobTransactions {
        <<interface>>
        +begin() AsyncContextManager~JobStore~
    }
    class SqlAlchemyJobTransactions
    class MediaPreparer {
        <<interface>>
        +prepare(lesson) PreparedMedia
    }
    class TranscriberPort {
        <<interface>>
    }

    SubmitMediaJob ..> ProcessMediaCommand : tạo
    SubmitMediaJob --> CommandQueue : publish
    RetryMediaJob ..> ProcessMediaCommand : tạo, attempt mới
    RetryMediaJob --> CommandQueue : publish
    SweepJobs --> CommandQueue : gửi lại
    SweepJobs --> JobProgressStore : job còn sống?
    ProcessMediaHandler --> JobProgressStore : báo tiến độ
    CommandQueue <|.. RedisCommandQueue
    CommandQueue <|.. FakeCommandQueue
    WorkerLoop --> CommandQueue : receive
    WorkerLoop --> CommandHandler
    CommandHandler <|.. ProcessMediaHandler
    ProcessMediaHandler ..> ProcessMediaCommand : đọc
    ProcessMediaHandler --> JobTransactions : mỗi lần đổi trạng thái một giao dịch
    JobTransactions <|.. SqlAlchemyJobTransactions
    ProcessMediaHandler --> MediaPreparer
    ProcessMediaHandler --> TranscriberPort
~~~

Command mang `attempt` chứ không mang cả `Job`: tới lúc worker nhận được,
`Job` có thể đã đổi, nên worker tự đọc trạng thái mới và dùng `attempt` để bỏ
những phiếu còn sót của lượt trước.

Handler **không** bọc cả command trong một giao dịch: chuẩn bị media và phiên âm
có thể mất vài phút, và khóa dòng của `claim` sẽ chặn hủy/retry suốt thời gian
đó. Nên `JobTransactions.begin()` mở một giao dịch ngắn cho mỗi lần đổi trạng
thái, việc chậm chạy giữa các giao dịch.

Code: `app/application/commands/process_media.py`,
`app/application/handlers/process_media_handler.py`,
`app/application/ports/command_queue.py`,
`app/application/ports/job_transactions.py`,
`app/infrastructure/database/job_transactions.py`,
`app/infrastructure/messaging/redis_command_queue.py`, `app/worker/loop.py`,
`app/worker/__main__.py` (`build_worker`),
`app/application/use_cases/retry_media_job.py`,
`app/application/use_cases/sweep_jobs.py`,
`app/application/ports/job_progress.py`.

Hủy không đi qua hàng đợi: `CancelMediaJob` gọi `job.cancel()`, worker thấy cờ ở
điểm kiểm tra kế tiếp, hoặc trong lúc phiên âm (xem cờ 2 giây một lần rồi dừng).

---

## 8. State (Job) — C

**Vấn đề.** Vòng đời job có 7 trạng thái và 7 hành động; viết bằng `if status ==`
sẽ phình ra và không ai chứng minh được là đã phủ hết.
**Cách giải.** Mỗi trạng thái là một class, `Job` **giao** hành động cho đối
tượng trạng thái hiện tại. Hành động sai luật ném `InvalidJobTransitionError` và
**giữ nguyên job**. Sơ đồ trạng thái tương ứng nằm ở `../PART_C_DESIGN.md`.

~~~mermaid
classDiagram
    class Job {
        +id: UUID
        +lesson_id: UUID
        +status: JobStatus
        +attempt: int
        +max_attempts: int
        +error: str?
        +error_kind: JobErrorKind?
        +cancel_requested: bool
        +version: int
        +start() None
        +advance(target) None
        +complete() None
        +fail(reason, kind) None
        +retry() None
        +cancel() None
        +confirm_cancel() None
    }

    class JobState {
        <<abstract>>
        +start(job)
        +advance(job, target)
        +complete(job)
        +fail(job, reason, kind)
        +retry(job)
        +cancel(job)
        +confirm_cancel(job)
        -_illegal(action, why) InvalidJobTransitionError
    }

    class _ActiveState {
        <<abstract>>
        +fail(job, reason, kind)
    }
    class _RunningState {
        <<abstract>>
        +advance(job, target)
        +cancel(job)
        +confirm_cancel(job)
    }

    class PendingState
    class DownloadingState
    class TranscribingState
    class SegmentingState
    class DoneState
    class FailedState
    class CancelledState

    class JobStatus {
        <<enumeration>>
        PENDING
        DOWNLOADING
        TRANSCRIBING
        SEGMENTING
        DONE
        FAILED
        CANCELLED
    }
    class JobErrorKind {
        <<enumeration>>
        TRANSIENT
        PERMANENT
    }

    JobState <|-- _ActiveState
    _ActiveState <|-- PendingState
    _ActiveState <|-- _RunningState
    _RunningState <|-- DownloadingState
    _RunningState <|-- TranscribingState
    _RunningState <|-- SegmentingState
    JobState <|-- DoneState
    JobState <|-- FailedState
    JobState <|-- CancelledState

    Job o-- JobState : uỷ quyền hành động
    Job ..> JobStatus : lưu/truyền
    Job ..> JobErrorKind
~~~

Phân vai của hai enum và các class: **enum để lưu và truyền** (DB, SSE), **class
để quyết định luật**. `FailedState.retry()` chỉ hợp lệ khi
`error_kind = TRANSIENT` và `attempt < max_attempts`.

Code: `app/domain/entities/job.py`, `app/domain/entities/job_states.py`.
Test: `tests/test_job_state.py` (ma trận trạng thái × hành động),
`tests/test_job_invariants.py`.

---

## 9. Chain of Responsibility — C

**Trạng thái: thiết kế, chưa có trong code** (đợt 4 `feature/m3-processing-pipeline`).

**Vấn đề.** Transcript thô phải đi qua nhiều bước làm sạch/tách câu/ghép
timestamp, và bước nào áp dụng được thì tự quyết định.
**Cách giải.** Mỗi bước là một handler nhận `PipelineContext`, tự quyết định xử
lý hay bỏ qua, rồi gọi handler kế tiếp.

~~~mermaid
classDiagram
    class PipelineContext {
        +transcript: TranscriptionResult
        +words: list~TimedWord~
        +sentences: list~Sentence~
        +warnings: list~str~
    }

    class PipelineHandler {
        <<abstract>>
        -_next: PipelineHandler?
        +set_next(handler) PipelineHandler
        +handle(ctx) PipelineContext
        #_applies(ctx)* bool
        #_process(ctx)* None
    }

    class CleanTextHandler
    class DropMusicTagsHandler
    class SplitSentencesHandler
    class MergeShortOrSplitLongHandler
    class AlignTimestampsHandler
    class ValidateTimestampsHandler

    PipelineHandler <|-- CleanTextHandler
    PipelineHandler <|-- DropMusicTagsHandler
    PipelineHandler <|-- SplitSentencesHandler
    PipelineHandler <|-- MergeShortOrSplitLongHandler
    PipelineHandler <|-- AlignTimestampsHandler
    PipelineHandler <|-- ValidateTimestampsHandler
    PipelineHandler o-- PipelineHandler : _next
    PipelineHandler ..> PipelineContext
~~~

Chuỗi đã chốt:
`CleanText → DropMusicTags → SplitSentences → MergeShortOrSplitLong → AlignTimestamps → ValidateTimestamps`.
Ví dụ dùng khi vấn đáp: `MergeShortOrSplitLong` **tự bỏ qua** khi transcript
không có mốc thời gian từng từ, mỗi segment giữ nguyên làm một câu rồi chuyển
tiếp — chính quyền tự quyết định này là CoR, còn thứ tự cố định là Pipeline.

---

## 10. Strategy — D

**Vấn đề.** Phải đổi được thuật toán chấm lúc chạy (`exact_match`,
`levenshtein`, `wer`, `word_by_word`, sắp có `cer`) mà không có chuỗi `if/else`.
**Cách giải.** Một port `ScoringStrategy`, mỗi thuật toán một class, và một
registry tự khám phá package qua class-decorator `@scoring_strategy("tên")`.

~~~mermaid
classDiagram
    class ScoringStrategy {
        <<interface>>
        +calculate(reference: str, hypothesis: str) ScoringResult
    }
    class ScoringResult {
        <<frozen dataclass>>
        +score: float
        +details: dict~str, float~
    }

    class ExactMatchScoring
    class LevenshteinScoring
    class WerScoring
    class WordByWordScoring
    class CerScoring {
        <<tuần 10 — demo Open/Closed>>
    }

    class ScoringStrategyRegistry {
        -_strategies: dict~str, type~
        -_discovered: bool
        +register(name, impl) None
        +create(name) ScoringStrategy
        +available() list~str~
        -_ensure_discovered() None
    }
    class scoring_strategy {
        <<class decorator>>
        +(name) Callable
    }
    class UnknownScoringStrategyError

    class SubmitAttempt {
        <<use case>>
    }

    ScoringStrategy <|.. ExactMatchScoring
    ScoringStrategy <|.. LevenshteinScoring
    ScoringStrategy <|.. WerScoring
    ScoringStrategy <|.. WordByWordScoring
    ScoringStrategy <|.. CerScoring
    ScoringStrategy ..> ScoringResult
    scoring_strategy ..> ScoringStrategyRegistry : register
    ScoringStrategyRegistry ..> ScoringStrategy : create
    ScoringStrategyRegistry ..> UnknownScoringStrategyError
    SubmitAttempt --> ScoringStrategyRegistry : create(strategy_name)
~~~

Thêm thuật toán mới = thêm **một file** có `@scoring_strategy("cer")`; registry
tự quét, không sửa dòng nào trong code cũ. Đây là bằng chứng Open/Closed cho
kịch bản demo tuần 10.

Code: `app/domain/ports/scoring_strategy.py`,
`app/domain/services/scoring/*`. Test: `tests/scoring/`.

---

## 11. Facade — D

**Vấn đề.** Một lần "nộp câu" phải: kiểm quyền session → lấy câu chuẩn →
chuẩn hóa → chấm → căn hàng từng từ → dựng feedback → lưu. Controller không nên
biết bảy bước đó.
**Cách giải.** Facade phơi ra một phương thức cho mỗi thao tác người dùng và điều
phối các use case bên dưới.

~~~mermaid
classDiagram
    class PracticeFacade {
        +start(...) SessionDTO
        +submit(...) AttemptResultDTO
        +submit_for_lesson(...) AttemptResultDTO
        +list_lesson_attempts(...) list~AttemptDTO~
        +skip(...) AttemptResultDTO
        +hint(...) HintDTO
        +finish(...) SessionSummaryDTO
    }
    class LessonFacade {
        +get_result(user_id, session_id) SessionResultDTO
    }

    class StartSession
    class SubmitAttempt
    class SkipSentence
    class GetHint
    class FinishSession
    class GetSessionResult
    class ListLessonAttempts

    class TextNormalizer
    class WordAligner
    class FeedbackReportBuilder
    class SentenceReader {
        <<interface>>
    }
    class PracticeSessionRepository {
        <<interface>>
    }
    class AttemptRepository {
        <<interface>>
    }

    class practice_endpoints {
        <<FastAPI>>
    }

    practice_endpoints --> PracticeFacade
    practice_endpoints --> LessonFacade
    PracticeFacade --> StartSession
    PracticeFacade --> SubmitAttempt
    PracticeFacade --> SkipSentence
    PracticeFacade --> GetHint
    PracticeFacade --> FinishSession
    PracticeFacade --> ListLessonAttempts
    LessonFacade --> GetSessionResult
    SubmitAttempt --> TextNormalizer
    SubmitAttempt --> WordAligner
    SubmitAttempt --> FeedbackReportBuilder
    SubmitAttempt --> SentenceReader
    SubmitAttempt --> AttemptRepository
    StartSession --> PracticeSessionRepository
~~~

Facade **không chứa logic nghiệp vụ**: nó chỉ gom lời gọi. Logic vẫn nằm trong
use case và domain service, nên vẫn test được từng phần riêng.

Code: `app/application/facades/practice_facade.py`,
`app/application/facades/lesson_facade.py`,
`app/application/use_cases/practice/*`.

---

## 12. Builder — D

**Vấn đề.** `FeedbackReport` có nhiều thành phần tùy chọn (diff từng từ, điểm,
gợi ý) và cần kiểm tra ràng buộc **trước khi** tạo đối tượng bất biến.
**Cách giải.** Dựng từng phần bằng method nối chuỗi trả `Self`, `build()` mới
kiểm tra và trả về value object frozen.

~~~mermaid
classDiagram
    class FeedbackReportBuilder {
        -_word_diff: tuple~WordDiffItem~?
        -_score: float?
        -_hints: tuple~Hint~
        +with_word_diff(diff) Self
        +with_score(score) Self
        +with_hints(hints) Self
        +reset() Self
        +build() FeedbackReport
    }
    class FeedbackReport {
        <<frozen value object>>
        +word_diff: tuple~WordDiffItem~
        +score: float
        +hints: tuple~Hint~
    }
    class WordDiffItem {
        <<frozen>>
        +status: correct|wrong|missing|extra
        +expected: str?
        +actual: str?
    }
    class Hint {
        <<frozen>>
        +level: int
        +text: str
    }
    class StatsFilterBuilder {
        +for_user(user_id) Self
        +between(date_from, date_to) Self
        +for_lesson(lesson_id) Self
        +error_type(op) Self
        +limit(value) Self
        +reset() Self
        +build() StatsFilter
    }
    class StatsFilter {
        <<frozen value object>>
    }

    FeedbackReportBuilder ..> FeedbackReport : build()
    FeedbackReport o-- WordDiffItem
    FeedbackReport o-- Hint
    StatsFilterBuilder ..> StatsFilter : build()
~~~

Code: `app/domain/services/feedback_report_builder.py`,
`app/domain/value_objects/feedback_report.py`, `word_diff.py`, `hint.py`;
`app/domain/services/stats_filter_builder.py`, `app/domain/value_objects/stats.py`.
Test: `tests/practice/`, `tests/stats/test_stats_filter_builder.py`.

---

## 13. Observer — E

**Vấn đề.** Nhiều chỗ trong UI (thanh tiến độ, tracker toàn cục, toast) cần biết
job đang chạy đến đâu, nhưng mỗi chỗ **không** được mở một kết nối SSE riêng.
**Cách giải.** Một `JobProgressSubject` giữ danh sách observer theo `jobId`, mở
đúng một kết nối cho mỗi job qua một transport đổi được, và phát lại event cho
mọi observer. Transport thật là SSE, transport mock cho chế độ demo không backend.

~~~mermaid
classDiagram
    class IJobSubject {
        <<interface>>
        +subscribe(jobId, observer) UnsubscribeFn
        +unsubscribe(jobId, observer) void
        +startTracking(jobId, meta?) void
        +stopTracking(jobId) void
        +cancelJob(jobId) void
        +evictJob(jobId) void
        +dismissTerminalJob(jobId) void
        +reset() void
        +getSnapshot(jobId) JobProgressEvent?
        +getAllSnapshots() JobProgressEvent[]
    }
    class IJobObserver {
        <<interface>>
        +onProgress(event: JobProgressEvent) void
        +onCompleted(event)? void
        +onError(jobId, error, event?)? void
        +onEvicted(jobId)? void
    }
    class JobProgressSubject {
        -observersByJob: Map~string, Set~IJobObserver~~
        -snapshots: Map~string, JobProgressEvent~
        -activeStreams: Map~string, DisconnectFn~
        +subscribe(...)
        +startTracking(...)
    }
    class IJobStreamTransport {
        <<interface>>
        +connect(jobId, callbacks, options?) DisconnectFn
    }
    class SseJobTransport {
        EventSource /jobs/:id/events
    }
    class MockJobTransport {
        tiến độ giả lập cho demo
    }
    class JobProgressEvent {
        +jobId: string
        +status: JobStatus
        +progress: number
        +seq: number
        +version: number
        +updatedAt: string
    }

    class useJobProgress {
        <<React hook>>
    }
    class GlobalJobTracker {
        <<component>>
    }
    class jobStore {
        <<Zustand>>
    }

    IJobSubject <|.. JobProgressSubject
    JobProgressSubject o-- IJobObserver : *
    JobProgressSubject --> IJobStreamTransport
    IJobStreamTransport <|.. SseJobTransport
    IJobStreamTransport <|.. MockJobTransport
    JobProgressSubject ..> JobProgressEvent
    IJobObserver <|.. useJobProgress
    IJobObserver <|.. GlobalJobTracker
    JobProgressSubject --> jobStore : cập nhật
~~~

**Luật thứ tự event** (chốt với C): so sánh cặp `(version, seq)`; event có cặp
lớn hơn thì áp dụng toàn bộ, nhỏ hơn thì bỏ cả event. `updatedAt` chỉ để hiển
thị, vì hai thay đổi trong cùng một tick đồng hồ Windows (~15,6 ms) có thể trùng
nhau.

Code: `frontend/src/patterns/observer/*`, `frontend/src/hooks/useJobProgress.ts`.
Test: `frontend/src/patterns/observer/__tests__/`.

---

## 14. State (Player) — E

**Vấn đề.** Player luyện tập có 5 pha, và mỗi pha cho phép một tập nút khác
nhau. Viết bằng cờ boolean (`isPlaying`, `hasSubmitted`...) thì tổ hợp trạng thái
bùng nổ và UI dễ hiện nút không hợp lệ.
**Cách giải.** Mỗi pha là một class **stateless** vừa quyết định chuyển trạng
thái vừa trả về **ma trận quyền UI** (`PlayerUiPermissions`) của pha đó.
`PlayerContext` giữ dữ liệu và uỷ quyền hành động cho state hiện tại.

~~~mermaid
classDiagram
    class IPlayerState {
        <<interface>>
        +name: PlayerStateName
        +className: string
        +getUiPermissions(ctx) PlayerUiPermissions
        +play(ctx) void
        +pause(ctx) void
        +replay(ctx) void
        +onAudioEnded(ctx) void
        +typeInput(ctx, value) void
        +submitAnswer(ctx, result) void
        +skipSentence(ctx, result) void
        +prevSentence(ctx) void
        +nextSentence(ctx) void
        +retrySentence(ctx) void
        +jumpToSentence(ctx, index) void
        +restartLesson(ctx) void
    }

    class IPlayerStateContext {
        <<interface>>
        +transitionTo(nextState) void
        +getCurrentIndex() number
        +getCurrentInput() string
        +getHintsUsedForCurrent() number
        +hasPreviousSentence() bool
        +hasNextSentence() bool
        +recordSentenceResult(result) void
        +advanceSentenceIndex() void
        +resetLessonProgress() void
    }

    class PlayerContext {
        -state: IPlayerState
        -sentences: PracticeSentence[]
        -currentIndex: number
        -resultsByIndex: Record
        -hintsByIndex: Record
        +getSnapshot() PlayerSnapshot
    }

    class BasePlayerState {
        <<abstract>>
        bỏ qua mọi hành động không hợp lệ
    }
    class IdleState
    class PlayingSentenceState
    class WaitingInputState
    class ReviewingState
    class FinishedState

    class PlayerUiPermissions {
        +canPlay / canPause / canReplay
        +canTypeInput / canSubmit / canUseHint
        +canSkip / canPrevSentence / canNextSentence
        +canRetrySentence / canRestartLesson
        +showFeedbackDiff / showLessonSummary
    }

    class usePlayerStateMachine {
        <<React hook>>
    }

    IPlayerState <|.. BasePlayerState
    BasePlayerState <|-- IdleState
    BasePlayerState <|-- PlayingSentenceState
    BasePlayerState <|-- WaitingInputState
    BasePlayerState <|-- ReviewingState
    BasePlayerState <|-- FinishedState
    IPlayerStateContext <|.. PlayerContext
    PlayerContext o-- IPlayerState : state hiện tại
    IPlayerState ..> PlayerUiPermissions
    usePlayerStateMachine --> PlayerContext
~~~

Sơ đồ trạng thái tương ứng:

~~~mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> PlayingSentence : play (đã nạp câu)
    PlayingSentence --> WaitingInput : onAudioEnded
    PlayingSentence --> PlayingSentence : replay
    WaitingInput --> PlayingSentence : replay
    WaitingInput --> Reviewing : submitAnswer / skipSentence
    Reviewing --> PlayingSentence : nextSentence / prevSentence / retrySentence
    Reviewing --> Finished : nextSentence ở câu cuối
    Finished --> Idle : restartLesson
    Finished --> Reviewing : jumpToSentence
~~~

`MAX_HINTS_PER_SENTENCE = 3` khớp ba mức gợi ý của D.

Code: `frontend/src/patterns/state/*`,
`frontend/src/hooks/usePlayerStateMachine.ts`.
Test: `frontend/src/patterns/state/__tests__/PlayerStateMachine.test.ts`.

---

## 15. Proxy — E

**Vấn đề.** Nếu mỗi component tự `fetch` thì việc gắn JWT, refresh khi 401,
cache GET, retry và báo lỗi bị lặp ở hàng chục chỗ.
**Cách giải.** Một proxy cài **đúng interface** của http client thật
(`IApiClient`) và đứng trước nó. Caller gọi `apiClient.get(...)` như gọi client
thật; proxy thêm việc kiểm soát truy cập, cache và phát lại request.

~~~mermaid
classDiagram
    class IApiClient {
        <<interface>>
        +get~T~(path, config?) Promise~T~
        +post~T~(path, body?, config?) Promise~T~
        +put~T~(path, body?, config?) Promise~T~
        +patch~T~(path, body?, config?) Promise~T~
        +delete~T~(path, config?) Promise~T~
    }

    class ApiClientProxy {
        -realClient: IApiClient
        -mockClient: IApiClient
        -cache: Map~string, CacheEntry~
        -refreshPromise: Promise~string~?
        +invalidateCache(prefix?) void
        +refreshAccessToken(...) Promise
        -resolveTarget() IApiClient
        -attachAuthHeader(config?) AuthAttachment
        -handleUnauthorized() Promise~string~
        -executeWithRetry~T~(op, retries, delay) Promise~T~
        -readCache / writeCache
        -reportError(error, config?) void
    }

    class RealHttpClient {
        fetch + AbortSignal + timeout
    }
    class MockHttpClient {
        dữ liệu giả, không cần backend
    }

    class ProxyAuthBridge {
        <<interface>>
        +getAccessToken() string?
        +getRefreshToken() string?
        +updateTokens(tokens) void
        +clearSession() void
    }
    class ProxyNotifier {
        <<interface>>
        +notifyError(error: ApiError) void
    }
    class RequestConfig {
        +skipAuth?: bool
        +silentError?: bool
        +cacheTtlMs?: number
        +retries?: number
        +signal?: AbortSignal
    }
    class ApiError

    class authService
    class lessonService
    class jobService
    class practiceService
    class statsService
    class adminService

    IApiClient <|.. ApiClientProxy
    IApiClient <|.. RealHttpClient
    IApiClient <|.. MockHttpClient
    ApiClientProxy o-- RealHttpClient : uỷ quyền
    ApiClientProxy o-- MockHttpClient : uỷ quyền (chế độ mock)
    ApiClientProxy --> ProxyAuthBridge
    ApiClientProxy --> ProxyNotifier
    ApiClientProxy ..> RequestConfig
    ApiClientProxy ..> ApiError
    authService --> ApiClientProxy
    lessonService --> ApiClientProxy
    jobService --> ApiClientProxy
    practiceService --> ApiClientProxy
    statsService --> ApiClientProxy
    adminService --> ApiClientProxy
~~~

Cùng một interface nên **đổi `real` sang `mock` bằng một biến môi trường**
(`VITE_API_MODE`) mà không component nào biết — hữu ích khi demo hoặc khi
backend chưa sẵn sàng. Bản Docker vẫn mặc định `mock` để giữ trải nghiệm demo
trong khi luồng media/upload chưa nối đầy đủ. Luồng refresh token xem
[sequence-login.md](sequence-login.md) mục 3.

Code: `frontend/src/patterns/proxy/*`.
Test: `frontend/src/patterns/proxy/__tests__/`.

---

## Tổng kết để trả lời "vì sao dùng pattern này ở đây?"

| Mục tiêu kiến trúc (mục 1.2 của PLAN) | Pattern chứng minh |
|---|---|
| **Extensibility** (Open/Closed) | Factory (#4), Template Method (#6), Chain of Responsibility (#9), Strategy (#10) |
| **Asynchronous / non-blocking** | Command (#7), State-Job (#8), Observer (#13) |
| **Decoupling** | Repository (#1), Adapter (#5), Proxy (#15) |
| **Quản lý tài nguyên / hiệu năng** | Singleton (#2), Decorator (#3) |
| **Dễ đọc, dễ bảo trì** | Facade (#11), Builder (#12), State-Player (#14) |
