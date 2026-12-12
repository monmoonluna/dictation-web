"""FastAPI application entry point."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.middleware.error_handlers import register_error_handlers
from app.api.middleware.request_context import RequestContextMiddleware, configure_logging
from app.api.prefix import API_PREFIX
from app.api.router import api_router
from app.infrastructure.config.settings import get_settings

API_VERSION = "1.0.0"

API_DESCRIPTION = """\
Backend for the dictation practice app.

**Error envelope.** Every failure, validation included, has the same body:

```json
{"detail": {"code": "INVALID_TOKEN", "message": "Invalid or expired token"}}
```

`code` is stable and is what a client should branch on; `message` is for
humans. A 422 carries an extra `fields` array. A 500 returns code
`INTERNAL_ERROR` and never a stack trace.

**Auth.** Send `Authorization: Bearer <access_token>`. Access tokens last
`ACCESS_TOKEN_EXPIRE_MINUTES`; refresh with `POST /auth/refresh`. Changing a
password invalidates every token issued before that moment.

**Request ids.** Each response carries `X-Request-ID`; send your own to have it
echoed back. Quote it when reporting a bug.
"""


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, log_sql=settings.debug)

    application = FastAPI(
        title=settings.app_name,
        version=API_VERSION,
        description=API_DESCRIPTION,
        # debug=True makes Starlette return the traceback to the client and
        # bypasses the handlers below, so it is never enabled here.
        docs_url="/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )

    application.add_middleware(RequestContextMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_error_handlers(application)
    application.include_router(api_router, prefix=API_PREFIX)
    return application


app = create_app()
