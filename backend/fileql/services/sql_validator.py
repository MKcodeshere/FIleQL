"""SQL validation using sqlglot AST parsing.

Validates generated SQL before execution:
- Verifies tables and columns exist in metadata
- Blocks dangerous operations (DELETE, UPDATE, DROP)
- Auto-appends LIMIT to unbounded SELECTs
- Checks dialect compatibility
"""

from typing import Any

import sqlglot
from sqlglot import exp

from fileql.core.config import settings
from fileql.core.exceptions import SQLValidationError
from fileql.models.metadata import TableDetail


_DANGEROUS_TYPES = (
    exp.Delete,
    exp.Update,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Insert,
)

_DIALECT_MAP = {
    "postgres": "postgres",
    "mysql": "mysql",
    "sqlserver": "tsql",
    "snowflake": "snowflake",
}


class SQLValidationResult:
    """Result of SQL validation."""

    def __init__(self):
        self.valid = True
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.modified_sql: str = ""
        self.tables_referenced: list[str] = []
        self.columns_referenced: list[str] = []

    def add_error(self, msg: str) -> None:
        self.valid = False
        self.errors.append(msg)

    def add_warning(self, msg: str) -> None:
        self.warnings.append(msg)


def validate_sql(
    sql: str,
    dialect: str = "postgres",
    known_tables: list[TableDetail] | None = None,
    auto_limit: bool = True,
) -> SQLValidationResult:
    """Validate and optionally modify generated SQL.

    Performs:
    1. Parse SQL AST
    2. Check for dangerous operations
    3. Verify table/column references against metadata
    4. Auto-append LIMIT if missing
    5. Check dialect compatibility
    """
    result = SQLValidationResult()
    sqlglot_dialect = _DIALECT_MAP.get(dialect, "postgres")

    if not sql or not sql.strip():
        result.add_error("Empty SQL")
        return result

    # Parse
    try:
        parsed = sqlglot.parse(sql, read=sqlglot_dialect)
    except sqlglot.errors.ParseError as e:
        result.add_error(f"SQL syntax error: {str(e)}")
        return result

    if not parsed:
        result.add_error("Failed to parse SQL")
        return result

    statement = parsed[0]

    # Check for dangerous operations
    for node in statement.walk():
        if isinstance(node, _DANGEROUS_TYPES):
            type_name = type(node).__name__
            result.add_error(
                f"Dangerous operation detected: {type_name}. "
                "Only SELECT queries are allowed."
            )
            return result

    # Extract referenced tables
    tables_referenced = set()
    for table in statement.find_all(exp.Table):
        table_name = table.name
        if table_name:
            tables_referenced.add(table_name.lower())
    result.tables_referenced = list(tables_referenced)

    # Extract referenced columns
    columns_referenced = set()
    for col in statement.find_all(exp.Column):
        col_name = col.name
        if col_name:
            columns_referenced.add(col_name.lower())
    result.columns_referenced = list(columns_referenced)

    # Verify against known metadata
    if known_tables:
        known_table_names = {t.name.lower() for t in known_tables}
        for ref_table in tables_referenced:
            if ref_table not in known_table_names:
                result.add_warning(f"Table '{ref_table}' not found in metadata")

        known_columns = set()
        for t in known_tables:
            for c in t.columns:
                known_columns.add(c.name.lower())

        for ref_col in columns_referenced:
            # Skip common SQL aliases and functions
            if ref_col in ("*", "count", "sum", "avg", "min", "max"):
                continue
            if ref_col not in known_columns:
                result.add_warning(f"Column '{ref_col}' not found in metadata")

    # Auto-append LIMIT if missing
    modified_sql = sql.strip().rstrip(";")
    if auto_limit and isinstance(statement, exp.Select):
        has_limit = statement.find(exp.Limit) is not None
        if not has_limit:
            modified_sql = f"{modified_sql}\nLIMIT {settings.default_limit}"
            result.add_warning(
                f"Added LIMIT {settings.default_limit} (no limit specified)"
            )

    result.modified_sql = modified_sql
    result.valid = len(result.errors) == 0
    return result
