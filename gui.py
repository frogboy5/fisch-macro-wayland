#!/usr/bin/env python3
"""Fischro's window: pick a rod, set its enchants and options, press Start."""
import json
import os
import re
import shutil
import signal
import sys
import threading
from html import escape
from pathlib import Path

from PIL import Image
from PySide6.QtCore import (QAbstractListModel, QLocale, QModelIndex, QPointF, QProcess, QRectF,
                            QSize, QSocketNotifier, QSortFilterProxyModel, Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QDoubleValidator, QFont, QFontDatabase, QFontMetricsF, QIcon,
                           QImage, QIntValidator, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QShortcut, QTransform)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                               QColorDialog, QFormLayout, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListView, QMainWindow, QMessageBox,
                               QPushButton, QScrollArea, QSlider, QStyle, QStyledItemDelegate,
                               QStyleOptionButton, QVBoxLayout, QWidget)

import hotkey
import macro
import minigames
import rodreader
import skins
import wiki

HERE = Path(__file__).resolve().parent
CONFIGS = HERE / "configs"
CURRENT = CONFIGS / ".current"
SETTINGS = CONFIGS / ".settings"
DISCORD = "https://discord.gg/wY25T8hz2F"
WINDOW_SIZES = ("1280x720", "1600x900", "1920x1080")
UNSET = "Unset Rod"  # shown while you have no rods: the macro with its default options
FAMILY = "Source Sans 3"

# Rods whose ability the macro supports: their mode is always on, and only for them.
ROD_MODES = {"Pinion's Aria": "--pinion", "Jinglestar Rod": "--jingle"}
# Options that only do something for one rod are only shown for that rod.
ONLY_FOR = {"pinion_lead": "Pinion's Aria", "pinion_gain": "Pinion's Aria",
            "pinion_accel": "Pinion's Aria", "bell_level": "Jinglestar Rod",
            "no_harpoons": "Halibut Harpoon",
            "lullaby_lag": "Lullaby", "lullaby_accel": "Lullaby",
            "requiem_gap": "Requiem", "no_minigame": minigames.RODS, "special_key": minigames.KEYS}
# What the numbers mean, for options that aren't in seconds or degrees.
UNITS = {"zoom": "scroll steps", "gain": "×", "pinion_gain": "×",
         "fish_tolerance": "0-255", "bell_level": "loudness",
         "pinion_accel": "widths/s²", "lullaby_accel": "widths/s²"}
# Options that are the same for every rod, so auto-detecting another rod doesn't change them.
SHARED = {"no_cast", "special_key"}
HIDDEN = {"help", "command", "name", "mute", "source", "seconds", "jingle", "pinion",
          "auto_area", "record", "rod", "sensitivity", "scroll_speed", "window_size",
          "close_roblox"}

RED, TEXT, DIM, GOLD = "#ff5a5a", "#f2f2f5", "#9a9aa8", "#ffd76a"
DEFAULT_COLORS = {"accent": "#90eeb4", "background": "#08080d"}


def fits(option, rod):
    """Does this option do something for this rod?"""
    only = ONLY_FOR.get(option, rod)
    return only == rod if isinstance(only, str) else rod in only


def load_settings():
    try:
        saved = json.loads(SETTINGS.read_text())
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def window_settings():
    """Settings of the game window, with anything unusable replaced by the default."""
    saved = load_settings()

    def number(key, default):
        value = saved.get(key)
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        return min(3.0, max(0.05, value)) if ok else default
    size = saved.get("window_size")
    return {"sensitivity": number("sensitivity", macro.SENSITIVITY), "scroll": number("scroll", 1.0),
            "size": size if size in WINDOW_SIZES else None, "mute": saved.get("window_mute") is True}


def save_settings(**changes):
    CONFIGS.mkdir(exist_ok=True)
    SETTINGS.write_text(json.dumps(load_settings() | changes))


class Theme:
    """The two colors from the settings, and the shades made from them."""

    def __init__(self):
        self.colors = DEFAULT_COLORS | {k: v for k, v in load_settings().items()
                                        if k in DEFAULT_COLORS and QColor(v).isValid()}

    def set(self, key, color):
        color = QColor(color)
        if key == "background" and color.lightnessF() > 0.2:  # the text is light, so stay dark
            color = QColor.fromHslF(max(0, color.hslHueF()), color.hslSaturationF(), 0.2)
        self.colors[key] = color.name()
        save_settings(**self.colors)

    def mix(self, amount, other=TEXT):
        """The background with some of another color in it."""
        a, b = QColor(self.colors["background"]), QColor(other)
        return QColor(*(round(x + (y - x) * amount) for x, y in
                        zip(a.getRgb()[:3], b.getRgb()[:3]))).name()

    def style(self):
        accent = self.colors["accent"]
        return make_style(accent, self.colors["background"], self.mix(0.04), self.mix(0.16),
                          self.mix(0.06, accent), self.mix(0.16, accent))


def make_style(ACCENT, BACK, FIELD, LINE, BUTTON, HOVER):
    return f"""
* {{ font-family: "{FAMILY}"; font-size: 16px; font-weight: 600; color: {TEXT}; }}
QMainWindow, QDialog, QScrollArea, #panel, #inner {{ background: {BACK}; border: none; }}
#title {{ font-size: 32px; font-weight: 700; font-style: italic; }}
#rod {{ font-size: 24px; font-weight: 700; font-style: italic; }}
#head {{ color: {ACCENT}; font-size: 17px; font-weight: 700; font-style: italic; padding-top: 10px; }}
#dim, #status {{ color: {DIM}; font-style: italic; }}
QListView {{ background: {BACK}; border: none; outline: none; }}
QLineEdit, QComboBox {{ background: {FIELD}; border: 1px solid {LINE}; padding: 5px 8px; }}
QComboBox {{ combobox-popup: 0; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: {FIELD}; border: 1px solid {LINE};
    selection-background-color: {LINE}; }}
QPushButton {{ background: {BUTTON}; border: 1px solid {ACCENT}; color: {ACCENT}; padding: 7px 16px;
    font-style: italic; font-weight: 700; }}
QPushButton:hover {{ background: {HOVER}; }}
QPushButton:disabled {{ border-color: #33333f; color: #55555f; background: {BACK}; }}
QPushButton#plain {{ background: {FIELD}; border-color: #3a3a4a; color: {TEXT}; }}
QPushButton#plain:hover {{ background: {LINE}; }}
QPushButton#plain:disabled {{ color: #55555f; }}
QPushButton#stop, QPushButton#isolate:checked {{ background: #1a0c0e; border-color: {RED};
    color: {RED}; }}
QPushButton#isolate:checked:disabled {{ border-color: #7a3034; color: #a04a4e; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; }}
QSlider::handle:horizontal {{ width: 14px; margin: -6px 0; background: {ACCENT}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #4a4a5c; background: {FIELD}; }}
QCheckBox::indicator:hover {{ border-color: #8a8a9c; }}
QToolTip {{ background: {FIELD}; border: 1px solid #3a3a4a; color: {TEXT}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #33333f; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: none; height: 0; }}
"""


def game_font(px, italic=True, weight=QFont.Weight.Bold):
    f = QFont(FAMILY)
    f.setPixelSize(px)
    f.setWeight(weight)
    f.setItalic(italic)
    return f


def options():
    """The macro's own options, by group, so new ones show up here by themselves."""
    groups = []
    for g in macro.build_parser()._action_groups:
        acts = [a for a in g._group_actions if a.dest not in HIDDEN and a.option_strings]
        if acts:
            groups.append((g.title, acts))
    return groups


def pretty_number(value):
    """Wiki number -> short text (inf, 2,000,000, 0.05)."""
    try:
        n = float(value.replace(",", ""))
    except ValueError:
        return value
    if abs(n) >= 1e15:
        return "-inf" if n < 0 else "inf"
    return f"{n:,.4f}".rstrip("0").rstrip(".")


def readable(color):
    """Very dark rod colors are lightened so the name can be read."""
    c = QColor(color)
    return c if c.lightnessF() > 0.45 else \
        QColor.fromHslF(max(0, c.hslHueF()), c.hslSaturationF(), 0.6)


def add_up(bonuses):
    """Total of ['+25%', '+10%'] -> '+35%'. Percent and flat amounts are kept apart."""
    totals = {"%": 0.0, "": 0.0}
    for b in bonuses:
        totals["%" if b.endswith("%") else ""] += float(b.rstrip("%"))
    return " ".join(("+" if n > 0 else "") + pretty_number(str(n)) + unit
                    for unit, n in totals.items() if round(n, 6))


def stat_line(stats, bonus):
    """[(label, value, what the enchants add)]"""
    parts = [("Lure", "lure", "%"), ("Luck", "luck", "%"), ("Control", "control", ""),
             ("Resilience", "resilience", "%"), ("Max", "max_weight", "kg"),
             ("Line", "line_dist", "m"), ("Progress", "progress", ""),
             ("Fish weight", "fish_weight", "")]
    out = []
    for label, key, unit in parts:
        value = pretty_number(stats[key]) + unit if key in stats else ""
        extra = "" if value.startswith("inf") else add_up(bonus.get(key, []))
        if value or extra:
            out.append((label, value, f"({extra})" if extra and value else extra))
    return out


class Check(QCheckBox):
    """A checkbox with a real check mark (the dark style would otherwise draw none)."""

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isChecked():
            return
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        box = QRectF(self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, opt, self))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(TEXT if self.isEnabled() else DIM), 2.4, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline([box.topLeft() + QPointF(box.width() * x, box.height() * y)
                        for x, y in ((0.24, 0.52), (0.43, 0.72), (0.77, 0.28))])
        p.end()


SLOTS = ["First", "Second", "Twisted affix", "Quest affix", "Limited affix"]


class Wiki:
    def __init__(self):
        self.rods, self.enchants, self.colors = {}, [], {}
        self.pictures = {}

    def load(self):
        for f in wiki.FONTS.glob("*.ttf"):
            QFontDatabase.addApplicationFont(str(f))
        if not wiki.INDEX.exists():
            return False
        try:
            d = json.loads(wiki.INDEX.read_text())
            self.rods, self.enchants, self.colors = d["rods"], d["enchants"], d["colors"]
        except (ValueError, KeyError):
            return False
        if not all("slot" in e for e in self.enchants):
            return False  # saved by an older version
        self.by_name = {(e["name"], e["type"]): e for e in self.enchants}
        self.pictures.clear()
        return True

    def picture(self, rod, w, h, ratio):
        """The rod's picture with its empty edges cut off, fitted into w x h."""
        key = (rod, w, h, ratio)
        if key not in self.pictures:
            pix = QPixmap()
            try:
                with Image.open(wiki.IMAGES / wiki.file_name(rod)) as im:
                    im = im.convert("RGBA")
                im = im.crop(im.getchannel("A").point(lambda a: 255 * (a > 12)).getbbox())
                im.thumbnail((int(w * ratio), int(h * ratio)), Image.Resampling.LANCZOS)
                pix = QPixmap.fromImage(QImage(im.tobytes(), im.width, im.height, im.width * 4,
                                               QImage.Format.Format_RGBA8888))
                pix.setDevicePixelRatio(ratio)
            except OSError:
                pass
            self.pictures[key] = pix
        return self.pictures[key]

    def arrange(self, enchants):
        """Put enchants in the slots the game allows. One [name, type] or None per slot in SLOTS."""
        out = [None] * len(SLOTS)
        known = [(list(e), self.by_name[tuple(e)]["slot"]) for e in enchants
                 if tuple(e) in self.by_name]
        sovereign = [e for e, slot in known if slot == "Sovereign"]
        if sovereign:  # takes both slots, and only it can have affixes
            out[0] = sovereign[0]
            for e, slot in known:
                if slot in SLOTS[2:]:
                    out[SLOTS.index(slot)] = out[SLOTS.index(slot)] or e
            return out
        for e, slot in known:
            if slot in SLOTS[:2]:
                out[SLOTS.index(slot)] = out[SLOTS.index(slot)] or e
        for e, slot in known:
            if slot == "Both" and e not in out and None in out[:2]:
                out[out.index(None)] = e
        return out

    def bonus(self, enchants):
        """Everything these enchants add, by stat: {'luck': ['+25%', ...]}"""
        out = {}
        for e in enchants:
            for stat, amount in self.by_name.get(tuple(e), {}).get("bonus", []):
                out.setdefault(stat, []).append(amount)
        return out

    def color(self, name, kind):
        return self.colors.get(wiki.slug(f"{name} {kind}")) or self.colors.get(wiki.slug(name)) \
            or {"fill": [TEXT]}


def draw_enchant(p, x, baseline, text, font, color):
    """Enchant text in its in-game color, gradient or outline. Returns where it ends."""
    width = QFontMetricsF(font).horizontalAdvance(text)
    path = QPainterPath()
    path.addText(QPointF(x, baseline), font, text)
    if "stroke" in color:
        pen = QPen(QColor(color["stroke"]), 2.6)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.strokePath(path, pen)
    fill = QBrush(QColor(color["fill"][0]))
    if len(color["fill"]) > 1:
        grad = QLinearGradient(x, 0, x + width, 0)
        grad.setColorAt(0, QColor(color["fill"][0]))
        grad.setColorAt(1, QColor(color["fill"][1]))
        fill = QBrush(grad)
    p.fillPath(path, fill)
    return x + width


class Config:
    """One config file: the rods you added, their enchants and changed options."""

    def __init__(self, name):
        self.name = name
        self.path = CONFIGS / f"{name}.json"
        self.data = {"selected": "", "rods": {}}
        if self.path.exists():
            self.data |= json.loads(self.path.read_text())
        if "all_rods" not in self.data:  # these used to be saved for each rod
            self.data["all_rods"] = {k: v for rod in self.data["rods"].values()
                                     for k, v in rod.get("options", {}).items() if k in SHARED}

    def save(self):
        CONFIGS.mkdir(exist_ok=True)
        tmp = self.path.with_suffix(".part")
        tmp.write_text(json.dumps(self.data, indent=2))
        tmp.replace(self.path)

    def rod(self, name):
        return self.data["rods"].get(name, {})

    def change(self, name, key, value):
        rod = self.data["rods"].setdefault(name, {})
        if value:
            rod[key] = value
        else:
            rod.pop(key, None)
        self.save()

    def share(self, key, value):
        """Change an option that's the same for every rod."""
        shared = {k: v for k, v in self.data.get("all_rods", {}).items() if k != key}
        self.data["all_rods"] = shared | ({key: value} if value is not None else {})
        self.save()

    def add(self, names):
        for name in names:
            self.data["rods"].setdefault(name, {})
        self.save()

    def remove(self, name):
        self.data["rods"].pop(name, None)
        self.save()


class EnchantItem(QStyledItemDelegate):
    """Shows enchants in a dropdown in their in-game colors."""

    def __init__(self, win, parent):
        super().__init__(parent)
        self.win = win

    def sizeHint(self, option, index):
        return QSize(180, 30)

    def paint(self, p, opt, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        over = opt.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
        p.fillRect(opt.rect, QColor(self.win.theme.mix(0.16 if over else 0.04)))
        enchant = index.data(Qt.ItemDataRole.UserRole)
        color = self.win.wiki.color(*enchant) if enchant else {"fill": [DIM]}
        draw_enchant(p, opt.rect.left() + 10, opt.rect.top() + 21, index.data(),
                     game_font(17), color)
        p.restore()


class RodModel(QAbstractListModel):
    def __init__(self, data):
        super().__init__()
        self.wiki, self.names = data, []

    def reload(self):
        self.beginResetModel()
        self.names = [UNSET, *self.wiki.rods] if self.wiki.rods else []
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.names)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.names[index.row()]


class RodFilter(QSortFilterProxyModel):
    """Search, within the rods you added (or the ones you haven't)."""

    def __init__(self, win, added=True):
        super().__init__()
        self.win, self.text, self.added = win, "", added
        self.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.sort(0)

    def filterAcceptsRow(self, row, parent):
        name = self.sourceModel().names[row]
        if name == UNSET:
            return self.added and not self.win.has_rods()
        return self.text in name.lower() and (name in self.win.config.data["rods"]) == self.added


class RodCard(QStyledItemDelegate):
    def __init__(self, win, parent=None):
        super().__init__(parent or win)
        self.win = win

    def sizeHint(self, option, index):
        return QSize(560, 118)

    def paint(self, p, opt, index):
        name = index.data()
        rod = self.win.wiki.rods.get(name, {"color": DIM, "stats": {}})
        saved = {} if name == UNSET else self.win.config.data["rods"].get(name)
        picked = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        accent = QColor(rod["color"])
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(opt.rect).adjusted(1, 4, -9, -4)
        p.setClipRect(opt.rect)

        glow = QLinearGradient(box.topLeft(), box.topRight())
        tint = QColor(accent)
        tint.setAlpha(50 if picked else 34 if hover else 20)
        glow.setColorAt(0, tint)
        glow.setColorAt(0.6, QColor(0, 0, 0, 0))
        p.fillRect(box, QColor(self.win.theme.mix(0.03)))
        p.fillRect(box, glow)
        edge = QColor(self.win.theme.colors["accent"]) if picked else QColor(accent)
        edge.setAlpha(255 if picked else 130 if hover else 70)
        p.setPen(QPen(edge, 1.5 if picked else 1))
        p.drawRect(box)

        frame = QRectF(box.left() + 9, box.top() + 11, 88, 88)
        p.fillRect(frame, QColor(0, 0, 0, 130))
        p.setPen(QPen(QColor("#2c2c3a"), 1))
        p.drawRect(frame)
        side = int(frame.width()) - 6
        pix = self.win.wiki.picture(name, side, side, self.win.devicePixelRatioF())
        if not pix.isNull():
            size = pix.deviceIndependentSize()
            p.drawPixmap(QPointF(frame.center().x() - size.width() / 2,
                                 frame.center().y() - size.height() / 2), pix)

        if name == UNSET:
            p.setFont(game_font(44))
            p.setPen(QColor(DIM))
            p.drawText(frame, Qt.AlignmentFlag.AlignCenter, "?")
            p.setFont(game_font(16, weight=QFont.Weight.DemiBold))
            p.drawText(QPointF(frame.right() + 16, box.top() + 60),
                       "Default options. Add your rods with + Add rods.")

        # right side: type of config (only for rods you added)
        right = QRectF(box.right() - 104, box.top() + 12, 92, 24)
        if saved is not None:
            custom = bool(saved.get("options"))
            p.setFont(game_font(17))
            p.setPen(QColor(GOLD if custom else DIM))
            p.drawText(right, Qt.AlignmentFlag.AlignRight, "Customized" if custom else "Default")

        # name, then enchants beside it
        p.setClipRect(QRectF(box.left(), box.top(), right.left() - box.left(), box.height()))
        x, base = frame.right() + 16, box.top() + 34
        font = game_font(22)
        p.setPen(readable(accent))
        p.setFont(font)
        title = f"[{name}]"
        p.drawText(QPointF(x, base), title)
        ex = x + QFontMetricsF(font).horizontalAdvance(title) + 22
        enchants = (saved or {}).get("enchants", [])
        size = 18  # shrink long enchant lists until they fit
        while size > 9 and ex + sum(QFontMetricsF(game_font(size)).horizontalAdvance(f"★ {e}") + 14
                                    for e, _ in enchants) > right.left() + 14:
            size -= 1
        for ench, kind in enchants:
            ex = draw_enchant(p, ex, base, f"★ {ench}", game_font(size),
                              self.win.wiki.color(ench, kind)) + 14

        # stats, with what the enchants add in gold like in the game
        p.setClipRect(box)
        small, bold = game_font(16, weight=QFont.Weight.DemiBold), game_font(16)
        sx, sy = x, base + 26
        for label, value, extra in stat_line(rod["stats"], self.win.wiki.bonus(enchants)):
            bits = [(label, small, DIM), (value, bold, RED if value.startswith("-") else TEXT),
                    (extra, bold, RED if "-" in extra else GOLD)]
            bits = [(t, f, c, QFontMetricsF(f).horizontalAdvance(t) + 5) for t, f, c in bits if t]
            width = sum(b[3] for b in bits)
            if sx + width > box.right() - 6 and sx > x:
                sx, sy = x, sy + 20
            for text, font, color, w in bits:
                p.setFont(font)
                p.setPen(QColor(color))
                p.drawText(QPointF(sx, sy), text)
                sx += w
            sx += 12
        p.restore()


def rod_list(win, rods, parent=None):
    view = QListView(uniformItemSizes=True, mouseTracking=True)
    view.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    view.setItemDelegate(RodCard(win, parent))
    view.setModel(rods)
    return view


class AddRods(QDialog):
    """Every rod you haven't added yet. Click the ones you have, then press Add."""

    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Add rods")
        self.resize(780, 700)
        self.picked = set()
        page = QVBoxLayout(self)
        self.search = QLineEdit(placeholderText="Search rods...", clearButtonEnabled=True)
        page.addWidget(self.search)
        self.filter = RodFilter(win, added=False)
        self.filter.setSourceModel(win.model)
        self.list = rod_list(win, self.filter, self)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.list.selectionModel().selectionChanged.connect(self.chosen)
        page.addWidget(self.list, 1)
        row = QHBoxLayout()
        hint = QLabel("Click every rod you have")
        hint.setObjectName("dim")
        row.addWidget(hint, 1)
        cancel = QPushButton("Cancel", autoDefault=False)
        cancel.setObjectName("plain")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.add = QPushButton("Add", autoDefault=False, enabled=False)
        self.add.clicked.connect(self.accept)
        row.addWidget(self.add)
        page.addLayout(row)
        self.filtering = False
        self.search.textChanged.connect(self.refilter)
        self.search.setFocus()

    def chosen(self, on, off):
        if self.filtering:
            return
        self.picked |= {i.data() for i in on.indexes()}
        self.picked -= {i.data() for i in off.indexes()}
        self.add.setEnabled(bool(self.picked))
        self.add.setText(f"Add {len(self.picked)}" if self.picked else "Add")

    def refilter(self):
        """Search without forgetting the rods already clicked."""
        self.filtering = True
        self.filter.text = self.search.text().strip().lower()
        self.filter.invalidate()
        model = self.list.selectionModel()
        for row in range(self.filter.rowCount()):
            index = self.filter.index(row, 0)
            if index.data() in self.picked:
                model.select(index, model.SelectionFlag.Select)
        self.list.scrollToTop()
        self.filtering = False


class GearButton(QPushButton):
    """The settings button, drawn here because not every font has a gear."""

    def __init__(self):
        super().__init__()
        self.setObjectName("plain")
        self.setFixedSize(38, 38)
        self.setToolTip("Settings")
        self.setAccessibleName("Settings")

    def paintEvent(self, event):
        super().paintEvent(event)
        gear = QPainterPath()
        gear.addEllipse(QPointF(0, 0), 7.2, 7.2)
        for i in range(8):
            tooth = QPainterPath()
            tooth.addRoundedRect(QRectF(-1.9, -10.2, 3.8, 5), 0.8, 0.8)
            gear = gear.united(QTransform().rotate(i * 45).map(tooth))
        hole = QPainterPath()
        hole.addEllipse(QPointF(0, 0), 3.2, 3.2)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        p.fillPath(gear.subtracted(hole), QColor(TEXT))
        p.end()


class Settings(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Settings")
        self.setMinimumWidth(440)
        page = QVBoxLayout(self)
        page.addWidget(win.label("Colors", "head"))
        form = QFormLayout()
        self.swatches = {}
        for key, text in (("accent", "Buttons and highlights"), ("background", "Background")):
            b = QPushButton(autoDefault=False)
            b.setFixedSize(90, 30)
            b.setToolTip("Click to change")
            b.clicked.connect(lambda _, k=key: self.choose(k))
            self.swatches[key] = b
            form.addRow(text, b)
        page.addLayout(form)
        reset = win.button("Reset colors", self.reset)
        reset.setAutoDefault(False)
        page.addWidget(reset, alignment=Qt.AlignmentFlag.AlignLeft)

        page.addWidget(win.label("Rods", "head"))
        self.update_button = QPushButton("Update from wiki", autoDefault=False)
        self.update_button.setToolTip("Get new rods, stats and enchants")
        self.update_button.setEnabled(not win.downloading)
        self.update_button.clicked.connect(self.update_rods)
        page.addWidget(self.update_button, alignment=Qt.AlignmentFlag.AlignLeft)

        page.addWidget(win.label("Isolated window", "head"))
        now = window_settings()
        form = QFormLayout()
        self.sensitivity = self.slider(form, "Mouse sensitivity", now["sensitivity"], 200,
                                       "How fast your mouse turns the camera. 1.00 is the same as "
                                       "without the game window.\nThe macro's own camera moves "
                                       "aren't changed.")
        self.scroll = self.slider(form, "Scroll speed", now["scroll"], 300,
                                  "How fast your scroll wheel zooms.")
        self.size = QComboBox()
        self.size.addItem("Automatic", None)
        for size in WINDOW_SIZES:
            self.size.addItem(size.replace("x", " x "), size)
        self.size.setCurrentIndex(max(0, self.size.findData(now["size"])))
        self.size.setToolTip("Used the next time the game window opens. On desktops that tile "
                             "windows, keep this on Automatic.")
        self.size.activated.connect(lambda: save_settings(window_size=self.size.currentData()))
        form.addRow("Window size", self.size)
        page.addLayout(form)
        self.mute = Check("Mute the game for me")
        self.mute.setToolTip("The macro still hears it.")
        self.mute.setChecked(now["mute"])
        self.mute.clicked.connect(self.save_window)
        page.addWidget(self.mute)
        reset = win.button("Reset isolated window", self.reset_window)
        reset.setAutoDefault(False)
        page.addWidget(reset, alignment=Qt.AlignmentFlag.AlignLeft)
        # wait for the slider to rest, so dragging it doesn't apply every step
        self.later = QTimer(self, singleShot=True, interval=150)
        self.later.timeout.connect(self.save_window)
        self.finished.connect(lambda: self.later.isActive() and self.save_window())

        page.addWidget(win.label("Desktop", "head"))
        self.key = QComboBox()
        self.key.addItem("None", "")
        for key in hotkey.KEYS:
            self.key.addItem(key, key)
        self.key.setCurrentIndex(max(0, self.key.findData(win.wanted_key())))
        self.key.setToolTip("Starts and stops the macro, also while the game is in front.")
        self.key.activated.connect(lambda: win.set_key(self.key.currentData()))
        form = QFormLayout()
        form.addRow("Start/stop key", self.key)
        page.addLayout(form)
        self.sway = Check("Sway only features")
        self.sway.setToolTip("Adds the Isolate current button at the top right. "
                             "Turning this off turns isolate off too.")
        if not os.environ.get("SWAYSOCK"):
            self.sway.setText("Sway only features (you're not using Sway)")
        self.sway.setEnabled(bool(os.environ.get("SWAYSOCK")) and not win.proc)
        self.sway.setChecked(win.sway_features())
        self.sway.clicked.connect(lambda on: win.set_sway_features(on))
        page.addWidget(self.sway)
        self.message = QLabel(wordWrap=True)
        self.message.setObjectName("dim")
        self.message.setMinimumHeight(48)
        page.addWidget(self.message)
        discord = win.button("Join Discord", lambda: QDesktopServices.openUrl(QUrl(DISCORD)))
        discord.setToolTip(DISCORD)
        discord.setAutoDefault(False)
        close = win.button("Close", self.accept)
        close.setAutoDefault(False)
        bottom = QHBoxLayout()
        bottom.addWidget(discord)
        bottom.addStretch()
        bottom.addWidget(close)
        page.addLayout(bottom)
        self.show_colors()

    def slider(self, form, text, value, most, tip):
        """A slider from 0.05 to most/100, in steps of 0.05."""
        s = QSlider(Qt.Orientation.Horizontal, minimum=1, maximum=most // 5)
        s.setValue(round(value * 20))
        s.setToolTip(tip)
        number = QLabel(f"{s.value() / 20:.2f}")
        number.setMinimumWidth(36)
        s.valueChanged.connect(lambda v: (number.setText(f"{v / 20:.2f}"), self.later.start()))
        row = QHBoxLayout()
        row.addWidget(s)
        row.addWidget(number)
        form.addRow(text, row)
        return s

    def save_window(self):
        self.later.stop()
        save_settings(sensitivity=self.sensitivity.value() / 20, scroll=self.scroll.value() / 20,
                      window_mute=self.mute.isChecked())
        self.message.setText(self.win.apply_window())

    def reset_window(self):
        self.sensitivity.setValue(round(macro.SENSITIVITY * 20))
        self.scroll.setValue(20)
        self.size.setCurrentIndex(0)
        self.mute.setChecked(False)
        save_settings(window_size=None)
        self.save_window()

    def show_colors(self):
        for key, b in self.swatches.items():
            b.setStyleSheet(f"background: {self.win.theme.colors[key]}; border: 1px solid {DIM};")

    def choose(self, key):
        color = QColorDialog.getColor(QColor(self.win.theme.colors[key]), self, "Pick a color",
                                      QColorDialog.ColorDialogOption.DontUseNativeDialog)
        if color.isValid():
            self.win.set_color(key, color)
            self.show_colors()

    def reset(self):
        for key, color in DEFAULT_COLORS.items():
            self.win.set_color(key, color)
        self.show_colors()

    def update_rods(self):
        self.update_button.setEnabled(False)
        self.win.start_download()


class Window(QMainWindow):
    progress = Signal(str, int, int)
    downloaded = Signal(str)
    rod_read = Signal(object, bool)
    icon_ready = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Fischro")
        self.resize(1180, 820)
        self.theme = Theme()
        QApplication.instance().setStyleSheet(self.theme.style())
        self.settings, self.downloading = None, False
        self.wiki = Wiki()
        self.skins = skins.load()  # rods whose reel has its own colors
        self.config = Config(self.last_config())
        self.rod = ""
        self.filling = self.filtering = False
        self.fields = {}
        self.proc = None
        self.reader = None
        self.reading = self.wants_start = False
        self.last_read = None
        self.build()
        self.rod_read.connect(self.rod_was_read)
        self.icon_ready.connect(self.show_icon)
        self.show_icon()
        if not wiki.ICON.exists():
            threading.Thread(target=self.get_icon, daemon=True).start()
        self.timer = QTimer(self, interval=3000)
        self.timer.timeout.connect(self.read_rod)
        self.timer.timeout.connect(self.show_isolate)
        self.timer.timeout.connect(self.keep_key)
        self.timer.start()
        self.show_isolate()
        self.hotkey = hotkey.Hotkey()
        self.pressed = hotkey.listen()
        self.heard = QSocketNotifier(self.pressed[0].fileno(), QSocketNotifier.Type.Read, self)
        self.heard.activated.connect(self.key_pressed)
        self.set_key(self.wanted_key(), save=False)
        self.progress.connect(self.show_progress)
        self.downloaded.connect(self.download_done)
        if self.wiki.load():
            self.show_rods()
        else:
            self.start_download()

    def get_icon(self):
        try:
            wiki.get_icon()
            self.icon_ready.emit()
        except Exception:
            pass  # only decoration: tried again next time

    def show_icon(self):
        fish = QPixmap(str(wiki.ICON))
        self.icon.setVisible(not fish.isNull())
        if fish.isNull():
            return
        smooth = Qt.TransformationMode.SmoothTransformation
        ratio = self.devicePixelRatioF()
        small = fish.scaledToHeight(round(38 * ratio), smooth)
        small.setDevicePixelRatio(ratio)
        self.icon.setPixmap(small)
        # the fish is white, so give it a dark tile to show up on light taskbars
        tile = QPixmap(256, 256)
        tile.fill(Qt.GlobalColor.transparent)
        p = QPainter(tile)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#16161f"))
        p.drawRoundedRect(0, 0, 256, 256, 48, 48)
        p.drawPixmap(28, 28, fish.scaled(200, 200, Qt.AspectRatioMode.KeepAspectRatio, smooth))
        p.end()
        self.setWindowIcon(QIcon(tile))

    def say(self, text, rich=False):
        """Show a message at the bottom."""
        self.status.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
        self.status.setText(text)
        if self.settings:
            self.settings.message.setTextFormat(self.status.textFormat())
            self.settings.message.setText(text)

    def open_settings(self):
        self.settings = Settings(self)
        self.settings.exec()
        self.settings.deleteLater()
        self.settings = None

    def set_color(self, key, color):
        self.theme.set(key, color)
        QApplication.instance().setStyleSheet(self.theme.style())
        self.list.viewport().update()

    # ---- layout

    def button(self, text, slot, name="plain"):
        b = QPushButton(text)
        b.setObjectName(name)
        b.clicked.connect(lambda: slot())
        return b

    def label(self, text, name):
        w = QLabel(text)
        w.setObjectName(name)
        return w

    def build(self):
        root = QWidget(objectName="panel")
        self.setCentralWidget(root)
        page = QVBoxLayout(root)
        page.setContentsMargins(16, 10, 16, 14)
        head = QGridLayout()
        head.setColumnStretch(0, 1)  # equal sides keep the title in the middle
        head.setColumnStretch(2, 1)
        title = QHBoxLayout()
        title.setSpacing(10)
        self.icon = QLabel()
        title.addWidget(self.icon)
        title.addWidget(self.label("Fischro", "title"))
        head.addLayout(title, 0, 1)
        right = QHBoxLayout()
        right.addStretch()
        self.isolate = QPushButton("Isolate current", checkable=True, objectName="isolate")
        self.isolate.setToolTip("Isolates the Roblox that's already open: the macro gets its own "
                                "mouse and keyboard, so you can use your PC while it fishes.\nSway reloads for a moment when you switch it. "
                                "It stays on after you close this window.")
        self.isolate.clicked.connect(lambda on: self.set_isolate(on))
        right.addWidget(self.isolate)
        self.window = QPushButton("Isolated window", checkable=True, objectName="isolate")
        self.window.setToolTip("Opens Roblox in its own window with its own mouse and keyboard, so "
                               "you can use your PC while it fishes.\nWorks on any desktop. Close "
                               "Roblox first, and keep the new window visible.")
        if not shutil.which("sway"):
            self.window.setEnabled(False)
            self.window.setToolTip("This needs Sway installed. You don't have to log in to it.")
        self.window.clicked.connect(self.set_window)
        left = QHBoxLayout()
        left.addWidget(self.window)
        left.addStretch()
        head.addLayout(left, 0, 0)
        self.gear = GearButton()
        self.gear.clicked.connect(self.open_settings)
        right.addWidget(self.gear)
        head.addLayout(right, 0, 2)
        page.addLayout(head)

        top = QHBoxLayout()
        top.addWidget(QLabel("Config file"))
        self.files = QComboBox()
        self.files.setMinimumWidth(130)
        self.files.activated.connect(lambda: self.open_config(self.files.currentText()))
        top.addWidget(self.files)
        self.new_button = self.button("New", self.new_config)
        top.addWidget(self.new_button)
        top.addStretch()
        self.auto = Check("Auto-detect rod")
        self.auto.setToolTip("Reads your rod and its enchants from the hotbar in the game "
                             "and picks it here")
        if not rodreader.available():
            self.auto.setEnabled(False)
            self.auto.setText("Auto-detect rod (needs tesseract)")
            self.auto.setToolTip("Run this in a terminal, then open this window again:\n"
                                 "sudo pacman -S tesseract tesseract-data-eng")
        self.auto.toggled.connect(self.set_auto)
        top.addWidget(self.auto)
        self.add_button = self.button("+ Add rods", self.add_rods, "add")
        top.addWidget(self.add_button)
        self.search = QLineEdit(placeholderText="Search rods...", clearButtonEnabled=True)
        self.search.setFixedWidth(170)
        self.search.textChanged.connect(self.refilter)
        top.addWidget(self.search)
        page.addLayout(top)

        middle = QHBoxLayout()
        self.model, self.filter = RodModel(self.wiki), RodFilter(self)
        self.filter.setSourceModel(self.model)
        self.list = rod_list(self, self.filter)
        self.list.selectionModel().currentChanged.connect(self.pick)
        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.list, self.remove_rod)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        middle.addWidget(self.list, 1)
        self.empty = self.label("", "dim")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        middle.addWidget(self.empty, 1)
        middle.addWidget(self.build_editor())
        page.addLayout(middle, 1)

        bottom = QHBoxLayout()
        self.start = self.button("Start", self.toggle, "start")
        self.start.setMinimumWidth(120)
        bottom.addWidget(self.start)
        self.area = self.button("Pick reel area", lambda: self.launch(["setup"]))
        self.area.setToolTip("Get to a reel first. The screen freezes and you drag a box "
                             "around the reel bar.")
        bottom.addWidget(self.area)
        self.auto_area = Check("Auto-find reel area")
        self.auto_area.setToolTip("Finds the reel bar by itself at your first reel. "
                                  "A picked area is used until then.")
        self.auto_area.toggled.connect(self.set_auto_area)
        bottom.addWidget(self.auto_area)
        self.status = self.label("", "status")
        bottom.addWidget(self.status, 1)
        page.addLayout(bottom)
        self.list_configs()

    def build_editor(self):
        self.editor = QScrollArea(widgetResizable=True)
        self.editor.setFixedWidth(400)
        self.editor.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget(objectName="inner")
        self.editor.setWidget(inner)
        box = QVBoxLayout(inner)
        self.rod_name = self.label("", "rod")
        self.rod_name.setWordWrap(True)
        name_row = QHBoxLayout()
        name_row.addWidget(self.rod_name, 1)
        self.remove = self.button("Delete rod", self.remove_rod, "stop")
        self.remove.setToolTip("Take this rod off your list (Del key)")
        name_row.addWidget(self.remove, alignment=Qt.AlignmentFlag.AlignTop)
        box.addLayout(name_row)

        box.addWidget(self.label("Enchants", "head"))
        form = QFormLayout()
        self.pickers = []
        self.enchant_form = form
        for text in SLOTS:
            c = QComboBox(maxVisibleItems=16)
            c.setItemDelegate(EnchantItem(self, c))
            c.currentIndexChanged.connect(lambda _, n=len(self.pickers): self.set_enchants(n))
            self.pickers.append(c)
            form.addRow(text, c)
        box.addLayout(form)
        self.effects = QLabel(textFormat=Qt.TextFormat.RichText, wordWrap=True)
        box.addWidget(self.effects)

        self.groups = []
        for title, acts in options():
            head = self.label(title.split(" /")[0].capitalize(), "head")
            box.addWidget(head)
            form = QFormLayout()
            self.groups.append((head, form, [a.dest for a in acts]))
            for a in acts:
                text = a.dest.replace("_", " ").capitalize()
                unit = UNITS.get(a.dest) or {"SEC": "seconds", "DEG": "degrees"}.get(a.metavar)
                if a.nargs == 0:
                    w = Check(text)
                    w.toggled.connect(lambda on, d=a.dest: self.set_option(d, on))
                    form.addRow(w)
                elif a.choices:
                    w = QComboBox()
                    w.addItems(a.choices)
                    w.currentTextChanged.connect(lambda value, d=a.dest: self.set_option(d, value))
                    form.addRow(text, w)
                else:
                    w = QLineEdit(placeholderText="auto" if a.default is None else str(a.default))
                    if a.type is int:
                        w.setValidator(QIntValidator(0, 100000, w))
                    else:
                        v = QDoubleValidator(0, 100000, 4, w)
                        v.setNotation(QDoubleValidator.Notation.StandardNotation)
                        v.setLocale(QLocale.c())
                        w.setValidator(v)
                    w.textChanged.connect(lambda _, d=a.dest: self.set_number(d))
                    form.addRow(f"{text} ({unit})" if unit else text, w)
                w.setToolTip(a.help)
                self.fields[a.dest] = (a, w)
            box.addLayout(form)
        self.reset = self.button("Reset to default", self.reset_rod)
        box.addWidget(self.reset)
        box.addStretch()
        self.editor.setEnabled(False)
        return self.editor

    # ---- config files

    def last_config(self):
        name = CURRENT.read_text().strip() if CURRENT.exists() else ""
        return name if name and (CONFIGS / f"{name}.json").exists() else "default"

    def list_configs(self):
        names = {f.stem for f in CONFIGS.glob("*.json")} | {self.config.name}
        self.files.clear()
        self.files.addItems(sorted(names, key=str.lower))
        self.files.setCurrentText(self.config.name)

    def open_config(self, name):
        try:
            self.config = Config(name)
        except (ValueError, TypeError):
            self.say(f"{name}.json is damaged, so it wasn't opened.")
            self.list_configs()
            return
        CONFIGS.mkdir(exist_ok=True)
        CURRENT.write_text(name)
        self.list_configs()
        self.show_rods()

    def new_config(self):
        name, ok = QInputDialog.getText(self, "New config file", "Name:")
        name = re.sub(r"[^\w -]", "", name).strip()
        if not ok or not name:
            return
        if not (CONFIGS / f"{name}.json").exists():
            Config(name).save()
        self.open_config(name)

    # ---- rods

    def show_rods(self):
        self.filling = True
        for i, c in enumerate(self.pickers):
            c.clear()
            c.addItem("None", None)
            for e in sorted(self.wiki.enchants, key=lambda e: e["name"]):
                fits = {"Both": SLOTS[:2], "Sovereign": SLOTS[:1]}.get(e["slot"], [e["slot"]])
                if SLOTS[i] not in fits:
                    continue
                c.addItem(e["name"], [e["name"], e["type"]])
                col = self.wiki.color(e["name"], e["type"])
                # menus can't draw outlines: dark text with a bright outline shows the outline color
                shown = col["stroke"] if "stroke" in col and \
                    QColor(col["fill"][0]).lightnessF() < 0.25 else col["fill"][0]
                c.setItemData(c.count() - 1, QColor(shown), Qt.ItemDataRole.ForegroundRole)
        for name, rod in self.config.data["rods"].items():
            fixed = [e for e in self.wiki.arrange(rod.get("enchants", [])) if e]
            if fixed != rod.get("enchants", []):
                self.config.change(name, "enchants", fixed)
        self.auto.setChecked(self.auto.isEnabled() and self.config.data.get("auto", True))
        self.auto_area.setChecked(self.config.data.get("auto_area", True))
        self.filling = False
        self.reader = rodreader.Reader(rodreader.Matcher(self.wiki.rods, self.wiki.enchants))
        self.last_read = None
        wanted = self.config.data["selected"]
        self.model.reload()
        self.filter.invalidate()
        self.select(wanted)

    def find(self, name):
        if name not in self.model.names:
            return QModelIndex()
        return self.filter.mapFromSource(self.model.index(self.model.names.index(name)))

    def select(self, name):
        index = self.find(name)
        if not index.isValid():
            index = self.filter.index(0, 0)
        self.list.setCurrentIndex(index)
        self.list.scrollTo(index)
        self.pick(index)

    def refilter(self):
        """Filter the list. The picked rod stays picked, even while it's hidden."""
        self.filtering = True
        self.filter.text = self.search.text().strip().lower()
        self.filter.invalidate()
        self.list.setCurrentIndex(self.find(self.rod))
        self.filtering = False

    def pick(self, index, _=None):
        if self.filtering:
            return
        self.rod = index.data() or ""
        self.list.setVisible(bool(self.wiki.rods))
        self.empty.setVisible(not self.wiki.rods)
        own = bool(self.rod) and self.rod != UNSET
        self.editor.setVisible(own)
        self.editor.setEnabled(own)
        self.add_button.setEnabled(bool(self.wiki.rods))
        self.start.setEnabled(bool(self.rod) or self.proc is not None or self.auto.isChecked())
        if not self.rod:
            self.rod_name.setText("")
            return
        if self.rod == UNSET:
            return
        if self.config.data["selected"] != self.rod:
            self.config.data["selected"] = self.rod
            self.config.save()
        self.fill_editor()

    def color_pickers(self):
        for c in self.pickers:
            color = c.currentData(Qt.ItemDataRole.ForegroundRole)
            c.setStyleSheet(f"QComboBox {{ color: {color.name()}; }}" if color else "")
        self.effects.setText("".join(
            f'<p style="margin:4px 0"><b style="color:'
            f'{c.currentData(Qt.ItemDataRole.ForegroundRole).name()}">{escape(c.currentText())}</b>'
            + "".join(f"<br>{escape(t)}" for t in
                      self.wiki.by_name[tuple(c.currentData())]["effects"]) + "</p>"
            for c in self.pickers if c.currentData()))

    def add_rods(self):
        box = AddRods(self)
        if box.exec() and box.picked:
            self.added(sorted(box.picked, key=str.lower))
        box.deleteLater()

    def added(self, names):
        self.config.add(names)
        self.search.clear()
        self.filter.invalidate()
        self.select(names[0])

    def has_rods(self):
        return any(n in self.wiki.rods for n in self.config.data["rods"])

    def remove_rod(self):
        if self.rod not in self.config.data["rods"]:
            return
        if self.config.rod(self.rod):
            ask = QMessageBox.question(self, "Delete rod", f"Delete {self.rod}? "
                                       "Its enchants and options are forgotten too.")
            if ask != QMessageBox.StandardButton.Yes:
                return
        self.config.remove(self.rod)
        self.filter.invalidate()
        self.select("")

    def values(self):
        """The options changed for this rod."""
        shared = {k: v for k, v in self.config.data.get("all_rods", {}).items() if k in SHARED}
        own = self.config.rod(self.rod).get("options", {})
        return {k: v for k, v in own.items() if k not in SHARED} | shared

    def fill_editor(self):
        self.filling = True
        saved, values = self.config.rod(self.rod), self.values()
        self.rod_name.setText(f"[{self.rod}]")
        for head, form, dests in self.groups:
            shown = [fits(d, self.rod) for d in dests]
            head.setVisible(any(shown))
            for d, on in zip(dests, shown):
                form.setRowVisible(self.fields[d][1], on)
        self.fill_enchants()
        for dest, (a, w) in self.fields.items():
            if a.nargs == 0:
                w.setChecked(bool(values.get(dest, a.default)))
            elif a.choices:
                w.setCurrentText(values.get(dest, a.default))
            else:
                w.setText(str(values[dest]) if dest in values else "")
        self.reset.setEnabled(bool(saved.get("options")))
        self.filling = False

    def changed(self):
        self.reset.setEnabled(bool(self.config.rod(self.rod).get("options")))
        self.list.viewport().update()

    def fill_enchants(self):
        slots = self.wiki.arrange(self.config.rod(self.rod).get("enchants", []))
        for c, e in zip(self.pickers, slots):
            c.setCurrentIndex(max(0, c.findText(e[0])) if e else 0)
        sovereign = bool(slots[0]) and self.wiki.by_name[tuple(slots[0])]["slot"] == "Sovereign"
        for c, slot in zip(self.pickers, SLOTS):
            if slot != "First":
                self.enchant_form.setRowVisible(c, sovereign == (slot != "Second"))
        self.color_pickers()

    def set_enchants(self, changed):
        """The new pick wins: whatever can't go together with it is taken off."""
        if self.filling or not self.rod:
            return
        picks = [c.currentData() for c in self.pickers]
        if changed < 2 and picks[0] == picks[1]:
            picks[1 - changed] = None
        self.config.change(self.rod, "enchants",
                           [e for e in self.wiki.arrange([p for p in picks if p]) if e])
        self.filling = True
        self.fill_enchants()
        self.filling = False
        self.changed()

    def set_option(self, dest, value):
        if self.filling or not self.rod:
            return
        if self.proc:
            self.say("Saved. Stop and start the macro to use it.")
        if dest in SHARED:
            self.config.share(dest, value or None)
            return
        opts = dict(self.config.rod(self.rod).get("options", {}))
        if value is None or value == self.fields[dest][0].default:
            opts.pop(dest, None)
        else:
            opts[dest] = value
        self.config.change(self.rod, "options", opts)
        self.changed()

    def set_number(self, dest):
        a, w = self.fields[dest]
        if not w.text():
            self.set_option(dest, None)
        elif w.hasAcceptableInput():
            self.set_option(dest, a.type(w.text()))

    def reset_rod(self):
        self.config.change(self.rod, "options", None)
        self.fill_editor()
        self.changed()

    # ---- the start/stop key

    def wanted_key(self):
        return load_settings().get("hotkey", hotkey.USUAL)

    def set_key(self, key, save=True):
        if save:
            save_settings(hotkey=key)
        problem = self.hotkey.set(key)
        self.running(self.proc is not None)
        if problem and (save or os.environ.get("SWAYSOCK")):
            self.say(problem)
        elif save:
            self.say(f"{key} now starts and stops the macro." if key else "No start/stop key.")

    def keep_key(self):
        """On other desktops the key can only be set once the game window is open."""
        desktop = os.environ.get("SWAYSOCK") or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        if not desktop and macro.window_open() != bool(self.hotkey.key):
            self.hotkey.clear()
            self.set_key(self.wanted_key(), save=False)

    def key_pressed(self):
        try:
            presses = self.pressed[0].recv(64)
        except BlockingIOError:
            return
        if signal.SIGUSR1 in presses:
            self.toggle()

    # ---- isolate: the open game (Sway only), or a new game in its own window

    def sway_features(self):
        return bool(os.environ.get("SWAYSOCK")) and load_settings().get("sway") is True

    def set_sway_features(self, on):
        save_settings(sway=on)
        self.show_isolate()
        if not on and macro.isolated(fresh=True):
            self.set_isolate(False)

    def show_isolate(self):
        """Light up the buttons if they really are on. Only one kind can be used at a time."""
        on = self.sway_features()
        self.isolate.setVisible(on)
        window = macro.window_open()
        self.isolate.setEnabled(not self.proc and not window)
        self.window.setEnabled(not self.proc and bool(shutil.which("sway")))
        if not self.proc:
            self.window.setChecked(window)
        if on and not self.proc:
            self.isolate.setChecked(macro.isolated(fresh=True))

    def apply_window(self):
        """Use the settings in a game window that's already open. Returns what to tell the user."""
        if not macro.window_open():
            return ""
        now = window_settings()
        try:
            macro.set_scroll(now["scroll"])
            macro.set_mute(now["mute"])
            if macro.WINDOW_MOUSE.exists():
                macro.set_sensitivity(now["sensitivity"])
                return "Applied to the open game window."
        except (OSError, ValueError, macro.subprocess.SubprocessError) as e:
            return f"Couldn't apply that to the open game window: {e}"
        return "Reopen the game window to use the new sensitivity."

    def set_window(self, on):
        if not on:
            ask = QMessageBox.question(self, "Isolated window",
                                       "This closes the game window and Roblox with it. Close it?")
            if ask != QMessageBox.StandardButton.Yes:
                self.show_isolate()
                return
        if on:
            now = window_settings()
            args = ["window", "--sensitivity", str(now["sensitivity"]),
                    "--scroll-speed", str(now["scroll"])]
            args += ["--window-size", now["size"]] if now["size"] else []
            args += ["--mute"] if now["mute"] else []
            own = macro.window_sober()  # left from the last window: closed without asking
            if any(game != own for game in macro.sobers()):
                ask = QMessageBox.question(self, "Isolated window",
                                           "Roblox is already running, maybe in the background. "
                                           "Close it and open it in the isolated window?")
                if ask != QMessageBox.StandardButton.Yes:
                    self.show_isolate()
                    return
                args.append("--close-roblox")
        self.launch(args if on else ["close-window"])
        self.start.setEnabled(False)
        self.say("Opening the game window..." if on else "Closing the game window...")

    def set_isolate(self, on):
        self.launch(["isolate" if on else "unisolate"])
        self.start.setEnabled(False)  # stopping halfway would leave it half on
        self.say("Turning isolate on..." if on else "Turning isolate off...")

    # ---- reading the equipped rod from the game

    def set_auto(self, on):
        if self.filling:
            return
        self.config.data["auto"] = on
        self.config.save()
        self.last_read = None
        self.read_rod()

    def set_auto_area(self, on):
        if not self.filling:
            self.config.data["auto_area"] = on
            self.config.save()

    def read_rod(self, starting=False):
        """Read the hotbar in the background. While the macro runs, the rod is left alone."""
        if not self.reader or self.reading or self.proc or not self.auto.isChecked():
            return False
        self.reading = True

        def work(reader=self.reader):
            try:
                found = reader.read(fresh=starting)
            except (Exception, SystemExit) as e:  # no game window, screenshot failed...
                print("Couldn't read the rod:", e, file=sys.stderr)
                found = None
            self.rod_read.emit(found, starting)
        threading.Thread(target=work, daemon=True).start()
        return True

    def rod_was_read(self, found, starting):
        self.reading = False
        if found and self.auto.isChecked() and (starting or found != self.last_read):
            self.last_read = found
            self.use_rod(*found)
            color = readable(self.wiki.rods[found[0]]["color"]).name()
            self.say(f'Current rod: <b style="color:{color}">{escape(found[0])}</b>', rich=True)
        if self.wants_start:
            if starting:
                self.launch_now()
            else:  # a background read was in the way
                self.read_rod(starting=True) or self.launch_now()

    def launch_now(self):
        self.wants_start = False
        if self.rod:
            area = ["--auto-area"] if self.auto_area.isChecked() else []
            self.launch(["run", *self.flags(), *area])
        else:
            self.say("Couldn't see your rod in the game's hotbar. Add it yourself with + Add rods.")

    def use_rod(self, rod, enchants):
        """Pick this rod, adding it and its enchants if needed."""
        if rod not in self.config.data["rods"]:
            self.config.add([rod])
            self.filter.invalidate()
        saved = self.config.rod(rod).get("enchants", [])
        # a word can be missed, so reading fewer of the same enchants doesn't remove any
        enchants = [e for e in self.wiki.arrange(enchants) if e]
        if not all(e in saved for e in enchants):
            self.config.change(rod, "enchants", enchants)
        if self.find(rod).isValid():
            self.select(rod)
        else:
            self.search.clear()
            self.select(rod)

    # ---- running the macro

    def flags(self):
        out = [ROD_MODES[self.rod]] if self.rod in ROD_MODES else []
        if self.rod in self.skins or self.rod in minigames.RODS or self.rod == "Lullaby":
            out += ["--rod", self.rod]
        for dest, value in self.values().items():
            if dest not in self.fields or not fits(dest, self.rod):
                continue
            a = self.fields[dest][0]
            if a.nargs == 0:
                if value != a.default:  # the last name of an option that's normally on is --no-...
                    out.append(a.option_strings[-1])
            else:
                out += [a.option_strings[-1], str(value)]
        return out

    def toggle(self):
        if self.proc:
            self.stop()
        elif not self.wants_start:
            self.wants_start = True
            if self.reading or self.read_rod(starting=True):
                self.say("Reading your rod...")
            else:
                self.launch_now()

    def launch(self, args):
        if self.proc:
            return
        self.output = ""
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(str(HERE))
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyRead.connect(self.read)
        self.proc.finished.connect(self.ended)
        self.proc.errorOccurred.connect(self.failed)
        self.running(True)
        self.say("Starting...")
        self.proc.start(sys.executable, ["-u", str(HERE / "macro.py"), *args])

    def running(self, on):
        key = f" ({self.hotkey.key})" if self.hotkey.key else ""
        self.start.setText(("Stop" if on else "Start") + key)
        self.start.setObjectName("stop" if on else "start")
        self.start.style().polish(self.start)
        self.start.setEnabled(on or bool(self.rod) or self.auto.isChecked())
        self.area.setEnabled(not on)
        self.show_isolate()

    def read(self):
        self.output = (self.output + bytes(self.proc.readAll()).decode(errors="replace"))[-4000:]
        lines = [s.strip() for s in re.split(r"[\r\n]", self.output) if s.strip()]
        if lines:
            self.say(lines[-1])

    def stop(self):
        # Ctrl+C, so the macro lets go of the mouse button before it quits
        if self.proc and self.proc.processId():
            os.kill(self.proc.processId(), signal.SIGINT)

    def failed(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.say("Couldn't start the macro.")
            self.proc = None
            self.running(False)

    def ended(self):
        self.read()
        self.proc.deleteLater()
        self.proc = None
        self.running(False)

    def closeEvent(self, event):
        self.hotkey.clear()
        if self.proc:
            self.proc.finished.disconnect()
            self.stop()
            if not self.proc.waitForFinished(4000):
                self.proc.kill()
                self.proc.waitForFinished(1000)
        event.accept()

    # ---- wiki download

    def start_download(self):
        """Get the rods from the wiki: the first time, or new ones from the settings."""
        if self.downloading:
            return
        self.downloading = True
        self.rods_before = set(self.wiki.rods)
        if not self.wiki.rods:
            self.pick(QModelIndex())
            self.empty.setText("Getting the rods from the wiki. This only happens once.")

        def work():
            try:
                lost = wiki.download(self.progress.emit)
                self.downloaded.emit("" if not lost else
                                     f" {len(lost)} have no picture.")
            except Exception as e:
                self.downloaded.emit(f"Couldn't download from the wiki: {e}")
        threading.Thread(target=work, daemon=True).start()

    def show_progress(self, text, done, total):
        if not self.proc:
            self.say(f"{text} {f'{done}/{total}' if total else ''}")

    def download_done(self, message):
        self.downloading = False
        failed = message.startswith("Couldn't")
        if not failed and self.wiki.load():
            new = sorted(set(self.wiki.rods) - self.rods_before)
            self.show_rods()
            if not self.rods_before:
                message = "Ready." + message
            elif new:
                names = ", ".join(new[:4]) + (f" and {len(new) - 4} more" if len(new) > 4 else "")
                message = f"Added {len(new)} new rods: {names}." + message
            else:
                message = f"No new rods. You have all {len(self.wiki.rods)} on the wiki." + message
        elif not self.wiki.rods:
            self.empty.setText("Couldn't get the rods. Check your internet, then open this again.")
        self.say(message)
        if self.settings:
            self.settings.update_button.setEnabled(True)


def main():
    # let Ctrl+C work here, and make sure the macro we start can receive it too
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QApplication(sys.argv)
    app.setApplicationName("Fischro")
    app.setDesktopFileName("fischro")
    app.setStyle("Fusion")
    win = Window()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
