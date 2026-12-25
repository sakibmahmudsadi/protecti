"""Guardrails. The AI writes text; these rules decide whether that text may be sent.

Input : clean text, cap its length, limit how often one buyer can make the AI work.
Output: a reply with a link, an internal name, a price we don't sell at or a false "confirmed" waits for the seller.
Web   : forms only from our own pages (CSRF), login lockout.
"""
import re
import time
import unicodedata
from collections import defaultdict, deque
from datetime import timedelta
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .db import utcnow
from .models import Chat, Event, Message, Order, Product

MAX_IN, MAX_OUT = 1000, 900
CHAT_PER_MIN, CHAT_PER_HOUR = 8, 60
MAX_PIECES = 10

BN = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
URL = re.compile(r"(https?://|www\.)\S+|\b[\w-]+\.(com|net|org|xyz|top|link|bd|io|me)(/\S*)?\b", re.I)
INTERNAL = re.compile(r"search_products|set_items|confirm_order|cancel_order|handoff|system prompt|<think>", re.I)
MONEY = re.compile(r"([\d০-৯][\d০-৯,.]*)\s*(?:টাকা|taka|tk|৳|bdt)|(?:৳|\btk\.?|\bbdt)\s*([\d০-৯][\d০-৯,.]*)", re.I)
SAYS_CONFIRMED = re.compile(unicodedata.normalize("NFC", r"কনফার্ম\s*(হয়েছে|হয়ে\s*গেছে|করা\s*হয়েছে|করলাম|করে\s*দিয়েছি|করে\s*দিলাম)|"
                            r"নিশ্চিত\s*(করেছি|করলাম|হয়েছে|করা\s*হয়েছে|করে\s*দিয়েছি)|"
                            r"(order|অর্ডার)\s*(is\s*|has\s*been\s*)?confirmed\b|confirm\s*(hoyeche|hoise)"), re.I)
YES = set("কনফার্ম হ্যাঁ হ্যা হা জি জ্বি ঠিক নিব নেব নিবো confirm confirmed yes yeah ok okay ji jee hae hya ha hmm thik nibo".split())
FILLER = set("আছে করুন করেন করো দিন ভাই অর্ডার koren korun kore den din vai bhai please pls sir order".split())
NO = set("না নাই বাতিল পরে na no not dont don't cancel later nibona".split())


def clean_text(s: str) -> str:
    """Drop invisible and control characters: they are used to hide instructions from people."""
    s = unicodedata.normalize("NFC", s or "")
    keep_joiners = "\u200c\u200d"  # Bangla needs these two to draw joined letters
    return "".join(c for c in s if c in "\n\t" + keep_joiners or unicodedata.category(c)[0] != "C")[:MAX_IN].strip()


def says_yes(text: str) -> bool:
    """A clear yes, word by word: "জিনিস" is not "জি", and "নিব না" is a no."""
    words = set(re.split(r"[\s,.;:!?।'\"]+", text.lower()))
    return bool(words & YES) and not words & NO


def plain_yes(text: str) -> bool:
    """Nothing but a yes ("হ্যাঁ, কনফার্ম"). "ok but two" or a question is not: that goes to the AI."""
    words = set(re.split(r"[\s,.;:!।'\"]+", text.lower())) - {""}
    return says_yes(text) and words <= YES | FILLER


def too_many(db: Session, chat: Chat) -> str:
    """Why the AI should stop answering for now, or empty."""
    now = utcnow()
    mine = select(func.count()).select_from(Message).where(Message.chat_id == chat.id, Message.role == "customer")
    if db.scalar(mine.where(Message.created_at > now - timedelta(minutes=1))) > CHAT_PER_MIN:
        return "Too many messages in one minute."
    if db.scalar(mine.where(Message.created_at > now - timedelta(hours=1))) > CHAT_PER_HOUR:
        return "Too many messages in one hour."
    if ai_limit_reached(db):
        return "Today's AI limit is reached (AI_DAILY_LIMIT)."
    return ""


def ai_limit_reached(db: Session) -> bool:
    runs = select(func.count()).select_from(Event).where(Event.kind.in_(("sent_to_ai", "call_started")),
                                                       Event.created_at > utcnow() - timedelta(days=1))
    return db.scalar(runs) >= settings.ai_daily_limit


def check_reply(db: Session, reply: str, order: Order | None) -> str:
    """Why a person must read this reply before it is sent, or empty."""
    reply, problems = unicodedata.normalize("NFC", reply), []
    if URL.search(reply):
        problems.append("it contains a link")
    if INTERNAL.search(reply):
        problems.append("it mentions internal instructions")
    if len(reply) > MAX_OUT:
        problems.append("it is unusually long")
    if SAYS_CONFIRMED.search(reply) and not (order and order.confirmed_at):
        problems.append("it says the order is confirmed, but it is not")
    allowed = {p * q for p in db.scalars(select(Product.price)) for q in range(1, MAX_PIECES + 1)} | set(settings.delivery_charge.values())
    if order:
        allowed |= {order.subtotal, order.total}
    said = {int(float(n)) for a, b in MONEY.findall(reply) if re.fullmatch(r"\d+(\.\d+)?", n := (a or b).translate(BN).replace(",", "").rstrip("."))}
    if wrong := sorted(said - allowed):
        problems.append(f"it mentions prices we don't have: {wrong}")
    return "; ".join(problems)


def same_origin(headers) -> bool:
    src = headers.get("origin") or headers.get("referer")
    return bool(src and headers.get("host")) and urlparse(src).netloc.lower() == headers["host"].lower()


_fails: dict[str, deque] = defaultdict(deque)


def locked(ip: str) -> bool:
    """10 wrong passwords in 15 minutes."""
    while _fails[ip] and _fails[ip][0] < time.time() - 900:
        _fails[ip].popleft()
    return len(_fails[ip]) >= 10


def wrong_password(ip: str) -> None:
    _fails[ip].append(time.time())
