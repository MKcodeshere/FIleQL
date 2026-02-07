"""Logging helpers for FileQL.

We keep this intentionally lightweight: logs go to stdout so you can see
exactly what happens during chat and profiling.
"""

from __future__ import annotations

import logging
import os


def configure_logging() -> None:
    """Configure application logging."""
    level = os.getenv("FILEQL_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    # Reduce noisy third-party logs
    logging.getLogger("botocore.credentials").setLevel(logging.WARNING)
    # Snowflake connector token_cache can emit noisy errors on some Windows setups.
    logging.getLogger("snowflake.connector.token_cache").setLevel(logging.CRITICAL)


def get_logger(name: str = "fileql") -> logging.Logger:
    return logging.getLogger(name)
