/**
 * The film strip and the overview bar: frame thumbnails to seek with,
 * the range band, and the per-line copy.
 */

import { dom, fmtTime } from "./dom.js";
import { seekVideoTo } from "./player.js";
import { S, sliderEnd, sliderStart, state } from "./store.js";

var stripThumbs = [];  // [{time, el}]

export function buildFrameStrip(mediaId, durationS) {
  if (!dom.frameStrip || !dom.frameStripInner) return;
  stripThumbs = [];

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
    stripThumbs.push({time: t, el: thumbs[j]});
  }
}

// The film strip is navigation-only — it is NOT a scrubber and does NOT
// mark clip edges. Tap/click a thumbnail to move the playhead there.
// Dragging/panning never seeks.
var stripClickTime = null;
var stripTouchOrigin = null;   // {x, y, t} of the touchstart, to tell tap from pan
var lastTouchEndTime = 0;  // suppresses compatibility mouse events after touch
// Film-strip opt-in toggle — hidden by default, shown on request.
export var filmStripEnabled = false;
export function toggleFilmStrip() {
  filmStripEnabled = !filmStripEnabled;
  var btn = document.getElementById("btn-film-strip");
  if (filmStripEnabled) {
    if (!stripThumbs || !stripThumbs.length) {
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

export function initStripDrag() {
  if (!dom.frameStripInner) return;

  dom.frameStripInner.addEventListener("mousedown", function(e) {
    if (e.button !== 0) return;
    if (Date.now() - lastTouchEndTime < 600) return;  // ghost mousedown after touch
    var thumb = e.target.closest && e.target.closest(".frame-thumb");
    if (!thumb) return;
    e.preventDefault();
    seekVideoTo(parseInt(thumb.getAttribute("data-time")));  // move the playhead
  });

  dom.frameStripInner.addEventListener("touchstart", function(e) {
    var thumb = e.target.closest && e.target.closest(".frame-thumb");
    if (!thumb) return;
    stripClickTime = parseInt(thumb.getAttribute("data-time"));
    var t0 = e.touches && e.touches[0];
    stripTouchOrigin = t0 ? { x: t0.clientX, y: t0.clientY, t: Date.now() } : null;
    // No seek here — a pan/scroll is browsing, not scrubbing. Seek on tap.
  }, { passive: true });

  dom.frameStripInner.addEventListener("touchend", function(e) {
    lastTouchEndTime = Date.now();
    var origin = stripTouchOrigin;
    stripTouchOrigin = null;
    if (stripClickTime == null) return;
    var t = stripClickTime;
    stripClickTime = null;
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
    stripClickTime = null;
  }, { passive: true });
}

// Highlight thumbnails in selected range
export function updateStripRange() {
  if (!dom.frameStrip || dom.frameStrip.style.display === "none") return;
  if (!dom.frameStripInner || !stripThumbs || !stripThumbs.length) return;
  for (var i = 0; i < stripThumbs.length; i++) {
    var t = stripThumbs[i];
    if (t.time >= sliderStart && t.time <= sliderEnd) {
      t.el.classList.add("in-range");
    } else {
      t.el.classList.remove("in-range");
    }
  }
}

// Highlight the thumbnail nearest the playhead (white ring = where the
// playhead is now, distinct from gold = the selected clip range).
export function updateStripPosition() {
  if (!dom.frameStrip || dom.frameStrip.style.display === "none") return;
  if (!dom.frameStripInner || !stripThumbs || !stripThumbs.length) return;
  var ct = dom.previewVideo ? dom.previewVideo.currentTime : sliderStart;
  var best = 0;
  var bestD = Infinity;
  for (var i = 0; i < stripThumbs.length; i++) {
    var d = Math.abs(stripThumbs[i].time - ct);
    if (d < bestD) { bestD = d; best = i; }
  }
  for (var j = 0; j < stripThumbs.length; j++) {
    if (j === best) stripThumbs[j].el.classList.add("current");
    else stripThumbs[j].el.classList.remove("current");
  }
}

/** The header line as plain text, which is what gets pasted into a post. */
function filmLineText() {
  var t = dom.detailTitle ? (dom.detailTitle.textContent || "") : "";
  var m = dom.detailMeta ? (dom.detailMeta.textContent || "") : "";
  return (t + m).trim();
}

/** Copy `text` and flash the button that asked for it. Falls back to a hidden
 *  textarea because clipboard write is blocked outside a secure context and in
 *  some in-app browsers. The button's own label is restored, not assumed, so
 *  one helper serves every copy control in the header. */
function copyWithFeedback(text, btn) {
  if (!text) return;
  var label = btn ? btn.getAttribute("aria-label") : "";
  var done = function() {
    if (!btn) return;
    btn.classList.add("copied");
    btn.setAttribute("aria-label", "Copied");
    setTimeout(function() {
      btn.classList.remove("copied");
      if (label) btn.setAttribute("aria-label", label);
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

/** Copy the title, year and director line. */
export function copyFilmLine() {
  copyWithFeedback(filmLineText(), dom.detailCopy);
}

/** Copy the synopsis on its own. A post takes the blurb and the credit line as
 *  separate fields, so this never joins the film line into one string. */
export function copySummary() {
  var el = dom.detailSummaryText;
  copyWithFeedback(((el && el.textContent) || "").trim(), dom.detailSummaryCopy);
}

/** Ribbon: beat starts as hairlines, the cut as a bottom rule. Overview only,
 *  never a control, so nothing here needs a 44px target. Redrawn from state on
 *  every beat load and every tray change rather than incrementally, because two
 *  writers keeping one paint in step is how a ribbon starts lying. */
export function paintOverviewTicks() {
  var md = (typeof state !== "undefined" && state.mediaDuration) || 0;
  if (!(md > 0)) return;
  var beats = document.getElementById("mob-ov-beats");
  if (beats) {
    var html = "";
    if (S.beats && S.beats.length) {
      for (var i = 0; i < S.beats.length; i++) {
        var pct = (S.beats[i].start / md) * 100;
        if (pct < 0 || pct > 100) continue;
        html += '<span class="mob-ov-tick" style="left:' + pct.toFixed(3) + '%"></span>';
      }
    }
    beats.innerHTML = html;
  }
  var cut = document.getElementById("mob-ov-cut");
  if (cut) {
    var seg = "";
    for (var j = 0; j < S.cutRanges.length; j++) {
      var r = S.cutRanges[j];
      var left = (r.start / md) * 100;
      var width = ((r.end - r.start) / md) * 100;
      seg += '<span class="mob-ov-seg" style="left:' + left.toFixed(3) +
             '%;width:' + Math.max(width, 0.25).toFixed(3) + '%"></span>';
    }
    cut.innerHTML = seg;
  }
}
