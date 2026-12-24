"""Магазин: каталог, карточки товаров, оформление заявки."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from .. import repo, services
from ..callbacks import Shop
from ..constants import STATUS_TEXT
from ..fmt import esc, fmt_price, fmt_ts
from ..texts import LINE
from ..keyboards import back_to_catalog_kb, cancel_kb, catalog_kb, product_kb, skip_comment_kb
from ..utils import edit_cb

router = Router()

CATALOG_HEAD = (
    "🛍 <b>Магазин</b>\n" + LINE + "\n"
    "Выберите товар, чтобы увидеть описание и цену 👇\n\n"
    "💳 Оплата только после подтверждения администратором."
)


async def catalog_view():
    products = await repo.list_products(active_only=True)
    text = CATALOG_HEAD if products else "🛍 <b>Магазин</b>\n" + LINE + "\nКаталог пока пуст. Загляните позже."
    return text, catalog_kb(products)


async def send_catalog(message: Message) -> None:
    text, kb = await catalog_view()
    await message.answer(text, reply_markup=kb)


@router.callback_query(Shop.filter(F.a == "cat"))
async def cb_catalog(cq: CallbackQuery) -> None:
    await repo.clear_pending(cq.from_user.id)
    text, kb = await catalog_view()
    await edit_cb(cq, text, kb)
    await cq.answer()


@router.callback_query(Shop.filter(F.a == "item"))
async def cb_item(cq: CallbackQuery, callback_data: Shop) -> None:
    product = await repo.get_product(callback_data.id)
    if not product or not product["active"]:
        await cq.answer("Товар недоступен", show_alert=True)
        text, kb = await catalog_view()
        await edit_cb(cq, text, kb)
        return
    await edit_cb(cq, services.product_text(product), product_kb(product["id"]))
    await cq.answer()


@router.callback_query(Shop.filter(F.a == "buy"))
async def cb_buy(cq: CallbackQuery, callback_data: Shop, bot: Bot) -> None:
    product = await repo.get_product(callback_data.id)
    if not product or not product["active"]:
        await cq.answer("Товар недоступен", show_alert=True)
        return
    await repo.set_pending(cq.from_user.id, "order_nick", {"pid": product["id"]})
    await cq.answer()
    await bot.send_message(
        cq.from_user.id,
        f"🛒 <b>{esc(product['title'])}</b> - {fmt_price(product['price'])}\n\n"
        "Напишите ваш <b>игровой никнейм</b> одним сообщением (3-24 символа, без пробелов).",
        reply_markup=cancel_kb(),
    )


@router.callback_query(Shop.filter(F.a == "skip"))
async def cb_skip_comment(cq: CallbackQuery, bot: Bot) -> None:
    pending = await repo.pop_pending(cq.from_user.id)  # повторное нажатие получит None
    if not pending or pending["kind"] != "order_comment":
        await cq.answer("Эта заявка уже оформлена или отменена", show_alert=True)
        return
    d = pending["data"]
    order, text = await services.finalize_order(bot, cq.from_user, d["pid"], d["nick"], "")
    await cq.answer()
    await edit_cb(cq, text)


@router.callback_query(Shop.filter(F.a == "my"))
async def cb_my_orders(cq: CallbackQuery) -> None:
    orders = await repo.list_orders(user_id=cq.from_user.id, limit=10)
    if not orders:
        text = "📋 <b>Мои заказы</b>\n\nУ вас пока нет заказов."
    else:
        lines = ["📋 <b>Мои заказы</b> (последние 10)\n"]
        for o in orders:
            lines.append(
                f"<b>№{o['id']}</b> · {esc(o['product_title'])} · {fmt_price(o['price'])}\n"
                f"   {STATUS_TEXT.get(o['status'], o['status'])} · ник <code>{esc(o['nickname'])}</code> · "
                f"{fmt_ts(o['created_at'])}"
            )
        text = "\n".join(lines)
    await edit_cb(cq, text, back_to_catalog_kb())
    await cq.answer()


async def ask_comment(message: Message, pid: int, nick: str) -> None:
    await repo.set_pending(message.from_user.id, "order_comment", {"pid": pid, "nick": nick})
    await message.answer(
        f"Ник: <code>{esc(nick)}</code>\n\n"
        "Напишите комментарий к заказу (какой скин, координаты дома, модель техники, сколько валюты и т. п.) "
        "или нажмите «Без комментария».",
        reply_markup=skip_comment_kb(),
    )
