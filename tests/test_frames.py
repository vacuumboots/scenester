"""Frame single-flight and the beat-cover prewarm (P2.6 F3).

No ffmpeg and no network: the extraction itself is replaced with a coroutine
that counts spawns and writes the bytes a real run would have written, which is
what lets the race be asserted instead of described.
"""

import asyncio
import json

import beats
import config
import frames
import main
import metrics
import pytest
import routes_beats
import state
from fastapi import HTTPException
from fastapi.testclient import TestClient


@pytest.fixture
def frame_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FRAME_CACHE_DIR", tmp_path / "frames")
    (tmp_path / "frames").mkdir()
    monkeypatch.setattr(frames, "FRAME_INFLIGHT", {})
    return tmp_path / "frames"


def _beats_index(thumbs):
    return {"shots": [], "pauses": [], "fades": [], "lines": []}


# ── single-flight ──────────────────────────────────────────────────────────

def test_two_requests_for_one_frame_spawn_one_extraction(frame_dir, monkeypatch):
    spawns = []

    async def fake_extract(media_id, t, file_path, cached):
        spawns.append((media_id, t))
        await asyncio.sleep(0.05)          # long enough for the second caller
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    monkeypatch.setattr(frames, "extract_frame", fake_extract)
    before = metrics.MET_CACHE.get(("frame", "coalesced"), 0)
    path = frames.frame_cache_path(42, 12.5)

    async def both():
        return await asyncio.gather(
            frames.frame_bytes(42, 12.5, "/film.mkv", path),
            frames.frame_bytes(42, 12.5, "/film.mkv", path),
        )

    first, second = asyncio.run(both())
    assert first == second == b"\xff\xd8jpeg"
    assert spawns == [(42, 12.5)]
    assert metrics.MET_CACHE[("frame", "coalesced")] == before + 1
    assert frames.FRAME_INFLIGHT == {}        # the slot is released


def test_a_different_timestamp_is_a_second_spawn(frame_dir, monkeypatch):
    spawns = []

    async def fake_extract(media_id, t, file_path, cached):
        spawns.append(t)
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    monkeypatch.setattr(frames, "extract_frame", fake_extract)

    async def two():
        await asyncio.gather(
            frames.frame_bytes(42, 1.0, "/film.mkv", frames.frame_cache_path(42, 1.0)),
            frames.frame_bytes(42, 2.0, "/film.mkv", frames.frame_cache_path(42, 2.0)),
        )

    asyncio.run(two())
    assert sorted(spawns) == [1.0, 2.0]


def test_a_failed_extraction_releases_the_slot(frame_dir, monkeypatch):
    async def boom(media_id, t, file_path, cached):
        raise HTTPException(status_code=500, detail="Frame extraction failed")

    monkeypatch.setattr(frames, "extract_frame", boom)
    path = frames.frame_cache_path(42, 3.0)
    with pytest.raises(HTTPException):
        asyncio.run(frames.frame_bytes(42, 3.0, "/film.mkv", path))
    assert frames.FRAME_INFLIGHT == {}


def test_the_route_extracts_once_and_then_serves_the_cached_file(frame_dir, monkeypatch):
    spawns = []

    async def fake_extract(media_id, t, file_path, cached):
        spawns.append(t)
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    film = frame_dir.parent / "film.mkv"
    film.write_bytes(b"media")

    async def meta(media_id):
        return {"file_path": str(film), "duration": 600_000}

    monkeypatch.setattr(frames, "extract_frame", fake_extract)
    monkeypatch.setattr(state, "metadata", meta)
    client = TestClient(main.app)

    first = client.get("/api/frame/42?t=1.0")
    second = client.get("/api/frame/42?t=1.0")
    assert first.status_code == second.status_code == 200
    assert first.content == b"\xff\xd8jpeg"
    assert spawns == [1.0]                    # the second request read the cache
    assert (frame_dir / "42_1.00.jpg").exists()


# ── beat-cover prewarm ─────────────────────────────────────────────────────

def test_prewarm_extracts_each_beat_cover_once(frame_dir, monkeypatch):
    taken = []

    async def fake_extract(media_id, t, file_path, cached):
        taken.append((media_id, t))
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    monkeypatch.setattr(frames, "extract_frame", fake_extract)
    monkeypatch.setattr(beats, "render",
                        lambda index, preset="default": {
                            "beats": [{"start": 0.0, "end": 20.0, "thumb": 8.5},
                                      {"start": 20.0, "end": 44.0, "thumb": 31.25}]})

    asyncio.run(frames.prewarm_beat_frames(7, "/film.mkv", _beats_index([])))
    assert taken == [(7, 8.5), (7, 31.25)]
    assert (frame_dir / "7_8.50.jpg").exists() and (frame_dir / "7_31.25.jpg").exists()


def test_prewarm_skips_a_cover_that_is_already_cached(frame_dir, monkeypatch):
    taken = []

    async def fake_extract(media_id, t, file_path, cached):
        taken.append(t)
        cached.write_bytes(b"\xff\xd8jpeg")
        return b"\xff\xd8jpeg"

    monkeypatch.setattr(frames, "extract_frame", fake_extract)
    monkeypatch.setattr(beats, "render",
                        lambda index, preset="default": {
                            "beats": [{"thumb": 8.5, "start": 0.0},
                                      {"thumb": 31.25, "start": 20.0}]})
    (frame_dir / "7_8.50.jpg").write_bytes(b"\xff\xd8old")

    asyncio.run(frames.prewarm_beat_frames(7, "/film.mkv", _beats_index([])))
    assert taken == [31.25]
    assert (frame_dir / "7_8.50.jpg").read_bytes() == b"\xff\xd8old"


def test_prewarm_stops_at_the_first_failure_and_does_not_raise(frame_dir, monkeypatch, capsys):
    taken = []

    async def broken(media_id, t, file_path, cached):
        taken.append(t)
        raise HTTPException(status_code=500, detail="Frame extraction failed")

    monkeypatch.setattr(frames, "extract_frame", broken)
    monkeypatch.setattr(beats, "render",
                        lambda index, preset="default": {
                            "beats": [{"thumb": 1.0, "start": 0.0},
                                      {"thumb": 2.0, "start": 20.0},
                                      {"thumb": 3.0, "start": 40.0}]})

    asyncio.run(frames.prewarm_beat_frames(7, "/film.mkv", _beats_index([])))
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

    monkeypatch.setattr(beats, "build_index", fake_build)
    monkeypatch.setattr(beats, "dump", lambda idx, path: None)
    monkeypatch.setattr(frames, "prewarm_beat_frames", failing_prewarm)
    monkeypatch.setattr(metrics, "met_inc", lambda *a, **k: None)
    monkeypatch.setattr(routes_beats, "BEAT_JOBS", {})
    monkeypatch.setattr(routes_beats, "BEAT_PROGRESS", {})
    monkeypatch.setattr(routes_beats, "BEAT_ACTIVE", None)
    monkeypatch.setattr(frames, "PREWARM_JOBS", set())

    asyncio.run(routes_beats.beat_build(9, "/film.mkv", None))
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]
    assert any(e["event"] == "beats.built" for e in events)
    assert not any(e["event"] == "beats.failed" for e in events)
