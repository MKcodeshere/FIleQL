"""Connection API routes -- database connection management."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fileql.core.security import session_manager
from fileql.core.logging import get_logger
from fileql.models.connection import (
    ConnectionConfig,
    ConnectionCreateRequest,
    ConnectionCreateResponse,
    ConnectionTestRequest,
    ConnectionTestResponse,
    SchemaInfo,
)

router = APIRouter(prefix="/api/v1/connections", tags=["connections"])

logger = get_logger("fileql.connections")


@router.post("/test", response_model=ConnectionTestResponse)
async def test_connection(req: ConnectionTestRequest) -> ConnectionTestResponse:
    """Test a database connection without creating a session."""
    try:
        table_count = await _get_table_count(req.config)
        return ConnectionTestResponse(
            success=True,
            message=f"Connected successfully. Found {table_count} tables.",
            table_count=table_count,
            dialect=req.config.dialect.value,
        )
    except Exception as e:
        return ConnectionTestResponse(
            success=False,
            message=f"Connection failed: {str(e)}",
            dialect=req.config.dialect.value,
        )


@router.post("/create", response_model=ConnectionCreateResponse)
async def create_connection(req: ConnectionCreateRequest) -> ConnectionCreateResponse:
    """Create a session-scoped database connection.

    Credentials are held in memory only, never persisted.
    """
    # Create session generally, but try to reuse if requested
    session = None
    if req.session_id:
        session = session_manager.get_session(req.session_id)
    
    if not session:
        session = session_manager.create_session()
        
    session.db_credentials = req.config.model_dump()
    session.db_dialect = req.config.dialect.value

    # Snowflake: establish live session once and reuse it until logout.
    # IMPORTANT: do NOT "test" first, because MFA passcodes are one-time.
    if session.db_dialect == "snowflake":
        try:
            from fileql.services.snowflake_client import connect_snowflake

            creds_local = session.db_credentials or {}

            # Create the live connection in the main thread; Snowflake connections
            # are not reliably usable across threads.
            session.db_client = connect_snowflake(creds_local)

            # After successful MFA login, do not reuse passcode.
            if session.db_credentials and session.db_credentials.get("passcode"):
                session.db_credentials["passcode"] = ""

            cur = session.db_client.cursor()
            # If a database wasn't provided, information_schema.tables may not be resolvable.
            if creds_local.get("database"):
                cur.execute(
                    "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema != 'INFORMATION_SCHEMA'"
                )
                row = cur.fetchone()
                table_count = int(row[0]) if row else 0
            else:
                cur.execute("SELECT 1")
                cur.fetchone()
                table_count = 0

            logger.info(
                "snowflake.session_connected session_id=%s tables=%s",
                session.session_id,
                table_count,
            )
        except Exception as e:
            logger.exception("snowflake.create_failed session_id=%s", session.session_id)
            session_manager.destroy_session(session.session_id)
            raise HTTPException(status_code=400, detail=f"Connection failed: {str(e)}")
    else:
        # Non-snowflake: safe to test first
        try:
            table_count = await _get_table_count(req.config)
        except Exception as e:
            session_manager.destroy_session(session.session_id)
            raise HTTPException(status_code=400, detail=f"Connection failed: {str(e)}")

    return ConnectionCreateResponse(
        session_id=session.session_id,
        dialect=req.config.dialect.value,
        display_name=req.config.get_display_name(),
        table_count=table_count,
    )


@router.delete("/{session_id}")
async def destroy_connection(session_id: str) -> dict:
    """Destroy a session and wipe all credentials from memory."""
    session_manager.destroy_session(session_id)
    return {"success": True, "message": "Connection destroyed and credentials wiped"}


@router.get("/{session_id}/schemas", response_model=list[SchemaInfo])
async def list_schemas(session_id: str) -> list[SchemaInfo]:
    """List schemas and tables for profiling selection."""
    session = session_manager.get_session(session_id)
    if not session or not session.db_credentials:
        raise HTTPException(status_code=404, detail="No active connection for this session")

    try:
        # Snowflake: reuse live connection to avoid repeated MFA.
        if (session.db_dialect or "") == "snowflake":
            if session.db_client is None:
                # Do not attempt to reconnect without a fresh passcode.
                raise HTTPException(
                    status_code=400,
                    detail="Snowflake session connection is not available (server restarted or session expired). Please reconnect and enter a fresh MFA passcode.",
                )

            # Use the connection in the main thread (avoid cross-thread Snowflake usage)
            with session.db_client_lock:
                schemas: dict[str, list[str]] = {}
                cur = session.db_client.cursor()
                cur.execute(
                    "SELECT table_schema, table_name FROM information_schema.tables WHERE table_schema != 'INFORMATION_SCHEMA' ORDER BY table_schema, table_name"
                )
                for schema_name, table_name in cur.fetchall():
                    schemas.setdefault(str(schema_name), []).append(str(table_name))
                return [
                    SchemaInfo(schema_name=n, tables=t, table_count=len(t))
                    for n, t in schemas.items()
                ]

        return await _get_schemas(session.db_credentials, session.db_dialect or "postgres")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("list_schemas_failed session_id=%s error=%s", session_id, str(e))
        raise HTTPException(status_code=500, detail=f"Failed to list schemas: {str(e)}")


# ─── Internal helpers ────────────────────────────────────────────────────────


async def _get_table_count(config: ConnectionConfig) -> int:
    """Quick connection test: count tables."""
    dialect = config.dialect.value

    if dialect == "postgres":
        import asyncpg
        conn = await asyncpg.connect(
            host=config.host,
            port=config.port,
            database=(config.database or "postgres"),
            user=config.username, password=config.password, timeout=10,
        )
        try:
            row = await conn.fetchrow(
                "SELECT COUNT(*) as cnt FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"
            )
            return row["cnt"] if row else 0
        finally:
            await conn.close()

    elif dialect == "mysql":
        import aiomysql
        conn = await aiomysql.connect(
            host=config.host,
            port=config.port,
            db=(config.database or None),
            user=config.username,
            password=config.password,
            connect_timeout=10,
        )
        try:
            async with conn.cursor() as cur:
                if config.database:
                    await cur.execute(
                        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = %s",
                        (config.database,),
                    )
                else:
                    await cur.execute(
                        """SELECT COUNT(*) FROM information_schema.tables
                           WHERE table_schema NOT IN ('information_schema','mysql','performance_schema','sys')"""
                    )
                row = await cur.fetchone()
                return row[0] if row else 0
        finally:
            conn.close()

    elif dialect == "snowflake":
        import asyncio
        from fileql.services.snowflake_client import connect_snowflake
        def _count():
            sconn = connect_snowflake(config.model_dump())
            try:
                cur = sconn.cursor()
                cur.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema != 'INFORMATION_SCHEMA'")
                row = cur.fetchone()
                return row[0] if row else 0
            finally:
                sconn.close()
        return await asyncio.to_thread(_count)

    elif dialect == "sqlserver":
        import aioodbc
        dsn = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={config.host},{config.port};"
            f"DATABASE={config.database or 'master'};"
            f"UID={config.username};PWD={config.password};"
        )
        conn = await aioodbc.connect(dsn=dsn, timeout=10)
        try:
            cur = await conn.cursor()
            await cur.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_type = 'BASE TABLE'")
            row = await cur.fetchone()
            return row[0] if row else 0
        finally:
            await conn.close()

    return 0


async def _get_schemas(creds: dict, dialect: str) -> list[SchemaInfo]:
    """List all schemas and their tables."""
    schemas: dict[str, list[str]] = {}

    if dialect == "postgres":
        import asyncpg
        conn = await asyncpg.connect(
            host=creds.get("host", "localhost"),
            port=creds.get("port", 5432),
            database=creds.get("database", "postgres") or "postgres",
            user=creds["username"], password=creds["password"], timeout=10,
        )
        try:
            rows = await conn.fetch(
                """SELECT table_schema, table_name FROM information_schema.tables
                   WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                   ORDER BY table_schema, table_name"""
            )
            for r in rows:
                schemas.setdefault(r["table_schema"], []).append(r["table_name"])
        finally:
            await conn.close()

    elif dialect == "snowflake":
        # If we got here, we don't have a live session connection.
        # Fallback to a one-off connection.
        import asyncio
        from fileql.services.snowflake_client import connect_snowflake

        def _list():
            sconn = connect_snowflake(creds)
            try:
                cur = sconn.cursor()
                cur.execute(
                    "SELECT table_schema, table_name FROM information_schema.tables WHERE table_schema != 'INFORMATION_SCHEMA' ORDER BY table_schema, table_name"
                )
                for schema_name, table_name in cur.fetchall():
                    schemas.setdefault(str(schema_name), []).append(str(table_name))
            finally:
                sconn.close()

        await asyncio.to_thread(_list)

    elif dialect == "mysql":
        import aiomysql

        conn = await aiomysql.connect(
            host=creds.get("host", "localhost"),
            port=creds.get("port", 3306),
            db=(creds.get("database") or None),
            user=creds.get("username", ""),
            password=creds.get("password", ""),
            connect_timeout=10,
        )
        try:
            async with conn.cursor() as cur:
                if creds.get("database"):
                    await cur.execute(
                        """SELECT table_schema, table_name FROM information_schema.tables
                           WHERE table_schema = %s AND table_type='BASE TABLE'
                           ORDER BY table_schema, table_name""",
                        (creds.get("database"),),
                    )
                else:
                    await cur.execute(
                        """SELECT table_schema, table_name FROM information_schema.tables
                           WHERE table_schema NOT IN ('information_schema','mysql','performance_schema','sys')
                             AND table_type='BASE TABLE'
                           ORDER BY table_schema, table_name"""
                    )
                rows = await cur.fetchall()
                for schema_name, table_name in rows:
                    schemas.setdefault(str(schema_name), []).append(str(table_name))
        finally:
            conn.close()

    elif dialect == "sqlserver":
        import aioodbc

        dsn = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={creds.get('host', 'localhost')},{creds.get('port', 1433)};"
            f"DATABASE={creds.get('database', 'master') or 'master'};"
            f"UID={creds.get('username', '')};PWD={creds.get('password', '')};"
        )
        conn = await aioodbc.connect(dsn=dsn, timeout=10)
        try:
            cur = await conn.cursor()
            await cur.execute(
                """SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES
                   WHERE TABLE_TYPE='BASE TABLE'
                   ORDER BY TABLE_SCHEMA, TABLE_NAME"""
            )
            rows = await cur.fetchall()
            for schema_name, table_name in rows:
                schemas.setdefault(str(schema_name), []).append(str(table_name))
        finally:
            await conn.close()

    # Similar for other dialects (abbreviated for now -- same pattern)

    return [
        SchemaInfo(schema_name=name, tables=tables, table_count=len(tables))
        for name, tables in schemas.items()
    ]
class ListDatabasesResponse(BaseModel):
    dialect: str
    databases: list[str]


class UseDatabaseRequest(BaseModel):
    database: str


@router.get("/{session_id}/databases", response_model=ListDatabasesResponse)
async def list_databases(session_id: str) -> ListDatabasesResponse:
    """List available databases for the connected session.

    This is intended for multi-database UX: connect once, pick a database.
    """
    session = session_manager.get_session(session_id)
    if not session or not session.db_credentials:
        raise HTTPException(status_code=404, detail="No active connection for this session")

    dialect = session.db_dialect or "postgres"

    try:
        if dialect == "snowflake":
            if session.db_client is None:
                raise HTTPException(
                    status_code=400,
                    detail="Snowflake session connection is not available. Reconnect with a fresh MFA passcode.",
                )
            with session.db_client_lock:
                cur = session.db_client.cursor()
                cur.execute("SHOW DATABASES")
                rows = cur.fetchall()
                # Find the "name" column index if present
                name_idx = 1
                try:
                    if cur.description:
                        cols = [d[0].lower() for d in cur.description]
                        if "name" in cols:
                            name_idx = cols.index("name")
                except Exception:
                    name_idx = 1

                dbs: list[str] = []
                for r in rows:
                    if len(r) > name_idx:
                        dbs.append(str(r[name_idx]))
                dbs = sorted(set(dbs))
                return ListDatabasesResponse(dialect=dialect, databases=dbs)

        if dialect == "postgres":
            import asyncpg

            creds = session.db_credentials
            conn = await asyncpg.connect(
                host=creds.get("host", "localhost"),
                port=creds.get("port", 5432),
                database=creds.get("database", "postgres") or "postgres",
                user=creds.get("username", ""),
                password=creds.get("password", ""),
                timeout=10,
            )
            try:
                rows = await conn.fetch(
                    "SELECT datname FROM pg_database WHERE datistemplate = false ORDER BY datname"
                )
                return ListDatabasesResponse(
                    dialect=dialect, databases=[str(r["datname"]) for r in rows]
                )
            finally:
                await conn.close()

        if dialect == "mysql":
            import aiomysql

            creds = session.db_credentials
            conn = await aiomysql.connect(
                host=creds.get("host", "localhost"),
                port=creds.get("port", 3306),
                user=creds.get("username", ""),
                password=creds.get("password", ""),
                connect_timeout=10,
            )
            try:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT schema_name FROM information_schema.schemata ORDER BY schema_name"
                    )
                    rows = await cur.fetchall()
                    return ListDatabasesResponse(
                        dialect=dialect, databases=[str(r[0]) for r in rows]
                    )
            finally:
                conn.close()

        if dialect == "sqlserver":
            import aioodbc

            creds = session.db_credentials
            dsn = (
                f"DRIVER={{ODBC Driver 17 for SQL Server}};"
                f"SERVER={creds.get('host', 'localhost')},{creds.get('port', 1433)};"
                f"DATABASE={creds.get('database', 'master') or 'master'};"
                f"UID={creds.get('username', '')};PWD={creds.get('password', '')};"
            )
            conn = await aioodbc.connect(dsn=dsn, timeout=10)
            try:
                cur = await conn.cursor()
                await cur.execute("SELECT name FROM sys.databases ORDER BY name")
                rows = await cur.fetchall()
                return ListDatabasesResponse(
                    dialect=dialect, databases=[str(r[0]) for r in rows]
                )
            finally:
                await conn.close()

        return ListDatabasesResponse(dialect=dialect, databases=[])
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("list_databases_failed session_id=%s error=%s", session_id, str(e))
        raise HTTPException(status_code=500, detail=f"Failed to list databases: {str(e)}")


@router.post("/{session_id}/use-database")
async def use_database(session_id: str, req: UseDatabaseRequest) -> dict:
    """Switch the active database for a session.

    Snowflake supports USE DATABASE. Postgres/MySQL require a new connection.
    """
    session = session_manager.get_session(session_id)
    if not session or not session.db_credentials:
        raise HTTPException(status_code=404, detail="No active connection for this session")

    dialect = session.db_dialect or "postgres"

    db = (req.database or "").strip()
    if not db:
        raise HTTPException(status_code=422, detail="Database is required")

    # Snowflake: switch database on the live session
    if dialect == "snowflake":
        if session.db_client is None:
            raise HTTPException(
                status_code=400,
                detail="Snowflake session connection is not available. Reconnect with a fresh MFA passcode.",
            )
        with session.db_client_lock:
            cur = session.db_client.cursor()
            cur.execute(f"USE DATABASE {db}")
        session.db_credentials["database"] = db
        return {"success": True, "database": db}

    # Postgres/MySQL/SQL Server: store selected database for subsequent operations.
    session.db_credentials["database"] = db
    return {"success": True, "database": db}
