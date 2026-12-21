import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from wabot.api import app, get_service
from wabot.config import Settings
from wabot.service import BotService


class FakeSender:
    def __init__(self):
        self.sent = []

    def send(self, to, reply):
        self.sent.append((to, reply))
        return f"wamid.out{len(self.sent)}"

    def mark_read(self, wamid):
        pass


@pytest.fixture
def svc(tmp_path):
    settings = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'bot.db'}", leads_csv_path=tmp_path / "leads.csv",
                        whatsapp_app_secret="appsecret", whatsapp_verify_token="verify-me", admin_api_key="adminkey",
                        anthropic_api_key="")
    service = BotService(settings=settings, sender=FakeSender())
    app.dependency_overrides[get_service] = lambda: service
    yield service
    app.dependency_overrides.clear()


@pytest.fixture
def client(svc):
    return TestClient(app)


ADMIN = {"X-Admin-Key": "adminkey"}


def signed(body: dict) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(b"appsecret", raw, hashlib.sha256).hexdigest()
    return raw, {"X-Hub-Signature-256": sig, "Content-Type": "application/json"}


def text_payload(text, wamid, wa_id="919811122233"):
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {
        "contacts": [{"wa_id": wa_id, "profile": {"name": "Asha"}}],
        "messages": [{"from": wa_id, "id": wamid, "type": "text", "text": {"body": text}}]}}]}]}


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_webhook_verification(client):
    r = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert r.status_code == 200 and r.text == "42"
    assert client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"}).status_code == 403


def test_webhook_rejects_bad_signature(client):
    raw, headers = signed(text_payload("hi", "wamid.1"))
    headers["X-Hub-Signature-256"] = "sha256=deadbeef"
    assert client.post("/webhook", content=raw, headers=headers).status_code == 401


def test_webhook_processes_message_and_sends_reply(client, svc):
    raw, headers = signed(text_payload("1 kg kaju katli", "wamid.1"))
    r = client.post("/webhook", content=raw, headers=headers)
    assert r.status_code == 200 and r.json()["received"] == 1
    to, reply = svc.sender.sent[0]
    assert to == "919811122233" and "Kaju Katli" in reply.body
    # Meta retries the same webhook: no second reply
    client.post("/webhook", content=raw, headers=headers)
    assert len(svc.sender.sent) == 1


def test_simulate_and_admin_api(client, svc):
    def sim(**kw):
        return client.post("/simulate", json={"wa_id": "919800000001", "name": "Neha", **kw}, headers=ADMIN).json()

    assert client.post("/simulate", json={"text": "hi"}).status_code == 401
    out = sim(text="2 kg rasgulla")
    assert out["whatsapp_payloads"][0]["type"] == "interactive"
    for step in [{"button_id": "checkout"}, {"text": "226002"}, {"text": "11 Charbagh station road"},
                 {"button_id": "slot:s1"}, {"button_id": "pay:cod"}, {"button_id": "confirm"}]:
        sim(**step)
    orders = client.get("/api/orders", headers=ADMIN).json()
    assert orders[0]["code"] == "AS1001" and orders[0]["total"] == 720
    leads = client.get("/api/leads", headers=ADMIN).json()
    assert leads[0]["stage"] == "customer"
    assert svc.settings.leads_csv_path.exists()  # lead synced to the CSV sink

    sent_before = len(svc.sender.sent)
    assert client.patch("/api/orders/AS1001", json={"status": "out_for_delivery"}, headers=ADMIN).json()["status"] == "out_for_delivery"
    assert "out for delivery" in svc.sender.sent[sent_before][1].body
    assert client.patch("/api/orders/AS9999", json={"status": "delivered"}, headers=ADMIN).status_code == 404
    stats = client.get("/api/stats", headers=ADMIN).json()
    assert stats["orders"] == 1 and stats["revenue"] == 720


def test_handoff_inbox_and_agent_reply(client, svc):
    client.post("/simulate", json={"wa_id": "919800000002", "text": "talk to human"}, headers=ADMIN)
    inbox = client.get("/api/handoffs", headers=ADMIN).json()
    assert inbox[0]["wa_id"] == "919800000002"
    r = client.post("/api/conversations/919800000002/reply", json={"text": "Hi, Ramesh from the shop here", "resolve": True},
                    headers=ADMIN)
    assert r.json()["ok"]
    assert svc.sender.sent[-1][1].body.startswith("Hi, Ramesh")
    assert client.get("/api/handoffs", headers=ADMIN).json() == []
    convo = client.get("/api/conversations/919800000002", headers=ADMIN).json()
    assert convo[0]["direction"] == "in"
