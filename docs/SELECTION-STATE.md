# How a clip gets selected — the state machine, and why it does not stay in sync

Written 2026-12-10, after the caption work. This is analysis, not a changelog: it
(File names are from the single `app.js` era; since v2.8.0 the code lives in ES
modules under `frontend/static/js/` - selection in `store.js`, mobile controls in
`mobile.js`, and the shared state the analysis calls globals on `S` in `store.js`.)
names what owns what, where the pieces disagree, and the design that removes the
disagreement. Part 1 shipped in v1.7.0; part 2 as v1.8.0 (the record is in
`docs/HISTORY.md`).

## What a clip actually is

Two different things, and the app never says which one is in charge:

| Model | Where it lives | What reads it |
|---|---|---|
| **The range** — one contiguous in/out | `_sliderStart`, `_sliderEnd` | the summary line, the overview bar, the frame strip's gold thumbs, the Loop button, the clip POST when the tray is empty |
| **The cut** — an ordered list of ranges stitched into one file | `_cutRanges` | the clip POST whenever it is non-empty, the tray list, the "Make cut (N)" label, the tick marks on lines/beats |

`downloadClip()` picks the cut if `_cutRanges.length > 0` and the range otherwise.
That is a silent, absolute precedence rule. The range summary keeps showing the
range either way, so the panel can display "12.4s → 48.0s · 35.6s" while the
button says "Make cut (3)" and the export uses neither of those numbers. That is
incoherence #1, and it is the one that can waste real time on a render.

## Seven pieces of state, six writers

Everything below is a separate variable with its own writer and no shared
authority. `app.js` unless noted.

- `_sliderStart` / `_sliderEnd` — the range values. Written by `setSliderStart`
  / `setSliderEnd` (which also clamp and seed), and directly in
  `_mobClearSelection` (mobile.js).
- `_mobStartSet` / `_mobEndSet` (**mobile.js**) — which edges are *pinned*.
  Pinned means "the user chose this"; unpinned means "rides the playhead".
  Writing the value does not imply pinning it, and pinning it does not imply
  writing it. Every selection path has to remember to do both, in the right
  order.
- `_mobActivePreset` — a locked duration (5s/10s/…), which makes nudges slide the
  whole window instead of one edge, and makes `Mark start` auto-set the end.
- `_mobBrowse` — derived by `_mobSyncBrowse()` from the two pins. When nothing is
  pinned, `_mobOnTimeUpdate` **re-centres a window of the previous duration on
  the playhead** every tick.
- `_cutRanges` — the cut list. Outranks the range at export.
- `_loopPlayback` — one boolean meaning both "loop is armed" and "we are playing
  a loop", set only inside `playClip()`.
- Presentation state that is *not* derived from any of the above: `_activeLineIdx`,
  `_selectedLineStart`/`_selectedLineEnd`, and the `active` class on a beat row.
  Each is written by its own tap handler and never recomputed from the range.

### The three selection paths

| Path | Entry point | What it writes |
|---|---|---|
| Playhead + marks | `mobMarkStart`/`mobMarkEnd`, nudges, `Set Start`/`Set End` | value + pin, then seeks |
| Beat tap | `tapBeat(idx)` | `mobMarkStartAt(b.start)` then `mobMarkEndAt(b.end)`, then seek, then highlight |
| Line tap | `selectCaptionLine(idx)` | same two calls, then arms captions, then highlight |

So beats and lines *do* funnel through the mark functions — good — but each then
writes its own presentation state separately, and **nothing recomputes any
highlight from the range afterwards**. Tap a beat while a line is selected and
the Lines panel keeps its old highlight; tap a line and the beat row keeps
`.active`. Two things on screen claim to be "the selection".

## The incoherences, in order of how much they cost

1. **Cut vs range has no visible precedence.** Summary says one thing, button
   says another, export follows the button. Cost: a wasted render.
2. **Loop is invisible and unowned.** `_loopPlayback` is set only by
   `playClip()`. Pressing play on the native controls starts playback with the
   flag *off*, so the clip plays once and stops — and the button still reads
   "🔁 Loop", because the label is `(_loopPlayback && !paused) ? "⏸ Loop" :
   "🔁 Loop"`, i.e. it encodes play-state, not arm-state. The flag also survives
   every selection change: tap a new beat and the next playback loops it even
   though you never asked. And nothing on screen ties the range to the loop, so
   "is loop on for *this* range" is unanswerable. Cost: the single most reported
   confusion, because it changes behaviour with no affordance.
3. **`Set Start` silently destroys a pinned OUT.** `setSliderStart` →
   `updateTimeDisplay()` seeds `_sliderEnd = _sliderStart + 1` whenever the end is
   behind the new start, and `mobMarkStartAt` leaves `_mobEndSet` **true** in that
   case (the guard only clears it when the end was *not* pinned). Result: move the
   start past your end and you get a 1-second clip with both edges pinned, no
   message, and no ride back. The documented rule ("free mode marks start only,
   end rides the playhead") does not apply, because the end is pinned.
4. **Browse mode moves both edges after you look away.** Nothing pinned means the
   window recentres on the playhead on every `timeupdate`. So a range you built by
   scrubbing drifts as soon as you press play, and the drift is invisible until
   the summary changes.
5. **Highlights are stored, not derived.** `_activeLineIdx`, `_selectedLineStart`,
   `_selectedLineEnd`, the beat `.active` class. Selecting by any path leaves the
   other paths' highlights stale, so the panel can show three different
   "selections" at once.
6. **Captions arm themselves and never disarm.** `selectCaptionLine` sets
   `_captionsEnabled = true`. Nothing clears it when you then mark a range by
   hand, so the next export burns captions because of a tap you made minutes ago.
   (`updateSocialToggles` only clears it when the *item* has no subtitle file.)

## The design that removes the disagreement

One object, one writer, derived readers.

```
selection = {
  mode: "range" | "cut",       // what the export will use, stated not inferred
  start, end,                  // the range, always meaningful
  pins: {start: bool, end: bool},
  source: "marks" | "beat" | "line" | "preset"   // what set it, for the label
}
```

- **`applySelection({start, end, pins, source})`** is the only writer of the
  range, and it re-derives *everything* on the way out: summary text, overview
  bar, loop arm, caption arm, which line is highlighted, which beat row is
  active, which strip thumbs are gold. Highlights stop being independent state.
- **`mode` is explicit.** Adding to the tray sets `mode: "cut"`; marking a range
  sets `mode: "range"` and either clears the tray or (better) says "the cut is
  still there — press Make cut, or clear it to export this range". A visible
  two-state chip on the summary: `RANGE 12.4→48.0` / `CUT 3 ranges`.
- **Loop belongs to the selection.** Armed/disarmed is drawn from
  `selection.loopArmed`, the chip shows `LOOP` next to the range, and *any*
  selection change disarms it. Native play honours the flag too, so there is one
  playback path with one meaning, instead of two paths that disagree.
- **Pins are part of the selection**, not a parallel truth: `Set Start` with a
  pinned end clears the end pin and says "end follows the playhead", instead of
  manufacturing a 1-second clip.

## What shipped

**Part 1 (v1.7.0)** did the three cheapest items on the old structure: loop arm
became visible and was cleared by selection changes, `Set Start` stopped eating
the OUT, and the summary started saying when the cut had taken over.

**Part 2 (v1.8.0)** is the refactor above. `applySelection()` owns values, pins,
locked duration and loop arm; the six writers funnel through it; the old globals
are mirrors written in one place; `_deriveLineSelection()` and
`_deriveActiveBeat()` compute the highlights; captions arm from `source: "line"`
and an inherited arm drops when the selection stops being one (a manual toggle
sticks via `_captionsManual`).

## What is deliberately still true

Three things look like the incoherences above and are not:

- **Browse mode still re-centres on the playhead.** With nothing pinned, the
  window follows the playhead by design — that is what makes one tap enough. It
  is no longer a silent drift: the summary shows the moving range and the pins
  are visible as Set/Unset state. If it ever feels wrong, pin an edge.
- **Adding to the tray still does not clear the range.** The cut outranks it and
  the summary now says so, which is a better answer than deleting work the user
  is midway through.
- **`_mobActivePreset` and friends still exist.** They are mirrors, not owners.
  Removing them entirely means renaming ~30 read sites; the value is in one
  writer, not in the rename.
