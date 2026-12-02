"""Cute hopping dinosaur at sunset, rendered as a 64x32 animated WebP for the Tidbyt.

Usage: python3 scenes/dino.py scenes/dino.webp
"""
import math
import sys

from PIL import Image

WIDTH, HEIGHT = 64, 32
FRAME_MS = 80
FRAME_COUNT = 180  # 14.4s, just under Tidbyt's 15s slot

SKY_BANDS = [(0, "#241a4f"), (5, "#3b2266"), (9, "#6a2c7d"), (13, "#b23f7c"), (17, "#ea6a72"), (20, "#ffa36c")]
DINO = [
    "........DDDDD...",
    ".......DGGGGGD..",
    "......DGGGGWEGD.",
    "......DGGGGEEGD.",
    "......DGGGGGGGGD",
    "......DGGGGGCGGD",
    "...S..DGGGGGGDD.",
    "..SSDDGGGGGGD...",
    ".SDGGGGGGBBGDG..",
    "DGGGGGGGBBBGD...",
    ".DDGGGGGBBBGD...",
    "...DGGGGGGGD....",
    "...DGGD.DGGD....",
    "...DDD..DDD.....",
]
DINO_STEP = DINO[:12] + ["....DGGDDGGD....", "....DDD.DDD....."]
DINO_COLORS = {"D": "#2f8f45", "G": "#5fd068", "B": "#d9f7a8", "S": "#ff8fb1", "E": "#1b1b1b", "W": "#ffffff", "C": "#ff9aa8"}
STARS = [(5, 1), (14, 3), (27, 1), (36, 4), (58, 2), (62, 5), (44, 1), (20, 6), (51, 4)]
CLOUD = ["..PPP....", ".PPPPPP..", "PPPPPPPPP", ".QQQQQQQ."]


def sky_color(x, y):
    band = max(i for i, (start, _) in enumerate(SKY_BANDS) if y >= start)
    # Checkerboard the first row of each band so the gradient looks pixel-art dithered.
    if band > 0 and y == SKY_BANDS[band][0] and (x + y) % 2 == 0:
        return SKY_BANDS[band - 1][1]
    return SKY_BANDS[band][1]


def render_frame(tick):
    pixels = [[sky_color(x, y) for x in range(WIDTH)] for y in range(HEIGHT)]

    for i, (x, y) in enumerate(STARS):
        if (tick + i * 5) % 20 < 15:
            pixels[y][x] = "#ffffff" if i % 2 else "#cbbcff"

    for y in range(12, 26):
        for x in range(38, 58):
            distance = math.hypot(x - 47, y - 21)
            if distance <= 6.2:
                pixels[y][x] = "#ffeaa0" if distance <= 4 else "#ffd36b"

    cloud_offset = tick * 0.15
    for base_x, base_y in [(0, 7), (36, 12)]:
        cloud_x = round((base_x - cloud_offset) % 76) - 10
        for row_index, row in enumerate(CLOUD):
            for column_index, cell in enumerate(row):
                x = cloud_x + column_index
                if cell != "." and 0 <= x < WIDTH:
                    pixels[base_y + row_index][x] = "#ffc7d6" if cell == "P" else "#f39ab6"

    hill_offset = tick * 0.3
    for x in range(WIDTH):
        top = round(21 + 2 * math.sin((x + hill_offset) / 6) + 1.5 * math.sin((x + hill_offset) / 11))
        for y in range(top, 26):
            pixels[y][x] = "#7a4f96" if y == top else "#5a3d7a"

    for x in range(WIDTH):
        ground_x = x + tick
        pixels[26][x] = "#a6ea86" if ground_x % 7 == 0 else "#6fd36a"
        for y in range(27, 32):
            pixels[y][x] = "#3c9a52" if (ground_x + y) % 2 else "#348a49"
        if ground_x % 23 == 5:
            pixels[27][x] = "#ff8fb1"
        if ground_x % 31 == 12:
            pixels[28][x] = "#ffe066"
        if ground_x % 17 == 9:
            pixels[29][x] = "#2b7a40"

    cycle = tick % 26
    in_air = cycle < 14
    height = round(10 * math.sin(math.pi * cycle / 14)) if in_air else 0
    sprite = DINO_STEP if (not in_air and (tick // 2) % 2) else DINO
    blinking = tick % 40 < 2
    dino_x, dino_y = 16, 12 - height

    shadow_width = max(3, 10 - height)
    for i in range(shadow_width):
        pixels[26][dino_x + 3 + (10 - shadow_width) // 2 + i] = "#3f8f3f"

    for row_index, row in enumerate(sprite):
        for column_index, cell in enumerate(row):
            if cell == ".":
                continue
            color = DINO_COLORS["D"] if blinking and cell in "EW" else DINO_COLORS[cell]
            y = dino_y + row_index
            if 0 <= y < HEIGHT:
                pixels[y][dino_x + column_index] = color

    if 14 <= cycle < 18:
        step = cycle - 14
        y = 25 - (1 if step > 1 else 0)
        for x in (dino_x + 2 - step, dino_x + 12 + step):
            if 0 <= x < WIDTH:
                pixels[y][x] = "#f3e6c8"

    image = Image.new("RGB", (WIDTH, HEIGHT))
    image.putdata([tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)) for row in pixels for color in row])
    return image


if __name__ == "__main__":
    frames = [render_frame(tick) for tick in range(FRAME_COUNT)]
    frames[0].save(sys.argv[1], save_all=True, append_images=frames[1:], duration=FRAME_MS, loop=0, lossless=True)
