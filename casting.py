"""Perfect casts: holds the button, watches the power meter and lets go exactly when it's at the top.

The meter shows up 0.15 seconds after pressing and starts to fill right away. It's found by its green
cap in the first picture it's in, so it can already let go perfectly the first time it's full. If that
goes wrong, the fill comes back up again and again for as long as you hold."""
import time

from meter import PERFECT, Bounce, Finder, Meter, Timing, spot


class Caster:
    LONGEST = 7.0  # never hold longer than this, in seconds
    SEARCH = 2.8  # give up if there's no meter anywhere after this long
    SHOWS = 0.6  # the meter shows up at most this long after the click
    USUAL = 0.22  # and usually before this
    AROUND = (0.5, 0.1, 0.99)  # where to search: to each side of the middle, top, bottom (in window heights)
    SIZES = (0.25, 0.62)  # how tall the meter should be to read it well, as parts of the window height

    def __init__(self, picture, window, log=lambda msg: None, saved=None, lead=None, resize=None,
                 stop=lambda: False, clock=time.time, sleep=time.sleep):
        """picture((x, y, w, h)) = that part of the game window as an array or None, window() = its size.
        saved = what learned() returned last time, lead = the usual delay until letting go arrives.
        resize(how tall) = called if the meter is too small or too big, True if it changed the camera.
        stop() = asked while there's no meter: True if the cast has to end right now."""
        self.picture, self.window, self.log, self.stop = picture, window, log, stop
        self.resize, self.clock, self.sleep = resize, clock, sleep
        saved = saved or {}
        delay = (lead, 0.012) if lead is not None else saved.get("delay", (0.045, 0.02))
        self.timing = Timing(delay, saved.get("rest", (0.01, 0.012)))
        self.place = saved.get("place")  # where the meter was, and the size of the window then
        self.seen = self.perfect = 0  # casts with a clear result, and how many of those were perfect
        self.said = ""
        self.meter = self.bounce = None
        self.let_go = 0.0
        self.pace = 0.02  # how long one look takes

    def learned(self):
        """What to keep for the next time."""
        (delay, a), (rest, b) = self.timing.known()
        return {"delay": [delay, max(0.008, a)], "rest": [rest, max(0.012, b)], "place": self.place}

    def look(self, spot):
        """(picture, when it was taken)."""
        before = self.clock()
        arr = self.picture(spot)
        after = self.clock()
        self.pace += 0.2 * (after - before - self.pace)
        return arr, (before + after) / 2

    def search_area(self, wide, high):
        side, top, low = self.AROUND
        x0, x1 = max(0, round(wide / 2 - side * high)), min(wide, round(wide / 2 + side * high))
        return x0, round(top * high), x1 - x0, round((low - top) * high)

    def hold(self, start):
        """The button went down at start. Comes back at the moment to let go: True if the meter is at
        the top then, False if there's no meter to go by."""
        wide, high = self.window()
        self.meter, self.bounce = None, Bounce()
        near = self.place[:4] if self.place and self.place[4:] == [wide, high] else None
        finder, search_from, seen, moves_by = Finder(), start, 0.0, 0.0
        while True:
            now = self.clock()
            if now - start > self.LONGEST:
                self.log("perfect cast: it took too long, letting go")
                return False
            if self.meter is None:
                if now - start > self.SHOWS and self.stop():
                    return False
                if now - search_from > self.SEARCH:
                    self.log("perfect cast: no meter found")
                    self.place = None
                    return False
                # first where it was last time, since a small picture is quicker
                close = near and now - start < self.USUAL
                part = self.around(near, wide, high) if close else self.search_area(wide, high)
                arr, when = self.look(part)
                if arr is None:
                    continue
                found = spot(arr, high, [near[i] - part[i // 2] for i in range(4)] if close else None)
                capped = bool(found)
                if not found and now - search_from > 1.0:  # maybe the cap can't be seen: go by how it moves
                    found = finder.look(arr, when, high)
                    capped = found and found[4]
                    found = found and (found[0] - 1, found[1] + 1, *found[2:])  # with the dark lines
                if not found:
                    continue
                left, right, top, bottom = found[:4]
                if close:  # then its lower edge is known better than it can be seen in one picture
                    grow = (left + right + 2 * part[0] - wide) / (near[0] + near[1] - wide)
                    bottom = high / 2 + (near[3] - high / 2) * (grow if 0.9 < grow < 1.1 else 1.0) - part[1]
                self.meter = Meter(left + part[0], right + part[0], top + part[1], bottom + part[1], capped,
                                   (wide / 2, high / 2))
                tall = self.meter.tall / high
                self.log(f"cast meter found after {when - start:.2f}s at x {(left + right) / 2 + part[0]:.0f}, "
                         f"{tall:.0%} of the window tall")
                self.bounce, seen, moves_by = Bounce(), when, when + 0.4
                if not self.good_size(tall) and self.resize(tall):
                    self.meter, finder, search_from, near = None, Finder(), self.clock(), None
                    continue
            else:
                part = self.meter.region(wide, high)
                arr, when = self.look(part)
            level = None if arr is None else self.meter.read(arr, part)
            if level is None:
                seen = when if self.meter.cap else seen
                lost = when - seen > 0.12 or when > moves_by and not self.bounce.turns
            else:
                seen = when
                self.bounce.add(when, level)
                # the meter never stands still, and doesn't rest at the top
                lost = when > moves_by and not self.bounce.turns or any(not -0.08 < v < 0.3 for v in self.bounce.rests())
            if lost:
                self.log("cast meter: lost it, looking again")
                self.meter, finder, search_from = None, Finder(), self.clock()
            elif when - seen < 0.1 and self.ready():
                self.place = [*self.meter.first, wide, high]
                return True

    @staticmethod
    def around(place, wide, high):
        """The part of the window around this place, with room for a meter that's a bit off."""
        left, right, top, bottom = place
        side, up = 0.13 * (bottom - top) + 6, 0.12 * (bottom - top) + 6
        x0, x1 = max(0, round(left - side)), min(wide, round(right + side))
        y0, y1 = max(0, round(top - up)), min(high, round(bottom + up))
        return x0, y0, x1 - x0, y1 - y0

    def good_size(self, tall):
        return self.resize is None or self.SIZES[0] <= tall <= self.SIZES[1]

    def ready(self):
        """Wait for the right moment if it comes before the next look. True = let go now."""
        bounce = self.bounce
        if not bounce.follow():
            return False
        times = len(bounce.rests())  # how often it has been at the top already
        self.let_go, chance = self.timing.best(bounce)
        if not times and (not self.meter.capped or bounce.span < 0.4 or chance < 0.5):
            return False  # too little to go by, the next time will be much surer
        wait = self.let_go - self.clock()
        if wait < -0.15 * (1 - PERFECT) / bounce.speed or wait > 1.6 * self.pace + 0.004:
            return False
        self.sleep(max(0.0, wait))
        self.said = (f"perfect cast: let go at {bounce.seen[-1][1]:.2f}, {bounce.speed:.2f} meters/s, "
                     f"{times} times at the top before, {chance:.0%} sure")
        return True

    def check(self, let_go):
        """See where the meter stopped after letting go (it flashes green for a perfect), and learn from
        that. True, False, or None if that can't be seen."""
        self.log(self.said)
        wide, high = self.window()
        # letting go makes it jump to 1.5 times its size, and then it flashes
        now = self.meter
        x, y, w, h = (now.left + now.right) / 2, (now.top + now.bottom) / 2, now.right - now.left, now.tall
        side = 0.75 * (w - 2) + 1  # the dark lines don't get wider
        big = Meter(x - side, x + side, y - 0.75 * h, y + 0.75 * h, True, (wide / 2, high / 2))
        levels, stood, flash, last = [], [], False, self.bounce.seen[-1][1]
        while self.clock() - let_go < 0.45:
            part = now.region(wide, high, popped=True)
            arr, when = self.look(part)
            if arr is None:
                continue
            level = big.read(arr, part, lit=True)
            if big.tracked and big.settled and level is not None and level > last - 0.12:
                stood.append(level)
                flash = flash or big.flashes(arr, part)
                if flash and len(stood) > 3 or len(stood) > 14:
                    break
            else:
                level = None if stood else now.read(arr, part)
            levels.append((when - let_go, level))
        level = sorted(stood)[len(stood) // 2] if len(stood) >= 3 else None
        perfect = True if flash else None if level is None else False
        self.timing.learn(self.bounce, let_go, levels, perfect, bool(stood))
        self.seen += perfect is not None
        self.perfect += perfect is True
        shown = " ".join(f"{t:.2f}:{'-' if v is None else f'{v:.2f}'}" for t, v in levels[:14])
        self.log(f"cast result: {'PERFECT' if perfect else 'not perfect' if perfect is False else 'not seen'}, "
                 f"stopped at {'?' if level is None else f'{level:.2f}'}, letting go takes {self.timing.known()[0][0]:.3f}s ({shown})")
        return perfect
