# Checklist Tích Hợp Dữ Liệu Thật (Auth A + Lesson/Sentence C)

Tài liệu này hướng dẫn nối phần D (Practice & Stats) với Auth của **A** và bảng `lessons`/`sentences` của **C** sau khi họ đã merge vào `develop`.

**Nhánh thực hiện:** `feature/practice-real-data-wiring` (tạo từ `develop` mới nhất).

---

## Các bước thực hiện (mỗi bước 1 commit)

### Bước 1. Thay thế Auth tạm bằng Auth thật của A
- [ ] Sửa `app/api/dependencies/practice.py` và `app/api/dependencies/stats.py`: đổi import từ `app.api.dependencies.current_user` sang dependency Auth của A.
- [ ] **Xóa** `app/api/dependencies/current_user.py`.
- [ ] Cập nhật `dependency_overrides` trong `tests/practice/test_practice_api.py`, `test_practice_api_errors.py`, `test_practice_end_to_end.py`, `tests/stats/test_stats_api.py`.
- [ ] Kiểm thử: `pytest tests/practice tests/stats -v` và kiểm tra gọi API không token trả `401`.

### Bước 2. Tạo `SqlAlchemySentenceReader` đọc bảng của C
- [ ] Đọc ORM model `LessonModel` và `SentenceModel` của C trước khi viết adapter.
- [ ] Tạo `app/infrastructure/database/repositories/sqlalchemy_sentence_reader.py`:

```python
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.ports.sentence_reader import SentenceReader
from app.domain.value_objects.reference_sentence import ReferenceSentence
# Import SentenceModel của C tại đây


class SqlAlchemySentenceReader(SentenceReader):
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def get_sentence(self, sentence_id: UUID) -> ReferenceSentence | None:
        # Ánh xạ cột của C sang ReferenceSentence, giữ nguyên tầng domain
        ...

    async def list_by_lesson(self, lesson_id: UUID) -> list[ReferenceSentence]:
        # Order by position / start_seconds asc
        ...
```

- [ ] Đổi `get_sentence_reader()` trong `app/api/dependencies/practice.py` sang trả `SqlAlchemySentenceReader(db)` (vẫn giữ `SampleSentenceReader` cho unit test).
- [ ] Viết `tests/practice/test_practice_sentence_reader_mapper.py`.

### Bước 3. Migration thêm Foreign Key sang `lessons` và `sentences`
- [ ] Chạy `git fetch origin`, kiểm tra `alembic heads` (chỉ được có **1 head**).
- [ ] Tạo migration mới với `down_revision` = head hiện tại:

```python
def upgrade() -> None:
    op.create_foreign_key(
        "fk_practice_sessions_lesson_id_lessons",
        "practice_sessions",
        "lessons",
        ["lesson_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_attempts_sentence_id_sentences",
        "attempts",
        "sentences",
        ["sentence_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("fk_attempts_sentence_id_sentences", "attempts", type_="foreignkey")
    op.drop_constraint("fk_practice_sessions_lesson_id_lessons", "practice_sessions", type_="foreignkey")
```

- [ ] Thống nhất với C về soft-delete cho `lessons` (vì `ON DELETE RESTRICT` không cho xóa cứng lesson đã có lịch sử luyện).
- [ ] Nếu DB dev có dữ liệu demo cũ không khớp `lessons`/`sentences`, chạy `seed_practice_demo --reset` trước khi chạy `alembic upgrade head`.
- [ ] Kiểm tra `alembic heads` (1 dòng), `alembic downgrade -1`, `alembic upgrade head`.

### Bước 4. Kiểm tra lại Smoke Test & Seed Script
- [ ] Cập nhật `scripts/smoke_practice.py` và `scripts/seed_practice_demo.py` nhận `--lesson-id` thật (hoặc tạo lesson test).
- [ ] Chạy luồng end-to-end từ giao diện của E với video thật.

### Bước 5. Kiểm tra sạch trước khi merge
- [ ] Chạy lệnh kiểm tra không còn header debug tạm:
  ```powershell
  Get-ChildItem app -Recurse -Filter *.py | Select-String -Pattern "X-Debug-User-Id"
  ```
  (kết quả phải rỗng).
- [ ] Cập nhật `docs/design/practice-scoring.md` và thêm dòng vào Changelog.
