"""Patrick's case, in the style of a Tidbyt Gen 2: a rounded terracotta body with a black glass front.

Three printed parts, held together by four M3 screws into heat-set inserts:
  front_frame.stl  the rim; holds the smoked acrylic, the pixel mask and the panel
  pixel_mask.stl   black plate with one square cell per LED, so each pixel shows as a crisp square
  back_cover.stl   the rounded back: Pi standoffs, USB-C hole, mic holes, two keyholes for the wall
Plus 3 mm smoked acrylic, laser-cut to the recess outline, flush with the front. It is optional:
without it the mask sits 3 mm deep. Ribs in the recess grip the mask and the acrylic, so nothing is glued.

Run: uv run --python 3.13 --with manifold3d --with numpy --with pillow case/case.py
It writes the STL files into case/build/, and build/preview/: a 3D view to turn around, served as a page.

Units are mm. x = width, y = height, z = depth: the back is at z = 0, the front at z = DEPTH.
Panel, Pi, mic and USB-C sizes come from spec sheets: measure the real parts before printing.
"""
import base64
import json
import os
import sys

import numpy as np
from manifold3d import CrossSection, Manifold

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build")

# Adafruit 64x32, 3 mm pitch: 192 x 96 measured; 15 deep with the frame on its back, from its spec.
PANEL_WIDTH, PANEL_HEIGHT, PANEL_DEPTH = 192.0, 96.0, 15.0
PIXEL_PITCH, MASK_WALL, MASK_THICKNESS = 3.0, 0.8, 2.5
ACRYLIC_THICKNESS = 3.0
FIT = 0.25  # gap on each side of a part that drops into a pocket
# The grip ribs are 0.2 mm too tight on purpose: shave them if the mask won't go in. They fade out
# over the top millimetre, so the mask and acrylic start in easily.
GRIP_RIB_RADIUS, GRIP_RIB_SQUEEZE, GRIP_RIB_LEAD_IN = 0.8, 0.2, 1.0

WIDTH, HEIGHT, DEPTH = 212.0, 116.0, 53.0  # deep enough that the Pi's ribbon plug clears the panel by 1.2 mm
CORNER_RADIUS = 14.0  # seen from the front
FRONT_EDGE_RADIUS = 1.5
BACK_EDGE_RADIUS = 12.0  # the rounded "pebble" back
RIM = 3.0  # case color seen around the black front
CASE_COLOR = "#c4623f"  # terracotta, in the preview
WALL = 2.4

RECESS_DEPTH = ACRYLIC_THICKNESS + MASK_THICKNESS
SPLIT = DEPTH - RECESS_DEPTH - PANEL_DEPTH  # where the front frame meets the back cover: the panel's back
SCREW_Y = (PANEL_HEIGHT + 2 * FIT + HEIGHT) / 4  # middle of the wall above and below the panel
SCREW_POSITIONS = [(x, y) for x in (-70.0, 70.0) for y in (-SCREW_Y, SCREW_Y)]
PRESS_POST_POSITIONS = [(x, y) for x in (-88.0, 88.0) for y in (-40.0, 40.0)]  # hold the panel against the mask
PI_CENTER, PI_HOLE_SPACING, PI_STANDOFF = (-40.0, -15.0), (58.0, 23.0), 3.0
USB_C_CENTER = (80.0, -35.0)
KEYHOLE_POSITIONS = [(-60.0, 25.0), (60.0, 25.0)]
# The mic sits behind holes in the top edge, clear of the screw post at x = -70.
MIC_CENTER_X = -34.0
MIC_HOLES = [(MIC_CENTER_X - 6 + 4 * column, SPLIT - 6 - 4 * row) for column in range(4) for row in range(2)]  # (x, z), top edge


def main():
    os.makedirs(BUILD, exist_ok=True)
    printed, stand_ins = build_parts()
    for name, part in printed.items():
        write_stl(part, os.path.join(BUILD, f"{name}.stl"))
        print(f"{name}.stl: {part.volume() / 1000:.0f} cm³")
    write_preview(printed, stand_ins)
    print(f"preview: {os.path.join(BUILD, 'preview', 'index.html')}")


def build_parts():
    """(printed parts, stand-ins for the parts you buy), by name."""
    printed = {"front_frame": front_frame(), "pixel_mask": pixel_mask(), "back_cover": back_cover()}
    stand_ins = {"acrylic": acrylic(), "panel": box(PANEL_WIDTH, PANEL_HEIGHT, SPLIT, SPLIT + PANEL_DEPTH - 0.05),
                 "pi": pi_and_bonnet(), "mic": box(14, 6, SPLIT - 12, SPLIT - 2, center=(MIC_CENTER_X, HEIGHT / 2 - WALL - 5))}
    return printed, stand_ins


def body(width, height, corner_radius, front_radius, back_radius, front_z, back_z):
    """A rounded block: corner_radius seen from the front, edges rounded by front_radius and back_radius."""
    tori = []
    for z, radius in ((front_z - front_radius, front_radius), (back_z + back_radius, back_radius)):
        torus = CrossSection.circle(radius, 32).translate((corner_radius - radius, 0)).revolve(48)
        for x in (-1, 1):
            for y in (-1, 1):
                tori.append(torus.translate((x * (width / 2 - corner_radius), y * (height / 2 - corner_radius), z)))
    return Manifold.batch_hull(tori)


def outside():
    return body(WIDTH, HEIGHT, CORNER_RADIUS, FRONT_EDGE_RADIUS, BACK_EDGE_RADIUS, DEPTH, 0)


def front_frame():
    recess = rounded_rectangle(WIDTH - 2 * RIM, HEIGHT - 2 * RIM, CORNER_RADIUS - RIM).extrude(RECESS_DEPTH + 1).translate((0, 0, DEPTH - RECESS_DEPTH))
    panel_pocket = box(PANEL_WIDTH + 2 * FIT, PANEL_HEIGHT + 2 * FIT, SPLIT - 1, DEPTH - RECESS_DEPTH + 0.01)
    inserts = [cylinder(2.0, SPLIT - 0.01, SPLIT + 6, center=position) for position in SCREW_POSITIONS]  # M3 heat-set inserts
    return (outside() ^ box(WIDTH + 10, HEIGHT + 10, SPLIT, DEPTH + 10)) - recess - panel_pocket - Manifold.compose(inserts) + grip_ribs()


def grip_ribs():
    """Upright ribs on the recess walls, two on each side, that squeeze the mask and the acrylic in place."""
    reach = FIT + GRIP_RIB_SQUEEZE  # how far each rib stands out from the wall
    inset = GRIP_RIB_RADIUS - reach  # how far behind the wall the rib's axis is
    half_width, half_height = WIDTH / 2 - RIM, HEIGHT / 2 - RIM
    axes = [(x, side * (half_height + inset)) for x in (-60.0, 60.0) for side in (-1, 1)] \
        + [(side * (half_width + inset), y) for y in (-25.0, 25.0) for side in (-1, 1)]
    ribs = [cylinder(GRIP_RIB_RADIUS, DEPTH - RECESS_DEPTH, DEPTH - GRIP_RIB_LEAD_IN, center=axis)
            + Manifold.cylinder(GRIP_RIB_LEAD_IN, GRIP_RIB_RADIUS, inset, 32).translate((*axis, DEPTH - GRIP_RIB_LEAD_IN))
            for axis in axes]
    return Manifold.compose(ribs) ^ outside()


def pixel_mask():
    outline = rounded_rectangle(WIDTH - 2 * RIM - 2 * FIT, HEIGHT - 2 * RIM - 2 * FIT, CORNER_RADIUS - RIM - FIT)
    plate = outline.extrude(MASK_THICKNESS).translate((0, 0, DEPTH - RECESS_DEPTH))
    cell = PIXEL_PITCH - MASK_WALL
    cells = [box(cell, cell, DEPTH - RECESS_DEPTH - 1, DEPTH - ACRYLIC_THICKNESS + 1,
                 center=((column - 31.5) * PIXEL_PITCH, (row - 15.5) * PIXEL_PITCH))
             for column in range(64) for row in range(32)]
    return plate - Manifold.compose(cells)


def back_cover():
    hollow = body(WIDTH - 2 * WALL, HEIGHT - 2 * WALL, CORNER_RADIUS - WALL, 1, BACK_EDGE_RADIUS - WALL, DEPTH + 20, WALL)
    shell = (outside() ^ box(WIDTH + 10, HEIGHT + 10, -10, SPLIT)) - hollow
    columns = [cylinder(4.0, 0, SPLIT, center=position) for position in SCREW_POSITIONS]
    press_posts = [cylinder(3.0, 0, SPLIT, center=position) for position in PRESS_POST_POSITIONS]
    standoffs = [cylinder(2.75, 0, WALL + PI_STANDOFF, center=position) for position in pi_hole_positions()]
    solid = (shell + Manifold.compose(columns + press_posts + standoffs)) ^ outside()
    holes = []
    for position in SCREW_POSITIONS:
        holes += [cylinder(1.7, -1, SPLIT + 1, center=position), cylinder(3.25, -1, SPLIT - 8, center=position)]
    holes += [cylinder(1.1, WALL, WALL + PI_STANDOFF + 1, center=position) for position in pi_hole_positions()]  # M2.5, self-tapping
    holes.append(rounded_rectangle(9.6, 3.6, 1.8).extrude(WALL + 2).translate((*USB_C_CENTER, -1)))
    for x, y in KEYHOLE_POSITIONS:
        holes.append(CrossSection.batch_hull([CrossSection.circle(2.0, 24).translate((x, y)), CrossSection.circle(2.0, 24).translate((x, y + 8))])
                     .extrude(WALL + 2).translate((0, 0, -1)))
        holes.append(cylinder(4.0, -1, WALL + 1, center=(x, y)))
    for x, z in MIC_HOLES:
        holes.append(Manifold.cylinder(WALL * 4, 0.8, -1, 16, True).rotate((90, 0, 0)).translate((x, HEIGHT / 2 - WALL / 2, z)))
    return solid - Manifold.compose(holes)


def acrylic():
    outline = rounded_rectangle(WIDTH - 2 * RIM - 2 * FIT, HEIGHT - 2 * RIM - 2 * FIT, CORNER_RADIUS - RIM - FIT)
    return outline.extrude(ACRYLIC_THICKNESS).translate((0, 0, DEPTH - ACRYLIC_THICKNESS))


def pi_and_bonnet():
    """Stand-ins: the Pi Zero, the Bonnet on its header, the barrel jack and the ribbon plug."""
    x, y = PI_CENTER
    pi_bottom = WALL + PI_STANDOFF
    bonnet_bottom = pi_bottom + 1.4 + 8.5
    return Manifold.compose([
        box(65, 30, pi_bottom, pi_bottom + 1.4, center=(x, y)),
        box(65, 30, bonnet_bottom, bonnet_bottom + 1.6, center=(x, y)),
        box(9, 14, bonnet_bottom + 1.6, bonnet_bottom + 12.6, center=(x + 26, y + 4)),
        box(20, 9, bonnet_bottom + 1.6, bonnet_bottom + 16, center=(x - 6, y + 6)),
    ])


def pi_hole_positions():
    x, y = PI_CENTER
    dx, dy = PI_HOLE_SPACING
    return [(x + sx * dx / 2, y + sy * dy / 2) for sx in (-1, 1) for sy in (-1, 1)]


def rounded_rectangle(width, height, radius):
    return CrossSection.batch_hull([CrossSection.circle(radius, 48).translate((x * (width / 2 - radius), y * (height / 2 - radius)))
                                    for x in (-1, 1) for y in (-1, 1)])


def box(width, height, bottom_z, top_z, center=(0.0, 0.0)):
    return Manifold.cube((width, height, top_z - bottom_z)).translate((center[0] - width / 2, center[1] - height / 2, bottom_z))


def cylinder(radius, bottom_z, top_z, center=(0.0, 0.0)):
    return Manifold.cylinder(top_z - bottom_z, radius, -1, 32).translate((center[0], center[1], bottom_z))


def stl_bytes(part):
    mesh = part.to_mesh()
    vertices = np.asarray(mesh.vert_properties, dtype=np.float32)[:, :3]
    corners = vertices[np.asarray(mesh.tri_verts, dtype=np.int64)]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    triangles = np.zeros(len(corners), dtype=[("normal", "<f4", (3,)), ("corners", "<f4", (3, 3)), ("attribute", "<u2")])
    triangles["normal"], triangles["corners"] = normals, corners
    return b"Patrick case".ljust(80, b" ") + np.uint32(len(corners)).tobytes() + triangles.tobytes()


def write_stl(part, path):
    with open(path, "wb") as file:
        file.write(stl_bytes(part))


def write_mesh_json(part, path):
    """The mesh as {"positions": [x, y, z, ...], "indices": [...]}, for pages: they can't load STL."""
    mesh = part.to_mesh()
    with open(path, "w") as file:
        json.dump({"positions": np.round(np.asarray(mesh.vert_properties)[:, :3], 3).ravel().tolist(),
                   "indices": np.asarray(mesh.tri_verts).ravel().tolist()}, file, separators=(",", ":"))


def screen_image_data_url():
    """The dragon favorite, for the panel in the preview."""
    sys.path.insert(0, os.path.dirname(HERE))
    from scene_runner import render_frames
    import io
    _, frames, _ = render_frames(os.path.join(os.path.dirname(HERE), "favorites", "dragon.py"), 1000, 30)
    image = io.BytesIO()
    frames[0].save(image, "PNG")
    return "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()


def write_preview(printed, stand_ins):
    """build/preview/: a page to turn the case around in, with every part as a JSON mesh beside it."""
    folder = os.path.join(BUILD, "preview")
    os.makedirs(folder, exist_ok=True)
    looks = {  # label, color, opacity, roughness, how far it moves when taken apart
        "back_cover": ("Back cover", CASE_COLOR, 1, 0.75, -70), "pi": ("Pi + Bonnet", "#2f7d4a", 1, 0.6, -70),
        "mic": ("USB mic", "#202226", 1, 0.6, -70), "panel": ("LED panel", "#16171a", 1, 0.8, 0),
        "front_frame": ("Front frame", CASE_COLOR, 1, 0.75, 40), "pixel_mask": ("Pixel mask", "#0d0d0f", 1, 0.9, 80),
        "acrylic": ("Smoked acrylic", "#050506", 0.35, 0.05, 120),
    }
    parts = []
    for name, part in {**printed, **stand_ins}.items():
        write_mesh_json(part, os.path.join(folder, f"{name}.json"))
        label, color, opacity, roughness, explode = looks[name]
        parts.append({"name": name, "file": f"{name}.json", "label": label + (" (printed)" if name in printed else ""),
                      "color": color, "opacity": opacity, "roughness": roughness, "explode": explode})
    page = PREVIEW_PAGE.replace("__PARTS__", json.dumps(parts)).replace("__SCREEN__", screen_image_data_url()) \
        .replace("__DEPTH__", str(DEPTH)).replace("__PANEL_FRONT__", str(DEPTH - RECESS_DEPTH)) \
        .replace("__SIZE__", f"{WIDTH:.0f} × {HEIGHT:.0f} × {DEPTH:.0f} mm")
    with open(os.path.join(folder, "index.html"), "w") as file:
        file.write(page)


PREVIEW_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Patrick case</title>
<link href="https://fonts.googleapis.com/css2?family=Silkscreen&family=Inter:wght@400;600&display=swap" rel="stylesheet">
<style>
/* VOICE: a maker's bench, calm and exact
   IDEA: an exploded assembly drawing you can turn in your hands
   PICTURE: the case itself, filling the page, the dragon glowing through the smoked front
   COLOUR and TYPE: warm bench grey, terracotta, LED green accent; Silkscreen pixel title, Inter text
   LAYOUT: modest title row, the model at full width, one wrapping row of controls under it */
:root{color-scheme:light dark;--bg:light-dark(#e8e5e0,#141518);--ink:light-dark(#1b1c1f,#ecebe8);
  --muted:light-dark(#5d5f64,#a3a5aa);--chip:light-dark(#fff,#24262b);--accent:#22a559}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 Inter,system-ui,sans-serif;overflow-x:clip;
  display:flex;flex-direction:column;height:100vh;height:100dvh}
header{padding:18px max(4vw,16px) 0;display:flex;flex-wrap:wrap;gap:4px 16px;align-items:baseline}
h1{font:400 32px/1.05 Silkscreen,monospace;margin:0}
header p{margin:0;color:var(--muted)}
.fig{position:relative;flex:1;min-height:320px}
.fig canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none}
#status{position:absolute;inset:0;display:grid;place-items:center;color:var(--muted)}
.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:0 max(4vw,16px) 18px}
.range{display:flex;gap:10px;align-items:center;min-height:44px;margin-right:8px;white-space:nowrap}
input[type=range]{width:160px;accent-color:var(--accent)}
button{font:inherit;font-size:14px;min-height:44px;padding:0 14px;border-radius:22px;cursor:pointer;
  border:1px solid color-mix(in srgb,var(--ink) 18%,transparent);background:var(--chip);color:var(--ink)}
button[aria-pressed=false]{background:transparent;color:var(--muted);text-decoration:line-through}
button:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.swatch{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:8px;
  border:1px solid color-mix(in srgb,var(--ink) 30%,transparent)}
</style></head><body>
<header><h1>Patrick case</h1><p>__SIZE__ · drag to turn, scroll or pinch to zoom</p></header>
<div class="fig" id="fig"><div id="status">Loading the model…</div></div>
<div class="controls" id="controls"><label class="range">Take apart
<input id="explode" type="range" min="0" max="1" step="0.01" value="0"></label></div>
<script type="importmap">{"imports": {"three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js",
"three/addons/": "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"}}</script>
<script type="module">
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { toCreasedNormals } from "three/addons/utils/BufferGeometryUtils.js";
{
  const PARTS = __PARTS__;
  const fig = document.getElementById("fig"), status = document.getElementById("status");
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  fig.prepend(renderer.domElement);
  const scene = new THREE.Scene();
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
  const sun = new THREE.DirectionalLight("#ffffff", 1.4);
  sun.position.set(-150, 250, 300);
  scene.add(sun);
  const camera = new THREE.PerspectiveCamera(30, 1, 1, 5000);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  const model = new THREE.Group();
  model.position.z = -__DEPTH__ / 2;
  scene.add(model);

  const fit = () => {
    const width = fig.clientWidth, height = fig.clientHeight;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  };
  const resizeObserver = new ResizeObserver(fit);
  resizeObserver.observe(fig);
  fit();
  const distance = Math.max(0.8, 1.4 / camera.aspect);
  camera.position.set(-230 * distance, 110 * distance, 420 * distance);

  const meshes = [];
  let loaded = 0;
  Promise.all(PARTS.map(async part => {
    const response = await fetch(part.file);
    if (!response.ok) throw new Error(`${part.file}: ${response.status}`);
    const data = await response.json();
    const indexed = new THREE.BufferGeometry();
    indexed.setAttribute("position", new THREE.Float32BufferAttribute(data.positions, 3));
    indexed.setIndex(data.indices);
    const geometry = toCreasedNormals(indexed, Math.PI / 6);
    status.textContent = `Loading the model… ${++loaded} of ${PARTS.length} parts`;
    const material = new THREE.MeshStandardMaterial({ color: part.color, roughness: part.roughness, metalness: 0,
      transparent: part.opacity < 1, opacity: part.opacity, depthWrite: part.opacity === 1 });
    const mesh = new THREE.Mesh(geometry, material);
    mesh.userData = part;
    if (part.name === "panel") {
      const texture = new THREE.TextureLoader().load("__SCREEN__");
      texture.magFilter = THREE.NearestFilter;
      texture.colorSpace = THREE.SRGBColorSpace;
      const leds = new THREE.Mesh(new THREE.PlaneGeometry(192, 96), new THREE.MeshBasicMaterial({ map: texture, toneMapped: false }));
      leds.position.z = __PANEL_FRONT__ - 0.03;
      mesh.add(leds);
    }
    return mesh;
  })).then(loadedMeshes => {
    status.remove();
    const controlsRow = document.getElementById("controls");
    for (const mesh of loadedMeshes) {
      model.add(mesh);
      meshes.push(mesh);
      const button = document.createElement("button");
      button.setAttribute("aria-pressed", "true");
      const swatch = document.createElement("span");
      swatch.className = "swatch";
      swatch.style.background = mesh.userData.color;
      button.append(swatch, document.createTextNode(mesh.userData.label));
      button.addEventListener("click", () => {
        mesh.visible = !mesh.visible;
        button.setAttribute("aria-pressed", String(mesh.visible));
      });
      controlsRow.append(button);
    }
  }).catch(error => { status.textContent = `The model didn't load: ${error.message}`; });

  document.getElementById("explode").addEventListener("input", event => {
    for (const mesh of meshes) mesh.position.z = mesh.userData.explode * event.target.value;
  });
  renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });
}
</script></body></html>
"""


if __name__ == "__main__":
    main()
