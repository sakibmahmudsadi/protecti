"""The only place that talks to the chat model. Every text goes through mask() here, so nothing can skip it."""
import json
import re

import httpx

from . import guard
from .config import settings

THINK = re.compile(r"<think>.*?(</think>|$)", re.S)


class LLMError(Exception):
    pass


def chat(messages: list[dict], tools: list[dict], mask) -> dict:
    """One model turn: {'content': str, 'tool_calls': [{'id', 'name', 'args'}]}"""
    safe = [messages[0]] + [{**m, "content": mask(m["content"])} if m.get("content") else m for m in messages[1:]]
    if settings.llm_mode == "offline":
        return _offline(safe)
    try:
        r = httpx.post(f"{settings.llm_base_url}/chat/completions", timeout=120,
                       headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                       json={"model": settings.llm_model, "messages": safe, "tools": tools, "temperature": 0.3, "max_tokens": 2048})
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        raise LLMError(type(e).__name__) from e  # the type only: an error text can repeat what was sent
    calls = []
    for c in msg.get("tool_calls") or []:
        try:
            args = json.loads(c["function"].get("arguments") or "{}")
        except ValueError:
            args = {}
        calls.append({"id": c.get("id") or f"call_{len(calls)}", "name": c["function"]["name"], "args": args if isinstance(args, dict) else {}})
    return {"content": THINK.sub("", msg.get("content") or "").strip(), "tool_calls": calls}


def _offline(messages: list[dict]) -> dict:
    """Scripted replies, so the project runs without a GPU or a key. This is NOT an AI and is labelled so on the page."""
    last = messages[-1]
    say = lambda text: {"content": text, "tool_calls": []}
    use = lambda name, **args: {"content": "", "tool_calls": [{"id": "call_0", "name": name, "args": args}]}
    if last["role"] == "tool":
        out = json.loads(last["content"])
        if "error" in out:
            return say("দুঃখিত, এটা করা গেল না। একটু পরে আবার চেষ্টা করুন।")
        if "products" in out:
            lines = [f"{p['name']}: {p['price']} টাকা" for p in out["products"] if p["in_stock"]]
            return say("আমাদের কাছে আছে:\n" + "\n".join(lines) + "\nকোনটা নেবেন? উপরের বোতামে চাপ দিন।")
        return say(out.get("say") or "ধন্যবাদ।")
    text = last["content"]
    if sku := re.search(r"\(([A-Z]{2}-[A-Z]+)\)(?:\s*x\s*(\d+))?", text):
        return use("set_items", items=[{"sku": sku[1], "qty": int(sku[2] or 1)}])
    return use("confirm_order") if guard.says_yes(text) else use("search_products", query="")
