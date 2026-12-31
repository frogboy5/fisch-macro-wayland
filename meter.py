"""Reads the power meter beside your character while a cast charges: a thin dark see-through column that
fills up with white, with a small green cap on top. While you hold, the fill goes up and down again and
again; letting go while it's at the very top is a perfect cast.

Finder finds the meter by the one thing that nothing else on the screen does: it's a narrow white column
that steadily gets taller or shorter. So it can be on any side, any size and in front of anything.
Meter then reads how full it is, Bounce follows it up and down, and Timing learns when to let go."""
import math

import numpy as np

SHAPE = 0.0425  # how wide the fill is, compared to how tall the meter is
CAP = 0.047  # the same for the green cap, with its edges
WHITE = 160  # the fill is brighter than this, and what's behind the empty part never is
PERFECT = 0.95  # how full it has to be, counted up to the top of the green cap


def runs(mask, least):
    """Every vertical run in mask of at least this many pixels: (column, top, bottom) arrays."""
    m = np.zeros((mask.shape[1], mask.shape[0] + 2), np.int8)
    m[:, 1:-1] = mask.T
    d = np.diff(m, axis=1)
    x, top = np.nonzero(d == 1)
    bottom = np.nonzero(d == -1)[1]
    ok = bottom - top >= least
    return x[ok], top[ok], bottom[ok]


def close(mask, most):
    """Fill gaps of up to this many pixels between white parts in the same column, like the dark
    outlines of a text in front of the meter."""
    x, top, bottom = runs(~mask, 1)
    ok = (bottom - top <= most) & (top > 0) & (bottom < mask.shape[0])
    edge = np.zeros((mask.shape[0] + 1, mask.shape[1]), np.int16)
    np.add.at(edge, (top[ok], x[ok]), 1)
    np.add.at(edge, (bottom[ok], x[ok]), -1)
    return mask | (np.cumsum(edge, axis=0)[:-1] > 0)


def green(part):
    """How green each row of this piece of a picture is (0 = not at all)."""
    a = part.astype(np.int16)
    return (a[..., 1] - np.maximum(a[..., 0], a[..., 2])).mean(axis=1)


def spot(arr, height, near=None):
    """Find the meter in one picture by its green cap: (left, right, top, bottom) in pixels of arr, or
    None. height = height of the whole window. near = where it should be about, in the same form."""
    s = 2 if arr.shape[1] > 0.3 * height and height > 900 else 1
    small = arr[::s, ::s].astype(np.int16)
    tint = small[..., 1] - np.maximum(small[..., 0], small[..., 2])
    cap = (tint > 26) & (small[..., 1] > 60)
    # its upper edge is a perfectly level line
    row, x0, x1 = runs((cap[1:] & ~cap[:-1]).T, max(2, round(0.002 * height / s)))
    ok = (x1 - x0) * s < 0.05 * height
    if near:
        w = near[1] - near[0]
        ok &= abs((x1 - x0) * s - w) < 0.25 * w + 2 * s
        ok &= abs((x0 + x1) * s - near[0] - near[1]) / 2 < 0.13 * (near[3] - near[2])
        ok &= abs((row + 1) * s - near[2]) < 0.1 * (near[3] - near[2])
    found = sorted(zip((x1 - x0)[ok], row[ok], x0[ok], x1[ok]), reverse=True)[:40]
    for _, y, a, b in found:
        got = check(arr, int(a) * s, int(b) * s, int(y + 1) * s, s)
        if got:
            return got
    return None


def check(arr, a, b, y, s):
    """Is there a whole meter under this green line? Its exact place, or None."""
    w = b - a
    y0, y1, x0, x1 = max(0, y - 3), min(len(arr), y + round(1.4 * w) + 2), max(0, a - 5), min(arr.shape[1], b + 5)
    part = arr[y0:y1, x0:x1].astype(np.int16)
    tint = part[..., 1] - np.maximum(part[..., 0], part[..., 2])
    first = y - y0
    peak = float(np.median(tint[first + s:first + s + max(1, w // 4), a - x0 + w // 4:b - x0 - w // 4 or None]))
    if peak < 26:
        return None
    wide = np.nonzero(np.median(tint[first + s:first + s + max(2, w // 4)], axis=0) > 0.5 * peak)[0]
    if not len(wide) or np.ptp(wide) + 1 != len(wide) or wide[0] == 0 or wide[-1] == part.shape[1] - 1:
        return None
    left, right = x0 + int(wide[0]), x0 + int(wide[-1]) + 1
    w = right - left
    inner = slice(left + w // 4, max(left + w // 4 + 1, right - w // 4))
    down = np.median(tint[:, inner.start - x0:inner.stop - x0], axis=1) > 0.5 * peak
    top = y0 + int(np.argmax(down))
    thick = int(np.argmin(down[top - y0:])) if not down[top - y0:].all() else len(down)
    if not 0.2 * w <= thick <= 1.1 * w:  # green at the top, and fading into the glass
        return None
    # the dark line around it, all the way down
    tall = w / CAP
    rows = np.linspace(top + 0.06 * tall, top + 0.93 * tall, 48).astype(int)
    if rows[-1] >= len(arr) or left < 4 or right > arr.shape[1] - 4:
        return None
    light = arr[rows].max(axis=2).astype(np.int16)
    away = max(3, w // 4)
    middle = np.median(light[:, inner], axis=1)
    good = []
    for line, out in ((light[:, left - 2:left + 2], light[:, max(0, left - away - 2)]),
                      (light[:, right - 2:right + 2], light[:, min(arr.shape[1] - 1, right + away + 1)])):
        good.append((line.min(axis=1) < 0.8 * np.minimum(middle, out) + 2) | (middle < 0.7 * out + 2))
    if min(g.mean() for g in good) < 0.55:
        return None
    # the lower edge: the same dark line
    v = np.median(arr[:, inner].min(axis=2), axis=1) if len(arr) < 1.3 * tall else \
        np.median(arr[:min(len(arr), round(top + 1.12 * tall)), inner].min(axis=2), axis=1)
    best, bottom = 5.0, round(top + tall)
    off = 0.02 * tall + 0.6 * tall / w  # as exactly as the width of the cap is known
    for q in range(round(top + tall - off), min(len(v) - 5, round(top + tall + off))):
        dark = min(float(np.median(v[q - 5:q - 1])), float(np.median(v[q + 2:q + 6]))) - float(v[q])
        if dark > best and v[q] <= v[q - 1] and v[q] <= v[q + 1]:
            best, bottom = dark, q
    return left, right, top, bottom


def shading(count):
    """How light each of the columns of the fill is, from left to right (1 = as light as it gets)."""
    x = (np.arange(count) + 0.4) / count
    return np.minimum(0.679 + 0.508 * x, 0.959 + 0.041 * x)


def climb(part, first, last, gap, text=0):
    """Follow the fill up from row last to at most row first, and give the row where it ends (last if
    there's no fill). part = how light every pixel inside the meter is, gap = how many rows can be missing.

    It gets darker or lighter only bit by bit (sometimes the game lays a dark band over the screen) and
    ends with a sharp edge. text = how many rows a text in front of it can cover: the fill is always
    shaded in the same way from left to right, so what's behind the text can be told from the text and
    from the glass. Gives None if a text covers the spot where the fill ends."""
    rows = part[max(0, first):last][::-1].astype(np.float32)
    if len(rows) < 3:
        return float(last)
    light, same, like = np.median(rows, axis=1), np.ones(len(rows)), rows
    if text:
        count = rows.shape[1]
        flat = rows / shading(count)  # the same in every column, where there's fill
        middle = np.sort(flat, axis=1)[:, [int(count * q) for q in (0.3, 0.5, 0.7)]]
        close = (abs(flat[:, None] - middle[..., None]) < 0.06 * middle[..., None] + 2).mean(axis=2)
        pick = close.argmax(axis=1)[:, None]
        levels, close = (np.take_along_axis(v, pick, axis=1)[:, 0] for v in (middle, close))
        low = levels[:max(4, len(rows) // 16)]
        low = low > 0.8 * np.median(low[:5])
        if (close[:len(low)][low] > 0.79).mean() > 0.6:
            light, same, like = levels, close, flat
        else:
            text = 0  # it looks different here
    light, same = light.tolist(), same.tolist()
    now = sorted(light[:5])[len(light[:5]) // 2]
    if now < 105:
        return float(last)
    end = i = 0
    while i < len(rows):
        if light[i] >= 0.8 * now and same[i] > 0.45 and (not text or light[i] < 250):
            now += 0.25 * (min(light[i], 1.05 * now) - now)
            end = i + 1
        elif i - end >= gap:
            i = next((k for k in range(i, min(len(rows) - 3, end + text)) if all(
                same[j] > 0.79 and 0.55 * now < light[j] < 250 for j in range(k, k + 4))), None)
            if i is None:
                break
            now, end = light[i], i + 1  # it goes on behind the text
        i += 1
    if text and 2 < end < 0.92 * len(rows) - 4 and (like[end + 1:end + 4] < 0.75 * now).mean() < 0.85:
        return None
    share = 0.0
    if end + 3 < len(rows):  # the row that's only partly filled
        glass = sorted(light[end + 1:end + 6])[len(light[end + 1:end + 6]) // 2]
        if now - glass > 25:
            share = min(1.0, max(0.0, (light[end] - glass) / (now - glass)))
    return last - end - share


class Finder:
    """Finds the meter in a few pictures of a big part of the window."""
    LOOKS = 5  # how many pictures in a row it has to move in

    def __init__(self):
        self.last = None

    def look(self, arr, when, height):
        """(left, right, top, bottom) of the meter in pixels of arr, or None if it's not clear yet.
        height = height of the whole game window."""
        step = max(1, round(height / 650))
        white = arr[::step, ::step].min(axis=2) > WHITE
        h = height / step
        x, top, bottom = runs(close(white, max(1, round(0.006 * h))), max(3, round(0.012 * h)))
        tops = np.full((len(x), 9), np.nan)
        tops[:, 0] = top
        times = [when]
        if self.last and self.last[0] == white.shape and when - self.last[4][0] < 0.25:
            # the same column with the same bottom in the picture before
            _, key, order, old, times = self.last
            times = [when, *times[:8]]
            mine = x * 10000 + bottom
            if len(key):
                at = np.searchsorted(key, mine).clip(1, len(key) - 1) if len(key) > 1 else np.zeros(len(mine), int)
                near = np.where(abs(key[at - 1] - mine) < abs(key[at] - mine), at - 1, at) if len(key) > 1 else at
                same = abs(key[near] - mine) <= 2
                tops[same, 1:] = old[order[near[same]], :-1]
        key = x * 10000 + bottom
        order = np.argsort(key)
        self.last = white.shape, key[order], order, tops, times
        n = self.LOOKS
        if len(times) < n or not len(x):
            return None
        moves = -np.diff(tops[:, :n], axis=1)  # newest first; above 0 = it got shorter
        with np.errstate(invalid="ignore"):
            steady = (moves >= 0.6).all(axis=1) | (moves <= -0.6).all(axis=1)
            far = abs(tops[:, 0] - tops[:, n - 1])
            steady &= (far > 0.02 * h) & (far < 0.8 * h)
        good = np.nonzero(steady)[0]
        if not len(good):
            return None
        # it goes at the same speed all the time
        t = np.array(times[:n]) - when
        line = np.polyfit(t, tops[good, :n].T, 1)
        off = abs(tops[good, :n] - np.outer(line[0], t) - line[1][:, None]).max(axis=1)
        good = good[off < np.maximum(1.6, 0.12 * far[good])]
        if not len(good):
            return None
        # columns next to each other that move together
        good = good[np.argsort(x[good], kind="stable")]
        split = np.nonzero((np.diff(x[good]) > 1) | (abs(np.diff(top[good])) > 2))[0] + 1
        parts = []
        for part in np.split(good, split):
            wide, tall = len(np.unique(x[part])), float(np.median(bottom[part] - top[part]))
            if 0.002 * h <= wide <= 0.05 * h and tall > 0.7 * wide:
                parts.append((tall, part))
        for _, part in sorted(parts, key=lambda q: -q[0])[:6]:
            looks = np.isfinite(tops[part]).sum(axis=1).max()
            found = self.exact(arr, int(x[part].min()) * step, (int(x[part].max()) + 1) * step,
                               int(np.median(top[part])) * step, int(np.median(bottom[part])) * step, step, height)
            if found and (found[4] or looks >= 9):
                return found
        return None

    @staticmethod
    def exact(arr, left, right, level, bottom, step, height):
        """The same in full detail: (left, right, top, bottom, True if the green cap is there)."""
        low = arr.min(axis=2)
        # how wide it is: the usual width of the fill, since a text in front of it changes a few rows
        first = min(level + 2 * step, len(low) - 2)
        mid, side = (left + right) // 2, round(0.03 * height) + 3 * step
        x0, x1 = max(0, mid - side), min(arr.shape[1], mid + side + 1)
        white = low[first:max(first + 1, min(bottom, level + round(0.3 * height))), x0:x1] > WHITE
        white = white[white[:, mid - x0]]
        if len(white) < 2:
            return None
        n = np.arange(white.shape[1])
        before = np.where(~white & (n < mid - x0), n, -1).max(axis=1)
        after = np.where(~white & (n > mid - x0), n, white.shape[1]).min(axis=1)
        a, b = int(np.median(before)) + 1, int(np.median(after)) - 1
        if a == 0 or b == white.shape[1] - 1:
            return None  # white on both sides too
        slack = 1 + round(height / 1400)
        if ((abs(before + 1 - a) <= slack) & (abs(after - 1 - b) <= slack)).mean() < 0.5:
            return None  # the sides of the meter are perfectly straight
        left, right = x0 + a, x0 + b + 1
        width = right - left
        inner = slice(left + width // 4, max(left + width // 4 + 1, right - width // 4))
        full = np.median(low[:, inner], axis=1) > WHITE
        most = round(1.4 * width / SHAPE)
        ends = [q for q in range(first, min(len(full), level + most)) if full[q - 1] and not full[q]]
        ends = ends or [min(bottom, level + most)]
        # the green cap is straight above, and with the right end that gives the right shape
        e = green(arr[max(0, level - most):level, inner]) if level > 0 else np.zeros(0)
        rows = np.nonzero(e > max(10, 0.4 * e.max(initial=0)))[0]
        best = None
        for p in np.split(rows, np.nonzero(np.diff(rows) > 1)[0] + 1) if len(rows) else []:
            top, thick = max(0, level - most) + int(p[0]), len(p)
            for q in ends:
                off = abs(math.log(width / (q - top) / SHAPE))
                if off < 0.3 and 0.012 <= thick / (q - top) <= 0.08 and (best is None or off < best[0]):
                    best = off, top, q
        if best:
            _, top, q = best
            empty = slice(top + round(0.06 * (q - top)), level - step)
            if empty.stop - empty.start > max(12, 0.08 * (q - top)):
                # the empty part is a dark glass: darker than what's beside it, unless a text is there
                light = arr.max(axis=2)
                aside = [np.median(light[empty, max(0, c - width // 3):max(1, c + width // 3 + 1)], axis=1)
                         for c in (left - round(1.3 * width), right + round(1.3 * width)) if 0 <= c < arr.shape[1]]
                if aside and (np.median(light[empty, inner], axis=1) < 0.8 * np.max(aside, axis=0) + 8).mean() < 0.25:
                    return None
            return left, right, top, q, True
        q = min(ends, key=lambda q: abs(q - bottom))
        if q - level > 1.05 * width / SHAPE:
            return None
        return left, right, max(0, min(level, round(q - width / SHAPE))), q, False


class Meter:
    """The meter once it's found. All places are in pixels of the game window. The game slowly zooms in
    while you hold, so the meter grows and moves away from the middle of the window: it's followed."""

    def __init__(self, left, right, top, bottom, capped=True, middle=None):
        self.left, self.right, self.top, self.bottom = float(left), float(right), float(top), float(bottom)
        self.capped = capped  # the green cap was seen, so the top is exact
        self.middle = middle  # (x, y) of the middle of the window
        self.first = None  # where it was when it was read for the first time
        self.settled = False  # the lower edge was seen
        self.tracked = self.cap = False  # its sides and its green cap were seen in the last picture
        self.level = 0.0
        self.missed = 0

    @property
    def tall(self):
        return self.bottom - self.top

    @property
    def place(self):
        return [round(v, 1) for v in (self.left, self.right, self.top, self.bottom)]

    def region(self, wide, high, popped=False):
        """The part of the window to look at: (x, y, w, h). popped = after letting go, when it gets
        bigger and moves back towards the middle."""
        side, up = 1.6 * (self.right - self.left) + 4, (0.35 if popped else 0.09) * self.tall + 4
        x0, x1 = max(0, math.floor(self.left - side)), min(wide, math.ceil(self.right + side))
        if popped:
            back = 0.35 * ((self.left + self.right) / 2 - wide / 2)
            x0, x1 = max(0, math.floor(x0 - max(0, back))), min(wide, math.ceil(x1 - min(0, back)))
        y0, y1 = max(0, math.floor(self.top - up)), min(high, math.ceil(self.bottom + up))
        return x0, y0, x1 - x0, y1 - y0

    def read(self, arr, spot, lit=False):
        """How full it is (0 to 1), or None if it isn't there. spot = region() of arr. lit = after
        letting go, when the fill can flash in any color."""
        x0, y0 = spot[0], spot[1]
        cap = self.follow(arr, spot, lit)
        width, tall = self.right - self.left, self.tall
        c = (self.left + self.right) / 2 - x0
        inner = arr[:, max(0, round(c - 0.3 * width)):max(1, round(c + 0.3 * width) + 1)]
        if not inner.size:
            return None
        shade = inner.max(axis=2) if lit else inner.min(axis=2)
        v = np.median(shade, axis=1)
        # the fill ends at the bottom of the meter with a sharp edge
        near, bottom = max(2, round((0.025 if self.settled else 0.06) * tall)), self.bottom - y0
        end = min(len(v) - 1, max(1, round(bottom)))
        light = float(v[max(0, end - 2 * near):end].max(initial=0))
        least = 3 if self.settled else max(5, round(0.012 * tall))  # solid white, not a text below it
        ends = [q for q in range(max(least, end - near), min(len(v) - 1, end + near) + 1)
                if v[q - 1] >= 0.7 * light and v[q] < 0.7 * light
                and (shade[q - least:q] >= 0.65 * light).mean() > 0.95]
        if light >= 105 and ends:
            q = min(ends, key=lambda q: abs(q - bottom))
            self.bottom += (0.3 if self.settled and not lit else 1.0) * (q + y0 - self.bottom)
            self.settled = True
            bottom, end = self.bottom - y0, q
        self.cap = cap
        if not self.settled:
            return None  # the fill hasn't started yet
        self.missed = 0 if cap else self.missed + 1
        top = self.top - y0
        if not lit:  # everything between the dark lines at its sides
            shade = arr[:, max(0, round(self.left - x0) + 1):max(1, round(self.right - x0) - 1)].min(axis=2)
            if shade.shape[1] < 4:
                return None
        edge = climb(shade, max(0, round(top - 0.02 * tall)), end, max(2, round(0.012 * tall)),
                     0 if lit else round(0.02 * tall + 45))
        if edge is None:
            return None
        level = min(1.0, max(0.0, (end - edge) / max(1.0, bottom - top)))
        if not cap and level < 0.03:
            return None
        self.level, self.missed = level, 0
        self.first = self.first or self.place
        return level

    def follow(self, arr, spot, lit=False):
        """Find the sides again by the green cap or the fill, and move the top and bottom along with
        them. True if the cap is there."""
        width, tall = self.right - self.left, self.tall
        c, top = (self.left + self.right) / 2 - spot[0], self.top - spot[1]
        a, b = max(0, round(top - 0.03 * tall)), max(1, round(top + 0.05 * tall))
        part = arr[a:b].astype(np.int16)
        tint = part[..., 1] - np.maximum(part[..., 0], part[..., 2])
        x0, x1 = max(0, round(c - 0.3 * width)), max(1, round(c + 0.3 * width) + 1)
        down = np.median(tint[:, x0:x1], axis=1) if x1 > x0 and len(tint) else np.zeros(1)
        peak = float(down.max(initial=0))
        sides, cap = None, False
        if peak > 20 and not lit:
            rows = np.nonzero(down > 0.6 * peak)[0]
            rows = rows[rows < rows[0] + 0.05 * tall]
            if rows[0] > 0 and len(rows) >= 0.006 * tall:  # something above it isn't green
                cap = True
                self.top += (0.3 if self.capped else 1.0) * (a + int(rows[0]) + spot[1] - self.top)
                self.capped = True
                sides = self.sides(np.median(tint[rows], axis=0) > 0.5 * peak, c, width)
        if not sides:
            q0, q1 = max(0, round(top + 0.05 * tall)), max(1, round(self.bottom - spot[1]) - 1)
            light = (arr[q0:q1].max(axis=2) if lit else arr[q0:q1].min(axis=2))
            back = 0.4 * width * (-1 if self.middle and c + spot[0] > self.middle[0] else 1)
            for step in range(-1, 7) if lit else (0,):  # after letting go it quickly moves back
                at = round(c + step * back)
                if sides or not 2 <= at < arr.shape[1] - 2:
                    continue
                rows = light[light[:, at] > WHITE]
                if len(rows) >= max(4, 0.02 * tall):
                    sides = self.sides((rows > 0.75 * np.median(rows[:, at - 2:at + 3])).mean(axis=0) > 0.5, at,
                                       width - 2, 3 if lit else 2)
                    sides = sides and (sides[0] - 1, sides[1] + 1)  # with the dark lines
        self.tracked = bool(sides)
        if sides:
            old = self.left + self.right
            part = 1.0 if lit else 0.5
            self.left += part * (sides[0] + spot[0] - self.left)
            self.right += part * (sides[1] + spot[0] - self.right)
            if self.middle and abs(old / 2 - self.middle[0]) > 0.4 * tall:
                grow = (self.left + self.right - 2 * self.middle[0]) / (old - 2 * self.middle[0])
                self.top, self.bottom = (self.middle[1] + (v - self.middle[1]) * grow for v in (self.top, self.bottom))
        return cap

    @staticmethod
    def sides(on, c, width, off_by=2):
        """The first and last column (+1) of the part around c that's on, if it's about this wide."""
        at = min(len(on) - 1, max(0, round(c - 0.5)))
        if not on[at]:
            return None
        ends = np.nonzero(~on)[0]
        before, after = ends[ends < at], ends[ends > at]
        if not len(before) or not len(after):
            return None
        left, right = int(before[-1]) + 1, int(after[0])
        return (left, right) if abs(right - left - width) <= max(off_by, 0.2 * width) else None

    def flashes(self, arr, spot):
        """True if it's bright green all over, which means the cast was perfect."""
        c, width = (self.left + self.right) / 2 - spot[0], self.right - self.left
        part = arr[max(0, round(self.top - spot[1])):max(1, round(self.bottom - spot[1])),
                   max(0, round(c - 0.3 * width)):max(1, round(c + 0.3 * width) + 1)].astype(np.int16)
        if not part.size:
            return False
        r, g, b = (np.median(part[..., k], axis=1) for k in range(3))
        return float(((g > 150) & (g - np.maximum(r, b) > 22)).mean()) > 0.45


class Bounce:
    """Follows the fill during one cast. It goes up and down in straight lines, by the same step in every
    frame of the game. The step is different for every cast (1.1 to 2.5 meters per second at 88 frames per
    second), and when the game gets slower the fill does too."""
    RECENT = 0.25  # so what counts most is how fast it was in this many seconds

    def __init__(self):
        self.seen = []  # (when, level)
        self.turns = []  # every way up and down so far: (when it was half full, 1 up or -1 down, speed)
        self.speed = 0.0
        self.wrong = 1.0  # how far off the time of the next top can be, in seconds
        self.span = 0.0  # how much of the way up was seen

    def add(self, when, level):
        self.seen.append((when, level))

    def part(self):
        """The readings since it last turned around, and which way it goes."""
        t, y = np.array(self.seen[-150:]).T
        if len(t) < 4:
            return None
        way = 1 if np.median(np.diff(y[-4:])) > 0 else -1
        k = best = len(t) - 1  # go back to where it turned
        while k > 0 and (y[k - 1] - y[best]) * way < 0.06 and t[-1] - t[k - 1] < 2.5:
            k -= 1
            if (y[k] - y[best]) * way < 0:
                best = k
        t, y = t[best:], y[best:]
        ok = (y > 0.03) & (y < 0.94)
        return t[ok], y[ok], way

    def follow(self):
        """True if it's going up, and it's clear how fast."""
        got = self.part() if len(self.seen) > 3 else None
        if got is None or len(got[0]) < 4:
            return False
        t, y, way = got
        # the middle slope of all pairs: a text over the meter spoils a few readings only
        i, j = np.triu_indices(len(t), 1)
        ok = t[j] - t[i] > 0.3 * (t[-1] - t[0])
        if not ok.any():
            return False
        speed = float(np.median((y[j] - y[i])[ok] / (t[j] - t[i])[ok]))
        if speed * way < 0.3:
            return False
        off = y - speed * (t - t[0])
        off = abs(off - np.median(off))
        good = off < max(0.02, 2.5 * float(np.median(off)))
        seen = float(np.ptp(y[good])) if good.any() else 0.0
        if good.sum() < 4 or good.mean() < 0.6 or seen < 0.12:
            return False
        speed, start = np.polyfit(t[good] - t[0], y[good], 1, w=np.exp((t[good] - t[-1]) / 2 / self.RECENT))
        off = float(np.std(y[good] - start - speed * (t[good] - t[0])))
        turn = float(t[0] + (0.5 - start) / speed), way, abs(float(speed))
        if self.turns and self.turns[-1][1] == way:
            self.turns[-1] = turn
        else:
            self.turns.append(turn)
        if way < 0:
            return False
        self.speed, self.span = turn[2], seen
        self.wrong = max(0.008, 1.5 * off / self.speed / math.sqrt(good.sum()) * (1 + 0.8 / seen))
        return True

    @property
    def half(self):
        """When it was half full on the last way up."""
        return next((t for t, way, _ in reversed(self.turns) if way > 0), None)

    def rests(self):
        """How long it rested at the top each time, measured from when it was half full before and after."""
        return [b[0] - a[0] - 2 / (a[2] + b[2]) for a, b in zip(self.turns, self.turns[1:]) if a[1] > 0]

    def level(self, when, rest):
        """How full it is at these times if it rests at the top for this long."""
        top = self.half + 0.5 / self.speed + rest / 2
        return np.clip(1 - np.maximum(0, abs(when - top) - rest / 2) * self.speed, 0, 1)


class Timing:
    """Learns two things it can't see directly: how long letting go takes to arrive in the game, and how
    long the fill rests at the top. It keeps every combination in mind with how likely it is, and lets go
    when the chance of a perfect cast is best."""
    DELAYS = np.arange(-0.02, 0.171, 0.003)[:, None]
    RESTS = np.arange(0.0, 0.121, 0.01)[None]

    def __init__(self, delay=(0.045, 0.02), rest=(0.01, 0.012)):
        self.chance = (np.exp(-0.5 * ((self.DELAYS - delay[0]) / delay[1]) ** 2) + 0.002) * \
                      (np.exp(-0.5 * ((self.RESTS - rest[0]) / rest[1]) ** 2) + 0.01)
        self.chance /= self.chance.sum()

    def known(self):
        """((delay, how unsure), (rest, how unsure))."""
        out = []
        for grid in (self.DELAYS, self.RESTS):
            mean = float((grid * self.chance).sum())
            out.append((round(mean, 4), round(math.sqrt(float(((grid - mean) ** 2 * self.chance).sum())), 4)))
        return tuple(out)

    def now(self, rests):
        """The chances, with what this cast showed about the rest at the top."""
        if not rests:
            return self.chance
        chance = self.chance * (np.exp(-0.5 * ((self.RESTS - np.median(rests)) / 0.012) ** 2) + 0.02)
        return chance / chance.sum()

    def best(self, bounce):
        """(when to let go, how likely that's perfect)."""
        speed, chance = bounce.speed, self.now(bounce.rests())
        soft = 0.004 + 0.6 * bounce.wrong
        room = (1 - PERFECT) / speed
        when = np.arange(-0.2, 0.121, 0.003)
        arrives = when[:, None, None] + self.DELAYS  # after the fill got to the top
        early, late = (arrives + room) / soft, (self.RESTS + room - arrives) / soft
        good = 1 / ((1 + np.exp(-np.clip(early, -30, 30))) * (1 + np.exp(-np.clip(late, -30, 30))))
        total = (good * chance).sum(axis=(1, 2))
        # the middle of the best moments
        ok = total > total.max() - 0.01
        k = int(round(float(np.mean(np.nonzero(ok)[0])))) if total.max() > 0.5 else int(total.argmax())
        return bounce.half + 0.5 / speed + float(when[k]), float(total[k])

    def learn(self, bounce, let_go, levels=(), perfect=None, stood=False):
        """levels = [(seconds since letting go, how full it was or None)], perfect = whether it flashed
        green (None = that wasn't seen), stood = it was seen standing still at the end."""
        if bounce.half is None:
            return
        fits = np.ones_like(self.chance)
        real = [(t, v) for t, v in levels if v is not None]
        for t, v in real:  # it keeps moving until letting go arrives, then it stands still
            at = bounce.level(let_go + np.minimum(t, self.DELAYS), self.RESTS)
            fits *= (np.exp(-0.5 * ((at - v) / (0.02 + 0.008 * bounce.speed)) ** 2) + 0.05) ** min(1.0, 8 / len(real))
        gone = [t for t, v in levels if v is None and t < 0.2 and (not real or t > real[-1][0])]
        if real and len(gone) >= 3 and not stood:  # it's gone right away
            fits *= ((self.DELAYS > real[-1][0] - 0.012) & (self.DELAYS < gone[0] + 0.012)) + 0.05
        if perfect is not None:
            good = 1 / (1 + np.exp(-(bounce.level(let_go + self.DELAYS, self.RESTS) - PERFECT) / 0.012))
            fits *= (good if perfect else 1 - good) + 0.03
        chance = self.now(bounce.rests()) * fits
        self.chance = 0.98 * chance / chance.sum() + 0.02 / chance.size
