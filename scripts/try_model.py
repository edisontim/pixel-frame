"""Asks one model for a scene and saves the code, to compare how models draw.

Usage: .venv/bin/python scripts/try_model.py claude-haiku-5-5 "a cute dinosaur" [effort]
Saves trials/<model>[-effort]-<request>.py and prints the cost. It does not run
the code: read it first, then preview it with preview.py.
"""
import os
import re
import sys

import anthropic

PROJECT_DIRECTORY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, PROJECT_DIRECTORY)
from screen import load_env_file  # noqa: E402

# USD per million tokens (input, output).
PRICES = {"claude-fable-5-2": (8, 40), "claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2, 10), "claude-opus-5-5": (4, 20)}
ONE_SHOT_NOTE = "\n\nFor this test you have no tools: reply with only the complete scene file in one ```python block."


def trial_path(model, effort, request):
    label = f"{model}-{effort}" if effort else model
    return os.path.join("trials", f"{label}-{re.sub(r'[^a-z0-9]+', '-', request.lower()).strip('-')}.py")


def ask_for_scene(client, model, request, effort=None):
    """Saves the model's scene for the request and returns (path, cost in USD)."""
    system_prompt = open("system_prompt.md").read() + ONE_SHOT_NOTE
    options = {"output_config": {"effort": effort}} if effort else {}
    with client.messages.stream(model=model, max_tokens=16000, system=system_prompt, messages=[{"role": "user", "content": request}], **options) as stream:
        message = stream.get_final_message()

    text = "".join(block.text for block in message.content if block.type == "text")
    match = re.search(r"```python\n(.*?)```", text, re.DOTALL)
    if not match:
        raise RuntimeError(f"no python block in the reply:\n{text[:500]}")
    os.makedirs("trials", exist_ok=True)
    path = trial_path(model, effort, request)
    with open(path, "w") as file:
        file.write(match.group(1))
    input_price, output_price = PRICES[model]
    return path, (message.usage.input_tokens * input_price + message.usage.output_tokens * output_price) / 1_000_000


def main():
    model, request = sys.argv[1], sys.argv[2]
    effort = sys.argv[3] if len(sys.argv) > 3 else None
    os.chdir(PROJECT_DIRECTORY)
    load_env_file(".env")
    path, cost = ask_for_scene(anthropic.Anthropic(), model, request, effort)
    print(f"{path}: ${cost:.4f}")


if __name__ == "__main__":
    main()
