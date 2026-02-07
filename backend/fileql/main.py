"""FileQL -- FastAPI application entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
import uuid
import time

from fileql.core.config import ensure_data_dir, settings
from fileql.core.exceptions import FileQLError
from fileql.core.logging import configure_logging, get_logger


logger = get_logger("fileql")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown."""
    # Startup
    configure_logging()
    ensure_data_dir()
    logger.info("FileQL v%s starting...", settings.app_version)
    logger.info("Data directory: %s", str(settings.data_dir.resolve()))
    logger.info("CORS origins: %s", settings.cors_origins)
    yield
    # Shutdown
    from fileql.storage.metadata_store import metadata_store
    metadata_store.close()
    logger.info("FileQL shutting down.")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="File-based Text-to-SQL engine. Bring your metadata, ask your database.",
    lifespan=lifespan,
)


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())[:8]
        start = time.perf_counter()
        response = None
        try:
            response = await call_next(request)
            response.headers["x-request-id"] = request_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            status = response.status_code if response is not None else "n/a"
            logger.info(
                "request_id=%s method=%s path=%s status=%s duration_ms=%s",
                request_id,
                request.method,
                request.url.path,
                status,
                duration_ms,
            )
        # If an exception occurs, FastAPI will handle the response.


app.add_middleware(RequestLogMiddleware)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Global exception handler for FileQLError
@app.exception_handler(FileQLError)
async def fileql_error_handler(request: Request, exc: FileQLError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message},
    )


# ─── Routes ──────────────────────────────────────────────────────────────────

from fileql.api.routes.metadata import router as metadata_router
from fileql.api.routes.settings import router as settings_router
from fileql.api.routes.chat import router as chat_router
from fileql.api.routes.connections import router as connections_router
from fileql.api.routes.profiler import router as profiler_router

app.include_router(metadata_router)
app.include_router(settings_router)
app.include_router(chat_router)
app.include_router(connections_router)
app.include_router(profiler_router)


# ─── Health ──────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "app": settings.app_name,
        "version": settings.app_version,
    }


@app.get("/")
async def root():
    return {
        "app": settings.app_name,
        "version": settings.app_version,
        "docs": "/docs",
        "description": "File-based Text-to-SQL engine",
    }
