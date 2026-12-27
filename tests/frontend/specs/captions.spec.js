// The caption look controls and the preview overlay: every option on screen
// and reachable, the preview the same picture the burn draws, and the request
// carrying the chosen options.
const { test, expect } = require("@playwright/test");
const { stubApi, MEASURE, openEditor } = require("./fixtures");

test.beforeEach(async ({ page }) => {
  await stubApi(page);
});

async function armCaptions(page) {
  // The CC pill exists only when the film has a subtitle file.
  await page.locator("#pill-captions").click();
  await expect(page.locator("#pill-captions")).toHaveClass(/on/);
}

test("options sheet: all caption controls visible, 44px, and take their own tap", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  await armCaptions(page);
  await page.locator("#pill-more").click();
  await expect(page.locator("#options-sheet")).toBeVisible();
  await expect(page.locator("#mob-opt-captions")).toBeVisible();

  // Four style tiles; the highlight colour belongs to karaoke only.
  await expect(page.locator(".cap-style-btn")).toHaveCount(4);
  await expect(page.locator("#cap-row-highlight")).toBeHidden();
  await page.locator('.cap-style-btn[data-style="karaoke"]').click();
  await expect(page.locator("#cap-row-highlight")).toBeVisible();
  await page.locator(".cap-hl-btn[data-hl='pink']").click();

  // The sample stage draws the karaoke sweep: finished (100%), half-swept
  // (50%) and unsung (0%) words. The base word is opaque text in the text
  // colour (v2.10.0's transparent gradient made karaoke black and unreadable);
  // the highlight copy is the ::after clipped to the sweep width.
  const stage = await page.evaluate(() => {
    const txt = document.getElementById("cap-stage-text");
    const el = document.getElementById("cap-stage-preview");
    const words = [...txt.querySelectorAll(".cap-word")];
    const after = (w) => getComputedStyle(w, "::after");
    return {
      stageH: document.getElementById("cap-stage").clientHeight,
      words: words.length,
      baseColour: words.map((w) => getComputedStyle(w).color),
      sweep: words.map((w) => w.style.getPropertyValue("--cap-sweep")),
      afterWidth: words.map((w) => after(w).width),
      afterColour: words.map((w) => after(w).color),
      afterContent: words.map((w) => after(w).content),
      overflow: el.scrollWidth - el.clientWidth,
      wordWidth: words.map((w) => Math.round(w.getBoundingClientRect().width)),
    };
  });
  expect(stage.stageH).toBeGreaterThan(60);
  expect(stage.words).toBeGreaterThan(1);
  expect(stage.baseColour).toEqual(["rgb(255, 255, 255)", "rgb(255, 255, 255)", "rgb(255, 255, 255)"]);
  expect(stage.sweep).toEqual(["100.0%", "50.0%", "0.0%"]);
  expect(stage.afterColour).toEqual(["rgb(255, 79, 195)", "rgb(255, 79, 195)", "rgb(255, 79, 195)"]);
  expect(Math.abs(parseFloat(stage.afterWidth[0]) - stage.wordWidth[0])).toBeLessThanOrEqual(1);
  expect(Math.abs(parseFloat(stage.afterWidth[1]) - stage.wordWidth[1] / 2)).toBeLessThanOrEqual(1);
  expect(parseFloat(stage.afterWidth[2])).toBe(0);
  expect(stage.afterContent[0]).toContain("SAMPLE");
  expect(stage.overflow).toBeLessThanOrEqual(0);
  // Motion row: three presets, and choosing one marks it.
  await expect(page.locator(".cap-motion-btn")).toHaveCount(6);
  await page.locator('.cap-motion-btn[data-motion="pop"]').click();
  await expect(page.locator('.cap-motion-btn[data-motion="pop"]')).toHaveClass(/active/);

  // Every visible control in the open sheet reaches 44x44 and wins its centre.
  expect(await page.evaluate(MEASURE)).toEqual([]);
});

test("preview overlay: chunked like the burn, sized and placed on the painted video", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  // No stream behind the stub: give the video an intrinsic size and a clock.
  await page.evaluate(() => {
    const vid = document.getElementById("preview-video");
    Object.defineProperty(vid, "videoWidth", { configurable: true, get: () => 1920 });
    Object.defineProperty(vid, "videoHeight", { configurable: true, get: () => 800 });
    vid.style.aspectRatio = "1920 / 800";
    vid.style.height = "auto";
    let t = 55.5;   // inside the first fixture line (55.043-58.297)
    Object.defineProperty(vid, "currentTime", { configurable: true, get: () => t, set: (v) => { t = v; } });
  });
  await armCaptions(page);
  await page.evaluate(async () => {
    const exp = await import("/static/js/export.js");
    exp.renderCaptionPreview();
  });

  const geo = await page.evaluate(() => {
    const v = document.getElementById("preview-video");
    const el = document.getElementById("cap-preview");
    const vr = v.getBoundingClientRect();
    const er = el.getBoundingClientRect();
    const cw = v.clientWidth, ch = v.clientHeight, vw = v.videoWidth, vh = v.videoHeight;
    let pw = cw, ph = ch;
    if (vw / vh > cw / ch) ph = cw * vh / vw; else pw = ch * vw / vh;
    return {
      text: document.getElementById("cap-preview-text").textContent,
      display: el.style.display,
      dx: Math.round(er.x - vr.x - (cw - pw) / 2),
      dy: Math.round(er.y - vr.y - (ch - ph) / 2),
      dw: Math.round(er.width - pw),
      dh: Math.round(er.height - ph),
      fontPx: parseFloat(getComputedStyle(el).fontSize),
      h: ch,
      classes: el.className,
    };
  });
  expect(geo.display).toBe("flex");
  // First 3-word chunk of "Mi-sung-Li is a rural village famous...", uppercased.
  expect(geo.text).toBe("MI-SUNG-LI IS A");
  expect(Math.abs(geo.dx)).toBeLessThanOrEqual(1);
  expect(Math.abs(geo.dy)).toBeLessThanOrEqual(1);
  expect(Math.abs(geo.dw)).toBeLessThanOrEqual(1);
  expect(Math.abs(geo.dh)).toBeLessThanOrEqual(1);
  // Font is the medium preset: 28/288 of the painted height (rounded to a px).
  expect(Math.abs(geo.fontPx - geo.h * 28 / 288)).toBeLessThanOrEqual(1);
  expect(geo.classes).toContain("cap-pos-bottom");

  // Every position preset lands where the burn puts it: MarginV out of 288
  // from the aligned edge, or dead centre for middle.
  for (const [pos, check] of [["bottom", "bottom"], ["lower", "lower"], ["middle", "middle"], ["top", "top"]]) {
    await page.evaluate((p) => window.setCaptionPosition(p), pos);
    await page.evaluate(async () => {
      const exp = await import("/static/js/export.js");
      exp.renderCaptionPreview();
    });
    const placed = await page.evaluate(() => {
      const el = document.getElementById("cap-preview");
      const txt = document.getElementById("cap-preview-text");
      const er = el.getBoundingClientRect();
      const tr = txt.getBoundingClientRect();
      return { offset: tr.top - er.top, bottomGap: er.bottom - tr.bottom,
               centreDelta: (tr.top + tr.bottom) / 2 - (er.top + er.bottom) / 2, h: er.height };
    });
    if (check === "middle") {
      expect(Math.abs(placed.centreDelta)).toBeLessThanOrEqual(2);
    } else if (check === "top") {
      expect(Math.abs(placed.offset - placed.h * 40 / 288)).toBeLessThanOrEqual(6);
    } else {
      const marginV = check === "lower" ? 110 : 60;
      // the text box bottom sits MarginV above the frame bottom; the gap is
      // that padding plus the line box's descender slack
      expect(placed.bottomGap).toBeGreaterThanOrEqual(placed.h * marginV / 288 - 2);
      expect(placed.bottomGap).toBeLessThanOrEqual(placed.h * marginV / 288 + 8);
    }
  }
});

test("preview keeps drawing captions while an edge rides the playhead", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  await page.evaluate(() => {
    const vid = document.getElementById("preview-video");
    Object.defineProperty(vid, "videoWidth", { configurable: true, get: () => 1920 });
    Object.defineProperty(vid, "videoHeight", { configurable: true, get: () => 800 });
    vid.style.aspectRatio = "1920 / 800";
    vid.style.height = "auto";
    let t = 0;
    window.__setT = (v) => { t = v; };
    Object.defineProperty(vid, "currentTime", { configurable: true, get: () => t, set: (v) => { t = v; } });
  });
  await armCaptions(page);
  const textAt = async (t) => {
    await page.evaluate(async (tt) => {
      window.__setT(tt);
      const exp = await import("/static/js/export.js");
      exp.renderCaptionPreview();
    }, t);
    return page.evaluate(() => {
      const el = document.getElementById("cap-preview");
      return el.style.display === "none" ? null : document.getElementById("cap-preview-text").textContent;
    });
  };

  // Mark Start only: the end rides the playhead, so there is no fixed range to
  // clip to — the caption at the playhead must still be drawn.
  await page.evaluate(async () => {
    const store = await import("/static/js/store.js");
    store.applySelection({ start: 56.0, end: 56.5, startPinned: true, endPinned: false, source: "marks" });
  });
  expect(await textAt(57.0)).toBe("FOR RICE");

  // Both edges fixed: inside the selection the preview is the export's own
  // timing (cue straddling 55.0 is clipped and re-paced), and seeking outside
  // it still shows the film's captions rather than hiding them.
  await page.evaluate(async () => {
    const store = await import("/static/js/store.js");
    store.applySelection({ start: 55.0, end: 58.0, startPinned: true, endPinned: true, source: "marks" });
  });
  expect(await textAt(55.9)).toBe("MI-SUNG-LI IS A");
  expect(await textAt(60.0)).toBe("TO BUY ANYTHING,");
});

test("motion presets animate the caption from its own start", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  await page.evaluate(() => {
    const vid = document.getElementById("preview-video");
    Object.defineProperty(vid, "videoWidth", { configurable: true, get: () => 1920 });
    Object.defineProperty(vid, "videoHeight", { configurable: true, get: () => 800 });
    vid.style.aspectRatio = "1920 / 800";
    vid.style.height = "auto";
    let t = 0;
    window.__setT = (v) => { t = v; };
    Object.defineProperty(vid, "currentTime", { configurable: true, get: () => t, set: (v) => { t = v; } });
  });
  await armCaptions(page);
  const chunks = await page.evaluate(async () => {
    const store = await import("/static/js/store.js");
    const cap = await import("/static/js/captions.js");
    return cap.chunkEntries(store.S.captionLines, 3).slice(0, 4)
      .map((c) => ({ start: c.start, end: c.end, words: c.words.join(" ") }));
  });
  // chunks[0] starts with nothing before it (the full pop); chunks[2] starts
  // where chunks[1] ended, so it gets the soft settle instead of a second pop.
  const fresh = chunks[0], cont = chunks[2];
  const at = async (t) => {
    await page.evaluate(async (tt) => {
      window.__setT(tt);
      const exp = await import("/static/js/export.js");
      exp.renderCaptionPreview();
    }, t);
    return page.evaluate(() => {
      const st = getComputedStyle(document.getElementById("cap-preview-text"));
      const m = st.transform && st.transform !== "none" ? st.transform : "none";
      return { transform: m, opacity: st.opacity };
    });
  };
  // scale() arrives as matrix(sx, 0, 0, sy, 0, 0): pop overshoots in HEIGHT
  // only, because a horizontal overshoot re-wraps the line in the burn.
  const scaleOf = (transform) => {
    if (transform === "none") return { x: 1, y: 1 };
    const n = transform.slice(7, -1).split(",").map(Number);
    return { x: n[0], y: n[3] };
  };
  await page.evaluate(() => window.setCaptionMotion("pop"));
  const open = scaleOf((await at(fresh.start)).transform);
  expect(open.x).toBeCloseTo(0.74, 2);
  expect(open.y).toBeCloseTo(0.74, 2);
  const peak = scaleOf((await at(fresh.start + 0.13)).transform);
  // a short line ("MI-SUNG-LI IS A" is 13.9 width units) pops both ways
  expect(peak.x).toBeCloseTo(1.16, 2);
  expect(peak.y).toBeCloseTo(1.16, 2);
  const settled = scaleOf((await at(fresh.start + 0.42)).transform);
  expect(settled.x).toBeCloseTo(1, 2);
  expect(settled.y).toBeCloseTo(1, 2);
  const soft = scaleOf((await at(cont.start)).transform);
  expect(soft.x).toBeCloseTo(0.92, 2);
  expect(soft.y).toBeCloseTo(0.92, 2);
  const softEnd = scaleOf((await at(cont.start + 0.15)).transform);
  expect(softEnd.x).toBeCloseTo(1, 2);
  expect(softEnd.y).toBeCloseTo(1, 2);

  await page.evaluate(() => window.setCaptionMotion("fade"));
  // eased: 0.65 exponent on the 280ms ramp, 1.6 on the 180ms out ramp
  expect(parseFloat((await at(fresh.start)).opacity)).toBeCloseTo(0, 2);
  expect(parseFloat((await at(fresh.start + 0.14)).opacity)).toBeCloseTo(0.64, 2);
  expect(parseFloat((await at(fresh.start + 0.35)).opacity)).toBeCloseTo(1, 2);
  // the out half: 90 ms before the chunk ends it is ~2/3 lit
  expect(parseFloat((await at(fresh.end - 0.09)).opacity)).toBeCloseTo(0.67, 2);

  // reveal is per word: word 0 is there at once, the rest are transparent until
  // their own start, and the line never scales.
  await page.evaluate(() => window.setCaptionMotion("reveal"));
  const wordsAt = async (t) => {
    await at(t);
    return page.evaluate(() =>
      [...document.querySelectorAll("#cap-preview-text .cap-mword")]
        .map((s) => parseFloat(getComputedStyle(s).opacity)));
  };
  const first = await wordsAt(fresh.start);
  expect(first.length).toBe(3);
  expect(first[0]).toBeCloseTo(1, 2);
  expect(first[1]).toBeCloseTo(0, 2);
  expect(first[2]).toBeCloseTo(0, 2);
  expect(Math.min(...(await wordsAt(fresh.end - 0.02)))).toBeGreaterThan(0.95);
  // the flash: a word lands in the accent colour and cools to the text colour
  const wordColour = (i) => page.evaluate((idx) => {
    const s = document.querySelectorAll("#cap-preview-text .cap-mword")[idx];
    return s ? getComputedStyle(s).color : "";
  }, i);
  await at(fresh.start + 0.02);
  expect(await wordColour(0)).toContain("255, 255, 0");
  await at(fresh.start + 0.8);
  expect(await wordColour(1)).toContain("255, 255, 255");

  // rise: the line starts below its resting spot and is there by 180 ms.
  // translateY arrives as matrix(a, b, c, d, e, f): f is the vertical offset.
  await page.evaluate(() => window.setCaptionMotion("rise"));
  const tyOf = (tf) => (tf === "none" ? 0 : Number(tf.slice(7, -1).split(",")[5]));
  await at(fresh.start);
  expect(tyOf(await page.evaluate(() =>
    getComputedStyle(document.getElementById("cap-preview-text")).transform)))
    .toBeGreaterThan(0.5);
  await at(fresh.start + 0.25);
  expect(tyOf(await page.evaluate(() =>
    getComputedStyle(document.getElementById("cap-preview-text")).transform)))
    .toBeCloseTo(0, 2);

  // glow: a blurred accent halo behind the line that fades out, and the line
  // itself eases in underneath it.
  await page.evaluate(() => window.setCaptionMotion("glow"));
  const filterAt = async (t) => {
    await at(t);
    return page.evaluate(() =>
      getComputedStyle(document.getElementById("cap-preview-text")).filter);
  };
  expect(await filterAt(fresh.start)).toContain("drop-shadow");
  expect(parseFloat((await at(fresh.start)).opacity)).toBeCloseTo(0, 2);
  expect(parseFloat((await at(fresh.start + 0.3)).opacity)).toBeCloseTo(1, 2);
  expect(await filterAt(fresh.start + 0.5)).not.toContain("drop-shadow");
});

test("motion plays on the sample stage so the choice is visible in the sheet", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  await armCaptions(page);
  await page.locator("#pill-more").click();
  await expect(page.locator("#mob-opt-captions")).toBeVisible();
  await page.locator('.cap-motion-btn[data-motion="pop"]').click();
  // Sample the stage text's scale across two full loop periods (1.22s each):
  // the loop must sweep the pop curve (well under 1 at the start, above 1.1
  // at the overshoot), not sit still. Two periods so a slow frame rate in a
  // loaded run cannot sample only the hold.
  const scales = await page.evaluate(() => new Promise((resolve) => {
    const txt = document.getElementById("cap-stage-text");
    const seen = [];
    const t0 = performance.now();
    const tick = () => {
      const tf = getComputedStyle(txt).transform;
      // matrix(sx, 0, 0, sy, 0, 0): pop overshoots in HEIGHT only
      const n = tf && tf !== "none" ? tf.slice(7, -1).split(",").map(Number) : [1, 0, 0, 1, 0, 0];
      seen.push({ x: n[0], y: n[3] });
      if (performance.now() - t0 < 2600) requestAnimationFrame(tick);
      else resolve(seen);
    };
    requestAnimationFrame(tick);
  }));
  // The eased pop leaves 0.74 within a frame or two (u**0.55), so a rAF sample
  // rarely catches the deep start: assert it dips below rest, and that the
  // overshoot clears 1.1, rather than pinning the trough. The exact curve is
  // pinned in "motion presets animate the caption from its own start".
  expect(Math.min(...scales.map((s) => s.x))).toBeLessThan(0.99);
  expect(Math.max(...scales.map((s) => s.y))).toBeGreaterThan(1.1);
  await page.locator('.cap-motion-btn[data-motion="fade"]').click();
  const opacities = await page.evaluate(() => new Promise((resolve) => {
    const txt = document.getElementById("cap-stage-text");
    const seen = [];
    const t0 = performance.now();
    const tick = () => {
      seen.push(parseFloat(getComputedStyle(txt).opacity));
      if (performance.now() - t0 < 2600) requestAnimationFrame(tick);
      else resolve(seen);
    };
    requestAnimationFrame(tick);
  }));
  // Eased too: the fade is already ~1/3 lit within a frame or two of the loop
  // restart, so rAF rarely catches it dark. Assert it dips and reaches full.
  expect(Math.min(...opacities)).toBeLessThan(0.4);
  expect(Math.max(...opacities)).toBeGreaterThan(0.95);
});

test("export posts the caption options it shows", async ({ page }) => {
  let posted = null;
  await page.route("**/api/clip", (route) => {
    posted = JSON.parse(route.request().postData() || "{}");
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ filename: "x.mp4" }) });
  });
  await page.route("**/api/clip/status/**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ done: true, progress: 1 }) })
  );
  await page.route("**/api/download/**", (route) =>
    route.fulfill({ status: 200, contentType: "video/mp4", body: "not-a-real-clip" })
  );
  await page.route("**/api/clips", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ clips: [] }) })
  );

  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  await armCaptions(page);
  await page.evaluate(async () => {
    const store = await import("/static/js/store.js");
    store.applySelection({ start: 12.5, end: 27.5, startPinned: true, endPinned: true, source: "marks" });
  });
  await page.evaluate(() => {
    window.setCaptionStyle("karaoke");
    window.setCaptionHighlight("green");
    window.setCaptionWords(2);
    window.setCaptionMotion("pop");
    window.setCaptionPosition("top");
  });
  await page.locator("#mob-btn-download").click();
  await expect(page.locator("#mob-clip-status")).toContainText("Downloaded", { timeout: 8000 });

  expect(posted.captions).toBe(true);
  expect(posted.words_per_chunk).toBe(2);
  expect(posted.caption_style).toBe("karaoke");
  expect(posted.caption_highlight).toBe("green");
  expect(posted.caption_motion).toBe("pop");
  expect(posted.caption_position).toBe("top");
});
