"""Instagram Graph API (Instagram API with Facebook Login), official endpoints only, and a dry-run stand-in.

No unofficial/private APIs and no password logins (account-ban risk). Requirements: an Instagram Business or Creator
account linked to a Facebook Page, a Meta app, and a token with instagram_basic, instagram_content_publish,
instagram_manage_insights, pages_show_list, pages_read_engagement.

Tokens (secrets/instagram.json, chmod 600, written by `python -m socialauto instagram-connect`):
- a long-lived user token (~60 days), refreshed automatically by exchanging it again while it is still valid
  (when less than 10 days are left);
- the Page token derived from it (no fixed expiry), used for the calls.

Reels publishing (2026 docs, Graph API v27.0): POST /{ig-user-id}/media (media_type=REELS, video_url, caption,
cover_url, share_to_feed) -> poll GET /{container}?fields=status_code until FINISHED -> POST /{ig-user-id}/media_publish
(creation_id) -> GET /{media}?fields=permalink. The video_url must be public: see tunnel.py.
Publishing limit: GET /{ig-user-id}/content_publishing_limit (quota_usage / config.quota_total per 24 h).
"""

from __future__ import annotations

import json
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

import requests

from .dryrun import DryRunLog

log = logging.getLogger(__name__)

GRAPH = "https://graph.facebook.com/{version}/"
REFRESH_BEFORE = timedelta(days=10)
PERMISSIONS = ("instagram_basic", "instagram_content_publish", "instagram_manage_insights", "pages_show_list",
               "pages_read_engagement")
MEDIA_FIELDS = "id,caption,media_type,media_product_type,permalink,thumbnail_url,media_url,timestamp,like_count,comments_count"
REEL_METRICS = ("views", "reach", "likes", "comments", "shares", "saved", "total_interactions",
                "ig_reels_avg_watch_time", "ig_reels_video_view_total_time")
ACCOUNT_DAY_METRICS = ("reach", "views", "accounts_engaged", "total_interactions", "likes", "comments", "shares",
                       "saves")


class InstagramError(RuntimeError):
    """Permanent problem (bad request, unsupported video): needs a human."""


class InstagramRetryable(InstagramError):
    """Temporary (network, 5xx, rate limit, media not ready)."""

    def __init__(self, message: str, wait_seconds: int = 120):
        super().__init__(message)
        self.wait_seconds = wait_seconds


class InstagramAuthError(InstagramError):
    """Token missing, expired or revoked: run `python -m socialauto instagram-connect` again."""


class InstagramPublishLimit(InstagramError):
    """The 24-hour publishing limit is used up; `reopens_at` says when a post is possible again."""

    def __init__(self, message: str, reopens_at: datetime | None = None):
        super().__init__(message)
        self.reopens_at = reopens_at


def classify(status: int, payload: dict[str, Any]) -> InstagramError:
    err = (payload or {}).get("error") or {}
    code, sub = err.get("code"), err.get("error_subcode")
    msg = f"HTTP {status} code {code}/{sub}: {err.get('message', '')}"[:400]
    if code in (190, 102) or (isinstance(code, int) and (code == 10 or 200 <= code <= 299)):
        return InstagramAuthError(msg)
    if sub == 2207042 or (code == 9 and sub in (None, 2207042)):
        return InstagramPublishLimit(msg)
    if code in (4, 17, 32, 613, 80002):
        return InstagramRetryable(msg, 900)
    if sub == 2207027 or code == 9007:
        return InstagramRetryable(msg, 60)
    if status >= 500 or code in (1, 2):
        return InstagramRetryable(msg, 120)
    return InstagramError(msg)


class InstagramClient(Protocol):
    dry_run: bool

    def publishing_quota(self) -> tuple[int, int]: ...
    def create_reel(self, video_url: str, cover_url: str | None, caption: str, share_to_feed: bool) -> str: ...
    def container_status(self, container_id: str) -> str: ...
    def publish(self, container_id: str) -> str: ...
    def permalink(self, media_id: str) -> str: ...
    def find_by_caption(self, caption: str, since: datetime) -> str | None: ...


# --- token file ---------------------------------------------------------------------------------------------------

def load_tokens(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return None


def save_tokens(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    tmp.write_text(json.dumps(data, indent=1))
    tmp.chmod(0o600)
    tmp.replace(path)


class GraphInstagramClient:
    dry_run = False

    def __init__(self, token_file: Path, version: str, app_id: str = "", app_secret: str = "",
                 session: requests.Session | None = None, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 sleep: Callable[[float], None] = time.sleep):
        self.token_file = token_file
        self.base = GRAPH.format(version=version)
        self.app_id = app_id
        self.app_secret = app_secret
        self.session = session or requests.Session()
        self.clock = clock
        self.sleep = sleep

    # --- plumbing -----------------------------------------------------------------------------------------
    def tokens(self) -> dict[str, Any]:
        data = load_tokens(self.token_file)
        if not data or not data.get("ig_user_id") or not (data.get("page_token") or data.get("user_token")):
            raise InstagramAuthError("Instagram is not connected yet: run `python -m socialauto instagram-connect`.")
        return data

    @property
    def connected(self) -> bool:
        try:
            self.tokens()
            return True
        except InstagramAuthError:
            return False

    @property
    def ig_user_id(self) -> str:
        return self.tokens()["ig_user_id"]

    def _request(self, method: str, path: str, params: dict[str, Any] | None = None, token: str | None = None) -> dict:
        params = dict(params or {})
        if token is None:
            t = self.tokens()
            token = t.get("page_token") or t["user_token"]
        params["access_token"] = token
        url = path if path.startswith("http") else self.base + path.lstrip("/")
        try:
            resp = self.session.request(method, url, params=params if method == "GET" else None,
                                        data=params if method != "GET" else None, timeout=60)
        except requests.RequestException as exc:
            raise InstagramRetryable(f"network: {type(exc).__name__}") from exc
        try:
            payload = resp.json()
        except ValueError:
            payload = {}
        if resp.status_code >= 400 or (isinstance(payload, dict) and "error" in payload):
            raise classify(resp.status_code, payload if isinstance(payload, dict) else {})
        return payload

    def get(self, path: str, **params: Any) -> dict:
        return self._request("GET", path, params)

    def post(self, path: str, **params: Any) -> dict:
        return self._request("POST", path, params)

    # --- tokens -------------------------------------------------------------------------------------------
    def refresh_if_needed(self) -> bool:
        """Exchange the long-lived user token for a fresh one when it has < 10 days left. True if refreshed."""
        data = self.tokens()
        expires = data.get("user_token_expires_at")
        if not expires or not data.get("user_token") or not (self.app_id and self.app_secret):
            return False
        if datetime.fromisoformat(expires) - self.clock() > REFRESH_BEFORE:
            return False
        fresh = self._request("GET", "oauth/access_token", {
            "grant_type": "fb_exchange_token", "client_id": self.app_id, "client_secret": self.app_secret,
            "fb_exchange_token": data["user_token"]}, token="")
        data["user_token"] = fresh["access_token"]
        data["user_token_expires_at"] = (self.clock() + timedelta(seconds=int(fresh.get("expires_in") or 5184000))
                                         ).isoformat(timespec="seconds")
        pages = self._request("GET", "me/accounts", {"fields": "id,name,access_token"}, token=data["user_token"])
        for page in pages.get("data", []):
            if page["id"] == data.get("page_id") and page.get("access_token"):
                data["page_token"] = page["access_token"]
        save_tokens(self.token_file, data)
        log.info("Instagram long-lived token refreshed")
        return True

    # --- publishing ---------------------------------------------------------------------------------------
    def publishing_quota(self) -> tuple[int, int]:
        data = self.get(f"{self.ig_user_id}/content_publishing_limit", fields="quota_usage,config")
        item = (data.get("data") or [{}])[0]
        return int(item.get("quota_usage") or 0), int((item.get("config") or {}).get("quota_total") or 50)

    def create_reel(self, video_url: str, cover_url: str | None, caption: str, share_to_feed: bool) -> str:
        params = {"media_type": "REELS", "video_url": video_url, "caption": caption,
                  "share_to_feed": "true" if share_to_feed else "false"}
        if cover_url:
            params["cover_url"] = cover_url
        return self.post(f"{self.ig_user_id}/media", **params)["id"]

    def container_status(self, container_id: str) -> str:
        data = self.get(container_id, fields="status_code,status")
        return str(data.get("status_code") or "IN_PROGRESS")

    def publish(self, container_id: str) -> str:
        return self.post(f"{self.ig_user_id}/media_publish", creation_id=container_id)["id"]

    def permalink(self, media_id: str) -> str:
        return self.get(media_id, fields="permalink").get("permalink", "")

    def recent_media(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.get(f"{self.ig_user_id}/media", fields=MEDIA_FIELDS, limit=limit).get("data", [])

    def find_by_caption(self, caption: str, since: datetime) -> str | None:
        """A post with exactly this caption made after `since` (the duplicate guard after a crash)."""
        want = " ".join(caption.split())
        for m in self.recent_media(25):
            ts = m.get("timestamp")
            when = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z") if ts else None
            if when and when >= since - timedelta(minutes=5) and " ".join((m.get("caption") or "").split()) == want:
                return m["id"]
        return None

    # --- analytics ----------------------------------------------------------------------------------------
    def account(self) -> dict[str, Any]:
        return self.get(self.ig_user_id, fields="username,name,followers_count,follows_count,media_count,"
                                                "profile_picture_url")

    def account_insights(self, since: datetime, until: datetime) -> dict[str, float]:
        """Totals per metric for [since, until) (metric_type=total_value, period=day)."""
        data = self.get(f"{self.ig_user_id}/insights", metric=",".join(ACCOUNT_DAY_METRICS), period="day",
                        metric_type="total_value", since=int(since.timestamp()), until=int(until.timestamp()))
        out = {}
        for item in data.get("data", []):
            value = (item.get("total_value") or {}).get("value")
            if value is not None:
                out[item["name"]] = float(value)
        return out

    def media_insights(self, media_id: str) -> dict[str, float]:
        try:
            data = self.get(f"{media_id}/insights", metric=",".join(REEL_METRICS))
        except InstagramError as exc:
            if isinstance(exc, (InstagramAuthError, InstagramRetryable)):
                raise
            data = self.get(f"{media_id}/insights", metric="reach,likes,comments,shares,saved")  # non-Reel media
        out = {}
        for item in data.get("data", []):
            values = item.get("values") or [{}]
            v = values[0].get("value") if values else None
            if v is None:
                v = (item.get("total_value") or {}).get("value")
            if isinstance(v, (int, float)):
                out[item["name"]] = float(v)
        return out


def connect(short_token: str, app_id: str, app_secret: str, version: str, token_file: Path,
            session: requests.Session | None = None, choose: Callable[[list[dict]], dict] | None = None) -> dict[str, Any]:
    """Exchange a short-lived user token (Graph API Explorer) for a long-lived one, find the Page with a linked
    Instagram Business/Creator account and save everything to the token file (chmod 600)."""
    s = session or requests.Session()
    base = GRAPH.format(version=version)

    def call(path: str, **params: Any) -> dict:
        resp = s.get(base + path, params=params, timeout=60)
        payload = resp.json() if resp.content else {}
        if resp.status_code >= 400 or "error" in payload:
            raise classify(resp.status_code, payload)
        return payload

    long = call("oauth/access_token", grant_type="fb_exchange_token", client_id=app_id, client_secret=app_secret,
                fb_exchange_token=short_token)
    user_token = long["access_token"]
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(long.get("expires_in") or 5184000))
    pages = call("me/accounts", fields="id,name,access_token,instagram_business_account{id,username}",
                 access_token=user_token).get("data", [])
    linked = [p for p in pages if p.get("instagram_business_account")]
    if not linked:
        raise InstagramError("none of your Facebook Pages has an Instagram Business/Creator account linked")
    page = choose(linked) if choose and len(linked) > 1 else linked[0]
    data = {"user_token": user_token, "user_token_expires_at": expires_at.isoformat(timespec="seconds"),
            "page_id": page["id"], "page_name": page.get("name", ""), "page_token": page.get("access_token", ""),
            "ig_user_id": page["instagram_business_account"]["id"],
            "username": page["instagram_business_account"].get("username", ""),
            "connected_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    save_tokens(token_file, data)
    return {"username": data["username"], "page_name": data["page_name"], "expires_at": data["user_token_expires_at"]}


class DryRunInstagramClient:
    """No network (law 4): a Reel "post" is written to data/dryrun_posts.json."""
    dry_run = True

    def __init__(self, log_file: DryRunLog, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.log = log_file
        self.clock = clock
        self.fail_next: list[Exception] = []
        self.containers: dict[str, dict[str, Any]] = {}
        self.quota_used = 0
        self.quota_total = 50

    def _maybe_fail(self) -> None:
        if self.fail_next:
            raise self.fail_next.pop(0)

    def publishing_quota(self) -> tuple[int, int]:
        self._maybe_fail()
        return self.quota_used, self.quota_total

    def create_reel(self, video_url: str, cover_url: str | None, caption: str, share_to_feed: bool) -> str:
        self._maybe_fail()
        cid = "dryrun-container-" + secrets.token_hex(4)
        self.containers[cid] = {"video_url": video_url, "cover_url": cover_url, "caption": caption,
                                "share_to_feed": share_to_feed, "status": "FINISHED"}
        return cid

    def container_status(self, container_id: str) -> str:
        self._maybe_fail()
        c = self.containers.get(container_id)
        return c["status"] if c else "FINISHED"     # after a restart the in-memory container is gone: treat as ready

    def publish(self, container_id: str) -> str:
        self._maybe_fail()
        c = self.containers.get(container_id, {})
        if c.get("status") == "PUBLISHED":
            raise InstagramError("container already published")
        media_id = "dryrun-ig-" + secrets.token_hex(4)
        self.log.append({"platform": "instagram", "remote_id": media_id, "container": container_id,
                         "caption": c.get("caption", ""), "video": c.get("video_url", ""),
                         "cover": c.get("cover_url", ""), "share_to_feed": c.get("share_to_feed", True),
                         "marker": c.get("marker", "")})
        if c:
            c["status"] = "PUBLISHED"
        self.quota_used += 1
        return media_id

    def permalink(self, media_id: str) -> str:
        self._maybe_fail()
        return ""

    def find_by_caption(self, caption: str, since: datetime) -> str | None:
        self._maybe_fail()
        want = " ".join(caption.split())
        for e in self.log.read():
            if e.get("platform") == "instagram" and " ".join(e.get("caption", "").split()) == want:
                return e["remote_id"]
        return None
