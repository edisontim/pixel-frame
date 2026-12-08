"""The front desk: Haiku runs quick screen commands itself and hands everything else to Claude.

"Show the dragon", "shuffle", "save this" or "write dinner's ready" cost about a hundredth of a
Claude request and take about a second. Drawings, questions and anything unclear go to Claude (ask.send_request).
Everything lands in the history (history.py). Claude hears about the quick commands done
without it, by voice or from the phone, at the start of its next request.
"""
import json

import history
from ask import send_request
from quick_actions import run_as_claude

MODEL = "claude-haiku-5-5"
SYSTEM_PROMPT = """You are the front desk of Patrick, a 64x32 LED pixel frame on a wall at home. \
Requests are spoken and transcribed, so expect the odd misheard word. Pick exactly one tool. \
Use a quick tool only when the request is plainly that command. Everything else goes to \
hand_to_claude: drawing anything, changing what is on screen, questions, live info, deleting, \
and anything unclear."""


def handle_request(anthropic_client, text, session_path, history_path):
    """Runs a quick command, or sends the request to Claude when it needs one."""
    try:
        screen = run_as_claude("list")
        tool, tool_input = choose_tool(anthropic_client, text, screen)
        if tool != "hand_to_claude":
            arguments = {"show_favorite": ["show", tool_input.get("name", "")], "start_shuffle": ["shuffle"],
                         "save_scene_on_screen": ["save"] + ([tool_input["name"]] if tool_input.get("name") else []),
                         "show_text": ["text", tool_input.get("text", "")]}[tool]
            result = run_as_claude(*arguments)
            if "error" not in result:
                print(f"front desk: {tool} {json.dumps(result)}", flush=True)
                history.record(history_path, source="voice", by="front desk", said=text, action=tool, result=result)
                return
            print(f"front desk: {tool} failed ({result['error']}), asking Claude", flush=True)
    except Exception as error:
        print(f"front desk failed ({error}), asking Claude", flush=True)
    done = history.describe_done_without_claude(history_path)
    request = f"(Done without you since your last request:\n{done})\n\n{text}" if done else text
    try:
        outcome = send_request(anthropic_client, request, session_path)
    except Exception as error:
        history.record(history_path, source="voice", by="claude", said=text, error=str(error))
        raise
    history.record(history_path, source="voice", by="claude", said=text, **outcome)


def choose_tool(anthropic_client, text, screen):
    favorites = screen["favorites"]
    tools = [{"name": "hand_to_claude", "description": "Claude handles it: drawings, changes, questions, anything else.",
              "input_schema": {"type": "object", "properties": {}}}]
    if favorites:
        tools += [
            {"name": "show_favorite", "description": "Show a saved scene again.",
             "input_schema": {"type": "object", "properties": {"name": {"type": "string", "enum": favorites}}, "required": ["name"]}},
            {"name": "start_shuffle", "description": "Play random saved scenes, switching every 30 minutes.",
             "input_schema": {"type": "object", "properties": {}}},
        ]
    tools.append({"name": "show_text", "description": "Write the words the person dictates on screen, e.g. "
                  "\"write dinner's ready\" or \"écris bonne nuit\". Not for questions or anything to look up.",
                  "input_schema": {"type": "object", "properties": {"text": {
                      "type": "string", "description": "The words to show, written like a sentence with a capital, "
                                                       "without the command itself (\"Dinner's ready\")."}}, "required": ["text"]}})
    tools.append({"name": "save_scene_on_screen", "description": "Save what is on screen as a favorite.",
                  "input_schema": {"type": "object", "properties": {"name": {
                      "type": "string", "description": "Only when the request gives a name; otherwise leave it out."}}}})
    response = anthropic_client.messages.create(
        model=MODEL, max_tokens=200, system=SYSTEM_PROMPT, tools=tools, tool_choice={"type": "any"},
        messages=[{"role": "user", "content": f"Favorites: {', '.join(favorites) or 'none'}\n"
                                              f"On screen: {describe_scene_on_screen(screen['on_screen'])}\n"
                                              f"Request: {text}"}])
    tool_use = next(block for block in response.content if block.type == "tool_use")
    return tool_use.name, tool_use.input


def describe_scene_on_screen(on_screen):
    if on_screen == "shuffle":
        return "shuffle (random favorites)"
    if on_screen is None:
        return "a scene with no name"
    return f"{on_screen['name']} ({'a favorite' if on_screen['saved'] else 'not saved'})"
