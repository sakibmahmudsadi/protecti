from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, utcnow


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    words: Mapped[str] = mapped_column(Text, default="")  # extra search words, Bangla and Banglish
    price: Mapped[int]  # taka
    stock: Mapped[int] = mapped_column(default=0)


class Chat(Base):
    __tablename__ = "chats"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(60), unique=True)  # the buyer's cookie
    needs_person: Mapped[str] = mapped_column(Text, default="")  # why the AI handed over; empty = the AI answers
    messages: Mapped[list["Message"]] = relationship(order_by="Message.id", back_populates="chat")


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id"))
    role: Mapped[str] = mapped_column(String(10))  # customer | shop
    text: Mapped[str] = mapped_column(Text)
    pending: Mapped[str] = mapped_column(Text, default="")  # why the seller must check it first; empty = sent
    summary_order_id: Mapped[int | None]  # set when this message carries an order summary
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    chat: Mapped[Chat] = relationship(back_populates="messages")


class Order(Base):
    """draft > awaiting_yes > needs_call | booked ; needs_call > booked | on_hold ; on_hold > booked | cancelled"""
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int | None] = mapped_column(ForeignKey("chats.id"))
    status: Mapped[str] = mapped_column(String(20), default="draft")
    name: Mapped[str] = mapped_column(String(100), default="")
    phone: Mapped[str] = mapped_column(String(20), default="", index=True)
    address: Mapped[str] = mapped_column(Text, default="")
    area: Mapped[str] = mapped_column(String(20), default="")
    risk_score: Mapped[int | None]  # None = not checked yet
    risk_reasons: Mapped[list] = mapped_column(JSON, default=list)
    courier_said: Mapped[str] = mapped_column(Text, default="")
    outcome: Mapped[str] = mapped_column(Text, default="")  # why it was booked, held or cancelled
    parcel_id: Mapped[str] = mapped_column(String(40), default="")
    summary_at: Mapped[datetime | None]
    confirmed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    items: Mapped[list["OrderItem"]] = relationship(cascade="all, delete-orphan")

    @property
    def code(self) -> str:
        return f"LZ{self.id:05d}"

    @property
    def pieces(self) -> int:
        return sum(i.qty for i in self.items)

    @property
    def subtotal(self) -> int:
        return sum(i.qty * i.unit_price for i in self.items)

    @property
    def delivery(self) -> int:
        from .config import settings
        return settings.delivery_charge.get(self.area, 0)

    @property
    def total(self) -> int:
        return self.subtotal + self.delivery


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    qty: Mapped[int]
    unit_price: Mapped[int]
    product: Mapped[Product] = relationship()


class Event(Base):
    """What the system did on its own. Text is masked before it is stored (see privacy.py)."""
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(30), index=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
