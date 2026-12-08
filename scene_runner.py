"""Runs one scene file and streams its frames as raw 64x32 RGB.

A scene is a Python file with `render_frame(tick) -> PIL.Image` (64x32), an
optional `FRAME_MS` (default 80) and an optional `REFRESH_SECONDS`: how often the
screen runs it again because its picture changes (default 60, 0 = never). It runs
in its own process, so a scene that crashes or hangs never takes the screen down with it.

Usage: python3 scene_runner.py <scene.py> --duration-ms N [--wait]
Output: one JSON header line {"frame_ms": 80, "refresh_seconds": 60}, then 6144 bytes per frame.
--wait loads Pillow first, then runs the scene when a line arrives on stdin.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time

from PIL import Image

WIDTH, HEIGHT = 64, 32
FRAME_BYTES = WIDTH * HEIGHT * 3
# Scenes that don't say how often they change run again every minute, in case they show live data.
DEFAULT_REFRESH_SECONDS = 60
# Each run slows the LED panel's repaints for a second, so no scene runs more often than this.
MIN_REFRESH_SECONDS = 30


def start_runner(scene_path, duration_ms, user=None, wait=False):
    """Starts the subprocess that runs the scene; stream_frames reads its frames.

    With wait it loads Python and Pillow, most of a second on the Pi, then holds until stream_frames."""
    command = [sys.executable, os.path.abspath(__file__), os.path.abspath(scene_path), "--duration-ms", str(duration_ms)] + ["--wait"] * wait
    # A clean environment: scene code never sees this process's secrets.
    # No compiled copy of the scene is kept: Python trusts one by its file's size and second of writing, so a
    # second scene of the same size, written within that second, would run the first one again.
    environment = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.Popen(command, stdin=subprocess.PIPE if wait else None, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=environment, user=user, cwd=os.path.dirname(os.path.abspath(scene_path)))


def stream_frames(runner, timeout_seconds):
    """Returns (frame_ms, refresh_seconds, frames) of the runner's scene; frames gives each frame as soon as it is rendered.

    Raises RuntimeError with the scene's own error output when the scene fails: here, or while frames is read.
    Killing the runner ends frames the same way."""
    deadline = time.monotonic() + timeout_seconds
    stopwatch = threading.Timer(timeout_seconds, runner.kill)
    stopwatch.daemon = True
    stopwatch.start()
    # Read on the side: a scene that prints a lot would otherwise fill the pipe and stop.
    error_output = []
    error_reader = threading.Thread(target=lambda: error_output.append(runner.stderr.read()), daemon=True)
    error_reader.start()

    def finish():
        """Waits for the runner to end; raises unless its scene rendered to the end."""
        exit_code = runner.wait()
        stopwatch.cancel()
        error_reader.join(1)
        runner.stdout.close()
        if not error_reader.is_alive():
            runner.stderr.close()
        if exit_code and time.monotonic() >= deadline:
            raise RuntimeError(f"the scene took longer than {timeout_seconds}s to render")
        if exit_code:
            raise RuntimeError(b"".join(error_output).decode(errors="replace")[-3000:] or f"exit code {exit_code}")

    if runner.stdin:
        try:
            runner.stdin.write(b"\n")
            runner.stdin.close()
        except OSError:
            pass  # it has already ended: finish() says why
    header = runner.stdout.readline()
    if not header:
        finish()
        raise RuntimeError("the scene runner ended without rendering")
    header = json.loads(header)

    def frames():
        while len(frame := runner.stdout.read(FRAME_BYTES)) == FRAME_BYTES:
            yield Image.frombytes("RGB", (WIDTH, HEIGHT), frame)
        finish()

    return header["frame_ms"], header["refresh_seconds"], frames()


def render_frames(scene_path, duration_ms, timeout_seconds, user=None):
    """Runs the scene in a subprocess for duration_ms of animation and returns (frame_ms, frames, refresh_seconds).

    Raises RuntimeError with the scene's own error output when it fails."""
    frame_ms, refresh_seconds, frames = stream_frames(start_runner(scene_path, duration_ms, user), timeout_seconds)
    return frame_ms, list(frames), refresh_seconds


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scene")
    parser.add_argument("--duration-ms", type=int, required=True, help="how much animation to render")
    parser.add_argument("--wait", action="store_true", help="load Pillow, then run the scene when a line arrives on stdin")
    arguments = parser.parse_args()

    if arguments.wait:
        # Loaded ahead, with the file formats fonts and pictures need: the scene then starts at once.
        from PIL import ImageDraw, ImageFont  # noqa: F401
        Image.preinit()
        if not sys.stdin.readline():
            sys.exit()  # the screen went away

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
    refresh_seconds = int(getattr(scene, "REFRESH_SECONDS", DEFAULT_REFRESH_SECONDS) or 0)
    if refresh_seconds:
        refresh_seconds = max(MIN_REFRESH_SECONDS, refresh_seconds)
    frames_out.write((json.dumps({"frame_ms": frame_ms, "refresh_seconds": refresh_seconds}) + "\n").encode())
    frames_out.flush()

    for tick in range(max(1, arguments.duration_ms // frame_ms)):
        image = scene.render_frame(tick)
        if image.size != (WIDTH, HEIGHT):
            sys.exit(f"render_frame({tick}) returned {image.size[0]}x{image.size[1]}, expected {WIDTH}x{HEIGHT}")
        frames_out.write(image.convert("RGB").tobytes())
        frames_out.flush()


if __name__ == "__main__":
    main()
