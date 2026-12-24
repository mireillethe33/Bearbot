"""Развлечения: игры, предсказания, репутация, рейтинг, игровые действия."""
from __future__ import annotations

import random
import time

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from .. import repo
from ..cmdfilter import cmd
from ..callbacks import Fun
from ..fmt import esc, mention, today_key
from ..texts import BALL, DUEL, EVENTS, HELP, HIT, HUG, JOKES, KISS, PREDICTIONS

router = Router()
GROUP = F.chat.type.in_({"group", "supergroup"})
_duel_cd: dict = {}


# ───────────── генераторы текстов ─────────────

def roll_dice() -> str:
    return f"🎲 Выпало: <b>{random.randint(1, 6)}</b>"


def flip_coin() -> str:
    return f"🪙 {random.choice(['Орёл', 'Решка'])}"


def random_number(a: int = 1, b: int = 100) -> str:
    if a > b:
        a, b = b, a
    return f"🔢 Число от {a} до {b}: <b>{random.randint(a, b)}</b>"


def ball_answer() -> str:
    return f"🎱 {random.choice(BALL)}"


def prediction() -> str:
    return f"🔮 {random.choice(PREDICTIONS)}"


def joke() -> str:
    return f"😂 {random.choice(JOKES)}"


def event_for(name_html: str) -> str:
    return random.choice(EVENTS).format(name=name_html)


# ───────────── команды (работают везде) ─────────────

@router.message(cmd("dice", "roll", "кубик"))
async def cmd_dice(message: Message) -> None:
    await message.answer(roll_dice())


@router.message(cmd("coin", "монетка", "монета"))
async def cmd_coin(message: Message) -> None:
    await message.answer(flip_coin())


@router.message(cmd("random", "rnd", "рандом"))
async def cmd_random(message: Message, command: CommandObject) -> None:
    parts = (command.args or "").replace(",", " ").split()
    try:
        nums = [int(p) for p in parts[:2]]
    except ValueError:
        await message.reply("Нужны целые числа. Пример: /рандом 1 1000")
        return
    limit = 10 ** 15
    if any(abs(n) > limit for n in nums):
        await message.reply("Слишком большие числа.")
        return
    if len(nums) == 1:
        nums = [1, nums[0]] if nums[0] >= 1 else [nums[0], 1]
    await message.answer(random_number(*nums) if nums else random_number())


@router.message(cmd("ball", "8ball", "шар", bare=False))
async def cmd_ball(message: Message, command: CommandObject) -> None:
    if not (command.args or "").strip():
        await message.reply("Задайте вопрос после команды. Пример: /шар Сегодня повезёт?")
        return
    await message.reply(ball_answer())


@router.message(cmd("predict", "предсказание", "предсказать"))
async def cmd_predict(message: Message) -> None:
    await message.reply(prediction())


@router.message(cmd("joke", "шутка", "анекдот", bare=False))
async def cmd_joke(message: Message) -> None:
    await message.answer(joke())


@router.message(cmd("event", "событие", bare=False))
async def cmd_event(message: Message) -> None:
    u = message.from_user
    await message.answer(event_for(mention(u.id, u.full_name)))


@router.message(cmd("rate", "оцени", bare=False))
async def cmd_rate(message: Message, command: CommandObject) -> None:
    what = (command.args or "").strip()
    if not what:
        await message.reply("Что оценить? Пример: /оцени мой план на вечер")
        return
    await message.reply(f"Оцениваю «{esc(what[:100])}» на <b>{random.randint(0, 100)}%</b> 🎯")


# ───────────── групповые игры ─────────────

@router.message(cmd("who", "кто", bare=False), GROUP)
async def cmd_who(message: Message, command: CommandObject) -> None:
    what = (command.args or "").strip()
    if not what:
        await message.reply("Пример: /кто сегодня самый везучий")
        return
    users = await repo.random_chat_users(message.chat.id, 1)
    if not users:
        await message.reply("Пока не знаю участников этого чата - пусть немного пообщаются.")
        return
    u = users[0]
    await message.answer(f"🧐 Кто {esc(what[:100])}? Думаю, это - {mention(u['user_id'], u['full_name'])}!")


@router.message(cmd("pair", "пара", bare=False), GROUP)
async def cmd_pair(message: Message) -> None:
    key = f"pair:{message.chat.id}:{today_key()}"
    saved = await repo.get_setting(key)
    if saved:
        ids = [int(x) for x in saved.split(",")]
    else:
        users = await repo.random_chat_users(message.chat.id, 2)
        if len(users) < 2:
            await message.reply("Для пары нужно хотя бы два активных участника.")
            return
        ids = [u["user_id"] for u in users]
        await repo.set_setting(key, ",".join(map(str, ids)))
    names = []
    for uid in ids:
        row = await repo.get_user(uid)
        names.append(mention(uid, row["full_name"] if row else None))
    await message.answer(f"💞 Пара дня: {names[0]} + {names[1]}")


@router.message(cmd("duel", "дуэль"), GROUP)
async def cmd_duel(message: Message) -> None:
    reply = message.reply_to_message
    me = message.from_user
    if not reply or not reply.from_user or reply.from_user.is_bot or reply.from_user.id == me.id:
        await message.reply("Вызовите на дуэль другого участника: ответьте командой /дуэль на его сообщение.")
        return
    now = time.monotonic()
    last = _duel_cd.get(me.id)
    if last is not None and now - last < 20:
        await message.reply("⏳ Дайте оружию остыть - подождите немного.")
        return
    _duel_cd[me.id] = now
    if len(_duel_cd) > 5000:
        _duel_cd.clear()
    foe = reply.from_user
    await repo.touch_user(me.id, me.username, me.full_name)
    await repo.touch_user(foe.id, foe.username, foe.full_name)
    winner, loser = (me, foe) if random.random() < 0.5 else (foe, me)
    await repo.add_duel(winner.id, loser.id)
    await message.answer(random.choice(DUEL).format(
        w=mention(winner.id, winner.full_name), l=mention(loser.id, loser.full_name)))


@router.message(cmd("top", "топ", "актив"), GROUP)
async def cmd_top(message: Message) -> None:
    rows = await repo.top_chat(message.chat.id, 10)
    if not rows:
        await message.answer("Пока нет данных об активности.")
        return
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>Рейтинг активности</b>\n"]
    for i, r in enumerate(rows):
        lines.append(f"{medals[i] if i < 3 else f'{i + 1}.'} {esc(r['full_name'] or r['user_id'])} - {r['messages']}")
    await message.answer("\n".join(lines))


@router.message(cmd("toprep", "топреп"), GROUP)
async def cmd_toprep(message: Message) -> None:
    rows = await repo.top_reputation(message.chat.id, 10)
    if not rows:
        await message.answer("Пока ни у кого нет репутации. Ставьте «+реп» ответом на сообщение!")
        return
    lines = ["⭐ <b>Рейтинг репутации</b>\n"]
    for i, r in enumerate(rows, start=1):
        lines.append(f"{i}. {esc(r['full_name'] or r['user_id'])} - {r['reputation']:+d}")
    await message.answer("\n".join(lines))


# ───────────── репутация ─────────────

async def _change_rep(message: Message, delta: int) -> None:
    reply = message.reply_to_message
    me = message.from_user
    if not reply or not reply.from_user or reply.from_user.is_bot:
        await message.reply("Ответьте на сообщение участника, чтобы изменить его репутацию.")
        return
    target = reply.from_user
    if target.id == me.id:
        await message.reply("Свою репутацию менять нельзя 🙂")
        return
    await repo.touch_user(target.id, target.username, target.full_name)
    ok, value = await repo.change_rep(me.id, target.id, delta)
    if not ok:
        await message.reply(f"⏳ Менять репутацию этому участнику можно раз в час. Подождите {max(value // 60, 1)} мин.")
        return
    sign = "повысил(а)" if delta > 0 else "понизил(а)"
    await message.answer(f"{'⭐' if delta > 0 else '👎'} {mention(me.id, me.full_name)} {sign} репутацию "
                         f"{mention(target.id, target.full_name)}. Теперь: <b>{value}</b>")


@router.message(cmd("plus", "плюс", bare=False), GROUP)
async def cmd_plus(message: Message) -> None:
    await _change_rep(message, 1)


@router.message(cmd("minus", "минус", bare=False), GROUP)
async def cmd_minus(message: Message) -> None:
    await _change_rep(message, -1)


@router.message(F.text.lower().in_({"+реп", "+rep"}), GROUP)
async def txt_plus(message: Message) -> None:
    if message.reply_to_message:
        await _change_rep(message, 1)


@router.message(F.text.lower().in_({"-реп", "-rep"}), GROUP)
async def txt_minus(message: Message) -> None:
    if message.reply_to_message:
        await _change_rep(message, -1)


@router.message(cmd("rep", "реп", "репутация", bare=False))
async def cmd_rep(message: Message) -> None:
    reply = message.reply_to_message
    u = reply.from_user if reply and reply.from_user and not reply.from_user.is_bot else message.from_user
    await repo.touch_user(u.id, u.username, u.full_name)
    row = await repo.get_user(u.id)
    await message.answer(f"⭐ Репутация {mention(u.id, u.full_name)}: <b>{row['reputation']}</b>\n"
                         "Изменить: ответьте «+реп» или «-реп» на сообщение.")


# ───────────── игровые действия ─────────────

ACTIONS = {"kiss": KISS, "hug": HUG, "hit": HIT}


async def _rp(message: Message, kind: str) -> None:
    reply = message.reply_to_message
    me = message.from_user
    if not reply or not reply.from_user:
        await message.reply("Ответьте этой командой на сообщение участника.")
        return
    target = reply.from_user
    if target.id == me.id:
        await message.reply("Это нужно делать с кем-то другим 🙂")
        return
    await message.answer(random.choice(ACTIONS[kind]).format(
        a=mention(me.id, me.full_name), b=mention(target.id, target.full_name)))


@router.message(cmd("kiss", "поцеловать", "поцелуй"), GROUP)
async def cmd_kiss(message: Message) -> None:
    await _rp(message, "kiss")


@router.message(cmd("hug", "обнять"), GROUP)
async def cmd_hug(message: Message) -> None:
    await _rp(message, "hug")


@router.message(cmd("hit", "ударить"), GROUP)
async def cmd_hit(message: Message) -> None:
    await _rp(message, "hit")


@router.message(F.text.regexp(r"(?i)^(поцеловать|обнять|ударить)(\s|$)"), GROUP, F.reply_to_message)
async def txt_rp(message: Message) -> None:
    word = message.text.split()[0].lower()
    await _rp(message, {"поцеловать": "kiss", "обнять": "hug", "ударить": "hit"}[word])


# ───────────── кнопки меню «Развлечения» ─────────────

@router.callback_query(Fun.filter())
async def cb_fun(cq: CallbackQuery, callback_data: Fun, bot: Bot) -> None:
    a = callback_data.a
    u = cq.from_user
    texts = {
        "ball": ball_answer, "pred": prediction, "dice": roll_dice, "coin": flip_coin,
        "rnd": random_number, "joke": joke,
    }
    if a == "event":
        text = event_for(mention(u.id, u.full_name))
    elif a in texts:
        text = texts[a]()
    else:
        await cq.answer("Неизвестная кнопка", show_alert=True)
        return
    await cq.answer()
    chat_id = cq.message.chat.id if cq.message else u.id
    await bot.send_message(chat_id, text)
