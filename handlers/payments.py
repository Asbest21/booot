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
