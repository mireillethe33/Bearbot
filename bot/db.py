"""Асинхронная обёртка над SQLite (stdlib sqlite3 в потоке)."""
from __future__ import annotations

import asyncio
import sqlite3
import threading
from pathlib import Path
from typing import Any, Callable, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    full_name TEXT NOT NULL DEFAULT '',
    reg_at INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    reputation INTEGER NOT NULL DEFAULT 0,
    messages INTEGER NOT NULL DEFAULT 0,
    wins INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_users_username ON users(username COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS chats(
    chat_id INTEGER PRIMARY KEY,
    title TEXT,
    added_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_stats(
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    messages INTEGER NOT NULL DEFAULT 0,
    last_msg INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS admins(
    user_id INTEGER PRIMARY KEY,
    added_by INTEGER,
    added_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS moderators(
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    perms TEXT NOT NULL DEFAULT '',
    added_by INTEGER,
    added_at INTEGER NOT NULL,
    PRIMARY KEY(chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS warns(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    by_id INTEGER,
    reason TEXT,
    ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_warns ON warns(chat_id, user_id);
CREATE TABLE IF NOT EXISTS chat_settings(
    chat_id INTEGER PRIMARY KEY,
    antispam INTEGER NOT NULL,
    antiflood INTEGER NOT NULL,
    antilink INTEGER NOT NULL,
    max_warns INTEGER NOT NULL,
    flood_limit INTEGER NOT NULL,
    flood_seconds INTEGER NOT NULL,
    flood_minutes INTEGER NOT NULL,
    warn_minutes INTEGER NOT NULL,
    warn_action TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS logs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    chat_id INTEGER NOT NULL DEFAULT 0,
    actor_id INTEGER,
    action TEXT NOT NULL,
    target_id INTEGER,
    details TEXT
);
CREATE INDEX IF NOT EXISTS idx_logs_chat ON logs(chat_id, id);
CREATE TABLE IF NOT EXISTS products(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price INTEGER NOT NULL,
    old_price INTEGER,
    active INTEGER NOT NULL DEFAULT 1,
    sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    buyer_name TEXT,
    buyer_username TEXT,
    product_id INTEGER,
    product_title TEXT NOT NULL,
    price INTEGER NOT NULL,
    nickname TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'waiting',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    handled_by INTEGER
);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id, id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status, id);
CREATE TABLE IF NOT EXISTS pending(
    user_id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS suggestions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT,
    username TEXT,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    handled_by INTEGER
);
CREATE TABLE IF NOT EXISTS unban_requests(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT,
    username TEXT,
    chat_id INTEGER NOT NULL,
    chat_title TEXT,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    handled_by INTEGER
);
CREATE TABLE IF NOT EXISTS rep_cooldown(
    from_id INTEGER NOT NULL,
    to_id INTEGER NOT NULL,
    ts INTEGER NOT NULL,
    PRIMARY KEY(from_id, to_id)
);
"""


class Database:
    def __init__(self) -> None:
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.Lock()

    async def connect(self, path: str) -> None:
        def _open() -> sqlite3.Connection:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(SCHEMA)
            conn.commit()
            return conn

        self._conn = await asyncio.to_thread(_open)

    async def close(self) -> None:
        if self._conn is not None:
            conn, self._conn = self._conn, None
            await asyncio.to_thread(conn.close)

    def _exec(self, sql: str, params: tuple) -> tuple:
        with self._lock:
            try:
                cur = self._conn.execute(sql, params)
                self._conn.commit()
                return cur.lastrowid, cur.rowcount
            except Exception:
                self._conn.rollback()
                raise

    async def execute(self, sql: str, params=()) -> int:
        """Возвращает число изменённых строк."""
        return (await asyncio.to_thread(self._exec, sql, tuple(params)))[1]

    async def insert(self, sql: str, params=()) -> int:
        """Возвращает id вставленной строки."""
        return (await asyncio.to_thread(self._exec, sql, tuple(params)))[0]

    def _fetch(self, sql: str, params: tuple, one: bool):
        with self._lock:
            cur = self._conn.execute(sql, params)
            if one:
                row = cur.fetchone()
                return dict(row) if row else None
            return [dict(r) for r in cur.fetchall()]

    async def fetchone(self, sql: str, params=()) -> Optional[dict]:
        return await asyncio.to_thread(self._fetch, sql, tuple(params), True)

    async def fetchall(self, sql: str, params=()) -> list:
        return await asyncio.to_thread(self._fetch, sql, tuple(params), False)

    async def run(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        """Выполнить несколько запросов атомарно (в одной транзакции)."""

        def wrapper() -> Any:
            with self._lock:
                try:
                    result = fn(self._conn)
                    self._conn.commit()
                    return result
                except Exception:
                    self._conn.rollback()
                    raise

        return await asyncio.to_thread(wrapper)


db = Database()
