"""The live analytics dashboard (FastAPI + a hand-built static frontend, no build step: light on memory).

Protected by the password in .env (DASHBOARD_PASSWORD). Sessions are HMAC-signed cookies (HttpOnly, SameSite=Strict)
with a server secret in data/web_secret (chmod 600). Failed logins are slowed down. The API returns only what the UI
shows: titles, numbers, times and opaque keys - never tokens, file paths or platform ids (law 6).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..analytics.collector import TASHKENT, UPDATED_KEY, Collector, make_collector, media_key
from ..analytics.metrics import Metrics
from ..config import Settings
from ..db import KV, Database, parse_iso
from ..store import ACTIVE, STATUS_UZ, Store
from ..publishing import slots

STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "sa_session"
SESSION_DAYS = 30
REFRESH_MIN_INTERVAL = timedelta(minutes=5)

PIPELINE_COLUMNS = [
    ("idea", "G'oya va ssenariy", ("drafting", "revising", "script_pending")),
    ("voice", "Ovoz kutilmoqda", ("voice_waiting", "voice_check", "voice_processing")),
    ("making", "Tayyorlanmoqda", ("rendering",)),
    ("approval", "Tasdiq kutilmoqda", ("video_pending",)),
    ("scheduled", "Rejalashtirilgan", ("scheduled",)),
    ("posted", "Joylangan", ("posted", "partial")),
]


def _secret(settings: Settings) -> bytes:
    path = settings.data_dir / "web_secret"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip().encode()


def make_token(secret: bytes, password: str, now: float | None = None) -> str:
    expires = int((now or time.time()) + SESSION_DAYS * 86400)
    pw = hashlib.sha256(password.encode()).hexdigest()[:16]      # changing the password logs everyone out
    sig = hmac.new(secret, f"{expires}.{pw}".encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{sig}"


def check_token(secret: bytes, password: str, token: str | None, now: float | None = None) -> bool:
    if not token or "." not in token or not password:
        return False
    expires, sig = token.split(".", 1)
    if not expires.isdigit() or int(expires) < (now or time.time()):
        return False
    pw = hashlib.sha256(password.encode()).hexdigest()[:16]
    good = hmac.new(secret, f"{expires}.{pw}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, sig)


def create_app(settings: Settings, db: Database | None = None, collector: Collector | None = None,
               clock=None, claude_dir: Path | None = None, repo_dir: Path | None = None) -> FastAPI:
    db = db or Database(settings.db_path)
    db.migrate()
    kv, store = KV(db), Store(db)
    clock = clock or (lambda: datetime.now(TASHKENT))
    collector = collector or make_collector(settings, db, kv, clock)
    secret = _secret(settings)
    fails: dict[str, list[float]] = {}
    refresh_lock = threading.Lock()
    app = FastAPI(title="Social Automation", docs_url=None, redoc_url=None, openapi_url=None)

    def today() -> date:
        return clock().astimezone(TASHKENT).date()

    def authed(request: Request) -> None:
        if not check_token(secret, settings.dashboard_password, request.cookies.get(COOKIE)):
            raise HTTPException(status_code=401, detail="login")

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse({"ok": False, "reason": exc.detail if isinstance(exc.detail, str) else "error"},
                            status_code=exc.status_code)

    # --- session ------------------------------------------------------------------------------------------
    @app.get("/api/session")
    def session(request: Request) -> dict:
        return {"authenticated": check_token(secret, settings.dashboard_password, request.cookies.get(COOKIE)),
                "configured": bool(settings.dashboard_password)}

    @app.post("/api/login")
    def login(request: Request, response: Response, body: dict = Body(...)) -> dict:
        ip = request.client.host if request.client else "?"
        recent = [t for t in fails.get(ip, []) if t > time.time() - 600]
        if len(recent) >= 8:
            raise HTTPException(status_code=429, detail="too_many")
        password = str(body.get("password", ""))
        if not settings.dashboard_password or not hmac.compare_digest(password.encode(),
                                                                      settings.dashboard_password.encode()):
            fails[ip] = recent + [time.time()]
            time.sleep(min(2.0, 0.25 * len(fails[ip])))
            raise HTTPException(status_code=401, detail="wrong_password")
        fails.pop(ip, None)
        response.set_cookie(COOKIE, make_token(secret, settings.dashboard_password), max_age=SESSION_DAYS * 86400,
                            httponly=True, samesite="strict", secure=settings.web.public_url.startswith("https"))
        return {"ok": True}

    @app.post("/api/logout")
    def logout(response: Response) -> dict:
        response.delete_cookie(COOKIE)
        return {"ok": True}

    # --- data ---------------------------------------------------------------------------------------------
    def status_block() -> dict:
        now = clock()
        out = {}
        for p, connected in collector.connected().items():
            upd = kv.get(UPDATED_KEY.format(p))
            out[p] = {"connected": connected,
                      "updated_minutes": int((now - parse_iso(upd)).total_seconds() // 60) if upd else None,
                      "problem": {"auth": "auth"}.get(kv.get(f"analytics:{p}:error") or "", None)
                      if kv.get(f"analytics:{p}:error") else None}
        return {"platforms": out, "dry_run": settings.dry_run, "refresh_minutes": settings.analytics.refresh_minutes}

    @app.get("/api/status")
    def status(request: Request) -> dict:
        authed(request)
        return status_block()

    @app.get("/api/overview")
    def overview(request: Request, days: int = 30) -> dict:
        authed(request)
        days = max(1, min(365, days))
        return {**Metrics(db, today()).overview(days), "status": status_block()}

    @app.get("/api/series")
    def series(request: Request, metric: str = "views", start: str | None = None, end: str | None = None) -> dict:
        authed(request)
        if metric not in ("views", "followers", "engagement", "reach"):
            raise HTTPException(status_code=400, detail="metric")
        try:
            e = date.fromisoformat(end) if end else today()
            s = date.fromisoformat(start) if start else e - timedelta(days=29)
        except ValueError:
            raise HTTPException(status_code=400, detail="date") from None
        if s > e or (e - s).days > 400:
            raise HTTPException(status_code=400, detail="range")
        return Metrics(db, today()).series(metric, s, e)

    def public_video(row: dict) -> dict:
        row = {k: v for k, v in row.items() if k != "video_id"}
        row["thumb"] = f"/media/thumb/{row['thumb']}" if row.get("thumb") else None
        return row

    @app.get("/api/videos")
    def videos(request: Request) -> dict:
        authed(request)
        return {"videos": [public_video(r) for r in Metrics(db, today()).videos()]}

    @app.get("/api/videos/{key}")
    def video(request: Request, key: str) -> dict:
        authed(request)
        row = Metrics(db, today()).video(key)
        if not row:
            raise HTTPException(status_code=404, detail="not_found")
        return public_video(row)

    @app.get("/api/insights")
    def insights(request: Request, days: int = 30) -> dict:
        authed(request)
        m = Metrics(db, today())
        return {"best_times": m.best_times(), "top": [public_video(r) for r in m.top_videos(5)],
                "comparison": m.comparison(max(1, min(365, days)))}

    def reel_key(video_id: int) -> str:
        return media_key("reel", str(video_id))

    def reel_video(key: str) -> dict | None:
        for v in store.videos(limit=500):
            if reel_key(v["id"]) == key:
                return v
        return None

    @app.get("/api/pipeline")
    def pipeline(request: Request) -> dict:
        authed(request)
        if settings.flow == "owner_reel":
            return reel_pipeline()
        cols = []
        rows = store.videos(limit=300)
        for key, label, statuses in PIPELINE_COLUMNS:
            items = []
            for v in rows:
                if v["status"] not in statuses:
                    continue
                if key == "posted" and len(items) >= 12:
                    continue
                render = store.render(v["render_id"]) if v["render_id"] else None
                posts = store.posts_for(v["id"])
                items.append({
                    "title": v["title"] or "Yangi g'oya",
                    "status": STATUS_UZ.get(v["status"], ""),
                    "slot": slots.describe(settings.schedule, parse_iso(v["slot_at"])) if v["slot_at"] else None,
                    "thumb": f"/media/render/{media_key('render', str(render['id']))}" if render and render.get("thumb_youtube") else None,
                    "origin_voice": v["origin"] == "voice",
                    "posts": [{"platform": p["platform"], "state": p["status"], "dry_run": bool(p["dry_run"]),
                               "link": p["permalink"] if not p["dry_run"] else None} for p in posts],
                })
            cols.append({"key": key, "label": label, "items": items})
        return {"columns": cols, "dry_run": settings.dry_run}

    def reel_pipeline() -> dict:
        from ..reel.flow import STAGES, STATUS_STAGE, Reels
        reels = Reels(db)
        rows = store.videos(limit=300)
        cols = []
        for key, label in STAGES:
            items = []
            for v in rows:
                stage = STATUS_STAGE.get(v["status"])
                if not stage or stage[0] != key:
                    continue
                if v["status"] == "posted" and len([i for i in items if i["done"]]) >= 8:
                    continue
                r = reels.get(v["id"]) or {}
                items.append({"key": reel_key(v["id"]), "title": v["title"] or "Yangi tadqiqot",
                              "status": STATUS_UZ.get(v["status"], ""), "who": stage[1], "done": v["status"] == "posted",
                              "version": r.get("version") or 0,
                              "date": r.get("base", "")[:10] or None,
                              "slot": slots.describe(settings.schedule, parse_iso(v["slot_at"])) if v["slot_at"] else None,
                              "origin_voice": v["origin"] == "voice"})
            cols.append({"key": key, "label": label, "items": items})
        return {"flow": "owner_reel", "columns": cols, "dry_run": settings.dry_run}

    @app.get("/api/reels/{key}")
    def reel_detail(request: Request, key: str) -> dict:
        authed(request)
        from ..app import reel_places
        from ..reel import broll as broll_mod, research as research_mod, script as script_mod
        from ..reel.flow import STAGES, STATUS_STAGE, Reels
        v = reel_video(key)
        if not v:
            raise HTTPException(status_code=404, detail="not_found")
        r = Reels(db).get(v["id"]) or {}
        places = reel_places(settings)
        base = r.get("base", "")
        work = places.work(base) if base else None
        research = None
        if r.get("research_file") and Path(r["research_file"]).exists():
            research = research_mod.parse_markdown(Path(r["research_file"]).read_text(encoding="utf-8"))
            for tp in research["topics"]:
                for f in tp["facts"]:
                    f["url"] = f["url"] if f["url"].startswith("http") else None
        script = store.script(v["id"]) or {}
        parts = [{"label": script_mod.PART_UZ.get(p["part"], p["part"]), "text": p["text"], "info": p.get("info")}
                 for p in script.get("parts", [])] if "parts" in script else []
        sources = [{"part": script_mod.PART_UZ.get(c.part, c.part), "kind": "video" if c.kind == "video" else "rasm",
                    "provider": c.provider, "author": c.author, "license": c.license,
                    "link": c.source_url if c.source_url.startswith("http") else None, "title": c.title}
                   for c in (broll_mod.load_sources(work) if work else [])]
        versions = []
        for path in places.versions(base) if base else []:
            n = int(path.stem.rsplit("_v", 1)[1])
            versions.append({"n": n, "size_mb": round(path.stat().st_size / 1e6, 1)})
        frames = []
        n = r.get("version") or 0
        if work and n and (work / f"frames_v{n}").is_dir():
            for i, f in enumerate(sorted((work / f"frames_v{n}").glob("*.jpg"))):
                frames.append({"label": script_mod.PART_UZ.get(f.stem.split("-", 1)[1], f.stem), "src": f"/media/reelframe/{key}/{n}/{i}"})
        stage = STATUS_STAGE.get(v["status"], ("", ""))
        names = {"instagram": "Instagram", "youtube": "YouTube", "linkedin": "LinkedIn"}
        return {
            "title": v["title"] or "Yangi tadqiqot", "status": STATUS_UZ.get(v["status"], ""), "who": stage[1],
            "stage": dict(STAGES).get(stage[0], ""), "stage_key": stage[0], "name": base,
            "slot": slots.describe(settings.schedule, parse_iso(v["slot_at"])) if v["slot_at"] else None,
            "version": n, "versions": versions, "research": research, "topic_index": r.get("topic_index"),
            "script": {"title": script.get("title"), "key_fact": script.get("key_fact"), "parts": parts},
            "sources": sources, "checklist": r.get("checklist") or {}, "frames": frames,
            "drafts": [names.get(k, k) for k in (r.get("drafts") or {})], "git": r.get("git_note"),
            "live": r.get("live_link"), "story": bool(r.get("story_draft")), "fixes": r.get("fix_notes") or [],
            "dry_run": settings.dry_run,
        }

    @app.get("/media/reelframe/{key}/{version}/{index}")
    def reel_frame(request: Request, key: str, version: int, index: int):
        authed(request)
        from ..app import reel_places
        from ..reel.flow import Reels
        v = reel_video(key)
        r = Reels(db).get(v["id"]) if v else None
        if not r:
            raise HTTPException(status_code=404, detail="not_found")
        folder = reel_places(settings).work(r["base"]) / f"frames_v{int(version)}"
        files = sorted(folder.glob("*.jpg")) if folder.is_dir() else []
        if not 0 <= index < len(files):
            raise HTTPException(status_code=404, detail="not_found")
        return FileResponse(files[index], media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})

    @app.post("/api/refresh")
    def refresh(request: Request) -> dict:
        authed(request)
        last = kv.get("analytics:manual_refresh")
        now = clock()
        if last and now - parse_iso(last) < REFRESH_MIN_INTERVAL:
            return {"ok": True, "skipped": True}
        if not refresh_lock.acquire(blocking=False):
            return {"ok": True, "skipped": True}
        try:
            kv.set("analytics:manual_refresh", now.isoformat())
            collector.refresh()
        finally:
            refresh_lock.release()
        return {"ok": True, "skipped": False}

    # --- skills and repo (read-only views of this computer) -----------------------------------------------
    @app.get("/api/skills")
    def skills(request: Request) -> dict:
        authed(request)
        from .skills import cached_scan
        return cached_scan(claude_dir or settings.claude.config_dir, repo_dir or settings.root)

    @app.get("/api/repo")
    def repo(request: Request) -> dict:
        authed(request)
        from .repo import status as repo_status
        return repo_status(repo_dir or settings.root)

    # --- media --------------------------------------------------------------------------------------------
    @app.get("/media/thumb/{key}")
    def thumb(request: Request, key: str):
        authed(request)
        path = Metrics(db).thumb_path(key)
        if not path or not Path(path).exists():
            raise HTTPException(status_code=404, detail="not_found")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/media/render/{key}")
    def render_thumb(request: Request, key: str):
        authed(request)
        for r in db.query("SELECT id, thumb_youtube FROM renders WHERE thumb_youtube IS NOT NULL ORDER BY id DESC LIMIT 500"):
            if media_key("render", str(r["id"])) == key and Path(r["thumb_youtube"]).exists():
                return FileResponse(r["thumb_youtube"], media_type="image/jpeg",
                                    headers={"Cache-Control": "private, max-age=3600"})
        raise HTTPException(status_code=404, detail="not_found")

    # --- frontend -----------------------------------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.state.collector = collector
    return app


def serve(settings: Settings) -> None:
    import uvicorn
    uvicorn.run(create_app(settings), host=settings.web.host, port=settings.web.port, log_level="warning",
                proxy_headers=False)


__all__ = ["create_app", "serve", "make_token", "check_token", "Any"]
