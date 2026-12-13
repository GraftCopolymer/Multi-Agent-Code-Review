import os
import subprocess
import sys
from pathlib import Path

import pytest

from code_review.core.env import SettingsLoadError, load_settings

SECRET = "test-secret-key"
BASE_URL = "https://models.test/v1"
MODEL_NAME = "test-model"
ENV_KEYS = ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL_NAME")


def _write_env_file(directory: Path) -> None:
    content = "\n".join(
        [
            f"LLM_API_KEY={SECRET}",
            f"LLM_BASE_URL={BASE_URL}",
            f"LLM_MODEL_NAME={MODEL_NAME}",
        ]
    )
    (directory / ".env").write_text(content + "\n", encoding="utf-8")


def test_settings_load_at_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    src_dir = Path(__file__).resolve().parents[2] / "src"
    env = {key: value for key, value in os.environ.items() if not key.startswith("LLM_")}
    env["PYTHONPATH"] = str(src_dir)
    imported = subprocess.run(
        [sys.executable, "-c", "import code_review.core.env"],
        capture_output=True,
        cwd=tmp_path,
        env=env,
        check=False,
        text=True,
        timeout=60,
    )
    assert imported.returncode == 0, imported.stderr

    with pytest.raises(SettingsLoadError) as excinfo:
        load_settings()
    message = str(excinfo.value)
    for key in ("llm_api_key", "llm_base_url", "llm_model_name"):
        assert key in message


def test_settings_reads_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    _write_env_file(tmp_path)

    settings = load_settings()

    assert settings.llm_api_key.get_secret_value() == SECRET
    assert settings.llm_base_url == BASE_URL
    assert settings.llm_model_name == MODEL_NAME
    rendered = repr(settings)
    assert SECRET not in rendered
    assert "**********" in rendered
