"""
Scenester — FastAPI application.

The app is assembled here and nowhere else: settings in config.py, the JSON
event log in eventlog.py, the Prometheus scrape in metrics.py, shared caches
in state.py, the access gate in access.py, middleware in middleware.py, and one
router module per route cluster (routes_*.py) over its engine (clips.py,
frames.py, quotes.py, beats.py, captions.py, naming.py, plex.py).
"""

import asyncio
import json
import mimetypes
import os
import shutil
from contextlib import asynccontextmanager

import access
import clips
import config
import eventlog
import frames
import housekeeping
import middleware
import plex
import quotes
import routes_auth
import routes_beats
import routes_clips
import routes_frames
import routes_library
import routes_media
import routes_quotes
from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from metrics import render as render_metrics


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Boot housekeeping plus the background tasks the app needs.

    - Expire old cached frames/thumbnails at boot AND daily (a long-lived
      container otherwise never prunes).
    - Optionally expire generated clips (SCENESTER_CLIP_MAX_AGE_DAYS; off by
      default — those are the user's exports).
    - Warm the subtitle/quote index in the background so the first quote search
      does not pay the build cost.
    """
    if config.CLIPS_DIR_ERROR:
        eventlog.log("clips.dir_unusable", level="error", path=str(config.CLIPS_DIR),
            error=config.CLIPS_DIR_ERROR)
    removed = housekeeping.prune_cache()
    if removed:
        eventlog.log("cache.pruned", files=removed)
    pruned_clips = housekeeping.prune_clips()
    if pruned_clips:
        eventlog.log("clips.pruned", clips=pruned_clips)
    stale_parts = housekeeping.prune_partials(0)
    if stale_parts:
        eventlog.log("clips.swept_parts", parts=stale_parts)

    tasks = [
        asyncio.create_task(housekeeping.cache_prune_loop()),
        asyncio.create_task(quotes.warm_quote_store() if quotes.QUOTE_STORE_SQLITE
                            else quotes.warm_quote_index()),
    ]
    try:
        yield
    finally:
        await shutdown_work(tasks)


async def shutdown_work(background: list) -> None:
    """Stop encodes, background tasks and working files when the app stops.

    Cancelling without awaiting tears the loop down under the tasks ("Task was
    destroyed but it is pending") and can abort a to_thread mid-write, so this
    cancels, awaits, then sweeps. Unfinished jobs are marked done-with-error
    rather than deleted: a client still polling during the grace window gets a
    reason instead of a progress bar stuck at 0%.
    """
    clips.SHUTTING_DOWN = True
    killed = clips.kill_active_encodes()
    pending = [t for t in (list(background) + clips.pending_tasks()
                           + routes_beats.pending_tasks() + frames.pending_tasks())
               if not t.done()]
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
    swept = housekeeping.prune_partials(0)
    interrupted = clips.interrupt_jobs(
        "interrupted: Scenester restarted — request the clip again")
    if killed or pending or swept or interrupted:
        # One line, counted fields: this is the single place a restart is
        # explained, and `jq -r 'select(.event=="shutdown")'` reads it back.
        eventlog.log("shutdown", killed_encodes=len(killed), cancelled_tasks=len(pending),
            swept_files=swept, interrupted_jobs=interrupted)


app = FastAPI(title="Scenester", lifespan=lifespan)

# /api/library is ~490KB of JSON and the client fetches it on every page load.
# Over Tailscale (and especially on mobile) that is the single biggest transfer
# in the app, and it compresses to roughly a tenth. Text/JSON only — images and
# video are already compressed and would only burn CPU.
app.add_middleware(GZipMiddleware, minimum_size=1024)

# Registered innermost first: Starlette wraps the last-added outermost, so the
# stack is timing -> body limit -> access gate -> gzip.
app.middleware("http")(middleware.access_gate)
app.add_middleware(middleware.BodyLimitMiddleware,
                   max_bytes=config.MAX_REQUEST_BYTES)
app.middleware("http")(middleware.time_requests)

app.include_router(routes_auth.router)
app.include_router(routes_library.router)
app.include_router(routes_frames.router)
app.include_router(routes_beats.router)
app.include_router(routes_quotes.router)
app.include_router(routes_media.router)
app.include_router(routes_clips.router)


# ── Static frontend ──────────────────────────────────────────────────────

# Every asset URL carries ?v=<APP_VERSION>, but the same version was live twice
# in one day once: between them a fix shipped and a browser that had cached
# main.js kept running the earlier build, because nothing told it to check.
# `no-cache` (revalidate, 304 on the ETag) closes that hole for any URL: a
# changed file is fetched the next time the page asks for it.
_CACHE_HEADERS = {"Cache-Control": "no-cache"}


class _RevalidatingStatic(StaticFiles):
    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code=status_code)
        response.headers["Cache-Control"] = "no-cache"
        return response


@app.get("/")
async def index():
    return FileResponse(config.STATIC_DIR / "index.html", headers=_CACHE_HEADERS)


# PWA root-level files: service worker + manifest MUST be served from the
# app root (not /static/) so their scope covers the whole app at both the
# Caddy /scenester/ URL and the direct :8096 URL.


@app.get("/sw.js")
async def service_worker():
    return FileResponse(config.STATIC_DIR / "sw.js", headers=_CACHE_HEADERS)


@app.get("/manifest.json")
async def manifest():
    return FileResponse(
        config.STATIC_DIR / "manifest.json",
        media_type="application/manifest+json",
        headers=_CACHE_HEADERS,
    )


# StaticFiles takes Content-Type from mimetypes, and the slim image ships no
# /etc/mime.types, so .woff2 falls through to application/octet-stream. Chrome
# sniffs the format and loads it anyway; Safari refuses a font served with the
# wrong type, and a phone is where this app is used. Registered before the mount
# so it covers every static request.
mimetypes.add_type("font/woff2", ".woff2")

# Serve /static/... from frontend/static/
static_path = config.STATIC_DIR / "static"
if static_path.exists():
    app.mount("/static", _RevalidatingStatic(directory=str(static_path)), name="static")


# ── Probes ────────────────────────────────────────────────────────────────


@app.get("/healthz")
async def healthz():
    """Real readiness probe: the things that make the app useless if broken.

    The old probe (and deploy.sh's) hit "/" and /api/auth/status, which are a
    static file and an in-memory boolean — both stay 200 with Plex unreachable,
    /media unmounted, /data unwritable, or ffmpeg missing.
    """
    problems: list[str] = []

    probe_file = config.CACHE_ROOT / ".healthz"
    try:
        probe_file.write_text("ok")
        probe_file.unlink()
    except OSError as e:
        problems.append(f"cache dir not writable: {e}")
    if config.CACHE_FELL_BACK:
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
        "version": config.APP_VERSION,
        "clips_dir": str(config.CLIPS_DIR),
        "cache_root": str(config.CACHE_ROOT),
        "authenticated": plex.is_authenticated(),
        "access_token_required": bool(access.ACCESS_TOKEN),
        # Load, not health: still 200, because a queue is a wait and not a fault.
        # A monitor can alert on oldest_wait_seconds without the container being
        # reported unhealthy and restarted mid-encode.
        "clip_queue": clips.queue_summary(),
    }
    return Response(
        content=json.dumps(body),
        media_type="application/json",
        status_code=503 if problems else 200,
    )


@app.get("/metrics")
async def metrics():
    """Counters and timings in Prometheus text format.

    Outside the access gate on purpose, like /healthz: it is a probe, and a
    scraper that needs a secret is a scraper nobody configures. It carries
    counts and durations only, never a title, a filename or a media id, so
    nothing here leaks what the library contains.
    """
    return Response(render_metrics(routes_beats.queue_depth()),
                    media_type="text/plain; version=0.0.4; charset=utf-8")
