"""Tests for ASK handler."""

import os
import pytest
from unittest.mock import AsyncMock, MagicMock
from sqlmodel import Session, create_engine, SQLModel

os.environ.setdefault("PHONE_SALT", "test-salt")
os.environ.setdefault("LLM_BASE_URL", "https://api.cerebras.ai/v1")
os.environ.setdefault("LLM_API_KEY", "test-key")
os.environ.setdefault("LLM_MODEL", "test-model")

from app.handlers.ask import handle_ask
from app.models import Memory


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _mock_llm(answer="The spirits say yes.", tokens=42):
    usage = MagicMock()
    usage.total_tokens = tokens
    choice = MagicMock()
    choice.message.content = answer
    response = MagicMock()
    response.choices = [choice]
    response.usage = usage
    llm = MagicMock()
    llm.chat = MagicMock()
    llm.chat.completions = MagicMock()
    llm.chat.completions.create = AsyncMock(return_value=response)
    return llm


@pytest.mark.asyncio
async def test_ask_returns_string_and_tokens(session):
    llm = _mock_llm("The spirits say yes.", 42)
    answer, tokens = await handle_ask("What is life?", "hash1", session, llm=llm)
    assert isinstance(answer, str)
    assert answer == "The spirits say yes."
    assert tokens == 42


@pytest.mark.asyncio
async def test_ask_includes_system_prompt(session):
    llm = _mock_llm()
    await handle_ask("test", "hash2", session, llm=llm)
    call_args = llm.chat.completions.create.call_args
    messages = call_args.kwargs["messages"]
    assert messages[0]["role"] == "system"
    assert "spirits" in messages[0]["content"].lower()


@pytest.mark.asyncio
async def test_ask_saves_turns_to_memory(session):
    llm = _mock_llm("Indeed.")
    await handle_ask("Is there life after death?", "hash3", session, llm=llm)
    from sqlmodel import select
    rows = session.exec(select(Memory).where(Memory.phone_hash == "hash3")).all()
    assert len(rows) == 2
    assert rows[0].role == "user"
    assert rows[1].role == "assistant"


@pytest.mark.asyncio
async def test_ask_includes_prior_context(session):
    from app.memory import save_turn
    save_turn("hash4", "user", "first question", session)
    save_turn("hash4", "assistant", "first answer", session)
    llm = _mock_llm()
    await handle_ask("second question", "hash4", session, llm=llm)
    messages = llm.chat.completions.create.call_args.kwargs["messages"]
    # system + 2 prior turns + current question = 4
    assert len(messages) == 4


@pytest.mark.asyncio
async def test_ask_raises_on_none_content(session):
    """LLM returns None content (e.g. finish_reason != stop) — must raise, not crash with AttributeError."""
    llm = _mock_llm(answer=None)
    with pytest.raises(ValueError, match="no text content"):
        await handle_ask("What is void?", "hash5", session, llm=llm)


def test_price_guard_catches_stale_price():
    from app.handlers.ask import _looks_like_price_claim
    assert _looks_like_price_claim("what is bitcoin worth", "Bitcoin is around $28,500.")
    assert _looks_like_price_claim("tell me about crypto", "BTC trades near 28,500 USD")
    assert not _looks_like_price_claim("who was the first president", "George Washington.")
    assert not _looks_like_price_claim("what year is it", "The spirits see 2024.")


def test_system_prompt_covers_live_knowledge():
    from app.handlers.ask import SYSTEM_PROMPT
    p = SYSTEM_PROMPT.lower()
    assert "never state a live or current price" in p
    assert "cannot see news" in p
