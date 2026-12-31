"""One key that starts and stops the macro while the game is in front.

A Wayland program can't listen for keys in other windows, so the desktop is asked to do it (Sway, Hyprland,
or the small Sway of the game window). It's only set while Fischro is open: nothing is written to
your desktop's config. The desktop then sends Fischro a signal.
"""
import json
import os
import re
import signal
import socket
import subprocess
import sys

import macro

KEYS = ("F4", "F6", "F7", "F8", "F10", "Insert", "Home", "End", "Pause")
USUAL = "F8"


def ask(*command):
    """What the desktop answers, or None if it can't be asked."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=3)
        return done.stdout if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


class Hotkey:
    def __init__(self):
        self.key, self.undo = None, []
        # only signal this very program, in case it crashed and the key is still set
        me = os.getpid()
        name = re.sub(r"[^\w.-]", ".", os.path.basename(sys.argv[0])) or "python"
        self.press = f"grep -qs {name} /proc/{me}/cmdline && kill -USR1 {me}"

    @staticmethod
    def taken(key):
        """Does the key already do something in the desktop's own config?"""
        if os.environ.get("SWAYSOCK"):
            config = json.loads(ask("swaymsg", "-r", "-t", "get_config") or "{}").get("config", "")
            return bool(re.search(rf"^\s*bindsym\s+(--\S+\s+)*{key}\s", config, re.M | re.I))
        if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            binds = json.loads(ask("hyprctl", "-j", "binds") or "[]")
            return any(b.get("key", "").lower() == key.lower() and not b.get("modmask") for b in binds)
        return False

    def set(self, key):
        """Use this key (None = no key). Returns what went wrong, or None."""
        self.clear()
        if not key:
            return None
        if key not in KEYS:
            return f"{key} can't be used as the start/stop key."
        if self.taken(key):
            return f"{key} already does something on your desktop. Pick another start/stop key in the settings."
        if os.environ.get("SWAYSOCK"):
            good = ask("swaymsg", f"bindsym --no-repeat {key} exec {self.press}") is not None
            self.undo.append(lambda: ask("swaymsg", f"unbindsym {key}"))
        elif os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            good = (ask("hyprctl", "keyword", "bind", f",{key},exec,{self.press}") or "").strip() == "ok"
            self.undo.append(lambda: ask("hyprctl", "keyword", "unbind", f",{key}"))
        elif macro.window_open():
            good = macro.window_sway(f"bindsym --no-repeat {key} exec {self.press}").returncode == 0
            self.undo.append(lambda: macro.window_sway(f"unbindsym {key}"))
        else:
            return "The start/stop key works on Sway, on Hyprland and in the game window."
        if not good:
            self.undo = []
            return f"Your desktop didn't accept {key} as the start/stop key."
        self.key = key
        return None

    def clear(self):
        for undo in self.undo:
            undo()
        self.key, self.undo = None, []


def listen():
    """Two connected sockets: the first gets a byte for every press. (Qt doesn't notice signals by itself.)"""
    ours, theirs = socket.socketpair()
    for s in (ours, theirs):
        s.setblocking(False)
    signal.signal(signal.SIGUSR1, lambda *_: None)
    signal.set_wakeup_fd(theirs.fileno(), warn_on_full_buffer=False)
    return ours, theirs
