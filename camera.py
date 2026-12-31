"""Works out how far to move the mouse to tilt the Roblox camera by a real angle."""
import math
import re
from pathlib import Path

import numpy as np

SETTINGS = Path.home() / ".var/app/org.vinegarhq.Sober/data/sober/appData/GlobalBasicSettings_13.xml"
DEGREES = 0.385  # how far one step of the mouse tilts the camera at sensitivity 1
VIEW = 70  # Roblox's up-down field of view in degrees


def sensitivity():
    """Your in-game camera sensitivity in first person, or None if it can't be read."""
    try:
        text = SETTINGS.read_text(errors="replace")
        found = (re.search(r'name="MouseSensitivityFirstPerson">\s*<X>[^<]*</X>\s*<Y>([\d.]+)', text)
                 or re.search(r'name="MouseSensitivity">([\d.]+)', text))
        value = float(found[1])
        return value if 0.005 < value < 20 else None
    except (OSError, TypeError, ValueError):
        return None


def tilted(before, after, expected):
    """How many degrees the camera tilted up between two pictures (grey arrays from the middle of the
    window, as tall as the window), or None if that can't be seen clearly."""
    h, w = before.shape
    a, b = (np.clip(np.diff(p.astype(np.int16), axis=0), -12, 12) for p in (before, after))  # sideways edges
    stuck = (abs(a - b) < 2) & (abs(a) > 2)  # stuck to the screen, like a list of quests
    small = 3
    rows, cols = (h - 1) // small, w // small
    focal = h / small / 2 / math.tan(math.radians(VIEW / 2))
    # a tilt stretches the picture towards the edges. Seen on a round screen it's only a shift
    angle = np.arange(-round(0.5 * focal), round(0.5 * focal) + 1) / focal
    y = np.clip(np.round(focal * np.tan(angle) + rows / 2), 0, rows - 1).astype(int)
    u = np.arange(-round(0.42 * cols), round(0.42 * cols) + 1)
    x = np.clip(np.round(u / np.cos(angle)[:, None] + cols / 2), 0, cols - 1).astype(int)
    pair = []
    for p in (a, b):
        p = np.where(stuck, 0, p)[:rows * small, :cols * small].astype(np.float32)
        p = p.reshape(rows, small, cols, small).mean(axis=(1, 3))
        pair.append(p[y[:, None], x])
    a, b = pair
    guess = focal * math.radians(expected)
    shifts = np.arange(round(-0.8 * guess), min(round(2.8 * guess), round(0.6 * len(a))) + 1)
    scores = []
    for s in shifts:
        p, q = (a[:len(a) - s], b[s:]) if s >= 0 else (a[-s:], b[:s])
        scores.append(float((p * q).sum()) / math.sqrt(float((p * p).sum()) * float((q * q).sum()) + 1))
    scores = np.array(scores)
    k = int(np.where(shifts > 0.35 * guess, scores, -1).argmax())
    rest = scores[abs(shifts - shifts[k]) > 4]
    if not 0 < k < len(scores) - 1 or scores[k] < 0.12 or scores[k] < 1.5 * rest.max(initial=0):
        return None
    return math.degrees(shifts[k] / focal)


# Every step of the scroll wheel zooms out from this many studs to 1.5 times that plus 1. In first person
# it's half a stud. The power meter is about 4 studs tall.
METER = 4.0


def meter_size(away):
    """How tall the power meter is from this many studs away, as a part of the window height."""
    return METER / (2 * away * math.tan(math.radians(VIEW / 2)))


def scrolls(tall, small, big):
    """How many steps to zoom in (or out, if below 0) to get the meter from this size to between small
    and big, all as parts of the window height."""
    away, steps = METER / (2 * tall * math.tan(math.radians(VIEW / 2))), 0
    while meter_size(away) < small and away > 2.5 and steps < 8:
        away, steps = (away - 1) / 1.5, steps + 1
    while meter_size(away) > big and steps > -8:
        away, steps = 1.5 * away + 1, steps - 1
    return steps
