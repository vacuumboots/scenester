# Caption motion: how it is set up, and what it actually renders

Written 2026-12-26 against v2.11.1. Everything in "what it renders" is measured
in the running container (libass in the pinned ffmpeg 7.1.5, 23.976 fps source,
41.71 ms per frame); the rest is the code as it stands, with file and line
references.

Motion is **three presets on a per-caption-block scale or opacity animation**.
It is not word-by-word animation, there is no entrance library, and it adds no
dependency: it is an ASS override tag on each generated `Dialogue:` line, and
the browser preview interpolates the same curve so the sheet and the burn agree.

## 1. Where it lives

| Layer | What it does | Where |
|---|---|---|
| UI | `Motion` row in the Clip options sheet (⋯), five segmented buttons: None / Pop / Fade / Type / Rise (Type is the preset the code calls `reveal`). Only rendered when captions are on and the film has a sidecar `.srt` | `frontend/index.html:496-502`, `onclick="setCaptionMotion('pop')"` etc. |
| Frontend state | `captionMotion` ("none" by default, restored from the remembered export options), validated against `CAP_MOTIONS = ["none","pop","fade","reveal","rise"]` | `frontend/static/js/export.js:24,32,119-121,207` |
| Request | `caption_motion` in the `POST /api/clip` body | `export.js:668`, `routes_clips.py:54` (Literal enum) |
| Filename | `-pop` / `-fade` suffix, omitted for `none`; part of the clip cache key | `naming.py:52,86-87` |
| Burn | One leading override block per `Dialogue:` event, timed in ms from that event's own start | `captions.py:280-301` (`_MOTION_TAGS`), `captions.py:398-399` (`_ass_events`) |
| Preview overlay | Same curve interpolated from the playhead: `tRel = currentTime - rangeStart - chunk.start` | `export.js:355-389` (`CAP_MOTION_MOVES`, `captionMotionAt`, `applyMotion`), applied at `export.js:502` |
| Sample stage | Loops the entrance (curve duration + 0.9 s hold) so it is visible while the sheet is open | `export.js:513-542` |
| Tests | ASS tag strings, pop 74/116/100 at 0/130/320 ms, fade 280 ms, parity with the JS curve, Playwright DOM/curve specs | `tests/test_clip_filters.py`, `tests/test_caption_parity.py`, `tests/frontend/specs/captions.spec.js` |

The motion is applied **per chunk** — a chunk is up to `words_per_chunk` words
(1-4 in the UI, 3 default) that share one `Dialogue:` line. Every new chunk
starts its own animation.

## 2. The motion presets, exactly

`captions.py`, with `\\` written as `chr(92)` in the source. Current strings
(v2.13.0); the v2.11.1 strings and their measurements are in section 3, kept as
the before picture, and v2.11.2/v2.12.0 are in sections 6 and 7.

```
pop    (line has room, see below):
         {\fscx74\fscy74\t(0,130,0.55,\fscx116\fscy116)\t(130,320,0.72,\fscx100\fscy100)}
pop    (long line):
         {\fscx74\fscy74\t(0,130,0.55,\fscx100\fscy116)\t(130,320,0.72,\fscx100\fscy100)}
pop, on a chunk that starts where the last one ended (< 0.12s):
         {\fscx92\fscy92\t(0,140,0.72,\fscx100\fscy100)}
fade   : {\alpha&HFF&\t(0,280,0.65,\alpha&H00&)\t(D-180,D,1.6,\alpha&HFF&)}
         (D = the cue's length in ms; built per event, not \fad)
reveal : per word, word 0 on at once, later words
         {\alpha&HFF&\t(T,T+100,\alpha&H00&)} - T from the karaoke split
         scaled into the first 0.65 of the chunk; and every word (karaoke
         excluded) lands in the accent colour and cools:
         {\1c<accent>&\t(T+40,T+300,0.7,\1c<text>&)}
rise   : {\move(192,y+4,192,y,0,180)} - y = 288 - MarginV (2 bottom/lower),
         MarginV (8 top), 144 (5 middle)
glow   : two events per chunk. layer 0 (the halo):
         {\3c<accent>&\bord8\blur7\alpha&H60&\t(0,340,0.6,\alpha&HFF&)}WORDS
         layer 1 (the caption): {\alpha&HFF&\t(0,180,0.6,\alpha&H00&)}WORDS
```

The third argument of `\t` is libass's exponent: the interpolation is
`u ** accel`, so below 1 is ease-out (measured: 0.55 reaches 0.37 of the way on
its first frame). Every ramp carries one.

**The overshoot grows sideways only when the line has room.** 116% of a line
that fills the row makes libass re-wrap it to two lines (section 3, large
size), so the pop is two strings: both axes for a line inside the budget, height
only for a longer one. The budget is per size, in "width units" (wide letters
`W M w m @` 1.4, narrow letters `i l I . , ' ! : ; | \`` and a space 0.5, the
rest 1.0): 30 / 21 / 15 units at small / medium / large, calibrated on the worst
text measured (a line of W's: 9.5 / 13.3 / 18.1 script px per unit; the wrap
width is 344 script px, so 296 remain at 116%). `_POP_WIDE_MAX_UNITS` in
captions.py, mirrored as `POP_WIDE_MAX_UNITS` in export.js.

| Preset | Curve | Duration | What moves |
|---|---|---|---|
| pop, short line | x and y 0.74 -> 1.16 at 130 ms -> 1.00 at 320 ms, eased 0.55 / 0.72 | 320 ms | the caption line |
| pop, long line | x 0.74 -> 1.00, y 0.74 -> 1.16 -> 1.00, same easing | 320 ms | the caption line, height overshoot only |
| pop, continuation | x and y 0.92 -> 1.00, eased 0.72 | 140 ms | the caption line |
| fade | opacity 0 -> 1 eased 0.65, and 1 -> 0 over the last 180 ms eased 1.6 | 280 ms in, 180 ms out | the whole line |
| reveal (UI: "Type") | word 0 at once; each later word 0 -> 100% opacity from its start | 100 ms per word, all starts inside the first 65% of the chunk | per-word opacity only (no scale, no layout change) |
| rise | y +4 script px -> 0, and nothing else | 180 ms | the whole line, via `\move` at the style's own anchor |
| reveal flash | each word's colour accent -> text colour, starting 40 ms after the word appears | 260 ms per word | per-word colour only (no scale, no layout change) |
| glow | layer 0: accent border 8 px, blurred 7 px, alpha 0x60 -> 0; layer 1: the caption alpha 0 -> 1 eased 0.6 | 340 ms halo, 180 ms text | a halo behind the line; nothing moves |

There is no position or rotation motion. The colour motion is the reveal
flash and the glow halo; karaoke keeps its own `\kf` sweep.

The browser preview holds the same numbers in `CAP_MOTION_MOVES`
(`export.js`): `pop` `ms: [0,130,320]`, `sx: [0.74,1.0,1.0]`,
`sy: [0.74,1.16,1.0]`; `popCont` `ms: [0,140]`, `sx/sy: [0.92,1.0]`; `fade`
`ms: [0,280]`, `opacity: [0,1]`, `out: 180`. `captionMotionAt(tRel, motion,
dur, soft)` interpolates, `applyMotion` writes `transform: scale(sx, sy)` and
`opacity` onto the text layer, and `previewChunkAt` returns the previous
chunk's end so the preview applies the same continuation rule as the burn.

## 3. What it renders -- measured at v2.11.1 (the before picture)

Sections 3 and 4 are the measurements that motivated v2.11.2. They are what the
presets drew before, and what fixed them is section 6.

Measured by generating the ASS with `captions.caption_burn` and burning one
caption onto a black 1920x1024 source at 23.976 fps, then reading the text
bounding box per frame. "box" is the white-pixel bounding box in pixels; the
settled box is the caption at rest.

### pop, medium size, 3-word line ("SAMPLE CAPTION TEXT", settled 1107x63)

| frame | time | box | scale vs settled |
|---|---|---|---|
| 0 | 0 ms | 819x47 | 0.74 |
| 1 | 41.7 ms | 965x55 | 0.87 |
| 2 | 83.4 ms | 1117x65 | 1.01 |
| 3 | 125.1 ms | 1267x73 | **1.14** (peak) |
| 4 | 166.8 ms | 1251x73 | 1.13 |
| 5 | 208.5 ms | 1211x69 | 1.09 |
| 6 | 250.2 ms | 1173x69 | 1.06 |
| 7 | 292.0 ms | 1135x65 | 1.03 |
| 8 | 333.7 ms | 1107x63 | 1.00 (at rest) |

Eight frames of movement out of a 0.32 s entrance; the 0.74 start is exactly one
frame.

### pop, large size, 3-word line — the line re-wraps at the peak

| frame | time | box | note |
|---|---|---|---|
| 0 | 0 ms | 1113x63 | 0.74 |
| 1 | 41.7 ms | 1311x75 | 0.87 |
| 2 | 83.4 ms | 1515x89 | 1.01 |
| 3 | 125.1 ms | **1073x255** | **wrapped to two lines** |
| 4 | 166.8 ms | 1697x99 | 1.13, back to one line |
| 8 | 333.7 ms | 1503x87 | 1.00 |

At the large preset, libass re-wraps the line to two lines for the peak frame and
back. It is the same text, the same event; the overshoot crosses the script's
usable width and libass re-lays it out. A 2-word line ("LIKE THAT.", settled
691x83) does not wrap, so this only bites lines that are already near the width
limit.

### fade, large size

Mean luminance of the caption band per frame (settled 3778): 0, 539, 1107, 1686,
2250, 2800, 3378, 3778 — linear, settled at 292 ms, 7 frames. There is no
fade-out frame: at the chunk's end the caption goes to black in one frame.

### Static baseline ("none")

Every frame is identical to the settled frame, 1503x87 — so everything above is
the motion and not libass rendering noise.

### Timing in context

From the *100 Yen Love* 4983.8-5041.8 range, the clip that prompted the
question: 41 chunks at 3 words per chunk (median 0.79 s on screen, min 0.32 s,
max 1.96 s, 8 of them under 0.6 s) or 31 chunks at 4 words (median 1.14 s).
The entrance is therefore 28-40% of a typical chunk's life, and a 0.32 s minimum
chunk ends before the animation settles.

## 4. Why it reads weak (measured, not taste)

1. **The start never shows.** At 24 fps the first frame is 0.74 for one frame and
   the second is already 0.87. The visible movement is 0.87 -> 1.14 -> 1.00 over
   four frames each way, not the designed 0.74 -> 1.16 -> 1.00.
2. **It restarts per chunk, from 74%.** Chunks are sequential and never overlap
   (a chunk pushed off an overlap gets a 0.02 s gap, `CAPTION_CHUNK_GAP`), so at
   every boundary the caption snaps from
   100% down to 74% and swells again. With a median 0.79 s chunk that is a
   bounce roughly every four-fifths of a second, which reads as the text
   breathing rather than a line popping in. Short chunks make it continuous.
3. **The overshoot re-wraps long lines at large size.** One frame of a two-line
   layout in the middle of a one-line caption is a visible flicker, and it is
   the frame where the movement should be most satisfying.
4. **Fade is half a motion.** 280 ms in, nothing out, so the start of each chunk
   is soft and the end is a hard cut; consecutive chunks read as the text
   appearing next to a caption that just vanished.
5. **It is a block, not words.** One transform for up to four words at once —
   the caption moves as a rectangle. Per-word animation exists only for the
   karaoke style's colour sweep (`\kf`, a different mechanism), and Pop/Fade
   leave it unchanged.

Nothing here is a bug in the sense of a broken tag: every tag renders, the
preview matches the burn, and the tests pin the numbers. It is a small entrance
design applied per chunk at 24 fps.

## 5. Levers if the look is to be redone

Roughly in order of visual change per unit of work. v2.11.2 took the middle
three of these (see section 6); the rest are still open.

- **Per-word entry** (the Tiktok-style look): emit one `Dialogue:` per word with
  its own `\t` entrance and no reflow, instead of scaling the line. This is a
  chunker change plus an event-per-word change in `_ass_events`, and the
  karaoke highlighter already proves per-word ASS events work here.
- **Settle, not bounce, between chunks**: start the next chunk at 100% when it
  abuts the previous one (only the first chunk of a run pops), which is a
  condition on the chunk sequencer.
- **No overshoot scale above the line's width budget** — cap the peak at the
  largest scale that still fits (`peak <= safe_width / line_width`, measured per
  event), or use a rise-from-below instead of a scale.
- **A real fade**: add the out half (`\fad(280,200)`) so the two ends match.
- **Fewer, longer entrances**: 130 ms to peak is three frames at 24 fps; if it is
  kept, a peak at ~200 ms and a settle at ~450 ms is where a scale change reads
  at phone size.
- The preview needs no change for any of these: it reads the same numbers from
  `CAP_MOTION_MOVES` and would follow the burn as long as both move together
  (`tests/test_caption_parity.py` is the guard).

## 6. v2.11.2: what changed, measured on the same probe

Same black 1920x1024 source, same 23.976 fps, one caption burned through
`captions.caption_burn`.

**Pop, 3-word line at large size** (the case that used to re-wrap), box width x
height per frame:

| frame | time | box | note |
|---|---|---|---|
| 0 | 0 ms | 1113x63 | 0.74 |
| 1 | 41.7 ms | 1235x75 | |
| 2 | 83.4 ms | 1363x89 | |
| 3 | 125.1 ms | 1489x99 | height peak (y 1.14), width still under 100% |
| 4 | 166.8 ms | 1503x99 | |
| 5..7 | 208..292 ms | 1503x97, 1503x91, 1503x89 | settling |
| 8 | 333.7 ms | 1503x87 | at rest, one line throughout |

No frame is a two-line box: the width never exceeds the resting width (1503),
so libass has nothing to re-wrap.

**Pop across two abutting chunks** (medium, 0.8 s each): the first chunk runs
819x47 -> 1107x73 (peak) -> 1107x63 settled; the second enters at 479x57
against its own 511x63 resting box (0.94 of rest, the 0.92 start) and is at
rest 125 ms later. The 100% -> 74% snap at the boundary is gone.

**Fade, 1.0 s chunk, mean luminance** (settled 3778): 0, 539, 1107, 1686, 2250,
2800, 3378, 3778 (in, 280 ms) ... 3778, 3497, 2636, 1732, 855, 0 (out, 180 ms).
Both ends ramp now.

Because the pixels changed, the filename token is `-pop2` / `-fade2`
(`naming.clip_variant`), so a pre-v2.11.2 render on disk cannot answer a
request that would now draw a different animation. `none` is untouched, and so
are chunking, karaoke, styles and positions.

## 7. v2.12.0: reveal and rise, measured

Two presets added: `reveal` (UI label "Type") and `rise`. Filename tokens
`-reveal` / `-rise` (new presets, no prior render to collide with). Neither
touches the existing presets or `none`.

**Reveal, 3-word line at large size, 1.5 s cue** - ink box per frame (the rest
position never moves: x0 212, y0 698 throughout, height 87 throughout):

| time | visible width | what is on screen |
|---|---|---|
| 0 ms | 509 | word 1 only ("SAMPLE") |
| 417 ms | 1127 | words 1-2 ("CAPTION" has faded in) |
| 792 ms | 1503 | all three; equals the `none` line exactly |

Word starts: 0 / 267 / 533 ms (the karaoke split 0 / 410 / 820 ms compressed
into the first 65% of the cue), each word fading in over 100 ms. The line is
laid out whole and only alpha changes, so libass never re-wraps: the box stays
one line and the other words do not shift. Same widths in the karaoke look
(377 -> 831 -> 1109 against a 1109 rest) and in the box look.

**Rise, 3-word line at large size, bottom** - ink box top edge:

| time | y0 |
|---|---|
| 0 ms | 712 |
| 41.7 ms | 708 |
| 83.4 ms | 706 |
| 125.1 ms | 702 |
| 166.8 ms | 698 |
| 208.5 ms | 698 (at rest) |

The resting box is identical to `none` (x0 212, y0 698, 1503x87) and the top
preset rests at y0 158, exactly where `none` sits at the top position: `\move`
lands on the style's own anchor, so the preset shifts nothing about where a
caption normally sits, and does not change wrapping.

## 8. v2.13.0: eased curves and the sideways pop, measured

Two changes to existing presets (filenames bumped: `-pop3`, `-fade3`):

**Easing.** libass's `\t(t1,t2,accel,...)` interpolates `u ** accel`. Measured
on a 0.74 -> 1.00 scale over 300 ms, as a fraction of the way:

| frame | accel 0.5 | accel 1.0 | accel 2.0 |
|---|---|---|---|
| 41.7 ms | 0.37 | 0.14 | 0.06 |
| 83.4 ms | 0.61 | 0.28 | 0.19 |
| 125.1 ms | 0.78 | 0.42 | 0.34 |
| 291.9 ms | 0.99 | 0.99 | 0.90 |

So accel below 1 is ease-out. Pop runs 0.55 into the peak and 0.72 off it; fade
0.65 in and 1.6 out; the pop continuation 0.72.

**Pop, short line, medium ("hello there"), ink box per frame** (rest 127.6x17.4):

| t | width | height |
|---|---|---|
| 0 ms | 94.4 | 12.9 |
| 41.7 ms | 122.8 | 16.9 |
| 83.4 ms | 136.4 | 18.6 |
| 125.1 ms | 146.8 (1.15x) | 20.8 |
| 208.5 ms | 137.2 | 18.6 |
| 333.7 ms | 127.6 | 17.4 |

One frame in (41.7 ms, u = 0.32) the scale is already 0.96 of rest (122.8 of
127.6) where a linear ramp would be at 0.87: that is the 0.55 exponent, and it
is what makes the pop read as a snap rather than a zoom.

**Budget edge**: a 15-character line of `M`s (21.0 width units, exactly the
medium budget) peaks at 290.0 script px wide and stays one line (height 19.7 at
the peak, the 17.4 rest scaled by 1.16, not a 2-line box).

**Long line, large, "village famous for"** (17 units, budget is 15): height-only,
as before: width 290.0 on every frame, height 17.4 -> 28.1 (x1.16) -> 24.2.
No re-wrap.

**Fade, 1.2 s cue**, luminance (settled 314): 0, 90, 143, 186, 223, 259, 292,
314 -> settled; the out half runs 314, 305, 255, 179, 87, 0 over the last five
frames. Both halves are the eased ramps above (0.65 in, 1.6 out).

## 9. v2.14.0: the reveal flash and Glow, measured

**Reveal flash, 3-word medium cue ("hello there world"), pixel classification
per frame** (white = all channels > 200, yellow = r,g > 140 and b < 140):

| t | white px | yellow px | what is on screen |
|---|---|---|---|
| 0 ms | 0 | 2386 | word 0, yellow, 60 script px wide |
| 125 ms | 0 | 2294 | word 0 still cooling (mid-tones fall outside both buckets) |
| 250 ms | 2078 | 42 | word 0 white |
| 334 ms | 2164 | 2340 | word 1 has landed yellow |
| 500 ms | 4370 | 89 | word 0 + word 1 white |
| 584 ms | 4497 | 2694 | word 2 landed yellow |
| 750 ms | 7146 | 109 | all three white, box 206 script px |

So each word lands yellow and is white ~250 ms later, and no word is ever
white while another is still flashing yellow by accident: the flash is 40 ms
after the word's own start, 260 ms long.

**Glow, medium ("LIKE THAT"), per frame:**

| t | white px | halo px | box |
|---|---|---|---|
| 0 ms | 0 | 10861 | 146.8 x 38.2 |
| 41.7 ms | 0 | 23688 | 146.4 x 37.7 |
| 125 ms | 4261 | 11782 | 145.6 x 36.6 |
| 208 ms | 4500 | 9267 | 144.8 x 35.4 |
| 292 ms | 4500 | 4866 | 140.8 x 29.8 |
| 333 ms | 4500 | 896 | 128.0 x 17.4 (the caption alone) |

The halo is one event on layer 0 and the caption one on layer 1 with the same
words, so the halo is centred on the caption (box 146.8 -> 128.0 as it decays)
and the text never re-wraps: at rest the box is exactly the `none` box.

**The Motion row is a 3-wide grid** for six presets: measured 81 px wide x 44
tall at 360 px viewport, 91 x 44 at 390, padding 25-29 px per label (in a single
row of six, 42 px buttons left "Reveal" 3 px a side and "Rise" 5 px).
