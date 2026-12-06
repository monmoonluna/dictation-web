# Sequence diagram — luồng đăng nhập

Tài liệu này là phần "sequence diagram luồng đăng nhập" trong mục 8.2 của
`PLAN_Dictation_App.md`. Mọi tên lớp, tên method và mã lỗi dưới đây lấy từ code
thật trong repo:

| Thành phần trong sơ đồ | File |
|---|---|
| `LoginPage` | `frontend/src/pages/LoginPage.tsx` |
| `authService` | `frontend/src/services/authService.ts` |
| `ApiClientProxy` | `frontend/src/patterns/proxy/ApiClientProxy.ts` |
| `authStore` | `frontend/src/store/authStore.ts` |
| `POST /auth/login` | `backend/app/api/endpoints/auth.py` |
| Login rate limits | `backend/app/api/dependencies/rate_limit.py` |
| `AuthenticateUser` | `backend/app/application/use_cases/authenticate_user.py` |
| `RefreshTokens` | `backend/app/application/use_cases/refresh_tokens.py` |
| `get_current_user` | `backend/app/api/dependencies/auth.py` |
| `JWTService` | `backend/app/infrastructure/security/jwt_service.py` |
| `Argon2PasswordHasher` | `backend/app/infrastructure/security/password_hasher.py` |
| `SqlAlchemyUserRepository` | `backend/app/infrastructure/database/repositories/sqlalchemy_user_repository.py` |

---

## 1. Đăng nhập thành công

~~~mermaid
sequenceDiagram
    autonumber
    actor U as Người học
    participant LP as LoginPage (React)
    participant AS as authService
    participant PX as ApiClientProxy<br/>(Proxy #15)
    participant EP as POST /api/v1/auth/login
    participant PR as LoginRateLimit<br/>(address + email)
    participant AR as AddressRateLimit
    participant UC as AuthenticateUser
    participant VO as Email (value object)
    participant RP as SqlAlchemyUserRepository<br/>(Repository #1)
    participant PH as Argon2PasswordHasher
    participant JW as JWTService
    participant ST as authStore (Zustand)

    U->>LP: nhập email + mật khẩu, bấm "Đăng nhập"
    LP->>AS: login(email, password)
    AS->>PX: post("/auth/login", payload,<br/>{skipAuth: true, silentError: true})
    Note over PX: skipAuth nên không gắn Bearer,<br/>silentError nên lỗi hiện tại form, không toast
    PX->>EP: HTTP POST + JSON body

    EP->>EP: LoginRequest (pydantic) kiểm tra body
    EP->>PR: check(address + normalized email)
    PR-->>EP: cho phép
    EP->>AR: check(address)
    Note over PR,AR: Limit = 0 tắt riêng giới hạn đó,<br/>Redis lỗi thì limiter fail-open
    AR-->>EP: cho phép
    EP->>UC: execute(email, password)
    UC->>VO: Email(email)
    VO-->>UC: Email hợp lệ
    UC->>RP: find_by_email(email)
    RP-->>UC: User
    UC->>PH: verify(password, user.password_hash)
    PH-->>UC: True
    UC->>UC: user.ensure_can_log_in()
    UC->>JW: create_access_token(user.id)
    JW-->>UC: access_token (type=access, TTL 30 phút)
    UC->>JW: create_refresh_token(user.id)
    JW-->>UC: refresh_token (type=refresh, TTL 7 ngày)
    UC-->>EP: TokenPair
    EP-->>PX: 200 TokenPairResponse

    PX-->>AS: {access_token, refresh_token}
    AS->>PX: get("/users/me", {headers: {Authorization},<br/>skipAuth: true, silentError: true})
    Note over AS,PX: authService tự gắn Bearer <access_token> vừa nhận,<br/>vì authStore chưa có token (setSession chạy sau)
    PX->>EP: GET /api/v1/users/me
    EP->>EP: get_current_user → JWTService.decode(..., ACCESS)<br/>+ đọc lại User từ DB
    EP-->>PX: 200 UserResponse
    PX-->>AS: UserDto
    AS->>AS: mapUserDtoToUser(dto)
    AS->>ST: setSession(user, tokens)
    Note over ST: access/refresh chỉ ở bộ nhớ,<br/>partialize chỉ ghi `user` vào localStorage
    AS->>PX: invalidateCache()
    AS-->>LP: {user, tokens}
    LP-->>U: điều hướng vào trang chính
~~~

### Ba điểm thiết kế cần nói khi vấn đáp

1. **Role không nằm trong token.** `get_current_user` đọc `User` từ DB mỗi
   request, và `require_role` so sánh `current_user.role`. Nếu đưa role vào JWT
   thì một admin vừa bị hạ quyền vẫn còn quyền cho tới khi token hết hạn.
2. **Token bị vô hiệu khi đổi mật khẩu.** `user.was_issued_before_password_change(claims.issued_at)`
   loại mọi token phát hành trước lần đổi mật khẩu gần nhất — áp dụng cho cả
   access token (`get_current_user`) và refresh token (`RefreshTokens`).
3. **Không tiết lộ email có tồn tại hay không.** Email sai định dạng, email
   không tồn tại và mật khẩu sai đều ném cùng một `InvalidCredentialsError`
   với cùng một thông điệp.

---

## 2. Đăng nhập thất bại

~~~mermaid
sequenceDiagram
    autonumber
    actor U as Người học
    participant LP as LoginPage
    participant PX as ApiClientProxy
    participant EP as POST /auth/login
    participant PR as LoginRateLimit (address + email)
    participant AR as AddressRateLimit
    participant UC as AuthenticateUser
    participant AL as AuditLog
    participant ER as domain_error_response<br/>(mapper dùng chung)
    participant EH as error_handlers<br/>(middleware của A)

    U->>LP: email hoặc mật khẩu sai
    LP->>PX: post("/auth/login", ...)
    PX->>EP: HTTP POST
    EP->>EP: validate LoginRequest
    alt Body không hợp lệ
        EP->>EH: RequestValidationError trước khi vào endpoint
        EH-->>PX: 422 VALIDATION_ERROR (không ghi audit)
    else Body hợp lệ
        EP->>PR: check(address + normalized email)
        alt Vượt giới hạn theo cặp
            PR-->>EP: HTTPException 429 + Retry-After
            EP->>EH: HTTPException lan ra middleware
            EH-->>PX: 429 + Retry-After (không gọi use case, không ghi audit)
        else Còn lượt theo cặp
            PR-->>EP: cho phép
            EP->>AR: check(address)
            alt Vượt giới hạn theo địa chỉ
                AR-->>EP: HTTPException 429 + Retry-After
                EP->>EH: HTTPException lan ra middleware
                EH-->>PX: 429 + Retry-After (không gọi use case, không ghi audit)
            else Còn lượt theo địa chỉ
                AR-->>EP: cho phép
                Note over PR,AR: Mọi lần gọi có body hợp lệ đều được đếm,<br/>kể cả mật khẩu đúng hoặc sai
                EP->>UC: execute(email, password)

                alt Email sai định dạng
                    UC->>UC: Email(email) ném InvalidEmailError
                    UC-->>EP: InvalidCredentialsError("Incorrect email or password")
                else Không tìm thấy user
                    UC->>UC: verify(password, dummy_hash())<br/>để thời gian trả lời bằng một tài khoản thật
                    UC-->>EP: InvalidCredentialsError("Incorrect email or password")
                else Hash không khớp
                    UC-->>EP: InvalidCredentialsError("Incorrect email or password")
                else User bị vô hiệu hóa
                    UC->>UC: ensure_can_log_in() ném InactiveUserError
                    UC-->>EP: InactiveUserError
                end

                EP->>AL: record(auth.login_failed, email, không lưu password)
                Note over EP,AL: Endpoint trả response thay vì raise,<br/>để audit cùng transaction được commit
                EP->>ER: map lỗi bằng mapper chung
                alt InvalidCredentialsError
                    ER-->>EP: 401 {detail: {code: "INVALID_CREDENTIALS", message}}
                else InactiveUserError
                    ER-->>EP: 403 {detail: {code: "USER_INACTIVE", message}}
                end
                EP-->>PX: error response
                PX->>PX: dựng ApiError,<br/>silentError nên không bắn toast
                PX-->>LP: throw ApiError
                LP-->>U: hiện thông báo lỗi ngay trên form
            end
        end
    end
~~~

Thân response lỗi theo đúng khuôn đã chốt trong `docs/api-contract.md`:
`{"detail": {"code": ..., "message": ...}}`; request id nằm ở header
`X-Request-ID`, không nằm trong thân. Body gửi lên sai schema (thiếu field,
email rỗng) bị pydantic chặn trước khi vào endpoint và trả **422** cùng khuôn,
thêm `fields`; các request này không bị rate limit đếm.

---

## 3. Tự động refresh token khi access token hết hạn

Đây là phần Proxy (pattern #15) của E, và là lý do `authService` không cần biết
gì về vòng đời token.

~~~mermaid
sequenceDiagram
    autonumber
    participant CP as Component bất kỳ
    participant SV as services/* (vd. lessonService)
    participant PX as ApiClientProxy
    participant API as Backend /api/v1
    participant RT as RefreshTokens (use case)
    participant ST as authStore

    CP->>SV: gọi một hành động nghiệp vụ
    SV->>PX: get("/lessons")
    PX->>ST: getAccessToken()
    ST-->>PX: access_token (đã hết hạn)
    PX->>API: GET /lessons + Bearer <token cũ>
    API-->>PX: 401 INVALID_TOKEN

    PX->>PX: handleUnauthorized()<br/>(gộp mọi request 401 vào MỘT lần refresh)
    PX->>ST: getRefreshToken()
    ST-->>PX: refresh_token
    PX->>API: POST /auth/refresh {refresh_token}
    API->>RT: execute(refresh_token)
    RT->>RT: decode(..., REFRESH) + đọc User<br/>+ kiểm tra was_issued_before_password_change
    RT-->>API: TokenPair mới
    API-->>PX: 200 {access_token, refresh_token}
    PX->>ST: updateTokens(tokens)

    PX->>API: phát lại GET /lessons + Bearer <token mới>
    API-->>PX: 200 dữ liệu
    PX-->>SV: dữ liệu
    SV-->>CP: dữ liệu

    Note over PX,ST: Nếu refresh bị từ chối (401/403) → clearSession()<br/>và invalidateCache(), giao diện về trạng thái chưa đăng nhập,<br/>proxy không tự điều hướng tới trang đăng nhập
~~~

**Vì sao phải gộp refresh.** Một trang thường bắn vài request song song. Nếu mỗi
request tự gọi `/auth/refresh` thì sẽ tạo các lần gọi refresh trùng lặp và cấp
nhiều cặp token không cần thiết. Backend hiện không thu hồi refresh token cũ
khi cấp cặp mới; gộp request tránh gọi trùng và giữ các request chờ dùng cùng
một kết quả refresh. `handleUnauthorized()` giữ đúng một promise refresh đang
chạy; mọi request 401 khác chờ promise đó rồi mới phát lại.

---

## 4. Đăng ký tài khoản (để so sánh)

~~~mermaid
sequenceDiagram
    autonumber
    actor U as Khách
    participant PX as ApiClientProxy
    participant EP as POST /api/v1/auth/register
    participant UC as RegisterUser
    participant RP as SqlAlchemyUserRepository
    participant PH as Argon2PasswordHasher

    U->>PX: post("/auth/register", {email, password, full_name})
    PX->>EP: HTTP POST
    EP->>UC: execute(RegisterUserCommand)
    UC->>RP: exists_by_email(email)
    alt Email đã tồn tại
        RP-->>UC: True
        UC-->>EP: EmailAlreadyExistsError
        EP-->>PX: 409 EMAIL_ALREADY_EXISTS
    else Email chưa có
        RP-->>UC: False
        UC->>PH: hash(password)
        PH-->>UC: PasswordHash
        UC->>RP: save(User)
        RP-->>UC: User đã lưu
        UC-->>EP: User
        EP-->>PX: 201 UserResponse
    end
~~~

Đăng ký **không** trả token: client phải gọi `/auth/login` sau đó. Giữ như vậy
để chỉ có một đường duy nhất phát hành token pair.

---

## 5. Test phủ luồng này

| Luồng | Test |
|---|---|
| Login thành công, sai mật khẩu, user inactive, 422 | `backend/tests/test_auth_api.py` |
| Rate limit login theo cặp/địa chỉ, 429 và `Retry-After` | `backend/tests/test_rate_limit.py` |
| Phát hành / giải mã / lẫn loại token, token phát hành trước khi đổi mật khẩu | `backend/tests/test_jwt_service.py` |
| Hash và verify mật khẩu | `backend/tests/test_password_hasher.py` |
| `require_role`, 401 vs 403 | `backend/tests/test_rbac.py` |
| Đăng ký, trùng email | `backend/tests/test_register_user.py` |
| `authService.login` map DTO và lưu session | `frontend/src/services/__tests__/authService.test.ts` |
| Trang login trong luồng điều hướng, route cần đăng nhập | `frontend/src/routes/__tests__/AppRouter.test.tsx` |
| `authStore` chỉ persist `user`, không persist token | `frontend/src/store/__tests__/stores.test.ts` |
| Gắn token, gộp refresh, phát lại request | `frontend/src/patterns/proxy/__tests__/ApiClientProxy.test.ts` |
