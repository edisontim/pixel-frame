"""A product video of Patrick: build/patrick.mp4, 1920x1080, about 48 seconds, with music.

Run: uv run --python 3.13 --with manifold3d --with numpy --with pillow --with playwright case/video.py
     add --stills 210 900 to render only those frames to build/video/, for checking.
Needs Google Chrome (it renders the 3D page, headless) and ffmpeg.

The case comes from case.py, the screen shows real scenes, and the music is synthesized here.
Every time in the story is in this file; the page (video.html) only draws what it is told.
"""
import argparse
import base64
import json
import mimetypes
import os
import subprocess
import sys
import urllib.parse
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPOSITORY = os.path.dirname(HERE)
OUTPUT = os.path.join(HERE, "build", "video")
sys.path.insert(0, HERE)
sys.path.insert(0, REPOSITORY)
import case  # noqa: E402

FPS, WIDTH, HEIGHT, SECONDS = 30, 1920, 1080, 48.4
SAMPLE_RATE = 48000
REVEAL_SECONDS = 0.7

SCENES = {
    "dragon": "favorites/dragon.py",
    "jellyfish": "trials/claude-fable-5-2-medium-a-jellyfish-glowing-in-the-deep-sea.py",
    "ship": "trials/claude-opus-5-5-medium-a-pirate-ship-on-the-waves.py",
    "cabin": "favorites/cabin.py",
    "fox": "trials/claude-fable-5-2-medium-a-fox-in-an-autumn-forest.py",
    "cat": "trials/claude-opus-5-5-medium-a-cat-sleeping-on-the-moon.py",
    "dino": "examples/dino.py",
}
ANSWER = "330 m tall!"
SCREEN_CHANGES = [(7.0, "dragon"), (15.0, "jellyfish"), (20.6, "answer"), (25.4, "ship"),
                  (39.6, "cabin"), (40.8, "fox"), (42.0, "cat"), (43.2, "dino")]
VOICE = [(3.2, 5.4, "listening"), (5.4, 7.0, "thinking"), (12.6, 14.0, "listening"), (14.0, 15.0, "thinking"),
         (18.4, 19.8, "listening"), (19.8, 20.6, "thinking")]
CAPTIONS = [
    {"start": 0.9, "end": 2.9, "kind": "title", "text": "Patrick", "subtitle": "The pixel frame you talk to"},
    {"start": 3.0, "end": 6.9, "kind": "voice", "text": "Hey Patrick, draw a dragon breathing fire."},
    {"start": 8.2, "end": 11.8, "kind": "line", "text": "Claude draws it for you, pixel by pixel."},
    {"start": 12.4, "end": 15.4, "kind": "voice", "text": "Hey Patrick, a jellyfish glowing in the deep sea."},
    {"start": 16.0, "end": 18.0, "kind": "line", "text": "Anything you can imagine."},
    {"start": 18.2, "end": 21.0, "kind": "voice", "text": "Hey Patrick, how tall is the Eiffel Tower?"},
    {"start": 22.0, "end": 25.0, "kind": "line", "text": "It answers questions too."},
    {"start": 39.8, "end": 43.0, "kind": "line", "text": "Keep your favorites. Patrick shuffles them."},
    {"start": 44.6, "end": SECONDS, "kind": "end", "text": "Patrick", "subtitle": "The pixel frame you talk to"},
]
EXPLODE = [(26.4, 28.4, 0, 1), (31.8, 33.4, 1, 0)]  # (start, end, from, to)
# Anchors are in case coordinates (mm, the back at z = 0); offsets are in pixels from the anchor.
LABELS = [
    {"start": 28.2, "end": 31.8, "part": "acrylic", "anchor": [0, 54.6, 51.0], "offset": [0, -150], "text": "Smoked acrylic"},
    {"start": 28.35, "end": 31.8, "part": "pixel_mask", "anchor": [0, -54.6, 47.0], "offset": [0, 120], "text": "Pixel mask, a cell per LED"},
    {"start": 28.5, "end": 31.8, "part": "front_frame", "anchor": [0, 58.0, 40.0], "offset": [0, -90], "text": "Graphite frame"},
    {"start": 28.65, "end": 31.8, "part": "panel", "anchor": [0, -48.0, 38.0], "offset": [0, 230], "text": "64 × 32 LED panel"},
    {"start": 28.8, "end": 31.8, "part": "pi", "anchor": [-40.0, 0.0, 18.0], "offset": [0, -170], "text": "Raspberry Pi Zero 2 W"},
    {"start": 28.95, "end": 31.8, "part": "back_cover", "anchor": [0, -58.0, 14.0], "offset": [0, 110], "text": "Rounded back"},
    {"start": 35.0, "end": 37.4, "part": "back_cover", "anchor": [*case.USB_C_CENTER, 0.0], "offset": [-160, 120], "text": "USB-C power"},
    {"start": 35.15, "end": 37.4, "part": "back_cover", "anchor": [60.0, 29.0, 0.0], "offset": [-200, -110], "text": "Hangs on the wall"},
    {"start": 35.3, "end": 37.4, "part": "back_cover", "anchor": [-74.0, 58.0, case.SPLIT - 8], "offset": [160, -120], "text": "Hears “Hey Patrick”"},
]
# Camera positions around the case's center (the case spans x ±106, y ±58, z ±26). "stop" eases to a halt there.
CAMERA = [
    {"t": 0.0, "position": [-150, 40, 640], "target": [0, 22, 0]},
    {"t": 3.0, "position": [-90, 25, 440], "target": [0, 10, 0]},
    {"t": 6.8, "position": [-40, 12, 360], "target": [0, 0, 0]},
    {"t": 12.0, "position": [150, 30, 335], "target": [0, 0, 0]},
    {"t": 13.6, "position": [50, 8, 330], "target": [0, 0, 0]},
    {"t": 15.0, "position": [0, 0, 330], "target": [0, 0, 0], "stop": True},
    {"t": 18.2, "position": [0, 0, 318], "target": [0, 0, 0]},
    {"t": 20.6, "position": [0, 0, 305], "target": [0, 0, 0]},
    {"t": 25.2, "position": [0, 0, 292], "target": [0, 0, 0], "stop": True},
    {"t": 27.2, "position": [-470, 130, 215], "target": [0, 0, 22]},
    {"t": 31.8, "position": [-440, 115, 280], "target": [0, 0, 22]},
    {"t": 33.4, "position": [-430, 110, -40], "target": [0, 0, 0]},
    {"t": 34.4, "position": [-200, 100, -400], "target": [0, 0, 0]},
    {"t": 35.2, "position": [120, 85, -420], "target": [0, 0, 0]},
    {"t": 37.4, "position": [180, 80, -400], "target": [0, 0, 0]},
    {"t": 38.3, "position": [440, 60, -10], "target": [0, 0, 0]},
    {"t": 39.2, "position": [120, 10, 360], "target": [0, 0, 0]},
    {"t": 39.8, "position": [0, 0, 340], "target": [0, 0, 0], "stop": True},
    {"t": 43.4, "position": [0, 0, 330], "target": [0, 0, 0], "stop": True},
    {"t": 45.6, "position": [0, -20, 680], "target": [0, -80, 0], "stop": True},
    {"t": SECONDS, "position": [0, -20, 690], "target": [0, -80, 0]},
]
PARTS = {  # color, opacity, roughness, how far it moves (mm) when the case comes apart
    "back_cover": ("#474b53", 1, 0.5, -105), "pi": ("#1f6b3d", 1, 0.5, -55), "mic": ("#18191c", 1, 0.5, -55),
    "panel": ("#121316", 1, 0.8, 0), "front_frame": ("#474b53", 1, 0.5, 55), "pixel_mask": ("#0b0b0d", 1, 0.85, 105),
    "acrylic": ("#08080a", 0.38, 0.35, 150),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stills", type=int, nargs="*", help="render only these frame numbers to PNG files")
    arguments = parser.parse_args()
    os.makedirs(OUTPUT, exist_ok=True)
    write_assets()
    if arguments.stills is not None:
        render(arguments.stills, still_folder=OUTPUT)
        return
    music_path = os.path.join(OUTPUT, "music.wav")
    write_music(music_path)
    video_path = os.path.join(HERE, "build", "patrick.mp4")
    encoder = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "png", "-i", "-",
                                "-i", music_path, "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
                                "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", video_path], stdin=subprocess.PIPE)
    render(range(round(SECONDS * FPS)), encoder=encoder)
    encoder.stdin.close()
    if encoder.wait() != 0:
        sys.exit("ffmpeg failed")
    print(f"video: {video_path}")


def write_assets():
    """Meshes, the screens as strips of frames, and setup.json with the whole story, for video.html."""
    printed, stand_ins = case.build_parts()
    for name, part in {**printed, **stand_ins}.items():
        case.write_mesh_json(part, os.path.join(OUTPUT, f"{name}.json"))
    from PIL import Image
    from scene_runner import render_frames
    from sliding_text import slide
    screens = {}
    for key, path in SCENES.items():
        frame_ms, frames, _ = render_frames(os.path.join(REPOSITORY, path), 8000, 60)
        screens[key] = save_strip(key, frame_ms, frames, Image)
    frame_ms, render_frame = slide(ANSWER)
    screens["answer"] = save_strip("answer", frame_ms, [render_frame(tick) for tick in range(8000 // frame_ms)], Image)
    setup = {
        "fps": FPS, "width": WIDTH, "height": HEIGHT, "seconds": SECONDS, "depth": case.DEPTH,
        "panelFront": case.DEPTH - case.RECESS_DEPTH, "revealSeconds": REVEAL_SECONDS, "screens": screens,
        "screenChanges": [{"t": t, "key": key} for t, key in SCREEN_CHANGES],
        "voice": [{"start": start, "end": end, "state": state} for start, end, state in VOICE],
        "captions": CAPTIONS, "explode": [{"start": start, "end": end, "from": a, "to": b} for start, end, a, b in EXPLODE],
        "labels": LABELS, "camera": CAMERA,
        "parts": [{"name": name, "file": f"{name}.json", "color": color, "opacity": opacity, "roughness": roughness, "explode": explode}
                  for name, (color, opacity, roughness, explode) in PARTS.items()],
    }
    with open(os.path.join(OUTPUT, "setup.json"), "w") as file:
        json.dump(setup, file)
    with open(os.path.join(OUTPUT, "video.html"), "w") as file:
        file.write(VIDEO_PAGE)


def save_strip(key, frame_ms, frames, Image):
    strip = Image.new("RGB", (64 * len(frames), 32))
    for index, frame in enumerate(frames):
        strip.paste(frame.convert("RGB"), (64 * index, 0))
    strip.save(os.path.join(OUTPUT, f"screen-{key}.png"))
    return {"file": f"screen-{key}.png", "frameMs": frame_ms, "count": len(frames)}


def render(frame_numbers, encoder=None, still_folder=None):
    """Renders frames in headless Chrome; sends them to ffmpeg, or saves them as PNG files."""
    from playwright.sync_api import sync_playwright

    def serve(route):
        name = urllib.parse.urlsplit(route.request.url).path.lstrip("/")
        path = os.path.join(OUTPUT, name)
        if "/" in name or not os.path.isfile(path):
            route.fulfill(status=404)
            return
        route.fulfill(path=path, content_type=mimetypes.guess_type(path)[0] or "application/octet-stream")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True, args=["--use-angle=metal", "--ignore-gpu-blocklist"])
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
        page.on("console", lambda message: print("page:", message.text))
        page.on("pageerror", lambda error: print("page error:", error))
        page.route("http://patrick.video/**", serve)
        page.goto("http://patrick.video/video.html")
        page.wait_for_function("window.ready === true", timeout=180000)
        frame_numbers = list(frame_numbers)
        for count, frame_number in enumerate(frame_numbers, 1):
            image = base64.b64decode(page.evaluate("number => window.renderFrame(number)", frame_number))
            if encoder:
                encoder.stdin.write(image)
            if still_folder:
                with open(os.path.join(still_folder, f"still-{frame_number:04d}.png"), "wb") as file:
                    file.write(image)
            if count % 150 == 0:
                print(f"{count}/{len(frame_numbers)} frames", flush=True)
        browser.close()


def write_music(path):
    """A soft pad in F, a gentle beat once the first drawing appears, and sounds for the voice light and the reveals."""
    total = int(SECONDS * SAMPLE_RATE)
    time = np.arange(total) / SAMPLE_RATE
    left, right = np.zeros(total), np.zeros(total)
    chords = [[53, 57, 60, 64], [45, 57, 60, 64, 67], [50, 53, 57, 60, 64], [46, 53, 57, 62]]  # Fmaj7 Am7 Dm9 Bbmaj7
    bar = 60 / 84 * 4
    chord_seconds = 2 * bar
    start = 0.0
    index = 0
    while start < SECONDS:
        notes = chords[index % 4] if start + chord_seconds < SECONDS - 3 else [41, 53, 57, 60, 64, 67]  # ends on Fmaj9
        length = min(chord_seconds + 1.5, SECONDS - start)
        for note in notes:
            add_pad_note(left, right, note, start, length, 0.045 if note >= 50 else 0.06)
        start += chord_seconds
        index += 1
    beat = 60 / 84
    beat_time = 7.0
    while beat_time < SECONDS - 3.5:
        add_sound(left, right, beat_time, kick(), 0.32)
        add_sound(left, right, beat_time + beat / 2, hat(), 0.05, pan=0.3)
        beat_time += beat
    for start, _, state in VOICE:
        if state == "listening":
            add_sound(left, right, start, blip(76) , 0.12, pan=0.2)
            add_sound(left, right, start + 0.11, blip(83), 0.12, pan=0.2)
    for change_time, key in SCREEN_CHANGES:
        loud = 0.07 if change_time < 30 else 0.04
        for step, note in enumerate([77, 81, 84, 86, 89, 93]):
            add_sound(left, right, change_time + step * REVEAL_SECONDS / 7, pluck(note), loud, pan=(step - 2.5) / 6)
    mix = np.stack([left, right], axis=1)
    mix = mix + 0.22 * reverb(mix)
    fade = np.clip(time / 1.0, 0, 1) * np.clip((SECONDS - time) / 2.0, 0, 1)
    mix *= fade[:, None]
    mix *= 0.8 / np.max(np.abs(mix))
    with wave.open(path, "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(SAMPLE_RATE)
        file.writeframes((mix * 32767).astype("<i2").tobytes())


def frequency(note):
    return 440 * 2 ** ((note - 69) / 12)


def add_pad_note(left, right, note, start, length, loudness):
    first = int(start * SAMPLE_RATE)
    count = min(int(length * SAMPLE_RATE), len(left) - first)
    time = np.arange(count) / SAMPLE_RATE
    envelope = np.clip(time / 1.4, 0, 1) * np.clip((length - time) / 1.6, 0, 1)
    for buffer, detune in ((left, 0.9985), (right, 1.0015)):
        pitch = frequency(note) * detune
        tone = np.sin(2 * np.pi * pitch * time) + 0.25 * np.sin(4 * np.pi * pitch * time) + 0.08 * np.sin(6 * np.pi * pitch * time)
        buffer[first:first + count] += loudness * envelope * tone * (1 + 0.08 * np.sin(2 * np.pi * 0.3 * time))


def add_sound(left, right, start, sound, loudness, pan=0.0):
    first = int(start * SAMPLE_RATE)
    count = min(len(sound), len(left) - first)
    if count <= 0:
        return
    left[first:first + count] += loudness * (1 - pan) * sound[:count]
    right[first:first + count] += loudness * (1 + pan) * sound[:count]


def kick():
    time = np.arange(int(0.35 * SAMPLE_RATE)) / SAMPLE_RATE
    pitch = 45 + 70 * np.exp(-time * 30)
    return np.sin(2 * np.pi * np.cumsum(pitch) / SAMPLE_RATE) * np.exp(-time * 9)


def hat():
    time = np.arange(int(0.06 * SAMPLE_RATE)) / SAMPLE_RATE
    noise = np.random.default_rng(7).standard_normal(len(time))
    return np.diff(noise, prepend=0) * np.exp(-time * 70) * 0.5


def blip(note):
    time = np.arange(int(0.12 * SAMPLE_RATE)) / SAMPLE_RATE
    return np.sin(2 * np.pi * frequency(note) * time) * np.clip(time / 0.005, 0, 1) * np.exp(-time * 30)


def pluck(note):
    time = np.arange(int(0.5 * SAMPLE_RATE)) / SAMPLE_RATE
    pitch = frequency(note)
    tone = np.sin(2 * np.pi * pitch * time) + 0.2 * np.sin(6 * np.pi * pitch * time) + 0.08 * np.sin(10 * np.pi * pitch * time)
    return tone * np.clip(time / 0.003, 0, 1) * np.exp(-time * 9)


def reverb(mix):
    """Convolution with 2 seconds of fading noise, a different tail per side."""
    length = int(2.0 * SAMPLE_RATE)
    time = np.arange(length) / SAMPLE_RATE
    generator = np.random.default_rng(3)
    wet = np.zeros_like(mix)
    size = 1 << int(np.ceil(np.log2(len(mix) + length)))
    for channel in range(2):
        tail = generator.standard_normal(length) * np.exp(-time * 3.2)
        tail /= np.sqrt(np.sum(tail ** 2))
        wet[:, channel] = np.fft.irfft(np.fft.rfft(mix[:, channel], size) * np.fft.rfft(tail, size), size)[:len(mix)]
    return wet


VIDEO_PAGE = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Patrick video</title>
<link href="https://fonts.googleapis.com/css2?family=Silkscreen&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>html, body { margin: 0; background: #000; } canvas { display: block; }</style>
<script type="importmap">{"imports": {"three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js",
"three/addons/": "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"}}</script></head><body>
<script type="module">
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { toCreasedNormals } from "three/addons/utils/BufferGeometryUtils.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

const SETUP = await (await fetch("setup.json")).json();
const { width: W, height: H } = SETUP;
const clamp = (value, low = 0, high = 1) => Math.min(high, Math.max(low, value));
const smooth = value => { const s = clamp(value); return s * s * (3 - 2 * s); };
const fadeWindow = (t, start, end, fade = 0.4) => clamp((t - start) / fade) * clamp((end - t) / fade);

// 3D scene
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.setSize(W, H);
renderer.toneMapping = THREE.NeutralToneMapping;
const scene = new THREE.Scene();
const backdrop = document.createElement("canvas");
backdrop.width = 960; backdrop.height = 540;
{
  const context = backdrop.getContext("2d");
  const gradient = context.createRadialGradient(480, 230, 30, 480, 270, 620);
  gradient.addColorStop(0, "#2b2f36");
  gradient.addColorStop(0.55, "#121419");
  gradient.addColorStop(1, "#050608");
  context.fillStyle = gradient;
  context.fillRect(0, 0, 960, 540);
}
scene.background = new THREE.CanvasTexture(backdrop);
scene.background.colorSpace = THREE.SRGBColorSpace;
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.55;
const key = new THREE.DirectionalLight("#fff4e8", 2.1);
key.position.set(-250, 320, 420);
const rim = new THREE.DirectionalLight("#cdd8f5", 1.3);
rim.position.set(320, 160, -420);
const fill = new THREE.DirectionalLight("#ffffff", 0.35);
fill.position.set(300, -120, 300);
scene.add(key, rim, fill);
const camera = new THREE.PerspectiveCamera(30, W / H, 1, 5000);

const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(W, H, { type: THREE.HalfFloatType, samples: 4 }));
composer.addPass(new RenderPass(scene, camera));
composer.addPass(new UnrealBloomPass(new THREE.Vector2(W, H), 0.45, 0.5, 1.0));
composer.addPass(new OutputPass());

const model = new THREE.Group();
model.position.z = -SETUP.depth / 2;
scene.add(model);
const meshes = {};
for (const part of SETUP.parts) {
  const data = await (await fetch(part.file)).json();
  const indexed = new THREE.BufferGeometry();
  indexed.setAttribute("position", new THREE.Float32BufferAttribute(data.positions, 3));
  indexed.setIndex(data.indices);
  const material = part.name === "acrylic"
    ? new THREE.MeshPhysicalMaterial({ color: part.color, roughness: part.roughness, metalness: 0, specularIntensity: 0.3,
        transparent: true, opacity: part.opacity, depthWrite: false })
    : new THREE.MeshStandardMaterial({ color: part.color, roughness: part.roughness, metalness: 0.05 });
  const mesh = new THREE.Mesh(toCreasedNormals(indexed, Math.PI / 6), material);
  mesh.userData = part;
  model.add(mesh);
  meshes[part.name] = mesh;
}

// The LED screen: a 64x32 canvas drawn every frame, glowing through the mask and the acrylic.
const screenCanvas = document.createElement("canvas");
screenCanvas.width = 64; screenCanvas.height = 32;
const screenContext = screenCanvas.getContext("2d", { willReadFrequently: true });
const screenImage = screenContext.createImageData(64, 32);
const screenTexture = new THREE.CanvasTexture(screenCanvas);
screenTexture.magFilter = THREE.NearestFilter;
screenTexture.minFilter = THREE.LinearFilter;
screenTexture.colorSpace = THREE.SRGBColorSpace;
const leds = new THREE.Mesh(new THREE.PlaneGeometry(192, 96),
  new THREE.MeshBasicMaterial({ map: screenTexture, color: new THREE.Color(2.0, 2.0, 2.0), toneMapped: false }));
leds.position.z = SETUP.panelFront - 0.03;
meshes.panel.add(leds);

// A soft shadow under the case
const shadowCanvas = document.createElement("canvas");
shadowCanvas.width = 256; shadowCanvas.height = 256;
{
  const context = shadowCanvas.getContext("2d");
  const gradient = context.createRadialGradient(128, 128, 0, 128, 128, 128);
  gradient.addColorStop(0, "rgba(0,0,0,0.75)");
  gradient.addColorStop(1, "rgba(0,0,0,0)");
  context.fillStyle = gradient;
  context.fillRect(0, 0, 256, 256);
}
const shadow = new THREE.Mesh(new THREE.PlaneGeometry(330, 150),
  new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(shadowCanvas), transparent: true, depthWrite: false }));
shadow.rotation.x = -Math.PI / 2;
shadow.position.y = -84;
scene.add(shadow);

const strips = {};
for (const [name, screen] of Object.entries(SETUP.screens)) {
  const image = new Image();
  image.src = screen.file;
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = image.width; canvas.height = 32;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  context.drawImage(image, 0, 0);
  strips[name] = { ...screen, pixels: context.getImageData(0, 0, image.width, 32).data, width: image.width };
}
let seed = 12345;
const random = () => { seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296; };
const thresholds = Array.from({ length: 2048 }, random);
const VOICE_COLORS = { listening: [[74, 222, 128], 0.8], thinking: [[251, 191, 36], 1.6] };

function screenPixel(change, t, x, y) {
  if (!change || !change.key) return [0, 0, 0];
  const strip = strips[change.key];
  const frame = Math.floor((t - change.t) * 1000 / strip.frameMs) % strip.count;
  const offset = (y * strip.width + frame * 64 + x) * 4;
  return [strip.pixels[offset], strip.pixels[offset + 1], strip.pixels[offset + 2]];
}

function voiceState(t) {
  return SETUP.voice.find(window => t >= window.start && t < window.end)?.state;
}

function drawScreen(t) {
  const changes = SETUP.screenChanges;
  let current = -1;
  changes.forEach((change, index) => { if (change.t <= t) current = index; });
  const now = changes[current], before = changes[current - 1];
  const progress = now ? (t - now.t) / SETUP.revealSeconds : 0;
  const state = voiceState(t);
  for (let y = 0; y < 32; y++) {
    for (let x = 0; x < 64; x++) {
      const index = y * 64 + x;
      const threshold = thresholds[index];
      let color = progress >= threshold ? screenPixel(now, t, x, y) : screenPixel(before, t, x, y);
      const sparkle = progress >= threshold ? 1 - (progress - threshold) / 0.15 : 0;
      if (sparkle > 0) color = color.map(channel => channel + (255 - channel) * 0.7 * sparkle);
      if (state && x >= 61 && y < 3) {
        const [voiceColor, period] = VOICE_COLORS[state];
        const level = 1 - 0.65 * (1 - Math.cos(2 * Math.PI * t / period)) / 2;
        color = voiceColor.map(channel => channel * level);
      }
      screenImage.data.set([color[0], color[1], color[2], 255], index * 4);
    }
  }
  screenContext.putImageData(screenImage, 0, 0);
  screenTexture.needsUpdate = true;
}

// Camera: a smooth curve through the keyframes; "stop" keyframes are reached at rest.
function track(t, field) {
  const keys = SETUP.camera;
  if (t <= keys[0].t) return keys[0][field];
  if (t >= keys.at(-1).t) return keys.at(-1)[field];
  const i = keys.findIndex(k => k.t > t) - 1;
  const a = keys[i], b = keys[i + 1];
  const tangent = j => {
    const k = keys[j];
    if (k.stop || j === 0 || j === keys.length - 1) return k[field].map(() => 0);
    return k[field].map((_, c) => (keys[j + 1][field][c] - keys[j - 1][field][c]) / (keys[j + 1].t - keys[j - 1].t));
  };
  const h = b.t - a.t, s = (t - a.t) / h;
  const h00 = 2 * (s ** 3) - 3 * (s ** 2) + 1, h10 = (s ** 3) - 2 * (s ** 2) + s;
  const h01 = -2 * (s ** 3) + 3 * (s ** 2), h11 = (s ** 3) - (s ** 2);
  const ma = tangent(i), mb = tangent(i + 1);
  return a[field].map((_, c) => h00 * a[field][c] + h10 * h * ma[c] + h01 * b[field][c] + h11 * h * mb[c]);
}

function explodeAmount(t) {
  let amount = 0;
  for (const step of SETUP.explode) {
    if (t >= step.start) amount = step.from + (step.to - step.from) * smooth((t - step.start) / (step.end - step.start));
  }
  return amount;
}

// 2D overlay: the rendered frame, then captions and labels on top
const output = document.createElement("canvas");
output.width = W; output.height = H;
document.body.append(output);
const context = output.getContext("2d");

function text(string, x, y, font, color, align = "center") {
  context.font = font;
  context.textAlign = align;
  context.textBaseline = "middle";
  context.fillStyle = color;
  context.fillText(string, x, y);
}

function drawCaption(caption, t) {
  const alpha = fadeWindow(t, caption.start, caption.end, caption.kind === "end" ? 0.9 : 0.4);
  if (alpha <= 0) return;
  context.save();
  context.globalAlpha = alpha;
  context.shadowColor = "rgba(0,0,0,0.65)";
  context.shadowBlur = 18;
  const rise = (1 - smooth((t - caption.start) / 0.6)) * 14;
  if (caption.kind === "title") {
    context.shadowColor = "rgba(74,222,128,0.35)";
    context.shadowBlur = 40;
    text(caption.text, W / 2, 140 + rise, "400 128px Silkscreen", "#ffffff");
    context.shadowColor = "rgba(0,0,0,0.6)";
    context.shadowBlur = 16;
    text(caption.subtitle, W / 2, 232 + rise, "400 38px Inter", "rgba(255,255,255,0.8)");
  } else if (caption.kind === "voice") {
    const full = `“${caption.text}”`;
    context.font = "600 46px Inter";
    const fullWidth = context.measureText(full).width;
    const shown = full.slice(0, Math.ceil(full.length * clamp((t - caption.start) / 1.4)));
    const left = W / 2 - fullWidth / 2;
    text(shown, left, H - 120 + rise, "600 46px Inter", "#ffffff", "left");
    const state = voiceState(t);
    if (state) {
      const [color, period] = VOICE_COLORS[state];
      const level = 1 - 0.65 * (1 - Math.cos(2 * Math.PI * t / period)) / 2;
      context.shadowColor = `rgb(${color})`;
      context.shadowBlur = 20;
      context.fillStyle = `rgba(${color},${0.35 + 0.65 * level})`;
      context.fillRect(left - 46, H - 120 - 9 + rise, 18, 18);
    }
  } else if (caption.kind === "line") {
    text(caption.text, W / 2, H - 120 + rise, "500 44px Inter", "rgba(255,255,255,0.88)");
  } else if (caption.kind === "end") {
    context.shadowColor = "rgba(74,222,128,0.35)";
    context.shadowBlur = 40;
    text(caption.text, W / 2, 740 + rise, "400 112px Silkscreen", "#ffffff");
    context.shadowColor = "rgba(0,0,0,0.6)";
    context.shadowBlur = 14;
    text(caption.subtitle, W / 2, 834 + rise, "400 40px Inter", "rgba(255,255,255,0.85)");
  }
  context.restore();
}

function drawLabel(label, t, explode) {
  const alpha = fadeWindow(t, label.start, label.end, 0.35);
  if (alpha <= 0) return;
  const part = meshes[label.part];
  const point = new THREE.Vector3(...label.anchor);
  point.z += part.userData.explode * explode - SETUP.depth / 2;
  point.project(camera);
  const x = (point.x + 1) / 2 * W, y = (1 - point.y) / 2 * H;
  const grow = smooth((t - label.start) / 0.45);
  const endX = x + label.offset[0] * grow, endY = y + label.offset[1] * grow;
  context.save();
  context.globalAlpha = alpha;
  context.shadowColor = "rgba(0,0,0,0.7)";
  context.shadowBlur = 10;
  context.strokeStyle = "rgba(255,255,255,0.75)";
  context.lineWidth = 2;
  context.beginPath();
  context.moveTo(x, y);
  context.lineTo(endX, endY);
  context.stroke();
  context.fillStyle = "#4ade80";
  context.beginPath();
  context.arc(x, y, 6, 0, Math.PI * 2);
  context.fill();
  const below = label.offset[1] > 0;
  const align = label.offset[0] === 0 ? "center" : label.offset[0] < 0 ? "right" : "left";
  const textX = endX + (align === "right" ? -10 : align === "left" ? 10 : 0);
  const textY = label.offset[0] === 0 ? endY + (below ? 26 : -26) : endY;
  context.globalAlpha = alpha * clamp((t - label.start - 0.25) / 0.3);
  text(label.text, textX, textY, "500 32px Inter", "#ffffff", align);
  context.restore();
}

window.renderFrame = number => {
  const t = number / SETUP.fps;
  camera.position.set(...track(t, "position"));
  camera.lookAt(new THREE.Vector3(...track(t, "target")));
  const explode = explodeAmount(t);
  for (const mesh of Object.values(meshes)) mesh.position.z = mesh.userData.explode * explode;
  shadow.scale.set(1, 1 + explode * 1.6, 1);
  drawScreen(t);
  composer.render();
  context.globalAlpha = 1;
  context.drawImage(renderer.domElement, 0, 0);
  for (const label of SETUP.labels) drawLabel(label, t, explode);
  for (const caption of SETUP.captions) drawCaption(caption, t);
  const black = 1 - clamp(t / 1.2) + clamp((t - (SETUP.seconds - 0.6)) / 0.6);
  if (black > 0) {
    context.fillStyle = `rgba(0,0,0,${clamp(black)})`;
    context.fillRect(0, 0, W, H);
  }
  return output.toDataURL("image/png").split(",")[1];
};

await document.fonts.load("400 128px Silkscreen");
await document.fonts.load("600 46px Inter");
await document.fonts.load("500 44px Inter");
await document.fonts.load("400 38px Inter");
window.ready = true;
</script></body></html>
"""


if __name__ == "__main__":
    main()
