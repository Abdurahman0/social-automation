"""Approval 1 + buttons: versioned, single-use, stale buttons refused; edit/regenerate/reject; quiet texts."""

import asyncio
import re

from conftest import make_script, outbox_kinds, run_all_jobs

from socialauto.store import REJECTED, SCRIPT_PENDING, VOICE_WAITING
from socialauto.telegram_bot import (TelegramBot, script_keyboard, script_message, video_keyboard,
                                     voice_request_message)


def tokens_in(app, kind):
    return [i.payload["approval"] for i in app.outbox.pending(200) if i.kind == kind]


def press(bot, data, user=111):
    return asyncio.run(bot.handle_button(user, data))


def test_propose_sends_transcript_and_summary(app, fake_claude):
    video_id = app.workflow.request_new()
    assert run_all_jobs(app) == ["propose"]
    video = app.store.video(video_id)
    assert video["status"] == SCRIPT_PENDING and video["title"]
    assert outbox_kinds(app) == ["script_approval"]
    script = app.store.script(video_id)
    text = script_message(script, "10-noyabr, 19:00", dry_run=True)
    assert "Bu video nima haqida" in text and "To'liq matn" in text
    for scene in script["scenes"]:
        assert scene["narration"] in text.replace("&#x27;", "'")
    assert "#Octopus" in text and "Hook" in text and "Kim uchun" in text and "Uzunligi" in text
    token = tokens_in(app, "script_approval")[0]
    assert token not in text and "{" not in text            # no ids, no JSON (law 6)


def test_buttons_fit_telegram_and_carry_no_visible_ids():
    for kb in (script_keyboard("a1b2c3d4e5"), video_keyboard("a1b2c3d4e5")):
        for row in kb.inline_keyboard:
            for b in row:
                assert len(b.callback_data.encode()) <= 64
                assert "a1b2" not in b.text


def test_approve_asks_for_voice(app):
    bot = TelegramBot(app)
    video_id = app.workflow.request_new()
    run_all_jobs(app)
    token = tokens_in(app, "script_approval")[0]
    ok, reply = press(bot, f"s:a:{token}")
    assert ok and "tasdiqlandi" in reply
    assert app.store.video(video_id)["status"] == VOICE_WAITING
    assert "voice_request" in outbox_kinds(app)
    text = voice_request_message(app.store.script(video_id), app.settings, [])
    assert "O'qiladigan matn" in text and "Maslahatlar" in text and "soniya" in text


def test_button_is_single_use(app):
    bot = TelegramBot(app)
    app.workflow.request_new()
    run_all_jobs(app)
    token = tokens_in(app, "script_approval")[0]
    assert press(bot, f"s:a:{token}")[0]
    ok, reply = press(bot, f"s:a:{token}")
    assert not ok and "allaqachon" in reply


def test_edit_rewrites_and_old_buttons_stop_working(app, fake_claude):
    bot = TelegramBot(app)
    video_id = app.workflow.request_new()
    run_all_jobs(app)
    old = tokens_in(app, "script_approval")[0]
    ok, reply = press(bot, f"s:e:{old}")
    assert ok and "yozing" in reply
    fake_claude.queue.append(make_script(title="Shorter octopus version"))
    reply = asyncio.run(bot.handle_text(111, "Make the hook stronger"))
    assert "qayta yozilmoqda" in reply
    assert run_all_jobs(app) == ["rewrite"]
    assert "Make the hook stronger" in fake_claude.calls[-1][1]          # the note reaches Claude
    assert app.store.video(video_id)["script_version"] == 2
    new = tokens_in(app, "script_approval")[-1]
    assert new != old
    ok, reply = press(bot, f"s:a:{old}")                                  # stale button
    assert not ok
    assert press(bot, f"s:a:{new}")[0]


def test_regenerate_makes_a_new_idea(app, fake_claude):
    bot = TelegramBot(app)
    video_id = app.workflow.request_new()
    run_all_jobs(app)
    first_topic = app.store.script(video_id)["topic"]
    token = tokens_in(app, "script_approval")[0]
    assert press(bot, f"s:g:{token}")[0]
    assert run_all_jobs(app) == ["regenerate"]
    assert app.store.script(video_id)["topic"] != first_topic
    assert first_topic in fake_claude.calls[-1][1]                        # told to avoid the old topic


def test_reject_records_reason_as_lesson(app):
    bot = TelegramBot(app)
    video_id = app.workflow.request_new()
    run_all_jobs(app)
    token = tokens_in(app, "script_approval")[0]
    ok, reply = press(bot, f"s:r:{token}")
    assert ok and app.store.video(video_id)["status"] == REJECTED
    reply = asyncio.run(bot.handle_text(111, "too boring"))
    assert "Eslab qolindi" in reply
    assert any("too boring" in r["text"] for r in app.lessons.all())
    # the lesson is fed into the next prompt (law 11)
    assert "too boring" in app.claude._prompt("propose-idea", "x")


def test_unknown_button(app):
    ok, reply = press(TelegramBot(app), "zz:1")
    assert not ok


def test_only_owner_kinds_are_sent(app):
    """Law 5: anything that is not an approval, voice step, posted link or alert is silenced."""
    app.outbox.add("debug_info", text="internal")
    app.outbox.add("owner_action", text="🔑 login")

    class FakeBot:
        def __init__(self):
            self.sent = []

        async def send_message(self, chat_id, text, **kw):
            self.sent.append(text)

    bot = TelegramBot(app)
    bot.bot = FakeBot()
    asyncio.run(bot.deliver_outbox())
    assert bot.bot.sent == ["🔑 login"]
    assert not re.search(r"internal", " ".join(bot.bot.sent))


def test_sources_are_shown_as_names_not_links():
    from socialauto.telegram_bot import source_name
    assert source_name("Smithsonian Magazine: The Mystery of the Bell (https://www.smithsonianmag.com/x)") == "Smithsonian Magazine"
    assert source_name("https://example.com/only-a-link") == ""
