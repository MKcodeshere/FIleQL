"""Profiler API routes -- schema extraction + value profiling from live DB."""

import asyncio
import time
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fileql.core.security import session_manager
from fileql.core.logging import get_logger
from fileql.models.profiler import ProfileConfig, ProfileJobStatus
from fileql.services.metadata_serializer import serialize_to_yaml
from fileql.storage.metadata_store import metadata_store

router = APIRouter(prefix="/api/v1/profiler", tags=["profiler"])

logger = get_logger("fileql.profiler")

# In-memory job tracking
_jobs: dict[str, dict] = {}


class ProfileStartRequest(BaseModel):
    session_id: str
    profiling_level: str = "basic"  # none, basic, full
    max_sample_values: int = Field(20, ge=1, le=500)
    sample_rows: int = Field(10000, ge=-1)
    include_schemas: list[str] = []
    include_tables: list[str] = []
    exclude_tables: str = ""
    exclude_columns: str = ""
    enrich_with_llm: bool = False
    description_concurrency: int = Field(5, ge=1, le=10)


class ProfileStartResponse(BaseModel):
    job_id: str
    message: str


class ProfileStatusResponse(BaseModel):
    job_id: str
    status: str  # running, completed, error
    total_tables: int = 0
    completed_tables: int = 0
    current_table: str = ""
    phase: str = ""
    metadata_id: str = ""
    error: str = ""
    elapsed_seconds: float = 0
    descriptions_total: int = 0
    descriptions_completed: int = 0


class ProfileDownloadResponse(BaseModel):
    job_id: str
    metadata_id: str
    format: str
    content: str
    table_count: int = 0
    column_count: int = 0


@router.post("/start", response_model=ProfileStartResponse)
async def start_profiling(req: ProfileStartRequest) -> ProfileStartResponse:
    """Start a schema profiling job. Returns immediately with a job_id.

    The profiling runs in the background. Poll /status/{job_id} for progress.
    """
    session = session_manager.get_session(req.session_id)
    if not session or not session.db_credentials:
        raise HTTPException(status_code=400, detail="No active database connection for this session")

    if (session.db_dialect or "") == "snowflake" and session.db_client is None:
        raise HTTPException(
            status_code=400,
            detail="Snowflake session connection is not available. Reconnect and enter a fresh MFA passcode.",
        )

    job_id = str(uuid.uuid4())[:8]

    logger.info(
        "profiler.start job_id=%s session_id=%s dialect=%s level=%s include_tables=%s",
        job_id,
        req.session_id,
        session.db_dialect,
        req.profiling_level,
        len(req.include_tables or []),
    )

    job = {
        "job_id": job_id,
        "status": "running",
        "total_tables": 0,
        "completed_tables": 0,
        "current_table": "",
        "phase": "starting",
        "metadata_id": "",
        "error": "",
        "start_time": time.time(),
    }
    _jobs[job_id] = job

    # Launch profiling in background
    asyncio.create_task(_run_profiling(
        job_id=job_id,
        session_id=req.session_id,
        credentials=session.db_credentials,
        dialect=session.db_dialect or "postgres",
        profiling_level=req.profiling_level,
        max_sample_values=req.max_sample_values,
        sample_rows=req.sample_rows,
        include_schemas=req.include_schemas,
        include_tables=req.include_tables,
        exclude_tables=req.exclude_tables,
        exclude_columns=req.exclude_columns,
        enrich_with_llm=req.enrich_with_llm,
        description_concurrency=req.description_concurrency,
    ))

    return ProfileStartResponse(job_id=job_id, message="Profiling started")


@router.get("/status/{job_id}", response_model=ProfileStatusResponse)
async def get_profiling_status(job_id: str) -> ProfileStatusResponse:
    """Poll profiling job status."""
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")

    elapsed = time.time() - job.get("start_time", time.time())

    return ProfileStatusResponse(
        job_id=job_id,
        status=job["status"],
        total_tables=job["total_tables"],
        completed_tables=job["completed_tables"],
        current_table=job.get("current_table", ""),
        phase=job.get("phase", ""),
        metadata_id=job.get("metadata_id", ""),
        error=job.get("error", ""),
        elapsed_seconds=round(elapsed, 1),
        descriptions_total=job.get("descriptions_total", 0),
        descriptions_completed=job.get("descriptions_completed", 0),
    )


@router.get("/download/{job_id}", response_model=ProfileDownloadResponse)
async def download_profiled_metadata(job_id: str, format: str = "yaml") -> ProfileDownloadResponse:
    """Download the generated metadata files after profiling completes."""
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")

    if job["status"] != "completed":
        raise HTTPException(status_code=400, detail="Profiling not yet completed")

    metadata_id = job.get("metadata_id", "")
    if not metadata_id:
        raise HTTPException(status_code=500, detail="No metadata generated")

    meta = metadata_store.get_metadata(metadata_id)
    if not meta:
        raise HTTPException(status_code=500, detail="Metadata not found in store")

    if format == "yaml":
        content = serialize_to_yaml(meta)
    elif format == "json":
        content = meta.model_dump_json(indent=2)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported format: {format}")

    return ProfileDownloadResponse(
        job_id=job_id,
        metadata_id=metadata_id,
        format=format,
        content=content,
        table_count=meta.table_count,
        column_count=meta.column_count,
    )


# ─── Background task ─────────────────────────────────────────────────────────


async def _run_profiling(
    job_id: str,
    session_id: str,
    credentials: dict,
    dialect: str,
    profiling_level: str,
    max_sample_values: int,
    sample_rows: int,
    include_schemas: list[str],
    include_tables: list[str],
    exclude_tables: str,
    exclude_columns: str,
    enrich_with_llm: bool = False,
    description_concurrency: int = 5,
) -> None:
    """Run the profiling job in the background."""
    from fileql.services.schema_extractor import extract_schema

    job = _jobs[job_id]

    def on_progress(data: dict) -> None:
        job.update(data)
        if data.get("current_table"):
            logger.info(
                "profiler.progress job_id=%s %s/%s table=%s phase=%s",
                job_id,
                job.get("completed_tables", 0),
                job.get("total_tables", 0),
                data.get("current_table"),
                data.get("phase", ""),
            )

    try:
        # If Snowflake, reuse the live session connection to avoid repeated MFA.
        snowflake_conn = None
        if dialect == "snowflake":
            s = session_manager.get_session(session_id)
            if s and s.db_client is not None:
                # Hold the lock for the duration of extraction (same connection)
                s.db_client_lock.acquire()
                snowflake_conn = s.db_client

        metadata = await extract_schema(
            credentials=credentials,
            dialect=dialect,
            profiling_level=profiling_level,
            max_sample_values=max_sample_values,
            sample_rows=sample_rows,
            include_schemas=include_schemas,
            include_tables=include_tables,
            exclude_tables=exclude_tables,
            exclude_columns=exclude_columns,
            snowflake_conn=snowflake_conn,
            progress_cb=on_progress,
        )

        if dialect == "snowflake":
            s = session_manager.get_session(session_id)
            if s:
                try:
                    s.db_client_lock.release()
                except Exception:
                    pass

        # Save to store
        metadata_id = metadata_store.save_metadata(metadata)

        # Make metadata_id available immediately (even during description phase)
        job["metadata_id"] = metadata_id

        # Lock in profiling counts before description phase
        job["completed_tables"] = metadata.table_count
        job["total_tables"] = metadata.table_count

        # LLM description generation (if enabled)
        if enrich_with_llm:
            job["phase"] = "descriptions"
            job["current_table"] = ""

            # Get LLM settings from session, falling back to global defaults
            from fileql.core.config import settings as app_settings

            session = session_manager.get_session(session_id)
            llm_model = ""
            llm_api_key = ""
            llm_provider = ""
            if session:
                llm_model = session.llm_model or ""
                llm_api_key = session.llm_api_key or ""
                llm_provider = session.llm_provider or ""

            # Fallback to global defaults (same pattern as chat endpoint)
            if not llm_model:
                llm_model = app_settings.default_llm_model or ""
            if not llm_api_key:
                llm_api_key = app_settings.default_llm_api_key or ""
            if not llm_provider:
                llm_provider = app_settings.default_llm_provider or ""

            # Normalize litellm model format: "provider/model" if provider is known
            if llm_provider and "/" not in llm_model:
                llm_model = f"{llm_provider}/{llm_model}"

            if llm_model:
                from fileql.services.description_generator import generate_descriptions
                table_names = [t.name for t in metadata.tables]
                job["descriptions_total"] = len(table_names)
                job["descriptions_completed"] = 0

                def on_desc_progress(data: dict) -> None:
                    """Separate callback for descriptions — does NOT overwrite profiling counters."""
                    job["phase"] = "descriptions"
                    job["current_table"] = data.get("current_table", "")
                    job["descriptions_completed"] = data.get("completed_tables", 0)
                    job["descriptions_total"] = data.get("total_tables", len(table_names))

                await generate_descriptions(
                    store=metadata_store,
                    metadata_id=metadata_id,
                    table_names=table_names,
                    llm_model=llm_model,
                    llm_api_key=llm_api_key,
                    concurrency=description_concurrency,
                    progress_cb=on_desc_progress,
                )
                job["descriptions_completed"] = len(table_names)
                logger.info("profiler.descriptions_done job_id=%s tables=%s", job_id, len(table_names))
            else:
                logger.warning("profiler.descriptions_skipped job_id=%s reason=no_llm_config", job_id)

        # Set metadata_id BEFORE marking as completed so that a poll
        # that sees status="completed" always has the metadata_id available.
        job["metadata_id"] = metadata_id
        job["phase"] = "done"
        job["total_tables"] = metadata.table_count
        job["completed_tables"] = metadata.table_count
        job["status"] = "completed"

        logger.info(
            "profiler.completed job_id=%s metadata_id=%s tables=%s columns=%s",
            job_id,
            metadata_id,
            metadata.table_count,
            metadata.column_count,
        )

    except Exception as e:
        if dialect == "snowflake":
            s = session_manager.get_session(session_id)
            if s:
                try:
                    s.db_client_lock.release()
                except Exception:
                    pass
        job["status"] = "error"
        job["error"] = str(e)
        job["phase"] = "error"
        logger.exception("profiler.error job_id=%s error=%s", job_id, str(e))
