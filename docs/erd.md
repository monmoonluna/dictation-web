# ERD — Dictation

> Task 2.7. Sơ đồ phản ánh các migration đang có trong `develop` đến `0008`, và đã được đối chiếu với một database chạy đủ migration trong review của PR #68. Dùng migration và model làm nguồn chuẩn khi cập nhật tài liệu.
>
> Định dạng Mermaid để `git diff` đọc được. GitHub render trực tiếp.
>
> Cập nhật: 2026-12-06 · migration mới nhất `0008_audit_logs` · schema đọc từ migration/model

---

## 1. Bảng người dùng và thư viện bài học (migration 0001 → 0008)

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
        varchar_20 source_type "CHECK ck_lessons_source_type"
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

Cả 6 cột đều là `VARCHAR`, **không** dùng `CREATE TYPE ... AS ENUM`. Lý do: `ALTER TYPE ... ADD VALUE` không chạy trong transaction, nên mỗi lần thêm một giá trị là một migration đau. Riêng `lessons.source_type` có CHECK `ck_lessons_source_type`; các giá trị của những cột còn lại được kiểm tra bởi value object trong domain.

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

Các khóa ngoài được ghi rõ theo từng quan hệ:

| Khóa ngoài | Khi xóa |
|---|---|
| `user_settings.user_id`, `lessons.owner_id` | `CASCADE` |
| `sentences.lesson_id` | `CASCADE` |
| `jobs.lesson_id`, `jobs.owner_id` | `CASCADE` |
| `practice_sessions.user_id`, `attempts.user_id` | `CASCADE` |
| `practice_sessions.lesson_id`, `attempts.lesson_id` | `SET NULL` |
| `attempts.session_id`, `attempt_word_errors.attempt_id` | `CASCADE` |

Khi xóa một lesson, các sentence và job liên quan bị xóa theo; practice session và attempt vẫn còn với `lesson_id = NULL`. Việc xóa lesson không làm mất lịch sử luyện tập.

Đây là lý do `audit_logs` (task 7.4) **không** có khóa ngoài: nếu nó cũng cascade thì xóa bài học sẽ xóa luôn bằng chứng ai đã làm gì với bài học đó.

### `audit_logs` (migration 0008, task 7.4)

Vẽ theo model và migration (`0008_audit_logs`); đã được đối chiếu với database đang chạy trong review của PR #68.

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

## 2. Bảng job và luyện tập đã có trong develop (migration 0004, 0006)

```mermaid
erDiagram
    users ||--o{ jobs : "chủ job"
    lessons ||--o{ jobs : "CASCADE"
    users ||--o{ practice_sessions : "CASCADE"
    lessons o|--o{ practice_sessions : "SET NULL"
    practice_sessions o|--o{ attempts : "CASCADE"
    lessons o|--o{ attempts : "SET NULL"
    users ||--o{ attempts : "CASCADE"
    attempts ||--o{ attempt_word_errors : "CASCADE"

    jobs {
        uuid id PK
        uuid lesson_id FK "NOT NULL, CASCADE"
        uuid owner_id FK "CASCADE"
        varchar_20 status "PENDING..CANCELLED, CHỮ HOA"
        integer attempt "NOT NULL, mặc định tầng ứng dụng 1"
        integer max_attempts "NOT NULL, mặc định tầng ứng dụng 3"
        text error "nullable"
        varchar_20 error_kind "nullable, TRANSIENT/PERMANENT"
        boolean cancel_requested "NOT NULL, mặc định tầng ứng dụng false"
        integer version "tăng 1 mỗi thay đổi trạng thái"
        timestamptz created_at
        timestamptz updated_at
    }

    practice_sessions {
        uuid id PK
        uuid user_id FK
        uuid lesson_id FK "nullable, SET NULL"
        varchar_32 mode
        varchar_64 strategy_name
        varchar_32 difficulty "nullable"
        jsonb hint_counts "default {}"
        timestamptz started_at
        timestamptz finished_at "nullable"
        double total_score "nullable"
    }

    attempts {
        uuid id PK
        uuid session_id FK "nullable"
        uuid lesson_id FK "nullable, SET NULL"
        uuid user_id FK
        integer sentence_index
        text reference_text
        text typed_text
        double score "CHECK 0–1, ck_attempts_score_range"
        varchar_64 strategy_name
        varchar_32 status
        integer hints_used "default 0"
        jsonb word_diff "server default []"
        jsonb cloze_indexes "server default []"
        timestamptz created_at
    }

    attempt_word_errors {
        uuid id PK
        uuid attempt_id FK
        varchar_128 expected_word "nullable"
        varchar_128 typed_word "nullable"
        varchar_32 error_type
    }
```

Các index của ba bảng luyện tập:

| Index | Bảng | Cột |
|---|---|---|
| `ix_practice_sessions_user_started` | `practice_sessions` | `(user_id, started_at)` |
| `ix_attempts_user_created` | `attempts` | `(user_id, created_at)` |
| `ix_attempts_user_lesson_created` | `attempts` | `(user_id, lesson_id, created_at)` |
| `ix_attempts_session_sentence_created` | `attempts` | `(session_id, sentence_index, created_at)` |
| `ix_attempt_word_errors_attempt` | `attempt_word_errors` | `(attempt_id)` |
| `ix_attempt_word_errors_expected` | `attempt_word_errors` | `(expected_word)` |

### Index của bảng `jobs`

| Index | Bảng | Cột |
|---|---|---|
| `ix_jobs_lesson_id` | `jobs` | `(lesson_id)` |
| `ix_jobs_owner_id` | `jobs` | `(owner_id)` |
| `ix_jobs_status` | `jobs` | `(status)` |
| `uq_jobs_one_running_per_lesson` | `jobs` | `(lesson_id)` partial, unique |

Các bảng trên đã được đưa vào chuỗi migration trên `develop`: `jobs` ở revision `0004_jobs`; `practice_sessions`, `attempts` và `attempt_word_errors` ở revision `0006_create_practice`.

**Thứ tự migration** để Alembic có một head: `0003_lessons_sentences` → `0005_lesson_visibility` → `0004_jobs` → `0006_create_practice` → `0007_lesson_source_type` → `0008_audit_logs`. Revision `0004_jobs` đặt `down_revision = "0005_lesson_visibility"`.

### Ba ràng buộc đã chốt cho `jobs`

1. **`lesson_id` NOT NULL + CASCADE.** Job không có nghĩa khi bài học đã mất. Worker `claim` (khóa dòng `SELECT … FOR UPDATE` theo `status = 'PENDING'` và `attempt`) không thấy dòng nào thì bỏ qua phiếu, dừng im lặng.
2. **Mỗi bài học chỉ một job đang chạy**, chặn ở mức DB bằng partial unique index:
   ```sql
   CREATE UNIQUE INDEX uq_jobs_one_running_per_lesson ON jobs (lesson_id)
   WHERE status NOT IN ('DONE', 'FAILED', 'CANCELLED');
   ```
   Viết `NOT IN (trạng thái cuối)` chứ không `IN (trạng thái đang chạy)`: mai thêm trạng thái giữa thì index tự bao.
3. **`progress` KHÔNG là cột.** Worker ghi tiến độ vào Redis `job:progress:{id}` (JSON, hết hạn 24 giờ sau lần ghi cuối; TTL nằm trong code, contract không quy định), SSE đọc từ key này. `status` trong Postgres mới là dữ liệu bền. Không có key heartbeat riêng: sweeper dùng `reported_at` trong bản ghi tiến độ (của đúng lượt và bước đang chạy) để biết worker còn sống; job ở một bước quá lâu mà không có báo cáo mới bị fail `TRANSIENT`. Admin vẫn đánh dấu `is_stalled` khi `updated_at` cũ hơn `JOB_STALLED_AFTER_SECONDS`; đây là dấu hiệu cần kiểm tra, không chứng minh worker đã chết.

### Hai vết xấu đã biết, cố ý giữ

**`jobs.status` CHỮ HOA, `lessons.status` chữ thường.** Lệch thật. Nhưng C và E đều đã viết theo `PLAN_Dictation_App.md`; đổi bây giờ tốn hơn là được. Client không được dùng chung hàm so sánh cho hai cột này.

**`jobs.owner_id` trùng thông tin với `lessons.owner_id`.** Giữ để truy vấn "job của tôi" không phải join. Ứng dụng phải không bao giờ để hai giá trị lệch nhau.

---

## 3. Thống kê

Database không có bảng `user_stats`. API thống kê truy vấn trực tiếp `attempts` và `attempt_word_errors`, lọc theo `user_id`, để tổng hợp điểm theo ngày và thống kê từ hay sai.

---

## 4. Cách đối chiếu schema với database local

```powershell
docker compose exec -T postgres psql -U app_user -d dictation_db -c "\dt+"
docker compose exec -T postgres psql -U app_user -d dictation_db -c "\d+ jobs"
```

Các lệnh trên chỉ đối chiếu database sau khi đã áp dụng migration. Nếu sửa migration hoặc model mà quên cập nhật file này thì sơ đồ sẽ lệch; kiểm tra các bảng liên quan bằng `\d+ <table>` và cập nhật sơ đồ cùng thay đổi.
