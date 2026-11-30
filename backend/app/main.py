"""FastAPI application entry point."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.middleware.error_handlers import register_error_handlers
from app.api.middleware.request_context import RequestContextMiddleware, configure_logging
from app.api.router import api_router
from app.infrastructure.config.settings import get_settings

API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, log_sql=settings.debug)

    application = FastAPI(
        title=settings.app_name,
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
