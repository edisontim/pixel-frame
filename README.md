# pixel-frame

Ask "draw me a dinosaur" and Claude draws it on a 64×32 LED screen. It can also show live data or answer questions as text.

## How it works

- **Claude** runs as a Managed Agent (`setup_agent.py`, `system_prompt.md`). Anthropic runs its loop; its tools run on the Pi through `worker.py`, as the user `claude` with no sudo. It also has web search and page fetching.
- **Scenes**: Claude writes a Python file with `render_frame(tick) -> PIL.Image` (64×32) and an optional `FRAME_MS`, checks it with `preview-scene`, then copies it to `~/current_scene.py`. Example: `examples/dino.py`.
- **`screen.py`** runs as root, so Claude can't stop it. It shows `current_scene.py` and leaves the last good scene up when one fails. It plays scenes on the LED panel with `--display matrix`, shows a test screen at http://patrick.local:8064 with `--display browser`, or pushes to the Tidbyt as an app called `pixelframe` with `--display tidbyt`. With no Wi-Fi it shows a QR code to set the Wi-Fi up.
- **`scene_runner.py`** runs each scene in its own process with no secrets.
- **`connections.py`** connects outside services (Strava, a calendar...) for Claude without Claude seeing a key: Claude describes the service, the panel shows a QR code (`connect_screen.py`), the phone page takes the app's keys and the sign-in, and Claude reads data through http://127.0.0.1:8066/<name>/..., which adds the token. Services in `connection_catalogue.json` are built in: the person only taps Sign in, through an app shared by every Patrick (see Built-in sign-ins).
- **`front_desk.py`**: Haiku runs quick spoken commands itself ("show the dragon", "shuffle", "save this", "write dinner's ready") through `quick_actions.py`, for about a hundredth of the cost, and hands everything else to Claude.
- **`dashboard.py`**: one page for phones at http://patrick.local, its tabs changed without asking the Pi, with one small script of its own, `static/dashboard.js` (who it is for and how it looks: `docs/dashboard-ux.md`): write on screen, draw on it live with a finger or put a photo on it, show, shuffle, save and delete favorites with moving previews, and the history of what Patrick did and what Claude cost (`history.py`). A phone pairs once by typing a code the panel shows; the screen draws the code, so Claude never sees it. With no Wi-Fi the Pi opens its own hotspot, "Patrick-setup", and every page is the one to pick a Wi-Fi and type its password (`wifi.py`).
- **Favorites**: "save this" copies the scene into `~/favorites/`, "show X again" puts it back, "shuffle" runs `shuffle.py`, which plays a random favorite every 30 minutes without Claude. `favorites/` here seeds the Pi.
- **`scripts/compare_models.py`**: draws subjects with several models and efforts into one grid with costs.
- **`fonts/`**: bitmap fonts for crisp text, from rpi-rgb-led-matrix. tom-thumb is MIT licensed, the others are public domain.

## Set up

Once, on the Mac:
1. Console: create a workspace with a monthly spend limit and an API key in it. Put the key and workspace ID in `.env` (see `.env.example`), with `OPENAI_API_KEY` for voice.
2. `.venv/bin/python setup_agent.py` creates the environment and agent and writes `agent.json`.
3. Console → Environments → `pixel-frame` → Generate environment key, into `.env` as `ANTHROPIC_ENVIRONMENT_KEY`.

## Set up a new Pi

1. **Flash** with Raspberry Pi Imager: Raspberry Pi Zero 2 W, Raspberry Pi OS Lite (64-bit). In its settings:
   hostname `patrick`, username the same as on the Mac, Wi-Fi (2.4 GHz, WPA2), SSH with
   public-key authentication only, key from `pbcopy < ~/.ssh/id_ed25519.pub`.
2. **Boot** it on the PWR port and wait 2–3 minutes. `ssh patrick.local` should work: the
   key is in the Bitwarden SSH agent, set for `patrick.local` in `~/.ssh/config`.
3. **Install** everything: `./scripts/setup-host.sh`. The first time, it asks for the Pi
   password once, to give your user (not Claude's) password-free sudo. It drives the LED
   panel; add `patrick.local browser` for the test screen instead, or
   `patrick.local tidbyt` for the Tidbyt. A Pi that still has another name is renamed to
   `patrick`: give its old name that one time. It also installs the Patrick-setup Wi-Fi
   fallback, turns the mic's recording volume to the maximum and, for the panel, turns off
   the Pi's built-in sound: restart the Pi once afterwards.
4. **Solder** an insulated wire between the GPIO4 and GPIO18 holes on the Bonnet (LED panel
   only). It lets the Pi's hardware time the LEDs, which stops the flicker. `screen.py` counts
   on it: without the wire the panel doesn't show properly.
5. **Plug in** the USB mic on the port marked USB, through the micro-USB adapter.

Later updates are step 3 again. On a new Wi-Fi, the panel shows a QR code: scan it to join
"Patrick-setup", and the page to pick the network opens by itself (http://10.41.0.1 if it
doesn't). That network's password is made on the Pi at setup and is only inside the QR code. Once Patrick has joined it, the dashboard is back at http://patrick.local.

## Built-in sign-ins (optional)

Without this, each owner creates their own app at a service and pastes its keys. With it they only tap Sign in, through one app per service that you create. A Patrick cannot keep an app's secret, so each service signs in the way its docs allow (checked 2026-12-10):
- **GitHub**: the person types a short code on github.com. Create a GitHub App with the device flow switched on and put its client ID in `connection_catalogue.json`.
- **Spotify**: no secret, the phone returns through the sign-in server. Redirect address of the app: `<server>/bounce`; client ID in the catalogue. Until Spotify reviews the app, only 5 people you list can use it.
- **Todoist**: no app to create. The sign-in server serves the public document that is the app.
- **Strava, Google Calendar, Oura, Withings**: they demand the app's secret, which stays on the sign-in server. Redirect address of the app: `<server>/callback` (Strava: the server's name as the callback domain). Then set `"app_on_sign_in_server": true` for it in the catalogue.

The sign-in server (`sign_in_server/`, a Cloudflare Worker that stores nothing), once:
1. `cd sign_in_server`, `npx wrangler login`, `npx wrangler deploy`. Put the address it gets, `https://patrick-sign-in.<your subdomain>.workers.dev`, in `connection_catalogue.json` as `sign_in_server`.
2. `openssl rand -base64 32 | npx wrangler secret put SIGN_IN_CODE_SIGNING_KEY`: signs the code the phone carries back to the Patrick.
3. For each app with a secret: `npx wrangler secret put STRAVA_CLIENT_ID` and `npx wrangler secret put STRAVA_CLIENT_SECRET` (likewise `GOOGLE_CALENDAR_`, `OURA_`, `WITHINGS_`). Never in a file.
4. Run `scripts/setup-host.sh` again, and `setup_agent.py` so Claude knows about the built-in services.

## Use

```
.venv/bin/python ask.py "draw me a dinosaur"
.venv/bin/python ask.py "make it blue"
.venv/bin/python ask.py --new "start over: show the time"
```

After editing `system_prompt.md`, run `setup_agent.py` again and use `--new`.

On a phone, open http://patrick.local, tap "Show code on Patrick" and type the code on the panel.
