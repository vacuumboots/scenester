// TV mode: Movies is the default, TV is a separate grid, a separate search
// and a tree (shows -> seasons -> episodes). Nothing from the movie library
// may appear in TV mode, or the other way round.
const { test, expect } = require("@playwright/test");
const { stubApi, MEASURE } = require("./fixtures");

test.beforeEach(async ({ page }) => {
  await stubApi(page);
});

test("home defaults to Movies and the grid has no shows in it", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await expect(page.locator("#mode-movies")).toHaveClass(/active/);
  await expect(page.locator("#mode-tv")).not.toHaveClass(/active/);
  await expect(page.locator("#result-count")).toContainText("films");
  expect(await page.locator("#library-grid .card-show").count()).toBe(0);
  await expect(page.locator("#search-mode-btn")).toBeVisible();
  await expect(page.locator("#tv-show-head")).toBeHidden();
});

test("TV is one tap away: shows grid, then seasons and episodes", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await page.locator("#mode-tv").click();
  await page.waitForSelector("#library-grid .card-show");
  await expect(page.locator("#result-count")).toContainText("2 shows");
  expect(await page.locator("#library-grid .card-show").count()).toBe(2);
  // The movie grid is gone from this view, and so is the movie-only Dialogue toggle.
  expect(await page.locator("#library-grid .card:not(.card-show)").count()).toBe(0);
  await expect(page.locator("#search-mode-btn")).toBeHidden();
  await expect(page.locator("#search")).toHaveAttribute("placeholder", "Search shows");

  // A tap opens the show: the show's name, seasons as headings, episodes as cards.
  await page.locator("#library-grid .card-show", { hasText: "A.D. Police Files" }).click();
  await page.waitForSelector("#library-grid .card-episode");
  await expect(page.locator("#tv-show-head")).toBeVisible();
  await expect(page.locator("#tv-show-title")).toHaveText("A.D. Police Files");
  const heads = (await page.locator(".tv-season-head").allInnerTexts())
    .map((t) => t.trim().split("\n")[0].trim());
  expect(heads).toEqual(["Season 1", "Season 2", "Specials"]);
  await expect(page.locator("#result-count")).toContainText("4 episodes");
  await expect(page.locator("#search")).toHaveAttribute("placeholder", "Search episodes");

  // Episode search stays inside the open show.
  await page.locator("#search").fill("ripper");
  await expect(page.locator("#result-count")).toContainText("1 episode");
  expect(await page.locator("#library-grid .card-episode").count()).toBe(1);

  // Back to all shows.
  await page.locator("#tv-show-back").click();
  await page.waitForSelector("#library-grid .card-show");
  await expect(page.locator("#tv-show-head")).toBeHidden();
});

test("TV search never matches films, and Movies never shows episodes", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await page.locator("#mode-tv").click();
  await page.waitForSelector("#library-grid .card-show");

  // A film title returns no shows, with the clear-search way out.
  await page.locator("#search").fill("Little Forest");
  await expect(page.locator("#result-count")).toContainText("0 shows");
  await expect(page.locator("#empty-state")).toBeVisible();
  await expect(page.locator("#empty-state .empty-text")).toContainText("No shows match");
  await page.locator("#empty-clear").click();
  await page.waitForSelector("#library-grid .card-show");

  // A show title finds the show in TV mode...
  await page.locator("#search").fill("police");
  await expect(page.locator("#result-count")).toContainText("1 show");

  // ...and back in Movies the same query is a film search again.
  await page.locator("#mode-movies").click();
  await page.waitForSelector("#library-grid .card");
  await expect(page.locator("#result-count")).toContainText("films");
  expect(await page.locator("#library-grid .card-show").count()).toBe(0);
  await expect(page.locator("#search")).toHaveAttribute("placeholder", "Search titles");
  await expect(page.locator("#search-mode-btn")).toBeVisible();
});

test("an episode card opens the editor", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await page.locator("#mode-tv").click();
  await page.waitForSelector("#library-grid .card-show");
  await page.locator("#library-grid .card-show").first().click();
  await page.waitForSelector("#library-grid .card-episode");
  await page.locator("#library-grid .card-episode").first().click();
  await expect(page.locator("#detail-view")).toBeVisible();
});

test("TV views meet the 44px touch floor", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await page.locator("#mode-tv").click();
  await page.waitForSelector("#library-grid .card-show");
  expect(await page.evaluate(MEASURE)).toEqual([]);
  await page.locator("#library-grid .card-show").first().click();
  await page.waitForSelector("#library-grid .card-episode");
  expect(await page.evaluate(MEASURE)).toEqual([]);
});

// ── Back navigation ─────────────────────────────────────────────────────
// The phone's back button is history.back(); the app intercepts popstate and
// walks the hierarchy it shows: editor -> the show -> all shows -> Movies.

async function back(page) {
  await page.evaluate(() => history.back());
  await page.waitForTimeout(250);
}

test("back leaves a show for all shows, then TV for Movies, and stays in the app", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await page.locator("#mode-tv").click();
  await page.waitForSelector("#library-grid .card-show");
  await page.locator("#library-grid .card-show").first().click();
  await page.waitForSelector("#library-grid .card-episode");
  await expect(page.locator("#tv-show-head")).toBeVisible();

  await back(page);
  await expect(page.locator("#tv-show-head")).toBeHidden();
  await expect(page.locator("#library-grid .card-show")).toHaveCount(2);

  await back(page);
  await expect(page.locator("#mode-movies")).toHaveClass(/active/);
  await expect(page.locator("#library-grid .card-show")).toHaveCount(0);
  await expect(page.locator("#result-count")).toContainText("films");

  // One more back stays in the app on Movies rather than leaving the page.
  await back(page);
  await expect(page.locator("#mode-movies")).toHaveClass(/active/);
  await expect(page.locator("#library-grid .card").first()).toBeVisible();
});

test("back from an episode's editor returns to the same show, not all shows", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await page.locator("#mode-tv").click();
  await page.waitForSelector("#library-grid .card-show");
  await page.locator("#library-grid .card-show", { hasText: "A.D. Police Files" }).click();
  await page.waitForSelector("#library-grid .card-episode");
  await page.locator("#library-grid .card-episode").first().click();
  await expect(page.locator("#detail-view")).toBeVisible();

  await back(page);
  await expect(page.locator("#detail-view")).toBeHidden();
  await expect(page.locator("#tv-show-title")).toHaveText("A.D. Police Files");
  await expect(page.locator("#library-grid .card-episode")).toHaveCount(4);

  await back(page);
  await expect(page.locator("#tv-show-head")).toBeHidden();
  await expect(page.locator("#library-grid .card-show")).toHaveCount(2);
});

test("the Shows pill and the wordmark both leave a show, without a dead history entry", async ({ page }) => {
  await page.goto("/index.html");
  await page.waitForSelector("#library-grid .card");
  await page.locator("#mode-tv").click();
  await page.waitForSelector("#library-grid .card-show");
  await page.locator("#library-grid .card-show").first().click();
  await page.waitForSelector("#library-grid .card-episode");

  await page.locator("#tv-show-back").click();
  await expect(page.locator("#tv-show-head")).toBeHidden();
  await expect(page.locator("#library-grid .card-show")).toHaveCount(2);
  // The pill popped the show's entry, so back goes on to Movies, not into the show.
  await back(page);
  await expect(page.locator("#mode-movies")).toHaveClass(/active/);

  // The wordmark closes an open show too.
  await page.locator("#mode-tv").click();
  await page.waitForSelector("#library-grid .card-show");
  await page.locator("#library-grid .card-show").first().click();
  await page.waitForSelector("#library-grid .card-episode");
  await page.locator("header h1").click();
  await expect(page.locator("#tv-show-head")).toBeHidden();
  await expect(page.locator("#library-grid .card-show")).toHaveCount(2);
});
