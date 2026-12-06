# Thiết kế phần E — Frontend (M4 Practice Player + giao diện toàn hệ thống)

Tài liệu pattern của **E** theo mục 8.3 của `PLAN_Dictation_App.md`: ba pattern
**Observer, State (Player), Proxy**. Sơ đồ lớp nằm ở
[diagrams/class-diagrams-patterns.md](diagrams/class-diagrams-patterns.md) mục
#13, #14, #15; component diagram phía frontend ở
[diagrams/component-diagram.md](diagrams/component-diagram.md) mục 3.

**Trạng thái:** cả ba pattern đã triển khai trong `frontend/src/patterns/` và có
test (`25 test file, 307 test, coverage statements 89%`). Chi tiết số liệu:
[test-coverage-report.md](test-coverage-report.md).

---

## 0. Phạm vi và cách tổ chức code

| Thư mục | Vai trò |
|---|---|
| `patterns/proxy/` | `ApiClientProxy`, `RealHttpClient`, `MockHttpClient`, `ApiError`, `mockPracticeEngine` |
| `patterns/observer/` | `JobProgressSubject`, `SseJobTransport`, `MockJobTransport`, `IJobObserver` |
| `patterns/state/` | `PlayerContext`, `PlayerStates` (5 class), `IPlayerState` |
| `services/` | `authService`, `lessonService`, `jobService`, `practiceService`, `statsService`, `adminService` — tầng duy nhất gọi API |
| `store/` | Zustand: `authStore`, `jobStore`, `toastStore`, `appConfigStore` |
| `hooks/` | `useJobProgress`, `usePlayerStateMachine` — cầu nối pattern ↔ React |
| `features/practice/` | `AudioSegmentController`, `DictationInputBox`, `WordDiffViewer`, `LessonSummaryPanel`, `audioEngine`, `clozeUtils` |
| `pages/`, `layouts/`, `routes/` | 8 trang + 2 layout + router |

**Ba pattern được tách ra `patterns/` có chủ đích.** Chúng không phải component
React, không import React (trừ hai hook làm cầu nối), nên:
- test được bằng vitest thuần, không cần render DOM;
- phần "giải thích pattern" trong báo cáo trỏ vào đúng một thư mục;
- đổi từ React sang thứ khác thì ba file này vẫn dùng được.

**Chế độ mock.** `VITE_API_MODE` chọn `real` hay `mock`
(`src/config/env.ts`). Cả `ApiClientProxy` và `JobProgressSubject` đều có cặp
transport thật/mock cài cùng interface, nên toàn bộ UI chạy được **không cần
backend** — đúng quy ước "contract-first" ở mục 5 của PLAN, và là phương án dự
phòng cho buổi demo nếu Whisper hoặc mạng chậm.

---

## 1. Observer (pattern #13)

### Vấn đề
Khi một job đang xử lý, có nhiều chỗ cần biết tiến độ cùng lúc: thanh tiến độ
trên trang tạo bài học, `GlobalJobTracker` ở góc màn hình, toast khi job xong.
Nếu mỗi chỗ tự mở một `EventSource` thì:
- n component = n kết nối SSE cho **cùng một job** (trình duyệt giới hạn ~6 kết
  nối mỗi origin);
- component unmount mà quên đóng kết nối là rò rỉ;
- mỗi chỗ tự xử lý thứ tự event, và sẽ xử lý khác nhau.

### Cách giải
`JobProgressSubject` là **Subject** duy nhất:
- `subscribe(jobId, observer)` trả về hàm `unsubscribe`;
- giữ `Map<jobId, Set<IJobObserver>>`, `Map<jobId, snapshot>` và
  `Map<jobId, disconnect>`;
- mở **đúng một** kết nối cho mỗi job qua `IJobStreamTransport`, và đóng khi
  observer cuối rời đi;
- `getSnapshot(jobId)` cho observer mới vào thấy ngay trạng thái hiện tại, không
  phải chờ event kế tiếp.

`useJobProgress(jobId)` nối Subject vào React bằng
**`useSyncExternalStore`** — không phải `useEffect` + `useState`. Lý do: trong
React 18 StrictMode, effect chạy hai lần ở dev, nên `useEffect` dễ tạo rồi hủy
kết nối lặp lại; `useSyncExternalStore` có đúng hợp đồng subscribe/getSnapshot
nên teardown an toàn và không bị tearing khi nhiều component đọc cùng snapshot.

### Luật thứ tự event (chốt với C)

`updated_at` do Python đóng dấu, và trên Windows đồng hồ có bước ~15,6 ms, nên
hai thay đổi trong cùng một tick có thể trùng thời điểm. Vì vậy:

- mỗi job có `version` — số nguyên tăng **đúng 1** mỗi lần job đổi;
- mỗi event SSE có `seq` riêng (Redis `INCR`, cũng là `id:` của SSE), kể cả event
  chỉ đổi `progress`/`message`;
- client dùng **một** luật: so sánh cặp `(version, seq)`. Cặp lớn hơn thì áp
  dụng **toàn bộ** event, nhỏ hơn thì bỏ **cả** event. Không trộn field của hai
  event;
- `updatedAt` chỉ để hiển thị;
- khi mở kết nối mới, client **xóa cặp đang giữ**, vì server gửi snapshot với
  `seq` mới chứ không phát lại lịch sử.

`mapJobProgressDtoToEvent` là ranh giới chống hỏng dữ liệu: nó clamp `progress`
về [0, 100], đọc `seq`/`version` qua `toOrderingNumber`, và chịu được payload
thiếu field tùy chọn.

### Chi tiết vận hành
- `jobStore` giữ tối đa `MAX_TRACKED_JOBS = 12` job, job cũ nhất bị evict, nên
  một phiên dài không phình bộ nhớ.
- `dismissTerminalJob` chỉ cho đóng job đã ở trạng thái cuối — người dùng không
  "tắt" được một job đang chạy khỏi tracker rồi mất dấu nó.
- `MockJobTransport` giả lập tiến độ tăng dần để demo và để test không cần SSE.

Code: `patterns/observer/*`, `hooks/useJobProgress.ts`, `store/jobStore.ts`,
`components/job/GlobalJobTracker.tsx`.
Test: `patterns/observer/__tests__/JobProgressSubject.test.ts`,
`JobTransports.test.ts`, `hooks/__tests__/useJobProgress.test.tsx`.

---

## 2. State — Player (pattern #14)

### Vấn đề
Player luyện tập có 5 pha: Idle → PlayingSentence → WaitingInput → Reviewing →
Finished. Mỗi pha cho phép một tập nút khác nhau (13 quyền trong
`PlayerUiPermissions`). Nếu viết bằng cờ boolean (`isPlaying`, `hasSubmitted`,
`isLastSentence`...) thì:
- 13 quyền × 5 pha thành một rừng điều kiện trong JSX;
- tổ hợp cờ vô nghĩa vẫn biểu diễn được (`isPlaying && hasSubmitted`);
- UI sẽ có lúc hiện nút không hợp lệ, và bug đó chỉ lộ khi người dùng bấm.

### Cách giải
Mỗi pha là **một class stateless** cài `IPlayerState`. Class đó quyết định cả hai
việc:
1. **chuyển trạng thái nào là hợp lệ** — hành động không hợp lệ bị
   `BasePlayerState` **bỏ qua im lặng**, không ném lỗi (UI không nên crash vì
   một cú bấm sai);
2. **ma trận quyền UI của pha đó** — `getUiPermissions(ctx)`.

`PlayerContext` giữ dữ liệu (câu, chỉ số hiện tại, input, kết quả, gợi ý) và
**uỷ quyền** mọi hành động cho state hiện tại. Component chỉ đọc
`snapshot.permissions` và bind vào `disabled` của nút — không có một dòng
`if (state === ...)` nào trong JSX.

```
IdleState            → chỉ canPlay (khi đã nạp câu)
PlayingSentenceState → canPause, canReplay
WaitingInputState    → canTypeInput, canSubmit, canUseHint (≤ 3), canSkip, canReplay
ReviewingState       → showFeedbackDiff, canRetrySentence, canPrev/canNext
FinishedState        → showLessonSummary, canRestartLesson, jumpToSentence
```

### Ba chi tiết đáng nói

- **`MAX_HINTS_PER_SENTENCE = 3`** khớp đúng ba mức gợi ý của D, nên quyền
  `canUseHint` tắt đúng lúc backend cũng từ chối.
- **`replayNonce`** là bộ đếm tăng mỗi lần `replay()`. Cần nó vì "phát lại cùng
  một câu" không đổi state nào khác, nên React sẽ không re-render; nonce là tín
  hiệu để `AudioSegmentController` phát lại.
- **State là singleton stateless** (`export const idleState = new IdleState()`):
  không có dữ liệu trong state nên một instance dùng cho mọi player, và
  `transitionTo` chỉ là đổi con trỏ.

Sơ đồ chuyển trạng thái: [diagrams/class-diagrams-patterns.md](diagrams/class-diagrams-patterns.md) mục #14.

Code: `patterns/state/*`, `hooks/usePlayerStateMachine.ts`.
Test: `patterns/state/__tests__/PlayerStateMachine.test.ts`,
`hooks/__tests__/usePlayerStateMachine.test.tsx`,
`pages/__tests__/PracticePage.test.tsx`.

---

## 3. Proxy (pattern #15)

### Vấn đề
Nếu component tự `fetch`, thì năm việc sau bị lặp ở hàng chục chỗ: gắn
`Authorization`, refresh khi 401, cache GET, retry lỗi mạng, và báo lỗi cho
người dùng. Lặp đến lần thứ ba là bắt đầu lệch nhau.

### Cách giải
`ApiClientProxy` cài **đúng interface** `IApiClient` của http client thật
(`get/post/put/patch/delete`), nên caller không phân biệt được proxy với client
thật. Nó đứng trước `RealHttpClient` (hoặc `MockHttpClient`) và thêm:

| Việc | Cách làm |
|---|---|
| Gắn token | `attachAuthHeader(config)`; `config.skipAuth` cho `/auth/login`, `/auth/register` |
| Refresh khi 401 | `handleUnauthorized()` giữ **một** promise refresh dùng chung |
| Cache GET | `readCache`/`writeCache` theo `cacheTtlMs`; `invalidateCache(prefix)` sau mutation |
| Retry | `executeWithRetry(op, retries, retryDelayMs)`, tôn trọng `AbortSignal` |
| Báo lỗi | `reportError` → `toastStore`; `config.silentError` để form tự hiện lỗi |
| Chuyển mock/real | `resolveTarget()` đọc `getApiMode()` ở **mỗi** request |

### Vì sao phải gộp refresh — chi tiết hay bị bỏ sót
Một trang thường bắn vài request song song. Nếu mỗi request tự gọi
`/auth/refresh`, request thứ hai sẽ dùng một refresh token vừa bị xoay vòng và
bị 401, rồi đăng xuất người dùng oan. `handleUnauthorized()` giữ đúng một
promise refresh đang chạy; mọi request 401 khác **chờ** promise đó rồi phát lại
với token mới (`replayWithToken`). Nếu refresh cũng thất bại thì
`authBridge.clearSession()` và đẩy về trang đăng nhập.

Luồng đầy đủ: [diagrams/sequence-login.md](diagrams/sequence-login.md) mục 3.

### Bảo mật của token — quyết định của E
`authStore` dùng `persist` của Zustand nhưng `partialize` **chỉ ghi `user`** vào
`localStorage`. Access token và refresh token **chỉ nằm trong bộ nhớ**:
- một lỗ XSS không đọc được token từ `localStorage`;
- sau khi reload trang, không có "phantom authenticated UI" — `isAuthenticated`
  được tính lại từ việc có token trong bộ nhớ hay không, nên app hỏi lại đăng
  nhập thay vì hiện giao diện đã đăng nhập rồi mới lỗi 401.
`migrate` + `version: 2` dọn dữ liệu của bản cũ từng ghi token.

### Proxy chứ không phải Decorator
Hai pattern cùng hình "bọc một đối tượng cùng interface". Khác nhau ở **mục
đích**: Decorator *thêm hành vi* (như `CachedTranscriber` của A), Proxy *kiểm
soát truy cập* tới đối tượng thật — ở đây là gắn quyền, chặn khi chưa có token,
và quyết định có gọi thật hay trả từ cache. Cả hai đều xuất hiện trong đồ án,
nên đây là một câu hỏi vấn đáp rất dễ bị hỏi.

Code: `patterns/proxy/*`, `services/*`, `store/authStore.ts`.
Test: `patterns/proxy/__tests__/ApiClientProxy.test.ts`,
`RealHttpClient.test.ts`, `mockPracticeEngine.test.ts`,
`services/__tests__/*`.

---

## 4. Hợp đồng với các thành viên khác

| Với ai | Nội dung | Trạng thái |
|---|---|---|
| **C** | DTO tiến độ job `JobProgressEventDto` phải có `seq` và `version`; luật thứ tự `(version, seq)` | `job.types.ts` **đã có** `seq` và `version` (việc số 11 ở `api-contract.md` mục 5 coi như xong) |
| **C** | Endpoint tạo/tra cứu job, retry, hủy và SSE | cần chốt lại khi C làm đợt 5 |
| **A** | Khuôn lỗi `{code, message}` + header `X-Request-ID`; `/auth/login`, `/auth/refresh`, `/users/me` | **đã nối** |
| **D** | `WordDiffViewer` tô màu theo 4 trạng thái `correct/wrong/missing/extra`; 3 mức gợi ý; `strategy` chọn được ở UI | **đã có UI**, dữ liệu thật chờ `/practice` nối hết |
| **B** | Trang tạo bài học: danh sách định dạng và giới hạn kích thước phải khớp `ALLOWED_MIME_TYPES` và `MAX_UPLOAD_SIZE_MB` | đang làm (`CreateLessonPage.tsx`) |
| **A** | Backend đã có `/admin/users`, `/admin/lessons`, `/admin/jobs` và `/admin/audit-logs`; `AdminPage` gọi API thật khi chọn `real` và chỉ hiện nội dung quản trị cho admin. `VITE_API_MODE` vẫn mặc định `mock`: backend đã có upload API nhưng frontend chưa gọi, và chưa có route `GET /lessons/{id}/media` nên trình phát dùng engine dự phòng; job submit/cancel/retry và SSE đã nối. `VITE_ENABLE_DEBUG=true` bật công tắc Data Source; các biến này được nhúng lúc build Docker | đã nối |

---

## 5. Trạng thái tích hợp và việc còn lại

- `VITE_API_MODE=mock` vẫn là mặc định tới khi frontend nối upload local và
  media playback; job-control (submit, cancel, retry, SSE) đã nối. `real`
  vẫn là lựa chọn opt-in.
- `DashboardPage` dùng `/stats`; `AdminPage` dùng API quản trị thật hoặc mock,
  tùy `VITE_API_MODE`. Tab Audit Log hỗ trợ tải, lỗi, trạng thái rỗng, phân
  trang và làm mới.
- Test trang admin kiểm tra quyền truy cập và lịch sử audit trong mock mode;
  test tích hợp backend bao phủ API → Redis → worker → practice → stats với
  PostgreSQL/Redis thật và media/transcriber giả.
- Luồng browser E2E xuyên suốt từ upload/media thật đến luyện tập vẫn cần được
  bổ sung riêng; test tích hợp hiện tại không tải media hoặc Whisper thật.
- Nâng coverage branch của `ApiClientProxy` và `audioEngine` theo phần còn lại
  trong [test-coverage-report.md](test-coverage-report.md).
