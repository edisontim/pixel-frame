"""Listens for "Hey Patrick" on the microphone and says when it hears it.

Usage: .venv/bin/python scripts/try_wake_word.py [--threshold 0.25] [--boost 1.0] [--file clip.wav]
Lower --threshold or higher --boost: catches you more often, but triggers by mistake more.
--file checks a 16 kHz mono WAV instead of the microphone. Stop with Ctrl+C.
"""
import argparse
import os
import sys
import time
import wave

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from wake_word import SAMPLE_RATE, create_spotter, spot  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--threshold", type=float, default=0.25)
    parser.add_argument("--boost", type=float, default=1.0)
    parser.add_argument("--file")
    arguments = parser.parse_args()
    spotter = create_spotter(arguments.threshold, arguments.boost)
    stream = spotter.create_stream()

    if arguments.file:
        with wave.open(arguments.file) as clip:
            samples = np.frombuffer(clip.readframes(clip.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        # Trailing silence lets the model finish the last word.
        heard = spot(spotter, stream, np.concatenate([samples, np.zeros(SAMPLE_RATE, dtype=np.float32)]))
        print(f"{os.path.basename(arguments.file)}: {', '.join(heard) or 'nothing'}")
        return

    import sounddevice
    print(f"Listening for \"Hey Patrick\" on {sounddevice.query_devices(kind='input')['name']}. Ctrl+C to stop.")
    count, started, cpu_started = 0, time.monotonic(), time.process_time()
    try:
        with sounddevice.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=SAMPLE_RATE // 10) as microphone:
            while True:
                samples, _ = microphone.read(SAMPLE_RATE // 10)
                for _ in spot(spotter, stream, samples[:, 0]):
                    count += 1
                    print(f"{time.strftime('%H:%M:%S')}  heard \"Hey Patrick\" (#{count})", flush=True)
    except KeyboardInterrupt:
        minutes = (time.monotonic() - started) / 60
        cpu = 100 * (time.process_time() - cpu_started) / max(1, time.monotonic() - started)
        print(f"\n{count} detections in {minutes:.1f} minutes, using {cpu:.0f}% of one CPU core.")


if __name__ == "__main__":
    main()
