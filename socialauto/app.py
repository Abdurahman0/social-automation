"""Builds every component once, so the bot service, the website, the CLI, the demo and tests share the wiring."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from .claude_budget import Budget
from .claude_client import ClaudeClient
from .config import Settings
from .content import Writer
from .db import KV, Database
from .jobs import JobQueue
from .lessons import Lessons, LessonsClaude
from .outbox import Outbox
from .publishing.dryrun import DryRunLog
from .publishing.instagram import DryRunInstagramClient, GraphInstagramClient
from .publishing.publisher import Publisher, make_public_files
from .publishing.youtube import DryRunYouTubeClient, GoogleYouTubeClient
from .store import Store
from .video.images import ImageProvider, make_provider
from .video.render import Renderer
from .voice import Transcriber, WhisperTranscriber
from .workflow import Workflow


@dataclass
class App:
    settings: Settings
    db: Database
    store: Store
    jobs: JobQueue
    kv: KV
    outbox: Outbox
    lessons: Lessons
    budget: Budget
    claude: Any
    publisher: Publisher
    workflow: Workflow
    youtube: Any
    instagram: Any
    clock: Callable[[], datetime]


def utc_clock() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def real_youtube(settings: Settings) -> GoogleYouTubeClient:
    return GoogleYouTubeClient(settings.resolve(settings.youtube.client_secret_file),
                               settings.resolve(settings.youtube.token_file), settings.youtube.expected_channel_id)


def real_instagram(settings: Settings) -> GraphInstagramClient:
    return GraphInstagramClient(settings.resolve(settings.instagram.token_file), settings.instagram.graph_version,
                                settings.meta_app_id, settings.meta_app_secret)


def build_app(settings: Settings, *, claude=None, youtube=None, instagram=None, images: ImageProvider | None = None,
              transcriber: Transcriber | None = None, clock: Callable[[], datetime] | None = None,
              public_files=None, sleep=None) -> App:
    for d in (settings.data_dir, settings.work_dir, settings.logs_dir, settings.claude_workdir, settings.voices_dir):
        d.mkdir(parents=True, exist_ok=True)
    db = Database(settings.db_path)
    db.migrate()
    clock = clock or utc_clock
    store, jobs, kv, outbox = Store(db), JobQueue(db, clock), KV(db), Outbox(db)
    lessons = Lessons(db, settings.data_dir / "lessons.md")
    budget = Budget(db, clock)
    if claude is None:
        claude = ClaudeClient(settings.claude, settings.claude_workdir, budget)
    claude = LessonsClaude(claude, lessons)                 # prompts learn from earlier mistakes (law 11)
    dry = DryRunLog(settings.dryrun_posts_path)
    if youtube is None:
        youtube = DryRunYouTubeClient(dry, clock) if settings.dry_run else real_youtube(settings)
    if instagram is None:
        instagram = DryRunInstagramClient(dry, clock) if settings.dry_run else real_instagram(settings)
    if public_files is None and not settings.dry_run:
        public_files = make_public_files(settings.root)
    publisher = Publisher(settings, store, jobs, outbox, kv, youtube, instagram, clock, lessons, public_files, sleep)
    images = images or make_provider(settings.video)
    renderer = Renderer(settings.video, settings.content, images, settings.root)
    transcriber = transcriber or WhisperTranscriber(settings.voice, settings.root / "models" / "whisper")
    writer = Writer(settings.content, claude, lessons)
    workflow = Workflow(settings, store, jobs, outbox, kv, writer, renderer, transcriber, publisher, budget, lessons,
                        clock)
    return App(settings, db, store, jobs, kv, outbox, lessons, budget, claude, publisher, workflow, youtube, instagram,
               clock)
