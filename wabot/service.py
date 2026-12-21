"""Wires settings, database, engine, WhatsApp sender and lead sinks together."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import select

from . import leads
from .business import Business, load_business
from .config import Settings, get_settings
from .db import Contact, Database, Message, Order, utcnow
from .engine import BotEngine, Inbound
from .messages import Reply
from .texts import b, t
from .whatsapp import StatusUpdate, WhatsAppClient

log = logging.getLogger(__name__)

ORDER_STATUSES = ["awaiting_payment", "confirmed", "preparing", "out_for_delivery", "delivered", "cancelled"]


class BotService:
    def __init__(self, settings: Settings | None = None, db: Database | None = None, business: Business | None = None,
                 sender: WhatsAppClient | None = None, sinks: list | None = None):
        self.settings = settings or get_settings()
        self.db = db or Database(self.settings.database_url)
        self.business = business or load_business(self.settings.business_dir)
        if self.settings.owner_wa_id:
            self.business.owner_wa_id = self.settings.owner_wa_id
        llm = None
        if self.settings.llm_enabled:
            from .llm import ClaudeHelper

            llm = ClaudeHelper(self.settings.anthropic_api_key, self.settings.llm_model, self.business, self.settings.llm_effort)
        self.engine = BotEngine(self.db, self.business, llm=llm)
        self.sender = sender
        if self.sender is None and self.settings.live:
            self.sender = WhatsAppClient(self.settings.whatsapp_token, self.settings.whatsapp_phone_number_id,
                                         self.settings.graph_api_version)
        self.sinks = sinks if sinks is not None else leads.build_sinks(self.settings)

    # ------------------------------------------------------------------ inbound

    def process(self, msg: Inbound, now: datetime | None = None) -> list[Reply]:
        replies = self.engine.handle(msg, now=now)
        if replies:
            self.deliver(msg.wa_id, replies)
        if msg.wa_message_id and self.sender:
            self.sender.mark_read(msg.wa_message_id)
        self.flush_outbox()
        return replies

    def deliver(self, wa_id: str, replies: list[Reply]) -> None:
        """Send queued replies (live) or mark them stored (demo)."""
        with self.db.session() as s:
            queued = s.scalars(
                select(Message).where(Message.wa_id == wa_id, Message.direction == "out",
                                      Message.status.in_(["queued", "owner_alert"])).order_by(Message.id)
            ).all()
            for row in queued:
                to = row.payload.get("to") or wa_id
                if self.sender is None:
                    row.status = "stored" if row.status == "queued" else "owner_stored"
                    continue
                reply = Reply(row.text, buttons=[(x["id"], x["title"]) for x in row.payload.get("buttons", [])],
                              sections=[(sec["title"], [(r["id"], r["title"], r["description"]) for r in sec["rows"]])
                                        for sec in row.payload.get("sections", [])],
                              list_button=row.payload.get("list_button", "View options"), footer=row.payload.get("footer", ""))
                try:
                    row.wa_message_id = self.sender.send(to, reply)
                    row.status = "sent"
                except Exception as exc:
                    row.status = "failed"
                    log.error("send to %s failed: %s", to, exc)
            s.commit()

    def record_statuses(self, statuses: list[StatusUpdate]) -> None:
        with self.db.session() as s:
            for st in statuses:
                row = s.scalar(select(Message).where(Message.wa_message_id == st.wa_message_id))
                if row:
                    row.status = st.status
            s.commit()

    def flush_outbox(self) -> dict:
        with self.db.session() as s:
            return leads.dispatch_outbox(s, self.sinks)

    # ------------------------------------------------------------------ shop-side actions

    def send_text(self, wa_id: str, text: str, now: datetime | None = None) -> None:
        with self.db.session() as s:
            s.add(Message(wa_id=wa_id, direction="out", kind="text", text=text, payload={"to": wa_id, "agent": True},
                          status="queued", created_at=now or utcnow()))
            s.commit()
        self.deliver(wa_id, [Reply(text)])

    def update_order_status(self, code: str, status: str, notify: bool = True, now: datetime | None = None) -> Order:
        if status not in ORDER_STATUSES:
            raise ValueError(f"unknown status {status}")
        with self.db.session() as s:
            order = s.scalar(select(Order).where(Order.code == code))
            if order is None:
                raise KeyError(code)
            order.status = status
            contact = s.get(Contact, order.wa_id)
            lang = contact.lang if contact else "en"
            reply = self.engine.status_update(order, lang)
            s.commit()
        if notify:
            self.send_text(order.wa_id, reply.body, now=now)
        return order

    def resolve_handoff(self, wa_id: str) -> None:
        with self.db.session() as s:
            contact = s.get(Contact, wa_id)
            if contact:
                contact.handoff = False
                contact.handoff_reason = ""
                contact.context.pop("handoff_ack", None)
                s.commit()

    def cart_reminders(self, now: datetime | None = None, idle_hours: float = 2, window_hours: float = 23) -> int:
        """Nudge customers who left items in the cart. Only inside WhatsApp's 24-hour customer-service window,
        where a free-form message is allowed (later than that needs an approved template)."""
        now = now or utcnow()
        sent = 0
        with self.db.session() as s:
            candidates = s.scalars(select(Contact).where(
                Contact.handoff.is_(False), Contact.cart_reminder_sent.is_(False),
                Contact.last_inbound_at <= now - timedelta(hours=idle_hours),
                Contact.last_inbound_at >= now - timedelta(hours=window_hours),
            )).all()
            for c in candidates:
                if not c.cart:
                    continue
                rows, subtotal = self.engine.cart_lines(c.cart)
                items = ", ".join(f"{r['label']} {r['name']}" for r in rows)
                first = (c.name or "").split(" ")[0]
                reply = Reply(t("cart_reminder", c.lang, name=f" {first}" if first else "", items=items,
                                subtotal=self.engine.money(subtotal)),
                              buttons=[("checkout", b("checkout", c.lang)), ("cart", b("cart", c.lang))])
                s.add(Message(wa_id=c.wa_id, direction="out", kind=reply.kind, text=reply.body,
                              payload={**reply.to_dict(), "to": c.wa_id, "reminder": True}, status="queued", created_at=now))
                c.cart_reminder_sent = True
                sent += 1
            s.commit()
            for c in candidates:
                if c.cart_reminder_sent:
                    self.deliver(c.wa_id, [])
        return sent
