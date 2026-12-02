"""Outbound SMS client for SMS Gateway for Android (cloud mode)."""

import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

WEBHOOK_URL = "https://ouija.fadeapp.xyz/webhook/sms"
WEBHOOK_EVENT = "sms:received"


class GatewayError(Exception):
    pass


def _gateway_sim() -> int | None:
    """Return GATEWAY_SIM as int, or None if unset/invalid."""
    val = os.getenv("GATEWAY_SIM", "").strip()
    try:
        return int(val)
    except (ValueError, TypeError):
        return None


class SMSGateway:
    def __init__(self, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.base_url = os.getenv(
            "SMS_GATEWAY_API", "https://api.sms-gate.app/3rdparty/v1"
        ).rstrip("/")
        self.auth = (
            os.getenv("SMS_GATEWAY_USER", ""),
            os.getenv("SMS_GATEWAY_PASS", ""),
        )
        kwargs: dict = {"timeout": 10.0, "auth": self.auth}
        if transport is not None:
            kwargs["transport"] = transport
        self._client = httpx.AsyncClient(**kwargs)

    async def send(self, to: str, text: str) -> None:
        """Send a single SMS segment via the gateway SIM."""
        payload: dict = {
            "textMessage": {"text": text},
            "phoneNumbers": [to],
        }
        # Pin outbound to the gateway SIM so replies come from the right number
        sim = _gateway_sim()
        if sim is not None:
            payload["simNumber"] = sim

        resp = await self._client.post(f"{self.base_url}/messages", json=payload)
        if not resp.is_success:
            raise GatewayError(
                f"Gateway returned {resp.status_code}: {resp.text[:200]}"
            )

    async def register_webhook(self, url: str = WEBHOOK_URL) -> None:
        """Register (or re-register) the inbound webhook. Idempotent."""
        payload = {"url": url, "event": WEBHOOK_EVENT}
        resp = await self._client.post(f"{self.base_url}/webhooks", json=payload)
        if not resp.is_success:
            logger.warning(
                "Webhook registration returned %s: %s",
                resp.status_code,
                resp.text[:200],
            )
        else:
            logger.info("Webhook registered: %s", url)

    async def aclose(self) -> None:
        await self._client.aclose()


# Module-level singleton — instantiated once at startup
gateway = SMSGateway()
