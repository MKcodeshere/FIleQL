"""Pydantic models for the chat / query pipeline."""

from typing import Any, Optional

from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    """User's natural language query."""

    question: str
    session_id: str = ""
    execute: bool = Field(
        False, description="If true and DB connected, execute the SQL and return results"
    )
    metadata_id: str | None = None
    conversation_id: str | None = None


class GeneratedSQL(BaseModel):
    """LLM-generated SQL with metadata."""

    sql: str
    explanation: str = ""
    tables_used: list[str] = Field(default_factory=list)
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    dialect: str = ""


class QueryResult(BaseModel):
    """Executed query results."""

    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    execution_time_ms: float = 0
    truncated: bool = False


class QueryResponse(BaseModel):
    """Full response to a user query."""

    question: str
    generated_sql: GeneratedSQL
    result: QueryResult | None = None
    error: str | None = None
    total_time_ms: float = 0
    phases: dict[str, float] = Field(
        default_factory=dict,
        description="Time breakdown by phase: routing, assembly, generation, validation, execution",
    )


class ExecuteRequest(BaseModel):
    """Request to execute a specific SQL statement."""

    sql: str
    session_id: str


class EditAndExecuteRequest(BaseModel):
    """Request to execute user-modified SQL."""

    original_sql: str
    modified_sql: str
    session_id: str


class ConversationMessage(BaseModel):
    """A single message in a conversation."""

    role: str = Field(..., description="'user' or 'assistant'")
    question: str = ""
    sql: str = ""
    result_summary: str = ""
    error: str = ""
