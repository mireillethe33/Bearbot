"""Точка входа: python main.py"""
from __future__ import annotations

import asyncio
import logging
import os
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError, TelegramUnauthorizedError
from aiogram.types import BotCommand, ErrorEvent

from bot import config, repo
from bot.db import db
from bot.handlers import admin, fun, moderation, pending, requests, shop, start
from bot.middlewares import CallbackThrottle, GroupGuard

log = logging.getLogger("bot")

COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="shop", description="Магазин"),
    BotCommand(command="profile", description="Профиль"),
    BotCommand(command="suggest", description="Предложение по улучшению"),
    BotCommand(command="help", description="Помощь"),
    BotCommand(command="rules", description="Правила"),
    BotCommand(command="top", description="Рейтинг активности"),
    BotCommand(command="ban", description="Бан (ответом на сообщение)"),
    BotCommand(command="mute", description="Мут [время] [причина]"),
    BotCommand(command="warn", description="Предупреждение"),
    BotCommand(command="kick", description="Исключить"),
    BotCommand(command="settings", description="Настройки модерации"),
]


async def on_error(event: ErrorEvent) -> bool:
    exc = event.exception
    if isinstance(exc, TelegramBadRequest) and "message is not modified" in str(exc).lower():
        return True
    log.error("Ошибка при обработке обновления: %r", exc, exc_info=exc)
    cq = event.update.callback_query
    try:
        if cq:
            await cq.answer("⚠️ Произошла ошибка. Попробуйте ещё раз.", show_alert=True)
        elif event.update.message:
            await event.update.message.answer("⚠️ Произошла ошибка. Попробуйте ещё раз позже.")
    except Exception:  # noqa: BLE001
        pass
    return True


async def main() -> None:
    try:
        cfg = config.load()
    except config.ConfigError as e:
        print(f"Ошибка настройки: {e}", file=sys.stderr)
        sys.exit(1)

    logging.basicConfig(
        level=getattr(logging, cfg.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    await db.connect(cfg.db_path)
    await repo.init_data()

    web_runner = None
    port = os.environ.get("PORT", "").strip()
    if port.isdigit():
        from bot.web import start_web

        web_runner = await start_web(int(port))

    bot = Bot(
        token=cfg.token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    dp = Dispatcher()
    dp.errors.register(on_error)
    dp.message.outer_middleware(GroupGuard())
    dp.callback_query.outer_middleware(CallbackThrottle())
    dp.include_routers(
        start.router, shop.router, admin.router, requests.router, moderation.router, fun.router, pending.router
    )

    try:
        me = await bot.get_me()
        log.info("Бот запущен: @%s (id %s)", me.username, me.id)
        await bot.set_my_commands(COMMANDS)
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    except TelegramUnauthorizedError:
        log.error("Неверный BOT_TOKEN - проверьте файл .env")
    except TelegramNetworkError as e:
        log.error("Нет связи с Telegram: %s", e)
    finally:
        if web_runner is not None:
            await web_runner.cleanup()
        await bot.session.close()
        await db.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
