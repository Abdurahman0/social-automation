"""The pipeline: idea -> Approval 1 -> the owner's voice -> render -> Approval 2 -> posts on both platforms.

Telegram buttons and texts call the methods here; long work (Claude, voice processing, render, posting) runs as
durable jobs (jobs table), so a restart never loses or repeats work. Every failure is recorded in the lessons store.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from . import content as content_mod
from . import voice as voice_mod
from .claude_budget import Budget, ClaudeBudgetWait, tashkent_time
from .claude_client import ClaudeAuthError, ClaudeUsageLimit, backoff_until
from .config import Settings
from .db import KV, parse_iso
from .jobs import Job, JobQueue
from .lessons import Lessons, safe_record
from .outbox import Outbox
from .publishing import slots
from .publishing.instagram import InstagramAuthError, InstagramPublishLimit, InstagramRetryable
from .publishing.publisher import NotAuthorized, Publisher, RetryLater
from .publishing.youtube import YouTubeAuthError, YouTubeQuotaError, YouTubeRetryable
from .store import (ACCEPTS_NEW_VOICE, ACTIVE, DRAFTING, FAILED, REJECTED, RENDERING, REVISING, SCRIPT_PENDING,
                    VIDEO_PENDING, VOICE_CHECK, VOICE_PROCESSING, VOICE_WAITING, WAITS_FOR_VOICE, ApprovalError, Store)
from .video.render import Renderer, RenderError

log = logging.getLogger(__name__)

MAX_RENDER_TRIES = 3
AUTH_RETRY = timedelta(minutes=30)
CLAUDE_JOBS = ("propose", "regenerate", "rewrite", "plan_from_voice", "revise_package")


@dataclass
class Result:
    ok: bool
    message: str


def quota_reset_after(now: datetime) -> datetime:
    """YouTube API quotas reset at midnight Pacific time."""
    pacific = ZoneInfo("America/Los_Angeles")
    tomorrow = now.astimezone(pacific).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time(0, 5), tzinfo=pacific).astimezone(timezone.utc)


class Workflow:
    def __init__(self, settings: Settings, store: Store, jobs: JobQueue, outbox: Outbox, kv: KV,
                 writer: content_mod.Writer, renderer: Renderer, transcriber: voice_mod.Transcriber,
                 publisher: Publisher, budget: Budget | None, lessons: Lessons | None,
                 clock: Callable[[], datetime]):
        self.settings = settings
        self.store = store
        self.jobs = jobs
        self.outbox = outbox
        self.kv = kv
        self.writer = writer
        self.renderer = renderer
        self.transcriber = transcriber
        self.publisher = publisher
        self.budget = budget
        self.lessons = lessons
        self.clock = clock

    # ================================================================================================ ideas
    def next_slot(self) -> datetime:
        return slots.next_free_slot(self.settings.schedule, self.clock(), self.store.taken_slots())

    def request_new(self, topic: str | None = None) -> int | None:
        """/new or the automatic proposal: a new video with the next free slot. None if one is being drafted."""
        if self.store.videos([DRAFTING]):
            return None
        video_id = self.store.create_video(DRAFTING, topic or "", slot_at=self.next_slot())
        self.jobs.enqueue("propose", {"video_id": video_id, "topic": topic}, dedupe_key=f"propose:{video_id}")
        return video_id

    def ensure_pipeline(self) -> None:
        """Propose the next idea when the next free slot is close and nothing is in the pipeline."""
        if self.store.videos(ACTIVE, limit=1):
            return
        if self.next_slot() - self.clock() <= timedelta(hours=self.settings.schedule.propose_lead_hours):
            self.request_new()

    def _publish_script(self, video_id: int, script: dict, feedback: str | None = None) -> None:
        version = self.store.add_script(video_id, script, feedback)
        self.store.set_status(video_id, SCRIPT_PENDING)
        token = self.store.open_approval(video_id, "script", version, self.settings.dry_run)
        self.outbox.add("script_approval", video_id=video_id, approval=token)

    def job_propose(self, p: dict) -> None:
        video = self.store.video(p["video_id"])
        if not video or video["status"] != DRAFTING:
            return
        script = self.writer.propose(self.store.recent_topics(), p.get("topic"))
        self._publish_script(video["id"], script)

    def job_regenerate(self, p: dict) -> None:
        video = self.store.video(p["video_id"])
        if not video or video["status"] != REVISING:
            return
        old = self.store.script(video["id"]) or {}
        script = self.writer.propose([old.get("topic", ""), *self.store.recent_topics()], None)
        self._publish_script(video["id"], script, "yangi g'oya")

    def job_rewrite(self, p: dict) -> None:
        video = self.store.video(p["video_id"])
        if not video or video["status"] != REVISING:
            return
        script = self.writer.rewrite(self.store.script(video["id"]), p["note"])
        self._publish_script(video["id"], script, p["note"])

    # ============================================================================================ approval 1
    def script_decision(self, token: str, action: str, note: str | None = None) -> Result:
        """action: approve | reject | regenerate | edit (with note)."""
        try:
            approval = self.store.decide(token, {"approve": "approved", "reject": "rejected",
                                                 "regenerate": "regenerate", "edit": "edit"}[action])
        except ApprovalError as exc:
            return Result(False, str(exc))
        video_id = approval["video_id"]
        video = self.store.video(video_id)
        if action == "approve":
            voice = self.store.voice(video["voice_id"]) if video["voice_id"] else None
            if voice and voice["status"] == "accepted":           # made from the owner's own recording
                self.store.set_status(video_id, RENDERING)
                self._enqueue_render(video_id, voice["id"])
                return Result(True, "✅ Tasdiqlandi. Ovozingiz bor — video tayyorlanmoqda.")
            self.store.set_status(video_id, VOICE_WAITING, reminded_at=None)
            self.outbox.add("voice_request", video_id=video_id)
            return Result(True, "✅ Ssenariy tasdiqlandi.")
        if action == "reject":
            self.store.set_status(video_id, REJECTED, slot_at=None)
            return Result(True, "❌ Rad etildi. Keyingi g'oya navbat bilan tayyorlanadi.")
        self.store.set_status(video_id, REVISING)
        if action == "regenerate":
            self.jobs.enqueue("regenerate", {"video_id": video_id}, dedupe_key=f"regenerate:{video_id}")
            return Result(True, "🔄 Yangi g'oya va ssenariy tayyorlanmoqda.")
        safe_record(self.lessons, "owner", [f"The owner asked to change a script: {note}"])
        self.jobs.enqueue("rewrite", {"video_id": video_id, "note": note or ""}, dedupe_key=f"rewrite:{video_id}")
        return Result(True, "✏️ Qabul qilindi. Ssenariy izohingiz bo'yicha qayta yozilmoqda.")

    # ================================================================================================ voice
    def voice_targets(self) -> tuple[list[dict], list[dict]]:
        """(videos waiting for a voice, videos that may get a new voice), newest first."""
        waiting = self.store.videos(WAITS_FOR_VOICE)
        rerecord = [v for v in self.store.videos(ACCEPTS_NEW_VOICE) if v["status"] not in WAITS_FOR_VOICE]
        return waiting, rerecord

    def save_raw_voice(self, src: Path, kind: str, suffix: str) -> int:
        """Keep the owner's raw file in data/voices/ and register it (unassigned until it has a video)."""
        voice_id = self.store.add_voice(None, kind, "", status="unassigned")
        dest = self.settings.voices_dir / f"voice_{voice_id:05d}{suffix}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        self.store.update_voice(voice_id, raw_path=str(dest))
        return voice_id

    def route_voice(self, voice_id: int) -> tuple[str, list[dict]]:
        """("assigned", [video]) when exactly one video waits; ("ask", candidates) otherwise."""
        waiting, rerecord = self.voice_targets()
        if len(waiting) == 1:
            self.assign_voice(voice_id, waiting[0]["id"])
            return "assigned", waiting
        return "ask", waiting or rerecord

    def assign_voice(self, voice_id: int, video_id: int) -> Result:
        video = self.store.video(video_id)
        if not video or video["status"] not in ACCEPTS_NEW_VOICE:
            return Result(False, "Bu video endi ovoz qabul qilmaydi (allaqachon tasdiqlangan yoki yopilgan).")
        self.store.update_voice(voice_id, video_id=video_id, status="received")
        self.store.supersede_voices(video_id, keep=voice_id)          # the newest voice wins
        self.store.supersede_approvals(video_id, ("video", "voice_check"))
        self.jobs.cancel_for_video(video_id, "a newer voice arrived", ("render", "process_voice"))
        self.store.set_status(video_id, VOICE_PROCESSING, voice_id=voice_id)
        self.jobs.enqueue("process_voice", {"video_id": video_id, "voice_id": voice_id},
                          dedupe_key=f"process_voice:{voice_id}")
        return Result(True, f"🎙 Ovoz qabul qilindi: «{video['title']}». Ishlanmoqda…")

    def new_video_from_voice(self, voice_id: int) -> Result:
        video_id = self.store.create_video(DRAFTING, origin="voice", slot_at=self.next_slot())
        self.store.update_voice(voice_id, video_id=video_id, status="received")
        self.store.update_video(video_id, voice_id=voice_id)
        self.jobs.enqueue("plan_from_voice", {"video_id": video_id, "voice_id": voice_id},
                          dedupe_key=f"plan_from_voice:{video_id}")
        return Result(True, "🎙 Ovozingizdan yangi video tayyorlanmoqda: avval matn va reja tasdiqqa keladi.")

    def _process(self, voice_id: int) -> voice_mod.ProcessedVoice:
        voice = self.store.voice(voice_id)
        self.store.update_voice(voice_id, status="processing")
        workdir = self.settings.voices_dir / f"voice_{voice_id:05d}"
        pv = voice_mod.process(Path(voice["raw_path"]), workdir, self.settings.voice, self.transcriber,
                               voice_mod.language_code(self.settings.content.language))
        if pv.level_problems:
            safe_record(self.lessons, "voice", pv.level_problems)
        self.store.update_voice(voice_id, clean_path=str(pv.clean_path), duration=pv.duration, levels=pv.levels,
                                transcript=pv.transcript, words=[w.as_dict() for w in pv.words],
                                problems=pv.level_problems)
        return pv

    def job_process_voice(self, p: dict) -> None:
        video = self.store.video(p["video_id"])
        if not video or video["voice_id"] != p["voice_id"] or video["status"] != VOICE_PROCESSING:
            return                                   # a newer voice arrived meanwhile
        try:
            pv = self._process(p["voice_id"])
        except voice_mod.VoiceError as exc:
            self.store.update_voice(p["voice_id"], status="failed", problems=[str(exc)])
            safe_record(self.lessons, "voice", [f"missing: {exc}"])
            self.store.set_status(video["id"], VOICE_WAITING)
            self.outbox.add("voice_unusable", video_id=video["id"])
            return
        script = self.store.script(video["id"])
        cmp = voice_mod.compare(content_mod.transcript(script), pv.words)
        self.store.update_voice(p["voice_id"], coverage=cmp.coverage)
        problems = voice_mod.voice_problems(cmp, pv.duration, self.settings.content.hard_max_seconds,
                                            self.settings.voice.min_coverage)
        if problems:
            safe_record(self.lessons, "voice", problems)
            self.store.update_voice(p["voice_id"], status="mismatch", problems=pv.level_problems + problems)
            self.store.set_status(video["id"], VOICE_CHECK)
            token = self.store.open_approval(video["id"], "voice_check", p["voice_id"], self.settings.dry_run)
            self.outbox.add("voice_check", video_id=video["id"], approval=token, problems=problems)
            return
        self._accept_voice(video["id"], p["voice_id"])

    def _accept_voice(self, video_id: int, voice_id: int) -> None:
        self.store.update_voice(voice_id, status="accepted")
        self.store.set_status(video_id, RENDERING)
        self._enqueue_render(video_id, voice_id)

    def voice_check_decision(self, token: str, action: str) -> Result:
        """action: continue | redo."""
        try:
            approval = self.store.decide(token, "approved" if action == "continue" else "rejected")
        except ApprovalError as exc:
            return Result(False, str(exc))
        video_id, voice_id = approval["video_id"], approval["ref_version"]
        video = self.store.video(video_id)
        if video["voice_id"] != voice_id or video["status"] != VOICE_CHECK:
            return Result(False, "Bu ovoz uchun qaror endi kerak emas (yangiroq ovoz bor).")
        if action == "continue":
            voice = self.store.voice(voice_id)
            limit = self.voice_limit()
            if voice["duration"] and voice["duration"] > limit * 1.15:
                self.store.set_status(video_id, VOICE_WAITING)
                return Result(False, f"Yozuv {voice['duration']:.0f} soniya — {self.settings.content.hard_max_seconds} "
                                     "soniyalik chegaraga sig'maydi. Iltimos, qisqaroq qilib qayta yozib yuboring.")
            self._accept_voice(video_id, voice_id)
            return Result(True, "👍 Shu holicha davom etamiz — video tayyorlanmoqda.")
        self.store.update_voice(voice_id, status="superseded")
        self.store.set_status(video_id, VOICE_WAITING)
        return Result(True, "🎙 Yaxshi, yangi ovozni kutaman. Matnni oxirigacha o'qib yuboring.")

    def voice_limit(self) -> float:
        """The longest voice that still fits a video (a take up to 15 % longer is sped up slightly)."""
        return self.settings.content.hard_max_seconds - 1.0

    def job_plan_from_voice(self, p: dict) -> None:
        video = self.store.video(p["video_id"])
        if not video or video["status"] != DRAFTING:
            return
        voice = self.store.voice(p["voice_id"])
        if not voice.get("clean_path"):
            try:
                self._process(p["voice_id"])
            except voice_mod.VoiceError as exc:
                self.store.update_voice(p["voice_id"], status="failed", problems=[str(exc)])
                self.store.set_status(video["id"], FAILED, slot_at=None, last_error=str(exc))
                self.outbox.add("voice_unusable", video_id=video["id"], new_video=True)
                return
            voice = self.store.voice(p["voice_id"])
        if voice["duration"] > self.settings.content.hard_max_seconds * 1.15:
            self.store.set_status(video["id"], FAILED, slot_at=None, last_error="voice too long")
            self.outbox.add("voice_unusable", video_id=video["id"], new_video=True, too_long=voice["duration"])
            return
        script = self.writer.from_voice(voice["transcript"])
        self.store.update_voice(p["voice_id"], status="accepted", coverage=1.0)
        self._publish_script(video["id"], script, "egasining ovozidan")

    # ================================================================================================ render
    def _enqueue_render(self, video_id: int, voice_id: int, note: str = "") -> None:
        self.jobs.enqueue("render", {"video_id": video_id, "voice_id": voice_id, "note": note},
                          dedupe_key=f"render:{video_id}:{voice_id}", max_attempts=MAX_RENDER_TRIES)

    def _voice_words(self, voice: dict) -> tuple[Path, list[voice_mod.Word], float]:
        """The clean voice, sped up a little (max 1.15x) only if the owner chose to continue with a long take."""
        path, words, duration = Path(voice["clean_path"]), voice_mod.words_from_json(voice["words"]), voice["duration"]
        limit = self.settings.content.hard_max_seconds - 1.0
        if duration > limit:
            factor = duration / (limit - 0.2)
            fast = path.with_name("voice_fit.wav")
            from .video import ffmpeg
            ffmpeg.run([ffmpeg.binary("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(path), "-af",
                        f"atempo={factor:.4f}", str(fast)])
            words = [voice_mod.Word(w.text, w.start / factor, w.end / factor) for w in words]
            path, duration = fast, round(voice_mod.wav_duration(fast), 2)
        return path, words, duration

    def job_render(self, p: dict, job: Job | None = None) -> None:
        video = self.store.video(p["video_id"])
        if not video or video["voice_id"] != p["voice_id"] or video["status"] != RENDERING:
            return
        voice = self.store.voice(p["voice_id"])
        script = self.store.script(video["id"])
        render_id, version = self.store.add_render(video["id"], video["script_version"], voice["id"])
        workdir = self.settings.work_dir / f"video_{video['id']:04d}" / f"render_{version:02d}"
        wav, words, duration = self._voice_words(voice)
        result = self.renderer.render(script=script, voice_wav=wav, words=words, voice_seconds=duration,
                                      workdir=workdir, seed_key=f"video-{video['id']}", version=version,
                                      voice_levels=self._levels(voice))
        fields = dict(video_path=str(result.video_path), thumb_youtube=str(result.thumb_youtube),
                      cover_instagram=str(result.cover_instagram), duration=result.duration,
                      title=script["title"], caption=script["caption"], hashtags=script["hashtags"],
                      report=result.report)
        if not result.gate.passed:
            self.store.update_render(render_id, status="failed", last_error="; ".join(result.gate.problems)[:1000],
                                     **fields)
            safe_record(self.lessons, "quality", result.gate.problems)
            raise RenderError("quality gate failed: " + "; ".join(result.gate.problems))
        self.store.update_render(render_id, status="ready", **fields)
        if job and job.attempts > 1 and self.lessons:
            self.lessons.fix_open("quality", "a re-render with new images passed the gate")
        if not self.store.set_status(video["id"], VIDEO_PENDING, expected=(RENDERING,), render_id=render_id):
            return
        if self.settings.final_check:
            token = self.store.open_approval(video["id"], "video", render_id, self.settings.dry_run)
            self.outbox.add("video_approval", video_id=video["id"], approval=token)
        else:                                   # the owner's script approval is the go-ahead (final_check = false)
            self.publisher.book(video["id"], render_id, self.settings.dry_run)

    @staticmethod
    def _levels(voice: dict) -> dict | None:
        return (voice or {}).get("levels") or None

    # ============================================================================================ approval 2
    def video_decision(self, token: str, action: str, note: str | None = None) -> Result:
        """action: approve | post_now | reject | regenerate | edit (with note)."""
        decision = {"approve": "approved", "post_now": "approved", "reject": "rejected", "regenerate": "regenerate",
                    "edit": "edit"}[action]
        try:
            approval = self.store.decide(token, decision, post_now=action == "post_now")
        except ApprovalError as exc:
            return Result(False, str(exc))
        video_id = approval["video_id"]
        video = self.store.video(video_id)
        if action in ("approve", "post_now"):
            slot = self.publisher.book(video_id, approval["ref_version"], bool(approval["dry_run"]),
                                       post_now=action == "post_now")
            when = "hozir" if action == "post_now" else f"{slots.describe(self.settings.schedule, slot)} (Toshkent)"
            mode = " 🧪 Sinov rejimi: haqiqiy joylash bo'lmaydi." if approval["dry_run"] else ""
            return Result(True, f"✅ Tasdiqlandi. YouTube va Instagram'ga {when} joylanadi.{mode}")
        if action == "reject":
            self.store.set_status(video_id, REJECTED, slot_at=None)
            return Result(True, "❌ Video rad etildi.")
        self.store.set_status(video_id, RENDERING)
        if action == "regenerate":
            self._enqueue_render(video_id, video["voice_id"], note="new visuals")   # a new version = new images
            return Result(True, "🔁 Video yangi tasvirlar bilan qayta tayyorlanmoqda (ovozingiz o'sha).")
        safe_record(self.lessons, "owner", [f"The owner asked to change a finished video: {note}"])
        self.jobs.enqueue("revise_package", {"video_id": video_id, "note": note or ""},
                          dedupe_key=f"revise_package:{video_id}")
        return Result(True, "✏️ Qabul qilindi. Sarlavha, matn va tasvirlar izohingiz bo'yicha yangilanmoqda.")

    def job_revise_package(self, p: dict) -> None:
        """Approval 2 → Edit: the voice stays, so the narration stays; title/caption/hashtags/visuals change."""
        video = self.store.video(p["video_id"])
        if not video or video["status"] != RENDERING:
            return
        voice = self.store.voice(video["voice_id"])
        spoken = voice["transcript"]
        script = self.writer.from_voice(spoken + f"\n\n(Owner's note for the title, caption, hashtags and visuals: "
                                                 f"{p['note']})")
        self.store.add_script(video["id"], script, p["note"])
        self._enqueue_render(video["id"], video["voice_id"], note=p["note"])

    def retry_failed_post(self, post_id: int) -> Result:
        post = self.store.post(post_id)
        if not post or post["status"] != "failed":
            return Result(False, "Bu joylash qayta urinishni talab qilmaydi.")
        self.store.update_post(post_id, "queued", "owner retry", attempts=0, last_error=None)
        self.store.db.execute("UPDATE videos SET announced_at=NULL, status='scheduled' WHERE id=?", (post["video_id"],))
        self.jobs.enqueue(f"post_{post['platform']}", {"post_id": post_id, "video_id": post["video_id"]},
                          dedupe_key=f"post:{post_id}:retry:{self.clock().timestamp():.0f}", max_attempts=8)
        return Result(True, "🔁 Qayta urinilmoqda. Dublikat bo'lmaydi: avval platformada bor-yo'qligi tekshiriladi.")

    # ======================================================================================== time-based checks
    def tick(self) -> None:
        """Every scheduler tick: the one voice reminder and quiet slot moves."""
        now = self.clock()
        cfg = self.settings
        for video in self.store.videos(ACTIVE):
            if not video["slot_at"] or video["status"] in ("scheduled",):
                continue
            slot = parse_iso(video["slot_at"])
            if (video["status"] in WAITS_FOR_VOICE and not video["reminded_at"]
                    and timedelta(0) < slot - now <= timedelta(hours=cfg.voice.reminder_hours)):
                self.store.update_video(video["id"], reminded_at=now)
                self.outbox.add("voice_reminder", video_id=video["id"])
            if slot <= now:                     # not ready at its slot: quietly take the next free one
                new = slots.next_free_slot(cfg.schedule, now, self.store.taken_slots() - {slot})
                self.store.update_video(video["id"], slot_at=new)
                log.info("Video %s was not ready for its slot; moved to %s", video["id"], new.isoformat())
        self.ensure_pipeline()

    # ============================================================================================= recovery
    def recover(self) -> list[str]:
        """After a restart: running jobs go back to the queue, and a video whose job was lost between two steps gets
        it again (every step re-checks the video's state, so nothing runs twice)."""
        done = []
        n = self.jobs.recover_running()
        if n:
            done.append(f"{n} interrupted job(s) re-queued")
        active = {(j["kind"], __import__("json").loads(j["payload_json"]).get("video_id")) for j in self.jobs.active()}
        kinds = {j[0] for j in active}
        for video in self.store.videos(ACTIVE):
            vid, st = video["id"], video["status"]
            mine = {k for k, v in active if v == vid}
            if st == DRAFTING and not mine & {"propose", "plan_from_voice"}:
                if video["origin"] == "voice" and video["voice_id"]:
                    self.jobs.enqueue("plan_from_voice", {"video_id": vid, "voice_id": video["voice_id"]},
                                      dedupe_key=f"plan_from_voice:{vid}")
                else:
                    self.jobs.enqueue("propose", {"video_id": vid, "topic": video["topic"] or None},
                                      dedupe_key=f"propose:{vid}")
                done.append(f"video {vid}: drafting resumed")
            elif st == VOICE_PROCESSING and "process_voice" not in mine and video["voice_id"]:
                self.jobs.enqueue("process_voice", {"video_id": vid, "voice_id": video["voice_id"]},
                                  dedupe_key=f"process_voice:{video['voice_id']}")
                done.append(f"video {vid}: voice processing resumed")
            elif st == RENDERING and not mine & {"render", "revise_package"} and video["voice_id"]:
                self._enqueue_render(vid, video["voice_id"])
                done.append(f"video {vid}: render resumed")
            elif st == REVISING and not mine & {"regenerate", "rewrite"}:
                self.jobs.enqueue("regenerate", {"video_id": vid}, dedupe_key=f"regenerate:{vid}")
                done.append(f"video {vid}: revision resumed")
        del kinds
        return done

    # =============================================================================================== jobs
    def handlers(self) -> dict[str, Callable[[dict], None]]:
        return {
            "propose": self.job_propose, "regenerate": self.job_regenerate, "rewrite": self.job_rewrite,
            "process_voice": self.job_process_voice, "plan_from_voice": self.job_plan_from_voice,
            "revise_package": self.job_revise_package,
            "post_youtube": lambda p: self.publisher.run_youtube(p["post_id"]),
            "verify_youtube": lambda p: self.publisher.verify_youtube(p["post_id"]),
            "post_instagram": lambda p: self.publisher.run_instagram(p["post_id"]),
        }

    def run_job(self, job: Job) -> None:
        """Run one job and map every failure to the right reaction (postpone, retry, alert, give up)."""
        try:
            if job.kind == "render":
                self.job_render(job.payload, job)
            else:
                self.handlers()[job.kind](job.payload)
            self.jobs.complete(job.id)
        except ClaudeBudgetWait as exc:
            self.jobs.postpone(job, exc.until, exc.reason)
        except ClaudeUsageLimit as exc:
            until = backoff_until(self.settings.claude, exc, self.clock())
            self.jobs.postpone(job, until, "Claude usage limit")
            notice = self.budget.claim_limit_notice(str(exc), until) if self.budget else None
            if notice:
                self.outbox.add("limit", text=notice)
        except ClaudeAuthError as exc:
            self.jobs.postpone(job, self.clock() + AUTH_RETRY, str(exc))
            self._owner_alert("claude", "🔑 Claude tizimdan chiqib ketgan. Terminalda bir marta `claude` ni ishga "
                                        "tushirib, /login qiling (1-akkaunt). Ish o'zi davom etadi.")
        except (YouTubeAuthError, InstagramAuthError) as exc:
            platform = "youtube" if isinstance(exc, YouTubeAuthError) else "instagram"
            self.jobs.postpone(job, self.clock() + AUTH_RETRY, str(exc))
            cmd = "youtube-auth" if platform == "youtube" else "instagram-connect"
            self._owner_alert(platform, f"🔑 {platform.capitalize()} ruxsati tugagan yoki bekor qilingan. Terminalda: "
                                        f"`.venv/bin/python -m socialauto {cmd}` (docs/OWNER_TODO.md). Joylash ulangach "
                                        "o'zi davom etadi.")
        except YouTubeQuotaError as exc:
            until = quota_reset_after(self.clock())
            self.jobs.postpone(job, until, str(exc))
            self._limit_alert("youtube", until, "YouTube kunlik kvotasi tugadi")
        except InstagramPublishLimit as exc:
            until = exc.reopens_at or self.clock() + timedelta(hours=1)
            self.jobs.postpone(job, until, str(exc))
            self._limit_alert("instagram", until, "Instagram 24 soatlik joylash limiti tugadi")
        except NotAuthorized:
            self.jobs.complete(job.id)
            self.publisher.reapprove(job.payload["video_id"])
        except (RetryLater, YouTubeRetryable, InstagramRetryable) as exc:
            base = getattr(exc, "seconds", None) or getattr(exc, "wait_seconds", 120)
            if not self.jobs.retry_later(job, str(exc), min(3600, base * 2 ** max(0, job.attempts - 1))):
                self._give_up(job, str(exc))
        except Exception as exc:   # noqa: BLE001 - logged, retried with back-off, then given up quietly
            log.exception("Job %s %s failed", job.id, job.kind)
            if not self.jobs.retry_later(job, f"{type(exc).__name__}: {exc}", min(3600, 60 * 2 ** job.attempts)):
                self._give_up(job, f"{type(exc).__name__}: {exc}")

    def _give_up(self, job: Job, error: str) -> None:
        p = job.payload
        if job.kind in ("post_youtube", "post_instagram", "verify_youtube"):
            self.publisher.fail(p["post_id"], error)
            return
        stage = {"render": "render", "process_voice": "voice"}.get(job.kind, "script")
        safe_record(self.lessons, stage, [f"{job.kind} gave up: {error[:300]}"])
        video = self.store.video(p.get("video_id", 0))
        if video and video["status"] in ACTIVE:
            self.store.set_status(video["id"], FAILED, slot_at=None, last_error=error[:1000])
        log.error("Job %s %s gave up: %s", job.id, job.kind, error[:300])

    def _owner_alert(self, what: str, text: str) -> None:
        """An alert the owner must act on, at most once a day per problem (law 5)."""
        key = f"alert:{what}"
        last = self.kv.get(key)
        now = self.clock()
        if last and now - parse_iso(last) < timedelta(hours=24):
            return
        self.kv.set(key, now.isoformat())
        self.outbox.add("owner_action", text=text)

    def _limit_alert(self, what: str, until: datetime, head: str) -> None:
        key = f"limit:{what}"
        if self.kv.get(key) == until.isoformat():
            return
        self.kv.set(key, until.isoformat())
        self.outbox.add("limit", text=f"⏸ {head}. Soat {tashkent_time(until, self.clock())} da (Toshkent vaqti) "
                                      "qayta ochiladi — joylash o'zi davom etadi.")
