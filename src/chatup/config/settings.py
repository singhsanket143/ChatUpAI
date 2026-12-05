from __future__ import annotations

import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    postgres_user: str = "chatup"
    postgres_password: str = "chatup"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "chatup"

    postgres_pool_min_size: int = 1
    postgres_pool_max_size: int = 8
    postgres_pool_open: bool = True

    openai_api_key: str = ""
    langsmith_tracing: bool = False
    langsmith_api_key: str = ""
    langsmith_project: str = ""
    e2b_api_key: str = ""
    e2b_sandbox_timeout_seconds: int = 600
    e2b_execution_timeout_seconds: int = 60
    chat_model: str = "gpt-6-luna"
    summarization_model: str = "gpt-4o-mini"
    memory_model: str = "gpt-4o-mini"

    memory_debounce_seconds: float = 8.0

    compaction_auto_enabled: bool = True
    compaction_trigger_messages: int = 30
    compaction_trigger_tokens: int = 50000
    compaction_keep_messages: int = 5

    @property
    def database_url(self) -> str:
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def postgres_row_factory(self):
        from psycopg.rows import dict_row

        return dict_row


def _export_provider_env(settings: Settings) -> None:
    """Copy provider settings into os.environ before any model client reads them.

    Pydantic loads `.env` into Settings only. LangChain, LangSmith, and the E2B
    SDK read the process environment, and LangSmith caches those lookups.
    """
    if settings.openai_api_key:
        os.environ.setdefault("OPENAI_API_KEY", settings.openai_api_key)
    if settings.e2b_api_key:
        os.environ.setdefault("E2B_API_KEY", settings.e2b_api_key)
    if settings.langsmith_tracing:
        os.environ["LANGSMITH_TRACING"] = "true"
    if settings.langsmith_api_key:
        os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key)
    if settings.langsmith_project:
        os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)
    from langsmith.utils import get_env_var

    get_env_var.cache_clear()


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    _export_provider_env(settings)
    return settings

