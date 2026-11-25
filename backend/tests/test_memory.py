"""Tests for memory.py."""

import os
import pytest
from datetime import datetime, timedelta, timezone
from sqlmodel import Session, create_engine, SQLModel

os.environ.setdefault("PHONE_SALT", "test-salt")

from app.memory import phone_hash, get_context, save_turn, forget, save_pages, next_page
from app.models import Memory


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_phone_hash_deterministic():
    h1 = phone_hash("+2348012345678")
    h2 = phone_hash("+2348012345678")
    assert h1 == h2


def test_phone_hash_differs_from_input():
    raw = "+2348012345678"
    assert phone_hash(raw) != raw


def test_phone_hash_different_numbers():
    assert phone_hash("+2348012345678") != phone_hash("+2348087654321")


def test_get_context_empty(session):
    assert get_context("nonexistent", session) == []


def test_get_context_returns_up_to_6(session):
    ph = "testhash"
    for i in range(8):
        role = "user" if i % 2 == 0 else "assistant"
        save_turn(ph, role, f"message {i}", session)
    ctx = get_context(ph, session)
    assert len(ctx) <= 6


def test_get_context_excludes_old_rows(session):
    ph = "oldhash"
    # Insert a row with a past timestamp
    old = Memory(
        phone_hash=ph,
        role="user",
        content="ancient question",
        created_at=datetime.now(timezone.utc) - timedelta(hours=25),
    )
    session.add(old)
    session.commit()
    ctx = get_context(ph, session)
    assert ctx == []


def test_save_turn_keeps_last_6(session):
    ph = "prunetest"
    for i in range(7):
        save_turn(ph, "user", f"msg {i}", session)
    rows = session.exec(__import__("sqlmodel").select(Memory).where(Memory.phone_hash == ph)).all()
    assert len(rows) == 6
    # Oldest should be msg 1 (msg 0 pruned)
    assert rows[0].content == "msg 1"


def test_forget_deletes_all(session):
    ph = "forgethash"
    save_turn(ph, "user", "remember me", session)
    save_turn(ph, "assistant", "i will", session)
    forget(ph, session)
    ctx = get_context(ph, session)
    assert ctx == []


def test_paging_save_and_retrieve(session):
    ph = "pagehash"
    save_pages(ph, ["seg1", "seg2", "seg3"], session)
    assert next_page(ph, session) == "seg1"
    assert next_page(ph, session) == "seg2"
    assert next_page(ph, session) == "seg3"
    assert next_page(ph, session) is None


def test_paging_reset_on_save(session):
    ph = "resetpage"
    save_pages(ph, ["old1", "old2"], session)
    next_page(ph, session)  # advance index
    save_pages(ph, ["new1", "new2"], session)  # should reset index
    assert next_page(ph, session) == "new1"
