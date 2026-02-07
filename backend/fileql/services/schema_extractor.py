"""Schema extractor -- connects to a live database and extracts full metadata.

Produces a DatabaseMetadata object with:
- All tables, columns, types, PKs, FKs, indexes
- Optional value profiling (distinct count, top-N values, null%, min/max)
- Semantic type detection
- Relationship discovery from column naming patterns

This is the core of the "Connect DB -> Generate Metadata" flow.
"""

import asyncio
import re
import time
from typing import Any, Callable

from fileql.models.metadata import (
    ColumnDetail,
    DatabaseMetadata,
    Dialect,
    ForeignKey,
    GlossaryEntry,
    IndexInfo,
    JsonPathInfo,
    SemanticType,
    TableDetail,
    TableSummary,
    ValueProfile,
)
from fileql.models.profiler import ProfilingLevel


# ─── Progress callback type ──────────────────────────────────────────────────

ProgressCallback = Callable[[dict], None] | None


# ─── Main entry point ────────────────────────────────────────────────────────


async def extract_schema(
    credentials: dict[str, Any],
    dialect: str,
    profiling_level: str = "basic",
    max_sample_values: int = 20,
    sample_rows: int = 10000,
    include_schemas: list[str] | None = None,
    include_tables: list[str] | None = None,
    exclude_tables: str = "",
    exclude_columns: str = "",
    snowflake_conn: Any | None = None,
    progress_cb: ProgressCallback = None,
) -> DatabaseMetadata:
    """Extract full schema metadata from a live database connection.

    This is the offline metadata generation pipeline:
    1. Introspect tables + columns via INFORMATION_SCHEMA
    2. Extract PKs, FKs, indexes
    3. Optionally profile values (distinct count, top-N, null%, semantic type)
    4. Discover implicit relationships from column names
    """
    if dialect == "postgres":
        return await _extract_postgres(
            credentials, profiling_level, max_sample_values,
            sample_rows, include_schemas, include_tables, exclude_tables, exclude_columns, progress_cb,
        )
    elif dialect == "mysql":
        return await _extract_mysql(
            credentials, profiling_level, max_sample_values,
            sample_rows, include_schemas, include_tables, exclude_tables, exclude_columns, progress_cb,
        )
    elif dialect == "snowflake":
        return await _extract_snowflake(
            credentials,
            profiling_level,
            include_schemas,
            include_tables,
            exclude_tables,
            exclude_columns,
            snowflake_conn,
            progress_cb,
        )
    else:
        # Fallback: generic INFORMATION_SCHEMA extraction for sqlserver/snowflake
        return await _extract_generic(
            credentials, dialect, profiling_level, max_sample_values,
            sample_rows, include_schemas, include_tables, exclude_tables, exclude_columns, progress_cb,
        )


# ─── Snowflake Extractor (schema-only) ─────────────────────────────────────


async def _extract_snowflake(
    creds: dict,
    profiling_level: str,
    include_schemas: list[str] | None,
    include_tables: list[str] | None,
    exclude_tables: str,
    exclude_columns: str,
    existing_conn: Any | None,
    progress_cb: ProgressCallback,
) -> DatabaseMetadata:
    """Extract Snowflake schema. Value profiling is intentionally disabled for now.

    Reason: per-column profiling in Snowflake can be expensive and should be
    implemented with warehouse-aware sampling and cost controls.
    """
    import snowflake.connector
    from cryptography.hazmat.primitives import serialization

    selected_tables = {t.lower() for t in (include_tables or [])}
    exclude_re = re.compile(exclude_tables, re.IGNORECASE) if exclude_tables else None
    exclude_col_re = re.compile(exclude_columns, re.IGNORECASE) if exclude_columns else None

    def _connect_oneoff():
        connect_kwargs = {
            "account": creds.get("account", ""),
            "user": creds.get("username", ""),
            "database": creds.get("database", ""),
            "warehouse": creds.get("warehouse", ""),
            "role": creds.get("role", ""),
            "schema": creds.get("schema_name", "") or None,
            "login_timeout": 30,
        }
        if creds.get("private_key_pem"):
            pkey = serialization.load_pem_private_key(
                creds.get("private_key_pem", "").encode("utf-8"),
                password=(
                    creds.get("private_key_passphrase", "").encode("utf-8")
                    if creds.get("private_key_passphrase")
                    else None
                ),
            )
            connect_kwargs["private_key"] = pkey.private_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
        else:
            connect_kwargs["password"] = creds.get("password", "")
            if creds.get("passcode"):
                connect_kwargs["authenticator"] = "USERNAME_PASSWORD_MFA"
                connect_kwargs["passcode"] = creds.get("passcode")
        return snowflake.connector.connect(**connect_kwargs)

    def _run_sync(conn) -> DatabaseMetadata:
        meta = DatabaseMetadata(
            database_name=creds.get("database", ""),
            dialect=Dialect.SNOWFLAKE,
            format_source="yaml",
            generated_by="profiler",
            profiling_level=profiling_level,
        )

        cur = conn.cursor()

        if include_schemas:
            in_list = ",".join([f"'{s.replace("'", "''")}'" for s in include_schemas])
            schema_filter = f"AND table_schema IN ({in_list})"
        else:
            schema_filter = "AND table_schema != 'INFORMATION_SCHEMA'"

        cur.execute(
            f"SELECT table_schema, table_name FROM information_schema.tables WHERE table_type='BASE TABLE' {schema_filter} ORDER BY table_schema, table_name"
        )
        rows = cur.fetchall()

        tables_raw: list[tuple[str, str]] = []
        for schema_name, table_name in rows:
            tname = str(table_name)
            if exclude_re and exclude_re.search(tname):
                continue
            if selected_tables and tname.lower() not in selected_tables:
                continue
            tables_raw.append((str(schema_name), tname))

        total = len(tables_raw)
        _emit(progress_cb, {"status": "running", "total_tables": total, "completed_tables": 0, "phase": "schema"})

        for i, (schema_name, table_name) in enumerate(tables_raw):
            _emit(progress_cb, {"status": "running", "total_tables": total, "completed_tables": i, "current_table": table_name, "phase": "schema"})

            s_safe = schema_name.replace("'", "''")
            t_safe = table_name.replace("'", "''")
            cur.execute(
                f"SELECT column_name, data_type, is_nullable "
                f"FROM information_schema.columns "
                f"WHERE table_schema='{s_safe}' AND table_name='{t_safe}' "
                f"ORDER BY ordinal_position"
            )
            col_rows = cur.fetchall()

            cols: list[ColumnDetail] = []
            for col_name, data_type, is_nullable in col_rows:
                cname = str(col_name)
                if exclude_col_re and exclude_col_re.search(cname):
                    continue
                cols.append(
                    ColumnDetail(
                        name=cname,
                        data_type=str(data_type),
                        nullable=str(is_nullable).upper() == "YES",
                        description="",
                        is_primary_key=False,
                        semantic_type=SemanticType.UNKNOWN,
                        value_profile=None,
                    )
                )

                if profiling_level in ("basic", "full"):
                    # Basic profiling: get samples
                    vp = _profile_snowflake_column(cur, schema_name, table_name, cname, str(data_type), 5)
                    cols[-1].value_profile = vp

            table = TableDetail(
                name=table_name,
                schema_name=schema_name,
                description="",
                columns=cols,
                primary_key=[],
                foreign_keys=[],
                indexes=[],
            )
            meta.tables.append(table)
            meta.tables_summary.append(
                TableSummary(
                    name=table.name,
                    schema_name=table.schema_name,
                    description=table.description,
                    domain="",
                    column_count=len(table.columns),
                )
            )

        _emit(progress_cb, {"status": "completed", "total_tables": total, "completed_tables": total, "phase": "done"})
        return meta

    if existing_conn is not None:
        # Reuse existing MFA session connection in current thread.
        return _run_sync(existing_conn)

    conn = await asyncio.to_thread(_connect_oneoff)
    try:
        return await asyncio.to_thread(_run_sync, conn)
    finally:
        conn.close()


def _profile_snowflake_column(
    cur: Any, schema: str, table: str, col: str, dtype: str, sample_size: int
) -> ValueProfile | None:
    try:
        # Simple sampling for Snowflake
        # Use quotes to match casing from metadata
        q_schema = f'"{schema}"'
        q_table = f'"{table}"'
        q_col = f'"{col}"'
        
        fqn = f"{q_schema}.{q_table}"
        
        # Get samples
        # Try DISTINCT to avoid duplicates, LIMIT to sample_size
        sql = f'SELECT DISTINCT {q_col} FROM {fqn} WHERE {q_col} IS NOT NULL LIMIT {sample_size}'
        cur.execute(sql)
        rows = cur.fetchall()
        samples = [str(r[0]) for r in rows]
        
        return ValueProfile(
            distinct_count=None,
            null_percentage=None,
            min_value=None,
            max_value=None,
            top_values=[{"value": s, "frequency": 1} for s in samples],
            sample_values=samples,
            pattern=None,
        )
    except Exception:
        return None


# ─── PostgreSQL Extractor ────────────────────────────────────────────────────


async def _extract_postgres(
    creds: dict, profiling_level: str, max_sample_values: int,
    sample_rows: int, include_schemas: list[str] | None,
    include_tables: list[str] | None,
    exclude_tables: str, exclude_columns: str,
    progress_cb: ProgressCallback,
) -> DatabaseMetadata:
    import asyncpg

    conn = await asyncpg.connect(
        host=creds.get("host", "localhost"),
        port=creds.get("port", 5432),
        database=creds.get("database", ""),
        user=creds.get("username", ""),
        password=creds.get("password", ""),
        timeout=30,
    )

    try:
        meta = DatabaseMetadata(
            database_name=creds.get("database", ""),
            dialect=Dialect.POSTGRES,
            format_source="yaml",
            generated_by="profiler",
            profiling_level=profiling_level,
        )

        # 1. Get all tables
        schema_filter = ""
        params: list[Any] = []
        if include_schemas:
            placeholders = ", ".join(f"${i+1}" for i in range(len(include_schemas)))
            schema_filter = f"AND table_schema IN ({placeholders})"
            params = list(include_schemas)
        else:
            schema_filter = "AND table_schema NOT IN ('pg_catalog', 'information_schema')"

        tables_query = f"""
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_type = 'BASE TABLE' {schema_filter}
            ORDER BY table_schema, table_name
        """
        table_rows = await conn.fetch(tables_query, *params)

        # Filter by exclude pattern
        exclude_re = re.compile(exclude_tables, re.IGNORECASE) if exclude_tables else None
        selected_tables = {t.lower() for t in (include_tables or [])}
        table_list = [
            (r["table_schema"], r["table_name"])
            for r in table_rows
            if (not exclude_re or not exclude_re.search(r["table_name"]))
            and (not selected_tables or r["table_name"].lower() in selected_tables)
        ]

        total = len(table_list)
        _emit(progress_cb, {"status": "running", "total_tables": total, "completed_tables": 0, "phase": "schema"})

        # 2. For each table: get columns, PKs, FKs, indexes
        for idx, (schema_name, table_name) in enumerate(table_list):
            _emit(progress_cb, {
                "status": "running", "total_tables": total,
                "completed_tables": idx, "current_table": table_name,
                "phase": "profiling" if profiling_level != "none" else "schema",
            })

            table = await _extract_pg_table(
                conn, schema_name, table_name, profiling_level,
                max_sample_values, sample_rows, exclude_columns,
            )
            meta.tables.append(table)
            meta.tables_summary.append(TableSummary(
                name=table.name, schema_name=table.schema_name,
                description=table.description, domain="",
                column_count=len(table.columns),
            ))

        # 3. Discover implicit FKs from column naming
        _discover_relationships(meta)

        _emit(progress_cb, {
            "status": "completed", "total_tables": total,
            "completed_tables": total, "phase": "done",
        })

        return meta
    finally:
        await conn.close()


async def _extract_pg_table(
    conn: Any, schema_name: str, table_name: str,
    profiling_level: str, max_sample_values: int,
    sample_rows: int, exclude_columns: str,
) -> TableDetail:
    """Extract a single PostgreSQL table with columns, PKs, FKs, and optional value profiles."""

    exclude_col_re = re.compile(exclude_columns, re.IGNORECASE) if exclude_columns else None

    # Columns
    col_rows = await conn.fetch("""
        SELECT column_name, data_type, is_nullable, column_default,
               character_maximum_length, numeric_precision
        FROM information_schema.columns
        WHERE table_schema = $1 AND table_name = $2
        ORDER BY ordinal_position
    """, schema_name, table_name)

    # Primary keys
    pk_rows = await conn.fetch("""
        SELECT kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
            AND tc.table_schema = kcu.table_schema
        WHERE tc.table_schema = $1 AND tc.table_name = $2
            AND tc.constraint_type = 'PRIMARY KEY'
    """, schema_name, table_name)
    pk_cols = {r["column_name"] for r in pk_rows}

    # Foreign keys
    fk_rows = await conn.fetch("""
        SELECT kcu.column_name, ccu.table_name AS foreign_table,
               ccu.column_name AS foreign_column
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
            ON tc.constraint_name = kcu.constraint_name
            AND tc.table_schema = kcu.table_schema
        JOIN information_schema.constraint_column_usage ccu
            ON ccu.constraint_name = tc.constraint_name
        WHERE tc.table_schema = $1 AND tc.table_name = $2
            AND tc.constraint_type = 'FOREIGN KEY'
    """, schema_name, table_name)

    foreign_keys = [
        ForeignKey(
            from_column=r["column_name"],
            to_table=r["foreign_table"],
            to_column=r["foreign_column"],
            is_suggested=False,
        )
        for r in fk_rows
    ]

    # Row count estimate (fast, from pg_stat)
    row_count_row = await conn.fetchrow("""
        SELECT reltuples::bigint AS estimate
        FROM pg_class
        WHERE relname = $1
    """, table_name)
    row_count = int(row_count_row["estimate"]) if row_count_row and row_count_row["estimate"] >= 0 else None

    # Build columns with optional value profiling
    columns: list[ColumnDetail] = []
    for cr in col_rows:
        col_name = cr["column_name"]
        if exclude_col_re and exclude_col_re.search(col_name):
            continue

        # Build data type string
        dtype = cr["data_type"].upper()
        if cr["character_maximum_length"]:
            dtype = f"{dtype}({cr['character_maximum_length']})"
        elif cr["numeric_precision"] and dtype in ("NUMERIC", "DECIMAL"):
            dtype = f"{dtype}({cr['numeric_precision']})"

        is_pk = col_name in pk_cols

        # Value profiling
        value_profile = None
        if profiling_level in ("basic", "full"):
            value_profile = await _profile_pg_column(
                conn, schema_name, table_name, col_name, dtype,
                max_sample_values, sample_rows, profiling_level,
            )

        # Semantic type detection
        sem_type = SemanticType.UNKNOWN
        if is_pk:
            sem_type = SemanticType.NUMERIC_ID
        elif value_profile:
            sem_type = _detect_semantic_type(col_name, dtype, value_profile)

        # JSON path extraction for JSON/JSONB columns
        json_paths = []
        json_types = {"json", "jsonb"}
        if cr["data_type"].lower() in json_types and profiling_level in ("basic", "full"):
            try:
                qualified = f'"{schema_name}"."{table_name}"'
                col_quoted = f'"{col_name}"'
                json_samples = await conn.fetch(f"""
                    SELECT {col_quoted}::text AS val
                    FROM {qualified}
                    WHERE {col_quoted} IS NOT NULL
                    LIMIT 5
                """)
                sample_json_values = [r["val"] for r in json_samples if r["val"]]
                if sample_json_values:
                    json_paths = extract_json_paths_from_samples(sample_json_values)
            except Exception:
                pass

        col = ColumnDetail(
            name=col_name,
            data_type=dtype,
            nullable=cr["is_nullable"] == "YES",
            default_value=cr["column_default"],
            description="",
            is_primary_key=is_pk,
            semantic_type=sem_type,
            value_profile=value_profile,
            json_paths=json_paths,
        )
        columns.append(col)

    return TableDetail(
        name=table_name,
        schema_name=schema_name,
        columns=columns,
        primary_key=list(pk_cols),
        foreign_keys=foreign_keys,
        row_count=row_count,
    )


async def _profile_pg_column(
    conn: Any, schema: str, table: str, column: str, dtype: str,
    max_sample_values: int, sample_rows: int, level: str,
) -> ValueProfile:
    """Profile a single PostgreSQL column: distinct count, null%, top-N values, min/max.
    
    Smart sampling by data type:
    - Numeric types: store min, max, avg + 5 samples (no top_values)
    - Date/Time types: store min, max + 5 samples (no top_values)  
    - Dimension types (text, json, etc.): store top_values for LLM context
    """
    qualified = f'"{schema}"."{table}"'
    col_quoted = f'"{column}"'
    
    # Classify data type
    dtype_upper = dtype.upper()
    NUMERIC_TYPES = {'INTEGER', 'INT', 'SMALLINT', 'BIGINT', 'DECIMAL', 'NUMERIC', 
                     'REAL', 'DOUBLE PRECISION', 'FLOAT', 'FLOAT4', 'FLOAT8', 
                     'SERIAL', 'BIGSERIAL', 'SMALLSERIAL', 'MONEY'}
    DATE_TYPES = {'DATE', 'TIME', 'TIMESTAMP', 'TIMESTAMPTZ', 'TIMESTAMP WITH TIME ZONE',
                  'TIMESTAMP WITHOUT TIME ZONE', 'INTERVAL', 'TIMETZ'}
    # Dimension types include text, json, and semi-structured
    DIMENSION_TYPES = {'CHARACTER VARYING', 'VARCHAR', 'TEXT', 'CHAR', 'CHARACTER',
                       'JSON', 'JSONB', 'XML', 'UUID', 'BYTEA', 'BOOLEAN', 'BOOL',
                       'ARRAY', 'HSTORE', 'CIDR', 'INET', 'MACADDR'}
    
    is_numeric = any(nt in dtype_upper for nt in NUMERIC_TYPES)
    is_date = any(dt in dtype_upper for dt in DATE_TYPES)
    is_dimension = any(dt in dtype_upper for dt in DIMENSION_TYPES) or (not is_numeric and not is_date)

    try:
        # Basic stats: distinct count, null%, min, max
        stats_row = await conn.fetchrow(f"""
            SELECT
                COUNT(DISTINCT {col_quoted}) AS distinct_count,
                ROUND(100.0 * COUNT(*) FILTER (WHERE {col_quoted} IS NULL) / GREATEST(COUNT(*), 1), 2) AS null_pct,
                MIN({col_quoted}::text) AS min_val,
                MAX({col_quoted}::text) AS max_val,
                COUNT(*) AS total_rows
            FROM (SELECT {col_quoted} FROM {qualified} LIMIT {sample_rows}) sub
        """)

        distinct_count = int(stats_row["distinct_count"]) if stats_row["distinct_count"] else 0
        null_pct = float(stats_row["null_pct"]) if stats_row["null_pct"] else 0.0
        min_val = str(stats_row["min_val"]) if stats_row["min_val"] is not None else None
        max_val = str(stats_row["max_val"]) if stats_row["max_val"] is not None else None

        top_values: list[dict[str, Any]] = []
        sample_values: list[str] = []
        
        if is_numeric or is_date:
            # Numeric/Date: Only store range (min/max already captured) + 5 samples
            # No top_values needed - range provides sufficient context
            sample_rows_data = await conn.fetch(f"""
                SELECT DISTINCT {col_quoted}::text AS val
                FROM {qualified}
                WHERE {col_quoted} IS NOT NULL
                LIMIT 5
            """)
            sample_values = [str(r["val"]) for r in sample_rows_data]
        else:
            # Dimension types: Store top_values for LLM context
            if distinct_count <= 500 and distinct_count > 0:
                top_rows = await conn.fetch(f"""
                    SELECT {col_quoted}::text AS val, COUNT(*) AS freq
                    FROM (SELECT {col_quoted} FROM {qualified} LIMIT {sample_rows}) sub
                    WHERE {col_quoted} IS NOT NULL
                    GROUP BY {col_quoted}
                    ORDER BY freq DESC
                    LIMIT {max_sample_values}
                """)
                top_values = [
                    {"value": str(r["val"]), "frequency": int(r["freq"])}
                    for r in top_rows
                ]
            else:
                # High cardinality dimension: just samples
                sample_rows_data = await conn.fetch(f"""
                    SELECT DISTINCT {col_quoted}::text AS val
                    FROM {qualified}
                    WHERE {col_quoted} IS NOT NULL
                    LIMIT 5
                """)
                sample_values = [str(r["val"]) for r in sample_rows_data]

        return ValueProfile(
            distinct_count=distinct_count,
            null_percentage=null_pct,
            min_value=min_val,
            max_value=max_val,
            top_values=top_values,
            sample_values=sample_values,
            pattern=None,
        )

    except Exception:
        # Some columns can't be profiled (e.g., bytea, complex types)
        return ValueProfile(distinct_count=None, null_percentage=None, pattern=None)


# ─── MySQL Extractor ─────────────────────────────────────────────────────────


async def _extract_mysql(
    creds: dict, profiling_level: str, max_sample_values: int,
    sample_rows: int, include_schemas: list[str] | None,
    include_tables: list[str] | None,
    exclude_tables: str, exclude_columns: str,
    progress_cb: ProgressCallback,
) -> DatabaseMetadata:
    import aiomysql

    conn = await aiomysql.connect(
        host=creds.get("host", "localhost"),
        port=creds.get("port", 3306),
        db=creds.get("database", ""),
        user=creds.get("username", ""),
        password=creds.get("password", ""),
        connect_timeout=30,
    )

    try:
        meta = DatabaseMetadata(
            database_name=creds.get("database", ""),
            dialect=Dialect.MYSQL,
            format_source="yaml",
            generated_by="profiler",
            profiling_level=profiling_level,
        )

        db_name = creds.get("database", "")

        async with conn.cursor() as cur:
            await cur.execute("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = %s AND table_type = 'BASE TABLE'
                ORDER BY table_name
            """, (db_name,))
            table_rows = await cur.fetchall()

        exclude_re = re.compile(exclude_tables, re.IGNORECASE) if exclude_tables else None
        selected_tables = {t.lower() for t in (include_tables or [])}
        table_list = [
            r[0] for r in table_rows
            if (not exclude_re or not exclude_re.search(r[0]))
            and (not selected_tables or r[0].lower() in selected_tables)
        ]

        total = len(table_list)
        _emit(progress_cb, {"status": "running", "total_tables": total, "completed_tables": 0, "phase": "schema"})

        for idx, table_name in enumerate(table_list):
            _emit(progress_cb, {
                "status": "running", "total_tables": total,
                "completed_tables": idx, "current_table": table_name,
                "phase": "profiling" if profiling_level != "none" else "schema",
            })

            table = await _extract_mysql_table(conn, db_name, table_name, profiling_level, max_sample_values, sample_rows)
            meta.tables.append(table)
            meta.tables_summary.append(TableSummary(
                name=table.name, description="", column_count=len(table.columns),
            ))

        _discover_relationships(meta)
        _emit(progress_cb, {"status": "completed", "total_tables": total, "completed_tables": total, "phase": "done"})

        return meta
    finally:
        conn.close()


async def _extract_mysql_table(
    conn: Any, db_name: str, table_name: str,
    profiling_level: str, max_sample_values: int, sample_rows: int,
) -> TableDetail:
    """Extract a single MySQL table."""
    async with conn.cursor() as cur:
        # Columns
        await cur.execute("""
            SELECT column_name, column_type, is_nullable, column_default, column_key
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position
        """, (db_name, table_name))
        col_rows = await cur.fetchall()

        # Foreign keys
        await cur.execute("""
            SELECT column_name, referenced_table_name, referenced_column_name
            FROM information_schema.key_column_usage
            WHERE table_schema = %s AND table_name = %s
                AND referenced_table_name IS NOT NULL
        """, (db_name, table_name))
        fk_rows = await cur.fetchall()

    pk_cols = {r[0] for r in col_rows if r[4] == "PRI"}
    foreign_keys = [
        ForeignKey(from_column=r[0], to_table=r[1], to_column=r[2], is_suggested=False)
        for r in fk_rows
    ]

    columns: list[ColumnDetail] = []
    for cr in col_rows:
        col_name, col_type, nullable, default, key = cr
        is_pk = key == "PRI"

        value_profile = None
        if profiling_level in ("basic", "full"):
            value_profile = await _profile_mysql_column(
                conn, db_name, table_name, col_name, col_type, max_sample_values, sample_rows,
            )

        sem_type = SemanticType.UNKNOWN
        if is_pk:
            sem_type = SemanticType.NUMERIC_ID
        elif value_profile:
            sem_type = _detect_semantic_type(col_name, col_type, value_profile)

        columns.append(ColumnDetail(
            name=col_name, data_type=col_type.upper(),
            nullable=nullable == "YES", default_value=default,
            is_primary_key=is_pk, semantic_type=sem_type,
            value_profile=value_profile,
        ))

    return TableDetail(
        name=table_name, columns=columns,
        primary_key=list(pk_cols), foreign_keys=foreign_keys,
    )


async def _profile_mysql_column(
    conn: Any, db: str, table: str, column: str, dtype: str,
    max_sample_values: int, sample_rows: int,
) -> ValueProfile:
    """Profile a MySQL column with smart sampling.
    
    Smart sampling by data type:
    - Numeric types: store min, max + 5 samples (no top_values)
    - Date/Time types: store min, max + 5 samples (no top_values)
    - Dimension types (text, json, etc.): store top_values
    """
    dtype_upper = dtype.upper()
    NUMERIC_TYPES = {'INT', 'TINYINT', 'SMALLINT', 'MEDIUMINT', 'BIGINT',
                     'DECIMAL', 'NUMERIC', 'FLOAT', 'DOUBLE', 'REAL'}
    DATE_TYPES = {'DATE', 'DATETIME', 'TIMESTAMP', 'TIME', 'YEAR'}
    
    is_numeric = any(nt in dtype_upper for nt in NUMERIC_TYPES)
    is_date = any(dt in dtype_upper for dt in DATE_TYPES)
    
    try:
        async with conn.cursor() as cur:
            await cur.execute(f"""
                SELECT COUNT(DISTINCT `{column}`) AS dc,
                       ROUND(100.0 * SUM(CASE WHEN `{column}` IS NULL THEN 1 ELSE 0 END) / COUNT(*), 2) AS null_pct,
                       MIN(`{column}`) AS min_val, MAX(`{column}`) AS max_val
                FROM (SELECT `{column}` FROM `{db}`.`{table}` LIMIT {sample_rows}) sub
            """)
            stats = await cur.fetchone()

            distinct_count = int(stats[0]) if stats[0] else 0
            null_pct = float(stats[1]) if stats[1] else 0.0
            min_val = str(stats[2]) if stats[2] is not None else None
            max_val = str(stats[3]) if stats[3] is not None else None

            top_values: list[dict[str, Any]] = []
            sample_values: list[str] = []
            
            if is_numeric or is_date:
                # Numeric/Date: Only range + 5 samples
                await cur.execute(f"""
                    SELECT DISTINCT CAST(`{column}` AS CHAR) AS val
                    FROM `{db}`.`{table}`
                    WHERE `{column}` IS NOT NULL
                    LIMIT 5
                """)
                sample_values = [str(r[0]) for r in await cur.fetchall()]
            else:
                # Dimension: top_values
                if distinct_count <= 500 and distinct_count > 0:
                    await cur.execute(f"""
                        SELECT CAST(`{column}` AS CHAR) AS val, COUNT(*) AS freq
                        FROM (SELECT `{column}` FROM `{db}`.`{table}` LIMIT {sample_rows}) sub
                        WHERE `{column}` IS NOT NULL
                        GROUP BY `{column}` ORDER BY freq DESC LIMIT {max_sample_values}
                    """)
                    top_values = [{"value": str(r[0]), "frequency": int(r[1])} for r in await cur.fetchall()]
                else:
                    await cur.execute(f"""
                        SELECT DISTINCT CAST(`{column}` AS CHAR) AS val
                        FROM `{db}`.`{table}`
                        WHERE `{column}` IS NOT NULL
                        LIMIT 5
                    """)
                    sample_values = [str(r[0]) for r in await cur.fetchall()]

            return ValueProfile(
                distinct_count=distinct_count, null_percentage=null_pct,
                min_value=min_val, max_value=max_val,
                top_values=top_values, sample_values=sample_values,
                pattern=None,
            )
    except Exception:
        return ValueProfile(pattern=None)


# ─── Generic INFORMATION_SCHEMA Extractor ─────────────────────────────────


async def _extract_generic(
    creds: dict, dialect: str, profiling_level: str, max_sample_values: int,
    sample_rows: int, include_schemas: list[str] | None,
    include_tables: list[str] | None,
    exclude_tables: str, exclude_columns: str,
    progress_cb: ProgressCallback,
) -> DatabaseMetadata:
    """Fallback extractor using INFORMATION_SCHEMA (SQL Server, Snowflake)."""
    # For now, return a minimal metadata with schema-only info
    # Full profiling for these dialects is a future enhancement
    meta = DatabaseMetadata(
        database_name=creds.get("database", ""),
        dialect=Dialect(dialect),
        format_source="yaml",
        generated_by="profiler",
        profiling_level="none",
    )
    _emit(progress_cb, {"status": "completed", "total_tables": 0, "completed_tables": 0, "phase": "done"})
    return meta


# ─── Semantic Type Detection ─────────────────────────────────────────────────


def _detect_semantic_type(col_name: str, dtype: str, vp: ValueProfile) -> SemanticType:
    """Detect semantic type from column name, data type, and value profile."""
    name = col_name.lower()
    dtype_upper = dtype.upper()

    # Name-based heuristics
    if name in ("email", "email_address", "emailaddress"):
        return SemanticType.EMAIL
    if name in ("phone", "phone_number", "phonenumber", "mobile", "tel"):
        return SemanticType.PHONE
    if name in ("url", "website", "link", "href"):
        return SemanticType.URL
    if "uuid" in name or "guid" in name:
        return SemanticType.UUID
    if name in ("state", "state_code", "us_state", "province"):
        return SemanticType.US_STATE
    if name in ("country", "country_code", "country_iso"):
        return SemanticType.COUNTRY_CODE
    if name in ("currency", "currency_code"):
        return SemanticType.CURRENCY_CODE

    # Value-based detection
    if vp.distinct_count and vp.distinct_count == 2:
        if vp.top_values:
            vals = {str(v.get("value", "")).lower() for v in vp.top_values}
            bool_pairs = [{"true", "false"}, {"yes", "no"}, {"1", "0"}, {"t", "f"}, {"y", "n"}, {"active", "inactive"}]
            if vals in bool_pairs:
                return SemanticType.BOOLEAN_FLAG

    # Enum detection: low cardinality non-numeric
    if vp.distinct_count and vp.distinct_count <= 50 and "INT" not in dtype_upper and "FLOAT" not in dtype_upper:
        return SemanticType.ENUM

    # Amount/percentage from name
    if any(x in name for x in ("amount", "price", "cost", "total", "revenue", "salary", "fee")):
        return SemanticType.CURRENCY_AMOUNT
    if any(x in name for x in ("percent", "pct", "rate", "ratio")):
        return SemanticType.PERCENTAGE

    # Date/timestamp from type
    if any(x in dtype_upper for x in ("DATE", "TIME", "TIMESTAMP")):
        return SemanticType.TIMESTAMP

    return SemanticType.UNKNOWN


# ─── Relationship Discovery ──────────────────────────────────────────────────


def _discover_relationships(meta: DatabaseMetadata) -> None:
    """Discover implicit FK relationships from column naming conventions.

    Pattern: table_name has column `other_table_id` -> look for `other_table.id`
    """
    table_names = {t.name.lower(): t for t in meta.tables}

    # Also build a map of singular forms (orders -> order)
    singular_map: dict[str, str] = {}
    for name in table_names:
        if name.endswith("ies"):
            singular_map[name[:-3] + "y"] = name
        elif name.endswith("ses"):
            singular_map[name[:-2]] = name
        elif name.endswith("s"):
            singular_map[name[:-1]] = name
        singular_map[name] = name

    for table in meta.tables:
        existing_fk_cols = {fk.from_column for fk in table.foreign_keys}

        for col in table.columns:
            if col.name in existing_fk_cols:
                continue
            if not col.name.lower().endswith("_id"):
                continue

            # Extract potential target table name: customer_id -> customer
            prefix = col.name.lower()[:-3]  # Remove _id

            # Check if target table exists
            target_table_name = singular_map.get(prefix, "")
            if not target_table_name or target_table_name not in table_names:
                continue

            target_table = table_names[target_table_name]
            # Look for an `id` PK column in target
            target_pk = target_table.primary_key
            if target_pk and len(target_pk) == 1:
                table.foreign_keys.append(ForeignKey(
                    from_column=col.name,
                    to_table=target_table.name,
                    to_column=target_pk[0],
                    is_suggested=True,
                ))


# ─── JSON Path Flattening ────────────────────────────────────────────────────


def flatten_json_keys(value: Any, prefix: str = "") -> list[dict]:
    """Recursively flatten JSON keys into dot-notation paths.

    Returns list of {"path": "a.b.c", "leaf_type": "string", "value": ...}
    """
    results = []
    if isinstance(value, dict):
        for key, val in value.items():
            full_path = f"{prefix}.{key}" if prefix else key
            if isinstance(val, dict):
                results.extend(flatten_json_keys(val, full_path))
            elif isinstance(val, list):
                results.append({"path": full_path, "leaf_type": "array", "value": str(val)[:100]})
            else:
                leaf_type = "string"
                if isinstance(val, bool):
                    leaf_type = "boolean"
                elif isinstance(val, (int, float)):
                    leaf_type = "number"
                results.append({"path": full_path, "leaf_type": leaf_type, "value": str(val)})
    return results


def extract_json_paths_from_samples(sample_values: list[Any]) -> list[JsonPathInfo]:
    """Extract flattened JSON paths from sample values of a JSON column.

    Merges paths across multiple samples and collects unique sample values per path.
    """
    import json as json_mod

    path_data: dict[str, dict] = {}  # path -> {"leaf_type": ..., "values": set()}

    for sample in sample_values:
        parsed = None
        if isinstance(sample, str):
            try:
                parsed = json_mod.loads(sample)
            except (json_mod.JSONDecodeError, TypeError):
                continue
        elif isinstance(sample, dict):
            parsed = sample
        else:
            continue

        flat = flatten_json_keys(parsed)
        for item in flat:
            path = item["path"]
            if path not in path_data:
                path_data[path] = {"leaf_type": item["leaf_type"], "values": set()}
            if item.get("value"):
                path_data[path]["values"].add(item["value"])

    return [
        JsonPathInfo(
            path=path,
            leaf_type=info["leaf_type"],
            sample_values=list(info["values"])[:10],
            distinct_count=len(info["values"]),
        )
        for path, info in path_data.items()
    ]


# ─── Helpers ─────────────────────────────────────────────────────────────────


def _emit(cb: ProgressCallback, data: dict) -> None:
    """Emit progress if callback is provided."""
    if cb:
        cb(data)
