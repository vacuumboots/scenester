// Cross-engine probe against the live build (tunnel on 18099).
const { chromium, webkit } = require("playwright");
const fs = require("fs");

(async () => {
  const out = {};
  for (const [name, engine] of [["chromium", chromium], ["webkit", webkit]]) {
    const browser = await engine.launch();
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.goto("http://127.0.0.1:18099/");
    await page.waitForSelector("#library-grid .card", { timeout: 120000 });
    await page.evaluate(() => window.selectItem(62272));
    await page.waitForFunction(() => { const v = document.getElementById("preview-video"); return v && v.readyState >= 1 && v.videoWidth > 0; }, null, { timeout: 90000 });
    await page.waitForFunction(async () => { const s = await import("/static/js/store.js"); return (s.S.captionLines || []).length > 100; }, null, { timeout: 60000 });
    if (!(await page.evaluate(() => document.getElementById("pill-captions").classList.contains("on")))) {
      await page.click("#pill-captions");
    }
    await page.evaluate(async () => { const m = await import("/static/js/store.js"); m.applySelection({ start: 221.0, end: 236.5, startPinned: true, endPinned: true, source: "marks" }); });
    await page.evaluate(() => { window.setCaptionStyle("karaoke"); window.setCaptionHighlight("yellow"); window.setCaptionMotion("none"); window.setCaptionPosition("bottom"); });
    await page.evaluate(() => { document.getElementById("preview-video").currentTime = 222.15; });
    await page.waitForFunction(() => document.getElementById("cap-preview-text").textContent.includes("LADY"), null, { timeout: 30000 });
    await page.waitForTimeout(700);
    out[name] = out[name] || {};
    out[name].overlay = await page.evaluate(() => {
      const el = document.getElementById("cap-preview");
      const txt = document.getElementById("cap-preview-text");
      const words = [...txt.querySelectorAll(".cap-word")];
      const r = el.getBoundingClientRect(), tr = txt.getBoundingClientRect();
      return {
        cls: el.className,
        text: txt.textContent,
        wordCount: words.length,
        firstWordHtml: words.length ? words[0].outerHTML.slice(0, 200) : null,
        wordStyles: words.map((w) => ({ color: getComputedStyle(w).color, fill: getComputedStyle(w).webkitTextFillColor, bg: getComputedStyle(w).backgroundImage.slice(0, 60), clip: getComputedStyle(w).backgroundClip })),
        justify: getComputedStyle(el).justifyContent, padB: getComputedStyle(el).paddingBottom, padT: getComputedStyle(el).paddingTop,
        textTopInFrame: Math.round(tr.top - r.top), textBottomGap: Math.round(r.bottom - tr.bottom), frameH: Math.round(r.height),
      };
    });
    // stage positions
    await page.evaluate(() => window.openOptionsSheet());
    await page.waitForTimeout(500);
    out[name].stagePositions = {};
    for (const pos of ["bottom", "lower", "middle", "top"]) {
      await page.evaluate((p) => window.setCaptionPosition(p), pos);
      await page.waitForTimeout(150);
      out[name].stagePositions[pos] = await page.evaluate(() => {
        const layer = document.getElementById("cap-stage-preview");
        const txt = document.getElementById("cap-stage-text");
        const lr = layer.getBoundingClientRect(), tr = txt.getBoundingClientRect();
        return { cls: layer.className, justify: getComputedStyle(layer).justifyContent, padT: getComputedStyle(layer).paddingTop, padB: getComputedStyle(layer).paddingBottom,
                 textTop: Math.round(tr.top - lr.top), bottomGap: Math.round(lr.bottom - tr.bottom), layerH: Math.round(lr.height) };
      });
    }
    await page.evaluate(() => window.setCaptionPosition("bottom"));
    await page.waitForTimeout(200);
    await page.locator("#options-sheet").screenshot({ path: `/Users/administrator/.hermes/cache/scratch/cap-verify/20-${name}-sheet.png` });
    await page.evaluate(() => window.closeOptionsSheet && window.closeOptionsSheet());
    await page.waitForTimeout(300);
    await page.screenshot({ path: `/Users/administrator/.hermes/cache/scratch/cap-verify/20-${name}-overlay.png` });
    out[name].errors = errors;
    await browser.close();
  }
  fs.writeFileSync("/Users/administrator/.hermes/cache/scratch/cap-verify/20-probe.json", JSON.stringify(out, null, 1));
  console.log(JSON.stringify(out, null, 1).slice(0, 6000));
})();
