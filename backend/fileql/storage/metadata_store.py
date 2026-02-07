"""SQLite-backed metadata storage with FTS5 search index.

This is the persistence + search layer. Metadata is stored normalized in SQLite
and the FTS5 index includes column VALUES for instant query-time matching.
"""

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from fileql.core.config import settings
from fileql.core.logging import get_logger

logger = get_logger("fileql.metadata_store")
from fileql.models.metadata import (
    ColumnDetail,
    DatabaseMetadata,
    ForeignKey,
    GlossaryEntry,
    JsonPathInfo,
    TableDetail,
    TableSummary,
    ValueProfile,
)

# ─── Schema DDL ──────────────────────────────────────────────────────────────

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS metadata_sets (
    id TEXT PRIMARY KEY,
    database_name TEXT NOT NULL DEFAULT '',
    dialect TEXT NOT NULL DEFAULT 'postgres',
    description TEXT NOT NULL DEFAULT '',
    format_source TEXT NOT NULL DEFAULT '',
    generated_by TEXT NOT NULL DEFAULT '',
    profiling_level TEXT NOT NULL DEFAULT '',
    domains_json TEXT NOT NULL DEFAULT '[]',
    approved BOOLEAN NOT NULL DEFAULT 0,
    approved_yaml TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tables_meta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    metadata_id TEXT NOT NULL REFERENCES metadata_sets(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    schema_name TEXT NOT NULL DEFAULT 'public',
    description TEXT NOT NULL DEFAULT '',
    domain TEXT NOT NULL DEFAULT '',
    primary_key_json TEXT NOT NULL DEFAULT '[]',
    row_count INTEGER,
    common_patterns_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS columns_meta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_id INTEGER NOT NULL REFERENCES tables_meta(id) ON DELETE CASCADE,
    metadata_id TEXT NOT NULL,
    table_name TEXT NOT NULL,
    name TEXT NOT NULL,
    data_type TEXT NOT NULL DEFAULT 'TEXT',
    nullable BOOLEAN NOT NULL DEFAULT 1,
    default_value TEXT,
    description TEXT NOT NULL DEFAULT '',
    is_primary_key BOOLEAN NOT NULL DEFAULT 0,
    semantic_type TEXT NOT NULL DEFAULT 'unknown',
    value_profile_json TEXT
);

CREATE TABLE IF NOT EXISTS foreign_keys_meta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_id INTEGER NOT NULL REFERENCES tables_meta(id) ON DELETE CASCADE,
    metadata_id TEXT NOT NULL,
    table_name TEXT NOT NULL,
    from_column TEXT NOT NULL,
    to_table TEXT NOT NULL,
    to_column TEXT NOT NULL,
    is_suggested BOOLEAN NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS glossary_meta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    metadata_id TEXT NOT NULL REFERENCES metadata_sets(id) ON DELETE CASCADE,
    term TEXT NOT NULL,
    table_name TEXT NOT NULL,
    column_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS indexes_meta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_id INTEGER NOT NULL REFERENCES tables_meta(id) ON DELETE CASCADE,
    metadata_id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    columns_json TEXT NOT NULL DEFAULT '[]',
    is_unique BOOLEAN NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS json_paths_meta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    column_id INTEGER REFERENCES columns_meta(id) ON DELETE CASCADE,
    metadata_id TEXT NOT NULL,
    table_name TEXT NOT NULL,
    column_name TEXT NOT NULL,
    json_path TEXT NOT NULL,
    leaf_type TEXT NOT NULL DEFAULT 'string',
    sample_values TEXT NOT NULL DEFAULT '',
    distinct_count INTEGER
);

-- FTS5 virtual table for fast query-time table routing
-- Indexes table names, column names, descriptions, glossary, AND values
CREATE VIRTUAL TABLE IF NOT EXISTS search_index USING fts5(
    metadata_id,
    table_name,
    column_name,
    description,
    values_text,
    glossary_terms,
    semantic_type,
    tokenize='porter unicode61'
);

-- FTS5 index for JSON path search
CREATE VIRTUAL TABLE IF NOT EXISTS json_paths_index USING fts5(
    metadata_id,
    table_name,
    column_name,
    json_path,
    sample_values,
    leaf_type,
    tokenize='porter unicode61'
);
"""

_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_tables_metadata ON tables_meta(metadata_id);
CREATE INDEX IF NOT EXISTS idx_columns_table ON columns_meta(table_id);
CREATE INDEX IF NOT EXISTS idx_columns_metadata ON columns_meta(metadata_id);
CREATE INDEX IF NOT EXISTS idx_fk_table ON foreign_keys_meta(table_id);
CREATE INDEX IF NOT EXISTS idx_fk_metadata ON foreign_keys_meta(metadata_id);
CREATE INDEX IF NOT EXISTS idx_glossary_metadata ON glossary_meta(metadata_id);
CREATE INDEX IF NOT EXISTS idx_json_paths_metadata ON json_paths_meta(metadata_id);
CREATE INDEX IF NOT EXISTS idx_json_paths_column ON json_paths_meta(column_id);
"""


class MetadataStore:
    """SQLite-backed store for canonical metadata with FTS5 search."""

    def __init__(self, db_path: str | None = None):
        self._db_path = db_path or settings.metadata_db_path
        self._conn: sqlite3.Connection | None = None

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self._db_path)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(_SCHEMA_SQL)
            self._conn.executescript(_INDEX_SQL)
            # Migrate: add approved columns if missing (for existing databases)
            self._migrate_approved_columns()
        return self._conn

    def _migrate_approved_columns(self) -> None:
        """Add approved/approved_yaml columns if they don't exist (migration for existing DBs)."""
        if self._conn is None:
            return
        try:
            self._conn.execute("SELECT approved FROM metadata_sets LIMIT 0")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE metadata_sets ADD COLUMN approved BOOLEAN NOT NULL DEFAULT 0")
            self._conn.execute("ALTER TABLE metadata_sets ADD COLUMN approved_yaml TEXT")
            self._conn.commit()

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    # ─── Write ───────────────────────────────────────────────────────────

    def save_metadata(self, meta: DatabaseMetadata) -> str:
        """Persist a full DatabaseMetadata and rebuild FTS index. Returns metadata_id."""
        conn = self._get_conn()

        # Deduplicate: if duplicate name/dialect exists, overwrite it.
        if meta.database_name:
            existing = conn.execute(
                "SELECT id FROM metadata_sets WHERE database_name = ? AND dialect = ?",
                (meta.database_name, meta.dialect.value),
            ).fetchall()
            for row in existing:
                logger.info("Overwriting existing metadata_id=%s for db=%s", row["id"], meta.database_name)
                self.delete_metadata(row["id"])

        metadata_id = str(uuid.uuid4())

        conn.execute(
            """INSERT INTO metadata_sets
               (id, database_name, dialect, description, format_source,
                generated_by, profiling_level, domains_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                metadata_id,
                meta.database_name,
                meta.dialect.value,
                meta.description,
                meta.format_source,
                meta.generated_by,
                meta.profiling_level,
                json.dumps(meta.domains),
            ),
        )

        for table in meta.tables:
            self._save_table(conn, metadata_id, table)

        for entry in meta.glossary:
            conn.execute(
                """INSERT INTO glossary_meta
                   (metadata_id, term, table_name, column_name, description)
                   VALUES (?, ?, ?, ?, ?)""",
                (metadata_id, entry.term, entry.table, entry.column, entry.description),
            )

        conn.commit()

        # Build FTS index
        self._rebuild_fts_index(metadata_id)

        return metadata_id

    def _save_table(self, conn: sqlite3.Connection, metadata_id: str, table: TableDetail) -> int:
        """Save a single table and its columns, FKs, indexes."""
        cursor = conn.execute(
            """INSERT INTO tables_meta
               (metadata_id, name, schema_name, description, domain,
                primary_key_json, row_count, common_patterns_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                metadata_id,
                table.name,
                table.schema_name,
                table.description,
                table.domain,
                json.dumps(table.primary_key),
                table.row_count,
                json.dumps(table.common_query_patterns),
            ),
        )
        table_id = cursor.lastrowid

        for col in table.columns:
            vp_json = None
            if col.value_profile:
                vp_json = col.value_profile.model_dump_json()

            col_cursor = conn.execute(
                """INSERT INTO columns_meta
                   (table_id, metadata_id, table_name, name, data_type, nullable,
                    default_value, description, is_primary_key, semantic_type, value_profile_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    table_id,
                    metadata_id,
                    table.name,
                    col.name,
                    col.data_type,
                    col.nullable,
                    col.default_value,
                    col.description,
                    col.is_primary_key,
                    col.semantic_type.value,
                    vp_json,
                ),
            )
            col_id = col_cursor.lastrowid

            # Save JSON paths for semi-structured columns
            for jp in (col.json_paths or []):
                conn.execute(
                    """INSERT INTO json_paths_meta
                       (column_id, metadata_id, table_name, column_name, json_path,
                        leaf_type, sample_values, distinct_count)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        col_id, metadata_id, table.name, col.name,
                        jp.path, jp.leaf_type,
                        " ".join(jp.sample_values), jp.distinct_count,
                    ),
                )

        for fk in table.foreign_keys:
            conn.execute(
                """INSERT INTO foreign_keys_meta
                   (table_id, metadata_id, table_name, from_column, to_table, to_column, is_suggested)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (table_id, metadata_id, table.name, fk.from_column, fk.to_table, fk.to_column, fk.is_suggested),
            )

        for idx in table.indexes:
            conn.execute(
                """INSERT INTO indexes_meta
                   (table_id, metadata_id, name, columns_json, is_unique)
                   VALUES (?, ?, ?, ?, ?)""",
                (table_id, metadata_id, idx.name, json.dumps(idx.columns), idx.is_unique),
            )

        return table_id

    # ─── FTS Index ───────────────────────────────────────────────────────

    def _rebuild_fts_index(self, metadata_id: str) -> None:
        """Rebuild the FTS5 search index for a metadata set.

        This is the killer feature: we index column VALUES so that
        "California" matches customers.state instantly without an LLM call.
        """
        conn = self._get_conn()

        # Clear existing entries for this metadata set
        conn.execute("DELETE FROM search_index WHERE metadata_id = ?", (metadata_id,))

        # Get glossary terms
        glossary_rows = conn.execute(
            "SELECT term, table_name, column_name FROM glossary_meta WHERE metadata_id = ?",
            (metadata_id,),
        ).fetchall()

        glossary_by_table: dict[str, list[str]] = {}
        for row in glossary_rows:
            table = row["table_name"]
            glossary_by_table.setdefault(table, []).append(row["term"])

        # Index each column with its table context and values
        columns = conn.execute(
            """SELECT c.table_name, c.name, c.description, c.semantic_type, c.value_profile_json,
                      t.description as table_desc
               FROM columns_meta c
               JOIN tables_meta t ON c.table_id = t.id
               WHERE c.metadata_id = ?""",
            (metadata_id,),
        ).fetchall()

        for col in columns:
            values_text = ""
            if col["value_profile_json"]:
                try:
                    vp = json.loads(col["value_profile_json"])
                    top_vals = vp.get("top_values", [])
                    values_text = " ".join(
                        str(tv.get("value", "")) for tv in top_vals if isinstance(tv, dict)
                    )
                    sample_vals = vp.get("sample_values", [])
                    values_text += " " + " ".join(str(v) for v in sample_vals)
                except (json.JSONDecodeError, TypeError):
                    pass

            glossary_text = " ".join(glossary_by_table.get(col["table_name"], []))

            description = f"{col['table_desc']} {col['description']}".strip()

            conn.execute(
                """INSERT INTO search_index
                   (metadata_id, table_name, column_name, description, values_text, glossary_terms, semantic_type)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    metadata_id,
                    col["table_name"],
                    col["name"],
                    description,
                    values_text.strip(),
                    glossary_text,
                    col["semantic_type"],
                ),
            )

        conn.commit()
        logger.info("fts_rebuild metadata_id=%s columns_indexed=%s", metadata_id, len(columns))

        # Also rebuild JSON paths FTS index
        self._rebuild_json_paths_index(metadata_id)

    def _rebuild_json_paths_index(self, metadata_id: str) -> None:
        """Rebuild the FTS5 index for JSON paths."""
        conn = self._get_conn()
        conn.execute("DELETE FROM json_paths_index WHERE metadata_id = ?", (metadata_id,))

        rows = conn.execute(
            "SELECT table_name, column_name, json_path, sample_values, leaf_type FROM json_paths_meta WHERE metadata_id = ?",
            (metadata_id,),
        ).fetchall()

        for row in rows:
            conn.execute(
                """INSERT INTO json_paths_index
                   (metadata_id, table_name, column_name, json_path, sample_values, leaf_type)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (metadata_id, row["table_name"], row["column_name"],
                 row["json_path"], row["sample_values"], row["leaf_type"]),
            )
        conn.commit()

    # ─── Search ──────────────────────────────────────────────────────────

    # Stop words to strip from FTS5 queries — these cause false negatives
    # because FTS5 uses implicit AND logic across tokens.
    _FTS_STOP_WORDS = frozenset({
        "show", "get", "find", "list", "all", "the", "a", "an",
        "in", "for", "by", "with", "from", "to", "of", "and",
        "or", "where", "how", "many", "much", "what", "which",
        "select", "me", "please", "give", "display", "count",
        "total", "average", "sum", "each", "every", "per", "is",
        "are", "was", "were", "that", "this", "those", "these",
        "do", "does", "did", "have", "has", "had", "be", "been",
        "being", "will", "would", "could", "should", "can", "may",
        "might", "shall", "not", "no", "yes", "on", "at", "as",
        "it", "its", "i", "my", "we", "our", "you", "your",
        "number", "data", "table", "column", "value", "values",
        "tell", "describe", "calculate", "compute",
    })

    def _clean_fts_query(self, query: str) -> str:
        """Strip stop words and build OR-based FTS5 query for better recall.

        Raw NL queries like 'how many approved loans' fail because FTS5 uses
        implicit AND — every token must match.  Stripping stop words and
        joining with OR returns results when *any* meaningful word matches.
        """
        words = query.lower().split()
        meaningful = [w for w in words if w not in self._FTS_STOP_WORDS and len(w) >= 2]
        if not meaningful:
            # All words were stop words — fall back to original
            return query
        # Use OR so any matching term surfaces the row
        return " OR ".join(meaningful)

    def search_tables(self, metadata_id: str, query: str, top_k: int = 10) -> list[dict]:
        """FTS5 search for relevant tables given a natural language query.

        Returns list of {table_name, score, matched_columns} sorted by relevance.
        This runs in <200ms, no LLM call needed.
        """
        conn = self._get_conn()

        fts_query = self._clean_fts_query(query)

        # Quick sanity check: does the FTS index have data for this metadata_id?
        idx_count = conn.execute(
            "SELECT count(*) FROM search_index WHERE metadata_id = ?", (metadata_id,)
        ).fetchone()[0]
        logger.info(
            "search_tables metadata_id=%s raw_query='%s' fts_query='%s' index_rows=%s",
            metadata_id, query, fts_query, idx_count,
        )

        # FTS5 search across all indexed fields
        try:
            rows = conn.execute(
                """SELECT table_name, column_name, description, values_text,
                          rank
                   FROM search_index
                   WHERE search_index MATCH ? AND metadata_id = ?
                   ORDER BY rank
                   LIMIT ?""",
                (fts_query, metadata_id, top_k * 5),  # Get more candidates then aggregate
            ).fetchall()
        except sqlite3.OperationalError as exc:
            logger.warning("search_tables fts5_error=%s, falling back to LIKE", exc)
            # Fallback: simple LIKE search if FTS5 query syntax fails
            like_query = f"%{query}%"
            rows = conn.execute(
                """SELECT table_name, column_name, description, values_text, 0 as rank
                   FROM search_index
                   WHERE metadata_id = ? AND (
                       table_name LIKE ? OR column_name LIKE ? OR
                       description LIKE ? OR values_text LIKE ? OR
                       glossary_terms LIKE ?
                   )
                   LIMIT ?""",
                (metadata_id, like_query, like_query, like_query, like_query, like_query, top_k * 5),
            ).fetchall()

        logger.info("search_tables fts_hits=%s", len(rows))

        # Aggregate by table: score = number of matching columns
        table_scores: dict[str, dict] = {}
        for row in rows:
            tname = row["table_name"]
            if tname not in table_scores:
                table_scores[tname] = {
                    "table_name": tname,
                    "score": 0,
                    "matched_columns": [],
                }
            table_scores[tname]["score"] += 1
            table_scores[tname]["matched_columns"].append(row["column_name"])

        # Sort by score descending, take top_k
        results = sorted(table_scores.values(), key=lambda x: x["score"], reverse=True)
        return results[:top_k]

    def search_json_paths(self, metadata_id: str, query: str, top_k: int = 10) -> list[dict]:
        """Search flattened JSON paths for semi-structured column access."""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                """SELECT table_name, column_name, json_path, sample_values, leaf_type, rank
                   FROM json_paths_index
                   WHERE json_paths_index MATCH ? AND metadata_id = ?
                   ORDER BY rank LIMIT ?""",
                (query, metadata_id, top_k),
            ).fetchall()
        except sqlite3.OperationalError:
            like_q = f"%{query}%"
            rows = conn.execute(
                """SELECT table_name, column_name, json_path, sample_values, leaf_type, 0 as rank
                   FROM json_paths_index
                   WHERE metadata_id = ? AND (json_path LIKE ? OR sample_values LIKE ?)
                   LIMIT ?""",
                (metadata_id, like_q, like_q, top_k),
            ).fetchall()

        return [
            {
                "table_name": r["table_name"],
                "column_name": r["column_name"],
                "json_path": r["json_path"],
                "sample_values": r["sample_values"],
                "leaf_type": r["leaf_type"],
            }
            for r in rows
        ]

    def search_values_only(self, metadata_id: str, value_pattern: str, top_k: int = 10) -> list[dict]:
        """Search only the values_text field in FTS5 for value matching."""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                """SELECT table_name, column_name, values_text, rank
                   FROM search_index
                   WHERE search_index MATCH ? AND metadata_id = ?
                   ORDER BY rank LIMIT ?""",
                (f"values_text:{value_pattern}", metadata_id, top_k),
            ).fetchall()
        except sqlite3.OperationalError:
            like_q = f"%{value_pattern}%"
            rows = conn.execute(
                """SELECT table_name, column_name, values_text, 0 as rank
                   FROM search_index
                   WHERE metadata_id = ? AND values_text LIKE ?
                   LIMIT ?""",
                (metadata_id, like_q, top_k),
            ).fetchall()

        return [
            {
                "table_name": r["table_name"],
                "column_name": r["column_name"],
                "matched_value": r["values_text"][:100],
            }
            for r in rows
        ]

    def get_fk_graph(self, metadata_id: str, table_names: list[str]) -> list:
        """Get FK edges touching any of the given tables (both directions)."""
        conn = self._get_conn()
        from fileql.services.retrieval_tools import FKEdge

        if not table_names:
            return []

        placeholders = ",".join("?" * len(table_names))
        rows = conn.execute(
            f"""SELECT table_name, from_column, to_table, to_column, is_suggested
                FROM foreign_keys_meta
                WHERE metadata_id = ?
                  AND (table_name IN ({placeholders}) OR to_table IN ({placeholders}))""",
            (metadata_id, *table_names, *table_names),
        ).fetchall()

        return [
            FKEdge(
                from_table=r["table_name"],
                from_column=r["from_column"],
                to_table=r["to_table"],
                to_column=r["to_column"],
                is_suggested=bool(r["is_suggested"]),
            )
            for r in rows
        ]

    # ─── Read ────────────────────────────────────────────────────────────

    def get_metadata(self, metadata_id: str) -> DatabaseMetadata | None:
        """Load full DatabaseMetadata by ID."""
        conn = self._get_conn()

        row = conn.execute(
            "SELECT * FROM metadata_sets WHERE id = ?", (metadata_id,)
        ).fetchone()
        if not row:
            return None

        from fileql.models.metadata import Dialect

        tables = self._load_tables(conn, metadata_id)
        glossary = self._load_glossary(conn, metadata_id)

        domains = json.loads(row["domains_json"]) if row["domains_json"] else []

        return DatabaseMetadata(
            database_name=row["database_name"],
            dialect=Dialect(row["dialect"]),
            description=row["description"],
            domains=domains,
            tables_summary=[
                TableSummary(
                    name=t.name,
                    schema_name=t.schema_name,
                    description=t.description,
                    domain=t.domain,
                    column_count=len(t.columns),
                )
                for t in tables
            ],
            glossary=glossary,
            tables=tables,
            format_source=row["format_source"],
            generated_by=row["generated_by"],
            profiling_level=row["profiling_level"],
        )

    def get_table(self, metadata_id: str, table_name: str) -> TableDetail | None:
        """Load a single table by name."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM tables_meta WHERE metadata_id = ? AND name = ?",
            (metadata_id, table_name),
        ).fetchone()
        if not row:
            return None
        return self._build_table_detail(conn, row)

    def get_tables_by_names(self, metadata_id: str, table_names: list[str]) -> list[TableDetail]:
        """Load multiple tables by name -- used by context assembler."""
        result = []
        for name in table_names:
            table = self.get_table(metadata_id, name)
            if table:
                result.append(table)
        return result

    def list_metadata_sets(self) -> list[dict]:
        """List all metadata sets."""
        conn = self._get_conn()
        rows = conn.execute(
            """SELECT id, database_name, dialect, description, format_source,
                      created_at,
                      (SELECT COUNT(*) FROM tables_meta WHERE metadata_id = ms.id) as table_count,
                      (SELECT COUNT(*) FROM columns_meta WHERE metadata_id = ms.id) as column_count
               FROM metadata_sets ms
               ORDER BY created_at DESC"""
        ).fetchall()
        return [dict(r) for r in rows]

    def get_metadata_stats(self, metadata_id: str) -> dict:
        """Get coverage statistics for a metadata set."""
        conn = self._get_conn()

        table_count = conn.execute(
            "SELECT COUNT(*) as cnt FROM tables_meta WHERE metadata_id = ?",
            (metadata_id,),
        ).fetchone()["cnt"]

        col_count = conn.execute(
            "SELECT COUNT(*) as cnt FROM columns_meta WHERE metadata_id = ?",
            (metadata_id,),
        ).fetchone()["cnt"]

        cols_with_desc = conn.execute(
            "SELECT COUNT(*) as cnt FROM columns_meta WHERE metadata_id = ? AND description != ''",
            (metadata_id,),
        ).fetchone()["cnt"]

        cols_with_profile = conn.execute(
            "SELECT COUNT(*) as cnt FROM columns_meta WHERE metadata_id = ? AND value_profile_json IS NOT NULL",
            (metadata_id,),
        ).fetchone()["cnt"]

        fk_count = conn.execute(
            "SELECT COUNT(*) as cnt FROM foreign_keys_meta WHERE metadata_id = ? AND is_suggested = 0",
            (metadata_id,),
        ).fetchone()["cnt"]

        suggested_fk_count = conn.execute(
            "SELECT COUNT(*) as cnt FROM foreign_keys_meta WHERE metadata_id = ? AND is_suggested = 1",
            (metadata_id,),
        ).fetchone()["cnt"]

        enum_cols = conn.execute(
            "SELECT COUNT(*) as cnt FROM columns_meta WHERE metadata_id = ? AND semantic_type = 'enum'",
            (metadata_id,),
        ).fetchone()["cnt"]

        return {
            "metadata_id": metadata_id,
            "table_count": table_count,
            "column_count": col_count,
            "columns_with_description": cols_with_desc,
            "description_coverage_pct": round(cols_with_desc / col_count * 100, 1) if col_count else 0,
            "columns_with_value_profile": cols_with_profile,
            "profile_coverage_pct": round(cols_with_profile / col_count * 100, 1) if col_count else 0,
            "foreign_key_count": fk_count,
            "suggested_relationship_count": suggested_fk_count,
            "enum_column_count": enum_cols,
        }

    def delete_metadata(self, metadata_id: str) -> bool:
        """Delete a metadata set and all associated data."""
        conn = self._get_conn()
        conn.execute("DELETE FROM search_index WHERE metadata_id = ?", (metadata_id,))
        conn.execute("DELETE FROM json_paths_index WHERE metadata_id = ?", (metadata_id,))
        conn.execute("DELETE FROM json_paths_meta WHERE metadata_id = ?", (metadata_id,))
        conn.execute("DELETE FROM metadata_sets WHERE id = ?", (metadata_id,))
        conn.commit()
        return True

    def update_table_description(self, metadata_id: str, table_name: str, description: str) -> bool:
        """Update a table's description."""
        conn = self._get_conn()
        conn.execute(
            "UPDATE tables_meta SET description = ? WHERE metadata_id = ? AND name = ?",
            (description, metadata_id, table_name),
        )
        conn.commit()
        self._rebuild_fts_index(metadata_id)
        return True

    def update_column_description(
        self, metadata_id: str, table_name: str, column_name: str, description: str
    ) -> bool:
        """Update a column's description."""
        conn = self._get_conn()
        conn.execute(
            "UPDATE columns_meta SET description = ? WHERE metadata_id = ? AND table_name = ? AND name = ?",
            (description, metadata_id, table_name, column_name),
        )
        conn.commit()
        self._rebuild_fts_index(metadata_id)
        return True

    def confirm_relationship(self, metadata_id: str, table_name: str, from_column: str) -> bool:
        """Confirm a suggested relationship (set is_suggested=False)."""
        conn = self._get_conn()
        conn.execute(
            """UPDATE foreign_keys_meta SET is_suggested = 0
               WHERE metadata_id = ? AND table_name = ? AND from_column = ?""",
            (metadata_id, table_name, from_column),
        )
        conn.commit()
        return True

    # ─── Approval ─────────────────────────────────────────────────────────

    def approve_metadata(self, metadata_id: str) -> bool:
        """Mark metadata as approved and store the final YAML snapshot."""
        conn = self._get_conn()
        meta = self.get_metadata(metadata_id)
        if not meta:
            return False

        from fileql.services.metadata_serializer import serialize_to_yaml
        yaml_content = serialize_to_yaml(meta)

        conn.execute(
            "UPDATE metadata_sets SET approved = 1, approved_yaml = ? WHERE id = ?",
            (yaml_content, metadata_id),
        )
        conn.commit()
        return True

    def get_approval_status(self, metadata_id: str) -> dict | None:
        """Check if metadata is approved."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT approved FROM metadata_sets WHERE id = ?",
            (metadata_id,),
        ).fetchone()
        if not row:
            return None
        return {"approved": bool(row["approved"])}

    # ─── Internal helpers ────────────────────────────────────────────────

    def _load_tables(self, conn: sqlite3.Connection, metadata_id: str) -> list[TableDetail]:
        rows = conn.execute(
            "SELECT * FROM tables_meta WHERE metadata_id = ? ORDER BY name",
            (metadata_id,),
        ).fetchall()
        return [self._build_table_detail(conn, row) for row in rows]

    def _build_table_detail(self, conn: sqlite3.Connection, row: sqlite3.Row) -> TableDetail:
        table_id = row["id"]

        # Load columns
        col_rows = conn.execute(
            "SELECT * FROM columns_meta WHERE table_id = ? ORDER BY id", (table_id,)
        ).fetchall()

        columns = []
        for cr in col_rows:
            vp = None
            if cr["value_profile_json"]:
                try:
                    vp = ValueProfile.model_validate_json(cr["value_profile_json"])
                except Exception:
                    pass

            sem_type = "unknown"
            try:
                from fileql.models.metadata import SemanticType
                sem_type = SemanticType(cr["semantic_type"])
            except ValueError:
                sem_type = SemanticType.UNKNOWN

            # Load JSON paths for this column
            jp_rows = conn.execute(
                "SELECT json_path, leaf_type, sample_values, distinct_count FROM json_paths_meta WHERE column_id = ?",
                (cr["id"],),
            ).fetchall()
            json_paths = [
                JsonPathInfo(
                    path=jp["json_path"],
                    leaf_type=jp["leaf_type"],
                    sample_values=jp["sample_values"].split() if jp["sample_values"] else [],
                    distinct_count=jp["distinct_count"],
                )
                for jp in jp_rows
            ]

            columns.append(
                ColumnDetail(
                    name=cr["name"],
                    data_type=cr["data_type"],
                    nullable=bool(cr["nullable"]),
                    default_value=cr["default_value"],
                    description=cr["description"],
                    is_primary_key=bool(cr["is_primary_key"]),
                    semantic_type=sem_type,
                    value_profile=vp,
                    json_paths=json_paths,
                )
            )

        # Load FKs
        fk_rows = conn.execute(
            "SELECT * FROM foreign_keys_meta WHERE table_id = ?", (table_id,)
        ).fetchall()
        fks = [
            ForeignKey(
                from_column=fk["from_column"],
                to_table=fk["to_table"],
                to_column=fk["to_column"],
                is_suggested=bool(fk["is_suggested"]),
            )
            for fk in fk_rows
        ]

        # Load indexes
        idx_rows = conn.execute(
            "SELECT * FROM indexes_meta WHERE table_id = ?", (table_id,)
        ).fetchall()
        indexes = []
        for ir in idx_rows:
            from fileql.models.metadata import IndexInfo
            indexes.append(
                IndexInfo(
                    name=ir["name"],
                    columns=json.loads(ir["columns_json"]),
                    is_unique=bool(ir["is_unique"]),
                )
            )

        return TableDetail(
            name=row["name"],
            schema_name=row["schema_name"],
            description=row["description"],
            domain=row["domain"],
            columns=columns,
            primary_key=json.loads(row["primary_key_json"]),
            foreign_keys=fks,
            indexes=indexes,
            row_count=row["row_count"],
            common_query_patterns=json.loads(row["common_patterns_json"]),
        )

    def _load_glossary(self, conn: sqlite3.Connection, metadata_id: str) -> list[GlossaryEntry]:
        rows = conn.execute(
            "SELECT * FROM glossary_meta WHERE metadata_id = ?", (metadata_id,)
        ).fetchall()
        return [
            GlossaryEntry(
                term=r["term"],
                table=r["table_name"],
                column=r["column_name"],
                description=r["description"],
            )
            for r in rows
        ]

    def rebuild_all_fts_indexes(self) -> int:
        """Rebuild FTS5 indexes for all metadata sets. Returns count rebuilt."""
        conn = self._get_conn()
        ids = [r[0] for r in conn.execute("SELECT id FROM metadata_sets").fetchall()]
        for mid in ids:
            self._rebuild_fts_index(mid)
        logger.info("rebuild_all_fts metadata_sets=%s", len(ids))
        return len(ids)


# Global store instance
metadata_store = MetadataStore()
