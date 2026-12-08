"""Spots "Hey Patrick" in audio, offline, with a model trained for that phrase by livekit-wakeword.

Lower threshold: catches you more often, but triggers by mistake more.
"""
import os

import onnxruntime
from livekit.wakeword import WakeWordModel

PROJECT_DIRECTORY = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(PROJECT_DIRECTORY, "models", "hey_patrick.onnx")
SAMPLE_RATE = 16_000
# On real recordings: 34 of 35 tries caught and no false wake in 26 minutes of other talk.
# At 0.5 there was one false wake; at 0.8 two more tries were missed.
THRESHOLD = 0.6


def create_spotter():
    options = onnxruntime.SessionOptions()
    # One core: the Pi's others drive the screen and the rest.
    options.intra_op_num_threads = 1
    return WakeWordModel(models=[MODEL], sess_options=options)


def spot(spotter, samples, threshold=THRESHOLD):
    """Feeds 16 kHz mono float audio in; says whether the phrase was heard in it, and starts fresh when it was."""
    heard = max(spotter.predict(samples).values()) > threshold
    if heard:
        spotter.reset()
    return heard
