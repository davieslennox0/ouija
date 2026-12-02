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
        """Ensure exactly ONE sms:received webhook points at *url*.

        SMS Gate's POST /webhooks creates a new entry on every call (no id
        given), so blindly POSTing on each startup accumulated duplicates and
        every inbound SMS was delivered N times. List first; delete extras;
        only create when none exists.
        """
        try:
            lr = await self._client.get(f"{self.base_url}/webhooks")
            if lr.is_success:
                ours = [
                    w for w in lr.json()
                    if w.get("url") == url and w.get("event") == WEBHOOK_EVENT
                ]
                if ours:
                    for extra in ours[1:]:
                        dr = await self._client.delete(
                            f"{self.base_url}/webhooks/{extra['id']}"
                        )
                        logger.info("Deleted duplicate webhook %s (%s)",
                                    extra["id"], dr.status_code)
                    logger.info("Webhook already registered: %s", url)
                    return
            else:
                logger.warning("Webhook list returned %s; not registering",
                               lr.status_code)
                return
        except Exception as exc:
            logger.warning("Webhook list failed (%s); not registering to avoid duplicates", exc)
            return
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
