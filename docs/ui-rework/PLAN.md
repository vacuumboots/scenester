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
| 3 | Three caption presets: Plain, Bold outline, Box | **This needs one backend change.** `caption_style` gains `plain` (see section 9) | The backend `Literal` is `outline|box`, and the value is concatenated into the output filename. "Plain" cannot be expressed by the existing two, so either the preview lies or the enum grows. Flagging rather than smuggling it in. |
| 4 | "lazy-load posters over a dominant-colour placeholder" | Placeholder is `raised-2` on first visit; once a poster decodes, its accent is cached in `localStorage` and used as the placeholder next time | A dominant colour is not known before the image loads. Reading it server-side is decision 1 again. This costs nothing and converges to the intended look after one visit. |
| 5 | Screenshots "at 360, 390, 412, 768 and 1280 widths with the existing screenshot script" | The existing script shoots named states at one size. Add `scripts/shoot_widths.py` (same CDP driver) that sweeps the five widths | Cheaper than bending `shoot_screenshots.py`, which also produces the committed README imagery and has to stay stable. |
| 6 | "Replace the three-way All / With beats / No beats bar with filter chips" | Chips, but `_beatFilter` stays a state machine with the **same three values** (`all|ready|none`) | The values are load-bearing: `localStorage` key `scenester.beatFilter`, and `=== "ready"` positive tests that exist to survive `undefined` on first paint. A new filter (say "Cut before") would be a fourth value, not a replacement. |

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

Content width 358 (16 px gutters). Three poster columns: `(358 - 2*8) / 3 = 114`,
posters 114×171 at 2:3.

```
+----------------------------------------------+
| Scenester      +------------------+  +----+  |  56 px, scrolls away down,
|  Bricolage     | Search titles  ~ |  | [] |  |  returns going up.
|  15 px         +------------------+  +----+  |  wordmark is one colour.
+----------------------------------------------+
| [beats] [1980s x] [cut before] [long]        |  chip row, sideways scroll,
|                                              |  only when a filter is on.
+----------------------------------------------+
| Recently opened                              |  --t-micro, dim
| +------+ +------+ +------+                   |
| |      | |      | |      |                   |  114x171, no border,
| +------+ +------+ +------+                   |  no shadow, 2 px radius.
|                                              |
| 2,106 films                                  |
+----------------------------------------------+
| +------+ +------+ +------+              |    |
| | ::   | |      | |  >   |              |    |  ::  beats indexed badge
| |      | |      | |      |              |    |  >   scanning, pulsing %
| |######| |      | |      |              |    |  ### cut here before
| +------+ +------+ +------+              |    |  |   A-Z rail, right edge,
| Joan of  Mother   La Flor               |    |      only when sorted by title
| 1928,    2009,    2018,                 |    |
| 1h 50m   2h 11m   14h 03m               |    |
| +------+ +------+ +------+              |    |
| |      | |      | |      |              |    |
| +------+ +------+ +------+              |    |
| Axolotl  Bottle   Mother                |    |
| 2021,    1996,    2009,                 |    |
| 1h 22m   1h 38m   2h 11m                |    |
+----------------------------------------------+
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
each shows 2,106 cards, `ground` computed as `rgb(27, 28, 30)` and both faces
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

**Phase 2: library header and grid**
`index.html` header block, `.results-header`, `.grid`; `app.js` `renderLibrary`,
`setSearchMode`, `setBeatFilter`, a new `parseTitle`, the sort and filter sheet,
the A-Z rail, the continue row, `content-visibility`.

Risk: `renderLibrary` rebuilds all 2,106 cards on every keystroke.
`content-visibility` plus a decorative `min-height` is the mitigation, not a
virtualiser rewrite.

Verification: 2,106 cards still paint, the filter state survives a reload, and
the `localStorage` key still reads `scenester.beatFilter`.

**Phase 3: editor layout and bottom bar**
`index.html` `.detail-view`, `.player-card`, `.clip-editor`, `.mob-sheet`;
`mobile.js` and `app.js` for the Beats/Lines tab switch.

**Highest-risk phase.** The rule from `docs/SELECTION-STATE.md` holds: a tab is
visibility only (`.hidden`), never a re-render, and `applySelection()` remains
the single writer. A tab that re-renders would fight the 4 Hz follow tick.

Verification: the full selection probe over CDP, not by reading code. Tap a
beat, tap a line, mark an edge, confirm both frame snaps refresh.

**Phase 4: export sheet and caption preview**
`index.html` sheet, the CSS preview overlay, `mobile.js` for last choices in
`localStorage` and the one summary line, plus the backend `plain` style if
approved (section 9).

Risk: `_clip_variant()` must learn `-plain`, or a Plain export silently re-serves
an Outline clip from the cache. That is the exact bug class the cache key exists
to prevent.

Verification: encode one Plain and one Outline clip of the same range, confirm
different filenames, then look at a frame from each.

**Phase 5: beats rows and ribbon**
Beat rows in the shape of the existing `.mob-line-row` (larger thumb, quote as
primary text, `62s` length, 44 px `+` showing its order number), and the ribbon
component.

Risk: the highlight under the playhead must stay *derived* (`_deriveActiveBeat`),
never written by a handler, and scroll-to-playhead must not run on the follow
tick that already fires four times a second.

Verification: the ribbon renders beat ticks, clip marks and the selection fill
for a film with an index; tap-to-seek lands on a beat; scrolling follows without
stutter.

---

## 9. One open question: needs a yes or no

`caption_style` is `Literal["outline", "box"]` and the value is concatenated
into the output filename. The brief's three presets are Plain, Bold outline and
Box. Mapping:

- **Box** to `box` (existing, `BorderStyle=3`)
- **Bold outline** to `outline` (existing), with the outline width bumped
- **Plain** has **no existing value**. It needs `BorderStyle=1` with
  `Outline=0, Shadow=0`.

Two ways to get there:

1. **Add `plain` to the enum**, plus `-plain` in `_clip_variant`, an ASS branch
   and one test. Honest: what the preview shows is what burns. Touches the
   backend.
2. **Ship two presets** (Bold outline, Box) and drop Plain. No backend change.

The brief says keep APIs unchanged unless an item says otherwise, and this item
implicitly does. I recommend **(1)**, one small backend change, because a "Plain"
preset that silently renders an outline is a lie in the UI. It is the owner's
call and small enough to be worth stopping for.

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
