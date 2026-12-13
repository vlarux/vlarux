"""Slice a tall full-page screenshot into viewport-sized strips for section-by-section review."""

import os
import sys

from PIL import Image

src = sys.argv[1]
h = int(sys.argv[2]) if len(sys.argv) > 2 else 1400
out = sys.argv[3] if len(sys.argv) > 3 else os.path.join("qa", "strips")
os.makedirs(out, exist_ok=True)

parts = os.path.normpath(src).split(os.sep)
stem = "-".join(parts[-3:]).rsplit(".", 1)[0] if len(parts) >= 3 else os.path.basename(src).rsplit(".", 1)[0]

im = Image.open(src)
w, total = im.size
n = 0
for y in range(0, total, h):
    box = (0, y, w, min(y + h, total))
    n += 1
    name = os.path.join(out, f"{stem}-{n:02d}.png")
    im.crop(box).save(name)
    print(name, box)
print(f"{stem}: {w}x{total}px -> {n} strips of {h}px")
