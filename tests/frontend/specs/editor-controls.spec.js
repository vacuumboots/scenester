// The editor's trimming controls: contextual fine tune (a nudge group only for
// a pinned edge), the editable Start/End fields, and the optional frame
// previews. The wiring is the app's; the numbers come from the store module.
const { test, expect } = require("@playwright/test");
const { stubApi, openEditor, range, load } = require("./fixtures");

test.beforeEach(async ({ page }) => {
  await stubApi(page);
});

async function stubPlayhead(page, t) {
  await page.evaluate((initial) => {
    const vid = document.getElementById("preview-video");
    let cur = initial;
    Object.defineProperty(vid, "currentTime", {
      configurable: true,
      get: () => cur,
      set: (v) => { cur = v; },
    });
    window.__setT = (v) => { cur = v; };
  }, t);
}

test("fine tune: only a pinned edge gets a nudge group, and the row closes itself", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  await stubPlayhead(page, 12.5);

  const row = page.locator("#nudge-row");
  const startGroup = page.locator("#nudge-group-start");
  const endGroup = page.locator("#nudge-group-end");
  const fine = page.locator("#btn-fine-toggle");

  await expect(row).toBeHidden();

  await page.locator("#mob-btn-start").click();
  await page.waitForTimeout(100);
  await fine.click();
  await expect(row).toBeVisible();
  await expect(startGroup).toBeVisible();
  await expect(endGroup).toBeHidden();
  await expect(fine).toHaveAttribute("aria-expanded", "true");
  await expect(fine).toHaveAttribute("aria-label", /fine tune start:/i);

  // Pin End too: both groups are now live.
  await page.evaluate(() => window.__setT(27.5));
  await page.locator("#mob-btn-end").click();
  await page.waitForTimeout(100);
  await expect(startGroup).toBeVisible();
  await expect(endGroup).toBeVisible();
  await expect(fine).toHaveAttribute("aria-label", /fine tune start and end/i);

  // Unsetting one edge drops only that group; unsetting the last closes the row.
  await page.locator("#mob-btn-unset-end").click();
  await page.waitForTimeout(100);
  await expect(startGroup).toBeVisible();
  await expect(endGroup).toBeHidden();
  await expect(row).toBeVisible();

  await page.locator("#mob-btn-unset-start").click();
  await page.waitForTimeout(100);
  await expect(row).toBeHidden();
  await expect(fine).toHaveAttribute("aria-expanded", "false");
});

test("time fields: a tap selects the whole time, typing replaces it, bad input flags the field", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  await stubPlayhead(page, 12.5);

  const start = page.locator("#mob-input-start");
  const end = page.locator("#mob-input-end");

  await page.locator("#mob-btn-start").click();
  await page.waitForTimeout(100);
  await expect(start).toHaveValue("0:12.50");

  // Tap the field: the old value is selected, so typing replaces it.
  await start.click();
  await page.waitForFunction(() => {
    const el = document.getElementById("mob-input-start");
    return document.activeElement === el && el.selectionStart === 0 && el.selectionEnd === el.value.length;
  });
  await page.keyboard.type("10525");
  await expect(start).toHaveValue("10525");
  await page.keyboard.press("Enter");
  expect((await range(page)).start).toBeCloseTo(65.25, 2);
  await expect(start).toHaveValue("1:05.25");

  // An inverted Start (after End) is rejected: the field flags itself, reverts,
  // and the selection keeps its value.
  await page.evaluate(() => window.__setT(70));
  await page.locator("#mob-btn-end").click();
  await page.waitForTimeout(100);
  expect((await range(page)).end).toBeCloseTo(70, 2);
  const tapStart = async () => {
    await start.click();
    await page.waitForFunction(() => {
      const el = document.getElementById("mob-input-start");
      return document.activeElement === el && el.selectionStart === 0 && el.selectionEnd === el.value.length;
    });
  };
  await tapStart();
  await page.keyboard.type("120");
  await page.keyboard.press("Enter");
  expect((await range(page)).start).toBeCloseTo(65.25, 2);
  await expect(start).toHaveValue("1:05.25");
  await expect(start).toHaveClass(/is-bad/);
  await expect(start).toHaveAttribute("aria-invalid", "true");
  await expect(page.locator("#mob-clip-status")).toContainText("Start must be before End");

  // Typing clears the flag at once; a valid value commits.
  await tapStart();
  await page.keyboard.type("5");
  await expect(start).not.toHaveClass(/is-bad/);
  await page.keyboard.press("Enter");
  expect((await range(page)).start).toBeCloseTo(5, 2);
  await expect(start).toHaveValue("0:05.00");
});

test("frame previews: Hide hides both shots and stops the frame request, and it persists", async ({ page }) => {
  let frames = 0;
  page.on("request", (r) => { if (r.url().includes("/api/frame/")) frames += 1; });

  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  await stubPlayhead(page, 12.5);

  await page.locator("#mob-btn-start").click();
  await page.waitForTimeout(200);
  await expect(page.locator("#mob-snap-start-img")).toHaveAttribute("src", /api\/frame\/8434/);
  expect(frames).toBeGreaterThan(0);

  await page.locator("#pill-more").click();
  await expect(page.locator("#options-sheet")).toBeVisible();
  await page.locator('#options-sheet .previews-btn[data-previews="hide"]').click();
  expect(await page.evaluate(() => localStorage.getItem("scenester.edgePreviews"))).toBe("0");
  await page.locator("#options-sheet .btn-done").click();
  await expect(page.locator("#options-sheet")).toBeHidden();
  await expect(page.locator("#mob-snap-start")).toBeHidden();

  // Moving the edge fetches nothing while previews are off.
  frames = 0;
  await page.evaluate(() => window.__setT(15));
  await page.locator("#mob-btn-start").click();
  await page.waitForTimeout(200);
  expect(frames).toBe(0);
  await expect(page.locator("#mob-snap-start")).toBeHidden();

  // The choice survives a reload, and a fresh pin still asks for no frame.
  await page.reload();
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);
  await stubPlayhead(page, 12.5);
  const hide = page.locator('#options-sheet .previews-btn[data-previews="hide"]');
  await expect(hide).toHaveClass(/active/);
  await expect(hide).toHaveAttribute("aria-pressed", "true");
  frames = 0;
  await page.locator("#mob-btn-start").click();
  await page.waitForTimeout(200);
  expect(frames).toBe(0);
  await expect(page.locator("#mob-snap-start")).toBeHidden();

  // Back on: the preview fetches again.
  await page.locator("#pill-more").click();
  await page.locator('#options-sheet .previews-btn[data-previews="show"]').click();
  await page.locator("#options-sheet .btn-done").click();
  await page.waitForTimeout(200);
  expect(frames).toBeGreaterThan(0);
  await expect(page.locator("#mob-snap-start-img")).toHaveAttribute("src", /api\/frame\/8434/);
});

// The synopsis is a field of its own in the editor: it used to be two clamped
// lines on every library card, where it read as neither the film nor a blurb.
// It now sits under the title/year/director line with its own copy button, so
// the two strings can never be concatenated, and a film without one shows no
// empty row.
const SYNOPSIS = "A young woman grows tired of life in the city and returns to her hometown in the countryside.";

test("synopsis: on the editor under the credit line, copied apart from it, and not on cards", async ({ page }) => {
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");

  // The grid card is poster, title, runtime, year.
  await expect(page.locator("#library-grid .card-syn")).toHaveCount(0);
  await expect(page.locator("#library-grid .card").first()).not.toContainText("young woman");

  await openEditor(page);
  await expect(page.locator("#detail-summary")).toBeVisible();
  const text = (await page.locator("#detail-summary-text").innerText()).trim();
  expect(text).toBe(SYNOPSIS);

  // A separate string: the title/meta line does not carry the blurb. Read
  // textContent, not innerText: the header spans are flex items, so innerText
  // trims the meta's own leading " - " and would not be what copy hands over.
  const line = await page.evaluate(() =>
    document.getElementById("detail-title").textContent +
    document.getElementById("detail-meta").textContent);
  expect(line).toBe("Little Forest - 2018 (directed by Yim Soon-rye)");

  // Its own copy button hands over the synopsis alone, and answers the tap.
  await page.locator("#detail-summary-copy").click();
  await expect(page.locator("#detail-summary-copy")).toHaveAttribute("aria-label", "Copied");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(SYNOPSIS);
  await expect(page.locator("#detail-summary-copy")).toHaveAttribute("aria-label", "Copy summary", { timeout: 3000 });

  // And the credit-line copy is unchanged: no synopsis in it.
  await page.locator("#detail-copy").click();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied).toBe("Little Forest - 2018 (directed by Yim Soon-rye)");
  expect(copied).not.toContain("young woman");
});

test("synopsis: a film Plex has no summary for gets no row", async ({ page }) => {
  const meta = Object.assign({}, load("library-8434.json"), {
    media_id: 19829, title: "Tampopo", year: 1985, summary: "",
  });
  await page.route("**/api/library/19829", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(meta) })
  );
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await page.evaluate(async () => {
    const { selectItem } = await import("/static/js/editor.js");
    await selectItem(19829);
  });
  await expect(page.locator("#detail-view")).toBeVisible();
  await expect(page.locator("#detail-title")).toHaveText("Tampopo");
  await expect(page.locator("#detail-summary")).toBeHidden();
});
