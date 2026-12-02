# Component diagram — hệ thống dictation-web

Tài liệu này là **mục 8.2 "component diagram"** trong danh sách tài liệu cần nộp
(`PLAN_Dictation_App.md`). Sơ đồ vẽ theo đúng cây thư mục và `docker-compose.yml`
hiện có trong repo, không phải theo bản kế hoạch gốc.

- Sơ đồ lớp của 15 pattern: [class-diagrams-patterns.md](class-diagrams-patterns.md)
- Sequence diagram luồng đăng nhập: [sequence-login.md](sequence-login.md)
- ERD: [../erd.md](../erd.md) — hợp đồng API: [../api-contract.md](../api-contract.md)

---

## 1. Mức triển khai (deployment / container)

Năm container trong `docker-compose.yml`, cùng mạng `app-network`:

~~~mermaid
flowchart LR
    browser["Trình duyệt<br/>người học"]

    subgraph host["Docker host — app-network"]
        fe["app-frontend<br/>nginx + React build<br/>cổng 3000 → 80"]
        api["app-api<br/>FastAPI / uvicorn<br/>cổng 8000"]
        worker["app-worker<br/>python -m app.worker<br/>(không mở cổng)"]
        pg[("app-postgres<br/>postgres:17-alpine<br/>cổng 5432")]
        redis[("app-redis<br/>redis:7-alpine<br/>cổng 6379")]
    end

    browser -->|"HTTP /, tài sản tĩnh"| fe
    browser -->|"REST /api/v1, SSE"| api
    fe -.->|"nginx proxy khi cần"| api
    api -->|"SQLAlchemy async"| pg
    api -->|"LPUSH command, INCR seq, progress"| redis
    worker -->|"BRPOP command"| redis
    worker -->|"session riêng"| pg
~~~

| Container | Dockerfile / image | Vai trò | Phụ thuộc khởi động |
|---|---|---|---|
| `app-frontend` | `frontend/Dockerfile` (build Vite rồi nginx) | Giao diện React, phục vụ tài sản tĩnh | `api` |
| `app-api` | `backend/Dockerfile` | Adapter đầu vào REST, chạy `alembic upgrade head` khi start | `postgres` healthy, `redis` healthy |
| `app-worker` | `backend/Dockerfile.worker` | Adapter đầu vào hàng đợi, chạy pipeline xử lý media | `postgres` healthy, `redis` healthy |
| `app-postgres` | `postgres:17-alpine` | Lưu trữ bền (volume `postgres-data`) | — |
| `app-redis` | `redis:7-alpine` | Hàng đợi command, tiến độ job, cache transcript (volume `redis-data`) | — |

**Ghi chú tích hợp.** API và worker là **hai tiến trình khác nhau**, mỗi bên có
session DB riêng (quyết định đã chốt giữa A và C, xem `../PART_C_DESIGN.md`).
Compose hiện **chưa chia sẻ thư mục media** giữa `api` và `worker`, nên file
upload phải đi qua storage key hoặc volume dùng chung trước khi nối pipeline thật.

---

## 2. Mức component (Hexagonal — Ports & Adapters)

Mũi tên là **hướng phụ thuộc lúc biên dịch** (ai import ai), không phải hướng dữ
liệu. Mọi mũi tên đều trỏ **vào trong**: `domain/` không import tầng nào khác.
Quy tắc này được `backend/tests/test_architecture.py` kiểm tự động.

~~~mermaid
flowchart TB
    subgraph in["Adapter đầu vào (driving)"]
        rest["app/api<br/>router · endpoints · schemas<br/>middleware · dependencies"]
        wloop["app/worker<br/>WorkerLoop · SessionPerCommandHandler"]
    end

    subgraph app["Application — use case, facade, command"]
        uc["use_cases/<br/>RegisterUser · AuthenticateUser · RefreshTokens<br/>ManageLessons · ManageProfile · ManageSettings<br/>SubmitMediaJob · practice/*"]
        fac["facades/<br/>LessonFacade · PracticeFacade"]
        cmd["commands/ · handlers/<br/>ProcessMediaCommand · ProcessMediaHandler"]
        dec["decorators/<br/>TimedUseCase"]
        mfac["factory.py<br/>MediaSourceFactory"]
    end

    subgraph dom["Domain core — không import thư viện ngoài"]
        ent["entities/<br/>User · Lesson · Sentence · Job<br/>PracticeSession · Attempt"]
        vo["value_objects/<br/>Email · PasswordHash · Role<br/>JobStatus · SourceType · WordDiff"]
        svc["services/<br/>scoring/* · word_aligner · text_normalizer<br/>cloze · hint_service · feedback_report_builder"]
        ports["ports/ + repositories/<br/>BaseRepository · MediaSource · TranscriberPort<br/>ScoringStrategy · CachePort · TokenService<br/>PasswordHasher · SentenceReader · CommandQueue"]
    end

    subgraph out["Adapter đầu ra (driven)"]
        db["infrastructure/database<br/>SQLAlchemy models + 6 repository<br/>session · unit_of_work"]
        mem["infrastructure/memory<br/>5 repository in-memory (test/dev)"]
        ai["infrastructure/ai<br/>CachedTranscriber · FakeTranscriber"]
        cache["infrastructure/cache<br/>RedisCache · InMemoryCache"]
        msg["infrastructure/messaging<br/>RedisCommandQueue · FakeCommandQueue · queue_client"]
        sec["infrastructure/security<br/>JWTService · Argon2PasswordHasher"]
        src["infrastructure/adapters/sources<br/>LocalFileSource"]
        prac["infrastructure/practice<br/>SqlAlchemySentenceReader · SampleSentenceReader"]
        cfg["infrastructure/config<br/>Settings"]
    end

    root["app/container.py<br/>composition root"]

    rest --> uc
    rest --> fac
    wloop --> cmd
    uc --> ports
    fac --> uc
    cmd --> ports
    dec --> uc
    mfac --> ports
    uc --> ent
    svc --> vo
    ent --> vo
    ports --> ent

    db -.->|implements| ports
    mem -.->|implements| ports
    ai -.->|implements| ports
    cache -.->|implements| ports
    msg -.->|implements| ports
    sec -.->|implements| ports
    src -.->|implements| ports
    prac -.->|implements| ports

    root --> out
    root --> app
    cfg --> root
~~~

### Danh sách port và adapter

| Port (domain) | Adapter thật | Adapter test/dev |
|---|---|---|
| `BaseRepository[T, ID]`, `UserRepository`, `LessonRepository`, `JobRepository`, `UserSettingsRepository` | `infrastructure/database/repositories/*` (SQLAlchemy) | `infrastructure/memory/*` |
| `AttemptRepository`, `PracticeSessionRepository` | `SqlAlchemyAttemptRepository`, `SqlAlchemyPracticeSessionRepository` | fake trong `tests/fakes` |
| `MediaSource` | `LocalFileSource` | `FakeMediaSource` (tests) |
| `TranscriberPort` | `CachedTranscriber` bọc adapter thật (Whisper — đợt 3 của C) | `FakeTranscriber` |
| `CachePort` | `RedisCache` | `InMemoryCache` |
| `CommandQueue` | `RedisCommandQueue` (Redis list `LPUSH`/`BRPOP`) | `FakeCommandQueue` |
| `TokenService` | `JWTService` (PyJWT, HS256) | — |
| `PasswordHasher` | `Argon2PasswordHasher` | — |
| `SentenceReader` | `SqlAlchemySentenceReader` | `SampleSentenceReader` |
| `ScoringStrategy` | 4 chiến lược trong `domain/services/scoring/` (logic thuần, không cần adapter) | — |
| `UnitOfWork` | `SqlAlchemyUnitOfWork` | `InMemoryUnitOfWork` |

---

## 3. Component phía frontend

~~~mermaid
flowchart TB
    subgraph pages["pages/ + layouts/ + routes/"]
        p["LoginPage · CreateLessonPage · PracticePage<br/>LessonLibraryPage · DashboardPage · AdminPage"]
    end

    subgraph feat["features/ + components/"]
        f["practice/ (AudioSegmentController, DictationInputBox,<br/>WordDiffViewer, LessonSummaryPanel, audioEngine)<br/>library/ · job/ (GlobalJobTracker) · common/"]
    end

    subgraph hooks["hooks/"]
        h["useJobProgress · usePlayerStateMachine"]
    end

    subgraph svcs["services/ — một tầng gọi API duy nhất"]
        s["authService · lessonService · jobService · practiceService"]
    end

    subgraph store["store/ — Zustand"]
        st["authStore · jobStore · toastStore · appConfigStore"]
    end

    subgraph pat["patterns/ — 3 pattern của E"]
        px["proxy/<br/>ApiClientProxy · RealHttpClient · MockHttpClient"]
        ob["observer/<br/>JobProgressSubject · SseJobTransport · MockJobTransport"]
        stt["state/<br/>PlayerContext · PlayerStates (5 trạng thái)"]
    end

    api["Backend REST /api/v1 + SSE"]

    p --> f
    p --> h
    f --> h
    h --> stt
    h --> ob
    p --> s
    f --> s
    s --> px
    h --> st
    ob --> st
    px --> st
    px --> api
    ob --> api
~~~

Hai điểm cần nhớ khi vấn đáp:

1. **Không component nào gọi `fetch` trực tiếp.** Mọi lời gọi HTTP đi qua
   `services/*` rồi qua `ApiClientProxy` (Proxy, pattern #15), nơi tập trung
   việc gắn JWT, refresh khi 401, cache GET và retry.
2. **Tiến độ job không do component tự lắng nghe.** `JobProgressSubject`
   (Observer, pattern #13) giữ một kết nối SSE cho mỗi job và phát lại cho mọi
   observer đã `subscribe`, nên nhiều phần UI cùng theo một job vẫn chỉ có một
   kết nối.

---

## 4. Ranh giới trách nhiệm theo thành viên

| Thành viên | Component phụ trách |
|---|---|
| **A** | `api/middleware`, `api/dependencies/auth`, use case auth/profile/settings, `infrastructure/security`, `infrastructure/database` (session, UoW, repository), `infrastructure/config`, `container.py`, Docker, CI |
| **B** | `application/factory.py`, `infrastructure/adapters/sources/*`, `domain/ports/media_source.py`, `domain/services/media_hash.py` |
| **C** | `domain/entities/job*.py`, `application/commands`, `application/handlers`, `app/worker/*`, `infrastructure/messaging/*`, `infrastructure/ai/*` |
| **D** | `domain/services/scoring/*`, `word_aligner.py`, `text_normalizer.py`, `cloze.py`, `hint_service.py`, `feedback_report_builder.py`, `application/use_cases/practice/*`, `application/facades/*`, `infrastructure/practice/*` |
| **E** | toàn bộ `frontend/src` |
