from __future__ import annotations

import asyncio
import logging

import uvicorn

from telegram_news_monitor.alerts import load_alerts
from telegram_news_monitor.bot_forward import BotProblemHandler, watch_problems
from telegram_news_monitor.config import load_settings
from telegram_news_monitor.monitor import run_monitor
from telegram_news_monitor.state import AppState
from telegram_news_monitor.store import Store
from telegram_news_monitor.web import create_app

log = logging.getLogger("telegram_news_monitor")


def main() -> None:
    serve()


def serve(server_box: list | None = None) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = load_settings()
    handler = BotProblemHandler(settings)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    logging.getLogger("telegram_news_monitor").addHandler(handler)
    store = Store(settings.db_path)
    state = AppState()
    state.alerts = load_alerts(settings)
    if not settings.configured:
        state.telegram_status = "unconfigured"
        log.warning("尚未配置 API_ID / API_HASH，只启动本地收件箱。")
    else:
        state.telegram_status = "connecting"
    app = create_app(store, settings, state)

    async def run() -> None:
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host=settings.web_host,
                port=settings.web_port,
                log_level="info",
            )
        )
        if server_box is not None:
            server_box.append(server)
        stop = asyncio.Event()
        problem_task = asyncio.create_task(watch_problems(settings, state, stop))
        monitor_task = None
        if settings.configured:
            monitor_task = asyncio.create_task(run_monitor(settings, store, state, stop))
        try:
            await server.serve()
        finally:
            stop.set()
            problem_task.cancel()
            await asyncio.gather(problem_task, return_exceptions=True)
            if monitor_task is not None:
                monitor_task.cancel()
                await asyncio.gather(monitor_task, return_exceptions=True)
            store.close()

    asyncio.run(run())
