"""Listens for "Hey Patrick", records the request, turns it into text and hands it to the front desk.

Runs on the Pi as the user `listener`, or on the Mac to test with its microphone.
Needs OPENAI_API_KEY (speech to text) and ANTHROPIC_API_KEY (sending the request),
from the environment or .env.

Usage: python listen.py [--state-file voice-state] [--session-file session.json] [--history-file history.jsonl] [--threshold 0.25]
The state file holds idle, listening or thinking; the screen shows a dot from it.
"""
import argparse
import collections
import io
import os
import queue
import re
import time
import wave

import anthropic
import numpy as np
import openai
import sounddevice

import front_desk
from screen import load_env_file
from wake_word import SAMPLE_RATE, create_spotter, spot

PROJECT_DIRECTORY = os.path.dirname(os.path.abspath(__file__))
# The two seconds before the wake word are kept, for a request said in the same breath.
PRE_ROLL_BLOCKS = 20
# The quietest moments of the three seconds before the wake word tell how loud the room is.
ROOM_BLOCKS = 30
SILENCE_TO_STOP_SECONDS = 1.5
# A breath or a click is not a request: it takes 0.3 s of sound above the room.
SPEECH_MIN_BLOCKS = 3
# Saying "Hey Patrick" again while it listens keeps it listening, this many times.
WAKE_WORD_REPEATS = 3
# Nobody spoke within this after the wake word: nothing to transcribe, so no cost.
NO_SPEECH_TIMEOUT_SECONDS = 3
# Only a safety net, for when a TV keeps it from ever hearing silence.
MAX_RECORDING_SECONDS = 30
# The wake word model hears quiet voices badly: boosted 4x it caught 8 of 9 tries
# instead of 7, with no look-alike triggering. The mic's amplifier is at its maximum
# (+24 dB, 2x more than the recordings), so 2x here adds up to that 4x. Only the
# wake word model's input is boosted, not the recording.
WAKE_WORD_GAIN = 2
# The wake word model is busy for over 200 ms at a time on the Pi. The microphone keeps this much
# sound waiting meanwhile: with the default (21 ms) a fifth of the sound was lost.
MICROPHONE_BUFFER_SECONDS = 0.5
# Short, loud talking that did not wake it is kept as sound, to tune the wake word on real
# misses: the newest 20, in memory next to the state file, readable by this service only.
MISSED_TRIES_KEPT = 20
MISSED_TRY_BLOCKS = (3, 20)  # 0.3 to 2 s: a try, not a click or a conversation
MISSED_TRY_LOUDNESS = 5  # times the room
TRANSCRIBE_MODEL = os.environ.get("OPENAI_TRANSCRIBE_MODEL", "gpt-transcribe")
WAKE_PHRASE = re.compile(r"^(\W*((hey|hi|he|hé|hay|a)\W+)?patrick\W*)+", re.IGNORECASE)  # also when said twice


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-file", default=os.path.join(PROJECT_DIRECTORY, "voice-state"))
    parser.add_argument("--session-file", default=os.path.join(PROJECT_DIRECTORY, "session.json"))
    parser.add_argument("--history-file", default=os.path.join(PROJECT_DIRECTORY, "history.jsonl"), help="what was said and done, for the dashboard")
    parser.add_argument("--threshold", type=float, default=0.25)
    arguments = parser.parse_args()
    load_env_file(os.path.join(PROJECT_DIRECTORY, ".env"))
    anthropic_client, openai_client = anthropic.Anthropic(), openai.OpenAI()
    spotter = create_spotter(arguments.threshold)
    stream = spotter.create_stream()
    recent = collections.deque(maxlen=ROOM_BLOCKS)
    audio = queue.Queue()
    set_state(arguments.state_file, "idle")
    missed_tries_folder = os.path.join(os.path.dirname(os.path.abspath(arguments.state_file)), "missed-tries")

    # Cheap USB mics often only record at 44.1 or 48 kHz: record at the mic's own rate and convert.
    microphone = sounddevice.query_devices(kind="input")
    microphone_rate = int(microphone["default_samplerate"])

    def on_audio(samples, frame_count, timing, status):
        audio.put(to_model_rate(samples[:, 0], microphone_rate))

    with sounddevice.InputStream(samplerate=microphone_rate, channels=1, dtype="float32", blocksize=microphone_rate // 10, latency=MICROPHONE_BUFFER_SECONDS, callback=on_audio):
        print(f"listening for \"Hey Patrick\" on {microphone['name']} ({microphone_rate} Hz)", flush=True)
        # Talking that never woke it up is logged, to tune the wake word from real use.
        talk_blocks, talk_loudest, quiet_blocks = 0, 0.0, 0
        while True:
            block = audio.get()
            recent.append(block)
            if not spot(spotter, stream, np.clip(block * WAKE_WORD_GAIN, -1, 1)):
                level = loudness(block)
                if level > max(float(np.percentile([loudness(earlier) for earlier in recent], 10)) * 3, 0.005):
                    talk_blocks, talk_loudest, quiet_blocks = talk_blocks + 1, max(talk_loudest, level), 0
                elif talk_blocks:
                    quiet_blocks += 1
                    if quiet_blocks >= 10:
                        room = float(np.percentile([loudness(earlier) for earlier in recent], 10))
                        is_try = MISSED_TRY_BLOCKS[0] <= talk_blocks <= MISSED_TRY_BLOCKS[1] and talk_loudest >= room * MISSED_TRY_LOUDNESS
                        kept = keep_missed_try(missed_tries_folder, list(recent)) if is_try else ""
                        print(f"{time.strftime('%H:%M:%S')} heard talking ({talk_blocks / 10:.1f}s, loudest {talk_loudest:.3f}) but no \"Hey Patrick\"{kept}", flush=True)
                        talk_blocks, talk_loudest, quiet_blocks = 0, 0.0, 0
                continue
            talk_blocks, talk_loudest, quiet_blocks = 0, 0.0, 0
            print(f"{time.strftime('%H:%M:%S')} heard \"Hey Patrick\"", flush=True)
            try:
                handle_request(audio, list(recent), arguments.state_file, arguments.session_file, arguments.history_file, anthropic_client, openai_client)
            except Exception as error:
                print(f"request failed: {error}", flush=True)
            finally:
                set_state(arguments.state_file, "idle")
            # Start fresh: drop what the microphone heard while busy.
            while not audio.empty():
                audio.get_nowait()
            recent.clear()
            stream = spotter.create_stream()


def handle_request(audio, recent, state_file, session_file, history_file, anthropic_client, openai_client):
    set_state(state_file, "listening")
    for attempt in range(WAKE_WORD_REPEATS):
        # The first recording keeps the seconds before the wake word, for a request said in one breath.
        samples = record_request(audio, recent, with_pre_roll=attempt == 0)
        if samples is None:
            print("nothing said after the wake word", flush=True)
            return
        # Amber as soon as it stops listening: transcription takes a few seconds.
        set_state(state_file, "thinking")
        said = transcribe(openai_client, samples).strip()
        text = WAKE_PHRASE.sub("", said).strip()
        print(f"you said: \"{said}\"", flush=True)
        if len(re.sub(r"\W", "", text)) >= 3:
            break
        # Only "Hey Patrick" again: still waiting for the request. Empty or a mumble ends it.
        if not re.search(r"patrick", said, re.IGNORECASE):
            return
        set_state(state_file, "listening")
    else:
        return
    front_desk.handle_request(anthropic_client, text, session_file, history_file)


def record_request(audio, recent, with_pre_roll):
    """Records until 1.5 s of silence after speech. None when nobody spoke within 3 s."""
    # The wake word itself is in those seconds too, so the quietest tenth is the room.
    room_loudness = float(np.percentile([loudness(block) for block in recent], 10)) if recent else 0.002
    speech_loudness = max(room_loudness * 3, 0.005)
    blocks = recent[-PRE_ROLL_BLOCKS:] if with_pre_roll else []
    started = last_speech = time.monotonic()
    speech_blocks, loudest = 0, 0.0
    while True:
        block = audio.get()
        blocks.append(block)
        now = time.monotonic()
        level = loudness(block)
        loudest = max(loudest, level)
        if level > speech_loudness:
            speech_blocks, last_speech = speech_blocks + 1, now
        heard_speech = speech_blocks >= SPEECH_MIN_BLOCKS
        if heard_speech and now - last_speech > SILENCE_TO_STOP_SECONDS:
            break
        if not heard_speech and now - started > NO_SPEECH_TIMEOUT_SECONDS:
            return None
        if now - started > MAX_RECORDING_SECONDS:
            break
    print(f"recorded {len(blocks) / 10:.1f}s (room {room_loudness:.4f}, speech above {speech_loudness:.4f}, loudest {loudest:.4f})", flush=True)
    return np.concatenate(blocks)


def to_model_rate(samples, rate):
    """Converts a block to the 16 kHz the wake word model and transcription use."""
    if rate == SAMPLE_RATE:
        return samples.copy()
    if rate % SAMPLE_RATE == 0:
        # 32 or 48 kHz: averaging each group of samples also filters out what 16 kHz cannot hold.
        return samples.reshape(-1, rate // SAMPLE_RATE).mean(axis=1)
    count = len(samples) * SAMPLE_RATE // rate
    return np.interp(np.arange(count) * rate / SAMPLE_RATE, np.arange(len(samples)), samples).astype(np.float32)


def loudness(block):
    return float(np.sqrt(np.mean(block ** 2)))


def to_wav(samples):
    recording = io.BytesIO()
    with wave.open(recording, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())
    return recording.getvalue()


def transcribe(openai_client, samples):
    result = openai_client.audio.transcriptions.create(model=TRANSCRIBE_MODEL, file=("request.wav", to_wav(samples), "audio/wav"))
    return result.text


def keep_missed_try(folder, blocks):
    """Saves the last seconds as sound, drops the oldest past MISSED_TRIES_KEPT; returns a note for the log."""
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S.wav")
        with open(os.open(os.path.join(folder, name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
            file.write(to_wav(np.concatenate(blocks)))
        for oldest in sorted(os.listdir(folder))[:-MISSED_TRIES_KEPT]:
            os.remove(os.path.join(folder, oldest))
        return f", kept as {name}"
    except OSError as error:
        return f", not kept ({error})"


def set_state(path, state):
    """Writes idle, listening or thinking for the screen's dot."""
    temporary = f"{path}.tmp"
    with open(temporary, "w") as file:
        file.write(state)
    os.replace(temporary, path)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
