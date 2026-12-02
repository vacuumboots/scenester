"""Mean RGB of one frame, for the green-encode check.

Pure green (the i965 hwdownload bug) reads roughly R=0 G=190 B=0. Correct output
has all three channels within about ten of each other.

    docker cp scripts/frame-colour.py scenester:/tmp/frame-colour.py
    docker exec scenester python /tmp/frame-colour.py /tmp/clips/_frame.png
"""
import sys

from PIL import Image

img = Image.open(sys.argv[1]).convert("RGB")
w, h = img.size
# Centre crop, so letterboxing does not drag the mean toward black.
box = img.crop((w // 4, h // 4, w * 3 // 4, h * 3 // 4))
raw = box.tobytes()
n = len(raw) // 3
r = sum(raw[0::3]) / n
g = sum(raw[1::3]) / n
b = sum(raw[2::3]) / n
print(f"R={r:.1f} G={g:.1f} B={b:.1f}")
