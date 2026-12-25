"""
Frame extraction into the disk cache, and the beat-cover prewarm.

One ffmpeg per (media, t) through a single-flight task, bounded by FRAME_SEM.
Requests and the prewarm share the same semaphore, so an interactive frame
only ever waits behind one prewarm slot.
"""

import asyncio
import time
from pathlib import Path

import beats
import config
import eventlog
import metrics
import state
from fastapi import HTTPException

FRAME_SEM = asyncio.Semaphore(config.FRAME_CONCURRENCY)

# One in-flight extraction per cache filename. The strip and the beat panel ask
# for the same cover frames at once (a cold beat panel is ~70 seeks in flight),
# so a second request for a (media, t) that is already extracting awaits the
# first one's task instead of spawning a duplicate ffmpeg and throwing one
# result away.
FRAME_INFLIGHT: dict[str, asyncio.Task] = {}


def frame_cache_path(media_id: int, t: float) -> Path:
    """The cache file one (media, timestamp) frame lives in.

    One rule, so the route and the background beat prewarm cannot disagree
    about the key: both format the same float with the same precision.
    """
    return state.cache_path(config.FRAME_CACHE_DIR, f"{media_id}_{t:.2f}.jpg")


async def extract_frame(media_id: int, t: float, file_path: str,
                         cached: Path) -> bytes:
    """Run one ffmpeg frame extraction, write the cache file, return the JPEG.

    Raises HTTPException on failure: the route turns that into a status, the
    prewarm catches it and stops.
    """
    metrics.met_inc(metrics.MET_CACHE, ("frame", "miss"))
    eventlog.log("frame.spawn", media_id=media_id, t=round(t, 2))
    # Fast-seek to timestamp, extract one frame as JPEG (scaled for preview)
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(t),
        "-i", file_path,
        "-vframes", "1",
        "-vf", f"scale={config.FRAME_WIDTH}:-1",
        "-q:v", "4",
        "-f", "image2pipe",
        "-",
    ]

    started = time.perf_counter()
    async with FRAME_SEM:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), config.FRAME_TIMEOUT)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            metrics.met_inc(metrics.MET_FRAME_TOTAL, "timeout")
            raise HTTPException(status_code=504, detail="Frame extraction timed out")

    if proc.returncode != 0 or not stdout:
        metrics.met_inc(metrics.MET_FRAME_TOTAL, "error")
        raise HTTPException(status_code=500, detail="Frame extraction failed")

    metrics.MET_FRAME_S.observe(time.perf_counter() - started)
    metrics.met_inc(metrics.MET_FRAME_TOTAL, "ok")

    try:
        cached.write_bytes(stdout)
    except OSError:
        pass  # cache is best-effort

    return stdout


async def _frame_task(name: str, media_id: int, t: float, file_path: str,
                      cached: Path) -> bytes:
    """`extract_frame` that also owns the single-flight slot for its name."""
    try:
        return await extract_frame(media_id, t, file_path, cached)
    finally:
        FRAME_INFLIGHT.pop(name, None)


async def frame_bytes(media_id: int, t: float, file_path: str,
                       cached: Path) -> bytes:
    """The JPEG for one (media, timestamp), extracting at most once at a time.

    The first caller spawns ffmpeg; everybody asking for the same cache name
    awaits that task. `shield` so a client that walks away mid-request does not
    cancel an extraction another caller (or the prewarm) is waiting on.
    """
    name = cached.name
    task = FRAME_INFLIGHT.get(name)
    if task is None:
        task = asyncio.create_task(
            _frame_task(name, media_id, t, file_path, cached))
        FRAME_INFLIGHT[name] = task
    else:
        metrics.met_inc(metrics.MET_CACHE, ("frame", "coalesced"))
    return await asyncio.shield(task)


# A built index leaves the beat panel cold: its rows ask for one cover frame
# each (the `thumb` timestamp in every beat), and on a fresh build none of them
# is cached. Warming them in the background, one at a time and inside the same
# FRAME_SEM as a request, means the panel's second open is all cache hits while
# an interactive request only ever waits behind one prewarm slot.
PREWARM_JOBS: set[asyncio.Task] = set()
PREWARM_SEM = asyncio.Semaphore(1)


async def prewarm_beat_frames(media_id: int, file_path: str,
                               index: dict) -> None:
    """Extract a film's beat cover frames into the frame cache, sequentially.

    Best-effort by construction: it runs as its own task, every failure is
    logged and swallowed, and the first failed extraction ends the run instead
    of hammering a broken path for a hundred more frames. Frames already on disk
    are skipped, so re-running after a restart costs nothing.
    """
    warmed = cached_hits = 0
    try:
        async with PREWARM_SEM:
            beat_list = beats.render(index, "default")["beats"]
            for b in beat_list:
                t = float(b.get("thumb") or b.get("start") or 0.0)
                path = frame_cache_path(media_id, t)
                if path.exists():
                    cached_hits += 1
                    continue
                try:
                    await frame_bytes(media_id, t, file_path, path)
                    warmed += 1
                except Exception as e:
                    eventlog.log("frames.prewarm_stopped", level="warning",
                        media_id=media_id, t=round(t, 2),
                        warmed=warmed, error=str(e))
                    return
            eventlog.log("frames.prewarmed", media_id=media_id, beats=len(beat_list),
                warmed=warmed, cached=cached_hits)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        eventlog.log("frames.prewarm_failed", level="warning", media_id=media_id,
            error=str(e))


def schedule_prewarm(media_id: int, file_path: str, index: dict) -> None:
    """Warm a finished build's cover frames in its own task, off the build."""
    warm = asyncio.create_task(prewarm_beat_frames(media_id, file_path, index))
    PREWARM_JOBS.add(warm)
    warm.add_done_callback(PREWARM_JOBS.discard)


def pending_tasks() -> list:
    """Prewarm tasks a shutdown must cancel."""
    return [t for t in PREWARM_JOBS if not t.done()]
