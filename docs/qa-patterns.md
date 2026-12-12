# Hỏi đáp: "Vì sao dùng pattern này ở đây?"

> Nhiệm vụ 12.4. Chuẩn bị cho mục 7 của kịch bản demo (`PLAN_Dictation_App.md` mục 9).
> Sơ đồ lớp và code đầy đủ ở [`diagrams/class-diagrams-patterns.md`](diagrams/class-diagrams-patterns.md).
>
> **Cách dùng:** mỗi pattern có ba dòng. *Câu trả lời* là 1–2 câu nói ra miệng.
> *Hỏi tiếp* là câu hội đồng sẽ hỏi sau đó — đây mới là chỗ ăn điểm hoặc mất điểm.
> *Nói thật* là phần đánh đổi; **nói ra trước khi bị hỏi** thì nó là hiểu biết, bị
> hỏi mới nói thì nó là lỗ hổng.

---

## Nguyên tắc chung khi trả lời

1. **Trả lời bằng vấn đề, không bằng tên pattern.** "Vì Whisper chạy vài phút nên
   API không thể chờ" là câu trả lời. "Vì em dùng Command pattern" không phải.
2. **Chỉ được một lý do.** Pattern giải một vấn đề cụ thể. Kể ba lợi ích chung
   ("dễ bảo trì, dễ mở rộng, dễ test") là dấu hiệu chưa hiểu mình làm gì.
3. **Có test chứng minh thì chỉ vào test.** Mọi pattern ở đây đều có test; đó là
   bằng chứng pattern *đang hoạt động*, không phải chỉ có mặt trong code.
4. **Bị hỏi câu không biết:** "Chỗ đó em chưa kiểm, em chỉ biết chắc đến mức X."
   Đoán sai ở một chi tiết làm mất lòng tin vào toàn bộ phần còn lại.

---

## A — Trưởng nhóm, Backend nền tảng

### 1. Repository
`app/domain/ports/repository.py`, `app/domain/repositories/*`

- **Trả lời:** Để đổi được chỗ lưu dữ liệu mà không sửa use case. Use case nhận
  `LessonRepository` — một port — nên bản SQLAlchemy và bản in-memory thay nhau
  được.
- **Hỏi tiếp:** *"Dùng SQLAlchemy rồi thì Repository có dư không? Session cũng là
  một lớp trừu tượng rồi."* → Không dư vì nó là thứ làm test chạy không cần
  Postgres: 2.537 test backend chạy trên máy không có database nào. Nếu chỉ có
  SQLAlchemy thì mỗi test phải dựng schema thật.
- **Nói thật:** `LessonRepository` có `search(LessonQuery)` — một hàm riêng cho
  nhu cầu lọc của tầng trên. Đó là chỗ port bị rò rỉ: thêm kiểu lọc mới thì phải
  sửa cả port lẫn hai bản cài. Repository thuần chỉ nên có CRUD; đây là đánh đổi
  có ý thức để tránh tự viết query builder.

### 2. Singleton
`app/infrastructure/config/settings.py` — `@lru_cache(maxsize=1)`

- **Trả lời:** Config phải đọc một lần. `get_settings()` bọc `lru_cache(maxsize=1)`
  nên mọi nơi thấy cùng một object `Settings`.
- **Hỏi tiếp:** *"Singleton là anti-pattern mà, nó là biến toàn cục có vỏ bọc."*
  → Đúng với Singleton tự viết `_instance` + `getInstance()`, vì nó vừa là
  singleton vừa tự quyết định mình được tạo lúc nào, và không test được. Ở đây
  `lru_cache` đứng **ngoài** class: `Settings(...)` vẫn tạo tự do, test tự dựng
  `Settings` riêng, và `get_settings.cache_clear()` xoá được. Cái được chia sẻ là
  *kết quả*, không phải quyền tạo.
- **Nói thật:** Container (`app/container.py`) cũng là một dạng singleton theo
  process. Lợi là FFmpeg/Whisper adapter không bị tạo lại mỗi request; giá là
  trạng thái sống suốt đời process, nên test nào đụng tới phải tự dọn.

### 3. Decorator
`app/infrastructure/ai/cached_transcriber.py` — `CachedTranscriber`

- **Trả lời:** Transcribe là việc đắt nhất trong hệ (Whisper, hàng phút trên CPU).
  `CachedTranscriber` bọc `TranscriberPort`, băm media bằng SHA-256 và trả lại kết
  quả cũ. Whisper không biết có cache, cache không biết Whisper làm gì.
- **Hỏi tiếp:** *"Sao không cache ngay trong lớp Whisper?"* → Thì `FakeTranscriber`
  phải tự cache lại một lần nữa, và tắt cache sẽ phải sửa code thay vì đổi config.
  Nó cũng là **M2 "chống trùng"** của plan: hai người upload cùng một file thì
  người thứ hai không chạy Whisper lần nữa.
- **Nói thật:** Khoá cache gồm cả fingerprint model và ngôn ngữ (vá qua PR #25–#45)
  — thiếu nó thì đổi model vẫn trả kết quả model cũ. Đó là bug thật đã gặp, không
  phải phòng xa.

---

## B — Media Ingestion

### 4. Factory
`app/application/factory.py`, đăng ký ở `app/container.py`

- **Trả lời:** Người dùng gửi `source_type` là `local_file` / `youtube` /
  `podcast`; factory map chuỗi đó sang `MediaSource` tương ứng, nên use case không
  có `if` nào theo loại nguồn.
- **Hỏi tiếp:** *"Thêm nguồn mới thật sự không sửa code cũ?"* → **Không hẳn, và
  đây là chỗ phải nói thẳng.** Thêm `ScoringStrategy` thì đúng là một file
  (registry tự quét). Thêm **media source** thì phải sửa **3 chỗ**: giá trị trong
  `SourceType`, đăng ký ở `container.py`, và migration nới ràng buộc CHECK
  `source_type` trong DB. Phụ lục mục 11 của plan nói "chỉ thêm class" là nói quá.
- **Nói thật:** Lý do còn 3 chỗ là ràng buộc CHECK ở database — một quyết định có
  chủ ý (DB không nhận giá trị rác) đổi lấy việc mất tính "chỉ thêm file". Bỏ CHECK
  thì còn 2 chỗ. Chưa làm vì đổi ràng buộc DB hai ngày trước bảo vệ không đáng.

### 5. Adapter
`app/infrastructure/adapters/*`, `app/infrastructure/storage/local_media_storage.py`

- **Trả lời:** `yt-dlp`, FFmpeg và filesystem đều là thứ bên ngoài có API riêng.
  Mỗi adapter dịch API đó sang port của domain, nên domain không import thư viện
  nào.
- **Hỏi tiếp:** *"Chứng minh domain không phụ thuộc thư viện ngoài đi."* →
  `backend/tests/test_architecture.py` quét AST toàn bộ import và **CI fail** nếu
  `app/domain` import `sqlalchemy`, `redis`, `fastapi`... Không phải quy ước, là
  test.
- **Nói thật:** Thư mục tên `adapters/` lẫn cả `sources/` và `_safe_http.py` —
  tên đặt theo pattern chứ không theo công nghệ, lệch với quy ước còn lại.
  `CONTRIBUTING.md` mục 4.4 ghi rõ là cố ý giữ: đổi tên chạm 46 import ở 16 file
  mà không đổi hành vi gì.

### 6. Template Method
`app/domain/services/ingestion_template.py`

- **Trả lời:** Mọi nguồn media đều phải validate → fetch → tách audio, đúng thứ tự.
  Lớp cha giữ thứ tự đó, lớp con chỉ override `fetch()`.
- **Hỏi tiếp:** *"Sao không để mỗi nguồn tự làm cả ba bước?"* → Thì mỗi nguồn mới
  là một cơ hội quên validate. Bước dễ quên nhất là chặn SSRF; đặt nó trong
  skeleton nghĩa là nguồn mới được bảo vệ mà tác giả không cần biết SSRF là gì.
- **Nói thật:** Template Method ép kế thừa, nên một nguồn cần thứ tự khác sẽ phải
  phá skeleton. Với 3 nguồn hiện tại thì chưa xảy ra.

---

## C — Pipeline và Job

### 7. Command
`app/application/commands/process_media.py` — `ProcessMediaCommand`

- **Trả lời:** Whisper chạy hàng phút, HTTP request không chờ được. API đóng gói
  việc cần làm thành một `ProcessMediaCommand`, đẩy vào queue, trả `job_id` ngay
  (202). Worker lấy ra chạy.
- **Hỏi tiếp:** *"Sao không dùng Celery?"* → Celery kéo theo một mô hình thực thi
  riêng và che mất chỗ cần giải thích nhất khi bảo vệ. Queue ở đây là Redis list
  sau port `CommandQueue`, worker là vòng lặp asyncio tự viết — đủ cho một job
  queue có retry và cancel, và **đọc được trong một buổi**.
- **Nói thật:** Thiếu so với Celery: không có scheduler, không có fan-out, không có
  dead-letter queue. Job treo phát hiện bằng sweeper quét `updated_at`, **không có
  heartbeat** — worker bị kill đúng lúc thì job nằm đó tới khi sweeper chạy.

### 8. State (Job)
`app/domain/entities/job.py`, `app/domain/entities/job_states.py`

- **Trả lời:** Job đi `PENDING → DOWNLOADING → TRANSCRIBING → SEGMENTING → DONE`,
  rẽ `FAILED` / `CANCELLED`. Luật chuyển nằm trong entity nên không ai ghi được
  trạng thái không hợp lệ, kể cả worker.
- **Hỏi tiếp:** *"Sao không để worker tự set status?"* → Thì luật nằm rải trong
  worker và mỗi đường lỗi là một cơ hội viết sai. Chuyển sai giờ là
  `InvalidJobTransitionError` → **409**, có test.
- **Nói thật:** Hủy job là *xin hủy*: worker chỉ thấy ở checkpoint giữa các bước,
  nên một job đang trong Whisper vẫn chạy hết bước đó. Bài bị hủy thành `failed`
  với `error_message` cố định `"Processing was cancelled"` — frontend nhận ra bằng
  đúng chuỗi đó, nên chuỗi này là **một phần của hợp đồng API**.

### 9. Chain of Responsibility
`app/application/pipeline/` — `build_segmenting_pipeline()`

- **Trả lời:** Tách câu là 7 bước nối tiếp: `CleanText` → `DropMusicTags` →
  `SplitSentences` → `MergeShortOrSplitLong` → `MergeShortCaptions` →
  `AlignTimestamps` → `ValidateTimestamps`. Mỗi bước một handler, chuỗi dựng ở một
  chỗ bằng `link(...)`.
- **Hỏi tiếp:** *"Sao không viết một hàm 7 đoạn?"* → Vì thứ tự bước là thứ bị sửa
  nhiều nhất. `MergeShortCaptions` (PR #85) được chèn vào mà không bước nào khác
  phải biết. Mỗi handler test riêng được.
- **Nói thật:** Chuỗi cố định, không rẽ nhánh theo dữ liệu — tức là Chain of
  Responsibility dùng như pipeline, không dùng đúng nghĩa "handler tự quyết có xử
  lý hay chuyển tiếp".

---

## D — Chấm điểm và thống kê

### 10. Strategy
`app/domain/ports/scoring_strategy.py`, `app/domain/services/scoring/*`

- **Trả lời:** Có 4 cách chấm (`ExactMatchScoring`, `WordByWordScoring`,
  `LevenshteinScoring`, `WerScoring`). Người dùng chọn, không phải code chọn.
- **Hỏi tiếp:** *"Thêm thuật toán mới có phải sửa code cũ?"* → **Không — và đây là
  chỗ chứng minh được Open/Closed thật.** `ScoringStrategyRegistry` tự quét module
  nên thêm một file là xong; `docs/demo-extensibility.md` có kịch bản thêm
  `FirstWordStrategy` ngay trên màn hình.
- **Nói thật:** Đây là nơi duy nhất Open/Closed đạt trọn. Media source vẫn cần 3
  điểm sửa (xem #4). Nói "hệ thống mở rộng được" chung chung là nói quá; nói "chỗ
  chấm điểm mở rộng được bằng một file, chỗ nguồn media thì chưa" là đúng.

### 11. Facade
`app/application/facades/practice_facade.py` — `PracticeFacade`

- **Trả lời:** Nộp một câu chép chính tả cần: lấy session, chuẩn hóa text, chọn
  strategy, chấm, lưu attempt, cập nhật tiến độ. Facade cho API một hàm thay vì
  sáu bước.
- **Hỏi tiếp:** *"Facade khác use case ở đâu?"* → Use case là một việc; facade là
  cửa vào gom nhiều use case của cùng một màn hình. Nếu không có nó thì endpoint
  phải tự biết thứ tự sáu bước — logic nghiệp vụ rơi vào tầng API.
- **Nói thật:** Facade dễ phình thành God object. Hiện tại nó chỉ phục vụ luồng
  practice; thêm việc vào đây mà không hỏi "đây có còn là một màn hình không" là
  cách nó mục ra.

### 12. Builder
`app/domain/services/feedback_report_builder.py` — `FeedbackReportBuilder`,
`StatsFilterBuilder`

- **Trả lời:** Báo cáo phản hồi có nhiều phần tùy chọn (tô màu từng từ, gợi ý,
  thống kê lỗi). Builder dựng từng phần thay vì một constructor 10 tham số.
- **Hỏi tiếp:** *"Sao không dùng dataclass với giá trị mặc định?"* → Với báo cáo
  thì dataclass cũng được. `StatsFilterBuilder` mới là chỗ Builder đáng: bộ lọc
  thống kê ghép dần theo điều kiện có mặt, và phải ra một object **immutable** để
  không ai sửa bộ lọc sau khi query đã dùng nó.
- **Nói thật:** Với báo cáo, Builder hơi quá tay; giữ vì đối xứng với
  `StatsFilterBuilder` và vì nó đọc được.

---

## E — Frontend

### 13. Observer
`frontend/src/patterns/observer/*`, `frontend/src/hooks/useJobProgress.ts`

- **Trả lời:** Tiến độ job đổi ở server; nhiều chỗ trên UI cần biết. Observer cho
  chúng đăng ký một nguồn thay vì mỗi chỗ tự hỏi server.
- **Hỏi tiếp:** *"Plan ghi dùng `EventSource`, sao code lại là `fetch`?"* →
  `EventSource` **không gửi được header `Authorization`**, mà stream tiến độ là
  endpoint cần token. Nên dùng `fetch()` với `Accept: text/event-stream` +
  `getReader()`, giữ nguyên giao thức SSE. Có fallback polling khi 404. Đây là
  **lệch có chủ ý so với plan**, đã ghi trong tài liệu.
- **Nói thật:** Tự đọc stream nghĩa là tự lo reconnect — `EventSource` làm sẵn việc
  đó. Đổi lại là xác thực được.

### 14. State (Player)
`frontend/src/patterns/state/*`, `usePlayerStateMachine.ts`

- **Trả lời:** Player có nhiều trạng thái (đang phát, đang lặp, chờ nhập, đã chấm)
  và phím tắt có nghĩa khác nhau ở mỗi trạng thái. State machine thay cho một rừng
  boolean.
- **Hỏi tiếp:** *"Sao cần State machine cho một cái player?"* → Vì tổ hợp cờ là
  nơi sinh bug không lặp lại được: `isPlaying && isLooping && !hasSubmitted` có
  2³ trạng thái mà chỉ vài cái hợp lệ. State machine làm trạng thái không hợp lệ
  không biểu diễn được.
- **Nói thật:** Engine phát âm có hai bản: `HtmlAudioSegmentEngine` (audio thật)
  và `SpeechClockSegmentEngine` (máy đọc). **Bài từ URL YouTube hiện rơi về bản
  máy đọc** vì worker chưa lưu audio cho mọi nguồn — xem câu hỏi khó #3 bên dưới.

### 15. Proxy
`frontend/src/patterns/proxy/*` — `ApiClientProxy`

- **Trả lời:** Mọi request đi qua một proxy: nó gắn token, refresh khi 401 rồi
  chạy lại request, và map lỗi sang thông báo. Từng service không phải biết gì về
  token.
- **Hỏi tiếp:** *"Proxy khác Decorator ở đâu? Trông giống nhau."* → Hình thì giống
  (cùng bọc một interface). Khác ở **ý**: Decorator thêm hành vi cho cùng một việc
  (cache thêm vào transcribe); Proxy **điều khiển truy cập** tới đối tượng thật —
  ở đây là chặn request chưa có token hợp lệ. `MockHttpClient` dùng cùng interface
  là lý do `VITE_API_MODE` đổi được mock/real mà không sửa service nào.
- **Nói thật:** Rủi ro B tự nêu ở PR #87 và **chưa ai kiểm**: request
  `multipart/form-data` (upload file) nếu bị 401 giữa đường thì body `FormData` có
  replay lại được sau refresh hay không. Nếu bị hỏi "upload 50 MB mà token hết hạn
  thì sao" — câu trả lời đúng là "em chưa kiểm chỗ đó".

---

## Bốn câu hỏi khó (gần như chắc chắn bị hỏi)

### 1. "Hexagonal cho một đồ án môn học có phải là over-engineering?"

Nó over-engineering nếu chỉ để cho đẹp. Ở đây nó trả lời đúng hai ràng buộc có
thật: **Whisper chạy vài phút** (nên phải có job queue, nên phải có port để test
không cần Whisper) và **đề bài yêu cầu chứng minh extensibility** (nên phải có
chỗ cắm vào). Bằng chứng nó đang hoạt động, không phải trang trí: 2.537 test
backend chạy **không cần Postgres, Redis, FFmpeg hay Whisper**. Không có port thì
con số đó bằng 0.

### 2. "Chỗ nào trong hệ thống các em thấy mình làm sai?"

Ba chỗ, theo thứ tự nặng:

1. **`VITE_API_MODE` mặc định vẫn `mock`.** File mẫu để mock nên người clone về
   chạy sẽ thấy dữ liệu giả. Đúng ra mặc định phải là real.
2. **Đường YouTube chưa bao giờ chạy với video thật qua worker** — chỉ kiểm bằng
   cue lấy từ log. Code có, test có, nhưng chưa ai bấm nút với một video thật.
3. **`main` có branch protection nhưng không bắt buộc CI xanh**, và
   `allow_force_pushes` đang bật. Rủi ro này đã thành sự thật một lần: fix
   #73/#74 bị push thẳng vào `develop`, phải revert rồi vào lại qua PR.

### 3. "Bài YouTube có phát được audio gốc không?"

**Có, từ 12/12.** Worker lưu lại chính byte đã tải về (không phải bản WAV đã
chuẩn hóa — bản đó 16 kHz mono, bài 15 phút nặng ~29 MB, to hơn mp3 gốc mà nghe
tệ hơn), ở đường dẫn `<owner_id>/<lesson_id>.<ext>` **suy ra được** từ lesson nên
không cần thêm cột hay migration nào.

Hai điều phải nói thêm nếu bị hỏi sâu:

- **Bài YouTube đã xử lý *trước* 12/12 không có bản copy đó**, nên route trả
  **409 `MEDIA_NOT_STORED`** và player rơi về engine máy đọc. Không phải lỗi, là
  dữ liệu cũ.
- **Việc lưu lại audio YouTube trên server là vấn đề bản quyền**, khác với stream
  để bóc text rồi bỏ. Nếu hội đồng hỏi: đây là đồ án môn học, chạy local, không
  phát hành; với sản phẩm thật thì phải xin phép hoặc chỉ lưu bài người dùng tự
  upload.

Vì vậy **phần demo phát audio nên dùng bài upload file** — đường đó đã chạy thật
và có test round-trip (upload → `GET /media` → so từng byte).

### 4. "Sao không có test E2E trên UI?"

Không có Playwright/Cypress, dù bảng kiểm thử mục 7.4 của plan có ghi. Thay vào
đó là **integration test chạy trọn luồng qua Postgres + Redis thật trong CI**
(PR #70): tạo user → upload → job → transcribe (fake) → tách câu → chép chính tả
→ chấm → thống kê. Cái mất là lớp giao diện: không có gì chứng minh người dùng
*bấm* được qua luồng đó. Đây là **cắt có ý thức**, không phải quên — và nếu còn
thời gian thì đây là việc đáng làm trước tiên.
