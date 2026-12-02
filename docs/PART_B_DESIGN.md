# Thiết kế phần B — M2 Media Ingestion

Tài liệu pattern của **B** theo mục 8.3 của `PLAN_Dictation_App.md`: ba pattern
**Factory, Adapter, Template Method**. Sơ đồ lớp nằm ở
[diagrams/class-diagrams-patterns.md](diagrams/class-diagrams-patterns.md) mục
#4, #5, #6.

**Trạng thái code trong repo**

| Pattern | Trạng thái |
|---|---|
| Factory (`MediaSourceFactory`) | **đã làm**, đăng ký trong `app/container.py` |
| Adapter (`LocalFileSource`) | **đã làm** (PR #11 → #38), có validate, hash, giới hạn kích thước |
| Adapter YouTube / FFmpeg / caption | **chưa làm** — tuần 4 |
| Template Method (khung `ingest`) | **thiết kế, chưa code** — chỉ nâng lên lớp cơ sở khi có nguồn thứ hai |

Phần này viết thẳng cả cái đã làm và cái chưa, để báo cáo không nói quá về code.

---

## 0. Phạm vi của B

| Nhóm | File |
|---|---|
| Port | `app/domain/ports/media_source.py` (`MediaSource`, `MediaFile`, `MediaMetadata`) |
| Factory | `app/application/factory.py` |
| Adapter | `app/infrastructure/adapters/sources/local_file_source.py` |
| Domain service | `app/domain/services/media_hash.py` |
| Value object | `app/domain/value_objects/source_type.py` |
| Lỗi domain | `app/domain/exceptions/ingestion.py` |
| Test | `backend/tests/unit/ingestion/*` |

Chức năng M2 theo kế hoạch: nhập URL YouTube / upload file (mp3, wav, mp4, m4a),
kiểm tra hợp lệ (định dạng, kích thước, thời lượng), lấy caption có sẵn nếu có,
chống trùng bằng băm media.

---

## 1. Factory

### Vấn đề
Mục tiêu kiến trúc số 1 của đồ án là **Extensibility**: thêm `PodcastSource` chỉ
bằng một class mới, không sửa code lõi. Nếu `SubmitMediaJob` chứa
`if kind == "youtube": ... elif kind == "local_file": ...` thì mỗi nguồn mới là
một lần sửa code nghiệp vụ, trái Open/Closed.

### Cách giải
`MediaSourceFactory` giữ một **registry** `dict[str, SourceBuilder]`:

- `register(kind, builder)` được gọi **ở composition root**
  (`app/container.py`), không ở trong factory;
- `create(kind, *args, **kwargs)` chỉ tra bảng rồi gọi builder;
- `kind` lạ → `UnsupportedSourceError` (map ra **501 Not Implemented** trong
  `STATUS_BY_ERROR` của A, vì nguồn đó là hợp lệ về nghiệp vụ nhưng hệ thống
  chưa cài), kèm danh sách kind đang hỗ trợ.

```python
# app/container.py
factory.register(
    SourceType.LOCAL_FILE,
    functools.partial(LocalFileSource, max_size_bytes=settings.max_upload_size_mb * 1024 * 1024),
)
```

### Bốn chi tiết cố ý

1. **Builder là `Callable[..., MediaSource]`, không phải `type[MediaSource]`.**
   Nhờ đó cấu hình riêng của từng nguồn (`max_size_bytes`, sau này `api_key`,
   `cookies_file`) được "gắn sẵn" bằng `functools.partial` tại nơi có `Settings`.
   Factory không bao giờ phải biết nguồn nào cần tham số gì.
2. **Chuẩn hóa `kind`** (`strip().lower()`) ở cả `register`, `create` và
   `is_registered`, nên `"YouTube"`, `" youtube "` và `"youtube"` là một.
3. **Đăng ký trùng là lỗi, không phải ghi đè.** `register` ném `ValueError` khi
   `kind` đã có. Ghi đè im lặng là loại bug cực khó tìm khi hai module cùng
   đăng ký.
4. **Factory là instance, không phải class-level registry.** Mỗi app/test có
   factory riêng, nên test không rò rỉ đăng ký sang nhau — khác với
   `ScoringStrategyRegistry` của D (cố tình dùng class-level + auto-discovery).

`SourceType` là `StrEnum` (`LOCAL_FILE`, `YOUTUBE`, `PODCAST`) dùng chung với
`Lesson`, nên "nguồn của bài học" và "kind của factory" không bao giờ lệch chữ.

Test: `tests/unit/ingestion/test_factory.py`,
`tests/unit/ingestion/test_source_type_migration.py`.

---

## 2. Adapter

### Vấn đề
Domain không được biết filesystem, `yt-dlp` hay FFmpeg. Và quan trọng hơn: use
case không được phải bắt `OSError`.

### Cách giải
`LocalFileSource` cài đặt `MediaSource` và **dịch mọi lỗi của thế giới bên ngoài
sang lỗi domain**:

| Lỗi thật | Lỗi domain | HTTP |
|---|---|---|
| `FileNotFoundError`, file không tồn tại / không phải file | `MediaNotFoundError` | 404 |
| `OSError` khác khi đọc | `MediaUnreadableError` | 500 |
| Kích thước vượt `max_size_bytes` | `MediaTooLargeError` | 413 |
| File rỗng, tên file có `/`, `\`, `\0`, `.`, `..`, hoặc không có phần tên | `InvalidMediaError` | 400 |
| Đuôi file không thuộc mp3/wav/mp4/m4a, hoặc header không khớp đuôi | `UnsupportedMediaFormatError` | 415 |

Status cụ thể nằm trong `STATUS_BY_ERROR` của A
(`api/middleware/error_handlers.py`).

### Những cái bẫy đã xử lý — đây là phần nên nói khi vấn đáp

- **Không tin phần mở rộng file.** `_has_valid_magic_bytes` kiểm 16 byte đầu:
  `ID3` hoặc frame sync `0xFF 0xEx` cho mp3, `RIFF....WAVE` cho wav, `ftyp` ở
  offset 4 cho mp4/m4a. Đổi tên `virus.exe` thành `lesson.mp3` vẫn bị chặn.
- **Tên file là dữ liệu từ người dùng, nên được validate riêng.**
  `_validate_filename` chặn path traversal (`../../etc/passwd`) và NUL byte
  trước khi tách đuôi.
- **TOCTOU giữa `stat()` và `read()`.** Kiểm `st_size` rồi mới đọc là không đủ:
  file có thể lớn lên giữa hai lời gọi. Vì vậy
  - `_read_bytes_sync` đọc `max_size_bytes + 1` byte rồi so sánh, không đọc cả
    file;
  - `_compute_hash_sync` bọc stream trong `_BoundedBinaryReader`, cắt đúng ngưỡng
    trong lúc băm.
  Hai lỗi này đã được sửa riêng trong các commit `fix(ingestion)` của PR #38.
- **Băm mà không nạp cả file vào RAM.** `compute_media_sha256` nhận bytes **hoặc**
  một binary stream, băm theo chunk 1 MB, và **giữ nguyên vị trí con trỏ** của
  stream seekable để bước lưu trữ sau đó đọc được từ cùng offset.
- **I/O chặn không được chạy trên event loop.** Mọi lời gọi filesystem đi qua
  `asyncio.to_thread`, nên API vẫn non-blocking — chính mục tiêu kiến trúc số 2.
- **Một adapter, hai nguồn dữ liệu.** `LocalFileSource` nhận **hoặc** `file_path`
  **hoặc** `content` (bytes từ upload), và từ chối khi đưa cả hai hoặc không đưa
  gì. Nhờ vậy API xử lý upload không cần ghi file tạm chỉ để dùng adapter.
- **`compute_hash()` không nằm trong port.** Đây là tiện ích của adapter cho
  việc chống trùng; đưa vào `MediaSource` sẽ buộc mọi nguồn tương lai phải cài
  một thứ không phải ai cũng làm được (ví dụ stream podcast).

Test: `tests/unit/ingestion/test_local_file_source.py`,
`test_validation.py`, `test_media_hash.py`. Coverage của
`local_file_source.py` hiện **98%**.

---

## 3. Template Method

### Trạng thái
**Chưa có trong code.** Hiện chỉ có một nguồn, nên `LocalFileSource` tự cài
`get_media()`/`get_metadata()`. Nâng khung lên lớp cơ sở ngay bây giờ sẽ là một
lớp trừu tượng có đúng một lớp con — tức là phức tạp mà không mua được gì. Khung
dưới đây là thiết kế đã chốt, sẽ code cùng `YouTubeSource` ở tuần 4.

### Vấn đề
Mọi nguồn media đều phải: validate đầu vào → lấy dữ liệu → tách và chuẩn hóa
audio (16 kHz mono) → đọc metadata. **Thứ tự đó không được phép khác nhau giữa
các nguồn**, nếu không mỗi nguồn sẽ "quên" một bước theo một cách riêng.

### Cách giải
`BaseIngestSource.ingest()` là template method giữ khung thuật toán; lớp con chỉ
override `_fetch()`:

```python
class BaseIngestSource(ABC):
    async def ingest(self) -> IngestedMedia:      # template method — KHÔNG override
        await self._validate()
        media = await self._fetch()               # hook bắt buộc
        audio = await self._extract_audio(media)  # hook có mặc định
        return IngestedMedia(audio, await self._probe_metadata(audio))

    @abstractmethod
    async def _fetch(self) -> MediaFile: ...
```

| Lớp con | `_fetch()` làm gì |
|---|---|
| `LocalFileIngestSource` | đọc file trên đĩa hoặc bytes đã upload |
| `YouTubeIngestSource` | `yt-dlp` tải audio; thử `_try_captions()` trước để tiết kiệm Whisper |
| `PodcastIngestSource` | tải enclosure từ RSS |

**Điều phân biệt Template Method với kế thừa thường:** lớp con không được override
`ingest()`. Ba thứ nằm ở lớp cơ sở vì chúng là *chính sách của hệ thống*, không
phải của từng nguồn: giới hạn thời lượng media, chuẩn hóa 16 kHz mono (yêu cầu
của Whisper), và việc luôn đọc metadata **sau** khi chuẩn hóa.

### Vì sao Factory + Template Method không trùng nhau
Hai pattern trả lời hai câu hỏi khác nhau:
- Factory: *chọn* lớp nào theo `kind` lúc chạy;
- Template Method: *các lớp đó chạy theo cùng một khung* nào.
Bỏ Factory thì phải `if` ở use case. Bỏ Template Method thì mỗi nguồn tự quyết
thứ tự các bước, và bug "quên chuẩn hóa audio" chỉ lộ ra ở nguồn thứ ba.

---

## 4. Hợp đồng với các thành viên khác

| Với ai | Nội dung | Trạng thái |
|---|---|---|
| **C** | B trả `MediaFile` đã chuẩn hóa 16 kHz mono + caption nếu có; đơn vị thời gian là **giây**; C dùng `FakeMediaSource` tới khi B xong | cần chốt khi tích hợp |
| **C** | Giới hạn thời lượng media: PLAN ghi ≤ 15 phút, C đề xuất 10 phút | **chưa chốt** |
| **C** | API và worker là hai container, Compose **chưa chia sẻ thư mục media** → phải thống nhất storage key hay volume dùng chung | **chưa chốt — chặn tích hợp** |
| **A** | `max_size_bytes` lấy từ `Settings.max_upload_size_mb`; lỗi media map sẵn trong `STATUS_BY_ERROR` | **đã làm** |
| **E** | Trang tạo bài học (form URL/upload + kiểm tra hợp lệ) do B làm giúp E theo mục 5 của PLAN; danh sách định dạng và giới hạn kích thước phải khớp `ALLOWED_MIME_TYPES` | đang làm (`CreateLessonPage.tsx`) |
| **C/A** | Băm media để chống trùng: `compute_media_sha256` là nguồn sự thật; khóa cache transcript của A băm *nội dung*, nên hai khóa này độc lập nhau | **đã làm** |

---

## 5. Việc còn lại của B

1. `YtDlpAdapter` + `CaptionAdapter` — ưu tiên lấy caption có sẵn (giảm rủi ro
   Whisper chậm, và giảm rủi ro pháp lý đã nêu ở mục 1.4 của PLAN).
2. `FFmpegAdapter` — tách audio, chuẩn hóa 16 kHz mono.
3. Nâng khung `ingest()` lên `BaseIngestSource` (Template Method) cùng lúc có
   nguồn thứ hai.
4. `PodcastSource` ở tuần 10 làm bằng chứng Open/Closed cho buổi demo.
5. Kiểm tra **thời lượng** thật (hiện `duration_seconds` do caller truyền vào,
   chưa đọc từ file) — việc này cần FFprobe nên đi cùng `FFmpegAdapter`.

Số liệu coverage: [test-coverage-report.md](test-coverage-report.md).
