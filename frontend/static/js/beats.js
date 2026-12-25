/**
 * The Moments panel: read or build the cached beat index, render the
 * beat cards with metered cover thumbnails, and send a beat to the cut.
 */

import { dom, fmtTime } from "./dom.js";
import { setPanelAvailable } from "./editor.js";
import { getSearchText, renderLibrary } from "./library.js";
import { commitLinesToCut, toggleRangeInCut } from "./lines.js";
import { mobEls, mobSyncSnaps } from "./mobile.js";
import { seekVideoTo } from "./player.js";
import { paintOverviewTicks } from "./ribbon.js";
import { S, applySelection, sel, state } from "./store.js";
import { cutOrderFor } from "./tray.js";

var beatPreset = "default";
var beatsTimer = null;

export function loadBeats(mediaId) {
  S.beats = [];
  S.beatsMediaId = mediaId;
  stopBeatPolling();
  var list = document.getElementById("mob-beats-list");
  if (list) list.innerHTML = "";
  beatState("");
  beatShowBuild(false);
  fetchBeats(mediaId);
}

export function stopBeatPolling() {
  if (beatsTimer) {
    clearTimeout(beatsTimer);
    beatsTimer = null;
  }
}

// ── Beat state on the library grid ─────────────────────────────────────
// The scan runs on the server, so the grid can say which films are indexed and
// which are still scanning while you browse. Without it, starting a scan and
// navigating away meant remembering which film you started.

export var beatIndexed = null;   // {media_id: true}; null until the first fetch lands
var beatActive = {};      // {media_id: {progress, queued}}
var beatJobsTimer = null;
// "all" | "ready" | "none". A library of 2,106 films is mostly unindexed, so
// finding the ones you can edit by beat is the practical question, and finding
// the ones you cannot is how you pick what to scan next.
export var beatFilter = "all";
var beatIndexedCount = -1;

export function refreshBeatJobs() {
  fetch("api/beats/jobs")
    .then(function(r) { return r.ok ? r.json() : null; })
    .then(function(d) {
      if (!d) return;
      beatIndexed = {};
      (d.indexed || []).forEach(function(id) { beatIndexed[id] = true; });
      beatActive = {};
      var jobs = d.jobs || [];
      for (var i = 0; i < jobs.length; i++) beatActive[jobs[i].media_id] = jobs[i];
      paintBeatBadges();
      // A scan finishing changes which films belong in a filtered grid, so the
      // grid has to be rebuilt. Only when membership actually changed: the poll
      // runs every 5s during a scan and re-rendering 2,000 cards on each tick
      // would be absurd.
      var count = (d.indexed || []).length;
      if (count !== beatIndexedCount) {
        beatIndexedCount = count;
        if (beatFilter === "ready" || beatFilter === "none") renderLibrary(getSearchText());
      }
      // Poll only while a scan is in flight: a grid of 2,000 cards must not
      // poll for nothing, and a finished scan changes one badge once.
      stopBeatJobsPolling();
      if (jobs.length) beatJobsTimer = setTimeout(refreshBeatJobs, 5000);
    })
    .catch(function() {});
}

function stopBeatJobsPolling() {
  if (beatJobsTimer) {
    clearTimeout(beatJobsTimer);
    beatJobsTimer = null;
  }
}

export function paintBeatBadges() {
  if (beatIndexed === null) return;
  var cards = document.querySelectorAll(".card[data-id]");
  for (var i = 0; i < cards.length; i++) {
    var card = cards[i];
    var mid = parseInt(card.getAttribute("data-id"), 10);
    var job = beatActive[mid];
    var badge = card.querySelector(".card-beats");
    if (!job && !beatIndexed[mid]) {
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
  if (mediaId == null) mediaId = S.beatsMediaId;
  if (mediaId == null) return;
  var panel = document.getElementById("mob-beats");
  fetch("api/beats/" + mediaId + "?preset=" + encodeURIComponent(beatPreset))
    .then(function(r) { return r.ok ? r.json() : null; })
    .then(function(data) {
      // Ignore a slow answer for a film the user has already left.
      if (S.beatsMediaId !== mediaId) return;
      if (!data) {
        setPanelAvailable(panel, true);
        beatState("Could not open this film's moments. Reopen the film to try again.",
                   "Could not open this film's moments.");
        beatShowBuild(true);
        return;
      }
      setPanelAvailable(panel, true);
      if (data.status === "ready") {
        S.beats = data.beats || [];
        beatShowBuild(false);
        renderBeats(data);
        return;
      }
      S.beats = [];
      var list = document.getElementById("mob-beats-list");
      if (list) list.innerHTML = "";
      if (data.status === "building") {
        var pct = typeof data.progress === "number" ? data.progress : 0;
        // Scans are serialised server-side: one film at a time. A queued film
        // sits at 0% until the running one finishes, so say so - "0%" alone
        // reads as a stall. The poll keeps running either way.
        beatState(data.queued
          ? "Waiting behind another scan. It will start on its own, so you can leave this page."
          : "Indexing the film: " + pct + "%. About a minute per ten.");
        beatShowBuild(false);
        stopBeatPolling();
        beatsTimer = setTimeout(function() { fetchBeats(mediaId); }, 3000);
      } else {
        beatState("Not scanned yet. Scan this film under ⋯ in the footer and its scene changes become places you can tap.",
                   "This film hasn't been scanned yet.");
        var buildBtn = document.getElementById("mob-beats-build");
        if (buildBtn) {
          // mediaDuration is set only once the video metadata arrives; the
          // library item's Plex duration is there from the first frame, so the
          // estimate is never missing just because the panel opened early.
          var durS = state.mediaDuration ||
            ((state.currentItem && state.currentItem.duration)
              ? state.currentItem.duration / 1000 : 0);
          var estMin = beatBuildMinutes(durS);
          buildBtn.textContent = estMin
            ? "Scan for moments (about " + estMin + " min)"
            : "Scan for moments";
        }
        beatShowBuild(true);
      }
    })
    .catch(function() {
      // A failed read is not "this film has no beats". Hiding the tab left a
      // film with no panel at all and no way back: keep the tab, say what
      // happened, and let the next open retry.
      setPanelAvailable(panel, true);
      beatState("Could not open this film's moments. Reopen the film to try again.",
                 "Could not open this film's moments.");
      beatShowBuild(true);
    });
}

export function buildBeats() {
  var mediaId = S.beatsMediaId;
  if (mediaId == null) return;
  beatState("Starting…");
  beatShowBuild(false);
  fetch("api/beats/" + mediaId, { method: "POST" })
    .then(function(r) { return r.json().catch(function() { return {}; }); })
    .then(function(data) {
      if (data && data.status === "ready") {
        fetchBeats(mediaId);
        return;
      }
      if (data && data.status === "building") {
        beatState("Indexing the film: starting…");
        stopBeatPolling();
        beatsTimer = setTimeout(function() { fetchBeats(mediaId); }, 1500);
        // The grid keeps a scan badge while this runs, so leaving the editor
        // still shows which film is working.
        refreshBeatJobs();
        return;
      }
      beatState("Could not start the index. " + ((data && data.detail) || ""));
      beatShowBuild(true);
    })
    .catch(function() {
      beatState("Could not start the index.");
      beatShowBuild(true);
    });
}

/* A scan runs about 3.3x realtime on this host (the P2.6 audit's measured rate),
   so the build button can say roughly how long a film will take. It used to
   promise nothing: "Build beat index" on a feature film is a half-hour job, and
   the phone pass read the button as something that would finish soon. Rounded
   to five minutes so it reads as an estimate, never a promise. */
function beatBuildMinutes(durationSec) {
  if (!(durationSec > 0)) return 0;
  return Math.max(5, Math.round((durationSec / 3.3) / 60 / 5) * 5);
}

/* The name a camera roll shows, which is not the name the server stores. The
   clip filename is the cache key (naming.py) and has to stay a serial
   number; the browser is free to save it under a readable one. */
function beatState(text, sheetText) {
  // Two readers, and the sentence is not the same for both: the Beats tab
  // points at the rows ("tap one"), the ⋯ sheet is where the build button
  // lives. `sheetText` defaults to `text` when the sentence works in both.
  var a = document.getElementById("mob-beats-state");
  if (a) a.textContent = text || "";
  var b = document.getElementById("mob-beats-state-set");
  if (b) b.textContent = (sheetText == null ? text : sheetText) || "";
}

function beatShowBuild(show) {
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
var thumbQueue = [];
var thumbActive = 0;
var THUMB_MAX = 4;  // the server extracts 2 at a time, so this is queue depth
var thumbScrollBound = false;

/** Still worth a seek? A scrolled-past row keeps its data-src and leaves the
 *  queue, so a flick through the list does not sit behind pictures nobody is
 *  waiting for. */
function thumbWanted(im) {
  var list = document.getElementById("mob-beats-list");
  if (!list || !im.isConnected) return true;
  var box = list.getBoundingClientRect();
  var r = im.getBoundingClientRect();
  return !(r.bottom < box.top - 260 || r.top > box.bottom + 260);
}

function thumbPump() {
  while (thumbActive < THUMB_MAX && thumbQueue.length) {
    var im = thumbQueue.shift();
    if (!im || !im.dataset || !im.dataset.src) continue;
    if (!thumbWanted(im)) { im.dataset.queued = ""; continue; }
    var src = im.dataset.src;
    im.removeAttribute("data-src");
    im.dataset.queued = "";
    thumbActive++;
    im.onload = im.onerror = function() {
      thumbActive--;
      this.onload = this.onerror = null;
      thumbPump();
    };
    im.src = src;
  }
}

/** Queue every row thumbnail within one screen of the list's own viewport. */
function loadBeatThumbs() {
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
    thumbQueue.push(img);
  }
  thumbPump();
}

function watchBeatThumbs() {
  loadBeatThumbs();
  if (thumbScrollBound) return;
  var list = document.getElementById("mob-beats-list");
  if (!list) return;
  var ticking = false;
  list.addEventListener("scroll", function() {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(function() { ticking = false; loadBeatThumbs(); });
  }, { passive: true });
  thumbScrollBound = true;
}

/** Beat length with its unit, never a bare m:ss. Beside a timecode, "2:28" is
 *  ambiguous about whether it is the end or the length; "2m 28s" is not. */
function beatDur(seconds) {
  var n = Math.round(seconds);
  if (n < 60) return n + "s";
  return Math.floor(n / 60) + "m " + (n % 60) + "s";
}

function renderBeats(data) {
  var list = document.getElementById("mob-beats-list");
  if (!list) return;
  var n = S.beats.length;
  beatState(n
      ? n + " moments · about " + Math.round(data.median || 0) + "s apart · tap one to jump there"
      : "No moments found in this film.",
    n
      ? n + " moments found · about " + Math.round(data.median || 0) + "s apart"
      : "No moments found in this film.");
  list.innerHTML = "";
  thumbQueue.length = 0;  // stale nodes, nothing to load
  for (var i = 0; i < S.beats.length; i++) {
    (function(idx) {
      var b = S.beats[idx];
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
      img.dataset.src = "api/frame/" + S.beatsMediaId + "?t=" + (b.thumb || b.start);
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
      dur.textContent = beatDur(b.end - b.start);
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
        var b = S.beats[idx];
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
  watchBeatThumbs();
}

/** Tap: seek to the beat and mark both edges, so "+ Add current range" and the
 *  preview both work on it. Zero precision: no playhead, no drag. */
function tapBeat(idx) {
  var b = S.beats[idx];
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
  if (typeof mobSyncSnaps === "function") mobSyncSnaps();
  // Same sentence in the two places a reader might be looking: the panel you
  // just tapped in, and the status line under the player.
  var msg = "Moment " + fmtTime(Math.floor(b.start)) + " → " + fmtTime(Math.ceil(b.end)) +
            " · " + (b.end - b.start).toFixed(1) + "s · IN and OUT set";
  if (typeof beatState === "function") beatState(msg);
  if (typeof mobEls !== "undefined" && mobEls.status) mobEls.status.textContent = msg;
}

/** Append the whole beat to the cut tray, merging into anything it touches. */
function addBeatToCut(idx) {
  var b = S.beats[idx];
  if (!b) return;
  commitLinesToCut(b.start, b.end);
}

export function setActiveBeat(idx) {
  var list = document.getElementById("mob-beats-list");
  if (!list) return;
  var buttons = list.querySelectorAll(".mob-beat-btn");
  for (var i = 0; i < buttons.length; i++) {
    buttons[i].classList.toggle("active", parseInt(buttons[i].dataset.idx, 10) === idx);
  }
}

/** Tick the beat rows the cut already covers. */
export function markBeatsInCut() {
  var rows = document.querySelectorAll(".mob-beat-row");
  if (!rows.length) return;
  for (var i = 0; i < rows.length; i++) {
    var idx = parseInt(rows[i].dataset.idx, 10);
    var b = S.beats[idx];
    if (!b) continue;
    var on = false;
    for (var j = 0; j < S.cutRanges.length; j++) {
      var r = S.cutRanges[j];
      if (b.start < r.end - 0.01 && b.end > r.start + 0.01) { on = true; break; }
    }
    rows[i].classList.toggle("in-cut", on);
    var add = rows[i].querySelector(".mob-beat-add");
    // The tray position, not a tick: "which range is this?" is the question a
    // second tap actually asks, and the tray answers it by position. The number
    // is also the button's label, because tapping it removes that range.
    if (add) {
      var order = on ? cutOrderFor(b.start, b.end) : 0;
      add.textContent = on ? order + "✕" : "+";
      add.setAttribute("aria-pressed", on ? "true" : "false");
      add.setAttribute("aria-label", on
        ? "Remove part " + order + " from the clip"
        : "Add this moment to the clip");
    }
  }
}

// Filter the grid by whether a film has a beat index. The set comes from
// /api/beats/jobs, which already carries every indexed id in one response, so
// this costs no extra request.
var BEAT_FILTER_KEY = "scenester.beatFilter";

function readStoredBeatFilter() {
  try {
    var v = window.localStorage.getItem(BEAT_FILTER_KEY);
    return (v === "ready" || v === "none") ? v : "all";
  } catch (e) {
    return "all";        // private mode or storage off: no memory, no failure
  }
}

function storeBeatFilter(mode) {
  try { window.localStorage.setItem(BEAT_FILTER_KEY, mode); } catch (e) {}
}

// Paint the three buttons from _beatFilter, without touching the grid. Split
// out because a refresh restores the filter before any cards exist.
function paintBeatFilterButtons() {
  var btns = document.querySelectorAll("#beat-filter .seg-btn");
  for (var i = 0; i < btns.length; i++) {
    var on = btns[i].dataset.beat === beatFilter;
    btns[i].classList.toggle("active", on);
    btns[i].setAttribute("aria-pressed", on ? "true" : "false");
  }
}

// Called once, before the first loadLibrary: a refresh should not drop you back
// on all 2,106 films when you were looking at the fifteen you can edit by beat.
export function restoreBeatFilter() {
  beatFilter = readStoredBeatFilter();
  paintBeatFilterButtons();
}

export function setBeatFilter(mode) {
  if (mode !== "ready" && mode !== "none") mode = "all";
  beatFilter = mode;
  storeBeatFilter(mode);
  paintBeatFilterButtons();
  renderLibrary(getSearchText());
}

