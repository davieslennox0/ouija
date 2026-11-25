"""FORGET handler — wipe this number's memory."""

from sqlmodel import Session

from app.memory import forget as memory_forget


def handle_forget(phone_hash: str, session: Session) -> str:
    memory_forget(phone_hash, session)
    return "Done. The spirits remember nothing of you now."
