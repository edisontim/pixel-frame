"""Runs one scene file and streams its frames as raw 64x32 RGB.

A scene is a Python file with `render_frame(tick) -> PIL.Image` (64x32) and an
optional `FRAME_MS` (default 80). It runs in its own process, so a scene that
crashes or hangs never takes the screen down with it.

Usage: python3 scene_runner.py <scene.py> --duration-ms N
Output: one JSON header line {"frame_ms": 80}, then 6144 bytes per frame.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys

from PIL import Image

WIDTH, HEIGHT = 64, 32
FRAME_BYTES = WIDTH * HEIGHT * 3


def render_frames(scene_path, duration_ms, timeout_seconds, user=None):
    """Runs the scene in a subprocess for duration_ms of animation and returns (frame_ms, frames).

    Raises RuntimeError with the scene's own error output when it fails."""
    command = [sys.executable, os.path.abspath(__file__), os.path.abspath(scene_path), "--duration-ms", str(duration_ms)]
    # A clean environment: scene code never sees this process's secrets.
    environment = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "PYTHONUNBUFFERED": "1"}
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout_seconds, env=environment, user=user, cwd=os.path.dirname(os.path.abspath(scene_path)))
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"the scene took longer than {timeout_seconds}s to render {duration_ms}ms of frames")
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode(errors="replace")[-3000:] or f"exit code {result.returncode}")
    header, _, body = result.stdout.partition(b"\n")
    frame_ms = json.loads(header)["frame_ms"]
    frames = [Image.frombytes("RGB", (WIDTH, HEIGHT), body[i:i + FRAME_BYTES]) for i in range(0, len(body) - FRAME_BYTES + 1, FRAME_BYTES)]
    return frame_ms, frames


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scene")
    parser.add_argument("--duration-ms", type=int, required=True, help="how much animation to render")
    arguments = parser.parse_args()

    # Frames go to the real stdout; anything the scene prints goes to stderr.
    frames_out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    scene_path = os.path.abspath(arguments.scene)
    sys.path.insert(0, os.path.dirname(scene_path))
    spec = importlib.util.spec_from_file_location("scene", scene_path)
    scene = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scene)
    frame_ms = max(20, min(2000, int(getattr(scene, "FRAME_MS", 80))))
    frames_out.write((json.dumps({"frame_ms": frame_ms}) + "\n").encode())
    frames_out.flush()

    for tick in range(max(1, arguments.duration_ms // frame_ms)):
        image = scene.render_frame(tick)
        if image.size != (WIDTH, HEIGHT):
            sys.exit(f"render_frame({tick}) returned {image.size[0]}x{image.size[1]}, expected {WIDTH}x{HEIGHT}")
        frames_out.write(image.convert("RGB").tobytes())
        frames_out.flush()


if __name__ == "__main__":
    main()
