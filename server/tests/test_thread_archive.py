"""The shared thread's archive (core/thread_archive.py): pruned messages move instead of being deleted, grouped
into conversations by a gap, words only from user / Dana text, FTS search of messages and summaries, the live
thread's search, closed conversations waiting for a summary, deleting one, retention, deleting the whole
history (thread + archive), and every read scoped to its user both ways.

Run: bin/test test_thread_archive
"""
import json
import os
import sys
import time

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("thread_archive_test")
os.environ["THREAD_KEEP_MESSAGES"] = "6"
os.environ["THREAD_ARCHIVE_GAP_HOURS"] = "3"
os.environ["OWNER_NAME"] = "Robin"

from core import db, thread, thread_archive, users
from core.db import get_db_connection

db.migrate()
users.bootstrap()
ROBIN = users.first_admin()
GAL = users.create("Gal")

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


HOUR = 3600.0
T0 = time.time() - 10 * 24 * HOUR


def turn(user, at, said, answer, tool=False):
    msgs = [{"role": "user", "content": said}]
    if tool:
        msgs += [{"role": "assistant", "content": None, "tool_calls": [
                     {"id": "t1", "type": "function", "function": {"name": "read_chat_messages", "arguments": "{}"}}]},
                 {"role": "tool", "tool_call_id": "t1", "name": "read_chat_messages", "content": "secret tool words"}]
    msgs.append({"role": "assistant", "content": answer})
    thread.append(user.id, msgs, device="phone" if tool else "web", ts=at)


def live_count(user):
    with get_db_connection() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM thread_messages WHERE user_id = ?", (user.id,)).fetchone()["n"]


# Robin: a morning about the dentist (with a tool call), the same morning an hour later, then a day later the
# flight, then the newest turns that stay in the thread. Gal: one conversation about the boat.
turn(ROBIN, T0, "Book the dentist for Maya next week", "Booked the dentist on Tuesday at 10.", tool=True)
turn(ROBIN, T0 + HOUR, "Remind me the dentist address", "It is on Herzl street, number 5.")
turn(ROBIN, T0 + 30 * HOUR, "When is our flight to Rome", "The flight to Rome leaves Friday at 6.")
turn(ROBIN, T0 + 31 * HOUR, "Thanks, and pack the passports", "Added passports to the packing list.")
turn(GAL, T0, "Check the boat engine oil", "The boat engine oil was changed in May.")
turn(GAL, T0 + HOUR, "Anything else about the boat", "Nothing else about the boat.")
turn(GAL, T0 + 2 * HOUR, "Pump the boat tyres", "Done.")
turn(GAL, T0 + 3 * HOUR, "Boat trailer lights", "Fixed.")
for i in range(3):
    turn(ROBIN, time.time() - (3 - i) * 60, f"Quick question {i} about the garden", f"Garden answer {i}")

convs = thread_archive.conversations(ROBIN.id)["conversations"]
check("prune keeps the newest THREAD_KEEP_MESSAGES in the thread", live_count(ROBIN) == 6, str(live_count(ROBIN)))
with get_db_connection() as conn:
    archived = conn.execute("SELECT COUNT(*) AS n FROM thread_archive WHERE user_id = ?", (ROBIN.id,)).fetchone()["n"]
    seqs = [r["seq"] for r in conn.execute("SELECT seq FROM thread_archive WHERE user_id = ? ORDER BY seq", (ROBIN.id,))]
check("… and the older ones move to the archive with their seq (none lost)", archived == 10 and len(set(seqs)) == 10,
      f"{archived} {seqs}")
check("a gap of 3 hours splits conversations (newest first)", len(convs) == 2
      and convs[1]["messages"] == 6 and convs[0]["messages"] == 4, json.dumps(convs))
check("a conversation keeps its span and devices", convs[1]["started_at"] == round(T0, 3)
      and convs[1]["ended_at"] == round(T0 + HOUR, 3) and convs[1]["devices"] == ["phone", "web"], json.dumps(convs[1]))
one = thread_archive.conversation(ROBIN.id, convs[1]["id"])
check("a conversation's entries are the words only (no tool call, no tool result)",
      [e["role"] for e in one["entries"]] == ["user", "assistant", "user", "assistant"]
      and not any("secret tool words" in e["text"] for e in one["entries"]), json.dumps(one["entries"]))
check("another user's conversation id answers like a missing one",
      thread_archive.conversation(GAL.id, convs[1]["id"]) is None and thread_archive.conversation(ROBIN.id, 99999) is None)
check("conversations list only the user's own",
      all(c["id"] not in {x["id"] for x in convs} for c in thread_archive.conversations(GAL.id)["conversations"]))

hits = thread_archive.search_messages(ROBIN.id, "dentist")
check("message search finds archived words (prefix, Hebrew-safe tokenizer)", hits
      and all(h["conversation_id"] == convs[1]["id"] for h in hits) and "dentist" in hits[0]["snippet"].lower(), str(hits))
check("message search never finds tool results", thread_archive.search_messages(ROBIN.id, "secret") == [])
check("message search is per user (both ways)", thread_archive.search_messages(GAL.id, "dentist") == []
      and thread_archive.search_messages(ROBIN.id, "boat") == [])
check("several words: every word first, then any word",
      len(thread_archive.search_messages(ROBIN.id, "flight Rome")) >= 1
      and thread_archive.search_messages(ROBIN.id, "flight zebra"))
live = thread_archive.search_live(ROBIN.id, thread.THREAD_ID, "garden")
check("the live thread is searchable too (newest first)", len(live) == 6
      and ("Garden answer 2" in live[0]["snippet"] or "Quick question 2" in live[0]["snippet"]), str(live[:2]))
check("live search is per user", thread_archive.search_live(GAL.id, thread.THREAD_ID, "garden") == [])

pending = thread_archive.pending_summaries(ROBIN.id)
check("a conversation is closed once a newer one exists or the thread moved a gap past it",
      [p["id"] for p in pending] == [convs[1]["id"], convs[0]["id"]], str(pending))
gal_pending = thread_archive.pending_summaries(GAL.id)
check("Gal's open conversation (the thread's oldest message is less than a gap later) waits",
      gal_pending == [], str(gal_pending))
thread_archive.set_summary(ROBIN.id, convs[1]["id"], "Booked Maya's dentist on Tuesday; the address is on Herzl",
                           pending[0]["last_seq"])
thread_archive.set_summary(GAL.id, convs[0]["id"], "Robin's words never land on Gal's row", 999)
check("a summary is stored and the conversation leaves the queue",
      [p["id"] for p in thread_archive.pending_summaries(ROBIN.id)] == [convs[0]["id"]]
      and thread_archive.conversation(ROBIN.id, convs[0]["id"])["summary"] == "")
found = thread_archive.search_summaries(ROBIN.id, "Herzl")
check("summaries are searchable", [c["id"] for c in found] == [convs[1]["id"]], str(found))
check("summary search is per user", thread_archive.search_summaries(GAL.id, "Herzl") == [])
both = thread_archive.search_conversations(ROBIN.id, "dentist")
check("conversation search: summary matches first, each with match and snippet",
      both and both[0]["id"] == convs[1]["id"] and both[0]["match"] == "summary", json.dumps(both))
rome = thread_archive.search_conversations(ROBIN.id, "Rome")
check("conversation search falls back to message matches", rome and rome[0]["id"] == convs[0]["id"]
      and rome[0]["match"] == "message", json.dumps(rome))
for _ in range(3):
    thread_archive.summary_failed(ROBIN.id, convs[0]["id"])
check("a conversation that failed three times is left without a summary", thread_archive.pending_summaries(ROBIN.id) == [])

check("deleting another user's conversation does nothing", not thread_archive.delete_conversation(GAL.id, convs[0]["id"]))
check("deleting a conversation removes it with its words", thread_archive.delete_conversation(ROBIN.id, convs[0]["id"])
      and thread_archive.search_messages(ROBIN.id, "Rome") == []
      and len(thread_archive.conversations(ROBIN.id)["conversations"]) == 1)
check("retention deletes what ended before the cut-off (only the user's)",
      thread_archive.expire(ROBIN.id, T0 + 2 * HOUR) == 1 and thread_archive.conversations(ROBIN.id)["conversations"] == []
      and thread_archive.conversations(GAL.id)["conversations"])

thread.clear(GAL.id)
n = thread.delete_history(GAL.id)
with get_db_connection() as conn:
    left = conn.execute("SELECT COUNT(*) AS n FROM thread_archive WHERE user_id = ?", (GAL.id,)).fetchone()["n"]
check("deleting the history empties the thread and the archive", n > 0 and live_count(GAL) == 0 and left == 0
      and thread_archive.conversations(GAL.id)["conversations"] == []
      and thread_archive.search_summaries(GAL.id, "words") == [], f"{n} {left}")
check("… and only that user's", live_count(ROBIN) == 6)
turn(GAL, time.time(), "Hello again", "Hi.")
check("after deleting, the thread starts over", live_count(GAL) == 2 and thread.model_window(GAL.id))

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
if failed:
    print("FAILED:\n  " + "\n  ".join(failed))
    sys.exit(1)
