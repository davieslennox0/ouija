"""Sliding-window rate limiter: 10 inbound messages per number per 60 minutes."""

from datetime import datetime, timedelta, timezone

from sqlmodel import Session, select, delete, func

from app.models import RateLimit

_WINDOW_MINUTES = 60
_MAX_REQUESTS = 10


def _window_start() -> datetime:
    return datetime.now(timezone.utc) - timedelta(minutes=_WINDOW_MINUTES)


def check_and_increment(ph: str, session: Session) -> bool:
    """Return True and record the request if within limit; False otherwise."""
    cutoff = _window_start()
    stmt = (
        select(func.count())
        .select_from(RateLimit)
        .where(RateLimit.phone_hash == ph)
        .where(RateLimit.created_at >= cutoff)
    )
    count = session.exec(stmt).one()
    if count >= _MAX_REQUESTS:
        return False
    session.add(RateLimit(phone_hash=ph))
    session.commit()
    return True


def cleanup_old_entries(session: Session) -> None:
    """Delete rate-limit rows outside the current window (called hourly)."""
    cutoff = _window_start()
    session.exec(delete(RateLimit).where(RateLimit.created_at < cutoff))
    session.commit()
