# Thiết kế phần B — M2 Media Ingestion

Tài liệu thiết kế phần **B** theo mục 8.3 của `PLAN_Dictation_App.md`: ba pattern
**Factory, Adapter, Template Method**, kèm lớp bảo vệ SSRF/egress và luồng upload
file nội bộ. Sơ đồ lớp nằm ở
[diagrams/class-diagrams-patterns.md](diagrams/class-diagrams-patterns.md) mục
#4, #5, #6.

**Trạng thái code trong repo (đối chiếu trực tiếp với mã nguồn)**

| Thành phần | Trạng thái |
|---|---|
| Factory (`MediaSourceFactory`) | **đã làm**, đăng ký cả 3 nguồn `LOCAL_FILE`, `YOUTUBE`, `PODCAST` trong `app/container.py` |
| Adapter nguồn file (`LocalFileSource`) | **đã làm** — validate tên file, magic bytes, giới hạn kích thước, băm SHA-256 |
| Adapter xử lý audio (`FFmpegAdapter`) | **đã làm** — `ffprobe` + `ffmpeg`, chuẩn hóa WAV 16 kHz mono, giới hạn đồng thời qua semaphore |
| Adapter YouTube & phụ đề (`YouTubeSource`, `YtDlpAdapter`, `CaptionAdapter`) | **đã làm** — tách runner `YtDlpSubprocessRunner`, bọc `SafeEgressProxy`, fallback manual → auto-caption |
| Adapter Podcast (`PodcastSource`, `SafeHttpFetcher`) | **đã làm** (PR #71) — hỗ trợ RSS/Atom (`defusedxml`) và URL audio trực tiếp, chống gzip bomb |
| Upload & lưu trữ file (`UploadLesson`, `LocalMediaStorage`, `POST /lessons/upload`) | **đã làm** — ghi nguyên tử (atomic `.tmp` → `os.replace`), rollback file khi lỗi DB, dọn file khi xóa bài |
| Bảo vệ SSRF & đường dẫn (`SafeEgressProxy`, `media_source_guard.py`) | **đã làm** — IP-pinned egress proxy cho `yt-dlp` và `httpx`, chặn URL nội bộ & path traversal |
| Template Method (`MediaIngestionTemplate`, `StandardMediaIngestion`, `YouTubeMediaIngestion`) | **đã làm** — đã nối vào worker qua `choose_preparer` trong `app/worker/__main__.py` và `IngestionMediaPreparer` |

Phần nào còn bỏ ngỏ giữa các module (ví dụ frontend gọi `POST /lessons/upload`
ở Real mode) được ghi rõ ở mục 4 và mục 5.

---

## 0. Phạm vi và bản đồ file của B

| Nhóm | File | Lớp / hàm chính |
|---|---|---|
| Domain ports | `app/domain/ports/media_source.py` | `MediaSource`, `MediaFile`, `MediaMetadata`, `ALLOWED_MEDIA_MIME_TYPES`, `ALLOWED_MEDIA_FORMATS` |
| | `app/domain/ports/audio_processor.py` | `AudioProcessorPort`, `ProcessedAudio` |
| | `app/domain/ports/downloader.py` | `DownloaderPort` (`fetch_metadata`, `download_audio`) |
| | `app/domain/ports/caption.py` | `CaptionPort` (`fetch_captions`), `CaptionTrack`, `CaptionSegment`, `normalize_caption_language` |
| Application ports | `app/application/ports/media_storage.py` | `MediaStoragePort` (`save_stream`, `delete`) |
| Factory | `app/application/factory.py` | `MediaSourceFactory` (`register`, `create`, `is_registered`, `kinds`) |
| Template Method | `app/domain/services/ingestion_template.py` | `MediaIngestionTemplate`, `StandardMediaIngestion`, `IngestedMedia` |
| Domain services | `app/domain/services/media_validation.py` | `validate_media_filename`, `extract_media_format`, `has_valid_magic_bytes`, `validate_media_magic_bytes` |
| | `app/domain/services/media_hash.py` | `compute_media_sha256` |
| | `app/domain/services/media_source_guard.py` | `validate_remote_media_url`, `is_public_address`, `owner_media_prefix`, `issue_local_media_path`, `validate_owned_media_path` |
| Value object & lỗi | `app/domain/value_objects/source_type.py` | `SourceType` (`LOCAL_FILE`, `YOUTUBE`, `PODCAST`) |
| | `app/domain/exceptions/ingestion.py` | 13 lớp lỗi kế thừa `IngestionError` / `InvalidMediaError` |
| Use case & API | `app/application/use_cases/upload_lesson.py` | `UploadLesson`, `UploadLessonCommand` |
| | `app/api/endpoints/lessons.py` | `POST /lessons/upload` (`upload_lesson`), `_UploadContentLengthRoute` |
| | `app/application/use_cases/manage_lessons.py` | `DeleteLesson` (gọi `MediaStoragePort.delete` sau khi commit xóa bài `local_file`) |
| Source adapters | `app/infrastructure/adapters/sources/local_file_source.py` | `LocalFileSource`, `_BoundedBinaryReader` |
| | `app/infrastructure/adapters/sources/youtube_source.py` | `YouTubeSource`, `YouTubeMediaIngestion`, `extract_youtube_video_id` |
| | `app/infrastructure/adapters/sources/podcast_source.py` | `PodcastSource`, `PodcastEpisode`, `validate_podcast_url` |
| Infrastructure adapters | `app/infrastructure/adapters/ffmpeg_adapter.py` | `FFmpegAdapter`, `LoopSemaphoreRegistry` |
| | `app/infrastructure/adapters/ytdlp_adapter.py` | `YtDlpAdapter` |
| | `app/infrastructure/adapters/caption_adapter.py` | `CaptionAdapter`, `parse_vtt_captions` |
| | `app/infrastructure/adapters/_ytdlp_runner.py` | `YtDlpSubprocessRunner`, `is_rate_limit_error`, `is_transient_error`, `is_permanent_media_error` |
| | `app/infrastructure/adapters/ssrf_guard.py` | `SafeEgressProxy`, `resolve_and_validate_public_ips`, `sanitized_subprocess_env` |
| | `app/infrastructure/adapters/_safe_http.py` | `SafeHttpFetcher`, `HttpHeadResult`, `HttpBodyResult`, `_BoundedDecompressor`, `validate_egress_url` |
| | `app/infrastructure/storage/local_media_storage.py` | `LocalMediaStorage` |
| Composition root | `app/container.py` | `get_audio_processor`, `get_downloader`, `get_caption_port`, `get_media_source_factory`, `get_media_ingestion`, `get_media_storage` |
| Unit tests | `backend/tests/unit/ingestion/*` | 15 file test đơn vị (`test_factory.py`, `test_local_file_source.py`, `test_ffmpeg_adapter.py`, `test_template_method.py`, `test_youtube_source.py`, `test_podcast_source.py`, `test_ssrf_guard.py`, `test_safe_http.py`, `test_upload_lesson.py`, `test_local_media_storage.py`, `test_delete_lesson_media.py`, `test_media_validation.py`, `test_media_hash.py`, `test_validation.py`, `test_source_type_migration.py`) |

---

## 1. Factory (`MediaSourceFactory`)

### Vấn đề
Mục tiêu kiến trúc số 1 của đồ án là **Extensibility**: thêm nguồn mới
(`YouTubeSource`, `PodcastSource`) chỉ bằng một class mới và một dòng đăng ký,
không sửa code lõi. Nếu use case hoặc worker viết `if kind == "youtube": ... elif kind == "podcast": ...`
thì mỗi nguồn mới buộc phải sửa logic nghiệp vụ, vi phạm Open/Closed.

### Cách giải
`MediaSourceFactory` (`app/application/factory.py`) giữ một **registry**
`dict[str, SourceBuilder]`:

- `register(kind, builder)` được gọi tại **composition root** (`app/container.py`),
  không hardcode trong factory;
- `create(kind, *args, **kwargs)` tra bảng và gọi builder;
- `kind` chưa đăng ký → ném `UnsupportedSourceError` (map ra HTTP **501 Not Implemented**
  trong `STATUS_BY_ERROR`), kèm danh sách `kinds()` đang hỗ trợ.

```python
# app/container.py — get_media_source_factory()
factory = MediaSourceFactory()
factory.register(
    SourceType.LOCAL_FILE,
    functools.partial(
        LocalFileSource,
        max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
    ),
)
factory.register(
    SourceType.YOUTUBE,
    functools.partial(
        YouTubeSource,
        downloader=resolved_downloader,
        caption_port=resolved_caption_port,
    ),
)
factory.register(
    SourceType.PODCAST,
    functools.partial(
        PodcastSource,
        max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
    ),
)
```

### Bốn chi tiết cố ý

1. **Builder là `Callable[..., MediaSource]`, không phải `type[MediaSource]`.**
   Nhờ đó cấu hình riêng của từng nguồn (`max_size_bytes`, `downloader`,
   `caption_port`) được gắn sẵn bằng `functools.partial` tại nơi có `Settings`.
   Factory không cần biết nguồn nào cần tham số gì.
2. **Chuẩn hóa `kind`** (`strip().lower()`) ở cả `register`, `create` và
   `is_registered`, nên `"YouTube"`, `" youtube "` và `"youtube"` là một.
3. **Đăng ký trùng là lỗi, không ghi đè im lặng.** `register` ném `ValueError`
   khi `kind` đã tồn tại.
4. **Factory là instance, không phải class-level registry.** Mỗi app/test có
   factory riêng nên không rò rỉ đăng ký giữa các test — khác với
   `ScoringStrategyRegistry` của D (dùng class-level + auto-discovery).

`SourceType` là `StrEnum` (`local_file`, `youtube`, `podcast`) dùng chung giữa
`Lesson`, `MediaSourceFactory` và ràng buộc CHECK `ck_lessons_source_type` ở DB.
Bằng chứng Open/Closed thực tế nằm ở PR #71 (`PodcastSource` — xem
[demo-extensibility.md](demo-extensibility.md) kịch bản 2).

---

## 2. Adapter (Nguồn media, xử lý audio, lưu trữ & bảo vệ egress)

### Nguyên tắc chung
Domain không phụ thuộc filesystem, `ffmpeg`, `yt-dlp`, hay `httpx`. Mọi adapter
cài port của domain/application và **dịch toàn bộ lỗi hạ tầng sang lỗi domain**
(`app/domain/exceptions/ingestion.py`), sau đó `STATUS_BY_ERROR` trong
`app/api/middleware/error_handlers.py` ánh xạ ra HTTP status chuẩn:

| Lỗi domain | Mã `code` | HTTP | Ngữ cảnh phát sinh |
|---|---|---|---|
| `MediaNotFoundError` | `MEDIA_NOT_FOUND` | 404 | File local không tồn tại |
| `MediaTooLargeError` | `MEDIA_TOO_LARGE` | 413 | File/stream vượt `max_size_bytes` |
| `UnsupportedMediaFormatError` | `UNSUPPORTED_MEDIA_FORMAT` | 415 | Sai đuôi file hoặc magic bytes không khớp |
| `InvalidMediaError` | `INVALID_MEDIA` | 400 | File rỗng, tên file/URL không hợp lệ, vi phạm SSRF, live/playlist YouTube, video private/unavailable |
| `MediaDurationExceededError` | `MEDIA_DURATION_EXCEEDED` | 400 | Thời lượng vượt `max_media_duration_seconds` (mặc định 900 s) |
| `MediaUndecodableError` | `MEDIA_UNDECODABLE` | 400 | `ffprobe`/`ffmpeg` không giải mã được hoặc không có luồng audio |
| `MediaUnreadableError` | `MEDIA_UNREADABLE` | 500 | `OSError` khác khi đọc file trên đĩa |
| `UnsupportedSourceError` | `UNSUPPORTED_SOURCE` | 501 | `kind` chưa đăng ký trong `MediaSourceFactory` |
| `AudioProcessingError` | `AUDIO_PROCESSING_ERROR` | 502 | Thiếu binary `ffmpeg`/`ffprobe`, timeout, crash do signal |
| `AudioProcessorBusyError` | `AUDIO_PROCESSOR_BUSY` | 503 | Hết thời gian chờ slot semaphore `FFmpegAdapter` |
| `MediaDownloadError` | `MEDIA_DOWNLOAD_ERROR` | 502 | Lỗi tải từ xa tạm thời (`yt-dlp`, `SafeHttpFetcher`), timeout, rate-limit HTTP 429 |
| `CaptionUnavailableError` | `CAPTION_UNAVAILABLE` | 502 | Lỗi chạy `yt-dlp` khi lấy phụ đề (fallback được sang Whisper STT) |

---

### 2.1. `LocalFileSource` (`app/infrastructure/adapters/sources/local_file_source.py`)
Cài `MediaSource` (`get_media`, `get_metadata`), hỗ trợ cả `file_path` (đĩa) lẫn
`content` (bytes trong RAM), kèm tiện ích `compute_hash()` (nằm ngoài port để
không ép nguồn stream phải cài):

- **Validate tên file & magic bytes dùng chung** qua `app/domain/services/media_validation.py`:
  chặn path traversal (`/`, `\`, `\x00`, `.`, `..`), chỉ chấp nhận `mp3`, `wav`,
  `mp4`, `m4a`, và kiểm 16 byte đầu (`ID3` / frame sync `0xFF 0xEx` cho mp3,
  `RIFF....WAVE` cho wav, `ftyp` ở offset 4 cho mp4/m4a).
- **Chống TOCTOU giữa `stat()` và `read()`**: `_read_bytes_sync` đọc tối đa
  `max_size_bytes + 1` byte rồi kiểm ngưỡng; `_compute_hash_sync` bọc stream
  trong `_BoundedBinaryReader`.
- **Băm không nạp toàn bộ file vào RAM**: `compute_media_sha256` đọc theo chunk
  1 MB và khôi phục con trỏ của stream seekable.
- **Không chặn event loop**: mọi thao tác đĩa chạy trong `asyncio.to_thread`.

---

### 2.2. `FFmpegAdapter` (`app/infrastructure/adapters/ffmpeg_adapter.py`)
Cài `AudioProcessorPort.extract_and_normalize(media, target_sample_rate=16_000, target_channels=1, target_format="wav", max_duration_seconds=None) -> ProcessedAudio`:

- **Cấm auto-probing nguy hiểm**: ánh xạ đuôi file/MIME sang demuxer allowlist
  tường minh (`-f mp3`, `-f wav`, `-f mov` cho `.mp4`/`.m4a`) trước `-i`.
- **Hai bước `ffprobe` → `ffmpeg`**:
  1. Đo thời lượng trước bằng `ffprobe` (chặn sớm nếu vượt `max_duration_seconds`).
  2. Chuyển đổi sang WAV 16 kHz mono (đặt trần giải mã `max_duration_seconds + 1.0`
     làm overflow sentinel để không giải mã vô hạn file khai báo sai header), rồi
     đo lại thời lượng thật trên file đầu ra.
- **Giới hạn đồng thời & thu dọn tiến trình**: dùng `LoopSemaphoreRegistry`
  (một `asyncio.Semaphore` riêng theo từng event loop, mặc định
  `ffmpeg_max_concurrency=2`, `ffmpeg_queue_timeout_seconds=30` → quá hạn ném
  `AudioProcessorBusyError`). Khi timeout hoặc cancel, giết cả process group
  và chờ reap tiến trình + xóa thư mục tạm an toàn.

---

### 2.3. YouTube & phụ đề (`YouTubeSource`, `YtDlpAdapter`, `CaptionAdapter`, `YtDlpSubprocessRunner`)
Tách rõ trách nhiệm theo Ports & Adapters:

- **`YouTubeSource`** (`app/infrastructure/adapters/sources/youtube_source.py`):
  cài `MediaSource`. Hàm `extract_youtube_video_id(url)` kiểm host thuộc danh
  sách YouTube (`youtube.com`, `www.youtube.com`, `m.youtube.com`,
  `music.youtube.com`, `youtu.be`, `www.youtu.be`), trích video ID 11 ký tự
  (hỗ trợ `/watch?v=...`, `/shorts/...`, `/embed/...`, `/live/...`, `/v/...`,
  `youtu.be/...`) và chuẩn hóa về `https://www.youtube.com/watch?v=<id>`.
  Ủy quyền `get_metadata()` / `get_media()` cho `DownloaderPort`, và cung cấp
  `get_captions(language="en")` qua `CaptionPort` (tiện ích riêng của adapter,
  không ép vào `MediaSource`).
- **`YtDlpSubprocessRunner`** (`app/infrastructure/adapters/_ytdlp_runner.py`):
  lớp chạy subprocess dùng chung giữa `YtDlpAdapter` và `CaptionAdapter`:
  - Giới hạn đồng thời qua `LoopSemaphoreRegistry` (`DEFAULT_YTDLP_MAX_CONCURRENCY = 2`).
  - Luôn truyền `--no-config`, `--use-extractors youtube,-generic`,
    `--downloader m3u8:native`, `--downloader dash:native`, `--proxy <proxy_url>`,
    `-- <url>` cùng môi trường đã lọc proxy (`sanitized_subprocess_env()`).
  - Phân loại lỗi từ stderr: lỗi tạm thời / HTTP 429 / 5xx → retry exponential
    backoff; lỗi vĩnh viễn (`video unavailable`, `private video`, `age-restricted`,
    `copyright claim`, ...) → không retry, ném `InvalidMediaError`; ẩn `proxy_url`
    khỏi log (`<redacted-proxy>`).
- **`YtDlpAdapter`** (`app/infrastructure/adapters/ytdlp_adapter.py`): cài
  `DownloaderPort`.
  - `fetch_metadata(url)`: chạy `yt-dlp --no-playlist --skip-download --dump-single-json`,
    chặn playlist (`_type` thuộc `playlist`/`multi_video`) và live stream
    (`is_live` / `live_status`).
  - `download_audio(url)`: tải audio với `--match-filter "!is_live & !is_upcoming"`,
    `--extract-audio`, `--max-filesize`, rồi kiểm lại kích thước file thật trên
    đĩa trước khi đọc bytes.
- **`CaptionAdapter`** (`app/infrastructure/adapters/caption_adapter.py`): cài
  `CaptionPort`.
  - `fetch_captions(url, language="en")`: ưu tiên phụ đề thủ công (`--write-subs`),
    nếu không có thì tự fallback sang phụ đề tự động (`--write-auto-subs`,
    `is_auto_generated=True`).
  - Validate và chuẩn hóa mã ngôn ngữ qua hàm dùng chung `normalize_caption_language`
    (`app/domain/ports/caption.py`, chặn `all`, `live_chat`, ký tự injection;
    `CaptionAdapter` ném `InvalidMediaError` khi gọi trực tiếp với mã không hợp lệ).
  - Dựng selector `--sub-langs` khớp cả mã gốc lẫn biến thể vùng một subtag
    (ví dụ `en` → `en,en-[^-]+`; `en-us` → `en-us,en,en-[^-]+`, khớp `en`, `en-GB`,
    `en-US`, `en-orig` mà loại track dịch tự động như `en-en-GB`, `vi-en-GB`), đồng
    thời ưu tiên chọn file `.vtt` theo thứ tự: khớp chính xác → mã gốc → `<base>-orig`
    → biến thể vùng 1 subtag.
  - `parse_vtt_captions(...)`: bỏ qua block `NOTE`/`STYLE`/`REGION`, bỏ thẻ HTML,
    giải mã HTML entities, và loại phần dòng lặp rolling-caption của auto-sub.

---

### 2.4. Podcast (`PodcastSource`, `SafeHttpFetcher`)
- **`PodcastSource`** (`app/infrastructure/adapters/sources/podcast_source.py`):
  cài `MediaSource`, hỗ trợ cả **RSS/Atom feed** lẫn **URL audio trực tiếp**
  (`.mp3`, `.wav`, `.m4a`, `.mp4`), có tham số `episode_index` (mặc định `0` =
  tập mới nhất).
  - Parse XML an toàn bằng `defusedxml` (chặn XXE/billion laughs), giới hạn kích
    thước RSS tối đa `DEFAULT_MAX_RSS_BYTES = 2 MiB`, trích `PodcastEpisode`
    (`audio_url`, `format`, `mime_type`, `filename`, `size_bytes`,
    `duration_seconds`, `title`).
  - Khi server không hỗ trợ `HEAD` (`403`/`405`/`501`) hoặc trả Content-Type mơ
    hồ, fallback sang `probe_get` để sniff XML hay magic bytes audio mà không tải
    trọn file.
- **`SafeHttpFetcher`** (`app/infrastructure/adapters/_safe_http.py`):
  - Cung cấp `head(url)`, `get_bytes(url, max_bytes=...)`, `probe_get(url, probe_bytes=..., max_bytes=...)`.
  - Chạy `httpx.AsyncClient(trust_env=False, follow_redirects=False)` đi qua
    `SafeEgressProxy`, tự kiểm tra từng bước redirect (tối đa `DEFAULT_MAX_REDIRECTS = 5`),
    có dual timeout (tổng thời gian 180 s + idle I/O 30 s).
  - `_BoundedDecompressor`: giải nén `gzip`/`deflate` theo luồng với giới hạn
    `max_length` trên `zlib.decompressobj` để chặn gzip/deflate bomb trước khi
    tràn RAM.

---

### 2.5. Bảo vệ SSRF (`SafeEgressProxy` & `media_source_guard.py`)
- **`app/domain/services/media_source_guard.py`** (tầng domain, không I/O):
  `validate_remote_media_url` chặn scheme ngoài `http`/`https`, ký tự điều khiển,
  `user:pass@`, tên nội bộ (`.localhost`, `.local`, `.internal`, `.lan`,
  `.home.arpa`, host một nhãn), IP private/loopback/link-local/CGNAT (kể cả IPv4
  bọc trong IPv6 như `::ffff:127.0.0.1`, `64:ff9b::/96`).
- **`SafeEgressProxy`** (`app/infrastructure/adapters/ssrf_guard.py`):
  - Dựng local HTTP/CONNECT proxy chỉ nghe trên `127.0.0.1` với token
    `Proxy-Authorization` ngẫu nhiên cho từng phiên chạy.
  - Mỗi kết nối ra ngoài gọi `resolve_and_validate_public_ips` (chỉ cho phép
    cổng `80`/`443`, kiểm mọi IP phân giải ra đều `is_public_address`) rồi kết
    nối **trực tiếp tới IP đã kiểm duyệt** (IP-pinned, chống DNS rebinding).
  - Nếu có bất kỳ hop nào vi phạm, bật cờ `proxy.blocked_ssrf = True` để caller
    ném `InvalidMediaError("The media URL is not allowed")` (vĩnh viễn, không retry).

---

### 2.6. Upload file nội bộ & lưu trữ (`UploadLesson`, `LocalMediaStorage`)
- **`LocalMediaStorage`** (`app/infrastructure/storage/local_media_storage.py`):
  cài `MediaStoragePort` (`save_stream`, `delete`).
  - Chặn đường dẫn tuyệt đối, `\`, `\x00`, `..`, và kiểm `is_relative_to(media_root)`.
  - Ghi ra file tạm `.<name>.<uuid>.tmp` theo stream (đếm byte tới `max_size_bytes`),
    sau đó `os.replace(tmp_path, target)` nguyên tử; mọi lỗi/cancel đều xóa file tạm.
- **`UploadLesson`** (`app/application/use_cases/upload_lesson.py`):
  1. Kiểm tiêu đề không rỗng, kiểm đuôi file (`extract_media_format`), đọc trước
     16 byte đầu từ stream để kiểm `validate_media_magic_bytes` trước khi ghi đĩa.
  2. Cấp đường dẫn phía server qua `issue_local_media_path(user_id, fmt)`
     (`<owner_id>/<uuid>.<ext>` — không bao giờ dùng tên file của client làm path).
  3. Ghi stream qua `MediaStoragePort.save_stream(...)`, tạo bản ghi `Lesson`
     (`source_type=local_file`, `status=draft`) qua `CreateLesson` và `uow.commit()`.
  4. Nếu ghi DB hoặc commit lỗi, rollback transaction **và** xóa file vừa ghi để
     không để lại file mồ côi.
- **Endpoint `POST /api/v1/lessons/upload`** (`app/api/endpoints/lessons.py`):
  bọc route class `_UploadContentLengthRoute` kiểm cả header `Content-Length` lẫn
  tổng byte thực nhận của từng ASGI chunk trước khi Starlette spool multipart,
  nên upload vượt hạn mức bị chặn sớm với `413 MEDIA_TOO_LARGE`.
- **Dọn file khi xóa bài học**: `DeleteLesson` (`app/application/use_cases/manage_lessons.py`)
  commit lệnh `DELETE` trong DB trước, rồi mới gọi `MediaStoragePort.delete(lesson.media_path)`
  cho bài `local_file`.

---

## 3. Template Method (`MediaIngestionTemplate`)

### Trạng thái tích hợp
**Đã hoàn tất và đã nối vào đường chạy thật của worker:**
- `app/container.py` cung cấp `get_media_source_factory` và `get_media_ingestion`
  (`StandardMediaIngestion` với `max_size_bytes` và `max_media_duration_seconds`).
- `choose_preparer(settings)` trong `app/worker/__main__.py` dựng
  `IngestionMediaPreparer(factory, ingestion, media_root=Path(settings.media_storage_path))`
  làm đường chạy mặc định; chỉ khi bật `WORKER_DEMO_MODE=true` thì worker mới
  dùng `FakeMediaPreparer` + `FakeTranscriber`.
- `docker-compose.yml` đã mount chung volume `media-data:/app/storage/media` cho
  cả service `api` và `worker` với `MEDIA_STORAGE_PATH=/app/storage/media`.

### Vấn đề
Mọi nguồn media đều phải trải qua đúng trình tự: kiểm tra metadata → tải/đọc
dữ liệu → kiểm kích thước thật → tính SHA-256 → chuẩn hóa WAV 16 kHz mono →
kiểm thời lượng thật. Nếu mỗi nguồn tự viết luồng riêng thì rất dễ sót một bước
kiểm tra an toàn hoặc quên chuẩn hóa cho Whisper.

### Cách giải
`MediaIngestionTemplate.ingest(source)` (`app/domain/services/ingestion_template.py`)
giữ khung thuật toán cố định; lớp con chỉ cài hook `fetch(source)`:

```python
class MediaIngestionTemplate(ABC):
    async def ingest(self, source: MediaSource) -> IngestedMedia:  # KHÔNG override
        metadata = await self.validate(source)        # định dạng, kích thước, thời lượng khai báo
        media = await self.fetch(source)              # hook bắt buộc (@abstractmethod)
        actual_size = len(media.buffer)
        self._validate_size(actual_size)              # kích thước thật, không tin metadata
        content_hash = await asyncio.to_thread(compute_media_sha256, media.buffer)
        processed_audio = await self.extract_audio(media)   # hook có mặc định (16 kHz mono WAV)
        self._validate_duration(processed_audio.duration_seconds)  # thời lượng thật (> 0 và <= limit)
        return IngestedMedia(...)

    @abstractmethod
    async def fetch(self, source: MediaSource) -> MediaFile: ...


class StandardMediaIngestion(MediaIngestionTemplate):
    async def fetch(self, source: MediaSource) -> MediaFile:
        return await source.get_media()
```

Ngoài `StandardMediaIngestion`, `youtube_source.py` còn có lớp con
`YouTubeMediaIngestion(MediaIngestionTemplate)` để mở rộng riêng luồng fetch cho
YouTube khi cần.

| Bước | Nơi cài đặt | Ghi chú |
|---|---|---|
| `validate(source)` | lớp cơ sở | kiểm `metadata.format` thuộc `ALLOWED_MEDIA_FORMATS`, kích thước, thời lượng (cho phép `0` khi nguồn chưa đo trước) |
| `fetch(source)` | **lớp con** | `StandardMediaIngestion` / `YouTubeMediaIngestion` gọi `source.get_media()` |
| `_validate_size(actual_size)` | lớp cơ sở | kiểm kích thước thật sau khi tải |
| `compute_media_sha256` | lớp cơ sở | chạy trong `asyncio.to_thread`, trả về `IngestedMedia.content_hash` |
| `extract_audio(media)` | lớp cơ sở (override được) | gọi `AudioProcessorPort.extract_and_normalize(..., max_duration_seconds=...)` |
| `_validate_duration(processed_audio.duration_seconds)` | lớp cơ sở | bắt buộc `> 0` và `<= max_duration_seconds` (mặc định `900s` = 15 phút) |

### Vì sao Factory + Template Method không trùng nhau
- **Factory** trả lời câu hỏi: *chọn implementation `MediaSource` nào theo `kind` lúc chạy?*
- **Template Method** trả lời câu hỏi: *mọi `MediaSource` đi qua cùng một khung xử lý nào?*

Bỏ Factory thì phải rẽ nhánh `if/elif` ở use case/worker. Bỏ Template Method thì
mỗi nguồn tự lo thứ tự validate/chuẩn hóa và dễ lọt bug ở nguồn mới.

---

## 4. Hợp đồng với các thành viên khác

| Với ai | Nội dung | Trạng thái |
|---|---|---|
| **C** | `IngestionMediaPreparer` nhận `MediaSourceFactory` + `MediaIngestionTemplate`, xuất `PreparedMedia` (WAV 16 kHz mono, đơn vị **giây**), nối vào worker qua `choose_preparer` | **đã làm** |
| **C** | Giới hạn thời lượng media: `MAX_MEDIA_DURATION_SECONDS=900` (15 phút) trong `Settings` và `DEFAULT_MAX_DURATION_SECONDS` | **đã chốt & cài đặt** |
| **C** | Chia sẻ thư mục media giữa `api` và `worker`: volume `media-data:/app/storage/media` trong `docker-compose.yml` | **đã làm** |
| **C** | Truyền `YouTubeSource.get_captions()` vào `PreparedMedia.captions` trong `IngestionMediaPreparer` (để `ProcessMediaHandler` bỏ qua Whisper STT khi video đã có phụ đề thủ công) | **đã nối** (lưu ý: đường YouTube có phụ đề thủ công chỉ tiết kiệm bước Whisper STT, vẫn tải và chuẩn hóa WAV 16 kHz mono để lấy `duration_seconds` và phục vụ playback. Worker **chỉ dùng phụ đề thủ công** `is_auto_generated=False`; video chỉ có phụ đề tự động của YouTube rơi về Whisper STT — **đánh đổi:** tốn thời gian chạy Whisper hơn trên CPU, nhưng đổi lại có dấu câu, ranh giới câu tự nhiên và word timestamps cho pipeline tách câu. Lỗi caption hoặc ngôn ngữ không hợp lệ cho BCP-47 fallback mượt về `captions=None`, riêng `InvalidMediaError` do chặn SSRF vẫn fail permanent) |
| **A** | `max_size_bytes` lấy từ `Settings.max_upload_size_mb` (50 MB); toàn bộ 13 lỗi ingestion map sẵn trong `STATUS_BY_ERROR` | **đã làm** |
| **E** | API `POST /lessons/upload` đã xong ở backend (`multipart/form-data`); frontend `CreateLessonPage.tsx` ở Real mode hiện vẫn chưa nối sang endpoint upload này | **backend xong, frontend chưa nối** |

---

## 5. Điểm còn mở (ghi rõ để báo cáo trung thực)

1. **Frontend gọi `POST /lessons/upload` ở Real mode**: backend đã có endpoint
   upload đầy đủ (`UploadLesson` + `LocalMediaStorage` + `_UploadContentLengthRoute`),
   còn `frontend/src/services/jobService.ts` hiện chỉ hỗ trợ upload file cục bộ
   trong Mock mode.

Số liệu test và coverage tổng hợp xem tại [test-coverage-report.md](test-coverage-report.md).
