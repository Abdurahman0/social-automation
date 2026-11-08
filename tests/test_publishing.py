"""Posting to both platforms: idempotent, independent, retried, dry-run safe, and announced exactly once."""

import asyncio
import json
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import make_script, outbox_kinds, run_all_jobs
from PIL import Image

from socialauto.db import parse_iso
from socialauto.publishing.dryrun import DryRunLog
from socialauto.publishing.instagram import (DryRunInstagramClient, InstagramAuthError, InstagramPublishLimit,
                                             InstagramRetryable)
from socialauto.publishing.publisher import instagram_caption, youtube_description
from socialauto.publishing.youtube import DryRunYouTubeClient, YouTubeQuotaError, YouTubeRetryable
from socialauto.store import PARTIAL, POSTED, SCHEDULED, VIDEO_PENDING, VOICE_WAITING
from socialauto.telegram_bot import TelegramBot, published_message


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("media")
    video = d / "video.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=1080x1920:d=2",
                    "-f", "lavfi", "-i", "sine=f=440:d=2", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(video)], check=True)
    yt, ig = d / "thumb_youtube.jpg", d / "cover_instagram.jpg"
    Image.new("RGB", (1280, 720), (20, 20, 40)).save(yt)
    Image.new("RGB", (1080, 1920), (20, 20, 40)).save(ig)
    return video, yt, ig


def ready_video(app, media, title="Three Hearts"):
    """A video waiting for Approval 2, with real files (no render needed)."""
    store = app.store
    video_id = store.create_video("drafting", slot_at=app.workflow.next_slot())
    store.add_script(video_id, make_script(title=title))
    render_id, _ = store.add_render(video_id, 1, None)
    v, yt, ig = media
    store.update_render(render_id, status="ready", video_path=str(v), thumb_youtube=str(yt), cover_instagram=str(ig),
                        duration=2.0, title=title, caption="A short caption.", hashtags=["Octopus", "Facts"])
    store.set_status(video_id, VIDEO_PENDING, render_id=render_id)
    token = store.open_approval(video_id, "video", render_id, app.settings.dry_run)
    app.outbox.add("video_approval", video_id=video_id, approval=token)
    return video_id, token


def press(app, data):
    return asyncio.run(TelegramBot(app).handle_button(111, data))


def entries(app, platform=None):
    items = DryRunLog(app.settings.dryrun_posts_path).read()
    return [e for e in items if platform is None or e["platform"] == platform]


def test_post_now_posts_to_both_and_announces_once(app, media, clock):
    video_id, token = ready_video(app, media)
    ok, reply = press(app, f"v:n:{token}")
    assert ok and "hozir" in reply and "Sinov" in reply
    ran = run_all_jobs(app)
    assert sorted(ran) == ["post_instagram", "post_youtube"]
    clock.advance(minutes=6)
    ran = run_all_jobs(app)
    assert ran == ["verify_youtube"]
    assert app.store.video(video_id)["status"] == POSTED
    assert len(entries(app, "youtube")) == 1 and len(entries(app, "instagram")) == 1
    assert outbox_kinds(app).count("published") == 1
    yt = entries(app, "youtube")[0]
    assert yt["privacy"] == "public" and "#Shorts" in yt["description"]
    assert "#Octopus" in entries(app, "instagram")[0]["caption"]
    text, markup = published_message("Three Hearts", app.store.posts_for(video_id))
    assert "Sinov rejimi" in text and markup is None and "dryrun" not in text


def test_scheduled_slot_uses_publish_at(app, media, clock):
    video_id, token = ready_video(app, media)
    assert press(app, f"v:a:{token}")[0]
    slot = parse_iso(app.store.video(video_id)["slot_at"])
    assert slot > clock()
    assert run_all_jobs(app) == ["post_youtube"]              # Instagram waits for the slot
    yt = entries(app, "youtube")[0]
    assert yt["privacy"] == "private" and yt["publish_at"].startswith(slot.strftime("%Y-%m-%dT%H:%M"))
    assert entries(app, "instagram") == []
    clock.now = slot + timedelta(minutes=6)
    assert sorted(run_all_jobs(app)) == ["post_instagram", "verify_youtube"]
    assert app.store.video(video_id)["status"] == POSTED


def test_rerunning_jobs_never_duplicates(app, media, clock):
    video_id, token = ready_video(app, media)
    press(app, f"v:n:{token}")
    run_all_jobs(app)
    for post in app.store.posts_for(video_id):                # a second run of both jobs (e.g. after a crash)
        app.workflow.handlers()[f"post_{post['platform']}"]({"post_id": post["id"], "video_id": video_id})
    assert len(entries(app, "youtube")) == 1 and len(entries(app, "instagram")) == 1


def test_crash_after_upload_is_found_by_marker(app, media):
    """The upload went through but the process died before saving the id: the marker finds it."""
    video_id, token = ready_video(app, media)
    press(app, f"v:n:{token}")
    post = [p for p in app.store.posts_for(video_id) if p["platform"] == "youtube"][0]
    from socialauto.publishing.youtube import UploadRequest
    render = app.store.render(post["render_id"])
    app.youtube.upload(UploadRequest(Path(render["video_path"]), None, "t", "d", [], None, post["marker"]), lambda f: 0)
    run_all_jobs(app)
    assert len(entries(app, "youtube")) == 1
    assert app.store.post(post["id"])["remote_id"] == entries(app, "youtube")[0]["remote_id"]


def test_one_platform_failing_does_not_block_the_other(app, media, clock):
    video_id, token = ready_video(app, media)
    app.instagram.fail_next = [InstagramRetryable("Instagram is busy", 600)] * 2
    press(app, f"v:n:{token}")
    run_all_jobs(app)
    clock.advance(minutes=6)
    run_all_jobs(app)
    posts = {p["platform"]: p for p in app.store.posts_for(video_id)}
    assert posts["youtube"]["status"] == "published"          # YouTube went out meanwhile
    assert posts["instagram"]["status"] != "published"
    assert outbox_kinds(app).count("published") == 0          # no message until both are done
    for _ in range(6):                                        # back-off passes: retried until it works
        clock.advance(minutes=15)
        run_all_jobs(app)
    assert app.store.post(posts["instagram"]["id"])["status"] == "published"
    assert app.store.video(video_id)["status"] == POSTED
    assert len(entries(app, "instagram")) == 1 and outbox_kinds(app).count("published") == 1


def test_partial_failure_then_owner_retry(app, media, clock):
    video_id, token = ready_video(app, media)
    app.youtube.fail_next = [YouTubeRetryable("HTTP 503")] * 20
    press(app, f"v:n:{token}")
    for _ in range(12):
        run_all_jobs(app)
        clock.advance(hours=1)
    posts = {p["platform"]: p for p in app.store.posts_for(video_id)}
    assert posts["youtube"]["status"] == "failed" and posts["instagram"]["status"] == "published"
    assert app.store.video(video_id)["status"] == PARTIAL
    text, markup = published_message("Three Hearts", app.store.posts_for(video_id))
    assert "joylab bo'lmadi" in text
    retry = markup.inline_keyboard[0][0].callback_data
    app.youtube.fail_next = []
    ok, _ = press(app, retry)
    assert ok
    run_all_jobs(app)
    clock.advance(minutes=6)
    run_all_jobs(app)
    assert app.store.video(video_id)["status"] == POSTED
    assert len(entries(app, "youtube")) == 1 and len(entries(app, "instagram")) == 1
    assert any(r["stage"] == "upload" for r in app.lessons.all())     # the failure is a lesson


def test_dry_run_approval_never_authorizes_a_real_post(app, media):
    video_id, token = ready_video(app, media)               # approval given in dry-run
    press(app, f"v:n:{token}")
    log = DryRunLog(app.settings.dryrun_posts_path)

    class LiveYouTube(DryRunYouTubeClient):
        dry_run = False

    class LiveInstagram(DryRunInstagramClient):
        dry_run = False
    app.publisher.youtube = LiveYouTube(log, app.clock)
    app.publisher.instagram = LiveInstagram(log, app.clock)
    run_all_jobs(app)
    assert entries(app) == []                                # nothing was posted
    assert app.store.video(video_id)["status"] == VIDEO_PENDING
    assert all(p["status"] == "cancelled" for p in app.store.db.query("SELECT status FROM posts"))
    item = [i for i in app.outbox.pending(50) if i.kind == "video_approval"][-1]
    assert item.payload.get("reapprove")


def test_auth_expired_alerts_once_a_day_and_postpones(app, media, clock):
    video_id, token = ready_video(app, media)
    app.instagram.fail_next = [InstagramAuthError("code 190")] * 5
    press(app, f"v:n:{token}")
    run_all_jobs(app)
    alerts = [i for i in app.outbox.pending(50) if i.kind == "owner_action"]
    assert len(alerts) == 1 and "instagram-connect" in alerts[0].payload["text"]
    clock.advance(minutes=31)
    run_all_jobs(app)
    assert len([i for i in app.outbox.pending(50) if i.kind == "owner_action"]) == 1   # not repeated
    ig_job = [j for j in app.jobs.active(("post_instagram",))]
    assert ig_job and ig_job[0]["attempts"] == 0              # postponing does not use up attempts


def test_publish_limit_alert_has_tashkent_reopen_time(app, media):
    video_id, token = ready_video(app, media)
    app.instagram.quota_used = 50
    press(app, f"v:n:{token}")
    run_all_jobs(app)
    limits = [i for i in app.outbox.pending(50) if i.kind == "limit"]
    assert len(limits) == 1 and "Toshkent" in limits[0].payload["text"] and "Instagram" in limits[0].payload["text"]


def test_youtube_quota_waits_for_pacific_midnight(app, media):
    video_id, token = ready_video(app, media)
    app.youtube.fail_next = [YouTubeQuotaError("quotaExceeded")]
    press(app, f"v:n:{token}")
    run_all_jobs(app)
    job = app.jobs.active(("post_youtube",))[0]
    assert parse_iso(job["run_after"]).astimezone(__import__("zoneinfo").ZoneInfo("America/Los_Angeles")).hour == 0


def test_captions_and_descriptions():
    assert youtube_description("Hi.", ["Octopus"]).endswith("#Shorts #Octopus")
    assert instagram_caption("Hi.", ["A", "B"]) == "Hi.\n\n#A #B"


def test_final_check_off_books_after_render(settings, fake_claude, transcriber, clock, media):
    from dataclasses import replace
    from socialauto.app import build_app
    from socialauto.video.images import PlaceholderProvider
    app = build_app(replace(settings, final_check=False), claude=fake_claude, transcriber=transcriber, clock=clock,
                    images=PlaceholderProvider(str(settings.root / settings.video.font)), sleep=lambda s: None)
    video_id = app.workflow.request_new()
    run_all_jobs(app)
    token = app.store.pending_approval(video_id, "script")["id"]
    asyncio.run(TelegramBot(app).handle_button(111, f"s:a:{token}"))
    assert app.store.video(video_id)["status"] == VOICE_WAITING
    from conftest import SAMPLE_VOICE
    voice_id = app.workflow.save_raw_voice(SAMPLE_VOICE, "voice", ".wav")
    app.workflow.route_voice(voice_id)
    run_all_jobs(app, kinds_skip=("post_youtube", "post_instagram"))
    assert app.store.video(video_id)["status"] == SCHEDULED
    assert "video_approval" not in outbox_kinds(app)
    assert json.loads(json.dumps(app.store.posts_for(video_id)))
