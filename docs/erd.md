# ERD — Dictation

> Task 2.7. Phần **đã chạy** được đọc trực tiếp từ database thật (`information_schema` + `pg_indexes`), không vẽ theo trí nhớ. Phần **đang chờ merge** vẽ theo PR và `api-contract.md`.
>
> Định dạng Mermaid để `git diff` đọc được. GitHub render trực tiếp.
>
> Cập nhật: 2026-12-01 · migration `0005_lesson_visibility` · 4 bảng đang chạy

---

## 1. Phần đã chạy (migration 0001 → 0005)

```mermaid
erDiagram
    users ||--o| user_settings : "1-1, CASCADE"
    users ||--o{ lessons : "sở hữu, CASCADE"
    lessons ||--o{ sentences : "transcript, CASCADE"

    users {
        uuid id PK
        varchar_255 email UK "unique index ix_users_email"
        varchar_255 hashed_password "argon2id, dài 97"
        varchar_100 full_name "nullable"
        boolean is_active "default true"
        varchar_20 role "default 'user'"
        timestamptz password_changed_at "nullable, vô hiệu hóa token cũ"
        timestamptz created_at
        timestamptz updated_at
    }

    user_settings {
        uuid user_id PK "đồng thời là FK sang users.id"
        double playback_speed "default 1.0"
        varchar_20 difficulty "default 'normal'"
    }

    lessons {
        uuid id PK
        uuid owner_id FK "index"
        varchar_200 title
        varchar_20 status "default 'draft', index"
        varchar_20 source_type
        varchar_500 media_path
        varchar_10 language
        double duration_seconds "default 0"
        text error_message "nullable"
        varchar_20 visibility "default 'private', index"
        varchar_2 level "nullable, index"
        varchar_50_array tags "default '{}', GIN index"
        timestamptz created_at
        timestamptz updated_at
    }

    sentences {
        uuid lesson_id PK "đồng thời là FK sang lessons.id"
        integer index PK "khóa kép (lesson_id, index)"
        text text
        double start_seconds
        double end_seconds
    }
```

### Giá trị liệt kê (value object, không phải enum của Postgres)

| Cột | Kiểu trong code | Giá trị |
|---|---|---|
| `users.role` | `Role` | `user` · `admin` |
| `user_settings.difficulty` | `Difficulty` | `easy` · `normal` · `hard` |
| `lessons.status` | `LessonStatus` | `draft` · `processing` · `ready` · `failed` |
| `lessons.visibility` | `LessonVisibility` | `private` · `pending_review` · `public` |
| `lessons.level` | `LessonLevel` | `A1` · `A2` · `B1` · `B2` · `C1` |
| `lessons.source_type` | `SourceType` (PR #11) | `local_file` · `youtube` · `podcast` |

Cả 6 cột đều là `VARCHAR`, **không** dùng `CREATE TYPE ... AS ENUM`. Lý do: `ALTER TYPE ... ADD VALUE` không chạy trong transaction, nên mỗi lần thêm một giá trị là một migration đau. Đánh đổi: database không tự chặn giá trị lạ, việc đó do value object trong domain làm.

### Index và vì sao có nó

| Index | Bảng | Dùng cho |
|---|---|---|
| `ix_users_email` (unique) | users | đăng nhập, kiểm email trùng |
| `ix_lessons_owner_id` | lessons | `GET /lessons` của chính mình |
| `ix_lessons_status` | lessons | worker tìm bài `processing`; admin tìm bài `failed` |
| `ix_lessons_visibility` | lessons | `GET /lessons/public`, hàng đợi `pending_review` (7.2) |
| `ix_lessons_level` | lessons | lọc theo trình độ |
| `ix_lessons_tags` (**GIN**) | lessons | `tags @> ARRAY['news','bbc']` |

GIN là thứ làm phép `@>` thành index scan; btree không làm được trên mảng.

### Ba quyết định cần giải thích khi bảo vệ

**`sentences` dùng khóa chính kép `(lesson_id, index)`, không có id riêng.** Một câu không tồn tại ngoài bài học của nó. Lợi thêm: thứ tự câu là một cột thật nên `ORDER BY index` chứ không sắp bằng Python — mà thứ tự câu là toàn bộ ý nghĩa của bài chính tả.

**`user_settings` là bảng riêng, quan hệ 1-1, PK trùng FK.** Có thể nhồi 2 cột đó vào `users`, nhưng cài đặt sẽ còn tăng (cloze mode, giọng đọc, nhắc nhở) và `users` là bảng mọi request đều đọc. Tách ra thì `SELECT` khi xác thực không phải kéo theo cột không dùng.

**`tags` là `ARRAY` + GIN, không phải bảng `lesson_tags`.** Ít code hơn và vẫn index được. Đánh đổi: không gắn được metadata cho tag (số lượt dùng, tag chuẩn hóa) — phạm vi đồ án không cần.

### Hành vi xóa

Cả 3 khóa ngoài đều `ON DELETE CASCADE`:

```
xóa users  → mất user_settings, mất lessons → mất sentences
xóa lessons → mất sentences
```

Đây là lý do `audit_logs` (task 7.4) **không** có khóa ngoài: nếu nó cũng cascade thì xóa bài học sẽ xóa luôn bằng chứng ai đã làm gì với bài học đó.

### `audit_logs` (migration 0008, task 7.4)

Vẽ theo model và migration; chưa đối chiếu với `information_schema` của một database đang chạy như các bảng ở trên.

```mermaid
erDiagram
    audit_logs {
        uuid id PK
        timestamptz occurred_at "index"
        varchar_50 action "index, vd user.access_changed"
        uuid actor_id "nullable, index, KHÔNG FK"
        varchar_255 actor_email "nullable, bản chụp lúc ghi"
        varchar_30 target_type "user | lesson"
        uuid target_id "nullable, index, KHÔNG FK"
        varchar_255 target_label "nullable, bản chụp: email hoặc tiêu đề"
        jsonb details "giá trị trước và sau"
        varchar_64 request_id "nullable, X-Request-ID"
    }
```

- **Không nối với bảng nào.** `actor_id` và `target_id` là UUID trần. `CASCADE` sẽ xóa dòng nhật ký cùng bài học, `SET NULL` sẽ xóa mất "ai" và "cái gì" — cả hai đều làm hỏng bản ghi đúng lúc cần nó nhất.
- **Nhật ký thông thường chỉ ghi thêm.** Không có `updated_at`; port `AuditLog` chỉ có `record` và `list_page`, cố ý không kế thừa `BaseRepository` (vốn có `update`/`delete`). Adapter có thể dọn `auth.login_failed` quá 90 ngày khi có lần thất bại mới; các action khác không bị dọn. Database chưa có trigger chặn `UPDATE`/`DELETE`.
- **Cùng transaction với thay đổi.** `SqlAlchemyAuditLog` dùng chung session của request, nên thay đổi rollback thì dòng nhật ký cũng mất, và ngược lại.

---

## 2. Phần đang chờ merge

```mermaid
erDiagram
    users ||--o{ jobs : "chủ job"
    lessons ||--o{ jobs : "CASCADE"
    users ||--o{ practice_sessions : "CASCADE"
    lessons ||--o{ practice_sessions : "CASCADE"
    practice_sessions ||--o{ attempts : "CASCADE"

    jobs {
        uuid id PK
        uuid lesson_id FK "NOT NULL, CASCADE"
        uuid owner_id FK "CASCADE"
        varchar_20 status "PENDING..CANCELLED, CHỮ HOA"
        integer attempt "default 1"
        integer max_attempts "default 3"
        text error "nullable"
        varchar_20 error_kind "nullable, TRANSIENT/PERMANENT"
        boolean cancel_requested "default false"
        integer version "tăng 1 mỗi thay đổi trạng thái"
        timestamptz created_at
        timestamptz updated_at
    }

    practice_sessions {
        uuid id PK
        uuid user_id FK
        uuid lesson_id FK
        varchar_20 status
        timestamptz created_at
    }

    attempts {
        uuid id PK
        uuid session_id FK
        integer sentence_index "khớp sentences.index"
        text typed_text
        double score
        jsonb word_diff
        timestamptz created_at
    }
```

| Bảng | Của ai | Trạng thái | Migration |
|---|---|---|---|
| `jobs` | C | PR đợt 2 của C có bảng + repository (chờ merge) | `20261201_0004_create_jobs.py` (revision `0004_jobs`) |
| `practice_sessions`, `attempts` | D | nhánh `practice-core`, chưa PR | `0006_create_practice` |

**Số migration đã chia** để Alembic không có hai head: `0004` (C) → `0005` (A, đã merge) → `0006` (D). Vì `0005` đã chạy, `0004` của C giờ phải đặt `down_revision = "0005_lesson_visibility"`.

### Ba ràng buộc đã chốt cho `jobs`

1. **`lesson_id` NOT NULL + CASCADE.** Job không có nghĩa khi bài học đã mất. Worker `claim` (khóa dòng `SELECT … FOR UPDATE` theo `status = 'PENDING'` và `attempt`) không thấy dòng nào thì bỏ qua phiếu, dừng im lặng.
2. **Mỗi bài học chỉ một job đang chạy**, chặn ở mức DB bằng partial unique index:
   ```sql
   CREATE UNIQUE INDEX uq_jobs_one_running_per_lesson ON jobs (lesson_id)
   WHERE status NOT IN ('DONE', 'FAILED', 'CANCELLED');
   ```
   Viết `NOT IN (trạng thái cuối)` chứ không `IN (trạng thái đang chạy)`: mai thêm trạng thái giữa thì index tự bao.
3. **`progress` KHÔNG là cột.** Nó ở Redis `job:progress:{id}` (TTL 1 giờ) vì cập nhật hàng trăm lần mỗi job; `status` trong Postgres mới là sự thật bền. Heartbeat cũng ở Redis: thiếu key `job:heartbeat:{id}` mà `status` còn đang chạy = worker đã chết.

### Hai vết xấu đã biết, cố ý giữ

**`jobs.status` CHỮ HOA, `lessons.status` chữ thường.** Lệch thật. Nhưng C và E đều đã viết theo `PLAN_Dictation_App.md`; đổi bây giờ tốn hơn là được. Client không được dùng chung hàm so sánh cho hai cột này.

**`jobs.owner_id` trùng thông tin với `lessons.owner_id`.** Giữ để truy vấn "job của tôi" không phải join. Ứng dụng phải không bao giờ để hai giá trị lệch nhau.

---

## 3. Chưa thiết kế

| Bảng | Cho task | Ghi chú |
|---|---|---|
| `user_stats` hoặc view | 6.6 / M6 | Có thể là materialized view thay vì bảng — D chốt |

---

## 4. Cách tái tạo file này

```powershell
docker compose exec -T postgres psql -U app_user -d dictation_db -c "\d+ lessons"
```

Phần mục 1 lấy từ `information_schema.columns`, `information_schema.table_constraints` và `pg_indexes` của database đang chạy. Nếu sửa model mà quên cập nhật file này thì mục 1 sẽ lệch — kiểm bằng cách so với output trên.
