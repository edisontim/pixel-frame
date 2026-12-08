"""Keeps the current scene on the display.

Watches the scene file; when it changes, or as often as the scene says its picture
changes (REFRESH_SECONDS), it renders the scene and shows it. A new scene is on the LED
panel from its first frame, while the rest renders. A scene that fails leaves the last
good one up. While the dashboard asks for it, a phone pairing code
covers the scene: drawn here, so Claude's scenes never see it. With no Wi-Fi, a QR code
to set the Wi-Fi up covers both.
Displays: the LED panel on the Pi, the Tidbyt, or a test screen in the browser at
http://localhost:8064.

Usage: python3 screen.py [--display matrix|tidbyt|browser] [--scene current_scene.py] [--scene-user claude] [--pairing-code-file PATH] [--drawing-file PATH] [--wifi-state-file PATH]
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

import segno
import segno.helpers
from PIL import Image, ImageDraw, ImageFont

import wifi
from connect_screen import draw_qr_code
from scene_runner import DEFAULT_REFRESH_SECONDS, FRAME_BYTES, HEIGHT, WIDTH, start_runner, stream_frames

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
# The dashboard shows a code this long; an older file means the dashboard stopped without removing it.
PAIRING_CODE_SECONDS = 120
# After a stroke of a phone's drawing, the next one is looked for 50 times a second for this long.
DRAWING_SECONDS = 10
# The loading picture: three dots that light up one after the other, this many frames a turn.
LOADING_FRAMES, LOADING_FRAME_MS = 16, 60
# The panel starts before the network. Until a first scene is up, one that failed is tried again this often,
# for this long after the start.
STARTING_RETRY_SECONDS, STARTING_SECONDS = 5, 180
# The clock moved by more than this since the last render: the Pi got the time from the internet.
CLOCK_SET_SECONDS = 2
FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--display", choices=["matrix", "tidbyt", "browser"], default="tidbyt")
    parser.add_argument("--scene", default="current_scene.py")
    parser.add_argument("--scene-user", help="run scene code as this user (needs root)")
    parser.add_argument("--voice-state", default="voice-state", help="listen.py writes idle, listening or thinking here")
    parser.add_argument("--pairing-code-file", help="the dashboard writes a phone pairing code here, shown over the scene")
    parser.add_argument("--drawing-file", help="the dashboard writes what a phone draws here, shown while it is newer than the scene")
    parser.add_argument("--wifi-state-file", help="the Wi-Fi fallback's state: with no Wi-Fi, the code to set it up covers everything")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    load_env_file(".env")
    if arguments.display == "tidbyt":
        api_token, device_id = os.environ["TIDBYT_API_TOKEN"], os.environ["TIDBYT_DEVICE_ID"]
        duration_ms, show = TIDBYT_SLOT_MS, lambda frame_ms, frames, complete=True: push_to_tidbyt(api_token, device_id, encode_webp(frame_ms, frames))
    elif arguments.display == "matrix":
        duration_ms, show = LOOP_MS, play_on_matrix(arguments.voice_state)
    else:
        duration_ms, show = LOOP_MS, serve_in_browser(BROWSER_PORT, arguments.voice_state)
        logging.info("test screen at http://localhost:%d", BROWSER_PORT)

    # The LED panel plays a new scene from its first frame; the Tidbyt and the test screen get scenes whole.
    plays_while_rendering = arguments.display == "matrix"

    last_modified, last_render, last_fingerprint, refresh_seconds = None, 0.0, None, DEFAULT_REFRESH_SECONDS
    # How far the clock is ahead of the time since the start, at the last render: it jumps when the clock is set.
    started, clock_at_render = time.monotonic(), time.time() - time.monotonic()
    # What covers the scene: "wifi" for the code to set the Wi-Fi up, else a phone pairing code, else a phone's
    # drawing (its lights, as bytes), else None.
    covered_by = None
    # A drawing is pushed one whole picture at a time: too many for the Tidbyt, which gets pictures over the internet.
    drawing_file, drawn_at = None if arguments.display == "tidbyt" else arguments.drawing_file, 0.0
    # on_screen is up when nothing covers it, and may still be rendering. last_whole is the last scene rendered to its end.
    on_screen, last_whole = None, None
    # The render under way, and a runner started ahead for the next one: a new scene then starts at once.
    render, next_runner, news = None, None, threading.Event()
    while True:
        news.clear()
        modified = os.path.getmtime(arguments.scene) if os.path.exists(arguments.scene) else None
        cover = "wifi" if arguments.wifi_state_file and wifi.needs_wifi_setup(arguments.wifi_state_file) else (
            read_pairing_code(arguments.pairing_code_file) or read_drawing(drawing_file, modified))
        if cover != covered_by:
            covered_by = cover
            if isinstance(cover, bytes):
                drawn_at = time.monotonic()
            if cover:
                show(1000, [cover_image(cover)])
            elif on_screen:
                show(**on_screen)
        new_scene = modified is not None and modified != last_modified
        # The Pi keeps no time while off: a scene drawn before the internet gave the time is drawn again with it.
        clock_set = abs(time.time() - time.monotonic() - clock_at_render) > CLOCK_SET_SECONDS
        # refresh_seconds 0: the picture never changes, so only a new scene file is rendered.
        if new_scene or (modified is not None and not render and (clock_set or refresh_seconds and time.monotonic() - last_render > refresh_seconds)):
            last_modified, last_render, clock_at_render = modified, time.monotonic(), time.time() - time.monotonic()
            # A failed render is tried again after the default wait.
            refresh_seconds = DEFAULT_REFRESH_SECONDS
            if render:
                render["runner"].kill()  # a newer scene takes its place
            try:
                if not next_runner or next_runner.poll() is not None:
                    next_runner = start_runner(arguments.scene, duration_ms, arguments.scene_user)
                render = {"runner": next_runner, "new_scene": new_scene, "done": False, "scene": {"frame_ms": None, "frames": [], "complete": False}}
                next_runner = None
                threading.Thread(target=read_scene, args=(render, news), daemon=True).start()
            except Exception as error:
                render = None
                logging.warning("scene failed, keeping the last one up: %s", error)
        if render:
            # done is read first: the frames are all there once it is set.
            done, scene = render["done"], render["scene"]
            if plays_while_rendering and render["new_scene"] and scene["frames"] and on_screen is not scene:
                on_screen = scene
                if not covered_by:
                    show(**scene)
            if done:
                try:
                    if "error" in render:
                        raise render["error"]
                    scene["complete"] = True
                    # Unchanged frames are not shown again; live scenes update when their data changes.
                    fingerprint = hashlib.sha256(str(scene["frame_ms"]).encode() + b"".join(frame.tobytes() for frame in scene["frames"])).digest()
                    if on_screen is scene or fingerprint != last_fingerprint:
                        on_screen = last_whole = scene
                        if not covered_by:
                            show(**scene)
                        last_fingerprint = fingerprint
                        logging.info("showing %s (%d frames)", arguments.scene, len(scene["frames"]))
                    refresh_seconds = render["refresh_seconds"]
                except Exception as error:
                    logging.warning("scene failed, keeping the last one up: %s", error)
                    if not last_whole and time.monotonic() - started < STARTING_SECONDS:
                        refresh_seconds = STARTING_RETRY_SECONDS
                    # A scene that failed after its first frames gives the panel back.
                    if on_screen is not last_whole:
                        on_screen = last_whole
                        if on_screen and not covered_by:
                            show(**on_screen)
                render = None
                # Started now, not during the render: one runner at a time loads the Pi as before.
                try:
                    next_runner = start_runner(arguments.scene, duration_ms, arguments.scene_user, wait=True)
                except Exception as error:
                    logging.warning("no scene runner started ahead: %s", error)
        # A changed scene file is seen within this wait; a first frame or a finished render ends it early.
        # While a finger draws, the next stroke is looked for sooner.
        news.wait(0.02 if time.monotonic() - drawn_at < DRAWING_SECONDS else 0.1)


def read_scene(render, news):
    """Collects a render's frames as its scene makes them; sets news at the first frame and at the end."""
    scene = render["scene"]
    try:
        scene["frame_ms"], render["refresh_seconds"], frames = stream_frames(render["runner"], RENDER_TIMEOUT_SECONDS)
        for frame in frames:
            scene["frames"].append(frame)
            if len(scene["frames"]) == 1:
                news.set()
    except Exception as error:
        render["error"] = error
    render["done"] = True
    news.set()


def read_pairing_code(path):
    """The 6-digit code the dashboard asks to show, or None."""
    if not path:
        return None
    try:
        if time.time() - os.path.getmtime(path) > PAIRING_CODE_SECONDS:
            return None
        code = open(path).read().strip()
    except OSError:
        return None
    return code if len(code) == 6 and code.isascii() and code.isdigit() else None


def read_drawing(path, scene_modified):
    """What a phone drew, every light of the screen as the dashboard keeps it, while it is newer than the scene; else None."""
    try:
        if not path or os.path.getmtime(path) <= (scene_modified or 0):
            return None
        with open(path, "rb") as drawing:
            pixels = drawing.read()
    except OSError:
        return None
    return pixels if len(pixels) == FRAME_BYTES else None


def cover_image(cover):
    """The picture for what covers the scene: the code to set the Wi-Fi up, a phone's drawing, or a pairing code."""
    if cover == "wifi":
        return wifi_setup_image()
    return Image.frombytes("RGB", (WIDTH, HEIGHT), cover) if isinstance(cover, bytes) else pairing_code_image(cover)


def pairing_code_image(code):
    image = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    small, big = ImageFont.load(os.path.join(FONTS, "tom-thumb.pil")), ImageFont.load(os.path.join(FONTS, "6x13.pil"))
    draw.text(((WIDTH - int(small.getlength("PAIR PHONE"))) // 2, 4), "PAIR PHONE", font=small, fill=(150, 150, 150))
    draw.text(((WIDTH - int(big.getlength(code))) // 2, 14), code, font=big, fill=(255, 213, 74))
    return image


def wifi_setup_image():
    """A QR code that puts a phone on Patrick's own hotspot, where the page to set the Wi-Fi up opens by itself.

    The code carries the hotspot's password, which is shown nowhere else."""
    password = wifi.setup_password()
    code = segno.make(segno.helpers.make_wifi_data(ssid=wifi.SETUP_NETWORK, password=password, security="WPA" if password else "nopass"), error="l", micro=False)
    image = Image.new("RGB", (WIDTH, HEIGHT))
    size = draw_qr_code(image, code.matrix)
    draw, font = ImageDraw.Draw(image), ImageFont.load(os.path.join(FONTS, "tom-thumb.pil"))
    for top, words, color in ((5, "NO WIFI", (255, 213, 74)), (15, "SCAN TO", (150, 150, 150)), (22, "SET UP", (150, 150, 150))):
        draw.text((size + 3, top), words, font=font, fill=color)
    return image


def loading_frames():
    """Three dots that light up one after the other: on the panel from its start until there is something to show."""
    frames = []
    for frame in range(LOADING_FRAMES):
        image = Image.new("RGB", (WIDTH, HEIGHT))
        for dot in range(3):
            # A wave of light runs over the dots: each one is a fifth of a turn behind the one on its left.
            level = 0.15 + 0.85 * ((1 + math.cos(2 * math.pi * (frame / LOADING_FRAMES - dot / 5))) / 2) ** 2
            left = WIDTH // 2 - 10 + dot * 8
            image.paste(tuple(round(channel * level) for channel in (255, 213, 74)), (left, HEIGHT // 2 - 2, left + 4, HEIGHT // 2 + 2))
        frames.append(image)
    return frames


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

    server = ThreadingHTTPServer(("", port), Handler)  # reachable from the home network, e.g. http://patrick.local:8064
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def show(frame_ms, frames, complete=True):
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
    logging.info("LED panel started")
    current = {"frame_ms": LOADING_FRAME_MS, "frames": loading_frames(), "complete": True, "version": 0}
    # Set when other frames are put up: the frame that is up gives way without finishing its wait.
    changed = threading.Event()

    def play():
        canvas = matrix.CreateFrameCanvas()
        version, index, voice_state, voice_checked = None, 0, "idle", 0.0
        while True:
            if current["version"] != version:
                version, frame_ms, frames, index = current["version"], current["frame_ms"], current["frames"], 0
            # A whole scene loops. One still rendering keeps its newest frame up until the next exists.
            if index >= len(frames):
                index = 0 if current["complete"] else len(frames) - 1
            frame = frames[index]
            index += 1
            # A frame is redrawn every 40 ms while it is up, so the voice pixels pulse even on
            # slow scenes. A new scene cuts it short.
            frame_ends = time.monotonic() + frame_ms / 1000
            while (now := time.monotonic()) < frame_ends and current["version"] == version:
                if now - voice_checked > 0.3:
                    voice_state, voice_checked = read_voice_state(voice_state_path), now
                canvas.SetImage(with_voice_pixels(frame, voice_state, now))
                canvas = matrix.SwapOnVSync(canvas)
                if changed.wait(max(0.0, min(0.04, frame_ends - time.monotonic()))):
                    changed.clear()

    threading.Thread(target=play, daemon=True).start()

    def show(frame_ms, frames, complete=True):
        # The same frames again: the scene that played while it rendered is now whole, and plays on.
        if frames is current["frames"]:
            current["complete"] = complete
        else:
            current.update(frame_ms=frame_ms, frames=frames, complete=complete, version=current["version"] + 1)
            changed.set()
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
