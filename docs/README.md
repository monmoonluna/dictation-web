# Tài liệu đồ án dictation-web

Mục lục đối chiếu với **mục 8 "Tài liệu cần nộp"** của
[../PLAN_Dictation_App.md](../PLAN_Dictation_App.md).

| # | Tài liệu cần nộp | File | Trạng thái |
|---|---|---|---|
| 1 | Đặc tả yêu cầu, use case diagram | [../PLAN_Dictation_App.md](../PLAN_Dictation_App.md) mục 1, [diagrams/use-case.md](diagrams/use-case.md) | đủ (4 actor, 36 use case, mỗi use case có route; rà lại 29/12 cho khớp cả 44 operation) |
| 2 | ERD | [erd.md](erd.md) | đủ |
| 2 | Component diagram | [diagrams/component-diagram.md](diagrams/component-diagram.md) | đủ |
| 2 | Class diagram có đánh dấu pattern | [diagrams/class-diagrams-patterns.md](diagrams/class-diagrams-patterns.md) | đủ (15 vị trí) |
| 2 | Sequence diagram luồng đăng nhập | [diagrams/sequence-login.md](diagrams/sequence-login.md) | đủ (login, login lỗi, refresh, register) |
| 2 | Sequence diagram "dán URL → ra bài tập" | [diagrams/sequence-url-to-lesson.md](diagrams/sequence-url-to-lesson.md) | đủ (toàn cảnh 3 chặng, bên trong worker, luồng lỗi/hủy) |
| 2 | State diagram của Job | [PART_C_DESIGN.md](PART_C_DESIGN.md) | đủ |
| 3 | Giải thích pattern — A (Repository, Singleton, Decorator) | [PART_A_DESIGN.md](PART_A_DESIGN.md) | đủ |
| 3 | Giải thích pattern — B (Factory, Adapter, Template Method) | [PART_B_DESIGN.md](PART_B_DESIGN.md) | đủ |
| 3 | Giải thích pattern — C (Command, State, Chain of Responsibility) | [PART_C_DESIGN.md](PART_C_DESIGN.md), [PART_C_LEARNING_GUIDE.md](PART_C_LEARNING_GUIDE.md) | đủ |
| 3 | Giải thích pattern — D (Strategy, Facade, Builder) | [tong_quan_phan_D_va_7_nhanh.md](tong_quan_phan_D_va_7_nhanh.md), [design/practice-scoring.md](design/practice-scoring.md), [plan_phan_D.md](plan_phan_D.md) | đủ |
| 3 | Giải thích pattern — E (Observer, State, Proxy) | [PART_E_DESIGN.md](PART_E_DESIGN.md) | đủ |
| 4 | OpenAPI / Swagger | [openapi.json](openapi.json), [api-contract.md](api-contract.md) | đủ |
| 5 | Hướng dẫn cài đặt và chạy | [../README.md](../README.md), [../CONTRIBUTING.md](../CONTRIBUTING.md) | đủ |
| 6 | Báo cáo kiểm thử và coverage | [test-coverage-report.md](test-coverage-report.md) | đủ |
| 7 | Bảng đóng góp từng thành viên | [contributions.md](contributions.md) | đủ (đo 2026-12-12 trên `9d3950b`, kèm lệnh đo lại; mục 5 ghi hai chỗ nhóm làm khác kế hoạch) |

---

## Đọc theo vai

- **Người review kiến trúc:** [diagrams/component-diagram.md](diagrams/component-diagram.md) →
  [diagrams/class-diagrams-patterns.md](diagrams/class-diagrams-patterns.md).
- **Người làm frontend:** [api-contract.md](api-contract.md) →
  [PART_E_DESIGN.md](PART_E_DESIGN.md).
- **Người làm backend mới vào:** [../README.md](../README.md) →
  [erd.md](erd.md) → tài liệu phần mình phụ trách.
- **Chuẩn bị vấn đáp:** [qa-patterns.md](qa-patterns.md) — câu trả lời sẵn cho
  cả 15 vị trí pattern, kèm câu hội đồng sẽ hỏi tiếp và phần đánh đổi phải nói
  thật; cuối file có 4 câu hỏi khó. Cần sơ đồ và code thì xem
  [diagrams/class-diagrams-patterns.md](diagrams/class-diagrams-patterns.md).
- **Chuẩn bị demo extensibility:** [demo-extensibility.md](demo-extensibility.md)
  (kịch bản 3 phút: thêm `ScoringStrategy` live, kể chuyện `PodcastSource`, phương án dự phòng).
- **Chuẩn bị slide bảo vệ:** [slides-architecture.md](slides-architecture.md)
  (14 slide phần kiến trúc, render bằng Marp hoặc đọc thẳng trên GitHub).

## Quy ước

- Sơ đồ viết bằng **Mermaid** trong Markdown, không dùng ảnh, để sửa được cùng
  code và xem được ngay trên GitHub.
- Tài liệu nào mô tả **thiết kế chưa code** đều ghi rõ "thiết kế, chưa code" —
  không viết như thể đã làm.
- Mọi số liệu test/coverage phải là kết quả chạy thật, kèm ngày đo và lệnh chạy
  lại.
