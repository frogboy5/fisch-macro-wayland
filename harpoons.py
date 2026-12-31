"""Halibut Harpoon: a blue circle (green with another skin) with a ! floats above the reel for a second. Then about a dozen harpoons
rain down around that spot within half a second, and each one that lands in your bar gives about 4%
progress, as long as the fish is in the bar too. This finds the circle, knows when and how far around it
they land, and reads from the progress bar what they gave."""
import numpy as np
from PIL import Image

ABOVE, WIDE = 0.072, 0.059  # how far the circle is above the middle of the track, and how wide (in track widths)
ICON = 0.033  # half as wide as the fish's picture, which can be in front of it
PROGRESS = (0.226, 0.775, 0.0765, 0.003)  # its left and right end, how far down, half its height (in track widths)
DOTS = 20  # the circle is compared at this size
ALIKE = 0.75  # how well it has to fit (1 = perfectly)


def badge():
    """How light the circle with its ! is (0 to 1), and which pixels belong to it."""
    y, x = (np.mgrid[:8 * DOTS, :8 * DOTS] + 0.5) / 4 / DOTS - 1
    far = np.hypot(x, y)
    look = np.where((np.hypot(x, y + 0.35) > 0.8) & (y > -0.2), 0.8, 1.0)  # darker at the bottom
    mark = (abs(x + 0.03) < 0.17 - 0.055 * (y + 0.7)) & (abs(y + 0.12) < 0.58) | (np.hypot(x + 0.03, y - 0.71) < 0.13)
    look[(far > 0.91) | mark] = 0.14
    shrink = lambda a: a.reshape(DOTS, 8, DOTS, 8).mean(axis=(1, 3))
    return shrink(look), shrink(far <= 1.0) > 0.97


LOOK, PART = badge()


def find_circle(picture, middle, fish=None, wide=None, color="blue"):
    """Where the circle is (x), or None. middle = row of the track's middle, fish = where the fish is,
    wide = how many pixels one track width is (some skins draw the track a bit bigger than the rest)."""
    x, alike = match(picture, middle, fish, wide or picture.width, color)
    return x if alike > ALIKE else None


def match(picture, middle, fish, wide, color):
    """The spot that looks most like the circle, and how much (0 to 1).
    It gets lighter and darker all the time, so what counts is the pattern: a dark ring around the color
    with a dark ! in it. That way it's also found in front of blue water."""
    zoom = WIDE * wide / DOTS
    top = middle - ABOVE * wide - (DOTS / 2 + 3) * zoom
    skip = max(0, -int(top // zoom))  # the picture may end above it
    size = round(picture.width / zoom), DOTS + 6 - skip
    a = np.asarray(picture.resize(size, Image.Resampling.BOX, (0, top + skip * zoom, picture.width, top + (DOTS + 6) * zoom)),
                   np.float32)
    r, g, b = a.transpose(2, 0, 1)
    if color == "green":
        tinted, a = (g - r > 0.3 * g + 10) & (g - b > 0.1 * g + 3), g
    else:
        tinted, a = b - np.maximum(r, g) > 0.3 * b + 15, b
    n = size[0] - DOTS + 1
    shown = np.ones(size[0], bool)
    if fish is not None:
        shown[max(0, round((fish - ICON * wide) / zoom)):max(0, round((fish + ICON * wide) / zoom))] = False
    best, spot = 0.0, None
    fill = PART & (LOOK > 0.7)
    for y in range(size[1] - DOTS + 1):
        see = np.lib.stride_tricks.sliding_window_view(a[y:y + DOTS], DOTS, axis=1).transpose(1, 0, 2)
        tint = np.lib.stride_tricks.sliding_window_view(tinted[y:y + DOTS], DOTS, axis=1).transpose(1, 0, 2)
        free = np.lib.stride_tricks.sliding_window_view(shown, DOTS)[:, None, :]
        # only look closer where enough of it has the color
        there = (fill & free).sum(axis=(1, 2))
        ok = np.nonzero(((tint & fill & free).sum(axis=(1, 2)) > 0.8 * there) & (there > 0.35 * fill.sum()))[0]
        if not len(ok):
            continue
        use = (PART & free[ok]).astype(np.float32)
        total = use.sum(axis=(1, 2))
        x, t = see[ok], LOOK
        mx, mt = (x * use).sum(axis=(1, 2)) / total, (t * use).sum(axis=(1, 2)) / total
        dx, dt = (x - mx[:, None, None]) * use, (t - mt[:, None, None]) * use
        fits = (dx * dt).sum(axis=(1, 2)) / np.sqrt((dx * dx).sum(axis=(1, 2)) * (dt * dt).sum(axis=(1, 2)) + 1e-6)
        k = int(fits.argmax())
        if fits[k] > best:
            best, spot = float(fits[k]), int(ok[k])
    return (0.0 if spot is None else (spot + DOTS / 2) * zoom), best


def progress(picture, middle, wide=None):
    """How full the progress bar under the reel is (0 to 1), or None if it can't be seen."""
    wide = wide or picture.width
    left, right = (picture.width / 2 + (v - 0.5) * wide for v in PROGRESS[:2])
    down, half = (v * wide for v in PROGRESS[2:])
    if middle + down + half > picture.height:
        return None
    row = picture.resize((275, 1), Image.Resampling.BOX, (left, middle + down - half, right, middle + down + half))
    a = np.asarray(row, np.int16)[0]
    r, g, b = a.T
    full = (b > 65) & (b - r > 30) & (b - g > 18)
    if (full | (a.max(axis=1) < 75)).mean() < 0.7:
        return None
    return float(np.nonzero(full)[0][-1] + 1) / 275 if full.any() else 0.0


class Harpoons:
    SPREAD = 0.06  # they land up to this far to each side of the circle, in track widths
    COMES, ENDS = 0.97, 1.5  # the first and the last one land this long after the circle showed up
    GOOD = 0.15  # how much extra progress counts as a hit

    def __init__(self, log=lambda msg: None):
        self.log = log
        self.hit = self.shown = 0
        self.filled = []  # (when, how full the progress bar was) in the last seconds
        self.counted = 0.0  # when the last ones were counted
        self.reset()

    def reset(self):
        self.x, self.seen, self.hidden = None, 0, False
        self.first = self.last = 0.0
        self.inside = []  # how much of the spot was in the bar, for every look while they came down

    def look(self, x, bar, fish, now, filled=None, size=None):
        """x = where the circle is in this picture, or None. filled = how full the progress bar is."""
        if filled is not None:
            self.filled = [f for f in self.filled if now - f[0] < 2.5] + [(now, filled)]
        if x is not None and (self.x is None or self.hidden or now - self.first > 1.25 and now - self.last > 0.3):
            self.finish()
            self.x, self.first = x, now
        if self.x is None:
            self.surprise(bar, now)
            return
        if x is not None and abs(x - self.x) < 0.1 * (bar[1] - bar[0]):
            self.x, self.last, self.seen = x, now, self.seen + 1
        since = now - self.first
        if not self.hidden and self.last - self.first < 0.3 and now - self.last > 0.15:
            self.x = None  # something looked like a circle for a moment
            self.seen = 0
        elif self.COMES <= since <= self.ENDS and fish is not None:
            wide = self.SPREAD * (size or 2.56 * (bar[1] - bar[0]))
            covered = min(bar[1], self.x + wide) - max(bar[0], self.x - wide)
            self.inside.append(max(0.0, covered / (2 * wide)) * (bar[0] <= fish <= bar[1]))
        elif since > self.ENDS + 0.25:
            self.finish()

    def surprise(self, bar, now):
        """The circle can be right behind the fish, where it can't be seen. Then the progress just jumps."""
        old = [p for t, p in self.filled if 0.3 < now - t < 0.5 and t > self.counted]
        if len(old) > 2 and self.filled[-1][1] - old[0] > 0.2 and old[0] > 0.05:
            self.x, self.first, self.hidden = sum(bar[:2]) / 2, now - 1.25, True

    def gave(self):
        """How much progress the harpoons gave on top of the usual, or None if that wasn't seen."""
        t, p = np.array(self.filled).T if self.filled else (np.zeros(0), np.zeros(0))
        t = t - self.first
        before, after = (t > 0.3) & (t <= self.COMES), t > self.COMES
        if before.sum() < 5 or after.sum() < 5:
            return None
        usual, start = np.polyfit(t[before], p[before], 1)
        k = int(np.argmax(p * after))
        return max(0.0, float(p[k] - start - min(0.3, max(0.0, usual)) * t[k]))

    def finish(self):
        """The harpoons are down: count them."""
        gave = self.gave() if self.x is not None else None
        if self.hidden and gave is not None or self.seen >= 2 and self.last - self.first >= 0.3 and self.inside:
            share = 1.0 if self.hidden else float(np.mean(self.inside))
            self.shown += 1
            self.hit += share > 0.5 if gave is None else gave > self.GOOD
            self.log(("harpoons behind the fish: " if self.hidden else
                      f"harpoons at x={self.x:.0f}: {share:.0%} of the spot was in the bar with the fish, ")
                     + ("progress not seen" if gave is None else f"they gave +{gave:.0%} progress"))
            self.counted = self.filled[-1][0] if self.filled else 0.0
        self.reset()

    def zone(self, now, size):
        """What to have in the bar besides the fish: [(where, how far to each side)] in track widths,
        from when the circle shows up until the last harpoon has landed."""
        if self.x is None or self.seen < 2 or now - self.first > self.ENDS:
            return []
        return [(self.x / size, self.SPREAD)]

    def target(self, bar, fish, now, size):
        """Where the middle of the bar should be when it's only steered by quick taps."""
        half = (bar[1] - bar[0]) / 2
        for place, wide in self.zone(now, size):
            off = place * size - fish
            fish += float(np.copysign(min(0.65 * half, max(0.0, abs(off) + wide * size - half)), off))
        return min(max(fish, half), size - half)  # the bar can't leave the track
