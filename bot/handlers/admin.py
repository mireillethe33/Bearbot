"""Административная панель (только в личных сообщениях, только для админов)."""
from __future__ import annotations

import math
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from .. import config, repo, services
from ..cmdfilter import cmd
from ..callbacks import Adm
from ..constants import ORDER_TRANSITIONS, STATUS_ICON, STATUS_TEXT
from ..fmt import esc, fmt_price, short
from ..keyboards import btn, cancel_kb, markup, mod_settings_kb, order_admin_kb
from ..texts import DEFAULT_RULES, LINE
from ..utils import edit_cb, ensure_started, open_bot_kb
from .requests import sugg_list_view, unban_list_view

router = Router()
PAGE = 8

FILTERS = [("waiting", "⏳ Ожидают"), ("accepted", "✅ Приняты"), ("done", "🏁 Выполнены"),
           ("rejected", "❌ Отклонены"), ("all", "📚 Все")]


def _home_row():
    return [btn("◀️ В панель", Adm(a="home"))]


def _pager(a: str, page: int, pages: int, v: str = ""):
    if pages <= 1:
        return None
    return [
        btn("◀️", Adm(a=a, id=max(page - 1, 0), v=v)),
        btn(f"{page + 1}/{pages}", Adm(a="noop")),
        btn("▶️", Adm(a=a, id=min(page + 1, pages - 1), v=v)),
    ]


# ───────────── представления ─────────────

async def home_view():
    waiting = await repo.count_orders("waiting")
    sugg = await repo.count_suggestions("new")
    unbans = await repo.count_unban_requests("waiting")
    text = (
        "⚙️ <b>Админ-панель</b>\n" + LINE + "\n"
        f"Заказов в ожидании: <b>{waiting}</b>\n"
        f"Новых предложений: <b>{sugg}</b>\n"
        f"Заявок на разбан: <b>{unbans}</b>\n"
        "Выберите раздел:"
    )
    kb = markup([
        [btn(f"📦 Заказы ({waiting})", Adm(a="orders", v="waiting")), btn("🛍 Товары", Adm(a="prods"))],
        [btn("👥 Администраторы", Adm(a="admins")), btn("📊 Статистика", Adm(a="stats"))],
        [btn("📜 Логи", Adm(a="logs")), btn("🛡 Настройки модерации", Adm(a="mset"))],
        [btn(f"💡 Предложения ({sugg})", Adm(a="sugg")), btn(f"🔓 Разбан ({unbans})", Adm(a="unbans"))],
        [btn("📝 Тексты бота", Adm(a="texts"))],
    ])
    return text, kb


async def orders_view(status: str, page: int):
    st = None if status == "all" else status
    total = await repo.count_orders(st)
    pages = max(1, math.ceil(total / PAGE))
    page = min(max(page, 0), pages - 1)
    orders = await repo.list_orders(st, PAGE, page * PAGE)
    label = dict(FILTERS).get(status, "Все")
    text = f"📦 <b>Заказы</b> - {label}\nВсего: {total}"
    if not orders:
        text += "\n\nЗаказов нет."
    rows = [
        [btn(f"№{o['id']} · {short(o['product_title'], 22)} · {STATUS_ICON[o['status']]}",
             Adm(a="order", id=o["id"], v=status))]
        for o in orders
    ]
    pager = _pager("orders", page, pages, status)
    if pager:
        rows.append(pager)
    f1 = [btn(("• " if k == status else "") + lbl, Adm(a="orders", v=k)) for k, lbl in FILTERS[:3]]
    f2 = [btn(("• " if k == status else "") + lbl, Adm(a="orders", v=k)) for k, lbl in FILTERS[3:]]
    rows += [f1, f2, _home_row()]
    return text, markup(rows)


async def order_view(order_id: int, back: Optional[str]):
    order = await repo.get_order(order_id)
    if not order:
        return None
    return services.order_text(order, admin=True), order_admin_kb(order, back or "all") or markup(
        [[btn("◀️ К списку заказов", Adm(a="orders", v=back or "all"))]]
    )


async def products_view():
    products = await repo.list_products(active_only=False)
    text = "🛍 <b>Товары</b>\n\n" + (
        "Нажмите на товар, чтобы изменить цену, описание или скрыть." if products else "Товаров пока нет."
    )
    rows = [
        [btn(f"{'👁' if p['active'] else '🚫'} {short(p['title'], 30)} - {fmt_price(p['price'])}",
             Adm(a="prod", id=p["id"]))]
        for p in products
    ]
    rows.append([btn("➕ Добавить товар", Adm(a="padd"))])
    rows.append([btn("♻️ Каталог по умолчанию", Adm(a="preset"))])
    rows.append(_home_row())
    return text, markup(rows)


async def product_view(pid: int):
    p = await repo.get_product(pid)
    if not p:
        return None
    old = fmt_price(p["old_price"]) if p["old_price"] else "-"
    text = (
        f"🛍 <b>Товар №{p['id']}</b> {'(виден)' if p['active'] else '(скрыт)'}\n\n"
        f"Название: {esc(p['title'])}\n"
        f"Описание: {esc(p['description'])}\n"
        f"Цена: {fmt_price(p['price'])}\n"
        f"Старая цена: {old}"
    )
    kb = markup([
        [btn("✏️ Название", Adm(a="pedit", id=pid, v="title")), btn("✏️ Описание", Adm(a="pedit", id=pid, v="description"))],
        [btn("💰 Цена", Adm(a="pedit", id=pid, v="price")), btn("🏷 Старая цена", Adm(a="pedit", id=pid, v="old_price"))],
        [btn("🚫 Скрыть" if p["active"] else "👁 Показать", Adm(a="ptoggle", id=pid))],
        [btn("🗑 Удалить", Adm(a="pdel", id=pid))],
        [btn("◀️ К товарам", Adm(a="prods"))],
    ])
    return text, kb


async def admins_view():
    rows_db = await repo.list_db_admins()
    lines = ["👥 <b>Администраторы бота</b>\n", "Из конфига (.env) - удалить нельзя:"]
    for aid in sorted(config.cfg.admin_ids):
        u = await repo.get_user(aid)
        lines.append(f"• <code>{aid}</code> {esc(u['full_name']) if u else ''}")
    lines.append("\nДобавлены в панели:" if rows_db else "\nДобавленных в панели нет.")
    kb_rows = []
    for r in rows_db:
        lines.append(f"• <code>{r['user_id']}</code> {esc(r['full_name'] or '')}")
        kb_rows.append([btn(f"🗑 Удалить {short(r['full_name'] or str(r['user_id']), 24)}",
                            Adm(a="adel", id=r["user_id"]))])
    kb_rows.append([btn("➕ Добавить админа", Adm(a="aadd"))])
    kb_rows.append(_home_row())
    return "\n".join(lines), markup(kb_rows)


async def stats_view():
    s = await repo.get_stats()
    text = (
        "📊 <b>Статистика бота</b>\n\n"
        f"👤 Пользователей: {s['users']}\n"
        f"👥 Чатов: {s['chats']}\n"
        f"💬 Сообщений учтено: {s['messages']}\n"
        f"⚠️ Предупреждений выдано: {s['warns']}\n"
        f"📜 Записей в журнале: {s['logs']}\n\n"
        f"🛍 Товаров: {s['products']} (скрыто: {s['hidden']})\n"
        f"💡 Предложений: {s['sugg']} · 🔓 Заявок на разбан: {s['unbans']}\n"
        f"🧾 Заказов: {s['orders']}\n"
        f"   ⏳ ожидает: {s['o_waiting']} · ✅ принято: {s['o_accepted']}\n"
        f"   🏁 выполнено: {s['o_done']} · ❌ отклонено: {s['o_rejected']}\n"
        f"💰 Сумма выполненных: {fmt_price(s['revenue'])}"
    )
    return text, markup([_home_row()])


async def logs_view(page: int):
    total = await repo.count_logs()
    pages = max(1, math.ceil(total / 10))
    page = min(max(page, 0), pages - 1)
    rows = await repo.get_logs(None, 10, page * 10)
    body = "\n".join(services.log_line(r, show_chat=True) for r in rows) or "Журнал пуст."
    kb_rows = []
    pager = _pager("logs", page, pages)
    if pager:
        kb_rows.append(pager)
    kb_rows.append(_home_row())
    return f"📜 <b>Журнал действий</b> (всего {total})\n\n{body}", markup(kb_rows)


async def texts_view():
    rules = await repo.get_setting("rules", DEFAULT_RULES)
    text = f"📝 <b>Тексты бота</b>\n\n<b>Текущие правила:</b>\n\n{esc(rules)}"
    kb = markup([
        [btn("✏️ Изменить правила", Adm(a="rules_edit"))],
        [btn("↩️ Вернуть стандартные", Adm(a="rules_reset"))],
        _home_row(),
    ])
    return text, kb


# ───────────── команда ─────────────

@router.message(cmd("admin", "админ", bare=False))
async def cmd_admin(message: Message, bot: Bot) -> None:
    if not await repo.is_admin(message.from_user.id):
        await message.answer("⛔ Нет доступа.")
        return
    if message.chat.type != "private":
        if not await ensure_started(bot, message, "admin"):
            return
        text, kb = await home_view()
        await bot.send_message(message.from_user.id, text, reply_markup=kb)
        me = await bot.me()
        await message.reply("📬 Админ-панель отправлена вам в личные сообщения.", reply_markup=open_bot_kb(me.username))
        return
    text, kb = await home_view()
    await message.answer(text, reply_markup=kb)


# ───────────── обработчик кнопок ─────────────

ALLOWED_FIELDS = {"title", "description", "price", "old_price"}
FIELD_PROMPTS = {
    "title": "новое <b>название</b> (до 60 символов)",
    "description": "новое <b>описание</b> (до 1000 символов)",
    "price": "новую <b>цену</b> в рублях (целое число)",
    "old_price": "<b>старую цену</b> в рублях (число) или «-», чтобы убрать",
}


@router.callback_query(Adm.filter())
async def on_adm(cq: CallbackQuery, callback_data: Adm, bot: Bot) -> None:
    uid = cq.from_user.id
    if not await repo.is_admin(uid):
        await cq.answer("⛔ Нет доступа", show_alert=True)
        return
    a, i, v = callback_data.a, callback_data.id, callback_data.v
    view = None
    toast: Optional[str] = None
    alert = False

    if a == "noop":
        await cq.answer()
        return
    elif a == "home":
        await repo.clear_pending(uid)
        view = await home_view()
    elif a == "orders":
        view = await orders_view(v or "all", i)
    elif a == "order":
        view = await order_view(i, v)
        if view is None:
            toast, alert = "Заказ не найден", True
    elif a == "ost":
        new, _, back = v.partition(".")
        if new not in ORDER_TRANSITIONS:
            toast, alert = "Неизвестное действие", True
        else:
            changed = await repo.set_order_status(i, new, ORDER_TRANSITIONS[new], uid)
            order = await repo.get_order(i)
            if not order:
                toast, alert = "Заказ не найден", True
            else:
                if changed:
                    await repo.add_log(0, uid, "order_status", order["user_id"], f"№{i} → {STATUS_TEXT[new]}")
                    delivered = await services.notify_user_status(bot, order)
                    toast = "Готово. Покупатель уведомлён." if delivered else \
                        "Статус изменён, но покупатель не получил уведомление (бот заблокирован)."
                    alert = not delivered
                else:
                    toast = f"Уже обработано: {STATUS_TEXT[order['status']]}"
                    alert = True
                view = (services.order_text(order, admin=True), order_admin_kb(order, back or None))
    elif a == "prods":
        view = await products_view()
    elif a == "prod":
        view = await product_view(i)
        if view is None:
            toast, alert = "Товар не найден", True
    elif a == "pedit":
        if v not in ALLOWED_FIELDS or not await repo.get_product(i):
            toast, alert = "Товар не найден", True
        else:
            await repo.set_pending(uid, "edit_field", {"id": i, "field": v})
            await cq.answer()
            await bot.send_message(uid, f"Отправьте {FIELD_PROMPTS[v]}.", reply_markup=cancel_kb())
            return
    elif a == "ptoggle":
        p = await repo.get_product(i)
        if not p:
            toast, alert = "Товар не найден", True
        else:
            await repo.update_product(i, "active", 0 if p["active"] else 1)
            await repo.add_log(0, uid, "product_hide", None, f"{p['title']}: {'скрыт' if p['active'] else 'показан'}")
            view = await product_view(i)
    elif a == "pdel":
        p = await repo.get_product(i)
        if not p:
            toast, alert = "Товар не найден", True
        else:
            view = (
                f"🗑 Удалить товар «{esc(p['title'])}»? Заказы с ним сохранятся в истории.",
                markup([[btn("✅ Да, удалить", Adm(a="pdelok", id=i)), btn("✖️ Нет", Adm(a="prod", id=i))]]),
            )
    elif a == "pdelok":
        p = await repo.get_product(i)
        if p and await repo.delete_product(i):
            await repo.add_log(0, uid, "product_del", None, p["title"])
            toast = "Товар удалён"
        else:
            toast = "Товар уже удалён"
        view = await products_view()
    elif a == "preset":
        view = (
            "♻️ <b>Вернуть стандартный каталог?</b>\n\nВсе текущие товары будут заменены на стандартные "
            "(краска, роспись, скин, машина, донат, игровая валюта). История заказов сохранится.",
            markup([[btn("✅ Да, заменить", Adm(a="presetok")), btn("✖️ Нет", Adm(a="prods"))]]),
        )
    elif a == "presetok":
        count = await repo.reset_products()
        await repo.add_log(0, uid, "product_edit", None, f"каталог сброшен ({count} товаров)")
        toast = "Каталог заменён"
        view = await products_view()
    elif a == "padd":
        await repo.set_pending(uid, "add_product", {"step": "title"})
        await cq.answer()
        await bot.send_message(uid, "➕ <b>Новый товар</b>\n\nШаг 1/4. Отправьте <b>название</b> товара.",
                               reply_markup=cancel_kb())
        return
    elif a == "admins":
        view = await admins_view()
    elif a == "aadd":
        await repo.set_pending(uid, "add_admin")
        await cq.answer()
        await bot.send_message(
            uid, "Отправьте <b>Telegram ID</b> (число) или @ник нового администратора. "
                 "Человек должен хотя бы раз написать боту.", reply_markup=cancel_kb())
        return
    elif a == "adel":
        if i in config.cfg.admin_ids:
            toast, alert = "Админа из конфига удалить нельзя", True
        elif await repo.remove_admin(i):
            await repo.add_log(0, uid, "admin_del", i)
            toast = "Администратор удалён"
        else:
            toast = "Уже удалён"
        view = await admins_view()
    elif a == "stats":
        view = await stats_view()
    elif a == "logs":
        view = await logs_view(i)
    elif a == "mset":
        s = await repo.get_chat_settings(0)
        view = (services.settings_text(s, 0), mod_settings_kb(0, s))
    elif a == "texts":
        view = await texts_view()
    elif a == "sugg":
        view = await sugg_list_view(i)
    elif a == "unbans":
        view = await unban_list_view(i)
    elif a == "rules_edit":
        await repo.set_pending(uid, "edit_rules")
        await cq.answer()
        await bot.send_message(uid, "Отправьте новый текст правил одним сообщением (до 3000 символов).",
                               reply_markup=cancel_kb())
        return
    elif a == "rules_reset":
        await repo.del_setting("rules")
        await repo.add_log(0, uid, "rules", None, "сброшены на стандартные")
        toast = "Правила сброшены"
        view = await texts_view()
    else:
        toast, alert = "Неизвестная кнопка", True

    if view:
        await edit_cb(cq, *view)
    await cq.answer(toast, show_alert=alert)
