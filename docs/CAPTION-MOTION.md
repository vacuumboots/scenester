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
| UI | `Motion` row in the Clip options sheet (⋯), three segmented buttons: None / Pop / Fade. Only rendered when captions are on and the film has a sidecar `.srt` | `frontend/index.html:496-500`, `onclick="setCaptionMotion('pop')"` etc. |
| Frontend state | `captionMotion` ("none" by default, restored from the remembered export options), validated against `CAP_MOTIONS = ["none","pop","fade"]` | `frontend/static/js/export.js:24,32,119-121,207` |
| Request | `caption_motion` in the `POST /api/clip` body | `export.js:668`, `routes_clips.py:54` (Literal enum) |
| Filename | `-pop` / `-fade` suffix, omitted for `none`; part of the clip cache key | `naming.py:52,86-87` |
| Burn | One leading override block per `Dialogue:` event, timed in ms from that event's own start | `captions.py:280-301` (`_MOTION_TAGS`), `captions.py:398-399` (`_ass_events`) |
| Preview overlay | Same curve interpolated from the playhead: `tRel = currentTime - rangeStart - chunk.start` | `export.js:355-389` (`CAP_MOTION_MOVES`, `captionMotionAt`, `applyMotion`), applied at `export.js:502` |
| Sample stage | Loops the entrance (curve duration + 0.9 s hold) so it is visible while the sheet is open | `export.js:513-542` |
| Tests | ASS tag strings, pop 74/116/100 at 0/130/320 ms, fade 280 ms, parity with the JS curve, Playwright DOM/curve specs | `tests/test_clip_filters.py`, `tests/test_caption_parity.py`, `tests/frontend/specs/captions.spec.js` |

The motion is applied **per chunk** — a chunk is up to `words_per_chunk` words
(1-4 in the UI, 3 default) that share one `Dialogue:` line. Every new chunk
starts its own animation.

## 2. The two presets, exactly

`captions.py:293-301`, with `\` written as `chr(92)` in the source:

```
pop  : {\fscx74\fscy74\t(0,130,\fscx116\fscy116)\t(130,320,\fscx100\fscy100)}
fade : {\fad(280,0)}
```

| Preset | Curve | Duration | What moves |
|---|---|---|---|
| pop | scale 0.74 -> 1.16 at 130 ms -> 1.00 at 320 ms | 320 ms | x and y scale of the whole caption line |
| fade | opacity 0 -> 1 | 280 ms | whole line |

There is no fade-out (`\fad(280,0)` is in-only) and nothing moves the caption's
position, colour or rotation.

The browser preview holds the same numbers in `CAP_MOTION_MOVES`
(`export.js:359-363`): pop `ms: [0,130,320]`, `scale: [0.74,1.16,1.0]`; fade
`ms: [0,280]`, `opacity: [0,1]`, linearly interpolated by `motionPiecewise`.
`applyMotion` writes `transform: scale()` and `opacity` onto the text layer.

## 3. What it actually renders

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

Roughly in order of visual change per unit of work; none of them is implemented.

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
