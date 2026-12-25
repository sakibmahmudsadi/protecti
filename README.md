# Looupz FraudShield: competition edition

FinSphere AI, FraudShield challenge.

Looupz protects small online sellers in Bangladesh from fake cash-on-delivery orders. It checks each order, says why an
order looks doubtful, and calls the buyer in Bangla to verify it instead of rejecting them.

> **This is a smaller edition made for the competition.** It has the full FraudShield flow in simple code. It is not the
> source code of our full product. See [What is not here](#what-is-not-here).

## Try it online

**https://protecti.betaprojects.me**

| Page | Login |
|---|---|
| Buyer chat: https://protecti.betaprojects.me | None |
| Seller page: https://protecti.betaprojects.me/seller | Email `judge@protecti.betaprojects.me`, password `Protecti-demo-57b6c8` |

This is a public demo login. Everyone who reads this can see what testers type, so **use made-up names, numbers and
addresses**. Data is erased when the server restarts.

## The flow

```
Buyer chats with the AI -> fills a delivery form -> says yes to the summary
   -> risk check: points and reasons
        under 30 points  -> booked with the courier, no call
        30 or more       -> Bangla AI call -> yes: booked
                                           -> no or unsure: held, the seller decides
```

## Run it

You need Docker.

1. Copy `.env.example` to `.env`. It has the demo login; change it for anything real.
2. Run `docker compose up --build`.
3. Buyer: http://localhost:8000. Seller: http://localhost:8000/seller.

It starts in **offline mode**: chat replies are scripted, so no GPU is needed. Without a Gemini key, two buttons stand in
for the call.

- **Real chat AI:** run a model that can use tools on your own computer, then set `LLM_MODE=local`. We use Qwen3.5-9B
  on 8 GB of VRAM with llama.cpp:
  `llama-server -hf unsloth/Qwen3.5-9B-MTP-GGUF:UD-Q4_K_XL -ngl 99 -c 8192 -np 1 --spec-type draft-mtp --spec-draft-n-max 6 --reasoning off --port 8080`.
  LM Studio works too: set `LLM_BASE_URL` to its port and `LLM_MODEL` to the name it shows.
- **Real voice call:** set `GEMINI_API_KEY`. Use Chrome and headphones.

## Courier booking

A booked order is sent to **Pathao's sandbox** through its merchant API ([`app/courier.py`](app/courier.py)). The sandbox
login in `.env.example` is the one Pathao publishes for developers. The live address is not in the code, so no real parcel
can be booked. If Pathao does not answer, the order is held and the seller can press Book again. With the Pathao lines
empty, a demo parcel number is made instead.

## Three orders to try

Phone numbers, buyers and courier records here are made up. Use "Start as a new buyer" between orders.

| Phone number | What happens |
|---|---|
| `01700000001` | Good courier record: booked with no call |
| `01700000009` | New number: the buyer is called |
| `01700000002` | Courier delivered only 3 of 10 parcels: the buyer is called |

The rules count earlier orders, so a number or address that others used today is called too.\n\n`01700000003` already returned a parcel to this shop. Order more than 3 pieces, or use one address with two numbers, to
see the other rules.

## How the risk check works

[`app/risk.py`](app/risk.py) uses fixed rules with points. It is not a trained model.

| Sign | Points |
|---|---|
| A courier delivered under 60% of 3 or more parcels | 50 |
| A returned parcel with this shop | 50 |
| 2 or more cancelled orders with this shop | 40 |
| 2 or more other orders from this number in one day | 40 |
| Same address used with another number in 30 days | 40 |
| New number without delivery history | 30 |
| More than 3 pieces in one order | 30 |

We chose these limits by judgement. We have not measured precision or recall yet. No gender, religion or other
protected detail is used.

## Safety

| Risk | What the code does | Where |
|---|---|---|
| Private data reaching an AI | Name, phone and address go into a form that calls no AI. Known details, phone numbers and emails in chat text are swapped for tags before sending | `privacy.py`, `llm.py` |
| Private data in the call | Gemini gets only the items and total. The page greets the buyer by name on their own device | `voice.py`, `call.js` |
| The AI inventing prices | Prices come from the database. A reply with an unknown price waits for the seller | `orders.py`, `guard.py` |
| "Ignore your rules" messages | The model can only ask for five actions, and code checks each one | `agent.py`, `orders.py` |
| A demo sending a real parcel | Only Pathao's sandbox address is in the code | `courier.py` |
| The same order booked twice | The order is claimed in one database statement before the courier is called | `orders.py` |
| An order without consent | Code needs a clear yes after the summary was shown | `orders.py` |
| Rejecting a good buyer | No score rejects an order. Only the buyer or the seller can stop it | `risk.py`, `voice.py` |
| Someone else's order or call | Each chat has its own secret cookie, checked on every request | `main.py` |
| Fake forms and password guessing | Same-site check on every form, lockout after 10 wrong passwords | `main.py`, `guard.py` |
| Spam and high AI cost | Limits per chat and per day | `guard.py` |

**Known limits**

- A buyer's voice goes to Google Gemini during the call. The page says so and asks first.
- If a buyer types a name or address in the chat before filling the form, we can't recognise it yet. This is why the chat
  model is meant to run on the shop's own computer.
- Buyer details are not encrypted in the database.
- Booked orders send the name, phone and address to Pathao's shared sandbox. Use made-up ones.

## What is not here

The full product also has Messenger and WhatsApp, live courier connections, phone-line calls, the full dashboard, stock
import, reports and our tuned prompts. That code is private.

## Licence

All rights reserved. See [LICENSE](LICENSE).
