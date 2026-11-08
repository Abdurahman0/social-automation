"""Real platform clients against fake HTTP: error classification, expired auth, token auto-refresh, Reel flow."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from socialauto.publishing.instagram import (GraphInstagramClient, InstagramAuthError, InstagramPublishLimit,
                                             InstagramRetryable, classify, connect, load_tokens, save_tokens)
from socialauto.publishing.youtube import (GoogleYouTubeClient, UploadRequest, YouTubeAuthError, body_for)

UTC = timezone.utc
NOW = datetime(2026, 11, 9, 6, tzinfo=UTC)


class Resp:
    def __init__(self, status, payload):
        self.status_code, self._p, self.content = status, payload, json.dumps(payload).encode()

    def json(self):
        return self._p


class FakeSession:
    def __init__(self, routes):
        self.routes = routes          # [(method, url-substring, Resp)]
        self.calls = []

    def request(self, method, url, params=None, data=None, timeout=None):
        self.calls.append((method, url, params or data))
        for m, frag, resp in self.routes:
            if m == method and frag in url:
                return resp
        return Resp(404, {"error": {"code": 100, "message": "unknown"}})

    def get(self, url, params=None, timeout=None):
        return self.request("GET", url, params)


def tokens(tmp_path, days_left=50):
    path = tmp_path / "instagram.json"
    save_tokens(path, {"user_token": "EAAuser", "user_token_expires_at": (NOW + timedelta(days=days_left)).isoformat(),
                       "page_id": "P1", "page_token": "EAApage", "ig_user_id": "IG1", "username": "facts"})
    return path


def test_token_file_is_private(tmp_path):
    path = tokens(tmp_path)
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_error_classification():
    assert isinstance(classify(400, {"error": {"code": 190, "error_subcode": 463}}), InstagramAuthError)
    assert isinstance(classify(400, {"error": {"code": 9, "error_subcode": 2207042}}), InstagramPublishLimit)
    assert isinstance(classify(400, {"error": {"code": 4}}), InstagramRetryable)
    assert isinstance(classify(400, {"error": {"code": 9007, "error_subcode": 2207027}}), InstagramRetryable)
    assert isinstance(classify(500, {}), InstagramRetryable)


def test_expired_token_raises_auth_error(tmp_path):
    s = FakeSession([("GET", "content_publishing_limit", Resp(400, {"error": {"code": 190, "message": "expired"}}))])
    ig = GraphInstagramClient(tokens(tmp_path), "v27.0", session=s, clock=lambda: NOW)
    with pytest.raises(InstagramAuthError):
        ig.publishing_quota()


def test_not_connected_is_auth_error(tmp_path):
    ig = GraphInstagramClient(tmp_path / "none.json", "v27.0")
    assert not ig.connected
    with pytest.raises(InstagramAuthError):
        ig.ig_user_id


def test_long_lived_token_auto_refresh(tmp_path):
    path = tokens(tmp_path, days_left=5)
    s = FakeSession([("GET", "oauth/access_token", Resp(200, {"access_token": "EAAnew", "expires_in": 5184000})),
                     ("GET", "me/accounts", Resp(200, {"data": [{"id": "P1", "access_token": "EAApage2"}]}))])
    ig = GraphInstagramClient(path, "v27.0", "app", "secret", session=s, clock=lambda: NOW)
    assert ig.refresh_if_needed() is True
    data = load_tokens(path)
    assert data["user_token"] == "EAAnew" and data["page_token"] == "EAApage2"
    assert datetime.fromisoformat(data["user_token_expires_at"]) > NOW + timedelta(days=59)
    assert ig.refresh_if_needed() is False                     # fresh now: no call
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_reel_publish_flow_calls_official_endpoints(tmp_path):
    s = FakeSession([("POST", "IG1/media_publish", Resp(200, {"id": "M1"})),
                     ("POST", "IG1/media", Resp(200, {"id": "C1"})),
                     ("GET", "C1", Resp(200, {"status_code": "FINISHED"})),
                     ("GET", "M1", Resp(200, {"permalink": "https://www.instagram.com/reel/abc/"})),
                     ("GET", "content_publishing_limit", Resp(200, {"data": [{"quota_usage": 3, "config": {"quota_total": 50}}]}))])
    ig = GraphInstagramClient(tokens(tmp_path), "v27.0", session=s, clock=lambda: NOW)
    assert ig.publishing_quota() == (3, 50)
    cid = ig.create_reel("https://x.trycloudflare.com/k/video.mp4", "https://x.trycloudflare.com/k/cover.jpg", "cap", True)
    assert cid == "C1" and ig.container_status(cid) == "FINISHED"
    assert ig.publish(cid) == "M1" and ig.permalink("M1").startswith("https://www.instagram.com/reel/")
    create = next(c for c in s.calls if c[1].endswith("IG1/media"))
    assert create[2]["media_type"] == "REELS" and create[2]["cover_url"].endswith("cover.jpg")
    assert create[2]["access_token"] == "EAApage"             # the page token is used
    assert all("graph.facebook.com/v27.0/" in c[1] for c in s.calls)


def test_connect_finds_linked_instagram(tmp_path):
    s = FakeSession([("GET", "oauth/access_token", Resp(200, {"access_token": "EAAlong", "expires_in": 5184000})),
                     ("GET", "me/accounts", Resp(200, {"data": [
                         {"id": "P0", "name": "No IG", "access_token": "x"},
                         {"id": "P1", "name": "Facts Page", "access_token": "EAApage",
                          "instagram_business_account": {"id": "IG1", "username": "facts"}}]}))])
    info = connect("short", "app", "secret", "v27.0", tmp_path / "ig.json", session=s)
    assert info["username"] == "facts" and load_tokens(tmp_path / "ig.json")["ig_user_id"] == "IG1"


def test_youtube_missing_token_is_auth_error(tmp_path):
    yt = GoogleYouTubeClient(tmp_path / "secret.json", tmp_path / "token.json")
    with pytest.raises(YouTubeAuthError):
        yt.credentials()


def test_youtube_upload_body_schedules_or_posts_now():
    req = UploadRequest(Path("v.mp4"), None, "T", "D", ["a"], NOW + timedelta(hours=8), "m1")
    body = body_for(req, NOW)
    assert body["status"]["privacyStatus"] == "private" and body["status"]["publishAt"] == "2026-11-09T14:00:00Z"
    assert "sam1" in body["snippet"]["tags"]
    now_body = body_for(UploadRequest(Path("v.mp4"), None, "T", "D", [], NOW + timedelta(minutes=5), "m1"), NOW)
    assert now_body["status"]["privacyStatus"] == "public" and "publishAt" not in now_body["status"]


def test_youtube_http_errors():
    from googleapiclient.errors import HttpError

    from socialauto.publishing.youtube import YouTubeQuotaError, YouTubeRetryable, classify_http_error

    class R(dict):
        def __init__(self, status):
            super().__init__()
            self.status, self.reason = status, ""

    def err(status, reason):
        return HttpError(R(status), json.dumps({"error": {"errors": [{"reason": reason}], "message": "m"}}).encode())
    assert isinstance(classify_http_error(err(401, "authError")), YouTubeAuthError)
    assert isinstance(classify_http_error(err(403, "quotaExceeded")), YouTubeQuotaError)
    assert isinstance(classify_http_error(err(503, "backendError")), YouTubeRetryable)
