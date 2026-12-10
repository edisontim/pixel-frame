#!/usr/bin/env bash
# Sets up a Raspberry Pi to host the pixel frame, or updates it. Run from your Mac, in this folder:
#   ./scripts/setup-host.sh [user@]patrick.local [matrix|browser|tidbyt]
# A freshly flashed Pi needs only the Imager settings in the README ("Set up a new Pi").
# matrix (default): the LED panel on the Bonnet. browser: the test screen at
# http://patrick.local:8064. tidbyt: pushes to the Tidbyt.
# Services: the screen (root, Claude can't stop it), Claude's worker (user `claude`,
# no sudo), outside-service connections (user `connections`, holds their keys) and, when
# .env has OPENAI_API_KEY, voice listening (user `listener`). The voice service needs the
# Anthropic API key to send requests; only root and that service can read it, Claude's
# user cannot. The dashboard for phones (user `dashboard`, no keys) is at
# http://patrick.local; with no Wi-Fi it is the page to set the Wi-Fi up, on the Pi's own hotspot.
# The Pi is renamed to patrick: for one that still has another name, give that name once.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
cd "$(dirname "$0")/.."
host="${1:-patrick.local}"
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
model=models/hey_patrick.onnx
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
    ask.py listen.py front_desk.py quick_actions.py connections.py connect_screen.py wake_word.py speech_detector.py dashboard.py wifi.py history.py connection_catalogue.json "$model" requirements.txt fonts static examples favorites $upload_extras \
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
id dashboard >/dev/null 2>&1 || useradd --system --home-dir /var/lib/pixel-frame-dashboard --shell /usr/sbin/nologin dashboard
# The voice service's front desk and the dashboard may run quick_actions.py as Claude's user, and nothing else.
for user in listener dashboard; do
  echo "$user ALL=(claude) NOPASSWD: /opt/pixel-frame/.venv/bin/python /opt/pixel-frame/quick_actions.py *" > /etc/sudoers.d/pixel-frame-$user
  chmod 440 /etc/sudoers.d/pixel-frame-$user
  visudo -cqf /etc/sudoers.d/pixel-frame-$user
done
# What was said and done: the voice service and the dashboard append to it, Claude's user can't read it.
getent group pixel-frame-history >/dev/null || groupadd --system pixel-frame-history
install -d -o root -g pixel-frame-history -m 2770 /var/lib/pixel-frame-history
touch /var/lib/pixel-frame-history/history.jsonl
chgrp pixel-frame-history /var/lib/pixel-frame-history/history.jsonl
chmod 660 /var/lib/pixel-frame-history/history.jsonl
# Replaced by the history.
rm -f /var/lib/pixel-frame-voice/quick-actions.log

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
# The keyword spotter used before the trained wake word model: off machines set up earlier.
rm -rf /opt/pixel-frame/models/sherpa-onnx-kws-* /opt/pixel-frame/wake_words
/opt/pixel-frame/.venv/bin/pip uninstall -q -y sherpa-onnx sherpa-onnx-core 2>/dev/null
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

# The kernel reads the SD card by itself, so the first stage of the boot (the initramfs) is skipped: 4.5 s
# less at every start. Only set while this kernel has the SD card and its filesystem built in. A Pi that no
# longer starts after a system update: on the SD card, in another computer, set auto_initramfs=1 back in config.txt.
if grep -q '/mmc_block\.ko$' "/lib/modules/$(uname -r)/modules.builtin" && grep -q '/ext4\.ko$' "/lib/modules/$(uname -r)/modules.builtin"; then
  sed -i 's/^auto_initramfs=1$/auto_initramfs=0/' /boot/firmware/config.txt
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
@START@

[Service]
WorkingDirectory=/opt/pixel-frame
EnvironmentFile=/etc/pixel-frame/screen.env
ExecStart=/opt/pixel-frame/.venv/bin/python /opt/pixel-frame/screen.py --display @DISPLAY@ --scene /home/claude/current_scene.py --scene-user claude --voice-state /run/pixel-frame/voice-state --pairing-code-file /run/pixel-frame-dashboard/pairing-code --drawing-file /run/pixel-frame-dashboard/drawing --wifi-state-file /run/pixel-frame-wifi/state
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
SupplementaryGroups=audio pixel-frame-history
WorkingDirectory=/opt/pixel-frame
EnvironmentFile=/etc/pixel-frame/voice.env
StateDirectory=pixel-frame-voice
# Holds the voice state the screen reads for its listening dot.
RuntimeDirectory=pixel-frame
RuntimeDirectoryMode=0755
# The USB mic's recording volume all the way up: the wake word needs it. Done at every
# start, so a mic plugged in later, or a different one, gets it too.
ExecStartPre=-/bin/sh -c 'card=$$(arecord -l | sed -n "s/^card \\([0-9]*\\):.*/\\1/p" | head -1); [ -n "$$card" ] && { amixer -q -c "$$card" sset Mic 100%% || amixer -q -c "$$card" sset Capture 100%%; }'
ExecStart=/opt/pixel-frame/.venv/bin/python -u /opt/pixel-frame/listen.py --state-file /run/pixel-frame/voice-state --session-file /var/lib/pixel-frame-voice/session.json --history-file /var/lib/pixel-frame-history/history.jsonl
Restart=always
# Without a microphone it fails to start; retry gently until one is plugged in.
RestartSec=30

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/pixel-frame-dashboard.service <<'UNIT'
[Unit]
Description=Pixel frame dashboard for phones
Wants=network-online.target
After=network-online.target

[Service]
User=dashboard
SupplementaryGroups=pixel-frame-history
WorkingDirectory=/opt/pixel-frame
# Paired phones (hashes of their cookies): only this service can read them.
StateDirectory=pixel-frame-dashboard
StateDirectoryMode=0700
# The pairing code the screen shows, and what a phone draws: root and this service only, never Claude's user.
RuntimeDirectory=pixel-frame-dashboard
RuntimeDirectoryMode=0700
# Port 80, so the address needs no port: the one thing of root's this service may do.
AmbientCapabilities=CAP_NET_BIND_SERVICE
ExecStart=/opt/pixel-frame/.venv/bin/python /opt/pixel-frame/dashboard.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

# The LED panel starts as soon as the disk can be written, half a minute before the network: its loading
# picture is up for the rest of the boot. So none of a service's usual waits, and its stop at shutdown is
# spelled out. The other screens show nothing without the network, and wait for it.
screen_start='Wants=network-online.target\nAfter=network-online.target'
[ "$DISPLAY_MODE" = matrix ] && screen_start='DefaultDependencies=no\nAfter=systemd-remount-fs.service\nConflicts=shutdown.target\nBefore=shutdown.target'
sed -i -e "s/@DISPLAY@/$DISPLAY_MODE/" -e "s/^@START@$/$screen_start/" /etc/systemd/system/pixel-frame-screen.service

# No Wi-Fi: the Wi-Fi fallback (comitup) writes its state here on every change (HOTSPOT,
# CONNECTING or CONNECTED, nothing secret). On HOTSPOT the screen shows a QR code to join the
# Pi's own hotspot, and the dashboard the page to pick a Wi-Fi (wifi.py).
printf '#!/bin/sh\numask 022\nmkdir -p /run/pixel-frame-wifi && echo "$1" > /run/pixel-frame-wifi/state\n' > /usr/local/bin/pixel-frame-wifi-state
chmod 755 /usr/local/bin/pixel-frame-wifi-state
# The dashboard serves that page on port 80, so comitup's own page never starts.
mkdir -p /etc/systemd/system/comitup-web.service.d
printf '[Service]\nExecStart=\nExecStart=/bin/true\n' > /etc/systemd/system/comitup-web.service.d/pixel-frame.conf
# Only the dashboard (and root) may ask comitup to join or forget a Wi-Fi: comitup's own rule lets every
# program on the Pi, the scenes Claude writes included. The bus reads this folder after comitup's rule, so
# this one wins. Only what is asked of comitup is refused: what other services tell it (the name service
# reports to it) still arrives.
cat > /etc/dbus-1/system.d/pixel-frame-wifi.conf <<'RULE'
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN" "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <policy context="default">
    <deny send_destination="com.github.davesteele.comitup" send_type="method_call"/>
  </policy>
  <policy user="root">
    <allow send_destination="com.github.davesteele.comitup"/>
  </policy>
  <policy user="dashboard">
    <allow send_destination="com.github.davesteele.comitup"/>
  </policy>
</busconfig>
RULE
systemctl reload dbus

# The Pi answers to patrick.local. The connection this script came in on stays up through the rename.
if [ "$(hostname)" != patrick ]; then
  hostnamectl set-hostname patrick
  if grep -q '^127\.0\.1\.1' /etc/hosts; then sed -i 's/^127\.0\.1\.1.*/127.0.1.1\tpatrick/' /etc/hosts; else printf '127.0.1.1\tpatrick\n' >> /etc/hosts; fi
  # cloud-init, where the image has it, rewrites /etc/hosts at every boot from the name it was first given.
  [ ! -f /boot/firmware/user-data ] || sed -i 's/^hostname: .*/hostname: "patrick"/' /boot/firmware/user-data
  systemctl restart avahi-daemon
  echo "the Pi is now patrick.local: use that name from now on"
fi
systemctl daemon-reload
services="pixel-frame-screen pixel-frame-worker pixel-frame-connections pixel-frame-dashboard"
[ "$VOICE" = yes ] && services="$services pixel-frame-voice"
systemctl enable -q $services
systemctl restart $services
rm -rf /tmp/pixel-frame-upload
systemctl --no-pager --lines=3 status $services | grep -E 'Active:|pixel-frame' || true
if [ "$DISPLAY_MODE" = matrix ] && { lsmod | grep -q snd_bcm2835 || ! grep -qw "isolcpus=3" /proc/cmdline; }; then
  echo "restart the Pi once: the LED panel needs its built-in sound off and core 3 to itself"
fi

# Wi-Fi fallback: with no known Wi-Fi around, the Pi opens its own "Patrick-setup"
# network (the name wifi.py has too), to pick a new Wi-Fi from a phone. Installed and
# configured last and detached from this connection, because its start can drop the Wi-Fi
# for a moment.
# That network has a password, made on the Pi once and kept in comitup's settings, which only root reads
# from then on. It is shown nowhere but inside the QR code on the screen (wifi.py reads it there), so only
# someone who sees the screen can join and pick a Wi-Fi.
configure_comitup='set -e
grep -q "^ap_password: " /etc/comitup.conf || echo "ap_password: $(od -An -N6 -tx1 /dev/urandom | tr -d " \n")" >> /etc/comitup.conf
chmod 600 /etc/comitup.conf
sed -i -e "s/^# *ap_name:.*/ap_name: Patrick-setup/" -e "s|^#* *external_callback:.*|external_callback: /usr/local/bin/pixel-frame-wifi-state|" /etc/comitup.conf
systemctl restart comitup'
if ! dpkg -s comitup >/dev/null 2>&1; then
  systemd-run --unit=pixel-frame-comitup-install --collect --setenv=DEBIAN_FRONTEND=noninteractive sh -c \
    "apt-get update -qq && apt-get install -y -qq comitup && { $configure_comitup; }"
  echo "installing the Patrick-setup Wi-Fi fallback in the background (about 2 minutes)"
elif ! grep -q '^external_callback: /usr/local/bin/pixel-frame-wifi-state$' /etc/comitup.conf || ! grep -q '^ap_password: ' /etc/comitup.conf; then
  systemd-run --unit=pixel-frame-comitup-configure --collect sh -c "$configure_comitup"
  echo "connecting the Wi-Fi fallback to the screen and the dashboard: the Wi-Fi can drop for a moment"
fi
REMOTE
