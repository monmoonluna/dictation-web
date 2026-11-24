# Ghi chú tiến độ & kế hoạch phần Ingestion (Thành viên B)

Tài liệu này tóm tắt những việc **B (Backend - Ingestion / M2)** đã chuẩn bị và kế hoạch triển khai tiếp theo để cả nhóm (**A, C, D, E**) dễ theo dõi và phối hợp.

---

## 1. Những việc đã làm

1. **Thiết lập môi trường & đồng bộ cấu trúc `develop` (PR #4)**:
   - Thiết lập môi trường Python (`backend/.venv`) và cài `pytest`.
   - Đồng bộ theo cấu trúc `backend/app/` mới của nhóm (từ PR `feature/runnable-docker-skeleton`) và tuân thủ các ràng buộc `async` trong `backend/tests/test_ports.py` cũng như Ruff trong `backend/pyproject.toml`.
2. **Khởi tạo cấu trúc thư mục & file khung cho M2 (chuẩn Hexagonal Architecture)**:
   - `backend/app/domain/`: `ports/` (`media_source.py` đã có sẵn từ `develop`, bổ sung `audio_processor.py`, `downloader.py`, `caption.py`), `services/media_hash.py` (logic băm thuần).
   - `backend/app/application/`: `factory.py` (`MediaSourceFactory`), `use_cases/ingest_media.py` (use case điều phối).
   - `backend/app/infrastructure/adapters/`: `ffmpeg_adapter.py`, `ytdlp_adapter.py`, `caption_adapter.py` và `sources/` (`local_file_source.py`, `youtube_source.py`, `podcast_source.py`).
   - `backend/app/api/`: `endpoints/ingestion.py` và `schemas/ingestion.py`.
   - `backend/tests/`: `fakes/` (`fake_media_source.py`, `fake_audio_processor.py`, `fake_downloader.py`), `unit/ingestion/`, `integration/test_ingestion_flow.py`, `fixtures/media/`.
   - `frontend/src/features/create-lesson/CreateLessonPage.tsx` (khung trang tạo bài học hỗ trợ E).
   - `docs/ingestion/`: `class-diagram.md`, `patterns.md`, `add-new-source.md`.

---

## 2. Dự định làm tiếp theo (Lộ trình 10 ngày)

1. **Giai đoạn 1 — Khung lõi & Upload file cục bộ (Ngày 1–3)**:
   - Sử dụng `MediaFile`, `MediaMetadata`, `MediaSource` trong `app/domain/ports/media_source.py` (đảm bảo các abstract method đều là `async`).
   - Implement **Template Method** cho luồng ingest và **Factory** (`MediaSourceFactory`).
   - Implement `LocalFileSource` (validate định dạng `mp3/wav/mp4/m4a`, kích thước, thời lượng), `media_hash.py` (chống trùng) và `FakeMediaSource` để C/D làm song song.
2. **Giai đoạn 2 — Adapters & API tích hợp (Ngày 4–6)**:
   - Implement **Adapter** pattern: `FFmpegAdapter`, `CaptionAdapter` (ưu tiên lấy phụ đề có sẵn), `YtDlpAdapter` và `YouTubeSource`.
   - Hoàn thiện `ingest_media.py`, `schemas/ingestion.py` và endpoint `app/api/endpoints/ingestion.py` (trả `job_id` ngay để đảm bảo non-blocking).
3. **Giai đoạn 3 — Frontend hỗ trợ E & Demo Extensibility (Ngày 7–8)**:
   - Xây dựng `CreateLessonPage.tsx` (form nhập URL YouTube / upload file, validate cơ bản, xử lý loading/lỗi).
   - Thêm `PodcastSource` và đăng ký vào `MediaSourceFactory` mà không sửa code lõi (chứng minh **Open/Closed** khi demo).
4. **Giai đoạn 4 — Kiểm thử & Tài liệu (Ngày 9–10)**:
   - Viết unit test và integration test bằng `pytest` (dùng fakes & fixtures).
   - Hoàn thiện sơ đồ lớp và giải thích 3 pattern (**Factory**, **Adapter**, **Template Method**) trong `docs/ingestion/`.

---

## 3. Điểm cần phối hợp với các thành viên khác

- **Với A (Backend Lead)**: Chốt wiring các Port/Adapter trong `backend/app/container.py`, gắn router `ingestion` vào `backend/app/api/router.py`, và thống nhất lưu hash chống trùng ở DB/cache.
- **Với C (Pipeline)**: Chốt thông tin `MediaFile` / `MediaMetadata` (hiện có trong `app/domain/ports/media_source.py`) và đầu vào job đẩy sang queue. C có thể dùng `tests/fakes/fake_media_source.py` để phát triển pipeline song song.
- **Với E (Frontend Lead)**: Thống nhất DTO request/response ở `app/api/schemas/ingestion.py` và cấu trúc route/layout cho `CreateLessonPage.tsx`.
