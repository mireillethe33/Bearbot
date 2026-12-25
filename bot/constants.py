"""Общие константы."""
from __future__ import annotations

STATUS_TEXT = {
    "waiting": "⏳ Ожидает",
    "accepted": "✅ Принят",
    "done": "🏁 Выполнен",
    "rejected": "❌ Отклонён",
}
STATUS_ICON = {"waiting": "⏳", "accepted": "✅", "done": "🏁", "rejected": "❌"}
# Допустимые переходы: новый статус -> из каких можно перейти.
ORDER_TRANSITIONS = {
    "accepted": ("waiting",),
    "rejected": ("waiting", "accepted"),
    "done": ("accepted",),
}
MAX_OPEN_ORDERS = 5

# Настройки модерации
BOOL_SETTINGS = {
    "antispam": "🧹 Антиспам",
    "antiflood": "💬 Антифлуд",
    "antilink": "🔗 Защита от рекламы",
}
# ключ: (название, минимум, максимум, шаг)
NUM_SETTINGS = {
    "max_warns": ("Лимит предупреждений", 1, 10, 1),
    "flood_limit": ("Флуд: сообщений", 3, 30, 1),
    "flood_seconds": ("Флуд: за секунд", 3, 60, 1),
    "flood_minutes": ("Мут за флуд, мин", 5, 1440, 5),
    "warn_minutes": ("Мут за варны, мин", 60, 10080, 60),
}
WARN_ACTIONS = {"mute": "🔇 мут", "kick": "👢 кик", "ban": "🔨 бан"}
DEFAULT_CHAT_SETTINGS = {
    "antispam": 1,
    "antiflood": 1,
    "antilink": 1,
    "max_warns": 3,
    "flood_limit": 6,
    "flood_seconds": 8,
    "flood_minutes": 10,
    "warn_minutes": 1440,
    "warn_action": "mute",
}

# Права модераторов
PERMS = {
    "ban": "🔨 Бан / разбан",
    "mute": "🔇 Мут / размут",
    "warn": "⚠️ Предупреждения",
    "kick": "👢 Кик",
}
DEFAULT_PERMS = ("ban", "mute", "warn", "kick")

LOG_LABELS = {
    "ban": "🔨 Бан", "unban": "♻️ Разбан", "mute": "🔇 Мут", "unmute": "🔊 Размут",
    "warn": "⚠️ Варн", "unwarn": "↩️ Снят варн", "kick": "👢 Кик",
    "spam": "🧹 Спам", "flood": "💬 Флуд", "link": "🔗 Реклама",
    "mod_add": "➕ Модератор", "mod_del": "➖ Модератор", "perms": "🔧 Права",
    "settings": "🛡 Настройки", "order": "🆕 Заказ", "order_status": "📦 Статус заказа",
    "admin_add": "➕ Админ", "admin_del": "➖ Админ", "product_add": "🛍 Товар добавлен",
    "product_edit": "✏️ Товар изменён", "product_del": "🗑 Товар удалён",
    "product_hide": "👁 Видимость товара", "rules": "📜 Правила",
}

SUGG_STATUS = {
    "new": "🆕 Новое",
    "accepted": "✅ Принято в работу",
    "done": "🏁 Реализовано",
    "rejected": "❌ Отклонено",
}
SUGG_TRANSITIONS = {
    "accepted": ("new",),
    "rejected": ("new", "accepted"),
    "done": ("accepted",),
}
UNBAN_STATUS = {
    "waiting": "⏳ Ожидает",
    "approved": "✅ Разбанен",
    "rejected": "❌ Отклонена",
}
MAX_NEW_SUGGESTIONS = 3
LOG_LABELS.update({
    "suggestion": "💡 Предложение", "sugg_status": "💡 Статус предложения",
    "unban_req": "🔓 Заявка на разбан", "unban_ok": "🔓 Разбан по заявке",
    "unban_no": "🔒 Заявка отклонена", "callall": "📢 Созыв", "aban": "⛔ Абан (снят с админки и забанен)",
})
