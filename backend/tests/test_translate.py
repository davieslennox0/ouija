"""Tests for TRANSLATE handler."""

import os
import pytest
from unittest.mock import AsyncMock, MagicMock

os.environ.setdefault("LLM_MODEL", "test-model")


from app.handlers.translate import handle_translate


def _mock_llm(answer="Ẹ káàárọ̀"):
    usage = MagicMock(); usage.total_tokens = 20
    choice = MagicMock(); choice.message.content = answer
    response = MagicMock(); response.choices = [choice]; response.usage = usage
    llm = MagicMock()
    llm.chat.completions.create = AsyncMock(return_value=response)
    return llm


@pytest.mark.asyncio
async def test_translate_yoruba_calls_llm():
    llm = _mock_llm()
    result, tokens = await handle_translate("yoruba", "Good morning", llm=llm)
    assert llm.chat.completions.create.called
    assert tokens == 20


@pytest.mark.asyncio
async def test_translate_invalid_lang_no_llm_call():
    llm = _mock_llm()
    result, tokens = await handle_translate("klingon", "Hello", llm=llm)
    assert not llm.chat.completions.create.called
    assert tokens == 0
    assert "Unknown" in result or "unknown" in result


@pytest.mark.asyncio
async def test_translate_all_valid_langs():
    for lang in ["yoruba", "igbo", "hausa", "pidgin"]:
        llm = _mock_llm("translation")
        result, _ = await handle_translate(lang, "test", llm=llm)
        assert llm.chat.completions.create.called
