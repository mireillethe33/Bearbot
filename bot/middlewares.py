"""Мидлвари: защита от повторных нажатий и автомодерация групп."""
from __future__ import annotations

import logging
import re
import time
from collections import deque
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, ChatPermissions, Message

from . import perms, repo
from .fmt import mention
from .utils import send_temp

log = logging.getLogger(__name__)
GROUPS = ("group", "supergroup")


class CallbackThrottle(BaseMiddleware):
    """Гасит «дребезг» - слишком частые нажатия кнопок одним человеком."""

    def __init__(self, interval: float = 0.5) -> None:
        self.interval = interval
        self._last: dict = {}

    async def __call__(self, handler: Callable[[Any, dict], Awaitable[Any]], event: CallbackQuery, data: dict):
        now = time.monotonic()
        uid = event.from_user.id
        last = self._last.get(uid)
        if last is not None and now - last < self.interval:
            try:
                await event.answer("⏳ Не так быстро")
            except TelegramAPIError:
                pass
            return None
        if len(self._last) > 5000:
            self._last.clear()
        self._last[uid] = now
        return await handler(event, data)


LINK_RE = re.compile(
    r"(https?://|www\.|t\.me/|telegram\.me/|joinchat|"
    r"\b[a-z0-9-]+\.(?:ru|com|net|org|me|io|su|xyz|top|club|info|ly|gg|cc|tk|shop|site|online)\b)",
    re.IGNORECASE,
)
_flood: dict = {}
_flood_punished: dict = {}
_texts: dict = {}
_known_chats: set = set()


def has_link(message: Message) -> bool:
    for ent in (message.entities or []) + (message.caption_entities or []):
        if ent.type in ("url", "text_link"):
            return True
    return bool(LINK_RE.search(message.text or message.caption or ""))


class GroupGuard(BaseMiddleware):
    """Учёт активности + антифлуд, антиспам и защита от рекламы."""

    async def __call__(self, handler: Callable[[Any, dict], Awaitable[Any]], event: Message, data: dict):
        if event.chat.type not in GROUPS or not event.from_user or event.from_user.is_bot or event.sender_chat:
            return await handler(event, data)
        blocked = False
        try:
            blocked = await self._check(data["bot"], event)
        except Exception:  # автомодерация не должна ронять обработку сообщений
            log.exception("GroupGuard error")
        if blocked:
            return None
        return await handler(event, data)

    async def _check(self, bot, event: Message) -> bool:
        from .handlers.moderation import issue_warn  # локальный импорт: избегаем цикла

        chat_id, u = event.chat.id, event.from_user
        await repo.register_message(chat_id, u.id, u.username, u.full_name)
        if chat_id not in _known_chats:
            await repo.upsert_chat(chat_id, event.chat.title)
            _known_chats.add(chat_id)
        if await perms.is_staff(bot, chat_id, u.id):
            return False

        s = await repo.get_chat_settings(chat_id)
        now = time.monotonic()
        key = (chat_id, u.id)

        # антифлуд
        if s["antiflood"]:
            dq = _flood.setdefault(key, deque())
            dq.append(now)
            while dq and now - dq[0] > s["flood_seconds"]:
                dq.popleft()
            if len(dq) > s["flood_limit"]:
                await self._delete(event)
                if _flood_punished.get(key) is None or _flood_punished[key] < now:
                    _flood_punished[key] = now + 30
                    try:
                        await bot.restrict_chat_member(
                            chat_id, u.id, permissions=ChatPermissions(can_send_messages=False),
                            until_date=int(time.time()) + s["flood_minutes"] * 60,
                        )
                        await repo.add_log(chat_id, bot.id, "flood", u.id, f"мут на {s['flood_minutes']} мин")
                        await send_temp(bot, chat_id,
                                        f"💬 {mention(u.id, u.full_name)} замучен за флуд на {s['flood_minutes']} мин.")
                    except TelegramAPIError as e:
                        log.warning("flood mute failed: %s", e)
                return True
            if len(_flood) > 20000:
                _flood.clear()

        # антиспам
        if s["antispam"]:
            text = (event.text or event.caption or "").strip().lower()
            reason = None
            mentions = sum(1 for e in (event.entities or []) + (event.caption_entities or [])
                           if e.type in ("mention", "text_mention"))
            if mentions >= 5:
                reason = "массовые упоминания"
            elif re.search(r"(.)\1{24,}", text):
                reason = "спам символами"
            elif len(text) >= 4:
                dq = _texts.setdefault(key, deque(maxlen=10))
                dq.append((now, hash(text)))
                if sum(1 for t, h in dq if h == hash(text) and now - t < 60) >= 3:
                    reason = "повторяющиеся сообщения"
                if len(_texts) > 20000:
                    _texts.clear()
            if reason:
                await self._delete(event)
                await repo.add_log(chat_id, bot.id, "spam", u.id, reason)
                await send_temp(bot, chat_id, await issue_warn(bot, chat_id, u.id, u.full_name, bot.id, f"спам: {reason}"))
                return True

        # реклама / ссылки
        if s["antilink"] and has_link(event):
            await self._delete(event)
            await repo.add_log(chat_id, bot.id, "link", u.id, "ссылка/реклама")
            await send_temp(bot, chat_id, await issue_warn(bot, chat_id, u.id, u.full_name, bot.id, "реклама / ссылка"))
            return True
        return False

    @staticmethod
    async def _delete(event: Message) -> None:
        try:
            await event.delete()
        except TelegramAPIError as e:
            log.warning("Не удалось удалить сообщение (нужны права администратора): %s", e)
