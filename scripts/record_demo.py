#!/usr/bin/env python3
"""Record the README's demo loop by driving a real Scenester in headless Chrome.

No screen-recording permission and no window: navigate over the Chrome DevTools
Protocol, click the app's own buttons, capture frames, and let ffmpeg assemble
them. The loop in the README was produced by this script against a live instance
with a 1,920-film Plex library, which is why the numbers in it are real.

    export SCENESTER_URL=https://your-host/scenester/
    export SCENESTER_ACCESS_TOKEN=...        # omit if the access gate is off
    python3 scripts/record_demo.py            # frames land in ./demo/frames
    python3 scripts/assemble_demo.py          # -> screenshots/demo.webp

Animated WebP, not GIF: the same loop is ~0.5 MB against a GIF's ~4 MB, and
GitHub serves README images from the repo raw proxy byte for byte, so it plays
inline like a GIF. `assemble_demo.py --gif` writes the ffmpeg-optimised GIF
instead if a viewer needs one.

Requires: pip install websocket-client, and Chrome at the CHROME path below.
Use an interpreter that actually has it: on a Homebrew Python (externally
managed) `pip install` fails or installs somewhere else, and the error is a bare
`ModuleNotFoundError` several frames later. `python3 -c "import websocket"`
first.
"""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

try:
    import websocket
except ModuleNotFoundError:  # pragma: no cover - operator error, not a code path
    raise SystemExit(
        "this script needs websocket-client: pip install websocket-client\n"
        "and an interpreter that can see it (python3 -c 'import websocket')."
    )

CHROME = os.environ.get(
    "CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
)
PORT = int(os.environ.get("CDP_PORT", "9226"))
WIDTH, HEIGHT = 1440, 1120
FRAME_INTERVAL = 0.11  # ~9 fps in the assembled GIF

# The loop is recorded on a public-domain film (The Passion of Joan of Arc, 1928)
# so the README ships no frames from anything still in copyright. The query is
# applied in one step rather than typed: typing would flash the whole commercial
# library on the way to the match.
FILM_QUERY = os.environ.get("DEMO_FILM", "passion of joan")
FILM_MUST_CONTAIN = os.environ.get("DEMO_FILM_EXPECT", "of joan")
# Which beat the loop jumps to. Most beats in a silent film land on an intertitle,
# which is a black card with white text; this one is a scene with a picture in it,
# because a demo that jumps to a black screen looks broken.
BEAT_INDEX = int(os.environ.get("DEMO_BEAT_INDEX", "2"))


class CDP:
    """Minimal synchronous CDP client: one command, one reply."""

    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=30)
        self.n = 0

    def send(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, expr):
        r = self.send(
            "Runtime.evaluate",
            expression=expr,
            returnByValue=True,
            awaitPromise=True,
            userGesture=True,
        )
        return r.get("result", {}).get("value")


def connect(url):
    host = urllib.parse.urlparse(url).hostname
    scheme = urllib.parse.urlparse(url).scheme
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2) as r:
                pages = [t for t in json.loads(r.read()) if t["type"] == "page"]
            if pages:
                return pages[0]["webSocketDebuggerUrl"], host, scheme
        except Exception:
            pass
        time.sleep(0.5)
    raise SystemExit(f"no CDP page target on 127.0.0.1:{PORT}")


def main():
    url = os.environ.get("SCENESTER_URL", "").rstrip("/") + "/"
    token = os.environ.get("SCENESTER_ACCESS_TOKEN", "")
    if not url.startswith("http"):
        raise SystemExit("set SCENESTER_URL, e.g. https://host/scenester/")

    out = os.path.abspath(os.environ.get("DEMO_OUT", "demo"))
    frames_dir = os.path.join(out, "frames")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(frames_dir, exist_ok=True)

    chrome = subprocess.Popen(
        [CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
         f"--user-data-dir={os.path.join(out, 'profile')}",
         f"--window-size={WIDTH},{HEIGHT}", "--force-device-scale-factor=1",
         "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
         "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        ws_url, host, scheme = connect(url)
        c = CDP(ws_url)
        c.send("Page.enable")
        c.send("Runtime.enable")
        c.send("Network.enable")
        c.send("Emulation.setDeviceMetricsOverride", width=WIDTH, height=HEIGHT,
               deviceScaleFactor=1, mobile=False)

        if token:
            # Unlock silently with the cookie /api/auth/unlock would have set:
            # the loop should show the product, not a secret being typed.
            c.send("Network.setCookie",
                   name="scenester_access",
                   value=hashlib.sha256(("scenester-access:" + token).encode()).hexdigest(),
                   domain=host, path="/", secure=(scheme == "https"), httpOnly=True)

        c.send("Page.navigate", url=url)
        time.sleep(1.2)

        state = {"i": 0}

        def frames(n, step=FRAME_INTERVAL):
            for _ in range(n):
                data = c.send("Page.captureScreenshot", format="png")["data"]
                with open(os.path.join(frames_dir, f"f{state['i']:05d}.png"), "wb") as fh:
                    fh.write(base64.b64decode(data))
                state["i"] += 1
                time.sleep(step)

        def scroll_to(sel, offset=-110):
            c.js("(() => { const el = document.querySelector(%r);" % sel +
                 " if (!el) return; const m = document.getElementById('main');"
                 " m.scrollTop = el.getBoundingClientRect().top + m.scrollTop"
                 " + (%d); })()" % offset)
            time.sleep(0.45)

        # 1. the film, not the library. Typing a query would flash the 2,000
        # commercial posters on the way to the match, so the filter is applied
        # in one step and the loop only ever shows the public-domain title.
        for _ in range(80):
            if (c.js("document.querySelectorAll('#library-grid .card').length") or 0) > 20:
                break
            time.sleep(0.25)
        # Hide the now-playing banner (it names whatever the owner has open in
        # Plex, and the session poll can raise it mid-recording) and the clips
        # gallery with !important, so neither can slip into the loop.
        c.js(
            "(() => {"
            " if (document.getElementById('shot-hide')) return;"
            " const st = document.createElement('style'); st.id = 'shot-hide';"
            " st.textContent = '#now-playing, #clip-gallery, #clip-shortcut-link"
            " { display: none !important; }';"
            " document.head.appendChild(st); })()"
        )
        c.js(
            "(() => {"
            " const s = document.querySelector('#search');"
            f" s.value = {FILM_QUERY!r};"
            " s.dispatchEvent(new Event('input', {bubbles:true})); })()"
        )
        time.sleep(0.9)

        # 2. open the film, seek into it, and let it play
        c.js("document.querySelector('#library-grid .card').click()")
        for _ in range(120):
            if c.js("(() => { const v = document.querySelector('#preview-video');"
                    " return !!v && v.readyState >= 2 && v.duration > 60; })()"):
                break
            time.sleep(0.3)
        time.sleep(1.0)
        title = c.js("document.querySelector('#detail-title').textContent") or ""
        if FILM_MUST_CONTAIN.lower() not in title.lower():
            raise SystemExit("opened %r, expected a title containing %r"
                             % (title, FILM_MUST_CONTAIN))
        print("film:", title)
        c.js(
            "(() => { const v = document.querySelector('#preview-video');"
            "v.muted = true;"
            "v.currentTime = Math.min(900, Math.max(30, (v.duration || 600) * 0.3)); })()"
        )
        for _ in range(120):
            if c.js("(() => { const v = document.querySelector('#preview-video');"
                    " return !!v && !v.seeking && v.readyState >= 2; })()"):
                break
            time.sleep(0.25)
        c.js("document.querySelector('#preview-video').play()")
        frames(16, 0.13)
        print("playing at:", c.js("document.querySelector('#preview-video').currentTime"))

        # 3. the beat index: open the panel, wait for the rows, then scroll to
        # them. Scrolling before the list expands lands on the collapsed shell
        # and the rows render below the fold, off camera.
        # Tabs, not an accordion: the panel used to be a <details> and `.open`
        # expanded it. Since the rework the panel only shows or hides.
        c.js("setEditorTab('beats')")
        for _ in range(60):
            if (c.js("document.querySelectorAll('.mob-beat-btn').length") or 0) > 24:
                break
            time.sleep(0.25)
        time.sleep(0.5)
        scroll_to("#mob-beats", -70)
        frames(12)
        print("beats shown:", c.js("document.querySelectorAll('.mob-beat-btn').length"))
        c.js(f"(() => {{ const b = document.querySelectorAll('.mob-beat-btn')[{BEAT_INDEX}];"
             " if (b) b.click(); })()")
        frames(6, 0.13)
        # back up to the picture: the point of a beat is that it lands you in a
        # new scene, and the list alone does not show that.
        c.js("document.getElementById('main').scrollTop = 0")
        frames(14, 0.13)
        print("jumped to:", c.js("document.querySelector('#preview-video').currentTime"))

        # 4. select a run of dialogue and take it as a clip
        c.js("setEditorTab('lines')")
        time.sleep(0.55)
        scroll_to("#mob-lines", -70)
        c.js("(() => { const b = document.querySelector('.mob-line-btn[data-idx=\"8\"]');"
             " if (b) b.click(); })()")
        frames(4)
        c.js("""(() => { const b = document.querySelector('.mob-line-btn[data-idx="13"]');
          if (b) b.dispatchEvent(new MouseEvent('click', {bubbles:true, shiftKey:true})); })()""")
        frames(5)
        c.js("document.getElementById('mob-lines-add').click()")
        time.sleep(0.8)
        frames(6)
        print("cut:", c.js("document.getElementById('cut-count').innerText"))
        # The tray is what the export will render, and the bar states the range;
        # #range-summary is gone. Show the tray, then read the bar's numbers.
        scroll_to("#cut-tray", -150)
        frames(10)
        print("range:", c.js(
            "['IN ' + document.getElementById('mob-time-start').innerText,"
            " 'OUT ' + document.getElementById('mob-time-end').innerText,"
            " document.getElementById('mob-time-dur').innerText].join('  ')"))

        # 5. export it.
        c.js("document.querySelector('#mob-btn-download').click()")
        # Stop the loop at the last frame where the cut still exists. On success
        # the app hands the file to the browser and clears the tray, and a loop
        # that ends on "Cut cleared" reads as if the clip was thrown away.
        for _ in range(14):
            st = (c.js("(document.querySelector('#mob-clip-status')||{}).innerText") or "").lower()
            if "cleared" in st:
                break
            frames(1, 0.12)
        print("status:", c.js("(document.querySelector('#mob-clip-status')||{}).innerText"))
        print(f"frames: {state['i']} -> {frames_dir}")
    finally:
        chrome.terminate()


if __name__ == "__main__":
    sys.exit(main())
