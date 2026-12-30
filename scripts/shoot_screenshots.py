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


CLIP_ABOVE_BAR = {"editor-desktop-clean"}


def shoot(c, name, width, height, scale, steps):
    c.send("Emulation.setDeviceMetricsOverride", width=width, height=height,
           deviceScaleFactor=scale, mobile=(width < 700))
    steps(c)
    time.sleep(0.4)
    clip = None
    if name in CLIP_ABOVE_BAR:
        # On desktop the editor is a ~2,000px page and the bar sits at its end, so
        # any window height either cuts the bar in half or shows nothing of it.
        # End the frame just above the bar: a clean edge beats a bisected control
        # row, and the bar has its own shot (editor-desktop-multi-lines).
        top = c.js("Math.round(document.getElementById('editor-bar')"
                   ".getBoundingClientRect().top + document.getElementById('main').scrollTop)")
        if top and top > 400:
            clip = {"x": 0, "y": 0, "width": width, "height": int(top) - 12, "scale": 1}
    kwargs = {"format": "jpeg", "quality": 88}
    if clip:
        kwargs.update(clip=clip, captureBeyondViewport=False)
    data = c.send("Page.captureScreenshot", **kwargs)["data"]
    path = os.path.join(SHOTS, name + ".jpg")
    with open(path, "wb") as fh:
        fh.write(base64.b64decode(data))
    print("wrote", path, os.path.getsize(path) // 1024, "KB",
          "(clipped above the bar)" if clip else "")


def hide_owner_chrome(c):
    """Hide the parts of the live instance that belong to its owner, not to
    the screenshot: the now-playing banner (it names whatever the owner has
    open in Plex, and the session poll can raise it mid-shoot), and the clips
    gallery with the owner's own export filenames. A <style> with !important
    rather than inline display, so the poll cannot bring the banner back; each
    navigation needs it again."""
    c.js("""(() => {
      if (document.getElementById('shot-hide')) return;
      const st = document.createElement('style');
      st.id = 'shot-hide';
      st.textContent = '#now-playing, #clip-gallery, #clip-shortcut-link { display: none !important; }';
      document.head.appendChild(st);
    })()""")


def home(c):
    """The grid, sorted oldest-first: every visible poster is pre-1930, which is
    public domain in the US, and the cards continue past the fold so the shot
    still reads as a big library. Clips are hidden: they are the owner's own
    exports and their filenames are not part of this picture."""
    c.send("Page.navigate", url=URL)
    _wait(c, "document.querySelectorAll('#library-grid .card').length > 3", 30)
    hide_owner_chrome(c)
    time.sleep(0.6)
    c.js("""(() => {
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



def show_tab(c, tab):
    """Switch the editor to a tab. The panels used to be <details> elements and
    the script opened them with `.open = true`; since the rework there are tabs
    and a panel only ever shows or hides, so the shot has to ask for the tab."""
    c.js("setEditorTab(%r)" % tab)
    _wait(c, "(() => { const p=document.querySelector('.tab-panel[data-tab=%r]');"
             " return !!p && !p.hidden; })()" % tab, 10)
    time.sleep(0.4)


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


def mark_range(c, seconds=40):
    """Mark a real range with the set pair, so the bar states numbers and the
    export button is live. A screenshot of this editor showing 0:00 / 0:00 and a
    disabled button reads like a mock rather than a tool."""
    c.js("document.getElementById('mob-btn-start').click()")
    time.sleep(0.5)
    c.js("(() => { const v=document.querySelector('#preview-video');"
         " v.pause(); v.currentTime = Math.min((v.duration || 600) - 60,"
         " v.currentTime + %d); })()" % seconds)
    _wait(c, "(() => { const v=document.querySelector('#preview-video');"
             " return !!v && !v.seeking && v.readyState >= 2; })()", 30)
    time.sleep(0.9)
    c.js("document.getElementById('mob-btn-end').click()")
    _wait(c, "(() => { const t=document.getElementById('mob-time-dur');"
             " return !!t && t.textContent.indexOf('0.0s') === -1; })()", 15)
    time.sleep(0.8)


def shot_library_desktop(c):
    home(c)
    c.js("document.getElementById('main').scrollTop = 0")
    time.sleep(0.5)


def shot_editor_clean(c):
    open_film(c)
    seek(c, 0.44)
    mark_range(c)
    c.js("document.getElementById('main').scrollTop = 0")
    time.sleep(0.6)


def shot_multi_lines(c):
    open_film(c)
    seek(c, 0.05)                      # the trial scene, where the dialogue runs
    show_tab(c, "lines")
    c.js("document.querySelector('.mob-line-btn[data-idx=\"8\"]').click()")
    time.sleep(0.3)
    c.js("""(() => { const b = document.querySelector('.mob-line-btn[data-idx="13"]');
      b.dispatchEvent(new MouseEvent('click', {bubbles:true, shiftKey:true})); })()""")
    time.sleep(0.8)
    # Commit the selection so the tray shows a real range and the IN/OUT frames
    # load; an uncommitted tray reads as an unfinished screenshot.
    c.js("document.getElementById('mob-lines-add').click()")
    # The tray count is the honest signal that the range committed: the old
    # #range-summary is display:none now, because the fixed bar states the same
    # numbers and two places saying it was the redundancy the rework removed.
    _wait(c, "(() => { const n=document.getElementById('cut-count');"
             " return !!n && n.textContent.trim() === '1'; })()", 20)
    time.sleep(1.8)
    scroll_to(c, "#cut-tray", -60)


def shot_finetune(c):
    open_film(c)
    seek(c, 0.44)
    c.js("document.querySelector('#btn-film-strip').click()")
    _wait(c, "document.querySelectorAll('.frame-thumb img, .frame-thumb').length > 3", 40)
    time.sleep(2.0)                     # let the thumbnails actually paint
    # The strip now lives in the pinned head, directly under the ribbon, so this
    # shot is about the strip plus the ribbon above it. Scrolling to the Fine
    # tune chip on desktop carries the strip off the top of the page and the
    # image stops showing the thing it is named after.
    c.js("document.getElementById('main').scrollTop = 0")
    time.sleep(0.6)


def shot_line_search(c):
    open_film(c)
    seek(c, 0.05)
    show_tab(c, "lines")
    c.js("""(() => { const s = document.getElementById('mob-lines-search');
      s.focus(); s.value = 'truth'; s.dispatchEvent(new Event('input', {bubbles:true})); })()""")
    time.sleep(0.8)
    scroll_to(c, "#mob-lines", -60)


def shot_quote_search(c):
    c.send("Page.navigate", url=URL)
    _wait(c, "document.querySelectorAll('#library-grid .card').length > 3", 30)
    hide_owner_chrome(c)
    # Quote search is one toggle on the search field (#search-mode-btn); the old
    # module globals stopped existing in the ES-module split (v2.8.0), so ask
    # the button's own state instead of reading a variable.
    c.js("(() => { const b=document.querySelector('#search-mode-btn');"
         " if (b && !b.classList.contains('on')) b.click(); })()")
    time.sleep(0.4)
    c.js("""(() => { const s=document.querySelector('#search');
      s.value='astounding drama'; s.dispatchEvent(new Event('input', {bubbles:true})); })()""")
    _wait(c, "document.querySelectorAll('.quote-card').length > 0", 60)
    time.sleep(1.0)
    # The clips gallery is the owner's own exports with commercial titles in the
    # filenames: not this shot's subject, and not something to publish.
    c.js("""(() => {
      const g = document.querySelector('#clip-gallery');
      if (g) g.style.display = 'none';
      const l = document.querySelector('#clip-shortcut-link');
      if (l) l.style.display = 'none';
    })()""")
    # One hit is the point of this query, and at desktop width a single result
    # card's poster fills the whole frame: scroll so the card starts under the
    # header, which stays pinned and keeps the query visible.
    scroll_to(c, ".quote-card", -90)


def shot_library_mobile(c):
    home(c)
    # Past the recently-opened row: this shot is the grid, and a hero still of one
    # film above it fills the phone screen with a single poster.
    scroll_to(c, "#library-grid", -8)
    time.sleep(0.6)


def shot_editor_mobile(c):
    open_film(c)
    seek(c, 0.44)
    mark_range(c)
    c.js("document.getElementById('main').scrollTop = 0")
    time.sleep(0.6)


REGISTRY = {
    "library-desktop": ((1440, 700, 2), shot_library_desktop),
    # 1070 rather than the full editor height: on desktop the bar sits at the
    # bottom of a ~2,000px page, and a 1120 window cut the bar in half, which
    # reads as a broken screenshot. This frame ends above it; the bar is in
    # editor-desktop-multi-lines, which scrolls to it.
    "editor-desktop-clean": ((1440, 1070, 2), shot_editor_clean),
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
