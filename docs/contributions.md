# Bảng đóng góp từng thành viên

> Tài liệu cần nộp mục 7 của [`PLAN_Dictation_App.md`](../PLAN_Dictation_App.md):
> "Bảng đóng góp từng thành viên (đối chiếu với lịch sử commit)".
>
> **Đo ngày 2026-12-12** trên `origin/develop` tại `9d3950b`. Mọi số dưới đây
> lấy từ `git log` và GitHub API, không phải tự khai — mục 4 ghi lệnh để chạy lại.

---

## 1. Tóm tắt

| | Thành viên | Vai trò | Module chính | 3 pattern phụ trách | PR đã merge | Commit | Dòng thêm / xóa |
|---|---|---|---|---|---|---|---|
| **A** | `monmoonluna` | Trưởng nhóm, Backend lead | M1 (auth, người dùng), M7 backend (thư viện bài học, admin), khung hệ thống, Docker, CI | **Repository**, **Singleton**, **Decorator** | **42** | 83 | 24.934 / 2.325 |
| **B** | `viet0124` | Backend — Ingestion | M2 (nguồn media, upload, YouTube, podcast) | **Factory**, **Adapter**, **Template Method** | 6 | 75 | 19.729 / 3.361 |
| **C** | `quynhnhaa` | Backend — Pipeline | M3 (queue, worker, Whisper, theo dõi job) | **Command**, **State** (Job), **Chain of Responsibility** | 10 | **119** | 16.258 / 1.043 |
| **D** | `THQuoc99` | Backend — Practice / Scoring | M5 (chấm điểm, phản hồi), M6 (tiến độ, thống kê) | **Strategy**, **Facade**, **Builder** | 4 | 48 | 9.198 / 765 |
| **E** | `tanbrando` | Frontend lead | M4 (player luyện tập), giao diện toàn hệ thống, M7 (UI) | **Observer**, **State** (Player), **Proxy** | 7 | 71 | **40.472** / 5.646 |

Tổng: **69 PR** đã merge, **396 commit** (không tính merge commit), **15/15 vị trí
pattern** đều có code và test trong `develop`.

> **Đọc bảng này cho đúng.** Số dòng là thước đo yếu: E cao nhất vì giao diện
> vốn nhiều dòng (670 lần chạm `frontend/src`), A cao thứ hai phần lớn vì tài
> liệu và cấu hình, C ít dòng nhưng nhiều commit nhất vì pipeline được sửa dần
> qua nhiều vòng nhỏ. Số PR của A gồm cả các PR đồng bộ `develop` → `main`
> (#2, #5, #7, #10, #26, #57, #78, #86) và các bản vá nhỏ, nên không so trực
> tiếp với PR tính năng của người khác được.

---

## 2. Chi tiết theo thành viên

### A — `monmoonluna` (trưởng nhóm, backend lead)

**PR:** #1, #2, #4, #5, #6, #7, #9, #10, #12, #16, #18, #22, #24, #25, #26, #29,
#30, #31, #32, #34, #36, #37, #38, #40, #41, #45, #53, #54, #56, #57, #61, #63,
#65, #66, #68, #69, #70, #78, #79, #80, #81, #86.

- **Khung hệ thống:** cấu trúc Hexagonal, 4 lớp `api`/`application`/`domain`/`infrastructure`, toàn bộ port dùng chung, `docker-compose.yml` 5 container, Alembic (8 revision), CI 3 job (#4, #22, #24).
- **M1 Auth:** entity `User`, value object `Email`/`PasswordHash`, argon2id, JWT access + refresh, `get_current_user`, RBAC `require_role`, hồ sơ và cài đặt cá nhân (#6, #9).
- **M7 backend:** 7 endpoint `/lessons` có phân trang/tìm kiếm/lọc và 3 mức `visibility` (#18); admin API quản lý user, duyệt bài, xem job (#56); audit log + rate limiting (#63); `GET /admin/audit-logs` + UI Audit Log (#70).
- **Pattern:** `BaseRepository` + `UserRepository`/`LessonRepository` SQLAlchemy + 6 adapter in-memory (Repository); `Settings`/`DatabasePool`/`QueueClient` qua DI (Singleton); `CachedTranscriber` bọc `TranscriberPort` + `TimedUseCase` gắn vào provider (Decorator) — 6 bản vá cho cache ở #25, #30, #31, #32, #36, #45.
- **Bảo mật:** SSRF cho URL từ xa, `media_path` phải thuộc owner, CORS theo biến môi trường, chặn secret placeholder ở production (#54, #65).
- **Vai trò điều phối:** review phần lớn PR của nhóm, 8 lần đồng bộ `main`, revert và áp lại PR #11 khi lệch chuỗi migration (#37, #38), tài liệu thiết kế + coverage (#41, #81), seed demo data (#80), pin digest + Dependabot (#79).

### B — `viet0124` (backend, ingestion)

**PR:** #11, #42, #55, #64, #71, #84. Đang mở: **#87**.

- **M2:** `MediaSource` adapter cho file cục bộ, YouTube và podcast; `POST /lessons/upload` nhận multipart, kiểm magic bytes, giới hạn 50 MB; `SafeHttpFetcher` + `SafeEgressProxy` chống SSRF.
- **Pattern:** factory ở `application/factory.py` chọn adapter theo `source_type`, worker nhận nó qua cổng `SourceFactory` (Factory); `YtDlpAdapter`, `FFmpegAdapter`, `CaptionAdapter` bọc thư viện ngoài sau port (Adapter); `MediaIngestionTemplate` cố định thứ tự validate → fetch → extract audio, để lớp con thay từng bước (Template Method).
- **#84** nối phụ đề YouTube vào `IngestionMediaPreparer`, `CaptionAdapter` khớp biến thể vùng (`en` ↔ `en-US`/`en-GB`/`en-orig`), chỉ dùng phụ đề thủ công.
- **#87** (chờ review) nối UI upload file cục bộ vào API thật, kèm test trên Docker stack.
- 15 file test đơn vị ở `backend/tests/ingestion/`.

### C — `quynhnhaa` (backend, pipeline)

**PR:** #15, #23, #39, #52, #67, #75, #76, #82, #83, #85.

- **M3:** hàng đợi Redis list + worker asyncio tự viết sau cổng `CommandQueue` (đổi lại Celery chỉ cần thêm adapter), `WorkerLoop`, `WhisperTranscriber`, sweeper quét job kẹt, SSE tiến độ, hủy và chạy lại job.
- **Pattern:** `ProcessMediaCommand` + `ProcessMediaHandler` (Command); `Job` với 7 trạng thái và luật chuyển nằm trong entity, "hủy thắng lỗi" (State); chuỗi 7 bước `CleanText → DropMusicTags → SplitSentences → MergeShortOrSplitLong → MergeShortCaptions → AlignTimestamps → ValidateTimestamps` (Chain of Responsibility).
- **#76** nối media thật vào worker, demo bật bằng `WORKER_DEMO_MODE`; chạy thật FFmpeg + Whisper `tiny`: upload mp3 → DONE.
- **#85** thêm `MergeShortCaptions` sau khi log thật của B lộ ra cue phụ đề dài 0,01 giây.
- **Review:** người review nghiêm nhất của nhóm — `CHANGES_REQUESTED` cho #80 và #81 sau khi tự chạy seed trên Postgres 16, gọi API và đo lại coverage trên macOS.
- Tài liệu: `PART_C_DESIGN.md` và `PART_C_LEARNING_GUIDE.md` (file dài nhất repo).

### D — `THQuoc99` (backend, practice và scoring)

**PR:** #14, #19, #21, #72.

- **M5:** so sánh theo từng từ (đúng / sai / thiếu / thừa), chuẩn hóa trước khi chấm, điểm theo câu và theo bài, gợi ý và bỏ qua câu, chế độ cloze.
- **M6:** lịch sử luyện tập, điểm theo thời gian, streak, thống kê từ hay sai.
- **Pattern:** `ScoringStrategy` + 4 bản cài (`ExactMatchScoring`, `WordByWordScoring`, `LevenshteinScoring`, `WerScoring`) chọn lúc chạy qua `ScoringStrategyRegistry` (Strategy); `PracticeFacade` gom các bước một lượt luyện sau một API (Facade); `FeedbackReportBuilder` và `StatsFilterBuilder` dựng kết quả nhiều phần (Builder).
- **#72** chuẩn hóa Unicode về NFC trước khi tách từ — sửa lỗi chấm sai tiếng Việt dạng NFD (issue #46).
- Bảng practice từ migration 0006; test ở `backend/tests/practice/`, `tests/scoring/`, `tests/stats/`.

### E — `tanbrando` (frontend lead)

**PR:** #8, #13, #17, #27, #43, #62, #77.

- **M4 và toàn bộ giao diện:** layout, login/đăng ký, thư viện bài học, trang tạo bài học, player luyện tập, màn hình kết quả chấm điểm, dashboard thống kê, Admin Console.
- **Pattern:** `useJobProgress` dùng `EventSource` + store cho component đăng ký (Observer); `usePlayerStateMachine` với Idle / PlayingSentence / WaitingInput / Reviewing / Finished quyết định nút nào được bật (State); `patterns/proxy/ApiClientProxy.ts` bọc fetch — gắn JWT, tự refresh khi 401, cache GET, lỗi thống nhất, là nơi duy nhất gọi API (Proxy).
- **#62** UI hủy và chạy lại job; **#77** sửa NFC phía frontend và mock.
- 313 test frontend trên 25 file (vitest), lint và `tsc -b && vite build` sạch; 326 khi #87 vào.

---

## 3. Đóng góp chéo (ai giúp ai)

Theo thỏa thuận ở `PLAN_Dictation_App.md` mục 5, phần giao diện được chia sẻ vì
khối lượng của E lớn hơn một người:

| Việc | Theo kế hoạch | Thực tế |
|---|---|---|
| Trang login/đăng ký và trang admin | A giúp E | ✅ A làm (#8 review, #70 Audit Log UI) |
| Trang tạo bài học (form URL/upload) | B giúp E | ✅ B làm, kể cả phần nối API ở #87 |
| Màn hình kết quả chấm điểm và dashboard | D giúp E | ✅ D làm (#19, #21) |
| Mock server theo OpenAPI để làm song song | E cung cấp | ✅ `VITE_API_MODE=mock` (#13) |
| `FakeRepository`, `FakeTranscriber`, `FakeMediaSource` | A cung cấp | ✅ 6 adapter in-memory + `tests/fakes/` |

---

## 4. Cách đo lại

```bash
# Số commit và số dòng của một người (gộp các danh tính git của họ)
git log origin/develop --no-merges \
  --author=minhnguyetdn2004@gmail.com \
  --author=154536847+monmoonluna@users.noreply.github.com \
  --numstat --pretty=format: \
  -- . ':(exclude)frontend/package-lock.json' \
       ':(exclude)docs/openapi.json' \
       ':(exclude)frontend/src/types/api.generated.ts' \
       ':(exclude)docs/PART_C_LEARNING_GUIDE.md' \
  | awk '{a+=$1; d+=$2} END {print a, d}'

# Số PR đã merge của một người
gh pr list --state merged --limit 90 --author monmoonluna --json number

# Toàn bộ danh tính git trong repo
git shortlog -sne origin/develop
```

**Hai lưu ý khi đọc lại:**

1. **Một người có nhiều danh tính git.** A commit dưới 3 email, C dưới 4 (có cả
   `quynhnha@MacBook-Pro-cua-Quynh.local`), B dưới 2. `git shortlog -sne` chưa
   gộp sẵn, nên đếm theo một email sẽ ra thiếu. Bảng trên đã gộp.
2. **Bốn file bị loại khỏi phép đếm dòng** vì chúng sinh tự động hoặc rất dài và
   sẽ làm lệch hẳn tỷ lệ: `frontend/package-lock.json`, `docs/openapi.json`,
   `frontend/src/types/api.generated.ts` và `docs/PART_C_LEARNING_GUIDE.md`.
   Tính cả bốn file đó thì A là 32.659 / 3.075 và E là 43.691 / 5.781.

---

## 5. Hai chỗ nhóm làm khác kế hoạch (nói thật thay vì tick cho đủ)

`PLAN_Dictation_App.md` mục 7.2 yêu cầu một bảng Trello / GitHub Projects, và
lịch trình của trưởng nhóm có mục "họp tích hợp cuối tuần, ghi biên bản lỗi tích
hợp". Cả hai **không được làm đúng như viết**, và đây là lý do, không phải lời
bào chữa.

### 5.1 Không có bảng Trello / GitHub Projects (task 1.6)

**Đã thay bằng:** GitHub Issues (#28–#60, #73, #74) cho từng việc và lỗi, cộng
file `TASKS_A_TruongNhom.md` (và file tương đương của từng thành viên) cho tiến
độ theo tuần.

**Vì sao:** việc chia nhỏ đã nằm sẵn trong 4 file track theo tuần, có hạn và
trạng thái cho từng dòng. Dựng thêm một bảng nữa nghĩa là **cập nhật hai chỗ cho
cùng một việc**, và chỗ nào cũng sẽ có lúc cũ. Nhóm chọn một nguồn sự thật: file
track cho kế hoạch, Issues cho lỗi phát sinh, PR cho việc đang chạy.

**Cái mất:** không có sơ đồ Kanban để nhìn một phát ra toàn bộ việc đang ở cột
nào; repo cũng không có milestone nào. Ai muốn biết "tuần này còn gì" phải đọc
bảng trong file track.

### 5.2 Không có biên bản họp tích hợp hàng tuần (task 5.5)

**Đã thay bằng:** mỗi lỗi tích hợp được mở thành một Issue có người nhận và đóng
bằng PR trỏ ngược lại nó — ví dụ #46 (chuẩn hóa NFC tiếng Việt, backend ở PR #72
và frontend ở PR #77), #49 (chặn URL nội bộ, PR #54), #51 (index GIN cho tag, PR
#53). Phần "điều phối sửa lỗi liên module" vì thế nằm trong lịch sử Issue và PR,
không nằm trong biên bản.

**Vì sao:** nhóm họp ngắn qua chat chứ không họp cố định hai buổi mỗi tuần như
kế hoạch, nên biên bản sẽ là thứ viết lại sau cho đủ thủ tục. Ghi vào Issue thì
đúng lúc hơn và gắn thẳng vào commit sửa nó.

**Cái mất:** không có một trang tổng kết "tuần này vấp những gì" — muốn dựng lại
phải lọc Issue theo ngày. Phần nhật ký tiến độ trong file track của trưởng nhóm
là thứ gần nhất với biên bản đó.
