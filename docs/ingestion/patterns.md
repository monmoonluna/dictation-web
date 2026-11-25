# Giải thích 3 Design Patterns — Module Media Ingestion (M2)

Tài liệu này giải thích chi tiết **3 Design Pattern** được áp dụng trong phần **M2 (Media Ingestion)** của thành viên **B**:
1. **Factory Pattern** (`MediaSourceFactory`)
2. **Adapter Pattern** (`FFmpegAdapter`, `YtDlpAdapter`, `CaptionAdapter`)
3. **Template Method Pattern** (`MediaIngestionTemplate`)

---

## 1. Factory Pattern (`MediaSourceFactory`)

### 1.1 Vấn đề
Hệ thống cần nhận dữ liệu âm thanh/video từ nhiều nguồn khác nhau: file upload cục bộ (`local`), đường dẫn YouTube (`youtube`), và mở rộng thêm nguồn Podcast (`podcast`). Nếu tầng Use Case (`IngestMediaUseCase`) hoặc Controller dùng chuỗi `if/elif/else` để khởi tạo trực tiếp `LocalFileSource`, `YouTubeSource`, `PodcastSource`, mỗi lần thêm nguồn mới sẽ phải sửa lại code lõi (vi phạm **Open/Closed Principle**).

### 1.2 Lý do chọn Factory (Registry-based)
- Tách rời logic **khởi tạo nguồn media** khỏi logic **điều phối nghiệp vụ**.
- Áp dụng cơ chế đăng ký (`register(kind, builder)`): khi thêm nguồn mới (`PodcastSource`), chỉ cần đăng ký builder vào Factory ở tầng lắp ráp (`container` / `endpoints`), hoàn toàn **không sửa một dòng code nào** trong `MediaSourceFactory` hay `IngestMediaUseCase`.

### 1.3 Code minh họa thực tế
File: [backend/app/application/factory.py](file:///c:/KOUPC/study/5th/KTPM/code/dictation-web/backend/app/application/factory.py)
```python
class MediaSourceFactory:
    def __init__(self) -> None:
        self._builders: dict[str, SourceBuilder] = {}

    def register(self, kind: str, builder: SourceBuilder) -> None:
        normalized_kind = kind.strip().lower()
        if not normalized_kind:
            raise ValueError("Media source kind cannot be empty")
        if not callable(builder):
            raise TypeError("Media source builder must be callable")
        if normalized_kind in self._builders:
            raise ValueError(f"Media source '{normalized_kind}' is already registered")
        self._builders[normalized_kind] = builder

    def create(self, kind: str, *args: Any, **kwargs: Any) -> MediaSource:
        normalized_kind = kind.strip().lower()
        try:
            builder = self._builders[normalized_kind]
        except KeyError:
            raise UnsupportedSourceError(
                f"No media source registered for '{kind}'. "
                f"Supported kinds: {', '.join(self.kinds()) or 'none'}"
            ) from None
        return builder(*args, **kwargs)
```

---

## 2. Adapter Pattern (`FFmpegAdapter`, `YtDlpAdapter`, `CaptionAdapter`)

### 2.1 Vấn đề
Để xử lý media, hệ thống cần dùng các công cụ bên ngoài như `ffmpeg`/`ffprobe` (tách audio, chuẩn hóa 16kHz mono WAV) và `yt-dlp` (lấy metadata, tải audio, tải phụ đề WebVTT). Nếu gọi trực tiếp CLI hay thư viện này trong Domain/Application:
- Lõi nghiệp vụ bị phụ thuộc chặt vào công cụ bên thứ ba (**tight coupling**).
- Không thể chạy Unit Test nhanh trên máy không cài `ffmpeg`/`yt-dlp` hoặc không có Internet.

### 2.2 Lý do chọn Adapter
- Định nghĩa các **Ports** thuần nghiệp vụ trong `app/domain/ports/`: `AudioProcessorPort`, `DownloaderPort`, `CaptionPort`.
- Viết các **Adapters** trong `app/infrastructure/adapters/` để chuyển đổi từ giao diện Port sang lời gọi `asyncio.create_subprocess_exec` tới `ffmpeg` và `yt-dlp`.
- Khi chạy test hoặc khi thành viên C/D làm việc song song, chỉ cần thay bằng `FakeAudioProcessor`, `FakeDownloader`, `FakeCaptionProvider` chạy hoàn toàn trong RAM.

### 2.3 Code minh họa thực tế
Port ([backend/app/domain/ports/audio_processor.py](file:///c:/KOUPC/study/5th/KTPM/code/dictation-web/backend/app/domain/ports/audio_processor.py)) & Adapter ([backend/app/infrastructure/adapters/ffmpeg_adapter.py](file:///c:/KOUPC/study/5th/KTPM/code/dictation-web/backend/app/infrastructure/adapters/ffmpeg_adapter.py)):
```python
class AudioProcessorPort(ABC):
    @abstractmethod
    async def extract_and_normalize(
        self,
        media: MediaFile,
        *,
        target_sample_rate: int = 16_000,
        target_channels: int = 1,
        target_format: str = "wav",
    ) -> ProcessedAudio: ...

class FFmpegAdapter(AudioProcessorPort):
    async def extract_and_normalize(self, media: MediaFile, ...) -> ProcessedAudio:
        # Chạy ffmpeg -nostdin -y -i input -vn -ac 1 -ar 16000 -f wav output
        ...
```

---

## 3. Template Method Pattern (`MediaIngestionTemplate`)

### 3.1 Vấn đề
Dù nguồn dữ liệu là File Upload, YouTube hay Podcast, quy trình chuẩn bị media luôn phải tuân theo một trình tự nghiêm ngặt:
1. **Validate** metadata (kiểm tra định dạng `mp3/wav/mp4/m4a`, dung lượng `<= 25 MB`, thời lượng `<= 15 phút`) *trước khi* tải hoặc xử lý nặng.
2. **Fetch** dữ liệu media thô.
3. **Compute Hash** (SHA-256) để chống xử lý trùng.
4. **Extract & Normalize Audio** về 16kHz mono WAV cho Whisper.

Nếu mỗi nguồn tự viết lại toàn bộ quy trình này, code sẽ bị trùng lặp và dễ bỏ sót bước kiểm tra an toàn.

### 3.2 Lý do chọn Template Method
- Lớp trừu tượng `MediaIngestionTemplate` cố định khung thuật toán trong phương thức `ingest(source)`: `validate()` → `fetch()` → `compute_media_sha256()` → `extract_audio()`.
- Các lớp con (`StandardMediaIngestion`, `YouTubeMediaIngestion`, `PodcastMediaIngestion`) chỉ cần override bước `fetch()` nếu có cách lấy dữ liệu riêng, trong khi các bước kiểm tra ràng buộc và chuẩn hóa âm thanh luôn được đảm bảo thực thi đúng thứ tự.

### 3.3 Code minh họa thực tế
File: [backend/app/domain/services/ingestion_template.py](file:///c:/KOUPC/study/5th/KTPM/code/dictation-web/backend/app/domain/services/ingestion_template.py)
```python
class MediaIngestionTemplate(ABC):
    async def ingest(self, source: MediaSource) -> IngestedMedia:
        """Execute the standard ingestion workflow in fixed order."""
        metadata = await self.validate(source)
        media = await self.fetch(source)
        content_hash = compute_media_sha256(media.buffer)
        processed_audio = await self.extract_audio(media)
        return IngestedMedia(
            media=media,
            metadata=metadata,
            processed_audio=processed_audio,
            content_hash=content_hash,
        )

    @abstractmethod
    async def fetch(self, source: MediaSource) -> MediaFile:
        """Retrieve raw media bytes from the given source."""
```
