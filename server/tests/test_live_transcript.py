"""Words on the screen while the user talks (core/live_transcript.py) and the voice socket that shows them, with a
fake Gemini Live server: the setup it is sent, the partial words and none after the stop, the more accurate text of
the whole recording winning over them, the live words standing in when that fails or hears nothing, no words (and no
harm) when the live model refuses or never answers, its price in usage; and the user's own words
(core/spoken_words.py): what core and the add-ons give, cleaned, in turns, capped, kept for a while.

Run: bin/test test_live_transcript
"""
import asyncio
import base64
import json
import os
import sys
from unittest.mock import AsyncMock, patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("live_transcript_test")
from cryptography.fernet import Fernet
os.environ["API_TOKEN"] = "live-transcript-test-env-token"  # a test value: the first admin's token
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key
os.environ["GEMINI_API_KEY"] = "test-key"  # a test value: the speech model and its live partner

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from core import db, users
from addons import bootstrap as addons_bootstrap

db.migrate()
users.bootstrap()
addons_bootstrap.bootstrap()
from core import addons_api, assistant_api, live_transcript, llm, spoken_words, usage, zones
from core.auth import setup_auth
from addons.homeassistant import home_map, hooks as ha_hooks
from addons.people import hooks as people_hooks
from addons.knowledge import hooks as knowledge_hooks, projects

ROBIN = users.first_admin()
TOKEN, _ = users.issue_token(ROBIN.id, "test")
testenv.connect_admin("people")
testenv.connect_admin("knowledge")

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


class FakeGemini:
    """Gemini's Live API: an interim after each piece of ``script`` for every chunk of audio, the final text after
    ``activityEnd``."""

    def __init__(self):
        self.script, self.final, self.mode = [], "", "ok"
        self.setup, self.audio, self.key, self.events = None, b"", None, []

    async def __call__(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.key, self.audio, self.events = request.headers.get("x-goog-api-key"), b"", []
        said = iter(self.script)
        async for msg in ws:
            data = json.loads(msg.data)
            if "setup" in data:
                self.setup = data["setup"]
                if self.mode == "refuse":
                    await ws.close(code=1008, message=b"no")
                    break
                await ws.send_bytes(json.dumps({"setupComplete": {}}).encode())
                continue
            event = data["realtimeInput"]
            self.events.append(next(iter(event)))
            if "audio" in event:
                self.audio += base64.b64decode(event["audio"]["data"])
                text = next(said, None)
                if text is not None:
                    await ws.send_bytes(json.dumps({"serverContent": {"interimInputTranscription": {"text": text}}}).encode())
            if "activityEnd" in event and self.mode != "silent":
                await ws.send_bytes(json.dumps({"serverContent": {"interimInputTranscription": {"text": "too late"}}}).encode())
                await ws.send_bytes(json.dumps({"serverContent": {"inputTranscription": {"text": self.final}}, "usageMetadata": {
                    "promptTokenCount": 100, "responseTokenCount": 10}}).encode())
                await ws.send_bytes(json.dumps({"serverContent": {"generationComplete": True}}).encode())
        return ws


GEMINI = FakeGemini()
CHUNK = b"\x01\x02" * 1600


async def talk(client, *, partial="&partial=1", chunks=3, session="s_live"):
    """One utterance on the voice socket; the frames until the run's text (or its end), and the run's words."""
    ws = await client.ws_connect(f"/api/assistant/voice_stream?session_id={session}{partial}",
                                 headers={"Authorization": f"Bearer {TOKEN}"})
    frames = []
    for _ in range(chunks):
        await ws.send_bytes(CHUNK)
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.1)
    await ws.send_str('{"event": "stop", "sample_rate": 16000}')
    while True:
        frame = await asyncio.wait_for(ws.receive_json(), 10)
        frames.append(frame)
        if frame["type"] in ("transcription", "no_speech", "error", "state"):
            break
    await ws.close()
    return frames


class Started:
    """Stands in for the run of a message: remembers its words, then the socket gets the usual first event."""

    def __init__(self):
        self.words = []

    def __call__(self, user, session_id, text, **kw):
        self.words.append(text)
        raise assistant_api.SessionGone("stop here")


async def test_socket(client):
    started = Started()
    prices = {"gemini/gemini-transcribe-live-1": {"input_cost_per_audio_token": 2e-6, "output_cost_per_token": 1e-5}}
    partials = lambda frames: [f["text"] for f in frames if f["type"] == "transcription_partial"]
    whole = AsyncMock(return_value="turn off the desk lamp")
    with patch.object(assistant_api, "start_agent_task", new=started), patch.object(llm, "transcribe", new=whole), \
            patch.object(spoken_words, "for_user", new=AsyncMock(return_value=["Maya"])), \
            patch.dict(live_transcript.litellm.model_cost, prices):
        GEMINI.script, GEMINI.final = ["turn", "turn", "turn of the"], "turn of the desk lamp"
        frames = await talk(client)
        check("socket: the sentence so far, each time it changes", partials(frames) == ["turn", "turn of the"], frames)
        check("socket: nothing of it after the stop, though the model says more", "too late" not in str(frames), frames)
        check("socket: Dana acts on the whole recording's text, not on the live words",
              started.words == ["turn off the desk lamp"], started.words)
        check("live: the audio arrives whole, between a start and an end", GEMINI.audio == CHUNK * 3
              and GEMINI.events[0] == "activityStart" and GEMINI.events[-1] == "activityEnd", GEMINI.events)
        check("live: the key in a header, the model, the languages and the user's words in the setup",
              GEMINI.key == "test-key" and GEMINI.setup["model"] == "models/gemini-transcribe-live-1"
              and GEMINI.setup["inputAudioTranscription"] == {"languageCodes": ["he", "en"], "customVocabulary": ["Maya"]}
              and GEMINI.setup["realtimeInputConfig"]["automaticActivityDetection"]["disabled"], GEMINI.setup)

        GEMINI.setup = None
        frames = await talk(client, partial="")
        check("socket: an app that did not ask for them gets none, and no live session is opened",
              not partials(frames) and GEMINI.setup is None and len(started.words) == 2, frames)

        whole.side_effect = TimeoutError()
        await talk(client)
        check("socket: the live words stand in when the transcription fails", started.words[-1] == "turn of the desk lamp", started.words)
        whole.side_effect, whole.return_value = None, ""
        await talk(client)
        check("socket: ... and when it hears nothing though words were shown", len(started.words) == 4
              and started.words[-1] == "turn of the desk lamp", started.words)

        GEMINI.script, GEMINI.final = [], ""
        frames = await talk(client)
        check("socket: nothing heard by either: no_speech, nothing runs", frames[-1]["type"] == "no_speech" and len(started.words) == 4, frames)

        whole.return_value = "open the gate"
        GEMINI.mode = "refuse"
        frames = await talk(client)
        check("socket: a live model that refuses costs only the words on the screen",
              not partials(frames) and started.words[-1] == "open the gate", frames)
        whole.side_effect = RuntimeError("the provider is down")
        frames = await talk(client)
        check("socket: both failing is an error", any(f["type"] == "error" for f in frames), frames)

        GEMINI.mode, GEMINI.script = "silent", ["open the"]
        with patch.object(live_transcript, "FINAL_SECONDS", 0.2), patch.object(live_transcript.LiveTranscript.text, "__defaults__", (0.2,)):
            await talk(client)
            check("socket: a live model that never finishes: its last words, after a short wait", started.words[-1] == "open the", started.words)
            await asyncio.sleep(1.4)
        check("live: no session is left behind", not live_transcript._running, live_transcript._running)

        GEMINI.mode, whole.side_effect, whole.return_value, before = "ok", None, "open the gate", len(started.words)
        token, stored = users.issue_token(ROBIN.id, "lost phone")
        ws = await client.ws_connect("/api/assistant/voice_stream?session_id=s_live",
                                     headers={"Authorization": f"Bearer {token}"})
        await ws.send_bytes(CHUNK)
        users.revoke_token(stored.id)
        await ws.send_str('{"event": "stop", "sample_rate": 16000}')
        msg = await asyncio.wait_for(ws.receive(), 10)
        check("socket: a phone removed meanwhile says nothing more: the socket closes and nothing runs",
              msg.type.name in ("CLOSE", "CLOSED", "CLOSING") and len(started.words) == before, (msg, started.words))
    GEMINI.mode = "ok"
    rows = [r for r in usage._buffer if r["model"] == "gemini-transcribe-live-1"]
    check("usage: the live model's calls are counted and priced", rows and rows[0]["kind"] == "transcribe" and rows[0]["user_id"] == ROBIN.id
          and rows[0]["input_tokens"] == 100 and round(rows[0]["cost"], 6) == 0.0003 and rows[0]["units"] == 0.3, rows[:1])


async def test_words():
    check("words: said, not drawn", [spoken_words.clean(w) for w in ("🏠 Home  move", "Maya's lamp", "—", "a", "x" * 41, None, "ועד הבית")]
          == ["Home move", "Maya's lamp", "", "", "", "", "ועד הבית"])
    check("words: the sources take turns, repeats once, up to the limit",
          spoken_words.mix([["Noa", "Gal", "Maya"], ["Kitchen", "noa"], []], limit=4) == ["Noa", "Kitchen", "Gal", "Maya"])
    zones.create(ROBIN, "The office", 32.1, 34.8)
    projects.create_project(ROBIN, "Balcony garden")
    with patch.object(home_map, "known_devices", return_value={"light.a": ("Desk lamp", "Study"), "sensor.b": ("Desk power", "Study"),
                                                               "cover.c": ("Front gate", "")}):
        check("words: home gives its rooms and what one turns on or opens, no sensors",
              [w for w in ha_hooks.spoken_words(ROBIN) if w] == ["Study", "Desk lamp", "Front gate"], ha_hooks.spoken_words(ROBIN))
    with patch.object(people_hooks.cadence, "list_people", return_value=[{"name": "Maya", "aliases": ["מאיה"]}]):
        spoken_words.forget()
        words = await spoken_words.for_user(ROBIN)
    check("words: core's own and the add-ons' together", {"Robin Levi", "The office", "Maya", "מאיה", "Balcony garden"} <= set(words)
          and words.index("Balcony garden") < words.index("People"), words)
    check("words: kept for a while", await spoken_words.for_user(ROBIN) is words)
    spoken_words.forget(ROBIN)
    with patch.object(knowledge_hooks.projects, "active_projects", side_effect=RuntimeError("boom")):
        words = await spoken_words.for_user(ROBIN)
    check("words: an add-on that fails takes nobody else's with it", "The office" in words and "Balcony garden" not in words, words)
    check("words: none without a user", await spoken_words.for_user(None) == [])
    spoken_words.forget()


async def main():
    await test_words()
    fake = web.Application()
    fake.router.add_get("/live", GEMINI)
    server = TestServer(fake)
    await server.start_server()
    os.environ[live_transcript.URL_ENV] = str(server.make_url("/live"))
    app = web.Application()
    setup_auth(app)
    assistant_api.setup(app)
    addons_api.setup(app)
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        await test_socket(client)
        headers = {"Authorization": f"Bearer {TOKEN}"}
        me = await (await client.get("/api/me", headers=headers)).json()
        check("me: the phone learns that the server gives live words", me["speech"] == {"server": True, "live": True}, me)
        key = os.environ.pop("GEMINI_API_KEY")
        me = await (await client.get("/api/me", headers=headers)).json()
        check("me: ... and that it hears nothing without a model", me["speech"] == {"server": False, "live": False}, me)
        os.environ["GEMINI_API_KEY"] = key
    finally:
        await client.close()
        await server.close()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:", *failed, sep="\n  ")
    sys.exit(1 if failed else 0)


asyncio.run(main())
