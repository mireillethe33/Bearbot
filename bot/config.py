"""Загрузка конфигурации из .env / переменных окружения."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """Ошибка в настройках - текст понятен пользователю."""


@dataclass(frozen=True)
class Config:
    token: str
    admin_ids: frozenset
    db_path: str
    tz_offset: int
    log_level: str


# Заполняется функцией load() при старте.
cfg: Config = Config("", frozenset(), str(ROOT / "data" / "bot.db"), 3, "INFO")


def _read_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        # Реальные переменные окружения важнее файла.
        os.environ.setdefault(key.strip(), value)


def load(env_path: Path | None = None) -> Config:
    global cfg
    _read_env_file(env_path or ROOT / ".env")

    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token or ":" not in token or token.startswith("123456789:AAxxxx"):
        raise ConfigError("Укажите BOT_TOKEN в файле .env (получить токен: @BotFather).")

    ids: set = set()
    for part in re.split(r"[,\s;]+", os.environ.get("ADMIN_IDS", "").strip()):
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            raise ConfigError(f"ADMIN_IDS: «{part}» - это не число. Нужны числовые Telegram ID.")
    if not ids:
        raise ConfigError("Укажите хотя бы один ID администратора в ADMIN_IDS.")

    db_path = os.environ.get("DB_PATH", "data/bot.db").strip() or "data/bot.db"
    if not os.path.isabs(db_path):
        db_path = str(ROOT / db_path)

    try:
        tz = int(os.environ.get("TZ_OFFSET", "3"))
    except ValueError:
        raise ConfigError("TZ_OFFSET должен быть целым числом (например, 3).")

    cfg = Config(
        token=token,
        admin_ids=frozenset(ids),
        db_path=db_path,
        tz_offset=tz,
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    )
    return cfg
