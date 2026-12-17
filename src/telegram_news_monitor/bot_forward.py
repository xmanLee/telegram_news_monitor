from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.error
import urllib.request
from datetime import datetime

from telegram_news_monitor.config import Settings

log = logging.getLogger("telegram_news_monitor.bot")

_recent_problems: dict[str, float] = {}
_PROBLEM_WINDOW = 15 * 60
_STATUS_TEXT = {
    "unconfigured": "尚未配置 API_ID / API_HASH，无法登录。",
    "need_phone": "尚未登录 Telegram，需要填写手机号。",
    "need_code": "等待登录验证码。",
    "need_password": "等待两步验证密码。",
    "error": "Telegram 监听失败。",
    "stopped": "监听已停止。",
}

_KIND = {"private": "私聊", "group": "群", "channel": "频道"}
# ⭕ 在 Telegram 里是红色空心圆。绿色没有空心圆表情，已处理用绿色圆圈。
PENDING_MARK = "⭕"
HANDLED_MARK = "🟢"


def format_forward(
    *,
    chat_title: str,
    chat_type: str,
    sender_name: str,
    preview: str,
    handled: bool = False,
) -> str:
    kind = _KIND.get(chat_type, "消息")
    title = chat_title or sender_name or "未知"
    mark = HANDLED_MARK if handled else PENDING_MARK
    lines = [f"{mark} {kind} · {title}"]
    if chat_type != "private" and sender_name and sender_name != title:
        lines.append(f"来自 {sender_name}")
    text = (preview or "").strip()
    if text:
        lines.append(text)
    body = "\n".join(lines)
    return body[:4000]


def _api(token: str, method: str, payload: dict) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode())


def _post(token: str, chat_id: str, text: str) -> int | None:
    data = _api(
        token,
        "sendMessage",
        {"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
    )
    result = data.get("result") or {}
    message_id = result.get("message_id")
    return int(message_id) if message_id is not None else None


def _edit(token: str, chat_id: str, message_id: int, text: str) -> None:
    _api(
        token,
        "editMessageText",
        {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "disable_web_page_preview": True,
        },
    )


async def forward_incoming(
    settings: Settings,
    *,
    chat_title: str,
    chat_type: str,
    sender_name: str,
    preview: str,
    poster=_post,
) -> bool:
    token = settings.bot_token.strip()
    chat_id = settings.bot_chat_id.strip()
    if not token or not chat_id:
        return False
    text = format_forward(
        chat_title=chat_title,
        chat_type=chat_type,
        sender_name=sender_name,
        preview=preview,
    )
    try:
        message_id = await asyncio.to_thread(poster, token, chat_id, text)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        detail = str(exc).replace(token, "***")
        log.warning("转发到机器人失败：%s", detail)
        return None
    log.info("已转发到机器人：%s", chat_title or sender_name)
    return message_id if isinstance(message_id, int) else True


def heartbeat_slot(now: datetime) -> str:
    return now.strftime("%Y-%m-%d %H")


def heartbeat_text(now: datetime, name: str = "") -> str:
    who = f" · {name}" if name else ""
    return f"心跳 {now.strftime('%Y-%m-%d %H:00')}{who} · 监听正常"


async def send_heartbeat(settings: Settings, now: datetime, name: str = "", poster=_post) -> bool | None:
    if not settings.bot_heartbeat:
        return None
    token = settings.bot_token.strip()
    chat_id = settings.bot_chat_id.strip()
    if not token or not chat_id:
        return None
    text = heartbeat_text(now, name)
    try:
        await asyncio.to_thread(poster, token, chat_id, text)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        detail = str(exc).replace(token, "***")
        log.warning("心跳发送失败：%s", detail)
        return False
    log.info("已发送整点心跳")
    return True


async def refresh_bot_messages(settings: Settings, items: list[dict], *, handled: bool) -> None:
    token = settings.bot_token.strip()
    chat_id = settings.bot_chat_id.strip()
    if not token or not chat_id:
        return
    for item in items:
        bot_message_id = item.get("bot_message_id")
        if not bot_message_id:
            continue
        text = format_forward(
            chat_title=item.get("chat_title") or "",
            chat_type=item.get("chat_type") or "",
            sender_name=item.get("sender_name") or "",
            preview=item.get("preview") or "",
            handled=handled,
        )
        try:
            await asyncio.to_thread(_edit, token, chat_id, int(bot_message_id), text)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            detail = str(exc).replace(token, "***")
            log.warning("更新机器人消息状态失败：%s", detail)


def problem_text(status: str, error: str = "") -> str | None:
    base = _STATUS_TEXT.get(status)
    if base is None:
        return None
    detail = (error or "").strip()
    if detail and detail not in base:
        return f"报错\n{base}\n{detail}"[:4000]
    return f"报错\n{base}"


def notify_problem(settings: Settings, text: str, poster=_post) -> bool:
    token = settings.bot_token.strip()
    chat_id = settings.bot_chat_id.strip()
    if not token or not chat_id or not text.strip():
        return False
    body = text.replace(token, "***")[:4000]
    now = time.monotonic()
    if now - _recent_problems.get(body, 0) < _PROBLEM_WINDOW:
        return False
    try:
        poster(token, chat_id, body)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        detail = str(exc).replace(token, "***")
        log.warning("报错推送失败：%s", detail)
        return False
    _recent_problems[body] = now
    log.info("已把报错推送给机器人")
    return True


class BotProblemHandler(logging.Handler):
    def __init__(self, settings: Settings) -> None:
        super().__init__(level=logging.ERROR)
        self.settings = settings

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("telegram_news_monitor.bot"):
            return
        try:
            message = self.format(record).replace(self.settings.bot_token, "***")
            notify_problem(self.settings, f"报错\n{message}"[:4000])
        except Exception:
            self.handleError(record)


async def watch_problems(settings: Settings, state, stop: asyncio.Event) -> None:
    previous = None
    while not stop.is_set():
        text = problem_text(state.telegram_status, state.telegram_error)
        if text != previous:
            if text:
                await asyncio.to_thread(notify_problem, settings, text)
            previous = text
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except asyncio.TimeoutError:
            continue
