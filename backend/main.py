"""
Scenester — FastAPI backend.

Serves the frontend SPA and provides API routes for browsing Plex and
creating frame-accurate ffmpeg clips (VAAPI-accelerated).
"""

import asyncio
import contextvars
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
import zlib
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import beats
import captions
import naming
import plex
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

APP_VERSION = "2.6.16"


def _env(suffix: str, default: str | None = None):
    """Read a SCENESTER_* setting, falling back to the pre-rename CLIPARR_* name.

    The rename to Scenester changed every knob from CLIPARR_X to SCENESTER_X.
    Keeping the old name readable means an existing container, cron job or
    hand-written `docker run` keeps working instead of silently losing its
    configuration to a default.
    """
    for prefix in ("SCENESTER_", "CLIPARR_"):
        value = os.environ.get(prefix + suffix)
        if value is not None:
            return value
    return default


# ── Structured logging ───────────────────────────────────────────────────
#
# One JSON object per line on stdout. `docker logs` is the only trace this app
# has, and a free-form line cannot be grepped by job, route or request. stdlib
# only: a logging dependency would need a reason in the PR notes, and the whole
# implementation is the function below.
#
# `request_id` and `route` are bound into a ContextVar by the request
# middleware, and `asyncio.create_task` copies the context — so an encode
# started by a request keeps that request's id for its whole life. One
# `grep '"request_id":"ab12cd"'` then returns the request and the encode it
# started, which is the point of logging this way at all.

_LOG_LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40}
LOG_LEVEL = str(_env("LOG_LEVEL", "info")).lower()
_LOG_THRESHOLD = _LOG_LEVELS.get(LOG_LEVEL, 20)
_log_context: contextvars.ContextVar = contextvars.ContextVar("log_context", default=None)


def _bind_log_context(**fields) -> contextvars.Token:
    """Merge fields into the ambient log context (request_id, route)."""
    ctx = dict(_log_context.get() or {})
    ctx.update({k: v for k, v in fields.items() if v is not None})
    return _log_context.set(ctx)


def _reset_log_context(token: contextvars.Token) -> None:
    _log_context.reset(token)


def log(event: str, level: str = "info", **fields) -> None:
    """Emit one JSON line. Unknown kwargs become fields; None values are dropped."""
    if _LOG_LEVELS.get(level, 20) < _LOG_THRESHOLD:
        return
    record = {"ts": round(time.time(), 3), "level": level, "event": event,
              "version": APP_VERSION}
    record.update(_log_context.get() or {})
    record.update({k: v for k, v in fields.items() if v is not None})
    try:
        line = json.dumps(record, default=str, separators=(",", ":"))
    except (TypeError, ValueError):
        # A log line must never be the thing that breaks the request that was
        # being logged.
        line = json.dumps({"ts": record["ts"], "level": level, "event": event,
                           "note": "unserialisable fields dropped"})
    print(line, flush=True)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Boot housekeeping plus the background tasks the app needs.

    - Expire old cached frames/thumbnails at boot AND daily (a long-lived
      container otherwise never prunes — the boot-only prune only fired when
      the container was recreated).
    - Optionally expire generated clips (`SCENESTER_CLIP_MAX_AGE_DAYS`; off by
      default — those are the user's exports).
    - Warm the subtitle/quote index in the background so the first quote
      search does not pay a ~50s build.
    """
    removed = _prune_cache()
    if removed:
        log("cache.pruned", files=removed)
    pruned_clips = _prune_clips()
    if pruned_clips:
        log("clips.pruned", clips=pruned_clips)
    stale_parts = _prune_partials(0)
    if stale_parts:
        log("clips.swept_parts", parts=stale_parts)

    tasks = [
        asyncio.create_task(_cache_prune_loop()),
        asyncio.create_task(_warm_quote_store() if QUOTE_STORE_SQLITE
                            else _warm_quote_index()),
    ]
    try:
        yield
    finally:
        await _shutdown_work(tasks)


app = FastAPI(title="Scenester", lifespan=_lifespan)

# /api/library is ~490KB of JSON and the client fetches it on every page load.
# Over Tailscale (and especially on mobile) that is the single biggest transfer
# in the app, and it compresses to roughly a tenth. Text/JSON only — images and
# video are already compressed and would only burn CPU.
app.add_middleware(GZipMiddleware, minimum_size=1024)


# ── Access gate ───────────────────────────────────────────────────────────
#
# A reverse proxy cannot do this for us: Caddy terminates TLS for twenty-odd
# apps on one domain, so a shared-secret gate belongs in the app. One secret,
# compared in constant time, accepted as either a header (scripts, curl) or a
# cookie (the browser, set once by /api/auth/unlock).
#
# Unset means OFF, deliberately: `docker run` with no extra configuration keeps
# behaving exactly as it did, and the test suite can exercise both states.
# Set it whenever the app is reachable by anything other than you.
ACCESS_TOKEN = _env("ACCESS_TOKEN") or ""
_ACCESS_COOKIE = "scenester_access"
_ACCESS_HEADER = "x-scenester-token"
_ACCESS_MAX_AGE = 30 * 86400
# Open paths: the UI has to be able to ask "am I locked?" and to submit the
# token, otherwise there is no way in. Everything else under /api/ is gated,
# including media streaming, clip download and delete.
_OPEN_API_PATHS = {"/api/auth/status", "/api/auth/unlock"}


def _access_cookie_value() -> str:
    """Derive the cookie from the secret so the cookie is not the secret.

    Rotating SCENESTER_ACCESS_TOKEN invalidates every issued cookie for free.
    """
    return hashlib.sha256(("scenester-access:" + ACCESS_TOKEN).encode()).hexdigest()


def _is_https(request: Request) -> bool:
    """True when the browser reached us over TLS.

    Behind Caddy the app itself sees plain http, so the scheme has to come from
    the proxy header — otherwise the Secure flag is never set on a public URL
    and the cookie travels on any http request to the same host.
    """
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    return forwarded == "https" or request.url.scheme == "https"


def _request_authorized(request: Request) -> bool:
    if not ACCESS_TOKEN:
        return True
    supplied = request.headers.get(_ACCESS_HEADER, "")
    if supplied and hmac.compare_digest(supplied, ACCESS_TOKEN):
        return True
    cookie = request.cookies.get(_ACCESS_COOKIE, "")
    return bool(cookie) and hmac.compare_digest(cookie, _access_cookie_value())


@app.middleware("http")
async def access_gate(request: Request, call_next):
    path = request.url.path
    if (
        ACCESS_TOKEN
        and path.startswith("/api/")
        and path not in _OPEN_API_PATHS
        and not _request_authorized(request)
    ):
        return JSONResponse(
            {"detail": "access token required", "locked": True},
            status_code=401,
        )
    return await call_next(request)


# ── Request body limit ───────────────────────────────────────────────────
#
# `POST /api/clip` deserialised whatever it was handed and only then checked the
# twelve-range cap, so a 200 MB body was parsed before anything said no. This
# caps it at the edge, before the parser sees it.
MAX_REQUEST_BYTES = int(_env("MAX_REQUEST_BYTES", str(256 * 1024)))


class _BodyLimitMiddleware:
    """Reject an oversized request body before it reaches the app.

    Pure ASGI rather than BaseHTTPMiddleware because the check is on the bytes:
    a chunked body carries no Content-Length, so the declared size is a fast path
    and the streamed size is enforced as well. The body that survives is buffered
    and replayed, which is safe here because every limited endpoint takes a small
    JSON document and none of them stream a request body.
    """

    def __init__(self, app, max_bytes: int = MAX_REQUEST_BYTES,
                 paths: tuple = ("/api/clip",)):
        self.app = app
        self.max_bytes = max_bytes
        self.paths = paths

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope.get("method") not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if not any(path.startswith(prefix) for prefix in self.paths):
            return await self.app(scope, receive, send)

        for key, value in scope.get("headers", []):
            if key == b"content-length":
                try:
                    if int(value) > self.max_bytes:
                        return await self._reject(send)
                except ValueError:
                    pass

        chunks: list[bytes] = []
        seen = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            body = message.get("body", b"")
            seen += len(body)
            if seen > self.max_bytes:
                return await self._reject(send)
            chunks.append(body)
            if not message.get("more_body", False):
                break

        buffered = b"".join(chunks)
        replayed = False

        async def _replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": buffered,
                        "more_body": False}
            return await receive()

        return await self.app(scope, _replay, send)

    async def _reject(self, send):
        body = ('{"detail":"request body too large (limit %d bytes)"}'
                % self.max_bytes).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


app.add_middleware(_BodyLimitMiddleware, max_bytes=MAX_REQUEST_BYTES)


# ── Metrics ───────────────────────────────────────────────────────────────
#
# A scrape endpoint with no exporter and no dependency: Prometheus text format
# is string formatting, and every number below is already counted somewhere in
# the process. The point is to turn "feels faster" and "it went sticky" into
# something a reviewer can curl, and to give the encode queue a before and after
# to be judged against.
#
# No label is derived from a media id, a filename or a query string: the library
# is 2,107 films and a label per title is a cardinality bomb. Labels are bounded
# enums only (tier, cache, route, status).
_MET_S_BUCKETS = (1, 2, 5, 10, 20, 30, 60, 120, 300, 600)
_MET_Q_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 15, 60)


class _Histogram:
    """Per-bucket counts plus count and sum, rendered cumulatively at scrape."""

    __slots__ = ("edges", "counts", "count", "total")

    def __init__(self, edges):
        self.edges = tuple(edges)
        self.counts = [0] * len(self.edges)
        self.count = 0
        self.total = 0.0

    def observe(self, value: float) -> None:
        self.count += 1
        self.total += value
        for i, edge in enumerate(self.edges):
            if value <= edge:
                self.counts[i] += 1
                return


_MET_HTTP = {}          # route -> _Histogram
_MET_HTTP_TOTAL = {}    # (route, status) -> int
_MET_CLIP_S = {}        # tier -> _Histogram
_MET_CLIP_TOTAL = {}    # (tier, result) -> int
_MET_CLIP_WAIT = _Histogram(_MET_Q_BUCKETS)
_MET_FRAME_S = _Histogram(_MET_S_BUCKETS)
_MET_FRAME_TOTAL = {}   # result -> int
_MET_CACHE = {}         # (name, result) -> int
_MET_BEAT_S = _Histogram(_MET_S_BUCKETS)
_MET_BEAT_TOTAL = {}    # result -> int
_MET_STARTED = time.time()
# Depth, not just concurrency. The semaphores bound execution and say nothing
# about how many requests are parked behind them, which is the number that
# explains a client sitting at 0% with no ETA.
_CLIP_WAITING = 0
_CLIP_RUNNING = 0


def _met_inc(table: dict, key) -> None:
    table[key] = table.get(key, 0) + 1


def _met_hist(table: dict, key, edges) -> _Histogram:
    hist = table.get(key)
    if hist is None:
        hist = table[key] = _Histogram(edges)
    return hist


def _metric_line(name: str, labels: str, value) -> str:
    return f"{name}{{{labels}}} {value}" if labels else f"{name} {value}"


def _render_histogram(out: list, name: str, labels: str, hist: _Histogram) -> None:
    """Prometheus histograms are cumulative; the buckets are stored exclusive."""
    cumulative = 0
    for edge, count in zip(hist.edges, hist.counts, strict=True):
        cumulative += count
        inner = f'le="{edge}"' + (f",{labels}" if labels else "")
        out.append(_metric_line(name + "_bucket", inner, cumulative))
    inf = 'le="+Inf"' + (f",{labels}" if labels else "")
    out.append(_metric_line(name + "_bucket", inf, hist.count))
    out.append(_metric_line(name + "_sum", labels, round(hist.total, 4)))
    out.append(_metric_line(name + "_count", labels, hist.count))


def _route_label(path: str) -> str:
    """Bounded route label: /api/frame/1234 becomes /api/frame."""
    parts = [p for p in path.split("/") if p]
    if not parts:
        return "/"
    if parts[0] == "api" and len(parts) > 1:
        return "/api/" + parts[1]
    if parts[0] == "static":
        return "/static"
    return "/" + parts[0]


_clips_bytes_cache = {"value": 0, "ts": 0.0}


def _clips_dir_bytes() -> int:
    """Bytes in the clips directory, cached for a minute.

    A scrape every 15 seconds must never become the load it is measuring, and
    this directory is where the disk pressure shows up (the media volume is at
    95%).
    """
    now = time.time()
    if now - _clips_bytes_cache["ts"] > 60:
        total = 0
        try:
            for entry in CLIPS_DIR.iterdir():
                try:
                    if entry.is_file():
                        total += entry.stat().st_size
                except OSError:
                    continue
        except OSError:
            pass
        _clips_bytes_cache.update(value=total, ts=now)
    return _clips_bytes_cache["value"]


@app.middleware("http")
async def _time_requests(request: Request, call_next):
    """Time every request by route and give it an id.

    Added after the gate, so 401s are timed and logged too. The id is honoured
    from `X-Request-ID` when a client or proxy supplies one, echoed back on the
    response, and bound into the log context: an encode started by this request
    inherits it, so one grep returns the request and its encode together.
    """
    started = time.perf_counter()
    route = _route_label(request.url.path)
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    token = _bind_log_context(request_id=request_id, route=route)
    try:
        response = await call_next(request)
        elapsed = time.perf_counter() - started
        _met_hist(_MET_HTTP, route, _MET_Q_BUCKETS).observe(elapsed)
        _met_inc(_MET_HTTP_TOTAL, (route, response.status_code))
        response.headers["X-Request-ID"] = request_id
        # Static assets are the bulk of the traffic and tell you nothing; one
        # line per request would bury the encode and beat lines that matter.
        if route != "/static":
            log("request", method=request.method, status=response.status_code,
                ms=round(elapsed * 1000, 1))
        return response
    except Exception as e:
        log("request.failed", level="error", method=request.method,
            status=500, error=f"{type(e).__name__}: {e}",
            ms=round((time.perf_counter() - started) * 1000, 1))
        raise
    finally:
        _reset_log_context(token)


# ── Helpers ───────────────────────────────────────────────────────────────

# Explicit video MIME map. python:3.12-slim ships NO /etc/mime.types, so
# mimetypes.guess_type() returns None for .mkv/.m4v/.ts and the stream
# endpoint used to fall back to video/mp4. Browsers demux by content-type:
# an mkv served as video/mp4 runs the MP4 parser on Matroska bytes, never
# finds a moov atom, and the <video> element stalls at readyState 0
# forever (endless retry — looks like "the player won't load at all").
_VIDEO_MIME = {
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


def _video_mime(path: str) -> str:
    """Browser media type for a video file (never None, never wrong).

    Do NOT use mimetypes.guess_type here — it returns None for mkv/m4v/ts
    on the slim base image, and the wrong content-type makes browsers pick
    the wrong demuxer (mkv-as-mp4 = infinite stall).
    """
    ext = os.path.splitext(path)[1].lower()
    return _VIDEO_MIME.get(ext, "video/mp4")

# ── Paths ────────────────────────────────────────────────────────────────

def _resolve_static_dir() -> Path:
    """Locate the frontend assets.

    In the Docker image main.py is copied to /app alongside a static/
    directory, so the default `backend/static` (== /app/static) already works.
    For local development from a source checkout there is no backend/static —
    fall back to the repo-layout `frontend/` directory so `uvicorn main:app`
    run from backend/ serves the SPA with no build step. A SCENESTER_STATIC_DIR
    env var overrides both.
    """
    env = _env("STATIC_DIR")
    if env:
        return Path(env)
    default = Path(__file__).parent / "static"
    if (default / "index.html").exists():
        return default
    return Path(__file__).parent.parent / "frontend"


STATIC_DIR = _resolve_static_dir()
# Wrapped: an unguarded mkdir at import time crashes the whole app when the
# mount is missing or unwritable (and blocks ever running as a non-root user).
CLIPS_DIR = Path(_env("CLIPS_DIR", "/tmp/clips"))
try:
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
except OSError as _e:
    log("clips.dir_unusable", level="error", path=str(CLIPS_DIR), error=str(_e))

# ── Derived-artifact cache ────────────────────────────────────────────────
# Frames and thumbnails are the hot path: every scrub/scroll used to re-seek
# the source file on a spinning disk and re-download a full-size poster. Both
# are deterministic for a given (media, timestamp) / media, so cache them on
# disk under /data (a bind mount — survives container recreation, unlike /tmp).
CACHE_DIR = Path(_env("CACHE_DIR", "/data/cache"))

# Set when /data is unusable and the cache fell back to a temp dir. That is
# survivable at runtime but means every container recreate loses the frame
# cache, so /healthz reports it instead of staying green.
_CACHE_FELL_BACK = False


def _pick_cache_root(preferred: Path) -> Path:
    """Return a usable cache root, creating it if needed.

    Importing this module must never fail for want of /data: the container bind
    mounts it, but a dev checkout and the test suite do not have it. Fall back to
    a temp directory (and, if even that fails, to the preferred path — writes are
    best-effort everywhere, so a missing directory just means nothing is cached).
    """
    global _CACHE_FELL_BACK
    candidates = [preferred]
    if _env("CACHE_DIR") is None:
        candidates.append(Path(tempfile.gettempdir()) / "scenester-cache")
    for candidate in candidates:
        try:
            (candidate / "frames").mkdir(parents=True, exist_ok=True)
            (candidate / "thumbs").mkdir(parents=True, exist_ok=True)
            (candidate / "beats").mkdir(parents=True, exist_ok=True)
            (candidate / "vtt").mkdir(parents=True, exist_ok=True)
            _CACHE_FELL_BACK = candidate != preferred
            return candidate
        except OSError:
            continue
    _CACHE_FELL_BACK = True
    return preferred


CACHE_ROOT = _pick_cache_root(CACHE_DIR)
FRAME_CACHE_DIR = CACHE_ROOT / "frames"
THUMB_CACHE_DIR = CACHE_ROOT / "thumbs"
BEAT_CACHE_DIR = CACHE_ROOT / "beats"
VTT_CACHE_DIR = CACHE_ROOT / "vtt"

# Frame extraction is the single most expensive thing the app does per unit of
# output (fresh ffmpeg process + seek into a multi-GB file). Unbounded parallel
# requests turned one film-strip build into a load-8.6 spike on a 4-core box,
# starving the encoder and the UI. Cap it; queueing beats thrashing.
FRAME_CONCURRENCY = max(1, int(_env("FRAME_CONCURRENCY", "2")))
_FRAME_SEM = asyncio.Semaphore(FRAME_CONCURRENCY)
# A wedged ffmpeg holds a semaphore slot forever; with FRAME_CONCURRENCY=2
# two hangs disable the whole film strip until a restart.
FRAME_TIMEOUT = float(_env("FRAME_TIMEOUT", "25"))
FRAME_WIDTH = int(_env("FRAME_WIDTH", "640"))
THUMB_WIDTH = int(_env("THUMB_WIDTH", "320"))

# Encoding a clip is the heaviest thing the box does (decode + scale + encode,
# often while Plex transcodes from the same spindles). Two at a time keeps a
# double-tap responsive without letting a burst of exports swamp 4 cores.
CLIP_CONCURRENCY = max(1, int(_env("CLIP_CONCURRENCY", "2")))
_CLIP_SEM = asyncio.Semaphore(CLIP_CONCURRENCY)

# In-process TTL caches. Plex metadata is effectively immutable for a title
# that is already on disk, and the library list only changes when the *arr
# stack imports something, so a short TTL costs nothing and saves a Plex
# roundtrip on every frame, thumb and clip request.
META_TTL = float(_env("META_TTL", "300"))
LIBRARY_TTL = float(_env("LIBRARY_TTL", "60"))
# The Now Playing banner polls /api/sessions and each call was a Plex
# roundtrip: 495 of them in 22.9 h of uptime. Fifteen seconds is invisible to a
# banner and well above the poll interval. 0 turns the cache off.
SESSIONS_TTL = float(_env("SESSIONS_TTL", "15"))

_meta_cache: dict[int, tuple[float, dict]] = {}
_sessions_cache: dict = {"items": None, "ts": 0.0}
# `raw` and `gzip` are the encoded body for the cached `items`, built once per
# refresh: serving bytes is a copy, while encoding 532 KB of JSON and gzipping
# it inside the request cost 46.6 ms of CPU for the gzip alone (measured).
_library_cache: dict = {"items": None, "ts": 0.0, "raw": b"", "gzip": b""}
_library_refreshing = {"task": None}
_LIBRARY_GZIP_LEVEL = 9   # what GZipMiddleware used before the body was cached


def _encode_library_body(items: list[dict]) -> tuple[bytes, bytes]:
    """Serialise the library listing once: raw JSON bytes and their gzip form.

    Byte-for-byte what the route used to emit through FastAPI's JSONResponse and
    GZipMiddleware (same separators, same level, same gzip framing via zlib), so
    the change is invisible to every client and to any cached ETag-like compare.
    """
    raw = json.dumps({"items": items}, ensure_ascii=False, allow_nan=False,
                     separators=(",", ":")).encode("utf-8")
    compressor = zlib.compressobj(_LIBRARY_GZIP_LEVEL, zlib.DEFLATED,
                                  16 + zlib.MAX_WBITS)
    gzipped = compressor.compress(raw) + compressor.flush()
    return raw, gzipped


async def _metadata(media_id: int) -> dict:
    """plex.get_metadata with a TTL cache. Raises ValueError if unknown."""
    hit = _meta_cache.get(media_id)
    now = time.time()
    if hit and now - hit[0] < META_TTL:
        meta = hit[1]
        # Bazarr (or a sidecar edit) can add a subtitle while the entry is
        # still fresh: re-check a missing one instead of serving None for the
        # rest of the TTL. The original timestamp is kept so the TTL is not
        # extended past the Plex fetch it was measured from.
        if meta.get("subtitle_path") is None and meta.get("file_path"):
            sub = plex._find_subtitle_path(meta["file_path"])
            if sub:
                meta = {**meta, "subtitle_path": sub}
                _meta_cache[media_id] = (hit[0], meta)
        return meta
    meta = await plex.get_metadata(media_id)
    _meta_cache[media_id] = (now, meta)
    # Bound the dict so a long browse session cannot grow it without limit.
    if len(_meta_cache) > 4096:
        for mid, _ in sorted(_meta_cache.items(), key=lambda kv: kv[1][0])[:1024]:
            _meta_cache.pop(mid, None)
    return meta


def _cache_path(directory: Path, key: str) -> Path:
    """Filesystem-safe cache path (keys are numeric, but ids can be tuples)."""
    return directory / (re.sub(r"[^0-9A-Za-z_.-]", "_", key))


async def _resize_image(raw: bytes, width: int) -> bytes:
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


CACHE_MAX_AGE = float(_env("CACHE_MAX_AGE_DAYS", "14")) * 86400


def _prune_cache(max_age: float = CACHE_MAX_AGE) -> int:
    """Drop cached frames/thumbs older than max_age. Returns files removed.

    Frames are keyed by media + timestamp, so a long browsing habit grows the
    directory without bound. Nothing is lost by expiring them: a stale frame is
    simply re-extracted on the next request.
    """
    cutoff = time.time() - max_age
    removed = 0
    for directory in (FRAME_CACHE_DIR, THUMB_CACHE_DIR, BEAT_CACHE_DIR, VTT_CACHE_DIR):
        try:
            for f in directory.iterdir():
                try:
                    if f.is_file() and f.stat().st_mtime < cutoff:
                        f.unlink()
                        removed += 1
                except OSError:
                    continue
        except OSError:
            continue
    return removed


# Generated clips are the user's *exports*, so pruning them is opt-in:
# SCENESTER_CLIP_MAX_AGE_DAYS unset (0) means never delete anything. Set it and
# the clips directory stops growing without bound (~1.7GB after a few months of
# normal use on this deployment).
CLIP_MAX_AGE = float(_env("CLIP_MAX_AGE_DAYS", "0")) * 86400


def _prune_clips(max_age: float = CLIP_MAX_AGE) -> int:
    """Delete generated clips older than max_age. No-op unless max_age > 0."""
    if max_age <= 0:
        return 0
    cutoff = time.time() - max_age
    removed = 0
    try:
        for f in CLIPS_DIR.iterdir():
            try:
                if (f.is_file() and f.suffix in (".mp4", ".gif")
                        and not f.name.startswith(".")
                        and f.stat().st_mtime < cutoff):
                    f.unlink()
                    removed += 1
            except OSError:
                continue
    except OSError:
        pass
    return removed


def _prune_partials(max_age: float = 3600) -> int:
    """Delete abandoned working files (a killed clip or cut leaves them behind).

    Covers encodes (`.part`), the multi-range working files (`.seg*` pieces and
    `.concat_*` lists), and the temp `.caption_*.srt` a captioned encode writes:
    a restart mid-caption otherwise leaves that SRT in the clips dir forever,
    because `_prune_clips` only runs when CLIP_MAX_AGE is set and it is off by
    default. Found by spotting one from a 240s clip in a directory of 8s ones.
    """
    cutoff = time.time() - max_age
    removed = 0
    patterns = ("*.part", ".seg*", ".concat_*", ".caption_*.srt")
    try:
        for pattern in patterns:
            for f in CLIPS_DIR.glob(pattern):
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink()
                        removed += 1
                except OSError:
                    continue
    except OSError:
        pass
    return removed


def _kill_active_encodes() -> list:
    """SIGKILL every live ffmpeg, returning the processes that were signalled.

    Cancelling the asyncio task only unwinds Python; the child process would
    keep encoding into its .part until the container namespace is torn down.
    Called before the tasks are cancelled so nothing is left writing while the
    loop shuts down.
    """
    killed: list = []
    for proc in list(_ACTIVE_ENCODES):
        if proc.returncode is not None:
            continue
        try:
            proc.kill()
            killed.append(proc)
        except (ProcessLookupError, OSError):
            continue
    return killed

async def _shutdown_work(background: list) -> None:
    """Stop encodes, background tasks and working files when the app stops.

    Cancelling without awaiting tears the loop down under the tasks ("Task was
    destroyed but it is pending") and can abort a to_thread mid-write, so this
    cancels, awaits, then sweeps. Unfinished jobs are marked done-with-error
    rather than deleted: a client that is still polling during the grace window
    gets a reason instead of a progress bar stuck at 0%.

    Boot does the same sweep with `_prune_partials(0)`; this makes a restart
    cheap (nothing to clean up next time) rather than merely safe.
    """
    global _SHUTTING_DOWN
    _SHUTTING_DOWN = True
    killed = _kill_active_encodes()
    pending = [
        t for t in (list(background) + list(_clip_tasks) + list(_BEAT_JOBS.values())
                    + list(_PREWARM_JOBS))
        if not t.done()
    ]
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    if killed:
        # Reap them before the loop goes away: otherwise Python exits under a
        # live child and every later check of returncode reads None.
        await asyncio.wait_for(
            asyncio.gather(*(p.wait() for p in killed), return_exceptions=True),
            timeout=5,
        )
    swept = _prune_partials(0)
    interrupted = 0
    for job in clip_jobs.values():
        if not job.get("done"):
            job["done"] = True
            job["error"] = "interrupted: Scenester restarted — request the clip again"
            interrupted += 1
    if killed or pending or swept or interrupted:
        # One line, counted fields: this is the single place a restart is
        # explained, and `jq -r 'select(.event=="shutdown")'` reads it back.
        log("shutdown", killed_encodes=len(killed), cancelled_tasks=len(pending),
            swept_files=swept, interrupted_jobs=interrupted)


async def _cache_prune_loop() -> None:
    """Re-run the frame/thumb prune once a day for the life of the process."""
    while True:
        await asyncio.sleep(86400)
        try:
            await asyncio.to_thread(_prune_cache)
        except Exception:
            pass


# ── Request models ───────────────────────────────────────────────────────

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
    caption_style: Literal["outline", "box"] = "outline"
    format: Literal["mp4", "gif"] = "mp4"
    # Which audio stream to encode, as an ordinal (`0` is `-map 0:a:0`).
    # None means "use the item's default track", which comes from Plex's
    # `selected` marker rather than from stream order: on files with a dub the
    # dub sits first, and mapping a:0 exported the wrong language.
    audio_track: int | None = Field(default=None, ge=0, le=31)


# ── Static frontend ──────────────────────────────────────────────────────

@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


# PWA root-level files: service worker + manifest MUST be served from the
# app root (not /static/) so their scope covers the whole app at both the
# Caddy /scenester/ URL and the direct :8096 URL.
@app.get("/sw.js")
async def service_worker():
    return FileResponse(STATIC_DIR / "sw.js")


@app.get("/manifest.json")
async def manifest():
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


# StaticFiles takes Content-Type from mimetypes, and the slim image ships no
# /etc/mime.types, so .woff2 falls through to application/octet-stream. Chrome
# sniffs the format and loads it anyway; Safari refuses a font served with the
# wrong type, and a phone is where this app is used. Registered before the mount
# so it covers every static request.
mimetypes.add_type("font/woff2", ".woff2")

# Serve /static/... from frontend/static/
static_path = STATIC_DIR / "static"
if static_path.exists():
    app.mount("/static", StaticFiles(directory=str(static_path)), name="static")


# ── Health ────────────────────────────────────────────────────────────────

@app.get("/healthz")
async def healthz():
    """Real readiness probe: the things that make the app useless if broken.

    The old probe (and deploy.sh's) hit "/" and /api/auth/status, which are a
    static file and an in-memory boolean — both stay 200 with Plex unreachable,
    /media unmounted, /data unwritable, or ffmpeg missing.
    """
    problems: list[str] = []

    probe_file = CACHE_ROOT / ".healthz"
    try:
        probe_file.write_text("ok")
        probe_file.unlink()
    except OSError as e:
        problems.append(f"cache dir not writable: {e}")
    if _CACHE_FELL_BACK:
        problems.append("/data unusable — cache fell back to a temp dir")
    if shutil.which("ffmpeg") is None:
        problems.append("ffmpeg not on PATH")
    if shutil.which("ffprobe") is None:
        problems.append("ffprobe not on PATH")
    if not os.path.isdir("/media"):
        problems.append("/media not mounted")

    body = {
        "ok": not problems,
        "problems": problems,
        "version": APP_VERSION,
        "clips_dir": str(CLIPS_DIR),
        "cache_root": str(CACHE_ROOT),
        "authenticated": plex.is_authenticated(),
        "access_token_required": bool(ACCESS_TOKEN),
        # Load, not health: still 200, because a queue is a wait and not a fault.
        # A monitor can alert on oldest_wait_seconds without the container being
        # reported unhealthy and restarted mid-encode.
        "clip_queue": {
            "waiting": len(_CLIP_QUEUE),
            "running": _CLIP_RUNNING,
            "capacity": CLIP_QUEUE_MAX,
            "oldest_wait_seconds": (round(time.time() - min(_CLIP_QUEUE.values()), 1)
                                    if _CLIP_QUEUE else None),
        },
    }
    return Response(
        content=__import__("json").dumps(body),
        media_type="application/json",
        status_code=503 if problems else 200,
    )


# ── Metrics endpoint ──────────────────────────────────────────────────────

@app.get("/metrics")
async def metrics():
    """Counters and timings in Prometheus text format.

    Outside the access gate on purpose, like /healthz: it is a probe, and a
    scraper that needs a secret is a scraper nobody configures. It carries
    counts and durations only, never a title, a filename or a media id, so
    nothing here leaks what the library contains.
    """
    out: list[str] = []

    out.append("# HELP scenester_info Build information; the value is always 1.")
    out.append("# TYPE scenester_info gauge")
    out.append(_metric_line("scenester_info", f'version="{APP_VERSION}"', 1))

    out.append("# TYPE scenester_uptime_seconds gauge")
    out.append(_metric_line("scenester_uptime_seconds", "",
                            round(time.time() - _MET_STARTED, 1)))

    # Encode admission. waiting is the number of requests parked behind
    # CLIP_CONCURRENCY; before this existed, a queued export showed 0% with no
    # explanation because the semaphore was acquired inside the task.
    out.append("# TYPE scenester_clip_queue_depth gauge")
    out.append(_metric_line("scenester_clip_queue_depth", "", _CLIP_WAITING))
    out.append("# TYPE scenester_clip_running gauge")
    out.append(_metric_line("scenester_clip_running", "", _CLIP_RUNNING))
    out.append("# TYPE scenester_clip_concurrency gauge")
    out.append(_metric_line("scenester_clip_concurrency", "", CLIP_CONCURRENCY))

    out.append("# TYPE scenester_clip_seconds histogram")
    out.append("# HELP scenester_clip_seconds Encode wall time by encoder tier.")
    for tier, hist in sorted(_MET_CLIP_S.items()):
        _render_histogram(out, "scenester_clip_seconds", f'tier="{tier}"', hist)

    out.append("# TYPE scenester_clip_wait_seconds histogram")
    out.append("# HELP scenester_clip_wait_seconds Accepted to a free slot.")
    _render_histogram(out, "scenester_clip_wait_seconds", "", _MET_CLIP_WAIT)

    out.append("# TYPE scenester_clip_total counter")
    for (tier, result), n in sorted(_MET_CLIP_TOTAL.items()):
        out.append(_metric_line("scenester_clip_total",
                                f'tier="{tier}",result="{result}"', n))

    out.append("# TYPE scenester_frame_seconds histogram")
    out.append("# HELP scenester_frame_seconds Frame extraction wall time.")
    _render_histogram(out, "scenester_frame_seconds", "", _MET_FRAME_S)
    out.append("# TYPE scenester_frame_total counter")
    for result, n in sorted(_MET_FRAME_TOTAL.items()):
        out.append(_metric_line("scenester_frame_total", f'result="{result}"', n))

    out.append("# TYPE scenester_cache_total counter")
    for (name, result), n in sorted(_MET_CACHE.items()):
        out.append(_metric_line("scenester_cache_total",
                                f'cache="{name}",result="{result}"', n))

    out.append("# TYPE scenester_beat_scan_seconds histogram")
    _render_histogram(out, "scenester_beat_scan_seconds", "", _MET_BEAT_S)
    out.append("# TYPE scenester_beat_scan_total counter")
    for result, n in sorted(_MET_BEAT_TOTAL.items()):
        out.append(_metric_line("scenester_beat_scan_total",
                                f'result="{result}"', n))
    out.append("# TYPE scenester_beat_queue_depth gauge")
    # One scan runs at a time (BEAT_CONCURRENCY=1), so everything else in the
    # job table is waiting.
    out.append(_metric_line("scenester_beat_queue_depth", "",
                            max(0, len(_BEAT_JOBS) - 1)))

    out.append("# TYPE scenester_http_seconds histogram")
    for route, hist in sorted(_MET_HTTP.items()):
        _render_histogram(out, "scenester_http_seconds", f'route="{route}"', hist)
    out.append("# TYPE scenester_http_total counter")
    for (route, status), n in sorted(_MET_HTTP_TOTAL.items()):
        out.append(_metric_line("scenester_http_total",
                                f'route="{route}",status="{status}"', n))

    out.append("# TYPE scenester_clips_bytes gauge")
    out.append(_metric_line("scenester_clips_bytes", "", _clips_dir_bytes()))

    return Response("\n".join(out) + "\n",
                    media_type="text/plain; version=0.0.4; charset=utf-8")


# ── API: Auth ─────────────────────────────────────────────────────────────

class UnlockRequest(BaseModel):
    token: str = ""


# PINs are created for a specific client and must be approved by that same
# client. Without the binding, any reachable client could start its own PIN,
# approve it with its own Plex account and overwrite the stored token — the
# "login" became a takeover. The nonce rides in an HttpOnly cookie so a caller
# who knows the PIN id (they are sequential on plex.tv) still cannot claim it.
_PIN_COOKIE = "scenester_pin"
_PIN_TTL = 600
_PIN_MAX = 50
_PINS: dict[int, tuple[str, float]] = {}


def _prune_pins() -> None:
    now = time.time()
    for pin_id, (_, created) in list(_PINS.items()):
        if now - created > _PIN_TTL:
            _PINS.pop(pin_id, None)


@app.get("/api/auth/status")
async def auth_status(request: Request):
    """Whether Plex is connected, and whether this client may talk to the API."""
    return {
        "authenticated": plex.is_authenticated(),
        "locked": bool(ACCESS_TOKEN) and not _request_authorized(request),
        "access_token_required": bool(ACCESS_TOKEN),
        "version": APP_VERSION,
    }


@app.post("/api/auth/unlock")
async def auth_unlock(body: UnlockRequest, request: Request, response: Response):
    """Exchange the access token for a cookie, so the browser sends it automatically."""
    if not ACCESS_TOKEN:
        return {"ok": True, "required": False}
    # Compare digests, not strings: a length- and time-varying comparison leaks
    # the token one character at a time to anyone who can measure it.
    if not body.token or not hmac.compare_digest(body.token.strip(), ACCESS_TOKEN):
        raise HTTPException(status_code=401, detail="wrong access token")
    response.set_cookie(
        _ACCESS_COOKIE,
        _access_cookie_value(),
        max_age=_ACCESS_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        path="/",
    )
    return {"ok": True, "required": True}


@app.post("/api/auth/pin")
async def auth_create_pin(request: Request, response: Response):
    """Start the Plex OAuth PIN flow.

    Returns a code the user enters at https://plex.tv/link."""
    try:
        pin = await plex.create_pin()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex.tv error: {e}")

    _prune_pins()
    if len(_PINS) >= _PIN_MAX:
        # Drop the oldest rather than growing without bound; a PIN that has
        # fallen off the map can still be re-created by the client.
        _PINS.pop(min(_PINS, key=lambda k: _PINS[k][1]), None)
    nonce = secrets.token_urlsafe(24)
    _PINS[pin["id"]] = (nonce, time.time())
    response.set_cookie(
        _PIN_COOKIE,
        f"{pin['id']}.{nonce}",
        max_age=_PIN_TTL,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        path="/",
    )
    return pin


@app.get("/api/auth/pin/{pin_id}")
async def auth_check_pin(pin_id: int, request: Request):
    """Check whether the user has approved the PIN at plex.tv/link.

    Only the client that created the PIN may collect its token."""
    _prune_pins()
    entry = _PINS.get(pin_id)
    supplied = request.cookies.get(_PIN_COOKIE, "")
    expected = f"{pin_id}.{entry[0]}" if entry else ""
    if not expected or not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=403,
            detail="this Plex PIN was not started by this client",
        )
    try:
        result = await plex.check_pin(pin_id)
        if result.get("status") == "done":
            _PINS.pop(pin_id, None)
        return result
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex.tv error: {e}")


@app.post("/api/auth/logout")
async def auth_logout(response: Response):
    """Clear the stored Plex token (and this client's access cookie)."""
    plex.clear_token()
    response.delete_cookie(_ACCESS_COOKIE, path="/")
    return {"authenticated": False}


# ── API: Sessions ────────────────────────────────────────────────────────

@app.get("/api/sessions")
async def sessions():
    """Return currently active Plex sessions."""
    # Cached for SESSIONS_TTL: the Now Playing banner polls this and every
    # call used to be a Plex roundtrip (495 of them in 22.9 h of uptime).
    now = time.time()
    cached = _sessions_cache["items"]
    if cached is not None and (now - _sessions_cache["ts"]) < SESSIONS_TTL:
        return {"sessions": cached}
    try:
        items = await plex.get_sessions()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")
    _sessions_cache["items"] = items
    _sessions_cache["ts"] = time.time()
    return {"sessions": items}


# ── API: Library ─────────────────────────────────────────────────────────

@app.get("/api/library")
async def library(request: Request):
    """Browse full library (movies + TV episodes).

    Cached: the list only changes when the *arr stack imports something, and
    rebuilding it means pulling every item out of Plex (~0.9s, ~490KB) on a
    request the client makes on every page load. Serve the cached copy
    immediately and refresh in the background once it goes stale. The response
    bytes are encoded and gzipped once per refresh, beside the cached list.
    """
    now = time.time()
    cached = _library_cache.get("items")
    fresh = cached is not None and (now - _library_cache["ts"]) < LIBRARY_TTL

    if cached is not None and fresh:
        return _library_response(request)

    if cached is not None:
        # Stale: serve it now, refresh behind the client's back.
        task = _library_refreshing.get("task")
        if task is None or task.done():
            _library_refreshing["task"] = asyncio.create_task(_refresh_library())
        return _library_response(request)

    # Cold: must block once.
    try:
        await _refresh_library()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")
    return _library_response(request)


def _library_response(request: Request) -> Response:
    """The cached body, gzipped only when the client accepts it.

    Vary is set either way so nothing between here and the browser serves the
    gzip bytes to a client that did not ask for them. The response carries
    Content-Encoding already, which is what makes GZipMiddleware pass it
    through instead of compressing 532 KB a second time.
    """
    accepts_gzip = "gzip" in (request.headers.get("accept-encoding") or "").lower()
    if accepts_gzip:
        return Response(content=_library_cache["gzip"],
                        media_type="application/json",
                        headers={"Content-Encoding": "gzip",
                                 "Vary": "Accept-Encoding"})
    return Response(content=_library_cache["raw"],
                    media_type="application/json",
                    headers={"Vary": "Accept-Encoding"})


async def _refresh_library() -> list[dict]:
    """Fetch the library from Plex, update the cache and re-encode the body."""
    items = await plex.get_library_sections()
    raw, gzipped = _encode_library_body(items)
    _library_cache["items"] = items
    _library_cache["raw"] = raw
    _library_cache["gzip"] = gzipped
    _library_cache["ts"] = time.time()
    return items


@app.get("/api/library/{media_id}")
async def library_item(media_id: int):
    """Get single item detail."""
    try:
        return await _metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")


# ── API: Thumbnails ──────────────────────────────────────────────────────

@app.get("/api/thumb/{media_id}")
async def thumb(media_id: int):
    """Proxy Plex thumbnail through the backend, downscaled and disk-cached.

    Plex hands back the source poster verbatim — often the full-resolution
    poster.jpg (sampled up to 1.4MB, avg ~375KB). A browse grid pulls dozens
    of these, so resize once to THUMB_WIDTH and serve the cached copy from
    then on.
    """
    dest = _cache_path(THUMB_CACHE_DIR, f"{media_id}.jpg")
    if dest.exists():
        _met_inc(_MET_CACHE, ("thumb", "hit"))
        return FileResponse(
            dest,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    _met_inc(_MET_CACHE, ("thumb", "miss"))

    try:
        meta = await _metadata(media_id)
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

    data = await _resize_image(raw, THUMB_WIDTH)
    try:
        dest.write_bytes(data)
    except OSError:
        pass  # cache is best-effort; still serve the bytes

    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400"})


# ── API: Frame extraction ────────────────────────────────────────────────

# One in-flight extraction per cache filename. The strip and the beat panel ask
# for the same cover frames at once (a cold beat panel is ~70 seeks in flight),
# so a second request for a (media, t) that is already extracting awaits the
# first one's task instead of spawning a duplicate ffmpeg and throwing one
# result away.
_FRAME_INFLIGHT: dict[str, asyncio.Task] = {}


def _frame_cache_path(media_id: int, t: float) -> Path:
    """The cache file one (media, timestamp) frame lives in.

    One rule, so the route and the background beat prewarm cannot disagree
    about the key: both format the same float with the same precision.
    """
    return _cache_path(FRAME_CACHE_DIR, f"{media_id}_{t:.2f}.jpg")


async def _extract_frame(media_id: int, t: float, file_path: str,
                         cached: Path) -> bytes:
    """Run one ffmpeg frame extraction, write the cache file, return the JPEG.

    Raises HTTPException on failure: the route turns that into a status, the
    prewarm catches it and stops.
    """
    _met_inc(_MET_CACHE, ("frame", "miss"))
    log("frame.spawn", media_id=media_id, t=round(t, 2))
    # Fast-seek to timestamp, extract one frame as JPEG (scaled for preview)
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(t),
        "-i", file_path,
        "-vframes", "1",
        "-vf", f"scale={FRAME_WIDTH}:-1",
        "-q:v", "4",
        "-f", "image2pipe",
        "-",
    ]

    started = time.perf_counter()
    async with _FRAME_SEM:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), FRAME_TIMEOUT)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            _met_inc(_MET_FRAME_TOTAL, "timeout")
            raise HTTPException(status_code=504, detail="Frame extraction timed out")

    if proc.returncode != 0 or not stdout:
        _met_inc(_MET_FRAME_TOTAL, "error")
        raise HTTPException(status_code=500, detail="Frame extraction failed")

    _MET_FRAME_S.observe(time.perf_counter() - started)
    _met_inc(_MET_FRAME_TOTAL, "ok")

    try:
        cached.write_bytes(stdout)
    except OSError:
        pass  # cache is best-effort

    return stdout


async def _frame_task(name: str, media_id: int, t: float, file_path: str,
                      cached: Path) -> bytes:
    """`_extract_frame` that also owns the single-flight slot for its name."""
    try:
        return await _extract_frame(media_id, t, file_path, cached)
    finally:
        _FRAME_INFLIGHT.pop(name, None)


async def _frame_bytes(media_id: int, t: float, file_path: str,
                       cached: Path) -> bytes:
    """The JPEG for one (media, timestamp), extracting at most once at a time.

    The first caller spawns ffmpeg; everybody asking for the same cache name
    awaits that task. `shield` so a client that walks away mid-request does not
    cancel an extraction another caller (or the prewarm) is waiting on.
    """
    name = cached.name
    task = _FRAME_INFLIGHT.get(name)
    if task is None:
        task = asyncio.create_task(
            _frame_task(name, media_id, t, file_path, cached))
        _FRAME_INFLIGHT[name] = task
    else:
        _met_inc(_MET_CACHE, ("frame", "coalesced"))
    return await asyncio.shield(task)


@app.get("/api/frame/{media_id}")
async def get_frame(media_id: int, t: float = 0):
    """Extract a single JPEG frame at timestamp t (seconds) from the original media file.

    Frames are deterministic for a (media, timestamp) pair and were previously
    re-extracted on every request: a fresh Plex metadata call plus a fresh
    ffmpeg process seeking into a multi-GB file on a spinning disk. The strip
    alone asks for 8-16 of them, so cache to disk and cap concurrency.
    """
    cached = _frame_cache_path(media_id, t)
    if cached.exists():
        _met_inc(_MET_CACHE, ("frame", "hit"))
        return FileResponse(
            cached,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    try:
        meta = await _metadata(media_id)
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
        cached = _frame_cache_path(media_id, t)
        if cached.exists():
            _met_inc(_MET_CACHE, ("frame", "hit"))
            return FileResponse(
                cached,
                media_type="image/jpeg",
                headers={"Cache-Control": "public, max-age=3600"},
            )

    data = await _frame_bytes(media_id, t, file_path, cached)
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=3600"})


# ── API: Beat index ──────────────────────────────────────────────────────
#
# The index is built once per film and cached: one decode pass (~30x realtime
# on 1080p with no GPU) turns the film into shots, colour descriptors, pauses,
# fades and subtitle lines. Beats are re-merged from that on every request, so
# the granularity presets cost microseconds and never touch the source file
# again. Building is a background job because a feature film takes minutes.

BEAT_CONCURRENCY = max(1, int(_env("BEAT_CONCURRENCY", "1")))
# Optional cap on the decoder threads a scan's ffmpeg may use. Unset leaves
# ffmpeg to choose, which is the measured default; 1-2 is the polite setting on
# the 4-core host that also runs Plex.
_beat_threads = _env("BEAT_FFMPEG_THREADS")
BEAT_FFMPEG_THREADS = max(1, int(_beat_threads)) if _beat_threads else None
_BEAT_SEM = asyncio.Semaphore(BEAT_CONCURRENCY)
_BEAT_JOBS: dict[int, asyncio.Task] = {}
# Last reported percentage per film, so a poll can show "43%" instead of a
# spinner with no idea whether it is nearly done.
_BEAT_PROGRESS: dict[int, int] = {}
# The film currently holding the scan slot. Scans are serialised (BEAT_CONCURRENCY
# defaults to 1), so without this a queued film reports 0% exactly like one that
# just started, and the UI cannot tell "waiting" from "working".
_BEAT_ACTIVE: int | None = None


def _beat_index_path(media_id: int) -> Path:
    return _cache_path(BEAT_CACHE_DIR, f"{media_id}.json")


async def _beat_build(media_id: int, file_path: str, subtitle_path: str | None) -> None:
    """Scan one film into a cached index. Runs off the event loop."""
    global _BEAT_ACTIVE
    try:
        async with _BEAT_SEM:
            _BEAT_ACTIVE = media_id
            lines = []
            if subtitle_path and os.path.isfile(subtitle_path):
                lines = await asyncio.to_thread(captions.parse_srt, subtitle_path)
            _BEAT_PROGRESS[media_id] = 0
            index = await asyncio.to_thread(
                beats.build_index, media_id, file_path, lines,
                lambda pct: _BEAT_PROGRESS.__setitem__(media_id, pct),
                BEAT_FFMPEG_THREADS,
            )
            await asyncio.to_thread(beats.dump, index, str(_beat_index_path(media_id)))
            log("beats.built", media_id=media_id, shots=len(index["shots"]),
                seconds=index.get("scan_seconds"))
            _MET_BEAT_S.observe(float(index.get("scan_seconds") or 0))
            _met_inc(_MET_BEAT_TOTAL, "ok")
            # The cover frames the panel will ask for, fetched before it asks.
            # Its own task: a prewarm failure is logged and dropped, never a
            # failed build.
            warm = asyncio.create_task(
                _prewarm_beat_frames(media_id, file_path, index))
            _PREWARM_JOBS.add(warm)
            warm.add_done_callback(_PREWARM_JOBS.discard)
    except Exception as e:
        _met_inc(_MET_BEAT_TOTAL, "error")
        log("beats.failed", level="error", media_id=media_id, error=str(e))
    finally:
        _BEAT_JOBS.pop(media_id, None)
        _BEAT_PROGRESS.pop(media_id, None)
        if _BEAT_ACTIVE == media_id:
            _BEAT_ACTIVE = None


# A built index leaves the beat panel cold: its rows ask for one cover frame
# each (the `thumb` timestamp in every beat), and on a fresh build none of them
# is cached. Warming them in the background, one at a time and inside the same
# _FRAME_SEM as a request, means the panel's second open is all cache hits while
# an interactive request only ever waits behind one prewarm slot.
_PREWARM_JOBS: set[asyncio.Task] = set()
_PREWARM_SEM = asyncio.Semaphore(1)


async def _prewarm_beat_frames(media_id: int, file_path: str,
                               index: dict) -> None:
    """Extract a film's beat cover frames into the frame cache, sequentially.

    Best-effort by construction: it runs as its own task, every failure is
    logged and swallowed, and the first failed extraction ends the run instead
    of hammering a broken path for a hundred more frames. Frames already on disk
    are skipped, so re-running after a restart costs nothing.
    """
    warmed = cached_hits = 0
    try:
        async with _PREWARM_SEM:
            beat_list = beats.render(index, "default")["beats"]
            for b in beat_list:
                t = float(b.get("thumb") or b.get("start") or 0.0)
                path = _frame_cache_path(media_id, t)
                if path.exists():
                    cached_hits += 1
                    continue
                try:
                    await _frame_bytes(media_id, t, file_path, path)
                    warmed += 1
                except Exception as e:
                    log("frames.prewarm_stopped", level="warning",
                        media_id=media_id, t=round(t, 2),
                        warmed=warmed, error=str(e))
                    return
            log("frames.prewarmed", media_id=media_id, beats=len(beat_list),
                warmed=warmed, cached=cached_hits)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        log("frames.prewarm_failed", level="warning", media_id=media_id,
            error=str(e))


@app.get("/api/beats/jobs")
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
        for p in BEAT_CACHE_DIR.glob("*.json"):
            if p.stem.isdigit():
                indexed.append(int(p.stem))
    except OSError:
        pass
    jobs = [
        {"media_id": mid,
         "progress": _BEAT_PROGRESS.get(mid, 0),
         "queued": mid != _BEAT_ACTIVE}
        for mid in _BEAT_JOBS
    ]
    return {"indexed": sorted(indexed), "jobs": jobs}


@app.get("/api/beats/{media_id}")
async def get_beats(media_id: int, preset: str = "default"):
    """Beats for one title, at the requested granularity.

    `status` is what the client switches on: `ready` carries the beats, `none`
    means this title has never been indexed, `building` means a scan is in
    flight (poll again). An index whose source file changed since it was built
    is reported as `none` rather than served stale.
    """
    try:
        meta = await _metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")

    file_path = meta.get("file_path", "")
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    index = await asyncio.to_thread(beats.load, _beat_index_path(media_id))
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

    building = media_id in _BEAT_JOBS
    return {
        "status": "building" if building else "none",
        "media_id": media_id,
        "presets": list(beats.PRESETS),
        "progress": _BEAT_PROGRESS.get(media_id, 0),
        # A film waiting on the scan slot reports 0% until it starts; this is
        # what lets the panel say "waiting" instead of looking stalled.
        "queued": building and media_id != _BEAT_ACTIVE,
        "beats": [],
    }


@app.post("/api/beats/{media_id}")
async def build_beats(media_id: int):
    """Start indexing one title. One build per film; a second request is a 409."""
    try:
        meta = await _metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Plex error: {e}")

    file_path = meta.get("file_path", "")
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Media file not found on disk")

    index = await asyncio.to_thread(beats.load, _beat_index_path(media_id))
    if index and not beats.is_stale(index, file_path):
        return {"status": "ready", "media_id": media_id}

    if media_id in _BEAT_JOBS:
        raise HTTPException(status_code=409,
                            detail="A beat index for this title is already building")

    _BEAT_JOBS[media_id] = asyncio.create_task(
        _beat_build(media_id, file_path, meta.get("subtitle_path"))
    )
    return JSONResponse({"status": "building", "media_id": media_id,
                         "presets": list(beats.PRESETS)}, status_code=202)


# ── API: Media streaming ──────────────────────────────────────────────────


@app.get("/api/media/{media_id}/stream")
async def stream_media(media_id: int):
    """Serve the original media file with range request support for
    HTML5 video seeking.

    The browser's native <video> element handles seeking via HTTP Range
    requests directly against the original file.
    """
    try:
        meta = await _metadata(media_id)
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
    mime_type = _video_mime(file_path)

    return FileResponse(
        file_path,
        media_type=mime_type,
        headers={
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=3600",
        },
    )


# ── API: Subtitles ──────────────────────────────────────────────────────


@app.get("/api/subtitle/lines/{media_id}")
async def subtitle_lines(media_id: int):
    """Return parsed subtitle lines as JSON for caption-line selection.

    Same .srt discovery as serve_subtitle, but as [{start, end, text}]
    with times in seconds, so the frontend can offer tap-to-mark clip
    selection around a spoken line.
    """
    try:
        meta = await _metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    subtitle_path = meta.get("subtitle_path")
    if not subtitle_path or not os.path.isfile(subtitle_path):
        return {"lines": []}
    return {"lines": captions.parse_srt(subtitle_path)}


def _srt_to_vtt(srt_content: str) -> str:
    """SRT text to WebVTT text: header plus comma-to-period in timestamps."""
    vtt = "WEBVTT\n\n"
    vtt += re.sub(
        r'(\d{2}:\d{2}:\d{2}),(\d{3})',
        r'\1.\2',
        srt_content
    )
    return vtt


def _vtt_cache_path(media_id: int, subtitle_path: str) -> Path | None:
    """Cache file for one film's WebVTT, keyed on the subtitle's fingerprint.

    Same rule as the quote and beat indexes: the key carries the source's size
    and mtime, so a rewritten SRT is a new file rather than stale text, and a
    subtitle that has vanished returns None. The conversion used to re-read a
    multi-megabyte .srt off the spinners on every request (p50 78 ms).
    """
    source = _quote_source(subtitle_path)
    if source is None:
        return None
    return _cache_path(VTT_CACHE_DIR,
                       f"{media_id}_{source['size']}_{source['mtime']}.vtt")


@app.get("/api/subtitle/{media_id}")
async def serve_subtitle(media_id: int):
    """Serve the subtitle file as WebVTT for browser <track> support.

    Reads the .srt file found alongside the media, converts timestamps
    from SRT (commas) to WebVTT (periods), and returns with
    Content-Type: text/vtt. Browsers render this natively via <track>.
    """
    # The converted file is cached on disk under its source fingerprint, so only
    # the first request pays for the read off the spinners and the regex.
    try:
        meta = await _metadata(media_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    subtitle_path = meta.get("subtitle_path")
    if not subtitle_path or not os.path.isfile(subtitle_path):
        raise HTTPException(status_code=404, detail="No subtitle file found")

    cached = _vtt_cache_path(media_id, subtitle_path)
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

    vtt = _srt_to_vtt(srt_content)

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


# ── Quote search (subtitle lines across the whole library) ──────────────

_quote_index: list[dict] | None = None
_quote_index_ts: float = 0.0
_quote_index_sig: tuple | None = None
_quote_index_lock = asyncio.Lock()
# Six hours (was one): a rebuild parses every subtitle file in the library
# (~2100 films → ~1.2M lines, tens of seconds of seeks on a spinning disk).
# The library fingerprint below skips the rebuild entirely when nothing changed;
# override with SCENESTER_QUOTE_INDEX_TTL when adding SRTs mid-session.
_QUOTE_INDEX_TTL_SECONDS = float(_env("QUOTE_INDEX_TTL", str(6 * 3600)))
# Safety ceiling only: the real result set is unbounded (per-movie cap
# keeps it diverse), but a pathological query ("the", "a") must not ship
# a multi-MB response. The frontend shows a refine note when hit.
_QUOTE_MAX_MATCHES = 1000
_QUOTE_LINES_PER_MOVIE = 3
# Persisted form of the index. A restart used to mean re-parsing every subtitle
# in the library (2,100 files scattered across spinners: thousands of seeks, tens
# of seconds) before the first Lines search could answer. One JSON file loads in
# a second or two, and each film's entry carries the fingerprint (path, size,
# mtime) of the subtitle it was parsed from, so only new or edited subtitles are
# re-parsed. Same rule as the beat index: a changed source invalidates, and
# nothing is ever served blind.
QUOTE_INDEX_VERSION = 1
_QUOTE_CACHE = CACHE_ROOT / "quotes.json"


def _quote_source(sub_path: str) -> dict | None:
    """Fingerprint of one subtitle file: path, size, mtime.

    Size and mtime are what Bazarr touches when it rewrites an SRT, so an edited
    subtitle re-parses while an untouched one costs a single stat.
    """
    try:
        st = os.stat(sub_path)
    except OSError:
        return None
    return {"path": sub_path, "size": st.st_size, "mtime": int(st.st_mtime)}


def _load_quote_cache(path: Path) -> dict[int, dict]:
    """Previously parsed films, keyed by media id.

    Any problem (missing, unreadable, wrong version, bad JSON) returns {} and the
    caller rebuilds: a corrupt cache must never be a startup failure.
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict) or raw.get("version") != QUOTE_INDEX_VERSION:
        return {}
    out: dict[int, dict] = {}
    for key, entry in (raw.get("entries") or {}).items():
        try:
            out[int(key)] = entry
        except (TypeError, ValueError):
            continue
    return out


def _save_quote_cache(path: Path, entries: dict[int, dict]) -> None:
    """Write the cache atomically: a killed boot must not truncate it."""
    tmp = path.with_suffix(".part")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": QUOTE_INDEX_VERSION, "entries": entries}, fh,
                      ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def _parse_subtitles(items: list[dict], cached: dict[int, dict] | None = None):
    """Build the quote index, reusing cached lines for unchanged subtitles.

    Synchronous and CPU/disk heavy by nature: callers MUST run it off the event
    loop via asyncio.to_thread, or every other request — and the whole UI —
    stalls for the duration.

    Returns (index, entries, parsed) where index is the list the search reads,
    entries is what gets persisted (media_id -> {source, lines}) and parsed is
    how many subtitles had to be read from disk.

    Each entry: {media_id, title, year, lines} where lines is a list of
    (start, end, text) tuples (cheaper than dicts at ~1.2M lines).
    """
    cached = cached or {}
    index: list[dict] = []
    entries: dict[int, dict] = {}
    parsed = 0
    for item in items:
        mid = item["media_id"]
        fp = item.get("file_path") or ""
        if not fp:
            continue
        sub_path = plex._find_subtitle_path(fp)
        if not sub_path:
            continue
        source = _quote_source(sub_path)
        if source is None:
            continue
        entry = cached.get(mid)
        if not entry or entry.get("source") != source:
            lines = captions.parse_srt(sub_path)
            if not lines:
                continue
            entry = {"source": source,
                     "lines": [[ln["start"], ln["end"], ln["text"]] for ln in lines]}
            parsed += 1
        entries[mid] = entry
        index.append({
            # Title and year come from the library listing, never from the
            # cache, so a renamed film does not show its old name.
            "media_id": mid,
            "title": item["title"],
            "year": item.get("year") or "",
            "lines": entry["lines"],
        })
    return index, entries, parsed


async def _build_quote_index() -> tuple[list[dict], tuple]:
    """Fetch the library, then parse whatever subtitles are not cached.

    Returns (index, fingerprint). The fingerprint is the set of (media_id,
    file_path, subtitle source) triples the index was built from: the subtitle
    part (path, size, mtime) is what makes a newly added or edited SRT count as
    a change, so the fresh index is installed rather than discarded as
    "library unchanged" (``parsed > 0`` with the old signature did exactly
    that). An unchanged library can still renew the TTL instead of re-checking
    thousands of files.
    """
    items = await plex.get_library_sections()
    started = time.monotonic()
    cached = await asyncio.to_thread(_load_quote_cache, _QUOTE_CACHE)
    index, entries, parsed = await asyncio.to_thread(_parse_subtitles, items, cached)
    sub_sig = {mid: (e["source"]["path"], e["source"]["size"], e["source"]["mtime"])
               for mid, e in entries.items()}
    sig = tuple(sorted(
        (i.get("media_id", 0), i.get("file_path") or "", sub_sig.get(i.get("media_id", 0)))
        for i in items
    ))
    # Save when anything was parsed or when the library shrank (entries dropped);
    # an unchanged library must not rewrite a 100 MB file on every boot.
    if parsed or len(entries) != len(cached):
        await asyncio.to_thread(_save_quote_cache, _QUOTE_CACHE, entries)
    log("quotes.index_built", parsed=parsed, reused=len(entries) - parsed,
        seconds=round(time.monotonic() - started, 1))
    return index, sig



async def _refresh_quote_index(force: bool = False) -> None:
    """Rebuild the index if it is stale. Lock-guarded; on failure the
    previous index (or None) is kept so a transient Plex error never
    wipes a working index."""
    global _quote_index, _quote_index_ts, _quote_index_sig
    async with _quote_index_lock:
        if (not force and _quote_index is not None
                and time.time() - _quote_index_ts < _QUOTE_INDEX_TTL_SECONDS):
            return
        try:
            idx, sig = await _build_quote_index()
        except Exception:
            return
        if _quote_index is not None and sig == _quote_index_sig:
            # Library unchanged since the last parse — renew, don't re-read.
            _quote_index_ts = time.time()
            return
        _quote_index, _quote_index_ts, _quote_index_sig = idx, time.time(), sig


async def _warm_quote_index() -> None:
    """Build the quote index once at boot, off the event loop."""
    try:
        await _refresh_quote_index()
    except Exception:
        pass


async def _get_quote_index() -> list[dict] | None:
    """Return the cached index; never block a search on a rebuild.

    A stale-but-present index is served immediately while the rebuild runs
    in the background. Only the very first search of a process (index is
    None) waits for the ~15s build. Returns None only if a cold build fails.
    """
    global _quote_index
    if _quote_index is not None and time.time() - _quote_index_ts < _QUOTE_INDEX_TTL_SECONDS:
        return _quote_index
    if _quote_index is not None:
        asyncio.create_task(_refresh_quote_index())
        return _quote_index
    await _refresh_quote_index()
    return _quote_index


def _quote_pattern(query: str) -> re.Pattern | None:
    """Compile a word-boundary-aware pattern for a quote query.
    The whole query is matched with word boundaries on either end (when it
    starts/ends with a word character): "cat" finds "the cat" but not
    "indications", and phrases keep their adjacency.
    """
    q = (query or "").strip()
    if not q:
        return None
    pat = re.escape(q)
    if q[0].isalnum() or q[0] == "_":
        pat = r"\b" + pat
    if q[-1].isalnum() or q[-1] == "_":
        pat = pat + r"\b"
    try:
        return re.compile(pat, re.IGNORECASE)
    except re.error:
        return None


def _search_quote_index(
    index: list[dict],
    query: str,
    cap: int = _QUOTE_MAX_MATCHES,
    per_movie: int = _QUOTE_LINES_PER_MOVIE,
) -> list[dict]:
    """Search a prebuilt quote index for a phrase.
    Word-boundary matching (see _quote_pattern), with at most `per_movie`
    hits per movie so the result set spans the library instead of one
    alphabetically-early title eating the whole cap.
    """
    rx = _quote_pattern(query)
    if rx is None:
        return []
    matches: list[dict] = []
    for movie in index:
        per = 0
        for start, end, text in movie["lines"]:
            if per >= per_movie:
                break
            if rx.search(text):
                matches.append({
                    "media_id": movie["media_id"],
                    "title": movie["title"],
                    "year": movie["year"],
                    "start": start,
                    "end": end,
                    "text": text,
                })
                per += 1
                if len(matches) >= cap:
                    return matches
    return matches


# ── F5: the same quote index on SQLite + FTS5 (SCENESTER_QUOTE_STORE) ────
# The JSON index lives in the process: 1.48M lines as lists of tuples is about
# 300 MB of RSS out of 681 MB, and a cold load reads 76 MB of JSON in 4.4 s.
# The SQLite store keeps the same rows on disk with an FTS5 phrase index over
# the text, so the process holds a file path instead of the corpus. JSON stays
# the default and the answer shape does not change: same matches, same order,
# same caps. Parity is the whole contract, so FTS5 only NARROWS candidates —
# every candidate is still checked with _quote_pattern, which is the exact rule.
_QUOTE_DB = CACHE_ROOT / "quotes.sqlite"

_QUOTE_SQL = """
CREATE TABLE IF NOT EXISTS films (
    media_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    year,
    ord INTEGER NOT NULL,
    src_path TEXT, src_size INTEGER, src_mtime INTEGER
);
CREATE TABLE IF NOT EXISTS lines (
    id INTEGER PRIMARY KEY,
    media_id INTEGER NOT NULL,
    ord INTEGER NOT NULL,
    start REAL NOT NULL,
    end REAL NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS lines_by_film ON lines(media_id, ord);
CREATE VIRTUAL TABLE IF NOT EXISTS lines_fts USING fts5(
    text, content='lines', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS lines_ai AFTER INSERT ON lines BEGIN
    INSERT INTO lines_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS lines_ad AFTER DELETE ON lines BEGIN
    INSERT INTO lines_fts(lines_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS lines_au AFTER UPDATE ON lines BEGIN
    INSERT INTO lines_fts(lines_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO lines_fts(rowid, text) VALUES (new.id, new.text);
END;
"""


def _fts5_available() -> bool:
    """FTS5 compiled in? SQLite in python:3.12-slim and the Mac both have it,
    but a store that cannot be queried must fall back rather than fail boot."""
    try:
        with sqlite3.connect(":memory:") as conn:
            conn.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        return True
    except sqlite3.Error:
        return False


QUOTE_STORE = (_env("QUOTE_STORE", "json") or "json").strip().lower()
QUOTE_STORE_SQLITE = QUOTE_STORE == "sqlite" and _fts5_available()
if QUOTE_STORE == "sqlite" and not QUOTE_STORE_SQLITE:
    log("quotes.sqlite_unavailable", reason="no FTS5 in this sqlite", fallback="json")

_quote_db_ready = False
_quote_db_ts = 0.0
_quote_db_sig: tuple | None = None
_quote_db_lock = asyncio.Lock()


def _quote_db_connect(path: Path | str | None = None) -> sqlite3.Connection:
    """One connection per call: a search is a single read and the file is
    local, so this costs microseconds and keeps no state in the process."""
    conn = sqlite3.connect(str(path or _QUOTE_DB), timeout=10)
    conn.executescript(_QUOTE_SQL)
    return conn


def _quote_fts_query(query: str) -> str | None:
    """FTS5 phrase for a query, or None when FTS cannot help.

    Tokens are split the way unicode61 does (runs of word characters), so
    "don't" becomes the phrase "don t" and "3.14" becomes "3 14". A query with
    no tokens at all ("...") returns None and the caller scans `lines` with the
    regex alone. Either way the candidate set is a superset of the regex hits,
    which is what keeps sqlite and json answers identical.
    """
    toks = re.findall(r"[^\W_]+", query or "", re.UNICODE)
    if not toks:
        return None
    return '"' + " ".join(t.replace('"', '""') for t in toks) + '"'


def _sqlite_quote_build(items: list[dict], path: Path | str | None = None):
    """Bring quotes.sqlite in line with the library.

    Per film: the same fingerprint rule as the JSON cache (path, size, mtime).
    Matching rows are kept; changed or new subtitles are parsed and their lines
    replaced. Titles and years are rewritten every time, so a renamed film
    never shows its old name. Returns (sig, parsed, films) with the same
    signature the JSON path computes.
    """
    conn = _quote_db_connect(path)
    parsed = 0
    try:
        have = {mid: (title, year, ord_, p, sz, mt) for mid, title, year, ord_, p, sz, mt in
                conn.execute("SELECT media_id, title, year, ord, src_path, src_size, "
                             "src_mtime FROM films")}
        keep: set[int] = set()
        sig_rows = []
        with conn:
            for ord_i, item in enumerate(items):
                mid = item["media_id"]
                fp = item.get("file_path") or ""
                sub_path = plex._find_subtitle_path(fp) if fp else None
                source = _quote_source(sub_path) if sub_path else None
                if source is None:
                    continue
                sig_rows.append((mid, fp, (source["path"], source["size"], source["mtime"])))
                key = (source["path"], source["size"], source["mtime"])
                prev = have.get(mid)
                if prev and prev[3:] == key:
                    if prev[0] != item["title"] or prev[1] != (item.get("year") or "") \
                            or prev[2] != ord_i:
                        conn.execute("UPDATE films SET title=?, year=?, ord=? WHERE media_id=?",
                                     (item["title"], item.get("year") or "", ord_i, mid))
                    keep.add(mid)
                    continue
                lines = captions.parse_srt(sub_path)
                conn.execute("DELETE FROM lines WHERE media_id=?", (mid,))
                conn.execute(
                    "INSERT OR REPLACE INTO films(media_id, title, year, ord, src_path, "
                    "src_size, src_mtime) VALUES (?,?,?,?,?,?,?)",
                    (mid, item["title"], item.get("year") or "", ord_i,
                     source["path"], source["size"], source["mtime"]))
                if lines:
                    conn.executemany(
                        "INSERT INTO lines(media_id, ord, start, end, text) VALUES (?,?,?,?,?)",
                        [(mid, j, ln["start"], ln["end"], ln["text"]) for j, ln in enumerate(lines)])
                    parsed += 1
                keep.add(mid)
            drop = [mid for mid in have if mid not in keep]
            for mid in drop:
                conn.execute("DELETE FROM lines WHERE media_id=?", (mid,))
                conn.execute("DELETE FROM films WHERE media_id=?", (mid,))
        films = len(keep)
        return tuple(sorted(sig_rows)), parsed, films
    finally:
        conn.close()


def _sqlite_quote_search(query: str, path: Path | str | None = None,
                         cap: int = _QUOTE_MAX_MATCHES,
                         per_movie: int = _QUOTE_LINES_PER_MOVIE) -> list[dict]:
    """Search the SQLite store with the JSON path's rules.

    Order matches the JSON path exactly: films in library order (films.ord),
    lines in file order (lines.ord), three per film, cap overall.
    """
    rx = _quote_pattern(query)
    if rx is None:
        return []
    fts = _quote_fts_query(query)
    if fts is None:
        sql = ("SELECT f.media_id, f.title, f.year, l.start, l.end, l.text "
               "FROM lines l JOIN films f ON f.media_id = l.media_id "
               "ORDER BY f.ord, l.ord")
        params: tuple = ()
    else:
        sql = ("SELECT f.media_id, f.title, f.year, l.start, l.end, l.text "
               "FROM lines_fts JOIN lines l ON l.id = lines_fts.rowid "
               "JOIN films f ON f.media_id = l.media_id "
               "WHERE lines_fts MATCH ? ORDER BY f.ord, l.ord")
        params = (fts,)
    conn = _quote_db_connect(path)
    try:
        matches: list[dict] = []
        per: dict[int, int] = {}
        for mid, title, year, start, end, text in conn.execute(sql, params):
            if per.get(mid, 0) >= per_movie:
                continue
            if not rx.search(text):
                continue
            matches.append({"media_id": mid, "title": title, "year": year,
                            "start": start, "end": end, "text": text})
            per[mid] = per.get(mid, 0) + 1
            if len(matches) >= cap:
                break
        return matches
    finally:
        conn.close()


async def _refresh_quote_store(force: bool = False) -> None:
    """SQLite twin of _refresh_quote_index: same TTL, same signature rule."""
    global _quote_db_ready, _quote_db_ts, _quote_db_sig
    async with _quote_db_lock:
        if (not force and _quote_db_ready
                and time.time() - _quote_db_ts < _QUOTE_INDEX_TTL_SECONDS):
            return
        try:
            items = await plex.get_library_sections()
            sig, parsed, films = await asyncio.to_thread(_sqlite_quote_build, items)
        except Exception:
            return
        if _quote_db_ready and sig == _quote_db_sig:
            _quote_db_ts = time.time()
            return
        _quote_db_ready, _quote_db_ts, _quote_db_sig = True, time.time(), sig
        log("quotes.sqlite_built", parsed=parsed, films=films)


async def _warm_quote_store() -> None:
    """Build or verify the SQLite store once at boot, off the event loop."""
    try:
        await _refresh_quote_store()
    except Exception:
        pass


async def _get_quote_store() -> bool:
    """True when the SQLite store can answer; stale is served while it
    refreshes, exactly as the JSON index does."""
    if _quote_db_ready and time.time() - _quote_db_ts < _QUOTE_INDEX_TTL_SECONDS:
        return True
    if _quote_db_ready:
        asyncio.create_task(_refresh_quote_store())
        return True
    await _refresh_quote_store()
    return _quote_db_ready


@app.get("/api/quotes")
async def search_quotes(q: str = ""):
    """Search subtitle lines across every movie in the library.

    The scan walks ~1.2M subtitle lines in pure Python, so it runs in a worker
    thread: doing it inline blocked the whole event loop (every other request,
    including an in-flight video stream) for the length of the search. Queries
    shorter than two characters are refused outright — "e" or "a" matches
    everything and costs a full scan to reach the cap.
    """
    if len((q or "").strip()) < 2:
        return {"matches": [], "truncated": False, "note": "type at least 2 characters"}
    if QUOTE_STORE_SQLITE:
        ready = await _get_quote_store()
        if not ready:
            raise HTTPException(status_code=502, detail="Subtitle index unavailable")
        matches = await asyncio.to_thread(_sqlite_quote_search, q)
        return {"matches": matches, "truncated": len(matches) >= _QUOTE_MAX_MATCHES}
    index = await _get_quote_index()
    if index is None:
        raise HTTPException(status_code=502, detail="Subtitle index unavailable")
    matches = await asyncio.to_thread(_search_quote_index, index, q)
    return {
        "matches": matches,
        "truncated": len(matches) >= _QUOTE_MAX_MATCHES,
    }


# ── API: Clip generation ─────────────────────────────────────────────────

clip_jobs: dict[str, dict] = {}  # filename -> {progress, done, error, state, tier}
# Keyed by filename rather than a bare set: a cancel has to address one task, and
# a set of anonymous tasks cannot be.
_clip_tasks: dict[str, asyncio.Task] = {}
# Admission, in submission order. Insertion order IS the FIFO, which is what lets
# a queued request report its position instead of a motionless 0%.
_CLIP_QUEUE: dict[str, float] = {}

# The queue is bounded because the semaphore is not. CLIP_CONCURRENCY bounds how
# many ffmpeg processes run at once; nothing bounded how many requests could be
# parked behind them, so a burst was accepted and then waited, invisibly.
CLIP_QUEUE_MAX = int(_env("CLIP_QUEUE_MAX", "8"))
# A wedged encode holds a concurrency slot until the process dies. The deadline
# scales with the requested length (the slowest measured tier, libx264, runs at
# about 11x realtime, so 30x is generous) and is capped so a long cut cannot hang
# for a day.
CLIP_ENCODE_TIMEOUT_FACTOR = float(_env("CLIP_ENCODE_TIMEOUT_FACTOR", "30"))
CLIP_ENCODE_TIMEOUT_MAX = float(_env("CLIP_ENCODE_TIMEOUT_MAX", str(4 * 3600)))


def _encode_deadline(output_seconds: float) -> float:
    """Wall-clock ceiling for one encode, from the length it produces."""
    return min(CLIP_ENCODE_TIMEOUT_MAX,
               max(120.0, float(output_seconds or 0) * CLIP_ENCODE_TIMEOUT_FACTOR))


def _queue_position(filename: str) -> int | None:
    """1-based place in the FIFO, or None when this job is not waiting."""
    for i, name in enumerate(_CLIP_QUEUE):
        if name == filename:
            return i + 1
    return None

# Shutdown state. `_SHUTTING_DOWN` refuses new encodes during the grace window
# (a request accepted then killed is worse than a clear 503); `_ACTIVE_ENCODES`
# holds the live ffmpeg processes so they are terminated rather than left to
# burn CPU while the loop unwinds; `_REQUESTED_CLIPS` is what lets the status
# endpoint tell "this process never heard of that job" (it died with a deploy)
# apart from "accepted a moment ago, task has not started yet".
_SHUTTING_DOWN = False
# proc -> filename, so a cancel can kill the ffmpeg that belongs to one job
# instead of every encode on the box.
_ACTIVE_ENCODES: dict = {}
_REQUESTED_CLIPS: dict[str, float] = {}

# Shortest clip the API will encode. The UI seeds a 0.04s range when only one
# edge is marked, so a bare "end > start" test accepted a 40ms clip. Keep in
# step with MIN_CLIP_SECONDS in frontend/static/app.js.
MIN_CLIP_SECONDS = 0.5

# Multi-range cut limits. A cut is N ranges concatenated into one file; the
# ceilings exist to protect the box (each segment is a full re-encode) and to
# keep a single export inside social-platform lengths.
MAX_CUT_RANGES = 12
MAX_CUT_SECONDS = 300.0


def _check_clip_range(start_sec: float, end_sec: float) -> float:
    """Validate a requested clip range and return its duration in seconds."""
    duration = end_sec - start_sec
    if duration <= 0:
        raise HTTPException(status_code=400, detail="End must be after start")
    if duration < MIN_CLIP_SECONDS:
        raise HTTPException(
            status_code=400,
            detail=f"Clip must be at least {MIN_CLIP_SECONDS:g}s",
        )
    return duration

_CLIP_JOB_RETENTION_SECONDS = 3600

# ffmpeg -progress emits `key=value` on stderr; everything else on stderr with
# `-v error` is a real message.
_PROGRESS_LINE = re.compile(
    r"^(frame|fps|stream_\d+_\d+_q|bitrate|total_size|out_time_us|out_time_ms|"
    r"out_time|dup_frames|drop_frames|speed|progress)="
)


def _ffmpeg_error(rc: int, tail: str) -> str:
    """One-line, actionable ffmpeg failure string (and log the full tail).

    The frontend prints this in the clip status line, so it must stay short;
    ffmpeg's last non-progress stderr line is almost always the actual cause
    ("No such file", "Invalid data found", "Cannot load libcuda", ...).
    """
    if tail:
        # No job field here: this helper only sees the tail, and inventing the
        # filename would mean threading it through for a log line.
        log("encode.ffmpeg_failed", level="error", rc=rc, tail=tail[-1500:])
    last = ""
    for line in reversed(tail.splitlines()):
        if line.strip():
            last = line.strip()
            break
    msg = f"ffmpeg exited with code {rc}"
    return f"{msg}: {last}" if last else msg


def _prune_clip_jobs() -> None:
    """Drop completed clip_jobs entries older than the retention window.

    Keeps the in-memory dict bounded over a long-running server. Only removes
    jobs that are done; in-flight jobs are never touched. The status endpoint
    already tolerates missing keys, so a pruned entry simply reads as "not
    found" until the clip file is re-requested.
    """
    cutoff = time.time() - _CLIP_JOB_RETENTION_SECONDS
    stale = [
        name
        for name, job in clip_jobs.items()
        if job.get("done") and job.get("started_at", 0) < cutoff
    ]
    for name in stale:
        clip_jobs.pop(name, None)
        _REQUESTED_CLIPS.pop(name, None)
        _CLIP_QUEUE.pop(name, None)
        _clip_tasks.pop(name, None)

# ── Hardware-accelerated clipping (VAAPI) ──────────────────────────────
# The host is a Haswell iGPU (i965 driver): H264/MPEG2/VC1 HW decode,
# H264 Main-profile HW encode. No HEVC/VP9/AV1 HW decode — those fall
# back to CPU decode + HW encode. Set SCENESTER_DISABLE_VAAPI=1 to force
# the legacy libx264 path (debugging / no /dev/dri in container).

VAAPI_DEVICE = "/dev/dri/renderD128"
_VAAPI_DECODE_OK = {"h264", "mpeg2video", "vc1", "vc1image"}
_VAAPI_ENCODE_QUALITY = "23"  # ICQ; ~matches libx264 crf 20 bitrate


def _vaapi_available() -> bool:
    """True if a VAAPI render node is present in the container."""
    if _env("DISABLE_VAAPI") == "1":
        return False
    return os.path.exists(VAAPI_DEVICE)


def _clip_is_playable(path: Path) -> bool:
    """True only if ffprobe reports a positive duration.

    Existence and non-zero size are not enough: with -movflags +faststart the
    moov atom is written last, so an interrupted encode leaves a file that
    exists, has bytes, and no player can open.
    """
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=20,
        )
        return float((out.stdout or "").strip() or 0) > 0
    except Exception:
        return False


def _finalize_clip(filename: str, part_path: Path, output_path: Path,
                   rc: int, err_tail: str) -> None:
    """Promote a verified .part to the served name, or record a failure."""
    existing = clip_jobs.get(filename, {})
    started = existing.get("started_at", time.time())
    # Carried through the rewrite: the encoder tier is what makes an encode
    # duration explicable (9s on VAAPI, 130s on libx264), and the job dict is
    # replaced here.
    tier = existing.get("tier")
    ok = (rc == 0 and part_path.exists() and part_path.stat().st_size > 0
          and _clip_is_playable(part_path))
    if ok:
        try:
            os.replace(part_path, output_path)
        except OSError as e:
            ok = False
            err_tail = f"{err_tail}\ncould not move into place: {e}"
    if ok:
        clip_jobs[filename] = {"progress": 1.0, "done": True, "error": None,
                               "state": "done",
                               "started_at": started, "tier": tier}
        return
    try:
        part_path.unlink()
    except OSError:
        pass
    clip_jobs[filename] = {"progress": 0.0, "done": True,
                           "state": "error",
                           "error": _ffmpeg_error(rc, err_tail),
                           "started_at": started, "tier": tier}


_codec_cache: dict[tuple, str] = {}


def _probe_video_codec_sync(path: str) -> str:
    """Return the source's primary video codec name via ffprobe (blocking)."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30,
        )
        return (out.stdout or "").strip().lower()
    except Exception:
        return ""


async def _probe_video_codec(path: str) -> str:
    """Codec probe that never blocks the event loop, memoised per file version.

    A synchronous ffprobe here stalled every other request for the probe's
    duration (measured 0.34s warm on a 3.3GB file, worse cold or while Plex
    reads the same spindle).
    """
    try:
        st = os.stat(path)
        key = (path, st.st_mtime, st.st_size)
    except OSError:
        return ""
    if key in _codec_cache:
        return _codec_cache[key]
    name = await asyncio.to_thread(_probe_video_codec_sync, path)
    _codec_cache[key] = name
    return name


def _build_clip_cmd(
    file_path: str, start_sec: float, duration: float,
    output_path: str, vf: str, meta_args: list,
    use_vaapi: bool, hw_decode: bool, simple_scale: bool,
    audio_track: int | None = 0,
) -> list[str]:
    """Assemble the ffmpeg command for one clip.

    use_vaapi: encode with h264_vaapi (and decode on GPU when hw_decode).
    hw_decode: source codec can be decoded by the Haswell iGPU.
    simple_scale: vf is only the plain `scale=1920:-2` (no subtitles /
    vertical crop) — can run fully on GPU via scale_vaapi with zero
    download/upload round-trips (the fastest tier).
    audio_track: which audio stream to encode, or None for a source that has
    no audio at all (`-an`).
    """
    cmd: list[str] = ["ffmpeg"]

    if use_vaapi:
        # Always init the device + filter device explicitly so hwupload /
        # hwdownload work regardless of which tier is active.
        cmd += ["-init_hw_device", f"vaapi=va:{VAAPI_DEVICE}", "-filter_hw_device", "va"]
        if hw_decode and simple_scale:
            # Fastest tier: decode, scale and encode all stay on the GPU.
            cmd += ["-hwaccel", "vaapi", "-hwaccel_output_format", "vaapi"]
            vf_full = "scale_vaapi=1920:-2"
        elif hw_decode:
            # HW decode, drop to CPU for the filter chain, upload again.
            cmd += ["-hwaccel", "vaapi", "-hwaccel_output_format", "vaapi"]
            vf_full = f"hwdownload,format=yuv420p,{vf},format=nv12,hwupload"
        else:
            # CPU decode (HEVC/VP9/AV1 — no HW decode on Haswell), upload
            # frames for HW encode.
            vf_full = f"format=nv12,{vf},format=nv12,hwupload"
    else:
        vf_full = vf

    cmd += ["-y", "-v", "error", "-ss", str(start_sec), "-t", str(duration),
            "-i", file_path, "-vf", vf_full]

    if use_vaapi:
        cmd += ["-c:v", "h264_vaapi", "-global_quality", _VAAPI_ENCODE_QUALITY]
    else:
        # -pix_fmt is not optional: libx264 inherits the source bit depth, so a
        # 10-bit source produced a High 10 / yuv420p10le MP4 that QuickTime,
        # Safari and X/Twitter all refuse to play. The VAAPI tiers are already
        # 8-bit (nv12 before hwupload); this keeps the fallback tier in step.
        cmd += ["-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-pix_fmt", "yuv420p"]

    if audio_track is None:
        # The source has no audio stream. `-map 0:a:0` would make ffmpeg exit
        # with "Stream map '0:a:0' matches no streams" and no clip would ever
        # render, which is how silent films failed before this branch existed.
        cmd += ["-an"]
    else:
        # Audio is always re-encoded: AC-3/DTS/TrueHD sources are common here
        # and every mobile player (and X) wants AAC.
        cmd += ["-c:a", "aac", "-b:a", "128k",
                "-map", "0:v:0", "-map", f"0:a:{audio_track}"]
    # Do NOT copy the source's chapters: ffmpeg keeps their absolute
    # timestamps, so a 78s clip of a 2h40m film gets a chapter track ending
    # at ~1182s and players report the clip as ~19:42 long.
    cmd += ["-map_chapters", "-1"]
    # Moov atom up front: the clip starts playing without a full download
    # (matters for the preview player and for social uploads).
    cmd += ["-movflags", "+faststart"]
    cmd += ["-progress", "pipe:2"]
    # Explicit muxer: ffmpeg infers it from the extension, and the temp
    # name ends in ".part", which it cannot map (exits 234 Invalid argument).
    cmd += ["-f", "mp4"]
    cmd += meta_args
    cmd.append(str(output_path))
    return cmd


def _scale_filter(vertical: bool) -> str:
    """The geometry filter: a 9:16 centre crop for social, else 1920 wide."""
    if vertical:
        return "crop=ih*9/16:ih:(iw-ow)/2:0,scale=1080:1920"
    return "scale=1920:-2"


def _meta_args(meta: dict | None) -> list[str]:
    """`-metadata` pairs for the clip, from Plex's film or episode dict."""
    args: list[str] = []
    if not meta:
        return args
    title = meta.get("title", "")
    if meta.get("type") == "episode" and meta.get("show_title"):
        args.extend(["-metadata", f"title={meta['show_title']} - {title}"])
        args.extend(["-metadata", f"show={meta['show_title']}"])
        args.extend(["-metadata", f"season_number={meta.get('season', '')}"])
        args.extend(["-metadata", f"episode_id={meta.get('episode', '')}"])
    elif title:
        args.extend(["-metadata", f"title={title}"])
    if meta.get("year"):
        args.extend(["-metadata", f"date={meta['year']}"])
    args.extend(["-metadata", "comment=Clipped with Scenester"])
    return args


def _gif_vf(vf_chain: list[str], vertical: bool) -> str:
    """The GIF pipeline: a 480-wide scale, then the clip's own filters, then the
    palette pair. GIF output never touches VAAPI."""
    scale = "scale=480:-2"
    if vertical:
        scale = "crop=ih*9/16:ih:(iw-ow)/2:0,scale=480:-2"
    return (",".join([scale] + vf_chain[1:])
            + ",fps=15,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse")


async def _clip_impl(
    filename: str,
    file_path: str,
    start_sec: float,
    duration: float,
    meta: dict | None = None,
    subtitle_path: str | None = None,
    vertical: bool = False,
    words_per_chunk: int = 3,
    caption_color: str = "white",
    caption_position: str = "bottom",
    fmt: str = "mp4",
    audio_track: int | None = 0,
    caption_size: str = "medium",
    caption_style: str = "outline",
):
    """Build and run the ffmpeg command for one clip, writing clip_jobs.

    Optionally embeds metadata, burns in word-chunked captions from an SRT
    file, and crops to vertical 9:16 for social media. Exceptions are NOT
    caged here — _run_ffmpeg_clip wraps this call.
    """
    output_path = CLIPS_DIR / filename
    # Encode to <name>.part and rename only after verification.
    part_path = CLIPS_DIR / (filename + ".part")

    tmp_srt: Path | None = None
    vf_chain: list[str] = [_scale_filter(vertical)]

    # ── Caption burning from SRT ────────────────────────────────────
    # The cue clipping and the style string live in captions.caption_burn() so
    # they can be asserted without an encode; this keeps only the file and the
    # ordering.
    if subtitle_path and os.path.isfile(subtitle_path):
        entries = captions.parse_srt(subtitle_path)
        if entries:
            chunked, style = captions.caption_burn(
                entries, start_sec, duration, words_per_chunk,
                caption_color, caption_position, caption_size, caption_style,
            )
            if chunked:
                tmp_srt = CLIPS_DIR / f".caption_{filename}.srt"
                tmp_srt.write_text(chunked, encoding="utf-8")
                vf_chain.append(f"subtitles={tmp_srt}:force_style='{style}'")

    vf = ",".join(vf_chain) if vf_chain else "scale=1920:-2"
    simple_scale = (vf == "scale=1920:-2")

    # Build metadata for MP4 embedding
    meta_args = _meta_args(meta)

    # ── Encoder selection: VAAPI tiers with libx264 fallback ──────────
    # Tier 1 (fastest): HW decode + scale_vaapi + h264_vaapi — all on GPU.
    # Tier 2:           CPU decode (HEVC/VP9/AV1) + HW encode.
    # Tier 3 (fallback): libx264 — used when /dev/dri is absent OR a VAAPI
    #                    run fails (the clip must never silently break).
    use_vaapi = fmt != "gif" and _vaapi_available()
    hw_decode = False
    if use_vaapi:
        codec = await _probe_video_codec(file_path)
        hw_decode = codec in _VAAPI_DECODE_OK
    # Recorded on the job so the duration metric can be labelled by tier without
    # the encoder path having to know about metrics.
    tier = "gif" if fmt == "gif" else ("vaapi" if use_vaapi else "libx264")
    if filename in clip_jobs:
        clip_jobs[filename]["tier"] = tier

    async def _run_async(cmd: list[str]) -> tuple[int, str]:
        """Execute ffmpeg, stream progress into clip_jobs, return (rc, errors).

        ffmpeg runs with `-v error`, so stderr carries progress key=value lines
        plus any real error text. Keep the non-progress lines: without them a
        failed encode reached the user as "ffmpeg exited with code 1" with no
        hint of what broke.
        """
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stderr=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
        )
        # Registered so a shutdown or a cancel can terminate it: cancelling the
        # asyncio task raises CancelledError inside the await and would otherwise
        # leave ffmpeg running (and appending to its .part) until the container
        # dies. Keyed by filename so a cancel kills only the job it names.
        _ACTIVE_ENCODES[proc] = filename
        try:
            return await asyncio.wait_for(_pump(proc), _encode_deadline(duration))
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except (ProcessLookupError, OSError):
                pass
            return 124, (f"encode exceeded {int(_encode_deadline(duration))}s "
                         f"and was killed")
        finally:
            _ACTIVE_ENCODES.pop(proc, None)

    async def _pump(proc) -> tuple[int, str]:
        time_pattern = re.compile(r"out_time_us=(\d+)")
        out_time_ms_pattern = re.compile(r"out_time_ms=(\d+)")
        tail: list[str] = []
        last_progress = 0.0
        current = 0.0

        async def _drain() -> None:
            nonlocal current, last_progress
            async for line in proc.stderr:
                decoded = line.decode("utf-8", errors="ignore")
                match = time_pattern.search(decoded)
                if match:
                    current = int(match.group(1)) / 1_000_000
                else:
                    match = out_time_ms_pattern.search(decoded)
                    if match:
                        current = int(match.group(1)) / 1_000_000
                if match and duration > 0:
                    pct = min(current / duration, 0.99)
                    if pct > last_progress:
                        last_progress = pct
                        job = clip_jobs.get(filename)
                        if job is not None:
                            job["progress"] = pct
                elif decoded.strip() and not _PROGRESS_LINE.match(decoded):
                    tail.append(decoded.rstrip())
                    del tail[:-20]

        # Generous but finite: a hung encode must not hold a semaphore slot
        # (and a polling client) forever.
        timeout = max(180.0, duration * 20)
        try:
            await asyncio.wait_for(_drain(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return 124, f"encode timed out after {timeout:.0f}s"
        await proc.wait()
        rc = proc.returncode if proc.returncode is not None else 1
        return rc, "\n".join(tail)

    if fmt == "gif":
        # ── GIF output: standalone palette pipeline, no VAAPI ─────────
        gif_vf = _gif_vf(vf_chain, vertical)
        gif_cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-ss", str(start_sec), "-t", str(duration),
            "-i", file_path,
            "-vf", gif_vf,
            "-loop", "0",
            "-map", "0:v:0",
            "-progress", "pipe:2",
            "-f", "gif",
            str(part_path),
        ]
        rc, err_tail = await _run_async(gif_cmd)

        # Clean up temp SRT
        if tmp_srt and tmp_srt.exists():
            try:
                tmp_srt.unlink()
            except OSError:
                pass

        _finalize_clip(filename, part_path, output_path, rc, err_tail)
        return

    cmd = _build_clip_cmd(
        file_path, start_sec, duration, str(part_path), vf, meta_args,
        use_vaapi=use_vaapi, hw_decode=hw_decode, simple_scale=simple_scale,
        audio_track=audio_track,
    )
    rc, err_tail = await _run_async(cmd)

    # VAAPI failed (e.g. driver hiccup, odd resolution)? Retry with libx264.
    if rc != 0 and use_vaapi:
        cmd_fallback = _build_clip_cmd(
            file_path, start_sec, duration, str(part_path), vf, meta_args,
            use_vaapi=False, hw_decode=False, simple_scale=simple_scale,
            audio_track=audio_track,
        )
        rc, err_tail = await _run_async(cmd_fallback)
        # The duration metric must attribute a fallback encode to the tier that
        # actually produced the file, not the one that was attempted.
        tier = "libx264"
        if filename in clip_jobs:
            clip_jobs[filename]["tier"] = tier

    # Clean up temp SRT
    if tmp_srt and tmp_srt.exists():
        try:
            tmp_srt.unlink()
        except OSError:
            pass

    _finalize_clip(filename, part_path, output_path, rc, err_tail)


def _finish_encode_metrics(filename: str, elapsed: float) -> None:
    """Record one encode against its tier.

    Called from a finally, so an exception or a cancellation cannot make an
    encode invisible in the numbers.
    """
    job = clip_jobs.get(filename) or {}
    tier = job.get("tier") or "unknown"
    result = "error" if job.get("error") else "ok"
    _met_hist(_MET_CLIP_S, tier, _MET_S_BUCKETS).observe(elapsed)
    _met_inc(_MET_CLIP_TOTAL, (tier, result))
    log("encode.finished", job=filename, tier=tier, result=result,
        state=job.get("state"), seconds=round(elapsed, 2), error=job.get("error"))


async def _run_ffmpeg_clip(
    filename: str,
    file_path: str,
    start_sec: float,
    duration: float,
    meta: dict | None = None,
    subtitle_path: str | None = None,
    vertical: bool = False,
    words_per_chunk: int = 3,
    caption_color: str = "white",
    caption_position: str = "bottom",
    fmt: str = "mp4",
    audio_track: int | None = 0,
    caption_size: str = "medium",
    caption_style: str = "outline",
):
    """Run a clip and mark clip_jobs done on completion OR unexpected error.

    The try/except ensures a failed run (e.g. ffmpeg missing) marks the job
    done-with-error so the client's poll terminates instead of timing out.
    The semaphore keeps a burst of export taps from starting N concurrent
    x264/VAAPI encodes on a 4-core box; extra jobs queue (progress stays at 0
    until they reach the encoder).

    The queue is counted, not just the running encodes: `scenester_clip_queue_
    depth` and `scenester_clip_wait_seconds` are the two numbers that explain a
    client sitting at 0% with no ETA, which is what a semaphore looks like from
    outside until something measures the wait.
    """
    global _CLIP_WAITING, _CLIP_RUNNING
    accepted = time.time()
    clip_jobs[filename] = {"progress": 0.0, "done": False, "error": None,
                           "state": "queued", "started_at": accepted}
    _CLIP_QUEUE[filename] = accepted
    _CLIP_WAITING += 1
    try:
        await _CLIP_SEM.acquire()
    except asyncio.CancelledError:
        if not (clip_jobs.get(filename) or {}).get("done"):
            clip_jobs[filename] = {"progress": 0.0, "done": True,
                                   "state": "cancelled", "error": "cancelled",
                                   "started_at": accepted}
        raise
    finally:
        _CLIP_WAITING -= 1
        _CLIP_QUEUE.pop(filename, None)
    _MET_CLIP_WAIT.observe(time.time() - accepted)
    _CLIP_RUNNING += 1
    if filename in clip_jobs:
        clip_jobs[filename]["state"] = "running"
    log("encode.started", job=filename, seconds=duration,
        waited=round(time.time() - accepted, 2),
        queue_depth=len(_CLIP_QUEUE), running=_CLIP_RUNNING, mode="single")
    _encode_started = time.perf_counter()
    try:
        await _clip_impl(
            filename, file_path, start_sec, duration, meta, subtitle_path,
            vertical, words_per_chunk, caption_color, caption_position, fmt,
            audio_track, caption_size, caption_style,
        )
    except asyncio.CancelledError:
        # A cancel is a decision, not a fault: record the reason for the client
        # that asked for it, then let the cancellation finish unwinding.
        if not (clip_jobs.get(filename) or {}).get("done"):
            clip_jobs[filename] = {"progress": 0.0, "done": True,
                                   "state": "cancelled", "error": "cancelled",
                                   "started_at": accepted}
        raise
    except Exception as e:
        clip_jobs[filename] = {"progress": 0.0, "done": True, "state": "error",
                               "error": str(e), "started_at": accepted}
    finally:
        _CLIP_RUNNING -= 1
        _CLIP_SEM.release()
        _finish_encode_metrics(filename, time.perf_counter() - _encode_started)


def _probe_duration_sec(path: Path) -> float:
    """Duration in seconds via ffprobe, or 0.0 when it cannot be read."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=30,
        )
        return float((out.stdout or "").strip() or 0)
    except Exception:
        return 0.0


async def _concat_segments(
    filename: str, segments: list[Path], part_path: Path,
) -> tuple[int, str]:
    """Stitch encoded segments into one file with the concat demuxer.

    Stream copy first: every segment came from the same encoder with the same
    parameters and the same source, so a copy is exact and instant. If the
    total duration does not match the sum of the parts (one segment falling
    back to libx264 changes the SPS mid-list), it re-encodes instead of serving
    a file that is truncated or unplayable.

    Returns (rc, error tail) in the same shape _finalize_clip expects.
    """
    list_path = CLIPS_DIR / f".concat_{filename}.txt"
    try:
        list_path.write_text(
            "".join(f"file '{p.name}'\n" for p in segments), encoding="utf-8",
        )
    except OSError as e:
        return 1, f"could not write concat list: {e}"

    expected = sum(_probe_duration_sec(p) for p in segments)
    attempts = [
        # -c copy (fast path)
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(list_path), "-c", "copy", "-map_chapters", "-1",
         "-movflags", "+faststart", "-f", "mp4", str(part_path)],
        # full re-encode fallback
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(list_path), "-c:v", "libx264", "-preset", "fast",
         "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
         "-map_chapters", "-1", "-movflags", "+faststart", "-f", "mp4",
         str(part_path)],
    ]
    rc, tail = 1, ""
    for cmd in attempts:
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stderr=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
            )
            _, err = await asyncio.wait_for(
                proc.communicate(), timeout=max(120.0, expected * 10),
            )
            rc = proc.returncode if proc.returncode is not None else 1
            tail = (err or b"").decode("utf-8", errors="ignore").strip()
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            rc, tail = 124, "concat timed out"
        if rc == 0 and expected > 0:
            got = _probe_duration_sec(part_path)
            if got <= 0 or abs(got - expected) > max(1.0, expected * 0.02):
                rc = 1
                tail = f"concat produced {got:.1f}s, expected {expected:.1f}s"
        if rc == 0:
            break
        try:
            part_path.unlink()
        except OSError:
            pass
    try:
        list_path.unlink()
    except OSError:
        pass
    return rc, tail


async def _run_ffmpeg_multi(
    filename: str,
    file_path: str,
    ranges: list[tuple[float, float]],
    meta: dict | None = None,
    subtitle_path: str | None = None,
    vertical: bool = False,
    words_per_chunk: int = 3,
    caption_color: str = "white",
    caption_position: str = "bottom",
    audio_track: int | None = 0,
    caption_size: str = "medium",
    caption_style: str = "outline",
):
    """Render an ordered list of ranges into one stitched clip.

    Each range goes through the single-clip path unchanged (so captions are
    sliced and re-timed per segment, and the VAAPI tiers and their libx264
    fallback apply per segment), then the pieces are concatenated in the order
    given. Segment files are dot-prefixed so they never surface in the clips
    gallery, and they are removed whether the cut succeeds or not.
    """
    global _CLIP_WAITING, _CLIP_RUNNING
    accepted = time.time()
    clip_jobs[filename] = {"progress": 0.0, "done": False, "error": None,
                           "state": "queued", "started_at": accepted,
                           "tier": "multi"}
    segments: list[Path] = []
    _CLIP_QUEUE[filename] = accepted
    _CLIP_WAITING += 1
    try:
        await _CLIP_SEM.acquire()
    except asyncio.CancelledError:
        if not (clip_jobs.get(filename) or {}).get("done"):
            clip_jobs[filename] = {"progress": 0.0, "done": True,
                                   "state": "cancelled", "error": "cancelled",
                                   "started_at": accepted, "tier": "multi"}
        raise
    finally:
        _CLIP_WAITING -= 1
        _CLIP_QUEUE.pop(filename, None)
    _MET_CLIP_WAIT.observe(time.time() - accepted)
    _CLIP_RUNNING += 1
    if filename in clip_jobs:
        clip_jobs[filename]["state"] = "running"
    log("encode.started", job=filename, ranges=len(ranges),
        waited=round(time.time() - accepted, 2),
        queue_depth=len(_CLIP_QUEUE), running=_CLIP_RUNNING, mode="multi")
    _encode_started = time.perf_counter()
    try:
        n = len(ranges)
        for i, (s, e) in enumerate(ranges):
            seg_name = f".seg{i}_{filename}"
            await _clip_impl(
                seg_name, file_path, s, e - s, meta, subtitle_path,
                vertical, words_per_chunk, caption_color, caption_position,
                "mp4", audio_track, caption_size, caption_style,
            )
            job = clip_jobs.pop(seg_name, None)
            if job and job.get("error"):
                raise RuntimeError(f"range {i + 1}: {job['error']}")
            seg = CLIPS_DIR / seg_name
            if not seg.exists() or seg.stat().st_size == 0:
                raise RuntimeError(f"range {i + 1} did not encode")
            segments.append(seg)
            # Segment boundary progress only: each piece is a few seconds of
            # encode, so per-frame progress inside a cut buys nothing.
            clip_jobs[filename]["progress"] = round(0.9 * (i + 1) / n, 3)

        part_path = CLIPS_DIR / (filename + ".part")
        rc, tail = await _concat_segments(filename, segments, part_path)
        _finalize_clip(filename, part_path, CLIPS_DIR / filename, rc, tail)
    except Exception as e:
        clip_jobs[filename] = {"progress": 0.0, "done": True,
                               "error": str(e), "started_at": time.time(),
                               "tier": "multi"}
    finally:
        _CLIP_RUNNING -= 1
        _CLIP_SEM.release()
        _finish_encode_metrics(filename, time.perf_counter() - _encode_started)
        for p in segments:
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass


@app.post("/api/clip")
async def create_clip(req: ClipRequest):
    """Start generating a frame-accurate clip via ffmpeg re-encode (async, poll status).

    Optional: captions (burn in word-chunked subtitles), vertical (9:16 crop).
    Send `ranges` instead of start_sec/end_sec for a multi-range cut: the list
    is stitched into one file in the order given.
    """
    if _SHUTTING_DOWN:
        # Accepting the request then killing it is the worst of both: the user
        # waits, then gets an interrupted job. Say no immediately instead.
        raise HTTPException(
            status_code=503,
            detail="Scenester is restarting — try again in a few seconds",
        )

    # Admission, not execution. The semaphore bounds how many encodes run; this
    # bounds how many requests may wait, so a burst gets a clear 429 instead of
    # an accepted job that sits at 0% behind seven others.
    if len(_CLIP_QUEUE) >= CLIP_QUEUE_MAX:
        log("clip.rejected", level="warning", reason="queue_full",
            waiting=len(_CLIP_QUEUE), capacity=CLIP_QUEUE_MAX)
        raise HTTPException(
            status_code=429,
            detail=(f"encode queue is full ({CLIP_QUEUE_MAX} waiting); "
                    f"try again in a moment"),
            headers={"Retry-After": "30"},
        )

    _prune_clip_jobs()

    try:
        meta = await _metadata(req.media_id)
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

    if len(requested) > MAX_CUT_RANGES:
        raise HTTPException(
            status_code=400,
            detail=f"A cut is limited to {MAX_CUT_RANGES} ranges",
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
        _check_clip_range(r_start, r_end)
        ranges.append((r_start, r_end))

    duration = sum(e - s for s, e in ranges)
    if duration > MAX_CUT_SECONDS:
        raise HTTPException(
            status_code=400,
            detail=f"Cut is {duration:.0f}s; the limit is {MAX_CUT_SECONDS:.0f}s",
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
        req.caption_size, req.caption_style,
    )
    ext = "gif" if req.format == "gif" else "mp4"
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
    if filename in clip_jobs and not clip_jobs[filename].get("done"):
        return {"status": "generating", "filename": filename}

    # Check if already complete
    output_path = CLIPS_DIR / filename
    if output_path.exists():
        # Existence is not completion (see _clip_is_playable). A truncated file
        # is removed so the same range re-encodes instead of answering "ready"
        # forever.
        if await asyncio.to_thread(_clip_is_playable, output_path):
            clip_jobs[filename] = {"progress": 1.0, "done": True, "error": None, "started_at": time.time()}
            return {"status": "ready", "filename": filename}
        try:
            output_path.unlink()
        except OSError:
            pass

    # Start generation in background
    if len(ranges) > 1:
        task = asyncio.create_task(_run_ffmpeg_multi(
            filename, file_path, ranges, meta,
            subtitle_path=subtitle_path,
            vertical=req.vertical,
            words_per_chunk=req.words_per_chunk,
            caption_color=req.caption_color,
            caption_position=req.caption_position,
            audio_track=audio_track,
            caption_size=req.caption_size,
            caption_style=req.caption_style,
        ))
    else:
        task = asyncio.create_task(_run_ffmpeg_clip(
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
        ))
    # Recorded before the task can run, so an immediate status poll can tell
    # "starting" from "this process never accepted it".
    _REQUESTED_CLIPS[filename] = time.time()
    _clip_tasks[filename] = task
    task.add_done_callback(lambda _t: _clip_tasks.pop(filename, None))
    # No queue_position here: the task has not been scheduled yet, so it is not
    # in the FIFO at the moment this returns. The status poll reports it, and a
    # field that is always None is worse than no field.
    return {"status": "started", "filename": filename, "duration": duration}


@app.get("/api/clip/status/{filename}")
async def clip_status(filename: str):
    """Poll clip generation progress."""
    job = clip_jobs.get(filename)
    if job is None:
        if filename not in _REQUESTED_CLIPS:
            # This process never accepted that filename, so the encode cannot
            # be running: it died with a previous process (a deploy) or was
            # never requested at all. Answer instead of letting the client poll
            # a job that no longer exists — an infinite 0% progress bar.
            out = CLIPS_DIR / filename
            if out.exists() and await asyncio.to_thread(_clip_is_playable, out):
                return {"progress": 1.0, "done": True, "error": None,
                        "eta_seconds": None, "state": "done",
                        "queue_position": None, "queue_depth": len(_CLIP_QUEUE)}
            return {
                "progress": 0.0, "done": True, "eta_seconds": None,
                "state": "unknown", "queue_position": None,
                "queue_depth": len(_CLIP_QUEUE),
                "error": "That encode was interrupted (Scenester restarted). "
                         "Request the clip again.",
            }
        return {"progress": 0, "done": False, "error": None, "eta_seconds": None,
                "state": "queued", "queue_position": _queue_position(filename),
                "queue_depth": len(_CLIP_QUEUE)}

    eta = None
    progress = job["progress"]
    if progress > 0.01 and not job.get("done"):
        elapsed = time.time() - job.get("started_at", time.time())
        eta = int(elapsed / progress - elapsed)

    position = _queue_position(filename)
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
        "queue_depth": len(_CLIP_QUEUE),
    }


@app.delete("/api/clip/{filename}")
async def cancel_clip(filename: str):
    """Cancel a queued or running export.

    Two mechanisms, because there are two states: a queued job is an asyncio task
    waiting on a semaphore and only needs cancelling, while a running one has an
    ffmpeg child that keeps writing its `.part` unless it is killed. Both are
    keyed by filename now (`_clip_tasks`, `_ACTIVE_ENCODES`), which is what makes
    a cancel addressable at all.
    """
    job = clip_jobs.get(filename)
    known = job is not None or filename in _REQUESTED_CLIPS
    if not known:
        raise HTTPException(status_code=404, detail="No such encode")
    if job and job.get("done"):
        return {"status": "already-done", "filename": filename,
                "error": job.get("error")}

    killed = 0
    for proc, name in list(_ACTIVE_ENCODES.items()):
        if name != filename or proc.returncode is not None:
            continue
        try:
            proc.kill()
            killed += 1
        except (ProcessLookupError, OSError):
            pass
    task = _clip_tasks.get(filename)
    if task is not None and not task.done():
        task.cancel()

    clip_jobs[filename] = {"progress": 0.0, "done": True, "state": "cancelled",
                           "error": "cancelled",
                           "started_at": (job or {}).get("started_at", time.time()),
                           "tier": (job or {}).get("tier")}
    _CLIP_QUEUE.pop(filename, None)
    log("encode.cancelled", job=filename, killed_ffmpeg=killed,
        was_running=(job or {}).get("state") == "running")
    return {"status": "cancelled", "filename": filename, "killed_ffmpeg": killed}


# ── API: Download ────────────────────────────────────────────────────────

@app.get("/api/download/{filename}")
async def download(filename: str):
    """Serve a generated clip for download."""
    # Sanitize: prevent path traversal, only allow .mp4/.gif files
    if ".." in filename or "/" in filename or not (filename.endswith(".mp4") or filename.endswith(".gif")):
        raise HTTPException(status_code=400, detail="Invalid filename")
    file_path = CLIPS_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found")
    media_type = "image/gif" if filename.endswith(".gif") else "video/mp4"
    return FileResponse(
        file_path,
        media_type=media_type,
        filename=filename,
    )


# ── API: Clip listing ────────────────────────────────────────────────────

@app.get("/api/clips")
async def list_clips():
    """List all generated clips, newest first (skip zero-byte files from failed encodes)."""
    clips = []
    # Resolve each stat once, inside the loop: the gallery reloads after a
    # delete, and a file disappearing between glob and stat used to 500 the
    # whole listing.
    entries = []
    for f in list(CLIPS_DIR.glob("*.mp4")) + list(CLIPS_DIR.glob("*.gif")):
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

@app.delete("/api/clips/{filename}")
async def delete_clip(filename: str):
    """Delete a generated clip."""
    if ".." in filename or "/" in filename or not (filename.endswith(".mp4") or filename.endswith(".gif")):
        raise HTTPException(status_code=400, detail="Invalid filename")
    file_path = CLIPS_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found")
    file_path.unlink()
    return {"deleted": filename}
