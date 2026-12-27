/**
 * The preview player: the original file via /api/media, seek, play and
 * loop over the selection, and the audio-track picker.
 */

import { loadBeats } from "./beats.js";
import { dom, fmtTime } from "./dom.js";
import { renderCaptionPreview, startCaptionTicker, syncNativeSubtitleTrack } from "./export.js";
import { loadCaptionLines } from "./lines.js";
import { mobRender } from "./mobile.js";
import { updateStripPosition } from "./ribbon.js";
import { S, applySelection, sel, selSetLoop, sliderEnd, sliderStart, state } from "./store.js";
import { cutPreview, cutPreviewStep } from "./tray.js";

// Audio track for the export. The list is Plex's stream list for the open
// film; _audioTrack is an ordinal into it (0 is `-map 0:a:0`), or null when
// the source has no audio stream at all. The default follows Plex's
// `selected` marker, because the first stream is the dub on dual-language
// files: this library has a Persian film whose stream 0 is Russian AC-3.
var audioTracks = [];
export var audioTrack = null;

// Codecs a browser cannot decode from a Matroska/MP4 file. The player streams
// the original bytes (there is no transcode in the preview path), so a file
// whose chosen track is one of these plays picture with no sound, and the
// volume control greys out. Clips are unaffected: they are re-encoded to AAC.
var UNPLAYABLE_AUDIO = ["ac3", "eac3", "ec3", "dts", "dca", "truehd", "mlp", "flac"];

// "2.0" / "5.1" / "7.1" from a channel count, for a track button label.
function channelLabel(n) {
  if (!n) return "";
  if (n === 1) return "mono";
  if (n === 2) return "2.0";
  if (n === 6) return "5.1";
  if (n === 8) return "7.1";
  return n + "ch";
}

function audioTrackLabel(t) {
  var lang = t.language ? String(t.language).toUpperCase() : "TRACK " + (t.index + 1);
  var codec = (t.codec || "").toUpperCase();
  var ch = channelLabel(t.channels);
  return lang + " \u00b7 " + (codec + (ch ? " " + ch : "")).trim();
}

// Show which audio track the clip will encode, and say up front when the
// preview will be silent. Both facts come from Plex metadata: the stream list
// and its `selected` marker. Without this, an AC-3 or DTS film plays picture
// with a greyed-out volume control and reads as a broken app.
export function renderAudioUi(item) {
  var note = document.getElementById("audio-note");
  var picker = document.getElementById("audio-tracks");
  if (!note || !picker) return;

  audioTracks = (item && item.audio_tracks) || [];
  audioTrack = (item && item.audio_track !== null && item.audio_track !== undefined)
    ? item.audio_track : null;

  // Silent source: nothing to choose, and the export carries no sound either.
  if (!audioTracks.length) {
    note.textContent = "This file has no audio track. Clips export without sound.";
    note.style.display = "";
    picker.style.display = "none";
    picker.innerHTML = "";
    return;
  }

  var chosen = audioTracks[audioTrack] || audioTracks[0];
  var codec = (chosen.codec || "").toLowerCase();
  if (UNPLAYABLE_AUDIO.indexOf(codec) >= 0) {
    note.textContent = "The preview will be silent: this track is " +
      codec.toUpperCase() + ", which browsers can't decode. Clips still export with sound.";
    note.style.display = "";
  } else {
    note.textContent = "";
    note.style.display = "none";
  }

  // One track is not a choice, so no picker. The default is already right.
  if (audioTracks.length < 2) {
    picker.style.display = "none";
    picker.innerHTML = "";
    return;
  }

  var html = '<span class="audio-tracks-label">Audio</span>';
  audioTracks.forEach(function(t, i) {
    var active = i === audioTrack;
    html += '<button type="button" class="audio-track' + (active ? " active" : "") +
            '" data-track="' + i + '" aria-pressed="' + active + '">' +
            audioTrackLabel(t) + "</button>";
  });
  picker.innerHTML = html;
  picker.style.display = "";

  if (!picker._wired) {
    picker._wired = true;
    picker.addEventListener("click", function(e) {
      var btn = e.target && e.target.closest ? e.target.closest(".audio-track") : null;
      if (!btn) return;
      var i = parseInt(btn.getAttribute("data-track"), 10);
      if (isNaN(i) || i === audioTrack) return;
      audioTrack = i;
      renderAudioUi({ audio_tracks: audioTracks, audio_track: audioTrack });
    });
  }
}

export function loadVideoPreview(mediaId) {
  S.videoReady = false;
  S.videoFailed = false;
  selSetLoop(false);
  S.pendingSeek = null;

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
    S.videoReady = true;
    if (dom.previewLoading) dom.previewLoading.style.display = "none";
    if (dom.previewError) dom.previewError.style.display = "none";
    // Hug the movie's native aspect ratio so widescreen films use the full
    // player width instead of letterboxing inside a fixed 16:9 box. Before
    // metadata the box sits at the CSS placeholder ratio.
    if (vid.videoWidth && vid.videoHeight) {
      vid.style.aspectRatio = vid.videoWidth + " / " + vid.videoHeight;
    }
    vid.currentTime = (S.pendingSeek != null) ? S.pendingSeek : sliderStart;
    S.pendingSeek = null;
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
        // A burn preview replaces this track with the styled overlay; settle
        // the mode now that the track exists.
        syncNativeSubtitleTrack();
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
    S.videoFailed = true;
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
    if (typeof mobRender === "function") mobRender();
    startCaptionTicker();
  };
  vid.onpause = function() {
    if (typeof mobRender === "function") mobRender();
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
    if (cutPreview) {
      var step = cutPreviewStep(ct);
      if (step) {
        if (step.done) { vid.pause(); } else { vid.currentTime = step.seek; }
      }
    } else if (S.loopPlayback && sliderEnd > sliderStart && ct >= sliderEnd) {
      vid.currentTime = sliderStart;
    }
  };

  vid.src = "api/media/" + mediaId + "/stream";
}

export function seekVideoTo(t) {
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
function disarmLoopOnSelectionChange() {
  // Kept as a name because six writers called it before applySelection did the
  // disarming itself; it now delegates so no caller can poke the mirror.
  if (sel.loop) applySelection({});
}

export function playClip() {
  if (!dom.previewVideo) return;
  var vid = dom.previewVideo;
  if (vid.readyState < 1) {
    // No metadata yet — remember the intent and start once the stream
    // delivers enough data (canplay/seeked fire after the load).
    selSetLoop(true);
    if (dom.clipStatus) dom.clipStatus.textContent = "Video still loading...";
    armLoopWhenReady(vid);
    return;
  }

  if (!vid.paused && S.loopPlayback) {
    // Already playing clip — pause and disarm
    selSetLoop(false);
    vid.pause();
    return;
  }

  selSetLoop(true);
  startLoopPlayback(vid);
}

/** Seek to the range start and play; loop intent is _loopPlayback. */
function startLoopPlayback(vid) {
  vid.currentTime = sliderStart;
  if (dom.clipStatus) dom.clipStatus.textContent = "";
  var promise = vid.play();
  if (promise) {
    promise.catch(function(err) {
      selSetLoop(false);
      if (dom.clipStatus) dom.clipStatus.textContent = "Playback failed: " + (err.message || "unknown error");
    });
  }
}

/** Start looping the range as soon as the stream delivers data at it.
 *  A seek on mobile drops readyState to 1 (metadata only) while the new
 *  position buffers, so playClip arms this instead of bailing. */
function armLoopWhenReady(vid) {
  var started = false;
  var tryStart = function() {
    if (started || vid.readyState < 2 || !S.loopPlayback || !vid.paused) return;
    started = true;
    vid.removeEventListener("canplay", tryStart);
    vid.removeEventListener("seeked", tryStart);
    startLoopPlayback(vid);
  };
  vid.addEventListener("canplay", tryStart);
  vid.addEventListener("seeked", tryStart);
}
