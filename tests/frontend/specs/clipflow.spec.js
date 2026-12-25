// The clip flow, end to end, in the browser with no ffmpeg and no Plex: mark
// two edges, export, poll the status, and read the name the browser was handed.
// This is the smoke the Frontend tests box was written for; the stubs carry the
// recorded shapes of POST /api/clip and GET /api/clip/status/{filename}.
const { test, expect } = require("@playwright/test");
const { stubApi, openEditor } = require("./fixtures");

const CLIP = "Little_Forest_2018_8434_12.5-27.5.mp4";

test("clip flow: mark, export, poll, download with a readable name", async ({ page }) => {
  await stubApi(page);
  // Registered after stubApi: Playwright tries the most recently added route
  // first, so these three win over the catch-all.
  let posted = null;
  await page.route("**/api/clip", (route) => {
    posted = JSON.parse(route.request().postData() || "{}");
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ filename: CLIP }) });
  });
  await page.route("**/api/clip/status/**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ done: true, progress: 1 }) })
  );
  await page.route("**/api/download/**", (route) =>
    route.fulfill({ status: 200, contentType: "video/mp4", body: "not-a-real-clip" })
  );
  // The browser would open a save dialog; record what the anchor asked for.
  await page.addInitScript(() => {
    window.__downloads = [];
    const click = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () {
      if (this.hasAttribute("download")) {
        window.__downloads.push({ href: this.getAttribute("href"), download: this.getAttribute("download") });
        return;
      }
      return click.apply(this, arguments);
    };
  });

  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await openEditor(page);

  // The playhead is all the player is needed for here.
  await page.evaluate(() => {
    const vid = document.getElementById("preview-video");
    let t = 12.5;
    Object.defineProperty(vid, "currentTime", { configurable: true, get: () => t, set: (v) => { t = v; } });
    window.__setT = (v) => { t = v; };
  });
  await page.evaluate(() => document.activeElement && document.activeElement.blur());
  await page.keyboard.press("i");
  await page.evaluate(() => window.__setT(27.5));
  await page.keyboard.press("o");
  await expect(page.locator("#mob-btn-download")).toHaveText("Export clip · 15.0s");
  await expect(page.locator("#mob-btn-download")).toBeEnabled();

  await page.locator("#mob-btn-download").click();
  await expect(page.locator("#mob-clip-status")).toContainText("Downloaded", { timeout: 8000 });

  // What the server was asked for, and what the browser was given.
  expect(posted.start_sec).toBeCloseTo(12.5, 2);
  expect(posted.end_sec).toBeCloseTo(27.5, 2);
  expect(posted.media_id).toBe(8434);
  const dl = await page.evaluate(() => window.__downloads);
  expect(dl).toHaveLength(1);
  expect(dl[0].href).toBe("api/download/" + CLIP);
  expect(dl[0].download).toBe("Little Forest (2018) 0m12s-0m27s.mp4");
  await expect(page.locator("#mob-clip-status")).toContainText("(15s)");
  // The label goes back to the range once the export has settled. It used to
  // stay on "Clipping..." disabled: downloadClip wrote the text directly while
  // the renderer's cache still held the old label, so the renderer saw nothing
  // to change. Found by this test, fixed in updateDownloadButton's cache clear.
  await expect(page.locator("#mob-btn-download")).toHaveText("Export clip · 15.0s");
  await expect(page.locator("#mob-btn-download")).toBeEnabled();
});
