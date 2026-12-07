"""Text on the screen: still and centered when it fits on two lines, else rolling up two lines
at a time, like film credits that pause on each line.

A scene shows it with:
    import sys; sys.path.insert(0, "/opt/pixel-frame")
    from sliding_text import show_text
    FRAME_MS, render_frame = show_text("Dinner's ready")

slide() always slides one line right to left, on repeat: for a ticker inside a scene.
"""
import os

from PIL import Image, ImageDraw, ImageFont

FONT = ImageFont.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "6x13.pil"))
FONT_HEIGHT = 13
COLOR = "#ffd54a"
FRAME_MS = 40  # one pixel per frame: 25 pixels a second, easy to read
GAP = 32  # blank pixels between the end of the text and its next pass
LINE_GAP = 2  # between the two lines
LINE_STEP = FONT_HEIGHT + LINE_GAP
STILL_FRAME_MS = 2000  # still text: the longest frame the screen takes
# Rolling text holds each pair of lines 2 s, then rolls up one line, a pixel a frame. Long text
# holds less, so it all goes by within the 30 s the screen loops, but never under 1 s.
HOLD_FRAMES, SHORTEST_HOLD_FRAMES, LOOP_FRAMES = 50, 25, 30_000 // FRAME_MS


def show_text(text, color=COLOR):
    """Returns (FRAME_MS, render_frame): still text centered on up to two lines, about 10
    letters each, or text rolling up two lines at a time when it is longer."""
    lines = wrap_to_width(to_font_characters(text), 64)
    if len(lines) <= 2:
        image = Image.new("RGB", (64, 32))
        draw_lines(ImageDraw.Draw(image), lines, (32 - len(lines) * LINE_STEP + LINE_GAP) // 2, color)
        return STILL_FRAME_MS, lambda tick: image
    # A blank line after the last one, then it starts over.
    lines = lines + [""]
    hold = max(SHORTEST_HOLD_FRAMES, min(HOLD_FRAMES, LOOP_FRAMES // len(lines) - LINE_STEP))
    top = (32 - 2 * LINE_STEP + LINE_GAP) // 2

    def render_frame(tick):
        step, frame = divmod(tick % (len(lines) * (hold + LINE_STEP)), hold + LINE_STEP)
        rolled = max(0, frame - hold)  # pixels rolled up towards the next line
        image = Image.new("RGB", (64, 32))
        visible = [lines[(step + index) % len(lines)] for index in range(3)]
        draw_lines(ImageDraw.Draw(image), visible, top - rolled, color)
        return image

    return FRAME_MS, render_frame


def draw_lines(draw, lines, top, color):
    """Each line centered, one under the other, from top."""
    for index, line in enumerate(lines):
        draw.text(((64 - int(FONT.getlength(line))) // 2, top + index * LINE_STEP), line, font=FONT, fill=color)


def slide(text, color=COLOR):
    """Returns (FRAME_MS, render_frame) for a scene showing text sliding across."""
    text = to_font_characters(text)
    width = int(FONT.getlength(text))
    top = (32 - FONT_HEIGHT) // 2

    def render_frame(tick):
        image = Image.new("RGB", (64, 32))
        # Enters at the right edge, leaves at the left, then comes back.
        x = 64 - tick % (width + 64 + GAP)
        ImageDraw.Draw(image).text((x, top), text, font=FONT, fill=color)
        return image

    return FRAME_MS, render_frame


def wrap_to_width(text, width):
    """The words in lines no wider than width pixels. A word wider than that is split with hyphens."""
    lines = []
    for word in text.split():
        pieces = []
        while FONT.getlength(word) > width:
            cut = len(word) - 1
            while FONT.getlength(word[:cut] + "-") > width:
                cut -= 1
            pieces.append(word[:cut] + "-")
            word = word[cut:]
        for piece in pieces + [word]:
            if lines and not lines[-1].endswith("-") and FONT.getlength(f"{lines[-1]} {piece}") <= width:
                lines[-1] = f"{lines[-1]} {piece}"
            else:
                lines.append(piece)
    return lines


def to_font_characters(text):
    """The bitmap font only has Latin-1 characters: swap common typography, replace the rest."""
    text = text.translate(str.maketrans({"—": "-", "–": "-", "’": "'", "‘": "'", "“": '"', "”": '"', "…": "..."}))
    return text.encode("latin-1", "replace").decode("latin-1")
