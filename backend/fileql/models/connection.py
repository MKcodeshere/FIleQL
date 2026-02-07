"""Pydantic models for database connections."""

from typing import Optional

from pydantic import BaseModel, Field

from fileql.models.metadata import Dialect


class ConnectionConfig(BaseModel):
    """Database connection configuration. Session-only, never persisted."""

    dialect: Dialect
    host: str = ""
    port: int = 5432
    database: str = ""
    username: str = ""
    password: str = ""

    # Snowflake-specific
    account: str = ""
    warehouse: str = ""
    role: str = ""
    schema_name: str = ""

    # Snowflake auth options
    # - If passcode is provided, we attempt USERNAME_PASSWORD_MFA.
    passcode: str = ""
    # - If private_key_pem is provided, we use key-pair auth.
    private_key_pem: str = ""
    private_key_passphrase: str = ""

    # SSL
    use_ssl: bool = False

    def get_display_name(self) -> str:
        """Human-readable connection name (no password)."""
        if self.dialect == Dialect.SNOWFLAKE:
            return f"{self.dialect.value}://{self.account}/{self.database}"
        return f"{self.dialect.value}://{self.host}:{self.port}/{self.database}"


class ConnectionTestRequest(BaseModel):
    """Request body for testing a connection."""

    config: ConnectionConfig


class ConnectionTestResponse(BaseModel):
    """Response from a connection test."""

    success: bool
    message: str
    table_count: int | None = None
    dialect: str = ""


class ConnectionCreateRequest(BaseModel):
    """Request body to create a session-scoped connection."""

    config: ConnectionConfig
    session_id: str = ""


class ConnectionCreateResponse(BaseModel):
    """Response from creating a connection."""

    session_id: str
    dialect: str
    display_name: str
    table_count: int


class SchemaInfo(BaseModel):
    """Schema/table listing for profiling selection."""

    schema_name: str
    tables: list[str] = Field(default_factory=list)
    table_count: int = 0
