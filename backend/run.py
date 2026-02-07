"""Run FileQL backend server."""

import os

import uvicorn

if __name__ == "__main__":
    reload_enabled = os.getenv("FILEQL_RELOAD", "false").lower() == "true"
    uvicorn.run(
        "fileql.main:app",
        host="0.0.0.0",
        port=8000,
        reload=reload_enabled,
        log_level="info",
    )
