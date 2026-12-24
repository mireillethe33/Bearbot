"""Мини веб-сервер для хостингов, где сервис «засыпает» без входящих запросов (Render и т. п.).

Включается автоматически, если задана переменная окружения PORT (Render задаёт её сам).
Адреса: / и /health - отвечают «OK». Подключите к любому из них пинг-сервис.
"""
from __future__ import annotations

import logging

from aiohttp import web

log = logging.getLogger(__name__)


async def start_web(port: int) -> web.AppRunner:
    async def ok(_request: web.Request) -> web.Response:
        return web.Response(text="OK")

    app = web.Application()
    app.router.add_get("/", ok)        # HEAD добавляется автоматически
    app.router.add_get("/health", ok)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info("Веб-сервер для пинга запущен на порту %s", port)
    return runner
