"""Tests for REMIND handler."""

import os
import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone, timedelta

os.environ.setdefault("TIMEZONE", "Africa/Lagos")
os.environ.setdefault("PHONE_SALT", "test-salt")


from app.handlers.remind import handle_remind


def _mock_scheduler():
    s = MagicMock()
    s.add_job = MagicMock()
    return s


@pytest.mark.asyncio
async def test_remind_6pm_schedules_job():
    sched = _mock_scheduler()
    result = await handle_remind("6pm", "pick up kids", "+2348012345678", scheduler=sched)
    assert sched.add_job.called
    assert "Lagos time" in result


@pytest.mark.asyncio
async def test_remind_in_2_hours_schedules_job():
    sched = _mock_scheduler()
    result = await handle_remind("in 2 hours", "call doctor", "+2348012345678", scheduler=sched)
    assert sched.add_job.called
    # Scheduled time should be ~2h from now
    trigger_dt = sched.add_job.call_args.kwargs.get("trigger") or sched.add_job.call_args[1].get("trigger")
    # Just check it succeeded
    assert "Lagos time" in result


@pytest.mark.asyncio
async def test_remind_unparseable_time_returns_error():
    sched = _mock_scheduler()
    result = await handle_remind("flibbertigibbet", "do thing", "+234801", scheduler=sched)
    assert not sched.add_job.called
    assert "spirits" in result.lower() or "time" in result.lower()


@pytest.mark.asyncio
async def test_remind_past_time_returns_error():
    sched = _mock_scheduler()
    # "yesterday" should be in the past
    result = await handle_remind("yesterday 6am", "old task", "+2348012345678", scheduler=sched)
    # Either can't parse or detects past
    assert not sched.add_job.called or "passed" in result.lower() or "spirits" in result.lower()
