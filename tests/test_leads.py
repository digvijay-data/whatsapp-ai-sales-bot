import csv

import httpx
from sqlalchemy import select

from wabot.db import Contact, OutboxEvent
from wabot.leads import CsvSink, GoogleSheetsSink, WebhookSink, dispatch_outbox, tier_for, track


def make_contact(db, wa_id="9190001"):
    with db.session() as s:
        s.add(Contact(wa_id=wa_id, name="Ravi", cart={}, context={"pincode": "226010", "area": "Gomti Nagar"}))
        s.commit()


def test_scoring_and_stages(db):
    make_contact(db)
    with db.session() as s:
        c = s.get(Contact, "9190001")
        track(s, c, "first_message")
        lead = track(s, c, "price_query", interest="Kaju Katli")
        assert (lead.stage, lead.tier) == ("engaged", "cold")
        track(s, c, "add_to_cart")
        lead = track(s, c, "checkout_started")
        assert (lead.stage, lead.tier) == ("checkout", "warm")
        lead = track(s, c, "order_placed", order_total=750)
        assert lead.stage == "customer" and lead.orders == 1 and lead.lifetime_value == 750 and lead.tier == "hot"
        assert lead.area == "Gomti Nagar" and lead.interests == ["Kaju Katli"]


def test_tier_rules():
    assert tier_for(10, "sales_qualified") == "hot"
    assert tier_for(30, "engaged") == "warm"
    assert tier_for(5, "new") == "cold"


class FlakySink:
    name = "flaky"

    def __init__(self):
        self.calls = 0

    def send(self, kind, payload):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("CRM down")


def test_outbox_retries_failed_events(db):
    make_contact(db)
    with db.session() as s:
        track(s, s.get(Contact, "9190001"), "first_message")
        s.commit()
        sink = FlakySink()
        assert dispatch_outbox(s, [sink]) == {"delivered": 0, "failed": 1}
        assert dispatch_outbox(s, [sink]) == {"delivered": 1, "failed": 0}
        ev = s.scalar(select(OutboxEvent))
        assert ev.attempts == 2 and ev.delivered_at is not None


def test_csv_sink_upserts_by_phone(tmp_path):
    sink = CsvSink(tmp_path / "leads.csv")
    sink.send("lead.upsert", {"wa_id": "1", "name": "A", "tier": "cold"})
    sink.send("lead.upsert", {"wa_id": "1", "name": "A", "tier": "hot"})
    sink.send("lead.upsert", {"wa_id": "2", "name": "B", "tier": "warm"})
    sink.send("order.created", {"code": "AS1001"})  # ignored by the CSV sink
    rows = list(csv.DictReader((tmp_path / "leads.csv").open()))
    assert [(r["wa_id"], r["tier"]) for r in rows] == [("1", "hot"), ("2", "warm")]


class FakeWorksheet:
    def __init__(self):
        self.rows = []

    def append_row(self, row):
        self.rows.append(row)

    def col_values(self, n):
        return [r[n - 1] for r in self.rows]

    def update(self, cell, values):
        self.rows[int(cell[1:]) - 1] = values[0]


class FakeBook:
    def __init__(self):
        self.tabs = {}

    def worksheet(self, title):
        return self.tabs[title]

    def add_worksheet(self, title, rows, cols):
        self.tabs[title] = FakeWorksheet()
        return self.tabs[title]


class FakeGspread:
    def __init__(self):
        self.book = FakeBook()

    def open_by_key(self, key):
        return self.book


def test_google_sheets_sink_upserts_leads_and_appends_orders():
    client = FakeGspread()
    sink = GoogleSheetsSink("sheet-id", "", client=client)
    sink.send("lead.upsert", {"wa_id": "91999", "name": "A", "tier": "cold"})
    sink.send("lead.upsert", {"wa_id": "91999", "name": "A", "tier": "hot"})
    sink.send("order.created", {"code": "AS1001", "total": 750})
    leads_tab = client.book.tabs["Leads"].rows
    assert len(leads_tab) == 2 and "hot" in leads_tab[1]  # header + one upserted row
    assert client.book.tabs["Orders"].rows[1][0] == "AS1001"


def test_webhook_sink_posts_json():
    seen = {}

    def handler(request):
        seen["body"] = request.content
        return httpx.Response(200)

    sink = WebhookSink("https://crm.example/hook", http=httpx.Client(transport=httpx.MockTransport(handler)))
    sink.send("lead.upsert", {"wa_id": "1"})
    assert b'"event": "lead.upsert"' in seen["body"]
