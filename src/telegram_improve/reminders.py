from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from pathlib import Path

from telegram_improve.config import ROOT, Settings
from telegram_improve.facetime import FaceTimeCaller
from telegram_improve.music import MusicPlayer, ensure_track
from telegram_improve.notify import MacNotifier
from telegram_improve.store import Store

log = logging.getLogger("telegram_improve.reminders")


def in_quiet_hours(now: datetime, spec: str) -> bool:
    spec = spec.strip()
    if not spec:
        return False
    start_raw, end_raw = spec.split("-", 1)
    start = _minutes(start_raw)
    end = _minutes(end_raw)
    current = now.hour * 60 + now.minute
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def _minutes(value: str) -> int:
    hour, minute = value.strip().split(":")
    hour_i, minute_i = int(hour), int(minute)
    if not (0 <= hour_i <= 23 and 0 <= minute_i <= 59):
        raise ValueError(f"无效时间：{value}")
    return hour_i * 60 + minute_i


def summary(messages: list[dict]) -> tuple[str, str]:
    count = len(messages)
    newest = messages[-1]
    who = newest["sender_name"] or newest["chat_title"]
    preview = (newest["preview"] or "").replace("\n", " ").strip()
    if len(preview) > 80:
        preview = preview[:79] + "…"
    title = "有 1 条 Telegram 消息待处理" if count == 1 else f"有 {count} 条 Telegram 消息待处理"
    body = f"{who}：{preview}" if preview else who
    return title, body


def music_file(settings: Settings) -> Path | None:
    if settings.music_path:
        path = Path(settings.music_path).expanduser()
        if not path.exists():
            log.error("找不到自定义音乐：%s", path)
            return None
        return path
    return ensure_track(ROOT / "data" / "private-alert.wav")


def sync_private_music(settings: Settings, store: Store, player: MusicPlayer, music_after_seconds: int) -> None:
    track = music_file(settings) if settings.private_music else None
    now = int(datetime.now().timestamp())
    quiet = in_quiet_hours(datetime.now(), settings.quiet_hours)
    waiting = store.private_overdue(now, music_after_seconds) if track else []
    if track is None or quiet or not waiting:
        player.stop()
        return
    player.start(track)


def _alert_seconds(state) -> tuple[int, int]:
    alerts = state.alerts
    if alerts is None:
        return 600, 900
    current = alerts.snapshot()
    return current["music_after_seconds"], current["facetime_after_seconds"]


async def reminder_loop(settings: Settings, store: Store, notifier: MacNotifier, state, stop: asyncio.Event) -> None:
    caller = FaceTimeCaller()
    player = state.player
    while not stop.is_set():
        try:
            now_dt = datetime.now()
            quiet = in_quiet_hours(now_dt, settings.quiet_hours)
            now = int(now_dt.timestamp())
            if settings.notify_macos and not quiet:
                due = store.due_for_reminder(
                    now,
                    settings.remind_after_seconds,
                    settings.remind_interval_seconds,
                )
                if due:
                    title, body = summary(due)
                    notifier.notify(title, body)
                    store.mark_reminded(
                        [(item["chat_id"], item["message_id"]) for item in due],
                        now,
                    )
                    log.info("已提醒 %s 条待处理消息", len(due))
            music_after, facetime_after = _alert_seconds(state)
            sync_private_music(settings, store, player, music_after)
            await _call_if_unhandled(settings, store, caller, now, quiet, facetime_after)
        except Exception:
            log.exception("提醒循环出错")
        try:
            await asyncio.wait_for(stop.wait(), timeout=10)
        except asyncio.TimeoutError:
            continue
    player.stop()


async def _call_if_unhandled(settings, store, caller: FaceTimeCaller, now: int, quiet: bool, facetime_after_seconds: int) -> None:
    if not settings.facetime_target or quiet:
        return
    waiting = store.attention_overdue(now, facetime_after_seconds)
    repeat = facetime_after_seconds
    due = [
        item
        for item in waiting
        if item["last_facetime_at"] is None or item["last_facetime_at"] <= now - repeat
    ]
    if not due:
        return
    placed = await caller.call(settings.facetime_target, audio=settings.facetime_audio)
    if placed:
        store.mark_facetime([(item["chat_id"], item["message_id"]) for item in due], now)
        log.info("有 %s 条消息超过 %s 秒未处理，已拨打 FaceTime", len(due), facetime_after_seconds)
