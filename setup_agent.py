"""Creates the pixel frame's Managed Agents environment and agent, or updates the agent.

Run on your Mac after editing system_prompt.md. Needs ANTHROPIC_API_KEY in .env.
The IDs go to agent.json; the Pi's worker and ask.py read them from there.
"""
import json
import os

import anthropic

from screen import load_env_file

IDS_PATH = "agent.json"
AGENT = {
    "name": "Pixel Frame",
    # Sonnet at medium effort drew close to Opus for about a fifth of the cost (scripts/compare_models.py).
    "model": {"id": "claude-sonnet-5-5", "effort": "medium"},
    "tools": [{
        "type": "agent_toolset_20260401",
        # The frame is a dedicated Pi with nothing else on it: every tool runs without asking.
        "default_config": {"enabled": True, "permission_policy": {"type": "always_allow"}},
        "configs": [{"name": "web_search", "enabled": True}, {"name": "web_fetch", "enabled": True}],
    }],
    # Sonnet draws; for questions it consults Opus, billed only when consulted.
    "multiagent": {
        "type": "multiagent_20261001",
        "advisor": {"type": "enabled", "model": "claude-opus-5-5"},
        "subagents": {"type": "disabled"},
        "workflows": {"type": "disabled"},
    },
}


def main():
    load_env_file(".env")
    client = anthropic.Anthropic()
    ids = json.load(open(IDS_PATH)) if os.path.exists(IDS_PATH) else {}
    agent = {**AGENT, "system": open("system_prompt.md").read()}

    if "environment_id" not in ids:
        # Self-hosted: Claude's tools run on the Pi, through worker.py.
        environment = client.beta.environments.create(name="pixel-frame", config={"type": "self_hosted"})
        ids["environment_id"] = environment.id
        print(f"created environment {environment.id}")
    if "agent_id" in ids:
        updated = client.beta.agents.update(ids["agent_id"], **agent)
        print(f"updated agent {updated.id} to version {updated.version}")
    else:
        created = client.beta.agents.create(**agent)
        ids["agent_id"] = created.id
        print(f"created agent {created.id}")

    with open(IDS_PATH, "w") as file:
        json.dump(ids, file, indent=2)


if __name__ == "__main__":
    main()
