from __future__ import annotations

import subprocess
from pathlib import Path

LITE_APP = Path("/Applications/Telegram Lite.app")


def chat_url(item: dict) -> str:
    username = str(item.get("username") or "").lstrip("@")
    if username and all(ch.isalnum() or ch == "_" for ch in username):
        return f"tg://resolve?domain={username}"
    if item.get("chat_type") == "private":
        user_id = item.get("sender_id") or item.get("chat_id")
        if user_id:
            return f"tg://user?id={int(user_id)}"
    return ""


def open_in_lite(url: str) -> None:
    if not url.startswith("tg://") or not LITE_APP.exists():
        raise FileNotFoundError(LITE_APP)
    subprocess.run(["open", "-a", LITE_APP.name.removesuffix(".app"), url], check=True)
