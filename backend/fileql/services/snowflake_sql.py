"""Snowflake SQL helpers.

Main purpose: qualify unqualified table names with schema when possible.
"""

from __future__ import annotations

from typing import Iterable

import sqlglot
from sqlglot import exp

from fileql.models.metadata import TableDetail


def qualify_tables_with_schema(sql: str, tables: Iterable[TableDetail]) -> tuple[str, list[str]]:
    """Qualify Snowflake table references as <schema>.<table> when unambiguous.

    If a table name exists in exactly one schema in metadata and the SQL uses it
    without schema, rewrite it.
    """
    name_to_schema: dict[str, set[str]] = {}
    for t in tables:
        if not t.name:
            continue
        schema = t.schema_name or ""
        name_to_schema.setdefault(t.name.lower(), set()).add(schema)

    warnings: list[str] = []

    try:
        parsed = sqlglot.parse_one(sql, read="snowflake")
    except Exception:
        return sql, ["Failed to parse SQL for Snowflake qualification"]

    changed = 0
    for node in parsed.find_all(exp.Table):
        # If schema already present, skip
        if node.args.get("db") is not None:
            continue

        tname = (node.name or "").strip()
        if not tname:
            continue

        schemas = name_to_schema.get(tname.lower(), set())
        # Use only if unique schema and schema is non-empty
        schemas = {s for s in schemas if s}
        if len(schemas) == 1:
            schema = next(iter(schemas))
            node.set("db", exp.to_identifier(schema))
            changed += 1
        elif len(schemas) > 1:
            warnings.append(f"Ambiguous table '{tname}' exists in multiple schemas: {sorted(schemas)}")

    out = parsed.sql(dialect="snowflake")
    if changed:
        warnings.append(f"Qualified {changed} table(s) with schema")
    return out, warnings


def normalize_snowflake_identifiers(sql: str, quote: bool = True, tables: Iterable[TableDetail] | None = None) -> tuple[str, list[str]]:
    """Normalize Snowflake SQL:

    - Convert schema.table.column -> table.column.
    - Fix identifier casing using metadata (if provided).
    - Quote identifiers to handle case sensitivity correctly.
    """
    warnings: list[str] = []
    try:
        parsed = sqlglot.parse_one(sql, read="snowflake")
    except Exception:
        return sql, ["Failed to parse SQL for Snowflake identifier normalization"]

    # Build column map for casing correction: lower -> real_name
    col_map: dict[str, str] = {}
    if tables:
        for t in tables:
            for c in t.columns:
                col_map[c.name.lower()] = c.name

    changed_cols = 0
    for col in parsed.find_all(exp.Column):
        if col.args.get("db") is not None:
            col.set("db", None)
            changed_cols += 1

        # Fix casing and quote columns
        c_node = col.args.get("this")
        if c_node and isinstance(c_node, exp.Identifier):
            c_lower = c_node.name.lower()
            if tables and c_lower in col_map:
                # Found in metadata: use real name and force quote
                real_name = col_map[c_lower]
                if c_node.name != real_name:
                    c_node.set("this", real_name)
                c_node.set("quoted", True)
            elif quote:
                # Fallback: just quote what we have (if quote=True)
                # Only quote if it looks like a column (has table ref) OR we are aggressive?
                # Original logic quoted if table ref exists.
                table_ref = col.args.get("table")
                if table_ref:
                     c_node.set("quoted", True)

    if changed_cols:
        warnings.append(f"Normalized {changed_cols} column reference(s)")

    if quote:
        # Quote table and schema identifiers in FROM/JOIN
        for table in parsed.find_all(exp.Table):
            tname_node = table.args.get("this")
            if tname_node and isinstance(tname_node, exp.Identifier):
                tname_node.set("quoted", True)
            schema_node = table.args.get("db")
            if schema_node and isinstance(schema_node, exp.Identifier):
                schema_node.set("quoted", True)
            # Do NOT quote alias - leave it unquoted
    
    out = parsed.sql(dialect="snowflake")
    return out, warnings
