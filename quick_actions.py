"""Screen commands run without Claude, by the front desk (voice) and the dashboard (phone): list
favorites, show one, shuffle, save, delete, write words on screen, preview a scene.

Runs as the user `claude`: the voice service and the dashboard call it through sudo
(run_as_claude), with only this script allowed. Prints one JSON line.

Usage: quick_actions.py list | show NAME | shuffle | save [NAME] | text WORDS | delete NAME | preview [NAME]
       quick_actions.py with-list ACTION ...  (the action, then the list it leaves)
"""
import base64
import filecmp
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

HOME = "/home/claude"
SHUFFLE_SCENE = "/opt/pixel-frame/shuffle.py"
COMMAND = ["sudo", "-n", "-u", "claude", "/opt/pixel-frame/.venv/bin/python", "/opt/pixel-frame/quick_actions.py"]
PREVIEW_MS = 3000


def main():
    action, arguments = sys.argv[1], sys.argv[2:]
    if action == "with-list":
        # The dashboard asks for an action and the list it leaves: one start of Python instead of two.
        print(json.dumps({"result": run(arguments[0], arguments[1:]), "screen": run("list", [])}))
    else:
        print(json.dumps(run(action, arguments)))


def run(action, arguments):
    """Runs one action; returns what it answers."""
    if action == "list":
        # versions change with a scene's code: the dashboard renders a preview again only then.
        result = {"favorites": favorite_names(), "on_screen": resolve_scene_on_screen(),
                  "versions": {name: file_version(favorite_path(name)) for name in favorite_names()},
                  "on_screen_version": file_version(f"{HOME}/current_scene.py"),
                  # A phone's drawing shows while it is newer than this.
                  "on_screen_changed_at": os.path.getmtime(f"{HOME}/current_scene.py") if os.path.exists(f"{HOME}/current_scene.py") else None}
    elif action == "show":
        name = slug(arguments[0])
        if name not in favorite_names():
            result = {"error": f"no favorite named {name}"}
        else:
            put_on_screen(favorite_path(name))
            result = {"shown": name}
    elif action == "shuffle":
        put_on_screen(SHUFFLE_SCENE)
        result = {"shuffle": True}
    elif action == "save":
        result = save_scene_on_screen(slug(arguments[0]) if arguments else None)
    elif action == "text":
        result = show_text(" ".join(arguments).strip())
    elif action == "delete":
        result = delete_favorite(slug(arguments[0]))
    elif action == "preview":
        result = render_preview(favorite_path(slug(arguments[0])) if arguments else f"{HOME}/current_scene.py")
    else:
        result = {"error": f"unknown action {action}"}
    return result


def run_as_claude(*arguments, timeout=20):
    """Runs a quick action as Claude's user, for the voice service and the dashboard; returns its JSON."""
    output = subprocess.run(COMMAND + list(arguments), capture_output=True, text=True, timeout=timeout, check=True).stdout
    return json.loads(output)


def favorite_names():
    return sorted(os.path.basename(path)[:-3] for path in glob.glob(f"{HOME}/favorites/*.py"))


def favorite_path(name):
    return f"{HOME}/favorites/{name}.py"


def resolve_scene_on_screen():
    """What is on screen: {"name", "saved"}, "shuffle", or None for an unnamed scene."""
    current = f"{HOME}/current_scene.py"
    if not os.path.exists(current):
        return None
    if filecmp.cmp(current, SHUFFLE_SCENE, shallow=False):
        return "shuffle"
    for name in favorite_names():
        if filecmp.cmp(current, favorite_path(name), shallow=False):
            return {"name": name, "saved": True}
    # Claude writes each drawing to scenes/<short-name>.py before showing it.
    for path in sorted(glob.glob(f"{HOME}/scenes/*.py"), key=os.path.getmtime, reverse=True):
        if filecmp.cmp(current, path, shallow=False):
            return {"name": os.path.basename(path)[:-3], "saved": False}
    return None


def save_scene_on_screen(name):
    on_screen = resolve_scene_on_screen()
    if on_screen == "shuffle":
        return {"error": "shuffle only plays favorites, so what is on screen is already saved"}
    if isinstance(on_screen, dict) and on_screen["saved"] and not name:
        return {"saved": on_screen["name"], "already": True}
    name = name or (on_screen or {}).get("name")
    if not name:
        return {"error": "the scene on screen has no name"}
    # Never overwrite another favorite: dragon, dragon-2, dragon-3...
    unique, number = name, 2
    while os.path.exists(favorite_path(unique)):
        unique, number = f"{name}-{number}", number + 1
    shutil.copyfile(f"{HOME}/current_scene.py", favorite_path(unique))
    return {"saved": unique}


def show_text(text):
    """Writes a scene showing the words into scenes/, so "save this" can name it, and shows it."""
    if not text:
        return {"error": "no words to show"}
    path = f"{HOME}/scenes/text-{slug(text)}.py"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as scene:
        # repr() turns the words into a Python string, whatever they contain.
        scene.write('import sys; sys.path.insert(0, "/opt/pixel-frame")\n'
                    "from sliding_text import show_text\n"
                    "REFRESH_SECONDS = 0\n"
                    f"FRAME_MS, render_frame = show_text({text!r})\n")
    put_on_screen(path)
    return {"shown_text": text}


def delete_favorite(name):
    """Moves the favorite to deleted-favorites/, so it can still be brought back by hand."""
    if name not in favorite_names():
        return {"error": f"no favorite named {name}"}
    os.makedirs(f"{HOME}/deleted-favorites", exist_ok=True)
    os.replace(favorite_path(name), f"{HOME}/deleted-favorites/{name}-{int(time.time())}.py")
    return {"deleted": name}


def render_preview(path):
    """The scene's first 3 seconds as an animated WebP, base64."""
    if not os.path.exists(path):
        return {"error": "no such scene"}
    # Rendering slows the LED panel's repaints: it only gets the time the panel leaves.
    os.nice(19)
    from scene_runner import render_frames
    from screen import encode_webp
    try:
        frame_ms, frames, _ = render_frames(path, PREVIEW_MS, 30)
    except RuntimeError as error:
        return {"error": f"the scene failed: {str(error)[-300:]}"}
    return {"webp": base64.b64encode(encode_webp(frame_ms, frames)).decode()}


def file_version(path):
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()[:12]
    except OSError:
        return None


def put_on_screen(path):
    # Replaced in one step, so the screen never reads a half-written scene.
    temporary = f"{HOME}/current_scene.py.tmp"
    shutil.copyfile(path, temporary)
    os.replace(temporary, f"{HOME}/current_scene.py")


def slug(name):
    """A safe file name: "Blue Dragon!" -> "blue-dragon"."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "scene"


if __name__ == "__main__":
    main()
