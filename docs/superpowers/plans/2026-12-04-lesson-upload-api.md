# Lesson Upload API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the single-step `POST /api/v1/lessons/upload` (`multipart/form-data`) endpoint for Member B Part 4 with fail-fast media validation, atomic owner-scoped local storage, guaranteed rollback on lesson creation or commit failure, and full OpenAPI/contract/TypeScript synchronization.

**Architecture:** Extract pure media validation helpers (`domain/services/media_validation.py`) shared with `LocalFileSource`, introduce `MediaStoragePort` (`application/ports/media_storage.py`) backed by atomic `LocalMediaStorage` (`infrastructure/storage/local_media_storage.py`), and orchestrate upload + `CreateLesson` + `UnitOfWork.commit()` + rollback cleanup in `UploadLesson` (`application/use_cases/upload_lesson.py`). Keep `POST /api/v1/lessons/upload` in `api/endpoints/lessons.py` thin and leave `manage_lessons.py` untouched.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, `python-multipart`, SQLAlchemy async (`UnitOfWork`), `pytest` + `pytest-asyncio`, `ruff`, Node 24 + `openapi-typescript`.

**Spec:** `docs/superpowers/specs/2026-12-04-lesson-upload-api-design.md`

## Global Constraints

- Base branch: merge both `origin/fix/issue-49-media-source-checks` (PR #54) and `origin/develop` into `feature/ingestion-api` up front; do not modify `backend/app/application/use_cases/manage_lessons.py`.
- Allowed media extensions & magic bytes: `mp3` (`ID3` or MPEG frame sync `0xFF` + `(b1 & 0xE0) == 0xE0`), `wav` (`RIFF....WAVE`), `mp4` and `m4a` (`....ftyp`). Ignore part `Content-Type` header.
- Error envelope: `{"detail": {"code": ..., "message": ...}}` (plus `fields` on `422 VALIDATION_ERROR`). Status mapping: `InvalidMediaError` → `400`, `InvalidLessonError` → `400`, `MediaTooLargeError` → `413`, `UnsupportedMediaFormatError` → `415`, `RequestValidationError` → `422`, unexpected storage `OSError` → `500 INTERNAL_ERROR` without leaking server paths.
- Never buffer an unbounded upload into RAM (`await file.read()`); read fixed-size chunks bounded by `max_upload_size_mb * 1024 * 1024`. Pre-parse Starlette `/tmp` spooling limit is out of scope.
- Never let client filename reach disk except the validated lowercase extension via `issue_local_media_path(owner_id, ext)`.
- Never mask the original exception if `uow.rollback()` or `storage.delete()` fails during rollback.
- Non-goals: no synchronous FFmpeg, no `docker-compose.yml` changes, no frontend code changes beyond `frontend/src/types/api.generated.ts`.
- CI gates: `ruff check .`, `ruff format --check .`, `pytest`, `python -m scripts.export_openapi --check`, frontend `lint`, `test`, `build`, and clean `gen:api-types` diff.
- On Windows PowerShell in this workspace, invoke Python via `backend/.venv/Scripts/python.exe` (or `pytest.exe`/`ruff.exe`) and npm via `npm.cmd`.

## Review Focus

1. **Multipart `tags` edge cases (omitted vs repeated `tags=a&tags=b` vs empty `tags=""` vs > `MAX_TAGS = 10`):** Omitting `tags` must default to `[]` (`201`), repeated `tags=news&tags=ielts` must save `["news", "ielts"]` (`201`), sending `tags=""` or 11 tags must return `422 VALIDATION_ERROR` with `fields`. *(Pinned in Task 5.)*
2. **Magic bytes split across tiny stream chunks (e.g., 2-byte chunks):** Accumulating fewer than `HEADER_READ_BYTES` (16 bytes) before validating would falsely reject valid WAV (12 bytes) or MP4/M4A (8 bytes), or drop/duplicate prefix bytes when persisting. Must buffer up to 16 bytes across chunks, validate, and write the exact original byte stream. *(Pinned in Task 4.)*
3. **Exact `max_size_bytes` boundary (`limit` vs `limit + 1`):** A file of exactly `max_size_bytes` must succeed (`201`), while `max_size_bytes + 1` must fail with `413 MEDIA_TOO_LARGE` and leave zero temp or final files under `media_storage_path`. *(Pinned in Tasks 3 and 5.)*
4. **Mismatched HTTP part `Content-Type` header:** Valid `.mp3`/`.m4a` uploaded with `Content-Type: application/octet-stream` must succeed (`201`), while plain text uploaded as `song.mp3` with `Content-Type: audio/mpeg` must fail with `415 UNSUPPORTED_MEDIA_FORMAT`. *(Pinned in Task 5.)*
5. **Failure at DB `COMMIT` time & rollback failure resilience:** When `uow.commit()` raises after `CreateLesson.execute()` succeeds, `UploadLesson` must call `uow.rollback()` and `storage.delete(relative_path)` leaving zero orphan files; and if `storage.delete()` or `uow.rollback()` also raises, the original exception must propagate unmasked. *(Pinned in Tasks 4 and 5.)*

---

### Task 1: Sync Branch Base, Clean Up `router.py`, and Add `python-multipart`

**Files:**
- Modify: `backend/app/api/router.py`
- Modify: `backend/requirements.txt`
- Verify: `backend/app/domain/services/media_source_guard.py`, `backend/app/application/use_cases/manage_lessons.py`, `backend/tests/test_create_lesson_media_source.py`

**Interfaces:**
- Produces (from merged PR #54):
  - `issue_local_media_path(owner_id: object, extension: str) -> str` in `app.domain.services.media_source_guard`
  - `validate_owned_media_path(owner_id: object, media_path: str) -> str` in `app.domain.services.media_source_guard`
  - `CreateLesson.execute(command: CreateLessonCommand) -> Lesson` validating `local_file` paths via `validate_owned_media_path`

- [ ] **Step 1: Merge `origin/fix/issue-49-media-source-checks` and `origin/develop` into `feature/ingestion-api`**

Run:
```powershell
git merge origin/fix/issue-49-media-source-checks --no-edit
git merge origin/develop --no-edit
```
If merge conflicts arise, keep:
- All PR #54 security changes (`media_source_guard.py`, `manage_lessons.py`, `schemas/lessons.py`, `ingestion_media_preparer.py`, `test_create_lesson_media_source.py`)
- All `feature/youtube-adapter` / `feature/ffmpeg-adapter` additions (`container.py`, `error_handlers.py`, `domain/exceptions/ingestion.py`, `domain/ports/`, `domain/services/ingestion_template.py`, `infrastructure/adapters/`, `tests/unit/ingestion/`)
- All `origin/develop` additions (`stats` router/endpoints/tests, `m3-segmentation`, latest `docs/openapi.json`, `frontend/src/types/api.generated.ts`, `test_openapi_contract.py`).

- [ ] **Step 2: Clean up broken `ingestion` router import in `backend/app/api/router.py`**

Remove `from app.api.endpoints import health, ingestion` and `api_router.include_router(ingestion.router)` so `api_router` registers only existing endpoint routers (including `develop`'s `stats` router if present).

- [ ] **Step 3: Add `python-multipart>=0.0.20` to `backend/requirements.txt` and install in venv**

Append `python-multipart>=0.0.20` to `backend/requirements.txt`, then install it in `backend/.venv`:
```powershell
backend\.venv\Scripts\python.exe -m pip install "python-multipart>=0.0.20"
```

- [ ] **Step 4: Verify baseline tests, lint, and OpenAPI contract pass**

Run (from `backend/`):
```powershell
..\backend\.venv\Scripts\ruff.exe check .
..\backend\.venv\Scripts\pytest.exe tests/test_create_lesson_media_source.py tests/test_openapi_contract.py -v
..\backend\.venv\Scripts\python.exe -m scripts.export_openapi --check
```
Expected: All PASS, `docs/openapi.json is up to date`.

- [ ] **Step 5: Commit branch sync and dependency setup**

Commit any merge resolution, `router.py` cleanup, and `requirements.txt` update:
```powershell
git add backend/app/api/router.py backend/requirements.txt
git commit -m "chore(ingestion): clean up router import and add python-multipart"
```

---

### Task 2: Extract Shared Pure Media Validation (`media_validation.py`) and Refactor `LocalFileSource`

**Files:**
- Create: `backend/app/domain/services/media_validation.py`
- Modify: `backend/app/infrastructure/adapters/sources/local_file_source.py:30-175`
- Test: `backend/tests/unit/ingestion/test_media_validation.py`

**Interfaces:**
- Consumes: `ALLOWED_MEDIA_MIME_TYPES` from `app.domain.ports.media_source`; `InvalidMediaError`, `UnsupportedMediaFormatError` from `app.domain.exceptions`.
- Produces (in `app.domain.services.media_validation`):
  - `HEADER_READ_BYTES: int = 16`
  - `validate_media_filename(filename: str) -> str`
  - `extract_media_format(filename: str) -> str`
  - `has_valid_magic_bytes(fmt: str, header: bytes) -> bool`
  - `validate_media_magic_bytes(fmt: str, header: bytes) -> None`

- [ ] **Step 1: Write failing unit tests in `backend/tests/unit/ingestion/test_media_validation.py`**

Cover:
```python
def test_validate_media_filename_accepts_safe_name() -> None: ...
@pytest.mark.parametrize("name", ["", ".", "..", "a/b.mp3", "a\\b.mp3", "../evil.mp3", "bad\x00.mp3"])
def test_validate_media_filename_rejects_unsafe_names(name: str) -> None: ...  # raises InvalidMediaError

@pytest.mark.parametrize(("name", "expected"), [("talk.mp3", "mp3"), ("CLIP.WAV", "wav"), ("v.mp4", "mp4"), ("a.M4A", "m4a")])
def test_extract_media_format_normalizes_allowed_extensions(name: str, expected: str) -> None: ...
@pytest.mark.parametrize("name", ["noext", "doc.txt", "archive.ogg"])
def test_extract_media_format_rejects_missing_or_unsupported_extension(name: str) -> None: ...  # raises UnsupportedMediaFormatError
@pytest.mark.parametrize("name", [".mp3", "   .mp3"])
def test_extract_media_format_rejects_empty_stem(name: str) -> None: ...  # raises InvalidMediaError

@pytest.mark.parametrize(("fmt", "header"), [
    ("mp3", b"ID3\x04\x00\x00\x00\x00\x00\x00"),
    ("mp3", b"\xff\xfb\x90\x00"),
    ("wav", b"RIFF\x24\x00\x00\x00WAVEfmt "),
    ("mp4", b"\x00\x00\x00\x18ftypmp42"),
    ("m4a", b"\x00\x00\x00\x20ftypM4A "),
])
def test_validate_media_magic_bytes_accepts_matching_headers(fmt: str, header: bytes) -> None: ...
@pytest.mark.parametrize(("fmt", "header"), [
    ("mp3", b"RIFF\x24\x00\x00\x00WAVEfmt "),
    ("wav", b"RIFF\x24\x00\x00\x00AVI "),
    ("wav", b"RIFF\x24\x00"),
    ("mp4", b"not-an-mp4-file"),
    ("m4a", b"\x00\x00\x00ftyp"),
    ("ogg", b"OggS\x00\x02"),
])
def test_validate_media_magic_bytes_rejects_mismatched_or_truncated_headers(fmt: str, header: bytes) -> None: ...  # raises UnsupportedMediaFormatError
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `backend/`): `..\backend\.venv\Scripts\pytest.exe tests/unit/ingestion/test_media_validation.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.domain.services.media_validation'`).

- [ ] **Step 3: Implement `backend/app/domain/services/media_validation.py` and delegate from `LocalFileSource`**

Implement `HEADER_READ_BYTES = 16`, `validate_media_filename`, `extract_media_format`, `has_valid_magic_bytes`, and `validate_media_magic_bytes` matching exact rules and error messages of `LocalFileSource`. Update `LocalFileSource` to import and call them (keeping `_has_valid_magic_bytes` aliased if any existing unit test imports it directly — check with `git grep _has_valid_magic_bytes`).

- [ ] **Step 4: Run tests to verify green**

Run (from `backend/`):
```powershell
..\backend\.venv\Scripts\pytest.exe tests/unit/ingestion/test_media_validation.py tests/unit/ingestion/test_local_file_source.py tests/unit/ingestion/test_validation.py -v
```
Expected: All PASS.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/domain/services/media_validation.py backend/app/infrastructure/adapters/sources/local_file_source.py backend/tests/unit/ingestion/test_media_validation.py
git commit -m "refactor(ingestion): extract shared pure media validation helpers"
```

---

### Task 3: Add `MediaStoragePort`, `LocalMediaStorage`, and `FakeMediaStorage`

**Files:**
- Create: `backend/app/application/ports/media_storage.py`
- Create: `backend/app/infrastructure/storage/local_media_storage.py`
- Create: `backend/tests/fakes/fake_media_storage.py`
- Test: `backend/tests/unit/ingestion/test_local_media_storage.py`

**Interfaces:**
- Consumes: `InvalidMediaError`, `MediaTooLargeError` from `app.domain.exceptions`.
- Produces:
  - `MediaStoragePort(ABC)` in `app.application.ports.media_storage`:
    - `async def save_stream(self, relative_path: str, chunks: AsyncIterator[bytes], *, max_size_bytes: int) -> int`
    - `async def delete(self, relative_path: str) -> None`
  - `LocalMediaStorage(MediaStoragePort)` in `app.infrastructure.storage.local_media_storage`:
    - `__init__(self, media_root: Path) -> None`
  - `FakeMediaStorage(MediaStoragePort)` in `tests.fakes.fake_media_storage`:
    - In-memory map `files: dict[str, bytes]`, `deleted_paths: list[str]`, optional `fail_delete_with: Exception | None = None` for rollback resilience tests.

- [ ] **Step 1: Write failing unit tests in `backend/tests/unit/ingestion/test_local_media_storage.py`**

Cover:
```python
async def test_save_stream_writes_file_atomically_inside_owner_folder(tmp_path: Path) -> None: ...  # returns exact byte count, no temp files remain
async def test_save_stream_allows_exact_max_size_boundary(tmp_path: Path) -> None: ...  # len == max_size_bytes succeeds
async def test_save_stream_rejects_oversized_stream_and_leaves_no_temp_or_target_file(tmp_path: Path) -> None: ...  # len == max_size_bytes + 1 raises MediaTooLargeError, tmp_path has 0 files
async def test_save_stream_rejects_empty_stream_and_leaves_no_file(tmp_path: Path) -> None: ...  # raises InvalidMediaError, 0 files
async def test_save_stream_cleans_up_temp_file_when_chunk_iterator_raises(tmp_path: Path) -> None: ...  # propagates error, 0 files remain
@pytest.mark.parametrize("bad_path", ["", "/etc/passwd", "../escape.mp3", "owner/../other/a.mp3", "owner\\a.mp3", "owner/a\x00.mp3", "."])
async def test_save_stream_and_delete_reject_paths_escaping_media_root(tmp_path: Path, bad_path: str) -> None: ...  # raises InvalidMediaError("The media path is not allowed")
async def test_delete_removes_existing_file_and_is_idempotent(tmp_path: Path) -> None: ...  # deleting twice succeeds without error
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `backend/`): `..\backend\.venv\Scripts\pytest.exe tests/unit/ingestion/test_local_media_storage.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `MediaStoragePort`, `LocalMediaStorage`, and `FakeMediaStorage`**

- `LocalMediaStorage`: resolve `media_root` once; validate `relative_path` has no `\`, `\x00`, is not absolute, and `(media_root / relative_path).resolve()` is strictly relative to `media_root` (not equal to `media_root`).
- In `save_stream`: validate `max_size_bytes > 0`; create parent directory (`target.parent.mkdir(parents=True, exist_ok=True)`); write chunks to a unique hidden temp file in `target.parent` (e.g., `f".{target.name}.{uuid.uuid4().hex}.tmp"`) using `asyncio.to_thread`; enforce `total <= max_size_bytes` before writing exceeding bytes; require `total > 0`; on success `os.replace(tmp_path, target)`; on any `BaseException` close handle and `tmp_path.unlink(missing_ok=True)` before re-raising.
- In `delete`: resolve target via `_resolve_target` and `await asyncio.to_thread(target.unlink, missing_ok=True)`.
- Implement `FakeMediaStorage` enforcing the same `max_size_bytes` and empty-stream checks so use-case unit tests run fast without disk I/O.

- [ ] **Step 4: Run tests to verify green**

Run (from `backend/`): `..\backend\.venv\Scripts\pytest.exe tests/unit/ingestion/test_local_media_storage.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/application/ports/media_storage.py backend/app/infrastructure/storage/local_media_storage.py backend/tests/fakes/fake_media_storage.py backend/tests/unit/ingestion/test_local_media_storage.py
git commit -m "feat(ingestion): add MediaStoragePort and atomic LocalMediaStorage"
```

---

### Task 4: Implement `UploadLesson` Use Case with Fail-Fast Validation and Rollback

**Files:**
- Create: `backend/app/application/use_cases/upload_lesson.py`
- Test: `backend/tests/unit/ingestion/test_upload_lesson.py`

**Interfaces:**
- Consumes:
  - `CreateLesson`, `CreateLessonCommand` from `app.application.use_cases.manage_lessons`
  - `MediaStoragePort` from `app.application.ports.media_storage`
  - `UnitOfWork` from `app.application.ports.unit_of_work`
  - `issue_local_media_path` from `app.domain.services.media_source_guard`
  - `HEADER_READ_BYTES`, `extract_media_format`, `validate_media_magic_bytes` from `app.domain.services.media_validation`
  - `LessonLevel`, `SourceType` value objects; `InvalidLessonError`, `InvalidMediaError`, `MediaTooLargeError`
- Produces (in `app.application.use_cases.upload_lesson`):
  - `@dataclass(frozen=True) class UploadLessonCommand`: `user_id: UUID`, `title: str`, `filename: str`, `chunks: AsyncIterator[bytes]`, `language: str = "en"`, `level: LessonLevel | None = None`, `tags: list[str] = field(default_factory=list)`
  - `class UploadLesson`:
    - `__init__(self, create_lesson: CreateLesson, storage: MediaStoragePort, uow: UnitOfWork, *, max_size_bytes: int) -> None`
    - `async def execute(self, command: UploadLessonCommand) -> Lesson`

- [ ] **Step 1: Write failing unit tests in `backend/tests/unit/ingestion/test_upload_lesson.py`**

Cover:
```python
async def test_upload_lesson_persists_media_creates_draft_lesson_and_commits() -> None: ...  # checks source_type=LOCAL_FILE, status=DRAFT, media_path starts with "<owner_id>/", uow.commits == 1, storage.files[lesson.media_path] == payload
async def test_upload_lesson_handles_magic_bytes_split_across_tiny_chunks() -> None: ...  # 2-byte chunks for WAV and MP4; validates and stores exact full payload without loss/duplication
async def test_upload_lesson_rejects_blank_title_before_touching_storage() -> None: ...  # InvalidLessonError, storage.files == {}, uow.commits == 0
async def test_upload_lesson_rejects_unsafe_filename_and_bad_extension_before_storage() -> None: ...  # InvalidMediaError / UnsupportedMediaFormatError, storage.files == {}
async def test_upload_lesson_rejects_empty_and_spoofed_magic_bytes_before_storage() -> None: ...  # InvalidMediaError / UnsupportedMediaFormatError, storage.files == {}
async def test_upload_lesson_rejects_prefix_over_tiny_max_size_before_storage() -> None: ...  # max_size_bytes=8 with 20-byte chunk -> MediaTooLargeError, storage.files == {}
async def test_upload_lesson_deletes_file_and_rolls_back_when_create_lesson_fails() -> None: ...  # repo.save raises RuntimeError -> propagates, storage.files == {}, storage.deleted_paths == [path], uow.rollbacks == 1
async def test_upload_lesson_deletes_file_and_rolls_back_when_uow_commit_fails() -> None: ...  # uow.commit raises RuntimeError -> propagates, storage.files == {}, uow.rollbacks == 1
async def test_upload_lesson_preserves_original_error_when_rollback_or_delete_fails() -> None: ...  # storage.delete raises OSError during CreateLesson failure -> original CreateLesson error propagates
async def test_uploaded_lesson_is_accepted_by_local_storage_and_ingestion_media_preparer(tmp_path: Path) -> None: ...  # end-to-end compatibility check with LocalMediaStorage + IngestionMediaPreparer
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `backend/`): `..\backend\.venv\Scripts\pytest.exe tests/unit/ingestion/test_upload_lesson.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.application.use_cases.upload_lesson'`).

- [ ] **Step 3: Implement `backend/app/application/use_cases/upload_lesson.py`**

Implement `UploadLessonCommand` and `UploadLesson` following the exact 7-step flow in spec Section 5.4:
1. Check `if not command.title.strip(): raise InvalidLessonError("A lesson needs a title")` (also validate `max_size_bytes > 0` in `__init__`).
2. `fmt = extract_media_format(command.filename)`.
3. Accumulate chunks into `prefix = bytearray()` until `len(prefix) >= HEADER_READ_BYTES` or stream ends; if `len(prefix) > self._max_size_bytes` raise `MediaTooLargeError`; if `len(prefix) == 0` raise `InvalidMediaError("Media file cannot be empty")`; call `validate_media_magic_bytes(fmt, bytes(prefix[:HEADER_READ_BYTES]))`.
4. `relative_path = issue_local_media_path(command.user_id, fmt)`.
5. Chain `bytes(prefix)` followed by remaining items from `command.chunks` into an async generator and call `await self._storage.save_stream(relative_path, stream, max_size_bytes=self._max_size_bytes)`.
6. Inside `try:`: call `lesson = await self._create_lesson.execute(CreateLessonCommand(..., source_type=SourceType.LOCAL_FILE, media_path=relative_path, ...))`, then `await self._uow.commit()`, then `return lesson`.
7. Inside `except BaseException:`: run `await self._uow.rollback()` inside `try/except Exception` (log warning) and `await self._storage.delete(relative_path)` inside `try/except Exception` (log warning with `relative_path`), then `raise`.

- [ ] **Step 4: Run tests to verify green**

Run (from `backend/`): `..\backend\.venv\Scripts\pytest.exe tests/unit/ingestion/test_upload_lesson.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/application/use_cases/upload_lesson.py backend/tests/unit/ingestion/test_upload_lesson.py
git commit -m "feat(ingestion): add UploadLesson use case with fail-fast validation and rollback"
```

---

### Task 5: Wire DI and Expose `POST /api/v1/lessons/upload`

**Files:**
- Modify: `backend/app/container.py`
- Modify: `backend/app/api/dependencies/lessons.py`
- Modify: `backend/app/api/schemas/errors.py`
- Modify: `backend/app/api/endpoints/lessons.py`
- Test: `backend/tests/test_lesson_upload_api.py`

**Interfaces:**
- Consumes:
  - `MediaStoragePort` (`app.application.ports.media_storage`), `LocalMediaStorage` (`app.infrastructure.storage.local_media_storage`)
  - `UploadLesson`, `UploadLessonCommand` (`app.application.use_cases.upload_lesson`)
  - `UnitOfWorkDep` (`app.api.dependencies.jobs`), `CreateLessonDep` (`app.api.dependencies.lessons`), `CurrentUserDep` (`app.api.dependencies.auth`)
  - `TitleText`, `LanguageText`, `TagText`, `MAX_TAGS`, `LessonLevel`, `LessonDetailResponse`
- Produces:
  - `get_media_storage(settings: Settings = SettingsDep) -> MediaStoragePort` & `MediaStorageDep` in `app.container`
  - `get_upload_lesson(...) -> UploadLesson` & `UploadLessonDep` in `app.api.dependencies.lessons`
  - `UPLOAD_ERROR_RESPONSES` (400, 413, 415) in `app.api.schemas.errors`
  - `POST /api/v1/lessons/upload` returning `201 LessonDetailResponse` in `app.api.endpoints.lessons`

- [ ] **Step 1: Write failing API tests in `backend/tests/test_lesson_upload_api.py`**

Build a `client_for(repository, tmp_path, *, max_upload_size_mb=50, uow=None, user_id=OWNER_ID)` fixture overriding `get_lesson_repository`, `get_unit_of_work`, `get_media_storage`, `get_settings` (with configured `media_storage_path=str(tmp_path)` and `max_upload_size_mb`), and `get_current_user`.

Cover:
```python
def test_upload_creates_draft_lesson_and_stores_file_with_all_fields(tmp_path: Path) -> None: ...  # file + title + language="vi" + level="B1" + repeated tags=["news", "ielts"] -> 201, file exists at tmp_path / media_path with identical bytes, uow.commits == 1
def test_upload_uses_defaults_when_optional_fields_and_tags_omitted(tmp_path: Path) -> None: ...  # only file + title -> 201, language=="en", level is None, tags==[]
def test_upload_accepts_valid_mp3_with_octet_stream_content_type(tmp_path: Path) -> None: ...  # Content-Type: application/octet-stream -> 201
def test_upload_requires_authentication() -> None: ...  # no auth override -> 401 INVALID_TOKEN
def test_upload_rejects_empty_file_and_unsafe_filenames_with_400(tmp_path: Path) -> None: ...  # 400 INVALID_MEDIA, 0 files in tmp_path
def test_upload_rejects_blank_title_with_400(tmp_path: Path) -> None: ...  # title="   " -> 400 INVALID_LESSON, 0 files in tmp_path
def test_upload_enforces_exact_max_upload_size_mb_boundary(tmp_path: Path) -> None: ...  # max_upload_size_mb=1: 1 MiB succeeds (201); 1 MiB + 1 byte -> 413 MEDIA_TOO_LARGE, 0 files left
def test_upload_rejects_unsupported_extension_and_spoofed_magic_bytes_with_415(tmp_path: Path) -> None: ...  # .txt and spoofed .mp3 sent as audio/mpeg -> 415 UNSUPPORTED_MEDIA_FORMAT, 0 files
@pytest.mark.parametrize("case", ["missing_file", "missing_title", "nul_in_title", "empty_tag", "too_many_tags"])
def test_upload_rejects_invalid_form_fields_with_422(tmp_path: Path, case: str) -> None: ...  # 422 VALIDATION_ERROR with detail.fields; too_many_tags sends 11 repeated tags
def test_upload_deletes_written_file_when_repository_or_commit_fails(tmp_path: Path) -> None: ...  # repo.save raises RuntimeError and separately uow.commit raises RuntimeError -> 500 INTERNAL_ERROR without leaking tmp_path, 0 files remain in tmp_path
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `backend/`): `..\backend\.venv\Scripts\pytest.exe tests/test_lesson_upload_api.py -v`
Expected: FAIL (`404`/`405` or `ImportError` for `get_media_storage`).

- [ ] **Step 3: Wire `container.py`, `api/dependencies/lessons.py`, `api/schemas/errors.py`, and `api/endpoints/lessons.py`**

- `backend/app/container.py`: add `get_media_storage(settings: Settings = SettingsDep) -> MediaStoragePort` returning `LocalMediaStorage(Path(settings.media_storage_path))` and `MediaStorageDep = Depends(get_media_storage)`; include in `__all__`.
- `backend/app/api/dependencies/lessons.py`: add `get_upload_lesson(create_lesson: CreateLessonDep, storage: Annotated[MediaStoragePort, MediaStorageDep], uow: UnitOfWorkDep, settings: Annotated[Settings, SettingsDep]) -> UploadLesson` with `max_size_bytes=settings.max_upload_size_mb * 1024 * 1024` and `UploadLessonDep`.
- `backend/app/api/schemas/errors.py`: add `UPLOAD_ERROR_RESPONSES` mapping `400` (`INVALID_MEDIA` / `INVALID_LESSON`), `413` (`MEDIA_TOO_LARGE`), and `415` (`UNSUPPORTED_MEDIA_FORMAT`) via `_error(...)`.
- `backend/app/api/endpoints/lessons.py`:
  - Declare `@router.post("/upload", response_model=LessonDetailResponse, status_code=status.HTTP_201_CREATED, summary="Upload a local media file and register a lesson", responses={**UPLOAD_ERROR_RESPONSES, **VALIDATION_RESPONSE})` **before** `/{lesson_id}` routes.
  - Form parameters:
    - `file: Annotated[UploadFile, File()]`
    - `title: Annotated[TitleText, Form()]`
    - `language: Annotated[LanguageText, Form()] = "en"`
    - `level: Annotated[LessonLevel | None, Form()] = None`
    - `tags: Annotated[list[TagText], Form(default_factory=list, max_length=MAX_TAGS)]` *(avoid mutable `= []` default per `ruff B006`; verify FastAPI accepts omitted `tags` → `[]`, repeated `tags=a&tags=b`, rejects `tags=""` and `> 10` tags with `422 VALIDATION_ERROR`, and generates clean OpenAPI `array[string]` schema — fall back to `list[TagText] | None = None` only if FastAPI `Form(default_factory=list)` misbehaves on omitted `tags`)*.
  - Stream `UploadFile` with an async generator reading `64 * 1024`-byte chunks (`while chunk := await file.read(UPLOAD_CHUNK_SIZE): yield chunk`) wrapped in `try / finally: await file.close()`, execute `UploadLesson`, return `_detail(lesson)`.

- [ ] **Step 4: Run tests to verify green**

Run (from `backend/`): `..\backend\.venv\Scripts\pytest.exe tests/test_lesson_upload_api.py tests/test_lessons_api.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```powershell
git add backend/app/container.py backend/app/api/dependencies/lessons.py backend/app/api/schemas/errors.py backend/app/api/endpoints/lessons.py backend/tests/test_lesson_upload_api.py
git commit -m "feat(lessons): add POST /api/v1/lessons/upload endpoint"
```

---

### Task 6: Synchronize OpenAPI Contract, Docs, Frontend Types, and Full Verification

**Files:**
- Modify: `backend/tests/test_openapi_contract.py`
- Modify: `docs/openapi.json`
- Modify: `docs/api-contract.md`
- Modify: `frontend/src/types/api.generated.ts`

**Interfaces:**
- Consumes: live FastAPI OpenAPI schema produced by `create_app().openapi()`.
- Produces: updated `docs/openapi.json`, `docs/api-contract.md`, `frontend/src/types/api.generated.ts`, and contract tests pinning `/api/v1/lessons/upload`.

- [ ] **Step 1: Add OpenAPI contract assertions in `backend/tests/test_openapi_contract.py`**

Add `("post", "/api/v1/lessons/upload")` to `SECURED_PATHS` and `BODY_PATHS`, and add:
```python
def test_uploading_a_lesson_documents_201_400_413_415_and_422() -> None:
    responses = schema()["paths"]["/api/v1/lessons/upload"]["post"]["responses"]
    for code in ("201", "400", "413", "415", "422"):
        assert code in responses, f"POST /lessons/upload does not document {code}"
```
Run `pytest tests/test_openapi_contract.py -v` and confirm PASS (and confirm `python -m scripts.export_openapi --check` currently FAILS because `docs/openapi.json` is stale).

- [ ] **Step 2: Export `docs/openapi.json`, update `docs/api-contract.md`, and regenerate `frontend/src/types/api.generated.ts`**

1. Run (from `backend/`): `..\backend\.venv\Scripts\python.exe -m scripts.export_openapi`
2. Update `docs/api-contract.md`:
   - Section 1 error table: add `400 INVALID_MEDIA`, `400 INVALID_LESSON`, `413 MEDIA_TOO_LARGE`, `415 UNSUPPORTED_MEDIA_FORMAT`.
   - Section 2 & 4.1: add `POST /lessons/upload` (`201`, `multipart/form-data`, form fields `file`, `title`, `language`, `level`, `tags`, 1-step creation of `local_file` draft lesson; note `POST /lessons` JSON refuses `local_file`).
3. Run (from `frontend/`): `npm.cmd run gen:api-types`

- [ ] **Step 3: Run full verification suite (verification-before-completion)**

Run every CI check fresh and inspect complete output:
```powershell
# Backend (from backend/)
..\backend\.venv\Scripts\ruff.exe check .
..\backend\.venv\Scripts\ruff.exe format --check .
..\backend\.venv\Scripts\pytest.exe
..\backend\.venv\Scripts\python.exe -m scripts.export_openapi --check

# Frontend (from frontend/)
npm.cmd run lint
npm.cmd run test
npm.cmd run build
npm.cmd run gen:api-types
git diff --exit-code -- src/types/api.generated.ts
```
Expected: All exit 0, zero lint/format/type/test failures, zero drift in `openapi.json` and `api.generated.ts`.

- [ ] **Step 4: Commit contract & docs synchronization**

```powershell
git add backend/tests/test_openapi_contract.py docs/openapi.json docs/api-contract.md frontend/src/types/api.generated.ts
git commit -m "docs(api): sync OpenAPI contract and generated types for POST /lessons/upload"
```
