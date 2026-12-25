// Keyboard traversal of the library and the mark/fine-tune editor, and the
// documented map in docs/KEYBOARD.md, proved by pressing the keys.
//
// The player has no stream behind these fixtures, so the two keys that read the
// playhead (I and O) need a currentTime: the video element's own property is
// stubbed for the test, which is the only stand-in in this file.
const { test, expect } = require("@playwright/test");
const { stubApi, openEditor } = require("./fixtures");

test.beforeEach(async ({ page }) => {
  await stubApi(page);
});

test("focus: opening a film parks focus on Back, Escape returns it to the card", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  const card = page.locator("#library-grid .card").first();
  const id = await card.getAttribute("data-id");
  await card.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#detail-view")).toBeVisible();
  await expect(page.locator("#detail-back")).toBeFocused();

  await page.keyboard.press("Escape");
  await expect(page.locator("#detail-view")).toBeHidden();
  await expect(page.locator(`#library-grid .card[data-id="${id}"]`)).toBeFocused();
});

test("tabs: Left/Right move and activate, and do not nudge the selection", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  const before = await page.evaluate(() => window._sliderStart);

  await page.locator("#tab-beats").focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#tab-lines")).toBeFocused();
  await expect(page.locator("#tab-lines")).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("#mob-lines")).toBeVisible();
  // The arrow belonged to the tab row, so the start edge did not move.
  expect(await page.evaluate(() => window._sliderStart)).toBe(before);

  await page.keyboard.press("ArrowLeft");
  await expect(page.locator("#tab-beats")).toBeFocused();
  await expect(page.locator("#tab-beats")).toHaveAttribute("aria-selected", "true");
});

test("clip by keyboard only: I and O mark, arrows nudge, the label names the length", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);

  // Stub the playhead (no stream in the fixture).
  await page.evaluate(() => {
    const vid = document.getElementById("preview-video");
    let t = 12.5;
    Object.defineProperty(vid, "currentTime", { configurable: true, get: () => t, set: (v) => { t = v; } });
    window.__setT = (v) => { t = v; };
  });
  const label = page.locator("#mob-btn-download");

  await page.evaluate(() => document.activeElement && document.activeElement.blur());
  await page.keyboard.press("i");
  await page.evaluate(() => window.__setT(27.5));
  await page.keyboard.press("o");
  await expect(label).toHaveText("Export clip · 15.0s");
  await expect(page.locator("#mob-input-start")).toHaveValue("0:12.50");
  await expect(page.locator("#mob-input-end")).toHaveValue("0:27.50");

  // Right arrow on the document nudges Start by one second; Alt+Right nudges End.
  await page.keyboard.press("ArrowRight");
  await expect(label).toHaveText("Export clip · 14.0s");
  await page.keyboard.press("Shift+ArrowRight");
  await expect(label).toHaveText("Export clip · 4.0s");
  await page.keyboard.press("Alt+ArrowLeft");
  await expect(label).toHaveText("Export clip · 3.0s");
});

test("time fields: digits and Enter commit, blur commits", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);

  const start = page.locator("#mob-input-start");
  await start.focus();
  await start.fill("10525");
  await page.keyboard.press("Enter");
  expect(await page.evaluate(() => window._sliderStart)).toBeCloseTo(65.25, 2);

  const end = page.locator("#mob-input-end");
  await end.focus();
  await end.fill("11525");
  await end.blur();
  expect(await page.evaluate(() => window._sliderEnd)).toBeCloseTo(75.25, 2);
  await expect(page.locator("#mob-btn-download")).toHaveText("Export clip · 10.0s");
});
