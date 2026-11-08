"""Posting one approved video to BOTH YouTube and Instagram.

- Approval books the video's slot (or "now") and creates one post per platform. Each platform is its own job, so
  one failing never blocks or duplicates the other; each retries with back-off.
- Idempotent: YouTube uploads carry a hidden marker tag that is searched for before any upload; an Instagram post
  remembers its container and media id, and after a crash the account's recent posts are checked for the exact
  caption before anything is posted again. A post that is already published is never touched again.
- Law 3/4: a post approved in dry-run is never sent to a real platform; it is cancelled and the owner is asked again.
- When every platform is done (published or finally failed) the owner gets ONE message with the links.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from ..config import Settings
from ..db import KV, parse_iso
from ..jobs import JobQueue
from ..lessons import Lessons, safe_record
from ..outbox import Outbox
from ..store import (P_CANCELLED, P_FAILED, P_PROCESSING, P_PUBLISHED, P_QUEUED, P_SCHEDULED, P_UPLOADING, PARTIAL,
                     POSTED, SCHEDULED, VIDEO_PENDING, Store)
from . import slots
from .instagram import InstagramClient, InstagramError, InstagramPublishLimit, InstagramRetryable
from .youtube import UploadRequest, YouTubeClient, YouTubeError, YouTubeRetryable, schedules, watch_url

log = logging.getLogger(__name__)

YT_VERIFY_DELAY = timedelta(minutes=5)
IG_POLL_SECONDS = 10
CAPTION_MAX = 2200


class NotAuthorized(Exception):
    """The approval was given in dry-run mode; it never authorizes a real post."""


class RetryLater(Exception):
    def __init__(self, message: str, seconds: int):
        super().__init__(message)
        self.seconds = seconds


def hashtag_text(tags: list[str], first: str | None = None) -> str:
    out = ([first] if first else []) + [t for t in tags if not first or t.lower() != first.lower()]
    return " ".join(f"#{t}" for t in out[:30])


def youtube_description(caption: str, tags: list[str]) -> str:
    return f"{caption}\n\n{hashtag_text(tags, 'Shorts')}".strip()[:5000]


def instagram_caption(caption: str, tags: list[str]) -> str:
    return f"{caption}\n\n{hashtag_text(tags)}".strip()[:CAPTION_MAX]


def split_camel(tag: str) -> str:
    """"OxfordElectricBell" -> "oxford electric bell" (YouTube search tags are plain phrases)."""
    import re
    return " ".join(re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", tag)).lower() or tag.lower()


def youtube_tags(tags: list[str], topic: str) -> list[str]:
    import re
    out, seen = [], set()
    topic_words = re.sub(r"[^\w\s'-]", " ", topic).split()
    short_topic = " ".join(topic_words[:5]) if len(" ".join(topic_words[:5])) <= 30 else ""
    for t in [*(split_camel(x) for x in tags), short_topic, "shorts", "facts"]:
        t = " ".join(re.sub(r"[#,<>\"]", " ", str(t)).split())
        if t and len(t) <= 30 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:20]


class Publisher:
    def __init__(self, settings: Settings, store: Store, jobs: JobQueue, outbox: Outbox, kv: KV,
                 youtube: YouTubeClient, instagram: InstagramClient, clock: Callable[[], datetime],
                 lessons: Lessons | None = None, public_files=None, sleep: Callable[[float], None] | None = None):
        self.settings = settings
        self.store = store
        self.jobs = jobs
        self.outbox = outbox
        self.kv = kv
        self.youtube = youtube
        self.instagram = instagram
        self.clock = clock
        self.lessons = lessons
        self.public_files = public_files          # (files, binary) -> context manager yielding URLs
        import time
        self.sleep = sleep or time.sleep

    # --- booking ----------------------------------------------------------------------------------------------
    def book(self, video_id: int, render_id: int, approval_dry_run: bool, post_now: bool = False) -> datetime:
        video = self.store.video(video_id)
        now = self.clock()
        cfg = self.settings.schedule
        if post_now:
            slot = now
        else:
            own = parse_iso(video["slot_at"]) if video["slot_at"] else None
            if own and own - now >= timedelta(minutes=cfg.min_lead_minutes):
                slot = own
            else:
                slot = slots.next_free_slot(cfg, now, self.store.taken_slots() - ({own} if own else set()))
        self.store.set_status(video_id, SCHEDULED, slot_at=slot, final_approved_at=now, post_now=int(post_now))
        for post_id in self.store.create_posts(video_id, render_id, slot, approval_dry_run):
            post = self.store.post(post_id)
            run_after = now if post["platform"] == "youtube" else max(now, slot)
            self.jobs.enqueue(f"post_{post['platform']}", {"post_id": post_id, "video_id": video_id},
                              dedupe_key=f"post:{post_id}", run_after=run_after, max_attempts=8)
        return slot

    def _guard(self, post: dict, client) -> None:
        if not client.dry_run and post["dry_run"]:
            raise NotAuthorized("approved in dry-run mode")

    def reapprove(self, video_id: int) -> None:
        """A dry-run approval met live mode: cancel its posts and ask the owner again (law 4)."""
        for p in self.store.posts_for(video_id):
            if p["status"] not in (P_PUBLISHED,):
                self.store.update_post(p["id"], P_CANCELLED, "dry-run approval cannot authorize a real post")
        self.jobs.cancel_for_video(video_id, "dry-run approval", ("post_youtube", "post_instagram", "verify_youtube"))
        video = self.store.video(video_id)
        self.store.set_status(video_id, VIDEO_PENDING)
        token = self.store.open_approval(video_id, "video", video["render_id"], self.settings.dry_run)
        self.outbox.add("video_approval", video_id=video_id, approval=token, reapprove=True)

    # --- YouTube --------------------------------------------------------------------------------------------
    def run_youtube(self, post_id: int) -> None:
        post = self.store.post(post_id)
        if not post or post["status"] in (P_PUBLISHED, P_FAILED, P_CANCELLED):
            return
        self._guard(post, self.youtube)
        render = self.store.render(post["render_id"])
        video = self.store.video(post["video_id"])
        remote = post["remote_id"]
        slot = parse_iso(post["slot_at"])
        if not remote:
            remote = self.youtube.find_by_marker(post["marker"])
            if remote:
                log.info("YouTube post %s: found an earlier upload by its marker; not uploading again", post_id)
            else:
                self.store.update_post(post_id, P_UPLOADING, attempts=post["attempts"] + 1)
                req = UploadRequest(Path(render["video_path"]), Path(render["thumb_youtube"]), render["title"],
                                    youtube_description(render["caption"], render["hashtags"]),
                                    youtube_tags(render["hashtags"], video["topic"]),
                                    slot, post["marker"], self.settings.youtube.category_id)
                remote = self.youtube.upload(req, lambda f: None)
            self.store.update_post(post_id, P_PROCESSING, "uploaded", remote_id=remote)
        if not post["thumb_set"]:
            st = self.youtube.status(remote)
            if st.processing and st.processing not in ("succeeded", "terminated", "failed"):
                raise RetryLater("YouTube is still processing the video", 60)
            try:
                self.youtube.set_thumbnail(remote, Path(render["thumb_youtube"]))
                self.store.update_post(post_id, thumb_set=1)
            except YouTubeRetryable:
                raise
            except YouTubeError as exc:          # e.g. an unverified channel cannot use custom thumbnails
                log.warning("YouTube custom thumbnail not set: %s", exc)
                safe_record(self.lessons, "upload", [f"YouTube custom thumbnail refused: {exc}"])
                self.store.update_post(post_id, thumb_set=-1)
        now = self.clock()
        scheduled = schedules(UploadRequest(Path("."), None, "", "", [], slot, ""), now) and slot > now
        self.store.update_post(post_id, P_SCHEDULED, "waiting to go public" if scheduled else "public")
        self.jobs.enqueue("verify_youtube", {"post_id": post_id, "video_id": post["video_id"]},
                          dedupe_key=f"verify:{post_id}", run_after=max(now, slot) + YT_VERIFY_DELAY, max_attempts=12)

    def verify_youtube(self, post_id: int) -> None:
        post = self.store.post(post_id)
        if not post or post["status"] in (P_PUBLISHED, P_FAILED, P_CANCELLED) or not post["remote_id"]:
            return
        st = self.youtube.status(post["remote_id"])
        if not st.exists or st.upload_status in ("failed", "rejected", "deleted"):
            self.fail(post_id, f"YouTube: video {st.upload_status or 'missing'} ({st.failure or 'no reason given'})")
            return
        if st.privacy == "public":
            self.store.update_post(post_id, P_PUBLISHED, "verified public", permalink=watch_url(post["remote_id"]),
                                   published_at=self.clock())
            self.after_post(post["video_id"])
            return
        if st.publish_at and st.publish_at > self.clock():
            self.jobs.enqueue("verify_youtube", {"post_id": post_id, "video_id": post["video_id"]},
                              dedupe_key=f"verify:{post_id}:{st.publish_at.isoformat()}",
                              run_after=st.publish_at + YT_VERIFY_DELAY, max_attempts=12)
            return
        raise RetryLater(f"YouTube video is still {st.privacy or 'processing'}", 300)

    # --- Instagram ------------------------------------------------------------------------------------------
    def _reopen_time(self) -> datetime:
        now = self.clock()
        recent = sorted(parse_iso(p["published_at"]) for p in self.store.all_posts()
                        if p["platform"] == "instagram" and p["published_at"]
                        and parse_iso(p["published_at"]) > now - timedelta(hours=24))
        return (recent[0] + timedelta(hours=24, minutes=5)) if recent else now + timedelta(hours=1)

    @contextmanager
    def _links(self, files: list[Path]):
        if self.instagram.dry_run or self.public_files is None:
            yield [str(f) for f in files]                    # dry-run: nothing leaves the machine
        else:
            with self.public_files(files) as urls:
                yield urls

    def run_instagram(self, post_id: int) -> None:
        post = self.store.post(post_id)
        if not post or post["status"] in (P_PUBLISHED, P_FAILED, P_CANCELLED):
            return
        self._guard(post, self.instagram)
        ig = self.instagram
        render = self.store.render(post["render_id"])
        caption = instagram_caption(render["caption"], render["hashtags"])
        media_id = post["remote_id"]
        if not media_id and (post["attempts"] or post["container_id"]):
            media_id = ig.find_by_caption(caption, parse_iso(post["created_at"]))
            if media_id:
                log.info("Instagram post %s: found the earlier post by its caption; not posting again", post_id)
        if not media_id:
            used, total = ig.publishing_quota()
            if used >= total:
                raise InstagramPublishLimit(f"{used}/{total} posts in 24 h", self._reopen_time())
            self.store.update_post(post_id, P_UPLOADING, attempts=post["attempts"] + 1)
            container = post["container_id"]
            if container and ig.container_status(container) != "FINISHED":
                container = None                         # its temporary link is gone: make a new one
            if not container:
                files = [Path(render["video_path"]), Path(render["cover_instagram"])]
                with self._links(files) as (video_url, cover_url):
                    container = ig.create_reel(video_url, cover_url, caption, self.settings.instagram.share_to_feed)
                    self.store.update_post(post_id, P_PROCESSING, "container created", container_id=container)
                    self._wait_finished(container)
            media_id = ig.publish(container)
        self.store.update_post(post_id, remote_id=media_id)
        permalink = ig.permalink(media_id)
        self.store.update_post(post_id, P_PUBLISHED, "published", permalink=permalink or None,
                               published_at=self.clock())
        self.after_post(post["video_id"])

    def _wait_finished(self, container: str) -> None:
        deadline = self.settings.instagram.container_timeout_minutes * 60
        waited = 0.0
        while True:
            status = self.instagram.container_status(container)
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise InstagramRetryable(f"Instagram could not process the video ({status})", 300)
            if waited >= deadline:
                raise InstagramRetryable("Instagram is still processing the video", 300)
            self.sleep(IG_POLL_SECONDS)
            waited += IG_POLL_SECONDS

    # --- outcome --------------------------------------------------------------------------------------------
    def fail(self, post_id: int, error: str) -> None:
        post = self.store.post(post_id)
        if not post or post["status"] in (P_PUBLISHED, P_CANCELLED):
            return
        self.store.update_post(post_id, P_FAILED, error, last_error=error[:1000])
        safe_record(self.lessons, "upload", [f"{post['platform']}: {error}"])
        self.after_post(post["video_id"])

    def after_post(self, video_id: int) -> None:
        posts = self.store.posts_for(video_id)
        if not posts or any(p["status"] not in (P_PUBLISHED, P_FAILED) for p in posts):
            return
        ok = all(p["status"] == P_PUBLISHED for p in posts)
        self.store.set_status(video_id, POSTED if ok else PARTIAL)
        # Exactly one message, even if two platform jobs finish at the same moment.
        if self.store.db.execute("UPDATE videos SET announced_at=? WHERE id=? AND announced_at IS NULL",
                                 (self.clock().isoformat(timespec="seconds"), video_id)):
            self.outbox.add("published", video_id=video_id)


def make_public_files(root: Path):
    from .tunnel import cloudflared_binary, public_files

    def factory(files: list[Path]):
        return public_files(files, cloudflared_binary(root))
    return factory


__all__ = ["Publisher", "NotAuthorized", "RetryLater", "make_public_files", "P_QUEUED", "nullcontext"]
