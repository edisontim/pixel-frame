"""Renders the first 5 seconds of a scene into one PNG, so Claude can see its drawing.

Usage: preview-scene <scene.py> [output.png]   (default ~/preview.png)
"""
import os
import sys

from PIL import Image

from scene_runner import HEIGHT, WIDTH, render_frames

SCALE = 8
GAP = 8


def main():
    scene_path = sys.argv[1]
    output_path = sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser("~/preview.png")
    try:
        frame_ms, frames, _ = render_frames(scene_path, 5000, 30)
    except RuntimeError as error:
        sys.exit(f"the scene failed:\n{error}")

    picks = [frames[len(frames) * i // 4] for i in range(4)]
    sheet = Image.new("RGB", (2 * WIDTH * SCALE + GAP, 2 * HEIGHT * SCALE + GAP), "#444444")
    for index, frame in enumerate(picks):
        x, y = (index % 2) * (WIDTH * SCALE + GAP), (index // 2) * (HEIGHT * SCALE + GAP)
        sheet.paste(frame.resize((WIDTH * SCALE, HEIGHT * SCALE), Image.NEAREST), (x, y))
    sheet.save(output_path)
    print(f"ok: {len(frames)} frames at {frame_ms}ms. Saved 4 of them (left to right, top to bottom) to {output_path}")


if __name__ == "__main__":
    main()
