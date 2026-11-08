"""Approved script + the owner's cleaned voice -> finished vertical video, thumbnails and quality report.

    scene images (free Pollinations, cached per version) -> scene timing from the owner's real word timestamps
    -> captions from his words (ASS, current word highlighted) -> music bed under the voice (ducking, -14 LUFS)
    -> FFmpeg render 1080x1920 (slow Ken Burns moves + crossfades) -> thumbnails -> quality gate

The video's length follows the voice: it starts with the first word and holds a moment after the last one.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..config import ContentConfig, VideoConfig
from ..voice import Word, scene_starts
from . import audio, captions, ffmpeg, quality, thumbnails
from .images import ImageProvider, compose_prompt, seed_for

log = logging.getLogger(__name__)

TAIL = 0.9          # hold after the last word
LEAD = 0.0          # the first word is spoken from frame 0 (the hook)

Progress = Callable[[float, str], None]


class RenderError(RuntimeError):
    pass


@dataclass
class RenderResult:
    video_path: Path
    thumb_youtube: Path
    cover_instagram: Path
    duration: float
    gate: quality.Gate
    report: dict


def scene_durations(starts: list[float], total: float) -> list[float]:
    ends = starts[1:] + [total]
    return [max(1.0, e - s) for s, e in zip(starts, ends)]


def label_for(cfg: ContentConfig) -> str:
    return "DID YOU KNOW?" if "fact" in cfg.niche.lower() else cfg.niche.upper()[:22]


class Renderer:
    def __init__(self, cfg: VideoConfig, content: ContentConfig, images: ImageProvider, root: Path):
        self.cfg = cfg
        self.content = content
        self.images = images
        self.root = root

    def _path(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else self.root / p

    def render(self, *, script: dict, voice_wav: Path, words: list[Word], voice_seconds: float, workdir: Path,
               seed_key: str, version: int, voice_levels: dict | None = None,
               progress: Progress = lambda f, m: None) -> RenderResult:
        cfg = self.cfg
        workdir.mkdir(parents=True, exist_ok=True)
        scenes = script["scenes"]
        base_seed = seed_for(seed_key)

        # 1. Images (kept per version, so a retried render reuses what it already has).
        images = []
        for i, scene in enumerate(scenes, start=1):
            path = workdir / "images" / f"scene-{i:02d}.jpg"
            if not path.exists():
                progress(0.05 + 0.45 * (i - 1) / len(scenes), f"image {i}/{len(scenes)}")
                prompt = compose_prompt(scene["visual"], cfg.art_style)
                self.images.generate(prompt, path, 768, 1344, base_seed + version * 1000 + i)
                (workdir / "images" / f"scene-{i:02d}.prompt.txt").write_text(prompt, encoding="utf-8")
            images.append(path)

        # 2. Timing: the video follows the owner's voice.
        total = round(voice_seconds + LEAD + TAIL, 3)
        if total > self.content.hard_max_seconds + 0.5:
            raise RenderError(f"the voice is {voice_seconds:.1f}s; with the ending the video would pass the "
                              f"{self.content.hard_max_seconds}s limit")
        starts = scene_starts([s["narration"] for s in scenes], words)
        durations = scene_durations(starts, total)
        durations[-1] = max(1.0, total - sum(durations[:-1]))

        # 3. Captions from the spoken words.
        progress(0.55, "captions")
        lines = captions.group(words, offset=LEAD)
        subs = captions.write_ass(workdir / "captions.ass", lines, cfg.width, cfg.height,
                                  captions.font_family(str(self._path(cfg.font))))

        # 4. Voice + music (+ soft whooshes on scene changes), loudness-normalized.
        progress(0.6, "music")
        voice_track = workdir / "voice_track.wav"
        ffmpeg.run([ffmpeg.binary("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(voice_wav), "-af",
                    f"adelay={int(LEAD * 1000)}:all=1,apad", "-t", f"{total:.3f}", "-ar", "48000", "-ac", "1",
                    str(voice_track)])
        track = audio.pick_music_track(self._path(cfg.music_dir), base_seed + version)
        music = workdir / "music.wav"
        if track:
            ffmpeg.decode_audio(track, music, total, 48000)
        else:
            audio.write_wav(music, audio.synth_music(total, base_seed + version))
        cuts = [LEAD + s for s in starts[1:]]
        sfx = audio.write_wav(workdir / "sfx.wav", audio.sfx_track(total, cuts, base_seed))
        mixed = ffmpeg.mix_audio(voice_track, music, sfx, workdir / "mix.wav", cfg.music_volume_db)

        # 5. Render.
        progress(0.7, "rendering")
        out, tmp = workdir / "video.mp4", workdir / "video.partial.mp4"
        ffmpeg.compose([ffmpeg.Clip(p, d) for p, d in zip(images, durations)], mixed, subs, tmp,
                       width=cfg.width, height=cfg.height, fps=cfg.fps, preset=cfg.x264_preset,
                       fonts_dir=self._path(cfg.font).parent)
        tmp.replace(out)

        # 6. Thumbnails from the hook scene.
        progress(0.88, "thumbnails")
        headline = script.get("thumbnail_text") or script["title"]
        label = label_for(self.content)
        font = str(self._path(cfg.headline_font))
        yt = thumbnails.youtube_thumbnail(images[0], workdir / "thumb_youtube.jpg", headline, label, font)
        ig = thumbnails.instagram_cover(images[0], workdir / "cover_instagram.jpg", headline, label, font)

        # 7. Quality gate.
        progress(0.93, "quality gate")
        gate = quality.run_gate(out, voice_track, lines, yt, ig, width=cfg.width, height=cfg.height, fps=cfg.fps,
                                hard_max=self.content.hard_max_seconds, voice_seconds=voice_seconds,
                                voice_levels=voice_levels)
        quality.save(gate, workdir / "quality.json")
        report = {"scenes": len(scenes), "scene_seconds": [round(d, 2) for d in durations],
                  "caption_lines": len(lines), "music": track.name if track else "synthesized",
                  "image_provider": self.images.name, "thumbnails": {"youtube": yt.as_dict(), "instagram": ig.as_dict()},
                  "quality": gate.as_dict(), "duration": total}
        (workdir / "render.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        progress(1.0, "done")
        return RenderResult(out, yt.path, ig.path, total, gate, report)
