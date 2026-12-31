/**
 * Navigation and editor scaffolding: open a film, swap views inside the
 * app's own history stack, the tab row and the pinned-head height.
 */

import { S, applySelection, state } from "./store.js";
import { apiJson } from "./api.js";
import { buildFrameStrip, filmStripEnabled } from "./ribbon.js";
import { cancelClipPolling, updateSocialToggles } from "./export.js";
import { destroyMobileDetail, initMobileDetail } from "./mobile.js";
import { dom } from "./dom.js";
import { hideQuoteResults, popTvShow, recordOpened, renderLibrary, setSearchMode } from "./library.js";
import { loadVideoPreview, renderAudioUi } from "./player.js";
import { refreshBeatJobs, stopBeatPolling } from "./beats.js";

// Bumped by goHome()/goBack() so in-flight selectItem() fetches can detect
// that the user navigated away (SPA history integration, v=35).
var navCounter = 0;

var galleryScroll = 0;
// The id of the card the open film was clicked from, so focus can go back to
// that card on Escape (state.currentItem.media_id can differ from the card id
// when the library listed the film under another id).
var openedFromId = null;

// One in-app history.back(), never two. A phone tap that lands twice while the
// popstate is still in flight used to pop twice: the second pop threw away the
// entry the first had just restored, so "home" re-rendered the grid on a page
// that was never left, which reads as a refresh.
export function inAppBack(ms) {
  if (S.histBackPending) return true;
  S.histBackPending = true;
  try {
    history.back();
    setTimeout(function () { S.histBackPending = false; }, ms || 800);
    return true;
  } catch (e) {
    S.histBackPending = false;
    return false;
  }
}

// After a keyboard Escape from the detail view, focus returns to the card the
// film was opened from, not to the top of the document. The history path
// (popstate → goHome) never reaches the tail of goBack, so both go through here.
function focusOpenedCard() {
  var id = openedFromId;
  if (id == null || !dom.libraryGrid) return;
  var card = dom.libraryGrid.querySelector('.card[data-id="' + id + '"]');
  if (card) { try { card.focus({ preventScroll: true }); } catch (e) {} }
}

export function goHome() {
  navCounter++;
  var inDetail = !!(dom.detailView && dom.detailView.style.display !== "none");

  // On a pushed detail entry, route through history so the browser
  // back-stack stays consistent (popstate handler does the view switch).
  if (inDetail && window.history && history.state && history.state.view === "detail") {
    if (inAppBack()) return;
  }

  if (inDetail) {
    /* Leaving a film for the gallery. The grid underneath is still the grid the
       user left, at the offset they left it in, and its search and filter are
       still theirs: this path only swaps views. Rebuilding the grid, clearing
       the search and forcing the scroll back to the top is what made "home"
       look like a page reload, and it lost the place in a large poster library
       every time. */
    if (dom.detailView) dom.detailView.style.display = "none";
    if (dom.libraryView) dom.libraryView.style.display = "block";
    // Back where they were, not at the top of the grid.
    var mainBack = document.getElementById("main");
    if (mainBack) mainBack.scrollTop = galleryScroll;
    if (dom.framePreview) dom.framePreview.style.display = "none";
    state.currentItem = null;
    document.body.classList.remove("editing");
    cancelClipPolling();
    refreshBeatJobs();
    if (dom.previewVideo) {
      dom.previewVideo.pause();
      dom.previewVideo.src = "";
    }
    S.videoReady = false;
    S.videoFailed = false;
    if (dom.previewError) dom.previewError.style.display = "none";
    if (dom.previewLoading) dom.previewLoading.style.display = "none";
    focusOpenedCard();
    if (typeof destroyMobileDetail === "function") destroyMobileDetail();
    return;
  }

  // Already at home: the wordmark's remaining job is to reset, so this path
  // keeps the old behaviour of clearing the search and the filter.
  if (dom.detailView) dom.detailView.style.display = "none";
  if (dom.libraryView) dom.libraryView.style.display = "block";
  var mainEl = document.getElementById("main");
  if (mainEl) mainEl.scrollTop = 0;
  // The wordmark is the root of the current mode: in TV mode an open show
  // closes back to all shows, and its pushed entry is replaced so Back stays
  // on this level instead of reopening the show.
  if (window.history && history.state && history.state.view === "tv-show") {
    try { history.replaceState({ view: "home" }, ""); } catch (e) {}
  }
  popTvShow();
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
  S.videoReady = false;
  S.videoFailed = false;
  if (dom.previewError) dom.previewError.style.display = "none";
  if (dom.previewLoading) dom.previewLoading.style.display = "none";
  renderLibrary();
  if (typeof hideQuoteResults === "function") hideQuoteResults();
  if (typeof setSearchMode === "function") setSearchMode("title");
  if (typeof destroyMobileDetail === 'function') destroyMobileDetail();
}

// ── Detail View ────────────────────────────────────────────────────────

export async function selectItem(mediaId) {
  var navAtStart = navCounter;
  try {
    var item = await apiJson("api/library/" + mediaId);
    // User may have swiped back / hit Home while the fetch was in flight —
    // don't yank them back into the detail view.
    if (navCounter !== navAtStart) return;
    state.currentItem = item;
    openedFromId = mediaId;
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

export function showDetailView() {
  var item = state.currentItem;

  // Clear the previous film's dialogue before its own metadata arrives. Until
  // then the Lines panel used to stay populated and live, so tapping a line
  // marked a range from the film you had already left.
  S.captionLines = [];
  S.filteredIdx = [];
  var _staleLines = document.getElementById("mob-lines");
  setPanelAvailable(_staleLines, false);
  // Same for the beat panel and its poll: a stale beat list is worse than an
  // empty one, because tapping it would mark a range on the wrong film.
  S.beats = [];
  S.beatsMediaId = null;
  stopBeatPolling();
  var _staleBeats = document.getElementById("mob-beats");
  setPanelAvailable(_staleBeats, false);
  var _staleBeatList = document.getElementById("mob-beats-list");
  if (_staleBeatList) _staleBeatList.innerHTML = "";
  // Both content tabs are unavailable for a moment while the new film's beats
  // and lines load, so hiding the stale ones above could leave no panel
  // showing. Every film opens on Beats; setPanelAvailable re-applies it when
  // the beats land.
  editorTab = "beats";
  if (!item) return;

  // Remember where the gallery was. Swapping views clamps #main's scrollTop to
  // the shorter detail view, so without this the way back always lands at the
  // top of a large poster grid: indistinguishable from a page reload.
  var _mainForScroll = document.getElementById("main");
  if (_mainForScroll) galleryScroll = _mainForScroll.scrollTop;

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

  // The synopsis lives here rather than on the library card: two clamped lines
  // on a poster grid was neither readable nor the text you paste into a post.
  // It is its own element with its own copy button, and hidden outright when
  // Plex has no summary for the film.
  var synopsis = (item.summary || "").trim();
  if (dom.detailSummaryText) dom.detailSummaryText.textContent = synopsis;
  if (dom.detailSummary) dom.detailSummary.hidden = !synopsis;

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
  if (filmStripEnabled) buildFrameStrip(mediaId, durationS);

  // Handle jump-to-clip offset from the session banner. The offset is
  // transient intent, NOT selection state: the clip range stays FREE (both
  // edges unset — initMobileDetail below resets them), we only seek the
  // playhead to the paused position. A direct seek here would no-op (video
  // metadata isn't loaded yet), so stash the offset in _pendingSeek for
  // loadVideoPreview's onloadedmetadata to consume.
  applySelection({ start: 0, end: 0, startPinned: false, endPinned: false,
                   preset: 0, source: "none", allowEmpty: true });
  if (window._jumpOffset != null) {
    S.pendingSeek = window._jumpOffset;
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

export function goBack() {
  navCounter++;
  // On a pushed detail entry, route through history so the browser
  // back-stack stays consistent (popstate handler does the view switch).
  if (window.history && history.state && history.state.view === "detail") {
    if (inAppBack()) return;
  }
  if (dom.detailView) dom.detailView.style.display = "none";
  if (dom.libraryView) dom.libraryView.style.display = "block";
  var mainEl = document.getElementById("main");
  if (mainEl) mainEl.scrollTop = galleryScroll;
  if (dom.framePreview) dom.framePreview.style.display = "none";
  state.currentItem = null;
  document.body.classList.remove("editing");
  cancelClipPolling();
  // Clean up video preview
  if (dom.previewVideo) {
    dom.previewVideo.pause();
    dom.previewVideo.src = "";
  }
  S.videoReady = false;
  S.videoFailed = false;
  if (dom.previewError) dom.previewError.style.display = "none";
  if (dom.previewLoading) dom.previewLoading.style.display = "none";
  renderLibrary(dom.search ? dom.search.value : "");
  focusOpenedCard();
  if (typeof destroyMobileDetail === 'function') destroyMobileDetail();
}

// ── Now Playing Banner ─────────────────────────────────────────────────

// ── Editor tabs ────────────────────────────────────────────────────────
// A tab switch moves visibility and nothing else. Both panels are rendered in
// the item-load path, so switching tabs can never re-render a row; the follow
// tick runs at 4 Hz and a per-switch render would hand it fresh nodes to fight.
var editorTab = "beats";

export function setEditorTab(tab) {
  var panels = document.querySelectorAll(".tab-panel");
  var available = false;
  var i;
  for (i = 0; i < panels.length; i++) {
    if (panels[i].dataset.tab === tab && !panels[i].classList.contains("tab-off")) {
      available = true;
    }
  }
  if (!available) return;   // an unavailable panel cannot be chosen
  editorTab = tab;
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
  mobRevealPanel();
}

// Switching tabs used to only toggle visibility, so on a 390x844 phone the
// Lines list began below the fold (under the nudge rows) at scroll 0 and the
// panel read as empty until you scrolled. Bring the tab row to the top of the
// scroll area when it is not already in view; do nothing while you are on the
// library, where the tabs are hidden anyway.
function mobRevealPanel() {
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
// phone pass opened a film with no sidecar, found two tabs where a
// subtitled film had three, and
// nothing on screen said why. A film with no beat index keeps its tab live,
// because that panel offers the build.
var TAB_OFF_LABEL = { lines: "No subtitles" };
var TAB_ON_LABEL = { lines: "Lines" };

export function setPanelAvailable(panel, on) {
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
  if (!on && editorTab === panel.dataset.tab) {
    var other = document.querySelector(".tab-panel:not(.tab-off)");
    if (other) setEditorTab(other.dataset.tab);
  }
  // A panel that just became available may be the one the user is on: the
  // markup ships both panels hidden, so the current tab has to be re-applied
  // once its content exists or the editor shows nothing at all.
  if (on && editorTab === panel.dataset.tab) setEditorTab(panel.dataset.tab);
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

export function watchHeadHeight() {
  syncHeadHeight();
  var head = document.querySelector(".player-card");
  if (!head || !("ResizeObserver" in window)) return;
  if (head._headObs) return;
  head._headObs = new ResizeObserver(syncHeadHeight);
  head._headObs.observe(head);
}

