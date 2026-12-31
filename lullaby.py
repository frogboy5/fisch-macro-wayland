"""Lullaby: a pendulum swings over an arc above the reel. Clicking while it's over a colored part is
a hit, clicking anywhere else is a miss (-5% progress). Letting go is always free. So the bar is
steered by pressing only on the colored parts, then holding on and choosing when to let go, with
enough room left on both sides in case the fish darts off.

The colored parts light up exactly while a click counts, and the pattern repeats every swing. This
reads the lights, learns the rhythm, and presses only if the light is on now and will still be on
when the click arrives."""
import math

import numpy as np

from steering import Planner

ANGLES = np.radians(np.arange(3, 178.0))
RING = (0.179, 0.193, 0.204)  # the black arc: distance from its middle, in track widths
REACH = 0.27  # how far above the reel the picture has to go, in track widths
BLACK = 45


def spans(mask):
    e = np.nonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))[0]
    return list(zip(e[::2].tolist(), e[1::2].tolist()))


class Metronome:
    """Which colored parts are lit, and when they will be."""
    FORGET = 9.0  # seconds of history

    def __init__(self):
        self.reset()

    def reset(self):
        self.history = []  # (when, brightness along the arc)
        self.lights = []  # (when, lit)
        self.dark = np.zeros(len(ANGLES), int)  # how often each spot was seen black
        self.period = None
        self.checked = 0.0
        self.parts = []

    def look(self, ring, when):
        """ring = colors along the arc. True if a part is lit, None if not known yet."""
        level = ring.mean(axis=1)
        self.dark += ring.max(axis=1) < BLACK
        self.history.append((when, level))
        while when - self.history[0][0] > self.FORGET:
            self.history.pop(0)
        if when - self.history[0][0] < 0.5 or len(self.history) < 10:
            return None
        if when - self.checked > 0.25 or not self.parts:
            self.checked = when
            self.learn()
        lit = self.lit(level)
        self.lights.append((when, lit))
        return lit

    def learn(self):
        """Find the colored parts and how bright each one is when it's off, then the rhythm."""
        colored = self.dark < max(2, 0.08 * len(self.history))
        levels = np.array([v for _, v in self.history])
        self.parts = []
        for a, b in spans(colored):
            if b - a < 8:
                continue
            seen = np.median(levels[:, a:b], axis=1)
            low, high = np.percentile(seen, [15, 97])
            if high - low > 14:  # it has been seen both on and off
                self.parts.append((a, b, low + 0.4 * min(high - low, 45)))
        times = np.array([t for t, _ in self.history])
        lit = np.array([self.lit(v) for _, v in self.history], bool)
        for a, b in spans(~lit):  # the pendulum itself can hide the light for a moment
            if a > 0 and b < len(lit) and times[b] - times[a - 1] < 0.12 and b - a <= 3:
                lit[a:b] = True
        self.lights = list(zip(times.tolist(), lit.tolist()))
        self.find_period(times, lit)

    def lit(self, level):
        return any(np.median(level[a:b]) > on for a, b, on in self.parts)

    def find_period(self, times, lit):
        """The rhythm: how far back the lights looked the same as now."""
        self.period = None
        if len(self.parts) == 0 or lit.mean() in (0, 1):
            return
        t = np.arange(times[0], times[-1], 0.01)
        x = np.convolve(np.interp(t, times, lit.astype(float)), np.ones(5) / 5, "same")
        n = len(x)
        longest = min(420, int(n / 1.9))  # 0.45 to 4.2 seconds
        if longest <= 46:
            return
        # how much the lights differ from themselves this long ago, compared to pure chance
        def same(lag):
            a, b = x[lag:], x[:-lag]
            chance = a.mean() * (1 - b.mean()) + b.mean() * (1 - a.mean())
            return 1 - float(abs(a - b).mean()) / max(chance, 0.05)
        scores = np.array([same(lag) for lag in range(45, longest)])
        top = scores.max()
        if top < 0.55:
            return
        # the shortest one that fits about as well as the best
        k = int(np.nonzero(scores > top - 0.12)[0][0])
        while k + 1 < len(scores) and scores[k + 1] >= scores[k]:
            k += 1
        period = float(k + 45)
        # sharper: the same rhythm several swings back
        for back in range(2, 9):
            around = np.arange(round(period * back - 3), round(period * back + 3) + 1)
            if around[-1] > n - 70:
                break
            many = np.array([same(q) for q in around])
            if many.max() < 0.5:
                break
            period = float(around[many >= many.max() - 0.01].mean()) / back
        self.period = period * 0.01

    def when_lit(self, times):
        """For each time ahead: will a part be lit? All False if the rhythm isn't known."""
        times = np.asarray(times, float)
        if not self.period or len(self.lights) < 5:
            return np.zeros(len(times), bool)
        t = np.array([q for q, _ in self.lights])
        lit = np.array([v for _, v in self.lights], float)
        votes, count = np.zeros(len(times)), np.zeros(len(times))
        first = np.ceil((times - t[-1]) / self.period).clip(1)
        for back in range(3):
            at = times - (first + back) * self.period
            ok = at >= t[0]
            votes += np.where(ok, np.interp(at, t, lit), 0)
            count += ok
        return (count > 0) & (votes > 0.6 * np.maximum(count, 1))


class Reader:
    """Finds the arc, the bar and the fish in a picture that is as wide as the track."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.place = None  # (x, y, track width) of the arc's middle
        self.lost = 0
        self.started = self.found = 0.0

    @staticmethod
    def ring_at(a, x, y, width, radii):
        out = []
        for r in radii:
            px = np.rint(x - np.cos(ANGLES) * r * width).astype(int).clip(0, a.shape[1] - 1)
            py = np.rint(y - np.sin(ANGLES) * r * width).astype(int).clip(0, a.shape[0] - 1)
            out.append(a[py, px])
        return out

    EDGES = (0.168, 0.181, 0.211, 0.224)  # just inside and outside both edges of the arc

    def score(self, a, x, y, width, exact=False):
        """How much this looks like the arc: black, with something brighter on both sides."""
        q = self.ring_at(a, x, y, width, self.EDGES if exact else (0.150, 0.183, 0.206, 0.236))
        inside, m1, m2, outside = (v.max(axis=1) for v in q)
        return float(((m1 < BLACK) & (m2 < BLACK) & (inside > BLACK + 15) & (outside > BLACK + 15)).mean())

    def find(self, a, now):
        w, h = a.shape[1], a.shape[0]
        settling = now - self.started < 1.5 and now - self.found > 0.3
        if self.place and not settling:
            # the reel slides into place at the start, so keep following it
            x, y, width = self.place
            px = max(1, round(width / 500))
            near = [(round(self.score(a, x + i * px, y + j * px, width, True), 2), -abs(i) - abs(j), i * px, j * px)
                    for i, j in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (0, 3), (0, -3), (0, -8), (0, 8))]
            _, _, i, j = max(near)
            if self.score(a, x + i, y + j, width) > 0.12:
                self.place, self.lost = (x + i, y + j, width), 0
                return True
            self.lost += 1
            if self.lost < 4:
                return True  # something passed in front of it
        best = (0.0, None)
        step = max(1, round(w / 170))
        for scale in (0.985, 1.0, 1.015):
            for y in range(round(0.19 * w), h, step):
                for x in (w / 2 - step, w / 2, w / 2 + step):
                    s = self.score(a, x, y, w * scale)
                    if s > best[0]:
                        best = (s, (x, y, w * scale))
        if best[0] < 0.2:
            self.place = None
            return False
        _, x, y, width = max((round(self.score(a, x, y, width, True), 2), x, y, width)
                             for x0, y0, _ in [best[1]] for width in (0.985 * w, w, 1.01 * w)
                             for x in range(round(x0) - 2, round(x0) + 3, max(1, step // 3))
                             for y in range(round(y0) - 4, round(y0) + 5, max(1, step // 3)))
        if not self.place:
            self.started = now
        self.place, self.lost, self.found = (x, y, width), 0, now
        return True

    def read(self, arr, now):
        """(bar left, bar right, fish) in pixels and the colors along the arc, or None."""
        a = arr.astype(np.int16)
        if not self.find(a, now):
            return None
        x, y, w = self.place
        ring = np.mean(self.ring_at(a, x, y, w, RING), axis=0)
        mid = y + 0.008 * w
        rows = a[round(mid - 0.013 * w):round(mid + 0.015 * w)]
        if len(rows) < 3:
            return None
        c = np.median(rows, axis=0)
        # the track is dark and bluish; the bar is bright, or brown while the fish is outside it
        on = (c.min(axis=1) > 185) | ((c[:, 0] - c[:, 2] > 10) & (c.max(axis=1) > 50))
        n = max(3, round(0.012 * w))
        # the fish: a dark line, the only dark thing that goes through the white edges of the track
        tall = a[max(0, round(mid - 0.032 * w)):round(mid + 0.032 * w) + 1].max(axis=2)
        dark = (tall < 125).mean(axis=0) > 0.92
        lines = [(p, q) for p, q in spans(dark) if 0.004 * w <= q - p <= 0.035 * w]
        fish = None
        if lines:
            p, q = max(lines, key=lambda s: s[1] - s[0])
            fish = (p + q) / 2
        joined = on.copy()
        for p, q in spans(~on):  # the fish and the star in the middle are dark too
            if q - p <= 0.075 * w and p > 0 and q < len(on):
                joined[p:q] = True
        joined[:n] = joined[n]
        found = spans(joined)
        if not found:
            return None
        left, right = max(found, key=lambda s: s[1] - s[0])
        if right - left < 0.1 * w:
            return None
        return left, right, fish, ring


class Pilot:
    """Decides when to press and let go."""
    AHEAD, STEP = 1.3, 0.03  # how far it plans
    SAFE = 0.035  # the light has to be on this long before and after a press
    EARLY = 0.07  # plan as if every light goes out this much sooner

    def __init__(self, accel, lag, log=lambda msg: None):
        self.log = log
        self.sense = Planner(accel, lag)  # knows how the bar and the fish move
        self.reader, self.metronome = Reader(), Metronome()
        self.plans = {}
        self.clicks = 0
        self.reset()

    def reset(self):
        self.reader.reset()
        self.metronome.reset()
        self.fish = None
        self.sense.reset()
        self.down = False
        self.used = False  # already clicked on the part that's lit now
        self.lit_now = None

    def look(self, arr, when):
        """(left, right, row) of the bar, or None if there's no reel."""
        got = self.reader.read(arr, when)
        if got is None:
            return None
        left, right, fish, ring = got
        self.size = arr.shape[1]
        self.fish = fish if fish is not None else self.fish
        self.lit_now = self.metronome.look(ring, when)
        if not self.lit_now:
            self.used = False
        self.bar = (left / self.size, right / self.size)
        self.follow(when)
        return left, right, round(self.reader.place[1])

    def follow(self, when):
        """Keep track of how fast the bar and the fish move."""
        size = self.size
        self.sense.see((self.bar[0] * size, self.bar[1] * size), self.fish, size, when, self.down)

    def choices(self, down):
        """Every way to press and let go up to three times in the time ahead."""
        if down not in self.plans:
            n = round(self.AHEAD / self.STEP)
            marks = list(range(0, 12)) + list(range(12, n, 3)) + [n]
            out = set()
            for i, a in enumerate(marks):
                for j, b in enumerate(marks[i:], i):
                    for c in marks[j::2]:
                        out.add((a, b, c))
            out = np.array(sorted(out))
            step = np.arange(n)
            flips = sum((step[None] >= out[:, k:k + 1]).astype(int) for k in range(3))
            held = (flips % 2 == 1) != down
            before = np.c_[np.full(len(held), down), held[:, :-1]]
            held, keep = np.unique(held, axis=0, return_index=True)
            self.plans[down] = held, held & ~before[keep]
        return self.plans[down]

    def steer(self, down, now, looked):
        """True to hold, False to let go."""
        sense = self.sense
        half, accel, lag = sense.half, sense.accel, sense.lag
        x, v = sense.past[-1][1], sense.v
        delay = max(0.0, now - looked) + lag
        a = accel if down else -accel
        x, v = x + v * delay + a * delay * delay / 2, v + a * delay
        if x < half and v < 0 or x > 1 - half and v > 0:
            v = 0.0  # already against the end: without this, pressing later looks just as good as now
        held, press = self.choices(down)
        n = held.shape[1]
        at = now + lag + self.STEP * np.arange(n)
        ok = np.ones(n, bool)
        for shift in (-self.SAFE, 0, self.SAFE):
            ok &= self.metronome.when_lit(at + shift)
        # don't count on the last moment of a light: one look too late and it's dark for a while
        ok[2:] &= self.metronome.when_lit(at + self.SAFE + self.EARLY)[2:]
        if not self.lit_now:
            ok[0] = False  # what's on screen has the last word
        allowed = ~(press & ~ok).any(axis=1)
        held, press = held[allowed], press[allowed]
        x, v = np.full(len(held), np.clip(x, half, 1 - half)), np.full(len(held), v)
        cost = np.zeros(len(held))
        seen, fish = sense.fishes[-1] if sense.fishes else (looked, 0.5)
        dart = min(sense.DART[1], max(sense.DART[0], 1.1 * sense.fastest))
        for k in range(n):
            v = v + np.where(held[:, k], accel, -accel) * self.STEP
            x = x + v * self.STEP
            wall = (x < half) | (x > 1 - half)
            v = np.where(wall, 0, v)
            x = x.clip(half, 1 - half)
            # where the fish will be: every move of it starts fast and gets slower
            spot = fish + sense.v_fish * sense.CALM * (1 - math.exp(-(at[k] + self.STEP - seen) / sense.CALM))
            off = x - min(1.0, max(0.0, spot))
            cost += np.maximum(0, abs(off) - 0.72 * half) * 12 + (abs(off) > 0.97 * half) * 1.0 + abs(off) * 0.1
            # room on both sides, in case it darts off
            for way in (1, -1):
                rush = np.maximum(0, dart - way * v)
                room = half + way * off - rush * (sense.REACT + rush / (2 * accel))
                room = np.maximum(room, 0.5 * half + way * (x - 0.5) + half - 0.5)
                cost += 0.15 * np.maximum(0, 0.5 - room / half) ** 2
        # one press on each colored part is worth +1-2% progress, more on the same one does nothing
        starts = np.r_[True, ~ok[:-1]] & ok
        part = np.cumsum(starts) * ok
        used = 1 if self.used and ok[0] else 0
        for p in range(1, part.max(initial=0) + 1):
            if p != used:
                cost -= 1.2 * (press & (part == p)).any(axis=1)
        cost += 0.08 * press.sum(axis=1)
        best = int(cost.argmin())
        hold = bool(held[best, 0])
        if hold != down:
            if now - sense.changed < 0.045:
                return down  # quicker clicks than this can get lost
            sense.changed = now
            if hold:
                self.clicks += 1
                self.used = True
        self.down = hold
        return hold
