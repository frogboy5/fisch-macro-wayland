"""Halibut Harpoon: a blue circle with a ! floats above the reel for a second, then the harpoons
come down there. They only count if the fish and that spot are both inside your bar. This finds
the circle and picks where the bar goes."""
import numpy as np
from PIL import Image

ABOVE = 1.42  # the circle's middle is this far above the middle of the track (in track heights)
ROOM = 2.1  # how far above the middle of the track the picture has to reach
RADIUS = 0.45


def find_circle(picture, middle, tall):
    """Where the circle is (x), or None. middle = row of the track's middle."""
    zoom = tall / 14  # makes the circle about 13 pixels wide
    top, bottom = middle - ROOM * tall, middle - 0.72 * tall
    if top < 0:
        top = 0
    size = (round(picture.width / zoom), round((bottom - top) / zoom))
    a = np.asarray(picture.resize(size, Image.Resampling.BOX, (0, top, picture.width, bottom)), np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    blue = ((b > 120) & (b - r > 60) & (b - g > 60)).astype(np.float32)
    n = 9
    blue = np.pad(blue, n)
    y, x = np.mgrid[-n:n + 1, -n:n + 1]
    far = np.hypot(x, y)
    inside, around = far <= RADIUS * 14 - 0.8, (far > RADIUS * 14 + 1.2) & (far <= n)
    row = (middle - ABOVE * tall - top) / zoom
    best = (0.0, None)
    for cy in range(max(0, round(row) - 3), min(size[1], round(row) + 4)):
        strip = np.lib.stride_tricks.sliding_window_view(blue[cy:cy + 2 * n + 1], 2 * n + 1, axis=1)
        full = (strip * inside[:, None]).sum((0, 2)) / inside.sum()
        spill = (strip * around[:, None]).sum((0, 2)) / around.sum()
        # nearly all blue apart from the !, with nothing blue around it
        score = np.where((full > 0.55) & (spill < 0.3), full - spill, 0)
        i = int(score.argmax())
        if score[i] > best[0]:
            near = score[max(0, i - 2):i + 3]
            best = (float(score[i]), max(0, i - 2) + float((near * np.arange(len(near))).sum() / near.sum()))
    return (best[1] + 0.5) * zoom if best[0] > 0.45 else None


class Harpoons:
    LAND = 0.85  # the harpoons are still coming down this long after the circle is gone
    REACH = 0.92  # how much of the bar counts as inside, since it never sits perfectly still

    def __init__(self, log=lambda msg: None):
        self.log = log
        self.hit = self.shown = 0
        self.reset()

    def reset(self):
        self.x, self.seen = None, 0
        self.first = self.last = 0.0
        self.inside = []

    def look(self, x, bar, fish, now):
        """x = where the circle is in this picture, or None."""
        if x is not None:
            if self.x is None or abs(x - self.x) > 0.1 * (bar[1] - bar[0]):
                if self.seen >= 2 and now - self.last < 0.3:
                    return  # one odd picture
                self.finish()
                self.x, self.first = x, now
            self.x, self.last, self.seen = x, now, self.seen + 1
        elif self.x is not None:
            if self.seen < 2 or now - self.last > self.LAND:
                self.finish()
            elif now - self.last > 0.05 and fish is not None:
                self.inside.append(all(bar[0] <= p <= bar[1] for p in (self.x, fish)))

    def finish(self):
        # the "You just caught" message can look like a circle for a moment; real ones stay 1 s
        if self.seen >= 2 and self.last - self.first >= 0.5:
            share = float(np.mean(self.inside)) if self.inside else 0.0
            self.shown += 1
            self.hit += share > 0.5
            self.log(f"harpoons at x={self.x:.0f}: circle shown {self.last - self.first:.2f}s, "
                     f"fish and circle in the bar {share:.0%} of the time they came down")
        self.reset()

    def target(self, bar, fish, size):
        """Where the middle of the bar should be: between the fish and the circle if both fit in the
        bar, else on the fish."""
        half = (bar[1] - bar[0]) / 2
        aim = fish
        if self.seen >= 2 and abs(fish - self.x) <= 2 * self.REACH * half:
            aim = (fish + self.x) / 2
        return min(max(aim, half), size - half)  # the bar can't leave the track
