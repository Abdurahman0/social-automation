"""Quality gate on real renders: passes a good video, catches black frames, caption/voice drift, loudness,
clipping and unreadable thumbnails."""

import subprocess
from pathlib import Path

import pytest
from conftest import SAMPLE_TEXT, SAMPLE_VOICE, make_script
from PIL import Image

from socialauto.video import captions, ffmpeg, quality
from socialauto.video.images import PlaceholderProvider
from socialauto.video.render import Renderer
from socialauto.video.thumbnails import Thumb, instagram_cover, youtube_thumbnail
from socialauto.voice import WhisperTranscriber, process

pytestmark = pytest.mark.render


class BlackImages:
    name = "black"

    def generate(self, prompt, out, width, height, seed):
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (width, height), (0, 0, 0)).save(out)
        return out


@pytest.fixture(scope="module")
def voice(tmp_path_factory):
    from socialauto.config import load_settings
    s = load_settings()
    return process(SAMPLE_VOICE, tmp_path_factory.mktemp("voice"), s.voice,
                   WhisperTranscriber(s.voice, s.root / "models" / "whisper"), "en")


@pytest.fixture(scope="module")
def good(tmp_path_factory, voice):
    from socialauto.config import load_settings
    s = load_settings()
    r = Renderer(s.video, s.content, PlaceholderProvider(str(s.root / s.video.font)), s.root)
    return r.render(script=make_script(text=SAMPLE_TEXT), voice_wav=voice.clean_path, words=voice.words,
                    voice_seconds=voice.duration, workdir=tmp_path_factory.mktemp("good"), seed_key="q", version=1,
                    voice_levels=voice.levels), s


def check(gate, name):
    return next(c for c in gate.checks if c["name"] == name)


def test_good_render_passes_every_check(good, voice):
    result, _ = good
    assert result.gate.passed, result.gate.problems
    names = {c["name"] for c in result.gate.checks}
    assert {"format", "duration", "loudness", "true_peak", "caption_sync", "captions_on_speech", "black_frames",
            "voice_not_clipped", "voice_not_too_quiet", "thumbnail_youtube_text_contrast",
            "cover_instagram_safe_zone"} <= names
    info = ffmpeg.probe(result.video_path)
    assert float(info["format"]["duration"]) == pytest.approx(voice.duration + 0.9, abs=0.15)   # follows the voice


def test_black_frames_fail(tmp_path, voice):
    from socialauto.config import load_settings
    s = load_settings()
    r = Renderer(s.video, s.content, BlackImages(), s.root)
    res = r.render(script=make_script(), voice_wav=voice.clean_path, words=voice.words, voice_seconds=voice.duration,
                   workdir=tmp_path, seed_key="b", version=1)
    assert not check(res.gate, "black_frames")["ok"]


def test_caption_drift_fails(good, voice, tmp_path):
    result, s = good
    late = tmp_path / "late.wav"                               # captions timed on a voice 0.5 s off
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice.clean_path), "-af", "adelay=500:all=1",
                    str(late)], check=True)
    lines = captions.group(voice.words)
    yt = Thumb(result.thumb_youtube, (1280, 720), 100)
    gate = quality.run_gate(result.video_path, late, lines, yt, yt, width=1080, height=1920, fps=30, hard_max=59,
                            voice_seconds=voice.duration)
    assert not check(gate, "caption_sync")["ok"]


def test_quiet_mix_and_clipped_voice_fail(good, voice, tmp_path):
    result, _ = good
    quiet = tmp_path / "quiet.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(result.video_path), "-c:v", "copy", "-af",
                    "volume=-25dB", "-c:a", "aac", str(quiet)], check=True)
    yt = Thumb(result.thumb_youtube, (1280, 720), 100)
    gate = quality.run_gate(quiet, voice.clean_path, captions.group(voice.words), yt, yt, width=1080, height=1920,
                            fps=30, hard_max=59, voice_seconds=voice.duration,
                            voice_levels={"clipped": 0.05, "speech_db": -60})
    assert not check(gate, "loudness")["ok"]
    assert not check(gate, "voice_not_clipped")["ok"] and not check(gate, "voice_not_too_quiet")["ok"]


def test_unreadable_thumbnail_fails(tmp_path):
    white = tmp_path / "white.jpg"
    Image.new("RGB", (768, 1344), (255, 255, 255)).save(white)
    font = str(Path(__file__).resolve().parent.parent / "assets/fonts/Anton-Regular.ttf")
    ok_yt = youtube_thumbnail(white, tmp_path / "yt.jpg", "Three hearts", "DID YOU KNOW?", font)
    ok_ig = instagram_cover(white, tmp_path / "ig.jpg", "Three hearts", "DID YOU KNOW?", font)
    gate = quality.Gate()
    quality.check_thumbs(gate, ok_yt, ok_ig)
    assert gate.passed, gate.problems                          # our own design stays readable even on white
    bad = Thumb(ok_ig.path, (1080, 1920), 30, [(100, 100, 900, 200)], white)   # tiny text on white, top edge
    gate = quality.Gate()
    quality.check_thumbs(gate, ok_yt, bad)
    failed = {c["name"] for c in gate.checks if not c["ok"]}
    assert {"cover_instagram_text_size", "cover_instagram_text_contrast", "cover_instagram_safe_zone"} <= failed
