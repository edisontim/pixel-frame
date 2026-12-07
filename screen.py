"""Keeps the current scene on the display.

Watches the scene file; when it changes, or as often as the scene says its picture
changes (REFRESH_SECONDS), it renders the scene and shows it. A scene that fails
leaves the last good one up.
Displays: the LED panel on the Pi, the Tidbyt, or a test screen in the browser at
http://localhost:8064.

Usage: python3 screen.py [--display matrix|tidbyt|browser] [--scene current_scene.py] [--scene-user claude]
The Tidbyt needs TIDBYT_API_TOKEN and TIDBYT_DEVICE_ID in the environment or .env.
"""
import argparse
import base64
import io
import hashlib
import json
import logging
import math
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

from scene_runner import DEFAULT_REFRESH_SECONDS, HEIGHT, WIDTH, render_frames

TIDBYT_PUSH_URL = "https://api.tidbyt.com/v0/devices/{}/push"
# Pushing with an installation ID keeps the drawing in the Tidbyt's rotation.
TIDBYT_INSTALLATION_ID = "pixelframe"
# The Tidbyt shows an app for 15s and loops shorter animations to fill it.
TIDBYT_SLOT_MS = 14_500
BROWSER_PORT = 8064
# The browser and the LED panel loop this much animation.
LOOP_MS = 30_000
# Full brightness still draws less than 50 did before the repaint cap, which leaves the LEDs
# dark longer: the USB-C adapter's current is unknown, and a full white panel draws 4 A.
MATRIX_BRIGHTNESS = 100
# The top-right 3x3 LEDs while voice listening is busy: color, pulse period in seconds.
VOICE_PIXELS = {"listening": ((74, 222, 128), 0.8), "thinking": ((251, 191, 36), 1.6)}
RENDER_TIMEOUT_SECONDS = 60


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--display", choices=["matrix", "tidbyt", "browser"], default="tidbyt")
    parser.add_argument("--scene", default="current_scene.py")
    parser.add_argument("--scene-user", help="run scene code as this user (needs root)")
    parser.add_argument("--voice-state", default="voice-state", help="listen.py writes idle, listening or thinking here")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    load_env_file(".env")
    if arguments.display == "tidbyt":
        api_token, device_id = os.environ["TIDBYT_API_TOKEN"], os.environ["TIDBYT_DEVICE_ID"]
        duration_ms, show = TIDBYT_SLOT_MS, lambda frame_ms, frames: push_to_tidbyt(api_token, device_id, encode_webp(frame_ms, frames))
    elif arguments.display == "matrix":
        duration_ms, show = LOOP_MS, play_on_matrix(arguments.voice_state)
    else:
        duration_ms, show = LOOP_MS, serve_in_browser(BROWSER_PORT, arguments.voice_state)
        logging.info("test screen at http://localhost:%d", BROWSER_PORT)

    last_modified, last_render, last_fingerprint, refresh_seconds = None, 0.0, None, DEFAULT_REFRESH_SECONDS
    while True:
        modified = os.path.getmtime(arguments.scene) if os.path.exists(arguments.scene) else None
        # refresh_seconds 0: the picture never changes, so only a new scene file is rendered.
        if modified is not None and (modified != last_modified or (refresh_seconds and time.monotonic() - last_render > refresh_seconds)):
            last_modified, last_render = modified, time.monotonic()
            # A failed render is tried again after the default wait.
            refresh_seconds = DEFAULT_REFRESH_SECONDS
            try:
                frame_ms, frames, refresh_seconds = render_frames(arguments.scene, duration_ms, RENDER_TIMEOUT_SECONDS, arguments.scene_user)
                # Unchanged frames are not shown again; live scenes update when their data changes.
                fingerprint = hashlib.sha256(str(frame_ms).encode() + b"".join(frame.tobytes() for frame in frames)).digest()
                if fingerprint != last_fingerprint:
                    show(frame_ms, frames)
                    last_fingerprint = fingerprint
                    logging.info("showing %s (%d frames)", arguments.scene, len(frames))
            except Exception as error:
                logging.warning("scene failed, keeping the last one up: %s", error)
        time.sleep(0.5)


def encode_webp(frame_ms, frames):
    output = io.BytesIO()
    frames[0].save(output, format="WEBP", save_all=True, append_images=frames[1:], duration=frame_ms, loop=0, lossless=True)
    return output.getvalue()


def push_to_tidbyt(api_token, device_id, image):
    body = json.dumps({"image": base64.b64encode(image).decode(), "installationID": TIDBYT_INSTALLATION_ID, "background": False}).encode()
    request = urllib.request.Request(TIDBYT_PUSH_URL.format(device_id), data=body, method="POST", headers={
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    })
    try:
        urllib.request.urlopen(request, timeout=20).close()
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"tidbyt push returned {error.code}: {error.read().decode(errors='replace')}")


def serve_in_browser(port, voice_state_path):
    """Serves the test screen; returns the function that puts a new image on it."""
    current = {"image": b"", "version": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                self.reply("text/html; charset=utf-8", BROWSER_PAGE.encode())
            elif path == "/version":
                self.reply("text/plain", str(current["version"]).encode())
            elif path == "/scene.webp":
                self.reply("image/webp", current["image"])
            elif path == "/voice":
                self.reply("text/plain", read_voice_state(voice_state_path).encode())
            else:
                self.send_error(404)

        def reply(self, content_type, body):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *arguments):
            pass

    server = ThreadingHTTPServer(("", port), Handler)  # reachable from the home network, e.g. http://pixel-frame.local:8064
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def show(frame_ms, frames):
        current.update(image=encode_webp(frame_ms, frames), version=current["version"] + 1)
    return show


def play_on_matrix(voice_state_path):
    """Plays scenes on the LED panel; returns the function that puts a new one on it."""
    from rgbmatrix import RGBMatrix, RGBMatrixOptions  # installed on the Pi only

    options = RGBMatrixOptions()
    options.rows, options.cols = HEIGHT, WIDTH
    # "-pwm": a wire between pins 4 and 18 on the Bonnet lets the Pi's hardware time the LEDs,
    # which stops the shimmer of software timing.
    options.hardware_mapping = "adafruit-hat-pwm"
    # The wake word model fills the memory bus and slowed some repaints to 146 a second. Fewer
    # GPIO writes (slowdown 1) and 7-bit colors keep even those above the cap below.
    options.gpio_slowdown = 1
    options.pwm_bits = 7
    options.pwm_dither_bits = 1
    # A steady 160 repaints a second: a repaint that comes in late shows as a flicker. At 200,
    # the wake word model and scene renders made 8% of seconds have a late one.
    options.limit_refresh_rate_hz = 160
    options.brightness = MATRIX_BRIGHTNESS
    # Stays root: scenes run as another user, which only root can start.
    options.drop_privileges = False
    matrix = RGBMatrix(options=options)
    current = {"frame_ms": 1000, "frames": [Image.new("RGB", (WIDTH, HEIGHT))], "version": 0}

    def play():
        canvas = matrix.CreateFrameCanvas()
        version, index, voice_state, voice_checked = None, 0, "idle", 0.0
        while True:
            if current["version"] != version:
                version, frame_ms, frames, index = current["version"], current["frame_ms"], current["frames"], 0
            frame = frames[index % len(frames)]
            index += 1
            # A frame is redrawn every 40 ms while it is up, so the voice pixels pulse even on
            # slow scenes. A new scene cuts it short.
            frame_ends = time.monotonic() + frame_ms / 1000
            while (now := time.monotonic()) < frame_ends and current["version"] == version:
                if now - voice_checked > 0.3:
                    voice_state, voice_checked = read_voice_state(voice_state_path), now
                canvas.SetImage(with_voice_pixels(frame, voice_state, now))
                canvas = matrix.SwapOnVSync(canvas)
                time.sleep(max(0.0, min(0.04, frame_ends - time.monotonic())))

    threading.Thread(target=play, daemon=True).start()

    def show(frame_ms, frames):
        current.update(frame_ms=frame_ms, frames=frames, version=current["version"] + 1)
    return show


def with_voice_pixels(frame, voice_state, now):
    """The frame with the top-right 3x3 LEDs pulsing green (listening) or amber (working on the request)."""
    if voice_state not in VOICE_PIXELS:
        return frame
    color, period = VOICE_PIXELS[voice_state]
    # Like the test screen: full brightness, down to 35% halfway through the pulse, back up.
    level = 1 - 0.65 * (1 - math.cos(2 * math.pi * now / period)) / 2
    image = frame.copy()
    image.paste(tuple(round(channel * level) for channel in color), (WIDTH - 3, 0, WIDTH, 3))
    return image


def read_voice_state(path):
    """idle, listening or thinking; idle when nothing is listening."""
    try:
        return open(path).read().strip() or "idle"
    except OSError:
        return "idle"


# A 64x32 LED panel look: big square pixels with round LED dots, and a frame around it.
# The voice indicator is the matrix's own top-right 3x3 LEDs: green pulsing while
# listening, amber while working on the request, like the LED panel's.
BROWSER_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Pixel frame</title>
<style>
html, body { margin: 0; height: 100%; background: #161616; display: flex; align-items: center; justify-content: center; }
.frame { padding: 22px; background: #0b0b0b; border-radius: 16px; box-shadow: 0 0 0 10px #3a3530; }
.panel { position: relative; }
img { display: block; width: min(88vw, 1024px); aspect-ratio: 2 / 1; image-rendering: pixelated; }
.voice { position: absolute; top: 0; right: 0; width: calc(100% * 3 / 64); height: calc(100% * 3 / 32); opacity: 0; }
.voice.listening { opacity: 1; background: #4ade80; animation: pulse 0.8s infinite; }
.voice.thinking { opacity: 1; background: #fbbf24; animation: pulse 1.6s infinite; }
@keyframes pulse { 50% { opacity: 0.35; } }
.leds { position: absolute; inset: 0; pointer-events: none;
  background: radial-gradient(circle, transparent 52%, rgba(0, 0, 0, 0.9) 74%);
  background-size: calc(100% / 64) calc(100% / 32); }
</style></head>
<body><div class="frame"><div class="panel"><img id="scene" alt="" src="/scene.webp?v=0"><div class="voice" id="voice"></div><div class="leds"></div></div></div>
<script>
let version = "0";
setInterval(async () => {
  const latest = await (await fetch("/version")).text();
  if (latest !== version) { version = latest; document.getElementById("scene").src = "/scene.webp?v=" + latest; }
}, 1000);
setInterval(async () => {
  document.getElementById("voice").className = "voice " + (await (await fetch("/voice")).text());
}, 300);
</script></body></html>
"""


def load_env_file(path):
    """Reads KEY=VALUE lines into the environment without overriding what is already set."""
    if not os.path.exists(path):
        return
    for line in open(path):
        key, found, value = line.strip().partition("=")
        if found and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
