from __future__ import annotations

import logging
import subprocess
import sys

log = logging.getLogger("telegram_news_monitor.notify")


class MacNotifier:
    def notify(self, title: str, body: str) -> None:
        if sys.platform != "darwin":
            log.info("%s — %s", title, body)
            return
        script = (
            f'display notification "{_escape(body)}" '
            f'with title "{_escape(title)}" sound name "Glass"'
        )
        try:
            subprocess.run(["osascript", "-e", script], check=False, capture_output=True, text=True)
        except OSError:
            log.exception("无法发送 macOS 通知")


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')
