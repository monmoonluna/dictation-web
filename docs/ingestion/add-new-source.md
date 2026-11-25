# Hướng dẫn thêm nguồn Media mới (Kịch bản Demo Extensibility)

Tài liệu này phục vụ trực tiếp cho phần **Demo Chứng minh Extensibility (Open/Closed Principle) — 3 phút** trong buổi bảo vệ đồ án (Mục 1.2 và Mục 9.4 trong `PLAN_Dictation_App.md`).

---

## Mục tiêu chứng minh
Thêm một nguồn dữ liệu hoàn toàn mới (**`PodcastSource`**) vào hệ thống mà **không sửa bất kỳ dòng code nào** trong:
- `MediaSource` port (`app/domain/ports/media_source.py`)
- `MediaSourceFactory` (`app/application/factory.py`)
- `MediaIngestionTemplate` (`app/domain/services/ingestion_template.py`)
- `IngestMediaUseCase` (`app/application/use_cases/ingest_media.py`)

---

## Các bước thực hiện khi Demo (Chỉ 2 bước)

### Bước 1: Tạo class `PodcastSource` kế thừa `MediaSource`
File: [backend/app/infrastructure/adapters/sources/podcast_source.py](file:///c:/KOUPC/study/5th/KTPM/code/dictation-web/backend/app/infrastructure/adapters/sources/podcast_source.py)

```python
class PodcastSource(MediaSource):
    def __init__(self, url: str, downloader: DownloaderPort) -> None:
        self._url = validate_podcast_url(url)
        self._downloader = downloader

    async def get_metadata(self) -> MediaMetadata:
        return await self._downloader.fetch_metadata(self._url)

    async def get_media(self) -> MediaFile:
        return await self._downloader.download_audio(self._url)
```

### Bước 2: Đăng ký `"podcast"` vào `MediaSourceFactory`
Tại nơi khởi tạo dependencies ([backend/app/api/endpoints/ingestion.py](file:///c:/KOUPC/study/5th/KTPM/code/dictation-web/backend/app/api/endpoints/ingestion.py)):

```python
factory.register(
    "podcast",
    lambda url: PodcastSource(url, downloader),
)
```

---

## Lệnh chạy kiểm chứng ngay trên màn hình Demo

Chạy bộ test kiểm chứng `PodcastSource` hoạt động ngay với `MediaSourceFactory` và `IngestMediaUseCase`:

```powershell
cd backend
pytest tests/unit/ingestion/test_podcast_source.py -v
```

Hoặc gửi request tới endpoint `POST /api/v1/ingestion/url` với `"kind": "podcast"`:
```json
{
  "url": "https://cdn.podcast.example.com/episodes/ep01.mp3",
  "kind": "podcast",
  "language": "en"
}
```
