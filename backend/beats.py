"""Beat index: turn one film into a grid of tappable beats.

WHAT A BEAT IS
    A group of consecutive camera shots that belong to the same place and time.
    A cop drama has ~240 cuts in ten minutes; nobody wants 240 buttons. Grouped,
    the same episode gives 13-22 beats -- each one a location change or a pause
    in a conversation -- and "which part of the episode is this?" becomes a tap
    instead of a drag of the playhead. The drag is the single precision gesture
    in this app, so removing it is the point.

WHY THIS IS ONE FFMPEG CALL AND NO NEW DEPENDENCIES
    The prototype (scripts/beat_preview.py) used PySceneDetect + OpenCV + numpy
    to reach the same numbers: 16.7x realtime, 155 shots on a 11.5-minute 1080p
    episode. The shipped version gets the signals from ffmpeg itself, in a
    single decode pass, at ~30x realtime and with no bytes added to the image:
    ffmpeg's own scene score for the cuts, one 3 fps / 64x32 raw stream for the
    colour descriptors, blackdetect for fades, and silencedetect on the audio
    branch. Same episode, same threshold: 183 cuts against 155, and the merge
    step absorbs the difference because a beat is 20 seconds at minimum.

    Everything below is stdlib: the descriptors are 192 integers per shot and
    the merge is arithmetic over a few hundred of them. It imports nothing the
    image does not already have, so the tests need no ffmpeg either.

STORAGE
    An index is {shots, pauses, fades, lines} plus a fingerprint of the source.
    Beats are *derived* from it, not stored: switching granularity (fewer /
    default / more) re-merges the cached descriptors in milliseconds instead of
    decoding the film again.
"""

from __future__ import annotations

import json
import os
import re
import statistics
import subprocess
import tempfile
import time

INDEX_VERSION = 1

# ── tuning ────────────────────────────────────────────────────────────────
# Three presets, one monotonic threshold. Not constants somebody guessed:
# ROADMAP.md P2.5 records the contact-sheet review that picked this range.
PRESETS = {"fewer": 0.20, "default": 0.15, "more": 0.12}
MIN_BEAT = 30.0         # below this the merge splits a single room at every pause
MAX_BEAT = 150.0        # close a beat here even with no other signal
SCENE_THRESHOLD = 0.30  # ffmpeg scene score; 183 cuts on the measured episode
PAUSE_DB = -32          # silencedetect floor: -32 dB suits dialogue drama
PAUSE_MIN = 1.5         # seconds of silence that counts as a break
FADE_MIN = 0.4          # seconds of black that counts as a fade
SAMPLE_FPS = 3.0        # descriptor sampling rate
SAMPLE_W, SAMPLE_H = 160, 88   # matches scripts/beat_preview.py, so the
                               # contact-sheet review of the grouping still
                               # describes what ships
GRID = 8                # 8x8 cells of mean RGB over the sampled frame
_BYTES_PER_FRAME = SAMPLE_W * SAMPLE_H * 3
_CELL_W = SAMPLE_W // GRID
_CELL_H = SAMPLE_H // GRID
READ_CHUNK = 1 << 20

MAX_INDEX_AGE = 0       # indexes do not expire on their own; the cache prune does it

_SCENE_RE = re.compile(r"pts_time:\s*([\d.]+)")
_SILENCE_RE = re.compile(r"silence_start:\s*([\d.]+)")
_BLACK_RE = re.compile(r"black_start:\s*([\d.]+)")


# ── the single pass ───────────────────────────────────────────────────────

def scan_cmd(path: str) -> list[str]:
    """The one ffmpeg invocation: video decoded once, split three ways.

    Branch 1 -> small RGB frames on stdout (descriptors).
    Branch 2 -> scene score above threshold, timestamped in the log (cuts).
    Branch 3 -> blackdetect in the log (fades).
    The audio stream goes to a fourth, null output (pauses).

    The sampled frames go to stdout and everything else to stderr, so the
    caller reads both concurrently -- a pipe that is not drained while the
    other is being read is a deadlock, not a slow path.
    """
    split = (
        f"[0:v]split=3[v1][v2][v3];"
        f"[v1]fps={SAMPLE_FPS:g},scale={SAMPLE_W}:{SAMPLE_H},format=rgb24[s];"
        f"[v2]select='gt(scene,{SCENE_THRESHOLD:.2f})',metadata=print[m];"
        f"[v3]blackdetect=d={FADE_MIN:g}:pix_th=0.12[b]"
    )
    return [
        "ffmpeg", "-nostdin", "-v", "info", "-i", path,
        "-filter_complex", split,
        "-map", "[s]", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        "-map", "[m]", "-f", "null", "-",
        "-map", "[b]", "-f", "null", "-",
        "-map", "0:a:0?", "-af",
        f"silencedetect=noise={PAUSE_DB}dB:d={PAUSE_MIN:g}",
        "-f", "null", "-",
    ]


def parse_stderr(stderr: str) -> tuple[list[float], list[tuple[float, float]], list[tuple[float, float]]]:
    """Pull cut times, pauses and fades out of the ffmpeg log.

    Three separate regexes over one string rather than three processes: the
    cut branch prints `pts_time:` per selected frame, silencedetect prints
    `silence_start/end`, blackdetect prints `black_start/end`.
    """
    cuts = [float(t) for t in _SCENE_RE.findall(stderr)]
    ss = [float(t) for t in _SILENCE_RE.findall(stderr)]
    se = [float(t) for t in re.findall(r"silence_end:\s*([\d.]+)", stderr)]
    pauses = _pairs(ss, se)
    bs = [float(t) for t in _BLACK_RE.findall(stderr)]
    be = [float(t) for t in re.findall(r"black_end:\s*([\d.]+)", stderr)]
    fades = _pairs(bs, be)
    return cuts, pauses, fades


def _pairs(starts: list[float], ends: list[float]) -> list[tuple[float, float]]:
    """Zip starts with ends; an unterminated interval runs to the end of file."""
    out = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else 1e9
        out.append((s, max(s, e)))
    return out


def frame_grid(frame: bytes) -> bytes:
    """One 8x8 mean-RGB grid, 192 bytes (0-255), from one raw RGB frame.

    Slicing is the trick: `block[0::3]` is every red byte in the cell, so the
    mean is a C-speed `sum()` rather than a Python loop over pixels.
    """
    cells = bytearray()
    for gy in range(GRID):
        y0 = gy * _CELL_H
        for gx in range(GRID):
            x0 = gx * _CELL_W
            block = b"".join(
                frame[(y * SAMPLE_W + x0) * 3:(y * SAMPLE_W + x0 + _CELL_W) * 3]
                for y in range(y0, y0 + _CELL_H)
            )
            n = len(block) // 3 or 1
            cells.extend((sum(block[0::3]) // n,
                          sum(block[1::3]) // n,
                          sum(block[2::3]) // n))
    return bytes(cells)


def grids_from_stream(stream) -> list[bytes]:
    """One grid per sampled frame, computed while ffmpeg is still running.

    A two-hour film streams most of a gigabyte of raw frames through this pipe.
    Holding that to post-process would cost more than the decode, so each
    complete frame collapses to 192 bytes immediately and the raw bytes are
    dropped.
    """
    grids: list[bytes] = []
    buf = b""
    while True:
        chunk = stream.read(READ_CHUNK)
        if not chunk:
            break
        buf = buf + chunk if buf else chunk
        whole = len(buf) // _BYTES_PER_FRAME
        for i in range(whole):
            grids.append(frame_grid(buf[i * _BYTES_PER_FRAME:(i + 1) * _BYTES_PER_FRAME]))
        if whole:
            buf = buf[whole * _BYTES_PER_FRAME:]
    return grids



def sample_index(t: float, frames: int) -> int:
    """Which sampled frame to use for a shot that starts at t.

    Round up, not to nearest: the frame *before* a cut belongs to the shot that
    just ended, and a descriptor taken from it describes the wrong place.
    """
    if frames <= 0:
        return 0
    return min(frames - 1, max(0, int(t * SAMPLE_FPS + 0.999)))


def shots_from(cuts: list[float], duration: float, grids: list[bytes]) -> list[dict]:
    """Turn cut timestamps into shots, each with the descriptor of its first frame."""
    bounds = [0.0] + sorted(t for t in cuts if 0 < t < duration) + [duration]
    shots = []
    for s, e in zip(bounds, bounds[1:]):
        if e - s < 0.05:
            continue
        grid = grids[sample_index(s, len(grids))] if grids else b""
        shots.append({"s": round(s, 3), "e": round(e, 3), "grid": list(grid)})
    return shots


def scan(path: str, timeout: float | None = None) -> dict:
    """Run the single pass and return the raw signals. Blocking: call in a thread.

    stderr goes to a temp file rather than a pipe: both pipes would have to be
    drained concurrently or ffmpeg blocks writing a log nobody is reading.
    """
    started = time.time()
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(scan_cmd(path), stdout=subprocess.PIPE, stderr=err)
        try:
            grids = grids_from_stream(proc.stdout)
            returncode = proc.wait(timeout=timeout)
        finally:
            if proc.stdout:
                proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        err.seek(0)
        stderr = err.read().decode("utf-8", "replace")
    if returncode != 0:
        raise RuntimeError(f"ffmpeg scan failed ({returncode}): {stderr[-400:]}")
    cuts, pauses, fades = parse_stderr(stderr)
    duration = _probe_duration(path)
    return {
        "shots": shots_from(cuts, duration, grids),
        "pauses": pauses,
        "fades": fades,
        "duration": duration,
        "scan_seconds": round(time.time() - started, 1),
        "scene_threshold": SCENE_THRESHOLD,
    }


def _probe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True).stdout.strip()
    try:
        return float(out or 0.0)
    except ValueError:
        return 0.0


# ── grouping: the part that decides what a beat is ────────────────────────

def merge_beats(shots: list[dict], pauses, fades, threshold: float,
                min_beat: float = MIN_BEAT, max_beat: float = MAX_BEAT) -> list[dict]:
    """Greedy grouping against the running centroid of the current beat.

    Comparing each shot to the previous one asks "did the view change?", which
    is true at every cut. Comparing it to the centroid asks "has the place
    changed?", which is what a scene boundary actually is.

    A boundary is claimed when any of three cheap signals fires and the beat is
    already old enough to be worth a button: colour distance above threshold, a
    pause in the audio, or a fade. max_beat closes a beat that no signal ever
    closed.
    """
    if not shots:
        return []
    beats = []
    start = shots[0]["s"]
    first = 0
    acc = list(shots[0].get("grid") or [])
    count = 1

    for i in range(1, len(shots)):
        t = shots[i]["s"]
        held = t - start
        grid = shots[i].get("grid") or []
        visual = _centroid_distance(acc, count, grid)
        pause = any(s <= t + 0.4 and e >= t - 0.6 for s, e in pauses)
        fade = any(s <= t and e >= t - 0.5 for s, e in fades)
        why = None

        if held >= max_beat:
            why = "max"
        elif (visual > threshold or pause or fade) and held >= min_beat:
            why = "fade" if fade else ("pause" if pause and visual <= threshold else "vis")

        if why:
            beats.append(_beat(shots, first, i, start, t, why))
            start, first, count = t, i, 1
            acc = list(grid)
        else:
            if acc and grid:
                acc = [a + b for a, b in zip(acc, grid)]
            count += 1

    beats.append(_beat(shots, first, len(shots), start, shots[-1]["e"], "end"))
    return beats


def _centroid_distance(acc: list[int], count: int, grid: list[int]) -> float:
    """Mean absolute difference per channel, 0-1, between a centroid and a shot."""
    if not acc or not grid or len(acc) != len(grid):
        return 0.0
    return sum(abs(a / count - g) for a, g in zip(acc, grid)) / len(grid) / 255.0


def _beat(shots: list[dict], first: int, stop: int, start: float, end: float, why: str) -> dict:
    """Describe shots[first:stop] as one beat, with a cover timestamp."""
    mid = shots[min(len(shots) - 1, (first + stop - 1) // 2)]
    return {"start": round(start, 3), "end": round(end, 3),
            "shots": stop - first, "why": why,
            "thumb": round(mid["s"], 3), "line": ""}


def attach_lines(beats: list[dict], lines: list[tuple[float, str]]) -> None:
    """Caption each beat with the first subtitle line inside it."""
    for b in beats:
        for t, text in lines:
            if b["start"] <= t < b["end"]:
                b["line"] = text[:120]
                break


def render(index: dict, preset: str = "default") -> dict:
    """Re-merge a cached index at the requested granularity. No decode, no I/O."""
    threshold = PRESETS.get(preset, PRESETS["default"])
    beats = merge_beats(index.get("shots") or [], index.get("pauses") or [],
                        index.get("fades") or [], threshold)
    attach_lines(beats, [(t, text) for t, text in index.get("lines") or []])
    return {
        "preset": preset if preset in PRESETS else "default",
        "threshold": threshold,
        "beats": beats,
        "shots": len(index.get("shots") or []),
        "median": round(statistics.median([b["end"] - b["start"] for b in beats]), 1)
        if beats else 0.0,
    }


# ── the cached artifact ───────────────────────────────────────────────────

def build_index(media_id: int, path: str, lines: list[dict] | None = None) -> dict:
    """Scan a file and return the stored index dict. Blocking."""
    signals = scan(path)
    clock = _fingerprint(path)
    index = {
        "version": INDEX_VERSION,
        "media_id": media_id,
        "generated_at": int(time.time()),
        "source": clock,
        "duration": round(signals["duration"], 3),
        "scan_seconds": signals["scan_seconds"],
        "scene_threshold": signals["scene_threshold"],
        "shots": signals["shots"],
        "pauses": [[round(s, 3), round(e, 3)] for s, e in signals["pauses"]],
        "fades": [[round(s, 3), round(e, 3)] for s, e in signals["fades"]],
        "lines": [[round(e["start"], 3), e["text"][:120]] for e in (lines or [])],
    }
    return index


def _fingerprint(path: str) -> dict:
    """What makes an index stale: a different file, or the same file re-encoded."""
    try:
        st = os.stat(path)
        return {"size": st.st_size, "mtime": int(st.st_mtime)}
    except OSError:
        return {"size": 0, "mtime": 0}


def is_stale(index: dict, path: str) -> bool:
    """True when the cached index does not describe the file on disk now."""
    if not index or index.get("version") != INDEX_VERSION:
        return True
    return index.get("source") != _fingerprint(path)


def dump(index: dict, dest_path) -> None:
    """Write atomically: a killed build must never leave a half-written index."""
    tmp = f"{dest_path}.part"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(index, fh, separators=(",", ":"))
    os.replace(tmp, dest_path)


def load(index_path):
    """Read an index, or None if it is missing or unreadable."""
    try:
        with open(index_path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None
