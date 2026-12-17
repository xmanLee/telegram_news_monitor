from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


@dataclass(frozen=True)
class Settings:
    api_id: int | None
    api_hash: str
    phone: str
    session_path: Path
    db_path: Path
    watch_private: bool
    watch_groups: str
    watch_channels: bool
    auto_handle_on_reply: bool
    remind_after_seconds: int
    remind_interval_seconds: int
    quiet_hours: str
    notify_macos: bool
    private_music: bool
    private_music_after_seconds: int
    private_music_repeat_seconds: int
    music_path: str
    facetime_target: str
    facetime_audio: bool
    facetime_after_seconds: int
    facetime_repeat_seconds: int
    web_host: str
    web_port: int
    bot_token: str
    bot_chat_id: str
    bot_heartbeat: bool
    watch_always: tuple[str, ...] = ()

    @property
    def configured(self) -> bool:
        return self.api_id is not None and bool(self.api_hash)


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    api_raw = os.getenv("API_ID", "").strip()
    api_id = int(api_raw) if api_raw else None
    watch_groups = os.getenv("WATCH_GROUPS", "mentions").strip().lower() or "mentions"
    if watch_groups not in {"off", "mentions", "all"}:
        raise ValueError("WATCH_GROUPS 只能是 off、mentions 或 all")
    always_raw = os.getenv("WATCH_ALWAYS", "JSYW 技术支持,yw_jssupport")
    watch_always = tuple(part.strip() for part in always_raw.split(",") if part.strip())

    return Settings(
        api_id=api_id,
        api_hash=os.getenv("API_HASH", "").strip(),
        phone=os.getenv("PHONE", "").strip(),
        session_path=data_dir / "telegram",
        db_path=data_dir / "inbox.db",
        watch_private=_bool("WATCH_PRIVATE", True),
        watch_groups=watch_groups,
        watch_channels=_bool("WATCH_CHANNELS", False),
        auto_handle_on_reply=_bool("AUTO_HANDLE_ON_REPLY", True),
        remind_after_seconds=_int("REMIND_AFTER_SECONDS", 300),
        remind_interval_seconds=_int("REMIND_INTERVAL_SECONDS", 900),
        quiet_hours=os.getenv("QUIET_HOURS", "").strip(),
        notify_macos=_bool("NOTIFY_MACOS", True),
        private_music=_bool("PRIVATE_MUSIC", True),
        private_music_after_seconds=_int("PRIVATE_MUSIC_AFTER_SECONDS", 600),
        private_music_repeat_seconds=_int("PRIVATE_MUSIC_REPEAT_SECONDS", 600),
        music_path=os.getenv("MUSIC_PATH", "").strip(),
        facetime_target=os.getenv("FACETIME_TARGET", "").strip(),
        facetime_audio=_bool("FACETIME_AUDIO", True),
        facetime_after_seconds=_int("FACETIME_AFTER_SECONDS", 900),
        facetime_repeat_seconds=_int("FACETIME_REPEAT_SECONDS", 900),
        web_host=os.getenv("WEB_HOST", "127.0.0.1").strip() or "127.0.0.1",
        web_port=_int("WEB_PORT", 8787),
        bot_token=os.getenv("BOT_TOKEN", "").strip(),
        bot_chat_id=os.getenv("BOT_CHAT_ID", "").strip(),
        bot_heartbeat=_bool("BOT_HEARTBEAT", True),
        watch_always=watch_always,
    )
