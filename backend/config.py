"""
Process configuration: every SCENESTER_* knob and where the files live.

`env()` is the only place the pre-rename CLIPARR_* fallback exists, so an
existing container, cron job or hand-written `docker run` keeps working
instead of silently losing its configuration to a default. Settings are read
once, at import, and referenced as `config.X` everywhere else.
"""

import os
import tempfile
from pathlib import Path

APP_VERSION = "2.18.1"


def env(suffix: str, default: str | None = None):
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


# ── Paths ────────────────────────────────────────────────────────────────


def resolve_static_dir() -> Path:
    """Locate the frontend assets.

    In the Docker image main.py is copied to /app alongside a static/
    directory, so the default `backend/static` (== /app/static) already works.
    For local development from a source checkout there is no backend/static —
    fall back to the repo-layout `frontend/` directory so `uvicorn main:app`
    run from backend/ serves the SPA with no build step. A SCENESTER_STATIC_DIR
    env var overrides both.
    """
    configured = env("STATIC_DIR")
    if configured:
        return Path(configured)
    default = Path(__file__).parent / "static"
    if (default / "index.html").exists():
        return default
    return Path(__file__).parent.parent / "frontend"


STATIC_DIR = resolve_static_dir()
# Wrapped: an unguarded mkdir at import time crashes the whole app when the
# mount is missing or unwritable (and blocks ever running as a non-root user).
CLIPS_DIR = Path(env("CLIPS_DIR", "/tmp/clips"))
CLIPS_DIR_ERROR: str | None = None
try:
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
except OSError as _e:
    CLIPS_DIR_ERROR = str(_e)


# ── Derived-artifact cache ────────────────────────────────────────────────
# Frames and thumbnails are the hot path: every scrub/scroll used to re-seek
# the source file on a spinning disk and re-download a full-size poster. Both
# are deterministic for a given (media, timestamp) / media, so cache them on
# disk under /data (a bind mount — survives container recreation, unlike /tmp).
CACHE_DIR = Path(env("CACHE_DIR", "/data/cache"))

# Set when /data is unusable and the cache fell back to a temp dir. That is
# survivable at runtime but means every container recreate loses the frame
# cache, so /healthz reports it instead of staying green.
CACHE_FELL_BACK = False


def pick_cache_root(preferred: Path) -> Path:
    """Return a usable cache root, creating it if needed.

    Importing this module must never fail for want of /data: the container bind
    mounts it, but a dev checkout and the test suite do not have it. Fall back to
    a temp directory (and, if even that fails, to the preferred path — writes are
    best-effort everywhere, so a missing directory just means nothing is cached).
    """
    global CACHE_FELL_BACK
    candidates = [preferred]
    if env("CACHE_DIR") is None:
        candidates.append(Path(tempfile.gettempdir()) / "scenester-cache")
    for candidate in candidates:
        try:
            (candidate / "frames").mkdir(parents=True, exist_ok=True)
            (candidate / "thumbs").mkdir(parents=True, exist_ok=True)
            (candidate / "beats").mkdir(parents=True, exist_ok=True)
            (candidate / "vtt").mkdir(parents=True, exist_ok=True)
            CACHE_FELL_BACK = candidate != preferred
            return candidate
        except OSError:
            continue
    CACHE_FELL_BACK = True
    return preferred


CACHE_ROOT = pick_cache_root(CACHE_DIR)
FRAME_CACHE_DIR = CACHE_ROOT / "frames"
THUMB_CACHE_DIR = CACHE_ROOT / "thumbs"
BEAT_CACHE_DIR = CACHE_ROOT / "beats"
VTT_CACHE_DIR = CACHE_ROOT / "vtt"

# Frame extraction is the single most expensive thing the app does per unit of
# output (fresh ffmpeg process + seek into a multi-GB file). Unbounded parallel
# requests turned one film-strip build into a load-8.6 spike on a 4-core box,
# starving the encoder and the UI. Cap it; queueing beats thrashing.
FRAME_CONCURRENCY = max(1, int(env("FRAME_CONCURRENCY", "2")))
# A wedged ffmpeg holds a semaphore slot forever; with FRAME_CONCURRENCY=2
# two hangs disable the whole film strip until a restart.
FRAME_TIMEOUT = float(env("FRAME_TIMEOUT", "25"))
FRAME_WIDTH = int(env("FRAME_WIDTH", "640"))
THUMB_WIDTH = int(env("THUMB_WIDTH", "320"))
# Encoding a clip is the heaviest thing the box does (decode + scale + encode,
# often while Plex transcodes from the same spindles). Two at a time keeps a
# double-tap responsive without letting a burst of exports swamp 4 cores.
CLIP_CONCURRENCY = max(1, int(env("CLIP_CONCURRENCY", "2")))
# In-process TTL caches. Plex metadata is effectively immutable for a title
# that is already on disk, and the library list only changes when the *arr
# stack imports something, so a short TTL costs nothing and saves a Plex
# roundtrip on every frame, thumb and clip request.
META_TTL = float(env("META_TTL", "300"))
LIBRARY_TTL = float(env("LIBRARY_TTL", "60"))
# The Now Playing banner polls /api/sessions and each call was a Plex
# roundtrip: 495 of them in 22.9 h of uptime. Fifteen seconds is invisible to a
# banner and well above the poll interval. 0 turns the cache off.
SESSIONS_TTL = float(env("SESSIONS_TTL", "15"))

# ── Sizing, timeouts and quotas ──────────────────────────────────────────

MAX_REQUEST_BYTES = int(env("MAX_REQUEST_BYTES", str(256 * 1024)))
CACHE_MAX_AGE = float(env("CACHE_MAX_AGE_DAYS", "14")) * 86400
# Generated clips are the user's *exports*, so pruning them is opt-in:
# SCENESTER_CLIP_MAX_AGE_DAYS unset (0) means never delete anything. Set it and
# the clips directory stops growing without bound (~1.7GB after a few months of
# normal use on this deployment).
CLIP_MAX_AGE = float(env("CLIP_MAX_AGE_DAYS", "0")) * 86400
BEAT_CONCURRENCY = max(1, int(env("BEAT_CONCURRENCY", "1")))
# Optional cap on the decoder threads a scan's ffmpeg may use. Unset leaves
# ffmpeg to choose, which is the measured default; 1-2 is the polite setting on
# the 4-core host that also runs Plex.
_threads = env("BEAT_FFMPEG_THREADS")
BEAT_FFMPEG_THREADS = max(1, int(_threads)) if _threads else None
# Six hours (was one): a rebuild parses every subtitle file in the library
# (a large library of subtitle files, tens of seconds of seeks on a spinning disk).
# The library fingerprint below skips the rebuild entirely when nothing changed;
# override with SCENESTER_QUOTE_INDEX_TTL when adding SRTs mid-session.
QUOTE_INDEX_TTL = float(env("QUOTE_INDEX_TTL", str(6 * 3600)))
# The queue is bounded because the semaphore is not. CLIP_CONCURRENCY bounds how
# many ffmpeg processes run at once; nothing bounded how many requests could be
# parked behind them, so a burst was accepted and then waited, invisibly.
CLIP_QUEUE_MAX = int(env("CLIP_QUEUE_MAX", "8"))
# A wedged encode holds a concurrency slot until the process dies. The deadline
# scales with the requested length (the slowest measured tier, libx264, runs at
# about 11x realtime, so 30x is generous) and is capped so a long cut cannot hang
# for a day.
CLIP_ENCODE_TIMEOUT_FACTOR = float(env("CLIP_ENCODE_TIMEOUT_FACTOR", "30"))
CLIP_ENCODE_TIMEOUT_MAX = float(env("CLIP_ENCODE_TIMEOUT_MAX", str(4 * 3600)))
