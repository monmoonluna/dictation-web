# Ghi chú tiến độ & kế hoạch phần Ingestion (Thành viên B)

Tài liệu này tóm tắt những việc **B (Backend - Ingestion / M2)** đã hoàn thành trong **PR Đợt 1 (`feature/media-source-local-file`)** và lộ trình các PR tiếp theo để cả nhóm (**A, C, D, E**) dễ review và phối hợp.

---

## 1. Những việc đã hoàn thành trong nhánh `feature/media-source-local-file`

1. **Đồng bộ cấu trúc `develop` (PR #4, #6, #9)**:
   - Đồng bộ toàn bộ cấu trúc M2 theo `backend/app/` của nhóm, tuân thủ ràng buộc `async` trong `tests/test_ports.py`, chuẩn Ruff (`ruff check .` & `ruff format --check .`), và kế thừa `DomainError` của trưởng nhóm A.
2. **Domain Exceptions** (`backend/app/domain/exceptions/ingestion.py` & `__init__.py`):
   - Bổ sung `IngestionError(DomainError)`, `UnsupportedSourceError`, `InvalidMediaError`, `MediaTooLargeError`, `UnsupportedMediaFormatError`.
3. **Pure Domain Service — Chống trùng** (`backend/app/domain/services/media_hash.py`):
   - Cài đặt `compute_media_sha256()` tính SHA-256 cho `bytes`-like và `BinaryIO` theo từng chunk 1 MB, tự động bảo toàn vị trí con trỏ `seek` của stream.
4. **Factory Pattern** (`backend/app/application/factory.py`):
   - Cài đặt `MediaSourceFactory` dùng cơ chế registry (`register`, `create`, `is_registered`, `kinds`), chuẩn hóa key và đảm bảo nguyên lý **Open/Closed**.
5. **Local File Media Source** (`backend/app/infrastructure/adapters/sources/local_file_source.py`):
   - Cài đặt `LocalFileSource(MediaSource)` với các phương thức `async`: `get_media()`, `get_metadata()`, `compute_hash()` (dùng `asyncio.to_thread` để không block event loop).
   - Validate đầy đủ: file tồn tại, không rỗng, dung lượng `<= 25 MB`, định dạng hợp lệ (`mp3`, `wav`, `mp4`, `m4a`) và **kiểm tra magic bytes (header file)** chống giả mạo đuôi file.
6. **Test Double & Unit Tests (`33/33 passed`)**:
   - `backend/tests/fakes/fake_media_source.py`: `FakeMediaSource` chạy in-memory để C và D làm việc song song.
   - `backend/tests/unit/ingestion/`: `test_media_hash.py`, `test_factory.py`, `test_local_file_source.py`, `test_validation.py`.

---

## 2. Lộ trình các PR tiếp theo (đã chia nhánh nhỏ để dễ review)

1. **Đợt 2 — `feature/ffmpeg-adapter` & `feature/youtube-adapter`**:
   - Cài đặt `AudioProcessorPort` + `FFmpegAdapter` (16kHz mono WAV) + **Template Method** (`MediaIngestionTemplate`) + `FakeAudioProcessor`.
   - Cài đặt `DownloaderPort`, `CaptionPort`, `YtDlpAdapter`, `CaptionAdapter`, `YouTubeSource`, `FakeDownloader`.
2. **Đợt 3 — `feature/ingestion-api` & `feature/podcast-source`**:
   - Hoàn thiện `IngestMediaUseCase`, schemas, FastAPI endpoints (`POST /api/v1/ingestion/url`, `/upload`) và integration tests.
   - Thêm `PodcastSource` (chứng minh **Open/Closed / Extensibility**) và hoàn thiện tài liệu sơ đồ lớp + giải thích 3 pattern trong `docs/ingestion/`.
3. **Đợt 4 — `feature/create-lesson-ui` (Frontend hỗ trợ E)**:
   - Tích hợp `CreateLessonPage.tsx` theo layout/theme của E sau khi `feature/frontend-shell` được merge vào `develop`.

---

## 3. Điểm cần phối hợp với các thành viên khác

- **Với A (Backend Lead)**: Nhờ A review PR Đợt 1 về cấu trúc exception (`IngestionError(DomainError)`), `MediaSourceFactory`, `LocalFileSource` và quy chuẩn code trước khi mình mở tiếp Đợt 2 & 3.
- **Với C (Pipeline)**: C có thể dùng `FakeMediaSource` (`tests/fakes/fake_media_source.py`) để test pipeline song song.
- **Với E (Frontend Lead)**: Đợi nhánh `feature/frontend-shell` merge vào `develop` để ghép `CreateLessonPage.tsx` đồng bộ giao diện.
