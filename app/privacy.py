"""Private data never goes to an AI model or into the logs.

1. Name, phone and address are typed into a form (POST /api/details), not into the AI chat. No model is asked for them.
2. If a buyer writes them in the chat anyway, mask() swaps them for a tag before the text leaves this app.
3. The model answers with tags. unmask() puts the real values back, on our side only.

Limit: a name or address that the buyer types in the chat before filling the form is not known yet, so only phone
numbers, long numbers and emails can be caught at that point. The chat model is meant to run on the shop's own machine.
"""
import re
from collections.abc import Callable

from .config import settings
from .models import Order

PHONE = re.compile(r"(?:\+?(?:88|৮৮)[\s-]*)?[0০][\s-]*[1১][\s-]*[3-9৩-৯](?:[\s-]*[0-9০-৯]){8}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
LONG_NUMBER = re.compile(r"[0-9০-৯](?:[\s-]*[0-9০-৯]){8,}")  # NID, bank card and similar


def masker(order: Order | None) -> Callable[[str], str]:
    """A function that hides this buyer's details and the shop's name in any text."""
    known = {settings.shop_name: "[SHOP]"}
    if order:
        for value, tag in ((order.name, "[CUSTOMER]"), (order.address, "[ADDRESS]")):
            parts = [value] + re.split(r"[,\n]+" if tag == "[ADDRESS]" else r"\s+", value)
            known |= {p.strip().lower(): tag for p in parts if len(p.strip()) >= 3}
    known = {k.lower(): v for k, v in known.items()}
    pattern = re.compile("|".join(re.escape(k) for k in sorted(known, key=len, reverse=True)), re.I)

    def mask(text: str) -> str:
        text = EMAIL.sub("[EMAIL]", PHONE.sub("[PHONE]", text or ""))
        text = LONG_NUMBER.sub("[NUMBER]", text)
        return pattern.sub(lambda m: known.get(m.group(0).lower(), "[HIDDEN]"), text)
    return mask


def unmask(text: str, order: Order | None) -> str:
    values = {"[SHOP]": settings.shop_name, "[CUSTOMER]": order.name if order else "", "[PHONE]": order.phone if order else "",
              "[ADDRESS]": order.address if order else ""}
    for tag, value in values.items():
        text = text.replace(tag, value)
    return text.strip()
