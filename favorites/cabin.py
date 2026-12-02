import random
from PIL import Image, ImageDraw

FRAME_MS = 100

W, H = 64, 32

random.seed(7)
FLAKES = [[random.randint(0, W - 1), random.uniform(0, H), random.choice([0.25, 0.4, 0.55])] for _ in range(26)]
STARS = [(random.randint(0, W - 1), random.randint(0, 12), random.randint(0, 20)) for _ in range(14)]


def px(d, x, y, c):
    if 0 <= x < W and 0 <= y < H:
        d.point((x, y), fill=c)


def pine(d, x, base, h):
    # layered triangular pine with snow
    for i in range(h):
        w = i // 2 + 1
        y = base - h + i
        d.line((x - w, y, x + w, y), fill=(10, 80, 45))
        if i % 3 == 0:
            px(d, x - w, y, (10, 50, 35))
            px(d, x + w, y, (10, 50, 35))
            px(d, x, y, (220, 230, 245))
    d.line((x, base, x, base + 1), fill=(70, 40, 25))


def render_frame(tick):
    img = Image.new("RGB", (W, H), (8, 10, 32))
    d = ImageDraw.Draw(img)

    # sky gradient
    for y in range(20):
        c = (8 + y, 10 + y, 32 + y * 2)
        d.line((0, y, W - 1, y), fill=c)

    # stars twinkle
    for sx, sy, ph in STARS:
        if (tick // 4 + ph) % 6 != 0:
            px(d, sx, sy, (230, 230, 170))
        else:
            px(d, sx, sy, (100, 100, 90))

    # moon
    d.ellipse((50, 3, 56, 9), fill=(240, 235, 190))
    d.ellipse((52, 2, 58, 8), fill=(10, 14, 40))

    # distant hills
    for x in range(W):
        y = 19 + int(2 * (1 if (x // 6) % 2 else 0.4)) - (x % 6 == 0)
        d.line((x, y, x, 22), fill=(60, 70, 110))

    # ground snow
    d.rectangle((0, 22, W - 1, H - 1), fill=(200, 215, 240))
    d.line((0, 22, W - 1, 22), fill=(235, 242, 255))
    for x in range(0, W, 7):
        px(d, x, 26 + (x % 3), (170, 185, 220))
        px(d, x + 3, 29, (170, 185, 220))

    # pines
    pine(d, 6, 24, 14)
    pine(d, 14, 25, 10)
    pine(d, 58, 25, 13)
    pine(d, 50, 24, 9)

    # cabin body
    d.rectangle((22, 15, 41, 26), fill=(130, 70, 30), outline=(70, 35, 15))
    for y in range(17, 26, 3):
        d.line((23, y, 40, y), fill=(100, 52, 22))

    # roof
    for i in range(8):
        d.line((20 + i, 14 - i, 43 - i, 14 - i), fill=(150, 40, 40))
    for i in range(8):
        d.line((20 + i, 14 - i, 20 + i + 2, 14 - i), fill=(235, 242, 255))
        d.line((43 - i - 2, 14 - i, 43 - i, 14 - i), fill=(235, 242, 255))
    d.line((24, 6, 39, 6), fill=(240, 246, 255))
    d.line((19, 14, 44, 14), fill=(70, 20, 25))
    d.line((20, 13, 43, 13), fill=(240, 246, 255))

    # chimney
    d.rectangle((35, 3, 38, 8), fill=(110, 60, 55), outline=(60, 30, 30))
    d.line((35, 3, 38, 3), fill=(240, 246, 255))

    # smoke
    for i in range(6):
        t = (tick * 0.3 + i * 1.6)
        yy = 2 - (t % 10) * 0.9 + 0
        yy = 2 - ((tick * 0.25 + i * 1.7) % 10)
        xx = 36.5 + ((tick * 0.25 + i * 1.7) % 10) * 0.6 + (1 if i % 2 else -1) * 0.6
        a = 1 - ((tick * 0.25 + i * 1.7) % 10) / 10
        g = int(60 + 120 * a)
        px(d, int(xx), int(yy), (g, g, g + 10))

    # window with flicker
    fl = 0 if (tick // 3) % 7 else -25
    wc = (255 + fl, 200 + fl, 70)
    d.rectangle((25, 18, 30, 23), fill=wc, outline=(60, 30, 15))
    d.line((27, 18, 27, 23), fill=(60, 30, 15))
    d.line((25, 20, 30, 20), fill=(60, 30, 15))

    # door
    d.rectangle((34, 19, 38, 26), fill=(80, 40, 20), outline=(45, 22, 10))
    px(d, 37, 23, (255, 210, 80))

    # light glow on snow
    for x in range(24, 32):
        px(d, x, 27, (240, 215, 140))
    for x in range(26, 30):
        px(d, x, 28, (225, 200, 130))

    # snow on ground in front
    d.line((22, 27, 41, 27), fill=(215, 225, 245))

    # falling snow
    for f in FLAKES:
        y = (f[1] + tick * f[2]) % H
        x = (f[0] + int(1.5 * ((tick * f[2] * 0.5 + f[0]) % 4 - 2) / 2)) % W
        px(d, int(x), int(y), (255, 255, 255) if f[2] > 0.4 else (170, 180, 220))

    return img
