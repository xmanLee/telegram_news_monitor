from __future__ import annotations

import logging
import threading
import time
import urllib.error
import urllib.request

import webview

from telegram_news_monitor.config import load_settings
from telegram_news_monitor.main import serve

log = logging.getLogger("telegram_news_monitor.desktop")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = load_settings()
    url = f"http://{settings.web_host}:{settings.web_port}"
    owns_server = not _ready(url)
    server_box: list = []
    thread = None
    if owns_server:
        thread = threading.Thread(target=serve, args=(server_box,), name="inbox-server", daemon=True)
        thread.start()
        if not _wait_ready(url):
            raise SystemExit(f"本地页面没有在 {url} 起来")
    else:
        log.info("沿用已经在运行的收件箱：%s", url)

    window = webview.create_window(
        "待处理消息",
        url,
        width=1120,
        height=820,
        min_size=(760, 560),
        text_select=True,
    )

    def stop_owned_server() -> None:
        if owns_server and server_box:
            server_box[0].should_exit = True

    window.events.closed += stop_owned_server
    webview.start()
    stop_owned_server()
    if thread is not None:
        thread.join(timeout=5)


def _ready(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/status", timeout=0.4) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _wait_ready(url: str) -> bool:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if _ready(url):
            return True
        time.sleep(0.2)
    return False


if __name__ == "__main__":
    main()
