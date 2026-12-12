# Sequence diagram: "dán URL → ra bài tập"

> Tài liệu cần nộp mục 2 của [`PLAN_Dictation_App.md`](../../PLAN_Dictation_App.md).
> Đối chiếu với code trên `develop` tại `9d3950b` (2026-12-12). Mọi tên lớp,
> tên route và tên trạng thái dưới đây đều lấy từ code, không phải thiết kế dự định.
>
> Luồng đăng nhập ở [`sequence-login.md`](sequence-login.md). Sơ đồ trạng thái của
> `Job` ở [`PART_C_DESIGN.md`](../PART_C_DESIGN.md).

Đây là luồng dài nhất của hệ thống và cũng là luồng demo chính: người dùng dán
một URL YouTube, API trả `job_id` ngay, worker làm việc nặng ở nền, và bài học
chuyển sang `ready` với các câu đã có mốc thời gian.

---

## 1. Toàn cảnh

Ba chặng, cắt nhau ở hai chỗ: API trả lời xong trước khi worker bắt đầu, và
worker ghi kết quả xong trước khi người dùng mở bài luyện.

```mermaid
sequenceDiagram
    autonumber
    actor U as Người dùng
    participant FE as Frontend<br/>CreateLessonPage
    participant API as FastAPI<br/>api/endpoints
    participant DB as PostgreSQL
    participant Q as Redis list<br/>CommandQueue
    participant W as Worker<br/>WorkerLoop

    rect rgb(238, 245, 255)
    note over U, DB: Chặng 1 — tạo bài học (đồng bộ, vài chục ms)
    U->>FE: Dán URL YouTube, chọn ngôn ngữ
    FE->>API: POST /api/v1/lessons<br/>{source_type: youtube, source_url, title, language}
    API->>API: CreateLesson.execute(CreateLessonCommand)
    API->>DB: INSERT lesson (status=draft, owner=user)
    API-->>FE: 201 Created {id, status: "draft"}
    end

    rect rgb(240, 250, 240)
    note over FE, Q: Chặng 2 — nộp job (đồng bộ, trả về ngay)
    FE->>API: POST /api/v1/lessons/{id}/jobs
    API->>API: JobRateLimitDep.check(user_id)
    API->>API: SubmitMediaJob.execute(lesson_id, user_id)
    API->>DB: INSERT job (status=PENDING, attempt=1)
    API->>Q: LPUSH ProcessMediaCommand{job_id, attempt}
    API-->>FE: 202 Accepted {job_id}<br/>Location: /api/v1/jobs/{job_id}
    FE->>API: GET /api/v1/jobs/{job_id}/events (SSE)
    end

    rect rgb(255, 248, 235)
    note over W, DB: Chặng 3 — worker xử lý (nền, vài giây đến vài phút)
    W->>Q: BRPOP ProcessMediaCommand
    W->>W: ProcessMediaHandler.handle(command)
    note over W: Chi tiết ở mục 2
    W->>DB: UPDATE job (DONE), UPDATE lesson (ready) + INSERT sentences
    API-->>FE: SSE: percent=100, status=DONE
    end

    FE->>API: GET /api/v1/lessons/{id}
    API-->>FE: 200 {status: "ready", sentences: [...]}
    U->>FE: Bắt đầu luyện tập
```

**Vì sao tách hai lần gọi (`POST /lessons` rồi `POST /lessons/{id}/jobs`)?**
Bài học là tài nguyên, job là một lần chạy trên tài nguyên đó. Tách ra thì chạy
lại sau khi lỗi chỉ là nộp job mới cho cùng bài học, không phải tạo lại bài.
API trả **202**, không phải 201: công việc được *nhận*, chưa *xong*.

---

## 2. Bên trong worker

`ProcessMediaHandler` là nơi duy nhất quyết định thứ tự. Mỗi lần đổi trạng thái
là một transaction ngắn, để hủy hoặc lỗi không bị chặn sau cả phút phiên âm.

```mermaid
sequenceDiagram
    autonumber
    participant W as WorkerLoop
    participant H as ProcessMediaHandler
    participant DB as PostgreSQL
    participant P as IngestionMediaPreparer
    participant YT as YouTubeSource<br/>+ CaptionAdapter
    participant FF as FFmpegAdapter
    participant T as CachedTranscriber<br/>→ WhisperTranscriber
    participant CH as Chuỗi tách câu

    W->>H: handle(ProcessMediaCommand)
    H->>DB: jobs.claim(job_id, attempt)<br/>PENDING → DOWNLOADING
    H->>DB: lessons.find_by_id(job.lesson_id)

    H->>P: prepare(lesson)
    P->>YT: get_media()
    YT-->>P: MediaFile (bytes)
    P->>FF: Chuẩn hóa về WAV 16 kHz mono
    FF-->>P: ProcessedAudio + duration_seconds
    P->>YT: get_captions(language)
    alt Có phụ đề thủ công, đúng ngôn ngữ
        YT-->>P: CaptionTrack (có mốc thời gian)
        P-->>H: PreparedMedia(has_timed_captions=True, captions=[...])
    else Không có, hoặc chỉ có phụ đề tự động
        YT-->>P: None
        P-->>H: PreparedMedia(has_timed_captions=False, audio=WAV)
    end

    alt has_timed_captions — bỏ qua Whisper
        H->>DB: advance → SEGMENTING
    else Phải phiên âm
        H->>DB: advance → TRANSCRIBING
        H->>T: transcribe(audio, options, on_progress)
        T->>T: Tra cache theo sha256(bytes) + fingerprint + ngôn ngữ
        alt Cache hit
            T-->>H: TranscriptionResult (từ Redis)
        else Cache miss
            T->>T: WhisperTranscriber.transcribe(...)
            loop Mỗi segment
                T-->>H: on_progress(segments_done)
                H->>DB: progress.save(percent, "Transcribing segment N")
            end
            T->>T: Ghi kết quả vào cache (TTL)
        end
        H->>DB: advance → SEGMENTING
    end

    H->>CH: handle(PipelineContext.from_segments(segments, duration))
    note over CH: CleanText → DropMusicTags → SplitSentences →<br/>MergeShortOrSplitLong → MergeShortCaptions →<br/>AlignTimestamps → ValidateTimestamps
    CH-->>H: context.sentences

    H->>DB: Một transaction: jobs.complete(DONE)<br/>+ lessons.replace_sentences()<br/>+ lesson.status = ready
    H->>DB: progress.save(percent=100)
```

**Hai đường, một đích.** Phụ đề thủ công có sẵn mốc thời gian nên đi đường
nhanh, bỏ hẳn Whisper (PR #84). Phụ đề tự động thì không: không có dấu câu,
không có mốc từng từ, nên worker cố ý **không** dùng và rơi về Whisper. Dù đi
đường nào, cả hai đều kết thúc ở cùng một chuỗi `PipelineHandler`, nên quy tắc
tách câu chỉ có một bản.

---

## 3. Luồng lỗi và luồng hủy

```mermaid
sequenceDiagram
    autonumber
    actor U as Người dùng
    participant API as FastAPI
    participant DB as PostgreSQL
    participant H as ProcessMediaHandler

    alt Queue không với tới được lúc nộp job
        API->>DB: job = FAILED/TRANSIENT, lesson = failed
        API-->>U: 503 QUEUE_UNAVAILABLE<br/>(gọi lại = job mới)
    end

    alt Media hỏng / quá dài / SSRF
        H->>DB: fail_running(PERMANENT), lesson = failed
        note over H: Chạy lại cũng thế — không retry
    else Lỗi tạm (mạng, Redis, ghi DB)
        H->>DB: fail_running(TRANSIENT)
        note over H: Sweeper hoặc POST /jobs/{id}/retry nhặt lại
    end

    alt Người dùng hủy giữa lúc phiên âm
        U->>API: POST /api/v1/jobs/{job_id}/cancel
        API->>DB: Đặt cờ cancel_requested
        H->>DB: Thăm dò cờ giữa các segment
        H->>DB: job = CANCELLED, nhả lesson về draft
        note over H: Hủy thắng lỗi: job đã CANCELLED<br/>thì lỗi sau đó không ghi đè
    end
```

Job "treo" được xác định bằng `updated_at` của dòng job, **không** phải heartbeat
của worker: nghĩa là "im lặng quá lâu", không phải "worker đã chết". Đây là đánh
đổi có chủ ý, cần nói rõ khi bảo vệ (vấn đề #18 trong file track của A).

---

## 4. Ba mục tiêu kiến trúc đọc được trên sơ đồ

| Mục tiêu | Thấy ở đâu trong sơ đồ |
|---|---|
| **Asynchronous** | Chặng 2 kết thúc ở `202 Accepted` trước khi chặng 3 bắt đầu. API không bao giờ chờ Whisper. Tiến độ đi riêng qua SSE `GET /jobs/{id}/events` |
| **Extensibility** | `YouTubeSource` ở mục 2 có thể đổi sang `LocalFileSource` hoặc `PodcastSource` mà `ProcessMediaHandler` không đổi một dòng — cả ba đều là `MediaSource` |
| **Decoupling** | `CachedTranscriber` bọc `WhisperTranscriber` qua cùng `TranscriberPort`; test chạy trọn luồng này với `FakeTranscriber`, không cần Whisper |
