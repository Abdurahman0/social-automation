"""Shared test wiring: a temporary project root, a fake Claude, a fake transcriber, a controllable clock."""

from __future__ import annotations

import shutil
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from socialauto.app import build_app  # noqa: E402
from socialauto.config import ContentConfig, load_settings  # noqa: E402
from socialauto.video.images import PlaceholderProvider  # noqa: E402
from socialauto.voice import Word  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
SAMPLE_VOICE = FIXTURES / "sample_voice_short.wav"
SAMPLE_TEXT = ("Octopuses have three hearts. Two pump blood to the gills, and one pumps it to the rest of the body. "
               "When an octopus swims, that third heart stops beating.")


def make_script(title: str = "The Octopus Has Three Hearts", text: str = SAMPLE_TEXT, topic: str = "octopus hearts"):
    import re
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    return {"topic": topic, "hook": sentences[0], "summary": "Why an octopus has three hearts.",
            "target_viewer": "curious adults", "title": title, "thumbnail_text": "Three hearts?!",
            "caption": "An octopus runs on three hearts — and one of them stops when it swims.",
            "hashtags": ["Octopus", "OceanFacts", "Biology"], "sources": ["Smithsonian Ocean"],
            "scenes": [{"narration": s, "visual": f"photo for: {s}"} for s in sentences]}


class FakeClaude:
    """Returns queued scripts; records every call (task, prompt)."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.queue: list[dict] = []
        self.error: Exception | None = None

    def generate_json(self, task, prompt, schema, system_prompt, tools=(), timeout=None):
        self.calls.append((task, prompt))
        if self.error:
            err, self.error = self.error, None
            raise err
        if self.queue:
            return self.queue.pop(0)
        return make_script(title=f"Fact number {len(self.calls)}", topic=f"topic {len(self.calls)}")


class FakeTranscriber:
    """Words spread evenly over the clean file; or a fixed text."""

    def __init__(self, text: str = SAMPLE_TEXT):
        self.text = text
        self.calls = 0

    def transcribe(self, wav: Path, language: str = "en") -> list[Word]:
        from socialauto.voice import wav_duration
        self.calls += 1
        words = self.text.split()
        d = wav_duration(wav)
        step = d / max(1, len(words))
        return [Word(w, i * step, (i + 0.9) * step) for i, w in enumerate(words)]


class Clock:
    def __init__(self, start: datetime):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kw) -> None:
        self.now += timedelta(**kw)


@pytest.fixture
def clock():
    return Clock(datetime(2026, 11, 9, 6, 0, tzinfo=timezone.utc))   # 11:00 in Tashkent


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "proj"
    (r / "assets").mkdir(parents=True)
    shutil.copytree(ROOT / "assets" / "fonts", r / "assets" / "fonts")
    (r / "assets" / "music").mkdir()
    return r


@pytest.fixture
def settings(root):
    s = load_settings(ROOT / "config.toml", root / "missing.env", root=root)
    content = ContentConfig(**{**s.content.__dict__, "min_seconds": 6, "max_seconds": 14, "scenes": 3})
    return replace(s, content=content, allowed_user_ids=frozenset({111}), telegram_token="x",
                   dashboard_password="secret-pass", flow="facts", buffer_api_key="", pexels_api_key="",
                   pixabay_api_key="")


@pytest.fixture
def fake_claude():
    return FakeClaude()


@pytest.fixture
def transcriber():
    return FakeTranscriber()


@pytest.fixture
def app(settings, fake_claude, transcriber, clock):
    return build_app(settings, claude=fake_claude, transcriber=transcriber, clock=clock,
                     images=PlaceholderProvider(str(settings.root / settings.video.font)), sleep=lambda s: None)


def run_all_jobs(app, limit: int = 30, kinds_skip: tuple = ()) -> list[str]:
    """Run due jobs until none is left; returns the kinds that ran."""
    ran = []
    for _ in range(limit):
        job = app.jobs.claim_next(exclude=kinds_skip, now=app.clock().isoformat())
        if not job:
            break
        ran.append(job.kind)
        app.workflow.run_job(job)
    return ran


def outbox_kinds(app) -> list[str]:
    return [i.kind for i in app.outbox.pending(200)]
