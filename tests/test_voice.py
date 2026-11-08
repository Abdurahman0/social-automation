"""The owner's voice (law 14): intake of every file kind, limits, newest voice wins, unsolicited voices,
reminder + slot move, script-vs-speech mismatch buttons, and Whisper captions synced to the voice."""

import asyncio
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import SAMPLE_TEXT, SAMPLE_VOICE, outbox_kinds, run_all_jobs

from socialauto.db import parse_iso
from socialauto.store import (RENDERING, VIDEO_PENDING, VOICE_CHECK, VOICE_PROCESSING, VOICE_WAITING)
from socialauto.telegram_bot import TelegramBot
from socialauto.voice import check_upload, compare, scene_starts, voice_problems, Word


def waiting_video(app):
    bot = TelegramBot(app)
    video_id = app.workflow.request_new()
    run_all_jobs(app)
    token = next(i.payload["approval"] for i in app.outbox.pending(50) if i.kind == "script_approval")
    assert asyncio.run(bot.handle_button(111, f"s:a:{token}"))[0]
    return bot, video_id


def copy_download(src: Path):
    async def download(dest: Path) -> None:
        shutil.copyfile(src, dest)
    return download


def make_media(tmp_path: Path, name: str, video: bool) -> Path:
    out = tmp_path / name
    args = ["ffmpeg", "-y", "-loglevel", "error"]
    if video:
        args += ["-f", "lavfi", "-i", "color=c=gray:s=240x240:d=12", "-i", str(SAMPLE_VOICE), "-shortest",
                 "-c:v", "libx264", "-c:a", "aac"]
    else:
        args += ["-i", str(SAMPLE_VOICE)]
        args += ["-c:a", "libopus"] if name.endswith(".ogg") else []
    subprocess.run(args + [str(out)], check=True)
    return out


# --- intake rules ----------------------------------------------------------------------------------------------

def test_check_upload_rules():
    assert check_upload("voice", 300_000, 20).ok
    assert check_upload("audio", 1_000_000, 20, "audio/mpeg", "take.mp3").suffix == ".mp3"
    assert check_upload("document", 1_000, 20, "audio/x-m4a", "voice.m4a").ok
    assert check_upload("document", 1_000, 20, "", "voice.opus").ok
    assert check_upload("video_note", 1_000, 20).ok and check_upload("video", 1_000, 20).ok
    assert check_upload("document", 1_000, 20, "application/pdf", "script.pdf").reason == "type"
    assert check_upload("document", 1_000, 20, "image/png", "a.png").reason == "type"
    assert check_upload("voice", 21_000_000, 20).reason == "size"


@pytest.mark.parametrize("kind,name,mime,video", [
    ("voice", "v.ogg", "audio/ogg", False),
    ("audio", "v.mp3", "audio/mpeg", False),
    ("document", "v.wav", "audio/wav", False),
    ("video_note", "v.mp4", "video/mp4", True),
    ("video", "v.mp4", "video/mp4", True),
])
def test_every_kind_is_accepted_and_processed(app, tmp_path, kind, name, mime, video):
    bot, video_id = waiting_video(app)
    src = make_media(tmp_path, name, video) if name != "v.wav" else SAMPLE_VOICE
    reply, markup = asyncio.run(bot.handle_upload(kind, src.stat().st_size, mime, name, copy_download(src)))
    assert "qabul qilindi" in reply and markup is None
    assert app.store.video(video_id)["status"] == VOICE_PROCESSING
    assert run_all_jobs(app, kinds_skip=("render",)) == ["process_voice"]
    assert app.store.video(video_id)["status"] == RENDERING
    voice = app.store.voice(app.store.video(video_id)["voice_id"])
    assert voice["status"] == "accepted" and voice["duration"] > 5 and voice["coverage"] >= 0.9
    assert Path(voice["raw_path"]).parent == app.settings.voices_dir      # raw file kept in data/voices/


def test_wrong_file_type_and_too_big(app, tmp_path):
    bot, video_id = waiting_video(app)
    reply, _ = asyncio.run(bot.handle_upload("document", 1000, "application/pdf", "x.pdf", copy_download(SAMPLE_VOICE)))
    assert "ovoz emas" in reply
    reply, _ = asyncio.run(bot.handle_upload("voice", 25_000_000, "audio/ogg", "", copy_download(SAMPLE_VOICE)))
    assert "20 MB" in reply and "ovozli xabar" in reply
    assert app.store.video(video_id)["status"] == VOICE_WAITING


def test_cleanup_normalizes_loudness_and_trims_silence(app):
    from socialauto.video import ffmpeg
    bot, video_id = waiting_video(app)
    asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "v.wav", copy_download(SAMPLE_VOICE)))
    run_all_jobs(app, kinds_skip=("render",))
    voice = app.store.voice(app.store.video(video_id)["voice_id"])
    loud = ffmpeg.loudness(Path(voice["clean_path"]))
    assert abs(loud["lufs"] - (-14)) < 2.0
    assert voice["duration"] < voice["levels"]["seconds"] - 0.5        # leading/trailing silence trimmed


# --- newest voice wins -----------------------------------------------------------------------------------------

def test_newest_voice_wins(app, tmp_path):
    bot, video_id = waiting_video(app)
    asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "a.wav", copy_download(SAMPLE_VOICE)))
    first = app.store.video(video_id)["voice_id"]
    run_all_jobs(app, kinds_skip=("render",))                       # first voice accepted; render queued
    assert app.store.video(video_id)["status"] == RENDERING
    # a re-recording while the video is being made: it is offered for this video and wins
    reply, markup = asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "b.wav", copy_download(SAMPLE_VOICE)))
    data = markup.inline_keyboard[0][0].callback_data
    assert data.startswith("vo:") and "uchun" in markup.inline_keyboard[0][0].text
    ok, reply = asyncio.run(bot.handle_button(111, data))
    assert ok
    second = app.store.video(video_id)["voice_id"]
    assert second != first
    assert app.store.voice(first)["status"] == "superseded"
    assert not [j for j in app.jobs.active(("render",)) if f":{first}" in (j["dedupe_key"] or "")]  # old render cancelled
    ran = run_all_jobs(app)
    assert ran.count("process_voice") == 1 and "render" in ran
    video = app.store.video(video_id)
    assert video["status"] == VIDEO_PENDING
    assert app.store.render(video["render_id"])["voice_id"] == second


def test_new_voice_after_video_ready_replaces_and_rerenders(app):
    bot, video_id = waiting_video(app)
    asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "a.wav", copy_download(SAMPLE_VOICE)))
    run_all_jobs(app)
    assert app.store.video(video_id)["status"] == VIDEO_PENDING
    old_token = app.store.pending_approval(video_id, "video")["id"]
    _, markup = asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "b.wav", copy_download(SAMPLE_VOICE)))
    assert asyncio.run(bot.handle_button(111, markup.inline_keyboard[0][0].callback_data))[0]
    assert app.store.approval(old_token)["status"] == "superseded"     # the old Approval 2 buttons stop working
    run_all_jobs(app)
    assert app.store.video(video_id)["status"] == VIDEO_PENDING
    assert app.store.pending_approval(video_id, "video")["id"] != old_token


# --- unsolicited voice -----------------------------------------------------------------------------------------

def test_unsolicited_voice_offers_new_video(app, fake_claude):
    bot = TelegramBot(app)
    reply, markup = asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "a.wav", copy_download(SAMPLE_VOICE)))
    assert "yangi video" in reply
    buttons = [b for row in markup.inline_keyboard for b in row]
    assert len(buttons) == 1 and buttons[0].callback_data.startswith("vn:")
    ok, reply = asyncio.run(bot.handle_button(111, buttons[0].callback_data))
    assert ok and "yangi video" in reply
    assert run_all_jobs(app) == ["plan_from_voice"]
    assert "Octopuses have three hearts" in fake_claude.calls[-1][1]   # Claude plans from the spoken text
    video = [v for v in app.store.videos() if v["origin"] == "voice"][0]
    token = app.store.pending_approval(video["id"], "script")["id"]
    ok, reply = asyncio.run(bot.handle_button(111, f"s:a:{token}"))
    assert ok and "Ovozingiz bor" in reply                          # no second voice request
    assert "voice_request" not in outbox_kinds(app)
    run_all_jobs(app)
    assert app.store.video(video["id"])["status"] == VIDEO_PENDING
    # used voice buttons cannot be pressed again
    assert not asyncio.run(bot.handle_button(111, buttons[0].callback_data))[0]


def test_unsolicited_voice_lists_videos_newest_first(app):
    bot = TelegramBot(app)
    ids = []
    for _ in range(2):                                              # two videos waiting for a voice
        v = app.workflow.request_new()
        run_all_jobs(app)
        token = app.store.pending_approval(v, "script")["id"]
        asyncio.run(bot.handle_button(111, f"s:a:{token}"))
        ids.append(v)
    _, markup = asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "a.wav", copy_download(SAMPLE_VOICE)))
    data = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert data[0].endswith(f":{ids[1]}") and data[1].endswith(f":{ids[0]}") and data[-1].startswith("vn:")


# --- reminder and slot move ------------------------------------------------------------------------------------

def test_one_reminder_then_quiet_slot_move(app, clock):
    bot, video_id = waiting_video(app)
    slot = parse_iso(app.store.video(video_id)["slot_at"])
    clock.now = slot - timedelta(hours=4)
    app.workflow.tick()
    assert outbox_kinds(app).count("voice_reminder") == 0
    clock.now = slot - timedelta(hours=2, minutes=50)
    app.workflow.tick()
    app.workflow.tick()
    assert outbox_kinds(app).count("voice_reminder") == 1           # exactly one
    clock.now = slot + timedelta(minutes=1)
    before = len(app.outbox.pending(200))
    app.workflow.tick()
    new_slot = parse_iso(app.store.video(video_id)["slot_at"])
    assert new_slot > slot and new_slot - slot == timedelta(days=1)
    assert len(app.outbox.pending(200)) == before                    # moved quietly
    assert app.store.video(video_id)["status"] == VOICE_WAITING


# --- script vs speech ------------------------------------------------------------------------------------------

def test_mismatch_asks_owner_with_buttons(app, transcriber):
    bot, video_id = waiting_video(app)
    transcriber.text = "Octopuses have three hearts."                 # most of the script is missing
    asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "a.wav", copy_download(SAMPLE_VOICE)))
    run_all_jobs(app)
    assert app.store.video(video_id)["status"] == VOICE_CHECK
    item = [i for i in app.outbox.pending(50) if i.kind == "voice_check"][0]
    from socialauto.telegram_bot import voice_check_keyboard, voice_check_message
    text = voice_check_message("T", item.payload["problems"])
    assert "eshitilmadi" in text
    labels = [b.text for row in voice_check_keyboard(item.payload["approval"]).inline_keyboard for b in row]
    assert labels == ["▶️ Shu holicha davom et", "🎙 Qayta yozib yuboraman"]
    assert any(r["stage"] == "voice" for r in app.lessons.all())     # recorded; becomes a tip next time
    assert any("matnni oxirigacha" in t for t in app.lessons.voice_tips())
    ok, reply = asyncio.run(bot.handle_button(111, f"c:k:{item.payload['approval']}"))
    assert ok and app.store.video(video_id)["status"] == RENDERING


def test_mismatch_redo_waits_for_new_voice(app, transcriber):
    bot, video_id = waiting_video(app)
    transcriber.text = "Something completely different was said here today by me."
    asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "a.wav", copy_download(SAMPLE_VOICE)))
    run_all_jobs(app)
    token = app.store.pending_approval(video_id, "voice_check")["id"]
    ok, reply = asyncio.run(bot.handle_button(111, f"c:r:{token}"))
    assert ok and app.store.video(video_id)["status"] == VOICE_WAITING


def test_compare_small_differences_are_fine():
    words = [Word(w, i * 0.3, i * 0.3 + 0.25) for i, w in enumerate(
        "Octopuses have got three hearts. Two pump blood to the gills and one pumps it to the rest of the body. "
        "When an octopus swims that third heart stops.".split())]
    c = compare(SAMPLE_TEXT, words)
    assert c.coverage > 0.9 and not c.missing
    assert voice_problems(c, 10, 59, 0.75) == []
    assert voice_problems(c, 70, 59, 0.75)[0].startswith("too_long")


def test_scene_starts_follow_spoken_words():
    words = [Word(w, 1.0 + i * 0.5, 1.0 + i * 0.5 + 0.4) for i, w in enumerate("one two three four five six".split())]
    starts = scene_starts(["one two", "three four", "five six"], words)
    assert starts == [0.0, 2.0, 3.0]


# --- real Whisper: captions follow the recorded voice -----------------------------------------------------------

@pytest.mark.render
def test_whisper_captions_are_synced_to_the_voice(settings, tmp_path):
    from socialauto.video import captions, quality
    from socialauto.voice import WhisperTranscriber, process
    models = Path(__file__).resolve().parent.parent / "models" / "whisper"
    pv = process(SAMPLE_VOICE, tmp_path / "v", settings.voice, WhisperTranscriber(settings.voice, models), "en")
    assert compare(SAMPLE_TEXT, pv.words).coverage > 0.85
    lines = captions.group(pv.words)
    voice = quality._decode_mono(pv.clean_path)
    ok, total = quality.lines_on_speech(lines, voice)
    assert total >= 6 and ok == total
    # word timestamps sit where the voice actually is: the first word starts right after the trimmed lead-in
    assert pv.words[0].start < 0.6 and pv.words[-1].end <= pv.duration + 0.1
