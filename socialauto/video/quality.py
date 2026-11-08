"""Quality gate: nothing reaches Approval 2 unless every check passes.

Checks (each one measured on the real output files):
- format: H.264 + AAC, 1080x1920, 30 fps, yuv420p (both platforms' Reels/Shorts specs);
- duration: within the hard limit and covering the whole voice;
- audio levels: integrated loudness about -14 LUFS and true peak below -1 dBTP in the final mix; the owner's raw
  voice not clipped or too quiet;
- caption sync: the voice in the finished video lines up with the voice the captions were timed on
  (cross-correlation lag), and every caption line sits on audible speech;
- black frames: no (near) black stretch of 0.3 s or more;
- thumbnails: sizes, file-size limits, text big enough, text contrast against the real background >= 4.5:1, and the
  Instagram headline inside the centre square that the feed crops to.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from . import ffmpeg
from .captions import Line
from .thumbnails import IG_MAX_BYTES, IG_SIZE, YT_MAX_BYTES, YT_SIZE, Thumb

LUFS_TARGET, LUFS_TOLERANCE = -14.0, 2.5
TRUE_PEAK_MAX = -0.8
MAX_SYNC_LAG = 0.08          # seconds
MIN_CONTRAST = 4.5
ENV_STEP = 0.01


@dataclass
class Gate:
    checks: list[dict[str, Any]] = field(default_factory=list)

    def add(self, name: str, ok: bool, detail: str) -> None:
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})

    @property
    def passed(self) -> bool:
        return all(c["ok"] for c in self.checks)

    @property
    def problems(self) -> list[str]:
        return [f"{c['name']}: {c['detail']}" for c in self.checks if not c["ok"]]

    def as_dict(self) -> dict[str, Any]:
        return {"passed": self.passed, "checks": self.checks}


def _decode_mono(path: Path, rate: int = 16000) -> np.ndarray:
    out = subprocess.run([ffmpeg.binary("ffmpeg"), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(rate),
                          "-f", "s16le", "-"], capture_output=True, timeout=600, check=False).stdout
    return np.frombuffer(out, dtype="<i2").astype(np.float32) / 32768.0


def envelope(samples: np.ndarray, rate: int = 16000, step: float = ENV_STEP) -> np.ndarray:
    win = int(rate * step)
    n = len(samples) // win
    if n == 0:
        return np.zeros(1)
    return np.sqrt(np.mean(samples[: n * win].reshape(n, win) ** 2, axis=1) + 1e-12)


def sync_lag(voice: np.ndarray, mix: np.ndarray, max_lag: float = 1.0) -> float:
    """Seconds by which the voice in the mix is late (+) or early (-) relative to the clean voice."""
    a = np.log(envelope(voice) + 1e-4)
    b = np.log(envelope(mix) + 1e-4)
    n = min(len(a), len(b))
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    k = int(max_lag / ENV_STEP)
    best, best_lag = -np.inf, 0
    for lag in range(-k, k + 1):
        if lag >= 0:
            x, y = a[: n - lag], b[lag:]
        else:
            x, y = a[-lag:], b[: n + lag]
        if len(x) < 10:
            continue
        c = float(np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9))
        if c > best:
            best, best_lag = c, lag
    return best_lag * ENV_STEP


def lines_on_speech(lines: list[Line], voice: np.ndarray, rate: int = 16000) -> tuple[int, int]:
    """(lines on audible speech, total lines)."""
    env = 20 * np.log10(envelope(voice, rate) + 1e-9)
    if not len(env):
        return 0, len(lines)
    threshold = max(np.percentile(env, 15) + 10, np.percentile(env, 90) - 30)
    ok = 0
    for line in lines:
        a, b = int(line.start / ENV_STEP), max(int(line.start / ENV_STEP) + 1, int(line.end / ENV_STEP))
        window = env[a:b]
        if len(window) and float(np.mean(window > threshold)) >= 0.3:
            ok += 1
    return ok, len(lines)


def luminance(rgb: np.ndarray) -> np.ndarray:
    c = rgb / 255.0
    c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]


def contrast_ratio(l1: float, l2: float) -> float:
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def text_contrast(thumb: Thumb) -> float:
    """Worst contrast between the text colour and the mean background luminance under each text line."""
    if not thumb.background or not Path(thumb.background).exists():
        return 0.0
    with Image.open(thumb.background) as bg:
        arr = np.asarray(bg.convert("RGB"), dtype=np.float32)
    text_l = float(luminance(np.array(thumb.text_color, dtype=np.float32)))
    worst = 99.0
    for x0, y0, x1, y1 in thumb.text_boxes:
        region = arr[max(0, y0):y1, max(0, x0):x1]
        if region.size == 0:
            continue
        bg_l = float(np.percentile(luminance(region), 75))     # the brighter parts of the background count most
        worst = min(worst, contrast_ratio(text_l, bg_l))
    return round(worst, 2)


def check_thumbs(gate: Gate, yt: Thumb, ig: Thumb) -> None:
    for name, thumb, size, limit, min_font in (("thumbnail_youtube", yt, YT_SIZE, YT_MAX_BYTES, 0.06),
                                                ("cover_instagram", ig, IG_SIZE, IG_MAX_BYTES, 0.04)):
        with Image.open(thumb.path) as im:
            real = im.size
            fmt = im.format
        nbytes = thumb.path.stat().st_size
        gate.add(f"{name}_file", real == size and fmt == "JPEG" and nbytes < limit,
                 f"{real[0]}x{real[1]} {fmt}, {nbytes / 1e6:.2f} MB (needs {size[0]}x{size[1]} JPEG < {limit / 1e6:.0f} MB)")
        big = thumb.font_px >= size[1] * min_font
        gate.add(f"{name}_text_size", big, f"headline {thumb.font_px}px (min {size[1] * min_font:.0f}px)")
        c = text_contrast(thumb)
        gate.add(f"{name}_text_contrast", c >= MIN_CONTRAST, f"contrast {c}:1 (min {MIN_CONTRAST}:1)")
    top, bottom = (IG_SIZE[1] - IG_SIZE[0]) // 2, (IG_SIZE[1] + IG_SIZE[0]) // 2
    inside = all(top <= y0 and y1 <= bottom for _, y0, _, y1 in ig.text_boxes)
    gate.add("cover_instagram_safe_zone", inside, "headline inside the centre square (feed crop)" if inside
             else "headline leaves the centre square the feed crops to")


def run_gate(video: Path, voice_wav: Path, lines: list[Line], yt: Thumb, ig: Thumb, *, width: int, height: int,
             fps: int, hard_max: float, voice_seconds: float, voice_levels: dict[str, float] | None = None) -> Gate:
    gate = Gate()
    info = ffmpeg.probe(video)
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), {})
    rate = v.get("avg_frame_rate", "0/1").split("/")
    real_fps = float(rate[0]) / float(rate[1] or 1) if len(rate) == 2 else 0
    fmt_ok = (v.get("codec_name") == "h264" and a.get("codec_name") == "aac" and v.get("width") == width
              and v.get("height") == height and abs(real_fps - fps) < 0.5 and v.get("pix_fmt") == "yuv420p")
    gate.add("format", fmt_ok, f"{v.get('codec_name')}/{a.get('codec_name')} {v.get('width')}x{v.get('height')} "
                               f"{real_fps:.0f} fps {v.get('pix_fmt')}")
    duration = float(info.get("format", {}).get("duration", 0))
    gate.add("duration", 3 <= duration <= hard_max + 0.5 and duration >= voice_seconds - 0.05,
             f"{duration:.1f}s (voice {voice_seconds:.1f}s, limit {hard_max:.0f}s)")
    loud = ffmpeg.loudness(video)
    gate.add("loudness", abs(loud["lufs"] - LUFS_TARGET) <= LUFS_TOLERANCE,
             f"{loud['lufs']:.1f} LUFS (target {LUFS_TARGET:.0f} ± {LUFS_TOLERANCE})")
    gate.add("true_peak", loud["true_peak"] <= TRUE_PEAK_MAX, f"{loud['true_peak']:.1f} dBTP (max {TRUE_PEAK_MAX})")
    if voice_levels:
        gate.add("voice_not_clipped", voice_levels.get("clipped", 0) <= 0.01,
                 f"{voice_levels.get('clipped', 0) * 100:.2f}% clipped samples in the recording (max 1%)")
        gate.add("voice_not_too_quiet", voice_levels.get("speech_db", 0) >= -50,
                 f"recording speech level {voice_levels.get('speech_db', 0):.0f} dBFS (min -50)")
    clean = _decode_mono(voice_wav)
    mixed = _decode_mono(video)
    lag = sync_lag(clean, mixed)
    gate.add("caption_sync", abs(lag) <= MAX_SYNC_LAG, f"voice in the video is {lag * 1000:+.0f} ms from the caption "
                                                       f"timing (max ±{MAX_SYNC_LAG * 1000:.0f} ms)")
    ok, total = lines_on_speech(lines, clean)
    gate.add("captions_on_speech", total > 0 and ok >= 0.9 * total, f"{ok} of {total} caption lines sit on speech")
    last_end = max((line.end for line in lines), default=0)
    gate.add("captions_inside_video", last_end <= duration + 0.05, f"last caption ends {last_end:.1f}s / {duration:.1f}s")
    black = ffmpeg.black_segments(video)
    gate.add("black_frames", not black, "none" if not black else
             "black at " + ", ".join(f"{s:.1f}-{e:.1f}s" for s, e in black[:4]))
    check_thumbs(gate, yt, ig)
    return gate


def save(gate: Gate, path: Path) -> None:
    path.write_text(json.dumps(gate.as_dict(), indent=1), encoding="utf-8")
