/**
 * The one store: shared app state, the selection core and its rules.
 *
 * `sel` is the single selection object and `applySelection()` is its only
 * writer: values, pins, the locked duration and the loop arm are clamped once
 * there and every reader is re-derived on the way out (see
 * docs/SELECTION-STATE.md). `S` holds the state that more than one module
 * assigns; a value only one module owns stays a module-level binding instead.
 */

import { setActiveBeat } from "./beats.js";
import { captionsManual, updateToggleButtons } from "./export.js";
import { renderSelectedLines } from "./lines.js";
import { mobRender } from "./mobile.js";
import { updateStripRange } from "./ribbon.js";

// Shared mutable state: every field here is assigned from more than one module,
// so it lives on one object instead of being a module-level binding. Fields
// that one module owns (the selection bindings, the tray preview timer, ...)
// stay private to that module.
export const S = {
  cutAddState: null,
  pendingCutRanges: null,
  // Social media options
  captionsEnabled: false,
  // Multi-range cut: ordered source ranges accumulated in the editor, stitched
  // into ONE file by the backend. Order is the edit, so this list is never
  // sorted. Cleared when the detail view changes item or after a successful cut.
  cutRanges: [],
  // Mobile detection
  isMobile: false,
  // Transient seek target for jump-to-clip — consumed by onloadedmetadata.
  pendingSeek: null,
  histBackPending: false,
  videoReady: false,
  videoFailed: false,
  loopPlayback: false,
  captionLines: [],
  filteredIdx: [],
  selectedLineStart: -1,
  selectedLineEnd: -1,
  beats: [],
  beatsMediaId: null,
  pendingQuote: null,
  mobBrowse: true,
  // MIRRORS of sel.startPinned / sel.endPinned, written only by selMirror()
  // here; go through applySelection() rather than assigning these.
  mobStartSet: false,
  mobEndSet: false,
  mobActivePreset: 0,
};

export const state = {
  items: [],            // all library items
  currentItem: null,    // selected item metadata
  mediaDuration: 0,     // seconds (full movie duration for sliders)
};
// Clip range state — float precision for frame-accurate seeking
export var sliderStart = 0;
export var sliderEnd = 0;

// Shortest clip the UI will offer to encode. Marking only one edge leaves a
// 0.04s seed range on purpose (so the overview bar has something to draw), so
// the "is there a clip?" test must be a real duration, not dur > 0 — otherwise
// tapping Set Start alone arms Download with a 40ms clip. The backend enforces
// the same floor.
export var MIN_CLIP_SECONDS = 0.5;

export function clipRangeReady() {
  // Both edges must be marked. updateTimeDisplay() widens a single-mark seed to
  // a full second (so the overview bar has something to draw), which is above
  // MIN_CLIP_SECONDS and used to arm Download after one tap of Set Start.
  return S.mobStartSet === true && S.mobEndSet === true &&
         (sliderEnd - sliderStart) >= MIN_CLIP_SECONDS;
}
// A cut is an ordered list of ranges stitched into one file by the backend.
// The editor marks one range at a time; "+ Add this part" appends it.

export var MAX_CUT_RANGES = 12;
export var MAX_CUT_SECONDS = 300;

// ── Selection: the single owner ────────────────────────────────────────
// Three paths pick a clip (playhead marks, a beat tap, a line tap) and a fourth
// model — the cut tray — outranks all of them at export. Before this, seven
// variables with six writers and no shared authority described that state, so
// two selections could look active at once and a reader could observe a
// half-applied change. Analysis: docs/SELECTION-STATE.md.
//
// Now: `sel` owns the four facts (values, pins, locked duration, loop) and
// applySelection() is the ONLY writer. It clamps, then re-derives everything a
// reader can see: the summary tags, the button label, which line is selected,
// which beat row is active, whether captions are armed.
//
// The legacy globals below are MIRRORS: written only by _selMirror(), read
// everywhere else. Do not assign them directly — go through applySelection or
// the mirror will disagree with the truth.
export var sel = {
  start: 0,
  end: 0,
  startPinned: false,   // "the user chose this edge"
  endPinned: false,     // unpinned = rides the playhead
  preset: 0,            // locked duration in seconds, 0 = free
  loop: false,          // armed for THIS selection
  source: "none"        // "marks" | "beat" | "line" | "preset" | "follow" | "none"
};

// Every key must be presentable as "unchanged" with null, so a patch can set a
// value to 0/false without it reading as absent.
var SEL_UNSET = { start: null, end: null, startPinned: null, endPinned: null,
                   preset: null, source: null, keepLoop: false, allowEmpty: false };

export function selEmpty() { return !sel.startPinned && !sel.endPinned; }
export function selDuration() { return Math.max(0, sel.end - sel.start); }

/** "cut" whenever the tray will be what the export uses. Stated, not inferred. */
function selMode() {
  return (typeof S.cutRanges !== "undefined" && S.cutRanges && S.cutRanges.length) ? "cut" : "range";
}

/**
 * The one writer. Returns the new selection.
 *
 * Rules that used to live in six places and now live here:
 * - clamp to the film and round to 1/100s
 * - a single pinned edge seeds the other to +1s, so one tap arms the export
 * - an empty selection is allowed (cleared range) but only when asked for
 * - ANY change disarms loop unless the caller says keepLoop (the Loop button,
 *   double-tap-to-preview, and the playhead-follow ticks are the only callers
 *   that keep it) — loop belongs to the selection
 */
export function applySelection(patch) {
  var p = Object.assign({}, SEL_UNSET, patch || {});
  var maxDur = state.mediaDuration > 0 ? state.mediaDuration : Infinity;

  var start = (p.start === null) ? sel.start : p.start;
  var end = (p.end === null) ? sel.end : p.end;
  var startPinned = (p.startPinned === null) ? sel.startPinned : !!p.startPinned;
  var endPinned = (p.endPinned === null) ? sel.endPinned : !!p.endPinned;

  start = Math.max(0, Math.min(maxDur, Math.round((+start || 0) * 100) / 100));
  end = Math.max(0, Math.min(maxDur, Math.round((+end || 0) * 100) / 100));
  if (!p.allowEmpty && end <= start) end = Math.min(maxDur, start + 1);

  // An edge that is no longer pinned must not sit behind the other one: drop the
  // pair back to something renderable rather than presenting a negative range.
  if (!p.allowEmpty && end < start) end = start;

  sel.start = start;
  sel.end = end;
  sel.startPinned = startPinned;
  sel.endPinned = endPinned;
  sel.preset = (p.preset === null) ? sel.preset : p.preset;
  sel.source = (p.source === null) ? sel.source : p.source;
  if (!p.keepLoop) sel.loop = false;

  selMirror();
  selDerive();
  return sel;
}

/** Loop arm changes go through here, never straight to the mirror. */
export function selSetLoop(on) {
  sel.loop = !!on;
  selMirror();
  if (typeof mobRender === "function") mobRender();
}

/**
 * Which beat row is the selection, derived from the range.
 *
 * tapBeat used to paint the row itself, so a range produced any other way (a
 * line tap, a nudge) left a stale row highlighted. Match on both edges because
 * a beat is exactly a start/end pair.
 */
function deriveActiveBeat() {
  if (typeof S.beats === "undefined" || !S.beats || !S.beats.length) return;
  var idx = -1;
  if (!selEmpty()) {
    for (var i = 0; i < S.beats.length; i++) {
      var b = S.beats[i];
      if (Math.abs(b.start - sel.start) < 0.5 && Math.abs(b.end - sel.end) < 0.5) { idx = i; break; }
    }
  }
  if (typeof setActiveBeat === "function") setActiveBeat(idx);
}

/** Push the truth into the legacy globals every reader still uses. */
function selMirror() {
  sliderStart = sel.start;
  sliderEnd = sel.end;
  S.mobStartSet = sel.startPinned;
  S.mobEndSet = sel.endPinned;
  S.mobActivePreset = sel.preset;
  S.loopPlayback = sel.loop;
  S.mobBrowse = !sel.startPinned && !sel.endPinned;
}

/** Recompute every derived reader. Cheap; called on each applySelection. */
function selDerive() {
  // Captions are armed by a line tap, and an inherited arm is dropped when the
  // selection stops being a line — but a toggle the user pressed themselves
  // sticks, because second-guessing that would be worse than the bug.
  if (sel.source === "line") {
    if (!S.captionsEnabled) {
      S.captionsEnabled = true;
      if (typeof updateToggleButtons === "function") updateToggleButtons();
    }
  } else if (S.captionsEnabled && !captionsManual) {
    S.captionsEnabled = false;
    if (typeof updateToggleButtons === "function") updateToggleButtons();
  }

  deriveLineSelection();
  if (typeof deriveActiveBeat === "function") deriveActiveBeat();
  if (typeof mobRender === "function") mobRender();
  updateStripRange();
}

/**
 * The Lines panel highlight is derived from the range, not remembered.
 *
 * A tap used to set _selectedLineStart/_selectedLineEnd and nothing else ever
 * changed them, so selecting by beat left the old line span glowing. Now the
 * span is "the contiguous lines the range covers", which is true whatever path
 * produced the range.
 */
function deriveLineSelection() {
  if (!S.captionLines || !S.captionLines.length || selEmpty()) {
    S.selectedLineStart = -1;
    S.selectedLineEnd = -1;
  } else {
    var first = -1, last = -1;
    for (var i = 0; i < S.captionLines.length; i++) {
      var l = S.captionLines[i];
      if (l.start >= sel.start - 0.05 && l.end <= sel.end + 0.05) {
        if (first < 0) first = i;
        last = i;
      }
    }
    S.selectedLineStart = first;
    S.selectedLineEnd = last;
  }
  if (typeof renderSelectedLines === "function") renderSelectedLines();
}

/** Kept for callers that only want the constraints re-applied (idempotent). */
function updateTimeDisplay() {
  applySelection({ keepLoop: true });
}

function setSliderStart(t, opts) {
  return applySelection(Object.assign({ start: t }, opts || {}));
}

function setSliderEnd(t, opts) {
  return applySelection(Object.assign({ end: t }, opts || {}));
}
