"""Screen commands the front desk runs without Claude: list favorites, show one, shuffle, save,
write words on screen.

Runs as the user `claude`: the voice service calls it through sudo, with only this script allowed.
Prints one JSON line.

Usage: quick_actions.py list | show NAME | shuffle | save [NAME] | text WORDS
"""
import filecmp
import glob
import json
import os
import re
import shutil
import sys

HOME = "/home/claude"
SHUFFLE_SCENE = "/opt/pixel-frame/shuffle.py"


def main():
    action, arguments = sys.argv[1], sys.argv[2:]
    if action == "list":
        result = {"favorites": favorite_names(), "on_screen": resolve_scene_on_screen()}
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
    else:
        result = {"error": f"unknown action {action}"}
    print(json.dumps(result))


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
