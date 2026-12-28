#!/usr/bin/env python3
"""Reads your equipped rod and its enchants from the hotbar at the bottom of the game."""
import csv
import io
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher

import numpy as np
from PIL import Image, ImageChops, ImageOps

import macro

# How the text is separated from the background: brightest channel or average, and a cutoff.
PASSES = [("max", 135), ("max", 165), ("max", 200), ("avg", 120)]


def available():
    return shutil.which("tesseract") is not None


def letters(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def alike(a, b):
    if abs(len(a) - len(b)) > max(2, len(b) * 0.3):
        return 0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def hotbar():
    """Picture of the bottom middle of the Roblox window, or None if it isn't on screen."""
    macro.use_window()
    if macro.compositor() == "sway" and not (macro.sway_sober_node() or {}).get("visible"):
        return None
    r = macro.sober_rect()
    if not r:
        return None
    w, h = min(r["width"], r["height"]), int(r["height"] * 0.12)
    return macro.grab(f"{r['x'] + (r['width'] - w) // 2},{r['y'] + r['height'] - h} {w}x{h}")


def read_words(img, channel, cutoff):
    """[(text, left, top, right, bottom)] for every word tesseract finds."""
    if channel == "max":
        r, g, b = img.split()
        grey = ImageChops.lighter(ImageChops.lighter(r, g), b)
    else:
        grey = img.convert("L")
    grey = grey.resize((img.width * 4, img.height * 4), Image.Resampling.BICUBIC)
    grey = ImageOps.invert(grey.point(lambda v: 255 * (v > cutoff)))
    buf = io.BytesIO()
    grey.save(buf, "bmp")
    out = subprocess.run(["tesseract", "-", "-", "--psm", "11", "-l", "eng", "tsv"],
                         input=buf.getvalue(), capture_output=True, timeout=20,
                         env=os.environ | {"OMP_THREAD_LIMIT": "1"})
    words = []
    for row in csv.DictReader(io.StringIO(out.stdout.decode(errors="replace")),
                              delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        if len(letters(text)) > 1:
            x, y, w, h = (int(row[k]) // 4 for k in ("left", "top", "width", "height"))
            words.append((text, x, y, x + w, y + h))
    return words


def slots(words):
    """Group words into hotbar slots: words above each other or close together.
    [(words in reading order, box around them)]"""
    def together(a, b):
        height = min(a[4] - a[2], b[4] - b[2])
        across = max(a[1], b[1]) - min(a[3], b[3])  # gaps between the boxes, negative = overlap
        down = max(a[2], b[2]) - min(a[4], b[4])
        return (across < 0 and down < height * 0.9) or (down < 0 and across < height * 0.6)

    groups = []
    for word in words:
        touching = [g for g in groups if any(together(word, w) for w in g)]
        groups = [g for g in groups if g not in touching] + [sum(touching, []) + [word]]
    out = []
    for g in groups:
        lines = []
        for w in sorted(g, key=lambda w: w[2] + w[4]):
            if lines and (w[2] + w[4]) / 2 < lines[-1][-1][4]:
                lines[-1].append(w)
            else:
                lines.append([w])
        box = (min(w[1] for w in g), min(w[2] for w in g),
               max(w[3] for w in g), max(w[4] for w in g))
        out.append(([w[0] for line in lines for w in sorted(line, key=lambda w: w[1])], box))
    return out


class Matcher:
    def __init__(self, rods, enchants):
        self.rods = [(letters(r), r) for r in rods]
        self.enchants = {}
        self.sovereign = {e["name"] for e in enchants if e["group"].startswith("Sovereign")}
        self.kinds = {}
        for e in enchants:
            self.enchants[letters(e["name"])] = e["name"]
            self.kinds.setdefault(e["name"], set()).add(e["type"])

    def split_enchants(self, words, most=4):
        """Words -> (score, [enchant names]), or None if some word isn't part of an enchant."""
        if not words:
            return 0, []
        best = None
        for n in (1, 2) if most else ():
            if n > len(words):
                break
            text = letters("".join(words[:n]))
            sure, name = max((alike(text, key), name) for key, name in self.enchants.items())
            rest = self.split_enchants(words[n:], most - 1) if sure >= 0.75 else None
            if rest:
                # -1 so that one long name beats two short ones that fit almost as well
                score = sure * len(text) - 1 + rest[0]
                if not best or score > best[0]:
                    best = score, [name] + rest[1]
        return best

    def match(self, words):
        """Words of one slot -> (score, rod, [[enchant, type]]) or None."""
        best = None
        for i in range(len(words)):
            text = letters("".join(words[i:]))
            sure, rod = max((alike(text, key), rod) for key, rod in self.rods)
            # short names (Part, D.R.E.D.) have to match exactly, or noise looks like them
            if sure < (0.84 if len(text) > 5 else 1) or (best and sure * len(text) <= best[0]):
                continue
            names = self.split_enchants(words[:i])
            if names is None:
                continue
            best = (sure * len(text), rod, *names)
        if not best:
            return None
        score, rod, extra, names = best
        affixes = any(n in self.sovereign for n in names)  # these only come with a Sovereign one
        kinds = [[n, "Affix" if "Affix" in self.kinds[n] and (affixes or "" not in self.kinds[n])
                  else ""] for n in names]
        return score + extra, rod, kinds


def read_rod(img, matcher):
    """(rod, [[enchant, type]], box around the text) from a picture of the hotbar, or None."""
    with ThreadPoolExecutor(2) as pool:
        passes = list(pool.map(lambda p: read_words(img, *p), PASSES))
    best = None
    for words in passes:
        # the rod is the first slot that matches; text gets lost but never made up,
        # so the reading that explains the most text wins
        for slot, box in slots(words):
            m = matcher.match(slot)
            if m:
                if not best or m[0] > best[0]:
                    best = (*m, box)
                break
    return best[1:] if best else None


class Reader:
    """Reads the hotbar, but only does the slow part again when the rod's text changed."""

    def __init__(self, matcher):
        self.matcher = matcher
        self.result = self.box = self.text = self.size = None

    def look(self, img):
        """The bright pixels (the text) in the rod's slot."""
        l, t, r, b = self.box
        return np.asarray(img.crop((l - 2, t - 2, r + 2, b + 2))).max(axis=2) > 165

    def same(self, img):
        if self.box is None or img.size != self.size:
            return False
        now = self.look(img)
        return (now & self.text).sum() > 0.85 * max(1, (now | self.text).sum())

    def read(self, fresh=False):
        """(rod, enchants), or None when the hotbar can't be seen."""
        img = hotbar()
        if img is None:
            return None
        if fresh or not self.same(img):
            found = read_rod(img, self.matcher)
            if not found:
                self.box = None
                return None
            self.result, self.box, self.size = found[:2], found[2], img.size
            self.text = self.look(img)
        return self.result


if __name__ == "__main__":
    import json

    import wiki
    if not available():
        raise SystemExit("Needs tesseract: sudo pacman -S tesseract tesseract-data-eng")
    data = json.loads(wiki.INDEX.read_text())
    print(Reader(Matcher(data["rods"], data["enchants"])).read() or "Couldn't see a rod in the hotbar.")
