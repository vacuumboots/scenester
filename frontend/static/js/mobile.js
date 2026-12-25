/**
 * The mobile editor controls: playhead marks, nudges, presets, loop,
 * the option sheet's mirror of the export settings, and the snap previews.
 */

import { fmtTime } from "./dom.js";
import { watchHeadHeight } from "./editor.js";
import { captionColor, captionPosition, captionSize, captionStyle, captionsAvailable, downloadClip } from "./export.js";
import { activeLineIdx, findLineAt, setActiveLine } from "./lines.js";
import { playClip, seekVideoTo } from "./player.js";
import { MIN_CLIP_SECONDS, S, applySelection, sel, selDuration, selEmpty, sliderEnd, sliderStart, state } from "./store.js";
import { renderCutTray, stopCutPreview, syncCutAddButton } from "./tray.js";

export var mobEls = {};               // cached DOM refs (filled at init)
var mobFlashTimer = null;      // "just-marked" button flash timeout

/** _mobBrowse is derived from the selection, never assigned directly. */
function mobSyncBrowse() {
  S.mobBrowse = (typeof sel !== "undefined") ? (!sel.startPinned && !sel.endPinned)
                                           : (!S.mobStartSet && !S.mobEndSet);
}

// ── DOM caching ────────────────────────────────────────────────────────

function mobCacheDom() {
  mobEls.video = document.getElementById("preview-video");
  mobEls.timeStart = document.getElementById("mob-time-start");
  mobEls.timeEnd = document.getElementById("mob-time-end");
  mobEls.timeDur = document.getElementById("mob-time-dur");
  mobEls.inputStart = document.getElementById("mob-input-start");
  mobEls.inputEnd = document.getElementById("mob-input-end");
  mobEls.nudgeStart = document.getElementById("nudge-group-start");
  mobEls.nudgeEnd = document.getElementById("nudge-group-end");
  mobEls.overviewFill = document.getElementById("mob-overview-fill");
  mobEls.overviewHead = document.getElementById("mob-overview-head");
  mobEls.btnDownload = document.getElementById("mob-btn-download");
  mobEls.btnLoop = document.getElementById("mob-btn-loop");
  mobEls.btnStart = document.getElementById("mob-btn-start");
  mobEls.btnEnd = document.getElementById("mob-btn-end");
  mobEls.snapStart = document.getElementById("mob-snap-start");
  mobEls.snapStartImg = document.getElementById("mob-snap-start-img");
  mobEls.snapEnd = document.getElementById("mob-snap-end");
  mobEls.snapEndImg = document.getElementById("mob-snap-end-img");
  mobEls.btnUnsetStart = document.getElementById("mob-btn-unset-start");
  mobEls.btnUnsetEnd = document.getElementById("mob-btn-unset-end");
  mobEls.progress = document.getElementById("mob-clip-progress");
  mobEls.progressFill = document.getElementById("mob-clip-progress-fill");
  mobEls.progressText = document.getElementById("mob-clip-progress-text");
  mobEls.status = document.getElementById("mob-clip-status");
  mobEls.presetBtns = document.querySelectorAll(".mob-preset-btn");
  mobEls.rangeSummary = document.getElementById("range-summary");
}

// ── Lifecycle ──────────────────────────────────────────────────────────

/**
 * Called from editor.js showDetailView() on mobile viewports.
 * Idempotent-safe: re-caches DOM and re-wires listeners every call.
 */
export function initMobileDetail(item) {
  mobCacheDom();
  if (mobFlashTimer) { clearTimeout(mobFlashTimer); mobFlashTimer = null; }
  mobBindEdgeInputs();
  mobRenderEdgeInputs(true);

  mobLast = null;  // force full render on entry
  mobHideSnap("start");
  mobHideSnap("end");
  // A freshly opened film is paused on its first frame: offer the play pill.
  mobShowPlayHint();

  var vid = mobEls.video;
  if (vid) {
    vid.removeEventListener("timeupdate", mobOnTimeUpdate);
    vid.removeEventListener("seeked", mobOnTimeUpdate);
    vid.removeEventListener("pause", mobOnPlayPause);
    vid.removeEventListener("play", mobOnPlayPause);
    vid.addEventListener("timeupdate", mobOnTimeUpdate);
    vid.addEventListener("seeked", mobOnTimeUpdate);
    vid.addEventListener("pause", mobOnPlayPause);
    vid.addEventListener("play", mobOnPlayPause);
  }

  // Default: FREE — neither edge pinned, empty range. allowEmpty because the
  // owner otherwise seeds a 1s pair, and a fresh film must not arrive with a
  // clip already marked.
  applySelection({ start: 0, end: 0, startPinned: false, endPinned: false,
                   preset: 0, source: "none", allowEmpty: true });

  if (mobEls.status) mobEls.status.textContent = "";
  // A cut belongs to one item: a new detail view starts with an empty tray,
  // unless a Lines-mode basket is handing one over.
  if (typeof S.cutRanges !== "undefined") {
    var pendingCut = (typeof S.pendingCutRanges !== "undefined") ? S.pendingCutRanges : null;
    S.cutRanges = (pendingCut && pendingCut.length) ? pendingCut.slice() : [];
    if (typeof S.pendingCutRanges !== "undefined") S.pendingCutRanges = null;
    S.cutAddState = null;
  }
  if (typeof renderCutTray === "function") renderCutTray();
  // The sticky mark pair rides under the pinned head, whose height depends on
  // the viewport and on whether the film strip is open.
  if (typeof watchHeadHeight === "function") watchHeadHeight();
  mobRender();
}

/** Called from editor.js goBack()/goHome(). Removes listeners, clears timers. */
export function destroyMobileDetail() {
  if (mobFlashTimer) { clearTimeout(mobFlashTimer); mobFlashTimer = null; }
  var vid = mobEls.video;
  if (vid) {
    vid.removeEventListener("timeupdate", mobOnTimeUpdate);
    vid.removeEventListener("seeked", mobOnTimeUpdate);
    vid.removeEventListener("pause", mobOnPlayPause);
    vid.removeEventListener("play", mobOnPlayPause);
  }
  applySelection({ start: 0, end: 0, startPinned: false, endPinned: false,
                   preset: 0, source: "none", allowEmpty: true });
  if (typeof stopCutPreview === "function") stopCutPreview();
}

// ── Follow driver ──────────────────────────────────────────────────────

/**
 * timeupdate + seeked handler on the shared video.
 *
 * FOUR modes (decided by the two edge flags):
 * 1. NEITHER pinned (_mobBrowse): center the range window on the playhead,
 *    preserving duration — "range follows wherever I look/scrub".
 * 2. Start pinned, end free: END rides the playhead (clip grows as you
 *    watch); start stays. This is the natural "mark start, play, clip
 *    extends until I tap Set End" flow.
 * 3. End pinned, start free: START rides the playhead (after Unset Start).
 * 4. BOTH pinned: anchored — no-op.
 *
 * NEVER seeks or writes vid.currentTime here — that would loop forever.
 * Setters only update state + desktop readouts.
 */
function mobOnTimeUpdate() {
  var vid = mobEls.video;
  if (!vid || !vid.duration || isNaN(vid.duration) || vid.duration <= 0) return;

  var ct = vid.currentTime;
  var maxDur = state.mediaDuration > 0 ? state.mediaDuration : vid.duration;

  // Follow ticks are NOT user selections: they keep the loop arm and do not
  // claim a source, so pressing play does not silently disarm or re-attribute.
  if (!sel.startPinned && !sel.endPinned) {
    // Browse mode: center the window on the playhead. In FREE mode nothing
    // is selected (0-length window) so there's nothing to center — skip.
    var dur = sel.end - sel.start;
    if (dur > maxDur) dur = maxDur;
    if (dur > 0.04) {
      var start = Math.max(0, Math.min(maxDur - dur, ct - (dur / 2)));
      applySelection({ start: start, end: start + dur, keepLoop: true });
    }
  } else if (sel.startPinned && !sel.endPinned) {
    // End rides the playhead (start pinned)
    applySelection({ end: Math.max(sel.start + 0.04, Math.min(maxDur, ct)), keepLoop: true });
  } else if (!sel.startPinned && sel.endPinned) {
    // Start rides the playhead (end pinned)
    applySelection({ start: Math.max(0, Math.min(sel.end - 0.04, ct)), keepLoop: true });
  }
  // Both pinned: anchored, nothing to do.
  // Caption-line follow: keep the active line highlighted while scrubbing
  // (no-op when no lines are loaded).
  if (S.captionLines && S.captionLines.length) {
    var li = findLineAt(ct);
    if (li !== activeLineIdx) setActiveLine(li, false);
  }
  mobRender();
}

/** Play/pause both just re-render (loop button label + unset visibility). */
function mobOnPlayPause() {
  // The hint is for the opening frame only: once anything is playing it goes
  // and does not come back for a pause mid-film (you know where the play
  // button is by then).
  var vid = mobEls.video;
  if (vid && !vid.paused) mobHidePlayHint();
  mobRender();
}

/** Start the preview from the hint pill over the opening frame. */
export function mobPlayHint() {
  var vid = mobEls.video || document.getElementById("preview-video");
  if (!vid) return;
  mobHidePlayHint();
  var p = vid.play();
  if (p && p.catch) p.catch(function() {});
}

function mobHidePlayHint() {
  var h = document.getElementById("play-hint");
  if (h) h.hidden = true;
}

function mobShowPlayHint() {
  var h = document.getElementById("play-hint");
  if (h) h.hidden = false;
}

// ── Mark buttons ───────────────────────────────────────────────────────

/** Mark the start edge at an explicit time (Set Start button AND
 *  film-strip tap). Free mode marks start only (end rides the playhead);
 *  a preset pins start and auto-sets end = start + preset. */
function mobMarkStartAt(t) {
  var note = "";
  // A pinned end survives only if it is still ahead of the new start. When it is
  // not, the pin is dropped (the end rides the playhead again) and the status
  // line says so — leaving it pinned presented a deliberate-looking 1s clip.
  var keepEnd = sel.endPinned && sel.end > t + 0.04;
  if (sel.endPinned && !keepEnd) note = "Start moved past the end — End follows the playhead";

  var patch = { start: t, startPinned: true, source: "marks" };
  if (sel.preset > 0) {
    patch.end = Math.min(t + sel.preset, state.mediaDuration);
    patch.endPinned = true;
  } else if (!keepEnd) {
    patch.endPinned = false;
  }
  applySelection(patch);

  mobFlash(mobEls.btnStart);
  if (mobEls.status) mobEls.status.textContent = note;
  mobRefreshSnap("start");
  if (patch.endPinned) mobRefreshSnap("end");
}

export function mobMarkStart() {
  var vid = mobEls.video;
  if (!vid) return;
  mobMarkStartAt(vid.currentTime);
}

/** Mark the end edge at an explicit time (Set End button AND film-strip
 *  shift+click). Guards against end <= start when start is pinned. */
function mobMarkEndAt(t) {
  var vid = mobEls.video;
  if (sel.startPinned && t <= sel.start + 0.04) {
    if (mobEls.status) mobEls.status.textContent = "End must be after start";
    return;
  }
  // Do NOT pin the start here: marking only the end must leave the start free
  // to ride the playhead. Pinning it at 0 armed a clip from the top of the film
  // from a single tap, and froze the range because both edges then read pinned.
  applySelection({ end: t, endPinned: true, source: "marks" });
  if (vid) vid.pause();
  mobFlash(mobEls.btnEnd);
  if (mobEls.status) mobEls.status.textContent = "";
  mobRefreshSnap("end");
}

export function mobMarkEnd() {
  var vid = mobEls.video;
  if (!vid) return;
  mobMarkEndAt(vid.currentTime);
}

// ── Unset buttons ──────────────────────────────────────────────────────

/** Clear the start mark. The start edge rides the playhead again
 *  (end stays pinned if set); if nothing is pinned, back to browse mode. */
export function mobUnsetStart() {
  applySelection({ startPinned: false, source: "marks" });
  mobOnTimeUpdate(); // immediately apply ride/browse to the current playhead
  if (mobEls.status) mobEls.status.textContent = "Start unset — follows the playhead";
  mobHideSnap("start");
}

/** Clear the end mark. The end edge rides the playhead again
 *  (start stays pinned if set); if nothing is pinned, back to browse mode. */
export function mobUnsetEnd() {
  applySelection({ endPinned: false, source: "marks" });
  mobOnTimeUpdate();
  if (mobEls.status) mobEls.status.textContent = "End unset — follows the playhead";
  mobHideSnap("end");
}

// ── Editable edge times (control row) ──────────────────────────────────
// The fields under Set Start / Set End are the numbers the bar used to print as
// IN / OUT, made editable: type a time and that edge moves there. m:ss.ff (and
// h:mm:ss.ff past an hour) so one frame is visible in the number.

/** 0 -> "0:00.00", 75.25 -> "1:15.25", 3725.5 -> "1:02:05.50" */
function mobFmtEdge(t) {
  if (t == null || isNaN(t)) return "";
  t = Math.max(0, t);
  var h = Math.floor(t / 3600);
  var m = Math.floor((t % 3600) / 60);
  var s = t - h * 3600 - m * 60;
  var ss = (s < 10 ? "0" : "") + s.toFixed(2);
  return (h ? h + ":" + (m < 10 ? "0" : "") + m : m) + ":" + ss;
}

/** Read a typed edge time as seconds, or null if it is not a time.
 *
 *  The phone number pad has no colon key, so the colon is optional:
 *    - with a colon: 1:15.25, 1:02:05.5, 1:15
 *    - a decimal and no colon: 75.25 -> 75.25s
 *    - digits only, right-aligned: the last two digits are hundredths once
 *      there are five or more, and seconds before that:
 *        75 -> 1:15    105 -> 1:05    10525 -> 1:05.25   1051250 -> 1:05:12.50
 */
function mobParseEdge(str) {
  var s = String(str == null ? "" : str).trim().replace(",", ".");
  if (!s) return null;
  if (s.indexOf(":") < 0) {
    if (/^\d+\.\d*$/.test(s) || /^\.\d+$/.test(s)) return parseFloat(s);
    if (!/^\d+$/.test(s)) return null;
    var d = s.replace(/^0+(?=\d)/, "");
    if (d.length <= 2) return parseFloat(d);
    var ff = 0;
    if (d.length >= 5) { ff = parseInt(d.slice(-2), 10) / 100; d = d.slice(0, -2); }
    var ss = parseInt(d.slice(-2), 10); d = d.slice(0, -2);
    var mm = d.length ? parseInt(d.slice(-2), 10) : 0; d = d.slice(0, -2);
    var hh = d.length ? parseInt(d, 10) : 0;
    var out = hh * 3600 + mm * 60 + ss + ff;
    return isNaN(out) ? null : out;
  }
  var parts = s.split(":");
  if (parts.length > 3) return null;
  var total = 0;
  for (var i = 0; i < parts.length; i++) {
    if (!/^(\d+(\.\d*)?|\.\d+)$/.test(parts[i])) return null;
    total = total * 60 + parseFloat(parts[i]);
  }
  return isNaN(total) ? null : total;
}

/** Paint both fields from the selection, skipping whichever one is being typed
 *  in. `force` is for the commit path, where the field is being rewritten with
 *  the value that was accepted (or reverted). */
function mobRenderEdgeInputs(force) {
  var active = document.activeElement;
  var s = mobEls.inputStart, e = mobEls.inputEnd;
  if (s && (force || active !== s)) s.value = sel.startPinned ? mobFmtEdge(sel.start) : "";
  if (e && (force || active !== e)) e.value = sel.endPinned ? mobFmtEdge(sel.end) : "";
}

/** Commit a typed edge time. Out-of-range or inverted input is rejected with a
 *  reason and the field reverts: never silently seeds the other edge (which is
 *  what applySelection does with end <= start). */
function mobApplyEdgeInput(which) {
  var input = which === "start" ? mobEls.inputStart : mobEls.inputEnd;
  if (!input) return;
  var raw = input.value.trim();
  if (!raw) { mobRenderEdgeInputs(true); return; }
  var t = mobParseEdge(raw);
  var dur = state.mediaDuration > 0 ? state.mediaDuration : 0;
  var bad = "";
  if (t == null) bad = "Time not understood — type digits, e.g. 10525 for 1:05.25";
  else if (t < 0 || (dur && t > dur + 0.5)) bad = "Outside the film";
  else if (which === "start" && sel.endPinned && t > sel.end - 0.04) bad = "Start must be before End";
  else if (which === "end" && sel.startPinned && t < sel.start + 0.04) bad = "End must be after Start";
  if (bad) {
    if (mobEls.status) mobEls.status.textContent = bad;
    mobRenderEdgeInputs(true);
    return;
  }
  var t2 = Math.round(t * 100) / 100;
  if (which === "start") {
    applySelection({ start: t2, startPinned: true, source: "marks" });
    mobRefreshSnap("start");
  } else {
    applySelection({ end: t2, endPinned: true, source: "marks" });
    mobRefreshSnap("end");
  }
  if (mobEls.status) mobEls.status.textContent = "";
  seekVideoTo(t2);
  mobRenderEdgeInputs(true);
}

/** Enter commits, blur commits. Bound once per node. */
function mobBindEdgeInputs() {
  var pairs = [["inputStart", "start"], ["inputEnd", "end"]];
  for (var i = 0; i < pairs.length; i++) {
    var el = mobEls[pairs[i][0]];
    if (!el || el._mobBound) continue;
    el._mobBound = true;
    (function (node, which) {
      node.addEventListener("focus", function () { try { node.select(); } catch (e) {} });
      node.addEventListener("blur", function () { mobApplyEdgeInput(which); });
      node.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter") { ev.preventDefault(); node.blur(); }
      });
    })(el, pairs[i][1]);
  }
}

// ── Frame snapshots (marked edge previews) ─────────────────────────────

/** Fetch and show the frame at a marked edge via api/frame (server-side
 *  ffmpeg extraction — the same endpoint the desktop frame strip uses).
 *  Tap-driven only (mark/nudge buttons); never called from the follow
 *  driver, which would hammer the server on every timeupdate. */
function mobRefreshSnap(edge) {
  var wrap = edge === "start" ? mobEls.snapStart : mobEls.snapEnd;
  var img = edge === "start" ? mobEls.snapStartImg : mobEls.snapEndImg;
  if (!wrap || !img) return;
  var item = state.currentItem;
  if (!item || !item.media_id) return;
  var t = edge === "start" ? sliderStart : sliderEnd;
  if (t == null || isNaN(t) || t < 0) return;
  wrap.style.display = "block";
  wrap.classList.add("mob-snap-loading");
  img.onload = function() { wrap.classList.remove("mob-snap-loading"); };
  img.onerror = function() {
    wrap.classList.remove("mob-snap-loading");
    wrap.style.display = "none";
  };
  img.src = "api/frame/" + item.media_id + "?t=" + t.toFixed(2);
}

/** Refresh the IN/OUT frame previews from the selection, and hide the ones that
 *  are not pinned. Called after any action that MOVES an edge by hand (mark,
 *  nudge, beat tap, line tap, keyboard). Deliberately NOT from the
 *  playhead-follow ticks: a riding edge changes every tick, so it would fetch a
 *  frame four times a second. */
export function mobSyncSnaps() {
  if (!mobEls.snapStart) return;
  if (sel.startPinned) mobRefreshSnap("start"); else mobHideSnap("start");
  if (sel.endPinned) mobRefreshSnap("end"); else mobHideSnap("end");
}

function mobHideSnap(edge) {
  var wrap = edge === "start" ? mobEls.snapStart : mobEls.snapEnd;
  if (wrap) wrap.style.display = "none";
}

/** Tap an IN/OUT thumbnail to jump the playhead to that edge. */
export function mobJumpToSnap(edge) {
  var vid = mobEls.video;
  if (!vid) return;
  var t = edge === "start" ? sliderStart : sliderEnd;
  if (t == null || isNaN(t)) return;
  seekVideoTo(t);
}

/** Nudge the playhead; the timeupdate listener follows while _mobBrowse. */
export function mobSkip(delta) {
  var vid = mobEls.video;
  if (!vid) return;
  var maxT = state.mediaDuration > 0 ? state.mediaDuration : (vid.duration || 0);
  var t = Math.max(0, Math.min(maxT, vid.currentTime + delta));
  vid.currentTime = t;
}

// ── Nudge rows ─────────────────────────────────────────────────────────

// Each nudge changes the edge time, which is a new /api/frame cache key, so
// holding the button fired one cold ffmpeg seek into a multi-GB file per tap.
// Wait for the tapping to stop instead.
var snapTimers = {};
function mobRefreshSnapDebounced(which) {
  clearTimeout(snapTimers[which]);
  snapTimers[which] = setTimeout(function() { mobRefreshSnap(which); }, 500);
}

export function mobNudgeStart(delta) {
  var dur = selDuration();
  var locked = sel.preset > 0 && sel.startPinned && sel.endPinned && dur > 0;
  if (locked) {
    // Preset lock: slide the WHOLE window so the locked duration is kept —
    // nudging the start moves the end along with it.
    var ns = Math.max(0, Math.min(state.mediaDuration - dur, sel.start + delta));
    applySelection({ start: ns, end: ns + dur, startPinned: true, endPinned: true,
                     source: "preset" });
    mobRefreshSnap("end"); // the end slid too — refresh its frame
  } else {
    // Free mode: only the start moves. A PINNED end is a hard boundary; an
    // unpinned (playhead-riding) end leaves the start free to move forward —
    // the end re-anchors to the playhead on the seek below. This is what
    // makes +1f/+5s/+10s/+30s work right after Set Start (previously they
    // were clamped to end - 0.04 == the start, so they did nothing).
    var maxS = sel.endPinned ? (sel.end - 0.04) : state.mediaDuration;
    applySelection({ start: Math.max(0, Math.min(maxS, sel.start + delta)),
                     startPinned: true, source: "marks" });
  }
  seekVideoTo(sel.start);
  mobRefreshSnapDebounced("start");
}

export function mobNudgeEnd(delta) {
  var dur = selDuration();
  var locked = sel.preset > 0 && sel.startPinned && sel.endPinned && dur > 0;
  if (locked) {
    // Preset lock: slide the whole window (the start moves with the end).
    var ns = Math.max(0, Math.min(state.mediaDuration - dur, sel.start + delta));
    applySelection({ start: ns, end: ns + dur, startPinned: true, endPinned: true,
                     source: "preset" });
    mobRefreshSnap("start"); // the start slid too — refresh its frame
  } else {
    // Free mode: only the end moves. A PINNED start is a hard floor; an
    // unpinned (playhead-riding) start leaves the end free to move back —
    // symmetric with the start row (the start re-anchors on the seek below).
    var minE = sel.startPinned ? (sel.start + 0.04) : 0;
    applySelection({ end: Math.max(minE, Math.min(state.mediaDuration, sel.end + delta)),
                     endPinned: true, source: "marks" });
  }
  seekVideoTo(sel.end);
  mobRefreshSnapDebounced("end");
}

// ── Preset chips ───────────────────────────────────────────────────────

function mobClearSelection() {
  applySelection({ start: 0, end: 0, startPinned: false, endPinned: false,
                   preset: 0, source: "none", allowEmpty: true });
  mobHideSnap("start");
  mobHideSnap("end");
  if (mobEls.status) mobEls.status.textContent = "";
}

export function mobPreset(duration) {
  if (duration === 0 || sel.preset === duration) {
    // Free (or deselect): no locked duration — clear any selection.
    mobClearSelection();
    return;
  }
  // In browse mode (nothing pinned) the anchor is the playhead — "I want N
  // seconds starting from where I'm looking". Otherwise keep the current start.
  var vid = mobEls.video;
  var start = selEmpty() && vid ? vid.currentTime : sel.start;
  applySelection({
    start: start,
    end: Math.min(start + duration, state.mediaDuration),
    startPinned: true, endPinned: true,
    preset: duration, source: "preset",
  });
}

// ── Actions ────────────────────────────────────────────────────────────

export function mobLoop() {
  playClip(); // player.js toggles the armed flag and starts/stops the range
  mobRender();
}

/** Show or hide the 1s / 1f nudge rows (the button under the two readouts).
 *  Collapsed by default: a beat or a line already lands on the edges, and the
 *  nudges cost two rows of the pinned head while they are open. */
export function toggleFineTune() {
  var row = document.getElementById("nudge-row");
  var btn = document.getElementById("btn-fine-toggle");
  if (!row) return;
  row.hidden = !row.hidden;
  if (btn) btn.setAttribute("aria-expanded", row.hidden ? "false" : "true");
}

export function mobDownload() {
  mobShowProgress();
  downloadClip(); // export.js writes progress directly to #mob-clip-progress*
}

// ── Progress display (export.js writes #mob-clip-progress* directly) ───

function mobShowProgress() {
  if (mobEls.progress) mobEls.progress.style.display = "block";
  if (mobEls.progressFill) mobEls.progressFill.style.width = "0%";
  if (mobEls.progressText) mobEls.progressText.textContent = "Starting clip...";
}

// ── Render ─────────────────────────────────────────────────────────────

// Last-rendered values for dirty-checking. _mobRender is called on every
// timeupdate/seeked (~4Hz during playback); without this cache it rewrites
// ~10 DOM nodes per tick even when nothing changed (e.g. both edges pinned).
// Values only get written when they actually differ from what's on screen.
export var mobLast = null;

export function mobRender() {
  var unselected = !S.mobStartSet && !S.mobEndSet;
  var dur = unselected ? 0 : (sliderEnd - sliderStart);
  var s = unselected ? "0:00" : fmtTime(sliderStart);
  var e = unselected ? "0:00" : fmtTime(sliderEnd);
  var d = unselected ? "any length" : (dur.toFixed(1) + "s");

  if (!mobLast) {
    mobLast = { start: "", end: "", dur: "", ovL: null, ovW: null,
                 dl: null, dlDisabled: null, preset: -1, loop: null,
                 loopArmed: null, us: null, ue: null, rs: null,
                 si: null, ei: null, ns: null, ne: null };
  }

  // Range summary: the resulting clip shown once both edges are set.
  // It also carries the two facts you could not read off the screen before:
  // whether the cut has taken over the export, and whether loop is armed.
  // Without the first, this line describes a range the button will not render.
  var cutN = (typeof S.cutRanges !== "undefined" && S.cutRanges) ? S.cutRanges.length : 0;
  if (mobEls.rangeSummary) {
    var rs;
    if (unselected) {
      rs = "";
    } else {
      rs = fmtTime(sliderStart) + " → " + fmtTime(sliderEnd) + " · " + dur.toFixed(1) + "s";
    }
    var tags = [];
    if (cutN > 0) tags.push("cut wins");
    if (S.loopPlayback) tags.push("loop");
    if (tags.length) rs = rs ? rs + " · " + tags.join(" · ") : tags.join(" · ");
    if (rs !== mobLast.rs) {
      mobEls.rangeSummary.textContent = rs;
      mobLast.rs = rs;
    }
  }

  if (mobEls.timeStart && s !== mobLast.start) {
    mobEls.timeStart.textContent = s;
    mobLast.start = s;
  }
  if (mobEls.timeEnd && e !== mobLast.end) {
    mobEls.timeEnd.textContent = e;
    mobLast.end = e;
  }
  if (mobEls.timeDur && d !== mobLast.dur) {
    mobEls.timeDur.textContent = d;
    mobLast.dur = d;
  }

  // A nudge group is dead while its edge is unset: there is nothing to move,
  // and leaving it live reads as a button that did nothing.
  if (mobEls.nudgeStart && mobLast.ns !== sel.startPinned) {
    mobEls.nudgeStart.classList.toggle("is-off", !sel.startPinned);
    mobLast.ns = sel.startPinned;
  }
  if (mobEls.nudgeEnd && mobLast.ne !== sel.endPinned) {
    mobEls.nudgeEnd.classList.toggle("is-off", !sel.endPinned);
    mobLast.ne = sel.endPinned;
  }

  // The control row's editable edge times. Same dirty check as the readouts:
  // this runs on every 4 Hz tick while an edge rides the playhead, and the
  // field being typed in is left alone.
  if (mobEls.inputStart || mobEls.inputEnd) {
    var activeEl = document.activeElement;
    var si = sel.startPinned ? mobFmtEdge(sel.start) : "";
    var ei = sel.endPinned ? mobFmtEdge(sel.end) : "";
    if (mobEls.inputStart && si !== mobLast.si && activeEl !== mobEls.inputStart) {
      mobEls.inputStart.value = si;
      mobLast.si = si;
    }
    if (mobEls.inputEnd && ei !== mobLast.ei && activeEl !== mobEls.inputEnd) {
      mobEls.inputEnd.value = ei;
      mobLast.ei = ei;
    }
  }

  var md = state.mediaDuration > 0 ? state.mediaDuration : 0;
  if (mobEls.overviewFill && md > 0) {
    var pStart = 0;
    var pEnd = 0;
    if (!unselected) {
      pStart = Math.max(0, Math.min(100, (sliderStart / md) * 100));
      pEnd = Math.max(pStart, Math.min(100, (sliderEnd / md) * 100));
    }
    var ovL = pStart + "%";
    var ovW = (pEnd - pStart) + "%";
    if (ovL !== mobLast.ovL) { mobEls.overviewFill.style.left = ovL; mobLast.ovL = ovL; }
    if (ovW !== mobLast.ovW) { mobEls.overviewFill.style.width = ovW; mobLast.ovW = ovW; }
  }
  // The playhead is its own mark, so the ribbon answers "where am I" and "what
  // have I got" without pretending they are the same thing.
  if (mobEls.overviewHead && md > 0 && mobEls.video) {
    var phPct = Math.max(0, Math.min(100, (mobEls.video.currentTime / md) * 100));
    var phStr = phPct + "%";
    if (phStr !== mobLast.ph) { mobEls.overviewHead.style.left = phStr; mobLast.ph = phStr; }
  }

  if (mobEls.btnDownload) {
    // Same floor as the backend: marking one edge leaves a 0.04s seed range,
    // which used to pass a bare `dur <= 0` test and arm Download with a 40ms
    // clip. Anything under MIN_CLIP_SECONDS is not a clip.
    var minClip = (typeof MIN_CLIP_SECONDS === "number") ? MIN_CLIP_SECONDS : 0.5;
    var dlDisabled;
    var dlLabel;
    if (cutN > 0) {
      // A populated cut is exportable on its own, whatever the current marks.
      dlDisabled = false;
      dlLabel = "Make cut (" + cutN + ")";
    } else if (dur < minClip || !S.mobStartSet || !S.mobEndSet) {
      dlDisabled = true;
      // The label names the outcome (an export), not the setup step. Disabled
      // colour is what says there is no range yet.
      dlLabel = "Export clip";
    } else {
      // No "(captions + vertical)" suffix any more: the footer pills beside
      // this button are lit for exactly that state, so repeating it here only
      // stole width from the label. The length is on the control because a
      // phone pass tapped "Set clip" and got a 15 s file it had not been shown
      // the size of.
      dlDisabled = false;
      dlLabel = "Export clip · " + dur.toFixed(1) + "s";
    }
    if (dlDisabled !== mobLast.dlDisabled) {
      mobEls.btnDownload.disabled = dlDisabled;
      mobLast.dlDisabled = dlDisabled;
    }
    if (dlLabel !== mobLast.dl) {
      mobEls.btnDownload.textContent = dlLabel;
      mobLast.dl = dlLabel;
    }
  }

  // Preset chip highlight — only re-loop when the active preset changed
  if (mobEls.presetBtns && S.mobActivePreset !== mobLast.preset) {
    for (var i = 0; i < mobEls.presetBtns.length; i++) {
      var b = mobEls.presetBtns[i];
      var pd = parseFloat(b.getAttribute("data-dur")) || 0;
      if (S.mobActivePreset === pd) b.classList.add("active");
      else b.classList.remove("active");
    }
    mobLast.preset = S.mobActivePreset;
  }

  // Loop button: shows whether loop is ARMED for this range, which is the
  // question you could not answer before (the old label encoded play-state, so
  // "🔁 Loop" meant armed-and-paused and also meant playing-without-loop).
  if (mobEls.btnLoop && mobEls.video) {
    var loopLabel = (S.loopPlayback && !mobEls.video.paused) ? "Looping" : "Loop";
    if (loopLabel !== mobLast.loop) {
      mobEls.btnLoop.textContent = loopLabel;
      mobLast.loop = loopLabel;
    }
    if (S.loopPlayback !== mobLast.loopArmed) {
      mobEls.btnLoop.classList.toggle("armed", S.loopPlayback);
      mobEls.btnLoop.setAttribute("aria-pressed", S.loopPlayback ? "true" : "false");
      mobLast.loopArmed = S.loopPlayback;
    }
  }

  // Unset buttons: visible only for pinned edges.
  if (mobEls.btnUnsetStart) {
    var us = S.mobStartSet ? "" : "none";
    if (us !== mobLast.us) { mobEls.btnUnsetStart.style.display = us; mobLast.us = us; }
  }
  if (mobEls.btnUnsetEnd) {
    var ue = S.mobEndSet ? "" : "none";
    if (ue !== mobLast.ue) { mobEls.btnUnsetEnd.style.display = ue; mobLast.ue = ue; }
  }
  // The row goes away entirely when neither edge is pinned, so a fresh range
  // does not leave an empty strip under the set pair.
  var unsetRow = document.getElementById("mob-unset-row");
  if (unsetRow) {
    var rowShown = !!(S.mobStartSet || S.mobEndSet);
    if (rowShown === unsetRow.hidden) unsetRow.hidden = !rowShown;
  }

  // (the old mobile bottom-sheet default fought the collapsed design).

  // Cheap + dirty-checked inside: keeps the "Add current range" button in step
  // with whether an edge pair is marked, without rewriting the tray list on
  // every timeupdate.
  if (typeof syncCutAddButton === "function") syncCutAddButton();

  mobRenderCaptionOpts();
}

// Mirror the caption presets into the Options rows; the whole block is shown
// only while captions are enabled. Reads the shared state only, so the state has
// exactly one owner (_captionPosition / _captionSize / _captionColor /
// _captionStyle) and this function only paints it.
export function mobRenderCaptionOpts() {
  var block = document.getElementById("mob-caption-opts");
  if (block) block.style.display = S.captionsEnabled ? "" : "none";
  // The sheet's group heading goes with the block: "CAPTION STYLE" above
  // nothing is worse than no heading. It also hides when the film has no
  // subtitle file at all (captionsAvailable is set on item load).
  var group = document.getElementById("mob-opt-captions");
  if (group) {
    var avail = (typeof captionsAvailable === "boolean") ? captionsAvailable : true;
    group.style.display = (S.captionsEnabled && avail) ? "" : "none";
  }
  mobMarkActive(".cap-pos-btn", "data-pos", captionPosition);
  mobMarkActive(".cap-size-btn", "data-size", captionSize);
  mobMarkActive(".cap-colour-btn", "data-colour", captionColor);
  mobMarkActive(".cap-style-btn", "data-style", captionStyle);
}

function mobMarkActive(selector, attr, value) {
  var btns = document.querySelectorAll(selector);
  for (var i = 0; i < btns.length; i++) {
    btns[i].classList.toggle("active", btns[i].getAttribute(attr) === value);
  }
}

// ── Helpers ────────────────────────────────────────────────────────────

function mobFlash(btn) {
  if (!btn) return;
  if (mobFlashTimer) clearTimeout(mobFlashTimer);
  btn.classList.add("just-marked");
  mobFlashTimer = setTimeout(function() {
    btn.classList.remove("just-marked");
    mobFlashTimer = null;
  }, 600);
}
