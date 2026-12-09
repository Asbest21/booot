from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import aiosqlite

from config import settings


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id              INTEGER PRIMARY KEY,
    username             TEXT,
    full_name            TEXT,
    credits              INTEGER NOT NULL DEFAULT 0,
    mode                 TEXT    NOT NULL DEFAULT 'fast',
    has_pro              INTEGER NOT NULL DEFAULT 0,
    is_banned            INTEGER NOT NULL DEFAULT 0,
    total_spent_credits  INTEGER NOT NULL DEFAULT 0,
    total_stars_paid     INTEGER NOT NULL DEFAULT 0,
    free_requests_left   INTEGER NOT NULL DEFAULT 0,
    free_reset_month     TEXT    NOT NULL DEFAULT '',
    created_at           TEXT    NOT NULL,
    last_active          TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS messages_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    role        TEXT    NOT NULL,
    content     TEXT    NOT NULL,
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages_history(chat_id, id);

CREATE TABLE IF NOT EXISTS transactions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    stars_amount   INTEGER NOT NULL,
    credits_amount INTEGER NOT NULL,
    payload        TEXT,
    created_at     TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tx_user ON transactions(user_id);

CREATE TABLE IF NOT EXISTS promocodes (
    code       TEXT    PRIMARY KEY,
    credits    INTEGER NOT NULL,
    max_uses   INTEGER NOT NULL,
    used_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS promo_activations (
    user_id    INTEGER NOT NULL,
    code       TEXT    NOT NULL,
    created_at TEXT    NOT NULL,
    UNIQUE(user_id, code)
);

CREATE TABLE IF NOT EXISTS bot_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _current_month() -> str:
    """Текущий месяц в формате 'YYYY-MM' (UTC)."""
    return datetime.now(timezone.utc).strftime("%Y-%m")


class Database:
    def __init__(self, path: str | None = None) -> None:
        # Принудительно сохраняем в постоянный каталог Bothost
        data_dir = Path("/app/data")
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = path or str(data_dir / "propis.db")

        # Соединение и лок создаются в connect(), чтобы избежать привязки
        # asyncio.Lock к event loop на этапе импорта модуля.
        self._conn: Optional[aiosqlite.Connection] = None
        self._lock: Optional[asyncio.Lock] = None

    # ─────────────────────────────────────────────────────────
    # Подключение
    # ─────────────────────────────────────────────────────────
    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()
        await self._migrate()
        # Создаём лок внутри работающего event loop
        self._lock = asyncio.Lock()

    async def _migrate(self) -> None:
        """Добавляет новые колонки в существующую БД (если таблица users уже была)."""
        async with self.conn.execute("PRAGMA table_info(users)") as cur:
            cols = {row["name"] for row in await cur.fetchall()}
        if "free_requests_left" not in cols:
            await self.conn.execute(
                "ALTER TABLE users ADD COLUMN free_requests_left INTEGER NOT NULL DEFAULT 0"
            )
        if "free_reset_month" not in cols:
            await self.conn.execute(
                "ALTER TABLE users ADD COLUMN free_reset_month TEXT NOT NULL DEFAULT ''"
            )
        await self.conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
        self._lock = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected. Call connect() first.")
        return self._conn

    @property
    def lock(self) -> asyncio.Lock:
        if self._lock is None:
            raise RuntimeError("Database is not connected. Call connect() first.")
        return self._lock

    # ─── Низкоуровневые помощники ───
    async def _fetchone(self, sql: str, params: tuple = ()) -> Optional[aiosqlite.Row]:
        async with self.lock:
            async with self.conn.execute(sql, params) as cur:
                return await cur.fetchone()

    async def _fetchall(self, sql: str, params: tuple = ()) -> list[aiosqlite.Row]:
        async with self.lock:
            async with self.conn.execute(sql, params) as cur:
                return list(await cur.fetchall())

    async def _execute(self, sql: str, params: tuple = ()) -> int:
        async with self.lock:
            cur = await self.conn.execute(sql, params)
            await self.conn.commit()
            return cur.lastrowid or 0

    # ─────────────────────────────────────────────────────────
    # ПОЛЬЗОВАТЕЛИ
    # ─────────────────────────────────────────────────────────
    async def get_user(self, user_id: int) -> Optional[aiosqlite.Row]:
        return await self._fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))

    async def user_exists(self, user_id: int) -> bool:
        return await self.get_user(user_id) is not None

    async def create_user(
        self,
        user_id: int,
        username: str | None,
        full_name: str,
        free_requests: int = 3,
    ) -> None:
        now = _now()
        month = _current_month()
        await self._execute(
            """
            INSERT OR IGNORE INTO users
                (user_id, username, full_name, credits, mode, has_pro,
                 is_banned, total_spent_credits, total_stars_paid,
                 free_requests_left, free_reset_month, created_at, last_active)
            VALUES (?, ?, ?, 0, 'fast', 0, 0, 0, 0, ?, ?, ?, ?)
            """,
            (user_id, username, full_name, free_requests, month, now, now),
        )

    async def get_or_create_user(
        self,
        user_id: int,
        username: str | None,
        full_name: str,
    ) -> aiosqlite.Row:
        from config import FREE_REQUESTS_ON_START

        row = await self.get_user(user_id)
        if row is None:
            await self.create_user(
                user_id, username, full_name, free_requests=FREE_REQUESTS_ON_START
            )
            row = await self.get_user(user_id)
        else:
            await self.update_user_profile(user_id, username, full_name)
            row = await self.get_user(user_id)

        await self.refresh_monthly_free(user_id)
        row = await self.get_user(user_id)
        return row  # type: ignore[return-value]

    async def update_user_profile(
        self,
        user_id: int,
        username: str | None,
        full_name: str,
    ) -> None:
        await self._execute(
            "UPDATE users SET username = ?, full_name = ?, last_active = ? WHERE user_id = ?",
            (username, full_name, _now(), user_id),
        )

    async def touch_user(self, user_id: int) -> None:
        await self._execute(
            "UPDATE users SET last_active = ? WHERE user_id = ?",
            (_now(), user_id),
        )

    # ─── Бесплатные запросы ───
    async def refresh_monthly_free(self, user_id: int) -> None:
        """Сбрасывает месячный лимит бесплатных запросов, если наступил новый месяц."""
        from config import FREE_REQUESTS_PER_MONTH

        row = await self._fetchone(
            "SELECT free_reset_month FROM users WHERE user_id = ?", (user_id,)
        )
        if row is None:
            return
        current = _current_month()
        if row["free_reset_month"] != current:
            await self._execute(
                "UPDATE users SET free_requests_left = ?, free_reset_month = ? WHERE user_id = ?",
                (FREE_REQUESTS_PER_MONTH, current, user_id),
            )

    async def get_free_requests(self, user_id: int) -> int:
        row = await self._fetchone(
            "SELECT free_requests_left FROM users WHERE user_id = ?", (user_id,)
        )
        return int(row["free_requests_left"]) if row else 0

    async def spend_one_free(self, user_id: int) -> bool:
        async with self.lock:
            async with self.conn.execute(
                "SELECT free_requests_left FROM users WHERE user_id = ?", (user_id,)
            ) as cur:
                row = await cur.fetchone()
                if row is None or int(row["free_requests_left"]) <= 0:
                    return False
            await self.conn.execute(
                "UPDATE users SET free_requests_left = free_requests_left - 1 WHERE user_id = ?",
                (user_id,),
            )
            await self.conn.commit()
            return True

    async def get_users_for_monthly_bonus(self, current_month: str) -> list[aiosqlite.Row]:
        """Возвращает пользователей, которым еще не отправляли бонус в этом месяце."""
        return await self._fetchall(
            "SELECT user_id FROM users WHERE is_banned = 0 AND free_reset_month != ?",
            (current_month,),
        )

    async def mark_monthly_bonus_sent(self, user_id: int, current_month: str) -> None:
        """Отмечает, что бонус за этот месяц отправлен."""
        await self._execute(
            "UPDATE users SET free_reset_month = ? WHERE user_id = ?",
            (current_month, user_id),
        )

    # ─── Кредиты ───
    async def get_credits(self, user_id: int) -> int:
        row = await self._fetchone(
            "SELECT credits FROM users WHERE user_id = ?", (user_id,)
        )
        return int(row["credits"]) if row else 0

    async def add_credits(self, user_id: int, amount: int) -> None:
        await self._execute(
            "UPDATE users SET credits = credits + ? WHERE user_id = ?",
            (amount, user_id),
        )

    async def spend_credits(self, user_id: int, amount: int) -> bool:
        async with self.lock:
            async with self.conn.execute(
                "SELECT credits FROM users WHERE user_id = ?", (user_id,)
            ) as cur:
                row = await cur.fetchone()
                if row is None or int(row["credits"]) < amount:
                    return False
            await self.conn.execute(
                """
                UPDATE users
                   SET credits = credits - ?,
                       total_spent_credits = total_spent_credits + ?
                 WHERE user_id = ?
                """,
                (amount, amount, user_id),
            )
            await self.conn.commit()
            return True

    async def get_mode(self, user_id: int) -> str:
        row = await self._fetchone(
            "SELECT mode FROM users WHERE user_id = ?", (user_id,)
        )
        return str(row["mode"]) if row else "fast"

    async def set_mode(self, user_id: int, mode: str) -> None:
        if mode not in ("fast", "pro"):
            raise ValueError(f"Unknown mode: {mode}")
        await self._execute(
            "UPDATE users SET mode = ? WHERE user_id = ?", (mode, user_id)
        )

    async def set_has_pro(self, user_id: int, has_pro: bool) -> None:
        await self._execute(
            "UPDATE users SET has_pro = ? WHERE user_id = ?",
            (1 if has_pro else 0, user_id),
        )

    async def has_pro(self, user_id: int) -> bool:
        row = await self._fetchone(
            "SELECT has_pro FROM users WHERE user_id = ?", (user_id,)
        )
        return bool(row and row["has_pro"])

    async def is_banned(self, user_id: int) -> bool:
        row = await self._fetchone(
            "SELECT is_banned FROM users WHERE user_id = ?", (user_id,)
        )
        return bool(row and row["is_banned"])

    async def set_banned(self, user_id: int, banned: bool) -> None:
        await self._execute(
            "UPDATE users SET is_banned = ? WHERE user_id = ?",
            (1 if banned else 0, user_id),
        )

    async def add_stars_paid(self, user_id: int, stars: int) -> None:
        await self._execute(
            "UPDATE users SET total_stars_paid = total_stars_paid + ? WHERE user_id = ?",
            (stars, user_id),
        )

    # ─── История ───
    async def add_message(
        self, chat_id: int, user_id: int, role: str, content: str
    ) -> None:
        await self._execute(
            """
            INSERT INTO messages_history (chat_id, user_id, role, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (chat_id, user_id, role, content, _now()),
        )

    async def get_history(self, chat_id: int, limit: int = 20) -> list[aiosqlite.Row]:
        rows = await self._fetchall(
            """
            SELECT role, content FROM messages_history
             WHERE chat_id = ?
             ORDER BY id DESC
             LIMIT ?
            """,
            (chat_id, limit),
        )
        return list(reversed(rows))

    async def clear_history(self, chat_id: int) -> None:
        await self._execute("DELETE FROM messages_history WHERE chat_id = ?", (chat_id,))

    async def count_messages(self, user_id: int) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS c FROM messages_history WHERE user_id = ?",
            (user_id,),
        )
        return int(row["c"]) if row else 0

    # ─── Транзакции ───
    async def add_transaction(
        self,
        user_id: int,
        stars_amount: int,
        credits_amount: int,
        payload: str | None = None,
    ) -> int:
        return await self._execute(
            """
            INSERT INTO transactions
                (user_id, stars_amount, credits_amount, payload, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, stars_amount, credits_amount, payload, _now()),
        )

    async def get_user_transactions(
        self, user_id: int, limit: int = 10
    ) -> list[aiosqlite.Row]:
        return await self._fetchall(
            """
            SELECT * FROM transactions
             WHERE user_id = ?
             ORDER BY id DESC
             LIMIT ?
            """,
            (user_id, limit),
        )

    async def total_stars_income(self) -> int:
        row = await self._fetchone(
            "SELECT COALESCE(SUM(stars_amount), 0) AS s FROM transactions"
        )
        return int(row["s"]) if row else 0

    async def total_credits_sold(self) -> int:
        row = await self._fetchone(
            "SELECT COALESCE(SUM(credits_amount), 0) AS s FROM transactions"
        )
        return int(row["s"]) if row else 0

    # ─── Промокоды ───
    async def create_promocode(self, code: str, credits: int, max_uses: int) -> bool:
        try:
            await self._execute(
                "INSERT INTO promocodes (code, credits, max_uses, used_count) VALUES (?, ?, ?, 0)",
                (code, credits, max_uses),
            )
            return True
        except aiosqlite.IntegrityError:
            return False

    async def get_promocode(self, code: str) -> Optional[aiosqlite.Row]:
        return await self._fetchone("SELECT * FROM promocodes WHERE code = ?", (code,))

    async def delete_promocode(self, code: str) -> None:
        await self._execute("DELETE FROM promocodes WHERE code = ?", (code,))
        await self._execute("DELETE FROM promo_activations WHERE code = ?", (code,))

    async def list_promocodes(self) -> list[aiosqlite.Row]:
        return await self._fetchall("SELECT * FROM promocodes ORDER BY code ASC")

    async def activate_promocode(
        self, user_id: int, code: str
    ) -> tuple[bool, str, int]:
        async with self.lock:
            async with self.conn.execute(
                "SELECT * FROM promocodes WHERE code = ?", (code,)
            ) as cur:
                promo = await cur.fetchone()
                if promo is None:
                    return False, "not_found", 0
                if int(promo["used_count"]) >= int(promo["max_uses"]):
                    return False, "exhausted", 0

            async with self.conn.execute(
                "SELECT 1 FROM promo_activations WHERE user_id = ? AND code = ?",
                (user_id, code),
            ) as cur:
                if await cur.fetchone():
                    return False, "already_used", 0

            credits = int(promo["credits"])
            await self.conn.execute(
                "INSERT INTO promo_activations (user_id, code, created_at) VALUES (?, ?, ?)",
                (user_id, code, _now()),
            )
            await self.conn.execute(
                "UPDATE promocodes SET used_count = used_count + 1 WHERE code = ?",
                (code,),
            )
            await self.conn.execute(
                "UPDATE users SET credits = credits + ? WHERE user_id = ?",
                (credits, user_id),
            )
            await self.conn.commit()
            return True, "ok", credits

    # ─── Настройки бота ───
    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = await self._fetchone(
            "SELECT value FROM bot_settings WHERE key = ?", (key,)
        )
        return str(row["value"]) if row else default

    async def set_setting(self, key: str, value: str) -> None:
        await self._execute(
            """
            INSERT INTO bot_settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )

    async def is_maintenance(self) -> bool:
        v = await self.get_setting("maintenance_mode", "0")
        return v == "1"

    async def set_maintenance(self, enabled: bool) -> None:
        await self.set_setting("maintenance_mode", "1" if enabled else "0")

    # ─── Статистика ───
    async def stats(self) -> dict[str, Any]:
        total_users = await self._fetchone("SELECT COUNT(*) AS c FROM users")
        banned = await self._fetchone(
            "SELECT COUNT(*) AS c FROM users WHERE is_banned = 1"
        )
        active_24h = await self._fetchone(
            "SELECT COUNT(*) AS c FROM users WHERE last_active >= datetime('now', '-1 day')"
        )
        total_msgs = await self._fetchone("SELECT COUNT(*) AS c FROM messages_history")
        total_tx = await self._fetchone("SELECT COUNT(*) AS c FROM transactions")
        return {
            "total_users": int(total_users["c"]) if total_users else 0,
            "banned_users": int(banned["c"]) if banned else 0,
            "active_24h": int(active_24h["c"]) if active_24h else 0,
            "total_messages": int(total_msgs["c"]) if total_msgs else 0,
            "total_transactions": int(total_tx["c"]) if total_tx else 0,
            "total_stars_income": await self.total_stars_income(),
            "total_credits_sold": await self.total_credits_sold(),
        }

    async def top_chats(self, limit: int = 10) -> list[aiosqlite.Row]:
        return await self._fetchall(
            """
            SELECT chat_id, COUNT(*) AS messages
              FROM messages_history
             GROUP BY chat_id
             ORDER BY messages DESC
             LIMIT ?
            """,
            (limit,),
        )

    async def top_users_by_spent(self, limit: int = 10) -> list[aiosqlite.Row]:
        return await self._fetchall(
            """
            SELECT user_id, username, full_name, total_spent_credits, total_stars_paid
              FROM users
             ORDER BY total_spent_credits DESC
             LIMIT ?
            """,
            (limit,),
        )

    async def all_user_ids(self) -> list[int]:
        rows = await self._fetchall("SELECT user_id FROM users WHERE is_banned = 0")
        return [int(r["user_id"]) for r in rows]


db = Database()
