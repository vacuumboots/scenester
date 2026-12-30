// Route stubs: the recorded shapes of the live API, one file per endpoint.
// Trimmed copies of real responses (captured 2026-12-24 from plexy-1), so the
// frontend sees the field names it sees in production without needing a Plex.
const fs = require("fs");
const path = require("path");

const load = (name) => JSON.parse(fs.readFileSync(path.join(__dirname, "..", "fixtures", name), "utf8"));

async function stubApi(page) {
  const library = load("library.json");
  const tv = load("tv.json");
  const jobs = load("beats-jobs.json");
  const lines = load("lines-8434.json");
  const beats = load("beats-19829.json");
  const meta = load("library-8434.json");
  const sessions = load("sessions.json");
  const clips = load("clips.json");
  clips.clips = clips.clips.slice(0, 3);

  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname.replace(/^\/api\//, "");
    const json = (body) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    if (p === "library") return json(library);
    if (p === "tv") return json(tv);
    if (/^library\/\d+$/.test(p)) return json(meta);
    if (p.startsWith("subtitle/lines/")) return json(lines);
    if (p === "beats/jobs") return json(jobs);
    if (/^beats\/\d+$/.test(p)) return json(beats);
    if (p === "sessions") return json(sessions);
    if (p === "clips") return json(clips);
    if (p.startsWith("clips/")) return json({});
    if (p === "quotes") return json({ matches: [], truncated: false });
    if (p === "auth/status") return json({ authenticated: true, access_token_required: false });
    // Images and frames are not what these tests are about: let them 404, the
    // card falls back to its empty poster box exactly as it does for a missing
    // thumb on the real app.
    if (p.startsWith("thumb/") || p.startsWith("frame/")) return route.fulfill({ status: 404, body: "" });
    return json({});
  });
}

// The one definition of "too small" and "not hittable". Runs in the page: every
// interactive node whose centre is on screen must be at least 44x44 and win
// elementFromPoint at that centre (the roadmap's accessibility bar: "any
// transparent hit-area extension included").
const MEASURE = `(() => {
  const SEL = 'button, a[href], input:not([type=hidden]), select, textarea, [role="button"], [role="tab"], [role="switch"]';
  const out = [];
  for (const el of document.querySelectorAll(SEL)) {
    if (el.closest('[hidden]')) continue;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (cy < 0 || cy > innerHeight || cx < 0 || cx > innerWidth) continue;  // off-screen rows: not measured
    const hit = document.elementFromPoint(cx, cy);
    const hitOk = !!hit && (hit === el || el.contains(hit) || hit.contains(el));
    // A row scrolled under a fixed/sticky bar is covered by that bar, not by a
    // hit-test defect (the withdrawn 2026-12-24 item settled this): skip those,
    // and keep reporting anything covered by ordinary page content.
    let sticky = false;
    for (let n = hit; n && n !== document.body; n = n.parentElement) {
      const ps = getComputedStyle(n).position;
      if (ps === 'fixed' || ps === 'sticky') { sticky = true; break; }
    }
    if (r.width < 44 || r.height < 44 || (!hitOk && !sticky)) {
      out.push({
        el: el.id ? '#' + el.id : el.tagName.toLowerCase() + '.' + String(el.className).split(' ')[0],
        w: Math.round(r.width), h: Math.round(r.height),
        covered: hitOk ? null : (hit ? (hit.id ? '#' + hit.id : hit.tagName.toLowerCase() + '.' + String(hit.className).split(' ')[0]) : null),
      });
    }
  }
  return out;
})()`;

// Opening a film needs no video: the fixture has metadata, lines and beats.
// There is no media stream behind it, so the player shows its "preview not
// available" overlay (which sits above the tabs). That is a stub artifact, not
// a layout, so it is removed before anything is measured. The app kicks the
// Lines and Moments loads off the video element's loadedmetadata event, which
// never fires without a stream; calling the same two functions fills the panels
// as a real load does.
async function openEditor(page) {
  await page.evaluate(async () => {
    const { selectItem } = await import("/static/js/editor.js");
    await selectItem(8434);
  });
  await page.waitForSelector("#detail-view", { state: "visible" });
  await page.evaluate(async () => {
    const { loadCaptionLines } = await import("/static/js/lines.js");
    const { loadBeats } = await import("/static/js/beats.js");
    document.querySelectorAll("#preview-error, .preview-error").forEach((e) => e.remove());
    loadCaptionLines(8434);
    loadBeats(8434);
  });
  await page.waitForFunction(() => !document.getElementById("tab-lines").disabled);
  await page.waitForTimeout(200);
}

// The app is ES modules, so its internals are not globals: read the selection
// range straight from the store module's live bindings rather than asking the
// app to keep test-only globals on window.
async function range(page) {
  return page.evaluate(async () => {
    const store = await import("/static/js/store.js");
    return { start: store.sliderStart, end: store.sliderEnd };
  });
}

module.exports = { stubApi, MEASURE, load, openEditor, range };
