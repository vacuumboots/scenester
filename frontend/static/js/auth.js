/**
 * The Plex PIN login and the access-token gate.
 */

import { qs } from "./dom.js";
import { init } from "./main.js";

var authPinId = null;
var authPollTimer = null;
var authPollCount = 0;
var MAX_PIN_POLLS = 150;  // 5 minutes at 2s intervals

function stopPinPolling() {
  if (authPollTimer) {
    clearInterval(authPollTimer);
    authPollTimer = null;
  }
  authPinId = null;
  authPollCount = 0;
  authPollInFlight = false;
}

function showLoginStep(step) {
  var steps = ["login-step-gate", "login-step-connect", "login-step-pin", "login-step-error"];
  for (var i = 0; i < steps.length; i++) {
    var el = qs("#" + steps[i]);
    if (el) el.style.display = steps[i] === step ? "" : "none";
  }
}

// Exchange the access token for a cookie. Reload rather than re-init: the app's
// boot path is one function that expects to run once, and a reload is what a
// person expects after unlocking anyway.
function submitGateToken() {
  var input = qs("#gate-token");
  var err = qs("#gate-error");
  var btn = qs("#btn-gate-unlock");
  var token = input ? input.value.trim() : "";
  if (!token) return;
  if (btn) btn.disabled = true;
  fetch("api/auth/unlock", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token: token })
  })
    .then(function(r) {
      if (!r.ok) throw new Error("rejected");
      return r.json();
    })
    .then(function() { location.reload(); })
    .catch(function() {
      if (err) {
        err.textContent = "That token was not accepted.";
        err.style.display = "";
      }
      if (btn) btn.disabled = false;
      if (input) { input.value = ""; input.focus(); }
    });
}

export function initAuth() {
  var overlay = qs("#login-overlay");
  var btnConnect = qs("#btn-plex-connect");
  var btnRetry = qs("#btn-login-retry");
  var btnCancel = qs("#btn-pin-cancel");
  var btnGate = qs("#btn-gate-unlock");
  var gateInput = qs("#gate-token");

  // Check whether this client is allowed in at all, then whether Plex is
  // connected. Both answers come from the same call so a locked client never
  // fires a request that would be refused.
  fetch("api/auth/status")
    .then(function(r) { return r.json(); })
    .then(function(data) {
      if (data.locked) {
        if (overlay) overlay.classList.remove("hidden");
        showLoginStep("login-step-gate");
        if (gateInput) gateInput.focus();
        return;
      }
      if (data.authenticated) {
        // Already have a token — hide login, init app
        if (overlay) overlay.classList.add("hidden");
        init();
        return;
      }
      // Show login
      if (overlay) overlay.classList.remove("hidden");
      showLoginStep("login-step-connect");
    })
    .catch(function() {
      // Can't reach backend — show login anyway
      if (overlay) overlay.classList.remove("hidden");
      showLoginStep("login-step-connect");
    });

  // Access token
  if (btnGate) {
    btnGate.addEventListener("click", submitGateToken);
  }
  if (gateInput) {
    gateInput.addEventListener("keydown", function(e) {
      if (e.key === "Enter") submitGateToken();
    });
  }

  // Connect button
  if (btnConnect) {
    btnConnect.addEventListener("click", function() {
      startPinFlow();
    });
  }

  // Cancel button
  if (btnCancel) {
    btnCancel.addEventListener("click", function() {
      cancelPinFlow();
    });
  }

  // Retry button
  if (btnRetry) {
    btnRetry.addEventListener("click", function() {
      stopPinPolling();
      showLoginStep("login-step-connect");
    });
  }
}

function cancelPinFlow() {
  stopPinPolling();
  showLoginStep("login-step-connect");
}

function startPinFlow() {
  // Double-tap created two PINs and leaked the first interval, which
  // stopPinPolling() could never clear.
  if (authPollTimer) return;
  showLoginStep("login-step-pin");

  fetch("api/auth/pin", { method: "POST" })
    .then(function(r) { return r.json(); })
    .then(function(data) {
      if (data.code) {
        var codeEl = qs("#login-pin-code");
        if (codeEl) codeEl.textContent = data.code;
        authPinId = data.id;
        authPollCount = 0;
        // Start polling
        authPollTimer = setInterval(pollPinStatus, 2000);
      }
    })
    .catch(function(err) {
      showLoginError("Could not connect to Plex.tv. Is the server online?");
    });
}

var authPollInFlight = false;

function pollPinStatus() {
  if (!authPinId) return;
  // A slow plex.tv response (> the 2s interval) used to let two polls resolve
  // "done" and call init() twice.
  if (authPollInFlight) return;
  authPollInFlight = true;

  authPollCount++;
  if (authPollCount > MAX_PIN_POLLS) {
    authPollInFlight = false;
    stopPinPolling();
    showLoginError("PIN expired. Please try again.");
    return;
  }

  fetch("api/auth/pin/" + authPinId)
    .then(function(r) { return r.json(); })
    .then(function(data) {
      // Release the in-flight guard before branching: the terminal branches
      // return via stopPinPolling(), and a swallowed flag would kill polling
      // for good after a single slow response.
      authPollInFlight = false;
      if (data.status === "done") {
        stopPinPolling();
        var overlay = qs("#login-overlay");
        if (overlay) overlay.classList.add("hidden");
        init();
      } else if (data.status === "error") {
        stopPinPolling();
        showLoginError(data.error || "Authentication failed. Please try again.");
      }
      // "waiting" — keep polling
    })
    .catch(function() {
      // Backend error during poll — release the guard and keep trying
      authPollInFlight = false;
    });
}

function showLoginError(msg) {
  showLoginStep("login-step-error");
  var errEl = qs("#login-error-text");
  if (errEl) errEl.textContent = msg;
}
