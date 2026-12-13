from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from code_review.api.app import build_app, create_app
from code_review.core.env import Settings


def _settings() -> Settings:
    return Settings(
        llm_api_key=SecretStr("test-secret-key"),
        llm_base_url="https://models.test/v1",
        llm_model_name="test-model",
        low_severity_green_limit=3,
    )


def test_healthz_returns_ok() -> None:
    client = TestClient(create_app(_settings()))
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_build_app_loads_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                "LLM_API_KEY=file-secret-key",
                "LLM_BASE_URL=https://models.test/v1",
                "LLM_MODEL_NAME=test-model",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    client = TestClient(build_app())
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
