"""Context assembler -- the latency-critical table routing + YAML context builder.

This is where we beat the paper's approach:
1. FTS5 search finds relevant tables in <200ms (no LLM call)
2. Value profiles are matched against query terms (the paper can't do this)
3. Only relevant tables are assembled into a focused YAML context
4. Context is typically 500-2000 tokens instead of the full schema (50K+)
"""

import time
from dataclasses import dataclass

from fileql.models.metadata import DatabaseMetadata, TableDetail
from fileql.services.metadata_serializer import serialize_tables_to_yaml
from fileql.storage.metadata_store import MetadataStore
from fileql.core.logging import get_logger


logger = get_logger("fileql.context")


@dataclass
class AssembledContext:
    """The result of context assembly -- ready to send to the LLM."""

    yaml_context: str
    tables_used: list[str]
    token_estimate: int
    routing_time_ms: float
    assembly_time_ms: float
    search_results: list[dict]


class ContextAssembler:
    """Assembles focused metadata context for a natural language query.

    Pipeline:
    1. FTS5 search against the metadata index (includes values!)
    2. Score and select top-K tables
    3. Load full table details for selected tables
    4. Serialize to YAML (always YAML -- paper shows best token efficiency)
    5. Build FK paths between selected tables
    """

    def __init__(self, store: MetadataStore):
        self._store = store

    def assemble(
        self,
        metadata_id: str,
        query: str,
        top_k: int = 10,
        dialect: str = "postgres",
    ) -> AssembledContext:
        """Assemble context for a query. Target: <300ms total."""

        # Phase 1: FTS5 search (target: <200ms)
        t0 = time.perf_counter()
        search_results = self._store.search_tables(metadata_id, query, top_k=top_k)
        routing_time = (time.perf_counter() - t0) * 1000

        logger.info(
            "context.routing metadata_id=%s top_k=%s results=%s routing_ms=%s",
            metadata_id,
            top_k,
            len(search_results),
            round(routing_time, 2),
        )

        if not search_results:
            # Fallback: load all tables (for very small schemas)
            meta = self._store.get_metadata(metadata_id)
            if meta and len(meta.tables) <= 20:
                search_results = [
                    {"table_name": t.name, "score": 1, "matched_columns": []}
                    for t in meta.tables
                ]

        # Phase 2: Load full table details for matched tables
        t1 = time.perf_counter()
        table_names = [r["table_name"] for r in search_results]
        tables = self._store.get_tables_by_names(metadata_id, table_names)

        # Also pull in tables referenced by FKs from matched tables
        fk_tables = set()
        for table in tables:
            for fk in table.foreign_keys:
                if fk.to_table not in table_names:
                    fk_tables.add(fk.to_table)
        if fk_tables:
            fk_table_details = self._store.get_tables_by_names(
                metadata_id, list(fk_tables)
            )
            tables.extend(fk_table_details)
            table_names.extend(list(fk_tables))

        # Phase 3: Serialize to YAML
        yaml_context = serialize_tables_to_yaml(tables, dialect=dialect)

        assembly_time = (time.perf_counter() - t1) * 1000

        logger.info(
            "context.assembled tables=%s yaml_chars=%s assembly_ms=%s",
            len(tables),
            len(yaml_context),
            round(assembly_time, 2),
        )

        # Rough token estimate: ~4 chars per token for YAML
        token_estimate = len(yaml_context) // 4

        return AssembledContext(
            yaml_context=yaml_context,
            tables_used=list(set(table_names)),
            token_estimate=token_estimate,
            routing_time_ms=round(routing_time, 2),
            assembly_time_ms=round(assembly_time, 2),
            search_results=search_results,
        )
