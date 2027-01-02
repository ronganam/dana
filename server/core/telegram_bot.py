import hashlib
import logging
import io
import json
import traceback
import datetime
from typing import Dict, List, Any, Optional, Sequence, Set, Tuple
from aiogram import Bot, Dispatcher, F, types
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.filters import Command
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BufferedInputFile, ReplyKeyboardMarkup, KeyboardButton
from core.agent import AgentOrchestrator
from core import llm
from core import action_log, approval_text, debug_env, events, notify, session_runner, users
from core.connector import held as held_calls
from core.text import escape_markdown, untrusted
from core.session import (build_session_debug_payload, clear_history, get_pending, save_session_debug,
                          waiting_for_others)
from core.session_runner import SessionGone, start_agent_task, start_resume_task, start_resume_selection_task
from core.users import User
from core.runs import SessionBusyError, live_undos
from core import undo
from core.images import save_image
from core.addons import registry, store
from core.addons.hooks import one_line
import asyncio
import os

logger = logging.getLogger(__name__)

UNAUTHORIZED_TEXT = "⛔ You are not authorized to use this bot."
# A held call's Approve / Deny buttons: "held:<approve|deny>:<held id>" (core/connector/held.py).
HELD_BUTTON = "held:"
NO_LONGER_VALID = "This is no longer valid: it was answered, or a newer message took its place. Nothing was done."

# The most one Telegram message holds.
TELEGRAM_MAX_CHARS = 4096
HELD_MARKS = {"approved": "✅", "failed": "⚠️", "denied": "❌", "expired": "⌛"}


def prompt_tag(call_id: Any) -> str:
    """What ends the data of every button of a prompt ("approve_action:<tag>", "sel_pick:<option>:<tag>"): which
    prompt it answers (Telegram allows 64 bytes, a call's id may be longer)."""
    return hashlib.sha256(str(call_id or "").encode()).hexdigest()[:12]


def too_long(text: str) -> bool:
    """``text`` is more than one Telegram message holds (counted as Telegram does, in UTF-16 units)."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2 > TELEGRAM_MAX_CHARS


def parts(text: str) -> List[str]:
    """``text`` as messages Telegram takes, cut at a line break in the second half of one, else a space there,
    else where one is full."""
    out = []
    while too_long(text):
        size = end = 0
        for end, char in enumerate(text):
            size += 2 if ord(char) > 0xFFFF else 1
            if size > TELEGRAM_MAX_CHARS:
                break
        at = next((i for i in (text.rfind("\n", end // 2, end + 1), text.rfind(" ", end // 2, end + 1)) if i > 0 and text[:i].strip()), 0)
        out.append(text[:at or end])
        text = text[at + 1:] if at else text[end:]
    if text.strip() or not out:
        out.append(text)
    return out


def unauthorized_text(telegram_user_id: int) -> str:
    """The refusal a sender no user has gets: their Telegram id and how an admin links it."""
    return (f"{UNAUTHORIZED_TEXT}\nYour Telegram id is {telegram_user_id}. To use Dana here, the server's "
            f"admin links it to your user: bin/dana users telegram add <user> {telegram_user_id}")


class AuthMiddleware:
    """Lets in Telegram users that resolve to a user (core/users.py), passes
    that user on to handlers as ``user`` and runs the handler as that user
    (``users.acting_as``: runs, tools, undo and usage see it). Every other
    sender is refused with their id and how to be linked — also while no user
    has a Telegram id at all (fail closed)."""

    async def __call__(self, handler, event, data):
        user_id = event.from_user.id if event.from_user else None
        if user_id is None:
            return

        user = users.by_telegram_id(user_id)
        if user is None:
            logger.warning(f"Unauthorized access denied for user ID {user_id}")
            if isinstance(event, types.CallbackQuery):
                await event.answer(unauthorized_text(user_id), show_alert=True)
            else:
                await event.reply(unauthorized_text(user_id))
            return

        return await self._as(user, handler, event, data)

    @staticmethod
    async def _as(user: User, handler, event, data):
        data["user"] = user
        with users.acting_as(user), action_log.turn():  # the user's own message or button
            return await handler(event, data)


# The /memory menu runs the About-you tools (addons/about); without that
# addon it answers with NO_MEMORY_TEXT instead of the registry's refusal.
MEMORY_KIND = "about"
NO_MEMORY_TEXT = "🧠 Memory isn't set up for you: the About you addon is not connected."

def forwarded_from(origin: Any) -> str:
    """Who a forwarded message came from, in words (Telegram's ``forward_origin``)."""
    user = getattr(origin, "sender_user", None)
    chat = getattr(origin, "sender_chat", None) or getattr(origin, "chat", None)
    name = (getattr(origin, "sender_user_name", None)
            or (" ".join(p for p in (getattr(user, "first_name", ""), getattr(user, "last_name", "")) if p) if user else "")
            or (getattr(chat, "title", "") if chat else ""))
    return f"a Telegram message forwarded from {name}" if name else "a forwarded Telegram message"


def forwarded_text(message: Any, text: str) -> str:
    """``text`` of an incoming message; a forwarded one (someone else's words, possibly aimed at
    Dana) framed as untrusted, so its turn starts tainted (core/session_runner.py)."""
    origin = getattr(message, "forward_origin", None)
    if not origin or not text:
        return text
    return "I forwarded this message:\n" + untrusted(forwarded_from(origin), text)


def api_session() -> Optional[AiohttpSession]:
    """The Bot API server from ``TELEGRAM_API_BASE`` (e.g. a self-hosted
    ``telegram-bot-api``, or the local test environment's fake,
    docs/local-testing.md); None = aiogram's default, api.telegram.org."""
    base = (os.getenv("TELEGRAM_API_BASE") or "").strip().rstrip("/")
    if not base:
        return None
    logger.info(f"Telegram Bot API server: {base}")
    return AiohttpSession(api=TelegramAPIServer.from_base(base))


def button_markup(buttons: Sequence[notify.Button]) -> Optional[types.InlineKeyboardMarkup]:
    """An addon's buttons as one row of inline buttons (None for none)."""
    if not buttons:
        return None
    return types.InlineKeyboardMarkup(inline_keyboard=[[
        types.InlineKeyboardButton(text=b.label, callback_data=b.data) for b in buttons]])


class _Press:
    """A press of an addon's button (core.notify.ButtonPress) over aiogram."""

    def __init__(self, bot: Bot, query: types.CallbackQuery) -> None:
        self._bot = bot
        self._query = query
        self._answered = False

    async def answer(self, text: str = "", alert: bool = False) -> None:
        if not self._answered:
            self._answered = True
            await self._query.answer(text or None, show_alert=alert)

    async def edit(self, text: str, parse_mode: Optional[str] = None, buttons: Sequence[notify.Button] = ()) -> bool:
        message = self._query.message
        if message is None or not hasattr(message, "edit_text"):
            return False
        try:
            await message.edit_text(text, parse_mode=parse_mode, reply_markup=button_markup(buttons))
        except Exception as e:
            logger.error(f"Editing a Telegram message failed: {e}")
            return False
        return True

    async def typing(self) -> None:
        chat_id = getattr(getattr(self._query.message, "chat", None), "id", None)
        if chat_id is not None:
            try:
                await self._bot.send_chat_action(chat_id=chat_id, action="typing")
            except Exception:
                pass


class TelegramBot:
    """The Telegram channel adapter: turns updates into runs of the conversation
    core (core/session_runner.py) for the user they come from, renders results,
    and is the sender behind core.notify (registered here)."""

    def __init__(self, token: str):
        """Initialize the Telegram Bot interface.

        Args:
            token: Telegram bot token.

        Who may use the bot is decided per update by :class:`AuthMiddleware`.
        Histories, pending approvals and the agent live in the core.
        """
        self.bot = Bot(token=token, session=api_session())
        self.dp = Dispatcher(storage=MemoryStorage())

        # Register auth middleware
        auth = AuthMiddleware()
        self.dp.message.middleware(auth)
        self.dp.callback_query.middleware(auth)
        
        # State machine for interactive /memory command prompts
        self.user_memory_states: Dict[int, str] = {}

        # Multi-select user-selection prompts, per (user id, session id): the
        # toggled option indices and the prompt message they belong to (two
        # people in one group each have their own prompt and choices).
        self.selection_toggles: Dict[Tuple[str, str], Set[int]] = {}
        self.selection_messages: Dict[Tuple[str, str], int] = {}

        # Register handlers
        self.dp.message.register(self.handle_start, Command("start"))
        self.dp.message.register(self.handle_clear, Command("clear"))
        self.dp.message.register(self.handle_debug, Command("debug"))
        self.dp.message.register(self.handle_memory, Command("memory"))
        self.dp.message.register(self.handle_session, Command("session"))
        self.dp.message.register(self.handle_chatid, Command("chatid"))
        self.dp.message.register(self.handle_message)
        # Must be registered before the catch-all approval callback handler.
        self.dp.callback_query.register(self.handle_addon_button, F.data.startswith(notify.BUTTON_PREFIX))
        self.dp.callback_query.register(self.handle_undo_callback, F.data.startswith("undo:"))
        self.dp.callback_query.register(self.handle_held_callback, F.data.startswith(HELD_BUTTON))
        self.dp.callback_query.register(self.handle_approval_callback)

        # A connected app's held call: (chat id, message id) of its Approve / Deny message, by held id.
        self.held_messages: Dict[str, Tuple[int, int]] = {}
        events.tap(self.on_held_event)
        notify.register_telegram(self)

    async def send_text(self, chat_id: int, text: str, parse_mode: Optional[str] = None,
                        buttons: Sequence[notify.Button] = ()) -> None:
        """Send a message, with an addon's inline buttons (core.notify's channel)."""
        await self.bot.send_message(chat_id=chat_id, text=text, parse_mode=parse_mode,
                                    reply_markup=button_markup(buttons))

    async def handle_chatid(self, message: types.Message):
        """Reply with this chat's ID (setup helper for chat-id settings)."""
        ctype = getattr(message.chat, "type", "?")
        await message.reply(
            f"🆔 Chat ID: `{message.chat.id}`\nType: {ctype}\n\n"
            f"Use this value for an add-on's Telegram chat setting (where it sends you messages).",
            parse_mode="Markdown",
        )

    async def handle_session(self, message: types.Message):
        """Handle the /session command to display the session ID."""
        session_id = f"tg_{message.chat.id}"
        await message.reply(
            f"📱 *Current Session ID:*\n`{session_id}`\n\n"
            f"Copy this ID and paste it in the Dana Android app or Web UI to view or continue this conversation!",
            parse_mode="Markdown"
        )

    async def handle_start(self, message: types.Message, user: User):
        """Handle the /start command."""
        if not message.from_user:
            return
        session_id = f"tg_{message.chat.id}"
        clear_history(user.id, session_id)
        logger.info(f"User {message.from_user.id} started the bot in chat {message.chat.id}. History cleared.")
        
        welcome_text = (
            "🤖 Welcome! I am your modular personal AI assistant.\n\n"
            "I have access to several skills including calendar management, "
            "HomeAssistant control, task list/todos, and web search.\n\n"
            "Here are some commands you can use:\n"
            "• /start - Restart the bot and clear history\n"
            "• /clear - Clear your conversation history\n"
            "• /session - View your current Session ID to use on Web/Android\n"
            "• /debug - Get a diagnostic session file for troubleshooting\n\n"
            "How can I help you today?"
        )
        await message.reply(welcome_text, reply_markup=self.get_keyboard())

    async def handle_clear(self, message: types.Message, user: User):
        """Handle the /clear command to reset memory."""
        if not message.from_user:
            return
        session_id = f"tg_{message.chat.id}"
        clear_history(user.id, session_id)
        logger.info(f"User {message.from_user.id} cleared their chat history in chat {message.chat.id}.")
        await message.reply("🧹 Conversation history cleared!", reply_markup=self.get_keyboard())

    async def handle_debug(self, message: types.Message, user: User):
        """Handle the /debug command to manually send a debug session file."""
        if not message.from_user:
            return
        user_id = message.from_user.id
        logger.info(f"User {user_id} requested manual debug dump.")
        await message.reply("⏳ Generating debug session file...", reply_markup=self.get_keyboard())
        await self._send_debug_file(user, message.chat.id, user_id, error="Manual debug trigger")

    async def handle_memory(self, message: types.Message, user: User):
        """Handle the /memory command for interactive memory management."""
        if not message.from_user:
            return
        if not store.is_connected(user, MEMORY_KIND):
            await message.reply(NO_MEMORY_TEXT, reply_markup=self.get_keyboard())
            return
        user_id = message.from_user.id
        text = message.text or ""
        logger.info(f"User {user_id} triggered /memory ({len(text or '')} characters)")
        
        # Clear any ongoing memory input state
        self.user_memory_states.pop(user_id, None)
        
        # Split command arguments
        # e.g., "/memory remember gf_id 12345@c.us" -> ["/memory", "remember", "gf_id", "12345@c.us"]
        parts = text.split(maxsplit=2)
        if len(parts) < 2:
            # Show interactive menu with inline buttons
            keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                [
                    types.InlineKeyboardButton(text="📋 List Memories", callback_data="mem_list_cats"),
                    types.InlineKeyboardButton(text="🔍 Search Memory", callback_data="mem_search_prompt")
                ],
                [
                    types.InlineKeyboardButton(text="➕ Add Memory", callback_data="mem_add_prompt"),
                    types.InlineKeyboardButton(text="❌ Forget Memory", callback_data="mem_forget_select")
                ]
            ])
            welcome_text = (
                "🧠 *Interactive Memory Manager*\n\n"
                "Use the buttons below to interactively view, search, add, or delete memories from my persistent storage."
            )
            await message.reply(welcome_text, reply_markup=keyboard, parse_mode="Markdown")
            return

        subcommand = parts[1].lower().strip()
        
        if subcommand == "list":
            category = None
            if len(parts) == 3:
                category = parts[2].strip()
            
            try:
                res = await registry.execute(users.current(), "recall", {"query": "", "category": category})
                await message.reply(res, reply_markup=self.get_keyboard(), parse_mode="Markdown")
            except Exception as e:
                logger.error(f"Error listing memories in bot command: {e}", exc_info=True)
                await message.reply(f"❌ Error listing memories: {e}", reply_markup=self.get_keyboard())

        elif subcommand == "recall":
            if len(parts) < 3:
                await message.reply("⚠️ *Usage:* `/memory recall <query>`", reply_markup=self.get_keyboard(), parse_mode="Markdown")
                return
            
            query = parts[2].strip()
            try:
                res = await registry.execute(users.current(), "recall", {"query": query})
                await message.reply(res, reply_markup=self.get_keyboard(), parse_mode="Markdown")
            except Exception as e:
                logger.error(f"Error recalling memory in bot command: {e}", exc_info=True)
                await message.reply(f"❌ Error recalling memory: {e}", reply_markup=self.get_keyboard())

        elif subcommand == "forget":
            if len(parts) < 3:
                await message.reply("⚠️ *Usage:* `/memory forget <key>`", reply_markup=self.get_keyboard(), parse_mode="Markdown")
                return
            
            key = parts[2].strip()
            try:
                res = await registry.execute(users.current(), "forget_info", {"key": key})
                await message.reply(res, reply_markup=self.get_keyboard(), parse_mode="Markdown")
            except Exception as e:
                logger.error(f"Error forgetting memory in bot command: {e}", exc_info=True)
                await message.reply(f"❌ Error forgetting memory: {e}", reply_markup=self.get_keyboard())

        elif subcommand == "remember":
            if len(parts) < 3:
                await message.reply("⚠️ *Usage:* `/memory remember <key> <value> [-c <category>]`", reply_markup=self.get_keyboard(), parse_mode="Markdown")
                return
            
            # Sub-parse the key and value from parts[2]
            # E.g. "favorite_coffee oat flat white -c preference"
            rem_parts = parts[2].split(maxsplit=1)
            if len(rem_parts) < 2:
                await message.reply("⚠️ *Usage:* `/memory remember <key> <value> [-c <category>]`", reply_markup=self.get_keyboard(), parse_mode="Markdown")
                return
            
            key = rem_parts[0].strip()
            rest = rem_parts[1].strip()
            
            # Check for category flag: "-c" or "--category"
            category = "general"
            value = rest
            
            for flag in (" -c ", " --category "):
                if flag in rest:
                    val_part, cat_part = rest.split(flag, 1)
                    value = val_part.strip()
                    category = cat_part.strip()
                    break
                    
            try:
                res = await registry.execute(users.current(), "remember_info", {"key": key, "value": value, "category": category})
                await message.reply(res, reply_markup=self.get_keyboard(), parse_mode="Markdown")
            except Exception as e:
                logger.error(f"Error saving memory in bot command: {e}", exc_info=True)
                await message.reply(f"❌ Error saving memory: {e}", reply_markup=self.get_keyboard())

        else:
            await message.reply(f"⚠️ Unknown memory subcommand: `{subcommand}`\nUse `/memory` to see available commands.", reply_markup=self.get_keyboard(), parse_mode="Markdown")

    async def _transcribe_voice(self, voice: types.Voice) -> str:
        """Download and transcribe a Telegram voice message."""
        try:
            # 1. Get file details from Telegram
            file_id = voice.file_id
            file = await self.bot.get_file(file_id)
            
            # 2. Download the file from Telegram to an in-memory buffer
            voice_buffer = io.BytesIO()
            await self.bot.download(file, destination=voice_buffer)
            voice_bytes = voice_buffer.getvalue()
            
            if not voice_bytes:
                raise ValueError("Downloaded voice file is empty")
                
            return await llm.transcribe(voice_bytes, "audio/ogg", source="telegram")

        except llm.TranscriptionUnavailable:
            raise
        except Exception as e:
            logger.error(f"Error transcribing voice message: {e}", exc_info=True)
            raise e

    async def handle_message(self, message: types.Message, user: User):
        """Process incoming text/voice/photo messages via the ReAct agent loop, as ``user``."""
        if not message.from_user:
            return
        user_id = message.from_user.id
        user_text = message.text or ""
        # Addon-level direct reply (e.g. a bank's SMS sign-in code a money sync waits for):
        # handed over, never logged, never shown to the agent or kept in history.
        reply_hook = registry.provider("telegram_reply", user) if user_text else None
        code_reply = reply_hook.func(user, user_text) if reply_hook is not None else None
        if code_reply is not None:
            await message.reply(code_reply)
            return

        is_voice = False
        status_msg = None
        images = []
        
        if message.photo:
            logger.info(f"Received photo from user {user_id}")
            await self.bot.send_chat_action(chat_id=message.chat.id, action="typing")
            status_msg = await message.reply("🖼️ *Processing image...*", parse_mode="Markdown")
            try:
                photo = message.photo[-1]
                file = await self.bot.get_file(photo.file_id)
                buf = io.BytesIO()
                await self.bot.download_file(file.file_path, buf)
                image_url = save_image(buf.getvalue(), "image/jpeg", user)
                images.append(image_url)
                user_text = message.caption or "Please analyze this image."
                logger.info(f"Saved photo from user {user_id}: {image_url}")
            except Exception as e:
                logger.error(f"Failed to process photo: {e}", exc_info=True)
                await status_msg.edit_text("⚠️ *Failed to process image.*", parse_mode="Markdown")
                return
        
        elif message.voice:
            is_voice = True
            logger.info(f"Received voice message from user {user_id}")
            # Send typing action to show we are working
            await self.bot.send_chat_action(chat_id=message.chat.id, action="typing")
            
            # Send a temporary status message
            status_msg = await message.reply("🎙️ *Transcribing voice note...*", parse_mode="Markdown")
            
            try:
                user_text = await self._transcribe_voice(message.voice)
                logger.info(f"Transcribed voice message from user {user_id} ({len(user_text or '')} characters)")
                if not user_text:
                    await status_msg.edit_text("⚠️ *No speech detected in the voice note.*", parse_mode="Markdown")
                    return
            except llm.TranscriptionUnavailable as e:
                logger.warning(f"Voice note not transcribed: {e}")
                await status_msg.edit_text(escape_markdown(f"⚠️ {e}"), parse_mode="Markdown")
                return
            except Exception as e:
                logger.error(f"Failed to transcribe voice note: {e}", exc_info=True)
                await status_msg.edit_text("⚠️ *Failed to transcribe voice note.*", parse_mode="Markdown")
                await self._send_debug_file(user, message.chat.id, user_id, e)
                return
        
        if not user_text:
            # Skip messages with no text content (images, stickers, etc.)
            return

        logger.info(f"Received message from user {user_id} ({len(user_text or '')} characters)")
        
        # Check if the user is in an interactive memory input state
        if user_id in self.user_memory_states:
            state = self.user_memory_states.pop(user_id)
            if not store.is_connected(user, MEMORY_KIND):
                await message.reply(NO_MEMORY_TEXT, reply_markup=self.get_keyboard())
                return
            if state == "awaiting_search_query":
                try:
                    res = await registry.execute(user, "recall", {"query": user_text})
                    await message.reply(res, reply_markup=self.get_keyboard(), parse_mode="Markdown")
                except Exception as e:
                    logger.error(f"Error recalling memory in user message state: {e}", exc_info=True)
                    await message.reply(f"❌ Error recalling memory: {e}", reply_markup=self.get_keyboard())
                return
                
            elif state == "awaiting_remember_input":
                if ":" not in user_text:
                    await message.reply(
                        "⚠️ *Invalid Format!*\n\nPlease write the memory as `key: value` or `key: value | category`.\n\n"
                        "To try again, click *➕ Add Memory* in `/memory` menu.",
                        reply_markup=self.get_keyboard(),
                        parse_mode="Markdown"
                    )
                    return
                parts = user_text.split(":", 1)
                key = parts[0].strip()
                rest = parts[1].strip()
                
                category = "general"
                value = rest
                if "|" in rest:
                    val_part, cat_part = rest.split("|", 1)
                    value = val_part.strip()
                    category = cat_part.strip()
                    
                try:
                    res = await registry.execute(user, "remember_info", {"key": key, "value": value, "category": category})
                    await message.reply(res, reply_markup=self.get_keyboard(), parse_mode="Markdown")
                except Exception as e:
                    logger.error(f"Error saving memory in user message state: {e}", exc_info=True)
                    await message.reply(f"❌ Error saving memory: {e}", reply_markup=self.get_keyboard())
                return
        
        # Send a typing indicator to Telegram to show background activity
        await self.bot.send_chat_action(chat_id=message.chat.id, action="typing")
        
        session_id = f"tg_{message.chat.id}"
        user_text = forwarded_text(message, user_text)

        # Start background agent task
        try:
            run = start_agent_task(user, session_id, user_text, is_voice=is_voice, images=images or None,
                                   device="telegram", surface="telegram", follow_up=False)
            task = run.task
        except SessionBusyError:
            await message.answer("⏳ Still working on your previous request — please wait for it to finish.")
            return
        
        try:
            # Periodically send typing action while waiting for the task
            while not task.done():
                await self.bot.send_chat_action(chat_id=message.chat.id, action="typing")
                await asyncio.sleep(4)
            result = await task
            
            await self._handle_agent_result(
                result=result,
                user=user,
                user_id=user_id,
                chat_id=message.chat.id,
                status_msg=status_msg,
                is_voice=is_voice,
                user_text=user_text,
                reply_to_message_id=message.message_id,
                run=run,
            )
            save_session_debug(user.id, session_id, agent=session_runner.agent())
            
        except Exception as e:
            logger.error(f"Error handling user message: {e}", exc_info=True)
            error_text = "⚠️ Sorry, I encountered an unexpected error processing your request."
            if status_msg:
                try:
                    await status_msg.edit_text(error_text)
                except Exception:
                    pass
            else:
                await message.reply(error_text, reply_markup=self.get_keyboard())
            await self._send_debug_file(user, message.chat.id, user_id, e)
            save_session_debug(user.id, session_id, error_context=traceback.format_exc(), agent=session_runner.agent())

    async def handle_addon_button(self, callback_query: types.CallbackQuery, user: User):
        """A press of an addon's button (``a:<addon>:<key>``): its
        ``@addon.telegram_button`` handler, run as the user who pressed it
        while the addon is active for them (core/notify.py)."""
        parsed = notify.parse_button(callback_query.data or "")
        hook = registry.addon_hook("telegram_button", parsed[0], user) if parsed is not None else None
        if parsed is None or hook is None:
            await callback_query.answer("⚠️ This button no longer works here.", show_alert=True)
            return
        try:
            await hook.func(user, parsed[1], _Press(self.bot, callback_query))
        except Exception as e:
            logger.error(f"Telegram button of the {parsed[0]} addon failed for user {user.id}: {e}", exc_info=True)
            try:
                await callback_query.answer("⚠️ That did not work.", show_alert=True)
            except Exception:
                pass

    # --- A connected app's held calls (core/connector/held.py) -------------------------------

    async def on_held_event(self, name: str, user: User, data: Dict[str, Any]) -> None:
        """An events tap: a held call asked → its Approve / Deny message in the user's chat; ended
        anywhere else (or expired) → that message says the outcome."""
        held_id = str(data.get("held_id") or "")
        if name == held_calls.ASKED:
            await self.send_held(user, held_id)
        elif name == held_calls.DECIDED:
            where = self.held_messages.pop(held_id, None)
            found = held_calls.get(user, held_id)
            if where is not None and found is not None:
                await self._edit_held(where[0], where[1], found)

    async def send_held(self, user: User, held_id: str) -> None:
        """Send ``user``'s waiting held call to their chat with Approve / Deny (the chat approval's buttons)."""
        found = held_calls.get(user, held_id)
        chat_id = user.telegram_chat_id
        if found is None or found.status != "waiting" or chat_id is None:
            return
        text, keyboard = self.held_message(found)
        try:
            sent = await self.bot.send_message(chat_id=chat_id, text=text, reply_markup=keyboard,
                                               parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Telegram: held call {found.id} not sent to user {user.id}: {e}")
            return
        self.held_messages[found.id] = (chat_id, sent.message_id)

    @staticmethod
    def held_message(found: held_calls.Held) -> Tuple[str, Optional[types.InlineKeyboardMarkup]]:
        """A held call's message and its Approve / Deny buttons. A card longer than a Telegram message
        holds is never cut: the message says so and sends the user to Dana, with no buttons."""
        text = approval_text.telegram_text(found.card)
        if too_long(text):
            asker = str(found.card.get("asker") or "A connected app")
            return (f"{escape_markdown(one_line(asker))} asks for something too long to show here in full. "
                    "Open Dana to read it all and approve or deny it there."), None
        return text, types.InlineKeyboardMarkup(inline_keyboard=[[
            types.InlineKeyboardButton(text="✅ Approve", callback_data=f"{HELD_BUTTON}approve:{found.id}"),
            types.InlineKeyboardButton(text="❌ Deny", callback_data=f"{HELD_BUTTON}deny:{found.id}")]])

    @staticmethod
    def held_outcome_text(found: held_calls.Held) -> str:
        """The outcome a held call's message is edited to (legacy Markdown, escaped)."""
        mark = HELD_MARKS.get(found.status, "")
        return f"{mark} {escape_markdown(approval_text.outcome(found.card, found.status))}".strip()

    async def _edit_held(self, chat_id: int, message_id: int, found: held_calls.Held) -> None:
        try:
            await self.bot.edit_message_text(chat_id=chat_id, message_id=message_id,
                                             text=self.held_outcome_text(found), parse_mode="Markdown")
        except Exception as e:
            logger.warning(f"Telegram: held call {found.id}'s message not edited: {e}")

    async def handle_held_callback(self, callback_query: types.CallbackQuery, user: User):
        """Approve / Deny on a held call's message: only the user whose call it is can answer it
        (anyone else gets an alert, nothing changes); the message is edited to the outcome."""
        _, _, rest = (callback_query.data or "").partition(HELD_BUTTON)
        action, _, held_id = rest.partition(":")
        found = held_calls.get(user, held_id)
        if found is None or action not in held_calls.ACTIONS:
            await callback_query.answer("⛔ This is waiting for someone else.", show_alert=True)
            return
        stop = held_calls.blocked(user, found) if action == "approve" and found.status == "waiting" else None
        if stop is not None:  # every app paused, or its app only reads now
            await callback_query.answer(stop[1], show_alert=True)  # the message keeps its buttons
            return
        await callback_query.answer()
        self.held_messages.pop(held_id, None)  # this message is edited here, not by the event
        if found.status == "waiting":
            answered, _ = await held_calls.answer(user, held_id, action, surface="telegram")
            found = answered or found
        message = callback_query.message
        if isinstance(message, types.Message):
            try:
                await message.edit_text(self.held_outcome_text(found), parse_mode="Markdown")
            except Exception as e:
                logger.warning(f"Telegram: held call {held_id}'s message not edited: {e}")

    async def handle_approval_callback(self, callback_query: types.CallbackQuery, user: User):
        """Handle inline button actions for approving/denying non-read-only tool executions.

        The buttons belong to the user whose run is waiting: anyone else pressing
        them (a shared group) gets an alert and the message is left alone. A button answers only
        the prompt its message showed (:func:`prompt_tag`): an older one's runs nothing and says so."""
        user_id = callback_query.from_user.id
        action = callback_query.data
        message = callback_query.message

        if action and not action.startswith("mem_"):
            action, _, tag = action.rpartition(":")
            chat = f"tg_{message.chat.id}" if isinstance(message, types.Message) else ""
            mine = prompt_tag((get_pending(user.id, chat) or {}).get("tool_call_id"))
            someone_elses = tag != mine and tag in map(prompt_tag, waiting_for_others(user.id, chat))
        else:
            tag, someone_elses = "", False
        if (action and isinstance(message, types.Message)
                and (someone_elses or not self._own_selection_prompt(user, message, action))):
            await callback_query.answer("⛔ This is waiting for someone else.", show_alert=True)
            return

        await callback_query.answer()
        
        if not callback_query.data:
            return
            
        if action.startswith("mem_"):
            await self.handle_memory_callback(callback_query, user)
            return
            
        if not message or not isinstance(message, types.Message):
            return
        
        session_id = f"tg_{message.chat.id}"
        pending = get_pending(user.id, session_id)
        if pending is None:
            pending = get_pending(user.id, str(user_id))
            if pending is None:
                await message.edit_text("⚠️ *No pending action found or it has expired.*", parse_mode="Markdown")
                return
            session_id = str(user_id)

        # A button of an older message: another prompt waits by now
        if tag != prompt_tag(pending.get("tool_call_id")):
            await message.edit_text(f"⚠️ {NO_LONGER_VALID}")
            return

        # User-selection prompt buttons (single pick / multi-select toggle+done / cancel)
        if action.startswith("sel_"):
            await self.handle_selection_callback(callback_query, user, message, session_id, pending, action)
            return
        
        # Edit confirmation message to indicate processing or rejection state
        if action == "approve_action":
            try:
                await message.edit_text(
                    f"⏳ *Executing approved action:* `{pending['tool_name']}`...", 
                    parse_mode="Markdown"
                )
            except Exception:
                await message.edit_text(
                    f"⏳ Executing approved action: {pending['tool_name']}..."
                )
            action_val = "approve"
        elif action == "extend_iterations":
            try:
                await message.edit_text("🔁 *Extending step limit, continuing...*", parse_mode="Markdown")
            except Exception:
                await message.edit_text("🔁 Extending step limit, continuing...")
            action_val = "extend_iterations"
        elif action == "decline_iterations":
            try:
                await message.edit_text("✋ *Stopping, waiting for your input...*", parse_mode="Markdown")
            except Exception:
                await message.edit_text("✋ Stopping, waiting for your input...")
            action_val = "decline_iterations"
        else:
            await message.edit_text("❌ *Action denied by user.*", parse_mode="Markdown")
            action_val = "deny"
            
        # Start background resume task
        try:
            run = start_resume_task(user, session_id, action_val, follow_up=False,
                                    call_id=str(pending.get("tool_call_id") or ""))
            task = run.task
        except SessionBusyError:
            return
        except SessionGone as gone:  # answered elsewhere meanwhile, or expired
            await message.edit_text(f"⚠️ {gone}")
            return
        
        try:
            while not task.done():
                try:
                    await self.bot.send_chat_action(chat_id=pending["chat_id"], action="typing")
                except Exception:
                    pass
                await asyncio.sleep(4)
            result = await task
            
            # Handle the agent execution result
            await self._handle_agent_result(
                result=result,
                user=user,
                user_id=user_id,
                chat_id=pending["chat_id"],
                status_msg=None, # Already handled in initial run
                is_voice=pending.get("is_voice", False),
                user_text=pending.get("user_text", ""),
                reply_to_message_id=None,
                edit_message=message,
                run=run,
            )
            save_session_debug(user.id, session_id, agent=session_runner.agent())
            
        except Exception as e:
            logger.error(f"Error resuming agent loop: {e}", exc_info=True)
            try:
                await self.bot.send_message(
                    chat_id=pending["chat_id"],
                    text="⚠️ Sorry, I encountered an error while executing the approved action.",
                    reply_markup=self.get_keyboard()
                )
                await self._send_debug_file(user, pending["chat_id"], user_id, e)
            except Exception:
                pass
            save_session_debug(user.id, str(user_id), error_context=traceback.format_exc(), agent=session_runner.agent())

    def _own_selection_prompt(self, user: User, message: types.Message, action: str) -> bool:
        """For a selection button: the message is ``user``'s own prompt (not
        another user's in the same group). Unknown (sent before a restart):
        their pending selection decides, as before."""
        if not action.startswith("sel_"):
            return True
        sent = self.selection_messages.get((user.id, f"tg_{message.chat.id}"))
        return sent is None or sent == message.message_id

    async def handle_selection_callback(self, callback_query: types.CallbackQuery, user: User, message: types.Message,
                                        session_id: str, pending: Dict[str, Any], action: str):
        """Handle inline buttons of an interactive user-selection prompt.

        Single-select picks resume immediately; multi-select toggles update the
        keyboard until ``sel_done`` is pressed; ``sel_cancel`` picks nothing.
        """
        user_id = callback_query.from_user.id
        options = pending.get("options") or []
        multiple = pending.get("multiple", False)

        # Stale selection buttons (session moved past the selection prompt)
        if pending.get("status") != "awaiting_selection":
            try:
                await message.edit_text("⚠️ *This selection is no longer valid.*", parse_mode="Markdown")
            except Exception:
                await message.edit_text("⚠️ This selection is no longer valid.")
            return

        # Multi-select: toggle an option and re-render the keyboard
        if action.startswith("sel_toggle:"):
            try:
                idx = int(action.split(":", 1)[1])
            except ValueError:
                return
            if not (0 <= idx < len(options)):
                return
            toggled = self.selection_toggles.setdefault((user.id, session_id), set())
            if idx in toggled:
                toggled.discard(idx)
            else:
                toggled.add(idx)
            keyboard = self._selection_keyboard((user.id, session_id), options, multiple, pending.get("tool_call_id"))
            try:
                await message.edit_reply_markup(reply_markup=keyboard)
            except Exception as e:
                logger.warning(f"Failed to update selection keyboard: {e}")
            return

        # Resolve the selected option indices
        if action.startswith("sel_pick:"):
            try:
                idx = int(action.split(":", 1)[1])
            except ValueError:
                return
            if not (0 <= idx < len(options)):
                return
            label = options[idx].get("label") or options[idx].get("value") or f"Option {idx + 1}"
            self._forget_selection(user, session_id)
            resume_selection = [idx]
            try:
                await message.edit_text(f"✅ *Selected:* {escape_markdown(str(label))}", parse_mode="Markdown")
            except Exception:
                await message.edit_text(f"✅ Selected: {label}")
        elif action == "sel_cancel":
            resume_selection = []
            self._forget_selection(user, session_id)
            await message.edit_text("❌ Cancelled.")
        elif action == "sel_done":
            resume_selection = sorted(self.selection_toggles.get((user.id, session_id), set()))
            self._forget_selection(user, session_id)
            try:
                await message.edit_text("✅ *Selection received, continuing...*", parse_mode="Markdown")
            except Exception:
                await message.edit_text("✅ Selection received, continuing...")
        else:
            return

        # Start background resume task
        try:
            task = start_resume_selection_task(user, session_id, resume_selection, follow_up=False,
                                               call_id=str(pending.get("tool_call_id") or "")).task
        except SessionBusyError:
            return
        except SessionGone as gone:  # answered elsewhere meanwhile, or expired
            await message.edit_text(f"⚠️ {gone}")
            return

        try:
            while not task.done():
                try:
                    await self.bot.send_chat_action(chat_id=pending["chat_id"], action="typing")
                except Exception:
                    pass
                await asyncio.sleep(4)
            result = await task

            # Handle the agent execution result
            await self._handle_agent_result(
                result=result,
                user=user,
                user_id=user_id,
                chat_id=pending["chat_id"],
                status_msg=None,
                is_voice=pending.get("is_voice", False),
                user_text=pending.get("user_text", ""),
                reply_to_message_id=None,
                edit_message=message
            )
            save_session_debug(user.id, session_id, agent=session_runner.agent())

        except Exception as e:
            logger.error(f"Error resuming selection loop: {e}", exc_info=True)
            try:
                await self.bot.send_message(
                    chat_id=pending["chat_id"],
                    text="⚠️ Sorry, I encountered an error while processing your selection.",
                    reply_markup=self.get_keyboard()
                )
                await self._send_debug_file(user, pending["chat_id"], user_id, e)
            except Exception:
                pass
            save_session_debug(user.id, str(user_id), error_context=traceback.format_exc(), agent=session_runner.agent())

    def _selection_caption(self, pending: Dict[str, Any]) -> str:
        """Render the caption of a user-selection prompt message."""
        prompt = escape_markdown(str(pending.get("prompt") or "Please choose:"))
        multiple = pending.get("multiple", False)
        context = pending.get("context") or ""
        text = f"❓ *{prompt}*\n\n"
        text += "Pick *one or more* options, then press *Done*:\n" if multiple else "Pick an option:\n"
        if context:
            text += f"\n_{escape_markdown(str(context))}_\n"
        return text

    def _forget_selection(self, user: User, session_id: str) -> None:
        self.selection_toggles.pop((user.id, session_id), None)
        self.selection_messages.pop((user.id, session_id), None)

    def _selection_keyboard(self, key: Tuple[str, str], options: List[Dict[str, Any]],
                            multiple: bool, call_id: Any) -> types.InlineKeyboardMarkup:
        """Build the inline keyboard for a user-selection prompt (``key``: user id, session id)."""
        tag = prompt_tag(call_id)
        toggled = self.selection_toggles.get(key, set())
        inline_keyboard = []
        for i, opt in enumerate(options):
            label = opt.get("label") or opt.get("value") or f"Option {i + 1}"
            label = str(label)
            if len(label) > 40:
                label = f"{label[:37]}..."
            if multiple:
                mark = "☑️ " if i in toggled else "⬜️ "
                inline_keyboard.append(
                    [types.InlineKeyboardButton(text=f"{mark}{label}", callback_data=f"sel_toggle:{i}:{tag}")]
                )
            else:
                inline_keyboard.append(
                    [types.InlineKeyboardButton(text=label, callback_data=f"sel_pick:{i}:{tag}")]
                )
        if multiple:
            inline_keyboard.append([types.InlineKeyboardButton(text="✅ Done", callback_data=f"sel_done:{tag}")])
        inline_keyboard.append([types.InlineKeyboardButton(text="❌ Cancel", callback_data=f"sel_cancel:{tag}")])
        return types.InlineKeyboardMarkup(inline_keyboard=inline_keyboard)

    async def _send_selection_prompt(self, chat_id: int, pending: Dict[str, Any], user: User):
        """Send ``user``'s interactive user-selection prompt to a Telegram chat
        (its message id is remembered: only its buttons change their choice)."""
        session_id = f"tg_{chat_id}"
        self._forget_selection(user, session_id)
        options = pending.get("options") or []
        multiple = pending.get("multiple", False)
        text = self._selection_caption(pending)
        keyboard = self._selection_keyboard((user.id, session_id), options, multiple, pending.get("tool_call_id"))
        try:
            sent = await self.bot.send_message(chat_id=chat_id, text=text, reply_markup=keyboard, parse_mode="Markdown")
        except Exception as e:
            logger.warning(f"Failed to send selection prompt with Markdown: {e}")
            sent = await self.bot.send_message(
                chat_id=chat_id,
                text=text.replace("*", "").replace("_", ""),
                reply_markup=keyboard
            )
        message_id = getattr(sent, "message_id", None)
        if isinstance(message_id, int):
            self.selection_messages[(user.id, session_id)] = message_id

    async def handle_memory_callback(self, callback_query: types.CallbackQuery, user: User):
        """Handle callback queries for the interactive memory manager."""
        user_id = callback_query.from_user.id
        action = callback_query.data
        message = callback_query.message
        
        await callback_query.answer()
        
        if not action or not message or not isinstance(message, types.Message):
            return
        if not store.is_connected(user, MEMORY_KIND):
            self.user_memory_states.pop(user_id, None)
            await message.edit_text(NO_MEMORY_TEXT)
            return
            
        # Clear state on any new button press unless it's a specific prompt
        if action not in ("mem_search_prompt", "mem_add_prompt"):
            self.user_memory_states.pop(user_id, None)
            
        if action == "mem_menu":
            keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                [
                    types.InlineKeyboardButton(text="📋 List Memories", callback_data="mem_list_cats"),
                    types.InlineKeyboardButton(text="🔍 Search Memory", callback_data="mem_search_prompt")
                ],
                [
                    types.InlineKeyboardButton(text="➕ Add Memory", callback_data="mem_add_prompt"),
                    types.InlineKeyboardButton(text="❌ Forget Memory", callback_data="mem_forget_select")
                ]
            ])
            await message.edit_text(
                "🧠 *Interactive Memory Manager*\n\n"
                "Use the buttons below to interactively view, search, add, or delete memories.",
                reply_markup=keyboard,
                parse_mode="Markdown"
            )
            
        elif action == "mem_list_cats":
            categories = ["all", "general", "contact", "credential", "preference"]
            try:
                cat_hook = registry.provider("legacy_memory_categories", users.current())
                db_cats = [c for c in (cat_hook.func(users.current()) if cat_hook is not None else [])
                           if c not in categories]
                categories.extend(db_cats)
            except Exception as e:
                logger.warning(f"Failed to fetch dynamic categories: {e}")
                
            inline_keyboard = []
            row = []
            for cat in categories:
                label = "All Categories" if cat == "all" else cat.capitalize()
                row.append(types.InlineKeyboardButton(text=label, callback_data=f"mem_list_cat:{cat}"))
                if len(row) == 2:
                    inline_keyboard.append(row)
                    row = []
            if row:
                inline_keyboard.append(row)
                
            inline_keyboard.append([types.InlineKeyboardButton(text="🔙 Back to Menu", callback_data="mem_menu")])
            
            await message.edit_text(
                "📋 *List Memories*\n\nSelect a category to view:",
                reply_markup=types.InlineKeyboardMarkup(inline_keyboard=inline_keyboard),
                parse_mode="Markdown"
            )
            
        elif action.startswith("mem_list_cat:"):
            category = action.split(":", 1)[1]
            cat_arg = None if category == "all" else category
            
            try:
                res = await registry.execute(users.current(), "recall", {"query": "", "category": cat_arg})
                keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                    [types.InlineKeyboardButton(text="🔙 Back to Categories", callback_data="mem_list_cats")]
                ])
                await message.edit_text(res, reply_markup=keyboard, parse_mode="Markdown")
            except Exception as e:
                logger.error(f"Error in memory callback list: {e}", exc_info=True)
                await message.edit_text(f"❌ Error: {e}", reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
                    [types.InlineKeyboardButton(text="🔙 Back", callback_data="mem_menu")]
                ]))
 
        elif action == "mem_search_prompt":
            self.user_memory_states[user_id] = "awaiting_search_query"
            keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                [types.InlineKeyboardButton(text="❌ Cancel", callback_data="mem_cancel")]
            ])
            await message.edit_text(
                "🔍 *Search Memory*\n\nPlease type the search query/term you want to look up (or click Cancel):",
                reply_markup=keyboard,
                parse_mode="Markdown"
            )
 
        elif action == "mem_add_prompt":
            self.user_memory_states[user_id] = "awaiting_remember_input"
            keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                [types.InlineKeyboardButton(text="❌ Cancel", callback_data="mem_cancel")]
            ])
            await message.edit_text(
                "➕ *Add Memory*\n\nPlease type the information you want to save using the format:\n"
                "`key: value`   or   `key: value | category`\n\n"
                "*Example:*\n"
                "`favorite_coffee: oat flat white`  or\n"
                "`favorite_coffee: oat flat white | preference`",
                reply_markup=keyboard,
                parse_mode="Markdown"
            )
 
        elif action == "mem_forget_select":
            try:
                key_hook = registry.provider("legacy_memory_keys", users.current())
                keys = key_hook.func(users.current()) if key_hook is not None else []
            except Exception as e:
                logger.error(f"Error fetching keys to forget: {e}", exc_info=True)
                await message.edit_text(f"❌ Error fetching keys: {e}", reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
                    [types.InlineKeyboardButton(text="🔙 Back", callback_data="mem_menu")]
                ]))
                return
                
            if not keys:
                keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                    [types.InlineKeyboardButton(text="🔙 Back to Menu", callback_data="mem_menu")]
                ])
                await message.edit_text("❌ You have no saved memories to delete.", reply_markup=keyboard, parse_mode="Markdown")
                return
                
            inline_keyboard = []
            for key in keys:
                btn_text = key if len(key) <= 30 else f"{key[:27]}..."
                inline_keyboard.append([types.InlineKeyboardButton(text=f"🗑️ {btn_text}", callback_data=f"mem_forget_key:{key}")])
                
            inline_keyboard.append([types.InlineKeyboardButton(text="🔙 Cancel / Back", callback_data="mem_menu")])
            
            await message.edit_text(
                "❌ *Forget Memory*\n\nSelect the memory key you want me to forget/delete:",
                reply_markup=types.InlineKeyboardMarkup(inline_keyboard=inline_keyboard),
                parse_mode="Markdown"
            )
 
        elif action.startswith("mem_forget_key:"):
            key = action.split(":", 1)[1]
            try:
                res = await registry.execute(users.current(), "forget_info", {"key": key})
                keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                    [
                        types.InlineKeyboardButton(text="🔙 Back to Delete List", callback_data="mem_forget_select"),
                        types.InlineKeyboardButton(text="🏠 Main Menu", callback_data="mem_menu")
                    ]
                ])
                await message.edit_text(res, reply_markup=keyboard, parse_mode="Markdown")
            except Exception as e:
                logger.error(f"Error deleting key in callback: {e}", exc_info=True)
                await message.edit_text(f"❌ Error: {e}", reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
                    [types.InlineKeyboardButton(text="🔙 Back", callback_data="mem_menu")]
                ]))
 
        elif action == "mem_cancel":
            keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                [types.InlineKeyboardButton(text="🔙 Main Menu", callback_data="mem_menu")]
            ])
            await message.edit_text("❌ Action cancelled.", reply_markup=keyboard)

    async def _handle_agent_result(
        self,
        result: Any,
        user: User,
        user_id: int,
        chat_id: int,
        status_msg: Optional[types.Message],
        is_voice: bool,
        user_text: str,
        reply_to_message_id: Optional[int],
        edit_message: Optional[types.Message] = None,
        run: Any = None,
    ):
        """Process the agent run or resume result.
        Note: history management is handled by session_runner.handle_agent_result.
        This method only handles Telegram UI updates.
        """
        session_id = f"tg_{chat_id}"
        
        if isinstance(result, dict) and result.get("status") == "pending_approval":
            # If it's a voice message, we update the status message to show the transcription
            if is_voice and status_msg:
                try:
                    await status_msg.edit_text(f"🎙️ *You said:* \"_{user_text}_\"", parse_mode="Markdown")
                except Exception:
                    await status_msg.edit_text(f"🎙️ You said: \"{user_text}\"")
            
            # If we had a previous edit_message, mark it as successfully executed
            if edit_message:
                try:
                    await edit_message.edit_text("✅ *Action executed successfully.*", parse_mode="Markdown")
                except Exception:
                    pass
            
            # Format confirmation message and keyboard
            confirm_text = self._format_confirmation_msg(result["tool_name"], result["tool_args"], user)
            tag = prompt_tag(result.get("tool_call_id"))
            keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                [
                    types.InlineKeyboardButton(text="✅ Approve", callback_data=f"approve_action:{tag}"),
                    types.InlineKeyboardButton(text="❌ Deny", callback_data=f"deny_action:{tag}")
                ]
            ])
            if too_long(confirm_text):  # never cut, as a held call's (held_message)
                confirm_text, keyboard = ("Dana needs your approval for something too long to show here in full. "
                                          "Open Dana to read it all and approve or deny it there."), None
            try:
                await self.bot.send_message(
                    chat_id=chat_id,
                    text=confirm_text,
                    reply_markup=keyboard,
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.warning(f"Failed to send confirmation with parse_mode='Markdown', retrying as plain text: {e}")
                await self.bot.send_message(
                    chat_id=chat_id,
                    text=confirm_text,
                    reply_markup=keyboard
                )
        elif isinstance(result, dict) and result.get("status") == "iterations_exceeded":
            # Agent hit the iteration limit — offer to extend or stop & refine.
            if is_voice and status_msg:
                try:
                    await status_msg.edit_text(f"🎙️ *You said:* \"_{user_text}_\"", parse_mode="Markdown")
                except Exception:
                    await status_msg.edit_text(f"🎙️ You said: \"{user_text}\"")

            if edit_message:
                try:
                    await edit_message.edit_text("🔁 *I reached the step limit.*", parse_mode="Markdown")
                except Exception:
                    pass

            summary = (
                f"{AgentOrchestrator.summarize_state(result)}\n\n"
                "*How would you like to proceed?*"
            )
            tag = prompt_tag(result.get("tool_call_id"))
            keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
                [
                    types.InlineKeyboardButton(text="🔁 Extend limit & continue", callback_data=f"extend_iterations:{tag}")
                ],
                [
                    types.InlineKeyboardButton(text="✋ Stop & let me refine", callback_data=f"decline_iterations:{tag}")
                ]
            ])
            try:
                await self.bot.send_message(
                    chat_id=chat_id,
                    text=summary,
                    reply_markup=keyboard,
                    parse_mode="Markdown"
                )
            except Exception:
                await self.bot.send_message(
                    chat_id=chat_id,
                    text=summary,
                    reply_markup=keyboard
                )
        elif isinstance(result, dict) and result.get("status") == "awaiting_selection":
            # The agent asked the user to pick from options — render an
            # interactive single/multi-select prompt.
            if is_voice and status_msg:
                try:
                    await status_msg.edit_text(f"🎙️ *You said:* \"_{user_text}_\"", parse_mode="Markdown")
                except Exception:
                    await status_msg.edit_text(f"🎙️ You said: \"{user_text}\"")

            if edit_message:
                try:
                    await edit_message.edit_text("✅ *Selection received.*", parse_mode="Markdown")
                except Exception:
                    await edit_message.edit_text("✅ Selection received.")

            await self._send_selection_prompt(chat_id, result, user)
        else:
            try:
                response_text, new_entries = result
            except (ValueError, TypeError) as e:
                logger.error(f"Failed to unpack agent result: {result} - error: {e}", exc_info=True)
                response_text = "I encountered an error processing the assistant response."
                new_entries = []
                
            # Changes made at once get an Undo button under the reply.
            undo_kb = self._undo_keyboard(live_undos(run))

            # Reply to the user, in as many messages as it takes (the buttons under the last one)
            heard = f"🎙️ You said: \"{user_text}\"\n\n" if is_voice and status_msg and not edit_message else ""
            first, *rest = parts(heard + response_text)
            first_kb = None if rest else undo_kb
            if edit_message:
                try:
                    # Edit the confirmation/processing message with the final response
                    await edit_message.edit_text(first, reply_markup=first_kb)
                except Exception:
                    # Fallback to sending a new message if edit fails (e.g. invalid markdown tags in LLM output)
                    await self.bot.send_message(chat_id=chat_id, text=first, reply_markup=first_kb if rest else undo_kb or self.get_keyboard())
            elif is_voice and status_msg and rest:
                await status_msg.edit_text(first)
            elif is_voice and status_msg:
                try:
                    await status_msg.edit_text(f"🎙️ *You said:* \"_{user_text}_\"\n\n{response_text}", parse_mode="Markdown", reply_markup=undo_kb)
                except Exception:
                    await status_msg.edit_text(first, reply_markup=undo_kb)
            else:
                await self.bot.send_message(
                    chat_id=chat_id,
                    text=first,
                    reply_to_message_id=reply_to_message_id,
                    reply_markup=first_kb if rest else undo_kb or self.get_keyboard()
                )
            for i, part in enumerate(rest, 1):
                await self.bot.send_message(chat_id=chat_id, text=part,
                                            reply_markup=(undo_kb or self.get_keyboard()) if i == len(rest) else None)

            # If the response indicates an LLM error, trigger the debug attachment
            if response_text.startswith("Sorry, I couldn't get an answer from the AI model"):
                await self._send_debug_file(user, chat_id, user_id, response_text)

    def _format_confirmation_msg(self, tool_name: str, tool_args: Dict[str, Any], user: Optional[User] = None) -> str:
        """The Approve / Deny message for a tool call waiting for the user's OK.
        Worded in core/approval_text.py, shared with the Now screen's approval card."""
        from core import approval_text
        return approval_text.telegram(tool_name, tool_args, user)

    def get_keyboard(self) -> ReplyKeyboardMarkup:
        """Create a persistent keyboard containing the bot commands."""
        keyboard = ReplyKeyboardMarkup(
            keyboard=[
                [
                    KeyboardButton(text="/start"),
                    KeyboardButton(text="/clear"),
                    KeyboardButton(text="/memory"),
                    KeyboardButton(text="/debug")
                ]
            ],
            resize_keyboard=True
        )
        return keyboard

    @staticmethod
    def _undo_keyboard(undos: List[Dict[str, str]]) -> Optional[types.InlineKeyboardMarkup]:
        """One "Undo" button per change of the run (callback ``undo:<id>``)."""
        if not undos:
            return None
        rows = []
        for u in undos[:4]:
            label = u["label"] if len(undos) > 1 else "Undo"
            text = f"↩️ {label}"
            rows.append([types.InlineKeyboardButton(text=text[:60], callback_data=f"undo:{u['id']}")])
        return types.InlineKeyboardMarkup(inline_keyboard=rows)

    async def handle_undo_callback(self, callback_query: types.CallbackQuery):
        """Undo button under a reply: reverse that change (core/undo.py)."""
        undo_id = (callback_query.data or "").split(":", 1)[-1]
        try:
            label = await undo.run(undo_id)
            note, alert = f"↩️ Undone: {label}", False
        except KeyError:
            note, alert = "This can no longer be undone.", True
        except Exception as e:
            logger.warning(f"Telegram undo {undo_id} failed: {e}")
            note, alert = f"Not undone: {e}", True
        await callback_query.answer(note[:190], show_alert=alert)
        message = callback_query.message
        if isinstance(message, types.Message) and not alert:
            # Drop the used button, keep any others.
            kb = message.reply_markup
            rows = [[b for b in row if b.callback_data != callback_query.data]
                    for row in (kb.inline_keyboard if kb else [])]
            rows = [r for r in rows if r]
            try:
                await message.edit_text(f"{message.text or ''}\n\n{note}",
                                        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows) if rows else None)
            except Exception:
                pass

    async def _send_debug_file(self, user: User, chat_id: int, user_id: int, error: Any):
        """Generate and send a debug file containing ``user``'s session state for this chat."""
        try:
            session_id = f"tg_{chat_id}"

            # Format the error message or traceback
            if isinstance(error, Exception):
                error_str = "".join(traceback.format_exception(type(error), error, error.__traceback__))
            else:
                error_str = str(error)

            debug_info = (build_session_debug_payload(user.id, session_id, debug_env.environment_for(user))
                          or {"session_id": session_id})
            debug_info.update({
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "user_id": user_id,
                "chat_id": chat_id,
                "agent_model": getattr(session_runner.agent(), "model", "unknown"),
                "error_context": error_str,
            })

            # Serialize to JSON
            json_str = json.dumps(debug_info, indent=2, default=str)
            file_bytes = json_str.encode("utf-8")

            # Create BufferedInputFile
            filename = f"debug_session_{user_id}_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            document = BufferedInputFile(file_bytes, filename=filename)

            # Send document
            await self.bot.send_document(
                chat_id=chat_id,
                document=document,
                caption="🛠️ Here is the debug session information file.",
                reply_markup=self.get_keyboard()
            )
        except Exception as e:
            logger.error(f"Failed to generate or send debug file: {e}", exc_info=True)
            await self.bot.send_message(
                chat_id=chat_id,
                text="❌ Failed to generate or send the debug session file.",
                reply_markup=self.get_keyboard()
            )

    async def start(self):
        """Start polling incoming updates from Telegram."""
        logger.info("Starting Telegram Bot long polling...")
        # Skip updates that occurred while the bot was offline
        await self.bot.delete_webhook(drop_pending_updates=True)
        await self.dp.start_polling(self.bot)
