
python
from __future__ import annotations

from urllib.parse import quote

from aiogram.types import (
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder

from config import settings


BOT_LINK = f"https://t.me/{settings.bot_username}"


# ─────────────────────────────────────────────────────────────
# Reply-клавиатура (ЛС)
# ─────────────────────────────────────────────────────────────
def main_reply_kb() -> ReplyKeyboardMarkup:
    kb = ReplyKeyboardBuilder()
    kb.row(
        KeyboardButton(text="🧠 Режим ИИ"),
        KeyboardButton(text="💎 Баланс и тарифы"),
    )
    kb.row(
        KeyboardButton(text="🧹 Очистить диалог"),
        KeyboardButton(text="👥 Реферальная программа"),
    )
    kb.row(
        KeyboardButton(text="ℹ️ Как пользоваться"),
    )
    return kb.as_markup(resize_keyboard=True, is_persistent=True)


# ─────────────────────────────────────────────────────────────
# Inline: «Попробовать в любом чате» (switch_inline_query)
# ─────────────────────────────────────────────────────────────
def try_inline_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(
        text="✨ Попробовать в любом чате",
        switch_inline_query="",
        style="primary",
    )
    return kb.as_markup()


# ─────────────────────────────────────────────────────────────
# Inline: поделиться реферальной ссылкой
# ─────────────────────────────────────────────────────────────
def referral_share_kb(ref_link: str) -> InlineKeyboardMarkup:
    share_text = (
        "🔥 Попробуй Пропись — умный ИИ (GPT и Claude) прямо в любом чате Telegram без добавления!\n"
        "По моей ссылке тебе сразу дадут +4 бонусных кредита 🎁"
    )
    share_url = (
        f"https://t.me/share/url?url={quote(ref_link, safe='')}"
        f"&text={quote(share_text, safe='')}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="📤 Отправить ссылку другу", url=share_url)
    return kb.as_markup()


# ─────────────────────────────────────────────────────────────
# Inline: выбор режима ИИ
# ─────────────────────────────────────────────────────────────
def mode_kb(current_mode: str) -> InlineKeyboardMarkup:
    fast_mark = "✅ " if current_mode == "fast" else ""
    pro_mark = "✅ " if current_mode == "pro" else ""

    kb = InlineKeyboardBuilder()
    kb.button(
        text=f"{fast_mark}⚡ Быстрый GPT + Поиск (4 кр.)",
        callback_data="mode:fast",
    )
    kb.button(
        text=f"{pro_mark}🚀 Умный Pro + Поиск (10 кр.)",
        callback_data="mode:pro",
    )
    kb.adjust(1)
    return kb.as_markup()


# ─────────────────────────────────────────────────────────────
# Inline: покупка пакетов Stars
# ─────────────────────────────────────────────────────────────
def buy_packages_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="⭐ 100 кредитов — 30 Stars", callback_data="buy:100")
    kb.button(text="🌟 350 кредитов — 80 Stars", callback_data="buy:350")
    kb.button(text="👑 1000 кредитов — 160 Stars", callback_data="buy:1000")
    kb.adjust(1)
    return kb.as_markup()


# ─────────────────────────────────────────────────────────────
# Inline: главное меню админки (без промокодов)
# ─────────────────────────────────────────────────────────────
def admin_main_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="📊 Статистика", callback_data="admin:stats")
    kb.button(text="👤 Найти пользователя", callback_data="admin:find_user")
    kb.button(text="📢 Рассылка", callback_data="admin:broadcast")
    kb.button(text="🛠 Техработы", callback_data="admin:maintenance")
    kb.button(text="🔝 Топ чатов", callback_data="admin:top_chats")
    kb.adjust(2, 2, 1)
    return kb.as_markup()


# ─────────────────────────────────────────────────────────────
# Inline: управление пользователем (админ)
# ─────────────────────────────────────────────────────────────
def admin_user_kb(
    user_id: int,
    is_banned: bool,
    has_pro: bool,
) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ 50 кредитов", callback_data=f"admin:add_credits:{user_id}:50")
    kb.button(text="➕ 200 кредитов", callback_data=f"admin:add_credits:{user_id}:200")
    kb.button(text="➖ 50 кредитов", callback_data=f"admin:sub_credits:{user_id}:50")
    kb.button(
        text=("✅ Разбанить" if is_banned else "🚫 Забанить"),
        callback_data=f"admin:toggle_ban:{user_id}",
    )
    kb.button(
        text=("💎 Снять Pro" if has_pro else "💎 Выдать Pro"),
        callback_data=f"admin:toggle_pro:{user_id}",
    )
    kb.button(text="⬅️ Назад в админку", callback_data="admin:main")
    kb.adjust(2, 2, 1, 1)
    return kb.as_markup()


# ─────────────────────────────────────────────────────────────
# Inline: подтверждение рассылки (админ)
# ─────────────────────────────────────────────────────────────
def admin_broadcast_confirm_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Отправить", callback_data="admin:broadcast_send")
    kb.button(text="❌ Отмена", callback_data="admin:main")
    kb.adjust(2)
    return kb.as_markup()


# ─────────────────────────────────────────────────────────────
# Inline: универсальная «Отмена» для FSM
# ─────────────────────────────────────────────────────────────
def cancel_kb(callback_data: str = "fsm:cancel") -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data=callback_data)
    return kb.as_markup()
