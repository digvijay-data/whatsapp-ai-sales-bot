"""The conversation engine: one inbound WhatsApp message in, a list of replies out.

State lives in the database (Contact.state / cart / context), so the engine is stateless and any
number of API workers can serve the webhook.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import leads
from .business import Business, Product
from .db import Contact, Database, Message, Order, OutboxEvent, next_order_code, utcnow
from .llm import ClaudeHelper
from .messages import Reply
from .nlu import INFO_WORDS, NLU, Item, NLUResult, _has_any, is_english, normalize, parse_quantity
from .rag import KnowledgeBase
from .texts import STATUS_LABELS, STORAGE, b, t

log = logging.getLogger(__name__)

CHECKOUT_STATES = {"awaiting_pincode", "awaiting_address", "awaiting_slot", "awaiting_payment", "awaiting_confirm"}
ESCAPE_INTENTS = {"cancel_order", "human", "clear_cart", "view_cart", "menu", "faq", "order", "price_query", "complaint",
                  "bulk_order", "order_status"}
CANCELLABLE = {"awaiting_payment", "confirmed", "preparing"}
YES = {"yes", "y", "haan", "ha", "han", "ok", "okay", "confirm", "done", "theek", "thik", "sahi", "correct", "haan ji", "ji"}
NO = {"no", "nahi", "nahin", "na", "nope", "mat"}


@dataclass
class Inbound:
    wa_id: str
    text: str = ""
    name: str = ""
    button_id: str | None = None
    wa_message_id: str | None = None


class BotEngine:
    def __init__(self, db: Database, business: Business, llm: ClaudeHelper | None = None, kb: KnowledgeBase | None = None,
                 low_confidence: float = 0.45):
        self.db = db
        self.biz = business
        self.nlu = NLU(business)
        self.kb = kb or KnowledgeBase.from_dir(business.kb_dir)
        self.llm = llm
        self.low_confidence = low_confidence

    # ------------------------------------------------------------------ entry point

    def handle(self, msg: Inbound, now: datetime | None = None) -> list[Reply]:
        now = now or utcnow()
        with self.db.session() as s:
            if msg.wa_message_id and s.scalar(select(Message.id).where(Message.wa_message_id == msg.wa_message_id)):
                return []  # WhatsApp retries webhooks: process each message once
            contact = s.get(Contact, msg.wa_id)
            first = contact is None
            if first:
                contact = Contact(wa_id=msg.wa_id, name=msg.name or "", lang="en", state="idle", cart={}, context={},
                                  first_seen=now, handoff=False, handoff_reason="", cart_reminder_sent=False)
                s.add(contact)
            elif msg.name and not contact.name:
                contact.name = msg.name
            contact.last_inbound_at = now
            contact.cart_reminder_sent = False
            inbound = Message(wa_message_id=msg.wa_message_id, wa_id=msg.wa_id, direction="in",
                              kind="button_reply" if msg.button_id else "text", text=msg.text or "",
                              payload={"button_id": msg.button_id} if msg.button_id else {}, created_at=now, status="received")
            s.add(inbound)
            s.flush()
            if first:
                leads.track(s, contact, "first_message", now)

            ctx = _Ctx(self, s, contact, now)
            try:
                if msg.button_id:
                    inbound.intent, inbound.confidence = f"button:{msg.button_id.split(':')[0]}", 1.0
                    ctx.on_button(msg.button_id)
                else:
                    nlu = self.understand(msg.text)
                    inbound.intent, inbound.confidence = nlu.intent, round(nlu.confidence, 3)
                    if nlu.lang == "hi" or (contact.state != "awaiting_address" and is_english(msg.text)):
                        contact.lang = nlu.lang
                    ctx.on_text(nlu)
                    if ctx.step_input:  # a pincode / address / slot typed during checkout, not a new intent
                        inbound.intent = "checkout_step"
            except Exception:
                log.exception("engine failure for %s", msg.wa_id)
                ctx.replies = [Reply(t("fallback", contact.lang), buttons=[("menu", b("menu", contact.lang)),
                                                                            ("human", b("human", contact.lang))])]
            for r in ctx.replies:
                s.add(Message(wa_id=contact.wa_id, direction="out", kind=r.kind, text=r.body,
                              payload={**r.to_dict(), "to": r.to or msg.wa_id}, created_at=now,
                              status="owner_alert" if r.to else "queued"))
            s.commit()
            return ctx.replies

    def understand(self, text: str) -> NLUResult:
        nlu = self.nlu.parse(text)
        if self.llm and nlu.source == "ml" and nlu.confidence < 0.6:
            llm = self.llm.understand(text)
            if llm is not None:
                nlu.intent, nlu.confidence, nlu.source = llm.intent, 0.8, "llm"
                if llm.items and not nlu.items:
                    nlu.items = [Item(i.sku, i.qty, i.explicit) for i in llm.items]
        return nlu

    # ------------------------------------------------------------------ helpers shared with the API

    def money(self, amount: float) -> str:
        return f"{self.biz.currency}{amount:,.0f}"

    def qty_label(self, p: Product, qty: float) -> str:
        if p.unit == "kg":
            return f"{qty * 1000:.0f} g" if qty < 1 else f"{qty:g} kg"
        if p.category == "gifting":
            return f"{qty:g} box" if qty == 1 else f"{qty:g} boxes"
        return f"{qty:g} pcs"

    def cart_lines(self, cart: dict) -> tuple[list[dict], float]:
        rows, subtotal = [], 0.0
        for sku, qty in cart.items():
            p = self.biz.by_sku.get(sku)
            if not p:
                continue
            amount = round(p.price * qty, 2)
            subtotal += amount
            rows.append({"sku": sku, "name": p.name, "qty": qty, "unit": p.unit, "label": self.qty_label(p, qty),
                         "price": p.price, "amount": amount})
        return rows, round(subtotal, 2)

    def status_update(self, order: Order, lang: str = "en") -> Reply:
        label = STATUS_LABELS.get(order.status, {}).get(lang, order.status)
        return Reply(t("status_update", lang, code=order.code, status=label))


class _Ctx:
    """Per-message handler. Collects replies in self.replies."""

    def __init__(self, engine: BotEngine, session: Session, contact: Contact, now: datetime):
        self.e, self.s, self.c, self.now = engine, session, contact, now
        self.biz = engine.biz
        self.replies: list[Reply] = []
        self.step_input = False
        if contact.cart is None:
            contact.cart = {}
        if contact.context is None:
            contact.context = {}

    # -------------------------------------------------------------- utils

    @property
    def lang(self) -> str:
        return self.c.lang or "en"

    def say(self, body: str, **kw) -> Reply:
        r = Reply(body, **kw)
        self.replies.append(r)
        return r

    def track(self, event: str, **kw) -> None:
        leads.track(self.s, self.c, event, self.now, **kw)

    def name_part(self) -> str:
        first = (self.c.name or "").split(" ")[0]
        return f" {first}" if first else ""

    def main_buttons(self) -> list[tuple[str, str]]:
        return [("menu", b("menu", self.lang)), ("track", b("track", self.lang)), ("human", b("human", self.lang))]

    def last_order(self) -> Order | None:
        return self.s.scalar(select(Order).where(Order.wa_id == self.c.wa_id).order_by(Order.id.desc()).limit(1))

    def notify_owner(self, text: str) -> None:
        owner = self.biz.owner_wa_id
        if owner:
            self.replies.append(Reply(text, to=owner))

    # -------------------------------------------------------------- routing

    def on_button(self, bid: str) -> None:
        kind, _, arg = bid.partition(":")
        if self.c.handoff and kind != "human":
            self.end_handoff()
        handlers = {
            "menu": lambda: self.show_menu(), "cat": lambda: self.show_category(arg), "prod": lambda: self.product_card([arg]),
            "add": lambda: self.add_button(arg), "cart": lambda: self.show_cart(), "checkout": lambda: self.start_checkout(),
            "clear": lambda: self.clear_cart(), "human": lambda: self.handoff("customer asked for a person"),
            "track": lambda: self.order_status(None), "repeat": lambda: self.repeat_order(),
            "addr": lambda: self.address_choice(arg), "slot": lambda: self.choose_slot(arg), "pay": lambda: self.choose_payment(arg),
            "confirm": lambda: self.confirm_order(), "edit": lambda: self.show_cart(),
            "cancel_yes": lambda: self.cancel_order(arg, confirmed=True), "cancel_no": lambda: self.say(t("kept", self.lang)),
        }
        handler = handlers.get(kind)
        if handler is None:
            self.fallback()
        else:
            handler()

    def on_text(self, nlu: NLUResult) -> None:
        text = nlu.text.strip()
        norm = normalize(text)
        if self.c.handoff:
            if norm in {"menu", "bot", "start", "restart"}:
                self.end_handoff()
                self.show_menu()
            elif not self.c.context.get("handoff_ack"):
                self.c.context["handoff_ack"] = True
                self.say(t("handoff_waiting", self.lang))
            return

        state = self.c.state
        if state == "awaiting_qty" and (sku := self.c.context.get("pending_sku")) and not nlu.items:
            p = self.biz.by_sku.get(sku)
            qty, explicit = parse_quantity(text, p) if p else (0, False)
            if p and explicit and len(norm.split()) <= 3:
                self.add_items([Item(sku, qty, True)])
                return
        if state in CHECKOUT_STATES:
            if self.checkout_input(state, nlu, text, norm):
                return
        self.dispatch(nlu)

    def dispatch(self, nlu: NLUResult) -> None:
        intent = nlu.intent
        if nlu.confidence < self.e.low_confidence and not nlu.items and intent not in {"greeting", "thanks"}:
            if self.answer_question(nlu, quiet=True):
                return
            if looks_like_question(nlu.text):
                self.say(t("unknown_answer", self.lang), buttons=[("human", b("human", self.lang)), ("menu", b("menu", self.lang))])
            else:
                self.fallback()
            return
        if intent in {"menu", "price_query"} and not nlu.items and nlu.confidence < 0.6 and looks_like_question(nlu.text):
            # "do you have a franchise?" is not a menu request: answer from the KB or offer a person
            if not self.answer_question(nlu, quiet=True):
                self.say(t("unknown_answer", self.lang), buttons=[("human", b("human", self.lang)), ("menu", b("menu", self.lang))])
            return
        {
            "greeting": self.greet, "menu": self.show_menu, "price_query": lambda: self.price_query(nlu),
            "order": lambda: self.order(nlu), "view_cart": self.show_cart, "checkout": self.start_checkout,
            "clear_cart": self.clear_cart, "order_status": lambda: self.order_status(nlu.order_code),
            "cancel_order": lambda: self.cancel_order(nlu.order_code), "faq": lambda: self.answer_question(nlu),
            "human": lambda: self.handoff("customer asked for a person"), "bulk_order": lambda: self.bulk(nlu),
            "complaint": lambda: self.complaint(nlu), "thanks": self.thanks,
        }.get(intent, self.fallback)()

    # -------------------------------------------------------------- intents

    def greet(self) -> None:
        last = self.last_order()
        if last and last.status != "cancelled":
            items = ", ".join(f"{i['label']} {i['name']}" for i in last.items)
            self.say(t("welcome_back", self.lang, name=self.name_part(), last=items),
                     buttons=[("repeat", b("repeat", self.lang)), ("menu", b("menu", self.lang)), ("track", b("track", self.lang))])
            return
        self.say(t("welcome", self.lang, name=self.name_part(), shop=self.biz.name, tagline=self.biz.tagline),
                 buttons=self.main_buttons())

    def show_menu(self) -> None:
        rows = [(f"cat:{key}", label, f"{len(self.biz.products_in(key))} items") for key, label in self.biz.categories.items()]
        self.say(t("menu", self.lang), sections=[(self.biz.short_name, rows)], list_button=b("categories", self.lang))
        self.c.state = "idle" if self.c.state not in CHECKOUT_STATES else self.c.state

    def show_category(self, key: str) -> None:
        products = self.biz.products_in(key)
        if not products:
            self.show_menu()
            return
        rows = [(f"prod:{p.sku}", p.name, p.price_label(self.biz.currency)) for p in products]
        self.say(t("category", self.lang, category=self.biz.categories[key]), sections=[(self.biz.categories[key], rows)],
                 list_button=b("items", self.lang))

    def product_card(self, skus: list[str]) -> None:
        p = self.biz.by_sku.get(skus[0])
        if not p:
            self.show_menu()
            return
        self.track("product_view", interest=p.name)
        days = f"{p.shelf_life_days} day" + ("s" if p.shelf_life_days != 1 else "")
        body = t("product_card", self.lang, name=p.name, price=p.price_label(self.biz.currency), storage=STORAGE[p.storage][self.lang],
                 days=days, allergens=", ".join(p.allergens) or "none")
        if p.unit == "kg":
            options = [(0.25, "250 g"), (0.5, "500 g"), (1, "1 kg")]
        elif p.category == "gifting":
            options = [(1, "1 box"), (2, "2 boxes"), (5, "5 boxes")]
        else:
            options = [(5, "5 pcs"), (10, "10 pcs"), (20, "20 pcs")]
        self.say(body, buttons=[(f"add:{p.sku}:{q:g}", label) for q, label in options])
        self.c.state = "awaiting_qty"
        self.c.context["pending_sku"] = p.sku

    def price_query(self, nlu: NLUResult) -> None:
        self.track("price_query", interest=self.biz.by_sku[nlu.skus[0]].name if nlu.items else None)
        if not nlu.items:
            self.show_menu()
            return
        if len(nlu.items) == 1:
            self.product_card(nlu.skus)
            return
        products = [self.biz.by_sku[s] for s in nlu.skus]
        lines = "\n".join(f"• {p.name}: {p.price_label(self.biz.currency)}" for p in products)
        self.say(t("price_list", self.lang, lines=lines, first=products[0].name.lower()),
                 buttons=[(f"prod:{p.sku}", p.name) for p in products[:3]])

    def order(self, nlu: NLUResult) -> None:
        if not nlu.items:
            self.show_menu()
            return
        explicit = [i for i in nlu.items if i.explicit]
        if not explicit:
            self.product_card([nlu.items[0].sku])
            return
        # Items without a quantity ride along with the default quantity
        self.add_items(nlu.items)

    def add_button(self, arg: str) -> None:
        sku, _, qty = arg.partition(":")
        if sku in self.biz.by_sku:
            self.add_items([Item(sku, float(qty or self.biz.by_sku[sku].default_qty()), True)])

    def add_items(self, items: list[Item]) -> None:
        added = []
        for it in items:
            p = self.biz.by_sku[it.sku]
            self.c.cart[it.sku] = round(self.c.cart.get(it.sku, 0) + it.qty, 2)
            added.append(f"{self.e.qty_label(p, it.qty)} {p.name}")
            self.track("add_to_cart", interest=p.name)
        self.c.state = "idle"
        self.c.context.pop("pending_sku", None)
        _, subtotal = self.e.cart_lines(self.c.cart)
        nudge = ""
        if subtotal < self.biz.free_delivery_above:
            nudge += t("free_delivery_nudge", self.lang, gap=self.e.money(self.biz.free_delivery_above - subtotal))
        last = self.biz.by_sku[items[-1].sku]
        if last.pairs_with and last.pairs_with not in self.c.cart:
            pair = self.biz.by_sku[last.pairs_with]
            nudge += t("pair_nudge", self.lang, a=last.name, b=pair.name, price=pair.price_label(self.biz.currency))
        self.say(t("added", self.lang, added=" + ".join(added), subtotal=self.e.money(subtotal), nudge=nudge),
                 buttons=[("checkout", b("checkout", self.lang)), ("menu", b("add_more", self.lang)), ("cart", b("cart", self.lang))])

    def cart_summary(self) -> tuple[str, float, float, float]:
        rows, subtotal = self.e.cart_lines(self.c.cart)
        delivery = 0.0 if self.c.context.get("pickup") else self.biz.delivery_charge(subtotal)
        lines = "\n".join(f"• {r['label']} {r['name']}: {self.e.money(r['amount'])}" for r in rows)
        return lines, subtotal, delivery, subtotal + delivery

    def show_cart(self) -> None:
        if not self.c.cart:
            self.say(t("cart_empty", self.lang), buttons=[("menu", b("menu", self.lang))])
            return
        lines, subtotal, delivery, total = self.cart_summary()
        self.say(t("cart", self.lang, lines=lines, subtotal=self.e.money(subtotal),
                   delivery=self.e.money(delivery) if delivery else "FREE", total=self.e.money(total)),
                 buttons=[("checkout", b("checkout", self.lang)), ("menu", b("add_more", self.lang)), ("clear", b("clear", self.lang))])
        if self.c.state in CHECKOUT_STATES:
            self.c.state = "idle"

    def clear_cart(self) -> None:
        self.c.cart.clear()
        self.c.state = "idle"
        self.say(t("cart_cleared", self.lang), buttons=[("menu", b("menu", self.lang))])

    def repeat_order(self) -> None:
        last = self.last_order()
        if not last:
            self.show_menu()
            return
        self.track("repeat_order")
        self.add_items([Item(i["sku"], float(i["qty"]), True) for i in last.items if i["sku"] in self.biz.by_sku])

    # -------------------------------------------------------------- checkout

    def start_checkout(self) -> None:
        if not self.c.cart:
            self.say(t("cart_empty", self.lang), buttons=[("menu", b("menu", self.lang))])
            return
        _, subtotal = self.e.cart_lines(self.c.cart)
        if subtotal < self.biz.min_order:
            self.say(t("min_order", self.lang, min=self.e.money(self.biz.min_order), subtotal=self.e.money(subtotal),
                       gap=self.e.money(self.biz.min_order - subtotal)), buttons=[("menu", b("add_more", self.lang))])
            return
        self.track("checkout_started")
        ctx = self.c.context
        if ctx.get("address") and ctx.get("pincode") and ctx.get("area"):
            self.c.state = "awaiting_address"
            self.say(t("saved_address", self.lang, address=ctx["address"], area=ctx["area"]),
                     buttons=[("addr:saved", b("saved", self.lang)), ("addr:new", b("new_addr", self.lang))])
            return
        self.c.state = "awaiting_pincode"
        self.say(t("ask_pincode", self.lang))

    def address_choice(self, arg: str) -> None:
        if arg == "saved" and self.c.context.get("address"):
            self.ask_slot()
        else:
            self.c.state = "awaiting_pincode"
            self.say(t("ask_pincode", self.lang))

    def set_pincode(self, pincode: str) -> None:
        area = self.biz.area_for(pincode)
        if not area:
            self.c.state = "awaiting_pincode"
            self.say(t("pincode_bad", self.lang, pincode=pincode), buttons=[("human", b("human", self.lang))])
            return
        self.c.context.update(pincode=pincode, area=area)
        self.c.context.pop("pickup", None)
        self.c.state = "awaiting_address"
        self.say(t("pincode_ok", self.lang, area=area, pincode=pincode))

    def ask_slot(self) -> None:
        self.c.state = "awaiting_slot"
        rows = [(f"slot:{s['id']}", s["label"], "") for s in self.biz.slots]
        self.say(t("ask_slot", self.lang), sections=[("Delivery slots", rows)], list_button=b("slots", self.lang))

    def choose_slot(self, slot_id: str) -> None:
        label = self.biz.slot_label(slot_id)
        if not label:
            self.ask_slot()
            return
        self.c.context["slot"] = label
        self.c.state = "awaiting_payment"
        _, _, _, total = self.cart_summary()
        self.say(t("ask_payment", self.lang, total=self.e.money(total)),
                 buttons=[("pay:cod", b("cod", self.lang)), ("pay:upi", b("upi", self.lang))])

    def choose_payment(self, method: str) -> None:
        if method not in self.biz.payment_methods:
            method = "cod"
        self.c.context["payment"] = method
        self.c.state = "awaiting_confirm"
        lines, subtotal, delivery, total = self.cart_summary()
        ctx = self.c.context
        self.say(t("summary", self.lang, lines=lines, subtotal=self.e.money(subtotal),
                   delivery=self.e.money(delivery) if delivery else "FREE", total=self.e.money(total), address=ctx.get("address", ""),
                   area=ctx.get("area", ""), pincode=ctx.get("pincode", ""), slot=ctx.get("slot", ""),
                   payment="Cash on delivery" if method == "cod" else "UPI"),
                 buttons=[("confirm", b("confirm", self.lang)), ("edit", b("edit", self.lang))])

    def confirm_order(self) -> None:
        ctx = self.c.context
        if self.c.state != "awaiting_confirm" or not self.c.cart or not all(ctx.get(k) for k in ("address", "slot", "payment")):
            self.start_checkout()
            return
        rows, subtotal = self.e.cart_lines(self.c.cart)
        _, _, delivery, total = self.cart_summary()
        method = ctx["payment"]
        order = Order(code=next_order_code(self.s), wa_id=self.c.wa_id, items=rows, subtotal=subtotal, delivery_fee=delivery,
                      total=total, pincode=ctx["pincode"], area=ctx["area"], address=ctx["address"], slot=ctx["slot"],
                      payment_method=method, status="confirmed" if method == "cod" else "awaiting_payment", created_at=self.now)
        self.s.add(order)
        self.s.flush()
        if method == "cod":
            self.say(t("confirmed_cod", self.lang, code=order.code, slot=order.slot, total=self.e.money(total)),
                     buttons=[("track", b("track", self.lang)), ("menu", b("menu", self.lang))])
        else:
            link = upi_link(self.biz.upi_id, self.biz.payee_name, total, order.code)
            self.say(t("confirmed_upi", self.lang, code=order.code, total=self.e.money(total), link=link, upi=self.biz.upi_id))
        self.track("order_placed", order_total=total)
        self.s.add(OutboxEvent(kind="order.created", created_at=self.now, payload={
            "code": order.code, "wa_id": self.c.wa_id, "name": self.c.name, "total": total, "area": order.area, "slot": order.slot,
            "payment_method": method, "status": order.status, "created_at": self.now.isoformat(timespec="seconds"),
            "items": "; ".join(f"{r['label']} {r['name']}" for r in rows),
        }))
        self.notify_owner(f"🛎️ New order {order.code} from {self.c.name or self.c.wa_id} (+{self.c.wa_id}): "
                          f"{self.e.money(total)}, {method.upper()}, {order.area}, {order.slot}.\n"
                          + "; ".join(f"{r['label']} {r['name']}" for r in rows))
        self.c.cart.clear()
        self.c.state = "idle"
        for k in ("slot", "payment", "pending_sku"):
            ctx.pop(k, None)

    def checkout_input(self, state: str, nlu: NLUResult, text: str, norm: str) -> bool:
        """Free-text answers during checkout. Returns False to let the normal intent routing handle it."""
        escape = nlu.intent in ESCAPE_INTENTS and nlu.confidence >= 0.6
        self.step_input = True
        if state == "awaiting_pincode":
            if nlu.pincode:
                self.set_pincode(nlu.pincode)
                return True
            if "pickup" in norm or "pick up" in norm:
                self.c.context.update(pickup=True, address="Pickup from Aminabad shop", area="Aminabad", pincode="226003")
                self.ask_slot()
                return True
            if escape and nlu.intent != "order":
                return self.side_question(nlu)
            self.say(t("pincode_retry", self.lang))
            return True
        if state == "awaiting_address":
            if nlu.pincode and len(norm) <= 8:
                self.set_pincode(nlu.pincode)
                return True
            if norm in YES and self.c.context.get("address"):
                self.ask_slot()
                return True
            if escape and (nlu.intent != "faq" or "?" in text) and nlu.intent != "order":
                return self.side_question(nlu)
            if len(text) >= 10 and re.search(r"[a-zA-Z]", text):
                self.c.context["address"] = text[:300]
                if nlu.pincode and nlu.pincode != self.c.context.get("pincode") and self.biz.area_for(nlu.pincode):
                    self.c.context.update(pincode=nlu.pincode, area=self.biz.area_for(nlu.pincode))
                self.ask_slot()
                return True
            self.say(t("address_retry", self.lang))
            return True
        if state == "awaiting_slot":
            m = re.fullmatch(r"(\d)", norm)
            if m and 1 <= int(m.group(1)) <= len(self.biz.slots):
                self.choose_slot(self.biz.slots[int(m.group(1)) - 1]["id"])
                return True
            for s in self.biz.slots:
                if normalize(s["label"]) in norm or norm in normalize(s["label"]):
                    self.choose_slot(s["id"])
                    return True
            if escape:
                return self.side_question(nlu)
            self.ask_slot()
            return True
        if state == "awaiting_payment":
            if any(w in norm for w in ("cod", "cash", "nakad")):
                self.choose_payment("cod")
                return True
            if any(w in norm for w in ("upi", "gpay", "google pay", "phonepe", "paytm", "online")):
                self.choose_payment("upi")
                return True
            if escape:
                return self.side_question(nlu)
            self.choose_slot_reprompt()
            return True
        if state == "awaiting_confirm":
            if norm in YES or nlu.intent == "checkout":
                self.confirm_order()
                return True
            if norm in NO:
                self.show_cart()
                return True
            if escape:
                return self.side_question(nlu)
            self.choose_payment(self.c.context.get("payment", "cod"))
            return True
        return False

    def choose_slot_reprompt(self) -> None:
        _, _, _, total = self.cart_summary()
        self.say(t("ask_payment", self.lang, total=self.e.money(total)),
                 buttons=[("pay:cod", b("cod", self.lang)), ("pay:upi", b("upi", self.lang))])

    def side_question(self, nlu: NLUResult) -> bool:
        """A question in the middle of checkout: answer it, then show the current step again."""
        self.step_input = False
        if nlu.intent != "faq":
            return False  # cancel, human, cart... leave checkout and handle normally
        state = self.c.state
        self.answer_question(nlu)
        if self.replies:
            self.replies[-1].body += t("reprompt", self.lang)
        self.c.state = state
        {"awaiting_pincode": lambda: self.say(t("ask_pincode", self.lang)),
         "awaiting_address": lambda: self.say(t("address_retry", self.lang)),
         "awaiting_slot": self.ask_slot, "awaiting_payment": self.choose_slot_reprompt,
         "awaiting_confirm": lambda: self.choose_payment(self.c.context.get("payment", "cod"))}[state]()
        return True

    # -------------------------------------------------------------- orders after checkout

    def find_order(self, code: str | None) -> Order | None:
        q = select(Order).where(Order.wa_id == self.c.wa_id)
        if code:
            q = q.where(Order.code == code)
        return self.s.scalar(q.order_by(Order.id.desc()).limit(1))

    def order_status(self, code: str | None) -> None:
        order = self.find_order(code)
        if not order:
            self.say(t("order_not_found" if code else "no_orders", self.lang, code=code or ""), buttons=[("menu", b("menu", self.lang))])
            return
        items = ", ".join(f"{i['label']} {i['name']}" for i in order.items)
        status = STATUS_LABELS.get(order.status, {}).get(self.lang, order.status)
        self.say(t("order_status", self.lang, code=order.code, items=items, status=status, slot=order.slot,
                   total=self.e.money(order.total)), buttons=[("menu", b("menu", self.lang)), ("human", b("human", self.lang))])

    def cancel_order(self, code: str | None, confirmed: bool = False) -> None:
        order = self.find_order(code)
        if not order or order.status in {"cancelled", "delivered"}:
            self.say(t("order_not_found" if code else "no_orders", self.lang, code=code or ""), buttons=[("menu", b("menu", self.lang))])
            return
        if order.status not in CANCELLABLE:
            status = STATUS_LABELS.get(order.status, {}).get(self.lang, order.status)
            self.say(t("cannot_cancel", self.lang, code=order.code, status=status))
            self.start_handoff(f"cancel request for {order.code} ({order.status})", reply=False)
            return
        if not confirmed:
            self.say(t("cancel_confirm", self.lang, code=order.code, total=self.e.money(order.total)),
                     buttons=[(f"cancel_yes:{order.code}", b("yes_cancel", self.lang)), ("cancel_no", b("no_keep", self.lang))])
            return
        was_upi = order.payment_method == "upi" and order.status != "awaiting_payment"
        order.status = "cancelled"
        self.say(t("cancelled", self.lang, code=order.code, refund=t("cancel_refund", self.lang) if was_upi else ""))
        self.notify_owner(f"❌ Order {order.code} cancelled by the customer (+{self.c.wa_id}).")

    # -------------------------------------------------------------- questions, people

    def answer_question(self, nlu: NLUResult, quiet: bool = False) -> bool:
        text = nlu.text
        if nlu.pincode:
            area = self.biz.area_for(nlu.pincode)
            if area:
                self.say(t("deliver_yes", self.lang, area=area, pincode=nlu.pincode, fee=self.e.money(self.biz.delivery_fee),
                           free=self.e.money(self.biz.free_delivery_above)), buttons=[("menu", b("menu", self.lang))])
            else:
                self.say(t("pincode_bad", self.lang, pincode=nlu.pincode), buttons=[("human", b("human", self.lang))])
            self.track("faq")
            return True
        if nlu.items and _has_any(text, INFO_WORDS):
            p = self.biz.by_sku[nlu.items[0].sku]
            days = f"{p.shelf_life_days} day" + ("s" if p.shelf_life_days != 1 else "")
            self.say(t("product_info", self.lang, name=p.name, price=p.price_label(self.biz.currency), storage=STORAGE[p.storage][self.lang],
                       days=days, allergens=", ".join(p.allergens) or "none"),
                     buttons=[(f"prod:{p.sku}", "🛒 Add to cart"[:20]), ("menu", b("menu", self.lang))])
            self.track("faq", interest=p.name)
            return True
        answer, hits = self.e.kb.answer(text)
        if self.e.llm and hits:
            llm_answer = self.e.llm.answer_faq(text, hits, self.lang)
            if llm_answer:
                answer = llm_answer
            elif answer is None or hits[0].score < 4:
                answer = None
        if answer:
            self.say(answer, buttons=[("menu", b("menu", self.lang)), ("human", b("human", self.lang))],
                     footer=f"Source: {hits[0].chunk.title}" if hits else "")
            self.track("faq")
            return True
        if quiet:
            return False
        self.say(t("unknown_answer", self.lang), buttons=[("human", b("human", self.lang)), ("menu", b("menu", self.lang))])
        return True

    def start_handoff(self, reason: str, reply: bool = True) -> None:
        self.c.handoff = True
        self.c.handoff_reason = reason[:200]
        self.c.context["handoff_ack"] = False
        if reply:
            self.say(t("handoff", self.lang, hours=self.biz.hours))
        self.notify_owner(f"🙋 Hand-off: {self.c.name or 'Customer'} (+{self.c.wa_id}) needs a person. Reason: {reason}")

    def handoff(self, reason: str) -> None:
        self.track("human", note=reason)
        self.start_handoff(reason)

    def end_handoff(self) -> None:
        self.c.handoff = False
        self.c.handoff_reason = ""
        self.c.context.pop("handoff_ack", None)

    def bulk(self, nlu: NLUResult) -> None:
        self.track("bulk_inquiry", note=f"Bulk enquiry: {nlu.text[:160]}")
        self.say(t("bulk", self.lang))
        self.start_handoff(f"BULK ORDER lead: {nlu.text[:160]}", reply=False)

    def complaint(self, nlu: NLUResult) -> None:
        self.track("complaint", note=f"Complaint: {nlu.text[:160]}")
        self.say(t("complaint", self.lang))
        self.start_handoff(f"COMPLAINT (priority): {nlu.text[:160]}", reply=False)

    def thanks(self) -> None:
        if self.c.cart:
            _, subtotal = self.e.cart_lines(self.c.cart)
            self.say(t("thanks_cart", self.lang, n=len(self.c.cart), subtotal=self.e.money(subtotal)),
                     buttons=[("checkout", b("checkout", self.lang)), ("cart", b("cart", self.lang))])
        else:
            self.say(t("thanks", self.lang))

    def fallback(self) -> None:
        self.say(t("fallback", self.lang), buttons=self.main_buttons())


def looks_like_question(text: str) -> bool:
    norm = normalize(text)
    return "?" in text or bool(re.match(r"(do|does|can|is|are|will|kya|any|have)\b", norm)) or " kya" in f" {norm}"


def upi_link(upi_id: str, payee: str, amount: float, note: str) -> str:
    """Standard UPI deep link (NPCI spec). Opens GPay/PhonePe/Paytm with the amount filled in."""
    return f"upi://pay?pa={quote(upi_id)}&pn={quote(payee)}&am={amount:.2f}&cu=INR&tn={quote('Order ' + note)}"
