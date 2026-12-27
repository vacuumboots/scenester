"""Clip names and cut identities: the one place a filename is decided.

The clip cache is keyed on the filename, so a name *is* a cache key: two
selections that render the same pixels must produce the same name and land on
the same cached file, and anything that changes the pixels must change the
name. That rule is the reason this lives in its own module rather than beside
whichever route happened to need it first.
"""

import hashlib
import re

# Encoder revision. The clip cache is keyed on the filename, so a change to the
# bytes the encoder writes must change the name: without this, a request whose
# range already has a pre-change render answers "ready" and hands back the old,
# larger file (3.9 Mbps q23 exports were ~2x what q30 produces). `q30` names
# clips.VAAPI_ENCODE_QUALITY and clips.FALLBACK_X264_CRF; a test asserts the
# tag and the constant agree, so bump them in one edit.
ENCODE_TAG = "q30"

# Filename token per caption motion preset. Same rule as ENCODE_TAG: the name
# is the clip cache, so a preset whose animation was redrawn needs a new token
# (pop3 / fade3 = eased curves and the wide pop, v2.13.0; pop2 / fade2 were
# v2.11.2; reveal and rise arrived in v2.12.0; the reveal colour flash and the
# glow halo arrived in v2.14.0, which is why reveal2 is here now.)
_MOTION_TOKENS = {
    "pop": "pop3",
    "fade": "fade3",
    "reveal": "reveal2",
    "rise": "rise",
    "glow": "glow",
}


def encode_tag(is_gif: bool) -> str:
    """Filename token for the current encoder settings, or "" for GIF.

    GIF renders never touched the h264 quantiser or the scale policy, so their
    names stay as they were. Everything else gains the token, including a plain
    clip with no captions: its pixels changed too.
    """
    return "" if is_gif else "-" + ENCODE_TAG


def slugify(text: str) -> str:
    """Convert a title to a filename-safe slug, keeping letters in any script.

    ASCII-only stripping turned every non-Latin title into "unknown": 東京物語
    and 砂の女 slugged identically, so the same range from either film produced
    the same filename and the second POST returned the first film's clip as
    "ready" (the clip cache is keyed on the filename).
    """
    # \w is unicode-aware: letters survive, punctuation does not.
    s = re.sub(r"[^\w _-]", "", text, flags=re.UNICODE)
    s = re.sub(r"[ _-]+", "_", s).strip("_")
    return s or "unknown"


def clip_variant(
    captions: bool, vertical: bool, words_per_chunk: int,
    caption_color: str, caption_position: str,
    audio_track: int | None = 0,
    caption_size: str = "medium", caption_style: str = "outline",
    caption_highlight: str = "yellow",
    caption_motion: str = "none",
) -> str:
    """Filename suffix describing the render options, or "" for the plain clip.

    The clip cache is keyed on the filename, so the filename MUST change when
    anything that alters the pixels changes — otherwise toggling "Burn
    subtitles" after a captionless export of the same range returns the old
    file in the `ready` path and the captions silently never appear.

    Audio counts too, and it is not only a pixel question: the same range of a
    dual-language film is a different clip per track. Track 0 is left out of
    the name so the historical filenames stay valid.

    Plain clip (no captions, no crop, first track) keeps the historical name so
    existing clips and their filenames stay valid.
    """
    parts: list[str] = []
    if vertical:
        parts.append("v")
    if captions:
        parts.append(f"cap{words_per_chunk}")
        if caption_position != "bottom":
            parts.append(caption_position)
        if caption_color != "white":
            parts.append(caption_color)
        if caption_size != "medium":
            parts.append(f"sz{caption_size}")
        if caption_style != "outline":
            parts.append(caption_style)
        # Only the karaoke look draws the highlight colour, so only then does it
        # change the pixels (and therefore the name).
        if caption_style == "karaoke" and caption_highlight != "yellow":
            parts.append(f"hl{caption_highlight}")
        # Motion changes every frame, so it always joins the name when set. The
        # name is the clip cache, so each preset carries the revision of the
        # animation it draws: v2.11.2 rewrote pop and fade (pop2 / fade2) and
        # v2.12.0 added reveal and rise. A new preset or a redrawn curve bumps
        # its own token here, or an old render answers a new request.
        if caption_motion != "none":
            parts.append(_MOTION_TOKENS.get(caption_motion, caption_motion))
    if audio_track is not None and audio_track != 0:
        parts.append(f"a{audio_track}")
    return "-" + "-".join(parts) if parts else ""


def clip_basename(
    meta: dict, start_sec: float, end_sec: float, variant: str = "",
) -> str:
    """Build a human-friendly clip filename without extension.

    Sub-second precision is kept to one decimal so distinct clips never
    collide (same-integer-second ranges produce different filenames).
    `variant` carries the render options (captions/crop) — see clip_variant.

    Movies:    Movie_Title_2014_19774_5307.2-5337.4
    Episodes:  Show_Title_S01E03_12345_5307.2-5337.4
    """
    title = slugify(meta.get("title", "Unknown"))
    # The library holds same-titled films (three "Mother", two "Bottle Rocket")
    # and duplicate copies. Year separates most of them; the media id is the
    # only true unique key, because duplicates share a title AND a year.
    year = meta.get("year")
    if year:
        title = f"{title}_{year}"
    if meta.get("type") == "episode":
        show = slugify(meta.get("show_title", ""))
        s = str(meta.get("season", 0)).zfill(2)
        e = str(meta.get("episode", 0)).zfill(2)
        prefix = f"{show}_{title}_S{s}E{e}" if show else f"{title}_S{s}E{e}"
    else:
        prefix = title
    start = f"{start_sec:.1f}"
    end = f"{end_sec:.1f}"
    media_id = meta.get("media_id")
    tag = f"_{media_id}" if media_id else ""
    return f"{prefix}{tag}_{start}-{end}{variant}"


def cut_tag(ranges: list[tuple[float, float]]) -> str:
    """Filename suffix that identifies one exact multi-range selection.

    The clip cache is keyed on the filename, so two different cuts of the same
    span must not collide. A digest of the ranges (to 0.01s) does that while
    staying readable: `-cut4-93f21a0c`.
    """
    key = ";".join(f"{s:.2f}-{e:.2f}" for s, e in ranges)
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
    return f"-cut{len(ranges)}-{digest}"
