# WhatsApp (WAHA)

Each user connects their own WAHA session: the `whatsapp` addon
(docs/access.md, "Addons") holds `url` (WAHA's address as its dashboard opens on, `http://waha:3000`,
or its API base `…/api`: an address with no path gets `/api`, `client.base_url`),
`api_key` (optional: no `X-Api-Key` header without one) and `session` as encrypted credentials, the setting
`voice_telegram_chat_id`, and the session's own WhatsApp id in
`addons.account`. The first admin's values come once from env
(`addons/bootstrap.py`; docs/configuration.md); nothing else reads the
old env names.

## The package (`addons/whatsapp/`)

| File | What |
|---|---|
| `addon.py` | the declaration (`on_connect` / `on_credentials_change` learn the account, `blocked` refuses the tools of a connection in an account conflict) |
| `config.py` | kind name, WAHA's default session name, the `voice_telegram_chat_id` setting and `voice_chat_id(conn)` (strict: an int or None, logged) |
| `client.py` | per connection: `config(conn)` → (base url, headers, session), `signature(conn)` (cache key), `fetch_me(conn)` / `get_my_identifiers(conn, client)`, the chat-id → name map (5 min, per connection), `get_message_sender_name`, `download_media_bytes(conn, url)` |
| `resolve.py` | `resolve_chat_id_and_name(conn, name)`: saved contacts → chat id (a message id given as the chat → its chat, `chat_of`) → preferred contacts → WAHA chats / contacts (transliteration, recency, the chat model `purpose="whatsapp_match"`) → number check |
| `contacts.py` | the user's saved contacts (table `whatsapp_contacts`): `resolve_rows` / `search_rows` (nicknames whose value is a chat id), `preferred(user, name)` (category `preferred`), `known_people(user)` (contact rows for the call-analysis prompt; empty without the addon) |
| `accounts.py` | the account of each connection (one connection per account), the routing of inbound events (below), `blocked(conn)` |
| `events.py` | inbound events: `handle_webhook(data)` → `process_event(conn, data)` |
| `messages.py` | one message as a line of a read tool's result (below), the messages query, `history(conn, chat_id, limit=, after=, before=, query=)` (paged reading, below), `recent(conn, chat_id, limit)` (a chat's last messages as plain rows, nothing downloaded: the phone addon's suggestion context) |
| `tools.py`, `latest.py` | the tools (`get_latest_messages` in `latest.py`, registered last so the order is unchanged) |

Everything a tool, an event or a cache touches comes from the user's
connection; caches (name map, "me", dedupe) are keyed by `signature(conn)`.

**Saved contacts.** Migration `m0011_whatsapp_per_user` copied the contact
rows of the old `memories` table (a value that is a WhatsApp chat id, or a
contact category / key) to the first admin, plus the preferred contacts
the resolver had in its code. The rows in `memories` stay for
the About addon's one-time import; the addon reads only its own table.

**Reading.** `read_chat_messages` and `get_latest_messages` print every
message through `messages.format_message`: `[time] **sender**: content (id:
`…`)`. The id (WAHA's serialized id, `false_<chat>_<id>`) is the handle for
`forward_whatsapp_message`, `edit_whatsapp_message`,
`delete_whatsapp_message` and `send_whatsapp_message(reply_to=)` (the sends, `send_whatsapp_file`, the forward, edit and delete are offered in voice but never run there: the voice gate hands the request to the chat for the card, as Gmail's and Telegram's; agent-actions.md, "Realtime voice"). Media is
described, and a caption is kept after it: a voice note transcribed, any
other file as `[File: <name> (<mimetype>)]` (`Image` / `Video` / `Audio` for
those). WAHA is asked to download only `audio/` (`downloadMediaMimetypes`);
other files come with their name and type and no download, and
`read_whatsapp_file` reads one when it matters.

`read_chat_messages(chat_id, limit=20, after?, before?, query?)` returns at
most 200 messages (the newest that fit, shown oldest first). `after` /
`before` are `YYYY-MM-DD` (a day's start) or `YYYY-MM-DD HH:MM` in the
server's zone, `after` inclusive and `before` exclusive (one day: after=it,
before=the next). `messages.history` asks WAHA for pages of 100 newest first
(`limit`, `offset`, `sortBy=timestamp`, `sortOrder=desc`,
`filter.timestamp.gte` / `lte`) and applies the range again itself, for an
engine that ignores the filters; it stops at a short page or once a page
goes past `after`. WAHA has no text search, so `query` pages through at
most 2,000 messages of the range without downloading media and keeps those
whose text, caption, file name or already-known voice-note transcript
contains it (any case). When older messages remain, the result ends with
`call again with before='<oldest time shown>'`, which reads the next older
page without overlap. A date that is not one is refused before WAHA is
asked. The read tools (and
`find_last_chats`, which shows last messages, and `read_whatsapp_file` /
`save_whatsapp_file`, which carry the file's text and name) are
`untrusted_result`: their text is written by other people, so the model
reads it framed (`core.text.untrusted`) and the rest of the turn asks before
any `acts_outside` tool (docs/agent-actions.md, "Text written by others").
The voice-note summary (the Telegram button) frames the transcript the same
way.

**Forwarding.** `forward_whatsapp_message(chat_id, message_id, what)`
(`confirm`) posts WAHA's `/api/forwardMessage` with the connection's session:
WAHA forwards the stored message itself (a PDF, photo, video, voice note or
text), so nothing passes through Dana and no URL is needed. An id without
`_` and `@` is refused before any request (by every tool taking a message id); WAHA's 422 (not in its store) is
reported as "no message with id". The approval card shows the recipient,
`what` (the model's few words) and the source chat read from the id (not for
a `@lid` chat).

**Sending a file Dana holds.** `send_whatsapp_file(chat_id, file, caption?,
filename?, mimetype?)` (`confirm`) sends a file Dana keeps for the user by
reference, or a public http(s) URL as a URL (its type guessed from the
name). A reference is answered by any addon's `@addon.provide("file")`
(`f(user, ref) -> {name, mime, path | data} | None`, None for refs it does
not know or files the user cannot see): the phone addon answers
`call:<call id>` (a call recording still kept), the knowledge addon
`file:<file id>` (a file on an entry they can see), essentials
`image:<name>` or an `/api/images/` link (an image sent in chat,
`core/images.py`); an installed addon can answer its own. The bytes go to
WAHA's `/api/sendFile` as base64 `file.data` with the name and type (at most
64 MB). The approval card names the file and its size (read from the plain
providers, nothing is downloaded for it); another user's file answers like
a missing one.

**Reading a file.** `read_whatsapp_file(chat_id, message_id)` downloads that
message's media through WAHA (`downloadMedia=true`) and returns its text
(`llm.read_file`, purpose `whatsapp_file`): a PDF or document written out, a
photo described with its text, a voice note transcribed; up to 10,000
characters (longer is cut, with a note). The last 32 texts are remembered per
user and message, so keeping the file right after does not read it again.

**Saving a file to a project.** `save_whatsapp_file(chat_id, message_id,
item_id, note)` (needs the knowledge addon; a write with Undo) downloads the
media the same way and attaches it to the project entry `item_id`
(`addons/knowledge/files.py`, source `whatsapp`); the file keeps its name, or
gets the chat's name and the message's time. Its text is the one
`read_whatsapp_file` just read, else it is read in the background.
Docs/knowledge.md → Sections, decisions and files.

## Inbound events (`/webhook/whatsapp/waha`)

- WAHA forwards `message.any` events (every new message, the user's own too, which is how Dana
  knows a question was answered; plain `message` leaves those out), `message.reaction` (and `session.status`, when listed: a
  signed-out session then shows as a Reconnect card at once instead of at
  the next check) to `POST /webhook/whatsapp/waha`, **signed**: the addon's
  webhook (`addons/whatsapp/webhook.py`, `@addon.webhook("waha",
  verify=hmac_signature("X-Webhook-Hmac", server_setting("webhook_secret"),
  algorithm="sha512"))`; docs/writing-an-addon.md, "Webhooks"). On the WAHA
  side (its environment, for every session):

  ```
  WHATSAPP_HOOK_URL=http://<dana's address>/webhook/whatsapp/waha   # e.g. the in-cluster Service
  WHATSAPP_HOOK_EVENTS=message.any,message.reaction,session.status
  WHATSAPP_HOOK_HMAC_KEY=<the same value as Dana's webhook key>
  ```

  (or per session: `config.webhooks[].hmac.key` in WAHA's session API). The
  key is the whatsapp addon's server setting `webhook_secret` (an admin sets
  it on the Addons page → WhatsApp → Server settings; env
  `WAHA_WEBHOOK_SECRET` overrides it). WAHA sends `X-Webhook-Hmac` (hex
  HMAC-SHA512 of the raw body); Dana recomputes it (constant-time compare)
  and refuses anything else with 403 — an unsigned event, a changed body, a
  forged `Host`, a Dana token (a token proves nothing here, so no user can
  forge an event for another user's account). Without the key every event
  is refused. The handler answers at once and processes in the background.
- **Media** named by an event is always fetched from the connection's own
  WAHA: its scheme and host, with only the path and query of the event's URL
  (`client.media_url_on_connection`), so the API key never goes to another
  origin. Every WAHA request URL is built with `client.api_url(conn, *parts)`
  (the parts percent-encoded, joined by `addresses.join`).
- **Routing** (`accounts.route`): WAHA's webhook body names the session's own
  account at the top level:

  ```json
  {"event": "message", "session": "default", "engine": "NOWEB",
   "me": {"id": "972501234567@c.us", "pushName": "…"},
   "payload": {"id": "false_…@lid_3A48…", "from": "…@lid", "fromMe": false,
               "hasMedia": true, "media": {"url": "…", "mimetype": "audio/ogg; codecs=opus"}, "_data": {…}}}
  ```

  In the user's own 1:1 messages NOWEB leaves `to` empty and puts the chat in
  `from`: `event_types.chat_id` reads the chat from `_data.key.remoteJid`, else
  from the message's id (`true_<chat>_<key>`).

  The event goes to the one connection whose stored account matches `me.id`
  (compared by the number before `@` and any `:device` suffix; `route()`
  returns at most one connection). When none matches, the accounts of
  connections that have none are learned (at most once a minute per
  connection) and the match is tried once more. Still none: logged (event and
  session name, no content) and dropped. Without `me`, the `session` name
  decides only when exactly one connection without an account conflict uses
  it; otherwise dropped.
- **The account** is the `me.id` of the connection's session in WAHA's
  `GET {url}/sessions` (the entry whose `name` is the session). It is learned
  right after the addon is connected or its credentials change (the old
  account is forgotten first), at once when a `session.status` event says the
  session is `WORKING`, by the `learn_account` job (`hooks.py`: connections
  without one, at start, then looking every minute: a failed attempt waits 1
  min, doubling up to 30 min; WAHA refusing the request (401 / 403) waits 30
  min at once and marks the connection for reconnecting; new credentials or a
  `WORKING` event start over), and lazily as above (a `session.status` event
  naming an unknown account asks even connections still waiting). A
  connection with its account makes no request at all.
- **One connection per account** (`store.claim_account`). Storing a learned account is a claim,
  checked and written in one transaction: when another user's connection
  already holds the same account, this connection gets none and the reported
  account is kept in `addons.account_conflict` (a warning in the log
  names both user ids, no message content). Such a connection is never
  routed to and every WhatsApp tool answers "This WhatsApp account is already
  connected by another user, so WhatsApp can't be used here." without a WAHA
  request (`Addon(blocked=accounts.blocked)`). It is still asked like
  any connection without an account, so the conflict clears by itself when
  its WAHA reports another account (or the holder disconnects); a
  credentials change forgets both and asks again. Admins see it in `GET
  /api/addons/whatsapp?user=<id>` (`account_conflict`, present only
  then) and `bin/dana addons show <user>`. This is what stops a
  member's own WAHA (allowed by `MEMBER_ALLOWED_ORIGINS`) from claiming the
  admin's number, and the admin's session being used under a second hostname
  of the same WAHA (the session check compares address strings).
- **Reconnect** (`client.session_status`): WAHA refusing the API key (401 /
  403 in the check) or the session in `SCAN_QR_CODE` (WhatsApp signed it out)
  or `FAILED`, seen by the check or a `session.status` event, marks the
  connection for reconnecting (`store.needs_reconnect`: a Reconnect card,
  `docs/now.md`, "Reconnect"); the session `WORKING` again, new credentials
  or a passing test clear it.
- **Processing** (`events.process_event`, as the connection's user): only
  incoming 1:1 `audio/*` voice notes (`ptt`) are downloaded from the user's
  WAHA, transcribed with `core/llm.transcribe` (`source="whatsapp"`, usage
  theirs). The transcript then goes to Telegram only when the user chose a
  chat for it (`addons/whatsapp/telegram.send_voice(user, chat_id, …)`, their
  `voice_telegram_chat_id` setting; unset: not sent, the usual case). Its home
  is the phone add-on's Inbox: the `phone` add-on puts it on the phone's own
  notification of that voice note and sends one phone notification with it
  (`docs/notifications.md`, "Voice notes"), from the announced event. This
  happens before the message is announced, so its event carries the transcript (`transcript`, below; remembered for the read tools, so
  reading the chat does not transcribe it again). Groups, outgoing and
  non-voice messages are not transcribed (only announced, below);
  redelivered message ids are deduped in memory per connection. Transcription needs a
  model that hears audio (docs/configuration.md, "Transcription": an OpenAI or
  Gemini key, or a local Whisper server); without one the voice note is
  logged and skipped, the admins' `transcription` self-check says why, and a
  voice note read through the tools reads "not transcribed: the server needs
  a transcription model".
- **Events for watches and suggestions** (`event_types.py`, `Addon(events=)`): every new
  `message` event routed to a connection — 1:1 or group, incoming or the
  user's own from another device — is emitted once as
  `whatsapp.message.received` for that connection's user (an incoming 1:1
  voice note after its transcription): `{message_id, chat (the contact, or the
  group's name), chat_id (the chat's id: `…@c.us`, `…@g.us`
  or `…@lid`; what a reply passes as `chat_id`; a 1:1 chat WhatsApp names by
  its linked id `…@lid` is given as `<number>@c.us` when the payload carries
  the number (`_data.key.remoteJidAlt`, `phone_chat_id`), so a watch on a
  phone number's chat matches it; WAHA reads and sends with either form), sender (display name; "Me" for the
  user's own), chat_kind (person | group | channel | broadcast, from the chat
  id: `@g.us`, `@newsletter`, `@broadcast`, else a person), business (WhatsApp names the sender a verified
  business), at (when it was sent, ISO; empty when WAHA does not say), from_me, text (the body or a caption; empty for a
  voice note), reply_to (the quoted message's text, WAHA's `replyTo.body`;
  empty when it quotes none), transcript (an incoming 1:1 voice note's text;
  empty otherwise or without a transcription model), has_media, media_type
  (voice | audio | image | video | sticker | document, or empty)}`. Besides
  watches, the phone addon reads it: while WAHA covers the user, WhatsApp
  suggestions come from these events (bursts per chat, with the chat's recent
  history read through `messages.recent`) instead of the phone's WhatsApp
  notifications (docs/notifications.md, "WhatsApp through WAHA"). Names come from
  the connection's chat-id map (`client.get_chat_id_to_name_map`, cached 5
  min). Redeliveries are deduped by message id per connection (the same set
  as the voice notes', in memory). A watch gets the
  user's own messages only when its trigger names `from_me`. `whatsapp.message.reacted` `{message_id}`
  (inside Dana, not in the catalog): the user put a reaction on a message.
  The data is other people's text: the watches engine frames it
  (`core.text.untrusted`), and so does the phone addon's extraction prompt.
  No history: Dana keeps no copy of messages (dry runs see none; the phone
  addon keeps the burst rows it suggests from, like any notification, under
  its retention).
- The Telegram copy (`addons/whatsapp/telegram.py`, sent with
  `notify.telegram_send`) carries a `✨ Summarize` inline button (data
  `a:whatsapp:<key>`, answered by the addon's `@addon.telegram_button`),
  which summarizes the transcript on demand with the model
  (`core/voice.summarize_text`) and edits the message in place — only for
  the user the transcript belongs to (anyone else gets "⛔ This transcript
  belongs to someone else."). Transcripts live in the addon's in-memory
  bounded cache (`telegram.CACHE_MAX`, with their user), so old buttons
  report "expired" after a restart. At startup the adapter logs, per user with WhatsApp, where their
  transcripts go (`hooks.report_voice_chat`: unset = the Inbox only; a
  malformed setting is a warning).
- Tests: `bin/test test_waha_voice` (the pipeline, all network calls mocked),
  `bin/test test_whatsapp_events` (`whatsapp.message.received`: shapes, groups,
  from_me, media, replies, transcripts, dedupe, two users),
  `bin/test test_whatsapp_suggestions` (the phone addon's suggestions from it),
  `bin/test test_whatsapp_users` (two fake WAHA instances: tools, caches,
  contacts, images, reading with ids and file names, forwarding, accounts,
  routing, Summarize per user), `bin/test
  test_security` (one connection per account).

**To verify against the real WAHA before relying on it** (the fake follows
WAHA's documentation, not a live instance): that webhook bodies carry the
top-level `me.id` for the engine in use, and that `GET /api/sessions` lists
the session with `me.id` in the same form (`account_key` tolerates a
`:device` suffix and `@s.whatsapp.net`). Until an account is learned, events
fall back to the session name.

## The user's own messages

`addons/whatsapp/style.py` gives How you write (docs/style.md) two sources, read only once the user turns them on:
what they typed in their 40 most recently active chats (at most 40 messages a chat out of its latest 100, a year back;
not forwards, not messages sent through WAHA, not a file's name; channels, status and the chat with themselves are
skipped), and the voice notes they recorded that Dana transcribed (`messages.own_transcripts`, in memory). Nothing is
downloaded (`history(media=False)`), four chats are read at once, each for at most 10 s and all for 100 s; a chat that
fails is skipped. It also gives `chat_thread`: the latest messages of the one chat a name or an id means, for a draft,
`chat_contact`: the user's own name for a chat and its number (an `@lid` chat shows none), and `send_text`: a text to the chat with
that id, that the user sent with a tap (docs/style.md, "Sending"). No answer after the request left, or a 5xx (not a 503), is
"It may have been sent" (`messages.NoAnswer`); a refusal, a 503 or no connection is "Nothing was sent" (`messages.NotSent`).

## Connected apps

The approval card of a send (both doors) says exactly where it goes: a person by their name with their number (or chat id), a group as "the group ‘name’ (id)" when its name was read, what the message replies to (whose message and its id), and for a name not matched to a chat yet the fact "Chat: picked by this name when it is sent". A chat id or a message id given as `chat_id` is that chat before any saved contact is looked at (`resolve.resolve_chat_id_and_name`), so a contact whose name contains the id never reroutes it.

**Connected apps** (`connector.md`): reads `list_whatsapp_chats` (`find_last_chats`), `read_latest_whatsapp_messages` (`get_latest_messages`), `read_whatsapp_chat` (`read_chat_messages`), `search_whatsapp_chats` (`search_whatsapp_contact_or_chat`), `read_whatsapp_file`, each result framed as others' text; `send_whatsapp_message` sends (`confirm`): always held for the user's approval in Dana, after its chat is pinned (`Connector(pin=)`, `resolve.exact_chat`): a chat id as it is, else exactly one saved or preferred contact, or the one chat or contact whose whole name (else part of it, in either script) matches; a name matching several or none is refused with the candidates, never guessed, and a `reply_to` must be a message of that chat. The card names the chat by a name only when the user saved it (a person in Dana or a saved contact); anyone else is their number, with the name they gave themselves after it, marked as theirs. Its result is framed as others' text. The other tools (forward, edit, delete, react, number check, files to projects) are not on the connector. Each message an app reads passes `shown_to_app` in `messages.format_message`: a verification or login message is one line saying it was hidden, a card number its last four (`connector.md`, "Codes and card numbers"). `read_latest_whatsapp_messages`, `read_whatsapp_chat`, `read_whatsapp_file` and `send_whatsapp_message` are `Connector(model=True)` (a chat name matched, a voice note transcribed, a file read by the model).
