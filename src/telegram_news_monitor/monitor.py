from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from telethon import TelegramClient, events, utils
from telethon.tl.functions.messages import GetDialogFiltersRequest
from telethon.tl.types import MessageEntityMentionName, User
from telethon.errors import (
    FloodWaitError,
    MessageIdInvalidError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)
from telethon.tl.custom.message import Message

from telegram_news_monitor.bot_forward import forward_incoming, refresh_bot_messages
from telegram_news_monitor.config import Settings
from telegram_news_monitor.notify import MacNotifier
from telegram_news_monitor.reminders import _alert_seconds, reminder_loop, sync_private_music
from telegram_news_monitor.state import AppState
from telegram_news_monitor.store import Store
from telegram_news_monitor.vip import allowed_when_vip_only, match_key

log = logging.getLogger("telegram_news_monitor.monitor")


class ReplyUnavailable(Exception):
    pass


def clean_reply_text(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("请先填写回复内容")
    if len(text) > 4000:
        raise ValueError("回复最多 4000 个字")
    return text


async def send_chat_reply(client: TelegramClient | None, chat_id: int, message_id: int, text: str) -> None:
    if client is None or not client.is_connected():
        raise ReplyUnavailable("Telegram 还没连上，暂时不能回复")
    body = clean_reply_text(text)
    try:
        try:
            await client.send_message(chat_id, body, reply_to=message_id)
        except MessageIdInvalidError:
            log.info("原消息已不在，改为直接发送 chat=%s", chat_id)
            await client.send_message(chat_id, body)
    except FloodWaitError as exc:
        raise ReplyUnavailable(f"发送太频繁，请等 {exc.seconds} 秒后再试") from exc
    except ReplyUnavailable:
        raise
    except Exception as exc:
        log.warning("回复失败 chat=%s: %s", chat_id, type(exc).__name__)
        raise ReplyUnavailable("这条消息暂时发不出去") from exc


def is_merge_notice(kind: str, text: str) -> bool:
    return kind == "group" and "code branch merge" in (text or "").casefold()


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


def folder_is_watched(settings: Settings, title: str) -> bool:
    return names_always_watched(settings, title) or title in {"重点消息", "重要", "VIP"}


def names_always_watched(settings: Settings, *names: object) -> bool:
    wanted = [item for item in settings.watch_always if item]
    if not wanted:
        return False
    wanted_keys = {match_key(item) for item in wanted}
    for name in names:
        raw = str(name or "").strip()
        if not raw:
            continue
        key = match_key(raw)
        if key in wanted_keys:
            return True
        folded = raw.casefold()
        if any(item.casefold() in folded for item in wanted):
            return True
    return False


def mentions_account(message, username: str = "", user_id: int | None = None) -> bool:
    """Telegram drops the mentioned flag when one message @s too many people."""
    if bool(getattr(message, "mentioned", False)):
        return True
    if user_id:
        for entity in getattr(message, "entities", None) or []:
            if isinstance(entity, MessageEntityMentionName) and int(getattr(entity, "user_id", 0) or 0) == int(user_id):
                return True
    name = (username or "").strip().lstrip("@")
    text = getattr(message, "message", None) or ""
    if not name or not text:
        return False
    return re.search(rf"(?<![A-Za-z0-9_])@{re.escape(name)}(?![A-Za-z0-9_])", text, re.IGNORECASE) is not None


def should_track(event, settings: Settings, extra_names: tuple = (), username: str = "", user_id: int | None = None) -> bool:
    message = event.message
    if message.action or message.out:
        return False
    if names_always_watched(settings, *extra_names):
        return True
    if event.is_private:
        return settings.watch_private
    if event.is_group:
        if settings.watch_groups == "off":
            return False
        if settings.watch_groups == "all":
            return True
        return bool(getattr(event, "mentioned", False)) or mentions_account(message, username, user_id)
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


async def _disconnect(client: TelegramClient) -> None:
    try:
        await client.disconnect()
    except Exception:
        log.debug("断开 Telegram 失败", exc_info=True)


def drop_session(session_path: Path) -> None:
    for path in (
        session_path,
        Path(f"{session_path}.session"),
        Path(f"{session_path}.session-journal"),
    ):
        if path.is_file():
            path.unlink()


def session_must_drop(error: str) -> bool:
    text = error.lower()
    compact = text.replace(" ", "")
    return (
        "authkeyduplicated" in compact
        or "authkeyunregistered" in compact
        or "authorization key" in text
        or ("session file" in text and "no longer be used" in text)
    )


async def run_monitor(settings: Settings, store: Store, state: AppState, stop: asyncio.Event) -> None:
    state.relogin = asyncio.Event()
    drop = False
    while not stop.is_set():
        if drop:
            drop_session(settings.session_path)
            drop = False
        failed = await _monitor_once(settings, store, state, stop)
        if stop.is_set():
            return
        if not failed:
            log.warning("Telegram 连接已断开，保留登录重连")
            state.telegram_status = "connecting"
            state.telegram_error = "连接已断开，正在重连…"
            if not await _sleep_or_stop(stop, 2):
                return
            continue
        if session_must_drop(state.telegram_error):
            if not await _wait_relogin(state, stop):
                return
            drop = True
            continue
        log.warning("连接失败，保留登录后重试：%s", state.telegram_error)
        state.telegram_status = "connecting"
        if not await _sleep_or_stop(stop, 3):
            return


async def _sleep_or_stop(stop: asyncio.Event, seconds: float) -> bool:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        return True
    return False


async def _wait_relogin(state: AppState, stop: asyncio.Event) -> bool:
    event = state.relogin
    if event is None:
        return False
    waiter = asyncio.create_task(event.wait())
    stopper = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait({waiter, stopper}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        waiter.cancel()
        stopper.cancel()
    if stop.is_set():
        event.clear()
        return False
    event.clear()
    return True


async def _monitor_once(settings: Settings, store: Store, state: AppState, stop: asyncio.Event) -> bool:
    ignored = store.handle_merge_notices(int(time.time()))
    if ignored:
        log.info("合码通知不提醒，已忽略 %s 条", len(ignored))
        await refresh_bot_messages(settings, ignored, handled=True)
    state.telegram_status = "connecting"
    state.telegram_error = ""
    state.listening_since = None
    state.login_queue = asyncio.Queue()
    client = TelegramClient(
        str(settings.session_path),
        settings.api_id,
        settings.api_hash,
        sequential_updates=True,
    )
    notifier = MacNotifier()
    reminder_stop = asyncio.Event()
    reminder_task: asyncio.Task | None = None
    failed = False
    try:
        await ensure_authorized(client, settings, state)
        me = await client.get_me()
        state.me_name = display_name(me)
        state.me_username = str(getattr(me, "username", None) or "")
        state.me_id = int(me.id) if getattr(me, "id", None) else None
        state.client = client
        state.telegram_status = "ready"
        state.listening_since = int(time.time())
        log.info("已登录 %s，开始监听收件", state.me_name)

        @client.on(events.NewMessage(incoming=True))
        async def on_incoming(event):
            chat = await event.get_chat()
            sender = await event.get_sender()
            extra = (
                display_name(chat),
                getattr(chat, "username", None),
                display_name(sender),
                getattr(sender, "username", None),
            )
            if event.chat_id not in state.watch_chat_ids and not should_track(
                event, settings, extra, state.me_username, state.me_id
            ):
                if event.is_private:
                    log.info("忽略私聊 chat=%s", event.chat_id)
                return
            await ingest_message(
                store,
                settings,
                event.message,
                chat=chat,
                sender=sender,
                kind=chat_type_of(event),
                chat_id=event.chat_id,
            )

        @client.on(events.NewMessage(outgoing=True))
        async def on_outgoing(event):
            if event.message.action:
                return
            ts = int(event.message.date.timestamp())
            store.note_outgoing(event.chat_id, ts)
            if not settings.auto_handle_on_reply:
                return
            handled = store.handle_chat_before(event.chat_id, ts)
            if handled:
                log.info("你已回复 chat %s，标为已处理 %s 条", event.chat_id, len(handled))
                sync_private_music(settings, store, state.player, _alert_seconds(state)[0])
                await refresh_bot_messages(settings, handled, handled=True)

        reminder_task = asyncio.create_task(
            reminder_loop(settings, store, notifier, state, reminder_stop)
        )

        async def sync_missed() -> None:
            log.info("开始补拉离线更新")
            try:
                await client.catch_up()
                log.info("离线更新补拉完成")
            except Exception:
                log.exception("补拉离线更新失败，改为扫描未读对话")
            count = await backfill_unread(client, store, settings, state)
            log.info("未读回补结束，新写入 %s 条", count)

        asyncio.create_task(sync_missed())
        disconnect = asyncio.create_task(client.run_until_disconnected())
        stopper = asyncio.create_task(stop.wait())
        await asyncio.wait({disconnect, stopper}, return_when=asyncio.FIRST_COMPLETED)
        for task in (disconnect, stopper):
            task.cancel()
        await _disconnect(client)
    except asyncio.CancelledError:
        await _disconnect(client)
        raise
    except Exception as exc:
        failed = True
        state.telegram_error = str(exc)
        log.exception("Telegram 监听失败")
        state.telegram_status = "error" if session_must_drop(state.telegram_error) else "connecting"
        await _disconnect(client)
    finally:
        state.client = None
        reminder_stop.set()
        if reminder_task is not None:
            reminder_task.cancel()
        state.listening_since = None
        if state.telegram_status == "ready":
            state.telegram_status = "stopped"
    return failed


async def remember(event, store: Store, settings: Settings) -> None:
    message = event.message
    chat = await event.get_chat()
    sender = await event.get_sender()
    await ingest_message(
        store,
        settings,
        message,
        chat=chat,
        sender=sender,
        kind=chat_type_of(event),
        chat_id=event.chat_id,
    )


def folder_title(filt) -> str:
    title = getattr(filt, "title", None)
    if title is None:
        return ""
    text = getattr(title, "text", None)
    if text:
        return str(text)
    return str(title)


async def ingest_entity_incoming(
    client: TelegramClient,
    store: Store,
    settings: Settings,
    entity,
    *,
    limit: int,
    cutoff: datetime | None = None,
) -> int:
    ingested = 0
    kind = "private" if isinstance(entity, User) else "group"
    try:
        chat_id = utils.get_peer_id(entity)
    except Exception:
        return 0
    messages = [message async for message in client.iter_messages(entity, limit=limit)]
    for message in reversed(messages):
        if message.action:
            continue
        if getattr(message, "out", False):
            if message.date is not None:
                store.note_outgoing(chat_id, int(message.date.timestamp()))
            continue
        if cutoff is not None:
            date = message.date
            if date is not None and date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            if date is not None and date < cutoff:
                continue
        sender = await message.get_sender()
        if await ingest_message(
            store,
            settings,
            message,
            chat=entity,
            sender=sender,
            kind=kind,
            chat_id=chat_id,
        ):
            ingested += 1
    return ingested


async def ingest_always_chats(
    client: TelegramClient,
    store: Store,
    settings: Settings,
    state: AppState | None = None,
    cutoff: datetime | None = None,
) -> int:
    ingested = 0
    seen: set[int] = set()
    for needle in settings.watch_always:
        try:
            entity = await client.get_entity(needle)
            chat_id = utils.get_peer_id(entity)
        except Exception as exc:
            log.info("解析必看对话失败 %s: %s", needle, type(exc).__name__)
            continue
        if chat_id in seen:
            continue
        seen.add(chat_id)
        if state is not None:
            state.watch_chat_ids.add(chat_id)
        kind = "private" if isinstance(entity, User) else "group"
        log.info("解析到必看 %s id=%s kind=%s", needle, chat_id, kind)
        ingested += await ingest_entity_incoming(client, store, settings, entity, limit=20, cutoff=cutoff)
    return ingested


async def ingest_watch_folders(
    client: TelegramClient,
    store: Store,
    settings: Settings,
    state: AppState | None = None,
    cutoff: datetime | None = None,
) -> int:
    ingested = 0
    try:
        result = await client(GetDialogFiltersRequest())
    except Exception:
        log.exception("读取对话文件夹失败")
        return 0
    filters = getattr(result, "filters", None) or []
    for filt in filters:
        title = folder_title(filt)
        peers = list(getattr(filt, "include_peers", None) or []) + list(
            getattr(filt, "pinned_peers", None) or []
        )
        log.info("对话文件夹 %s peers=%s", title or type(filt).__name__, len(peers))
        if not folder_is_watched(settings, title):
            continue
        log.info("回补文件夹 %s", title)
        seen: set[int] = set()
        for peer in peers:
            try:
                entity = await client.get_entity(peer)
                chat_id = utils.get_peer_id(entity)
            except Exception as exc:
                log.info("文件夹成员解析失败 %s", type(exc).__name__)
                continue
            if chat_id in seen:
                continue
            seen.add(chat_id)
            if state is not None:
                state.watch_chat_ids.add(chat_id)
            log.info("文件夹对话 %s id=%s", display_name(entity), chat_id)
            ingested += await ingest_entity_incoming(client, store, settings, entity, limit=20, cutoff=cutoff)
    return ingested


async def ingest_message(
    store: Store,
    settings: Settings,
    message,
    *,
    chat,
    sender,
    kind: str,
    chat_id: int,
) -> bool:
    if message.action or getattr(message, "out", False):
        return False
    sender_name = display_name(sender)
    chat_title = sender_name if kind == "private" else display_name(chat)
    username = getattr(sender if kind == "private" else chat, "username", None)
    sender_username = getattr(sender, "username", None)
    if not allowed_when_vip_only(
        {
            "sender_name": sender_name,
            "chat_title": chat_title,
            "username": username or sender_username,
        },
        store.list_vips(),
        store.vip_only(),
    ) and not allowed_when_vip_only(
        {
            "sender_name": sender_name,
            "chat_title": chat_title,
            "username": sender_username,
        },
        store.list_vips(),
        store.vip_only(),
    ):
        log.info("只监控 VIP，已忽略 %s / %s", chat_title, sender_name)
        return False
    received_at = int(message.date.timestamp())
    notice = getattr(message, "message", None) or preview_of(message)
    if is_merge_notice(kind, notice):
        log.info("合码通知不提醒：%s / %s", chat_title, sender_name)
        return False
    if store.in_active_chat(chat_id, received_at):
        log.info("正在聊天，3 分钟内的回复不提醒：%s / %s", chat_title, sender_name)
        return False
    inserted = store.add_message(
        chat_id=chat_id,
        message_id=message.id,
        chat_title=chat_title,
        chat_type=kind,
        sender_name=sender_name,
        sender_id=getattr(sender, "id", None),
        username=username,
        preview=preview_of(message),
        received_at=received_at,
    )
    if inserted:
        log.info("新的待处理消息：%s / %s", chat_title, sender_name)
        bot_message_id = await forward_incoming(
            settings,
            chat_title=chat_title,
            chat_type=kind,
            sender_name=sender_name,
            preview=preview_of(message),
        )
        if isinstance(bot_message_id, int):
            store.set_bot_message(chat_id, message.id, bot_message_id)
    return inserted


async def backfill_unread(
    client: TelegramClient,
    store: Store,
    settings: Settings,
    state: AppState | None = None,
) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=2)
    username = str(getattr(state, "me_username", "") or "") if state is not None else ""
    user_id = getattr(state, "me_id", None) if state is not None else None
    ingested = 0
    unread_hits: list[str] = []
    try:
        async for dialog in client.iter_dialogs(limit=300):
            last = dialog.date
            if last is not None and last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            unread = int(dialog.unread_count or 0)
            mentions = int(getattr(dialog, "unread_mentions_count", 0) or 0)
            recent = last is not None and last >= cutoff
            title = getattr(dialog, "name", None) or display_name(dialog.entity)
            if unread > 0:
                unread_hits.append(f"{title}:{unread}")
            uname = getattr(dialog.entity, "username", None)
            if title and ("jsyw" in title.casefold() or "技术支持" in title):
                log.info(
                    "候选对话 %s username=%s unread=%s user=%s group=%s channel=%s",
                    title,
                    uname,
                    unread,
                    dialog.is_user,
                    dialog.is_group,
                    getattr(dialog, "is_channel", False),
                )
            forced = names_always_watched(settings, title, uname)
            if forced and state is not None:
                try:
                    state.watch_chat_ids.add(utils.get_peer_id(dialog.entity))
                except Exception:
                    pass
            if forced:
                log.info("必看对话 %s unread=%s mentions=%s user=%s group=%s", title, unread, mentions, dialog.is_user, dialog.is_group)
            if forced:
                limit = min(max(unread, 5), 20)
            elif dialog.is_user:
                if not settings.watch_private:
                    continue
                if unread <= 0 and not recent:
                    continue
                limit = min(max(unread, 10), 20)
            elif dialog.is_group:
                if settings.watch_groups == "off":
                    continue
                elif settings.watch_groups == "mentions":
                    # Telegram may omit the mention flag, so unread or recent groups still need a look.
                    if mentions <= 0 and unread <= 0 and not recent:
                        continue
                    limit = min(max(mentions, unread, 10), 40)
                else:
                    if unread <= 0 and not recent:
                        continue
                    limit = min(max(unread, 5), 15)
            else:
                continue
            kind = "private" if dialog.is_user else "group"
            entity = dialog.entity
            chat_id = utils.get_peer_id(entity)
            messages = [message async for message in client.iter_messages(entity, limit=limit)]
            for message in reversed(messages):
                if message.action:
                    continue
                if getattr(message, "out", False):
                    if message.date is not None:
                        store.note_outgoing(chat_id, int(message.date.timestamp()))
                    continue
                if (
                    not forced
                    and kind == "group"
                    and settings.watch_groups == "mentions"
                    and not mentions_account(message, username, user_id)
                ):
                    continue
                if (
                    not forced
                    and kind == "group"
                    and settings.watch_groups == "mentions"
                    and not bool(getattr(message, "mentioned", False))
                    and cutoff is not None
                ):
                    date = message.date
                    if date is not None and date.tzinfo is None:
                        date = date.replace(tzinfo=timezone.utc)
                    if date is not None and date < cutoff:
                        continue
                sender = await message.get_sender()
                if await ingest_message(
                    store,
                    settings,
                    message,
                    chat=entity,
                    sender=sender,
                    kind=kind,
                    chat_id=chat_id,
                ):
                    ingested += 1
        ingested += await ingest_always_chats(client, store, settings, state, cutoff)
        ingested += await ingest_watch_folders(client, store, settings, state, cutoff)
        if unread_hits:
            log.info("未读对话 %s", " | ".join(unread_hits[:30]))
    except Exception:
        log.exception("扫描未读对话失败")
    if ingested:
        log.info("回补扫描了 %s 条近期消息（已存在的会跳过）", ingested)
    return ingested
