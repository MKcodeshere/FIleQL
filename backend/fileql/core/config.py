"""Application configuration via environment variables."""

from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Global application settings loaded from environment."""

    # App
    app_name: str = "FileQL"
    app_version: str = "0.1.0"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: list[str] = ["http://localhost:3000"]

    # Data directory for SQLite stores and uploaded files
    data_dir: Path = Path("data")

    # SQLite
    metadata_db_path: str = "data/fileql_metadata.db"

    # LLM defaults (user overrides via settings API)
    default_llm_provider: str = ""
    default_llm_model: str = ""
    default_llm_api_key: str = ""

    # Profiler defaults
    default_max_sample_values: int = 20
    default_sample_rows: int = 10000
    default_profiler_parallel: int = 4

    # Query pipeline
    query_timeout_seconds: int = 30
    llm_timeout_seconds: int = 60
    max_result_rows: int = 10000
    default_limit: int = 1000
    fts_top_k_tables: int = 10

    # Session
    session_ttl_minutes: int = 120

    model_config = {"env_prefix": "FILEQL_", "env_file": ".env"}


settings = Settings()


def ensure_data_dir() -> None:
    """Create data directory if it doesn't exist."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
