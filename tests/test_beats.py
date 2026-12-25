"""Tests for the beat index (backend/beats.py) and its API.

Two halves, deliberately:

- The signal parsing and the grouping are pure functions over numbers, so they
  are tested with synthetic shots and a captured ffmpeg log. No ffmpeg, no
  video file, no decode: a boundary that fires when it should not is a bug in
  the arithmetic, not in the encoder.
- The endpoints are tested with the scan monkeypatched, because what the API
  has to get right is the state machine (none -> building -> ready, 409 on a
  duplicate, stale index reported as none), not the film.
"""

import asyncio
import json

import beats
import config
import pytest
import routes_beats
import state
from fastapi import HTTPException

LOG = """\
frame:12 pts:1234 pts_time:49.36
silence_start: 12.5
silence_end: 14.1 | silence_duration: 1.6
frame:40 pts:4112 pts_time:164.48
black_start:152.0 black_end:153.2 black_duration:1.2
silence_start: 600.0
"""


def flat(value, cells=beats.GRID * beats.GRID):
    """A descriptor of one repeated RGB triple."""
    return [value] * (cells * 3)


def shot(start, end, value):
    return {"s": start, "e": end, "grid": flat(value)}


# ── parsing the single ffmpeg pass ─────────────────────────────────────────

def test_parse_stderr_pulls_three_signals():
    cuts, pauses, fades = beats.parse_stderr(LOG)
    assert cuts == [49.36, 164.48]
    assert pauses == [(12.5, 14.1), (600.0, 1e9)]
    assert fades == [(152.0, 153.2)]


def test_parse_stderr_on_a_log_with_no_signals():
    assert beats.parse_stderr("everything is fine\n") == ([], [], [])


def test_pass_commands_are_separate_invocations():
    """Each pass is its own ffmpeg: three outputs at once queued raw frames and
    was OOM-killed by the container's memory limit."""
    cuts = beats.cuts_cmd("/media/film.mkv")
    sample = beats.sample_cmd("/media/film.mkv")
    audio = beats.audio_cmd("/media/film.mkv")
    for cmd in (cuts, sample, audio):
        assert cmd[0] == "ffmpeg"
        assert any("film.mkv" in part for part in cmd)
        assert "-filter_complex" not in cmd
        assert "-progress" in cmd
    # the two log-only signals share one decode; blackdetect passes frames on
    assert any("blackdetect" in part for part in cuts)
    assert any("metadata=print" in part for part in cuts)
    # raw frames are the only output that goes to a pipe
    assert sample[sample.index("-f") + 1] == "rawvideo"
    assert "0:a:0?" in audio


def test_scan_commands_run_behind_nice_and_idle_io(monkeypatch):
    """A scan is a background job reading the same spinners a frame seek does,
    so it runs at reduced CPU priority and idle I/O class rather than beside
    interactive work. Measured with it off: host load 11.83 on 4 cores and
    /api/frame p99 4.26 s while a 135-minute film scanned."""
    monkeypatch.setattr(beats.shutil, "which", lambda name: "/usr/bin/" + name)
    cmd = beats.with_limits(beats.cuts_cmd("/media/film.mkv"))
    assert cmd[:6] == ["nice", "-n", "10", "ionice", "-c", "3"]
    assert cmd[6] == "ffmpeg"


def test_missing_wrapper_tools_only_drop_that_part(monkeypatch):
    monkeypatch.setattr(beats.shutil, "which",
                        lambda name: None if name == "ionice" else "/usr/bin/nice")
    cmd = beats.with_limits(beats.cuts_cmd("/media/film.mkv"))
    assert cmd[:3] == ["nice", "-n", "10"]
    assert cmd[3] == "ffmpeg"
    assert "ionice" not in cmd

    monkeypatch.setattr(beats.shutil, "which", lambda name: None)
    assert beats.with_limits(beats.cuts_cmd("/x.mkv"))[0] == "ffmpeg"


def test_thread_cap_goes_before_the_input(monkeypatch):
    """The decoder is where a scan spends its CPU, so -threads must precede -i."""
    monkeypatch.setattr(beats.shutil, "which", lambda name: None)
    cmd = beats.with_limits(beats.sample_cmd("/x.mkv"), threads=2)
    assert cmd[cmd.index("-threads") + 1] == "2"
    assert cmd.index("-threads") < cmd.index("-i")
    # Unset means unchanged: ffmpeg chooses, as before.
    assert "-threads" not in beats.with_limits(beats.sample_cmd("/x.mkv"))


def test_scan_limits_every_pass(monkeypatch):
    seen = []

    def fake_run(cmd, duration, on_fraction=None, want_frames=False, timeout=None):
        seen.append(cmd)
        return 0, "", []

    monkeypatch.setattr(beats, "_probe_duration", lambda _p: 60.0)
    monkeypatch.setattr(beats, "_run_pass", fake_run)
    beats.scan("/media/film.mkv", threads=4)
    assert len(seen) == 3
    for cmd in seen:
        assert "-threads" in cmd
        assert cmd.index("-threads") < cmd.index("-i")


def test_scan_reports_progress_and_never_goes_backwards():
    """The reporter is a pure function of the pass weights and the fraction."""
    script = beats.PASS_WEIGHTS

    def pct(step, frac):
        order = beats.PASS_ORDER
        done = sum(script[s] for s in order[:order.index(step)])
        return min(99, int((done + script[step] * frac) * 100))

    assert pct("cuts", 0.0) == 0
    assert pct("cuts", 1.0) > pct("cuts", 0.5)
    assert pct("sample", 0.0) >= pct("cuts", 1.0) - 1     # no backwards step
    assert pct("audio", 1.0) == 99


def test_frame_grid_means_each_cell():
    frame = bytes([10, 20, 30]) * (beats.SAMPLE_W * beats.SAMPLE_H)
    grid = beats.frame_grid(frame)
    assert len(grid) == beats.GRID * beats.GRID * 3
    assert set(grid[0::3]) == {10}
    assert set(grid[1::3]) == {20}
    assert set(grid[2::3]) == {30}


def test_frame_grid_distinguishes_left_from_right():
    row = bytes([0, 0, 0]) * (beats.SAMPLE_W // 2) + bytes([255, 255, 255]) * (beats.SAMPLE_W // 2)
    grid = beats.frame_grid(row * beats.SAMPLE_H)
    left = grid[0]                     # first cell, first row
    right = grid[(beats.GRID - 1) * 3]  # last cell of the first row
    assert left < 10 and right > 245


def test_sample_index_rounds_forward_and_clamps():
    # a cut at 1.0s with 3 fps sampling must use frame 3 (t=1.0), not frame 2
    assert beats.sample_index(1.0, 100) == 3
    assert beats.sample_index(1.01, 100) == 4   # the next frame is the first of the shot
    assert beats.sample_index(-5, 100) == 0
    assert beats.sample_index(999, 100) == 99
    assert beats.sample_index(5, 0) == 0


def test_shots_from_covers_the_whole_file():
    grids = [bytes([1] * 192)] * 300
    shots = beats.shots_from([10.0, 20.0], 30.0, grids)
    assert [s["s"] for s in shots] == [0.0, 10.0, 20.0]
    assert [s["e"] for s in shots] == [10.0, 20.0, 30.0]


def test_shots_from_ignores_zero_length_shots():
    shots = beats.shots_from([10.0, 10.0, 10.02], 20.0, [b""] * 10)
    assert len(shots) == 2          # 10.02 is real; the duplicate 10.0 is not


# ── grouping ───────────────────────────────────────────────────────────────

def test_merge_one_place_is_one_beat():
    shots = [shot(t, t + 5, 100) for t in range(0, 20, 5)]
    out = beats.merge_beats(shots, [], [], threshold=0.15)
    assert len(out) == 1
    assert out[0]["why"] == "end"
    assert out[0]["start"] == 0 and out[0]["end"] == 20


def test_merge_breaks_when_the_place_changes():
    shots = [shot(0, 15, 0), shot(15, 30, 0), shot(30, 45, 255), shot(45, 60, 255)]
    out = beats.merge_beats(shots, [], [], threshold=0.15)
    assert [(b["start"], b["end"]) for b in out] == [(0, 30), (30, 60)]
    assert out[0]["why"] == "vis"


def test_merge_holds_a_boundary_until_min_beat():
    # the colour flips at 10s, but a beat must be at least 30s
    shots = [shot(0, 10, 0), shot(10, 20, 255), shot(20, 40, 0)]
    out = beats.merge_beats(shots, [], [], threshold=0.15, min_beat=30)
    assert len(out) == 1


def test_merge_closes_on_a_pause():
    shots = [shot(0, 20, 100), shot(20, 40, 100), shot(40, 60, 100)]
    out = beats.merge_beats(shots, [(20.0, 22.0)], [], threshold=0.15, min_beat=15)
    assert [(b["start"], b["why"]) for b in out] == [(0, "pause"), (20, "end")]
    assert out[-1]["end"] == 60


def test_merge_reports_a_fade_even_when_colour_also_moved():
    shots = [shot(0, 25, 0), shot(25, 60, 255)]
    out = beats.merge_beats(shots, [], [(25.0, 26.0)], threshold=0.15, min_beat=15)
    assert out[0]["why"] == "fade"


def test_merge_caps_a_beat_with_no_signal():
    shots = [shot(t, t + 10, 50) for t in range(0, 100, 10)]
    out = beats.merge_beats(shots, [], [], threshold=0.15, min_beat=30, max_beat=40)
    assert all(b["end"] - b["start"] <= 40 for b in out)
    assert sum(1 for b in out if b["why"] == "max") == 2


def test_merge_thresholds_are_monotonic():
    """Higher importance of 'a place changed' can only make fewer, longer beats."""
    values = [0, 0, 0, 60, 60, 0, 90, 0, 0, 120, 120, 0]
    shots = [shot(i * 10, i * 10 + 10, v) for i, v in enumerate(values)]
    counts = [len(beats.merge_beats(shots, [], [], threshold=t))
              for t in (0.12, 0.15, 0.20)]
    assert counts[0] >= counts[1] >= counts[2]


def test_merge_of_nothing_is_no_beats():
    assert beats.merge_beats([], [], [], 0.15) == []


def test_attach_lines_takes_the_first_line_inside_the_beat():
    out = [{"start": 10.0, "end": 30.0, "line": ""}, {"start": 30.0, "end": 50.0, "line": ""}]
    beats.attach_lines(out, [(5.0, "before"), (12.0, "first"), (13.0, "second")])
    assert out[0]["line"] == "first"
    assert out[1]["line"] == ""


# ── the cached index ───────────────────────────────────────────────────────

def test_index_roundtrip_and_render(tmp_path):
    index = {"version": beats.INDEX_VERSION, "media_id": 7,
             "shots": [shot(0, 30, 10), shot(30, 60, 240)],
             "pauses": [], "fades": [], "lines": [[5.0, "Hello"]],
             "duration": 60.0, "scan_seconds": 1.0, "source": {}}
    dest = tmp_path / "7.json"
    beats.dump(index, dest)
    loaded = beats.load(dest)
    assert loaded["shots"] == index["shots"]
    assert not (tmp_path / "7.json.part").exists()   # atomic, no leftovers

    out = beats.render(loaded, "default")
    assert out["preset"] == "default"
    assert len(out["beats"]) == 2
    assert out["beats"][0]["line"] == "Hello"
    assert out["median"] == 30.0


def test_render_unknown_preset_falls_back_to_default(tmp_path):
    index = {"version": beats.INDEX_VERSION, "shots": [shot(0, 30, 10)],
             "pauses": [], "fades": [], "lines": []}
    assert beats.render(index, "nonsense")["preset"] == "default"


def test_is_stale_when_the_file_changed(tmp_path):
    f = tmp_path / "film.mkv"
    f.write_bytes(b"one")
    index = {"version": beats.INDEX_VERSION, "source": beats._fingerprint(str(f))}
    assert not beats.is_stale(index, str(f))

    f.write_bytes(b"one but re-encoded")
    assert beats.is_stale(index, str(f))


def test_is_stale_across_index_versions(tmp_path):
    f = tmp_path / "film.mkv"
    f.write_bytes(b"x")
    index = {"version": beats.INDEX_VERSION + 1, "source": beats._fingerprint(str(f))}
    assert beats.is_stale(index, str(f))


def test_is_stale_for_a_missing_file(tmp_path):
    index = {"version": beats.INDEX_VERSION, "source": {"size": 3, "mtime": 1}}
    assert beats.is_stale(index, str(tmp_path / "gone.mkv"))


# ── the endpoints ──────────────────────────────────────────────────────────

@pytest.fixture
def env(tmp_path, monkeypatch):
    """Media on disk, cache redirected to tmp_path, scan replaced by a stub."""
    media = tmp_path / "film.mkv"
    media.write_bytes(b"pretend video")
    meta = {"media_id": 11, "title": "Film", "file_path": str(media),
            "duration": 60_000, "subtitle_path": None}

    monkeypatch.setattr(config, "BEAT_CACHE_DIR", tmp_path / "beats")
    (tmp_path / "beats").mkdir()

    async def fake_meta(_media_id):
        return meta

    calls = {"n": 0}

    def fake_build(media_id, path, lines=None, on_progress=None, threads=None):
        calls["n"] += 1
        calls["threads"] = threads
        if on_progress:
            on_progress(50)
        return {"version": beats.INDEX_VERSION, "media_id": media_id,
                "shots": [shot(0, 30, 10), shot(30, 60, 240)],
                "pauses": [], "fades": [], "lines": [],
                "duration": 60.0, "scan_seconds": 2.5,
                "source": beats._fingerprint(path),
                "generated_at": 1700000000}

    monkeypatch.setattr(state, "metadata", fake_meta)
    monkeypatch.setattr(beats, "build_index", fake_build)
    monkeypatch.setattr(routes_beats, "BEAT_JOBS", {})
    monkeypatch.setattr(routes_beats, "BEAT_PROGRESS", {})
    monkeypatch.setattr(routes_beats, "BEAT_ACTIVE", None)
    return meta, calls


async def _drain(turns=5):
    """Let the background build task run to completion in the current loop.

    The build runs in a worker thread, so yielding the loop is not enough:
    await the tracked task itself.
    """
    task = routes_beats.BEAT_JOBS.get(11)
    if task is not None:
        await task
    for _ in range(turns):
        await asyncio.sleep(0)


def _body(response):
    """POST returns a JSONResponse (202) or a dict (200); read either."""
    if hasattr(response, "body"):
        return json.loads(response.body)
    return response


async def _async(value):
    return value


def test_get_beats_before_any_index(env):
    out = asyncio.run(routes_beats.get_beats(11))
    assert out["status"] == "none"
    assert out["beats"] == []
    assert out["progress"] == 0
    assert set(out["presets"]) == set(beats.PRESETS)


def test_progress_is_reported_while_building(env):
    """A poll during a build says how far along it is, not just 'busy'."""
    routes_beats.BEAT_JOBS[11] = object()
    routes_beats.BEAT_PROGRESS[11] = 42
    out = asyncio.run(routes_beats.get_beats(11))
    assert out["status"] == "building"
    assert out["progress"] == 42


def test_post_then_get_is_ready(env):
    _meta, calls = env

    async def scenario():
        started = await routes_beats.build_beats(11)
        await _drain()
        return started, await routes_beats.get_beats(11)

    started, out = asyncio.run(scenario())
    assert started.status_code == 202
    assert _body(started)["status"] == "building"
    assert out["status"] == "ready"
    assert len(out["beats"]) == 2
    assert out["shots"] == 2
    assert calls["n"] == 1
    # Unset SCENESTER_BEAT_FFMPEG_THREADS leaves ffmpeg's own thread choice.
    assert calls["threads"] is None


def test_post_when_already_indexed_does_not_rescan(env):
    _meta, calls = env

    async def scenario():
        await routes_beats.build_beats(11)
        await _drain()
        return await routes_beats.build_beats(11)

    assert _body(asyncio.run(scenario()))["status"] == "ready"
    assert calls["n"] == 1


def test_duplicate_post_is_a_conflict(env):
    # the registry is what the endpoint checks; a live task is not required
    routes_beats.BEAT_JOBS[11] = object()
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes_beats.build_beats(11))
    assert exc.value.status_code == 409


def test_stale_index_reports_none(env, tmp_path):
    meta, _calls = env

    async def scenario():
        await routes_beats.build_beats(11)
        await _drain()
        with open(meta["file_path"], "ab") as fh:
            fh.write(b"more bytes")        # the source changed under the index
        return await routes_beats.get_beats(11)

    assert asyncio.run(scenario())["status"] == "none"


def test_preset_is_served_without_a_rescan(env):
    _meta, calls = env

    async def scenario():
        await routes_beats.build_beats(11)
        await _drain()
        return (await routes_beats.get_beats(11, preset="fewer"),
                await routes_beats.get_beats(11, preset="more"))

    fewer, more = asyncio.run(scenario())
    assert fewer["preset"] == "fewer" and more["preset"] == "more"
    assert len(fewer["beats"]) <= len(more["beats"])
    assert calls["n"] == 1


def test_get_beats_for_unknown_media_is_404(env, monkeypatch):
    async def missing(_media_id):
        raise ValueError("unknown media")

    monkeypatch.setattr(state, "metadata", missing)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes_beats.get_beats(999))
    assert exc.value.status_code == 404


def test_build_refuses_a_file_that_is_not_on_disk(env, monkeypatch):
    meta, _calls = env
    monkeypatch.setattr(state, "metadata", lambda *_: _async({**meta, "file_path": "/nope.mkv"}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes_beats.build_beats(11))
    assert exc.value.status_code == 404


def test_index_file_lands_in_the_cache_dir(env, tmp_path):
    async def scenario():
        await routes_beats.build_beats(11)
        await _drain()

    asyncio.run(scenario())
    written = tmp_path / "beats" / "11.json"
    assert written.exists()
    assert json.loads(written.read_text())["media_id"] == 11


def test_a_queued_scan_says_so(env):
    """Scans are serialised, so a waiting film must not read as a 0% working one."""
    routes_beats.BEAT_JOBS[11] = object()
    routes_beats.BEAT_JOBS[12] = object()
    routes_beats.BEAT_PROGRESS[12] = 37
    routes_beats.BEAT_ACTIVE = 12          # 12 holds the slot; 11 is behind it

    queued = asyncio.run(routes_beats.get_beats(11))
    working = asyncio.run(routes_beats.get_beats(12))

    assert queued["status"] == "building" and queued["queued"] is True
    assert working["status"] == "building" and working["queued"] is False
    assert working["progress"] == 37


def test_jobs_reports_cached_ids_and_live_scans(env, tmp_path):
    (tmp_path / "beats" / "42.json").write_text("{}")
    (tmp_path / "beats" / "not-an-id.json").write_text("{}")
    routes_beats.BEAT_JOBS[11] = object()
    routes_beats.BEAT_JOBS[12] = object()
    routes_beats.BEAT_PROGRESS[12] = 55
    routes_beats.BEAT_ACTIVE = 12

    out = asyncio.run(routes_beats.beat_jobs())

    assert out["indexed"] == [42]
    jobs = {j["media_id"]: j for j in out["jobs"]}
    assert jobs[11]["queued"] is True and jobs[11]["progress"] == 0
    assert jobs[12]["queued"] is False and jobs[12]["progress"] == 55


def test_finishing_a_scan_releases_the_slot(env):
    async def scenario():
        await routes_beats.build_beats(11)
        await _drain()

    asyncio.run(scenario())
    assert routes_beats.BEAT_ACTIVE is None


def test_jobs_route_is_declared_before_the_media_id_route():
    """FastAPI matches in declaration order: `/api/beats/jobs` must not be
    swallowed by `/api/beats/{media_id}` and 422 on the int conversion."""
    paths = [getattr(r, "path", "") for r in routes_beats.router.routes]
    assert paths.index("/api/beats/jobs") < paths.index("/api/beats/{media_id}")
