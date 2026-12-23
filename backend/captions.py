"""Subtitle lines and caption looks: the one home for caption text and timing.

Two questions live here. What does a subtitle file say (``parse_srt``), and what
does a burned-in caption look like and when is it on screen (``chunk_srt_for_social``,
``force_style``, ``caption_burn``). They are pure functions over text and
numbers so the rules can be read, and tested, without an encode.
"""

import re
from pathlib import Path

# ── Reading .srt files ────────────────────────────────────────────────────

_SRT_RE = re.compile(
    r"(\d+)\s*\n"                      # index
    r"(\d{2}):(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*"   # start timestamp
    r"(\d{2}):(\d{2}):(\d{2})[.,](\d{3})\s*\n"       # end timestamp
    r"((?:.+\n?)+?)(?=\n\n|\n*$)",                    # text (one or more lines)
    re.MULTILINE,
)

_STRIP_HTML = re.compile(r"<[^>]+>")


def _srt_timestamp(h: str, m: str, s: str, ms: str) -> float:
    """Convert SRT timestamp components to seconds."""
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def _fmt_srt_timestamp(total_sec: float) -> str:
    """Format seconds as an SRT timestamp: HH:MM:SS,mmm."""
    h = int(total_sec // 3600)
    m = int((total_sec % 3600) // 60)
    s = int(total_sec % 60)
    ms = int((total_sec % 1) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def parse_srt(srt_path: str) -> list[dict]:
    """Parse an .srt file into a list of {start, end, text} dicts.

    start/end are in seconds. Blank lines and HTML tags are stripped.
    """
    try:
        content = Path(srt_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        try:
            content = Path(srt_path).read_text(encoding="latin-1")
        except OSError:
            return []

    entries: list[dict] = []
    for match in _SRT_RE.finditer(content):
        start = _srt_timestamp(match.group(2), match.group(3), match.group(4), match.group(5))
        end = _srt_timestamp(match.group(6), match.group(7), match.group(8), match.group(9))
        text = match.group(10).strip()
        # Strip HTML tags, collapse whitespace
        text = _STRIP_HTML.sub("", text)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            entries.append({"start": start, "end": end, "text": text})
    return entries


# ── Chunking for the burned-in look ───────────────────────────────────────

# Caption chunks must never overlap. libass stacks simultaneous events, so two
# chunks sharing a moment render as one line ABOVE the other instead of one
# after the other — the "second subtitle appears on top" bug. Fast SRT lines,
# short entries and two-speaker dialogue (genuinely overlapping source entries)
# all produced overlaps here.
CAPTION_CHUNK_GAP = 0.02      # air between chunks that had to be pushed
CAPTION_MIN_DISPLAY = 0.40    # shortest chunk worth reading
CAPTION_MIN_VISIBLE = 0.12    # last resort so no chunk is zero-length


def chunk_srt_for_social(srt_entries: list[dict], words_per_chunk: int = 3) -> str:
    """Convert parsed SRT entries into a new SRT with word-chunked timing.

    Each subtitle entry is split into groups of about `words_per_chunk` words,
    with the entry's time span distributed across the groups, so the on-screen
    line advances with the speech. Groups are re-balanced within the entry when
    the naive split would flash each one for less than CAPTION_MIN_DISPLAY: a
    short line shows two or three words with room to read them, rather than
    four chunks nobody can see.
    """
    chunks: list[dict] = []
    for entry in srt_entries:
        words = entry["text"].split()
        if not words:
            continue

        total_words = len(words)
        duration = max(entry["end"] - entry["start"], 0.0)

        groups = _caption_word_groups(words, words_per_chunk)
        if len(groups) > 1 and duration / len(groups) < CAPTION_MIN_DISPLAY:
            # Fewer, longer chunks: readability is a budget, and the budget is
            # the entry's own airtime.
            want = max(1, int(duration / CAPTION_MIN_DISPLAY))
            per_group = -(-total_words // want)          # ceil: fewest groups
            groups = _caption_word_groups(words, max(words_per_chunk, per_group))

        # Proportional to word count, so a longer group holds the screen longer.
        cursor = 0
        for group in groups:
            frac_start = cursor / total_words
            frac_end = min((cursor + len(group)) / total_words, 1.0)
            cursor += len(group)
            chunks.append({
                "start": entry["start"] + frac_start * duration,
                "end": entry["start"] + frac_end * duration,
                "text": " ".join(group).upper(),  # uppercase for impact
            })

    _sequence_caption_chunks(chunks)

    # Build new SRT
    lines: list[str] = []
    for idx, c in enumerate(chunks, 1):
        lines.append(str(idx))
        lines.append(
            f"{_fmt_srt_timestamp(c['start'])} --> {_fmt_srt_timestamp(c['end'])}"
        )
        lines.append(c["text"])
        lines.append("")  # blank line separator

    return "\n".join(lines)


def _caption_word_groups(words: list[str], size: int) -> list[list[str]]:
    """Split words into near-equal groups of at most about `size` words."""
    size = max(1, size)
    n = max(1, -(-len(words) // size))          # ceil
    base, extra = divmod(len(words), n)
    groups: list[list[str]] = []
    cursor = 0
    for g in range(n):
        take = base + (1 if g < extra else 0)
        if take:
            groups.append(words[cursor:cursor + take])
        cursor += take
    return groups


def _sequence_caption_chunks(chunks: list[dict]) -> None:
    """Sort chunks by start and make them strictly sequential, in place.

    One job: no two chunks may share a moment on screen. Chunks that merely
    touch are left exactly where they are (the common case, so word timing
    stays true to the speech); a chunk that starts before the previous one ends
    is pushed forward by CAPTION_CHUNK_GAP, never pulled backwards. That is the
    fix for a line followed quickly by another appearing ABOVE it: the overlap
    came from here, and libass stacks simultaneous events instead of stacking
    them in time.
    """
    chunks.sort(key=lambda c: c["start"])
    prev_end: float | None = None
    for c in chunks:
        start = c["start"]
        if prev_end is not None and start < prev_end:
            start = prev_end + CAPTION_CHUNK_GAP
        end = c["end"]
        if end <= start:
            end = start + CAPTION_MIN_VISIBLE
        c["start"], c["end"] = start, end
        prev_end = end


# ── The caption look ──────────────────────────────────────────────────────

# Presets, not free numbers. Values are in the ASS script's PlayRes (384x288),
# which libass scales to the real frame, so "large" is large on a 1080p clip
# and on a 1080x1920 vertical one alike. 28/60 are the shipped defaults — keep
# them so an unedited export looks exactly as it did before these options.
_CAPTION_FONT_SIZES = {"small": 20, "medium": 28, "large": 38}
_CAPTION_POSITIONS = {
    "top": ("8", 40),        # top-centre
    "middle": ("5", 0),      # dead centre (MarginV is ignored for 5)
    "lower": ("2", 110),     # lower-third, raised above the default
    "bottom": ("2", 60),     # bottom-centre (default)
}


def force_style(caption_color: str, caption_size: str,
                caption_position: str, caption_style: str) -> str:
    """The libass `force_style` string for a caption look.

    Presets rather than free numbers: the owner clips from a phone with limited
    fine motor control, so nothing here is a slider. `box` switches BorderStyle
    to 3, where libass fills the panel from OutlineColour (it is the box colour,
    not a border) and Outline is the padding in px at the script resolution.
    """
    primary = "&H00FFFFFF" if caption_color == "white" else "&H0000FFFF"
    font_size = _CAPTION_FONT_SIZES.get(caption_size, 28)
    alignment, margin_v = _CAPTION_POSITIONS.get(caption_position, ("2", 60))
    if caption_style == "box":
        style_tail = ("BorderStyle=3,Outline=6,Shadow=0,"
                      "OutlineColour=&H8F000000,BackColour=&H8F000000,")
    else:
        style_tail = ("BorderStyle=1,Outline=3,Shadow=1,"
                      "BackColour=&H00000000,OutlineColour=&H00000000,")
    return ("FontName=Arial Bold,"
            f"FontSize={font_size},"
            f"PrimaryColour={primary},"
            f"{style_tail}"
            f"MarginV={margin_v},"
            f"Alignment={alignment}")


def caption_burn(entries: list[dict], start_sec: float, duration: float,
                 words_per_chunk: int, caption_color: str,
                 caption_position: str, caption_size: str,
                 caption_style: str) -> tuple[str | None, str | None]:
    """(subtitle text, force_style) for the cues that overlap this clip.

    Returns text rather than writing a file so the caller keeps ownership of
    CLIPS_DIR and the temp name — which is also what makes the cue clipping
    testable without an encode.
    """
    clip_start = start_sec
    clip_end = start_sec + duration
    relevant: list[dict] = []
    for e in entries:
        if e["end"] <= clip_start or e["start"] >= clip_end:
            continue
        s = max(e["start"], clip_start) - clip_start
        e_end = min(e["end"], clip_end) - clip_start
        if e_end - s >= 0.1:
            relevant.append({"start": s, "end": e_end, "text": e["text"]})
    if not relevant:
        return None, None
    chunked = chunk_srt_for_social(relevant, words_per_chunk=words_per_chunk)
    style = force_style(caption_color, caption_size, caption_position,
                        caption_style)
    return chunked, style
