# Sơ đồ lớp (Class Diagram) — Module Media Ingestion (M2)

Tài liệu này trình bày sơ đồ lớp của module **M2 (Media Ingestion)**, đánh dấu rõ **3 Design Pattern** do thành viên **B** phụ trách: **Factory**, **Adapter**, và **Template Method**.

---

## 1. Sơ đồ tổng thể kiến trúc Hexagonal & 3 Design Patterns của M2

```mermaid
classDiagram
    direction TB

    class IngestMediaUseCase {
        -MediaSourceFactory _factory
        -MediaIngestionTemplate _pipeline
        -dict~str, IngestionResult~ _dedup_store
        +execute(source: MediaSource, source_kind: str, language: str) IngestionResult
        +ingest_local_file(content: bytes, filename: str, duration_seconds: float) IngestionResult
        +ingest_url(url: str, kind: str, language: str) IngestionResult
    }

    class MediaSourceFactory {
        <<Factory Pattern>>
        -dict~str, SourceBuilder~ _builders
        +register(kind: str, builder: SourceBuilder) void
        +create(kind: str, *args, **kwargs) MediaSource
        +is_registered(kind: str) bool
        +kinds() list~str~
    }

    class MediaIngestionTemplate {
        <<Abstract / Template Method Pattern>>
        #AudioProcessorPort _audio_processor
        +ingest(source: MediaSource) IngestedMedia
        +validate(source: MediaSource) MediaMetadata
        +fetch(source: MediaSource)* MediaFile
        +extract_audio(media: MediaFile) ProcessedAudio
    }

    class StandardMediaIngestion {
        +fetch(source: MediaSource) MediaFile
    }

    class YouTubeMediaIngestion {
        +fetch(source: MediaSource) MediaFile
    }

    class PodcastMediaIngestion {
        +fetch(source: MediaSource) MediaFile
    }

    class MediaSource {
        <<Interface / Domain Port>>
        +get_media()* MediaFile
        +get_metadata()* MediaMetadata
    }

    class LocalFileSource {
        -Path _file_path
        -bytes _content
        -str _filename
        +get_media() MediaFile
        +get_metadata() MediaMetadata
        +compute_hash() str
    }

    class YouTubeSource {
        -str _url
        -str _video_id
        -DownloaderPort _downloader
        -CaptionPort _caption_port
        +get_media() MediaFile
        +get_metadata() MediaMetadata
        +get_captions(language: str) CaptionTrack
    }

    class PodcastSource {
        -str _url
        -DownloaderPort _downloader
        +get_media() MediaFile
        +get_metadata() MediaMetadata
    }

    IngestMediaUseCase --> MediaSourceFactory : uses
    IngestMediaUseCase --> MediaIngestionTemplate : runs
    MediaSourceFactory ..> MediaSource : creates

    MediaIngestionTemplate <|-- StandardMediaIngestion
    MediaIngestionTemplate <|-- YouTubeMediaIngestion
    MediaIngestionTemplate <|-- PodcastMediaIngestion
    MediaIngestionTemplate --> MediaSource : validates & fetches

    MediaSource <|.. LocalFileSource
    MediaSource <|.. YouTubeSource
    MediaSource <|.. PodcastSource
```

---

## 2. Sơ đồ chi tiết Adapter Pattern (Tách biệt thư viện bên thứ ba)

```mermaid
classDiagram
    direction TB

    class AudioProcessorPort {
        <<Interface / Domain Port>>
        +extract_and_normalize(media: MediaFile, target_sample_rate: int, target_channels: int, target_format: str)* ProcessedAudio
        +probe_duration(media: MediaFile)* float
    }

    class DownloaderPort {
        <<Interface / Domain Port>>
        +fetch_metadata(url: str)* MediaMetadata
        +download_audio(url: str)* MediaFile
    }

    class CaptionPort {
        <<Interface / Domain Port>>
        +fetch_captions(url: str, language: str)* CaptionTrack
    }

    class FFmpegAdapter {
        <<Adapter Pattern>>
        -str _ffmpeg_bin
        -str _ffprobe_bin
        -float _timeout_seconds
        +extract_and_normalize(media: MediaFile) ProcessedAudio
        +probe_duration(media: MediaFile) float
    }

    class YtDlpAdapter {
        <<Adapter Pattern>>
        -str _ytdlp_bin
        -str _audio_format
        -float _timeout_seconds
        +fetch_metadata(url: str) MediaMetadata
        +download_audio(url: str) MediaFile
    }

    class CaptionAdapter {
        <<Adapter Pattern>>
        -str _ytdlp_bin
        -bool _include_auto_captions
        +fetch_captions(url: str, language: str) CaptionTrack
    }

    class FakeAudioProcessor {
        <<Test Double>>
        +extract_and_normalize(media: MediaFile) ProcessedAudio
        +probe_duration(media: MediaFile) float
    }

    class FakeDownloader {
        <<Test Double>>
        +fetch_metadata(url: str) MediaMetadata
        +download_audio(url: str) MediaFile
    }

    class FakeCaptionProvider {
        <<Test Double>>
        +fetch_captions(url: str, language: str) CaptionTrack
    }

    AudioProcessorPort <|.. FFmpegAdapter
    AudioProcessorPort <|.. FakeAudioProcessor

    DownloaderPort <|.. YtDlpAdapter
    DownloaderPort <|.. FakeDownloader

    CaptionPort <|.. CaptionAdapter
    CaptionPort <|.. FakeCaptionProvider
```
