from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from config import settings
from database import db
from keyboards import (
    admin_broadcast_confirm_kb,
    admin_main_kb,
    admin_promo_menu_kb,
    admin_user_kb,
    cancel_kb,
)


logger = logging.getLogger(__name__)

router = Router(name="admin")

ADMIN_ID = settings.admin_id


# ─────────────────────────────────────────────────────────────
# FSM-состояния
# ─────────────────────────────────────────────────────────────
class AdminFindUser(StatesGroup):
    waiting_query = State()


class AdminChangeCredits(StatesGroup):
    waiting_amount = State()


class AdminBroadcast(StatesGroup):
    waiting_content = State()
    waiting_confirm = State()


class AdminCreatePromo(StatesGroup):
    waiting_code = State()
    waiting_credits = State()
    waiting_max_uses = State()


# ─────────────────────────────────────────────────────────────
# Guard: только админ
# ─────────────────────────────────────────────────────────────
def _is_admin(user_id: int | None) -> bool:
    return user_id == ADMIN_ID


# ─────────────────────────────────────────────────────────────
# /admin
# ─────────────────────────────────────────────────────────────
@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer(
        "🛠 <b>Админ-панель «Пропись»</b>\n\nВыберите раздел:",
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "admin:main")
async def cb_admin_main(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.clear()
    try:
        await callback.message.edit_text(
            "🛠 <b>Админ-панель «Пропись»</b>\n\nВыберите раздел:",
            reply_markup=admin_main_kb(),
            parse_mode="HTML",
        )
    except Exception:
        await callback.message.answer(
            "🛠 <b>Админ-панель «Пропись»</b>\n\nВыберите раздел:",
            reply_markup=admin_main_kb(),
            parse_mode="HTML",
        )
    await callback.answer()


# ─────────────────────────────────────────────────────────────
# Утилита для безопасного edit/callback
# ─────────────────────────────────────────────────────────────
async def _safe_edit(callback: CallbackQuery, text: str, **kwargs) -> None:
    try:
        await callback.message.edit_text(text, **kwargs)
    except Exception:
        await callback.message.answer(text, **kwargs)


# ═════════════════════════════════════════════════════════════
# 📊 СТАТИСТИКА
# ═════════════════════════════════════════════════════════════
@router.callback_query(F.data == "admin:stats")
async def cb_admin_stats(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return

    stats = await db.stats()

    # Данные за 24ч по Stars и новым юзерам
    since_iso = (datetime.utcnow() - timedelta(hours=24)).isoformat(timespec="seconds")

    new_24h_row = await db._fetchone(
        "SELECT COUNT(*) AS c FROM users WHERE created_at >= ?",
        (since_iso,),
    )
    new_24h = int(new_24h_row["c"]) if new_24h_row else 0

    stars_24h_row = await db._fetchone(
        "SELECT COALESCE(SUM(stars_amount), 0) AS s FROM transactions WHERE created_at >= ?",
        (since_iso,),
    )
    stars_24h = int(stars_24h_row["s"]) if stars_24h_row else 0

    top_chats = await db.top_chats(limit=5)

    chat_lines: list[str] = []
    if top_chats:
        for i, row in enumerate(top_chats, start=1):
            chat_lines.append(f"{i}. <code>{row['chat_id']}</code> — {row['messages']} сообщ.")
    else:
        chat_lines.append("— пока нет данных —")

    text = (
        "📊 <b>Статистика «Пропись»</b>\n\n"
        f"👥 Всего пользователей: <b>{stats['total_users']}</b>\n"
        f"🆕 Новых за 24ч: <b>{new_24h}</b>\n"
        f"🔥 Активных за 24ч: <b>{stats['active_24h']}</b>\n"
        f"🚫 Забанено: <b>{stats['banned_users']}</b>\n\n"
        f"💰 Заработано Stars за 24ч: <b>{stars_24h}</b> ⭐\n"
        f"💰 Заработано Stars всего: <b>{stats['total_stars_income']}</b> ⭐\n"
        f"💳 Продано кредитов: <b>{stats['total_credits_sold']}</b>\n"
        f"🧾 Транзакций: <b>{stats['total_transactions']}</b>\n"
        f"💬 Сообщений обработано: <b>{stats['total_messages']}</b>\n\n"
        f"🔝 <b>Топ-5 чатов по активности:</b>\n"
        + "\n".join(chat_lines)
    )

    try:
        await callback.message.edit_text(
            text,
            reply_markup=admin_main_kb(),
            parse_mode="HTML",
        )
    except Exception:
        await callback.message.answer(
            text,
            reply_markup=admin_main_kb(),
            parse_mode="HTML",
        )
    await callback.answer()


# ═════════════════════════════════════════════════════════════
# 👤 УПРАВЛЕНИЕ ЮЗЕРОМ
# ═════════════════════════════════════════════════════════════
@router.callback_query(F.data == "admin:find_user")
async def cb_admin_find_user(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return

    await state.set_state(AdminFindUser.waiting_query)
    await _safe_edit(
        callback,
        "👤 <b>Управление пользователем</b>\n\n"
        "Отправьте <code>user_id</code> или <code>@username</code>:",
        reply_markup=cancel_kb("admin:main"),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(AdminFindUser.waiting_query)
async def admin_find_user_input(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_admin(message.from_user.id):
        return
    if not message.text:
        await message.answer("Пришлите текст.")
        return

    query = message.text.strip()
    row = None

    if query.lstrip("-").isdigit():
        row = await db.get_user(int(query))
    else:
        uname = query.lstrip("@")
        row = await db._fetchone(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE",
            (uname,),
        )

    if row is None:
        await message.answer(
            "❌ Пользователь не найден. Попробуйте ещё раз или нажмите «Отмена».",
            reply_markup=cancel_kb("admin:main"),
        )
        return

    await state.clear()
    await _send_user_card(message, row)


async def _send_user_card(target: Message, row) -> None:
    user_id = int(row["user_id"])
    username = row["username"] or "—"
    full_name = row["full_name"] or "—"
    credits = int(row["credits"])
    spent = int(row["total_spent_credits"])
    stars = int(row["total_stars_paid"])
    has_pro = bool(row["has_pro"])
    banned = bool(row["is_banned"])
    mode = row["mode"]

    text = (
        f"👤 <b>Карточка пользователя</b>\n\n"
        f"ID: <code>{user_id}</code>\n"
        f"Username: @{username}\n"
        f"Имя: {full_name}\n\n"
        f"💰 Баланс: <b>{credits}</b> кредитов\n"
        f"📉 Потрачено кредитов: <b>{spent}</b>\n"
        f"⭐ Куплено Stars: <b>{stars}</b>\n"
        f"🧠 Режим: <b>{mode}</b>\n"
        f"🚀 Pro-доступ: <b>{'включён' if has_pro else 'выключен'}</b>\n"
        f"🚫 Статус: <b>{'забанен' if banned else 'активен'}</b>"
    )

    await target.answer(
        text,
        reply_markup=admin_user_kb(user_id, banned, has_pro),
        parse_mode="HTML",
    )


# ─── Кнопки управления юзером ───
@router.callback_query(F.data.startswith("admin:add_credits:"))
async def cb_admin_add_credits(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    _, _, user_id_s, amount_s = callback.data.split(":")
    user_id = int(user_id_s)
    amount = int(amount_s)
    await db.add_credits(user_id, amount)
    await callback.answer(f"➕ Начислено {amount} кредитов", show_alert=False)
    row = await db.get_user(user_id)
    if row:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await _send_user_card(callback.message, row)


@router.callback_query(F.data.startswith("admin:sub_credits:"))
async def cb_admin_sub_credits(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    _, _, user_id_s, amount_s = callback.data.split(":")
    user_id = int(user_id_s)
    amount = int(amount_s)
    current = await db.get_credits(user_id)
    if current < amount:
        await callback.answer("Недостаточно кредитов для списания.", show_alert=True)
        return
    await db.add_credits(user_id, -amount)
    await callback.answer(f"➖ Списано {amount} кредитов")
    row = await db.get_user(user_id)
    if row:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await _send_user_card(callback.message, row)


@router.callback_query(F.data.startswith("admin:toggle_ban:"))
async def cb_admin_toggle_ban(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    user_id = int(callback.data.split(":")[2])
    if user_id == ADMIN_ID:
        await callback.answer("Нельзя банить администратора.", show_alert=True)
        return
    row = await db.get_user(user_id)
    if row is None:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return
    new_state = not bool(row["is_banned"])
    await db.set_banned(user_id, new_state)
    await callback.answer("🚫 Забанен" if new_state else "✅ Разбанен")
    row = await db.get_user(user_id)
    if row:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await _send_user_card(callback.message, row)


@router.callback_query(F.data.startswith("admin:toggle_pro:"))
async def cb_admin_toggle_pro(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    user_id = int(callback.data.split(":")[2])
    row = await db.get_user(user_id)
    if row is None:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return
    new_state = not bool(row["has_pro"])
    await db.set_has_pro(user_id, new_state)
    await callback.answer("🚀 Pro включён" if new_state else "💤 Pro выключен")
    row = await db.get_user(user_id)
    if row:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await _send_user_card(callback.message, row)


# ═════════════════════════════════════════════════════════════
# 📢 РАССЫЛКА
# ═════════════════════════════════════════════════════════════
@router.callback_query(F.data == "admin:broadcast")
async def cb_admin_broadcast(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.set_state(AdminBroadcast.waiting_content)
    await _safe_edit(
        callback,
        "📢 <b>Рассылка</b>\n\n"
        "Отправьте текст или фото с подписью — я покажу предпросмотр.",
        reply_markup=cancel_kb("admin:main"),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(AdminBroadcast.waiting_content)
async def admin_broadcast_content(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_admin(message.from_user.id):
        return

    content_type = "text"
    text = message.text or message.caption or ""
    file_id: str | None = None
    parse_mode = "HTML"

    if message.photo:
        content_type = "photo"
        file_id = message.photo[-1].file_id
    elif not message.text:
        await message.answer(
            "❌ Поддерживается только текст или фото с подписью. Попробуйте снова.",
            reply_markup=cancel_kb("admin:main"),
        )
        return

    if not text.strip():
        await message.answer("❌ Пустое сообщение. Попробуйте снова.")
        return

    await state.update_data(
        content_type=content_type,
        text=text,
        file_id=file_id,
        parse_mode=parse_mode,
    )
    await state.set_state(AdminBroadcast.waiting_confirm)

    preview_header = "👀 <b>Предпросмотр рассылки:</b>\n\n"
    if content_type == "photo" and file_id:
        await message.answer_photo(
            photo=file_id,
            caption=preview_header + text,
            parse_mode=parse_mode,
            reply_markup=admin_broadcast_confirm_kb(),
        )
    else:
        await message.answer(
            preview_header + text,
            parse_mode=parse_mode,
            reply_markup=admin_broadcast_confirm_kb(),
        )


@router.callback_query(F.data == "admin:broadcast_send")
async def cb_admin_broadcast_send(
    callback: CallbackQuery, state: FSMContext, bot: Bot
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return

    data = await state.get_data()
    await state.clear()

    content_type = data.get("content_type", "text")
    text = data.get("text", "")
    file_id = data.get("file_id")
    parse_mode = data.get("parse_mode", "HTML")

    if not text:
        await callback.answer("Нет содержимого для рассылки.", show_alert=True)
        return

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    user_ids = await db.all_user_ids()
    total = len(user_ids)
    await callback.message.answer(f"📢 Рассылка запущена: {total} получателей…")

    sent = 0
    failed = 0

    for uid in user_ids:
        try:
            if content_type == "photo" and file_id:
                await bot.send_photo(
                    chat_id=uid,
                    photo=file_id,
                    caption=text,
                    parse_mode=parse_mode,
                )
            else:
                await bot.send_message(
                    chat_id=uid,
                    text=text,
                    parse_mode=parse_mode,
                )
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    report = (
        f"✅ <b>Рассылка завершена</b>\n\n"
        f"👥 Всего: {total}\n"
        f"✅ Доставлено: {sent}\n"
        f"❌ Не доставлено: {failed}"
    )
    try:
        await callback.message.answer(
            report,
            parse_mode="HTML",
            reply_markup=admin_main_kb(),
        )
    except Exception:
        logger.exception("Failed to send broadcast report")
    await callback.answer("Готово")


# ═════════════════════════════════════════════════════════════
# 🎁 ПРОМОКОДЫ
# ═════════════════════════════════════════════════════════════
@router.callback_query(F.data == "admin:promo_menu")
async def cb_admin_promo_menu(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.clear()
    await _safe_edit(
        callback,
        "🎁 <b>Промокоды</b>\n\nВыберите действие:",
        reply_markup=admin_promo_menu_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "admin:promo_create")
async def cb_admin_promo_create(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.set_state(AdminCreatePromo.waiting_code)
    await _safe_edit(
        callback,
        "🎁 <b>Создание промокода</b>\n\nШаг 1/3: отправьте код промокода "
        "(латиница/цифры, без пробелов):",
        reply_markup=cancel_kb("admin:promo_menu"),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(AdminCreatePromo.waiting_code)
async def admin_promo_code(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_admin(message.from_user.id):
        return
    if not message.text:
        await message.answer("Пришлите текстовый код.")
        return
    code = message.text.strip()
    if not code or " " in code or len(code) > 64:
        await message.answer(
            "❌ Код должен быть без пробелов и до 64 символов. Попробуйте ещё раз.",
            reply_markup=cancel_kb("admin:promo_menu"),
        )
        return

    existing = await db.get_promocode(code)
    if existing:
        await message.answer(
            "❌ Такой промокод уже существует. Отправьте другой код."
        )
        return

    await state.update_data(code=code)
    await state.set_state(AdminCreatePromo.waiting_credits)
    await message.answer(
        "Шаг 2/3: сколько кредитов начислять по промокоду?",
        reply_markup=cancel_kb("admin:promo_menu"),
    )


@router.message(AdminCreatePromo.waiting_credits)
async def admin_promo_credits(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_admin(message.from_user.id):
        return
    if not message.text or not message.text.strip().isdigit():
        await message.answer("❌ Введите положительное целое число кредитов.")
        return
    credits = int(message.text.strip())
    if credits <= 0 or credits > 100_000:
        await message.answer("❌ Кредитов должно быть от 1 до 100000.")
        return
    await state.update_data(credits=credits)
    await state.set_state(AdminCreatePromo.waiting_max_uses)
    await message.answer(
        "Шаг 3/3: лимит использований?",
        reply_markup=cancel_kb("admin:promo_menu"),
    )


@router.message(AdminCreatePromo.waiting_max_uses)
async def admin_promo_max_uses(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_admin(message.from_user.id):
        return
    if not message.text or not message.text.strip().isdigit():
        await message.answer("❌ Введите положительное целое число использований.")
        return
    max_uses = int(message.text.strip())
    if max_uses <= 0 or max_uses > 1_000_000:
        await message.answer("❌ Лимит должен быть от 1 до 1 000 000.")
        return

    data = await state.get_data()
    await state.clear()

    code = data.get("code", "")
    credits = int(data.get("credits", 0))

    ok = await db.create_promocode(code, credits, max_uses)
    if not ok:
        await message.answer(
            "❌ Не удалось создать промокод. Возможно, он уже существует.",
            reply_markup=admin_main_kb(),
        )
        return

    await message.answer(
        f"✅ <b>Промокод создан</b>\n\n"
        f"Код: <code>{code}</code>\n"
        f"Кредитов: <b>{credits}</b>\n"
        f"Лимит: <b>{max_uses}</b>",
        parse_mode="HTML",
        reply_markup=admin_main_kb(),
    )


@router.callback_query(F.data == "admin:promo_list")
async def cb_admin_promo_list(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return

    promos = await db.list_promocodes()
    if not promos:
        text = "🎁 <b>Промокоды</b>\n\nПока нет ни одного промокода."
    else:
        lines = ["🎁 <b>Промокоды</b>\n"]
        for p in promos:
            lines.append(
                f"• <code>{p['code']}</code> — {p['credits']} кр., "
                f"использован {p['used_count']}/{p['max_uses']}"
            )
        text = "\n".join(lines)

    await _safe_edit(
        callback,
        text,
        reply_markup=admin_promo_menu_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


# ═════════════════════════════════════════════════════════════
# 🛠 ТЕХРАБОТЫ
# ═════════════════════════════════════════════════════════════
@router.callback_query(F.data == "admin:maintenance")
async def cb_admin_maintenance(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return

    current = await db.is_maintenance()
    new_state = not current
    await db.set_maintenance(new_state)

    status = "ВКЛ" if new_state else "ВЫКЛ"
    await callback.answer(f"🛠 Техработы: {status}", show_alert=True)

    await _safe_edit(
        callback,
        f"🛠 <b>Техработы</b>\n\nТекущий статус: <b>{status}</b>\n"
        f"{'Бот отвечает только администратору.' if new_state else 'Бот снова доступен всем.'}",
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )


# ═════════════════════════════════════════════════════════════
# 🔝 ТОП ЧАТОВ (отдельная кнопка)
# ═════════════════════════════════════════════════════════════
@router.callback_query(F.data == "admin:top_chats")
async def cb_admin_top_chats(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return

    rows = await db.top_chats(limit=10)
    if not rows:
        text = "🔝 <b>Топ чатов</b>\n\nПока нет данных."
    else:
        lines = ["🔝 <b>Топ-10 чатов по активности</b>\n"]
        for i, r in enumerate(rows, start=1):
            lines.append(f"{i}. <code>{r['chat_id']}</code> — {r['messages']} сообщ.")
        text = "\n".join(lines)

    await _safe_edit(
        callback,
        text,
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


# ═════════════════════════════════════════════════════════════
# Универсальная отмена FSM
# ═════════════════════════════════════════════════════════════
@router.callback_query(F.data == "fsm:cancel")
async def cb_fsm_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.clear()
    await _safe_edit(
        callback,
        "🛠 <b>Админ-панель «Пропись»</b>\n\nВыберите раздел:",
        reply_markup=admin_main_kb(),
        parse_mode="HTML",
    )
    await callback.answer("Отменено")