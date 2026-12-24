"""Предложения по улучшению проекта и заявки на разбан."""
from __future__ import annotations

import logging
import math
from typing import Optional

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message

from .. import perms, repo, services
from ..callbacks import Adm, Req
from ..constants import MAX_NEW_SUGGESTIONS, SUGG_STATUS, SUGG_TRANSITIONS, UNBAN_STATUS
from ..fmt import esc, fmt_ts, mention, short
from ..keyboards import btn, cancel_kb, markup
from ..texts import LINE
from ..utils import edit_cb, tg_error_text

log = logging.getLogger(__name__)
router = Router()
PAGE = 8
SUGG_ICON = {"new": "🆕", "accepted": "✅", "done": "🏁", "rejected": "❌"}
UNBAN_ICON = {"waiting": "⏳", "approved": "✅", "rejected": "❌"}


# ───────────── карточки ─────────────

def sugg_text(s: dict, header: Optional[str] = None) -> str:
    who = mention(s["user_id"], s["name"])
    if s.get("username"):
        who += f" (@{esc(s['username'])})"
    return (
        f"{header or '💡 <b>Предложение</b>'} <b>№{s['id']}</b>\n\n"
        f"{esc(s['text'])}\n\n"
        f"От: {who}\n"
        f"Создано: {fmt_ts(s['created_at'])}\n"
        f"Статус: <b>{SUGG_STATUS.get(s['status'], s['status'])}</b>"
    )


def sugg_kb(s: dict, back: bool = False):
    rows, sid, b = [], s["id"], int(back)
    if s["status"] == "new":
        rows.append([btn("✅ В работу", Req(a="s_acc", id=sid, b=b)), btn("❌ Отклонить", Req(a="s_rej", id=sid, b=b))])
    elif s["status"] == "accepted":
        rows.append([btn("🏁 Реализовано", Req(a="s_done", id=sid, b=b)), btn("❌ Отклонить", Req(a="s_rej", id=sid, b=b))])
    if back:
        rows.append([btn("◀️ К списку", Adm(a="sugg"))])
    return markup(rows) if rows else None


def unban_text(r: dict, header: Optional[str] = None) -> str:
    who = mention(r["user_id"], r["name"])
    if r.get("username"):
        who += f" (@{esc(r['username'])})"
    return (
        f"{header or '🔓 <b>Заявка на разбан</b>'} <b>№{r['id']}</b>\n\n"
        f"Чат: {esc(r['chat_title'])}\n"
        f"Пользователь: {who} · ID <code>{r['user_id']}</code>\n"
        f"Причина/объяснение: {esc(r['reason'])}\n"
        f"Создана: {fmt_ts(r['created_at'])}\n"
        f"Статус: <b>{UNBAN_STATUS.get(r['status'], r['status'])}</b>"
    )


def unban_kb(r: dict, back: bool = False):
    rows, rid, b = [], r["id"], int(back)
    if r["status"] == "waiting":
        rows.append([btn("✅ Разбанить", Req(a="u_ok", id=rid, b=b)), btn("❌ Отклонить", Req(a="u_no", id=rid, b=b))])
    if back:
        rows.append([btn("◀️ К списку", Adm(a="unbans"))])
    return markup(rows) if rows else None


# ───────────── списки для админ-панели ─────────────

def _pager(a: str, page: int, pages: int):
    if pages <= 1:
        return None
    return [
        btn("◀️", Adm(a=a, id=max(page - 1, 0))),
        btn(f"{page + 1}/{pages}", Adm(a="noop")),
        btn("▶️", Adm(a=a, id=min(page + 1, pages - 1))),
    ]


async def sugg_list_view(page: int):
    total = await repo.count_suggestions()
    pages = max(1, math.ceil(total / PAGE))
    page = min(max(page, 0), pages - 1)
    items = await repo.list_suggestions(PAGE, page * PAGE)
    new = await repo.count_suggestions("new")
    text = f"💡 <b>Предложения</b>\nВсего: {total}, новых: {new}" + ("" if items else "\n\nПока пусто.")
    rows = [[btn(f"{SUGG_ICON[s['status']]} №{s['id']} · {short(s['text'], 30)}", Req(a="s_open", id=s["id"], b=1))]
            for s in items]
    pager = _pager("sugg", page, pages)
    if pager:
        rows.append(pager)
    rows.append([btn("◀️ В панель", Adm(a="home"))])
    return text, markup(rows)


async def unban_list_view(page: int):
    total = await repo.count_unban_requests()
    pages = max(1, math.ceil(total / PAGE))
    page = min(max(page, 0), pages - 1)
    items = await repo.list_unban_requests(PAGE, page * PAGE)
    waiting = await repo.count_unban_requests("waiting")
    text = f"🔓 <b>Заявки на разбан</b>\nВсего: {total}, ожидают: {waiting}" + ("" if items else "\n\nПока пусто.")
    rows = [[btn(f"{UNBAN_ICON[r['status']]} №{r['id']} · {short(r['name'] or r['user_id'], 18)} · {short(r['chat_title'], 14)}",
                 Req(a="u_open", id=r["id"], b=1))] for r in items]
    pager = _pager("unbans", page, pages)
    if pager:
        rows.append(pager)
    rows.append([btn("◀️ В панель", Adm(a="home"))])
    return text, markup(rows)


# ───────────── запуск сценариев пользователем ─────────────

async def start_suggestion(bot: Bot, uid: int) -> None:
    """Пишет человеку в личные сообщения (работает и из группы, если он нажимал «Старт»)."""
    if await repo.count_suggestions("new", uid) >= MAX_NEW_SUGGESTIONS:
        await bot.send_message(uid, f"У вас уже {MAX_NEW_SUGGESTIONS} предложения на рассмотрении. "
                                    "Дождитесь ответа администрации.")
        return
    await repo.set_pending(uid, "suggestion")
    await bot.send_message(uid,
        "💡 <b>Предложение по улучшению проекта</b>\n" + LINE + "\n"
        "Опишите идею одним сообщением (от 10 до 1000 символов): что улучшить и чем это поможет.",
        reply_markup=cancel_kb(),
    )


async def start_unban(bot: Bot, uid: int) -> None:
    chats = await repo.list_known_chats()
    if not chats:
        await bot.send_message(uid, "Бот пока не знает ни одного чата. Заявку на разбан подать нельзя.")
        return
    rows = [[btn(short(c["title"] or str(c["chat_id"]), 40), Req(a="uchat", id=c["chat_id"]))] for c in chats[:30]]
    rows.append([btn("✖️ Отмена", Req(a="cancel"))])
    await bot.send_message(
        uid,
        "🔓 <b>Заявка на разбан</b>\n"+LINE+"\nВыберите чат, в котором вас заблокировали:",
        reply_markup=markup(rows),
    )


async def submit_suggestion(bot: Bot, user, text: str) -> str:
    sid = await repo.add_suggestion(user.id, user.full_name, user.username, text)
    s = await repo.get_suggestion(sid)
    await repo.add_log(0, user.id, "suggestion", None, f"№{sid}")
    sent = await services.notify_admins(bot, sugg_text(s, "💡 <b>Новое предложение</b>"), sugg_kb(s))
    if not sent:
        log.error("Предложение №%s сохранено, но ни один админ не получил уведомление", sid)
    return f"✅ Спасибо! Предложение №{sid} отправлено администрации. Вы получите уведомление о решении."


async def _unban_recipients(chat_id: int) -> list:
    ids = set(await repo.all_admin_ids())
    for m in await repo.list_moderators(chat_id):
        if "ban" in m["perms"].split(","):
            ids.add(m["user_id"])
    return sorted(ids)


async def submit_unban(bot: Bot, user, chat_id: int, reason: str) -> str:
    if await repo.has_open_unban(user.id, chat_id):
        return "⏳ Ваша заявка по этому чату уже на рассмотрении."
    title = await repo.get_chat_title(chat_id)
    rid = await repo.add_unban_request(user.id, user.full_name, user.username, chat_id, title, reason)
    r = await repo.get_unban_request(rid)
    await repo.add_log(chat_id, user.id, "unban_req", user.id, f"№{rid}")
    sent = 0
    for aid in await _unban_recipients(chat_id):
        try:
            await bot.send_message(aid, unban_text(r, "🔓 <b>Новая заявка на разбан</b>"), reply_markup=unban_kb(r))
            sent += 1
        except TelegramAPIError as e:
            log.warning("Не удалось уведомить %s: %s", aid, e)
    if not sent:
        log.error("Заявка на разбан №%s сохранена, но никто не получил уведомление", rid)
    return f"✅ Заявка №{rid} отправлена. Вы получите уведомление о решении."


# ───────────── кнопки ─────────────

async def _notify_user(bot: Bot, user_id: int, text: str) -> bool:
    try:
        await bot.send_message(user_id, text)
        return True
    except TelegramAPIError as e:
        log.warning("Не удалось уведомить пользователя %s: %s", user_id, e)
        return False


@router.callback_query(Req.filter())
async def on_req(cq: CallbackQuery, callback_data: Req, bot: Bot) -> None:
    a, i, back = callback_data.a, callback_data.id, bool(callback_data.b)
    uid = cq.from_user.id

    # ── выбор чата для заявки на разбан (обычный пользователь) ──
    if a == "cancel":
        await repo.clear_pending(uid)
        await edit_cb(cq, "✖️ Действие отменено.")
        await cq.answer()
        return
    if a == "uchat":
        known = {c["chat_id"] for c in await repo.list_known_chats()}
        if i not in known:
            await cq.answer("Чат не найден", show_alert=True)
            return
        try:
            member = await bot.get_chat_member(i, uid)
            status = str(getattr(member.status, "value", member.status))
        except TelegramAPIError:
            status = "unknown"
        if status not in ("kicked", "unknown"):
            await cq.answer("Вы не заблокированы в этом чате. Если вы ограничены (мут), обратитесь к администрации.",
                            show_alert=True)
            return
        if await repo.has_open_unban(uid, i):
            await cq.answer("Ваша заявка по этому чату уже на рассмотрении", show_alert=True)
            return
        await repo.set_pending(uid, "unban_reason", {"chat": i})
        await cq.answer()
        await edit_cb(cq, f"Чат: <b>{esc(await repo.get_chat_title(i))}</b>")
        await bot.send_message(uid, "Напишите одним сообщением, почему вас стоит разбанить (от 5 до 500 символов).",
                               reply_markup=cancel_kb())
        return

    # ── предложения (только админы бота) ──
    if a in ("s_open", "s_acc", "s_rej", "s_done"):
        if not await repo.is_admin(uid):
            await cq.answer("⛔ Нет доступа", show_alert=True)
            return
        s = await repo.get_suggestion(i)
        if not s:
            await cq.answer("Предложение не найдено", show_alert=True)
            return
        toast, alert = None, False
        if a != "s_open":
            new = {"s_acc": "accepted", "s_rej": "rejected", "s_done": "done"}[a]
            if await repo.set_suggestion_status(i, new, SUGG_TRANSITIONS[new], uid):
                await repo.add_log(0, uid, "sugg_status", s["user_id"], f"№{i} -> {SUGG_STATUS[new]}")
                msgs = {"accepted": "принято в работу. Спасибо за идею!", "done": "реализовано. Спасибо!",
                        "rejected": "отклонено. Спасибо, что поделились идеей."}
                delivered = await _notify_user(bot, s["user_id"], f"💡 Ваше предложение №{i} {msgs[new]}")
                toast = "Готово" if delivered else "Статус изменён, но автор не получил уведомление"
                alert = not delivered
            else:
                toast, alert = "Уже обработано другим администратором", True
            s = await repo.get_suggestion(i)
        await edit_cb(cq, sugg_text(s), sugg_kb(s, back))
        await cq.answer(toast, show_alert=alert)
        return

    # ── заявки на разбан (админы бота или модераторы с правом «бан») ──
    if a in ("u_open", "u_ok", "u_no"):
        r = await repo.get_unban_request(i)
        if not r:
            await cq.answer("Заявка не найдена", show_alert=True)
            return
        if not await perms.has_perm(bot, r["chat_id"], uid, "ban"):
            await cq.answer("⛔ Нет прав на разбан в этом чате", show_alert=True)
            return
        toast, alert = None, False
        if a == "u_no":
            if await repo.set_unban_status(i, "rejected", ("waiting",), uid):
                await repo.add_log(r["chat_id"], uid, "unban_no", r["user_id"], f"№{i}")
                await _notify_user(bot, r["user_id"], f"❌ Заявка на разбан №{i} (чат «{r['chat_title']}») отклонена.")
                toast = "Заявка отклонена"
            else:
                toast, alert = "Уже обработано", True
        elif a == "u_ok":
            if await repo.set_unban_status(i, "approved", ("waiting",), uid):
                try:
                    await bot.unban_chat_member(r["chat_id"], r["user_id"], only_if_banned=True)
                except TelegramAPIError as e:
                    await repo.set_unban_status(i, "waiting", ("approved",), uid)  # откат: можно нажать ещё раз
                    toast, alert = f"Не удалось разбанить: {tg_error_text(e)}", True
                else:
                    perms.invalidate(r["chat_id"], r["user_id"])
                    await repo.add_log(r["chat_id"], uid, "unban_ok", r["user_id"], f"№{i}")
                    await _notify_user(
                        bot, r["user_id"],
                        f"✅ Заявка на разбан №{i} одобрена. Вы разблокированы в чате «{r['chat_title']}». "
                        "Вернуться можно по ссылке-приглашению от администрации.")
                    toast = "Пользователь разбанен"
            else:
                toast, alert = "Уже обработано", True
        r = await repo.get_unban_request(i)
        await edit_cb(cq, unban_text(r), unban_kb(r, back))
        await cq.answer(toast, show_alert=alert)
        return

    await cq.answer("Неизвестная кнопка", show_alert=True)
