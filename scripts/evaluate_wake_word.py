"""Measures how often the wake word is caught, on real recordings, with the live pipeline.

Usage: .venv/bin/python scripts/evaluate_wake_word.py RECORDING.wav[:GAIN] ...
Each recording is cut into utterances by loudness, and each utterance is labelled
by transcribing it (OpenAI, cached in trials/labels.json): one that says "Patrick"
should wake it, any other must not. The recordings then go through the same steps as
listen.py (the mic's rate converted block by block, the gain, the spotter) under each
setting tried, and the settings are ranked by utterances caught, then false triggers.
GAIN is the wake word gain that matches the live setup for that recording (default 2).
"""
import json
import os
import re
import sys
import tempfile
import wave

import numpy as np
import openai
import sentencepiece
import sherpa_onnx

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import listen  # noqa: E402
import wake_word  # noqa: E402
from screen import load_env_file  # noqa: E402

LABELS_PATH = os.path.join(wake_word.PROJECT_DIRECTORY, "trials", "labels.json")
SAMPLE_RATE = wake_word.SAMPLE_RATE
KEYWORD_SETS = {
    "hey patrick": ["HEY PATRICK"],
    "hey patrick + patrick": ["HEY PATRICK", "PATRICK"],
    "+ hi/a/hay patrick (live)": ["HEY PATRICK", "PATRICK", "HI PATRICK", "A PATRICK", "HAY PATRICK"],
}
THRESHOLDS = [0.25, 0.2, 0.15, 0.1]
BOOSTS = [1.0, 1.5, 2.0]
GAIN_FACTORS = [0.5, 1, 1.5, 2]  # times the recording's live gain


def main():
    load_env_file(os.path.join(wake_word.PROJECT_DIRECTORY, ".env"))
    recordings = []
    for argument in sys.argv[1:]:
        path, _, gain = argument.partition(":")
        rate, samples = read(path)
        recordings.append((path, rate, samples, float(gain or 2), label(path, rate, samples)))
        positives = sum(1 for segment in recordings[-1][4] if segment["wake"])
        print(f"{os.path.basename(path)}: {positives} wake word utterances, {len(recordings[-1][4]) - positives} others")

    pieces = sentencepiece.SentencePieceProcessor(model_file=os.path.join(wake_word.MODEL, "bpe.model"))
    results = []
    for set_name, phrases in KEYWORD_SETS.items():
        keywords_file = write_keywords(pieces, phrases)
        for threshold in THRESHOLDS:
            for boost in BOOSTS:
                for gain_factor in GAIN_FACTORS:
                    caught = total = false = 0
                    for path, rate, samples, gain, segments in recordings:
                        hits = detections(samples, rate, gain * gain_factor, keywords_file, threshold, boost)
                        wakes = [segment for segment in segments if segment["wake"]]
                        near = lambda t, segment: segment["start"] - 0.3 <= t <= segment["end"] + 1.5  # noqa: E731
                        total += len(wakes)
                        caught += sum(any(near(t, segment) for t in hits) for segment in wakes)
                        # A detection is false only when no "Patrick" was said around it.
                        false += sum(not any(near(t, segment) for segment in wakes) for t in hits)
                    results.append((caught / total, -false, set_name, threshold, boost, gain_factor, caught, total, false))
    results.sort(reverse=True)
    print(f"\n{'caught':>9} {'false':>5}  keywords                       threshold boost gain")
    for rate_caught, _, set_name, threshold, boost, gain_factor, caught, total, false in results[:15]:
        print(f"{caught:>3}/{total:<3} {rate_caught:4.0%} {false:>3}    {set_name:30} {threshold:<9} {boost:<5} x{gain_factor}")
    live = next(r for r in results if r[2] == "+ hi/a/hay patrick (live)" and r[3] == 0.25 and r[4] == 1.0 and r[5] == 1)
    print(f"\nlive settings now: {live[6]}/{live[7]} caught ({live[0]:.0%}), {live[8]} false")


def read(path):
    with wave.open(path) as clip:
        return clip.getframerate(), np.frombuffer(clip.readframes(clip.getnframes()), dtype=np.int16).astype(np.float32) / 32768


def label(path, rate, samples):
    """Cuts the recording into utterances and transcribes each, once (cached)."""
    labels = json.load(open(LABELS_PATH)) if os.path.exists(LABELS_PATH) else {}
    key = f"{os.path.basename(path)}:{len(samples)}"
    if key in labels:
        return [{**segment, "wake": says_patrick(segment["text"])} for segment in labels[key]]
    audio = np.concatenate([listen.to_model_rate(samples[i:i + rate // 10], rate) for i in range(0, len(samples) - rate // 10 + 1, rate // 10)])
    levels = np.array([listen.loudness(audio[i:i + 1600]) for i in range(0, len(audio) - 1599, 1600)])
    loud = levels > max(float(np.percentile(levels, 10)) * 3, 0.005)
    segments, start, gap = [], None, 0
    for index, is_loud in enumerate(list(loud) + [False] * 5):
        if is_loud:
            start, gap = (index if start is None else start), 0
        elif start is not None:
            gap += 1
            if gap > 4:
                if index - gap + 1 - start >= 3:  # 0.3 s or more
                    segments.append((start, index - gap + 1))
                start, gap = None, 0
    client = openai.OpenAI()
    labelled = []
    for begin, end in segments:
        piece = audio[max(0, begin - 3) * 1600:(end + 3) * 1600]
        text = listen.transcribe(client, piece).strip()
        labelled.append({"start": begin / 10, "end": end / 10, "text": text, "wake": says_patrick(text)})
    labels[key] = labelled
    os.makedirs(os.path.dirname(LABELS_PATH), exist_ok=True)
    json.dump(labels, open(LABELS_PATH, "w"), indent=1)
    return labelled


def says_patrick(text):
    """Patrick, not Patricia."""
    return bool(re.search(r"\bpatri(ck|c|k)\b", text, re.IGNORECASE))


def write_keywords(pieces, phrases):
    file = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
    file.write("\n".join(" ".join(pieces.encode(phrase, out_type=str)) + " @" + phrase.replace(" ", "_") for phrase in phrases) + "\n")
    file.close()
    return file.name


def detections(samples, rate, gain, keywords_file, threshold, boost):
    """The live pipeline: the mic's blocks converted to 16 kHz, boosted, then spotted."""
    spotter = sherpa_onnx.KeywordSpotter(
        tokens=os.path.join(wake_word.MODEL, "tokens.txt"),
        encoder=os.path.join(wake_word.MODEL, "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        decoder=os.path.join(wake_word.MODEL, "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        joiner=os.path.join(wake_word.MODEL, "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        keywords_file=keywords_file, keywords_threshold=threshold, keywords_score=boost, num_threads=1)
    stream = spotter.create_stream()
    block = rate // 10
    hits = []
    for index, i in enumerate(range(0, len(samples) - block + 1, block)):
        converted = listen.to_model_rate(samples[i:i + block], rate)
        if wake_word.spot(spotter, stream, np.clip(converted * gain, -1, 1)):
            hits.append(index / 10)
    return hits


if __name__ == "__main__":
    main()
