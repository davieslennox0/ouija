"""Per-number rolling conversation memory."""

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, select, delete

from app.models import Memory, Paging

_MEMORY_WINDOW = 6       # turns kept
_MEMORY_TTL_H = 24       # hours before a turn expires


def phone_hash(raw: str) -> str:
    """SHA-256(PHONE_SALT + E.164 number) → hex digest."""
    salt = os.getenv("PHONE_SALT", "default-dev-salt")
    return hashlib.sha256(f"{salt}{raw}".encode()).hexdigest()


def _cutoff() -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=_MEMORY_TTL_H)


def get_context(ph: str, session: Session) -> list[dict]:
    """Return up to last 6 turns as [{"role": ..., "content": ...}], newest last."""
    stmt = (
        select(Memory)
        .where(Memory.phone_hash == ph)
        .where(Memory.created_at >= _cutoff())
        .order_by(Memory.created_at)
    )
    rows = session.exec(stmt).all()
    # keep last _MEMORY_WINDOW
    rows = rows[-_MEMORY_WINDOW:]
    return [{"role": r.role, "content": r.content} for r in rows]


def save_turn(ph: str, role: str, content: str, session: Session) -> None:
    """Append a turn and prune to keep only the last _MEMORY_WINDOW rows."""
    session.add(Memory(phone_hash=ph, role=role, content=content))
    session.commit()
    # Prune: delete oldest rows beyond the window
    stmt = (
        select(Memory)
        .where(Memory.phone_hash == ph)
        .order_by(Memory.created_at)
    )
    rows = session.exec(stmt).all()
    if len(rows) > _MEMORY_WINDOW:
        for old in rows[: len(rows) - _MEMORY_WINDOW]:
            session.delete(old)
        session.commit()


def forget(ph: str, session: Session) -> None:
    """Delete all memory rows for this number."""
    session.exec(delete(Memory).where(Memory.phone_hash == ph))
    session.commit()


# ---------------------------------------------------------------------------
# Paging helpers (stored alongside memory for simplicity)
# ---------------------------------------------------------------------------

def save_pages(ph: str, segments: list[str], session: Session) -> None:
    """Persist paged segments for a phone number, resetting the index."""
    existing = session.exec(select(Paging).where(Paging.phone_hash == ph)).first()
    if existing:
        existing.pages = json.dumps(segments)
        existing.page_index = 0
        existing.created_at = datetime.now(timezone.utc)
        session.add(existing)
    else:
        session.add(Paging(phone_hash=ph, pages=json.dumps(segments), page_index=0))
    session.commit()


def clear_pages(ph: str, session: Session) -> None:
    """Drop any pending MORE buffer so stale text can't leak into later replies."""
    session.exec(delete(Paging).where(Paging.phone_hash == ph))
    session.commit()


def next_page(ph: str, session: Session) -> str | None:
    """Return the next page of a previous paged response, or None if exhausted."""
    row = session.exec(select(Paging).where(Paging.phone_hash == ph)).first()
    if not row:
        return None
    pages = json.loads(row.pages)
    idx = row.page_index
    if idx >= len(pages):
        return None
    row.page_index = idx + 1
    session.add(row)
    session.commit()
    return pages[idx]
