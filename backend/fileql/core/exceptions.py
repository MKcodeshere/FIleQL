"""Custom exception hierarchy for FileQL."""


class FileQLError(Exception):
    """Base exception for all FileQL errors."""

    def __init__(self, message: str, status_code: int = 500):
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


class MetadataParseError(FileQLError):
    """Failed to parse a metadata file."""

    def __init__(self, message: str, filename: str = ""):
        self.filename = filename
        super().__init__(f"Parse error in '{filename}': {message}", status_code=422)


class MetadataValidationError(FileQLError):
    """Metadata file parsed but failed validation."""

    def __init__(self, message: str, errors: list[dict] | None = None):
        self.errors = errors or []
        super().__init__(message, status_code=422)


class ConnectionError(FileQLError):
    """Database connection failed."""

    def __init__(self, message: str):
        super().__init__(message, status_code=400)


class ConnectionNotFoundError(FileQLError):
    """No active connection for the given session."""

    def __init__(self, session_id: str):
        super().__init__(
            f"No active connection for session '{session_id}'", status_code=404
        )


class ProfilerError(FileQLError):
    """Profiling operation failed."""

    def __init__(self, message: str):
        super().__init__(message, status_code=500)


class LLMError(FileQLError):
    """LLM call failed."""

    def __init__(self, message: str):
        super().__init__(message, status_code=502)


class LLMNotConfiguredError(FileQLError):
    """No LLM provider configured."""

    def __init__(self):
        super().__init__(
            "No LLM provider configured. Go to Settings to add your API key.",
            status_code=400,
        )


class QueryExecutionError(FileQLError):
    """SQL query execution failed."""

    def __init__(self, message: str, sql: str = ""):
        self.sql = sql
        super().__init__(message, status_code=400)


class SQLValidationError(FileQLError):
    """Generated SQL failed validation."""

    def __init__(self, message: str, sql: str = ""):
        self.sql = sql
        super().__init__(message, status_code=422)
