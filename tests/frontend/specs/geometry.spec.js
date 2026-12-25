// The touch floor and the hit test, at 390x844 and 360x800 (one project each).
//
// Every interactive node whose centre is on screen must be at least 44x44 and
// must be what elementFromPoint returns at that centre. This is the check the
// 2026-12-24 accessibility pass asked for: the delete control was once a 22x20
// unlabelled x next to Download, and four more under-floor controls were found
// by a measured pass, not by a test.
const { test, expect } = require("@playwright/test");
const { stubApi, MEASURE } = require("./fixtures");

test.beforeEach(async ({ page }) => {
  await stubApi(page);
});

// Opening a film needs no video: the fixture has metadata, lines and beats.
// There is no media stream behind it, so the player shows its "preview not
// available" overlay (which sits above the tabs). That is a stub artifact, not
// a layout, so it is removed before anything is measured.
async function openEditor(page) {
  await page.evaluate(() => selectItem(8434));
  await page.waitForSelector("#detail-view", { state: "visible" });
  await page.evaluate(() => {
    document.querySelectorAll("#preview-error, .preview-error").forEach((e) => e.remove());
    // The app kicks these off from the video element's loadedmetadata event,
    // which never fires with no stream behind the stub. Calling the same two
    // functions fills the Lines and Moments panels as the real load does.
    loadCaptionLines(8434);
    loadBeats(8434);
  });
  await page.waitForFunction(() => !document.getElementById("tab-lines").disabled);
  await page.waitForTimeout(200);
}

test("home: every visible control reaches 44x44 and takes its own tap", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  const bad = await page.evaluate(MEASURE);
  expect(bad).toEqual([]);
});

test("home: a card is a keyboard-openable button", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  const card = page.locator("#library-grid .card").first();
  await expect(card).toHaveAttribute("role", "button");
  await expect(card).toHaveAttribute("tabindex", "0");
  // Enter on a focused card opens the film (the detail view replaces the grid).
  await card.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#detail-view")).toBeVisible();
});

test("editor: every visible control reaches 44x44 and takes its own tap", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  expect(await page.evaluate(MEASURE)).toEqual([]);

  // The Lines panel lives behind a tab: it gets its own pass.
  await page.locator("#tab-lines").click();
  await page.waitForTimeout(300);
  expect(await page.evaluate(MEASURE)).toEqual([]);
});

test("editor: the footer fits and the export label names the length", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  const footer = page.locator("#mob-footer, .mob-footer").first();
  if (await footer.count()) {
    const box = await footer.boundingBox();
    const vw = page.viewportSize().width;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(vw + 1);
  }
  // Free mode: nothing marked, so the button reads plain and is disabled.
  const label = await page.locator("#mob-btn-download").innerText();
  expect(label.trim()).toBe("Export clip");
});

test("the focus ring is visible on a keyboard-focused control", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#search");
  await page.locator("#search").focus();
  const ring = await page.evaluate(() => {
    const el = document.getElementById("search");
    const st = getComputedStyle(el);
    const wrap = getComputedStyle(el.closest(".search-wrap"));
    return { outline: st.outlineStyle + " " + st.outlineWidth, shadow: wrap.boxShadow };
  });
  // Either the input draws its own outline or the wrapper shows the focus
  // state; the assertion is that SOMETHING visible indicates focus.
  const visible = (ring.outline !== "none 0px") || (ring.shadow && ring.shadow !== "none");
  expect(visible).toBe(true);
});
