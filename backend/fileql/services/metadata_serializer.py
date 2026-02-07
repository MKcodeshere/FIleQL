"""Serialize canonical metadata model to YAML for LLM context.

The LLM always sees YAML -- the paper shows it's 28-60% more token-efficient
than other formats. This serializer produces focused, minimal YAML.
"""

from typing import Any

import yaml

from fileql.models.metadata import DatabaseMetadata, TableDetail


def serialize_to_yaml(meta: DatabaseMetadata) -> str:
    """Serialize full metadata to YAML."""
    data = _metadata_to_dict(meta)
    return yaml.dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True)


def serialize_tables_to_yaml(tables: list[TableDetail], dialect: str = "postgres") -> str:
    """Serialize a subset of tables to YAML -- used for LLM context assembly.

    This produces the focused context that gets sent to the LLM:
    only relevant tables, their columns, FKs, and value profiles.
    """
    data = {"dialect": dialect, "tables": []}
    for table in tables:
        table_dict = _table_to_context_dict(table)
        data["tables"].append(table_dict)
    return yaml.dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True)


def _metadata_to_dict(meta: DatabaseMetadata) -> dict:
    """Convert full metadata to a serializable dict."""
    return {
        "database_name": meta.database_name,
        "dialect": meta.dialect.value,
        "description": meta.description,
        "tables": [_table_to_full_dict(t) for t in meta.tables],
        "glossary": [
            {"term": g.term, "table": g.table, "column": g.column, "description": g.description}
            for g in meta.glossary
        ],
    }


def _table_to_full_dict(table: TableDetail) -> dict:
    """Full table serialization for export."""
    result: dict[str, Any] = {
        "name": table.name,
        "description": table.description,
    }
    if table.schema_name != "public":
        result["schema"] = table.schema_name
    if table.domain:
        result["domain"] = table.domain
    if table.primary_key:
        result["primary_key"] = table.primary_key

    result["columns"] = []
    for col in table.columns:
        col_dict: dict[str, Any] = {
            "name": col.name,
            "type": col.data_type,
        }
        if not col.nullable:
            col_dict["nullable"] = False
        if col.description:
            col_dict["description"] = col.description
        if col.is_primary_key:
            col_dict["pk"] = True
        if col.semantic_type.value != "unknown":
            col_dict["semantic_type"] = col.semantic_type.value
        if col.value_profile:
            vp = col.value_profile
            vp_dict: dict[str, Any] = {}
            if vp.distinct_count is not None:
                vp_dict["distinct_count"] = vp.distinct_count
            if vp.null_percentage is not None:
                vp_dict["null_percentage"] = vp.null_percentage
            if vp.min_value:
                vp_dict["min_value"] = vp.min_value
            if vp.max_value:
                vp_dict["max_value"] = vp.max_value
            if vp.top_values:
                vp_dict["top_values"] = vp.top_values
            if vp.sample_values:
                vp_dict["sample_values"] = vp.sample_values
            if vp.semantic_type.value != "unknown":
                vp_dict["semantic_type"] = vp.semantic_type.value
            if vp.pattern:
                vp_dict["pattern"] = vp.pattern
            if vp_dict:
                col_dict["value_profile"] = vp_dict
        result["columns"].append(col_dict)

    if table.foreign_keys:
        result["foreign_keys"] = [
            {
                "from": fk.from_column,
                "references": f"{fk.to_table}.{fk.to_column}",
                "suggested": fk.is_suggested,
            }
            for fk in table.foreign_keys
        ]

    return result


def _table_to_context_dict(table: TableDetail) -> dict:
    """Minimal table serialization for LLM context -- optimized for tokens.

    Only includes what the LLM needs to generate SQL.
    """
    result: dict[str, Any] = {
        "name": table.name,
    }
    # Snowflake (and non-public schemas elsewhere) often require schema-qualified names.
    if table.schema_name and table.schema_name != "public":
        result["schema"] = table.schema_name
    if table.description:
        result["description"] = table.description

    cols = []
    for col in table.columns:
        col_dict: dict[str, Any] = {
            "name": col.name,
            "type": col.data_type,
        }
        if col.description:
            col_dict["desc"] = col.description
        if col.is_primary_key:
            col_dict["pk"] = True
        if not col.nullable:
            col_dict["not_null"] = True

        # Include value profile if present -- critical for accurate filters
        if col.value_profile:
            vp = col.value_profile
            if vp.top_values:
                # Only include values, not frequencies (save tokens)
                col_dict["values"] = [
                    tv.get("value", "") for tv in vp.top_values[:20]
                    if isinstance(tv, dict)
                ]
            if vp.min_value and vp.max_value:
                col_dict["range"] = f"{vp.min_value} to {vp.max_value}"
            if vp.semantic_type.value != "unknown":
                col_dict["semantic"] = vp.semantic_type.value

        # Include JSON paths for semi-structured columns
        if col.json_paths:
            col_dict["json_paths"] = [
                {
                    "path": jp.path,
                    "type": jp.leaf_type,
                    **({"values": jp.sample_values[:5]} if jp.sample_values else {}),
                }
                for jp in col.json_paths
            ]

        cols.append(col_dict)
    result["columns"] = cols

    if table.primary_key:
        result["pk"] = table.primary_key

    if table.foreign_keys:
        result["fks"] = [
            f"{fk.from_column} -> {fk.to_table}.{fk.to_column}"
            for fk in table.foreign_keys
            if not fk.is_suggested
        ]

    return result
