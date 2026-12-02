"""Shuffle: plays a random favorite, switching every 30 minutes.

Copy it to ~/current_scene.py to start. It plays the scenes saved in the
favorites/ folder next to it, each once per round in a shuffled order. It runs
without Claude, so it costs nothing while it plays.
"""
import glob
import importlib.util
import os
import random
import time

from PIL import Image

SWITCH_SECONDS = 30 * 60
FAVORITES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "favorites")

_playing = {"window": None, "scene": None, "frame_ms": 80}


def _favorite_for(window):
    """Every favorite plays once per round, in an order shuffled per round."""
    paths = sorted(glob.glob(os.path.join(FAVORITES, "*.py")))
    if not paths:
        return []
    round_number, position = divmod(window, len(paths))
    order = random.Random(round_number).sample(paths, len(paths))
    # Starting at this window's pick, the rest are fallbacks if one fails to load.
    return order[position:] + order[:position]


def _play(window):
    _playing.update(window=window, scene=None, frame_ms=80)
    for path in _favorite_for(window):
        try:
            spec = importlib.util.spec_from_file_location(f"favorite_{window}", path)
            scene = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(scene)
            _playing.update(scene=scene, frame_ms=int(getattr(scene, "FRAME_MS", 80)))
            return
        except Exception:
            continue


_play(int(time.time() // SWITCH_SECONDS))
# The screen reads FRAME_MS once, so later favorites are mapped onto this speed.
FRAME_MS = _playing["frame_ms"]


def render_frame(tick):
    window = int(time.time() // SWITCH_SECONDS)
    if window != _playing["window"]:
        _play(window)
    if _playing["scene"] is None:
        return Image.new("RGB", (64, 32))
    try:
        return _playing["scene"].render_frame(tick * FRAME_MS // _playing["frame_ms"])
    except Exception:
        return Image.new("RGB", (64, 32))
