"""Media streaming and subtitle routes: the original file and its WebVTT."""

import os
import re
from pathlib import Path

import captions
import config
import quotes
import state
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

router = APIRouter()

VIDEO_MIME = {
    ".mp4":  "video/mp4",
    ".m4v":  "video/mp4",
    ".mkv":  "video/x-matroska",
    ".webm": "video/webm",
    ".avi":  "video/x-msvideo",
    ".mov":  "video/quicktime",
    ".ts":   "video/mp2t",
    ".m2ts": "video/mp2t",
    ".wmv":  "video/x-ms-wmv",
    ".flv":  "video/x-flv",
    ".ogv":  "video/ogg",
    ".mpeg": "video/mpeg",
    ".mpg":  "video/mpeg",
}


def video_mime(path: str) -> str:
    """Browser media type for a video file (never None, never wrong).

    Do NOT use mimetypes.guess_type here — it returns None for mkv/m4v/ts
    on the slim base image, and the wrong content-type makes browsers pick
    the wrong demuxer (mkv-as-mp4 = infinite stall).
    """
    ext = os.path.splitext(path)[1].lower()
    return VIDEO_MIME.get(ext, "video/mp4")


@router.get("/api/media/{media_id}/stream")
async def stream_media(media_id: int):
    """Serve the original media file with range request support for
    HTML5 video seeking.

    The browser's native <video> element handles seeking via HTTP Range
    requests directly against the original file.
    """
    try:
        meta = await state.metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    file_path = meta.get("file_path", "")
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    # Determine MIME type from extension — explicit map, NOT
    # mimetypes.guess_type (returns None for mkv on slim images -> mkv
    # mislabeled as video/mp4 -> browser MP4 demuxer never finds moov ->
    # video element stalls forever).
    mime_type = video_mime(file_path)

    return FileResponse(
        file_path,
        media_type=mime_type,
        headers={
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.get("/api/subtitle/lines/{media_id}")
async def subtitle_lines(media_id: int):
    """Return parsed subtitle lines as JSON for caption-line selection.

    Same .srt discovery as serve_subtitle, but as [{start, end, text}]
    with times in seconds, so the frontend can offer tap-to-mark clip
    selection around a spoken line.
    """
    try:
        meta = await state.metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    subtitle_path = meta.get("subtitle_path")
    if not subtitle_path or not os.path.isfile(subtitle_path):
        return {"lines": []}
    return {"lines": captions.parse_srt(subtitle_path)}


def srt_to_vtt(srt_content: str) -> str:
    """SRT text to WebVTT text: header plus comma-to-period in timestamps."""
    vtt = "WEBVTT\n\n"
    vtt += re.sub(
        r'(\d{2}:\d{2}:\d{2}),(\d{3})',
        r'\1.\2',
        srt_content
    )
    return vtt


def vtt_cache_path(media_id: int, subtitle_path: str) -> Path | None:
    """Cache file for one film's WebVTT, keyed on the subtitle's fingerprint.

    Same rule as the quote and beat indexes: the key carries the source's size
    and mtime, so a rewritten SRT is a new file rather than stale text, and a
    subtitle that has vanished returns None. The conversion used to re-read a
    multi-megabyte .srt off the spinners on every request (p50 78 ms).
    """
    source = quotes.quote_source(subtitle_path)
    if source is None:
        return None
    return state.cache_path(config.VTT_CACHE_DIR,
                       f"{media_id}_{source['size']}_{source['mtime']}.vtt")


@router.get("/api/subtitle/{media_id}")
async def serve_subtitle(media_id: int):
    """Serve the subtitle file as WebVTT for browser <track> support.

    Reads the .srt file found alongside the media, converts timestamps
    from SRT (commas) to WebVTT (periods), and returns with
    Content-Type: text/vtt. Browsers render this natively via <track>.
    """
    # The converted file is cached on disk under its source fingerprint, so only
    # the first request pays for the read off the spinners and the regex.
    try:
        meta = await state.metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    subtitle_path = meta.get("subtitle_path")
    if not subtitle_path or not os.path.isfile(subtitle_path):
        raise HTTPException(status_code=404, detail="No subtitle file found")

    cached = vtt_cache_path(media_id, subtitle_path)
    if cached is not None:
        try:
            if cached.is_file():
                return Response(content=cached.read_bytes(), media_type="text/vtt")
        except OSError:
            pass   # a corrupt cache entry is simply rewritten below

    try:
        with open(subtitle_path, "r", encoding="utf-8", errors="replace") as f:
            srt_content = f.read()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    vtt = srt_to_vtt(srt_content)

    if cached is not None:
        tmp = cached.with_suffix(".part")
        try:
            tmp.write_text(vtt, encoding="utf-8")
            os.replace(tmp, cached)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass   # cache is best-effort; the response below is what matters

    return Response(content=vtt, media_type="text/vtt")
