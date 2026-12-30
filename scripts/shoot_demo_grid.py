#!/usr/bin/env python3
"""Screenshot the demo grid (screenshots/demo-library.html) at both viewports."""
import base64
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import record_demo as rd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = "file://" + os.path.join(HERE, "screenshots", "demo-library.html")
SHOTS = os.path.join(HERE, "screenshots")

chrome = subprocess.Popen(
    [rd.CHROME, "--headless=new", f"--remote-debugging-port={rd.PORT}",
     f"--user-data-dir={os.path.expanduser('~/.hermes/cache/scratch/demo-profile')}",
     "--window-size=1440,900", "--hide-scrollbars", "--no-first-run",
     "--allow-file-access-from-files", "about:blank"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    ws, _h, _s = rd.connect(PAGE)
    c = rd.CDP(ws)
    c.send("Page.enable")
    c.send("Runtime.enable")
    for name, (w, h, scale, query) in {
            "library-desktop": (1440, 780, 2, ""),
            "library-mobile-manual": (430, 932, 2, ""),
            # TV mode's shows grid, the same demo library as show cards.
            "library-desktop-tv": (1440, 780, 2, "?mode=tv"),
    }.items():
        c.send("Emulation.setDeviceMetricsOverride", width=w, height=h,
               deviceScaleFactor=scale, mobile=(w < 700))
        c.send("Page.navigate", url=PAGE + query)
        time.sleep(1.6)
        ready = c.js("Array.from(document.images).every(i => i.complete && i.naturalWidth > 0)")
        print(name, "images ready:", ready)
        data = c.send("Page.captureScreenshot", format="jpeg", quality=90)["data"]
        path = os.path.join(SHOTS, name + ".jpg")
        with open(path, "wb") as fh:
            fh.write(base64.b64decode(data))
        print("wrote", path, os.path.getsize(path) // 1024, "KB")
finally:
    chrome.terminate()
