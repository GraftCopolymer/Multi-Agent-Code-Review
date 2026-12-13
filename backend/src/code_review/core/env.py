from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_CONFIG = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


class Settings(BaseSettings):
    llm_api_key: SecretStr
    llm_base_url: str
    llm_model_name: str

    model_config = _ENV_CONFIG


class _EnvValues(BaseSettings):
    # 以可选字段读取原始值，缺项由 load_settings 显式报错，Settings 的构造保持对类型检查可见。
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model_name: str | None = None

    model_config = _ENV_CONFIG


class SettingsLoadError(ValueError):
    pass


def load_settings() -> Settings:
    values = _EnvValues()
    api_key = values.llm_api_key
    base_url = values.llm_base_url
    model_name = values.llm_model_name
    if api_key is None or base_url is None or model_name is None:
        missing = [
            key
            for key in ("llm_api_key", "llm_base_url", "llm_model_name")
            if getattr(values, key) is None
        ]
        raise SettingsLoadError(f"缺少配置项: {', '.join(missing)}")
    return Settings(
        llm_api_key=SecretStr(api_key),
        llm_base_url=base_url,
        llm_model_name=model_name,
    )
