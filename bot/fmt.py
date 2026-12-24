"""Чистые функции форматирования (без зависимости от aiogram)."""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from . import config


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=False)


def mention(user_id: int, name: Optional[str] = None) -> str:
    label = esc(name).strip() if name else ""
    return f'<a href="tg://user?id={int(user_id)}">{label or user_id}</a>'


def fmt_price(value: int) -> str:
    return f"{int(value):,}".replace(",", "\u00a0") + "\u00a0₽"


def fmt_ts(ts: int) -> str:
    tz = timezone(timedelta(hours=config.cfg.tz_offset))
    return datetime.fromtimestamp(int(ts), tz).strftime("%d.%m.%Y %H:%M")


def today_key() -> str:
    tz = timezone(timedelta(hours=config.cfg.tz_offset))
    return datetime.now(tz).strftime("%Y-%m-%d")


def discount_percent(price: int, old_price: Optional[int]) -> int:
    if not old_price or old_price <= price:
        return 0
    return round((old_price - price) * 100 / old_price)


def short(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


_UNITS = {
    "": 60,
    "с": 1, "сек": 1, "s": 1, "sec": 1,
    "м": 60, "мин": 60, "m": 60, "min": 60,
    "ч": 3600, "час": 3600, "h": 3600,
    "д": 86400, "дн": 86400, "d": 86400,
    "н": 604800, "нед": 604800, "w": 604800,
}
_FOREVER = {"навсегда", "forever", "inf", "perm"}


def parse_duration(token: str) -> Optional[int]:
    """Секунды; 0 - «навсегда»; None - это не длительность."""
    t = (token or "").strip().lower()
    if t in _FOREVER:
        return 0
    m = re.fullmatch(r"(\d+)([a-zа-яё]*)", t)
    if not m:
        return None
    mult = _UNITS.get(m.group(2))
    n = int(m.group(1))
    if mult is None or n <= 0:
        return None
    seconds = max(n * mult, 60)
    if seconds > 366 * 86400:
        return 0
    return seconds


def fmt_duration(seconds: int) -> str:
    if seconds <= 0:
        return "навсегда"
    d, rest = divmod(seconds, 86400)
    h, rest = divmod(rest, 3600)
    m = rest // 60
    parts = []
    if d:
        parts.append(f"{d} д")
    if h:
        parts.append(f"{h} ч")
    if m:
        parts.append(f"{m} мин")
    return " ".join(parts) or "менее минуты"
