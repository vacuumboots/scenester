/**
 * The now-playing banner: poll Plex sessions, jump into what is
 * playing, and quick-clip it.
 */

import { dom, fmtTime } from "./dom.js";
import { selectItem } from "./editor.js";
import { clipDownloadName, loadClipGallery } from "./export.js";
import { state } from "./store.js";

var sessionPollTimer = null;
var currentSession = null;  // stored for Quick Clip
var bannerDismissed = false;  // ✕ dismiss; auto-clears when no session paused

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
      currentSession = paused;
      if (!bannerDismissed) {
        dom.nowPlaying.style.display = "block";
        if (dom.npTitle) dom.npTitle.textContent = paused.title;
        if (dom.npTime) dom.npTime.textContent = "at " + fmtTime(paused.viewOffset);
        if (dom.btnJumpClip) dom.btnJumpClip.onclick = function() { jumpToClip(paused); };
        if (dom.btnQuickClip) dom.btnQuickClip.onclick = function() { quickClip(); };
      }
    } else if (dom.nowPlaying) {
      currentSession = null;
      bannerDismissed = false;
      dom.nowPlaying.style.display = "none";
    }
  } catch (err) {
    // Silently fail — banner is optional
  }
}

export function dismissNowPlaying() {
  bannerDismissed = true;
  if (dom.nowPlaying) dom.nowPlaying.style.display = "none";
}

function jumpToClip(session) {
  window._jumpOffset = session.viewOffset;
  selectItem(session.media_id);
}

async function quickClip() {
  // Clip 30s directly from the current session
  if (!currentSession) return;

  var mediaId = currentSession.media_id;
  var durationS = currentSession.duration / 1000;
  var offset = currentSession.viewOffset;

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

export function startSessionPolling() {
  pollSessions();
  sessionPollTimer = setInterval(pollSessions, 5000);
}
