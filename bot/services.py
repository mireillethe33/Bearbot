"""Бизнес-логика, общая для нескольких модулей."""
from __future__ import annotations

import logging
from typing import Optional

from aiogram.exceptions import TelegramAPIError
from aiogram.types import User

from . import repo
from .constants import LOG_LABELS, MAX_OPEN_ORDERS, STATUS_TEXT
from .fmt import discount_percent, esc, fmt_price, fmt_ts, mention
from .keyboards import order_admin_kb
from .texts import DEFAULT_RULES, LINE

log = logging.getLogger(__name__)


# ───────────── правила / профиль ─────────────

async def rules_text() -> str:
    text = await repo.get_setting("rules", DEFAULT_RULES)
    return "📜 <b>Правила</b>\n" + LINE + "\n" + esc(text)


async def profile_text(user_id: int, chat_id: Optional[int] = None, own_pm: bool = False) -> str:
    u = await repo.get_user(user_id)
    if not u:
        return "Профиль не найден: этот пользователь ещё не писал боту."
    lines = ["👤 <b>Профиль</b>", LINE, f"Имя: {mention(user_id, u['full_name'])}"]
    if u["username"]:
        lines.append(f"Ник: @{esc(u['username'])}")
    lines += [
        f"ID: <code>{user_id}</code>",
        f"В боте с: {fmt_ts(u['reg_at'])[:10]}",
        f"⭐ Репутация: {u['reputation']}",
        f"💬 Сообщений всего: {u['messages']}",
        f"⚔️ Дуэли: {u['wins']} побед / {u['losses']} поражений",
    ]
    if chat_id and chat_id < 0:
        s = await repo.get_chat_settings(chat_id)
        lines.append(f"💬 Сообщений в этом чате: {await repo.chat_messages(chat_id, user_id)}")
        lines.append(f"⚠️ Предупреждений: {await repo.count_warns(chat_id, user_id)}/{s['max_warns']}")
    if own_pm:
        lines.append(f"🧾 Заказов: {await repo.count_orders(user_id=user_id)}")
    return "\n".join(lines)


# ───────────── заказы ─────────────

def product_text(p: dict) -> str:
    price = f"<b>{fmt_price(p['price'])}</b>"
    old = p.get("old_price")
    sale = ""
    if old and old > p["price"]:
        price = f"<s>{fmt_price(old)}</s>  {price}"
        sale = f"\n🔥 Скидка: <b>-{discount_percent(p['price'], old)}%</b>"
    return (
        f"🛒 <b>{esc(p['title'])}</b>\n{LINE}\n"
        f"{esc(p['description'])}\n\n"
        f"💰 Цена: {price}{sale}\n{LINE}\n"
        "Нажмите «Купить», чтобы оставить заявку."
    )


def order_text(o: dict, admin: bool = False, header: Optional[str] = None) -> str:
    lines = [header or f"🧾 <b>Заказ №{o['id']}</b>"]
    if header:
        lines[0] = f"{header} <b>№{o['id']}</b>"
    lines.append(LINE)
    lines += [
        f"Товар: {esc(o['product_title'])}",
        f"Цена: {fmt_price(o['price'])}",
        f"Игровой ник: <code>{esc(o['nickname'])}</code>",
    ]
    if o.get("comment"):
        lines.append(f"Комментарий: {esc(o['comment'])}")
    if admin:
        who = mention(o["user_id"], o.get("buyer_name"))
        if o.get("buyer_username"):
            who += f" (@{esc(o['buyer_username'])})"
        lines.append(f"Покупатель: {who} · ID <code>{o['user_id']}</code>")
    lines.append(f"Создан: {fmt_ts(o['created_at'])}")
    lines.append(f"Статус: <b>{STATUS_TEXT.get(o['status'], o['status'])}</b>")
    return "\n".join(lines)


async def notify_admins(bot, text: str, kb) -> int:
    sent = 0
    for admin_id in await repo.all_admin_ids():
        try:
            await bot.send_message(admin_id, text, reply_markup=kb)
            sent += 1
        except TelegramAPIError as e:
            log.warning("Не удалось уведомить админа %s: %s", admin_id, e)
    return sent


async def finalize_order(bot, user: User, product_id: int, nickname: str, comment: str):
    """Создаёт заявку. Возвращает (order|None, текст для покупателя)."""
    product = await repo.get_product(product_id)
    if not product or not product["active"]:
        return None, "⚠️ Этот товар больше недоступен. Откройте каталог заново."
    if await repo.count_open_orders(user.id) >= MAX_OPEN_ORDERS:
        return None, (f"⚠️ У вас уже {MAX_OPEN_ORDERS} необработанных заявок. "
                      "Дождитесь решения администрации.")
    oid = await repo.create_order(user.id, user.full_name, user.username, product, nickname, comment)
    order = await repo.get_order(oid)
    await repo.add_log(0, user.id, "order", None, f"№{oid} {product['title']}")
    sent = await notify_admins(
        bot, order_text(order, admin=True, header="🆕 Новая заявка"), order_admin_kb(order)
    )
    if not sent:
        log.error("Заявка №%s сохранена, но ни один администратор не получил уведомление", oid)
    text = (
        f"✅ <b>Заявка №{oid} создана</b>\n\n"
        f"{order_text(order)}\n\n"
        "Администратор рассмотрит её и свяжется с вами. Деньги автоматически не списываются - "
        "оплата только после подтверждения. Вы получите уведомление о результате."
    )
    return order, text


async def notify_user_status(bot, order: dict) -> bool:
    texts = {
        "accepted": (f"✅ Ваш заказ №{order['id']} принят. Администратор свяжется с вами для "
                     "подтверждения оплаты. Деньги автоматически не списываются."),
        "done": f"🏁 Заказ №{order['id']} выполнен. Спасибо за покупку!",
        "rejected": (f"❌ Заказ №{order['id']} отклонён. Если есть вопросы - свяжитесь с администрацией."),
    }
    text = texts.get(order["status"])
    if not text:
        return True
    try:
        await bot.send_message(order["user_id"], text + "\n\n" + order_text(order))
        return True
    except TelegramAPIError as e:
        log.warning("Не удалось уведомить покупателя %s: %s", order["user_id"], e)
        return False


# ───────────── модерация ─────────────

def settings_text(s: dict, chat_id: int, title: str = "") -> str:
    head = "настройки по умолчанию для новых чатов" if chat_id == 0 else (title or "этот чат")
    flags = lambda v: "включено" if v else "выключено"  # noqa: E731
    return (
        f"🛡 <b>Настройки модерации</b> - {esc(head)}\n\n"
        f"Антиспам: {flags(s['antispam'])}\n"
        f"Антифлуд: {flags(s['antiflood'])} (больше {s['flood_limit']} сообщений за {s['flood_seconds']} с "
        f"→ мут на {s['flood_minutes']} мин)\n"
        f"Защита от рекламы: {flags(s['antilink'])}\n"
        f"Лимит предупреждений: {s['max_warns']} → {s['warn_action']} "
        f"(мут на {s['warn_minutes']} мин)"
    )


def log_line(row: dict, show_chat: bool = False) -> str:
    label = LOG_LABELS.get(row["action"], row["action"])
    parts = [f"<code>{fmt_ts(row['ts'])}</code> {label}"]
    if show_chat and row["chat_id"]:
        parts.append(f"[{esc(row.get('chat_title') or row['chat_id'])}]")
    if row.get("target_id"):
        parts.append(f"→ {esc(row.get('target_name') or row['target_id'])}")
    actor = row.get("actor_name") or (row["actor_id"] if row.get("actor_id") else "авто")
    parts.append(f"· {esc(actor)}")
    if row.get("details"):
        parts.append(f"· {esc(row['details'])}")
    return " ".join(parts)
