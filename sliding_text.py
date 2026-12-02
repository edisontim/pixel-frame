"""Sliding text: an answer that slides across the screen, right to left, on repeat.

A scene shows it with:
    import sys; sys.path.insert(0, "/opt/pixel-frame")
    from sliding_text import slide
    FRAME_MS, render_frame = slide("The Eiffel Tower is 330 m tall.")
"""
import os

from PIL import Image, ImageDraw, ImageFont

FONT = ImageFont.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "6x13.pil"))
FRAME_MS = 40  # one pixel per frame: 25 pixels a second, easy to read
GAP = 32  # blank pixels between the end of the text and its next pass


def slide(text, color="#ffd54a"):
    """Returns (FRAME_MS, render_frame) for a scene showing text sliding across."""
    # The bitmap font only has Latin-1 characters: swap common typography, replace the rest.
    text = text.translate(str.maketrans({"—": "-", "–": "-", "’": "'", "‘": "'", "“": '"', "”": '"', "…": "..."}))
    text = text.encode("latin-1", "replace").decode("latin-1")
    width = int(FONT.getlength(text))
    top = (32 - 13) // 2

    def render_frame(tick):
        image = Image.new("RGB", (64, 32))
        # Enters at the right edge, leaves at the left, then comes back.
        x = 64 - tick % (width + 64 + GAP)
        ImageDraw.Draw(image).text((x, top), text, font=FONT, fill=color)
        return image

    return FRAME_MS, render_frame
