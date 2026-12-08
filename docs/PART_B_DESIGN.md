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
| Adapter (`FFmpegAdapter`) | **đã làm** — `ffprobe` + `ffmpeg`, chuẩn hóa WAV 16 kHz mono |
| Adapter YouTube / caption | **chưa làm** (nhánh `feature/youtube-adapter` chưa mở PR) |
| Template Method (`MediaIngestionTemplate`) | **đã làm**, có test; **đã nối** vào worker qua `choose_preparer` ở `main()` (PR #76) |

Phần này viết thẳng cả cái đã làm và cái chưa, để báo cáo không nói quá về code.

---

## 0. Phạm vi của B

| Nhóm | File |
|---|---|
| Port | `app/domain/ports/media_source.py` (`MediaSource`, `MediaFile`, `MediaMetadata`), `app/domain/ports/audio_processor.py` (`AudioProcessorPort`, `ProcessedAudio`) |
| Factory | `app/application/factory.py` |
| Adapter | `app/infrastructure/adapters/sources/local_file_source.py`, `app/infrastructure/adapters/ffmpeg_adapter.py` |
| Template Method | `app/domain/services/ingestion_template.py` |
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
**Đã có trong code** (`app/domain/services/ingestion_template.py`) và có test
(`tests/unit/ingestion/test_template_method.py`). **Chưa chạy trong đường thật:**
`container.py` dựng sẵn `get_media_ingestion`, adapter `IngestionMediaPreparer`
của C đã nối được với nó, nhưng `build_worker` chưa truyền preparer thật nên
worker vẫn ở chế độ demo (`FakeMediaPreparer` + `FakeTranscriber`).

### Vấn đề
Mọi nguồn media đều phải: validate đầu vào → lấy dữ liệu → tách và chuẩn hóa
audio (16 kHz mono) → kiểm thời lượng thật. **Thứ tự đó không được phép khác
nhau giữa các nguồn**, nếu không mỗi nguồn sẽ "quên" một bước theo một cách riêng.

### Cách giải
`MediaIngestionTemplate.ingest(source)` là template method giữ khung thuật toán;
lớp con chỉ cài `fetch()`:

```python
class MediaIngestionTemplate(ABC):
    async def ingest(self, source: MediaSource) -> IngestedMedia:  # KHÔNG override
        metadata = await self.validate(source)        # định dạng, kích thước, thời lượng khai báo
        media = await self.fetch(source)              # hook bắt buộc
        self._validate_size(len(media.buffer))        # kích thước thật, không tin metadata
        content_hash = await asyncio.to_thread(compute_media_sha256, media.buffer)
        processed_audio = await self.extract_audio(media)   # hook có mặc định (16 kHz mono)
        self._validate_duration(processed_audio.duration_seconds)  # thời lượng thật
        return IngestedMedia(...)

    @abstractmethod
    async def fetch(self, source: MediaSource) -> MediaFile: ...


class StandardMediaIngestion(MediaIngestionTemplate):
    async def fetch(self, source: MediaSource) -> MediaFile:
        return await source.get_media()
```

| Bước | Ở đâu | Ghi chú |
|---|---|---|
| `validate()` | lớp cơ sở | định dạng thuộc `ALLOWED_MEDIA_FORMATS`, kích thước, thời lượng (cho phép 0 vì nguồn chưa đo được) |
| `fetch()` | **lớp con** | `StandardMediaIngestion` gọi `source.get_media()` |
| `extract_audio()` | lớp cơ sở, override được | gọi `AudioProcessorPort.extract_and_normalize` (`FFmpegAdapter`) |
| kiểm kích thước và thời lượng **thật** | lớp cơ sở | chạy lại sau `fetch()` và sau khi chuẩn hóa |

**Khác bản thiết kế ban đầu:** khung không phải lớp cha của từng nguồn
(`LocalFileIngestSource`, `YouTubeIngestSource`...). Nó **nhận** một
`MediaSource` làm tham số. Nhờ vậy nguồn mới chỉ cần cài port `MediaSource` và
đăng ký vào Factory; chỉ nguồn nào cần *cách lấy dữ liệu* khác (ví dụ thử
caption trước) mới phải thêm một lớp con của khung.

**Điều phân biệt Template Method với kế thừa thường:** lớp con không được override
`ingest()`. Ba thứ nằm ở lớp cơ sở vì chúng là *chính sách của hệ thống*, không
phải của từng nguồn: giới hạn kích thước và thời lượng media (mặc định 15 phút,
lấy từ `Settings.max_media_duration_seconds`), chuẩn hóa 16 kHz mono (yêu cầu
của Whisper), và việc luôn kiểm thời lượng **sau** khi chuẩn hóa.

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
2. Nối `IngestionMediaPreparer` (dùng `MediaIngestionTemplate` + `FFmpegAdapter`)
   vào `build_worker`, để worker rời chế độ demo. Việc này cần chốt với C cách
   worker đọc file (xem mục 4).
3. `PodcastSource` ở tuần 10 làm bằng chứng Open/Closed cho buổi demo.

Đã xong so với bản trước: `FFmpegAdapter`, khung Template Method, và việc kiểm
**thời lượng thật** (đọc bằng `ffprobe`, kiểm lại sau khi chuẩn hóa).

Số liệu coverage: [test-coverage-report.md](test-coverage-report.md).
