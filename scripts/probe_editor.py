#!/usr/bin/env python3
"""Probe: open one film and print the selectors the screenshot script needs."""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import record_demo as rd

URL = os.environ.get("SCENESTER_URL", "").rstrip("/") + "/"
OUT = os.path.expanduser("~/.hermes/cache/scratch/probe-profile")

chrome = subprocess.Popen(
    [rd.CHROME, "--headless=new", f"--remote-debugging-port={rd.PORT}",
     f"--user-data-dir={OUT}", "--window-size=1440,1120",
     "--force-device-scale-factor=1", "--hide-scrollbars", "--no-first-run",
     "--no-default-browser-check", "about:blank"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    ws, host, scheme = rd.connect(URL)
    c = rd.CDP(ws)
    c.send("Page.enable")
    c.send("Runtime.enable")
    c.send("Emulation.setDeviceMetricsOverride", width=1440, height=1120,
           deviceScaleFactor=1, mobile=False)
    c.send("Page.navigate", url=URL)
    time.sleep(2)

    print("cards:", c.js("document.querySelectorAll('#library-grid .card').length"))
    # filter to pre-1930 (public domain) titles
    c.js("(() => { const s=document.querySelector('#search'); s.value='192';"
         " s.dispatchEvent(new Event('input',{bubbles:true})); })()")
    time.sleep(0.8)
    print("filtered cards:", c.js("document.querySelectorAll('#library-grid .card').length"))
    print("titles:", c.js("Array.from(document.querySelectorAll('#library-grid .card-name')).map(e=>e.textContent).join(' | ')"))

    c.js("document.querySelector('#library-grid .card').click()")
    for _ in range(120):
        if c.js("(() => { const v=document.querySelector('#preview-video');"
                " return !!v && v.readyState >= 2; })()"):
            break
        time.sleep(0.3)
    time.sleep(1.5)

    print("detail title:", c.js("document.querySelector('#detail-title').textContent"))
    print("video duration:", c.js("document.querySelector('#preview-video').duration"))

    # what's on the page: id + tag + a hint of text, for interactive bits
    js = """(() => {
      const out = [];
      document.querySelectorAll('[id]').forEach(el => {
        const r = el.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) return;
        const tag = el.tagName.toLowerCase();
        if (!['div','section','details','button','input','select','video','span','main'].includes(tag)) return;
        const id = el.id;
        if (!/line|beat|strip|nudge|snap|panel|search|quote|range|mark|mob|detail|video/.test(id)) return;
        out.push(id + '  <' + tag + '>  ' + Math.round(r.width) + 'x' + Math.round(r.height));
      });
      return out.join('\\n');
    })()"""
    print("--- elements ---")
    print(c.js(js))

    print("--- line rows:", c.js("document.querySelectorAll('.mob-line-row').length"),
          " beat rows:", c.js("document.querySelectorAll('.mob-beat-row').length"),
          " strip thumbs:", c.js("document.querySelectorAll('.strip-thumb, .filmstrip-thumb').length"))
finally:
    chrome.terminate()
