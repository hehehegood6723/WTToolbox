"""Draw the WT空战辅助 cover: sky, clouds and a Su-30SM2 climbing to the right.

Run:  python tools/make_cover.py

The aircraft is drawn from a top-view planform (so it reads as a Flanker: long
nose, LERX, swept wings, canards, twin tails, twin nozzles, missiles under the
wings), shaded with a blue-grey camouflage, rotated so the nose points up-right,
and pasted on a procedural sky.  Text is drawn in the same pass so the cover is
a single image.

Output: ``src/airassist/assets/cover.png`` and ``icon.ico`` / ``icon_256.png``
"""

from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "src", "airassist", "assets")
W, H = 1200, 620

FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_REG = r"C:\Windows\Fonts\msyh.ttc"

# jet planform, nose at (0,-1) tail at (0,+1), half-width normalised to 1
FUSELAGE_RIGHT = [
    (0.000, -1.000), (0.030, -0.940), (0.050, -0.860), (0.062, -0.760),
    (0.070, -0.640), (0.078, -0.500), (0.084, -0.360), (0.088, -0.200),
    (0.092, -0.040), (0.096, 0.120), (0.100, 0.280), (0.100, 0.420),
    (0.094, 0.550), (0.084, 0.660), (0.074, 0.740), (0.070, 0.800),
]
WING_UPPER = [(0.080, -0.280), (0.340, 0.000), (0.600, 0.200), (0.660, 0.245)]
WING_LOWER = [(0.660, 0.245), (0.640, 0.360), (0.400, 0.400), (0.100, 0.405)]
CANARD = [(0.072, -0.520), (0.250, -0.400), (0.310, -0.350),
          (0.310, -0.265), (0.200, -0.300), (0.080, -0.340)]
TAILPLANE = [(0.082, 0.600), (0.300, 0.760), (0.340, 0.820),
             (0.340, 0.880), (0.220, 0.868), (0.086, 0.790)]
FIN = [(0.110, 0.400), (0.168, 0.470), (0.186, 0.800), (0.160, 0.845),
       (0.130, 0.780)]


def mirror(points):
    return [(-x, y) for x, y in points]


def poly_scaled(points, scale, offset):
    return [(offset[0] + x * scale, offset[1] + y * scale) for x, y in points]


def draw_jet(size: int = 1300) -> Image.Image:
    layer = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    scale = size
    cx, cy = size, size

    def P(points):
        return [(cx + x * scale, cy + y * scale) for x, y in points]

    def shape(points, fill):
        draw.polygon(P(points), fill=fill)

    body = "rgb(150, 163, 178)"
    wing = "rgb(132, 146, 162)"
    dark = "rgb(92, 104, 120)"
    edge = "rgb(196, 208, 222)"

    # fuselage: right half + mirrored
    shape(FUSELAGE_RIGHT, body)
    shape(mirror(FUSELAGE_RIGHT), body)

    # wings, canards, tailplanes, fins (both sides)
    for side in (1, -1):
        f = (lambda pts: pts) if side > 0 else mirror
        shape(f(WING_UPPER), wing)
        shape(f(WING_LOWER), dark)
        shape(f(CANARD), wing)
        shape(f(TAILPLANE), wing)
        shape(f(FIN), dark)

    # camouflage patches: a few rounded blobs clipped to the silhouette
    camo = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    camo_draw = ImageDraw.Draw(camo)
    for bx, by, rw, rh, col in (
        (-0.30, -0.62, 0.22, 0.10, "rgb(86, 98, 112)"),
        (0.42, -0.02, 0.30, 0.15, "rgb(176, 188, 202)"),
        (-0.52, 0.38, 0.26, 0.12, "rgb(86, 98, 112)"),
        (0.26, 0.52, 0.20, 0.09, "rgb(176, 188, 202)"),
        (0.00, -0.20, 0.10, 0.25, "rgb(120, 133, 148)"),
    ):
        camo_draw.ellipse(
            [cx + (bx - rw) * scale, cy + (by - rh) * scale,
             cx + (bx + rw) * scale, cy + (by + rh) * scale],
            fill=col,
        )
    camo = camo.filter(ImageFilter.GaussianBlur(3))
    # paint the patches only where they land on the aircraft: compositing with
    # the silhouette mask must not erase the rest of the layer
    from PIL import ImageChops

    combined = ImageChops.multiply(camo.getchannel("A"), layer.getchannel("A"))
    camo.putalpha(combined)
    layer = Image.alpha_composite(layer, camo)

    # leading-edge highlights
    for line in (WING_UPPER, CANARD, TAILPLANE, [(0.0, -1.0), (0.022, -0.955)],
                 [(0.0, -1.0), (-0.022, -0.955)]):
        draw.line(P(line), fill=edge, width=3)

    # canopy: a glass-blue elongated ellipse with a highlight
    draw.ellipse(
        [cx - 0.058 * scale, cy - 0.700 * scale,
         cx + 0.058 * scale, cy - 0.420 * scale],
        fill="rgb(46, 90, 130)",
    )
    draw.ellipse(
        [cx - 0.040 * scale, cy - 0.680 * scale,
         cx + 0.010 * scale, cy - 0.520 * scale],
        fill="rgb(120, 170, 210)",
    )
    # panel line down the spine
    draw.line(P([(0.0, -0.42), (0.0, 0.86)]), fill="rgb(110, 122, 138)", width=2)
    # wing root lines
    for side in (1, -1):
        draw.line(P([(side * 0.086, -0.21), (side * 0.66, 0.30)]),
                  fill="rgb(108, 120, 136)", width=2)

    # nozzles: twin dark circles with a warm core
    for side in (1, -1):
        nx, ny = cx + side * 0.052 * scale, cy + 0.895 * scale
        r = 0.048 * scale
        draw.ellipse([nx - r, ny - r * 0.8, nx + r, ny + r * 0.8], fill="rgb(34, 38, 44)")
        draw.ellipse([nx - r * 0.6, ny - r * 0.45, nx + r * 0.6, ny + r * 0.45],
                     fill="rgb(90, 70, 55)")
    # nose cone tip highlight
    draw.ellipse([cx - 0.012 * scale, cy - 1.0 * scale,
                  cx + 0.012 * scale, cy - 0.975 * scale], fill="rgb(70, 80, 94)")

    # under-wing missiles (R-77 style) on pylons
    for side in (1, -1):
        for px, py, length in ((0.30, 0.01, 0.30), (0.45, 0.12, 0.26)):
            x = cx + side * px * scale
            y = cy + py * scale
            half = 0.016 * scale
            draw.rounded_rectangle(
                [x - half, y - length * scale * 0.55, x + half, y + length * scale * 0.55],
                radius=half, fill="rgb(210, 214, 220)",
            )
            draw.polygon(
                [(x - half * 1.9, y + length * scale * 0.55),
                 (x - half, y + length * scale * 0.42),
                 (x + half, y + length * scale * 0.42),
                 (x + half * 1.9, y + length * scale * 0.55)],
                fill="rgb(170, 178, 188)",
            )
            # pylon
            draw.rectangle(
                [x - half * 0.6, y - length * scale * 0.10,
                 x + half * 0.6, y + length * scale * 0.18],
                fill="rgb(70, 80, 94)",
            )

    # faint exhaust glow behind the nozzles
    glow = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for side in (1, -1):
        nx, ny = cx + side * 0.052 * scale, cy + 0.96 * scale
        gd.ellipse([nx - 0.075 * scale, ny - 0.05 * scale,
                    nx + 0.075 * scale, ny + 0.25 * scale],
                   fill=(255, 150, 80, 90))
    glow = glow.filter(ImageFilter.GaussianBlur(18))
    layer = Image.alpha_composite(layer, glow)
    return layer


def sky(size) -> Image.Image:
    w, h = size
    image = Image.new("RGB", size, (0, 0, 0))
    pixels = image.load()
    for y in range(h):
        t = y / (h - 1)
        # deep blue at the top, pale towards the horizon
        if t < 0.55:
            tt = t / 0.55
            top, bottom = (18, 42, 84), (66, 116, 176)
        else:
            tt = (t - 0.55) / 0.45
            top, bottom = (66, 116, 176), (186, 208, 228)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * tt) for i in range(3))
        for x in range(w):
            pixels[x, y] = color

    # sun glow, upper right
    sun = Image.new("RGBA", size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sun)
    sd.ellipse([w * 0.70, -h * 0.55, w * 1.05, h * 0.35], fill=(255, 244, 220, 120))
    sun = sun.filter(ImageFilter.GaussianBlur(80))
    image = Image.alpha_composite(image.convert("RGBA"), sun)

    # clouds: soft white blobs, denser near the horizon
    clouds = Image.new("RGBA", size, (0, 0, 0, 0))
    cd = ImageDraw.Draw(clouds)
    import random
    rng = random.Random(20261220)
    for _ in range(26):
        cy_ = rng.uniform(h * 0.55, h * 0.98)
        cx_ = rng.uniform(-0.1, 1.1) * w
        rw = rng.uniform(0.10, 0.30) * w
        rh = rw * rng.uniform(0.12, 0.22)
        alpha = int(rng.uniform(40, 110))
        cd.ellipse([cx_ - rw, cy_ - rh, cx_ + rw, cy_ + rh],
                   fill=(240, 244, 250, alpha))
    clouds = clouds.filter(ImageFilter.GaussianBlur(18))
    image = Image.alpha_composite(image, clouds)
    return image.convert("RGB")


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    canvas = sky((W, H)).convert("RGBA")

    jet = draw_jet(660)
    # nose points up in the planform; rotate clockwise so it climbs to the right
    jet = jet.rotate(-35, resample=Image.BICUBIC, expand=True)
    # trim to the content and scale to fit the right half
    bbox = jet.getbbox()
    jet = jet.crop(bbox)
    target_h = int(H * 0.70)
    ratio = target_h / jet.height
    jet = jet.resize((int(jet.width * ratio), target_h), Image.LANCZOS)

    jx = int(W * 0.60 - jet.width * 0.45)
    jy = int(H * 0.50 - target_h * 0.50)

    # soft shadow under the jet for depth
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    alpha = jet.split()[3].point(lambda v: int(v * 0.35))
    shadow.paste((0, 30, 60), (jx + 18, jy + 26), alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    canvas = Image.alpha_composite(canvas, shadow)
    canvas.alpha_composite(jet, (jx, jy))

    # wordmark on the left
    draw = ImageDraw.Draw(canvas)
    title_font = ImageFont.truetype(FONT_BOLD, 78)
    sub_font = ImageFont.truetype(FONT_REG, 26)
    small_font = ImageFont.truetype(FONT_REG, 22)

    def text(pos, value, font, fill, anchor="la"):
        draw.text(pos, value, font=font, fill=fill, anchor=anchor, stroke_width=3,
                  stroke_fill=(8, 18, 34, 200))

    text((48, 212), "WT空战辅助", title_font, (244, 248, 255))
    text((50, 315), "0.0.2", sub_font, (255, 190, 90))
    text((50, 356), "雷达告警解码 · 当前座机数据", small_font, (206, 220, 236))

    out = os.path.join(OUT_DIR, "cover.png")
    canvas.convert("RGB").save(out, "PNG", optimize=True)
    print(f"  wrote {out} ({os.path.getsize(out):,} bytes)")

    # app icon: the aircraft on a sky-toned tile
    size = 512
    icon_bg = sky((size, size)).convert("RGBA")
    icon_jet = draw_jet(360)
    icon_jet = icon_jet.rotate(-35, resample=Image.BICUBIC, expand=True)
    icon_jet = icon_jet.crop(icon_jet.getbbox())
    want = int(size * 0.92)
    r = want / max(icon_jet.width, icon_jet.height)
    icon_jet = icon_jet.resize((int(icon_jet.width * r), int(icon_jet.height * r)),
                               Image.LANCZOS)
    icon_bg.alpha_composite(icon_jet, ((size - icon_jet.width) // 2,
                                      (size - icon_jet.height) // 2))
    icon_bg = icon_bg.resize((256, 256), Image.LANCZOS)
    icon_bg.save(os.path.join(OUT_DIR, "icon_256.png"), "PNG")
    icon_bg.save(os.path.join(OUT_DIR, "icon.ico"), sizes=[(16, 16), (24, 24),
                                                           (32, 32), (48, 48),
                                                           (64, 64), (128, 128),
                                                           (256, 256)])
    print(f"  wrote icon.png / icon.ico in {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
