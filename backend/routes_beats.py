"""Beat-index routes: read, poll and start the per-film scan jobs."""

import asyncio
import os
from pathlib import Path

import beats
import captions
import config
import eventlog
import frames
import metrics
import state
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

router = APIRouter()

BEAT_SEM = asyncio.Semaphore(config.BEAT_CONCURRENCY)
BEAT_JOBS: dict[int, asyncio.Task] = {}
# Last reported percentage per film, so a poll can show "43%" instead of a
# spinner with no idea whether it is nearly done.
BEAT_PROGRESS: dict[int, int] = {}
# The film currently holding the scan slot. Scans are serialised (BEAT_CONCURRENCY
# defaults to 1), so without this a queued film reports 0% exactly like one that
# just started, and the UI cannot tell "waiting" from "working".
BEAT_ACTIVE: int | None = None


def beat_index_path(media_id: int) -> Path:
    return state.cache_path(config.BEAT_CACHE_DIR, f"{media_id}.json")


async def beat_build(media_id: int, file_path: str, subtitle_path: str | None) -> None:
    """Scan one film into a cached index. Runs off the event loop."""
    global BEAT_ACTIVE
    try:
        async with BEAT_SEM:
            BEAT_ACTIVE = media_id
            lines = []
            if subtitle_path and os.path.isfile(subtitle_path):
                lines = await asyncio.to_thread(captions.parse_srt, subtitle_path)
            BEAT_PROGRESS[media_id] = 0
            index = await asyncio.to_thread(
                beats.build_index, media_id, file_path, lines,
                lambda pct: BEAT_PROGRESS.__setitem__(media_id, pct),
                config.BEAT_FFMPEG_THREADS,
            )
            await asyncio.to_thread(beats.dump, index, str(beat_index_path(media_id)))
            eventlog.log("beats.built", media_id=media_id, shots=len(index["shots"]),
                seconds=index.get("scan_seconds"))
            metrics.MET_BEAT_S.observe(float(index.get("scan_seconds") or 0))
            metrics.met_inc(metrics.MET_BEAT_TOTAL, "ok")
            # The cover frames the panel will ask for, fetched before it asks.
            # Its own task: a prewarm failure is logged and dropped, never a
            # failed build.
            frames.schedule_prewarm(media_id, file_path, index)
    except Exception as e:
        metrics.met_inc(metrics.MET_BEAT_TOTAL, "error")
        eventlog.log("beats.failed", level="error", media_id=media_id, error=str(e))
    finally:
        BEAT_JOBS.pop(media_id, None)
        BEAT_PROGRESS.pop(media_id, None)
        if BEAT_ACTIVE == media_id:
            BEAT_ACTIVE = None


@router.get("/api/beats/jobs")
async def beat_jobs():
    """What the library grid needs to badge cards: cached ids and live scans.

    `indexed` is every media id with a cached index file, so a card can carry a
    mark without the client probing 2,000 titles one at a time. Freshness is NOT
    re-checked here (that costs an ffprobe-free stat per film) — the editor's
    own `/api/beats/{id}` remains the authority on whether an index is stale.

    `jobs` is the in-flight scans with their progress, so a card can show a
    spinner instead of a static mark. `queued` is true for a film waiting on the
    scan slot: it will report 0% until the running scan finishes, and saying
    "waiting" is the difference between that and a hung job.
    """
    indexed: list[int] = []
    try:
        for p in config.BEAT_CACHE_DIR.glob("*.json"):
            if p.stem.isdigit():
                indexed.append(int(p.stem))
    except OSError:
        pass
    jobs = [
        {"media_id": mid,
         "progress": BEAT_PROGRESS.get(mid, 0),
         "queued": mid != BEAT_ACTIVE}
        for mid in BEAT_JOBS
    ]
    return {"indexed": sorted(indexed), "jobs": jobs}


@router.get("/api/beats/{media_id}")
async def get_beats(media_id: int, preset: str = "default"):
    """Beats for one title, at the requested granularity.

    `status` is what the client switches on: `ready` carries the beats, `none`
    means this title has never been indexed, `building` means a scan is in
    flight (poll again). An index whose source file changed since it was built
    is reported as `none` rather than served stale.
    """
    try:
        meta = await state.metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")

    file_path = meta.get("file_path", "")
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    index = await asyncio.to_thread(beats.load, beat_index_path(media_id))
    if index and not beats.is_stale(index, file_path):
        out = beats.render(index, preset)
        return {
            "status": "ready",
            "media_id": media_id,
            "presets": list(beats.PRESETS),
            "generated_at": index.get("generated_at"),
            "scan_seconds": index.get("scan_seconds"),
            "duration": index.get("duration"),
            **out,
        }

    building = media_id in BEAT_JOBS
    return {
        "status": "building" if building else "none",
        "media_id": media_id,
        "presets": list(beats.PRESETS),
        "progress": BEAT_PROGRESS.get(media_id, 0),
        # A film waiting on the scan slot reports 0% until it starts; this is
        # what lets the panel say "waiting" instead of looking stalled.
        "queued": building and media_id != BEAT_ACTIVE,
        "beats": [],
    }


@router.post("/api/beats/{media_id}")
async def build_beats(media_id: int):
    """Start indexing one title. One build per film; a second request is a 409."""
    try:
        meta = await state.metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")

    file_path = meta.get("file_path", "")
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    index = await asyncio.to_thread(beats.load, beat_index_path(media_id))
    if index and not beats.is_stale(index, file_path):
        return {"status": "ready", "media_id": media_id}

    if media_id in BEAT_JOBS:
        raise HTTPException(status_code=409,
                            detail="A beat index for this title is already building")

    BEAT_JOBS[media_id] = asyncio.create_task(
        beat_build(media_id, file_path, meta.get("subtitle_path"))
    )
    return JSONResponse({"status": "building", "media_id": media_id,
                         "presets": list(beats.PRESETS)}, status_code=202)


def queue_depth() -> int:
    """Scans waiting behind the one holding the slot (one scan runs at a time)."""
    return max(0, len(BEAT_JOBS) - 1)


def pending_tasks() -> list:
    """Scan tasks a shutdown must cancel."""
    return [t for t in BEAT_JOBS.values() if not t.done()]
