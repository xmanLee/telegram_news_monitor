import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from telegram_improve.config import Settings
from telegram_improve.facetime import facetime_url
from telegram_improve.monitor import should_track
from telegram_improve.open_chat import chat_url
from telegram_improve.reminders import in_quiet_hours, summary
from telegram_improve.store import Store


class _Message:
    def __init__(self, mentioned=False):
        self.action = None
        self.out = False
        self.mentioned = mentioned


class _Event:
    def __init__(self, private=False, group=False, channel=False, mentioned=False):
        self.is_private = private
        self.is_group = group
        self.is_channel = channel
        self.mentioned = mentioned
        self.message = _Message(mentioned)


def _event(**kwargs):
    return _Event(**kwargs)


def sample(store: Store, message_id: int, received_at: int, chat_id: int = 7) -> None:
    store.add_message(
        chat_id=chat_id,
        message_id=message_id,
        chat_title="Ada",
        chat_type="private",
        sender_name="Ada",
        sender_id=99,
        username="ada",
        preview="在吗",
        received_at=received_at,
    )


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "inbox.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_new_message_waits_before_first_reminder(self):
        sample(self.store, 1, received_at=1_000)
        self.assertEqual(self.store.due_for_reminder(1_200, remind_after=300, remind_interval=900), [])
        due = self.store.due_for_reminder(1_400, remind_after=300, remind_interval=900)
        self.assertEqual(len(due), 1)

    def test_snooze_holds_reminder_until_it_ends(self):
        sample(self.store, 1, received_at=1_000)
        self.store.snooze(7, 1, until=5_000)
        self.assertEqual(self.store.due_for_reminder(2_000, 300, 900), [])
        self.assertEqual(len(self.store.due_for_reminder(5_000, 300, 900)), 1)
        inbox = self.store.inbox(now=2_000)
        self.assertEqual(len(inbox["snoozed"]), 1)
        self.assertEqual(inbox["attention"], [])

    def test_reply_handles_only_earlier_messages(self):
        sample(self.store, 1, received_at=1_000)
        sample(self.store, 2, received_at=3_000)
        self.assertEqual(self.store.handle_chat_before(7, 2_000), 1)
        inbox = self.store.inbox(now=4_000)
        self.assertEqual([item["message_id"] for item in inbox["attention"]], [2])
        self.assertEqual([item["message_id"] for item in inbox["handled"]], [1])

    def test_quiet_hours_cross_midnight(self):
        self.assertTrue(in_quiet_hours(datetime(2026, 12, 4, 23, 30), "23:00-08:00"))
        self.assertTrue(in_quiet_hours(datetime(2026, 12, 4, 7, 59), "23:00-08:00"))
        self.assertFalse(in_quiet_hours(datetime(2026, 12, 4, 8, 0), "23:00-08:00"))
        self.assertFalse(in_quiet_hours(datetime(2026, 12, 4, 12, 0), ""))

    def test_group_tracking_follows_mention_setting(self):
        settings = Settings(
            api_id=1,
            api_hash="x",
            phone="",
            session_path=Path("x"),
            db_path=Path("x"),
            watch_private=True,
            watch_groups="mentions",
            watch_channels=False,
            auto_handle_on_reply=True,
            remind_after_seconds=300,
            remind_interval_seconds=900,
            quiet_hours="",
            notify_macos=True,
            private_music=True,
            private_music_after_seconds=600,
            private_music_repeat_seconds=600,
            music_path="",
            facetime_target="",
            facetime_audio=True,
            facetime_after_seconds=900,
            facetime_repeat_seconds=900,
            web_host="127.0.0.1",
            web_port=8787,
        )
        self.assertTrue(should_track(_event(group=True, mentioned=True), settings))
        self.assertFalse(should_track(_event(group=True, mentioned=False), settings))
        self.assertFalse(should_track(_event(channel=True), settings))
        self.assertTrue(should_track(_event(private=True), settings))

    def test_private_music_waits_ten_minutes_and_skips_groups(self):
        sample(self.store, 1, received_at=1_000)
        self.store.add_message(
            chat_id=8,
            message_id=2,
            chat_title="产品组",
            chat_type="group",
            sender_name="周宁",
            sender_id=3,
            username=None,
            preview="看一下",
            received_at=1_000,
        )
        now = 1_000 + 599
        self.assertEqual(self.store.private_overdue(now, 600), [])
        due = self.store.private_overdue(1_000 + 600, 600)
        self.assertEqual([item["message_id"] for item in due], [1])
        self.store.mark_music([(7, 1)], 1_600)
        again = self.store.private_overdue(1_700, 600)
        self.assertEqual(again[0]["last_music_at"], 1_600)
        self.store.snooze(7, 1, until=9_000)
        self.assertEqual(self.store.private_overdue(2_000, 600), [])

    def test_facetime_waits_fifteen_minutes_and_builds_a_call_url(self):
        sample(self.store, 1, received_at=1_000)
        self.assertEqual(self.store.attention_overdue(1_000 + 899, 900), [])
        due = self.store.attention_overdue(1_000 + 900, 900)
        self.assertEqual(len(due), 1)
        self.store.mark_facetime([(7, 1)], 1_900)
        self.assertEqual(self.store.attention_overdue(2_000, 900)[0]["last_facetime_at"], 1_900)
        self.assertEqual(facetime_url("+86 138 0013 8000"), "facetime-audio://+8613800138000")
        self.assertEqual(facetime_url("ada@icloud.com", audio=False), "facetime://ada@icloud.com")
        with self.assertRaises(ValueError):
            facetime_url("not a contact")

    def test_lite_link_uses_username_or_private_id(self):
        self.assertEqual(chat_url({"username": "@Ada_1", "chat_type": "group"}), "tg://resolve?domain=Ada_1")
        self.assertEqual(chat_url({"username": "", "chat_type": "private", "sender_id": 99}), "tg://user?id=99")
        self.assertEqual(chat_url({"username": "bad name", "chat_type": "group", "chat_id": -1}), "")

    def test_summary_uses_latest_sender(self):
        title, body = summary([
            {"sender_name": "Ada", "chat_title": "Ada", "preview": "早"},
            {"sender_name": "Bea", "chat_title": "Bea", "preview": "晚上开会"},
        ])
        self.assertEqual(title, "有 2 条 Telegram 消息待处理")
        self.assertEqual(body, "Bea：晚上开会")


if __name__ == "__main__":
    unittest.main()
