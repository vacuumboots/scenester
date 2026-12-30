"""The Plex HTTP layer, against a fake transport instead of a Plex server.

These functions sat untested because they speak HTTP. ``httpx.MockTransport``
answers from canned payloads, so parsing, the OAuth flow and the error paths
are asserted offline, with no Plex on the other end.
"""

import asyncio
import json

import httpx
import plex
import pytest


@pytest.fixture
def serve(monkeypatch):
    """Install a mock client; the handler gets (method, url, request) -> Response."""
    monkeypatch.setattr(plex, "PLEX_URL", "http://plex.test:32400")

    def install(handler):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(plex, "_client", client)
        return client

    return install


def _run(coro):
    return asyncio.run(coro)


# ── the shared client, headers and _get ───────────────────────────────────

def test_get_returns_parsed_json(serve):
    def handler(request):
        assert request.url == "http://plex.test:32400/status/sessions"
        assert request.headers["accept"] == "application/json"
        return httpx.Response(200, json={"MediaContainer": {"Metadata": []}})

    serve(handler)
    assert _run(plex._get("/status/sessions")) == {"MediaContainer": {"Metadata": []}}


def test_get_raises_on_an_http_error(serve):
    serve(lambda request: httpx.Response(500, text="boom"))
    with pytest.raises(httpx.HTTPStatusError):
        _run(plex._get("/library/sections"))


def test_headers_add_the_token_only_when_there_is_one(monkeypatch):
    monkeypatch.setattr(plex, "_token", None)
    monkeypatch.delenv("PLEX_TOKEN", raising=False)
    assert "X-Plex-Token" not in plex._headers()
    monkeypatch.setattr(plex, "_token", "secret-token")
    assert plex._headers()["X-Plex-Token"] == "secret-token"


def test_fetch_image_returns_bytes_and_content_type(serve):
    def handler(request):
        assert request.url.path == "/library/metadata/1/thumb/2"
        return httpx.Response(200, content=b"\xff\xd8jpeg",
                              headers={"content-type": "image/jpeg"})

    serve(handler)
    body, ctype = _run(plex.fetch_image("/library/metadata/1/thumb/2"))
    assert body == b"\xff\xd8jpeg"
    assert ctype == "image/jpeg"


def test_fetch_image_retries_once_after_a_blip(serve, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if len(calls) == 1:
            return httpx.Response(502, text="blip")
        return httpx.Response(200, content=b"\xff\xd8jpeg",
                              headers={"content-type": "image/jpeg"})

    serve(handler)
    monkeypatch.setattr(plex, "IMAGE_RETRY_DELAY", 0)
    body, _ctype = _run(plex.fetch_image("/library/metadata/1/thumb/2"))
    assert body == b"\xff\xd8jpeg" and len(calls) == 2


def test_fetch_image_gives_up_after_the_second_failure(serve, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(502, text="down")

    serve(handler)
    monkeypatch.setattr(plex, "IMAGE_RETRY_DELAY", 0)
    with pytest.raises(httpx.HTTPStatusError):
        _run(plex.fetch_image("/library/metadata/1/thumb/2"))
    assert len(calls) == 2


# ── OAuth PIN flow ─────────────────────────────────────────────────────────

def test_create_pin_posts_to_plex_tv_and_returns_id_and_code(serve, monkeypatch):
    seen = {}

    def handler(request):
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["body"] = request.content
        seen["client_id"] = request.headers.get("x-plex-client-identifier")
        return httpx.Response(201, json={"id": 1234, "code": "ABCD"})

    monkeypatch.setattr(plex, "_client_id", "client-abc")
    serve(handler)
    assert _run(plex.create_pin()) == {"id": 1234, "code": "ABCD"}
    assert seen["method"] == "POST"
    assert seen["url"] == "https://plex.tv/api/v2/pins"
    assert b"strong" in seen["body"]
    assert seen["client_id"] == "client-abc"


def test_check_pin_waiting_until_the_token_arrives(serve, monkeypatch, tmp_path):
    monkeypatch.setattr(plex, "TOKEN_FILE", tmp_path / "plex_token.json")
    monkeypatch.setattr(plex, "_token", None)
    responses = [{"id": 7, "authToken": None}, {"id": 7, "authToken": "tok-7"}]
    serve(lambda request: httpx.Response(200, json=responses.pop(0)))

    assert _run(plex.check_pin(7)) == {"status": "waiting"}
    assert _run(plex.check_pin(7)) == {"status": "done"}
    assert plex.get_token() == "tok-7"
    assert json.loads((tmp_path / "plex_token.json").read_text()) == {"token": "tok-7"}


def test_check_pin_reports_a_transport_error_as_status_error(serve):
    def handler(request):
        raise httpx.ConnectError("no route to plex.tv")

    serve(handler)
    out = _run(plex.check_pin(7))
    assert out["status"] == "error"
    assert "no route" in out["error"]


# ── token and client-id persistence ────────────────────────────────────────

def test_set_token_persists_then_get_token_reloads_from_disk(monkeypatch, tmp_path):
    token_file = tmp_path / "plex_token.json"
    monkeypatch.setattr(plex, "TOKEN_FILE", token_file)
    monkeypatch.setattr(plex, "_token", None)
    monkeypatch.delenv("PLEX_TOKEN", raising=False)

    plex.set_token("saved-token")
    assert json.loads(token_file.read_text()) == {"token": "saved-token"}
    monkeypatch.setattr(plex, "_token", None)          # simulate a restart
    assert plex.get_token() == "saved-token"
    assert plex.is_authenticated() is True


def test_get_token_falls_back_to_the_environment(monkeypatch, tmp_path):
    monkeypatch.setattr(plex, "TOKEN_FILE", tmp_path / "missing.json")
    monkeypatch.setattr(plex, "_token", None)
    monkeypatch.setenv("PLEX_TOKEN", "env-token")
    assert plex.get_token() == "env-token"


def test_clear_token_removes_memory_and_disk(monkeypatch, tmp_path):
    token_file = tmp_path / "plex_token.json"
    monkeypatch.setattr(plex, "TOKEN_FILE", token_file)
    plex.set_token("gone-soon")
    plex.clear_token()
    assert plex._token is None
    assert not token_file.exists()


def test_client_id_is_generated_once_then_read_back(monkeypatch, tmp_path):
    client_file = tmp_path / "client_id.json"
    monkeypatch.setattr(plex, "CLIENT_ID_FILE", client_file)
    monkeypatch.setattr(plex, "_client_id", None)

    first = plex._load_client_id()
    assert first and json.loads(client_file.read_text()) == {"client_id": first}
    monkeypatch.setattr(plex, "_client_id", None)      # simulate a restart
    assert plex._load_client_id() == first


# ── library, sessions, metadata ────────────────────────────────────────────

def test_get_sessions_maps_the_plex_shape(serve):
    payload = {"MediaContainer": {"Metadata": [{
        "title": "Melancholia", "viewOffset": 120_000, "duration": 8_100_000,
        "ratingKey": "2162", "type": "movie", "Player": {"state": "playing"},
    }]}}
    serve(lambda request: httpx.Response(200, json=payload))
    assert _run(plex.get_sessions()) == [{
        "title": "Melancholia", "viewOffset": 120, "duration": 8_100_000,
        "media_id": 2162, "type": "movie", "state": "playing",
    }]


def test_get_library_sections_reads_movie_sections_only(serve):
    def handler(request):
        if request.url.path == "/library/sections":
            return httpx.Response(200, json={"MediaContainer": {"Directory": [
                {"key": "1", "type": "movie"},
                {"key": "2", "type": "show"},
            ]}})
        assert request.url.path == "/library/sections/1/all"
        return httpx.Response(200, json={"MediaContainer": {"Metadata": [{
            "title": "Film", "year": 2001, "thumb": "/library/metadata/9/thumb",
            "ratingKey": "9", "type": "movie", "duration": 5000,
            "Media": [{"height": 1080, "Part": [{"file": "/data/media/x/Film.mkv"}]}],
        }]}})

    serve(handler)
    items = _run(plex.get_library_sections())
    assert len(items) == 1
    assert items[0]["media_id"] == 9
    assert items[0]["file_path"] == "/media/x/Film.mkv"
    assert "show_title" not in items[0]


def test_get_section_items_adds_episode_fields(serve):
    payload = {"MediaContainer": {"Metadata": [{
        "title": "Pilot", "grandparentTitle": "Show", "parentIndex": 1,
        "index": 2, "type": "episode", "ratingKey": "77", "duration": 60_000,
        "Media": [{"height": 1080, "Part": [{"file": "/data/media/tv/S01E02.mkv"}]}],
    }]}}
    serve(lambda request: httpx.Response(200, json=payload))
    items = _run(plex._get_section_items(1))
    assert items[0]["show_title"] == "Show"
    assert items[0]["season"] == 1 and items[0]["episode"] == 2
    assert items[0]["file_path"] == "/media/tv/S01E02.mkv"


# ── the TV tree ───────────────────────────────────────────────────────────

def _tv_handler(request):
    path = request.url.path
    if path == "/library/sections":
        return httpx.Response(200, json={"MediaContainer": {"Directory": [
            {"key": "1", "type": "movie"},
            {"key": "3", "type": "show"},
        ]}})
    if path == "/library/sections/3/all" and request.url.params.get("type") != "4":
        return httpx.Response(200, json={"MediaContainer": {"Metadata": [
            {"ratingKey": "500", "type": "show", "title": "Zeta Show", "year": 2001,
             "thumb": "/library/metadata/500/thumb"},
            {"ratingKey": "400", "type": "show", "title": "alpha show", "year": 2002,
             "thumb": "/library/metadata/400/thumb"},
        ]}})
    if path == "/library/sections/3/all" and request.url.params.get("type") == "4":
        return httpx.Response(200, json={"MediaContainer": {"Metadata": [
            {"ratingKey": "501", "type": "episode", "title": "Second", "index": 2,
             "parentIndex": 1, "grandparentTitle": "Zeta Show",
             "grandparentRatingKey": "500", "parentYear": 2001, "duration": 1_000,
             "Media": [{"height": 1080, "Part": [{"file": "/data/media/TV_Shows/Zeta/Season 1/e2.mkv"}]}]},
            {"ratingKey": "502", "type": "episode", "title": "Special", "index": 1,
             "parentIndex": 0, "grandparentTitle": "Zeta Show",
             "grandparentRatingKey": "500", "year": 1999, "duration": 2_000,
             "Media": [{"height": 1080, "Part": [{"file": "/data/media/TV_Shows/Zeta/Specials/sp.mkv"}]}]},
            {"ratingKey": "503", "type": "episode", "title": "First", "index": 1,
             "parentIndex": 1, "grandparentTitle": "Zeta Show",
             "grandparentRatingKey": "500", "duration": 3_000},
        ]}})
    raise AssertionError(f"unexpected request {request.url}")


def test_get_tv_sections_groups_episodes_under_show_and_season(serve):
    serve(_tv_handler)
    shows = _run(plex.get_tv_sections())
    # Shows are sorted by title, case-insensitively; the movie section is ignored.
    assert [s["title"] for s in shows] == ["alpha show", "Zeta Show"]
    alpha, zeta = shows
    assert alpha["seasons"] == []
    assert zeta["media_id"] == 500 and zeta["year"] == 2001
    # Numbered seasons first, specials (season 0) after, episodes by index.
    assert [s["season"] for s in zeta["seasons"]] == [1, 0]
    s1, specials = zeta["seasons"]
    assert [e["title"] for e in s1["episodes"]] == ["First", "Second"]
    ep = s1["episodes"][1]
    assert ep["media_id"] == 501 and ep["type"] == "episode"
    assert ep["show_title"] == "Zeta Show" and ep["season"] == 1 and ep["episode"] == 2
    assert ep["file_path"] == "/media/TV_Shows/Zeta/Season 1/e2.mkv"
    assert ep["year"] == 2001        # falls back to the show's parentYear
    assert specials["episodes"][0]["year"] == 1999
    assert specials["episodes"][0]["file_path"] == "/media/TV_Shows/Zeta/Specials/sp.mkv"
    # A listed episode with no Media/Part is still a row, with an empty path.
    assert s1["episodes"][0]["file_path"] == ""


def test_get_metadata_movie_includes_tracks_directors_and_paths(serve):
    mp = {"title": "A Girl Walks Home Alone at Night", "ratingKey": "310",
          "duration": 6_000_000, "year": 2014, "summary": "Vampire.",
          "type": "movie", "thumb": "/library/metadata/310/thumb",
          "Director": [{"tag": "Ana Lily Amirpour"}],
          "Media": [{"height": 1080, "Part": [{
              "file": "/data/media/movies/Film.mkv",
              "Stream": [
                  {"streamType": 2, "codec": "DTS", "channels": 6,
                   "language": "Persian", "selected": True},
                  {"streamType": 2, "codec": "AC3", "channels": 2, "language": "Russian"},
              ],
          }]}]}
    serve(lambda request: httpx.Response(200, json={"MediaContainer": {"Metadata": [mp]}}))
    meta = _run(plex.get_metadata(310))
    assert meta["media_id"] == 310
    assert meta["file_path"] == "/media/movies/Film.mkv"
    assert meta["director"] == "Ana Lily Amirpour"
    assert [t["codec"] for t in meta["audio_tracks"]] == ["dts", "ac3"]
    assert meta["audio_track"] == 0            # the selected track, not a guess


def test_get_metadata_episode_fields_and_missing_item(serve):
    serve(lambda request: httpx.Response(200, json={"MediaContainer": {"Metadata": [{
        "title": "Pilot", "grandparentTitle": "Show", "parentIndex": 1, "index": 2,
        "type": "episode", "ratingKey": "88", "duration": 60_000,
    }]}}))
    meta = _run(plex.get_metadata(88))
    assert (meta["show_title"], meta["season"], meta["episode"]) == ("Show", 1, 2)

    serve(lambda request: httpx.Response(200, json={"MediaContainer": {"Metadata": []}}))
    with pytest.raises(ValueError):
        _run(plex.get_metadata(999))


def test_get_section_items_leaves_the_synopsis_to_the_editor(serve):
    payload = {"MediaContainer": {"Metadata": [{
        "title": "Little Forest", "year": 2018, "type": "movie",
        "ratingKey": "8434", "duration": 7_000_000,
        "summary": "A young woman grows tired of life in the city and returns to her "
                   "hometown in the countryside.",
        "Media": [{"height": 1080, "Part": [{"file": "/data/media/movies/LF.mp4"}]}],
    }, {
        "title": "Plain", "year": 2000, "type": "movie", "ratingKey": "5",
        "duration": 1000, "summary": "",
    }]}}
    serve(lambda request: httpx.Response(200, json=payload))
    items = _run(plex._get_section_items(2))
    assert "summary" not in items[0]
    assert "summary" not in items[1]
