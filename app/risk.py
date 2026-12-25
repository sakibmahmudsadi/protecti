"""FraudShield: how risky is this cash-on-delivery order, and why?

Fixed rules with points, not a trained model. Every rule that fires adds its points and a plain reason. From CALL_AT
points the buyer gets a verification call. A high score never rejects an order: only the buyer's own answer or the
seller can stop it.
"""
import json
import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import utcnow
from .models import Order

CALL_AT = 30          # points from which the buyer is called
MIN_PARCELS = 3       # a courier record counts only with at least this many parcels
MIN_DELIVERED = 0.6   # under 60% delivered = bad record
MANY_ORDERS = 2       # this many other live orders from the same number in a day
BIG_ORDER = 3         # more pieces than this in one order
ADDRESS_DAYS = 30     # same address with another number within this many days

HISTORY = Path(__file__).parent / "demo_data" / "courier_history.json"


@dataclass
class Risk:
    score: int
    reasons: list[str]
    courier_said: str

    @property
    def needs_call(self) -> bool:
        return self.score >= CALL_AT


def courier_record(phone: str) -> list[dict]:
    """[{courier, delivered, total}]. This edition reads made-up records; the product asks the couriers."""
    return json.loads(HISTORY.read_text(encoding="utf-8")).get(phone, [])


def address_key(s: str) -> str:
    # shortcut: exact match without case, spaces and punctuation; use fuzzy matching when people dodge it
    return "".join(c for c in (s or "").lower() if not re.match(r"[\s.,;:/#()\-_]", c))


def check(db: Session, order: Order) -> Risk:
    found: list[tuple[int, str]] = []

    # 1. What couriers know about this number
    records = [r for r in courier_record(order.phone) if r["total"] > 0]
    said = "; ".join(f"{r['courier']}: {r['delivered']} of {r['total']} delivered" for r in records) or "No courier record"
    rated = [r for r in records if r["total"] >= MIN_PARCELS]
    for r in rated:
        if r["delivered"] / r["total"] < MIN_DELIVERED:
            found.append((50, f"{r['courier']} delivered only {r['delivered']} of {r['total']} parcels to this number"))

    # 2. What this shop knows about this number
    past = db.scalars(select(Order).where(Order.phone == order.phone, Order.id != order.id)).all()
    returned = sum(o.status == "returned" for o in past)
    cancelled = sum(o.status == "cancelled" for o in past)
    if returned:
        found.append((50, f"{returned} returned parcel(s) with this shop"))
    if cancelled >= 2:
        found.append((40, f"{cancelled} cancelled orders with this shop"))
    if not rated and not any(o.status == "delivered" for o in past):
        found.append((30, "New number: not enough delivery history"))

    # 3. Suspicious patterns
    day, month = utcnow() - timedelta(days=1), utcnow() - timedelta(days=ADDRESS_DAYS)
    live = sum(o.created_at > day and o.status in ("awaiting_yes", "needs_call", "on_hold", "booking", "booked") for o in past)
    if live >= MANY_ORDERS:
        found.append((40, f"{live} other orders from this number in one day"))
    if order.pieces > BIG_ORDER:
        found.append((30, f"Unusually large order ({order.pieces} pieces)"))
    key = address_key(order.address)
    others = db.execute(select(Order.phone, Order.address).where(Order.phone.notin_((order.phone, "")), Order.created_at > month))
    if numbers := {p for p, a in others if address_key(a) == key}:
        found.append((40, f"Same address used with {len(numbers)} other number(s) in {ADDRESS_DAYS} days"))

    return Risk(min(100, sum(p for p, _ in found)), [r for _, r in found], said)
