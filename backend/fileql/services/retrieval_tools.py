"""Tool wrappers for the agentic retriever.

Each tool is a typed function that wraps a MetadataStore query.
These are the "grep/glob/read" primitives for schema retrieval agents.
"""

import json
from dataclasses import dataclass
from typing import Any

from fileql.storage.metadata_store import MetadataStore
from fileql.core.logging import get_logger

logger = get_logger("fileql.retrieval_tools")


@dataclass
class SearchResult:
    table_name: str
    column_name: str
    score: float
    match_source: str  # "fts5", "json_path", "value", "like"


@dataclass
class FKEdge:
    from_table: str
    from_column: str
    to_table: str
    to_column: str
    is_suggested: bool


class RetrievalTools:
    """Tool functions for Schema Scout, Value Prober, and SQL Composer agents."""

    def __init__(self, store: MetadataStore, metadata_id: str):
        self._store = store
        self._metadata_id = metadata_id

    # ─── Schema Scout Tools ──────────────────────────────────────────────

    def fts5_search(self, query: str, top_k: int = 10) -> list[dict]:
        """FTS5 full-text search across table/column names, descriptions, and values."""
        return self._store.search_tables(self._metadata_id, query, top_k=top_k)

    def json_path_search(self, query: str, top_k: int = 10) -> list[dict]:
        """Search flattened JSON paths for semi-structured columns."""
        return self._store.search_json_paths(self._metadata_id, query, top_k=top_k)

    def get_table_schema(self, table_name: str) -> dict | None:
        """Get full table detail as a dict."""
        table = self._store.get_table(self._metadata_id, table_name)
        if not table:
            return None
        return {
            "name": table.name,
            "schema": table.schema_name,
            "description": table.description,
            "columns": [
                {
                    "name": c.name,
                    "type": c.data_type,
                    "description": c.description,
                    "pk": c.is_primary_key,
                    "nullable": c.nullable,
                    "semantic_type": c.semantic_type.value,
                    "json_paths": [
                        {"path": jp.path, "type": jp.leaf_type, "samples": jp.sample_values}
                        for jp in c.json_paths
                    ] if c.json_paths else [],
                }
                for c in table.columns
            ],
            "primary_key": table.primary_key,
            "foreign_keys": [
                {"from": fk.from_column, "to_table": fk.to_table, "to_column": fk.to_column}
                for fk in table.foreign_keys
            ],
            "row_count": table.row_count,
        }

    def get_fk_graph(self, table_names: list[str]) -> list[FKEdge]:
        """Get FK closure for a set of tables — all edges touching these tables."""
        return self._store.get_fk_graph(self._metadata_id, table_names)

    def list_domains(self) -> list[str]:
        """List domain partitions in the metadata."""
        meta = self._store.get_metadata(self._metadata_id)
        return meta.domains if meta else []

    # ─── Value Prober Tools ──────────────────────────────────────────────

    def probe_values(self, table: str, column: str, pattern: str) -> list[str]:
        """Check if a value pattern exists in a column's value profile."""
        table_detail = self._store.get_table(self._metadata_id, table)
        if not table_detail:
            return []

        for col in table_detail.columns:
            if col.name.lower() == column.lower() and col.value_profile:
                matched = []
                pattern_lower = pattern.lower()
                for tv in col.value_profile.top_values:
                    if isinstance(tv, dict):
                        val = str(tv.get("value", ""))
                        if pattern_lower in val.lower():
                            matched.append(val)
                for sv in col.value_profile.sample_values:
                    if pattern_lower in sv.lower():
                        matched.append(sv)
                return matched
        return []

    def get_semantic_type(self, table: str, column: str) -> str:
        """Get semantic type for a column."""
        table_detail = self._store.get_table(self._metadata_id, table)
        if not table_detail:
            return "unknown"
        for col in table_detail.columns:
            if col.name.lower() == column.lower():
                return col.semantic_type.value
        return "unknown"

    def get_value_distribution(self, table: str, column: str) -> dict:
        """Get value distribution info for a column."""
        table_detail = self._store.get_table(self._metadata_id, table)
        if not table_detail:
            return {}
        for col in table_detail.columns:
            if col.name.lower() == column.lower() and col.value_profile:
                vp = col.value_profile
                return {
                    "distinct_count": vp.distinct_count,
                    "null_percentage": vp.null_percentage,
                    "min_value": vp.min_value,
                    "max_value": vp.max_value,
                    "top_values": [
                        {"value": tv.get("value"), "freq": tv.get("frequency")}
                        for tv in (vp.top_values or [])[:10]
                        if isinstance(tv, dict)
                    ],
                    "semantic_type": vp.semantic_type.value,
                }
        return {}

    def search_values_global(self, value_pattern: str, top_k: int = 10) -> list[dict]:
        """Search across all column values for a pattern."""
        return self._store.search_values_only(self._metadata_id, value_pattern, top_k=top_k)

    # ─── SQL Composer Tools ──────────────────────────────────────────────

    def check_column_exists(self, table: str, column: str) -> bool:
        """Fast check if a column exists in a table."""
        table_detail = self._store.get_table(self._metadata_id, table)
        if not table_detail:
            return False
        return any(c.name.lower() == column.lower() for c in table_detail.columns)
