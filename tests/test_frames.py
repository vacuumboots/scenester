"""Frame single-flight and the beat-cover prewarm (P2.6 F3).

No ffmpeg and no network: the extraction itself is replaced with a coroutine
that counts spawns and writes the bytes a real run would have written, which is
what lets the race be asserted instead of described.
"""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def frames(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "FRAME_CACHE_DIR", tmp_path / "frames")
    (tmp_path / "frames").mkdir()
    monkeypatch.setattr(main, "_FRAME_INFLIGHT", {})
    return tmp_path / "frames"


def _beats_index(thumbs):
    return {"shots": [], "pauses": [], "fades": [], "lines": []}


# ── single-flight ──────────────────────────────────────────────────────────

def test_two_requests_for_one_frame_spawn_one_extraction(frames, monkeypatch):
    spawns = []

    async def fake_extract(media_id, t, file_path, cached):
        spawns.append((media_id, t))
        await asyncio.sleep(0.05)          # long enough for the second caller
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    monkeypatch.setattr(main, "_extract_frame", fake_extract)
    before = main._MET_CACHE.get(("frame", "coalesced"), 0)
    path = main._frame_cache_path(42, 12.5)

    async def both():
        return await asyncio.gather(
            main._frame_bytes(42, 12.5, "/film.mkv", path),
            main._frame_bytes(42, 12.5, "/film.mkv", path),
        )

    first, second = asyncio.run(both())
    assert first == second == b"\xff\xd8jpeg"
    assert spawns == [(42, 12.5)]
    assert main._MET_CACHE[("frame", "coalesced")] == before + 1
    assert main._FRAME_INFLIGHT == {}        # the slot is released


def test_a_different_timestamp_is_a_second_spawn(frames, monkeypatch):
    spawns = []

    async def fake_extract(media_id, t, file_path, cached):
        spawns.append(t)
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    monkeypatch.setattr(main, "_extract_frame", fake_extract)

    async def two():
        await asyncio.gather(
            main._frame_bytes(42, 1.0, "/film.mkv", main._frame_cache_path(42, 1.0)),
            main._frame_bytes(42, 2.0, "/film.mkv", main._frame_cache_path(42, 2.0)),
        )

    asyncio.run(two())
    assert sorted(spawns) == [1.0, 2.0]


def test_a_failed_extraction_releases_the_slot(frames, monkeypatch):
    async def boom(media_id, t, file_path, cached):
        raise main.HTTPException(status_code=500, detail="Frame extraction failed")

    monkeypatch.setattr(main, "_extract_frame", boom)
    path = main._frame_cache_path(42, 3.0)
    with pytest.raises(main.HTTPException):
        asyncio.run(main._frame_bytes(42, 3.0, "/film.mkv", path))
    assert main._FRAME_INFLIGHT == {}


def test_the_route_extracts_once_and_then_serves_the_cached_file(frames, monkeypatch):
    spawns = []

    async def fake_extract(media_id, t, file_path, cached):
        spawns.append(t)
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    film = frames.parent / "film.mkv"
    film.write_bytes(b"media")

    async def meta(media_id):
        return {"file_path": str(film), "duration": 600_000}

    monkeypatch.setattr(main, "_extract_frame", fake_extract)
    monkeypatch.setattr(main, "_metadata", meta)
    client = TestClient(main.app)

    first = client.get("/api/frame/42?t=1.0")
    second = client.get("/api/frame/42?t=1.0")
    assert first.status_code == second.status_code == 200
    assert first.content == b"\xff\xd8jpeg"
    assert spawns == [1.0]                    # the second request read the cache
    assert (frames / "42_1.00.jpg").exists()


# ── beat-cover prewarm ─────────────────────────────────────────────────────

def test_prewarm_extracts_each_beat_cover_once(frames, monkeypatch):
    taken = []

    async def fake_extract(media_id, t, file_path, cached):
        taken.append((media_id, t))
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    monkeypatch.setattr(main, "_extract_frame", fake_extract)
    monkeypatch.setattr(main.beats, "render",
                        lambda index, preset="default": {
                            "beats": [{"start": 0.0, "end": 20.0, "thumb": 8.5},
                                      {"start": 20.0, "end": 44.0, "thumb": 31.25}]})

    asyncio.run(main._prewarm_beat_frames(7, "/film.mkv", _beats_index([])))
    assert taken == [(7, 8.5), (7, 31.25)]
    assert (frames / "7_8.50.jpg").exists() and (frames / "7_31.25.jpg").exists()


def test_prewarm_skips_a_cover_that_is_already_cached(frames, monkeypatch):
    taken = []

    async def fake_extract(media_id, t, file_path, cached):
        taken.append(t)
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    monkeypatch.setattr(main, "_extract_frame", fake_extract)
    monkeypatch.setattr(main.beats, "render",
                        lambda index, preset="default": {
                            "beats": [{"thumb": 8.5, "start": 0.0},
                                      {"thumb": 31.25, "start": 20.0}]})
    (frames / "7_8.50.jpg").write_bytes(b"\xff\xd8old")

    asyncio.run(main._prewarm_beat_frames(7, "/film.mkv", _beats_index([])))
    assert taken == [31.25]
    assert (frames / "7_8.50.jpg").read_bytes() == b"\xff\xd8old"


def test_prewarm_stops_at_the_first_failure_and_does_not_raise(frames, monkeypatch, capsys):
    taken = []

    async def broken(media_id, t, file_path, cached):
        taken.append(t)
        raise main.HTTPException(status_code=500, detail="Frame extraction failed")

    monkeypatch.setattr(main, "_extract_frame", broken)
    monkeypatch.setattr(main.beats, "render",
                        lambda index, preset="default": {
                            "beats": [{"thumb": 1.0, "start": 0.0},
                                      {"thumb": 2.0, "start": 20.0},
                                      {"thumb": 3.0, "start": 40.0}]})

    asyncio.run(main._prewarm_beat_frames(7, "/film.mkv", _beats_index([])))
    assert taken == [1.0]                      # one attempt, then it gives up
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]
    assert any(e["event"] == "frames.prewarm_stopped" for e in events)


def test_a_failed_prewarm_never_fails_the_beat_build(monkeypatch, capsys, tmp_path):
    index = {"shots": [{"s": 0.0, "e": 5.0}], "pauses": [], "fades": [],
             "lines": [], "scan_seconds": 1.0}

    async def failing_prewarm(media_id, file_path, idx):
        raise RuntimeError("prewarm exploded")

    def fake_build(media_id, file_path, lines, on_progress, threads):
        return index

    monkeypatch.setattr(main.beats, "build_index", fake_build)
    monkeypatch.setattr(main.beats, "dump", lambda idx, path: None)
    monkeypatch.setattr(main, "_prewarm_beat_frames", failing_prewarm)
    monkeypatch.setattr(main, "_met_inc", lambda *a, **k: None)
    monkeypatch.setattr(main, "_BEAT_JOBS", {})
    monkeypatch.setattr(main, "_BEAT_PROGRESS", {})
    monkeypatch.setattr(main, "_BEAT_ACTIVE", None)
    monkeypatch.setattr(main, "_PREWARM_JOBS", set())

    asyncio.run(main._beat_build(9, "/film.mkv", None))
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]
    assert any(e["event"] == "beats.built" for e in events)
    assert not any(e["event"] == "beats.failed" for e in events)
