"""What Patrick did: one JSON line per spoken request or phone action, oldest first.

The voice service and the dashboard append to it. The dashboard shows it, and the front desk
tells Claude what was done without it since its last request.

An entry: time, source ("voice" or "phone"), by ("front desk", "claude" or "phone"), and:
- said: the spoken request (voice only)
- action and result: a quick action and its JSON (front desk and phone)
- reply, session_id, session_cost_cents: Claude's last line and its conversation's cost so far
- did: anything else, like "Paired iPhone"
- error: when it failed
"""
import json
import os
import time

# The end of the file holds far more entries than the dashboard shows.
READ_BYTES = 256 * 1024


def record(path, **entry):
    """Appends one entry. Never raises: a request must not fail because the history can't be written."""
    try:
        with open(path, "a") as history:
            history.write(json.dumps({"time": time.time(), **entry}) + "\n")
    except OSError as error:
        print(f"could not write the history: {error}", flush=True)


def read_recent(path):
    """The latest entries, oldest first."""
    try:
        with open(path, "rb") as history:
            start = max(0, os.path.getsize(path) - READ_BYTES)
            history.seek(start)
            lines = history.read().decode(errors="replace").splitlines()
    except OSError:
        return []
    # Reading from the middle of the file cuts its first line in half.
    entries = []
    for line in lines[1:] if start else lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def describe_done_without_claude(path):
    """The quick actions done since Claude's last request, one line each, for its next request."""
    done = []
    for entry in read_recent(path):
        if entry.get("by") == "claude" and "error" not in entry:
            done = []
        elif "result" in entry:
            source = f"\"{entry['said']}\"" if entry.get("said") else "from the phone"
            done.append(f"{source} -> {entry['action']} {json.dumps(entry['result'])}")
    return "\n".join(done)


def describe_quick_action(result):
    """A quick action's JSON in words: "Showed dragon"."""
    if "shown" in result:
        return f"Showed {result['shown']}"
    if "shown_text" in result:
        return f"Wrote “{result['shown_text']}”"
    if result.get("shuffle"):
        return "Started shuffle"
    if "saved" in result:
        return f"Saved as {result['saved']}"
    if "deleted" in result:
        return f"Deleted {result['deleted']}"
    return json.dumps(result)
