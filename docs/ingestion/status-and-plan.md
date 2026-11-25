# Ghi chú tiến độ & kế hoạch phần Ingestion (Thành viên B)

Tài liệu này theo dõi tiến độ thực tế theo từng nhánh của **B (Backend - Ingestion / M2)** và kế hoạch tiếp theo để cả nhóm (**A, C, D, E**) dễ theo dõi và phối hợp.

---

## 1. Tiến độ đã hoàn thành theo từng nhánh (80/80 tests PASS)

### ✅ Nhánh 1: `feature/media-source-local-file`
- Thiết lập `.gitignore`, môi trường `backend/.venv`, và đồng bộ cấu trúc thư mục theo `backend/app/` của `develop` (PR #4).
- **Domain Exceptions** (`app/domain/exceptions/ingestion.py`): `IngestionError`, `UnsupportedSourceError`, `InvalidMediaError`, `MediaTooLargeError`, `UnsupportedMediaFormatError`.
- **Domain Service chống trùng** (`app/domain/services/media_hash.py`): Hàm thuần `compute_media_sha256()` tính SHA-256 cho `bytes` và stream `BinaryIO`.
- **Factory Pattern** (`app/application/factory.py`): `MediaSourceFactory` (`register`, `create`, `is_registered`, `kinds`).
- **Local File Adapter** (`app/infrastructure/adapters/sources/local_file_source.py`): `LocalFileSource` cài đặt `MediaSource`, kiểm tra đuôi file (`mp3/wav/mp4/m4a`), dung lượng (`<= 25 MB`) và **magic bytes header**.
- **Test Double & Unit Tests**: `tests/fakes/fake_media_source.py`, `test_media_hash.py`, `test_factory.py`, `test_local_file_source.py`, `test_validation.py` (**33 passed**).

### ✅ Nhánh 2: `feature/ffmpeg-adapter`
- **Domain Port** (`app/domain/ports/audio_processor.py`): `AudioProcessorPort` (`async extract_and_normalize`, `async probe_duration`) và `ProcessedAudio`.
- **Template Method Pattern** (`app/domain/services/ingestion_template.py`): `MediaIngestionTemplate` cố định khung `ingest()` (`validate` → `fetch` → `compute_media_sha256` → `extract_audio`) và `StandardMediaIngestion`.
- **Adapter Pattern** (`app/infrastructure/adapters/ffmpeg_adapter.py`): `FFmpegAdapter` bọc CLI `ffmpeg`/`ffprobe` bất đồng bộ (chuẩn hóa **16kHz mono WAV**, có timeout 120s và tự động kill tiến trình khi treo).
- **Test Double & Unit Tests**: `tests/fakes/fake_audio_processor.py`, `test_template_method.py`, `test_ffmpeg_adapter.py` (**45 passed**).

### ✅ Nhánh 3: `feature/youtube-adapter`
- **Domain Ports** (`app/domain/ports/downloader.py`, `app/domain/ports/caption.py`): `DownloaderPort`, `CaptionPort`, `CaptionTrack`, `CaptionSegment`, kèm exceptions `MediaDownloadError`, `CaptionUnavailableError`.
- **Adapters** (`app/infrastructure/adapters/ytdlp_adapter.py`, `caption_adapter.py`):
  - `YtDlpAdapter`: Lấy metadata JSON (`--dump-single-json`) và tải audio qua `yt-dlp`.
  - `CaptionAdapter` & `parse_vtt_captions()`: Ưu tiên tải phụ đề có sẵn của video và bóc tách timestamp WebVTT; trả về `None` nếu video không có phụ đề để fallback sang STT.
- **YouTube Source** (`app/infrastructure/adapters/sources/youtube_source.py`): `YouTubeSource`, `YouTubeMediaIngestion`, `extract_youtube_video_id()`.
- **Test Doubles & Unit Tests**: `tests/fakes/fake_downloader.py` (`FakeDownloader`, `FakeCaptionProvider`), `test_youtube_source.py` (**64 passed**).

### ✅ Nhánh 4: `feature/ingestion-api`
- **Application Use Case** (`app/application/use_cases/ingest_media.py`): `IngestMediaUseCase` kết nối `MediaSourceFactory` + `MediaIngestionTemplate` + kiểm tra mã băm SHA-256 chống trùng + ưu tiên lấy `CaptionTrack` trước khi chuyển sang STT.
- **API Schemas & Endpoints** (`app/api/schemas/ingestion.py`, `app/api/endpoints/ingestion.py`, đăng ký vào `app/api/router.py`):
  - `POST /api/v1/ingestion/url` (`202 Accepted`)
  - `POST /api/v1/ingestion/upload` (`202 Accepted`)
- **Integration Tests** (`tests/integration/test_ingestion_flow.py`): Kiểm tra trọn luồng Use Case và FastAPI `TestClient` (**69 passed**).

### ✅ Nhánh 5: `feature/podcast-source`
- **Extensibility Demo (`PodcastSource`)** (`app/infrastructure/adapters/sources/podcast_source.py`):
  - Cài đặt `PodcastSource`, `PodcastMediaIngestion`, `validate_podcast_url()`, và `parse_podcast_rss_enclosure()`.
  - Đăng ký `"podcast"` vào `MediaSourceFactory` trong `app/api/endpoints/ingestion.py` mà **không sửa code lõi** của `MediaSourceFactory` hay `IngestMediaUseCase` (chứng minh **Open/Closed Principle**).
- **Unit Tests** (`tests/unit/ingestion/test_podcast_source.py`): **11 test cases mới** kiểm tra validate URL podcast, parse RSS XML `<enclosure>`, và tích hợp với Factory + Use Case (tổng cộng **80 passed**).
- **Tài liệu thiết kế & báo cáo** (`docs/ingestion/`):
  - `class-diagram.md`: 2 sơ đồ lớp Mermaid đánh dấu rõ 3 pattern của B.
  - `patterns.md`: Giải thích chi tiết vấn đề, lý do chọn, và code minh họa của Factory, Adapter, Template Method.
  - `add-new-source.md`: Kịch bản demo trực tiếp tính mở rộng (Extensibility) trong 3 phút.

---

## 2. Nhánh cuối cùng dự định làm tiếp theo

- **⏳ Nhánh 6 — `feature/create-lesson-ui` (Frontend hỗ trợ E)**:
  - Xây dựng `frontend/src/features/create-lesson/CreateLessonPage.tsx`: form nhập URL YouTube/Podcast hoặc upload file (`mp3/wav/mp4/m4a`), validate cơ bản phía client, gọi API `/api/v1/ingestion/url` và `/api/v1/ingestion/upload`.

---

## 3. Điểm phối hợp với các thành viên khác

- **Với A (Backend Lead)**: Đã gắn `ingestion.router` vào `app/api/router.py`; có thể chuyển `get_default_ingest_use_case` sang `app/container.py` và nối `dedup_store` vào DB/Redis cache khi DB model bài học sẵn sàng.
- **Với C (Pipeline)**: `IngestionResult` đã cung cấp sẵn `job_id`, `content_hash`, `processed_audio` (16kHz mono WAV), `captions` (nếu có) và cờ `requires_stt`.
- **Với E (Frontend Lead)**: Contract API đã sẵn sàng tại `POST /api/v1/ingestion/url` (hỗ trợ `kind: "youtube" | "podcast"`) và `POST /api/v1/ingestion/upload`.
