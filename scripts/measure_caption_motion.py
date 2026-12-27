#!/usr/bin/env python3
"""Measure what caption motion really draws, frame by frame.

Renders the app's own generated ASS (captions.caption_burn) onto a black
1920x1024 source at 23.976 fps and prints, per frame, the text bounding box and
the mean luminance of the caption band. The numbers in docs/CAPTION-MOTION.md
came from this.

Needs ffmpeg with libass and Pillow, so run it in the image:

    docker cp scripts/measure_caption_motion.py scenester:/tmp/
    docker exec -e PYTHONPATH=/app -w /app scenester python /tmp/measure_caption_motion.py
"""
import os
import subprocess
import sys

sys.path.insert(0, os.environ.get("SCENESTER_APP", "/app"))
import captions  # noqa: E402
from PIL import Image  # noqa: E402

OUT = os.environ.get("MOTION_OUT", "/tmp/motion-measure")

CASES = [
    # name, motion, size, entries, seconds
    ("pop_medium", "pop", "medium",
     [{"start": 0.0, "end": 3.0, "text": "SAMPLE CAPTION TEXT"}], 0.5),
    ("pop_large", "pop", "large",
     [{"start": 0.0, "end": 3.0, "text": "SAMPLE CAPTION TEXT"}], 0.5),
    ("pop_two_chunks", "pop", "medium",
     [{"start": 0.0, "end": 0.8, "text": "SAMPLE CAPTION TEXT"},
      {"start": 0.8, "end": 1.6, "text": "LIKE THAT."}], 1.1),
    ("fade_large", "fade", "large",
     [{"start": 0.0, "end": 1.0, "text": "SAMPLE CAPTION TEXT"}], 1.1),
    ("reveal_large", "reveal", "large",
     [{"start": 0.0, "end": 1.5, "text": "SAMPLE CAPTION TEXT"}], 1.6),
    ("rise_large", "rise", "large",
     [{"start": 0.0, "end": 0.5, "text": "SAMPLE CAPTION TEXT"}], 0.5),
    ("none_large", "none", "large",
     [{"start": 0.0, "end": 3.0, "text": "SAMPLE CAPTION TEXT"}], 0.5),
]


def render(name, motion, size, entries, seconds):
    ass = captions.caption_burn(entries, 0.0, max(e["end"] for e in entries),
                               3, "white", "bottom", size, "outline",
                               "yellow", motion)
    if not ass:
        raise SystemExit(f"{name}: caption_burn returned None")
    ap = os.path.join(OUT, name + ".ass")
    open(ap, "w", encoding="utf-8").write(ass)
    d = os.path.join(OUT, name)
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
        "-i", "color=c=black:s=1920x1024:r=24000/1001",
        "-vf", f"subtitles={ap}", "-t", str(seconds), "-start_number", "0",
        os.path.join(d, "f_%03d.png"),
    ], check=True)
    return d


def stats(path):
    im = Image.open(path).convert("L")
    w, h = im.size
    px = im.load()
    minx, maxx, miny, maxy = w, -1, h, -1
    total = 0
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            v = px[x, y]
            if v > 16:
                total += v
                if v > 128:
                    minx = min(minx, x)
                    maxx = max(maxx, x)
                    miny = min(miny, y)
                    maxy = max(maxy, y)
    box = (maxx - minx + 1 if maxx >= 0 else 0,
           maxy - miny + 1 if maxy >= 0 else 0)
    return box, total / 1000.0


def main():
    os.makedirs(OUT, exist_ok=True)
    print("pop tags :", captions._MOTION_TAGS["pop"].replace(chr(92), "<bs>"))
    print("fade tags:", captions._MOTION_TAGS["fade"].replace(chr(92), "<bs>"))
    for name, motion, size, entries, seconds in CASES:
        d = render(name, motion, size, entries, seconds)
        print(f"\n== {name} ({motion}, {size})")
        for i, fn in enumerate(sorted(os.listdir(d))):
            (w, h), lum = stats(os.path.join(d, fn))
            t = i * 1000 / (24000 / 1001)
            print(f"  t={t:6.1f}ms  box {w}x{h}  lum={lum:8.1f}")


if __name__ == "__main__":
    main()
