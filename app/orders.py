"""Orders: build, show, confirm, check, book or hold. The AI can ask for these steps; this code decides if they happen."""
import re

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import courier, guard, risk
from .db import utcnow
from .models import Chat, Event, Message, Order, OrderItem, Product

OPEN = ("draft", "awaiting_yes")


class OrderError(Exception):
    pass


def log(db: Session, kind: str, detail: str) -> None:
    db.add(Event(kind=kind, detail=detail[:2000]))


def normalize_phone(raw: str) -> str | None:
    """A Bangladeshi mobile number as 01XXXXXXXXX, or None."""
    digits = re.sub(r"\D", "", (raw or "").translate(guard.BN)).removeprefix("88")
    return digits if re.fullmatch(r"01[3-9]\d{8}", digits) else None


def latest(db: Session, chat: Chat) -> Order | None:
    return db.scalars(select(Order).where(Order.chat_id == chat.id).order_by(Order.id.desc())).first()


def open_order(db: Session, chat: Chat) -> Order | None:
    o = latest(db, chat)
    return o if o and o.status in OPEN else None


def set_items(db: Session, chat: Chat, items: list[dict]) -> Order:
    """Replace the items of this chat's open order. Prices come from the database, never from the AI."""
    wanted: dict[int, tuple[Product, int]] = {}
    for it in items:
        sku = str(it.get("sku", "")).strip().upper()
        try:
            qty = int(it.get("qty", 1))
        except (TypeError, ValueError):
            raise OrderError("qty must be a whole number.") from None
        p = db.scalar(select(Product).where(Product.sku == sku))
        if p is None:
            raise OrderError(f"No product with SKU {sku}. Use search_products.")
        total = wanted.get(p.id, (p, 0))[1] + qty
        if qty < 1 or total > p.stock:
            raise OrderError(f"{p.name}: only {p.stock} in stock.")
        wanted[p.id] = (p, total)
    if not wanted:
        raise OrderError("Give at least one item.")
    if sum(q for _, q in wanted.values()) > guard.MAX_PIECES:
        raise OrderError(f"At most {guard.MAX_PIECES} pieces in one order. Call handoff for bigger orders.")
    order = open_order(db, chat)
    if order is None:
        order = Order(chat_id=chat.id)
        old = latest(db, chat)
        if old:  # the same buyer orders again: keep their details
            order.name, order.phone, order.address, order.area = old.name, old.phone, old.address, old.area
        db.add(order)
    order.items = [OrderItem(product=p, qty=q, unit_price=p.price) for p, q in wanted.values()]
    order.status, order.summary_at = "draft", None
    db.flush()
    return order


def set_details(db: Session, order: Order, name: str, phone: str, address: str, area: str) -> None:
    """From the form in the chat. These values go to the database and nowhere else."""
    name, address, number = guard.clean_text(name)[:100], guard.clean_text(address)[:300], normalize_phone(phone)
    if len(name) < 3:
        raise OrderError("নাম লিখুন।")
    if not number:
        raise OrderError("সঠিক মোবাইল নম্বর লিখুন (১১ সংখ্যা)।")
    if len(address) < 10 or area not in ("inside_dhaka", "outside_dhaka"):
        raise OrderError("সম্পূর্ণ ঠিকানা লিখুন এবং এলাকা বেছে নিন।")
    order.name, order.phone, order.address, order.area = name, number, address, area


def summary(order: Order) -> str:
    lines = ["অর্ডার সারাংশ:"] + [f"• {i.product.name} × {i.qty} = {i.qty * i.unit_price} টাকা" for i in order.items]
    return "\n".join(lines + [f"ডেলিভারি চার্জ: {order.delivery} টাকা", f"মোট (ক্যাশ অন ডেলিভারি): {order.total} টাকা",
                              f"নাম: {order.name}", f"ফোন: {order.phone}", f"ঠিকানা: {order.address}", "সব ঠিক থাকলে কনফার্ম লিখুন।"])


def send(db: Session, msg: Message) -> None:
    """Show a message to the buyer. If it carries the order summary, the buyer may now say yes to it."""
    msg.pending, msg.created_at = "", utcnow()
    order = db.get(Order, msg.summary_order_id) if msg.summary_order_id else None
    if order and order.status in OPEN:
        order.status, order.summary_at = "awaiting_yes", utcnow()


def confirm(db: Session, chat: Chat) -> Order:
    """The buyer said yes in the chat: check the risk, then book a clean order or ask for a call."""
    order = open_order(db, chat)
    if order is None or order.status != "awaiting_yes":
        raise OrderError("The buyer has not seen the order summary yet.")
    last = db.scalars(select(Message).where(Message.chat_id == chat.id, Message.role == "customer").order_by(Message.id.desc())).first()
    if not last or last.created_at <= order.summary_at or not guard.says_yes(last.text):
        raise OrderError("The buyer has not clearly said yes to the summary. Ask them to write 'কনফার্ম'.")
    order.confirmed_at = utcnow()
    r = risk.check(db, order)
    order.risk_score, order.risk_reasons, order.courier_said = r.score, r.reasons, r.courier_said
    log(db, "risk_check", f"{order.code}: {r.score} points. {'; '.join(r.reasons) or 'no warning signs'}")
    if r.needs_call:
        order.status = "needs_call"
    else:
        book(db, order, "Clean order: booked without a call")
    return order


def book(db: Session, order: Order, why: str) -> None:
    """Take the pieces from stock and give the parcel to the courier. If the courier fails, the order waits on hold."""
    db.flush()
    # one statement, so two clicks or two "yes" can't send the same order to the courier twice
    # shortcut: if the server stops during the courier call the order stays "booking"; add a retry for real use
    mine = db.execute(update(Order).where(Order.id == order.id, Order.status.notin_(("booking", "booked", "cancelled")))
                      .values(status="booking"))
    if not mine.rowcount:
        raise OrderError(f"{order.code} is already booked, being booked or cancelled.")
    for i in order.items:  # the check and the change are one statement, so two buyers can't both get the last piece
        done = db.execute(update(Product).where(Product.id == i.product_id, Product.stock >= i.qty).values(stock=Product.stock - i.qty))
        if not done.rowcount:
            db.rollback()
            raise OrderError(f"{i.product.name} is out of stock.")
    db.commit()  # never hold a database lock while the courier answers
    try:
        order.parcel_id = courier.book(order)
    except courier.CourierError as e:
        for i in order.items:
            db.execute(update(Product).where(Product.id == i.product_id).values(stock=Product.stock + i.qty))
        hold(db, order, f"Courier booking failed: {e}. Press Book to try again")
        return
    order.status, order.outcome = "booked", why
    log(db, "booked", f"{order.code}: {why}. Parcel {order.parcel_id}")


def hold(db: Session, order: Order, why: str) -> None:
    order.status, order.outcome = "on_hold", why
    log(db, "on_hold", f"{order.code}: {why}")


def cancel(db: Session, order: Order, why: str) -> None:
    if order.status in ("booking", "booked", "cancelled"):
        raise OrderError(f"{order.code} is already {order.status}.")
    order.status, order.outcome = "cancelled", why
    log(db, "cancelled", f"{order.code}: {why}")
