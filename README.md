# dictation-web

Hệ thống luyện nghe chép chính tả. Backend FastAPI, frontend React + Vite,
PostgreSQL, Redis, worker xử lý media.

## Yêu cầu

- Docker Engine 24+ và Docker Compose v2 (`docker compose`, không phải `docker-compose`)
- Chạy được bằng **Docker Desktop trên Windows** hoặc **Docker engine trong WSL**, không cần đổi file cấu hình

## Chạy lần đầu

```bash
cp .env.example .env
# Mở .env, đổi POSTGRES_PASSWORD và SECRET_KEY
docker compose up -d --build
```

Sinh `SECRET_KEY`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Sau khi lên:

| Thành phần | Địa chỉ |
|---|---|
| API | http://localhost:8000/api/v1/health |
| API docs | http://localhost:8000/docs |
| Frontend | http://localhost:3000 |
| PostgreSQL | `localhost:5432` |
| Redis | `localhost:6379` |

Container `api` tự chạy `alembic upgrade head` khi khởi động, nên không cần
migrate tay.

## Cổng bị chiếm

Lỗi hay gặp nhất khi clone về máy đã có dự án khác:

```
failed to bind host port 0.0.0.0:5432/tcp: address already in use
```

Bốn cổng mặc định là `8000` (API), `3000` (frontend), `5432` (PostgreSQL),
`6379` (Redis). Xem ai đang giữ:

```bash
docker ps --format "{{.Names}}\t{{.Ports}}" | grep -E "5432|6379|8000|3000"
ss -ltn | grep -E ":(5432|6379|8000|3000) "    # tiến trình ngoài Docker
```

Rồi đổi trong `.env` của mình, **không** sửa `docker-compose.yml`:

```env
POSTGRES_PORT=55432
REDIS_PORT=6399
```

Chỉ cổng phía host đổi; trong mạng Docker các service vẫn gọi nhau qua
`postgres:5432` và `redis:6379`, nên `DATABASE_URL` không cần sửa.

`.env` nằm trong `.gitignore` nên thay đổi này không ảnh hưởng người khác.

### Container tên cố định

`docker-compose.yml` đặt `container_name` (`app-api`, `app-postgres`...), nên
**không chạy được hai bản sao của repo cùng lúc** trên một máy — kể cả khi bản
kia đã `docker compose stop`, vì container vẫn tồn tại và chiếm tên. Muốn chạy
bản thứ hai thì `docker compose rm` ở bản cũ trước (volume vẫn còn, không mất
dữ liệu).

## Windows vs WSL

Repo không dùng bind mount hay đường dẫn tuyệt đối nào, nên cùng một
`docker-compose.yml` chạy được ở cả hai nơi.

- **Docker Desktop (Windows):** bật WSL 2 backend trong Settings → General.
  Chạy lệnh trong PowerShell tại thư mục repo.
- **Docker trong WSL:** repo nằm ở `D:\other\ktpm\ck` thì vào WSL bằng
  `cd /mnt/d/other/ktpm/ck`. Build từ `/mnt/...` chậm hơn; muốn nhanh thì
  clone repo vào filesystem của WSL (ví dụ `~/projects/`).
- `.gitattributes` buộc mọi file text dùng `LF`. Đừng tắt nó: `CRLF` trong
  `Dockerfile` hoặc shell script sẽ làm container crash khi chạy trên Linux.

## Lệnh hay dùng

```bash
docker compose logs -f api         # xem log API
docker compose logs -f worker      # xem log worker (nhận job từ Redis)
docker compose ps                  # trạng thái container
docker compose exec api alembic upgrade head
docker compose exec api alembic revision --autogenerate -m "mô tả"
docker compose exec postgres psql -U app_user -d dictation_db
docker compose down                # dừng, giữ dữ liệu
docker compose down -v             # dừng và xóa luôn database
```

## Chạy backend ngoài Docker

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # sửa DATABASE_URL trỏ về localhost
alembic upgrade head
uvicorn app.main:app --reload
mkdir -p storage/media             # worker từ chối chạy nếu thư mục chưa có (API chỉ tạo khi có upload đầu tiên)
python -m app.worker               # terminal khác: worker xử lý job (cần Redis và thư mục MEDIA_STORAGE_PATH có sẵn;
                                   # máy không có FFmpeg/Whisper: WORKER_DEMO_MODE=true)
```

## Dữ liệu demo

Tạo sẵn một admin, một learner và ba bài đã xử lý (`ready`) để demo không phải
chờ worker:

```bash
docker compose exec api python -m scripts.seed_demo_data
# ngoài Docker, từ backend/: python -m scripts.seed_demo_data
```

Tài khoản mặc định:

| Email | Mật khẩu | Vai trò |
| --- | --- | --- |
| `admin@example.com` | `DemoAdmin123!` | `admin` |
| `learner@example.com` | `DemoLearner123!` | `user` |

Đổi bằng `--admin-email`, `--admin-password`, `--learner-email`,
`--learner-password`. Script chạy lại được nhiều lần mà không tạo trùng (khớp
user theo email, bài theo cặp owner + tiêu đề).

Lưu ý:

- Chỉ dùng cho development/test. Script từ chối chạy khi `APP_ENV` không phải
  `development` hoặc `test`, **nhưng** `APP_ENV` mặc định là `development`, nên
  một môi trường quên đặt biến này vẫn seed được admin với mật khẩu công khai ở
  trên. Trên môi trường dùng chung, hãy đặt `APP_ENV` rõ ràng và tự truyền mật
  khẩu.
- `media_path` của các bài trỏ tới file placeholder mà script không tạo. Hiện
  chưa có route nào phục vụ audio nên demo chỉ cần record trong DB.
- Nếu user đã tồn tại, script không đổi vai trò, mật khẩu hay trạng thái của
  user đó; nó in cảnh báo ra stderr khi vai trò lệch, user bị khóa, hoặc mật
  khẩu khác với mật khẩu ở trên.

## Chạy test backend

```bash
cd backend
pytest                             # test không cần hạ tầng; test tích hợp tự bỏ qua
pytest --cov=app --cov-report=term-missing   # kèm coverage
# Test tích hợp: trỏ vào PostgreSQL và Redis DÙNG RIÊNG cho test
# (test migration xóa và dựng lại schema public của DB này)
TEST_DATABASE_URL=postgresql+asyncpg://test:test@localhost:5432/test \
TEST_REDIS_URL=redis://localhost:6379/15 pytest
```

## Chạy test frontend

```bash
cd frontend
npm run test                       # vitest
npm run test:coverage              # vitest + coverage v8
```

Số liệu coverage mới nhất của cả hai phía: [docs/test-coverage-report.md](docs/test-coverage-report.md).

## Cấu trúc

```text
backend/app/
├── api/              # router, endpoint, schema, middleware
├── application/      # use case, DTO
├── domain/           # entity, value object, ports (interface)
│   └── ports/        # BaseRepository, MediaSource, TranscriberPort, ScoringStrategy
├── infrastructure/   # DB, storage, messaging, AI provider, config
└── worker/           # tiến trình xử lý nền
```

Quy ước code, commit, branch: xem [CONTRIBUTING.md](CONTRIBUTING.md).
Kế hoạch và phân công: xem [PLAN_Dictation_App.md](PLAN_Dictation_App.md).
Tài liệu thiết kế, sơ đồ và báo cáo kiểm thử: xem [docs/README.md](docs/README.md).
