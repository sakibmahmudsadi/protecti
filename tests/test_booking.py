"""Self-check for courier booking, with a fake courier and a throwaway database.

docker compose run --rm -v ./tests:/srv/tests app python -m tests.test_booking
"""
import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/t.db"

from sqlalchemy import select  # noqa: E402

from app import courier, guard, orders, seed  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import Chat, Product  # noqa: E402


def refuse(order):
    raise courier.CourierError("no answer")


Base.metadata.create_all(engine)
db = SessionLocal()
seed.run(db)
chat = Chat(token="t")
db.add(chat)
db.flush()
order = orders.set_items(db, chat, [{"sku": "TS-BLK", "qty": 2}])
orders.set_details(db, order, "Test Buyer", "01700000001", "House 1, Road 1, Test Area, Dhaka", "inside_dhaka")
order.status = "needs_call"
db.commit()
stock = lambda: db.scalar(select(Product.stock).where(Product.sku == "TS-BLK"))
before = stock()

courier.book = refuse  # the courier fails: the order waits, the pieces go back
orders.book(db, order, "test")
db.commit()
assert (order.status, order.parcel_id, stock()) == ("on_hold", "", before)

courier.book = lambda order: "SANDBOX1"
orders.book(db, order, "test")
db.commit()
assert (order.status, order.parcel_id, stock()) == ("booked", "SANDBOX1", before - 2)

try:
    orders.book(db, order, "again")
except orders.OrderError:
    pass
else:
    raise AssertionError("booked twice")
assert stock() == before - 2
assert guard.plain_yes("হ্যাঁ, কনফার্ম") and guard.plain_yes("ok confirm koren")
assert not any(map(guard.plain_yes, ("ok but 2 ta den", "ok?, price koto", "na", "নিব না", "করুন")))
assert guard.SAYS_CONFIRMED.search("অর্ডারটি নিশ্চিত করেছি।") and not guard.SAYS_CONFIRMED.search("নিশ্চিত করতে কনফার্ম লিখুন")
print("booking self-check passed")
