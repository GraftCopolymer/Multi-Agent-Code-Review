from pydantic_settings import BaseSettings, SettingsConfigDict


class _EnvVar(BaseSettings):
    llm_api_key: str
    llm_base_url: str

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

EnvVar = _EnvVar()