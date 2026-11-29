# Ghi chú tiến độ & kế hoạch phần Ingestion (Thành viên B)

Tài liệu này tóm tắt những việc **B (Backend - Ingestion / M2)** đã hoàn thành qua từng nhánh để cả nhóm (**A, C, D, E**) dễ review và phối hợp.

---

## 1. Những việc đã hoàn thành

### ✅ Nhánh 1: `feature/media-source-local-file` (33 unit tests)
- Đồng bộ toàn bộ cấu trúc M2 theo `backend/app/` của `develop` (PR #4, #6, #9), tuân thủ ràng buộc `async` trong `tests/test_ports.py`, chuẩn Ruff, và kế thừa `DomainError` của trưởng nhóm A.
- **Domain Exceptions** (`backend/app/domain/exceptions/ingestion.py`): `IngestionError(DomainError)`, `UnsupportedSourceError`, `InvalidMediaError`, `MediaTooLargeError`, `UnsupportedMediaFormatError`.
- **Pure Domain Service — Chống trùng** (`backend/app/domain/services/media_hash.py`): `compute_media_sha256()` tính SHA-256 cho `bytes`-like và `BinaryIO` theo từng chunk 1 MB (bảo toàn vị trí con trỏ `seek`).
- **Factory Pattern** (`backend/app/application/factory.py`): `MediaSourceFactory` dùng cơ chế registry (`register`, `create`, `is_registered`, `kinds`).
- **Local File Media Source** (`backend/app/infrastructure/adapters/sources/local_file_source.py`): `LocalFileSource(MediaSource)` với `async` `get_media()`, `get_metadata()`, `compute_hash()`, kiểm tra định dạng (`mp3/wav/mp4/m4a`), dung lượng (`<= 25 MB`), và magic bytes header.
- **Test Double & Unit Tests**: `tests/fakes/fake_media_source.py`, `test_media_hash.py`, `test_factory.py`, `test_local_file_source.py`, `test_validation.py`.

### ✅ Nhánh 2: `feature/ffmpeg-adapter` (tổng 45 unit tests)
- **Domain Port & Exceptions**:
  - `backend/app/domain/ports/audio_processor.py`: `AudioProcessorPort` (`async extract_and_normalize`, `async probe_duration`) và `ProcessedAudio`.
  - Bổ sung `MediaDurationExceededError`, `AudioProcessingError` trong `app/domain/exceptions/ingestion.py`.
- **Template Method Pattern** (`backend/app/domain/services/ingestion_template.py`):
  - `MediaIngestionTemplate` cố định khung `ingest()`: `validate()` → `fetch()` → `compute_media_sha256()` → `extract_audio()`, cùng lớp mặc định `StandardMediaIngestion`.
- **Adapter Pattern** (`backend/app/infrastructure/adapters/ffmpeg_adapter.py`):
  - `FFmpegAdapter` bọc CLI `ffmpeg`/`ffprobe` bất đồng bộ (chuẩn hóa **16kHz mono WAV**, đọc/ghi đĩa qua `asyncio.to_thread`, có timeout 120s và tự kill tiến trình khi treo).
- **Test Double & Unit Tests**: `tests/fakes/fake_audio_processor.py`, `test_template_method.py`, `test_ffmpeg_adapter.py`.

---

## 2. Lộ trình các PR tiếp theo

1. **Nhánh 3 — `feature/youtube-adapter`**: `DownloaderPort`, `CaptionPort`, `YtDlpAdapter`, `CaptionAdapter`, `YouTubeSource`, `FakeDownloader`.
2. **Nhánh 4 & 5 — `feature/ingestion-api` & `feature/podcast-source`**: `IngestMediaUseCase`, FastAPI endpoints (`POST /api/v1/ingestion/url`, `/upload`), integration tests, `PodcastSource` (demo Extensibility), và tài liệu sơ đồ lớp + giải thích 3 pattern.
3. **Nhánh 6 — `feature/create-lesson-ui`**: Tích hợp `CreateLessonPage.tsx` theo layout/theme của E sau khi `feature/frontend-shell` được merge vào `develop`.
