/**
 * The cut tray: up to twelve ranges and 300 s, ordered, previewed before
 * encoding, and preferred over the plain range at export (cut_tag, backend/clips.py).
 */

import { markBeatsInCut } from "./beats.js";
import { dom, fmtTime } from "./dom.js";
import { updateDownloadButton } from "./export.js";
import { markLinesInCut } from "./lines.js";
import { mobRender } from "./mobile.js";
import { paintOverviewTicks } from "./ribbon.js";
import { MAX_CUT_RANGES, MIN_CLIP_SECONDS, S, clipRangeReady, selSetLoop, sliderEnd, sliderStart } from "./store.js";

export function cutTotalSeconds() {
  var t = 0;
  for (var i = 0; i < S.cutRanges.length; i++) {
    t += (S.cutRanges[i].end - S.cutRanges[i].start);
  }
  return t;
}

export function syncCutAddButton() {
  var tray = document.getElementById("cut-tray");
  var addBtn = document.getElementById("cut-add");
  var prevBtn = document.getElementById("cut-preview");
  if (!tray || !addBtn) return;
  var n = S.cutRanges.length;
  var ready = clipRangeReady();
  var showTray = n > 0 || ready;
  var disabled = !ready || n >= MAX_CUT_RANGES;
  var label = ready
    ? (n >= MAX_CUT_RANGES ? "+ Clip is full (" + MAX_CUT_RANGES + ")" : "+ Add this part")
    : "+ Add this part (mark a start and end first)";
  var key = showTray + "|" + disabled + "|" + label + "|" + n;
  if (key === S.cutAddState) return;
  S.cutAddState = key;
  tray.style.display = showTray ? "" : "none";
  addBtn.disabled = disabled;
  addBtn.textContent = label;
  // Preview needs at least one range; one range is still worth hearing.
  if (prevBtn) prevBtn.disabled = n === 0;
}

/** The cut chip in the bar: bring the tray into view without moving the range. */
function focusCutTray() {
  var tray = document.getElementById("cut-tray");
  if (tray) tray.scrollIntoView({ block: "start", behavior: "smooth" });
}

export function renderCutTray() {
  // Any change to the edit invalidates a running preview (the queue is stale).
  if (typeof stopCutPreview === "function" && cutPreview) stopCutPreview();
  var list = document.getElementById("cut-list");
  var countEl = document.getElementById("cut-count");
  var totalEl = document.getElementById("cut-total");
  if (countEl) countEl.textContent = String(S.cutRanges.length);
  // "Clip · 1 ranges" was visible in a README screenshot, which is how a plural
  // bug gets read by strangers. The bar's status line always said it right.
  // "parts", not "ranges": a range is a cut-list word, a part is a piece of the
  // clip you are about to export.
  var countWord = document.getElementById("cut-count-word");
  if (countWord) countWord.textContent = S.cutRanges.length === 1 ? "part" : "parts";
  if (totalEl) totalEl.textContent = cutTotalSeconds().toFixed(1) + "s";
  // The bar carries the count, so the tray itself can stay scrolled out of
  // sight; the chip is how you get back to it.
  var _cutChip = document.getElementById("bar-cut");
  if (_cutChip) _cutChip.hidden = S.cutRanges.length === 0;
  var _cutChipN = document.getElementById("bar-cut-n");
  if (_cutChipN) _cutChipN.textContent = String(S.cutRanges.length);
  if (list) {
    var html = "";
    for (var i = 0; i < S.cutRanges.length; i++) {
      var r = S.cutRanges[i];
      html += "<div class='cut-row'>"
        + "<span class='cut-idx'>" + (i + 1) + "</span>"
        + "<span class='cut-span'>" + fmtTime(r.start) + " → " + fmtTime(r.end) + "</span>"
        + "<span class='cut-dur'>" + (r.end - r.start).toFixed(1) + "s</span>"
        + "<button class='cut-del' type='button' aria-label='Remove range " + (i + 1)
        + "' onclick='removeCutRange(" + i + ")'>✕</button>"
        + "</div>";
    }
    list.innerHTML = html;
  }
  syncCutAddButton();
  // Removing a range in the tray must untick its lines in the panel.
  if (typeof markLinesInCut === "function") markLinesInCut();
  if (typeof markBeatsInCut === "function") markBeatsInCut();
  if (typeof paintOverviewTicks === "function") paintOverviewTicks();
  // The tray IS the export when it is non-empty, so the summary tag and the
  // button label have to re-derive the moment it changes.
  if (typeof mobRender === "function") mobRender();
}

export function addRangeToCut() {
  if (!clipRangeReady()) {
    if (dom && dom.clipStatus) dom.clipStatus.textContent = "Mark a range of at least " + MIN_CLIP_SECONDS + "s first";
    return;
  }
  if (S.cutRanges.length >= MAX_CUT_RANGES) {
    if (dom && dom.clipStatus) dom.clipStatus.textContent = "A cut holds at most " + MAX_CUT_RANGES + " ranges";
    return;
  }
  var s = Math.max(0, sliderStart);
  var e = Math.max(s, sliderEnd);
  // An exact duplicate is a double tap, not an edit.
  for (var i = 0; i < S.cutRanges.length; i++) {
    if (Math.abs(S.cutRanges[i].start - s) < 0.02 && Math.abs(S.cutRanges[i].end - e) < 0.02) {
      if (dom && dom.clipStatus) dom.clipStatus.textContent = "That range is already in the cut";
      return;
    }
  }
  S.cutRanges.push({ start: s, end: e });
  renderCutTray();
  updateDownloadButton();
  if (dom && dom.clipStatus) {
    dom.clipStatus.textContent = S.cutRanges.length + " range" + (S.cutRanges.length === 1 ? "" : "s")
      + " in cut · " + cutTotalSeconds().toFixed(1) + "s";
  }
}

export function removeCutRange(i) {
  if (i < 0 || i >= S.cutRanges.length) return;
  S.cutRanges.splice(i, 1);
  renderCutTray();
  updateDownloadButton();
}

export function clearCut() {
  if (!S.cutRanges.length) return;
  S.cutRanges = [];
  renderCutTray();
  updateDownloadButton();
  if (dom && dom.clipStatus) dom.clipStatus.textContent = "Clip cleared";
}

// ── Cut preview ────────────────────────────────────────────────────────
// Plays the tray's ranges back to back in the source player, skipping between
// them. No encode, no temp file: the point is to judge the edit (and hear the
// cut points) before spending a render on it.

export var cutPreview = null;   // {ranges: [{start, end}], idx: int}

/**
 * Advance the cut preview for one playhead sample.
 * Returns {seek} to jump to the next range, {done: true} at the end of the cut,
 * or null when the playhead is still inside the current range. Pure apart from
 * the preview state and the button render, which is what makes it testable.
 */
export function cutPreviewStep(ct) {
  if (!cutPreview) return null;
  var pr = cutPreview.ranges[cutPreview.idx];
  // 0.03s early: timeupdate lands on frame boundaries, so waiting for the exact
  // end shows one extra frame of the outgoing range on every cut.
  if (!pr || ct < pr.end - 0.03) return null;
  if (cutPreview.idx + 1 < cutPreview.ranges.length) {
    cutPreview.idx += 1;
    renderCutPreviewState();
    return { seek: cutPreview.ranges[cutPreview.idx].start };
  }
  endCutPreview();
  return { done: true };
}

export function previewCut() {
  var vid = (dom && dom.previewVideo) ? dom.previewVideo : null;
  if (!vid) return;
  if (cutPreview) { stopCutPreview(); return; }
  if (!S.cutRanges.length) return;
  if (vid.readyState < 1) {
    if (dom.clipStatus) dom.clipStatus.textContent = "Video still loading...";
    return;
  }
  // Copy the ranges: editing the tray mid-preview must not shift the queue.
  cutPreview = {
    ranges: S.cutRanges.map(function(r) { return { start: r.start, end: r.end }; }),
    idx: 0
  };
  selSetLoop(false);      // the loop branch would fight the range skip
  vid.currentTime = cutPreview.ranges[0].start;
  // The player sits at the top of the sheet; the tray is below the fold.
  if (vid.scrollIntoView) vid.scrollIntoView({ block: "start", behavior: "smooth" });
  var p = vid.play();
  if (p && p.catch) {
    p.catch(function(err) {
      endCutPreview();
      if (dom.clipStatus) dom.clipStatus.textContent = "Playback failed: " + (err.message || "unknown error");
    });
  }
  renderCutPreviewState();
}

export function stopCutPreview() {
  endCutPreview();
  if (dom && dom.previewVideo && !dom.previewVideo.paused) dom.previewVideo.pause();
}

function endCutPreview() {
  cutPreview = null;
  renderCutPreviewState();
}

function renderCutPreviewState() {
  var btn = document.getElementById("cut-preview");
  if (btn) {
    if (cutPreview) {
      btn.textContent = "⏸ " + (cutPreview.idx + 1) + "/" + cutPreview.ranges.length;
      btn.classList.add("playing");
    } else {
      btn.textContent = "▶ Preview";
      btn.classList.remove("playing");
    }
  }
  if (cutPreview && dom && dom.clipStatus) {
    dom.clipStatus.textContent = "Previewing " + (cutPreview.idx + 1)
      + " of " + cutPreview.ranges.length;
  }
}

// ── Lines-mode cut basket ──────────────────────────────────────────────
// Tick lines from a Lines search, then open them as one cut. A cut is one
// source file, so a tick from a different title starts a fresh basket rather
// than silently mixing two films.

/** Which tray position covers this span? 0 when nothing does. */
export function cutOrderFor(start, end) {
  for (var i = 0; i < S.cutRanges.length; i++) {
    var r = S.cutRanges[i];
    if (start < r.end - 0.01 && end > r.start + 0.01) return i + 1;
  }
  return 0;
}

