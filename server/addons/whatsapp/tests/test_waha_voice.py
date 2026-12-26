"""Tests for inbound WhatsApp (WAHA) voice-message handling.

Standalone script (matches the repo's test convention):

    bin/test test_waha_voice

Covers the filters (1:1 only, incoming only, voice notes only), dedup of WAHA
webhook redeliveries, and the download -> transcribe -> announce pipeline with all
network calls mocked (the announced event carries the transcript to the phone
addon: addons/phone/notifications/voice.py). The events run for the first admin's whatsapp connection
(imported from the env values below), as addons/whatsapp/events.py
does for a routed event (routing itself: test_whatsapp_users.py).
"""

import asyncio
import os
import sys

# core.paths reads DATABASE_PATH at import time -> isolate before any import.
import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("waha_test")
from cryptography.fernet import Fernet
os.environ["CREDENTIALS_KEY"] = Fernet.generate_key().decode()  # a throwaway key for the fake credentials

from unittest.mock import AsyncMock, MagicMock, patch

from core import db, users
from addons import bootstrap as addons_bootstrap
from core.addons import store
from addons.whatsapp import events as wa

db.migrate()
users.bootstrap()
addons_bootstrap.bootstrap()
testenv.connect_admin("homeassistant", credentials={"host": "https://ha.test/", "token": "test-token"})
testenv.connect_admin("whatsapp", credentials={"url": "https://waha.test/api/", "api_key": "test-waha-key",
                                               "session": "default"})
USER = users.first_admin()
CONN = store.require(USER, "whatsapp")


def make_payload(**overrides):
    payload = {
        "id": "false_100000000000417@lid_3A00000000000000AB01",
        "timestamp": 1792271419,
        "from": "100000000000417@lid",
        "fromMe": False,
        "body": None,
        "hasMedia": True,
        "media": {"url": "https://waha.test/api/files/voice.ogg", "mimetype": "audio/ogg; codecs=opus", "filename": None},
        "_data": {
            "key": {"remoteJid": "100000000000417@lid", "fromMe": False},
            "pushName": "מאיה כהן",
            "message": {"audioMessage": {"mimetype": "audio/ogg; codecs=opus", "ptt": True, "seconds": 31}},
        },
    }
    payload.update(overrides)
    return payload


def make_event(payload=None, event="message"):
    return {"event": event, "session": "default", "engine": "NOWEB", "payload": payload or make_payload()}


class _FakeResponse:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text

    def json(self):
        return self._json


class _FakeClient:
    """Minimal stand-in for httpx.AsyncClient used as an async context manager."""

    def __init__(self, response):
        self._response = response
        self.get_calls = []
        self.post_calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kwargs):
        self.get_calls.append((url, kwargs))
        return self._response

    async def post(self, url, **kwargs):
        self.post_calls.append((url, kwargs))
        return self._response


def _patch_pipeline(transcript="שלום מה קורה"):
    """Patch the network-dependent steps of process_event."""
    return (
        patch.object(wa, "download_media_bytes", new=AsyncMock(return_value=b"fake-audio")),
        patch.object(wa.llm, "transcribe", new=AsyncMock(return_value=transcript)),
        patch.object(wa, "get_chat_id_to_name_map", new=AsyncMock(return_value={})),
        patch.object(wa.event_types, "announce_message", new=MagicMock(return_value={})),
    )


def transcripts(announce) -> list:
    """The transcripts the announced messages carried (empty ones left out)."""
    return [c.args[3] for c in announce.call_args_list if len(c.args) > 3 and c.args[3]]


async def test_direct_voice_is_transcribed_and_notified():
    wa._SEEN_MESSAGE_IDS.clear()
    p_dl, p_tr, p_map, p_notify = _patch_pipeline("תזכיר לי לקנות חלב")
    with p_dl, p_tr as tr, p_map, p_notify as notify:
        await wa.process_event(CONN, make_event())
    tr.assert_awaited_once()
    # The model gets a cleaned mimetype (no codecs parameter).
    assert tr.await_args.args[1] == "audio/ogg", tr.await_args
    notify.assert_called_once()
    args = notify.call_args.args
    assert args[0].id == CONN.user.id, args
    assert transcripts(notify) == ["תזכיר לי לקנות חלב"], args
    print("✓ 1:1 voice note -> transcribed, announced with its transcript")


async def test_group_voice_is_ignored():
    wa._SEEN_MESSAGE_IDS.clear()
    p_dl, p_tr, p_map, p_notify = _patch_pipeline()
    payload = make_payload()
    payload["from"] = "1234-5678@g.us"
    payload["id"] = "false_1234-5678@g.us_GROUPID"
    with p_dl, p_tr as tr, p_map, p_notify as notify:
        await wa.process_event(CONN, make_event(payload))
    tr.assert_not_awaited()
    assert not transcripts(notify)
    print("✓ group voice note ignored")


async def test_outgoing_message_is_ignored():
    wa._SEEN_MESSAGE_IDS.clear()
    p_dl, p_tr, p_map, p_notify = _patch_pipeline()
    with p_dl, p_tr as tr, p_map, p_notify as notify:
        await wa.process_event(CONN, make_event(make_payload(fromMe=True)))
    tr.assert_not_awaited()
    assert not transcripts(notify)
    print("✓ outgoing message ignored")


async def test_non_voice_media_is_ignored():
    wa._SEEN_MESSAGE_IDS.clear()
    p_dl, p_tr, p_map, p_notify = _patch_pipeline()
    payload = make_payload(media={"url": "https://waha.test/api/files/pic.jpg", "mimetype": "image/jpeg"})
    payload["_data"]["message"] = {"imageMessage": {}}
    with p_dl, p_tr as tr, p_map, p_notify as notify:
        await wa.process_event(CONN, make_event(payload))
    tr.assert_not_awaited()
    assert not transcripts(notify)
    print("✓ non-voice media ignored")


async def test_audio_file_without_ptt_is_ignored():
    wa._SEEN_MESSAGE_IDS.clear()
    p_dl, p_tr, p_map, p_notify = _patch_pipeline()
    payload = make_payload()
    payload["_data"]["message"]["audioMessage"]["ptt"] = False
    with p_dl, p_tr as tr, p_map, p_notify as notify:
        await wa.process_event(CONN, make_event(payload))
    tr.assert_not_awaited()
    assert not transcripts(notify)
    print("✓ forwarded audio file (ptt=false) ignored")


async def test_missing_ptt_flag_is_permissive():
    wa._SEEN_MESSAGE_IDS.clear()
    p_dl, p_tr, p_map, p_notify = _patch_pipeline()
    payload = make_payload()
    payload["_data"]["message"]["audioMessage"].pop("ptt")
    with p_dl, p_tr as tr, p_map, p_notify as notify:
        await wa.process_event(CONN, make_event(payload))
    tr.assert_awaited_once()
    assert len(transcripts(notify)) == 1
    print("✓ missing ptt flag treated as voice note")


async def test_duplicate_redelivery_is_deduped():
    wa._SEEN_MESSAGE_IDS.clear()
    p_dl, p_tr, p_map, p_notify = _patch_pipeline()
    with p_dl, p_tr as tr, p_map, p_notify as notify:
        await wa.process_event(CONN, make_event())
        await wa.process_event(CONN, make_event())
    tr.assert_awaited_once()
    assert len(transcripts(notify)) == 1
    print("✓ duplicate webhook redelivery deduped")


async def test_non_message_event_is_ignored():
    wa._SEEN_MESSAGE_IDS.clear()
    p_dl, p_tr, p_map, p_notify = _patch_pipeline()
    with p_dl, p_tr as tr, p_map, p_notify as notify:
        await wa.process_event(CONN, make_event(event="session.status"))
    tr.assert_not_awaited()
    assert not transcripts(notify)
    print("✓ non-message event ignored")


async def test_media_url_refetched_when_absent():
    wa._SEEN_MESSAGE_IDS.clear()
    payload = make_payload(media={"url": None, "mimetype": "audio/ogg; codecs=opus", "filename": None})
    client = _FakeClient(_FakeResponse(json_data={"media": {"url": "https://waha.test/api/files/refetched.ogg"}}))
    p_dl, p_tr, p_map, p_notify = _patch_pipeline()
    with patch.object(wa.httpx, "AsyncClient", return_value=client), \
         patch.object(wa, "download_media_bytes", new=AsyncMock(return_value=b"audio")), \
         p_tr as tr, p_map, p_notify as notify:
        await wa.process_event(CONN, make_event(payload))
    # Refetch hit /chats/all/messages/<rawId> with downloadMedia=true.
    assert client.get_calls, "expected a refetch GET for missing media URL"
    url, kwargs = client.get_calls[0]
    assert url.endswith("/default/chats/all/messages/3A00000000000000AB01"), url
    assert kwargs["params"] == {"downloadMedia": "true"}, kwargs
    tr.assert_awaited_once()
    assert len(transcripts(notify)) == 1
    print("✓ missing media.url refetched by message id")


async def test_direct_chat_detection():
    assert wa._is_direct_chat("972500000000@c.us")
    assert wa._is_direct_chat("100000000000417@lid")
    assert wa._is_direct_chat("972500000000@s.whatsapp.net")
    assert not wa._is_direct_chat("1234-5678@g.us")
    assert not wa._is_direct_chat("status@broadcast")
    assert not wa._is_direct_chat("")
    print("✓ 1:1 chat detection (c.us / lid / s.whatsapp.net)")


async def main():
    tests = [
        test_direct_voice_is_transcribed_and_notified,
        test_group_voice_is_ignored,
        test_outgoing_message_is_ignored,
        test_non_voice_media_is_ignored,
        test_audio_file_without_ptt_is_ignored,
        test_missing_ptt_flag_is_permissive,
        test_duplicate_redelivery_is_deduped,
        test_non_message_event_is_ignored,
        test_media_url_refetched_when_absent,
        test_direct_chat_detection,
    ]
    for test in tests:
        await test()
    print(f"\nAll {len(tests)} WAHA voice-message tests passed")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
