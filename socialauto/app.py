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


def reel_places(settings: Settings):
    from .reel.naming import Places
    return Places(settings.resolve(settings.reel.work_base), settings.resolve(settings.reel.exports),
                  settings.resolve(settings.reel.research_dir), settings.resolve(settings.reel.reels_dir))


def build_app(settings: Settings, *, claude=None, youtube=None, instagram=None, images: ImageProvider | None = None,
              transcriber: Transcriber | None = None, clock: Callable[[], datetime] | None = None,
              public_files=None, sleep=None, buffer=None, buffer_stats=None, broll_providers=None,
              reel_renderer=None) -> App:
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
    writer = Writer(settings.content, claude, lessons)
    if settings.flow == "owner_reel":
        from .reel.align import RubaiSTT
        from .reel.broll import make_providers
        from .reel.buffer import DryRunBuffer, GraphBuffer
        from .reel.flow import ReelWorkflow
        from .reel.render import ReelRenderer
        from .reel.writer import ReelWriter
        if transcriber is None:
            stt = RubaiSTT(settings.resolve(settings.reel.stt_model))
            transcriber = stt if stt.available() else WhisperTranscriber(settings.voice, settings.root / "models" / "whisper")
        if buffer_stats is None and settings.buffer_api_key:
            buffer_stats = GraphBuffer(settings.buffer_api_key)            # read-only use: statistics, past posts
        if buffer is None:
            buffer = DryRunBuffer(dry, clock) if settings.dry_run else (
                GraphBuffer(settings.buffer_api_key) if settings.buffer_api_key else None)
        places = reel_places(settings)
        if broll_providers is None:
            broll_providers = make_providers(tuple(settings.reel.broll_providers), settings.pexels_api_key,
                                             settings.pixabay_api_key)
        if reel_renderer is None:
            reel_renderer = ReelRenderer(settings.root, places, settings.resolve(settings.video.music_dir),
                                         settings.reel.music_volume_db, settings.reel.remotion_concurrency)
        reel_writer = ReelWriter(claude, settings.content.niche, settings.reel.language, settings.reel.words_per_second,
                                 lessons)
        reel_public = public_files or (make_public_files(settings.root) if not settings.dry_run else None)
        workflow = ReelWorkflow(settings, store, jobs, outbox, kv, writer, renderer, transcriber, publisher, budget,
                                lessons, clock, buffer=buffer, buffer_stats=buffer_stats, reel_writer=reel_writer,
                                places=places, reel_renderer=reel_renderer, broll_providers=broll_providers,
                                public_files=reel_public)
    else:
        transcriber = transcriber or WhisperTranscriber(settings.voice, settings.root / "models" / "whisper")
        workflow = Workflow(settings, store, jobs, outbox, kv, writer, renderer, transcriber, publisher, budget, lessons,
                            clock)
    return App(settings, db, store, jobs, kv, outbox, lessons, budget, claude, publisher, workflow, youtube, instagram,
               clock)
