# Thiết kế: Endpoint Upload Media một bước (`POST /api/v1/lessons/upload`)

- **Ngày:** 2026-12-04
- **Nhánh:** `feature/ingestion-api` (Member B — Phần 4)
- **Phụ thuộc nền:** PR #54 (`origin/fix/issue-49-media-source-checks`) + `origin/develop` mới nhất

---

## 1. Mục tiêu & lý do (Intent & Why)

Người dùng cần tải tệp audio/video nội bộ (`mp3`, `wav`, `mp4`, `m4a`) để tạo bài học dictation mà không được phép tự gửi `media_path` tùy ý. Theo hợp đồng bảo mật đã chốt giữa Member A và Member B (Issue #49 / PR #54):

- `POST /api/v1/lessons` (JSON) chỉ nhận URL công khai (`youtube` / `podcast`) và từ chối `source_type = "local_file"` (`422`).
- `POST /api/v1/lessons/upload` (`multipart/form-data`) là điểm vào duy nhất để tạo bài học `local_file` trong **1 bước**: kiểm tra tệp tải lên, xin đường dẫn cấp bởi server qua `issue_local_media_path(owner_id, ext)`, ghi tệp an toàn vào `<media_root>/<relative_path>`, và gọi use case `CreateLesson`.
- Nếu `CreateLesson` (hoặc bất kỳ bước nào sau khi ghi tệp) thất bại, hệ thống phải xóa ngay tệp vừa ghi để không để lại tệp mồ côi trên ổ đĩa.
- Kết quả trả về là `201 Created` với `LessonDetailResponse` (`status = "draft"`), giữ đúng mô hình tách biệt "đăng ký bài học" và "nộp job xử lý" (`POST /api/v1/lessons/{id}/jobs` → `202`).

---

## 2. Phạm vi: Goals, Non-goals & Anti-goals

### Goals

1. Merge cả `origin/fix/issue-49-media-source-checks` (PR #54) lẫn `origin/develop` mới nhất vào `feature/ingestion-api` làm nền để có `issue_local_media_path`, `validate_owned_media_path`, guard trong `CreateLesson` / `IngestionMediaPreparer`, và đồng bộ `router.py`, `test_openapi_contract.py`, `docs/openapi.json`, `frontend/src/types/api.generated.ts` với `develop` hiện tại.
2. Dọn lỗi import tồn dư sau merge trong `backend/app/api/router.py` (`from app.api.endpoints import health, ingestion` và `api_router.include_router(ingestion.router)`).
3. Thêm `python-multipart` vào `backend/requirements.txt`.
4. Tách logic validate tệp media thuần (không I/O) ra `backend/app/domain/services/media_validation.py` và để cả `LocalFileSource` lẫn luồng upload cùng dùng chung.
5. Tạo port `MediaStoragePort` (`backend/app/application/ports/media_storage.py`), adapter `LocalMediaStorage` (`backend/app/infrastructure/storage/local_media_storage.py`), và use case `UploadLesson` (`backend/app/application/use_cases/upload_lesson.py`).
6. Tạo endpoint `POST /api/v1/lessons/upload` (`multipart/form-data`) trên `lessons.router`, nối DI đầy đủ trong `container.py` và `api/dependencies/lessons.py`.
7. Đồng bộ contract và kiểu sinh tự động: `docs/openapi.json`, `docs/api-contract.md`, `frontend/src/types/api.generated.ts`, và bổ sung kiểm thử hợp đồng trong `backend/tests/test_openapi_contract.py`.

### Non-goals

- **Không chạy FFmpeg đồng bộ** trong `POST /lessons/upload` (việc tách/chuẩn hóa audio 16kHz mono và kiểm tra thời lượng thuộc về worker thông qua `IngestionMediaPreparer` + `MediaIngestionTemplate` sau khi gọi `POST /lessons/{id}/jobs`).
- **Không sửa `docker-compose.yml`** để mount shared volume media giữa `api` và `worker` trong PR này.
- **Không sửa code UI/service phía frontend** (`frontend/src/services/jobService.ts`, `CreateLessonPage.tsx`) — chỉ tái sinh `frontend/src/types/api.generated.ts`.
- **Không sửa `backend/app/application/use_cases/manage_lessons.py`** (`CreateLesson` giữ nguyên theo PR #54 để tránh xung đột).
- **Không thêm ASGI middleware chặn raw HTTP body trước tầng multipart parser:** PR này dùng chuẩn FastAPI `UploadFile` + `Form(...)` và đọc theo chunk trong tầng ứng dụng. Chặn payload khổng lồ trước khi Starlette `MultiPartParser` spool ra `/tmp` là trách nhiệm của reverse proxy (ví dụ nginx `client_max_body_size`) hoặc một PR middleware riêng.
- **Không làm `GET /lessons/{id}/media`** hoặc backend lưu trữ S3/MinIO trong PR này.

### Anti-goals (tiêu chí thất bại dù chức năng chạy được)

- Đọc toàn bộ tệp upload vào RAM (`await file.read()`) trong tầng ứng dụng trước khi kiểm tra `max_upload_size_mb`, gây nguy cơ OOM.
- Ghi tệp rác vào `media_storage_path` khi tệp rỗng, tên tệp không hợp lệ, extension sai, hoặc magic bytes không khớp.
- Để lại tệp mồ côi hoặc tệp tạm trong `media_storage_path` khi vượt dung lượng, lỗi ghi, hủy request, `CreateLesson` ném lỗi, hoặc giao dịch DB `COMMIT` thất bại.
- Để bất kỳ phần nào của tên tệp client (ngoài extension đã chuẩn hóa trong allowlist) xuất hiện trong đường dẫn đĩa.
- Che giấu ngoại lệ gốc của `CreateLesson` nếu bước xóa rollback gặp `OSError`.
- Làm lệch `docs/openapi.json` hoặc `frontend/src/types/api.generated.ts` so với code, hoặc trả lỗi sai vỏ `{"detail": {"code", "message"}}`.

---

## 3. Ràng buộc kỹ thuật

- **Nền nhánh & PR:** `feature/ingestion-api` merge cả `origin/fix/issue-49-media-source-checks` lẫn `origin/develop` ngay từ đầu; PR sẽ mở nhắm vào `develop` sau khi PR #54 được merge.
- **Vỏ lỗi & HTTP status** (đã ánh xạ sẵn trong `backend/app/api/middleware/error_handlers.py`):
  - `InvalidMediaError` → `400` (`INVALID_MEDIA`)
  - `InvalidLessonError` → `400` (`INVALID_LESSON`)
  - `MediaTooLargeError` → `413` (`MEDIA_TOO_LARGE`)
  - `UnsupportedMediaFormatError` → `415` (`UNSUPPORTED_MEDIA_FORMAT`)
  - `RequestValidationError` → `422` (`VALIDATION_ERROR`, kèm `fields`)
  - `InvalidTokenError` → `401` (`INVALID_TOKEN`), `InactiveUserError` → `403` (`USER_INACTIVE`)
  - Lỗi ghi đĩa không mong đợi (`OSError`) → không lộ đường dẫn máy chủ ra client; để handler chung trả `500 INTERNAL_ERROR` và ghi log traceback phía server.
- **CI bắt buộc xanh:** `ruff check .`, `ruff format --check .`, `pytest`, `python -m scripts.export_openapi --check`, `npm run lint`, `npm run test`, `npm run build`, và `npm run gen:api-types` không còn diff ở `frontend/src/types/api.generated.ts`.

---

## 4. Các phương án kiến trúc đã cân nhắc (Approaches)

### Phương án 1: Use case riêng `UploadLesson` + `MediaStoragePort` / `LocalMediaStorage` + tách `media_validation.py` *(Đã chọn)*

- Tách rule validate thuần không I/O (`validate_media_filename`, `extract_media_format`, `has_valid_magic_bytes`, `validate_media_magic_bytes`) ra `domain/services/media_validation.py`, dùng chung giữa `LocalFileSource` và luồng upload.
- Tạo port `MediaStoragePort` trong `application/ports/media_storage.py` và adapter `LocalMediaStorage` trong `infrastructure/storage/local_media_storage.py` (ghi stream theo chunk giới hạn dung lượng, ghi tạm + `os.replace` atomic).
- Tạo use case `UploadLesson` trong `application/use_cases/upload_lesson.py` để điều phối: validate fail-fast → `issue_local_media_path` → lưu stream → gọi `CreateLesson` → xóa tệp rollback nếu lỗi.
- Endpoint `POST /lessons/upload` trong `api/endpoints/lessons.py` giữ mỏng, chỉ nhận multipart form và gọi `UploadLesson`.

**Đánh đổi:** Thêm 4 file nhỏ nhưng bám sát Clean Architecture của repo, không đụng `manage_lessons.py` (không conflict PR #54), fail-fast không ghi rác ra đĩa với tệp rỗng/sai header, dễ unit test rollback bằng fake storage, và mở sẵn đường cho S3/MinIO theo `settings.media_storage_type`.

### Phương án 2: Đặt xử lý upload + ghi đĩa trực tiếp ở tầng API và dùng `LocalFileSource` trên tệp đã ghi

- Không tạo port/use case mới; helper ở tầng API ghi stream ra đĩa rồi gọi `LocalFileSource(path).get_metadata()` để validate, xóa tệp nếu lỗi.
- **Đánh đổi:** Ít file hơn nhưng tệp rỗng/sai magic bytes vẫn phải ghi xuống đĩa trước khi bị từ chối, đồng thời trộn I/O + rollback vào tầng HTTP (lệch phong cách của `lessons.py` và `jobs.py`).

### Phương án 3: Mở rộng trực tiếp `manage_lessons.py`

- Thêm logic upload ngay vào `manage_lessons.py` (mở rộng `CreateLesson` hoặc đặt use case mới trong cùng file).
- **Đánh đổi:** Gây xung đột trực tiếp với file đang được Member A chỉnh sửa trong PR #54 và vi phạm SRP nếu gộp vào `CreateLesson`.

**Quyết định:** Chọn **Phương án 1** vì tách rõ trách nhiệm từng tầng, fail-fast trước khi ghi đĩa, dễ test rollback độc lập và an toàn tuyệt đối khi tích hợp với PR #54.

---

## 5. Thiết kế chi tiết (Các phần đã chốt)

### 5.1. Hợp đồng HTTP `POST /api/v1/lessons/upload`

- **Path:** `POST /api/v1/lessons/upload` (khai báo trên `lessons.router` với `prefix="/lessons"`, đặt **trước** các route động `/{lesson_id}`).
- **Auth:** `CurrentUserDep` (`Authorization: Bearer <access_token>`). `owner_id` luôn lấy từ token, không nhận từ client.
- **Content-Type:** `multipart/form-data`.
- **Form fields:**
  - `file` *(bắt buộc)*: `UploadFile` — tệp audio/video (`mp3`, `wav`, `mp4`, `m4a`).
  - `title` *(bắt buộc)*: `TitleText` (`min_length=1`, `max_length=200`, `NoNul`). Chuỗi chỉ toàn khoảng trắng bị từ chối bằng `400 INVALID_LESSON`.
  - `language` *(tùy chọn, mặc định `"en"`)*: `LanguageText` (`max_length=10`, `NoNul`).
  - `level` *(tùy chọn, mặc định `None`)*: `LessonLevel | None` (`A1 | A2 | B1 | B2 | C1`).
  - `tags` *(tùy chọn, mặc định `[]`)*: lặp field form kiểu `list[TagText]` (`tags=news&tags=ielts`, tối đa `MAX_TAGS = 10` phần tử, mỗi phần tử `min_length=1`, `max_length=50`, `NoNul`).
  - Không nhận `source_type` hoặc `media_path` từ client; server luôn gán `source_type = SourceType.LOCAL_FILE` và cấp `media_path = issue_local_media_path(current_user.id, ext)`.
- **Response thành công:** `201 Created`, schema `LessonDetailResponse` (`status: "draft"`, `source_type: "local_file"`, `media_path: "<owner_id>/<uuid>.<ext>"`).
- **Response lỗi khai báo trên OpenAPI:**
  - `400`: `ErrorResponse` (`INVALID_MEDIA` hoặc `INVALID_LESSON`)
  - `401`, `403`: `AUTH_RESPONSES` từ router (`INVALID_TOKEN`, `USER_INACTIVE`)
  - `413`: `ErrorResponse` (`MEDIA_TOO_LARGE`)
  - `415`: `ErrorResponse` (`UNSUPPORTED_MEDIA_FORMAT`)
  - `422`: `VALIDATION_RESPONSE` (`VALIDATION_ERROR` kèm `fields`)
- **Kiểm tra MIME header:** Không chặn theo header `Content-Type` của part upload (vì client hay gửi `application/octet-stream` hoặc `audio/x-m4a`); chỉ tin tưởng **tên tệp + extension trong allowlist + magic bytes**.

### 5.2. Module validate dùng chung (`backend/app/domain/services/media_validation.py`)

Chứa các hàm thuần (không I/O, không phụ thuộc FastAPI hay filesystem):

- `HEADER_READ_BYTES = 16`
- `validate_media_filename(filename: str) -> str`:
  - Từ chối chuỗi rỗng, chứa `/`, `\`, `\x00`, hoặc bằng `.` / `..` → ném `InvalidMediaError("Invalid media filename")`.
- `extract_media_format(filename: str) -> str`:
  - Gọi `validate_media_filename(filename)`.
  - Nếu không có dấu `.` → ném `UnsupportedMediaFormatError("File must have a valid extension")`.
  - Tách `stem, ext = name.rsplit(".", 1)`. Nếu `not stem.strip()` → ném `InvalidMediaError("Invalid media filename")`.
  - Chuẩn hóa `ext = ext.strip().lower()`. Nếu `ext not in ALLOWED_MEDIA_MIME_TYPES` (`mp3`, `wav`, `mp4`, `m4a`) → ném `UnsupportedMediaFormatError(...)`.
  - Trả về `ext`.
- `has_valid_magic_bytes(fmt: str, header: bytes) -> bool`:
  - `mp3`: `header.startswith(b"ID3")` hoặc `len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0`.
  - `wav`: `len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE"`.
  - `mp4`, `m4a`: `len(header) >= 8 and header[4:8] == b"ftyp"`.
  - Định dạng khác → `False`.
- `validate_media_magic_bytes(fmt: str, header: bytes) -> None`:
  - Nếu `not has_valid_magic_bytes(fmt, header)` → ném `UnsupportedMediaFormatError(f"File header does not match declared format '{fmt}'")`.

`LocalFileSource` (`backend/app/infrastructure/adapters/sources/local_file_source.py`) được refactor nhẹ để gọi các hàm trên, giữ nguyên 100% hành vi và thông điệp lỗi hiện tại.

### 5.3. Port & Adapter lưu trữ media

#### `backend/app/application/ports/media_storage.py`

```python
class MediaStoragePort(ABC):
    @abstractmethod
    async def save_stream(
        self,
        relative_path: str,
        chunks: AsyncIterator[bytes],
        *,
        max_size_bytes: int,
    ) -> int:
        """Persist a bounded byte stream at `relative_path` and return bytes written."""

    @abstractmethod
    async def delete(self, relative_path: str) -> None:
        """Remove the file at `relative_path` if it exists (idempotent)."""
```

#### `backend/app/infrastructure/storage/local_media_storage.py`

- `LocalMediaStorage(MediaStoragePort)` nhận `media_root: Path` (resolve một lần ở `__init__`).
- `_resolve_target(relative_path: str) -> Path`:
  - Từ chối path rỗng, path tuyệt đối, chứa `\` hoặc `\x00`, hoặc kết quả `(media_root / relative_path).resolve()` nằm ngoài / trùng với `media_root` → ném `InvalidMediaError("The media path is not allowed")`.
- `save_stream(...)`:
  - Đảm bảo `max_size_bytes > 0`.
  - Tạo thư mục cha `target.parent.mkdir(parents=True, exist_ok=True)`.
  - Mở tệp tạm duy nhất trong cùng `target.parent` (cùng filesystem để `os.replace` là atomic).
  - Duyệt `async for chunk in chunks:` (bỏ qua chunk rỗng `b""`):
    - Cộng dồn `total += len(chunk)`. Nếu `total > max_size_bytes`: đóng & xóa tệp tạm ngay, ném `MediaTooLargeError(...)`.
    - Ghi chunk ra tệp tạm qua `asyncio.to_thread` để không block event loop.
  - Sau vòng lặp, nếu `total == 0`: đóng & xóa tệp tạm, ném `InvalidMediaError("Media file cannot be empty")`.
  - Đóng tệp tạm và gọi `os.replace(tmp_path, target)` qua `asyncio.to_thread`.
  - Nếu có bất kỳ ngoại lệ nào (kể cả `CancelledError`) trước khi `os.replace` hoàn tất: đóng handle và xóa tệp tạm (`missing_ok=True`), sau đó re-raise.
- `delete(relative_path)`:
  - Resolve đường dẫn trong `media_root` và xóa bằng `target.unlink(missing_ok=True)` qua `asyncio.to_thread`.

### 5.4. Use case điều phối (`backend/app/application/use_cases/upload_lesson.py`)

- `UploadLessonCommand` (dataclass):
  - `user_id: UUID`
  - `title: str`
  - `filename: str`
  - `chunks: AsyncIterator[bytes]`
  - `language: str = "en"`
  - `level: LessonLevel | None = None`
  - `tags: list[str] = field(default_factory=list)`
- `UploadLesson`:
  - Phụ thuộc: `create_lesson: CreateLesson`, `storage: MediaStoragePort`, `uow: UnitOfWork`, `max_size_bytes: int` (kiểm tra `max_size_bytes > 0` tại `__init__`).
  - *(Quyết định thiết kế đề xuất bởi agent sau bước rà soát)* **Chủ động `commit()` qua `UnitOfWork` ngay trong use case:** Vì `SqlAlchemyLessonRepository.save()` chỉ gọi `session.flush()` còn `get_db()` mới `session.commit()` sau khi endpoint return, việc inject `UnitOfWork` (dùng chung session `get_db()` giống `SubmitMediaJob`) và gọi `await self._uow.commit()` ngay trong khối `try:` đảm bảo ngay cả khi `COMMIT` lỗi (mất kết nối DB, constraint lỗi muộn) thì tệp vừa ghi vẫn được xóa sạch — không để lại tệp mồ côi.
  - Luồng thực thi fail-fast:
    1. Kiểm tra sớm metadata lesson không cần DB (`if not command.title.strip(): raise InvalidLessonError("A lesson needs a title")`) để tránh ghi rồi lại xóa vô ích khi title toàn khoảng trắng.
    2. `fmt = extract_media_format(command.filename)` — chặn tên tệp không an toàn (`400`) và extension không hợp lệ (`415`) trước khi đọc byte nào.
    3. Đọc các chunk đầu từ `command.chunks` vào `prefix = bytearray()` cho đến khi `len(prefix) >= HEADER_READ_BYTES` hoặc hết stream:
       - Nếu `len(prefix) > self._max_size_bytes`: ném `MediaTooLargeError(...)` (`413`) ngay trước khi chạm đĩa.
       - Nếu `len(prefix) == 0`: ném `InvalidMediaError("Media file cannot be empty")` (`400`) trước khi chạm đĩa.
       - Gọi `validate_media_magic_bytes(fmt, bytes(prefix[:HEADER_READ_BYTES]))` — nếu sai header ném `UnsupportedMediaFormatError(...)` (`415`) trước khi chạm đĩa.
    4. Gọi `relative_path = issue_local_media_path(command.user_id, fmt)`.
    5. Ghép `bytes(prefix)` với phần còn lại của `command.chunks` thành `AsyncIterator[bytes]` và gọi `await self._storage.save_stream(relative_path, full_stream, max_size_bytes=self._max_size_bytes)`.
    6. Trong khối `try:`:
       ```python
       lesson = await self._create_lesson.execute(
           CreateLessonCommand(
               user_id=command.user_id,
               title=command.title,
               source_type=SourceType.LOCAL_FILE,
               media_path=relative_path,
               language=command.language,
               level=command.level,
               tags=command.tags,
           )
       )
       await self._uow.commit()
       return lesson
       ```
    7. Trong khối `except BaseException:`:
       - Gọi `await self._uow.rollback()` bên trong `try / except Exception:` (log warning nếu lỗi để không che ngoại lệ gốc).
       - Gọi `await self._storage.delete(relative_path)` bên trong `try / except Exception:` (log warning với `relative_path` nếu xóa lỗi, **không bao giờ** nuốt ngoại lệ gốc), sau đó `raise`.

### 5.5. Wiring DI & Endpoint

- `backend/app/container.py`: thêm `get_media_storage(settings: Settings = SettingsDep) -> MediaStoragePort` trả `LocalMediaStorage(Path(settings.media_storage_path))` và alias `MediaStorageDep = Depends(get_media_storage)` (export trong `__all__`).
- `backend/app/api/dependencies/lessons.py`: thêm `get_upload_lesson(create_lesson: CreateLessonDep, storage: MediaStorageDep, uow: UnitOfWorkDep, settings: Settings = SettingsDep) -> UploadLesson` (dùng chung `UnitOfWorkDep` từ `api/dependencies/jobs.py` trên cùng session `get_db()` với `LessonRepositoryDep`, `max_size_bytes = settings.max_upload_size_mb * 1024 * 1024`) và `UploadLessonDep = Annotated[UploadLesson, Depends(get_upload_lesson)]`.
- `backend/app/api/endpoints/lessons.py`:
  - Khai báo `@router.post("/upload", response_model=LessonDetailResponse, status_code=status.HTTP_201_CREATED, ...)`.
  - Tạo async generator đọc `UploadFile` theo từng chunk cố định (đảm bảo luôn `await file.close()` trong `finally`).
  - Ủy quyền toàn bộ cho `UploadLesson.execute(...)` và trả `_detail(lesson)`.
- `backend/app/api/router.py`: xóa dòng import `from app.api.endpoints import health, ingestion` và `api_router.include_router(ingestion.router)` bị thừa sau merge `8d18322`.
- `backend/app/api/schemas/errors.py`: bổ sung các constant response dùng lại (hoặc khai báo trực tiếp bằng `_error(...)`) cho `400`, `413`, `415` để OpenAPI mô tả chính xác `ErrorResponse` và `code` tương ứng.

### 5.6. Đồng bộ Contract & Kiểm thử

- Chạy `python -m scripts.export_openapi` trong `backend/` để cập nhật `docs/openapi.json`.
- Cập nhật `docs/api-contract.md`:
  - Bảng mã lỗi mục 1: bổ sung `INVALID_MEDIA` (`400`), `INVALID_LESSON` (`400`), `MEDIA_TOO_LARGE` (`413`), `UNSUPPORTED_MEDIA_FORMAT` (`415`).
  - Mục 2 & 4.1: bổ sung `POST /lessons/upload` (`201`, `multipart/form-data`, liệt kê các form field và hành vi 1 bước).
- Chạy `npm run gen:api-types` trong `frontend/` để cập nhật `frontend/src/types/api.generated.ts`.
- Cập nhật `backend/tests/test_openapi_contract.py`: thêm `("post", "/api/v1/lessons/upload")` vào `SECURED_PATHS`, `BODY_PATHS` và test xác nhận route tài liệu hóa đầy đủ `201`, `400`, `413`, `415`, `422`.
- Bổ sung unit tests & API tests cho:
  - `media_validation.py` và đảm bảo toàn bộ test cũ của `LocalFileSource` vẫn xanh.
  - `LocalMediaStorage`: ghi atomic thành công, tạo thư mục `<owner_id>`, vượt quá `max_size_bytes` (không để tệp tạm/đích), file rỗng, path traversal bị chặn, `delete` idempotent.
  - `UploadLesson`: happy path (xác nhận `media_path` khớp `<owner_id>/<uuid>.<ext>`, `uow.commit()` được gọi và `IngestionMediaPreparer` đọc được), fail-fast không ghi đĩa (tên file xấu, extension sai, file rỗng, magic bytes sai, title toàn khoảng trắng), **rollback `uow.rollback()` + xóa ngay file khi `CreateLesson` hoặc `uow.commit()` ném lỗi** (lỗi domain lẫn lỗi DB/unexpected), và **không che exception gốc nếu `uow.rollback()` hoặc `storage.delete()` cũng lỗi**.
  - Endpoint `POST /api/v1/lessons/upload`: 201 với đầy đủ field (`title`, `language`, `level`, `tags` lặp nhiều lần), 201 với giá trị mặc định, 401 khi thiếu token, 400 (file rỗng, tên file độc hại, title trắng), 413 (vượt `max_upload_size_mb`), 415 (sai extension, giả mạo magic bytes), 422 (thiếu `file`/`title`, `tags` vượt `MAX_TAGS`, NUL byte), và xác minh rollback trên ổ đĩa thật khi repository ném lỗi.

---

## 6. Phần để builder tự quyết (Left to the Builder)

- Kích thước chunk đọc stream (đề xuất mặc định `64 * 1024` bytes) và quy ước đặt tên tệp tạm trong `LocalMediaStorage`.
- Cấu trúc chi tiết tên file test và fixture cho unit/API tests upload.
- Câu chữ cụ thể trong docstring, log message (nhưng không được lộ đường dẫn máy chủ trong error message trả về client) và mô tả OpenAPI summary/description.
- Chi tiết xử lý `Form` với Pydantic/FastAPI sao cho `tags` rỗng khi không gửi và vượt `MAX_TAGS` trả `422 VALIDATION_ERROR` khớp `test_openapi_contract.py`.
