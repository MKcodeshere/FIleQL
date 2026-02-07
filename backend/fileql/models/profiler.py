"""Pydantic models for the profiler pipeline."""

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ProfilingLevel(str, Enum):
    NONE = "none"
    BASIC = "basic"
    FULL = "full"


class ProfileConfig(BaseModel):
    """Configuration for the schema profiling job."""

    session_id: str
    profiling_level: ProfilingLevel = ProfilingLevel.BASIC
    max_sample_values: int = Field(20, ge=1, le=500)
    sample_rows: int = Field(10000, ge=-1)
    exclude_tables: str = Field("", description="Regex pattern to exclude tables")
    exclude_columns: str = Field("", description="Regex pattern to exclude columns")
    parallel: int = Field(4, ge=1, le=16)
    include_schemas: list[str] = Field(
        default_factory=list, description="Schemas to include (empty = all)"
    )
    include_tables: list[str] = Field(
        default_factory=list, description="Tables to include (empty = all)"
    )
    output_format: str = Field("yaml", description="Output format: yaml, json, md")
    enrich_with_llm: bool = Field(
        False, description="Use LLM to generate column descriptions"
    )
    description_concurrency: int = Field(
        5, ge=1, le=10, description="Parallel LLM calls for description generation"
    )


class TableProfileStatus(BaseModel):
    """Status of profiling for a single table."""

    table_name: str
    status: str = "queued"  # queued, profiling, done, skipped, error
    error_message: str = ""
    columns_profiled: int = 0
    total_columns: int = 0


class ProfileJobStatus(BaseModel):
    """Overall profiling job status."""

    job_id: str
    status: str = "running"  # running, completed, cancelled, error
    total_tables: int = 0
    completed_tables: int = 0
    skipped_tables: int = 0
    error_tables: int = 0
    relationships_found: int = 0
    enum_columns_found: int = 0
    elapsed_seconds: float = 0
    estimated_remaining_seconds: float | None = None
    table_statuses: list[TableProfileStatus] = Field(default_factory=list)


class ProfileResult(BaseModel):
    """Result of a completed profiling job."""

    job_id: str
    status: str
    metadata_id: str = ""
    table_count: int = 0
    column_count: int = 0
    relationship_count: int = 0
    value_profiles_count: int = 0
    domains: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
