/**
 * The library view: grid, title and dialogue search, sort sheet,
 * recents row and the Moments filter chips.
 */

import { S, state } from "./store.js";
import { apiJson } from "./api.js";
import { beatFilter, beatIndexed, paintBeatBadges, refreshBeatJobs } from "./beats.js";
import { dom, escHtml, fmtTime } from "./dom.js";
import { loadClipGallery } from "./export.js";
import { refreshQuotePicks } from "./lines.js";
import { selectItem } from "./editor.js";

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

export async function loadLibrary() {
  try {
    const data = await apiJson("api/library");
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
function setCount(n) {
  if (!dom.resultCount) return;
  dom.resultCount.textContent = n.toLocaleString() + (n === 1 ? " film" : " films");
}

/** One tap out of a search with no matches: empty the field and repaint. */
export function clearSearch() {
  if (dom.search) dom.search.value = "";
  hideQuoteResults();
  renderLibrary("");
  if (dom.search) dom.search.focus();
}

export function renderLibrary(filterText) {
  filterText = filterText || "";
  // This call owns the grid from here: anything a previous call is still
  // filling (see _fillGrid) sees the new token and stops.
  gridRenderToken++;
  var query = filterText.toLowerCase().trim();
  var sorted = sortItems(state.items, currentSort);
  var filtered = query
    ? sorted.filter(function(item) {
        var title = (item.title || "").toLowerCase();
        var show = (item.show_title || "").toLowerCase();
        return title.indexOf(query) !== -1 || show.indexOf(query) !== -1;
      })
    : sorted;

  setCount(filtered.length);

  // Beat filter runs after the text filter, so the count and the grid always
  // describe the same set. While _beatIndexed is still null the filter is
  // painted but NOT applied: a restored "With beats" on a cold start would
  // otherwise flash "No indexed films match" until /api/beats/jobs answers, and
  // refreshBeatJobs re-renders the moment it does.
  // Tests are positive (`=== "ready"`) on purpose: var hoisting makes an
  // unassigned _beatFilter undefined, and `undefined !== "all"` is true, which
  // would filter the first grid down to the empty set.
  if ((beatFilter === "ready" || beatFilter === "none") && beatIndexed !== null) {
    var indexed = beatIndexed || {};
    filtered = filtered.filter(function(item) {
      var has = !!indexed[item.media_id];
      return beatFilter === "ready" ? has : !has;
    });
    setCount(filtered.length);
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
    if (beatFilter === "ready" || beatFilter === "none") {
      var ready = beatFilter === "ready";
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
    renderChips();
    return;
  }

  if (dom.emptyState) dom.emptyState.style.display = "none";
  renderChips();
  fillGrid(filtered);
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
var gridRenderToken = 0;
var GRID_SLICE_MS = 6;    // budget per slice before yielding a frame
var GRID_SLICE_MAX = 48;  // hard cap per slice: the layout that appending
                           // triggers is charged to the same task, so a small
                           // cap keeps a slice near one frame on a slow phone

function fillGrid(items) {
  var grid = dom.libraryGrid;
  if (!grid) return;
  var token = gridRenderToken;
  grid.innerHTML = "";
  var next = 0;
  function slice() {
    if (token !== gridRenderToken) return;
    var t0 = performance.now();
    var html = "";
    var n = 0;
    // At least one card per slice, so a slow device still makes progress.
    while (next < items.length && n < GRID_SLICE_MAX &&
           (n === 0 || performance.now() - t0 < GRID_SLICE_MS)) {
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

export var searchMode = "title";
var quoteTimer = null;
var lastQuoteQuery = "";
// Current text in the library search box. One accessor so a re-render can
// never disagree with what the input says.
export function getSearchText() {
  return dom.search ? dom.search.value : "";
}

export function setSearchMode(mode) {
  if (mode !== "quote") mode = "title";
  searchMode = mode;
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

export function toggleSearchMode() {
  setSearchMode(searchMode === "quote" ? "title" : "quote");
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

export function openLibrarySheet() {
  var sheet = document.getElementById("lib-sheet");
  if (!sheet) return;
  paintSortChips();
  sheet.hidden = false;
  document.body.classList.add("sheet-open");
}

export function closeLibrarySheet(ev) {
  var sheet = document.getElementById("lib-sheet");
  if (!sheet) return;
  // A tap on the scrim closes it; a tap inside the panel must not.
  if (ev && ev.target !== sheet) return;
  sheet.hidden = true;
  document.body.classList.remove("sheet-open");
}

export function setSort(key) {
  currentSort = key;
  paintSortChips();
  renderLibrary(getSearchText());
}

export function paintSortChips() {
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
function renderChips() {
  var row = document.getElementById("chip-row");
  if (!row) return;
  var chips = [];
  if (currentSort !== "title") {
    chips.push({
      label: SORT_LABELS[currentSort] || currentSort,
      action: "setSort('title')",
    });
  }
  if (beatFilter === "ready" || beatFilter === "none") {
    chips.push({
      label: beatFilter === "ready" ? "Scanned" : "Not scanned",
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

var RECENT_KEY = "scenester.recent";

function readRecent() {
  try {
    var raw = window.localStorage.getItem(RECENT_KEY);
    var arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr : [];
  } catch (e) {
    return [];
  }
}

// Three is the row's width, not a preference: a fourth would scroll.
export function recordOpened(mediaId) {
  var list = readRecent().filter(function (x) { return x !== mediaId; });
  list.unshift(mediaId);
  list = list.slice(0, 3);
  try { window.localStorage.setItem(RECENT_KEY, JSON.stringify(list)); } catch (e) {}
  renderContinue();
}

export function renderContinue() {
  var row = document.getElementById("continue-row");
  var list = document.getElementById("continue-list");
  if (!row || !list) return;
  var byId = {};
  (state.items || []).forEach(function (it) { byId[it.media_id] = it; });
  var items = readRecent().map(function (id) { return byId[id]; }).filter(Boolean);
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

export function hideQuoteResults() {
  var box = document.getElementById("quote-results");
  if (box) box.style.display = "none";
  if (dom.libraryGrid) dom.libraryGrid.style.display = "";
  if (dom.emptyState) dom.emptyState.style.display = "none";
}

export function runQuoteSearch(q) {
  lastQuoteQuery = (q || "").trim();
  clearTimeout(quoteTimer);
  quoteTimer = setTimeout(function() { fetchQuoteResults(lastQuoteQuery); }, 250);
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
      if (lastQuoteQuery !== query) return;   // stale response
      renderQuoteResults(box, data.matches || [], query, !!data.truncated);
    })
    .catch(function() {
      if (lastQuoteQuery !== query) return;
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

export function openQuoteMatch(el) {
  var mid = parseInt(el.getAttribute("data-mid"), 10);
  var start = parseFloat(el.getAttribute("data-start"));
  var end = parseFloat(el.getAttribute("data-end"));
  if (!mid || isNaN(start) || isNaN(end)) return;
  // Hand the exact line to the detail view; loadCaptionLines applies it
  // once that movie's lines are fetched.
  S.pendingQuote = { media_id: mid, start: start, end: end };
  selectItem(mid);
}
