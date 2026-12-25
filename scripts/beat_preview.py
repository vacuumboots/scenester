#!/usr/bin/env python3
"""Beat contact sheet -- the prototype that decides whether a "scene" is real.

WHAT THIS IS
    A measurement tool. It takes one video, finds the camera cuts, groups the
    cuts into *beats* with three cheap signals (colour change, silence, fades),
    and writes an HTML sheet with one card per beat so a human can look at 24
    covers and answer a single question: is each of these a scene?

WHAT THIS IS NOT
    Not app code, not imported by the server, not part of the image. It exists to
    produce the numbers quoted in ROADMAP.md P2.5 and docs/ARCHITECTURE.md, and
    to gate the feature before any UI is built. Deleting it deletes the evidence.

DEPS (deliberately not in backend/requirements.txt)
    scenedetect>=0.7, numpy, opencv-python-headless. The app version of this
    descriptor (Task 3 in the plan) uses numpy only; this script computes both so
    the two can be compared on the same film.

USAGE
    python3 scripts/beat_preview.py episode.mkv -o /tmp/beat.html
    python3 scripts/beat_preview.py episode.mkv --srt episode.en.srt --preset default
    python3 scripts/beat_preview.py episode.mkv --json /tmp/beats.json

    Exit code is 0 even when beat counts look wrong; read the stdout table.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import statistics
import subprocess
import sys
from dataclasses import asdict, dataclass

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import beats  # noqa: E402  (the app's own stderr parser; see ROADMAP P2)

# ── tuning defaults, matching the measurements in the plan ───────────────────
PAUSE_DB = -32          # silencedetect noise floor; -32 dB suits drama
PAUSE_MIN = 1.5         # seconds of silence that counts as a scene break
FADE_MIN = 0.4          # seconds of black that counts as a fade
GRID_THRESHOLDS = {"fewer": 0.20, "default": 0.15, "more": 0.12}
HSV_THRESHOLDS = {"fewer": 0.55, "default": 0.45, "more": 0.35}
MIN_BEAT = 20.0         # never emit a beat shorter than this: at 10 s the merge
                        # split single scenes at every pause inside a room
MAX_BEAT = 90.0         # close a beat here even with no other signal


@dataclass
class Shot:
    s: float
    e: float
    grid: list        # 8x8x3 mean RGB, 0-1
    hsv: list         # 32x16 H/S histogram, L1-normalised


@dataclass
class Beat:
    s: float
    e: float
    n: int            # shots in the beat
    why: str          # vis | pause | fade | max | end
    thumb: float      # timestamp to use for the cover image
    line: str = ""    # first subtitle line inside the beat, if one exists


# ── media probes ────────────────────────────────────────────────────────────

def duration_of(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True).stdout.strip()
    return float(out or 0.0)


def detect_shots(path: str) -> list[tuple[float, float]]:
    """Adaptive detector: handles hard cuts and fades, unlike plain content mode."""
    from scenedetect import AdaptiveDetector, SceneManager, open_video

    video = open_video(path)
    sm = SceneManager()
    sm.add_detector(AdaptiveDetector())
    sm.detect_scenes(video)
    return [(a.seconds, b.seconds) for a, b in sm.get_scene_list()]


def descriptors(path: str, shots: list[tuple[float, float]], width: int = 160):
    """One frame per shot, read in a single sequential decode pass.

    Sequential rather than per-shot seeking: 600 seeks cost minutes, one pass
    costs seconds, and we need the JPEG anyway for the contact sheet.
    """
    fps = cv2.VideoCapture(path).get(cv2.CAP_PROP_FPS) or 25.0
    targets = []
    for s, _e in shots:
        targets.append(int(round(s * fps)))
    cap = cv2.VideoCapture(path)
    grids, hsvs, jpegs, idx, want = [], [], [], 0, 0
    while want < len(targets):
        ok, frame = cap.read()
        if not ok:
            break
        if idx >= targets[want]:
            small = cv2.resize(frame, (width, max(2, int(width * frame.shape[0] / frame.shape[1]))))
            h, w = small.shape[:2]
            gh, gw = h // 8, w // 8
            grid = small[:gh * 8, :gw * 8].reshape(8, gh, 8, gw, 3).mean(axis=(1, 3))
            grids.append((grid[:, :, ::-1] / 255.0).astype(np.float32).flatten().tolist())  # BGR -> RGB
            hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [32, 16], [0, 180, 0, 256])
            hsvs.append(cv2.normalize(hist, hist).flatten().astype(np.float32).tolist())
            okj, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 72])
            jpegs.append(buf.tobytes() if okj else b"")
            want += 1
        idx += 1
    cap.release()
    return grids, hsvs, jpegs


def audio_markers(path: str) -> tuple[list, list]:
    """Pauses and fades, parsed by the scan's own regexes.

    The two ffmpeg passes stay here (this is a probe, not the scan), but the
    stderr parsing is `beats.parse_stderr`, so the contact sheet reads the same
    silence and black boundaries the app's beat index does.
    """
    out = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "info", "-i", path, "-vn",
         "-af", f"silencedetect=noise={PAUSE_DB}dB:d={PAUSE_MIN}",
         "-f", "null", "-"],
        capture_output=True, text=True).stderr
    _, pauses, _ = beats.parse_stderr(out)

    out = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "info", "-i", path,
         "-vf", f"blackdetect=d={FADE_MIN}:pix_th=0.12", "-an", "-f", "null", "-"],
        capture_output=True, text=True).stderr
    _, _, fades = beats.parse_stderr(out)
    return pauses, fades


def subtitle_lines(path: str | None) -> list[tuple[float, str]]:
    """Just enough SRT to caption a card. The app uses plex._find_subtitle_path."""
    if not path:
        return []
    text = open(path, encoding="utf-8", errors="replace").read()
    out = []
    for block in re.split(r"\n\s*\n", text):
        m = re.search(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*", block)
        if not m:
            continue
        t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000
        body = " ".join(ln.strip() for ln in block.splitlines()[2:] if ln.strip())
        body = re.sub(r"<[^>]+>", "", body)
        if body:
            out.append((t, body))
    return out


# ── the merge itself: the part that ports to backend/scenes.py unchanged ─────

def dist(a, b, key: str) -> float:
    a = np.asarray(a, np.float32)
    b = np.asarray(b, np.float32)
    if key == "hsv":
        return float(cv2.compareHist(a, b, cv2.HISTCMP_BHATTACHARYYA))
    return float(np.abs(a - b).mean())          # mean abs difference on the grid


def merge_beats(shots, pauses, fades, thr, key="grid",
                min_beat=MIN_BEAT, max_beat=MAX_BEAT) -> list[Beat]:
    """Greedy grouping against the running centroid of the current beat.

    Comparing to the previous shot is the wrong question ("did the view
    change?", which is true at every cut). Comparing to the centroid asks "has
    the place changed?", which is what a scene boundary is.
    """
    beats: list[Beat] = []
    start, first, cnt = shots[0].s, 0, 1
    acc = np.asarray(shots[0].__dict__[key], np.float32).copy()

    for i in range(1, len(shots)):
        t = shots[i].s
        held = t - start
        vd = dist(acc / cnt, shots[i].__dict__[key], key)
        pause = any(s <= t + 0.4 and e >= t - 0.6 for s, e in pauses)
        fade = any(s <= t and e >= t - 0.5 for s, e in fades)
        why = None

        if held >= max_beat:
            why = "max"
        elif (vd > thr or pause or fade) and held >= min_beat:
            why = "fade" if fade else ("pause" if pause and vd <= thr else "vis")

        if why:
            beats.append(Beat(start, t, i - first, why, shots[(first + i - 1) // 2].s))
            start, first, cnt = t, i, 1
            acc = np.asarray(shots[i].__dict__[key], np.float32).copy()
        else:
            acc = acc + np.asarray(shots[i].__dict__[key], np.float32)
            cnt += 1

    beats.append(Beat(start, shots[-1].e, len(shots) - first, "end",
                      shots[(first + len(shots) - 1) // 2].s))
    return beats


def attach_lines(beats: list[Beat], lines) -> None:
    for b in beats:
        for t, text in lines:
            if b.s <= t < b.e:
                b.line = text[:110]
                break


# ── the artifact ────────────────────────────────────────────────────────────

def _tc(t: float) -> str:
    return "%d:%02d" % (int(t) // 60, int(t) % 60)


def build_html(beats, thumb_jpeg: dict, title: str, meta: dict) -> str:
    cards = []
    for i, b in enumerate(beats):
        img = base64.b64encode(thumb_jpeg.get(b.thumb, b"")).decode()
        line = f'<p class="line">“{b.line}”</p>' if b.line else ""
        cards.append(f"""
      <figure class="card">
        <img src="data:image/jpeg;base64,{img}" alt="Beat {i+1} at {_tc(b.s)}" loading="lazy">
        <figcaption>
          <div class="row"><span class="idx">{i+1}</span>
            <span class="tc">{_tc(b.s)} → {_tc(b.e)}</span>
            <span class="dur">{b.e - b.s:.0f}s</span></div>
          <div class="row muted"><span>{b.n} shot{'s' if b.n != 1 else ''}</span>
            <span class="why why-{b.why}">{b.why}</span></div>
          {line}
        </figcaption>
      </figure>""")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — beat contact sheet</title>
<style>
  :root {{ color-scheme: dark; --bg:#1d2021; --panel:#282828; --text:#ebdbb2;
           --muted:#a89984; --gold:#d79921; --green:#b8bb26; --red:#fb4934; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:20px; background:var(--bg); color:var(--text);
          font:14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
  header {{ margin-bottom:18px; }}
  h1 {{ font-size:17px; margin:0 0 4px; font-weight:600; }}
  .meta {{ color:var(--muted); font-size:12px; }}
  .grid {{ display:grid; gap:14px; grid-template-columns:repeat(auto-fill, minmax(255px, 1fr)); }}
  .card {{ margin:0; background:var(--panel); border-radius:10px; overflow:hidden;
           border:1px solid #3c3836; }}
  .card img {{ display:block; width:100%; aspect-ratio:16/9; object-fit:cover; background:#111; }}
  figcaption {{ padding:8px 10px 10px; }}
  .row {{ display:flex; gap:8px; align-items:baseline; justify-content:space-between; }}
  .idx {{ color:var(--gold); font-weight:700; font-variant-numeric:tabular-nums; }}
  .tc {{ font-variant-numeric:tabular-nums; }}
  .dur {{ color:var(--muted); font-variant-numeric:tabular-nums; }}
  .muted {{ color:var(--muted); font-size:12px; margin-top:2px; }}
  .why {{ font-size:10px; text-transform:uppercase; letter-spacing:.06em;
          padding:1px 5px; border-radius:4px; background:#3c3836; }}
  .why-vis {{ color:var(--green); }} .why-pause {{ color:var(--gold); }}
  .why-fade {{ color:#83a598; }} .why-max {{ color:var(--red); }}
  .why-end {{ color:var(--muted); }}
  .line {{ margin:6px 0 0; font-size:12.5px; color:var(--text); opacity:.92;
           display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }}
</style></head>
<body>
<header>
  <h1>{title}</h1>
  <div class="meta">{meta['beats']} beats · median {meta['median']:.1f}s ·
    {meta['shots']} shots · {meta['duration']:.0f}s source ·
    detector {meta['detector']} · preset {meta['preset']}</div>
</header>
<div class="grid">{''.join(cards)}
</div></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("-o", "--out", default=None, help="HTML path (default <video>-beats.html)")
    ap.add_argument("--json", dest="json_out", default=None, help="also dump the index JSON here")
    ap.add_argument("--srt", default=None, help="sidecar subtitles, for the caption line")
    ap.add_argument("--preset", choices=list(GRID_THRESHOLDS), default="default")
    ap.add_argument("--compare", action="store_true",
                    help="also report beat counts for the HSV baseline")
    args = ap.parse_args()

    shots_ts = detect_shots(args.video)
    grids, hsvs, jpegs = descriptors(args.video, shots_ts)
    shots = [Shot(s, e, g, h) for (s, e), g, h in zip(shots_ts, grids, hsvs, strict=True)]
    pauses, fades = audio_markers(args.video)
    lines = subtitle_lines(args.srt)

    print("%s: %d shots, %d pauses, %d fades, %.0fs"
          % (args.video, len(shots), len(pauses), len(fades), duration_of(args.video)))

    # threshold -> beats, for both descriptors, so the numpy-only port can be
    # judged against the OpenCV baseline on the same film (plan Task 3)
    for key, table in (("grid", GRID_THRESHOLDS), ("hsv", HSV_THRESHOLDS)):
        row = []
        for name, thr in table.items():
            b = merge_beats(shots, pauses, fades, thr, key=key)
            row.append("%s %d/%.0fs" % (name, len(b),
                                        statistics.median([x.e - x.s for x in b])))
        print("  %-4s  %s" % (key, "   ".join(row)))

    beats = merge_beats(shots, pauses, fades,
                        (GRID_THRESHOLDS if not args.compare else HSV_THRESHOLDS)[args.preset],
                        key="hsv" if args.compare else "grid")
    attach_lines(beats, lines)
    print("  chosen: %d beats, median %.1fs, %d forced by max length"
          % (len(beats), statistics.median([b.e - b.s for b in beats]),
             sum(1 for b in beats if b.why == "max")))

    thumb_jpeg = {}
    for b in beats:
        best, bestd = 0, 1e9
        for i, sh in enumerate(shots):
            if abs(sh.s - b.thumb) < bestd:
                best, bestd = i, abs(sh.s - b.thumb)
        thumb_jpeg[b.thumb] = jpegs[best]

    out = args.out or (args.video.rsplit(".", 1)[0] + "-beats.html")
    html = build_html(beats, thumb_jpeg, args.video.split("/")[-1],
                      {"beats": len(beats), "shots": len(shots),
                       "median": statistics.median([b.e - b.s for b in beats]),
                       "duration": duration_of(args.video),
                       "detector": "adaptive", "preset": args.preset})
    open(out, "w", encoding="utf-8").write(html)
    print("  wrote %s (%.1f KB)" % (out, len(html) / 1024))

    if args.json_out:
        idx = {"version": 1, "generated_by": "beat_preview.py",
               "duration": duration_of(args.video),
               "shots": [{"s": s.s, "e": s.e, "grid": s.grid, "hsv": s.hsv} for s in shots],
               "pauses": pauses, "fades": fades,
               "beats": {"fewer": [asdict(b) for b in merge_beats(shots, pauses, fades, GRID_THRESHOLDS["fewer"])],
                         "default": [asdict(b) for b in merge_beats(shots, pauses, fades, GRID_THRESHOLDS["default"])],
                         "more": [asdict(b) for b in merge_beats(shots, pauses, fades, GRID_THRESHOLDS["more"])]}}
        json.dump(idx, open(args.json_out, "w"), indent=1)
        print("  wrote %s (re-mergeable without re-decoding: descriptors included)" % args.json_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
