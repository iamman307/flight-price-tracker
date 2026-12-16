"""Draw the PWA icons into site/icons/ (original artwork, no airline or brand logos).

    pip install -r requirements-dev.txt
    python scripts/make_icons.py            # writes site/icons/*.png

A white airplane seen from above, climbing to the upper right, over a short
falling price line, on the site's accent colour (``--accent`` in site/style.css).
Drawn at 4x and downsampled for smooth edges.

- icon-192.png / icon-512.png: rounded square on a transparent background
- icon-512-maskable.png: full-bleed square; the drawing stays inside the
  central 80% circle (the maskable "safe zone"), checked below
- apple-touch-icon.png: 180x180, opaque full-bleed square (iOS rounds it)
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "icons"
SCALE = 4

# right half of the airplane, nose up, in units of its length (y grows downwards)
_HALF = [
    (0.00, -0.50), (0.05, -0.44), (0.06, -0.14),   # nose, fuselage
    (0.47, 0.07), (0.47, 0.15), (0.06, 0.03),      # wing
    (0.05, 0.30), (0.20, 0.41), (0.20, 0.47),      # tailplane
    (0.03, 0.43), (0.00, 0.47),
]
PLANE = _HALF + [(-x, y) for x, y in reversed(_HALF[1:-1])]
ANGLE = 45            # degrees clockwise: nose to the upper right
PLANE_AT = (0.62, 0.38)  # centre of the airplane in the 0..1 content box
PLANE_SIZE = 0.78
# the falling price line, lower left of the content box
LINE = [(0.00, 0.76), (0.16, 0.86), (0.28, 0.80), (0.44, 0.99)]
WIDTH = 0.075         # stroke width, content-box units


def accent() -> str:
    css = (ROOT / "site" / "style.css").read_text(encoding="utf-8")
    m = re.search(r"--accent:\s*(#[0-9a-fA-F]{6})", css)
    if not m:
        sys.exit("site/style.css: --accent not found")
    return m.group(1)


def _plane_points():
    a = math.radians(ANGLE)
    ca, sa = math.cos(a), math.sin(a)
    cx, cy = PLANE_AT
    return [(cx + PLANE_SIZE * (x * ca - y * sa), cy + PLANE_SIZE * (x * sa + y * ca)) for x, y in PLANE]


def shapes(box: tuple[float, float, float]):
    """Plane polygon, price line and stroke width in icon units (0..1). box = (x0, y0, side)."""
    x0, y0, side = box
    plane = _plane_points()
    pad = WIDTH / 2
    xs = [p[0] for p in plane] + [p[0] - pad for p in LINE] + [p[0] + pad for p in LINE]
    ys = [p[1] for p in plane] + [p[1] - pad for p in LINE] + [p[1] + pad for p in LINE]
    lo_x, lo_y = min(xs), min(ys)
    w, h = max(xs) - lo_x, max(ys) - lo_y
    k = side / max(w, h)
    ox, oy = x0 + (side - w * k) / 2, y0 + (side - h * k) / 2
    f = lambda p: (ox + (p[0] - lo_x) * k, oy + (p[1] - lo_y) * k)  # noqa: E731
    return [f(p) for p in plane], [f(p) for p in LINE], WIDTH * k


def draw(size: int, *, box, rounded: bool, color: str) -> Image.Image:
    big = size * SCALE
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if rounded:
        d.rounded_rectangle([0, 0, big - 1, big - 1], radius=int(big * 0.22), fill=color)
    else:
        d.rectangle([0, 0, big, big], fill=color)
    plane, line, w = shapes(box)
    px = lambda p: (p[0] * big, p[1] * big)  # noqa: E731
    d.polygon([px(p) for p in plane], fill="white")
    lw = int(w * big)
    d.line([px(p) for p in line], fill=(255, 255, 255, 200), width=lw, joint="curve")
    r = lw / 2
    for p in (line[0], line[-1]):  # round caps
        x, y = px(p)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, 200))
    return img.resize((size, size), Image.LANCZOS)


def inside_safe_zone(box, radius=0.4) -> bool:
    plane, line, w = shapes(box)
    return (all(math.hypot(x - 0.5, y - 0.5) <= radius for x, y in plane)
            and all(math.hypot(x - 0.5, y - 0.5) + w / 2 <= radius for x, y in line))


NORMAL = (0.17, 0.17, 0.66)
MASKABLE = (0.24, 0.24, 0.52)


def main() -> int:
    color = accent()
    assert inside_safe_zone(MASKABLE), "maskable drawing leaves the 80% safe zone"
    OUT.mkdir(parents=True, exist_ok=True)
    out = {
        "icon-192.png": draw(192, box=NORMAL, rounded=True, color=color),
        "icon-512.png": draw(512, box=NORMAL, rounded=True, color=color),
        "icon-512-maskable.png": draw(512, box=MASKABLE, rounded=False, color=color),
        # iOS ignores transparency (shows black), so this one is opaque RGB
        "apple-touch-icon.png": draw(180, box=NORMAL, rounded=False, color=color).convert("RGB"),
    }
    for name, img in out.items():
        img.save(OUT / name, optimize=True)
        print(f"site/icons/{name} {img.size[0]}x{img.size[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
