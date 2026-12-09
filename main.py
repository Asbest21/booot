from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats

from config import settings
from database import db
from middlewares import BanMiddleware, MaintenanceMiddleware, UserSyncMiddleware
from handlers import admin as admin_handlers
from handlers import chat as chat_handlers
from handlers import commands as commands_handlers
from handlers import payments as payments_handlers
from datetime import datetime, timezone
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("propis")


async def _set_bot_commands(bot: Bot) -> None:
    commands = [
        BotCommand(command="start", description="Запустить Пропись"),
        BotCommand(command="buy", description="Купить кредиты (Stars)"),
        BotCommand(command="help", description="Как пользоваться"),
        BotCommand(command="reset", description="Очистить диалог"),
        BotCommand(command="paysupport", description="Поддержка по платежам"),
    ]
    await bot.set_my_commands(
        commands=commands,
        scope=BotCommandScopeAllPrivateChats(),
    )


def _register_middlewares(dp: Dispatcher) -> None:
    dp.message.middleware(UserSyncMiddleware())
    dp.message.middleware(BanMiddleware())
    dp.message.middleware(MaintenanceMiddleware())

    dp.callback_query.middleware(UserSyncMiddleware())
    dp.callback_query.middleware(BanMiddleware())
    dp.callback_query.middleware(MaintenanceMiddleware())

    dp.inline_query.middleware(UserSyncMiddleware())
    dp.inline_query.middleware(BanMiddleware())
    dp.inline_query.middleware(MaintenanceMiddleware())

    dp.pre_checkout_query.middleware(UserSyncMiddleware())

async def _monthly_bonus_scheduler(bot: Bot) -> None:
    """Раз в сутки проверяет, нужно ли отправить ежемесячный бонус."""
    while True:
        try:
            current_month = datetime.now(timezone.utc).strftime("%Y-%m")
            users = await db.get_users_for_monthly_bonus(current_month)
            
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🎁 Забрать 3 запроса", callback_data="claim_monthly_bonus")]
            ])
            
            for user in users:
                try:
                    await bot.send_message(
                        chat_id=user["user_id"],
                        text="🌟 Наступил новый месяц!\n\n"
                             "Заберите свои 3 бесплатных запроса (только для ⚡ Быстрого GPT):",
                        reply_markup=kb
                    )
                    await db.mark_monthly_bonus_sent(user["user_id"], current_month)
                except Exception:
                    # Если бот заблокирован пользователем, просто ставим отметку
                    await db.mark_monthly_bonus_sent(user["user_id"], current_month)
                await asyncio.sleep(0.05)
                
        except Exception as e:
            logger.error(f"Ошибка в планировщике бонусов: {e}")
            
        # Ждем 24 часа
        await asyncio.sleep(86400)


def _register_routers(dp: Dispatcher) -> None:
    dp.include_router(admin_handlers.router)
    dp.include_router(payments_handlers.router)
    dp.include_router(commands_handlers.router)
    dp.include_router(chat_handlers.router)


async def main() -> None:
    logger.info("Инициализация базы данных…")
    await db.connect()

    # Прокси для Telegram API (замените порт/учётные данные при необходимости)
    session = AiohttpSession(
        proxy="http://happ-http:uYOJPOwdTSzW@127.0.0.1:10809"
    )

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=session,
    )

    dp = Dispatcher(storage=MemoryStorage())

    _register_middlewares(dp)
    _register_routers(dp)
    asyncio.create_task(_monthly_bonus_scheduler(bot))

    await _set_bot_commands(bot)

    async def on_shutdown() -> None:
        logger.info("Завершение работы: закрываю БД…")
        await db.close()

    dp.shutdown.register(on_shutdown)

    logger.info("Пропись запускается (polling)…")
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(
            bot,
            allowed_updates=[
                "message",
                "callback_query",
                "pre_checkout_query",
                "inline_query",
            ],
        )
    finally:
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Остановлено пользователем.")