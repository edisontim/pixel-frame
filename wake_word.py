"""Spots "Hey Patrick" in audio, offline, with sherpa-onnx's keyword spotter.

The keyword is written in wake_words/hey_patrick.txt, as the model's tokens.
Lower threshold or higher boost: catches you more often, but triggers by mistake more.
"""
import os

import sherpa_onnx

PROJECT_DIRECTORY = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(PROJECT_DIRECTORY, "models", "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01")
KEYWORDS = os.path.join(PROJECT_DIRECTORY, "wake_words", "hey_patrick.txt")
SAMPLE_RATE = 16_000


def create_spotter(threshold=0.25, boost=1.0):
    return sherpa_onnx.KeywordSpotter(
        tokens=os.path.join(MODEL, "tokens.txt"),
        encoder=os.path.join(MODEL, "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        decoder=os.path.join(MODEL, "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        joiner=os.path.join(MODEL, "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        keywords_file=KEYWORDS,
        keywords_threshold=threshold,
        keywords_score=boost,
        num_threads=1,
    )


def spot(spotter, stream, samples):
    """Feeds 16 kHz mono float audio in; returns the keywords heard in it."""
    stream.accept_waveform(SAMPLE_RATE, samples)
    heard = []
    while spotter.is_ready(stream):
        spotter.decode_stream(stream)
        result = spotter.get_result(stream)
        if result:
            heard.append(result)
            spotter.reset_stream(stream)
    return heard
