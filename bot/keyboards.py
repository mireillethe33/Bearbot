"""Клавиатуры."""
from __future__ import annotations

from typing import Optional

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from .callbacks import Adm, Cancel, Fun, ModPerm, ModSet, Shop
from .constants import BOOL_SETTINGS, NUM_SETTINGS, PERMS, WARN_ACTIONS
from .fmt import fmt_price, short

BTN_SHOP = "🛍 Магазин"
BTN_PROFILE = "👤 Профиль"
BTN_FUN = "🎮 Развлечения"
BTN_MOD = "🛡 Модерация"
BTN_SUGGEST = "💡 Предложение"
BTN_UNBAN = "🔓 Заявка на разбан"
BTN_HELP = "❓ Помощь"
BTN_RULES = "📜 Правила"
ALL_BUTTONS = {BTN_SHOP, BTN_PROFILE, BTN_FUN, BTN_MOD, BTN_SUGGEST, BTN_UNBAN, BTN_HELP, BTN_RULES}


def btn(text: str, cb) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=cb.pack())


def markup(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=BTN_SHOP), KeyboardButton(text=BTN_PROFILE)],
        [KeyboardButton(text=BTN_FUN), KeyboardButton(text=BTN_MOD)],
        [KeyboardButton(text=BTN_SUGGEST), KeyboardButton(text=BTN_UNBAN)],
        [KeyboardButton(text=BTN_HELP), KeyboardButton(text=BTN_RULES)],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, input_field_placeholder="Выберите раздел")


# ───────────── магазин ─────────────

def catalog_kb(products: list) -> InlineKeyboardMarkup:
    rows = [
        [btn(f"🛒 {short(p['title'], 34)} - {fmt_price(p['price'])}", Shop(a="item", id=p["id"]))]
        for p in products
    ]
    rows.append([btn("📋 Мои заказы", Shop(a="my"))])
    return markup(rows)


def product_kb(product_id: int) -> InlineKeyboardMarkup:
    return markup([
        [btn("🛒 Купить", Shop(a="buy", id=product_id))],
        [btn("◀️ Назад", Shop(a="cat"))],
    ])


def back_to_catalog_kb() -> InlineKeyboardMarkup:
    return markup([[btn("◀️ Назад в каталог", Shop(a="cat"))]])


def cancel_kb(extra: Optional[list] = None) -> InlineKeyboardMarkup:
    rows = list(extra or [])
    rows.append([btn("✖️ Отмена", Cancel())])
    return markup(rows)


def skip_comment_kb() -> InlineKeyboardMarkup:
    return cancel_kb([[btn("➡️ Без комментария", Shop(a="skip"))]])


def order_admin_kb(order: dict, back: Optional[str] = None) -> Optional[InlineKeyboardMarkup]:
    rows = []
    oid, st, suffix = order["id"], order["status"], f".{back or ''}"
    if st == "waiting":
        rows.append([
            btn("✅ Принять", Adm(a="ost", id=oid, v="accepted" + suffix)),
            btn("❌ Отклонить", Adm(a="ost", id=oid, v="rejected" + suffix)),
        ])
    elif st == "accepted":
        rows.append([
            btn("🏁 Выполнен", Adm(a="ost", id=oid, v="done" + suffix)),
            btn("❌ Отклонить", Adm(a="ost", id=oid, v="rejected" + suffix)),
        ])
    if back:
        rows.append([btn("◀️ К списку заказов", Adm(a="orders", v=back))])
    return markup(rows) if rows else None


# ───────────── модерация ─────────────

def mod_settings_kb(chat_id: int, s: dict) -> InlineKeyboardMarkup:
    rows = []
    for key, label in BOOL_SETTINGS.items():
        rows.append([btn(f"{'✅' if s[key] else '❌'} {label}", ModSet(chat=chat_id, key=key))])
    rows.append([btn(f"⚠️ При лимите варнов: {WARN_ACTIONS[s['warn_action']]}",
                     ModSet(chat=chat_id, key="warn_action"))])
    for key, (label, _mn, _mx, _st) in NUM_SETTINGS.items():
        rows.append([
            btn(f"{label}: {s[key]}", ModSet(chat=chat_id, key=key, d=0)),
            btn("-", ModSet(chat=chat_id, key=key, d=-1)),
            btn("+", ModSet(chat=chat_id, key=key, d=1)),
        ])
    if chat_id == 0:
        rows.append([btn("◀️ В панель", Adm(a="home"))])
    return markup(rows)


def perms_kb(chat_id: int, user_id: int, perms: set) -> InlineKeyboardMarkup:
    rows = [
        [btn(f"{'✅' if p in perms else '❌'} {label}", ModPerm(chat=chat_id, uid=user_id, perm=p))]
        for p, label in PERMS.items()
    ]
    return markup(rows)


# ───────────── развлечения ─────────────

def fun_menu_kb() -> InlineKeyboardMarkup:
    return markup([
        [btn("🎱 Шар", Fun(a="ball")), btn("🔮 Предсказание", Fun(a="pred"))],
        [btn("🎲 Кубик", Fun(a="dice")), btn("🪙 Монетка", Fun(a="coin"))],
        [btn("🔢 Число 1-100", Fun(a="rnd")), btn("🎰 Событие", Fun(a="event"))],
        [btn("😂 Шутка", Fun(a="joke"))],
    ])
