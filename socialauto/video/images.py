"""Scene image providers (copied from ytauto).

    pollinations  free anonymous "classic" image API (no account, no key). Checked 2026-10-28: about
                  580x1015 images with a small "pollinations.ai" mark in the corner, at most one
                  image every 45 s per IP (HTTP 402 FREE_LIMIT) and occasional HTTP 503 when busy;
                  both are waited out and retried. Prompts leave this machine. No key is ever
                  sent: Pollinations keys spend "Pollen" credit, which can cost money.
    placeholder   offline title cards drawn with Pillow. Not AI art: used by dry runs and tests,
                  or in production only when video.allow_placeholder_images is true.

No provider silently falls back to another one: a failure fails the render, and you are told.
"""

import hashlib
import logging
import time
import textwrap
import urllib.parse
from pathlib import Path
from typing import Protocol

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..config import VideoConfig

log = logging.getLogger(__name__)

POLLINATIONS_URL = "https://image.pollinations.ai/prompt/{prompt}"
MAX_PROMPT_CHARS = 1200
NEGATIVE = "no text, no captions, no letters, no watermark, no logo"
BADGE_FRACTION = 0.05   # free Pollinations images carry a small "pollinations.ai" mark bottom-right
MAX_SEED = 2**31 - 1    # Pollinations answers HTTP 400 for a larger seed


class ImageError(RuntimeError):
    pass


class ImageProvider(Protocol):
    name: str

    def generate(self, prompt: str, out: Path, width: int, height: int, seed: int) -> Path: ...


def seed_for(*parts: object) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def _check_image(path: Path, min_side: int = 256) -> None:
    try:
        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            if min(img.size) < min_side:
                raise ImageError(f"image too small: {img.size}")
    except ImageError:
        raise
    except Exception as exc:
        raise ImageError(f"not a valid image: {exc}") from exc


def _crop_bottom(src: Path, out: Path, fraction: float) -> None:
    """Drop the bottom strip (the provider's badge); the renderer fills the frame by scaling anyway."""
    with Image.open(src) as img:
        rgb = img.convert("RGB")
    rgb.crop((0, 0, rgb.width, round(rgb.height * (1 - fraction)))).save(out, "JPEG", quality=95)


class PollinationsProvider:
    name = "pollinations"
    RETRY_STATUSES = {402, 429, 500, 502, 503, 504}

    def __init__(self, cfg: VideoConfig, session: requests.Session | None = None,
                 sleep=time.sleep, monotonic=time.monotonic):
        self.cfg = cfg
        self.session = session or requests.Session()
        self.sleep = sleep
        self.monotonic = monotonic
        self._last = -1e9

    def _pace(self) -> None:
        wait = self.cfg.image_min_interval_seconds - (self.monotonic() - self._last)
        if wait > 0:
            self.sleep(wait)
        self._last = self.monotonic()

    def generate(self, prompt: str, out: Path, width: int, height: int, seed: int) -> Path:
        url = POLLINATIONS_URL.format(prompt=urllib.parse.quote(f"{prompt}. {NEGATIVE}", safe=""))
        params = {"width": width, "height": height, "seed": seed % (MAX_SEED + 1), "model": self.cfg.pollinations_model,
                  "nologo": "true", "private": "true", "safe": "true"}
        last_error = ""
        for attempt in range(1, self.cfg.image_retries + 1):
            self._pace()
            try:
                resp = self.session.get(url, params=params, timeout=self.cfg.image_timeout_seconds)
            except requests.RequestException as exc:
                last_error = f"request failed: {type(exc).__name__}"
            else:
                ctype = resp.headers.get("content-type", "")
                if resp.status_code == 200 and ctype.startswith("image/"):
                    out.parent.mkdir(parents=True, exist_ok=True)
                    tmp = out.with_suffix(".part")
                    tmp.write_bytes(resp.content)
                    _check_image(tmp)
                    _crop_bottom(tmp, out, BADGE_FRACTION)
                    tmp.unlink(missing_ok=True)
                    return out
                last_error = f"HTTP {resp.status_code} ({ctype})"
                if resp.status_code not in self.RETRY_STATUSES:
                    break
            log.warning("pollinations attempt %s/%s: %s", attempt, self.cfg.image_retries, last_error)
            self.sleep(min(120, 15 * attempt))
        raise ImageError(f"pollinations failed: {last_error}")


class PlaceholderProvider:
    """Moody gradient card with the scene prompt. Clearly not AI art."""
    name = "placeholder"

    def __init__(self, font: str):
        self.font = font

    def generate(self, prompt: str, out: Path, width: int, height: int, seed: int) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        h = seed_for(prompt, seed)
        top = ((h >> 16) % 60 + 10, (h >> 8) % 50 + 15, h % 80 + 30)
        bottom = (5, 5, 12)
        img = Image.new("RGB", (width, height))
        draw = ImageDraw.Draw(img)
        for y in range(height):
            t = y / height
            draw.line([(0, y), (width, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
        for i in range(6):  # soft light blobs for some depth under the Ken Burns motion
            r = width // 3 + (h >> i) % (width // 3)
            cx, cy = (h >> (i * 3)) % width, (h >> (i * 5)) % height
            blob = Image.new("L", (width, height), 0)
            ImageDraw.Draw(blob).ellipse([cx - r, cy - r, cx + r, cy + r], fill=40)
            img.paste((200, 180, 140), mask=blob.filter(ImageFilter.GaussianBlur(r // 2)))
        try:
            font = ImageFont.truetype(self.font, size=width // 22)
        except OSError:
            font = ImageFont.load_default()
        text = "\n".join(textwrap.wrap(prompt[:220], 30))
        draw = ImageDraw.Draw(img)
        draw.multiline_text((width // 12, height // 3), text, font=font, fill=(235, 230, 220), spacing=12)
        img.save(out, quality=92)
        return out


def make_provider(cfg: VideoConfig, dry_run_placeholder: bool = False) -> ImageProvider:
    if dry_run_placeholder or cfg.image_provider == "placeholder":
        return PlaceholderProvider(cfg.font)
    return PollinationsProvider(cfg)


def compose_prompt(visual: str, art_style: str = "") -> str:
    """The channel's art style first (the model weighs the start most), then the scene, then framing."""
    parts = [art_style.strip()] if art_style.strip() else []
    parts.append(visual.strip())
    parts.append("vertical 9:16 frame, striking composition, high detail")
    return ". ".join(p.rstrip(".") for p in parts if p)[:MAX_PROMPT_CHARS]
