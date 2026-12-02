"""The scene that shows the QR code to connect a service, for a phone to scan.

    import sys; sys.path.insert(0, "/opt/pixel-frame")
    from connect_screen import qr_scene
    FRAME_MS, render_frame = qr_scene("strava")

Once the service is connected, it shows a check mark instead (the screen reloads scenes every minute).
"""
import json
import urllib.request

from PIL import Image, ImageDraw, ImageFont

FONT = "/opt/pixel-frame/fonts/tom-thumb.pil"


def qr_scene(name):
    with urllib.request.urlopen(f"http://127.0.0.1:8066/qr/{name}", timeout=5) as response:
        code = json.load(response)
    image = Image.new("RGB", (64, 32))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load(FONT)
    label = name.upper()[:8]
    if code["connected"]:
        draw.text((2, 8), label, font=font, fill=(255, 255, 255))
        draw.text((2, 18), "CONNECTED", font=font, fill=(74, 222, 128))
        return 1000, lambda tick: image
    # Dark modules on a lit square, like on paper, with as wide a light border as fits.
    modules = code["modules"]
    border = (32 - len(modules)) // 2
    size = len(modules) + 2 * border
    top = (32 - size) // 2
    draw.rectangle((0, top, size - 1, top + size - 1), fill=(200, 200, 200))
    for row, line in enumerate(modules):
        for column, dark in enumerate(line):
            if dark:
                image.putpixel((border + column, top + border + row), (0, 0, 0))
    draw.text((size + 2, 6), label[:(64 - size - 2) // 4], font=font, fill=(255, 255, 255))
    draw.text((size + 2, 16), "SCAN TO", font=font, fill=(150, 150, 150))
    draw.text((size + 2, 23), "CONNECT", font=font, fill=(150, 150, 150))
    return 1000, lambda tick: image
