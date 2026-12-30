"""Who said what in a call: voices → names, over parts, with the model's slips and without the model;
the pipeline storing it, falling back to plain words, and naming an old call when asked again; the call as a
conversation (its turns, the text to copy; the wire fixture tests/fixtures/call_web.json).

The models are faked (``llm.complete_json``, ``llm.transcribe_turns``, ``llm.transcribe``).

Run: bin/test test_call_speakers  (WRITE_WEB_FIXTURE=1 rewrites tests/fixtures/call_web.json)
"""
import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("call_speakers_test")
os.environ["GEMINI_API_KEY"] = "test-key"  # the models are faked

from core import db, users
from addons import bootstrap as addons_bootstrap

db.migrate()
users.bootstrap()
addons_bootstrap.bootstrap()

from core import llm, paths
from core.db import connection
from addons.phone.calls import analysis, api, chat, conversation, processing, speakers, transcription

FIXTURE = Path(testenv.__file__).parent / "fixtures" / "call_web.json"
OWNER = users.first_admin()
ME = OWNER.name.split()[0]
IN = {"contact": "Maya", "direction": "incoming"}
OUT = {"contact": "Maya", "direction": "outgoing"}
TALK = [("spk:0", "Hello?"), ("spk:1", "Hi,"), ("spk:1", "it's me"), ("spk:0", "What's up")]
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail != "" and not cond else ""))


def said(**who):
    """The model's answer: V1="user", V2="other:Noa"…"""
    voices = []
    for voice, value in who.items():
        side, _, name = value.partition(":")
        voices.append({"voice": voice, "evidence": "", "who": side, "name": name})
    return AsyncMock(return_value={"voices": voices})


async def named(parts, call, model):
    with patch.object(llm, "complete_json", new=model):
        return (await speakers.name_voices(OWNER, parts, call)).splitlines()


async def test_names():
    lines = await named([TALK], IN, said(V1="contact", V2="user"))
    check("the model's answer wins over the direction; one line a turn",
          lines == ["Maya: Hello?", f"{ME}: Hi, it's me", "Maya: What's up"], lines)
    broken = AsyncMock(side_effect=RuntimeError("down"))
    check("no answer: whoever was called spoke first",
          (await named([TALK], IN, broken))[0] == f"{ME}: Hello?" and (await named([TALK], OUT, broken))[0] == "Maya: Hello?")
    lines = await named([TALK], {"contact": "Maya"}, broken)
    check("no answer and no direction: numbered speakers", lines[:2] == ["Speaker 1: Hello?", "Speaker 2: Hi, it's me"], lines)
    check("both voices one side is no answer", (await named([TALK], IN, said(V1="user", V2="user")))[1].startswith("Maya: "))
    check("one side known gives the other", (await named([TALK], OUT, said(V1="user", V2="unknown")))[1].startswith("Maya: "))
    check("opposite the user, nobody in particular is the contact",
          (await named([TALK], IN, said(V1="user", V2="other:Someone else")))[1].startswith("Maya: "))
    check("opposite the contact, a misheard name is the user",
          (await named([TALK], IN, said(V1="contact", V2="other:Oron")))[1].startswith(f"{ME}: "))
    check("a recorded message keeps its name",
          (await named([TALK], OUT, said(V1="other:Recorded message", V2="user")))[0] == "Recorded message: Hello?")
    third = TALK + [("spk:2", "Say hi from me")]
    check("a third voice is someone else", (await named([third], IN, said(V1="user", V2="contact", V3="other")))[-1]
          == "Someone else: Say hi from me")
    lines = await named([TALK], {"contact": "+1 555 0100", "direction": "incoming"}, said(V1="user", V2="contact"))
    check("a contact that is a number", lines[1] == "The other side: Hi, it's me", lines)
    long_name = await named([TALK], {"contact": "Dr: " + "x" * 60}, said(V1="user", V2="contact"))
    check("a long name with a colon stays readable for the app", len(long_name[1].split(": ")[0]) <= 28, long_name)


async def test_parts():
    second = [("spk:0", "The plumber"), ("spk:1", "Tomorrow")]
    model = said(**{"V1": "user", "V2": "contact", "P3-V3": "contact", "Part 3 V4": "user"})
    lines = await named([TALK, "[10:00–20:00 could not be transcribed]", second], IN, model)
    check("each part's voices are named on their own; a failed part stays in place",
          [x for x in lines if x][-3:] == ["[10:00–20:00 could not be transcribed]", "Maya: The plumber", f"{ME}: Tomorrow"], lines)
    prompt = model.await_args.args[0]
    check("the question carries the parts, who called and the words",
          "[Part 2 of 2]" in prompt and f"Maya called {ME}" in prompt and "V4: Tomorrow" in prompt, prompt)
    model = said()
    check("plain words and silence ask nobody", await named(["just words"], IN, model) == ["just words"]
          and await named([[]], IN, model) == [] and not model.await_count)


def test_prompt():
    ctx = {"people": [], "projects": [], "zones": [], "groups": []}
    rule = "Who said what"
    check("the analysis goes by the names only when there are names",
          rule in analysis.build_analysis_prompt(OWNER, f"Maya: hi\n{ME}: hello", IN, ctx)
          and rule not in analysis.build_analysis_prompt(OWNER, "hi hello", IN, ctx))


async def test_pipeline():
    os.makedirs(paths.RECORDINGS_DIR, exist_ok=True)
    with open(os.path.join(str(paths.RECORDINGS_DIR), "c1.m4a"), "wb") as f:
        f.write(b"\x00" * 100)
    with connection() as conn:
        conn.execute("INSERT INTO phone_calls (id, filename, caller, receiver, call_timestamp, transcript, status, "
                     "duration_seconds, direction, user_id, mime_type) VALUES ('c1', 'c1.m4a', 'Maya', 'Me', "
                     "'2020-01-01T10:00:00', 'an old transcript without any names', 'ready', 20, 'incoming', ?, 'audio/mp4')",
                     (OWNER.id,))
        conn.commit()

    def stored():
        with connection() as conn:
            return conn.execute("SELECT transcript FROM phone_calls WHERE id = 'c1'").fetchone()[0]

    done = AsyncMock(return_value=analysis.normalize_analysis({"title": "T", "labels": []}))
    heard = AsyncMock(return_value=TALK)
    with patch.object(processing, "analyze_transcript", new=done), patch.object(llm, "RETRY_SECONDS", 0), \
            patch.object(llm, "complete_json", new=said(V1="user", V2="contact")):
        with patch.object(llm, "transcribe_turns", new=heard):
            await processing.process_call("c1")
            check("resumed: a usable transcript is kept", stored().startswith("an old") and not heard.await_count)
        down = AsyncMock(side_effect=RuntimeError("down"))
        with patch.object(llm, "transcribe_turns", new=down), \
                patch.object(llm, "transcribe", new=AsyncMock(side_effect=llm.SpeakerTranscriptionError(400, "bad"))):
            await processing.process_call("c1", custom_instructions="")
            check("asked again, the models failing: the old transcript is kept", stored().startswith("an old"), stored())
        with patch.object(llm, "transcribe_turns", new=heard):
            await processing.process_call("c1", custom_instructions="")
            check("asked again: an old transcript gets its names",
                  stored() == f"{ME}: Hello?\nMaya: Hi, it's me\n{ME}: What's up", stored())
            check("the speech model is told the two names", heard.await_args.kwargs["words"][0] == ME
                  and heard.await_args.kwargs["words"][-1] == "Maya", heard.await_args)
            await processing.process_call("c1", custom_instructions="")
            check("once named it is not transcribed again", heard.await_count == 1)
        with patch.object(llm, "transcribe_turns", new=down), \
                patch.object(llm, "transcribe", new=AsyncMock(return_value="plain words")):
            path = os.path.join(str(paths.RECORDINGS_DIR), "c1.m4a")
            text = await transcription.transcribe_call_audio(path, "audio/mp4", 20, call=IN)
            check("when the voices can't be told apart: the plain words", text == "plain words", text)


async def test_conversation():
    said_lines = [f"{ME}: Hello?", "Maya: Hi, the quote is 4,200. Gal is here too.", "Gal: Hi: it's me!",
                  "[A part of the call here could not be transcribed]", f"{ME}: תודה, נדבר"]
    with connection() as conn:
        conn.execute("INSERT INTO phone_calls (id, filename, caller, receiver, call_timestamp, created_at, transcript, summary,"
                     " title, duration_seconds, direction, analysis, status, user_id) VALUES ('c2', 'c2.m4a', 'Maya', 'Me',"
                     " '2030-01-07T14:20:00', '2030-01-07 12:30:00', ?, 'Maya got the quote.', 'The kitchen quote', 125, 'incoming',"
                     " ?, 'ready', ?)",
                     ("\n".join(said_lines), json.dumps({"key_facts": [{"kind": "money", "text": "The quote is 4,200"}]}), OWNER.id))
        conn.commit()
    with patch.object(api, "phone_user", lambda request: OWNER):
        data = json.loads((await api.get_call_detail_api(SimpleNamespace(match_info={"id": "c2"}))).text)
    check("each turn has its side", [(t["who"], t["name"]) for t in data["turns"]]
          == [("me", ME), ("contact", "Maya"), ("other", "Gal"), ("", ""), ("me", ME)], data["turns"])
    check("only the name is taken off the words", data["turns"][2]["text"] == "Hi: it's me!", data["turns"][2])
    text = data["copy_text"]
    check("the copied text says what the call is, then every word",
          all(part in text for part in ("# Phone call: The kitchen quote", f"- Me: {ME}", "- With: Maya", "- Also heard: Gal",
                                        "- Length: 2:05", f"- Direction: Maya called {ME}", "## Summary\n\nMaya got the quote.",
                                        "- The quote is 4,200", "**Gal:** Hi: it's me!", f"**{ME}:** תודה, נדבר")), text)
    check("a named call is not offered to be named", data["can_name_speakers"] is False)
    plain = {"contact": "Maya", "transcript": "Hello?\nNote: bring keys and more", "audio_available": True, "key_facts": ["as text"]}
    old = conversation.turns(OWNER, plain)
    check("words nobody is named for stay whole", [(t["who"], t["text"]) for t in old]
          == [("", "Hello?"), ("", "Note: bring keys and more")], old)
    check("an old call with its recording can be named; without it, not",
          conversation.can_name(plain) and not conversation.can_name({**plain, "audio_available": False}))
    check("its text says the speakers are not marked; key facts may be plain strings",
          "who said what is not marked" in conversation.as_text(OWNER, plain, old) and "- as text" in conversation.as_text(OWNER, plain, old))
    check("Ask Dana reads every word of the call", all(line.split(": ", 1)[-1] in chat.call_prompt(OWNER, "c2") for line in said_lines))
    if os.environ.get("WRITE_WEB_FIXTURE"):
        FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    check("fixture: tests/fixtures/call_web.json is what the API gives (WRITE_WEB_FIXTURE=1 rewrites it)",
          json.loads(FIXTURE.read_text()) == data, data)


async def main():
    await test_names()
    await test_parts()
    test_prompt()
    with users.acting_as(OWNER):
        await test_pipeline()
        await test_conversation()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)


asyncio.run(main())
