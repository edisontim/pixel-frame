"""Draws every subject with every model setting and renders one comparison grid.

Usage: .venv/bin/python scripts/compare_models.py grid.png "a fox in a forest" "a rocket launch" ...
Drawings already in trials/ are reused. A drawing whose code does more than draw
(other imports, file or eval calls) is not run and shows as "not run".
"""
import ast
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import anthropic
from PIL import Image, ImageDraw, ImageFont

from try_model import PROJECT_DIRECTORY, ask_for_scene, load_env_file, trial_path

sys.path.insert(0, PROJECT_DIRECTORY)
from scene_runner import render_frames  # noqa: E402

SETTINGS = [
    ("claude-sonnet-5-5", "low", "Sonnet low"),
    ("claude-sonnet-5-5", "medium", "Sonnet medium"),
    ("claude-opus-5-5", "low", "Opus low"),
    ("claude-opus-5-5", "medium", "Opus medium"),
    ("claude-fable-5-2", "low", "Fable low"),
    ("claude-fable-5-2", "medium", "Fable medium"),
]
COSTS_PATH = "trials/costs.json"
DRAWING_IMPORTS = {"PIL", "math", "random", "time", "colorsys"}
RISKY_NAMES = {"open", "exec", "eval", "compile", "__import__", "getattr", "globals", "input"}


def main():
    output_path, subjects = os.path.abspath(sys.argv[1]), sys.argv[2:]
    os.chdir(PROJECT_DIRECTORY)
    load_env_file(".env")
    client = anthropic.Anthropic()
    costs = json.load(open(COSTS_PATH)) if os.path.exists(COSTS_PATH) else {}

    jobs = [(model, effort, subject) for subject in subjects for model, effort, _ in SETTINGS
            if trial_path(model, effort, subject) not in costs]

    def run(job):
        model, effort, subject = job
        try:
            return ask_for_scene(client, model, subject, effort)
        except Exception as error:
            print(f"{model} {effort} '{subject}' failed: {error}")
            return None

    with ThreadPoolExecutor(9) as pool:
        for result in pool.map(run, jobs):
            if result:
                path, cost = result
                costs[path] = cost
                print(f"{path}: ${cost:.4f}", flush=True)
    with open(COSTS_PATH, "w") as file:
        json.dump(costs, file, indent=1)

    render_grid(output_path, subjects, costs)
    print(f"saved {output_path}, spent ${sum(costs[trial_path(m, e, s)] for s in subjects for m, e, _ in SETTINGS if trial_path(m, e, s) in costs):.2f} on these subjects")


def is_drawing_only(path):
    for node in ast.walk(ast.parse(open(path).read())):
        if isinstance(node, ast.Import) and any(alias.name.split(".")[0] not in DRAWING_IMPORTS for alias in node.names):
            return False
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] not in DRAWING_IMPORTS:
            return False
        if isinstance(node, ast.Name) and node.id in RISKY_NAMES:
            return False
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            return False
    return True


def render_grid(output_path, subjects, costs):
    scale, gap = 3, 10
    cell_w, cell_h = 64 * scale, 32 * scale
    header_h, subject_h, cost_h = 46, 26, 22
    font = ImageFont.load_default(size=16)
    sheet = Image.new("RGB", (len(SETTINGS) * cell_w + (len(SETTINGS) + 1) * gap, header_h + len(subjects) * (subject_h + cell_h + cost_h) + gap), "#1e1e1e")
    draw = ImageDraw.Draw(sheet)

    for column, (model, effort, name) in enumerate(SETTINGS):
        x = gap + column * (cell_w + gap)
        known = [costs[trial_path(model, effort, s)] for s in subjects if trial_path(model, effort, s) in costs]
        draw.text((x, 6), name, fill="#ffffff", font=font)
        if known:
            draw.text((x, 24), f"avg ${sum(known) / len(known):.3f}", fill="#aaaaaa", font=font)

    for row, subject in enumerate(subjects):
        y = header_h + row * (subject_h + cell_h + cost_h)
        draw.text((gap, y + 4), subject[0].upper() + subject[1:], fill="#dddddd", font=font)
        for column, (model, effort, _) in enumerate(SETTINGS):
            x, path = gap + column * (cell_w + gap), trial_path(model, effort, subject)
            if path not in costs or not os.path.exists(path):
                draw.text((x + 4, y + subject_h + 30), "no drawing", fill="#ff6666", font=font)
                continue
            if not is_drawing_only(path):
                draw.text((x + 4, y + subject_h + 30), "not run: does more than draw", fill="#ff6666", font=font)
            else:
                try:
                    _, frames = render_frames(path, 3000, 30)
                    sheet.paste(frames[len(frames) // 3].resize((cell_w, cell_h), Image.NEAREST), (x, y + subject_h))
                except RuntimeError as error:
                    draw.text((x + 4, y + subject_h + 30), "crashed", fill="#ff6666", font=font)
                    print(f"{path} crashed: {str(error).strip().splitlines()[-1]}")
            draw.text((x, y + subject_h + cell_h + 2), f"${costs[path]:.3f}", fill="#888888", font=font)
    sheet.save(output_path)


if __name__ == "__main__":
    main()
