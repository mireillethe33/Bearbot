"""Фабрики callback-данных."""
from aiogram.filters.callback_data import CallbackData


class Shop(CallbackData, prefix="sh"):
    a: str          # cat | item | buy | my | skip
    id: int = 0


class Cancel(CallbackData, prefix="cx"):
    k: str = "x"


class Adm(CallbackData, prefix="ad"):
    a: str
    id: int = 0
    v: str = ""


class ModSet(CallbackData, prefix="ms"):
    chat: int
    key: str = ""
    d: int = 0


class ModPerm(CallbackData, prefix="mp"):
    chat: int
    uid: int
    perm: str


class Fun(CallbackData, prefix="fn"):
    a: str


class Aban(CallbackData, prefix="ab"):
    chat: int
    uid: int
    ok: int = 0     # 1 - подтвердить, 0 - отмена


class Req(CallbackData, prefix="rq"):
    a: str
    id: int = 0
    b: int = 0      # 1 - открыто из списка админ-панели (показывать «назад»)
