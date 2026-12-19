from pydantic import BaseModel, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_CONFIG = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
_DEFAULT_LOW_LIMIT = 3
_DEFAULT_DATABASE_URL = "sqlite+aiosqlite:///runtime/sqlite/review.db"
_DEFAULT_SESSION_TTL = 14 * 24 * 3600


class Settings(BaseModel):
    llm_api_key: SecretStr
    llm_base_url: str
    llm_model_name: str
    low_severity_green_limit: int
    database_url: str = _DEFAULT_DATABASE_URL
    auth_code_ttl_seconds: int = 600
    auth_code_resend_seconds: int = 60
    auth_code_max_attempts: int = 5
    session_ttl_seconds: int = _DEFAULT_SESSION_TTL
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""
    repo_credential_key: SecretStr = SecretStr("")
    github_token: SecretStr = SecretStr("")
    max_upload_bytes: int = 512_000
    embedding_model_name: str = "Qwen/Qwen3-Embedding-0.6B"
    embedding_device: str = "cpu"
    qdrant_url: str = ""
    qdrant_api_key: SecretStr = SecretStr("")
    schedule_tick_seconds: int = 30
    hot_reload_limit: int = 2


class _EnvValues(BaseSettings):
    # 以可选字段读取原始值，缺项由 load_settings 显式报错或取默认，构造保持对类型检查可见。
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model_name: str | None = None
    low_severity_green_limit: int | None = None
    database_url: str | None = None
    auth_code_ttl_seconds: int | None = None
    auth_code_resend_seconds: int | None = None
    auth_code_max_attempts: int | None = None
    session_ttl_seconds: int | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    repo_credential_key: str | None = None
    github_token: str | None = None
    max_upload_bytes: int | None = None
    embedding_model_name: str | None = None
    embedding_device: str | None = None
    qdrant_url: str | None = None
    qdrant_api_key: str | None = None
    schedule_tick_seconds: int | None = None
    hot_reload_limit: int | None = None

    model_config = _ENV_CONFIG


class SettingsLoadError(ValueError):
    pass


def load_settings() -> Settings:
    values = _EnvValues()
    api_key = (values.llm_api_key or "").strip()
    base_url = (values.llm_base_url or "").strip()
    model_name = (values.llm_model_name or "").strip()
    if not api_key or not base_url or not model_name:
        missing = [
            key
            for key, value in (
                ("llm_api_key", api_key),
                ("llm_base_url", base_url),
                ("llm_model_name", model_name),
            )
            if not value
        ]
        raise SettingsLoadError(f"缺少配置项: {', '.join(missing)}")
    low_limit = (
        values.low_severity_green_limit
        if values.low_severity_green_limit is not None
        else _DEFAULT_LOW_LIMIT
    )
    database_url = (values.database_url or "").strip() or _DEFAULT_DATABASE_URL
    return Settings(
        llm_api_key=SecretStr(api_key),
        llm_base_url=base_url,
        llm_model_name=model_name,
        low_severity_green_limit=low_limit,
        database_url=database_url,
        auth_code_ttl_seconds=_optional(values.auth_code_ttl_seconds, 600),
        auth_code_resend_seconds=_optional(values.auth_code_resend_seconds, 60),
        auth_code_max_attempts=_optional(values.auth_code_max_attempts, 5),
        session_ttl_seconds=_optional(values.session_ttl_seconds, _DEFAULT_SESSION_TTL),
        smtp_host=(values.smtp_host or "").strip(),
        smtp_port=_optional(values.smtp_port, 587),
        smtp_username=(values.smtp_username or "").strip(),
        smtp_password=SecretStr(values.smtp_password or ""),
        smtp_from=(values.smtp_from or "").strip(),
        repo_credential_key=SecretStr((values.repo_credential_key or "").strip()),
        github_token=SecretStr((values.github_token or "").strip()),
        max_upload_bytes=_optional(values.max_upload_bytes, 512_000),
        embedding_model_name=(values.embedding_model_name or "").strip()
        or "Qwen/Qwen3-Embedding-0.6B",
        embedding_device=(values.embedding_device or "").strip() or "cpu",
        qdrant_url=(values.qdrant_url or "").strip(),
        qdrant_api_key=SecretStr((values.qdrant_api_key or "").strip()),
        schedule_tick_seconds=_optional(values.schedule_tick_seconds, 30),
        hot_reload_limit=_optional(values.hot_reload_limit, 2),
    )


def _optional(value: int | None, default: int) -> int:
    return value if value is not None else default
