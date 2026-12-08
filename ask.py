"""Asks the pixel frame for something: python ask.py "draw me a dinosaur"

Requests go to the same session, so follow-ups like "make it blue" work. After 15 quiet
minutes, the next request starts a new session that opens with Haiku's summary of the old
ones: re-reading a long history would make every request cost more.
--new starts a fresh session with no summary: to start over, or after setup_agent.py changed the agent.
Needs ANTHROPIC_API_KEY in .env (and ANTHROPIC_WORKSPACE_ID for the trace link).
listen.py sends spoken requests through send_request too.
"""
import argparse
import json
import os
import time

import anthropic

from screen import load_env_file

PROJECT_DIRECTORY = os.path.dirname(os.path.abspath(__file__))
QUIET_SECONDS_BEFORE_NEW_SESSION = 15 * 60
SUMMARY_MODEL = "claude-haiku-5-5"
SUMMARY_PROMPT = """You keep the memory of Patrick, a 64x32 LED pixel frame at home that draws \
scenes, shows live info and answers questions when asked. Merge the earlier summary and the \
latest conversation into at most 10 short lines that Patrick reads at the start of its next \
conversation. Keep what helps later: the person's likes and dislikes, ongoing things (pets, \
games, projects) and how they work, which files hold them, favorites saved, and what is on \
screen at the end. Drop one-off details. Plain lines, no heading."""
NEW_REQUEST_MARKER = "\n\nNew request: "


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("request")
    parser.add_argument("--new", action="store_true", help="start a fresh session")
    arguments = parser.parse_args()
    load_env_file(os.path.join(PROJECT_DIRECTORY, ".env"))
    send_request(anthropic.Anthropic(), arguments.request, os.path.join(PROJECT_DIRECTORY, "session.json"), arguments.new)


def send_request(client, request, session_path, start_new=False):
    """Sends one request to the frame's session and prints what Claude does until it is done.

    Returns {"session_id", "reply": Claude's last message, "session_cost_cents": the session's cost so far}."""
    ids = json.load(open(os.path.join(PROJECT_DIRECTORY, "agent.json")))
    if client.beta.environments.work.stats(ids["environment_id"]).workers_polling == 0:
        print("warning: the Pi's worker is not running, so this will wait until it is")
    session_id, summary = resolve_or_create_session(client, ids, session_path, start_new)
    if summary:
        request = f"Summary of your earlier conversations here:\n{summary}{NEW_REQUEST_MARKER}{request}"

    # Open the stream before sending, so no event is missed.
    cost_cents, reply = 0, ""
    with client.beta.sessions.events.stream(session_id=session_id) as stream:
        client.beta.sessions.events.send(session_id=session_id, events=[
            {"type": "user.message", "content": [{"type": "text", "text": request}]},
        ])
        for event in stream:
            if event.type == "agent.message":
                text = "".join(block.text for block in event.content if block.type == "text")
                print(text, flush=True)
                reply = text.strip() or reply
            elif event.type == "agent.tool_use":
                print(f"  · {event.name}: {describe_tool_input(event.input)}", flush=True)
            elif event.type == "session.thread_created" and getattr(event, "agent_name", None) == "anthropic.advisor":
                print("  · asking the advisor (Opus)", flush=True)
            elif event.type == "session.error":
                print(f"error: {event}", flush=True)
            elif event.type == "session.usage":
                cost_cents = int(event.usage.list_cost.amount)
            elif event.type == "session.status_idle":
                # Every shell or file step pauses the session until the Pi's worker answers.
                if event.stop_reason.type == "requires_action":
                    continue
                print(f"(this conversation has cost ${cost_cents / 100:.2f} so far)", flush=True)
                record_request_time(session_path)
                break
            elif event.type == "session.status_terminated":
                print("the session ended; the next request starts a new one", flush=True)
                break
    return {"session_id": session_id, "reply": reply, "session_cost_cents": cost_cents}


def resolve_or_create_session(client, ids, session_path, start_new):
    """Returns (session id, summary to open a new session with, or "")."""
    saved = json.load(open(session_path)) if os.path.exists(session_path) else None
    summary = ""
    if saved and not start_new:
        quiet_seconds = time.time() - saved.get("last_request_at", 0)
        if quiet_seconds < QUIET_SECONDS_BEFORE_NEW_SESSION and client.beta.sessions.retrieve(session_id=saved["session_id"]).status != "terminated":
            return saved["session_id"], ""
        summary = saved.get("summary", "")
        try:
            summary = summarize_session(client, saved["session_id"], summary)
        except Exception as error:
            print(f"summarizing the last session failed, keeping the earlier summary: {error}", flush=True)
    session = client.beta.sessions.create(agent=ids["agent_id"], environment_id=ids["environment_id"], title="Pixel frame")
    with open(session_path, "w") as file:
        json.dump({"session_id": session.id, "summary": summary, "last_request_at": time.time()}, file)
    workspace = os.environ.get("ANTHROPIC_WORKSPACE_ID", "default")
    print(f"new session, watch it at https://platform.claude.com/workspaces/{workspace}/sessions/{session.id}")
    return session.id, summary


def summarize_session(client, session_id, earlier_summary):
    """Haiku merges the earlier summary with this session's requests and replies (not the code)."""
    lines = []
    for event in client.beta.sessions.events.list(session_id=session_id, types=["user.message", "agent.message"], order="asc"):
        text = " ".join(block.text for block in event.content if block.type == "text").strip()
        if event.type == "user.message":
            # The summary this session opened with is already in earlier_summary.
            text = text.split(NEW_REQUEST_MARKER, 1)[-1]
        if text:
            lines.append(f"{'Person' if event.type == 'user.message' else 'Patrick'}: {text}")
    if not lines:
        return earlier_summary
    conversation = "\n".join(lines)[-60_000:]
    response = client.messages.create(model=SUMMARY_MODEL, max_tokens=600, system=SUMMARY_PROMPT, messages=[{
        "role": "user", "content": f"Earlier summary:\n{earlier_summary or 'none'}\n\nLatest conversation:\n{conversation}"}])
    return "".join(block.text for block in response.content if block.type == "text").strip()


def record_request_time(session_path):
    saved = json.load(open(session_path))
    with open(session_path, "w") as file:
        json.dump({**saved, "last_request_at": time.time()}, file)


def describe_tool_input(tool_input):
    text = tool_input.get("command") or tool_input.get("file_path") or tool_input.get("query") or tool_input.get("url") or json.dumps(tool_input)
    return text.replace("\n", " ")[:120]


if __name__ == "__main__":
    main()
