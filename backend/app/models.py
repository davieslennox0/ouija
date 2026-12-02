"""SQLModel table definitions."""

from datetime import datetime, timezone


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)
from typing import Optional
from sqlmodel import Field, SQLModel


class Event(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    message_id: str = Field(index=True)          # gateway messageId
    phone_hash: str = Field(index=True)
    raw_command: str
    command_type: str
    response_preview: str = ""
    latency_ms: Optional[int] = None
    tokens_used: Optional[int] = None
    segments_sent: int = 0
    created_at: datetime = Field(default_factory=_utcnow)


class SeenMessage(SQLModel, table=True):
    """Idempotency seen-set: one row per processed gateway messageId.

    Claimed (inserted + committed) BEFORE any processing, so concurrent or
    replayed webhook deliveries of the same messageId lose the PK race and
    are skipped.
    """
    message_id: str = Field(primary_key=True)
    created_at: datetime = Field(default_factory=_utcnow)


class TavilyUsage(SQLModel, table=True):
    """Tavily calls per Africa/Lagos calendar day (cost cap)."""
    day: str = Field(primary_key=True)           # YYYY-MM-DD in Africa/Lagos
    count: int = 0


class Memory(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    phone_hash: str = Field(index=True)
    role: str                                    # "user" | "assistant"
    content: str
    created_at: datetime = Field(default_factory=_utcnow)


class RateLimit(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    phone_hash: str = Field(index=True)
    created_at: datetime = Field(default_factory=_utcnow)


class Paging(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    phone_hash: str = Field(index=True, unique=True)
    pages: str                                   # JSON array of segment strings
    page_index: int = 0                          # next page to serve
    created_at: datetime = Field(default_factory=_utcnow)
