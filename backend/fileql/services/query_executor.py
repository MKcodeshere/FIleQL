"""Query executor -- runs SQL against user's database and streams results.

Enforces read-only, timeout, and row limits.
"""

import time
from typing import Any

from fileql.core.config import settings
from fileql.core.exceptions import ConnectionNotFoundError, QueryExecutionError
from fileql.core.security import Session
from fileql.models.chat import QueryResult


async def execute_query(
    session: Session,
    sql: str,
    max_rows: int | None = None,
    target_database: str | None = None,
) -> QueryResult:
    """Execute a SQL query against the user's connected database.

    Uses the session's stored credentials. Enforces read-only and timeout.
    
    Args:
        target_database: For Snowflake, switch to this database before query execution.
    """
    if not session.db_credentials:
        raise ConnectionNotFoundError(session.session_id)

    max_rows = max_rows or settings.max_result_rows
    dialect = session.db_dialect or "postgres"
    creds = session.db_credentials

    t0 = time.perf_counter()

    try:
        if dialect == "postgres":
            result = await _execute_postgres(creds, sql, max_rows)
        elif dialect == "mysql":
            result = await _execute_mysql(creds, sql, max_rows)
        elif dialect == "snowflake":
            result = await _execute_snowflake(session, creds, sql, max_rows, target_database)
        elif dialect == "sqlserver":
            result = await _execute_sqlserver(creds, sql, max_rows)
        else:
            raise QueryExecutionError(f"Unsupported dialect: {dialect}", sql)

        execution_time = (time.perf_counter() - t0) * 1000
        result.execution_time_ms = round(execution_time, 2)
        return result

    except QueryExecutionError:
        raise
    except Exception as e:
        raise QueryExecutionError(f"Query execution failed: {str(e)}", sql)


async def _execute_postgres(creds: dict, sql: str, max_rows: int) -> QueryResult:
    """Execute against PostgreSQL using asyncpg."""
    import asyncpg

    conn = await asyncpg.connect(
        host=creds.get("host", "localhost"),
        port=creds.get("port", 5432),
        database=creds.get("database", ""),
        user=creds.get("username", ""),
        password=creds.get("password", ""),
        timeout=settings.query_timeout_seconds,
    )
    try:
        # Set read-only
        await conn.execute("SET TRANSACTION READ ONLY")

        # Execute with timeout
        stmt = await conn.prepare(sql)
        columns = [attr.name for attr in stmt.get_attributes()]
        records = await stmt.fetch(timeout=settings.query_timeout_seconds)

        rows = [list(r.values()) for r in records]
        truncated = len(rows) > max_rows
        if truncated:
            rows = rows[:max_rows]

        return QueryResult(
            columns=columns,
            rows=_serialize_rows(rows),
            row_count=len(rows),
            truncated=truncated,
        )
    finally:
        await conn.close()


async def _execute_mysql(creds: dict, sql: str, max_rows: int) -> QueryResult:
    """Execute against MySQL using aiomysql."""
    import aiomysql

    conn = await aiomysql.connect(
        host=creds.get("host", "localhost"),
        port=creds.get("port", 3306),
        db=creds.get("database", ""),
        user=creds.get("username", ""),
        password=creds.get("password", ""),
        connect_timeout=settings.query_timeout_seconds,
    )
    try:
        async with conn.cursor() as cursor:
            # Set read-only
            await cursor.execute("SET TRANSACTION READ ONLY")
            await cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = await cursor.fetchall()

            rows = [list(r) for r in rows]
            truncated = len(rows) > max_rows
            if truncated:
                rows = rows[:max_rows]

            return QueryResult(
                columns=columns,
                rows=_serialize_rows(rows),
                row_count=len(rows),
                truncated=truncated,
            )
    finally:
        conn.close()


async def _execute_snowflake(session: Session, creds: dict, sql: str, max_rows: int, target_database: str | None = None) -> QueryResult:
    """Execute against Snowflake using snowflake-connector-python (sync wrapper).
    
    Args:
        target_database: If provided, execute USE DATABASE before the query to switch context.
    """
    import asyncio

    import snowflake.connector

    # If we have a live Snowflake session connection, use it on the main thread
    # (Snowflake connections are not reliably usable across threads).
    if session.db_client is not None:
        with session.db_client_lock:
            cursor = session.db_client.cursor()
            # Switch database context if needed
            if target_database:
                cursor.execute(f'USE DATABASE "{target_database}"')
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchall()
            rows = [list(r) for r in rows]
            truncated = len(rows) > max_rows
            if truncated:
                rows = rows[:max_rows]
            return QueryResult(
                columns=columns,
                rows=_serialize_rows(rows),
                row_count=len(rows),
                truncated=truncated,
            )

    # Fallback: one-off connection (may require MFA again)
    import asyncio
    from fileql.services.snowflake_client import connect_snowflake

    def _run_sync_oneoff():
        conn = connect_snowflake(creds)
        try:
            cursor = conn.cursor()
            # Switch database context if needed
            if target_database:
                cursor.execute(f'USE DATABASE "{target_database}"')
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchall()
            rows = [list(r) for r in rows]
            truncated = len(rows) > max_rows
            if truncated:
                rows = rows[:max_rows]
            return QueryResult(
                columns=columns,
                rows=_serialize_rows(rows),
                row_count=len(rows),
                truncated=truncated,
            )
        finally:
            conn.close()

    return await asyncio.to_thread(_run_sync_oneoff)


async def _execute_sqlserver(creds: dict, sql: str, max_rows: int) -> QueryResult:
    """Execute against SQL Server using aioodbc."""
    import aioodbc

    dsn = (
        f"DRIVER={{ODBC Driver 17 for SQL Server}};"
        f"SERVER={creds.get('host', 'localhost')},{creds.get('port', 1433)};"
        f"DATABASE={creds.get('database', '')};"
        f"UID={creds.get('username', '')};"
        f"PWD={creds.get('password', '')};"
    )

    conn = await aioodbc.connect(dsn=dsn, timeout=settings.query_timeout_seconds)
    try:
        cursor = await conn.cursor()
        await cursor.execute(sql)
        columns = [desc[0] for desc in cursor.description] if cursor.description else []
        rows = await cursor.fetchall()

        rows = [list(r) for r in rows]
        truncated = len(rows) > max_rows
        if truncated:
            rows = rows[:max_rows]

        return QueryResult(
            columns=columns,
            rows=_serialize_rows(rows),
            row_count=len(rows),
            truncated=truncated,
        )
    finally:
        await conn.close()


def _serialize_rows(rows: list[list[Any]]) -> list[list[Any]]:
    """Ensure all values are JSON-serializable."""
    serialized = []
    for row in rows:
        serialized_row = []
        for val in row:
            if val is None:
                serialized_row.append(None)
            elif isinstance(val, (int, float, str, bool)):
                serialized_row.append(val)
            elif hasattr(val, "isoformat"):
                serialized_row.append(val.isoformat())
            elif isinstance(val, bytes):
                serialized_row.append(val.hex())
            else:
                serialized_row.append(str(val))
        serialized.append(serialized_row)
    return serialized
