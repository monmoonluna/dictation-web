# Thiết kế chi tiết: PodcastSource (Phần 5 — `feature/podcast-source`)

## 1. Mục tiêu & Lý do

Bổ sung nguồn media thứ ba — `PodcastSource` — cho pipeline Media Ingestion (M2/M8 nâng cao) và đăng ký `SourceType.PODCAST` vào `MediaSourceFactory` để:

1. Cho phép người dùng tạo bài học dictation từ **URL RSS feed podcast** (tự trích xuất file audio của tập hợp lệ đầu tiên) hoặc **URL audio podcast trực tiếp** (`mp3`, `wav`, `mp4`, `m4a`).
2. **Chứng minh nguyên lý Open-Closed (OCP):** thêm nguồn mới bằng cách viết adapter mới + đăng ký 1 lần tại composition root (`app/container.py`), **không sửa bất kỳ dòng code lõi nào** trong `MediaSourceFactory`, `MediaIngestionTemplate`, `StandardMediaIngestion`, `MediaSource`, hay `IngestionMediaPreparer`.
3. Đảm bảo an toàn toàn diện theo **Issue #49 (SSRF / DNS rebinding / Redirect)**, chống **XXE / XML bomb**, giới hạn tài nguyên nghiêm ngặt và không block event loop.

## 2. Phạm vi: Goals, Non-goals, Anti-goals

### Goals
- Hỗ trợ cả **RSS feed URL** (RSS 2.0 `<enclosure>` và Atom `<link rel="enclosure">`, mặc định chọn tập audio hợp lệ đầu tiên `episode_index = 0`) lẫn **direct audio URL**.
- Áp dụng bảo vệ SSRF (Issue #49: `validate_remote_media_url`, `is_public_address`, IP-pinning qua `SafeEgressProxy`, kiểm tra mọi redirect hop) cho **cả hai giai đoạn**: tải RSS feed và tải file audio enclosure/direct.
- Chống XML XXE / DTD / Billion Laughs khi parse RSS bằng `defusedxml`, chạy parse ngoài event loop (`asyncio.to_thread`).
- Chống tải audio 2 lần (ví dụ 50 MB) giữa `get_metadata()` và `get_media()`, kể cả khi RSS ghi `<enclosure length="0">` hoặc là direct audio URL.
- Chặn kích thước vượt `max_size_bytes` (cả RSS và audio, kể cả chunked transfer hoặc `Content-Length` giả mạo), chặn `NaN`/`inf`/âm cho duration, áp dụng timeout và magic-byte check.
- Đăng ký `SourceType.PODCAST` trong `app/container.py`, đồng bộ `requirements.txt` và `docs/api-contract.md`, thay thế bộ test cũ `test_podcast_source.py`.

### Non-goals
- Không thêm API endpoint mới (luồng `POST /lessons` với `source_type="podcast"` và `POST /lessons/{id}/jobs` đã có sẵn; `docs/openapi.json` giữ nguyên).
- Không hỗ trợ chọn tập qua UI/API (API hiện chỉ truyền 1 chuỗi `media_path`; `episode_index: int = 0` chỉ là tham số tùy chọn trên `PodcastSource` cho test/mở rộng sau).
- Không tải phụ đề/transcript từ RSS (chỉ chuẩn hóa audio qua `MediaIngestionTemplate` → `FFmpegAdapter` → STT).
- Không sửa `build_worker` để đổi chế độ demo của worker (thuộc tích hợp riêng).

### Anti-goals
- Không sửa code lõi `MediaSourceFactory`, `MediaIngestionTemplate`, hoặc `IngestionMediaPreparer`.
- Không dùng `YtDlpAdapter` / mở `generic` extractor của `yt-dlp`.
- Không để rò rỉ URL, IP nội bộ, hay chi tiết hạ tầng vào thông điệp lỗi công khai.

## 3. Các phương án đã cân nhắc (Approaches)

| Phương án | Mô tả | Đánh đổi | Quyết định |
|---|---|---|---|
| **A. `httpx.AsyncClient` + `SafeEgressProxy` + `defusedxml`** | Dùng `httpx` async đi qua `SafeEgressProxy` (`ssrf_guard.py`) với `trust_env=False`, `follow_redirects=False` + vòng redirect thủ công; dùng `defusedxml` chặn DTD/XXE | Thêm `httpx>=0.28` (đã có ở dev) và `defusedxml>=0.7.1` vào `requirements.txt`. Đổi lại: hỗ trợ async cancel/timeout/streaming/TLS SNI chuẩn, tái sử dụng 100% lớp SSRF của dự án, dễ test | **Đã chọn** |
| **B. Chỉ dùng stdlib (`urllib.request` trong thread + `expat` guard)** | Không thêm gói vào `requirements.txt`; bọc `urllib` qua `asyncio.to_thread` + `SafeEgressProxy` | Không hủy tức thì được socket khi task bị cancel (`CancelledError`), code streaming/redirect phức tạp và dễ sót edge case hơn | Loại |
| **C. Tái sử dụng `YtDlpAdapter`** | Gọi `yt-dlp` tải RSS/audio như bản nháp cũ | Phải mở `-generic` extractor (tăng rủi ro bảo mật), không kiểm soát được XXE/RSS size/episode selection và vẫn có nguy cơ tải lại | Loại |

## 4. Kiến trúc & Các thành phần

### 4.1 Luồng tổng thể (giữ nguyên lõi hệ thống)

```text
POST /lessons (source_type="podcast", media_path=URL)
  └─ CreateLessonRequest & CreateLesson -> validate_remote_media_url(url)
       └─ IngestionMediaPreparer.prepare(lesson)       [KHÔNG SỬA]
            ├─ _refuse_internal_url(lesson.media_path)
            ├─ factory.create("podcast", lesson.media_path)  [KHÔNG SỬA MediaSourceFactory]
            │    └─ container.py -> functools.partial(PodcastSource, max_size_bytes=...)
            └─ StandardMediaIngestion.ingest(source)   [KHÔNG SỬA MediaIngestionTemplate]
                 ├─ validate(source) -> source.get_metadata()
                 ├─ fetch(source)    -> source.get_media()
                 ├─ _validate_size(len(media.buffer))
                 ├─ compute_media_sha256(...)
                 └─ extract_audio(media) -> FFmpegAdapter -> _validate_duration(...)
```

**Hợp đồng gọi Factory bắt buộc:** `IngestionMediaPreparer` gọi `factory.create("podcast", lesson.media_path)` bằng **1 tham số vị trí đầu tiên**. Do đó `PodcastSource.__init__` phải nhận `url: str` là tham số vị trí đầu tiên, và mọi tham số cấu hình khác là keyword-only (`*, max_size_bytes: int, ...`).

### 4.2 Tách module

1. **`backend/app/infrastructure/adapters/_safe_http.py`** *(mới — helper nội bộ, tương tự `_ytdlp_runner.py`)*:
   - Cung cấp `SafeHttpFetcher` đóng gói `SafeEgressProxy` + `httpx.AsyncClient` + kiểm tra redirect thủ công + đọc stream có giới hạn byte.
   - Cho phép inject `resolve`, `dial`, `allowed_ports` (cho test tích hợp loopback proxy thật) hoặc `transport: httpx.AsyncBaseTransport` (cho unit test nhanh không mở socket).
2. **`backend/app/infrastructure/adapters/sources/podcast_source.py`** *(mới)*:
   - `validate_podcast_url(url: str) -> str`
   - `parse_itunes_duration(raw: str | None) -> float`
   - `parse_podcast_rss_episode(rss_xml: bytes | str, *, episode_index: int = 0, max_rss_bytes: int = ...) -> PodcastEpisode`
   - `PodcastEpisode` (frozen dataclass)
   - `PodcastSource(MediaSource)`
3. **`backend/app/container.py`** *(cập nhật)*:
   - Đăng ký `SourceType.PODCAST` trong `get_media_source_factory()` với `functools.partial(PodcastSource, max_size_bytes=settings.max_upload_size_mb * 1024 * 1024)`.
4. **`backend/requirements.txt` & `backend/requirements-dev.txt`** *(cập nhật)*:
   - Thêm `httpx>=0.28` và `defusedxml>=0.7.1` vào `requirements.txt` (bỏ dòng trùng `httpx>=0.28` ở `requirements-dev.txt` vì file này đã include `-r requirements.txt`).
5. **`docs/api-contract.md`** *(cập nhật nhỏ)*:
   - Mở rộng mô tả `MEDIA_DOWNLOAD_ERROR` (mục 1, bảng mã lỗi) từ chỉ nhắc `yt-dlp` thành nguồn từ xa (`yt-dlp`, podcast RSS/audio).
6. **Tests**:
   - Thay thế toàn bộ `backend/tests/unit/ingestion/test_podcast_source.py` (hiện đang chứa test lỗi thời từ commit cũ import `IngestMediaUseCase` không còn tồn tại).
   - Bổ sung kiểm tra đăng ký `SourceType.PODCAST` trong `backend/tests/unit/ingestion/test_factory.py`.

## 5. Thiết kế chi tiết từng phần

### 5.1 Bảo mật SSRF, DNS Rebinding & Redirect (`_safe_http.py`)

Mọi request ra ngoài (RSS `HEAD`/`GET`, enclosure `HEAD`/`GET`, và mọi hop redirect) đều đi qua `SafeHttpFetcher`:

1. **Kiểm tra tĩnh trước mỗi hop:**
   - Gọi `validate_remote_media_url(url)` từ `app.domain.services.media_source_guard` (chặn scheme ngoài `http`/`https`, userinfo `user:pass@`, IP nội bộ/loopback/link-local/metadata/IPv4-mapped/NAT64, hostname 1 nhãn, suffix `.local`/`.internal`/`.localhost`, ký tự điều khiển/backslash).
   - Kiểm tra cổng (nếu có trong URL) phải thuộc `allowed_ports` (mặc định `DEFAULT_ALLOWED_EGRESS_PORTS = {80, 443}`).
2. **IP-pinning tại tầng TCP qua `SafeEgressProxy`:**
   - Khởi chạy `SafeEgressProxy(resolve=..., dial=..., io_timeout_seconds=effective_io_timeout, allowed_ports=allowed_ports)`.
   - Khởi tạo `httpx.AsyncClient(proxy=proxy.proxy_url, trust_env=False, follow_redirects=False, timeout=httpx.Timeout(effective_io_timeout))`.
   - `trust_env=False` ngăn biến môi trường `HTTP_PROXY`/`HTTPS_PROXY` ghi đè proxy bảo vệ.
   - Mọi kết nối HTTP lẫn HTTPS `CONNECT` đều bị `SafeEgressProxy` resolve DNS 1 lần, xác minh toàn bộ IP qua `is_public_address`, và dial thẳng vào IP đã kiểm tra (chống TOCTOU DNS rebinding).
3. **Mô hình hai lớp timeout (chống slow-loris / trickle server — *đề xuất đã chốt*):**
   - `timeout_seconds` (mặc định `180.0`, đồng bộ với `YtDlpAdapter`): **wall-clock deadline tổng** cho mỗi thao tác (`get_metadata()` hoặc `get_media()`, bao gồm cả vòng redirect + đọc stream), ép bằng `asyncio.timeout(timeout_seconds)`. Ngăn server nhỏ giọt 1 byte mỗi 50s giữ worker vô hạn.
   - `io_timeout_seconds` (mặc định `30.0`, đồng bộ với `SafeEgressProxy`): **idle timeout cho từng thao tác I/O** (connect/read/write/proxy), với `effective_io_timeout = min(io_timeout_seconds, timeout_seconds)`.
4. **Vòng lặp redirect thủ công (tối đa `max_redirects = 5`):**
   - Với các mã trạng thái `{301, 302, 303, 307, 308}`:
     - Đọc header `Location`; thiếu `Location` → `MediaDownloadError`.
     - Tính `next_url = urljoin(current_url, location.strip())`.
     - Xác thực `next_url` ngay bằng `validate_remote_media_url` + kiểm tra cổng.
     - Vượt quá `max_redirects` → `InvalidMediaError("Too many redirects")` (lỗi vĩnh viễn).
   - Khi chuyển đổi phương thức trên redirect: giữ nguyên `HEAD` cho `HEAD` và `GET` cho `GET`.
5. **Phân loại `proxy.blocked_ssrf`:**
   - Bất kể `httpx` trả response `403` (plain HTTP bị proxy chặn) hay ném `httpx.ProxyError` (HTTPS `CONNECT` bị proxy từ chối `403`), nếu `proxy.blocked_ssrf` là `True` → luôn ném `InvalidMediaError("The media URL is not allowed")` (vĩnh viễn, câu cố định, không echo URL/IP).
6. **Chống decompression bomb (gzip/deflate bomb — *đề xuất đã chốt*):**
   - **Không** dùng `response.aiter_bytes()` vì `httpx` giải nén toàn bộ chunk không có `max_length` (1 MiB gzip bomb có thể bung thành ~1 GiB RAM trước khi vòng lặp nhận chunk đầu tiên).
   - Thay vào đó, luôn stream từ `response.aiter_raw(chunk_size=65536)` và kiểm soát `Content-Encoding` tường minh:
     - Yêu cầu tải audio gửi `Accept-Encoding: identity`; yêu cầu RSS/probe gửi `Accept-Encoding: gzip, deflate, identity`.
     - Chỉ chấp nhận `Content-Encoding` rỗng/`identity`, `gzip`, hoặc `deflate`; encoding lạ (`br`, `zstd`, chuỗi nhiều tầng mã hóa) → ném `InvalidMediaError` (hoặc `MediaDownloadError` nếu upstream trả encoding không hỗ trợ).
     - Với `gzip`/`deflate` (kể cả khi server audio phớt lờ `Accept-Encoding: identity`), tự giải nén theo luồng bằng `zlib.decompressobj(...).decompress(raw_chunk, max_length=remaining + 1)` và kiểm tra `len(out)` + `unconsumed_tail`: nếu tổng byte sau giải nén vượt `max_bytes` (hoặc tổng raw wire bytes vượt `max_bytes`), lập tức dừng, đóng stream và ném `MediaTooLargeError`.
     - Với dữ liệu nén hỏng (`zlib.error`) → ném `InvalidMediaError`.

### 5.2 Phân tích RSS an toàn & Chặn XXE / XML bomb (`podcast_source.py`)

- **Giới hạn kích thước RSS:** `effective_max_rss_bytes = min(max_rss_bytes, max_size_bytes)` với mặc định `DEFAULT_MAX_RSS_BYTES = 2 * 1024 * 1024` (2 MiB). Nếu `Content-Length` hoặc luồng byte vượt ngưỡng → `MediaTooLargeError`. Nếu rỗng → `InvalidMediaError`.
- **Chống XXE / DTD / Billion Laughs:**
  - Dùng `defusedxml.ElementTree.fromstring(raw_bytes, forbid_dtd=True, forbid_entities=True, forbid_external=True)`.
  - Chạy trong `asyncio.to_thread(...)` để không block event loop.
  - Bắt `DefusedXmlException` và `xml.etree.ElementTree.ParseError` → ném `InvalidMediaError("Invalid or unsafe podcast RSS feed")`.
- **Trích xuất tập (`episode_index`):**
  - Constructor kiểm tra `episode_index >= 0` (sai → `ValueError`).
  - Hỗ trợ cả **RSS 2.0** (`<channel>/<item>/<enclosure url=... type=... length=.../>`) và **Atom** (`<feed>/<entry>/<link rel="enclosure" href=... type=... length=.../>`), xử lý an toàn trường hợp có hoặc không có XML namespace.
  - Giải URL enclosure tương đối (nếu có) theo `final_feed_url` bằng `urljoin`, rồi **bắt buộc** kiểm tra `validate_podcast_url(enclosure_url)` (ngăn RSS feed công khai trỏ enclosure sang `http://169.254.169.254/` hay `file:///etc/passwd`).
  - Lọc các enclosure thuộc định dạng hỗ trợ (`ALLOWED_MEDIA_FORMATS`: `mp3`, `wav`, `mp4`, `m4a`):
    - Xác định format theo bảng MIME chuẩn hóa (bỏ tham số sau `;`):
      - `audio/mpeg`, `audio/mp3` → `mp3`
      - `audio/mp4`, `audio/x-m4a`, `audio/m4a` → `m4a`
      - `audio/wav`, `audio/x-wav`, `audio/wave`, `audio/vnd.wave` → `wav`
      - `video/mp4` → `mp4`
    - Nếu `type` vắng hoặc chung chung (`application/octet-stream`), suy luận từ phần mở rộng trong path URL.
    - Bỏ qua enclosure không phải audio/video hỗ trợ (ví dụ ảnh bìa `image/jpeg`).
    - Nếu feed không có enclosure nào → `InvalidMediaError`. Nếu có enclosure nhưng không cái nào thuộc định dạng hỗ trợ → `UnsupportedMediaFormatError`. Nếu `episode_index >= số tập hợp lệ` → `InvalidMediaError`.
- **Parse & chặn `NaN`/`inf` duration (`parse_itunes_duration`):**
  - Đọc thẻ `<itunes:duration>` (namespace `http://www.itunes.com/dtds/podcast-1.0.dtd` hoặc thẻ `duration` trong item).
  - Vắng hoặc chỉ có khoảng trắng → `0.0` (cho phép vì `MediaIngestionTemplate.validate` cho `allow_zero=True` và sẽ đo thời lượng thật qua `FFmpegAdapter`).
  - Hỗ trợ dạng số giây (`"125"`, `"125.5"`), `MM:SS` (`"05:30"`), `HH:MM:SS` (`"01:02:03.5"`).
  - Mọi giá trị `NaN`, `inf`, `-inf`, âm, phần phút/giây không hợp lệ hoặc chuỗi không parse được → ném `InvalidMediaError("Invalid podcast duration")`.
  - Xác nhận lại `math.isfinite(duration) and duration >= 0` trước khi tạo `MediaMetadata`.

### 5.3 Luồng chống tải 2 lần (50 MB) giữa `get_metadata()` và `get_media()`

`PodcastSource` giữ cache nội bộ `_resolved: _ResolvedTarget | None` được bảo vệ bởi `asyncio.Lock` (lưu `audio_url`, `format`, `mime_type`, `filename`, `metadata`):

1. **`get_metadata()` (không bao giờ tải full audio):**
   - Nếu đã có `_resolved`, trả ngay `_resolved.metadata`.
   - Bước 1 — gửi **`HEAD`** tới `self._url`:
     - Nếu 2xx và `Content-Type` là XML/RSS (`application/rss+xml`, `application/xml`, `text/xml`, `application/atom+xml`, hoặc kết thúc bằng `+xml`) → chuyển sang nhánh **RSS**.
     - Nếu 2xx và `Content-Type` là audio/video hỗ trợ (hoặc generic + đuôi URL thuộc `ALLOWED_MEDIA_FORMATS`) → chuyển sang nhánh **Direct Audio**: đọc `Content-Length` (nếu `> max_size_bytes` → fail fast `MediaTooLargeError`; nếu thiếu hoặc `<= 0` → fallback `size_bytes = 1`). Lưu `_resolved` và trả `MediaMetadata` mà **không tải 1 byte audio nào**.
     - Nếu 2xx và `Content-Type` rõ ràng không hỗ trợ (`text/html`, `image/*`, `application/pdf`, `application/json`) → ném `UnsupportedMediaFormatError`.
     - Nếu `HEAD` bị server từ chối (`405`, `501`, `403`) hoặc `Content-Type` mơ hồ (`text/plain`, `application/octet-stream`, trống) không có đuôi audio rõ → chuyển sang Bước 2 (streaming `GET` probe).
   - Bước 2 — **Streaming `GET` probe** (chỉ chạy cho RSS hoặc khi `HEAD` không đủ):
     - Kiểm tra `Content-Type` của response `GET` và đọc tối đa chunk đầu (hoặc 16 byte đầu để sniff):
       - Nếu là **XML/RSS** (theo `Content-Type` hoặc prefix sau khi bỏ UTF-8 BOM/khoảng trắng bắt đầu bằng `<?xml`, `<rss`, `<feed`): đọc tiếp tối đa `effective_max_rss_bytes` rồi parse RSS.
       - Nếu là **Direct Audio** (theo `Content-Type`, đuôi URL, hoặc magic bytes trong 16 byte đầu): kiểm tra `Content-Length` vs `max_size_bytes`, kiểm tra `validate_media_magic_bytes(fmt, head_16)`, **đóng stream ngay lập tức** (không tải phần còn lại của 50 MB), cache `_resolved` với `size_bytes = content_length` (hoặc `1` nếu server dùng chunked).
       - Ngược lại → đóng stream và ném `UnsupportedMediaFormatError`.
   - Bước 3 — **Xử lý `length` của enclosure sau khi parse RSS:**
     - Nếu `<enclosure length="...">` là số nguyên `> 0`:
       - Nếu `length > max_size_bytes` → fail fast `MediaTooLargeError` (không tải audio).
       - Dùng `length` làm `metadata.size_bytes`.
     - Nếu `length` thiếu, `0`, hoặc không hợp lệ:
       - Gửi 1 request **`HEAD`** nhẹ tới `enclosure_url` (qua cùng `SafeHttpFetcher`, **không tải audio**).
       - Nếu `HEAD` trả `Content-Length > 0`: kiểm tra `<= max_size_bytes` (vượt → `MediaTooLargeError`) rồi dùng làm `size_bytes`.
       - Nếu `HEAD` không có `Content-Length` hợp lệ hoặc bị `405`/`501`: dùng fallback ước lượng dương `min(max(int(duration * 16_000), 1), max_size_bytes)` (tương tự `YtDlpAdapter`) để vượt qua bước kiểm `size_bytes > 0` của `MediaIngestionTemplate.validate()`.
     - Lưu `_resolved` và trả `MediaMetadata`.

2. **`get_media()` (tải audio đúng 1 lần duy nhất):**
   - Nếu chưa có `_resolved`, gọi `await self._resolve()` trước.
   - Mở 1 streaming **`GET`** tới `_resolved.audio_url` (qua `SafeHttpFetcher`, gửi `Accept-Encoding: identity`):
     - Nếu header `Content-Length > max_size_bytes` → đóng stream ngay và ném `MediaTooLargeError`.
     - Đọc theo chunk 64 KiB, cộng dồn byte; vượt `max_size_bytes` → dừng & ném `MediaTooLargeError`.
     - Rỗng (`0` byte) → ném `InvalidMediaError("Media file cannot be empty")`.
     - Kiểm tra chữ ký file thật qua `validate_media_magic_bytes(fmt, data[:HEADER_READ_BYTES])` (tái sử dụng `media_validation.py` — chặn server giả mạo HTML/EXE dưới đuôi `.mp3`).
   - Trả `MediaFile(buffer=data, mime_type=ALLOWED_MEDIA_MIME_TYPES[fmt], filename=_resolved.filename)`.
   - **Tạo filename an toàn:** lấy basename từ path của `audio_url`, loại bỏ ký tự không an toàn, đảm bảo đuôi khớp `fmt` (mặc định `f"podcast.{fmt}"`) và xác nhận bằng `validate_media_filename`.

### 5.4 Ánh xạ lỗi (đồng bộ với `IngestionMediaPreparer` & `STATUS_BY_ERROR`)

| Tình huống | Exception domain | HTTP (`STATUS_BY_ERROR`) | Worker (`IngestionMediaPreparer`) |
|---|---|---|---|
| URL sai định dạng, SSRF, IP private/metadata, DNS rebinding, redirect sang nội bộ, quá số redirect | `InvalidMediaError` | 400 `INVALID_MEDIA` | **PERMANENT** |
| XML lỗi cú pháp, DTD/XXE/XML bomb, không có enclosure, `episode_index` vượt số tập, `duration` là `NaN`/`inf`/âm, file 0 byte | `InvalidMediaError` | 400 `INVALID_MEDIA` | **PERMANENT** |
| Upstream 4xx cố định (400, 401, 403 trên GET, 404, 410) | `InvalidMediaError` | 400 `INVALID_MEDIA` | **PERMANENT** |
| RSS > `max_rss_bytes` hoặc audio > `max_size_bytes` (header hoặc stream) | `MediaTooLargeError` | 413 `MEDIA_TOO_LARGE` | **PERMANENT** |
| MIME/đuôi không thuộc `mp3/wav/mp4/m4a`, magic bytes không khớp | `UnsupportedMediaFormatError` | 415 `UNSUPPORTED_MEDIA_FORMAT` | **PERMANENT** |
| Timeout mạng, lỗi kết nối/DNS tạm thời, HTTP 408/429/5xx, redirect thiếu `Location` | `MediaDownloadError` | 502 `MEDIA_DOWNLOAD_ERROR` | **TRANSIENT** (retry) |

## 6. Tham số cấu hình & Phần để lại cho Builder

### Đã chốt
- `PodcastSource.__init__(self, url: str, *, max_size_bytes: int, episode_index: int = 0, timeout_seconds: float = 180.0, io_timeout_seconds: float = 30.0, max_rss_bytes: int = 2 * 1024 * 1024, max_redirects: int = 5, fetcher: SafeHttpFetcher | None = None)`
- Validate constructor: `max_size_bytes > 0`, `episode_index >= 0`, `timeout_seconds` và `io_timeout_seconds` đều hữu hạn và `> 0`, `max_rss_bytes > 0`, `max_redirects >= 0`, và gọi `validate_podcast_url(url)` ngay trong `__init__`.
- Đăng ký tại `app/container.py` trong `get_media_source_factory()`:
  ```python
  factory.register(
      SourceType.PODCAST,
      functools.partial(
          PodcastSource,
          max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
      ),
  )
  ```

### Các quyết định kỹ thuật bổ sung sau rà soát (để bạn kiểm tra khi duyệt)
- **Chống gzip/deflate bomb bằng `aiter_raw()` + `zlib.decompressobj(..., max_length=...)`:** thay vì dùng `response.aiter_bytes()` (vốn giải nén toàn bộ chunk không giới hạn trong `httpx`), giữ tương thích với RSS feed có nén `gzip`/`deflate` nhưng vẫn chặn triệt để bomb giải nén ở cả RSS lẫn audio.
- **Hai lớp timeout (`timeout_seconds=180.0` tổng + `io_timeout_seconds=30.0` mỗi I/O):** đồng bộ với `YtDlpAdapter` (180s) và `SafeEgressProxy` (30s) để vừa đủ thời gian tải 50 MB trên host chậm, vừa chặn tấn công slow-loris nhỏ giọt giữ worker vô hạn.

### Phần để lại cho Builder quyết định chi tiết
- Giá trị cụ thể của chuỗi `User-Agent` (ví dụ `DictationWeb-PodcastIngestion/1.0`).
- Các helper nội bộ tách nhỏ trong `_safe_http.py` và `podcast_source.py`.
- Tổ chức chi tiết các fixture/mock trong `test_podcast_source.py`, miễn bao phủ đầy đủ các nhóm kiểm thử dưới đây.

## 7. Kế hoạch kiểm thử (Test Matrix)

1. **URL validation & SSRF (Issue #49):**
   - Chặn `localhost`, `127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `[::1]`, `::ffff:127.0.0.1`, `file://`, `ftp://`, `user:pass@host`, cổng không thuộc `{80, 443}`.
   - Tích hợp thật với `SafeEgressProxy` + loopback server:
     - Chặn DNS rebinding / hostname công khai phân giải ra IP private (cả bước tải RSS lẫn bước tải enclosure) → `InvalidMediaError` (permanent).
     - Chặn HTTP 302 redirect từ host công khai sang `http://127.0.0.1/...` hoặc `http://169.254.169.254/...` (cả ở RSS lẫn ở enclosure) → `InvalidMediaError`.
     - Chặn vòng lặp redirect quá `max_redirects`.
     - Chặn RSS feed công khai chứa `<enclosure url="http://127.0.0.1/secret.mp3">`.
2. **XML XXE / XML bomb & Parser:**
   - Reject `<!DOCTYPE ...>` / `<!ENTITY ...>` (XXE) và Billion Laughs → `InvalidMediaError`.
   - Reject XML hỏng cú pháp, RSS rỗng, RSS không có enclosure, RSS chỉ có enclosure ảnh/không hỗ trợ (`UnsupportedMediaFormatError`), `episode_index` vượt giới hạn.
   - Parse đúng RSS 2.0 và Atom; chọn đúng `episode_index=0` (mặc định) và `episode_index=1`.
   - Parse `<itunes:duration>`: `HH:MM:SS`, `MM:SS`, số giây, rỗng → `0.0`; chặn `NaN`, `inf`, `-inf`, số âm, chuỗi rác → `InvalidMediaError`.
3. **Giới hạn kích thước, magic bytes & chống tải 2 lần:**
   - RSS vượt `max_rss_bytes` (theo `Content-Length` và theo chunked stream) → `MediaTooLargeError`.
   - Audio vượt `max_size_bytes` (theo `<enclosure length>`, `HEAD Content-Length`, hoặc stream chunked / `Content-Length` giả mạo nhỏ) → `MediaTooLargeError`.
   - Gzip bomb (payload nén nhỏ nhưng bung vượt `max_rss_bytes` / `max_size_bytes`) → bị chặn ngay qua `aiter_raw()` + `max_length` với `MediaTooLargeError` mà không bung hết vào RAM.
   - Kiểm đếm request chứng minh:
     - RSS có `length="0"` → `get_metadata()` gọi RSS `GET` + enclosure `HEAD`, `get_media()` gọi enclosure `GET` **đúng 1 lần**.
     - Direct audio URL → `get_metadata()` gọi `HEAD` (hoặc `GET` đóng sớm sau 16 byte khi 405), `get_media()` tải toàn bộ audio **đúng 1 lần**.
   - Audio có đuôi `.mp3` nhưng body là HTML/rác → `UnsupportedMediaFormatError` (magic bytes).
4. **Timeout, Transient vs Permanent & Open-Closed:**
   - Timeout / HTTP 429 / HTTP 503 → `MediaDownloadError` (transient trong `IngestionMediaPreparer`).
   - HTTP 404 → `InvalidMediaError` (permanent trong `IngestionMediaPreparer`).
   - Chứng minh Open-Closed: dùng `get_media_source_factory(settings)` + `StandardMediaIngestion` + `IngestionMediaPreparer` chạy trọn vẹn nguồn `SourceType.PODCAST` mà không sửa `MediaSourceFactory` hay `MediaIngestionTemplate`.
   - Kiểm tra `ruff check .`, `ruff format --check .`, `python -m scripts.export_openapi --check`, và toàn bộ `pytest`.
