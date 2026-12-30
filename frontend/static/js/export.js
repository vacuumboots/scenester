/**
 * Export options, the clip download and the clips gallery.
 */

import { chunkEntries, clipCaptionEntries, karaokeProgress, wordStartTimes } from "./captions.js";
import { dom, escAttr, escHtml, fmtTime } from "./dom.js";
import { renderContinue } from "./library.js";
import { mobLast, mobRender, mobRenderCaptionOpts } from "./mobile.js";
import { audioTrack } from "./player.js";
import { MIN_CLIP_SECONDS, S, clipRangeReady, sliderEnd, sliderStart, state } from "./store.js";
import { clearCut, cutTotalSeconds, stopCutPreview } from "./tray.js";

export var captionsManual = false;   // true once the user pressed the toggle themselves
var verticalEnabled = false;
export var captionColor = "white";        // "white" or "yellow"
// Placement, size, word grouping and look are presets, not free numbers: the
// encode maps them to ASS style fields (backend/captions.py), so the UI can
// only offer what libass will draw predictably.
export var captionPosition = "bottom";    // "top" | "middle" | "lower" | "bottom"
export var captionSize = "medium";        // "small" | "medium" | "large"
export var captionStyle = "outline";      // "outline" | "box" | "tiktok" | "karaoke"
export var captionWords = 3;              // words per caption chunk (1-4)
export var captionHighlight = "yellow";   // karaoke spoken-word colour
export var captionMotion = "none";        // "none" | "pop" | "fade"
var clipFormat = "mp4";            // "mp4" or "gif"

// The option sets the backend validates. Mirrored here so a stored payload from
// an older build cannot become a value the API refuses.
var CAP_STYLES = ["outline", "box", "tiktok", "karaoke"];
var CAP_COLOURS = ["white", "yellow"];
var CAP_HIGHLIGHTS = ["yellow", "green", "pink", "blue"];
var CAP_MOTIONS = ["none", "pop", "fade", "reveal", "rise", "glow"];
var CAP_WORDS = [1, 2, 3, 4];

export function updateDownloadButton() {
  if (!dom.btnDownload) return;
  // The unified editor renderer owns the button (label + disabled state) so
  // the three writers that used to disagree on wording cannot drift apart.
  if (typeof mobRender === "function" && typeof mobLast !== "undefined" && mobLast) {
    mobRender();
    return;
  }
  if (!clipRangeReady()) {
    dom.btnDownload.disabled = true;
    dom.btnDownload.textContent = "⚠ Set a clip range";
  } else {
    dom.btnDownload.disabled = false;
    var label = "⬇ Set Clip";
    var parts = [];
    if (S.captionsEnabled) {
      var capDetails = "captions";
      var capOpts = [];
      if (captionPosition !== "bottom") capOpts.push(captionPosition);
      if (captionSize !== "medium") capOpts.push(captionSize);
      if (captionColor !== "white") capOpts.push(captionColor);
      if (captionStyle !== "outline") capOpts.push(captionStyle);
      if (capOpts.length) capDetails += " (" + capOpts.join(", ") + ")";
      parts.push(capDetails);
    }
    if (verticalEnabled) parts.push("vertical");
    if (clipFormat === "gif") parts.push("gif");
    if (parts.length) label = "⬇ Set Clip (" + parts.join(" + ") + ")";
    dom.btnDownload.textContent = label;
  }
}

// ── Social media toggles ────────────────────────────────────────────────

export var captionsAvailable = false;   // set per film in updateSocialToggles

export function toggleCaptions() {
  S.captionsEnabled = !S.captionsEnabled;
  // A deliberate press outranks the derivation: only an arm that CAME FROM a
  // line selection gets dropped when the selection changes.
  captionsManual = true;
  updateToggleButtons();
  saveExportOpts();
}

export function toggleVertical() {
  verticalEnabled = !verticalEnabled;
  updateToggleButtons();
  saveExportOpts();
}

export function setCaptionColour(c) {
  captionColor = (CAP_COLOURS.indexOf(c) !== -1) ? c : "white";
  updateToggleButtons();
  saveExportOpts();
}

export function setCaptionWords(n) {
  n = parseInt(n, 10);
  captionWords = (CAP_WORDS.indexOf(n) !== -1) ? n : 3;
  updateToggleButtons();
  saveExportOpts();
}

export function setCaptionHighlight(c) {
  captionHighlight = (CAP_HIGHLIGHTS.indexOf(c) !== -1) ? c : "yellow";
  updateToggleButtons();
  saveExportOpts();
}

export function setCaptionPosition(pos) {
  if (["top", "middle", "lower", "bottom"].indexOf(pos) === -1) pos = "bottom";
  captionPosition = pos;
  updateToggleButtons();
  saveExportOpts();
}

export function setCaptionSize(size) {
  if (["small", "medium", "large"].indexOf(size) === -1) size = "medium";
  captionSize = size;
  updateToggleButtons();
  saveExportOpts();
}

export function setCaptionMotion(motion) {
  captionMotion = (CAP_MOTIONS.indexOf(motion) !== -1) ? motion : "none";
  updateToggleButtons();
  saveExportOpts();
}

export function setCaptionStyle(style) {
  captionStyle = (CAP_STYLES.indexOf(style) !== -1) ? style : "outline";
  updateToggleButtons();
  saveExportOpts();
}

function setFormat(fmt) {
  if (fmt !== "gif") fmt = "mp4";
  clipFormat = fmt;
  updateToggleButtons();
  saveExportOpts();
}

// The footer pill is two-state, so one tap flips it. setFormat stays the
// writer — the pill never sets _clipFormat itself.
export function cycleFormat() {
  setFormat(clipFormat === "gif" ? "mp4" : "gif");
}

// ── Clip options sheet ──────────────────────────────────────────────────
// Same scrim/sheet pair as the library's sort and filter. Everything the
// Settings tab used to hold that is not worth a permanent pill lives here.
export function openOptionsSheet() {
  var sheet = document.getElementById("options-sheet");
  if (!sheet) return;
  sheet.hidden = false;
  document.body.classList.add("sheet-open");
  renderCaptionStage();
}

export function closeOptionsSheet(ev) {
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
var EXPORT_OPTS_KEY = "scenester.exportOpts";

function saveExportOpts() {
  try {
    // `captions` is deliberately absent. Whether captions burn is derived from
    // whether a line or range is selected, and the app re-derives it on every
    // item load, so storing it would be a preference that silently loses to the
    // arm. The look persists; the arm does not.
    window.localStorage.setItem(EXPORT_OPTS_KEY, JSON.stringify({
      vertical: verticalEnabled,
      color: captionColor,
      position: captionPosition,
      size: captionSize,
      style: captionStyle,
      words: captionWords,
      highlight: captionHighlight,
      motion: captionMotion,
      format: clipFormat,
    }));
  } catch (e) { /* private mode: no memory, no failure */ }
}

// Validated value by value. Stored state can outlive a build, and a preset this
// version cannot encode must not become the default just because it was once
// written to storage.
export function restoreExportOpts() {
  var o;
  try {
    o = JSON.parse(window.localStorage.getItem(EXPORT_OPTS_KEY) || "null");
  } catch (e) {
    return;
  }
  if (!o || typeof o !== "object") return;
  if (typeof o.vertical === "boolean") verticalEnabled = o.vertical;
  if (CAP_COLOURS.indexOf(o.color) !== -1) captionColor = o.color;
  if (["top", "middle", "lower", "bottom"].indexOf(o.position) !== -1) captionPosition = o.position;
  if (["small", "medium", "large"].indexOf(o.size) !== -1) captionSize = o.size;
  if (CAP_STYLES.indexOf(o.style) !== -1) captionStyle = o.style;
  if (CAP_WORDS.indexOf(o.words) !== -1) captionWords = o.words;
  if (CAP_HIGHLIGHTS.indexOf(o.highlight) !== -1) captionHighlight = o.highlight;
  if (CAP_MOTIONS.indexOf(o.motion) !== -1) captionMotion = o.motion;
  if (o.format === "gif" || o.format === "mp4") clipFormat = o.format;
}

export function updateToggleButtons() {
  // The footer pills are the only controls for these three now, so they must
  // carry both the state (lit = on) and the screen-reader answer.
  var pcc = document.getElementById("pill-captions");
  if (pcc) {
    pcc.classList.toggle("on", !!S.captionsEnabled);
    pcc.setAttribute("aria-pressed", S.captionsEnabled ? "true" : "false");
  }
  var pv = document.getElementById("pill-vertical");
  if (pv) {
    pv.classList.toggle("on", !!verticalEnabled);
    pv.setAttribute("aria-pressed", verticalEnabled ? "true" : "false");
  }
  var pf = document.getElementById("pill-format");
  if (pf) {
    // The pill reads as the format it will write; GIF is the non-default, so
    // that is the one that lights. MP4 is the quiet resting state.
    var gif = clipFormat === "gif";
    pf.textContent = gif ? "GIF" : "MP4";
    pf.classList.toggle("on", gif);
  }
  // Sync caption look rows (logic lives in mobile.js)
  if (typeof mobRenderCaptionOpts === "function") mobRenderCaptionOpts();
  syncNativeSubtitleTrack();
  renderCaptionPreview();
  renderCaptionStage();
  updateDownloadButton();
}

// The <video> carries the sidecar SRT as a native subtitle track (for browsing
// dialogue). While captions are armed the overlay below IS the preview of the
// burn, and two captions on screen at once read as a bug: park the native track
// and restore it when captions are disarmed.
export function syncNativeSubtitleTrack() {
  var vid = dom.previewVideo;
  if (!vid || !vid.textTracks) return;
  var mode = S.captionsEnabled ? "disabled" : "showing";
  for (var i = 0; i < vid.textTracks.length; i++) {
    if (vid.textTracks[i].kind === "subtitles" && vid.textTracks[i].mode !== mode) {
      vid.textTracks[i].mode = mode;
    }
  }
}

// ── Caption preview: the burn, drawn in the browser ─────────────────────
// Every number below mirrors backend/captions.py, because the preview's whole
// job is to be the same picture the encoder produces:
//   * size, outline and shadow are ASS PlayRes units out of the 288 lines the
//     script is laid out on, scaled to the video's real painted height;
//   * the word groups, their timing, the no-overlap sequencing and the karaoke
//     centisecond split come from captions.js, which is the burn's own rule set
//     (compared against the Python in tests/test_caption_parity.py);
//   * position offsets are the same fractions of frame height (`bottom 60/288`,
//     `lower 110/288`, `top 40/288`), which is what the ASS style line draws.
// A 9:16 export crops the centre of the frame: the preview dims what the crop
// drops and lays the caption out inside the kept band at the same size.
var CAP_FONT_RATIO = { small: 20 / 288, medium: 28 / 288, large: 38 / 288 };
// outline/shadow are the Outline/ Shadow style fields (PlayRes units). Outline
// is also the panel padding for the box look (BorderStyle=3).
var CAP_LOOKS = {
  outline: { outline: 3, shadow: 1, panel: false, stroke: true },
  box: { outline: 6, shadow: 0, panel: true, stroke: false },
  tiktok: { outline: 5, shadow: 2, panel: false, stroke: true },
  karaoke: { outline: 4, shadow: 1, panel: false, stroke: true },
};
// MarginV out of the 288-line PlayRes: the distance of the caption box from
// the frame edge it is aligned to (0 for dead centre, which ignores MarginV).
var CAP_POS_RATIO = { top: 40 / 288, middle: 0, lower: 110 / 288, bottom: 60 / 288 };
// The ASS &HAABBGGRR colours from captions.py, as CSS hex.
var CAP_COLOUR_CSS = { white: "#FFFFFF", yellow: "#FFFF00" };
var CAP_HL_CSS = { yellow: "#FFFF00", green: "#00FF00", pink: "#FF4FC3", blue: "#4FC2FF" };

// Chunking is pure but not free on a 1,500-line subtitle file, and the follow
// tick calls this several times a second: cache on the inputs that change it.
// Two slots because the preview draws from two time bases — the film's own
// when an edge is still moving, and the selection's clipped/offset timing once
// both edges are fixed (the same slice and offset the burn applies).
var capCache = { film: { lines: null, key: "", chunks: [] },
                 range: { lines: null, key: "", chunks: [] } };

function cachedChunks(slot, lines, key, build) {
  var c = capCache[slot];
  if (c.lines !== lines || c.key !== key) {
    c.lines = lines;
    c.key = key;
    c.chunks = build();
  }
  return c.chunks;
}

function findChunk(chunks, t) {
  for (var i = 0; i < chunks.length; i++) {
    if (t >= chunks[i].start && t < chunks[i].end) {
      // prevEnd is what tells the motion layer this chunk continues the last.
      return { chunk: chunks[i], prevEnd: i > 0 ? chunks[i - 1].end : null };
    }
  }
  return { chunk: null, prevEnd: null };
}

// Which rows are on screen at `tFilm`, and the time base they are measured in.
// A cut is stitched from several ranges, so its captions are re-timed per
// segment and cannot be mapped here: film timing is shown. A fixed selection
// (both edges pinned) IS the edit the export will make while the playhead is
// inside it, so its cues are clipped and offset exactly as the burn does. With
// an edge still riding the playhead — mark Start, then watch the range grow —
// the range is not an edit yet; clipping to it hid every caption at the very
// moment the playhead hit its end, so film timing is shown there too.
function previewChunkAt(tFilm) {
  var lines = S.captionLines || [];
  var useCut = S.cutRanges && S.cutRanges.length > 0;
  var fixed = !useCut && S.mobStartSet && S.mobEndSet && sliderEnd > sliderStart;
  if (fixed && tFilm >= sliderStart && tFilm < sliderEnd) {
    var start = sliderStart, end = sliderEnd;
    var rkey = [lines.length, start, end, captionWords].join("|");
    var rc = cachedChunks("range", lines, rkey, function() {
      return chunkEntries(clipCaptionEntries(lines, start, end), captionWords);
    });
    var hit = findChunk(rc, tFilm - start);
    return { chunk: hit.chunk, prevEnd: hit.prevEnd, rangeStart: start };
  }
  var fkey = lines.length + "|" + captionWords;
  var fc = cachedChunks("film", lines, fkey, function() {
    return chunkEntries(lines, captionWords);
  });
  var fit = findChunk(fc, tFilm);
  return { chunk: fit.chunk, prevEnd: fit.prevEnd, rangeStart: 0 };
}

// The painted area of the <video> box. object-fit: contain letterboxes a film
// whose aspect differs from the CSS box, and the caption must sit on the
// picture, not on the letterbox bars.
function videoContentRect(vid) {
  var w = vid.clientWidth, h = vid.clientHeight;
  var vw = vid.videoWidth, vh = vid.videoHeight;
  if (!w || !h || !vw || !vh) return null;
  var cw = w, ch = h;
  if (vw / vh > w / h) ch = w * vh / vw; else cw = h * vw / vh;
  return { left: (w - cw) / 2, top: (h - ch) / 2, width: cw, height: ch };
}

function captionCssState() {
  var look = CAP_LOOKS[captionStyle] || CAP_LOOKS.outline;
  var colour = CAP_COLOUR_CSS[captionColor] || "#FFFFFF";
  var highlight = CAP_HL_CSS[captionHighlight] || CAP_HL_CSS.yellow;
  if (highlight === colour) highlight = "#FFFFFF";   // the backend does the same
  return { look: look, colour: colour, highlight: highlight, karaoke: captionStyle === "karaoke" };
}

// Motion presets mirror backend captions._MOTION_TAGS, timed in ms from the
// chunk's own start. "pop" starts at 74%, overshoots to 116% in HEIGHT at
// 130ms and settles at 320ms; the WIDTH never passes 100%, because in the burn
// a horizontal overshoot makes libass re-wrap a long line to two lines (see
// _POP_OVERSHOOT) and the preview has to draw what burns. "popCont" is the
// same preset on a chunk that starts where the last one ended: a 92% -> 100%
// settle, not a second full pop. "fade" ramps opacity in over 280ms and out
// over the last 180ms of the chunk, so both ends of a chunk match. "reveal" is
// per WORD (see _reveal_body in the backend): word 0 is there at once, each
// later word fades in over `word` ms from its own start time, so nothing about
// the line's size changes. "rise" slides the line up `RISE_PX` script px into
// its resting spot (`dy` is how much of that is left).
var CAP_MOTION_MOVES = {
  none:    { ms: [0], sx: [1], sy: [1], opacity: [1], dy: [0] },
  pop:     { ms: [0, 130, 320], sx: [0.74, 1.16, 1.0], sy: [0.74, 1.16, 1.0], opacity: [1, 1, 1], dy: [0, 0, 0], ease: [0.55, 0.72] },
  popTall: { ms: [0, 130, 320], sx: [0.74, 1.0, 1.0], sy: [0.74, 1.16, 1.0], opacity: [1, 1, 1], dy: [0, 0, 0], ease: [0.55, 0.72] },
  popCont: { ms: [0, 140], sx: [0.92, 1.0], sy: [0.92, 1.0], opacity: [1, 1], dy: [0, 0], ease: [0.72] },
  fade:    { ms: [0, 280], sx: [1, 1], sy: [1, 1], opacity: [0, 1], out: 180, outEase: 1.6, ease: [0.65], dy: [0, 0] },
  reveal:  { ms: [0], sx: [1], sy: [1], opacity: [1], dy: [0], word: 100, flash: 300 },
  rise:    { ms: [0, 180], sx: [1, 1], sy: [1, 1], opacity: [1, 1], dy: [1, 0] },
  glow:    { ms: [0, 180], sx: [1, 1], sy: [1, 1], opacity: [0, 1], dy: [0, 0], ease: [0.6],
             halo: { ms: 340, ease: 0.6, alpha: 0.62 } },
};
// The reveal colour flash (captions._FLASH_*): each word lands in the accent
// colour and cools to the text colour over `flash` ms, starting 40ms after the
// word appears.
var CAP_FLASH_DELAY_MS = 40;
var CAP_FLASH_EASE = 0.7;
// The glow halo (captions._GLOW_*): a blurred accent border behind the line,
// fading out over `halo.ms` from `halo.alpha`.
var CAP_GLOW_BLUR_PX = 7;
// Mirror of captions._POP_WIDE_MAX_UNITS: the pop only grows sideways when the
// line still fits at 116% (libass re-wraps a long line; see captions._POP_WIDE).
// Units: wide letters 1.4, narrow letters and spaces 0.5, the rest 1.0.
var POP_WIDE_MAX_UNITS = { small: 30, medium: 21, large: 15 };
var POP_WIDE_CHARS = "WMwm@";
var POP_NARROW_CHARS = "ilI.,'!:;|` ";
function popWidthUnits(text) {
  var total = 0;
  for (var i = 0; i < text.length; i++) {
    var ch = text.charAt(i);
    if (POP_WIDE_CHARS.indexOf(ch) >= 0) total += 1.4;
    else if (POP_NARROW_CHARS.indexOf(ch) >= 0) total += 0.5;
    else total += 1.0;
  }
  return total;
}
// How far "rise" travels, in ASS script px (captions._RISE_PX). The preview
// scales it by frame height / 288, as libass does.
var CAP_RISE_PX = 4;
// The sample stage's loop length per preset, when the curve alone does not
// give one (reveal's length is the word split, not a single ramp).
var CAP_STAGE_LOOP = { reveal: 1.6 };

// A chunk that starts within this many seconds of the previous one is a
// continuation (the burn uses the same 0.12s in captions._POP_CONTINUATION_GAP).
var CAP_MOTION_CONTINUATION_GAP = 0.12;

// Easing: libass's \t applies u ** accel, measured on the real burn (0.5 goes
// 0.37 of the way on its first frame, 2.0 only 0.06), so < 1 is ease-out. The
// `es` argument holds one exponent per segment, absent = linear.
function motionPiecewise(ms, xs, vs, es) {
  if (ms <= xs[0]) return vs[0];
  for (var i = 1; i < xs.length; i++) {
    if (ms <= xs[i]) {
      var f = (ms - xs[i - 1]) / Math.max(1, xs[i] - xs[i - 1]);
      if (es && es[i - 1] != null) f = Math.pow(Math.max(0, f), es[i - 1]);
      return vs[i - 1] + (vs[i] - vs[i - 1]) * f;
    }
  }
  return vs[vs.length - 1];
}

// tRel: seconds since this chunk started. dur: the chunk's length in seconds
// (optional; the fade-out and the reveal's word split need it). soft: this
// chunk continues the last one, so pop is the settle rather than the full pop.
// words: the chunk's words (optional; only reveal looks at them).
function captionMotionAt(tRel, motion, dur, soft, words) {
  var key = motion;
  if (motion === "pop") {
    if (soft) {
      key = "popCont";
    } else {
      var budget = POP_WIDE_MAX_UNITS[captionSize] || POP_WIDE_MAX_UNITS.medium;
      key = (words && popWidthUnits(words.join(" ")) <= budget) ? "pop" : "popTall";
    }
  }
  var m = CAP_MOTION_MOVES[key] || CAP_MOTION_MOVES.none;
  var ms = tRel * 1000;
  if (m.word) {
    // Per-word reveal: word 0 is instantly there (the burn gives it no tags),
    // every later word is hidden until its own start then fades in.
    var starts = (dur && words && words.length) ? wordStartTimes(words, dur) : [];
    var wop = [];
    for (var i = 0; i < (words ? words.length : 0); i++) {
      if (i === 0) { wop.push(1); continue; }
      var s = (starts[i] || 0) * 1000;
      wop.push(Math.max(0, Math.min(1, (ms - s) / Math.max(1, m.word))));
    }
    // flash: per word, how far it is from accent back to the text colour
    var flash = [];
    for (var k = 0; k < (words ? words.length : 0); k++) {
      var fs = k === 0 ? 0 : (starts[k] || 0) * 1000;
      var fu = Math.max(0, Math.min(1, (ms - fs - CAP_FLASH_DELAY_MS) / Math.max(1, m.flash - CAP_FLASH_DELAY_MS)));
      flash.push(Math.pow(fu, CAP_FLASH_EASE));   // 0 = accent, 1 = text colour
    }
    return { sx: 1, sy: 1, opacity: 1, dy: 0, words: wop, flash: flash, glow: 0, duration: 0 };
  }
  var opacity = motionPiecewise(ms, m.ms, m.opacity, m.ease);
  if (m.out && dur) {
    var left = (dur - tRel) * 1000;            // ms of chunk remaining
    if (left < m.out) {
      // Matches the burn: remaining = 1 - u ** outEase, u = elapsed fraction.
      var u = 1 - Math.min(1, left / m.out);
      opacity = Math.min(opacity, 1 - Math.pow(Math.max(0, u), m.outEase));
    }
  }
  var glow = 0;
  if (m.halo) {
    var gu = Math.max(0, Math.min(1, ms / m.halo.ms));
    glow = m.halo.alpha * (1 - Math.pow(gu, m.halo.ease));
  }
  return {
    sx: motionPiecewise(ms, m.ms, m.sx, m.ease),
    sy: motionPiecewise(ms, m.ms, m.sy, m.ease),
    opacity: opacity,
    dy: motionPiecewise(ms, m.ms, m.dy, m.ease),
    words: null,
    flash: null,
    glow: glow,
    duration: m.ms[m.ms.length - 1] / 1000,
  };
}

// pxPerScript: frame height / 288, so script-space values (the rise distance)
// come out in the same pixels libass would draw them at.
function applyMotion(txt, st, pxPerScript, cs) {
  cs = cs || captionCssState();
  var tf = [];
  if (st.dy) tf.push("translateY(" + (st.dy * CAP_RISE_PX * (pxPerScript || 3.5)).toFixed(2) + "px)");
  if (st.sx !== 1 || st.sy !== 1) tf.push("scale(" + st.sx.toFixed(4) + "," + st.sy.toFixed(4) + ")");
  txt.style.transform = tf.join(" ");
  txt.style.opacity = st.opacity === 1 ? "" : st.opacity.toFixed(3);
  if (st.words) {
    var spans = txt.querySelectorAll(".cap-mword");
    for (var i = 0; i < spans.length && i < st.words.length; i++) {
      spans[i].style.opacity = st.words[i] === 1 ? "" : st.words[i].toFixed(3);
      if (st.flash) {
        var f = st.flash[i];
        spans[i].style.color = f >= 1 ? "" : mixHex(cs.highlight, cs.colour, f);
      }
    }
  }
  if (st.glow) {
    var r = CAP_GLOW_BLUR_PX * (pxPerScript || 3.5);
    txt.style.filter = "drop-shadow(0 0 " + r.toFixed(1) + "px " +
      hexAlpha(cs.highlight, st.glow) + ")";
  } else if (txt.style.filter) {
    txt.style.filter = "";
  }
}

// "rgb(r,g,b)" for a #rrggbb at alpha a, and the blend of two hex colours
// (t=0 -> a, t=1 -> b), for the reveal flash.
function hexAlpha(hex, a) {
  var n = parseInt(hex.slice(1), 16);
  return "rgba(" + ((n >> 16) & 255) + "," + ((n >> 8) & 255) + "," +
    (n & 255) + "," + Math.max(0, Math.min(1, a)).toFixed(3) + ")";
}

function mixHex(a, b, t) {
  var na = parseInt(a.slice(1), 16), nb = parseInt(b.slice(1), 16);
  var ch = function (n, s) { return (n >> s) & 255; };
  var v = [16, 8, 0].map(function (s) {
    return Math.round(ch(na, s) + (ch(nb, s) - ch(na, s)) * t);
  });
  return "rgb(" + v[0] + "," + v[1] + "," + v[2] + ")";
}

function paintCaption(el, txt, words, frameHeight, progress, extraClass) {
  var cs = captionCssState();
  var look = cs.look;
  el.className = "cap-preview cap-pos-" + captionPosition + " cap-style-" + captionStyle +
    (look.panel ? " cap-panel" : "") + (look.stroke ? " cap-stroke" : "") +
    (extraClass ? " " + extraClass : "");
  el.style.fontSize = Math.max(8, Math.round(frameHeight * (CAP_FONT_RATIO[captionSize] || CAP_FONT_RATIO.medium))) + "px";
  el.style.setProperty("--cap-colour", cs.colour);
  el.style.setProperty("--cap-hl", cs.highlight);
  el.style.setProperty("--cap-outline", Math.max(1, frameHeight * look.outline / 288).toFixed(1) + "px");
  el.style.setProperty("--cap-shadow", (frameHeight * look.shadow / 288).toFixed(1) + "px");
  el.style.setProperty("--cap-pos-px", Math.round(frameHeight * (CAP_POS_RATIO[captionPosition] || CAP_POS_RATIO.bottom)) + "px");
  txt.textContent = "";
  for (var i = 0; i < words.length; i++) {
    if (i) txt.appendChild(document.createTextNode(" "));
    if (cs.karaoke) {
      var w = document.createElement("span");
      w.className = "cap-word";
      var p = Math.max(0, Math.min(1, (progress && progress[i]) || 0));
      w.dataset.word = words[i];
      w.style.setProperty("--cap-sweep", (p * 100).toFixed(1) + "%");
      w.textContent = words[i];
      txt.appendChild(w);
    } else if (captionMotion === "reveal") {
      // One span per word so the reveal can fade them in one at a time.
      var mw = document.createElement("span");
      mw.className = "cap-mword";
      mw.textContent = words[i];
      txt.appendChild(mw);
    } else {
      txt.appendChild(document.createTextNode(words[i]));
    }
  }
}

// timeupdate fires ~4Hz, far too coarse to show a 320ms pop or a sweeping
// word: the playhead jumps past most of it and the motion reads as nothing.
// While the video plays, follow it at display rate and draw captions each
// frame; one final draw lands the resting state on pause.
var capTickerRaf = 0;

export function startCaptionTicker() {
  var vid = dom.previewVideo;
  if (!vid || capTickerRaf) return;
  var step = function() {
    if (!vid.paused && !vid.ended) {
      renderCaptionPreview();
      capTickerRaf = requestAnimationFrame(step);
    } else {
      capTickerRaf = 0;
      renderCaptionPreview();
    }
  };
  capTickerRaf = requestAnimationFrame(step);
}

export function renderCaptionPreview() {
  var el = document.getElementById("cap-preview");
  var txt = document.getElementById("cap-preview-text");
  var crop = document.getElementById("cap-crop");
  var vid = dom.previewVideo;
  if (!el || !txt || !vid) return;
  var rect = videoContentRect(vid);
  if (!rect) {
    if (el.style.display !== "none") el.style.display = "none";
    if (crop && crop.style.display !== "none") crop.style.display = "none";
    return;
  }
  // Position within the player card (the positioning context for both layers).
  // Measured against the parent element, never the overlay's offsetParent: the
  // overlay is display:none until the first chunk shows, and a hidden element
  // has offsetParent === null, which put the caption at its viewport offset
  // (189px down the page, over the tabs) instead of its position in the card.
  var vr = vid.getBoundingClientRect();
  var parent = el.parentElement;
  var pr = parent ? parent.getBoundingClientRect() : { left: 0, top: 0 };
  var boxLeft = vr.left - pr.left - (parent ? parent.clientLeft : 0);
  var boxTop = vr.top - pr.top - (parent ? parent.clientTop : 0);
  var bandW = Math.min(rect.width, rect.height * 9 / 16);

  if (crop) {
    if (verticalEnabled) {
      var side = (rect.width - bandW) / 2;
      crop.style.display = "block";
      crop.style.left = (boxLeft + rect.left) + "px";
      crop.style.top = (boxTop + rect.top) + "px";
      crop.style.width = rect.width + "px";
      crop.style.height = rect.height + "px";
      crop.style.setProperty("--cap-dim-w", side.toFixed(1) + "px");
      crop.style.setProperty("--cap-band-x", side.toFixed(1) + "px");
      crop.style.setProperty("--cap-band-w", bandW.toFixed(1) + "px");
    } else if (crop.style.display !== "none") {
      crop.style.display = "none";
    }
  }

  var chunk = null, rangeStart = 0, prevEnd = null;
  if (S.captionsEnabled && S.captionLines && S.captionLines.length) {
    var hit = previewChunkAt(vid.currentTime);
    chunk = hit.chunk;
    rangeStart = hit.rangeStart;
    prevEnd = hit.prevEnd;
  }
  if (!chunk) {
    if (el.style.display !== "none") el.style.display = "none";
    return;
  }
  var keptW = verticalEnabled ? bandW : rect.width;
  el.style.left = (boxLeft + rect.left + (rect.width - keptW) / 2) + "px";
  el.style.top = (boxTop + rect.top) + "px";
  el.style.width = keptW + "px";
  el.style.height = rect.height + "px";
  var tRel = vid.currentTime - rangeStart - chunk.start;
  var progress = null;
  if (captionStyle === "karaoke") {
    progress = karaokeProgress(chunk.words, chunk.end - chunk.start, tRel);
  }
  paintCaption(el, txt, chunk.words, rect.height, progress);
  var soft = prevEnd != null && (chunk.start - prevEnd) < CAP_MOTION_CONTINUATION_GAP;
  applyMotion(txt,
    captionMotionAt(tRel, captionMotion, chunk.end - chunk.start, soft, chunk.words),
    rect.height / 288);
  // "flex", not "block": the inline style would otherwise beat the
  // stylesheet's display:flex and the position presets would do nothing.
  if (el.style.display !== "flex") el.style.display = "flex";
}

// The sample in the Clip options sheet. The overlay on the video sits behind
// the sheet's scrim, so this is how a look is judged while changing it: same
// renderer, same proportions, a frame-height stage in place of the video.
var CAP_STAGE_WORDS = ["SAMPLE", "CAPTION", "TEXT"];

export function renderCaptionStage() {
  var stage = document.getElementById("cap-stage");
  var el = document.getElementById("cap-stage-preview");
  var txt = document.getElementById("cap-stage-text");
  if (!stage || !el || !txt || !captionsAvailable) return;
  var h = stage.clientHeight || 0;
  if (!h) return;   // the group is hidden (no subtitles for this film)
  el.style.left = "0px";
  el.style.top = "0px";
  el.style.width = "100%";
  el.style.height = "100%";
  // Karaoke sample shows all three sweep states: finished, half-swept, not yet.
  var progress = captionStyle === "karaoke" ? [1, 0.5, 0] : null;
  paintCaption(el, txt, CAP_STAGE_WORDS, h, progress, "cap-stage-layer");
  // Motion on the stage: replay the entrance on a loop (entrance duration plus
  // a short hold), from the same curve the preview and the burn use, so
  // choosing Pop or Fade shows its effect right here. A paused film would
  // never reach the first 320ms of a caption otherwise.
  if (stageMotionRaf) { cancelAnimationFrame(stageMotionRaf); stageMotionRaf = 0; }
  if (captionMotion === "none") {
    applyMotion(txt, { sx: 1, sy: 1, opacity: 1, dy: 0, words: null });
    return;
  }
  var period = CAP_STAGE_LOOP[captionMotion] ||
    (CAP_MOTION_MOVES[captionMotion].ms.slice(-1)[0] / 1000) + 0.9;
  var startedAt = performance.now();
  var step = function(now) {
    if (!el.offsetParent) { stageMotionRaf = 0; return; }   // sheet closed
    var t = ((now - startedAt) / 1000) % period;
    // The loop is a chunk of `period` seconds, so the fade-out and the reveal's
    // word split play against a real length.
    applyMotion(txt,
      captionMotionAt(t, captionMotion, period, false, CAP_STAGE_WORDS),
      h / 288);
    stageMotionRaf = requestAnimationFrame(step);
  };
  stageMotionRaf = requestAnimationFrame(step);
}
var stageMotionRaf = 0;

export function updateSocialToggles() {
  var item = state.currentItem;
  var inDetail = item && dom.detailView && dom.detailView.style.display !== "none";
  // Captions option only when a subtitle file exists for this item. A new item
  // also forgets any inherited (line-derived) arm, so the next export is not
  // captioned because of a tap on the previous film.
  if (item && !item.subtitle_path) S.captionsEnabled = false;
  if (item && item !== state._captionsItem) {
    state._captionsItem = item;
    captionsManual = false;
    if (!item.subtitle_path) S.captionsEnabled = false;
  }
  // Whether this film has a subtitle file at all. The pill and the sheet's
  // caption-style group both read it: _mobRenderCaptionOpts (mobile.js) owns
  // writing the group's display, because it also has to know whether captions
  // are switched on.
  captionsAvailable = !!(item && item.subtitle_path);
  var pillCaptions = document.getElementById("pill-captions");
  if (pillCaptions) pillCaptions.style.display = captionsAvailable ? "" : "none";
  updateToggleButtons();
}

// ── Caption-line selection (tap a line to clip it) ────────────────────

export function clipDownloadName(filename, item, startSec, endSec) {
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

var clipPollTimer = null;
var clipPollCancel = null;   // rejects the in-flight poll (set by pollClipStatus)

/** Stop any in-flight clip status polling. Called when leaving the detail view. */
export function cancelClipPolling() {
  if (clipPollTimer) {
    clearTimeout(clipPollTimer);
    clipPollTimer = null;
  }
  if (typeof clipPollCancel === "function") {
    var cancel = clipPollCancel;
    clipPollCancel = null;
    cancel();
  }
}

export var clipInFlight = false;

export async function downloadClip() {
  if (!dom) return;

  // Re-entrancy guard: Enter bypassed the disabled button, and two runs shared
  // one poll handle — whichever settled first cleared the other's timer, so the
  // second export was stranded with no error.
  if (clipInFlight) return;

  if (!state.currentItem) {
    if (dom.clipStatus) dom.clipStatus.textContent = "No item selected";
    return;
  }

  var mediaId = state.currentItem.media_id || state.currentItem.id;
  if (!mediaId) {
    if (dom.clipStatus) dom.clipStatus.textContent = "No media ID";
    return;
  }

  var startSec = sliderStart || 0;
  var endSec = sliderEnd || 0;
  var useCut = S.cutRanges.length > 0;
  var cutSeconds = cutTotalSeconds();

  // Same predicate as the button, so Enter and any programmatic caller cannot
  // post a range the UI itself refuses (the backend answers 400 instead).
  // A populated cut is a valid request on its own: the current marks are only
  // needed while you are still adding ranges.
  if (!useCut && !clipRangeReady()) {
    if (dom.clipStatus) dom.clipStatus.textContent = "Set a clip range of at least " + MIN_CLIP_SECONDS + "s";
    return;
  }

  clipInFlight = true;
  if (typeof stopCutPreview === "function") stopCutPreview();
  if (dom.btnDownload) {
    dom.btnDownload.disabled = true;
    dom.btnDownload.textContent = "Clipping...";
    // _mobRender writes the label and disabled state only when they differ from
    // what it last wrote. Writing here without clearing that cache left the
    // button on "Clipping..." (disabled) after the export settled, because the
    // renderer saw nothing to change. Clearing the two fields makes the render
    // at the end of the export put the real label back.
    if (typeof mobLast !== "undefined" && mobLast) { mobLast.dl = null; mobLast.dlDisabled = null; }
  }
  if (dom.clipStatus) dom.clipStatus.textContent = "";
  // Progress UI (unified #mob-clip-progress* — dom.clipProgress* re-point there)
  if (dom.clipProgress) dom.clipProgress.style.display = "block";
  if (dom.clipProgressFill) dom.clipProgressFill.style.width = "0%";
  if (dom.clipProgressText) {
    dom.clipProgressText.textContent = useCut
      ? "Joining " + S.cutRanges.length + " parts (" + cutSeconds.toFixed(1) + "s)..."
      : "Starting " + (clipFormat === "gif" ? "GIF " : "clip ") + fmtTime(startSec) + "-" + fmtTime(endSec) + "...";
  }

  try {
    // 1) Start clip generation (returns immediately)
    var reqBody = {
      media_id: mediaId,
      captions: S.captionsEnabled,
      vertical: verticalEnabled,
      caption_color: captionColor,
      caption_position: captionPosition,
      caption_size: captionSize,
      caption_style: captionStyle,
      caption_highlight: captionHighlight,
      caption_motion: captionMotion,
      words_per_chunk: captionWords,
      format: clipFormat,
    };
    // Only when the open item has audio: omitted means "the item's default",
    // which the server resolves from Plex's `selected` marker.
    if (audioTrack !== null && audioTrack !== undefined) {
      reqBody.audio_track = audioTrack;
    }
    if (useCut) {
      // Order is the edit; the backend stitches them in exactly this order.
      reqBody.ranges = S.cutRanges.map(function(r) {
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
          ? "Downloaded cut: " + S.cutRanges.length + " ranges, " + cutSeconds.toFixed(1) + "s"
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
    clipInFlight = false;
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
      clipPollCancel = null;
      if (clipPollTimer) { clearTimeout(clipPollTimer); clipPollTimer = null; }
      if (err) reject(err); else resolve(value);
    }

    // Leaving the detail view must not leave this chain running: it used to
    // keep polling for 10 minutes and then fire a download from a hidden view.
    clipPollCancel = function() { settle(new Error("Clip polling cancelled")); };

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
          var text = "Encoding " + (clipFormat === "gif" ? "GIF" : "clip") + "... " + pct + "%";
          if (status.eta_seconds != null && status.eta_seconds > 0) {
            var mins = Math.floor(status.eta_seconds / 60);
            var secs = status.eta_seconds % 60;
            text += " (ETA " + mins + "m " + secs + "s)";
          }
          if (dom.clipProgressFill) dom.clipProgressFill.style.width = pct + "%";
          if (dom.clipProgressText) dom.clipProgressText.textContent = text;

          // Poll again
          if (!settled) clipPollTimer = setTimeout(poll, 2000);
        })
        .catch(function(err) { settle(err); });
    }

    poll();
  });
}

// ── Clip Gallery ─────────────────────────────────────────────────────

export async function loadClipGallery() {
  try {
    var resp = await fetch("api/clips");
    if (!resp.ok) return;
    var data = await resp.json();
    var clips = data.clips || [];

    if (clips.length === 0) {
      if (dom.clipGallery) dom.clipGallery.style.display = "none";
      return;
    }

    if (dom.clipGallery) dom.clipGallery.style.display = clipsView ? "block" : "none";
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
  var note = dom && dom.clipStatus;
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
var clipsView = false;

export function toggleClipsView() {
  clipsView = !clipsView;
  var gal = document.getElementById("clip-gallery");
  var cont = document.getElementById("continue-row");
  var head = document.getElementById("tv-show-head");
  var link = document.getElementById("clip-shortcut-link");
  if (dom.libraryGrid) dom.libraryGrid.style.display = clipsView ? "none" : "";
  if (dom.emptyState) dom.emptyState.style.display = "none";
  if (cont) cont.hidden = clipsView;
  if (head) head.style.display = clipsView ? "none" : "";
  if (dom.resultCount) dom.resultCount.style.display = clipsView ? "none" : "";
  if (gal) gal.style.display = clipsView ? "block" : "none";
  if (link) {
    link.textContent = clipsView ? (state.libraryMode === "tv" ? "Back to shows" : "Back to films") : "Clips";
    link.setAttribute("aria-pressed", clipsView ? "true" : "false");
  }
  if (clipsView) loadClipGallery();
  else renderContinue();
  var mainEl = document.getElementById("main");
  if (mainEl) mainEl.scrollTop = 0;
}
