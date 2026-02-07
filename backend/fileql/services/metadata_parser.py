"""Parse YAML, JSON, and Markdown metadata files into the canonical model.

Regardless of input format, everything normalizes to DatabaseMetadata.
The LLM always sees YAML (best token efficiency per the paper).
"""

import json
import re
from pathlib import Path
from typing import Any

import yaml

from fileql.core.exceptions import MetadataParseError
from fileql.models.metadata import (
    ColumnDetail,
    CrossDomainJoin,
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


def detect_format(filename: str, content: str) -> str:
    """Detect file format from extension or content heuristics."""
    ext = Path(filename).suffix.lower()
    if ext in (".yaml", ".yml"):
        return "yaml"
    if ext == ".json":
        return "json"
    if ext in (".md", ".markdown"):
        return "md"
    if ext == ".toon":
        return "toon"

    # Heuristic: try to detect from content
    stripped = content.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        return "json"
    if stripped.startswith("# ") or stripped.startswith("## "):
        return "md"
    # Default to YAML
    return "yaml"


def parse_metadata_file(filename: str, content: str) -> DatabaseMetadata:
    """Parse a metadata file into the canonical model.

    Supports YAML, JSON, and Markdown formats.
    """
    fmt = detect_format(filename, content)

    if fmt == "yaml":
        return _parse_yaml(filename, content)
    elif fmt == "json":
        return _parse_json(filename, content)
    elif fmt == "md":
        return _parse_markdown(filename, content)
    elif fmt == "toon":
        return _parse_toon(filename, content)
    else:
        raise MetadataParseError(f"Unsupported format: {fmt}", filename)


# ─── YAML Parser ─────────────────────────────────────────────────────────────


def _parse_yaml(filename: str, content: str) -> DatabaseMetadata:
    """Parse YAML metadata file."""
    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as e:
        raise MetadataParseError(str(e), filename)

    if not isinstance(data, dict):
        raise MetadataParseError("Expected a YAML mapping at root level", filename)

    return _build_metadata_from_dict(data, "yaml")


# ─── JSON Parser ─────────────────────────────────────────────────────────────


def _parse_json(filename: str, content: str) -> DatabaseMetadata:
    """Parse JSON metadata file."""
    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        raise MetadataParseError(str(e), filename)

    if not isinstance(data, dict):
        raise MetadataParseError("Expected a JSON object at root level", filename)

    return _build_metadata_from_dict(data, "json")


# ─── Markdown Parser ─────────────────────────────────────────────────────────


def _parse_markdown(filename: str, content: str) -> DatabaseMetadata:
    """Parse Markdown metadata file.

    Expected format:
    # Database: my_db
    Dialect: postgres
    Description: ...

    ## Table: customers
    Description: ...

    | Column | Type | Nullable | Description |
    |--------|------|----------|-------------|
    | id     | INT  | NO       | Primary key |
    """
    try:
        return _parse_md_content(content)
    except Exception as e:
        raise MetadataParseError(str(e), filename)


def _parse_md_content(content: str) -> DatabaseMetadata:
    """Parse structured markdown content into metadata."""
    lines = content.split("\n")
    metadata = DatabaseMetadata(format_source="md")
    current_table: dict[str, Any] | None = None
    in_column_table = False
    column_headers: list[str] = []

    for line in lines:
        stripped = line.strip()

        # Database header
        if stripped.startswith("# Database:") or stripped.startswith("# "):
            db_name = stripped.split(":", 1)[-1].strip() if ":" in stripped else stripped[2:].strip()
            metadata.database_name = db_name
            continue

        # Dialect
        if stripped.lower().startswith("dialect:"):
            dialect_str = stripped.split(":", 1)[1].strip().lower()
            try:
                metadata.dialect = Dialect(dialect_str)
            except ValueError:
                pass
            continue

        # Description at database level
        if stripped.lower().startswith("description:") and current_table is None:
            metadata.description = stripped.split(":", 1)[1].strip()
            continue

        # Table header
        if stripped.startswith("## Table:") or stripped.startswith("## "):
            # Save previous table
            if current_table:
                _finalize_md_table(current_table, metadata)

            table_name = stripped.split(":", 1)[-1].strip() if ":" in stripped else stripped[3:].strip()
            current_table = {"name": table_name, "description": "", "columns": [], "foreign_keys": []}
            in_column_table = False
            column_headers = []
            continue

        # Table description
        if current_table and stripped.lower().startswith("description:"):
            current_table["description"] = stripped.split(":", 1)[1].strip()
            continue

        # Markdown table header
        if current_table and "|" in stripped and not in_column_table:
            cells = [c.strip() for c in stripped.split("|") if c.strip()]
            if cells and any(h.lower() in ("column", "name", "col") for h in cells):
                column_headers = [h.lower() for h in cells]
                in_column_table = True
                continue

        # Separator row
        if in_column_table and stripped.replace("|", "").replace("-", "").replace(" ", "") == "":
            continue

        # Column row
        if in_column_table and "|" in stripped:
            cells = [c.strip() for c in stripped.split("|") if c.strip()]
            if cells and len(cells) >= 2:
                col = _parse_md_column_row(cells, column_headers)
                if col:
                    current_table["columns"].append(col)
            continue

        # End of table block
        if in_column_table and not stripped:
            in_column_table = False

        # FK lines
        if current_table and stripped.lower().startswith("fk:"):
            fk = _parse_md_fk(stripped)
            if fk:
                current_table["foreign_keys"].append(fk)

    # Save last table
    if current_table:
        _finalize_md_table(current_table, metadata)

    return metadata


def _parse_md_column_row(cells: list[str], headers: list[str]) -> ColumnDetail | None:
    """Parse a single column row from a markdown table."""
    if not cells:
        return None

    col = ColumnDetail(name=cells[0], data_type=cells[1] if len(cells) > 1 else "TEXT")

    for i, header in enumerate(headers):
        if i >= len(cells):
            break
        val = cells[i]
        if header in ("nullable", "null"):
            col.nullable = val.lower() not in ("no", "false", "not null")
        elif header in ("description", "desc"):
            col.description = val
        elif header in ("pk", "primary_key", "primary key"):
            col.is_primary_key = val.lower() in ("yes", "true", "pk")
        elif header in ("default", "default_value"):
            col.default_value = val if val.lower() != "null" else None

    return col


def _parse_md_fk(line: str) -> ForeignKey | None:
    """Parse FK: from_col -> target_table.target_col"""
    match = re.match(r"FK:\s*(\w+)\s*->\s*(\w+)\.(\w+)", line, re.IGNORECASE)
    if match:
        return ForeignKey(
            from_column=match.group(1),
            to_table=match.group(2),
            to_column=match.group(3),
        )
    return None


def _finalize_md_table(table_dict: dict, metadata: DatabaseMetadata) -> None:
    """Convert parsed markdown table dict into TableDetail and add to metadata."""
    columns = table_dict.get("columns", [])
    pk_cols = [c.name for c in columns if c.is_primary_key]

    table = TableDetail(
        name=table_dict["name"],
        description=table_dict.get("description", ""),
        columns=columns,
        primary_key=pk_cols,
        foreign_keys=table_dict.get("foreign_keys", []),
    )

    metadata.tables.append(table)
    metadata.tables_summary.append(
        TableSummary(
            name=table.name,
            description=table.description,
            column_count=len(columns),
        )
    )


# ─── TOON Parser ─────────────────────────────────────────────────────────────


def _parse_toon(filename: str, content: str) -> DatabaseMetadata:
    """Parse TOON (Token-Oriented Object Notation) metadata.

    TOON uses abbreviated keywords: TABLE, COL, FK, PK
    Example:
        TABLE customers "Customer records"
        COL id INT PK "Customer ID"
        COL name VARCHAR "Full name"
        FK orders.customer_id -> customers.id
    """
    metadata = DatabaseMetadata(format_source="toon")
    current_table: TableDetail | None = None

    for line in content.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("//") or stripped.startswith("#"):
            continue

        parts = stripped.split(None, 1)
        keyword = parts[0].upper() if parts else ""

        if keyword == "DB":
            metadata.database_name = _extract_toon_value(stripped[2:].strip())
        elif keyword == "DIALECT":
            try:
                metadata.dialect = Dialect(parts[1].strip().lower() if len(parts) > 1 else "postgres")
            except ValueError:
                pass
        elif keyword == "TABLE":
            if current_table:
                metadata.tables.append(current_table)
                metadata.tables_summary.append(
                    TableSummary(name=current_table.name, description=current_table.description, column_count=len(current_table.columns))
                )
            rest = stripped[5:].strip()
            name, desc = _split_toon_name_desc(rest)
            current_table = TableDetail(name=name, description=desc)
        elif keyword == "COL" and current_table:
            col = _parse_toon_col(stripped[3:].strip())
            if col:
                current_table.columns.append(col)
                if col.is_primary_key:
                    current_table.primary_key.append(col.name)
        elif keyword == "FK" and current_table:
            fk = _parse_toon_fk(stripped[2:].strip())
            if fk:
                current_table.foreign_keys.append(fk)

    if current_table:
        metadata.tables.append(current_table)
        metadata.tables_summary.append(
            TableSummary(name=current_table.name, description=current_table.description, column_count=len(current_table.columns))
        )

    return metadata


def _extract_toon_value(s: str) -> str:
    """Extract a quoted or unquoted value from TOON."""
    if s.startswith('"') and s.endswith('"'):
        return s[1:-1]
    return s.split()[0] if s else ""


def _split_toon_name_desc(s: str) -> tuple[str, str]:
    """Split 'name "description"' into (name, description)."""
    match = re.match(r'(\S+)\s+"([^"]*)"', s)
    if match:
        return match.group(1), match.group(2)
    return s.split()[0] if s else "", ""


def _parse_toon_col(s: str) -> ColumnDetail | None:
    """Parse: name TYPE [PK] [NULL] ["description"]"""
    match = re.match(r'(\S+)\s+(\S+)(.*)', s)
    if not match:
        return None

    name, dtype, rest = match.group(1), match.group(2), match.group(3).strip()
    is_pk = "PK" in rest.upper()
    nullable = "NULL" in rest.upper() and "NOT NULL" not in rest.upper()

    desc_match = re.search(r'"([^"]*)"', rest)
    desc = desc_match.group(1) if desc_match else ""

    return ColumnDetail(
        name=name,
        data_type=dtype,
        is_primary_key=is_pk,
        nullable=nullable,
        description=desc,
    )


def _parse_toon_fk(s: str) -> ForeignKey | None:
    """Parse: from_col -> table.col"""
    match = re.match(r'(\S+)\s*->\s*(\S+)\.(\S+)', s)
    if match:
        return ForeignKey(
            from_column=match.group(1),
            to_table=match.group(2),
            to_column=match.group(3),
        )
    return None


# ─── Shared dict->model builder ──────────────────────────────────────────────


def _build_metadata_from_dict(data: dict, format_source: str) -> DatabaseMetadata:
    """Build DatabaseMetadata from a parsed dict (YAML or JSON)."""

    # Normalize keys to lowercase
    data = {k.lower().replace("-", "_"): v for k, v in data.items()}

    # Parse dialect
    dialect = Dialect.POSTGRES
    if "dialect" in data:
        try:
            dialect = Dialect(str(data["dialect"]).lower())
        except ValueError:
            pass

    # Parse tables
    tables: list[TableDetail] = []
    tables_summary: list[TableSummary] = []

    raw_tables = data.get("tables", [])
    if isinstance(raw_tables, list):
        for raw_table in raw_tables:
            if isinstance(raw_table, dict):
                table = _parse_table_dict(raw_table)
                tables.append(table)
                tables_summary.append(
                    TableSummary(
                        name=table.name,
                        schema_name=table.schema_name,
                        description=table.description,
                        domain=table.domain,
                        column_count=len(table.columns),
                    )
                )

    # Parse glossary
    glossary: list[GlossaryEntry] = []
    for entry in data.get("glossary", []):
        if isinstance(entry, dict):
            glossary.append(
                GlossaryEntry(
                    term=entry.get("term", ""),
                    table=entry.get("table", ""),
                    column=entry.get("column", ""),
                    description=entry.get("description", ""),
                )
            )

    # Parse domains
    domains = data.get("domains", [])
    if isinstance(domains, list):
        domains = [str(d) for d in domains]

    return DatabaseMetadata(
        database_name=str(data.get("database_name", data.get("database", data.get("name", "")))),
        dialect=dialect,
        description=str(data.get("description", "")),
        domains=domains,
        tables_summary=tables_summary,
        glossary=glossary,
        tables=tables,
        format_source=format_source,
        generated_by=str(data.get("generated_by", "manual")),
        profiling_level=str(data.get("profiling_level", "")),
    )


def _parse_table_dict(data: dict) -> TableDetail:
    """Parse a single table from dict."""
    data = {k.lower().replace("-", "_"): v for k, v in data.items()}

    columns: list[ColumnDetail] = []
    for col_data in data.get("columns", []):
        if isinstance(col_data, dict):
            columns.append(_parse_column_dict(col_data))

    foreign_keys: list[ForeignKey] = []
    for fk_data in data.get("foreign_keys", data.get("fks", [])):
        if isinstance(fk_data, dict):
            foreign_keys.append(
                ForeignKey(
                    from_column=fk_data.get("from_column", fk_data.get("from", "")),
                    to_table=fk_data.get("to_table", fk_data.get("references", fk_data.get("to", "")).split(".")[0]),
                    to_column=fk_data.get("to_column", fk_data.get("references", fk_data.get("to", "")).split(".")[-1]),
                    is_suggested=fk_data.get("is_suggested", fk_data.get("suggested", False)),
                )
            )

    indexes: list[IndexInfo] = []
    for idx_data in data.get("indexes", []):
        if isinstance(idx_data, dict):
            indexes.append(
                IndexInfo(
                    name=idx_data.get("name", ""),
                    columns=idx_data.get("columns", []),
                    is_unique=idx_data.get("is_unique", idx_data.get("unique", False)),
                )
            )

    pk = data.get("primary_key", data.get("pk", []))
    if isinstance(pk, str):
        pk = [pk]

    return TableDetail(
        name=data.get("name", ""),
        schema_name=data.get("schema_name", data.get("schema", "public")),
        description=data.get("description", ""),
        domain=data.get("domain", ""),
        columns=columns,
        primary_key=pk,
        foreign_keys=foreign_keys,
        indexes=indexes,
        row_count=data.get("row_count", None),
        common_query_patterns=data.get("common_query_patterns", []),
    )


def _parse_column_dict(data: dict) -> ColumnDetail:
    """Parse a single column from dict."""
    data = {k.lower().replace("-", "_"): v for k, v in data.items()}

    # Parse value profile if present
    vp_data = data.get("value_profile", data.get("values", data.get("profile", None)))
    value_profile = None
    if isinstance(vp_data, dict):
        vp_data = {k.lower().replace("-", "_"): v for k, v in vp_data.items()}
        sem_type = SemanticType.UNKNOWN
        if "semantic_type" in vp_data:
            try:
                sem_type = SemanticType(vp_data["semantic_type"])
            except ValueError:
                pass

        value_profile = ValueProfile(
            distinct_count=vp_data.get("distinct_count"),
            null_percentage=vp_data.get("null_percentage"),
            min_value=str(vp_data["min_value"]) if "min_value" in vp_data else None,
            max_value=str(vp_data["max_value"]) if "max_value" in vp_data else None,
            top_values=vp_data.get("top_values", []),
            sample_values=[str(v) for v in vp_data.get("sample_values", [])],
            semantic_type=sem_type,
            pattern=vp_data.get("pattern"),
            avg_length=vp_data.get("avg_length"),
        )

    sem_type = SemanticType.UNKNOWN
    if "semantic_type" in data:
        try:
            sem_type = SemanticType(data["semantic_type"])
        except ValueError:
            pass

    # Parse JSON paths if present
    json_paths: list[JsonPathInfo] = []
    raw_jp = data.get("json_paths", [])
    if isinstance(raw_jp, list):
        for jp_item in raw_jp:
            if isinstance(jp_item, dict):
                json_paths.append(JsonPathInfo(
                    path=jp_item.get("path", ""),
                    leaf_type=jp_item.get("type", jp_item.get("leaf_type", "string")),
                    sample_values=[str(v) for v in jp_item.get("values", jp_item.get("sample_values", []))],
                    distinct_count=jp_item.get("distinct_count"),
                ))

    return ColumnDetail(
        name=data.get("name", ""),
        data_type=data.get("data_type", data.get("type", "TEXT")),
        nullable=data.get("nullable", True),
        default_value=data.get("default_value", data.get("default", None)),
        description=data.get("description", ""),
        is_primary_key=data.get("is_primary_key", data.get("pk", False)),
        semantic_type=sem_type,
        value_profile=value_profile,
        json_paths=json_paths,
    )
