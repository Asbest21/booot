from __future__ import annotations

import logging
from datetime import datetime, timezone

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import (
    COST_FAST_SEARCH,
    COST_PRO,
    FREE_REQUESTS_ON_START,
    FREE_REQUESTS_PER_MONTH,
    MODE_FAST,
    MODE_PRO,
    settings,
)
from database import db
from keyboards import (
    buy_packages_kb,
    main_reply_kb,
    mode_kb,
    referral_share_kb,
    try_inline_kb,
)

logger = logging.getLogger(__name__)

router = Router(name="commands")

REFERRAL_WELCOME_BONUS = 4
REFERRAL_PURCHASE_BONUS = 4


def _welcome_text(full_name: str, free_now: int, ref_bonus_granted: bool = False) -> str:
    bonus_line = (
        f"🎉 <b>Бонус по приглашению:</b> тебе начислено <b>+{REFERRAL_WELCOME_BONUS} кредита</b>!\n\n"
        if ref_bonus_granted
        else ""
    )
    return (
        f"Я — <b>Пропись</b>, умный ассистент, который работает <b>в любом чате Telegram.</b> "
        f"🔥 Меня не нужно добавлять в чат. В любом диалоге набери "
        f"<code>@{settings.bot_username} 'твой вопрос'</code> — и я предложу ответ, который "
        f"можно отправить одним тапом.\n\n"
        f"{bonus_line}"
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
    if message.from_user is None:
        return

    user_id = message.from_user.id
    await db.get_or_create_user(
        user_id,
        message.from_user.username,
        message.from_user.full_name or "друг",
    )

    payload = (command.args or "").strip()
    ref_bonus_granted = False

    if payload.startswith("ref_"):
        ref_str = payload[4:]
        if ref_str.isdigit():
            referrer_id = int(ref_str)
            bound = await db.bind_referral(
                user_id=user_id,
                referrer_id=referrer_id,
                welcome_bonus=REFERRAL_WELCOME_BONUS,
            )
            if bound:
                ref_bonus_granted = True
                try:
                    await bot.send_message(
                        chat_id=referrer_id,
                        text=(
                            "👥 <b>Новый реферал!</b>\n\n"
                            "По вашей ссылке зарегистрировался новый пользователь.\n"
                            f"За каждую его покупку вы будете получать <b>+{REFERRAL_PURCHASE_BONUS} кредита</b>!"
                        ),
                        parse_mode="HTML",
                    )
                except Exception:
                    pass

    await _start_common(message, bot, ref_bonus_granted=ref_bonus_granted)

    if payload.lower() == "buy":
        await _send_buy_menu(message)


@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    await _start_common(message, bot, ref_bonus_granted=False)


async def _start_common(
    message: Message, bot: Bot, ref_bonus_granted: bool = False
) -> None:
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
        _welcome_text(
            message.from_user.full_name or "друг",
            free_now,
            ref_bonus_granted=ref_bonus_granted,
        ),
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
@router.message(F.text == "👥 Реферальная программа")
async def btn_referral(message: Message) -> None:
    if message.from_user is None:
        return

    user_id = message.from_user.id
    await db.get_or_create_user(
        user_id,
        message.from_user.username,
        message.from_user.full_name or "друг",
    )

    invited_count, earned_credits = await db.get_referral_stats(user_id)
    ref_link = "https://" + f"t.me/{settings.bot_username}?start=ref_{user_id}"


    text = (
        "👥 <b>Реферальная программа</b>\n\n"
        "Приглашайте друзей в «Пропись» и зарабатывайте кредиты на запросы к ИИ:\n\n"
        f"🎁 <b>Другу:</b> +{REFERRAL_WELCOME_BONUS} кредита сразу при запуске бота по вашей ссылке.\n"
        f"💎 <b>Вам:</b> +{REFERRAL_PURCHASE_BONUS} кредита за <b>каждую</b> покупку приглашённого друга.\n\n"
        f"📊 <b>Ваша статистика:</b>\n"
        f"• Приглашено друзей: <b>{invited_count}</b>\n"
        f"• Заработано кредитов: <b>{earned_credits}</b>\n\n"
        f"🔗 <b>Ваша реферальная ссылка (нажмите, чтобы скопировать):</b>\n"
        f"<code>{ref_link}</code>"
    )

    await message.answer(
        text,
        reply_markup=referral_share_kb(ref_link),
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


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


@router.message(F.text == "ℹ️ Как пользоваться")
async def btn_help(message: Message) -> None:
    text = (
        "ℹ️ <b>Как пользоваться Прописью</b>\n\n"
        "🌟 <b>В любом чате Telegram</b>\n"
        f"Меня <b>не нужно добавлять в группу</b>. Просто набери в строке ввода:\n"
        f"<code>@{settings.bot_username} какая погода в Москве?</code>\n"
        f"Сверху появится карточка с ответом — нажми, и он отправится в чат.\n"
        f"Так же можешь общаться прямо тут, с ботом.\n\n"
        "📝 <b>В личных сообщениях</b>\n"
        f"• ⚡ Быстрый GPT + Поиск — {COST_FAST_SEARCH} кредита\n"
        f"• 🚀 Умный Pro + Поиск — {COST_PRO} кредитов (плюс доплата за длинный контекст)\n"
        "• Пополнение через Telegram Stars — кнопка «💎 Баланс и тарифы»\n"
        "🧹 <b>Прочее</b>\n"
        "• «🧹 Очистить диалог» — сбросить контекст\n"
        "• «🧠 Режим ИИ» — переключить модель\n"
        "• «👥 Реферальная программа» — пригласить друга и получить бонусы"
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
        f"@propissupport\n\n"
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


@router.callback_query(F.data == "claim_monthly_bonus")
async def cb_claim_monthly_bonus(callback: CallbackQuery) -> None:
    if callback.from_user is None:
        return

    user_id = callback.from_user.id
    row = await db.get_user(user_id)
    current_month = datetime.now(timezone.utc).strftime("%Y-%m")

    if row and row["free_reset_month"] == current_month:
        await callback.answer("Вы уже забрали бесплатные запросы в этом месяце!", show_alert=True)
        return

    await db._execute(
        "UPDATE users SET free_requests_left = 3, free_reset_month = ? WHERE user_id = ?",
        (current_month, user_id),
    )

    try:
        await callback.message.edit_text(
            "✅ Вы успешно забрали 3 бесплатных запроса на этот месяц!\n"
            "Они работают только в режиме ⚡ Быстрый GPT.",
            reply_markup=None,
        )
    except Exception:
        pass

    await callback.answer("🎁 +3 бесплатных запроса!")
