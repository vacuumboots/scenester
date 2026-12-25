"""The persisted quote index.

The whole point is that a restart does not re-read 2,100 subtitle files, so the
tests are about the two halves of that promise: the cache is written and reused,
and anything that changed (or looks wrong) is re-parsed rather than trusted.
"""

import asyncio
import json

import captions
import plex
import pytest
import quotes

SRT = """1
00:00:01,000 --> 00:00:03,000
The wagon came through at first light

2
00:00:04,000 --> 00:00:06,500
Nobody counted the horses
"""


def _async(value):
    async def inner(*_a, **_k):
        return value

    return inner


@pytest.fixture
def env(tmp_path, monkeypatch):
    media = tmp_path / "Film.mkv"
    media.write_bytes(b"pretend video")
    srt = tmp_path / "Film.srt"
    srt.write_text(SRT, encoding="utf-8")
    cache = tmp_path / "quotes.json"

    items = {"rows": [{"media_id": 7, "title": "Film", "year": 1926,
                       "file_path": str(media)}]}

    monkeypatch.setattr(quotes, "QUOTE_CACHE", cache)
    monkeypatch.setattr(plex, "get_library_sections", _async(items["rows"]))
    monkeypatch.setattr(plex, "_find_subtitle_path", lambda _fp: str(srt))

    calls = {"n": 0}
    real_parse = captions.parse_srt

    def counting(path):
        calls["n"] += 1
        return real_parse(path)

    monkeypatch.setattr(captions, "parse_srt", counting)
    return {"cache": cache, "srt": srt, "calls": calls, "items": items}


def _build():
    return asyncio.run(quotes.build_quote_index())


def test_first_build_parses_and_writes_the_cache(env):
    index, _sig = _build()

    assert env["calls"]["n"] == 1
    assert [entry["media_id"] for entry in index] == [7]
    assert index[0]["lines"][0][2].startswith("The wagon")
    raw = json.loads(env["cache"].read_text(encoding="utf-8"))
    assert raw["version"] == quotes.QUOTE_INDEX_VERSION
    assert list(raw["entries"]) == ["7"]


def test_second_build_reuses_the_cache_without_parsing(env):
    _build()
    index, _sig = _build()

    assert env["calls"]["n"] == 1          # no second read of the same SRT
    assert len(index[0]["lines"]) == 2


def test_an_edited_subtitle_is_reparsed(env):
    _build()
    with open(env["srt"], "a", encoding="utf-8") as fh:
        fh.write("\n3\n00:00:08,000 --> 00:00:09,000\nA third line\n")

    index, _sig = _build()

    assert env["calls"]["n"] == 2
    assert len(index[0]["lines"]) == 3


def test_a_corrupt_cache_is_rebuilt_not_trusted(env):
    env["cache"].write_text("{not json at all", encoding="utf-8")

    index, _sig = _build()

    assert env["calls"]["n"] == 1
    assert len(index[0]["lines"]) == 2
    assert json.loads(env["cache"].read_text(encoding="utf-8"))["version"] == quotes.QUOTE_INDEX_VERSION


def test_an_older_index_version_is_rebuilt(env):
    _build()
    raw = json.loads(env["cache"].read_text(encoding="utf-8"))
    raw["version"] = quotes.QUOTE_INDEX_VERSION + 1
    env["cache"].write_text(json.dumps(raw), encoding="utf-8")

    _build()

    assert env["calls"]["n"] == 2


def test_titles_come_from_the_library_not_the_cache(env):
    _build()
    env["items"]["rows"][0]["title"] = "Film (restored)"

    index, _sig = _build()

    assert index[0]["title"] == "Film (restored)"
    assert env["calls"]["n"] == 1


def test_a_film_dropped_from_the_library_leaves_the_cache(env, tmp_path):
    _build()
    env["items"]["rows"][0]["media_id"] = 8       # the same file, a new id

    _build()

    raw = json.loads(env["cache"].read_text(encoding="utf-8"))
    assert list(raw["entries"]) == ["8"]


def test_a_new_subtitle_changes_the_signature(env, monkeypatch):
    """A new SRT on an existing film is a change: parsed > 0 must mean installed.

    The old signature was (media_id, file_path) only, so the refreshed index
    was thrown away as "library unchanged" and the new lines stayed invisible
    to quote search until a restart or a library change.
    """
    monkeypatch.setattr(plex, "_find_subtitle_path", lambda _fp: None)
    _index, before = _build()

    monkeypatch.setattr(plex, "_find_subtitle_path", lambda _fp: str(env["srt"]))
    _index, after = _build()

    assert before != after


def test_refresh_installs_an_index_when_a_subtitle_appears(env, monkeypatch):
    for name, value in (("quote_index", None), ("quote_index_ts", 0.0),
                        ("quote_index_sig", None)):
        monkeypatch.setattr(quotes, name, value)
    monkeypatch.setattr(plex, "_find_subtitle_path", lambda _fp: None)
    asyncio.run(quotes.refresh_quote_index(force=True))
    assert quotes.quote_index == []

    monkeypatch.setattr(plex, "_find_subtitle_path", lambda _fp: str(env["srt"]))
    asyncio.run(quotes.refresh_quote_index(force=True))

    assert [m["media_id"] for m in quotes.quote_index] == [7]
    assert quotes.quote_index[0]["lines"][0][2].startswith("The wagon")
