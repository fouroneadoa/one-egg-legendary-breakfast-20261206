#!/usr/bin/env python3
"""One Egg, One Legendary Breakfast -- entry program.

Draws ONE picture (1024x1024 PNG) of a breakfast made from a single egg
and plain kitchen ingredients, using only the Python standard library.
No photograph, no stock image, no network: every pixel is computed by
this program, deterministically, so two runs are byte-identical.

The picture is the entry: the judge compares it pairwise against other
plates on appetite, on how resourcefully one egg is stretched by plain
kitchen ingredients, on the strength of the idea, and on the craft of
the plate and the shot.

Variants (env EGG_VARIANT, default d1):
  d1  YOLK RIVER FRIED RICE -- one fried egg, yolk cut open, golden
      yolk flowing like sauce over leftover fried rice.
  d2  CRISPY-EDGE EGG ON TOAST -- lacy browned white, glossy yolk,
      chilli-oil drizzle, tomato, coffee.
  d3  ONE-EGG SHAKSHUKA -- one poached egg simmered in tomato-pepper
      sauce, bread soldiers for dipping.
"""
import math
import os
import random
import struct
import zlib

W = 1024
H = 1024


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _lerp(a, b, t):
    return a + (b - a) * t


def _lerp_color(c1, c2, t):
    return (int(_lerp(c1[0], c2[0], t)),
            int(_lerp(c1[1], c2[1], t)),
            int(_lerp(c1[2], c2[2], t)))


def _darken(c, f):
    return (int(c[0] * f), int(c[1] * f), int(c[2] * f))


class Canvas:
    """RGB canvas stored as one bytearray; all drawing is scanline based."""

    def __init__(self, w=W, h=H):
        self.w = w
        self.h = h
        self.px = bytearray(w * h * 3)

    def set(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            o = (y * self.w + x) * 3
            self.px[o] = c[0]
            self.px[o + 1] = c[1]
            self.px[o + 2] = c[2]

    def blend(self, x, y, c, a):
        if 0 <= x < self.w and 0 <= y < self.h and a > 0:
            if a >= 255:
                self.set(x, y, c)
                return
            o = (y * self.w + x) * 3
            inv = 255 - a
            self.px[o] = (c[0] * a + self.px[o] * inv) // 255
            self.px[o + 1] = (c[1] * a + self.px[o + 1] * inv) // 255
            self.px[o + 2] = (c[2] * a + self.px[o + 2] * inv) // 255

    def hspan(self, y, x0, x1, c):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w, int(x1))
        if x1 <= x0:
            return
        base = y * self.w * 3
        self.px[base + x0 * 3: base + x1 * 3] = bytes(c) * (x1 - x0)

    def hspan_blend(self, y, x0, x1, c, a):
        if y < 0 or y >= self.h or a <= 0:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w, int(x1))
        if x1 <= x0:
            return
        if a >= 255:
            self.hspan(y, x0, x1, c)
            return
        inv = 255 - a
        base = y * self.w * 3
        for x in range(x0, x1):
            o = base + x * 3
            self.px[o] = (c[0] * a + self.px[o] * inv) // 255
            self.px[o + 1] = (c[1] * a + self.px[o + 1] * inv) // 255
            self.px[o + 2] = (c[2] * a + self.px[o + 2] * inv) // 255

    def rect(self, x0, y0, x1, y1, c, alpha=None):
        for y in range(max(0, int(y0)), min(self.h, int(y1))):
            if alpha is None:
                self.hspan(y, x0, x1, c)
            else:
                self.hspan_blend(y, x0, x1, c, alpha)

    def ellipse(self, cx, cy, rx, ry, c, alpha=None):
        rx = max(1, int(rx))
        ry = max(1, int(ry))
        for y in range(max(0, cy - ry), min(self.h, cy + ry + 1)):
            dy = (y - cy) / ry
            dx = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
            x0 = int(math.ceil(cx - dx))
            x1 = int(math.floor(cx + dx)) + 1
            if alpha is None:
                self.hspan(y, x0, x1, c)
            else:
                self.hspan_blend(y, x0, x1, c, alpha)

    def radial(self, cx, cy, rx, ry, c0, c1, c2=None):
        """Filled ellipse shaded centre -> edge (two or three stops)."""
        rx = max(1, int(rx))
        ry = max(1, int(ry))
        y0 = max(0, cy - ry)
        y1 = min(self.h, cy + ry + 1)
        for y in range(y0, y1):
            dy = (y - cy) / ry
            rem = 1.0 - dy * dy
            if rem < 0:
                continue
            dx = rx * math.sqrt(rem)
            x0 = max(0, int(math.ceil(cx - dx)))
            x1 = min(self.w, int(math.floor(cx + dx)) + 1)
            base = y * self.w * 3
            for x in range(x0, x1):
                t = math.sqrt(((x - cx) / rx) ** 2 + dy * dy)
                if t > 1.0:
                    continue
                if c2 is None:
                    col = _lerp_color(c0, c1, t)
                elif t < 0.5:
                    col = _lerp_color(c0, c1, t * 2.0)
                else:
                    col = _lerp_color(c1, c2, t * 2.0 - 1.0)
                o = base + x * 3
                self.px[o] = col[0]
                self.px[o + 1] = col[1]
                self.px[o + 2] = col[2]

    def polygon(self, pts, c, alpha=None):
        ys = [p[1] for p in pts]
        n = len(pts)
        for y in range(max(0, int(min(ys))), min(self.h, int(max(ys)) + 1)):
            xs = []
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                if alpha is None:
                    self.hspan(y, xs[i], xs[i + 1], c)
                else:
                    self.hspan_blend(y, xs[i], xs[i + 1], c, alpha)

    def rrect(self, x0, y0, x1, y1, r, c, alpha=None):
        x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
        r = max(0, min(int(r), (x1 - x0) // 2, (y1 - y0) // 2))
        self.rect(x0, y0 + r, x1, y1 - r, c, alpha)
        self.rect(x0 + r, y0, x1 - r, y1, c, alpha)
        self.ellipse(x0 + r, y0 + r, r, r, c, alpha)
        self.ellipse(x1 - r, y0 + r, r, r, c, alpha)
        self.ellipse(x0 + r, y1 - r, r, r, c, alpha)
        self.ellipse(x1 - r, y1 - r, r, r, c, alpha)

    def ring(self, cx, cy, r_out, r_in, c_out, c_in):
        self.ellipse(cx, cy, r_out, r_out, c_out)
        self.ellipse(cx, cy, r_in, r_in, c_in)

    def thick_line(self, x1, y1, x2, y2, w, c, alpha=None):
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(2, int(dist / max(2.0, w * 0.4)))
        for i in range(steps + 1):
            t = i / steps
            x = int(_lerp(x1, x2, t))
            y = int(_lerp(y1, y2, t))
            self.ellipse(x, y, w // 2, w // 2, c, alpha)

    def dot(self, x, y, r, c, alpha=None):
        self.ellipse(int(x), int(y), int(r), int(r), c, alpha)


def write_png(cv, path):
    """Minimal PNG writer (stdlib only): filter 0 vs filter 1, keep smaller."""
    w, h = cv.w, cv.h
    raw0 = bytearray()
    raw1 = bytearray()
    for y in range(h):
        row = bytes(cv.px[y * w * 3:(y + 1) * w * 3])
        raw0.append(0)
        raw0 += row
        raw1.append(1)
        prev = 0
        out = bytearray()
        for i, b in enumerate(row):
            left = row[i - 3] if i >= 3 else 0
            out.append((b - left) & 0xFF)
        raw1 += out
    data0 = zlib.compress(bytes(raw0), 9)
    data1 = zlib.compress(bytes(raw1), 9)
    data = data0 if len(data0) <= len(data1) else data1

    def chunk(typ, payload):
        out = struct.pack(">I", len(payload)) + typ + payload
        out += struct.pack(">I", zlib.crc32(typ + payload) & 0xFFFFFFFF)
        return out

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", data)
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


# ---------------------------------------------------------------- 5x7 font
# Each glyph: 7 rows of 5 bits, '1' = ink. Only the characters the
# captions need: A-Z, space, middle dot, em dash.
FONT = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "00010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "01010", "00100", "00100", "00100", "01010", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    "\u00b7": ("00000", "00000", "00000", "00100", "00000", "00000", "00000"),
    "\u2014": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
}


def text_width(s, scale):
    return len(s) * 6 * scale - scale


def draw_text(cv, cx, y, s, scale, color):
    """Draw centred text; every glyph is a proper readable letter."""
    x = int(cx - text_width(s, scale) // 2)
    for ch in s:
        glyph = FONT.get(ch, FONT[" "])
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "1":
                    cv.rect(x + gx * scale, y + gy * scale,
                            x + (gx + 1) * scale, y + (gy + 1) * scale,
                            color)
        x += 6 * scale


# ------------------------------------------------------- shared scene parts
WOOD_DARK = (96, 62, 32)
CREAM = (255, 250, 240)
YOLK_HI = (255, 217, 77)
YOLK_MID = (248, 169, 12)
YOLK_LO = (224, 127, 0)


def draw_table(cv):
    """Warm wooden table: four planks, grain lines, soft corner shade."""
    plank_bases = [(139, 92, 50), (128, 84, 44), (134, 88, 47), (120, 78, 41)]
    for i, base in enumerate(plank_bases):
        y0 = i * 256
        y1 = y0 + 256
        for y in range(y0, y1):
            t = (y - y0) / 256.0
            col = _lerp_color(base, _darken(base, 0.82), t)
            cv.hspan(y, 0, W, col)
        cv.hspan(y1 - 2, 0, W, (70, 44, 22))
        cv.hspan(y1 - 1, 0, W, (92, 60, 31))
    rng = random.Random(777)
    for _ in range(46):
        y = rng.randrange(0, H)
        x0 = rng.randrange(0, 300)
        x1 = rng.randrange(700, W)
        amp = rng.uniform(1.0, 3.0)
        col = (96, 62, 32) if rng.random() < 0.5 else (150, 102, 58)
        for x in range(x0, x1, 4):
            yy = y + int(math.sin(x / 90.0) * amp)
            cv.set(x, yy, col)
    # soft shade in the corners so the plate pops
    for (cx, cy) in ((-60, -60), (W + 60, -60), (-60, H + 60), (W + 60, H + 60)):
        cv.ellipse(cx, cy, 320, 320, (40, 24, 12), alpha=26)


def draw_plate(cv, cx=512, cy=490, r=405):
    """Big cream plate, top-down, with a soft drop shadow."""
    cv.ellipse(cx + 14, cy + 18, r + 6, r + 2, (60, 38, 20), alpha=70)
    cv.ellipse(cx, cy, r, r, (232, 222, 200))
    cv.ellipse(cx, cy, r - 38, r - 38, (250, 244, 230))
    cv.radial(cx, cy, r - 52, r - 52, (255, 253, 246), (247, 240, 224))
    cv.ellipse(cx - 150, cy - 190, 150, 58, (255, 255, 255), alpha=48)


def draw_steam(cv, xs, y0=310, y1=160):
    """Three soft translucent wisps rising off the hot food."""
    for x0 in xs:
        for i in range(26):
            t = i / 25.0
            y = int(_lerp(y0, y1, t))
            x = int(x0 + math.sin(t * 5.0 + x0) * 14 - t * 10)
            cv.ellipse(x, y, 13, 16, (255, 255, 255), alpha=26)


def draw_fork(cv, x=72, y0=330, y1=700):
    """Slim metal fork standing left of the plate."""
    cv.ellipse(x + 8, y0 + 130, 34, 14, (60, 38, 20), alpha=50)
    for i in range(4):
        tx = x - 18 + i * 12
        cv.rrect(tx - 3, y0, tx + 3, y0 + 128, 3, (205, 210, 216))
    cv.ellipse(x, y0 + 126, 24, 10, (198, 203, 210))
    cv.rrect(x - 13, y0 + 122, x + 13, y1, 13, (198, 203, 210))
    cv.rrect(x - 13, y0 + 122, x - 6, y1, 6, (226, 230, 235))


def draw_caption(cv, text, scale=4):
    """Dark pill + cream capitals naming the dish for the judge."""
    w = text_width(text, scale) + 56
    x0 = (W - w) // 2
    x1 = x0 + w
    y0, y1 = 930, 986
    cv.rrect(x0, y0, x1, y1, 26, (58, 36, 21))
    cv.rrect(x0 + 4, y0 + 4, x1 - 4, y1 - 4, 22, (74, 47, 27))
    draw_text(cv, 512, y0 + (y1 - y0 - 7 * scale) // 2, text, scale,
              (255, 233, 184))


def draw_yolk(cv, cx, cy, r):
    """One glossy yolk: bright centre, deep-orange rim, white gloss."""
    cv.ellipse(cx, cy, r + 4, r + 4, (200, 105, 0))
    cv.radial(cx, cy, r, r, YOLK_HI, YOLK_MID, YOLK_LO)
    cv.ellipse(cx - int(r * 0.34), cy - int(r * 0.38),
               int(r * 0.38), int(r * 0.22), (255, 255, 255), alpha=215)
    cv.dot(cx - int(r * 0.12), cy - int(r * 0.18), max(5, r // 11),
           (255, 255, 255), alpha=235)


def draw_white_blob(cv, cx, cy, rx, ry, seed=5):
    """Fried-egg white: overlapping soft ellipses + crispy lace edge."""
    cv.ellipse(cx, cy, rx, ry, (255, 250, 240))
    cv.ellipse(cx - rx // 2, cy + ry // 4, rx // 2 + 20, ry // 2 + 8,
               (255, 250, 240))
    cv.ellipse(cx + rx // 2, cy + ry // 4, rx // 2 + 20, ry // 2 + 8,
               (255, 250, 240))
    cv.ellipse(cx, cy - ry // 3, rx // 2 + 30, ry // 2, (255, 250, 240))
    cv.ellipse(cx - rx // 3, cy - ry // 4, rx // 3, ry // 4,
               (255, 255, 255), alpha=70)
    rng = random.Random(seed)
    for i in range(70):
        ang = rng.uniform(0, 2 * math.pi)
        ex = int(cx + math.cos(ang) * (rx + rng.uniform(-6, 10)))
        ey = int(cy + math.sin(ang) * (ry + rng.uniform(-6, 10)))
        cv.ellipse(ex, ey, rng.randint(3, 7), rng.randint(2, 5),
                   (217, 154, 53), alpha=170)


def draw_onion_rings(cv, rng, spots, under=(234, 181, 74)):
    """Spring-onion rings: green circle, pale-gold hole."""
    for (x, y, r) in spots:
        cv.ellipse(x, y, r, r, (79, 143, 58))
        cv.ellipse(x, y, max(1, r - 2), max(1, r - 2), under)


def draw_chilli(cv, rng, spots):
    """Small red chilli flakes scattered on the food."""
    for (x, y) in spots:
        s = rng.randint(4, 7)
        cv.polygon([(x, y - s), (x + s, y + s // 2),
                    (x - s, y + s // 2)], (194, 46, 18))


# ------------------------------------------------------------------- dishes

def scene_d1(cv):
    """D1 -- YOLK RIVER FRIED RICE.

    One egg, sunny-side-up, its yolk cut open so the gold flows like a
    river of sauce over a mound of last night's fried rice. The yolk IS
    the sauce: one egg stretched across a whole generous plate.
    """
    draw_table(cv)
    draw_plate(cv)
    rng = random.Random(20261206)
    # -- fried-rice mound -------------------------------------------------
    cv.radial(512, 520, 300, 235, (244, 189, 85), (223, 154, 44))
    grains = [(247, 201, 94), (234, 169, 58), (217, 141, 31),
              (255, 240, 184), (240, 183, 70)]
    for _ in range(430):
        ang = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        gx = int(512 + math.cos(ang) * rr * 292)
        gy = int(520 + math.sin(ang) * rr * 227)
        c = grains[rng.randrange(len(grains))]
        cv.ellipse(gx, gy, rng.randint(6, 10), rng.randint(3, 6), c)
    for _ in range(22):  # peas
        ang = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        px = int(512 + math.cos(ang) * rr * 280)
        py = int(520 + math.sin(ang) * rr * 215)
        cv.ellipse(px, py, rng.randint(6, 8), rng.randint(6, 8),
                   (99, 168, 75))
        cv.dot(px - 2, py - 2, 2, (190, 230, 150))
    for _ in range(14):  # carrot cubes
        ang = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        cx = int(512 + math.cos(ang) * rr * 270)
        cy = int(520 + math.sin(ang) * rr * 205)
        cv.rect(cx - 5, cy - 5, cx + 5, cy + 5, (224, 112, 31))
    for _ in range(18):  # toasted garlic chips
        ang = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        cx = int(512 + math.cos(ang) * rr * 275)
        cy = int(520 + math.sin(ang) * rr * 210)
        cv.ellipse(cx, cy, 8, 5, (247, 227, 161))
    # -- garnish on the rice (drawn BEFORE the egg, so no flake or ring
    # lands on the yolk face and breaks its gloss) ----------------------
    onion = []
    for _ in range(30):
        ang = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        onion.append((int(512 + math.cos(ang) * rr * 285),
                      int(520 + math.sin(ang) * rr * 220),
                      rng.randint(4, 6)))
    draw_onion_rings(cv, rng, onion)
    chilli = []
    for _ in range(24):
        ang = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        chilli.append((int(512 + math.cos(ang) * rr * 280),
                       int(520 + math.sin(ang) * rr * 215)))
    draw_chilli(cv, rng, chilli)
    # -- the one egg ------------------------------------------------------
    draw_white_blob(cv, 495, 430, 190, 115, seed=11)
    draw_yolk(cv, 465, 415, 88)
    # -- the yolk river: cut yolk flowing down across the rice -----------
    # Thin and tapering, ending in droplets -- a flow of sauce, never a
    # second yolk: the puddle that used to end the river read as another
    # whole egg, which would break the one-egg read of the plate.
    p0 = (520, 470)
    p1 = (640, 500)
    p2 = (700, 620)
    river = []
    for i in range(35):
        t = i / 34.0
        x = int((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0])
        y = int((1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1])
        r = int(_lerp(34, 12, t))
        river.append((x, y, r))
    for (x, y, r) in river:
        cv.ellipse(x, y, r, r, (232, 137, 10))
    for (x, y, r) in river:
        cv.ellipse(x, y, int(r * 0.72), int(r * 0.72), (247, 183, 51))
    for (x, y, r) in river[4:-2:4]:
        cv.ellipse(x - 4, y - r // 2, max(3, r // 3), max(2, r // 5),
                   (255, 236, 150), alpha=120)
    cv.dot(708, 632, 6, (247, 183, 51))
    cv.dot(716, 642, 4, (232, 137, 10))
    # -- tomato + cucumber at the plate edge ------------------------------
    # Round tomato slice at the plate edge (a wedge read as a flat
    # triangle); cucumber ring moved onto the rice so it stops floating
    # on the bare plate rim.
    cv.ellipse(838, 640, 44, 44, (217, 56, 30))
    cv.ellipse(838, 640, 33, 33, (239, 106, 74))
    for k in range(5):
        ang = k * 2 * math.pi / 5 + 0.4
        cv.ellipse(int(838 + math.cos(ang) * 18),
                   int(640 + math.sin(ang) * 18), 4, 6, (247, 184, 160))
    cv.ring(272, 668, 30, 21, (63, 143, 63), (191, 227, 168))
    cv.dot(272, 668, 4, (230, 244, 200))
    draw_fork(cv)
    draw_steam(cv, [420, 490, 560])
    draw_caption(cv, "ONE EGG \u00b7 THE YOLK IS THE SAUCE")


def scene_d2(cv):
    """D2 -- CRISPY-EDGE EGG ON TOAST.

    Lacy browned white, one glossy yolk, chilli-oil drizzle on toast,
    tomato and coffee beside it. The classic, executed richer.
    """
    draw_table(cv)
    draw_plate(cv)
    rng = random.Random(20261206)
    # -- toast ------------------------------------------------------------
    cv.rrect(322, 372, 702, 648, 30, (168, 100, 31))
    cv.rrect(340, 390, 684, 630, 24, (233, 178, 104))
    for _ in range(120):
        x = rng.randint(352, 672)
        y = rng.randint(402, 618)
        c = (185, 127, 46) if rng.random() < 0.5 else (244, 207, 132)
        cv.ellipse(x, y, rng.randint(2, 5), rng.randint(2, 4), c)
    # -- the one egg ------------------------------------------------------
    draw_white_blob(cv, 512, 500, 165, 105, seed=23)
    # -- chilli-oil drizzle: drawn BEFORE the yolk, so the yolk covers
    # the middle of the stripes instead of looking barred across.
    for (y0, amp) in ((470, 12), (505, 16), (540, 10)):
        for x in range(400, 626, 6):
            y = int(y0 + math.sin((x - 400) / 55.0) * amp)
            cv.ellipse(x, y, 6, 6, (200, 55, 26), alpha=200)
    draw_yolk(cv, 512, 490, 82)
    # -- tomato, herbs, coffee -------------------------------------------
    for (tx, ty) in ((388, 646), (646, 636)):
        cv.ellipse(tx, ty, 40, 40, (217, 56, 30))
        cv.ellipse(tx, ty, 30, 30, (239, 106, 74))
        for k in range(5):
            ang = k * 2 * math.pi / 5 + 0.4
            cv.ellipse(int(tx + math.cos(ang) * 16),
                       int(ty + math.sin(ang) * 16), 4, 6,
                       (247, 184, 160))
    for _ in range(16):
        x = rng.randint(360, 664)
        y = rng.randint(410, 610)
        cv.rect(x, y, x + 9, y + 3, (63, 143, 58))
    # Coffee moved fully off the plate rim (it used to sit on the rim
    # and read as a floating ring).
    cv.ellipse(890, 145, 82, 68, (242, 234, 216))
    cv.ellipse(890, 140, 62, 62, (250, 244, 230))
    cv.ellipse(890, 140, 46, 46, (58, 36, 24))
    cv.ellipse(874, 124, 16, 9, (120, 82, 52), alpha=160)
    draw_steam(cv, [452, 512, 572])
    draw_caption(cv, "ONE EGG \u00b7 CRISP EDGES \u00b7 RUNNY GOLD")


def scene_d3(cv):
    """D3 -- ONE-EGG SHAKSHUKA.

    One poached egg simmered in tomato-pepper sauce in a small pan,
    bread soldiers for dipping. Same egg, a different shape.
    """
    draw_table(cv)
    rng = random.Random(20261206)
    # -- pan --------------------------------------------------------------
    cv.ellipse(526, 518, 392, 392, (60, 38, 20), alpha=70)
    cv.ellipse(512, 500, 385, 385, (26, 23, 21))
    cv.ellipse(512, 500, 356, 356, (46, 40, 35))
    cv.rrect(786, 448, 968, 540, 18, (26, 23, 21))
    cv.rrect(800, 462, 954, 526, 12, (58, 50, 44))
    cv.ellipse(932, 494, 10, 10, (26, 23, 21))  # handle hole
    # -- tomato-pepper sauce ---------------------------------------------
    cv.radial(512, 500, 330, 330, (205, 63, 28), (158, 44, 16))
    for _ in range(40):
        ang = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        x = int(512 + math.cos(ang) * rr * 310)
        y = int(500 + math.sin(ang) * rr * 310)
        c = (168, 47, 18) if rng.random() < 0.5 else (224, 90, 46)
        cv.ellipse(x, y, rng.randint(8, 18), rng.randint(6, 12), c)
    for _ in range(8):  # pepper strips
        x = rng.randint(240, 760)
        y = rng.randint(240, 760)
        c = (232, 185, 58) if rng.random() < 0.5 else (217, 56, 30)
        cv.rrect(x, y, x + rng.randint(26, 44), y + 9, 4, c)
    # -- the one egg ------------------------------------------------------
    draw_white_blob(cv, 512, 480, 150, 105, seed=37)
    draw_yolk(cv, 512, 470, 78)
    # -- bread soldiers ---------------------------------------------------
    for (bx, by, lean) in ((392, 690, -14), (462, 706, 0), (532, 706, 12)):
        pts = [(bx - 24 + lean, by - 78), (bx + 24 + lean, by - 78),
               (bx + 24 - lean, by + 78), (bx - 24 - lean, by + 78)]
        cv.polygon(pts, (185, 127, 46))
        inner = [(bx - 16 + lean, by - 70), (bx + 16 + lean, by - 70),
                 (bx + 16 - lean, by + 70), (bx - 16 - lean, by + 70)]
        cv.polygon(inner, (233, 178, 104))
        # toast crumb so the strips stop reading as plain beige bars
        for k in range(7):
            cv.dot(bx - 10 + k * 3 + (lean if k % 2 else 0),
                   by - 52 + k * 17, 2, (185, 127, 46))
    # -- herbs ------------------------------------------------------------
    for _ in range(14):
        ang = rng.uniform(0, 2 * math.pi)
        rr = math.sqrt(rng.random())
        x = int(512 + math.cos(ang) * rr * 300)
        y = int(500 + math.sin(ang) * rr * 300)
        cv.ellipse(x, y, 7, 4, (63, 143, 58))
    draw_steam(cv, [452, 512, 572])
    draw_caption(cv, "ONE EGG \u00b7 SIMMERED IN TOMATOES")


SCENES = {"d1": scene_d1, "d2": scene_d2, "d3": scene_d3}
DEFAULT_VARIANT = "d1"


def main():
    variant = os.environ.get("EGG_VARIANT", DEFAULT_VARIANT)
    if variant not in SCENES:
        raise SystemExit("unknown EGG_VARIANT: %s (want d1, d2 or d3)"
                         % variant)
    cv = Canvas()
    SCENES[variant](cv)
    outdir = (os.environ.get("MAKEFUN_OUTPUT_DIR")
              or os.environ.get("OUT_DIR")
              or "output")
    os.makedirs(outdir, exist_ok=True)
    size = write_png(cv, os.path.join(outdir, "entry.png"))
    print("variant=%s bytes=%d %s" % (variant, size,
                                      os.path.join(outdir, "entry.png")))


if __name__ == "__main__":
    main()
