#!/usr/bin/env python3
import argparse
import io
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

CONFIG = Path(__file__).with_name("reel_config.json")
FISH_COLOR = [64, 72, 81]


def run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, timeout=5).stdout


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
    subprocess.run(["grim", "-o", o["name"], str(shot)], check=True)
    focus_output(o["name"])
    was_full = compositor() == "sway" and (sway_sober_node() or {}).get("fullscreen_mode")
    try:
        proc = subprocess.Popen([sys.executable, "-c", SELECTOR, str(shot), str(o["x"]),
                                 str(o["y"]), str(o["width"]), str(o["height"])],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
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


def find_bar(arr, brown=False):
    """Search every other row of the strip for a solid white bar; if several rows have one,
    take the one nearest the middle (where the bar was when you ran setup).
    brown=True also accepts the brown bar you get when the fish is outside it (only used
    while already reeling, so brown scenery can't start a fake reel)."""
    mask = bright_mask(arr, brown)
    dark = arr.max(axis=2) < 60
    need = max(8, int(arr.shape[1] * 0.06))
    piece = max(3, int(arr.shape[1] * 0.015))
    mid = arr.shape[0] / 2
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


STATE = Path(__file__).with_name(".isolate_state.json")
YDO = "9011:26214:ydotoold_virtual_device"


def isolated():
    return STATE.exists()


def macro_seat():
    return "macro" if isolated() else "seat0"


def unload_audio():
    if STATE.exists():
        move_sober_audio(run(["pactl", "get-default-sink"]).decode().strip())
        for m in json.loads(STATE.read_text())["modules"]:
            subprocess.run(["pactl", "unload-module", m], capture_output=True)
        STATE.unlink()


def isolate_on(mute=False):
    if compositor() != "sway":
        sys.exit("Isolate mode needs Sway (it uses Sway's multi-seat support).")
    unload_audio()
    sway("reload")
    time.sleep(1.5)
    sway(f'seat macro attach "{YDO}"')
    null = run(["pactl", "load-module", "module-null-sink", "sink_name=fisch",
                "sink_properties=device.description=Fisch"]).decode().strip()
    STATE.write_text(json.dumps({"modules": [null]}))
    if not mute:
        # play the private channel on your normal output too, so you still hear the game
        loop = run(["pactl", "load-module", "module-loopback", "source=fisch.monitor",
                    "latency_msec=30"]).decode().strip()
        STATE.write_text(json.dumps({"modules": [loop, null]}))
    move_sober_audio("fisch")
    print("Isolated: the macro has its own seat, your mouse and keyboard stay normal.")
    if mute:
        print("Game audio is muted for you (the macro still hears the jingle).")
    else:
        print("You still hear the game. To mute it: './macro.py isolate --mute'.")
    print("Undo: './macro.py unisolate' or Super+Shift+C.")


def move_sober_audio(sink):
    inputs = json.loads(run(["pactl", "-f", "json", "list", "sink-inputs"]))
    for i in inputs:
        if "sober" in json.dumps(i.get("properties", {})).lower():
            subprocess.run(["pactl", "move-sink-input", str(i["index"]), sink])


def isolate_off():
    if compositor() == "sway":
        sway("reload")
    unload_audio()
    print("Back to normal: one seat, normal audio.")


SOBER = "org.vinegarhq.Sober"


def compositor():
    if os.environ.get("SWAYSOCK"):
        return "sway"
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    sys.exit("Unsupported desktop: this macro supports Sway and Hyprland (Wayland).")


def sway(cmd):
    try:
        return subprocess.run(["swaymsg", cmd], capture_output=True, text=True, timeout=3)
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
    if compositor() == "sway":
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
        subprocess.run(["ydotool", "key", f"{code}:1", f"{code}:0"], capture_output=True, timeout=2)
        INPUT["last"] = time.time()
    except subprocess.TimeoutExpired:
        pass


def test_click():
    if isolated():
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
        self.source = source or ("fisch.monitor" if isolated() else "@DEFAULT_MONITOR@")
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
START_HOLD = 1.75


class BeatDriver(threading.Thread):

    def __init__(self, mouse, beat, ear):
        super().__init__(daemon=True)
        self.mouse, self.beat, self.ear = mouse, beat, ear
        self.duty = None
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
                time.sleep(START_HOLD)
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
            t0 = time.time()
            self.mouse.set(True)
            if d >= 1:
                time.sleep(0.005)
                continue
            every = self.every * random.uniform(0.85, 1.15)
            time.sleep(every * d)
            self.mouse.set(False)
            time.sleep(max(every * (1 - d) / 2, t0 + every - time.time()))


class Recorder:

    def __init__(self):
        self.out = Path(__file__).with_name("recordings") / time.strftime("%Y%m%d-%H%M%S")
        self.out.mkdir(parents=True)
        self.start = time.time()
        self.log_file = open(self.out / "events.log", "w", buffering=1)
        src = "fisch.monitor" if isolated() else "@DEFAULT_MONITOR@"
        self.audio = subprocess.Popen(["parec", "-d", src, "--file-format=wav", "--rate=22050",
                                       "--channels=1", str(self.out / "audio.wav")])
        self.running = True
        self.frames = 0
        threading.Thread(target=self._frames, daemon=True).start()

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

    def log(self, msg):
        self.log_file.write(f"{time.time() - self.start:7.3f} {msg}\n")

    def stop(self):
        self.running = False
        self.audio.terminate()
        print(f"\nSaved {self.frames} frames + audio.wav + events.log in {self.out}")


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
    box = {"geom": None, "checked": 0.0}

    def region():
        if time.time() - box["checked"] > 1.0:
            box["checked"] = time.time()
            r = sober_rect()
            if r:
                fx, fy, fw, fh = cfg["reel_box"]
                # Search a taller strip than the saved box, so the bar is found even if the
                # window size changed and Roblox moved it up or down a little.
                pad = max(fh, 0.05) * r["height"]
                top = max(r["y"], round(r["y"] + fy * r["height"] - pad))
                bottom = min(r["y"] + r["height"], round(r["y"] + (fy + fh) * r["height"] + pad))
                box["geom"] = (f"{r['x'] + round(fx * r['width'])},{top} "
                               f"{max(1, round(fw * r['width']))}x{max(1, bottom - top)}")
        if not box["geom"]:
            sys.exit("Couldn't find the Roblox (Sober) window.")
        return box["geom"]
    state = {"reeling": False, "last_seen": 0.0, "hits": 0}

    driver = tapper = None
    if args.jingle:
        ear = BellListener(args.bell_level, on_event=rec.log)
        ear.start()
        driver = BeatDriver(mouse, BEAT, ear)
        driver.start()
    else:
        tapper = TapDriver(mouse, args.tap_every)
        tapper.start()

    shake = {"on": False, "until": 0.0, "next": 0.0}

    def stop_shake():
        shake["on"] = False

    def reel_visible():
        if time.time() - state["last_seen"] < 0.5:
            return True
        return find_bar(np.asarray(grab(region()))) is not None

    def cast():
        if reel_visible():
            rec.log("cast skipped: reel bar already on screen")
            print(f"\r{'Not casting: something white is where the reel bar goes.':70}")
            return time.time() - args.recast_after / 2
        print(f"\r{'Casting...':70}", end="", flush=True)
        mouse.set(True)
        start = time.time()
        hold = random.uniform(args.cast_min, args.cast_max)
        while time.time() - start < hold:
            if reel_visible():
                rec.log("cast aborted: reel appeared")
                break
            time.sleep(0.03)
        mouse.set(False)
        if not args.no_shake and not reel_visible():
            t = time.time()
            shake["on"], shake["until"], shake["next"] = True, t + args.shake_time, t + args.shake_start
        rec.log(f"cast released after {time.time() - start:.3f}s")
        return time.time()

    print("DISCLAIMER: try not to have a white or bright background behind the reel bar while")
    print("fishing. The bar is found by its white color, so a white background can confuse it.\n")
    if isolated():
        move_sober_audio("fisch")
        print("Isolated: the macro uses its own seat, use your mouse anywhere.")
    else:
        print(f"Starting in {args.start_delay:.0f}s: click into the Roblox window now.")
        time.sleep(args.start_delay)
    last_cast = cast() if not args.no_cast else time.time()
    last_seen, prev_bar, reel_start, cast_at, vel = 0.0, None, 0.0, 0.0, 0.0

    try:
        while True:
            try:
                arr = np.asarray(grab(region()))
            except (subprocess.SubprocessError, OSError, ValueError):
                time.sleep(0.2)
                continue
            bar = find_bar(arr, brown=state["reeling"])
            fish_cols = (np.nonzero(fish_mask(arr, fish_col, args.fish_tolerance, bar[2]))[0]
                         if bar else np.array([]))
            now = time.time()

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
                state["reeling"] = True
                center = (bar[0] + bar[1]) / 2
                if prev_bar is None:
                    vel = 0.0
                else:
                    dt = max(1e-3, now - prev_bar[1])
                    vel = 0.6 * vel + 0.4 * (center - prev_bar[0]) / dt
                prev_bar = (center, now)
                if len(fish_cols):
                    target = float(np.median(fish_cols))
                else:
                    target = center
                error = target - (center + vel * args.lead)
                if driver:
                    width = max(1, bar[1] - bar[0])
                    driver.duty = float(np.clip(0.5 + args.gain * error / width, 0.25, 0.95))
                    info = f"reeling: fish {target:5.0f} bar {center:5.0f} | {driver.status}"
                elif now - reel_start < START_HOLD:
                    tapper.duty = 1.0
                    info = "reeling: starting hold"
                else:
                    width = max(1, bar[1] - bar[0])
                    tapper.duty = float(np.clip(0.5 + args.gain * error / width, 0.15, 0.85))
                    info = f"reeling: fish {target:5.0f} bar {center:5.0f} | tapping {tapper.duty:.0%}"
            else:
                prev_bar = None
                if driver:
                    driver.duty = None
                else:
                    tapper.duty = None
                mouse.set(False)
                gone = now - last_seen
                if state["reeling"] and gone > args.end_after:
                    state["reeling"] = False
                    rec.log("reel ended")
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
                elif not state["reeling"] and now - INPUT["last"] > args.afk_guard:
                    rec.log("afk guard: no input for a while, forcing a cast")
                    stop_shake()
                    last_cast = cast() if not args.no_cast else time.time()
                    if args.no_cast:
                        mouse.tap()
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
                    info = f"waiting for a bite... (recast in {max(0, args.recast_after - (now - last_cast)):.0f}s)"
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


HELP_TOP = """\
Fisch auto-fisher: casts, shakes and reels for you.

commands:
  (none) / run   start fishing
  setup          pick the reel bar area (screen freezes while you drag)
  test-click     hold left click on Roblox for 1s, to check clicks work
  listen         show live rod-sound detection from the game audio
  isolate        macro gets its own input seat (Sway); add --mute to mute the game for you
  unisolate      undo isolate (or press Super+Shift+C)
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


def main():
    p = argparse.ArgumentParser(
        prog="./macro.py", usage="%(prog)s [command] [name] [options]",
        description=HELP_TOP, epilog=HELP_BOTTOM,
        formatter_class=lambda prog: argparse.RawDescriptionHelpFormatter(
            prog, max_help_position=30, width=90))
    p.add_argument("command", nargs="?", default="run", help=argparse.SUPPRESS,
                   choices=["run", "setup", "save", "load", "saves", "listen", "test-click",
                            "isolate", "unisolate", "record"])
    p.add_argument("name", nargs="?", help=argparse.SUPPRESS)

    g = p.add_argument_group("modes")
    g.add_argument("-jingle", "--jingle", action="store_true",
                   help="ring the Jingle Star Rod bell while reeling")
    g.add_argument("--no-cast", action="store_true", help="don't auto-cast")
    g.add_argument("--no-shake", action="store_true", help="don't auto-shake")
    g.add_argument("--record", action="store_true", help="record screen, audio and events while fishing")

    g = p.add_argument_group("casting")
    g.add_argument("--cast-min", type=float, default=0.7, metavar="SEC", help="shortest cast hold [0.7]")
    g.add_argument("--cast-max", type=float, default=1.4, metavar="SEC", help="longest cast hold [1.4]")
    g.add_argument("--cast-delay", type=float, default=0.5, metavar="SEC",
                   help="wait after a catch before casting [0.5]")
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
    g.add_argument("--lead", type=float, default=0.3, metavar="SEC",
                   help="predict the bar this far ahead [0.3]; raise if it overshoots")
    g.add_argument("--gain", type=float, default=1.5, metavar="N",
                   help="steering strength [1.5]")
    g.add_argument("--tap-every", type=float, default=0.12, metavar="SEC",
                   help="time between reeling taps [0.12]; lower = faster taps")
    g.add_argument("--end-after", type=float, default=1.5, metavar="SEC",
                   help="bar gone this long = reel over [1.5]")
    g.add_argument("--fish-tolerance", type=int, default=25, metavar="N",
                   help="fish line color match [25]")

    g = p.add_argument_group("audio / tools")
    g.add_argument("--bell-level", type=float, default=80, metavar="N",
                   help="how loud the bell must be to count [80]")
    g.add_argument("--mute", action="store_true",
                   help="isolate: mute the game for you (the macro still hears it)")
    g.add_argument("--source", metavar="SRC", help="listen: audio source or .wav file")
    g.add_argument("--seconds", type=float, default=60, metavar="SEC", help="record: how long [60]")
    args = p.parse_args()
    if args.command in ("save", "load") and not args.name:
        p.error(f"{args.command} needs a name, for example: ./macro.py {args.command} ocean")
    if args.name and args.command not in ("setup", "save", "load"):
        p.error(f"{args.command} doesn't take a name")

    if args.mute and args.command != "isolate":
        p.error("--mute only works with isolate: ./macro.py isolate --mute")

    if args.command == "record":
        record(args.seconds)
    elif args.command == "isolate":
        isolate_on(args.mute)
    elif args.command == "unisolate":
        isolate_off()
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
        if "reel_box" not in cfg:
            print("The reel area needs to be picked again (it now follows the Roblox window).")
            cfg = setup("reel")
        fish(args, cfg)


if __name__ == "__main__":
    main()
