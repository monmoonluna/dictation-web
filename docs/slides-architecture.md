---
marp: true
theme: default
paginate: true
header: 'Hệ thống luyện nghe chép chính tả — phần Kiến trúc'
---

<!--
Slide phần kiến trúc, nhiệm vụ 11.6 của A.

Render:  npx @marp-team/marp-cli docs/slides-architecture.md -o slides.pdf
Trình bày: npx @marp-team/marp-cli -s docs/slides-architecture.md
Không cài gì: đọc thẳng file này trên GitHub, mỗi `---` là một slide.

Giữ ở dạng Markdown + Mermaid theo quy ước trong docs/README.md: sửa được cùng
code, review được trong PR, không có file nhị phân nào phải commit.

Số liệu đối chiếu `develop` tại 9d3950b (2026-12-12). Đo lại coverage trước khi
bảo vệ: docs/test-coverage-report.md.
-->

# Hệ thống luyện nghe chép chính tả

**Phần Kiến trúc**

Hexagonal Architecture + Job Queue · 15 vị trí design pattern

Nhóm 5 người · FastAPI · PostgreSQL · Redis · React · Docker Compose

---

## Bài toán

Người học cần **nghe chép chính tả** từ nội dung thật, không phải bài mẫu có sẵn.

Đưa vào một URL YouTube hoặc một file âm thanh → hệ thống tự:

1. Lấy media, tách và chuẩn hóa âm thanh
2. Lấy phụ đề có sẵn, hoặc nhận dạng giọng nói
3. Tách câu, đồng bộ mốc thời gian
4. Dựng bài luyện tương tác có chấm điểm

**Ràng buộc đặt ra kiến trúc:** bước 2 chạy *vài phút*. Không thể để người dùng
ngồi chờ một HTTP request.

---

## Ba mục tiêu kiến trúc

| Mục tiêu | Nghĩa là | Chứng minh khi demo |
|---|---|---|
| **Extensibility** | Thêm nguồn media hoặc thuật toán chấm mới **không sửa code lõi** | Thêm một `ScoringStrategy` live, ngay trên màn hình |
| **Asynchronous** | Việc nặng chạy nền, API trả `job_id` ngay | Đang xử lý vẫn dùng được chức năng khác |
| **Decoupling** | Nghiệp vụ không dính thư viện bên thứ ba | Chạy test với `FakeTranscriber`, không cần Whisper |

Ba mục tiêu này là lý do chọn kiến trúc, không phải hệ quả của nó.

---

## Architecture pattern: Hexagonal (Ports & Adapters)

```mermaid
flowchart TB
    FE["React Frontend"] <--> API["API layer — FastAPI<br/>endpoints, schemas, dependencies"]
    API --> APP["Application<br/>use cases, commands, handlers, facades"]
    APP --> DOM["DOMAIN CORE<br/>Lesson · Sentence · Job · Attempt<br/>không biết thư viện ngoài nào"]
    DOM -.->|"định nghĩa"| PORTS["Ports — interface"]
    PORTS -.->|"được cài bởi"| INF["Infrastructure<br/>PostgreSQL · Redis · FFmpeg · Whisper · yt-dlp"]
    APP --> Q[("Redis queue")]
    Q --> W["Worker process"]
    W --> APP
```

**Một quy tắc duy nhất:** phụ thuộc hướng **vào trong**. `domain/` không import
gì của hạ tầng. Thư viện ngoài chỉ xuất hiện trong `infrastructure/`.

---

## Quy tắc đó được **máy** canh, không phải người

`backend/tests/test_architecture.py` đọc import của từng file trong mỗi lớp:

```python
TECHNOLOGIES   = ("redis", "sqlalchemy", "celery", "fastapi", "starlette",
                  "faster_whisper", "whisper", "ffmpeg", "yt_dlp")
ADAPTER_LAYERS = ("app.infrastructure", "app.api", "app.worker")

FORBIDDEN = {
    "domain":      (*TECHNOLOGIES, *ADAPTER_LAYERS, "app.application"),
    "application": (*TECHNOLOGIES, *ADAPTER_LAYERS),
}
```

Một import sai hướng làm **CI đỏ**, không phải chờ ai đó để ý lúc review.

> Đây là câu trả lời cho "làm sao biết Hexagonal không bị phá dần?"

---

## Vì sao Job Queue, không phải request dài

```mermaid
sequenceDiagram
    autonumber
    participant FE as Frontend
    participant API as FastAPI
    participant Q as Redis list
    participant W as Worker
    FE->>API: POST /lessons/{id}/jobs
    API->>Q: LPUSH ProcessMediaCommand
    API-->>FE: 202 Accepted {job_id}
    FE->>API: GET /jobs/{job_id}/events (SSE)
    W->>Q: BRPOP
    W->>W: prepare → transcribe → segment
    W-->>API: tiến độ từng bước
    API-->>FE: percent=100, DONE
```

**202, không phải 201:** công việc được *nhận*, chưa *xong*.

Queue là Redis list + worker asyncio tự viết, **sau cổng `CommandQueue`** — đổi
sang Celery chỉ cần thêm một adapter, không sửa use case.

---

## 15 vị trí pattern, chia đều 3 người một

| Người | Pattern | Dùng ở đâu |
|---|---|---|
| **A** | Repository · Singleton · Decorator | Truy cập dữ liệu · `Settings`/`DatabasePool`/`QueueClient` · cache transcript + đo thời gian use case |
| **B** | Factory · Adapter · Template Method | Chọn nguồn media · bọc yt-dlp/FFmpeg/caption · cố định thứ tự ingestion |
| **C** | Command · State · Chain of Responsibility | Việc trong queue · 7 trạng thái của `Job` · chuỗi 7 bước tách câu |
| **D** | Strategy · Facade · Builder | 4 thuật toán chấm · gom một lượt luyện · dựng báo cáo phản hồi |
| **E** | Observer · State · Proxy | SSE tiến độ · state machine của player · `ApiClientProxy` |

**15/15 đều có code và test trong `develop`** — không có pattern nào chỉ nằm trên giấy.

---

## Pattern minh họa 1 — Decorator: `CachedTranscriber`

```mermaid
classDiagram
    class TranscriberPort {
        <<interface>>
        +transcribe(audio, options) TranscriptionResult
        +fingerprint: str
    }
    class WhisperTranscriber
    class FakeTranscriber
    class CachedTranscriber {
        -inner: TranscriberPort
        -cache: CachePort
    }
    TranscriberPort <|.. WhisperTranscriber
    TranscriberPort <|.. FakeTranscriber
    TranscriberPort <|.. CachedTranscriber
    CachedTranscriber o--> TranscriberPort : bọc
```

Cùng interface ở cả hai đầu → **xếp chồng được**, và người gọi không biết có cache.

Khóa cache = `sha256(bytes)` + fingerprint model + ngôn ngữ + có/không timestamp.
Sáu bản vá cho đúng bốn chữ "cùng một audio": lệch model, lỗi cache, TTL=0,
đụng ngôn ngữ.

---

## Pattern minh họa 2 — Strategy: thuật toán chấm

```mermaid
classDiagram
    class ScoringStrategy {
        <<interface>>
        +score(expected, actual) ScoringResult
    }
    ScoringStrategy <|.. ExactMatchScoring
    ScoringStrategy <|.. WordByWordScoring
    ScoringStrategy <|.. LevenshteinScoring
    ScoringStrategy <|.. WerScoring
    ScoringStrategyRegistry --> ScoringStrategy : tự quét và đăng ký
```

Registry **tự quét** nên thêm một thuật toán = thêm **một file**, không sửa
`if/elif` nào, không sửa API, không sửa frontend.

> Đây chính là phần demo extensibility: thêm `FirstWordStrategy` live trong 3 phút.

---

## Luồng dài nhất: "dán URL → ra bài tập"

```mermaid
flowchart LR
    A["POST /lessons<br/>201 draft"] --> B["POST /lessons/{id}/jobs<br/>202 + job_id"]
    B --> C[("Redis queue")]
    C --> D["claim<br/>PENDING→DOWNLOADING"]
    D --> E["IngestionMediaPreparer<br/>+ FFmpeg → WAV 16kHz"]
    E --> F{"Có phụ đề<br/>thủ công?"}
    F -->|Có| H["SEGMENTING<br/>(bỏ qua Whisper)"]
    F -->|Không| G["TRANSCRIBING<br/>CachedTranscriber → Whisper"]
    G --> H
    H --> I["Chuỗi 7 bước tách câu"]
    I --> J["DONE + lesson ready<br/>một transaction"]
```

Hai đường, **một đích**: cả hai kết thúc ở cùng chuỗi `PipelineHandler`, nên quy
tắc tách câu chỉ có một bản. Chi tiết: `docs/diagrams/sequence-url-to-lesson.md`.

---

## Những đánh đổi đã chọn, và biết là đánh đổi

| Quyết định | Được | Mất |
|---|---|---|
| Redis list + worker tự viết, thay Celery | Hiểu và debug được toàn bộ, ít phụ thuộc | Không có retry/scheduling sẵn như Celery |
| Job "treo" đo bằng `updated_at`, không heartbeat | Đơn giản, không cần worker ghi nhịp | Chỉ biết "im lặng quá lâu", không biết "worker đã chết" |
| Rate limit cửa sổ cố định, Redis chết thì **mở** | Redis sự cố không làm sập đăng nhập | Ranh giới cửa sổ cho phép tối đa gấp đôi |
| Bài học của người khác trả **404**, không 403 | Không lộ sự tồn tại của bài private | Client khó phân biệt "không có" và "không được xem" |
| Phụ đề tự động **không** dùng, rơi về Whisper | Câu không bị cụt 0,01 giây | Chậm hơn, tốn CPU hơn |

Mỗi dòng là một câu hỏi vấn đáp đã chuẩn bị sẵn câu trả lời.

---

## Chất lượng: con số thật

| | Kết quả |
|---|---|
| Backend test | **2.565 pass** / 206 skip (đo 29/12, Windows không có service) |
| Frontend test | **328 pass** / 26 file (vitest) |
| Coverage | backend **91,8 %** (8.759/9.539 dòng lệnh) · frontend **89,5 %** — đo lại 29/12 trên `59b9d40`, chạy khan đúng như bản 6/12 nên so sánh được |
| CI | 3 job — Backend (lint + migration + pytest + OpenAPI check), Frontend (lint + test + build + types), Docker build |
| Docker | 5 container, `docker compose up` chạy cả hệ thống |
| Base image | pin theo digest cả 6, Dependabot tự bump |

Integration test chạy với **PostgreSQL và Redis thật** trong CI, không mock.
`docs/openapi.json` sinh tự động và **CI chặn nếu lệch** với code.

---

## Còn hở chỗ nào (nói trước khi bị hỏi)

- **Lỗi audio biểu hiện bằng việc đọc to đáp án.** `usePlayerStateMachine` bắt
  mọi lỗi của `GET /lessons/{id}/media` rồi lặng lẽ rơi về engine `speech_clock`,
  mà engine đó đọc chính câu người học phải chép. Một lần đã xảy ra thật với bài
  seed (sửa ở #90), nhưng **cái phễu vẫn còn**: lỗi mạng hay 409 đều rơi vào đó,
  không toast, không log. Đây là chỗ hở nặng nhất còn lại.
- **Bài YouTube xử lý trước 12/12 không có bản copy** nên trả 409
  `MEDIA_NOT_STORED`; từ #88 worker lưu lại chính byte đã tải, nhưng bài cũ thì
  không có. Kèm câu hỏi bản quyền khi lưu audio YouTube.
- **`VITE_API_MODE` mặc định vẫn `mock`** — nay là quyết định demo, không phải
  thiếu endpoint: upload và phát audio đều đã có API thật.
- **Không có E2E trên trình duyệt** (Playwright/Cypress trong plan mục 7.4).
  Thay bằng integration test trọn luồng qua PostgreSQL/Redis thật ở #70.
- **Đường YouTube đã có code nhưng chưa chạy với video thật qua worker** — mới
  kiểm bằng cue lấy từ log.
- **Hai quy ước thư mục**: `infrastructure/adapters/` giữ tên cũ có chủ ý (đổi
  tên chạm 46 import, không đổi hành vi); quy ước mới đã viết vào `CONTRIBUTING.md`.
- **Seed demo**: guard `APP_ENV` chỉ chặn môi trường *khai sai*, không chặn môi
  trường *không khai*.

Biết chỗ hở và nói ra được là một phần của "kiến trúc tốt".

---

## Tóm lại

**Hexagonal + Queue** không phải để cho sang: nó là câu trả lời trực tiếp cho
"Whisper chạy vài phút" và "ba tháng nữa muốn thêm nguồn media khác".

- Phụ thuộc hướng vào trong, và **CI canh chuyện đó**
- 15 vị trí pattern, mỗi cái giải một vấn đề cụ thể, đều có test
- Thêm nguồn media hay thuật toán chấm = thêm **một class**
- Việc nặng ở worker; API luôn trả lời trong vài chục ms

**Câu hỏi?**

Tài liệu: `docs/README.md` · Sơ đồ: `docs/diagrams/` · Pattern: `docs/PART_*_DESIGN.md`
