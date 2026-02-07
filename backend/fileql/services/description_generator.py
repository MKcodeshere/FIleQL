"""Parallel LLM description generator for tables and columns.

Batch strategy: one LLM call per table with schema + sample rows.
Parallelism via asyncio.gather with semaphore for concurrency control.
"""

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Callable

from fileql.core.logging import get_logger
from fileql.services.llm_router import call_llm
from fileql.storage.metadata_store import MetadataStore

logger = get_logger("fileql.description_gen")

ProgressCallback = Callable[[dict], None] | None

_DESCRIPTION_PROMPT = """Given this database table schema and sample data, generate concise descriptions for the table and each column. Focus on business meaning, not data types.

Table: {table_name}
Columns:
{column_defs}

Sample rows ({sample_count}):
{sample_rows}

Respond as JSON only (no markdown):
{{"table_description": "...", "columns": {{"column_name": "description", ...}}}}"""


@dataclass
class TableDescriptions:
    """Descriptions generated for a single table."""
    table_name: str
    table_description: str
    column_descriptions: dict[str, str]


async def generate_descriptions(
    store: MetadataStore,
    metadata_id: str,
    table_names: list[str],
    llm_model: str,
    llm_api_key: str,
    concurrency: int = 5,
    progress_cb: ProgressCallback = None,
) -> list[TableDescriptions]:
    """Generate LLM descriptions for tables in parallel.

    Args:
        store: Metadata store to read schema and update descriptions.
        metadata_id: Which metadata set to enrich.
        table_names: Tables to describe (empty = all).
        llm_model: LLM model identifier for litellm.
        llm_api_key: API key for the LLM provider.
        concurrency: Max parallel LLM calls.
        progress_cb: Optional progress callback.

    Returns:
        List of generated descriptions per table.
    """
    sem = asyncio.Semaphore(concurrency)
    results: list[TableDescriptions] = []
    total = len(table_names)

    async def _describe_one(idx: int, table_name: str) -> TableDescriptions | None:
        async with sem:
            if progress_cb:
                progress_cb({
                    "phase": "descriptions",
                    "current_table": table_name,
                    "completed_tables": idx,
                    "total_tables": total,
                })

            try:
                table = store.get_table(metadata_id, table_name)
                if not table:
                    logger.warning("description_gen.table_not_found table=%s", table_name)
                    return None

                # Build column definitions
                col_defs = []
                for col in table.columns:
                    parts = [f"  - {col.name}: {col.data_type}"]
                    if col.is_primary_key:
                        parts.append("(PK)")
                    if not col.nullable:
                        parts.append("NOT NULL")
                    col_defs.append(" ".join(parts))

                # Build sample rows from value profiles
                sample_rows_text = _build_sample_rows(table)

                prompt = _DESCRIPTION_PROMPT.format(
                    table_name=table_name,
                    column_defs="\n".join(col_defs),
                    sample_count=min(3, len(sample_rows_text.split("\n"))),
                    sample_rows=sample_rows_text or "(no sample data available)",
                )

                response = await call_llm(
                    model=llm_model,
                    api_key=llm_api_key,
                    system_prompt="You generate concise database metadata descriptions. Respond only with valid JSON.",
                    user_prompt=prompt,
                    temperature=0.0,
                    max_tokens=1024,
                    timeout=30,
                )

                content = (response.get("content") or "").strip()
                # Strip markdown code blocks
                if content.startswith("```"):
                    import re
                    content = re.sub(r"^```(?:json)?\s*\n?", "", content)
                    content = re.sub(r"\n?```\s*$", "", content)

                data = json.loads(content)

                desc = TableDescriptions(
                    table_name=table_name,
                    table_description=data.get("table_description", ""),
                    column_descriptions=data.get("columns", {}),
                )

                # Update store
                if desc.table_description:
                    store.update_table_description(metadata_id, table_name, desc.table_description)
                for col_name, col_desc in desc.column_descriptions.items():
                    if col_desc:
                        store.update_column_description(metadata_id, table_name, col_name, col_desc)

                logger.info(
                    "description_gen.done table=%s cols_described=%s",
                    table_name, len(desc.column_descriptions),
                )
                return desc

            except Exception as e:
                logger.warning("description_gen.failed table=%s error=%s", table_name, str(e))
                return None

    tasks = [_describe_one(i, name) for i, name in enumerate(table_names)]
    raw_results = await asyncio.gather(*tasks, return_exceptions=True)

    for r in raw_results:
        if isinstance(r, TableDescriptions):
            results.append(r)

    # Rebuild FTS index once after all updates
    store._rebuild_fts_index(metadata_id)

    if progress_cb:
        progress_cb({
            "phase": "descriptions",
            "current_table": "",
            "completed_tables": total,
            "total_tables": total,
        })

    logger.info(
        "description_gen.completed metadata_id=%s tables=%s/%s",
        metadata_id, len(results), total,
    )
    return results


def _build_sample_rows(table: Any) -> str:
    """Build sample row text from column value profiles."""
    # Collect sample/top values per column to construct pseudo-rows
    col_samples: dict[str, list[str]] = {}
    max_rows = 3

    for col in table.columns:
        vals: list[str] = []
        if col.value_profile:
            if col.value_profile.top_values:
                vals = [
                    str(tv.get("value", ""))
                    for tv in col.value_profile.top_values[:max_rows]
                    if isinstance(tv, dict)
                ]
            elif col.value_profile.sample_values:
                vals = [str(v) for v in col.value_profile.sample_values[:max_rows]]
        col_samples[col.name] = vals

    if not any(col_samples.values()):
        return ""

    # Build tabular sample
    headers = list(col_samples.keys())
    rows = []
    for i in range(max_rows):
        row = []
        for h in headers:
            vals = col_samples.get(h, [])
            row.append(vals[i] if i < len(vals) else "NULL")
        rows.append(" | ".join(row))

    return " | ".join(headers) + "\n" + "\n".join(rows)
