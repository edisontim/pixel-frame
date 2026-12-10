"""Tells speech from other sound, offline, with Silero's voice activity model (pysilero-vad).

Loudness alone cannot: a voice at normal volume is hardly louder than the microphone's own hiss.
"""
import numpy as np
from pysilero_vad import SileroVoiceActivityDetector

# Silero's own default: how sure the model must be.
THRESHOLD = 0.5
STEP = SileroVoiceActivityDetector.chunk_samples()  # 32 ms, the model's own step


class SpeechDetector:
    def __init__(self):
        self.model = SileroVoiceActivityDetector()
        self.left_over = np.empty(0, np.float32)

    def hears_speech(self, samples, threshold=THRESHOLD):
        """Feeds 16 kHz mono float audio in; says whether someone speaks in it."""
        samples = np.concatenate([self.left_over, samples])
        whole_steps = len(samples) - len(samples) % STEP
        # What does not fill a step waits for the next call.
        self.left_over = samples[whole_steps:]
        # Every step is fed in, also after one with speech: the model follows the sound as it runs.
        scores = [self.model.process_samples(samples[index:index + STEP].tolist()) for index in range(0, whole_steps, STEP)]
        return max(scores, default=0.0) > threshold

    def reset(self):
        self.model.reset()
        self.left_over = np.empty(0, np.float32)
