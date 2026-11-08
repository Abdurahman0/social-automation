"""Burned-in captions built from what the owner actually said (Whisper word timestamps).

Words are grouped into short lines (1-3 words, a line also ends at punctuation). While a line is on screen, the word
being spoken right now is highlighted, so the captions visibly follow the voice. Times come straight from the
transcription of the cleaned voice file that is mixed into the video, so they are in sync by construction; the
quality gate measures it again against the audio.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..voice import Word

MAX_WORDS = 3
MAX_CHARS = 18
HOLD = 0.25            # a line stays this long after its last word if nothing follows at once
HIGHLIGHT = "&H0033D6FF&"   # warm yellow (ASS colours are &HAABBGGRR)


@dataclass(frozen=True)
class Line:
    start: float
    end: float
    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


def group(words: list[Word], offset: float = 0.0) -> list[Line]:
    lines: list[Line] = []
    cur: list[Word] = []
    for w in words:
        cur.append(Word(w.text, w.start + offset, w.end + offset))
        chars = sum(len(x.text) + 1 for x in cur)
        if len(cur) >= MAX_WORDS or chars >= MAX_CHARS or re.search(r"[,;:.!?…]$", w.text):
            lines.append(Line(cur[0].start, cur[-1].end, tuple(cur)))
            cur = []
    if cur:
        lines.append(Line(cur[0].start, cur[-1].end, tuple(cur)))
    out = []
    for i, line in enumerate(lines):          # hold each line until the next starts (no flicker), max HOLD extra
        nxt = lines[i + 1].start if i + 1 < len(lines) else line.end + HOLD
        out.append(Line(line.start, max(line.end, min(nxt, line.end + HOLD)), line.words))
    return out


def _ts(seconds: float) -> str:
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def events(lines: list[Line]) -> list[tuple[float, float, str]]:
    """(start, end, ASS text) per highlight state: one event per spoken word of each line."""
    out = []
    for line in lines:
        ws = line.words
        for k, w in enumerate(ws):
            start = line.start if k == 0 else w.start
            end = ws[k + 1].start if k + 1 < len(ws) else line.end
            if end - start < 0.02:
                continue
            parts = [(f"{{\\c{HIGHLIGHT}}}{_esc(x.text.upper())}{{\\c&H00FFFFFF&}}" if j == k else _esc(x.text.upper()))
                     for j, x in enumerate(ws)]
            out.append((start, end, " ".join(parts)))
    return out


def write_ass(path: Path, lines: list[Line], width: int, height: int, font_name: str) -> Path:
    # Lower-middle: clear of the Shorts/Reels title, buttons and caption overlays.
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{width // 12},&H00FFFFFF,&H00FFFFFF,&H00101010,&H78000000,-1,0,0,0,100,100,1,0,1,{max(5, width // 150)},3,2,{width // 12},{width // 12},{int(height * 0.29)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    body = [f"Dialogue: 0,{_ts(s)},{_ts(e)},Default,,0,0,0,,{text}" for s, e, text in events(lines)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "\n".join(body) + "\n", encoding="utf-8")
    return path


def font_family(font_path: str) -> str:
    """The family name libass needs, from the font file's own name table."""
    try:
        from PIL import ImageFont
        return ImageFont.truetype(font_path, 20).getname()[0]
    except Exception:          # noqa: BLE001
        return "Sans"
