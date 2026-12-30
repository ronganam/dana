"""The history of model calls (core/model_history.py): off by default; on, a LiteLLM call and a TypeSafe request are kept whole and read back; repeated messages are stored once; images are left out; a purged notification is kept as it last was; what a user deletes is forgotten in every month; old months and too many MB are dropped; a failure never reaches the call.

Run: bin/test test_model_history
"""
import asyncio
import base64
import datetime
import io
import json
import os
import sys
import time

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("model_history_test")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")
os.environ.pop("HISTORY_DAYS", None)

import httpx
import litellm

from core import db, users

db.migrate()
users.bootstrap()
from core import backups, clock, llm, model_history, usage
from core.db import get_db_connection
from addons.phone.notifications import judges, retention, store, triage
from cli import main as cli_main

OWNER = users.first_admin()
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


_real = litellm.acompletion


async def mocked(**kwargs):
    return await _real(**{**kwargs, "mock_response": "hello there"})

litellm.acompletion = mocked


async def settle(n):
    """LiteLLM reports a call from its own worker, a moment later."""
    for _ in range(400):
        if len(model_history._buffer) >= n:
            return
        await asyncio.sleep(0.01)


def add_note(nid, text, days_old, package="com.whatsapp"):
    at = (clock.now() - datetime.timedelta(days=days_old)).isoformat(timespec="seconds")
    with get_db_connection() as conn:
        conn.execute("INSERT INTO notifications (id, user_id, package, app_name, title, text, posted_at, content_hash, "
                     "bucket, removed_reason) VALUES (?, ?, ?, 'WhatsApp', 'Gal', ?, ?, ?, 'needs_you', 'opened')",
                     (nid, OWNER.id, package, text, at, nid))
        conn.commit()


def wait_forget():
    import threading
    for t in threading.enumerate():
        if t.name == "history-forget":
            t.join()


async def main():
    with users.acting_as(OWNER):
        await llm.complete([{"role": "user", "content": "hi"}], purpose="chat")
        await asyncio.sleep(0.3)
        check("off by default: nothing queued, no folder", not model_history._buffer and not model_history.folder().exists())

        model_history.DAYS = 90
        image = "data:image/png;base64," + base64.b64encode(os.urandom(6000)).decode()
        first = [{"role": "system", "content": "You are Dana. " * 200}, {"role": "user", "content": "קנה חלב \ud83d"}]
        await llm.complete(first, purpose="chat", ref="session:s1")
        await settle(1)
        with usage.scope(session="s1"):
            await llm.complete([*first, {"role": "assistant", "content": "ok"}, {"role": "user", "content": [
                {"type": "text", "text": "and this?", "cache_control": {"type": "ephemeral"}},
                {"type": "image_url", "image_url": {"url": image}}]}], purpose="chat", ref="session:s1")
            await settle(2)

        reply = {"category": {"choice": "other"}, "priority": {"score": 1}, **{q: {"noul": 0.1} for q in triage.NOUL_QUESTIONS}}
        client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"answers": reply})))
        await judges.ask({"notification": {"text": "milk?"}}, me="Robin", api_key="k", client=client, ref="notification:n1")
        check("three calls written", model_history.flush_sync() == 3)

    got = list(model_history.calls())
    chat = [c for c in got if c["purpose"] == "chat"]
    check("a chat call is read back whole, a lone surrogate included",
          len(chat) == 2 and [m["content"] for m in chat[0]["request"]["messages"][-1:]] == ["קנה חלב \ud83d"]
          and chat[0]["answer"]["message"]["content"] == "hello there" and chat[0]["user_id"] == OWNER.id, chat[:1])
    second = json.dumps(chat[1]["request"], ensure_ascii=True)
    check("images are left out, cache marks too", image not in second and "left_out_bytes" in second
          and "cache_control" not in second)
    with model_history._open(model_history.files()[-1]) as conn:
        n = sum(b"You are Dana" in model_history.zlib.decompress(d) for (d,) in conn.execute("SELECT data FROM parts"))
    check("a repeated message is stored once", n == 1, n)
    jev = next(iter(model_history.calls(ref="notification:n1")), {})
    check("a TypeSafe request is kept with its answers", jev.get("request", {}).get("state") == {"notification": {"text": "milk?"}}
          and jev["answer"] == reply and jev["kind"] == "decision", jev)
    check("the file is the owner's alone", model_history.files()[-1].stat().st_mode & 0o077 == 0)
    check("a backup leaves it out", not any("history" in name for name, _ in backups.data_files()[1]))

    # A notification deleted for its age stays here; one the user has deleted goes.
    add_note("old1", "come at 8", 99)
    add_note("old2", "sale", 99, "com.shop")
    add_note("new1", "hey", 1)
    check("retention still deletes", retention.purge_old(OWNER) == 2)
    kept = {r["id"]: r for r in model_history.items("notification")}
    check("purged notifications are kept as they last were", set(kept) == {"old1", "old2"}
          and kept["old1"]["text"] == "come at 8" and kept["old1"]["removed_reason"] == "opened", kept)
    store.delete_package(OWNER, "com.shop")
    wait_forget()
    check("forgetting an app forgets it here", [r["id"] for r in model_history.items("notification")] == ["old1"])

    other = model_history.folder() / "2020-01.sqlite3"
    with model_history._open(other, write=True) as conn:
        model_history._insert_call(conn, {**{k: "" for k in model_history._META}, "ts": 1577900000.0, "user_id": OWNER.id,
                                          "session": "s1", "purpose": "chat", "cost": None,
                                          "request": {"messages": [{"content": "secret words"}]}, "answer": "x"})
    model_history.forget(OWNER.id, session="s1")
    left = list(model_history.calls())
    check("a deleted chat is forgotten in every month, its text too", not any(c["session"] == "s1" for c in left)
          and not any(b"secret" in model_history.zlib.decompress(d)
                      for (d,) in __import__("sqlite3").connect(other).execute("SELECT data FROM parts")))
    check("other calls stay whole", any(c["ref"] == "notification:n1" and c["request"]["state"] for c in left))

    out = io.StringIO()
    code = cli_main.main(["history", "calls", "--purpose", "notification_triage"], stdout=out)
    check("the command prints JSON lines", code == 0 and json.loads(out.getvalue().splitlines()[0])["ref"] == "notification:n1")

    check("months past HISTORY_DAYS are dropped", model_history.tidy_sync() == ["2020-01.sqlite3"] and len(model_history.files()) == 1)
    model_history.MAX_MB, before = 1, model_history.files()[0]
    (model_history.folder() / f"{clock.now() - datetime.timedelta(days=32):%Y-%m}.sqlite3").write_bytes(b"x" * 2_000_000)
    model_history.tidy_sync()
    check("over HISTORY_MAX_MB the oldest goes, never the current month", model_history.files() == [before])

    # Trouble writing is not the caller's.
    real, model_history._open = model_history._open, lambda *a, **k: (_ for _ in ()).throw(OSError("disk full"))
    usage.record(kind="decision", purpose="notification_triage", model="m", cost=0.0, request={"state": {}}, answer={})
    await usage._history_flush()
    check("a failed write keeps the call queued and raises nothing", len(model_history._buffer) == 1)
    for _ in range(model_history.BUFFER_MAX + 5):
        usage.record(kind="decision", purpose="notification_triage", model="m", cost=0.0, request={"state": {}}, answer={})
    check("the queue has a limit", len(model_history._buffer) == model_history.BUFFER_MAX)
    model_history._open = real
    model_history.flush_sync()

    users.create("Noa")
    model_history.forget(OWNER.id)
    check("forgetting a user leaves nothing of theirs", not list(model_history.calls(user_id=OWNER.id))
          and not list(model_history.items("notification", user_id=OWNER.id)))


asyncio.run(main())
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
