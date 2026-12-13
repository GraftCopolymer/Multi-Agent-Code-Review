from fastapi import FastAPI

from code_review.core.env import Settings, load_settings


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


def build_app() -> FastAPI:
    return create_app(load_settings())
