"""Фильтр команд: работает и со слэшем (/бан, !бан), и без него (бан, мут) - в группах."""
from __future__ import annotations

from typing import Union

from aiogram import Bot
from aiogram.filters import BaseFilter, CommandObject
from aiogram.types import Message

GROUPS = ("group", "supergroup")


class Cmd(BaseFilter):
    def __init__(self, names, bare: bool = True, no_bare=()) -> None:
        self.names = frozenset(n.lower() for n in names)
        self.bare = bare
        self.no_bare = frozenset(n.lower() for n in no_bare)

    async def __call__(self, message: Message, bot: Bot) -> Union[bool, dict]:
        text = message.text or message.caption
        if not text:
            return False
        parts = text.strip().split(maxsplit=1)
        if not parts:
            return False
        first = parts[0].lower()
        args = parts[1].strip() if len(parts) > 1 else None
        prefix = ""
        if first[0] in "/!":
            prefix, first = first[0], first[1:]
        word, _, mention = first.partition("@")
        if not word or word not in self.names:
            return False
        if mention:
            me = await bot.me()
            if (me.username or "").lower() != mention:
                return False
        if prefix == "":
            # без слэша - только в группах, только для разрешённых слов, только точное совпадение первого слова
            if mention or not self.bare or word in self.no_bare or message.chat.type not in GROUPS:
                return False
        return {"command": CommandObject(prefix=prefix, command=word, mention=mention or None, args=args)}


def cmd(*names: str, bare: bool = True, no_bare=()) -> Cmd:
    return Cmd(names, bare=bare, no_bare=no_bare)
