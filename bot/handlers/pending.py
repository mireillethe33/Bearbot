"""Ввод текста пользователем: никнейм/комментарий заказа, правка товаров, админы, правила."""
from __future__ import annotations

import json
import re

from aiogram import Bot, F, Router
from aiogram.types import Message

from .. import repo, services
from ..fmt import esc, fmt_price
from ..keyboards import cancel_kb, main_kb
from .admin import admins_view, product_view, products_view, texts_view
from .requests import submit_suggestion, submit_unban
from .shop import ask_comment

router = Router()
ADMIN_KINDS = {"edit_field", "add_product", "add_admin", "edit_rules"}
NICK_RE = re.compile(r"^[^\s|<>]{3,24}$")


async def _retry(uid: int, kind: str, data: dict, message: Message, error: str) -> None:
    """Ввод не прошёл проверку - оставляем ожидание и просим повторить."""
    await repo.set_pending(uid, kind, data)
    await message.answer(error, reply_markup=cancel_kb())


def _parse_price(text: str):
    digits = text.replace(" ", "").replace("\u00a0", "").replace("₽", "").replace("р", "")
    return int(digits) if digits.isdigit() and 0 < int(digits) <= 10_000_000 else None


@router.message(F.chat.type == "private", F.text)
async def on_private_text(message: Message, bot: Bot) -> None:
    uid = message.from_user.id
    text = (message.text or "").strip()

    if text.startswith("/"):
        await message.answer(
            "Не нашёл такую команду. Команды модерации и игр работают в группах - полный список в /help.",
            reply_markup=main_kb(),
        )
        return

    pending = await repo.pop_pending(uid)
    if not pending:
        await message.answer("Не понял вас. Воспользуйтесь кнопками меню 👇", reply_markup=main_kb())
        return
    kind, data = pending["kind"], pending["data"]

    if kind in ADMIN_KINDS and not await repo.is_admin(uid):
        await message.answer("⛔ Нет доступа.")
        return

    # ── предложение ──
    if kind == "suggestion":
        if not 10 <= len(text) <= 1000:
            await _retry(uid, kind, data, message, "⚠️ Опишите идею подробнее: от 10 до 1000 символов.")
            return
        await message.answer(await submit_suggestion(bot, message.from_user, text), reply_markup=main_kb())
        return

    # ── заявка на разбан: причина ──
    if kind == "unban_reason":
        if not 5 <= len(text) <= 500:
            await _retry(uid, kind, data, message, "⚠️ Объяснение должно быть от 5 до 500 символов.")
            return
        await message.answer(await submit_unban(bot, message.from_user, data["chat"], text), reply_markup=main_kb())
        return

    # ── заказ: ник ──
    if kind == "order_nick":
        if not NICK_RE.match(text):
            await _retry(uid, kind, data, message,
                         "⚠️ Ник должен быть от 3 до 24 символов без пробелов. Попробуйте ещё раз.")
            return
        await ask_comment(message, data["pid"], text)
        return

    # ── заказ: комментарий ──
    if kind == "order_comment":
        comment = "" if text == "-" else text[:300]
        order, reply = await services.finalize_order(bot, message.from_user, data["pid"], data["nick"], comment)
        await message.answer(reply, reply_markup=main_kb())
        return

    # ── правка поля товара ──
    if kind == "edit_field":
        field, pid = data["field"], data["id"]
        product = await repo.get_product(pid)
        if not product:
            await message.answer("Товар уже удалён.")
            return
        value = None
        if field == "title":
            value = text if 1 <= len(text) <= 60 else None
            err = "⚠️ Название - от 1 до 60 символов."
        elif field == "description":
            value = text if 1 <= len(text) <= 1000 else None
            err = "⚠️ Описание - от 1 до 1000 символов."
        elif field == "price":
            value = _parse_price(text)
            err = "⚠️ Цена - целое число больше нуля."
        else:  # old_price
            if text in {"-", "-", "0"}:
                value = 0
            else:
                value = _parse_price(text)
            err = "⚠️ Старая цена - целое число или «-»."
        if value is None:
            await _retry(uid, kind, data, message, err)
            return
        if field == "old_price" and value == 0:
            value = None
        await repo.update_product(pid, field, value)
        await repo.add_log(0, uid, "product_edit", None, f"{product['title']}: {field}")
        view = await product_view(pid)
        await message.answer("✅ Сохранено.")
        await message.answer(*view[:1], reply_markup=view[1])
        return

    # ── добавление товара (4 шага) ──
    if kind == "add_product":
        step, d = data["step"], data.get("d", {})
        if step == "title":
            if not 1 <= len(text) <= 60:
                await _retry(uid, kind, data, message, "⚠️ Название - от 1 до 60 символов.")
                return
            d["title"] = text
            await repo.set_pending(uid, kind, {"step": "description", "d": d})
            await message.answer("Шаг 2/4. Отправьте <b>описание</b> товара.", reply_markup=cancel_kb())
        elif step == "description":
            if not 1 <= len(text) <= 1000:
                await _retry(uid, kind, data, message, "⚠️ Описание - от 1 до 1000 символов.")
                return
            d["description"] = text
            await repo.set_pending(uid, kind, {"step": "price", "d": d})
            await message.answer("Шаг 3/4. Отправьте <b>цену</b> в рублях (целое число).", reply_markup=cancel_kb())
        elif step == "price":
            price = _parse_price(text)
            if price is None:
                await _retry(uid, kind, data, message, "⚠️ Цена - целое число больше нуля.")
                return
            d["price"] = price
            await repo.set_pending(uid, kind, {"step": "old_price", "d": d})
            await message.answer("Шаг 4/4. Отправьте <b>старую цену</b> (для зачёркивания) или «-», если не нужна.",
                                 reply_markup=cancel_kb())
        else:  # old_price
            old = None
            if text not in {"-", "-", "0"}:
                old = _parse_price(text)
                if old is None:
                    await _retry(uid, kind, data, message, "⚠️ Введите число или «-».")
                    return
            pid = await repo.add_product(d["title"], d["description"], d["price"], old)
            await repo.add_log(0, uid, "product_add", None, d["title"])
            view = await product_view(pid)
            await message.answer("✅ Товар добавлен и виден в каталоге.")
            await message.answer(view[0], reply_markup=view[1])
        return

    # ── новый админ ──
    if kind == "add_admin":
        new_id = None
        if text.lstrip("-").isdigit():
            new_id = int(text)
        elif text.startswith("@"):
            row = await repo.find_user_by_username(text)
            new_id = row["user_id"] if row else None
        if new_id is None:
            await _retry(uid, kind, data, message,
                         "⚠️ Не нашёл такого пользователя. Отправьте числовой ID или @ник того, кто уже писал боту.")
            return
        if await repo.add_admin(new_id, uid):
            await repo.add_log(0, uid, "admin_add", new_id)
            await message.answer(f"✅ Администратор <code>{new_id}</code> добавлен.")
        else:
            await message.answer("Этот пользователь уже администратор.")
        text_, kb = await admins_view()
        await message.answer(text_, reply_markup=kb)
        return

    # ── правила ──
    if kind == "edit_rules":
        if not 1 <= len(text) <= 3000:
            await _retry(uid, kind, data, message, "⚠️ Текст правил - от 1 до 3000 символов.")
            return
        await repo.set_setting("rules", text)
        await repo.add_log(0, uid, "rules", None, "обновлены")
        await message.answer("✅ Правила обновлены.")
        text_, kb = await texts_view()
        await message.answer(text_, reply_markup=kb)
        return

    await message.answer("Не понял вас. Воспользуйтесь кнопками меню 👇", reply_markup=main_kb())
