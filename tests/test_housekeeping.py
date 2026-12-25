"""Housekeeping: the pruners, the daily loop and the boot/shutdown wiring.

Nothing here needs ffmpeg or Plex: these are filesystem sweeps and one context
manager, so they run against tmp_path in milliseconds.
"""

import asyncio
import os
import time

import config
import eventlog
import housekeeping
import main
import pytest
import quotes


def _age(path, seconds_ago=3600):
    t = time.time() - seconds_ago
    os.utime(path, (t, t))


# ── _prune_cache ───────────────────────────────────────────────────────────

def test_prune_cache_expires_old_frames_and_thumbs_only(monkeypatch, tmp_path):
    frames, thumbs, beats, vtts = (tmp_path / n for n in ("frames", "thumbs", "beats", "vtt"))
    for d in (frames, thumbs, beats, vtts):
        d.mkdir()
    old_frame, new_frame = frames / "old.jpg", frames / "new.jpg"
    old_frame.write_bytes(b"x")
    new_frame.write_bytes(b"x")
    _age(old_frame)
    old_thumb = thumbs / "old.jpg"
    old_thumb.write_bytes(b"x")
    _age(old_thumb)
    old_beat = beats / "old.json"
    old_beat.write_bytes(b"x")
    _age(old_beat)
    old_vtt = vtts / "1_10_100.vtt"
    old_vtt.write_bytes(b"x")
    _age(old_vtt)
    (frames / "a_directory").mkdir()                      # left alone

    monkeypatch.setattr(config, "FRAME_CACHE_DIR", frames)
    monkeypatch.setattr(config, "THUMB_CACHE_DIR", thumbs)
    monkeypatch.setattr(config, "BEAT_CACHE_DIR", beats)
    monkeypatch.setattr(config, "VTT_CACHE_DIR", vtts)

    assert housekeeping.prune_cache(max_age=60) == 4
    assert not old_frame.exists() and new_frame.exists()
    assert not old_thumb.exists() and not old_beat.exists()
    assert not old_vtt.exists()
    assert (frames / "a_directory").exists()


def test_prune_cache_survives_a_missing_directory(monkeypatch, tmp_path):
    missing = tmp_path / "nowhere"
    monkeypatch.setattr(config, "FRAME_CACHE_DIR", missing)
    monkeypatch.setattr(config, "THUMB_CACHE_DIR", missing)
    monkeypatch.setattr(config, "BEAT_CACHE_DIR", missing)
    monkeypatch.setattr(config, "VTT_CACHE_DIR", missing)
    assert housekeeping.prune_cache(max_age=60) == 0


# ── _prune_clips ───────────────────────────────────────────────────────────

def test_prune_clips_is_off_by_default(monkeypatch, tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    old = clips / "old.mp4"
    old.write_bytes(b"x")
    _age(old, 10**6)
    monkeypatch.setattr(config, "CLIPS_DIR", clips)
    assert housekeeping.prune_clips(max_age=0) == 0
    assert old.exists()


def test_prune_clips_deletes_old_exports_but_not_working_files(monkeypatch, tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    old_mp4, old_gif = clips / "old.mp4", clips / "old.gif"
    new_mp4 = clips / "new.mp4"
    part = clips / "working.mp4.part"
    hidden = clips / ".hidden.mp4"
    for f in (old_mp4, old_gif, new_mp4, part, hidden):
        f.write_bytes(b"x")
    for f in (old_mp4, old_gif, part, hidden):
        _age(f)

    monkeypatch.setattr(config, "CLIPS_DIR", clips)
    assert housekeeping.prune_clips(max_age=60) == 2
    assert not old_mp4.exists() and not old_gif.exists()
    assert new_mp4.exists() and part.exists() and hidden.exists()


# ── _prune_partials ────────────────────────────────────────────────────────

def test_prune_partials_sweeps_every_working_file_pattern(monkeypatch, tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    stale = [clips / n for n in
             ("a.mp4.part", ".seg1.mp4", ".concat_ab.txt", ".caption_x.mp4.srt")]
    for f in stale:
        f.write_bytes(b"x")
        _age(f)
    fresh = clips / "fresh.mp4.part"
    fresh.write_bytes(b"x")
    exported = clips / "exported.mp4"
    exported.write_bytes(b"x")
    _age(exported)

    monkeypatch.setattr(config, "CLIPS_DIR", clips)
    assert housekeeping.prune_partials(max_age=60) == 4
    assert all(not f.exists() for f in stale)
    assert fresh.exists() and exported.exists()


# ── the daily loop and the lifespan ────────────────────────────────────────

def test_cache_prune_loop_prunes_once_a_day_then_yields_to_cancel(monkeypatch):
    sleeps = []
    calls = {"n": 0}

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        calls["n"] += 1
        if calls["n"] > 1:
            raise asyncio.CancelledError

    pruned = []
    monkeypatch.setattr(housekeeping, "asyncio", type("A", (), {
        "sleep": staticmethod(fake_sleep),
        "to_thread": staticmethod(lambda fn, *a, **k: _immediate(fn, *a, **k)),
        "CancelledError": asyncio.CancelledError,
    }))
    monkeypatch.setattr(housekeeping, "prune_cache", lambda: pruned.append(1) or 0)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(housekeeping.cache_prune_loop())
    assert sleeps == [86400, 86400]
    assert pruned == [1]


async def _immediate(fn, *a, **k):
    return fn(*a, **k)


def test_lifespan_prunes_logs_and_starts_background_work(monkeypatch):
    events, started, stopped = [], [], []

    monkeypatch.setattr(housekeeping, "prune_cache", lambda: 2)
    monkeypatch.setattr(housekeeping, "prune_clips", lambda: 3)
    monkeypatch.setattr(housekeeping, "prune_partials", lambda age: 4)

    async def fake_loop():
        started.append("prune")

    async def fake_warm():
        started.append("warm")

    async def fake_shutdown(tasks):
        stopped.append(list(tasks))

    monkeypatch.setattr(housekeeping, "cache_prune_loop", fake_loop)
    monkeypatch.setattr(quotes, "warm_quote_index", fake_warm)
    monkeypatch.setattr(main, "shutdown_work", fake_shutdown)
    monkeypatch.setattr(eventlog, "log", lambda event, **kw: events.append((event, kw)))

    async def run():
        async with main.lifespan(main.app):
            pass

    asyncio.run(run())
    assert events == [
        ("cache.pruned", {"files": 2}),
        ("clips.pruned", {"clips": 3}),
        ("clips.swept_parts", {"parts": 4}),
    ]
    assert sorted(started) == ["prune", "warm"]
    assert len(stopped) == 1 and len(stopped[0]) == 2
