from __future__ import annotations

import asyncio
import logging

from telethon import TelegramClient, events
from telethon.errors import (
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)
from telethon.tl.custom.message import Message

from telegram_improve.config import Settings
from telegram_improve.notify import MacNotifier
from telegram_improve.reminders import _alert_seconds, reminder_loop, sync_private_music
from telegram_improve.state import AppState
from telegram_improve.store import Store

log = logging.getLogger("telegram_improve.monitor")


def preview_of(message: Message) -> str:
    if message.text:
        return message.text.strip()[:500]
    if message.photo:
        return "[图片]"
    if message.video or message.video_note:
        return "[视频]"
    if message.voice:
        return "[语音]"
    if message.audio:
        return "[音频]"
    if message.sticker:
        return "[贴纸]"
    if message.document:
        return "[文件]"
    if message.gif:
        return "[动图]"
    return "[消息]"


def display_name(entity) -> str:
    if entity is None:
        return "未知"
    first = getattr(entity, "first_name", None) or ""
    last = getattr(entity, "last_name", None) or ""
    full = f"{first} {last}".strip()
    if full:
        return full
    title = getattr(entity, "title", None)
    if title:
        return title
    username = getattr(entity, "username", None)
    if username:
        return f"@{username}"
    return "未知"


def should_track(event, settings: Settings) -> bool:
    message = event.message
    if message.action or message.out:
        return False
    if event.is_private:
        return settings.watch_private
    if event.is_group:
        if settings.watch_groups == "off":
            return False
        if settings.watch_groups == "all":
            return True
        return bool(getattr(event, "mentioned", False) or message.mentioned)
    if event.is_channel:
        return settings.watch_channels
    return False


def chat_type_of(event) -> str:
    if event.is_private:
        return "private"
    if event.is_group:
        return "group"
    return "channel"


def normalize_phone(value: str) -> str:
    raw = value.strip().replace(" ", "").replace("-", "")
    if raw.startswith("00"):
        raw = "+" + raw[2:]
    if raw.startswith("+"):
        return raw
    if raw.isdigit() and len(raw) == 11 and raw.startswith("1"):
        return "+86" + raw
    raise ValueError("请填写带国家码的手机号，例如 +8613800138000")


def mask_phone(phone: str) -> str:
    if len(phone) <= 7:
        return phone
    return f"{phone[:3]}****{phone[-4:]}"


async def ensure_authorized(client: TelegramClient, settings: Settings, state: AppState) -> None:
    await client.connect()
    if await client.is_user_authorized():
        return
    phone = normalize_phone(settings.phone) if settings.phone.strip() else ""
    while True:
        if not phone:
            state.telegram_status = "need_phone"
            while True:
                kind, value = await state.login_queue.get()
                if kind != "phone":
                    continue
                try:
                    phone = normalize_phone(value)
                    break
                except ValueError as exc:
                    state.telegram_error = str(exc)
        if await login_with_code(client, state, phone):
            return
        phone = ""


async def login_with_code(client: TelegramClient, state: AppState, phone: str) -> bool:
    resend = True
    while True:
        if resend:
            state.telegram_status = "connecting"
            state.telegram_error = ""
            try:
                await client.send_code_request(phone)
            except PhoneNumberInvalidError:
                state.telegram_status = "need_phone"
                state.telegram_error = "这个手机号无法登录，请检查国家码。"
                return False
            except FloodWaitError as exc:
                state.telegram_status = "need_phone"
                state.telegram_error = f"发送太频繁，请等 {exc.seconds} 秒后再试。"
                return False
            state.phone_hint = mask_phone(phone)
            state.telegram_status = "need_code"
            state.telegram_error = ""
            resend = False
        kind, value = await state.login_queue.get()
        if kind == "phone":
            try:
                phone = normalize_phone(value)
            except ValueError as exc:
                state.telegram_error = str(exc)
                continue
            resend = True
            continue
        if kind != "code":
            continue
        try:
            await client.sign_in(phone=phone, code=value.strip())
            return True
        except SessionPasswordNeededError:
            await finish_password(client, state)
            return True
        except PhoneCodeInvalidError:
            state.telegram_status = "need_code"
            state.telegram_error = "验证码不正确，请看 Telegram 官方对话里的最新一条。"
        except PhoneCodeExpiredError:
            state.telegram_error = "验证码已过期，正在重新发送。"
            resend = True


async def finish_password(client: TelegramClient, state: AppState) -> None:
    state.telegram_status = "need_password"
    state.telegram_error = ""
    while True:
        kind, value = await state.login_queue.get()
        if kind != "password":
            continue
        try:
            await client.sign_in(password=value)
            return
        except PasswordHashInvalidError:
            state.telegram_status = "need_password"
            state.telegram_error = "两步验证密码不正确。"


async def run_monitor(settings: Settings, store: Store, state: AppState, stop: asyncio.Event) -> None:
    state.telegram_status = "connecting"
    state.telegram_error = ""
    state.login_queue = asyncio.Queue()
    client = TelegramClient(str(settings.session_path), settings.api_id, settings.api_hash)
    notifier = MacNotifier()
    reminder_stop = asyncio.Event()
    reminder_task: asyncio.Task | None = None
    try:
        await ensure_authorized(client, settings, state)
        me = await client.get_me()
        state.me_name = display_name(me)
        state.telegram_status = "ready"
        log.info("已登录 %s，开始监听收件", state.me_name)

        @client.on(events.NewMessage(incoming=True))
        async def on_incoming(event):
            if not should_track(event, settings):
                return
            await remember(event, store)

        @client.on(events.NewMessage(outgoing=True))
        async def on_outgoing(event):
            if not settings.auto_handle_on_reply or event.message.action:
                return
            ts = int(event.message.date.timestamp())
            count = store.handle_chat_before(event.chat_id, ts)
            if count:
                log.info("你已回复 chat %s，标为已处理 %s 条", event.chat_id, count)
                sync_private_music(settings, store, state.player, _alert_seconds(state)[0])

        reminder_task = asyncio.create_task(
            reminder_loop(settings, store, notifier, state, reminder_stop)
        )
        disconnect = asyncio.create_task(client.run_until_disconnected())
        stopper = asyncio.create_task(stop.wait())
        done, pending = await asyncio.wait({disconnect, stopper}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        if stop.is_set():
            await client.disconnect()
    except asyncio.CancelledError:
        await client.disconnect()
        raise
    except Exception as exc:
        state.telegram_status = "error"
        state.telegram_error = str(exc)
        log.exception("Telegram 监听失败")
    finally:
        reminder_stop.set()
        if reminder_task is not None:
            reminder_task.cancel()
        if state.telegram_status == "ready":
            state.telegram_status = "stopped"


async def remember(event, store: Store) -> None:
    message = event.message
    chat = await event.get_chat()
    sender = await event.get_sender()
    kind = chat_type_of(event)
    sender_name = display_name(sender)
    chat_title = sender_name if kind == "private" else display_name(chat)
    username = getattr(sender if kind == "private" else chat, "username", None)
    inserted = store.add_message(
        chat_id=event.chat_id,
        message_id=message.id,
        chat_title=chat_title,
        chat_type=kind,
        sender_name=sender_name,
        sender_id=getattr(sender, "id", None),
        username=username,
        preview=preview_of(message),
        received_at=int(message.date.timestamp()),
    )
    if inserted:
        log.info("新的待处理消息：%s / %s", chat_title, sender_name)
