"""Shop owner's dashboard + a WhatsApp-style simulator to try the bot in the browser.

    streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import select

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wabot.db import Contact, Lead, Message, Order  # noqa: E402
from wabot.demo import simulate  # noqa: E402
from wabot.engine import Inbound  # noqa: E402
from wabot.leads import LEAD_FIELDS, lead_row  # noqa: E402
from wabot.service import ORDER_STATUSES, BotService  # noqa: E402

st.set_page_config(page_title="WhatsApp AI Sales Bot", page_icon="💬", layout="wide")

DEMO_WA_ID = "919900012345"
GREEN, TEAL = "#25D366", "#075E54"

st.markdown(
    """
<style>
.block-container {padding-top: 1.6rem;}
.wa-phone {background:#efeae2; border-radius:18px; padding:0; border:1px solid #d9d4cc; overflow:hidden;}
.wa-head {background:#075E54; color:white; padding:10px 14px; font-weight:600; display:flex; gap:10px; align-items:center;}
.wa-head small {font-weight:400; opacity:.85; display:block; font-size:12px;}
.wa-avatar {width:34px; height:34px; border-radius:50%; background:#fff; color:#075E54; display:flex; align-items:center;
            justify-content:center; font-size:18px;}
.wa-body {padding:12px 12px 4px 12px; height:470px; overflow-y:auto; display:flex; flex-direction:column-reverse;}
.wa-msg {max-width:82%; padding:7px 10px 18px 10px; border-radius:8px; margin:3px 0; font-size:14.5px; line-height:1.38;
         position:relative; box-shadow:0 1px .5px rgba(0,0,0,.13); white-space:pre-wrap; word-wrap:break-word; color:#111b21;}
.wa-in {background:#ffffff; align-self:flex-start; border-top-left-radius:0;}
.wa-out {background:#d9fdd3; align-self:flex-end; border-top-right-radius:0;}
.wa-time {position:absolute; right:8px; bottom:3px; font-size:11px; color:#667781;}
.wa-btns {display:flex; flex-direction:column; gap:3px; margin-top:6px; border-top:1px solid #e9edef; padding-top:5px;}
.wa-btn {color:#027eb5; text-align:center; font-size:14px; padding:3px 0;}
.wa-footer {color:#667781; font-size:12px; margin-top:4px;}
.wa-list {color:#027eb5; text-align:center; font-size:14px; border-top:1px solid #e9edef; margin-top:6px; padding-top:5px;}
.kpi {background:#f6fbf7; border:1px solid #e1efe5; border-radius:12px; padding:12px 14px;}
.kpi .v {font-size:26px; font-weight:700; color:#075E54;} .kpi .l {font-size:13px; color:#5b6b63;}
.tag {display:inline-block; padding:1px 8px; border-radius:10px; font-size:12px; margin-right:4px; background:#eef2f1;}
.hot {background:#ffe1dc; color:#b4231a;} .warm {background:#fff1d6; color:#9a5b00;} .cold {background:#e6eef8; color:#2f5d8c;}
</style>
""",
    unsafe_allow_html=True,
)


@st.cache_resource
def service() -> BotService:
    svc = BotService()
    with svc.db.session() as s:
        if s.scalar(select(Order.id).limit(1)) is None:
            simulate(svc, customers=300)
    return svc


svc = service()
biz = svc.business


def money(x: float) -> str:
    return f"₹{x:,.0f}"


def wa_format(text: str) -> str:
    t = html.escape(text)
    t = re.sub(r"\*(.+?)\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w/])_(.+?)_(?![\w])", r"<i>\1</i>", t)
    return t


def bubble(direction: str, text: str, payload: dict | None, at) -> str:
    payload = payload or {}
    extra = ""
    if payload.get("footer"):
        extra += f'<div class="wa-footer">{html.escape(payload["footer"])}</div>'
    if payload.get("buttons"):
        extra += '<div class="wa-btns">' + "".join(f'<div class="wa-btn">{html.escape(b["title"])}</div>'
                                                   for b in payload["buttons"]) + "</div>"
    if payload.get("sections"):
        extra += f'<div class="wa-list">☰ {html.escape(payload.get("list_button", "View options"))}</div>'
    cls = "wa-out" if direction == "in" else "wa-in"  # customer's own messages on the right
    return f'<div class="wa-msg {cls}">{wa_format(text)}{extra}<span class="wa-time">{at:%H:%M}</span></div>'


# ---------------------------------------------------------------------------- sidebar

with st.sidebar:
    st.markdown(f"### 💬 {biz.name}")
    st.caption(f"{biz.tagline} · {biz.city}")
    llm_label = f"Claude ({svc.settings.llm_model})" if svc.settings.llm_enabled else "off (local NLU + extractive answers)"
    st.markdown(f"**Mode:** `{svc.settings.wabot_mode}`  \n**LLM:** {llm_label}")
    st.markdown(f"**Lead sinks:** {', '.join(s.name for s in svc.sinks) or 'none'}")
    st.divider()
    st.markdown("**Delivery**")
    st.caption(f"{len(biz.pincodes)} pincodes · ₹{biz.delivery_fee:.0f} fee, free above ₹{biz.free_delivery_above:.0f} · min ₹{biz.min_order:.0f}")
    st.markdown("**Catalog**")
    st.caption(f"{len(biz.products)} products in {len(biz.categories)} categories")
    st.divider()
    if st.button("🔄 Reset demo data", use_container_width=True):
        svc.db.reset()
        simulate(svc, customers=300)
        st.session_state.pop("last_nlu", None)
        st.rerun()

st.markdown("## 💬 WhatsApp AI Sales Bot")
st.caption("Takes orders, answers FAQs in Hinglish, captures and scores leads, and hands off to a person when needed. "
           "Everything below runs through the same engine as the WhatsApp webhook.")

tab_chat, tab_overview, tab_leads, tab_orders, tab_inbox, tab_quality = st.tabs(
    ["💬 Try the bot", "📈 Overview", "🧲 Leads", "📦 Orders", "🙋 Inbox", "✅ Bot quality"])

# ---------------------------------------------------------------------------- try the bot

with tab_chat:
    def send(text: str = "", button_id: str | None = None) -> None:
        if not text and not button_id:
            return
        if not button_id:
            st.session_state["last_nlu"] = svc.engine.understand(text)
        # Like WhatsApp, a tapped button arrives with its id and its title
        svc.process(Inbound(DEMO_WA_ID, text=text, name="Rohan Mehta", button_id=button_id))

    left, right = st.columns([1.15, 1])
    with svc.db.session() as s:
        msgs = s.scalars(select(Message).where(Message.wa_id == DEMO_WA_ID).order_by(Message.id)).all()
        msgs = [m for m in msgs if m.status not in ("owner_alert", "owner_stored")]
        contact = s.get(Contact, DEMO_WA_ID)
        lead = s.get(Lead, DEMO_WA_ID)
        cart = dict(contact.cart) if contact else {}
        state = contact.state if contact else "idle"
        last_payload = msgs[-1].payload if msgs and msgs[-1].direction == "out" else {}
        last_out = [m for m in msgs if m.direction == "out"]
        last_out_payload = last_out[-1].payload if last_out else {}
    with left:
        bubbles = "".join(bubble(m.direction, m.text, m.payload if m.direction == "out" else None, m.created_at)
                          for m in reversed(msgs[-40:]))
        if not msgs:
            bubbles = ('<div class="wa-msg wa-in">Say <b>hi</b>, or type an order like <i>aadha kilo kaju katli aur 10 samose</i>.'
                       '<span class="wa-time"></span></div>')
        st.markdown(
            f'<div class="wa-phone"><div class="wa-head"><div class="wa-avatar">🍬</div><div>{html.escape(biz.name)}'
            f'<small>Business account · usually replies instantly</small></div></div><div class="wa-body">{bubbles}</div></div>',
            unsafe_allow_html=True,
        )
        # Tappable buttons / list rows of the latest bot message
        opts = [(b["id"], b["title"], b["title"]) for b in last_out_payload.get("buttons", [])]
        for sec in last_out_payload.get("sections", []):
            opts += [(r["id"], r["title"], r["title"] + (f' · {r["description"]}' if r.get("description") else "")) for r in sec["rows"]]
        if opts:
            cols = st.columns(min(3, len(opts)))
            for i, (oid, title, label) in enumerate(opts):
                if cols[i % len(cols)].button(label, key=f"opt-{len(msgs)}-{oid}", use_container_width=True):
                    send(text=title, button_id=oid)
                    st.rerun()
        c1, c2, c3, c4 = st.columns(4)
        samples = ["hi", "aadha kilo kaju katli aur 10 samose", "cod hai kya?", "shaadi ke liye 40 kg mithai"]
        for col, sample in zip((c1, c2, c3, c4), samples, strict=True):
            if col.button(sample, key=f"sample-{sample}", use_container_width=True):
                send(text=sample)
                st.rerun()
        if prompt := st.chat_input("Type a message as the customer (English or Hinglish)…"):
            send(text=prompt)
            st.rerun()
        if st.button("Clear this chat", key="clear-chat"):
            with svc.db.session() as s:
                for m in s.scalars(select(Message).where(Message.wa_id == DEMO_WA_ID)).all():
                    s.delete(m)
                for model in (Lead, Contact):
                    obj = s.get(model, DEMO_WA_ID)
                    if obj:
                        s.delete(obj)
                for o in s.scalars(select(Order).where(Order.wa_id == DEMO_WA_ID)).all():
                    s.delete(o)
                s.commit()
            st.session_state.pop("last_nlu", None)
            st.rerun()

    with right:
        st.markdown("#### 🧠 What the bot understood")
        nlu = st.session_state.get("last_nlu")
        if nlu:
            items = ", ".join(f"{biz.by_sku[i.sku].name} × {i.qty:g}{' kg' if biz.by_sku[i.sku].unit == 'kg' else ''}"
                              for i in nlu.items) or "none"
            st.markdown(
                f'<span class="tag">intent: <b>{nlu.intent}</b></span><span class="tag">confidence {nlu.confidence:.0%}</span>'
                f'<span class="tag">by: {nlu.source}</span><span class="tag">language: {"Hinglish" if nlu.lang == "hi" else "English"}</span>',
                unsafe_allow_html=True)
            st.markdown(f"**Products:** {items}" + (f"  \n**Pincode:** {nlu.pincode}" if nlu.pincode else "")
                        + (f"  \n**Order no.:** {nlu.order_code}" if nlu.order_code else ""))
        else:
            st.caption("Send a message to see intent, products, quantities and language.")
        st.markdown(f"**Conversation step:** `{state}`")
        if cart:
            rows, subtotal = svc.engine.cart_lines(cart)
            st.markdown("**🛒 Cart:** " + ", ".join(f"{r['label']} {r['name']}" for r in rows) + f" = **{money(subtotal)}**")
        st.markdown("#### 🧲 Live lead card (synced to Sheet / CRM)")
        if lead:
            st.markdown(
                f'<span class="tag {lead.tier}">{lead.tier.upper()}</span><span class="tag">stage: {lead.stage}</span>'
                f'<span class="tag">score {lead.score}/100</span><span class="tag">orders {lead.orders}</span>',
                unsafe_allow_html=True)
            st.caption("Interests: " + (", ".join(lead.interests) or "—") + (f" · Area: {lead.area}" if lead.area else ""))
        else:
            st.caption("A lead is created on the first message.")
        with st.expander("📦 Exact WhatsApp Cloud API payload of the last reply"):
            if last_out:
                from wabot.messages import Reply

                p = last_out_payload
                reply = Reply(last_out[-1].text, buttons=[(b["id"], b["title"]) for b in p.get("buttons", [])],
                              sections=[(sec["title"], [(r["id"], r["title"], r["description"]) for r in sec["rows"]])
                                        for sec in p.get("sections", [])], list_button=p.get("list_button", "View options"),
                              footer=p.get("footer", ""))
                st.code(json.dumps(reply.to_whatsapp(DEMO_WA_ID), indent=2, ensure_ascii=False), language="json")
            else:
                st.caption("Nothing sent yet.")

# ---------------------------------------------------------------------------- data for the dashboard


def load_frames():
    with svc.db.session() as s:
        orders = pd.DataFrame([{
            "code": o.code, "wa_id": o.wa_id, "created_at": o.created_at, "total": o.total, "subtotal": o.subtotal,
            "status": o.status, "payment": o.payment_method, "area": o.area, "slot": o.slot,
            "items": "; ".join(f"{i['label']} {i['name']}" for i in o.items), "raw_items": o.items,
        } for o in s.scalars(select(Order)).all()])
        leads = pd.DataFrame([lead_row(lead) for lead in s.scalars(select(Lead)).all()])
        ins = pd.DataFrame([{"wa_id": m.wa_id, "intent": m.intent, "created_at": m.created_at, "confidence": m.confidence}
                            for m in s.scalars(select(Message).where(Message.direction == "in")).all()])
        contacts = pd.DataFrame([{"wa_id": c.wa_id, "name": c.name, "handoff": c.handoff, "reason": c.handoff_reason,
                                  "last": c.last_inbound_at} for c in s.scalars(select(Contact)).all()])
    return orders, leads, ins, contacts


orders_df, leads_df, ins_df, contacts_df = load_frames()
live_orders = orders_df[orders_df["status"] != "cancelled"] if not orders_df.empty else orders_df


def kpi(col, value, label):
    col.markdown(f'<div class="kpi"><div class="v">{value}</div><div class="l">{label}</div></div>', unsafe_allow_html=True)


with tab_overview:
    n_contacts = len(contacts_df)
    buyers = live_orders["wa_id"].nunique() if not live_orders.empty else 0
    revenue = live_orders["total"].sum() if not live_orders.empty else 0
    handoff_contacts = set(ins_df.loc[ins_df["intent"].isin(["human", "complaint", "bulk_order"]), "wa_id"]) if not ins_df.empty else set()
    resolved = 1 - len(handoff_contacts) / n_contacts if n_contacts else 0
    k = st.columns(6)
    kpi(k[0], f"{n_contacts}", "customers chatted (30 days)")
    kpi(k[1], f"{len(live_orders)}", "orders placed on WhatsApp")
    kpi(k[2], money(revenue), "revenue from bot orders")
    kpi(k[3], f"{buyers / n_contacts:.0%}" if n_contacts else "–", "chat-to-order conversion")
    kpi(k[4], money(live_orders["total"].mean()) if len(live_orders) else "–", "average order value")
    kpi(k[5], f"{resolved:.0%}", "chats handled without a person")
    st.write("")
    c1, c2 = st.columns([1.4, 1])
    with c1:
        if not live_orders.empty:
            daily = live_orders.assign(day=live_orders["created_at"].dt.date).groupby("day").agg(orders=("code", "count"),
                                                                                                   revenue=("total", "sum")).reset_index()
            fig = px.bar(daily, x="day", y="revenue", hover_data=["orders"], color_discrete_sequence=[TEAL],
                         labels={"day": "", "revenue": "Revenue (₹)"}, title="Daily revenue from WhatsApp orders")
            fig.update_layout(height=330, margin=dict(l=10, r=10, t=50, b=10), plot_bgcolor="white")
            st.plotly_chart(fig, use_container_width=True)
    with c2:
        if not leads_df.empty:
            order = ["new", "engaged", "cart", "checkout", "customer"]
            rank = {s: i for i, s in enumerate(order)} | {"sales_qualified": 1}
            reached = [int((leads_df["stage"].map(lambda x: rank.get(x, -1)) >= i).sum()) for i in range(len(order))]
            funnel = pd.DataFrame({"stage": ["Messaged", "Asked about products", "Added to cart", "Started checkout", "Ordered"],
                                   "customers": reached})
            fig = px.funnel(funnel, x="customers", y="stage", color_discrete_sequence=[GREEN], title="Sales funnel")
            fig.update_layout(height=330, margin=dict(l=10, r=10, t=50, b=10))
            st.plotly_chart(fig, use_container_width=True)
    c3, c4, c5 = st.columns(3)
    with c3:
        if not live_orders.empty:
            items = pd.DataFrame([i for its in live_orders["raw_items"] for i in its])
            top = items.groupby("name")["amount"].sum().sort_values(ascending=True).tail(8).reset_index()
            fig = px.bar(top, x="amount", y="name", orientation="h", color_discrete_sequence=[TEAL],
                         labels={"amount": "Revenue (₹)", "name": ""}, title="Top products")
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=50, b=10), plot_bgcolor="white")
            st.plotly_chart(fig, use_container_width=True)
    with c4:
        if not ins_df.empty:
            intents = ins_df[~ins_df["intent"].fillna("").str.startswith(("button", "checkout_step"))]
            counts = intents["intent"].value_counts().reset_index()
            counts.columns = ["intent", "messages"]
            fig = px.bar(counts.sort_values("messages"), x="messages", y="intent", orientation="h", color_discrete_sequence=["#34B7F1"],
                         title="Typed messages by intent", labels={"intent": ""})
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=50, b=10), plot_bgcolor="white")
            st.plotly_chart(fig, use_container_width=True)
    with c5:
        if not live_orders.empty:
            by_area = live_orders.groupby("area")["total"].agg(["count", "sum"]).sort_values("sum").tail(8).reset_index()
            fig = px.bar(by_area, x="sum", y="area", orientation="h", hover_data=["count"], color_discrete_sequence=[GREEN],
                         labels={"sum": "Revenue (₹)", "area": ""}, title="Orders by area")
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=50, b=10), plot_bgcolor="white")
            st.plotly_chart(fig, use_container_width=True)
    if not live_orders.empty:
        upi_share = (live_orders["payment"] == "upi").mean()
        st.caption(f"UPI share of orders: {upi_share:.0%} · Free-delivery orders (≥ ₹{biz.free_delivery_above:.0f}): "
                   f"{(live_orders['subtotal'] >= biz.free_delivery_above).mean():.0%}")

with tab_leads:
    st.markdown("#### Leads, as they appear in the Google Sheet / CRM")
    st.caption("One row per WhatsApp number, updated as the customer moves through the funnel. Hot = bulk enquiry or score ≥ 60.")
    if not leads_df.empty:
        f1, f2, f3 = st.columns([1, 1, 2])
        tiers = f1.multiselect("Tier", ["hot", "warm", "cold"], default=["hot", "warm", "cold"])
        stages = f2.multiselect("Stage", sorted(leads_df["stage"].unique()), default=sorted(leads_df["stage"].unique()))
        q = f3.text_input("Search name / area / interest")
        view = leads_df[leads_df["tier"].isin(tiers) & leads_df["stage"].isin(stages)]
        if q:
            mask = view[["name", "area", "interests", "notes"]].astype(str).apply(lambda c: c.str.contains(q, case=False)).any(axis=1)
            view = view[mask]
        t1, t2, t3 = st.columns(3)
        t1.metric("🔥 Hot leads", int((leads_df["tier"] == "hot").sum()))
        t2.metric("Sales-qualified (bulk)", int((leads_df["stage"] == "sales_qualified").sum()))
        t3.metric("Abandoned carts", int(leads_df["stage"].isin(["cart", "checkout"]).sum()))
        st.dataframe(view.sort_values(["score", "updated_at"], ascending=False)[LEAD_FIELDS], use_container_width=True, hide_index=True,
                     height=430, column_config={"score": st.column_config.ProgressColumn("score", min_value=0, max_value=100, format="%d"),
                                                "lifetime_value": st.column_config.NumberColumn("lifetime ₹", format="₹%d")})
        st.download_button("⬇️ Download leads CSV", view[LEAD_FIELDS].to_csv(index=False), "leads.csv", "text/csv")

with tab_orders:
    st.markdown("#### Orders")
    if not orders_df.empty:
        status_filter = st.multiselect("Status", ORDER_STATUSES, default=["awaiting_payment", "confirmed", "preparing", "out_for_delivery"])
        view = orders_df[orders_df["status"].isin(status_filter)].sort_values("created_at", ascending=False)
        st.dataframe(view[["code", "created_at", "items", "total", "payment", "area", "slot", "status"]], use_container_width=True,
                     hide_index=True, height=360, column_config={"total": st.column_config.NumberColumn("total", format="₹%d")})
        st.markdown("**Update an order** (the customer gets a WhatsApp update)")
        u1, u2, u3 = st.columns([1, 1, 1])
        code = u1.selectbox("Order", view["code"].tolist() or orders_df["code"].tolist())
        new_status = u2.selectbox("New status", ORDER_STATUSES, index=3)
        u3.write("")
        if u3.button("Update & notify", use_container_width=True):
            svc.update_order_status(code, new_status)
            st.success(f"{code} → {new_status}. Customer notified on WhatsApp.")
            st.rerun()

with tab_inbox:
    st.markdown("#### Hand-offs waiting for a person")
    open_h = contacts_df[contacts_df["handoff"]] if not contacts_df.empty else contacts_df
    if open_h.empty:
        st.info("No open hand-offs. 🎉")
    else:
        pick = st.selectbox("Conversation", open_h["wa_id"].tolist(),
                            format_func=lambda w: f"{open_h.set_index('wa_id').loc[w, 'name']} (+{w}) · "
                                                  f"{open_h.set_index('wa_id').loc[w, 'reason'][:60]}")
        with svc.db.session() as s:
            convo = s.scalars(select(Message).where(Message.wa_id == pick).order_by(Message.id)).all()
            convo = [m for m in convo if m.status not in ("owner_alert", "owner_stored")]
            bubbles = "".join(bubble(m.direction, m.text, m.payload if m.direction == "out" else None, m.created_at)
                              for m in reversed(convo[-20:]))
        st.markdown(f'<div class="wa-phone"><div class="wa-body" style="height:360px">{bubbles}</div></div>', unsafe_allow_html=True)
        reply = st.text_input("Reply as the shop", placeholder="Hi, this is Ramesh from Annapurna…")
        r1, r2 = st.columns(2)
        if r1.button("Send reply", use_container_width=True) and reply:
            svc.send_text(pick, reply)
            st.rerun()
        if r2.button("Mark resolved (bot takes over)", use_container_width=True):
            svc.resolve_handoff(pick)
            st.rerun()

with tab_quality:
    st.markdown("#### Offline evaluation (runs in CI on every push)")
    path = ROOT / "eval" / "results.json"
    if path.exists():
        from wabot.evaluate import summary_table

        res = json.loads(path.read_text())
        st.markdown(summary_table(res))
        st.caption("Dev set was used while building the rules and training phrases; the held-out set was not used for training. "
                   "Run `python -m wabot.evaluate --json eval/results.json` to refresh.")
        with st.expander("Held-out intent errors"):
            st.dataframe(pd.DataFrame(res["intents_heldout"]["errors"]), use_container_width=True, hide_index=True)
        with st.expander("FAQ retrieval misses"):
            st.dataframe(pd.DataFrame(res["faq"]["errors"]), use_container_width=True, hide_index=True)
    else:
        st.info("Run `python -m wabot.evaluate --json eval/results.json` to create the report.")
