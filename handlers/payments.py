from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

from config import FREE_REQUESTS_ON_START, FREE_REQUESTS_PER_MONTH, STARS_PACKAGES
from database import db
from keyboards import buy_packages_kb


logger = logging.getLogger(__name__)

router = Router(name="payments")


# ─────────────────────────────────────────────────────────────
# Вспомогательные
# ─────────────────────────────────────────────────────────────
def _find_package(credits: int) -> tuple[int, int, str] | None:
    for pkg_credits, pkg_stars, title in STARS_PACKAGES:
        if pkg_credits == credits:
            return pkg_credits, pkg_stars, title
    return None


def _packages_text(credits: int, free_left: int) -> str:
    lines = ["💎 <b>Баланс и тарифы</b>\n"]
    lines.append("🔥 Акция запуска: -50% на все пакеты для первых 100 пользователей!")
    lines.append("")
    
    # 1. Баланс
    lines.append(f"💰 Ваш баланс: <b>{credits}</b> кредитов.")
    if free_left > 0:
        lines.append(f"🎁 Бесплатных запросов осталось: <b>{free_left}</b>")
    else:
        lines.append("🎁 Бесплатные запросы исчерпаны.")
    lines.append("")
     
    # 2. Быстрый GPT
    lines.append(f"⚡ <b>Быстрый GPT + Поиск</b> — 4 кредита/запрос")
    lines.append("GPT-4o mini. Лёгкая модель с доступом в интернет: новости, погода, курсы.")
    lines.append("")
    
    # 3. Умный Pro
    lines.append(f"🚀 <b>Умный Pro + Поиск</b> — 10 кредитов/запрос")
    lines.append("Claude-sonnet-4-6. Мощная модель для сложных задач, кода и глубоких ответов.")
    lines.append("")
    
    
    # 5. Призыв к действию
    lines.append("👇 Выберите пакет кредитов:")
    
    return "\n".join(lines)

# ─────────────────────────────────────────────────────────────
# Показать раздел «Баланс и тарифы»
# ─────────────────────────────────────────────────────────────
@router.message(F.text == "💎 Баланс и тарифы")
async def show_balance(message: Message) -> None:
    if message.from_user is None:
        return
    credits = await db.get_credits(message.from_user.id)
    free_left = await db.get_free_requests(message.from_user.id)
    
    text = _packages_text(credits, free_left)  # <--- Должно быть так
    await message.answer(text, reply_markup=buy_packages_kb(), parse_mode="HTML")


@router.message(Command("buy"))
async def cmd_buy(message: Message) -> None:
    if message.from_user is None:
        return
    credits = await db.get_credits(message.from_user.id)
    free_left = await db.get_free_requests(message.from_user.id)
    
    text = _packages_text(credits, free_left)  # <--- Должно быть так
    await message.answer(text, reply_markup=buy_packages_kb(), parse_mode="HTML")

# Выбор пакета -> отправка инвойса Stars
# ─────────────────────────────────────────────────────────────
@router.callback_query(F.data.startswith("buy:"))
async def process_buy_callback(callback: CallbackQuery) -> None:
    if callback.data is None or callback.from_user is None:
        await callback.answer()
        return

    try:
        credits = int(callback.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Некорректный пакет.", show_alert=True)
        return

    package = _find_package(credits)
    if package is None:
        await callback.answer("Такой пакет не найден.", show_alert=True)
        return

    pkg_credits, pkg_stars, title = package
    payload = f"credits:{pkg_credits}"

    try:
        await callback.message.answer_invoice(
            title=f"Пакет «{title}»",
            description=f"Начисление {pkg_credits} кредитов в боте «Пропись».",
            payload=payload,
            provider_token="",  # для Stars обязательно пустая строка
            currency="XTR",
            prices=[LabeledPrice(label=f"{pkg_credits} кредитов", amount=pkg_stars)],
        )
    except Exception:
        logger.exception("Failed to send Stars invoice")
        await callback.answer("Не удалось создать счёт. Попробуйте позже.", show_alert=True)
        return

    await callback.answer()


# ─────────────────────────────────────────────────────────────
# pre_checkout_query — обязательный ответ <10 сек
# ─────────────────────────────────────────────────────────────
@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout: PreCheckoutQuery) -> None:
    payload = pre_checkout.invoice_payload or ""
    if not payload.startswith("credits:"):
        await pre_checkout.answer(ok=False, error_message="Неизвестный товар.")
        return

    try:
        credits = int(payload.split(":", 1)[1])
    except (IndexError, ValueError):
        await pre_checkout.answer(ok=False, error_message="Неверный payload.")
        return

    if _find_package(credits) is None:
        await pre_checkout.answer(ok=False, error_message="Пакет недоступен.")
        return

    await pre_checkout.answer(ok=True)


# ─────────────────────────────────────────────────────────────
# successful_payment — начисление кредитов
# ─────────────────────────────────────────────────────────────
@router.message(F.successful_payment)
async def process_successful_payment(message: Message) -> None:
    if message.from_user is None or message.successful_payment is None:
        return

    payment = message.successful_payment
    payload = payment.invoice_payload or ""

    try:
        credits = int(payload.split(":", 1)[1])
    except (IndexError, ValueError):
        logger.error("Invalid successful_payment payload: %r", payload)
        await message.answer(
            "⚠️ Платёж получен, но пакет не распознан. Напишите администратору."
        )
        return

    package = _find_package(credits)
    if package is None:
        logger.error("Unknown package in payment: %s", credits)
        await message.answer(
            "⚠️ Платёж получен, но пакет не распознан. Напишите администратору."
        )
        return

    _, pkg_stars, title = package
    user_id = message.from_user.id
    stars_paid = payment.total_amount

    await db.add_credits(user_id, credits)
    await db.add_stars_paid(user_id, stars_paid)
    await db.add_transaction(
        user_id=user_id,
        stars_amount=stars_paid,
        credits_amount=credits,
        payload=payload,
    )

    await db.set_has_pro(user_id, True)

    referrer_id = await db.get_referrer_id(user_id)
    if referrer_id:
        ref_bonus = 4
        await db.reward_referrer_for_purchase(referrer_id, bonus=ref_bonus)
        try:
            ref_balance = await db.get_credits(referrer_id)
            await message.bot.send_message(
                chat_id=referrer_id,
                text=(
                    f"💎 <b>Реферальный бонус!</b>\n\n"
                    f"Ваш реферал совершил покупку.\n"
                    f"Вам начислено: <b>+{ref_bonus} кредита</b>!\n"
                    f"💰 Ваш баланс: <b>{ref_balance}</b> кредитов."
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass

    new_balance = await db.get_credits(user_id)

    text = (
        f"🎉 <b>Спасибо за покупку!</b>\n\n"
        f"Пакет: <b>{title}</b>\n"
        f"Зачислено: <b>+{credits}</b> кредитов\n"
        f"Оплачено: <b>{stars_paid}</b> ⭐\n\n"
        f"💰 Ваш баланс: <b>{new_balance}</b> кредитов.\n"
        f"🚀 Pro-режим активирован автоматически — приятного общения!"
    )
    try:
        await message.answer(text, parse_mode="HTML")
    except Exception:
        logger.exception("Failed to send payment confirmation")
