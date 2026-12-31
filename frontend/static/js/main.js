/**
 * Entry module: boots the app and exposes the handlers index.html calls inline.
 *
 * Three jobs and nothing else: import every module so the app graph is loaded,
 * expose the inline-handler names on \`window\` (the only globals in the app),
 * and start the auth check that leads into \`init()\`.
 */

import { initAuth } from "./auth.js";
import { buildBeats, restoreBeatFilter, setBeatFilter } from "./beats.js";
import { dom, getDom, qs, setDom } from "./dom.js";
import { goBack, goHome, selectItem, setEditorTab, showDetailView } from "./editor.js";
import { clipInFlight, closeOptionsSheet, cycleFormat, downloadClip, openOptionsSheet, restoreExportOpts, setCaptionColour, setCaptionHighlight, setCaptionMotion, setCaptionPosition, setCaptionSize, setCaptionStyle, setCaptionWords, toggleCaptions, toggleClipsView, toggleVertical, updateToggleButtons } from "./export.js";
import { clearSearch, closeLibrarySheet, closeTvShow, hideQuoteResults, loadLibrary, openLibrarySheet, openQuoteMatch, openTvShow, paintSortChips, popTvShow, renderLibrary, runQuoteSearch, searchMode, setLibraryMode, setSort, toggleSearchMode } from "./library.js";
import { addSelectionToCut, clearBasket, mobFilterLines, openBasketAsCut, pickQuoteLine } from "./lines.js";
import { mobDownload, mobJumpToSnap, mobLoop, mobMarkEnd, mobMarkStart, mobNudgeEnd, mobNudgeStart, mobPreset, mobSkip, mobSyncSnaps, mobUnsetEnd, mobUnsetStart, restoreEdgePreviews, setShowEdgePreviews, toggleFineTune } from "./mobile.js";
import { seekVideoTo } from "./player.js";
import { copyFilmLine, copySummary, initStripDrag, toggleFilmStrip } from "./ribbon.js";
import { dismissNowPlaying, startSessionPolling } from "./sessions.js";
import { S, applySelection, sliderEnd, sliderStart, state } from "./store.js";
import { addRangeToCut, clearCut, previewCut, removeCutRange } from "./tray.js";

export function init() {
  // Idempotent: boot and the Plex PIN poll can both call init(), and a second
  // run rebound every document listener and leaked a second session-poll
  // interval (its handle overwrote the first, so the old timer never stopped).
  if (window.__scenesterInit) return;
  window.__scenesterInit = true;

  setDom(getDom());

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
    S.histBackPending = false;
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
    } else if (st && st.view === "tv-show") {
      // Restored forward into a show, or landed on its entry from a child.
      if (state.libraryMode === "tv") openTvShow(st.showId, true);
    } else if (state.libraryMode === "tv" && state.tvShowId != null) {
      // Backing out of a show's episodes: the shows grid.
      popTvShow();
    } else if (state.libraryMode === "tv") {
      // Backing out of the TV library: Movies, the default mode.
      setLibraryMode("movie");
    } else if (!(st && st.view === "home")) {
      // A foreign entry (whatever page came before the app): land on a clean home.
      goHome();
    }
    // A show's own entry is a place, not a pause: the user stays on it.
    if (st && st.view === "tv-show" && state.libraryMode === "tv" &&
        state.tvShowId === st.showId) {
      return;
    }
    // Whatever we just popped, the user stays in the app: a further back press
    // must not walk out of the site. Stepping between two of our own home
    // entries deliberately does NOT re-render anything, because that is what a
    // refresh looks like.
    try { history.pushState({ view: "home" }, ""); } catch (err) {}
  });

  // Cards are role=button tabindex=0; Enter and Space open the film, the way
  // a real button does. Delegated on the grid so a large card grid costs one listener.
  // A show card (.card[data-show]) opens its show view instead of an item.
  if (dom.libraryGrid) dom.libraryGrid.addEventListener("keydown", function(ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var card = ev.target && ev.target.closest ? ev.target.closest(".card") : null;
    if (!card) return;
    ev.preventDefault();
    if (card.dataset.show) { openTvShow(Number(card.dataset.show)); return; }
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
  S.isMobile = window.innerWidth <= 768;
  window.addEventListener("resize", function() {
    S.isMobile = window.innerWidth <= 768;
  });

  // Home link on title
  var titleEl = qs("header h1");
  if (titleEl) {
    titleEl.style.cursor = "pointer";
    titleEl.addEventListener("click", goHome);
  }

  // Search (Titles mode filters the grid; Lines mode searches subtitles)
  if (dom.search) dom.search.addEventListener("input", function() {
    if (searchMode === "quote") {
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
  paintSortChips();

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

    var start = sliderStart;
    var step = e.shiftKey ? 10 : 1;
    var isEnd = e.altKey;

    if (e.key === "ArrowLeft") {
      e.preventDefault();
      if (isEnd) {
        var ne = Math.max(sliderStart + 1, sliderEnd - step);
        applySelection({ end: ne, endPinned: true, source: "marks" });
        seekVideoTo(sliderEnd);
        if (typeof mobSyncSnaps === "function") mobSyncSnaps();
      } else {
        var ns = Math.max(0, start - step);
        applySelection({ start: ns, startPinned: true, source: "marks" });
        seekVideoTo(sliderStart);
        if (typeof mobSyncSnaps === "function") mobSyncSnaps();
      }
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      if (isEnd) {
        var ne = Math.min(state.mediaDuration, sliderEnd + step);
        applySelection({ end: ne, endPinned: true, source: "marks" });
        seekVideoTo(sliderEnd);
        if (typeof mobSyncSnaps === "function") mobSyncSnaps();
      } else {
        var ns = Math.min(state.mediaDuration, start + step);
        applySelection({ start: ns, startPinned: true, source: "marks" });
        seekVideoTo(sliderStart);
        if (typeof mobSyncSnaps === "function") mobSyncSnaps();
      }
    } else if (e.key === "Enter") {
      // Don't hijack Enter when it is activating a focused button/link — the
      // Space handler above already had this guard.
      if (e.target.tagName === "BUTTON" || e.target.tagName === "A") return;
      e.preventDefault();
      if (!clipInFlight) downloadClip();
    }
  });

  // Load library
  restoreBeatFilter();
  // Export choices outlive the session. A phone clipping run repeats the same
  // position, size and format; re-picking them for every clip was the cost of
  // forgetting, and forgetting was the old behaviour.
  restoreExportOpts();
  restoreEdgePreviews();
  updateToggleButtons();
  loadLibrary();
  startSessionPolling();
}

// ── The page's inline-handler surface ───────────────────────────────────────
// index.html calls these by name from inline on* handlers, and an inline handler
// resolves on the global object; ES modules keep everything else module-scoped.
// This Object.assign is the entire global surface of the app, in one place.
Object.assign(window, {
  addRangeToCut,
  addSelectionToCut,
  buildBeats,
  clearBasket,
  clearCut,
  clearSearch,
  closeLibrarySheet,
  closeOptionsSheet,
  closeTvShow,
  copyFilmLine,
  copySummary,
  cycleFormat,
  dismissNowPlaying,
  goHome,
  mobDownload,
  mobFilterLines,
  mobJumpToSnap,
  mobLoop,
  mobMarkEnd,
  mobMarkStart,
  mobNudgeEnd,
  mobNudgeStart,
  mobPreset,
  mobSkip,
  mobUnsetEnd,
  mobUnsetStart,
  openBasketAsCut,
  openLibrarySheet,
  openOptionsSheet,
  openQuoteMatch,
  openTvShow,
  pickQuoteLine,
  previewCut,
  removeCutRange,
  selectItem,
  setBeatFilter,
  setCaptionColour,
  setCaptionHighlight,
  setCaptionMotion,
  setCaptionPosition,
  setCaptionSize,
  setCaptionStyle,
  setCaptionWords,
  setEditorTab,
  setLibraryMode,
  setShowEdgePreviews,
  setSort,
  toggleCaptions,
  toggleClipsView,
  toggleFilmStrip,
  toggleFineTune,
  toggleSearchMode,
  toggleVertical,
});

// ── Boot ────────────────────────────────────────────────────────────────────

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initAuth);
} else {
  initAuth();
}
