"""The ffmpeg half of the beat scan, with a fake child process.

beats.scan, _run_pass and their log pump were untested because they spawn
ffmpeg. A FakePopen plays the stderr lines (and the raw frames) a real pass
would emit, so the progress callback, the timeout kill, the descriptor stream
and the failure path are all asserted without decoding a film.
"""

import io
import subprocess

import pytest

import beats

FRAME = beats.SAMPLE_W * beats.SAMPLE_H * 3


class FakePopen:
    """Just enough of subprocess.Popen for _run_pass and scan."""

    def __init__(self, cmd, stderr_lines=(), stdout=b"", returncode=0,
                 timeout_once=False, no_stdout=False):
        self.cmd = list(cmd)
        self.stderr = io.BytesIO("\n".join(stderr_lines).encode())
        self.stdout = None if no_stdout else io.BytesIO(stdout)
        self.returncode = returncode
        self.killed = False
        self._timeout_once = timeout_once
        self._first_wait = True

    def wait(self, timeout=None):
        if self._timeout_once and self._first_wait:
            self._first_wait = False
            raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=timeout)
        return self.returncode

    def kill(self):
        self.killed = True


# ── _run_pass ──────────────────────────────────────────────────────────────

def test_run_pass_turns_progress_blocks_into_fractions(monkeypatch):
    fractions = []
    fake = FakePopen(["ffmpeg"], stderr_lines=[
        "out_time_us=5000000", "out_time_us=10000000", "silence_start: 1.0",
    ], no_stdout=True)
    monkeypatch.setattr(beats.subprocess, "Popen", lambda *a, **k: fake)
    rc, log, grids = beats._run_pass(["ffmpeg"], duration=10.0,
                                     on_fraction=fractions.append)
    assert rc == 0 and grids == []
    assert fractions == [0.5, 1.0]
    assert "silence_start: 1.0" in log


def test_run_pass_kills_a_child_that_overruns_its_timeout(monkeypatch):
    fake = FakePopen(["ffmpeg"], returncode=-9, timeout_once=True, no_stdout=True)
    monkeypatch.setattr(beats.subprocess, "Popen", lambda *a, **k: fake)
    rc, _log, _grids = beats._run_pass(["ffmpeg"], duration=10.0, timeout=1)
    assert fake.killed is True
    assert rc == -9


def test_run_pass_collapses_a_raw_frame_stream_to_grids(monkeypatch):
    frames = b"\x10" * FRAME + b"\x20" * FRAME + b"\x30" * FRAME
    fake = FakePopen(["ffmpeg"], stdout=frames)
    monkeypatch.setattr(beats.subprocess, "Popen", lambda *a, **k: fake)
    _rc, _log, grids = beats._run_pass(["ffmpeg"], duration=10.0, want_frames=True)
    assert len(grids) == 3
    assert all(len(g) == beats.GRID * beats.GRID * 3 for g in grids)
    assert set(grids[1]) == {0x20}


# ── scan ───────────────────────────────────────────────────────────────────

def _factory(by_cmd):
    """Popen stand-in that answers from the command it is given."""
    def popen(cmd, **kwargs):
        for marker, fake in by_cmd.items():
            if marker in " ".join(cmd):
                return fake
        raise AssertionError(f"unexpected pass: {cmd}")
    return popen


def test_scan_runs_three_passes_and_returns_the_signals(monkeypatch):
    cuts = FakePopen(["ffmpeg"], stderr_lines=[
        "frame:1 pts_time:30.0", "black_start:12.0 black_end:13.0",
    ], no_stdout=True)
    sample = FakePopen(["ffmpeg"], stdout=b"\x40" * FRAME * 4)
    audio = FakePopen(["ffmpeg"], stderr_lines=[
        "silence_start: 5.0", "silence_end: 7.0",
    ], no_stdout=True)
    monkeypatch.setattr(beats, "_probe_duration", lambda _p: 60.0)
    monkeypatch.setattr(beats.subprocess, "Popen", _factory({
        "blackdetect": cuts, "rawvideo": sample, "silencedetect": audio,
    }))
    progress = []
    out = beats.scan("/media/film.mkv", on_progress=progress.append)

    assert out["duration"] == 60.0
    assert out["pauses"] == [(5.0, 7.0)]
    assert out["fades"] == [(12.0, 13.0)]
    assert [s["s"] for s in out["shots"]] == [0.0, 30.0]
    assert progress[-1] == 100 and progress == sorted(progress)


def test_scan_raises_when_the_cut_pass_fails(monkeypatch):
    failed = FakePopen(["ffmpeg"], stderr_lines=["Invalid data found"], returncode=1)
    monkeypatch.setattr(beats, "_probe_duration", lambda _p: 60.0)
    monkeypatch.setattr(beats.subprocess, "Popen", lambda *a, **k: failed)
    with pytest.raises(RuntimeError, match="cut detection failed"):
        beats.scan("/media/film.mkv")


def test_scan_survives_a_failed_audio_pass(monkeypatch):
    cuts = FakePopen(["ffmpeg"], returncode=0, no_stdout=True)
    sample = FakePopen(["ffmpeg"], returncode=0, no_stdout=True)
    audio = FakePopen(["ffmpeg"], returncode=1, no_stdout=True)
    monkeypatch.setattr(beats, "_probe_duration", lambda _p: 30.0)
    monkeypatch.setattr(beats.subprocess, "Popen", _factory({
        "blackdetect": cuts, "rawvideo": sample, "silencedetect": audio,
    }))
    out = beats.scan("/media/film.mkv")
    assert out["pauses"] == [] and len(out["shots"]) == 1


# ── build_index ────────────────────────────────────────────────────────────

def test_build_index_wraps_the_scan_into_the_stored_shape(monkeypatch, tmp_path):
    film = tmp_path / "film.mkv"
    film.write_bytes(b"video")

    def fake_scan(path, on_progress=None, threads=None):
        if on_progress:
            on_progress(100)
        return {"shots": [{"s": 0.0, "e": 30.0, "grid": [1] * 192}],
                "pauses": [(5.0, 7.0)], "fades": [], "duration": 30.0,
                "scan_seconds": 1.5, "scene_threshold": 0.3}

    monkeypatch.setattr(beats, "scan", fake_scan)
    index = beats.build_index(1, str(film), lines=[{"start": 1.234, "text": "Hello"}],
                              threads=2)
    assert index["media_id"] == 1
    assert index["source"] == {"size": 5, "mtime": index["source"]["mtime"]}
    assert index["pauses"] == [[5.0, 7.0]]
    assert index["lines"] == [[1.234, "Hello"]]
    assert index["scan_seconds"] == 1.5
