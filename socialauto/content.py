"""Ideas and scripts from Claude. The niche, style, language and length come from config ([content]), so changing
the niche is one config line.

A script is a dict:
    topic, hook, summary, target_viewer, title, caption, hashtags[], sources[],
    scenes[{narration, visual}]
The full transcript is the scenes' narration joined. The owner reads it aloud (law 14), so it is written to be
spoken: short sentences, no symbols or numbers that are hard to read.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from .config import ContentConfig
from .lessons import Lessons, safe_fixed, safe_record

log = logging.getLogger(__name__)

WORDS_PER_SECOND = 2.5          # natural reading pace of a narrator
TITLE_MAX = 90
HASHTAGS_MIN, HASHTAGS_MAX = 3, 6

SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["topic", "hook", "summary", "target_viewer", "title", "thumbnail_text", "caption", "hashtags", "scenes",
                 "sources"],
    "properties": {
        "topic": {"type": "string", "description": "the subject in a few words"},
        "hook": {"type": "string", "description": "the first spoken sentence, which makes people stay"},
        "summary": {"type": "string", "description": "1-2 sentences: what this video is about and its payoff"},
        "target_viewer": {"type": "string"},
        "title": {"type": "string", "description": "curiosity title, max 90 characters, no hashtags"},
        "thumbnail_text": {"type": "string", "description": "2-5 punchy words for the thumbnail, no emoji"},
        "caption": {"type": "string", "description": "1-3 sentence post caption / description, no hashtags"},
        "hashtags": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 6},
        "sources": {"type": "array", "items": {"type": "string"},
                    "description": "where the fact comes from: publication or institution names only, no URLs"},
        "scenes": {
            "type": "array", "minItems": 3, "maxItems": 10,
            "items": {"type": "object", "additionalProperties": False, "required": ["narration", "visual"],
                      "properties": {
                          "narration": {"type": "string", "description": "what is said during this scene"},
                          "visual": {"type": "string",
                                     "description": "image prompt for this scene: concrete subject, setting, light, "
                                                    "camera; no text, no letters, no logos"}}},
        },
    },
}


def system_prompt(cfg: ContentConfig) -> str:
    return (f"You are the head writer of a short-video channel. Niche: {cfg.niche}. Style: {cfg.style}. "
            f"Audience: {cfg.audience}. Language of the video: {cfg.language}. Videos are vertical, "
            f"{cfg.min_seconds}-{cfg.max_seconds} seconds, posted to YouTube Shorts and Instagram Reels. "
            "The channel owner reads your narration aloud himself, so write for the ear: short sentences, plain "
            "words, numbers written so they are easy to say, no symbols, no emojis, no stage directions. "
            "Facts must be true and checkable; never invent statistics or quotes. Answer only with the JSON object.")


def target_words(cfg: ContentConfig) -> tuple[int, int]:
    return int(cfg.min_seconds * WORDS_PER_SECOND), int(cfg.max_seconds * WORDS_PER_SECOND)


def _format_rules(cfg: ContentConfig) -> str:
    lo, hi = target_words(cfg)
    return (f"\nRules:\n- Total narration {lo}-{hi} words ({cfg.min_seconds}-{cfg.max_seconds} s spoken).\n"
            f"- Exactly {cfg.scenes} scenes; each scene's narration is 1-2 sentences and its visual matches what "
            "is said at that moment.\n"
            "- Scene 1 narration starts with the hook. The last scene lands the payoff or twist and invites a "
            "follow in a few natural words.\n"
            f"- Title: max {TITLE_MAX} characters, creates curiosity, no hashtags, may end with one emoji.\n"
            f"- {HASHTAGS_MIN}-{HASHTAGS_MAX} hashtags without the # sign, real words, specific to the topic.\n"
            "- Visual prompts: photographic, concrete, no text or letters in the image.\n")


def propose_prompt(cfg: ContentConfig, recent_topics: list[str], topic: str | None) -> str:
    avoid = "\n".join(f"- {t}" for t in recent_topics[:30]) or "- (none yet)"
    ask = (f"Write one video about this topic the owner asked for: {topic}." if topic else
           "Pick ONE fresh, genuinely surprising idea that fits the niche and write the video.")
    return (f"{ask}\nTopics already used (do not repeat or closely resemble them):\n{avoid}\n"
            "Use web search to confirm the key fact before you write it." + _format_rules(cfg))


def rewrite_prompt(cfg: ContentConfig, script: dict[str, Any], note: str) -> str:
    return (f"Rewrite this video script following the owner's note. Keep what the note does not ask to change.\n"
            f"Owner's note: {note}\n\nCurrent script:\n{transcript(script)}\n\nCurrent title: {script.get('title')}"
            + _format_rules(cfg))


def from_voice_prompt(cfg: ContentConfig, spoken: str, scenes: int) -> str:
    return (f"The channel owner recorded this narration himself. Plan the video around EXACTLY these words.\n"
            f"Spoken text:\n{spoken}\n\nRules:\n- Split the spoken text into {scenes} consecutive scenes; each scene's "
            "narration must be copied word for word from the spoken text, in order, together covering all of it.\n"
            "- The hook is the first sentence as spoken.\n- Write the title, summary, caption, hashtags and a visual "
            f"prompt per scene as usual.\n- Title: max {TITLE_MAX} characters, no hashtags. {HASHTAGS_MIN}-"
            f"{HASHTAGS_MAX} hashtags without #.\n")


def transcript(script: dict[str, Any]) -> str:
    return " ".join(" ".join(s["narration"].split()) for s in script.get("scenes", []))


def word_count(text: str) -> int:
    return len(re.findall(r"[\w']+", text))


def estimated_seconds(script: dict[str, Any]) -> float:
    return round(word_count(transcript(script)) / WORDS_PER_SECOND, 1)


def clean_hashtag(tag: str) -> str:
    return re.sub(r"[^\w]", "", tag.replace("#", "").title() if " " in tag else tag.replace("#", ""))


def normalize(script: dict[str, Any]) -> dict[str, Any]:
    out = dict(script)
    out["title"] = " ".join(str(out.get("title", "")).replace("#", "").split())[:TITLE_MAX]
    tags, seen = [], set()
    for t in out.get("hashtags", []):
        c = clean_hashtag(str(t))
        if c and c.lower() not in seen:
            seen.add(c.lower())
            tags.append(c)
    out["hashtags"] = tags[:HASHTAGS_MAX]
    out["scenes"] = [{"narration": " ".join(str(s.get("narration", "")).split()),
                      "visual": " ".join(str(s.get("visual", "")).split())} for s in out.get("scenes", [])]
    out["thumbnail_text"] = " ".join(re.sub(r"[^\w\s'?!-]", "", str(out.get("thumbnail_text") or out["title"])).split()[:6])
    out["caption"] = re.sub(r"#\w+", "", str(out.get("caption", ""))).strip()
    return out


def problems(cfg: ContentConfig, script: dict[str, Any], exact_words: bool = True) -> list[str]:
    """Checks a script must pass before the owner sees it."""
    out = []
    words = word_count(transcript(script))
    lo, hi = target_words(cfg)
    if exact_words and not (lo * 0.85 <= words <= hi * 1.1):
        out.append(f"narration has {words} words; it must be {lo}-{hi} words")
    if words / WORDS_PER_SECOND > cfg.hard_max_seconds:
        out.append(f"narration would run about {words / WORDS_PER_SECOND:.0f}s, over the {cfg.hard_max_seconds}s limit")
    if any(not s["narration"] or not s["visual"] for s in script["scenes"]):
        out.append("a scene has empty narration or visual")
    if not script["title"]:
        out.append("title is empty")
    if len(script["hashtags"]) < HASHTAGS_MIN:
        out.append(f"only {len(script['hashtags'])} usable hashtags; need {HASHTAGS_MIN}-{HASHTAGS_MAX}")
    if re.search(r"[#@*_\[\]{}<>]|\(|\)", transcript(script)):
        out.append("narration contains symbols that cannot be read aloud")
    return out


class Writer:
    """Claude calls for ideas and scripts, with a self-check and one corrective retry (lessons recorded)."""

    def __init__(self, cfg: ContentConfig, claude, lessons: Lessons | None = None):
        self.cfg = cfg
        self.claude = claude
        self.lessons = lessons

    def _run(self, task: str, prompt: str, tools: tuple[str, ...] = (), exact_words: bool = True,
             stage: str = "script") -> dict[str, Any]:
        script = normalize(self.claude.generate_json(task, prompt, SCRIPT_SCHEMA, system_prompt(self.cfg), tools=tools))
        found = problems(self.cfg, script, exact_words)
        if not found:
            return script
        ids = safe_record(self.lessons, stage, found)
        log.info("%s: draft failed its checks (%s); one corrective retry", task, "; ".join(found))
        fixed = normalize(self.claude.generate_json(
            f"{task}-fix", prompt + "\n\nYour previous draft had these problems; fix them:\n"
            + "\n".join(f"- {p}" for p in found) + f"\nPrevious draft narration:\n{transcript(script)}",
            SCRIPT_SCHEMA, system_prompt(self.cfg), tools=tools))
        again = problems(self.cfg, fixed, exact_words)
        if again:
            safe_record(self.lessons, stage, again)
            raise ValueError("script failed its checks twice: " + "; ".join(again))
        safe_fixed(self.lessons, ids, "a corrective redraft that named the exact problems")
        return fixed

    def propose(self, recent_topics: list[str], topic: str | None = None) -> dict[str, Any]:
        return self._run("propose-idea", propose_prompt(self.cfg, recent_topics, topic), tools=("WebSearch",),
                         stage="idea")

    def rewrite(self, script: dict[str, Any], note: str) -> dict[str, Any]:
        return self._run("rewrite-script", rewrite_prompt(self.cfg, script, note))

    def from_voice(self, spoken: str) -> dict[str, Any]:
        """Title, summary, hashtags and the visual plan for a narration the owner recorded on his own."""
        scenes = max(3, min(10, round(word_count(spoken) / 18) or 3))
        return self._run("plan-from-voice", from_voice_prompt(self.cfg, spoken, scenes), exact_words=False)
