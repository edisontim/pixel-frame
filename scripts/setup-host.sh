#!/usr/bin/env bash
# Sets up a Raspberry Pi to host the pixel frame, or updates it. Run from your Mac, in this folder:
#   ./scripts/setup-host.sh [user@]pixel-frame.local [matrix|browser|tidbyt]
# A freshly flashed Pi needs only the Imager settings in the README ("Set up a new Pi").
# matrix (default): the LED panel on the Bonnet. browser: the test screen at
# http://pixel-frame.local:8064. tidbyt: pushes to the Tidbyt.
# Services: the screen (root, Claude can't stop it), Claude's worker (user `claude`,
# no sudo), outside-service connections (user `connections`, holds their keys) and, when
# .env has OPENAI_API_KEY, voice listening (user `listener`). The voice service needs the
# Anthropic API key to send requests; only root and that service can read it, Claude's
# user cannot.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
cd "$(dirname "$0")/.."
host="${1:-pixel-frame.local}"
display="${2:-matrix}"

[ -f agent.json ] || { echo "agent.json missing: run setup_agent.py first"; exit 1; }
required_keys="ANTHROPIC_ENVIRONMENT_KEY"
[ "$display" = tidbyt ] && required_keys="$required_keys TIDBYT_API_TOKEN TIDBYT_DEVICE_ID"
for key in $required_keys; do
  grep -q "^$key=." .env || { echo "$key missing in .env"; exit 1; }
done
voice=no
grep -q "^OPENAI_API_KEY=." .env && grep -q "^ANTHROPIC_API_KEY=." .env && voice=yes
[ "$voice" = no ] && echo "no OPENAI_API_KEY in .env: skipping voice listening"
model=models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01
upload_extras=""
if [ "$display" = matrix ]; then
  # The LED panel library is C++: compiled once here, in Docker, for the Pi (64-bit ARM,
  # Debian 13, Python 3.13), at a pinned commit. Compiling on the Pi takes 10+ minutes and
  # runs it out of memory.
  rgb_matrix=build/rgb-matrix-a8dd6854580b7e2b18d0f697cec94415dd8824cd
  if ! ls "$rgb_matrix"/*.whl >/dev/null 2>&1; then
    echo "building the LED panel library in Docker"
    # It also needs Pillow's C headers, which Pillow's own package leaves out: same version
    # as requirements.txt, since the library reads Pillow's image memory directly.
    docker run --rm --platform linux/arm64 -e DEBIAN_FRONTEND=noninteractive -v "$PWD/$rgb_matrix:/out" python:3.13-slim-trixie sh -c \
      "apt-get update -qq && apt-get install -y -qq build-essential curl >/dev/null \
       && mkdir /pillow && curl -sL https://github.com/python-pillow/Pillow/archive/refs/tags/13.0.0.tar.gz | tar -xz -C /pillow --strip-components=3 --wildcards '*/src/libImaging/*.h' \
       && CPATH=/pillow pip wheel -q --no-deps -w /out https://github.com/hzeller/rpi-rgb-led-matrix/archive/${rgb_matrix#*rgb-matrix-}.tar.gz"
  fi
  upload_extras="$rgb_matrix"
fi

# Password-free sudo for your user (not Claude's): asks for the Pi password the first time only.
ssh "$host" 'sudo -n true' 2>/dev/null || ssh -t "$host" \
  'echo "$USER ALL=(ALL) NOPASSWD:ALL" | sudo tee /etc/sudoers.d/010_$USER-nopasswd >/dev/null && sudo chmod 440 /etc/sudoers.d/010_$USER-nopasswd'

echo "uploading code to $host"
COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata -czf - agent.json scene_runner.py screen.py preview.py shuffle.py sliding_text.py worker.py \
    ask.py listen.py front_desk.py quick_actions.py connections.py connect_screen.py wake_word.py wake_words/hey_patrick.txt "$model"/tokens.txt "$model"/*.int8.onnx requirements.txt fonts examples favorites $upload_extras \
  | ssh "$host" 'rm -rf /tmp/pixel-frame-upload && mkdir -p /tmp/pixel-frame-upload && tar -xzf - -C /tmp/pixel-frame-upload'

echo "uploading keys"
{ grep -E '^TIDBYT_(API_TOKEN|DEVICE_ID)=' .env || true; } \
  | ssh "$host" 'sudo mkdir -p /etc/pixel-frame && sudo install -m 600 /dev/stdin /etc/pixel-frame/screen.env'
grep -E '^ANTHROPIC_ENVIRONMENT_KEY=' .env \
  | ssh "$host" 'sudo install -m 600 /dev/stdin /etc/pixel-frame/worker.env'
if [ "$voice" = yes ]; then
  grep -E '^(ANTHROPIC_API_KEY|ANTHROPIC_WORKSPACE_ID|OPENAI_API_KEY)=' .env \
    | ssh "$host" 'sudo install -m 600 /dev/stdin /etc/pixel-frame/voice.env'
fi

echo "installing"
ssh "$host" "sudo DISPLAY_MODE=$display VOICE=$voice bash -s" <<'REMOTE'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
for package in python3-venv libportaudio2; do
  dpkg -s "$package" >/dev/null 2>&1 || { apt-get update -qq && apt-get install -y -qq "$package" >/dev/null; }
done
id claude >/dev/null 2>&1 || useradd --create-home --shell /bin/bash claude
id connections >/dev/null 2>&1 || useradd --system --home-dir /var/lib/pixel-frame-connections --shell /usr/sbin/nologin connections
# Claude writes service descriptions here; the connections service reads them.
install -d -o claude -g claude -m 755 /srv/pixel-frame-connections
id listener >/dev/null 2>&1 || useradd --system --groups audio --home-dir /var/lib/pixel-frame-voice --shell /usr/sbin/nologin listener
# The voice service's front desk may run quick_actions.py as Claude's user, and nothing else.
echo "listener ALL=(claude) NOPASSWD: /opt/pixel-frame/.venv/bin/python /opt/pixel-frame/quick_actions.py *" > /etc/sudoers.d/pixel-frame-listener
chmod 440 /etc/sudoers.d/pixel-frame-listener
visudo -cqf /etc/sudoers.d/pixel-frame-listener

# A frozen Pi restarts itself: systemd checks in with the hardware watchdog, which reboots
# the Pi after 15 s without a check-in.
mkdir -p /etc/systemd/system.conf.d
printf '[Manager]\nRuntimeWatchdogSec=15s\n' > /etc/systemd/system.conf.d/pixel-frame-watchdog.conf
systemctl daemon-reexec
[ -e /dev/watchdog ] || echo "warning: no /dev/watchdog, so a frozen Pi will not restart itself"

# Wi-Fi power saving slows every network round trip: transcribing a request took 4 to 7 s.
mkdir -p /etc/NetworkManager/conf.d
printf '[connection]\nwifi.powersave = 2\n' > /etc/NetworkManager/conf.d/pixel-frame-wifi-powersave.conf
iw dev wlan0 set power_save off 2>/dev/null || true

# Code is root-owned: Claude can read it but not change it.
mkdir -p /opt/pixel-frame
cp -r /tmp/pixel-frame-upload/. /opt/pixel-frame/
[ -x /opt/pixel-frame/.venv/bin/python ] || python3 -m venv /opt/pixel-frame/.venv
/opt/pixel-frame/.venv/bin/pip install -q -r /opt/pixel-frame/requirements.txt
printf '#!/bin/sh\nexec /opt/pixel-frame/.venv/bin/python /opt/pixel-frame/preview.py "$@"\n' > /usr/local/bin/preview-scene
chmod 755 /usr/local/bin/preview-scene

if [ "$DISPLAY_MODE" = matrix ]; then
  # The LED panel library, compiled on the Mac.
  /opt/pixel-frame/.venv/bin/pip install -q --no-deps --force-reinstall /opt/pixel-frame/build/rgb-matrix-*/*.whl
  # The panel's timing uses the hardware of the Pi's built-in sound, so that sound goes off.
  # The USB mic is separate and keeps working.
  sed -i 's/^dtparam=audio=on/dtparam=audio=off/' /boot/firmware/config.txt
  echo "blacklist snd_bcm2835" > /etc/modprobe.d/blacklist-rgb-matrix.conf
  # Core 3 only repaints the panel: other programs on it made the panel flicker.
  grep -qw "isolcpus=3" /boot/firmware/cmdline.txt || sed -i '1 s/$/ isolcpus=3/' /boot/firmware/cmdline.txt
fi

sudo -u claude mkdir -p /home/claude/scenes /home/claude/favorites
# Starter favorites; ones already on the Pi are kept.
for favorite in /opt/pixel-frame/favorites/*.py; do
  [ -e "/home/claude/favorites/${favorite##*/}" ] || sudo -u claude cp "$favorite" /home/claude/favorites/
done
[ -f /home/claude/current_scene.py ] || sudo -u claude cp /opt/pixel-frame/examples/dino.py /home/claude/current_scene.py

cat > /etc/systemd/system/pixel-frame-screen.service <<'UNIT'
[Unit]
Description=Pixel frame screen
Wants=network-online.target
After=network-online.target

[Service]
WorkingDirectory=/opt/pixel-frame
EnvironmentFile=/etc/pixel-frame/screen.env
ExecStart=/opt/pixel-frame/.venv/bin/python /opt/pixel-frame/screen.py --display @DISPLAY@ --scene /home/claude/current_scene.py --scene-user claude --voice-state /run/pixel-frame/voice-state
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/pixel-frame-worker.service <<'UNIT'
[Unit]
Description=Pixel frame Claude worker
Wants=network-online.target
After=network-online.target

[Service]
User=claude
WorkingDirectory=/home/claude
EnvironmentFile=/etc/pixel-frame/worker.env
ExecStart=/opt/pixel-frame/.venv/bin/python /opt/pixel-frame/worker.py
# Claude's commands run inside this service: a runaway experiment hits this cap, not the screen.
MemoryMax=320M
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/pixel-frame-connections.service <<'UNIT'
[Unit]
Description=Pixel frame connections to outside services
Wants=network-online.target
After=network-online.target

[Service]
User=connections
WorkingDirectory=/opt/pixel-frame
# Keys and tokens: only this service can read them.
StateDirectory=pixel-frame-connections
StateDirectoryMode=0700
ExecStart=/opt/pixel-frame/.venv/bin/python /opt/pixel-frame/connections.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/pixel-frame-voice.service <<'UNIT'
[Unit]
Description=Pixel frame voice listening
Wants=network-online.target
After=network-online.target sound.target

[Service]
User=listener
SupplementaryGroups=audio
WorkingDirectory=/opt/pixel-frame
EnvironmentFile=/etc/pixel-frame/voice.env
StateDirectory=pixel-frame-voice
# Holds the voice state the screen reads for its listening dot.
RuntimeDirectory=pixel-frame
RuntimeDirectoryMode=0755
# The USB mic's recording volume all the way up: the wake word needs it. Done at every
# start, so a mic plugged in later, or a different one, gets it too.
ExecStartPre=-/bin/sh -c 'card=$$(arecord -l | sed -n "s/^card \\([0-9]*\\):.*/\\1/p" | head -1); [ -n "$$card" ] && { amixer -q -c "$$card" sset Mic 100%% || amixer -q -c "$$card" sset Capture 100%%; }'
ExecStart=/opt/pixel-frame/.venv/bin/python -u /opt/pixel-frame/listen.py --state-file /run/pixel-frame/voice-state --session-file /var/lib/pixel-frame-voice/session.json
Restart=always
# Without a microphone it fails to start; retry gently until one is plugged in.
RestartSec=30

[Install]
WantedBy=multi-user.target
UNIT

sed -i "s/@DISPLAY@/$DISPLAY_MODE/" /etc/systemd/system/pixel-frame-screen.service
systemctl daemon-reload
services="pixel-frame-screen pixel-frame-worker pixel-frame-connections"
[ "$VOICE" = yes ] && services="$services pixel-frame-voice"
systemctl enable -q $services
systemctl restart $services
rm -rf /tmp/pixel-frame-upload
systemctl --no-pager --lines=3 status $services | grep -E 'Active:|pixel-frame' || true
if [ "$DISPLAY_MODE" = matrix ] && { lsmod | grep -q snd_bcm2835 || ! grep -qw "isolcpus=3" /proc/cmdline; }; then
  echo "restart the Pi once: the LED panel needs its built-in sound off and core 3 to itself"
fi

# Wi-Fi fallback: with no known Wi-Fi around, the Pi opens its own "Patrick-setup"
# network, to pick a new Wi-Fi from a phone. Installed last and detached from this
# connection, because its first start can drop the Wi-Fi for a moment.
if ! dpkg -s comitup >/dev/null 2>&1; then
  systemd-run --unit=pixel-frame-comitup-install --collect --setenv=DEBIAN_FRONTEND=noninteractive sh -c \
    'apt-get update -qq && apt-get install -y -qq comitup && sed -i "s/^# *ap_name:.*/ap_name: Patrick-setup/" /etc/comitup.conf && systemctl restart comitup'
  echo "installing the Patrick-setup Wi-Fi fallback in the background (about 2 minutes)"
fi
REMOTE
