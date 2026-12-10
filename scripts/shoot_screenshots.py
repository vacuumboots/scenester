#!/usr/bin/env python3
"""Re-shoot the README screenshots from a public-domain film.

The README used to show frames from commercial films. This drives the same CDP
session `record_demo.py` uses, but against a pre-1930 title, and writes the set
of stills the README embeds. Every shot is a real UI state, no compositing.

    export SCENESTER_URL=https://your-host/scenester/
    python3 scripts/shoot_screenshots.py                 # all shots
    python3 scripts/shoot_screenshots.py library-desktop # one

Two knobs matter: the grid is filtered to `DEMO_FILTER` (default "192", which on
this library selects only pre-1930 titles) so no third-party poster artwork is
committed, and the film opened is the first card in that filtered grid.
"""

import base64
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import record_demo as rd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.join(ROOT, "screenshots")
FILM_QUERY = os.environ.get("DEMO_FILM", "passion of joan")
FILM_MUST_CONTAIN = os.environ.get("DEMO_FILM_EXPECT", "of joan")
DESKTOP = (1440, 1120, 2)
MOBILE = (430, 932, 2)


def _wait(c, expr, seconds=30, step=0.25):
    for _ in range(int(seconds / step)):
        if c.js(expr):
            return True
        time.sleep(step)
    return False


def shoot(c, name, width, height, scale, steps):
    c.send("Emulation.setDeviceMetricsOverride", width=width, height=height,
           deviceScaleFactor=scale, mobile=(width < 700))
    steps(c)
    time.sleep(0.4)
    data = c.send("Page.captureScreenshot", format="jpeg", quality=88)["data"]
    path = os.path.join(SHOTS, name + ".jpg")
    with open(path, "wb") as fh:
        fh.write(base64.b64decode(data))
    print("wrote", path, os.path.getsize(path) // 1024, "KB")


def home(c):
    """The grid, sorted oldest-first: every visible poster is pre-1930, which is
    public domain in the US, and the cards continue past the fold so the shot
    still reads as a big library. Clips are hidden: they are the owner's own
    exports and their filenames are not part of this picture."""
    c.send("Page.navigate", url=URL)
    _wait(c, "document.querySelectorAll('#library-grid .card').length > 3", 30)
    time.sleep(0.6)
    c.js("""(() => {
      const gallery = document.querySelector('#clip-gallery');
      if (gallery) gallery.style.display = 'none';
      const link = document.querySelector('#clip-shortcut-link');
      if (link) link.style.display = 'none';
      const s = document.querySelector('#search');
      s.value = '192';
      s.dispatchEvent(new Event('input', {bubbles:true}));
    })()""")
    time.sleep(0.8)


def open_film(c):
    home(c)
    c.js("(() => { const s = document.querySelector('#search');"
         f" s.value = {FILM_QUERY!r};"
         " s.dispatchEvent(new Event('input', {bubbles:true})); })()")
    time.sleep(0.8)
    c.js("document.querySelector('#library-grid .card').click()")
    _wait(c, "(() => { const v=document.querySelector('#preview-video');"
             " return !!v && v.readyState >= 2 && v.duration > 60; })()", 40)
    time.sleep(1.2)
    # A substring search can land on the wrong film ("passion" matched Crimes of
    # Passion, 1984, on the first run of this script). Fail loudly instead of
    # committing a screenshot of the wrong movie.
    title = c.js("document.querySelector('#detail-title').textContent") or ""
    if FILM_MUST_CONTAIN.lower() not in title.lower():
        raise SystemExit("opened %r, expected a title containing %r"
                         % (title, FILM_MUST_CONTAIN))
    print("    opened:", title)


def seek(c, frac):
    c.js("(() => { const v=document.querySelector('#preview-video');"
         f" v.pause(); v.currentTime = v.duration * {frac}; }})()")
    _wait(c, "(() => { const v=document.querySelector('#preview-video');"
             " return !!v && !v.seeking && v.readyState >= 2; })()", 30)
    time.sleep(0.8)


def scroll_to(c, sel, offset=-120):
    c.js("(() => { const el=document.querySelector(%r);" % sel +
         " if (!el) return; const top = el.getBoundingClientRect().top"
         " + document.getElementById('main').scrollTop + (%d);" % offset +
         " document.getElementById('main').scrollTop = top; })()")
    time.sleep(0.5)


def shot_library_desktop(c):
    home(c)
    c.js("document.getElementById('main').scrollTop = 0")
    time.sleep(0.5)


def shot_editor_clean(c):
    open_film(c)
    seek(c, 0.44)
    c.js("document.getElementById('main').scrollTop = 0")
    time.sleep(0.6)


def shot_multi_lines(c):
    open_film(c)
    seek(c, 0.05)                      # the trial scene, where the dialogue runs
    c.js("document.getElementById('mob-lines').open = true")
    time.sleep(0.6)
    c.js("document.querySelector('.mob-line-btn[data-idx=\"8\"]').click()")
    time.sleep(0.3)
    c.js("""(() => { const b = document.querySelector('.mob-line-btn[data-idx="13"]');
      b.dispatchEvent(new MouseEvent('click', {bubbles:true, shiftKey:true})); })()""")
    time.sleep(0.8)
    # Commit the selection so the tray shows a real range and the IN/OUT frames
    # load; an uncommitted tray reads as an unfinished screenshot.
    c.js("document.getElementById('mob-lines-add').click()")
    _wait(c, "(() => { const t=document.getElementById('range-summary');"
             " return !!t && /[1-9]/.test(t.innerText); })()", 20)
    time.sleep(1.8)
    scroll_to(c, "#mob-lines", -60)


def shot_finetune(c):
    open_film(c)
    seek(c, 0.44)
    c.js("document.querySelector('#btn-film-strip').click()")
    _wait(c, "document.querySelectorAll('.strip-thumb img, .strip-thumb').length > 3", 40)
    time.sleep(2.0)                     # let the thumbnails actually paint
    scroll_to(c, "#range-summary", -80)


def shot_line_search(c):
    open_film(c)
    seek(c, 0.05)
    c.js("document.getElementById('mob-lines').open = true")
    time.sleep(0.4)
    c.js("""(() => { const s = document.getElementById('mob-lines-search');
      s.focus(); s.value = 'truth'; s.dispatchEvent(new Event('input', {bubbles:true})); })()""")
    time.sleep(0.8)
    scroll_to(c, "#mob-lines", -60)


def shot_quote_search(c):
    c.send("Page.navigate", url=URL)
    _wait(c, "document.querySelectorAll('#library-grid .card').length > 3", 30)
    c.js("document.querySelector('.search-mode-btn[data-mode=\"quote\"]').click()")
    time.sleep(0.4)
    c.js("""(() => { const s=document.querySelector('#search');
      s.value='astounding drama'; s.dispatchEvent(new Event('input', {bubbles:true})); })()""")
    _wait(c, "document.querySelectorAll('.quote-card').length > 0", 60)
    time.sleep(1.0)
    c.js("document.getElementById('main').scrollTop = 0")


def shot_library_mobile(c):
    home(c)
    c.js("document.getElementById('main').scrollTop = 0")
    time.sleep(0.5)


def shot_editor_mobile(c):
    open_film(c)
    seek(c, 0.44)
    c.js("document.getElementById('main').scrollTop = 0")
    time.sleep(0.6)


REGISTRY = {
    "library-desktop": ((1440, 700, 2), shot_library_desktop),
    "editor-desktop-clean": (DESKTOP, shot_editor_clean),
    "editor-desktop-multi-lines": (DESKTOP, shot_multi_lines),
    "editor-desktop-finetune-filmstrip": (DESKTOP, shot_finetune),
    "editor-desktop-line-search": (DESKTOP, shot_line_search),
    "library-desktop-quote-search": (DESKTOP, shot_quote_search),
    "library-mobile-manual": (MOBILE, shot_library_mobile),
    "editor-mobile-manual": (MOBILE, shot_editor_mobile),
}


def main():
    global URL
    URL = os.environ.get("SCENESTER_URL", "").rstrip("/") + "/"
    if not URL.startswith("http"):
        raise SystemExit("set SCENESTER_URL, e.g. https://host/scenester/")

    wanted = sys.argv[1:] or list(REGISTRY)
    unknown = [w for w in wanted if w not in REGISTRY]
    if unknown:
        raise SystemExit("unknown shot(s): %s\nchoose from: %s"
                         % (", ".join(unknown), ", ".join(REGISTRY)))

    profile = os.path.expanduser("~/.hermes/cache/scratch/shot-profile")
    chrome = subprocess.Popen(
        [rd.CHROME, "--headless=new", f"--remote-debugging-port={rd.PORT}",
         f"--user-data-dir={profile}", "--window-size=1440,1120",
         "--force-device-scale-factor=1", "--hide-scrollbars", "--no-first-run",
         "--no-default-browser-check", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url, _host, _scheme = rd.connect(URL)
        c = rd.CDP(ws_url)
        c.send("Page.enable")
        c.send("Runtime.enable")
        for name in wanted:
            (width, height, scale), steps = REGISTRY[name]
            print("==>", name, f"{width}x{height}@{scale}x")
            shoot(c, name, width, height, scale, steps)
    finally:
        chrome.terminate()


if __name__ == "__main__":
    sys.exit(main())
