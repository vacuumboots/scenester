/* Tap-timing overlay — loaded ONLY when the page is opened with ?diag=1.
 *
 * Built to answer one question on a phone: when a tap feels like it takes
 * seconds, is the wait before the handler runs (main thread busy), inside the
 * handler, or between the handler and the next paint (compositor/raster)?
 *
 * It records two things the browser already measures and shows them raw:
 *   - Event Timing entries (pointerdown / click): startTime, processingStart
 *     and processingEnd give "input -> handler", "handler", and "-> paint"
 *     (duration is measured to the next paint, rounded to 8ms).
 *   - longtask entries: main-thread tasks over 50ms, with their start times,
 *     so a stall can be matched to a tap.
 * It also times two animation frames after each pointerdown, which is the
 * main-thread half of the latency without any paint cost.
 *
 * Not part of the app: no globals leaked outside this closure, nothing runs
 * unless the query param is present. Delete this file and its loader in
 * index.html when the phone question is answered.
 */
(function () {
  "use strict";

  var WANTED = ["pointerdown", "click", "touchstart", "touchend", "keydown", "input", "focus"];
  var MAX_EVENTS = 8;
  var MAX_LONGTASKS = 12;
  var events = [];
  var longTasks = [];
  var frames = [];   // {at, raf1, raf2}

  function ms(n) { return Math.round(n); }

  // ── Overlay ──────────────────────────────────────────────────────────
  var el = document.createElement("div");
  el.id = "diag-overlay";
  el.style.cssText = [
    "position:fixed", "left:0", "right:0", "bottom:0", "z-index:100000",
    "max-height:52vh", "overflow:auto", "padding:8px 10px",
    "background:rgba(8,8,10,0.96)", "color:#e8eaec",
    "font:11px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace",
    "white-space:pre-wrap", "border-top:2px solid #f5c542"
  ].join(";");

  var out = document.createElement("div");
  el.appendChild(out);

  var bar = document.createElement("div");
  bar.style.cssText = "display:flex;gap:8px;margin-top:6px";
  var btnCopy = document.createElement("button");
  btnCopy.type = "button";
  btnCopy.textContent = "Copy report";
  btnCopy.style.cssText = "flex:1;padding:10px;font:inherit;background:#2b2e31;color:inherit;border:1px solid #444;border-radius:6px";
  var btnClear = document.createElement("button");
  btnClear.type = "button";
  btnClear.textContent = "Clear";
  btnClear.style.cssText = "padding:10px 14px;font:inherit;background:#2b2e31;color:inherit;border:1px solid #444;border-radius:6px";
  bar.appendChild(btnCopy);
  bar.appendChild(btnClear);
  el.appendChild(bar);

  // ── Observations ─────────────────────────────────────────────────────
  try {
    new PerformanceObserver(function (list) {
      list.getEntries().forEach(function (e) {
        // Hover churn from the poster grid would fill the list: keep the
        // events a tap actually produces.
        if (WANTED.indexOf(e.name) === -1) return;
        events.push({
          name: e.name,
          start: e.startTime,
          ps: e.processingStart,
          pe: e.processingEnd,
          dur: e.duration
        });
        if (events.length > MAX_EVENTS) events.shift();
        render();
      });
    }).observe({ type: "event", buffered: true, durationThreshold: 16 });
  } catch (err) { /* Event Timing unavailable: frames + longtasks still work */ }

  try {
    new PerformanceObserver(function (list) {
      list.getEntries().forEach(function (e) {
        longTasks.push({ start: e.startTime, dur: e.duration });
        if (longTasks.length > MAX_LONGTASKS) longTasks.shift();
        render();
      });
    }).observe({ type: "longtask", buffered: true });
  } catch (err) { /* longtask unavailable */ }

  // Two frames after the pointer lands: the main-thread half of the latency.
  document.addEventListener("pointerdown", function () {
    var t0 = performance.now();
    requestAnimationFrame(function () {
      var t1 = performance.now();
      requestAnimationFrame(function () {
        frames.push({ at: t0, raf1: t1 - t0, raf2: performance.now() - t0 });
        if (frames.length > MAX_EVENTS) frames.shift();
        render();
      });
    });
  }, true);

  // ── Report ───────────────────────────────────────────────────────────
  function report() {
    var lines = [];
    lines.push("TAP DIAG — tap Settings / Dialogue / the search box, then Copy");
    lines.push("page: " + document.querySelectorAll("#library-grid .card").length +
      " cards, " + document.querySelectorAll("*").length + " elements, dpr " +
      (window.devicePixelRatio || 1) + ", cores " +
      (navigator.hardwareConcurrency || "?") + ", mem " +
      (navigator.deviceMemory || "?") + ", now " + ms(performance.now()) + "ms");
    lines.push("");
    lines.push("TAPS (input -> handler | handler | -> paint | total)");
    if (!events.length) lines.push("  (none recorded yet)");
    for (var i = events.length - 1; i >= 0; i--) {
      var e = events[i];
      lines.push("  " + e.name + " @" + ms(e.start) +
        "  " + ms(e.ps - e.start) + "ms | " + ms(e.pe - e.ps) + "ms | " +
        ms(Math.max(0, e.dur - (e.pe - e.start))) + "ms | " + ms(e.dur) + "ms");
    }
    lines.push("");
    lines.push("FRAMES (pointerdown -> 1st rAF | 2nd rAF)");
    if (!frames.length) lines.push("  (none)");
    for (var f = frames.length - 1; f >= 0; f--) {
      lines.push("  @" + ms(frames[f].at) + "  " + ms(frames[f].raf1) + "ms | " + ms(frames[f].raf2) + "ms");
    }
    lines.push("");
    lines.push("LONG TASKS (start | duration)");
    if (!longTasks.length) lines.push("  (none)");
    for (var k = longTasks.length - 1; k >= 0; k--) {
      lines.push("  @" + ms(longTasks[k].start) + " | " + ms(longTasks[k].dur) + "ms");
    }
    return lines.join("\n");
  }

  function render() {
    // Keep the buttons usable: render only the text block.
    out.textContent = report();
  }

  btnCopy.addEventListener("click", function () {
    var text = report();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        btnCopy.textContent = "Copied";
        setTimeout(function () { btnCopy.textContent = "Copy report"; }, 1500);
      }, function () { window.prompt("Copy this:", text); });
    } else {
      window.prompt("Copy this:", text);
    }
  });

  btnClear.addEventListener("click", function () {
    events = []; longTasks = []; frames = [];
    render();
  });

  function mount() {
    if (!document.body) { setTimeout(mount, 50); return; }
    document.body.appendChild(el);
    render();
  }
  mount();
})();
