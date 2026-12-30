#!/usr/bin/env python3
"""Assemble the README demo loop from the frames record_demo.py captured.

Animated WebP, not GIF: the same 880px, ~9 fps loop is ~0.4 MB instead of
~4 MB, and GitHub serves README images from the repo raw proxy byte for byte,
so the animation plays inline exactly like a GIF.

    python3 scripts/assemble_demo.py            # ./demo/frames -> screenshots/demo.webp
    python3 scripts/assemble_demo.py --gif      # classic GIF via ffmpeg, if a viewer needs it

Needs Pillow for the WebP path. Frames are f%05d.png at 1440x1120 from
record_demo.py; each holds for FRAME_INTERVAL seconds.
"""

import argparse
import glob
import os
import subprocess

from PIL import Image

FRAME_INTERVAL = 0.11  # matches record_demo.py
WIDTH = 880
QUALITY = 70


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", default="demo/frames")
    ap.add_argument("--out", default="screenshots/demo.webp")
    ap.add_argument("--gif", action="store_true",
                    help="write an optimised GIF via ffmpeg instead of WebP")
    args = ap.parse_args()

    paths = sorted(glob.glob(os.path.join(args.frames, "f*.png")))
    if not paths:
        raise SystemExit(f"no frames in {args.frames} - run scripts/record_demo.py first")

    if args.gif:
        subprocess.run(
            ["ffmpeg", "-y", "-framerate", str(round(1 / FRAME_INTERVAL)),
             "-i", os.path.join(args.frames, "f%05d.png"),
             "-vf", f"scale={WIDTH}:-1:flags=lanczos,split[a][b];"
                    "[a]palettegen=max_colors=128:stats_mode=diff[p];"
                    "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
             "-loop", "0", args.out],
            check=True,
        )
    else:
        frames = []
        for p in paths:
            im = Image.open(p).convert("RGB")
            h = round(im.height * WIDTH / im.width)
            frames.append(im.resize((WIDTH, h), Image.LANCZOS))
        ms = round(FRAME_INTERVAL * 1000)
        frames[0].save(args.out, save_all=True, append_images=frames[1:],
                       duration=[ms] * len(frames), loop=0,
                       quality=QUALITY, method=4)

    print(f"{args.out}: {os.path.getsize(args.out) // 1024} KB, {len(paths)} source frames")


if __name__ == "__main__":
    main()
