/**
 * The Lines panel and the subtitle basket: parse SRT lines, tap or range
 * them into the tray, and merge touching ranges.
 */

import { dom, escHtml, fmtTime } from "./dom.js";
import { selectItem, setEditorTab, setPanelAvailable } from "./editor.js";
import { updateDownloadButton } from "./export.js";
import { mobLoop, mobSyncSnaps } from "./mobile.js";
import { seekVideoTo } from "./player.js";
import { MAX_CUT_RANGES, MAX_CUT_SECONDS, MIN_CLIP_SECONDS, S, applySelection, sel, state } from "./store.js";
import { cutOrderFor, cutTotalSeconds, removeCutRange, renderCutTray } from "./tray.js";

var quoteBasket = [];            // [{media_id, start, end, title, text}]
function basketKey(m) {
  return m.media_id + "@" + Number(m.start).toFixed(2) + "-" + Number(m.end).toFixed(2);
}

function inBasket(m) {
  var k = basketKey(m);
  for (var i = 0; i < quoteBasket.length; i++) {
    if (basketKey(quoteBasket[i]) === k) return i;
  }
  return -1;
}

// Sort by timestamp and merge lines that touch (gap <= 0.5s). Ticking three
// consecutive lines is one continuous beat, not three cuts 200ms apart, and
// chronological order is what a line-based cut almost always wants.
function mergeLineRanges(items) {
  var sorted = items.slice().sort(function(a, b) { return a.start - b.start; });
  var out = [];
  for (var i = 0; i < sorted.length; i++) {
    var r = sorted[i];
    var last = out[out.length - 1];
    if (last && r.start <= last.end + 0.5) {
      if (r.end > last.end) last.end = r.end;
    } else {
      out.push({ start: r.start, end: r.end });
    }
  }
  return out;
}

function basketTotals() {
  var rs = mergeLineRanges(quoteBasket);
  var t = 0;
  for (var i = 0; i < rs.length; i++) t += (rs[i].end - rs[i].start);
  return { ranges: rs, seconds: t };
}

export function pickQuoteLine(ev, btn) {
  if (ev) { ev.stopPropagation(); ev.preventDefault(); }
  var card = btn.closest ? btn.closest(".quote-card") : null;
  if (!card) return;
  var m = {
    media_id: parseInt(card.getAttribute("data-mid"), 10),
    start: parseFloat(card.getAttribute("data-start")),
    end: parseFloat(card.getAttribute("data-end")),
    title: (card.querySelector(".quote-title") || {}).textContent || "",
    text: (card.querySelector(".quote-text") || {}).textContent || ""
  };
  if (!m.media_id || isNaN(m.start) || isNaN(m.end)) return;

  var at = inBasket(m);
  if (at >= 0) {
    quoteBasket.splice(at, 1);
  } else {
    if (quoteBasket.length && quoteBasket[0].media_id !== m.media_id) {
      quoteBasket = [];
      if (dom && dom.clipStatus) {
        dom.clipStatus.textContent = "A clip is one title at a time — started a new clip";
      }
    }
    quoteBasket.push(m);
  }
  refreshQuotePicks();
  renderBasketBar();
}

export function refreshQuotePicks() {
  var cards = document.querySelectorAll(".quote-card");
  for (var i = 0; i < cards.length; i++) {
    var c = cards[i];
    var m = {
      media_id: parseInt(c.getAttribute("data-mid"), 10),
      start: parseFloat(c.getAttribute("data-start")),
      end: parseFloat(c.getAttribute("data-end"))
    };
    var on = inBasket(m) >= 0;
    var b = c.querySelector(".quote-pick");
    if (b) {
      if (on) { b.classList.add("picked"); } else { b.classList.remove("picked"); }
      b.textContent = on ? "✓" : "+";
      b.setAttribute("aria-label", on ? "Remove line from cut" : "Add line to cut");
    }
    if (on) { c.classList.add("in-cut"); } else { c.classList.remove("in-cut"); }
  }
}

function renderBasketBar() {
  var bar = document.getElementById("cut-basket");
  if (!bar) return;
  var n = quoteBasket.length;
  bar.style.display = n ? "flex" : "none";
  var nEl = document.getElementById("cb-n");
  var tEl = document.getElementById("cb-total");
  if (nEl) nEl.textContent = String(n);
  if (tEl) tEl.textContent = basketTotals().seconds.toFixed(1) + "s";
}

export function clearBasket() {
  quoteBasket = [];
  refreshQuotePicks();
  renderBasketBar();
}

export function openBasketAsCut() {
  if (!quoteBasket.length) return;
  var totals = basketTotals();
  if (totals.seconds > MAX_CUT_SECONDS) {
    if (dom && dom.clipStatus) {
      dom.clipStatus.textContent = "That is " + totals.seconds.toFixed(0) +
        "s; a cut is limited to " + MAX_CUT_SECONDS + "s. Untick a few lines.";
    }
    return;
  }
  var ranges = totals.ranges;
  if (ranges.length > MAX_CUT_RANGES) ranges = ranges.slice(0, MAX_CUT_RANGES);
  S.pendingCutRanges = ranges.map(function(r) { return { start: r.start, end: r.end }; });
  var mid = quoteBasket[0].media_id;
  quoteBasket = [];
  refreshQuotePicks();
  renderBasketBar();
  selectItem(mid);
}

export var activeLineIdx = -1;
var lineSelectionAnchor = -1;
/** Fetch parsed subtitle lines once per media load; render the Lines panel. */
export function loadCaptionLines(mediaId) {
  var panel = document.getElementById("mob-lines");
  var list = document.getElementById("mob-lines-list");
  var search = document.getElementById("mob-lines-search");
  var count = document.getElementById("mob-lines-count");
  var empty = document.getElementById("mob-lines-empty");
  S.captionLines = [];
  S.filteredIdx = [];
  activeLineIdx = -1;
  lineSelectionAnchor = -1;
  S.selectedLineStart = -1;
  S.selectedLineEnd = -1;
  if (search) search.value = "";
  if (count) count.textContent = "";
  if (empty) empty.style.display = "none";
  if (!panel || !list) return;
  if (!(state.currentItem && state.currentItem.subtitle_path)) {
    setPanelAvailable(panel, false);
    list.innerHTML = "";
    S.pendingQuote = null;
    return;
  }
  fetch("api/subtitle/lines/" + mediaId)
    .then(function(r) { return r.ok ? r.json() : { lines: [] }; })
    .then(function(data) {
      // Ignore a slow response for a film the user has already left.
      if (!state.currentItem ||
          (state.currentItem.media_id || state.currentItem.id) !== mediaId) return;
      S.captionLines = data.lines || [];
      if (!S.captionLines.length) {
        setPanelAvailable(panel, false);
        list.innerHTML = "";
        S.pendingQuote = null;
        return;
      }
      for (var i = 0; i < S.captionLines.length; i++) S.filteredIdx.push(i);
      renderLineList();
      setPanelAvailable(panel, true);
      // A quote-search tap hands us the exact line to mark once loaded.
      if (S.pendingQuote && S.pendingQuote.media_id === mediaId) {
        var pq = S.pendingQuote;
        S.pendingQuote = null;
        var best = -1;
        for (var k = 0; k < S.captionLines.length; k++) {
          if (Math.abs(S.captionLines[k].start - pq.start) < 0.3 &&
              Math.abs(S.captionLines[k].end - pq.end) < 0.3) { best = k; break; }
        }
        if (best < 0) {
          var bestDist = Infinity;
          for (var j = 0; j < S.captionLines.length; j++) {
            var d = Math.abs(S.captionLines[j].start - pq.start);
            if (d < bestDist) { bestDist = d; best = j; }
          }
        }
        if (best >= 0) selectCaptionLine(best);
      }
    })
    .catch(function() {
      setPanelAvailable(panel, false);
      list.innerHTML = "";
      S.pendingQuote = null;
    });
}

/** Rebuild the visible line rows from _filteredIdx (search-aware). */
function renderLineList() {
  var list = document.getElementById("mob-lines-list");
  if (!list) return;
  list.innerHTML = "";
  for (var i = 0; i < S.filteredIdx.length; i++) {
    (function(fullIdx) {
      var line = S.captionLines[fullIdx];
      // The row carries the add button as a SIBLING of the line button: a
      // nested <button> is invalid HTML and the parser hoists it out.
      var row = document.createElement("div");
      row.className = "mob-line-row";
      row.dataset.idx = fullIdx;

      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mob-line-btn";
      btn.dataset.idx = fullIdx;
      btn.title = fmtTime(Math.floor(line.start)) + " - " + fmtTime(Math.ceil(line.end));
      btn.innerHTML = "<span class=\"mob-line-time\">" + fmtTime(Math.floor(line.start)) + "</span>"
        + "<span class=\"mob-line-text\">" + escHtml(line.text) + "</span>";
      btn.addEventListener("click", function(e) { selectCaptionLine(fullIdx, e); });
      btn.addEventListener("dblclick", function() { dblSelectCaptionLine(fullIdx); });

      var add = document.createElement("button");
      add.type = "button";
      add.className = "mob-line-add";
      add.dataset.idx = fullIdx;
      add.setAttribute("aria-label", "Add this line to the cut");
      add.textContent = "+";
      add.addEventListener("click", function(e) {
        if (e) { e.stopPropagation(); e.preventDefault(); }
        var line = S.captionLines[fullIdx];
        if (!line) return;
        toggleRangeInCut(line.start, line.end, function() { addLineToCut(fullIdx); });
      });

      row.appendChild(btn);
      row.appendChild(add);
      list.appendChild(row);
    })(S.filteredIdx[i]);
  }
  // Re-apply the active highlight to the rebuilt DOM (if the line is visible)
  if (activeLineIdx >= 0) {
    var act = list.querySelector(".mob-line-btn[data-idx=\"" + activeLineIdx + "\"]");
    if (act) act.classList.add("active");
  }
  renderSelectedLines();
  markLinesInCut();
}

/** Search filter (wired to the Lines panel input via oninput). */
export function mobFilterLines(q) {
  var empty = document.getElementById("mob-lines-empty");
  var count = document.getElementById("mob-lines-count");
  var query = (q || "").trim().toLowerCase();
  S.filteredIdx = [];
  if (!query) {
    for (var i = 0; i < S.captionLines.length; i++) S.filteredIdx.push(i);
  } else {
    for (var j = 0; j < S.captionLines.length; j++) {
      if (S.captionLines[j].text.toLowerCase().indexOf(query) !== -1) S.filteredIdx.push(j);
    }
  }
  renderLineList();
  if (count) count.textContent = query ? S.filteredIdx.length + " / " + S.captionLines.length : "";
  if (empty) empty.style.display = (query && !S.filteredIdx.length) ? "block" : "none";
}

/** Click a line to select it; Shift-click extends from the selection anchor. */
function selectCaptionLine(idx, event) {
  var line = S.captionLines[idx];
  if (!line) return;
  var extend = !!(event && event.shiftKey && lineSelectionAnchor >= 0);
  if (!extend) lineSelectionAnchor = idx;
  var first = extend ? Math.min(lineSelectionAnchor, idx) : idx;
  var last = extend ? Math.max(lineSelectionAnchor, idx) : idx;
  var firstLine = S.captionLines[first];
  var lastLine = S.captionLines[last];
  // One writer. source: "line" is what arms the burn checkbox inside
  // _selDerive(), and the highlight span comes back out of the range instead of
  // being remembered here.
  if (dom.previewVideo && !dom.previewVideo.paused) dom.previewVideo.pause();
  applySelection({ start: firstLine.start, end: lastLine.end,
                   startPinned: true, endPinned: true,
                   preset: 0, source: "line" });
  seekVideoTo(sel.start);
  if (typeof mobSyncSnaps === "function") mobSyncSnaps();
  setEditorTab("lines");
  setActiveLine(idx, true);
}

/** Double-click a line: select it, force loop playback, jump to the video. */
function dblSelectCaptionLine(idx) {
  selectCaptionLine(idx);
  // Loop must turn ON even if already looping — playClip toggles, so pause
  // first to leave its toggle state on the "off" side.
  var vid = document.getElementById("preview-video");
  if (vid && !vid.paused) vid.pause();
  if (typeof mobLoop === "function") mobLoop();
  // Bring the video (top of the page) into view.
  if (vid && vid.scrollIntoView) {
    vid.scrollIntoView({ block: "start", behavior: "smooth" });
  } else {
    var mainEl = document.getElementById("main");
    if (mainEl) mainEl.scrollTop = 0;
  }
}

/** Show every dialogue line included in the current contiguous clip range. */
export function renderSelectedLines() {
  var list = document.getElementById("mob-lines-list");
  if (!list) return;
  var buttons = list.querySelectorAll(".mob-line-btn");
  for (var i = 0; i < buttons.length; i++) {
    var idx = parseInt(buttons[i].dataset.idx, 10);
    buttons[i].classList.toggle("selected",
      S.selectedLineStart >= 0 && idx >= S.selectedLineStart && idx <= S.selectedLineEnd);
  }
  renderLinesAction();
}

/** Footer action: add the current contiguous line selection to the cut. */
function renderLinesAction() {
  var actions = document.getElementById("mob-lines-actions");
  var addBtn = document.getElementById("mob-lines-add");
  if (!actions || !addBtn) return;
  if (S.selectedLineStart < 0 || S.selectedLineEnd < 0 || !S.captionLines.length) {
    actions.style.display = "none";
    return;
  }
  var lo = Math.min(S.selectedLineStart, S.selectedLineEnd);
  var hi = Math.max(S.selectedLineStart, S.selectedLineEnd);
  var a = S.captionLines[lo];
  var b = S.captionLines[hi];
  if (!a || !b) { actions.style.display = "none"; return; }
  var n = hi - lo + 1;
  actions.style.display = "";
  addBtn.textContent = "Add " + n + " line" + (n === 1 ? "" : "s")
    + " to cut (" + (b.end - a.start).toFixed(1) + "s)";
}

/** Add one line to the cut, merging it into any range it touches. */
/** The per-row "+" is a toggle once the row is in the cut. The number it shows is
 *  the range it removes, so deselecting never means scrolling down to the tray to
 *  find that range's cross. A range that merged several lines reports the same
 *  number on each covered row, and removing any of them removes the whole range:
 *  the number you see is the thing that goes. */
export function toggleRangeInCut(start, end, add) {
  var order = cutOrderFor(start, end);
  if (order > 0) {
    removeCutRange(order - 1);
    if (dom && dom.clipStatus) {
      dom.clipStatus.textContent = S.cutRanges.length
        ? "Clip: " + S.cutRanges.length + " part" + (S.cutRanges.length === 1 ? "" : "s")
          + " · " + cutTotalSeconds().toFixed(1) + "s"
        : "Cut cleared";
    }
    return;
  }
  if (add) add();
}

function addLineToCut(idx) {
  var line = S.captionLines[idx];
  if (!line) return;
  commitLinesToCut(line.start, line.end);
}

/** Add the whole contiguous line selection as one range (shift-click range on
 *  desktop; on a phone a tap selects a single line, which the row button also
 *  covers). */
export function addSelectionToCut() {
  if (S.selectedLineStart < 0 || S.selectedLineEnd < 0) return;
  var lo = Math.min(S.selectedLineStart, S.selectedLineEnd);
  var hi = Math.max(S.selectedLineStart, S.selectedLineEnd);
  var a = S.captionLines[lo];
  var b = S.captionLines[hi];
  if (!a || !b) return;
  commitLinesToCut(a.start, b.end);
}

export function commitLinesToCut(s, e) {
  s = Math.max(0, s);
  e = Math.max(s, e);
  if (e - s < MIN_CLIP_SECONDS) e = s + MIN_CLIP_SECONDS;

  // Merge first, then check the ceilings on the RESULT: adding a line that
  // touches an existing range costs nothing, and refusing that would be wrong.
  var merged = mergeLineRanges(S.cutRanges.concat([{ start: s, end: e }]));
  var total = 0;
  for (var i = 0; i < merged.length; i++) total += (merged[i].end - merged[i].start);

  if (merged.length > MAX_CUT_RANGES) {
    if (dom && dom.clipStatus) dom.clipStatus.textContent = "A cut holds at most " + MAX_CUT_RANGES + " ranges";
    return;
  }
  if (total > MAX_CUT_SECONDS) {
    if (dom && dom.clipStatus) {
      dom.clipStatus.textContent = "That would be " + total.toFixed(0)
        + "s; a cut is limited to " + MAX_CUT_SECONDS + "s";
    }
    return;
  }

  S.cutRanges = merged;
  renderCutTray();
  updateDownloadButton();
  markLinesInCut();
  if (dom && dom.clipStatus) {
    dom.clipStatus.textContent = "Clip: " + S.cutRanges.length + " part"
      + (S.cutRanges.length === 1 ? "" : "s") + " · " + total.toFixed(1) + "s";
  }
}

/** Tick the line rows the cut already covers. */
export function markLinesInCut() {
  var rows = document.querySelectorAll(".mob-line-row");
  if (!rows.length) return;
  for (var i = 0; i < rows.length; i++) {
    var idx = parseInt(rows[i].dataset.idx, 10);
    var line = S.captionLines[idx];
    if (!line) continue;
    var on = false;
    for (var j = 0; j < S.cutRanges.length; j++) {
      var r = S.cutRanges[j];
      if (line.start < r.end - 0.01 && line.end > r.start + 0.01) { on = true; break; }
    }
    if (on) { rows[i].classList.add("in-cut"); } else { rows[i].classList.remove("in-cut"); }
    var add = rows[i].querySelector(".mob-line-add");
    if (add) {
      var order = on ? cutOrderFor(line.start, line.end) : 0;
      // Number and the tray's own cross: the number says which range, the cross
      // says this tap removes it. A bare number read as "selected", not
      // "removable", which is the one thing a toggle has to say without being
      // tried first.
      add.textContent = on ? order + "✕" : "+";
      add.setAttribute("aria-pressed", on ? "true" : "false");
      add.setAttribute("aria-label", on
        ? "Remove part " + order + " from the clip"
        : "Add this line to the cut");
    }
  }
}

/** Highlight the active line; scroll=true only for explicit taps. */
export function setActiveLine(idx, scroll) {
  var list = document.getElementById("mob-lines-list");
  if (!list) return;
  if (idx === activeLineIdx) {
    if (scroll && idx >= 0) scrollLineIntoView(idx);
    return;
  }
  var prev = activeLineIdx;
  activeLineIdx = idx;
  var prevEl = (prev >= 0) ? list.querySelector(".mob-line-btn[data-idx=\"" + prev + "\"]") : null;
  if (prevEl) prevEl.classList.remove("active");
  if (idx >= 0) {
    var el = list.querySelector(".mob-line-btn[data-idx=\"" + idx + "\"]");
    if (el) {
      el.classList.add("active");
      if (scroll) scrollLineIntoView(idx);
    }
  }
}

function scrollLineIntoView(idx) {
  var list = document.getElementById("mob-lines-list");
  if (!list) return;
  var el = list.querySelector(".mob-line-btn[data-idx=\"" + idx + "\"]");
  if (el && el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
}

/** Binary search: last line whose start <= t, and end >= t. */
export function findLineAt(t) {
  var lo = 0, hi = S.captionLines.length - 1, found = -1;
  while (lo <= hi) {
    var mid = (lo + hi) >> 1;
    if (S.captionLines[mid].start <= t) { found = mid; lo = mid + 1; }
    else { hi = mid - 1; }
  }
  if (found >= 0 && S.captionLines[found].end >= t) return found;
  return -1;
}
