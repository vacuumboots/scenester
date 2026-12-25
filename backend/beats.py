"""Beat index: turn one film into a grid of tappable beats.

WHAT A BEAT IS
    A group of consecutive camera shots that belong to the same place and time.
    A cop drama has ~240 cuts in ten minutes; nobody wants 240 buttons. Grouped,
    the same episode gives 13-22 beats -- each one a location change or a pause
    in a conversation -- and "which part of the episode is this?" becomes a tap
    instead of a drag of the playhead. The drag is the single precision gesture
    in this app, so removing it is the point.

WHY THIS IS FFMPEG AND NO NEW DEPENDENCIES
    The prototype (scripts/beat_preview.py) used PySceneDetect + OpenCV + numpy
    to reach the same numbers: 16.7x realtime, 155 shots on a 11.5-minute 1080p
    episode. The shipped version gets the signals from ffmpeg itself and adds
    no bytes to the image: its own scene score for the cuts, a 3 fps / 160x88
    raw stream for the colour descriptors, blackdetect for fades, silencedetect
    on the audio for pauses. Same episode, same threshold: 182 cuts against
    155, and the merge absorbs the difference because a beat is 30 seconds at
    minimum.

    Three lean passes, not one wide one. Combining them into a single ffmpeg
    with three video outputs queued raw frames for all three at once and was
    killed by the container's 3 GB memory limit on the first 1080p film; one
    decode per video pass costs ~20s per ten minutes and holds only the frame
    the consumer is reading. Each pass reports its own progress from ffmpeg's
    `-progress` blocks, so a build can say "43%" instead of "busy".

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
import shutil
import statistics
import subprocess
import threading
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

_SCENE_RE = re.compile(r"pts_time:\s*([\d.]+)")
_SILENCE_RE = re.compile(r"silence_start:\s*([\d.]+)")
_BLACK_RE = re.compile(r"black_start:\s*([\d.]+)")


# ── the passes ────────────────────────────────────────────────────────────
# Three lean passes, not one wide one. The first version split the video three
# ways inside a single ffmpeg and queued raw frames for three outputs at once:
# on a 1080p film it was killed by the container's 3 GB cgroup limit after
# ~60s of media ("100 buffers queued in out_#0:0"), with ffmpeg at 2.7 GB RSS.
# One decode per video pass costs ~20s per ten minutes of film and removes the
# buffering entirely; the peak is now the frame the consumer is holding.

PASS_ORDER = ("cuts", "sample", "audio")
PASS_WEIGHTS = {"cuts": 0.45, "sample": 0.45, "audio": 0.10}

_PROGRESS = ("-nostats", "-progress", "pipe:2")

NICE_LEVEL = 10    # below interactive work; a scan is a background job
IDLE_IO_CLASS = "3"


def polite_prefix() -> list[str]:
    """`nice` and an idle I/O class for the scan children, where the tools exist.

    A scan decodes and reads the same spinners every frame seek reads, so it
    runs at reduced CPU priority and idle disk priority instead of beside a
    tap. Measured with it off on the host: while a 135-minute film scanned,
    load average sat at 11.83 on 4 cores and /api/frame p99 was 4.26 s against
    a p50 of 11 ms. Both tools are optional, so a slim image without one just
    drops that part of the prefix.
    """
    prefix: list[str] = []
    if shutil.which("nice"):
        prefix += ["nice", "-n", str(NICE_LEVEL)]
    if shutil.which("ionice"):
        prefix += ["ionice", "-c", IDLE_IO_CLASS]
    return prefix


def with_limits(cmd: list[str], threads: int | None = None) -> list[str]:
    """Wrap one pass command in the politeness prefix and an optional thread cap.

    `-threads` goes before `-i` because the decoder is where a scan spends its
    CPU; the filters and the null muxer are not the cost. A `threads` of None
    leaves ffmpeg's own choice, which is the unchanged default.
    """
    out = polite_prefix() + list(cmd)
    if threads:
        i = out.index("-i")
        out[i:i] = ["-threads", str(int(threads))]
    return out


# VAAPI decode for the two video passes, when there is a render node. F2 bench
# (scripts/bench_scan.py, a 641 s clip of Lady Battle Cop on plexy-1): base
# 63.5 s = 10.1x realtime, hwdec 40.1 s = 16.0x realtime, 1.58x faster, with
# byte-identical signals (56 shots and their grids, pauses, fades, the same 11
# merged beats). Decode only: the frames come back to system memory for the
# filters, so the 0.30 scene threshold and the 8x8 grids are computed exactly
# as before. The other two F2 experiments lost: scale=640 before select was
# identical but 0.92x (slower), and SAMPLE_FPS 2 changed the shots (10 beats
# instead of 11) for 0.97x.
VAAPI_DEVICE = "/dev/dri/renderD128"


def _hwdec_prefix() -> list[str]:
    """The VAAPI decode args to put before -i, or nothing when unavailable."""
    if os.environ.get("SCENESTER_DISABLE_VAAPI") == "1" \
            or os.environ.get("CLIPARR_DISABLE_VAAPI") == "1":
        return []
    if not os.path.exists(VAAPI_DEVICE):
        return []
    return ["-hwaccel", "vaapi", "-hwaccel_device", VAAPI_DEVICE]


def cuts_cmd(path: str) -> list[str]:
    """Scene score above threshold, timestamped per cut, in the log.

    blackdetect rides in the same filter chain: it is a pass-through filter, so
    the fades and the cuts come out of one decode with nothing buffered between
    them.
    """
    chain = (f"blackdetect=d={FADE_MIN:g}:pix_th=0.12,"
             f"select='gt(scene,{SCENE_THRESHOLD:.2f})',metadata=print")
    return ["ffmpeg", "-nostdin", "-v", "info", *_hwdec_prefix(), "-i", path,
            "-vf", chain, "-an", *_PROGRESS, "-f", "null", "-"]


def sample_cmd(path: str) -> list[str]:
    """Small RGB frames on stdout: the descriptors, one grid per sampled frame."""
    return ["ffmpeg", "-nostdin", "-v", "info", *_hwdec_prefix(), "-i", path,
            "-vf", f"fps={SAMPLE_FPS:g},scale={SAMPLE_W}:{SAMPLE_H},format=rgb24",
            "-an", *_PROGRESS, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]


def audio_cmd(path: str) -> list[str]:
    """Pauses, from the audio stream only. Silent films simply yield none."""
    return ["ffmpeg", "-nostdin", "-v", "info", "-i", path,
            "-map", "0:a:0?", "-af",
            f"silencedetect=noise={PAUSE_DB}dB:d={PAUSE_MIN:g}",
            *_PROGRESS, "-f", "null", "-"]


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


_PROGRESS_US_RE = re.compile(r"out_time_us=(\d+)")
_PROGRESS_MS_RE = re.compile(r"out_time_ms=(\d+)")


def progress_seconds(line: str) -> float | None:
    """Seconds encoded so far from one ffmpeg `-progress` line, or None.

    Shared by both pumps: the beat scan reads it to report how far through a
    pass it is, the clip encode to report how far through the clip. ffmpeg
    prints `out_time_us=` in microseconds; `out_time_ms=` is the same unit in
    practice on the builds we run, so it is read as a fallback and divided the
    same way. The final block prints `out_time_us=N/A`, which has no number and
    yields None rather than a guess.
    """
    m = _PROGRESS_US_RE.search(line) or _PROGRESS_MS_RE.search(line)
    return int(m.group(1)) / 1_000_000 if m else None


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
    for s, e in zip(bounds, bounds[1:], strict=False):
        if e - s < 0.05:
            continue
        grid = grids[sample_index(s, len(grids))] if grids else b""
        shots.append({"s": round(s, 3), "e": round(e, 3), "grid": list(grid)})
    return shots


def _run_pass(cmd: list[str], duration: float, on_fraction=None,
              want_frames: bool = False, timeout: float | None = None):
    """Run one ffmpeg pass, draining stderr on a thread.

    stderr carries both the signals (silencedetect / blackdetect / metadata)
    and the `-progress` blocks, so it is read line by line while the caller
    consumes stdout. Not draining it would block ffmpeg on a full pipe; reading
    it afterwards would report progress only once the pass was already over.
    """
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE if want_frames else subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    log: list[str] = []

    def _pump() -> None:
        if proc.stderr is None:
            return
        for raw in proc.stderr:
            text = raw.decode("utf-8", "replace")
            log.append(text)
            if on_fraction and duration > 0:
                secs = progress_seconds(text)
                if secs is None:
                    continue          # not a progress line, or the final N/A
                on_fraction(max(0.0, min(1.0, secs / duration)))

    pump = threading.Thread(target=_pump, daemon=True)
    pump.start()
    grids: list[bytes] = []
    try:
        if want_frames and proc.stdout is not None:
            grids = grids_from_stream(proc.stdout)
        returncode = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        returncode = proc.wait()
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
    pump.join(timeout=5)
    return returncode, "".join(log), grids


def scan(path: str, timeout: float | None = None, on_progress=None,
         threads: int | None = None) -> dict:
    """Run every pass and return the raw signals. Blocking: call in a thread.

    `on_progress(pct)` is called with 0-99 while it works and 100 at the end,
    so a two-minute build can say how far along it is instead of just "busy".
    `timeout` applies per pass, not to the whole scan. Every pass runs behind
    `with_limits`: niced with idle I/O class, and `threads` caps the decoder.
    """
    started = time.time()
    duration = _probe_duration(path)

    def reporter(step: str):
        def report(fraction: float) -> None:
            if on_progress is None:
                return
            done = sum(PASS_WEIGHTS[s] for s in PASS_ORDER[:PASS_ORDER.index(step)])
            on_progress(min(99, int((done + PASS_WEIGHTS[step] * fraction) * 100)))
        return report

    logs: list[str] = []

    returncode, log, _ = _run_pass(with_limits(cuts_cmd(path), threads), duration,
                                   reporter("cuts"), timeout=timeout)
    if returncode != 0:
        raise RuntimeError(f"ffmpeg cut detection failed ({returncode}): {log[-400:]}")
    logs.append(log)

    returncode, log, grids = _run_pass(with_limits(sample_cmd(path), threads), duration,
                                       reporter("sample"), want_frames=True,
                                       timeout=timeout)
    if returncode != 0:
        raise RuntimeError(f"ffmpeg frame sampling failed ({returncode}): {log[-400:]}")
    logs.append(log)

    # The pause pass is a refinement, not the point: a file that fails it still
    # yields a usable index, so its exit code is not fatal.
    _returncode, log, _ = _run_pass(with_limits(audio_cmd(path), threads), duration,
                                    reporter("audio"), timeout=timeout)
    logs.append(log)

    cuts, pauses, fades = parse_stderr("".join(logs))
    if on_progress is not None:
        on_progress(100)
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
                acc = [a + b for a, b in zip(acc, grid, strict=False)]
            count += 1

    beats.append(_beat(shots, first, len(shots), start, shots[-1]["e"], "end"))
    return beats


def _centroid_distance(acc: list[int], count: int, grid: list[int]) -> float:
    """Mean absolute difference per channel, 0-1, between a centroid and a shot."""
    if not acc or not grid or len(acc) != len(grid):
        return 0.0
    return sum(abs(a / count - g) for a, g in zip(acc, grid, strict=True)) / len(grid) / 255.0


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

def build_index(media_id: int, path: str, lines: list[dict] | None = None,
                on_progress=None, threads: int | None = None) -> dict:
    """Scan a file and return the stored index dict. Blocking."""
    signals = scan(path, on_progress=on_progress, threads=threads)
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
