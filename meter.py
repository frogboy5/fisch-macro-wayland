"""Reads the power meter beside your character while a cast charges: a thin see-through column that
fills up with white, with a small green cap on top. Letting go when the fill reaches the cap is a
perfect cast. The meter can be on either side, any size, and move while it fills, because every
picture is read from scratch. The fill speed is different every cast, so it is measured live."""
import numpy as np

THIN, WIDE = 0.03, 0.13  # how wide the meter can be, compared to how tall it is


def runs(mask, least):
    """Every vertical run in mask of at least this many pixels: (column, top, bottom) arrays."""
    m = np.zeros((mask.shape[1], mask.shape[0] + 2), np.int8)
    m[:, 1:-1] = mask.T
    d = np.diff(m, axis=1)
    x, top = np.nonzero(d == 1)
    bottom = np.nonzero(d == -1)[1]
    ok = bottom - top >= least
    return x[ok], top[ok], bottom[ok]


def find_meters(arr, height):
    """[(x, bottom, cap, width, top)] of everything that looks like the meter. arr = picture as an
    array, height = height of the whole game window."""
    a = arr.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    low, high = np.minimum(np.minimum(r, g), b), np.maximum(np.maximum(r, g), b)
    white = (low > 150) & (high - low < 45)
    x, top, bottom = runs(white, max(4, round(0.008 * height)))
    if not len(x):
        return []
    # how wide the white is there, measured low down where text rarely covers it
    row = top + (bottom - top) * 3 // 4
    n = np.arange(white.shape[1])
    before = np.maximum.accumulate(np.where(white, -1, n), axis=1)[row, x]
    after = np.minimum.accumulate(np.where(white, len(n), n)[:, ::-1], axis=1)[:, ::-1][row, x]
    width = after - before - 1
    ok = ((width >= 2) & (width <= 0.045 * height) & (x == (before + after) // 2)
          & (bottom - top >= 0.8 * width))
    found = []
    for x, t, low_end, left, right in zip(*(v[ok].tolist() for v in (x, top, bottom, before + 1, after - 1))):
        width = right - left + 1
        # the sides are darker than the fill all the way along
        l, rr = max(0, left - 3), min(a.shape[1] - 1, right + 3)
        mid = high[t:low_end, x]
        if (np.mean(mid - low[t:low_end, l] > 35) < 0.7 or np.mean(mid - low[t:low_end, rr] > 35) < 0.7):
            continue
        # green cap straight above, as wide as the fill
        up = max(0, round(low_end - width / THIN))
        s = slice(max(0, left), right + 1)
        green = ((g > 60) & (g - r > 18) & (g - b > 25))[up:t + 1, s] if t > up else np.zeros((1, 1), bool)
        rows = np.nonzero(green.mean(axis=1) >= 0.6)[0]
        best = None
        for part in np.split(rows, np.nonzero(np.diff(rows) > 2)[0] + 1) if len(rows) else []:
            c0, cap = up + int(part[0]), up + int(part[-1]) + 1
            tall = low_end - cap
            if tall < 0.07 * height or not THIN < width / tall < WIDE or not 0.004 < (cap - c0) / tall < 0.13:
                continue
            # the cap ends where the meter does
            w = green.shape[1]
            row = (c0 + cap) // 2
            out = [q for q in (left - 2 - w // 3, right + 2 + w // 3) if 0 <= q < a.shape[1]]
            if any(g[row, q] > 60 and g[row, q] - r[row, q] > 18 and g[row, q] - b[row, q] > 25 for q in out):
                continue
            best = cap  # the lowest one that fits
        if best is not None:
            found.append(((left + right) / 2, low_end, best, width, max(best, t)))
    return found


def meter_clutter(arr, height):
    """How hard the meter would be to read in front of this: bright, white or green things beside
    the character, where the meter shows up. Lower is better."""
    a = arr[::4, ::4].astype(np.int16)
    x = abs(np.arange(a.shape[1]) - a.shape[1] / 2) * 4 / height
    a = a[round(0.1 * len(a)):round(0.85 * len(a)), (x > 0.1) & (x < 0.36)]
    low, high, g = a.min(axis=2), a.max(axis=2), a[..., 1]
    white = (low > 150) & (high - low < 45)
    green = (g > 60) & (g - a[..., 0] > 18) & (g - a[..., 2] > 25)
    return float(high.mean() / 255 + 3 * white.mean() + green.mean())


class CastMeter:
    WIDE_VIEW = (0.5, 0.12, 0.98)  # to each side of the middle, top, bottom (in window heights)

    def __init__(self):
        self.reset()

    def reset(self):
        self.at = None  # (x, bottom, cap, width) in window pixels, where it was last seen
        self.seen = 0.0
        self.missed = 0  # looks in a row without it
        self.samples = []
        self.speed = 0.0
        self.still = []  # things that look like a meter but never move: [x, level, since when]

    def region(self, r, now):
        """The part of the window to look at: (x, y, w, h) in window pixels."""
        w, h = r["width"], r["height"]
        if self.at and self.missed < 4:
            x, bottom, cap, width = self.at  # only around the meter, which is much faster
            tall, side = bottom - cap, round(0.05 * h)
            x0, x1 = max(0, round(x) - side), min(w, round(x) + side)
            y0, y1 = max(0, round(cap - 0.2 * tall)), min(h, round(bottom + 0.2 * tall))
        else:
            half, top, low = self.WIDE_VIEW
            x0, x1 = max(0, round(w / 2 - half * h)), min(w, round(w / 2 + half * h))
            y0, y1 = round(top * h), round(low * h)
        return x0, y0, x1 - x0, y1 - y0

    def read(self, arr, spot, height, now):
        """How full the meter is (0 to 1), or None if it isn't there. spot = region() of arr."""
        best = None
        # half the detail is enough to find it; the exact reading comes once it's found
        step = 2 if height > 900 and arr.shape[1] > 0.2 * height else 1
        for x, bottom, cap, width, top in find_meters(arr[::step, ::step], height / step):
            x, bottom, cap, width, top = (v * step for v in (x, bottom, cap, width, top))
            x, level = x + spot[0], (bottom - top) / (bottom - cap)
            bottom, cap = bottom + spot[1], cap + spot[1]
            same = next((s for s in self.still if abs(s[0] - x) < 6), None)
            if same is None:
                same = [x, level, now]
                self.still.append(same)
            if abs(level - same[1]) > 0.03:
                same[1:] = level, now
            if now - same[2] > 0.4:
                continue
            off = 0.0
            if self.at and now - self.seen < 0.4:  # it moves smoothly
                off = max(abs(x - self.at[0]), abs(bottom - self.at[1])) / height
                if off > 0.12:
                    continue
            if best is None or (off, cap - bottom) < best[0]:
                best = ((off, cap - bottom), level, (x, bottom, cap, width))
        if best is None:
            self.missed += 1
            return None
        self.at, self.seen, self.missed = best[2], now, 0
        return best[1]

    def add(self, level, when):
        self.samples.append((when, level))

    def full_at(self, aim=1.0):
        """When the fill will reach the cap, or None if it's falling or not known yet."""
        pts = [p for p in self.samples if p[0] > self.samples[-1][0] - 0.3] if self.samples else []
        pts = np.array(pts[-30:])
        if len(pts) < 4:
            return None
        t, y = pts[:, 0] - pts[-1, 0], pts[:, 1]
        # the middle slope of all pairs: text or a shadow over the meter spoils a few readings only
        i, j = np.triu_indices(len(t), 1)
        ok = t[j] - t[i] > 0.02
        if ok.sum() < 3:
            return None
        speed = float(np.median((y[j] - y[i])[ok] / (t[j] - t[i])[ok]))
        level = float(np.median(y - speed * t))
        good = abs(y - level - speed * t) < 0.05
        if speed < 0.3 or good.sum() < 4 or good.mean() < 0.6:
            return None
        self.speed = speed
        return float(pts[-1, 0] + (aim - level) / speed)


def flash_region(r, at):
    """Where to look after letting go: the meter pops up to 1.5 times its size for a moment."""
    x, bottom, cap, width = at
    h, tall = r["height"], bottom - cap
    x0, x1 = max(0, round(x - 0.05 * h)), min(r["width"], round(x + 0.05 * h))
    y0, y1 = max(0, round(cap - 0.45 * tall)), min(h, round(bottom + 0.45 * tall))
    return x0, y0, x1 - x0, y1 - y0


def flash(arr, spot, at, height):
    """After letting go: (how full the meter stopped, or None; True if it flashed green)."""
    x, bottom, cap, width = at
    c, w = round(x - spot[0]), max(1, round(width / 4))
    a = np.median(arr[:, max(0, c - w):c + w + 1].astype(np.int16), axis=1)
    r, g, b = a[:, 0], a[:, 1], a[:, 2]
    green = (g > 200) & (g - r > 25) & (g - b > 25)
    if green.sum() > 0.5 * (bottom - cap):
        return None, True
    near = [m for m in find_meters(arr, height) if abs(m[0] + spot[0] - x) < 0.02 * height]
    if not near:
        return None, False
    x, bottom, cap, width, top = max(near, key=lambda m: m[1] - m[2])
    return (bottom - top) / (bottom - cap), False
