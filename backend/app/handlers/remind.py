"""REMIND handler — schedule an outbound SMS."""

import logging
import os
from datetime import datetime, timezone

import dateparser
from apscheduler.triggers.date import DateTrigger

from app.memory import phone_hash as make_hash

logger = logging.getLogger(__name__)

_TZ = os.getenv("TIMEZONE", "Africa/Lagos")


async def _send_reminder(to: str, text: str) -> None:
    """Job target — imported by APScheduler at runtime."""
    from app.gateway import gateway
    try:
        await gateway.send(to, text)
        logger.info("Reminder sent to %s", make_hash(to)[:8])
    except Exception as exc:
        logger.error("Reminder send failed: %s", exc)


async def handle_remind(
    time_str: str,
    text: str,
    to: str,  # raw E.164 number for outbound sending
    scheduler=None,
) -> str:
    """Parse time, schedule job, return confirmation or error string."""
    if scheduler is None:
        from app.scheduler import get_scheduler
        scheduler = get_scheduler()

    dt = dateparser.parse(
        time_str,
        languages=["en"],
        settings={
            "PREFER_DAY_OF_MONTH": "current",
            "TIMEZONE": _TZ,
            "RETURN_AS_TIMEZONE_AWARE": True,
            "TO_TIMEZONE": _TZ,
        },
    )

    if dt is None:
        return "The spirits could not read that time. Try '6pm' or 'in 2 hours'."

    now = datetime.now(timezone.utc)
    if dt.astimezone(timezone.utc) <= now:
        return "That time has already passed. Try a future time."

    job_id = f"remind_{make_hash(to)[:12]}_{int(dt.timestamp())}"
    scheduler.add_job(
        _send_reminder,
        trigger=DateTrigger(run_date=dt),
        args=[to, text],
        id=job_id,
        replace_existing=True,
        misfire_grace_time=120,
    )

    local_fmt = dt.strftime("%d %b %H:%M")
    return f"Noted. The spirits will whisper at {local_fmt} Lagos time."
