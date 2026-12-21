"""Database models. SQLite by default, Postgres in production (set DATABASE_URL)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, select
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Contact(Base):
    """One WhatsApp user. Also holds the live conversation state (state machine + cart)."""

    __tablename__ = "contacts"

    wa_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    lang: Mapped[str] = mapped_column(String(4), default="en")  # en | hi (Hinglish)
    state: Mapped[str] = mapped_column(String(32), default="idle")
    cart: Mapped[dict] = mapped_column(MutableDict.as_mutable(JSON), default=dict)  # {sku: qty}
    context: Mapped[dict] = mapped_column(MutableDict.as_mutable(JSON), default=dict)  # pincode, address, slot, payment, ...
    handoff: Mapped[bool] = mapped_column(default=False)
    handoff_reason: Mapped[str] = mapped_column(String(200), default="")
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cart_reminder_sent: Mapped[bool] = mapped_column(default=False)

    messages: Mapped[list[Message]] = relationship(back_populates="contact", order_by="Message.id")


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wa_message_id: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    wa_id: Mapped[str] = mapped_column(ForeignKey("contacts.wa_id"), index=True)
    direction: Mapped[str] = mapped_column(String(4))  # in | out
    kind: Mapped[str] = mapped_column(String(16), default="text")  # text | buttons | list | template | button_reply
    text: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    intent: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="")  # sent | delivered | read | failed | stored
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    contact: Mapped[Contact] = relationship(back_populates="messages")


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    wa_id: Mapped[str] = mapped_column(ForeignKey("contacts.wa_id"), index=True)
    items: Mapped[list] = mapped_column(JSON)  # [{sku, name, qty, unit, price, amount}]
    subtotal: Mapped[float] = mapped_column(Float)
    delivery_fee: Mapped[float] = mapped_column(Float)
    total: Mapped[float] = mapped_column(Float)
    pincode: Mapped[str] = mapped_column(String(6))
    area: Mapped[str] = mapped_column(String(64))
    address: Mapped[str] = mapped_column(Text)
    slot: Mapped[str] = mapped_column(String(40))
    payment_method: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(20), default="placed")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Lead(Base):
    __tablename__ = "leads"

    wa_id: Mapped[str] = mapped_column(ForeignKey("contacts.wa_id"), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    stage: Mapped[str] = mapped_column(String(24), default="new")
    score: Mapped[int] = mapped_column(Integer, default=0)
    tier: Mapped[str] = mapped_column(String(8), default="cold")
    interests: Mapped[list] = mapped_column(JSON, default=list)
    pincode: Mapped[str] = mapped_column(String(6), default="")
    area: Mapped[str] = mapped_column(String(64), default="")
    orders: Mapped[int] = mapped_column(Integer, default=0)
    lifetime_value: Mapped[float] = mapped_column(Float, default=0.0)
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(24), default="whatsapp")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OutboxEvent(Base):
    """Events for external sinks (Sheets, CRM). Delivered with retries so a CRM outage never loses a lead."""

    __tablename__ = "outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32))  # lead.upsert | order.created
    payload: Mapped[dict] = mapped_column(JSON)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


def make_engine(url: str):
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return create_engine(url, **kwargs)


class Database:
    def __init__(self, url: str):
        self.engine = make_engine(url)
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def session(self) -> Session:
        return self.Session()

    def reset(self) -> None:
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)


def next_order_code(session: Session) -> str:
    last = session.scalar(select(Order.id).order_by(Order.id.desc()).limit(1)) or 0
    return f"AS{1001 + last}"
