from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

from telegram_news_monitor.vip import allowed_when_vip_only, match_key, normalize_name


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
        if "bot_message_id" not in columns:
            self._conn.execute("ALTER TABLE messages ADD COLUMN bot_message_id INTEGER")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_status ON messages(status, received_at)"
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS vips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                music_after_seconds INTEGER NOT NULL,
                facetime_after_seconds INTEGER NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS prefs (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS outgoing (
                chat_id INTEGER PRIMARY KEY,
                sent_at INTEGER NOT NULL
            )
            """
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

    def set_bot_message(self, chat_id: int, message_id: int, bot_message_id: int) -> None:
        self._update(
            """
            UPDATE messages SET bot_message_id = ?
            WHERE chat_id = ? AND message_id = ?
            """,
            (bot_message_id, chat_id, message_id),
        )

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
            "attention": self._visible(attention),
            "snoozed": self._visible(snoozed),
            "handled": self._visible([_row_to_dict(row) for row in handled]),
        }

    def get(self, chat_id: int, message_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM messages WHERE chat_id = ? AND message_id = ?",
                (chat_id, message_id),
            ).fetchone()
        return _row_to_dict(row) if row else None

    def handle_merge_notices(self, now: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE status = 'pending'
                  AND chat_type = 'group'
                  AND instr(lower(preview), 'code branch merge') > 0
                """
            ).fetchall()
            if rows:
                self._conn.execute(
                    """
                    UPDATE messages
                    SET status = 'handled', handled_at = ?, snooze_until = NULL
                    WHERE status = 'pending'
                      AND chat_type = 'group'
                      AND instr(lower(preview), 'code branch merge') > 0
                    """,
                    (now,),
                )
                self._conn.commit()
        return [_row_to_dict(row) for row in rows]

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

    def handle_chat_before(self, chat_id: int, ts: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE chat_id = ? AND status = 'pending' AND received_at <= ?
                """,
                (chat_id, ts),
            ).fetchall()
            if rows:
                self._conn.execute(
                    """
                    UPDATE messages
                    SET status = 'handled', handled_at = ?, snooze_until = NULL
                    WHERE chat_id = ? AND status = 'pending' AND received_at <= ?
                    """,
                    (ts, chat_id, ts),
                )
                self._conn.commit()
        return [_row_to_dict(row) for row in rows]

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
        return self._visible([_row_to_dict(row) for row in rows])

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

    def unsnoozed_pending(self, now: int, *, chat_type: str | None = None) -> list[dict[str, Any]]:
        sql = """
            SELECT * FROM messages
            WHERE status = 'pending'
              AND (snooze_until IS NULL OR snooze_until <= ?)
        """
        params: list[Any] = [now]
        if chat_type:
            sql += " AND chat_type = ?"
            params.append(chat_type)
        sql += " ORDER BY received_at ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return self._visible([_row_to_dict(row) for row in rows])

    def list_vips(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, name, music_after_seconds, facetime_after_seconds
                FROM vips
                ORDER BY id ASC
                """
            ).fetchall()
        return [_row_to_dict(row) for row in rows]

    def vip_only(self) -> bool:
        return self._pref("vip_only") == "1"

    def set_vip_only(self, enabled: bool) -> None:
        self._set_pref("vip_only", "1" if enabled else "0")

    def chat_grace(self) -> bool:
        return self._pref("chat_grace") == "1"

    def chat_grace_seconds(self) -> int:
        raw = self._pref("chat_grace_seconds")
        try:
            seconds = int(raw)
        except ValueError:
            return 180
        return min(max(seconds, 1), 24 * 60 * 60)

    def set_chat_grace(self, enabled: bool, seconds: int | None = None) -> None:
        self._set_pref("chat_grace", "1" if enabled else "0")
        if seconds is not None:
            self._set_pref("chat_grace_seconds", str(min(max(int(seconds), 1), 24 * 60 * 60)))

    def note_outgoing(self, chat_id: int, sent_at: int) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO outgoing (chat_id, sent_at) VALUES (?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET sent_at = excluded.sent_at
                WHERE excluded.sent_at >= outgoing.sent_at
                """,
                (chat_id, sent_at),
            )
            self._conn.commit()

    def in_active_chat(self, chat_id: int, received_at: int, window: int | None = None) -> bool:
        if not self.chat_grace():
            return False
        if window is None:
            window = self.chat_grace_seconds()
        with self._lock:
            row = self._conn.execute(
                "SELECT sent_at FROM outgoing WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()
        if row is None:
            return False
        sent_at = int(row["sent_at"])
        return sent_at <= received_at <= sent_at + window

    def _pref(self, key: str) -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM prefs WHERE key = ?", (key,)).fetchone()
        return "" if row is None else str(row["value"])

    def _set_pref(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO prefs (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    def _visible(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not self.vip_only():
            return items
        vips = self.list_vips()
        return [item for item in items if allowed_when_vip_only(item, vips, True)]

    def add_vip(self, name: str, music_after_seconds: int, facetime_after_seconds: int) -> dict[str, Any]:
        display = _vip_name(name)
        with self._lock:
            self._ensure_vip_name_free(display, ignore_id=None)
            cur = self._conn.execute(
                """
                INSERT INTO vips (name, music_after_seconds, facetime_after_seconds)
                VALUES (?, ?, ?)
                """,
                (display, music_after_seconds, facetime_after_seconds),
            )
            self._conn.commit()
            vip_id = int(cur.lastrowid)
        return {
            "id": vip_id,
            "name": display,
            "music_after_seconds": music_after_seconds,
            "facetime_after_seconds": facetime_after_seconds,
        }

    def update_vip(
        self,
        vip_id: int,
        name: str,
        music_after_seconds: int,
        facetime_after_seconds: int,
    ) -> dict[str, Any] | None:
        display = _vip_name(name)
        with self._lock:
            row = self._conn.execute("SELECT id FROM vips WHERE id = ?", (vip_id,)).fetchone()
            if row is None:
                return None
            self._ensure_vip_name_free(display, ignore_id=vip_id)
            self._conn.execute(
                """
                UPDATE vips
                SET name = ?, music_after_seconds = ?, facetime_after_seconds = ?
                WHERE id = ?
                """,
                (display, music_after_seconds, facetime_after_seconds, vip_id),
            )
            self._conn.commit()
        return {
            "id": vip_id,
            "name": display,
            "music_after_seconds": music_after_seconds,
            "facetime_after_seconds": facetime_after_seconds,
        }

    def delete_vip(self, vip_id: int) -> bool:
        return self._update("DELETE FROM vips WHERE id = ?", (vip_id,))

    def _ensure_vip_name_free(self, name: str, ignore_id: int | None) -> None:
        key = match_key(name)
        rows = self._conn.execute("SELECT id, name FROM vips").fetchall()
        for row in rows:
            if ignore_id is not None and int(row["id"]) == ignore_id:
                continue
            if match_key(row["name"]) == key:
                raise ValueError("这个名字已经在 VIP 名单里")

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


def _vip_name(name: str) -> str:
    display = normalize_name(name)
    if not display:
        raise ValueError("名字不能为空")
    if len(display) > 80:
        raise ValueError("名字最多 80 个字")
    return display
