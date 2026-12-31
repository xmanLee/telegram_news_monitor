import asyncio
from dataclasses import dataclass, field

from telegram_news_monitor.alerts import RuntimeAlerts
from telegram_news_monitor.music import MusicPlayer


@dataclass
class AppState:
    telegram_status: str = "unconfigured"
    telegram_error: str = ""
    me_name: str = ""
    me_username: str = ""
    me_id: int | None = None
    phone_hint: str = ""
    listening_since: int | None = None
    watch_chat_ids: set[int] = field(default_factory=set)
    login_queue: asyncio.Queue | None = field(default=None, repr=False)
    relogin: asyncio.Event | None = field(default=None, repr=False)
    client: object | None = field(default=None, repr=False)
    player: MusicPlayer = field(default_factory=MusicPlayer)
    alerts: RuntimeAlerts | None = None
