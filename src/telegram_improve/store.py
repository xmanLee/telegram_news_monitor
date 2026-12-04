from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any


class Store:
    def __init__(self, path: Path):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                chat_title TEXT NOT NULL,
                chat_type TEXT NOT NULL,
                sender_name TEXT NOT NULL,
                sender_id INTEGER,
                username TEXT,
                preview TEXT NOT NULL,
                received_at INTEGER NOT NULL,
                status TEXT NOT NULL,
                snooze_until INTEGER,
                last_reminded_at INTEGER,
                remind_count INTEGER NOT NULL DEFAULT 0,
                handled_at INTEGER,
                last_music_at INTEGER,
                last_facetime_at INTEGER,
                PRIMARY KEY (chat_id, message_id)
            )
            """
        )
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(messages)")}
        if "last_music_at" not in columns:
            self._conn.execute("ALTER TABLE messages ADD COLUMN last_music_at INTEGER")
        if "last_facetime_at" not in columns:
            self._conn.execute("ALTER TABLE messages ADD COLUMN last_facetime_at INTEGER")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_status ON messages(status, received_at)"
        )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def add_message(
        self,
        *,
        chat_id: int,
        message_id: int,
        chat_title: str,
        chat_type: str,
        sender_name: str,
        sender_id: int | None,
        username: str | None,
        preview: str,
        received_at: int,
    ) -> bool:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO messages (
                    chat_id, message_id, chat_title, chat_type, sender_name,
                    sender_id, username, preview, received_at, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                """,
                (
                    chat_id,
                    message_id,
                    chat_title,
                    chat_type,
                    sender_name,
                    sender_id,
                    username,
                    preview,
                    received_at,
                ),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def inbox(self, *, now: int, handled_limit: int = 20) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            pending = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE status = 'pending'
                ORDER BY received_at ASC
                """
            ).fetchall()
            handled = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE status = 'handled'
                ORDER BY handled_at DESC
                LIMIT ?
                """,
                (handled_limit,),
            ).fetchall()
        attention = []
        snoozed = []
        for row in pending:
            item = _row_to_dict(row)
            until = item["snooze_until"]
            if until is not None and until > now:
                snoozed.append(item)
            else:
                attention.append(item)
        return {
            "attention": attention,
            "snoozed": snoozed,
            "handled": [_row_to_dict(row) for row in handled],
        }

    def get(self, chat_id: int, message_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM messages WHERE chat_id = ? AND message_id = ?",
                (chat_id, message_id),
            ).fetchone()
        return _row_to_dict(row) if row else None

    def mark_handled(self, chat_id: int, message_id: int, now: int) -> bool:
        return self._update(
            """
            UPDATE messages
            SET status = 'handled', handled_at = ?, snooze_until = NULL
            WHERE chat_id = ? AND message_id = ? AND status = 'pending'
            """,
            (now, chat_id, message_id),
        )

    def snooze(self, chat_id: int, message_id: int, until: int) -> bool:
        return self._update(
            """
            UPDATE messages
            SET snooze_until = ?, last_reminded_at = NULL, last_music_at = NULL, last_facetime_at = NULL
            WHERE chat_id = ? AND message_id = ? AND status = 'pending'
            """,
            (until, chat_id, message_id),
        )

    def reopen(self, chat_id: int, message_id: int) -> bool:
        return self._update(
            """
            UPDATE messages
            SET status = 'pending', handled_at = NULL, snooze_until = NULL, last_reminded_at = NULL, last_music_at = NULL, last_facetime_at = NULL
            WHERE chat_id = ? AND message_id = ?
            """,
            (chat_id, message_id),
        )

    def handle_chat_before(self, chat_id: int, ts: int) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE messages
                SET status = 'handled', handled_at = ?, snooze_until = NULL
                WHERE chat_id = ? AND status = 'pending' AND received_at <= ?
                """,
                (ts, chat_id, ts),
            )
            self._conn.commit()
            return cur.rowcount

    def due_for_reminder(self, now: int, remind_after: int, remind_interval: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE status = 'pending'
                  AND received_at <= ?
                  AND (snooze_until IS NULL OR snooze_until <= ?)
                  AND (last_reminded_at IS NULL OR last_reminded_at <= ?)
                ORDER BY received_at ASC
                """,
                (now - remind_after, now, now - remind_interval),
            ).fetchall()
        return [_row_to_dict(row) for row in rows]

    def private_overdue(self, now: int, after_seconds: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE status = 'pending'
                  AND chat_type = 'private'
                  AND received_at <= ?
                  AND (snooze_until IS NULL OR snooze_until <= ?)
                ORDER BY received_at ASC
                """,
                (now - after_seconds, now),
            ).fetchall()
        return [_row_to_dict(row) for row in rows]

    def attention_overdue(self, now: int, after_seconds: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE status = 'pending'
                  AND received_at <= ?
                  AND (snooze_until IS NULL OR snooze_until <= ?)
                ORDER BY received_at ASC
                """,
                (now - after_seconds, now),
            ).fetchall()
        return [_row_to_dict(row) for row in rows]

    def mark_facetime(self, keys: list[tuple[int, int]], now: int) -> None:
        self._stamp("last_facetime_at", keys, now)

    def mark_music(self, keys: list[tuple[int, int]], now: int) -> None:
        self._stamp("last_music_at", keys, now)

    def _stamp(self, column: str, keys: list[tuple[int, int]], now: int) -> None:
        if column not in {"last_music_at", "last_facetime_at"} or not keys:
            return
        with self._lock:
            self._conn.executemany(
                f"""
                UPDATE messages
                SET {column} = ?
                WHERE chat_id = ? AND message_id = ?
                """,
                [(now, chat_id, message_id) for chat_id, message_id in keys],
            )
            self._conn.commit()

    def mark_reminded(self, keys: list[tuple[int, int]], now: int) -> None:
        if not keys:
            return
        with self._lock:
            self._conn.executemany(
                """
                UPDATE messages
                SET last_reminded_at = ?, remind_count = remind_count + 1
                WHERE chat_id = ? AND message_id = ?
                """,
                [(now, chat_id, message_id) for chat_id, message_id in keys],
            )
            self._conn.commit()

    def _update(self, sql: str, params: tuple) -> bool:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur.rowcount > 0


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}
