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
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from app.db import create_tables, get_engine, get_session
from app.events import broadcast, event_generator, mask_number
from app.gateway import gateway
from app.handlers.ask import handle_ask
from app.handlers.forget import handle_forget
from app.handlers.help import handle_help
from app.handlers.price import handle_price
from app.handlers.remind import handle_remind
from app.handlers.translate import handle_translate
from app.memory import phone_hash as make_hash
from app.models import Event
from app.parser import parse_command
from app.rate_limit import check_and_increment, cleanup_old_entries
from app.scheduler import get_scheduler
from app.sms_guard import encode

logger = logging.getLogger(__name__)

WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")

# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_tables()
    scheduler = get_scheduler()
    scheduler.start()
    # Hourly cleanup of expired rate-limit rows and old memory
    from app.memory import forget as _forget  # noqa – not used here, just ensure import
    with Session(get_engine()) as s:
        scheduler.add_job(
            _cleanup_job,
            "interval",
            hours=1,
            id="cleanup",
            replace_existing=True,
        )
    # Register webhook (best-effort — don't block startup on network failure)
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


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(title="Ouija", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Webhook auth
# ---------------------------------------------------------------------------


def _verify_signature(raw_body: bytes, timestamp: str, signature: str) -> bool:
    if not WEBHOOK_SECRET:
        return True  # dev mode: skip auth if no secret configured
    try:
        ts = int(timestamp)
    except (ValueError, TypeError):
        return False
    if abs(int(time.time()) - ts) > 300:
        return False
    message = raw_body + timestamp.encode()
    expected = hmac.new(WEBHOOK_SECRET.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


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
    if event_type != "sms:received":
        return Response(status_code=200)

    sms = payload.get("payload", {})
    message_id = sms.get("messageId", "")
    raw_text = sms.get("message", "").strip()
    sender = sms.get("sender", "")

    if not sender or not raw_text:
        return Response(status_code=200)

    # --- Idempotency ---
    from sqlmodel import select
    existing = session.exec(
        select(Event).where(Event.message_id == message_id)
    ).first()
    if existing:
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
    command, kwargs = parse_command(raw_text)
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
    segments = encode(answer)

    # Store overflow pages (segments 3+ would be here but encode caps at 2)
    # For MORE paging we store all encode() output now; full text paging is
    # handled by storing the raw answer and re-encoding on MORE.
    from app.memory import save_pages as _save_pages
    if len(segments) == 2 and segments[1].endswith("Reply MORE"):
        # Store remaining text for paging
        _save_pages(ph, [answer], session)

    for seg in segments:
        try:
            await gateway.send(sender, seg)
            segments_sent += 1
        except Exception as exc:
            logger.error("Send failed: %s", exc)
            break

    latency_ms = int((time.monotonic() - t_start) * 1000)

    # --- Persist event ---
    ev = Event(
        message_id=message_id,
        phone_hash=ph,
        raw_command=raw_text[:200],
        command_type=command,
        response_preview=answer[:100],
        latency_ms=latency_ms,
        tokens_used=tokens,
        segments_sent=segments_sent,
    )
    session.add(ev)
    session.commit()

    # --- SSE broadcast ---
    await broadcast(
        {
            "type": "exchange",
            "masked_number": mask_number(sender),
            "command": command,
            "question": raw_text[:100],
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
