"""Steers the reel bar so the fish never leaves it, which is what makes a catch perfect. It always aims
for the speed that brings the bar back under the fish, and keeps enough room on both sides to still
catch up if the fish suddenly darts off. The smaller the bar, the more exact it gets; with a big bar it
clicks less, and at an end the bar just rests against the wall. For rods with a minigame it works out
where the bar would go for every way to hold and let go in the next second, and takes the best one."""
import math
import random

import numpy as np


class Goals:
    """What a rod's minigame wants, besides the fish. Places are parts of the track (0 to 1), times
    are seconds from now, and what something is worth is in % progress."""

    def __init__(self):
        self.cover = []  # (place, worth, from, until): have this spot in the bar
        self.dodge = []  # (place, half its width, worth, from, until): keep the bar off it
        self.lean = False  # holding pays off: rest against the right end if the fish fits in there
        self.apart = 0.0  # clicks have to be at least this far apart
        self.click = 0.0  # what every press and every release is worth with the fish in the bar
        self.charge = None  # (how full, per second, worth): let go between 80% and 100%
        self.squeeze = None  # (a drop every, most drops, worth of a drop, shrinks to)
        self.inner = 0.6  # how much of the bar counts as being on the fish

    def busy(self, ahead):
        return bool(self.click or self.charge or self.squeeze or self.inner < 0.6
                    or any(c[-2] < ahead + 0.6 and c[-1] > 0 for c in self.cover + self.dodge))


class Pace:
    """Learns how quickly the bar speeds up and how late clicks arrive, by comparing how the bar really
    moved with how it should have moved after the clicks."""
    LATE = np.arange(0.0, 0.121, 0.015)
    LONG = 0.45  # how many seconds of movement to compare at a time

    def __init__(self):
        self.sums = np.zeros((3, len(self.LATE)))
        self.looks = 0
        self.clear()

    def clear(self):
        self.track, self.turns = [], []

    def see(self, when, x, down, changed, free):
        """free = the bar isn't at an end, where it can't move as it wants."""
        if not free or self.track and when - self.track[-1][0] > 0.15:
            self.clear()
            return False
        if not self.turns or self.turns[-1][1] != down:
            self.turns.append((changed if self.turns else -1e9, down))
        self.track.append((when, x))
        if when - self.track[0][0] < self.LONG or len(self.track) < 8:
            return False
        t, x = np.array(self.track).T
        start, last = t[0], self.turns[-1]
        turns = [(c - start, d) for c, d in self.turns]
        t = t - start
        line = np.c_[np.ones(len(t)), t]
        flat = lambda y: y - line @ np.linalg.lstsq(line, y, rcond=None)[0]
        moved = flat(x)
        for n, late in enumerate(self.LATE):
            # how far a push of 1 would have moved it, for every moment something was seen
            push = np.zeros(len(t))
            for k, (c, d) in enumerate(turns):
                since = np.maximum(0, t - max(0.0, c + late))
                push += (2 * d - 1) * since ** 2 / 2 * (1 if k == 0 else 2)
            push = flat(push)
            self.sums[:, n] = self.sums[:, n] * 0.99 + (push @ moved, push @ push, moved @ moved)
        self.looks += 1
        self.track, self.turns = self.track[-1:], [(-1e9, last[1])] if last[0] + 0.12 < when else self.turns[-2:]
        return True

    def result(self):
        """(how quickly it speeds up, how late clicks are), or None if that isn't clear yet."""
        both, push, moved = self.sums
        if self.looks < 4 or push.min() <= 0:
            return None
        wrong = moved - both ** 2 / push
        n = int(wrong.argmin())
        if wrong[n] > 0.2 * moved[n]:
            return None
        return float(both[n] / push[n]), float(self.LATE[n])


class Planner:
    AHEAD, STEP = 1.2, 0.04  # how far it plans, in seconds
    QUICKEST = 0.05  # shorter clicks than this can get lost
    PERCENT = 5.0  # what 1% progress is worth, next to the cost of losing the fish
    REACT = 0.08  # seconds until a dart of the fish is noticed and answered
    DART = (0.4, 1.0)  # how fast a dart to be ready for, at least and at most, in track widths per second
    SAFE = 0.3  # the same at least, for the moments it goes for something besides the fish
    FLEE, LOOK = 0.2, 0.04  # how fast the fish may take off right then, and how long until that's noticed
    TIGHT, UNEVEN = 0.02, 0.02  # how still the bar is held then: speed it can be off by, and how uneven clicks are
    CALM = 1.1  # every move of the fish starts fast and gets slower: this many seconds to a third
    PULL, BRAKE = 7.0, 0.8  # how quickly to go back to the fish, and how late to slow down for it
    plans = {}

    def __init__(self, accel=1.3, lag=0.03):
        self.start, self.lag = accel, lag
        self.calm = False  # hold the bar as still as possible
        self.may_flip = False  # some rods turn the controls around: holding goes left
        self.accel = accel
        self.fastest = 0.0  # how fast the fish has been lately, also in the reels before
        self.pace = Pace()
        self.reset()

    def reset(self):
        self.past, self.fishes, self.half = [], [], 0.2
        self.swims = []  # (when, how fast) of the last moment: when a reel slides away, the fish seems to race
        self.trail = []  # where the fish was in the last tenth of a second
        self.odd = 0  # readings of the fish in a row that can't be right
        self.changed = 0.0
        self.end = None  # the end the fish is at: True = right, False = left
        self.pause = self.QUICKEST
        self.v = 0.0  # how fast the bar moves
        self.v_fish = 0.0
        self.held, self.flipped, self.v_other, self.doubt, self.stuck = False, False, 0.0, 0.0, 0.0
        self.widest = 0.0
        self.pace.clear()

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
        clicked, self.held = down, bool(down)
        if self.flipped:
            down = 1 - down
        x = (bar[0] + bar[1]) / 2 / size
        self.half = (bar[1] - bar[0]) / 2 / size
        self.widest = max(self.widest, self.half)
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
            if self.may_flip and self.feel(x, before, due, a, dt):
                return self.see(bar, fish, size, when, clicked)
            self.v += a * dt
            self.v += (1 - np.exp(-dt / 0.06)) * (x - due) / dt
            if x < self.half + 0.004 and self.v < 0 or x > 0.996 - self.half and self.v > 0:
                self.v = 0.0  # against the end
            self.v = float(np.clip(self.v, -2.5, 2.5))
        self.past.append((when, x, down))
        self.past = [p for p in self.past if when - p[0] < 0.25]
        if fish is not None:
            self.follow(fish / size, when)
        # learn how quickly this bar speeds up
        if down in (0, 1) and self.pace.see(when, x, int(down), self.changed,
                                            self.half + 0.008 < x < 0.992 - self.half):
            learned = self.pace.result()
            if learned and 0.4 * self.start < learned[0] < 4 * self.start:
                self.accel, self.lag = learned[0], max(0.015, learned[1])

    def follow(self, fish, when):
        """Keep track of the fish and how fast it swims."""
        if self.fishes:
            was, before = self.fishes[-1]
            dt = max(0.001, when - was)
            if abs(fish - before - self.v_fish * dt) > 0.05 + 0.5 * dt:
                self.trail = []
                if self.odd < 2:
                    self.odd += 1  # it swims fast but doesn't jump, so this is most likely misread
                    return
            self.odd = 0
            change = min(1.6, max(-1.6, (fish - before) / dt)) - self.v_fish
            # believe a sudden dart right away, but smooth out the small errors of each picture
            self.v_fish += (1 - math.exp(-dt / (0.02 if abs(change) > 0.12 else 0.08))) * change
            # over a tenth of a second at least, since every picture is a bit off
            self.trail = [p for p in self.trail if when - p[0] < 0.16] + [(when, fish)]
            since = when - self.trail[0][0]
            if since > 0.09:
                self.swims.append((when, abs(fish - self.trail[0][1]) / since))
            self.fastest *= math.exp(-dt / 40)
            while self.swims and self.swims[0][0] < when - 0.6:  # the reel is still there, so that was real
                self.fastest = max(self.fastest, self.swims.pop(0)[1])
        self.fishes = [(when, fish)]

    def feel(self, x, before, due, a, dt):
        """Does the bar move the opposite way of what it should? True when that just became clear."""
        low, high = self.half, 1 - self.half
        other = min(high, max(low, before + self.v_other * dt - a * dt * dt / 2))
        self.v_other = float(np.clip(self.v_other - a * dt + (1 - np.exp(-dt / 0.06)) * (x - other) / dt, -2.5, 2.5))
        if x < low + 0.004 and self.v_other < 0 or x > high - 0.004 and self.v_other > 0:
            self.v_other = 0.0
        if abs(x - before) < 0.0015:
            # standing still: that only says something if it should have left the end long ago
            away = x < low + 0.06 and a > 0 or x > high - 0.06 and a < 0
            self.stuck = self.stuck + dt if away and dt < 0.2 else 0.0
            if self.stuck < 0.25:
                return False
            self.flip()
            return True
        self.stuck = 0.0
        if dt > 0.2 or low + 0.004 <= x < low + 0.03 or high - 0.03 < x <= high - 0.004:
            return False  # a gap, or it may be bouncing off the end: nothing to learn from
        # how badly each way fits, in steps of what a picture is off by anyway
        worse = np.clip(((x - due) ** 2 - (x - other) ** 2) / 0.003 ** 2, -4, 4)
        self.doubt = max(-4.0, self.doubt * np.exp(-dt / 0.5) + float(worse))
        if self.doubt < 9:
            return False
        self.flip()
        return True

    def flip(self):
        """The controls are the other way around from now on."""
        self.flipped = not self.flipped
        self.v, self.v_other, self.doubt, self.stuck = self.v_other, self.v, -4.0, 0.0
        self.past, self.end = [], None
        self.pace.clear()

    def steer(self, down, now, also=(), goals=None):
        """True to hold, False to let go. also = [(place, how far to each side)]: have this in the bar
        too, as much of it as fits in while the fish stays safe. goals = what the rod's minigame wants."""
        return self.push(down != self.flipped, now, also, goals) != self.flipped

    def push(self, down, now, also, goals):
        """The same, for controls that aren't turned around."""
        if not self.past or not self.fishes:
            return down
        half, a = self.half, self.accel if down else -self.accel
        delay = max(0.0, now - self.past[-1][0]) + self.lag
        x, v = self.past[-1][1] + self.v * delay + a * delay * delay / 2, self.v + a * delay
        if x < half and v < 0 or x > 1 - half and v > 0:
            v = 0.0  # already against the end: without this, pressing later looks just as good as now
        if goals and goals.busy(self.AHEAD):
            return self.plan(down, now, x, v, delay, goals)
        x = min(1 - half, max(half, x))
        # where the fish will be when this click arrives
        when, fish = self.fishes[-1]
        slower = math.exp(-(now - when + self.lag) / self.CALM)
        fish = min(1.0, max(0.0, fish + self.v_fish * self.CALM * (1 - slower)))
        swim = self.v_fish * slower
        lively = 1.1 * max([self.fastest] + [speed for _, speed in self.swims])
        dart = min(self.DART[1], max(self.DART[0], lively))
        aim, both = fish, None
        for place, wide in also:
            side = math.copysign(1.0, place - fish)
            need = side * (place - fish) + wide - half  # this far off the fish, all of it is in the bar
            most = half - self.gap(min(self.DART[1], max(self.SAFE, lively)))
            if need > 0 and most > max(0.0, need - 1.8 * wide):
                aim, both = fish + side * min(need + 0.01, most), (place, wide, most)
                break
        # at an end the bar just rests against the wall, no clicking needed
        least = 0.02 if self.end is not None else 0.12
        self.end = None
        for right, gap in ((True, 1 - half - aim), (False, aim - half)):
            lean = 0.75 if goals and goals.lean and right else 0.6
            if both and gap > 0:  # only if that's just as good for both
                wall, (place, wide, most) = 1 - half if right else half, both
                inside = [min(c + half, place + wide) - max(c - half, place - wide) for c in (wall, aim)]
                if abs(wall - fish) > most or inside[0] < inside[1] - 0.002:
                    continue
            if gap <= 0 or gap < lean * half and (lean > 0.6 or both or self.room(gap, dart) > least):
                self.end = right
                return self.click(down, right, now)
        off = aim - x
        want = swim + math.copysign(min(self.PULL * abs(off), math.sqrt(2 * self.BRAKE * self.accel * abs(off))), off)
        # with room to spare it can be a bit off, which takes fewer clicks
        self.calm = bool(both)
        loose = self.TIGHT if both else float(np.interp(self.room(abs(off), dart), (0.1, 0.5, 0.75), (0.05, 0.1, 0.28)))
        hold = v < want + loose if down else v < want - loose
        if both and hold == (aim > fish) and self.risky(math.copysign(1.0, aim - fish), x, v, fish, swim):
            hold = not hold
        return self.click(down, hold, now)

    def risky(self, side, x, v, fish, swim):
        """If the bar keeps pushing away from the fish (to that side) for one more look and the fish takes
        off the other way right now: is it out of the bar before the bar has turned around?"""
        flee = max(self.FLEE, -side * swim)
        out = side * v + flee
        far = side * (x - fish) + flee * self.lag + out * self.LOOK + self.accel * self.LOOK ** 2 / 2
        out += self.accel * self.LOOK
        return far + max(0.0, out) ** 2 / (2 * self.accel) > self.half - 0.004

    def room(self, off, dart):
        """If the fish is this far from the bar's middle and darts off to that side: how much of half
        the bar is left between it and the edge when the bar has caught up."""
        return (self.half - off - self.gap(dart)) / self.half

    def gap(self, dart):
        """How far the fish gets away from the bar when it darts off this fast."""
        return dart * (self.REACT + dart / (2 * self.accel))

    def plan(self, down, now, x, v, delay, goals):
        """The best way to hold and let go with everything the minigame wants."""
        fish, swim, accel, step = self.fishes[-1][1], self.v_fish, self.accel, self.STEP
        held, clicks = self.choices(down)
        n = held.shape[1]
        flips = held != np.c_[np.full(len(held), down), held[:, :-1]]
        if goals.apart:
            # clicks too soon after the last one, or after each other, aren't allowed
            first = goals.apart - (now - self.changed)
            gap = int(np.ceil(goals.apart / step))
            count = np.c_[np.zeros(len(held)), np.cumsum(flips, axis=1)]
            close = (count[:, gap:] - count[:, :-gap]).max(axis=1) > 1
            soon = flips[:, :max(0, min(n, int(np.ceil(first / step))))].any(axis=1)
            fine = ~(close | soon)
            held, clicks, flips = held[fine], clicks[fine], flips[fine]
        half = np.full(len(held), self.half)
        x, v = np.full(len(held), np.clip(x, self.half, 1 - self.half)), np.full(len(held), v)
        cost = (0.06 if goals.click else 0.3) * clicks.astype(float)
        cost += goals.lean * 0.02 * (~held).sum(axis=1)
        at = self.lag + step * np.arange(n)
        cover = [(p, worth, (at >= t0) & (at <= t1), t0) for p, worth, t0, t1 in goals.cover]
        dodge = [(p, wide, worth, (at >= t0) & (at <= t1)) for p, wide, worth, t0, t1 in goals.dodge]
        since = now - self.changed if down else 0.0
        run = np.full(len(held), since)
        for k in range(n):
            if goals.squeeze:
                every, most, worth, least = goals.squeeze
                rate = self.widest * (1 - least) / (every * most)
                half = np.clip(half + np.where(held[:, k], -rate, 2 * rate) * step, least * self.widest, self.widest)
                drops = np.minimum(np.floor(run / every), most)
                let_go = flips[:, k] & ~held[:, k]
                cost -= self.PERCENT * worth * drops * let_go
                run = np.where(held[:, k], run + step, 0.0)
                if k == n - 1:  # what's in there still counts, just not as much
                    cost -= 0.8 * self.PERCENT * worth * np.minimum(run / every, most)
            v = v + np.where(held[:, k], accel, -accel) * step
            x = x + v * step
            v = np.where((x < half) | (x > 1 - half), 0, v)
            x = x.clip(half, 1 - half)
            spot = min(1.0, max(0.0, fish + swim * min(0.3, k * step + delay)))
            off = abs(x - spot) / half
            cost += np.maximum(0, off - goals.inner) * 4 + (off > 0.95) * 2 + off * 0.1
            if goals.click:
                cost -= self.PERCENT * goals.click * (flips[:, k] & (off < 0.88))
            if goals.charge:
                level, rate, worth = goals.charge
                full = (level + rate * at[k]) % 2 if down else 0.0
                full = 2 - full if full > 1 else full  # it goes back down after 100%
                first = flips[:, k] & (flips[:, :k + 1].sum(axis=1) == 1)
                if down:
                    good = first & (off < 0.9) & (0.83 < full < 0.99)
                    cost -= self.PERCENT * worth * good
                    cost += self.PERCENT * 0.4 * worth * full * (first & ~good)
            for p, worth, when, _ in cover:
                if when[k]:
                    away = abs(x - p) / half
                    cost += self.PERCENT * worth / when.sum() * ((away > 0.9) + 0.3 * np.maximum(0, away - 0.9))
            for p, wide, worth, when in dodge:
                if when[k]:
                    inside = half + wide - abs(x - p)
                    cost += self.PERCENT * worth / when.sum() * ((inside > -0.005) + 0.3 * np.maximum(0, inside) / half)
        for p, worth, _, start in cover:
            if start > at[-1]:  # it's still far off, but don't be too far away to get there
                need = 2 * np.sqrt(np.maximum(0, abs(x - p) - 0.8 * half) / accel)
                cost += self.PERCENT * worth * np.minimum(1, np.maximum(0, need - (start - at[-1])))
        hold = bool(held[int(cost.argmin()), 0])
        if goals.apart and hold != down and now - self.changed < goals.apart:
            return down
        return self.click(down, hold, now)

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

    def click(self, down, hold, now):
        if hold != down:
            if now - self.changed < self.pause:
                return down
            self.changed = now
            # nobody taps perfectly evenly
            self.pause = self.QUICKEST + random.uniform(0, self.UNEVEN if self.calm else 0.05)
        return hold
