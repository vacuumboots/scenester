/**
 * DOM access and the formatting helpers every view shares.
 *
 * `dom` is filled once at boot by main.js (setDom) and imported everywhere as a
 * live binding, so it is never re-queried.
 */



export function qs(sel, parent) {
  return (parent || document).querySelector(sel);
}

export function getDom() {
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
    detailSummary:     qs("#detail-summary"),
    detailSummaryText: qs("#detail-summary-text"),
    detailSummaryCopy: qs("#detail-summary-copy"),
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

export let dom;

/** Called once by main.js at boot; everything else imports the live binding. */
export function setDom(refs) {
  dom = refs;
}

export function fmtTime(seconds) {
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

export function escHtml(str) {
  var div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

export function escAttr(str) {
  return String(str).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
