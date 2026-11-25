"""Smoke test: create tables in memory, insert and retrieve one row per table."""

import os
import pytest
from sqlmodel import Session, create_engine, SQLModel

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.models import Event, Memory, RateLimit, Paging


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_event_insert_retrieve(session):
    ev = Event(message_id="msg1", phone_hash="abc", raw_command="HELP", command_type="HELP")
    session.add(ev)
    session.commit()
    session.refresh(ev)
    assert ev.id is not None
    assert ev.command_type == "HELP"


def test_memory_insert_retrieve(session):
    m = Memory(phone_hash="abc", role="user", content="Hello spirits")
    session.add(m)
    session.commit()
    session.refresh(m)
    assert m.id is not None
    assert m.role == "user"


def test_rate_limit_insert_retrieve(session):
    r = RateLimit(phone_hash="abc")
    session.add(r)
    session.commit()
    session.refresh(r)
    assert r.id is not None


def test_paging_insert_retrieve(session):
    p = Paging(phone_hash="abc", pages='["seg1", "seg2"]', page_index=0)
    session.add(p)
    session.commit()
    session.refresh(p)
    assert p.page_index == 0
    assert "seg1" in p.pages
