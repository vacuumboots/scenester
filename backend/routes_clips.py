"""Clip routes: export (single or cut), status poll, cancel, download, list, delete."""

import asyncio
import os
import time
from typing import Literal

import clips
import config
import eventlog
import naming
import state
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

router = APIRouter()


class ClipRange(BaseModel):
    """One source range in a multi-range cut."""
    start_sec: float = Field(ge=0, allow_inf_nan=False)
    end_sec: float = Field(ge=0, allow_inf_nan=False)


class ClipRequest(BaseModel):
    media_id: int
    # ge=0 and allow_inf_nan=False: NaN passes a plain `duration <= 0` test
    # (both comparisons are False), which used to enqueue `-ss nan` and name
    # the artefact Title_nan-nan.mp4.
    #
    # start_sec/end_sec are optional now that `ranges` exists: a cut sends only
    # the list. Both shapes stay valid so old clients (and quick-clip) keep
    # working unchanged, and a single-element cut can use either.
    start_sec: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    end_sec: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    # Ordered source ranges stitched into ONE file, in the order given. This is
    # the multi-range cut: order is the edit, so it is never sorted.
    ranges: list[ClipRange] | None = None
    captions: bool = False
    vertical: bool = False
    # Literal/enum instead of free strings: caption_color and caption_position
    # were concatenated into the output filename, so a value containing "/"
    # produced a path outside CLIPS_DIR (contained only by ffmpeg failing) and
    # a quote or colon broke the subtitles filtergraph.
    words_per_chunk: int = Field(default=3, ge=1, le=20)
    caption_color: Literal["white", "yellow"] = "white"
    caption_position: Literal["bottom", "lower", "middle", "top"] = "bottom"
    caption_size: Literal["small", "medium", "large"] = "medium"
    caption_style: Literal["outline", "box", "tiktok", "karaoke"] = "outline"
    # Only the karaoke look draws this (the spoken word's colour); the enum
    # stays narrow because it reaches the filename through clip_variant().
    caption_highlight: Literal["yellow", "green", "pink", "blue"] = "yellow"
    caption_motion: Literal["none", "pop", "fade", "reveal", "rise", "glow"] = "none"
    format: Literal["mp4", "gif"] = "mp4"
    # Which audio stream to encode, as an ordinal (`0` is `-map 0:a:0`).
    # None means "use the item's default track", which comes from Plex's
    # `selected` marker rather than from stream order: on files with a dub the
    # dub sits first, and mapping a:0 exported the wrong language.
    audio_track: int | None = Field(default=None, ge=0, le=31)


@router.post("/api/clip")
async def create_clip(req: ClipRequest):
    """Start generating a frame-accurate clip via ffmpeg re-encode (async, poll status).

    Optional: captions (burn in word-chunked subtitles), vertical (9:16 crop).
    Send `ranges` instead of start_sec/end_sec for a multi-range cut: the list
    is stitched into one file in the order given.
    """
    if clips.SHUTTING_DOWN:
        # Accepting the request then killing it is the worst of both: the user
        # waits, then gets an interrupted job. Say no immediately instead.
        raise HTTPException(
            status_code=503,
            detail="Scenester is restarting — try again in a few seconds",
        )

    # Admission, not execution. The semaphore bounds how many encodes run; this
    # bounds how many requests may wait, so a burst gets a clear 429 instead of
    # an accepted job that sits at 0% behind seven others.
    if len(clips.CLIP_QUEUE) >= config.CLIP_QUEUE_MAX:
        eventlog.log("clip.rejected", level="warning", reason="queue_full",
            waiting=len(clips.CLIP_QUEUE), capacity=config.CLIP_QUEUE_MAX)
        raise HTTPException(
            status_code=429,
            detail=(f"encode queue is full ({config.CLIP_QUEUE_MAX} waiting); "
                    f"try again in a moment"),
            headers={"Retry-After": "30"},
        )

    clips.prune_clip_jobs()

    try:
        meta = await state.metadata(req.media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")

    # Validate the range against the real runtime. Plex reports milliseconds;
    # ffmpeg given a range past EOF exits 0 with fewer frames than asked for,
    # which used to cache a too-short file under a name claiming the request.
    #
    # A request is either one (start, end) pair or an ordered `ranges` list; a
    # cut keeps the order it was given, because the order IS the edit.
    requested: list[tuple[float, float]] = []
    if req.ranges:
        requested = [(r.start_sec, r.end_sec) for r in req.ranges]
    elif req.start_sec is not None and req.end_sec is not None:
        requested = [(req.start_sec, req.end_sec)]
    else:
        raise HTTPException(
            status_code=400,
            detail="Send start_sec/end_sec, or a ranges list",
        )

    if len(requested) > clips.MAX_CUT_RANGES:
        raise HTTPException(
            status_code=400,
            detail=f"A cut is limited to {clips.MAX_CUT_RANGES} ranges",
        )
    if len(requested) > 1 and req.format == "gif":
        raise HTTPException(
            status_code=400,
            detail="GIF export is single-range only",
        )

    media_duration = (meta.get("duration") or 0) / 1000
    ranges: list[tuple[float, float]] = []
    for i, (r_start, r_end) in enumerate(requested, start=1):
        if media_duration > 0 and r_start >= media_duration:
            raise HTTPException(
                status_code=400,
                detail=f"Range {i} starts at {r_start:.1f}s, past the end of "
                       f"the media ({media_duration:.1f}s)",
            )
        if media_duration > 0 and r_end > media_duration:
            r_end = media_duration
        clips.check_clip_range(r_start, r_end)
        ranges.append((r_start, r_end))

    duration = sum(e - s for s, e in ranges)
    if duration > clips.MAX_CUT_SECONDS:
        raise HTTPException(
            status_code=400,
            detail=f"Cut is {duration:.0f}s; the limit is {clips.MAX_CUT_SECONDS:.0f}s",
        )

    file_path = meta.get("file_path", "")
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    subtitle_path = None
    if req.captions:
        subtitle_path = meta.get("subtitle_path")
        if not subtitle_path or not os.path.isfile(subtitle_path):
            raise HTTPException(status_code=400, detail="No subtitle file found for this media")

    # Which audio stream to encode. Omitted means "the item's default", which
    # Plex decides with its `selected` marker rather than by stream order (a
    # dub sits first on dual-language files). An ordinal past the end is a
    # client bug: refuse it instead of silently encoding track 0 again.
    tracks = meta.get("audio_tracks") or []
    if req.audio_track is None:
        audio_track = meta.get("audio_track")
    elif not tracks:
        raise HTTPException(status_code=400,
                            detail="This media has no audio track to choose")
    elif req.audio_track >= len(tracks):
        raise HTTPException(
            status_code=400,
            detail=f"audio_track {req.audio_track} does not exist; "
                   f"this file has {len(tracks)}",
        )
    else:
        audio_track = req.audio_track

    variant = naming.clip_variant(
        req.captions, req.vertical, req.words_per_chunk,
        req.caption_color, req.caption_position, audio_track,
        req.caption_size, req.caption_style, req.caption_highlight,
        req.caption_motion,
    )
    ext = "gif" if req.format == "gif" else "mp4"
    # The encoder settings are part of the render, and therefore of the name:
    # see naming.ENCODE_TAG. GIF has its own pipeline, so it keeps its name.
    variant += naming.encode_tag(req.format == "gif")
    if len(ranges) == 1:
        filename = f"{naming.clip_basename(meta, ranges[0][0], ranges[0][1], variant)}.{ext}"
    else:
        # A cut is named off the overall span plus a digest of the exact
        # selection, so two different cuts of the same span cannot collide in
        # the filename-keyed clip cache.
        filename = (
            f"{naming.clip_basename(meta, ranges[0][0], ranges[-1][1], variant + naming.cut_tag(ranges))}.{ext}"
        )

    # Check if already running
    if filename in clips.clip_jobs and not clips.clip_jobs[filename].get("done"):
        return {"status": "generating", "filename": filename}

    # Check if already complete
    output_path = config.CLIPS_DIR / filename
    if output_path.exists():
        # Existence is not completion (see _clip_is_playable). A truncated file
        # is removed so the same range re-encodes instead of answering "ready"
        # forever.
        if await asyncio.to_thread(clips.clip_is_playable, output_path):
            clips.clip_jobs[filename] = {"progress": 1.0, "done": True, "error": None, "started_at": time.time()}
            return {"status": "ready", "filename": filename}
        try:
            output_path.unlink()
        except OSError:
            pass

    # Start generation in background
    if len(ranges) > 1:
        task = asyncio.create_task(clips.run_ffmpeg_multi(
            filename, file_path, ranges, meta,
            subtitle_path=subtitle_path,
            vertical=req.vertical,
            words_per_chunk=req.words_per_chunk,
            caption_color=req.caption_color,
            caption_position=req.caption_position,
            audio_track=audio_track,
            caption_size=req.caption_size,
            caption_style=req.caption_style,
            caption_highlight=req.caption_highlight,
            caption_motion=req.caption_motion,
        ))
    else:
        task = asyncio.create_task(clips.run_ffmpeg_clip(
            filename, file_path, ranges[0][0], duration, meta,
            subtitle_path=subtitle_path,
            vertical=req.vertical,
            words_per_chunk=req.words_per_chunk,
            caption_color=req.caption_color,
            caption_position=req.caption_position,
            fmt=req.format,
            audio_track=audio_track,
            caption_size=req.caption_size,
            caption_style=req.caption_style,
            caption_highlight=req.caption_highlight,
            caption_motion=req.caption_motion,
        ))
    # Recorded before the task can run, so an immediate status poll can tell
    # "starting" from "this process never accepted it".
    clips.REQUESTED_CLIPS[filename] = time.time()
    clips.clip_tasks[filename] = task
    task.add_done_callback(lambda _t: clips.clip_tasks.pop(filename, None))
    # No queue_position here: the task has not been scheduled yet, so it is not
    # in the FIFO at the moment this returns. The status poll reports it, and a
    # field that is always None is worse than no field.
    return {"status": "started", "filename": filename, "duration": duration}


@router.get("/api/clip/status/{filename}")
async def clip_status(filename: str):
    """Poll clip generation progress."""
    job = clips.clip_jobs.get(filename)
    if job is None:
        if filename not in clips.REQUESTED_CLIPS:
            # This process never accepted that filename, so the encode cannot
            # be running: it died with a previous process (a deploy) or was
            # never requested at all. Answer instead of letting the client poll
            # a job that no longer exists — an infinite 0% progress bar.
            out = config.CLIPS_DIR / filename
            if out.exists() and await asyncio.to_thread(clips.clip_is_playable, out):
                return {"progress": 1.0, "done": True, "error": None,
                        "eta_seconds": None, "state": "done",
                        "queue_position": None, "queue_depth": len(clips.CLIP_QUEUE)}
            return {
                "progress": 0.0, "done": True, "eta_seconds": None,
                "state": "unknown", "queue_position": None,
                "queue_depth": len(clips.CLIP_QUEUE),
                "error": "That encode was interrupted (Scenester restarted). "
                         "Request the clip again.",
            }
        return {"progress": 0, "done": False, "error": None, "eta_seconds": None,
                "state": "queued", "queue_position": clips.queue_position(filename),
                "queue_depth": len(clips.CLIP_QUEUE)}

    eta = None
    progress = job["progress"]
    if progress > 0.01 and not job.get("done"):
        elapsed = time.time() - job.get("started_at", time.time())
        eta = int(elapsed / progress - elapsed)

    position = clips.queue_position(filename)
    if job.get("done"):
        state = job.get("state") or "done"
    elif position is not None:
        state = "queued"
    else:
        state = "running"

    return {
        "progress": job["progress"],
        "done": job["done"],
        "error": job.get("error"),
        "eta_seconds": eta,
        # A queued export used to be indistinguishable from a hung one: 0% and a
        # null ETA either way. `state` and `queue_position` are that difference,
        # and the position is what "one ahead of you" means.
        "state": state,
        "queue_position": position,
        "queue_depth": len(clips.CLIP_QUEUE),
    }


@router.delete("/api/clip/{filename}")
async def cancel_clip(filename: str):
    """Cancel a queued or running export.

    Two mechanisms, because there are two states: a queued job is an asyncio task
    waiting on a semaphore and only needs cancelling, while a running one has an
    ffmpeg child that keeps writing its `.part` unless it is killed. Both are
    keyed by filename now (`_clip_tasks`, `_ACTIVE_ENCODES`), which is what makes
    a cancel addressable at all.
    """
    job = clips.clip_jobs.get(filename)
    known = job is not None or filename in clips.REQUESTED_CLIPS
    if not known:
        raise HTTPException(status_code=404, detail="No such encode")
    if job and job.get("done"):
        return {"status": "already-done", "filename": filename,
                "error": job.get("error")}

    killed = 0
    for proc, name in list(clips.ACTIVE_ENCODES.items()):
        if name != filename or proc.returncode is not None:
            continue
        try:
            proc.kill()
            killed += 1
        except (ProcessLookupError, OSError):
            pass
    task = clips.clip_tasks.get(filename)
    if task is not None and not task.done():
        task.cancel()

    clips.clip_jobs[filename] = {"progress": 0.0, "done": True, "state": "cancelled",
                           "error": "cancelled",
                           "started_at": (job or {}).get("started_at", time.time()),
                           "tier": (job or {}).get("tier")}
    clips.CLIP_QUEUE.pop(filename, None)
    eventlog.log("encode.cancelled", job=filename, killed_ffmpeg=killed,
        was_running=(job or {}).get("state") == "running")
    return {"status": "cancelled", "filename": filename, "killed_ffmpeg": killed}


# ── API: Download ────────────────────────────────────────────────────────


@router.get("/api/download/{filename}")
async def download(filename: str):
    """Serve a generated clip for download."""
    # Sanitize: prevent path traversal, only allow .mp4/.gif files
    if ".." in filename or "/" in filename or not (filename.endswith(".mp4") or filename.endswith(".gif")):
        raise HTTPException(status_code=400, detail="Invalid filename")
    file_path = config.CLIPS_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found")
    media_type = "image/gif" if filename.endswith(".gif") else "video/mp4"
    return FileResponse(
        file_path,
        media_type=media_type,
        filename=filename,
    )


# ── API: Clip listing ────────────────────────────────────────────────────


@router.get("/api/clips")
async def list_clips():
    """List all generated clips, newest first (skip zero-byte files from failed encodes)."""
    clips = []
    # Resolve each stat once, inside the loop: the gallery reloads after a
    # delete, and a file disappearing between glob and stat used to 500 the
    # whole listing.
    entries = []
    for f in list(config.CLIPS_DIR.glob("*.mp4")) + list(config.CLIPS_DIR.glob("*.gif")):
        # Dot-prefixed names are working files (multi-range segments), never
        # finished clips, even when they end in .mp4.
        if f.name.startswith("."):
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        entries.append((f, st))
    for f, st in sorted(entries, key=lambda e: e[1].st_mtime, reverse=True):
        if st.st_size == 0:
            continue
        clips.append({
            "filename": f.name,
            "size": st.st_size,
            "created": st.st_mtime,
        })
    return {"clips": clips}


# ── API: Delete clip ────────────────────────────────────────────────────


@router.delete("/api/clips/{filename}")
async def delete_clip(filename: str):
    """Delete a generated clip."""
    if ".." in filename or "/" in filename or not (filename.endswith(".mp4") or filename.endswith(".gif")):
        raise HTTPException(status_code=400, detail="Invalid filename")
    file_path = config.CLIPS_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found")
    file_path.unlink()
    return {"deleted": filename}
