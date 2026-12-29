# Use case diagram

Tài liệu này là phần "use case diagram" trong mục 8.1 của `PLAN_Dictation_App.md`
(task 1.7 của A). Mermaid không có kiểu use case riêng, nên sơ đồ vẽ bằng
`flowchart`: hình bầu dục là use case, hình chữ nhật là actor, khung là ranh giới
hệ thống.

Chỉ vẽ những gì **đã có route trong `docs/openapi.json`**. Những route cố ý
không vẽ (health check, bí danh cũ) được liệt kê riêng ở cuối mục 3 kèm lý do,
nên hai bên luôn cộng lại đủ 44 operation.

---

## 1. Actor

| Actor | Là ai | Xác định bằng |
|---|---|---|
| **Khách** | Người chưa đăng nhập | Không có access token |
| **Người học** | Tài khoản `role = user` | Access token hợp lệ, tài khoản chưa bị khóa |
| **Quản trị viên** | Tài khoản `role = admin` | Như người học, và `require_role(Role.ADMIN)` đọc role từ DB ở mỗi request |
| **Worker** | Tiến trình nền xử lý media | Không qua HTTP: nhận lệnh từ hàng đợi Redis |

Quản trị viên **kế thừa** người học: mọi use case của người học admin đều làm
được, cộng thêm nhóm quản trị.

---

## 2. Sơ đồ

```mermaid
flowchart LR
    guest[Khách]
    learner[Người học]
    admin[Quản trị viên]
    worker[Worker]

    admin -. kế thừa .-> learner

    subgraph system [Hệ thống Dictation]
        direction TB

        subgraph m1 [M1 - Tài khoản]
            uc_register([Đăng ký])
            uc_login([Đăng nhập])
            uc_refresh([Làm mới token])
            uc_profile([Xem và sửa hồ sơ])
            uc_password([Đổi mật khẩu])
            uc_settings([Cài đặt luyện tập])
        end

        subgraph m7 [M7 - Thư viện bài học]
            uc_create([Tạo bài học từ URL])
            uc_upload([Tải file âm thanh lên])
            uc_library([Xem, tìm, lọc bài của mình])
            uc_public([Xem bài công khai])
            uc_edit([Đổi tên, cấp độ, thẻ])
            uc_delete([Xóa bài học])
            uc_share([Xin chia sẻ công khai / rút về riêng tư])
        end

        subgraph m3 [M2-M3 - Xử lý media]
            uc_submit([Nộp bài học để xử lý])
            uc_job([Theo dõi trạng thái job])
            uc_progress([Nhận tiến độ realtime])
            uc_cancel([Hủy job])
            uc_retry([Chạy lại job lỗi])
            uc_process([Chuẩn bị audio, phiên âm, tách câu])
        end

        subgraph m45 [M4-M5 - Luyện tập]
            uc_media([Tải audio gốc của bài để phát])
            uc_strategy([Xem và chọn thuật toán chấm])
            uc_session([Bắt đầu phiên luyện])
            uc_attempt([Nộp câu trả lời, nhận chấm điểm])
            uc_hint([Xin gợi ý])
            uc_skip([Bỏ qua câu])
            uc_finish([Kết thúc phiên, xem kết quả])
        end

        subgraph m6 [M6 - Thống kê]
            uc_overview([Xem tổng quan và streak])
            uc_history([Xem lịch sử luyện])
            uc_mistakes([Xem lỗi hay mắc])
            uc_lesson_attempts([Xem lịch sử làm một bài])
        end

        subgraph adm [M7 - Quản trị]
            uc_users([Xem danh sách tài khoản])
            uc_access([Khóa, mở khóa, đổi role])
            uc_review([Xem hàng chờ duyệt])
            uc_approve([Duyệt bài công khai])
            uc_jobs([Theo dõi job đang chạy và job treo])
            uc_audit([Xem nhật ký hành động])
        end
    end

    guest --> uc_register
    guest --> uc_login
    guest --> uc_refresh

    learner --> uc_profile
    learner --> uc_password
    learner --> uc_settings
    learner --> uc_create
    learner --> uc_upload
    learner --> uc_library
    learner --> uc_public
    learner --> uc_edit
    learner --> uc_delete
    learner --> uc_share
    learner --> uc_submit
    learner --> uc_job
    learner --> uc_progress
    learner --> uc_cancel
    learner --> uc_retry
    learner --> uc_media
    learner --> uc_strategy
    learner --> uc_session
    learner --> uc_attempt
    learner --> uc_hint
    learner --> uc_skip
    learner --> uc_finish
    learner --> uc_overview
    learner --> uc_history
    learner --> uc_mistakes
    learner --> uc_lesson_attempts

    admin --> uc_users
    admin --> uc_access
    admin --> uc_review
    admin --> uc_approve
    admin --> uc_jobs
    admin --> uc_audit

    worker --> uc_process

    uc_submit -. include .-> uc_process
    uc_progress -. "thay cho hỏi lại nhiều lần" .-> uc_job
    uc_share -. "extend: cần admin duyệt" .-> uc_approve
    uc_access -. include .-> uc_audit_write([Ghi nhật ký])
    uc_approve -. include .-> uc_audit_write
    uc_password -. include .-> uc_audit_write
```

---

## 3. Use case → route

| Use case | Route | Người phụ trách |
|---|---|---|
| Đăng ký | `POST /auth/register` | A |
| Đăng nhập | `POST /auth/login` (giới hạn tần suất) | A |
| Làm mới token | `POST /auth/refresh` | A |
| Xem và sửa hồ sơ | `GET` `PATCH /users/me` | A |
| Đổi mật khẩu | `POST /users/me/password` | A |
| Cài đặt luyện tập | `GET` `PUT /users/me/settings` | A |
| Tạo bài học từ URL | `POST /lessons` (YouTube, podcast, URL trực tiếp) | A, B |
| Tải file âm thanh lên | `POST /lessons/upload` (multipart, PR #64 + #87) | A, B |
| Xem, tìm, lọc bài của mình | `GET /lessons`, `GET /lessons/{id}` | A |
| Xem bài công khai | `GET /lessons/public` | A |
| Đổi tên, cấp độ, thẻ | `PATCH /lessons/{id}` | A |
| Xóa bài học | `DELETE /lessons/{id}` | A |
| Xin chia sẻ / rút về riêng tư | `PUT /lessons/{id}/visibility` | A |
| Nộp bài học để xử lý | `POST /lessons/{id}/jobs` (giới hạn tần suất) | A, C |
| Theo dõi trạng thái job | `GET /jobs/{id}` | A, C |
| Nhận tiến độ realtime | `GET /jobs/{id}/events` (SSE) | C, E |
| Hủy job | `POST /jobs/{id}/cancel` | C |
| Chạy lại job lỗi | `POST /jobs/{id}/retry` | C |
| Chuẩn bị audio, phiên âm, tách câu | worker, không có route | B, C |
| Tải audio gốc của bài để phát | `GET /lessons/{id}/media` (PR #88) | A |
| Xem và chọn thuật toán chấm | `GET /practice/strategies` | D |
| Bắt đầu phiên luyện | `POST /practice/sessions` | D |
| Nộp câu trả lời | `POST /practice/sessions/{id}/attempts`, `POST /lessons/{id}/attempts` | D |
| Xin gợi ý | `GET /practice/sessions/{id}/hint` | D |
| Bỏ qua câu | `POST /practice/sessions/{id}/skip` | D |
| Kết thúc phiên, xem kết quả | `POST /practice/sessions/{id}/finish`, `GET /practice/sessions/{id}/result` | D |
| Xem tổng quan và streak | `GET /stats/overview` | D |
| Xem lịch sử luyện | `GET /stats/history` | D |
| Xem lỗi hay mắc | `GET /stats/mistakes` | D |
| Xem lịch sử làm một bài | `GET /lessons/{id}/attempts` | D |
| Xem danh sách tài khoản | `GET /admin/users` | A |
| Khóa, mở khóa, đổi role | `PATCH /admin/users/{id}` | A |
| Xem hàng chờ duyệt | `GET /admin/lessons?visibility=pending_review` | A |
| Duyệt bài công khai | `POST /admin/lessons/{id}/approve` | A |
| Theo dõi job | `GET /admin/jobs` | A |
| Xem nhật ký hành động | `GET /admin/audit-logs` | A |

Giao diện của mọi use case trên thuộc phần E.

Bảng trên có **36 dòng use case**, phủ **40 route nghiệp vụ**. Sơ đồ vẽ 37 hình
bầu dục: 36 use case cộng "Ghi nhật ký", vốn là bước *include* chứ không phải
việc actor tự gọi. **Bốn route còn lại** trong `openapi.json` (tổng 44) **cố ý
không vẽ** vì không phải use case của actor nào:

| Route | Vì sao không vẽ |
|---|---|
| `GET /health`, `GET /health/db` | Kiểm tra sống chết cho Docker và CI, không ai trong bốn actor gọi |
| `GET /auth/me` | Bí danh của `GET /users/me`, khai `deprecated=True` ngay trong code |
| `GET /stats/me` | Cùng một hàm xử lý với `GET /stats/overview` (hai decorator trên cùng một handler), nên là bí danh chứ không phải use case riêng |

> Lần rà gần nhất: **29/12**, đối chiếu từng route bằng script so `openapi.json`
> với file này. Ba mục từng nằm ở đây ("hủy job", "chạy lại job", "tiến độ
> realtime") đã có route thật từ PR #67 và lên sơ đồ; "tạo bài học từ URL
> YouTube" đã chạy được từ PR #84 + #85.

---

## 4. Bốn quy tắc mà sơ đồ không thể hiện được

1. **Bài của người khác là 404, không phải 403.** Người học chỉ thấy bài của
   mình và bài `public`. Xem `api-contract.md`, "Quy tắc 404 thay vì 403".
2. **Người học không tự công khai được.** `PUT /lessons/{id}/visibility` chỉ đưa
   bài sang `pending_review`; chỉ admin duyệt mới thành `public`. Đó là quan hệ
   *extend* giữa "Xin chia sẻ" và "Duyệt bài" trong sơ đồ.
3. **Admin không tự khóa hay tự hạ quyền chính mình.** Việc đó phải do một admin
   khác làm, nên hệ thống luôn còn ít nhất một admin.
4. **"Tải file lên" và "Nộp bài học để xử lý" là hai request riêng.**
   `POST /lessons/upload` chỉ trả về bài học `201`; giao diện gọi tiếp
   `POST /lessons/{id}/jobs` để có `202`. Sơ đồ vẽ hai use case cạnh nhau chứ
   không nối *include*, vì backend không tự nộp job thay người dùng.
