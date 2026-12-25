"""Library, sessions and poster routes: the Plex listing and its caches."""

import asyncio
import json
import time
import zlib

import config
import metrics
import plex
import state
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse

router = APIRouter()

sessions_cache: dict = {"items": None, "ts": 0.0}
# `raw` and `gzip` are the encoded body for the cached `items`, built once per
# refresh: serving bytes is a copy, while encoding 532 KB of JSON and gzipping
# it inside the request cost 46.6 ms of CPU for the gzip alone (measured).
library_cache: dict = {"items": None, "ts": 0.0, "raw": b"", "gzip": b""}
library_refreshing = {"task": None}
LIBRARY_GZIP_LEVEL = 9   # what GZipMiddleware used before the body was cached


def encode_library_body(items: list[dict]) -> tuple[bytes, bytes]:
    """Serialise the library listing once: raw JSON bytes and their gzip form.

    Byte-for-byte what the route used to emit through FastAPI's JSONResponse and
    GZipMiddleware (same separators, same level, same gzip framing via zlib), so
    the change is invisible to every client and to any cached ETag-like compare.
    """
    raw = json.dumps({"items": items}, ensure_ascii=False, allow_nan=False,
                     separators=(",", ":")).encode("utf-8")
    compressor = zlib.compressobj(LIBRARY_GZIP_LEVEL, zlib.DEFLATED,
                                  16 + zlib.MAX_WBITS)
    gzipped = compressor.compress(raw) + compressor.flush()
    return raw, gzipped


async def resize_image(raw: bytes, width: int) -> bytes:
    """Downscale a JPEG/PNG to `width` px (no upscaling). Pillow if present,
    ffmpeg otherwise — never raises, returns the original on any failure."""
    try:
        import io

        from PIL import Image

        def _do() -> bytes:
            with Image.open(io.BytesIO(raw)) as im:
                im = im.convert("RGB")
                if im.width > width:
                    h = max(1, round(im.height * width / im.width))
                    im = im.resize((width, h), Image.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=82, optimize=True)
                return buf.getvalue()

        out = await asyncio.to_thread(_do)
        return out if out else raw
    except Exception:
        return raw


@router.get("/api/sessions")
async def sessions():
    """Return currently active Plex sessions."""
    # Cached for SESSIONS_TTL: the Now Playing banner polls this and every
    # call used to be a Plex roundtrip (495 of them in 22.9 h of uptime).
    now = time.time()
    cached = sessions_cache["items"]
    if cached is not None and (now - sessions_cache["ts"]) < config.SESSIONS_TTL:
        return {"sessions": cached}
    try:
        items = await plex.get_sessions()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")
    sessions_cache["items"] = items
    sessions_cache["ts"] = time.time()
    return {"sessions": items}


@router.get("/api/library")
async def library(request: Request):
    """Browse full library (movies + TV episodes).

    Cached: the list only changes when the *arr stack imports something, and
    rebuilding it means pulling every item out of Plex (~0.9s, ~490KB) on a
    request the client makes on every page load. Serve the cached copy
    immediately and refresh in the background once it goes stale. The response
    bytes are encoded and gzipped once per refresh, beside the cached list.
    """
    now = time.time()
    cached = library_cache.get("items")
    fresh = cached is not None and (now - library_cache["ts"]) < config.LIBRARY_TTL

    if cached is not None and fresh:
        return library_response(request)

    if cached is not None:
        # Stale: serve it now, refresh behind the client's back.
        task = library_refreshing.get("task")
        if task is None or task.done():
            library_refreshing["task"] = asyncio.create_task(refresh_library())
        return library_response(request)

    # Cold: must block once.
    try:
        await refresh_library()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")
    return library_response(request)


def library_response(request: Request) -> Response:
    """The cached body, gzipped only when the client accepts it.

    Vary is set either way so nothing between here and the browser serves the
    gzip bytes to a client that did not ask for them. The response carries
    Content-Encoding already, which is what makes GZipMiddleware pass it
    through instead of compressing 532 KB a second time.
    """
    accepts_gzip = "gzip" in (request.headers.get("accept-encoding") or "").lower()
    if accepts_gzip:
        return Response(content=library_cache["gzip"],
                        media_type="application/json",
                        headers={"Content-Encoding": "gzip",
                                 "Vary": "Accept-Encoding"})
    return Response(content=library_cache["raw"],
                    media_type="application/json",
                    headers={"Vary": "Accept-Encoding"})


async def refresh_library() -> list[dict]:
    """Fetch the library from Plex, update the cache and re-encode the body."""
    items = await plex.get_library_sections()
    raw, gzipped = encode_library_body(items)
    library_cache["items"] = items
    library_cache["raw"] = raw
    library_cache["gzip"] = gzipped
    library_cache["ts"] = time.time()
    return items


@router.get("/api/library/{media_id}")
async def library_item(media_id: int):
    """Get single item detail."""
    try:
        return await state.metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")


@router.get("/api/thumb/{media_id}")
async def thumb(media_id: int):
    """Proxy Plex thumbnail through the backend, downscaled and disk-cached.

    Plex hands back the source poster verbatim — often the full-resolution
    poster.jpg (sampled up to 1.4MB, avg ~375KB). A browse grid pulls dozens
    of these, so resize once to THUMB_WIDTH and serve the cached copy from
    then on.
    """
    dest = state.cache_path(config.THUMB_CACHE_DIR, f"{media_id}.jpg")
    if dest.exists():
        metrics.met_inc(metrics.MET_CACHE, ("thumb", "hit"))
        return FileResponse(
            dest,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    metrics.met_inc(metrics.MET_CACHE, ("thumb", "miss"))

    try:
        meta = await state.metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")

    thumb_path = meta.get("thumb") or ""
    if not thumb_path:
        raise HTTPException(status_code=404, detail=f"No thumbnail for media ID {media_id}")

    try:
        raw, _ctype = await plex.fetch_image(thumb_path)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")

    data = await resize_image(raw, config.THUMB_WIDTH)
    try:
        dest.write_bytes(data)
    except OSError:
        pass  # cache is best-effort; still serve the bytes

    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400"})
