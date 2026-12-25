"""The small routes and helpers main.py still had uncovered.

Everything here is a TestClient call or a direct coroutine: no subprocess, no
network. The only heavy machinery is Pillow in one resize test.
"""

import asyncio
import io
import json
import os
import tempfile

import config
import eventlog
import main
import metrics
import middleware
import pytest
import routes_library
import routes_media
import state
from fastapi.testclient import TestClient
from starlette.requests import Request


@pytest.fixture
def client():
    return TestClient(main.app)


# ── log ────────────────────────────────────────────────────────────────────

class _Unprintable:
    def __str__(self):
        raise TypeError("cannot stringify")


def test_log_falls_back_when_a_field_cannot_be_serialised(capsys):
    eventlog.log("test.fallback", bad=_Unprintable())
    record = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert record["event"] == "test.fallback"
    assert record["note"] == "unserialisable fields dropped"


# ── healthz failure branches ──────────────────────────────────────────────

def test_healthz_reports_a_cache_fallback_and_missing_tools(client, monkeypatch):
    monkeypatch.setattr(config, "CACHE_FELL_BACK", True)
    monkeypatch.setattr(main.shutil, "which", lambda name: None)
    r = client.get("/healthz")
    assert r.status_code == 503
    body = r.json()
    assert body["ok"] is False
    assert any("cache fell back" in p for p in body["problems"])
    assert "ffmpeg not on PATH" in body["problems"]
    assert "ffprobe not on PATH" in body["problems"]


def test_healthz_is_ok_when_nothing_is_wrong(client, monkeypatch):
    monkeypatch.setattr(config, "CACHE_FELL_BACK", False)
    monkeypatch.setattr(main.shutil, "which", lambda name: f"/usr/bin/{name}")
    r = client.get("/healthz")
    assert r.status_code in (200, 503)      # /media may not exist on a dev box
    assert r.json()["version"] == config.APP_VERSION


# ── sessions and library item ─────────────────────────────────────────────

def test_sessions_wraps_plex_and_reports_a_plex_failure(client, monkeypatch):
    async def ok():
        return [{"media_id": 1, "title": "Film"}]

    monkeypatch.setattr(main.plex, "get_sessions", ok)
    monkeypatch.setattr(routes_library, "sessions_cache", {"items": None, "ts": 0.0})
    assert client.get("/api/sessions").json() == {
        "sessions": [{"media_id": 1, "title": "Film"}]}

    async def boom():
        raise RuntimeError("plex down")

    monkeypatch.setattr(main.plex, "get_sessions", boom)
    monkeypatch.setattr(routes_library, "sessions_cache", {"items": None, "ts": 0.0})
    r = client.get("/api/sessions")
    assert r.status_code == 502 and "plex down" in r.json()["detail"]


def test_sessions_are_cached_within_the_ttl(client, monkeypatch):
    calls = []

    async def fake():
        calls.append(1)
        return [{"media_id": len(calls)}]

    monkeypatch.setattr(main.plex, "get_sessions", fake)
    monkeypatch.setattr(routes_library, "sessions_cache", {"items": None, "ts": 0.0})
    monkeypatch.setattr(config, "SESSIONS_TTL", 15.0)
    assert client.get("/api/sessions").json()["sessions"] == [{"media_id": 1}]
    assert client.get("/api/sessions").json()["sessions"] == [{"media_id": 1}]
    assert len(calls) == 1
    routes_library.sessions_cache["ts"] -= 16          # aged past the TTL
    assert client.get("/api/sessions").json()["sessions"] == [{"media_id": 2}]
    assert len(calls) == 2


def test_sessions_cache_is_off_at_ttl_zero(client, monkeypatch):
    calls = []

    async def fake():
        calls.append(1)
        return [{"media_id": 1}]

    monkeypatch.setattr(main.plex, "get_sessions", fake)
    monkeypatch.setattr(routes_library, "sessions_cache", {"items": None, "ts": 0.0})
    monkeypatch.setattr(config, "SESSIONS_TTL", 0.0)
    client.get("/api/sessions")
    client.get("/api/sessions")
    assert len(calls) == 2


def test_library_item_maps_unknown_to_404_and_plex_failure_to_502(client, monkeypatch):
    async def missing(media_id):
        raise ValueError(f"Media ID {media_id} not found")

    monkeypatch.setattr(state, "metadata", missing)
    assert client.get("/api/library/9").status_code == 404

    async def boom(media_id):
        raise RuntimeError("plex down")

    monkeypatch.setattr(state, "metadata", boom)
    r = client.get("/api/library/9")
    assert r.status_code == 502 and "plex down" in r.json()["detail"]

    async def ok(media_id):
        return {"media_id": media_id, "title": "Film"}

    monkeypatch.setattr(state, "metadata", ok)
    assert client.get("/api/library/9").json()["title"] == "Film"


# ── the metadata TTL cache ────────────────────────────────────────────────

def test_metadata_is_cached_within_its_ttl(monkeypatch):
    calls = []

    async def fake(media_id):
        calls.append(media_id)
        return {"media_id": media_id, "title": "Film"}

    monkeypatch.setattr(main.plex, "get_metadata", fake)
    monkeypatch.setattr(state, "meta_cache", {})
    assert asyncio.run(state.metadata(5)) == asyncio.run(state.metadata(5))
    assert calls == [5]


def test_metadata_cache_is_bounded(monkeypatch):
    async def fake(media_id):
        return {"media_id": media_id}

    monkeypatch.setattr(main.plex, "get_metadata", fake)
    cache = {i: (0.0, {"media_id": i}) for i in range(4096)}
    monkeypatch.setattr(state, "meta_cache", cache)
    asyncio.run(state.metadata(9999))
    assert len(cache) < 4096 and 9999 in cache


def test_a_sidecar_subtitle_is_found_inside_the_ttl(monkeypatch):
    """Bazarr writes the .srt after the item was cached; the next read sees it."""
    calls = []

    async def fake(media_id):
        calls.append(media_id)
        return {"media_id": media_id, "title": "Film",
                "file_path": "/media/Film.mkv", "subtitle_path": None}

    monkeypatch.setattr(main.plex, "get_metadata", fake)
    monkeypatch.setattr(state, "meta_cache", {})
    monkeypatch.setattr(main.plex, "_find_subtitle_path", lambda _fp: None)
    assert asyncio.run(state.metadata(5))["subtitle_path"] is None
    ts_before = state.meta_cache[5][0]

    monkeypatch.setattr(main.plex, "_find_subtitle_path",
                        lambda _fp: "/media/Film.en.srt")
    meta = asyncio.run(state.metadata(5))

    assert meta["subtitle_path"] == "/media/Film.en.srt"
    assert calls == [5]                                  # no extra Plex fetch
    assert state.meta_cache[5][1]["subtitle_path"] == "/media/Film.en.srt"
    assert state.meta_cache[5][0] == ts_before           # the TTL is not extended


# ── clips: list, download, delete ─────────────────────────────────────────

def test_clips_list_newest_first_and_skips_dotfiles_and_empty_files(client, monkeypatch, tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    (clips / "old.mp4").write_bytes(b"x" * 3)
    (clips / "new.gif").write_bytes(b"x" * 5)
    (clips / "empty.mp4").write_bytes(b"")
    (clips / ".seg1.mp4").write_bytes(b"x" * 100)
    os.utime(clips / "old.mp4", (1, 1))
    os.utime(clips / "new.gif", (2, 2))
    monkeypatch.setattr(config, "CLIPS_DIR", clips)

    out = client.get("/api/clips").json()["clips"]
    assert [c["filename"] for c in out] == ["new.gif", "old.mp4"]
    assert out[0]["size"] == 5


def test_download_serves_a_clip_and_rejects_bad_names(client, monkeypatch, tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    (clips / "clip.mp4").write_bytes(b"video-bytes")
    monkeypatch.setattr(config, "CLIPS_DIR", clips)

    ok = client.get("/api/download/clip.mp4")
    assert ok.status_code == 200 and ok.content == b"video-bytes"
    assert "video/mp4" in ok.headers["content-type"]
    assert client.get("/api/download/missing.mp4").status_code == 404
    assert client.get("/api/download/notes.txt").status_code == 400


def test_delete_removes_a_clip_and_rejects_bad_names(client, monkeypatch, tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    (clips / "clip.mp4").write_bytes(b"x")
    monkeypatch.setattr(config, "CLIPS_DIR", clips)

    assert client.delete("/api/clips/clip.mp4").json() == {"deleted": "clip.mp4"}
    assert not (clips / "clip.mp4").exists()
    assert client.delete("/api/clips/clip.mp4").status_code == 404
    assert client.delete("/api/clips/notes.txt").status_code == 400


# ── the body-limit middleware ─────────────────────────────────────────────

class _App:
    def __init__(self, reads=0):
        self.scopes = []
        self.received = []
        self._reads = reads

    async def __call__(self, scope, receive, send):
        self.scopes.append(scope)
        for _ in range(self._reads):
            self.received.append(await receive())


def _drive(middleware, scope, messages):
    sent = []

    async def receive():
        return messages.pop(0)

    async def send(message):
        sent.append(message)

    asyncio.run(middleware(scope, receive, send))
    return sent


def _scope(method="POST", path="/api/clip", headers=()):
    return {"type": "http", "method": method, "path": path,
            "headers": list(headers), "query_string": b"", "scheme": "http"}


def test_body_limit_rejects_a_declared_oversize_body():
    app = _App()
    mw = middleware.BodyLimitMiddleware(app, max_bytes=10, paths=("/api/clip",))
    sent = _drive(mw, _scope(headers=[(b"content-length", b"100")]), [])
    assert sent[0]["status"] == 413
    assert app.scopes == []


def test_body_limit_enforces_a_streamed_chunked_body():
    app = _App()
    mw = middleware.BodyLimitMiddleware(app, max_bytes=10, paths=("/api/clip",))
    sent = _drive(mw, _scope(),
                  [{"type": "http.request", "body": b"12345678901", "more_body": True}])
    assert sent[0]["status"] == 413
    assert app.scopes == []


def test_body_limit_passes_through_other_methods_paths_and_scopes():
    app = _App()
    mw = middleware.BodyLimitMiddleware(app, max_bytes=10, paths=("/api/clip",))
    _drive(mw, _scope(method="GET"), [])
    _drive(mw, _scope(path="/api/library"), [])
    _drive(mw, {"type": "lifespan"}, [])
    assert len(app.scopes) == 3


def test_body_limit_replays_the_body_and_then_defers_to_receive():
    app = _App(reads=2)
    mw = middleware.BodyLimitMiddleware(app, max_bytes=100, paths=("/api/clip",))
    _drive(mw, _scope(),
           [{"type": "http.request", "body": b"abc", "more_body": False},
            {"type": "http.request", "body": b"later", "more_body": False}])
    assert app.received[0]["body"] == b"abc"
    assert app.received[1]["body"] == b"later"


# ── the request timer ─────────────────────────────────────────────────────

def test_the_request_timer_logs_and_reraises_a_failed_route(capsys):
    request = Request({"type": "http", "method": "GET", "path": "/api/library",
                       "headers": [], "query_string": b"", "scheme": "http",
                       "server": ("test", 80), "root_path": ""})

    async def boom(_request):
        raise RuntimeError("route exploded")

    with pytest.raises(RuntimeError):
        asyncio.run(middleware.time_requests(request, boom))
    events = [json.loads(line)["event"]
              for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert "request.failed" in events


# ── small helpers ─────────────────────────────────────────────────────────

def test_clips_dir_bytes_refreshes_once_a_minute(monkeypatch, tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    (clips / "a.mp4").write_bytes(b"x" * 7)
    monkeypatch.setattr(config, "CLIPS_DIR", clips)
    monkeypatch.setattr(metrics, "clips_bytes_cache", {"value": 0, "ts": 0.0})
    assert metrics.clips_dir_bytes() == 7
    assert metrics.clips_bytes_cache["value"] == 7


def test_resize_image_downscales_and_never_raises():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (400, 200), (10, 20, 30)).save(buf, "JPEG")
    out = asyncio.run(routes_library.resize_image(buf.getvalue(), 100))
    with Image.open(io.BytesIO(out)) as im:
        assert (im.width, im.height) == (100, 50)
    assert asyncio.run(routes_library.resize_image(b"not an image", 100)) == b"not an image"


def test_resolve_static_dir_prefers_env_then_backend_static_then_frontend(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "env",
                        lambda key, default=None: str(tmp_path) if key == "STATIC_DIR" else default)
    assert config.resolve_static_dir() == tmp_path

    monkeypatch.setattr(config, "env", lambda key, default=None: default)
    fake_backend = tmp_path / "backend"
    fake_backend.mkdir()
    (tmp_path / "frontend").mkdir()
    monkeypatch.setattr(config, "__file__", str(fake_backend / "config.py"))
    assert config.resolve_static_dir() == tmp_path / "frontend"
    (fake_backend / "static").mkdir()
    (fake_backend / "static" / "index.html").write_text("x")
    assert config.resolve_static_dir() == fake_backend / "static"


def test_pick_cache_root_falls_back_to_temp_when_preferred_is_unusable(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE_FELL_BACK", False)
    monkeypatch.setattr(config, "env", lambda key, default=None: default)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    blocker = tmp_path / "blocked"
    blocker.write_text("a file, not a directory")

    root = config.pick_cache_root(blocker)
    assert root == tmp_path / "scenester-cache"
    assert config.CACHE_FELL_BACK is True
    assert (root / "frames").is_dir()


def test_root_pwa_files_are_served_at_the_app_root(client):
    assert client.get("/sw.js").status_code == 200
    assert client.get("/manifest.json").status_code == 200


# ── media stream, subtitle lines, subtitle VTT ────────────────────────────

SRT = ("1\n00:00:01,000 --> 00:00:03,500\nHello there.\n\n"
       "2\n00:00:04,000 --> 00:00:06,000\nGeneral Kenobi.\n")


def _meta(monkeypatch, **fields):
    async def fake(media_id):
        return {"media_id": media_id, **fields}

    monkeypatch.setattr(state, "metadata", fake)


def test_media_stream_serves_the_file_with_range_support(client, monkeypatch, tmp_path):
    film = tmp_path / "Film.mkv"
    film.write_bytes(b"media")
    _meta(monkeypatch, file_path=str(film))
    r = client.get("/api/media/1/stream")
    assert r.status_code == 200 and r.content == b"media"
    assert r.headers["accept-ranges"] == "bytes"
    assert r.headers["cache-control"] == "private, max-age=3600"
    assert "video" in r.headers["content-type"]


def test_media_stream_404s_when_the_file_is_missing(client, monkeypatch, tmp_path):
    _meta(monkeypatch, file_path=str(tmp_path / "gone.mkv"))
    assert client.get("/api/media/1/stream").status_code == 404


def test_media_routes_map_metadata_errors(client, monkeypatch):
    async def missing(media_id):
        raise ValueError("Media ID 1 not found")

    monkeypatch.setattr(state, "metadata", missing)
    assert client.get("/api/media/1/stream").status_code == 404
    assert client.get("/api/subtitle/lines/1").status_code == 404
    assert client.get("/api/subtitle/1").status_code == 404

    async def boom(media_id):
        raise RuntimeError("plex down")

    monkeypatch.setattr(state, "metadata", boom)
    assert client.get("/api/media/1/stream").status_code == 502


def test_subtitle_lines_returns_parsed_cues(client, monkeypatch, tmp_path):
    srt = tmp_path / "Film.en.srt"
    srt.write_text(SRT, encoding="utf-8")
    _meta(monkeypatch, subtitle_path=str(srt))
    lines = client.get("/api/subtitle/lines/1").json()["lines"]
    assert [ln["text"] for ln in lines] == ["Hello there.", "General Kenobi."]
    assert lines[0]["start"] == 1.0 and lines[0]["end"] == 3.5


def test_subtitle_lines_returns_empty_without_a_subtitle(client, monkeypatch):
    _meta(monkeypatch, subtitle_path="")
    assert client.get("/api/subtitle/lines/1").json() == {"lines": []}


def test_serve_subtitle_converts_srt_to_vtt(client, monkeypatch, tmp_path):
    srt = tmp_path / "Film.en.srt"
    srt.write_text(SRT, encoding="utf-8")
    _meta(monkeypatch, subtitle_path=str(srt))
    r = client.get("/api/subtitle/1")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/vtt")
    assert r.text.startswith("WEBVTT")
    assert "00:00:01.000 --> 00:00:03.500" in r.text


def test_serve_subtitle_404s_without_a_file(client, monkeypatch):
    _meta(monkeypatch, subtitle_path="")
    assert client.get("/api/subtitle/1").status_code == 404


def test_serve_subtitle_caches_the_vtt_under_the_source_fingerprint(client, monkeypatch, tmp_path):
    vtt_dir = tmp_path / "vtt"
    vtt_dir.mkdir()
    srt = tmp_path / "Film.en.srt"
    srt.write_text(SRT, encoding="utf-8")
    _meta(monkeypatch, subtitle_path=str(srt))
    monkeypatch.setattr(config, "VTT_CACHE_DIR", vtt_dir)
    conversions = []
    real = routes_media.srt_to_vtt

    def spy(text):
        conversions.append(1)
        return real(text)

    monkeypatch.setattr(routes_media, "srt_to_vtt", spy)
    first = client.get("/api/subtitle/1")
    second = client.get("/api/subtitle/1")
    assert first.status_code == 200 and second.text == first.text
    assert len(conversions) == 1                       # second hit the cache
    [cached] = list(vtt_dir.iterdir())
    assert cached.suffix == ".vtt" and str(srt.stat().st_size) in cached.name

    # A rewritten subtitle is a new key, never stale text.
    srt.write_text(SRT.replace("Hello there.", "Goodbye now."), encoding="utf-8")
    os.utime(srt, (0, srt.stat().st_mtime + 10))
    third = client.get("/api/subtitle/1")
    assert "Goodbye now." in third.text and "Hello there" not in third.text
    assert len(conversions) == 2 and len(list(vtt_dir.iterdir())) == 2


# ── the library route's cold/stale branches ───────────────────────────────

def test_library_serves_stale_bytes_and_refreshes_in_the_background(client, monkeypatch):
    items = [{"media_id": 1, "title": "Film"}]
    raw, gz = routes_library.encode_library_body(items)
    monkeypatch.setattr(routes_library, "library_cache",
                        {"items": items, "ts": 0.0, "raw": raw, "gzip": gz})
    refreshed = []

    async def fake_refresh():
        refreshed.append(1)
        return items

    monkeypatch.setattr(routes_library, "refresh_library", fake_refresh)
    monkeypatch.setattr(routes_library, "library_refreshing", {"task": None})
    r = client.get("/api/library", headers={"accept-encoding": "identity"})
    assert r.status_code == 200 and r.json() == {"items": items}
    assert routes_library.library_refreshing["task"] is not None


def test_library_failing_cold_refresh_is_a_502(client, monkeypatch):
    monkeypatch.setattr(routes_library, "library_cache",
                        {"items": None, "ts": 0.0, "raw": b"", "gzip": b""})

    async def boom():
        raise RuntimeError("plex down")

    monkeypatch.setattr(routes_library, "refresh_library", boom)
    r = client.get("/api/library", headers={"accept-encoding": "identity"})
    assert r.status_code == 502 and "plex down" in r.json()["detail"]
