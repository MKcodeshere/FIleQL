"""Metadata API routes -- upload, validate, CRUD, export."""

from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from fileql.core.exceptions import MetadataParseError, MetadataValidationError
from fileql.services.metadata_parser import parse_metadata_file
from fileql.services.metadata_serializer import serialize_to_yaml
from fileql.storage.metadata_store import metadata_store

router = APIRouter(prefix="/api/v1/metadata", tags=["metadata"])


class UploadResponse(BaseModel):
    metadata_id: str
    database_name: str
    dialect: str
    table_count: int
    column_count: int
    relationship_count: int
    format_source: str
    warnings: list[str] = []


class ValidationReport(BaseModel):
    valid: bool
    table_count: int
    column_count: int
    columns_with_description: int
    columns_with_profile: int
    foreign_key_count: int
    warnings: list[str] = []
    errors: list[str] = []


class TableListItem(BaseModel):
    name: str
    schema_name: str
    description: str
    domain: str
    column_count: int
    has_value_profiles: bool
    foreign_key_count: int


class UpdateDescriptionRequest(BaseModel):
    description: str


class UpdateColumnDescriptionRequest(BaseModel):
    column_name: str
    description: str


class ConfirmRelationshipRequest(BaseModel):
    from_column: str


# ─── Upload ──────────────────────────────────────────────────────────────────


@router.post("/upload", response_model=UploadResponse)
async def upload_metadata(files: list[UploadFile] = File(...)) -> UploadResponse:
    """Upload one or more metadata files (YAML, JSON, MD, TOON).

    Files are parsed, validated, merged into a single DatabaseMetadata,
    persisted to SQLite, and the FTS5 search index is built.
    """
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    from fileql.models.metadata import DatabaseMetadata

    merged = DatabaseMetadata()
    warnings: list[str] = []

    for upload_file in files:
        content = await upload_file.read()
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=422,
                detail=f"File '{upload_file.filename}' is not valid UTF-8 text",
            )

        try:
            parsed = parse_metadata_file(upload_file.filename or "unknown", text)
        except MetadataParseError as e:
            raise HTTPException(status_code=422, detail=e.message)

        # Merge into combined metadata
        if parsed.database_name and not merged.database_name:
            merged.database_name = parsed.database_name
        if parsed.dialect and merged.dialect.value == "postgres":
            merged.dialect = parsed.dialect
        if parsed.description and not merged.description:
            merged.description = parsed.description
        merged.format_source = parsed.format_source

        merged.tables.extend(parsed.tables)
        merged.tables_summary.extend(parsed.tables_summary)
        merged.glossary.extend(parsed.glossary)
        merged.domains.extend(parsed.domains)

    # Validate: check for duplicate table names
    table_names = [t.name for t in merged.tables]
    duplicates = set(n for n in table_names if table_names.count(n) > 1)
    if duplicates:
        warnings.append(f"Duplicate table names found: {', '.join(duplicates)}")

    # Check for missing descriptions
    total_cols = sum(len(t.columns) for t in merged.tables)
    cols_no_desc = sum(
        1 for t in merged.tables for c in t.columns if not c.description
    )
    if cols_no_desc > 0:
        warnings.append(
            f"{cols_no_desc} of {total_cols} columns have no description (accuracy may be lower)"
        )

    # Check for missing value profiles
    cols_no_profile = sum(
        1 for t in merged.tables for c in t.columns if c.value_profile is None
    )
    if cols_no_profile == total_cols and total_cols > 0:
        warnings.append(
            "No value profiles found. Connect to your database to generate them for better accuracy."
        )

    # Persist
    metadata_id = metadata_store.save_metadata(merged)

    return UploadResponse(
        metadata_id=metadata_id,
        database_name=merged.database_name,
        dialect=merged.dialect.value,
        table_count=merged.table_count,
        column_count=merged.column_count,
        relationship_count=merged.relationship_count,
        format_source=merged.format_source,
        warnings=warnings,
    )


# ─── Read ────────────────────────────────────────────────────────────────────


@router.get("/sets")
async def list_metadata_sets() -> list[dict]:
    """List all uploaded metadata sets."""
    return metadata_store.list_metadata_sets()


@router.get("/stats/{metadata_id}")
async def get_metadata_stats(metadata_id: str) -> dict:
    """Get coverage statistics for a metadata set."""
    stats = metadata_store.get_metadata_stats(metadata_id)
    if not stats:
        raise HTTPException(status_code=404, detail="Metadata set not found")
    return stats


@router.get("/tables/{metadata_id}")
async def list_tables(metadata_id: str) -> list[TableListItem]:
    """List all tables in a metadata set with summary info."""
    meta = metadata_store.get_metadata(metadata_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Metadata set not found")

    result = []
    for table in meta.tables:
        has_profiles = any(c.value_profile is not None for c in table.columns)
        result.append(
            TableListItem(
                name=table.name,
                schema_name=table.schema_name,
                description=table.description,
                domain=table.domain,
                column_count=len(table.columns),
                has_value_profiles=has_profiles,
                foreign_key_count=len(table.foreign_keys),
            )
        )
    return result


@router.get("/tables/{metadata_id}/{table_name}")
async def get_table_detail(metadata_id: str, table_name: str) -> dict:
    """Get full table detail including columns and value profiles."""
    table = metadata_store.get_table(metadata_id, table_name)
    if not table:
        raise HTTPException(status_code=404, detail=f"Table '{table_name}' not found")
    return table.model_dump()


# ─── Update ──────────────────────────────────────────────────────────────────


@router.patch("/tables/{metadata_id}/{table_name}/description")
async def update_table_description(
    metadata_id: str, table_name: str, req: UpdateDescriptionRequest
) -> dict:
    """Update a table's description."""
    metadata_store.update_table_description(metadata_id, table_name, req.description)
    return {"success": True}


@router.patch("/tables/{metadata_id}/{table_name}/column-description")
async def update_column_description(
    metadata_id: str, table_name: str, req: UpdateColumnDescriptionRequest
) -> dict:
    """Update a column's description."""
    metadata_store.update_column_description(
        metadata_id, table_name, req.column_name, req.description
    )
    return {"success": True}


@router.post("/tables/{metadata_id}/{table_name}/confirm-relationship")
async def confirm_relationship(
    metadata_id: str, table_name: str, req: ConfirmRelationshipRequest
) -> dict:
    """Confirm a suggested relationship."""
    metadata_store.confirm_relationship(metadata_id, table_name, req.from_column)
    return {"success": True}


# ─── Approval ────────────────────────────────────────────────────────────────


@router.post("/{metadata_id}/approve")
async def approve_metadata(metadata_id: str) -> dict:
    """Approve a metadata set. Stores the final YAML snapshot."""
    meta = metadata_store.get_metadata(metadata_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Metadata set not found")

    success = metadata_store.approve_metadata(metadata_id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to approve metadata")

    # Ensure FTS index is built for chat retrieval
    metadata_store._rebuild_fts_index(metadata_id)

    return {"success": True, "metadata_id": metadata_id}


@router.get("/{metadata_id}/approval-status")
async def get_approval_status(metadata_id: str) -> dict:
    """Check if metadata has been approved."""
    status = metadata_store.get_approval_status(metadata_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Metadata set not found")
    return status


# ─── Export ──────────────────────────────────────────────────────────────────


@router.get("/export/{metadata_id}")
async def export_metadata(metadata_id: str, format: str = "yaml") -> dict:
    """Export metadata in the specified format."""
    meta = metadata_store.get_metadata(metadata_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Metadata set not found")

    if format == "yaml":
        content = serialize_to_yaml(meta)
    elif format == "json":
        content = meta.model_dump_json(indent=2)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported format: {format}")

    return {"format": format, "content": content}


# ─── Admin ───────────────────────────────────────────────────────────────────


@router.post("/admin/rebuild-fts")
async def rebuild_fts_indexes() -> dict:
    """Rebuild all FTS5 search indexes. Use after DB migrations or to fix corrupted indexes."""
    count = metadata_store.rebuild_all_fts_indexes()
    return {"success": True, "rebuilt_count": count}


# ─── Delete ──────────────────────────────────────────────────────────────────


@router.delete("/{metadata_id}")
async def delete_metadata(metadata_id: str) -> dict:
    """Delete a metadata set."""
    metadata_store.delete_metadata(metadata_id)
    return {"success": True}


@router.get("/sets/grouped")
async def get_metadata_grouped() -> dict:
    """Get all metadata sets grouped by dialect for management UI."""
    sets = metadata_store.list_metadata_sets()
    grouped: dict[str, list[dict[str, Any]]] = {}
    
    for s in sets:
        dialect = s.get("dialect", "unknown")
        if dialect not in grouped:
            grouped[dialect] = []
        grouped[dialect].append({
            "id": s.get("id"),
            "database_name": s.get("database_name"),
            "table_count": s.get("table_count", 0),
            "created_at": s.get("created_at"),
            "approved": s.get("approved", False),
        })
    
    return {"grouped": grouped}


@router.delete("/dialect/{dialect}")
async def delete_metadata_by_dialect(dialect: str) -> dict:
    """Delete all metadata sets for a specific dialect."""
    sets = metadata_store.list_metadata_sets()
    deleted_count = 0
    
    for s in sets:
        if s.get("dialect", "").lower() == dialect.lower():
            metadata_store.delete_metadata(s["id"])
            deleted_count += 1
    
    return {"success": True, "deleted_count": deleted_count}

