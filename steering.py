"""Steers the reel bar like a person would: tap to hover while the fish is still, hold or let go
while it's moving, and don't tap at all while it's at an end. It works out where the bar would go for
every way to hold and let go in the next second, and takes the best one."""
import random

import numpy as np


class Planner:
    AHEAD, STEP = 1.2, 0.04  # how far it plans, in seconds
    QUICKEST = 0.05  # shorter clicks than this can get lost
    TAP, HOLD = 0.06, 0.45  # how much a click has to be worth while the fish is still, or moving
    MOVING = 0.06  # track widths per second
    plans = {}

    def __init__(self, accel=1.3, lag=0.03):
        self.start, self.lag = accel, lag
        self.accel = accel
        self.reset()

    def reset(self):
        self.past, self.fishes, self.half = [], [], 0.2
        self.changed, self.measured = 0.0, []
        self.end = None  # the end the fish is at: True = right, False = left
        self.pause = self.QUICKEST
        self.v = 0.0  # how fast the bar moves
        self.v_fish = 0.0
        self.moved = 0.0  # when the fish last moved
        self.tapping = None  # (start, length) of the tap going on

    def choices(self, down):
        """Every way to press and let go up to three times in the time ahead."""
        if down not in self.plans:
            n = round(self.AHEAD / self.STEP)
            marks = list(range(0, 8)) + list(range(8, n, 2)) + [n]
            out = sorted({(a, b, c) for i, a in enumerate(marks) for j, b in enumerate(marks[i:], i)
                          for c in marks[j::2]})
            out, step = np.array(out), np.arange(n)
            flips = sum((step[None] >= out[:, k:k + 1]).astype(int) for k in range(3))
            held = np.unique((flips % 2 == 1) != down, axis=0)
            before = np.c_[np.full(len(held), down), held[:, :-1]]
            self.plans[down] = held, (held != before).sum(axis=1)
        return self.plans[down]

    def see(self, bar, fish, size, when, down):
        """Remember where things are. bar = (left, right), all in pixels; size = width of the track.
        down = held or not, or the share of the time it's held while clicking quickly."""
        x = (bar[0] + bar[1]) / 2 / size
        self.half = (bar[1] - bar[0]) / 2 / size
        if self.past:
            # where it should be by now, given what was held; then corrected by what's seen, more
            # so if the last picture was a while ago
            was, before, held = self.past[-1]
            dt = min(0.5, max(0.001, when - was))
            a = self.accel * (2 * held - 1)
            if self.changed + self.lag > was:  # clicked in between
                part = min(1.0, max(0.0, (self.changed + self.lag - was) / dt))
                a = (1 - part) * (self.accel if down else -self.accel) + part * (-self.accel if down else self.accel)
            due = min(1 - self.half, max(self.half, before + self.v * dt + a * dt * dt / 2))
            self.v += a * dt
            self.v += (1 - np.exp(-dt / 0.06)) * (x - due) / dt
            if x < self.half + 0.004 and self.v < 0 or x > 0.996 - self.half and self.v > 0:
                self.v = 0.0  # against the end
            self.v = float(np.clip(self.v, -2.5, 2.5))
        self.past.append((when, x, down))
        self.past = [p for p in self.past if when - p[0] < 0.25]
        if fish is not None:
            if self.fishes:
                dt = max(0.001, when - self.fishes[-1][0])
                swim = min(0.8, max(-0.8, (fish / size - self.fishes[-1][1]) / dt))
                self.v_fish += (1 - np.exp(-dt / 0.08)) * (swim - self.v_fish)
                if abs(self.v_fish) > self.MOVING:
                    self.moved = when
            self.fishes = [(when, fish / size)]
        # learn how quickly this bar speeds up, from stretches without a click or a wall
        t, xs, d = np.array([p[:2] for p in self.past]).T.tolist() + [[p[2] for p in self.past]]
        if (len(t) >= 7 and t[-1] - t[0] > 0.18 and len(set(d)) == 1 and when - self.changed > 0.3
                and min(xs) > self.half + 0.01 and max(xs) < 1 - self.half - 0.01):
            a = 2 * np.polyfit(np.array(t) - t[-1], xs, 2)[0] * (1 if down else -1)
            if 0.3 < a < 6:
                self.measured = (self.measured + [float(a)])[-60:]
                if len(self.measured) >= 8:
                    self.accel = float(np.clip(np.median(self.measured), 0.5 * self.start, 3 * self.start))

    def steer(self, down, now, also=()):
        """True to hold, False to let go. also = other spots (0 to 1) to keep in the bar if they fit
        together with the fish."""
        if not self.past or not self.fishes:
            return down
        half, a = self.half, self.accel if down else -self.accel
        x, v = self.past[-1][1], self.v
        fish, swim = self.fishes[-1][1], self.v_fish
        delay = max(0.0, now - self.past[-1][0]) + self.lag
        x, v = x + v * delay + a * delay * delay / 2, v + a * delay
        if x < half and v < 0 or x > 1 - half and v > 0:
            v = 0.0  # already against the end: without this, pressing later looks just as good as now
        spots = [fish]
        for s in also:
            if max(spots + [s]) - min(spots + [s]) < 1.7 * half:
                spots.append(s)
        # at an end the bar just rests against the wall, no clicking needed
        soon = fish + 0.2 * swim
        for right, gap in ((True, 1 - soon), (False, soon)):
            if gap < half * (1.35 if self.end is right else 1.1):
                self.end = right
                break
        else:
            self.end = None
        if self.end is not None and len(spots) == 1:
            return self.click(down, self.end, now)
        still = now - self.moved > 0.15
        aim = (min(spots) + max(spots)) / 2
        if still and abs(x - aim) < (0.5 if self.tapping else 0.35) * half and abs(v) < 0.35:
            return self.tap(down, aim - x, v, now)
        self.tapping = None
        held, clicks = self.choices(down)
        x, v = np.full(len(held), np.clip(x, half, 1 - half)), np.full(len(held), v)
        cost = (self.TAP if still else self.HOLD) * clicks.astype(float)
        for k in range(held.shape[1]):
            v = v + np.where(held[:, k], self.accel, -self.accel) * self.STEP
            x = x + v * self.STEP
            v = np.where((x < half) | (x > 1 - half), 0, v)
            x = x.clip(half, 1 - half)
            spots[0] = min(1.0, max(0.0, fish + swim * min(0.3, k * self.STEP + delay)))
            for n, s in enumerate(spots):
                off = abs(x - s) / half
                cost += (np.maximum(0, off - 0.6) * 4 + (off > 0.95) * 2) * (1 if n == 0 else 0.5)
                cost += off * (0.25 if still else 0.04)
        return self.click(down, bool(held[int(cost.argmin()), 0]), now)

    def share(self, now):
        """For rods that need clicks all the time: how much of each click to hold (0 to 1)."""
        if not self.past or not self.fishes:
            return 0.5
        when, x, held = self.past[-1]
        delay = max(0.0, now - when) + self.lag
        x += self.v * delay
        v = self.v + self.accel * (2 * held - 1) * delay
        swim = self.v_fish
        aim = min(1 - self.half, max(self.half, self.fishes[-1][1] + swim * delay))
        off = aim - x
        # as fast as it can still stop in time, on top of the fish's own speed
        want = min(5 * abs(off), (0.9 * self.accel * abs(off)) ** 0.5) * (1 if off > 0 else -1)
        if self.half < aim < 1 - self.half:
            want += swim
        return float(np.clip(0.5 + 8 * (want - v) / (2 * self.accel), 0.15, 0.85))

    def tap(self, down, off, v, now):
        """Hover over a still fish with light taps, a bit longer or shorter to drift towards it."""
        if not self.tapping or now >= self.tapping[0] + self.tapping[1]:
            self.tapping = now, random.uniform(0.2, 0.3)
        start, length = self.tapping
        push = 9 * off - 4.5 * v  # how much it should speed up
        share = min(0.8, max(0.2, 0.5 + push / (2 * self.accel)))
        return self.click(down, now - start < share * length, now)

    def click(self, down, hold, now):
        if hold != down:
            if now - self.changed < self.pause:
                return down
            self.changed = now
            self.pause = self.QUICKEST + random.uniform(0, 0.05)  # nobody taps perfectly evenly
        return hold
