"""Все запросы к базе данных."""
from __future__ import annotations

import json
import time
from typing import Optional

from . import config
from .constants import DEFAULT_CHAT_SETTINGS, DEFAULT_PERMS
from .db import db


def _now() -> int:
    return int(time.time())


# ───────────────────────── инициализация ─────────────────────────

SEED_PRODUCTS = [
    ("Личная краска",
     "• Цвет ник-нейма\n• Иконка ник-нейма\n• Индивидуальный цвет ника\n"
     "• Выделение среди пользователей\n• Связь с администрацией\n• Повышенное доверие", 75, None),
    ("Роспись от старшего состава",
     "• Личная роспись\n• Персональное пожелание\n• Уникальная отметка", 30, None),
    ("Скин на выбор",
     "• Цвет ник-нейма\n• Иконка ник-нейма\n• Скин на сервере навсегда\n• Статус проверенного\n"
     "• Уникальный скин по вашему желанию", 450, None),
    ("Машина на выбор",
     "• ВАЖНО: запрещённые машины (танк и т. д.) стоят 1200 ₽ или 600 звёзд\n• Машина на выбор\n"
     "• Полное управление машиной", 800, None),
    ("Донат (ВС)",
     "200 ₽ / 100 зв за 100к доната\n• Доната сколько хотите\n• Тратьте донат на свои услуги\n"
     "• Выдача доната без задержек\n• Донат всегда выдаём сразу при покупке\n• Эксклюзивность на сервере",
     200, None),
    ("Игровая валюта",
     "50 ₽ / 30 звёзд за 100кк\n• Игровая валюта без ограничений, покупайте сколько хотите\n"
     "• Игровая валюта на личные нужды\n• Вся валюта после покупки у вас на аккаунте\n"
     "• Уникальность в игре среди игроков\n• Выдаём игровую валюту без задержки", 50, None),
]


async def reset_products() -> int:
    """Заменяет каталог на стандартный (история заказов сохраняется)."""

    def fn(conn):
        conn.execute("DELETE FROM products")
        for i, (title, desc, price, old) in enumerate(SEED_PRODUCTS, start=1):
            conn.execute(
                "INSERT INTO products(title,description,price,old_price,active,sort) VALUES(?,?,?,?,1,?)",
                (title, desc, price, old, i),
            )
        return len(SEED_PRODUCTS)

    return await db.run(fn)


async def init_data() -> None:
    cols = ",".join(DEFAULT_CHAT_SETTINGS)
    marks = ",".join("?" for _ in DEFAULT_CHAT_SETTINGS)
    await db.execute(
        f"INSERT OR IGNORE INTO chat_settings(chat_id,{cols}) VALUES(0,{marks})",
        tuple(DEFAULT_CHAT_SETTINGS.values()),
    )
    if await get_setting("products_seeded") is None:
        if not await db.fetchone("SELECT 1 FROM products LIMIT 1"):
            for i, (title, desc, price, old) in enumerate(SEED_PRODUCTS, start=1):
                await db.insert(
                    "INSERT INTO products(title,description,price,old_price,active,sort) VALUES(?,?,?,?,1,?)",
                    (title, desc, price, old, i),
                )
        await set_setting("products_seeded", "1")


# ───────────────────────── настройки ─────────────────────────

async def get_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    row = await db.fetchone("SELECT value FROM settings WHERE key=?", (key,))
    return row["value"] if row else default


async def set_setting(key: str, value: str) -> None:
    await db.execute(
        "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


async def del_setting(key: str) -> None:
    await db.execute("DELETE FROM settings WHERE key=?", (key,))


# ───────────────────────── пользователи ─────────────────────────

async def touch_user(user_id: int, username: Optional[str], full_name: str) -> None:
    now = _now()
    await db.execute(
        """INSERT INTO users(user_id,username,full_name,reg_at,last_seen) VALUES(?,?,?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,
               full_name=excluded.full_name, last_seen=excluded.last_seen""",
        (user_id, username, full_name or "", now, now),
    )


async def register_message(chat_id: int, user_id: int, username: Optional[str], full_name: str) -> None:
    now = _now()

    def fn(conn):
        conn.execute(
            """INSERT INTO users(user_id,username,full_name,reg_at,last_seen,messages) VALUES(?,?,?,?,?,1)
               ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,
                   full_name=excluded.full_name, last_seen=excluded.last_seen, messages=messages+1""",
            (user_id, username, full_name or "", now, now),
        )
        conn.execute(
            """INSERT INTO chat_stats(chat_id,user_id,messages,last_msg) VALUES(?,?,1,?)
               ON CONFLICT(chat_id,user_id) DO UPDATE SET messages=messages+1, last_msg=excluded.last_msg""",
            (chat_id, user_id, now),
        )

    await db.run(fn)


async def get_user(user_id: int) -> Optional[dict]:
    return await db.fetchone("SELECT * FROM users WHERE user_id=?", (user_id,))


async def find_user_by_username(username: str) -> Optional[dict]:
    return await db.fetchone(
        "SELECT * FROM users WHERE lower(username)=lower(?)", (username.lstrip("@"),)
    )


async def upsert_chat(chat_id: int, title: Optional[str]) -> None:
    await db.execute(
        """INSERT INTO chats(chat_id,title,added_at) VALUES(?,?,?)
           ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title""",
        (chat_id, title or "", _now()),
    )


async def chat_messages(chat_id: int, user_id: int) -> int:
    row = await db.fetchone(
        "SELECT messages FROM chat_stats WHERE chat_id=? AND user_id=?", (chat_id, user_id)
    )
    return row["messages"] if row else 0


async def top_chat(chat_id: int, limit: int = 10) -> list:
    return await db.fetchall(
        """SELECT s.user_id, s.messages, u.full_name, u.username FROM chat_stats s
           LEFT JOIN users u ON u.user_id=s.user_id
           WHERE s.chat_id=? ORDER BY s.messages DESC LIMIT ?""",
        (chat_id, limit),
    )


async def top_reputation(chat_id: int, limit: int = 10) -> list:
    return await db.fetchall(
        """SELECT u.user_id, u.reputation, u.full_name, u.username FROM users u
           JOIN chat_stats s ON s.user_id=u.user_id AND s.chat_id=?
           WHERE u.reputation<>0 ORDER BY u.reputation DESC LIMIT ?""",
        (chat_id, limit),
    )


async def random_chat_users(chat_id: int, count: int, exclude: tuple = ()) -> list:
    since = _now() - 30 * 86400
    marks = ",".join("?" for _ in exclude)
    extra = f" AND s.user_id NOT IN ({marks})" if exclude else ""
    rows = await db.fetchall(
        f"""SELECT s.user_id, u.full_name FROM chat_stats s
            LEFT JOIN users u ON u.user_id=s.user_id
            WHERE s.chat_id=? AND s.last_msg>=?{extra} ORDER BY RANDOM() LIMIT ?""",
        (chat_id, since, *exclude, count),
    )
    return rows


async def recent_chat_users(chat_id: int, limit: int = 200) -> list:
    return await db.fetchall(
        """SELECT s.user_id, u.full_name FROM chat_stats s LEFT JOIN users u ON u.user_id=s.user_id
           WHERE s.chat_id=? ORDER BY s.last_msg DESC LIMIT ?""",
        (chat_id, limit),
    )


async def list_known_chats() -> list:
    return await db.fetchall("SELECT chat_id, title FROM chats WHERE chat_id<0 ORDER BY title")


async def get_chat_title(chat_id: int) -> str:
    row = await db.fetchone("SELECT title FROM chats WHERE chat_id=?", (chat_id,))
    return (row["title"] if row else "") or str(chat_id)


async def change_rep(from_id: int, to_id: int, delta: int, cooldown: int = 3600) -> tuple:
    """(True, новая_репутация) или (False, секунд_до_следующего_раза)."""
    now = _now()

    def fn(conn):
        row = conn.execute(
            "SELECT ts FROM rep_cooldown WHERE from_id=? AND to_id=?", (from_id, to_id)
        ).fetchone()
        if row and now - row["ts"] < cooldown:
            return (False, cooldown - (now - row["ts"]))
        conn.execute(
            """INSERT INTO rep_cooldown(from_id,to_id,ts) VALUES(?,?,?)
               ON CONFLICT(from_id,to_id) DO UPDATE SET ts=excluded.ts""",
            (from_id, to_id, now),
        )
        conn.execute("UPDATE users SET reputation=reputation+? WHERE user_id=?", (delta, to_id))
        r = conn.execute("SELECT reputation FROM users WHERE user_id=?", (to_id,)).fetchone()
        return (True, r["reputation"] if r else 0)

    return await db.run(fn)


async def add_duel(winner: int, loser: int) -> None:
    def fn(conn):
        conn.execute("UPDATE users SET wins=wins+1 WHERE user_id=?", (winner,))
        conn.execute("UPDATE users SET losses=losses+1 WHERE user_id=?", (loser,))

    await db.run(fn)


# ───────────────────────── администраторы бота ─────────────────────────

async def is_admin(user_id: int) -> bool:
    if user_id in config.cfg.admin_ids:
        return True
    return await db.fetchone("SELECT 1 AS x FROM admins WHERE user_id=?", (user_id,)) is not None


async def all_admin_ids() -> list:
    rows = await db.fetchall("SELECT user_id FROM admins")
    ids = set(config.cfg.admin_ids)
    ids.update(r["user_id"] for r in rows)
    return sorted(ids)


async def list_db_admins() -> list:
    return await db.fetchall(
        """SELECT a.user_id, a.added_at, u.full_name, u.username FROM admins a
           LEFT JOIN users u ON u.user_id=a.user_id ORDER BY a.added_at"""
    )


async def add_admin(user_id: int, by: int) -> bool:
    if user_id in config.cfg.admin_ids:
        return False
    return (
        await db.execute(
            "INSERT OR IGNORE INTO admins(user_id,added_by,added_at) VALUES(?,?,?)",
            (user_id, by, _now()),
        )
        > 0
    )


async def remove_admin(user_id: int) -> bool:
    return (await db.execute("DELETE FROM admins WHERE user_id=?", (user_id,))) > 0


# ───────────────────────── модераторы чата ─────────────────────────

async def get_moderator(chat_id: int, user_id: int) -> Optional[set]:
    row = await db.fetchone(
        "SELECT perms FROM moderators WHERE chat_id=? AND user_id=?", (chat_id, user_id)
    )
    if row is None:
        return None
    return {p for p in row["perms"].split(",") if p}


async def add_moderator(chat_id: int, user_id: int, by: int) -> bool:
    return (
        await db.execute(
            "INSERT OR IGNORE INTO moderators(chat_id,user_id,perms,added_by,added_at) VALUES(?,?,?,?,?)",
            (chat_id, user_id, ",".join(DEFAULT_PERMS), by, _now()),
        )
        > 0
    )


async def remove_moderator(chat_id: int, user_id: int) -> bool:
    return (
        await db.execute("DELETE FROM moderators WHERE chat_id=? AND user_id=?", (chat_id, user_id)) > 0
    )


async def set_mod_perms(chat_id: int, user_id: int, perms: set) -> None:
    await db.execute(
        "UPDATE moderators SET perms=? WHERE chat_id=? AND user_id=?",
        (",".join(sorted(perms)), chat_id, user_id),
    )


async def list_moderators(chat_id: int) -> list:
    return await db.fetchall(
        """SELECT m.user_id, m.perms, u.full_name, u.username FROM moderators m
           LEFT JOIN users u ON u.user_id=m.user_id WHERE m.chat_id=? ORDER BY m.added_at""",
        (chat_id,),
    )


# ───────────────────────── предупреждения ─────────────────────────

async def add_warn(chat_id: int, user_id: int, by_id: int, reason: str) -> int:
    return await db.insert(
        "INSERT INTO warns(chat_id,user_id,by_id,reason,ts) VALUES(?,?,?,?,?)",
        (chat_id, user_id, by_id, reason, _now()),
    )


async def count_warns(chat_id: int, user_id: int) -> int:
    row = await db.fetchone(
        "SELECT COUNT(*) AS c FROM warns WHERE chat_id=? AND user_id=?", (chat_id, user_id)
    )
    return row["c"] if row else 0


async def list_warns(chat_id: int, user_id: int, limit: int = 10) -> list:
    return await db.fetchall(
        """SELECT w.*, u.full_name AS by_name FROM warns w LEFT JOIN users u ON u.user_id=w.by_id
           WHERE w.chat_id=? AND w.user_id=? ORDER BY w.id DESC LIMIT ?""",
        (chat_id, user_id, limit),
    )


async def remove_last_warn(chat_id: int, user_id: int) -> bool:
    return (
        await db.execute(
            """DELETE FROM warns WHERE id=(SELECT id FROM warns WHERE chat_id=? AND user_id=?
               ORDER BY id DESC LIMIT 1)""",
            (chat_id, user_id),
        )
        > 0
    )


async def clear_warns(chat_id: int, user_id: int) -> None:
    await db.execute("DELETE FROM warns WHERE chat_id=? AND user_id=?", (chat_id, user_id))


# ───────────────────────── настройки модерации ─────────────────────────

_cs_cache: dict = {}


async def get_chat_settings(chat_id: int) -> dict:
    hit = _cs_cache.get(chat_id)
    if hit and time.monotonic() - hit[0] < 30:
        return hit[1]
    row = await db.fetchone("SELECT * FROM chat_settings WHERE chat_id=?", (chat_id,))
    if row is None:
        row = await db.fetchone("SELECT * FROM chat_settings WHERE chat_id=0")
    data = dict(DEFAULT_CHAT_SETTINGS)
    if row:
        data.update({k: row[k] for k in DEFAULT_CHAT_SETTINGS})
    _cs_cache[chat_id] = (time.monotonic(), data)
    return data


async def set_chat_setting(chat_id: int, key: str, value) -> None:
    if key not in DEFAULT_CHAT_SETTINGS:
        raise ValueError(f"unknown setting {key}")
    current = await get_chat_settings(chat_id)
    cols = ",".join(DEFAULT_CHAT_SETTINGS)
    marks = ",".join("?" for _ in DEFAULT_CHAT_SETTINGS)
    await db.execute(
        f"INSERT OR IGNORE INTO chat_settings(chat_id,{cols}) VALUES(?,{marks})",
        (chat_id, *[current[k] for k in DEFAULT_CHAT_SETTINGS]),
    )
    await db.execute(f"UPDATE chat_settings SET {key}=? WHERE chat_id=?", (value, chat_id))
    _cs_cache.clear()


# ───────────────────────── журнал ─────────────────────────

async def add_log(chat_id: int, actor_id: Optional[int], action: str,
                  target_id: Optional[int] = None, details: str = "") -> None:
    await db.execute(
        "INSERT INTO logs(ts,chat_id,actor_id,action,target_id,details) VALUES(?,?,?,?,?,?)",
        (_now(), chat_id, actor_id, action, target_id, (details or "")[:500]),
    )


_LOG_SELECT = """SELECT l.*, ua.full_name AS actor_name, ut.full_name AS target_name, c.title AS chat_title
    FROM logs l LEFT JOIN users ua ON ua.user_id=l.actor_id
    LEFT JOIN users ut ON ut.user_id=l.target_id LEFT JOIN chats c ON c.chat_id=l.chat_id"""


async def get_logs(chat_id: Optional[int], limit: int = 10, offset: int = 0) -> list:
    if chat_id is None:
        return await db.fetchall(f"{_LOG_SELECT} ORDER BY l.id DESC LIMIT ? OFFSET ?", (limit, offset))
    return await db.fetchall(
        f"{_LOG_SELECT} WHERE l.chat_id=? ORDER BY l.id DESC LIMIT ? OFFSET ?", (chat_id, limit, offset)
    )


async def count_logs(chat_id: Optional[int] = None) -> int:
    if chat_id is None:
        row = await db.fetchone("SELECT COUNT(*) AS c FROM logs")
    else:
        row = await db.fetchone("SELECT COUNT(*) AS c FROM logs WHERE chat_id=?", (chat_id,))
    return row["c"]


# ───────────────────────── товары ─────────────────────────

async def list_products(active_only: bool = True) -> list:
    where = "WHERE active=1" if active_only else ""
    return await db.fetchall(f"SELECT * FROM products {where} ORDER BY sort, id")


async def get_product(product_id: int) -> Optional[dict]:
    return await db.fetchone("SELECT * FROM products WHERE id=?", (product_id,))


async def add_product(title: str, description: str, price: int, old_price: Optional[int]) -> int:
    row = await db.fetchone("SELECT COALESCE(MAX(sort),0)+1 AS s FROM products")
    return await db.insert(
        "INSERT INTO products(title,description,price,old_price,active,sort) VALUES(?,?,?,?,1,?)",
        (title, description, price, old_price, row["s"]),
    )


PRODUCT_FIELDS = ("title", "description", "price", "old_price", "active")


async def update_product(product_id: int, field: str, value) -> bool:
    if field not in PRODUCT_FIELDS:
        raise ValueError(f"bad field {field}")
    return (await db.execute(f"UPDATE products SET {field}=? WHERE id=?", (value, product_id))) > 0


async def delete_product(product_id: int) -> bool:
    return (await db.execute("DELETE FROM products WHERE id=?", (product_id,))) > 0


# ───────────────────────── заказы ─────────────────────────

async def create_order(user_id: int, name: str, username: Optional[str], product: dict,
                       nickname: str, comment: str) -> int:
    now = _now()
    return await db.insert(
        """INSERT INTO orders(user_id,buyer_name,buyer_username,product_id,product_title,price,
               nickname,comment,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?, 'waiting', ?, ?)""",
        (user_id, name, username, product["id"], product["title"], product["price"],
         nickname, comment, now, now),
    )


async def get_order(order_id: int) -> Optional[dict]:
    return await db.fetchone("SELECT * FROM orders WHERE id=?", (order_id,))


async def list_orders(status: Optional[str] = None, limit: int = 8, offset: int = 0,
                      user_id: Optional[int] = None) -> list:
    where, params = [], []
    if status:
        where.append("status=?")
        params.append(status)
    if user_id is not None:
        where.append("user_id=?")
        params.append(user_id)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    return await db.fetchall(
        f"SELECT * FROM orders {clause} ORDER BY id DESC LIMIT ? OFFSET ?", (*params, limit, offset)
    )


async def count_orders(status: Optional[str] = None, user_id: Optional[int] = None) -> int:
    where, params = [], []
    if status:
        where.append("status=?")
        params.append(status)
    if user_id is not None:
        where.append("user_id=?")
        params.append(user_id)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    row = await db.fetchone(f"SELECT COUNT(*) AS c FROM orders {clause}", tuple(params))
    return row["c"]


async def count_open_orders(user_id: int) -> int:
    row = await db.fetchone(
        "SELECT COUNT(*) AS c FROM orders WHERE user_id=? AND status IN ('waiting','accepted')",
        (user_id,),
    )
    return row["c"]


async def set_order_status(order_id: int, new_status: str, allowed_from: tuple, admin_id: int) -> bool:
    """Атомарно меняет статус; False, если заказ уже в другом статусе (повторное нажатие)."""
    marks = ",".join("?" for _ in allowed_from)
    changed = await db.execute(
        f"UPDATE orders SET status=?, updated_at=?, handled_by=? WHERE id=? AND status IN ({marks})",
        (new_status, _now(), admin_id, order_id, *allowed_from),
    )
    return changed > 0


# ───────────────────────── ожидание ввода ─────────────────────────

async def set_pending(user_id: int, kind: str, payload: Optional[dict] = None) -> None:
    await db.execute(
        """INSERT INTO pending(user_id,kind,payload,created_at) VALUES(?,?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET kind=excluded.kind, payload=excluded.payload,
               created_at=excluded.created_at""",
        (user_id, kind, json.dumps(payload or {}, ensure_ascii=False), _now()),
    )


async def pop_pending(user_id: int) -> Optional[dict]:
    """Забирает и удаляет ожидание (только один обработчик получит его)."""

    def fn(conn):
        row = conn.execute("SELECT kind,payload FROM pending WHERE user_id=?", (user_id,)).fetchone()
        if row is None:
            return None
        conn.execute("DELETE FROM pending WHERE user_id=?", (user_id,))
        return {"kind": row["kind"], "data": json.loads(row["payload"] or "{}")}

    return await db.run(fn)


async def clear_pending(user_id: int) -> None:
    await db.execute("DELETE FROM pending WHERE user_id=?", (user_id,))


async def has_pending(user_id: int, kind: str) -> bool:
    row = await db.fetchone("SELECT 1 AS x FROM pending WHERE user_id=? AND kind=?", (user_id, kind))
    return row is not None


# ───────────────────────── статистика ─────────────────────────

async def get_stats() -> dict:
    async def one(sql, params=()):
        row = await db.fetchone(sql, params)
        return next(iter(row.values())) if row else 0

    stats = {
        "users": await one("SELECT COUNT(*) FROM users"),
        "chats": await one("SELECT COUNT(*) FROM chats WHERE chat_id<0"),
        "messages": await one("SELECT COALESCE(SUM(messages),0) FROM users"),
        "products": await one("SELECT COUNT(*) FROM products"),
        "hidden": await one("SELECT COUNT(*) FROM products WHERE active=0"),
        "warns": await one("SELECT COUNT(*) FROM warns"),
        "logs": await one("SELECT COUNT(*) FROM logs"),
        "revenue": await one("SELECT COALESCE(SUM(price),0) FROM orders WHERE status='done'"),
        "orders": await one("SELECT COUNT(*) FROM orders"),
        "sugg": await one("SELECT COUNT(*) FROM suggestions"),
        "unbans": await one("SELECT COUNT(*) FROM unban_requests"),
    }
    for st in ("waiting", "accepted", "done", "rejected"):
        stats[f"o_{st}"] = await one("SELECT COUNT(*) FROM orders WHERE status=?", (st,))
    return stats


# ───────────────────────── предложения ─────────────────────────

async def add_suggestion(user_id: int, name: str, username: Optional[str], text: str) -> int:
    now = _now()
    return await db.insert(
        "INSERT INTO suggestions(user_id,name,username,text,status,created_at,updated_at) VALUES(?,?,?,?, 'new', ?, ?)",
        (user_id, name, username, text, now, now),
    )


async def get_suggestion(sid: int) -> Optional[dict]:
    return await db.fetchone("SELECT * FROM suggestions WHERE id=?", (sid,))


async def list_suggestions(limit: int = 8, offset: int = 0) -> list:
    return await db.fetchall(
        "SELECT * FROM suggestions ORDER BY CASE status WHEN 'new' THEN 0 ELSE 1 END, id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )


async def count_suggestions(status: Optional[str] = None, user_id: Optional[int] = None) -> int:
    where, params = [], []
    if status:
        where.append("status=?")
        params.append(status)
    if user_id is not None:
        where.append("user_id=?")
        params.append(user_id)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    row = await db.fetchone(f"SELECT COUNT(*) AS c FROM suggestions {clause}", tuple(params))
    return row["c"]


async def set_suggestion_status(sid: int, new_status: str, allowed_from: tuple, admin_id: int) -> bool:
    marks = ",".join("?" for _ in allowed_from)
    return (
        await db.execute(
            f"UPDATE suggestions SET status=?, updated_at=?, handled_by=? WHERE id=? AND status IN ({marks})",
            (new_status, _now(), admin_id, sid, *allowed_from),
        )
        > 0
    )


# ───────────────────────── заявки на разбан ─────────────────────────

async def add_unban_request(user_id: int, name: str, username: Optional[str], chat_id: int,
                            chat_title: str, reason: str) -> int:
    now = _now()
    return await db.insert(
        """INSERT INTO unban_requests(user_id,name,username,chat_id,chat_title,reason,status,created_at,updated_at)
           VALUES(?,?,?,?,?,?, 'waiting', ?, ?)""",
        (user_id, name, username, chat_id, chat_title, reason, now, now),
    )


async def get_unban_request(rid: int) -> Optional[dict]:
    return await db.fetchone("SELECT * FROM unban_requests WHERE id=?", (rid,))


async def has_open_unban(user_id: int, chat_id: int) -> bool:
    row = await db.fetchone(
        "SELECT 1 AS x FROM unban_requests WHERE user_id=? AND chat_id=? AND status='waiting'",
        (user_id, chat_id),
    )
    return row is not None


async def list_unban_requests(limit: int = 8, offset: int = 0) -> list:
    return await db.fetchall(
        "SELECT * FROM unban_requests ORDER BY CASE status WHEN 'waiting' THEN 0 ELSE 1 END, id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )


async def count_unban_requests(status: Optional[str] = None) -> int:
    if status:
        row = await db.fetchone("SELECT COUNT(*) AS c FROM unban_requests WHERE status=?", (status,))
    else:
        row = await db.fetchone("SELECT COUNT(*) AS c FROM unban_requests")
    return row["c"]


async def set_unban_status(rid: int, new_status: str, allowed_from: tuple, admin_id: int) -> bool:
    marks = ",".join("?" for _ in allowed_from)
    return (
        await db.execute(
            f"UPDATE unban_requests SET status=?, updated_at=?, handled_by=? WHERE id=? AND status IN ({marks})",
            (new_status, _now(), admin_id, rid, *allowed_from),
        )
        > 0
    )
