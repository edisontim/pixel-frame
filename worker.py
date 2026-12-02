"""Runs Claude's tools (bash, files) on the Pi for the pixel frame's sessions.

Runs as the user `claude`. Needs ANTHROPIC_ENVIRONMENT_KEY (generate it in the
Console on the environment's page) and the environment ID from agent.json.
"""
import asyncio
import contextlib
import json
import os
import signal

from anthropic import AsyncAnthropic
from anthropic.lib.environments import EnvironmentWorker


async def main():
    # Popped so the shell commands Claude runs do not inherit it.
    environment_key = os.environ.pop("ANTHROPIC_ENVIRONMENT_KEY")
    environment_id = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent.json")))["environment_id"]
    async with AsyncAnthropic(auth_token=environment_key) as client:
        worker = EnvironmentWorker(client, environment_id=environment_id, environment_key=environment_key, workdir=os.path.expanduser("~"))
        task = asyncio.create_task(worker.run())
        # Cancelling (not killing) lets the worker finish its current step cleanly.
        loop = asyncio.get_running_loop()
        for signal_number in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(signal_number, task.cancel)
        with contextlib.suppress(asyncio.CancelledError):
            await task


if __name__ == "__main__":
    asyncio.run(main())
