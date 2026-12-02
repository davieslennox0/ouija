"""Tests for HELP and FORGET handlers."""

import os
import pytest
from sqlmodel import Session, create_engine, SQLModel, select

os.environ.setdefault("PHONE_SALT", "test-salt")

from app.handlers.help import handle_help, _HELP_TEXT
from app.handlers.forget import handle_forget
from app.memory import save_turn
from app.models import Memory


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_help_returns_string():
    result = handle_help()
    assert isinstance(result, str)
    assert len(result) > 0


def test_help_fits_one_gsm7_segment():
    result = handle_help()
    assert len(result) <= 160


def test_help_mentions_key_commands():
    text = _HELP_TEXT.upper()
    for cmd in ["OUIJA", "PRICE", "REMIND", "TRANSLATE", "MORE", "FORGET"]:
        assert cmd in text, f"{cmd} not in HELP text"


def test_forget_deletes_memory(session):
    ph = "testhash"
    save_turn(ph, "user", "remember me", session)
    save_turn(ph, "assistant", "i will", session)
    result = handle_forget(ph, session)
    rows = session.exec(select(Memory).where(Memory.phone_hash == ph)).all()
    assert rows == []
    assert isinstance(result, str)


def test_forget_returns_confirmation(session):
    result = handle_forget("emptyhash", session)
    assert isinstance(result, str)
    assert len(result) > 0
