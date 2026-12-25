"""
Shared caches: the Plex metadata TTL cache every route cluster reads.

`metadata()` is the one lookup for a title's Plex record: it caches for
META_TTL and re-checks a missing subtitle instead of serving None for the rest
of the TTL (Bazarr can add one while an entry is fresh).
"""

import re
import time
from pathlib import Path

import config
import plex

meta_cache: dict[int, tuple[float, dict]] = {}


async def metadata(media_id: int) -> dict:
    """plex.get_metadata with a TTL cache. Raises ValueError if unknown."""
    hit = meta_cache.get(media_id)
    now = time.time()
    if hit and now - hit[0] < config.META_TTL:
        meta = hit[1]
        # Bazarr (or a sidecar edit) can add a subtitle while the entry is
        # still fresh: re-check a missing one instead of serving None for the
        # rest of the TTL. The original timestamp is kept so the TTL is not
        # extended past the Plex fetch it was measured from.
        if meta.get("subtitle_path") is None and meta.get("file_path"):
            sub = plex._find_subtitle_path(meta["file_path"])
            if sub:
                meta = {**meta, "subtitle_path": sub}
                meta_cache[media_id] = (hit[0], meta)
        return meta
    meta = await plex.get_metadata(media_id)
    meta_cache[media_id] = (now, meta)
    # Bound the dict so a long browse session cannot grow it without limit.
    if len(meta_cache) > 4096:
        for mid, _ in sorted(meta_cache.items(), key=lambda kv: kv[1][0])[:1024]:
            meta_cache.pop(mid, None)
    return meta


def cache_path(directory: Path, key: str) -> Path:
    """Filesystem-safe cache path (keys are numeric, but ids can be tuples)."""
    return directory / (re.sub(r"[^0-9A-Za-z_.-]", "_", key))
