"""Session management and credential encryption for session-only storage."""

import secrets
import time
from dataclasses import dataclass, field
from typing import Any
import threading


@dataclass
class Session:
    """An active user session holding ephemeral state."""

    session_id: str
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)

    # Encrypted DB credentials -- only live in memory, never persisted
    db_credentials: dict[str, Any] | None = None
    db_dialect: str | None = None

    # Optional live DB client for MFA reuse (Snowflake)
    db_client: Any | None = None
    db_client_lock: Any = field(default_factory=threading.Lock)

    # LLM settings for this session (override global defaults)
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None

    # Active metadata set id
    active_metadata_id: str | None = None

    def touch(self) -> None:
        """Update last_active timestamp."""
        self.last_active = time.time()


class SessionManager:
    """In-memory session store. All data lost on restart by design."""

    def __init__(self, ttl_minutes: int = 120):
        self._sessions: dict[str, Session] = {}
        self._ttl_seconds = ttl_minutes * 60

    def create_session(self) -> Session:
        """Create a new session with a random ID."""
        session_id = secrets.token_urlsafe(32)
        session = Session(session_id=session_id)
        self._sessions[session_id] = session
        return session

    def get_session(self, session_id: str) -> Session | None:
        """Get session by ID, returns None if expired or not found."""
        session = self._sessions.get(session_id)
        if session is None:
            return None
        if time.time() - session.last_active > self._ttl_seconds:
            self.destroy_session(session_id)
            return None
        session.touch()
        return session

    def destroy_session(self, session_id: str) -> None:
        """Destroy session and wipe all in-memory credentials."""
        session = self._sessions.pop(session_id, None)
        if session:
            # Close any live DB client
            try:
                if session.db_client is not None and hasattr(session.db_client, "close"):
                    session.db_client.close()
            except Exception:
                pass
            # Explicitly clear sensitive data
            session.db_credentials = None
            session.llm_api_key = None
            session.db_client = None

    def cleanup_expired(self) -> int:
        """Remove all expired sessions. Returns count removed."""
        now = time.time()
        expired = [
            sid
            for sid, s in self._sessions.items()
            if now - s.last_active > self._ttl_seconds
        ]
        for sid in expired:
            self.destroy_session(sid)
        return len(expired)

    @property
    def active_count(self) -> int:
        return len(self._sessions)


# Global session manager instance
session_manager = SessionManager()
