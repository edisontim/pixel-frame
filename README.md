# pixel-frame

Ask "draw me a dinosaur" and Claude draws it on a 64×32 LED screen. It can also show live data or answer questions as text.

## How it works

- **Claude** runs as a Managed Agent (`setup_agent.py`, `system_prompt.md`). Anthropic runs its loop; its tools run on the Pi through `worker.py`, as the user `claude` with no sudo. It also has web search and page fetching.
- **Scenes**: Claude writes a Python file with `render_frame(tick) -> PIL.Image` (64×32) and an optional `FRAME_MS`, checks it with `preview-scene`, then copies it to `~/current_scene.py`. Example: `examples/dino.py`.
- **`screen.py`** runs as root, so Claude can't stop it. It shows `current_scene.py` and leaves the last good scene up when one fails. It plays scenes on the LED panel with `--display matrix`, shows a test screen at http://pixel-frame.local:8064 with `--display browser`, or pushes to the Tidbyt as an app called `pixelframe` with `--display tidbyt`.
- **`scene_runner.py`** runs each scene in its own process with no secrets.
- **`connections.py`** connects outside services (Strava, a calendar...) for Claude without Claude seeing a key: Claude describes the service, the panel shows a QR code (`connect_screen.py`), the phone page takes the app's keys and the sign-in, and Claude reads data through http://127.0.0.1:8066/<name>/..., which adds the token.
- **`front_desk.py`**: Haiku runs quick spoken commands itself ("show the dragon", "shuffle", "save this", "write dinner's ready") through `quick_actions.py`, for about a hundredth of the cost, and hands everything else to Claude.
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
   hostname `pixel-frame`, username the same as on the Mac, Wi-Fi (2.4 GHz, WPA2), SSH with
   public-key authentication only, key from `pbcopy < ~/.ssh/id_ed25519.pub`.
2. **Boot** it on the PWR port and wait 2–3 minutes. `ssh pixel-frame.local` should work: the
   key is in the Bitwarden SSH agent, set for `pixel-frame.local` in `~/.ssh/config`.
3. **Install** everything: `./scripts/setup-host.sh`. The first time, it asks for the Pi
   password once, to give your user (not Claude's) password-free sudo. It drives the LED
   panel; add `pixel-frame.local browser` for the test screen instead, or
   `pixel-frame.local tidbyt` for the Tidbyt. It also installs the Patrick-setup Wi-Fi
   fallback, turns the mic's recording volume to the maximum and, for the panel, turns off
   the Pi's built-in sound: restart the Pi once afterwards.
4. **Solder** an insulated wire between the GPIO4 and GPIO18 holes on the Bonnet (LED panel
   only). It lets the Pi's hardware time the LEDs, which stops the flicker. `screen.py` counts
   on it: without the wire the panel doesn't show properly.
5. **Plug in** the USB mic on the port marked USB, through the micro-USB adapter.

Later updates are step 3 again. On a new Wi-Fi: join "Patrick-setup" from a phone, open
http://10.41.0.1 if no page opens, and pick the network.

## Use

```
.venv/bin/python ask.py "draw me a dinosaur"
.venv/bin/python ask.py "make it blue"
.venv/bin/python ask.py --new "start over: show the time"
```

After editing `system_prompt.md`, run `setup_agent.py` again and use `--new`.
