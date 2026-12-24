# Telegram account (your own chats and channels)

The `telegram_account` addon reads a user's **own** Telegram account:
their channels, groups and private chats, to list and summarize what is
unread; and it sends a message as them to one of their chats, asking first. It is not Dana's Telegram bot (`core/telegram_bot.py`), which only
sees chats with the bot.

It uses Telegram's user API (MTProto) through Telethon, signed in as the user
the way a second Telegram Desktop is.

## Pieces (`addons/telegram_account/`)

| File | What |
|---|---|
| `config.py` | the addon's name, the credential `session`, the server's Telegram app (`TELEGRAM_API_ID` / `TELEGRAM_API_HASH`) |
| `addon.py` | the declaration: credential `session`, `connect_url=/telegram/connect`, `connect_label="Connect Telegram"`, `realtime=False`, `on_change` drops the user's clients, the prompt guide |
| `client.py` | `make_client` (the one place Telethon is built; tests replace it), `acquire(conn)`, `dialogs`, `messages`, `check`, `explain` (errors in words), plain `Chat` / `Message` data |
| `login.py` | the QR sign-in, per user, in memory |
| `api.py` | the connect page and the sign-in routes |
| `tools.py` | the three tools |

**The app and the session.** An MTProto client needs an *app* id and hash
(my.telegram.org → API development tools). They identify Dana, not a person,
so they are server-wide env values (docs/configuration.md). Each user's
signed-in session (a Telethon `StringSession`: full access to the account) is
the credential of their connection, encrypted with `CREDENTIALS_KEY` like any
credential, never returned by an API, tool or log. No env import: only the QR
sign-in connects it.

## Sign-in (QR)

The Addons page shows **Connect Telegram** (`connect_url`, the caller's
own only), which opens `/telegram/connect` (`static/telegram-connect.html`).
The page starts a sign-in and polls it:

- `POST /api/telegram/login` connects a fresh client (with updates: the QR
  login completes on Telegram's `UpdateLoginToken`) and asks for a login
  token. 503 `telegram_not_configured` without the server's app; 502 when
  Telegram cannot be reached.
- `GET /api/telegram/login` → `{status, configured, qr_svg?, expires_in?,
  account?, error?}`. `status`: `none` · `starting` · `qr` · `password` ·
  `connected` · `expired` · `failed`. The QR code (`tg://login?token=…`, as
  SVG) is scanned from the phone: Settings → Devices → Link Desktop Device. A
  token lives about 30 seconds and is renewed until 5 minutes have passed
  (`expired`).
- With two-step verification the scan ends in `password`; `POST
  /api/telegram/login/password {password}` finishes (`error: "bad_password"`
  and still `password` while it is wrong; `not_waiting` without such a
  sign-in).
- `DELETE /api/telegram/login` cancels.
- On success the session is stored on the user's connection (connected, or
  updated when it already was), `account` = the account's name and
  `@username`, the user's reading clients are dropped and the sign-in client
  disconnects. One sign-in per user at a time; another user's is never
  visible.

Disconnecting on the Addons page removes the stored session. The
session stays listed in Telegram's Devices as "Dana" until the user removes it
there.

## Reading

- `acquire(conn)` keeps one connected client per (user, session), created on
  first use and dropped after 10 minutes unused or when the connection
  changes (`on_change`). Reading clients take no updates: nothing runs in the
  background and the account is not shown online. A session Telegram no
  longer accepts says "signed out … sign in again on the Addons page"
  (also the `check`) and marks the connection for reconnecting, as does a
  read refused because the session was revoked (`explain(e, conn)`:
  `store.needs_reconnect`, a Reconnect card: `docs/now.md`, "Reconnect");
  signing in again clears it.
- `dialogs(conn)`: every chat, most recent first, with its type (`channel`,
  `group`, `private`, `bot`), unread and mention counts, `muted` (the chat's
  own mute, not Telegram's global per-type setting), `archived` and read mark;
  cached a minute (the unread tools always ask fresh).
- `messages(conn, chat, limit, unread_only, search)`: the latest messages, with
  `unread_only` only those after the read mark (`min_id`), with `search` only
  those containing the words (Telegram searches the whole history), oldest first.
  A read gives up after 30 seconds, listing the chats after 60 ("did not answer in time").
  Media in words (`[Photo]`, `[Voice message]`, `[File: name (type)]`, a poll's
  question …), text capped at 1500 characters per message.
- **Nothing marks anything read**: that takes an explicit `ReadHistory`
  request, which this package never sends.
- `send(conn, chat, text)`: the one write, a message to a chat the account sees
  (a text over 4096 characters as several messages, cut at a line break).

`addons/telegram_account/style.py` gives How you write (docs/style.md) what the user wrote in their 40 most recent private
chats and groups (at most 40 messages a chat, a year back; no channels, bots or forwards), read only once they turn it
on; it stops when Telegram asks to wait. It also gives `chat_of_message`: the private chat in which a message that the phone's
notification showed was written (docs/style.md); and `chat_thread`: the latest messages of the one chat a name or
an id means, `chat_contact`: the name of a contact of theirs and the number Telegram shows, and `send_text`: a text to the
chat with that id, that the user sent with a tap (docs/style.md, "Sending"). Only Telegram's own refusal (a 4xx) is "not
sent"; no answer in time, a broken connection or half of a long text is "It may have been sent" (`MaybeSent`), in the chat tool too.

## Tools

The three readers are read-only and `untrusted_result` (the rest of the turn asks
before any `acts_outside` tool, docs/agent-actions.md); the model reads each
result framed as others' text (`core.text.untrusted`). Chat only (`realtime=False`, as gmail), but `send_telegram_message`, offered in voice and handed to the chat for the card, as every add-on's sends (`agent-actions.md`, "Realtime voice").

| Tool | What |
|---|---|
| `list_telegram_unread(chat_type, include_muted, include_archived, limit)` | unread chats (at most 100), muted and archived skipped unless asked; `chat_type`: `all` · `channels` · `groups` · `private` |
| `read_telegram_chat(chat, limit, unread_only, search)` | one chat by id, `@username`, exact or partial name (several matches: the candidates; none: an `Error:`), up to 100 messages; a result over 10,000 characters drops the oldest and says how many fit |
| `summarize_telegram_unread(chat_type, include_muted, include_archived, max_chats, focus)` | reads the newest 40 unread messages of each unread chat (up to 30 chats, three at a time), at most 60,000 characters, framed by `core.text.untrusted` (data from Telegram chats), and has the `telegram` job (`TELEGRAM_SUMMARY_MODEL` → `BACKGROUND_MODEL`, purpose `telegram_summary`) write 1–4 bullets per chat; then what it covered and what it could not read |
| `send_telegram_message(chat, text)` | a write (`is_write`, `confirm=True`): asks first like every send, the card naming the chat as given; the chat is resolved like `read_telegram_chat` resolves one (id, `@username`, phone number, name; several: the candidates, nothing sent). Saved Messages is one of the account's chats like any other; the watches' identity tells the model the user's own Telegram |

**Connected apps** (`connector.md`): reads `list_unread_telegram_chats` (`list_telegram_unread`), `read_telegram_chat`; `send_telegram_message` sends (`confirm`): always held for the user's approval in Dana, after its chat is pinned to its id (`Connector(pin=)`: the one chat the name, @username, number or id names; several or none are refused with the candidates, never guessed). A connected app may not send to Dana's own bot nor to a group it is in (refused, never held: the bot runs the user's messages there as their own; a group whose members cannot be listed is refused too; checked again when an approved send runs; `client.dana_bot_id`, `client.bots_in`). A pinned chat is `id:<id>`: that exact chat, and when it is gone the send fails, never falling back to a name lookup. Its result is framed as others' text. The card (both doors) names a chat Dana has read by its name, kind and id (a private chat by its name only when it is one of the user's saved contacts; anyone else by id, with the name they gave themselves after it, marked as theirs); a name not matched yet is shown as given, with the fact "Chat: picked by this name when it is sent". `summarize_telegram_unread` is never marked (it calls Dana's own model; the other assistant reads and summarises itself). An app never reads Telegram's own service account (777000: login codes, new logins): `read_telegram_chat` shows each of its messages as hidden; any other message passes `shown_to_app` (`connector.md`, "Codes and card numbers").

Tests: `bin/test test_telegram_account` (a fake Telethon client per session).
