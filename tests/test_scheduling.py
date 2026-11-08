"""Slot calendar (DST-safe), free-slot booking, automatic proposals, restart recovery, Claude limit handling."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from conftest import outbox_kinds, run_all_jobs

from socialauto.claude_client import ClaudeUsageLimit
from socialauto.config import ScheduleConfig
from socialauto.publishing import slots
from socialauto.store import DRAFTING, SCRIPT_PENDING

UTC = timezone.utc


def test_tashkent_slot_is_19_local():
    cfg = ScheduleConfig()
    s = slots.slots_between(cfg, datetime(2026, 11, 9, 0, 0, tzinfo=UTC), datetime(2026, 11, 11, 0, 0, tzinfo=UTC))
    assert [x.astimezone(ZoneInfo("Asia/Tashkent")).hour for x in s] == [19, 19]
    assert s[0] == datetime(2026, 11, 9, 14, 0, tzinfo=UTC)
    assert slots.describe(cfg, s[0]) == "9-noyabr, 19:00"


def test_dst_zone_keeps_wall_clock_time():
    cfg = ScheduleConfig(timezone="America/New_York", slot_times=("19:00",))
    s = slots.slots_between(cfg, datetime(2026, 10, 30, tzinfo=UTC), datetime(2026, 11, 4, tzinfo=UTC))
    local = [x.astimezone(ZoneInfo("America/New_York")) for x in s]
    assert all(t.hour == 19 for t in local)
    offsets = {x.utcoffset() for x in local}
    assert len(offsets) == 2                                   # crosses the DST change on 1 Nov
    spring = ScheduleConfig(timezone="America/New_York", slot_times=("02:30",))   # does not exist on 8 Mar 2026
    s = slots.slots_between(spring, datetime(2026, 3, 8, 0, tzinfo=UTC), datetime(2026, 3, 8, 23, tzinfo=UTC))
    assert len(s) == 1


def test_next_free_slot_skips_taken_and_too_close():
    cfg = ScheduleConfig(min_lead_minutes=30)
    now = datetime(2026, 11, 9, 13, 45, tzinfo=UTC)          # 18:45 Tashkent: today's 19:00 is too close
    first = slots.next_free_slot(cfg, now, set())
    assert first == datetime(2026, 11, 10, 14, 0, tzinfo=UTC)
    assert slots.next_free_slot(cfg, now, {first}) == datetime(2026, 11, 11, 14, 0, tzinfo=UTC)


def test_videos_get_different_slots(app):
    a = app.workflow.request_new()
    run_all_jobs(app)
    app.store.set_status(a, "voice_waiting")
    b = app.workflow.request_new()
    sa, sb = app.store.video(a)["slot_at"], app.store.video(b)["slot_at"]
    assert sa != sb


def test_auto_proposal_only_when_needed(app, clock):
    app.workflow.tick()                                        # next slot today 19:00, within 30 h: propose
    assert [v["status"] for v in app.store.videos()] == [DRAFTING]
    app.workflow.tick()
    assert len(app.store.videos()) == 1                        # not twice
    run_all_jobs(app)
    assert app.store.videos()[0]["status"] == SCRIPT_PENDING
    app.workflow.tick()
    assert len(app.store.videos()) == 1                        # one in the pipeline is enough


def test_no_proposal_when_slot_far(settings, fake_claude, transcriber, clock):
    from socialauto.app import build_app
    s = replace(settings, schedule=replace(settings.schedule, propose_lead_hours=1))
    app = build_app(s, claude=fake_claude, transcriber=transcriber, clock=clock)
    app.workflow.tick()
    assert app.store.videos() == []


def test_restart_recovery_resumes_lost_steps(app):
    video_id = app.store.create_video(DRAFTING, slot_at=app.workflow.next_slot())   # crashed before its job
    job = None
    app.jobs.enqueue("propose", {"video_id": 999}, dedupe_key="x")
    job = app.jobs.claim_next()                                # left "running" by a crash
    assert job
    done = app.workflow.recover()
    assert any("re-queued" in d for d in done) and any("drafting resumed" in d for d in done)
    assert {j["kind"] for j in app.jobs.active()} == {"propose"}
    run_all_jobs(app)
    assert app.store.video(video_id)["status"] == SCRIPT_PENDING


def test_claude_limit_pauses_and_tells_owner_once(app, fake_claude, clock):
    video_id = app.workflow.request_new()
    reset = "You've hit your 5-hour limit · resets 11:10pm (Asia/Tashkent)"
    fake_claude.error = ClaudeUsageLimit(reset, datetime(2026, 11, 9, 18, 10, tzinfo=UTC))
    app.budget.limit_hit(reset)                                # what the real client does on a limit
    run_all_jobs(app)
    limits = [i for i in app.outbox.pending(50) if i.kind == "limit"]
    assert len(limits) == 1 and "23:10" in limits[0].payload["text"] and "Toshkent" in limits[0].payload["text"]
    assert app.budget.paused_until() is not None
    job = app.jobs.active(("propose",))[0]
    assert job["attempts"] == 0                                # waiting does not use up attempts
    clock.now = datetime(2026, 11, 9, 18, 20, tzinfo=UTC)      # after the reset
    run_all_jobs(app)
    assert app.store.video(video_id)["status"] == SCRIPT_PENDING
    app.budget.note_success()
    assert app.budget.take_resume_notice() and app.budget.take_resume_notice() is None
    assert outbox_kinds(app).count("limit") == 1


def test_usage_report_in_uzbek(app):
    app.budget.record("propose-idea", 42.0, {"input_tokens": 1000, "output_tokens": 500})
    text = app.budget.report()
    assert "Bugun: 1 ta chaqiruv" in text and "Claude" in text
