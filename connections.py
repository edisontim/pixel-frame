"""Connects outside services (Strava, a calendar...) without Claude ever seeing a key or token.

Claude describes a service in /srv/pixel-frame-connections/<name>.json and shows a QR code.
On the phone, the person sees where they will sign in, pastes the app's client ID and secret
(or an API key), and approves at the service. The description is copied at that moment, so a
later edit needs a new approval. Keys and tokens stay in this service's own folder.

Claude and scenes read data with GET http://127.0.0.1:8066/<name>/<path under api_base>;
this service adds the token, refreshing it when needed. Only GET, only from this machine.

Runs as the user `connections`. Port 8065: the phone pages, on the home network.
"""
import base64
import html
import json
import logging
import os
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import segno

DESCRIPTIONS_DIRECTORY = "/srv/pixel-frame-connections"
STATE_DIRECTORY = "/var/lib/pixel-frame-connections"
PHONE_PORT = 8065
DATA_PORT = 8066
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,29}$")
# Sign-ins started on the phone and not finished yet: state -> service name.
pending_sign_ins = {}
refresh_lock = threading.Lock()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    phone = ThreadingHTTPServer(("", PHONE_PORT), PhonePages)
    threading.Thread(target=phone.serve_forever, daemon=True).start()
    logging.info("phone pages on port %d, data on 127.0.0.1:%d", PHONE_PORT, DATA_PORT)
    ThreadingHTTPServer(("127.0.0.1", DATA_PORT), DataProxy).serve_forever()


class PhonePages(BaseHTTPRequestHandler):
    def do_GET(self):
        path, _, query = self.path.partition("?")
        parameters = {key: values[0] for key, values in urllib.parse.parse_qs(query).items()}
        # The QR code spells the address in capitals, which makes it smaller.
        path = path.lower()
        if path.startswith("/c/"):
            self.reply_page(setup_page(path[3:]))
        elif path == "/callback":
            self.reply_page(finish_sign_in(parameters))
        else:
            self.send_error(404)

    def do_POST(self):
        path = self.path.lower()
        form = {key: values[0].strip() for key, values in urllib.parse.parse_qs(
            self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()).items()}
        if not path.startswith("/c/"):
            self.send_error(404)
            return
        page, redirect = start_sign_in(path[3:], form, self.headers.get("Host", ""))
        if redirect:
            self.send_response(302)
            self.send_header("Location", redirect)
            self.end_headers()
        else:
            self.reply_page(page)

    def reply_page(self, body):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Patrick</title><style>body {{ font: 17px system-ui; margin: 24px; max-width: 34em; }}
input {{ font: inherit; width: 100%; padding: 8px; margin: 4px 0 14px; box-sizing: border-box; }}
button {{ font: inherit; padding: 10px 18px; }} code {{ word-break: break-all; }}</style></head><body>{body}</body></html>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(page.encode())

    def log_message(self, *arguments):
        pass


def setup_page(name):
    description = read_description(name)
    if description is None:
        return f"<p>Patrick hasn't described a service called <b>{html.escape(name)}</b>.</p>"
    hosts = sorted({urllib.parse.urlsplit(description[key]).hostname for key in ("authorize_url", "token_url", "api_base") if key in description})
    help_text = description.get("setup_help", "").replace("{callback_url}", callback_url()).replace("{callback_host}", lan_address())
    fields = ('<label>API key<input name="api_key" autocomplete="off"></label>' if description["kind"] == "api_key" else
              '<label>Client ID<input name="client_id" autocomplete="off"></label>'
              '<label>Client secret<input name="client_secret" autocomplete="off"></label>')
    return f"""<h2>Connect {html.escape(description.get("name", name))}</h2>
<p>Patrick will only talk to: <b>{", ".join(html.escape(host) for host in hosts)}</b>.
If that isn't {html.escape(description.get("name", name))}, stop here.</p>
<p>Permissions asked: <b>{html.escape(description.get("scopes", "none listed"))}</b></p>
<p style="white-space: pre-wrap">{html.escape(help_text)}</p>
<form method="post">{fields}<button>Connect</button></form>"""


def start_sign_in(name, form, host_header):
    """Saves the keys from the phone and copies the description; returns (page, redirect)."""
    description = read_description(name)
    if description is None:
        return setup_page(name), None
    if description["kind"] == "api_key":
        if not form.get("api_key"):
            return "<p>The API key is empty. Go back and paste it.</p>", None
        write_state(name, {"description": description, "api_key": form["api_key"]})
        return f"<h2>✓ {html.escape(description.get('name', name))} is connected</h2><p>You can close this page.</p>", None
    if not form.get("client_id") or not form.get("client_secret"):
        return "<p>Paste both the client ID and the secret, then try again.</p>", None
    write_state(name, {"description": description, "client_id": form["client_id"], "client_secret": form["client_secret"]})
    state = secrets.token_urlsafe(16)
    pending_sign_ins[state] = name
    parameters = {"client_id": form["client_id"], "redirect_uri": callback_url(), "response_type": "code",
                  "scope": description.get("scopes", ""), "state": state, **description.get("authorize_parameters", {})}
    return None, f"{description['authorize_url']}?{urllib.parse.urlencode(parameters)}"


def finish_sign_in(parameters):
    name = pending_sign_ins.pop(parameters.get("state", ""), None)
    if name is None:
        return "<p>This sign-in expired or didn't start here. Scan the code again.</p>"
    if "code" not in parameters:
        return f"<p>The sign-in was refused: {html.escape(parameters.get('error', 'no reason given'))}.</p>"
    state = read_state(name)
    try:
        tokens = request_tokens(state, {"grant_type": "authorization_code", "code": parameters["code"], "redirect_uri": callback_url()})
    except Exception as error:
        logging.warning("%s: getting tokens failed: %s", name, error)
        return f"<p>Getting the token failed: {html.escape(str(error))}</p>"
    write_state(name, {**state, **tokens})
    logging.info("%s connected", name)
    return f"<h2>✓ {html.escape(state['description'].get('name', name))} is connected</h2><p>You can close this page.</p>"


def request_tokens(state, form):
    """Asks the service's token address for tokens; returns access_token, refresh_token, expires_at."""
    description = state["description"]
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    if description.get("client_authentication") == "basic":
        credentials = base64.b64encode(f"{state['client_id']}:{state['client_secret']}".encode()).decode()
        headers["Authorization"] = f"Basic {credentials}"
    else:
        form = {**form, "client_id": state["client_id"], "client_secret": state["client_secret"]}
    request = urllib.request.Request(description["token_url"], data=urllib.parse.urlencode(form).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=20) as response:
        answer = json.load(response)
    if "access_token" not in answer:
        raise RuntimeError(f"no access_token in the answer: {sorted(answer)}")
    tokens = {"access_token": answer["access_token"],
              "expires_at": answer.get("expires_at") or time.time() + answer.get("expires_in", 3600)}
    if answer.get("refresh_token"):
        tokens["refresh_token"] = answer["refresh_token"]
    return tokens


class DataProxy(BaseHTTPRequestHandler):
    def do_GET(self):
        path, _, query = self.path.partition("?")
        name, _, api_path = path.lstrip("/").partition("/")
        if name == "status":
            self.reply(200, "application/json", json.dumps(connection_statuses()).encode())
        elif name == "qr":
            self.reply_qr(api_path)
        elif not NAME.match(name) or read_state(name) is None:
            self.reply(404, "application/json", json.dumps({"error": f"{name} is not connected"}).encode())
        else:
            self.reply(*fetch_from_service(name, api_path, query))

    def reply_qr(self, name):
        if not NAME.match(name):
            self.reply(404, "application/json", b'{"error": "bad name"}')
            return
        address = f"HTTP://{lan_address()}:{PHONE_PORT}/C/{name.upper()}"
        code = segno.make(address, error="l", micro=False)
        modules = [[int(module) for module in row] for row in code.matrix]
        self.reply(200, "application/json", json.dumps({"address": address.lower(), "modules": modules,
                                                        "connected": connection_statuses().get(name) == "connected"}).encode())

    def reply(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *arguments):
        pass


def fetch_from_service(name, api_path, query):
    """GETs api_base/api_path with the key or token; returns (status, content type, body)."""
    state = read_state(name)
    description = state["description"]
    headers, url = {"Accept": "application/json"}, f"{description['api_base'].rstrip('/')}/{api_path}"
    if description["kind"] == "api_key":
        if description.get("key_query_parameter"):
            query = "&".join(part for part in (query, urllib.parse.urlencode({description["key_query_parameter"]: state["api_key"]})) if part)
        else:
            headers[description.get("key_header", "Authorization")] = description.get("key_format", "Bearer {key}").replace("{key}", state["api_key"])
    else:
        if "access_token" not in state:
            return 409, "application/json", json.dumps({"error": f"{name} is waiting for the sign-in on the phone"}).encode()
        headers["Authorization"] = f"Bearer {resolve_fresh_access_token(name)}"
    request = urllib.request.Request(f"{url}?{query}" if query else url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.headers.get("Content-Type", "application/json"), response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type", "text/plain"), error.read()


def resolve_fresh_access_token(name):
    with refresh_lock:
        state = read_state(name)
        if state.get("refresh_token") and state["expires_at"] < time.time() + 60:
            state = {**state, **request_tokens(state, {"grant_type": "refresh_token", "refresh_token": state["refresh_token"]})}
            write_state(name, state)
        return state["access_token"]


def connection_statuses():
    statuses = {}
    for file in sorted(os.listdir(STATE_DIRECTORY)):
        if not file.endswith(".json"):
            continue
        name = file[:-5]
        state = read_state(name)
        statuses[name] = "connected" if "api_key" in state or "access_token" in state else "waiting for the sign-in"
    return statuses


def read_description(name):
    """The description Claude wrote, or None when there is none or it is unusable."""
    if not NAME.match(name):
        return None
    try:
        description = json.load(open(f"{DESCRIPTIONS_DIRECTORY}/{name}.json"))
    except (OSError, ValueError):
        return None
    required = {"api_key": ["api_base"], "oauth2": ["api_base", "authorize_url", "token_url"]}.get(description.get("kind"))
    if required is None or any(not str(description.get(key, "")).startswith("https://") for key in required):
        return None
    return description


def read_state(name):
    try:
        return json.load(open(f"{STATE_DIRECTORY}/{name}.json"))
    except OSError:
        return None


def write_state(name, state):
    temporary = f"{STATE_DIRECTORY}/{name}.json.tmp"
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump(state, file)
    os.replace(temporary, f"{STATE_DIRECTORY}/{name}.json")


def callback_url():
    return f"http://{lan_address()}:{PHONE_PORT}/callback"


def lan_address():
    """This Pi's address on the home network (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 80))
        return probe.getsockname()[0]


if __name__ == "__main__":
    main()
