"""TRANSLATE handler — LLM-based translation to Nigerian languages."""

import logging
import os
from typing import Optional

from openai import AsyncOpenAI

from app.handlers.ask import get_llm_client

logger = logging.getLogger(__name__)

_LANG_NAMES = {
    "yoruba": "Yoruba",
    "igbo": "Igbo",
    "hausa": "Hausa",
    "pidgin": "Nigerian Pidgin",
}


async def handle_translate(
    lang: str,
    text: str,
    llm: Optional[AsyncOpenAI] = None,
) -> tuple[str, int]:
    """
    Translate text to the target language.
    Returns (translated_text, tokens_used).
    """
    lang_key = lang.lower()
    if lang_key not in _LANG_NAMES:
        supported = ", ".join(sorted(_LANG_NAMES))
        return f"Unknown language. Supported: {supported}.", 0

    lang_name = _LANG_NAMES[lang_key]
    client = llm or get_llm_client()
    model = os.getenv("LLM_MODEL", "gpt-oss-120b")

    messages = [
        {
            "role": "system",
            "content": (
                f"Translate the user's text to {lang_name}. "
                "Reply with the translation only. No explanation, no markdown."
            ),
        },
        {"role": "user", "content": text},
    ]

    response = await client.chat.completions.create(
        model=model,
        messages=messages,
        max_tokens=300,
    )

    result = response.choices[0].message.content.strip()
    tokens = response.usage.total_tokens if response.usage else 0
    return result, tokens
