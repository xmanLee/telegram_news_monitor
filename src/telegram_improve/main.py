from __future__ import annotations

import asyncio
import logging

import uvicorn

from telegram_improve.alerts import load_alerts
from telegram_improve.config import load_settings
from telegram_improve.monitor import run_monitor
from telegram_improve.state import AppState
from telegram_improve.store import Store
from telegram_improve.web import create_app

log = logging.getLogger("telegram_improve")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = load_settings()
    store = Store(settings.db_path)
    state = AppState()
    state.alerts = load_alerts(settings)
    if not settings.configured:
        state.telegram_status = "unconfigured"
        log.warning("尚未配置 API_ID / API_HASH，只启动本地收件箱。")
    app = create_app(store, settings, state)

    async def serve() -> None:
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host=settings.web_host,
                port=settings.web_port,
                log_level="info",
            )
        )
        stop = asyncio.Event()
        monitor_task = None
        if settings.configured:
            monitor_task = asyncio.create_task(run_monitor(settings, store, state, stop))
        try:
            await server.serve()
        finally:
            stop.set()
            if monitor_task is not None:
                monitor_task.cancel()
                await asyncio.gather(monitor_task, return_exceptions=True)
            store.close()

    asyncio.run(serve())
