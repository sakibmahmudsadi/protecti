"""Self-check: the call hangs up even when the model forgets end_call. Fake Gemini and browser, no database.

docker compose run --rm -v ./tests:/srv/tests app python -m tests.test_call
"""
import asyncio
from types import SimpleNamespace as NS

from google import genai

from app import voice

voice._start, voice.answer, voice._save_transcript = lambda _: "rules", lambda *_: True, lambda *_: None


def content(**k):
    empty = dict(interrupted=False, input_transcription=None, output_transcription=None, model_turn=None, turn_complete=False)
    return NS(server_content=NS(**{**empty, **k}), tool_call=None)


ANSWER = [content(input_transcription=NS(text="yes")),
          NS(server_content=None, tool_call=NS(function_calls=[NS(id="1", name="verify_order", args={"result": "confirmed"})]))]
GOODBYE = [content(output_transcription=NS(text="ভালো থাকবেন")), content(turn_complete=True)]


def call(script, limit):
    """Run one call with this model behaviour; return the message types the page got."""
    class Live:
        async def __aenter__(self): return self
        async def __aexit__(self, *_): return False
        async def send_realtime_input(self, **_): pass
        async def send_tool_response(self, **_): pass

        async def receive(self):
            for m in script:
                yield m
            await asyncio.sleep(999)  # end_call never comes

    class Page:
        got = []
        async def send_json(self, m): self.got.append(m["type"])
        async def send_bytes(self, _): pass
        async def receive(self): await asyncio.sleep(999)

    genai.Client = lambda **_: NS(aio=NS(live=NS(connect=lambda **_: Live())))
    asyncio.run(asyncio.wait_for(voice.bridge(Page(), 1), limit))
    return Page.got


assert call(ANSWER + GOODBYE, 5)[-1] == "end"  # says goodbye, forgets to hang up
assert call(ANSWER, 20)[-1] == "end"  # says nothing at all after the answer
print("call hang-up self-check passed")
