"""Courier booking on Pathao's SANDBOX only. The live address is not in this code, so no real parcel can be booked.

The courier gets the buyer's name, phone and address because it has to deliver there. No AI is involved.
"""
import secrets

import httpx

from .config import settings

BASE = "https://courier-api-sandbox.pathao.com"
TIMEOUT = 60  # seconds: the sandbox can take 20


class CourierError(Exception):
    pass


def book(order) -> str:
    """The parcel number. Without Pathao settings it is a demo number and nothing is sent anywhere."""
    login = settings.pathao_login
    if not all(login.values()) or not settings.pathao_store_id.isdigit():
        return "DEMO-" + secrets.token_hex(4).upper()
    try:
        with httpx.Client(base_url=BASE, timeout=TIMEOUT) as http:
            r = http.post("/aladdin/api/v1/issue-token", json={**login, "grant_type": "password"})
            token = r.json().get("access_token")
            if not token:
                raise CourierError(f"Pathao login failed ({r.status_code})")
            r = http.post("/aladdin/api/v1/orders", headers={"Authorization": f"Bearer {token}"}, json={
                "store_id": int(settings.pathao_store_id), "merchant_order_id": order.code,
                "recipient_name": order.name[:100], "recipient_phone": order.phone, "recipient_address": order.address[:220],
                "delivery_type": 48, "item_type": 2,  # normal delivery, parcel
                "item_quantity": order.pieces, "item_weight": min(10.0, max(0.5, 0.5 * order.pieces)),
                "amount_to_collect": order.total,
                "item_description": ", ".join(f"{i.product.name} x{i.qty}" for i in order.items)[:250]})
            body = r.json()
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        raise CourierError(f"Pathao did not answer properly ({type(e).__name__})") from e
    parcel = (body.get("data") or {}).get("consignment_id")
    if r.is_error or not parcel:
        fields = ", ".join(body.get("errors") or {})  # field names only: the messages can repeat the buyer's details
        raise CourierError(f"Pathao refused the booking ({r.status_code}{': ' + fields if fields else ''})")
    return str(parcel)
