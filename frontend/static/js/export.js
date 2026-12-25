/**
 * Export options, the clip download and the clips gallery.
 */

import { dom, escAttr, escHtml, fmtTime } from "./dom.js";
import { renderContinue } from "./library.js";
import { mobLast, mobRender, mobRenderCaptionOpts } from "./mobile.js";
import { audioTrack } from "./player.js";
import { MIN_CLIP_SECONDS, S, clipRangeReady, sliderEnd, sliderStart, state } from "./store.js";
import { clearCut, cutTotalSeconds, stopCutPreview } from "./tray.js";

export var captionsManual = false;   // true once the user pressed the toggle themselves
var verticalEnabled = false;
export var captionColor = "white";        // "white" or "yellow"
// Placement and size are presets, not free numbers: the encode maps them to an
// ASS alignment/MarginV and a FontSize, so the UI can only offer what libass
// will draw predictably (see _CAPTION_* in the backend).
export var captionPosition = "bottom";    // "top" | "middle" | "lower" | "bottom"
export var captionSize = "medium";        // "small" | "medium" | "large"
export var captionStyle = "outline";      // "outline" | "box"
var clipFormat = "mp4";            // "mp4" or "gif"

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
  captionColor = (c === "yellow") ? "yellow" : "white";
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

export function setCaptionStyle(style) {
  captionStyle = (style === "box") ? "box" : "outline";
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
  if (o.color === "yellow" || o.color === "white") captionColor = o.color;
  if (["top", "middle", "lower", "bottom"].indexOf(o.position) !== -1) captionPosition = o.position;
  if (["small", "medium", "large"].indexOf(o.size) !== -1) captionSize = o.size;
  if (o.style === "box" || o.style === "outline") captionStyle = o.style;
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
var CAP_FONT_RATIO = { small: 20 / 288, medium: 28 / 288, large: 38 / 288 };

function activeCaptionLine(t) {
  for (var i = 0; i < S.captionLines.length; i++) {
    var l = S.captionLines[i];
    if (t >= l.start && t < l.end) return l;
  }
  return null;
}

export function renderCaptionPreview() {
  var el = document.getElementById("cap-preview");
  var txt = document.getElementById("cap-preview-text");
  var vid = dom.previewVideo;
  if (!el || !txt || !vid) return;
  var line = S.captionsEnabled ? activeCaptionLine(vid.currentTime) : null;
  var h = vid.clientHeight || 0;
  if (!line || !h) {
    if (el.style.display !== "none") el.style.display = "none";
    return;
  }
  txt.textContent = String(line.text || "").toUpperCase();
  el.style.fontSize = Math.round(h * (CAP_FONT_RATIO[captionSize] || CAP_FONT_RATIO.medium)) + "px";
  el.style.color = captionColor === "yellow" ? "#FFE800" : "#FFFFFF";
  el.className = "cap-preview cap-pos-" + captionPosition +
    (captionStyle === "box" ? " cap-box" : "");
  el.style.display = "block";
}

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
var clipsView = false;

export function toggleClipsView() {
  clipsView = !clipsView;
  var gal = document.getElementById("clip-gallery");
  var cont = document.getElementById("continue-row");
  var link = document.getElementById("clip-shortcut-link");
  if (dom.libraryGrid) dom.libraryGrid.style.display = clipsView ? "none" : "";
  if (dom.emptyState) dom.emptyState.style.display = "none";
  if (cont) cont.hidden = clipsView;
  if (dom.resultCount) dom.resultCount.style.display = clipsView ? "none" : "";
  if (gal) gal.style.display = clipsView ? "block" : "none";
  if (link) {
    link.textContent = clipsView ? "Back to films" : "Clips";
    link.setAttribute("aria-pressed", clipsView ? "true" : "false");
  }
  if (clipsView) loadClipGallery();
  else renderContinue();
  var mainEl = document.getElementById("main");
  if (mainEl) mainEl.scrollTop = 0;
}
