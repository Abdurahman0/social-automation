"""YouTube Data API v3 + YouTube Analytics API v2 (official google-api-python-client), and a dry-run stand-in.
Copied from ytauto and extended.

Uploads: private with `publishAt` = the slot when the slot is in the future (YouTube itself makes the video public
then); public at once for "Post now". Every upload carries a hidden marker tag; before any upload the channel's recent
uploads are searched for that marker, so a crash or network failure never creates a duplicate. The custom thumbnail
is set once processing has finished. A later check verifies the video really went public.

Quota (2026 docs): videos.insert has its own bucket (100 calls/day); thumbnails.set ~50 units, list calls 1 unit
from the shared 10,000/day. Analytics reports use the separate YouTube Analytics quota.
"""

from __future__ import annotations

import json
import logging
import secrets
import socket
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from .dryrun import DryRunLog

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]
MARKER_PREFIX = "sa"
CHUNK = 8 * 1024 * 1024
PUBLIC_NOW_WINDOW = timedelta(minutes=15)    # a slot this close (or past) is posted public at once


class YouTubeError(RuntimeError):
    """Permanent problem (bad request, video rejected): needs a human."""


class YouTubeRetryable(YouTubeError):
    """Temporary problem (network, 5xx, 429): retry with backoff."""


class YouTubeQuotaError(YouTubeError):
    """Daily quota or upload limit reached: wait until the quota resets (midnight Pacific)."""


class YouTubeAuthError(YouTubeError):
    """Token missing, expired or revoked: run `python -m socialauto youtube-auth` again."""


class WrongChannel(YouTubeError):
    """The token belongs to another channel than youtube.expected_channel_id."""


@dataclass(frozen=True)
class UploadRequest:
    video_path: Path
    thumbnail_path: Path | None
    title: str
    description: str
    tags: list[str]
    publish_at: datetime | None       # None or near/past = public now
    marker: str
    category_id: str = "27"


@dataclass(frozen=True)
class RemoteStatus:
    video_id: str
    privacy: str                       # private | unlisted | public
    publish_at: datetime | None
    upload_status: str                 # uploaded | processed | failed | rejected | deleted
    processing: str = ""               # processing | succeeded | failed | terminated
    failure: str | None = None
    exists: bool = True


def marker_tag(marker: str) -> str:
    return f"{MARKER_PREFIX}{marker}"


def rfc3339(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def schedules(req: UploadRequest, now: datetime) -> bool:
    return req.publish_at is not None and req.publish_at - now > PUBLIC_NOW_WINDOW


def body_for(req: UploadRequest, now: datetime) -> dict[str, Any]:
    status: dict[str, Any] = {"selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}
    if schedules(req, now):
        status.update(privacyStatus="private", publishAt=rfc3339(req.publish_at))   # publishAt needs private
    else:
        status["privacyStatus"] = "public"
    return {"snippet": {"title": req.title[:100], "description": req.description[:5000],
                        "tags": [*req.tags, marker_tag(req.marker)], "categoryId": req.category_id},
            "status": status}


def watch_url(video_id: str) -> str:
    return f"https://youtube.com/shorts/{video_id}"


class YouTubeClient(Protocol):
    dry_run: bool

    def upload(self, req: UploadRequest, progress: Callable[[float], None]) -> str: ...
    def set_thumbnail(self, video_id: str, path: Path) -> None: ...
    def status(self, video_id: str) -> RemoteStatus: ...
    def find_by_marker(self, marker: str) -> str | None: ...


def classify_http_error(exc: Exception) -> YouTubeError:
    from googleapiclient.errors import HttpError

    if not isinstance(exc, HttpError):
        return YouTubeRetryable(f"{type(exc).__name__}: {exc}")
    status = exc.resp.status
    try:
        err = json.loads(exc.content.decode())["error"]
        reason = (err.get("errors") or [{}])[0].get("reason", "")
        message = err.get("message", "")
    except Exception:          # noqa: BLE001
        reason, message = "", str(exc)[:300]
    text = f"HTTP {status} {reason}: {message}".strip()
    if status == 401:
        return YouTubeAuthError(text)
    if reason in ("quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded", "rateLimitExceeded"):
        return YouTubeQuotaError(text)
    if status in (429, 500, 502, 503, 504):
        return YouTubeRetryable(text)
    return YouTubeError(text)


def save_token(path: Path, token_json: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    tmp.write_text(token_json)
    tmp.chmod(0o600)
    tmp.replace(path)


def authorize(client_secret: Path, token_file: Path) -> None:
    """Interactive browser consent (run once, locally). Stores only the token file, chmod 600."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not client_secret.exists():
        raise YouTubeAuthError(f"OAuth client file not found: {client_secret}")
    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True, prompt="consent",
                                  authorization_prompt_message="Open this URL in your browser: {url}")
    save_token(token_file, creds.to_json())


class GoogleYouTubeClient:
    dry_run = False

    def __init__(self, client_secret: Path, token_file: Path, expected_channel_id: str = "",
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.client_secret = client_secret
        self.token_file = token_file
        self.expected_channel_id = expected_channel_id
        self.clock = clock
        self._service = None
        self._analytics = None
        self._uploads_playlist: str | None = None
        self._verified = False

    @property
    def connected(self) -> bool:
        return self.token_file.exists()

    def credentials(self):
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        if not self.token_file.exists():
            raise YouTubeAuthError("YouTube is not connected yet: run `python -m socialauto youtube-auth`.")
        creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)
        if not creds.valid:
            if not creds.refresh_token:
                raise YouTubeAuthError("YouTube token has no refresh token: run `python -m socialauto youtube-auth`.")
            try:
                creds.refresh(Request())
            except RefreshError as exc:
                raise YouTubeAuthError("YouTube token expired or was revoked: run "
                                       "`python -m socialauto youtube-auth`.") from exc
            except Exception as exc:   # noqa: BLE001
                raise YouTubeRetryable(f"token refresh failed: {type(exc).__name__}") from exc
            save_token(self.token_file, creds.to_json())
        return creds

    def service(self):
        if self._service is None:
            from googleapiclient.discovery import build
            self._service = build("youtube", "v3", credentials=self.credentials(), cache_discovery=False)
        return self._service

    def analytics_service(self):
        if self._analytics is None:
            from googleapiclient.discovery import build
            self._analytics = build("youtubeAnalytics", "v2", credentials=self.credentials(), cache_discovery=False)
        return self._analytics

    def _execute(self, request):
        try:
            return request.execute(num_retries=2)
        except (OSError, socket.timeout) as exc:
            raise YouTubeRetryable(f"network: {type(exc).__name__}") from exc
        except Exception as exc:   # noqa: BLE001
            raise classify_http_error(exc) from exc

    # --- channel ------------------------------------------------------------------------------------------
    def channel(self) -> dict[str, Any]:
        resp = self._execute(self.service().channels().list(part="snippet,contentDetails,statistics", mine=True))
        items = resp.get("items") or []
        if not items:
            raise YouTubeError("the authorized Google account has no YouTube channel")
        return items[0]

    def verify_channel(self) -> None:
        if self._verified or not self.expected_channel_id:
            return
        channel = self.channel()
        if channel["id"] != self.expected_channel_id:
            raise WrongChannel(f"the YouTube token belongs to {channel['snippet']['title']}, not the configured "
                               "channel; nothing is uploaded. Run youtube-auth again with the right channel.")
        self._verified = True

    # --- posting ------------------------------------------------------------------------------------------
    def upload(self, req: UploadRequest, progress: Callable[[float], None]) -> str:
        from googleapiclient.http import MediaFileUpload

        self.verify_channel()
        media = MediaFileUpload(str(req.video_path), mimetype="video/mp4", chunksize=CHUNK, resumable=True)
        request = self.service().videos().insert(part="snippet,status", body=body_for(req, self.clock()),
                                                 media_body=media)
        response = None
        try:
            while response is None:
                status, response = request.next_chunk(num_retries=3)
                if status:
                    progress(status.progress())
        except (OSError, socket.timeout) as exc:
            raise YouTubeRetryable(f"upload interrupted: {type(exc).__name__}") from exc
        except YouTubeError:
            raise
        except Exception as exc:   # noqa: BLE001
            raise classify_http_error(exc) from exc
        progress(1.0)
        if "id" not in response:
            raise YouTubeError(f"upload response has no video id: {str(response)[:200]}")
        return response["id"]

    def set_thumbnail(self, video_id: str, path: Path) -> None:
        from googleapiclient.http import MediaFileUpload
        self._execute(self.service().thumbnails().set(
            videoId=video_id, media_body=MediaFileUpload(str(path), mimetype="image/jpeg")))

    def status(self, video_id: str) -> RemoteStatus:
        resp = self._execute(self.service().videos().list(part="status,processingDetails", id=video_id))
        items = resp.get("items") or []
        if not items:
            return RemoteStatus(video_id, "", None, "deleted", failure="video not found on the channel", exists=False)
        st = items[0]["status"]
        proc = (items[0].get("processingDetails") or {}).get("processingStatus", "")
        return RemoteStatus(video_id, st.get("privacyStatus", ""), _parse_time(st.get("publishAt")),
                            st.get("uploadStatus", ""), proc, st.get("failureReason") or st.get("rejectionReason"))

    def recent_upload_ids(self, limit: int = 50) -> list[str]:
        if not self._uploads_playlist:
            self._uploads_playlist = self.channel()["contentDetails"]["relatedPlaylists"]["uploads"]
        items = self._execute(self.service().playlistItems().list(
            part="contentDetails", playlistId=self._uploads_playlist, maxResults=min(50, limit))).get("items", [])
        return [i["contentDetails"]["videoId"] for i in items]

    def videos(self, ids: list[str], parts: str = "snippet,statistics,contentDetails,status") -> list[dict[str, Any]]:
        out = []
        for i in range(0, len(ids), 50):
            out += self._execute(self.service().videos().list(part=parts, id=",".join(ids[i:i + 50]))).get("items", [])
        return out

    def find_by_marker(self, marker: str) -> str | None:
        tag = marker_tag(marker)
        ids = self.recent_upload_ids()
        for item in self.videos(ids, "snippet") if ids else []:
            if tag in (item.get("snippet", {}).get("tags") or []):
                return item["id"]
        return None

    # --- analytics ----------------------------------------------------------------------------------------
    def report(self, **params: Any) -> dict[str, Any]:
        return self._execute(self.analytics_service().reports().query(ids="channel==MINE", **params))


class DryRunYouTubeClient:
    """No network (law 4). Uploads are written to data/dryrun_posts.json; duplicate checks use the same file."""
    dry_run = True

    def __init__(self, log_file: DryRunLog, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.log = log_file
        self.clock = clock
        self.fail_next: list[Exception] = []        # tests push errors here

    def _maybe_fail(self) -> None:
        if self.fail_next:
            raise self.fail_next.pop(0)

    def upload(self, req: UploadRequest, progress: Callable[[float], None]) -> str:
        self._maybe_fail()
        if not req.video_path.exists():
            raise YouTubeError(f"video file missing: {req.video_path}")
        video_id = "dryrun-yt-" + secrets.token_hex(4)
        body = body_for(req, self.clock())
        self.log.append({"platform": "youtube", "remote_id": video_id, "marker": req.marker, "title": req.title,
                         "description": req.description, "tags": req.tags, "video": str(req.video_path),
                         "thumbnail": str(req.thumbnail_path or ""), "privacy": body["status"]["privacyStatus"],
                         "publish_at": body["status"].get("publishAt")})
        progress(1.0)
        return video_id

    def set_thumbnail(self, video_id: str, path: Path) -> None:
        self._maybe_fail()

    def status(self, video_id: str) -> RemoteStatus:
        self._maybe_fail()
        entry = next((e for e in self.log.read() if e.get("remote_id") == video_id), None)
        if not entry:
            return RemoteStatus(video_id, "", None, "deleted", failure="not found", exists=False)
        publish_at = _parse_time(entry.get("publish_at"))
        public = entry.get("privacy") == "public" or (publish_at is not None and self.clock() >= publish_at)
        return RemoteStatus(video_id, "public" if public else "private", None if public else publish_at,
                            "processed", "succeeded")

    def find_by_marker(self, marker: str) -> str | None:
        self._maybe_fail()
        entry = self.log.find("youtube", marker)
        return entry["remote_id"] if entry else None
