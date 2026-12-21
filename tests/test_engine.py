from datetime import timedelta

from sqlalchemy import select

from wabot.db import Contact, Lead, Message, Order, OutboxEvent, utcnow
from wabot.engine import Inbound, upi_link


def orders(db):
    with db.session() as s:
        return s.scalars(select(Order).order_by(Order.id)).all()


def contact(db, wa_id="919811100001"):
    with db.session() as s:
        return s.get(Contact, wa_id)


def test_full_hinglish_order_cod(chat, db):
    chat("hi")
    added = chat.text("aadha kilo kaju katli aur 10 samose bhej do")
    assert "cart mein daal diya" in added and "₹750" in added  # replies in Hinglish
    chat("#checkout", "226010")
    replies = chat("B-42 Vipul Khand, Gomti Nagar")
    assert replies[0].kind == "list"  # delivery slots
    chat("#slot:s2", "#pay:cod")
    done = chat.text("#confirm")
    assert "AS1001" in done
    [order] = orders(db)
    assert order.total == 750 and order.delivery_fee == 0 and order.status == "confirmed"
    assert order.area == "Gomti Nagar" and order.slot == "Today 7-9 PM"
    assert contact(db).cart == {} and contact(db).state == "idle"


def test_upi_order_sends_payment_link(chat, db):
    chat("1 kg gulab jamun", "#checkout", "226016", "House 12, Sector C, Indira Nagar", "#slot:s1", "#pay:upi")
    text = chat.text("#confirm")
    assert "upi://pay?pa=annapurnasweets%40upi" in text and "am=420.00" in text  # 380 + 40 delivery
    assert orders(db)[0].status == "awaiting_payment"


def test_owner_is_notified_of_new_orders(chat, business):
    chat("1 kg kaju katli", "#checkout", "226010", "B-42 Vipul Khand", "#slot:s1", "#pay:cod")
    replies = chat("#confirm")
    owner = [r for r in replies if r.to == business.owner_wa_id]
    assert owner and "New order AS1001" in owner[0].body


def test_min_order_and_free_delivery_nudge(chat):
    text = chat.text("5 samosa")
    assert "free delivery" in text.lower()
    assert "Minimum order" in chat.text("#checkout")


def test_product_card_then_quantity_reply(chat, db):
    replies = chat("rasgulla kitne ka hai")
    assert [bid for bid, _ in replies[0].buttons] == ["add:RG01:0.25", "add:RG01:0.5", "add:RG01:1"]
    assert "₹360" in chat.text("1 kg")
    assert contact(db).cart == {"RG01": 1.0}


def test_question_during_checkout_keeps_the_step(chat, db):
    chat("1 kg besan laddoo", "#checkout", "226012")
    replies = chat("delivery charge kitna hai?")
    assert "₹40" in replies[0].body
    assert contact(db).state == "awaiting_address"
    chat("Plot 9, Ashiyana Colony", "#slot:s4", "#pay:cod", "haan")
    assert orders(db)[0].total == 520


def test_undeliverable_pincode_then_pickup(chat, db):
    assert "don't deliver" in chat.text("2 kg soan papdi", "#checkout", "226030")
    chat("pickup", "#slot:s1", "#pay:cod", "#confirm")
    order = orders(db)[0]
    assert order.delivery_fee == 0 and "Pickup" in order.address


def test_repeat_order_uses_saved_address(chat, db):
    chat("1 kg kalakand", "#checkout", "226007", "7 Mahanagar Extension", "#slot:s1", "#pay:cod", "#confirm")
    greet = chat("hi")
    assert greet[0].buttons[0][0] == "repeat"
    chat("#repeat", "#checkout")
    chat("#addr:saved", "#slot:s3", "#pay:cod", "#confirm")
    assert len(orders(db)) == 2 and orders(db)[1].address == "7 Mahanagar Extension"


def test_track_and_cancel(chat, db):
    chat("2 kg rasgulla", "#checkout", "226002", "11 Charbagh station road", "#slot:s3", "#pay:cod", "#confirm")
    assert "AS1001" in chat.text("mera order kahan hai")
    confirm = chat("cancel my order")
    assert confirm[0].buttons[0][0] == "cancel_yes:AS1001"
    chat("#cancel_yes:AS1001")
    assert orders(db)[0].status == "cancelled"


def test_cannot_cancel_after_dispatch(chat, db):
    chat("2 kg rasgulla", "#checkout", "226002", "11 Charbagh station road", "#slot:s3", "#pay:cod", "#confirm")
    with db.session() as s:
        s.scalar(select(Order)).status = "out_for_delivery"
        s.commit()
    assert "can't be cancelled" in chat.text("cancel order")
    assert contact(db).handoff


def test_handoff_pauses_bot_until_menu(chat, db):
    assert "team" in chat.text("talk to human")
    assert contact(db).handoff
    assert "Our team has your message" in chat.text("hello??")
    assert chat("still waiting") == []  # bot stays quiet while a person handles it
    chat("menu")
    assert not contact(db).handoff


def test_bulk_enquiry_is_hot_lead(chat, db):
    chat("shaadi ke liye 40 kg mithai chahiye")
    with db.session() as s:
        lead = s.get(Lead, chat.wa_id)
        assert lead.tier == "hot" and lead.stage == "sales_qualified"
    assert contact(db).handoff


def test_unknown_question_offers_team(chat):
    replies = chat("do you have a franchise opportunity")
    assert replies[0].buttons[0][0] == "human"


def test_duplicate_webhook_is_processed_once(engine, db):
    msg = Inbound("919811100009", text="1 kg kaju katli", name="A", wa_message_id="wamid.X1")
    assert engine.handle(msg)
    assert engine.handle(msg) == []
    assert contact(db, "919811100009").cart == {"KK01": 1.0}


def test_messages_and_events_are_logged(chat, db):
    chat("hi", "1 kg kaju katli")
    with db.session() as s:
        ins = s.scalars(select(Message).where(Message.direction == "in")).all()
        assert [m.intent for m in ins] == ["greeting", "order"]
        assert s.scalar(select(OutboxEvent).where(OutboxEvent.kind == "lead.upsert")) is not None


def test_cart_reminder_candidates(chat, db):
    chat("1 kg kaju katli")
    with db.session() as s:
        c = s.get(Contact, chat.wa_id)
        c.last_inbound_at = utcnow() - timedelta(hours=3)
        s.commit()
    from wabot.service import BotService

    svc = BotService.__new__(BotService)
    svc.db, svc.engine, svc.sender = db, chat.engine, None
    assert svc.cart_reminders() == 1
    assert svc.cart_reminders() == 0  # only once per idle period


def test_upi_link_format():
    link = upi_link("shop@upi", "My Shop", 499.5, "AS1001")
    assert link == "upi://pay?pa=shop%40upi&pn=My%20Shop&am=499.50&cu=INR&tn=Order%20AS1001"
