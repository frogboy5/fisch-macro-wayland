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
    """How many degrees the camera tilted up between two pictures (grey arrays of the same part of
    the window, whole window height tall), or None if that can't be seen clearly."""
    h = before.shape[0]
    focal = h / 2 / math.tan(math.radians(VIEW / 2))
    top, bottom = round(0.2 * h), round(0.8 * h)
    pair = []
    for a in (before, after):
        a = a[top:bottom].astype(np.float32)
        a = a[:, :-1] - a[:, 1:]  # outlines only, so brightness doesn't matter
        a = np.sign(a) * np.minimum(abs(a), 12)
        pair.append(a)
    a, b = pair
    if a.std() < 0.15 or b.std() < 0.15:
        return None
    scores, most = [], round(min(0.35 * h, focal * math.tan(math.radians(3 * expected))))
    for s in range(-round(0.02 * h), most + 1):
        p, q = (a[:len(a) - s], b[s:]) if s >= 0 else (a[-s:], b[:s])
        scores.append(float((p * q).sum() / math.sqrt(float((p * p).sum()) * float((q * q).sum()) + 1)))
    scores = np.array(scores)
    shift = np.arange(len(scores)) - round(0.02 * h)
    scores[abs(shift) < 4] = -1  # things stuck to the screen never move
    k = int(scores.argmax())
    rest = scores[abs(shift - shift[k]) > 0.012 * h]
    if scores[k] < 0.12 or shift[k] < 4 or scores[k] < 1.5 * rest.max():
        return None
    return math.degrees(math.atan(shift[k] / focal))
