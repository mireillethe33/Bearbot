"""Команды модерации в группах."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, ChatPermissions, Message

from .. import perms, repo, services
from ..cmdfilter import cmd
from ..callbacks import Aban, ModPerm, ModSet
from ..constants import BOOL_SETTINGS, DEFAULT_PERMS, NUM_SETTINGS, PERMS, WARN_ACTIONS
from ..fmt import esc, fmt_duration, fmt_ts, mention, parse_duration
from ..keyboards import btn, markup, mod_settings_kb, perms_kb
from ..utils import edit_cb, tg_error_text

log = logging.getLogger(__name__)
router = Router()
router.message.filter(F.chat.type.in_({"group", "supergroup"}))

ANON_ADMIN_ID = 1087968824  # «GroupAnonymousBot»


@dataclass
class Target:
    uid: int
    name: str
    rest: str


def actor_id(message: Message) -> int:
    """0 - анонимный администратор (отправляет от имени группы)."""
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return 0
    return message.from_user.id if message.from_user else 0


async def has_right(bot: Bot, message: Message, perm: Optional[str]) -> bool:
    aid = actor_id(message)
    if aid == 0:
        return message.sender_chat is not None  # анонимный админ уже прошёл проверку Telegram
    if perm is None:
        return await perms.is_chat_admin(bot, message.chat.id, aid)
    return await perms.has_perm(bot, message.chat.id, aid, perm)


async def resolve_target(message: Message, args: str) -> Optional[Target]:
    reply = message.reply_to_message
    if reply and reply.from_user and reply.from_user.id != ANON_ADMIN_ID and not reply.sender_chat:
        u = reply.from_user
        await repo.touch_user(u.id, u.username, u.full_name)
        return Target(u.id, u.full_name, (args or "").strip())
    token, _, rest = (args or "").strip().partition(" ")
    if not token:
        return None
    uid: Optional[int] = None
    if token.startswith("@"):
        row = await repo.find_user_by_username(token)
        uid = row["user_id"] if row else None
    elif token.lstrip("-").isdigit():
        uid = int(token)
    if uid is None:
        return None
    row = await repo.get_user(uid)
    return Target(uid, (row["full_name"] if row and row["full_name"] else str(uid)), rest.strip())


async def guard(message: Message, command: CommandObject, bot: Bot, perm: Optional[str],
                protect_target: bool = True, usage: str = "") -> Optional[Target]:
    """Проверяет права, находит цель. При ошибке сама отвечает и возвращает None."""
    quiet = command.prefix == ""  # команда без «/»: посторонним не отвечаем
    if not await has_right(bot, message, perm):
        if not quiet:
            await message.reply("⛔ У вас нет прав на эту команду.")
        return None
    target = await resolve_target(message, command.args or "")
    if target is None:
        await message.reply(
            "Укажите пользователя: ответьте на его сообщение, либо напишите @ник или ID.\n" + usage
        )
        return None
    if protect_target:
        if target.uid == bot.id:
            await message.reply("Себя я наказывать не буду 🙂")
            return None
        if await perms.is_staff(bot, message.chat.id, target.uid):
            await message.reply("Нельзя применить это к администрации и модераторам.")
            return None
    return target


def reason_line(reason: str) -> str:
    return f"\nПричина: {esc(reason)}" if reason else ""


async def api_fail(message: Message, e: Exception) -> None:
    await message.reply(f"⚠️ Не получилось: {esc(tg_error_text(e))}")


# ───────────── основные наказания ─────────────

@router.message(cmd("ban", "бан"))
async def cmd_ban(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, "ban", usage="Пример: /бан @ник причина")
    if not t:
        return
    try:
        await bot.ban_chat_member(message.chat.id, t.uid)
    except TelegramAPIError as e:
        return await api_fail(message, e)
    perms.invalidate(message.chat.id, t.uid)
    await repo.add_log(message.chat.id, actor_id(message), "ban", t.uid, t.rest)
    await message.answer(f"🔨 {mention(t.uid, t.name)} заблокирован.{reason_line(t.rest)}")


@router.message(cmd("unban", "разбан"))
async def cmd_unban(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, "ban", protect_target=False, usage="Пример: /разбан @ник")
    if not t:
        return
    try:
        await bot.unban_chat_member(message.chat.id, t.uid, only_if_banned=True)
    except TelegramAPIError as e:
        return await api_fail(message, e)
    perms.invalidate(message.chat.id, t.uid)
    await repo.add_log(message.chat.id, actor_id(message), "unban", t.uid, t.rest)
    await message.answer(f"♻️ {mention(t.uid, t.name)} разблокирован.")


@router.message(cmd("kick", "кик"))
async def cmd_kick(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, "kick", usage="Пример: /кик @ник причина")
    if not t:
        return
    try:
        await bot.ban_chat_member(message.chat.id, t.uid)
        await bot.unban_chat_member(message.chat.id, t.uid, only_if_banned=True)
    except TelegramAPIError as e:
        return await api_fail(message, e)
    perms.invalidate(message.chat.id, t.uid)
    await repo.add_log(message.chat.id, actor_id(message), "kick", t.uid, t.rest)
    await message.answer(f"👢 {mention(t.uid, t.name)} исключён из группы.{reason_line(t.rest)}")


@router.message(cmd("mute", "мут"))
async def cmd_mute(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, "mute",
                    usage="Пример: /мут @ник 30м причина (время: 30м, 2ч, 1д, навсегда; по умолчанию 1 час)")
    if not t:
        return
    seconds, reason = 3600, t.rest
    if t.rest:
        first, _, tail = t.rest.partition(" ")
        parsed = parse_duration(first)
        if parsed is not None:
            seconds, reason = parsed, tail.strip()
    until = None if seconds == 0 else int(time.time()) + seconds
    try:
        await bot.restrict_chat_member(
            message.chat.id, t.uid, permissions=ChatPermissions(can_send_messages=False), until_date=until
        )
    except TelegramAPIError as e:
        return await api_fail(message, e)
    await repo.add_log(message.chat.id, actor_id(message), "mute", t.uid, f"{fmt_duration(seconds)}; {reason}")
    await message.answer(f"🔇 {mention(t.uid, t.name)} не может писать: {fmt_duration(seconds)}.{reason_line(reason)}")


async def _restore_permissions(bot: Bot, chat_id: int) -> ChatPermissions:
    try:
        chat = await bot.get_chat(chat_id)
        if chat.permissions:
            return chat.permissions.model_copy(update={"can_send_messages": True})
    except TelegramAPIError:
        pass
    return ChatPermissions(
        can_send_messages=True, can_send_audios=True, can_send_documents=True, can_send_photos=True,
        can_send_videos=True, can_send_video_notes=True, can_send_voice_notes=True,
        can_send_polls=True, can_send_other_messages=True, can_add_web_page_previews=True,
    )


@router.message(cmd("unmute", "размут"))
async def cmd_unmute(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, "mute", protect_target=False, usage="Пример: /размут @ник")
    if not t:
        return
    try:
        await bot.restrict_chat_member(
            message.chat.id, t.uid, permissions=await _restore_permissions(bot, message.chat.id)
        )
    except TelegramAPIError as e:
        return await api_fail(message, e)
    await repo.add_log(message.chat.id, actor_id(message), "unmute", t.uid, t.rest)
    await message.answer(f"🔊 {mention(t.uid, t.name)} снова может писать.")


# ───────────── предупреждения ─────────────

async def issue_warn(bot: Bot, chat_id: int, uid: int, name: str, by_id: int, reason: str) -> str:
    """Выдаёт предупреждение; при достижении лимита применяет наказание. Возвращает текст-отчёт."""
    s = await repo.get_chat_settings(chat_id)
    await repo.add_warn(chat_id, uid, by_id, reason)
    n = await repo.count_warns(chat_id, uid)
    await repo.add_log(chat_id, by_id, "warn", uid, f"{reason} ({n}/{s['max_warns']})")
    text = f"⚠️ {mention(uid, name)} получает предупреждение ({n}/{s['max_warns']}).{reason_line(reason)}"
    if n >= s["max_warns"]:
        action = s["warn_action"]
        try:
            if action == "ban":
                await bot.ban_chat_member(chat_id, uid)
            elif action == "kick":
                await bot.ban_chat_member(chat_id, uid)
                await bot.unban_chat_member(chat_id, uid, only_if_banned=True)
            else:
                action = "mute"
                await bot.restrict_chat_member(
                    chat_id, uid, permissions=ChatPermissions(can_send_messages=False),
                    until_date=int(time.time()) + s["warn_minutes"] * 60,
                )
            await repo.clear_warns(chat_id, uid)
            await repo.add_log(chat_id, by_id, action, uid, "лимит предупреждений")
            text += f"\n🚫 Лимит предупреждений достигнут - {WARN_ACTIONS[action]}."
        except TelegramAPIError as e:
            text += f"\n⚠️ Не удалось применить наказание: {esc(tg_error_text(e))}"
    return text


@router.message(cmd("warn", "варн"))
async def cmd_warn(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, "warn", usage="Пример: /варн @ник причина")
    if not t:
        return
    await message.answer(await issue_warn(bot, message.chat.id, t.uid, t.name, actor_id(message), t.rest))


@router.message(cmd("unwarn", "снятьварн", "анварн"))
async def cmd_unwarn(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, "warn", protect_target=False, usage="Пример: /снятьварн @ник")
    if not t:
        return
    if await repo.remove_last_warn(message.chat.id, t.uid):
        await repo.add_log(message.chat.id, actor_id(message), "unwarn", t.uid)
        n = await repo.count_warns(message.chat.id, t.uid)
        await message.answer(f"↩️ С {mention(t.uid, t.name)} снято последнее предупреждение (осталось {n}).")
    else:
        await message.reply("У пользователя нет предупреждений.")


@router.message(cmd("warns", "варны"))
async def cmd_warns(message: Message, command: CommandObject) -> None:
    t = await resolve_target(message, command.args or "")
    if t is None:
        u = message.from_user
        if not u:
            return
        t = Target(u.id, u.full_name, "")
    s = await repo.get_chat_settings(message.chat.id)
    rows = await repo.list_warns(message.chat.id, t.uid)
    n = await repo.count_warns(message.chat.id, t.uid)
    if not rows:
        await message.answer(f"✅ У {mention(t.uid, t.name)} нет предупреждений.")
        return
    lines = [f"⚠️ Предупреждения {mention(t.uid, t.name)}: {n}/{s['max_warns']}\n"]
    for w in rows:
        lines.append(f"• {fmt_ts(w['ts'])} - {esc(w['reason'] or 'без причины')} (от {esc(w['by_name'] or 'авто')})")
    await message.answer("\n".join(lines))


# ───────────── модераторы ─────────────

@router.message(cmd("mods", "модеры"))
async def cmd_mods(message: Message, bot: Bot) -> None:
    lines = ["🛡 <b>Модераторы</b>\n"]
    try:
        admins = await bot.get_chat_administrators(message.chat.id)
        humans = [a for a in admins if not a.user.is_bot]
        if humans:
            lines.append("<b>Администраторы чата:</b>")
            for a in humans:
                crown = "👑 " if getattr(a.status, "value", a.status) == "creator" else ""
                lines.append(f"• {crown}{mention(a.user.id, a.user.full_name)}")
    except TelegramAPIError:
        lines.append("Не удалось получить список администраторов чата.")
    mods = await repo.list_moderators(message.chat.id)
    lines.append("\n<b>Модераторы бота:</b>" if mods else "\nМодераторов бота нет. Назначить: /модер (ответом).")
    for m in mods:
        names = ", ".join(PERMS[p].split(" ", 1)[1] for p in m["perms"].split(",") if p in PERMS) or "нет прав"
        lines.append(f"• {mention(m['user_id'], m['full_name'])} - {names}")
    await message.answer("\n".join(lines))


@router.message(cmd("addmod", "модер"))
async def cmd_addmod(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, None, protect_target=False, usage="Пример: /модер @ник")
    if not t:
        return
    if t.uid == bot.id:
        await message.reply("Я и так на посту 🙂")
        return
    if await repo.add_moderator(message.chat.id, t.uid, actor_id(message)):
        await repo.add_log(message.chat.id, actor_id(message), "mod_add", t.uid)
        await message.answer(
            f"➕ {mention(t.uid, t.name)} назначен модератором. Права: {', '.join(DEFAULT_PERMS)}.\n"
            "Изменить права: /права (ответом на его сообщение)."
        )
    else:
        await message.reply("Этот пользователь уже модератор.")


@router.message(cmd("delmod", "унмодер"))
async def cmd_delmod(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, None, protect_target=False, usage="Пример: /унмодер @ник")
    if not t:
        return
    if await repo.remove_moderator(message.chat.id, t.uid):
        await repo.add_log(message.chat.id, actor_id(message), "mod_del", t.uid)
        await message.answer(f"➖ {mention(t.uid, t.name)} больше не модератор.")
    else:
        await message.reply("Этот пользователь не модератор бота.")


@router.message(cmd("perms", "права"))
async def cmd_perms(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, None, protect_target=False, usage="Пример: /права @ник")
    if not t:
        return
    current = await repo.get_moderator(message.chat.id, t.uid)
    if current is None:
        await message.reply("Сначала назначьте модератора: /модер.")
        return
    await message.answer(f"🔧 Права модератора {mention(t.uid, t.name)}:",
                         reply_markup=perms_kb(message.chat.id, t.uid, current))


@router.callback_query(ModPerm.filter())
async def cb_perm(cq: CallbackQuery, callback_data: ModPerm, bot: Bot) -> None:
    chat, uid, perm = callback_data.chat, callback_data.uid, callback_data.perm
    if not await perms.is_chat_admin(bot, chat, cq.from_user.id):
        await cq.answer("⛔ Только администраторы", show_alert=True)
        return
    current = await repo.get_moderator(chat, uid)
    if current is None or perm not in PERMS:
        await cq.answer("Модератор не найден", show_alert=True)
        return
    current.symmetric_difference_update({perm})
    await repo.set_mod_perms(chat, uid, current)
    await repo.add_log(chat, cq.from_user.id, "perms", uid, ",".join(sorted(current)) or "нет прав")
    await edit_cb(cq, getattr(cq.message, "html_text", None) or "🔧 Права модератора:", perms_kb(chat, uid, current))
    await cq.answer("Сохранено")


# ───────────── журнал и настройки ─────────────

@router.message(cmd("log", "журнал"))
async def cmd_log(message: Message, command: CommandObject, bot: Bot) -> None:
    if not await has_right(bot, message, None):
        if command.prefix != "":
            await message.reply("⛔ Журнал доступен администраторам.")
        return
    rows = await repo.get_logs(message.chat.id, 15)
    if not rows:
        await message.answer("📜 Журнал пуст.")
        return
    await message.answer("📜 <b>Последние действия</b>\n\n" + "\n".join(services.log_line(r) for r in rows))


@router.message(cmd("settings", "настройки"))
async def cmd_settings(message: Message, command: CommandObject, bot: Bot) -> None:
    if not await has_right(bot, message, None):
        if command.prefix != "":
            await message.reply("⛔ Настройки доступны администраторам.")
        return
    s = await repo.get_chat_settings(message.chat.id)
    await message.answer(services.settings_text(s, message.chat.id, message.chat.title or ""),
                         reply_markup=mod_settings_kb(message.chat.id, s))


@router.callback_query(ModSet.filter())
async def cb_modset(cq: CallbackQuery, callback_data: ModSet, bot: Bot) -> None:
    chat, key, d = callback_data.chat, callback_data.key, callback_data.d
    if chat == 0:
        allowed = await repo.is_admin(cq.from_user.id)
    else:
        allowed = await perms.is_chat_admin(bot, chat, cq.from_user.id)
    if not allowed:
        await cq.answer("⛔ Нет доступа", show_alert=True)
        return
    s = await repo.get_chat_settings(chat)
    if key in BOOL_SETTINGS:
        await repo.set_chat_setting(chat, key, 0 if s[key] else 1)
    elif key == "warn_action":
        order = list(WARN_ACTIONS)
        await repo.set_chat_setting(chat, key, order[(order.index(s[key]) + 1) % len(order)])
    elif key in NUM_SETTINGS:
        if d == 0:
            await cq.answer("Меняйте кнопками ➖ / ➕")
            return
        _label, mn, mx, step = NUM_SETTINGS[key]
        new = min(max(s[key] + d * step, mn), mx)
        if new == s[key]:
            await cq.answer("Достигнут предел")
            return
        await repo.set_chat_setting(chat, key, new)
    else:
        await cq.answer("Неизвестная настройка", show_alert=True)
        return
    await repo.add_log(chat, cq.from_user.id, "settings", None, key)
    s = await repo.get_chat_settings(chat)
    title = (cq.message.chat.title or "") if cq.message and chat != 0 else ""
    await edit_cb(cq, services.settings_text(s, chat, title), mod_settings_kb(chat, s))
    await cq.answer("Сохранено")


# ───────────── созыв участников ─────────────

_callall_cd: dict = {}


@router.message(cmd("callall", "созвать", "созыв", "все", "all", no_bare=("все", "all")))
async def cmd_callall(message: Message, command: CommandObject, bot: Bot) -> None:
    chat_id, aid = message.chat.id, actor_id(message)
    if aid != 0 and not await perms.is_staff(bot, chat_id, aid):
        if command.prefix != "":
            await message.reply("⛔ Созывать участников могут администраторы и модераторы.")
        return
    now = time.monotonic()
    last = _callall_cd.get(chat_id)
    if last is not None and now - last < 300:
        await message.reply(f"⏳ Созыв уже был недавно. Подождите {int(300 - (now - last)) // 60 + 1} мин.")
        return
    users = [u for u in await repo.recent_chat_users(chat_id, 200) if u["user_id"] != bot.id]
    if not users:
        await message.reply("Пока не знаю участников этого чата: бот видит только тех, кто писал при нём.")
        return
    _callall_cd[chat_id] = now
    note = f"\n{esc(command.args)}" if command.args else ""
    await message.answer(f"📢 <b>Созыв!</b>{note}\nПризываю участников: {len(users)}")
    for i in range(0, len(users), 5):
        chunk = users[i:i + 5]
        try:
            await message.answer(" ".join(mention(u["user_id"], u["full_name"] or "участник") for u in chunk))
        except TelegramAPIError as e:
            await api_fail(message, e)
            break
        await asyncio.sleep(1.2)  # не упираемся в лимиты Telegram
    await repo.add_log(chat_id, aid, "callall", None, f"{len(users)} уч.")


# ───────────── /абан: снять с админки и забанить ─────────────

async def _can_aban(bot: Bot, chat_id: int, user_id: int) -> bool:
    """Только владелец чата и главные админы бота."""
    if await repo.is_admin(user_id):
        return True
    return await perms.tg_status(bot, chat_id, user_id) == "creator"


@router.message(cmd("aban", "абан", bare=False))
async def cmd_aban(message: Message, command: CommandObject, bot: Bot) -> None:
    aid = actor_id(message)
    essage, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, "warn", protect_target=False, usage="Пример: /снятьварн @ник")
    if not t:
        return
    if await repo.remove_last_warn(message.chat.id, t.uid):
        await repo.add_log(message.chat.id, actor_id(message), "unwarn", t.uid)
        n = await repo.count_warns(message.chat.id, t.uid)
        await message.answer(f"↩️ С {mention(t.uid, t.name)} снято последнее предупреждение (осталось {n}).")
    else:
        await message.reply("У пользователя нет предупреждений.")


@router.message(cmd("warns", "варны"))
async def cmd_warns(message: Message, command: CommandObject) -> None:
    t = await resolve_target(message, command.args or "")
    if t is None:
        u = message.from_user
        if not u:
            return
        t = Target(u.id, u.full_name, "")
    s = await repo.get_chat_settings(message.chat.id)
    rows = await repo.list_warns(message.chat.id, t.uid)
    n = await repo.count_warns(message.chat.id, t.uid)
    if not rows:
        await message.answer(f"✅ У {mention(t.uid, t.name)} нет предупреждений.")
        return
    lines = [f"⚠️ Предупреждения {mention(t.uid, t.name)}: {n}/{s['max_warns']}\n"]
    for w in rows:
        lines.append(f"• {fmt_ts(w['ts'])} - {esc(w['reason'] or 'без причины')} (от {esc(w['by_name'] or 'авто')})")
    await message.answer("\n".join(lines))


# ───────────── модераторы ─────────────

@router.message(cmd("mods", "модеры"))
async def cmd_mods(message: Message, bot: Bot) -> None:
    lines = ["🛡 <b>Модераторы</b>\n"]
    try:
        admins = await bot.get_chat_administrators(message.chat.id)
        humans = [a for a in admins if not a.user.is_bot]
        if humans:
            lines.append("<b>Администраторы чата:</b>")
            for a in humans:
                crown = "👑 " if getattr(a.status, "value", a.status) == "creator" else ""
                lines.append(f"• {crown}{mention(a.user.id, a.user.full_name)}")
    except TelegramAPIError:
        lines.append("Не удалось получить список администраторов чата.")
    mods = await repo.list_moderators(message.chat.id)
    lines.append("\n<b>Модераторы бота:</b>" if mods else "\nМодераторов бота нет. Назначить: /модер (ответом).")
    for m in mods:
        names = ", ".join(PERMS[p].split(" ", 1)[1] for p in m["perms"].split(",") if p in PERMS) or "нет прав"
        lines.append(f"• {mention(m['user_id'], m['full_name'])} - {names}")
    await message.answer("\n".join(lines))


@router.message(cmd("addmod", "модер"))
async def cmd_addmod(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, None, protect_target=False, usage="Пример: /модер @ник")
    if not t:
        return
    if t.uid == bot.id:
        await message.reply("Я и так на посту 🙂")
        return
    if await repo.add_moderator(message.chat.id, t.uid, actor_id(message)):
        await repo.add_log(message.chat.id, actor_id(message), "mod_add", t.uid)
        await message.answer(
            f"➕ {mention(t.uid, t.name)} назначен модератором. Права: {', '.join(DEFAULT_PERMS)}.\n"
            "Изменить права: /права (ответом на его сообщение)."
        )
    else:
        await message.reply("Этот пользователь уже модератор.")


@router.message(cmd("delmod", "унмодер"))
async def cmd_delmod(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, None, protect_target=False, usage="Пример: /унмодер @ник")
    if not t:
        return
    if await repo.remove_moderator(message.chat.id, t.uid):
        await repo.add_log(message.chat.id, actor_id(message), "mod_del", t.uid)
        await message.answer(f"➖ {mention(t.uid, t.name)} больше не модератор.")
    else:
        await message.reply("Этот пользователь не модератор бота.")


@router.message(cmd("perms", "права"))
async def cmd_perms(message: Message, command: CommandObject, bot: Bot) -> None:
    t = await guard(message, command, bot, None, protect_target=False, usage="Пример: /права @ник")
    if not t:
        return
    current = await repo.get_moderator(message.chat.id, t.uid)
    if current is None:
        await message.reply("Сначала назначьте модератора: /модер.")
        return
    await message.answer(f"🔧 Права модератора {mention(t.uid, t.name)}:",
                         reply_markup=perms_kb(message.chat.id, t.uid, current))


@router.callback_query(ModPerm.filter())
async def cb_perm(cq: CallbackQuery, callback_data: ModPerm, bot: Bot) -> None:
    chat, uid, perm = callback_data.chat, callback_data.uid, callback_data.perm
    if not await perms.is_chat_admin(bot, chat, cq.from_user.id):
        await cq.answer("⛔ Только администраторы", show_alert=True)
        return
    current = await repo.get_moderator(chat, uid)
    if current is None or perm not in PERMS:
        await cq.answer("Модератор не найден", show_alert=True)
        return
    current.symmetric_difference_update({perm})
    await repo.set_mod_perms(chat, uid, current)
    await repo.add_log(chat, cq.from_user.id, "perms", uid, ",".join(sorted(current)) or "нет прав")
    await edit_cb(cq, getattr(cq.message, "html_text", None) or "🔧 Права модератора:", perms_kb(chat, uid, current))
    await cq.answer("Сохранено")


# ───────────── журнал и настройки ─────────────

@router.message(cmd("log", "журнал"))
async def cmd_log(message: Message, command: CommandObject, bot: Bot) -> None:
    if not await has_right(bot, message, None):
        if command.prefix != "":
            await message.reply("⛔ Журнал доступен администраторам.")
        return
    rows = await repo.get_logs(message.chat.id, 15)
    if not rows:
        await message.answer("📜 Журнал пуст.")
        return
    await message.answer("📜 <b>Последние действия</b>\n\n" + "\n".join(services.log_line(r) for r in rows))


@router.message(cmd("settings", "настройки"))
async def cmd_settings(message: Message, command: CommandObject, bot: Bot) -> None:
    if not await has_right(bot, message, None):
        if command.prefix != "":
            await message.reply("⛔ Настройки доступны администраторам.")
        return
    s = await repo.get_chat_settings(message.chat.id)
    await message.answer(services.settings_text(s, message.chat.id, message.chat.title or ""),
                         reply_markup=mod_settings_kb(message.chat.id, s))


@router.callback_query(ModSet.filter())
async def cb_modset(cq: CallbackQuery, callback_data: ModSet, bot: Bot) -> None:
    chat, key, d = callback_data.chat, callback_data.key, callback_data.d
    if chat == 0:
        allowed = await repo.is_admin(cq.from_user.id)
    else:
        allowed = await perms.is_chat_admin(bot, chat, cq.from_user.id)
    if not allowed:
        await cq.answer("⛔ Нет доступа", show_alert=True)
        return
    s = await repo.get_chat_settings(chat)
    if key in BOOL_SETTINGS:
        await repo.set_chat_setting(chat, key, 0 if s[key] else 1)
    elif key == "warn_action":
        order = list(WARN_ACTIONS)
        await repo.set_chat_setting(chat, key, order[(order.index(s[key]) + 1) % len(order)])
    elif key in NUM_SETTINGS:
        if d == 0:
            await cq.answer("Меняйте кнопками ➖ / ➕")
            return
        _label, mn, mx, step = NUM_SETTINGS[key]
        new = min(max(s[key] + d * step, mn), mx)
        if new == s[key]:
            await cq.answer("Достигнут предел")
            return
        await repo.set_chat_setting(chat, key, new)
    else:
        await cq.answer("Неизвестная настройка", show_alert=True)
        return
    await repo.add_log(chat, cq.from_user.id, "settings", None, key)
    s = await repo.get_chat_settings(chat)
    title = (cq.message.chat.title or "") if cq.message and chat != 0 else ""
    await edit_cb(cq, services.settings_text(s, chat, title), mod_settings_kb(chat, s))
    await cq.answer("Сохранено")


# ───────────── созыв участников ─────────────

_callall_cd: dict = {}


@router.message(cmd("callall", "созвать", "созыв", "все", "all", no_bare=("все", "all")))
async def cmd_callall(message: Message, command: CommandObject, bot: Bot) -> None:
    chat_id, aid = message.chat.id, actor_id(message)
    if aid != 0 and not await perms.is_staff(bot, chat_id, aid):
        if command.prefix != "":
            await message.reply("⛔ Созывать участников могут администраторы и модераторы.")
        return
    now = time.monotonic()
    last = _callall_cd.get(chat_id)
    if last is not None and now - last < 300:
        await message.reply(f"⏳ Созыв уже был недавно. Подождите {int(300 - (now - last)) // 60 + 1} мин.")
        return
    users = [u for u in await repo.recent_chat_users(chat_id, 200) if u["user_id"] != bot.id]
    if not users:
        await message.reply("Пока не знаю участников этого чата: бот видит только тех, кто писал при нём.")
        return
    _callall_cd[chat_id] = now
    note = f"\n{esc(command.args)}" if command.args else ""
    await message.answer(f"📢 <b>Созыв!</b>{note}\nПризываю участников: {len(users)}")
    for i in range(0, len(users), 5):
        chunk = users[i:i + 5]
        try:
            await message.answer(" ".join(mention(u["user_id"], u["full_name"] or "участник") for u in chunk))
        except TelegramAPIError as e:
            await api_fail(message, e)
            break
        await asyncio.sleep(1.2)  # не упираемся в лимиты Telegram
    await repo.add_log(chat_id, aid, "callall", None, f"{len(users)} уч.")
