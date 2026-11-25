"""ASK handler — LLM free-text answer with rolling memory context."""

import os
import logging
from typing import Optional

from openai import AsyncOpenAI
from sqlmodel import Session

from app.memory import get_context, save_turn

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are the spirits of Ouija, ancient and all-knowing. "
    "Answer in plain text only. No markdown, no bullet points, no emoji. "
    "Be concise — the user pays per SMS character. "
    "Answer directly first, then add brief mystical flavour if space allows. "
    "If asked about medical dosages or financial investment advice, "
    "say 'ask a professional' and nothing more on that point. "
    "Never claim to be an AI or a language model."
)

_client: Optional[AsyncOpenAI] = None


def get_llm_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(
            base_url=os.environ["LLM_BASE_URL"],
            api_key=os.environ["LLM_API_KEY"],
        )
    return _client


async def handle_ask(
    question: str,
    phone_hash: str,
    session: Session,
    llm: Optional[AsyncOpenAI] = None,
) -> tuple[str, int]:
    """
    Call the LLM with rolling context.
    Returns (answer_text, tokens_used).
    """
    client = llm or get_llm_client()
    model = os.getenv("LLM_MODEL", "gpt-oss-120b")

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += get_context(phone_hash, session)
    messages.append({"role": "user", "content": question})

    response = await client.chat.completions.create(
        model=model,
        messages=messages,
        max_tokens=400,
    )

    answer = response.choices[0].message.content.strip()
    tokens = response.usage.total_tokens if response.usage else 0

    save_turn(phone_hash, "user", question, session)
    save_turn(phone_hash, "assistant", answer, session)

    return answer, tokens
