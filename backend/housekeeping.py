"""
Disk housekeeping: the cache/clip pruners and the daily prune loop.

Everything pruned here is a derived artifact or an abandoned working file;
generated clips are the user's exports and are only pruned when
SCENESTER_CLIP_MAX_AGE_DAYS opts in (off by default).
"""

import asyncio
import time

import config


def prune_cache(max_age: float = config.CACHE_MAX_AGE) -> int:
    """Drop cached frames/thumbs older than max_age. Returns files removed.

    Frames are keyed by media + timestamp, so a long browsing habit grows the
    directory without bound. Nothing is lost by expiring them: a stale frame is
    simply re-extracted on the next request.
    """
    cutoff = time.time() - max_age
    removed = 0
    for directory in (config.FRAME_CACHE_DIR, config.THUMB_CACHE_DIR, config.BEAT_CACHE_DIR, config.VTT_CACHE_DIR):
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


def prune_clips(max_age: float = config.CLIP_MAX_AGE) -> int:
    """Delete generated clips older than max_age. No-op unless max_age > 0."""
    if max_age <= 0:
        return 0
    cutoff = time.time() - max_age
    removed = 0
    try:
        for f in config.CLIPS_DIR.iterdir():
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


def prune_partials(max_age: float = 3600) -> int:
    """Delete abandoned working files (a killed clip or cut leaves them behind).

    Covers encodes (`.part`), the multi-range working files (`.seg*` pieces and
    `.concat_*` lists), and the temp `.caption_*.ass` a captioned encode writes:
    a restart mid-caption otherwise leaves that file in the clips dir forever,
    because `_prune_clips` only runs when CLIP_MAX_AGE is set and it is off by
    default. Found by spotting one from a 240s clip in a directory of 8s ones.
    The pattern stays extension-agnostic so an older `.caption_*.srt` is swept
    too.
    """
    cutoff = time.time() - max_age
    removed = 0
    patterns = ("*.part", ".seg*", ".concat_*", ".caption_*")
    try:
        for pattern in patterns:
            for f in config.CLIPS_DIR.glob(pattern):
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink()
                        removed += 1
                except OSError:
                    continue
    except OSError:
        pass
    return removed


async def cache_prune_loop() -> None:
    """Re-run the frame/thumb prune once a day for the life of the process."""
    while True:
        await asyncio.sleep(86400)
        try:
            await asyncio.to_thread(prune_cache)
        except Exception:
            pass
