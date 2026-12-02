"""
Ouija — FastAPI application.

Endpoints:
  POST /webhook/sms     — inbound SMS from SMS Gateway for Android
  GET  /events          — SSE feed for the séance room
  GET  /health          — liveness check
  /*                    — static files (frontend/dist/)
"""

import asyncio
import hashlib
import hmac
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select

from app.db import create_tables, get_engine, get_session
from app.events import broadcast, event_generator, mask_number
from app.gateway import gateway
from app.handlers.ask import handle_ask
from app.handlers.forget import handle_forget
from app.handlers.help import handle_help
from app.handlers.news import handle_news
from app.handlers.price import handle_price
from app.handlers.remind import handle_remind
from app.handlers.translate import handle_translate
from app.memory import phone_hash as make_hash
from app.models import Event, SeenMessage
from sqlalchemy.exc import IntegrityError
from app.parser import parse_command
from app.rate_limit import check_and_increment, cleanup_old_entries
from app.scheduler import get_scheduler
from app.sms_guard import encode, encode_with_overflow

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Inbound filter helpers
# ---------------------------------------------------------------------------

# E.164: + followed by 7–15 digits (rejects shortcodes ≤6 digits and alphanumeric IDs)
_E164_RE = re.compile(r"^\+\d{7,15}$")


def _is_e164(number: str) -> bool:
    """True only for full E.164 numbers. Rejects shortcodes and alphanumeric sender IDs."""
    return bool(_E164_RE.match(number))


def _gateway_numbers() -> frozenset[str]:
    raw = os.getenv("GATEWAY_NUMBERS", "")
    return frozenset(n.strip() for n in raw.split(",") if n.strip())


def _gateway_sim() -> int | None:
    val = os.getenv("GATEWAY_SIM", "").strip()
    try:
        return int(val)
    except (ValueError, TypeError):
        return None


def _should_ignore(sender: str, sim_number: int | None) -> tuple[bool, str]:
    """
    Return (True, reason) when the inbound SMS should be silently ignored.
    Rules (any match = ignore, never reply):
      1. sender is in GATEWAY_NUMBERS  — reply-loop guard
      2. sender is not E.164           — alphanumeric/shortcode sender ID
      3. simNumber != GATEWAY_SIM      — wrong SIM slot
    """
    if sender in _gateway_numbers():
        return True, f"sender is gateway number ({sender})"
    if not _is_e164(sender):
        return True, f"sender is not E.164 ({sender!r})"
    expected = _gateway_sim()
    if expected is not None and sim_number != expected:
        return True, f"simNumber {sim_number!r} != GATEWAY_SIM {expected}"
    return False, ""


# ---------------------------------------------------------------------------
# Trigger word gate
# ---------------------------------------------------------------------------

def _get_trigger_word() -> str:
    return os.getenv("TRIGGER_WORD", "OUIJA").strip().upper()


def _extract_trigger(text: str) -> tuple[bool, str]:
    """
    Return (triggered, remainder).
    Triggered when text starts with TRIGGER_WORD (case-insensitive)
    followed by a space or end-of-string.
    remainder is the text after the trigger word, stripped.
    """
    trigger = _get_trigger_word()
    stripped = text.strip()
    upper = stripped.upper()
    if upper == trigger:
        return True, ""
    if upper.startswith(trigger + " "):
        return True, stripped[len(trigger):].strip()
    return False, ""


# ---------------------------------------------------------------------------
# Webhook auth
# ---------------------------------------------------------------------------

def _get_webhook_secret() -> str:
    return os.getenv("WEBHOOK_SECRET", "")


def _verify_signature(raw_body: bytes, timestamp: str, signature: str) -> bool:
    secret = _get_webhook_secret()
    if not secret:
        return True  # dev mode: no secret configured
    try:
        ts = int(timestamp)
    except (ValueError, TypeError):
        return False
    if abs(int(time.time()) - ts) > 300:
        return False
    message = raw_body + timestamp.encode()
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    create_tables()
    scheduler = get_scheduler()
    scheduler.start()
    with Session(get_engine()) as _s:
        scheduler.add_job(
            _cleanup_job,
            "interval",
            hours=1,
            id="cleanup",
            replace_existing=True,
        )
    asyncio.create_task(_safe_register_webhook())
    yield
    scheduler.shutdown(wait=False)
    await gateway.aclose()


async def _safe_register_webhook():
    try:
        await gateway.register_webhook()
    except Exception as exc:
        logger.warning("Webhook registration failed at startup: %s", exc)


def _cleanup_job():
    with Session(get_engine()) as s:
        cleanup_old_entries(s)
        # Prune idempotency seen-set (gateway retries happen within minutes)
        from datetime import timedelta
        from sqlmodel import delete as _delete
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        s.exec(_delete(SeenMessage).where(SeenMessage.created_at < cutoff))
        s.commit()


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(title="Ouija", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/events")
async def sse(request: Request):
    return StreamingResponse(
        event_generator(request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/webhook/sms")
async def webhook_sms(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
):
    raw_body = await request.body()

    # --- Auth ---
    sig = request.headers.get("X-Signature", "")
    ts = request.headers.get("X-Timestamp", "")
    if not _verify_signature(raw_body, ts, sig):
        raise HTTPException(status_code=401, detail="Invalid signature")

    # --- Parse payload ---
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    event_type = payload.get("event")

    # Handle app:started — log SIM card info to confirm GATEWAY_SIM
    if event_type == "app:started":
        sim_cards = payload.get("payload", {}).get("simCards", [])
        logger.info("app:started — SIM cards: %s", sim_cards)
        return Response(status_code=200)

    if event_type != "sms:received":
        return Response(status_code=200)

    sms = payload.get("payload", {})
    message_id = sms.get("messageId", "")
    raw_text = sms.get("message", "").strip()
    sender = sms.get("sender", "")
    sim_number = sms.get("simNumber")

    # Always log routing info (no message content)
    logger.info(
        "inbound: messageId=%s sender=%r simNumber=%s len=%d",
        message_id, sender, sim_number, len(raw_text),
    )

    if not sender or not raw_text:
        return Response(status_code=200)

    # --- Inbound filter (loop guard / alphanumeric / wrong SIM) ---
    ignore, reason = _should_ignore(sender, sim_number)
    if ignore:
        logger.info("ignored: %s", reason)
        return Response(status_code=200)

    # --- Trigger word gate ---
    triggered, command_text = _extract_trigger(raw_text)
    if not triggered:
        logger.info("ignored: no trigger word (from %s)", mask_number(sender))
        return Response(status_code=200)
    # Bare "OUIJA" with no remainder → show HELP
    if not command_text:
        command_text = "HELP"

    # --- Idempotency ---
    existing = session.exec(
        select(Event).where(Event.message_id == message_id)
    ).first()
    if existing:
        logger.info("duplicate messageId=%s — skipping", message_id)
        return Response(status_code=200)
    # Persisted seen-set: claim the messageId atomically BEFORE processing so
    # duplicate/concurrent deliveries (multiple webhooks, gateway retries)
    # can never produce a second reply.
    if message_id:
        try:
            session.add(SeenMessage(message_id=message_id))
            session.commit()
        except IntegrityError:
            session.rollback()
            logger.info("duplicate messageId=%s (seen-set) — skipping", message_id)
            return Response(status_code=200)

    ph = make_hash(sender)

    # --- Rate limit ---
    if not check_and_increment(ph, session):
        try:
            await gateway.send(
                sender,
                "The spirits need rest. Too many questions. Try again soon.",
            )
        except Exception as exc:
            logger.error("Rate-limit SMS send failed: %s", exc)
        return Response(status_code=200)

    # --- Parse & dispatch ---
    t_start = time.monotonic()
    command, kwargs = parse_command(command_text)
    answer = ""
    tokens = 0
    segments_sent = 0

    try:
        if command == "MORE":
            from app.memory import next_page
            page = next_page(ph, session)
            answer = page if page else "No more. The spirits have spoken."

        elif command == "ASK":
            answer, tokens = await handle_ask(kwargs["question"], ph, session)

        elif command == "PRICE":
            answer = await handle_price(kwargs["symbol"], kwargs["currency"])

        elif command == "NEWS":
            answer, tokens = await handle_news(kwargs["topic"], session)

        elif command == "REMIND":
            answer = await handle_remind(kwargs["time_str"], kwargs["text"], sender)

        elif command == "TRANSLATE":
            answer, tokens = await handle_translate(kwargs["lang"], kwargs["text"])

        elif command == "HELP":
            answer = handle_help()

        elif command == "FORGET":
            answer = handle_forget(ph, session)

    except Exception as exc:
        logger.exception("Handler error for command %s: %s", command, exc)
        answer = "The spirits are troubled. Try again."

    # --- Encode & send ---
    # encode_with_overflow() trims/pages the text and returns the segment list
    # plus the full unsent remainder (None when everything fits).
    # We join the segments into one payload and send a single API call; the
    # phone's modem reassembles multipart SMS in order automatically.
    # The overflow (not the full answer) is what MORE needs to deliver next.
    segments, overflow = encode_with_overflow(answer)

    from app.memory import save_pages as _save_pages, clear_pages as _clear_pages
    if overflow is not None:
        _save_pages(ph, [overflow], session)
    elif command != "MORE":
        # New complete answer — drop any old MORE buffer so it can't leak later.
        _clear_pages(ph, session)

    outbound = " ".join(segments)

    # Persist event before sending so a crash-after-send can't cause a resend
    # on webhook replay (idempotency check fires first on the committed row).
    latency_ms = int((time.monotonic() - t_start) * 1000)

    ev = Event(
        message_id=message_id,
        phone_hash=ph,
        raw_command=raw_text[:200],
        command_type=command,
        response_preview=answer[:100],
        latency_ms=latency_ms,
        tokens_used=tokens,
        segments_sent=len(segments),
    )
    session.add(ev)
    session.commit()

    try:
        await gateway.send(sender, outbound)
        segments_sent = len(segments)
    except Exception as exc:
        logger.error("Send failed: %s", exc)

    latency_ms = int((time.monotonic() - t_start) * 1000)

    # --- SSE broadcast ---
    await broadcast(
        {
            "type": "exchange",
            "masked_number": mask_number(sender),
            "command": command,
            "question": command_text[:100],
            "answer": answer[:200],
            "latency_ms": latency_ms,
            "tokens": tokens,
            "segments": segments_sent,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )

    return Response(status_code=200)


# ---------------------------------------------------------------------------
# Static files — mount last so API routes take priority
# ---------------------------------------------------------------------------

_frontend = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")
if os.path.isdir(_frontend):
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="static")
