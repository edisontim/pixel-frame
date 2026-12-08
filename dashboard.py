"""The dashboard: pages for phones on the home network, at http://patrick.local.

Write words on screen; draw on it with a finger, live; show, shuffle, save and delete favorites,
with moving previews; see what Patrick did and what Claude cost.

A phone pairs once: it asks for a code, the screen shows it, and the person types what they see,
which proves they are in the room. The phone then keeps a cookie, of which only a hash is stored.
The screen draws the code itself, so Claude's scenes never see it.

With no Wi-Fi, Patrick is its own hotspot and the screen shows a QR code to join it. Every page
here is then the one to pick a Wi-Fi and type its password (wifi.py); once Patrick has joined
it, the dashboard is back.

A paired phone gets one page holding every tab. The # in the address picks the tab that shows,
so changing tabs asks Patrick nothing. One script (static/dashboard.js) sends the forms and reads
the page again behind the scenes; without it the forms still work as plain pages. The pages before
pairing run no script. docs/dashboard-ux.md says who the pages are for and where their look comes
from.

Runs as the user `dashboard`, with no keys. Screen changes go through quick_actions.py as
Claude's user, like the front desk's.
"""
import base64
import hashlib
import hmac
import html
import http.cookies
import io
import json
import logging
import os
import secrets
import socket
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

import history
import wifi
from connections import lan_address
from quick_actions import run_as_claude, slug
from scene_runner import FRAME_BYTES, HEIGHT, WIDTH

PORT = 80
STATE_DIRECTORY = "/var/lib/pixel-frame-dashboard"
PAIRING_CODE_FILE = "/run/pixel-frame-dashboard/pairing-code"
HISTORY_FILE = "/var/lib/pixel-frame-history/history.jsonl"
COOKIE = "patrick_phone"
PAIRING_CODE_SECONDS = 120  # as long as the screen shows it
# Wrong codes per hour, all phones together: a guesser gets 10 tries in a million an hour, and
# every code they ask for shows on the panel.
WRONG_CODES_PER_HOUR = 10
HISTORY_SHOWN = 50
TEXT_MAX_LENGTH = 200
PREVIEW_SECONDS = 60
# The frame's address on the home network, as phones type it.
FRAME_ADDRESS = f"{socket.gethostname().lower()}.local"
# How to ask the Wi-Fi fallback for the networks around, and to join one.
WIFI_COMMAND = ["/usr/bin/python3", os.path.join(os.path.dirname(os.path.abspath(__file__)), "wifi.py")]
WIFI_STATE_FILE = wifi.STATE_FILE
# The home-screen icon: the letter P in LED dots.
ICON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icon.png")
# The paired page's script. Its address carries its version, so a phone keeps it until it changes.
SCRIPT = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "dashboard.js"), "rb").read()
SCRIPT_VERSION = hashlib.sha256(SCRIPT).hexdigest()[:12]
# What a phone draws: every light of the screen, three bytes each (red, green, blue). The screen shows it
# while it is newer than the scene.
DRAWING_FILE = "/run/pixel-frame-dashboard/drawing"
DRAWING_COLORS = {"White": "#ffffff", "Red": "#ff3b30", "Orange": "#ff9500", "Yellow": "#ffd60a", "Green": "#34c759", "Cyan": "#32d2ff",
                  "Blue": "#0a84ff", "Purple": "#bf5af2", "Pink": "#ff6eb4", "Eraser": "#000000"}
# Listing the scenes takes half a second on the Pi: pages show the last list, and one this old is read again behind them.
SCENE_LIST_SECONDS = 4

pairing = {"code": None, "expires_at": 0.0, "wrong_code_times": []}
pairing_lock = threading.Lock()
phones_lock = threading.Lock()
# One preview renders at a time: each one runs a scene on the Pi. scene version -> webp, or None when it does not render
previews, preview_lock, rendering_ahead = {}, threading.Lock(), threading.Lock()
drawing_lock = threading.Lock()
# The favorites and what is on screen, as quick_actions.py last listed them; None when the screen doesn't answer.
scene_list, scene_list_lock = {"screen": None, "read_at": 0.0, "reading": False}, threading.Lock()
# A message for each phone's next page, after a form: phone id -> (text, whether it worked, the tab it is for).
messages = {}
# The tabs of a paired phone's page: what follows the # in the address -> (name in the navigation, its icon).
TABS = {"screen": ("Screen", "frame"), "draw": ("Draw", "pencil"), "favorites": ("Favorites", "heart"), "history": ("History", "history"), "phones": ("Phones", "phone")}


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    clear_pairing_code()
    # The first page finds the scene list and the previews ready.
    threading.Thread(target=read_scene_list, daemon=True).start()
    server = ThreadingHTTPServer(("", PORT), Dashboard)
    logging.info("dashboard on http://%s", FRAME_ADDRESS)
    server.serve_forever()


class Dashboard(BaseHTTPRequestHandler):
    # A phone keeps its connection for its next request; one that stays silent this long is closed.
    protocol_version = "HTTP/1.1"
    timeout = 30

    def do_GET(self):
        if wifi.needs_wifi_setup(WIFI_STATE_FILE):
            # Patrick is its own hotspot: whatever a phone asks for there, it gets the page to set the Wi-Fi up.
            self.reply_page(wifi_setup_page(read_wifi_networks()))
            return
        if not self.addressed_to_this_frame():
            return
        address = urllib.parse.urlsplit(self.path)
        path, query = address.path, {key: values[0] for key, values in urllib.parse.parse_qs(address.query).items()}
        phone = self.resolve_phone()
        if path == "/icon.png":
            self.reply(200, "image/png", open(ICON_FILE, "rb").read(), "public, max-age=86400")
        elif path == "/dashboard.js":
            self.reply(200, "text/javascript; charset=utf-8", SCRIPT, "public, max-age=31536000, immutable")
        elif path == "/" and phone:
            # The page the script reads to stay current leaves the message for the page a form comes back to.
            message, worked, tab = ("", True, "screen") if "refresh" in query else messages.pop(phone["id"], ("", True, "screen"))
            # Opening the dashboard plays the entrance; a form or a dialog coming back to it does not.
            arriving = urllib.parse.urlsplit(self.headers.get("Referer", "")).path != "/"
            self.reply_page(dashboard_page(query, phone, arriving, message, worked, tab), script=True)
        elif path == "/":
            self.reply_page(pairing_page(""))
        elif path.strip("/") in TABS:
            # Each tab was once a page of its own: home-screen icons made then still open theirs.
            self.redirect(f"/#{path.strip('/')}" if phone else "/")
        elif phone and path == "/preview/on-screen":
            self.reply_preview("")
        elif phone and path == "/preview/drawing":
            self.reply(200, "image/png", drawing_picture(read_drawing() or bytes(FRAME_BYTES)), "private, max-age=31536000, immutable")
        elif phone and path == "/drawing":
            # The canvas starts from what was drawn before.
            pixels = read_drawing()
            self.reply(200 if pixels else 204, "application/octet-stream" if pixels else None, pixels or b"", "no-store")
        elif phone and path.startswith("/preview/favorite/"):
            self.reply_preview(path.removeprefix("/preview/favorite/"))
        else:
            self.send_error(404)

    def do_POST(self):
        setting_up_wifi = wifi.needs_wifi_setup(WIFI_STATE_FILE)
        # On Patrick's own hotspot every name leads here, so the name is not checked there.
        if not setting_up_wifi and not self.addressed_to_this_frame():
            return
        # Other sites' forms carry no cookie (SameSite=Strict); this refuses them outright.
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
            self.send_error(403)
            return
        length = self.headers.get("Content-Length", "0")
        if not length.isdecimal() or int(length) > 10_000:
            # What was sent stays unread, so the connection cannot serve another request: send_error closes it.
            self.send_error(413)
            return
        body, path, phone = self.rfile.read(int(length)), self.path, self.resolve_phone()
        # A drawing is the screen's lights, not a form.
        form = {} if path == "/draw" else {key: values[0] for key, values in urllib.parse.parse_qs(body.decode(errors="replace")).items()}
        if setting_up_wifi:
            self.join_wifi(form) if path == "/wifi" else self.redirect("/")
        elif path == "/pair/show":
            message, shown = show_pairing_code()
            self.reply_page(pairing_page(message, shown, code_showing=shown))
        elif path == "/pair":
            token, error = pair(form.get("code", ""), self.headers.get("User-Agent", ""))
            if token:
                self.redirect("/", f"{COOKIE}={token}; Max-Age=315360000; Path=/; HttpOnly; SameSite=Strict")
            else:
                self.reply_page(pairing_page(error, False, code_showing=True))
        elif not phone:
            self.redirect("/")
        elif path == "/draw":
            self.reply(204 if keep_drawing(body, phone) else 400, None, b"", "no-store")
        else:
            message, tab, worked = run_form(path, form, phone)
            messages[phone["id"]] = (message, worked, tab)
            self.redirect(f"/#{tab}")

    def join_wifi(self, form):
        name, password, networks = form.get("ssid", ""), form.get("password", ""), read_wifi_networks()
        needs_password = {network["ssid"] for network in networks if network.get("security") == "encrypted"}
        if not name:
            problem = "Pick a network."
        elif password and not 8 <= len(password) <= 64:
            problem = "A Wi-Fi password has at least 8 characters."
        elif not password and name in needs_password:
            problem = f"{name} needs its password."
        else:
            self.reply_page(wifi_joining_page(name))
            # The answer goes out first: joining takes the hotspot down, and this phone's connection with it.
            threading.Timer(1, join_wifi_network, (name, password)).start()
            return
        self.reply_page(wifi_setup_page(networks, problem, name))

    def addressed_to_this_frame(self):
        """Refuses requests to any other name: a web page could point its own name at this Pi."""
        host = self.headers.get("Host", "").lower()
        names = {FRAME_ADDRESS, FRAME_ADDRESS.removesuffix(".local"), lan_address(), "localhost", "127.0.0.1"}
        if host.rsplit(":", 1)[0] in names:
            return True
        self.send_error(421)
        return False

    def resolve_phone(self):
        """The paired phone this request comes from, or None."""
        try:
            cookie = http.cookies.SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except http.cookies.CookieError:
            return None
        if not cookie or not cookie.value:
            return None
        digest = hashlib.sha256(cookie.value.encode()).hexdigest()
        return next((phone for phone in read_phones() if hmac.compare_digest(phone["token_sha256"], digest)), None)

    def reply_preview(self, name):
        webp = resolve_preview(name)
        if webp is None:
            self.send_error(404)
            return
        # The address carries the scene's version, so a changed scene gets a new one.
        self.reply(200, "image/webp", webp, "private, max-age=31536000, immutable")

    def reply_page(self, document, script=False):
        body = document.encode()
        policy = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        if script:
            policy += "; script-src 'self'; connect-src 'self'"
        # "no-referrer" would make browsers send "Origin: null" with forms, which the check above refuses.
        headers = {"ETag": f'"{hashlib.sha256(body).hexdigest()[:16]}"', "Content-Security-Policy": policy, "Referrer-Policy": "same-origin"}
        # The script names the page it has: when nothing changed, it gets no page back.
        if self.headers.get("If-None-Match") == headers["ETag"]:
            self.reply(304, None, b"", "no-store", headers)
        else:
            self.reply(200, "text/html; charset=utf-8", body, "no-store", headers)

    def redirect(self, location, cookie=None):
        self.reply(303, None, b"", "no-store", {"Location": location, **({"Set-Cookie": cookie} if cookie else {})})

    def reply(self, status, content_type, body, cache_control, headers={}):
        """Every answer says its length, so the phone can keep the connection for its next request."""
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        if status != 304:
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *arguments):
        pass


def run_form(path, form, phone):
    """Runs a form from a paired phone; returns (message, the tab to show next, whether it worked)."""
    if path == "/phones/forget":
        return forget_phone(form.get("id", ""), phone), "phones", True
    if path == "/draw/stop":
        remove_drawing()
        return "Back to the scene.", "draw", True
    name = form.get("name", "")
    # Each action goes back to the tab its button is on; Shuffle is on two.
    actions = {"/text": (["text", form.get("text", "").strip()[:TEXT_MAX_LENGTH]], "screen"), "/save": (["save"], "screen"),
               "/shuffle": (["shuffle"], "favorites" if form.get("tab") == "favorites" else "screen"),
               "/show": (["show", name], "favorites"), "/delete": (["delete", name], "favorites")}
    if path not in actions:
        return "Unknown action.", "screen", False
    arguments, tab = actions[path]
    try:
        # The action answers with the list it leaves, so the page that follows has nothing to ask.
        answer = run_as_claude("with-list", *arguments)
    except Exception as error:
        logging.warning("%s failed: %s", arguments[0], error)
        return "Patrick couldn't do that.", tab, False
    result = answer["result"]
    keep_scene_list(answer["screen"])
    if "error" in result:
        return f"Patrick couldn't do that: {result['error']}.", tab, False
    logging.info("%s: %s %s", phone["name"], arguments[0], json.dumps(result))
    history.record(HISTORY_FILE, source="phone", by="phone", phone=phone["name"], action=arguments[0], result=result)
    return f"{history.describe_quick_action(result)}.", tab, True


# Scenes: the list of them, and their previews


def read_scene_list():
    """The favorites and what is on screen, or None when Patrick's screen doesn't answer.

    A page gets the last list at once; one older than SCENE_LIST_SECONDS is read again behind the page.
    """
    with scene_list_lock:
        known = scene_list["screen"]
        read_now = time.time() - scene_list["read_at"] > SCENE_LIST_SECONDS and not scene_list["reading"]
        scene_list["reading"] = scene_list["reading"] or read_now
    if read_now and known is None:
        # Nothing to show meanwhile: the page waits for the list.
        list_scenes()
        return scene_list["screen"]
    if read_now:
        threading.Thread(target=list_scenes, daemon=True).start()
    return known


def list_scenes():
    """Asks quick_actions.py for the favorites and what is on screen, and keeps the answer."""
    try:
        keep_scene_list(run_as_claude("list"))
    except Exception as error:
        logging.warning("listing scenes failed: %s", error)
        keep_scene_list(None)


def keep_scene_list(screen):
    with scene_list_lock:
        scene_list.update(screen=screen, read_at=time.time(), reading=False)
    if screen:
        threading.Thread(target=render_previews_ahead, daemon=True).start()


def scene_version(screen, name):
    """The version of a favorite's scene, or of the scene on screen for ""; None when there is none."""
    return (screen["versions"].get(name) if name else screen["on_screen_version"]) if screen else None


def resolve_preview(name):
    """The WebP of a favorite, or of what is on screen for "", rendered once per version of its scene."""
    version = scene_version(scene_list["screen"], name)
    if version is None:
        return None
    with preview_lock:
        if version not in previews:
            try:
                result = run_as_claude("preview", *([name] if name else []), timeout=PREVIEW_SECONDS)
            except Exception as error:
                logging.warning("preview of %s failed: %s", name or "the screen", error)
                result = {}
            # A scene that does not render is not tried again until it changes.
            previews[version] = base64.b64decode(result["webp"]) if "webp" in result else None
        return previews[version]


def render_previews_ahead():
    """Renders the previews a page is about to ask for, what is on screen first, and drops those of scenes that are gone."""
    if not rendering_ahead.acquire(blocking=False):
        return
    try:
        screen = scene_list["screen"] or {"favorites": []}
        for name in ["", *screen["favorites"]]:
            resolve_preview(name)
        screen = scene_list["screen"]
        with preview_lock:
            for version in set(previews) - {scene_version(screen, name) for name in ["", *screen["favorites"]]} if screen else ():
                del previews[version]
    finally:
        rendering_ahead.release()


# Drawing


def keep_drawing(pixels, phone):
    """Puts what a phone drew on the screen; False when it is not every light of the screen."""
    if len(pixels) != FRAME_BYTES:
        return False
    if not drawing_on_screen():
        logging.info("%s draws", phone["name"])
        history.record(HISTORY_FILE, source="phone", by="phone", phone=phone["name"], did="Drew on Patrick")
    with drawing_lock:
        write_private_file(DRAWING_FILE, pixels)
    return True


def read_drawing():
    """The lights a phone drew last, or None."""
    try:
        pixels = open(DRAWING_FILE, "rb").read()
    except OSError:
        return None
    return pixels if len(pixels) == FRAME_BYTES else None


def remove_drawing():
    try:
        os.remove(DRAWING_FILE)
    except FileNotFoundError:
        pass


def drawing_on_screen():
    """Whether the screen shows a phone's drawing: it does while the drawing is newer than the scene."""
    try:
        return os.path.getmtime(DRAWING_FILE) > ((scene_list["screen"] or {}).get("on_screen_changed_at") or 0)
    except OSError:
        return False


def drawing_picture(pixels):
    picture = io.BytesIO()
    Image.frombytes("RGB", (WIDTH, HEIGHT), pixels).save(picture, "PNG")
    return picture.getvalue()


# Wi-Fi


def run_wifi_command(action, request=None):
    """Asks the Wi-Fi fallback through wifi.py. What it needs goes on standard input, never in the command line."""
    answer = subprocess.run(WIFI_COMMAND + [action], input=json.dumps(request) if request else None, capture_output=True, text=True,
                            timeout=30, check=True)
    return json.loads(answer.stdout) if answer.stdout.strip() else None


def read_wifi_networks():
    """The Wi-Fi networks around, strongest first: [{"ssid", "strength", "security"}]."""
    try:
        networks = run_wifi_command("networks")
    except Exception as error:
        logging.warning("listing the Wi-Fi networks failed: %s", type(error).__name__)
        return []
    return sorted((network for network in networks if network.get("ssid")), key=lambda network: -float(network.get("strength") or 0))


def join_wifi_network(name, password):
    try:
        run_wifi_command("connect", {"ssid": name, "password": password})
        logging.info("joining the Wi-Fi %s", name)
    except Exception as error:
        # Only the kind of error: its text could carry what was typed.
        logging.warning("joining the Wi-Fi failed: %s", type(error).__name__)


# Pairing


def show_pairing_code():
    """Puts a new code on the screen; returns (what the page says, whether a code is showing)."""
    with pairing_lock:
        if too_many_wrong_codes():
            return "Too many wrong codes. Try again in an hour.", False
        pairing.update(code=f"{secrets.randbelow(10 ** 6):06d}", expires_at=time.time() + PAIRING_CODE_SECONDS)
        write_private_file(PAIRING_CODE_FILE, pairing["code"])
    logging.info("pairing code on screen")
    return "Patrick shows a code for 2 minutes.", True


def pair(code, user_agent):
    """Returns (cookie token, None) for the right code, else (None, what went wrong)."""
    with pairing_lock:
        if too_many_wrong_codes():
            return None, "Too many wrong codes. Try again in an hour."
        if not pairing["code"] or time.time() > pairing["expires_at"]:
            return None, "No code is showing. Ask for a new one."
        if not hmac.compare_digest(code.strip().encode(), pairing["code"].encode()):
            pairing["wrong_code_times"].append(time.time())
            logging.warning("wrong pairing code")
            return None, "That's not the code on the screen."
        clear_pairing_code()
    token = secrets.token_urlsafe(32)
    phone = {"id": secrets.token_hex(4), "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
             "name": device_name(user_agent), "paired_at": time.time()}
    with phones_lock:
        write_phones(read_phones() + [phone])
    logging.info("paired %s", phone["name"])
    history.record(HISTORY_FILE, source="phone", by="phone", phone=phone["name"], did=f"Paired {phone['name']}")
    return token, None


def too_many_wrong_codes():
    hour_ago = time.time() - 3600
    pairing["wrong_code_times"] = [moment for moment in pairing["wrong_code_times"] if moment > hour_ago]
    if len(pairing["wrong_code_times"]) < WRONG_CODES_PER_HOUR:
        return False
    clear_pairing_code()
    return True


def clear_pairing_code():
    pairing.update(code=None, expires_at=0.0)
    try:
        os.remove(PAIRING_CODE_FILE)
    except FileNotFoundError:
        pass


def forget_phone(phone_id, by_phone):
    with phones_lock:
        phones = read_phones()
        forgotten = [phone for phone in phones if phone["id"] == phone_id]
        if not forgotten:
            return "That phone was already forgotten."
        write_phones([phone for phone in phones if phone["id"] != phone_id])
    logging.info("%s forgot %s", by_phone["name"], forgotten[0]["name"])
    history.record(HISTORY_FILE, source="phone", by="phone", phone=by_phone["name"], did=f"Forgot {forgotten[0]['name']}")
    return f"Forgot {forgotten[0]['name']}."


def device_name(user_agent):
    for marker, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"), ("Macintosh", "Mac"), ("Windows", "Windows computer")):
        if marker in user_agent:
            return name
    return "Browser"


def read_phones():
    try:
        return json.load(open(f"{STATE_DIRECTORY}/phones.json"))
    except (OSError, ValueError):
        return []


def write_phones(phones):
    write_private_file(f"{STATE_DIRECTORY}/phones.json", json.dumps(phones))


def write_private_file(path, content):
    """Replaces the file in one step, readable by this user only."""
    temporary = f"{path}.tmp"
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb" if isinstance(content, bytes) else "w") as file:
        file.write(content)
    os.replace(temporary, path)


# Pages. docs/dashboard-ux.md says who they are for and where their look comes from.


def document(title, body, arriving=True, script=False):
    """A whole page. Arriving from elsewhere plays the entrance; a form coming back to its own page does not."""
    script_tag = f'<script src="/dashboard.js?v={SCRIPT_VERSION}" defer></script>' if script else ""
    return f"""{HEAD}<title>{html.escape(title)}</title><style>{STYLE}</style>{script_tag}</head>
<body{' class="arriving"' if arriving else ''}>{body}</body></html>"""


def icon(name, kind=""):
    return f'<svg{f' class="{kind}"' if kind else ""} viewBox="0 -960 960 960" aria-hidden="true"><path d="{ICONS[name]}"/></svg>'


def form(action, content, **hidden_fields):
    fields = "".join(f'<input type="hidden" name="{name}" value="{html.escape(value)}">' for name, value in hidden_fields.items())
    return f'<form method="post" action="{action}">{fields}{content}</form>'


def preview(address=None, version=None, led_grid=False):
    """A scene's moving preview on a dark screen, which shimmers until the picture arrives; with none it stays dark."""
    grid = '<span class="led-grid"></span>' if led_grid else ""
    if not version:
        return f'<div class="screen-well off">{grid}</div>'
    return f'<div class="screen-well"><img src="/preview/{html.escape(address)}?v={html.escape(version)}" alt="">{grid}</div>'


def pretty_name(name, entries):
    """dragon -> Dragon. A text scene gets its words back, from the history."""
    if name.startswith("text-"):
        for entry in reversed(entries):
            words = entry["result"].get("shown_text") if isinstance(entry.get("result"), dict) else None
            if words and f"text-{slug(words)}" == name:
                return f"“{words}”"
    return name.replace("-", " ").capitalize()


def page_header(label, title, action=""):
    return f'<header class="page-header"><div><p class="label-mono">{label}</p><h1>{title}</h1></div>{action}</header>'


def empty_state(icon_name, title, text):
    return f'<div class="empty">{icon(icon_name)}<h2>{title}</h2><p>{text}</p></div>'


def dialog(title, text, page_behind, confirm_form):
    """A dialog over the dimmed page: Cancel goes back to the page, the form confirms."""
    return f"""<div class="scrim"><a class="dismiss" href="{page_behind}" tabindex="-1" aria-hidden="true"></a>
<section class="dialog" role="dialog" aria-modal="true" aria-labelledby="dialog-title" aria-describedby="dialog-text">
<h2 id="dialog-title">{title}</h2><p id="dialog-text">{text}</p>
<div class="actions"><a class="button ghost" href="{page_behind}" autofocus>Cancel</a>{confirm_form}</div></section></div>"""


def wifi_setup_page(networks, problem="", chosen=""):
    """The only page while Patrick has no Wi-Fi: pick a network, type its password."""
    rows = []
    for network in networks:
        name, bars = html.escape(network["ssid"]), min(4, int(float(network.get("strength") or 0)) // 25 + 1)
        rows.append(f"""<label class="list-item network"><span class="signal bars-{bars}" role="img" aria-label="Signal {bars} of 4"><i></i><i></i><i></i><i></i></span>
<span class="item-text label">{name}</span>{'' if network.get("security") == "encrypted" else '<span class="trailing">Open</span>'}
<input type="radio" name="ssid" value="{name}" required{' checked' if network["ssid"] == chosen else ''}></label>""")
    if rows:
        error = " error" if problem else ""
        # The password shows as it is typed: a long one typed blind fails, and each failure costs a new scan of the QR code.
        steps = f"""<form method="post" action="/wifi"><div class="list" role="radiogroup" aria-label="Wi-Fi networks">{"".join(rows)}</div>
<div class="field"><label class="label-mono" for="password">Its password</label>
<input class="text-input{error}" id="password" name="password" maxlength="64" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false"></div>
<p class="caption{error}" role="{'alert' if problem else 'status'}">{html.escape(problem) or "Leave it empty for a network marked Open."}</p>
<button class="button">Connect Patrick</button></form>
<a class="button ghost" href="/">Look for networks again</a>"""
    else:
        steps = empty_state("error", "No Wi-Fi network found", "Move Patrick closer to your router, then look again.") + '<a class="button" href="/">Look again</a>'
    return document("Connect Patrick to Wi-Fi", f"""<main class="setup"><p class="device-name"><span class="status-dot off"></span>Patrick</p>
<p class="label-mono">No Wi-Fi</p><h1>Connect Patrick to Wi-Fi.</h1>
<p class="lead">Pick your network. Patrick joins it, and from then on the dashboard is at {html.escape(FRAME_ADDRESS)}.</p>
{steps}</main>""", arriving=not problem)


def wifi_joining_page(name):
    return document("Joining the Wi-Fi", f"""<main class="setup"><p class="device-name"><span class="status-dot off"></span>Patrick</p>
<p class="label-mono">Joining</p><h1>Joining {html.escape(name)}.</h1>
<p class="lead">Your phone leaves {wifi.SETUP_NETWORK} now. Join your own Wi-Fi again, then open {html.escape(FRAME_ADDRESS)}.</p>
<a class="button" href="http://{html.escape(FRAME_ADDRESS)}/">Open {html.escape(FRAME_ADDRESS)}</a>
<p class="caption">If the QR code comes back on Patrick's screen, the password was wrong: scan it and try again.</p></main>""")


def pairing_page(message, worked=True, code_showing=False):
    """The only page before pairing. A page that reports an error does not replay the entrance."""
    error = "" if worked else " error"
    if code_showing:
        steps = f"""<form method="post" action="/pair"><div class="field"><label class="label-mono" for="code">Code on Patrick's screen</label>
<input class="text-input code-input{error}" id="code" name="code" inputmode="numeric" pattern="[0-9]*" autocomplete="one-time-code" maxlength="6" placeholder="000000" required autofocus></div>
<p class="caption{error}" role="{'status' if worked else 'alert'}">{html.escape(message)}</p>
<button class="button">Pair this phone</button></form>
{form("/pair/show", '<button class="button ghost">Show a new code</button>')}"""
    else:
        alert = f'<p class="caption error" role="alert">{html.escape(message)}</p>' if message else ""
        steps = alert + form("/pair/show", '<button class="button">Show code on Patrick</button>')
    # The frame, drawn: where to look for the code. The code itself is only ever on the real screen.
    return document("Pair this phone", f"""<main class="setup"><p class="device-name"><span class="status-dot"></span>Patrick</p>
<div class="case-shell" aria-hidden="true"><div class="screen-well off pairing-code{' showing' if code_showing and worked else ''}">
<span>PAIR PHONE</span><span>● ● ● ● ● ●</span><span class="led-grid"></span></div></div>
<p class="label-mono">Once per phone</p><h1>Pair this phone.</h1>
<p class="lead">Patrick shows a code on its screen. Type it here once, and this phone can control Patrick.</p>
{steps}</main>""", arriving=worked)


def dashboard_page(query, phone, arriving, message, worked, tab):
    """The one page of a paired phone: every tab in it, and the dialog a link asked for over it."""
    entries, screen = history.read_recent(HISTORY_FILE), read_scene_list()
    silent = empty_state("error", "Patrick's screen doesn't answer", "Check that Patrick is on.")
    if screen and drawing_on_screen():
        screen = {**screen, "on_screen": "drawing"}
    contents = {"screen": screen_tab(screen, entries) if screen else silent, "draw": draw_tab(), "favorites": favorites_tab(screen, entries) if screen else silent,
                "history": history_tab(entries), "phones": phones_tab(phone)}
    over = (delete_dialog(query.get("delete"), screen, entries) if screen else "") or forget_dialog(query.get("forget"), phone)
    # Each name carries both its icons; the styles fill the one of the tab that shows, and slide the pill behind it.
    links = "".join(f'<a href="#{name}">{icon(icon_name, "outline")}{icon(f"{icon_name}-filled", "filled")}{label}</a>'
                    for name, (label, icon_name) in TABS.items())
    sections = "".join(f'<section class="tab" id="{name}">{contents[name]}</section>' for name in TABS)
    # Dismiss asks for the page again: a link to the tab that already shows would do nothing.
    snackbar = f"""<div class="snackbar" role="{'status' if worked else 'alert'}"><p>{html.escape(message)}</p>
<a class="icon-button" href="/?dismiss#{tab}" aria-label="Dismiss">{icon("close")}</a></div>""" if message else ""
    return document("Patrick", f"""<div class="app"{' inert' if over else ''}>
<header class="topbar"><div><p class="device-name"><span class="status-dot{'' if screen else ' off'}"></span>Patrick</p>
<p class="device-host">{html.escape(FRAME_ADDRESS)} · 64×32 LED</p></div></header>
<nav class="navigation" aria-label="Main"><span class="pill"></span>{links}</nav>
<main>{sections}</main>{snackbar}</div>{over}""", arriving, script=True)


def screen_tab(screen, entries):
    on_screen, save, picture = screen["on_screen"], "", preview("on-screen", screen["on_screen_version"], led_grid=True)
    if on_screen == "drawing":
        name, status = "A drawing", "Drawn on a phone"
        picture = preview("drawing", hashlib.sha256(read_drawing() or b"").hexdigest()[:12], led_grid=True)
    elif on_screen == "shuffle":
        name, status = "Shuffle", "A random favorite every 30 minutes"
    elif on_screen is None:
        name, status = "A scene with no name", "Say “Hey Patrick, save this as…” to keep it"
    else:
        name = pretty_name(on_screen["name"], entries)
        status = "In your favorites" if on_screen["saved"] else "Not in your favorites"
        if not on_screen["saved"]:
            save = form("/save", f'<button class="chip">{icon("heart")}Save</button>')
    return f"""<h1 class="for-screen-readers">Screen</h1><div class="panes">
<section class="card" aria-labelledby="on-screen"><div class="case-shell">{picture}</div>
<div class="between"><div><p class="label-mono" id="on-screen">On screen now</p><h2 class="headline">{html.escape(name)}</h2>
<p class="caption">{status}</p></div>
<div class="actions">{save}{form("/shuffle", f'<button class="chip">{icon("shuffle")}Shuffle</button>')}</div></div></section>
<form class="card" method="post" action="/text" aria-labelledby="write">
<div class="between"><h2 class="card-title" id="write"><label for="text">Write on Patrick</label></h2>
<span class="label-mono">Up to {TEXT_MAX_LENGTH} characters</span></div>
<textarea class="text-input" id="text" name="text" maxlength="{TEXT_MAX_LENGTH}" rows="2" placeholder="Dinner's ready" required></textarea>
<p class="caption">Two short lines stay still. Longer text rolls up.</p>
<button class="button">{icon("send")}Show on Patrick</button></form></div>"""


def draw_tab():
    """The screen's lights as a canvas. The script sends them to Patrick at every stroke, so this tab needs it."""
    swatches = "".join(f'<input class="swatch" type="radio" name="color" value="{color}" aria-label="{name}" style="--swatch: {color}"{"" if place else " checked"}>'
                       for place, (name, color) in enumerate(DRAWING_COLORS.items()))
    stop = form("/draw/stop", f'<button class="chip">{icon("frame")}Back to scene</button>')
    return f"""{page_header("Live on Patrick", "Draw", stop)}
<div class="card"><div class="case-shell"><div class="screen-well off">
<canvas width="{WIDTH}" height="{HEIGHT}" role="img" aria-label="Patrick's screen, to draw on"></canvas><span class="led-grid"></span></div></div>
<div class="swatches" role="radiogroup" aria-label="Color">{swatches}</div>
<div class="between"><p class="caption">Draw with a finger. Patrick shows it as you go.</p>
<div class="actions"><label class="chip">{icon("image")}Photo<input class="for-screen-readers" type="file" accept="image/*"></label>
<button class="chip" type="button" data-clear>{icon("bin")}Clear</button></div></div></div>"""


def favorites_tab(screen, entries):
    favorites = screen["favorites"]
    if not favorites:
        return page_header("No saved scenes", "Favorites") + empty_state(
            "heart", "No favorites yet", "Say “Hey Patrick, save this”, or tap Save on the Screen tab.")
    on_name = screen["on_screen"]["name"] if isinstance(screen["on_screen"], dict) else None
    cards = []
    for favorite in favorites:
        pretty = html.escape(pretty_name(favorite, entries))
        if favorite == on_name:
            action = '<p class="badge"><span class="led"></span>On screen</p>'
        else:
            action = form("/show", '<button class="chip">Show</button>', name=favorite)
        cards.append(f"""<li class="card favorite{' on' if favorite == on_name else ''}">{preview(f"favorite/{favorite}", screen["versions"].get(favorite))}
<h2 class="name">{pretty}</h2>
<div class="between">{action}<a class="icon-button" href="/?delete={urllib.parse.quote(favorite)}#favorites" aria-label="Delete {pretty}">{icon("bin")}</a></div>
</li>""")
    shuffle = form("/shuffle", f'<button class="chip">{icon("shuffle")}Shuffle</button>', tab="favorites")
    return f"""{page_header(f"{len(favorites)} saved scene{'' if len(favorites) == 1 else 's'}", "Favorites", shuffle)}
<ul class="grid">{"".join(cards)}</ul>"""


def delete_dialog(name, screen, entries):
    if name not in screen["favorites"]:
        return ""
    return dialog(f"Delete {html.escape(pretty_name(name, entries))}?", "It will no longer be in your favorites or in shuffle.",
                  "/#favorites", form("/delete", '<button class="button">Delete</button>', name=name))


def history_tab(entries):
    if not entries:
        return page_header("What Patrick did", "History") + empty_state(
            "history", "Nothing yet", "Say “Hey Patrick”, or write a message on the Screen tab.")
    # Claude's cost comes as its conversation's total so far: each request costs the difference.
    session_totals, month, month_cents, month_requests = {}, time.strftime("%Y-%m"), 0, 0
    for entry in entries:
        this_month = time.strftime("%Y-%m", time.localtime(entry.get("time", 0))) == month
        month_requests += this_month and bool(entry.get("said"))
        if "session_cost_cents" in entry:
            entry["cost_cents"] = entry["session_cost_cents"] - session_totals.get(entry.get("session_id"), 0)
            session_totals[entry.get("session_id")] = entry["session_cost_cents"]
            month_cents += entry["cost_cents"] if this_month else 0
    days = []  # newest first: (day, its rows)
    for entry in reversed(entries[-HISTORY_SHOWN:]):
        moment = time.localtime(entry.get("time", 0))
        if not days or days[-1][0] != day_name(moment):
            days.append((day_name(moment), []))
        failed = "error" in entry
        if failed:
            did = f"Failed: {entry['error']}"
        elif "reply" in entry:
            did = entry["reply"] or "Claude answered"
        elif "result" in entry:
            did = history.describe_quick_action(entry["result"])
        else:
            did = entry.get("did", "")
        said = entry.get("said")
        label, supporting = (f"“{said}”", did) if said else (did, f"From {entry.get('phone', 'a phone')}")
        leading = "error" if failed else "microphone" if entry.get("source") == "voice" else "phone"
        cost = f'<br>${entry["cost_cents"] / 100:.2f}' if "cost_cents" in entry else ""
        days[-1][1].append(f"""<li class="list-item{' failed' if failed else ''}">{icon(leading)}
<div class="item-text"><p class="label">{html.escape(label)}</p><p class="supporting">{html.escape(supporting)}</p></div>
<p class="trailing"><time>{time.strftime("%H:%M", moment)}</time>{cost}</p></li>""")
    groups = "".join(f'<section class="day"><h2 class="label-mono">{day}</h2><ol class="list">{"".join(rows)}</ol></section>' for day, rows in days)
    return f"""{page_header("What Patrick did", "History")}
<dl class="stats"><div class="stat"><dt class="label-mono">Claude this month</dt><dd>${month_cents / 100:.2f}</dd></div>
<div class="stat"><dt class="label-mono">Spoken requests</dt><dd>{month_requests}</dd></div></dl>{groups}"""


def day_name(moment):
    days_ago = (time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1)) - time.mktime(moment[:3] + (0, 0, 0, 0, 0, -1))) // 86400
    return {0: "Today", 1: "Yesterday"}.get(days_ago, f"{time.strftime('%A', moment)} {moment.tm_mday} {time.strftime('%B', moment)}")


def phones_tab(this_phone):
    rows = []
    for phone in read_phones():
        name, paired = html.escape(phone["name"]), time.strftime("%d %B %Y", time.localtime(phone["paired_at"])).lstrip("0")
        leading = "tablet" if phone["name"] == "iPad" else "phone" if "phone" in phone["name"].lower() else "computer"
        rows.append(f"""<li class="list-item">{icon(leading)}<div class="item-text"><p class="label">{'This ' if phone["id"] == this_phone["id"] else ''}{name}</p>
<p class="supporting">Paired {paired}</p></div>
<a class="chip" href="/?forget={html.escape(phone["id"])}#phones" aria-label="Forget {name}">Forget</a></li>""")
    return f"""{page_header("Who can control Patrick", "Phones")}<ul class="list">{"".join(rows)}</ul>
<p class="caption note">To pair another phone, open this address on it and type the code Patrick shows.</p>"""


def forget_dialog(phone_id, this_phone):
    phone = next((phone for phone in read_phones() if phone["id"] == phone_id), None)
    if phone is None:
        return ""
    whose = "This phone" if phone["id"] == this_phone["id"] else "It"
    return dialog(f"Forget {html.escape(phone['name'])}?", f"{whose} will need the code on Patrick's screen to pair again.",
                  "/#phones", form("/phones/forget", '<button class="button">Forget</button>', id=phone["id"]))


# Material Symbols (Apache 2.0, fonts.google.com/icons), outlined; "-filled" marks the page the navigation is on.
ICONS = {
    "frame": "M160-80q-33 0-56.5-23.5T80-160v-480q0-33 23.5-56.5T160-720h160l160-160 160 160h160q33 0 56.5 23.5T880-640v480q0 33-23.5 56.5T800-80H160Zm0-80h640v-480H160v480Zm80-80h480L570-440 450-280l-90-120-120 160Zm502.5-217.5Q760-475 760-500t-17.5-42.5Q725-560 700-560t-42.5 17.5Q640-525 640-500t17.5 42.5Q675-440 700-440t42.5-17.5ZM404-720h152l-76-76-76 76ZM160-160v-480 480Z",
    "frame-filled": "M160-80q-33 0-56.5-23.5T80-160v-480q0-33 23.5-56.5T160-720h160l160-160 160 160h160q33 0 56.5 23.5T880-640v480q0 33-23.5 56.5T800-80H160Zm80-160h480L570-440 450-280l-90-120-120 160Zm502.5-217.5Q760-475 760-500t-17.5-42.5Q725-560 700-560t-42.5 17.5Q640-525 640-500t17.5 42.5Q675-440 700-440t42.5-17.5ZM404-720h152l-76-76-76 76Z",
    "heart": "m480-120-58-52q-101-91-167-157T150-447.5Q111-500 95.5-544T80-634q0-94 63-157t157-63q52 0 99 22t81 62q34-40 81-62t99-22q94 0 157 63t63 157q0 46-15.5 90T810-447.5Q771-395 705-329T538-172l-58 52Zm0-108q96-86 158-147.5t98-107q36-45.5 50-81t14-70.5q0-60-40-100t-100-40q-47 0-87 26.5T518-680h-76q-15-41-55-67.5T300-774q-60 0-100 40t-40 100q0 35 14 70.5t50 81q36 45.5 98 107T480-228Zm0-273Z",
    "heart-filled": "m480-120-58-52q-101-91-167-157T150-447.5Q111-500 95.5-544T80-634q0-94 63-157t157-63q52 0 99 22t81 62q34-40 81-62t99-22q94 0 157 63t63 157q0 46-15.5 90T810-447.5Q771-395 705-329T538-172l-58 52Z",
    "history": "M480-120q-138 0-240.5-91.5T122-440h82q14 104 92.5 172T480-200q117 0 198.5-81.5T760-480q0-117-81.5-198.5T480-760q-69 0-129 32t-101 88h110v80H120v-240h80v94q51-64 124.5-99T480-840q75 0 140.5 28.5t114 77q48.5 48.5 77 114T840-480q0 75-28.5 140.5t-77 114q-48.5 48.5-114 77T480-120Zm112-192L440-464v-216h80v184l128 128-56 56Z",
    "history-filled": "M478-86q-152 0-264.5-101T87-440h127q15 99 89.5 163.5T478-212q112 0 190-78t78-190q0-112-78-190t-190-78q-57 0-109 23.5T279-657h82v97H94v-265h95v79q56-62 130.5-95T478-874q81 0 153 31t125.5 84.5Q810-705 841-633t31 153q0 81-31 153t-84.5 125.5Q703-148 631-117T478-86Zm107-218L433-456v-224h95v184l125 124-68 68Z",
    "phone": "M280-40q-33 0-56.5-23.5T200-120v-720q0-33 23.5-56.5T280-920h400q33 0 56.5 23.5T760-840v124q18 7 29 22t11 34v80q0 19-11 34t-29 22v404q0 33-23.5 56.5T680-40H280Zm0-80h400v-720H280v720Zm0 0v-720 720Zm228.5-611.5Q520-743 520-760t-11.5-28.5Q497-800 480-800t-28.5 11.5Q440-777 440-760t11.5 28.5Q463-720 480-720t28.5-11.5Z",
    "phone-filled": "M280-40q-33 0-56.5-23.5T200-120v-720q0-33 23.5-56.5T280-920h400q33 0 56.5 23.5T760-840v124q18 7 29 22t11 34v80q0 19-11 34t-29 22v404q0 33-23.5 56.5T680-40H280Zm228.5-691.5Q520-743 520-760t-11.5-28.5Q497-800 480-800t-28.5 11.5Q440-777 440-760t11.5 28.5Q463-720 480-720t28.5-11.5Z",
    "pencil": "M200-200h57l391-391-57-57-391 391v57Zm-80 80v-170l528-527q12-11 26.5-17t30.5-6q16 0 31 6t26 18l55 56q12 11 17.5 26t5.5 30q0 16-5.5 30.5T817-647L290-120H120Zm640-584-56-56 56 56Zm-141 85-28-29 57 57-29-28Z",
    "pencil-filled": "M120-120v-170l528-527q12-11 26.5-17t30.5-6q16 0 31 6t26 18l55 56q12 11 17.5 26t5.5 30q0 16-5.5 30.5T817-647L290-120H120Zm584-528 56-56-56-56-56 56 56 56Z",
    "image": "M200-120q-33 0-56.5-23.5T120-200v-560q0-33 23.5-56.5T200-840h560q33 0 56.5 23.5T840-760v560q0 33-23.5 56.5T760-120H200Zm0-80h560v-560H200v560Zm40-80h480L570-480 450-320l-90-120-120 160Zm-40 80v-560 560Z",
    "shuffle": "M560-160v-80h104L537-367l57-57 126 126v-102h80v240H560Zm-344 0-56-56 504-504H560v-80h240v240h-80v-104L216-160Zm151-377L160-744l56-56 207 207-56 56Z",
    "bin": "M280-120q-33 0-56.5-23.5T200-200v-520h-40v-80h200v-40h240v40h200v80h-40v520q0 33-23.5 56.5T680-120H280Zm400-600H280v520h400v-520ZM360-280h80v-360h-80v360Zm160 0h80v-360h-80v360ZM280-720v520-520Z",
    "send": "M120-160v-640l760 320-760 320Zm80-120 474-200-474-200v140l240 60-240 60v140Zm0 0v-400 400Z",
    "close": "m256-200-56-56 224-224-224-224 56-56 224 224 224-224 56 56-224 224 224 224-56 56-224-224-224 224Z",
    "microphone": "M395-435q-35-35-35-85v-240q0-50 35-85t85-35q50 0 85 35t35 85v240q0 50-35 85t-85 35q-50 0-85-35Zm85-205Zm-40 520v-123q-104-14-172-93t-68-184h80q0 83 58.5 141.5T480-320q83 0 141.5-58.5T680-520h80q0 105-68 184t-172 93v123h-80Zm68.5-371.5Q520-503 520-520v-240q0-17-11.5-28.5T480-800q-17 0-28.5 11.5T440-760v240q0 17 11.5 28.5T480-480q17 0 28.5-11.5Z",
    "error": "M508.5-291.5Q520-303 520-320t-11.5-28.5Q497-360 480-360t-28.5 11.5Q440-337 440-320t11.5 28.5Q463-280 480-280t28.5-11.5ZM440-440h80v-240h-80v240Zm40 360q-83 0-156-31.5T197-197q-54-54-85.5-127T80-480q0-83 31.5-156T197-763q54-54 127-85.5T480-880q83 0 156 31.5T763-763q54 54 85.5 127T880-480q0 83-31.5 156T763-197q-54 54-127 85.5T480-80Zm0-80q134 0 227-93t93-227q0-134-93-227t-227-93q-134 0-227 93t-93 227q0 134 93 227t227 93Zm0-320Z",
    "check": "M382-240 154-468l57-57 171 171 367-367 57 57-424 424Z",
    "computer": "M40-120v-80h880v80H40Zm120-120q-33 0-56.5-23.5T80-320v-440q0-33 23.5-56.5T160-840h640q33 0 56.5 23.5T880-760v440q0 33-23.5 56.5T800-240H160Zm0-80h640v-440H160v440Zm0 0v-440 440Z",
    "tablet": "M120-160q-33 0-56.5-23.5T40-240v-480q0-33 23.5-56.5T120-800h720q33 0 56.5 23.5T920-720v480q0 33-23.5 56.5T840-160H120Zm40-560h-40v480h40v-480Zm80 480h480v-480H240v480Zm560-480v480h40v-480h-40Zm0 0h40-40Zm-640 0h-40 40Z",
}

HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#f4f3ef" media="(prefers-color-scheme: light)"><meta name="theme-color" content="#111215" media="(prefers-color-scheme: dark)">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Patrick">
<link rel="apple-touch-icon" href="/icon.png"><link rel="icon" href="/icon.png">"""

# The look: warm paper by day, near-black by night, the frame drawn in its real terracotta, mono
# labels, ink pill buttons. All motion sits in the last block, which a phone asking for less motion skips.
STYLE = """
:root { color-scheme: light dark;
  --bg: #f4f3ef; --panel: #ffffff; --panel-2: #eceae4; --border: #dcd9d0; --ink: #18181b; --muted: #64646c;
  --accent: #e85d2a; --accent-text: #b84217; --accent-soft: rgba(232, 93, 42, .12);
  --ok: #1f9d6b; --error: #b3261e; --error-soft: rgba(179, 38, 30, .1);
  --button: #18181b; --on-button: #ffffff; --bar: rgba(244, 243, 239, .88);
  --shadow: 0 1px 2px rgba(24, 24, 27, .05), 0 10px 30px rgba(24, 24, 27, .08);
  --case: #c4623f; --well: #08090c; --led: #ffd54a;
  --sans: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  --mono: ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace;
  --ease: cubic-bezier(.4, 0, .2, 1); --ease-out: cubic-bezier(.16, 1, .3, 1); }
@media (prefers-color-scheme: dark) { :root {
  --bg: #111215; --panel: #191b20; --panel-2: #22252c; --border: #2c303a; --ink: #f3f4f6; --muted: #8b92a1;
  --accent: #ff6b35; --accent-text: #ff6b35; --accent-soft: rgba(255, 107, 53, .14);
  --ok: #34d399; --error: #ff8a80; --error-soft: rgba(255, 138, 128, .12);
  --button: #f3f4f6; --on-button: #111215; --bar: rgba(17, 18, 21, .82);
  --shadow: 0 1px 2px rgba(0, 0, 0, .3), 0 14px 36px rgba(0, 0, 0, .4); } }

* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; min-height: 100dvh; background: var(--bg); color: var(--ink); font: 1rem/1.5 var(--sans);
  -webkit-font-smoothing: antialiased; -webkit-tap-highlight-color: transparent; }
h1, h2, p, ul, ol, dl, dd { margin: 0; }
ul, ol { padding: 0; list-style: none; }
a { color: inherit; }
button { font: inherit; cursor: pointer; }
svg { flex: none; width: 20px; height: 20px; fill: currentColor; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.for-screen-readers { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.label-mono { font: 500 .72rem/1.4 var(--mono); letter-spacing: .06em; text-transform: uppercase; color: var(--muted); }
.caption { font-size: .84rem; color: var(--muted); }
.caption.error { color: var(--error); }
.caption.note { margin: 14px 4px 0; }

/* The frame of every page: a blurred bar on top, the page names in a floating bar at the bottom. */
.app { --gutter: max(16px, calc(50% - 230px)); --below: calc(104px + env(safe-area-inset-bottom)); }
.topbar { position: sticky; top: 0; z-index: 20; display: flex; align-items: center; min-height: calc(64px + env(safe-area-inset-top));
  padding: calc(10px + env(safe-area-inset-top)) var(--gutter) 10px; background: var(--bar); border-bottom: 1px solid var(--border);
  -webkit-backdrop-filter: saturate(1.6) blur(12px); backdrop-filter: saturate(1.6) blur(12px); }
.device-name { display: flex; align-items: center; gap: 9px; font-size: 1.05rem; font-weight: 700; line-height: 1.3; letter-spacing: -.02em; }
.status-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 0 3px color-mix(in srgb, var(--ok) 22%, transparent); }
.status-dot.off { background: var(--muted); box-shadow: none; }
.device-host { font: .72rem/1.4 var(--mono); color: var(--muted); }
main { padding: 20px var(--gutter) var(--below); }
/* One tab shows: the one the address names after its #, else the first. Changing tabs lands at the top. */
.tab { display: none; scroll-margin-top: 100vh; }
.tab:target, main:not(:has(.tab:target)) > .tab:first-child { display: block; }
.navigation { position: fixed; z-index: 30; left: var(--gutter); right: var(--gutter); bottom: calc(10px + env(safe-area-inset-bottom));
  display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 4px; padding: 6px;
  background: var(--panel); border: 1px solid var(--border); border-radius: 16px; box-shadow: var(--shadow); }
.navigation a { position: relative; isolation: isolate; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px;
  min-height: 52px; border-radius: 11px; color: var(--muted); font-size: .72rem; font-weight: 600; text-decoration: none; }
.navigation .filled { display: none; }
/* The pill sits behind the name of the tab that shows: as wide as one name, moved over by --tab names. */
.pill { position: absolute; z-index: -1; top: 6px; bottom: 6px; left: 6px; width: calc((100% - 12px - (var(--tabs) - 1) * 4px) / var(--tabs));
  transform: translateX(calc(var(--tab, 0) * (100% + 4px))); border-radius: 11px; background: var(--panel-2); box-shadow: inset 0 0 0 1px var(--border); }
/* The page fades out behind the floating bar. */
.app::after { content: ""; position: fixed; z-index: 15; left: 0; right: 0; bottom: 0; height: calc(112px + env(safe-area-inset-bottom));
  background: linear-gradient(to top, var(--bg) 30%, transparent); pointer-events: none; }

.page-header { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; margin: 4px 2px 18px; }
.page-header h1 { margin-top: 4px; font-size: clamp(1.75rem, 4.5vw, 2.5rem); font-weight: 700; line-height: 1.1; letter-spacing: -.035em; }
.card { display: flex; flex-direction: column; gap: 14px; padding: 18px; background: var(--panel); border: 1px solid var(--border); border-radius: 20px; }
.card-title { font-size: .95rem; font-weight: 650; }
.panes { display: grid; gap: 16px; }
.between { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px 12px; }
.actions { display: flex; gap: 8px; }
.headline { margin-top: 2px; font-size: 1.3rem; font-weight: 700; line-height: 1.25; letter-spacing: -.02em; overflow-wrap: anywhere; }

/* Patrick, drawn: the printed case, the dark screen in it, and the gaps between its 64 by 32 lights. */
.case-shell { padding: 4.4%; border-radius: 20px;
  background: linear-gradient(165deg, color-mix(in srgb, var(--case) 86%, #fff), var(--case) 45%, color-mix(in srgb, var(--case) 86%, #000));
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, .28), inset 0 -3px 0 rgba(0, 0, 0, .16), 0 12px 28px -12px rgba(0, 0, 0, .5); }
.screen-well { position: relative; aspect-ratio: 2; overflow: hidden; border-radius: 10px; background: var(--well); }
.screen-well :is(img, canvas) { position: relative; z-index: 1; display: block; width: 100%; height: 100%; image-rendering: pixelated; }
/* The canvas to draw on: a finger on it draws, and does not scroll the page. */
.screen-well canvas { touch-action: none; cursor: crosshair; }
.swatches { display: grid; grid-template-columns: repeat(5, 40px); justify-content: space-between; gap: 10px; }
.swatch { -webkit-appearance: none; appearance: none; width: 40px; height: 40px; margin: 0; background: var(--swatch); border: 1px solid var(--border);
  border-radius: 50%; cursor: pointer; }
.swatch:checked { box-shadow: 0 0 0 2px var(--panel), 0 0 0 4px var(--ink); }
.chip:has(input:focus-visible) { outline: 2px solid var(--accent); outline-offset: 2px; }
.led-grid { position: absolute; inset: 0; z-index: 2; pointer-events: none; background-size: calc(100% / 64) calc(100% / 32);
  background-image: linear-gradient(to right, rgba(8, 9, 12, .85) 1px, transparent 1px), linear-gradient(to bottom, rgba(8, 9, 12, .85) 1px, transparent 1px); }

.field { display: flex; flex-direction: column; gap: 6px; }
.text-input { width: 100%; padding: 11px 13px; background: var(--bg); color: var(--ink); border: 1px solid var(--border); border-radius: 12px;
  font: 1rem/1.4 var(--sans); outline: none; resize: none; -webkit-appearance: none; appearance: none; }
.text-input::placeholder { color: var(--muted); }
.text-input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
.text-input.error { border-color: var(--error); }
.code-input { padding: 14px; font: 600 1.6rem/1.2 var(--mono); letter-spacing: .35em; text-align: center; }
.button { display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: 48px; padding: 0 22px; background: var(--button);
  color: var(--on-button); border: 1px solid transparent; border-radius: 999px; font: 600 .95rem/1 var(--sans); text-decoration: none; white-space: nowrap; }
.button.ghost { background: transparent; color: var(--ink); border-color: var(--border); }
/* A button whose form is on its way to Patrick. */
button[aria-busy="true"] { opacity: .55; pointer-events: none; }
.chip { position: relative; display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 40px; padding: 0 13px;
  background: var(--panel-2); color: var(--ink); border: 1px solid var(--border); border-radius: 10px; font: 600 .78rem/1 var(--sans);
  text-decoration: none; white-space: nowrap; }
.chip svg { width: 16px; height: 16px; }
.icon-button { position: relative; display: inline-grid; place-items: center; width: 40px; height: 40px; border-radius: 10px; color: var(--muted); }
/* Small controls keep a 48 high place to tap. */
.chip::before, .icon-button::before { content: ""; position: absolute; inset: -4px; }
.badge { display: inline-flex; align-items: center; gap: 7px; min-height: 28px; padding: 0 10px; background: var(--accent-soft); color: var(--accent-text);
  border-radius: 999px; font: 500 .72rem/1 var(--mono); white-space: nowrap; }
.led { width: 6px; height: 6px; border-radius: 50%; background: var(--accent); }
@media (hover: hover) {
  .button:hover { box-shadow: 0 8px 18px -8px color-mix(in srgb, var(--ink) 55%, transparent); }
  .button.ghost:hover { background: var(--panel-2); box-shadow: none; }
  .chip:hover { border-color: var(--muted); }
  .icon-button:hover { background: var(--panel-2); color: var(--ink); }
  .navigation a:hover { color: var(--ink); }
  .favorite:hover { box-shadow: var(--shadow); }
}

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(148px, 1fr)); gap: 12px; }
.favorite { gap: 10px; padding: 10px; border-radius: 18px; }
.favorite.on { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
.favorite .screen-well { border-radius: 9px; }
.favorite .between { flex-wrap: nowrap; min-height: 40px; }
.name { padding: 0 4px; overflow: hidden; font-size: .92rem; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }

.stats { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.stat { padding: 14px 16px; background: var(--panel); border: 1px solid var(--border); border-radius: 16px; }
.stat dd { margin-top: 4px; font-size: 1.6rem; font-weight: 700; line-height: 1.2; letter-spacing: -.03em; font-variant-numeric: tabular-nums; }
.day { margin-top: 14px; }
/* A day's name stays under the top bar while its rows pass. */
.day > h2 { position: sticky; top: calc(64px + env(safe-area-inset-top)); z-index: 5; margin: 0 -4px; padding: 10px 8px; background: var(--bg); }
.list { overflow: clip; background: var(--panel); border: 1px solid var(--border); border-radius: 16px; }
.list-item { display: flex; align-items: center; gap: 12px; min-height: 60px; padding: 10px 14px; }
.list-item + .list-item { border-top: 1px solid var(--border); }
.list-item > svg { width: 36px; height: 36px; padding: 8px; background: var(--panel-2); color: var(--muted); border-radius: 10px; }
.item-text { flex: 1; min-width: 0; }
.label { font-size: .95rem; font-weight: 600; line-height: 1.35; overflow-wrap: anywhere; }
.supporting { font-size: .84rem; color: var(--muted); overflow-wrap: anywhere; }
.trailing { font: .76rem/1.5 var(--mono); color: var(--muted); text-align: right; white-space: nowrap; }
.list-item.failed > svg { background: var(--error-soft); color: var(--error); }
.list-item.failed .supporting { color: var(--error); }
.empty { display: grid; justify-items: center; gap: 8px; padding: 56px 24px; border: 1px dashed var(--border); border-radius: 20px; text-align: center; }
.empty svg { width: 48px; height: 48px; margin-bottom: 6px; padding: 12px; background: var(--panel-2); color: var(--muted); border-radius: 14px; }
.empty h2 { font-size: 1.15rem; letter-spacing: -.02em; }
.empty p { max-width: 30ch; font-size: .92rem; color: var(--muted); }

.snackbar { position: fixed; z-index: 35; left: var(--gutter); right: var(--gutter); bottom: calc(92px + env(safe-area-inset-bottom));
  display: flex; align-items: center; gap: 10px; padding: 4px 4px 4px 16px; background: var(--ink); color: var(--bg); border-radius: 14px;
  box-shadow: var(--shadow); font-size: .9rem; font-weight: 500; }
.snackbar::before { content: ""; flex: none; width: 8px; height: 8px; border-radius: 50%; background: #34d399; }
.snackbar[role="alert"]::before { background: #ff6b6b; }
.snackbar p { flex: 1; padding: 8px 0; }
.snackbar .icon-button, .snackbar .icon-button:hover { background: none; color: inherit; }
.scrim { position: fixed; inset: 0; z-index: 40; display: grid; place-items: center; padding: 24px; background: rgba(10, 10, 12, .55);
  -webkit-backdrop-filter: blur(6px); backdrop-filter: blur(6px); }
.dismiss { position: absolute; inset: 0; cursor: default; }
.dialog { position: relative; width: 100%; max-width: 360px; padding: 22px; background: var(--panel); border: 1px solid var(--border);
  border-radius: 22px; box-shadow: var(--shadow); }
.dialog h2 { font-size: 1.25rem; line-height: 1.25; letter-spacing: -.02em; }
.dialog p { margin-top: 8px; font-size: .95rem; color: var(--muted); }
.dialog .actions { justify-content: flex-end; margin-top: 22px; }
.dialog form .button { background: var(--error); color: var(--panel); }

/* The pages before the dashboard: setting the Wi-Fi up, pairing a phone. */
.setup { display: flex; flex-direction: column; justify-content: center; gap: 14px; max-width: 440px; min-height: 100dvh; margin: 0 auto;
  padding: calc(24px + env(safe-area-inset-top)) 20px calc(32px + env(safe-area-inset-bottom)); }
.setup .case-shell { margin: 10px 0 14px; }
.setup h1 { font-size: clamp(2.2rem, 4.5vw, 3.5rem); font-weight: 700; line-height: 1.05; letter-spacing: -.035em; }
.lead { font-size: 1.08rem; color: var(--muted); }
.setup form { display: flex; flex-direction: column; gap: 12px; margin-top: 6px; }
.network { cursor: pointer; }
.network:has(input:checked) { background: var(--accent-soft); }
.network:has(input:focus-visible) { outline: 2px solid var(--accent); outline-offset: -2px; }
.network input { flex: none; width: 20px; height: 20px; margin: 0 2px; accent-color: var(--accent); }
/* Signal strength: four bars, the first ones lit. */
.signal { display: flex; flex: none; align-items: flex-end; gap: 2px; width: 36px; height: 36px; padding: 10px 9px; background: var(--panel-2); border-radius: 10px; }
.signal i { flex: 1; height: 100%; background: var(--muted); border-radius: 1px; opacity: .3; }
.signal i:nth-child(1) { height: 25%; }
.signal i:nth-child(2) { height: 50%; }
.signal i:nth-child(3) { height: 75%; }
.bars-1 i:nth-child(-n + 1), .bars-2 i:nth-child(-n + 2), .bars-3 i:nth-child(-n + 3), .bars-4 i { background: var(--ink); opacity: 1; }
.pairing-code { display: grid; place-content: center; justify-items: center; gap: .4em; color: var(--led);
  font: 700 clamp(1rem, 5.4vw, 1.45rem)/1 var(--mono); letter-spacing: .12em; }
.pairing-code span:not(.led-grid) { opacity: .3; }
.pairing-code.showing span:not(.led-grid) { opacity: 1; text-shadow: 0 0 12px color-mix(in srgb, var(--led) 60%, transparent); }

@media (min-width: 600px) {
  .grid { grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 16px; }
  .setup .button { align-self: flex-start; }
  .swatches { grid-template-columns: repeat(10, 40px); justify-content: start; }
}
/* Wide screens: the page names move into the top bar, and the Screen page gets two columns. */
@media (min-width: 840px) {
  .app { --gutter: max(24px, calc(50% - 520px)); --below: 56px; }
  .app::after { display: none; }
  .topbar { min-height: 68px; }
  .navigation { top: 6px; bottom: auto; left: auto; box-shadow: none; }
  .navigation a { flex-direction: row; gap: 7px; min-height: 42px; padding: 0 14px; font-size: .8rem; }
  main { padding-top: 32px; }
  .panes { grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); gap: 24px; align-items: start; }
  .card { padding: 22px; }
  .favorite { padding: 12px; }
  .panes .button { align-self: flex-start; }
  .day > h2 { top: 68px; }
  /* History: the month's figures stay at the side while the days scroll. */
  #history:target:has(> .stats) { display: grid; grid-template-columns: 260px minmax(0, 1fr); column-gap: 32px; align-items: start; }
  #history > .page-header { grid-column: 1 / -1; }
  .stats { position: sticky; top: 100px; grid-row: 2 / span 99; grid-template-columns: 1fr; }
  .day { grid-column: 2; }
  .stats + .day { margin-top: 0; }
  .tab > .list, .tab > .card, #draw > .page-header, .note { max-width: 720px; }
  .snackbar { bottom: 24px; left: 0; right: 0; width: fit-content; max-width: 480px; margin: 0 auto; }
}

/* Motion, for phones that have not asked for less of it. */
@media (prefers-reduced-motion: no-preference) {
  /* Changing tabs: the pill slides to the new name and the tab fades in, quickly. */
  .pill { transition: transform 320ms var(--ease); }
  @keyframes show-tab { from { opacity: 0; transform: translateY(6px); } }
  .tab { animation: show-tab 200ms var(--ease-out); }
  /* While arriving, the tab's parts make their own entrance instead. Same name, so dropping "arriving" replays nothing. */
  .arriving .tab { animation-duration: 1ms; }

  /* Arriving on the dashboard: a tab's parts fade, rise and grow into place, one after the other. */
  @keyframes enter { from { opacity: 0; transform: translateY(8px) scale(.97); } }
  .arriving :is(.tab, .panes, .grid, .stats) > * { --place: 0; animation: enter 520ms var(--ease-out) backwards; animation-delay: calc(var(--place) * 55ms); }
  .arriving :is(.panes, .grid, .stats) > * { animation-delay: calc((var(--place) + 1) * 55ms); }
  .arriving .tab > :is(.panes, .grid, .stats) { animation: none; }
  .arriving :is(.tab, .panes, .grid, .stats) > :nth-child(2) { --place: 1; }
  .arriving :is(.tab, .panes, .grid, .stats) > :nth-child(3) { --place: 2; }
  .arriving :is(.tab, .panes, .grid, .stats) > :nth-child(4) { --place: 3; }
  .arriving :is(.tab, .panes, .grid, .stats) > :nth-child(5) { --place: 4; }
  .arriving :is(.tab, .panes, .grid, .stats) > :nth-child(6) { --place: 5; }
  .arriving :is(.tab, .panes, .grid, .stats) > :nth-child(7) { --place: 6; }
  .arriving :is(.tab, .panes, .grid, .stats) > :nth-child(n + 8) { --place: 7; }
  @keyframes rise { from { opacity: 0; transform: translateY(16px) scale(.97); } }
  @keyframes fade { from { opacity: 0; } }
  @keyframes leave { to { opacity: 0; transform: translateY(8px); visibility: hidden; } }
  /* Good news leaves by itself, since the page shows the change too; a failure stays until dismissed. */
  .snackbar { animation: rise 420ms var(--ease-out) backwards, leave 320ms var(--ease) 6s forwards; }
  .snackbar[role="alert"] { animation: rise 420ms var(--ease-out) backwards; }
  .scrim { animation: fade 220ms var(--ease) backwards; }
  .dialog { animation: enter 320ms var(--ease-out) backwards; }

  /* Controls answer a touch: quick and eased, and they sink a pixel when pressed. */
  .button, .chip, .icon-button, .navigation a, .text-input, .favorite { transition: transform 150ms var(--ease), color 150ms var(--ease),
    background-color 150ms var(--ease), border-color 150ms var(--ease), box-shadow 150ms var(--ease); }
  .button:active, .chip:active, .icon-button:active, .navigation a:active { transform: translateY(1px); }
  @media (hover: hover) {
    .button:hover, .favorite:hover { transform: translateY(-1px); }
    .button:active { transform: translateY(1px); }
  }

  /* A light passes over the dark screen until its picture arrives, and whatever is live breathes. */
  @keyframes shimmer { from { background-position: 150% 0; } to { background-position: -50% 0; } }
  .screen-well:not(.off)::before { content: ""; position: absolute; inset: 0; animation: shimmer 1.5s linear 24;
    background: linear-gradient(100deg, transparent 35%, rgba(255, 255, 255, .09) 50%, transparent 65%) 0 0 / 200% 100% no-repeat; }
  @keyframes breathe { 50% { opacity: .4; } }
  .led, .pairing-code.showing span:nth-child(2) { animation: breathe 2.4s ease-in-out infinite; }

  /* Rows further down come in as they scroll into view, above the floating bar. */
  @supports (animation-timeline: view()) {
    @keyframes reveal { from { opacity: 0; transform: translateY(12px); } }
    .app .list-item { animation: reveal linear both; animation-timeline: view(block 0px calc(var(--below) - 24px)); animation-range: entry 0% entry 100%; }
  }
}
"""


def tab_styles():
    """The navigation follows the tab that shows: its name inked, its icon filled, the pill behind it."""
    rules = [f".app {{ --tabs: {len(TABS)}; }}"]
    for place, name in enumerate(TABS):
        showing = f".app:has(#{name}:target)" if place else ".app:not(:has(.tab:target:not(:first-child)))"
        link = f"{showing} .navigation a:nth-of-type({place + 1})"
        rules.append(f"{showing} {{ --tab: {place}; }} {link} {{ color: var(--ink); }} {link} .outline {{ display: none; }} {link} .filled {{ display: block; }}")
    return "\n".join(rules) + "\n"


STYLE += tab_styles()


if __name__ == "__main__":
    main()
