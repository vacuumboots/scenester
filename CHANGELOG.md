# Scenester Changelog

## 2026-12-31 · Blood SRT parser

`captions.parse_srt` now shells out to a Blood 0.0.28 binary. Line selection,
quote search, beats, and caption burn all go through that path. The previous
Python regex parser is still in `captions.parse_srt_python` for comparison.

- The image builds the parser in a Clang stage and copies `/app/blood_srt`.
- CI installs Blood 0.0.28 and builds the binary before pytest.
- A source checkout needs `experiments/blood-srt/build.sh` before uvicorn or
  pytest.

## 2026-12-29 · v2.18.1: TV back navigation

The show view was a place with no history entry of its own, so the phone's
back button did nothing on a show's episode list, the Shows pill popped
nothing, and the wordmark left the show open. Back now walks the hierarchy it
looks like: editor -> the show -> all shows -> Movies.

- **Opening a show pushes `{view: "tv-show", showId}`**; a pop lands back on
  that show's view (restoring from history re-opens it without pushing a
  second entry). The Shows pill takes the same route as the back button, so
  no dead entry is left behind.
- **Back from the editor of an episode** returns to the same show's episodes,
  not all shows; a further back leaves the show; a further back leaves TV for
  Movies; another back still stays in the app.
- **The wordmark closes an open show** (replacing its history entry) instead
  of leaving it open behind a reset grid.
- `inAppBack` moves to the shared export list so the TV view can route a
  back tap through one history pop, the same as `goHome`.

468 backend tests, 60 Playwright runs (6 new in
`tests/frontend/specs/library-tv.spec.js`).


## 2026-12-29 · v2.18.0: TV mode, kept separate from the movies

The TV collection is in, and it never mingles with the films: Movies stays the
default view and a small **Movies | TV** switch on the library row is the only
way into TV.

- **A second listing, not a flag on the first.** `GET /api/tv` returns the TV
  tree from Plex's show sections: shows with nested seasons and episodes
  (`plex.get_tv_sections`). `/api/library` is still movies only, so the movie
  grid, its count and the subtitle-line quote index are untouched by the TV
  episodes. The TV body is cached and gzipped the same way as the movie body,
  and the shared serving path is now one `_serve_listing` helper.
- **TV mode is two levels.** The grid shows posters of shows (name, year,
  season and episode count). Tapping a show opens its own view: a 44px back
  pill to all shows, the show's name and facts, then season headings
  (Season N, Specials after the numbered seasons) over 16:9 episode cards
  showing the episode title and `SxxEyy · runtime`. Episodes are pulled from
  Plex's episode query (`type=4`) because a show entry has no playable file.
- **Separate search, separate recents.** In TV mode the search field matches
  show titles, or episode titles inside an open show; the Dialogue toggle is
  hidden because the quote index is built from the movie listing. TV keeps its
  own "Recently opened" list (`scenester.recent.tv`) so a TV clipping run
  cannot push the films out of the movie row.
- **The editor needed nothing new.** Episodes already carried the fields the
  clip path and naming expect (`show_title`, `season`, `episode`, and the show
  year via `parentYear` when the episode has none); the moment index, Lines tab
  and export work per episode as they do per film.
- **TV is fetched on demand**, the first time TV is selected, so a movie
  session pays nothing for it. The mode is not persisted: a cold start is
  Movies.
- `scripts/check_tokens.py` now understands `var(--token, fallback)` (it was
  failing on `--cap-sweep`, a runtime token with a fallback). The OpenAPI
  snapshot was regenerated deliberately for the new route, and `/api/library`'s
  docstring now says what it returns.

468 backend tests, 54 Playwright runs (10 new in
`tests/frontend/specs/library-tv.spec.js`).


## 2026-12-28 · v2.17.0: the synopsis moves to the editor

The Plex synopsis was 120 characters of clamped text on every library card
(v2.6.11): two lines of a paragraph nobody finishes on a poster grid, on top of
a payload that carried a cut of it for every film in a large library.

- **Cards are poster, title, runtime and year again.** `.card-syn` is gone, and
  `_get_section_items` no longer returns `summary` - `/api/library` drops the
  field (about 250 KB of raw JSON) and `_card_summary`/`SYNOPSIS_CHARS` go with
  it. `/api/library/{id}` (`get_metadata`) always carried the full paragraph and
  is where the editor reads it from.
- **The editor header has the full synopsis under the title/year/director line.**
  `#detail-summary` sits in a second row of the header grid, aligned under the
  title block, with its own copy button (`#detail-summary-copy`) on the same
  right edge as the credit-line copy. Two strings, two buttons: copying the
  synopsis never concatenates with `Title - Year (directed by Name)`, and
  copying the film line still hands over only that. Hidden when Plex has no
  summary for the film (Tampopo has none), so there is no empty row.
- `copyFilmLine` and `copySummary` share one `copyWithFeedback` helper; the
  button's own aria-label is restored after the "Copied" flash rather than
  assumed.

462 backend tests, 44 Playwright runs (2 new in
`tests/frontend/specs/editor-controls.spec.js`).


## 2026-12-28 · v2.16.0: a quieter, more editable editor

Four small passes over the editor controls (player, timeline, film strip, tabs
and footer untouched):

- **Fine tune is contextual.** The nudge row shows only the group for an edge
  that is actually pinned — one pinned edge is one row, both are two, and
  unsetting the last edge closes the row and resets the chevron. The chevron's
  accessible name says what it tunes ("Fine tune start", "start and end"). The
  dimmed inert group (`.is-off`) is gone.
- **The Start/End time fields edit like fields.** A tap selects the whole time
  (deferred past the tap's caret placement, and again after the focusing click
  on coarse pointers), so typing replaces the value instead of appending to it.
  Out-of-range or inverted input flags the field itself (`aria-invalid` + a red
  border for 1.2 s) as well as naming the reason in the status line. The field
  is 14 px and 44 px tall like every other control.
- **Frame previews can be hidden.** Clip options → Frame previews → Show/Hide
  (remembered in localStorage, default Show). Hide removes the two start/end
  thumbnails and skips the cold `/api/frame` request entirely; Show brings them
  back for the next pin.
- **Dead code out.** Removed the hidden `#range-summary` (HTML, render, CSS),
  the dead `#mob-time-start`/`#mob-time-end` refs, `mobSyncBrowse`, `selMode`,
  `updateTimeDisplay`, `setSliderStart`/`setSliderEnd`,
  `disarmLoopOnSelectionChange`, `focusCutTray`, the `bar-cut*` and
  `clip-gallery-note` lookups, and ~330 lines of unused editor CSS from
  removed layouts.

463 backend tests, 40 Playwright runs (6 new in
`tests/frontend/specs/editor-controls.spec.js`).


## 2026-12-28 · v2.15.0: clip quality — x264 CRF 19 with a ceiling at the source bitrate

The v2.11.0 size pass overshot: h264_vaapi ICQ 30 wrote **0.35x the source
bitrate** on Shoplifters (741 kbps against a 2149 kbps source) and the posted
clips looked degraded after the platform re-encoded them again.

Measured on a 30 s 1080p segment (SSIM All against the source; VMAF is not in
this ffmpeg build):

| encoder | kbps | vs source | SSIM | 30 s encode |
|---|---|---|---|---|
| h264_vaapi ICQ 30 (was) | 812 | 0.35x | 0.9797 | 4.3 s |
| h264_vaapi ICQ 22 | 2358 | 1.03x | 0.9901 | 4.4 s |
| libx264 veryfast CRF 19 | 2312 | 1.08x | 0.9923 | 20.6 s |
| libx264 fast CRF 21 | 2328 | 1.02x | 0.9931 | 45.6 s |

- **libx264 encodes every clip now** (`-preset veryfast -crf 19`): at equal size
  Haswell's VAAPI encoder is ~0.002 SSIM behind x264 and needs ~20% more bits
  for the same score. VAAPI stays for **decode** (13% less wall time).
- **A VBV ceiling keeps grainy films honest**: `-maxrate 1.8x` the source's own
  video bitrate (ffprobe, memoised), `-bufsize` 2x that. Clean film lands at
  1.08x the source (SSIM 0.9923), grainy black-and-white at 1.39x (0.9895);
  uncapped CRF 19 would have spent 1.66x on the latter.
- Cost: ~20 s per 30 s of 1080p on the 4-core host (0.67x realtime) instead of
  ~4 s. A 60 s clip is ~40 s; the 292 s Shoplifters clip ~3.3 min.
- `naming.ENCODE_TAG` is `q19` (the filename is the clip cache, so the old q30
  renders stay on disk and are never served for a new request); job tiers are
  labelled `hwdec` / `cpu`; `SCENESTER_DISABLE_VAAPI` now means CPU decode.
- Full ladders and method: `docs/audits/2026-12-28-clip-quality.md`.

463 backend tests, 34 Playwright runs.


## 2026-12-26 · v2.14.0: Type lands with a colour flash, and Glow

- **Type flashes each word.** A word arrives in the accent colour (the highlight
  swatch) and cools to the text colour over 260 ms, starting 40 ms after the
  word appears, alongside the existing per-word fade-in. Measured on a 3-word
  medium cue: word 0 is yellow from frame 0 and fully white by 250 ms; word 1
  appears yellow at 334 ms and is white by 500 ms; word 2 the same, one step
  later. Karaoke keeps its own colour logic and gets no flash. Filename token
  for Type moves to `-reveal2`.
- **Glow**, a sixth motion preset: the line arrives inside a soft halo. A second
  ASS event on layer 0 draws the same text with an 8 px accent-coloured border,
  blurred 7 px, fading out over 340 ms (`\3c`, `\bord8`, `\blur7`,
  `\alpha&H60&`, `\t(0,340,0.6,\alpha&HFF&)`), while the caption eases in over
  180 ms on layer 1. Same text, same layout: the halo sits exactly behind the
  caption and never re-wraps it. Measured: halo box 146.8 -> 128.0 script px wide
  as it decays, white text 0 px -> 4500 px by 208 ms, clean text from 333 ms.
- **The Motion row is now a 3-wide grid** (two rows of three) so six presets keep
  comfortable targets: 81 px wide at 360 px, 91 at 390, 44 px tall, 25-29 px of
  padding per button (a single row of six left 5 px a side).
- None, Pop, Fade and Rise are untouched. The preview mirrors the flash
  (per-word colour blend) and the halo (`drop-shadow`), and the sample stage
  loops both.

461 backend tests, 34 Playwright runs.


## 2026-12-26 · v2.13.0: eased motion, and the pop grows sideways again

Two changes to Pop and Fade, nothing else (None, Type and Rise are untouched;
filenames bump to `-pop3` / `-fade3` because the pixels changed):

- **Eased ramps.** libass's `\t` takes an exponent (the interpolation is
  `u ** accel`; measured: 0.5 reaches 0.37 of the way on its first frame).
  Pop runs 0.55 into the peak and 0.72 off it, the pop continuation 0.72, Fade
  0.65 in with a 1.6 exponent on the way out. The preview interpolates the same
  exponents. One frame into a medium pop the line is already at 0.96 of rest
  where a linear ramp was at 0.87.
- **Pop grows both ways when the line has room.** v2.11.2 made the overshoot
  height-only because `\fscx116` re-wrapped a long line; that only happens when
  the line nearly fills the row. The pop now picks a two-axis or height-only
  string from a per-size width budget (wide letters 1.4, narrow letters and
  spaces 0.5, the rest 1.0; 30 / 21 / 15 units at small / medium / large,
  calibrated on the worst text measured). A line at the budget edge peaks at
  290 script px and stays on one line; a line over it keeps the height-only
  overshoot.
- Fade is built per event (`\t` on `\alpha` rather than `\fad`) so both halves
  carry an exponent; the out ramp accelerates away instead of landing flat.

459 backend tests (two new parity checks: the reveal word starts against the
backend, and the easing/width constants against the JS table), 34 Playwright
runs.


## 2026-12-26 · v2.12.0: two more motions, Type and Rise

The Motion row in the Clip options sheet goes from three presets to five:

- **Type** (`reveal` in the API): the caption's words appear one at a time.
  The whole line is laid out once and only each word's opacity changes, so
  nothing re-wraps or shifts. Word 0 is there at once and each later word fades
  in over 100 ms from its own start, with the starts taken from the karaoke
  split compressed into the first 65% of the chunk (so the last word always has
  most of the last third on screen: measured starts 0 / 267 / 533 ms in a 1.5 s
  cue, and the box goes 509 -> 1127 -> 1503 px wide at the resting position).
- **Rise**: the line slides up from 4 script px below its resting spot over
  180 ms (`\move` at the style's own anchor, computed from its alignment and
  MarginV), so it lands exactly where `none` sits: measured y0 712 -> 698 at the
  bottom position, 172 -> 158 at the top, same box as `none` at rest.

None, Pop and Fade are unchanged, and so are chunking, karaoke, styles and
positions. New filename tokens `-reveal` / `-rise` (per-preset revisions live
in `naming._MOTION_TOKENS`). The preview mirrors both presets (per-word spans
for Type, `translateY` for Rise, and the sample stage loops each of them) and
the OpenAPI snapshot was regenerated for the widened enum. 456 backend tests,
34 Playwright runs.


## 2026-12-26 · v2.11.2: caption motion without the defects

The measurements in `docs/CAPTION-MOTION.md` turned up three faults in the
motion presets; this fixes them and changes nothing else (chunking, karaoke,
styles, positions, the cache key's other parts and `none` are untouched).
Because the motion pixels changed, the filename token now carries a revision:
`-pop2` / `-fade2` (a pre-change render on disk must not answer a request that
would now draw differently).

- **Pop no longer re-wraps.** The overshoot was `\fscx116\fscy116`; 116% of a
  long line crossed libass's wrap width and the peak frame came out as two
  lines and back (measured on a 3-word line at large size: box 1073x255 for one
  frame, 1697x99 the next). The overshoot is now vertical only
  (`\t(0,130,\fscx100\fscy116)`), which cannot re-wrap: the same line measured
  1113 -> 1489 -> 1503 wide, 63 -> 99 -> 87 tall, one line throughout.
- **No bounce between abutting chunks.** A chunk that starts where the last one
  ended (gap under 0.12s) gets a soft `\fscx92\fscy92\t(0,140,...100%)` settle
  instead of the full 74% pop. Measured: a second chunk entering at 0.8s reads
  479x57 against a 511x63 settled box (0.94) and is at rest 125ms later.
  Chunks separated by air still get the full pop.
- **Fade has an out half.** `\fad(280,0)` -> `\fad(280,180)`: measured mean
  luminance across a 1.0s chunk falls 3778 -> 3497 -> 2636 -> 1732 -> 855 -> 0
  over its last 5 frames instead of cutting to black in one.
- The preview mirrors all three (scale is now `scale(sx, sy)`, `captionMotionAt`
  takes the chunk's length and whether it continues the previous chunk, and the
  sample stage loops the fade-out too). 453 backend tests, 34 Playwright runs.

## 2026-12-26 · v2.11.1: the unscanned line is one sentence

The Moments tab told you "Not scanned yet. Scan this film under ⋯ in the footer
and its scene changes become places you can tap." The ⋯ sheet already carries
the scan button and its own hint, so the tab now says the short thing the sheet
said: "This film hasn't been scanned yet." No other copy changes.

## 2026-12-26 · v2.11.0: exports at half the size, no upscaling

A 58 s clip of *100 Yen Love* came out at 29.4 MB. It was not the captions
(that film's captionless clip the day before was 6.2 Mbps against the captioned
one's 3.9); the encoder was a constant-quality target with no size bound, the
exports cost 2-6x the bitrate of the sources they were cut from (13 of 15
recent clips above source, median 2.2x), and `scale=1920:-2` upscaled many
titles in the library that were narrower than 1920. Full measurements:
`docs/audits/2026-12-26-clip-size.md`.

- **ICQ 23 -> 30** (`clips.VAAPI_ENCODE_QUALITY`), and the libx264 fallback
  `-crf 20 -> 26` (`clips.FALLBACK_X264_CRF`), including the multi-range concat
  re-encode. Measured on 100 Yen Love with captions burned: 4.00 -> 1.93 Mbps
  (29.4 -> ~14 MB for that clip), SSIM 0.984 against the old render, 43 dB
  PSNR, encode wall time unchanged at ~7 s per 20 s of clip. Grainy
  (*The Loneliest Planet*) -50%, vertical 1080x1920 (*Oh Lucy!*) -52%.
  `-maxrate` beside `-global_quality` is ignored by this ffmpeg build (byte
  identical output), so the fix is the number, not a cap.
- **The width is a ceiling, not a target.** `scale_filter(False)` is
  `scale=w='trunc(min(1920,iw)/2)*2':h=-2` and the full-GPU tier's
  `scale_vaapi` matches: a 1280x720 source exported at 5.37 Mbps instead of
  2.56 for the same picture, and 1.27 Mbps at q30. Many sampled sources are
  below 1920 wide. Vertical still fills 1080x1920 (the crop out of a 1080p
  source is ~607x1080; capping it would ship 607-wide verticals).
- **The encoder is in the filename: `-q30`.** The clip cache is the filename, so
  without the token a range that already had a q23 render answered `ready` with
  the old, larger file. `naming.ENCODE_TAG` + `naming.encode_tag()`, appended in
  `routes_clips.create_clip` for mp4 only (GIF has its own pipeline and keeps
  its names); a test pins it to `VAAPI_ENCODE_QUALITY`. Existing clips keep
  their names and stay downloadable.
- Tests: geometry/no-upscale, the tag, and the tag/quantiser pin (4 new, 451
  backend tests green).

## 2026-12-26 · v2.10.1: karaoke preview actually visible, motion that shows

Three regressions from v2.10.0, found in real use:

- **Karaoke rendered black and unreadable in the preview.** The words used
  `background-clip: text` with a transparent fill; under the inherited text
  stroke and shadow that clip painted no fill at all, leaving stroke-only
  glyphs (measured: zero yellow/white pixels in the stage and the overlay, in
  Chromium and WebKit alike). A headless screenshot pass earlier had been
  misread as showing the gradient; the pixels say otherwise. Replaced with two
  opaque layers: the base word in the text colour plus a `::after` copy in the
  highlight colour clipped by width to the sung share. Same hard edge the
  `\kf` sweep draws, and plain coloured text that strokes outline properly.
- **Motion did nothing you could see.** The 6% overshoot over 190ms was
  imperceptible at phone size, and the preview only redrew on 4Hz timeupdate,
  so the animation was usually skipped. Now: pop is 74% -> 116% at 130ms ->
  100% at 320ms, fade runs 280ms, a display-rate ticker drives the caption
  preview while the video plays, and the Clip options sample stage loops the
  entrance so choosing Pop or Fade plays it immediately.
- **Positions re-measured, not assumed.** Preview overlay and burn were checked
  against the presets: bottom 60/288, lower 110/288, middle dead centre, top
  40/288 (burn frames at 0.227, 0.402, mid 0.499, top 0.156 of frame height).
  A Playwright loop now asserts all four on the overlay, and the stage moves
  with them (26 / 48 / centre / 18 px in the 126px stage). The earlier report
  of positions looking wrong was the unreadable karaoke text; the numbers hold.
- 34 Playwright runs (karaoke two-layer DOM and pixels, four positions, stage
  loop, motion curve at 0 / 130 / 420ms) and 449 backend tests.

## 2026-12-26 · v2.10.0: motion and a karaoke sweep, still zero new dependencies

Two cheap upgrades to how captions move, both pure ASS tags in the generated
burn so the container, the encode tiers and the dependency set do not change:

- **Motion presets** (`caption_motion`: none / pop / fade): each caption pops in
  with a short overshoot (`\fscx88\fscy88` then `\t(0,90,...106%)` and
  `\t(90,190,...100%)`) or fades over 120ms (`\fad(120,0)`). Event-level, so
  every look gets it, and the browser preview interpolates the same curve from
  the playhead offset (scale/opacity) instead of guessing.
- **Karaoke now sweeps** (`\kf` instead of `\k`): the highlight fills each word
  left to right across its own window instead of snapping on at its start.
  The preview mirrors the sweep per word as a clipped gradient and the sample
  stage shows all three states (finished, half-swept, unsung).
- New Motion row in the Clip options sheet (None / Pop / Fade), persisted with
  the other caption choices and carried into the filename as `-pop` / `-fade`
  so the clip cache cannot serve a static render for a moving one.
- Playwright covers the motion curve at 0 / 90 / 250ms and the fade at 0 / 60 /
  200ms, the sheet's motion row and the sweep gradients, and the POST body
  (32 runs). Backend: 449 tests, OpenAPI snapshot updated, ruff clean.
- Verified on real frames from the live build: on a clean source the pop's text
  width is 236px at the event start (0.874 of settled), 280px at 120ms (1.037,
  past the 106% peak) and 270px at 300ms; fade shows 0 -> 453 -> 827 -> 905
  lit pixels at 0 / 30 / 60 / 120ms; on a 1080p title the karaoke sweep's
  yellow run grows x 608-716 at 0.96s to x 608-892 at 1.25s inside the same
  chunk. Headless Chrome at 390x844 shows the preview's LADY span at 17.3%
  sweep and the stage at finished / half / unsung.
- `deploy.sh` asked `docker inspect <name>` before tagging `:prev`; a torn-down
  preview lane leaves its `scenester-next` image behind, so the name resolved
  to the image (no `.Image` field) and the next deploy died under `set -e`.
  It now asks `docker container inspect`.

## 2026-12-26 · v2.9.1: preview follows the film while an edge rides the playhead

Setting a Start point made the caption preview vanish. The preview clipped its
cues to the selection, and with only Start pinned the End rides the playhead —
so the selection ended exactly at the playhead and the active chunk was always
one tick past the clip boundary. It also churned the chunk cache every follow
tick. Now the preview draws film-time captions unless both edges are pinned and
the playhead is inside the selection; then — and only then — it maps the
selection's own clipped, offset timing, which is what the burn will render.
Seeking outside a fixed selection still shows captions instead of hiding them.
Playwright covers start-only, fixed-range and outside-range cases (30 runs).

## 2026-12-26 · v2.9.0: caption looks you can see, and a preview that tells the truth

The caption burn was an `.srt` with `ffmpeg ... subtitles=:force_style=...`, and
that format capped what the look could be and quietly lied about where it
landed. Probing libass with real frames found `force_style` reads `Alignment` in
legacy SSA numbering: **Top burned middle-left and Middle burned top-left**, and
`FontName=Arial Bold` resolved to DejaVu's Book weight in the image, so "bold"
never actually burned. The burn is now a generated **ASS document per clip**,
which fixes both and unlocks the looks below.

- **New looks:** `tiktok` (Outline 5 + Shadow 2) and `karaoke` (per-word `\k`
  highlighting; measured with libass: a word is the highlight colour for its own
  window, sung words stay lit). `outline` and `box` stay the defaults; a style
  line in ASS uses real v4+ numpad alignment, so Top/Middle/Lower/Bottom land
  where the preview says.
- **More options:** words per caption 1–4 (previously fixed at 3; the API took
  `words_per_chunk` but the UI never sent it) and a karaoke highlight colour
  (yellow/green/pink/blue). `clip_variant` carries `hl<colour>` only for karaoke,
  so existing filenames stay valid.
- **A preview that matches the burn:** new `frontend/static/js/captions.js`
  mirrors the backend's clip slice, word groups, min-display rebalance,
  no-overlap sequencing and karaoke centisecond split, checked against the
  Python by `tests/test_caption_parity.py`. The overlay is sized to the video's
  painted area (letterbox included), scales font/stroke/shadow from the same
  288-line PlayRes, highlights the sung word, dims the 9:16 crop and lays the
  caption inside the kept band. While captions are armed the native `<track>` is
  parked so only the burn's line is on screen.
- **Options back on screen:** the four-row "Customize" disclosure is gone; all
  of position, size, words, colour (and karaoke highlight) show at once, with a
  four-tile style picker and a sample stage drawn by the same renderer as the
  overlay. The group appears whenever the film has subtitles, with a hint when
  captions are off.
- **Verified on the host:** seven looks encoded on a real 1080p title (4.5s each
  on VAAPI), frames checked against the presets, an 8-line karaoke clip decoded
  on the live build and removed again; preview measured in headless Chrome at
  390x844 (overlay 0px off the painted frame, bottom gap 34px = 60/288 of 163px).
  445 backend tests, 28 Playwright runs (6 new caption specs).

## 2026-12-25 · v2.8.2: the "Tap to play" pill is gone

Removed on request: the ▶ Tap to play button that sat over the player's opening
frame is deleted, along with `mobPlayHint()` / `mobShowPlayHint()` /
`mobHidePlayHint()`, its window entry and its two CSS rules. The native
`<video controls>` is the only play affordance again. `?v=` bumped to 2.8.2 on
both `style.css` and `static/js/main.js`; 434 tests, 22 Playwright runs.

## 2026-12-25 · v2.8.1: static assets revalidate, so a same-URL fix cannot stay cached

The first 2.8.0 deploy (`1dfc257`) was missing the four inline handlers built
inside module HTML strings; `cb7ace3` fixed them minutes later under the same
`?v=2.8.0` URL. Static JS/CSS and `index.html` went out with no `Cache-Control`,
so a browser that had loaded the first build could keep running it: card taps
and quote-search ticks dead, no error on the server.

- `Cache-Control: no-cache` on `/`, `/static/*`, `/sw.js` and `/manifest.json`
  (revalidate, 304 on the ETag) so any changed file is picked up on the next
  load even at an unchanged URL. `sw.js` also sends `cache: "no-cache"` on its
  network-first fetches.
- `?v=` bumped to `2.8.1` on both `style.css` and `static/js/main.js`
  (previously `2.8.0`), so stale 2.8.0 module caches are bypassed immediately.
- Tests: `?v=` must equal `APP_VERSION` for both assets, and `/`,
  `/static/style.css`, `/static/js/main.js` must answer `Cache-Control: no-cache`
  (434 tests, up from 432).

## 2026-12-25 · v2.8.0: the frontend is ES modules, not 5,000 lines of globals

ROADMAP P2 "One module per concern in the frontend" (closes P2). No backend
change, so `/healthz` only moves its version string. Visible UI unchanged: the
22 Playwright runs (390x844 and 360x800) pass without edits to the app, plus a
one-off smoke over lines, beats, the cut tray, the options sheet, the clips
view and the sort/filter sheets.

- `frontend/static/app.js` (4,151 lines) and `mobile.js` (808) are replaced by
  native ES modules under `frontend/static/js/` with no bundler:
  `main.js` (entry: `init()`, boot, and the window surface),
  `store.js` (the shared state object `S`, `sel`, `applySelection()` and the
  selection rules), `dom.js`, `library.js`, `editor.js`, `player.js`,
  `ribbon.js`, `beats.js`, `lines.js`, `tray.js`, `export.js`, `sessions.js`,
  `mobile.js`, `auth.js`.
- No module-level global survives. A value more than one module assigns lives
  on the `S` object `store.js` exports (an ES module binding cannot be
  reassigned from outside its module); values one module owns are exported
  bindings. The only globals are the 46 functions the HTML calls from inline
  `on*` handlers, listed once in `main.js` via `Object.assign(window, ...)`:
  42 named in `index.html`, plus `selectItem` (library cards), `openQuoteMatch`
  and `pickQuoteLine` (dialogue results) and `removeCutRange` (cut tray), which
  are built inside module HTML strings. The first cut of the split missed those
  four because the surface was generated from `index.html` alone; a live card
  tap caught it, and the test below now scans module HTML strings too.
- `index.html` loads one module entry: `<script type="module"
  src="static/js/main.js?v=2.8.0">`. The three `?v=` counters are gone: the
  style link and the module entry both carry the release version.
- `js/package.json` carries only `{"type": "module"}` so `node --check` parses
  the modules in CI (both workflows now check every file in `js/`).
- Tests: `tests/test_frontend_modules.py` asserts every inline handler is on
  the window surface and every relative import resolves (432 tests, up from
  430). Playwright fixtures read the selection range from the store module's
  live bindings instead of `window._sliderStart`.
- Docs: `docs/ARCHITECTURE.md` gains the frontend module map,
  `docs/SELECTION-STATE.md` a file-name note, README the layout paragraph.

## 2026-12-25 · beat_preview.py on the shared stderr parser (P2 follow-up, no release)

Not in the image (scripts/ only), so no version bump and no deploy.

- `scripts/beat_preview.py`'s `audio_markers` called `beats.parse_stderr` for
  its silencedetect and blackdetect passes instead of carrying its own
  silence/black regexes, so the contact sheet measures the same pauses and
  fades the beat scan does. It imports `beats` from `backend/` the way
  `scripts/bench_scan.py` already does.
- `detect_shots` was left alone: it uses scenedetect's `AdaptiveDetector`, not
  an ffmpeg `pts_time` regex, so there was no parser to share there.

## 2026-12-25 · v2.7.0: the HTTP layer is seven routers, not one 3,400-line module

ROADMAP P2 "Split the HTTP layer by cluster". No frontend change, so no cache
buster moved. `tests/openapi_snapshot.json` is byte-identical: same 27 paths,
same operation ids, same route docstrings, same models.

- `backend/main.py` is 228 lines (was 3,438 lines and 112 top-level
  definitions): the app object, middleware registration, the lifespan and its
  shutdown sweep, the static mount, `/healthz` and `/metrics`.
- Seven route modules, one per cluster, each an `APIRouter` carrying the
  original paths, handler names and docstrings: `routes_auth.py`,
  `routes_library.py`, `routes_frames.py`, `routes_beats.py`,
  `routes_quotes.py`, `routes_media.py`, `routes_clips.py`. Flat files beside
  `naming.py`, not a package, so the container's flat `/app` layout is unchanged.
- The shared layer came out first: `config.py` (every `SCENESTER_*` knob,
  `env()` with the `CLIPARR_*` fallback, paths and cache dirs), `eventlog.py`,
  `metrics.py` (plus `render(beat_queue_depth)` for the scrape), `state.py` (the
  metadata TTL cache), `access.py`, `middleware.py`, `housekeeping.py`.
- Three engines: `clips.py` (job registry, admission queue, ffmpeg/VAAPI tiers),
  `frames.py` (single-flight extraction and the beat-cover prewarm), `quotes.py`
  (the JSON subtitle index and the SQLite+FTS5 store).
- Names lost their leading underscores on the way out (`_metadata` became
  `state.metadata`, `_build_clip_cmd` became `clips.build_clip_cmd`), and every
  cross-module reference is qualified (`config.CLIPS_DIR`, `metrics.met_inc`),
  so each rule is patched where it lives rather than through `main`.
- One bug caught by the lint gate during the move: two locals in `clips.clip_impl`
  shadowed the functions they called once renamed (`meta_args = meta_args(meta)`),
  fixed before the suite ran.
- Tests: 430 pass (same count), coverage 84.09 % (was 83.07 %), ruff clean.

## 2026-12-25 · v2.6.17: one ffmpeg progress parser instead of two

Duplication sweep, the named pair. No frontend change, so no cache buster
moved.

- `beats.progress_seconds(line)` is the one parser for ffmpeg `-progress`
  output: it reads `out_time_us=` (microseconds), falls back to `out_time_ms=`
  (the same unit on the builds we run), and returns None for the final
  `out_time_us=N/A` block rather than guessing. Both pumps call it:
  `beats._run_pass` (the beat scan's per-pass fraction) and the `_pump` inside
  the clip encode (the clip job's progress). The clip encode's two local
  regexes are gone; the scan keeps its cap at 1.0 and the encode its 0.99.
- `tests/test_beats_pure.py` pins the parser: microseconds, milliseconds, zero,
  the N/A block, a non-progress line, and the us-before-ms precedence.
- `scripts/beat_preview.py` keeps its own silence/black/`pts_time` regexes for
  its diagnostic passes; that duplication is now its own roadmap bullet rather
  than a footnote.

## 2026-12-25 · v2.6.16: the lint gate is ruff, and the first run fixed four real shapes

ROADMAP P2 "Decide the lint gate" decided: ruff in CI, dev-only, with
`ruff.toml` at the repo root. No frontend change, so no cache buster moved.

- `ruff.toml` selects pycodestyle's error codes (E4, E7, E9), pyflakes (F),
  isort (I) and bugbear (B), and states why E501 and B904 are left out. Ruff is
  in `backend/requirements-dev.txt`, never in the runtime image; the Backend
  tests job runs `python -m ruff check .` before pytest.
- What the first run found and how each was fixed (54 findings, all clean now):
  - 21 import blocks out of order in backend, scripts and tests (auto-fixed).
  - One unused import (`asyncio` in `tests/test_quote_sqlite.py`) and two
    unused locals (a `base` in a naming test, `per_frame` in a beats test).
  - `_log_context` was a `ContextVar` with `default={}`: one dict shared by
    every task, copied on bind so it was safe, but a real footgun. Now
    `default=None` and read through `or {}`.
  - `scripts/shoot_widths.py`'s `cdp()` had `msg_id=[0]` as a mutable default,
    so every caller shared one message counter. Now `None` and made inside.
  - Eight `zip()` calls without `strict=`: each was given an explicit decision,
    `strict=True` where the lengths are equal by construction (histogram edges
    and counts, descriptor triples, the guarded acc/grid sum) and
    `strict=False` where a shorter tail is intentional (shot bounds, the
    pause/fade closes padded with 1e9, the window pairs in a test).
  - Four `l` loop variables renamed `ln` (they read as `1`), 16 semicolon
    one-liners in `tests/test_housekeeping.py` split onto their own lines.
- B904 (26 `raise` inside `except` with no `from`) is ignored with the reason in
  the config: the implicit chain is what the logs have always shown, and the
  rewrite is 26 edits through the HTTP error paths for no behaviour change.
  Revisit when the routes move.
- README Development section: the lint command and what CI runs (ruff, pytest,
  `npx playwright test`, the image smoke test).

## 2026-12-25 · v2.6.15: keyboard path through the editor, and the clip-flow smoke

Finishes the accessibility item (keyboard traversal plus a documented map) and
the Frontend tests item (the clip flow, in CI). Cache buster: app.js 127.

- **Tabs follow the ARIA pattern.** The tab row was already one tab stop
  (`setEditorTab` gives the chosen tab `tabindex="0"`, the rest `-1`), but Left
  and Right on a focused tab nudged the clip start instead of moving between
  tabs. The row now owns Left/Right (and Home/End) and the nudge handler skips
  arrows inside `.editor-tabs`, so the two never fight.
- **Focus goes where the user is.** Opening a film parks focus on **Back**
  (previously it stayed on the card, now covered by the detail view); `Escape`
  returns it to the card the film was opened from, via `_focusOpenedCard`, which
  both exits call (the history path popstate -> `goHome` never reached the tail
  of `goBack`). The card id remembered is the one the film was opened with,
  because a film's `media_id` can differ from the id the library listed.
- **`docs/KEYBOARD.md`** is the map: library, film (I, O, arrows, Shift for
  10 s, Alt for the End edge, Space, Enter, Escape), tabs, the time-field digit
  rules, and the focus ring.
- **Bug found by the new clip-flow smoke: the export button stuck on
  "Clipping..." disabled after an export settled.** `downloadClip` wrote the
  text and disabled state directly, while `_mobRender` only writes when the
  label or disabled state differs from what it last wrote, so its cache still
  said "Export clip 15.0s" and nothing repaired the button until the range
  changed. Fixed by clearing `_mobLast.dl` and `_mobLast.dlDisabled` when the
  in-flight text is written, so the render at the end of the export restores
  the real label. `tests/frontend/specs/clipflow.spec.js` pins it.
- **Playwright**: `keyboard.spec.js` (focus open/return, tab arrows without a
  nudge, I/O plus arrows producing "Export clip 15.0s" -> 14.0s -> 4.0s ->
  3.0s, time fields with Enter and blur commit) and `clipflow.spec.js` (mark
  two edges, POST /api/clip body 12.5-27.5, status poll, the saved name
  "Little Forest (2018) 0m12s-0m27s.mp4", status line "Downloaded ... (15s)").
  20 runs across the two viewports, all green; CI runs them on every push.
- The shared `openEditor(page)` fixture moved into `specs/fixtures.js` so the
  three specs use one copy.

## 2026-12-24 · v2.6.14: the touch floor is enforced, and CI measures it

Accessibility pass, first half (the measured defects and the geometry check),
plus the first Playwright suite in CI. Cache busters: style.css 138, app.js 126.

- **44x44 floor declared once.** `button, a[href], input, select, textarea,
  [role=button], [role=tab]` all carry `min-height: 44px; min-width: 44px` now.
  What was under it: `#search` 159x40, `#search-mode-btn` 70x32, `#detail-back`
  4x19, `#mob-input-start`/`#mob-input-end` 98x32 and the sheet Done 63x38.
  `.detail-back` also became an inline-flex centring box so the chevron sits in
  the middle of the 44px target instead of the corner.
- **Focus rings.** `:focus-visible` draws a 2px accent outline at 2px offset on
  every control; the search field keeps drawing its ring on the wrapper
  (focus-within), so it does not double up.
- **Cards open from the keyboard.** Library cards were `div.card[onclick]` with
  no role and no tabindex, so a keyboard or screen reader could not open a film.
  They are `role="button" tabindex="0"` now, and one delegated keydown on the
  grid handles Enter and Space (the whole grid, one listener).
- **tests/frontend: Playwright, chromium, no app dependency.** `npm test` in
  `tests/frontend` serves `frontend/` with `python3 -m http.server` and answers
  every `/api/` call from recorded fixtures (copies of live responses captured
  2026-12-24), so CI needs no Plex, no ffmpeg and no token. The app itself
  still has no build step; `@playwright/test` is dev-only.
  - Config has two projects, 390x844 and 360x800, `serviceWorkers: "block"`
    (sw.js owns every fetch and a live worker bypasses `page.route`) and one
    worker (ten pages at once against one http.server timed out the first
    grid render).
  - The measure function is the roadmap's bar: every interactive node whose
    centre is on screen must be at least 44x44 and win `elementFromPoint` at
    that centre. Rows scrolled under a fixed or sticky bar are skipped, because
    a withdrawn item on 2026-12-24 established that a control under a sticky
    surface is covered by layout, not broken. Five tests (home geometry, card
    keyboard, editor geometry on both tabs, footer fits and label reads "Export
    clip", focus ring visible), 10 runs across the two viewports.
  - Wired into `.github/workflows/ci.yml` as the Frontend checks job: `npm ci`,
    `npx playwright install --with-deps chromium`, `npx playwright test`.
- Not yet: the Playwright smoke of the clip flow itself (export a 15 s clip out
  of a fixture film) stays open in the Frontend tests box.

## 2026-12-24 · v2.6.13: beat scans decode on the iGPU (F2)

`beats.cuts_cmd` and `beats.sample_cmd` now put `-hwaccel vaapi
-hwaccel_device /dev/dri/renderD128` before `-i` when the render node exists
and `SCENESTER_DISABLE_VAAPI` is not `1`. Decode only: frames come back to
system memory for the filters, so the 0.30 scene threshold and the 8x8 grids
are computed exactly as before.

Measured with `scripts/bench_scan.py` on a 641 s clip cut from *Lady Battle
Cop* (media 12566) on plexy-1, one variant at a time, each a full `beats.scan`:

| variant | seconds | realtime | vs base | signals |
|---|---|---|---|---|
| base | 63.5 | 10.1x | | 56 shots, 11 beats |
| hwdec | 40.1 | 16.0x | 1.58x | identical (shots, grids, pauses, fades, beats) |
| scaled (scale=640 before select) | 69.5 | 9.2x | 0.92x | identical, but slower: rejected |
| fps2 (SAMPLE_FPS 3 -> 2) | 66.1 | 9.7x | 0.97x | different: 10 beats, not adopted |

The audit's bar was one experiment at at least 1.5x realtime with identical
beats; hwdec cleared it, the other two were reverted with their numbers
recorded here and in the ROADMAP. The third experiment (merging the cut and
sample passes into one ffmpeg) was not attempted: the single-pass build it
would repeat died at 2.7 GB inside the 3 GB cap, and hwdec already meets the
bar. `scripts/bench_scan.py` is committed beside `scripts/bench_encode.sh`.

## 2026-12-24 · v2.6.12: the quote index can live on disk (F5, opt-in)

`SCENESTER_QUOTE_STORE=sqlite` moves the subtitle-line index out of the process
and into `quotes.sqlite` beside `quotes.json`, with an FTS5 phrase index over
the text. `json` stays the default and the endpoint, response shape and rules
are unchanged.

- **Same answers, not similar ones.** FTS5 only narrows candidates; every
  candidate is still checked with `_quote_pattern`, the word-boundary rule, so
  the two stores return identical lists, in the same order (films in library
  order, lines in file order, 3 per film, 1000 overall). Pinned by
  `tests/test_quote_sqlite.py`: 21 recorded queries (case, phrases, `cat's`,
  `don't`, `3.14`, `foo_bar`, `foo-bar`, `café`, a no-token `...`, `the`, a
  two-letter word) compared row for row, plus the caps, the per-film limit and
  the route body.
- **The store is its own cache.** Same fingerprint rule as the JSON cache
  (path, size, mtime): an unchanged subtitle is a stat, an edited one is
  re-parsed, a dropped film's lines and FTS rows are deleted, a renamed film's
  title is rewritten, and the next build reuses everything else. Titles and
  years come from the library listing, never from the database.
- **FTS5 missing falls back.** If the sqlite build has no FTS5 the mode logs
  `quotes.sqlite_unavailable` and the JSON index answers, rather than failing
  boot. python:3.12-slim (3.46.1) and the Mac (3.55.0) both have it.
- `quotes.sqlite_built` logs `parsed` and `films`; `SCENESTER_QUOTE_STORE` is in
  the README config table.

Measured on plexy-1 with the real library (films with sidecars), the JSON
store on the live v2.6.11 container against a side-by-side container of this
image with `SCENESTER_QUOTE_STORE=sqlite`:

- 29 recorded queries (whole words, phrases, `don't`, `let's go`, `3.14`,
  `café`, `aaa`, `zzqqxx`, the 1-character refusal) returned byte-identical
  response bodies on both, sha256 for sha256: 0 diffs.
- Query time, all 29 summed: 31,661 ms on the JSON index, 3,763 ms on SQLite.
  The worst JSON query (`aaa`, 5 hits, a full scan) took 2,845 ms; on SQLite
  7.9 ms.
- RSS: 823.7 MiB for the JSON container, 55.5 to 74.3 MiB for the SQLite one.
- Cold load: `quotes.json` loads in 4.12 s; the SQLite store verifies every
  fingerprint and reuses every row in 0.21 s (container ready ~4 s after
  restart, zero re-parses). One-off build from no cache: the library's subtitles parsed
  in about 2.5 minutes, `quotes.sqlite` 168 MB.

## 2026-12-24 · v2.6.11: the last three P2.8 items (synopsis, plain words, panel in view)

P2.8 batch 3. Cache busters: style.css 137, app.js 124, mobile.js 100.

- **A synopsis line on library cards.** `_get_section_items` now carries
  `summary` (one line of Plex synopsis, whitespace collapsed, cut on a word
  boundary at 120 chars with an ellipsis; most films have one) and
  every card renders it under the runtime in a fixed two-line box, so
  films with the same title read differently on the grid. A card with no
  summary keeps the same height.
- **Plain words on the editor.** A vocabulary table in `docs/UI-VOCABULARY.md`
  maps every developer term to what the phone now says: Beats becomes Moments,
  "Build beat index" becomes "Scan for moments", "With beats"/"No beats"
  become Scanned/Not scanned, Free becomes Any ("any length"), IN/OUT become
  Start/End, −1f/+1f become −1 frame/+1 frame, "Cut · 0 ranges" becomes
  "Clip · 0 parts", "+ Add current range" becomes "+ Add this part", and the
  beat readout says "Moment 17:21 → 18:09 · 46.8s · start and end set". The
  API, cache names, logs and docs keep the original words.
- **The active panel is on screen when you switch to it.** `setEditorTab` now
  calls `_mobRevealPanel`, which brings the tab row to the top of the scroll
  area when it is not already in view (a no-op on the library). Switching to
  Lines no longer looks like an empty panel at scroll 0 on a 390x844 phone.

## 2026-12-24 · v2.6.10: a play pill on the opening frame, and Clips as a view

P2.8 batch 2, two items, frontend only. Cache busters: style.css 136,
app.js 123, mobile.js 99.

- **The first frame has something to press.** A film opens paused on its
  opening frame (often black) with only the native controls in the corner. A
  real button now sits over the player until something plays: "▶ Tap to play",
  149x52, tap it and the video starts and the pill goes (measured at 390x844:
  hidden false, paused true, t 0 before; hidden true, paused false, t 2.08
  after). It does not come back when you pause mid-film.
- **Clips one tap from the library.** The gallery sat after a very tall grid
  behind a 50x27 anchor that scrolled the whole
  library. The control is now a 44px button in the grid's meta row that
  switches to a Clips view: grid hidden, gallery at the top of main (height
  787), label "Back to films", the same button returns to the grid
  (the full card grid). The gallery no longer renders inline under the grid; it shows
  in that view, and the Clips button still only appears once there are clips.

## 2026-12-24 · v2.6.9: the phone pass's six cheapest fixes, in one go

P2.8 batch 1. Frontend only; no backend, no clip engine, no beat index. Cache
busters bumped (style.css 135, app.js 121, mobile.js 98).

- **Duration presets: 20s and 30s added.** The row was Free, 5, 10, 15, 45, 60
  on 23x34 chips. Now eight chips in two rows of four, each 51x44 at 360 and
  wider at 390, so the whole row clears the 44px floor. Tapping 20s sets
  0:00.00 to 0:20.00.
- **A zero-result title search is no longer a blank page.** It used to read
  "Nothing here yet / Add media to your Plex library" with no clear control;
  worse, `hideQuoteResults()` ran *after* `renderLibrary()` in the input handler
  and set `#empty-state` back to `display:none`, which is why a typed query
  showed "0 films" over nothing. The handler now hides quote results first,
  the state names the query ("No films match \"zzqqxx\"") and a **Clear search**
  button (107x44) empties the field and repaints.
- **A film with no sidecar subtitle says why Lines is unavailable.** The tab
  used to vanish (Tampopo showed Beats and Film strip, Little Forest three
  tabs). It now stays on the row, disabled, relabelled "No subtitles"
  (127x49, `title` and `aria-disabled` set).
- **"Set clip" is "Export clip".** Armed, it carries the length:
  "Export clip · 15.0s" (measured from a 30s to 45s mark); disabled, it reads
  "Export clip" and the disabled colour says there is no range yet.
- **The downloaded clip has a name a camera roll can read.** The server
  filename stays the cache key (naming.py) and the download attribute now
  carries a readable one: `Tampopo (1985) 0m30s-0m45s.mp4`, and the success
  line prints the same name. Verified end to end through a real export on a
  preview container (10s clip, "(1987) Axolotl ... (1987) 0m30s-0m40s.mp4").
- **The beat build button says how long.** "Build beat index (about 35 min)"
  for a 114-minute film (estimate at the measured 3.3x realtime, rounded to
  five minutes, floor five). Measured on the preview container; on live, a
  cold 197-minute film ("0.5 mm", 19774) reads "Build beat index (about 60
  min)". A film that already has an index (Tampopo, 98 beats) hides the button,
  which is why the first live look read the plain label.
- Still open in P2.8: the black first frame, a synopsis line on the cards, the
  plain-language copy pass, layout below the fold, and the clip gallery's
  long distance from the top of the grid.

## 2026-12-24 · v2.6.8: one ffmpeg per cover frame, and beat covers prewarmed

P2.6 F3. Two backend changes: no UI, no clip-engine change, and the beat index
itself is untouched (same scans, same arithmetic).

- **Frame single-flight.** `GET /api/frame/{id}?t=` now runs through one task
  per cache filename. The film strip and the beat panel ask for the same cover
  timestamps at once (a cold beat panel used to put ~70 ffmpeg seeks in flight),
  so the first caller spawns the extraction and the rest await its task
  (`asyncio.shield`, so a client that walks away cannot cancel an extraction
  somebody else is waiting on). A request that finds the extraction already
  running bumps `scenester_cache_total{cache="frame",result="coalesced"}`, and
  each real spawn logs one `frame.spawn` line with `media_id` and `t`.
- **Beat-cover prewarm.** When a build finishes, the default preset's cover
  frames (`beat.thumb`, the timestamps the panel requests) are extracted
  sequentially in a background task on the same `_FRAME_SEM` as a request, one
  prewarm at a time, skipping frames already on disk, and stopping at the first
  failure instead of hammering a broken path. It logs `frames.prewarmed`
  (warmed / already-cached counts) or `frames.prewarm_stopped`, joins the
  shutdown pending list, and can never fail the build.
- Tests 406 to 414 (new `tests/test_frames.py`): one spawn for a two-caller
  race plus the coalesced counter, a different timestamp still spawning, the
  slot released after a failure, the route extracting once then serving the
  cached file, prewarm order and skip-if-cached, prewarm stopping at the first
  failure, and a prewarm exception never failing the build.
- Unchanged on purpose: `FRAME_WIDTH` and the seek form, the beat scan and
  render, and the route docstrings, so the OpenAPI snapshot is byte-identical.
  README badge 406 to 414.
- **Measured on the live container after deploy.** Four simultaneous requests
  for one uncached frame (`/api/frame/8434?t=333.33`, 12,437-byte JPEG) all
  returned in ~2.06 s wall with `scenester_frame_total{result="ok"}` up by 1,
  `scenester_cache_total{cache="frame",result="miss"}` up by 1 and
  `{...,result="coalesced"}` up by 3. A beat build for *After School* (62018,
  1.6 min, 3 beats) logged `beats.built seconds 6.8`, then three sequential
  `frame.spawn` lines and `frames.prewarmed beats 3 warmed 3 cached 0`; the
  panel's own requests for those covers then answered in 7.8, 6.0 and 11.7 ms
  (cache hits against a 1.36 s mean cold miss).

## 2026-12-24 · v2.6.7: polls stop hitting Plex, the subtitle route stops re-reading the SRT

P2.6 F6. Three small backend changes: no UI, no new dependency, same API.

- **`/api/sessions` is cached for `SCENESTER_SESSIONS_TTL` (default 15 s).**
  The Now Playing banner's poll was a Plex roundtrip on every call: 495 of them
  in 22.9 h of uptime. `0` turns the cache off; a failed refresh still answers
  502, and a cached answer is served only while fresh.
- **`plex.fetch_image` retries once, 0.2 s later.** `/api/thumb` answered 502
  twice on Plex blips, and an image fetch is idempotent, so one dropped
  connection no longer reaches the browser. The second failure still raises.
- **`/api/subtitle/{id}` serves a cached WebVTT keyed on the subtitle's
  fingerprint (size, mtime).** The route re-read a multi-megabyte .srt off the
  spinners and re-ran the timestamp regex on every request (p50 78 ms). The
  cache lives at `/data/cache/vtt/{id}_{size}_{mtime}.vtt`, follows the same
  rule as the quote and beat indexes (a rewritten SRT is a new key, never stale
  text), rides the existing cache sweep, and is best-effort: an unwritable
  cache still serves the converted text.
- Tests: 401 to 406 (the sessions TTL and TTL 0, the VTT cache hit and the
  re-key on an edited subtitle, the image retry and its give-up). README badge
  corrected from 398 to 406.
- **Measured on the live container after deploy**: `/api/subtitle/8434` 64.4 ms
  cold (56,685 bytes), then 2.2 ms and 2.5 ms from the cache
  (`/data/cache/vtt/8434_56677_1708759585.vtt`); `/api/sessions` 6.3 ms cold,
  3.2 ms once cached.
- Not changed on purpose: the route docstrings are kept verbatim, so the
  committed OpenAPI snapshot stays byte-identical.

## 2026-12-24 · v2.6.6: a subtitle added mid-session shows up

Bazarr wrote an `.en.srt` for a film already open in Scenester and nothing
changed for the user: captions stayed empty and the film stayed unsearchable in
Lines. Two cache layers each held the old answer.

- **Metadata TTL (up to 5 minutes).** `_metadata` caches the whole item dict,
  `subtitle_path` included, so a film cached before the SRT landed kept
  answering `{"lines": []}` until `META_TTL` expired. A cache hit with no
  subtitle now re-checks `plex._find_subtitle_path` (an `os.listdir` on the
  media folder already in hand) and updates the entry in place, keeping the
  original timestamp so the TTL is not extended. No extra Plex call.
- **Quote index signature.** `_build_quote_index` fingerprinted only
  `(media_id, file_path)`, so a new subtitle on an existing film parsed and
  saved to the cache, then `_refresh_quote_index` compared equal signatures and
  discarded the fresh index as "library unchanged". The fingerprint now carries
  each film's subtitle source (path, size, mtime), which is the same tuple the
  persisted cache already invalidates on, so a new or edited SRT is a change and
  the rebuilt index is installed.
- Tests: 398 to 401 (the TTL re-check, the signature change, and a refresh that
  installs the index when a subtitle appears).

## 2026-12-22 · v2.6.5: the pure rules leave main.py

Structural, no behaviour change. `main.py` was 3,336 lines with six concerns in
one namespace; the rules that do not need the app moved to modules of their own.

- **`naming.py`** owns filenames: `slugify`, `clip_variant`, `clip_basename`,
  `cut_tag`. A filename is the clip cache key, so those four rules have one
  home and say so in the module docstring.
- **`captions.py`** owns caption text and look: `parse_srt`,
  `chunk_srt_for_social`, `force_style`, `caption_burn`, with the chunk timing
  constants. Pure functions over text and numbers, so the cue clipping and the
  style string are still asserted without an encode.
- **`tests/openapi_snapshot.json`** pins the HTTP surface (27 paths, 5 models)
  so every later extraction is proved against the generated schema rather than
  by reading. Regenerate deliberately with `UPDATE_OPENAPI=1`.
- `main.py` 3,336 to 3,022 lines. 320 tests, coverage 66.6 %.

## 2026-12-22 · v2.6.4: the library listing is encoded once, not per load

`/api/library` is 532 KB of JSON and the client fetches it on every page load.
The list itself was cached, but the response was re-serialised and re-gzipped
on every request: the gzip alone measured 46.6 ms of CPU and the route's
median was 115.4 ms on the live container. The bytes are now built once in
`_refresh_library` and served as-is.

- **Measured on the live container, warm cache, six requests each way**: gzip
  median 115.4 ms before, 3.3 ms after; identity body median 64.4 ms before,
  3.6 ms after.
- **Byte-identical**: 98,771 gzip bytes, sha256 `35a3b7681744937b` before and
  after; 544,787 raw bytes, sha256 `db8f0005e5fa4bb0` before and after. Same
  separators, same level 9, same zlib gzip framing `GZipMiddleware` used.
- **`Vary: Accept-Encoding` on both forms**, and a client that does not offer
  gzip gets the raw bytes. The response carries `Content-Encoding`, so the
  middleware passes it through instead of compressing it a second time.
- 4 new tests (319 total).

## 2026-12-22 · v2.6.3: a beat scan yields to a tap

While a 135-minute film was being scanned the host sat at load 14 on 4 cores
(Plex transcoding on the same box, the scan reading the same spinners) and
cold `/api/frame` requests took 1.2 to 3.9 s. A scan is a background job that
survives closing the tab; it does not need to win the disk against a tap. So
every scan pass now runs behind `nice -n 10` and `ionice -c 3`, and
`SCENESTER_BEAT_FFMPEG_THREADS` caps the decoder threads where the scan's CPU
goes (unset keeps ffmpeg's own choice).

- **Measured on the live container**, same film, same host: four cold frame
  requests during a default-priority scan took 3941, 1245, 3003 and 2026 ms
  (mean 2554); twelve during a niced scan took 1613, 1656, 2862, 750, 3342,
  1044, 1209, 1041, 1466, 1399, 1477 and 624 ms (mean 1540, median 1340).
- **Verified on the running child**: niceness 10 and I/O class `idle`, checked
  on the scan's ffmpeg itself. A 20 s cut-detection slice returns the identical
  cut (56.64 s) and identical fades with and without the wrapper, because the
  prefix touches no filter, threshold or option.
- **The trade is a slower scan**: about 1.7 % of the film per minute at default
  priority, 1.3 % niced, because it now yields to Plex's transcodes. Load
  average is unchanged (14 to 16 either way), since it measures demand and not
  priority; the interactive latency is the number that moved.

## 2026-12-21 · v2.6.2: the gallery no longer stalls the first tap

The first tap on anything in the gallery header (the filter button, the
Dialogue toggle, the search field) took about five seconds to do anything on a
phone with the full library, and only the first one — later taps were instant,
and a tap on a poster always was. It was not the handler (1ms), not layout
(3ms), not paint (a full grid repaint measures ~100ms), not a frame at all:
Chrome's long-animation-frame record has no entry for the five seconds even
though the frame around it finishes in 12ms. The culprit was
`content-visibility: auto` on every card. With it, the first focus
anywhere on the page costs a synchronous style/layout pass that manages the
display-lock state of every card; with it forced to `visible` on the same
page, same cards, same elements, the first focus measures 57ms.

- **`content-visibility: auto` (and its `contain-intrinsic-size`) is gone from
  `.card`.** Measured on a Pixel with the ?diag=1 overlay: first focus
  5,223ms with it, 57ms without; hiding the grid drops it to 30ms either way,
  and a second focus is 70ms either way, which is what narrowed it down.
- **The cost it was there to avoid is small.** Without it the grid still fills
  in slices (the largest slice at 20x CPU throttle is ~190ms, ~10ms real), a
  full repaint of the grid costs ~250ms on the phone instead of ~100ms, and
  Chrome keeps layout objects for every card (a little more memory).
- **The phone-side diagnostic overlay is deleted** (`static/diag.js` and the
  `?diag=1` loader), along with the probe and bisect code it carried. It was
  the measuring tool for this bug only and never ran without the query param.

## 2026-12-21 · v2.6.1: the gallery fills in slices

Tapping Search or the filter button in the header could take three to five
seconds to do anything the first time on a phone. The cause was not the header:
the grid was built with one `innerHTML` call for every card — a large number of
elements — which kept the main thread busy long enough that a tap arriving
during the build simply queued behind it. A throttled-CPU run reproduced it
(20x: tap at 900ms answered 1.5s later, long tasks of 620ms and 1.27s at load).
After the change the same tap is answered in 0.05-0.07s, and the fill shows up as
a run of ~50ms slices the browser can service input between.

- **The grid is appended in time-boxed slices.** `_fillGrid` renders cards for
  up to 6ms (hard cap 48 cards) and then yields a frame, so a tap is answered in
  a frame instead of after the whole grid exists. The cap is small because the
  layout an append triggers is charged to the same task: 120-card slices showed
  up as 60-100ms tasks on a 20x-throttled CPU, 48-card slices as 50-90ms. On a
  slow device at least one card goes in per slice, so it always makes progress.
- **A newer render supersedes the one in flight.** Typing, a sort change or a
  beat-filter change bumps `_gridRenderToken`; slices holding an old token stop,
  so a query entered mid-fill never gets cards from the previous set appended
  underneath it.
- **Beat badges are painted once the last slice lands** (it rescans every card);
  counts and the chip row are still updated synchronously, as before.

## 2026-12-21 · v2.6.0: the editor rework

The clip editor was rebuilt top-down against the parts that had grown wrong: the
pinned chrome ate the trim panel, the settings were a tab away, and the nudges,
timestamps and marks each had a home of their own. Everything below was built on
a review lane beside the live app, row by row, and is what shipped.

**The pinned top is smaller.** Measured at 390x844 on film 19774, the beats list
went from 35px visible above the bar to 256px — half a row to three and a bit.

- **The Settings tab is gone.** Three toggles that are worth a tap mid-trim now
  sit in the footer row beside Set clip: **[CC] [9:16] [MP4] [⋯] [Set clip]**.
  Each pill is lit when it will be applied and carries `aria-pressed`; MP4 is
  two-state; CC only appears when the film has a subtitle file. The rest —
  caption style (Bold outline / Box / Customize for position, size and colour),
  clip duration chips (Free, 5-60s) and the beat index (state, Build, hint) —
  live in a bottom sheet behind `⋯`, the same scrim/panel pair the library's
  sort and filter uses. The footer bar is 63px, down from 175px.
- **The film strip switch moved into the Beats / Lines tab row**, at its right
  end, and its own full-width bar (one chip, ~30px of pinned head) is deleted.
- **The export progress bar and status line live under the footer row**, inside
  the same sticky block, and the status collapses to nothing while it is empty.
- **Fewer / Default / More is removed** with the accordion chips that followed
  it; the server-side presets and API parameter are untouched.

**One control row for the whole selection.**

- **`-30s | Set Start + its time | frame time over clip length | Set End + its
  time | +30s`.** The 10s jumps are gone: a double-tap on the native player does
  that. The middle readout is the frame under the playhead with the clip length
  beneath it. The 30s buttons are text at the far ends.
- **Each edge's time is editable under the button that sets it.** A time typed
  as `m:ss.ff` (or `h:mm:ss.ff`) commits on Enter or blur, seeks the player, and
  is refused — with a message — if it is not a time, is outside the film, or
  would cross the other edge.
- **The phone number pad has no colon**, so digits alone are read right-aligned:
  `75` is 1:15, `105` is 1:05, `10525` is 1:05.25, `1051250` is 1:05:12.50. A
  decimal means seconds (`65.25`), and `m:ss.ff` still parses where a colon is
  easy to type. The field selects its contents on focus and the keyboard shows
  Done.
- **Each edge's frame preview sits under the button and time that made it**,
  with that edge's Unset button under the preview. Loop keeps the middle column,
  so it still reads as belonging to the range. An unpinned edge shows neither.
- **The 1s / 1f nudges are a labelled row** — Start and End, four buttons each,
  dimmed while that edge is unset — behind a 44px chevron under Loop. Collapsed
  by default, and only up while an edge is pinned, which is the only time a nudge
  can move something. The old ten-button "Fine tune" disclosure is gone.
- **The footer is the Set clip button and nothing else** — no IN/OUT readouts, no
  clip-length cell, no Cut chip — one 48px button whose label no longer repeats
  the options the pills show.

**State and behaviour are unchanged** where the old controls still exist: the
selection still has one writer, loop still arms the range and turns gold, cuts
still win over a single range, and the beats and dialogue rows behave exactly as
they did.

Verified on the lane with headless Chrome at 360, 390 and 1280 wide, and the
suite at 311 tests.

## 2026-12-11 · v2.5.0: coverage in CI, and the tests the roadmap named

The suite had 210 passing tests and no idea what they touched: 62% of the
backend, with the beat index at 66% and `plex.py` at 57%. Coverage now runs with
the tests, both locally and in CI, and CI fails if it goes backwards.

- **The gate lives in `pytest.ini`**, not in the workflow: `--cov=backend
  --cov-report=term-missing --cov-fail-under=63`, so `python -m pytest -q` means
  the same thing on a laptop and on a runner. `pytest-cov` is in
  `requirements-dev.txt` and never reaches the runtime image.
- **The two gaps the roadmap named are closed.** `_env` precedence
  (`SCENESTER_*` over the pre-rename `CLIPARR_*`, empty-string counts as set, the
  suffix is verbatim) has a test per rule, and clip-range validation is a table
  plus two sweeps instead of examples: every boundary in one parametrised list,
  a 49-case sweep under the minimum, a 49-case sweep above it, and the endpoint
  rules (past-EOF refused, end-past-EOF clamped, too many ranges, GIF cut,
  total length ceiling, missing file).
- **The beat index got the tests it needed.** Everything decisive in `beats.py`
  is a pure function, and now every one of them is covered: the three ffmpeg
  command builders, the stderr parser (including an unterminated interval), the
  descriptor (including a stream that delivers half a frame), shot building, the
  greedy grouping (a change before the floor is ignored, pauses and fades name
  themselves, `max_beat` closes what nothing else did), line attachment,
  presets, staleness and the atomic dump/load.
- **`plex.py`'s helpers are pinned**, because they are where the wrong-film and
  wrong-language bugs came from: subtitle matching prefers this file's own SRT
  and only then English, 1080p wins over a 4K version, Plex's `selected` marker
  beats stream order, and a silent film reports no track rather than track 0.
- **`_clip_impl` surrendered its pure parts**: the geometry filter, the libass
  style string, the cue clipping and the metadata pairs are now `_scale_filter`,
  `_caption_style`, `_caption_burn`, `_meta_args` and `_gif_vf`. That is what
  makes "box vs outline", "top vs bottom" and "cues are uppercased" assertable
  without an encode. The subprocess plumbing stays where it is.
- Measured: **64.5%** overall, from 62% — and 80% is not reached, deliberately
  recorded in the roadmap rather than rounded up. What stands between the two:
  the encode orchestration in `_clip_impl` (spawn, progress pump, finalize) needs
  a fake child process to test, `beats.scan` needs a stubbed pass, and `plex.py`'s
  HTTP layer needs an httpx mock transport. Three pieces of work, none of them
  hard, all of them separate from the tests added here.
- **Found while verifying the refactor**: a `.caption_*.srt` from an interrupted
  caption encode had been sitting in the clips directory since a 240s clip,
  because the boot sweep only knew about `.part`, `.seg*` and `.concat_*`. It
  knows about caption temp files now, with a test for the abandoned case and one
  for a file in use.
- 101 new tests (311 total).

## 2026-12-11 · v2.4.0: structured logs, correlated to the encode they started

`docker logs` was prose. A request, the encode it started and the ffmpeg failure
that ended it were three unrelated lines, so "why did that clip fail" meant
guessing from timestamps. Now every line is one JSON object with `ts`, `level`,
`event` and `version`, and every record inside a request carries that request's
id.

- **`request_id` is the spine.** The middleware accepts `X-Request-ID`,
  generates one when absent, echoes it back on the response, and binds it into a
  `ContextVar`. `asyncio.create_task` copies the context, so an encode carries
  its request's id for its whole life: `docker logs scenester | grep
  '"request_id":"ab12cd34ef56"'` returns the request and the encode together.
- **Events rather than sentences**: `request`, `request.failed`,
  `encode.started`, `encode.finished`, `encode.cancelled`,
  `encode.ffmpeg_failed`, `clip.rejected`, `beats.built`, `beats.failed`,
  `quotes.index_built`, `cache.pruned`, `clips.pruned`, `clips.swept_parts`,
  `clips.dir_unusable`, `shutdown`. Each carries counted fields, so a log line
  can be aggregated instead of read.
- **`SCENESTER_LOG_LEVEL`** (default `info`) filters by level; nothing else
  changes shape.
- **Static assets are not logged** per request. They are most of the traffic and
  none of the information.
- **Uvicorn's access log is off** (`--no-access-log` in the image CMD) so there
  is one shape of request line, not two.
- stdlib only, no logging dependency: the whole implementation is one function
  plus a filter.
- 9 new tests (210 total), including that a task created inside a request keeps
  that request's id, which is the property the format exists for.

## 2026-12-11 · v2.3.0: the queue you can see, cancel, and cannot flood

`CLIP_CONCURRENCY` bounded how many encodes ran and nothing bounded how many
requests waited. A third export was accepted, sat behind two others with
`progress: 0` and `eta: null`, and was indistinguishable from a hung job. The
metrics in v2.2.0 measured that wait at 2.5s; this release fixes it.

- **A job says which state it is in.** `GET /api/clip/status/{filename}` now
  returns `state` (`queued`, `running`, `done`, `cancelled`, `unknown`),
  `queue_position` (1-based place in the FIFO, null once it is running) and
  `queue_depth`. A queued export no longer looks stuck.
- **`DELETE /api/clip/{filename}` cancels.** A queued job is an asyncio task
  waiting on a semaphore and is cancelled; a running one has an ffmpeg child
  that would otherwise keep writing its `.part`, so its process is killed. Both
  are keyed by filename now (`_clip_tasks`, `_ACTIVE_ENCODES` is proc ->
  filename), which is what makes a cancel addressable at all, and a cancel kills
  only the job it names.
- **Admission is capped.** `CLIP_QUEUE_MAX` (default 8) waiting requests, then
  `429` with `Retry-After`, instead of an accepted job that never runs.
- **Every encode has a deadline.** `max(120s, length x 30)`, capped at four
  hours (`CLIP_ENCODE_TIMEOUT_FACTOR` / `_MAX`). A wedged ffmpeg used to hold a
  concurrency slot until the container restarted; it is killed and reported.
- **Request bodies are capped** at `MAX_REQUEST_BYTES` (default 256 KB) before
  parsing, by declared size and by streamed size so a chunked body cannot slip
  past. `/api/clip` deserialised whatever it was handed and only then applied the
  twelve-range check.
- **`/healthz` reports load, not just health**: `clip_queue` with `waiting`,
  `running`, `capacity` and `oldest_wait_seconds`. It stays a 200, because a
  queue is a wait rather than a fault and the container must not be restarted
  mid-encode for one.
- 12 new tests (201 total).

## 2026-12-11 · v2.2.0: /metrics, so "feels slow" has a number

The app already measured everything worth knowing and showed none of it.

- **`GET /metrics`**, Prometheus text format, no dependency and no exporter.
  Encode wall time by encoder tier (`vaapi`, `libx264`, `gif`, `multi`), the wait
  between accepting a request and a free slot, clip queue depth and running
  count, frame extraction time, cache hits and misses for frames and thumbnails,
  beat scan seconds and beat queue depth, per-route request timing, and the size
  of the clips directory.
- **The encode queue is counted, not assumed.** `CLIP_CONCURRENCY` bounds
  execution and said nothing about how many requests were parked behind it, so a
  queued export showed 0% with no ETA and was indistinguishable from a hung one.
  `scenester_clip_queue_depth` and `scenester_clip_wait_seconds` make that state
  visible, and every finished encode is attributed to the tier that actually
  produced it (a VAAPI run that falls back to libx264 counts as libx264).
- **Bounded labels only.** `tier`, `cache`, `route` and `status` are enums; no
  media id, filename or query value ever becomes a label, because a large library is
  a cardinality bomb.
- **Outside the access gate**, like `/healthz`: a scraper that needs a secret is
  a scraper nobody configures. It carries counts and durations, never a title.
- 12 new tests (189 total).

## 2026-12-10 · v2.1.0: the gallery header gets out of the way, and home means home

Two things found by using it on a phone.

- **Home no longer looks like a refresh.** Leaving a film for the gallery swapped
  views and then re-rendered every card, cleared the search and forced the
  scroll back to the top, so coming out of a film looked like a page reload and lost
  your place in the library. Returning from a film now only swaps views: the grid
  you left, at the offset you left it in, with your search and filter intact. The
  wordmark still resets, because that is what it is for.
- **A tap that lands twice no longer pops twice.** The in-app back ran
  `history.back()` per tap; a second tap while the popstate was in flight threw away
  the entry the first had restored and re-rendered a page that had never been left.
  One in-app back is in flight at a time.
- **No app header while editing.** The gallery's search and filter row has nothing
  to do inside a film, and on a 390x844 phone it was 57px directly above the player.
  The editor's own header carries the back chevron, the title and the copy button.

## 2026-12-10 · v2.0.0: the interface, rebuilt for a phone

The clipping engine is unchanged; everything you touch is. Five phases, each
reviewed on a phone against the running app before the next one started, and the
screenshots in this repo are all from this build.

- **The library is posters, not rows.** One 57px header (wordmark, search, a
  Titles/Dialogue toggle, one button that opens sort and filter), then a two-column
  grid at phone width with two-line titles split into the name and the facts.
- **Monochrome.** The per-film accent sampler is gone: one graphite palette, one
  near-white accent used for the playhead, the range, the tab underline and the
  primary button. Two typefaces, no monospace, tabular figures for every timecode.
- **The editor is a player with a panel under it.** The video pins, the ribbon
  underneath it shows the whole film (beat starts, the cut, the selection, the
  playhead), the film strip sits directly below the ribbon when you ask for it,
  and Beats/Lines are tabs in that pinned head instead of two accordions.
- **The controls you use while scrolling stay put.** Set Start / Set End stick
  under the pinned head, so setting an edge never means scrolling back to the top
  of the panel; the range, its length, the nudges and Export live in a bar that
  never moves.
- **Beat rows read like dialogue rows:** a thumbnail, the line that opens the beat
  as the text, its timecode and length underneath, and a 44px button that adds the
  beat to the cut.
- **One button per job, and the row says what it does.** The per-row `+` becomes
  `1✕` once that range is in the cut: the number is its place in the tray, and the
  cross removes it, so un-adding never means scrolling to the tray.
- **The header is one line you can paste:** `100 Yen Love - 2014 (directed by
  Masaharu Take)`, with a copy button. Plex's director tags are read for it.
- **Caption presets replace eleven buttons:** "Bold outline" and "Box", each drawn
  as the encoder produces it, with position, size and colour behind one disclosure,
  and the look remembered between clips.

Two bugs the rework found and fixed, both worse than the layout problems they hid
behind: keys of the old palette bypassing the colour tokens (21 literals that
grepped as nothing), and **a beat list that starved the video**. Every row's
thumbnail is an ffmpeg seek on the spinners, so opening a film put about seventy
of them in flight; the preview streams from the same disks and sat on "Loading
preview..." while the rest of the app took seconds. Thumbnails now load within a
screen of the list, four at a time.

## 2026-12-10 · v1.8.1: a beat tap now looks like a cut

Tapping a beat set both edges but left the IN/OUT frame previews stale and kept
playing, so the playhead drifted off the in point the instant you tapped and the
two frames you were meant to approve were whatever happened to be there.

- A beat tap **parks the playhead** on the beat's IN (`pause()` before the seek).
- Both **frame previews refresh** to the beat's first and last frame, and an
  unpinned edge's preview is hidden rather than left showing a stale image.
- The beats panel says what it just did — `Beat 13:20 → 14:20 · 60.0s · IN and
  OUT set` — in the panel you tapped in and on the status line under the player.
- Same treatment for a line tap: it parks the playhead and fills both previews.

## 2026-12-10 · v1.8.0: one owner for the selection

Three ways to pick a clip (playhead marks, a beat tap, a line tap) and a fourth
model that outranks them (the cut tray), described by seven variables with six
writers and no shared authority. Two selections could look active at once, and
a reader could observe a change halfway applied. `docs/SELECTION-STATE.md` is the
analysis; this is the refactor it argues for.

- **`applySelection()` is the only writer.** It owns the four facts (values,
  pins, locked duration, loop arm), clamps once, and re-derives everything a
  reader can see on the way out. The six writers — mark, nudge, duration preset,
  unset, clear, and the playhead-follow ticks — all funnel through it.
- **The old globals are mirrors.** `_sliderStart`/`_sliderEnd`,
  `_mobStartSet`/`_mobEndSet`, `_mobActivePreset`, `_loopPlayback` and
  `_mobBrowse` are written only by `_selMirror()`, so no caller can assign one and
  leave the truth behind.
- **Highlights are derived, not remembered.** The Lines panel span and the active
  beat row are computed from the range, which kills the case where selecting by
  beat left a line glowing and vice versa.
- **Captions stop arming themselves forever.** A line tap still arms them, but an
  arm that came from a line is dropped when the selection stops being one; a
  toggle you pressed yourself sticks (`_captionsManual`).
- **Follow ticks are not selections.** They keep the loop armed and carry no
  source, so pressing play neither disarms nor re-attributes.
- **The tray re-derives on change**, so the first range flips the summary to
  "cut wins" immediately instead of on the next tick.

Verified by driving the live app in headless Chrome: preset lock keeps a 10s
window through a 6s nudge, `Set Start` past a pinned end drops the pin and says
so, arming loop tags the summary and any new mark clears it, a line tap arms
captions and a plain mark drops that arm while a manual toggle survives, and the
tray flips the summary to `cut wins` and back.

## 2026-12-10 · v1.6.1: a restart stops the encode instead of abandoning it

The roadmap item read "drain in-flight encodes, remove `.part` leftovers, exit
clean", and auditing it before building turned out to be the work: the drain and
the boot sweep already existed. Two gaps did not.

- **Cancelling a task does not stop ffmpeg.** `task.cancel()` raises
  `CancelledError` inside the `await`, which unwinds Python and leaves the child
  process encoding into its `.part` for the rest of the grace window. Live
  encodes are now registered in a module-level set, SIGKILLed first, and reaped
  before the loop closes — otherwise every later look at `returncode` reads
  `None` and the "killed 1 encode" line is a lie.
- **A poll for a dead job ran at 0% forever.** After a restart the job registry
  is empty, and the status endpoint read any missing key as "still starting", so
  the browser sat on a 2s poll loop that could never end. It now answers `done`
  with a reason when this process never accepted the filename, and keeps
  answering "starting" for one it did accept a moment ago — the task may not have
  run yet when the first poll lands.
- **New requests get a 503 while shutting down**, not an accepted-then-killed
  encode. Four tests: the working-file sweep and job marking, a real process
  killed through the shutdown path, the 503, and the unknown-vs-starting status
  distinction.
- **`deploy.sh` stops before removing.** `docker rm -f` is SIGKILL and skipped
  the whole hook, which made graceful shutdown dead code on the one path that
  matters most. It now sends SIGTERM with a 20s grace first.

Verified on the host: an encode started, `docker stop` mid-render, shutdown log
line printed, no `.part`/`.seg` left in the clips dir, no orphan ffmpeg after the
container came back.

## 2026-12-10 · v1.6.0: caption placement you can pick, and lines that stack in time

Two things were wrong with burned captions. The options were two toggles (white
or yellow, bottom or middle), and on fast dialogue the second line rendered
**above** the first instead of below it.

The stacking was not a font or a margin bug. `chunk_srt_for_social` enforced a
0.4s readability floor by moving a chunk's *start backwards* into the previous
chunk's time, and two-speaker SRTs (overlapping source entries) interleaved
their chunks outright. libass treats simultaneously-visible events as a
collision and stacks the later one upward, so the symptom was a line appearing
on top of the one before it. Timing is now sequential by construction:

- Word groups are paced inside their own entry: when the naive split would show
  a chunk for under 0.4s the entry is re-balanced into fewer, longer chunks
  (2 words + 1 word rather than three flashes), never borrowing the next line's
  time.
- A forward-only pass pushes any chunk that still collides by 0.02s. Chunks that
  merely touch are left alone, so word timing stays true to the speech.
- `tests/test_main.py::test_chunks_never_overlap` pins it across short entries,
  quick line-after-line dialogue and overlapping source entries.

The look is now presets instead of toggles, each one an ASS style the encoder
actually draws:

- **Position** — top / middle / lower (lower-third) / bottom
- **Size** — small (20) / medium (28, unchanged default) / large (38)
- **Colour** — white / yellow
- **Style** — outline (unchanged default) or box (`BorderStyle=3` panel)

Every row is a segmented control with 44px targets, and a live overlay on the
player shows the line at the current playhead in the exact placement, size and
colour the burn will use — the overlay scales text as `FontSize/288` of the
player height, which is how libass scales the ASS PlayRes, so "Large" is honest.

Both new options are in the filename-keyed clip cache (`-szlarge`, `-box`), so
changing the look re-renders rather than re-serving the previous render.
Verified on the host with a real burn: six frames across a dialogue sequence
show each chunk in sequence, none overlapping, and the four placements land at
20.8% / 38% / centre / 14% of frame height.

## 2026-12-10 · v1.5.1: the beat filter survives a refresh

A filter that resets on every reload is a filter you stop using, and this app is
reloaded constantly (a deploy, a phone waking up, a back-swipe that lands late).
The choice is now kept in `localStorage` under `scenester.beatFilter` and restored
before the first grid renders, so a refresh puts you back on the indexed
films rather than on the whole library.

- Storage is read and written inside `try`/`catch`: private mode or a browser with
  storage disabled falls back to All rather than throwing on boot.
- A stored value is only honoured if it is `ready` or `none`; anything else is All.
- On a cold start the filter button is painted immediately but the filtering waits
  for `/api/beats/jobs`, so a restored "With beats" does not flash "No indexed
  films match" while the id list is still unknown. The grid re-renders the moment
  it arrives.

## 2026-12-10 · v1.5.0: the library grid filters on the beat index

A large library with only some films indexed means "which of these can I edit by
beat" was a question you answered by scrolling and looking for badges. The
library header now carries three states: **All**, **With beats**, **No beats**.

- The set comes from `/api/beats/jobs`, which already returns every indexed id
  in one response for the card badges, so the filter costs no extra request and
  cannot disagree with the badges.
- The filter runs after the text search and re-sets the count, so the badge count and the
  matching cards always describe the same set.
- A scan finishing regroups the grid live, but only when the membership changed:
  the job poll runs every 5s and re-rendering a large grid on each tick would be
  absurd.
- The empty state explains the filter instead of saying "add media to your Plex
  library" while the library is full.
- 44px targets; under 768px the control takes its own full-width row.

Verified in headless Chrome against the live app: All showed the full library (indexed films badged), With
beats showed every indexed card badged, No beats showed the unindexed cards with no badges, All restored, and
three 107x44 targets on one 334px row at 390px wide.

## 2026-12-10 · v1.4.0: clips use the audio track Plex says, not whichever is first

A film with a dub lists the dub first. One dual-language film here
carries a dub at stream 0 and the original-language track at stream 1,
so `-map 0:a:0` exported that film with the dub, silently. The first
stream is an accident of muxing; Plex's `selected` marker is the intent.

- Metadata now carries `audio_tracks` (codec, channels, language, default,
  selected) and `audio_track`, resolved as selected, then default, then stream
  order. `POST /api/clip` takes an optional `audio_track` ordinal; out of range
  is a 400 instead of a silent fall back to track 0.
- The track joins the clip filename (`-a1`) for every track but the first, so a
  different track can never re-serve the previous render. Track 0 keeps the
  historical name, so clips already on disk stay valid.
- The editor shows a picker when a file has more than one track, and a note
  above the player when the chosen track is a codec no browser decodes (AC-3,
  E-AC-3, DTS, TrueHD). That is the actual answer to "why is the volume greyed
  out and why is there no sound": the preview streams the original bytes, and
  some films here are in that state.
- A source with no audio stream now maps `-an`. It used to map `0:a:0`, which
  makes ffmpeg exit with "matches no streams", so silent films never produced a
  clip at all.
- 167 tests (13 new): the default track, an explicit track, both rejections, the
  `-an` branch, and the filename variants.

## 2026-12-09 · v1.3.3: the quote index survives a restart

Line search parsed every subtitle in the library at boot: a large set of files scattered
across spinning disks, thousands of seeks, tens of seconds before the first
Lines search could answer. It now writes `/data/cache/quotes.json` and loads it
back, so a restart costs a file read instead of a library scan.

- Each film's cached entry carries the path, size and mtime of the subtitle it
  was parsed from, so a new or edited `.srt` re-parses that film and nothing
  else. The same rule as the beat index: a changed source invalidates, a corrupt
  or older-version cache is rebuilt rather than trusted, and the write is atomic
  so a killed boot cannot truncate it.
- Titles still come from the library listing, never the cache, so a renamed film
  does not answer to its old name.
- The build logs what it did, which is how the numbers were taken: films
  with subtitles cost 53.4s cold and 2.5s from a large library's 75 MB
  cache on the next boot. Seven tests cover reuse, invalidation, a corrupt
  cache, an old index version and a film leaving the library.

## 2026-12-09 · v1.3.2: two posters across on a phone

The library grid was two columns only below 480px, and `repeat(auto-fill,
minmax(200px, 1fr))` is unforgiving just above that: a layout viewport of about
485px (what a zoomed-out phone or an odd device reports) cannot fit two 200px
posters plus the gap, so the grid silently collapsed to one giant poster per
row. The column count is now explicit below 600px, which covers every phone
width and the band that used to fall through.

- Two columns at 360, 390, 412, 431, 485 and 500px; three at 768px; desktop
  still fills as before.
- Measured with a 412px iframe probe against the served CSS rather than by eye:
  cards 173px wide at 412, 147px at 360.

## 2026-12-09 · v1.3.1: a scan you can walk away from

Beat scans were always built on the server, but nothing said so: start one, go
back to the library, and the only evidence it was running lived in a page you
had left. And because scans are serialised, a second film waited at "0%"
looking stuck. This release makes the background work visible.

- **`GET /api/beats/jobs`** returns the ids that have a cached index plus the
  scans in flight with their progress. One call feeds the whole grid, so
  badging a large grid costs one request rather than one probe per title.
- **Badges on library cards.** An indexed film carries a mark, a scanning one
  shows its percentage and pulses, and a film waiting on the scan slot says
  `queued`. The grid polls every 5s only while something is running.
- **"Waiting behind another scan"** replaces a bare "0%" in the editor: one
  build runs at a time, and a queued film is not a stalled one.
- **Refresh on return.** Backing out of the editor re-reads the job list, so a
  scan that finished while you were elsewhere is already marked on the grid.

## 2026-12-08 · v1.3.0: the beat index

A cop drama has ~240 camera cuts in ten minutes and the only way to find one was
to drag the playhead and guess. That drag is the one precision gesture in the
app, and it is the gesture this owner is worst equipped to make. This release
turns the cuts into a grid of places you can tap.

- **Beats, not scenes.** Shots are grouped by colour change, dialogue pause and
  fade into 13-20 beats per ten minutes. The groups are honest "places" -- a
  living room stays one beat, the next location is the next beat -- and the
  contact-sheet review that established the naming is recorded in the roadmap.
- **One build per film, cached.** A single pass set over the source (cuts and
  fades in one decode, a 3 fps sample stream in another, the audio in a third)
  writes `beats/{media_id}.json` atomically under the existing cache mount. It
  is keyed by source size and mtime, so a re-encoded file rebuilds instead of
  serving stale beats, and the daily cache prune expires indexes nobody opened
  in two weeks.
- **Three granularities, no re-decode.** The index stores descriptors, not
  beats: fewer / default / more re-merge in memory, so switching is instant.
- **The panel** sits after Lines: 72px rows with the beat's first shot, its
  timecode, its length and the first line of dialogue. Tap a beat to seek there
  and mark both edges; tap `+` to append the whole beat to the cut tray. Rows
  tick when the cut already covers them.
- **Progress you can read.** The build reports a percentage from ffmpeg's own
  progress blocks, so the panel says "43%" instead of "busy" for the two
  minutes a film takes.
- **Three lean passes, not one wide one.** The first implementation split the
  video three ways inside a single ffmpeg; on a 1080p film it was killed by the
  container's 3 GB memory limit with ffmpeg at 2.7 GB RSS. Splitting the passes
  costs one extra decode and removes the buffering.
- **No new dependencies.** The prototype used PySceneDetect, OpenCV and numpy;
  the shipped version gets every signal from ffmpeg and does the grouping in
  plain Python, so the image gains no bytes.

## 2026-12-08 — v1.2.3: preview a cut before rendering

The tray listed the ranges as numbers. You could not hear where the cuts land
without spending a render on them, which is backwards for an edit.

- **"▶ Preview" plays the tray back to back** in the source player, skipping
  from one range to the next in the tray's order. No encode, no temp file, no
  server work: it is the same stream already loaded.
- **The button counts**: "⏸ 2/3" while playing, and the status line names the
  range on screen, so a five-range cut stays legible.
- **Editing cancels it.** Any tray change, an export, leaving the view, or
  opening another item stops the preview, because the queue would be stale.
- **The queue is copied at start**, so tapping `+` mid-playback cannot shift
  ranges underneath it.
- **The player scrolls into view** when a preview starts, since the tray sits
  below it.
- Preview does not burn captions; it is the edit being checked, not the render.
  Captions are confirmed by the export itself.

## 2026-12-08 — v1.2.2: tick lines into a cut from the editor

The basket covered a library-wide search. The place you actually watch is the
per-film Lines panel, and on a phone there is no shift key, so a run of
dialogue could not be selected at all.

- **Every line row has an add button** (44px, right-hand side). One tap adds
  that line to the cut; the row itself still sets the clip range, unchanged.
- **Consecutive taps merge.** Adding a line within 0.5s of a range in the cut
  extends that range instead of appending a second one, so five taps down a
  conversation is one clean range, not five cuts 200ms apart.
- **Ticked lines are visible.** Rows covered by the cut are shaded gold and
  their add button shows ✓. Removing a range in the tray unticks them.
- **The footer button** adds the current contiguous selection in one tap
  ("Add 5 lines to cut (12.3s)"), which is the desktop shift-click path.
- **Ceilings are checked on the result, not the request**, so a line that
  merely touches an existing range is never refused by the 12-range limit.
- Line rows are now `[line][add]` siblings: a nested `<button>` is invalid HTML
  and the parser hoists it out of the row.

## 2026-12-08 — v1.2.1: tick lines into a cut

Lines mode could find a moment by its dialogue; it still could not collect
several. Now every result carries a mark button, and a ticked set opens
directly as a cut.

- **Mark button per result.** A 40px circle in the card corner adds or removes
  that line. The card body still opens the editor at that line, so marking and
  jumping stay separate actions.
- **The basket outlives the query.** Search "coffee", tick two, search "the
  rain", tick one; the bar keeps the running count and duration.
- **One cut is one title.** Ticking a line from a different film starts a fresh
  basket and says so, rather than silently mixing two sources into one file.
- **Opening a basket sorts by timestamp and merges touching lines** (gap under
  0.5s). Three consecutive ticks are one beat, not three cuts 200ms apart, and
  chronological order is what a line-based cut wants.
- **Limits are checked before the editor opens**, with the same 300s / 12-range
  numbers the backend enforces.
- **Fixed bar** with the count, total, Clear, and "Open as cut", which lands in
  the editor with the tray already populated, one tap from "Make cut (N)".

## 2026-12-08 — v1.2.0: multi-range cuts

Scenester could only ever produce one moment. Any edit that needed two scenes
meant two files and an outside program, which is the exact gap a clip tool
should not have.

- **Cuts.** `POST /api/clip` now accepts an ordered `ranges` list and stitches
  the pieces into ONE file, in the order given. `start_sec`/`end_sec` still work
  unchanged, so nothing that already talked to the API had to change.
- **Each range is encoded through the existing single-clip path**, so captions
  are sliced and re-timed per segment, the VAAPI tiers and their libx264
  fallback apply per segment, and vertical/caption options behave identically.
- **Concat is verified, not assumed.** The segments are joined with the concat
  demuxer and a stream copy; if the total duration does not match the sum of the
  parts (a segment falling back to libx264 changes the SPS mid-list), it
  re-encodes rather than serving a truncated file.
- **The filename carries the edit.** A cut is named off the overall span plus a
  digest of the exact selection (`..._10.0-33.0-cut2-93f21a0c.mp4`), because the
  clip cache is keyed on the filename and two different cuts of the same span
  must never collide.
- **Limits:** 12 ranges, 300s total, GIF is single-range only. Each segment is a
  full re-encode on a 4-core host, so the ceilings are part of the feature.
- **UI:** a cut tray in the editor. Mark a range, tap "+ Add current range",
  repeat, then the download button becomes "Make cut (N)". Rows are removable
  individually (44px targets, no drag), the running total is shown, and the tray
  resets when you open a different item.
- **Working files are hidden.** In-flight segments are dot-prefixed and the
  gallery skips dot-names, so a half-finished cut never appears as a clip.
- 13 tests in `tests/test_cut.py` cover naming, dispatch, clamping and every
  rejection path.

## 2026-11-11 — v1.1.0: README rebuilt around a scan, compose file, demo loop

The repo worked; it read like a working tree. This pass was about what a
stranger sees in the first ninety seconds, without changing behaviour.

- **README rebuilt** in the order a reader consumes it: pitch, demo loop,
  what it does, mermaid architecture diagram, design decisions (each with the
  failure that motivated it), a measured-numbers table, an honest limitations
  list, one-command setup, configuration table, security posture.
- **The demo loop is generated, not hand-recorded.** `scripts/record_demo.py`
  drives a real instance in headless Chrome over the DevTools Protocol, clicks
  the app's own buttons, and captures frames for ffmpeg. Re-shooting it is one
  command against any instance, so the GIF cannot quietly go stale.
- **`docker-compose.yml` ships.** The README used to say "add this to your
  compose file" and hand over a `docker run` block. It now hands over the file:
  loopback-only port, resource limits, `PUID`/`PGID`/`RENDER_GID`, optional
  VAAPI device, and `docker compose config` verified.
- **`CHANGELOG.md` is tracked.** It was gitignored as a working file, which hid
  four months of real bug narratives — the most legible evidence in the repo —
  from anyone reading it.
- **"Proudly vibecoded with Deepseek" moved** from the second line of the README
  to a "How this was built" section at the bottom. Same disclosure, better
  sequencing: the tool first, the tooling second.
- **Working docs moved to `docs/`** (audits, plans); `ROADMAP.md` at the root
  carries what is next, phased by what it buys rather than by technology.
- **Runtime version** in `/healthz` and `/api/auth/status`, so a bug report can
  name a build.

Verified: 94 tests, CI green, image published to `ghcr.io/vacuumboots/scenester`
for `v1.0.0`, and the compose file validated with `docker compose config`.

## 2026-11-10 — v1.1.0: unprivileged container, no published port, access gate

The API had no credential of its own and the container published 8096 on every
interface, so anything on the LAN could stream the whole library, delete clips
and occupy both encode slots. Neither is true now, and none of it needed the
reverse proxy to change its shape.

- **No published port.** Caddy dials `scenester:8096` over `hms_media_net`
  instead of `host.docker.internal:8096`. The route was switched and verified
  *before* the port was removed, so there was no outage, and every neighbouring
  route was re-checked afterwards. `deploy.sh` now warns if a host port
  reappears or if Caddy can no longer reach the container by name.
- **Unprivileged.** The image creates uid 1000 and runs as it, with
  `--cap-drop=ALL --security-opt=no-new-privileges` and the render gid added.
  `h264_vaapi` was re-confirmed from inside the container, and a 12s clip
  encoded in 3.21s (3.7x realtime), colour-checked at three timestamps.
  A side effect worth having: clips, cache and the Plex token now land on the
  host owned by the host user instead of root.
- **Access gate.** `SCENESTER_ACCESS_TOKEN`, compared with
  `hmac.compare_digest`, accepted as `X-Scenester-Token` (scripts) or an
  HttpOnly cookie set once by `POST /api/auth/unlock` (browser). The cookie is
  a digest of the secret rather than the secret, so rotating the token
  invalidates every issued cookie. Unset still means open, which keeps a plain
  `docker run` working and lets the tests exercise both states.
- **PIN binding.** Plex PINs are bound to the client that created them with a
  nonce cookie. Before this, any reachable client could start a PIN, approve it
  with its own Plex account and overwrite the stored token — "login" was a
  takeover.
- **Pinned build inputs.** Both base images by digest, ffmpeg and libva by
  version, and a hashed `requirements.lock.txt` installed with
  `--require-hashes`. The VAAPI green-frame fix depends on filter-graph
  negotiation in a particular ffmpeg build, so the input that bug lives in is
  no longer free to drift.
- **`docker-compose.yml`** ships: one command, loopback-only port, resource
  limits, matching uid/render-gid handling.
- **Tests: 94 passing** (14 new) covering the gate in both states, token
  rotation, the PIN binding, a forged PIN cookie, and the `SCENESTER_*` /
  `CLIPARR_*` precedence promise that had no test behind it.
- **CI:** the image smoke test now chowns its bind mounts. GitHub runners are
  uid 1001 and the container is 1000, so `/data` was unwritable, `/healthz`
  correctly reported unhealthy and CI failed a good build.

Verified through Caddy in a real browser: locked state shown, wrong token
refused with a message, right token loads the library.

## 2026-11-08 — Renamed to Scenester, everywhere

The product has been called Scenester since the second rebrand, but the
plumbing still said `cliparr`. Everything a human types or reads now matches
the name; the GitHub repo and ghcr package were already `scenester`.

- Container and image: `cliparr` → `scenester` (`deploy.sh` retires an old
  `cliparr` container automatically, since it holds port 8096).
- Repo dir: `~/Git/cliparr` → `~/Git/scenester`; bind mounts
  `/opt/hms-docker/apps/cliparr/{clips,data}` → `.../scenester/...`
  (clips and cache moved, nothing regenerated).
- Env vars: `CLIPARR_*` → `SCENESTER_*`. The old names are still read as a
  fallback, so an existing container definition or cron job does not silently
  fall back to defaults.
- URL: `/cliparr/` → `/scenester/`. `/cliparr/*` 308-redirects to the new path
  (query dropped in the redirect), so old bookmarks open. The installed PWA
  needs one re-install for its new scope.
- Homepage tile, wiki and the `scenester` skill updated.

## 2026-11-08 — Fix: caption exports reused a stale clip + clipped chapters stretched the runtime

Two bugs behind one report ("subtitles aren't burnt and the file is 19
minutes long" for a 78.4s clip at 2:26:47):

- **Clip cache keyed only on (media, start, end).** Toggling *Burn
  subtitles* after exporting the same range returned `{"status":"ready"}`
  for the captionless file already on disk, so the captions never
  appeared. The filename now carries the render options —
  `…_8807.9-8886.3-cap3.mp4` for three-word chunks, `-v` for the 9:16 crop,
  plus `-middle` / `-yellow` when those differ from the defaults. Plain
  clips keep their historical names.
- **Source chapters were copied into the clip.** ffmpeg preserves chapter
  timestamps, so a 78s clip carried a chapter track ending at 1182.6s and
  players reported ~19:42. The clip command now passes
  `-map_chapters -1`.

Verified on `Possible Love (2026)` 8807.9-8886.3: output duration 78.41s,
no data/chapter stream, caption frame at t=3s reads "ONE THING THEN.".

## 2026-08-20 — Fix: video permanently dimmed by the loading-overlay scrim (v=70)

The `#frame-preview` loading/error wrapper carried a 60% black background
(`rgba(0,0,0,0.6)`) and stayed visible over the playing video — every
preview rendered at ~40% brightness vs Plex/VLC. The scrim now lives on
the loading/error message cards only; the wrapper is transparent while
the video plays. Verified: browser frame luminance 101.7 vs 107.3 in the
source (was ~43 before the fix).

## 2026-08-20 — No-scroll desktop editor (v=67) + ±1s fine-tune (v=68)

From live-user feedback on a 4K@125% screen: the v=66 editor pushed the
controls below the fold. The whole editor now fits the viewport without
scrolling on desktop:

- **Removed "← Library"** — the Scenester header wordmark already goes
  home; the detail header is now a single row: title with
  year · movie · runtime inline after it (· separators).
- **Film strip toggle is full-width** — same height, now spans the whole
  player; the "click a frame to jump the playhead" hint text is gone.
- **Dropped the "Position" and "Clip range" section labels** — "Frame at
  0:00" sits directly under the video, Set Start/Set End moved up.
- **One mark row**: Loop · Set Start · Set End · Download (2×2 on
  phones). Download label renamed from "Set Clip", keeps the
  "⚠ Set a clip range" disabled hint.
- **Collapsed control row**: Fine tune · Duration · Export options ·
  Lines as one line of chips. On desktop each opens as an overlay
  dropdown spanning the FULL row width (v=69); on phones they expand
  in-flow. Duration presets moved into the Duration chip.
- **Player hugs the video**: the player-card width is capped to the
  16:9 of the available height (instead of a max-height on the video),
  so there are no letterbox bars inside a stretched black card and the
  whole editor fits 1080p and 4K@125% with zero scroll.
- **±1s fine-tune nudges** (v=68): Start and End rows now run
  −30s −10s −5s −1s −1f +1f +1s +5s +10s +30s.
- Mobile fine-tune no longer auto-opens on load — all four chips stay
  collapsed 2×2.
- **Removed the "Set Start and End to define the clip" hint** (v=69) —
  the range summary line is empty until a range exists.

## 2026-08-17 — Frontend redesign: widen canvas + control polish (v=65→66)

Follow-up on the v=64 redesign from live-user feedback on a 4K@125% screen:

- **Canvas widened 1800 → 2560px cap** (`min(100% - 32px, 2560px)`) — at
  4K@125% the editor column grew from ~58% to ~83% of the viewport,
  killing the dead side margins; 1440p/1080p go effectively full-width.
  Fine-tune START/END columns capped at 1200px so nudge buttons stay
  compact on the wider canvas.
- **Player hugs the movie's native aspect ratio** once metadata loads
  (16:9 placeholder before) — widescreen films fill the full player width
  instead of letterboxing inside a fixed 16:9 box (the "center third"
  symptom on 4K).
- **Format dropdown → MP4 | GIF segmented control** (`setFormat()`), same
  gold-active style as the duration presets.
- **Unified segmented-control look** for search mode (Titles/Lines),
  duration presets, and format — solid gold active segment, unmistakable
  selection. (The v=64 CSS rewrite had accidentally dropped the
  `.search-mode`/`.quote-*` styles entirely; restored here.)
- Header search row now wraps on ~500–767px so the sort select stops
  overflowing (pre-existing edge).
- Cache-bust v=65, v=66.

## 2026-08-17 — Frontend redesign: full-width video-first editor

Presentation-only overhaul of the clip editor — no backend or API changes,
no new dependencies (vanilla CSS/flex/grid, same JS handlers).

- **Wide desktop canvas** — `main` is now `min(100% - 32px, 1800px)` instead
  of the old 1400px column; on 4K the page is a centered 1800px workspace,
  not a floating 1080p webpage.
- **Video is the centerpiece** — the player spans the full content width
  (`aspect-ratio: 16/9`, viewport-height cap so it never dominates a short
  laptop screen). The 480px/80vh height caps that kept it a small window
  are gone.
- **Player card + attached timeline** — the video and thumbnail strip now
  share one black surface (timeline bar with film-strip toggle + "click a
  frame" hint). Thumbnails are bigger on desktop (140px) and on mobile
  (96px, scroll-don't-shrink), and the thumbnail nearest the playhead gets
  a white "current position" ring (gold stays = selected range).
- **Compact detail header** — "← Library" is navigation-styled, the title
  is prominent, metadata secondary; the old padded `target-card` is gone.
- **Controls grouped by workflow** — labelled sections: Position (frame-at
  readout, skip nav, range overview), Clip range (Set Start / Set End +
  live "00:12 → 00:38 · 26.0s" summary + IN/OUT snaps + unset), Duration
  (segmented control: Free | 5s | 10s | 15s | 45s | 60s), Fine-tune
  (START | END nudge rows side by side on desktop), Lines + Export options
  side by side on desktop, then Loop + Set Clip.
- **Primary action hierarchy** — "Set Clip" (renamed from "Download Clip")
  is the gold CTA, disabled with "⚠ Set a clip range" until a range exists;
  Loop is secondary.
- **Transcript panel** — bounded height (300px desktop / 35vh mobile) with
  its own scroll; page height no longer grows with line count.
- Loading/error states now overlay the player instead of sitting below it.
- Cache-bust v=64.

## 2026-08-15 — Rebrand: Cutarr → Scenester

Second rebrand (Cliparr → Cutarr → Scenester). Brand strings updated across
README, frontend (title, manifest, PWA cache, wordmark "Scene·ster"), backend
(FastAPI title, `X-Plex-Product`, clip metadata comment), tests, and docs.
GitHub repo renamed `vacuumboots/cutarr` → `vacuumboots/scenester` (GHCR image
follows automatically). Live deploy names intentionally unchanged: container
`cliparr`, Caddy `/cliparr/`, `CLIPARR_*` env vars, repo dir `~/Git/cliparr`.
Cache-bust v=57.

## 2026-08-12 — Phase 5: robustness polish (codebase-audit cleanup)

Small hardening pass — no visual changes; behavior changes are limited to the
fixes described:

- **`clip_jobs` pruning** — completed jobs older than 1 hour are dropped on
  each new clip request, keeping the in-memory dict bounded over a
  long-running server.
- **Exception cage** — `_run_ffmpeg_clip` wraps the ffmpeg run; an unexpected
  failure now marks the job done-with-error so the client's poll terminates
  instead of timing out.
- **Token file permissions** — the persisted Plex token (and client id) are
  written `0600`.
- **Configurable path prefix** — `PLEX_MEDIA_SRC` / `PLEX_MEDIA_DST` env vars
  replace the hardcoded `/data/media` → `/media` mapping.
- **Minor JS cleanups** — removed the dead `result.duration` branch; the
  service worker's API path is now network-only; the Space shortcut no longer
  fights a focused button.

Tests: 39 (4 new — prune, exception cage, configurable prefix, token perms).
Cache-bust v=49.

## 2026-08-12 — Phase 4: tests, CI, and local dev (codebase-audit cleanup)

Adds the missing engineering scaffolding — no behavior or visual changes:

- **pytest suite** — `tests/test_main.py` + `tests/test_plex.py` (35 tests)
  characterize the pure helpers: clip naming (`_slugify`, `_clip_basename`),
  subtitle parsing (`parse_srt`, `chunk_srt_for_social`), SRT timestamps
  (`_srt_timestamp`/`_fmt_srt_timestamp`), the video MIME map (`_video_mime`),
  Plex path translation (`_translate_path`), and subtitle discovery
  (`_find_subtitle_path`).
- **CI (GitHub Actions)** — `.github/workflows/ci.yml`: a Python 3.12 pytest
  job plus a `node --check` syntax gate on the frontend JS.
- **Local dev** — `STATIC_DIR` now resolves via `CLIPARR_STATIC_DIR`, else the
  container layout, else the repo `frontend/` dir, so `uvicorn main:app
  --app-dir backend` serves the SPA with no build step. README gains a
  "Development" section.

Characterization note: an episode with no `show_title` names its clip
`unknown_...` (because `_slugify("")` returns "unknown") — locked in by a test
and left as-is, since fixing it is a behavior change.

## 2026-08-12 — Revisions: free preset, playhead-only strip, scroll-to-top (v=47)
Follow-up from user testing:
- **"Free" preset is the default** — a chip in the preset row (active on open)
  with NEITHER start nor end pre-selected. The range starts empty, the middle
  counter reads "free", and download shows "⚠ Set a clip range" until both
  edges are marked. In free mode Set Start marks only the start (the end rides
  the playhead); a duration preset still auto-sets end = start + N in one tap.
- **Film strip is navigation-only** — removed long-press-to-end; a tap/click
  now moves the playhead to that frame (it does NOT mark an edge). Edges are
  set only via the Set Start/Set End buttons. Removed the strip hint text (no
  instructions needed).
- **Navigation** — clicking the "Cliparr" header or "← Back to Library" always
  scrolls to the top of the library.
Cache-bust v=47.

## 2026-08-12 — Polish pass: free-length clips, 30s skips, banner dismiss (v=44)
Small follow-up adjustments to the unified mark-from-playhead editor:
- **Double-download fixed** — the download button fired `downloadClip()` twice
  per click (HTML `onclick="mobDownload()"` AND an `addEventListener` in
  `init()`). Removed the listener; `mobDownload()` is the single trigger.
- **Header is just "Cliparr"** — dropped the "plex clip maker" tagline and the
  dev-only "JS ✓" load marker.
- **Default clip length is now "free"** — X.com lifted its 140s cap, so the
  139s default is gone. Opening a movie selects the FULL length, and the middle
  duration counter reflects the real range. Removed the 139s preset chip.
  *(Superseded by v=47 — the default is now an empty "free" range with neither
  edge selected, not the full length.)*
- **30s skips** — ⏮/⏭ buttons join the ⏪/⏩ 10s playhead jumps.
- **Now-playing banner is dismissible** — ✕ button hides it; it stays hidden
  until the paused session ends.
- **Film strip on mobile** — removed the desktop-only gate; the 🗂 toggle moved
  into the shared editor. Dropped the stale "drag to slide range" hint.
- **Desktop cleanup under the player** — removed Clip/Full, mute, S/M/L size,
  and "jump to" (redundant/broken) plus their JS; the "Frame at" readout moved
  down into the clip selection so it shows on both viewports.
Net −171 lines across index.html / app.js / mobile.js / style.css; cache-bust v=44.

## 2026-08-12 — Desktop selection de-clutter (v=43)
Collapsed desktop clip selection onto the validated mobile mark-from-playhead
model. Deleted the redundant desktop surfaces — interactive range bar + zoom +
overview, the micro-scrubbers, the old Mark Start/End buttons, the preset-lock
model, and the editable start/end time inputs. The mobile.js editor is now the
SINGLE selection editor on both viewports; desktop gets a responsive layout,
progressive disclosure (a "✂ Fine-tune" collapsible that stays closed until an
edge is marked), and keyboard shortcuts I / O / Space. The film strip is now
opt-in (🗂 toggle, hidden by default — no server frame extraction until asked).
Net −1275 lines across index.html / app.js / mobile.js / style.css. The review
pass re-pointed the shared `dom.*` refs at the unified `#mob-*` elements to
fix three cross-file breaks (download early-return, dead progress display,
captions option never shown). Headless Firefox verified desktop (1280px) and
mobile (390px): old surfaces absent, new editor present, fine-tune disclosure +
strip toggle + download state + keyboard all green, zero console errors.

## 2026-08-10 — Fix pure-green clips on captions/vertical path (backend-only)
Clips with burned-in captions (or vertical crop) could come out in shades
of green. Cause: the i965 driver's `hwdownload` returns a corrupt NV12
surface, and the following `format=nv12` filter was a no-op — the broken
layout survived into the h264_vaapi encode (measured on Tokyo Sonata:
R=0 G=194 B=0 vs the libx264 reference 53/49/43). Fix: one word,
`hwdownload,format=yuv420p,...` forces a real swscale conversion that
repairs the surface before CPU filters. Plain clips (Tier 1, all-GPU)
were never affected. Fixed output matches the libx264 reference exactly.
No frontend change — cache-bust stays v=42.

## 2026-08-07 — Visible snapshot loading feedback (v=42, commit 8f925f0)
Mobile IN/OUT frame snapshots (v=41) showed only a 0.45 opacity fade while
the server-side ffmpeg extraction ran — 2.5-3s+ per frame on this host,
two in parallel after Set Start. On a phone the taps read as dead/broken.
Added a pulsing "loading frame…" overlay (CSS-only, `.mob-snap-loading::after`)
so the tap is visibly accepted while the frame renders. Cache-bust v=42.
Verified headless E2E: real stream, real seeks, marks pin, both snapshots
render, tap-thumbnail jumps playhead, nudge/preset refresh, unset hides,
download enabled, zero console errors — on both `:8096` and `/cliparr/`.

## 2026-08-05 — GPU-accelerated clipping via VAAPI (v=37, commits 9de90b8 + 3872f7b)
User asked to "go as hard as you can on limited resources" — the host is an
i5-4278U (Haswell, 4 threads, 7.6GB RAM) with a working i965 VAAPI driver.
Benchmarked on real 1080p x264: libx264 fast crf20 = 111s per 60s clip;
full VAAPI = 16.5s (6.7x), vertical 33.9s, captions 30.6s, CPU-decode+HW-
encode 19.4s. RAM 506MB → 108MB. In-container E2E: plain 60s clip **10.7s
(10.4x)**, vertical 12.5s.
- **Tier 1** (h264/mpeg2/vc1): `-hwaccel vaapi -hwaccel_output_format vaapi`
  + `scale_vaapi=1920:-2` + `h264_vaapi` — all on GPU, zero round-trips.
- **Tier 2** (hevc/vp9/av1): CPU decode (Haswell can't HW-decode these) +
  `hwupload` + `h264_vaapi`.
- **Tier 3** (fallback): libx264 — when `/dev/dri` absent or a VAAPI run
  fails (auto-retry, clip never silently breaks).
- Quality: `-global_quality 23` (ICQ) ≈ crf20 bitrate. Haswell encodes
  H264 **Main profile** (no High — fine for social/X).
- `_build_clip_cmd()` builds the ffmpeg list; `_probe_video_codec()` via
  ffprobe picks the tier; `CLIPARR_DISABLE_VAAPI=1` forces legacy.
- Dockerfile: `i965-va-driver libva-drm2`. Deploy: `--device /dev/dri/renderD128`.
- Removed dead `ffmpeg` import + `ffmpeg-python` dep (replaced by raw
  commands). PITFALL: the raw command list must start with `"ffmpeg"` —
  the old lib prepended it; omitting it makes create_subprocess_exec try
  to exec `-init_hw_device` → FileNotFoundError swallowed by create_task.
- Docs: HANDOFF + this entry + skill `references/vaapi-clipping.md`.

## 2026-08-05 — PWA installable (v=36, commit 7fd2d50)
The PWA scaffolding existed but was broken: sw.js lived in `/static/` so
its scope was `/static/` — it could never control the page (no offline
shell, no standalone install). Manifest/sw hardcoded `/cliparr/` paths
that 404 at the direct `:8096` URL (install fails entirely there).
- `frontend/sw.js` + `frontend/manifest.json` moved out of `static/`;
  backend routes `/sw.js` and `/manifest.json` at app root.
- Manifest: `start_url`/`scope` are `.` (relative — resolve to `/cliparr/`
  under Caddy, `/` direct), `purpose: "any maskable"` icons, `id` field.
- sw.js: shell paths derived from `self.registration.scope` (never
  hardcode the prefix), `skipWaiting()` + `clients.claim()` for instant
  updates, cache bumped to `cliparr-v3`.
- index.html: manifest link + SW registration root-relative.
- Verified headless: SW active at `/sw.js` scope `/`, controller claims
  page, manifest standalone + 2 resolvable icons, library still renders.

## 2026-08-05 — Mobile: Mark-From-Playhead rewrite + unset/options/nudges/history (v=32→35)

### v=32 — Mark-From-Playhead rewrite (commit 31fc7d6)
The user rejected the 7-iteration mobile state machine (1077-line mobile.js:
phases, zoom, armed edges, micro-scrubbers, lock buttons) as unusable and
chose a from-scratch rebuild. **Native video controls are the only scrubber;
two huge Set Start / Set End buttons mark `vid.currentTime`. Range follows
the playhead while browsing, anchors when marked.** mobile.js 1077 → ~310
lines, ES5, writes desktop globals directly (no parallel mobile state).
- Deleted: `_mobPhase`, `_mobZoomed`, `_mobArmed`, `_mobViewMin/Max`,
  `_mobPresetDuration`, `_mobMicroDragging`, `mobToggleZoom`,
  `mobLockPhase`, all `.mob-timeline*`/`.mob-micro*` CSS.
- app.js needed ZERO changes (its only mobile hooks are
  `initMobileDetail(item)` / `destroyMobileDetail()`).
- Review fixes: loop-button label needs a `play` listener (async playClip);
  preset-in-browse anchors start to playhead first.

### v=33 — Unset Start/End + options visibility (commit 70fb5e7)
- ✕ Unset Start / ✕ Unset End buttons: per-edge flags `_mobStartSet` /
  `_mobEndSet`; `_mobBrowse` now derived via `_mobSyncBrowse()`. Unsetting
  an edge makes it ride the playhead again; the other stays pinned.
- Follow driver has FOUR modes: browse / end-rides / start-rides / anchored.
- Fixed mobile options unreachable: app.js looked up `"mobile-options"`,
  element ID is `mob-options` (one-line fix) + removed inline
  `display:none` on `#mob-options`. Captions/vertical checkboxes now work
  on mobile.

### Redundancy sweep (commit b249a09)
Removed rewrite fallout: dead `clip-progress-mob*` writes in
`downloadClip()`/`pollClipStatus()`, dead `btn-mark-start-mob` /
`btn-mark-end-mob` flashes, uncalled `nudgeFrame()` and `mobilePreset()`
(+ removed `.mobile-preset-btn` ref), consolidated `_mobOnPause`/`_mobOnPlay`
into `_mobOnPlayPause()`.

### v=34 — 8-step nudge rows (commit acfb495)
Each Start/End row: −30s −10s −5s −1f +1f +5s +10s +30s (was 4 steps).
Pure HTML+CSS — `mobNudgeStart/End(delta)` already took arbitrary deltas.
`.mob-ft-row` is now a 4-column grid (label spans full width, buttons wrap
2 lines) so every button keeps ≥44px fat-thumb targets.

### v=35 — SPA history: back-swipe stays in-app (commit 08beac9)
Cliparr had zero history integration — edge-swipe-back/back-button popped
the ONE real browser entry and left the site. Now: seeded home entries +
pushed detail entries + popstate absorb (push fresh home after every back).
`goHome()`/`goBack()` route through `history.back()` when on detail.
`selectItem()` nav-counter guard stops in-flight fetches yanking the user
back. CSS: `overscroll-behavior: none` on html/body + `contain` on
`.mob-sheet` (no pull-to-refresh reload).

### Misc
- Assets cache-busted to v=35. Deployed.
- Full design spec captured in the project's development notes.

## 2026-08-04 — Mobile selection overhaul (Follow & Pin → Two-Stage Zoom)

### Follow & Pin (commit 07d8b5c)
- **Range follows playhead everywhere**: `_mobOnTimeUpdate` (was a no-op) now slides the clip window to stay centered on the playhead during playback AND native-scrubber seeks (`seeked` listener). Follow/manual modes: any direct manipulation parks the window; browsing outside it re-engages follow.
- **Tap-to-arm edges**: quick tap on a thumb arms it — the edge rides the playhead live; tap again to pin. Tap gold fill centers the window. Tap-vs-drag threshold 10px/400ms. Armed thumb pulses gold.
- **🔁 Loop preview button**: reuses desktop `playClip()` machinery (syncs `_sliderStart/_sliderEnd` first); parks the window so looped playback can't fight pinned edges.
- **Cleanup**: removed 4 dead app.js mobile-sync helpers (`_setMobileStatus`, `_updateMobileTimes`, `_updateMobileRangeBar`, `_updateMobileDownloadBtn`) + 11 call sites — they referenced HTML IDs removed in the bottom-sheet redesign.

### Two-stage zoom v1 (commit e421928)
- View-relative timeline mapping (`_mobViewRange`), 10-min zoom, scrub-drag, playhead line on mobile timeline, 🔍/⤺ Full zoom toggle.

### Rethink — "Neighborhood First, Then In/Out" (commit 54478db)
User feedback: video buffered more, adjusting start/end seemed to change the whole clip time, stages felt entangled. Fixes:
- **Frozen view**: `_mobViewMin/Max` stored once at zoom-in, never re-derived from the clip window (the view-moving bug). Invariant: only `_mobSetViewFrozen()` writes them while zoomed.
- **Stage 1 = bracket**: fixed 600s neighborhood window on the full-movie timeline; follows playhead; fill-drag/skip slide it; thumbs + fine-tune hidden; "STEP 1/2 — pick your 10 minutes" label.
- **Stage 2 = two-phase**: clip centers in the frozen view; tap START thumb (END dims) → scrub to in-point → tap to lock; then END. Tap bar = seek; drag empty = scrub; skip nudges playhead only. "STEP 2/2" instruction label per phase.
- **Debounced seeks**: `_mobSeekTo` 40ms trailing debounce + `_mobFlushSeek` on touchend (fires final position) — fixes the byte-range seek storm on 3h movies.

### Tap fixes (commit 58e8ec5)
- Stage-2 fill-tap now seeks the playhead (was re-centering the whole window — both edges jumped).
- 10px jitter-gate in touchmove so phone-tap wobble stays a tap (arm/seek), not a drag.

### Misc
- Assets cache-busted to v=21. Deployed. Rethink + tap fixes await real-phone verification.

## 2026-07-26 — Plex OAuth Login

### OAuth PIN flow
- **Backend**: New auth routes (`/api/auth/pin`, `/api/auth/status`, `/api/auth/logout`)
- **Backend**: Token management — persists OAuth token to `/data/plex_token.json`
- **Backend**: `PLEX_TOKEN` env var still works as fallback; OAuth is optional
- **Frontend**: Login overlay with "Connect to Plex" button
- **Frontend**: PIN code display + plex.tv/link link + auto-polling for approval
- **Frontend**: If already authenticated (env var or persisted token), login is skipped entirely
- **Dockerfile**: `/data` dir added for token persistence (mount as volume)

### Misc
- `.venv/` added to `.gitignore`
- `.env.example` updated with OAuth instructions

## 2026-07-25 — Dead Proxy Cleanup + 1080p Preference (Session 3)

### Removed proxy generation (replaced by direct media streaming)
- **Backend**: Removed `_run_ffmpeg_proxy()`, `proxy_jobs` dict, 3 `/api/proxy/*` routes (POST start, GET status, GET stream)
  - Direct media streaming via `/api/media/{id}/stream` with HTTP byte-range seeking replaced proxy entirely
  - Removed `PROXY_DIR` and its mkdir
- **Frontend**: Removed `.proxy-controls` and `.proxy-info` CSS blocks (~65 lines)
- **Frontend**: Renamed `state.proxyDuration` → `state.mediaDuration` everywhere (18 occurrences)

### 1080p version preference
- `_translate_path()` now prefers 1080p (height <= 1080) Media parts when both 4K and 1080p exist
  - Collects all candidates with heights, picks first with 720 <= height <= 1080
  - Falls back to any height for 4K-only content

### Already working, now documented
- **Stay on movie after download**: `downloadClip()` preserves `_sliderStart`/`_sliderEnd`, re-enables button immediately. Detail view stays open. Already works — no code change needed.
- **`-map 0:a:0`**: First audio track only mapping was already in `_run_ffmpeg_clip()` (line 366).

### Updated roadmap
- [x] Background-safe proxy polling → **Moot** (proxy removed entirely, no polling needed)
- [x] Stay on movie after download
- [x] 1080p version preference
- [x] `-map 0:a:0` for first audio track only
- [x] Overlay scrubber handles on video → **Draggable range bar handles**
- [ ] Streamable upload — one-click upload clips to Streamable for X/Twitter sharing
- [ ] Plex OAuth login — OAuth pin flow instead of hardcoded token
- [x] Metadata embedding — embed title, season, episode, username into clip MP4 metadata

### Metadata embedding in clips
- `_run_ffmpeg_clip()` now accepts a `meta` dict from Plex metadata
- Injects `-metadata` args before the output file in the ffmpeg command
- Movies: `title`, `date` (year), `comment=Clipped with Cliparr`
- Episodes: `show` (Show - Episode), `show`, `season_number`, `episode_id`, `comment`
- Verified: "Ghost in the Shell" clip shows title, date=2015, comment in ffprobe

### Draggable range bar handles
- **CSS**: Range bar markers now interactive (16x28px, grab cursor, glow on hover)
  - Removed `pointer-events: none`, added `cursor: grab` / `cursor: grabbing`
  - `.dragging` class suppresses transitions for smooth movement
  - Bar itself clickable — snaps nearest handle to click position
- **JS**: `initRangeBarHandles()` + `initRangeBarDragGlobal()`
  - Drag start handle → seeks video to new position in real time
  - Drag end handle → updates range, no video seek
  - Click bar → snaps nearest handle and initiates drag
  - Live status text during drag: "Range: 0:45 – 1:23 (38s)"
  - Reset to "Ready" on mouseup

## 2026-07-24 — Clip Progress Bar (Session 2)

### Async Clip Generation + Progress Bar
- **Backend**: Clip generation is now async (fire-and-forget like proxy)
  - `POST /api/clip` returns immediately with `{status, filename, duration}`
  - New `_run_ffmpeg_clip()` function runs ffmpeg in background asyncio task
  - `GET /api/clip/status/{filename}` now includes `eta_seconds`
  - Idempotent: returns `"ready"` if clip already exists, `"generating"` if running
- **Frontend**: Real-time progress bar for clip encoding
  - New `#clip-progress` UI with progress bar + ETA text
  - `downloadClip()` now: start → poll every 2s → auto-download on completion
  - `pollClipStatus()` shows live percentage + ETA (e.g., "Encoding clip... 67% (ETA 20s)")
- **Verified**: 30s clip encoded in ~20s, progress tracked 0-100%, download at 200 OK through Caddy

### Proxy Range Info + Regenerate
- **Problem**: After proxy loads, no way to see what range you're previewing or regenerate from a different offset without going back to library
- **Solution**: New proxy info bar above the video showing "Preview: 0:00–10:00 of 2:27:00"
  - Regenerate input + button: type a new start minute, click Regenerate → re-encodes proxy from that offset
  - Backend: `POST /api/proxy/{id}` now accepts `?force=true` to bypass cache and regenerate
  - Range sliders default to proxy start offset, not always 0
- **Verified**: Force regenerate from start_min=2 correctly started new generation, stream serves at 200 OK

## 2026-07-23 — Initial Build (Session 1)

### Core Infrastructure
- Dockerfile: two-stage build (alpine frontend copy + python:3.12-slim with ffmpeg)
- FastAPI backend with uvicorn, httpx for Plex communication
- Vanilla HTML/CSS/JS frontend — no frameworks
- Container running on hms_media_net, port 8096

### Plex Integration
- `/api/library` — browses all movies + TV episodes
- `/api/library/:id` — single item detail with file path, duration, metadata
- `/api/thumb/:id` — proxies Plex poster thumbnails through backend
- `/api/sessions` — current Plex playback state for now-playing banner
- File path translation: Plex `/data/media` → container `/media` bind mount
- Fixed: `_translate_path` now drills through `Media[0].Part[0].file` (was missing Media layer)

### Proxy Generation
- POST `/api/proxy/:id` starts ffmpeg: 640px, 12fps, CRF 30, video-only
- GET `/api/proxy/:id/status` polls progress with ETA calculation
- GET `/api/proxy/:id/stream` serves the proxy MP4
- Progress tracking via `ffmpeg -progress pipe:2` parsing `out_time_us`
- Capped at 10 minutes per generation (impractical to proxy 3-hour movies)
- Accepts `?start_min=N` to begin proxy from any offset in long movies

### Clip Generation
- POST `/api/clip` with `{media_id, start_sec, end_sec}`
- Output: 1080p h264 + AAC, single `-ss` seek, `-preset fast`, CRF 20
- GET `/api/download/:filename` serves the clip
- Max clip length: 140 seconds (X/Twitter limit)
- Verified: 5-second clip from Puparia = 2.6MB, 1080p, valid MP4

### Frontend
- immich-similar dark design system (#0d0d0d bg, #c4963b gold accent, serif titles)
- Library grid with poster cards, lazy-loaded thumbnails
- Search filters locally as you type
- Sort dropdown: title, year (new/old), duration (longest/shortest), recently added
- Click card → detail view with title, metadata, Generate Preview button
- Proxy start offset input for long movies (default 0, accepts any minute)
- Progress bar with live percentage + ETA during proxy generation
- Video player with dual range sliders for start/end selection
- Preset buttons: -10s, +10s, 30s, 1min, 2min clips
- Download Clip button triggers browser download
- Now-playing banner polls Plex sessions every 5s, offers "Jump to clip"
- Clicking "Cliparr" title returns to library view
- Error banner with Retry button (per design plan)
- Mobile-responsive CSS (grid, flex, media queries at 768px)

### Caddy / Networking
- Route: `/cliparr` → `host.docker.internal:8096` via `handle_path`
- Container needs `--add-host=host.docker.internal:host-gateway` (Linux, not Docker Desktop)
- All frontend paths are relative (no `<base>` tag) to survive Caddy prefix stripping
- Confirmed: CSS/JS/API all load through Caddy at 200 OK
- Accessible via the Caddy `/cliparr` route.

### Critical Pitfalls Documented
1. `host.docker.internal` DNS requires `--add-host` on Linux
2. Static asset paths must be relative (Caddy `handle_path` strips prefix)
3. Dockerfile two-stage copy results in `/app/static/static/` nesting — `STATIC_DIR` must match
4. Caddy `reload` sometimes reports "config unchanged" — use `restart` when routes don't take
5. Plex metadata nests `Part` under `Media[0]`, not directly in the item dict

### Git History
The full history is preserved in the repo. Commit SHAs were rewritten in
2026-08-12 (`git filter-repo`) to purge internal agent-plan files, so early
SHAs referenced in older notes are not stable.

### Tested End-to-End
1. Browse library → items with thumbnails ✓
2. Sort by duration, year, title ✓
3. Click Puparia (3min, 4K VP9) → detail view ✓
4. Generate Preview → progress bar 0%→100% with ETA ✓
5. Video player loads proxy MP4 ✓
6. Set range with sliders + presets ✓
7. Download Clip → browser downloads valid 1080p MP4 ✓

### Roadmap
- [x] Clip history gallery — list all generated clips with players, download, delete
- [ ] Streamable upload — one-click upload clips to Streamable for X/Twitter sharing
- [ ] Plex OAuth login — OAuth pin flow instead of hardcoded token
- [x] Metadata embedding — embed title, season, episode, username into clip MP4 metadata
- [ ] Overlay scrubber handles on video (future drag-handle UI)
- [ ] Streamable upload — one-click upload clips to Streamable for X/Twitter sharing
- [ ] Plex OAuth login — OAuth pin flow instead of hardcoded token
