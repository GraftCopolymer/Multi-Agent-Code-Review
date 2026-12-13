from pydantic import BaseModel, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_CONFIG = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
_DEFAULT_LOW_LIMIT = 3


class Settings(BaseModel):
    llm_api_key: SecretStr
    llm_base_url: str
    llm_model_name: str
    low_severity_green_limit: int


class _EnvValues(BaseSettings):
    # 以可选字段读取原始值，缺项由 load_settings 显式报错，Settings 的构造保持对类型检查可见。
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model_name: str | None = None
    low_severity_green_limit: int | None = None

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
    return Settings(
        llm_api_key=SecretStr(api_key),
        llm_base_url=base_url,
        llm_model_name=model_name,
        low_severity_green_limit=low_limit,
    )
