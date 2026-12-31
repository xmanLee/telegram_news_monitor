from __future__ import annotations

import asyncio
import json
import subprocess
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from telegram_news_monitor.config import Settings
from telegram_news_monitor.bot_forward import refresh_bot_messages
from telegram_news_monitor.facetime import FaceTimeCaller, mask_label
from telegram_news_monitor.open_chat import chat_url, open_in_lite
from telegram_news_monitor.alerts import _bounded
from telegram_news_monitor.monitor import ReplyUnavailable, clean_reply_text, send_chat_reply
from telegram_news_monitor.reminders import _alert_seconds, sync_private_music
from telegram_news_monitor.state import AppState
from telegram_news_monitor.store import Store

STATIC_DIR = Path(__file__).resolve().parent / "static"


class MessageRef(BaseModel):
    chat_id: int
    message_id: int


class SnoozeRequest(MessageRef):
    minutes: int = Field(ge=1, le=60 * 24 * 14)


class ReplyBody(MessageRef):
    text: str = Field(min_length=1, max_length=4000)


class PhoneBody(BaseModel):
    phone: str = Field(min_length=6, max_length=32)


class CodeBody(BaseModel):
    code: str = Field(min_length=4, max_length=8)


class PasswordBody(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class AlertBody(BaseModel):
    music_after_seconds: int = Field(ge=1, le=24 * 60 * 60)
    facetime_after_seconds: int = Field(ge=1, le=24 * 60 * 60)


class VipBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    music_after_seconds: int = Field(ge=1, le=24 * 60 * 60)
    facetime_after_seconds: int = Field(ge=1, le=24 * 60 * 60)


class VipOnlyBody(BaseModel):
    enabled: bool


class ChatGraceBody(BaseModel):
    enabled: bool
    seconds: int = Field(default=180, ge=1, le=24 * 60 * 60)


def create_app(store: Store, settings: Settings, state: AppState) -> FastAPI:
    app = FastAPI(title="Telegram 待处理")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.middleware("http")
    async def no_store(request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.startswith("/api/") or path.endswith(".js"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response

    @app.get("/")
    def index():
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        if state.telegram_status == "ready":
            label = f"监听中 · {state.me_name or '已登录'}"
            klass = "status ready"
        elif state.telegram_status == "connecting":
            label = "正在登录 Telegram…"
            klass = "status"
        elif state.telegram_status == "error":
            label = "Telegram 连接失败"
            klass = "status error"
        else:
            label = "正在连接本地服务…"
            klass = "status"
        html = html.replace(
            'class="status">正在连接本地服务…',
            f'class="{klass}">{label}',
            1,
        )
        boot = json.dumps(
            {
                "telegram": state.telegram_status,
                "error": state.telegram_error,
                "me_name": state.me_name,
            },
            ensure_ascii=False,
        )
        html = html.replace("</head>", f"<script>window.__BOOTSTRAP_STATUS__={boot};</script></head>", 1)
        return HTMLResponse(
            html,
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate",
                "Pragma": "no-cache",
            },
        )

    @app.get("/api/status")
    def status():
        body = {
            "telegram": state.telegram_status,
            "error": state.telegram_error,
            "me_name": state.me_name,
            "phone_hint": state.phone_hint,
            "listening_since": state.listening_since,
            "watch_private": settings.watch_private,
            "watch_groups": settings.watch_groups,
            "remind_after_seconds": settings.remind_after_seconds,
            "private_music_after_seconds": _alert_seconds(state)[0],
            "facetime_enabled": bool(settings.facetime_target),
            "facetime_label": mask_label(settings.facetime_target),
            "facetime_after_seconds": _alert_seconds(state)[1],
            "bot_enabled": bool(settings.bot_token and settings.bot_chat_id),
            "vip_only": store.vip_only(),
            "chat_grace": store.chat_grace(),
            "chat_grace_seconds": store.chat_grace_seconds(),
            "vips": store.list_vips(),
        }
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    @app.post("/api/facetime")
    async def facetime_now():
        if not settings.facetime_target:
            raise HTTPException(status_code=409, detail="还没有配置 FaceTime 号码")
        caller = FaceTimeCaller()
        placed = await caller.call(settings.facetime_target, audio=settings.facetime_audio)
        if not placed:
            raise HTTPException(status_code=409, detail=caller.last_error or "暂时无法拨打")
        return {"ok": True}

    @app.get("/api/inbox")
    def inbox():
        return store.inbox(now=int(time.time()))

    @app.post("/api/login/retry")
    async def login_retry():
        if state.telegram_status != "error" or state.relogin is None:
            raise HTTPException(status_code=409, detail="当前不需要重新登录")
        state.telegram_status = "connecting"
        state.telegram_error = ""
        state.relogin.set()
        return {"ok": True}

    @app.post("/api/login/phone")
    async def login_phone(body: PhoneBody):
        await _submit_login(state, "phone", body.phone, {"need_phone", "need_code"})
        return {"ok": True}

    @app.post("/api/login/code")
    async def login_code(body: CodeBody):
        await _submit_login(state, "code", body.code, {"need_code"})
        return {"ok": True}

    @app.post("/api/login/password")
    async def login_password(body: PasswordBody):
        await _submit_login(state, "password", body.password, {"need_password"})
        return {"ok": True}

    @app.post("/api/messages/open")
    async def open_message(body: MessageRef):
        item = store.get(body.chat_id, body.message_id)
        if item is None:
            raise HTTPException(status_code=404, detail="找不到这条消息")
        url = chat_url(item)
        if not url:
            raise HTTPException(status_code=409, detail="这条消息没有可打开的对话")
        try:
            await asyncio.to_thread(open_in_lite, url)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=409, detail="没有找到 Telegram Lite") from exc
        except subprocess.CalledProcessError as exc:
            raise HTTPException(status_code=409, detail="无法打开 Telegram Lite") from exc
        return {"ok": True}

    @app.post("/api/messages/reply")
    async def reply_message(body: ReplyBody):
        item = store.get(body.chat_id, body.message_id)
        if item is None or item.get("status") != "pending":
            raise HTTPException(status_code=404, detail="找不到这条待处理消息")
        try:
            text = clean_reply_text(body.text)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            await send_chat_reply(state.client, body.chat_id, body.message_id, text)
        except ReplyUnavailable as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        now = int(time.time())
        store.note_outgoing(body.chat_id, now)
        handled = store.handle_chat_before(body.chat_id, now)
        if handled:
            await refresh_bot_messages(settings, handled, handled=True)
        sync_private_music(settings, store, state.player, _alert_seconds(state)[0])
        return {"ok": True}

    @app.post("/api/messages/handle")
    async def handle(body: MessageRef):
        if not store.mark_handled(body.chat_id, body.message_id, int(time.time())):
            raise HTTPException(status_code=404, detail="找不到这条待处理消息")
        item = store.get(body.chat_id, body.message_id)
        if item is not None:
            await refresh_bot_messages(settings, [item], handled=True)
        sync_private_music(settings, store, state.player, _alert_seconds(state)[0])
        return {"ok": True}

    @app.post("/api/messages/snooze")
    async def snooze(body: SnoozeRequest):
        until = int(time.time()) + body.minutes * 60
        if not store.snooze(body.chat_id, body.message_id, until):
            raise HTTPException(status_code=404, detail="找不到这条待处理消息")
        sync_private_music(settings, store, state.player, _alert_seconds(state)[0])
        return {"ok": True, "snooze_until": until}

    @app.post("/api/messages/reopen")
    async def reopen(body: MessageRef):
        if not store.reopen(body.chat_id, body.message_id):
            raise HTTPException(status_code=404, detail="找不到这条消息")
        item = store.get(body.chat_id, body.message_id)
        if item is not None:
            await refresh_bot_messages(settings, [item], handled=False)
        sync_private_music(settings, store, state.player, _alert_seconds(state)[0])
        return {"ok": True}

    @app.post("/api/alerts")
    async def save_alerts(body: AlertBody):
        if state.alerts is None:
            raise HTTPException(status_code=503, detail="提醒配置还没准备好")
        try:
            saved = state.alerts.update(body.music_after_seconds, body.facetime_after_seconds)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        sync_private_music(settings, store, state.player, saved["music_after_seconds"])
        return saved

    @app.post("/api/vip-only")
    def save_vip_only(body: VipOnlyBody):
        store.set_vip_only(body.enabled)
        sync_private_music(settings, store, state.player, _alert_seconds(state)[0])
        return {"vip_only": store.vip_only()}

    @app.post("/api/chat-grace")
    def save_chat_grace(body: ChatGraceBody):
        store.set_chat_grace(body.enabled, body.seconds)
        return {"chat_grace": store.chat_grace(), "chat_grace_seconds": store.chat_grace_seconds()}

    @app.get("/api/vips")
    def list_vips():
        return {"vips": store.list_vips()}

    @app.post("/api/vips")
    def create_vip(body: VipBody):
        try:
            saved = store.add_vip(body.name, _bounded(body.music_after_seconds), _bounded(body.facetime_after_seconds))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        sync_private_music(settings, store, state.player, _alert_seconds(state)[0])
        return saved

    @app.post("/api/vips/{vip_id}")
    def edit_vip(vip_id: int, body: VipBody):
        try:
            saved = store.update_vip(
                vip_id,
                body.name,
                _bounded(body.music_after_seconds),
                _bounded(body.facetime_after_seconds),
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if saved is None:
            raise HTTPException(status_code=404, detail="找不到这个 VIP")
        sync_private_music(settings, store, state.player, _alert_seconds(state)[0])
        return saved

    @app.delete("/api/vips/{vip_id}")
    def remove_vip(vip_id: int):
        if not store.delete_vip(vip_id):
            raise HTTPException(status_code=404, detail="找不到这个 VIP")
        sync_private_music(settings, store, state.player, _alert_seconds(state)[0])
        return {"ok": True}

    return app


async def _submit_login(state: AppState, kind: str, value: str, allowed: set[str]) -> None:
    if state.login_queue is None or state.telegram_status not in allowed:
        raise HTTPException(status_code=409, detail="当前这一步还不能提交")
    await state.login_queue.put((kind, value.strip()))
