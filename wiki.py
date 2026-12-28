#!/usr/bin/env python3
"""Downloads rod pictures, rod stats, enchant colors and the game's font for the GUI.

Rod data and pictures: Official Fisch Wiki (fischipedia.org), CC BY-NC-SA 4.0.
Font: Source Sans 3 by Adobe, SIL Open Font License.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DATA = Path(__file__).with_name("wiki_data")
IMAGES = DATA / "rods"
FONTS = DATA / "fonts"
INDEX = DATA / "wiki.json"
ICON = DATA / "icon.png"
ICON_FILE = "File:Crew Icon Fisch.png"

SITE = "https://fischipedia.org/w/"
FONT_URL = "https://raw.githubusercontent.com/adobe-fonts/source-sans/release/TTF/"
FONT_FILES = ["SourceSans3-Bold.ttf", "SourceSans3-BoldIt.ttf",
              "SourceSans3-Semibold.ttf", "SourceSans3-SemiboldIt.ttf"]
STATS = ["lure", "luck", "control", "resilience", "max_weight", "line_dist", "level"]


def get(url, tries=4):
    req = urllib.request.Request(url, headers={"User-Agent": "fischro/1.0"})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or i == tries - 1:
                raise
        except OSError:
            if i == tries - 1:
                raise
        time.sleep(2 * (i + 1))


def api(**params):
    """Run a wiki query, following 'continue' until everything has arrived."""
    params |= {"action": "query", "format": "json", "formatversion": 2}
    more = {}
    while True:
        reply = json.loads(get(SITE + "api.php?" + urllib.parse.urlencode(params | more)))
        if "error" in reply:
            raise RuntimeError(reply["error"].get("info", "wiki error"))
        yield reply.get("query", {})
        more = reply.get("continue")
        if not more:
            return


def chunks(items, n=50):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def page_texts(titles):
    """Wikitext of each page that exists."""
    out = {}
    for part in chunks(titles):
        for q in api(prop="revisions", rvprop="content", rvslots="main", titles="|".join(part)):
            for page in q.get("pages", []):
                if page.get("revisions"):
                    out[page["title"]] = page["revisions"][0]["slots"]["main"]["content"]
    return out


def slug(name):
    """Enchant name -> the name the wiki's stylesheet uses for its color."""
    name = re.sub(r"[\s_]+", "-", name.strip().lower())
    return re.sub(r"-+", "-", re.sub(r"[^\w-]", "", name)).strip("-")


def file_name(rod):
    return re.sub(r"[^\w' -]", "_", rod) + ".png"


def parse_rod(name, text):
    start = text.find("{{RodInfobox")
    if start < 0:
        return None
    box = {}
    for line in text[start:].splitlines()[1:]:
        if line.startswith("}}"):
            break
        m = re.match(r"\s*\|\s*(\w+)\s*=\s*(.*)", line)
        if m:
            box[m[1]] = re.sub(r"<!--.*?-->", "", m[2]).strip()
    color = box.get("menu_color", "")
    return {
        "image": re.sub(r"^File:", "", box.get("image", "")) or f"{name}.png",
        "color": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#ffffff",
        "stats": {k: box[k] for k in STATS if box.get(k)},
    }


def parse_colors(css):
    colors = {}
    for m in re.finditer(r"\.enchantment-([\w-]+)\s*\{(.*?)\}", css, re.S):
        gradient = re.search(r"linear-gradient\(90deg,\s*(#\w+),\s*(#\w+)", m[2])
        fill = re.search(r"--enchant-color:\s*(#\w+)", m[2])
        stroke = re.search(r"--enchant-stroke-color:\s*(#\w+)", m[2])
        if gradient:
            colors[m[1]] = {"fill": [gradient[1], gradient[2]]}
        elif fill:
            colors[m[1]] = {"fill": [fill[1]]}
            if stroke:
                colors[m[1]]["stroke"] = stroke[1]
    return colors


def plain(text):
    """Wiki markup -> plain text."""
    text = re.sub(r"<!--.*?-->|<sup>.*?</sup>|<ref.*?</ref>|<[^>]+>|\[\[File:[^\]]*\]\]", "", text)

    def template(m):
        name, *args = [a.strip() for a in m[1].split("|")]
        named = dict(a.split("=", 1) for a in args if re.match(r"\w+=", a))
        words = [a for a in args if not re.match(r"\w+=", a)]
        return (words[0] if words else named.get("1", ""))
    for _ in range(4):
        text = re.sub(r"\{\{([^{}]*)\}\}", template, text)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]|]*)\]\]", r"\1", text)
    text = text.replace("&times;", "×").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", re.sub(r"'{2,}", "", text)).strip()


STAT_NAMES = {"luck": "luck", "lure speed": "lure", "control": "control",
              "resilience": "resilience", "max kg": "max_weight", "line distance": "line_dist",
              "progress speed": "progress", "fish weight": "fish_weight"}


def parse_bonus(line):
    """'+25% Luck' -> ('luck', '+25%'). None for anything that isn't a plain stat boost."""
    m = re.fullmatch(r"([+-]?)([\d.,]+|inf)(%?) (.+?)\.?", line)
    key = STAT_NAMES.get(m[4].lower()) if m else None
    if not key:
        return None
    unit = "" if key == "control" else m[3]  # control is never a percentage
    return key, (m[1] or "+") + m[2].replace(",", "") + unit


def enchant_slot(group, marker):
    """Which slot an enchant goes in: First, Second, Both (either one) or Sovereign (takes both)."""
    if group.startswith("Sovereign"):
        return "Sovereign"
    if "Primary" in marker and "Secondary" in marker:
        return "Both"
    if "Secondary" in marker or group.startswith("Cosmic"):
        return "Second"
    return "First"


def affix_slot(relic):
    """A Sovereign enchant can have one affix of each kind, set by the relic it comes from."""
    if re.search("Twisted|Crested|Reliquia", relic):
        return "Twisted affix"
    return "Quest affix" if re.search("Invincible|Song|Dune", relic) else "Limited affix"


def parse_enchants(text):
    """Every rod enchant on the Enchanting page:
    [{name, type, slot, group, effects: [text], bonus: [[stat, amount]]}]"""
    out, seen, group, skip = [], set(), "", False
    now, base = None, True
    for line in text.splitlines():
        if re.match(r"==+.*==+\s*$", line):
            skip, now = "Spear" in line or "Harpoon" in line, None
        if skip:
            continue
        cap = re.match(r"\|\+\s*(.*)", line)
        if cap:
            group = plain(cap[1])
        m = re.match(r"\|\s*\{\{Enchantment\|([^|{}]+)((?:\|[^{}]*)?)\}\}", line)
        if m:
            kind = "Affix" if "type=Affix" in m[2].replace(" ", "") else ""
            key = (m[1].strip(), kind)
            now, base = None, True
            if key not in seen:
                seen.add(key)
                now = {"name": key[0], "type": kind, "group": group, "effects": [], "bonus": [],
                       "slot": "Limited affix" if kind else enchant_slot(group, line[m.end():])}
                out.append(now)
            continue
        if line.startswith(("|-", "|}")):
            now = None
        if now is None:
            continue
        cell = re.match(r"\s*\|\s*(.*)", line)
        if cell:
            if now["effects"]:  # the next column holds tips, or the relic for affixes
                if now["type"]:
                    now["slot"] = affix_slot(cell[1])
                now = None
                continue
            line = cell[1]
        words = plain(line.lstrip("* "))
        if not words:
            continue
        now["effects"].append(words)
        if not line.lstrip().startswith("*"):
            # "Outside of rain:" is the normal case. Anything else only counts sometimes.
            base = words.startswith("Outside")
        elif base and not line.lstrip().startswith("**"):
            bonus = parse_bonus(words)
            if bonus:
                now["bonus"].append(list(bonus))
    return out


def get_icon():
    """The game's fish symbol, used as the program's icon."""
    page = next(api(prop="imageinfo", iiprop="url", titles=ICON_FILE))["pages"][0]
    data = get(page["imageinfo"][0]["url"])
    DATA.mkdir(exist_ok=True)
    tmp = ICON.with_suffix(f".{threading.get_ident()}")
    tmp.write_bytes(data)
    tmp.replace(ICON)


def download(progress=lambda text, done, total: None):
    """Fetch everything. Pictures already on disk are kept. Returns the rods without a picture."""
    IMAGES.mkdir(parents=True, exist_ok=True)
    FONTS.mkdir(parents=True, exist_ok=True)

    progress("Getting the game's font", 0, 0)
    for f in FONT_FILES:
        if not (FONTS / f).exists():
            (FONTS / f).write_bytes(get(FONT_URL + f))

    progress("Getting the list of rods", 0, 0)
    titles = [m["title"] for q in api(list="categorymembers", cmtitle="Category:Fishing_Rods",
                                      cmnamespace=0, cmlimit=500)
              for m in q["categorymembers"]]
    progress("Getting rod stats", 0, 0)
    texts = page_texts(titles)
    rods = {n: r for n in sorted(texts, key=str.lower) if (r := parse_rod(n, texts[n]))}

    progress("Getting enchants", 0, 0)
    pages = page_texts(["Enchanting", "Template:Enchantment/styles.css"])
    enchants = parse_enchants(pages["Enchanting"])
    colors = parse_colors(pages["Template:Enchantment/styles.css"])
    if not rods or not colors:
        raise RuntimeError("the wiki's layout changed, nothing usable was found")

    urls = {}
    wanted = {r["image"].replace("_", " ") for r in rods.values()}
    for part in chunks(sorted(wanted)):
        for q in api(prop="imageinfo", iiprop="url", iiurlwidth=320, redirects=1,
                     titles="|".join("File:" + i for i in part)):
            renamed = {r["to"]: r["from"] for r in q.get("redirects", [])}
            for page in q.get("pages", []):
                if page.get("imageinfo"):
                    info = page["imageinfo"][0]
                    title = renamed.get(page["title"], page["title"])
                    urls[title[5:]] = info.get("thumburl") or info["url"]

    missing = []

    def one(name):
        path = IMAGES / file_name(name)
        image = rods[name]["image"].replace("_", " ")
        url = urls.get(image) or urls.get(image[:1].upper() + image[1:])
        if path.exists():
            return
        if not url:
            missing.append(name)
            return
        try:
            data = get(url)
        except OSError:
            missing.append(name)
            return
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(path)

    with ThreadPoolExecutor(4) as pool:
        for i, _ in enumerate(pool.map(one, rods), 1):
            progress("Downloading rod pictures", i, len(rods))

    tmp = INDEX.with_suffix(".part")
    tmp.write_text(json.dumps({"rods": rods, "enchants": enchants, "colors": colors}, indent=1))
    tmp.replace(INDEX)
    return missing


if __name__ == "__main__":
    lost = download(lambda text, i, n: print(f"\r{text} {f'{i}/{n}' if n else ''}".ljust(60),
                                             end="", flush=True))
    print(f"\nDone. Saved in {DATA}")
    if lost:
        print("No picture on the wiki for:", ", ".join(sorted(lost)))
