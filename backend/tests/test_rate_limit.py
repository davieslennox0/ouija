"""Tests for rate_limit.py."""

import os
import pytest
from datetime import datetime, timedelta, timezone
from sqlmodel import Session, create_engine, SQLModel

os.environ.setdefault("PHONE_SALT", "test-salt")

from app.rate_limit import check_and_increment, cleanup_old_entries
from app.models import RateLimit


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_ten_requests_allowed(session):
    ph = "user1"
    for _ in range(10):
        assert check_and_increment(ph, session) is True


def test_eleventh_request_blocked(session):
    ph = "user2"
    for _ in range(10):
        check_and_increment(ph, session)
    assert check_and_increment(ph, session) is False


def test_old_requests_dont_count(session):
    ph = "user3"
    # Insert 10 old rows outside the window
    old_time = datetime.now(timezone.utc) - timedelta(hours=2)
    for _ in range(10):
        old = RateLimit(phone_hash=ph, created_at=old_time)
        session.add(old)
    session.commit()
    # Should still be allowed (old rows outside window)
    assert check_and_increment(ph, session) is True


def test_cleanup_removes_old_entries(session):
    ph = "user4"
    old_time = datetime.now(timezone.utc) - timedelta(hours=2)
    for _ in range(5):
        session.add(RateLimit(phone_hash=ph, created_at=old_time))
    session.commit()
    cleanup_old_entries(session)
    # After cleanup, fresh request should be allowed
    assert check_and_increment(ph, session) is True
    # Only 1 row should remain (the one just inserted)
    from sqlmodel import select
    rows = session.exec(select(RateLimit).where(RateLimit.phone_hash == ph)).all()
    assert len(rows) == 1


def test_different_numbers_independent(session):
    for i in range(10):
        check_and_increment("numberA", session)
    # numberA is blocked; numberB is not
    assert check_and_increment("numberA", session) is False
    assert check_and_increment("numberB", session) is True
