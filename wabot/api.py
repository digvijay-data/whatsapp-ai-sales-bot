"""FastAPI app: the WhatsApp webhook plus a small admin API for the shop."""

from __future__ import annotations

import json
import logging
from functools import lru_cache

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select

from . import __version__
from .db import Contact, Lead, Message, Order
from .engine import Inbound
from .leads import lead_row
from .service import ORDER_STATUSES, BotService
from .whatsapp import parse_webhook, verify_signature

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("wabot.api")


@lru_cache
def get_service() -> BotService:
    return BotService()


def require_admin(x_admin_key: str | None = Header(default=None), svc: BotService = Depends(get_service)) -> None:
    key = svc.settings.admin_api_key
    if svc.settings.live and not key:
        raise HTTPException(503, "Set ADMIN_API_KEY to use the admin API in live mode")
    if key and x_admin_key != key:
        raise HTTPException(401, "Invalid admin key")


app = FastAPI(title="WhatsApp AI Sales Bot", version=__version__,
              description="WhatsApp Cloud API webhook + admin API for a small business sales & support bot.")


@app.get("/health")
def health(svc: BotService = Depends(get_service)) -> dict:
    return {"status": "ok", "mode": svc.settings.wabot_mode, "llm": svc.settings.llm_enabled, "business": svc.business.name,
            "version": __version__}


# ---------------------------------------------------------------------------- webhook


@app.get("/webhook")
def verify_webhook(mode: str = Query(alias="hub.mode", default=""), token: str = Query(alias="hub.verify_token", default=""),
                   challenge: str = Query(alias="hub.challenge", default=""), svc: BotService = Depends(get_service)) -> Response:
    """Meta calls this once when you register the webhook URL."""
    if mode == "subscribe" and token == svc.settings.whatsapp_verify_token:
        return Response(content=challenge, media_type="text/plain")
    raise HTTPException(403, "Verification failed")


@app.post("/webhook")
async def receive_webhook(request: Request, background: BackgroundTasks, svc: BotService = Depends(get_service)) -> dict:
    raw = await request.body()
    secret = svc.settings.whatsapp_app_secret
    if secret and not verify_signature(secret, raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "Bad signature")
    if svc.settings.live and not secret:
        raise HTTPException(503, "WHATSAPP_APP_SECRET is required in live mode")
    try:
        payload = json.loads(raw or b"{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Invalid JSON") from exc
    messages, statuses = parse_webhook(payload)
    # Answer Meta fast (it retries slow webhooks) and do the work after the response.
    for m in messages:
        background.add_task(svc.process, m)
    if statuses:
        background.add_task(svc.record_statuses, statuses)
    return {"received": len(messages), "statuses": len(statuses)}


# ---------------------------------------------------------------------------- simulator (demo + tests)


class SimulateIn(BaseModel):
    wa_id: str = "919800011122"
    name: str = "Demo Customer"
    text: str = ""
    button_id: str | None = None


@app.post("/simulate", dependencies=[Depends(require_admin)])
def simulate(body: SimulateIn, svc: BotService = Depends(get_service)) -> dict:
    """Talk to the bot without WhatsApp. Returns exactly what would be sent."""
    replies = svc.process(Inbound(wa_id=body.wa_id, text=body.text, name=body.name, button_id=body.button_id))
    return {"replies": [r.to_dict() for r in replies],
            "whatsapp_payloads": [r.to_whatsapp(r.to or body.wa_id) for r in replies]}


# ---------------------------------------------------------------------------- admin API


@app.get("/api/leads", dependencies=[Depends(require_admin)])
def list_leads(tier: str | None = None, svc: BotService = Depends(get_service)) -> list[dict]:
    with svc.db.session() as s:
        q = select(Lead).order_by(Lead.score.desc(), Lead.updated_at.desc())
        if tier:
            q = q.where(Lead.tier == tier)
        return [lead_row(lead) for lead in s.scalars(q).all()]


@app.get("/api/orders", dependencies=[Depends(require_admin)])
def list_orders(status: str | None = None, svc: BotService = Depends(get_service)) -> list[dict]:
    with svc.db.session() as s:
        q = select(Order).order_by(Order.id.desc())
        if status:
            q = q.where(Order.status == status)
        return [{"code": o.code, "wa_id": o.wa_id, "items": o.items, "total": o.total, "area": o.area, "slot": o.slot,
                 "payment_method": o.payment_method, "status": o.status, "created_at": o.created_at.isoformat()}
                for o in s.scalars(q).all()]


class StatusIn(BaseModel):
    status: str
    notify: bool = True


@app.patch("/api/orders/{code}", dependencies=[Depends(require_admin)])
def set_order_status(code: str, body: StatusIn, svc: BotService = Depends(get_service)) -> dict:
    if body.status not in ORDER_STATUSES:
        raise HTTPException(422, f"status must be one of {ORDER_STATUSES}")
    try:
        order = svc.update_order_status(code, body.status, notify=body.notify)
    except KeyError as exc:
        raise HTTPException(404, "Order not found") from exc
    return {"code": order.code, "status": order.status}


@app.get("/api/handoffs", dependencies=[Depends(require_admin)])
def list_handoffs(svc: BotService = Depends(get_service)) -> list[dict]:
    with svc.db.session() as s:
        rows = s.scalars(select(Contact).where(Contact.handoff.is_(True)).order_by(Contact.last_inbound_at.desc())).all()
        return [{"wa_id": c.wa_id, "name": c.name, "reason": c.handoff_reason,
                 "last_message_at": c.last_inbound_at.isoformat() if c.last_inbound_at else None} for c in rows]


class AgentReplyIn(BaseModel):
    text: str
    resolve: bool = False


@app.post("/api/conversations/{wa_id}/reply", dependencies=[Depends(require_admin)])
def agent_reply(wa_id: str, body: AgentReplyIn, svc: BotService = Depends(get_service)) -> dict:
    """A person at the shop answers from the same WhatsApp number."""
    with svc.db.session() as s:
        if s.get(Contact, wa_id) is None:
            raise HTTPException(404, "Unknown contact")
    svc.send_text(wa_id, body.text)
    if body.resolve:
        svc.resolve_handoff(wa_id)
    return {"ok": True}


@app.post("/api/conversations/{wa_id}/resolve", dependencies=[Depends(require_admin)])
def resolve(wa_id: str, svc: BotService = Depends(get_service)) -> dict:
    svc.resolve_handoff(wa_id)
    return {"ok": True}


@app.get("/api/conversations/{wa_id}", dependencies=[Depends(require_admin)])
def conversation(wa_id: str, svc: BotService = Depends(get_service)) -> list[dict]:
    with svc.db.session() as s:
        rows = s.scalars(select(Message).where(Message.wa_id == wa_id).order_by(Message.id)).all()
        return [{"direction": m.direction, "text": m.text, "intent": m.intent, "status": m.status,
                 "at": m.created_at.isoformat()} for m in rows]


@app.post("/api/jobs/cart-reminders", dependencies=[Depends(require_admin)])
def run_cart_reminders(svc: BotService = Depends(get_service)) -> dict:
    """Call from a scheduler (cron, Cloud Scheduler, GitHub Actions) every 30 minutes."""
    return {"sent": svc.cart_reminders(), "outbox": svc.flush_outbox()}


@app.get("/api/stats", dependencies=[Depends(require_admin)])
def stats(svc: BotService = Depends(get_service)) -> dict:
    with svc.db.session() as s:
        inbound = s.scalar(select(func.count()).select_from(Message).where(Message.direction == "in")) or 0
        orders = s.scalar(select(func.count()).select_from(Order).where(Order.status != "cancelled")) or 0
        revenue = s.scalar(select(func.coalesce(func.sum(Order.total), 0)).where(Order.status != "cancelled")) or 0
        contacts = s.scalar(select(func.count()).select_from(Contact)) or 0
        hot = s.scalar(select(func.count()).select_from(Lead).where(Lead.tier == "hot")) or 0
        handoffs = s.scalar(select(func.count()).select_from(Contact).where(Contact.handoff.is_(True))) or 0
    return {"contacts": contacts, "inbound_messages": inbound, "orders": orders, "revenue": float(revenue),
            "hot_leads": hot, "open_handoffs": handoffs,
            "conversion_rate": round(orders / contacts, 3) if contacts else 0.0}
