"""Rods with a minigame during the reel. Each one looks at the picture of the reel and says what it
wants: spots to have in the bar, spots to stay away from, when to let go, keys to press. The Planner
in steering.py then finds the best way to do that and still follow the fish.

Places are parts of the track (0 = left end, 1 = right end). Heights are in track widths, counted
up from the middle of the track. The numbers were measured from clips and pictures on the Official
Fisch Wiki (fischipedia.org, CC BY-NC-SA 4.0). The README says what each rod was checked against."""
import json
from pathlib import Path

import numpy as np

from steering import Goals

SIGNS = Path(__file__).with_name("signs.json")


def spans(mask, gap=1):
    """Start/end pairs of the True stretches, joining holes smaller than gap."""
    i = np.flatnonzero(mask)
    if not len(i):
        return []
    cut = np.flatnonzero(np.diff(i) > gap)
    return [(int(a), int(b) + 1) for a, b in zip(i[np.r_[0, cut + 1]], i[np.r_[cut, len(i) - 1]])]


class View:
    """One picture of the reel, as wide as the track."""

    def __init__(self, picture, bar, fish, when):
        self.a = picture
        self.w = picture.shape[1]
        self.bar = bar[0] / self.w, (bar[1] + 1) / self.w
        self.mid = bar[2]
        self.fish = None if fish is None else fish / self.w
        self.when = when

    def rows(self, low, high):
        """The part of the picture between two heights."""
        top, bottom = round(self.mid - high * self.w), round(self.mid - low * self.w)
        return self.a[max(0, top):max(0, bottom) + 1].astype(np.int16)

    def covers(self, place, room=0.0):
        return self.bar[0] + room <= place <= self.bar[1] - room


def middle(picture, bar):
    """The exact middle row of a white (or brown) bar that was found in one of its rows."""
    left, right, row = bar
    wide = picture.shape[1]
    at = np.linspace(left + 0.1 * (right - left), right - 0.1 * (right - left), 15).astype(int)
    reach = round(0.06 * wide)
    top = max(0, row - reach)
    rows = picture[top:row + reach + 1][:, at].astype(np.int16)
    same = np.median(abs(rows - rows[row - top]).max(axis=2), axis=1) < 40
    up = row - top
    while up > 0 and same[up - 1]:
        up -= 1
    down = row - top
    while down < len(same) - 1 and same[down + 1]:
        down += 1
    if not 0.03 < (down - up + 1) / wide < 0.075:
        return row  # that's not how tall a bar is
    return top + (up + down) // 2


def progress(view):
    """How full the progress bar below the reel is (0 to 1), or None."""
    rows = view.rows(-0.082, -0.070)
    a, b = round(0.232 * view.w), round(0.767 * view.w)
    if len(rows) < 2:
        return None
    line = np.median(rows.max(axis=2), axis=0)[a:b]
    if line[:3].mean() < 120:
        return None
    dark = np.flatnonzero(line < 0.6 * line[:3].mean())
    return float(dark[0] / len(line)) if len(dark) else 1.0


def one_fish(columns, last, wide):
    """With two fish lines of the same color: only the columns of the one that was followed so far."""
    parts = spans(columns_mask(columns, wide), max(2, round(0.01 * wide)))
    if len(parts) < 2:
        return columns
    near = wide / 2 if last is None else last
    a, b = min(parts, key=lambda p: abs(sum(p) / 2 - near))
    return columns[(columns >= a) & (columns < b)]


def columns_mask(columns, wide):
    mask = np.zeros(wide, bool)
    mask[columns] = True
    return mask


class Minigame:
    above = 0.0  # how high above the reel the picture has to reach
    flips = False  # the controls can turn around
    roams = False  # the reel itself moves up and down

    def __init__(self, rod, log=lambda msg: None, press=lambda when: None, click=lambda x, y: None, args=None):
        self.rod, self.log, self.press, self.click, self.args = rod, log, press, click, args
        self.done = {}
        self.reset()

    def reset(self):
        """A new reel."""

    def look(self, view, planner):
        """Read the minigame from a new picture."""

    def goals(self, now, planner):
        """What the bar should do, or None."""

    def keep(self, now, planner):
        """Leave the button as it is while the reel can't be seen for a moment?"""
        return False

    def patience(self, now):
        """How much longer than usual the reel may be out of sight before it counts as over."""
        return 0.0

    def count(self, what):
        self.done[what] = self.done.get(what, 0) + 1
        self.log(f"{self.rod}: {what}")

    def status(self):
        return ", ".join(f"{n} {what}" for what, n in self.done.items())


class Backwards(Minigame):
    """Dreambreaker: past 40% progress, holding moves the bar left and letting go moves it right."""
    flips = True
    TURNS = 0.40

    def reset(self):
        self.before, self.turned = None, False

    def look(self, view, planner):
        part = progress(view)
        if part is None:
            return
        planner.may_flip = self.turned or part > self.TURNS - 0.05  # it never turns before that
        if self.before is not None and self.before < self.TURNS <= part < self.before + 0.3 and not self.turned:
            self.turned = True  # only once: after that the way the bar moves shows it better
            if not planner.flipped:
                planner.flip()
        self.before = part


class Clicks(Minigame):
    """Requiem: every press and every release with the fish in the bar gives +5%, but clicking too
    quickly snaps the line."""

    def goals(self, now, planner):
        g = Goals()
        g.apart, g.click = self.args.requiem_gap, 5.0
        return g

    def keep(self, now, planner):
        return now - planner.changed < self.args.requiem_gap  # letting go now could snap the line


class Lean(Minigame):
    """Holding fills a meter. The bar can rest against the right end the whole time when the fish
    is in the right half, so it does that whenever it can."""

    def goals(self, now, planner):
        g = Goals()
        g.lean = True
        return g


class Middle(Minigame):
    """Poseidon's Lance: the fish has to be in the blue middle of the bar."""

    def goals(self, now, planner):
        g = Goals()
        g.inner = 0.3
        return g


class Meter(Minigame):
    """Maelstrom, Cupid's Bow: holding fills a meter above the reel, and letting go between 80% and
    100% with the fish in the bar gives a bonus. It fills at a different speed every time, so this
    watches it: the part that has changed since the click, growing to the right."""
    above = 0.15
    WORTH = {"Maelstrom": 15.0, "Cupid's Bow": 7.0}

    def reset(self):
        self.empty = None
        self.seen = []  # (when, level)
        self.down = False

    def look(self, view, planner):
        rows = view.rows(0.03, 0.13)
        down = planner.held
        if down != self.down:
            if not down and self.seen and self.seen[-1][1] > 0.8 and view.when - self.seen[-1][0] < 0.2:
                self.count("full meters")
            self.seen, self.down = [], down
        if not down:
            self.empty = rows if self.empty is None or self.empty.shape != rows.shape or view.when - planner.changed > 0.12 else self.empty
            return
        if self.empty is None or self.empty.shape != rows.shape:
            return
        level = self.level(rows, view)
        if level is not None:
            self.seen = (self.seen + [(view.when, level)])[-12:]

    def level(self, rows, view):
        changed = abs(rows - self.empty).max(axis=2) > 40
        best = None
        for y in range(0, len(changed), 2):
            for a, b in spans(changed[y], max(3, round(0.02 * view.w))):
                a, b = a / view.w, b / view.w
                # the meter is in the middle, so where it starts gives how long it is
                if 0.26 < a < 0.42 and b - a > 0.01 and b < 1.01 - a and (best is None or b - a > best[1] - best[0]):
                    best = a, b
        return (best[1] - best[0]) / (1 - 2 * best[0]) if best else None

    def goals(self, now, planner):
        g = Goals()
        g.lean = True
        if planner.held and len(self.seen) >= 4 and now - self.seen[-1][0] < 0.25:
            t, level = np.array(self.seen).T
            speed, there = np.polyfit(t - now, level, 1)
            if 0.05 < speed < 5:
                g.charge = float(np.clip(there, 0, 1)), float(speed), self.WORTH[self.rod]
        return g


class Squeeze(Minigame):
    """Lemonade Serenade, Santa's Wishkeeper: holding squeezes the bar smaller and makes a drop
    every half second, letting go lets them rain down. The ones that land on the bar count more."""
    WORTH = {"Lemonade Serenade": (0.5, 5, 4.0, 0.34), "Santa's Wishkeeper": (0.5, 7, 3.0, 0.34)}
    FALL = 0.6

    def reset(self):
        self.down, self.since, self.rain = False, 0.0, None

    def look(self, view, planner):
        down = planner.held
        if down and not self.down:
            self.since = view.when
        elif self.down and not down:
            drops = int(min((view.when - self.since) / 0.5, self.WORTH[self.rod][1]))
            if drops:
                self.rain = sum(view.bar) / 2, drops, view.when + self.FALL
                self.count("squeezes")
        self.down = down

    def goals(self, now, planner):
        g = Goals()
        g.squeeze = self.WORTH[self.rod]
        if self.rain and now < self.rain[2]:
            g.cover.append((self.rain[0], g.squeeze[2] * self.rain[1], max(0, self.rain[2] - 0.35 - now), self.rain[2] - now))
        return g


class Zones(Minigame):
    """Noiseform: three zones light up and a beam strikes them 2.1 s later. The bar has to be on the
    green one (+20%); the white and black ones make the bar smaller."""
    BEAM = 2.1

    def reset(self):
        self.zones, self.first, self.last, self.hits = {}, 0.0, 0.0, 0

    def look(self, view, planner):
        found = self.find(view)
        if "right" in found:
            if view.when - self.last > 0.5:
                self.zones, self.first, self.hits = {}, view.when, 0
            self.last, self.hits = view.when, self.hits + 1
            self.zones = found
        elif self.hits and view.when > self.first + self.BEAM + 0.2:
            if self.hits >= 3:
                self.count("zones hit" if view.covers(self.zones["right"][0], -0.06) else "zones missed")
            self.hits = 0

    def find(self, view):
        """Every zone has a white sign with a ! in it on striped green, white or black."""
        rows = view.rows(-0.015, 0.015)
        white = rows.min(axis=2) > 195
        out = {}
        for a, b in spans(white.sum(axis=0) >= 0.25 * len(rows), max(2, view.w // 200)):
            if not 0.010 < (b - a) / view.w < 0.034 or not 0.3 < white[:, a:b].mean() < 0.97:
                continue
            near, far = round(0.006 * view.w), round(0.036 * view.w)
            sides = np.concatenate([rows[:, max(0, a - far):max(0, a - near)], rows[:, b + near:b + far]], axis=1)
            if sides.shape[1] < near:
                continue
            level = sides.max(axis=2)
            # the stripes: light and dark next to each other
            light, dark = np.percentile(level, [85, 15])
            if light - dark < 14:
                continue
            r, g, b_ = np.median(sides[level >= np.median(level)], axis=0)
            kind = "right" if g > 90 and g > 1.6 * r else "wrong"
            out.setdefault(kind, []).append((a + b) / 2 / view.w)
        if len(out.get("right", [])) != 1:
            out.pop("right", None)
        return out

    def goals(self, now, planner):
        g = Goals()
        beam = self.first + self.BEAM - now
        if self.hits >= 2 and beam > -0.2:
            g.cover.append((self.zones["right"][0], 20.0, max(0.0, beam - 0.25), max(0.05, beam + 0.2)))
        return g


class Parry(Minigame):
    """Oppressor: a ball flies at a spot marked by four white corners. They close in, then the spot
    glows: that's when the bar has to be there and the special key gets pressed. After that the
    ball bounces up and comes down once more, without corners."""
    above = 0.85
    CLOSED = 0.0765  # distance between the corners just before the spot starts to glow
    GLOW = 0.08  # press this long after that; it glows for at least 0.14 s
    BALL = 0.052  # its radius

    def reset(self):
        self.sizes, self.pressed, self.path = [], 0.0, []
        self.place = self.lands = None

    def patience(self, now):
        """After a miss the reel is hidden behind a red screen for up to 2 seconds."""
        return 2.2 if now - max(self.pressed, self.lands or 0.0) < 4 else 0.0

    def look(self, view, planner):
        spot = self.corners(view)
        if spot:
            if self.sizes and view.when - self.sizes[-1][0] > 0.5:
                self.sizes = []
            self.place = spot[0]
            self.sizes = (self.sizes + [(view.when, spot[1])])[-6:]
            # they slow down at the end, so this waits to see them closed instead of guessing when
            if len(self.sizes) >= 2 and view.when - self.pressed > 1 and spot[1] <= self.CLOSED:
                self.strike(view.when + self.GLOW)
                self.path = []
        elif self.pressed and 0.1 < view.when - self.pressed < 3.5 and not self.lands:
            self.follow(view)

    def strike(self, when):
        self.press(when)
        self.pressed = when
        self.count("parries")

    @staticmethod
    def corners(view):
        """(middle, distance) of the white corners around the spot, or None."""
        top, bottom = view.rows(0.027, 0.041), view.rows(-0.041, -0.027)
        n = min(len(top), len(bottom))
        if n < 2:
            return None
        both = (top.min(axis=2) > 205).any(axis=0) & (bottom.min(axis=2) > 205).any(axis=0)
        parts = [p for p in spans(both, 2) if p[1] - p[0] < 0.045 * view.w]
        if len(parts) == 1 and 0.055 < (parts[0][1] - parts[0][0]) / view.w:
            parts = [parts[0], parts[0]]
        if len(parts) != 2:
            return None
        left, right = parts[0][0] / view.w, parts[1][1] / view.w
        return ((left + right) / 2, right - left) if 0.055 < right - left < 0.22 else None

    def ball(self, view):
        """(place, height) of the ball: a black disc with a glow around it, or None."""
        rows = view.rows(0.06, 0.82).max(axis=2).astype(np.float32)
        s = max(1, round(view.w / 130))
        rows = rows[len(rows) % s:]
        small = rows[:, :rows.shape[1] // s * s].reshape(len(rows) // s, s, -1, s).mean(axis=(1, 3))
        r = self.BALL * view.w / s
        n = int(np.ceil(1.7 * r))
        if min(small.shape) < 2 * n + 1:
            return None
        y, x = np.mgrid[-n:n + 1, -n:n + 1]
        far = np.hypot(x, y)
        inside, glow = far < 0.8 * r, (far > 1.1 * r) & (far < 1.6 * r)
        kernel = glow / glow.sum() - inside / inside.sum()
        size = [a + b - 1 for a, b in zip(small.shape, kernel.shape)]
        score = np.fft.irfft2(np.fft.rfft2(small, size) * np.fft.rfft2(kernel[::-1, ::-1], size), size)
        score = score[2 * n:small.shape[0], 2 * n:small.shape[1]]
        j, i = np.unravel_index(int(score.argmax()), score.shape)
        if score[j, i] < 5:
            return None
        return (i + n + 0.5) * s / view.w, 0.06 + (len(small) - (j + n + 0.5)) * s / view.w

    def follow(self, view):
        found = self.ball(view)
        if not found:
            return
        if self.path and abs(found[0] - self.path[-1][1]) + abs(found[1] - self.path[-1][2]) > 0.25:
            self.path = []
        self.path.append((view.when, *found))
        if len(self.path) < 8:
            return
        t, x, high = np.array(self.path[-25:]).T
        if high.max() - high[-1] < 0.12 or not (np.diff(high[-5:]) < 0.005).all():
            return  # it isn't coming down yet
        t, x, high = (q[high.argmax():] for q in (t, x, high))
        if len(t) < 5:
            return
        a, b, c = np.polyfit(t - t[-1], high, 2)
        if abs(np.polyval((a, b, c), t - t[-1]) - high).max() > 0.03:
            return  # nothing falls like that
        reach = b * b - 4 * a * (c - 0.07)
        if a < -0.05 and reach > 0:
            wait = (-b - reach ** 0.5) / (2 * a)
            if 0 < wait < 0.7:
                drift = np.polyfit(t - t[-1], x, 1)
                self.place = float(np.clip(np.polyval(drift, wait), 0.02, 0.98))
                if wait < 0.12:
                    self.lands = view.when + wait
                    self.strike(self.lands)

    def goals(self, now, planner):
        g = Goals()
        if self.lands and now > self.lands + 0.3:
            self.path, self.lands, self.pressed, self.place = [], None, 0.0, None
        fresh = self.sizes and now - self.sizes[-1][0] < 0.3
        if self.place is not None and (fresh or self.lands or self.path):
            g.cover.append((self.place, 30.0, 0.35 if fresh and self.sizes[-1][1] > 0.12 else 0.0, 1.0))
        return g


class Counter:
    """MiguRod's counterattack: a white line sweeps across a red shape above the reel. The special
    key has to be pressed when it's in the middle."""
    LOW, HIGH = 0.23, 0.37

    def __init__(self):
        self.seen, self.pressed = [], 0.0

    def look(self, view):
        """When to press the key, or None."""
        rows = view.rows(self.LOW, self.HIGH)
        if len(rows) < 0.9 * (self.HIGH - self.LOW) * view.w or view.when - self.pressed < 1:
            return None
        red = (rows[..., 0] > 170) & (rows[..., 0] - rows[..., 1] > 80)
        if red[:, round(0.2 * view.w):round(0.8 * view.w)].mean() < 0.35:
            self.seen = []
            return None
        tall = (rows.min(axis=2) > 190).mean(axis=0) > 0.75
        parts = [p for p in spans(tall, max(3, round(0.018 * view.w))) if p[1] - p[0] < 0.045 * view.w]
        if len(parts) != 1:
            return None
        self.seen = (self.seen + [(view.when, sum(parts[0]) / 2 / view.w)])[-5:]
        if len(self.seen) < 3:
            return None
        t, x = np.array(self.seen).T
        speed, there = np.polyfit(t - t[-1], x, 1)
        if abs(speed) < 0.2:
            return None
        wait = (0.5 - there) / speed
        if not 0 <= wait < 0.12:
            return None
        self.pressed = view.when
        return view.when + wait


class Slashes(Minigame):
    """MiguRod: three red ! marks show where slashes come down 1.75 s later. The bar has to be
    somewhere else by then. Dodging all of them starts the counterattack."""
    above = 0.39
    STRIKE = 1.75

    def reset(self):
        self.marks, self.counter = [], Counter()  # marks: [place, first seen, last seen, times seen]

    def look(self, view, planner):
        when = self.counter.look(view)
        if when:
            self.press(when)
            self.count("counterattacks")
        for x in self.find(view):
            for m in self.marks:
                if abs(m[0] - x) < 0.02:
                    m[2], m[3] = view.when, m[3] + 1
                    break
            else:
                self.marks.append([x, view.when, view.when, 1])
        for m in list(self.marks):
            if view.when > m[1] + self.STRIKE + 0.35 or m[3] < 3 and view.when - m[2] > 0.3:
                self.marks.remove(m)
                if m[3] >= 3:
                    self.count("slashes dodged" if not m[-1] == "hit" else "slashes taken")
            elif abs(view.when - m[1] - self.STRIKE) < 0.05 and view.covers(m[0]) and m[-1] != "hit":
                m.append("hit")

    @staticmethod
    def find(view):
        """Marks have a dark red outline; nothing else on this reel is that dark."""
        rows = view.rows(-0.012, 0.012)
        r, g, b = rows[..., 0], rows[..., 1], rows[..., 2]
        edge = ((r > 25) & (r < 135) & (g < 45) & (b < 50) & (r - g > 22)).mean(axis=0) > 0.45
        out = []
        parts = [(p, q) for p, q in spans(edge, 1) if q - p < 0.02 * view.w]
        for (a, b1), (c, d) in zip(parts, parts[1:]):
            if 0.014 < (d - a) / view.w < 0.05:
                out.append((a + d) / 2 / view.w)
        return [x for i, x in enumerate(out) if not i or x - out[i - 1] > 0.03]

    def goals(self, now, planner):
        g = Goals()
        for m in self.marks:
            if m[3] >= 3:
                left = m[1] + self.STRIKE - now
                if left > -0.12:
                    g.dodge.append((m[0], 0.015, 12.0, max(0.0, left - 0.12), max(0.04, left + 0.12)))
        return g


class Zodiac(Minigame):
    """Stellarwave Melody: for the first 5 seconds, twelve star signs lie on the reel in a random
    order. They have to be clicked in the order of the row above it, which shows how far you are."""
    above = 0.2
    STAR, FIRST, NEXT = 0.1585, 0.1185, 0.0691  # height of the row of stars; place of the first; distance

    def reset(self):
        self.signs = [None] * 12
        self.votes = np.zeros((12, 12))
        self.known = {}  # place -> sign, once clicking it lit its star
        self.place = None  # the place clicked last
        self.clicked, self.last = 0.0, None
        self.tries, self.since = 0, 0.0

    shapes = None

    def look(self, view, planner):
        if self.shapes is None:
            Zodiac.shapes = np.array(json.loads(SIGNS.read_text()), np.float32)
        turn = self.turn(view)
        if turn is None or turn >= 12 or turn < (self.last or 0):  # done, or the stars are fading
            return
        self.read(view)
        if turn != self.last:
            if self.place is not None and turn == (self.last or 0) + 1:
                self.known[self.place] = turn - 1
            self.last, self.tries, self.place, self.clicked = turn, 0, None, 0.0
            self.since = view.when
            if turn:
                self.count("signs")
        if view.when - self.clicked < 0.2 + 0.15 * min(self.tries, 3):
            return
        slot = self.where(turn, view.when)
        if slot is not None:
            self.clicked, self.tries, self.place = view.when, self.tries + 1, slot
            self.click(slot / 11, view.mid)

    def where(self, turn, now):
        """The place of this sign on the reel, or None if that isn't clear yet."""
        votes = self.votes[:, turn]
        slot = int(votes.argmax())
        if votes[slot] >= 1.2 and self.votes[slot].argmax() == turn and slot not in self.known:
            return slot
        # the outer two are only half in the picture: go by which places are left
        left = [s for s in range(12) if s not in self.known
                and not (self.votes[s].max() >= 1.2 and self.votes[s].argmax() != turn)]
        if len(left) == 1 or left and now - self.since > 1.0:
            return left[self.tries % len(left)]
        return None

    def turn(self, view):
        """How many stars are lit, or None if they're not there."""
        lit = []
        for k in range(12):
            x, r = round((self.FIRST + k * self.NEXT) * view.w), max(1, round(0.004 * view.w))
            rows = view.rows(self.STAR - 0.005, self.STAR + 0.005)[:, x - r:x + r + 1]
            if not rows.size:
                return None
            c = rows.reshape(-1, 3).mean(axis=0)
            if c.min() > 205:
                lit.append(True)
            elif c[2] - c[1] > 25 and c[2] > 60 and c[2] > c[0]:
                lit.append(False)
            else:
                return None
        n = sum(lit)
        return n if all(lit[:n]) else None

    def read(self, view):
        """Compare what's in every place on the reel with the twelve signs."""
        size = self.shapes.shape[1]
        r = 0.042 * view.w
        at = np.linspace(-r, r, size)
        tall = abs(at) < 0.027 * view.w  # not what's above and below the bar
        left, right = view.bar[:2]
        # what's in front of the signs: the fish line, the piano in the middle of the bar, the bar's ends
        front = [((left + right) / 2, 0.023), (left, 0.009), (right, 0.009)]
        if view.fish is not None:
            front.append((view.fish, 0.011))
        for slot in range(12):
            if slot in self.known:
                continue
            best = None
            for aside in (-0.003, 0.0, 0.003):
                xs = np.rint((slot / 11 + aside) * view.w + at).astype(int)
                free = (xs >= 0) & (xs < view.w)
                whole = free.sum()
                for x, wide in front:
                    free &= abs(xs / view.w - x) > wide
                if free.sum() < max(8, 0.6 * whole):
                    continue
                shapes = self.shapes[:, tall][:, :, free]
                shapes = shapes - shapes.mean(axis=(1, 2), keepdims=True)
                strong = shapes.std(axis=(1, 2)) + 1e-6
                part = np.linspace(0, 1, size)[free][None, :, None]
                part = (part - part.min()) / (part.max() - part.min())
                for up in (-0.004, 0.0, 0.004):
                    ys = np.clip(np.rint(view.mid + up * view.w + at[tall]).astype(int), 0, len(view.a) - 1)
                    cut = view.a[ys][:, xs[free]].astype(np.float32)
                    # the sign stands out from what's behind it, which changes from left to right:
                    # guess that from what's just beside the sign
                    sides = [np.median(cut[:, k], axis=(0, 1)) for k in (slice(0, 2), slice(-2, None))]
                    away = np.minimum(abs(cut - sides[0] * (1 - part) - sides[1] * part).max(axis=2), 60)
                    if away.std() < 4:
                        continue
                    away = (away - away.mean()) / away.std()
                    fit = (shapes * away).mean(axis=(1, 2)) / strong
                    if best is None or fit.max() > best.max():
                        best = fit
            if best is None:
                continue
            best[list(self.known.values())] = -1.0  # those are somewhere else
            order = np.argsort(best)
            sure = float(best[order[-1]] - best[order[-2]])
            if best[order[-1]] > 0.35 and sure > 0.02:
                self.votes[slot] *= 0.9
                self.votes[slot, order[-1]] += min(1.0, 5 * sure)


class DarkFish(Minigame):
    """Remembrance: a second, black fish line. Progress goes down while that one is in the bar."""

    def reset(self):
        self.seen = []

    def look(self, view, planner):
        x = self.find(view)
        if x is not None:
            self.seen = (self.seen + [(view.when, x)])[-4:]

    @staticmethod
    def find(view):
        rows = view.rows(-0.017, 0.017)
        level = np.percentile(rows.max(axis=2), 80, axis=0)  # dark over the whole height, so no arrow
        n = round(0.02 * view.w)
        padded = np.pad(level, n, "edge")
        beside = np.minimum(padded[:-2 * n], padded[2 * n:])
        line = (level < 32) & (level < 0.62 * beside)
        parts = [p for p in spans(line, 1) if 0.003 < (p[1] - p[0]) / view.w < 0.022]
        # not the last bit of the track between the bar and the end
        parts = [p for p in parts if p[0] > 0.012 * view.w and p[1] < 0.988 * view.w]
        if view.fish is not None:
            parts = [p for p in parts if abs(sum(p) / 2 / view.w - view.fish) > 0.012]
        return sum(parts[0]) / 2 / view.w if len(parts) == 1 else None

    def goals(self, now, planner):
        g = Goals()
        if self.seen and now - self.seen[-1][0] < 0.5:
            (t0, x0), (t1, x1) = self.seen[0], self.seen[-1]
            speed = float(np.clip((x1 - x0) / (t1 - t0), -0.8, 0.8)) if t1 - t0 > 0.04 else 0.0
            for t in (0.0, 0.3, 0.6, 0.9):  # it moves, so it's somewhere else later on
                g.dodge.append((min(1.0, max(0.0, x1 + speed * min(t + 0.15, 0.4))), 0.006, 4.0, t, t + 0.3))
        return g


class TwoFish(Minigame):
    """D.R.E.D.: two fish. Both in the bar gives twice the progress of just one."""

    def reset(self):
        self.other, self.at = None, 0.0

    def look(self, view, planner):
        lines = self.find(view)
        if view.fish is not None:
            lines = [x for x in lines if abs(x - view.fish) > 0.015]
        if len(lines) == 1:
            self.other, self.at = lines[0], view.when

    @staticmethod
    def find(view):
        """Thin lines that go over the whole height of the reel, whatever their color."""
        rows = view.rows(-0.021, 0.021).astype(np.float32)
        n = round(0.014 * view.w)
        padded = np.pad(rows, ((0, 0), (n, n), (0, 0)), "edge")
        left, right = padded[:, :-2 * n], padded[:, 2 * n:]
        apart = np.minimum(abs(rows - left).max(axis=2), abs(rows - right).max(axis=2))
        line = (np.percentile(apart, 15, axis=0) > 24) & (abs(left - right).max(axis=2).mean(axis=0) < 60)
        return [sum(p) / 2 / view.w for p in spans(line, 2) if 0.004 < (p[1] - p[0]) / view.w < 0.022]

    def goals(self, now, planner):
        g = Goals()
        if self.other is not None and now - self.at < 0.4 and planner.fishes:
            if abs(self.other - planner.fishes[-1][1]) < 1.8 * planner.half:
                g.cover.append((self.other, 12.0, 0.0, 1.2))
        return g


class Falling(Minigame):
    """Things that fall onto the reel. There are no pictures of most of these, so this goes by how
    they move: straight down, at a steady speed, in front of whatever is behind them."""
    above = 0.38
    # what one is worth in the bar; below zero: what it costs
    WORTH = {"Fallen Divinity": 3.0, "Santa's Miracle Rod": 10.0, "Nevermoor": 6.0, "Starshell Rod": 6.0,
             "Fruitline": 1.2, "Candy Cane-Clobber": 4.0, "Meteoric Rod": -25.0}
    WIDE = 0.065  # half a meteor
    TOP, LOW = 0.36, 0.055

    def reset(self):
        self.past, self.things = [], []

    def look(self, view, planner):
        rows = view.rows(self.LOW, self.TOP)
        s = max(1, view.w // 240)
        rows = rows[len(rows) % s:]
        if len(rows) < 12 * s:
            return
        small = rows[:, :view.w // s * s].reshape(len(rows) // s, s, -1, s, 3).mean(axis=(1, 3)).astype(np.float32)
        self.past = [p for p in self.past if view.when - p[0] < 0.9 and p[1].shape == small.shape]
        if len(self.past) >= 4:
            usual = np.median([p[1] for p in self.past], axis=0)
            new = abs(small - usual).max(axis=2) > 32
            if view.fish is not None:  # its picture floats above the line
                x = round(view.fish * small.shape[1])
                n = round(0.05 * small.shape[1])
                new[-round(0.09 * small.shape[1]):, max(0, x - n):x + n] = False
            self.follow(self.blobs(new), view)
        if not self.past or view.when - self.past[-1][0] > 0.1:
            self.past.append((view.when, small))

    def blobs(self, new):
        """(place, height of its lower edge, how tall) of everything that's new."""
        wide = new.shape[1]
        out = []
        for a, b in spans(new.sum(axis=0) >= 2, 2):
            if not 0.01 < (b - a) / wide < 0.2:
                continue
            for c, d in spans(new[:, a:b].any(axis=1), 2):
                if 0.01 < (d - c) / wide < 0.25 and new[c:d, a:b].mean() > 0.3:
                    out.append(((a + b) / 2 / wide, self.LOW + (len(new) - d) / wide, (d - c) / wide))
        return out

    def follow(self, found, view):
        for x, high, tall in found:
            for t in self.things:
                if abs(t["x"] - x) < 0.025 and -0.004 <= t["at"][-1][1] - high < 0.15:
                    if view.when > t["at"][-1][0]:
                        t["at"].append((view.when, high))
                        t["x"] = 0.7 * t["x"] + 0.3 * x
                        t["tall"] = max(t["tall"], tall)
                    break
            else:
                self.things.append({"x": x, "at": [(view.when, high)], "lands": None, "tall": tall, "gone": None})
        for t in list(self.things):
            t["at"] = t["at"][-12:]
            when, high = np.array(t["at"]).T
            if len(when) >= 4 and high[0] - high[-1] > 0.045:
                speed = np.polyfit(when - when[-1], high, 1)[0]
                if speed < -0.1:
                    t["lands"] = when[-1] + (high[-1] - 0.026) / -speed
                    t["gone"] = t["lands"] + min(0.4, t["tall"] / -speed)  # its upper edge is down too
            over = t["gone"] + 0.2 if t["lands"] else when[-1] + 0.25
            if view.when > over:
                self.things.remove(t)
                if t["lands"]:
                    self.landed(t["x"], view)

    def landed(self, x, view):
        self.count("caught" if view.covers(x) else "dodged" if self.WORTH[self.rod] < 0 else "not caught")

    def goals(self, now, planner):
        g = Goals()
        worth = self.WORTH.get(self.rod, 3.0)
        for t in self.things:
            if t["lands"]:
                when = max(0.0, t["lands"] - 0.1 - now), max(0.05, t["gone"] + 0.15 - now)
                if worth < 0:
                    g.dodge.append((t["x"], self.WIDE, -worth, *when))
                else:
                    g.cover.append((t["x"], worth, *when))
        return g


class Pickups(Falling):
    """Things that stay on the reel until the bar has been on them for a moment. Again without
    pictures: this looks for colorful spots, since the reel itself is black, white and gray."""
    STAY = {"Fruitline": 5.0, "Candy Cane-Clobber": 20.0, "Krampus-Kutter": 20.0}
    WORTH = Falling.WORTH | {"Krampus-Kutter": 3.0}

    def reset(self):
        super().reset()
        self.spots = []  # [place, first seen, last seen, times seen, seconds with the bar on it]
        self.before = 0.0

    def look(self, view, planner):
        super().look(view, planner)
        rows = view.rows(-0.018, 0.018)
        colorful = (rows.max(axis=2) - rows.min(axis=2) > 60).mean(axis=0) > 0.4
        dt, self.before = min(0.2, view.when - self.before), view.when
        for a, b in spans(colorful, max(2, round(0.01 * view.w))):
            if not 0.012 < (b - a) / view.w < 0.15:
                continue
            x = (a + b) / 2 / view.w
            for s in self.spots:
                if abs(s[0] - x) < 0.02:
                    s[2], s[3], s[4] = view.when, s[3] + 1, s[4] + dt * view.covers(x)
                    break
            else:
                self.spots.append([x, view.when, view.when, 1, 0.0])
        for s in list(self.spots):
            if view.when - s[2] > 0.4:
                self.spots.remove(s)
                if s[4] > 0.05:
                    self.count("picked up")

    def goals(self, now, planner):
        g = super().goals(now, planner)
        for x, first, _, times, on in self.spots:
            # something that never goes away isn't a pickup
            if times >= 3 and now - first < self.STAY[self.rod] and on < 4:
                g.cover.append((x, self.WORTH[self.rod], 0.0, 1.2))
        return g


class Presents(Pickups):
    """Krampus-Kutter: presents on the reel open when the bar stays on them. What's inside can
    turn the controls around, or start a counterattack like MiguRod's."""
    flips = True
    above = 0.39

    def reset(self):
        super().reset()
        self.counter = Counter()

    def look(self, view, planner):
        super().look(view, planner)
        when = self.counter.look(view)
        if when:
            self.press(when)
            self.count("counterattacks")


class Timed(Minigame):
    """Black Fairy, Record Breaker: a check that needs the special key. There's no picture of it to
    aim with, so this presses it at a fixed time: any hit gives something, and not pressing at all
    is the worst that can happen anyway."""
    TIMES = {"Black Fairy": (5.5, 1.5), "Record Breaker": (2.75, 10.0)}  # first one, then every

    def reset(self):
        self.next = None

    def look(self, view, planner):
        first, every = self.TIMES[self.rod]
        if self.next is None:
            self.next = view.when + first
        elif view.when >= self.next:
            self.press(view.when)
            self.count("key presses")
            self.next = view.when + every


class Floating(Minigame):
    """Floatie Rod: the reel slowly floats up while the fish is in the bar."""
    above = 0.45
    roams = True


RODS = {
    "Acidgrinder": Lean, "Snowman Rod": Lean, "Sand Castle Caster": Lean,
    "Black Fairy": Timed, "Record Breaker": Timed,
    "Candy Cane-Clobber": Pickups, "Fruitline": Pickups, "Krampus-Kutter": Presents,
    "Cupid's Bow": Meter, "Maelstrom": Meter,
    "D.R.E.D.": TwoFish, "Remembrance": DarkFish,
    "Dreambreaker": Backwards,
    "Fallen Divinity": Falling, "Meteoric Rod": Falling, "Nevermoor": Falling,
    "Santa's Miracle Rod": Falling, "Starshell Rod": Falling,
    "Floatie Rod": Floating, "Rod of the Singularity": Minigame,
    "Lemonade Serenade": Squeeze, "Santa's Wishkeeper": Squeeze,
    "MiguRod": Slashes, "Noiseform": Zones, "Oppressor": Parry, "Poseidon's Lance": Middle,
    "Requiem": Clicks, "Stellarwave Melody": Zodiac,
}
# Rods that need the special action key (Shift, unless you changed it in Fisch)
KEYS = {"Black Fairy", "Record Breaker", "Krampus-Kutter", "MiguRod", "Oppressor"}


def make(rod, **kw):
    return RODS[rod](rod, **kw) if rod in RODS else None
