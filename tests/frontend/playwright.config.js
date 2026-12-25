// Playwright config for the frontend checks. The app is static files, so a
// plain python http.server serves frontend/ and every /api/ call is answered by
// the route stubs in specs/fixtures.js: no Plex, no ffmpeg, no token, nothing
// to install beyond Node and the chromium browser.
const { defineConfig } = require("@playwright/test");

module.exports = defineConfig({
  testDir: "./specs",
  timeout: 30000,
  fullyParallel: true,
  // One worker: ten pages at once ask one python http.server for everything and
  // the first grid render timed out under that load.
  workers: 1,
  reporter: [["list"]],
  // serviceWorkers: "block" because sw.js owns every fetch (network-first): a
  // live service worker bypasses page.route, so the stubs in specs/fixtures.js
  // never saw a request and the app talked to real 404s instead.
  use: { baseURL: "http://127.0.0.1:8123", serviceWorkers: "block" },
  webServer: {
    command: "python3 -m http.server 8123 --bind 127.0.0.1 --directory ../../frontend",
    url: "http://127.0.0.1:8123/index.html",
    reuseExistingServer: !process.env.CI,
    timeout: 20000,
  },
  projects: [
    { name: "390x844", use: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true } },
    { name: "360x800", use: { viewport: { width: 360, height: 800 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true } },
  ],
});
