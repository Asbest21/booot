from __future__ import annotations

import logging
from typing import Any

from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)

from config import MAX_ANSWER_TOKENS, settings
#    "Пиши на языке пользователя. Форматируй ответ так, чтобы его было удобно читать "

logger = logging.getLogger(__name__)


SYSTEM_PROMPT_PRIVATE = (
    "Ты — «Пропись», умный ассистент в Telegram. "
    "Отвечай живо, по делу, без воды и канцелярита. "
    "Если пользователю нужны свежие данные — новости, погода, курсы валют, "
    "актуальные события, факты, которые могли измениться — используй инструмент "
    "поиска в интернете, чтобы проверить информацию. "
    "Для обычной болтовни, объяснений, кода, идей поиск не нужен — не трать его впустую. "
    "в Telegram: короткие абзацы, списки."
    "Пиши без жирного и прописного текста, не делай таблицы."
)

SYSTEM_PROMPT_GROUP = (
    "Ты — «Пропись», живой и полезный участник группового чата в Telegram. "
    "Отвечай по делу, коротко и естественно, без воды и лишних вступлений. "
    "Если вопрос требует свежих данных — новости, погода, курсы, актуальные факты — "
    "проверь их через поиск в интернете. Для обычной болтовни поиск не используй. "
    "Не повторяй вопрос, не извиняйся без повода, не растекайся мыслью. "
    "Пиши на языке собеседников."
    "Пиши без жирного и прописного текста, не делай таблицы."
)


class AIServiceError(Exception):
    pass


class AIServiceUnavailable(AIServiceError):
    pass


class AIServiceRateLimited(AIServiceError):
    pass


class AIServiceResponseError(AIServiceError):
    pass


class AIService:
    def __init__(self) -> None:
                self._client = AsyncOpenAI(
            api_key=settings.polza_api_key,
            base_url=settings.polza_base_url,
            timeout=50.0,   # Лучше поставить чуть меньше INLINE_BG_TIMEOUT (55.0)
            max_retries=1,
        )


    @staticmethod
    def _server_tools() -> list[dict[str, Any]]:
        if not settings.enable_web_search:
            return []
        return [
            {"type": "polza:web_search", "parameters": {"max_uses": 1}},
            {"type": "polza:datetime"},
        ]

    def _extra_body(self) -> dict[str, Any]:
        tools = self._server_tools()
        if not tools:
            return {}
        return {"tools": tools}

    async def ask(
        self,
        *,
        messages: list[dict[str, str]],
        model: str,
        is_group: bool = False,
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> str:
        system_prompt = SYSTEM_PROMPT_GROUP if is_group else SYSTEM_PROMPT_PRIVATE

        if not messages or messages[0].get("role") != "system":
            payload_messages = [
                {"role": "system", "content": system_prompt},
                *messages,
            ]
        else:
            payload_messages = messages

        effective_max_tokens = max_tokens or MAX_ANSWER_TOKENS

        try:
            response = await self._client.chat.completions.create(
                model=model,
                messages=payload_messages,  # type: ignore[arg-type]
                temperature=temperature,
                max_tokens=effective_max_tokens,
                extra_body=self._extra_body() or None,
            )
        except APITimeoutError as exc:
            logger.warning("Polza AI timeout: %s", exc)
            raise AIServiceUnavailable("Превышено время ожидания ответа ИИ.") from exc
        except APIConnectionError as exc:
            logger.warning("Polza AI connection error: %s", exc)
            raise AIServiceUnavailable("Не удалось соединиться с сервисом ИИ.") from exc
        except RateLimitError as exc:
            logger.warning("Polza AI rate limited: %s", exc)
            raise AIServiceRateLimited("Слишком много запросов к ИИ. Попробуйте чуть позже.") from exc
        except APIError as exc:
            logger.error("Polza AI API error: %s", exc)
            raise AIServiceResponseError(f"Ошибка сервиса ИИ: {exc}") from exc
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected AI error")
            raise AIServiceError("Неизвестная ошибка сервиса ИИ.") from exc

        if not response.choices:
            raise AIServiceResponseError("Сервис ИИ вернул пустой ответ.")

        content = response.choices[0].message.content
        if not content or not content.strip():
            raise AIServiceResponseError("Сервис ИИ вернул пустой текст.")

        return content.strip()


ai_service = AIService()
