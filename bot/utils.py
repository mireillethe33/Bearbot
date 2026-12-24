"""Вспомогательные функции для работы с Telegram."""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

log = logging.getLogger(__name__)
_tasks: set = set()


async def edit_cb(cq: CallbackQuery, text: str, kb: Optional[InlineKeyboardMarkup] = None) -> None:
    """Редактирует сообщение под кнопкой; повторное нажатие и «старые» сообщения не ломают бота."""
    msg = cq.message
    if isinstance(msg, Message):
        try:
            await msg.edit_text(text, reply_markup=kb)
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e).lower():
                return
            log.debug("edit failed, sending new message: %s", e)
    chat_id = msg.chat.id if msg is not None else cq.from_user.id
    await cq.bot.send_message(chat_id, text, reply_markup=kb)


async def send_temp(bot, chat_id: int, text: str, ttl: int = 20) -> None:
    """Отправляет сообщение и удаляет его через ttl секунд."""
    try:
        msg = await bot.send_message(chat_id, text)
    except TelegramAPIError as e:
        log.warning("send_temp failed: %s", e)
        return

    async def _later() -> None:
        await asyncio.sleep(ttl)
        try:
            await bot.delete_message(chat_id, msg.message_id)
        except TelegramAPIError:
            pass

    task = asyncio.create_task(_later())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def tg_error_text(e: Exception) -> str:
    text = str(e)
    low = text.lower()
    if "not enough rights" in low or "need administrator" in low or "can't remove chat owner" in low:
        return "у бота нет нужных прав администратора (или цель - владелец чата)"
    if "user is an administrator" in low or "can't restrict" in low:
        return "нельзя применить к администратору чата"
    if "user not found" in low or "participant_id_invalid" in low:
        return "пользователь не найден в этом чате"
    if "message to delete not found" in low:
        return "сообщение уже удалено"
    return text.replace("Bad Request: ", "").replace("Forbidden: ", "")[:200]


async def ensure_started(bot, message: Message, action: str) -> bool:
    """Бот может писать человеку в личку только после «Старт». Если не нажимал - просим нажать."""
    try:
        await bot.send_chat_action(message.from_user.id, "typing")
        return True
    except (TelegramForbiddenError, TelegramBadRequest):
        me = await bot.me()
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="▶️ Нажать «Старт» в боте", url=f"https://t.me/{me.username}?start={action}")]])
        await message.reply(
            "⚠️ Вы не нажали «Старт» в боте.\n"
            "Нажмите кнопку ниже и в боте нажмите «Старт», потом вернитесь сюда и повторите команду - "
            "только тогда всё заработает.",
            reply_markup=kb,
        )
        return False
    except TelegramAPIError:
        return True  # сетевой сбой: пробуем дальше, реальная отправка сама покажет ошибку


def open_bot_kb(username: str, action: str = "") -> InlineKeyboardMarkup:
    url = f"https://t.me/{username}" + (f"?start={action}" if action else "")
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📬 Открыть бота", url=url)]])
