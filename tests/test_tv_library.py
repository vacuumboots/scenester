"""GET /api/tv: the TV tree, cached and gzipped like the movie listing.

TV is a second listing beside /api/library, not a flag on it. The two modes
never mix: the movie body is flat movies only (the quote index is built from
it), and the TV body is shows with nested seasons and episodes.
"""

import gzip
import json

import main
import routes_library
from fastapi.testclient import TestClient

SHOWS = [{"media_id": 500, "title": "Zeta Show", "year": 2001,
          "thumb": "/library/metadata/500/thumb",
          "seasons": [{"season": 1, "episodes": [
              {"media_id": 501, "title": "Pilot", "type": "episode",
               "season": 1, "episode": 1, "show_title": "Zeta Show"}]}]}]


def _client(monkeypatch, shows=SHOWS):
    monkeypatch.setattr(routes_library, "tv_cache",
                        {"items": None, "ts": 0.0, "raw": b"", "gzip": b""})
    monkeypatch.setattr(routes_library, "tv_refreshing", {"task": None})

    async def fake_tv():
        return shows

    monkeypatch.setattr(main.plex, "get_tv_sections", fake_tv)
    return TestClient(main.app)


def test_tv_serves_the_same_json_gzipped_or_not(monkeypatch):
    client = _client(monkeypatch)
    raw = client.get("/api/tv", headers={"accept-encoding": "identity"})
    gz = client.get("/api/tv", headers={"accept-encoding": "gzip"})
    assert raw.status_code == gz.status_code == 200
    assert "content-encoding" not in raw.headers
    assert gz.headers["content-encoding"] == "gzip"
    assert gz.headers["vary"] == "Accept-Encoding"
    assert raw.headers["vary"] == "Accept-Encoding"
    assert json.loads(raw.content) == {"shows": SHOWS}
    assert json.loads(gz.content) == {"shows": SHOWS}
    assert raw.content == routes_library.tv_cache["raw"]
    assert int(gz.headers["content-length"]) == len(routes_library.tv_cache["gzip"])


def test_encode_tv_body_round_trips():
    raw, gz = routes_library.encode_tv_body(SHOWS)
    assert json.loads(raw) == {"shows": SHOWS}
    assert gzip.decompress(gz) == raw
    assert gz[:2] == b"\x1f\x8b"


def test_tv_failing_cold_refresh_is_a_502(monkeypatch):
    client = _client(monkeypatch)

    async def boom():
        raise RuntimeError("plex down")

    monkeypatch.setattr(routes_library, "refresh_tv", boom)
    r = client.get("/api/tv", headers={"accept-encoding": "identity"})
    assert r.status_code == 502 and "plex down" in r.json()["detail"]


def test_tv_stale_cache_serves_now_and_refreshes_in_the_background(monkeypatch):
    client = _client(monkeypatch)
    raw, gz = routes_library.encode_tv_body(SHOWS)
    monkeypatch.setattr(routes_library, "tv_cache",
                        {"items": SHOWS, "ts": 0.0, "raw": raw, "gzip": gz})
    refreshed = []

    async def fake_refresh():
        refreshed.append(1)
        return SHOWS

    monkeypatch.setattr(routes_library, "refresh_tv", fake_refresh)
    r = client.get("/api/tv", headers={"accept-encoding": "identity"})
    assert r.status_code == 200 and r.json() == {"shows": SHOWS}
    assert routes_library.tv_refreshing["task"] is not None


def test_the_movie_listing_stays_movies_and_apart_from_tv(monkeypatch):
    client = _client(monkeypatch)
    monkeypatch.setattr(routes_library, "library_cache",
                        {"items": None, "ts": 0.0, "raw": b"", "gzip": b""})

    async def fake_movies():
        return [{"media_id": 1, "title": "Film", "type": "movie"}]

    monkeypatch.setattr(main.plex, "get_library_sections", fake_movies)
    movies = client.get("/api/library", headers={"accept-encoding": "identity"})
    tv = client.get("/api/tv", headers={"accept-encoding": "identity"})
    assert movies.json() == {"items": [{"media_id": 1, "title": "Film", "type": "movie"}]}
    assert tv.json() == {"shows": SHOWS}
    # One cache each: warming TV left the movie listing to fetch its own body.
    assert routes_library.library_cache["items"][0]["media_id"] == 1
    assert routes_library.tv_cache["items"][0]["media_id"] == 500
