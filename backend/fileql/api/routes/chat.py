"""Chat API routes -- the main query pipeline endpoint."""

import time

from fastapi import APIRouter, HTTPException

from fileql.core.logging import get_logger

from fileql.core.exceptions import (
    LLMError,
    LLMNotConfiguredError,
    QueryExecutionError,
    SQLValidationError,
)
from fileql.core.security import session_manager
from fileql.models.chat import (
    EditAndExecuteRequest,
    ExecuteRequest,
    QueryRequest,
    QueryResponse,
    QueryResult,
    GeneratedSQL,
)
from fileql.services.query_executor import execute_query
from fileql.services.sql_generator import SQLGenerator
from fileql.services.sql_validator import validate_sql
from fileql.storage.metadata_store import metadata_store
from fileql.services.snowflake_sql import qualify_tables_with_schema, normalize_snowflake_identifiers

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

_generator = SQLGenerator(metadata_store)

logger = get_logger("fileql.chat")


@router.post("/query", response_model=QueryResponse)
async def submit_query(req: QueryRequest) -> QueryResponse:
    """Submit a natural language query. Returns generated SQL and optionally results.

    This is the main endpoint -- the full pipeline:
    1. Context assembly via FTS5 (<300ms)
    2. SQL generation via LLM (2-8s)
    3. SQL validation (< 50ms)
    4. Optional execution (1-5s)
    """
    t_start = time.perf_counter()

    logger.info(
        "chat.start session_id=%s execute=%s question_len=%s metadata_id=%s",
        (req.session_id or ""),
        req.execute,
        len(req.question or ""),
        (req.metadata_id or ""),
    )

    # Resolve LLM + session settings
    session = None
    llm_model = ""
    llm_api_key = ""
    llm_provider = ""
    dialect = "postgres"
    metadata_id = ""

    if req.session_id:
        session = session_manager.get_session(req.session_id)
        if session:
            llm_provider = session.llm_provider or ""
            llm_model = session.llm_model or ""
            llm_api_key = session.llm_api_key or ""
            dialect = session.db_dialect or "postgres"
            metadata_id = session.active_metadata_id or ""

    # Allow override from settings if session doesn't have LLM config
    if not llm_model or not llm_api_key:
        from fileql.core.config import settings
        llm_provider = llm_provider or settings.default_llm_provider
        llm_model = llm_model or settings.default_llm_model
        llm_api_key = llm_api_key or settings.default_llm_api_key

    # Normalize litellm model format: "provider/model" if provider is known
    effective_model = llm_model
    if llm_provider and "/" not in llm_model:
        effective_model = f"{llm_provider}/{llm_model}"

    if req.metadata_id:
        metadata_id = req.metadata_id

    if not metadata_id:
        # Try to find the most recent metadata set
        sets = metadata_store.list_metadata_sets()
        if sets:
            metadata_id = sets[0]["id"]

    if not metadata_id:
        raise HTTPException(
            status_code=400,
            detail="No metadata loaded. Upload metadata files or connect to a database first.",
        )

    if not llm_model or not llm_api_key:
        raise HTTPException(
            status_code=400,
            detail="No LLM configured. Go to Settings to add your API key and model.",
        )

    # If we don't have an active DB session, at least use metadata dialect for SQL generation.
    meta = metadata_store.get_metadata(metadata_id)
    if session is None and meta is not None:
        dialect = meta.dialect.value

    table_count = len(meta.tables) if meta else 0
    logger.info(
        "chat.config dialect=%s model=%s metadata_id=%s session_found=%s execute=%s tables_in_metadata=%s",
        dialect,
        effective_model,
        metadata_id,
        bool(session),
        req.execute,
        table_count,
    )
    if table_count == 0:
        logger.warning("chat.empty_metadata metadata_id=%s — no tables stored", metadata_id)

    # If execution requested but no active DB session, fail loudly (don't silently skip execution).
    if req.execute and (session is None or not session.db_credentials):
        return QueryResponse(
            question=req.question,
            generated_sql=GeneratedSQL(sql="", explanation="", tables_used=[], confidence=0.0, dialect=dialect),
            error=(
                "No active database session to execute against. "
                "If you restarted the backend, reconnect to the database (and re-enter MFA for Snowflake)."
            ),
            total_time_ms=round((time.perf_counter() - t_start) * 1000, 2),
            phases={},
        )

    # Generate SQL
    try:
        generated_sql, phases = await _generator.generate(
            metadata_id=metadata_id,
            question=req.question,
            dialect=dialect,
            llm_model=effective_model,
            llm_api_key=llm_api_key,
        )
    except LLMNotConfiguredError as e:
        raise HTTPException(status_code=400, detail=e.message)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=e.message)

    # Snowflake: qualify schema.table when possible (prevents "object does not exist")
    if dialect == "snowflake" and generated_sql.sql.strip():
        meta = metadata_store.get_metadata(metadata_id)
        if meta:
            qualified_sql, qual_warnings = qualify_tables_with_schema(generated_sql.sql, meta.tables)
            normalized_sql, norm_warnings = normalize_snowflake_identifiers(qualified_sql, quote=False, tables=meta.tables)
            generated_sql.sql = normalized_sql
            warnings = (qual_warnings or []) + (norm_warnings or [])
            if warnings:
                logger.info("chat.snowflake_rewrite %s", "; ".join(warnings))

    # PostgreSQL: qualify schema.table and handle case sensitivity
    if dialect == "postgres" and generated_sql.sql.strip():
        import re
        meta = metadata_store.get_metadata(metadata_id)
        if meta:
            sql_fixed = generated_sql.sql
            for table in meta.tables:
                schema = getattr(table, 'schema_name', None) or 'public'
                # Check if table name has uppercase (indicates case-sensitive, needs quotes)
                has_uppercase = any(c.isupper() for c in table.name)
                if has_uppercase:
                    # Case-sensitive table: public."Loans"
                    qualified_name = f'{schema}."{table.name}"'
                else:
                    # Standard lowercase table: public.actor
                    qualified_name = f'{schema}.{table.name}'
                # Replace bare table name with qualified name
                pattern = re.compile(rf'\b{re.escape(table.name)}\b', re.IGNORECASE)
                sql_fixed = pattern.sub(qualified_name, sql_fixed)
            
            if sql_fixed != generated_sql.sql:
                logger.info("chat.postgres_qualify original=%s fixed=%s", generated_sql.sql[:100], sql_fixed[:100])
            generated_sql.sql = sql_fixed

    logger.info(
        "chat.llm_done sql_len=%s confidence=%s tables_used=[%s] phases=%s",
        len(generated_sql.sql or ""),
        generated_sql.confidence,
        ", ".join(generated_sql.tables_used or []),
        {k: phases[k] for k in sorted(phases.keys()) if k.endswith("_ms")},
    )
    if generated_sql.sql:
        logger.info("chat.generated_sql sql=%s", generated_sql.sql[:300])

    # Validate SQL
    if not generated_sql.sql.strip():
        logger.warning("chat.empty_sql model=%s metadata_id=%s", effective_model, metadata_id)
        return QueryResponse(
            question=req.question,
            generated_sql=generated_sql,
            error="LLM returned an empty SQL response. Check model/API key and try again.",
            total_time_ms=round((time.perf_counter() - t_start) * 1000, 2),
            phases=phases,
        )

    validation = validate_sql(
        sql=generated_sql.sql,
        dialect=dialect,
    )
    phases["validation_ms"] = 0  # sub-millisecond

    if not validation.valid:
        logger.warning("chat.sql_invalid errors=%s warnings=%s", validation.errors, validation.warnings)
        return QueryResponse(
            question=req.question,
            generated_sql=generated_sql,
            error="; ".join(validation.errors),
            total_time_ms=round((time.perf_counter() - t_start) * 1000, 2),
            phases=phases,
        )

    # Use modified SQL (with auto-LIMIT etc.)
    if validation.modified_sql:
        generated_sql.sql = validation.modified_sql

    # Execute if requested and DB is connected
    result = None
    if req.execute and session and session.db_credentials:
        # Determine if we need to switch database context
        target_database = None
        if meta and meta.database_name and session.db_credentials.get("database") != meta.database_name:
            logger.info(
                "chat.db_override session_db=%s metadata_db=%s",
                session.db_credentials.get("database"),
                meta.database_name,
            )
            # For Snowflake, we use USE DATABASE instead of changing credentials
            # For other dialects, update the credentials (for new connections)
            if dialect == "snowflake":
                target_database = meta.database_name
            else:
                session.db_credentials["database"] = meta.database_name
        try:
            result = await execute_query(session, generated_sql.sql, target_database=target_database)
            phases["execution_ms"] = result.execution_time_ms
            logger.info(
                "chat.executed rows=%s cols=%s exec_ms=%s",
                result.row_count,
                len(result.columns),
                result.execution_time_ms,
            )
        except QueryExecutionError as e:
            logger.warning(
                "chat.execution_error sql=%s error=%s",
                generated_sql.sql[:200],
                e.message,
            )
            return QueryResponse(
                question=req.question,
                generated_sql=generated_sql,
                error=f"Execution error: {e.message}",
                total_time_ms=round((time.perf_counter() - t_start) * 1000, 2),
                phases=phases,
            )

    total_time = round((time.perf_counter() - t_start) * 1000, 2)

    return QueryResponse(
        question=req.question,
        generated_sql=generated_sql,
        result=result,
        total_time_ms=total_time,
        phases=phases,
    )


@router.post("/execute", response_model=QueryResult)
async def execute_sql(req: ExecuteRequest) -> QueryResult:
    """Execute a specific SQL statement against the connected database."""
    session = session_manager.get_session(req.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not session.db_credentials:
        raise HTTPException(status_code=400, detail="No database connected in this session")

    # Validate first
    validation = validate_sql(sql=req.sql, dialect=session.db_dialect or "postgres")
    if not validation.valid:
        raise HTTPException(status_code=422, detail="; ".join(validation.errors))

    sql = validation.modified_sql or req.sql

    try:
        return await execute_query(session, sql)
    except QueryExecutionError as e:
        raise HTTPException(status_code=400, detail=e.message)


@router.post("/edit-and-execute", response_model=QueryResult)
async def edit_and_execute(req: EditAndExecuteRequest) -> QueryResult:
    """Execute user-modified SQL."""
    session = session_manager.get_session(req.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not session.db_credentials:
        raise HTTPException(status_code=400, detail="No database connected in this session")

    validation = validate_sql(sql=req.modified_sql, dialect=session.db_dialect or "postgres")
    if not validation.valid:
        raise HTTPException(status_code=422, detail="; ".join(validation.errors))

    sql = validation.modified_sql or req.modified_sql

    try:
        return await execute_query(session, sql)
    except QueryExecutionError as e:
        raise HTTPException(status_code=400, detail=e.message)
