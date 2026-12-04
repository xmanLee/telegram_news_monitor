import asyncio
from dataclasses import dataclass, field

from telegram_improve.alerts import RuntimeAlerts
from telegram_improve.music import MusicPlayer


@dataclass
class AppState:
    telegram_status: str = "unconfigured"
    telegram_error: str = ""
    me_name: str = ""
    phone_hint: str = ""
    login_queue: asyncio.Queue | None = field(default=None, repr=False)
    player: MusicPlayer = field(default_factory=MusicPlayer)
    alerts: RuntimeAlerts | None = None
