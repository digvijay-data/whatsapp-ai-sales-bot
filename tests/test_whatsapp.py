import hashlib
import hmac
import json

import httpx

from wabot.messages import Reply
from wabot.whatsapp import WhatsAppClient, parse_webhook, verify_signature


def wrap(messages=None, statuses=None, name="Asha"):
    value = {"messaging_product": "whatsapp", "contacts": [{"wa_id": "919811122233", "profile": {"name": name}}]}
    if messages:
        value["messages"] = messages
    if statuses:
        value["statuses"] = statuses
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": value}]}]}


def test_signature():
    body = b'{"a":1}'
    sig = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
    assert verify_signature("secret", body, sig)
    assert not verify_signature("secret", body + b" ", sig)
    assert not verify_signature("secret", body, None)


def test_parse_text_button_list_and_status():
    payload = wrap(messages=[
        {"from": "919811122233", "id": "wamid.1", "type": "text", "text": {"body": "1 kg kaju katli"}},
        {"from": "919811122233", "id": "wamid.2", "type": "interactive",
         "interactive": {"type": "button_reply", "button_reply": {"id": "checkout", "title": "Checkout"}}},
        {"from": "919811122233", "id": "wamid.3", "type": "interactive",
         "interactive": {"type": "list_reply", "list_reply": {"id": "slot:s1", "title": "Today 4-6 PM"}}},
        {"from": "919811122233", "id": "wamid.4", "type": "image", "image": {"id": "x"}},
    ], statuses=[{"id": "wamid.out1", "status": "read", "recipient_id": "919811122233"}])
    msgs, statuses = parse_webhook(payload)
    assert [(m.text, m.button_id) for m in msgs] == [
        ("1 kg kaju katli", None), ("Checkout", "checkout"), ("Today 4-6 PM", "slot:s1"), ("[image message]", None)]
    assert msgs[0].name == "Asha" and msgs[0].wa_message_id == "wamid.1"
    assert statuses[0].status == "read"


def test_reply_payload_respects_whatsapp_limits():
    r = Reply("Pick", buttons=[("a", "A very long button title indeed"), ("b", "B"), ("c", "C"), ("d", "D")])
    p = r.to_whatsapp("91")
    buttons = p["interactive"]["action"]["buttons"]
    assert len(buttons) == 3 and len(buttons[0]["reply"]["title"]) <= 20
    lst = Reply("Choose", sections=[("Section", [(f"id{i}", f"Row title number {i} is long", "d" * 100) for i in range(14)])])
    rows = lst.to_whatsapp("91")["interactive"]["action"]["sections"][0]["rows"]
    assert len(rows) == 10 and all(len(x["title"]) <= 24 and len(x["description"]) <= 72 for x in rows)
    assert Reply("hi").to_whatsapp("91")["type"] == "text"


def test_client_sends_to_graph_api():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["json"] = json.loads(request.content)
        return httpx.Response(200, json={"messages": [{"id": "wamid.OUT"}]})

    client = WhatsAppClient("tok", "12345", "v26.0", http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.send("919811122233", Reply("Hello", buttons=[("menu", "Menu")])) == "wamid.OUT"
    assert seen["url"] == "https://graph.facebook.com/v26.0/12345/messages"
    assert seen["json"]["interactive"]["type"] == "button"
