/**
 * Scenester — Frontend Application
 *
 * Vanilla JS app handling library browsing, the now-playing banner,
 * the unified mark-from-playhead clip editor, and clip downloads.
 */


// ── State ──────────────────────────────────────────────────────────────

const state = {
  items: [],            // all library items
  currentItem: null,    // selected item metadata
  mediaDuration: 0,     // seconds (full movie duration for sliders)
};

// ── Safe DOM access ────────────────────────────────────────────────────

function qs(sel, parent) {
  return (parent || document).querySelector(sel);
}

function getDom() {
  return {
    search:       qs("#search"),
    libraryGrid:  qs("#library-grid"),
    resultCount:  qs("#result-count"),
    emptyState:   qs("#empty-state"),
    libraryView:  qs("#library-view"),
    detailView:   qs("#detail-view"),
    detailTitle:  qs("#detail-title"),
    detailMeta:   qs("#detail-meta"),
    detailCopy:   qs("#detail-copy"),
    nowPlaying:   qs("#now-playing"),
    npTitle:      qs("#np-title"),
    npTime:       qs("#np-time"),
    btnJumpClip:  qs("#btn-jump-clip"),
    btnQuickClip:     qs("#btn-quick-clip"),
    npProgress:       qs("#np-progress"),
    npProgressFill:   qs("#np-progress-fill"),
    npProgressText:   qs("#np-progress-text"),
    // Video preview
    framePreview:    qs("#frame-preview"),
    previewVideo:    qs("#preview-video"),
    previewError:    qs("#preview-error"),
    previewLoading:  qs("#preview-loading"),
    frameTimeValue:  qs("#frame-time-value"),
    frameStrip:      qs("#frame-strip"),
    frameStripInner: qs("#frame-strip-inner"),
    // Unified editor elements (single selection + download surface on both
    // desktop and mobile; the old desktop-only #btn-download-clip / #clip-*
    // / #social-toggles / time-input elements were removed in the de-clutter).
    btnDownload:      qs("#mob-btn-download"),
    clipStatus:       qs("#mob-clip-status"),
    clipProgress:     qs("#mob-clip-progress"),
    clipProgressFill: qs("#mob-clip-progress-fill"),
    clipProgressText: qs("#mob-clip-progress-text"),
    // Clip gallery
    clipGallery:     qs("#clip-gallery"),
    clipGalleryGrid: qs("#clip-gallery-grid"),
    clipCount:       qs("#clip-count"),
  };
}

let dom;

// Clip range state — float precision for frame-accurate seeking
var _sliderStart = 0;
var _sliderEnd = 0;

// Shortest clip the UI will offer to encode. Marking only one edge leaves a
// 0.04s seed range on purpose (so the overview bar has something to draw), so
// the "is there a clip?" test must be a real duration, not dur > 0 — otherwise
// tapping Set Start alone arms Download with a 40ms clip. The backend enforces
// the same floor.
var MIN_CLIP_SECONDS = 0.5;

function clipRangeReady() {
  // Both edges must be marked. updateTimeDisplay() widens a single-mark seed to
  // a full second (so the overview bar has something to draw), which is above
  // MIN_CLIP_SECONDS and used to arm Download after one tap of Set Start.
  return _mobStartSet === true && _mobEndSet === true &&
         (_sliderEnd - _sliderStart) >= MIN_CLIP_SECONDS;
}

// ── Multi-range cut ────────────────────────────────────────────────────
// A cut is an ordered list of ranges stitched into one file by the backend.
// The editor marks one range at a time; "+ Add current range" appends it.

function cutTotalSeconds() {
  var t = 0;
  for (var i = 0; i < _cutRanges.length; i++) {
    t += (_cutRanges[i].end - _cutRanges[i].start);
  }
  return t;
}

var _cutAddState = null;

function syncCutAddButton() {
  var tray = document.getElementById("cut-tray");
  var addBtn = document.getElementById("cut-add");
  var prevBtn = document.getElementById("cut-preview");
  if (!tray || !addBtn) return;
  var n = _cutRanges.length;
  var ready = clipRangeReady();
  var showTray = n > 0 || ready;
  var disabled = !ready || n >= MAX_CUT_RANGES;
  var label = ready
    ? (n >= MAX_CUT_RANGES ? "+ Clip is full (" + MAX_CUT_RANGES + ")" : "+ Add this part")
    : "+ Add this part (mark a start and end first)";
  var key = showTray + "|" + disabled + "|" + label + "|" + n;
  if (key === _cutAddState) return;
  _cutAddState = key;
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

function renderCutTray() {
  // Any change to the edit invalidates a running preview (the queue is stale).
  if (typeof _stopCutPreview === "function" && _cutPreview) _stopCutPreview();
  var list = document.getElementById("cut-list");
  var countEl = document.getElementById("cut-count");
  var totalEl = document.getElementById("cut-total");
  if (countEl) countEl.textContent = String(_cutRanges.length);
  // "Clip · 1 ranges" was visible in a README screenshot, which is how a plural
  // bug gets read by strangers. The bar's status line always said it right.
  // "parts", not "ranges": a range is a cut-list word, a part is a piece of the
  // clip you are about to export.
  var countWord = document.getElementById("cut-count-word");
  if (countWord) countWord.textContent = _cutRanges.length === 1 ? "part" : "parts";
  if (totalEl) totalEl.textContent = cutTotalSeconds().toFixed(1) + "s";
  // The bar carries the count, so the tray itself can stay scrolled out of
  // sight; the chip is how you get back to it.
  var _cutChip = document.getElementById("bar-cut");
  if (_cutChip) _cutChip.hidden = _cutRanges.length === 0;
  var _cutChipN = document.getElementById("bar-cut-n");
  if (_cutChipN) _cutChipN.textContent = String(_cutRanges.length);
  if (list) {
    var html = "";
    for (var i = 0; i < _cutRanges.length; i++) {
      var r = _cutRanges[i];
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
  if (typeof _mobRender === "function") _mobRender();
}

function addRangeToCut() {
  if (!clipRangeReady()) {
    if (dom && dom.clipStatus) dom.clipStatus.textContent = "Mark a range of at least " + MIN_CLIP_SECONDS + "s first";
    return;
  }
  if (_cutRanges.length >= MAX_CUT_RANGES) {
    if (dom && dom.clipStatus) dom.clipStatus.textContent = "A cut holds at most " + MAX_CUT_RANGES + " ranges";
    return;
  }
  var s = Math.max(0, _sliderStart);
  var e = Math.max(s, _sliderEnd);
  // An exact duplicate is a double tap, not an edit.
  for (var i = 0; i < _cutRanges.length; i++) {
    if (Math.abs(_cutRanges[i].start - s) < 0.02 && Math.abs(_cutRanges[i].end - e) < 0.02) {
      if (dom && dom.clipStatus) dom.clipStatus.textContent = "That range is already in the cut";
      return;
    }
  }
  _cutRanges.push({ start: s, end: e });
  renderCutTray();
  updateDownloadButton();
  if (dom && dom.clipStatus) {
    dom.clipStatus.textContent = _cutRanges.length + " range" + (_cutRanges.length === 1 ? "" : "s")
      + " in cut · " + cutTotalSeconds().toFixed(1) + "s";
  }
}

function removeCutRange(i) {
  if (i < 0 || i >= _cutRanges.length) return;
  _cutRanges.splice(i, 1);
  renderCutTray();
  updateDownloadButton();
}

function clearCut() {
  if (!_cutRanges.length) return;
  _cutRanges = [];
  renderCutTray();
  updateDownloadButton();
  if (dom && dom.clipStatus) dom.clipStatus.textContent = "Clip cleared";
}

// ── Cut preview ────────────────────────────────────────────────────────
// Plays the tray's ranges back to back in the source player, skipping between
// them. No encode, no temp file: the point is to judge the edit (and hear the
// cut points) before spending a render on it.

var _cutPreview = null;   // {ranges: [{start, end}], idx: int}

/**
 * Advance the cut preview for one playhead sample.
 * Returns {seek} to jump to the next range, {done: true} at the end of the cut,
 * or null when the playhead is still inside the current range. Pure apart from
 * the preview state and the button render, which is what makes it testable.
 */
function _cutPreviewStep(ct) {
  if (!_cutPreview) return null;
  var pr = _cutPreview.ranges[_cutPreview.idx];
  // 0.03s early: timeupdate lands on frame boundaries, so waiting for the exact
  // end shows one extra frame of the outgoing range on every cut.
  if (!pr || ct < pr.end - 0.03) return null;
  if (_cutPreview.idx + 1 < _cutPreview.ranges.length) {
    _cutPreview.idx += 1;
    _renderCutPreviewState();
    return { seek: _cutPreview.ranges[_cutPreview.idx].start };
  }
  _endCutPreview();
  return { done: true };
}

function previewCut() {
  var vid = (dom && dom.previewVideo) ? dom.previewVideo : null;
  if (!vid) return;
  if (_cutPreview) { _stopCutPreview(); return; }
  if (!_cutRanges.length) return;
  if (vid.readyState < 1) {
    if (dom.clipStatus) dom.clipStatus.textContent = "Video still loading...";
    return;
  }
  // Copy the ranges: editing the tray mid-preview must not shift the queue.
  _cutPreview = {
    ranges: _cutRanges.map(function(r) { return { start: r.start, end: r.end }; }),
    idx: 0
  };
  _selSetLoop(false);      // the loop branch would fight the range skip
  vid.currentTime = _cutPreview.ranges[0].start;
  // The player sits at the top of the sheet; the tray is below the fold.
  if (vid.scrollIntoView) vid.scrollIntoView({ block: "start", behavior: "smooth" });
  var p = vid.play();
  if (p && p.catch) {
    p.catch(function(err) {
      _endCutPreview();
      if (dom.clipStatus) dom.clipStatus.textContent = "Playback failed: " + (err.message || "unknown error");
    });
  }
  _renderCutPreviewState();
}

function _stopCutPreview() {
  _endCutPreview();
  if (dom && dom.previewVideo && !dom.previewVideo.paused) dom.previewVideo.pause();
}

function _endCutPreview() {
  _cutPreview = null;
  _renderCutPreviewState();
}

function _renderCutPreviewState() {
  var btn = document.getElementById("cut-preview");
  if (btn) {
    if (_cutPreview) {
      btn.textContent = "⏸ " + (_cutPreview.idx + 1) + "/" + _cutPreview.ranges.length;
      btn.classList.add("playing");
    } else {
      btn.textContent = "▶ Preview";
      btn.classList.remove("playing");
    }
  }
  if (_cutPreview && dom && dom.clipStatus) {
    dom.clipStatus.textContent = "Previewing " + (_cutPreview.idx + 1)
      + " of " + _cutPreview.ranges.length;
  }
}

// ── Lines-mode cut basket ──────────────────────────────────────────────
// Tick lines from a Lines search, then open them as one cut. A cut is one
// source file, so a tick from a different title starts a fresh basket rather
// than silently mixing two films.

var _quoteBasket = [];            // [{media_id, start, end, title, text}]
var _pendingCutRanges = null;     // consumed by initMobileDetail()

function _basketKey(m) {
  return m.media_id + "@" + Number(m.start).toFixed(2) + "-" + Number(m.end).toFixed(2);
}

function inBasket(m) {
  var k = _basketKey(m);
  for (var i = 0; i < _quoteBasket.length; i++) {
    if (_basketKey(_quoteBasket[i]) === k) return i;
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
  var rs = mergeLineRanges(_quoteBasket);
  var t = 0;
  for (var i = 0; i < rs.length; i++) t += (rs[i].end - rs[i].start);
  return { ranges: rs, seconds: t };
}

function pickQuoteLine(ev, btn) {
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
    _quoteBasket.splice(at, 1);
  } else {
    if (_quoteBasket.length && _quoteBasket[0].media_id !== m.media_id) {
      _quoteBasket = [];
      if (dom && dom.clipStatus) {
        dom.clipStatus.textContent = "A clip is one title at a time — started a new clip";
      }
    }
    _quoteBasket.push(m);
  }
  refreshQuotePicks();
  renderBasketBar();
}

function refreshQuotePicks() {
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
  var n = _quoteBasket.length;
  bar.style.display = n ? "flex" : "none";
  var nEl = document.getElementById("cb-n");
  var tEl = document.getElementById("cb-total");
  if (nEl) nEl.textContent = String(n);
  if (tEl) tEl.textContent = basketTotals().seconds.toFixed(1) + "s";
}

function clearBasket() {
  _quoteBasket = [];
  refreshQuotePicks();
  renderBasketBar();
}

function openBasketAsCut() {
  if (!_quoteBasket.length) return;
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
  _pendingCutRanges = ranges.map(function(r) { return { start: r.start, end: r.end }; });
  var mid = _quoteBasket[0].media_id;
  _quoteBasket = [];
  refreshQuotePicks();
  renderBasketBar();
  selectItem(mid);
}

// Bumped by goHome()/goBack() so in-flight selectItem() fetches can detect
// that the user navigated away (SPA history integration, v=35).
var _navCounter = 0;

// Social media options
var _captionsEnabled = false;
var _captionsManual = false;   // true once the user pressed the toggle themselves
var _verticalEnabled = false;
var _captionColor = "white";        // "white" or "yellow"
// Placement and size are presets, not free numbers: the encode maps them to an
// ASS alignment/MarginV and a FontSize, so the UI can only offer what libass
// will draw predictably (see _CAPTION_* in the backend).
var _captionPosition = "bottom";    // "top" | "middle" | "lower" | "bottom"
var _captionSize = "medium";        // "small" | "medium" | "large"
var _captionStyle = "outline";      // "outline" | "box"
var _clipFormat = "mp4";            // "mp4" or "gif"

// Audio track for the export. The list is Plex's stream list for the open
// film; _audioTrack is an ordinal into it (0 is `-map 0:a:0`), or null when
// the source has no audio stream at all. The default follows Plex's
// `selected` marker, because the first stream is the dub on dual-language
// files: this library has a Persian film whose stream 0 is Russian AC-3.
var _audioTracks = [];
var _audioTrack = null;

// Codecs a browser cannot decode from a Matroska/MP4 file. The player streams
// the original bytes (there is no transcode in the preview path), so a file
// whose chosen track is one of these plays picture with no sound, and the
// volume control greys out. Clips are unaffected: they are re-encoded to AAC.
var _UNPLAYABLE_AUDIO = ["ac3", "eac3", "ec3", "dts", "dca", "truehd", "mlp", "flac"];

// Multi-range cut: ordered source ranges accumulated in the editor, stitched
// into ONE file by the backend. Order is the edit, so this list is never
// sorted. Cleared when the detail view changes item or after a successful cut.
var _cutRanges = [];                // [{start, end}] in seconds
var MAX_CUT_RANGES = 12;
var MAX_CUT_SECONDS = 300;

// Mobile detection
var _isMobile = false;

// Transient seek target for jump-to-clip — consumed by onloadedmetadata.
var _pendingSeek = null;

// ── Formatting ─────────────────────────────────────────────────────────

function fmtTime(seconds) {
  if (seconds == null || isNaN(seconds)) return "0:00";
  // Whole-second point-in-time readout: M:SS under an hour, H:MM:SS at or
  // over (never bare m:ss, never sub-second). Durations use fmtDuration.
  var s = Math.max(0, Math.floor(seconds));
  var h = Math.floor(s / 3600);
  var m = Math.floor((s % 3600) / 60);
  var sec = Math.floor(s % 60);
  if (h > 0) {
    return h + ":" + String(m).padStart(2, "0") + ":" + String(sec).padStart(2, "0");
  }
  return m + ":" + String(sec).padStart(2, "0");
}

function fmtDuration(ms) {
  const totalSec = Math.floor(ms / 1000);
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

// ── Library ────────────────────────────────────────────────────────────

var currentSort = "title";

function sortItems(items, sortKey) {
  var sorted = items.slice();
  switch (sortKey) {
    case "title":
      sorted.sort(function(a, b) {
        var ta = (a.show_title || a.title || "").toLowerCase();
        var tb = (b.show_title || b.title || "").toLowerCase();
        return ta.localeCompare(tb);
      });
      break;
    case "year-desc":
      sorted.sort(function(a, b) {
        return (b.year || 0) - (a.year || 0);
      });
      break;
    case "year-asc":
      sorted.sort(function(a, b) {
        return (a.year || 0) - (b.year || 0);
      });
      break;
    case "duration-desc":
      sorted.sort(function(a, b) {
        return (b.duration || 0) - (a.duration || 0);
      });
      break;
    case "duration-asc":
      sorted.sort(function(a, b) {
        return (a.duration || 0) - (b.duration || 0);
      });
      break;
    case "added-desc":
      // Higher media_id generally = newer, fallback for no addedAt field
      sorted.sort(function(a, b) {
        return (b.media_id || 0) - (a.media_id || 0);
      });
      break;
    case "random":
      // Fisher-Yates shuffle
      for (var i = sorted.length - 1; i > 0; i--) {
        var j = Math.floor(Math.random() * (i + 1));
        var tmp = sorted[i];
        sorted[i] = sorted[j];
        sorted[j] = tmp;
      }
      break;
    default:
      break;
  }
  return sorted;
}

async function loadLibrary() {
  try {
    const resp = await fetch("api/library");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    state.items = data.items || [];
    renderLibrary();
    renderContinue();
    loadClipGallery();
    refreshBeatJobs();
  } catch (err) {
    console.error("Failed to load library:", err);
    if (dom.libraryGrid) {
      dom.libraryGrid.innerHTML =
        '<div class="empty-state"><div class="empty-text">Failed to load library</div>' +
        '<div class="empty-sub">Is Plex reachable?</div></div>';
    }
  }
}

// The count is the only label the grid needs now: the "Library" heading went
// away with the beat filter, which is a chip row and a sheet.
function _setCount(n) {
  if (!dom.resultCount) return;
  dom.resultCount.textContent = n.toLocaleString() + (n === 1 ? " film" : " films");
}

/** One tap out of a search with no matches: empty the field and repaint. */
function clearSearch() {
  if (dom.search) dom.search.value = "";
  hideQuoteResults();
  renderLibrary("");
  if (dom.search) dom.search.focus();
}

function renderLibrary(filterText) {
  filterText = filterText || "";
  // This call owns the grid from here: anything a previous call is still
  // filling (see _fillGrid) sees the new token and stops.
  _gridRenderToken++;
  var query = filterText.toLowerCase().trim();
  var sorted = sortItems(state.items, currentSort);
  var filtered = query
    ? sorted.filter(function(item) {
        var title = (item.title || "").toLowerCase();
        var show = (item.show_title || "").toLowerCase();
        return title.indexOf(query) !== -1 || show.indexOf(query) !== -1;
      })
    : sorted;

  _setCount(filtered.length);

  // Beat filter runs after the text filter, so the count and the grid always
  // describe the same set. While _beatIndexed is still null the filter is
  // painted but NOT applied: a restored "With beats" on a cold start would
  // otherwise flash "No indexed films match" until /api/beats/jobs answers, and
  // refreshBeatJobs re-renders the moment it does.
  // Tests are positive (`=== "ready"`) on purpose: var hoisting makes an
  // unassigned _beatFilter undefined, and `undefined !== "all"` is true, which
  // would filter the first grid down to the empty set.
  if ((_beatFilter === "ready" || _beatFilter === "none") && _beatIndexed !== null) {
    var indexed = _beatIndexed || {};
    filtered = filtered.filter(function(item) {
      var has = !!indexed[item.media_id];
      return _beatFilter === "ready" ? has : !has;
    });
    _setCount(filtered.length);
  }

  if (filtered.length === 0) {
    if (dom.libraryGrid) dom.libraryGrid.innerHTML = "";
    if (dom.emptyState) dom.emptyState.style.display = "block";
    // The generic copy is wrong here: "add media to your Plex library" when the
    // library is full and only the filter is empty.
    var title = dom.emptyState ? dom.emptyState.querySelector(".empty-text") : null;
    var sub = dom.emptyState ? dom.emptyState.querySelector(".empty-sub") : null;
    var clearBtn = document.getElementById("empty-clear");
    if (clearBtn) clearBtn.style.display = "none";
    if (_beatFilter === "ready" || _beatFilter === "none") {
      var ready = _beatFilter === "ready";
      if (title) title.textContent = ready ? "No indexed films match" : "Every match is indexed";
      if (sub) {
        sub.textContent = ready
          ? "Open a film and scan it for moments, then it appears here."
          : "Clear the search or switch to All to see them.";
      }
    } else if (query) {
      // A title search with no hits: name the query and offer the one tap out.
      // Before this a phone pass typing "zzqqxx" read "Nothing here yet / Add
      // media to your Plex library" with no clear control anywhere on screen.
      if (title) title.textContent = "No films match \"" + filterText.trim() + "\"";
      if (sub) sub.textContent = "Check the spelling, or clear the search to see every film.";
      if (clearBtn) clearBtn.style.display = "";
    } else {
      if (title) title.textContent = "Nothing here yet";
      if (sub) sub.textContent = "Add media to your Plex library and it will show up here.";
    }
    _renderChips();
    return;
  }

  if (dom.emptyState) dom.emptyState.style.display = "none";
  _renderChips();
  _fillGrid(filtered);
}

// ── Library grid: filled in slices ──────────────────────────────────────
// 2,119 cards is ~12,000 elements. One innerHTML call for the lot blocked the
// main thread for ~0.5s on a laptop and seconds on a phone, and a tap on
// Search or the filter button that arrived during the fill had to wait for it,
// which read as the header taking 3-5s to respond. The grid is appended in
// time-boxed slices instead, so the browser gets a frame between them. A newer
// render (typing, a sort or beat-filter change) supersedes the one in flight
// through _gridRenderToken. Badges are painted once the last slice lands —
// they are decoration, and paintBeatBadges rescans every card.
var _gridRenderToken = 0;
var _GRID_SLICE_MS = 6;    // budget per slice before yielding a frame
var _GRID_SLICE_MAX = 48;  // hard cap per slice: the layout that appending
                           // triggers is charged to the same task, so a small
                           // cap keeps a slice near one frame on a slow phone

function _fillGrid(items) {
  var grid = dom.libraryGrid;
  if (!grid) return;
  var token = _gridRenderToken;
  grid.innerHTML = "";
  var next = 0;
  function slice() {
    if (token !== _gridRenderToken) return;
    var t0 = performance.now();
    var html = "";
    var n = 0;
    // At least one card per slice, so a slow device still makes progress.
    while (next < items.length && n < _GRID_SLICE_MAX &&
           (n === 0 || performance.now() - t0 < _GRID_SLICE_MS)) {
      html += renderCard(items[next++]);
      n++;
    }
    if (html) grid.insertAdjacentHTML("beforeend", html);
    if (next < items.length) requestAnimationFrame(slice);
    else paintBeatBadges();
  }
  slice();
}

// A title can arrive as "(1987) The Sleeping Flower - https://archive.org/…".
// The year belongs in the meta line and the tail belongs on a dim line of its
// own; left in the name it eats two lines of a two-line clamp. The full string
// stays the search key (renderLibrary still matches item.title), so nothing
// becomes unfindable by being tidied.
function parseTitle(raw) {
  var name = String(raw || "").trim();
  var year = "";
  var m = name.match(/^\((\d{4})\)\s*/);
  if (m) {
    year = m[1];
    name = name.slice(m[0].length);
  }
  var tail = "";
  var cut = name.indexOf(" - ");
  if (cut > 0) {
    tail = name.slice(cut + 3).trim();
    name = name.slice(0, cut).trim();
  }
  // A tail that is a URL is provenance, not a subtitle: 80 cards here carry
  // " - https://archive.org/details/…" and printing it is noise in the grid.
  if (/^(https?:\/\/|www\.)/i.test(tail)) tail = "";
  return { name: name, year: year, tail: tail };
}

// "9 min" reads as a duration. "9m" next to a year reads as a typo.
function cardDuration(ms) {
  if (!ms) return "";
  var min = Math.round(ms / 60000);
  if (min >= 60) {
    var h = Math.floor(min / 60);
    var r = min % 60;
    return r ? h + "h " + r + "m" : h + "h";
  }
  return min + " min";
}

function renderCard(item) {
  var parsed = parseTitle(item.title);
  var title = parsed.name || "Untitled";
  var meta = [];
  var tail = "";

  if (item.type === "episode") {
    meta.push("S" + String(item.season || 0).padStart(2, "0") +
              "E" + String(item.episode || 0).padStart(2, "0"));
    if (item.show_title) title = item.show_title;
  } else {
    var year = parsed.year || item.year;
    if (year) meta.push(String(year));
    var dur = cardDuration(item.duration);
    if (dur) meta.push(dur);
    tail = parsed.tail;
  }

  var mid = item.media_id;

  var thumbHtml = item.thumb
    ? '<img class="card-thumb" src="api/thumb/' + mid + '" alt="" loading="lazy"' +
      ' decoding="async" onerror="this.style.display=\'none\'">'
    : "";

  return (
    // role=button + tabindex: a card was a div with an onclick, so a keyboard or
    // a screen reader could not open a film at all (measured 2026-12-24).
    '<div class="card" role="button" tabindex="0" onclick="selectItem(' + mid + ')" data-id="' + mid + '">' +
      '<div class="card-poster">' + thumbHtml + '</div>' +
      '<div class="card-name">' + escHtml(title) + '</div>' +
      (tail ? '<div class="card-tail">' + escHtml(tail) + '</div>' : '') +
      '<div class="card-meta">' + escHtml(meta.join(", ")) + '</div>' +
      // Always rendered, even empty: a card whose film has no Plex summary must
      // not be a different height from its neighbour in the same row.
      '<div class="card-syn">' + escHtml(item.summary || "") + '</div>' +
    '</div>'
  );
}

function escHtml(str) {
  var div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

function escAttr(str) {
  return String(str).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// ── Navigation ─────────────────────────────────────────────────────────

var _histBackPending = false;
var _galleryScroll = 0;
// The id of the card the open film was clicked from, so focus can go back to
// that card on Escape (state.currentItem.media_id can differ from the card id
// when the library listed the film under another id).
var _openedFromId = null;

// One in-app history.back(), never two. A phone tap that lands twice while the
// popstate is still in flight used to pop twice: the second pop threw away the
// entry the first had just restored, so "home" re-rendered the grid on a page
// that was never left, which reads as a refresh.
function _inAppBack(ms) {
  if (_histBackPending) return true;
  _histBackPending = true;
  try {
    history.back();
    setTimeout(function () { _histBackPending = false; }, ms || 800);
    return true;
  } catch (e) {
    _histBackPending = false;
    return false;
  }
}

// After a keyboard Escape from the detail view, focus returns to the card the
// film was opened from, not to the top of the document. The history path
// (popstate → goHome) never reaches the tail of goBack, so both go through here.
function _focusOpenedCard() {
  var id = _openedFromId;
  if (id == null || !dom.libraryGrid) return;
  var card = dom.libraryGrid.querySelector('.card[data-id="' + id + '"]');
  if (card) { try { card.focus({ preventScroll: true }); } catch (e) {} }
}

function goHome() {
  _navCounter++;
  var inDetail = !!(dom.detailView && dom.detailView.style.display !== "none");

  // On a pushed detail entry, route through history so the browser
  // back-stack stays consistent (popstate handler does the view switch).
  if (inDetail && window.history && history.state && history.state.view === "detail") {
    if (_inAppBack()) return;
  }

  if (inDetail) {
    /* Leaving a film for the gallery. The grid underneath is still the grid the
       user left, at the offset they left it in, and its search and filter are
       still theirs: this path only swaps views. Rebuilding the grid, clearing
       the search and forcing the scroll back to the top is what made "home"
       look like a page reload, and it lost the place in a 2,107-poster library
       every time. */
    if (dom.detailView) dom.detailView.style.display = "none";
    if (dom.libraryView) dom.libraryView.style.display = "block";
    // Back where they were, not at the top of the grid.
    var mainBack = document.getElementById("main");
    if (mainBack) mainBack.scrollTop = _galleryScroll;
    if (dom.framePreview) dom.framePreview.style.display = "none";
    state.currentItem = null;
    document.body.classList.remove("editing");
    cancelClipPolling();
    refreshBeatJobs();
    if (dom.previewVideo) {
      dom.previewVideo.pause();
      dom.previewVideo.src = "";
    }
    _videoReady = false;
    _videoFailed = false;
    if (dom.previewError) dom.previewError.style.display = "none";
    if (dom.previewLoading) dom.previewLoading.style.display = "none";
    _focusOpenedCard();
    if (typeof destroyMobileDetail === "function") destroyMobileDetail();
    return;
  }

  // Already at home: the wordmark's remaining job is to reset, so this path
  // keeps the old behaviour of clearing the search and the filter.
  if (dom.detailView) dom.detailView.style.display = "none";
  if (dom.libraryView) dom.libraryView.style.display = "block";
  var mainEl = document.getElementById("main");
  if (mainEl) mainEl.scrollTop = 0;
  if (dom.framePreview) dom.framePreview.style.display = "none";
  state.currentItem = null;
  document.body.classList.remove("editing");
  if (dom.search) dom.search.value = "";
  // Leaving the detail view: stop any clip status polling.
  cancelClipPolling();
  // ...and pick up whatever the server finished while we were in there.
  refreshBeatJobs();
  // Clean up video preview
  if (dom.previewVideo) {
    dom.previewVideo.pause();
    dom.previewVideo.src = "";
  }
  _videoReady = false;
  _videoFailed = false;
  if (dom.previewError) dom.previewError.style.display = "none";
  if (dom.previewLoading) dom.previewLoading.style.display = "none";
  renderLibrary();
  if (typeof hideQuoteResults === "function") hideQuoteResults();
  if (typeof setSearchMode === "function") setSearchMode("title");
  if (typeof destroyMobileDetail === 'function') destroyMobileDetail();
}

// ── Detail View ────────────────────────────────────────────────────────

// "2.0" / "5.1" / "7.1" from a channel count, for a track button label.
function _channelLabel(n) {
  if (!n) return "";
  if (n === 1) return "mono";
  if (n === 2) return "2.0";
  if (n === 6) return "5.1";
  if (n === 8) return "7.1";
  return n + "ch";
}

function _audioTrackLabel(t) {
  var lang = t.language ? String(t.language).toUpperCase() : "TRACK " + (t.index + 1);
  var codec = (t.codec || "").toUpperCase();
  var ch = _channelLabel(t.channels);
  return lang + " \u00b7 " + (codec + (ch ? " " + ch : "")).trim();
}

// Show which audio track the clip will encode, and say up front when the
// preview will be silent. Both facts come from Plex metadata: the stream list
// and its `selected` marker. Without this, an AC-3 or DTS film plays picture
// with a greyed-out volume control and reads as a broken app.
function renderAudioUi(item) {
  var note = document.getElementById("audio-note");
  var picker = document.getElementById("audio-tracks");
  if (!note || !picker) return;

  _audioTracks = (item && item.audio_tracks) || [];
  _audioTrack = (item && item.audio_track !== null && item.audio_track !== undefined)
    ? item.audio_track : null;

  // Silent source: nothing to choose, and the export carries no sound either.
  if (!_audioTracks.length) {
    note.textContent = "This file has no audio track. Clips export without sound.";
    note.style.display = "";
    picker.style.display = "none";
    picker.innerHTML = "";
    return;
  }

  var chosen = _audioTracks[_audioTrack] || _audioTracks[0];
  var codec = (chosen.codec || "").toLowerCase();
  if (_UNPLAYABLE_AUDIO.indexOf(codec) >= 0) {
    note.textContent = "The preview will be silent: this track is " +
      codec.toUpperCase() + ", which browsers can't decode. Clips still export with sound.";
    note.style.display = "";
  } else {
    note.textContent = "";
    note.style.display = "none";
  }

  // One track is not a choice, so no picker. The default is already right.
  if (_audioTracks.length < 2) {
    picker.style.display = "none";
    picker.innerHTML = "";
    return;
  }

  var html = '<span class="audio-tracks-label">Audio</span>';
  _audioTracks.forEach(function(t, i) {
    var active = i === _audioTrack;
    html += '<button type="button" class="audio-track' + (active ? " active" : "") +
            '" data-track="' + i + '" aria-pressed="' + active + '">' +
            _audioTrackLabel(t) + "</button>";
  });
  picker.innerHTML = html;
  picker.style.display = "";

  if (!picker._wired) {
    picker._wired = true;
    picker.addEventListener("click", function(e) {
      var btn = e.target && e.target.closest ? e.target.closest(".audio-track") : null;
      if (!btn) return;
      var i = parseInt(btn.getAttribute("data-track"), 10);
      if (isNaN(i) || i === _audioTrack) return;
      _audioTrack = i;
      renderAudioUi({ audio_tracks: _audioTracks, audio_track: _audioTrack });
    });
  }
}

async function selectItem(mediaId) {
  var navAtStart = _navCounter;
  try {
    var resp = await fetch("api/library/" + mediaId);
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    var item = await resp.json();
    // User may have swiped back / hit Home while the fetch was in flight —
    // don't yank them back into the detail view.
    if (_navCounter !== navAtStart) return;
    state.currentItem = item;
    _openedFromId = mediaId;
    recordOpened(mediaId);
    showDetailView();
  } catch (err) {
    console.error("Failed to load item:", err);
    // Doing nothing left the library looking unresponsive and invited repeated
    // taps, which are expensive for this user.
    var banner = document.getElementById("error-banner");
    if (banner) {
      banner.textContent = "Could not open that title - " + (err && err.message ? err.message : "unknown error");
      banner.style.display = "block";
      clearTimeout(selectItem._bannerTimer);
      selectItem._bannerTimer = setTimeout(function() { banner.style.display = "none"; }, 6000);
    }
  }
}

function showDetailView() {
  var item = state.currentItem;

  // Clear the previous film's dialogue before its own metadata arrives. Until
  // then the Lines panel used to stay populated and live, so tapping a line
  // marked a range from the film you had already left.
  _captionLines = [];
  _filteredIdx = [];
  var _staleLines = document.getElementById("mob-lines");
  setPanelAvailable(_staleLines, false);
  // Same for the beat panel and its poll: a stale beat list is worse than an
  // empty one, because tapping it would mark a range on the wrong film.
  _beats = [];
  _beatsMediaId = null;
  stopBeatPolling();
  var _staleBeats = document.getElementById("mob-beats");
  setPanelAvailable(_staleBeats, false);
  var _staleBeatList = document.getElementById("mob-beats-list");
  if (_staleBeatList) _staleBeatList.innerHTML = "";
  // Both content tabs are unavailable for a moment while the new film's beats
  // and lines load, so hiding the stale ones above could leave no panel
  // showing. Every film opens on Beats; setPanelAvailable re-applies it when
  // the beats land.
  _editorTab = "beats";
  if (!item) return;

  // Remember where the gallery was. Swapping views clamps #main's scrollTop to
  // the shorter detail view, so without this the way back always lands at the
  // top of a 2,107-poster grid: indistinguishable from a page reload.
  var _mainForScroll = document.getElementById("main");
  if (_mainForScroll) _galleryScroll = _mainForScroll.scrollTop;

  if (dom.libraryView) dom.libraryView.style.display = "none";
  if (dom.detailView) dom.detailView.style.display = "block";
  // The gallery's header (search, filter) has nothing to do here, and on a phone
  // its 57px come straight out of the player.
  document.body.classList.add("editing");

  // Landing position: the library grid is huge (100k+ px), so swapping
  // views clamps the old scrollTop to the much shorter detail view —
  // on mobile that lands at the BOTTOM of the clip sheet (video hidden,
  // page feels stuck). Always start the detail view at the top.
  var mainEl = document.getElementById("main");
  if (mainEl) mainEl.scrollTop = 0;

  if (dom.detailTitle) dom.detailTitle.textContent = item.title || "Unknown";

  // One line, in the shape you would paste into a post: "Title - 2014
  // (directed by Name)". Runtime and type are gone from here on purpose: the
  // library card carries them, and two more facts pushed the line to two rows
  // on a phone, which is vertical space the list wants.
  var meta = "";
  if (item.type === "episode") {
    meta = (item.show_title ? item.show_title + " " : "") +
           "S" + String(item.season).padStart(2, "0") + "E" + String(item.episode).padStart(2, "0");
    if (item.year) meta += " (" + item.year + ")";
    meta = meta ? " - " + meta : "";
  } else {
    if (item.year) meta = String(item.year);
    if (item.director) meta += (meta ? " " : "") + "(directed by " + item.director + ")";
    meta = meta ? " - " + meta : "";
  }
  if (dom.detailMeta) dom.detailMeta.textContent = meta;

  // Audio: the track the export will encode, and whether the preview will be
  // silent. Before loadVideoPreview, so the notice is on screen as the player
  // comes up rather than after a moment of confusing silence.
  renderAudioUi(item);

  var durationS = (item.duration || 0) / 1000;
  state.mediaDuration = durationS;

  // Show frame preview area
  if (dom.framePreview) dom.framePreview.style.display = "";
  if (dom.clipProgress) dom.clipProgress.style.display = "none";
  if (dom.clipStatus) dom.clipStatus.textContent = "";

  // Load video preview from original media file
  var mediaId = item.media_id || item.id;
  loadVideoPreview(mediaId);

  // Build frame strip
  if (_filmStripEnabled) buildFrameStrip(mediaId, durationS);

  // Handle jump-to-clip offset from the session banner. The offset is
  // transient intent, NOT selection state: the clip range stays FREE (both
  // edges unset — initMobileDetail below resets them), we only seek the
  // playhead to the paused position. A direct seek here would no-op (video
  // metadata isn't loaded yet), so stash the offset in _pendingSeek for
  // loadVideoPreview's onloadedmetadata to consume.
  applySelection({ start: 0, end: 0, startPinned: false, endPinned: false,
                   preset: 0, source: "none", allowEmpty: true });
  if (window._jumpOffset != null) {
    _pendingSeek = window._jumpOffset;
    window._jumpOffset = null;
  }

  // Reset the "Frame at" readout; it's refreshed once the video loads
  // (onloadedmetadata seeks to _pendingSeek or 0, then timeupdate updates it).
  if (dom.frameTimeValue) dom.frameTimeValue.textContent = "0:00";

  // Sync per-item social option visibility (captions availability, vertical)
  // — also resets _captionsEnabled for subtitle-less movies. The range/readout/
  // download-button render is owned by initMobileDetail → _mobRender below.
  updateSocialToggles();

  // Init the unified mark-from-playhead editor (both viewports)
  if (typeof initMobileDetail === 'function') {
    initMobileDetail(item);
  }

  // Push a "detail" history entry so back-swipe/back-button from a movie
  // lands on the in-app home (popstate handler switches views) instead of
  // popping the real entry and leaving the site.
  if (window.history && history.pushState) {
    try { history.pushState({ view: "detail" }, ""); } catch (e) {}
  }

  // A keyboard user arrives with focus still on the card that is now covered by
  // the detail view. Park it on Back, the one control that reverses the move,
  // without scrolling the panel that just opened.
  var _backBtn = document.getElementById("detail-back");
  if (_backBtn) { try { _backBtn.focus({ preventScroll: true }); } catch (e) {} }
}

function goBack() {
  _navCounter++;
  // On a pushed detail entry, route through history so the browser
  // back-stack stays consistent (popstate handler does the view switch).
  if (window.history && history.state && history.state.view === "detail") {
    if (_inAppBack()) return;
  }
  if (dom.detailView) dom.detailView.style.display = "none";
  if (dom.libraryView) dom.libraryView.style.display = "block";
  var mainEl = document.getElementById("main");
  if (mainEl) mainEl.scrollTop = _galleryScroll;
  if (dom.framePreview) dom.framePreview.style.display = "none";
  state.currentItem = null;
  document.body.classList.remove("editing");
  cancelClipPolling();
  // Clean up video preview
  if (dom.previewVideo) {
    dom.previewVideo.pause();
    dom.previewVideo.src = "";
  }
  _videoReady = false;
  _videoFailed = false;
  if (dom.previewError) dom.previewError.style.display = "none";
  if (dom.previewLoading) dom.previewLoading.style.display = "none";
  renderLibrary(dom.search ? dom.search.value : "");
  _focusOpenedCard();
  if (typeof destroyMobileDetail === 'function') destroyMobileDetail();
}

// ── Now Playing Banner ─────────────────────────────────────────────────

var sessionPollTimer = null;
var _currentSession = null;  // stored for Quick Clip
var _bannerDismissed = false;  // ✕ dismiss; auto-clears when no session paused

async function pollSessions() {
  try {
    var resp = await fetch("api/sessions");
    if (!resp.ok) return;
    var data = await resp.json();
    var sessions = data.sessions || [];

    var paused = null;
    for (var i = 0; i < sessions.length; i++) {
      if (sessions[i].state === "paused") {
        paused = sessions[i];
        break;
      }
    }

    if (paused && dom.nowPlaying) {
      _currentSession = paused;
      if (!_bannerDismissed) {
        dom.nowPlaying.style.display = "block";
        if (dom.npTitle) dom.npTitle.textContent = paused.title;
        if (dom.npTime) dom.npTime.textContent = "at " + fmtTime(paused.viewOffset);
        if (dom.btnJumpClip) dom.btnJumpClip.onclick = function() { jumpToClip(paused); };
        if (dom.btnQuickClip) dom.btnQuickClip.onclick = function() { quickClip(); };
      }
    } else if (dom.nowPlaying) {
      _currentSession = null;
      _bannerDismissed = false;
      dom.nowPlaying.style.display = "none";
    }
  } catch (err) {
    // Silently fail — banner is optional
  }
}

function dismissNowPlaying() {
  _bannerDismissed = true;
  if (dom.nowPlaying) dom.nowPlaying.style.display = "none";
}

function jumpToClip(session) {
  window._jumpOffset = session.viewOffset;
  selectItem(session.media_id);
}

async function quickClip() {
  // Clip 30s directly from the current session
  if (!_currentSession) return;

  var mediaId = _currentSession.media_id;
  var durationS = _currentSession.duration / 1000;
  var offset = _currentSession.viewOffset;

  // 30s clip: 5s before pause, 25s after
  var startSec = Math.max(0, offset - 5);
  var endSec = Math.min(durationS, offset + 25);

  // Show progress in banner
  if (dom.npProgress) dom.npProgress.style.display = "block";
  if (dom.npProgressFill) dom.npProgressFill.style.width = "0%";
  if (dom.npProgressText) dom.npProgressText.textContent = "Starting quick clip...";
  if (dom.btnQuickClip) dom.btnQuickClip.disabled = true;

  try {
    // 1) Start clip
    var startResp = await fetch("api/clip", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ media_id: mediaId, start_sec: startSec, end_sec: endSec }),
    });
    if (!startResp.ok) {
      var errData = await startResp.json().catch(function() { return {}; });
      throw new Error(errData.detail || "HTTP " + startResp.status);
    }
    var startData = await startResp.json();
    var filename = startData.filename;

    // 2) Poll with progress in the banner
    await pollQuickClipStatus(filename);

    // 3) Download
    var npItem = null;
    for (var ii = 0; ii < state.items.length; ii++) {
      if ((state.items[ii].media_id || state.items[ii].id) === mediaId) { npItem = state.items[ii]; break; }
    }
    var saveName = clipDownloadName(filename, npItem, startSec, endSec);
    var a = document.createElement("a");
    a.href = "api/download/" + filename;
    a.download = saveName;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);

    if (dom.npProgressText) dom.npProgressText.textContent = "Downloaded " + saveName;
    loadClipGallery();
    setTimeout(function() {
      if (dom.npProgress) dom.npProgress.style.display = "none";
    }, 3000);
  } catch (err) {
    if (dom.npProgressText) dom.npProgressText.textContent = "Error: " + err.message;
    setTimeout(function() {
      if (dom.npProgress) dom.npProgress.style.display = "none";
    }, 4000);
  } finally {
    if (dom.btnQuickClip) dom.btnQuickClip.disabled = false;
  }
}

function pollQuickClipStatus(filename) {
  return new Promise(function(resolve, reject) {
    var maxPolls = 300;
    var polls = 0;

    function poll() {
      polls++;
      if (polls > maxPolls) { reject(new Error("Quick clip timed out")); return; }

      fetch("api/clip/status/" + filename)
        .then(function(resp) { return resp.json(); })
        .then(function(status) {
          if (status.error) { reject(new Error(status.error)); return; }
          if (status.done) {
            if (dom.npProgressFill) dom.npProgressFill.style.width = "100%";
            resolve();
            return;
          }
          var pct = Math.round(status.progress * 100);
          var text = "Clipping... " + pct + "%";
          if (status.eta_seconds != null && status.eta_seconds > 0) {
            var mins = Math.floor(status.eta_seconds / 60);
            var secs = status.eta_seconds % 60;
            text += " (ETA " + mins + "m " + secs + "s)";
          }
          if (dom.npProgressFill) dom.npProgressFill.style.width = pct + "%";
          if (dom.npProgressText) dom.npProgressText.textContent = text;
          setTimeout(poll, 2000);
        })
        .catch(function(err) { reject(err); });
    }
    poll();
  });
}

function startSessionPolling() {
  pollSessions();
  sessionPollTimer = setInterval(pollSessions, 5000);
}

// ── Video Preview (direct seeking in original file) ──────────────────

var _videoReady = false;
var _videoFailed = false;
var _loopPlayback = false;   // MIRROR of sel.loop; write via _selSetLoop()

function loadVideoPreview(mediaId) {
  _videoReady = false;
  _videoFailed = false;
  _selSetLoop(false);
  _pendingSeek = null;

  if (!dom.previewVideo) return;
  var vid = dom.previewVideo;

  // Reset the box to the CSS placeholder ratio (16:9 on desktop) until the
  // movie's own aspect ratio is known — see onloadedmetadata below.
  vid.style.aspectRatio = "";

  // Clear any subtitle <track> left over from a previous movie. A stale
  // track element stays attached to <video> across src changes, and the
  // browser re-associates its TextTrack with the new resource — so the
  // previous movie's subtitles can render over the next one. Removing the
  // elements (and disabling any lingering TextTrack objects) here, BEFORE
  // the new src is set, gives every load a clean slate — including movies
  // that have no subtitle file at all.
  var staleTracks = vid.querySelectorAll("track");
  for (var sti = 0; sti < staleTracks.length; sti++) staleTracks[sti].remove();
  var staleTT = vid.textTracks;
  for (var stj = 0; stj < staleTT.length; stj++) staleTT[stj].mode = "disabled";

  if (dom.previewError) dom.previewError.style.display = "none";
  if (dom.previewLoading) dom.previewLoading.style.display = "block";

  vid.onloadedmetadata = function() {
    _videoReady = true;
    if (dom.previewLoading) dom.previewLoading.style.display = "none";
    if (dom.previewError) dom.previewError.style.display = "none";
    // Hug the movie's native aspect ratio so widescreen films use the full
    // player width instead of letterboxing inside a fixed 16:9 box. Before
    // metadata the box sits at the CSS placeholder ratio.
    if (vid.videoWidth && vid.videoHeight) {
      vid.style.aspectRatio = vid.videoWidth + " / " + vid.videoHeight;
    }
    vid.currentTime = (_pendingSeek != null) ? _pendingSeek : _sliderStart;
    _pendingSeek = null;
    // Always clear stale subtitle tracks (belt & braces — loadVideoPreview
    // already cleared before setting src). A track left from a previous
    // movie renders its cues over the new one. Must be AFTER metadata
    // loads (adding before vid.src causes MEDIA_ERR_SRC_NOT_SUPPORTED on
    // mobile).
    var oldTracks = vid.querySelectorAll("track");
    for (var ti = 0; ti < oldTracks.length; ti++) oldTracks[ti].remove();
    var oldTT = vid.textTracks;
    for (var tj = 0; tj < oldTT.length; tj++) oldTT[tj].mode = "disabled";
    if (state.currentItem && state.currentItem.subtitle_path) {
      try {
        var track = document.createElement("track");
        track.kind = "subtitles";
        track.label = "English";
        track.srclang = "en";
        track.src = "api/subtitle/" + mediaId;
        track.default = true;
        track.onerror = function() { console.warn("Subtitle track failed to load"); };
        vid.appendChild(track);
        // Force-show: default=true only auto-shows a track at resource-fetch
        // time, but this track is added AFTER metadata — without this the
        // subtitles silently stay off on subsequent loads of the same movie.
        var tt = vid.textTracks;
        if (tt && tt.length) tt[tt.length - 1].mode = "showing";
        // Enable native subtitle toggle in controls
        if (!vid.hasAttribute("controls")) vid.setAttribute("controls", "controls");
      } catch(e) {
        console.warn("Failed to add subtitle track:", e);
      }
    }
    // Caption-line selection panel (self-hides when no subtitles exist)
    loadCaptionLines(mediaId);
    // Beat index panel (self-hides until the film has been indexed)
    loadBeats(mediaId);
  };

  vid.onerror = function() {
    _videoFailed = true;
    if (dom.previewLoading) dom.previewLoading.style.display = "none";
    if (dom.previewError) dom.previewError.style.display = "block";
    var err = vid.error;
    var codes = {1:"MEDIA_ERR_ABORTED",2:"MEDIA_ERR_NETWORK",3:"MEDIA_ERR_DECODE",4:"MEDIA_ERR_SRC_NOT_SUPPORTED"};
    if (dom.clipStatus) dom.clipStatus.textContent = "Video error: " + (codes[err ? err.code : 0] || "unknown");
  };

  // Native play honours the same flag the Loop button sets, so "playing the
  // range" has one meaning instead of two paths that disagree: pressing play on
  // the video loops iff loop is armed, and the armed state is on screen.
  // (Pressing play on the native controls does NOT arm loop: arming stays a
  // deliberate act, it is just visible now.)
  vid.onplay = function() {
    if (typeof _mobRender === "function") _mobRender();
  };
  vid.onpause = function() {
    if (typeof _mobRender === "function") _mobRender();
  };

  vid.ontimeupdate = function() {
    var ct = vid.currentTime;
    // Current "Frame at" readout (now shared desktop+mobile — lives in the
    // unified clip editor).
    if (dom.frameTimeValue) dom.frameTimeValue.textContent = fmtTime(Math.floor(ct));
    // Keep the timeline's playhead marker on the nearest thumbnail
    updateStripPosition();
    // Live caption look-ahead: the same line the burn will draw, styled with
    // the same position/size/colour presets.
    renderCaptionPreview();
    // Loop within clip range when playing a clip preview. The range test
    // matters: with loop armed and no edges marked (_sliderEnd === 0) every
    // timeupdate sought to 0 and playback was pinned in the first frames.
    // A cut preview owns the playhead instead: it skips from range to range in
    // the tray's order, so what you see is the edit you are about to render.
    if (_cutPreview) {
      var step = _cutPreviewStep(ct);
      if (step) {
        if (step.done) { vid.pause(); } else { vid.currentTime = step.seek; }
      }
    } else if (_loopPlayback && _sliderEnd > _sliderStart && ct >= _sliderEnd) {
      vid.currentTime = _sliderStart;
    }
  };

  vid.src = "api/media/" + mediaId + "/stream";
}

function seekVideoTo(t) {
  if (dom.frameTimeValue) dom.frameTimeValue.textContent = fmtTime(Math.floor(t));
  // readyState >= 1 means metadata is loaded — browser can seek, it'll buffer
  // data at the new position. Using >= 2 was too strict: during seeks,
  // readyState temporarily drops to 1, silently dropping rapid clicks.
  if (dom.previewVideo && dom.previewVideo.readyState >= 1) {
    dom.previewVideo.currentTime = t;
  }
}

/**
 * Disarm loop when the range changes.
 *
 * `_loopPlayback` used to survive every selection path, so a beat tapped two
 * minutes after you pressed Loop would loop the new range without being asked,
 * and the button could not tell you either way. Loop now belongs to the
 * selection: change the selection, lose the loop. Called from every writer of
 * the range (mark, nudge, preset, beat, line, unset, clear), never from the
 * browse recentring that fires on every timeupdate.
 */
function _disarmLoopOnSelectionChange() {
  // Kept as a name because six writers called it before applySelection did the
  // disarming itself; it now delegates so no caller can poke the mirror.
  if (sel.loop) applySelection({});
}

function playClip() {
  if (!dom.previewVideo) return;
  var vid = dom.previewVideo;
  if (vid.readyState < 1) {
    // No metadata yet — remember the intent and start once the stream
    // delivers enough data (canplay/seeked fire after the load).
    _selSetLoop(true);
    if (dom.clipStatus) dom.clipStatus.textContent = "Video still loading...";
    _armLoopWhenReady(vid);
    return;
  }

  if (!vid.paused && _loopPlayback) {
    // Already playing clip — pause and disarm
    _selSetLoop(false);
    vid.pause();
    return;
  }

  _selSetLoop(true);
  _startLoopPlayback(vid);
}

/** Seek to the range start and play; loop intent is _loopPlayback. */
function _startLoopPlayback(vid) {
  vid.currentTime = _sliderStart;
  if (dom.clipStatus) dom.clipStatus.textContent = "";
  var promise = vid.play();
  if (promise) {
    promise.catch(function(err) {
      _selSetLoop(false);
      if (dom.clipStatus) dom.clipStatus.textContent = "Playback failed: " + (err.message || "unknown error");
    });
  }
}

/** Start looping the range as soon as the stream delivers data at it.
 *  A seek on mobile drops readyState to 1 (metadata only) while the new
 *  position buffers, so playClip arms this instead of bailing. */
function _armLoopWhenReady(vid) {
  var started = false;
  var tryStart = function() {
    if (started || vid.readyState < 2 || !_loopPlayback || !vid.paused) return;
    started = true;
    vid.removeEventListener("canplay", tryStart);
    vid.removeEventListener("seeked", tryStart);
    _startLoopPlayback(vid);
  };
  vid.addEventListener("canplay", tryStart);
  vid.addEventListener("seeked", tryStart);
}


// ── Scrubber Controls (frame strip) ───────────────────────────────────

var _stripThumbs = [];  // [{time, el}]

function buildFrameStrip(mediaId, durationS) {
  if (!dom.frameStrip || !dom.frameStripInner) return;
  _stripThumbs = [];

  // Each frame is a real random seek into a multi-GB file on the spinning
  // media drive (~1.3s cold, more while Plex is streaming from the same
  // platter). The strip is navigation only, so keep it lean: 16 thumbnails
  // meant ~20s of disk work before the last one landed. Cached frames are
  // free on revisits, which is why this can stay small and still be useful.
  var count = durationS < 600 ? 4 : durationS < 3600 ? 6 : 8;
  var html = "";
  for (var i = 0; i < count; i++) {
    var t = Math.floor((durationS / (count - 1)) * i);
    html += '<div class="frame-thumb" data-time="' + t + '">' +
            '<img src="api/frame/' + mediaId + '?t=' + t + '" loading="lazy" />' +
            '<span class="frame-thumb-time">' + fmtTime(t) + '</span></div>';
  }
  dom.frameStripInner.innerHTML = html;
  dom.frameStrip.style.display = "block";

  var thumbs = dom.frameStripInner.querySelectorAll(".frame-thumb");
  for (var j = 0; j < thumbs.length; j++) {
    var t = parseInt(thumbs[j].getAttribute("data-time"));
    _stripThumbs.push({time: t, el: thumbs[j]});
  }
}

// The film strip is navigation-only — it is NOT a scrubber and does NOT
// mark clip edges. Tap/click a thumbnail to move the playhead there.
// Dragging/panning never seeks.
var _stripClickTime = null;
var _stripTouchOrigin = null;   // {x, y, t} of the touchstart, to tell tap from pan
var _lastTouchEndTime = 0;  // suppresses compatibility mouse events after touch
// Film-strip opt-in toggle — hidden by default, shown on request.
var _filmStripEnabled = false;
function toggleFilmStrip() {
  _filmStripEnabled = !_filmStripEnabled;
  var btn = document.getElementById("btn-film-strip");
  if (_filmStripEnabled) {
    if (!_stripThumbs || !_stripThumbs.length) {
      var it = state.currentItem;
      buildFrameStrip((it && (it.media_id || it.id)) || "", state.mediaDuration);
    }
    if (dom.frameStrip) dom.frameStrip.style.display = "block";
    if (btn) {
      btn.classList.add("active");
      btn.setAttribute("aria-expanded", "true");
    }
  } else {
    if (dom.frameStrip) dom.frameStrip.style.display = "none";
    if (btn) {
      btn.classList.remove("active");
      btn.setAttribute("aria-expanded", "false");
    }
  }
}

function initStripDrag() {
  if (!dom.frameStripInner) return;

  dom.frameStripInner.addEventListener("mousedown", function(e) {
    if (e.button !== 0) return;
    if (Date.now() - _lastTouchEndTime < 600) return;  // ghost mousedown after touch
    var thumb = e.target.closest && e.target.closest(".frame-thumb");
    if (!thumb) return;
    e.preventDefault();
    seekVideoTo(parseInt(thumb.getAttribute("data-time")));  // move the playhead
  });

  dom.frameStripInner.addEventListener("touchstart", function(e) {
    var thumb = e.target.closest && e.target.closest(".frame-thumb");
    if (!thumb) return;
    _stripClickTime = parseInt(thumb.getAttribute("data-time"));
    var t0 = e.touches && e.touches[0];
    _stripTouchOrigin = t0 ? { x: t0.clientX, y: t0.clientY, t: Date.now() } : null;
    // No seek here — a pan/scroll is browsing, not scrubbing. Seek on tap.
  }, { passive: true });

  dom.frameStripInner.addEventListener("touchend", function(e) {
    _lastTouchEndTime = Date.now();
    var origin = _stripTouchOrigin;
    _stripTouchOrigin = null;
    if (_stripClickTime == null) return;
    var t = _stripClickTime;
    _stripClickTime = null;
    // iOS Safari does not reliably fire touchcancel for a scroll that starts
    // inside the strip, so decide tap-vs-pan here: a finger that moved, or that
    // rested for a while, was scrolling rather than tapping a frame.
    if (origin) {
      var end = e.changedTouches && e.changedTouches[0];
      var dx = end ? Math.abs(end.clientX - origin.x) : 0;
      var dy = end ? Math.abs(end.clientY - origin.y) : 0;
      if (dx > 12 || dy > 12 || Date.now() - origin.t > 600) return;
    }
    seekVideoTo(t);  // move the playhead to the tapped frame
  }, { passive: true });

  // The browser claimed the gesture (pan/scroll) — cancel any pending tap.
  dom.frameStripInner.addEventListener("touchcancel", function() {
    _stripClickTime = null;
  }, { passive: true });
}

// Highlight thumbnails in selected range
function updateStripRange() {
  if (!dom.frameStrip || dom.frameStrip.style.display === "none") return;
  if (!dom.frameStripInner || !_stripThumbs || !_stripThumbs.length) return;
  for (var i = 0; i < _stripThumbs.length; i++) {
    var t = _stripThumbs[i];
    if (t.time >= _sliderStart && t.time <= _sliderEnd) {
      t.el.classList.add("in-range");
    } else {
      t.el.classList.remove("in-range");
    }
  }
}

// Highlight the thumbnail nearest the playhead (white ring = where the
// playhead is now, distinct from gold = the selected clip range).
function updateStripPosition() {
  if (!dom.frameStrip || dom.frameStrip.style.display === "none") return;
  if (!dom.frameStripInner || !_stripThumbs || !_stripThumbs.length) return;
  var ct = dom.previewVideo ? dom.previewVideo.currentTime : _sliderStart;
  var best = 0;
  var bestD = Infinity;
  for (var i = 0; i < _stripThumbs.length; i++) {
    var d = Math.abs(_stripThumbs[i].time - ct);
    if (d < bestD) { bestD = d; best = i; }
  }
  for (var j = 0; j < _stripThumbs.length; j++) {
    if (j === best) _stripThumbs[j].el.classList.add("current");
    else _stripThumbs[j].el.classList.remove("current");
  }
}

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
var sel = {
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
var _SEL_UNSET = { start: null, end: null, startPinned: null, endPinned: null,
                   preset: null, source: null, keepLoop: false, allowEmpty: false };

function selEmpty() { return !sel.startPinned && !sel.endPinned; }
function selDuration() { return Math.max(0, sel.end - sel.start); }

/** "cut" whenever the tray will be what the export uses. Stated, not inferred. */
function selMode() {
  return (typeof _cutRanges !== "undefined" && _cutRanges && _cutRanges.length) ? "cut" : "range";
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
function applySelection(patch) {
  var p = Object.assign({}, _SEL_UNSET, patch || {});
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

  _selMirror();
  _selDerive();
  return sel;
}

/** Loop arm changes go through here, never straight to the mirror. */
function _selSetLoop(on) {
  sel.loop = !!on;
  _selMirror();
  if (typeof _mobRender === "function") _mobRender();
}

/**
 * Which beat row is the selection, derived from the range.
 *
 * tapBeat used to paint the row itself, so a range produced any other way (a
 * line tap, a nudge) left a stale row highlighted. Match on both edges because
 * a beat is exactly a start/end pair.
 */
function _deriveActiveBeat() {
  if (typeof _beats === "undefined" || !_beats || !_beats.length) return;
  var idx = -1;
  if (!selEmpty()) {
    for (var i = 0; i < _beats.length; i++) {
      var b = _beats[i];
      if (Math.abs(b.start - sel.start) < 0.5 && Math.abs(b.end - sel.end) < 0.5) { idx = i; break; }
    }
  }
  if (typeof _setActiveBeat === "function") _setActiveBeat(idx);
}

/** Push the truth into the legacy globals every reader still uses. */
function _selMirror() {
  _sliderStart = sel.start;
  _sliderEnd = sel.end;
  _mobStartSet = sel.startPinned;
  _mobEndSet = sel.endPinned;
  _mobActivePreset = sel.preset;
  _loopPlayback = sel.loop;
  _mobBrowse = !sel.startPinned && !sel.endPinned;
}

/** Recompute every derived reader. Cheap; called on each applySelection. */
function _selDerive() {
  // Captions are armed by a line tap, and an inherited arm is dropped when the
  // selection stops being a line — but a toggle the user pressed themselves
  // sticks, because second-guessing that would be worse than the bug.
  if (sel.source === "line") {
    if (!_captionsEnabled) {
      _captionsEnabled = true;
      if (typeof updateToggleButtons === "function") updateToggleButtons();
    }
  } else if (_captionsEnabled && !_captionsManual) {
    _captionsEnabled = false;
    if (typeof updateToggleButtons === "function") updateToggleButtons();
  }

  _deriveLineSelection();
  if (typeof _deriveActiveBeat === "function") _deriveActiveBeat();
  if (typeof _mobRender === "function") _mobRender();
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
function _deriveLineSelection() {
  if (!_captionLines || !_captionLines.length || selEmpty()) {
    _selectedLineStart = -1;
    _selectedLineEnd = -1;
  } else {
    var first = -1, last = -1;
    for (var i = 0; i < _captionLines.length; i++) {
      var l = _captionLines[i];
      if (l.start >= sel.start - 0.05 && l.end <= sel.end + 0.05) {
        if (first < 0) first = i;
        last = i;
      }
    }
    _selectedLineStart = first;
    _selectedLineEnd = last;
  }
  if (typeof _renderSelectedLines === "function") _renderSelectedLines();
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

// ── Download button state ──────────────────────────────────────────────

function updateDownloadButton() {
  if (!dom.btnDownload) return;
  // The unified editor renderer owns the button (label + disabled state) so
  // the three writers that used to disagree on wording cannot drift apart.
  if (typeof _mobRender === "function" && typeof _mobLast !== "undefined" && _mobLast) {
    _mobRender();
    return;
  }
  if (!clipRangeReady()) {
    dom.btnDownload.disabled = true;
    dom.btnDownload.textContent = "⚠ Set a clip range";
  } else {
    dom.btnDownload.disabled = false;
    var label = "⬇ Set Clip";
    var parts = [];
    if (_captionsEnabled) {
      var capDetails = "captions";
      var capOpts = [];
      if (_captionPosition !== "bottom") capOpts.push(_captionPosition);
      if (_captionSize !== "medium") capOpts.push(_captionSize);
      if (_captionColor !== "white") capOpts.push(_captionColor);
      if (_captionStyle !== "outline") capOpts.push(_captionStyle);
      if (capOpts.length) capDetails += " (" + capOpts.join(", ") + ")";
      parts.push(capDetails);
    }
    if (_verticalEnabled) parts.push("vertical");
    if (_clipFormat === "gif") parts.push("gif");
    if (parts.length) label = "⬇ Set Clip (" + parts.join(" + ") + ")";
    dom.btnDownload.textContent = label;
  }
}

// ── Social media toggles ────────────────────────────────────────────────

var _captionsAvailable = false;   // set per film in updateSocialToggles

function toggleCaptions() {
  _captionsEnabled = !_captionsEnabled;
  // A deliberate press outranks the derivation: only an arm that CAME FROM a
  // line selection gets dropped when the selection changes.
  _captionsManual = true;
  updateToggleButtons();
  _saveExportOpts();
}

function toggleVertical() {
  _verticalEnabled = !_verticalEnabled;
  updateToggleButtons();
  _saveExportOpts();
}

function setCaptionColour(c) {
  _captionColor = (c === "yellow") ? "yellow" : "white";
  updateToggleButtons();
  _saveExportOpts();
}

function setCaptionPosition(pos) {
  if (["top", "middle", "lower", "bottom"].indexOf(pos) === -1) pos = "bottom";
  _captionPosition = pos;
  updateToggleButtons();
  _saveExportOpts();
}

function setCaptionSize(size) {
  if (["small", "medium", "large"].indexOf(size) === -1) size = "medium";
  _captionSize = size;
  updateToggleButtons();
  _saveExportOpts();
}

function setCaptionStyle(style) {
  _captionStyle = (style === "box") ? "box" : "outline";
  updateToggleButtons();
  _saveExportOpts();
}

function setFormat(fmt) {
  if (fmt !== "gif") fmt = "mp4";
  _clipFormat = fmt;
  updateToggleButtons();
  _saveExportOpts();
}

// The footer pill is two-state, so one tap flips it. setFormat stays the
// writer — the pill never sets _clipFormat itself.
function cycleFormat() {
  setFormat(_clipFormat === "gif" ? "mp4" : "gif");
}

// ── Clip options sheet ──────────────────────────────────────────────────
// Same scrim/sheet pair as the library's sort and filter. Everything the
// Settings tab used to hold that is not worth a permanent pill lives here.
function openOptionsSheet() {
  var sheet = document.getElementById("options-sheet");
  if (!sheet) return;
  sheet.hidden = false;
  document.body.classList.add("sheet-open");
}

function closeOptionsSheet(ev) {
  var sheet = document.getElementById("options-sheet");
  if (!sheet) return;
  if (ev && ev.target !== sheet) return;   // a tap inside the panel must not close it
  sheet.hidden = true;
  document.body.classList.remove("sheet-open");
}

// ── Export options: remembered, and summarised in one line ─────────────
// The sheet is collapsed almost all the time, so the summary in its <summary>
// is the only place the current state is visible without opening it. It is
// derived from the same globals the encode reads, so it cannot drift.
var _EXPORT_OPTS_KEY = "scenester.exportOpts";

function _saveExportOpts() {
  try {
    // `captions` is deliberately absent. Whether captions burn is derived from
    // whether a line or range is selected, and the app re-derives it on every
    // item load, so storing it would be a preference that silently loses to the
    // arm. The look persists; the arm does not.
    window.localStorage.setItem(_EXPORT_OPTS_KEY, JSON.stringify({
      vertical: _verticalEnabled,
      color: _captionColor,
      position: _captionPosition,
      size: _captionSize,
      style: _captionStyle,
      format: _clipFormat,
    }));
  } catch (e) { /* private mode: no memory, no failure */ }
}

// Validated value by value. Stored state can outlive a build, and a preset this
// version cannot encode must not become the default just because it was once
// written to storage.
function restoreExportOpts() {
  var o;
  try {
    o = JSON.parse(window.localStorage.getItem(_EXPORT_OPTS_KEY) || "null");
  } catch (e) {
    return;
  }
  if (!o || typeof o !== "object") return;
  if (typeof o.vertical === "boolean") _verticalEnabled = o.vertical;
  if (o.color === "yellow" || o.color === "white") _captionColor = o.color;
  if (["top", "middle", "lower", "bottom"].indexOf(o.position) !== -1) _captionPosition = o.position;
  if (["small", "medium", "large"].indexOf(o.size) !== -1) _captionSize = o.size;
  if (o.style === "box" || o.style === "outline") _captionStyle = o.style;
  if (o.format === "gif" || o.format === "mp4") _clipFormat = o.format;
}

function updateToggleButtons() {
  // The footer pills are the only controls for these three now, so they must
  // carry both the state (lit = on) and the screen-reader answer.
  var pcc = document.getElementById("pill-captions");
  if (pcc) {
    pcc.classList.toggle("on", !!_captionsEnabled);
    pcc.setAttribute("aria-pressed", _captionsEnabled ? "true" : "false");
  }
  var pv = document.getElementById("pill-vertical");
  if (pv) {
    pv.classList.toggle("on", !!_verticalEnabled);
    pv.setAttribute("aria-pressed", _verticalEnabled ? "true" : "false");
  }
  var pf = document.getElementById("pill-format");
  if (pf) {
    // The pill reads as the format it will write; GIF is the non-default, so
    // that is the one that lights. MP4 is the quiet resting state.
    var gif = _clipFormat === "gif";
    pf.textContent = gif ? "GIF" : "MP4";
    pf.classList.toggle("on", gif);
  }
  // Sync caption look rows (logic lives in mobile.js)
  if (typeof _mobRenderCaptionOpts === "function") _mobRenderCaptionOpts();
  renderCaptionPreview();
  updateDownloadButton();
}

// ── Caption preview overlay ────────────────────────────────────────────
// Burned captions are drawn by libass against the ASS script's PlayRes
// (384x288), so a FontSize of N occupies N/288 of the frame height. The overlay
// uses the same ratio and the same margins as the encode, which is why picking
// "Large" or "Lower" here is an honest preview and not a decoration. Vertical
// (9:16) crops happen at encode time, so the overlay sits on the uncropped
// frame — the text size in the output is unchanged, only the crop differs.
var _CAP_FONT_RATIO = { small: 20 / 288, medium: 28 / 288, large: 38 / 288 };

function _activeCaptionLine(t) {
  for (var i = 0; i < _captionLines.length; i++) {
    var l = _captionLines[i];
    if (t >= l.start && t < l.end) return l;
  }
  return null;
}

function renderCaptionPreview() {
  var el = document.getElementById("cap-preview");
  var txt = document.getElementById("cap-preview-text");
  var vid = dom.previewVideo;
  if (!el || !txt || !vid) return;
  var line = _captionsEnabled ? _activeCaptionLine(vid.currentTime) : null;
  var h = vid.clientHeight || 0;
  if (!line || !h) {
    if (el.style.display !== "none") el.style.display = "none";
    return;
  }
  txt.textContent = String(line.text || "").toUpperCase();
  el.style.fontSize = Math.round(h * (_CAP_FONT_RATIO[_captionSize] || _CAP_FONT_RATIO.medium)) + "px";
  el.style.color = _captionColor === "yellow" ? "#FFE800" : "#FFFFFF";
  el.className = "cap-preview cap-pos-" + _captionPosition +
    (_captionStyle === "box" ? " cap-box" : "");
  el.style.display = "block";
}

function updateSocialToggles() {
  var item = state.currentItem;
  var inDetail = item && dom.detailView && dom.detailView.style.display !== "none";
  // Captions option only when a subtitle file exists for this item. A new item
  // also forgets any inherited (line-derived) arm, so the next export is not
  // captioned because of a tap on the previous film.
  if (item && !item.subtitle_path) _captionsEnabled = false;
  if (item && item !== state._captionsItem) {
    state._captionsItem = item;
    _captionsManual = false;
    if (!item.subtitle_path) _captionsEnabled = false;
  }
  // Whether this film has a subtitle file at all. The pill and the sheet's
  // caption-style group both read it: _mobRenderCaptionOpts (mobile.js) owns
  // writing the group's display, because it also has to know whether captions
  // are switched on.
  _captionsAvailable = !!(item && item.subtitle_path);
  var pillCaptions = document.getElementById("pill-captions");
  if (pillCaptions) pillCaptions.style.display = _captionsAvailable ? "" : "none";
  updateToggleButtons();
}

// ── Caption-line selection (tap a line to clip it) ────────────────────

var _captionLines = [];
var _filteredIdx = [];   // full-array indices currently shown (search filter)
var _activeLineIdx = -1;
var _lineSelectionAnchor = -1;
var _selectedLineStart = -1;
var _selectedLineEnd = -1;

// ── Editor tabs ────────────────────────────────────────────────────────
// A tab switch moves visibility and nothing else. Both panels are rendered in
// the item-load path, so switching tabs can never re-render a row; the follow
// tick runs at 4 Hz and a per-switch render would hand it fresh nodes to fight.
var _editorTab = "beats";

function setEditorTab(tab) {
  var panels = document.querySelectorAll(".tab-panel");
  var available = false;
  var i;
  for (i = 0; i < panels.length; i++) {
    if (panels[i].dataset.tab === tab && !panels[i].classList.contains("tab-off")) {
      available = true;
    }
  }
  if (!available) return;   // an unavailable panel cannot be chosen
  _editorTab = tab;
  for (i = 0; i < panels.length; i++) {
    var on = panels[i].dataset.tab === tab;
    panels[i].hidden = !on;
    panels[i].classList.toggle("is-active", on);
  }
  var btns = document.querySelectorAll(".editor-tab");
  for (i = 0; i < btns.length; i++) {
    var sel = btns[i].dataset.tab === tab;
    btns[i].classList.toggle("active", sel);
    btns[i].setAttribute("aria-selected", sel ? "true" : "false");
    btns[i].tabIndex = sel ? 0 : -1;
  }
  _mobRevealPanel();
}

// Switching tabs used to only toggle visibility, so on a 390x844 phone the
// Lines list began below the fold (under the nudge rows) at scroll 0 and the
// panel read as empty until you scrolled. Bring the tab row to the top of the
// scroll area when it is not already in view; do nothing while you are on the
// library, where the tabs are hidden anyway.
function _mobRevealPanel() {
  if (!dom.detailView || dom.detailView.style.display === "none") return;
  var mainEl = document.getElementById("main");
  var panel = document.querySelector(".tab-panel.is-active");
  if (!mainEl || !panel) return;
  var mr = mainEl.getBoundingClientRect();
  var pr = panel.getBoundingClientRect();
  var first = panel.firstElementChild;
  var fr = first ? first.getBoundingClientRect() : pr;
  // The bar for "visible" is the panel's first row, not the tab: with the
  // fine-tune row open the tabs were on screen (y 256) while the list under
  // them started past the fold.
  if (fr.top >= mr.top + 8 && fr.bottom <= mr.bottom - 8) return;
  mainEl.scrollTop += (pr.top - mr.top) - 8;
}

// Availability is a different fact from visibility. A film with no subtitles
// keeps its Lines tab on the row, disabled and relabelled with the reason: a
// phone pass opened Tampopo, found two tabs where Little Forest had three, and
// nothing on screen said why. A film with no beat index keeps its tab live,
// because that panel offers the build.
var TAB_OFF_LABEL = { lines: "No subtitles" };
var TAB_ON_LABEL = { lines: "Lines" };

function setPanelAvailable(panel, on) {
  if (!panel) return;
  panel.classList.toggle("tab-off", !on);
  var btn = document.querySelector('.editor-tab[data-tab="' + panel.dataset.tab + '"]');
  if (btn) {
    var tab = panel.dataset.tab;
    var onLabel = TAB_ON_LABEL[tab] || btn.dataset.onLabel || btn.textContent;
    btn.dataset.onLabel = onLabel;
    btn.hidden = false;
    btn.disabled = !on;
    btn.classList.toggle("tab-off", !on);
    btn.setAttribute("aria-disabled", on ? "false" : "true");
    btn.textContent = on ? onLabel : (TAB_OFF_LABEL[tab] || "Unavailable");
    btn.title = on ? "" : btn.textContent;
  }
  if (!on && _editorTab === panel.dataset.tab) {
    var other = document.querySelector(".tab-panel:not(.tab-off)");
    if (other) setEditorTab(other.dataset.tab);
  }
  // A panel that just became available may be the one the user is on: the
  // markup ships both panels hidden, so the current tab has to be re-applied
  // once its content exists or the editor shows nothing at all.
  if (on && _editorTab === panel.dataset.tab) setEditorTab(panel.dataset.tab);
}

/** Fetch parsed subtitle lines once per media load; render the Lines panel. */
function loadCaptionLines(mediaId) {
  var panel = document.getElementById("mob-lines");
  var list = document.getElementById("mob-lines-list");
  var search = document.getElementById("mob-lines-search");
  var count = document.getElementById("mob-lines-count");
  var empty = document.getElementById("mob-lines-empty");
  _captionLines = [];
  _filteredIdx = [];
  _activeLineIdx = -1;
  _lineSelectionAnchor = -1;
  _selectedLineStart = -1;
  _selectedLineEnd = -1;
  if (search) search.value = "";
  if (count) count.textContent = "";
  if (empty) empty.style.display = "none";
  if (!panel || !list) return;
  if (!(state.currentItem && state.currentItem.subtitle_path)) {
    setPanelAvailable(panel, false);
    list.innerHTML = "";
    __pendingQuote = null;
    return;
  }
  fetch("api/subtitle/lines/" + mediaId)
    .then(function(r) { return r.ok ? r.json() : { lines: [] }; })
    .then(function(data) {
      // Ignore a slow response for a film the user has already left.
      if (!state.currentItem ||
          (state.currentItem.media_id || state.currentItem.id) !== mediaId) return;
      _captionLines = data.lines || [];
      if (!_captionLines.length) {
        setPanelAvailable(panel, false);
        list.innerHTML = "";
        __pendingQuote = null;
        return;
      }
      for (var i = 0; i < _captionLines.length; i++) _filteredIdx.push(i);
      _renderLineList();
      setPanelAvailable(panel, true);
      // A quote-search tap hands us the exact line to mark once loaded.
      if (__pendingQuote && __pendingQuote.media_id === mediaId) {
        var pq = __pendingQuote;
        __pendingQuote = null;
        var best = -1;
        for (var k = 0; k < _captionLines.length; k++) {
          if (Math.abs(_captionLines[k].start - pq.start) < 0.3 &&
              Math.abs(_captionLines[k].end - pq.end) < 0.3) { best = k; break; }
        }
        if (best < 0) {
          var bestDist = Infinity;
          for (var j = 0; j < _captionLines.length; j++) {
            var d = Math.abs(_captionLines[j].start - pq.start);
            if (d < bestDist) { bestDist = d; best = j; }
          }
        }
        if (best >= 0) selectCaptionLine(best);
      }
    })
    .catch(function() {
      setPanelAvailable(panel, false);
      list.innerHTML = "";
      __pendingQuote = null;
    });
}

/** Rebuild the visible line rows from _filteredIdx (search-aware). */
function _renderLineList() {
  var list = document.getElementById("mob-lines-list");
  if (!list) return;
  list.innerHTML = "";
  for (var i = 0; i < _filteredIdx.length; i++) {
    (function(fullIdx) {
      var line = _captionLines[fullIdx];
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
        var line = _captionLines[fullIdx];
        if (!line) return;
        toggleRangeInCut(line.start, line.end, function() { addLineToCut(fullIdx); });
      });

      row.appendChild(btn);
      row.appendChild(add);
      list.appendChild(row);
    })(_filteredIdx[i]);
  }
  // Re-apply the active highlight to the rebuilt DOM (if the line is visible)
  if (_activeLineIdx >= 0) {
    var act = list.querySelector(".mob-line-btn[data-idx=\"" + _activeLineIdx + "\"]");
    if (act) act.classList.add("active");
  }
  _renderSelectedLines();
  markLinesInCut();
}

/** Search filter (wired to the Lines panel input via oninput). */
function mobFilterLines(q) {
  var empty = document.getElementById("mob-lines-empty");
  var count = document.getElementById("mob-lines-count");
  var query = (q || "").trim().toLowerCase();
  _filteredIdx = [];
  if (!query) {
    for (var i = 0; i < _captionLines.length; i++) _filteredIdx.push(i);
  } else {
    for (var j = 0; j < _captionLines.length; j++) {
      if (_captionLines[j].text.toLowerCase().indexOf(query) !== -1) _filteredIdx.push(j);
    }
  }
  _renderLineList();
  if (count) count.textContent = query ? _filteredIdx.length + " / " + _captionLines.length : "";
  if (empty) empty.style.display = (query && !_filteredIdx.length) ? "block" : "none";
}

/** Click a line to select it; Shift-click extends from the selection anchor. */
function selectCaptionLine(idx, event) {
  var line = _captionLines[idx];
  if (!line) return;
  var extend = !!(event && event.shiftKey && _lineSelectionAnchor >= 0);
  if (!extend) _lineSelectionAnchor = idx;
  var first = extend ? Math.min(_lineSelectionAnchor, idx) : idx;
  var last = extend ? Math.max(_lineSelectionAnchor, idx) : idx;
  var firstLine = _captionLines[first];
  var lastLine = _captionLines[last];
  // One writer. source: "line" is what arms the burn checkbox inside
  // _selDerive(), and the highlight span comes back out of the range instead of
  // being remembered here.
  if (dom.previewVideo && !dom.previewVideo.paused) dom.previewVideo.pause();
  applySelection({ start: firstLine.start, end: lastLine.end,
                   startPinned: true, endPinned: true,
                   preset: 0, source: "line" });
  seekVideoTo(sel.start);
  if (typeof _mobSyncSnaps === "function") _mobSyncSnaps();
  setEditorTab("lines");
  _setActiveLine(idx, true);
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
function _renderSelectedLines() {
  var list = document.getElementById("mob-lines-list");
  if (!list) return;
  var buttons = list.querySelectorAll(".mob-line-btn");
  for (var i = 0; i < buttons.length; i++) {
    var idx = parseInt(buttons[i].dataset.idx, 10);
    buttons[i].classList.toggle("selected",
      _selectedLineStart >= 0 && idx >= _selectedLineStart && idx <= _selectedLineEnd);
  }
  _renderLinesAction();
}

/** Footer action: add the current contiguous line selection to the cut. */
function _renderLinesAction() {
  var actions = document.getElementById("mob-lines-actions");
  var addBtn = document.getElementById("mob-lines-add");
  if (!actions || !addBtn) return;
  if (_selectedLineStart < 0 || _selectedLineEnd < 0 || !_captionLines.length) {
    actions.style.display = "none";
    return;
  }
  var lo = Math.min(_selectedLineStart, _selectedLineEnd);
  var hi = Math.max(_selectedLineStart, _selectedLineEnd);
  var a = _captionLines[lo];
  var b = _captionLines[hi];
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
function toggleRangeInCut(start, end, add) {
  var order = _cutOrderFor(start, end);
  if (order > 0) {
    removeCutRange(order - 1);
    if (dom && dom.clipStatus) {
      dom.clipStatus.textContent = _cutRanges.length
        ? "Clip: " + _cutRanges.length + " part" + (_cutRanges.length === 1 ? "" : "s")
          + " · " + cutTotalSeconds().toFixed(1) + "s"
        : "Cut cleared";
    }
    return;
  }
  if (add) add();
}

function addLineToCut(idx) {
  var line = _captionLines[idx];
  if (!line) return;
  _commitLinesToCut(line.start, line.end);
}

/** Add the whole contiguous line selection as one range (shift-click range on
 *  desktop; on a phone a tap selects a single line, which the row button also
 *  covers). */
function addSelectionToCut() {
  if (_selectedLineStart < 0 || _selectedLineEnd < 0) return;
  var lo = Math.min(_selectedLineStart, _selectedLineEnd);
  var hi = Math.max(_selectedLineStart, _selectedLineEnd);
  var a = _captionLines[lo];
  var b = _captionLines[hi];
  if (!a || !b) return;
  _commitLinesToCut(a.start, b.end);
}

function _commitLinesToCut(s, e) {
  s = Math.max(0, s);
  e = Math.max(s, e);
  if (e - s < MIN_CLIP_SECONDS) e = s + MIN_CLIP_SECONDS;

  // Merge first, then check the ceilings on the RESULT: adding a line that
  // touches an existing range costs nothing, and refusing that would be wrong.
  var merged = mergeLineRanges(_cutRanges.concat([{ start: s, end: e }]));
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

  _cutRanges = merged;
  renderCutTray();
  updateDownloadButton();
  markLinesInCut();
  if (dom && dom.clipStatus) {
    dom.clipStatus.textContent = "Clip: " + _cutRanges.length + " part"
      + (_cutRanges.length === 1 ? "" : "s") + " · " + total.toFixed(1) + "s";
  }
}

/** Tick the line rows the cut already covers. */
function markLinesInCut() {
  var rows = document.querySelectorAll(".mob-line-row");
  if (!rows.length) return;
  for (var i = 0; i < rows.length; i++) {
    var idx = parseInt(rows[i].dataset.idx, 10);
    var line = _captionLines[idx];
    if (!line) continue;
    var on = false;
    for (var j = 0; j < _cutRanges.length; j++) {
      var r = _cutRanges[j];
      if (line.start < r.end - 0.01 && line.end > r.start + 0.01) { on = true; break; }
    }
    if (on) { rows[i].classList.add("in-cut"); } else { rows[i].classList.remove("in-cut"); }
    var add = rows[i].querySelector(".mob-line-add");
    if (add) {
      var order = on ? _cutOrderFor(line.start, line.end) : 0;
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
function _setActiveLine(idx, scroll) {
  var list = document.getElementById("mob-lines-list");
  if (!list) return;
  if (idx === _activeLineIdx) {
    if (scroll && idx >= 0) _scrollLineIntoView(idx);
    return;
  }
  var prev = _activeLineIdx;
  _activeLineIdx = idx;
  var prevEl = (prev >= 0) ? list.querySelector(".mob-line-btn[data-idx=\"" + prev + "\"]") : null;
  if (prevEl) prevEl.classList.remove("active");
  if (idx >= 0) {
    var el = list.querySelector(".mob-line-btn[data-idx=\"" + idx + "\"]");
    if (el) {
      el.classList.add("active");
      if (scroll) _scrollLineIntoView(idx);
    }
  }
}

function _scrollLineIntoView(idx) {
  var list = document.getElementById("mob-lines-list");
  if (!list) return;
  var el = list.querySelector(".mob-line-btn[data-idx=\"" + idx + "\"]");
  if (el && el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
}

// ── Beats ──────────────────────────────────────────────────────────────
// A film has ~240 camera cuts and no way to find one. The beat index groups
// them into ~17 places (a beat ends when the colour changes, the dialogue
// pauses, or the picture fades), so "which part is this?" becomes a tap. The
// index is built once per film server-side and cached; this panel is instant
// on every visit after that.

var _beats = [];              // [{start, end, thumb, shots, why, line}]
var _beatPreset = "default";
var _beatsMediaId = null;
var _beatsTimer = null;

function loadBeats(mediaId) {
  _beats = [];
  _beatsMediaId = mediaId;
  stopBeatPolling();
  var list = document.getElementById("mob-beats-list");
  if (list) list.innerHTML = "";
  _beatState("");
  _beatShowBuild(false);
  fetchBeats(mediaId);
}

function stopBeatPolling() {
  if (_beatsTimer) {
    clearTimeout(_beatsTimer);
    _beatsTimer = null;
  }
}

// ── Beat state on the library grid ─────────────────────────────────────
// The scan runs on the server, so the grid can say which films are indexed and
// which are still scanning while you browse. Without it, starting a scan and
// navigating away meant remembering which film you started.

var _beatIndexed = null;   // {media_id: true}; null until the first fetch lands
var _beatActive = {};      // {media_id: {progress, queued}}
var _beatJobsTimer = null;
// "all" | "ready" | "none". A library of 2,106 films is mostly unindexed, so
// finding the ones you can edit by beat is the practical question, and finding
// the ones you cannot is how you pick what to scan next.
var _beatFilter = "all";
var _beatIndexedCount = -1;

function refreshBeatJobs() {
  fetch("api/beats/jobs")
    .then(function(r) { return r.ok ? r.json() : null; })
    .then(function(d) {
      if (!d) return;
      _beatIndexed = {};
      (d.indexed || []).forEach(function(id) { _beatIndexed[id] = true; });
      _beatActive = {};
      var jobs = d.jobs || [];
      for (var i = 0; i < jobs.length; i++) _beatActive[jobs[i].media_id] = jobs[i];
      paintBeatBadges();
      // A scan finishing changes which films belong in a filtered grid, so the
      // grid has to be rebuilt. Only when membership actually changed: the poll
      // runs every 5s during a scan and re-rendering 2,000 cards on each tick
      // would be absurd.
      var count = (d.indexed || []).length;
      if (count !== _beatIndexedCount) {
        _beatIndexedCount = count;
        if (_beatFilter === "ready" || _beatFilter === "none") renderLibrary(getSearchText());
      }
      // Poll only while a scan is in flight: a grid of 2,000 cards must not
      // poll for nothing, and a finished scan changes one badge once.
      stopBeatJobsPolling();
      if (jobs.length) _beatJobsTimer = setTimeout(refreshBeatJobs, 5000);
    })
    .catch(function() {});
}

function stopBeatJobsPolling() {
  if (_beatJobsTimer) {
    clearTimeout(_beatJobsTimer);
    _beatJobsTimer = null;
  }
}

function paintBeatBadges() {
  if (_beatIndexed === null) return;
  var cards = document.querySelectorAll(".card[data-id]");
  for (var i = 0; i < cards.length; i++) {
    var card = cards[i];
    var mid = parseInt(card.getAttribute("data-id"), 10);
    var job = _beatActive[mid];
    var badge = card.querySelector(".card-beats");
    if (!job && !_beatIndexed[mid]) {
      if (badge && badge.parentNode) badge.parentNode.removeChild(badge);
      continue;
    }
    if (!badge) {
      badge = document.createElement("span");
      card.appendChild(badge);   // .card is position:relative, so it pins to the corner
    }
    if (job) {
      badge.className = "card-beats busy";
      badge.textContent = job.queued ? "queued" : (job.progress || 0) + "%";
      badge.title = job.queued ? "Waiting behind another scan" : "Indexing the film";
    } else {
      badge.className = "card-beats ready";
      badge.textContent = "";
      badge.title = "Beat index ready";
    }
  }
}

function fetchBeats(mediaId) {
  if (mediaId == null) mediaId = _beatsMediaId;
  if (mediaId == null) return;
  var panel = document.getElementById("mob-beats");
  fetch("api/beats/" + mediaId + "?preset=" + encodeURIComponent(_beatPreset))
    .then(function(r) { return r.ok ? r.json() : null; })
    .then(function(data) {
      // Ignore a slow answer for a film the user has already left.
      if (_beatsMediaId !== mediaId) return;
      if (!data) {
        setPanelAvailable(panel, true);
        _beatState("Could not open this film's moments. Reopen the film to try again.",
                   "Could not open this film's moments.");
        _beatShowBuild(true);
        return;
      }
      setPanelAvailable(panel, true);
      if (data.status === "ready") {
        _beats = data.beats || [];
        _beatShowBuild(false);
        _renderBeats(data);
        return;
      }
      _beats = [];
      var list = document.getElementById("mob-beats-list");
      if (list) list.innerHTML = "";
      if (data.status === "building") {
        var pct = typeof data.progress === "number" ? data.progress : 0;
        // Scans are serialised server-side: one film at a time. A queued film
        // sits at 0% until the running one finishes, so say so - "0%" alone
        // reads as a stall. The poll keeps running either way.
        _beatState(data.queued
          ? "Waiting behind another scan. It will start on its own, so you can leave this page."
          : "Indexing the film: " + pct + "%. About a minute per ten.");
        _beatShowBuild(false);
        stopBeatPolling();
        _beatsTimer = setTimeout(function() { fetchBeats(mediaId); }, 3000);
      } else {
        _beatState("Not scanned yet. Scan this film under ⋯ in the footer and its scene changes become places you can tap.",
                   "This film hasn't been scanned yet.");
        var buildBtn = document.getElementById("mob-beats-build");
        if (buildBtn) {
          // mediaDuration is set only once the video metadata arrives; the
          // library item's Plex duration is there from the first frame, so the
          // estimate is never missing just because the panel opened early.
          var durS = state.mediaDuration ||
            ((state.currentItem && state.currentItem.duration)
              ? state.currentItem.duration / 1000 : 0);
          var estMin = _beatBuildMinutes(durS);
          buildBtn.textContent = estMin
            ? "Scan for moments (about " + estMin + " min)"
            : "Scan for moments";
        }
        _beatShowBuild(true);
      }
    })
    .catch(function() {
      // A failed read is not "this film has no beats". Hiding the tab left a
      // film with no panel at all and no way back: keep the tab, say what
      // happened, and let the next open retry.
      setPanelAvailable(panel, true);
      _beatState("Could not open this film's moments. Reopen the film to try again.",
                 "Could not open this film's moments.");
      _beatShowBuild(true);
    });
}

function buildBeats() {
  var mediaId = _beatsMediaId;
  if (mediaId == null) return;
  _beatState("Starting…");
  _beatShowBuild(false);
  fetch("api/beats/" + mediaId, { method: "POST" })
    .then(function(r) { return r.json().catch(function() { return {}; }); })
    .then(function(data) {
      if (data && data.status === "ready") {
        fetchBeats(mediaId);
        return;
      }
      if (data && data.status === "building") {
        _beatState("Indexing the film: starting…");
        stopBeatPolling();
        _beatsTimer = setTimeout(function() { fetchBeats(mediaId); }, 1500);
        // The grid keeps a scan badge while this runs, so leaving the editor
        // still shows which film is working.
        refreshBeatJobs();
        return;
      }
      _beatState("Could not start the index. " + ((data && data.detail) || ""));
      _beatShowBuild(true);
    })
    .catch(function() {
      _beatState("Could not start the index.");
      _beatShowBuild(true);
    });
}

/* A scan runs about 3.3x realtime on this host (the P2.6 audit's measured rate),
   so the build button can say roughly how long a film will take. It used to
   promise nothing: "Build beat index" on a feature film is a half-hour job, and
   the phone pass read the button as something that would finish soon. Rounded
   to five minutes so it reads as an estimate, never a promise. */
function _beatBuildMinutes(durationSec) {
  if (!(durationSec > 0)) return 0;
  return Math.max(5, Math.round((durationSec / 3.3) / 60 / 5) * 5);
}

/* The name a camera roll shows, which is not the name the server stores. The
   clip filename is the cache key (naming.py) and has to stay a serial
   number; the browser is free to save it under a readable one. */
function clipDownloadName(filename, item, startSec, endSec) {
  if (!item || !item.title || !(endSec > startSec)) return filename;
  var extMatch = /\.[A-Za-z0-9]+$/.exec(filename || "");
  var ext = extMatch ? extMatch[0] : ".mp4";
  var title = String(item.title).replace(/[\\/:*?"<>|]+/g, "").trim().slice(0, 60).trim() || "clip";
  function stamp(sec) {
    var s = Math.max(0, Math.floor(sec));
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
    if (h) return h + "h" + (m < 10 ? "0" : "") + m + "m";
    return m + "m" + (r < 10 ? "0" : "") + r + "s";
  }
  return title + (item.year ? " (" + item.year + ")" : "") +
    " " + stamp(startSec) + "-" + stamp(endSec) + ext;
}

function _beatState(text, sheetText) {
  // Two readers, and the sentence is not the same for both: the Beats tab
  // points at the rows ("tap one"), the ⋯ sheet is where the build button
  // lives. `sheetText` defaults to `text` when the sentence works in both.
  var a = document.getElementById("mob-beats-state");
  if (a) a.textContent = text || "";
  var b = document.getElementById("mob-beats-state-set");
  if (b) b.textContent = (sheetText == null ? text : sheetText) || "";
}

function _beatShowBuild(show) {
  var el = document.getElementById("mob-beats-build");
  if (el) el.style.display = show ? "" : "none";
  // The hint explains the button, so it goes when the button does: once an
  // index exists the group is a status line, not an instruction.
  var hint = document.getElementById("mob-beats-set-hint");
  if (hint) hint.style.display = show ? "" : "none";
}


/* ── Beat thumbnails, metered ──────────────────────────────────────────────
   A beat row's picture is a cold ffmpeg seek (0.75 to 1.5s here on the spinners)
   and a 125-beat film means 125 of them. Handing every row a src put ~70 seeks
   in flight at item open, which starved the preview's own reads: the video sat
   on "Loading preview..." and every other tap took seconds. `loading="lazy"`
   does not help, it still loads a screen-and-a-bit ahead.

   An IntersectionObserver is the obvious tool and it was the wrong one here: the
   list is a nested scroll container that sits mostly below the fold, so its
   intersection maths kept disagreeing with what was actually on screen (rows
   reported as visible with no picture, for as long as you cared to wait). This
   compares rectangles directly instead, on a rAF-throttled scroll, and caps the
   in-flight count. Measured: 2 pictures on a fresh film instead of 70 requests,
   and the video reaches readyState 4 in 0.67s. */
var _thumbQueue = [];
var _thumbActive = 0;
var _THUMB_MAX = 4;  // the server extracts 2 at a time, so this is queue depth
var _thumbScrollBound = false;

/** Still worth a seek? A scrolled-past row keeps its data-src and leaves the
 *  queue, so a flick through the list does not sit behind pictures nobody is
 *  waiting for. */
function _thumbWanted(im) {
  var list = document.getElementById("mob-beats-list");
  if (!list || !im.isConnected) return true;
  var box = list.getBoundingClientRect();
  var r = im.getBoundingClientRect();
  return !(r.bottom < box.top - 260 || r.top > box.bottom + 260);
}

function _thumbPump() {
  while (_thumbActive < _THUMB_MAX && _thumbQueue.length) {
    var im = _thumbQueue.shift();
    if (!im || !im.dataset || !im.dataset.src) continue;
    if (!_thumbWanted(im)) { im.dataset.queued = ""; continue; }
    var src = im.dataset.src;
    im.removeAttribute("data-src");
    im.dataset.queued = "";
    _thumbActive++;
    im.onload = im.onerror = function() {
      _thumbActive--;
      this.onload = this.onerror = null;
      _thumbPump();
    };
    im.src = src;
  }
}

/** Queue every row thumbnail within one screen of the list's own viewport. */
function _loadBeatThumbs() {
  var list = document.getElementById("mob-beats-list");
  if (!list) return;
  var box = list.getBoundingClientRect();
  var rows = list.querySelectorAll(".mob-beat-row");
  for (var i = 0; i < rows.length; i++) {
    var img = rows[i].querySelector(".mob-beat-thumb");
    if (!img || !img.dataset.src || img.dataset.queued === "1") continue;
    var r = rows[i].getBoundingClientRect();
    if (r.bottom < box.top - 200 || r.top > box.bottom + 200) continue;
    img.dataset.queued = "1";
    _thumbQueue.push(img);
  }
  _thumbPump();
}

function _watchBeatThumbs() {
  _loadBeatThumbs();
  if (_thumbScrollBound) return;
  var list = document.getElementById("mob-beats-list");
  if (!list) return;
  var ticking = false;
  list.addEventListener("scroll", function() {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(function() { ticking = false; _loadBeatThumbs(); });
  }, { passive: true });
  _thumbScrollBound = true;
}

/** The header line as plain text, which is what gets pasted into a post. */
function filmLineText() {
  var t = dom.detailTitle ? (dom.detailTitle.textContent || "") : "";
  var m = dom.detailMeta ? (dom.detailMeta.textContent || "") : "";
  return (t + m).trim();
}

/** Copy that line. Falls back to a hidden textarea because clipboard write is
 *  blocked outside a secure context and in some in-app browsers. */
function copyFilmLine() {
  var text = filmLineText();
  if (!text) return;
  var btn = dom.detailCopy;
  var done = function() {
    if (!btn) return;
    btn.classList.add("copied");
    btn.setAttribute("aria-label", "Copied");
    setTimeout(function() {
      btn.classList.remove("copied");
      btn.setAttribute("aria-label", "Copy title, year and director");
    }, 1200);
  };
  var fallback = function() {
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
      done();
    } catch (e) { /* nothing sensible left to try */ }
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done, fallback);
  } else {
    fallback();
  }
}

/** The mark pair is sticky under the pinned head, so its offset has to be the
 *  head's real height: the player is a vh/vw minimum, the ribbon and the film
 *  strip come and go. Measured rather than reconstructed in CSS, because a
 *  wrong guess here hides the controls behind the player instead of below it. */
function syncHeadHeight() {
  var head = document.querySelector(".player-card");
  if (!head) return;
  var h = Math.round(head.getBoundingClientRect().height);
  document.documentElement.style.setProperty("--head-h", h + "px");
}

function watchHeadHeight() {
  syncHeadHeight();
  var head = document.querySelector(".player-card");
  if (!head || !("ResizeObserver" in window)) return;
  if (head._headObs) return;
  head._headObs = new ResizeObserver(syncHeadHeight);
  head._headObs.observe(head);
}

/** Which tray position covers this span? 0 when nothing does. */
function _cutOrderFor(start, end) {
  for (var i = 0; i < _cutRanges.length; i++) {
    var r = _cutRanges[i];
    if (start < r.end - 0.01 && end > r.start + 0.01) return i + 1;
  }
  return 0;
}

/** Ribbon: beat starts as hairlines, the cut as a bottom rule. Overview only,
 *  never a control, so nothing here needs a 44px target. Redrawn from state on
 *  every beat load and every tray change rather than incrementally, because two
 *  writers keeping one paint in step is how a ribbon starts lying. */
function paintOverviewTicks() {
  var md = (typeof state !== "undefined" && state.mediaDuration) || 0;
  if (!(md > 0)) return;
  var beats = document.getElementById("mob-ov-beats");
  if (beats) {
    var html = "";
    if (_beats && _beats.length) {
      for (var i = 0; i < _beats.length; i++) {
        var pct = (_beats[i].start / md) * 100;
        if (pct < 0 || pct > 100) continue;
        html += '<span class="mob-ov-tick" style="left:' + pct.toFixed(3) + '%"></span>';
      }
    }
    beats.innerHTML = html;
  }
  var cut = document.getElementById("mob-ov-cut");
  if (cut) {
    var seg = "";
    for (var j = 0; j < _cutRanges.length; j++) {
      var r = _cutRanges[j];
      var left = (r.start / md) * 100;
      var width = ((r.end - r.start) / md) * 100;
      seg += '<span class="mob-ov-seg" style="left:' + left.toFixed(3) +
             '%;width:' + Math.max(width, 0.25).toFixed(3) + '%"></span>';
    }
    cut.innerHTML = seg;
  }
}
/** Beat length with its unit, never a bare m:ss. Beside a timecode, "2:28" is
 *  ambiguous about whether it is the end or the length; "2m 28s" is not. */
function _beatDur(seconds) {
  var n = Math.round(seconds);
  if (n < 60) return n + "s";
  return Math.floor(n / 60) + "m " + (n % 60) + "s";
}

function _renderBeats(data) {
  var list = document.getElementById("mob-beats-list");
  if (!list) return;
  var n = _beats.length;
  _beatState(n
      ? n + " moments · about " + Math.round(data.median || 0) + "s apart · tap one to jump there"
      : "No moments found in this film.",
    n
      ? n + " moments found · about " + Math.round(data.median || 0) + "s apart"
      : "No moments found in this film.");
  list.innerHTML = "";
  _thumbQueue.length = 0;  // stale nodes, nothing to load
  for (var i = 0; i < _beats.length; i++) {
    (function(idx) {
      var b = _beats[idx];
      var row = document.createElement("div");
      row.className = "mob-beat-row";
      row.dataset.idx = idx;

      // The row carries the add button as a SIBLING of the beat button: a
      // nested <button> is invalid HTML and the parser hoists it out.
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mob-beat-btn";
      btn.dataset.idx = idx;
      btn.title = fmtTime(Math.floor(b.start)) + " - " + fmtTime(Math.ceil(b.end));

      var img = document.createElement("img");
      img.className = "mob-beat-thumb";
      img.loading = "lazy";
      img.alt = "";
      // src arrives when the row nears the viewport (see _watchBeatThumbs).
      img.dataset.src = "api/frame/" + _beatsMediaId + "?t=" + (b.thumb || b.start);
      img.decoding = "async";
      btn.appendChild(img);

      // Two lines, same shape as a dialogue row: the thing you read first, then
      // the numbers that say where and how long. The quote carries the weight
      // because it is what makes one beat feel like a scene and another like a
      // transition; a timecode never did that.
      var body = document.createElement("span");
      body.className = "mob-beat-body";

      var quote = document.createElement("span");
      quote.className = b.line ? "mob-beat-quote" : "mob-beat-quote is-empty";
      quote.textContent = b.line ? "\u201C" + b.line + "\u201D" : "No dialogue";
      body.appendChild(quote);

      var meta = document.createElement("span");
      meta.className = "mob-beat-meta";
      var tc = document.createElement("span");
      tc.className = "mob-beat-tc";
      tc.textContent = fmtTime(Math.floor(b.start));
      var dur = document.createElement("span");
      dur.className = "mob-beat-dur";
      dur.textContent = _beatDur(b.end - b.start);
      meta.appendChild(tc);
      meta.appendChild(dur);
      body.appendChild(meta);

      btn.appendChild(body);
      btn.addEventListener("click", function() { tapBeat(idx); });

      var add = document.createElement("button");
      add.type = "button";
      add.className = "mob-beat-add";
      add.dataset.idx = idx;
      add.setAttribute("aria-label", "Add this moment to the clip");
      add.textContent = "+";
      add.addEventListener("click", function(e) {
        if (e) { e.stopPropagation(); e.preventDefault(); }
        var b = _beats[idx];
        if (!b) return;
        toggleRangeInCut(b.start, b.end, function() { addBeatToCut(idx); });
      });

      row.appendChild(btn);
      row.appendChild(add);
      list.appendChild(row);
    })(i);
  }
  markBeatsInCut();
  paintOverviewTicks();
  _watchBeatThumbs();
}

/** Tap: seek to the beat and mark both edges, so "+ Add current range" and the
 *  preview both work on it. Zero precision: no playhead, no drag. */
function tapBeat(idx) {
  var b = _beats[idx];
  if (!b) return;
  // A beat tap is a decision, not a preview: park the playhead. Left playing,
  // the picture ran away from the beat's IN the moment you tapped it, so "the
  // playhead is at the in point" was true for about one frame.
  if (dom.previewVideo && !dom.previewVideo.paused) dom.previewVideo.pause();
  // One writer, and the beat row highlight is derived from the resulting range
  // rather than painted here — that is what stops a stale row outliving a
  // selection made another way.
  applySelection({ start: b.start, end: b.end, startPinned: true, endPinned: true,
                   preset: 0, source: "beat" });
  seekVideoTo(sel.start);
  // Both edges are pinned now, so both frame previews should show what the beat
  // will actually cut — the whole point of tapping a beat rather than nudging.
  if (typeof _mobSyncSnaps === "function") _mobSyncSnaps();
  // Same sentence in the two places a reader might be looking: the panel you
  // just tapped in, and the status line under the player.
  var msg = "Moment " + fmtTime(Math.floor(b.start)) + " → " + fmtTime(Math.ceil(b.end)) +
            " · " + (b.end - b.start).toFixed(1) + "s · IN and OUT set";
  if (typeof _beatState === "function") _beatState(msg);
  if (typeof _mobEls !== "undefined" && _mobEls.status) _mobEls.status.textContent = msg;
}

/** Append the whole beat to the cut tray, merging into anything it touches. */
function addBeatToCut(idx) {
  var b = _beats[idx];
  if (!b) return;
  _commitLinesToCut(b.start, b.end);
}

function _setActiveBeat(idx) {
  var list = document.getElementById("mob-beats-list");
  if (!list) return;
  var buttons = list.querySelectorAll(".mob-beat-btn");
  for (var i = 0; i < buttons.length; i++) {
    buttons[i].classList.toggle("active", parseInt(buttons[i].dataset.idx, 10) === idx);
  }
}

/** Tick the beat rows the cut already covers. */
function markBeatsInCut() {
  var rows = document.querySelectorAll(".mob-beat-row");
  if (!rows.length) return;
  for (var i = 0; i < rows.length; i++) {
    var idx = parseInt(rows[i].dataset.idx, 10);
    var b = _beats[idx];
    if (!b) continue;
    var on = false;
    for (var j = 0; j < _cutRanges.length; j++) {
      var r = _cutRanges[j];
      if (b.start < r.end - 0.01 && b.end > r.start + 0.01) { on = true; break; }
    }
    rows[i].classList.toggle("in-cut", on);
    var add = rows[i].querySelector(".mob-beat-add");
    // The tray position, not a tick: "which range is this?" is the question a
    // second tap actually asks, and the tray answers it by position. The number
    // is also the button's label, because tapping it removes that range.
    if (add) {
      var order = on ? _cutOrderFor(b.start, b.end) : 0;
      add.textContent = on ? order + "✕" : "+";
      add.setAttribute("aria-pressed", on ? "true" : "false");
      add.setAttribute("aria-label", on
        ? "Remove part " + order + " from the clip"
        : "Add this moment to the clip");
    }
  }
}

/** Binary search: last line whose start <= t, and end >= t. */
function _findLineAt(t) {
  var lo = 0, hi = _captionLines.length - 1, found = -1;
  while (lo <= hi) {
    var mid = (lo + hi) >> 1;
    if (_captionLines[mid].start <= t) { found = mid; lo = mid + 1; }
    else { hi = mid - 1; }
  }
  if (found >= 0 && _captionLines[found].end >= t) return found;
  return -1;
}

// ── Quote search (subtitle lines across the whole library) ────────────

var _searchMode = "title";
var _quoteTimer = null;
var _lastQuoteQuery = "";
var __pendingQuote = null;   // {media_id, start, end} handed to loadCaptionLines

// Current text in the library search box. One accessor so a re-render can
// never disagree with what the input says.
function getSearchText() {
  return dom.search ? dom.search.value : "";
}

// Filter the grid by whether a film has a beat index. The set comes from
// /api/beats/jobs, which already carries every indexed id in one response, so
// this costs no extra request.
var _BEAT_FILTER_KEY = "scenester.beatFilter";

function _readStoredBeatFilter() {
  try {
    var v = window.localStorage.getItem(_BEAT_FILTER_KEY);
    return (v === "ready" || v === "none") ? v : "all";
  } catch (e) {
    return "all";        // private mode or storage off: no memory, no failure
  }
}

function _storeBeatFilter(mode) {
  try { window.localStorage.setItem(_BEAT_FILTER_KEY, mode); } catch (e) {}
}

// Paint the three buttons from _beatFilter, without touching the grid. Split
// out because a refresh restores the filter before any cards exist.
function _paintBeatFilterButtons() {
  var btns = document.querySelectorAll("#beat-filter .seg-btn");
  for (var i = 0; i < btns.length; i++) {
    var on = btns[i].dataset.beat === _beatFilter;
    btns[i].classList.toggle("active", on);
    btns[i].setAttribute("aria-pressed", on ? "true" : "false");
  }
}

// Called once, before the first loadLibrary: a refresh should not drop you back
// on all 2,106 films when you were looking at the fifteen you can edit by beat.
function restoreBeatFilter() {
  _beatFilter = _readStoredBeatFilter();
  _paintBeatFilterButtons();
}

function setBeatFilter(mode) {
  if (mode !== "ready" && mode !== "none") mode = "all";
  _beatFilter = mode;
  _storeBeatFilter(mode);
  _paintBeatFilterButtons();
  renderLibrary(getSearchText());
}

function setSearchMode(mode) {
  if (mode !== "quote") mode = "title";
  _searchMode = mode;
  var btn = document.getElementById("search-mode-btn");
  var s = dom.search;
  if (btn) {
    btn.classList.toggle("on", mode === "quote");
    btn.setAttribute("aria-pressed", mode === "quote" ? "true" : "false");
  }
  if (mode === "quote") {
    if (s) s.placeholder = "Search dialogue";
    runQuoteSearch(s ? s.value : "");
  } else {
    if (s) s.placeholder = "Search titles";
    hideQuoteResults();
    renderLibrary(s ? s.value : "");
  }
}

function toggleSearchMode() {
  setSearchMode(_searchMode === "quote" ? "title" : "quote");
}

// ── Sort sheet, filter chips, alphabet rail, recently opened ───────────
// Sort used to be a <select> and the beat filter a three-button bar, both in
// the header. They are one sheet now, and the only thing the header shows is
// the search field plus a button that opens it.

var SORT_LABELS = {
  "title": "Title",
  "year-desc": "Newest first",
  "year-asc": "Oldest first",
  "duration-desc": "Longest first",
  "duration-asc": "Shortest first",
  "added-desc": "Recently added",
  "random": "Random",
};

function openLibrarySheet() {
  var sheet = document.getElementById("lib-sheet");
  if (!sheet) return;
  _paintSortChips();
  sheet.hidden = false;
  document.body.classList.add("sheet-open");
}

function closeLibrarySheet(ev) {
  var sheet = document.getElementById("lib-sheet");
  if (!sheet) return;
  // A tap on the scrim closes it; a tap inside the panel must not.
  if (ev && ev.target !== sheet) return;
  sheet.hidden = true;
  document.body.classList.remove("sheet-open");
}

function setSort(key) {
  currentSort = key;
  _paintSortChips();
  renderLibrary(getSearchText());
}

function _paintSortChips() {
  var btns = document.querySelectorAll("#sort-chips .seg-btn");
  for (var i = 0; i < btns.length; i++) {
    var on = btns[i].dataset.sort === currentSort;
    btns[i].classList.toggle("active", on);
    btns[i].setAttribute("aria-pressed", on ? "true" : "false");
  }
}

// The chip row is the only place an active filter is visible without opening
// the sheet, so it has to be rebuilt from state on every render rather than
// toggled by the handler that changed things.
function _renderChips() {
  var row = document.getElementById("chip-row");
  if (!row) return;
  var chips = [];
  if (currentSort !== "title") {
    chips.push({
      label: SORT_LABELS[currentSort] || currentSort,
      action: "setSort('title')",
    });
  }
  if (_beatFilter === "ready" || _beatFilter === "none") {
    chips.push({
      label: _beatFilter === "ready" ? "Scanned" : "Not scanned",
      action: "setBeatFilter('all')",
    });
  }
  if (!chips.length) {
    row.hidden = true;
    row.innerHTML = "";
    return;
  }
  row.hidden = false;
  row.innerHTML = chips.map(function (c) {
    return '<button type="button" class="chip" onclick="' + c.action + '">' +
      escHtml(c.label) +
      '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor"' +
      ' stroke-width="2.2" stroke-linecap="round" aria-hidden="true">' +
      '<path d="M6 6l12 12M18 6L6 18"/></svg>' +
      '</button>';
  }).join("");
}

var _RECENT_KEY = "scenester.recent";

function _readRecent() {
  try {
    var raw = window.localStorage.getItem(_RECENT_KEY);
    var arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr : [];
  } catch (e) {
    return [];
  }
}

// Three is the row's width, not a preference: a fourth would scroll.
function recordOpened(mediaId) {
  var list = _readRecent().filter(function (x) { return x !== mediaId; });
  list.unshift(mediaId);
  list = list.slice(0, 3);
  try { window.localStorage.setItem(_RECENT_KEY, JSON.stringify(list)); } catch (e) {}
  renderContinue();
}

function renderContinue() {
  var row = document.getElementById("continue-row");
  var list = document.getElementById("continue-list");
  if (!row || !list) return;
  var byId = {};
  (state.items || []).forEach(function (it) { byId[it.media_id] = it; });
  var items = _readRecent().map(function (id) { return byId[id]; }).filter(Boolean);
  if (!items.length) {
    row.hidden = true;
    list.innerHTML = "";
    return;
  }
  row.hidden = false;
  list.innerHTML = items.map(function (it) {
    var p = parseTitle(it.title);
    return '<button type="button" class="continue-item" onclick="selectItem(' + it.media_id + ')">' +
      '<span class="continue-poster">' +
        (it.thumb ? '<img src="api/thumb/' + it.media_id + '" alt="" loading="lazy">' : '') +
      '</span>' +
      '<span class="continue-name">' + escHtml(p.name || it.title || "") + '</span>' +
    '</button>';
  }).join("");
}

function hideQuoteResults() {
  var box = document.getElementById("quote-results");
  if (box) box.style.display = "none";
  if (dom.libraryGrid) dom.libraryGrid.style.display = "";
  if (dom.emptyState) dom.emptyState.style.display = "none";
}

function runQuoteSearch(q) {
  _lastQuoteQuery = (q || "").trim();
  clearTimeout(_quoteTimer);
  _quoteTimer = setTimeout(function() { fetchQuoteResults(_lastQuoteQuery); }, 250);
}

function fetchQuoteResults(query) {
  var box = document.getElementById("quote-results");
  if (!box) return;
  if (!query) { hideQuoteResults(); return; }
  if (dom.libraryGrid) dom.libraryGrid.style.display = "none";
  if (dom.emptyState) dom.emptyState.style.display = "none";
  box.style.display = "block";
  box.innerHTML = "<div class='quote-status'>Searching lines...</div>";
  fetch("api/quotes?q=" + encodeURIComponent(query))
    .then(function(r) { return r.ok ? r.json() : { matches: [] }; })
    .then(function(data) {
      if (_lastQuoteQuery !== query) return;   // stale response
      renderQuoteResults(box, data.matches || [], query, !!data.truncated);
    })
    .catch(function() {
      if (_lastQuoteQuery !== query) return;
      box.innerHTML = "<div class='empty-state'><div class='empty-text'>Search failed</div><div class='empty-sub'>Is Plex reachable?</div></div>";
    });
}

function renderQuoteResults(box, matches, query, truncated) {
  box.style.display = "block";
  if (!matches.length) {
    box.innerHTML = "<div class='empty-state'><div class='empty-text'>No lines match \"" + escHtml(query) + "\"</div>"
      + "<div class='empty-sub'>Lines mode searches subtitle text in every movie.</div></div>";
    return;
  }
  var note = truncated
    ? " <span class='quote-note'>(first " + matches.length + " — refine your search)</span>"
    : "";
  var html = "<div class='results-header'>Lines matching \"" + escHtml(query) + "\" <span class='result-count'>" + matches.length + "</span>" + note + "</div>"
    + "<div class='quote-grid'>";
  for (var i = 0; i < matches.length; i++) {
    var m = matches[i];
    html += "<div class='quote-card' data-mid='" + m.media_id + "' data-start='" + m.start + "' data-end='" + m.end + "' onclick='openQuoteMatch(this)'>"
      + "<button class='quote-pick' type='button' aria-label='Add line to cut'"
      + " onclick='pickQuoteLine(event, this)'>+</button>"
      + "<img class='quote-thumb' src='api/thumb/" + m.media_id + "' alt='' loading='lazy'>"
      + "<div class='quote-body'>"
      + "<div class='quote-title'>" + escHtml(m.title) + (m.year ? " <span class='quote-year'>" + escHtml(m.year) + "</span>" : "") + "</div>"
      + "<div class='quote-time'>" + fmtTime(Math.floor(m.start)) + "</div>"
      + "<div class='quote-text'>" + escHtml(m.text) + "</div>"
      + "</div></div>";
  }
  html += "</div>";
  box.innerHTML = html;
  // Keep ticks visible across re-searches: the basket outlives the query.
  refreshQuotePicks();
}

function openQuoteMatch(el) {
  var mid = parseInt(el.getAttribute("data-mid"), 10);
  var start = parseFloat(el.getAttribute("data-start"));
  var end = parseFloat(el.getAttribute("data-end"));
  if (!mid || isNaN(start) || isNaN(end)) return;
  // Hand the exact line to the detail view; loadCaptionLines applies it
  // once that movie's lines are fetched.
  __pendingQuote = { media_id: mid, start: start, end: end };
  selectItem(mid);
}

// ── Clip Download ──────────────────────────────────────────────────────

var _clipPollTimer = null;
var _clipPollCancel = null;   // rejects the in-flight poll (set by pollClipStatus)

/** Stop any in-flight clip status polling. Called when leaving the detail view. */
function cancelClipPolling() {
  if (_clipPollTimer) {
    clearTimeout(_clipPollTimer);
    _clipPollTimer = null;
  }
  if (typeof _clipPollCancel === "function") {
    var cancel = _clipPollCancel;
    _clipPollCancel = null;
    cancel();
  }
}

var _clipInFlight = false;

async function downloadClip() {
  if (!dom) return;

  // Re-entrancy guard: Enter bypassed the disabled button, and two runs shared
  // one poll handle — whichever settled first cleared the other's timer, so the
  // second export was stranded with no error.
  if (_clipInFlight) return;

  if (!state.currentItem) {
    if (dom.clipStatus) dom.clipStatus.textContent = "No item selected";
    return;
  }

  var mediaId = state.currentItem.media_id || state.currentItem.id;
  if (!mediaId) {
    if (dom.clipStatus) dom.clipStatus.textContent = "No media ID";
    return;
  }

  var startSec = _sliderStart || 0;
  var endSec = _sliderEnd || 0;
  var useCut = _cutRanges.length > 0;
  var cutSeconds = cutTotalSeconds();

  // Same predicate as the button, so Enter and any programmatic caller cannot
  // post a range the UI itself refuses (the backend answers 400 instead).
  // A populated cut is a valid request on its own: the current marks are only
  // needed while you are still adding ranges.
  if (!useCut && !clipRangeReady()) {
    if (dom.clipStatus) dom.clipStatus.textContent = "Set a clip range of at least " + MIN_CLIP_SECONDS + "s";
    return;
  }

  _clipInFlight = true;
  if (typeof _stopCutPreview === "function") _stopCutPreview();
  if (dom.btnDownload) {
    dom.btnDownload.disabled = true;
    dom.btnDownload.textContent = "Clipping...";
    // _mobRender writes the label and disabled state only when they differ from
    // what it last wrote. Writing here without clearing that cache left the
    // button on "Clipping..." (disabled) after the export settled, because the
    // renderer saw nothing to change. Clearing the two fields makes the render
    // at the end of the export put the real label back.
    if (typeof _mobLast !== "undefined" && _mobLast) { _mobLast.dl = null; _mobLast.dlDisabled = null; }
  }
  if (dom.clipStatus) dom.clipStatus.textContent = "";
  // Progress UI (unified #mob-clip-progress* — dom.clipProgress* re-point there)
  if (dom.clipProgress) dom.clipProgress.style.display = "block";
  if (dom.clipProgressFill) dom.clipProgressFill.style.width = "0%";
  if (dom.clipProgressText) {
    dom.clipProgressText.textContent = useCut
      ? "Joining " + _cutRanges.length + " parts (" + cutSeconds.toFixed(1) + "s)..."
      : "Starting " + (_clipFormat === "gif" ? "GIF " : "clip ") + fmtTime(startSec) + "-" + fmtTime(endSec) + "...";
  }

  try {
    // 1) Start clip generation (returns immediately)
    var reqBody = {
      media_id: mediaId,
      captions: _captionsEnabled,
      vertical: _verticalEnabled,
      caption_color: _captionColor,
      caption_position: _captionPosition,
      caption_size: _captionSize,
      caption_style: _captionStyle,
      format: _clipFormat,
    };
    // Only when the open item has audio: omitted means "the item's default",
    // which the server resolves from Plex's `selected` marker.
    if (_audioTrack !== null && _audioTrack !== undefined) {
      reqBody.audio_track = _audioTrack;
    }
    if (useCut) {
      // Order is the edit; the backend stitches them in exactly this order.
      reqBody.ranges = _cutRanges.map(function(r) {
        return { start_sec: r.start, end_sec: r.end };
      });
    } else {
      reqBody.start_sec = startSec;
      reqBody.end_sec = endSec;
    }
    var startResp = await fetch("api/clip", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(reqBody),
    });

    if (!startResp.ok) {
      var errData = await startResp.json().catch(function() { return {}; });
      throw new Error(errData.detail || "HTTP " + startResp.status);
    }

    var startData = await startResp.json();
    var filename = startData.filename;

    // 2) Poll until done
    var result = await pollClipStatus(filename);

    // 3) Download — unless the user left the detail view meanwhile (the clip is
    // still in the gallery, but nothing should pop up unprompted).
    if (!state.currentItem || (state.currentItem.media_id || state.currentItem.id) !== mediaId) {
      return;
    }
    if (result.done && !result.error) {
      var saveName = useCut
        ? filename
        : clipDownloadName(filename, state.currentItem, startSec, endSec);
      var a = document.createElement("a");
      a.href = "api/download/" + encodeURIComponent(filename);
      a.download = saveName;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);

      if (dom.clipStatus) {
        dom.clipStatus.textContent = useCut
          ? "Downloaded cut: " + _cutRanges.length + " ranges, " + cutSeconds.toFixed(1) + "s"
          : "Downloaded " + saveName + " (" + Math.round(endSec - startSec) + "s)";
      }
      if (useCut) clearCut();
      loadClipGallery();
    } else {
      throw new Error(result.error || "Unknown error");
    }
  } catch (err) {
    if (err && err.message === "Clip polling cancelled") return;
    if (dom.clipStatus) dom.clipStatus.textContent = "Error: " + err.message;
  } finally {
    _clipInFlight = false;
    if (dom.clipProgress) dom.clipProgress.style.display = "none";
    // Let the single renderer restore the button (label + disabled state) —
    // hard-coding a label here is what left it stale after every export.
    updateDownloadButton();
  }
}

function pollClipStatus(filename) {
  return new Promise(function(resolve, reject) {
    var maxPolls = 300;
    var polls = 0;
    var settled = false;

    function settle(err, value) {
      if (settled) return;
      settled = true;
      _clipPollCancel = null;
      if (_clipPollTimer) { clearTimeout(_clipPollTimer); _clipPollTimer = null; }
      if (err) reject(err); else resolve(value);
    }

    // Leaving the detail view must not leave this chain running: it used to
    // keep polling for 10 minutes and then fire a download from a hidden view.
    _clipPollCancel = function() { settle(new Error("Clip polling cancelled")); };

    function poll() {
      polls++;
      if (polls > maxPolls) { settle(new Error("Clip generation timed out")); return; }

      fetch("api/clip/status/" + encodeURIComponent(filename))
        .then(function(resp) { return resp.json(); })
        .then(function(status) {
          if (status.error) { settle(new Error(status.error)); return; }

          if (status.done) {
            // Done — resolve with the result
            if (dom.clipProgressFill) dom.clipProgressFill.style.width = "100%";
            if (dom.clipProgressText) dom.clipProgressText.textContent = "Done!";
            settle(null, { done: true, error: null, filename: filename });
            return;
          }

          // Update progress
          var pct = Math.round(status.progress * 100);
          var text = "Encoding " + (_clipFormat === "gif" ? "GIF" : "clip") + "... " + pct + "%";
          if (status.eta_seconds != null && status.eta_seconds > 0) {
            var mins = Math.floor(status.eta_seconds / 60);
            var secs = status.eta_seconds % 60;
            text += " (ETA " + mins + "m " + secs + "s)";
          }
          if (dom.clipProgressFill) dom.clipProgressFill.style.width = pct + "%";
          if (dom.clipProgressText) dom.clipProgressText.textContent = text;

          // Poll again
          if (!settled) _clipPollTimer = setTimeout(poll, 2000);
        })
        .catch(function(err) { settle(err); });
    }

    poll();
  });
}

// ── Clip Gallery ─────────────────────────────────────────────────────

async function loadClipGallery() {
  try {
    var resp = await fetch("api/clips");
    if (!resp.ok) return;
    var data = await resp.json();
    var clips = data.clips || [];

    if (clips.length === 0) {
      if (dom.clipGallery) dom.clipGallery.style.display = "none";
      return;
    }

    if (dom.clipGallery) dom.clipGallery.style.display = _clipsView ? "block" : "none";
    showClipShortcut();
    if (dom.clipCount) dom.clipCount.textContent = "(" + clips.length + ")";

    var html = "";
    for (var i = 0; i < clips.length; i++) {
      var c = clips[i];
      var sizeMB = (c.size / 1048576).toFixed(1);
      var isGif = c.filename.slice(-4).toLowerCase() === ".gif";
      // Tap-to-load placeholder. Rendering a <video preload="metadata"> (or a
      // full <img> for a GIF) per clip made opening the gallery fire one
      // request per file — 62 clips / 1.6GB — and every one of those is a
      // seek into the clips directory. Only load the media the user asks for.
      html += '<div class="clip-card">' +
        '<button type="button" class="clip-placeholder" data-clip="' + escAttr(c.filename) + '" data-gif="' + (isGif ? "1" : "0") + '">' +
          '<span class="clip-placeholder-play">▶</span>' +
          '<span class="clip-placeholder-hint">tap to load ' + sizeMB + 'MB</span>' +
        '</button>' +
        '<div class="clip-card-info">' +
          '<span class="clip-card-name" title="' + escAttr(c.filename) + '">' + escHtml(c.filename) + ' (' + sizeMB + 'MB)</span>' +
          '<div class="clip-card-actions">' +
            '<a class="btn btn-small" href="api/download/' + encodeURIComponent(c.filename) + '" download>DL</a>' +
            '<button type="button" class="btn btn-small btn-del" data-del="' + escAttr(c.filename) + '" aria-label="Delete clip">✕</button>' +
          '</div>' +
        '</div></div>';
    }
    if (dom.clipGalleryGrid) {
      dom.clipGalleryGrid.innerHTML = html;
      bindClipPlaceholders();
    }
  } catch (err) {
    // Silently fail — gallery is optional
  }
}

/**
 * Wire the tap-to-load placeholders in the clips gallery.
 *
 * Each placeholder swaps itself for the real <video>/<img> on first tap, so
 * opening the gallery costs zero media requests regardless of how many clips
 * have accumulated.
 */
function bindClipPlaceholders() {
  if (!dom.clipGalleryGrid) return;
  var nodes = dom.clipGalleryGrid.querySelectorAll(".clip-placeholder");
  for (var i = 0; i < nodes.length; i++) {
    nodes[i].addEventListener("click", function() {
      var name = this.getAttribute("data-clip");
      var isGif = this.getAttribute("data-gif") === "1";
      var src = "api/download/" + encodeURIComponent(name);
      var el = document.createElement(isGif ? "img" : "video");
      el.src = src;
      if (isGif) {
        el.className = "clip-gif";
        el.alt = "";
      } else {
        el.controls = true;
        el.preload = "metadata";
        el.addEventListener("loadedmetadata", function() { this.play().catch(function() {}); });
      }
      this.replaceWith(el);
    });
  }
  // Delete is wired here instead of an inline onclick: the filename came
  // straight from the API into a JS string literal, so a hand-placed file with
  // a quote in its name could break the markup and the handler.
  var dels = dom.clipGalleryGrid.querySelectorAll("[data-del]");
  for (var j = 0; j < dels.length; j++) {
    dels[j].addEventListener("click", function() {
      // Two steps: this button sits next to Download and the action is
      // irreversible, so a single mis-tap must not destroy an export.
      var btn = this;
      if (btn.getAttribute("data-confirm") !== "1") {
        btn.setAttribute("data-confirm", "1");
        btn.textContent = "Delete?";
        btn.classList.add("btn-del-confirm");
        setTimeout(function() {
          if (!document.body.contains(btn)) return;
          btn.removeAttribute("data-confirm");
          btn.textContent = "✕";
          btn.classList.remove("btn-del-confirm");
        }, 4000);
        return;
      }
      deleteClip(btn.getAttribute("data-del"));
    });
  }
}

async function deleteClip(filename) {
  var note = document.getElementById("clip-gallery-note") || (dom && dom.clipStatus);
  try {
    var resp = await fetch("api/clips/" + encodeURIComponent(filename), { method: "DELETE" });
    if (!resp.ok) {
      // A rejected delete used to look identical to a successful one.
      if (note) note.textContent = "Delete failed (HTTP " + resp.status + ")";
      return;
    }
  } catch (e) {
    if (note) note.textContent = "Delete failed: " + e.message;
    return;
  }
  loadClipGallery();
}

// ── Utilities ──────────────────────────────────────────────────────────

function showClipShortcut() {
  var link = document.getElementById("clip-shortcut-link");
  if (link) link.style.display = "inline-block";
}

// The Clips gallery used to sit 345,348px of grid below the top of the page,
// reachable only by an anchor that scrolled the whole library. It is a view
// now: tapping Clips hides the grid and shows the gallery at the top of main,
// and the same control turns back into "Back to films".
var _clipsView = false;

function toggleClipsView() {
  _clipsView = !_clipsView;
  var gal = document.getElementById("clip-gallery");
  var cont = document.getElementById("continue-row");
  var link = document.getElementById("clip-shortcut-link");
  if (dom.libraryGrid) dom.libraryGrid.style.display = _clipsView ? "none" : "";
  if (dom.emptyState) dom.emptyState.style.display = "none";
  if (cont) cont.hidden = _clipsView;
  if (dom.resultCount) dom.resultCount.style.display = _clipsView ? "none" : "";
  if (gal) gal.style.display = _clipsView ? "block" : "none";
  if (link) {
    link.textContent = _clipsView ? "Back to films" : "Clips";
    link.setAttribute("aria-pressed", _clipsView ? "true" : "false");
  }
  if (_clipsView) loadClipGallery();
  else renderContinue();
  var mainEl = document.getElementById("main");
  if (mainEl) mainEl.scrollTop = 0;
}

// ── Event Wiring ───────────────────────────────────────────────────────

function init() {
  // Idempotent: boot and the Plex PIN poll can both call init(), and a second
  // run rebound every document listener and leaked a second session-poll
  // interval (its handle overwrote the first, so the old timer never stopped).
  if (window.__scenesterInit) return;
  window.__scenesterInit = true;

  dom = getDom();

  // ── SPA history: keep back-swipe / back-button INSIDE the app ──
  // Scenester is a single page with JS-swapped views. Without history
  // entries, a phone's edge-swipe-back (iOS) or back button pops the ONE
  // real entry and navigates away from the site entirely. Seed two in-app
  // "home" entries, push a "detail" entry when a movie opens, and intercept
  // popstate to switch views in-app instead of leaving.
  if (window.history && history.pushState) {
    try {
      history.replaceState({ view: "home" }, "");
      history.pushState({ view: "home" }, "");
    } catch (e) { /* history API unavailable — fall back to no-op */ }
  }
  window.addEventListener("popstate", function(e) {
    // The pop we asked for has landed; the next one is a fresh action.
    _histBackPending = false;
    var st = e.state;
    if (st && st.view === "detail") {
      // Forward/restore into detail: only if we still have an item.
      if (state.currentItem) showDetailView();
      return;
    }
    var wasInDetail = !!(dom.detailView && dom.detailView.style.display !== "none");
    if (wasInDetail) {
      // Backing out of a film: swap views only. The gallery is untouched.
      goHome();
    } else if (!(st && st.view === "home")) {
      // A foreign entry (whatever page came before the app): land on a clean home.
      goHome();
    }
    // Whatever we just popped, the user stays in the app: a further back press
    // must not walk out of the site. Stepping between two of our own home
    // entries deliberately does NOT re-render anything, because that is what a
    // refresh looks like.
    try { history.pushState({ view: "home" }, ""); } catch (err) {}
  });

  // Cards are role=button tabindex=0; Enter and Space open the film, the way
  // a real button does. Delegated on the grid so 2,121 cards cost one listener.
  if (dom.libraryGrid) dom.libraryGrid.addEventListener("keydown", function(ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var card = ev.target && ev.target.closest ? ev.target.closest(".card") : null;
    if (!card) return;
    ev.preventDefault();
    selectItem(Number(card.dataset.id));
  });

  // ARIA tab pattern: the tabs are one tab stop (setEditorTab gives the chosen
  // one tabIndex 0 and the rest -1). Left/Right and Home/End move and activate,
  // which is how a keyboard user changes panel; the nudge handler below skips
  // arrows that land inside the tab row so the two never fight.
  document.addEventListener("keydown", function(ev) {
    var t = ev.target;
    if (!t || !t.classList || !t.classList.contains("editor-tab")) return;
    var tabs = [];
    var all = document.querySelectorAll(".editor-tab");
    for (var i = 0; i < all.length; i++) if (!all[i].disabled) tabs.push(all[i]);
    var idx = tabs.indexOf(t);
    if (idx < 0) return;
    var next = -1;
    if (ev.key === "ArrowRight") next = (idx + 1) % tabs.length;
    else if (ev.key === "ArrowLeft") next = (idx - 1 + tabs.length) % tabs.length;
    else if (ev.key === "Home") next = 0;
    else if (ev.key === "End") next = tabs.length - 1;
    if (next < 0) return;
    ev.preventDefault();
    tabs[next].focus();
    setEditorTab(tabs[next].dataset.tab);
  });

  // Detect mobile at init
  _isMobile = window.innerWidth <= 768;
  window.addEventListener("resize", function() {
    _isMobile = window.innerWidth <= 768;
  });

  // Home link on title
  var titleEl = qs("header h1");
  if (titleEl) {
    titleEl.style.cursor = "pointer";
    titleEl.addEventListener("click", goHome);
  }

  // Search (Titles mode filters the grid; Lines mode searches subtitles)
  if (dom.search) dom.search.addEventListener("input", function() {
    if (_searchMode === "quote") {
      runQuoteSearch(dom.search.value);
    } else {
      // hideQuoteResults first: it also hides #empty-state, so calling it after
      // renderLibrary painted the zero-result state hid the state on the spot
      // (a phone pass saw "0 films" over a blank page).
      hideQuoteResults();
      renderLibrary(dom.search.value);
    }
  });

  // Sort and the beat filter share one sheet now; the header only opens it.
  _paintSortChips();

  document.addEventListener("keydown", function(e) {
    if (e.key !== "Escape") return;
    closeLibrarySheet();
    if (typeof closeOptionsSheet === "function") closeOptionsSheet();
  });

  // Download clip is wired via onclick="mobDownload()" in HTML (mobDownload
  // calls downloadClip) — no addEventListener here or every click fires twice.

  // Frame strip drag-to-select
  initStripDrag();

  // Keyboard shortcuts
  document.addEventListener("keydown", function(e) {
    // Escape to go back
    if (e.key === "Escape" && dom.detailView && dom.detailView.style.display !== "none") {
      goBack();
      return;
    }
    // Tab row: its own handler owns arrows (ARIA tabs), and Space/Enter on a
    // focused tab must reach the button rather than the player.
    if (e.target.closest && e.target.closest(".editor-tabs")) return;
    // Only in detail view
    if (!dom.detailView || dom.detailView.style.display === "none") return;
    // Don't capture when typing in inputs
    if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
    if ((e.key === "i" || e.key === "I") && typeof mobMarkStart === "function") { e.preventDefault(); mobMarkStart(); return; }
    if ((e.key === "o" || e.key === "O") && typeof mobMarkEnd === "function") { e.preventDefault(); mobMarkEnd(); return; }
    if (e.key === " ") { if (e.target.tagName === "BUTTON") return; e.preventDefault(); var vid = dom.previewVideo; if (vid) { if (vid.paused) vid.play(); else vid.pause(); } return; }

    var start = _sliderStart;
    var step = e.shiftKey ? 10 : 1;
    var isEnd = e.altKey;

    if (e.key === "ArrowLeft") {
      e.preventDefault();
      if (isEnd) {
        var ne = Math.max(_sliderStart + 1, _sliderEnd - step);
        applySelection({ end: ne, endPinned: true, source: "marks" });
        seekVideoTo(_sliderEnd);
        if (typeof _mobSyncSnaps === "function") _mobSyncSnaps();
      } else {
        var ns = Math.max(0, start - step);
        applySelection({ start: ns, startPinned: true, source: "marks" });
        seekVideoTo(_sliderStart);
        if (typeof _mobSyncSnaps === "function") _mobSyncSnaps();
      }
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      if (isEnd) {
        var ne = Math.min(state.mediaDuration, _sliderEnd + step);
        applySelection({ end: ne, endPinned: true, source: "marks" });
        seekVideoTo(_sliderEnd);
        if (typeof _mobSyncSnaps === "function") _mobSyncSnaps();
      } else {
        var ns = Math.min(state.mediaDuration, start + step);
        applySelection({ start: ns, startPinned: true, source: "marks" });
        seekVideoTo(_sliderStart);
        if (typeof _mobSyncSnaps === "function") _mobSyncSnaps();
      }
    } else if (e.key === "Enter") {
      // Don't hijack Enter when it is activating a focused button/link — the
      // Space handler above already had this guard.
      if (e.target.tagName === "BUTTON" || e.target.tagName === "A") return;
      e.preventDefault();
      if (!_clipInFlight) downloadClip();
    }
  });

  // Load library
  restoreBeatFilter();
  // Export choices outlive the session. A phone clipping run repeats the same
  // position, size and format; re-picking them for every clip was the cost of
  // forgetting, and forgetting was the old behaviour.
  restoreExportOpts();
  updateToggleButtons();
  loadLibrary();
  startSessionPolling();
}

// ── Auth: Plex OAuth PIN flow ───────────────────────────────────────────

var _authPinId = null;
var _authPollTimer = null;
var _authPollCount = 0;
var MAX_PIN_POLLS = 150;  // 5 minutes at 2s intervals

function stopPinPolling() {
  if (_authPollTimer) {
    clearInterval(_authPollTimer);
    _authPollTimer = null;
  }
  _authPinId = null;
  _authPollCount = 0;
  _authPollInFlight = false;
}

function showLoginStep(step) {
  var steps = ["login-step-gate", "login-step-connect", "login-step-pin", "login-step-error"];
  for (var i = 0; i < steps.length; i++) {
    var el = qs("#" + steps[i]);
    if (el) el.style.display = steps[i] === step ? "" : "none";
  }
}

// Exchange the access token for a cookie. Reload rather than re-init: the app's
// boot path is one function that expects to run once, and a reload is what a
// person expects after unlocking anyway.
function submitGateToken() {
  var input = qs("#gate-token");
  var err = qs("#gate-error");
  var btn = qs("#btn-gate-unlock");
  var token = input ? input.value.trim() : "";
  if (!token) return;
  if (btn) btn.disabled = true;
  fetch("api/auth/unlock", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token: token })
  })
    .then(function(r) {
      if (!r.ok) throw new Error("rejected");
      return r.json();
    })
    .then(function() { location.reload(); })
    .catch(function() {
      if (err) {
        err.textContent = "That token was not accepted.";
        err.style.display = "";
      }
      if (btn) btn.disabled = false;
      if (input) { input.value = ""; input.focus(); }
    });
}

function initAuth() {
  var overlay = qs("#login-overlay");
  var btnConnect = qs("#btn-plex-connect");
  var btnRetry = qs("#btn-login-retry");
  var btnCancel = qs("#btn-pin-cancel");
  var btnGate = qs("#btn-gate-unlock");
  var gateInput = qs("#gate-token");

  // Check whether this client is allowed in at all, then whether Plex is
  // connected. Both answers come from the same call so a locked client never
  // fires a request that would be refused.
  fetch("api/auth/status")
    .then(function(r) { return r.json(); })
    .then(function(data) {
      if (data.locked) {
        if (overlay) overlay.classList.remove("hidden");
        showLoginStep("login-step-gate");
        if (gateInput) gateInput.focus();
        return;
      }
      if (data.authenticated) {
        // Already have a token — hide login, init app
        if (overlay) overlay.classList.add("hidden");
        init();
        return;
      }
      // Show login
      if (overlay) overlay.classList.remove("hidden");
      showLoginStep("login-step-connect");
    })
    .catch(function() {
      // Can't reach backend — show login anyway
      if (overlay) overlay.classList.remove("hidden");
      showLoginStep("login-step-connect");
    });

  // Access token
  if (btnGate) {
    btnGate.addEventListener("click", submitGateToken);
  }
  if (gateInput) {
    gateInput.addEventListener("keydown", function(e) {
      if (e.key === "Enter") submitGateToken();
    });
  }

  // Connect button
  if (btnConnect) {
    btnConnect.addEventListener("click", function() {
      startPinFlow();
    });
  }

  // Cancel button
  if (btnCancel) {
    btnCancel.addEventListener("click", function() {
      cancelPinFlow();
    });
  }

  // Retry button
  if (btnRetry) {
    btnRetry.addEventListener("click", function() {
      stopPinPolling();
      showLoginStep("login-step-connect");
    });
  }
}

function cancelPinFlow() {
  stopPinPolling();
  showLoginStep("login-step-connect");
}

function startPinFlow() {
  // Double-tap created two PINs and leaked the first interval, which
  // stopPinPolling() could never clear.
  if (_authPollTimer) return;
  showLoginStep("login-step-pin");

  fetch("api/auth/pin", { method: "POST" })
    .then(function(r) { return r.json(); })
    .then(function(data) {
      if (data.code) {
        var codeEl = qs("#login-pin-code");
        if (codeEl) codeEl.textContent = data.code;
        _authPinId = data.id;
        _authPollCount = 0;
        // Start polling
        _authPollTimer = setInterval(pollPinStatus, 2000);
      }
    })
    .catch(function(err) {
      showLoginError("Could not connect to Plex.tv. Is the server online?");
    });
}

var _authPollInFlight = false;

function pollPinStatus() {
  if (!_authPinId) return;
  // A slow plex.tv response (> the 2s interval) used to let two polls resolve
  // "done" and call init() twice.
  if (_authPollInFlight) return;
  _authPollInFlight = true;

  _authPollCount++;
  if (_authPollCount > MAX_PIN_POLLS) {
    _authPollInFlight = false;
    stopPinPolling();
    showLoginError("PIN expired. Please try again.");
    return;
  }

  fetch("api/auth/pin/" + _authPinId)
    .then(function(r) { return r.json(); })
    .then(function(data) {
      // Release the in-flight guard before branching: the terminal branches
      // return via stopPinPolling(), and a swallowed flag would kill polling
      // for good after a single slow response.
      _authPollInFlight = false;
      if (data.status === "done") {
        stopPinPolling();
        var overlay = qs("#login-overlay");
        if (overlay) overlay.classList.add("hidden");
        init();
      } else if (data.status === "error") {
        stopPinPolling();
        showLoginError(data.error || "Authentication failed. Please try again.");
      }
      // "waiting" — keep polling
    })
    .catch(function() {
      // Backend error during poll — release the guard and keep trying
      _authPollInFlight = false;
    });
}

function showLoginError(msg) {
  showLoginStep("login-step-error");
  var errEl = qs("#login-error-text");
  if (errEl) errEl.textContent = msg;
}

// ── Boot ───────────────────────────────────────────────────────────────

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initAuth);
} else {
  initAuth();
}
