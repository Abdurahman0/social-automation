"""Task 04: the owner's reel flow — research dedupe, 8-part validator, safe zones, _vN, date rename, Buffer drafts,
story step, git reels/, and the whole Telegram flow with fakes (no network, no Remotion in unit tests)."""

import asyncio
import json
import shutil
import subprocess
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import SAMPLE_VOICE, FakeTranscriber, run_all_jobs
from PIL import Image

from socialauto.app import build_app
from socialauto.config import ReelConfig
from socialauto.publishing.dryrun import DryRunLog
from socialauto.reel import layout, naming, research, script as rs
from socialauto.reel.broll import Candidate, Clip, acceptable, collect, license_ok
from socialauto.reel.buffer import DryRunBuffer, GraphBuffer, story_meta, youtube_meta
from socialauto.reel.publish import create_drafts, create_story_draft, live_link, publish_git
from socialauto.reel.render import ReelRender
from socialauto.reel.checklist import Report
from socialauto.store import (BUFFER_PENDING, COVER_WAITING, POSTED, SCRIPT_PENDING, STORY_PENDING, TOPIC_PENDING,
                              VIDEO_PENDING, VOICE_WAITING)
from socialauto.telegram_bot import TelegramBot

UTC = timezone.utc

UZ_PARTS = {
    "hook": "Toshkentda suvning 40 foizi quvurlarda yo'qoladi.",
    "lead": "Bu raqam Suv xo'jaligi vazirligi hisobotidan olingan va har yili takrorlanadi.",
    "body1": "Sabab eski quvurlar, ya'ni ellik yildan beri almashtirilmagan temir quvurlar, ular zanglab teshiladi.",
    "loop1": "Lekin eng qizig'i, yo'qotishni kim to'laydi?",
    "body2": "Yo'qolgan suvni ham nasos stansiyalari, ya'ni suvni haydaydigan katta mashinalar, elektr sarflab tortadi.",
    "loop2": "Xo'sh, buni qanday to'xtatish mumkin?",
    "body3": "Yangi aqlli hisoblagichlar, ya'ni sizib chiqishni darhol ko'rsatadigan qurilmalar, yo'qotishni ikki baravar kamaytiradi.",
    "cta": "Mahallangizda suv tez-tez o'chadimi? Izohda yozing va kuzatishda qoling.",
}


def uz_script(title="Suvning 40 foizi yo'qoladi", pad_words=0):
    parts = []
    for k in rs.PARTS:
        text = UZ_PARTS[k]
        if k == "body3" and pad_words:
            text += " " + " ".join(["suv"] * pad_words)
        parts.append({"part": k, "text": text, "broll": "water pipe leak", "info": {"value": "40%", "label": "suv yo'qoladi"} if k == "hook" else None})
    return {"title": title, "topic": "Suv yo'qotilishi", "key_fact": "40 foizi", "terms": ["eski quvurlar", "nasos stansiyalari", "aqlli hisoblagichlar"],
            "parts": parts, "hashtags": ["suv", "Toshkent", "oqovasuv"], "sources": [{"name": "Suv xo'jaligi vazirligi", "url": "https://water.gov.uz/"}]}


def topic(title, url="https://kun.uz/news/1"):
    return {"title": title, "angle": "a", "why_now": "b", "hook_idea": "40%", "facts": [{"claim": "c", "source": "Kun.uz", "url": url, "date": "2026-11-01"}]}


# --- research ---------------------------------------------------------------------------------------------------

def test_research_dedupe_against_last_30_posts():
    recent = [f"Mavzu {i} haqida" for i in range(40)]
    recent[3] = "Toshkentda suv yo'qotilishi quvurlarda"
    recent[35] = "Orol dengizi qurishi va chang bo'ronlari"      # older than the last 30: allowed again
    cands = [topic("Toshkentda suv yo'qotilishi: quvurlarda 40%"), topic("Orol dengizi qurishi: chang bo'ronlari suvsiz"),
             topic("Yangi oqova suv tozalash inshooti Samarqandda"), topic("Futbol chempionati natijalari"),
             topic("Ichimlik suvi tariflari oshdi", url="not-a-link")]
    out = research.dedupe(cands, recent, recent_limit=30)
    titles = [t["title"] for t in out]
    assert "Toshkentda suv yo'qotilishi: quvurlarda 40%" not in titles       # repeats a recent post
    assert "Orol dengizi qurishi: chang bo'ronlari suvsiz" in titles          # only in older posts
    assert "Futbol chempionati natijalari" not in titles                      # off-scope
    assert "Ichimlik suvi tariflari oshdi" not in titles                       # a fact without a checkable source
    assert "Yangi oqova suv tozalash inshooti Samarqandda" in titles


def test_research_file_round_trip(tmp_path):
    topics = [topic("Ichimlik suvi sifati"), topic("Oqova suvdan biogaz")]
    f = research.write_markdown(tmp_path / "2026-11-10-ichimlik-suvi-sifati.md", topics, "Raqamli hooklar yaxshi", {"views": 1200}, date(2026, 11, 8))
    parsed = research.parse_markdown(f.read_text())
    assert [t["title"] for t in parsed["topics"]] == ["Ichimlik suvi sifati", "Oqova suvdan biogaz"]
    assert parsed["topics"][0]["facts"][0]["source"] == "Kun.uz" and parsed["insight"] == "Raqamli hooklar yaxshi"
    assert "Ichimlik suvi sifati" in research.earlier_research_titles(tmp_path)


# --- 8-part script ------------------------------------------------------------------------------------------------

def test_script_validator_accepts_a_good_script():
    s = uz_script(pad_words=40)
    assert rs.problems(s) == [], rs.problems(s)


def test_script_validator_rules():
    good = uz_script(pad_words=40)
    wrong_order = dict(good, parts=good["parts"][1:] + good["parts"][:1])
    assert any("8 parts in this order" in p for p in rs.problems(wrong_order))
    assert any("spoken length" in p for p in rs.problems(uz_script(pad_words=0)))          # too short
    assert any("spoken length" in p for p in rs.problems(uz_script(pad_words=200)))        # too long
    late = json.loads(json.dumps(good))
    late["parts"][0]["text"] = "Bugun sizga juda muhim bir narsani aytib bermoqchiman, oxirigacha ko'ring."
    assert any("first 5 seconds" in p for p in rs.problems(late))
    no_yani = json.loads(json.dumps(good))
    no_yani["parts"][2]["text"] = "Sabab eski quvurlar, ular zanglab teshiladi va suv oqib ketadi har kuni."
    assert any("ya'ni" in p and "eski quvurlar" in p for p in rs.problems(no_yani))


def test_pasted_script_is_split_into_8_parts():
    labelled = "\n".join(f"{rs.PART_UZ[k]}: {UZ_PARTS[k]}" for k in rs.PARTS)
    assert rs.parse_pasted(labelled) == [UZ_PARTS[k] for k in rs.PARTS]
    blank = "\n\n".join(UZ_PARTS[k] for k in rs.PARTS)
    assert rs.parse_pasted(blank) == [UZ_PARTS[k] for k in rs.PARTS]
    assert rs.parse_pasted("just one paragraph") is None


# --- safe zones -----------------------------------------------------------------------------------------------------

def test_safe_zone_check():
    lay = layout.default_layout()
    assert layout.safe_zone_problems(lay) == []
    bad = dict(lay, subtitle=layout.Box(64, 1500, 856, 200))                 # into the bottom 20 %
    assert any("bottom 20%" in p for p in layout.safe_zone_problems(bad))
    wide = dict(lay, title=layout.Box(64, 150, 1000, 200))                   # under the right-side buttons
    assert any("right-side buttons" in p for p in layout.safe_zone_problems(wide))
    high = dict(lay, subtitle=layout.Box(64, 300, 856, 200))                 # not at eye level
    assert any("eye level" in p for p in layout.safe_zone_problems(high))
    assert layout.text_fit_problems("Juda uzun sarlavha " * 6, lay["title"], 64, 3)


# --- naming: _vN and date rename ---------------------------------------------------------------------------------

@pytest.fixture
def places(tmp_path):
    return naming.Places(tmp_path / "work", tmp_path / "exports", tmp_path / "work" / "research", tmp_path / "repo" / "reels")


def test_versions_never_overwrite(places):
    base = "2026-11-10-suv-yoqotilishi"
    n1, p1 = places.next_export(base)
    p1.write_bytes(b"v1")
    n2, p2 = places.next_export(base)
    p2.write_bytes(b"v2")
    assert (n1, n2) == (1, 2) and p1.name == f"{base}_v1.mp4" and p2.name == f"{base}_v2.mp4"
    p2.unlink()                                                              # even a deleted number is not reused
    n3, p3 = places.next_export(base)
    assert n3 == 3 and p1.read_bytes() == b"v1"


def test_date_rename_moves_everything(places, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    old, new = "2026-11-10-suv", "2026-11-12-suv"
    (places.work(old) / "broll").mkdir(parents=True)
    (places.work(old) / "script.md").write_text("x")
    places.exports.mkdir(parents=True)
    for n in (1, 2):
        (places.exports / f"{old}_v{n}.mp4").write_bytes(b"x")
    places.research.mkdir(parents=True, exist_ok=True)
    places.research_file(old).write_text("# r")
    places.reel_dir(old).mkdir(parents=True)
    (places.reel_dir(old) / f"{old}.mp4").write_bytes(b"x")
    (places.reel_dir(old) / f"{old}_cover.jpg").write_bytes(b"x")
    done = naming.rename_all(places, old, new, repo)
    assert places.work(new).exists() and not places.work(old).exists()
    assert [p.name for p in places.versions(new)] == [f"{new}_v1.mp4", f"{new}_v2.mp4"] and not places.versions(old)
    assert places.research_file(new).exists() and not places.research_file(old).exists()
    assert sorted(p.name for p in places.reel_dir(new).iterdir()) == [f"{new}.mp4", f"{new}_cover.jpg"]
    assert "work" in done and "research" in done and "reels" in done


def test_slugify_uzbek():
    assert naming.slugify("Toshkentda suv yo'qotilishi 40%") == "toshkentda-suv-yoqotilishi-40"
    assert naming.slugify("Ўзбекистонда сув танқислиги") == "ozbekistonda-suv-tanqisligi"


# --- B-roll ------------------------------------------------------------------------------------------------------------

def test_broll_licence_and_realness_filter():
    assert license_ok("CC BY-SA 4.0") and license_ok("CC0") and license_ok("Public domain")
    assert not license_ok("CC BY-NC 4.0") and not license_ok("CC BY-ND 2.0") and not license_ok("")
    ok = Candidate("video", "u1", "Wikimedia Commons", "Water pipe repair Tashkent", "A", "CC BY 4.0", "s", 1080, 1920, 12)
    cartoon = Candidate("video", "u2", "Wikimedia Commons", "Water cycle animation", "A", "CC BY 4.0", "s", 1080, 1920, 12)
    nc = Candidate("image", "u3", "Wikimedia Commons", "River", "A", "CC BY-NC 2.0", "s", 2000, 3000)
    assert acceptable(ok, set()) and not acceptable(cartoon, set()) and not acceptable(nc, set())


class FakeProvider:
    name = "Wikimedia Commons"

    def __init__(self, folder):
        self.folder = folder
        self.n = 0

    def search(self, query, kind, limit=8):
        if kind != "image":
            return []
        self.n += 1
        f = self.folder / f"img{self.n}.jpg"
        Image.new("RGB", (1080, 1920), (20 + self.n * 10, 80, 120)).save(f)
        return [Candidate("image", f.as_uri(), self.name, f"Water photo {self.n}", "Photographer", "CC BY 4.0",
                          f"https://commons.wikimedia.org/wiki/File:{self.n}.jpg", 1080, 1920)]


class FileSession:
    """requests-like session that serves file:// URLs (tests only)."""

    def get(self, url, stream=False, timeout=None, headers=None):
        class R:
            def __init__(self, data):
                self.data = data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def raise_for_status(self):
                pass

            def iter_content(self, n):
                yield self.data
        return R(Path(url[7:]).read_bytes())


def test_collect_records_source_and_licence(tmp_path):
    work = tmp_path / "w"
    clips = collect(uz_script()["parts"], work, [FakeProvider(tmp_path)], session=FileSession(), pause=0)
    assert len(clips) == 8 and all((work / c.file).exists() for c in clips)
    sources = json.loads((work / "broll" / "sources.json").read_text())
    assert sources[0]["license"] == "CC BY 4.0" and sources[0]["author"] == "Photographer"
    assert "| hook |" in (work / "SOURCES.md").read_text()


# --- Buffer -------------------------------------------------------------------------------------------------------------

class FakeHTTP:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append(json)
        body = self.responses.pop(0)

        class R:
            status_code = 200

            def json(self_inner):
                return body
        return R()


def test_buffer_draft_payloads_are_drafts_never_scheduled(tmp_path):
    http = FakeHTTP([
        {"data": {"account": {"organizations": [{"id": "org1", "name": "Me"}]}}},
        {"data": {"channels": [{"id": "c-ig", "service": "instagram", "name": "ig"}, {"id": "c-yt", "service": "youtube", "name": "yt"},
                               {"id": "c-li", "service": "linkedin", "name": "li"}, {"id": "c-x", "service": "twitter", "name": "x"}]}},
        {"data": {"createPost": {"post": {"id": "p1", "text": "t", "status": "draft"}}}},
        {"data": {"createPost": {"post": {"id": "p2", "text": "t", "status": "draft"}}}},
        {"data": {"createPost": {"post": {"id": "p3", "text": "t", "status": "draft"}}}},
    ])
    buf = GraphBuffer("key", session=http)
    caps = {"instagram": "IG text #suv", "youtube_title": "YT title", "youtube_description": "YT desc", "linkedin": "LI text",
            "story_text": "Yangi reel"}
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    drafts = create_drafts(buf, caps, video, public_files=None)
    assert drafts == {"instagram": "p1", "youtube": "p2", "linkedin": "p3"}
    inputs = [c["variables"]["input"] for c in http.calls[2:]]
    assert all(i["saveToDraft"] is True and i["mode"] == "addToQueue" and "dueAt" not in i for i in inputs)
    assert inputs[0]["metadata"] == {"instagram": {"type": "reel", "shouldShareToFeed": True}}
    assert inputs[1]["metadata"]["youtube"]["title"] == "YT title" and inputs[1]["metadata"]["youtube"]["categoryId"] == "27"
    assert inputs[0]["assets"][0]["video"]["url"]
    assert "createPost" in http.calls[2]["query"] and "MutationError" in http.calls[2]["query"]


def test_buffer_errors():
    from socialauto.reel.buffer import BufferAuthError, BufferError
    buf = GraphBuffer("key", session=FakeHTTP([{"data": None, "errors": [{"message": "no", "extensions": {"code": "UNAUTHORIZED"}}]}]))
    with pytest.raises(BufferAuthError):
        buf.org()
    buf = GraphBuffer("key", session=FakeHTTP([{"data": {"account": {"organizations": [{"id": "o"}]}}},
                                               {"data": {"channels": [{"id": "c", "service": "instagram"}]}},
                                               {"data": {"createPost": {"message": "Text is required"}}}]))
    with pytest.raises(BufferError, match="Text is required"):
        buf.create_draft(buf.channels()[0], "", None, None, {})


def test_story_step_draft_with_link_reminder(tmp_path):
    log = DryRunLog(tmp_path / "d.json")
    buf = DryRunBuffer(log)
    cover = tmp_path / "c.jpg"
    Image.new("RGB", (1080, 1920)).save(cover)
    drafts = {"instagram": buf.create_draft({"service": "instagram", "id": "x"}, "t", "v", None, {})}
    assert live_link(buf, drafts) is None                                    # not live yet
    buf.live.add(drafts["instagram"])
    link = live_link(buf, drafts)
    assert link.startswith("https://www.instagram.com/reel/")
    sid = create_story_draft(buf, cover, link, "Yangi reel!")
    entry = [e for e in log.read() if e["remote_id"] == sid][0]
    assert entry["metadata"]["instagram"]["type"] == "story" and entry["metadata"]["instagram"]["stickerFields"]["other"] == link
    assert story_meta(link, "x")["_scheduling"] == "notification" and youtube_meta("t" * 200)["youtube"]["title"] == "t" * 100


# --- git reels/ ---------------------------------------------------------------------------------------------------------

def test_publish_git_commits_only_reel_files(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@e"], ["config", "user.name", "T"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    (repo / "README.md").write_text("x")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], check=True)
    (repo / "unrelated.txt").write_text("work in progress")                  # must NOT be swept into the reel commit
    src = tmp_path / "v.mp4"
    src.write_bytes(b"video")
    cover = tmp_path / "c.jpg"
    cover.write_bytes(b"img")
    res = publish_git(repo, repo / "reels", "2026-11-10-suv", {"2026-11-10-suv.mp4": src, "2026-11-10-suv_cover.jpg": cover}, "Suv")
    assert res.committed and not res.pushed and "kutilmoqda" in res.note and res.lfs_files == []
    files = subprocess.run(["git", "-C", str(repo), "show", "--name-only", "--format=", "HEAD"], capture_output=True, text=True).stdout.split()
    assert sorted(files) == ["reels/2026-11-10-suv/2026-11-10-suv.mp4", "reels/2026-11-10-suv/2026-11-10-suv_cover.jpg"]
    assert "unrelated.txt" in subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True).stdout


# --- the whole flow through Telegram (fakes: Claude, STT, B-roll, renderer) ----------------------------------------------

class ReelClaude:
    def __init__(self):
        self.calls = []

    def generate_json(self, task, prompt, schema, system_prompt, tools=(), timeout=None):
        self.calls.append(task)
        if task.startswith("research"):
            return {"format_insight": "Raqam bilan boshlangan qisqa videolar ko'proq ko'riladi",
                    "topics": [topic("Toshkentda suv yo'qotilishi 40%"), topic("Oqova suvni qayta ishlash Samarqandda"),
                               topic("Orol dengizi va chang bo'ronlari"), topic("Ichimlik suvi tarifi")]}
        if task == "reel-fix-plan":
            return {"summary": "3-qism videosi almashadi", "title": None,
                    "parts": [{"part": "body1", "broll": "old rusty pipe", "info": None, "subtitle_fix": None}]}
        if task == "write-captions":
            return {"instagram": "IG #suv", "youtube_title": "Suv yo'qotilishi", "youtube_description": "YT", "linkedin": "LI",
                    "story_text": "Yangi reel!"}
        return uz_script(pad_words=40)


class FakeReelRenderer:
    """Stands in for Remotion in unit tests: writes a tiny file per version, frames and a passing checklist."""

    def __init__(self, places):
        self.places = places
        self.calls = []

    def render(self, *, base, script, clips, voice_wav, words, part_starts, lines, voice_seconds):
        self.calls.append({"clips": [c.file for c in clips], "starts": part_starts, "lines": len(lines)})
        n, path = self.places.next_export(base)
        path.write_bytes(b"\x00" * 100)
        fdir = self.places.work(base) / f"frames_v{n}"
        fdir.mkdir(parents=True, exist_ok=True)
        frames = []
        for k, p in enumerate(script["parts"]):
            f = fdir / f"{k + 1:02d}-{p['part']}.jpg"
            Image.new("RGB", (108, 192), (90, 120, 160)).save(f)
            frames.append((p["part"], part_starts[k], f))
        after = Report("after")
        after.add("Video uzunligi", True, "ok")
        return ReelRender(n, path, voice_seconds + 0.8, frames, [], after, {})


@pytest.fixture
def reel_app(settings, clock, tmp_path):
    root = settings.root
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    for args in (["config", "user.email", "t@e"], ["config", "user.name", "T"]):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    reel = ReelConfig(work_base=str(tmp_path / "mb" / "_work"), exports=str(tmp_path / "mb" / "exports"),
                      research_dir=str(tmp_path / "mb" / "_work" / "research"))
    s = replace(settings, flow="owner_reel", reel=reel)
    from socialauto.app import reel_places
    places = reel_places(s)
    text = rs.full_text(uz_script(pad_words=40))
    app = build_app(s, claude=ReelClaude(), transcriber=FakeTranscriber(text), clock=clock, sleep=lambda x: None,
                    broll_providers=[FakeProvider(tmp_path)], reel_renderer=FakeReelRenderer(places))
    import socialauto.reel.broll as bm
    bm_requests = bm.requests.Session
    bm.requests.Session = FileSession                                        # B-roll "downloads" from file:// in tests
    yield app
    bm.requests.Session = bm_requests


@pytest.fixture(scope="session")
def long_voice(tmp_path_factory):
    """~51 s of test voice (the short Kokoro fixture looped): long enough for a 45-60 s reel."""
    out = tmp_path_factory.mktemp("voice") / "sample_voice_long.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "4", "-i", str(SAMPLE_VOICE), "-c", "copy", str(out)],
                   check=True)
    return out


def press(bot, data):
    return asyncio.run(bot.handle_button(111, data))


def test_full_owner_flow(reel_app, tmp_path, clock, long_voice):
    app = reel_app
    bot = TelegramBot(app)
    wf = app.workflow
    vid = wf.request_new()
    assert run_all_jobs(app) == ["research"]
    assert app.store.video(vid)["status"] == TOPIC_PENDING
    reel = wf.reels.get(vid)
    assert Path(reel["research_file"]).exists() and len(reel["topics"]) == 4
    token = app.store.pending_approval(vid, "topic")["id"]
    from socialauto.telegram_bot import topic_keyboard, topic_message
    kb = topic_keyboard(reel["topics"], token)
    assert kb.inline_keyboard[-1][0].text == "🔎 Boshqa mavzular" and "Manbalar" in topic_message(reel["topics"], "", True)
    ok, msg = press(bot, f"t:1:{token}")                                     # pick topic 2
    assert ok and "Oqova suvni" in msg
    reel = wf.reels.get(vid)
    publish_day = wf.publish_date(app.store.video(vid)).isoformat()
    assert reel["base"] == f"{publish_day}-oqova-suvni-qayta-ishlash-samarqandda"
    assert Path(reel["research_file"]).name == f"{reel['base']}.md"            # research renamed to the chosen topic
    run_all_jobs(app)
    assert app.store.video(vid)["status"] == SCRIPT_PENDING
    token = app.store.pending_approval(vid, "script")["id"]
    assert press(bot, f"s:a:{token}")[0]
    assert app.store.video(vid)["status"] == VOICE_WAITING
    # the owner's voice
    voice_id = wf.save_raw_voice(long_voice, "voice", ".wav")
    assert wf.route_voice(voice_id)[0] == "assigned"
    run_all_jobs(app)
    v = app.store.video(vid)
    assert v["status"] == VIDEO_PENDING
    work = wf.places.work(reel["base"])
    assert (work / "SOURCES.md").exists() and (work / "script.md").exists()
    assert wf.reels.get(vid)["version"] == 1 and wf.places.versions(reel["base"])[0].name == f"{reel['base']}_v1.mp4"
    assert (Path(app.settings.root) / "docs" / "reel-mistakes-checklist.md").exists()
    # a fix note -> v2 (only the asked part gets new footage)
    token = app.store.pending_approval(vid, "video")["id"]
    assert press(bot, f"v:e:{token}")[0]
    reply = asyncio.run(bot.handle_text(111, "3-qismda boshqa video qo'y"))
    assert "keyingi versiya" in reply
    run_all_jobs(app)
    assert wf.reels.get(vid)["version"] == 2 and len(wf.places.versions(reel["base"])) == 2
    assert app.store.script(vid)["parts"][2]["broll"] == "old rusty pipe"
    # approve -> cover request (no bot thumbnails)
    token = app.store.pending_approval(vid, "video")["id"]
    ok, msg = press(bot, f"v:a:{token}")
    assert ok and "muqova" in msg.lower() and app.store.video(vid)["status"] == COVER_WAITING
    cover = tmp_path / "cover.png"
    Image.new("RGB", (1080, 1920), (200, 50, 50)).save(cover)

    async def dl(dest):
        shutil.copyfile(cover, dest)
    reply = asyncio.run(bot.handle_cover(dl))
    assert "Muqova qabul qilindi" in reply
    run_all_jobs(app)
    v = app.store.video(vid)
    assert v["status"] == BUFFER_PENDING
    reel = wf.reels.get(vid)
    assert set(reel["drafts"]) == {"instagram", "youtube", "linkedin"} and "kutilmoqda" in reel["git_note"]
    assert (Path(app.settings.root) / "reels" / reel["base"] / f"{reel['base']}_cover.jpg").exists()
    drafts = [e for e in DryRunLog(app.settings.dryrun_posts_path).read() if e.get("kind") == "draft"]
    assert len(drafts) == 3                                                   # dry-run: recorded, nothing sent
    # it goes live -> story step
    app.workflow.buffer.live.add(reel["drafts"]["instagram"])
    wf.tick()
    assert app.store.video(vid)["status"] == STORY_PENDING
    assert [i.kind for i in app.outbox.pending(100)].count("story_ready") == 1
    ok, msg = press(bot, f"st:{vid}")
    assert ok and app.store.video(vid)["status"] == POSTED
    assert not press(bot, f"st:{vid}")[0]


def test_too_short_voice_asks_the_owner_before_rendering(reel_app):
    app, wf = reel_app, reel_app.workflow
    vid = wf.request_new()
    run_all_jobs(app)
    wf.topic_decision(app.store.pending_approval(vid, "topic")["id"], 0)
    run_all_jobs(app)
    wf.script_decision(app.store.pending_approval(vid, "script")["id"], "approve")
    wf.route_voice(wf.save_raw_voice(SAMPLE_VOICE, "voice", ".wav"))           # ~10 s: far too short
    run_all_jobs(app)
    assert app.store.video(vid)["status"] == "voice_check"
    item = [i for i in app.outbox.pending(50) if i.kind == "voice_check"][-1]
    assert any(p.startswith("too_short") for p in item.payload["problems"])


def test_publish_date_change_renames_everything(reel_app, clock):
    app, wf = reel_app, reel_app.workflow
    vid = wf.request_new()
    run_all_jobs(app)
    token = app.store.pending_approval(vid, "topic")["id"]
    wf.topic_decision(token, 0)
    run_all_jobs(app)
    reel = wf.reels.get(vid)
    old = reel["base"]
    work = wf.places.work(old)
    work.mkdir(parents=True, exist_ok=True)
    (work / "note.txt").write_text("x")
    new_slot = datetime.fromisoformat(app.store.video(vid)["slot_at"]) + timedelta(days=3)
    wf.set_publish_date(vid, new_slot)
    new = wf.reels.get(vid)["base"]
    assert new != old and new[:10] == (datetime.fromisoformat(old[:10]) + timedelta(days=3)).date().isoformat()
    assert new[11:] == old[11:]
    assert (wf.places.work(new) / "note.txt").exists() and not wf.places.work(old).exists()
    assert Path(wf.reels.get(vid)["research_file"]).name == f"{new}.md"


def test_voice_note_fix_on_finished_reel(reel_app, tmp_path, long_voice):
    app, wf = reel_app, reel_app.workflow
    vid = wf.request_new()
    run_all_jobs(app)
    wf.topic_decision(app.store.pending_approval(vid, "topic")["id"], 0)
    run_all_jobs(app)
    wf.script_decision(app.store.pending_approval(vid, "script")["id"], "approve")
    wf.route_voice(wf.save_raw_voice(long_voice, "voice", ".wav"))
    run_all_jobs(app)
    assert app.store.video(vid)["status"] == VIDEO_PENDING
    bot = TelegramBot(app)

    async def dl(dest):
        shutil.copyfile(SAMPLE_VOICE, dest)
    reply, markup = asyncio.run(bot.handle_upload("voice", 1000, "audio/wav", "n.wav", dl))
    datas = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert datas[0].startswith("vf:")                                        # offered as a fix note first
    ok, msg = press(bot, datas[0])
    assert ok and "Izohingiz" in msg
    run_all_jobs(app)
    assert wf.reels.get(vid)["version"] == 2


def test_alignment_survives_mishearings_and_cyrillic():
    from socialauto.reel.align import align, uz_latin
    from socialauto.voice import Word
    assert uz_latin("Сув танқислиги ўсмоқда") == "Suv tanqisligi o'smoqda"
    spoken = "toshkent va sunning qirq foizi kumurlarida yo'lqoladi. sababi eski kumurlar, ya'ni u kuyovdan beri almashdi bilmagan temir kumurlar.".split()
    ws = [Word(w, i * 0.4, i * 0.4 + 0.35) for i, w in enumerate(spoken)]
    a = align(["Toshkentda suvning qirq foizi quvurlarda yo'qoladi.",
               "Sabab eski quvurlar, ya'ni ellik yildan beri almashtirilmagan temir quvurlar."], ws, 9)
    assert a.coverage >= 0.75 and a.part_starts[1] == pytest.approx(2.8, abs=0.05)
    assert [w.text for w in a.words][:3] == ["Toshkentda", "suvning", "qirq"]     # the approved spelling is shown
    cyr = [Word(w, i * 0.5, i * 0.5 + 0.4) for i, w in enumerate("Тошкентда сувнинг қирқ фоизи".split())]
    assert align(["Toshkentda suvning qirq foizi"], cyr, 2).coverage == 1.0
