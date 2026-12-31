"""Quote-index state, and the pure clip helpers beside it.

_refresh_quote_index and _get_quote_index decide when a large subtitle-line index is
rebuilt. Their branches (fresh, stale, unchanged signature, failed build) were
unescaped until now, along with the quote cache files, the pattern builder's
error path, _vaapi_available, _clip_is_playable and the three VAAPI tiers of
_build_clip_cmd. No subprocess, no network.
"""

import asyncio
import json
import re
import subprocess
import time

import clips
import config
import main
import pytest
import quotes
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    return TestClient(main.app)


def _state(monkeypatch, index=None, ts=0.0, sig=None):
    monkeypatch.setattr(quotes, "quote_index", index)
    monkeypatch.setattr(quotes, "quote_index_ts", ts)
    monkeypatch.setattr(quotes, "quote_index_sig", sig)


# ── _refresh_quote_index ──────────────────────────────────────────────────

def test_refresh_skips_when_the_index_is_fresh(monkeypatch):
    _state(monkeypatch, index=[], ts=time.time(), sig=("a",))
    calls = []

    async def build():
        calls.append(1)
        return [], ("a",)

    monkeypatch.setattr(quotes, "build_quote_index", build)
    asyncio.run(quotes.refresh_quote_index())
    assert calls == []


def test_refresh_keeps_the_old_index_when_the_build_fails(monkeypatch):
    _state(monkeypatch, index=[{"m": 1}], ts=0.0, sig=("a",))

    async def boom():
        raise RuntimeError("plex down")

    monkeypatch.setattr(quotes, "build_quote_index", boom)
    asyncio.run(quotes.refresh_quote_index(force=True))
    assert quotes.quote_index == [{"m": 1}] and quotes.quote_index_ts == 0.0


def test_refresh_renews_without_replacing_when_the_signature_is_unchanged(monkeypatch):
    _state(monkeypatch, index=[{"m": 1}], ts=0.0, sig=("a",))

    async def build():
        return [{"m": 999}], ("a",)

    monkeypatch.setattr(quotes, "build_quote_index", build)
    asyncio.run(quotes.refresh_quote_index(force=True))
    assert quotes.quote_index == [{"m": 1}]
    assert quotes.quote_index_ts > 0


def test_refresh_replaces_the_index_on_a_new_signature(monkeypatch):
    _state(monkeypatch, index=[{"m": 1}], ts=0.0, sig=("a",))

    async def build():
        return [{"m": 2}], ("b",)

    monkeypatch.setattr(quotes, "build_quote_index", build)
    asyncio.run(quotes.refresh_quote_index(force=True))
    assert quotes.quote_index == [{"m": 2}] and quotes.quote_index_sig == ("b",)


# ── _get_quote_index ──────────────────────────────────────────────────────

def test_get_quote_index_returns_a_fresh_index(monkeypatch):
    _state(monkeypatch, index=[{"m": 1}], ts=time.time())
    assert asyncio.run(quotes.get_quote_index()) == [{"m": 1}]


def test_get_quote_index_serves_stale_and_refreshes_in_the_background(monkeypatch):
    _state(monkeypatch, index=[{"m": 1}], ts=0.0)
    refreshed = []

    async def fake_refresh(force=False):
        refreshed.append(1)

    monkeypatch.setattr(quotes, "refresh_quote_index", fake_refresh)

    async def scenario():
        out = await quotes.get_quote_index()
        await asyncio.sleep(0)          # let the background task run
        return out

    assert asyncio.run(scenario()) == [{"m": 1}]
    assert refreshed == [1]


def test_get_quote_index_waits_for_a_cold_build(monkeypatch):
    _state(monkeypatch, index=None, ts=0.0)

    async def fake_refresh(force=False):
        quotes.quote_index = [{"m": 2}]

    monkeypatch.setattr(quotes, "refresh_quote_index", fake_refresh)
    assert asyncio.run(quotes.get_quote_index()) == [{"m": 2}]


# ── the quote cache files ─────────────────────────────────────────────────

def test_quote_source_is_none_for_a_missing_file_and_a_fingerprint_otherwise(tmp_path):
    assert quotes.quote_source(str(tmp_path / "nope.srt")) is None
    srt = tmp_path / "a.srt"
    srt.write_text("x", encoding="utf-8")
    src = quotes.quote_source(str(srt))
    assert src["path"] == str(srt) and src["size"] == 1
    assert isinstance(src["mtime"], int)


def test_load_quote_cache_tolerates_corrupt_stale_and_bad_keys(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert quotes.load_quote_cache(bad) == {}

    old = tmp_path / "old.json"
    old.write_text(json.dumps({"version": -1, "entries": {}}), encoding="utf-8")
    assert quotes.load_quote_cache(old) == {}

    good = tmp_path / "good.json"
    good.write_text(json.dumps({
        "version": quotes.QUOTE_INDEX_VERSION,
        "entries": {"7": {"source": {}, "lines": []}, "x": {}},
    }), encoding="utf-8")
    assert quotes.load_quote_cache(good) == {7: {"source": {}, "lines": []}}

    assert quotes.load_quote_cache(tmp_path / "missing.json") == {}


def test_save_quote_cache_writes_atomically_and_fails_quietly(tmp_path):
    path = tmp_path / "quotes.json"
    quotes.save_quote_cache(path, {1: {"source": {}, "lines": []}})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == quotes.QUOTE_INDEX_VERSION and "1" in data["entries"]
    assert not (tmp_path / "quotes.part").exists()

    # An unwritable destination must not raise.
    quotes.save_quote_cache(tmp_path / "nodir" / "quotes.json", {})


def test_quote_pattern_bounds_words_and_escapes_the_query(monkeypatch):
    assert quotes.quote_pattern("   ") is None
    pat = quotes.quote_pattern("the cat")
    assert pat.search("the cat") and not pat.search("indications")
    monkeypatch.setattr(re, "compile",
                        lambda *a, **k: (_ for _ in ()).throw(re.error("bad")))
    assert quotes.quote_pattern("cat") is None


def test_search_quotes_returns_matches_and_refuses_without_an_index(client, monkeypatch):
    assert client.get("/api/quotes?q=e").json()["matches"] == []

    async def no_index():
        return None

    monkeypatch.setattr(quotes, "get_quote_index", no_index)
    assert client.get("/api/quotes?q=cat").status_code == 502

    async def index():
        return [{"media_id": 1}]

    monkeypatch.setattr(quotes, "get_quote_index", index)
    monkeypatch.setattr(quotes, "search_quote_index",
                        lambda idx, q: [{"media_id": 1, "text": "the cat"}])
    body = client.get("/api/quotes?q=cat").json()
    assert body["matches"] == [{"media_id": 1, "text": "the cat"}]
    assert body["truncated"] is False


# ── small pure helpers ────────────────────────────────────────────────────

def test_vaapi_available_honours_the_switch_and_the_device(monkeypatch):
    monkeypatch.setattr(config, "env",
                        lambda key, default=None: "1" if key == "DISABLE_VAAPI" else default)
    assert clips.vaapi_available() is False

    monkeypatch.setattr(config, "env", lambda key, default=None: default)
    monkeypatch.setattr(main.os.path, "exists", lambda p: p == clips.VAAPI_DEVICE)
    assert clips.vaapi_available() is True


class _Probe:
    def __init__(self, out):
        self.stdout = out


def test_clip_is_playable_reads_ffprobes_duration(monkeypatch, tmp_path):
    clip = tmp_path / "a.mp4"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _Probe("12.5\n"))
    assert clips.clip_is_playable(clip) is True

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _Probe("N/A\n"))
    assert clips.clip_is_playable(clip) is False

    def boom(*a, **k):
        raise FileNotFoundError("ffprobe")

    monkeypatch.setattr(subprocess, "run", boom)
    assert clips.clip_is_playable(clip) is False


def test_build_clip_cmd_decodes_on_the_gpu_and_encodes_on_the_cpu():
    """VAAPI is a DECODE path only (see the Quality note in clips.py): the
    frames are downloaded to system memory and libx264 does the encoding."""
    def cmd(**kw):
        return " ".join(clips.build_clip_cmd(
            file_path="/m/a.mkv", start_sec=1.0, duration=5.0,
            output_path="/c/a.mp4", vf="scale=1920:-2", meta_args=[], **kw))

    hw = cmd(use_vaapi=True, hw_decode=True)
    assert "vaapi=va:" in hw and "-hwaccel vaapi" in hw
    assert "hwdownload,format=yuv420p,scale=1920:-2" in hw
    assert "-c:v libx264" in hw
    assert "h264_vaapi" not in hw and "scale_vaapi" not in hw

    cpu = cmd(use_vaapi=True, hw_decode=False)
    assert "-hwaccel" not in cpu
    assert "-vf scale=1920:-2" in cpu
    assert "-c:v libx264" in cpu
