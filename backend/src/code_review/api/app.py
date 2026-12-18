from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from code_review.api.auth import build_auth_router
from code_review.auth.mail import MailSender, build_mail_sender
from code_review.auth.service import (
    AuthError,
    AuthService,
    CodeRequestTooFrequentError,
    InvalidCredentialsError,
)
from code_review.core.env import Settings, load_settings

logger = structlog.get_logger()


def create_app(
    settings: Settings,
    *,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    mail: MailSender | None = None,
) -> FastAPI:
    engine = None
    if sessionmaker is None:
        engine = create_async_engine(settings.database_url)
        sessionmaker = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if engine is not None:
            await engine.dispose()

    app = FastAPI(lifespan=lifespan)
    mail = mail or build_mail_sender(
        host=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.smtp_username,
        password=settings.smtp_password.get_secret_value(),
        sender=settings.smtp_from,
    )
    auth = AuthService(
        sessionmaker,
        mail=mail,
        code_ttl_seconds=settings.auth_code_ttl_seconds,
        code_resend_seconds=settings.auth_code_resend_seconds,
        code_max_attempts=settings.auth_code_max_attempts,
        session_ttl_seconds=settings.session_ttl_seconds,
    )
    app.include_router(build_auth_router(auth))

    @app.exception_handler(AuthError)
    async def auth_error_handler(_: Request, exc: AuthError) -> JSONResponse:
        if isinstance(exc, InvalidCredentialsError):
            status = 401
        elif isinstance(exc, CodeRequestTooFrequentError):
            status = 429
        else:
            status = 400
        return JSONResponse(status_code=status, content={"detail": str(exc)})

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


def build_app() -> FastAPI:
    return create_app(load_settings())
