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
    LONG = 2.5  # the bar can be hard to see for this many seconds before the reel counts as over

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
            if not known or now - self.at > self.LONG:
                return None, None
            # The bar changes color while the fish is outside it: look for its size instead, or
            # leave it where it last was. The fish line shows that the reel is still there.
            top, w = self.row, self.width
            seen, edges = self.shrink(picture, top, tall), self.edges(picture, top, tall)
            self.picture = picture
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


class Faint(Skin):
    """For rods whose bar turns see-through while the fish is outside it. Its size is known by then,
    if the usual way doesn't find it this looks for two upright edges that far apart."""
    LONG = 6.0

    def moved(self, seen, w):
        usual = super().moved(seen, w)
        if usual is not None:
            return usual
        level = seen.max(axis=2).mean(axis=1)
        step = abs(np.diff(level, prepend=level[:1]))
        step = np.maximum(step, np.r_[step[1:], 0])
        both = np.minimum(step[:-w], step[w:])
        # it can't have jumped far since the last look
        both = both - 0.3 * abs(np.arange(len(both)) - self.last)
        i = int(np.argmax(both))
        return i if both[i] > 3 else None


class Noiseform(Faint):
    """The Noiseform. Its track has a thin light border, which turns dark where the bar is."""
    BORDER, OUT = 0.0215, 0.032  # how far from the middle the border is, and the fish line sticks out

    def rows(self, height, reach):
        """Brightness of the rows around this height, above and below the middle of the reel."""
        wide = self.picture.width
        mid = self.row + 0.5 * self.data["tall"] * wide
        a = np.asarray(self.picture, np.float32)[..., :3].max(axis=2)
        for side in (-1, 1):
            y = round(mid + side * height * wide)
            yield a[max(0, y - reach):max(0, y + reach + 1)]

    def moved(self, seen, w):
        wide = self.picture.width
        n, end = max(2, round(0.004 * wide)), round(0.04 * wide)
        dark = np.zeros(wide, np.float32)
        for rows in self.rows(self.BORDER, 3 * n):
            if len(rows) < 6 * n + 1:
                return None
            light = rows[n:-n] - (rows[:-2 * n] + rows[2 * n:]) / 2
            # the bar can't be at both ends of the track, so the border shows its exact row there
            y = int(np.maximum(light[:, 4:end].mean(axis=1), light[:, -end:-4].mean(axis=1)).argmax())
            dark -= np.clip(light[y], -30, 30)
        size = round(w * wide / COLS)
        total = np.r_[0, np.cumsum(dark)]
        inside = (total[size:] - total[:-size]) / size
        outside = (total[-1] - inside * size) / (wide - size)
        sure = inside - outside
        # the pattern behind it hides the border in places, and it can't have jumped far
        i = int(np.argmax(sure - 0.4 * COLS / wide * abs(np.arange(len(sure)) - self.last * wide / COLS)))
        return round(i * COLS / wide) if sure[i] > 8 else None

    def find_fish(self, seen, edges, left, w, sure, least=6):
        """A dark line that sticks out above and below, in front of the glow around the bar."""
        wide, n = self.picture.width, round(0.013 * self.picture.width)
        score = np.zeros(wide, np.float32)
        for rows in self.rows(self.OUT, max(1, round(0.003 * wide))):
            line = np.convolve(np.median(rows, axis=0), np.ones(3) / 3, "same")
            pad = np.pad(line, n, "edge")
            score += np.clip(np.minimum(pad[:-2 * n], pad[2 * n:]) - line, 0, 40)
        spot = np.arange(wide)
        if self.fish_at is not None:
            score -= 160 * abs(spot / wide - self.fish_at)
        score[:n], score[-n:] = -99, -99
        i = int(np.argmax(score))
        if score[i] < 12:
            # it's still there somewhere, or there would be no reel
            return None if self.fish_at is None else self.fish_at * COLS
        self.fish_at = i / wide
        return i / wide * COLS

    def reset(self):
        super().reset()
        self.fish_at = None

    def read(self, picture, reeling=False, now=None):
        self.picture = picture
        if not reeling:
            self.fish_at = None
        if self.row is None:
            tall = self.data["tall"] * picture.width
            self.row = round((picture.height - tall) / 2)
            bar, fish = super().read(picture, reeling, now)
            if bar is None:
                self.row = None
                return bar, fish
            # now that the row is known
            fish = self.find_fish(None, None, 0, 0, True)
            return bar, None if fish is None else fish * picture.width / COLS
        return super().read(picture, reeling, now)


class Stellarwave(Skin):
    """The Stellarwave Melody. Star signs lie on top of the reel at the start, so once the bar's size
    is known a worse match is good enough, and the fish can't have gone far since the last look."""
    LONG = 4.0
    OUT = 0.0375  # the fish line sticks out this far from the middle

    def reset(self):
        super().reset()
        self.fish_at = None

    def edges(self, picture, top, tall):
        """Just above and below the bar, at a few heights: the signs make its exact row hard to see."""
        a = np.asarray(picture, np.float32)[..., :3]
        mid, wide = top + tall / 2, picture.width
        out = []
        for shift in np.arange(-0.008, 0.0081, 0.002):
            strips = []
            for side in (-1, 1):
                y = round(mid + (shift + side * self.OUT) * wide)
                rows = a[max(0, y - 1):y + 2]
                strips.append(rows.mean(axis=0) if len(rows) else np.zeros((wide, 3), np.float32))
            both = np.stack(strips, axis=1)[:wide // COLS * COLS] if wide % COLS == 0 else np.stack(
                [np.stack([np.interp((np.arange(COLS) + 0.5) * wide / COLS, np.arange(wide) + 0.5, q[:, c])
                           for c in range(3)], axis=1) for q in strips], axis=1)
            out.append(both.reshape(COLS, -1, 2, 3).mean(axis=1))
        return np.stack(out)

    def sure(self, hit, known):
        return super().sure(hit, known) or bool(known and hit[0] < 37 and hit[1] > 0.25 * self.gap)

    def find_fish(self, seen, edges, left, w, sure, least=6):
        # the signs aren't as tall as the line: only go by what sticks out above and below the bar
        best = None
        for level in edges:
            far = off(level, self.ends)
            pad = np.pad(far, 5, "edge")
            line = np.convolve(np.clip(np.minimum(pad[:-10], pad[10:]) - far, -20, 40), np.ones(LINE) / LINE, "same")
            if best is None or line.max() > best.max():
                best = line
        score = best
        middle = COLS // 2 if self.fish_at is None else self.fish_at
        score -= 0.5 * abs(np.arange(len(score)) - middle)
        score[:3] = score[-3:] = -99
        i = int(np.argmax(score))
        if score[i] > 5:
            self.fish_at = i
            return i + 0.5
        if self.fish_at is None:
            self.fish_at = COLS // 2  # a reel starts with the fish in the middle
        return self.fish_at + 0.5 if sure else None


SPECIAL = {"Oppressor": Faint, "Noiseform": Noiseform, "Stellarwave Melody": Stellarwave}


class Sunshot:
    """Apollo's Sunshot. The track is see-through, so its colors depend on what's behind it. The
    bar is solid brown and the fish line darkens what it covers, so this goes by those.
    Measured in the game."""
    EDGE = 66  # how red the bar is at its ends; it's lighter in the middle
    TALL = 0.052  # height of the bar, in track widths

    def __init__(self, data=None):
        self.reset()

    def reset(self):
        self.row = self.width = self.last = self.fish = None
        self.at = 0.0

    @staticmethod
    def brown(a, low, high):
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        return (abs(g - 0.62 * r) < 7) & (abs(b - 0.51 * r) < 8) & (r > low) & (r < high)

    @staticmethod
    def longest(line, gap):
        """The longest run of True, stepping over holes up to gap long (arrows, the fish line)."""
        on = np.flatnonzero(line)
        if not len(on):
            return None
        cuts = np.flatnonzero(np.diff(on) > gap + 1)
        first, last = on[np.r_[0, cuts + 1]], on[np.r_[cuts, len(on) - 1]]
        i = int(np.argmax(last - first))
        return int(first[i]), int(last[i])

    def read(self, picture, reeling=False, now=None):
        """(bar, fish) with bar = (left, right, row), or (None, None)."""
        now = time.time() if now is None else now
        a = np.asarray(picture, np.float32)[..., :3]
        high, wide = a.shape[:2]
        tall = max(6, round(self.TALL * wide))
        if high < tall:
            return None, None
        known = bool(reeling and self.width and now - self.at < 1.0)
        mask = self.brown(a, 52, 112)
        total = np.r_[0, np.cumsum(mask.sum(axis=1))]
        rows = total[tall:] - total[:-tall]
        top = int(np.argmax(rows))
        inside = mask[top + tall // 8:top + tall - tall // 8]
        run = self.longest(inside.mean(axis=0) > 0.6, round(0.05 * wide))
        if run and run[1] - run[0] > (1.1 * self.width if known else 0.5 * wide):
            # The track looks brown too, like at sunset. The bar is a bit taller than the track.
            thin = max(2, tall // 12)
            strips = [mask[y:y + thin].mean(axis=0) > 0.4 for y in (top + 2, top + tall - 2 - thin)]
            run = self.longest(strips[0] & strips[1], round(0.05 * wide)) or run
        if run and self.solid(a, mask, run, top, tall, wide):
            self.row, self.width, self.last, self.at = top, run[1] - run[0], run, now
        elif known:
            # The bar is nearly black while the fish is outside it. If that can't be seen either,
            # leave it where it was: the fish line shows that the reel is still there.
            top, run = self.row, self.last
            dark = self.dark(a[top + tall // 5:top + tall - tall // 5], wide)
            if dark:
                run = self.last = dark
                self.at = now
        else:
            return None, None
        fish = self.find_fish(a, run, top, tall, wide)
        if fish is None and (not known or self.at != now):
            return None, None  # every reel has a fish: this is scenery
        return (run[0], run[1], top + tall // 2), fish

    def dark(self, a, wide):
        """The bar while the fish is outside it: about as wide as before."""
        if not len(a):
            return None
        red, green = np.median(a[..., 0], axis=0), np.median(a[..., 1], axis=0)
        run = self.longest((red < 52) & (red - green > 5) & (green < 32), round(0.05 * wide))
        return run if run and abs(run[1] - run[0] - self.width) < 0.04 * wide else None

    def solid(self, a, mask, run, top, tall, wide):
        left, right = run
        if not 0.08 * wide < right - left < 0.75 * wide:
            return False
        # brown scenery goes on above and below, the bar doesn't
        for y in (top - tall // 5, top + tall + tall // 5):
            if 0 <= y < len(a) and mask[y, left:right].mean() > 0.5:
                return False
        n = max(3, (right - left) // 20)
        rows = slice(top + tall // 4, top + tall - tall // 4)
        return all(abs(np.median(a[rows, x:x + n, 0]) - self.EDGE) < 14 for x in (left + 2, right - n - 2))

    def find_fish(self, a, run, top, tall, wide):
        """The line covers whatever is behind it with a dark, slightly see-through brown, and
        sticks out above and below the bar."""
        red = a[..., 0]
        thick = max(3, round(0.0125 * wide))
        score, parts = np.zeros(wide), 0
        for low, up in ((-0.24, -0.08), (0.04, 0.13), (0.87, 0.96), (1.08, 1.2)):
            y0, y1 = max(0, round(top + low * tall)), min(len(a), round(top + up * tall))
            if y1 <= y0:
                continue
            line = np.median(red[y0:y1], axis=0)
            soft = np.convolve(np.pad(line, thick, "edge"), np.ones(thick - 2) / (thick - 2), "same")
            here, before, after = soft[thick:-thick], soft[:-2 * thick], soft[2 * thick:]
            want = 0.32 * (before + after) / 2 + 29  # what the line would look like there
            change = np.minimum(before, after) - here
            expect = (before + after) / 2 - want
            fits = np.clip(change / np.maximum(expect, 8), 0, 1) - np.minimum(abs(here - want) / 25, 1) * 0.5
            score += np.where(expect > 6, fits, 0)
            parts += 1
        score[:thick // 2] = score[-(thick // 2):] = -9
        for x in run:  # the bar's own outline
            score[max(0, x - 3):x + 4] -= 0.4
        i = int(np.argmax(score))
        return float(i) if parts and score[i] > 0.9 else None


class Duskwire:
    """The Duskwire. Its track is nearly black and so is the right half of the bar, so this goes by
    the white fish line and by how the bar fades from gray to black. How far the fade is stretched
    gives the bar's size. Measured from the wiki's picture and checked in the game."""
    LINE, TALL = 0.0103, 0.081  # the fish line, in track widths
    TRACK = 0.04  # height of the track; the fish line sticks out equally far above and below
    WIDTHS = np.arange(0.07, 0.42, 0.01)  # sizes the bar can have, in track widths

    def __init__(self, data):
        self.fade = np.asarray(data["fade"], np.float32)  # [place in the bar (0 to 1), brightness]
        self.shapes = {}
        self.reset()

    def reset(self):
        self.width = self.row = self.last = None
        self.sizes = []
        self.at = 0.0  # when the bar itself was last seen

    def shape(self, w):
        if w not in self.shapes:
            self.shapes[w] = np.interp((np.arange(w) + 0.5) / w, *self.fade.T).astype(np.float32)
        return self.shapes[w]

    def lines(self, a, wide):
        """Upright white lines with dark on both sides: [(x, row, height)]."""
        side = max(3, round(1.3 * self.LINE * wide))
        white, dark = a.min(axis=2) > 185, a.max(axis=2) < 135
        left, right = np.zeros_like(dark), np.zeros_like(dark)
        left[:, side:], right[:, :-side] = dark[:, :-side], dark[:, side:]
        both = white & left & right
        out = []
        for x in np.flatnonzero(both.sum(axis=0) > 0.45 * self.TRACK * wide):
            on = np.flatnonzero(both[:, x])
            # the note in the bar can hide a part of the line's sides
            for part in np.split(on, np.flatnonzero(np.diff(on) > 0.026 * wide) + 1):
                tall = part[-1] - part[0] + 1
                if (0.75 * self.TRACK * wide < tall < 1.2 * self.TALL * wide and len(part) > 0.5 * tall
                        and white[part[0]:part[-1] + 1, x].mean() > 0.9):
                    out.append((int(x), int(part[0] + part[-1]) // 2, int(tall)))
        return out

    def find_fish(self, a, wide, known):
        """(x, row) of the fish line, or None."""
        found = self.lines(a, wide)
        if known:  # the reel slides in and out, so it can also be on another row
            found = [f for f in found if abs(f[1] - self.row) < 0.03 * wide] or found
        if not found:
            return None
        best = max(found, key=lambda f: f[2])
        near = [f for f in found if abs(f[0] - best[0]) <= 1.5 * self.LINE * wide]
        if max(f[0] for f in near) - min(f[0] for f in near) > 2 * self.LINE * wide:
            return None  # too thick
        return float(np.mean([f[0] for f in near])), int(np.median([f[1] for f in near]))

    def find_bar(self, a, row, fish, wide):
        """(left, width) of the bar, or None."""
        half = max(2, round(0.35 * self.TRACK * wide))
        band = a[max(0, row - half):row + half + 1].max(axis=2)
        line = np.percentile(band, 25, axis=0).astype(np.float32)  # skips the note
        if np.median(line) > 90:
            return None  # the track is dark, even with snow behind it
        # The track is see-through: it looks like what's just above and below it, but darker
        out, thick = round(0.032 * wide), max(1, round(0.006 * wide))
        strips = [a[max(0, y):max(0, y) + thick].max(axis=2).mean(axis=0)
                  for y in (row - out - thick, row + out) if y < len(a)]
        behind = np.mean(strips, axis=0) + 1
        track = behind * min(1.0, float(np.median(line / behind)))
        use = np.ones(wide, np.float32)
        if fish is not None:
            reach = round(1.1 * self.LINE * wide)
            use[max(0, round(fish) - reach):round(fish) + reach + 1] = 0
        away = np.minimum(abs(line - track), CAP) * use
        total, count = np.r_[0, np.cumsum(away)], np.r_[0, np.cumsum(use)]
        widths = [self.width] if self.width else sorted({round(w * wide) for w in self.WIDTHS})
        best = None
        for w in widths:
            rows = np.lib.stride_tricks.sliding_window_view(line, w)
            used = np.lib.stride_tricks.sliding_window_view(use, w)
            before = total[w:] - total[:-w]
            for bright in (1.0, 0.7, 1.4):  # it may dim or light up
                miss = (np.minimum(abs(rows - bright * self.shape(w)), CAP) * used).sum(axis=1)
                gain = before - miss
                i = int(np.argmax(gain))
                if best is None or gain[i] > best[0]:
                    best = float(gain[i]), i, w, float(before[i]), float(miss[i] / max(1, count[i + w] - count[i]))
        gain, left, w, before, miss = best
        return (left, w) if gain > 0.55 * before and gain > 3 * w and miss < 9 else None

    def read(self, picture, reeling=False, now=None):
        """(bar, fish) with bar = (left, right, row), or (None, None)."""
        now = time.time() if now is None else now
        a = np.asarray(picture)[..., :3]
        wide = a.shape[1]
        known = bool(reeling and self.last)
        fish = self.find_fish(a, wide, known)
        if fish is None and not known:
            return None, None  # every reel has a fish: this is scenery
        x, row = fish or (None, self.row)
        bar = self.find_bar(a, row, x, wide)
        if known and not bar and abs(row - self.row) >= 0.03 * wide:
            x, row, fish = None, self.row, None  # that wasn't the fish
        if not known:
            # a reel starts with the fish and the bar in the middle
            if not bar or abs(x / wide - 0.5) > 0.12 or abs((bar[0] + bar[1] / 2) / wide - 0.5) > 0.15:
                return None, None
        if bar:
            self.last, self.at = bar, now
            if not self.width:  # the size stays the same during a reel
                self.sizes.append(bar[1])
                if len(self.sizes) >= 9:
                    self.width = int(np.median(self.sizes))
        elif fish is None or now - self.at > 2.5:
            return None, None
        # if only the fish can be seen, the reel is still there: leave the bar where it was
        self.row = row
        left, w = self.last
        return (left, left + w - 1, row), x
