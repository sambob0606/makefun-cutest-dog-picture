# Cutest Dog Picture Showdown entry.
# Draws one charming dog portrait with pure standard-library code and
# writes it to /output/entry.png (1024x1024 PNG, well under 1 MiB).
#
# Technique: paint filled shapes with scanline spans on a 2x supersampled
# canvas, then box-downsample for smooth edges, and encode the PNG by
# hand (zlib + struct). No third-party packages, no network, no assets.

import binascii
import math
import os
import struct
import zlib

OUT_W = 1024
OUT_H = 1024
SCALE = 2  # supersampling factor for anti-aliased edges


class Canvas:
    """An RGB raster painted with horizontal spans."""

    def __init__(self, width, height):
        self.w = width
        self.h = height
        self.px = bytearray(width * height * 3)

    def span(self, y, x0, x1, color):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, x0)
        x1 = min(self.w - 1, x1)
        if x1 < x0:
            return
        start = (y * self.w + x0) * 3
        self.px[start:start + (x1 - x0 + 1) * 3] = bytes(color) * (x1 - x0 + 1)

    def blend_px(self, x, y, color, alpha):
        if x < 0 or y < 0 or x >= self.w or y >= self.h or alpha <= 0.0:
            return
        i = (y * self.w + x) * 3
        keep = 1.0 - alpha
        self.px[i] = int(self.px[i] * keep + color[0] * alpha)
        self.px[i + 1] = int(self.px[i + 1] * keep + color[1] * alpha)
        self.px[i + 2] = int(self.px[i + 2] * keep + color[2] * alpha)


def fill_ellipse(cv, cx, cy, rx, ry, color, rot_deg=0.0):
    """Filled ellipse, optionally rotated, via one span per row."""
    cx, cy, rx, ry = cx * SCALE, cy * SCALE, rx * SCALE, ry * SCALE
    if rot_deg == 0.0:
        y0 = int(math.floor(cy - ry))
        y1 = int(math.ceil(cy + ry))
        for y in range(y0, y1 + 1):
            t = (y + 0.5 - cy) / ry
            if abs(t) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - t * t)
            cv.span(y, int(math.ceil(cx - dx)), int(math.floor(cx + dx)), color)
        return
    ang = math.radians(rot_deg)
    c, s = math.cos(ang), math.sin(ang)
    ext_y = math.sqrt((rx * s) ** 2 + (ry * c) ** 2)
    a = (c / rx) ** 2 + (s / ry) ** 2
    y0 = int(math.floor(cy - ext_y))
    y1 = int(math.ceil(cy + ext_y))
    for y in range(y0, y1 + 1):
        yy = y + 0.5 - cy
        b = 2.0 * yy * c * s * (1.0 / rx ** 2 - 1.0 / ry ** 2)
        cc = (s * yy / rx) ** 2 + (c * yy / ry) ** 2 - 1.0
        disc = b * b - 4.0 * a * cc
        if disc < 0.0:
            continue
        root = math.sqrt(disc)
        xa = cx + (-b - root) / (2.0 * a)
        xb = cx + (-b + root) / (2.0 * a)
        cv.span(y, int(math.ceil(xa)), int(math.floor(xb)), color)


def soft_ellipse(cv, cx, cy, rx, ry, color, peak_alpha):
    """Alpha-blended ellipse with a feathered rim (glow, blush, shadow)."""
    cx, cy, rx, ry = cx * SCALE, cy * SCALE, rx * SCALE, ry * SCALE
    x0 = int(math.floor(cx - rx))
    x1 = int(math.ceil(cx + rx))
    y0 = int(math.floor(cy - ry))
    y1 = int(math.ceil(cy + ry))
    for y in range(y0, y1 + 1):
        ty = (y + 0.5 - cy) / ry
        for x in range(x0, x1 + 1):
            tx = (x + 0.5 - cx) / rx
            d = tx * tx + ty * ty
            if d >= 1.0:
                continue
            feather = 1.0 - d
            cv.blend_px(x, y, color, peak_alpha * feather * feather)


def fill_triangle(cv, p1, p2, p3, color):
    pts = [(p[0] * SCALE, p[1] * SCALE) for p in (p1, p2, p3)]
    ys = [p[1] for p in pts]
    y0 = int(math.floor(min(ys)))
    y1 = int(math.ceil(max(ys)))
    edges = [(pts[0], pts[1]), (pts[1], pts[2]), (pts[2], pts[0])]
    for y in range(y0, y1 + 1):
        yc = y + 0.5
        hits = []
        for (ax, ay), (bx, by) in edges:
            if (ay <= yc < by) or (by <= yc < ay):
                hits.append(ax + (yc - ay) * (bx - ax) / (by - ay))
        if len(hits) >= 2:
            cv.span(y, int(math.ceil(min(hits))), int(math.floor(max(hits))), color)


def smile_arc(cv, cx, cy, radius, width, color):
    """The lower half of a ring band: a simple smiling mouth."""
    cx, cy = cx * SCALE, cy * SCALE
    radius, width = radius * SCALE, width * SCALE
    x0 = int(cx - radius - width)
    x1 = int(cx + radius + width)
    y0 = int(cy - width)
    y1 = int(cy + radius + width)
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            dx = x + 0.5 - cx
            dy = y + 0.5 - cy
            if dy < 0:
                continue
            dist = math.hypot(dx, dy)
            if radius - width <= dist <= radius + width:
                cv.blend_px(x, y, color, 1.0)


def sparkle(cv, cx, cy, size, color):
    """A small four-point star from two thin crossed ellipses."""
    fill_ellipse(cv, cx, cy, size, size * 0.22, color)
    fill_ellipse(cv, cx, cy, size * 0.22, size, color)
    fill_ellipse(cv, cx, cy, size * 0.18, size * 0.18, (255, 255, 255))


def paint_background(cv):
    top = (255, 244, 226)
    bottom = (255, 209, 170)
    for y in range(cv.h):
        t = y / max(1, cv.h - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        cv.span(y, 0, cv.w - 1, color)
    # Warm halo behind the head so the portrait reads as lit, not flat.
    soft_ellipse(cv, 512, 470, 430, 400, (255, 252, 240), 0.55)
    soft_ellipse(cv, 512, 470, 300, 280, (255, 255, 248), 0.35)


def paint_dog(cv):
    fur = (246, 198, 142)
    fur_dark = (204, 138, 88)
    inner_ear = (236, 176, 146)
    cream = (255, 242, 218)
    ink = (52, 36, 26)

    # Soft ground shadow first, so everything else sits on top of it.
    soft_ellipse(cv, 512, 842, 330, 52, (214, 158, 112), 0.45)

    # Floppy ears behind the head, angled outward, shaded toward the tips.
    fill_ellipse(cv, 248, 440, 118, 215, fur_dark, rot_deg=16)
    fill_ellipse(cv, 776, 440, 118, 215, fur_dark, rot_deg=-16)
    fill_ellipse(cv, 262, 452, 66, 150, inner_ear, rot_deg=16)
    fill_ellipse(cv, 762, 452, 66, 150, inner_ear, rot_deg=-16)
    soft_ellipse(cv, 212, 600, 90, 90, (176, 112, 68), 0.35)
    soft_ellipse(cv, 812, 600, 90, 90, (176, 112, 68), 0.35)

    # Head, then a paler forehead patch and the muzzle. A soft rim of
    # light on the upper-left keeps the round head from looking flat.
    fill_ellipse(cv, 512, 500, 302, 272, fur)
    soft_ellipse(cv, 512, 330, 210, 120, (252, 218, 168), 0.6)
    soft_ellipse(cv, 340, 330, 150, 110, (255, 230, 190), 0.35)
    soft_ellipse(cv, 512, 700, 260, 130, (226, 168, 112), 0.35)
    fill_ellipse(cv, 512, 626, 152, 106, cream)
    # Whisker freckles on the muzzle, three a side.
    for fx, fy in ((452, 616), (440, 638), (460, 652),
                   (572, 616), (584, 638), (564, 652)):
        fill_ellipse(cv, fx, fy, 4, 3, (196, 152, 112))

    # A little tuft of fur on top.
    fill_ellipse(cv, 512, 232, 34, 52, fur, rot_deg=0)
    fill_ellipse(cv, 468, 246, 26, 42, fur, rot_deg=-24)
    fill_ellipse(cv, 556, 246, 26, 42, fur, rot_deg=24)

    # Blush cheeks.
    soft_ellipse(cv, 322, 596, 58, 36, (250, 158, 148), 0.55)
    soft_ellipse(cv, 702, 596, 58, 36, (250, 158, 148), 0.55)

    # Raised, happy brows: short arcs tilted up toward the middle.
    fill_ellipse(cv, 402, 402, 34, 7, (170, 112, 66), rot_deg=-10)
    fill_ellipse(cv, 622, 402, 34, 7, (170, 112, 66), rot_deg=10)

    # Big glossy eyes with two catchlights each.
    for ex in (402, 622):
        fill_ellipse(cv, ex, 482, 43, 55, ink)
        fill_ellipse(cv, ex - 13, 464, 13, 16, (255, 255, 255))
        fill_ellipse(cv, ex + 12, 500, 6, 7, (255, 255, 255))

    # Nose with a soft sheen.
    fill_ellipse(cv, 512, 588, 47, 33, (74, 46, 36))
    soft_ellipse(cv, 498, 578, 18, 10, (150, 110, 92), 0.7)

    # Smile, then a happy tongue poking out below it.
    fill_ellipse(cv, 512, 694, 54, 64, (246, 132, 142))
    fill_ellipse(cv, 512, 668, 54, 30, (246, 132, 142))
    soft_ellipse(cv, 512, 700, 30, 44, (252, 164, 170), 0.5)
    smile_arc(cv, 512, 606, 66, 6, ink)
    for yy in range(676 * SCALE, 736 * SCALE):
        cv.span(yy, 510 * SCALE, 513 * SCALE, (216, 96, 110))

    # Coral bow on the right ear: the one fresh, memorable detail.
    bow = (242, 112, 112)
    fill_triangle(cv, (724, 252), (652, 208), (660, 292), bow)
    fill_triangle(cv, (724, 252), (796, 208), (788, 292), bow)
    fill_ellipse(cv, 724, 252, 27, 27, (216, 84, 96))
    soft_ellipse(cv, 716, 244, 10, 8, (255, 170, 170), 0.6)

    # A few quiet sparkles, kept away from the face.
    sparkle(cv, 168, 208, 26, (255, 214, 150))
    sparkle(cv, 858, 322, 20, (255, 214, 150))
    sparkle(cv, 842, 700, 16, (255, 220, 160))


def downsample(cv):
    """Box-average the supersampled canvas down to the output size."""
    out = bytearray(OUT_W * OUT_H * 3)
    src = cv.px
    sw = cv.w
    for y in range(OUT_H):
        row_a = (2 * y) * sw * 3
        row_b = (2 * y + 1) * sw * 3
        dst = y * OUT_W * 3
        for x in range(OUT_W):
            i = row_a + 6 * x
            j = row_b + 6 * x
            o = dst + 3 * x
            out[o] = (src[i] + src[i + 3] + src[j] + src[j + 3]) >> 2
            out[o + 1] = (src[i + 1] + src[i + 4] + src[j + 1] + src[j + 4]) >> 2
            out[o + 2] = (src[i + 2] + src[i + 5] + src[j + 2] + src[j + 5]) >> 2
    return out


def png_chunk(tag, payload):
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", binascii.crc32(tag + payload) & 0xFFFFFFFF))


def write_png(path, pixels):
    raw = bytearray()
    stride = OUT_W * 3
    for y in range(OUT_H):
        raw.append(0)  # filter: none
        raw += pixels[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", OUT_W, OUT_H, 8, 2, 0, 0, 0)
    data = (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr)
            + png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + png_chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(data)
    return len(data)


def main():
    cv = Canvas(OUT_W * SCALE, OUT_H * SCALE)
    paint_background(cv)
    paint_dog(cv)
    pixels = downsample(cv)
    target = "/output/entry.png"
    try:
        os.makedirs("/output", exist_ok=True)
        size = write_png(target, pixels)
    except OSError:
        target = "entry.png"
        size = write_png(target, pixels)
    print("wrote %s (%d bytes, %dx%d)" % (target, size, OUT_W, OUT_H))


if __name__ == "__main__":
    main()
