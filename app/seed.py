"""Made-up products and past orders for the demo. No real person or phone number is meant."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Order, OrderItem, Product

PRODUCTS = [("TS-BLK", "Black cotton T-shirt", "টি-শার্ট টিশার্ট কালো tshirt shirt", 850, 20),
            ("HD-NVY", "Navy hoodie", "হুডি নেভি hoodie winter", 1650, 8),
            ("PJ-OFW", "Off-white panjabi", "পাঞ্জাবি সাদা panjabi punjabi", 2450, 6),
            ("CH-KHK", "Khaki chino pant", "প্যান্ট চিনো pant chino", 1350, 10)]


def run(db: Session) -> None:
    if db.scalar(select(Product.id)):
        return
    items = [Product(sku=s, name=n, words=w, price=p, stock=q) for s, n, w, p, q in PRODUCTS]
    db.add_all(items)
    db.add(Order(name="Demo Buyer", phone="01700000003", address="House 5, Road 2, Demo Nagar, Dhaka", area="inside_dhaka",
                 status="returned", outcome="The buyer refused the parcel", items=[OrderItem(product=items[0], qty=1, unit_price=850)]))
    db.commit()
