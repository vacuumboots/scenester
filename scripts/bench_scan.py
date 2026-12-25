#!/usr/bin/env python3
"""F2: beat-scan throughput experiments, one variant at a time.

Usage: python scripts/bench_scan.py <media file> [variant ...]

Every variant runs a full `beats.scan()` over the same file and prints the
seconds, the realtime factor and a digest of the signals. The audit's rule is
the reason the digest is printed: a faster scan that returns different beats is
a regression. "Identical" here means the same shot list (timestamps and their
8x8 grids), the same pauses and the same fades, and therefore the same merged
beat list.

Variants (run from the repo root or copy next to backend/ in the container):
  base    the commands as they ship today
  hwdec   -hwaccel vaapi -hwaccel_device /dev/dri/renderD128 before -i on the
          two video passes (decode on the Intel iGPU, frames come back to
          system memory for the filters; the audio pass is untouched)
  scaled  scale=640:-2 between blackdetect and select, so the scene score is
          computed on downscaled frames (0.30 was calibrated at full size, so
          this one is expected to change the cuts and fail the digest unless
          it proves otherwise)
  fps2    SAMPLE_FPS 3 -> 2 for the descriptor pass
"""

import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import beats  # noqa: E402

BASE_CUTS = beats.cuts_cmd
BASE_SAMPLE = beats.sample_cmd
BASE_FPS = beats.SAMPLE_FPS


def digest(sig):
    """What 'the same signals' means, as one comparable record."""
    shots = hashlib.sha256(repr([(s["s"], s["e"], s["grid"]) for s in sig["shots"]]).encode()).hexdigest()[:16]
    edge = hashlib.sha256(repr((sig["pauses"], sig["fades"])).encode()).hexdigest()[:16]
    merged = beats.merge_beats(sig["shots"], sig["pauses"], sig["fades"],
                               beats.PRESETS["default"])
    return {"shots": len(sig["shots"]), "shots_sha": shots,
            "edges_sha": edge, "beats": len(merged),
            "beats_sha": hashlib.sha256(repr(merged).encode()).hexdigest()[:16]}


def _hwdec(fn):
    def wrapped(path):
        cmd = fn(path)
        i = cmd.index("-i")
        return cmd[:i] + ["-hwaccel", "vaapi", "-hwaccel_device",
                          "/dev/dri/renderD128"] + cmd[i:]
    return wrapped


def _scaled_cuts(path):
    cmd = list(BASE_CUTS(path))
    i = cmd.index("-vf")
    chain = cmd[i + 1].replace("select='gt(scene,", "scale=640:-2,select='gt(scene,")
    cmd[i + 1] = chain
    return cmd


VARIANTS = {
    "base": lambda: None,
    "hwdec": lambda: (setattr(beats, "cuts_cmd", _hwdec(BASE_CUTS)),
                      setattr(beats, "sample_cmd", _hwdec(BASE_SAMPLE))),
    "scaled": lambda: setattr(beats, "cuts_cmd", _scaled_cuts),
    "fps2": lambda: setattr(beats, "SAMPLE_FPS", 2.0),
}


def reset():
    beats.cuts_cmd = BASE_CUTS
    beats.sample_cmd = BASE_SAMPLE
    beats.SAMPLE_FPS = BASE_FPS


def run(path, names):
    rows = []
    base = None
    for name in names:
        reset()
        VARIANTS[name]()
        started = time.time()
        sig = beats.scan(path)
        seconds = round(time.time() - started, 1)
        d = digest(sig)
        d.update({"variant": name, "seconds": seconds,
                  "duration": round(sig["duration"], 1),
                  "realtime_x": round(sig["duration"] / max(seconds, 0.1), 2)})
        if base is None and name == "base":
            base = d
        rows.append(d)
        print(json.dumps(d), flush=True)
        reset()
    if base:
        for r in rows:
            if r["variant"] == "base":
                continue
            same = (r["shots_sha"] == base["shots_sha"] and r["edges_sha"] == base["edges_sha"]
                    and r["beats_sha"] == base["beats_sha"])
            r["identical"] = same
            r["speedup"] = round(r["realtime_x"] / base["realtime_x"], 2) if base["realtime_x"] else None
            print(json.dumps({"variant": r["variant"], "identical": same,
                              "speedup": r["speedup"]}), flush=True)
    return rows


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    run(sys.argv[1], sys.argv[2:] or ["base"])
