import math
from PIL import Image, ImageDraw

FRAME_MS = 80
W, H = 64, 32

K = (0, 50, 20)        # outline
G = (40, 200, 60)      # green
D = (20, 130, 45)      # shaded green
Y = (240, 200, 60)     # belly
WING = (200, 45, 70)
WING_D = (120, 20, 50)

PAL = {
    'k': K, 'g': G, 'd': D,
    'h': (235, 225, 170),   # horn
    't': (255, 255, 230),   # teeth
    'e': (255, 255, 255),   # eye
    'p': (10, 10, 10),      # pupil
    'n': (0, 60, 20),       # nostril
    'r': (255, 120, 20),    # mouth glow
}

HEAD = [
    "..h....h.......",
    "..hk...hk......",
    "..kkkkkkk......",
    ".kgggggggkk....",
    "kggggewgggkkk..",
    "kggggepgggggkk.",
    "kgggggggggggngk",
    "kggggggktktktkk",
    "kgggggkrrrrr...",
    "kdddddktktktk..",
    ".kddddddddddk..",
    "..kkkkkkkkkk...",
]
HX, HY = 16, 5
MOUTH_X, MOUTH_Y = 29, 13

STARS = [(36, 1), (47, 3), (58, 1), (41, 27), (53, 29), (61, 25), (33, 24), (2, 1), (12, 0)]


def _hash(a, b):
    n = (a * 73856093) ^ (b * 19349663)
    n = (n ^ (n >> 13)) * 1274126177
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0


def _build_base(flap):
    img = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(img)

    # wing (behind body)
    tx, ty = (5, 1) if flap == 0 else (3, 5)
    wing = [(14, 17), (tx, ty), (0, ty + 6), (3, ty + 7), (1, ty + 11),
            (5, ty + 11), (8, 18)]
    d.polygon(wing, fill=WING, outline=WING_D)
    d.line([(14, 17), (tx, ty)], fill=K)
    d.line([(13, 17), (3, ty + 7)], fill=WING_D)

    # tail
    d.line([(8, 27), (3, 29), (1, 26), (2, 22)], fill=K, width=4)
    d.line([(8, 27), (3, 29), (1, 26), (2, 22)], fill=G, width=2)
    d.polygon([(2, 18), (0, 22), (4, 22)], fill=(230, 60, 40))

    # body
    d.ellipse((5, 14, 23, 31), fill=K)
    d.ellipse((6, 15, 22, 30), fill=G)
    d.ellipse((7, 20, 13, 30), fill=D)
    # belly
    d.ellipse((13, 18, 21, 29), fill=Y)
    for y in (21, 24, 27):
        d.line([(14, y), (20, y)], fill=(200, 140, 30))

    # neck
    d.rectangle((14, 11, 21, 18), fill=K)
    d.rectangle((15, 11, 20, 18), fill=G)
    # back spikes
    for sx, sy in ((13, 12), (10, 14), (7, 17)):
        d.polygon([(sx, sy), (sx + 2, sy + 2), (sx - 1, sy + 2)], fill=(230, 60, 40))

    # arm
    d.line([(20, 20), (24, 21)], fill=K, width=3)
    d.line([(20, 20), (24, 21)], fill=G)
    d.point((25, 21), fill=(255, 255, 230))

    # foot
    d.rectangle((15, 28, 24, 31), fill=K)
    d.rectangle((16, 29, 23, 30), fill=D)
    for cx in (20, 22, 24):
        d.point((cx, 31), fill=(255, 255, 230))

    # head
    for j, row in enumerate(HEAD):
        for i, c in enumerate(row):
            if c == 'w':
                img.putpixel((HX + i, HY + j), (255, 255, 255))
            elif c != '.':
                img.putpixel((HX + i, HY + j), PAL[c])
    return img


try:
    BASES = [_build_base(0), _build_base(1)]
except Exception:
    BASES = [Image.new("RGB", (W, H), (0, 0, 0))] * 2


def _fire(px, tick):
    length = 30 + int(4 * math.sin(tick * 0.25))
    for i in range(0, 35):
        x = MOUTH_X + i
        if x >= W or i > length:
            break
        t = i / 34.0
        cy = MOUTH_Y + math.sin(i * 0.35 - tick * 0.6) * 1.5 * t
        hw = 0.9 + t * 6.5 + math.sin(i * 0.8 - tick * 1.1) * 1.2 * t
        fade = 1.0 - 0.65 * (i / float(length))
        y0 = int(cy - hw) - 1
        y1 = int(cy + hw) + 1
        for y in range(max(0, y0), min(H - 1, y1) + 1):
            dist = abs(y - cy) / hw
            if dist > 1.0:
                continue
            heat = (1.0 - dist) * fade + _hash(x - tick * 2, y) * 0.3 - 0.1
            if heat > 0.72:
                c = (255, 245, 170)
            elif heat > 0.48:
                c = (255, 200, 40)
            elif heat > 0.26:
                c = (255, 110, 10)
            elif heat > 0.10:
                c = (200, 30, 0)
            else:
                continue
            px[x, y] = c
    # embers
    for k in range(5):
        life = (tick + k * 7) % 20
        ex = 44 + k * 4 + life
        ey = MOUTH_Y - 4 - life // 2 + (k % 3) * 2 - int(_hash(k, 3) * 3)
        if 0 <= ex < W and 0 <= ey < H and life < 14:
            px[ex, ey] = (255, 150, 30) if life < 8 else (160, 40, 0)


def render_frame(tick):
    try:
        img = BASES[(tick // 6) % 2].copy()
        px = img.load()

        # twinkling stars
        for n, (sx, sy) in enumerate(STARS):
            if px[sx, sy] == (0, 0, 0):
                ph = (tick + n * 5) % 24
                if ph < 14:
                    b = 150 if ph < 10 else 70
                    px[sx, sy] = (b, b, b + 40 if b < 200 else b)

        # blink
        if tick % 45 in (0, 1):
            for dx in (5, 6):
                px[HX + dx, HY + 4] = G
                px[HX + dx, HY + 5] = K

        # flickering glow on snout
        if tick % 2:
            px[HX + 14, HY + 6] = (120, 200, 40)

        _fire(px, tick)
        return img
    except Exception:
        return Image.new("RGB", (W, H), (0, 0, 0))
