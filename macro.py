#!/usr/bin/env python3
import argparse
import io
import json
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

import camera
from casting import Caster
from steering import Planner

CONFIG = Path(__file__).with_name("reel_config.json")
FISH_COLOR = [64, 72, 81]


# Environment for commands that act on the game. None = the normal desktop; while the game runs
# in its own window (see use_window) it points at the small Sway in there.
_game = {"env": None}


def run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, timeout=5, env=_game["env"]).stdout


def grab(geom):
    return Image.open(io.BytesIO(run(["grim", "-g", geom, "-t", "ppm", "-"]))).convert("RGB")


def load_config():
    return json.loads(CONFIG.read_text()) if CONFIG.exists() else {}


def save_config(cfg):
    CONFIG.write_text(json.dumps(cfg, indent=2))
    print(f"Saved {CONFIG}. It will be reused every time.")


SELECTOR = r"""
import sys, gi
gi.require_version("Gtk", "3.0"); gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GdkPixbuf
try:
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import GtkLayerShell as Layer
    overlay = Layer.is_supported()
except (ImportError, ValueError):
    overlay = False
shot, ox, oy, ow, oh = sys.argv[1], *map(int, sys.argv[2:6])
pix = GdkPixbuf.Pixbuf.new_from_file(shot).scale_simple(ow, oh, GdkPixbuf.InterpType.BILINEAR)
win = Gtk.Window(title="fisch-freeze")
area = Gtk.DrawingArea()
win.add(area)
drag = {"a": None, "b": None}
def draw(w, cr):
    Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0); cr.paint()
    cr.set_source_rgba(0, 0, 0, 0.25); cr.paint()
    if drag["a"] and drag["b"]:
        (x1, y1), (x2, y2) = drag["a"], drag["b"]
        x, y, w2, h2 = min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)
        Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0); cr.rectangle(x, y, w2, h2); cr.fill()
        cr.set_source_rgb(1, 0.2, 0.8); cr.set_line_width(2); cr.rectangle(x, y, w2, h2); cr.stroke()
def press(w, e): drag["a"] = drag["b"] = (e.x, e.y); area.queue_draw()
def motion(w, e):
    if drag["a"]: drag["b"] = (e.x, e.y); area.queue_draw()
def release(w, e):
    (x1, y1), (x2, y2) = drag["a"], (e.x, e.y)
    if abs(x2 - x1) > 3 and abs(y2 - y1) > 3:
        print(f"{ox + int(min(x1, x2))},{oy + int(min(y1, y2))} {int(abs(x2 - x1))}x{int(abs(y2 - y1))}")
        Gtk.main_quit()
    else:
        drag["a"] = drag["b"] = None; area.queue_draw()
def key(w, e):
    if e.keyval == Gdk.KEY_Escape: sys.exit(1)
area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                | Gdk.EventMask.POINTER_MOTION_MASK)
area.connect("draw", draw); area.connect("button-press-event", press)
area.connect("motion-notify-event", motion); area.connect("button-release-event", release)
win.connect("key-press-event", key); win.connect("destroy", lambda *_: sys.exit(1))
disp = win.get_display()
mon = next((i for i in range(disp.get_n_monitors())
            if (disp.get_monitor(i).get_geometry().x, disp.get_monitor(i).get_geometry().y) == (ox, oy)),
           None)
if overlay:
    # Sits on top of everything, so the game is never resized or moved.
    Layer.init_for_window(win)
    Layer.set_namespace(win, "fisch-freeze")
    Layer.set_layer(win, Layer.Layer.OVERLAY)
    for edge in (Layer.Edge.TOP, Layer.Edge.BOTTOM, Layer.Edge.LEFT, Layer.Edge.RIGHT):
        Layer.set_anchor(win, edge, True)
    Layer.set_exclusive_zone(win, -1)
    Layer.set_keyboard_mode(win, Layer.KeyboardMode.EXCLUSIVE)
    if mon is not None:
        Layer.set_monitor(win, disp.get_monitor(mon))
win.show_all()
if not overlay:
    if mon is not None:
        win.fullscreen_on_monitor(win.get_screen(), mon)
    else:
        win.fullscreen()
win.get_window().set_cursor(Gdk.Cursor.new_from_name(win.get_display(), "crosshair"))
Gtk.main()
"""


def select_frozen(r):
    cx, cy = r["x"] + r["width"] // 2, r["y"] + r["height"] // 2
    o = next(o for o in outputs()
             if o["x"] <= cx < o["x"] + o["width"] and o["y"] <= cy < o["y"] + o["height"])
    shot = Path("/tmp") / f"fisch-freeze-{os.getpid()}.png"
    subprocess.run(["grim", "-o", o["name"], str(shot)], check=True, env=_game["env"])
    focus_output(o["name"])
    was_full = compositor() == "sway" and (sway_sober_node() or {}).get("fullscreen_mode")
    try:
        proc = subprocess.Popen([sys.executable, "-c", SELECTOR, str(shot), str(o["x"]),
                                 str(o["y"]), str(o["width"]), str(o["height"])],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env=_game["env"])
        if compositor() == "sway":
            for _ in range(20):
                time.sleep(0.1)
                if proc.poll() is not None:
                    break
                if '"fisch-freeze"' in run(["swaymsg", "-t", "get_tree"]).decode():
                    sway(f'[title="^fisch-freeze$"] fullscreen disable, '
                         f'move container to output {o["name"]}, focus, fullscreen enable')
                    break
        stdout, stderr = proc.communicate()
        out = subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
    finally:
        shot.unlink(missing_ok=True)
        focus_sober()
        if was_full:
            sway(f'[app_id="{SOBER}"] fullscreen enable')
    if out.returncode != 0 or not out.stdout.strip():
        raise subprocess.CalledProcessError(out.returncode, "selector", out.stderr)
    return out.stdout.strip()


def setup_reel(cfg):
    print("REEL setup. Get to a reel so the reel bar is on screen.")
    for i in range(3, 0, -1):
        print(f"\r  freezing the screen in {i}...", end="", flush=True)
        time.sleep(1)
    print()
    print("Screen frozen: drag a box around the whole reel bar (Esc to cancel).")
    try:
        r = sober_rect()
        if not r:
            sys.exit("Couldn't find the Roblox (Sober) window.")
        geom = select_frozen(r)
        pos, size = geom.split(" ")
        x, y = map(int, pos.split(","))
        w, h = map(int, size.split("x"))
        cfg["reel_box"] = [(x - r["x"]) / r["width"], (y - r["y"]) / r["height"],
                           w / r["width"], h / r["height"]]
        cfg.pop("region", None)
    except subprocess.CalledProcessError:
        sys.exit("Setup cancelled.")
    save_config(cfg)


def setup(which="all"):
    cfg = load_config()
    if which in ("all", "reel"):
        setup_reel(cfg)
    print("Change later with: ./macro.py setup")
    return cfg


def save_setup(name):
    cfg = load_config()
    if "reel_box" not in cfg:
        sys.exit("Nothing to save yet. Run ./macro.py setup first.")
    saves = cfg.setdefault("saves", {})
    replaced = name in saves
    saves[name] = cfg["reel_box"]
    save_config(cfg)
    print(f"{'Replaced' if replaced else 'Added'} save '{name}'. Use it with: ./macro.py load {name}")


def load_setup(name):
    cfg = load_config()
    if name not in cfg.get("saves", {}):
        print(f"No save called '{name}'.")
        list_setups()
        sys.exit(1)
    cfg["reel_box"] = cfg["saves"][name]
    save_config(cfg)
    print(f"Now using save '{name}'.")


def list_setups():
    cfg = load_config()
    saves = cfg.get("saves", {})
    if not saves:
        print("No saves yet. Make one with: ./macro.py save NAME")
        return
    print("Saved setups:")
    for name, box in saves.items():
        print(f"  {name}{'  (in use)' if box == cfg.get('reel_box') else ''}")


def fish_mask(arr, color, tol, row=None):
    h = arr.shape[0]
    ys = [h // 3, h // 2, (2 * h) // 3] if row is None else [max(0, row - 4), row, min(h - 1, row + 4)]
    rows = arr[ys].astype(int)
    near = (np.abs(rows - np.array(color)) <= tol).all(axis=2)
    blue = (rows[..., 2] >= rows[..., 0] + 8) & (rows[..., 2] >= rows[..., 1])
    return (near & blue).any(axis=0)


def bright_mask(arr, brown=False):
    a = arr.astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mask = (r > 190) & (g > 180) & (b > 110)
    if brown:
        mask |= (r > 60) & (r < 180) & (r - g >= 15) & (r - b >= 22) & (g < 150)
    return mask


def bar_in_row(mask_row, need, piece):
    m = np.concatenate([[False], mask_row, [False]]).astype(np.int8)
    d = np.diff(m)
    starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
    keep = (ends - starts) >= piece
    starts, ends = starts[keep], ends[keep]
    if not len(starts) or (ends - starts).max() < need:
        return None
    return int(starts[0]), int(ends[-1] - 1)


def find_bar(arr, brown=False, near=None):
    """Search every other row of the strip for a solid white bar; if several rows have one,
    take the one nearest the middle (where the bar was when you ran setup), or nearest this row.
    brown=True also accepts the brown bar you get when the fish is outside it (only used
    while already reeling, so brown scenery can't start a fake reel)."""
    mask = bright_mask(arr, brown)
    dark = arr.max(axis=2) < 60
    need = max(8, int(arr.shape[1] * 0.06))
    piece = max(3, int(arr.shape[1] * 0.015))
    mid = arr.shape[0] / 2 if near is None else near
    best = None
    for y in range(0, arr.shape[0], 2):
        hit = bar_in_row(mask[y], need, piece)
        if not hit:
            continue
        # the real bar sits in the dark reel track; the catch popup/scenery doesn't
        out = np.r_[dark[y, :hit[0]], dark[y, hit[1] + 1:]]
        if len(out) and out.mean() < 0.5:
            continue
        if best is None or abs(y - mid) < abs(best[2] - mid):
            best = (hit[0], hit[1], y)
    return best


YDO = "9011:26214:ydotoold_virtual_device"
_isolated = {"on": False, "checked": 0.0}


def isolated(fresh=False):
    """True if the macro's input device is on its own seat. Asks Sway, so it's right even if
    isolate was turned on or off somewhere else."""
    if not os.environ.get("SWAYSOCK"):
        return False
    if fresh or time.time() - _isolated["checked"] > 2:
        _isolated["checked"] = time.time()
        try:
            seats = json.loads(subprocess.run(["swaymsg", "-t", "get_seats", "-r"], check=True,
                                              capture_output=True, timeout=5).stdout)
            _isolated["on"] = any(s["name"] == "macro" and any(d["identifier"] == YDO
                                  for d in s["devices"]) for s in seats)
        except (subprocess.SubprocessError, OSError, ValueError):
            pass  # keep the last answer
    return _isolated["on"]


def macro_seat():
    return "macro" if isolated() and not in_window() else "seat0"


def own_input():
    """True if the macro has its own mouse and keyboard, so yours stay free."""
    return in_window() or isolated()


_audio = {"on": False, "checked": 0.0}


def private_audio():
    """True if the game's sound has its own channel, which other apps can't disturb."""
    if time.time() - _audio["checked"] > 2:
        _audio["checked"] = time.time()
        try:
            sinks = run(["pactl", "list", "short", "sinks"]).decode().splitlines()
            _audio["on"] = any(line.split("\t")[1:2] == ["fisch"] for line in sinks)
        except (subprocess.SubprocessError, OSError):
            _audio["on"] = False
    return _audio["on"]


def load_audio(mute=False):
    run(["pactl", "load-module", "module-null-sink", "sink_name=fisch",
         "sink_properties=device.description=Fisch"])
    if not mute:
        # play the private channel on your normal output too, so you still hear the game
        run(["pactl", "load-module", "module-loopback", "source=fisch.monitor",
             "latency_msec=30"])
    move_sober_audio("fisch")
    _audio["checked"] = 0.0


def set_mute(mute):
    """Hear the private channel or not. The macro hears it either way."""
    loops = [line.split("\t")[0] for line in
             run(["pactl", "list", "short", "modules"]).decode().splitlines()
             if "module-loopback" in line and "source=fisch.monitor" in line]
    if mute:
        for number in loops:
            subprocess.run(["pactl", "unload-module", number], capture_output=True)
    elif not loops and private_audio():
        run(["pactl", "load-module", "module-loopback", "source=fisch.monitor",
             "latency_msec=30"])


def unload_audio():
    """Remove the private audio channel, if there is one."""
    ours = []
    for line in run(["pactl", "list", "short", "modules"]).decode().splitlines():
        number, name, args = (line.split("\t") + ["", ""])[:3]
        args = args.split()  # some modules' settings run over several lines: those match nothing
        if name == "module-loopback" and "source=fisch.monitor" in args:
            ours.insert(0, number)
        elif name == "module-null-sink" and "sink_name=fisch" in args:
            ours.append(number)
    if ours:
        move_sober_audio(run(["pactl", "get-default-sink"]).decode().strip())
        for number in ours:
            subprocess.run(["pactl", "unload-module", number], capture_output=True)
        _audio["checked"] = 0.0


def isolate_on(mute=False):
    if compositor() != "sway":
        sys.exit("This needs Sway. On other desktops, use './macro.py window' instead.")
    if window_open():
        sys.exit("The game is already isolated in its own window.")
    unload_audio()
    sway("reload")
    time.sleep(1.5)
    sway(f'seat macro attach "{YDO}"')
    time.sleep(0.3)
    if not isolated(fresh=True):
        sys.exit("Couldn't isolate: the macro's input device wasn't found. Is ydotool running?")
    load_audio(mute)
    if mute:
        print("Game audio is muted for you (the macro still hears the jingle).")
    else:
        print("You still hear the game. To mute it: './macro.py isolate --mute'.")
    print("Undo: './macro.py unisolate' or Super+Shift+C.")
    print("Isolated: the macro has its own seat, your mouse and keyboard stay normal.")


def move_sober_audio(sink):
    inputs = json.loads(run(["pactl", "-f", "json", "list", "sink-inputs"]))
    for i in inputs:
        if "sober" in json.dumps(i.get("properties", {})).lower():
            subprocess.run(["pactl", "move-sink-input", str(i["index"]), sink])


def isolate_off():
    if compositor() == "sway":
        sway("reload")
    unload_audio()
    _isolated["checked"] = 0.0
    print("Back to normal: one seat, normal audio.")


SOBER = "org.vinegarhq.Sober"


# Game window: a small Sway running as a normal window on any desktop, with
# Roblox inside. Commands talk to that Sway, so the real desktop doesn't matter.
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
WINDOW_SOCK = RUNTIME / "fisch-sway.sock"
WINDOW_DISPLAY = RUNTIME / "fisch-sway.display"
WINDOW_LOG = RUNTIME / "fisch-sway.log"
WINDOW_MOUSE = RUNTIME / "fisch-sway.mouse"  # the sensitivity, only there if the mouse fix is on
WINDOW_GAME = RUNTIME / "fisch-sway.game"  # which running Sober was started in the window
MOUSE_FIX = Path(__file__).with_name("window_mouse.c")
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "fischro"
SENSITIVITY = 0.5
WINDOW_CONFIG = """\
xwayland disable
default_border none
for_window [app_id="{sober}"] fullscreen enable
exec echo "$WAYLAND_DISPLAY" > "{display}"
exec env -u DISPLAY -u LD_PRELOAD {game} 3>"{game_id}"
{size}"""


def in_window():
    return _game["env"] is not None


def window_sway(*args):
    try:
        return subprocess.run(["swaymsg", "-s", str(WINDOW_SOCK), *args],
                              capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(args, 1, "", "")


def window_open():
    if not WINDOW_SOCK.exists() or not WINDOW_DISPLAY.exists():
        return False
    out = window_sway("-t", "get_outputs", "-r")
    # closing the window from the desktop leaves Sway running with no screens
    return out.returncode == 0 and bool(json.loads(out.stdout or "[]"))


def use_window():
    """Act on the game window if it's open, else on the normal desktop."""
    _game["env"] = {**os.environ, "SWAYSOCK": str(WINDOW_SOCK),
                    "WAYLAND_DISPLAY": WINDOW_DISPLAY.read_text().strip()} if window_open() else None


def sobers():
    """IDs of every running Sober. It keeps running for a while after its window is closed."""
    try:
        out = subprocess.run(["flatpak", "ps", "--columns=instance,application"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.split()[0] for line in out.splitlines() if line.split()[1:] == [SOBER]]


def window_sober():
    """ID of the Sober that was started in the game window, if it's still running."""
    try:
        game = WINDOW_GAME.read_text().strip()
    except OSError:
        return None
    return game if game in sobers() else None


def sober_running():
    return bool(sobers())


def close_sober(game, wait=0.0):
    """Stop one Sober, after giving it some time to close by itself."""
    def closed(seconds):
        end = time.time() + seconds
        while game in sobers():
            if time.time() > end:
                return False
            time.sleep(0.1)
        return True

    if not closed(wait):
        subprocess.run(["flatpak", "kill", game], capture_output=True, timeout=10)
        closed(3)


def set_sensitivity(value):
    """Works while the game window is open too."""
    with open(WINDOW_MOUSE, "r+b" if WINDOW_MOUSE.exists() else "wb") as f:
        f.write(struct.pack("=f", min(20, max(0.01, value))))


def set_scroll(value):
    """Your scroll wheel in the game window. The macro's own zooming isn't changed."""
    for i in json.loads(window_sway("-t", "get_inputs", "-r").stdout or "[]"):
        if i["type"] == "pointer" and "virtual" not in i["identifier"]:
            window_sway(f'input "{i["identifier"]}" scroll_factor {value}')


def set_window_size(size):
    return window_sway(f"output * mode --custom {size}")


def mouse_fix():
    """Path of Sway and the environment that loads the mouse fix into it. Sway is copied, since
    the installed one has extra rights and ignores add-ons."""
    real, cc = shutil.which("sway"), shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    sway_copy, fix = CACHE / "sway", CACHE / "window_mouse.so"
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        if not fix.exists() or fix.stat().st_mtime < MOUSE_FIX.stat().st_mtime:
            if not cc:
                raise OSError("a C compiler is needed, for example gcc")
            tmp = fix.with_suffix(f".{os.getpid()}")
            subprocess.run([cc, "-shared", "-fPIC", "-O2", str(MOUSE_FIX), "-o", str(tmp), "-ldl"],
                           check=True, capture_output=True, timeout=60)
            tmp.replace(fix)
        new = Path(real).stat()
        if not sway_copy.exists() or (sway_copy.stat().st_size, int(sway_copy.stat().st_mtime)) \
                != (new.st_size, int(new.st_mtime)):
            tmp = sway_copy.with_suffix(f".{os.getpid()}")
            shutil.copy2(real, tmp)
            os.chmod(tmp, 0o700)
            try:
                os.removexattr(tmp, "security.capability")
            except OSError:
                pass
            tmp.replace(sway_copy)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"The camera will be too fast in the game window: couldn't build the mouse fix ({e}).")
        return real, {}
    return str(sway_copy), {"LD_PRELOAD": str(fix), "FISCH_SENSITIVITY": str(WINDOW_MOUSE)}


def window_on(game=f"flatpak run --instance-id-fd=3 {SOBER}", sensitivity=SENSITIVITY, scroll=1.0, size=None,
              mute=False, close_roblox=False):
    if window_open():
        sys.exit("The game window is already open.")
    if not shutil.which("flatpak"):
        sys.exit("Flatpak wasn't found. It's needed to start Roblox (Sober).")
    if not shutil.which("sway"):
        sys.exit("The game window needs Sway installed (you don't have to log in to it).")
    if not os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
        sys.exit("No desktop found.")
    window_off()  # what's left of a window that was closed from the desktop
    if close_roblox:
        for other in sobers():
            close_sober(other)
    for _ in range(25):
        if not sober_running():
            break
        time.sleep(0.2)
    else:
        sys.exit("Roblox is already running, maybe in the background. Close it first, or add "
                 "--close-roblox.")
    config = RUNTIME / "fisch-sway.conf"
    config.write_text(WINDOW_CONFIG.format(
        sober=SOBER, display=WINDOW_DISPLAY, game=game, game_id=WINDOW_GAME,
        size=f"output * mode --custom {size}\n" if size else ""))
    env = {**os.environ, "SWAYSOCK": str(WINDOW_SOCK)}
    env.setdefault("WLR_BACKENDS", "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11")
    program, fix = mouse_fix()
    env |= fix
    if fix:
        set_sensitivity(sensitivity)
    if env["WLR_BACKENDS"] == "x11":
        env["FISCH_ONLY_POSITIONS"] = "1"
    with open(WINDOW_LOG, "w") as log:
        proc = subprocess.Popen([program, "-c", str(config)], env=env, stdout=log, stderr=log,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(50):
        time.sleep(0.2)
        if proc.poll() is not None:
            break
        if window_open():
            set_scroll(scroll)
            try:
                unload_audio()
                load_audio(mute)
            except (subprocess.SubprocessError, OSError, ValueError):
                print("Couldn't give the game its own sound channel, so other sounds may "
                      "confuse the rods that listen.")
            print("Roblox is starting in its own window. Keep that window visible.")
            return
    window_off()
    sys.exit(f"The game window didn't open. Details: {WINDOW_LOG}")


def window_off():
    if WINDOW_SOCK.exists():
        window_sway("exit")
        for _ in range(20):
            if not WINDOW_SOCK.exists():
                break
            time.sleep(0.1)
    # Sober stays in the background without its window, and then Roblox couldn't be opened again
    left = window_sober()
    if left:
        close_sober(left, wait=2)
    WINDOW_GAME.unlink(missing_ok=True)
    WINDOW_SOCK.unlink(missing_ok=True)
    WINDOW_DISPLAY.unlink(missing_ok=True)
    WINDOW_MOUSE.unlink(missing_ok=True)
    _game["env"] = None


def window_close():
    window_off()
    if not isolated(fresh=True):  # isolate on the normal desktop still needs its sound channel
        try:
            unload_audio()
        except (subprocess.SubprocessError, OSError, ValueError):
            pass
    print("Game window closed.")


class WindowInput:
    """Types and moves the mouse in the game window only, using Wayland's virtual-keyboard
    and virtual-pointer protocols.

    ydotool can't do this: it acts on whatever is focused on the real desktop.
    """

    KEYMAP = (b'xkb_keymap { xkb_keycodes { include "evdev" }; xkb_types { include "complete" }; '
              b'xkb_compat { include "complete" }; xkb_symbols { include "pc+us+inet(evdev)" }; };\0')
    # numbered in the order they are created, as Wayland requires
    REGISTRY, SYNC, SEAT, MANAGER, POINTERS, KEYBOARD, POINTER = 2, 3, 4, 5, 6, 7, 8

    def __init__(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(2)
        self.sock.connect(str(RUNTIME / WINDOW_DISPLAY.read_text().strip()))
        self.next_id = self.SYNC
        self._send(1, 1, struct.pack("=I", self.REGISTRY))
        found = self._sync()
        for name, new_id in (("wl_seat", self.SEAT),
                             ("zwp_virtual_keyboard_manager_v1", self.MANAGER),
                             ("zwlr_virtual_pointer_manager_v1", self.POINTERS)):
            if name not in found:
                raise OSError(f"{name} not available")
            text = name.encode() + b"\0"
            text += b"\0" * (-len(text) % 4)
            self._send(self.REGISTRY, 0, struct.pack("=II", found[name], len(name) + 1) + text
                       + struct.pack("=II", 1, new_id))
        self._send(self.MANAGER, 0, struct.pack("=II", self.SEAT, self.KEYBOARD))
        fd = os.memfd_create("fisch-keymap")
        try:
            os.write(fd, self.KEYMAP)
            self._send(self.KEYBOARD, 0, struct.pack("=II", 1, len(self.KEYMAP)), fd)
        finally:
            os.close(fd)
        self._send(self.POINTERS, 0, struct.pack("=II", self.SEAT, self.POINTER))
        self.next_id = self.POINTER + 1
        self._sync()
        time.sleep(0.3)  # let the game notice its new mouse, or the first click is lost

    def _send(self, obj, opcode, body=b"", fd=None):
        msg = struct.pack("=II", obj, (len(body) + 8) << 16 | opcode) + body
        if fd is None:
            self.sock.sendall(msg)
        else:
            socket.send_fds(self.sock, [msg], [fd])

    def _read(self, n):
        data = b""
        while len(data) < n:
            part = self.sock.recv(n - len(data))
            if not part:
                raise OSError("game window closed")
            data += part
        return data

    def _sync(self):
        """Wait until Sway has handled everything sent so far; returns the globals seen."""
        done, found = self.next_id, {}
        self._send(1, 0, struct.pack("=I", done))
        while True:
            obj, head = struct.unpack("=II", self._read(8))
            body = self._read((head >> 16) - 8)
            if obj == 1 and head & 0xFFFF == 0:
                raise OSError(f"Wayland error: {body[12:].rstrip(bytes(1)).decode(errors='replace')}")
            if obj == done:
                return found
            if obj == self.REGISTRY and head & 0xFFFF == 0:
                name, size = struct.unpack("=II", body[:8])
                found.setdefault(body[8:8 + size - 1].decode(), name)

    @staticmethod
    def _now():
        return int(time.monotonic() * 1000) & 0xFFFFFFFF

    def key(self, code, down):
        self._send(self.KEYBOARD, 1, struct.pack("=III", self._now(), code, int(down)))
        self._sync()

    def button(self, down):
        left = 0x110
        self._send(self.POINTER, 2, struct.pack("=III", self._now(), left, int(down)))
        self._send(self.POINTER, 4)
        self._sync()

    def move(self, x, y):
        try:  # undo the sensitivity: it's for your mouse, the macro needs exact distances
            scale = 256 / struct.unpack("=f", WINDOW_MOUSE.read_bytes())[0]
        except (OSError, struct.error):
            scale = 256
        self._send(self.POINTER, 0, struct.pack("=Iii", self._now(), round(x * scale),
                                                round(y * scale)))
        self._send(self.POINTER, 4)
        self._sync()

    def scroll(self, steps):
        """Positive = up, like ydotool."""
        self._send(self.POINTER, 5, struct.pack("=I", 0))
        self._send(self.POINTER, 7, struct.pack("=IIii", self._now(), 0, -steps * 15 * 256, -steps))
        self._send(self.POINTER, 4)
        self._sync()


_window_input = None
_window_lock = threading.Lock()  # reeling and shaking come from different threads


def window_input(action, *args):
    """Do something in the game window, connecting to it first if needed."""
    global _window_input
    with _window_lock:
        try:
            _window_input = _window_input or WindowInput()
            getattr(_window_input, action)(*args)
        except OSError:
            _window_input = None
            raise


def compositor():
    if in_window() or os.environ.get("SWAYSOCK"):
        return "sway"
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    sys.exit("Open the game with './macro.py window' first (needed on every desktop "
             "except Sway and Hyprland).")


def sway(cmd):
    try:
        return subprocess.run(["swaymsg", cmd], capture_output=True, text=True, timeout=3,
                              env=_game["env"])
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", "timeout")


def hypr(*args):
    try:
        return subprocess.run(["hyprctl", *args], capture_output=True, text=True, timeout=3)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", "timeout")


def hypr_json(what):
    return json.loads(hypr("-j", what).stdout or "null")


def sway_sober_node():
    stack = [json.loads(run(["swaymsg", "-t", "get_tree", "-r"]))]
    while stack:
        n = stack.pop()
        if n.get("app_id") == SOBER:
            return n
        stack += n.get("nodes", []) + n.get("floating_nodes", [])
    return None


def sober_rect():
    if compositor() == "sway":
        n = sway_sober_node()
        return n["rect"] if n else None
    for c in hypr_json("clients") or []:
        if c.get("class") == SOBER:
            return {"x": c["at"][0], "y": c["at"][1], "width": c["size"][0], "height": c["size"][1]}
    return None


def outputs():
    if compositor() == "sway":
        return [{"name": o["name"], **o["rect"]}
                for o in json.loads(run(["swaymsg", "-t", "get_outputs", "-r"])) if o.get("active")]
    return [{"name": m["name"], "x": m["x"], "y": m["y"],
             "width": round(m["width"] / m.get("scale", 1)),
             "height": round(m["height"] / m.get("scale", 1))}
            for m in hypr_json("monitors") or []]


def focus_output(name):
    if compositor() == "sway":
        sway(f"focus output {name}")
    else:
        hypr("dispatch", "focusmonitor", name)


def focus_sober():
    if compositor() == "sway":
        sway(f'[app_id="{SOBER}"] focus')
    else:
        hypr("dispatch", "focuswindow", f"class:^({re.escape(SOBER)})$")


def cursor_to(x, y):
    if compositor() == "sway":
        sway(f"seat {macro_seat()} cursor set {x} {y}")
    else:
        hypr("dispatch", "movecursor", str(x), str(y))


def mouse_button(down):
    if in_window():
        try:
            window_input("button", down)
        except OSError:
            pass  # the window lets go of the button when the connection drops
    elif compositor() == "sway":
        sway(f"seat {macro_seat()} cursor {'press' if down else 'release'} button1")
    else:
        try:
            subprocess.run(["ydotool", "click", "0x40" if down else "0x80"],
                           capture_output=True, timeout=2)
        except subprocess.TimeoutExpired:
            pass


_aim = {"xy": None, "checked": 0.0}


def aim_at_game():
    if time.time() - _aim["checked"] > 1.0:
        _aim["checked"] = time.time()
        r = sober_rect()
        if r:
            _aim["xy"] = (r["x"] + r["width"] // 2, r["y"] + r["height"] // 2)
    if _aim["xy"]:
        cursor_to(*_aim["xy"])


KEY_ENTER = 28
KEY_LEFT, KEY_RIGHT = 105, 106  # turn the Roblox camera
INPUT = {"last": time.time()}


def sober_has_focus():
    if compositor() == "hyprland":
        return (hypr_json("activewindow") or {}).get("class") == SOBER
    n = sway_sober_node()
    seats = json.loads(run(["swaymsg", "-t", "get_seats", "-r"]))
    return n is not None and any(s["name"] == macro_seat() and s.get("focus") == n["id"]
                                 for s in seats)


_warned = {"focus": 0.0}


def press_key(code):
    if not sober_has_focus():
        if time.time() - _warned["focus"] > 5:
            _warned["focus"] = time.time()
            print("\n  Roblox doesn't have focus: skipping key press so it can't type elsewhere")
        return
    try:
        if in_window():
            send_key(code, True)
            time.sleep(0.02)
            send_key(code, False)
        else:
            subprocess.run(["ydotool", "key", f"{code}:1", f"{code}:0"],
                           capture_output=True, timeout=2)
        INPUT["last"] = time.time()
    except (OSError, subprocess.TimeoutExpired):
        pass


def send_key(code, down):
    if in_window():
        window_input("key", code, down)
    else:
        subprocess.run(["ydotool", "key", f"{code}:{int(down)}"], capture_output=True, timeout=2)


def hold_key(code, seconds):
    """Hold a key down, always letting go again. False if Roblox doesn't have focus."""
    if not sober_has_focus():
        return False
    try:
        send_key(code, True)
        time.sleep(seconds)
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        for _ in range(3):
            try:
                send_key(code, False)
                break
            except (OSError, subprocess.TimeoutExpired):
                pass
    INPUT["last"] = time.time()
    return True


def mouse_move(x, y, wheel=False):
    try:
        if in_window():
            window_input("scroll", y) if wheel else window_input("move", x, y)
        else:
            subprocess.run(["ydotool", "mousemove", *(["-w"] if wheel else []), "--",
                            str(x), str(y)], capture_output=True, timeout=2)
        INPUT["last"] = time.time()
    except (OSError, subprocess.TimeoutExpired):
        pass


def tilt_up(degrees):
    """Tilt the camera up from looking straight down, checking on screen how far it really went,
    since that depends on your Roblox and mouse settings."""
    speed = (camera.sensitivity() or 0.5) * camera.DEGREES  # degrees per step of the mouse
    ratio = load_config().get("camera_ratio", 1.0)  # how far it really goes, compared to that
    ratio = ratio if 0.4 <= ratio <= 2.5 else 1.0
    r = sober_rect()

    def look():
        try:
            return np.asarray(grab(f"{r['x'] + round(0.35 * r['width'])},{r['y']} "
                                   f"{round(0.3 * r['width'])}x{r['height']}").convert("L"))
        except (subprocess.SubprocessError, OSError, ValueError, TypeError):
            return None

    def move(angle):
        for _ in range(max(1, round(abs(angle) / speed / 5))):
            mouse_move(0, -5 if angle > 0 else 5)
            time.sleep(0.004)
        time.sleep(0.12)

    ratios, measured, unclear, before = [], 0.0, 0.0, look()
    while True:
        left = degrees - measured - unclear * ratio
        if left < 1:
            break
        step = min(6.0, left)
        moved = step / ratio
        move(moved)
        after = look()
        real = None
        if before is not None and after is not None and before.shape == after.shape:
            real = camera.tilted(before, after, step)
        if real and 0.4 <= real / moved <= 2.5:
            measured += real
            ratios.append(real / moved)
            ratio = float(np.median(ratios))
        else:
            unclear += moved
        before = after
    if left < -3:  # it went further than it seemed at first
        move(left / ratio)
    if len(ratios) >= 3:
        CONFIG.write_text(json.dumps(load_config() | {"camera_ratio": round(ratio, 3)}, indent=2))
    return ratio, len(ratios)


def set_position(args):
    """The best camera for casting: behind your character, looking down a bit, and as close as it can
    be with the whole power meter in view. Your character ends up facing where you were looking."""
    aim_at_game()
    time.sleep(0.1)
    if not sober_has_focus():
        print("\n  Couldn't move the camera: Roblox doesn't have focus.")
        return None
    for _ in range(30):  # all the way in, which turns the character to where you look
        mouse_move(0, 1, wheel=True)
        time.sleep(0.02)
    time.sleep(0.5)
    # looking down stops at a limit (80 degrees), so this always starts from the same angle
    speed = (camera.sensitivity() or 0.5) * camera.DEGREES
    for _ in range(min(300, round(1.5 * 160 / speed / 40) + 1)):
        mouse_move(0, 40)
        time.sleep(0.004)
    time.sleep(0.15)
    ratio, seen = tilt_up(80 - args.tilt)
    for _ in range(args.zoom):
        mouse_move(0, -1, wheel=True)
        time.sleep(0.05)
    time.sleep(0.5)
    aim_at_game()
    return Angles(args.turn_time, f"tilt measured {seen} times, ratio {ratio:.2f}")


class Angles:
    """Small changes to the camera while fishing, if the power meter is a bad size or can't be found."""
    # a step further away, then eighths of a turn from behind the character: a bit to each side, the front
    ORDER = ("out", 7, 1, 4)

    def __init__(self, half_turn, note=""):
        self.step, self.note = half_turn / 4, note
        self.now, self.left, self.zooms = 0, list(self.ORDER), 4

    def next(self):
        """Go to the next angle that hasn't been tried yet."""
        if not self.left:
            return False
        aim_at_game()
        if self.left[0] == "out":
            self.left.pop(0)
            return self.zoom(-1)
        steps = (self.left[0] - self.now) % 8
        if not hold_key(KEY_LEFT, steps * self.step):
            return False
        self.now = self.left.pop(0)
        time.sleep(0.3)
        return True

    def fit(self, tall):
        """Zoom until the meter is a good size. tall = how tall it is now, as a part of the window."""
        steps = camera.scrolls(tall, *Caster.SIZES)
        if not steps or not self.zooms:
            return False
        self.zooms -= 1
        return self.zoom(steps)

    @staticmethod
    def zoom(steps):
        for _ in range(abs(steps)):
            mouse_move(0, 1 if steps > 0 else -1, wheel=True)
            time.sleep(0.05)
        time.sleep(0.35)
        return True


def test_click():
    if own_input():
        print("Isolated: holding left click on Roblox for 1 second.")
    else:
        print("Click into Roblox. In 3s the macro will hold left click on it for 1 second.")
        time.sleep(3)
    m = Mouse()
    m.set(True)
    time.sleep(1)
    m.set(False)
    time.sleep(0.2)
    print("Roblox has the macro's keyboard focus:", "yes" if sober_has_focus() else "NO")
    print("Did the rod charge/cast in the game?")


class Mouse:
    def __init__(self):
        self.down = False
        self.lock = threading.Lock()

    def _send(self, code):
        INPUT["last"] = time.time()
        if code in ("0x40", "0xC0"):
            mouse_button(True)
        if code in ("0x80", "0xC0"):
            mouse_button(False)

    def set(self, down):
        with self.lock:
            if down != self.down:
                if down:
                    aim_at_game()
                self._send("0x40" if down else "0x80")
                self.down = down

    def tap_at(self, x, y):
        """Click something in the game itself, instead of anywhere."""
        with self.lock:
            if self.down:
                self._send("0x80")
            cursor_to(x, y)
            time.sleep(0.02)  # the game has to notice where the cursor is first
            self._send("0x40")
            time.sleep(0.05)
            self._send("0x80")
            self.down = False

    def tap(self):
        with self.lock:
            if self.down:
                self._send("0x80")
                self._send("0x40")
            else:
                aim_at_game()
                self._send("0xC0")


class BellListener(threading.Thread):
    RATE, HOP, N = 22050, 256, 1024
    FREQ = np.fft.rfftfreq(N, 1 / RATE)
    BELL = (FREQ > 1150) & (FREQ < 2000)
    LOW = FREQ < 250

    def __init__(self, level, show=False, source=None, on_event=None):
        super().__init__(daemon=True)
        self.level, self.show, self.on_event = level, show, on_event
        self.source = source or ("fisch.monitor" if private_audio() else "@DEFAULT_MONITOR@")
        self.last_jingle = 0.0
        self.last_boom = 0.0

    def run(self):
        if self.source.endswith(".wav"):
            import wave
            w = wave.open(self.source)
            read = lambda: w.readframes(self.HOP)
            clock = lambda: w.tell() / self.RATE
        else:
            proc = subprocess.Popen(
                ["parec", "-d", self.source, "--raw", "--format=s16le",
                 f"--rate={self.RATE}", "--channels=1", "--latency-msec=10"],
                stdout=subprocess.PIPE)
            read = lambda: proc.stdout.read(self.HOP * 2)
            clock = time.time
        buf = np.zeros(self.N)
        win = np.hanning(self.N)
        recent = [0.0, 0.0, 0.0]
        while True:
            data = read()
            if len(data) < self.HOP * 2:
                return
            buf = np.concatenate([buf[len(data) // 2:], np.frombuffer(data, np.int16)])
            X = np.abs(np.fft.rfft(buf * win)) ** 2
            total = np.sqrt(X.sum()) / self.N + 1e-9
            bell = np.sqrt(X[self.BELL].sum()) / self.N
            low = np.sqrt(X[self.LOW].sum()) / self.N
            now = clock()
            jingle = (bell > self.level and bell > 1.6 * np.mean(recent)
                      and bell / total > 0.6 and now - self.last_jingle > 0.12)
            boom = low > 300 and low / total > 0.5 and now - self.last_boom > 3
            recent = recent[1:] + [bell]
            if jingle:
                self.last_jingle = now
            if boom:
                self.last_boom = now
            if self.on_event and (jingle or boom):
                self.on_event("jingle heard" if jingle else "BOOM heard")
            if self.show:
                tag = "JINGLE" if jingle else "BOOM  " if boom else "      "
                if self.source.endswith(".wav"):
                    if jingle or boom:
                        print(f"{now:6.2f}s {tag}")
                    continue
                print(f"\rbell {bell:6.0f}  low {low:6.0f}  {tag} {'#' * min(50, int(bell / 10)):50}",
                      end="\n" if (jingle or boom) else "", flush=True)


BEAT = 0.4
START_HOLD = 1.75  # the bar is locked for about 2 seconds at the start of a reel


class Catches:
    """Counts the perfect catches: reels where the fish never left the bar."""

    def __init__(self):
        self.reels = self.perfect = 0
        self.start()

    def start(self):
        self.first = self.last = None
        self.free = False  # the bar moves, so the start is over
        self.outside = 0.0  # seconds
        self.real = False

    def look(self, bar, fish, when):
        """bar = (left, right) and fish, as parts of the track; fish can be None."""
        middle, half = (bar[0] + bar[1]) / 2, (bar[1] - bar[0]) / 2
        self.first = middle if self.first is None else self.first
        self.free = self.free or abs(middle - self.first) > 0.006
        if fish is None or not self.free:
            return
        over = abs(fish - middle) - half
        if over <= 0:
            self.last = None
            return
        if self.last is None:  # it swims out bit by bit; anything else is something misread
            self.real = over < 0.06
        elif self.real:
            self.outside += min(0.2, when - self.last)
        self.last = when

    def end(self):
        """What to say about the reel that's over, or None if there wasn't really one."""
        if not self.free:
            return None
        self.reels += 1
        self.perfect += self.outside < 0.03
        how = "perfect" if self.outside < 0.03 else f"the fish was out of the bar for {self.outside:.1f}s"
        return f"Reel over: {how} ({self.perfect} of {self.reels} perfect)"


class BeatDriver(threading.Thread):

    def __init__(self, mouse, beat, ear):
        super().__init__(daemon=True)
        self.mouse, self.beat, self.ear = mouse, beat, ear
        self.duty = None
        self.free = False  # the bar started to move, so holding at the start is over
        self.streak = 0
        self.status = "bell: waiting"

    def run(self):
        started = False
        while True:
            d = self.duty
            if d is None:
                if started:
                    self.mouse.set(False)
                started = False
                time.sleep(0.01)
                continue
            t0 = time.time()
            self.mouse.set(True)
            if not started:
                started = True
                while time.time() - t0 < START_HOLD and self.duty is not None and not self.free:
                    time.sleep(0.01)
                self.mouse.set(False)
                time.sleep(0.05)
                continue
            time.sleep(self.beat * d)
            self.mouse.set(False)
            time.sleep(max(0.0, t0 + self.beat - time.time()))
            self.check(t0)

    def check(self, pressed):
        if self.ear.last_boom > pressed - self.beat:
            self.status = "bell: BOOM heard (nerf)"
            self.streak = 0
        elif self.ear.last_jingle >= pressed:
            self.streak += 1
            if self.streak >= 10:
                self.status = "bell: 10/10 rung!"
                self.streak = 0
            else:
                self.status = f"bell: {self.streak}/10"
        elif self.streak:
            self.status = f"bell: no jingle after {self.streak} (cooldown or missed)"
            self.streak = 0


SPECIAL_KEYS = {"shift": 42, "ctrl": 29, "alt": 56, "space": 57}


class KeyPresser(threading.Thread):
    """Presses the special action key at an exact moment, without holding up the steering."""
    EARLY = 0.015  # a press takes about this long to get to the game

    def __init__(self, code):
        super().__init__(daemon=True)
        self.code, self.when = code, None

    def at(self, when):
        self.when = when

    def run(self):
        while True:
            when = self.when
            if when is None:
                time.sleep(0.004)
                continue
            try:
                focus = sober_has_focus()  # first, since it takes a moment
                time.sleep(max(0.0, when - self.EARLY - time.time()))
                if focus:
                    try:
                        send_key(self.code, True)
                        time.sleep(0.05)
                    finally:
                        send_key(self.code, False)
                    INPUT["last"] = time.time()
                elif time.time() - _warned["focus"] > 5:
                    _warned["focus"] = time.time()
                    print("\n  Roblox doesn't have focus: skipping key press so it can't type elsewhere")
            except (subprocess.SubprocessError, OSError, ValueError):
                pass
            if self.when == when:
                self.when = None


class TapDriver(threading.Thread):
    """Taps quickly while reeling. duty = share of each tap spent pressed (1 = hold, None = off)."""

    def __init__(self, mouse, every):
        super().__init__(daemon=True)
        self.mouse, self.every = mouse, every
        self.duty = None

    def run(self):
        started = False
        while True:
            d = self.duty
            if d is None:
                if started:
                    self.mouse.set(False)
                started = False
                time.sleep(0.005)
                continue
            started = True
            if d <= 0:
                self.mouse.set(False)
                time.sleep(0.005)
                continue
            t0 = time.time()
            self.mouse.set(True)
            if d >= 1:
                time.sleep(0.005)
                continue
            every = self.every * random.uniform(0.85, 1.15)
            time.sleep(every * d)
            self.mouse.set(False)
            time.sleep(max(every * (1 - d) / 2, t0 + every - time.time()))


def spans(mask, gap=1):
    """Start/end pairs of the True stretches in a row, joining holes smaller than gap."""
    i = np.nonzero(mask)[0]
    if not len(i):
        return []
    cut = np.nonzero(np.diff(i) > gap)[0]
    return [(int(a), int(b) + 1) for a, b in zip(i[np.r_[0, cut + 1]], i[np.r_[cut, len(i) - 1]])]


QUICK = 2.4  # how much harder to steer when going for harpoon circles
USUAL_AREA = [0.2993, 0.8389, 0.4014, 0.039]  # where Roblox normally puts the reel
SEARCH = (0.2, 0.7, 0.6, 0.27)  # where a reel bar can be, as parts of the Roblox window


def saved_area(cfg):
    """The reel area found earlier, or None if it's far from where every reel is. An area that's too
    wide has scenery in it, and then big bars aren't recognized."""
    area = cfg.get("auto_box")
    if area and abs(area[0] - USUAL_AREA[0]) < 0.04 and abs(area[2] - USUAL_AREA[2]) < 0.06:
        return area
    return None


def find_reel(arr, win_w, brown=False):
    """Find the reel track in a picture of the SEARCH part of the Roblox window: a dark strip,
    exactly centered, with a thick white bar in it (or brown, if asked). Returns (left, top, right, bottom) or None."""
    bright, dark = bright_mask(arr, brown), arr.max(axis=2) < 80
    gap, mid = max(3, round(win_w * 0.02)), arr.shape[1] / 2
    groups = []
    for y in range(0, arr.shape[0], 2):
        runs = spans(bright[y], gap)  # joins the arrows and the fish line inside the bar
        if not runs:
            continue
        x0, x1 = max(runs, key=lambda s: s[1] - s[0])
        if x1 - x0 < 0.02 * win_w:
            continue
        ok = dark[y].copy()
        ok[x0:x1] = True
        a, b = next(s for s in spans(ok, gap) if s[0] <= x0 < s[1])
        last = groups[-1][-1] if groups else None
        if last and y - last[0] <= 4 and abs(x0 - last[1]) + abs(x1 - last[2]) < 0.012 * win_w:
            groups[-1].append((y, x0, x1, a, b))
        else:
            groups.append([(y, x0, x1, a, b)])
    for g in groups:
        rows = np.array(g)
        top, bottom = int(rows[0, 0]), int(rows[-1, 0]) + 2
        tall = bottom - top
        x0, x1 = np.median(rows[:, 1:3], axis=0)
        # the rows in the middle of the bar run through the track
        a, b = np.median(rows[len(rows) // 4:max(1, len(rows) * 3 // 4), 3:], axis=0)
        # the track is about 19.5 times as wide as it's tall; wider means dark scenery got included
        if not (0.2 * win_w < b - a < min(0.58 * win_w, 21 * tall) and abs((a + b) / 2 - mid) < 0.015 * win_w):
            # dark scenery hides the ends of the track: go by the bar's height instead
            if not 0.013 * win_w < tall < 0.032 * win_w:
                continue
            half = 9.75 * tall
            if a > mid - half * 0.97 or b < mid + half * 0.97:
                continue
            a, b = mid - half, mid + half
        size = b - a
        if (0.03 * size < tall < 0.09 * size and 0.05 * size < x1 - x0 < 0.95 * size
                and x0 > a - gap and x1 < b + gap):
            return int(a), top, int(b), bottom
    return None


class ReelFinder:
    """Finds the reel area by itself. The bar has to sit still for a moment to start with; after each
    reel the area is set to the middle of everything measured during it. It never changes
    during a reel, since that would shift the positions the steering works with."""

    def __init__(self):
        self.box = self.last = None
        self.next, self.window = 0.0, False
        self.seen = 0.0  # when a reel bar was last found
        self.hits, self.still = [], 0.0

    def differs(self, new, limit):
        return not self.box or max(abs(p - q) for p, q in zip(new, self.box)) > limit

    def reel_over(self):
        """True when what was measured during the reel changes the area."""
        hits, self.hits = self.hits, []
        if len(hits) < 5:
            return False
        new = [float(v) for v in np.median(hits, axis=0)]
        if not self.differs(new, 0.006):
            return False
        self.box = new
        return True

    def look(self, reeling):
        """Search the screen. True when the area was found or has moved."""
        if time.time() < self.next:
            return False
        r = sober_rect()
        if not r:
            if not self.window:
                sys.exit("Couldn't find the Roblox (Sober) window.")
            return False
        self.window = True
        w, h = r["width"], r["height"]
        x, y, sw, sh = (round(p * q) for p, q in zip(SEARCH, (w, h, w, h)))
        arr = np.asarray(grab(f"{r['x'] + x},{r['y'] + y} {sw}x{sh}"))
        hit = find_reel(arr, w)
        if reeling and not hit and find_reel(arr, w, brown=True):
            self.seen = time.time()  # the bar is brown while the fish is outside it
        # once the area is known, only look now and then whether it moved
        self.next = time.time() + (0.3 if self.box or reeling else 0.0)
        if not hit:
            self.last = None
            return False
        self.seen = time.time()
        left, top, right, bottom = hit
        new = [(x + left) / w, (y + top) / h, (right - left) / w, (bottom - top) / h]
        if not self.last or max(abs(p - q) for p, q in zip(new, self.last)) > 0.006:
            self.last, self.still = new, time.time()  # it slides in when a reel starts
        if reeling:
            self.hits.append(new)
            return False
        if time.time() - self.still < 0.25 or not self.differs(new, 0.03):
            return False
        self.box = new
        return True


def pinion_track(arr):
    """Find the Pinion's Aria reel track (a long, light, centered strip) in a picture of the
    Roblox window. Returns (left, right, top, bottom) or None."""
    h, w = arr.shape[:2]
    y0 = int(h * 0.7)
    light = arr[y0:].min(axis=2) > 100
    rows = {}
    for y in range(0, light.shape[0], 2):
        for a, b in spans(light[y], max(4, w // 50)):
            if 0.3 * w < b - a < 0.6 * w and abs((a + b) / 2 - w / 2) < 0.03 * w:
                rows[y] = (a, b)
    for a, b in spans(np.isin(np.arange(light.shape[0]), list(rows)), 2):
        ends = np.array([rows[y] for y in range(a, b) if y in rows])
        left, right = np.median(ends, axis=0).astype(int)
        if 0.025 < (b - a) / (right - left) < 0.075:
            # step along the track's own middle to get exact top and bottom rows
            strip = light[max(0, a - 6):b + 6, left:right].mean(axis=1) > 0.85
            hit = np.nonzero(strip)[0]
            if len(hit):
                top = y0 + max(0, a - 6)
                return int(left), int(right), top + int(hit[0]), top + int(hit[-1]) + 1
    return None


def pinion_read(arr, track):
    """Read bar, fish and notes from a picture of the Roblox window.
    Returns None if the reel isn't on screen, else (bar, fish, notes):
    bar = (left, right) or None, fish = x or None, notes = [(x, bottom y), ...]."""
    left, right, top, bottom = track
    w, th = right - left, bottom - top
    lo, hi = max(0, left - w // 40), right + w // 40
    mid = arr[(top + bottom) // 2, left + w // 100:right - w // 100]
    if (mid.min(axis=1) > 100).mean() < 0.9:
        return None

    # the bar is taller than the track, so its bright outline sticks out above and below
    out = max(2, round(th * 0.2))
    above = arr[top - out:top - 1, lo:hi].max(axis=(0, 2)) > 185
    below = arr[bottom + 1:bottom + out, lo:hi].max(axis=(0, 2)) > 185
    parts = [s for s in spans(above & below, w // 40) if s[1] - s[0] > 0.1 * w]
    bar = max(parts, key=lambda s: s[1] - s[0]) if parts else None
    bar = (bar[0] + lo, bar[1] + lo) if bar else None

    # the fish line is taller still: purple below the bar, cyan above it
    def line(rows, test):
        c = rows.astype(np.int16).mean(axis=0)
        hit = [s for s in spans(test(c[:, 0], c[:, 1], c[:, 2]), 2)
               if 0.004 * w < s[1] - s[0] < 0.025 * w]
        return sum(hit[0]) / 2 + lo if len(hit) == 1 else None
    fish = line(arr[bottom + round(th * 0.26):bottom + round(th * 0.38), lo:hi],
                lambda r, g, b: (b > 170) & (b - g > 40))
    if fish is None:
        fish = line(arr[top - round(th * 0.42):top - round(th * 0.28), lo:hi],
                    lambda r, g, b: (r < 140) & (g > 200) & (b > 230))

    # every other pixel is plenty for the notes, unless the window is small
    step = 2 if w > 1000 else 1
    c = arr[:top - round(th * 0.14):step, lo:hi:step].astype(np.int16)
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    m = (b > 225) & (r > 150) & (r < 225) & (g > 170) & (b - r > 25)
    u = w / step
    notes = []
    stem = 2 if u > 500 else 1  # a note's stem is only one pixel wide in a small window
    for y0, y1 in spans(m.sum(axis=1) >= stem, 3):
        for x0, x1 in spans(m[y0:y1].any(axis=0), max(2, round(0.015 * u))):
            ys = np.nonzero(m[y0:y1, x0:x1].any(axis=1))[0]
            tall, wide = ys[-1] - ys[0] + 1, x1 - x0
            if (0.035 * u < tall < 0.12 * u and 0.015 * u < wide < 0.1 * u
                    and m[y0:y1, x0:x1].sum() > 0.00022 * u * u):
                notes.append(((x0 + x1) * step // 2 + lo, step * int(y0 + ys[-1] + 1)))
    return bar, fish, notes


class PinionPilot:
    """Follows the falling notes of the Pinion's Aria and picks where the bar should go."""

    GRACE = 0.12  # keep covering a note this long after it touches down

    def __init__(self, log=lambda msg: None):
        self.log = log
        self.rect = self.crop = self.track = self.last = None
        self.checked = self.searched = 0.0
        self.reset()

    def reset(self):
        self.falling = []
        self.caught = self.missed = 0
        self.fish = None
        self.x = self.v = self.at = 0.0
        self.duty = 0.5

    def look(self):
        """Capture the game and read the reel. None = no reel on screen."""
        now = time.time()
        if now - self.checked > 1.0:
            self.checked = now
            r = sober_rect()
            if not r:
                sys.exit("Couldn't find the Roblox (Sober) window.")
            if r != self.rect:
                self.rect, self.track = r, None
        seen = None
        if self.track:
            x, w, h = self.crop
            arr = np.asarray(grab(f"{self.rect['x'] + x},{self.rect['y']} {w}x{h}"))
            seen = pinion_read(arr, self.track)
        if seen is None and now - self.searched > (1.0 if self.track else 0.1):
            self.searched = now
            r = self.rect
            arr = np.asarray(grab(f"{r['x']},{r['y']} {r['width']}x{r['height']}"))
            seen = self.find(arr)
        return seen

    def find(self, arr):
        """Find the reel in a picture of the whole window, and remember the part around it so
        later captures are small and fast."""
        track = pinion_track(arr)
        # the reel slides into place when it appears: wait until it has stopped moving
        still = track and self.last and max(abs(a - b) for a, b in zip(track, self.last)) <= 1
        self.last = track
        if not still:
            return None
        left, right, top, bottom = track
        x = max(0, left - (right - left) // 20)
        w = min(arr.shape[1], right + (right - left) // 20) - x
        h = min(arr.shape[0], bottom + (bottom - top))
        self.crop, self.track = (x, w, h), (left - x, right - x, top, bottom)
        return pinion_read(arr[:h, x:x + w], self.track)

    def target(self, seen, now):
        """Where the middle of the bar should be."""
        bar, fish, notes = seen
        left, right, top, _ = self.track
        w = right - left
        center, half = (bar[0] + bar[1]) / 2, (bar[1] - bar[0]) / 2
        if fish is not None:
            self.fish = fish
        for x, y in notes:
            for n in self.falling:
                if abs(n["x"] - x) < 0.015 * w and y >= n["y"] - 2:
                    if now > n["t"]:
                        n["v"] = 0.5 * n["v"] + 0.5 * (y - n["y"]) / (now - n["t"])
                    n["y"], n["t"], n["seen"] = y, now, n["seen"] + 1
                    break
            else:
                self.falling.append({"x": x, "y": y, "t": now, "v": 0.0, "seen": 1, "start": y})
        coming = []
        for n in list(self.falling):
            # real notes fall from the top; the glowing bird on the fish line doesn't
            real = n["seen"] >= 3 and n["y"] - n["start"] > 0.02 * w and n["start"] < top / 2
            land = n["t"] + max(0, top - n["y"]) / max(n["v"], 0.3 * w)
            if real and now > land and not n.get("done"):
                n["done"] = True
                hit = bar[0] <= n["x"] <= bar[1]
                self.caught += hit
                self.missed += not hit
                self.log(f"note {'caught' if hit else 'MISSED'} x={n['x']} bar={bar}")
            if now > max(land, n["t"]) + self.GRACE or (not real and now - n["t"] > 0.3):
                self.falling.remove(n)
            elif real:
                coming.append((land, n["x"]))
        coming.sort()

        # Allowed middle positions: must cover the first note, then the next one if possible.
        lo, hi = left + half, right - half
        reach = max(0.0, half - 0.07 * w)
        for _, x in coming:
            a, b = max(lo, x - reach), min(hi, x + reach)
            if a > b:
                if lo > left + half or hi < right - half:
                    # can't cover both: cover the first, leaning toward the next
                    lo = hi = lo if x < lo else hi
                    break
                a = b = min(max(x, left + half), right - half)
            lo, hi = a, b
        want = self.fish if self.fish is not None else center
        return min(max(want, lo), hi)

    def steer(self, seen, looked, now, args):
        """Returns (aim, duty). duty = how much to hold the click: 1 = always, 0 = never.
        The bar drifts with a lot of momentum and the picture is always a little old, so this
        keeps a model of the bar: we know how much we've been holding, so we know how it moves."""
        aim = self.target(seen, looked)
        left, right = self.track[:2]
        w, bar = right - left, seen[0]
        x, half, acc = (bar[0] + bar[1]) / 2, (bar[1] - bar[0]) / 2, args.pinion_accel * (right - left)

        def ahead(pos, vel, dt):
            push = acc * (2 * self.duty - 1)
            pos, vel = pos + vel * dt + push * dt * dt / 2, vel + push * dt
            if pos <= left + half:
                return left + half, max(0.0, vel)
            if pos >= right - half:
                return right - half, min(0.0, vel)
            return pos, vel

        dt = looked - self.at
        if 0 < dt < 0.3:
            px, pv = ahead(self.x, self.v, dt)
            off = x - px
            self.x, self.v = px + 0.8 * off, pv + 0.35 * off / max(dt, 0.02)
        else:
            self.x, self.v = x, 0.0
        self.at = looked

        # where the bar will be by the time the click lands
        px, pv = ahead(self.x, self.v, now - looked + args.pinion_lead)
        err = aim - px
        # fastest speed that can still stop in time
        speed = np.sign(err) * min(6 * abs(err), (1.4 * acc * abs(err)) ** 0.5)
        self.duty = float(np.clip(0.5 + args.pinion_gain * (speed - pv) / (2 * acc), 0, 1))
        return aim, self.duty


class Recorder:

    def __init__(self):
        self.out = Path(__file__).with_name("recordings") / time.strftime("%Y%m%d-%H%M%S")
        self.out.mkdir(parents=True)
        self.start = time.time()
        self.log_file = open(self.out / "events.log", "w", buffering=1)
        src = "fisch.monitor" if private_audio() else "@DEFAULT_MONITOR@"
        self.audio = subprocess.Popen(["parec", "-d", src, "--file-format=wav", "--rate=22050",
                                       "--channels=1", str(self.out / "audio.wav")])
        self.running = True
        self.frames = self.closeups = 0
        threading.Thread(target=self._frames, daemon=True).start()
        threading.Thread(target=self._closeups, daemon=True).start()

    def _frames(self):
        while self.running:
            r = sober_rect()
            if r:
                img = grab(f"{r['x']},{r['y']} {r['width']}x{r['height']}")
                img.thumbnail((960, 960))
                img.save(self.out / f"f{self.frames:04d}_{time.time() - self.start:06.2f}s.jpg",
                         quality=70)
                self.frames += 1
            time.sleep(0.2)

    def _closeups(self):
        """Sharp pictures of the reel and what's around it, up to 20 a second."""
        x, y, w, h = saved_area(load_config()) or USUAL_AREA
        rect, checked = None, 0.0
        while self.running:
            began = time.time()
            try:
                if began - checked > 1:
                    rect, checked = sober_rect(), began
                if rect:
                    left, top = max(0, x - 0.03), max(0, y - 0.13)
                    wide, tall = min(1 - left, w + 0.06), min(1 - top, h + 0.2)
                    img = grab(f"{rect['x'] + round(left * rect['width'])},"
                               f"{rect['y'] + round(top * rect['height'])} "
                               f"{round(wide * rect['width'])}x{round(tall * rect['height'])}")
                    img.save(self.out / f"reel{self.closeups:05d}_{began - self.start:07.3f}s.jpg",
                             quality=88)
                    self.closeups += 1
            except (subprocess.SubprocessError, OSError, ValueError):
                pass  # the window was moved or closed: try again
            time.sleep(max(0.005, began + 0.05 - time.time()))

    def log(self, msg):
        self.log_file.write(f"{time.time() - self.start:7.3f} {msg}\n")

    def stop(self):
        self.running = False
        self.audio.terminate()
        print(f"\nSaved {self.frames} frames, {self.closeups} close-ups of the reel, audio.wav and "
              f"events.log in {self.out}")


class NoRecorder:
    def log(self, msg):
        pass

    def stop(self):
        pass


def record(seconds):
    rec = Recorder()
    print(f"Recording {seconds:.0f}s to {rec.out}. Play normally. Ctrl+C stops early.")
    try:
        time.sleep(seconds)
    except KeyboardInterrupt:
        pass
    rec.stop()


def fish(args, cfg):
    rec = Recorder() if args.record else NoRecorder()
    if args.record:
        print(f"Recording everything to {rec.out}")
    mouse = Mouse()
    fish_col = FISH_COLOR
    box = {"geom": None, "checked": 0.0, "cut": 0}
    known = cfg.get("reel_box") or saved_area(cfg)
    harpoons = None
    lullaby = None
    skin = None  # for rods whose reel has its own colors
    look, looks = {}, []  # what that reel looks like, and [look, skin, area, box] of every skin it can have
    if args.rod == "Lullaby":
        from lullaby import REACH, Pilot
        lullaby = Pilot(args.lullaby_accel, args.lullaby_lag, rec.log)
        known = USUAL_AREA
        print("Lullaby: only clicking while the metronome is on a colored part.")
    elif args.rod and not args.pinion and not args.jingle:
        import skins
        colors = skins.load()
        if args.rod in colors:
            sunshot = args.rod == "Apollo's Sunshot"
            special = {"Apollo's Sunshot": skins.Sunshot, "Duskwire": skins.Duskwire, **skins.SPECIAL}
            look = colors[args.rod]
            skin = special.get(args.rod, skins.Skin)(look)
            # it needs the exact ends of the track, so a measured area beats a hand-picked one
            # (unless it's far from where every reel is: then something else was measured)
            known = not sunshot and cfg.get("auto_box") or USUAL_AREA
            if abs(known[0] - USUAL_AREA[0]) > 0.02 or abs(known[2] - USUAL_AREA[2]) > 0.04:
                known = USUAL_AREA
            looks = [[look, skin, known, box]] + [[other, skins.Skin(other), other["area"], dict(box)]
                                                  for other in look.get("others", ())]
            print(f"Using the reel colors of {args.rod}.")
            if args.rod == "Halibut Harpoon" and not args.no_harpoons:
                from harpoons import Harpoons, find_circle, progress
                harpoons = Harpoons(rec.log)
    game = None  # for rods with a minigame during the reel
    if args.rod and not (args.pinion or args.jingle or args.tapping or args.no_minigame):
        import minigames
        presser = KeyPresser(SPECIAL_KEYS[args.special_key])
        game = minigames.make(args.rod, log=rec.log, press=presser.at, click=lambda x, y: click_at(x, y), args=args)
        if game:
            print(f"Playing the minigame of {args.rod}.")
            if args.rod in minigames.KEYS:
                presser.start()
                print(f"It needs the special action key: {args.special_key}. Set the same one in Fisch's settings.")
    finder = ReelFinder() if not args.pinion and not skin and not lullaby and (args.auto_area or not known) else None

    def search(reel_over=False):
        """Look for the reel area. A saved area keeps working until a better one is found."""
        if finder and (finder.reel_over() if reel_over else finder.look(state["reeling"])):
            box["checked"] = 0.0
            save = load_config()
            save["auto_box"] = finder.box
            CONFIG.write_text(json.dumps(save, indent=2))
            rec.log(f"reel area found: {[round(v, 4) for v in finder.box]}")
            print(f"\r{'Found the reel area.':70}")

    def other_look():
        """Between reels, try the colors of every skin in turn, until one of them turns out to be used."""
        nonlocal look, skin, known, box
        state["misses"] += 1
        if len(looks) > 1 and state["misses"] > 1 and time.time() - state["last_reel"] > 60:
            state["misses"] = 0
            skin.reset()
            looks.append(looks.pop(0))
            look, skin, known, box = looks[0]

    def look_for_bar():
        """(bar, picture of the reel area). The bar is None if there's no reel."""
        if lullaby:
            when = time.time()
            return lullaby.look(np.asarray(grab(region())), when), None
        if skin:
            picture = whole = grab(region())
            if box["cut"]:  # the minigame needs to see more than the reel
                picture = whole.crop((0, box["cut"], whole.width, whole.height))
            bar, state["fish"] = skin.read(picture, state["reeling"])
            if state["reeling"]:
                state["last_reel"] = time.time()
            if game:
                bar = bar and (*bar[:2], bar[2] + box["cut"])
                state["picture"] = np.asarray(whole)
            if harpoons and bar and state["reeling"]:
                state["size"], wide = picture.width, look.get("unit", 1.0) * picture.width
                harpoons.look(find_circle(picture, bar[2], state["fish"], wide, look.get("circle", "blue")),
                              bar, state["fish"], time.time(), progress(picture, bar[2], wide), picture.width)
            if bar:
                state["misses"] = 0
            elif not state["reeling"]:
                other_look()
            return bar, None
        search()
        if not (known or finder and finder.box):
            return None, None
        arr = np.asarray(grab(region()))
        if game:
            state["picture"], cut = arr, box["cut"]
            if game.roams and state["reeling"]:
                bar = find_bar(arr, brown=True, near=state["row"])
            else:
                bar = find_bar(arr[cut:], brown=state["reeling"])
                bar = bar and (*bar[:2], bar[2] + cut)
            if bar:
                bar = (*bar[:2], minigames.middle(arr, bar))
                state["row"] = bar[2]
                if game.roams and finder and state["reeling"] and state["sure"] and \
                        abs(bar[2] - (cut + len(arr)) / 2) > box["tall"]:
                    finder.seen = time.time()  # it only looks where the reel usually is
        else:
            bar = find_bar(arr, brown=state["reeling"])
        if not finder:
            return bar, arr
        # Snow and other white scenery look like the bar too. A reel is only believed if the
        # finder sees a real one, or if the white wasn't already there after casting.
        sure = time.time() - finder.seen < 0.7
        if state["reeling"]:
            state["sure"] = state["sure"] or sure
            if state["sure"] and time.time() - finder.seen > 2.5:
                bar = None  # the reel is long gone, this is scenery
        else:
            state["sure"] = sure
            if bar is None:
                state["clear"] = True
            elif not (sure or state["clear"]):
                bar = None
        return bar, arr

    def region():
        if time.time() - box["checked"] > 1.0:
            box["checked"] = time.time()
            r = sober_rect()
            if r:
                fx, fy, fw, fh = finder and finder.box or known
                ux, _, uw, _ = USUAL_AREA
                if game and abs(fx + fw / 2 - ux - uw / 2) < 0.012 and abs(fw / uw - 1) < 0.08:
                    fx, fw = ux, uw  # what was found is a bit too wide, and minigames need the exact ends
                # Search a taller strip than the saved box, so the bar is found even if the
                # window size changed and Roblox moved it up or down a little.
                pad = max(fh, 0.05) * r["height"]
                if harpoons:
                    pad = max(pad, 1.8 * fh * r["height"])  # their circle floats above the reel
                if lullaby:
                    pad = REACH * fw * r["width"]  # the metronome is above the reel
                box["tall"] = max(6, round(fh * r["height"]))
                top = max(r["y"], round(r["y"] + fy * r["height"] - pad))
                box["cut"] = 0
                if game:
                    higher = max(r["y"], round(r["y"] + (fy + fh / 2) * r["height"] - (game.above + 0.03) * fw * r["width"]))
                    box["cut"] = max(0, top - higher)
                    top = min(top, higher)
                    pad = max(pad, 0.1 * fw * r["width"])  # the progress bar is below the reel
                bottom = min(r["y"] + r["height"], round(r["y"] + (fy + fh) * r["height"] + pad))
                box["geom"] = (f"{r['x'] + round(fx * r['width'])},{top} "
                               f"{max(1, round(fw * r['width']))}x{max(1, bottom - top)}")
        if not box["geom"]:
            sys.exit("Couldn't find the Roblox (Sober) window.")
        return box["geom"]
    state = {"reeling": False, "last_seen": 0.0, "hits": 0, "clear": False, "sure": False,
             "fish": None, "limit": 0, "limit_until": 0.0, "picture": None, "row": None,
             "misses": 0, "last_reel": 0.0}

    def click_at(place, row):
        """Click a spot on the reel: place = 0 to 1 along the track, row = in the picture."""
        x, y, w = (int(v) for v in re.match(r"(-?\d+),(-?\d+) (\d+)x", region()).groups())
        mouse.tap_at(x + round(place * (w - 1)), y + round(row))
        planner.changed = time.time()

    pilot = PinionPilot(rec.log) if args.pinion else None
    catches = Catches()

    driver = tapper = None
    # with the Duskwire's tiny bar it matters more that a click takes a moment to show on screen
    # how the bar moves differs a bit from rod to rod; it's learned, but the first reel should be good too
    planner = Planner(**{"Duskwire": {"lag": 0.09}, "Halibut Harpoon": {"accel": 1.15, "lag": 0.06}}.get(args.rod, {}))
    # Once the Sunshot's meter is full, every new press on the fish is a shot (+9% progress), so it
    # clicks the whole time and never just holds.
    clicking = args.rod == "Apollo's Sunshot" and not (pilot or args.jingle)
    planner.may_flip = bool(game and game.flips)
    if args.jingle:
        ear = BellListener(args.bell_level, on_event=rec.log)
        ear.start()
        driver = BeatDriver(mouse, BEAT, ear)
        driver.start()
    else:
        tapper = TapDriver(mouse, args.tap_every or (0.06 if pilot else 0.12))
        tapper.start()

    shake = {"on": False, "until": 0.0, "next": 0.0}

    def stop_shake():
        shake["on"] = False

    def reel_visible():
        if time.time() - state["last_seen"] < 0.5:
            return True
        if pilot:
            return pilot.look() is not None
        bar = look_for_bar()[0]
        return bar is not None and not slid_away(bar)

    def slid_away(bar):
        """After a catch the reel slides down off the screen. A click then would cast again."""
        return time.time() < state["limit_until"] and bar[2] > state["limit"]

    view = {"angles": None, "missed": 0, "rect": None}

    def picture(spot):
        """This part of the game window, or None."""
        x, y, w, h = spot
        try:
            part = grab(f"{view['rect']['x'] + x},{view['rect']['y'] + y} {w}x{h}")
        except (subprocess.SubprocessError, OSError, ValueError):
            return None
        return np.asarray(part if part.size == (w, h) else part.resize((w, h)))

    def resize(tall):
        zoomed = view["angles"].fit(tall)
        rec.log(f"camera: the meter is {tall:.0%} of the window tall" + (", zoomed" if zoomed else ""))
        return zoomed

    caster = Caster(picture, lambda: (view["rect"]["width"], view["rect"]["height"]), rec.log,
                    load_config().get("cast"), args.cast_lead, stop=reel_visible)

    def score():
        """How many casts and catches were perfect so far."""
        parts = [f"{good}/{all_} {what}" for good, all_, what in (
            (caster.perfect, caster.seen, "casts"), (catches.perfect, catches.reels, "catches")) if all_]
        return f" perfect: {', '.join(parts)}" if parts else ""

    def cast():
        state["clear"] = False
        if reel_visible():
            rec.log("cast skipped: reel bar already on screen")
            print(f"\r{'Not casting: something white is where the reel bar goes.':70}")
            return time.time() - args.recast_after / 2
        if view["missed"] >= 2 and view["angles"]:
            view["missed"] = 0
            if view["angles"].next():
                rec.log("camera: can't find the meter from here, moving a bit")
        view["rect"] = sober_rect() or view["rect"]
        print(f"\r{'Casting...':70}", end="", flush=True)
        hold = random.uniform(args.cast_min, args.cast_max)
        mouse.set(True)
        start = time.time()
        perfect = bool(args.perfect and view["rect"]) and caster.hold(start)
        reeling = False
        while not perfect and not reeling and time.time() - start < hold:
            reeling = reel_visible()
            if reeling:
                rec.log("cast aborted: reel appeared")
            else:
                time.sleep(0.03)
        released = time.time()
        mouse.set(False)
        view["missed"] = 0 if perfect or reeling else view["missed"] + 1
        if perfect:
            caster.check(released)
            CONFIG.write_text(json.dumps(load_config() | {"cast": caster.learned()}, indent=2))
        if not args.no_shake and not reel_visible():
            t = time.time()
            shake["on"], shake["until"], shake["next"] = True, t + args.shake_time, t + args.shake_start
        rec.log(f"cast released after {released - start:.3f}s")
        return time.time()

    print("DISCLAIMER: try not to have a white or bright background behind the reel bar while")
    print("fishing. The bar is found by its white color, so a white background can confuse it.\n")
    if private_audio():
        move_sober_audio("fisch")
    if in_window():
        print("Fishing in the game window. Use your mouse anywhere else, but keep it visible.")
    elif isolated():
        print("Isolated: the macro uses its own seat, use your mouse anywhere.")
    else:
        print(f"Starting in {args.start_delay:.0f}s: click into the Roblox window now.")
        time.sleep(args.start_delay)
    last_seen, prev_bar, reel_start, cast_at, vel = 0.0, None, 0.0, 0.0, 0.0
    rows, slid = [], 0  # how high up the bar was during this reel, looks since it slid away

    try:
        if args.perfect and args.best_camera and not args.no_cast and not reel_visible():
            print(f"\r{'Moving the camera behind you...':70}", end="", flush=True)
            view["angles"] = set_position(args)
            caster.resize = resize if view["angles"] else None
            rec.log(f"camera: set, {view['angles'].note}" if view["angles"] else "camera: failed")
        last_cast = cast() if not args.no_cast else time.time()
        while True:
            seen, fish_cols = None, np.array([])
            looked = time.time()
            try:
                if pilot:
                    seen = pilot.look()
                    bar = seen[0] if seen else None
                else:
                    bar, arr = look_for_bar()
                    if lullaby:
                        fish_cols = np.array([] if lullaby.fish is None else [lullaby.fish])
                    elif skin:
                        fish_cols = np.array([] if state["fish"] is None else [state["fish"]])
                    elif bar:
                        fish_cols = np.nonzero(fish_mask(arr, fish_col, args.fish_tolerance, bar[2]))[0]
                        if game and len(fish_cols):
                            last = planner.fishes[-1][1] * arr.shape[1] if planner.fishes else None
                            fish_cols = minigames.one_fish(fish_cols, last, arr.shape[1])
            except (subprocess.SubprocessError, OSError, ValueError):
                if in_window() and not window_open():
                    print("\nThe game window was closed.")
                    break
                time.sleep(0.2)
                continue
            now = time.time()
            leaving = False
            if bar and not pilot:
                if not state["reeling"]:
                    rows = []
                elif len(rows) >= 8 and now - reel_start > 0.6 and not (game and game.roams):
                    state["limit"] = np.median(rows) + max(8, 0.35 * box["tall"])
                    state["limit_until"] = now + 1.5
                if slid_away(bar):
                    bar, leaving = None, True
                    slid = slid + 1 if state["reeling"] else 0
                else:
                    rows, slid = (rows + [bar[2]])[-120:], 0
            if seen and not bar and state["reeling"]:
                last_seen = state["last_seen"] = now  # reel is there, bar hidden for a moment
                time.sleep(0.005)
                continue

            state["hits"] = state["hits"] + 1 if bar else 0
            if bar and not state["reeling"] and state["hits"] < 2:
                bar = None
            if bar:
                last_seen = now
                state["last_seen"] = now
                if not state["reeling"]:
                    rec.log("reel started")
                    reel_start = now
                    cast_at = 0.0
                    stop_shake()
                    catches.start()
                state["reeling"] = True
                center = (bar[0] + bar[1]) / 2
                if prev_bar is None:
                    vel = 0.0
                else:
                    dt = max(1e-3, now - prev_bar[1])
                    vel = 0.6 * vel + 0.4 * (center - prev_bar[0]) / dt
                prev_bar = (center, now)
                if pilot:
                    target, duty = pilot.steer(seen, looked, now, args)
                elif len(fish_cols):
                    target = float(np.median(fish_cols))
                    if harpoons and args.tapping and state.get("size"):
                        target = harpoons.target(bar, target, now, state["size"])
                else:
                    target = center
                error = target - (center + vel * args.lead)
                if not pilot:
                    size = lullaby.size if lullaby else int(region().split(" ")[1].split("x")[0])
                    spot = float(np.median(fish_cols)) / size if len(fish_cols) else None
                    catches.look((bar[0] / size, bar[1] / size), spot, looked)
                if driver:
                    driver.free = catches.free
                    width = max(1, bar[1] - bar[0])
                    driver.duty = float(np.clip(0.5 + args.gain * error / width, 0.25, 0.95))
                    info = f"reeling: fish {target:5.0f} bar {center:5.0f} | {driver.status}"
                elif pilot:
                    tapper.duty = duty
                    info = (f"reeling: aim {target:5.0f} bar {center:5.0f} | "
                            f"notes: {pilot.caught} caught, {pilot.missed} missed")
                elif lullaby:
                    mouse.set(lullaby.steer(mouse.down, now, looked))
                    info = (f"reeling: fish {target:5.0f} bar {center:5.0f} | "
                            f"{'holding' if mouse.down else 'let go '} | clicks {lullaby.clicks}")
                elif clicking:
                    size = int(region().split(" ")[1].split("x")[0])
                    held = 0.5 if tapper.duty is None else tapper.duty
                    planner.see(bar, float(np.median(fish_cols)) if len(fish_cols) else None, size, looked, held)
                    tapper.duty = planner.share(now)
                    info = f"reeling: fish {target:5.0f} bar {center:5.0f} | clicking {tapper.duty:.0%}"
                elif not pilot and not args.tapping:
                    size = int(region().split(" ")[1].split("x")[0])
                    planner.see(bar, float(np.median(fish_cols)) if len(fish_cols) else None, size, looked, mouse.down)
                    also = harpoons.zone(now, size) if harpoons else ()
                    goals = None
                    if game:
                        spot = float(np.median(fish_cols)) if len(fish_cols) else None
                        game.look(minigames.View(state["picture"], bar, spot, looked), planner)
                        now = time.time()
                        goals = game.goals(now, planner)
                    mouse.set(planner.steer(mouse.down, now, also, goals))
                    info = f"reeling: fish {target:5.0f} bar {center:5.0f} | {'holding' if mouse.down else 'let go'}"
                    if harpoons:
                        info += f" | harpoons: {harpoons.hit} of {harpoons.shown} hit"
                    if game and game.done:
                        info = f"{info} | {game.status()}"[:110]
                elif not pilot and not harpoons and not catches.free and now - reel_start < START_HOLD:
                    tapper.duty = 1.0
                    info = "reeling: starting hold"
                else:
                    width = max(1, bar[1] - bar[0])
                    if harpoons:  # circles don't last long: move quicker
                        tapper.duty = float(np.clip(0.5 + QUICK * args.gain * error / width, 0.03, 0.97))
                    else:
                        tapper.duty = float(np.clip(0.5 + args.gain * error / width, 0.15, 0.85))
                    info = f"reeling: fish {target:5.0f} bar {center:5.0f} | tapping {tapper.duty:.0%}"
                    if harpoons:
                        info = (f"reeling: aim {target:5.0f} bar {center:5.0f} | "
                                f"harpoons: {harpoons.hit} of {harpoons.shown} hit")
            elif (lullaby or clicking or not (driver or pilot or args.tapping)) and state["reeling"] and not leaving and now - last_seen < 0.25:
                time.sleep(0.005)  # don't let go for one bad picture
                continue
            else:
                prev_bar = None
                if driver:
                    driver.duty = None
                else:
                    tapper.duty = None
                gone = now - last_seen
                if not (game and state["reeling"] and game.keep(now, planner)):
                    if mouse.down:
                        planner.changed = now
                    mouse.set(False)
                if game and state["reeling"]:
                    gone -= game.patience(now)
                if state["reeling"] and gone > (min(0.3, args.end_after) if slid >= 2 else args.end_after):
                    slid = 0
                    state["reeling"] = state["clear"] = False
                    state["last_seen"] = 0.0  # it's over, so nothing stops the next cast
                    rec.log("reel ended")
                    planner.reset()
                    said = catches.end()
                    if said and not pilot:
                        rec.log(said)
                        print(f"\r{said:75}")
                    if lullaby:
                        rec.log(f"lullaby: {lullaby.clicks} clicks")
                        lullaby.reset()
                    if skin:
                        skin.reset()
                    if game:
                        rec.log(f"{args.rod}: {game.status() or 'nothing happened'}")
                        game.reset()
                        game.done.clear()
                    if harpoons:
                        harpoons.finish()
                        rec.log(f"harpoons: {harpoons.hit} of {harpoons.shown} hit")
                    search(reel_over=True)
                    if pilot:
                        rec.log(f"notes: {pilot.caught} caught, {pilot.missed} missed")
                        print(f"\r{f'Reel over. Notes: {pilot.caught} caught, {pilot.missed} missed':75}")
                        pilot.reset()
                    if not args.no_cast:
                        cast_at = now + args.cast_delay
                elif cast_at and now >= cast_at:
                    cast_at = 0.0
                    last_cast = cast()
                    continue
                elif (not state["reeling"] and not args.no_cast and not cast_at
                      and now - last_cast > args.recast_after):
                    last_cast = cast()
                    continue
                elif args.no_cast and not state["reeling"] and now - INPUT["last"] > max(600, args.afk_guard):
                    # a click would cast, so turn the camera a tiny bit and back instead
                    rec.log("afk guard: moving the camera a little")
                    INPUT["last"] = now
                    hold_key(KEY_LEFT, 0.05)
                    hold_key(KEY_RIGHT, 0.05)
                    continue
                elif not args.no_cast and not state["reeling"] and now - INPUT["last"] > args.afk_guard:
                    rec.log("afk guard: no input for a while, forcing a cast")
                    stop_shake()
                    last_cast = cast()
                    continue
                if shake["on"]:
                    if now > shake["until"]:
                        stop_shake()
                    elif now >= shake["next"]:
                        press_key(KEY_ENTER)
                        shake["next"] = now + args.shake_every * random.uniform(0.8, 1.3)
                if state["reeling"]:
                    info = "lost reel..."
                elif cast_at:
                    info = f"casting in {cast_at - now:.1f}s..."
                elif shake["on"]:
                    info = "shaking (Enter)..."
                else:
                    info = f"waiting for a bite... (recast in {max(0, args.recast_after - (now - last_cast)):.0f}s)" + score()
            print(f"\r{info:75}", end="", flush=True)
            time.sleep(0.005)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        stop_shake()
        if driver:
            driver.duty = None
        if tapper:
            tapper.duty = None
        mouse.set(False)
        rec.stop()


def go_fishing(args, cfg):
    try:
        fish(args, cfg)
    except (subprocess.SubprocessError, OSError, ValueError):
        if not in_window() or window_open():
            raise
        print("\nThe game window was closed.")


HELP_TOP = """\
Fisch auto-fisher: casts, shakes and reels for you.

commands:
  (none) / run   start fishing
  setup          pick the reel bar area (screen freezes while you drag)
  test-click     hold left click on Roblox for 1s, to check clicks work
  position       only move the camera to the casting angle, to check it
  listen         show live rod-sound detection from the game audio
  isolate        macro gets its own input seat (Sway); add --mute to mute the game for you
  unisolate      undo isolate (or press Super+Shift+C)
  window         open Roblox in its own window, so you can use your PC while it fishes
                 (any desktop, needs Sway installed)
  close-window   close that window and Roblox with it
  record         record screen + audio for --seconds, for troubleshooting

saves (keep several setups and switch between them):
  save NAME      keep the current setup as NAME
  setup NAME     pick a new area and keep it as NAME
  load NAME      switch to NAME (stays in use until you change it)
  saves          list your saves
"""

HELP_BOTTOM = """\
examples:
  ./macro.py                        fish normally
  ./macro.py --jingle               fish with the Jingle Star Rod bell
  ./macro.py --cast-delay 1.5       wait longer after each catch
  ./macro.py isolate                then fish while using your PC
  ./macro.py save ocean             keep the current setup as "ocean"
  ./macro.py load ocean             switch back to it later

times are in seconds; [default] is shown in brackets.
"""


def build_parser():
    p = argparse.ArgumentParser(
        prog="./macro.py", usage="%(prog)s [command] [name] [options]",
        description=HELP_TOP, epilog=HELP_BOTTOM,
        formatter_class=lambda prog: argparse.RawDescriptionHelpFormatter(
            prog, max_help_position=30, width=90))
    p.add_argument("command", nargs="?", default="run", help=argparse.SUPPRESS,
                   choices=["run", "setup", "save", "load", "saves", "listen", "test-click",
                            "isolate", "unisolate", "window", "close-window", "record", "position"])
    p.add_argument("name", nargs="?", help=argparse.SUPPRESS)

    g = p.add_argument_group("modes")
    g.add_argument("-jingle", "--jingle", action="store_true",
                   help="ring the Jingle Star Rod bell while reeling")
    g.add_argument("-pinion", "--pinion", action="store_true",
                   help="catch the falling notes of the Pinion's Aria (no setup needed)")
    g.add_argument("-perfect", "--perfect", action=argparse.BooleanOptionalAction, default=True,
                   help="aim for perfect casts by reading the power meter, from any camera angle; "
                        "on unless you add --no-perfect")
    g.add_argument("--best-camera", action=argparse.BooleanOptionalAction, default=True,
                   help="perfect: put the camera close behind you, so the power meter is as big as it "
                        "can be (look at the water first); on unless you add --no-best-camera")
    g.add_argument("--no-cast", action="store_true", help="don't auto-cast")
    g.add_argument("--no-shake", action="store_true", help="don't auto-shake")
    g.add_argument("--auto-area", action="store_true",
                   help="find the reel area by itself, even if one is saved (always on if none is)")
    g.add_argument("--rod", metavar="NAME",
                   help="your rod's name, for rods with a minigame or with their own reel colors")
    g.add_argument("--no-harpoons", action="store_true",
                   help="Halibut Harpoon: only follow the fish, not the harpoon circle")
    g.add_argument("--no-minigame", action="store_true",
                   help="rods with a minigame: only follow the fish")
    g.add_argument("--special-key", choices=SPECIAL_KEYS, default="shift",
                   help="rods that need it: the special action key you set in Fisch [shift]")
    g.add_argument("--record", action="store_true", help="record screen, audio and events while fishing")

    g = p.add_argument_group("casting")
    g.add_argument("--cast-min", type=float, default=0.7, metavar="SEC", help="shortest cast hold without the meter [0.7]")
    g.add_argument("--cast-max", type=float, default=1.4, metavar="SEC", help="longest cast hold without the meter [1.4]")
    g.add_argument("--cast-lead", type=float, metavar="SEC",
                   help="let go this early to make up for lag [learned by itself]")
    g.add_argument("--zoom", type=int, default=3, metavar="N",
                   help="best camera: scroll steps to zoom back out [3]; higher = further away")
    g.add_argument("--tilt", type=int, default=30, metavar="DEG",
                   help="best camera: how many degrees it looks down [30]")
    g.add_argument("--turn-time", type=float, default=1.5, metavar="SEC",
                   help="best camera: how long to turn the camera for half a turn [1.5]")
    g.add_argument("--cast-delay", type=float, default=0.2, metavar="SEC",
                   help="wait after a catch before casting [0.2]")
    g.add_argument("--recast-after", type=float, default=20, metavar="SEC",
                   help="cast again if no bite for this long [20]")
    g.add_argument("--afk-guard", type=float, default=45, metavar="SEC",
                   help="force a cast if no input was sent for this long [45]")
    g.add_argument("--start-delay", type=float, default=3, metavar="SEC",
                   help="wait before the first cast [3]")

    g = p.add_argument_group("shaking")
    g.add_argument("--shake-start", type=float, default=0.25, metavar="SEC",
                   help="wait after casting before pressing Enter [0.25]")
    g.add_argument("--shake-every", type=float, default=0.15, metavar="SEC",
                   help="time between Enter presses, slightly randomized [0.15]")
    g.add_argument("--shake-time", type=float, default=15, metavar="SEC",
                   help="give up shaking after this long [15]")

    g = p.add_argument_group("reeling")
    g.add_argument("--tapping", action="store_true",
                   help="steer by tapping quickly, like before, instead of holding and letting go")
    g.add_argument("--lead", type=float, default=0.3, metavar="SEC",
                   help="predict the bar this far ahead [0.3]; raise if it overshoots")
    g.add_argument("--gain", type=float, default=1.5, metavar="N",
                   help="steering strength [1.5]")
    g.add_argument("--tap-every", type=float, metavar="SEC",
                   help="time between reeling taps [0.12, pinion: 0.06]; lower = faster taps")
    g.add_argument("--end-after", type=float, default=1.0, metavar="SEC",
                   help="bar gone this long = reel over [1]; quicker if it's seen sliding away")
    g.add_argument("--requiem-gap", type=float, default=0.5, metavar="SEC",
                   help="Requiem: wait at least this long between a press and a release [0.5]; "
                        "raise if the line snaps")
    g.add_argument("--fish-tolerance", type=int, default=25, metavar="N",
                   help="fish line color match [25]")

    g.add_argument("--pinion-lead", type=float, default=0.03, metavar="SEC",
                   help="pinion: delay between a click and the bar reacting [0.03]")
    g.add_argument("--pinion-gain", type=float, default=10, metavar="N",
                   help="pinion: steering strength [10]")
    g.add_argument("--pinion-accel", type=float, default=2.3, metavar="N",
                   help="pinion: how hard the bar speeds up, in bar tracks/s^2 [2.3]")

    g = p.add_argument_group("audio / tools")
    g.add_argument("--lullaby-lag", type=float, default=0.03, metavar="SEC",
                   help="Lullaby: how long a click takes to reach the game [0.03]")
    g.add_argument("--lullaby-accel", type=float, default=1.3, metavar="N",
                   help="Lullaby: how quickly the bar speeds up, in reel widths [1.3]")
    g.add_argument("--bell-level", type=float, default=80, metavar="N",
                   help="how loud the bell must be to count [80]")
    g.add_argument("--mute", action="store_true",
                   help="isolate, window: mute the game for you (the macro still hears it)")
    g.add_argument("--sensitivity", type=float, default=SENSITIVITY, metavar="N",
                   help=f"window: mouse sensitivity for the camera [{SENSITIVITY}]; 1 = like normal")
    g.add_argument("--scroll-speed", type=float, default=1.0, metavar="N",
                   help="window: scroll wheel speed [1]")
    g.add_argument("--window-size", metavar="WxH", help="window: size, for example 1280x720")
    g.add_argument("--close-roblox", action="store_true",
                   help="window: close a Roblox that's already running first")
    g.add_argument("--source", metavar="SRC", help="listen: audio source or .wav file")
    g.add_argument("--seconds", type=float, default=60, metavar="SEC", help="record: how long [60]")
    return p


def main():
    p = build_parser()
    args = p.parse_args()
    if args.command in ("save", "load") and not args.name:
        p.error(f"{args.command} needs a name, for example: ./macro.py {args.command} ocean")
    if args.name and args.command not in ("setup", "save", "load"):
        p.error(f"{args.command} doesn't take a name")

    if args.mute and args.command not in ("isolate", "window"):
        p.error("--mute only works with isolate and window: ./macro.py isolate --mute")
    if args.window_size and not re.fullmatch(r"\d{3,4}x\d{3,4}", args.window_size):
        p.error("--window-size looks like this: 1280x720")

    # these act on the normal desktop
    if args.command == "window":
        return window_on(sensitivity=args.sensitivity, scroll=args.scroll_speed,
                         size=args.window_size, mute=args.mute,
                         close_roblox=args.close_roblox)
    if args.command == "close-window":
        return window_close()
    if args.command == "isolate":
        return isolate_on(args.mute)
    if args.command == "unisolate":
        return isolate_off()
    use_window()

    if args.command == "record":
        record(args.seconds)
    elif args.command == "position":
        if not own_input():
            print(f"Starting in {args.start_delay:.0f}s: click into the Roblox window now.")
            time.sleep(args.start_delay)
        if set_position(args):
            print("Done. Adjust with --zoom, --tilt and --turn-time.")
    elif args.command == "test-click":
        test_click()
    elif args.command == "setup":
        setup()
        if args.name:
            save_setup(args.name)
    elif args.command == "save":
        save_setup(args.name)
    elif args.command == "load":
        load_setup(args.name)
    elif args.command == "saves":
        list_setups()
    elif args.command == "listen":
        print("Shows the bell-pitch level. JINGLE = bell heard, BOOM = nerf heard. Ctrl+C to stop.")
        try:
            BellListener(args.bell_level, show=True, source=args.source).run()
        except KeyboardInterrupt:
            print()
    else:
        cfg = load_config()
        if args.jingle and args.pinion:
            p.error("pick one: --jingle or --pinion")
        go_fishing(args, cfg)


if __name__ == "__main__":
    main()
