"""WhatsApp Cloud API: webhook verification, payload parsing and sending messages."""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass

import httpx

from .engine import Inbound
from .messages import Reply

log = logging.getLogger(__name__)


def verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """Check X-Hub-Signature-256 (HMAC-SHA256 of the raw body with the app secret)."""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


@dataclass
class StatusUpdate:
    wa_message_id: str
    status: str  # sent | delivered | read | failed
    recipient: str


def parse_webhook(payload: dict) -> tuple[list[Inbound], list[StatusUpdate]]:
    """Turn a webhook body into inbound messages and delivery-status updates.

    Text, button replies and list replies become Inbound messages. Other types (image, audio,
    location...) become a text placeholder so the bot can still respond (and hand off if needed).
    """
    messages: list[Inbound] = []
    statuses: list[StatusUpdate] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            names = {c.get("wa_id"): c.get("profile", {}).get("name", "") for c in value.get("contacts", [])}
            for m in value.get("messages", []):
                wa_id, mtype = m.get("from", ""), m.get("type")
                text, button_id = "", None
                if mtype == "text":
                    text = m.get("text", {}).get("body", "")
                elif mtype == "interactive":
                    inter = m.get("interactive", {})
                    reply = inter.get("button_reply") or inter.get("list_reply") or {}
                    button_id, text = reply.get("id"), reply.get("title", "")
                elif mtype == "button":  # quick-reply button on a template message
                    text = m.get("button", {}).get("text", "")
                    button_id = m.get("button", {}).get("payload") or None
                elif mtype == "location":
                    loc = m.get("location", {})
                    text = f"{loc.get('name', '')} {loc.get('address', '')}".strip() or "location shared"
                else:
                    text = f"[{mtype} message]"
                messages.append(Inbound(wa_id=wa_id, text=text, name=names.get(wa_id, ""), button_id=button_id,
                                        wa_message_id=m.get("id")))
            for st in value.get("statuses", []):
                statuses.append(StatusUpdate(st.get("id", ""), st.get("status", ""), st.get("recipient_id", "")))
    return messages, statuses


class WhatsAppClient:
    def __init__(self, token: str, phone_number_id: str, api_version: str = "v26.0", http: httpx.Client | None = None):
        self.url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
        self.http = http or httpx.Client(timeout=15, headers={"Authorization": f"Bearer {token}"})

    def send(self, to: str, reply: Reply) -> str | None:
        resp = self.http.post(self.url, json=reply.to_whatsapp(to))
        if resp.status_code >= 400:
            log.error("WhatsApp send failed %s: %s", resp.status_code, resp.text[:300])
            resp.raise_for_status()
        data = resp.json()
        return (data.get("messages") or [{}])[0].get("id")

    def send_template(self, to: str, name: str, lang: str = "en", params: list[str] | None = None) -> str | None:
        """Template messages are the only way to message a customer more than 24 h after their last message."""
        body = {
            "messaging_product": "whatsapp", "to": to, "type": "template",
            "template": {"name": name, "language": {"code": lang},
                         "components": [{"type": "body", "parameters": [{"type": "text", "text": p} for p in params or []]}]},
        }
        resp = self.http.post(self.url, json=body)
        resp.raise_for_status()
        return (resp.json().get("messages") or [{}])[0].get("id")

    def mark_read(self, wa_message_id: str) -> None:
        try:
            self.http.post(self.url, json={"messaging_product": "whatsapp", "status": "read", "message_id": wa_message_id})
        except httpx.HTTPError as exc:
            log.debug("mark_read failed: %s", exc)
