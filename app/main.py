"""Web pages and API: the buyer's chat, the verification call and the seller's page."""
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import agent, guard, orders, seed, voice
from .config import settings
from .db import Base, SessionLocal, engine, get_db
from .models import Chat, Event, Message, Order, Product

HERE = Path(__file__).parent
COOKIE = "lz_chat"


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed.run(db)
    yield


app = FastAPI(title="Looupz FraudShield, competition edition", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals["settings"] = settings


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method == "POST" and not guard.same_origin(request.headers):
        return JSONResponse({"error": "This form was sent from another site."}, 403)
    res = await call_next(request)
    res.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Referrer-Policy"] = "same-origin"
    return res


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    """For the host and the ping job. Makes no chat and reads no data."""
    return {"ok": True}


# ---------------- buyer ----------------

def my_chat(request: Request, db: Session = Depends(get_db)) -> Chat:
    token = request.cookies.get(COOKIE)
    chat = db.scalar(select(Chat).where(Chat.token == token)) if token else None
    if chat is None:
        raise HTTPException(401, "Open the chat page first.")
    return chat


def _new_chat(request: Request, db: Session, res):
    chat = Chat(token=secrets.token_urlsafe(32))
    db.add(chat)
    db.commit()
    res.set_cookie(COOKIE, chat.token, httponly=True, samesite="strict", secure=request.url.scheme == "https", max_age=86400)
    return res


@app.get("/", response_class=HTMLResponse)
def chat_page(request: Request, db: Session = Depends(get_db)):
    res = templates.TemplateResponse(request, "chat.html", {"products": db.scalars(select(Product).order_by(Product.id)).all()})
    token = request.cookies.get(COOKIE)
    return res if token and db.scalar(select(Chat.id).where(Chat.token == token)) else _new_chat(request, db, res)


@app.post("/new-chat")
def new_chat(request: Request, db: Session = Depends(get_db)):
    return _new_chat(request, db, RedirectResponse("/", 303))


@app.get("/api/chat")
def chat_state(chat: Chat = Depends(my_chat), db: Session = Depends(get_db)):
    order = orders.latest(db, chat)
    return {"messages": [{"id": m.id, "role": m.role, "text": m.text} for m in chat.messages if not m.pending],
            "waiting": bool(chat.needs_person) or any(m.pending for m in chat.messages),
            "need_details": bool(order and order.status == "draft" and not order.phone),
            "call": bool(order and order.status == "needs_call"),
            "order": {"code": order.code, "status": order.status} if order else None}


_reply_lock = threading.Lock()  # shortcut: one AI reply at a time, enough for one local GPU


@app.post("/api/chat")
def chat_send(text: str = Form(...), chat: Chat = Depends(my_chat), db: Session = Depends(get_db)):
    text = guard.clean_text(text)
    if not text:
        raise HTTPException(400, "Write a message.")
    db.add(Message(chat_id=chat.id, role="customer", text=text))
    db.commit()
    with _reply_lock:
        db.refresh(chat)
        if stop := guard.too_many(db, chat):
            chat.needs_person = stop
        elif not chat.needs_person:
            agent.reply(db, chat)
        db.commit()
    return {"ok": True}


@app.post("/api/details")
def details(name: str = Form(""), phone: str = Form(""), address: str = Form(""), area: str = Form(""),
            chat: Chat = Depends(my_chat), db: Session = Depends(get_db)):
    """The delivery form. No AI is called here: code saves the details and writes the summary."""
    order = orders.open_order(db, chat)
    if order is None:
        raise HTTPException(409, "There is no open order.")
    try:
        orders.set_details(db, order, name, phone, address, area)
    except orders.OrderError as e:
        return JSONResponse({"error": str(e)}, 400)
    msg = Message(chat_id=chat.id, role="shop", text=orders.summary(order), summary_order_id=order.id)
    db.add(msg)
    orders.send(db, msg)
    db.commit()
    return {"ok": True}


# ---------------- verification call ----------------

@app.get("/call", response_class=HTMLResponse)
def call_page(request: Request, chat: Chat = Depends(my_chat), db: Session = Depends(get_db)):
    order = orders.latest(db, chat)
    if not order or order.status != "needs_call":
        return RedirectResponse("/", 303)
    return templates.TemplateResponse(request, "call.html", {"order": order})


@app.post("/api/call/test-answer")
def call_test_answer(result: str = Form(...), chat: Chat = Depends(my_chat), db: Session = Depends(get_db)):
    """Stands in for the voice call when there is no Gemini key. Closed as soon as a key is set."""
    order = orders.latest(db, chat)
    if settings.gemini_api_key or not order or result not in ("confirmed", "denied"):
        raise HTTPException(409, "Not available.")
    voice.answer(order.id, result)
    return RedirectResponse("/", 303)


@app.websocket("/ws/call")
async def call_ws(ws: WebSocket):
    with SessionLocal() as db:  # only the buyer of this order may take the call, and only from our own page
        chat = db.scalar(select(Chat).where(Chat.token == ws.cookies.get(COOKIE, "")))
        order = orders.latest(db, chat) if chat else None
        allowed = guard.same_origin(ws.headers) and settings.gemini_api_key and order and order.status == "needs_call" and not guard.ai_limit_reached(db)
    if not allowed:
        await ws.close(code=1008)
        return
    await ws.accept()
    await voice.bridge(ws, order.id)


# ---------------- seller ----------------

basic = HTTPBasic()


def seller(request: Request, creds: HTTPBasicCredentials = Depends(basic)) -> None:
    ip = request.client.host if request.client else "?"
    if len(settings.seller_password) < 12:
        raise HTTPException(503, "Set SELLER_PASSWORD (12 or more characters) in .env.")
    if guard.locked(ip):
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")
    ok = secrets.compare_digest(creds.username.encode(), settings.seller_user.encode())
    if not (secrets.compare_digest(creds.password.encode(), settings.seller_password.encode()) and ok):
        guard.wrong_password(ip)
        raise HTTPException(401, "Wrong name or password", headers={"WWW-Authenticate": "Basic"})


@app.get("/seller", response_class=HTMLResponse, dependencies=[Depends(seller)])
def seller_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "seller.html", {
        "orders": db.scalars(select(Order).order_by(Order.id.desc()).limit(50)).all(),
        "pending": db.scalars(select(Message).where(Message.pending != "").order_by(Message.id)).all(),
        "handed_over": db.scalars(select(Chat).where(Chat.needs_person != "").order_by(Chat.id.desc())).all(),
        "events": db.scalars(select(Event).order_by(Event.id.desc()).limit(20)).all()})


@app.post("/seller/orders/{oid}/{action}", dependencies=[Depends(seller)])
def seller_order(oid: int, action: str, db: Session = Depends(get_db)):
    order = db.get(Order, oid)
    if order is None or action not in ("book", "cancel") or order.status not in ("needs_call", "on_hold"):
        raise HTTPException(409, "This order can't be changed now.")
    try:
        (orders.book if action == "book" else orders.cancel)(db, order, "The seller decided")
    except orders.OrderError as e:
        raise HTTPException(409, str(e)) from e
    db.commit()
    return RedirectResponse("/seller", 303)


@app.post("/seller/messages/{mid}/{action}", dependencies=[Depends(seller)])
def seller_message(mid: int, action: str, text: str = Form(""), db: Session = Depends(get_db)):
    msg = db.get(Message, mid)
    if msg is None or not msg.pending or action not in ("send", "delete"):
        raise HTTPException(409, "This reply was already handled.")
    if action == "send":
        msg.text = guard.clean_text(text) or msg.text
        orders.send(db, msg)
    else:
        msg.chat.needs_person = "You deleted the AI's reply"
        db.delete(msg)
    db.commit()
    return RedirectResponse("/seller", 303)


@app.post("/seller/chats/{cid}/reply", dependencies=[Depends(seller)])
def seller_reply(cid: int, text: str = Form(""), db: Session = Depends(get_db)):
    """A person answers and gives the chat back to the AI."""
    chat = db.get(Chat, cid)
    if chat is None:
        raise HTTPException(404, "No such chat.")
    if text := guard.clean_text(text):
        db.add(Message(chat_id=cid, role="shop", text=text))
    chat.needs_person = ""
    db.commit()
    return RedirectResponse("/seller", 303)
