"""Subtitle lines and caption looks: the one home for caption text and timing.

Two questions live here. What does a subtitle file say (``parse_srt``), and what
does a burned-in caption look like and when is it on screen (``chunk_entries``,
``caption_look``, ``caption_burn``). The burn is an ASS document generated per
clip — not a sidecar and not an SRT with `force_style` — for two measured
reasons:

* ffmpeg's `force_style` hands `Alignment` to libass in legacy SSA numbering, so
  `Alignment=8` drew the "Top" preset in the middle of the left edge and
  `Alignment=5` drew "Middle" in the top-left corner. A style line inside an ASS
  file is read as real v4+ numpad alignment, which puts every preset where the
  preview says it is.
* Only ASS can express per-word karaoke highlighting (``\\k``), a real bold
  face (the container has only DejaVu, and `FontName=Arial Bold` resolved to
  its Book weight), and the TikTok look in one place.

Caption look and timing stay pure over text and numbers so the rules can be
read, and tested, without an encode. ``parse_srt`` shells out to the Blood
parser binary.
"""

import json
import os
import re
import shutil
import subprocess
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


def _round_half_up(x: float) -> int:
    """Round to the nearest integer, halves up.

    `round()` is banker's rounding (12.5 -> 12), which is not what the browser
    preview or an ASS centisecond boundary does; the two implementations are
    compared in tests/test_caption_parity.py, so both round halves up.
    """
    return int(x + 0.5)


def _fmt_ass_timestamp(total_sec: float) -> str:
    """Format seconds as an ASS timestamp: H:MM:SS.cc (centiseconds)."""
    cs_total = max(0, _round_half_up(max(0.0, total_sec) * 100))
    h, rem = divmod(cs_total, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def parse_srt_python(srt_path: str) -> list[dict]:
    """Parse an .srt file with the original Python regex implementation.

    Kept so the Blood port can be compared against the previous behaviour.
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


def blood_srt_bin() -> str:
    """Locate the Blood SRT parser binary.

    Search order: SCENESTER_BLOOD_SRT, the image path, the checkout build, then
    PATH. A missing binary is an error: subtitle reads should not silently fall
    back to the Python parser.
    """
    configured = os.environ.get("SCENESTER_BLOOD_SRT") or os.environ.get("CLIPARR_BLOOD_SRT")
    if configured:
        return configured
    candidates = [
        Path("/app/blood_srt"),
        Path(__file__).resolve().parent.parent / "experiments" / "blood-srt" / "blood_srt",
    ]
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    found = shutil.which("blood_srt")
    if found:
        return found
    raise RuntimeError(
        "blood_srt binary not found. Build it with experiments/blood-srt/build.sh "
        "or set SCENESTER_BLOOD_SRT."
    )


def parse_srt(srt_path: str) -> list[dict]:
    """Parse an .srt file into a list of {start, end, text} dicts.

    start/end are in seconds. Blank lines and HTML tags are stripped.
    The Blood binary does the parse; a missing file still returns [].
    """
    binary = blood_srt_bin()
    proc = subprocess.run(
        [binary, srt_path],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"blood_srt failed on {srt_path}: exit {proc.returncode}: {proc.stderr.strip()}"
        )
    raw = json.loads(proc.stdout)
    entries: list[dict] = []
    for item in raw:
        entries.append({
            "start": float(item["start"]),
            "end": float(item["end"]),
            "text": str(item["text"]),
        })
    return entries


# ── Chunking for the burned-in look ───────────────────────────────────────

# Caption chunks must never overlap. libass stacks simultaneous events, so two
# chunks sharing a moment render as one line ABOVE the other instead of one
# after the other — the "second subtitle appears on top" bug. Fast SRT lines,
# short entries and two-speaker dialogue (genuinely overlapping source entries)
# all produced overlaps here.
CAPTION_CHUNK_GAP = 0.02      # air between chunks that had to be pushed
# ASS override blocks are introduced by a backslash. Built from chr(92) because
# a backslash typed into an editor or patch payload can arrive doubled, and a
# doubled tag renders as literal text in libass with nothing failing.
# \kf (not \k): the highlight sweeps across the word instead of snapping on at
# its start, which is the karaoke look people recognise.
_ASS_KARAOKE = chr(92) + "kf"
CAPTION_MIN_DISPLAY = 0.40    # shortest chunk worth reading
CAPTION_MIN_VISIBLE = 0.12    # last resort so no chunk is zero-length


def chunk_entries(srt_entries: list[dict], words_per_chunk: int = 3) -> list[dict]:
    """Split entries into word-group chunks: ``{start, end, words}``.

    Each subtitle entry is split into groups of about `words_per_chunk` words,
    with the entry's own airtime divided between the groups in proportion to
    their word count, so the on-screen line advances with the speech. Groups are
    re-balanced within the entry when the naive split would flash each one for
    less than CAPTION_MIN_DISPLAY: a short line shows two or three words with
    room to read them, rather than four chunks nobody can see.

    ``words`` is the group's words upper-cased (the burn uppercases for
    impact). This is the function the browser preview mirrors in
    ``frontend/static/js/captions.js`` — the two are compared by
    ``tests/test_caption_parity.py``, so change both together.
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
                "words": [w.upper() for w in group],
            })

    _sequence_caption_chunks(chunks)
    return chunks


def chunk_srt_for_social(srt_entries: list[dict], words_per_chunk: int = 3) -> str:
    """The chunked cues as SRT text (retained for tests and external readers)."""
    return _srt_text(chunk_entries(srt_entries, words_per_chunk))


def _srt_text(chunks: list[dict]) -> str:
    lines: list[str] = []
    for idx, c in enumerate(chunks, 1):
        lines.append(str(idx))
        lines.append(
            f"{_fmt_srt_timestamp(c['start'])} --> {_fmt_srt_timestamp(c['end'])}"
        )
        lines.append(" ".join(c["words"]))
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


def karaoke_durations(words: list[str], duration: float) -> list[int]:
    """Centisecond ``\\k`` durations for one chunk's words.

    Proportional to word length (a longer word holds its highlight longer),
    rounded on cumulative boundaries so the parts sum to the chunk's own
    centisecond length exactly. The browser preview mirrors this function.
    """
    total_cs = max(0, _round_half_up(duration * 100))
    weights = [max(1, len(w)) for w in words]
    total_w = sum(weights) or 1
    out: list[int] = []
    done = 0
    running = 0
    for i, w in enumerate(weights):
        running += w
        end = (total_cs if i == len(weights) - 1
               else _round_half_up(total_cs * running / total_w))
        out.append(max(0, end - done))
        done = end
    return out


# ── The caption look ──────────────────────────────────────────────────────

# Presets, not free numbers. Values are in the ASS script's PlayRes (384x288),
# which libass scales to the real frame, so "large" is large on a 1080p clip
# and on a 1080x1920 vertical one alike. 28 and MarginV 60 are the shipped
# defaults so an unedited export looks as it always did.
CAPTION_STYLES = ("outline", "box", "tiktok", "karaoke")
CAPTION_COLOURS = ("white", "yellow")
CAPTION_HIGHLIGHTS = ("yellow", "green", "pink", "blue")

_CAPTION_FONT_SIZES = {"small": 20, "medium": 28, "large": 38}
# v4+ numpad alignment (2 bottom, 8 top, 5 middle) — valid only in a style
# line, never through ffmpeg's force_style (see the module docstring).
_CAPTION_POSITIONS = {
    "top": ("8", 40),        # top-centre
    "middle": ("5", 0),      # dead centre (MarginV is ignored for 5)
    "lower": ("2", 110),     # lower-third, raised above the default
    "bottom": ("2", 60),     # bottom-centre (default)
}

# ASS colours are &HAABBGGRR: alpha first, then blue, green, red.
_CAPTION_COLOURS = {
    "white": "&H00FFFFFF",
    "yellow": "&H0000FFFF",   # #FFFF00
}
_CAPTION_HIGHLIGHTS = {
    "yellow": "&H0000FFFF",   # #FFFF00
    "green": "&H0000FF00",    # #00FF00
    "pink": "&H00C34FFF",     # #FF4FC3
    "blue": "&H00FFC24F",     # #4FC2FF
}

# Event-level motion presets: ASS \t transforms timed in ms from the event's
# own start. One leading override block per caption; the browser preview
# interpolates the same curve from the playhead offset so what you see while
# trimming is what burns. "pop" starts at 74%, overshoots to 116% in HEIGHT at
# 130ms and settles by 320ms (width goes 100% -> 100%: horizontal growth made
# libass re-wrap long lines, see _POP_OVERSHOOT); "fade" fades in over 280ms and
# out over 180ms. (The first pass was 88->106->100 over 190ms and 120ms:
# measured present in frames, but invisible at phone size and missed by the 4Hz
# preview tick.)
CAPTION_MOTIONS = ("none", "pop", "fade", "reveal", "rise", "glow")


def _tags(*names: str) -> str:
    """Join ASS override tag names, each with its leading backslash.

    Built from chr(92): a backslash typed through an editor or patch payload
    can arrive doubled, and a doubled tag renders as literal text in libass
    while nothing fails.
    """
    return "".join(chr(92) + n for n in names)


# Easing: libass's \t takes an exponent, and the interpolation it applies is
# u**accel for u in 0..1 (measured: accel 0.5 reaches 0.37 of the way on frame
# one and 0.84 by frame two of seven; accel 2.0 stays at 0.06 on frame one and
# arrives late). Below 1 is therefore ease-out: moves at once, arrives gently.
# Every preset's ramp carries one, so the motion has a shape instead of a
# constant speed.
_EASE_POP_IN = 0.55       # 74 -> overshoot: fast, decelerating into the peak
_EASE_POP_SETTLE = 0.72   # overshoot -> 100: still quick, lands softly
_EASE_FADE_IN = 0.65
_EASE_FADE_OUT = 1.6      # leaves slowly then accelerates away
_EASE_RISE = 0.6
_POP_OVERSHOOT_WIDE = _tags("fscx116", "fscy116")
_POP_OVERSHOOT_TALL = _tags("fscx100", "fscy116")
_POP_SETTLE = _tags("fscx100", "fscy100")


def _pop_tags(overshoot: str) -> str:
    return _tags("fscx74", "fscy74",
                 f"t(0,130,{_EASE_POP_IN}," + overshoot + ")",
                 f"t(130,320,{_EASE_POP_SETTLE}," + _POP_SETTLE + ")")


_POP_WIDE = _pop_tags(_POP_OVERSHOOT_WIDE)
_POP_TALL = _pop_tags(_POP_OVERSHOOT_TALL)
# The pop grows sideways ONLY when the line has room. 116% of a long line
# crosses libass's wrap width (PlayResX 384 less MarginL/MarginR 20+20 = 344
# script px) and libass re-lays the event out: measured on a 3-word line at the
# large size, the peak frame came out as two lines (box 1073x255) and the next
# frame was back on one (1697x99). Height cannot re-wrap, so long lines keep the
# vertical-only overshoot. "Units" are a cheap per-character width model
# calibrated on DejaVu Sans Bold: wide letters (W M w m @) 1.4, narrow ones
# (i l I . , ' ! : ; | `) and a space 0.5, the rest 1.0. Measured cost per unit
# at the WORST text tried (a line of W's): 9.5 / 13.3 / 18.1 script px at small
# / medium / large. 344/1.16 = 296 px of room, so 30 / 21 / 15 units fit with a
# unit to spare; real dialogue sits well under (3 words is usually 12-17).
_POP_WIDE_MAX_UNITS = {"small": 30, "medium": 21, "large": 15}
_POP_WIDE_CHARS = "WMwm@"
_POP_NARROW_CHARS = "ilI.,'!:;|` "


def _pop_width_units(text: str) -> float:
    total = 0.0
    for ch in text:
        if ch in _POP_WIDE_CHARS:
            total += 1.4
        elif ch in _POP_NARROW_CHARS:
            total += 0.5
        else:
            total += 1.0
    return total


# A chunk that starts where the previous one ended (a gap under
# _POP_CONTINUATION_GAP) is not a new line arriving, so it settles instead of
# popping: without this the caption snapped 100% -> 74% at every boundary
# (median chunk 0.79 s on the 100 Yen Love clip), which reads as the text
# breathing rather than lines popping in.
_POP_CONTINUE = _tags("fscx92", "fscy92", f"t(0,140,{_EASE_POP_SETTLE}," + _POP_SETTLE + ")")
_POP_CONTINUATION_GAP = 0.12
# Fade is per event now (\\t on alpha rather than \\fad) so both halves can be
# eased; \\fad could not be.
_FADE_IN_MS = 280
_FADE_OUT_MS = 180
# "reveal" is per WORD, not per line: the whole chunk is laid out once (so
# libass has nothing to re-wrap) and each word after the first is drawn
# transparent, turning opaque at its own time. The times are the karaoke split
# (proportional to word length, summing to the chunk), so the last word lands
# where the sweep would have reached it. A 100 ms per-word fade is 2.4 frames at
# 24 fps: a word reads as appearing without a slide.
_REVEAL_FADE_MS = 100
# The reveal runs in the first _REVEAL_SPAN of a chunk, not across all of it:
# the karaoke split is proportional to word length, so a one-letter last word
# ("A", "IS") would otherwise start about 30 ms before the cue ends and flash
# for a frame. Compressing the sequence leaves every chunk at least the last
# third with the whole line readable.
_REVEAL_SPAN = 0.65
# "rise" moves the whole line up from below its resting spot. \move is absolute,
# so the anchor is computed from the style's own alignment and MarginV.
_RISE_PX = 4              # script px, about 14 px on a 1024-high frame
_RISE_MS = 180
# "reveal" words land in the accent colour and cool to the text colour: a
# 260ms ramp starting 40ms after the word appears, so the flash lands WITH the
# word rather than after it. Karaoke has its own colour logic and keeps it.
_FLASH_DELAY_MS = 40
_FLASH_MS = 300
_EASE_FLASH = 0.7
# "glow" is a second event on layer 0: the same text with a thick border in the
# accent colour, blurred, fading out, while the caption eases in on layer 1.
# Same text as the caption, so the halo sits exactly behind it.
_GLOW_BORD = 8
_GLOW_BLUR = 7
_GLOW_ALPHA = "&H60&"     # the halo at its brightest (~62% opaque)
_GLOW_MS = 340
_GLOW_EASE = 0.6
_GLOW_TEXT_IN_MS = 180
_MOTION_TAGS = {
    "none": "",
    "pop": "",        # built per event in _ass_events (wide or tall, by length)
    "fade": "",       # built per event in _ass_events (both halves eased)
    "reveal": "",     # built per word in _ass_events
    "rise": "",       # built per event in _ass_events (needs the position)
    "glow": "",       # two events per chunk in _ass_events (halo + text)
}


def _flash_tags(start_ms: int, look: dict) -> str:
    """Land a word in the accent colour, then cool it to the text colour."""
    return (_tags(f"1c{look['accent']}&")
            + _tags(f"t({start_ms + _FLASH_DELAY_MS},{start_ms + _FLASH_MS},"
                    f"{_EASE_FLASH}," + _tags(f"1c{look['primary']}&") + ")"))


def _glow_lead(look: dict) -> str:
    """The halo: accent-coloured thick border, blurred, fading out."""
    return (_tags(f"3c{look['accent']}&", f"bord{_GLOW_BORD}",
                  f"blur{_GLOW_BLUR}", f"alpha{_GLOW_ALPHA}")
            + _tags(f"t(0,{_GLOW_MS},{_GLOW_EASE}," + _tags("alpha&HFF&") + ")"))


def _glow_text_lead() -> str:
    """The caption itself eases in over the halo."""
    return (_tags("alpha&HFF&")
            + _tags(f"t(0,{_GLOW_TEXT_IN_MS},{_GLOW_EASE}," + _tags("alpha&H00&") + ")"))


def caption_motion_key(caption_motion: str) -> str:
    """The known motion a request names, falling back to no motion."""
    return caption_motion if caption_motion in _MOTION_TAGS else "none"


# What makes each look distinct. The typeface is the one that exists in the
# image (`python:3.12-slim` + DejaVu only), and Bold is a real style field:
# naming a face "Arial Bold" without it resolved to DejaVu's Book weight.
# BorderStyle=3 is a filled panel where Outline is the padding and the panel
# colour comes from OutlineColour (not BackColour).
_STYLE_TAILS = {
    "outline": {"border_style": 1, "outline": 3, "shadow": 1,
                "outline_colour": "&H00000000", "back_colour": "&H00000000"},
    "box":     {"border_style": 3, "outline": 6, "shadow": 0,
                "outline_colour": "&H8F000000", "back_colour": "&H8F000000"},
    "tiktok":  {"border_style": 1, "outline": 5, "shadow": 2,
                "outline_colour": "&H00000000", "back_colour": "&H80000000"},
    "karaoke": {"border_style": 1, "outline": 4, "shadow": 1,
                "outline_colour": "&H00000000", "back_colour": "&H00000000"},
}


def caption_style_key(caption_style: str) -> str:
    """The known style a request names, falling back to the default look."""
    return caption_style if caption_style in _STYLE_TAILS else "outline"


def caption_look(caption_color: str, caption_size: str,
                 caption_position: str, caption_style: str,
                 caption_highlight: str = "yellow") -> dict[str, str]:
    """The ASS style fields for one caption look.

    Presets rather than free numbers: the owner clips from a phone with limited
    fine motor control, so nothing here is a slider. `karaoke` swaps the
    colours: the unsung text is SecondaryColour and a spoken word flips to
    PrimaryColour (measured with libass: a ``\\k`` word is Primary for its own
    window, including the first frame of that window).
    """
    style = caption_style_key(caption_style)
    tail = _STYLE_TAILS[style]
    primary = _CAPTION_COLOURS.get(caption_color, _CAPTION_COLOURS["white"])
    secondary = primary
    highlight = _CAPTION_HIGHLIGHTS.get(caption_highlight,
                                         _CAPTION_HIGHLIGHTS["yellow"])
    if highlight == primary:
        # A highlight the same colour as the text is no highlight at all. The
        # reveal flash and the glow use the same resolved accent.
        highlight = _CAPTION_COLOURS["white"]
    if style == "karaoke":
        primary, secondary = highlight, primary
    alignment, margin_v = _CAPTION_POSITIONS.get(caption_position,
                                                 _CAPTION_POSITIONS["bottom"])
    return {
        "font_name": "DejaVu Sans",
        "font_size": str(_CAPTION_FONT_SIZES.get(caption_size, 28)),
        "primary": primary,
        "secondary": secondary,
        "accent": highlight,
        "outline_colour": tail["outline_colour"],
        "back_colour": tail["back_colour"],
        "bold": "-1",
        "border_style": str(tail["border_style"]),
        "outline": str(tail["outline"]),
        "shadow": str(tail["shadow"]),
        "alignment": alignment,
        "margin_l": "20",
        "margin_r": "20",
        "margin_v": str(margin_v),
    }


_ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 384
PlayResY: 288
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},{primary},{secondary},{outline_colour},{back_colour},{bold},0,0,0,100,100,0,0,{border_style},{outline},{shadow},{alignment},{margin_l},{margin_r},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _reveal_start_times(words: list[str], duration: float) -> list[int]:
    """Milliseconds at which each word of a chunk starts.

    The karaoke split (proportional to word length) compressed into the first
    ``_REVEAL_SPAN`` of the chunk, so the last word always has the rest of the
    cue on screen after it. Word 0 starts at 0.
    """
    ks = karaoke_durations(words, duration)
    out: list[int] = []
    acc = 0
    for k in ks:
        out.append(int(acc * 10 * _REVEAL_SPAN + 0.5))
        acc += k
    return out


def _reveal_tags(start_ms: int) -> str:
    """Hide a word, then fade it in over _REVEAL_FADE_MS starting at start_ms."""
    return _tags("alpha&HFF&",
                 f"t({start_ms},{start_ms + _REVEAL_FADE_MS}," + _tags("alpha&H00&") + ")")


def _rise_anchor(look: dict) -> tuple[int, int]:
    """The style's own anchor in script px, so \\move lands where auto-layout sat.

    PlayRes is 384x288 and MarginL == MarginR == 20, so the horizontal centre is
    192; the vertical anchor follows the style's alignment (2 bottom, 5 middle,
    8 top) and MarginV.
    """
    play_res_y = 288
    x = 384 // 2
    align = look.get("alignment", "2")
    margin_v = int(look.get("margin_v", "60"))
    if align == "8":
        y = margin_v
    elif align == "5":
        y = play_res_y // 2
    else:
        y = play_res_y - margin_v
    return x, y


def _fade_tags(duration: float) -> str:
    """Fade in over _FADE_IN_MS and out over the last _FADE_OUT_MS of the cue.

    Built per event (\\t on \\alpha) rather than \\fad so each half can carry an
    exponent: in fast-then-gentle, out slow-then-quick. The out half is why the
    duration is needed.
    """
    ms = int(round(duration * 1000))
    out_start = max(0, ms - _FADE_OUT_MS)
    return _tags("alpha&HFF&",
                 f"t(0,{_FADE_IN_MS},{_EASE_FADE_IN}," + _tags("alpha&H00&") + ")",
                 f"t({out_start},{ms},{_EASE_FADE_OUT}," + _tags("alpha&HFF&") + ")")


def _pop_lead(chunk: dict, size_key: str) -> str:
    """Wide pop when the line has room to grow sideways, tall-only otherwise."""
    budget = _POP_WIDE_MAX_UNITS.get(size_key, _POP_WIDE_MAX_UNITS["medium"])
    if _pop_width_units(" ".join(chunk["words"])) <= budget:
        return _POP_WIDE
    return _POP_TALL


def _ass_events(chunks: list[dict], karaoke: bool,
                motion: str = "none", look: dict | None = None,
                size_key: str = "medium") -> list[str]:
    """One Dialogue line per chunk.

    ``motion`` animates the caption: pop (\\t scale overshoot), fade (alpha in
    and out), reveal (per-word \\alpha with \\t) or rise (\\move up from below).
    karaoke adds per-word \\kf sweep tags. All of it is timed from the event's
    own start, which is why the preview measures its animations from the chunk
    start as well.

    A pop on a chunk that starts where the last one ended (a gap under
    ``_POP_CONTINUATION_GAP``) is the soft settle instead of the full pop, so a
    run of lines does not snap back to 74% at every boundary. The browser
    preview applies the same rule from the chunk list it is showing.

    ``look`` is the style dict caption_look() builds; rise needs it for the
    anchor, nothing else does. ``size_key`` is the caption_size name; it picks
    the pop's character budget.
    """
    key = caption_motion_key(motion)
    prefix = _MOTION_TAGS.get(key, "")
    prev_end: float | None = None
    lines: list[str] = []
    for c in chunks:
        lead_tags = prefix
        duration = c["end"] - c["start"]
        if key == "pop":
            cont = (prev_end is not None
                    and c["start"] - prev_end < _POP_CONTINUATION_GAP)
            lead_tags = _POP_CONTINUE if cont else _pop_lead(c, size_key)
        if key == "fade":
            lead_tags = _fade_tags(duration)
        if key == "rise" and look is not None:
            x, y = _rise_anchor(look)
            lead_tags = _tags(f"move({x},{y + _RISE_PX},{x},{y},0,{_RISE_MS})")
        if key == "glow":
            lead_tags = _glow_text_lead()
        lead = ("{" + lead_tags + "}") if lead_tags else ""
        plain_body = " ".join(c["words"])
        if key == "reveal":
            starts = _reveal_start_times(c["words"], duration)
            ks = karaoke_durations(c["words"], duration) if karaoke else None
            runs: list[str] = []
            for i, w in enumerate(c["words"]):
                tags = "" if i == 0 else _reveal_tags(starts[i])
                if not karaoke and look is not None:
                    # the word lands in the accent colour and cools to the text
                    tags += _flash_tags(starts[i], look)
                if karaoke:
                    tags = f"{_ASS_KARAOKE}{ks[i]}" + tags
                runs.append(("{" + tags + "}" if tags else "") + w)
            body = " ".join(runs)
        elif karaoke:
            ks = karaoke_durations(c["words"], duration)
            body = " ".join(f"{{{_ASS_KARAOKE}{k}}}{w}" for k, w in zip(ks, c["words"], strict=True))
        else:
            body = plain_body
        if key == "glow" and look is not None:
            # The halo. Plain words (no karaoke sweep: the halo is the whole line
            # in the accent colour), on layer 0 so the caption covers it.
            lines.append(
                f"Dialogue: 0,{_fmt_ass_timestamp(c['start'])},"
                f"{_fmt_ass_timestamp(c['end'])},Default,,0,0,0,,"
                f"{{{_glow_lead(look)}}}{plain_body}"
            )
        lines.append(
            f"Dialogue: {1 if key == 'glow' else 0},{_fmt_ass_timestamp(c['start'])},"
            f"{_fmt_ass_timestamp(c['end'])},Default,,0,0,0,,{lead}{body}"
        )
        prev_end = c["end"]
    return lines


def clip_entries(entries: list[dict], start_sec: float,
                 duration: float) -> list[dict]:
    """The cues overlapping the clip, clipped to it and offset to clip time.

    A cue under 0.1s after clipping is dropped: it is not worth a frame and it
    cannot be read. The browser preview mirrors this as clipCaptionEntries().
    """
    clip_start = start_sec
    clip_end = start_sec + duration
    out: list[dict] = []
    for e in entries:
        if e["end"] <= clip_start or e["start"] >= clip_end:
            continue
        s = max(e["start"], clip_start) - clip_start
        e_end = min(e["end"], clip_end) - clip_start
        if e_end - s >= 0.1:
            out.append({"start": s, "end": e_end, "text": e["text"]})
    return out


def caption_burn(entries: list[dict], start_sec: float, duration: float,
                 words_per_chunk: int, caption_color: str,
                 caption_position: str, caption_size: str,
                 caption_style: str,
                 caption_highlight: str = "yellow",
                 caption_motion: str = "none") -> str | None:
    """The complete .ass document for the cues that overlap this clip, or None.

    Returns text rather than writing a file so the caller keeps ownership of
    CLIPS_DIR and the temp name — which is also what makes the cue clipping
    testable without an encode.
    """
    relevant = clip_entries(entries, start_sec, duration)
    chunks = chunk_entries(relevant, words_per_chunk)
    if not chunks:
        return None
    look = caption_look(caption_color, caption_size, caption_position,
                        caption_style, caption_highlight)
    events = "\n".join(_ass_events(
        chunks, karaoke=caption_style_key(caption_style) == "karaoke",
        motion=caption_motion, look=look, size_key=caption_size,
    ))
    return _ASS_HEADER.format(**look) + events + "\n"
