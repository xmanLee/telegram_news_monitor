from __future__ import annotations

import json
import threading
from pathlib import Path

from telegram_news_monitor.config import ROOT, Settings

ALERTS_PATH = ROOT / "data" / "alerts.json"
MIN_SECONDS = 1
MAX_SECONDS = 24 * 60 * 60


class RuntimeAlerts:
    def __init__(self, music_after_seconds: int, facetime_after_seconds: int) -> None:
        self._lock = threading.Lock()
        self.music_after_seconds = music_after_seconds
        self.facetime_after_seconds = facetime_after_seconds

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "music_after_seconds": self.music_after_seconds,
                "facetime_after_seconds": self.facetime_after_seconds,
            }

    def update(self, music_after_seconds: int, facetime_after_seconds: int) -> dict[str, int]:
        music = _bounded(music_after_seconds)
        facetime = _bounded(facetime_after_seconds)
        with self._lock:
            self.music_after_seconds = music
            self.facetime_after_seconds = facetime
            current = {
                "music_after_seconds": music,
                "facetime_after_seconds": facetime,
            }
        ALERTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        ALERTS_PATH.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n")
        return current


def load_alerts(settings: Settings) -> RuntimeAlerts:
    music = settings.private_music_after_seconds
    facetime = settings.facetime_after_seconds
    if ALERTS_PATH.exists():
        try:
            raw = json.loads(ALERTS_PATH.read_text())
            music = _bounded(int(raw["music_after_seconds"]))
            facetime = _bounded(int(raw["facetime_after_seconds"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return RuntimeAlerts(music, facetime)


def _bounded(value: int) -> int:
    if value < MIN_SECONDS or value > MAX_SECONDS:
        raise ValueError(f"秒数需要在 {MIN_SECONDS} 到 {MAX_SECONDS} 之间")
    return value
