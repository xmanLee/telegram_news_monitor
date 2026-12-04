from __future__ import annotations

import asyncio
import subprocess
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from telegram_improve.config import Settings
from telegram_improve.facetime import FaceTimeCaller
from telegram_improve.open_chat import chat_url, open_in_lite
from telegram_improve.reminders import _alert_seconds, sync_private_music
from telegram_improve.state import AppState
from telegram_improve.store import Store

STATIC_DIR = Path(__file__).resolve().parent / "static"


class MessageRef(BaseModel):
    chat_id: int
    message_id: int


class SnoozeRequest(MessageRef):
    minutes: int = Field(ge=1, le=60 * 24 * 14)


class PhoneBody(BaseModel):
    phone: str = Field(min_length=6, max_length=32)


class CodeBody(BaseModel):
    code: str = Field(min_length=4, max_length=8)


class PasswordBody(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class AlertBody(BaseModel):
    music_after_seconds: int = Field(ge=1, le=24 * 60 * 60)
    facetime_after_seconds: int = Field(ge=1, le=24 * 60 * 60)


def create_app(store: Store, settings: Settings, state: AppState) -> FastAPI:
    app = FastAPI(title="Telegram 待处理")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/status")
    def status():
        return {
            "telegram": state.telegram_status,
            "error": state.telegram_error,
            "me_name": state.me_name,
            "phone_hint": state.phone_hint,
            "watch_private": settings.watch_private,
            "watch_groups": settings.watch_groups,
            "remind_after_seconds": settings.remind_after_seconds,
            "private_music_after_seconds": _alert_seconds(state)[0],
            "facetime_enabled": bool(settings.facetime_target),
            "facetime_label": settings.facetime_target,
            "facetime_after_seconds": _alert_seconds(state)[1],
        }

    @app.post("/api/facetime")
    async def facetime_now():
        if not settings.facetime_target:
            raise HTTPException(status_code=409, detail="还没有配置 FaceTime 号码")
        placed = await FaceTimeCaller().call(settings.facetime_target, audio=settings.facetime_audio)
        if not placed:
            raise HTTPException(status_code=409, detail="暂时无法拨打")
        return {"ok": True}

    @app.get("/api/inbox")
    def inbox():
        return store.inbox(now=int(time.time()))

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

    @app.post("/api/messages/handle")
    async def handle(body: MessageRef):
        if not store.mark_handled(body.chat_id, body.message_id, int(time.time())):
            raise HTTPException(status_code=404, detail="找不到这条待处理消息")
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

    return app


async def _submit_login(state: AppState, kind: str, value: str, allowed: set[str]) -> None:
    if state.login_queue is None or state.telegram_status not in allowed:
        raise HTTPException(status_code=409, detail="当前这一步还不能提交")
    await state.login_queue.put((kind, value.strip()))
