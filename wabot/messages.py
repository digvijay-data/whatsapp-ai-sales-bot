"""Outgoing message types and their WhatsApp Cloud API payloads.

WhatsApp limits (enforced here so a long product name never makes the API reject a message):
reply buttons: max 3, title 20 chars; list: max 10 rows, row title 24 chars, description 72 chars,
button label 20 chars; body 1024 chars (4096 for plain text).
"""

from __future__ import annotations

from dataclasses import dataclass, field


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


@dataclass
class Reply:
    body: str
    buttons: list[tuple[str, str]] = field(default_factory=list)  # (id, title)
    sections: list[tuple[str, list[tuple[str, str, str]]]] = field(default_factory=list)  # (title, [(id, title, desc)])
    list_button: str = "View options"
    footer: str = ""
    to: str | None = None  # None = the customer who wrote; otherwise e.g. the shop owner

    @property
    def kind(self) -> str:
        if self.sections:
            return "list"
        if self.buttons:
            return "buttons"
        return "text"

    def to_whatsapp(self, to: str) -> dict:
        base = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to}
        if self.kind == "text":
            return {**base, "type": "text", "text": {"preview_url": False, "body": _cut(self.body, 4096)}}
        interactive: dict = {"body": {"text": _cut(self.body, 1024)}}
        if self.footer:
            interactive["footer"] = {"text": _cut(self.footer, 60)}
        if self.kind == "buttons":
            interactive["type"] = "button"
            interactive["action"] = {"buttons": [
                {"type": "reply", "reply": {"id": bid[:256], "title": _cut(title, 20)}} for bid, title in self.buttons[:3]
            ]}
        else:
            rows_left = 10
            sections = []
            for title, rows in self.sections:
                rows = rows[:rows_left]
                rows_left -= len(rows)
                if not rows:
                    break
                sections.append({
                    "title": _cut(title, 24),
                    "rows": [{"id": rid[:200], "title": _cut(rt, 24), "description": _cut(desc, 72)} for rid, rt, desc in rows],
                })
            interactive["type"] = "list"
            interactive["action"] = {"button": _cut(self.list_button, 20), "sections": sections}
        return {**base, "type": "interactive", "interactive": interactive}

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "body": self.body,
            "buttons": [{"id": i, "title": t} for i, t in self.buttons],
            "sections": [{"title": s, "rows": [{"id": i, "title": t, "description": d} for i, t, d in rows]}
                         for s, rows in self.sections],
            "list_button": self.list_button,
            "footer": self.footer,
            "to": self.to,
        }
