# Checklist Tích Hợp Dữ Liệu Thật (Auth A + Lesson/Sentence C)

Tài liệu này ghi nhận cấu hình tích hợp thực tế của phần D (Practice & Stats) với Auth của **A** và bảng `lessons`/`sentences` của **C** trên `develop`.

---

## Trạng thái tích hợp hiện tại

### 1. Auth thật của A (`app/api/dependencies/auth.py`)
- [x] Toàn bộ endpoint Practice (`/api/v1/practice/*`, `/api/v1/lessons/{id}/attempts`) và Stats (`/api/v1/stats/*`) dùng `CurrentUserDep` (`get_current_user` từ `app.api.dependencies.auth`).
- [x] Đã loại bỏ auth tạm `current_user.py` / `X-Debug-User-Id`.
- [x] Request không có JWT hợp lệ trả `401 INVALID_TOKEN`.

### 2. `SqlAlchemySentenceReader` đọc bảng của C
- [x] Đã triển khai `SqlAlchemySentenceReader` trong `app/infrastructure/practice/sqlalchemy_sentence_reader.py` đọc trực tiếp từ `LessonModel` và `SentenceModel` (`SentenceReader.get_sentence(lesson_id, index)`, `list_by_lesson(lesson_id)`, `ensure_lesson_readable(lesson_id, user_id)`).
- [x] `get_sentence_reader()` trong `app/api/dependencies/practice.py` trả về `SqlAlchemySentenceReader(db)` (giữ `SampleSentenceReader` cho unit test và script `seed_practice_demo.py`).

### 3. Schema & Foreign Key (`20261201_0006_create_practice_tables.py`)
- [x] `practice_sessions.user_id` và `attempts.user_id` tham chiếu `users.id` với `ON DELETE CASCADE`.
- [x] `practice_sessions.lesson_id` và `attempts.lesson_id` là nullable, tham chiếu `lessons.id` với `ON DELETE SET NULL` (bảo toàn lịch sử luyện tập khi bài học bị xóa).
- [x] `attempts` lưu `(lesson_id, sentence_index)` và snapshot `reference_text`; bảng `sentences` dùng composite PK `(lesson_id, index)`.
- [x] Chuỗi Alembic giữ 1 head duy nhất (`0007_lesson_source_type`).

### 4. Kiểm thử & Seed Demo trên DB thật (Dev / Test)
- [ ] Chạy migration: `alembic upgrade head`
- [ ] Seed user + 3 bài demo + lịch sử 14 ngày:
  ```bash
  python -m scripts.seed_practice_demo --email dev@example.com --days 14 --reset
  ```
- [ ] Chạy smoke test end-to-end qua HTTP:
  ```bash
  python -m scripts.smoke_practice --base-url http://localhost:8000/api/v1
  ```
- [ ] Kiểm tra không còn header debug tạm:
  ```powershell
  Get-ChildItem app -Recurse -Filter *.py | Select-String -Pattern "X-Debug-User-Id"
  ```
