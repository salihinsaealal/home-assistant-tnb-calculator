"""Turn the rendered PNGs into the card's pictures.

python3 pack.py <folder with PNGs> <folder for WebPs>

A whole house for each light, and for each variant only what differs from it, cut to one box
for all lights. Prints the boxes and sizes, and stops when they are too big or a patch does not fit.
"""
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

LIGHTS = ["day", "dusk", "night", "grey"]
VARIANTS = ["nosolar", "raya", "cny", "dee", "mer", "xmas"]
MOST = 1_550_000
src, out = map(Path, sys.argv[1:3]); out.mkdir(exist_ok=True, parents=True)
load = lambda n: Image.open(src / f"{n}.png").convert("RGBA")
flat = lambda im, c: np.asarray(Image.alpha_composite(Image.new("RGBA", im.size, c), im)).astype(int)[..., :3]
total, boxes, bad = 0, {}, []

def save(im, name, q):
    global total
    im.save(out / f"house-{name}.webp", quality=q, alpha_quality=85, method=6)
    n = (out / f"house-{name}.webp").stat().st_size; total += n; return n

base = {l: load(f"base-{l}") for l in LIGHTS}
W, H = base["day"].size
print("base", {l: save(base[l], l, 80) for l in LIGHTS})
for v in VARIANTS:
    pics, masks = {}, {}
    for l in LIGHTS:
        im = pics[l] = load(f"{v}-{l}")
        d = np.max([np.abs(flat(im, c) - flat(base[l], c)).max(-1) for c in ("black", "white")], 0)
        m = Image.fromarray(np.where(d > (5 if l == "night" else 9), 255, 0).astype("uint8"))
        m = m.filter(ImageFilter.MedianFilter(5)).filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(2.5))
        masks[l] = m
    bs = [m.point(lambda p: 255 if p > 2 else 0).getbbox() for m in masks.values()]
    x0, y0, x1, y1 = min(b[0] for b in bs) // 2 * 2, min(b[1] for b in bs) // 2 * 2, -(-max(b[2] for b in bs) // 2) * 2, -(-max(b[3] for b in bs) // 2) * 2
    boxes[v] = [x0, y0, x1 - x0, y1 - y0]; sizes = {}
    for l in LIGHTS:
        p = pics[l].copy(); a = np.asarray(p.getchannel("A")).astype(float) * np.asarray(masks[l]) / 255
        p.putalpha(Image.fromarray(a.round().astype("uint8"))); p = p.crop((x0, y0, x1, y1)); sizes[l] = save(p, f"{l}-{v}", 80)
        whole = base[l].copy(); whole.alpha_composite(p, (x0, y0))
        e = np.abs(flat(whole, "#a5c6de") - flat(pics[l], "#a5c6de")).max(-1)
        # The leaves of the tree have half-transparent edges, which come out a little darker. What is missing differs much more.
        if (e > 24).mean() > .002 or (e > 120).sum() > 4: bad.append(f"{v}-{l}: {(e > 24).mean():.3%} of the pixels are off, {(e > 120).sum()} by much")
    print(v, boxes[v], sizes)
print("total", total)
(out / "pictures.json").write_text(json.dumps({"size": [W, H], "boxes": boxes}))
if total > MOST: bad.append(f"{total} bytes, more than {MOST}")
if bad: sys.exit("\n".join(bad))
