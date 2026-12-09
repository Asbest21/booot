from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import (
    CallbackQuery,
    Message,
    TelegramObject,
    Update,
    User,
)

from config import settings
from database import db


ADMIN_ID = settings.admin_id


# ─────────────────────────────────────────────────────────────
# Middleware регистрации / обновления профиля + активность
# ─────────────────────────────────────────────────────────────
class UserSyncMiddleware(BaseMiddleware):
    """
    Для любого апдейта с Telegram-пользователем:
      • достаёт/создаёт запись в БД,
      • обновляет username, full_name, last_active.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user: User | None = data.get("event_from_user")
        if tg_user is not None and not tg_user.is_bot:
            username = tg_user.username
            full_name = tg_user.full_name or username or f"id{tg_user.id}"
            try:
                await db.get_or_create_user(
                    user_id=tg_user.id,
                    username=username,
                    full_name=full_name,
                )
                await db.touch_user(tg_user.id)
            except Exception:
                # Никогда не ломаем апдейт из-за БД
                pass
        return await handler(event, data)


# ─────────────────────────────────────────────────────────────
# Проверка бана
# ─────────────────────────────────────────────────────────────
class BanMiddleware(BaseMiddleware):
    """
    Если пользователь забанен:
      • в ЛС — отвечаем «Ваш доступ к боту ограничен»,
      • в группах — молча игнорируем,
      • админа (ADMIN_ID) не блокируем никогда.
    """

    BAN_TEXT = "🚫 Ваш доступ к боту ограничен."

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user: User | None = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)

        if tg_user.id == ADMIN_ID:
            return await handler(event, data)

        try:
            banned = await db.is_banned(tg_user.id)
        except Exception:
            banned = False

        if not banned:
            return await handler(event, data)

        # Забанен — обрабатываем по типу чата
        chat = data.get("event_chat")
        chat_type = getattr(chat, "type", None)

        if chat_type == ChatType.PRIVATE:
            await self._reply_private(event, self.BAN_TEXT)
        # В группах / каналах — молчим
        return None

    @staticmethod
    async def _reply_private(event: TelegramObject, text: str) -> None:
        if isinstance(event, Message):
            try:
                await event.answer(text)
            except Exception:
                pass
        elif isinstance(event, CallbackQuery):
            try:
                await event.answer(text, show_alert=True)
            except Exception:
                pass
        elif isinstance(event, Update):
            # fallback для вложенных событий
            if event.message:
                try:
                    await event.message.answer(text)
                except Exception:
                    pass
            elif event.callback_query:
                try:
                    await event.callback_query.answer(text, show_alert=True)
                except Exception:
                    pass


# ─────────────────────────────────────────────────────────────
# Проверка режима техработ
# ─────────────────────────────────────────────────────────────
class MaintenanceMiddleware(BaseMiddleware):
    """
    Если включён maintenance_mode:
      • в ЛС — сообщаем о техработах,
      • в группах — молчим,
      • админа (ADMIN_ID) пропускаем.
    """

    MAINTENANCE_TEXT = "🛠 Пропись на техническом обновлении, скоро вернёмся!"

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user: User | None = data.get("event_from_user")
        if tg_user is not None and tg_user.id == ADMIN_ID:
            return await handler(event, data)

        try:
            maintenance = await db.is_maintenance()
        except Exception:
            maintenance = False

        if not maintenance:
            return await handler(event, data)

        chat = data.get("event_chat")
        chat_type = getattr(chat, "type", None)

        if chat_type == ChatType.PRIVATE:
            await self._reply_private(event, self.MAINTENANCE_TEXT)
        return None

    @staticmethod
    async def _reply_private(event: TelegramObject, text: str) -> None:
        if isinstance(event, Message):
            try:
                await event.answer(text)
            except Exception:
                pass
        elif isinstance(event, CallbackQuery):
            try:
                await event.answer(text, show_alert=True)
            except Exception:
                pass
        elif isinstance(event, Update):
            if event.message:
                try:
                    await event.message.answer(text)
                except Exception:
                    pass
            elif event.callback_query:
                try:
                    await event.callback_query.answer(text, show_alert=True)
                except Exception:
                    pass