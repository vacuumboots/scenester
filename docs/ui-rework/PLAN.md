# Scenester UI rework: design plan

Branch `ui-rework`, cut from `main` at v1.8.1 (`7cca284`). The live app is
untouched and keeps serving v1.8.1 from `/scenester/`. The branch is reviewable
side by side at `/scenester-beta/` (container `scenester-beta`, built from
`~/scenester-beta`, a git worktree of this branch).

Nothing here is deployed to the live lane until the owner says merge.

---

## 1. Decisions taken against the brief

The brief is the design authority. Six places where I would do something
different, or where the brief's own instruction collides with the existing code:

| # | Brief says | What I propose | Why |
|---|---|---|---|
| 1 | Accent: "one dominant saturated colour per film, taken from its poster" | **Dropped, on the owner's call (2026-12-10). The chrome carries one value, not one hue per film.** | This removes four other decisions at once: no sampler, no accent cache, no added field on `/api/library`, and no muddy-sample fallback. A poster is now the only colour on screen. Section 4 covers what replaced it, including the trap it exposed. |
| 2 | "Timeline bar with beat tick marks, earlier clips as marks, selection filled" plus "any bar is overview only" (skill) | Ribbon is **display and tap-to-seek**, with a 44 px tall invisible hit area around a 20 px visible band | Raw beats are about 240 cuts per 10 min; ticks that dense are not tappable. Seeks land on the nearest beat rather than the exact pixel, so a mis-tap never demands precise motor control. |
| 3 | Three caption presets: Plain, Bold outline, Box | **Two: Bold outline and Box. Plain dropped** (owner, 2026-12-10; section 9) | The backend `Literal` is `outline|box` and the value is concatenated into the output filename, so a preset with no value behind it renders something the preview did not show. Dropping the preset is cheaper than lying about it. |
| 4 | "lazy-load posters over a dominant-colour placeholder" | Placeholder is `raised-2` on first visit; once a poster decodes, its accent is cached in `localStorage` and used as the placeholder next time | A dominant colour is not known before the image loads. Reading it server-side is decision 1 again. This costs nothing and converges to the intended look after one visit. |
| 5 | Screenshots "at 360, 390, 412, 768 and 1280 widths with the existing screenshot script" | The existing script shoots named states at one size. Add `scripts/shoot_widths.py` (same CDP driver) that sweeps the five widths | Cheaper than bending `shoot_screenshots.py`, which also produces the committed README imagery and has to stay stable. |
| 6 | "Replace the three-way All / With beats / No beats bar with filter chips" | Chips, but `_beatFilter` stays a state machine with the **same three values** (`all|ready|none`) | The values are load-bearing: `localStorage` key `scenester.beatFilter`, and `=== "ready"` positive tests that exist to survive `undefined` on first paint. A new filter (say "Cut before") would be a fourth value, not a replacement. |
| 7 | Grid: "three columns on phones, 2:3 posters" | **Two columns.** Owner's call, 2026-12-10. | Three 114 px posters per row shrinks the title to about nine characters a line. Two at 174 px keeps a title legible, which is the point of the grid. |
| 8 | "An A to Z rail on the right edge when sorted by title" | **Dropped.** | Twenty-six letters in ~340 px is a 10 px target that has to be dragged to hit. Precision drags and tiny targets are the two things this app's owner cannot use, so the rail is decoration with an interaction cost. Title sort plus a search field one tap away does the same job with zero precision. If it ever comes back it needs 44 px targets, which means about a third of the screen. |

Everything else in the brief is taken as written.

---

## 2. Palette

Neutral graphite: the chrome recedes and the footage dominates. Five surface and
text values plus one dim text, as the brief specifies. Contrast is measured with
WCAG relative luminance, not asserted.

| Token | Hex | Job |
|---|---|---|
| `--ground` | `#1B1C1E` | page, editor background |
| `--raised` | `#232528` | pinned player frame, bottom bar, sheets |
| `--raised-2` | `#2B2E31` | inputs, chips, ribbon track, inactive tab |
| `--line` | `#6A6E73` | the only border that exists: input edges, tab underline, sheet grabber |
| `--text` | `#E8EAEC` | primary text |
| `--text-dim` | `#9BA1A6` | secondary text, timecodes on the ribbon |

Measured pairs:

| Pair | Ratio |
|---|---|
| text on ground | **14.1:1** |
| text on raised | **12.7:1** |
| dim on ground | **6.5:1** |
| dim on raised-2 | **5.2:1** |
| line on ground | **3.3:1** (non-text boundary, clears the 3:1 of 1.4.11) |
| error on ground | **5.5:1** |

Functional only, used almost never: `--error #F0656A`, `--warn #F5A524` (8.4:1).
`--warn` is the existing amber, so warn states keep their colour.

**Two border tokens, because there are two jobs.** A field's edge has to be
perceivable, so `--line` sits at 3.3:1 on ground and 3.0:1 on raised, clearing
the 3:1 of 1.4.11. A hairline that only suggests structure does not need that,
so `--line-soft #34383C` takes the card and divider edges and stays decorative.
Aliasing both onto one value made all 17 card edges as loud as an input edge,
which is the opposite of a quiet chrome. Inputs are `ground`-filled even inside a
`raised` sheet, so a field reads as a hole cut into it.

`--line-soft` replaces a scatter of near-invisible hairlines and a set of
near-black colour literals that sat below the ground. That is the largest visible
change in phase 1: the brief's complaint is nested bordered boxes, so there are
fewer edges and each one has a stated job.

---

## 3. Type

Two self-hosted families, both OFL, both variable, both shipped as latin-subset
woff2 in `frontend/static/fonts/` with their `OFL.txt` beside them. The repo is
public, so the licence travels with the binary.

| Role | Family | Spec |
|---|---|---|
| Film title, wordmark, sheet headings | **Bricolage Grotesque** | `opsz` 32, `wdth` 88, the semi-condensed instance |
| Everything else | **Instrument Sans** | `wght` 400/500/600 |
| Timecodes | Instrument Sans | `font-variant-numeric: tabular-nums` |

Bricolage over Familjen because it carries a real width axis (75 to 100), so the
semi-condensed setting is a variable instance rather than a fake transform.
Familjen has no width axis and would need synthesised condensation.

Georgia and the monospace go. Timecodes are large and tabular per the brief, so
a mono family buys nothing: tabular figures in a grotesque align exactly.

Scale, at the 390 px baseline:

| Token | Size / line | Family | Use |
|---|---|---|---|
| `--t-title-lg` | 22/26 | Bricolage 600 | editor film title |
| `--t-title` | 18/22 | Bricolage 600 | sheet titles |
| `--t-card-title` | 13/16 | Instrument 500 | library card, 2 lines max |
| `--t-card-meta` | 12/15 | Instrument 400 dim | "1987, 9 min" |
| `--t-body` | 16/23 | Instrument 400 | the beat quote |
| `--t-ui` | 14/18 | Instrument 500 | labels, chips, tabs |
| `--t-time-lg` | 26/28 tabular | Instrument 600 | In and Out in the bottom bar |
| `--t-time` | 14/18 tabular | Instrument 500 | ribbon, beat rows |
| `--t-micro` | 11/14 | Instrument 500 dim | counts, state notes |

No tracked all-caps anywhere. Section labels are sentence case at `--t-ui`,
which removes the "EDITOR / OPTIONS / FORMAT" look the brief flags.

---

## 4. The accent: one value, no hue

Dropped the per-film sample on 2026-12-10. The chrome holds no colour of its own,
so the only hue on screen comes from the footage.

Two tokens, both fixed:

| Token | Hex | Job |
|---|---|---|
| `--accent` | `#E8EAEC` | marks, and the primary action |
| `--accent-hover` | `#D4D6D9` | pressed and hover on a primary fill |
| `--accent-ink` | `#101113` | text or glyphs on `--accent` (15.8:1) |

It appears in four places and nowhere else: the playhead, the filled selection
range on the ribbon, the active tab underline, and the primary button fill.

**A near-white fill is a floodlight, not a selection.** The first build used
`--accent` as the background of a selected segment and produced a white slab
across the whole control, louder than the gold it replaced. So there are two
mechanisms:

- **Marks** are thin and small, and take `--accent` directly: playhead, range
  band, tab underline, primary button.
- **Selected surfaces** take `--raised-2` with a 1 px `--line` ring, and the
  label weight carries the signal. That is the rule for segments, chips and the
  audio track picker.

The library carries no accent at all. Its state cues are `--text` on
`--raised-2`, with a pulsing opacity while a scan runs.

One more consequence worth recording, because it is easy to reintroduce: the old
sheet had **21 `rgba(196, 150, 59, α)` literals** that bypassed the colour
tokens entirely, plus single-use hexes for the button hover and the PIN link.
Every one of those would have kept a gold tint against a graphite palette. A
token pass is not a find-and-replace of `var(--gold)`; grep the literals too,
in both the spaced and unspaced forms, because `rgba(196, 150, 59,` and
`rgba(196,150,59,` are different strings and only one of them is easy to spot.

---

## 5. Wireframes: library at 390 px

Content width 358 (16 px gutters). Two poster columns: `(358 - 10) / 2 = 174`,
posters 174×261 at 2:3.

```
+--------------------------------------------+
| Scenester  +--------------------+  +----+  |  57 px: one row, and the only
|            | Search titles   ~  |  | [] |  |  header there is. Wordmark is
|            +--------------------+  +----+  |  15 px, one colour.
+--------------------------------------------+
| [Newest first x]  [With beats x]           |  chip row: only while a filter
+--------------------------------------------+  is on, so it costs nothing.
| Recently opened                            |
| +--------+ +--------+                      |
| |        | |        |                      |  174x261, no card fill, no
| +--------+ +--------+                      |  border, no shadow, 2 px radius
|  Film A     Film B                         |
|                                            |
| many films                                 |
+--------------------------------------------+
| +--------+ +--------+                      |
| | (o)    | |  37%   |                      |  (o)  beat index ready
| |        | |        |                      |  37%  scanning, pulsing
| +--------+ +--------+                      |
| Joan of    The Sleeping                    |
| Arc        Flower                          |
| 1928,      1987,                           |
| 1h 50m     2h 07m                          |
| +--------+ +--------+                      |
| |        | |        |                      |
| +--------+ +--------+                      |
| Axolotl    Bottle                          |
| Wooper      Rocket                         |
| Loopers    1996,                           |
| Lair       1h 38m                          |
| 2021,                                      |
| 1h 22m                                     |
+--------------------------------------------+
```

Title handling: `(1987)` is parsed out of the string and rendered as the first
part of the meta line. A ` - subtitle` suffix moves to its own dim line instead
of being truncated, so "Axolotl Wooper Loopers Lair -..." becomes two readable
lines. Cards are identical rectangles because a grid of posters *is* the content.
The differentiation the brief asks for comes from the poster artwork itself,
not from a border.

The filter button opens the sort and filter sheet, and the `<select>` disappears.
Active filters echo back as the chip row.

## 6. Wireframes: editor at 390 px

Player pinned, everything below scrolls, bottom bar fixed. Full-bleed: the player
and ribbon run edge to edge, text gets 16 px inner padding.

```
+----------------------------------------------+
| <  Joan of Arc                               |  48 px, tap = back.
|    1928, 1h 50m, French                      |  accent underline: the tab state
+----------------------------------------------+
| +------------------------------------------+ |
| |                                          | |  player, 16:9, full-bleed.
| |            [ frame ]                     | |  caption preview overlays
| |                                          | |  here in CSS, live.
| |                             +----------+ | |
| |                             | caption  | | |
| +------------------------------------------+ |
| ::::::##########::::::::::::::::|::::::::::: |  RIBBON, 20 px visible
|  ^beats    # = selection      ^playhead      |  44 px tap area, ':' =
+----------------------------------------------+  earlier clips
|  Beats (17)     |  Lines (124)               |  tabs, --t-ui, active tab =
|  -----------    |                            |  accent underline
+----------------------------------------------+
| +----+ 3:51.20                               |  72 px row, quote is primary
| |    | "I have seen the soldiers come        |  text at --t-body 16 px.
| |    |  through this town before."           |  timecode at --t-time, dim.
| +----+ 62s                            +---+  |  length says "62s", never a
|                                       | + |  |  bare number, so it cannot
| +----+ 4:53.12                        +---+  |  read as an end time.
| |    | "They took the horses"          +---+ |  + is 44 px, and its added
| +----+ 41s                            | 2 | |  state shows the cut order.
+----------------------------------------------+
|                                      +-----+ |
| IN 3:51.20  OUT 4:53.12  1:01.92     |Cut 3| |  BOTTOM BAR, fixed, raised.
| -----------------------------------  +-----+ |  timecodes --t-time-lg 26 px
| [-1f][-1s][+1s][+1f]  [5][10][15][45][60]    |  tabular. Nudges and presets
| +------------------------------------------+ |  share one compact row.
| |              Export clip                 | |  56 px primary, accent fill,
| +------------------------------------------+ |  ink text.
+----------------------------------------------+
```

The trim and duration row sits directly under the timecodes, replacing the two
accordions. Nudges are the four the brief names (−1s, −1f, +1f, +1s) at 44 px.
The ten-value `-30s` to `+30s` rows move behind a "More" disclosure, because ten
44 px targets do not fit 358 px in a row and shrinking them breaks the tap rule.

The bottom bar is the state surface. A multi-range cut shows the count chip, and
the chip opens the tray. That removes the tray from the scroll column entirely,
where today it sits between the range summary and the frame snaps and reads as a
fourth selection model.

`Export clip` opens the sheet. Closed, one summary line sits above the button:
`Captions, bottom, medium, 9:16, MP4`.

---

## 7. Check against the seven generic AI looks

| Look | Status | What I did |
|---|---|---|
| Cream plus terracotta | **avoided** | No cream, and no warm surface anywhere. The palette is cool graphite with one near-white accent; `--warn` amber is the only warm value in the system and it appears only on a caution. |
| Near-black plus one bright accent | **avoided, and watched** | Graphite sits two steps above near-black, and the one bright value is near-white rather than a hue, so there is no signature accent to become the app's identity. The old gold is gone. The failure mode to watch is that "graphite plus white" becomes its own cliché, which is why the accent is confined to four marks and never fills a large surface. |
| Uniform rounded cards with identical shadows | **avoided** | The library has no card border, no shadow, 2 px radius. The only elevated surfaces are the bottom bar and sheets, and neither has a shadow; both have a hard 1 px `--line` edge. |
| Tracked all-caps labels | **avoided** | Sentence case everywhere, no `letter-spacing` except `-0.01em` on Bricolage titles. |
| Middle-dot metadata strings | **avoided** | Meta reads `1987, 9 min` with commas, split across two lines. |
| Arrows on buttons | **avoided** | No `->` glyphs. Back is a real chevron in the icon set. |
| One word of a heading in accent | **avoided** | The wordmark is one colour, and the accent never touches type. |

Also dropped: every emoji (speech bubble, clapper, gear, scissors, phone, film,
the four transport glyphs, loop, cross, warning) replaced by one inline SVG set,
1.5 px stroke, `currentColor`.

---

## 8. Build phases

Each phase stops for review, and each ends with a deploy to `/scenester-beta/`
so it can be judged on a phone. Cache-busters are bumped every phase
(`style.css?v=`, `app.js?v=` and `mobile.js?v=` in `index.html`, all three, or a
phone gets half the change).

**Phase 1: tokens and fonts. Shipped.**

Shipped: the named tokens with their measured contrast, `Bricolage Grotesque` and
`Instrument Sans` as variable woff2 plus both OFL licences, tabular figures on
every readout that ticks, the 29 legacy colour names aliased onto the new tokens,
and the manifest and `theme-color` moved off the old navy. A service worker
precache carries the two font files so a first paint never races the download.

Four things the pass exposed, all fixed in the same phase:

- `woff2` was served as `application/octet-stream`, because the slim image ships
  no `/etc/mime.types`. Chrome sniffs it; Safari does not, and a phone is where
  this is used. `mimetypes.add_type` before the static mount.
- The wordmark inherited the UI face, so Bricolage was downloaded and never seen.
- **21** `rgba(196, 150, 59, α)` literals and two single-use hexes bypassed the
  token layer entirely (section 4).
- One `--border` alias made all 17 card edges as loud as an input edge, so the
  border split into `--line` and `--line-soft` (section 2).

Verification, actually run rather than inferred: `scripts/check_tokens.py`
reports 27 of 29 defined properties used and every `var()` resolving; the five
widths were captured with `scripts/shoot_widths.py` on the live beta lane and
each shows the full card grid, `ground` computed as `rgb(27, 28, 30)` and both faces
loaded; the container suite is 173 passing.

Still carrying literals, for later phases: 72 hex values outside `:root` and the
component rules that own them. Phases 2 to 5 clean them per component. Pure black
mats inside a media frame are exempt on purpose: a poster matte should be black,
not graphite.

Approach: introduce the new tokens and *alias the old variable names to them*
(`--gold` to `--accent`, `--bg` to `--ground`, `--panel` to `--raised`,
`--border` to `--line`, `--text-muted` to `--text-dim`) in one pass. The app then
looks coherent before a single layout rule changes, and no rule breaks because a
name vanished.

Scope, measured off the current sheet: `--gold` is used **50 times**, `--gold-dim`
16, `--border` 23, `--border-hover` 7, `--font-mono` **14**, `--radius` 11
(currently 10 px, and the reason every box reads the same), `--panel` 11. Those
seven numbers are the whole of phase 1. The gold uses do not share one job: they
are the identity, hovers, focus, selected segments, accordion markers and
outlines all at once, which is the brief's complaint that nothing stands out
because everything does. Each is re-assigned individually (identity to `--text`,
selected state to `--accent`, hover to `--line`), never by one blanket replace.

Verification: the tokens resolve at all five widths, and no `var()` silently
falls back to an undefined custom property.

**Phase 2: library header and grid. Shipped.**

Shipped: one 57 px header row (wordmark, search with the mode switch inside the
field, one button), a sort and filter sheet holding the seven orders and the
three beat states, a chip row that shows only active filters, a two-column grid
of posters with no card chrome, `parseTitle` moving the year into the meta line
and a real ` - tail` onto its own dim line, a recently-opened row of three, and
`content-visibility` plus a fixed intrinsic size on every card.

Three things this phase exposed, all fixed:

- **`[hidden]` loses to author `display`.** `display: flex` on the chip row and
  the sheet scrim beat the UA stylesheet's `[hidden]` rule, so the chip row
  occupied 9 px of header and the scrim stayed painted over the app after the
  sheet closed. One `[hidden] { display: none !important }` covers the class.
- **`repeat(2, 1fr)` will not shrink below min-content.** A card holds a nowrap
  tail line, so each column rendered 405 px inside a 390 px viewport and the
  second poster sat off screen. `minmax(0, 1fr)` is the fix.
- **The header and the grid were 4 px apart.** `main` used `100% - 32px` wide
  with 20 px padding (content at 36 px) and 12 px on phones, while the header
  used its own number. Both are 16 px now, so the wordmark's left edge sits on
  the first poster's left edge.

Verification, run rather than inferred: the container suite is 173 passing;
`scripts/probe-phase2.py` over CDP reports the full card grid in 2 equal columns, a
57 px header, wordmark and grid both at x=16, no `<select>` and no mode bar left
in the header, "With beats" returning the films the beta lane has indexed with
`localStorage["scenester.beatFilter"]` still the key, the sheet opening and
closing, and **zero exceptions**.

Note on the review lane: `scenester-beta` has its own `/data`, so its beat
indexes and thumbnail cache were copied across from the live app to make "With
beats" and the poster dots mean something there.

**Phase 3: editor layout and bottom bar. Shipped.**

Shipped: the header is a 44px back chevron plus a two-line title and comma-separated
meta; the ribbon (20px, selection as a dim band with a 3px floor, 2px accent
playhead) rides inside the player, which pins on phones under the app header; Beats
and Lines are tabs inside that pinned head, so the panel scrolls beneath a fixed
instrument head; and a sticky bottom bar holds IN and OUT (which are now the mark
buttons), the four nudges, the unpins, Loop and one 56px Export.

Above those, on the owner's call: **the centred Set Start / Set End pair is
back**, 56px each, with Unset Start / Unset End as small centred pills
underneath and shown only for an edge that is actually pinned. The bar's IN and
OUT went the other way and are now readouts, so there is exactly one control
that sets, one that unsets, and one that states the range.

Four things the build changed, all measured rather than argued:

- **The design as drawn left the panel 45px.** At 390x844 the pinned player (281),
  the bar (175) and the app header (57) added up to almost the whole screen. The
  film-strip chip moved out of the pinned card into the scroll flow, the playhead
  readout and its four skips share one 44px line, and the range summary is gone
  because the bar states the same IN/OUT/duration. Panel space went 45px to 372px.
- **Tabs had to live in the pinned head, not under the ribbon.** Below the ribbon
  they scrolled away, so going from a beat back to the lines meant scrolling up
  first. Inside the head they are always one tap away.
- **Sticky insets resolve against the scrollport, not the viewport.** `top: 57px`
  pinned the card 73px under the header because main's 16px padding stacked on
  top of it. The editor takes the page edge to edge on phones and pins at 0.
- **Three gutters became one.** main's padding plus the sheet's own put panel
  content at 32px while the header, player and tabs sat at 16. Measured after:
  header text, tabs, panel content, IN cell and the export button all at 16.

A third deviation, on request: the wireframe had IN and OUT as the mark buttons,
which removed a pair the owner actually used. Reverted, and placement was the
whole problem the first time: above the list the pair sat under the frame snaps
and the cut tray, so pinning an edge pushed it below the fixed bar. Order is now
playhead, set/unset, the panel, then snaps and tray.

Two deviations from the wireframe, both for the 44px rule:

- **Duration presets stayed a chip** instead of moving into the bar. Six presets,
  four nudges and two unpins cannot all be 44px across 358px, and the wireframe's
  own row of nine targets was already below the floor.
- **The unpins are text buttons in the bar** (`✕ In`, `✕ Out`, shown only for a
  pinned edge) rather than a second tap on a pinned cell. A tap that sometimes
  means "set" and sometimes means "unset" is the kind of state a thumb cannot
  read at a glance.

Verification, run rather than inferred: `scripts/probe-phase3.py` over CDP clicks the
actual beat button, the actual line button and the OUT cell, and reports
`pinned both / source beat / paused / export armed`, then a line tap with
`source line` and captions armed, then an edge mark landing at 120.0s with its unpin
appearing, both frame snaps refetched (`api/frame/7147?t=0.00` and `?t=147.98`), the
tab switch leaving the beats list node-identical with all 125 rows intact, the bar
flush at the viewport bottom (844 of 844), tabs at 44px, IN at 44px, export at 56px,
ribbon at 20px, and **zero exceptions with zero console errors**. The library was
re-probed after the layout changes (full card grid, 2 columns, both edges at 16).

The ribbon shows selection and playhead only; beat ticks are phase 5 (`#mob-beats`
rows and the ribbon's marks are one piece of work).

**Phase 4: export sheet and caption preview. Shipped.**

Shipped: two caption presets (Bold outline, Box) as 76 px tiles that draw the
treatment the encoder produces, with position, size and colour behind one
Customize disclosure; a summary line in the collapsed panel built from the same
globals the encode reads; the caption look remembered in `localStorage` and
validated value by value on restore; the export button label and the option rows
cleared of emoji; and a CSS caret replacing the `▾` glyph on every panel in the
collapse row.

Four things this phase exposed, all fixed:

- **A nested `<details>` closed the panel it lived in.** The collapse row closes
  siblings when one opens, and the Customize disclosure's `toggle` event bubbled
  into that handler, so opening Customize shut Export options. The handler now
  ignores any details whose parent is not the row.
- **Persisting the caption arm was a lie.** Whether captions burn is derived
  from line and range selection and re-derived on every item load, so a stored
  `captions: true` came back as off for the same film. The look persists; the
  arm does not, and the stored payload says so.
- **The summary truncated.** `Captions, bottom, medium, box, 9:16, MP4` clipped
  to `Captions, bottom, ...` at 390 px, which is as uninformative as the sheet
  it replaced. It wraps to two lines now.
- **The selected preset was too quiet.** Both tiles differ in their own sample,
  so a subtle background change read as "the samples are different" rather than
  "one is chosen". Selection is a 2 px accent edge.

Verification, run rather than inferred: `scripts/probe-phase4.py` over CDP
reports the default summary `No captions, 16:9, MP4`, two preset tiles, the
Customize disclosure closed on open, then after setting every option the summary
`Captions, top, large, yellow, box, 9:16, GIF` with the matching stored payload;
a reload restores position, size, colour, style, vertical and format with the
checkboxes agreeing; a deliberately corrupt stored payload (`chartreuse`,
`diagonal`, `gigantic`, `plain`, `webm`) is rejected field by field back to the
defaults; tiles measure 76 px, the disclosure 44 px, the segmented buttons
44 px, the summary row 44 px; and there are **zero exceptions and zero console
errors**.

The burn path was not touched: both presets map onto the `outline` and `box`
values that already ship, so no new cache-key segment and no encode-path change.
No encode was run for this phase for that reason.

**Phase 5: beats rows and ribbon. Shipped.**

Shipped: beat rows in the dialogue-row shape (112 px thumbnail, the beat's first
line as primary text, timecode and length as one dim line, 44 px add button on
the right), an honest empty state for the 37 beats in a silent film that have no
dialogue, and the ribbon as three paint-only layers under the selection band and
the playhead: a hairline at every beat start, a 3 px accent rule for each range
in the cut, and the existing dim band for the selection.

Two things the build changed, both from looking at it rather than arguing:

- **The length needed a unit.** `2:28` beside `2:27` is ambiguous about whether
  it is the second edge or the duration, and the old formatter only printed an
  `s` under a minute, so the ambiguity appeared exactly on the rows a reader
  could not decode from context. It reads `1m 23s` now, and the pair is
  unambiguous at a glance.
- **The in-cut marker is the tray position, not a tick.** A second tap on a row
  already in the cut is asking "which range is this?", so the button shows `1`,
  `2`, and the tray answers in the same vocabulary. Both row types changed, so a
  dialogue row and a beat row cannot disagree about which range they belong to.

Deliberate, and worth stating because the phase description mentioned it: **there
is no scroll-to-playhead.** The follow tick fires four times a second while an
edge rides the playhead, and a scroll that runs on it would fight the thumb's own
scrolling and stutter the list. The navigation is the row tap, which seeks and
pins; the ribbon and the derived highlight say where the range is.

Verification, run rather than inferred, on `The Passion of Joan of Arc` (125 beats,
194 lines):

- 125 beat rows at 77 px with a 112 px thumbnail and a 44 px add button; the
  first six rows read `"THE PASSION OF JOAN OF ARC" / 0:00 / 2m 28s`,
  `"Reading it, we discover Joan as she really was" / 2:27 / 1m 23s`,
  `No dialogue / 3:51 / 35s`, and none of them clip at two lines.
- 125 ribbon ticks for 125 beats, zero cut segments on a clean item; after adding
  the third beat to the tray, one segment at `left:4.724%; width:0.725%` and the
  row's button reading `1`.
- A beat tap still pins both edges, `source: beat`, both frame snaps refetch, and
  a tab switch still leaves the list node-identical with all 125 rows.
- **Zero exceptions, zero console errors**, 173 tests passing.

**The row button is a toggle. Shipped.**

The per-row `+` adds a line or a beat to the cut and then shows that range's
position in the tray. Tapping it again did nothing, so un-adding meant scrolling
down to the tray to find the matching cross. It removes the range it names now,
in both row types, because a beat row and a line row that disagree about which
range they belong to would be the same bug in two places.

Two decisions worth recording:

- **The chip carries the tray's cross, not just the number.** A number in a
  filled box reads as "selected", which is half the story; a toggle has to say
  "removable" before it is tried. It reads `1✕`, and the cross is the same glyph
  the tray's remove button uses.
- **A merged range goes whole.** When several lines merge into one range, every
  covered row shows that range's number, and removing any of them removes the
  whole range. The number you see is the thing that goes, which is the only rule
  that keeps the row and the tray saying the same sentence.

Verified at 390x844 on The Passion of Joan of Arc: `+` then `1✕` on the first tap
(range 122.1-125.2), back to `+` with the tray empty on the second, `aria-pressed`
and the label ("Remove range 1 from the cut") tracking both states, two rows in
one merged range both reading `1` and clearing together, the same toggle on a beat
row, the bar's cut chip appearing and hiding with the count, and zero exceptions.

**Second pass from using it on the phone. Shipped.**

Four changes, all from the owner's list rather than from the plan:

- **The header is one line, in the shape of a post:** `100 Yen Love - 2014
  (directed by Masaharu Take)`, with a 44px copy button that hands over exactly
  that string. Typography is untouched. Runtime and type left the line: they are
  on the library card, and with the credit they pushed the header onto two rows.
  The director comes from Plex's `Director` tags, which `/api/library/{id}` did
  not carry; the extraction is a pure `_directors(mc)` helper with four tests.
- **The title yields to the credit.** Title plus director at 17/12px is wider
  than a phone (298px of line after the chevron and the copy button), so one of
  them truncates. `flex-shrink` on the title is 1 and on the credit 0.01, so the
  credit keeps its width and the title ellipsises: the credit is the half you
  cannot infer while editing, and the title is on the card you just came from.
  Measured: `100 Yen Love` now fits whole at 390px (110 of 110px), while `The
  Passion of Joan of Arc` with a 34-character credit still clips, which is what
  one line at this width costs.
- **The film strip sits in the pinned head, directly under the ribbon**, above
  the tabs, so the two views of the whole film are together instead of one
  riding there and its switch scrolling away in the panel.
- **Set Start / Set End stick under the pinned head.** Scrolling into a long beat
  list used to carry them off the top, so setting an edge meant scrolling back to
  the panel's start every time. The sticky offset is the head's measured height,
  set by a ResizeObserver rather than reconstructed in CSS, because the head
  varies with the viewport and with the film strip: measured 275px closed and
  352px open, with the pair landing flush under the card at both.

Verified at 390x844: header 60px and one line, copy button 44px with its right
edge on the 374px gutter, the copied string identical to the line,
`--head-h` tracking the card (275 closed, 352 with the strip), the mark pair at
the card's bottom edge at page scroll 420, 600 and 900, 125 beat rows and 194
line rows still intact, tab switch still node-identical, zero exceptions, zero
console errors, 177 tests passing.

**Postscript: the thumbnails were starving the video.** On the real device the
preview sat on "Loading preview..." and every tap in the app took two or three
seconds. The cause was not phase 5's code: opening a film put about 70 cold
frame requests in flight, one ffmpeg seek each at 0.75 to 1.5s on the spinners,
and the preview streams the original file from the same disks. The video was
queued behind the editor's own thumbnails, and the library page behind both.

Phase 3 is what made it constant: the beats list used to sit in a collapsed
accordion, so those requests only fired on an explicit tap. With tabs it is the
default panel, so every film open paid it.

Two attempts, and the second is the one that holds. An IntersectionObserver is
the obvious tool and it disagreed with the screen in a nested scroll container
that sits mostly below the fold: eleven rows reported visible, eight of them
with no picture, an empty queue and nothing in flight, for as long as the poll
ran. Comparing row rectangles against the list's own box on a rAF-throttled
scroll is exact, and a queued thumbnail that has scrolled away leaves the queue
instead of blocking the ones being waited for.

Measured after: video `readyState 4` in 0.67s with the status line clear, the
first screen of rows pictured in 0.89s, a beat tap in 0.00s, `goHome` in 0.09s,
and 17 frames extracted for a session that used to fire 70 per film open. Cold
rows still take about a second each to picture, which is a seek on a spinning
disk and not something the client can argue with.

An honest note on density: 125 beats across 390 px is a tick every 3.1 px, which
is why the ticks are a 1 px hairline at `--line-soft` and read as texture rather
than as marks. Nothing on the ribbon is tappable, so nothing there needs a 44 px
target; the rows are the navigation, as the beat-index work established.

---

## 9. Caption presets: resolved

**Decided 2026-12-10: Plain is dropped.** Phase 4 ships two presets, **Bold
outline** (the existing `outline`) and **Box** (the existing `box`). No backend
change, no new enum value, no new segment in the clip cache key.

The reason Plain was on the table is worth keeping, because it is the same
question any future preset raises: `caption_style` is
`Literal["outline", "box"]` and the value is concatenated into the output
filename, so a preset with no backend value behind it would render something
other than what the preview shows. Dropping it costs a preset and buys honesty.
If a Plain burn is ever wanted, it is `BorderStyle=1` with `Outline=0, Shadow=0`
plus a `-plain` segment in `_clip_variant()`; that is a small, well-understood
change, not a redesign.

---

## 10. Review lane

| | |
|---|---|
| Live | `/scenester/` at v1.8.1, untouched |
| Branch | `/scenester-beta/`, container `scenester-beta`, healthy |
| Source | `~/Git/scenester` is main, `~/scenester-beta` is a worktree of `ui-rework` |
| Data | live `/opt/hms-docker/apps/scenester`, beta `~/scenester-beta-app`, separate caches |
| Budget | beta capped at 1.2 GB and 2 cores so it cannot starve the live app on a 7 GB host |

Deploying the beta lane:
`cd ~/scenester-beta && NAME=scenester-beta IMAGE=scenester-beta APP_DIR=/home/administrator/scenester-beta-app MEMORY=1200m CPUS=2 ./deploy.sh`

Teardown on merge: `docker rm -f scenester-beta`, remove the Caddyfile block,
`git worktree remove ~/scenester-beta`, delete `~/scenester-beta-app`.

Caveat worth knowing: both instances share `/dev/dri/renderD128`, so an encode on
the beta lane competes with one on the live app. Neither fails; both get slower.
