import asyncio
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from telegram_news_monitor.bot_forward import (
    _recent_problems,
    format_forward,
    forward_incoming,
    heartbeat_slot,
    heartbeat_text,
    notify_problem,
    problem_text,
    send_heartbeat,
)
from telegram_news_monitor.config import Settings
from telegram_news_monitor.facetime import call_failure_reason, facetime_url, mask_label
from telethon.errors import MessageIdInvalidError

from telegram_news_monitor.monitor import (
    ReplyUnavailable,
    clean_reply_text,
    drop_session,
    folder_is_watched,
    folder_title,
    is_merge_notice,
    mentions_account,
    names_always_watched,
    send_chat_reply,
    session_must_drop,
    should_track,
)
from telegram_news_monitor.open_chat import chat_url
from telegram_news_monitor.reminders import in_quiet_hours, summary
from telegram_news_monitor.store import Store
from telegram_news_monitor.vip import allowed_when_vip_only, find_vip, overdue_items


class _Message:
    def __init__(self, mentioned=False, text=""):
        self.action = None
        self.out = False
        self.mentioned = mentioned
        self.message = text
        self.entities = []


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

    def test_group_merge_notice_is_not_a_reminder(self):
        self.assertTrue(is_merge_notice("group", "Code Branch Merge\nversion/261230"))
        self.assertFalse(is_merge_notice("private", "Code Branch Merge"))
        self.assertFalse(is_merge_notice("group", "@andy075501 看一下这个"))
        self.store.add_message(
            chat_id=-1,
            message_id=3,
            chat_title="FE-group",
            chat_type="group",
            sender_name="wbduoduo",
            sender_id=1,
            username="",
            preview="Code Branch Merge\n代码已合",
            received_at=1_000,
        )
        sample(self.store, 4, received_at=1_000)
        ignored = self.store.handle_merge_notices(1_100)
        self.assertEqual([item["message_id"] for item in ignored], [3])
        pending = self.store.inbox(now=2_000)["attention"]
        self.assertEqual([item["message_id"] for item in pending], [4])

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

    def test_reply_text_rejects_blank_and_keeps_the_message(self):
        self.assertEqual(clean_reply_text("  收到  "), "收到")
        with self.assertRaises(ValueError):
            clean_reply_text("   ")
        with self.assertRaises(ValueError):
            clean_reply_text("1" * 4001)

    def test_send_reply_uses_the_connected_client(self):
        class _Client:
            def __init__(self):
                self.sent = []

            def is_connected(self):
                return True

            async def send_message(self, chat_id, text, reply_to=None):
                self.sent.append((chat_id, text, reply_to))

        client = _Client()
        asyncio.run(send_chat_reply(client, 7, 3, "收到"))
        self.assertEqual(client.sent, [(7, "收到", 3)])

        class _Gone(_Client):
            async def send_message(self, chat_id, text, reply_to=None):
                if reply_to is not None:
                    raise MessageIdInvalidError(request=None)
                self.sent.append((chat_id, text, reply_to))

        gone = _Gone()
        asyncio.run(send_chat_reply(gone, 7, 3, "收到"))
        self.assertEqual(gone.sent, [(7, "收到", None)])

        class _Down(_Client):
            def is_connected(self):
                return False

        with self.assertRaises(ReplyUnavailable):
            asyncio.run(send_chat_reply(_Down(), 7, 3, "收到"))

    def test_reply_handles_only_earlier_messages(self):
        sample(self.store, 1, received_at=1_000)
        sample(self.store, 2, received_at=3_000)
        handled = self.store.handle_chat_before(7, 2_000)
        self.assertEqual([item["message_id"] for item in handled], [1])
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
            bot_token="",
            bot_chat_id="",
            bot_heartbeat=True,
        )
        self.assertTrue(should_track(_event(group=True, mentioned=True), settings))
        self.assertFalse(should_track(_event(group=True, mentioned=False), settings))
        named = _event(group=True, mentioned=False)
        named.message.message = "please git pull @Andy075501 and update"
        self.assertTrue(should_track(named, settings, username="andy075501"))
        self.assertTrue(mentions_account(named.message, "andy075501"))
        named.message.message = "please git pull @andy0755010"
        self.assertFalse(should_track(named, settings, username="andy075501"))
        named.message.message = "please git pull the repos"
        self.assertFalse(should_track(named, settings, username="andy075501"))
        self.assertFalse(should_track(_event(channel=True), settings))
        self.assertTrue(should_track(_event(private=True), settings))
        always = Settings(**{**settings.__dict__, "watch_always": ("JSYW 技术支持", "yw_jssupport")})
        self.assertTrue(names_always_watched(always, "JSYW 技术支持"))
        self.assertTrue(names_always_watched(always, "yw_jssupport"))
        class _Title:
            text = "JSYW 技术支持"
        class _Folder:
            title = _Title()
        self.assertTrue(names_always_watched(always, folder_title(_Folder())))
        self.assertTrue(should_track(_event(group=True, mentioned=False), always, ("JSYW 技术支持",)))
        group_title = "发版沟通群 · JSYW 技术支持"
        self.assertFalse(names_always_watched(settings, group_title, "yw_jssupport"))
        self.assertFalse(should_track(_event(group=True, mentioned=False), settings, (group_title,)))
        self.assertTrue(should_track(_event(group=True, mentioned=True), settings, (group_title,)))
        self.assertFalse(folder_is_watched(settings, group_title))
        self.assertFalse(folder_is_watched(settings, "JSYW 技术支持"))
        self.assertTrue(folder_is_watched(settings, "VIP"))

    def test_transport_error_keeps_session(self):
        self.assertFalse(session_must_drop("Connection to Telegram failed 5 time(s)"))
        self.assertTrue(
            session_must_drop(
                "The authorization key (session file) was used under two different IP addresses simultaneously, and can no longer be used."
            )
        )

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

    def test_drop_session_removes_session_files(self):
        base = Path(self.tmp.name) / "telegram"
        session = Path(f"{base}.session")
        journal = Path(f"{base}.session-journal")
        session.write_text("x")
        journal.write_text("y")
        drop_session(base)
        self.assertFalse(session.exists())
        self.assertFalse(journal.exists())

    def test_vip_uses_its_own_music_and_facetime_seconds(self):
        sample(self.store, 1, received_at=1_000)
        self.store.add_message(
            chat_id=8,
            message_id=2,
            chat_title="Bea",
            chat_type="private",
            sender_name="Bea",
            sender_id=4,
            username="bea",
            preview="稍后",
            received_at=1_000,
        )
        saved = self.store.add_vip("@Ada", 120, 180)
        self.assertEqual(saved["name"], "Ada")
        with self.assertRaises(ValueError):
            self.store.add_vip("ada", 200, 200)
        now = 1_000 + 150
        vips = self.store.list_vips()
        self.assertEqual(find_vip({"sender_name": "Ada", "chat_title": "Ada", "username": "ada"}, vips)["id"], saved["id"])
        music = overdue_items(
            self.store.unsnoozed_pending(now, chat_type="private"),
            now,
            600,
            vips,
            "music_after_seconds",
        )
        self.assertEqual([item["sender_name"] for item in music], ["Ada"])
        calls = overdue_items(self.store.unsnoozed_pending(now), now, 900, vips, "facetime_after_seconds")
        self.assertEqual(calls, [])
        calls = overdue_items(self.store.unsnoozed_pending(1_000 + 180), 1_000 + 180, 900, vips, "facetime_after_seconds")
        self.assertEqual([item["sender_name"] for item in calls], ["Ada"])
        edited = self.store.update_vip(saved["id"], "Ada Lee", 90, 90)
        self.assertEqual(edited["name"], "Ada Lee")
        self.assertTrue(self.store.delete_vip(saved["id"]))
        self.assertEqual(self.store.list_vips(), [])

    def test_vip_only_ignores_everyone_else(self):
        sample(self.store, 1, received_at=1_000)
        self.store.add_message(
            chat_id=8,
            message_id=2,
            chat_title="Bea",
            chat_type="private",
            sender_name="Bea",
            sender_id=4,
            username="bea",
            preview="稍后",
            received_at=1_000,
        )
        self.store.add_vip("Ada", 120, 180)
        self.assertFalse(self.store.vip_only())
        self.assertEqual(len(self.store.inbox(now=2_000)["attention"]), 2)
        self.store.set_vip_only(True)
        self.assertTrue(self.store.vip_only())
        visible = self.store.inbox(now=2_000)
        self.assertEqual([item["sender_name"] for item in visible["attention"]], ["Ada"])
        self.assertEqual(
            [item["sender_name"] for item in self.store.due_for_reminder(2_000, 300, 900)],
            ["Ada"],
        )
        self.assertEqual(
            [item["sender_name"] for item in self.store.unsnoozed_pending(2_000)],
            ["Ada"],
        )
        vips = self.store.list_vips()
        self.assertFalse(allowed_when_vip_only({"sender_name": "Bea", "chat_title": "Bea", "username": "bea"}, vips, True))
        self.assertTrue(allowed_when_vip_only({"sender_name": "Ada", "chat_title": "群", "username": ""}, vips, True))
        self.store.set_vip_only(False)
        self.assertEqual(len(self.store.inbox(now=2_000)["attention"]), 2)

    def test_reply_during_an_active_chat_is_not_a_reminder(self):
        self.assertFalse(self.store.chat_grace())
        self.store.note_outgoing(7, 1_000)
        self.assertFalse(self.store.in_active_chat(7, 1_100))
        self.store.set_chat_grace(True)
        self.assertTrue(self.store.chat_grace())
        self.assertTrue(self.store.in_active_chat(7, 1_000))
        self.assertTrue(self.store.in_active_chat(7, 1_000 + 180))
        self.assertFalse(self.store.in_active_chat(7, 1_000 + 181))
        self.assertFalse(self.store.in_active_chat(8, 1_100))
        self.store.note_outgoing(7, 900)
        self.assertTrue(self.store.in_active_chat(7, 1_100))
        self.assertEqual(self.store.chat_grace_seconds(), 180)
        self.store.set_chat_grace(True, 60)
        self.assertEqual(self.store.chat_grace_seconds(), 60)
        self.assertTrue(self.store.in_active_chat(7, 1_000 + 60))
        self.assertFalse(self.store.in_active_chat(7, 1_000 + 61))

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
        self.assertEqual(mask_label("+8613800138000"), "+8613800138***")
        self.assertIn("终端", call_failure_reason("untrusted"))
        self.assertIn("直接以呼叫", call_failure_reason(""))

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

    def test_bot_forward_needs_token_and_chat_and_formats_private_text(self):
        self.assertEqual(
            format_forward(chat_title="Ada", chat_type="private", sender_name="Ada", preview="在吗"),
            "⭕ 私聊 · Ada\n在吗",
        )
        self.assertTrue(format_forward(
            chat_title="Ada", chat_type="private", sender_name="Ada", preview="在吗", handled=True,
        ).startswith("🟢 "))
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
            bot_token="",
            bot_chat_id="",
            bot_heartbeat=True,
        )
        self.assertFalse(asyncio.run(forward_incoming(
            settings, chat_title="Ada", chat_type="private", sender_name="Ada", preview="在吗",
        )))
        sent = {}

        def poster(token, chat_id, text):
            sent["token"] = token
            sent["chat_id"] = chat_id
            sent["text"] = text

        enabled = Settings(**{**settings.__dict__, "bot_token": "123:abc", "bot_chat_id": "99"})
        self.assertTrue(asyncio.run(forward_incoming(
            enabled,
            chat_title="项目群",
            chat_type="group",
            sender_name="Ada",
            preview="看一下",
            poster=poster,
        )))
        self.assertEqual(sent, {"token": "123:abc", "chat_id": "99", "text": "⭕ 群 · 项目群\n来自 Ada\n看一下"})
        when = datetime(2026, 12, 8, 17, 0)
        self.assertEqual(heartbeat_slot(when), "2026-12-08 17")
        self.assertNotEqual(heartbeat_slot(when), heartbeat_slot(datetime(2026, 12, 8, 16, 59)))
        self.assertEqual(heartbeat_text(when, "wbAndy"), "心跳 2026-12-08 17:00 · wbAndy · 监听正常")
        beats = {}

        def beat(token, chat_id, text):
            beats["text"] = text

        self.assertTrue(asyncio.run(send_heartbeat(enabled, when, "wbAndy", poster=beat)))
        self.assertEqual(beats["text"], "心跳 2026-12-08 17:00 · wbAndy · 监听正常")
        self.assertIsNone(asyncio.run(send_heartbeat(settings, when, "wbAndy", poster=beat)))
        self.assertIsNone(problem_text("ready", ""))
        self.assertIn("手机号", problem_text("need_phone") or "")
        self.assertIn("验证码不正确", problem_text("need_code", "验证码不正确") or "")
        _recent_problems.clear()
        posted = []

        def capture(_token, _chat_id, text):
            posted.append(text)

        self.assertTrue(notify_problem(enabled, "报错\n尚未登录", poster=capture))
        self.assertFalse(notify_problem(enabled, "报错\n尚未登录", poster=capture))
        self.assertEqual(posted, ["报错\n尚未登录"])


if __name__ == "__main__":
    unittest.main()
