"""Setting up the Wi-Fi: what the screen and the dashboard need from the Wi-Fi fallback (comitup).

With no known Wi-Fi around, comitup opens the hotspot "Patrick-setup" and runs
/usr/local/bin/pixel-frame-wifi-state, which writes the state file read here. The screen then
shows a code that puts a phone on that hotspot, and the dashboard shows the page to pick a Wi-Fi.
The hotspot has a password that only that code carries: who cannot see the screen cannot join.

As a command it talks to comitup for the dashboard. It runs under the system's Python, which
has the D-Bus library comitup itself uses; the dashboard's own Python does not:
    /usr/bin/python3 wifi.py networks   prints the networks around, as JSON
    /usr/bin/python3 wifi.py connect    joins the network in the JSON on standard input, so
                                        the password is in no command line
"""
import json
import os
import sys
import time

STATE_FILE = "/run/pixel-frame-wifi/state"
# The hotspot's name: the same as ap_name in scripts/setup-host.sh.
SETUP_NETWORK = "Patrick-setup"
# Starting up, comitup passes through the hotspot state for a moment before it tries the known Wi-Fi.
SETTLE_SECONDS = 3
# comitup's settings, where scripts/setup-host.sh gave the hotspot its password. Only root reads them.
COMITUP_SETTINGS = "/etc/comitup.conf"


def needs_wifi_setup(state_file=STATE_FILE):
    """True while Patrick has no Wi-Fi and runs its own hotspot."""
    try:
        return open(state_file).read().strip() == "HOTSPOT" and time.time() - os.path.getmtime(state_file) > SETTLE_SECONDS
    except OSError:
        return False


def setup_password(settings_file=COMITUP_SETTINGS):
    """The hotspot's password, or None when it has none: comitup leaves the hotspot open unless its ap_password has 8 to 63 characters."""
    try:
        with open(settings_file) as settings:
            for line in settings:
                name, _, value = line.partition(":")
                if name.strip() == "ap_password" and 8 <= len(value.strip()) <= 63:
                    return value.strip()
    except OSError:
        pass
    return None


def main():
    import dbus  # only the system's Python has it
    comitup = dbus.Interface(dbus.SystemBus().get_object("com.github.davesteele.comitup", "/com/github/davesteele/comitup"),
                             "com.github.davesteele.comitup")
    if sys.argv[1:] == ["networks"]:
        print(json.dumps([{key: str(value) for key, value in network.items()} for network in comitup.access_points()]))
    elif sys.argv[1:] == ["connect"]:
        request = json.load(sys.stdin)
        comitup.connect(request["ssid"], request["password"])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
