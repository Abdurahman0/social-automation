"""Real end-to-end DRY-RUN demo (proof for Task 01 + Task 02).

Everything is real except the owner's thumb on the buttons and the owner's throat:
- Claude (Claude Code CLI, account 1) writes the idea and script;
- Approval 1 is rendered exactly as the bot sends it (recorded instead of sent: the bot token is an owner step);
- the "owner's voice" is a TEST clip made with Kokoro from the approved transcript and saved as
  tests/fixtures/sample_voice_demo.wav (law 14: TTS is only ever a test fixture);
- the voice goes through the real intake, ffmpeg cleanup, faster-whisper transcription and script comparison;
- the video is rendered for real (free Pollinations images, captions from the spoken words), the quality gate runs;
- Approval 2 -> "Post now" -> dry-run posts to YouTube AND Instagram (data/dryrun_posts.json).

Run (memory-capped, law 9):
    systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=1G -p OOMPolicy=continue -- \
        .venv/bin/python scripts/demo.py
Output: proof/ (demo.mp4, thumb_youtube.jpg, cover_instagram.jpg, telegram_messages.md, ...).
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from socialauto import content as content_mod  # noqa: E402
from socialauto.app import build_app  # noqa: E402
from socialauto.config import load_settings  # noqa: E402
from socialauto.logging_setup import setup_logging  # noqa: E402
from socialauto.telegram_bot import TelegramBot  # noqa: E402

PROOF = ROOT / "proof"
DEMO_ROOT = ROOT / "work" / "demo"


class RecordingBot:
    """Stands in for Telegram's bot object: records every message exactly as it would be sent."""

    def __init__(self):
        self.messages: list[dict] = []

    @staticmethod
    def _buttons(markup):
        if not markup:
            return []
        return [[b.text for b in row] for row in markup.inline_keyboard]

    async def send_message(self, chat_id, text, parse_mode=None, reply_markup=None, **kw):
        self.messages.append({"from": "bot", "type": "text", "text": text, "buttons": self._buttons(reply_markup)})

    async def send_media_group(self, chat_id, media, **kw):
        self.messages.append({"from": "bot", "type": "photos", "captions": [m.caption for m in media]})

    async def send_video(self, chat_id, f, caption=None, reply_markup=None, **kw):
        self.messages.append({"from": "bot", "type": "video", "text": caption, "buttons": self._buttons(reply_markup),
                              "file": Path(f.name).name})

    def owner(self, text: str, kind: str = "text") -> None:
        self.messages.append({"from": "owner", "type": kind, "text": text})

    def reply(self, text: str, markup=None) -> None:
        self.messages.append({"from": "bot", "type": "text", "text": text, "buttons": self._buttons(markup)})


def prepare_root() -> Path:
    """A separate project root for the demo (its own data/), sharing config, assets and models."""
    if DEMO_ROOT.exists():
        shutil.rmtree(DEMO_ROOT)
    DEMO_ROOT.mkdir(parents=True)
    for name in ("assets", "models", "bin"):
        (DEMO_ROOT / name).symlink_to(ROOT / name)
    shutil.copy(ROOT / "config.toml", DEMO_ROOT / "config.toml")
    return DEMO_ROOT


def run_jobs(app, now=None, limit=20) -> list[str]:
    ran = []
    for _ in range(limit):
        job = app.jobs.claim_next(now=(now or app.clock()).isoformat())
        if not job:
            break
        t = time.time()
        print(f"  job {job.kind} …", flush=True)
        app.workflow.run_job(job)
        print(f"  job {job.kind} done in {time.time() - t:.0f}s", flush=True)
        ran.append(job.kind)
    return ran


def tg_to_md(text: str) -> str:
    text = re.sub(r"</?b>", "**", text or "")
    text = re.sub(r"</?i>", "_", text)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text)


def write_transcript(bot: RecordingBot, path: Path) -> None:
    out = ["# Telegram messages of the demo (exactly as the bot sends them)\n",
           "Recorded by the dry-run demo (`scripts/demo.py`). The real bot token is an owner step, so the messages were "
           "captured instead of sent; texts, buttons and media are identical.\n"]
    for m in bot.messages:
        who = "🤖 **Bot**" if m["from"] == "bot" else "👤 **Egasi (owner)**"
        out.append(f"\n---\n\n{who} — _{m['type']}_\n")
        if m["type"] == "photos":
            out.append("\n".join(f"- 🖼 {c}" for c in m["captions"]))
        else:
            if m["type"] == "video":
                out.append(f"🎬 *[video: {m['file']}]*\n")
            out.append(tg_to_md(m.get("text", "")))
        if m.get("buttons"):
            out.append("\n\nTugmalar: " + " · ".join(f"`[{b}]`" for row in m["buttons"] for b in row))
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def write_chat_html(bot: RecordingBot, path: Path, thumbs: dict[str, str]) -> None:
    """A Telegram-like rendering of the same messages (screenshotted for proof)."""
    rows = []
    for m in bot.messages:
        side = "me" if m["from"] == "owner" else "bot"
        if m["type"] == "photos":
            imgs = "".join(f'<figure><img src="{thumbs[c.split(" ")[0]]}"><figcaption>{html.escape(c)}</figcaption></figure>'
                           for c in m["captions"])
            rows.append(f'<div class="msg {side} photos">{imgs}</div>')
            continue
        body = m.get("text", "") or ""
        if m["from"] == "owner":
            body = html.escape(body)
        body = body.replace("\n", "<br>")
        media = '<div class="vid">▶ 1080×1920 video</div>' if m["type"] == "video" else ""
        if m["type"] == "voice":
            media = '<div class="voice">🎙 ▮▮▯▮▮▮▯▮▯▮▮▯▮▮▮ 0:32</div>'
            body = ""
        btns = "".join('<div class="row">' + "".join(f"<span>{html.escape(b)}</span>" for b in row) + "</div>"
                       for row in m.get("buttons") or [])
        rows.append(f'<div class="msg {side}">{media}<div class="text">{body}</div>'
                    + (f'<div class="kb">{btns}</div>' if btns else "") + "</div>")
    css = """body{margin:0;background:#0e1621;font:15px/1.45 -apple-system,Segoe UI,Roboto,sans-serif;color:#fff}
.head{position:sticky;top:0;background:#17212b;padding:14px 18px;font-weight:600;border-bottom:1px solid #0b121a}
.head small{display:block;color:#7f91a4;font-weight:400}.chat{max-width:560px;margin:0 auto;padding:16px 12px 40px}
.msg{max-width:88%;margin:8px 0;padding:9px 12px;border-radius:14px;background:#182533;word-wrap:break-word}
.msg.me{margin-left:auto;background:#2b5278}.text b{font-weight:700}.kb{margin-top:8px}.row{display:flex;gap:6px;margin-top:6px}
.row span{flex:1;text-align:center;background:#24394d;border-radius:8px;padding:8px 6px;font-size:13px;color:#cfe3ff}
.photos{display:flex;gap:6px;background:none;padding:0}.photos figure{margin:0;flex:1}.photos img{width:100%;border-radius:10px;display:block}
.photos figcaption{font-size:11px;color:#7f91a4;margin-top:4px}.vid{background:#000;border-radius:10px;height:160px;display:grid;place-items:center;color:#aaa;margin-bottom:8px}
.voice{color:#cfe3ff}"""
    path.write_text(f"<!doctype html><meta charset=utf-8><style>{css}</style><div class=head>Social Automation bot"
                    f"<small>dry-run demo · recorded messages</small></div><div class=chat>{''.join(rows)}</div>",
                    encoding="utf-8")


def main() -> int:
    PROOF.mkdir(exist_ok=True)
    root = prepare_root()
    settings = load_settings(root / "config.toml", ROOT / ".env", root=root)
    settings = replace(settings, dry_run=True, allowed_user_ids=frozenset({1}))
    setup_logging(settings.logs_dir)
    app = build_app(settings)
    tg = TelegramBot(app)
    rec = RecordingBot()
    tg.bot = rec
    log: list[str] = []
    started = time.time()

    def step(text: str) -> None:
        line = f"[{time.time() - started:6.0f}s] {text}"
        print(line, flush=True)
        log.append(line)

    step("1. Claude proposes an idea and writes the script (real Claude Code CLI, account 1)")
    rec.owner("/new")
    rec.reply(asyncio.run(tg.new_reply(None)))               # queues the idea exactly as /new does
    video_id = app.store.videos()[0]["id"]
    run_jobs(app)
    asyncio.run(tg.deliver_outbox())
    script = app.store.script(video_id)
    step(f"   idea: {script['title']!r} ({content_mod.word_count(content_mod.transcript(script))} words)")

    step("2. Approval 1: the owner presses ✅ Tasdiqlash")
    token = app.store.pending_approval(video_id, "script")["id"]
    rec.owner("✅ Tasdiqlash", "button")
    ok, reply = asyncio.run(tg.handle_button(1, f"s:a:{token}"))
    assert ok, reply
    rec.reply(reply)
    asyncio.run(tg.deliver_outbox())                          # the "please record" message

    step("3. The owner records the transcript (TEST clip: tests/fixtures/sample_voice_demo.wav, made with Kokoro)")
    sample = ROOT / "tests" / "fixtures" / "sample_voice_demo.wav"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_test_voice.py"), "demo",
                    content_mod.transcript(script)], check=True, capture_output=True)
    ogg = root / "voice_message.ogg"                          # a Telegram voice message is Opus in OGG
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(sample), "-c:a", "libopus", "-b:a", "48k",
                    str(ogg)], check=True)

    async def download(dest: Path) -> None:
        shutil.copyfile(ogg, dest)
    rec.owner("(ovozli xabar)", "voice")
    reply, markup = asyncio.run(tg.handle_upload("voice", ogg.stat().st_size, "audio/ogg", "", download))
    rec.reply(reply, markup)
    step(f"   bot: {reply[:90]}")

    step("4. Voice cleanup + Whisper + comparison, then render with free images + quality gate")
    run_jobs(app)
    video = app.store.video(video_id)
    voice = app.store.voice(video["voice_id"])
    step(f"   voice: {voice['duration']:.1f}s, coverage {voice['coverage']:.0%}, levels {voice['levels']}")
    render = app.store.render(video["render_id"])
    gate = render["report"]["quality"]
    step(f"   render: {render['duration']:.1f}s, quality gate {'PASSED' if gate['passed'] else 'FAILED'}")
    asyncio.run(tg.deliver_outbox())                          # Approval 2: thumbnails + video

    step("5. Approval 2: the owner presses 🚀 Hozir joylash")
    token = app.store.pending_approval(video_id, "video")["id"]
    rec.owner("🚀 Hozir joylash", "button")
    ok, reply = asyncio.run(tg.handle_button(1, f"v:n:{token}"))
    assert ok, reply
    rec.reply(reply)
    run_jobs(app)
    run_jobs(app, now=app.clock() + timedelta(minutes=6))     # YouTube "went public" check
    asyncio.run(tg.deliver_outbox())                          # the posted message
    video = app.store.video(video_id)
    posts = app.store.posts_for(video_id)
    step(f"   video status: {video['status']}; posts: {[(p['platform'], p['status']) for p in posts]}")

    # --- proof files ------------------------------------------------------------------------------------
    shutil.copy(render["video_path"], PROOF / "demo.mp4")
    shutil.copy(render["thumb_youtube"], PROOF / "thumb_youtube.jpg")
    shutil.copy(render["cover_instagram"], PROOF / "cover_instagram.jpg")
    shutil.copy(settings.dryrun_posts_path, PROOF / "dryrun_posts.json")
    (PROOF / "quality_gate.json").write_text(json.dumps(gate, indent=1, ensure_ascii=False), encoding="utf-8")
    (PROOF / "script.json").write_text(json.dumps(app.store.script(video_id), indent=1, ensure_ascii=False),
                                       encoding="utf-8")
    words = voice["words"]
    (PROOF / "voice_transcript.json").write_text(json.dumps(
        {"transcript": voice["transcript"], "duration": voice["duration"], "coverage": voice["coverage"],
         "levels": voice["levels"], "words": words}, indent=1, ensure_ascii=False), encoding="utf-8")
    frames = PROOF / "frames"
    frames.mkdir(exist_ok=True)
    from socialauto.video import ffmpeg
    for k, w in enumerate(words[:: max(1, len(words) // 5)][:5]):
        t = (w["s"] + w["e"]) / 2
        ffmpeg.frame_at(Path(render["video_path"]), t, frames / f"frame_{k + 1}_{t:05.2f}s_{re.sub(r'[^a-z]', '', w['w'].lower())}.jpg")
    write_transcript(rec, PROOF / "telegram_messages.md")
    write_chat_html(rec, PROOF / "telegram_chat.html", {"YouTube": "thumb_youtube.jpg", "Instagram": "cover_instagram.jpg"})
    (PROOF / "demo_log.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    step("done: proof/ written")
    return 0 if video["status"] == "posted" and gate["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
