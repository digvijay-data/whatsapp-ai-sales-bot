"""Lead capture and scoring, plus delivery to Google Sheets / CRM through an outbox with retries."""

from __future__ import annotations

import csv
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Contact, Lead, OutboxEvent, utcnow

log = logging.getLogger(__name__)

STAGES = ["new", "engaged", "cart", "checkout", "customer", "sales_qualified"]
STAGE_RANK = {s: i for i, s in enumerate(STAGES)}

# event -> (points, stage it implies)
EVENTS: dict[str, tuple[int, str | None]] = {
    "first_message": (5, "new"),
    "price_query": (10, "engaged"),
    "product_view": (5, "engaged"),
    "faq": (3, "engaged"),
    "add_to_cart": (20, "cart"),
    "checkout_started": (15, "checkout"),
    "order_placed": (30, "customer"),
    "repeat_order": (10, "customer"),
    "bulk_inquiry": (45, "sales_qualified"),
    "human": (5, None),
    "complaint": (0, None),
}

LEAD_FIELDS = ["wa_id", "name", "stage", "tier", "score", "interests", "pincode", "area", "orders", "lifetime_value",
               "notes", "source", "created_at", "updated_at"]


def tier_for(score: int, stage: str) -> str:
    if stage == "sales_qualified" or score >= 60:
        return "hot"
    if score >= 25:
        return "warm"
    return "cold"


def lead_row(lead: Lead) -> dict:
    return {
        "wa_id": lead.wa_id, "name": lead.name, "stage": lead.stage, "tier": lead.tier, "score": lead.score,
        "interests": ", ".join(lead.interests or []), "pincode": lead.pincode, "area": lead.area, "orders": lead.orders,
        "lifetime_value": round(lead.lifetime_value, 2), "notes": lead.notes, "source": lead.source,
        "created_at": lead.created_at.isoformat(timespec="seconds"), "updated_at": lead.updated_at.isoformat(timespec="seconds"),
    }


def track(session: Session, contact: Contact, event: str, now: datetime | None = None, *, interest: str | None = None,
          note: str | None = None, order_total: float | None = None) -> Lead:
    """Record a sales signal for this contact and emit a lead.upsert event when the lead changes meaningfully."""
    now = now or utcnow()
    lead = session.get(Lead, contact.wa_id)
    if lead is None:
        lead = Lead(wa_id=contact.wa_id, name=contact.name, created_at=now, updated_at=now, interests=[], score=0,
                    stage="new", tier="cold", orders=0, lifetime_value=0.0, notes="", pincode="", area="", source="whatsapp")
        session.add(lead)
        changed = True
    else:
        changed = False
    before = (lead.stage, lead.tier)
    points, stage = EVENTS.get(event, (0, None))
    lead.score = min(100, (lead.score or 0) + points)
    if stage and (STAGE_RANK[stage] > STAGE_RANK[lead.stage] or event == "order_placed"):
        if not (lead.stage == "sales_qualified" and stage != "sales_qualified"):
            lead.stage = stage
    if interest and interest not in (lead.interests or []):
        lead.interests = [*(lead.interests or []), interest][-6:]
        changed = True
    if note:
        lead.notes = (f"{lead.notes} | {note}" if lead.notes else note)[-500:]
        changed = True
    if order_total is not None:
        lead.orders = (lead.orders or 0) + 1
        lead.lifetime_value = (lead.lifetime_value or 0) + order_total
    ctx = contact.context or {}
    lead.pincode = ctx.get("pincode", lead.pincode) or ""
    lead.area = ctx.get("area", lead.area) or ""
    lead.name = contact.name or lead.name
    lead.tier = tier_for(lead.score, lead.stage)
    lead.updated_at = now
    if changed or (lead.stage, lead.tier) != before or order_total is not None:
        session.add(OutboxEvent(kind="lead.upsert", payload=lead_row(lead), created_at=now))
    return lead


# --------------------------------------------------------------------------- sinks


class LeadSink(Protocol):
    name: str

    def send(self, kind: str, payload: dict) -> None: ...


class CsvSink:
    """Keeps one row per lead (upsert by phone). Good for demos and for owners who live in Excel."""

    name = "csv"

    def __init__(self, path: Path):
        self.path = Path(path)

    def send(self, kind: str, payload: dict) -> None:
        if kind != "lead.upsert":
            return
        rows: dict[str, dict] = {}
        if self.path.exists():
            with self.path.open(newline="", encoding="utf-8") as f:
                rows = {r["wa_id"]: r for r in csv.DictReader(f)}
        rows[payload["wa_id"]] = {k: payload.get(k, "") for k in LEAD_FIELDS}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=LEAD_FIELDS)
            writer.writeheader()
            writer.writerows(rows.values())


class GoogleSheetsSink:
    """Upserts leads into a Google Sheet (tab "Leads") and appends orders (tab "Orders") with a service account."""

    name = "sheets"

    def __init__(self, sheet_id: str, service_account_file: str, client=None):
        if client is None:
            import gspread  # optional dependency: pip install gspread

            client = gspread.service_account(filename=service_account_file)
        self.book = client.open_by_key(sheet_id)

    def _tab(self, title: str, header: list[str]):
        try:
            ws = self.book.worksheet(title)
        except Exception:
            ws = self.book.add_worksheet(title=title, rows=1000, cols=len(header))
            ws.append_row(header)
        return ws

    def send(self, kind: str, payload: dict) -> None:
        if kind == "lead.upsert":
            ws = self._tab("Leads", LEAD_FIELDS)
            row = [str(payload.get(k, "")) for k in LEAD_FIELDS]
            ids = ws.col_values(1)
            if payload["wa_id"] in ids:
                r = ids.index(payload["wa_id"]) + 1
                ws.update(f"A{r}", [row])
            else:
                ws.append_row(row)
        elif kind == "order.created":
            header = ["code", "wa_id", "name", "items", "total", "area", "slot", "payment_method", "status", "created_at"]
            ws = self._tab("Orders", header)
            ws.append_row([str(payload.get(k, "")) for k in header])


class WebhookSink:
    """POSTs every event as JSON to a CRM / Zapier / Make / n8n webhook (e.g. to create a HubSpot or Zoho contact)."""

    name = "webhook"

    def __init__(self, url: str, http=None):
        import httpx

        self.url = url
        self.http = http or httpx.Client(timeout=10)

    def send(self, kind: str, payload: dict) -> None:
        resp = self.http.post(self.url, content=json.dumps({"event": kind, "data": payload}),
                              headers={"Content-Type": "application/json"})
        resp.raise_for_status()


def build_sinks(settings) -> list[LeadSink]:
    sinks: list[LeadSink] = []
    for name in [s.strip() for s in settings.lead_sinks.split(",") if s.strip()]:
        try:
            if name == "csv":
                sinks.append(CsvSink(settings.leads_csv_path))
            elif name == "sheets" and settings.google_sheet_id:
                sinks.append(GoogleSheetsSink(settings.google_sheet_id, settings.google_service_account_file))
            elif name == "webhook" and settings.crm_webhook_url:
                sinks.append(WebhookSink(settings.crm_webhook_url))
        except Exception as exc:
            log.error("Lead sink %s not available: %s", name, exc)
    return sinks


def dispatch_outbox(session: Session, sinks: list[LeadSink], max_attempts: int = 5, limit: int = 200) -> dict:
    """Deliver pending events to every sink. Failed events stay pending and are retried next run."""
    pending = session.scalars(
        select(OutboxEvent).where(OutboxEvent.delivered_at.is_(None), OutboxEvent.attempts < max_attempts)
        .order_by(OutboxEvent.id).limit(limit)
    ).all()
    stats = {"delivered": 0, "failed": 0}
    for event in pending:
        event.attempts += 1
        try:
            for sink in sinks:
                sink.send(event.kind, event.payload)
            event.delivered_at = utcnow()
            event.last_error = ""
            stats["delivered"] += 1
        except Exception as exc:
            event.last_error = str(exc)[:500]
            stats["failed"] += 1
            log.warning("Outbox event %s failed (attempt %s): %s", event.id, event.attempts, exc)
    session.commit()
    return stats
