from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from aiogram import F, Router
from aiogram.enums import ChatAction, ChatType
from aiogram.types import (
    CallbackQuery,
    InlineQuery,
    InlineQueryResultArticle,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputTextMessageContent,
    Message,
)

from config import (
    COST_FAST_PLAIN,
    COST_FAST_SEARCH,
    COST_PRO,
    MAX_INPUT_CHARS,
    MODE_FAST,
    MODE_PRO,
    PRO_CONTEXT_EXTRA_COST,
    PRO_CONTEXT_FREE_TOKENS,
    settings,
) 

from database import db
from services.ai_service import (
    AIServiceError,
    AIServiceRateLimited,
    AIServiceUnavailable,
    ai_service,
)


logger = logging.getLogger(__name__)

router = Router(name="chat")

BOT_USERNAME = settings.bot_username
HISTORY_LIMIT_PRIVATE = 10
MAX_TG_MESSAGE = 4000
MIN_INLINE_QUERY_LEN = 4
INLINE_DEBOUNCE_SECONDS = 1.3
INLINE_AI_TIMEOUT = 12.0


_last_query_time: dict[int, float] = {}
_last_query_text: dict[int, str] = {}


def _split_text(text: str, chunk_size: int = MAX_TG_MESSAGE) -> list[str]:
    if len(text) <= chunk_size:
        return [text]
    parts: list[str] = []
    remaining = text
    while len(remaining) > chunk_size:
        window = remaining[:chunk_size]
        split_at = window.rfind("\n\n")
        if split_at < chunk_size // 2:
            split_at = window.rfind(". ")
        if split_at < chunk_size // 2:
            split_at = window.rfind(" ")
        if split_at < chunk_size // 2:
            split_at = chunk_size
        else:
            split_at += 1
        parts.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    if remaining:
        parts.append(remaining)
    return parts


def _cost_for_mode(mode: str, web_search_enabled: bool) -> int:
    if mode == MODE_PRO:
        return COST_PRO
    return COST_FAST_SEARCH if web_search_enabled else COST_FAST_PLAIN


def _pro_context_surcharge(history_chars: int) -> int:
    """
    Доплата за длинный контекст в Pro.
    Оцениваем токены как ~3 символа на токен (ближе к реальности для русского).
    Если история превышает бесплатный порог — фиксированная доплата PRO_CONTEXT_EXTRA_COST.
    """
    approx_tokens = history_chars // 3
    if approx_tokens <= PRO_CONTEXT_FREE_TOKENS:
        return 0
    return PRO_CONTEXT_EXTRA_COST


def _validate_input_length(query: str) -> str | None:
    """Возвращает текст ошибки, если запрос слишком длинный, иначе None."""
    if len(query) > MAX_INPUT_CHARS:
        return (
            f"⚠️ Слишком длинное сообщение ({len(query)} символов). "
            f"Максимум — {MAX_INPUT_CHARS}. Сократите запрос и попробуйте снова."
        )
    return None


def _topup_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚡ Пополнить баланс",
                    url=f"https://t.me/{BOT_USERNAME}?start=buy",
                )
            ]
        ]
    )


async def _safe_typing(message: Message) -> None:
    try:
        await message.bot.send_chat_action(
            chat_id=message.chat.id, action=ChatAction.TYPING
        )
    except Exception:
        pass


async def _send_chunked(message: Message, text: str, **kwargs: Any) -> None:
    for chunk in _split_text(text):
        try:
            await message.answer(chunk, **kwargs)
        except Exception:
            logger.exception("Failed to send chunk to chat %s", message.chat.id)
            return


async def _ensure_user(message: Message) -> None:
    if message.from_user is None or message.from_user.is_bot:
        return
    await db.get_or_create_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.full_name or "друг",
    )


# ─────────────────────────────────────────────────────────────
# INLINE-РЕЖИМ
# ─────────────────────────────────────────────────────────────
@router.inline_query()
async def handle_inline_query(inline_query: InlineQuery) -> None:
    user_id = inline_query.from_user.id
    query_text = (inline_query.query or "").strip()
    now = time.monotonic()

    if len(query_text) < MIN_INLINE_QUERY_LEN:
        await inline_query.answer(
            results=[
                InlineQueryResultArticle(
                    id="hint-short",
                    title="✍️ Допишите вопрос",
                    description=f"Минимум {MIN_INLINE_QUERY_LEN} символа после @{BOT_USERNAME}",
                    input_message_content=InputTextMessageContent(
                        message_text=f"Напишите вопрос после @{BOT_USERNAME} "
                        f"(минимум {MIN_INLINE_QUERY_LEN} символа)."
                    ),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return

    if len(query_text) > MAX_INPUT_CHARS:
        await inline_query.answer(
            results=[
                InlineQueryResultArticle(
                    id="too-long",
                    title="⚠️ Слишком длинный запрос",
                    description=f"Максимум {MAX_INPUT_CHARS} символов.",
                    input_message_content=InputTextMessageContent(
                        message_text=f"⚠️ Запрос длиннее {MAX_INPUT_CHARS} символов. Сократите."
                    ),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return

    _last_query_time[user_id] = now
    _last_query_text[user_id] = query_text
    await asyncio.sleep(INLINE_DEBOUNCE_SECONDS)

    if (
        _last_query_time.get(user_id) != now
        or _last_query_text.get(user_id) != query_text
    ):
        return

    await db.get_or_create_user(
        user_id,
        inline_query.from_user.username,
        inline_query.from_user.full_name or "друг",
    )

    if await db.is_banned(user_id):
        await inline_query.answer(
            results=[
                InlineQueryResultArticle(
                    id="banned",
                    title="🚫 Доступ ограничен",
                    description="Обратитесь к администратору.",
                    input_message_content=InputTextMessageContent(
                        message_text="🚫 Доступ к боту ограничен."
                    ),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return

    if await db.is_maintenance() and user_id != settings.admin_id:
        await inline_query.answer(
            results=[
                InlineQueryResultArticle(
                    id="maintenance",
                    title="🛠 Техническое обновление",
                    description="Пропись скоро вернётся!",
                    input_message_content=InputTextMessageContent(
                        message_text="🛠 Пропись на техническом обновлении, скоро вернёмся!"
                    ),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return

    mode = await db.get_mode(user_id)
    if mode == MODE_PRO and not await db.has_pro(user_id):
        await db.set_mode(user_id, MODE_FAST)
        mode = MODE_FAST

    cost = _cost_for_mode(mode, settings.enable_web_search)
    # Inline не имеет истории, поэтому доплаты за контекст нет.

    # Бесплатные запросы — только Fast
    free_left = await db.get_free_requests(user_id) if mode == MODE_FAST else 0
    credits = await db.get_credits(user_id)

    if free_left <= 0 and credits < cost:
        await inline_query.answer(
            results=[
                InlineQueryResultArticle(
                    id="no-credits",
                    title="⚡ Недостаточно кредитов",
                    description=f"Нужно {cost} кр., у вас {credits}. Нажмите «Пополнить баланс».",
                    input_message_content=InputTextMessageContent(
                        message_text=(
                            f"💎 Недостаточно кредитов ({cost} кр.). "
                            f"Пополните баланс в @{BOT_USERNAME}."
                        )
                    ),
                )
            ],
            cache_time=0,
            is_personal=True,
            switch_pm_text="Пополнить баланс",
            switch_pm_parameter="buy",
        )
        return

    model = settings.pro_model if mode == MODE_PRO else settings.fast_model
    payload_messages = [{"role": "user", "content": query_text}]

    try:
        answer = await asyncio.wait_for(
            ai_service.ask(
                messages=payload_messages,
                model=model,
                is_group=True,
            ),
            timeout=INLINE_AI_TIMEOUT,
        )
    except asyncio.TimeoutError:
        logger.warning("Inline AI timeout for user %s", user_id)
        await inline_query.answer(
            results=[
                InlineQueryResultArticle(
                    id="timeout",
                    title="⏳ ИИ не успел ответить",
                    description="Попробуйте ещё раз или упростите вопрос.",
                    input_message_content=InputTextMessageContent(
                        message_text="⏳ Сервис ИИ не успел ответить. Попробуйте ещё раз."
                    ),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return
    except AIServiceRateLimited:
        await inline_query.answer(
            results=[
                InlineQueryResultArticle(
                    id="rate-limited",
                    title="⏳ Слишком много запросов",
                    description="Попробуйте через пару секунд.",
                    input_message_content=InputTextMessageContent(
                        message_text="⏳ Слишком много запросов к ИИ. Попробуйте позже."
                    ),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return
    except AIServiceUnavailable:
        await inline_query.answer(
            results=[
                InlineQueryResultArticle(
                    id="unavailable",
                    title="🌐 Сервис недоступен",
                    description="Попробуйте ещё раз чуть позже.",
                    input_message_content=InputTextMessageContent(
                        message_text="🌐 Сервис ИИ временно недоступен. Попробуйте позже."
                    ),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return
    except AIServiceError:
        logger.exception("AI service error in inline mode")
        await inline_query.answer(
            results=[
                InlineQueryResultArticle(
                    id="ai-error",
                    title="😔 Не удалось получить ответ",
                    description="Попробуйте позже.",
                    input_message_content=InputTextMessageContent(
                        message_text="😔 Не удалось получить ответ. Попробуйте позже."
                    ),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return

    # Списание: бесплатные только для Fast
    spent_free = False
    if mode == MODE_FAST:
        spent_free = await db.spend_one_free(user_id)
    if not spent_free:
        ok = await db.spend_credits(user_id, cost)
        if not ok:
            await inline_query.answer(
                results=[
                    InlineQueryResultArticle(
                        id="spend-fail",
                        title="💎 Не хватило кредитов",
                        description="Пополните и попробуйте снова.",
                        input_message_content=InputTextMessageContent(
                            message_text="💎 Не хватило кредитов на запрос."
                        ),
                    )
                ],
                cache_time=0,
                is_personal=True,
                switch_pm_text="Пополнить баланс",
                switch_pm_parameter="buy",
            )
            return

    preview = answer.replace("\n", " ").strip()[:100]
    full_text = answer

    await inline_query.answer(
        results=[
            InlineQueryResultArticle(
                id=f"answer-{inline_query.id[:16]}",
                title="💡 Ответ Прописи (нажми, чтобы отправить)",
                description=preview,
                input_message_content=InputTextMessageContent(
                    message_text=full_text,
                    parse_mode=None,
                ),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


# ─────────────────────────────────────────────────────────────
# ЛИЧКА
# ─────────────────────────────────────────────────────────────
@router.message(F.chat.type == ChatType.PRIVATE, F.text & ~F.text.startswith("/"))
async def handle_private_text(message: Message) -> None:
    if message.from_user is None or message.text is None:
        return

    if message.text in {
        "🧠 Режим ИИ",
        "💎 Баланс и тарифы",
        "🧹 Очистить диалог",
        "🎁 Промокод",
        "ℹ️ Как пользоваться",
    }:
        return

    await _ensure_user(message)
    await _process_private_query(message)


async def _process_private_query(message: Message) -> None:
    if message.from_user is None:
        return

    user_id = message.from_user.id
    chat_id = message.chat.id
    query = (message.text or "").strip()
    if not query:
        return

    # Ограничение длины входа
    length_error = _validate_input_length(query)
    if length_error:
        await message.answer(length_error)
        return

    if await db.is_banned(user_id):
        await message.answer("🚫 Ваш доступ к боту ограничен.")
        return
    if await db.is_maintenance() and user_id != settings.admin_id:
        await message.answer("🛠 Пропись на техническом обновлении, скоро вернёмся!")
        return

    mode = await db.get_mode(user_id)
    if mode == MODE_PRO and not await db.has_pro(user_id):
        await db.set_mode(user_id, MODE_FAST)
        mode = MODE_FAST

    # История для расчёта контекста
    raw_history = await db.get_history(chat_id, limit=HISTORY_LIMIT_PRIVATE)
    history_chars = sum(len(r["content"] or "") for r in raw_history)

    base_cost = _cost_for_mode(mode, settings.enable_web_search)
    context_surcharge = (
        _pro_context_surcharge(history_chars) if mode == MODE_PRO else 0
    )
    cost = base_cost + context_surcharge

    free_left = await db.get_free_requests(user_id) if mode == MODE_FAST else 0
    credits = await db.get_credits(user_id)

    if free_left <= 0 and credits < cost:
        surcharge_line = (
            f"\n📎 Доплата за контекст: <b>+{context_surcharge}</b> кр."
            if context_surcharge > 0
            else ""
        )
        await message.answer(
            f"💎 Недостаточно кредитов.\n"
            f"Нужно: <b>{cost}</b>, у вас: <b>{credits}</b>.{surcharge_line}\n\n"
            f"Пополните баланс кнопкой «💎 Баланс и тарифы».",
            parse_mode="HTML",
        )
        return

    await _safe_typing(message)

    history_rows = [{"role": r["role"], "content": r["content"]} for r in raw_history]
    payload_messages = list(history_rows)
    payload_messages.append({"role": "user", "content": query})

    model = settings.pro_model if mode == MODE_PRO else settings.fast_model

    try:
        answer = await ai_service.ask(
            messages=payload_messages,
            model=model,
            is_group=False,
        )
    except AIServiceRateLimited:
        await message.answer("⏳ Слишком много запросов к ИИ. Попробуйте чуть позже.")
        return
    except AIServiceUnavailable:
        await message.answer("🌐 Сервис ИИ временно недоступен. Попробуйте ещё раз чуть позже.")
        return
    except AIServiceError:
        logger.exception("AI service error")
        await message.answer("😔 Не удалось получить ответ. Попробуйте позже.")
        return

    # Списание: сначала бесплатный (только Fast), затем кредиты
    spent_free = False
    if mode == MODE_FAST:
        spent_free = await db.spend_one_free(user_id)
    if not spent_free:
        ok = await db.spend_credits(user_id, cost)
        if not ok:
            await message.answer("💎 Не хватило кредитов на запрос. Пополните баланс.")
            return

    try:
        await db.add_message(chat_id, user_id, "user", query[:2000])
        await db.add_message(chat_id, user_id, "assistant", answer[:2000])
    except Exception:
        logger.exception("Failed to save history")

    await _send_chunked(message, answer, parse_mode=None)


@router.message(F.chat.type == ChatType.PRIVATE)
async def handle_private_nontext(message: Message) -> None:
    if message.from_user is None:
        return
    if message.text is not None:
        return
    if message.successful_payment is not None:
        return
    await message.answer(
        "📝 Я лучше всего работаю с текстом. Напишите вопрос словами — и я помогу!"
    )


@router.callback_query(F.data == "chat:topup")
async def cb_topup(callback: CallbackQuery) -> None:
    if callback.from_user is None:
        await callback.answer()
        return
    credits = await db.get_credits(callback.from_user.id)
    free_left = await db.get_free_requests(callback.from_user.id)
    await callback.answer(
        f"Ваш баланс: {credits} кредитов.\n"
        f"🎁 Бесплатных запросов (Fast): {free_left}.\n"
        f"Пополнить можно кнопкой «💎 Баланс и тарифы» в ЛС.",
        show_alert=True,
    )