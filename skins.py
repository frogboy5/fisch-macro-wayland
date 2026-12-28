"""Rods whose reel has its own colors: finds the bar and the fish by those, instead of by white.

skins.json has each rod's colors, measured from the reel pictures on the Official Fisch Wiki
(fischipedia.org, CC BY-NC-SA 4.0): the bar from left to right, the track behind it from left
to right, and the fish line, each at ROWS heights.
"""
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image

FILE = Path(__file__).with_name("skins.json")
COLS, ROWS = 240, 5  # the track is shrunk to this many colors before comparing
CAP = 60.0  # a color that's further off than this counts as "different", however far it is
ROUGH = 4  # the first search uses this many times fewer columns
LINE = 3  # width of the fish line, in columns


def load():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {}


def stretch(colors, n):
    """Colors along a line -> the same line with n points. colors: [place][row][rgb]"""
    c = np.asarray(colors, np.float32)
    at = (np.arange(n) + 0.5) / n * len(c) - 0.5
    low = np.clip(np.floor(at).astype(int), 0, len(c) - 1)
    high = np.minimum(low + 1, len(c) - 1)
    part = np.clip(at - low, 0, 1)[:, None, None].astype(np.float32)
    return c[low] * (1 - part) + c[high] * part


def off(a, b):
    """How different the colors are, per column."""
    return np.minimum(np.abs(a - b).mean(axis=-1), CAP).mean(axis=-1)


class Skin:
    """Reads one rod's reel. All positions are in pixels of the picture it's given."""

    def __init__(self, data):
        self.track = stretch(data["track"], COLS)
        self.rough_track = stretch(data["track"], COLS // ROUGH)
        self.fish = np.asarray(data["fish"], np.float32)
        self.ends = np.asarray(data["ends"], np.float32)  # of the fish line, outside the bar
        self.bars = {}
        self.data = data
        self.gap = data["gap"]  # how different the bar is from the track in the wiki's picture
        self.reset()

    def reset(self):
        self.width = self.row = self.last = None
        self.at = 0.0  # when the bar was last seen in its own colors

    def bar(self, w):
        if w not in self.bars:
            self.bars[w] = stretch(self.data["bar"], w)
        return self.bars[w]

    @staticmethod
    def shrink(picture, top, tall):
        small = picture.resize((COLS, ROWS), Image.Resampling.BOX, (0, top, picture.width, top + tall))
        return np.asarray(small, np.float32).transpose(1, 0, 2)

    @staticmethod
    def edges(picture, top, tall):
        """The rows just above and below the bar, where only the fish line sticks out."""
        out = []
        for y in (top - 0.3 * tall, top + 1.18 * tall):
            thick = max(1, 0.12 * tall)
            y = max(0, min(picture.height - thick, y))
            small = picture.resize((COLS, 1), Image.Resampling.BOX,
                                   (0, y, picture.width, min(picture.height, y + thick)))
            out.append(np.asarray(small, np.float32)[0])
        return np.stack(out, axis=1)

    def fit(self, seen, widths, near=None, middle=False):
        """Best place for the bar: (gain, left, width, cost of the whole track).
        near = only try places close to this one. middle = only try the middle of the track."""
        away = off(seen, self.track if len(seen) == COLS else self.rough_track)
        total = np.r_[0, np.cumsum(away)]
        best = (-1e9, 0, widths[0], float(total[-1]))
        for w in widths:
            first, last = 0, len(seen) - w
            if middle:
                first = max(0, last // 2 - 1)
                last = min(last, first + 3)
            elif near is not None:
                first, last = max(0, near - 6), min(last, near + 6)
            if last < first:
                continue
            windows = np.lib.stride_tricks.sliding_window_view(seen[first:last + w], w, axis=0)
            inside = np.minimum(np.abs(windows.transpose(0, 3, 1, 2) - self.bar(w)).mean(-1),
                                CAP).mean((1, 2)) * w
            gain = total[first + w:last + w + 1] - total[first:last + 1] - inside
            i = int(np.argmax(gain))
            if gain[i] > best[0]:
                best = (float(gain[i]), first + i, w, float(total[-1]))
        return best

    def scan(self, picture, tall, rows, width=None, middle=False):
        """Best (cost, gain per column, left, width, top, colors) over these rows.
        A quick search with few columns first, then an exact one around the best place."""
        if width:
            small = range(max(3, width // ROUGH - 1), min(COLS // ROUGH - 1, width // ROUGH + 2))
            exact = range(max(8, width - 4), min(COLS - 1, width + 5), 2)
        else:
            small = range(4, COLS // ROUGH - 2, 2)
        found = None
        rows = list(rows)
        step = rows[1] - rows[0] if len(rows) > 1 else 0
        for n, top in enumerate(rows):
            if n + 1 == len(rows) and step > 2:  # now the rows in between, around the best one
                best = found[3] if found else top
                rows += [y for y in range(best - step + 2, best + step, 2)
                         if y != best and 0 <= y <= picture.height - tall]
                step = 0
            seen = self.shrink(picture, top, tall)
            gain, left, w, away = self.fit(seen.reshape(-1, ROUGH, ROWS, 3).mean(axis=1), small,
                                           middle=middle)
            if found is None or away - gain < found[0]:
                found = (away - gain, left * ROUGH, w * ROUGH, top, seen)
        _, left, w, top, seen = found
        if not width:
            exact = range(max(8, w - 10), min(COLS - 1, w + 11), 2)
        gain, left, w, away = self.fit(seen, exact, left)
        return (away - gain) / COLS, gain / w, left, w, top, seen

    def sure(self, hit, known):
        cost, gain = hit[:2]
        return cost < 26 and (cost < 0.5 * self.gap + 4 and gain > 0.45 * self.gap
                              or known and gain > 0.6 * self.gap)

    def read(self, picture, reeling=False, now=None):
        """(bar, fish) with bar = (left, right, row), or (None, None).
        The picture is as wide as the track, and taller."""
        now = time.time() if now is None else now
        tall = min(round(self.data["tall"] * picture.width), picture.height)
        rows = range(0, picture.height - tall + 1, max(2, tall // 6))
        known = bool(reeling and self.width)
        if known:
            hit = None
            if self.row + tall <= picture.height:
                hit = self.scan(picture, tall, [self.row], self.width)
            if not hit or not self.sure(hit, True):
                # the reel slides in and out, so it can be on another row
                hit = self.scan(picture, tall, rows, self.width)
        else:
            # a reel starts with the bar and the fish in the middle
            hit = self.scan(picture, tall, rows, middle=True)
            if self.gap >= 40 and not self.sure(hit, False):
                hit = self.scan(picture, tall, rows)
        _, _, left, w, top, seen = hit
        scale = picture.width / COLS
        if self.sure(hit, known):
            fish = self.find_fish(seen, self.edges(picture, top, tall), left, w, True,
                                  6 if known else 10)
            exact = self.gap >= 40 and hit[0] < 0.25 * self.gap and hit[1] > 0.7 * self.gap
            if not known and not exact and (
                    fish is None or self.gap < 40 and abs(fish / COLS - 0.5) > 0.06):
                return None, None  # every reel has a fish: this is scenery
            self.width, self.row, self.last, self.at = w, top, left, now
        else:
            if not known or now - self.at > 2.5:
                return None, None
            # The bar changes color while the fish is outside it: look for its size instead, or
            # leave it where it last was. The fish line shows that the reel is still there.
            top, w = self.row, self.width
            seen, edges = self.shrink(picture, top, tall), self.edges(picture, top, tall)
            left = self.moved(seen, w)
            if left is None:
                if now - self.at > 0.7:
                    return None, None
                left = self.last
            fish = self.find_fish(seen, edges, left, w, False, 12)
            if fish is None:
                return None, None
            self.last = left
        bar = (int(left * scale), int((left + w) * scale) - 1, top + tall // 2)
        return bar, None if fish is None else fish * scale

    def moved(self, seen, w):
        away = np.minimum(off(seen, self.track), 40)
        total = np.r_[0, np.cumsum(away)]
        inside = (total[w:] - total[:-w]) / w
        i = int(np.argmax(inside))
        outside = (total[-1] - inside[i] * w) / (COLS - w)
        return i if outside < 18 and inside[i] - outside > 5 else None

    def find_fish(self, seen, edges, left, w, sure, least=6):
        expected = self.track.copy()
        expected[left:left + w] = self.bar(w) if sure else np.median(seen[left:left + w], axis=0)
        better = off(seen, expected) - off(seen, self.fish)
        # outside the bar the line stands out from what's next to it
        far = off(edges, self.ends)
        pad = np.pad(far, 5, "edge")
        better += np.clip(np.minimum(pad[:-10], pad[10:]) - far, -20, 40)
        score = np.convolve(better, np.ones(LINE) / LINE, "same")
        # the ends of the bar never fit exactly
        for edge in (left, left + w):
            score[max(0, edge - 1):edge + 1] -= 8
        score[:4] = score[-4:] = -99  # nor do the ends of the track
        i = int(np.argmax(score))
        return i + 0.5 if score[i] > least else None
