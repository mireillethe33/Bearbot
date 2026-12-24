"""Проверка слоя данных и форматирования (запуск: python tests/test_core.py)."""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot import config, repo
from bot.db import Database
import bot.db as dbmod
import bot.repo as repomod
from bot.fmt import parse_duration, fmt_duration, fmt_price, discount_percent


async def main():
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "t.db")
    config.cfg = config.Config("1:x", frozenset({1}), path, 3, "INFO")
    await dbmod.db.connect(path)
    await repo.init_data()

    # товары
    prods = await repo.list_products()
    assert len(prods) == 6, len(prods)
    assert prods[0]["title"] == "Личная краска" and prods[0]["price"] == 75 and prods[0]["old_price"] is None
    pid = await repo.add_product("Тест", "Описание", 10, None)
    assert await repo.update_product(pid, "price", 20)
    assert (await repo.get_product(pid))["price"] == 20
    assert await repo.delete_product(pid)
    await repo.init_data()  # повторная инициализация не дублирует
    assert len(await repo.list_products()) == 6

    # сброс каталога на стандартный
    await repo.add_product("Лишний", "x", 1, None)
    assert await repo.reset_products() == 6
    assert [p["title"] for p in await repo.list_products()][-1] == "Игровая валюта"

    # пользователи / статистика
    await repo.touch_user(10, "vasya", "Вася")
    await repo.register_message(-100, 10, "vasya", "Вася")
    await repo.register_message(-100, 10, "vasya", "Вася")
    assert await repo.chat_messages(-100, 10) == 2
    assert (await repo.find_user_by_username("@VASYA"))["user_id"] == 10
    assert (await repo.top_chat(-100))[0]["messages"] == 2

    # репутация и кулдаун
    await repo.touch_user(11, None, "Петя")
    ok, val = await repo.change_rep(10, 11, 1)
    assert ok and val == 1
    ok, left = await repo.change_rep(10, 11, 1)
    assert not ok and left > 0

    # заказы и повторные нажатия
    p = prods[0]
    oid = await repo.create_order(10, "Вася", "vasya", p, "Nick_Name", "")
    assert (await repo.get_order(oid))["status"] == "waiting"
    assert await repo.set_order_status(oid, "accepted", ("waiting",), 1)
    assert not await repo.set_order_status(oid, "accepted", ("waiting",), 1)  # повтор
    assert await repo.set_order_status(oid, "done", ("accepted",), 1)
    assert not await repo.set_order_status(oid, "rejected", ("waiting", "accepted"), 1)
    st = await repo.get_stats()
    assert st["o_done"] == 1 and st["revenue"] == 75
    assert await repo.count_open_orders(10) == 0

    # ожидание ввода: забрать можно один раз
    await repo.set_pending(10, "order_nick", {"pid": 1})
    a, b = await asyncio.gather(repo.pop_pending(10), repo.pop_pending(10))
    assert (a is None) != (b is None)

    # варны
    await repo.add_warn(-100, 10, 1, "тест")
    await repo.add_warn(-100, 10, 1, "тест2")
    assert await repo.count_warns(-100, 10) == 2
    assert await repo.remove_last_warn(-100, 10)
    assert await repo.count_warns(-100, 10) == 1
    await repo.clear_warns(-100, 10)
    assert await repo.count_warns(-100, 10) == 0

    # модераторы
    assert await repo.add_moderator(-100, 10, 1)
    assert await repo.get_moderator(-100, 10) == {"ban", "mute", "warn", "kick"}
    await repo.set_mod_perms(-100, 10, {"warn"})
    assert await repo.get_moderator(-100, 10) == {"warn"}
    assert await repo.remove_moderator(-100, 10)
    assert await repo.get_moderator(-100, 10) is None

    # настройки модерации
    s = await repo.get_chat_settings(-100)
    assert s["max_warns"] == 3
    await repo.set_chat_setting(-100, "max_warns", 5)
    assert (await repo.get_chat_settings(-100))["max_warns"] == 5
    assert (await repo.get_chat_settings(-200))["max_warns"] == 3
    await repo.set_chat_setting(0, "antilink", 0)
    assert (await repo.get_chat_settings(-200))["antilink"] == 0

    # админы
    assert await repo.is_admin(1)
    assert not await repo.is_admin(5)
    assert await repo.add_admin(5, 1)
    assert await repo.is_admin(5)
    assert not await repo.add_admin(1, 1)
    assert await repo.remove_admin(5)

    # журнал
    await repo.add_log(-100, 1, "ban", 10, "тест")
    logs = await repo.get_logs(-100)
    assert logs and logs[0]["action"] == "ban"

    # данные переживают перезапуск
    await dbmod.db.close()
    await dbmod.db.connect(path)
    await repo.init_data()
    assert (await repo.get_user(10))["full_name"] == "Вася"
    assert len(await repo.list_products()) == 6
    assert (await repo.get_order(oid))["status"] == "done"
    await dbmod.db.close()

    # форматирование
    assert parse_duration("30м") == 1800
    assert parse_duration("2ч") == 7200
    assert parse_duration("1d") == 86400
    assert parse_duration("навсегда") == 0
    assert parse_duration("10") == 600
    assert parse_duration("причина") is None
    assert fmt_duration(3660) == "1 ч 1 мин"
    assert fmt_price(1000).replace("\u00a0", " ") == "1 000 ₽"
    assert discount_percent(500, 1000) == 50 and discount_percent(5, None) == 0
    print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")


asyncio.run(main())
