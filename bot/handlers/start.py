"""Старт, главное меню, помощь, правила, профиль."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .. import repo, services
from ..cmdfilter import cmd
from ..callbacks import Adm, Cancel
from ..keyboards import (
    ALL_BUTTONS, BTN_FUN, BTN_HELP, BTN_MOD, BTN_PROFILE, BTN_RULES, BTN_SHOP, BTN_SUGGEST, BTN_UNBAN,
    btn, fun_menu_kb, main_kb, markup,
)
from ..texts import HELP, MOD_HELP, WELCOME
from ..texts import LINE
from ..utils import edit_cb, ensure_started, open_bot_kb
from .requests import start_suggestion, start_unban
from .shop import catalog_view, send_catalog

router = Router()
PRIVATE = F.chat.type == "private"


async def _register(message: Message) -> None:
    u = message.from_user
    if u and not u.is_bot:
        await repo.touch_user(u.id, u.username, u.full_name)


@router.message(CommandStart(), PRIVATE)
async def cmd_start(message: Message, command: CommandObject, bot: Bot) -> None:
    await _register(message)
    uid = message.from_user.id
    await repo.clear_pending(uid)
    await message.answer(WELCOME, reply_markup=main_kb())
    # Диплинк из группы: после «Старт» сразу открываем то, что человек хотел
    if command.args == "shop":
        await send_catalog(message)
    elif command.args == "suggest":
        await start_suggestion(bot, uid)
    elif command.args == "unban":
        await start_unban(bot, uid)
    elif command.args == "admin" and await repo.is_admin(uid):
        from .admin import home_view

        text, kb = await home_view()
        await message.answer(text, reply_markup=kb)


@router.message(CommandStart(), F.chat.type.in_({"group", "supergroup"}))
async def cmd_start_group(message: Message) -> None:
    await message.answer("👋 Я на месте! Команды - /help. Магазин - /shop (откроется в личных сообщениях).")


@router.message(cmd("help", "помощь", "menu", "меню", bare=False))
async def cmd_help(message: Message) -> None:
    await _register(message)
    if message.chat.type == "private":
        await message.answer(HELP, reply_markup=main_kb())
    else:
        await message.answer(HELP)


@router.message(cmd("rules", "правила"))
async def cmd_rules(message: Message) -> None:
    await message.answer(await services.rules_text())


@router.message(cmd("shop", "магазин"))
async def cmd_shop(message: Message, bot: Bot) -> None:
    if message.chat.type == "private":
        await _register(message)
        await send_catalog(message)
        return
    if not await ensure_started(bot, message, "shop"):
        return
    text, kb = await catalog_view()
    await bot.send_message(message.from_user.id, text, reply_markup=kb)
    me = await bot.me()
    await message.reply("📬 Магазин отправлен вам в личные сообщения.", reply_markup=open_bot_kb(me.username))


@router.message(cmd("suggest", "предложение", "идея", bare=False))
async def cmd_suggest(message: Message, bot: Bot) -> None:
    uid = message.from_user.id
    if message.chat.type != "private":
        if not await ensure_started(bot, message, "suggest"):
            return
        me = await bot.me()
        await message.reply("📬 Продолжите в личных сообщениях с ботом.", reply_markup=open_bot_kb(me.username))
    await _register(message)
    await start_suggestion(bot, uid)


@router.message(cmd("profile", "профиль", "me"))
async def cmd_profile(message: Message) -> None:
    await _register(message)
    reply = message.reply_to_message
    target = reply.from_user if reply and reply.from_user and not reply.from_user.is_bot else message.from_user
    if target is None:
        return
    if target.id != message.from_user.id:
        await repo.touch_user(target.id, target.username, target.full_name)
    own_pm = message.chat.type == "private"
    await message.answer(await services.profile_text(target.id, message.chat.id, own_pm=own_pm))


@router.message(cmd("fun", "развлечения", bare=False))
async def cmd_fun(message: Message) -> None:
    await message.answer(FUN_TEXT, reply_markup=fun_menu_kb())


FUN_TEXT = (
    "🎮 <b>Развлечения</b>\n" + LINE + "\n"
    "Нажмите кнопку или используйте команды. В группах доступно ещё больше: /дуэль, /кто, /пара, "
    "/топ, /реп, /поцеловать, /обнять, /ударить - см. «Помощь»."
)


@router.message(PRIVATE, F.text.in_(ALL_BUTTONS))
async def on_menu_button(message: Message, bot: Bot) -> None:
    await _register(message)
    uid = message.from_user.id
    await repo.clear_pending(uid)  # нажатие меню отменяет незавершённый ввод
    text = message.text
    if text == BTN_SHOP:
        await send_catalog(message)
    elif text == BTN_PROFILE:
        await message.answer(await services.profile_text(uid, own_pm=True))
    elif text == BTN_FUN:
        await message.answer(FUN_TEXT, reply_markup=fun_menu_kb())
    elif text == BTN_MOD:
        rows = []
        if await repo.is_admin(uid):
            rows.append([btn("⚙️ Админ-панель", Adm(a="home"))])
        await message.answer(MOD_HELP, reply_markup=markup(rows) if rows else None)
    elif text == BTN_SUGGEST:
        await start_suggestion(bot, uid)
    elif text == BTN_UNBAN:
        await start_unban(bot, uid)
    elif text == BTN_HELP:
        await message.answer(HELP)
    elif text == BTN_RULES:
        await message.answer(await services.rules_text())


@router.callback_query(Cancel.filter())
async def on_cancel(cq: CallbackQuery) -> None:
    await repo.clear_pending(cq.from_user.id)
    await edit_cb(cq, "✖️ Действие отменено.")
    await cq.answer()
