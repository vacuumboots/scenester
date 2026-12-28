"""Tests for multi-range cuts (the `ranges` path of POST /api/clip).

The clip endpoint is async and spawns a background encode, so these tests
monkeypatch the two runners and assert on what the endpoint decided to do:
which runner was chosen, what filename it will serve, and which requests are
rejected before any ffmpeg starts.
"""

import asyncio

import clips
import config
import housekeeping
import naming
import pytest
import routes_clips
import state
from fastapi import HTTPException

META = {
    "media_id": 42,
    "title": "Pilot",
    "type": "episode",
    "show_title": "The Show",
    "season": 1,
    "episode": 2,
    "duration": 600_000,          # ms -> 600s
    "year": 2020,
    "subtitle_path": None,
}


@pytest.fixture
def media(tmp_path, monkeypatch):
    """A media file that exists on disk, with Plex metadata patched to it."""
    f = tmp_path / "episode.mkv"
    f.write_bytes(b"not really a video")
    meta = dict(META, file_path=str(f))
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path, raising=False)
    monkeypatch.setattr(clips, "prune_clip_jobs", lambda: None, raising=False)
    return meta


def _install(monkeypatch, meta, calls):
    async def fake_meta(_media_id):
        return meta

    async def fake_multi(filename, file_path, ranges, *a, **kw):
        calls.append(("multi", filename, list(ranges)))

    async def fake_single(filename, file_path, start_sec, duration, *a, **kw):
        calls.append(("single", filename, start_sec, duration))

    monkeypatch.setattr(state, "metadata", fake_meta)
    monkeypatch.setattr(clips, "run_ffmpeg_multi", fake_multi)
    monkeypatch.setattr(clips, "run_ffmpeg_clip", fake_single)


async def _start(req):
    """Run the endpoint and let the background task begin before returning."""
    result = await routes_clips.create_clip(req)
    await asyncio.sleep(0)
    return result


# ── _cut_tag ───────────────────────────────────────────────────────────────

def test_cut_tag_is_stable():
    a = naming.cut_tag([(1.0, 2.0), (5.0, 6.0)])
    b = naming.cut_tag([(1.0, 2.0), (5.0, 6.0)])
    assert a == b
    assert a.startswith("-cut2-")


def test_cut_tag_changes_with_selection():
    a = naming.cut_tag([(1.0, 2.0), (5.0, 6.0)])
    b = naming.cut_tag([(1.0, 2.0), (5.0, 9.0)])
    assert a != b


def test_cut_tag_is_order_sensitive():
    # Same ranges, different edit: the order is the cut, so the names differ.
    a = naming.cut_tag([(1.0, 2.0), (5.0, 6.0)])
    b = naming.cut_tag([(5.0, 6.0), (1.0, 2.0)])
    assert a != b


def test_cut_tag_counts_ranges():
    assert naming.cut_tag([(1.0, 2.0), (3.0, 4.0), (5.0, 6.0)]).startswith("-cut3-")


# ── Filename + dispatch ────────────────────────────────────────────────────

def test_multi_range_dispatches_to_multi_and_names_the_cut(media, monkeypatch):
    calls = []
    _install(monkeypatch, media, calls)
    req = routes_clips.ClipRequest(
        media_id=42,
        ranges=[routes_clips.ClipRange(start_sec=10, end_sec=14),
                routes_clips.ClipRange(start_sec=30, end_sec=33)],
    )
    result = asyncio.run(_start(req))

    assert calls and calls[0][0] == "multi"
    assert result["duration"] == pytest.approx(7.0)
    assert "-cut2-" in result["filename"]
    # Span in, span out: the name still tells you where the cut came from.
    assert result["filename"].startswith("The_Show_Pilot_2020_S01E02_42_10.0-33.0")


def test_single_range_has_no_cut_tag_and_names_the_encoder(media, monkeypatch):
    calls = []
    _install(monkeypatch, media, calls)
    req = routes_clips.ClipRequest(media_id=42, start_sec=10, end_sec=14)
    result = asyncio.run(_start(req))

    expected = naming.clip_basename(media, 10.0, 14.0, naming.encode_tag(False)) + ".mp4"
    assert result["filename"] == expected
    assert result["filename"].endswith("-q19.mp4")
    assert calls[0][0] == "single"


def test_one_element_ranges_list_still_uses_the_single_path(media, monkeypatch):
    calls = []
    _install(monkeypatch, media, calls)
    req = routes_clips.ClipRequest(
        media_id=42, ranges=[routes_clips.ClipRange(start_sec=10, end_sec=14)],
    )
    result = asyncio.run(_start(req))
    assert calls[0][0] == "single"
    assert "-cut" not in result["filename"]


def test_cut_end_clamps_to_runtime(media, monkeypatch):
    calls = []
    _install(monkeypatch, media, calls)
    req = routes_clips.ClipRequest(
        media_id=42,
        ranges=[routes_clips.ClipRange(start_sec=590, end_sec=900),
                routes_clips.ClipRange(start_sec=1, end_sec=3)],
    )
    result = asyncio.run(_start(req))
    assert calls[0][2] == [(590, 600.0), (1, 3)]
    assert result["duration"] == pytest.approx(12.0)


# ── Rejections ─────────────────────────────────────────────────────────────

def _expect_400(media, monkeypatch, req, match=None):
    _install(monkeypatch, media, [])
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes_clips.create_clip(req))
    assert exc.value.status_code == 400
    if match:
        assert match in exc.value.detail


def test_no_range_at_all_is_rejected(media, monkeypatch):
    _expect_400(media, monkeypatch, routes_clips.ClipRequest(media_id=42), "start_sec")


def test_too_many_ranges_is_rejected(media, monkeypatch):
    ranges = [routes_clips.ClipRange(start_sec=i, end_sec=i + 1)
              for i in range(clips.MAX_CUT_RANGES + 1)]
    _expect_400(media, monkeypatch, routes_clips.ClipRequest(media_id=42, ranges=ranges),
                "limited to")


def test_gif_cut_is_rejected(media, monkeypatch):
    req = routes_clips.ClipRequest(
        media_id=42, format="gif",
        ranges=[routes_clips.ClipRange(start_sec=1, end_sec=3),
                routes_clips.ClipRange(start_sec=5, end_sec=7)],
    )
    _expect_400(media, monkeypatch, req, "GIF")


def test_total_duration_cap_is_enforced(media, monkeypatch):
    # 2 ranges of 200s each is over the 300s ceiling.
    req = routes_clips.ClipRequest(
        media_id=42,
        ranges=[routes_clips.ClipRange(start_sec=0, end_sec=200),
                routes_clips.ClipRange(start_sec=250, end_sec=450)],
    )
    _expect_400(media, monkeypatch, req, "limit")


def test_range_past_end_of_media_is_rejected(media, monkeypatch):
    _expect_400(
        media, monkeypatch,
        routes_clips.ClipRequest(media_id=42, start_sec=601, end_sec=605),
        "past the end",
    )


def test_short_range_inside_a_cut_is_rejected(media, monkeypatch):
    req = routes_clips.ClipRequest(
        media_id=42,
        ranges=[routes_clips.ClipRange(start_sec=1, end_sec=5),
                routes_clips.ClipRange(start_sec=20, end_sec=20.1)],
    )
    _expect_400(media, monkeypatch, req)


def test_reversed_range_is_rejected(media, monkeypatch):
    _expect_400(media, monkeypatch,
                routes_clips.ClipRequest(media_id=42, start_sec=10, end_sec=5))


# ── Working-file hygiene ───────────────────────────────────────────────────

def test_prune_partials_sweeps_cut_working_files(tmp_path, monkeypatch):
    """A restart mid-cut must not leave segments in the clips dir forever."""
    import os
    import time

    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path, raising=False)
    stale = time.time() - 7200
    names = (".seg0_Anything.mp4", ".seg1_Anything.mp4.part",
             ".concat_Anything.mp4.txt", "Finished_Clip.mp4")
    for name in names:
        p = tmp_path / name
        p.write_bytes(b"x")
        os.utime(p, (stale, stale))

    removed = housekeeping.prune_partials(3600)

    assert removed == 3
    assert (tmp_path / "Finished_Clip.mp4").exists()
    assert not (tmp_path / ".seg0_Anything.mp4").exists()


# ── Audio track selection ──────────────────────────────────────────────────

DUAL = {
    "audio_tracks": [
        {"index": 0, "codec": "ac3", "channels": 2, "language": "Russian",
         "default": True, "selected": False},
        {"index": 1, "codec": "dts", "channels": 6, "language": "Persian",
         "default": False, "selected": True},
    ],
    "audio_track": 1,
}


def test_clip_defaults_to_the_track_plex_marks_selected(media, monkeypatch):
    """A dual-language file lists the dub first. Plex marks the intended track
    `selected`, and mapping a:0 exported the dub instead."""
    calls = []
    _install(monkeypatch, dict(media, **DUAL), calls)
    req = routes_clips.ClipRequest(media_id=42, start_sec=10, end_sec=14)
    result = asyncio.run(_start(req))

    assert calls and calls[0][0] == "single"
    assert result["filename"].endswith("-a1-q19.mp4")


def test_clip_takes_an_explicit_audio_track(media, monkeypatch):
    calls = []
    _install(monkeypatch, dict(media, **DUAL), calls)
    req = routes_clips.ClipRequest(media_id=42, start_sec=10, end_sec=14, audio_track=0)
    result = asyncio.run(_start(req))

    # Track 0 is omitted from the name (no -a0), so only the encoder token joins it.
    assert result["filename"] == "The_Show_Pilot_2020_S01E02_42_10.0-14.0-q19.mp4"


def test_clip_rejects_an_audio_track_that_does_not_exist(media, monkeypatch):
    calls = []
    _install(monkeypatch, dict(media, **DUAL), calls)
    req = routes_clips.ClipRequest(media_id=42, start_sec=10, end_sec=14, audio_track=4)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes_clips.create_clip(req))
    assert exc.value.status_code == 400
    assert "audio_track" in str(exc.value.detail)
    assert calls == []          # refused before any encode was queued


def test_clip_rejects_an_audio_track_on_a_silent_source(media, monkeypatch):
    calls = []
    _install(monkeypatch, dict(media, audio_tracks=[], audio_track=None), calls)
    req = routes_clips.ClipRequest(media_id=42, start_sec=10, end_sec=14, audio_track=0)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes_clips.create_clip(req))
    assert exc.value.status_code == 400


def test_clip_passes_no_track_through_for_a_silent_source(media, monkeypatch):
    """None reaches the runner, which maps -an; a silent film still clips."""
    seen = {}

    async def fake_meta(_media_id):
        return dict(media, audio_tracks=[], audio_track=None)

    async def fake_single(filename, file_path, start_sec, duration, *a, **kw):
        seen.update(kw)
        seen["filename"] = filename

    monkeypatch.setattr(config, "CLIPS_DIR", config.CLIPS_DIR, raising=False)
    monkeypatch.setattr(clips, "prune_clip_jobs", lambda: None, raising=False)
    monkeypatch.setattr(state, "metadata", fake_meta)
    monkeypatch.setattr(clips, "run_ffmpeg_clip", fake_single)

    req = routes_clips.ClipRequest(media_id=42, start_sec=10, end_sec=14)
    result = asyncio.run(_start(req))

    assert seen.get("audio_track") is None
    assert not result["filename"].endswith("-a0.mp4")
