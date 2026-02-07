"""Settings API routes -- LLM provider configuration."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fileql.core.config import settings
from fileql.core.security import session_manager

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


class LLMSettings(BaseModel):
    provider: str = ""  # e.g., "openai", "anthropic", "google", "ollama"
    model: str = ""  # e.g., "gpt-4o", "claude-sonnet-4-20250514", "gemini-2.5-pro"
    api_key: str = ""
    session_id: str = ""


class LLMSettingsResponse(BaseModel):
    provider: str
    model: str
    has_api_key: bool
    session_id: str


class LLMTestResponse(BaseModel):
    success: bool
    message: str
    model_used: str = ""


class SettingsResponse(BaseModel):
    llm: LLMSettingsResponse
    metadata_sets: int
    active_sessions: int


@router.get("", response_model=SettingsResponse)
async def get_settings() -> SettingsResponse:
    """Get current settings."""
    from fileql.storage.metadata_store import metadata_store

    sets = metadata_store.list_metadata_sets()

    return SettingsResponse(
        llm=LLMSettingsResponse(
            provider=settings.default_llm_provider,
            model=settings.default_llm_model,
            has_api_key=bool(settings.default_llm_api_key),
            session_id="",
        ),
        metadata_sets=len(sets),
        active_sessions=session_manager.active_count,
    )


@router.put("/llm")
async def update_llm_settings(req: LLMSettings) -> dict:
    """Update LLM provider settings.

    If session_id is provided, settings are stored in the session (ephemeral).
    Otherwise, stored as global defaults.
    """
    if req.session_id:
        session = session_manager.get_session(req.session_id)
        if not session:
            session = session_manager.create_session()

        session.llm_provider = req.provider
        session.llm_model = req.model
        session.llm_api_key = req.api_key

        return {
            "success": True,
            "session_id": session.session_id,
            "message": "LLM settings saved to session",
        }
    else:
        # Update global defaults (in-memory only, lost on restart)
        settings.default_llm_provider = req.provider
        settings.default_llm_model = req.model
        settings.default_llm_api_key = req.api_key

        return {
            "success": True,
            "message": "LLM settings saved as global defaults",
        }


@router.post("/llm/test", response_model=LLMTestResponse)
async def test_llm(req: LLMSettings) -> LLMTestResponse:
    """Test LLM connectivity with a simple prompt."""
    if not req.model:
        return LLMTestResponse(
            success=False,
            message="Model is required",
        )

    try:
        from fileql.services.llm_router import call_llm
        
        # Normalize litellm model format
        model = req.model
        if req.provider and "/" not in model:
            model = f"{req.provider}/{model}"

        response = await call_llm(
            model=model,
            api_key=req.api_key,
            system_prompt="You are a helpful assistant.",
            user_prompt="Say 'OK' if you can hear me.",
            temperature=0,
            max_tokens=10,
            timeout=15,
        )

        return LLMTestResponse(
            success=True,
            message=f"Connected successfully. Response: {response['content'][:50]}",
            model_used=response.get("model", req.model),
        )
    except Exception as e:
        return LLMTestResponse(
            success=False,
            message=f"Connection failed: {str(e)}",
        )
