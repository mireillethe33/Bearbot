"""Проверка прав: администраторы бота, администраторы Telegram, модераторы."""
from __future__ import annotations

import time

from . import repo

_status_cache: dict = {}


async def tg_status(bot, chat_id: int, user_id: int) -> str:
    key = (chat_id, user_id)
    now = time.monotonic()
    hit = _status_cache.get(key)
    if hit and now - hit[0] < 60:
        return hit[1]
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        status = getattr(member.status, "value", member.status)
    except Exception:
        status = "unknown"
    if len(_status_cache) > 20000:
        _status_cache.clear()
    _status_cache[key] = (now, str(status))
    return str(status)


def invalidate(chat_id: int, user_id: int) -> None:
    _status_cache.pop((chat_id, user_id), None)


async def is_chat_admin(bot, chat_id: int, user_id: int) -> bool:
    """Админ бота, владелец или администратор чата Telegram."""
    if await repo.is_admin(user_id):
        return True
    return await tg_status(bot, chat_id, user_id) in ("creator", "administrator")


async def is_staff(bot, chat_id: int, user_id: int) -> bool:
    """Любой, на кого не действуют фильтры и наказания: админы + модераторы."""
    if await is_chat_admin(bot, chat_id, user_id):
        return True
    return await repo.get_moderator(chat_id, user_id) is not None


async def has_perm(bot, chat_id: int, user_id: int, perm: str) -> bool:
    if await is_chat_admin(bot, chat_id, user_id):
        return True
    perms = await repo.get_moderator(chat_id, user_id)
    return perms is not None and perm in perms
