"""GET /api/frame/{media_id}: one cached JPEG frame per (media, timestamp)."""

import os

import frames
import metrics
import state
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

router = APIRouter()


@router.get("/api/frame/{media_id}")
async def get_frame(media_id: int, t: float = 0):
    """Extract a single JPEG frame at timestamp t (seconds) from the original media file.

    Frames are deterministic for a (media, timestamp) pair and were previously
    re-extracted on every request: a fresh Plex metadata call plus a fresh
    ffmpeg process seeking into a multi-GB file on a spinning disk. The strip
    alone asks for 8-16 of them, so cache to disk and cap concurrency.
    """
    cached = frames.frame_cache_path(media_id, t)
    if cached.exists():
        metrics.met_inc(metrics.MET_CACHE, ("frame", "hit"))
        return FileResponse(
            cached,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    try:
        meta = await state.metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")

    file_path = meta.get("file_path", "")
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    # Clamp the client-supplied timestamp: a negative or past-the-end t makes
    # ffmpeg exit non-zero (a 500 the user cannot act on) and gives every junk
    # value its own cache key. Duration comes from Plex in milliseconds.
    t = max(0.0, t)
    duration_s = (meta.get("duration") or 0) / 1000
    if duration_s > 0:
        t = min(t, max(0.0, duration_s - 0.1))
        cached = frames.frame_cache_path(media_id, t)
        if cached.exists():
            metrics.met_inc(metrics.MET_CACHE, ("frame", "hit"))
            return FileResponse(
                cached,
                media_type="image/jpeg",
                headers={"Cache-Control": "public, max-age=3600"},
            )

    data = await frames.frame_bytes(media_id, t, file_path, cached)
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=3600"})
