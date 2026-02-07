"""Agentic retriever — multi-pass schema retrieval with confidence scoring.

Inspired by Claude Code's agent loop:
  Schema Scout iterates (max 3 passes) to find relevant tables.
  Value Prober validates filter values exist.
  Results merged into assembled context for SQL Composer.

Fast path (<300ms): high confidence, no JSON, ≤3 tables → single FTS5 pass.
Agentic path: low confidence, jargon, JSON → iterative refinement.
"""

import time
from dataclasses import dataclass, field

from fileql.core.logging import get_logger
from fileql.services.context_assembler import AssembledContext
from fileql.services.metadata_serializer import serialize_tables_to_yaml
from fileql.services.retrieval_tools import RetrievalTools
from fileql.storage.metadata_store import MetadataStore

logger = get_logger("fileql.agentic_retriever")


@dataclass
class RetrievalResult:
    """Result from the agentic retrieval pipeline."""
    yaml_context: str
    tables_used: list[str]
    token_estimate: int
    routing_time_ms: float
    assembly_time_ms: float
    search_results: list[dict]
    retrieval_path: str  # "fast" or "agentic"
    iterations: int = 1
    value_matches: dict = field(default_factory=dict)


class AgenticRetriever:
    """Multi-agent retrieval pipeline for schema context assembly.

    Agents:
    - Schema Scout: FTS5 + JSON path search, FK expansion, iterative refinement
    - Value Prober: validates filter values against column profiles
    - Orchestrator: merges results, decides fast vs agentic path
    """

    def __init__(self, store: MetadataStore):
        self._store = store

    def retrieve(
        self,
        metadata_id: str,
        query: str,
        top_k: int = 10,
        dialect: str = "postgres",
    ) -> RetrievalResult:
        """Main retrieval entry point. Routes to fast or agentic path."""

        t0 = time.perf_counter()
        tools = RetrievalTools(self._store, metadata_id)

        # Phase 1: Initial FTS5 search
        logger.info(
            "retriever.phase1_fts query='%s' metadata_id=%s top_k=%s",
            query, metadata_id, top_k,
        )
        search_results = tools.fts5_search(query, top_k=top_k)
        routing_time = (time.perf_counter() - t0) * 1000
        logger.info(
            "retriever.phase1_done fts_tables=%s table_names=[%s] time_ms=%.1f",
            len(search_results),
            ", ".join(r.get("table_name", "") for r in search_results[:5]),
            routing_time,
        )

        # Compute confidence from search quality
        confidence = self._compute_confidence(query, search_results)

        # Check if JSON columns are involved
        has_json = self._has_json_columns(tools, search_results)

        # Decide: fast path or agentic path
        if confidence > 0.8 and not has_json and len(search_results) <= 3:
            logger.info(
                "retriever.fast_path confidence=%.2f tables=%s",
                confidence, len(search_results),
            )
            return self._fast_path(
                tools, metadata_id, query, search_results,
                routing_time, dialect, top_k,
            )

        logger.info(
            "retriever.agentic_path confidence=%.2f has_json=%s tables=%s",
            confidence, has_json, len(search_results),
        )
        return self._agentic_path(
            tools, metadata_id, query, search_results,
            routing_time, dialect, top_k,
        )

    def _fast_path(
        self,
        tools: RetrievalTools,
        metadata_id: str,
        query: str,
        search_results: list[dict],
        routing_time: float,
        dialect: str,
        top_k: int,
    ) -> RetrievalResult:
        """Single-pass retrieval — same as original ContextAssembler."""

        t1 = time.perf_counter()

        if not search_results:
            meta = self._store.get_metadata(metadata_id)
            if meta and len(meta.tables) <= 20:
                search_results = [
                    {"table_name": t.name, "score": 1, "matched_columns": []}
                    for t in meta.tables
                ]

        table_names = [r["table_name"] for r in search_results]
        tables = self._store.get_tables_by_names(metadata_id, table_names)

        # FK expansion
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

        yaml_context = serialize_tables_to_yaml(tables, dialect=dialect)
        assembly_time = (time.perf_counter() - t1) * 1000

        return RetrievalResult(
            yaml_context=yaml_context,
            tables_used=list(set(table_names)),
            token_estimate=len(yaml_context) // 4,
            routing_time_ms=round(routing_time, 2),
            assembly_time_ms=round(assembly_time, 2),
            search_results=search_results,
            retrieval_path="fast",
            iterations=1,
        )

    def _agentic_path(
        self,
        tools: RetrievalTools,
        metadata_id: str,
        query: str,
        initial_results: list[dict],
        routing_time: float,
        dialect: str,
        top_k: int,
    ) -> RetrievalResult:
        """Multi-pass iterative retrieval with value probing."""

        t1 = time.perf_counter()
        all_results = {r["table_name"]: r for r in initial_results}
        value_matches: dict[str, list[str]] = {}
        iterations = 1
        max_iterations = 3

        # Extract potential filter values from the query
        query_terms = self._extract_terms(query)
        logger.info("retriever.agentic_terms terms=%s", query_terms)

        # Value probing: search for query terms in column values
        for term in query_terms:
            value_hits = tools.search_values_global(term, top_k=5)
            logger.info(
                "retriever.value_probe term='%s' hits=%s",
                term, len(value_hits),
            )
            if value_hits:
                for hit in value_hits:
                    tname = hit.get("table_name", "")
                    if tname and tname not in all_results:
                        all_results[tname] = {
                            "table_name": tname,
                            "score": 0.5,
                            "matched_columns": [hit.get("column_name", "")],
                        }
                    value_matches[term] = [
                        f"{h.get('table_name', '')}.{h.get('column_name', '')}"
                        for h in value_hits
                    ]

        # JSON path search if applicable
        json_hits = tools.json_path_search(query, top_k=5)
        for hit in json_hits:
            tname = hit.get("table_name", "")
            if tname and tname not in all_results:
                all_results[tname] = {
                    "table_name": tname,
                    "score": 0.4,
                    "matched_columns": [hit.get("column_name", "")],
                }

        # Iterative refinement: try synonyms for unmatched terms
        confidence = self._compute_confidence(query, list(all_results.values()))
        logger.info("retriever.agentic_confidence_pre_refine confidence=%.2f tables=%s", confidence, len(all_results))
        while confidence < 0.8 and iterations < max_iterations:
            iterations += 1
            # Reformulate: try individual words, partial terms
            for term in query_terms:
                if term not in value_matches:
                    # Try individual words within multi-word terms
                    for word in term.split():
                        if len(word) >= 3:
                            extra = tools.fts5_search(word, top_k=3)
                            logger.info(
                                "retriever.refine_word word='%s' hits=%s",
                                word, len(extra),
                            )
                            for r in extra:
                                tname = r["table_name"]
                                if tname not in all_results:
                                    all_results[tname] = r
            confidence = self._compute_confidence(query, list(all_results.values()))
            logger.info("retriever.refine_iteration iter=%s confidence=%.2f tables=%s", iterations, confidence, len(all_results))

        # Load full table details
        table_names = list(all_results.keys())[:top_k]

        # Fallback: if no tables found at all, include all tables for small schemas
        if not table_names:
            meta = self._store.get_metadata(metadata_id)
            if meta and len(meta.tables) <= 20:
                logger.info(
                    "retriever.agentic_fallback reason=no_tables_found including_all=%s",
                    len(meta.tables),
                )
                table_names = [t.name for t in meta.tables]
                all_results = {
                    t.name: {"table_name": t.name, "score": 0.1, "matched_columns": []}
                    for t in meta.tables
                }

        tables = self._store.get_tables_by_names(metadata_id, table_names)

        # FK expansion
        fk_tables = set()
        for table in tables:
            for fk in table.foreign_keys:
                if fk.to_table not in table_names:
                    fk_tables.add(fk.to_table)
        if fk_tables:
            fk_details = self._store.get_tables_by_names(metadata_id, list(fk_tables))
            tables.extend(fk_details)
            table_names.extend(list(fk_tables))

        yaml_context = serialize_tables_to_yaml(tables, dialect=dialect)
        assembly_time = (time.perf_counter() - t1) * 1000

        logger.info(
            "retriever.agentic_done iterations=%s tables=%s value_matches=%s",
            iterations, len(table_names), len(value_matches),
        )

        return RetrievalResult(
            yaml_context=yaml_context,
            tables_used=list(set(table_names)),
            token_estimate=len(yaml_context) // 4,
            routing_time_ms=round(routing_time, 2),
            assembly_time_ms=round(assembly_time, 2),
            search_results=list(all_results.values()),
            retrieval_path="agentic",
            iterations=iterations,
            value_matches=value_matches,
        )

    def _compute_confidence(self, query: str, results: list[dict]) -> float:
        """Score retrieval confidence based on match quality."""
        if not results:
            return 0.0

        query_words = set(query.lower().split())
        matched_words = set()

        for r in results:
            tname = r.get("table_name", "").lower()
            for word in query_words:
                if word in tname or tname in word:
                    matched_words.add(word)
            for col in r.get("matched_columns", []):
                col_lower = col.lower()
                for word in query_words:
                    if word in col_lower or col_lower in word:
                        matched_words.add(word)

        # Filter out stop words
        stop_words = {"show", "get", "find", "list", "all", "the", "a", "an",
                      "in", "for", "by", "with", "from", "to", "of", "and",
                      "or", "where", "how", "many", "much", "what", "which"}
        meaningful_words = query_words - stop_words
        if not meaningful_words:
            return 0.9 if results else 0.0

        coverage = len(matched_words & meaningful_words) / len(meaningful_words)
        # Bonus for having multiple matching tables
        table_bonus = min(0.1, len(results) * 0.02)
        return min(1.0, coverage + table_bonus)

    def _has_json_columns(self, tools: RetrievalTools, results: list[dict]) -> bool:
        """Check if any matched tables have JSON/JSONB columns."""
        json_types = {"json", "jsonb", "variant", "object", "struct"}
        for r in results:
            schema = tools.get_table_schema(r["table_name"])
            if schema:
                for col in schema.get("columns", []):
                    if col.get("type", "").lower() in json_types:
                        return True
                    if col.get("json_paths"):
                        return True
        return False

    def _extract_terms(self, query: str) -> list[str]:
        """Extract meaningful search terms from a natural language query."""
        stop_words = {"show", "get", "find", "list", "all", "the", "a", "an",
                      "in", "for", "by", "with", "from", "to", "of", "and",
                      "or", "where", "how", "many", "much", "what", "which",
                      "select", "me", "please", "give", "display", "count",
                      "total", "average", "sum", "each", "every", "per", "is",
                      "are", "was", "were", "that", "this", "those", "these"}
        words = query.lower().split()
        terms = [w for w in words if w not in stop_words and len(w) >= 2]

        # Also extract quoted phrases
        import re
        quoted = re.findall(r'"([^"]+)"', query)
        terms.extend([q.lower() for q in quoted])

        return terms
