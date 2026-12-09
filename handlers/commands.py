from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from datetime import datetime, timezone

from config import (
    COST_FAST_SEARCH,
    COST_PRO,
    FREE_REQUESTS_ON_START,
    FREE_REQUESTS_PER_MONTH,
    MODE_FAST,
    MODE_PRO,
    PRO_CONTEXT_EXTRA_COST,
    settings,
)

from database import db
from keyboards import (
    buy_packages_kb,
    cancel_kb,
    main_reply_kb,
    mode_kb,
    try_inline_kb,
)


logger = logging.getLogger(__name__)

router = Router(name="commands")


class PromoState(StatesGroup):
    waiting_code = State()


def _welcome_text(full_name: str, free_now: int) -> str:
    return (
        f"Я — <b>Пропись</b>, умный ассистент, который работает <b>в любом чате Telegram.</b> "
        f"🔥 Меня не нужно добавлять в чат. В любом диалоге набери "
        f"<code>@{settings.bot_username} 'твой вопрос'</code> — и я предложу ответ, который "
        f"можно отправить одним тапом.\n\n"
        f"🎁 <b>Бесплатно:</b> {FREE_REQUESTS_ON_START} запроса при первом входе "
        f"и {FREE_REQUESTS_PER_MONTH} запроса каждый месяц. "
        f"Сейчас у тебя: <b>{free_now}</b> бесплатных.\n\n"
        f"💡 <b>Что я умею:</b>\n"
        f"• ⚡ <b>Быстрый GPT-4</b> с доступом в интернет — {COST_FAST_SEARCH} кредита за запрос.\n"
        f"• 🚀 <b>Умный PRO Claude-sonnet-4-6</b> — {COST_PRO} кредитов за запрос.\n"
        f"💎 Кредиты покупаются за Telegram Stars — быстро и без карт.\n\n"
    )


@router.message(CommandStart(deep_link=True))
async def cmd_start_deeplink(
    message: Message, command: CommandObject, bot: Bot, state: FSMContext
) -> None:
    await state.clear()
    await _start_common(message, bot)
    payload = (command.args or "").strip().lower()
    if payload == "buy":
        await _send_buy_menu(message)


@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    await _start_common(message, bot)


async def _start_common(message: Message, bot: Bot) -> None:
    if message.from_user is None:
        return

    user_id = message.from_user.id
    await db.get_or_create_user(
        user_id,
        message.from_user.username,
        message.from_user.full_name or "друг",
    )
    free_now = await db.get_free_requests(user_id)

    await message.answer(
        _welcome_text(message.from_user.full_name or "друг", free_now),
        reply_markup=main_reply_kb(),
        parse_mode="HTML",
        disable_web_page_preview=True,
    )
    await message.answer(
        "✨ Нажми кнопку ниже, чтобы попробовать меня в любом чате:",
        reply_markup=try_inline_kb(),
    )


async def _send_buy_menu(message: Message) -> None:
    if message.from_user is None:
        return
    credits = await db.get_credits(message.from_user.id)
    free_left = await db.get_free_requests(message.from_user.id)
    await message.answer(
        f"💎 <b>Баланс и тарифы</b>\n\n"
        f"🎁 Бесплатных запросов: <b>{free_left}</b>\n"
        f"💰 Кредитов: <b>{credits}</b>\n\n"
        f"Выберите пакет:",
        reply_markup=buy_packages_kb(),
        parse_mode="HTML",
    )


# ─── Остальные обработчики (режим, промо, помощь и т.д.) без изменений ───
@router.message(F.text == "🧠 Режим ИИ")
async def btn_mode(message: Message) -> None:
    if message.from_user is None:
        return
    await db.get_or_create_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.full_name or "друг",
    )
    current = await db.get_mode(message.from_user.id)
    has_pro = await db.has_pro(message.from_user.id)
    free_left = await db.get_free_requests(message.from_user.id)
    text = (
        "🧠 <b>Выбор режима ИИ</b>\n\n"
        f"⚡ <b>Быстрый GPT + Поиск</b> — {COST_FAST_SEARCH} кредита/запрос\n"
        f"GPT-4o mini. Лёгкая модель с доступом в интернет: новости, погода, курсы, "
        f"короткие вопросы.\n"
        f"🚀 <b>Умный Pro + Поиск</b> — {COST_PRO} кредитов/запрос\n"
        f"Claude-sonnet-4-6. Мощная модель для сложных задач, кода и глубоких ответов.\n"
    )
    if not has_pro:
        text += (
            f"\n🔒 <i>Pro-режим открывается после первой покупки Telegram Stars.</i>"
        )
    text += f"\n🎁 Бесплатных запросов осталось: <b>{free_left}</b>"
    await message.answer(text, reply_markup=mode_kb(current), parse_mode="HTML")

@router.callback_query(F.data.startswith("mode:"))
async def cb_mode_select(callback: CallbackQuery) -> None:
    if callback.data is None or callback.from_user is None:
        await callback.answer()
        return
    mode = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id

    if mode == MODE_PRO:
        if not await db.has_pro(user_id):
            await callback.answer(
                "🔒 Pro-режим открывается после первой покупки Stars.\n"
                "Купите любой пакет кредитов — и Pro станет доступен.",
                show_alert=True,
            )
            return
    elif mode != MODE_FAST:
        await callback.answer("Неизвестный режим.", show_alert=True)
        return

    await db.set_mode(user_id, mode)
    try:
        await callback.message.edit_reply_markup(reply_markup=mode_kb(mode))
    except Exception:
        pass
    label = "⚡ Быстрый GPT" if mode == MODE_FAST else "🚀 Умный Pro"
    await callback.answer(f"Режим переключён: {label}")


@router.message(F.text == "💎 Баланс и тарифы")
async def btn_balance(message: Message) -> None:
    await _send_buy_menu(message)


@router.message(F.text == "🧹 Очистить диалог")
async def btn_clear_dialog(message: Message) -> None:
    if message.from_user is None:
        return
    await db.clear_history(message.from_user.id)
    await message.answer("🧹 История диалога очищена. Начинаем с чистого листа!")


@router.message(F.text == "🎁 Промокод")
async def btn_promo(message: Message, state: FSMContext) -> None:
    await state.set_state(PromoState.waiting_code)
    await message.answer(
        "🎁 Отправьте промокод одним сообщением. Например: <code>PROPIS-2025</code>",
        reply_markup=cancel_kb("promo:cancel"),
        parse_mode="HTML",
    )


@router.message(PromoState.waiting_code)
async def promo_code_input(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not message.text:
        return
    code = message.text.strip()
    if not code:
        await message.answer("Пустой промокод. Попробуйте ещё раз.")
        return
    success, reason, credits = await db.activate_promocode(message.from_user.id, code)
    await state.clear()
    if success:
        new_balance = await db.get_credits(message.from_user.id)
        await message.answer(
            f"✅ Промокод активирован!\n"
            f"Начислено: <b>+{credits}</b> кредитов.\n"
            f"💰 Баланс: <b>{new_balance}</b>.",
            parse_mode="HTML",
        )
        return
    if reason == "not_found":
        await message.answer("❌ Такой промокод не найден.")
    elif reason == "exhausted":
        await message.answer("❌ У промокода закончились активации.")
    elif reason == "already_used":
        await message.answer("❌ Вы уже активировали этот промокод.")
    else:
        await message.answer("❌ Не удалось активировать промокод.")


@router.callback_query(F.data == "promo:cancel")
async def promo_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.answer("Отменено")
    await callback.message.answer(
        "Ок, отменили. Чем ещё помочь?", reply_markup=main_reply_kb()
    )


@router.message(F.text == "ℹ️ Как пользоваться")
async def btn_help(message: Message) -> None:
    text = (
        "ℹ️ <b>Как пользоваться Прописью</b>\n\n"
        "🌟 <b>В любом чате Telegram</b>\n"
        f"Меня <b>не нужно добавлять в группу</b>. Просто набери в строке ввода:\n"
        f"<code>@{settings.bot_username} какая погода в Москве?</code>\n"
        f"Сверху появится карточка с ответом — нажми, и он отправится в чат.\n"
        f"Так же можешь общать прямо тут, с ботом.\n\n"
        "📝 <b>В личных сообщениях</b>\n"
        f"• ⚡ Быстрый GPT + Поиск — {COST_FAST_SEARCH} кредита\n"
        f"• 🚀 Умный Pro + Поиск — {COST_PRO} кредитов (плюс доплата за длинный контекст)\n"
        "• Пополнение через Telegram Stars — кнопка «💎 Баланс и тарифы»\n"
        "🧹 <b>Прочее</b>\n"
        "• «🧹 Очистить диалог» — сбросить контекст\n"
        "• «🧠 Режим ИИ» — переключить модель"
    )
    await message.answer(text, parse_mode="HTML", disable_web_page_preview=True)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await btn_help(message)


@router.message(Command("paysupport"))
async def cmd_paysupport(message: Message) -> None:
    await message.answer(
        "💳 <b>Поддержка по платежам</b>\n\n"
        "Все покупки в боте «Пропись» проходят через Telegram Stars.\n"
        "Если возникли проблемы — напишите администратору: "
        f"<code>{settings.admin_id}</code>\n\n"
        "Укажите: ваш Telegram ID, время платежа и сумму.",
        parse_mode="HTML",
    )


@router.message(Command("reset"))
async def cmd_reset(message: Message) -> None:
    if message.from_user is None:
        return
    await db.clear_history(message.from_user.id)
    await message.answer("🧹 История диалога очищена.")


@router.message(F.text.startswith("/"))
async def unknown_command(message: Message) -> None:
    if message.chat.type != "private":
        return
    await message.answer(
        "🤔 Неизвестная команда. Используйте кнопки ниже или отправьте вопрос.",
        reply_markup=main_reply_kb(),
    )

# handlers/commands.py

@router.callback_query(F.data == "claim_monthly_bonus")
async def cb_claim_monthly_bonus(callback: CallbackQuery) -> None:
    if callback.from_user is None:
        return
    
    user_id = callback.from_user.id
    
    # Проверяем, не забрал ли он уже (на случай двойного клика)
    row = await db.get_user(user_id)
    current_month = datetime.now(timezone.utc).strftime("%Y-%m")
    
    if row and row["free_reset_month"] == current_month:
        await callback.answer("Вы уже забрали бесплатные запросы в этом месяце!", show_alert=True)
        return

    # Начисляем 3 бесплатных запроса (строго 3, не плюсуем)
    await db._execute(
        "UPDATE users SET free_requests_left = 3, free_reset_month = ? WHERE user_id = ?",
        (current_month, user_id)
    )
    
    # Редактируем сообщение, убирая кнопку
    try:
        await callback.message.edit_text(
            "✅ Вы успешно забрали 3 бесплатных запроса на этот месяц!\n"
            "Они работают только в режиме ⚡ Быстрый GPT.",
            reply_markup=None
        )
    except Exception:
        pass
        
    await callback.answer("🎁 +3 бесплатных запроса!")