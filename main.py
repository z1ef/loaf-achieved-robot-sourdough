#!/usr/bin/env python3
"""Loaf Achieved: a tiny flour-dusted kitchen robot hoists a lopsided sourdough.

Deterministic, stdlib-only. Draws at 2x supersampling with span fills, then
box-downsamples to 1024x1024 and writes a PNG to /output/entry.png.
"""
import math
import os
import struct
import zlib

SS = 2
OW = OH = 1024
W = OW * SS
H = OH * SS


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return (int(lerp(c1[0], c2[0], t)), int(lerp(c1[1], c2[1], t)),
            int(lerp(c1[2], c2[2], t)))


class Canvas:
    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.px = bytearray(w * h * 3)

    def span(self, y, x0, x1, col, alpha=255):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w - 1, int(x1))
        if x1 < x0:
            return
        i = (y * self.w + x0) * 3
        n = x1 - x0 + 1
        if alpha >= 255:
            self.px[i:i + n * 3] = bytes(col) * n
        else:
            a = alpha / 255.0
            ia = 1.0 - a
            r, g, b = col
            for k in range(i, i + n * 3, 3):
                self.px[k] = int(self.px[k] * ia + r * a)
                self.px[k + 1] = int(self.px[k + 1] * ia + g * a)
                self.px[k + 2] = int(self.px[k + 2] * ia + b * a)

    def rect(self, x, y, w, h, col, alpha=255):
        for yy in range(int(y), int(y + h)):
            self.span(yy, x, x + w - 1, col, alpha)

    def vgrad(self, x, y, w, h, top, bot):
        for yy in range(int(y), int(y + h)):
            t = (yy - y) / max(1, h - 1)
            self.span(yy, x, x + w - 1, mix(top, bot, t))

    def ellipse(self, cx, cy, rx, ry, col, alpha=255, y0=None, y1=None):
        ya = int(cy - ry) if y0 is None else max(int(cy - ry), int(y0))
        yb = int(cy + ry) if y1 is None else min(int(cy + ry), int(y1))
        for yy in range(ya, yb + 1):
            t = (yy - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            self.span(yy, cx - dx, cx + dx, col, alpha)

    def ellipse_grad(self, cx, cy, rx, ry, top, bot, alpha=255):
        for yy in range(int(cy - ry), int(cy + ry) + 1):
            t = (yy - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            self.span(yy, cx - dx, cx + dx, mix(top, bot, (t + 1) / 2), alpha)

    def rrect(self, x, y, w, h, r, col, alpha=255):
        r = min(r, w / 2, h / 2)
        for yy in range(int(y), int(y + h)):
            if yy < y + r:
                t = (y + r - yy) / r
                dx = r - r * math.sqrt(max(0.0, 1 - t * t))
            elif yy > y + h - r - 1:
                t = (yy - (y + h - r - 1)) / r
                dx = r - r * math.sqrt(max(0.0, 1 - t * t))
            else:
                dx = 0
            self.span(yy, x + dx, x + w - 1 - dx, col, alpha)

    def polygon(self, pts, col, alpha=255):
        ys = [p[1] for p in pts]
        for yy in range(int(min(ys)), int(max(ys)) + 1):
            xs = []
            n = len(pts)
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= yy < y2) or (y2 <= yy < y1):
                    xs.append(x1 + (yy - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(yy, xs[i], xs[i + 1], col, alpha)

    def capsule(self, x1, y1, x2, y2, r, col, alpha=255):
        ya = int(min(y1, y2) - r)
        yb = int(max(y1, y2) + r)
        vx, vy = x2 - x1, y2 - y1
        L2 = vx * vx + vy * vy or 1.0
        for yy in range(ya, yb + 1):
            # distance from row centre-line samples: find x-range where dist<=r
            xa = int(min(x1, x2) - r)
            xb = int(max(x1, x2) + r)
            lo = None
            hi = None
            # solve per row by scanning endpoints of the offset band
            for xx in (xa, xb):
                pass
            # param: closest point on segment to (xx,yy); solve quadratic for xx
            # dist^2 = r^2 along the row, piecewise; sample the band edges:
            # use projection of row: t* where segment point has y nearest yy
            # brute-force span via step of 2px then refine edges by 1px
            step = 2
            xx = xa
            while xx <= xb:
                t = ((xx - x1) * vx + (yy - y1) * vy) / L2
                t = max(0.0, min(1.0, t))
                dx = xx - (x1 + t * vx)
                dy = yy - (y1 + t * vy)
                if dx * dx + dy * dy <= r * r:
                    if lo is None:
                        lo = xx
                    hi = xx
                xx += step
            if lo is not None:
                self.span(yy, lo - 1, hi + 1, col, alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, thick, col, alpha=255):
        steps = 64
        pts = []
        for i in range(steps + 1):
            a = lerp(a0, a1, i / steps)
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        for i in range(steps):
            self.capsule(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1],
                         thick / 2, col, alpha)

    def glow(self, cx, cy, r, col, strength=120):
        for yy in range(int(cy - r), int(cy + r) + 1):
            t = (yy - cy) / r
            if abs(t) > 1:
                continue
            dx = r * math.sqrt(1 - t * t)
            a = int(strength * (1 - abs(t)) ** 1.5)
            if a > 0:
                self.span(yy, cx - dx, cx + dx, col, a)


def downsample(cv):
    out = bytearray(OW * OH * 3)
    px = cv.px
    for y in range(OH):
        r0 = (2 * y) * W * 3
        r1 = (2 * y + 1) * W * 3
        o = y * OW * 3
        for x in range(OW):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            j = o + 3 * x
            out[j] = (px[i0] + px[i0 + 3] + px[i1] + px[i1 + 3]) >> 2
            out[j + 1] = (px[i0 + 1] + px[i0 + 4] + px[i1 + 1] + px[i1 + 4]) >> 2
            out[j + 2] = (px[i0 + 2] + px[i0 + 5] + px[i1 + 2] + px[i1 + 5]) >> 2
    return out


def write_png(path, raw):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    scan = bytearray()
    stride = OW * 3
    for y in range(OH):
        scan.append(0)
        scan += raw[y * stride:(y + 1) * stride]
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", OW, OH, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(scan), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


# palette (warm kitchen, teal robot trim, golden loaf)
CREAM = (252, 238, 214)
PEACH = (246, 205, 160)
WALL_D = (232, 176, 128)
WOOD = (146, 96, 58)
WOOD_D = (110, 68, 38)
TEAL = (46, 128, 128)
TEAL_D = (30, 92, 96)
STEEL = (214, 224, 228)
STEEL_D = (150, 166, 174)
FACE = (38, 44, 58)
EYE = (255, 214, 110)
FLOUR = (255, 252, 244)
CRUST_T = (232, 168, 92)
CRUST_B = (176, 106, 46)
CRUST_D = (140, 78, 32)
SCORE = (250, 226, 178)
ROSE = (246, 150, 130)


def s(v):
    return v * SS


def draw(cv):
    # ---- warm kitchen backdrop ----
    cv.vgrad(0, 0, W, H, CREAM, PEACH)
    # arched window glow behind the hero
    cv.glow(s(512), s(430), s(430), (255, 226, 170), 90)
    cv.ellipse(s(512), s(400), s(330), s(330), (255, 240, 200), 90)
    # window arch frame
    cv.arc(s(512), s(400), s(330), s(330), math.pi, 2 * math.pi, s(10), (214, 160, 110), 160)
    cv.rect(s(182), s(400), s(10), s(240), (214, 160, 110), 160)
    cv.rect(s(832), s(400), s(10), s(240), (214, 160, 110), 160)
    # shelf with two jars (kept quiet, top corners)
    cv.rect(s(60), s(210), s(180), s(12), WOOD, 200)
    cv.rrect(s(84), s(150), s(44), s(60), s(8), (236, 196, 150), 220)
    cv.rrect(s(140), s(164), s(36), s(46), s(8), (226, 170, 120), 220)
    cv.rect(s(784), s(210), s(180), s(12), WOOD, 200)
    cv.rrect(s(830), s(156), s(40), s(54), s(8), (236, 196, 150), 220)
    cv.rrect(s(884), s(168), s(34), s(42), s(8), (226, 170, 120), 220)
    # hanging lamp glow
    cv.glow(s(512), s(90), s(190), (255, 232, 180), 70)
    cv.polygon([(s(462), s(0)), (s(562), s(0)), (s(596), s(66)), (s(428), s(66))], (198, 120, 74))
    cv.ellipse(s(512), s(70), s(34), s(14), (255, 226, 150))

    # ---- counter ----
    cv.vgrad(0, s(896), W, H - s(896), (170, 112, 66), WOOD_D)
    cv.rect(0, s(896), W, s(10), (196, 138, 84))
    # flour spill on counter
    cv.ellipse(s(512), s(916), s(310), s(30), FLOUR, 235)
    cv.ellipse(s(322), s(906), s(92), s(16), FLOUR, 200)
    cv.ellipse(s(706), s(908), s(112), s(18), FLOUR, 200)

    # toppled flour sack, left
    cv.polygon([(s(96), s(916)), (s(212), s(916)), (s(198), s(812)), (s(122), s(800))],
               (226, 200, 160))
    cv.polygon([(s(122), s(800)), (s(198), s(812)), (s(190), s(838)), (s(130), s(828))],
               FLOUR)
    cv.ellipse(s(170), s(920), s(88), s(14), FLOUR, 230)

    # ---- robot (tiny, centre, leaning back under the load) ----
    cx = s(512)
    # shadow
    cv.ellipse(cx, s(920), s(152), s(20), (90, 56, 30), 110)
    # legs: one planted, one tiptoe kicking back (strain gag)
    cv.capsule(cx - s(34), s(848), cx - s(40), s(902), s(17), TEAL_D)
    cv.ellipse(cx - s(44), s(908), s(30), s(13), TEAL_D)          # planted foot
    cv.capsule(cx + s(34), s(848), cx + s(98), s(882), s(17), TEAL_D)
    cv.ellipse(cx + s(114), s(886), s(28), s(12), TEAL_D)         # tiptoe foot
    # body
    cv.rrect(cx - s(96), s(704), s(192), s(160), s(52), STEEL)
    cv.rrect(cx - s(96), s(704), s(192), s(56), s(52), (232, 240, 244), 160)
    # apron (flour-white, the lost fight with the flour bag)
    cv.polygon([(cx - s(70), s(746)), (cx + s(70), s(746)),
                (cx + s(84), s(858)), (cx - s(84), s(858))], FLOUR)
    cv.rrect(cx - s(70), s(728), s(140), s(30), s(12), FLOUR)
    # apron pocket + flour handprint smudge
    cv.rrect(cx - s(30), s(806), s(60), s(38), s(8), (238, 232, 218))
    cv.ellipse(cx + s(38), s(778), s(20), s(14), (255, 255, 255))
    cv.ellipse(cx - s(44), s(764), s(14), s(10), (255, 255, 255), 220)
    # chest light
    cv.ellipse(cx, s(722), s(11), s(11), EYE)
    cv.ellipse(cx, s(722), s(5), s(5), (255, 240, 200))

    # arms raised high past the head, holding the board overhead
    cv.capsule(cx - s(90), s(728), cx - s(168), s(488), s(19), STEEL_D)
    cv.capsule(cx + s(90), s(728), cx + s(168), s(500), s(19), STEEL_D)
    cv.ellipse(cx - s(170), s(484), s(25), s(20), STEEL)
    cv.ellipse(cx + s(170), s(496), s(25), s(20), STEEL)
    # flour dust on arms
    cv.ellipse(cx - s(136), s(592), s(22), s(12), FLOUR, 200)
    cv.ellipse(cx + s(140), s(600), s(20), s(11), FLOUR, 200)

    # head (big, readable face, fully clear of the board)
    hy = s(616)
    cv.rrect(cx - s(118), hy - s(104), s(236), s(196), s(64), STEEL)
    cv.rrect(cx - s(118), hy - s(104), s(236), s(66), s(64), (234, 242, 246), 170)
    # ear caps
    cv.ellipse(cx - s(122), hy, s(20), s(30), TEAL)
    cv.ellipse(cx + s(122), hy, s(20), s(30), TEAL)
    # antenna with flour blob
    cv.capsule(cx, hy - s(100), cx + s(14), hy - s(142), s(6), STEEL_D)
    cv.ellipse(cx + s(16), hy - s(146), s(13), s(13), EYE)
    cv.ellipse(cx + s(22), hy - s(152), s(12), s(8), FLOUR, 230)
    # face screen
    cv.rrect(cx - s(88), hy - s(66), s(176), s(128), s(44), FACE)
    # eyes: left round & hopeful, right squinting with pride (^^ arc)
    cv.glow(cx - s(42), hy - s(14), s(30), EYE, 90)
    cv.ellipse(cx - s(42), hy - s(14), s(15), s(19), EYE)
    cv.ellipse(cx - s(37), hy - s(21), s(5), s(6), (255, 248, 220))
    cv.arc(cx + s(44), hy - s(6), s(20), s(14), math.pi * 1.08, math.pi * 1.92, s(9), EYE)
    # proud little smile
    cv.arc(cx + s(2), hy + s(18), s(26), s(16), math.pi * 0.12, math.pi * 0.88, s(8), EYE)
    # rosy cheeks
    cv.ellipse(cx - s(66), hy + s(16), s(13), s(8), ROSE, 170)
    cv.ellipse(cx + s(68), hy + s(16), s(13), s(8), ROSE, 170)
    # flour dust across the face & head (white smears over steel + screen edge)
    cv.ellipse(cx - s(70), hy - s(88), s(46), s(20), FLOUR, 235)
    cv.ellipse(cx + s(58), hy - s(96), s(34), s(16), FLOUR, 220)
    cv.ellipse(cx - s(96), hy + s(30), s(22), s(34), FLOUR, 200)
    cv.ellipse(cx + s(88), hy - s(40), s(16), s(10), FLOUR, 180)
    cv.ellipse(cx - s(20), hy + s(58), s(30), s(9), FLOUR, 150)

    # ---- board + ENORMOUS lopsided loaf (the one joke) ----
    by = s(470)
    # board, tilted: right side lower (loaf sliding that way)
    cv.polygon([(cx - s(246), by - s(6)), (cx + s(246), by + s(26)),
                (cx + s(238), by + s(46)), (cx - s(238), by + s(14))], WOOD)
    cv.polygon([(cx - s(246), by - s(6)), (cx + s(246), by + s(26)),
                (cx + s(244), by + s(34)), (cx - s(244), by + s(2))], (172, 118, 70))
    # loaf body: big dome leaning right, sagging over the board's right edge
    lx, ly = cx + s(18), by - s(100)
    cv.ellipse_grad(lx, ly, s(220), s(120), CRUST_T, CRUST_B)
    # sagging droop over the right edge (melting lip)
    cv.ellipse_grad(lx + s(198), ly + s(68), s(52), s(66), CRUST_T, CRUST_D)
    cv.ellipse(lx + s(216), ly + s(120), s(26), s(20), CRUST_D)
    # left shoulder smaller (lopsided: mass slid right)
    cv.ellipse_grad(lx - s(158), ly + s(34), s(58), s(46), CRUST_T, CRUST_B, 190)
    # crust shading: soft warm top light, darker base band
    cv.ellipse(lx - s(46), ly - s(72), s(96), s(26), (246, 196, 122), 90)
    cv.ellipse(lx + s(10), ly + s(98), s(192), s(30), CRUST_D, 120)
    # sourdough scores (three slashes with a dark under-edge for depth)
    for (sx0, sy0, srx, sry) in ((lx - s(100), ly - s(32), s(54), s(20)),
                                 (lx + s(4), ly - s(48), s(66), s(24)),
                                 (lx + s(112), ly - s(26), s(48), s(18))):
        cv.arc(sx0, sy0 + s(5), srx, sry, math.pi * 1.14, math.pi * 1.78, s(13), CRUST_D, 160)
        cv.arc(sx0, sy0, srx, sry, math.pi * 1.14, math.pi * 1.78, s(11), SCORE)
    # flour dusting on the loaf
    cv.ellipse(lx - s(60), ly - s(78), s(60), s(16), FLOUR, 130)
    cv.ellipse(lx + s(70), ly - s(62), s(44), s(12), FLOUR, 110)
    # steam curls (fresh from the oven)
    for (sx, sy) in ((lx - s(90), ly - s(150)), (lx + s(30), ly - s(168)), (lx + s(140), ly - s(140))):
        cv.arc(sx, sy, s(16), s(26), math.pi * 0.5, math.pi * 1.7, s(7), (255, 255, 255), 150)
        cv.arc(sx + s(6), sy - s(30), s(13), s(20), math.pi * 1.4, math.pi * 2.5, s(6), (255, 255, 255), 120)

    # flour cloud puffs at the robot's feet (the fight's aftermath)
    for (pxx, pyy, rr, aa) in ((cx - s(154), s(900), s(46), 170), (cx + s(164), s(904), s(40), 160),
                               (cx - s(100), s(882), s(28), 140), (cx + s(108), s(878), s(26), 130)):
        cv.ellipse(pxx, pyy, rr, rr * 0.55, FLOUR, aa)
    # a few airborne flour motes
    for (mx, my, mr) in ((s(300), s(360), s(7)), (s(716), s(330), s(6)), (s(262), s(520), s(5)),
                         (s(762), s(500), s(7)), (s(352), s(250), s(5)), (s(680), s(230), s(6))):
        cv.ellipse(mx, my, mr, mr, FLOUR, 170)

    # soft vignette to keep the eye central
    for i in range(46):
        a = int(70 * (i / 46) ** 2)
        cv.rect(0, i * SS, W, SS, (120, 70, 36), a // 3)
        cv.rect(0, H - (i + 1) * SS, W, SS, (110, 62, 30), a // 2)


def main():
    cv = Canvas(W, H)
    draw(cv)
    raw = downsample(cv)
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    write_png(os.path.join(out_dir, "entry.png"), raw)


if __name__ == "__main__":
    main()
