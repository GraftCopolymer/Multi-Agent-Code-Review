from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from code_review.api.auth import bearer_user, build_auth_router
from code_review.api.projects import build_invites_router, build_projects_router
from code_review.auth.mail import MailSender, build_mail_sender
from code_review.auth.service import (
    AuthError,
    AuthService,
    CodeRequestTooFrequentError,
    InvalidCredentialsError,
)
from code_review.core.env import Settings, load_settings
from code_review.projects.access import ProjectAccessError
from code_review.projects.credentials import (
    RepositoryAccessError,
    RepositoryConfigError,
    RepositoryVerifier,
)
from code_review.projects.service import (
    HttpxRepositoryVerifier,
    InviteInvalidError,
    ProjectNotFoundError,
    ProjectService,
)

logger = structlog.get_logger()


def create_app(
    settings: Settings,
    *,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    mail: MailSender | None = None,
    repository_verifier: RepositoryVerifier | None = None,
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
        if own_verifier is not None:
            await own_verifier.close()

    app = FastAPI(lifespan=lifespan)
    mail = mail or build_mail_sender(
        host=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.smtp_username,
        password=settings.smtp_password.get_secret_value(),
        sender=settings.smtp_from,
    )
    own_verifier: HttpxRepositoryVerifier | None = None
    if repository_verifier is not None:
        verifier = repository_verifier
    else:
        own_verifier = HttpxRepositoryVerifier(httpx.AsyncClient(timeout=10.0))
        verifier = own_verifier
    auth = AuthService(
        sessionmaker,
        mail=mail,
        code_ttl_seconds=settings.auth_code_ttl_seconds,
        code_resend_seconds=settings.auth_code_resend_seconds,
        code_max_attempts=settings.auth_code_max_attempts,
        session_ttl_seconds=settings.session_ttl_seconds,
    )
    projects = ProjectService(
        sessionmaker,
        fernet_key=settings.repo_credential_key.get_secret_value(),
        verifier=verifier,
    )
    current_user = bearer_user(auth)
    app.include_router(build_auth_router(auth))
    app.include_router(build_projects_router(projects, current_user))
    app.include_router(build_invites_router(projects, current_user))

    @app.exception_handler(AuthError)
    async def auth_error_handler(_: Request, exc: AuthError) -> JSONResponse:
        if isinstance(exc, InvalidCredentialsError):
            status = 401
        elif isinstance(exc, CodeRequestTooFrequentError):
            status = 429
        else:
            status = 400
        return JSONResponse(status_code=status, content={"detail": str(exc)})

    @app.exception_handler(ProjectAccessError)
    async def access_error_handler(_: Request, exc: ProjectAccessError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.exception_handler(ProjectNotFoundError)
    async def not_found_error_handler(_: Request, exc: ProjectNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(InviteInvalidError)
    async def invite_error_handler(_: Request, exc: InviteInvalidError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(RepositoryAccessError)
    async def repository_error_handler(_: Request, exc: RepositoryAccessError) -> JSONResponse:
        if isinstance(exc, RepositoryConfigError):
            return JSONResponse(status_code=500, content={"detail": str(exc)})
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


def build_app() -> FastAPI:
    return create_app(load_settings())
