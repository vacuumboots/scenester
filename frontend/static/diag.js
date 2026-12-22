/* Tap-timing overlay — loaded ONLY when the page is opened with ?diag=1.
 *
 * Built to answer one question on a phone: when a tap feels like it takes
 * seconds, where do the seconds go?
 *
 * It records what the browser already measures:
 *   - Event Timing entries (pointerdown / touchstart / touchend / click):
 *     startTime, processingStart and processingEnd give "input -> handler",
 *     "handler", and "-> paint" (duration is measured to the next paint).
 *   - longtask entries: main-thread tasks over 50ms, with their start times.
 *   - the tap's target (which control was hit) from capture listeners.
 *   - viewport resizes (visualViewport + window), because the on-screen
 *     keyboard resizes the page and a resize re-lays out everything.
 *
 * Keep this file CHEAP: everything here runs while the thing being measured is
 * running, and a diagnostic that touches the layout on every event measures
 * itself. Counts are cached and refreshed on a timer; the text block is
 * re-rendered at most once per frame.
 *
 * Not part of the app: nothing runs unless the query param is present. Delete
 * this file and its loader in index.html when the phone question is answered.
 */
(function () {
  "use strict";

  var WANTED = ["pointerdown", "click", "touchstart", "touchend", "keydown", "input", "focus"];
  var MAX_EVENTS = 6;
  var MAX_LONGTASKS = 8;
  var events = [];
  var longTasks = [];
  var targets = [];   // {kind, at, target}
  var resizes = [];   // {at, h, vv}
  var frames = [];    // {at, raf1, raf2}
  var stats = { cards: 0, elements: 0, main: 0 };

  function ms(n) { return Math.round(n); }

  function describe(el) {
    if (!el) return "?";
    if (el === document.body) return "body";
    var s = el.tagName.toLowerCase();
    if (el.id) s += "#" + el.id;
    if (el.className && typeof el.className === "string") {
      s += "." + el.className.split(/\s+/).slice(0, 2).join(".");
    }
    return s;
  }

  // ── Overlay ──────────────────────────────────────────────────────────
  var el = document.createElement("div");
  el.id = "diag-overlay";
  el.style.cssText = [
    "position:fixed", "left:0", "right:0", "bottom:0", "z-index:100000",
    "max-height:56vh", "overflow:auto", "padding:8px 10px",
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

  // ── Observers ────────────────────────────────────────────────────────
  try {
    new PerformanceObserver(function (list) {
      list.getEntries().forEach(function (e) {
        if (WANTED.indexOf(e.name) === -1) return;
        events.push({
          name: e.name, start: e.startTime, ps: e.processingStart,
          pe: e.processingEnd, dur: e.duration
        });
        if (events.length > MAX_EVENTS) events.shift();
        schedule();
      });
    }).observe({ type: "event", buffered: true, durationThreshold: 16 });
  } catch (err) { /* Event Timing unavailable */ }

  try {
    new PerformanceObserver(function (list) {
      list.getEntries().forEach(function (e) {
        longTasks.push({ start: e.startTime, dur: e.duration });
        if (longTasks.length > MAX_LONGTASKS) longTasks.shift();
        schedule();
      });
    }).observe({ type: "longtask", buffered: true });
  } catch (err) { /* longtask unavailable */ }

  // Long animation frames decompose a long task into script, render and
  // style+layout, which is exactly the split we are missing.
  var loaf = [];
  try {
    new PerformanceObserver(function (list) {
      list.getEntries().forEach(function (e) {
        var scripts = [];
        (e.scripts || []).forEach(function (sc) {
          scripts.push((sc.name || sc.invoker || "?") +
            (sc.sourceFunctionName ? ":" + sc.sourceFunctionName : "") +
            " " + ms(sc.duration) + "ms" +
            (sc.forcedStyleAndLayoutDuration ? " (forced layout " + ms(sc.forcedStyleAndLayoutDuration) + "ms)" : ""));
        });
        loaf.push({
          start: e.startTime, dur: e.duration, renderStart: e.renderStart,
          styleStart: e.styleAndLayoutStart, blocking: e.blockingDuration, scripts: scripts
        });
        if (loaf.length > 6) loaf.shift();
        schedule();
      });
    }).observe({ type: "long-animation-frame", buffered: true });
  } catch (err) { /* long-animation-frame unavailable */ }

  // Which control was hit.
  ["pointerdown", "click", "focus"].forEach(function (kind) {
    document.addEventListener(kind, function (ev) {
      targets.push({ kind: kind, at: performance.now(), target: describe(ev.target) });
      if (targets.length > MAX_EVENTS * 2) targets.shift();
      schedule();
    }, true);
  });

  // The on-screen keyboard is the one thing a tap can do that re-lays out the
  // whole page: log both the visual viewport and the window resizing.
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", function () {
      resizes.push({ at: performance.now(), h: window.visualViewport.height, vv: true });
      if (resizes.length > 8) resizes.shift();
      schedule();
    });
  }
  window.addEventListener("resize", function () {
    resizes.push({ at: performance.now(), h: window.innerHeight, vv: false });
    if (resizes.length > 8) resizes.shift();
    schedule();
  });

  // Two animation frames after the pointer lands: the main-thread half.
  document.addEventListener("pointerdown", function () {
    var t0 = performance.now();
    requestAnimationFrame(function () {
      var t1 = performance.now();
      requestAnimationFrame(function () {
        frames.push({ at: t0, raf1: t1 - t0, raf2: performance.now() - t0 });
        if (frames.length > MAX_EVENTS) frames.shift();
        schedule();
      });
    });
  }, true);

  // ── Bisect run (synthetic, once, ~6s after load) ─────────────────────
  // Same trick as the probes: time a DOM change plus a forced layout (style +
  // layout, synchronous), then a frame, then a task queued inside that frame
  // (which runs after the frame's style/layout/paint recording).
  // Each step mimics one piece of a real tap on the filter button:
  //   B1 focus the button (no click)
  //   B2 button.click() -> the real handler, sheet opens
  //   B3 sheet.hidden = false directly (no handler, no focus)
  //   B4 button.click() with the grid display:none (is the grid the weight?)
  var bisect = [];
  var bSteps = [];
  var bRunning = false;
  var st0 = 0, st1 = 0;

  function bTimed(label, fn) {
    return function () {
      var t0 = performance.now();
      try { fn(); } catch (err) { bisect.push(label + ": THREW " + err); runB(); return; }
      var main = document.getElementById("main");
      var h = main ? main.scrollHeight : 0;
      var lay = performance.now() - t0;
      requestAnimationFrame(function () {
        var frame = performance.now() - t0;
        setTimeout(function () {
          var done = performance.now() - t0;
          bisect.push(label + ": layout " + ms(lay) + "ms, frame " + ms(frame) +
            "ms, frame done " + ms(done) + "ms" + (h ? " (main " + h + "px)" : ""));
          schedule();
          runB();
        }, 0);
      });
    };
  }

  function runB() {
    var fn = bSteps.shift();
    if (fn) fn(); else {
      bRunning = false;
      schedule();
      setTimeout(startRepaint, 400);
    }
  }

  function startBisect() {
    if (bRunning) return;
    var btn = document.getElementById("btn-filter");
    var sheet = document.getElementById("lib-sheet");
    var grid = document.getElementById("library-grid");
    if (!btn || !sheet || !grid) return;
    var total = (window.state && state.items && state.items.length) || 0;
    if (total && grid.children.length < total) { setTimeout(startBisect, 250); return; }
    bRunning = true;
    st0 = (document.getElementById("main") || {}).scrollTop || 0;
    st1 = st0;
    var search = document.getElementById("search");
    bSteps = [
      bTimed("B1 FIRST focus [" + VARIANT + "] scrollTop " + st0 + "->" + st1, function () {
        var m = document.getElementById("main");
        try {
          if (VARIANT === "btnns") btn.focus({ preventScroll: true });
          else if (VARIANT === "inp") { if (search) search.focus(); }
          else if (VARIANT === "inpns") { if (search) search.focus({ preventScroll: true }); }
          else btn.focus();
        } catch (e) {}
        st1 = m ? m.scrollTop : -1;
      }),
      bTimed("B2 SECOND focus: search input", function () {
        try { btn.blur(); } catch (e) {}
        if (search) search.focus();
      }),
      bTimed("B3 blur search", function () { if (search) search.blur(); }),
      bTimed("B4 button.click() [grid shown]", function () { btn.click(); }),
      bTimed("B5 close sheet", function () { if (typeof closeLibrarySheet === "function") closeLibrarySheet(); }),
      bTimed("B6 sheet.hidden=false direct", function () { sheet.hidden = false; }),
      bTimed("B7 close sheet", function () { sheet.hidden = true; }),
      bTimed("B8 grid display:none", function () { grid.style.display = "none"; }),
      bTimed("B9 button.click() [grid hidden]", function () { btn.click(); }),
      bTimed("B10 close sheet", function () { if (typeof closeLibrarySheet === "function") closeLibrarySheet(); })
    ];
    runB();
  }

  function builds() {
    var out = [];
    Array.prototype.forEach.call(document.querySelectorAll("link[href*='style.css'],script[src*='app.js'],script[src*='mobile.js']"), function (n) {
      var v = (n.href || n.src || "").split("?")[1];
      out.push((n.href ? "css " : (n.src.indexOf("app.js") >= 0 ? "app " : "mob ")) + (v || "?"));
    });
    return out.join(", ");
  }

  // ── Repaint run: is ANY full-grid repaint the expensive thing? ───────
  // If repainting the grid costs ~5s on its own, the first focus is only the
  // trigger and the fix is to make the grid cheaper to repaint (fewer nodes).
  var repaint = [];
  var rSteps = [];

  function rTimed(label, fn) {
    return function () {
      var t0 = performance.now();
      try { fn(); } catch (err) { repaint.push(label + ": THREW " + err); runR(); return; }
      var main = document.getElementById("main");
      var h = main ? main.scrollHeight : 0;
      var lay = performance.now() - t0;
      requestAnimationFrame(function () {
        var frame = performance.now() - t0;
        setTimeout(function () {
          var done = performance.now() - t0;
          repaint.push(label + ": layout " + ms(lay) + "ms, frame " + ms(frame) +
            "ms, frame done " + ms(done) + "ms" + (h ? " (main " + h + "px)" : ""));
          schedule();
          runR();
        }, 0);
      });
    };
  }

  function runR() {
    var fn = rSteps.shift();
    if (fn) fn(); else schedule();
  }

  var rStyle = null;
  function styleSheet(css) {
    if (!rStyle) {
      rStyle = document.createElement("style");
      document.head.appendChild(rStyle);
    }
    rStyle.textContent = css || "";
  }

  function startRepaint() {
    var total = (window.state && state.items && state.items.length) || 0;
    var grid = document.getElementById("library-grid");
    if (!grid || (total && grid.children.length < total)) { setTimeout(startRepaint, 250); return; }
    grid.style.display = "";   // BISECT leaves the grid hidden; put it back
    rSteps = [
      rTimed("R1 paint all cards (poster background)", function () {
        styleSheet("#library-grid .card-poster{background:#010203}");
      }),
      rTimed("R2 paint them back", function () { styleSheet(""); }),
      rTimed("R3 restyle all cards (outline transparent)", function () {
        styleSheet("#library-grid .card{outline:1px solid transparent}");
      }),
      rTimed("R4 restyle back", function () { styleSheet(""); }),
      rTimed("R5 hide grid", function () { grid.style.display = "none"; }),
      rTimed("R6 show grid", function () { grid.style.display = ""; })
    ];
    runR();
  }

  // ── Cached page stats (never inside an event handler) ────────────────
  function readStats() {
    var main = document.getElementById("main");
    stats = {
      cards: document.querySelectorAll("#library-grid .card").length,
      elements: document.querySelectorAll("*").length,
      main: main ? main.scrollHeight : 0
    };
  }

  // ── Report ───────────────────────────────────────────────────────────
  function report() {
    var lines = [];
    lines.push("TAP DIAG 8" + (NOROWS ? " [norows]" : "") + (NOCV ? " [nocv]" : "") + " f=" + VARIANT + " — wait ~20s, then Copy report");
    lines.push("page: " + stats.cards + " cards, " + stats.elements + " elements, main " +
      stats.main + "px, dpr " + (window.devicePixelRatio || 1).toFixed(2) +
      ", cores " + (navigator.hardwareConcurrency || "?") + ", now " + ms(performance.now()) + "ms");
    lines.push("build: " + builds());
    lines.push("");
    lines.push("TAPS (input -> handler | handler | -> paint | total)");
    if (!events.length) lines.push("  (none)");
    for (var i = events.length - 1; i >= 0; i--) {
      var e = events[i];
      lines.push("  " + e.name + " @" + ms(e.start) + "  " + ms(e.ps - e.start) + "ms | " +
        ms(e.pe - e.ps) + "ms | " + ms(Math.max(0, e.dur - (e.pe - e.start))) + "ms | " + ms(e.dur) + "ms");
    }
    lines.push("");
    lines.push("TARGETS (kind @ listener time | element)");
    if (!targets.length) lines.push("  (none)");
    for (var t = targets.length - 1; t >= 0; t--) {
      lines.push("  " + targets[t].kind + " @" + ms(targets[t].at) + " | " + targets[t].target);
    }
    lines.push("");
    lines.push("FRAMES (pointerdown -> 1st rAF | 2nd rAF)");
    if (!frames.length) lines.push("  (none)");
    for (var f = frames.length - 1; f >= 0; f--) {
      lines.push("  @" + ms(frames[f].at) + "  " + ms(frames[f].raf1) + "ms | " + ms(frames[f].raf2) + "ms");
    }
    lines.push("");
    lines.push("RESIZES (viewport height changes)");
    if (!resizes.length) lines.push("  (none)");
    for (var r = resizes.length - 1; r >= 0; r--) {
      lines.push("  @" + ms(resizes[r].at) + "  " + (resizes[r].vv ? "visual" : "window") +
        " h=" + ms(resizes[r].h));
    }
    lines.push("");
    lines.push("LONG TASKS (start | duration)");
    if (!longTasks.length) lines.push("  (none)");
    for (var k = longTasks.length - 1; k >= 0; k--) {
      lines.push("  @" + ms(longTasks[k].start) + " | " + ms(longTasks[k].dur) + "ms");
    }
    lines.push("");
    lines.push("BISECT (synthetic, run once after load)");
    if (!bisect.length) lines.push("  (not run yet)");
    for (var b = 0; b < bisect.length; b++) lines.push("  " + bisect[b]);
    lines.push("");
    lines.push("LOAF (long animation frames: start | total | script | render [style+layout])");
    if (!loaf.length) lines.push("  (none)");
    for (var L = loaf.length - 1; L >= 0; L--) {
      var e2 = loaf[L];
      var sy = Math.max(0, e2.renderStart - e2.start);
      var rd = Math.max(0, e2.dur - sy);
      var sl = e2.styleStart ? Math.max(0, e2.dur - (e2.styleStart - e2.start)) : 0;
      lines.push("  @" + ms(e2.start) + " | " + ms(e2.dur) + "ms | script " + ms(sy) +
        "ms | render " + ms(rd) + "ms (style+layout " + ms(sl) + "ms)");
      for (var q2 = 0; q2 < e2.scripts.length; q2++) lines.push("      " + e2.scripts[q2]);
    }
    lines.push("");
    lines.push("REPAINT (synthetic, after BISECT)");
    if (!repaint.length) lines.push("  (not run yet)");
    for (var q = 0; q < repaint.length; q++) lines.push("  " + repaint[q]);
    return lines.join("\n");
  }

  // At most one text update per frame, and never from inside a tap handler.
  var scheduled = false;
  function schedule() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(function () {
      scheduled = false;
      out.textContent = report();
    });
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
    events = []; longTasks = []; frames = []; targets = []; resizes = [];
    schedule();
  });

  var NOROWS = location.search.indexOf("norows=1") !== -1;
  var FM = location.search.match(/[?&]f=([a-z]+)/);
  var VARIANT = FM ? FM[1] : "btn";
  var NOCV = location.search.indexOf("nocv=1") !== -1;

  function mount() {
    if (!document.body) { setTimeout(mount, 50); return; }
    if (NOROWS) {
      // Same page, small DOM: the first-focus cost with and without the grid.
      // A stylesheet rule, because the app itself resets style.display = ""
      // in a couple of places while it loads.
      var st = document.createElement("style");
      st.textContent = "#library-grid{display:none!important}";
      document.head.appendChild(st);
    }
    if (NOCV) {
      // Is content-visibility: auto on the 2,119 cards what makes the first
      // focus expensive? Same page without it.
      var st2 = document.createElement("style");
      st2.textContent = "#library-grid .card{content-visibility:visible!important}";
      document.head.appendChild(st2);
    }
    document.body.appendChild(el);
    readStats();
    setInterval(readStats, 2000);
    schedule();
    setTimeout(startBisect, 6000);
  }
  mount();
})();
