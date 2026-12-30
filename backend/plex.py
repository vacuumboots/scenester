"""
Plex API client for Scenester.

Talks to the Plex server to fetch library metadata, active sessions,
thumbnails, and media file paths. Paths are translated from Plex's
internal `/data/media` prefix to the `/media` bind mount inside the container.

Supports OAuth login via plex.tv/pin flow — the user
enters a code at https://plex.tv/link. The resulting token is persisted to
/data/plex_token.json so it survives container restarts.
"""

import asyncio
import json
import os
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin

import httpx

PLEX_URL = os.getenv("PLEX_URL", "http://host.docker.internal:32400")
PLEX_TV = "https://plex.tv"

# Media path translation: Plex's internal path prefix → the container's
# bind-mount prefix. Override via env when the layout differs.
PLEX_MEDIA_SRC = os.getenv("PLEX_MEDIA_SRC", "/data/media")
PLEX_MEDIA_DST = os.getenv("PLEX_MEDIA_DST", "/media")

# Token persistence. SCENESTER_DATA_DIR is the current name; CLIPARR_DATA_DIR
# is honoured so an older container definition does not lose the saved login.
DATA_DIR = Path(os.getenv("SCENESTER_DATA_DIR") or os.getenv("CLIPARR_DATA_DIR") or "/data")
TOKEN_FILE = DATA_DIR / "plex_token.json"
CLIENT_ID_FILE = DATA_DIR / "client_id.json"

_token: Optional[str] = None
_client_id: Optional[str] = None
_client: Optional[httpx.AsyncClient] = None


# ── Token management ──────────────────────────────────────────────────────

def _load_token() -> Optional[str]:
    """Try to load a persisted token from disk."""
    try:
        if TOKEN_FILE.exists():
            data = json.loads(TOKEN_FILE.read_text())
            return data.get("token")
    except Exception:
        pass
    return None


def get_token() -> str:
    """Return the current Plex token, trying: memory → file → env var."""
    global _token
    if _token:
        return _token
    _token = _load_token()
    if _token:
        return _token
    return os.getenv("PLEX_TOKEN", "")


def set_token(t: str) -> None:
    """Save a token to memory and persist to disk."""
    global _token
    _token = t
    try:
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(json.dumps({"token": t}))
        os.chmod(TOKEN_FILE, 0o600)
    except Exception:
        pass  # Non-fatal — still have it in memory


def clear_token() -> None:
    """Remove the token from memory and disk."""
    global _token
    _token = None
    try:
        if TOKEN_FILE.exists():
            TOKEN_FILE.unlink()
    except Exception:
        pass


def is_authenticated() -> bool:
    """Check whether we have a usable token."""
    return bool(get_token())


# ── Client identifier ─────────────────────────────────────────────────────

def _load_client_id() -> str:
    """Load or generate a persistent client identifier for plex.tv."""
    global _client_id
    if _client_id:
        return _client_id
    try:
        if CLIENT_ID_FILE.exists():
            data = json.loads(CLIENT_ID_FILE.read_text())
            _client_id = data.get("client_id")
            if _client_id:
                return _client_id
    except Exception:
        pass
    # Generate a new one
    _client_id = str(uuid.uuid4())
    try:
        CLIENT_ID_FILE.parent.mkdir(parents=True, exist_ok=True)
        CLIENT_ID_FILE.write_text(json.dumps({"client_id": _client_id}))
        os.chmod(CLIENT_ID_FILE, 0o600)
    except Exception:
        pass
    return _client_id


# ── HTTP ──────────────────────────────────────────────────────────────────

def _headers() -> dict:
    """Build request headers, using the current token."""
    token = get_token()
    h = {"Accept": "application/json"}
    if token:
        h["X-Plex-Token"] = token
    return h


def _plex_tv_headers() -> dict:
    """Headers for plex.tv OAuth endpoints (no auth token needed)."""
    return {
        "Accept": "application/json",
        "X-Plex-Client-Identifier": _load_client_id(),
        "X-Plex-Product": "Scenester",
        "X-Plex-Version": "1.0",
    }


def get_client() -> httpx.AsyncClient:
    """Return a shared async HTTP client (lazy init)."""
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=30)
    return _client


async def _get(path: str) -> dict:
    """GET a Plex API endpoint, return parsed JSON."""
    client = get_client()
    url = urljoin(PLEX_URL, path)
    resp = await client.get(url, headers=_headers())
    resp.raise_for_status()
    return resp.json()


# One retry for an image fetch, 0.2 s apart (Plex blips twice in a week).
IMAGE_RETRY_DELAY = 0.2


async def fetch_image(thumb_path: str) -> tuple[bytes, str]:
    """Download a raw image (poster/fanart) from Plex by its thumb path.

    Takes the thumb path directly (e.g. "/library/metadata/123/thumb/456")
    so callers that already hold metadata never pay a second API roundtrip
    just to re-read the path.

    One retry 0.2 s later: /api/thumb answered 502 twice on Plex blips, and an
    image fetch is idempotent, so a single dropped connection should not reach
    the browser.
    """
    client = get_client()
    url = urljoin(PLEX_URL, thumb_path)
    for attempt in (1, 2):
        try:
            resp = await client.get(url, headers=_headers())
            resp.raise_for_status()
            return resp.content, resp.headers.get("content-type", "image/jpeg")
        except Exception:
            if attempt == 2:
                raise
            await asyncio.sleep(IMAGE_RETRY_DELAY)


# ── OAuth: PIN flow ───────────────────────────────────────────────────────

async def create_pin() -> dict:
    """Create a Plex PIN for OAuth login.

    Returns dict with keys: id (int), code (str).
    The user enters this code at https://plex.tv/link."""
    client = get_client()
    resp = await client.post(
        f"{PLEX_TV}/api/v2/pins",
        headers=_plex_tv_headers(),
        data={"strong": "true"},
    )
    resp.raise_for_status()
    data = resp.json()
    return {"id": data["id"], "code": data["code"]}


async def check_pin(pin_id: int) -> dict:
    """Check the status of a Plex OAuth PIN.

    Returns dict with:
      status: "waiting" | "done" | "error"
      error:  str (only when status="error")
    """
    client = get_client()
    try:
        resp = await client.get(
            f"{PLEX_TV}/api/v2/pins/{pin_id}",
            headers=_plex_tv_headers(),
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        return {"status": "error", "error": str(e)}

    auth_token = data.get("authToken")
    if auth_token:
        set_token(auth_token)
        return {"status": "done"}
    return {"status": "waiting"}


# ── Path translation ──────────────────────────────────────────────────────

def _find_subtitle_path(file_path: str) -> str | None:
    """Find the .srt subtitle file belonging to this media file.

    Order matters: the file whose name matches the media stem wins, and only
    among those does English (.en.srt) win. Preferring English library-wide
    first picked a *different* film's subtitles whenever a directory held more
    than one SRT (confirmed: Film.mkv + Film.srt + Other_Movie.en.srt returned
    Other_Movie.en.srt, which burns the wrong dialogue onto the clip).
    """
    if not file_path or not os.path.exists(file_path):
        return None
    media_dir = os.path.dirname(file_path)
    media_stem = os.path.splitext(os.path.basename(file_path))[0]

    candidates: list[str] = []
    try:
        for entry in os.listdir(media_dir):
            if not entry.lower().endswith(".srt"):
                continue
            full = os.path.join(media_dir, entry)
            if not os.path.isfile(full):
                continue
            candidates.append(full)
    except OSError:
        return None

    if not candidates:
        return None

    def _is_english(path: str) -> bool:
        base = os.path.basename(path).lower()
        return ".en." in base or base.endswith(".en.srt")

    def _belongs_to_media(path: str) -> bool:
        sub_stem = os.path.splitext(os.path.basename(path))[0]
        return sub_stem == media_stem or sub_stem.startswith(media_stem + ".")

    # Pass 1: subtitles for THIS file (stem, or stem + suffix like .1080p/.en).
    owned = [c for c in candidates if _belongs_to_media(c)]
    pool = owned or candidates

    for c in pool:
        if _is_english(c):
            return c
    return pool[0]


def _translate_path(mc: dict) -> str:
    """Convert Plex internal path to container bind-mount path.

    Plex stores media at /data/media/movies/Film.mkv inside
    Media[0].Part[0].file, but the container sees /media/movies/Film.mkv
    via the bind mount.

    When multiple versions exist (e.g. 4K + 1080p), prefers 1080p
    (height <= 1080) to produce clips at a manageable resolution.
    """
    candidates: list[tuple[str, int]] = []  # (path, height)
    for media in mc.get("Media", []):
        height = media.get("height", 0)
        for part in media.get("Part", []):
            fp = part.get("file", "")
            if fp:
                candidates.append((fp, height))
    if not candidates:
        return ""

    # Prefer 1080p or lower; pick smallest height that's >= 720
    for fp, h in candidates:
        if 720 <= h <= 1080:
            return fp.replace(PLEX_MEDIA_SRC, PLEX_MEDIA_DST, 1)
    # Fall back to any height (e.g. 4K-only content)
    return candidates[0][0].replace(PLEX_MEDIA_SRC, PLEX_MEDIA_DST, 1)


# ── Plex API ──────────────────────────────────────────────────────────────

async def get_sessions() -> list[dict]:
    """Return currently active Plex sessions.

    Returns a list of dicts with keys:
      title, viewOffset (seconds), duration (ms), media_id, type, state
    """
    data = await _get("/status/sessions")
    sessions = []
    for mc in data.get("MediaContainer", {}).get("Metadata", []):
        sessions.append({
            "title": mc.get("title", "Unknown"),
            "viewOffset": mc.get("viewOffset", 0) // 1000,  # ms → seconds
            "duration": mc.get("duration", 0),             # ms
            "media_id": int(mc.get("ratingKey", 0)),
            "type": mc.get("type", "movie"),
            "state": mc.get("Player", {}).get("state", "unknown"),
        })
    return sessions


# The Plex synopsis is deliberately NOT in the library listing: the grid card is
# poster, title, runtime and year, and the full paragraph belongs in the editor
# under the credit line (get_metadata carries it). Cutting it to 120 chars for
# the card cost ~250 KB of /api/library payload to render text that read as
# neither the film nor a blurb.
def _parse_item(mc: dict) -> dict:
    """One Plex Metadata dict -> a library listing item."""
    item = {
        "title": mc.get("title", "Unknown"),
        "year": mc.get("year"),
        "thumb": mc.get("thumb"),
        "media_id": int(mc.get("ratingKey", 0)),
        "type": mc.get("type", "movie"),
        "duration": mc.get("duration", 0),  # ms
        "file_path": _translate_path(mc),   # container path ('' if no playable part)
    }
    if item["type"] == "episode":
        # Episodes usually carry `year`; the older rows carry only the show's
        # `parentYear`, which is the year the editor header prints.
        item["year"] = item["year"] or mc.get("parentYear")
        item["show_title"] = mc.get("grandparentTitle", "")
        item["season"] = mc.get("parentIndex", 0)
        item["episode"] = mc.get("index", 0)
    return item


async def _get_section_items(section_id: int) -> list[dict]:
    """Fetch all items from a library section."""
    data = await _get(f"/library/sections/{section_id}/all")
    return [_parse_item(mc) for mc in data.get("MediaContainer", {}).get("Metadata", [])]


async def get_library_sections() -> list[dict]:
    """Auto-detect MOVIE sections only, return combined library items.

    TV has its own listing (`get_tv_sections`): the movie grid and the
    subtitle-line quote index are both built from this list, so episodes must
    not appear in it.

    Returns a flat list of all items from all movie sections.
    Each item has a 'type' field: 'movie'.
    """
    data = await _get("/library/sections")
    sections = data.get("MediaContainer", {}).get("Directory", [])
    all_items = []
    for section in sections:
        stype = section.get("type", "")
        if stype == "movie":
            items = await _get_section_items(int(section["key"]))
            all_items.extend(items)
    return all_items


async def _get_tv_section(section_id: int) -> list[dict]:
    """One TV section as shows with nested seasons and episodes.

    TV is a tree on disk (Show (Year)/Season N/episode.mkv), so it is a tree
    here too: the movie listing is flat, but episodes only make sense grouped
    by show and season. A show entry itself has no playable Media/Part, so the
    episodes come from Plex's episode query (type=4); the show query (plain
    /all) supplies title, year and poster.
    """
    shows_data = await _get(f"/library/sections/{section_id}/all")
    episodes_data = await _get(f"/library/sections/{section_id}/all?type=4")

    by_show: dict[int, list[dict]] = {}
    for mc in episodes_data.get("MediaContainer", {}).get("Metadata", []):
        if mc.get("type") != "episode":
            continue
        ep = _parse_item(mc)
        by_show.setdefault(int(mc.get("grandparentRatingKey") or 0), []).append(ep)

    shows: list[dict] = []
    for mc in shows_data.get("MediaContainer", {}).get("Metadata", []):
        if mc.get("type") != "show":
            continue
        media_id = int(mc.get("ratingKey", 0))
        seasons: dict[int, list[dict]] = {}
        for ep in by_show.get(media_id, []):
            seasons.setdefault(int(ep.get("season") or 0), []).append(ep)
        shows.append({
            "media_id": media_id,
            "title": mc.get("title", "Unknown"),
            "year": mc.get("year"),
            "thumb": mc.get("thumb"),
            "seasons": [
                {
                    "season": num,
                    "episodes": sorted(seasons[num],
                                       key=lambda e: e.get("episode") or 0),
                }
                # Season 0 is Plex's specials: kept, ordered after the numbered
                # seasons the way Plex's own list puts it.
                for num in sorted(seasons, key=lambda n: (n == 0, n))
            ],
        })
    return shows


async def get_tv_sections() -> list[dict]:
    """Every show in every TV ('show') section, nested show -> seasons -> episodes."""
    data = await _get("/library/sections")
    sections = data.get("MediaContainer", {}).get("Directory", [])
    shows: list[dict] = []
    for section in sections:
        if section.get("type", "") == "show":
            shows.extend(await _get_tv_section(int(section["key"])))
    shows.sort(key=lambda s: (s["title"] or "").casefold())
    return shows


def _audio_tracks(mc: dict) -> list[dict]:
    """Audio streams of the first part, in ffmpeg's `-map 0:a:N` order.

    Plex nests streams inside each Part. Scenester addresses one part (see the
    multi-part limitation), so these ordinals are relative to that part, which
    is exactly what `-map 0:a:{index}` means.

    The first audio stream is NOT the right default. A file that carries a dub
    lists the dub first: one title here is AC-3 stereo Russian at index 0 with
    the Persian original (DTS 5.1) at index 1, so mapping a:0 exports the
    wrong language. Plex marks the intended track `selected`, which is the one
    its own player would start with.
    """
    parts = (mc.get("Media") or [{}])[0].get("Part") or []
    streams = parts[0].get("Stream") if parts else None
    tracks: list[dict] = []
    for s in streams or []:
        if s.get("streamType") != 2:      # 1 video, 2 audio, 3 subtitle
            continue
        tracks.append({
            "index": len(tracks),
            "codec": (s.get("codec") or "").lower(),
            "channels": s.get("channels") or 0,
            "language": s.get("language") or "",
            "language_code": s.get("languageCode") or "",
            "title": s.get("title") or "",
            "default": bool(s.get("default")),
            "selected": bool(s.get("selected")),
        })
    return tracks


def _default_audio_track(tracks: list[dict]) -> int | None:
    """The track a clip should use when the client does not name one.

    None means the source has no audio stream at all, which the clip path has
    to handle explicitly (`-an`): mapping `0:a:0` on a silent film makes ffmpeg
    fail with "matches no streams" and no clip ever renders.
    """
    for t in tracks:
        if t["selected"]:
            return t["index"]
    for t in tracks:
        if t["default"]:
            return t["index"]
    return 0 if tracks else None


def _directors(mc: dict) -> list[str]:
    """Director names from a Plex metadata dict, in Plex's order.

    Plex sends tags as a list of dicts (``{"id": ..., "tag": "Masaharu Take"}``),
    not as strings, and omits the key entirely when it has nothing to say, so a
    film whose folder gave Plex no director reports an empty list rather than
    raising. Only the first name is used in the editor header, but the API keeps
    the list: co-directed films exist and the UI should not have to guess.
    """
    out: list[str] = []
    for tag in mc.get("Director") or []:
        name = (tag.get("tag") or "").strip() if isinstance(tag, dict) else str(tag).strip()
        if name:
            out.append(name)
    return out


async def get_metadata(media_id: int) -> dict:
    """Fetch full metadata for a single media item.

    Returns dict with: title, duration (ms), file_path, thumb, year,
    summary, type, audio_tracks, audio_track, and episode-specific fields
    (show_title, season, episode).
    """
    data = await _get(f"/library/metadata/{media_id}")
    mc = data.get("MediaContainer", {}).get("Metadata", [])
    if not mc:
        raise ValueError(f"Media ID {media_id} not found")
    mc = mc[0]

    tracks = _audio_tracks(mc)
    dirs = _directors(mc)
    item = {
        "title": mc.get("title", "Unknown"),
        "media_id": int(mc.get("ratingKey", 0)),
        "duration": mc.get("duration", 0),       # ms
        "file_path": _translate_path(mc),
        "subtitle_path": _find_subtitle_path(_translate_path(mc)),
        "thumb": mc.get("thumb"),
        "year": mc.get("year"),
        "summary": mc.get("summary", ""),
        "type": mc.get("type", "movie"),
        "directors": dirs,
        "director": dirs[0] if dirs else "",
        "audio_tracks": tracks,
        "audio_track": _default_audio_track(tracks),
    }
    if item["type"] == "episode":
        item["show_title"] = mc.get("grandparentTitle", "")
        item["season"] = mc.get("parentIndex", 0)
        item["episode"] = mc.get("index", 0)

    return item
