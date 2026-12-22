import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from qdrant_client import AsyncQdrantClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from code_review.api.auth import bearer_user, build_auth_router
from code_review.api.events import build_events_router
from code_review.api.project_rules import build_rules_router
from code_review.api.projects import build_invites_router, build_projects_router
from code_review.api.reviews import build_reviews_router
from code_review.api.schedules import build_schedules_router
from code_review.api.tasks import build_tasks_router
from code_review.api.webhooks import build_webhooks_router
from code_review.auth.mail import MailSender, build_mail_sender
from code_review.auth.service import (
    AuthError,
    AuthService,
    CodeRequestTooFrequentError,
    InvalidCredentialsError,
)
from code_review.core.env import Settings, load_settings
from code_review.ingestion.github import GitHubClient
from code_review.ingestion.uploads import UploadStore
from code_review.knowledge.store import (
    LocalSentenceTransformerEmbedding,
    RuleStore,
)
from code_review.persistence.events import EventStore
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import TaskStore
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
from code_review.review.aggregates import AggregateStore
from code_review.review.contracts import ReviewTask
from code_review.review.engine import ReviewEngine
from code_review.review.model import OpenAIModelClient
from code_review.review.reload import HotReloadRegistry
from code_review.review.service import (
    ReviewService,
    SnapshotBuilder,
)
from code_review.review.worker import ReviewWorker
from code_review.triggers.github_webhook import WebhookService
from code_review.triggers.schedules import ScheduleRunner, ScheduleStore

logger = structlog.get_logger()


def _build_snapshots(
    *,
    uploads: UploadStore,
    checkout_root: Path,
    remote_base: str,
    client_factory: Callable[[str | None], GitHubClient] | None = None,
) -> SnapshotBuilder:
    def default_factory(token: str | None = None) -> GitHubClient:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return GitHubClient(httpx.AsyncClient(headers=headers, timeout=30.0, follow_redirects=True))

    return SnapshotBuilder(
        uploads=uploads,
        github_client_factory=client_factory or default_factory,
        checkout_root=checkout_root,
        remote_base=remote_base,
    )


def create_app(
    settings: Settings,
    *,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    mail: MailSender | None = None,
    repository_verifier: RepositoryVerifier | None = None,
    review_engine: ReviewEngine | None = None,
    run_worker_loop: bool = False,
    run_scheduler_loop: bool = False,
    schedule_tick_seconds: float = 30.0,
    snapshot_remote_base: str = "https://github.com",
    github_client_factory: Callable[[str | None], GitHubClient] | None = None,
    checkout_root: Path | None = None,
) -> FastAPI:
    engine = None
    if sessionmaker is None:
        engine = create_async_engine(settings.database_url)
        sessionmaker = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        worker_task: asyncio.Task | None = None
        scheduler_task: asyncio.Task | None = None
        if run_worker_loop and app.state.review_worker is not None:
            worker_task = asyncio.create_task(app.state.review_worker.run_forever())
        if run_scheduler_loop:
            scheduler_task = asyncio.create_task(
                app.state.schedule_runner.run_forever(schedule_tick_seconds)
            )
        yield
        for task in (worker_task, scheduler_task):
            if task is not None:
                task.cancel()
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
    rules_store = RuleStore(
        sessionmaker,
        embedding=LocalSentenceTransformerEmbedding(
            settings.embedding_model_name, settings.embedding_device
        ),
        qdrant=AsyncQdrantClient(
            settings.qdrant_url or ":memory:",
            api_key=settings.qdrant_api_key.get_secret_value() or None,
        ),
        model_name=settings.embedding_model_name,
        rules_root=Path("runtime/rules"),
    )
    tasks = TaskStore(sessionmaker)
    results = ResultStore(sessionmaker)
    events = EventStore(sessionmaker)
    uploads = UploadStore(Path("runtime/uploads"), max_bytes=settings.max_upload_bytes)
    github_token = settings.github_token.get_secret_value() or None
    snapshots = _build_snapshots(
        uploads=uploads,
        checkout_root=checkout_root or Path("runtime/repos/reviews"),
        remote_base=snapshot_remote_base,
        client_factory=github_client_factory,
    )
    review_service = ReviewService(
        sessionmaker,
        tasks=tasks,
        results=results,
        events=events,
        projects=projects,
        uploads=uploads,
        snapshot_builder=snapshots,
        model_name=settings.llm_model_name,
        rules_store=rules_store,
        fernet_key=settings.repo_credential_key.get_secret_value(),
        github_token=github_token,
    )
    hot_reloads = HotReloadRegistry()
    webhooks = WebhookService(
        sessionmaker,
        tasks=tasks,
        events=events,
        projects=projects,
        reviews=review_service,
        reloads=hot_reloads,
        fernet_key=settings.repo_credential_key.get_secret_value(),
    )

    async def reload_followup(task: ReviewTask, head: str) -> None:
        if task.project_id is None:
            return
        await webhooks.followup_task(
            task.project_id, task.target.object_key, head, source_task_id=task.id
        )

    worker = ReviewWorker(
        tasks=tasks,
        results=results,
        events=events,
        service=review_service,
        engine=review_engine,
        canceller=review_service.cancels,
        checkout_root=checkout_root or Path("runtime/repos/reviews"),
        rules_store=rules_store,
        reloads=hot_reloads,
        followup=reload_followup,
        hot_reload_limit=settings.hot_reload_limit,
        remote_base=snapshot_remote_base,
    )
    app.state.mail = mail
    app.state.tasks = tasks
    app.state.events = events
    app.state.review_service = review_service
    app.state.review_worker = worker
    app.state.uploads = uploads
    schedules = ScheduleStore(sessionmaker)
    schedule_runner = ScheduleRunner(
        schedules=schedules,
        tasks=tasks,
        events=events,
        projects=projects,
        reviews=review_service,
        github_client_factory=github_client_factory or review_service.github_client_factory,
    )
    projects.register_delete_cleanup(schedules.delete_project_data)
    aggregate_store = AggregateStore(sessionmaker)
    projects.register_delete_cleanup(webhooks.delete_project_data)
    app.state.projects = projects
    app.state.webhooks = webhooks
    app.state.hot_reloads = hot_reloads
    app.state.schedules = schedules
    app.state.schedule_runner = schedule_runner
    current_user = bearer_user(auth)
    app.include_router(build_auth_router(auth))
    app.include_router(build_projects_router(projects, current_user))
    app.include_router(build_invites_router(projects, current_user))
    app.include_router(
        build_reviews_router(review_service, current_user, uploads, results, aggregate_store)
    )
    app.include_router(build_tasks_router(aggregate_store, current_user))
    app.include_router(build_rules_router(rules_store, projects, current_user))
    app.include_router(build_schedules_router(schedules, projects, current_user))
    app.include_router(build_webhooks_router(webhooks, projects, current_user))
    app.include_router(build_events_router(review_service, events, current_user))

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
    settings = load_settings()
    from openai import AsyncOpenAI

    engine = ReviewEngine(
        OpenAIModelClient(
            AsyncOpenAI(
                api_key=settings.llm_api_key.get_secret_value(),
                base_url=settings.llm_base_url,
            )
        )
    )
    return create_app(settings, review_engine=engine, run_worker_loop=True)
