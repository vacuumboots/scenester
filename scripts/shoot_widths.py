#!/usr/bin/env python3
"""Screenshot Scenester at several widths over CDP, and report what loaded.

`--window-size` cannot do this: headless Chrome clamps the window to about
500 px, so a 390 px capture renders at 500 and clips, which reads as a layout
bug and is not one. Emulation.setDeviceMetricsOverride sets the real metrics.

Usage:
    python3 scripts/shoot_widths.py --url https://host/scenester/ \
        --out /tmp/shots [--widths 360,390,412,768,1280] [--height auto]

Needs `websockets` (the local venv has it). Chrome does not need to be running.
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

from websockets.sync.client import connect

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = 9224

# Width -> viewport height. Phones get a tall viewport so the grid shows a few
# rows; the desktop shot is tall enough for a couple of poster rows.
HEIGHTS = {360: 780, 390: 844, 412: 892, 768: 1024, 1280: 900}


def cdp(ws, method, params=None, msg_id=None):
    # Per-call counter rather than a mutable default shared by every caller.
    if msg_id is None:
        msg_id = [0]
    msg_id[0] += 1
    ws.send(json.dumps({"id": msg_id[0], "method": method, "params": params or {}}))
    while True:
        msg = json.loads(ws.recv(timeout=30))
        if msg.get("id") == msg_id[0]:
            if "error" in msg:
                raise RuntimeError(f"{method}: {msg['error']}")
            return msg.get("result", {})


def evaluate(ws, expr):
    r = cdp(ws, "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True})
    return r.get("result", {}).get("value")


def wait_for(ws, expr, what, timeout=45, interval=0.5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if evaluate(ws, expr):
                return True
        except Exception:
            pass
        time.sleep(interval)
    print(f"  WARNING: timed out waiting for {what}")
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "scenester-widths"))
    ap.add_argument("--widths", default="360,390,412,768,1280")
    ap.add_argument("--prefix", default="library")
    args = ap.parse_args()

    widths = [int(w) for w in args.widths.split(",")]
    os.makedirs(args.out, exist_ok=True)
    profile = os.path.join(tempfile.gettempdir(), "chrome-scenester-widths")
    shutil.rmtree(profile, ignore_errors=True)

    proc = subprocess.Popen(
        [CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
         f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
         "--disable-gpu", "--hide-scrollbars", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        else:
            print("FAIL chrome never answered on the debug port", file=sys.stderr)
            return 1

        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/json/new?about:blank", method="PUT")
        target = json.load(urllib.request.urlopen(req, timeout=10))
        ws_url = target["webSocketDebuggerUrl"]

        with connect(ws_url, max_size=None, open_timeout=20) as ws:
            cdp(ws, "Page.enable")
            cdp(ws, "Runtime.enable")

            for w in widths:
                h = HEIGHTS.get(w, 900)
                cdp(ws, "Emulation.setDeviceMetricsOverride",
                    {"width": w, "height": h, "deviceScaleFactor": 2,
                     "mobile": w < 768, "screenWidth": w, "screenHeight": h})
                cdp(ws, "Page.navigate", {"url": args.url})
                time.sleep(1.0)

                # The grid fills from /api/library, so cards are the signal that
                # the fetch landed. Poll in real time, never virtual time.
                wait_for(ws, "document.querySelectorAll('#library-grid .card').length > 0",
                         "the library grid")

                fonts = evaluate(ws, """(() => {
                  const fam = el => el ? getComputedStyle(el).fontFamily : null;
                  const h1 = document.querySelector('h1, .wordmark');
                  return {
                    body: fam(document.body),
                    heading: fam(h1),
                    bricolage: document.fonts.check('16px "Bricolage Grotesque"'),
                    instrument: document.fonts.check('16px "Instrument Sans"'),
                    cards: document.querySelectorAll('#library-grid .card').length,
                    innerWidth: innerWidth,
                    cols: (() => {
                      const g = document.getElementById('library-grid');
                      return g ? getComputedStyle(g).gridTemplateColumns : null;
                    })(),
                    ground: getComputedStyle(document.body).backgroundColor,
                  };
                })()""")

                shot = cdp(ws, "Page.captureScreenshot",
                           {"format": "png", "captureBeyondViewport": False})
                path = os.path.join(args.out, f"{args.prefix}-{w}.png")
                with open(path, "wb") as f:
                    f.write(base64.b64decode(shot["data"]))

                print(f"  {w:>4} px  {path}")
                print(f"        cards={fonts['cards']} iw={fonts['innerWidth']} "
                      f"ground={fonts['ground']} cols={fonts['cols']}")
                print(f"        body={fonts['body']}")
                print(f"        heading={fonts['heading']}")
                print(f"        loaded bricolage={fonts['bricolage']} "
                      f"instrument={fonts['instrument']}")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
