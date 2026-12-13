"""Toolbar icons, drawn with QPainter (no image assets in the repo).

``icon(name)`` returns a QIcon for the toolbar keys used in the main window, in the look chosen
with ``set_style`` (보기 → 아이콘 모양; ``STYLES``): the glyph alone as a line drawing that fills its
square — light grey with colour only on the part that says what it is ("accent", as first set: the
retina in the colour of a fundus photo, the disc green and its cup yellow, what is measured yellow …)
or all light grey ("mono") — or the glyph on a rounded square ("squircle") tile: a flat one in the
colour of its kind ("flat"), or the colour tile with a gradient and a white glyph of before 0.13.6
("tile"). (기능별 색 라인 · 컬러 라인 · 어두운 타일 · 옅은 색 타일 went in 0.13.35.)
``icon(name, plain=True)`` is the glyph alone, as a light line drawing, for places that bring their
own background (the ◀ ▶ over a photo, a badge) — the same in every look.
"""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF)

S = 64                     # the drawing canvas, in units; Qt scales the pixmap to the button size
PX = 2                     # pixels per unit: the pixmap is 128 px, sharp on a Retina screen too
INK = QColor(228, 234, 238)        # plain glyphs: light lines …
ACCENT = QColor(96, 200, 232)      # … with a second colour
BG = QColor(42, 49, 56)            # … on a dark bar (for shapes that cover what is behind them)

TILE = QRectF(3, 3, 58, 58)
TILE_RADIUS = 15.0
GLYPH_SCALE = 0.62         # the glyph (drawn on the whole canvas) is this large on its tile
# the tile colours — light at the top, deeper at the bottom
TILES = {
    "blue": ("#56b4ff", "#0a72f5"),
    "sky": ("#6fd3ff", "#1d9bf0"),
    "teal": ("#5fdde6", "#10a6ba"),
    "mint": ("#6be6c8", "#10b894"),
    "green": ("#6fe07f", "#27b548"),
    "amber": ("#ffcc4d", "#f5a300"),
    "orange": ("#ffb057", "#f77f0a"),
    "red": ("#ff7a70", "#e8382d"),
    "pink": ("#ff86b0", "#f23d77"),
    "purple": ("#cf95ff", "#9545e6"),
    "indigo": ("#9496ff", "#5557e0"),
    "slate": ("#8fa3bd", "#55698a"),
    "gray": ("#b3b7c2", "#727685"),
}
# which tile a glyph sits on (the rest: blue)
TILE_OF = {
    "log": "blue", "search": "blue", "prev": "slate", "next": "slate",
    "simple": "indigo", "detail": "teal", "fit": "sky", "actual": "sky", "tools": "orange",
    "eye3d": "pink", "pano3d": "pink", "montage": "amber", "glaucoma": "green", "discpair": "green", "disc3d": "green", "compare": "teal",
    "print": "slate", "settings": "gray", "exit": "red", "explain": "purple", "explain_pins": "pink", "explain_wide": "amber",
    "flip_v": "teal", "flip_h": "teal", "rot_cw": "mint", "rot_ccw": "mint",
    "zoom": "blue",
    "length": "amber", "angle": "orange", "cd": "green", "text": "indigo", "arrow": "indigo", "pin": "pink", "detach": "orange", "profile": "orange",
    "histogram": "purple", "equalize": "purple", "denoise": "teal",
    "undo": "gray", "annot_clear": "red",
    "red": "red", "green": "green", "blue": "blue", "redfree": "mint", "color": "gray",
    "sharpen": "sky", "gamma": "amber", "enhance": "amber", "contrast": "slate", "bright": "orange",
    "negative": "slate", "auto": "slate", "original": "orange",
    "copy": "sky", "save": "blue", "record": "green", "edit": "orange", "folder": "sky", "import": "green",
    "watch_on": "green", "watch_off": "red", "patient_add": "green", "patient_move": "sky", "star": "amber",
    "patient_edit": "orange", "patient_merge": "sky", "patient_delete": "red", "worklist": "blue", "close": "gray",
}

# -- the looks (보기 → 아이콘 모양) -------------------------------------------------------------
# (key, name in the menu, what it is) — in the order of the menu; the first is the one first set
STYLES = (
    ("accent", "모노 라인 + 포인트 색", "밝은 회색 선에, 뜻이 있는 곳에만 색 — 사진·망막은 망막색, 고른 것·보는 곳 파랑, "
                                "측정 노랑, 디스크 초록 · 컵 노랑, 종료·지우기 빨강"),
    ("mono", "모노 라인", "타일 없이 그림만 크게 — 모두 밝은 회색 선"),
    ("flat", "단색 타일 + 큰 흰 그림", "그라데이션 없는 타일(색은 기능별) 위에 흰 그림을 크게"),
    ("tile", "컬러 타일 (이전 모양)", "그라데이션 색 타일 위에 흰 그림 — 0.13.4까지의 모양"),
)
DEFAULT_STYLE = STYLES[0][0]
PAGE = QColor("#1c1c1e")           # the bars the icons sit on (theme.BG): behind a glyph with no tile
MONO_INK, MONO_SOFT = QColor("#e6e9ee"), QColor("#8f97a3")
# "accent": light grey lines, and colour only on the part that says what the glyph is —
A_RETINA = "#ef7f45"       # a fundus photo, the retina
A_CUP = "#ffe2a8"          # the pale cup of the optic disc
A_BLUE = "#4da3ff"         # what is picked, looked at, moved (the accent of the app)
A_GREEN = "#34d399"        # go · the line of the disc
A_YELLOW = "#ffd24a"       # what is measured or written on the photo
A_RED = "#ff6b61"          # ends, removes
A_TEAL = "#4fd1d9"         # the axis a photo is turned about
A_PINK = "#ff5c8a"         # 병변 핀 (as the arrows on the photo and the eye)
# what kind of command a glyph is (the rest: "image") …
GROUP_OF = {
    **dict.fromkeys(("log", "search", "prev", "next", "print", "settings", "undo", "copy", "save", "record", "edit",
                     "folder", "import", "patient_add", "patient_move", "star", "patient_edit", "patient_merge",
                     "worklist", "close"), "nav"),
    **dict.fromkeys(("simple", "detail", "fit", "actual", "tools", "zoom", "expand", "shrink"), "view"),
    **dict.fromkeys(("eye3d", "pano3d", "eye_out", "eye_in", "view_one", "view_two", "spin", "slit_scan", "montage", "glaucoma", "discpair", "disc3d", "watch_on", "explain", "explain_pins", "explain_wide", "reanalyse"), "exam"),
    **dict.fromkeys(("length", "angle", "cd", "text", "arrow", "histogram", "pin", "detach", "profile"), "measure"),
    **dict.fromkeys(("flip_v", "flip_h", "rot_cw", "rot_ccw"), "turn"),
    **dict.fromkeys(("exit", "annot_clear", "watch_off", "scan_stop", "patient_delete"), "danger"),
}
# … and the colour of each kind: the tile of "flat"
GROUPS = {
    "nav": "#5b6577",
    "view": "#1f7ae0",
    "exam": "#12936b",
    "measure": "#b9770a",
    "image": "#7d4fd1",
    "turn": "#0f8f9c",
    "danger": "#d6453b",
}
_style = DEFAULT_STYLE


def set_style(style: str | None) -> str:
    """Choose the look of the toolbar icons (one of ``STYLES``; anything else: the first). Icons made
    before keep theirs: make them again with ``icon``."""
    global _style
    _style = style if style in {k for k, _, _ in STYLES} else DEFAULT_STYLE
    return _style


def style() -> str:
    return _style


def group_of(name: str) -> str:
    """The kind of command of glyph ``name`` (a key of ``GROUPS``)."""
    return "view" if name.startswith("multi") else GROUP_OF.get(name, "image")


class _Glyph:
    """What a glyph is drawn with: the painter and its three colours.

    ``ink`` — the lines; ``soft`` — the second, quieter colour; ``hole`` — the colour behind the
    glyph, for shapes that cover a part of it. ``k`` scales every line width (a glyph on a tile
    is drawn smaller, so its lines are made thicker to stay as strong).
    """

    def __init__(self, p: QPainter, ink: QColor, soft: QColor, hole: QColor, k: float, tiled: bool,
                 accents: bool = False):
        self.p, self.ink, self.soft, self.hole, self.k, self.tiled = p, ink, soft, hole, k, tiled
        self.accents = accents     # the look "accent": the part that says what the glyph is, in a colour

    def hi(self, color: str, fallback: QColor | None = None, alpha: int = 255) -> QColor:
        """``color`` where the look puts colour on the telling part of a glyph (``accents``); otherwise
        ``fallback`` (the ink)."""
        if not self.accents:
            return fallback if fallback is not None else self.ink
        return _with_alpha(QColor(color), alpha)

    def pen(self, color: QColor | None = None, w: float = 4.5) -> QPen:
        pen = QPen(color or self.ink, w * self.k)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def stroke(self, color: QColor | None = None, w: float = 4.5) -> None:
        self.p.setPen(self.pen(color, w))
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def fill(self, color: QColor | None = None) -> None:
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(QBrush(color or self.ink))

    def line(self, x1: float, y1: float, x2: float, y2: float, color: QColor | None = None, w: float = 4.5) -> None:
        self.p.setPen(self.pen(color, w))
        self.p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def arrow(self, a: QPointF, b: QPointF, color: QColor | None = None, head: float = 10.0,
              w: float = 4.5) -> None:
        color = color or self.ink
        p = self.p
        p.setPen(self.pen(color, w))
        p.drawLine(a, b)
        ang = math.atan2(b.y() - a.y(), b.x() - a.x())
        pts = [b, QPointF(b.x() - head * math.cos(ang - 0.5), b.y() - head * math.sin(ang - 0.5)),
               QPointF(b.x() - head * math.cos(ang + 0.5), b.y() - head * math.sin(ang + 0.5))]
        p.setBrush(QBrush(color))
        p.drawPolygon(QPolygonF(pts))
        p.setBrush(Qt.BrushStyle.NoBrush)

    def text(self, rect: QRectF, txt: str, size: int, color: QColor | None = None) -> None:
        f = QFont()
        f.setPixelSize(size)
        f.setBold(True)
        self.p.setFont(f)
        self.p.setPen(color or self.ink)
        self.p.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)

    def magnifier(self, lens: QColor | None = None) -> None:
        p = self.p
        self.line(37, 35, 54, 52, w=7)
        self.p.setPen(self.pen())
        p.setBrush(QBrush(lens) if lens is not None else Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(9, 7, 32, 32))
        p.setBrush(Qt.BrushStyle.NoBrush)

    def disc(self, cx: float, cy: float, r: float, cup: float) -> None:
        """An optic disc: the rim as a ring, the cup filled."""
        self.stroke(w=3.5)
        if self.accents:
            self.p.setBrush(QBrush(self.hi(A_RETINA, alpha=215)))
        self.p.drawEllipse(QPointF(cx, cy), r, r)
        self.fill(self.hi(A_CUP))
        self.p.drawEllipse(QPointF(cx, cy), cup, cup * 1.1)


def _with_alpha(c: QColor, a: int) -> QColor:
    c = QColor(c)
    c.setAlpha(a)
    return c


def _draw(name: str, g: _Glyph) -> None:
    p, ink, soft, hole = g.p, g.ink, g.soft, g.hole
    r = QRectF(6, 6, 52, 52)
    if name in ("red", "green", "blue", "redfree"):
        g.text(QRectF(0, 0, 64, 64), {"red": "R", "green": "G", "blue": "B", "redfree": "RF"}[name],
               46 if name != "redfree" else 34,
               g.hi({"red": A_RED, "green": A_GREEN, "blue": A_BLUE, "redfree": A_GREEN}[name]))
    elif name == "color":
        for i, c in enumerate((QColor(255, 99, 88), QColor(72, 214, 110), QColor(74, 150, 255))):
            g.fill(c)
            ang = math.radians(90 + i * 120)
            p.drawEllipse(QPointF(32 + 10 * math.cos(ang), 33 - 10 * math.sin(ang)), 14, 14)
    elif name == "sharpen":
        g.stroke()
        p.drawPolygon(QPolygonF([QPointF(32, 8), QPointF(56, 54), QPointF(8, 54)]))
        g.line(32, 24, 32, 44, g.hi(A_BLUE, soft), 3.5)
    elif name == "gamma":
        g.stroke(soft, 3)
        p.drawRoundedRect(r, 6, 6)
        path = QPainterPath(QPointF(10, 54))
        path.cubicTo(QPointF(14, 20), QPointF(30, 12), QPointF(54, 10))
        g.stroke(g.hi(A_BLUE))
        p.drawPath(path)
    elif name == "enhance":    # a sparkle: a large four-pointed star and a small one
        g.fill()
        for cx, cy, a, b in ((27.0, 36.0, 22.0, 6.0), (49.0, 15.0, 11.0, 3.0)):
            path = QPainterPath(QPointF(cx, cy - a))
            for i in range(1, 8):
                rr = a if i % 2 == 0 else b
                ang = math.radians(-90 + i * 45)
                path.lineTo(QPointF(cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
            path.closeSubpath()
            g.fill(g.hi(A_YELLOW) if a < 20 else ink)
            p.drawPath(path)
    elif name in ("contrast", "auto"):
        g.stroke()
        p.drawEllipse(r)
        path = QPainterPath()
        path.moveTo(32, 6)
        path.arcTo(r, 90, 180)
        path.closeSubpath()
        p.fillPath(path, QBrush(ink))
        if name == "auto":
            g.text(QRectF(30, 28, 30, 30), "A", 22, soft if not g.tiled else ink)
    elif name == "bright":
        g.fill(g.hi(A_YELLOW))
        p.drawEllipse(QPointF(32, 32), 11, 11)
        for i in range(8):
            a = math.radians(i * 45)
            g.line(32 + 19 * math.cos(a), 32 + 19 * math.sin(a), 32 + 26 * math.cos(a), 32 + 26 * math.sin(a))
    elif name == "negative":
        g.stroke(w=3.5)
        p.drawRoundedRect(r, 7, 7)
        half = QPainterPath()
        half.addRect(QRectF(32, 0, 32, 64))
        frame = QPainterPath()
        frame.addRoundedRect(r, 7, 7)
        p.fillPath(half & frame, QBrush(ink))
        g.fill(ink)
        p.drawPie(QRectF(20, 20, 24, 24), 90 * 16, 180 * 16)
        g.fill(hole)
        p.drawPie(QRectF(20, 20, 24, 24), 270 * 16, 180 * 16)
    elif name in ("flip_v", "flip_h"):    # a shape and its mirror image, either side of the axis
        if name == "flip_h":
            p.translate(32, 32)
            p.rotate(-90)
            p.translate(-32, -32)
        g.line(6, 32, 58, 32, g.hi(A_TEAL, soft), 3)
        g.fill()
        p.setPen(g.pen(w=3.5))
        p.drawPolygon(QPolygonF([QPointF(14, 24), QPointF(50, 24), QPointF(32, 6)]))
        g.stroke(w=3.5)
        p.drawPolygon(QPolygonF([QPointF(14, 40), QPointF(50, 40), QPointF(32, 58)]))
    elif name == "undo":
        g.stroke()
        path = QPainterPath(QPointF(16, 26))
        path.cubicTo(QPointF(26, 12), QPointF(52, 14), QPointF(50, 36))
        path.cubicTo(QPointF(48, 50), QPointF(30, 54), QPointF(22, 46))
        p.drawPath(path)
        g.arrow(QPointF(24, 30), QPointF(12, 22))
    elif name in ("rot_cw", "rot_ccw"):
        g.stroke()
        start = 60 if name == "rot_cw" else 120
        sweep = -270 if name == "rot_cw" else 270
        p.drawArc(QRectF(12, 12, 40, 40), start * 16, sweep * 16)
        end_ang = math.radians(start + sweep)
        tip = QPointF(32 + 20 * math.cos(end_ang), 32 - 20 * math.sin(end_ang))
        tangent = end_ang + (math.pi / 2 if name != "rot_cw" else -math.pi / 2)
        g.arrow(QPointF(tip.x() - 6 * math.cos(tangent), tip.y() + 6 * math.sin(tangent)), tip)
    elif name == "zoom":
        g.magnifier()
        g.line(17, 23, 33, 23, g.hi(A_BLUE, soft if not g.tiled else ink), 4)
        g.line(25, 15, 25, 31, g.hi(A_BLUE, soft if not g.tiled else ink), 4)
    elif name == "search":
        g.magnifier()
    elif name == "length":    # a ruler
        p.translate(32, 32)
        p.rotate(-30)
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(-28, -10, 56, 20), 4, 4)
        for i, x in enumerate((-18, -9, 0, 9, 18)):
            g.line(x, -10, x, -1 if i % 2 == 0 else -4, g.hi(A_YELLOW), w=3)
    elif name == "pin":       # 병변 핀: an arrow pointing at a spot on the retina (0.13.37: no map pin)
        g.fill(g.hi(A_PINK))
        p.drawEllipse(QPointF(15, 49), 6.5, 6.5)
        g.arrow(QPointF(54, 10), QPointF(23, 41), ink, head=17, w=5)
    elif name == "detach":    # 망막박리: the retina (in colour) lifted off the eye's wall
        g.stroke(w=4.5)
        p.drawArc(QRectF(8, 8, 48, 48), 0, 360 * 16)
        path = QPainterPath(QPointF(13, 20))
        path.cubicTo(QPointF(30, 22), QPointF(34, 40), QPointF(21, 51))
        g.stroke(g.hi(A_RETINA), w=5)
        p.drawPath(path)
    elif name == "profile":   # 단면: the eye's wall cut through (a bowl), the retina in colour over it
        g.stroke(w=4.5)
        bowl = QPainterPath(QPointF(8, 16))
        bowl.cubicTo(QPointF(10, 62), QPointF(54, 62), QPointF(56, 16))
        p.drawPath(bowl)
        up = QPainterPath(QPointF(11, 26))
        up.cubicTo(QPointF(22, 30), QPointF(26, 44), QPointF(36, 51))
        g.stroke(g.hi(A_RETINA), w=5)
        p.drawPath(up)
    elif name == "angle":
        g.line(10, 54, 56, 54)
        g.line(10, 54, 46, 12)
        g.stroke(g.hi(A_YELLOW, soft), 4)
        p.drawArc(QRectF(-12, 32, 44, 44), 0, 50 * 16)
    elif name == "cd":        # the disc and the cup in it (as measured: the disc line green, the cup yellow)
        g.stroke(g.hi(A_GREEN))
        p.drawEllipse(QPointF(32, 32), 24, 24)
        g.fill(g.hi(A_YELLOW, soft if not g.tiled else ink))
        p.drawEllipse(QPointF(32, 32), 11, 12)
    elif name == "text":
        g.line(14, 14, 50, 14, w=6.5)
        g.line(32, 14, 32, 52, w=6.5)
    elif name == "arrow":
        g.arrow(QPointF(52, 52), QPointF(14, 14), g.hi(A_YELLOW), head=15)
    elif name == "histogram":
        for i, h in enumerate((16, 30, 46, 36, 22, 12)):
            g.fill(g.hi(A_BLUE) if h == 46 else ink)
            p.drawRoundedRect(QRectF(7 + i * 8.6, 56 - h, 6.6, h), 2.5, 2.5)
    elif name == "equalize":
        g.fill()
        for i in range(6):
            p.drawRoundedRect(QRectF(7 + i * 8.6, 26, 6.6, 30), 2.5, 2.5)
        g.line(6, 16, 58, 16, soft, 3.5)
    elif name == "denoise":
        g.fill()
        for i, (x, y) in enumerate(((14, 16), (40, 12), (24, 30), (50, 34), (12, 46), (34, 50), (46, 22))):
            p.drawEllipse(QPointF(x, y), 3.5 if i % 2 else 2.5, 3.5 if i % 2 else 2.5)
        g.stroke(soft, 4)
        path = QPainterPath(QPointF(6, 40))
        path.cubicTo(QPointF(22, 28), QPointF(40, 50), QPointF(58, 36))
        p.drawPath(path)
    elif name == "original":  # the photo as it was taken: a frame with the fundus in it
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(6, 10, 52, 44), 7, 7)
        g.fill(g.hi(A_RETINA))
        p.drawEllipse(QPointF(32, 32), 13, 13)
    elif name == "fit":       # the corners of the screen, and the photo filling it
        g.stroke()
        for (x, y), (dx, dy) in (((8, 8), (1, 1)), ((56, 8), (-1, 1)), ((8, 56), (1, -1)), ((56, 56), (-1, -1))):
            path = QPainterPath(QPointF(x + 15 * dx, y))
            path.lineTo(x + 5 * dx, y)
            path.quadTo(x, y, x, y + 5 * dy)
            path.lineTo(x, y + 15 * dy)
            p.drawPath(path)
        g.fill(g.hi(A_RETINA, soft if not g.tiled else _with_alpha(ink, 235)))
        p.drawRoundedRect(QRectF(20, 20, 24, 24), 5, 5)
    elif name == "actual":
        g.text(r, "1:1", 28)
    elif name in ("prev", "next"):   # a chevron
        g.stroke(w=7.5)
        x0, x1 = (41, 21) if name == "prev" else (23, 43)
        path = QPainterPath(QPointF(x0, 11))
        path.lineTo(x1, 32)
        path.lineTo(x0, 53)
        p.drawPath(path)
    elif name == "simple":    # two photos side by side: OD | OS
        for x, c in ((5.0, QColor(64, 150, 255)), (34.0, QColor(255, 159, 28))):
            g.fill()
            p.drawRoundedRect(QRectF(x, 9, 25, 46), 6, 6)
            g.fill(c)
            p.drawEllipse(QPointF(x + 12.5, 32), 7, 7)
    elif name == "detail":    # one photo, large, looked at closely
        g.stroke(soft if not g.tiled else _with_alpha(ink, 190), 3.5)
        p.drawRoundedRect(QRectF(5, 7, 54, 48), 8, 8)
        g.stroke(w=4.5)
        p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 70))))
        p.drawEllipse(QPointF(28, 28), 11, 11)
        g.line(36.5, 36.5, 47, 47, w=6)
    elif name.startswith("multi"):   # a grid of photos (16 as 3 × 3: the cells stay readable)
        n = {"multi1": 1, "multi2": 2, "multi4": 2, "multi9": 3, "multi16": 3}.get(name, 2)
        g.fill()
        gap = 5.0
        cell = (50 - gap * (n - 1)) / n
        for i in range(n):
            for j in range(n):
                g.fill(g.hi(A_BLUE) if i == j == 0 else ink)     # (the photo picked)
                p.drawRoundedRect(QRectF(7 + i * (cell + gap), 7 + j * (cell + gap), cell, cell),
                                  cell * 0.24, cell * 0.24)
    elif name == "copy":
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(8, 8, 32, 36), 5, 5)
        p.setBrush(QBrush(hole))
        p.drawRoundedRect(QRectF(22, 20, 32, 36), 5, 5)
    elif name == "save":      # a tray and an arrow down into it
        g.arrow(QPointF(32, 6), QPointF(32, 38), g.hi(A_BLUE), head=12)
        g.stroke()
        path = QPainterPath(QPointF(8, 40))
        path.lineTo(8, 50)
        path.quadTo(8, 56, 14, 56)
        path.lineTo(50, 56)
        path.quadTo(56, 56, 56, 50)
        path.lineTo(56, 40)
        p.drawPath(path)
    elif name == "record":
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(6, 10, 40, 38), 6, 6)
        g.line(48, 38, 48, 60, g.hi(A_GREEN, soft), 5)
        g.line(37, 49, 59, 49, g.hi(A_GREEN, soft), 5)
    elif name == "explain":   # a screen on its stand with a play mark: 설명 모드
        g.stroke(w=4)
        p.drawRoundedRect(QRectF(6, 8, 52, 36), 5, 5)
        g.line(32, 44, 32, 54)
        g.line(20, 56, 44, 56)
        g.fill(g.hi(A_BLUE, soft))
        p.drawPolygon(QPolygonF([QPointF(27, 17), QPointF(42, 26), QPointF(27, 35)]))
    elif name == "explain_pins":   # 병변 표시: the screen of 설명 모드 with a pin's arrow on a spot
        g.stroke(w=4)
        p.drawRoundedRect(QRectF(6, 8, 52, 36), 5, 5)
        g.line(32, 44, 32, 54)
        g.line(20, 56, 44, 56)
        g.fill(g.hi(A_PINK, soft))
        p.drawEllipse(QPointF(20, 32), 5, 5)
        g.arrow(QPointF(48, 15), QPointF(27, 28), g.hi(A_PINK, soft), head=11, w=4)
    elif name == "explain_wide":   # 광각 비교: the small 45° field inside the wide one, opening out
        g.stroke(w=4)
        p.drawEllipse(QPointF(32, 32), 26, 26)
        g.stroke(g.hi(A_YELLOW, soft), 4)
        p.drawEllipse(QPointF(32, 32), 9, 9)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            g.arrow(QPointF(32 + 12 * dx, 32 + 12 * dy), QPointF(32 + 22 * dx, 32 + 22 * dy),
                    g.hi(A_YELLOW, soft), head=6, w=3)
    elif name == "print":
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(18, 6, 28, 18), 3, 3)
        g.fill()
        p.drawRoundedRect(QRectF(5, 20, 54, 28), 7, 7)
        p.setPen(g.pen(w=3.5))
        p.setBrush(QBrush(hole))
        p.drawRoundedRect(QRectF(17, 36, 30, 22), 3, 3)
        g.fill(hole)
        p.drawEllipse(QPointF(49, 28), 2.6, 2.6)
    elif name == "patient_add":   # a person (head · shoulders) and a plus: a patient typed in by hand
        g.stroke()
        p.drawEllipse(QPointF(25, 20), 11, 11)
        body = QPainterPath(QPointF(6, 56))
        body.cubicTo(QPointF(6, 38), QPointF(44, 38), QPointF(44, 56))
        p.drawPath(body)
        plus = g.hi(A_GREEN)
        g.line(49, 12, 49, 30, plus, 5)
        g.line(40, 21, 58, 21, plus, 5)
    elif name == "patient_move":   # a person and an arrow away: photos to another patient (0.13.51)
        g.stroke()
        p.drawEllipse(QPointF(22, 20), 10, 10)
        body = QPainterPath(QPointF(5, 56))
        body.cubicTo(QPointF(5, 38), QPointF(39, 38), QPointF(39, 56))
        p.drawPath(body)
        g.arrow(QPointF(38, 22), QPointF(59, 22), g.hi(A_BLUE), head=9, w=4.5)
    elif name in ("patient_edit", "patient_delete"):   # 환자 목록 (0.13.63): 정보 수정 · 환자 삭제
        g.stroke()
        p.drawEllipse(QPointF(24, 20), 11, 11)
        body = QPainterPath(QPointF(5, 56))
        body.cubicTo(QPointF(5, 38), QPointF(43, 38), QPointF(43, 56))
        p.drawPath(body)
        if name == "patient_delete":          # a person and a minus (as patient_add's plus)
            g.line(40, 21, 59, 21, g.hi(A_RED), 5.5)
        else:                                  # a person and a pencil writing beside them
            p.translate(48, 34)
            p.rotate(32)
            g.stroke(w=3.5)
            p.setBrush(QBrush(_with_alpha(ink, 70)))
            p.drawRoundedRect(QRectF(-5.5, -19, 11, 23), 2.5, 2.5)
            g.fill(g.hi(A_YELLOW))
            p.setPen(g.pen(g.hi(A_YELLOW), w=3))
            p.drawPolygon(QPolygonF([QPointF(-5.5, 4), QPointF(5.5, 4), QPointF(0, 15)]))
    elif name == "patient_merge":   # 환자 합치기 (0.13.63): two people, made one
        for cx in (17.0, 47.0):
            g.stroke(w=4)
            p.drawEllipse(QPointF(cx, 14), 8, 8)
            body = QPainterPath(QPointF(cx - 13, 38))
            body.cubicTo(QPointF(cx - 13, 24), QPointF(cx + 13, 24), QPointF(cx + 13, 38))
            p.drawPath(body)
        blue = g.hi(A_BLUE)
        g.line(17, 42, 32, 49, blue, 4.5)
        g.line(47, 42, 32, 49, blue, 4.5)
        g.arrow(QPointF(32, 48), QPointF(32, 62), blue, head=10, w=4.5)
    elif name == "worklist":  # 워크리스트 (0.13.63): the day's orders on a clipboard
        g.stroke(w=4)
        p.drawRoundedRect(QRectF(9, 10, 46, 50), 6, 6)
        g.fill()                                   # the clip, over the top of the board
        p.drawRoundedRect(QRectF(20, 4, 24, 12), 4, 4)
        for i, y in enumerate((28, 39, 50)):
            g.fill(g.hi(A_BLUE) if i == 0 else ink)
            p.drawEllipse(QPointF(19, y), 3.4, 3.4)
            g.line(28, y, 46, y, w=4)
    elif name == "close":     # 닫기 (0.13.63): a cross
        g.line(15, 15, 49, 49, w=6.5)
        g.line(49, 15, 15, 49, w=6.5)
    elif name == "star":      # ★ 즐겨찾기 (0.13.51)
        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad = 26 if i % 2 == 0 else 11
            pts.append(QPointF(32 + rad * math.cos(ang), 33 + rad * math.sin(ang)))
        p.setPen(g.pen(g.hi(A_YELLOW), w=3.5))
        p.setBrush(QBrush(g.hi(A_YELLOW, _with_alpha(ink, 70))))
        p.drawPolygon(QPolygonF(pts))
    elif name == "edit":      # a pencil
        p.translate(32, 32)
        p.rotate(45)
        g.stroke(w=3.5)
        p.setBrush(QBrush(_with_alpha(ink, 70)))
        p.drawRoundedRect(QRectF(-8, -30, 16, 40), 3, 3)
        g.line(-8, -20, 8, -20, w=3)
        g.fill(g.hi(A_YELLOW))
        p.setPen(g.pen(g.hi(A_YELLOW), w=3.5))
        p.drawPolygon(QPolygonF([QPointF(-8, 12), QPointF(8, 12), QPointF(0, 30)]))
    elif name == "folder":
        g.stroke(w=4)
        path = QPainterPath(QPointF(6, 18))
        path.lineTo(24, 18)
        path.lineTo(30, 24)
        path.lineTo(58, 24)
        path.lineTo(58, 52)
        path.lineTo(6, 52)
        path.closeSubpath()
        p.setBrush(QBrush(g.hi(A_YELLOW, _with_alpha(ink, 70), alpha=200)))
        p.drawPath(path)
    elif name == "import":
        g.arrow(QPointF(32, 6), QPointF(32, 40), g.hi(A_GREEN), head=12)
        g.line(8, 44, 8, 56, w=4)
        g.line(8, 56, 56, 56, w=4)
        g.line(56, 56, 56, 44, w=4)
    elif name in ("watch_on", "watch_off"):
        g.stroke()
        path = QPainterPath(QPointF(4, 32))
        path.cubicTo(QPointF(18, 12), QPointF(46, 12), QPointF(60, 32))
        path.cubicTo(QPointF(46, 52), QPointF(18, 52), QPointF(4, 32))
        p.drawPath(path)
        if g.accents:
            g.fill(QColor(A_GREEN if name == "watch_on" else A_RED))
        elif g.tiled:
            g.fill()
        else:
            p.setBrush(QBrush(QColor(40, 150, 90) if name == "watch_on" else QColor(200, 70, 60)))
        p.drawEllipse(QPointF(32, 32), 9, 9)
    elif name == "settings":  # a gear
        g.stroke(w=6)
        p.drawEllipse(QPointF(32, 32), 13, 13)
        for i in range(8):
            a = math.radians(i * 45 + 22.5)
            g.line(32 + 19 * math.cos(a), 32 + 19 * math.sin(a), 32 + 25 * math.cos(a), 32 + 25 * math.sin(a), w=7)
    elif name == "log":       # a list: a dot and a line, three times
        for y in (16, 32, 48):
            g.fill(g.hi(A_BLUE))
            p.drawEllipse(QPointF(11, y), 4.2, 4.2)
            g.line(23, y, 55, y, w=5.5)
    elif name == "tools":     # sliders: the image processing controls
        for y, x in ((14, 40), (32, 20), (50, 44)):
            g.line(6, y, 58, y, soft if not g.tiled else _with_alpha(ink, 170), 4)
            p.setPen(g.pen(g.hi(A_BLUE), w=3.5))
            p.setBrush(QBrush(g.hi(A_BLUE, ink if g.tiled else hole)))
            p.drawEllipse(QPointF(x, y), 7, 7)
    elif name == "annot_clear":   # an eraser over a line
        g.line(6, 57, 58, 57, soft, 3.5)
        g.stroke(w=3.5)
        p.setBrush(QBrush(_with_alpha(ink, 70)))
        p.drawPolygon(QPolygonF([QPointF(9, 39), QPointF(34, 10), QPointF(55, 28), QPointF(30, 54),
                                 QPointF(20, 54)]))
        p.setBrush(QBrush(g.hi(A_RED)))
        p.drawPolygon(QPolygonF([QPointF(9, 39), QPointF(22, 25), QPointF(41, 43), QPointF(30, 54),
                                 QPointF(20, 54)]))
    elif name == "exit":      # the power symbol
        g.stroke(g.hi(A_RED), w=6.5)
        p.drawArc(QRectF(10, 12, 44, 44), 125 * 16, 290 * 16)
        g.line(32, 6, 32, 30, g.hi(A_RED), w=6.5)
    elif name == "discpair":  # two optic discs side by side
        for cx in (17.0, 47.0):
            g.disc(cx, 32, 13, 5.5)
    elif name == "disc3d":    # 유두 3D (Detail, 0.13.68): the disc seen from the side — the retina a tilted sheet,
        p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 45), alpha=175)))    # the cup a hollow under it, "3D"
        g.p.setPen(g.pen(w=3.5))
        p.drawPolygon(QPolygonF([QPointF(3, 50), QPointF(15, 27), QPointF(61, 27), QPointF(49, 50)]))
        g.stroke(g.hi(A_GREEN), 3.5)
        p.setBrush(QBrush(g.hi(A_CUP, _with_alpha(ink, 90))))
        p.drawEllipse(QPointF(32, 38), 14, 6.5)
        hollow = QPainterPath(QPointF(24, 38))
        hollow.cubicTo(QPointF(25.5, 55), QPointF(38.5, 55), QPointF(40, 38))
        g.stroke(g.hi(A_YELLOW), 3.5)
        p.drawPath(hollow)
        g.text(QRectF(26, 0, 38, 25), "3D", 21, g.hi(A_BLUE))
    elif name == "glaucoma":  # one disc with a large cup
        g.stroke()
        p.drawEllipse(QPointF(32, 32), 24, 25)
        g.fill(g.hi(A_RETINA, _with_alpha(ink, 90), alpha=225))
        p.drawEllipse(QPointF(32, 32), 24, 25)
        g.fill(g.hi(A_CUP))
        p.drawEllipse(QPointF(32, 33), 13, 15)
    elif name == "montage":   # three overlapping photos of one eye, put together into one
        for cx, cy in ((20.0, 41.0), (44.0, 41.0), (32.0, 21.0)):
            g.stroke(w=3.5)
            p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 95), alpha=185)))
            p.drawEllipse(QPointF(cx, cy), 15, 15)
    elif name == "eye3d":     # the eyeball: a globe with its meridians, looking to the side
        g.stroke()
        p.drawEllipse(QPointF(32, 32), 25, 25)
        g.stroke(soft if not g.tiled else _with_alpha(ink, 190), 3)
        p.drawArc(QRectF(7, 21, 50, 22), 180 * 16, 180 * 16)
        p.drawArc(QRectF(20, 7, 24, 50), 90 * 16, 180 * 16)
        g.fill(g.hi(A_BLUE))
        p.drawEllipse(QPointF(43, 27), 8, 8)
    elif name == "pano3d":    # 파노라마 3D: the eyeball cut across, the retina at the back, its wide field fanned out, the slit
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 60), alpha=200)))
        p.drawChord(QRectF(7, 7, 50, 50), 0, 180 * 16)                   # the back half: the retina
        g.stroke()
        p.drawEllipse(QPointF(32, 32), 25, 25)
        g.stroke(g.hi(A_BLUE, ink), 4)
        p.drawLine(QPointF(32, 40), QPointF(13, 17))                     # 좌우 화각: the fan from the centre
        p.drawLine(QPointF(32, 40), QPointF(51, 17))
        p.drawArc(QRectF(22, 30, 20, 20), 50 * 16, 80 * 16)
        g.fill(g.hi(A_YELLOW, ink))
        p.drawRoundedRect(QRectF(39.5, 9, 6, 24), 3, 3)                   # the slit
    elif name == "spin":      # 3D 자동 회전: the eyeball, and an arrow going round it
        g.stroke(w=3.5)
        p.drawEllipse(QPointF(32, 32), 10.5, 10.5)
        g.fill(g.hi(A_BLUE, soft))
        p.drawEllipse(QPointF(28.5, 31), 4.5, 4.5)
        g.stroke(g.hi(A_BLUE, ink), 4.5)
        p.drawArc(QRectF(8, 8, 48, 48), 70 * 16, 265 * 16)
        g.arrow(QPointF(50.5, 47), QPointF(54.6, 41), g.hi(A_BLUE, ink), head=13, w=4.5)
    elif name == "reanalyse":  # 다시 분석: the optic disc found again — the disc, and an arrow going round the photo
        g.stroke(g.hi(A_BLUE, ink), 4.5)
        p.drawArc(QRectF(8, 8, 48, 48), 110 * 16, 290 * 16)
        g.arrow(QPointF(43, 9.5), QPointF(50, 14.5), g.hi(A_BLUE, ink), head=13, w=4.5)
        g.fill(g.hi(A_YELLOW, soft))
        p.drawEllipse(QPointF(32, 32), 8.5, 8.5)
    elif name == "slit_scan":  # 3D 슬릿 스캔: a slit of light across the retina, going on
        g.stroke(w=3.5)
        p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 50), alpha=190)))
        p.drawEllipse(QPointF(27, 32), 21, 21)
        g.fill(g.hi(A_YELLOW, ink))
        p.drawRoundedRect(QRectF(27, 6, 8, 52), 3.5, 3.5)
        g.arrow(QPointF(42, 32), QPointF(59, 32), g.hi(A_BLUE, ink), head=11, w=4.5)
    elif name == "scan_stop":  # 슬릿 스캔 멈춤
        g.fill(g.hi(A_RED, ink))
        p.drawRoundedRect(QRectF(14, 14, 36, 36), 7, 7)
    elif name in ("expand", "shrink"):   # 크게 보기 (to the corners) · 돌아가기 (back from them)
        for cx, cy in ((10, 10), (54, 10), (10, 54), (54, 54)):
            inner = QPointF(cx + (13 if cx < 32 else -13), cy + (13 if cy < 32 else -13))
            corner = QPointF(cx, cy)
            a, b = (inner, corner) if name == "expand" else (corner, inner)
            g.arrow(a, b, g.hi(A_BLUE, ink) if name == "expand" else ink, head=12, w=4.5)
    elif name == "eye_out":   # 3D 외부: the whole eyeball, seen from outside (its iris to the front)
        g.stroke()
        p.drawEllipse(QPointF(33, 32), 23, 23)
        g.fill(g.hi(A_BLUE, soft))
        p.drawEllipse(QPointF(25, 30), 11, 11)
        g.fill(hole)
        p.drawEllipse(QPointF(23, 30), 4.5, 4.5)
    elif name == "eye_in":    # 3D 내부: inside the eye — from the pupil (left) to the retina on the back wall
        g.stroke(soft if not g.tiled else _with_alpha(ink, 190), 3.5)
        p.drawArc(QRectF(9, 9, 46, 46), 150 * 16, 60 * 16)            # (the front of the globe, round the pupil)
        g.stroke(g.hi(A_RETINA), 6)
        p.drawArc(QRectF(9, 9, 46, 46), -78 * 16, 156 * 16)            # the retina, on the back half
        g.line(17, 32, 49, 17, g.hi(A_BLUE, ink), 3)
        g.line(17, 32, 49, 47, g.hi(A_BLUE, ink), 3)
        g.fill(g.hi(A_BLUE))
        p.drawEllipse(QPointF(16, 32), 5.5, 5.5)
    elif name == "view_one":  # 3D 한 장 (0.13.53): the eye alone on the page
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(6, 10, 52, 44), 6, 6)
        g.fill(g.hi(A_RETINA, soft))
        p.drawEllipse(QPointF(32, 32), 14, 14)
    elif name == "view_two":  # 3D 두 장: the eye, and the photo beside it (사진 나란히)
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(4, 10, 27, 44), 5, 5)
        p.drawRoundedRect(QRectF(33, 10, 27, 44), 5, 5)
        g.fill(g.hi(A_RETINA, soft))
        p.drawEllipse(QPointF(17.5, 32), 9, 9)
        g.fill(g.hi(A_BLUE, soft))
        p.drawEllipse(QPointF(46.5, 32), 9, 9)
    elif name in _GLAUCOMA:
        _draw_glaucoma(name, g)
    else:
        g.text(r, name[:2].upper(), 26)


# the buttons of 녹내장 분석 (glaucoma_dialog.py): drawn as the others, in the look "accent"
_GLAUCOMA = ("view2d", "view3d", "view_whole", "autofit", "contour", "cup_contour", "bends", "rock", "anaglyph", "stereo_sbs",
             "stereo_cross", "compare", "flick", "front", "tilt", "nerve", "xray", "pulse", "flash", "follow", "sectors", "vfgrid", "fovea", "align",
             "timeline", "swap", "depth_flip")


def _draw_glaucoma(name: str, g: _Glyph) -> None:
    p, ink, soft = g.p, g.ink, g.soft
    green, yellow, blue = g.hi(A_GREEN), g.hi(A_YELLOW), g.hi(A_BLUE, soft)
    if name == "view2d":         # the photo with the disc's line and the cup's, a point on it to drag
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(6, 8, 52, 48), 7, 7)
        g.stroke(green, 3.5)
        p.drawEllipse(QPointF(32, 33), 15, 16)
        g.stroke(yellow, 3.5)
        p.drawEllipse(QPointF(32, 34), 7, 8)
        g.fill(green)
        p.drawEllipse(QPointF(32, 17), 4, 4)
    elif name == "view3d":       # the disc as a tilted sheet with a hollow in it
        g.stroke(w=3.5)
        p.drawPolygon(QPolygonF([QPointF(4, 46), QPointF(18, 16), QPointF(60, 16), QPointF(46, 46)]))
        g.stroke(green, 3.5)
        p.drawEllipse(QPointF(32, 30), 14, 7.5)
        path = QPainterPath(QPointF(20, 31))
        path.cubicTo(QPointF(23, 50), QPointF(41, 50), QPointF(44, 31))
        g.stroke(yellow, 3.5)
        p.drawPath(path)
    elif name == "view_whole":   # the whole field as a bowl seen a little from the side, the disc in it
        p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 40), alpha=90)))
        g.stroke(w=3.5)
        p.drawEllipse(QPointF(32, 30), 27, 20)
        path = QPainterPath(QPointF(7, 33))
        path.cubicTo(QPointF(12, 58), QPointF(52, 58), QPointF(57, 33))
        g.stroke(w=3.5)
        p.drawPath(path)
        g.stroke(g.hi(A_RED, soft), 2.5)
        p.drawArc(QRectF(14, 18, 30, 22), 30 * 16, 120 * 16)
        g.stroke(green, 3)
        p.drawEllipse(QPointF(42, 31), 6, 5)
        g.fill(yellow)
        p.drawEllipse(QPointF(42, 31), 2.5, 2.2)
    elif name == "autofit":      # the disc found: a ring in the corners of a frame
        g.stroke(w=4)
        for (x, y), (dx, dy) in (((8, 8), (1, 1)), ((56, 8), (-1, 1)), ((8, 56), (1, -1)), ((56, 56), (-1, -1))):
            path = QPainterPath(QPointF(x + 12 * dx, y))
            path.lineTo(x + 4 * dx, y)
            path.quadTo(x, y, x, y + 4 * dy)
            path.lineTo(x, y + 12 * dy)
            p.drawPath(path)
        g.stroke(green, 4)
        p.drawEllipse(QPointF(32, 32), 15, 15)
        g.fill(yellow)
        p.drawEllipse(QPointF(32, 32), 6.5, 7)
    elif name in ("contour", "cup_contour"):   # lines of equal depth, one inside another (the cup's yellow)
        for i, (rx, ry) in enumerate(((26, 23), (18, 16), (10, 9))):
            cup = name == "cup_contour" and i == 1
            g.stroke(yellow if cup else (blue if i else ink), 4.5 if cup else 3)
            p.drawEllipse(QPointF(32, 33), rx, ry)
    elif name == "bends":        # a vessel stepping down into the cup, the bend ringed
        path = QPainterPath(QPointF(6, 12))
        path.lineTo(30, 28)
        path.lineTo(36, 56)
        g.stroke(g.hi(A_RED), 5)
        p.drawPath(path)
        g.stroke(g.hi(A_TEAL, soft), 4)
        p.drawEllipse(QPointF(30, 28), 11, 11)
    elif name == "rock":         # turning to and fro: an arc with an arrow at each end
        g.stroke(w=4.5)
        p.drawArc(QRectF(8, 14, 48, 40), 20 * 16, 140 * 16)
        for ang, turn in ((20, 1), (160, -1)):
            a = math.radians(ang)
            tip = QPointF(32 + 24 * math.cos(a), 34 - 20 * math.sin(a))
            g.arrow(QPointF(tip.x() + turn * 3, tip.y() - 6), tip, head=9)
        g.disc(32, 42, 9, 4)
    elif name == "anaglyph":     # red–cyan glasses
        for cx, c in ((18.0, QColor(255, 90, 80)), (46.0, QColor(70, 210, 230))):
            g.stroke(w=3.5)
            p.setBrush(QBrush(_with_alpha(c, 200) if g.accents else Qt.BrushStyle.NoBrush))
            p.drawRoundedRect(QRectF(cx - 12, 22, 24, 20), 7, 7)
        g.line(30, 30, 34, 30, w=3.5)
        g.line(6, 30, 2, 22, w=3.5)
        g.line(58, 30, 62, 22, w=3.5)
    elif name in ("stereo_sbs", "stereo_cross"):   # 평행 · 교차 (0.13.69): two pictures, the eyes' lines to them
        for x in (6.0, 36.0):
            g.stroke(w=3)
            p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 60), alpha=200)))
            p.drawRoundedRect(QRectF(x, 8, 22, 22), 5, 5)
        if name == "stereo_sbs":                     # straight ahead: each eye to its own
            g.line(17, 34, 17, 56, blue, w=3.5)
            g.line(47, 34, 47, 56, blue, w=3.5)
        else:                                        # crossed: each eye to the other's
            g.line(17, 34, 47, 56, blue, w=3.5)
            g.line(47, 34, 17, 56, blue, w=3.5)
    elif name == "compare":      # three views side by side
        for i, x in enumerate((4.0, 23.0, 42.0)):
            g.stroke(w=3)
            p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 60), alpha=200) if i == 1 else
                              _with_alpha(ink, 40)))
            p.drawRoundedRect(QRectF(x, 16, 18, 32), 4, 4)
    elif name in ("flick", "swap"):   # two photos in turn · their sides changed: two frames, arrows between
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(5, 18, 22, 28), 5, 5)
        p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 60), alpha=200)))
        p.drawRoundedRect(QRectF(37, 18, 22, 28), 5, 5)
        if name == "flick":
            path = QPainterPath(QPointF(16, 14))
            path.quadTo(QPointF(32, 2), QPointF(48, 14))
            g.stroke(blue, 3.5)
            p.drawPath(path)
            g.arrow(QPointF(44, 10), QPointF(48, 14), blue, head=8, w=3.5)
            path = QPainterPath(QPointF(48, 50))
            path.quadTo(QPointF(32, 62), QPointF(16, 50))
            g.stroke(blue, 3.5)
            p.drawPath(path)
            g.arrow(QPointF(20, 54), QPointF(16, 50), blue, head=8, w=3.5)
        else:
            g.arrow(QPointF(26, 9), QPointF(40, 9), blue, head=7, w=3)
            g.arrow(QPointF(38, 55), QPointF(24, 55), blue, head=7, w=3)
    elif name == "front":        # from the front: the photo as it is
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(10, 10, 44, 44), 6, 6)
        g.disc(32, 32, 12, 5)
    elif name == "tilt":         # from the side: the sheet slanted
        g.stroke(w=3.5)
        p.drawPolygon(QPolygonF([QPointF(6, 50), QPointF(20, 14), QPointF(58, 14), QPointF(44, 50)]))
        g.stroke(green, 3.5)
        p.drawEllipse(QPointF(32, 32), 10, 6)
    elif name == "nerve":        # strands running to the disc and out behind it
        for x, y in ((6, 8), (6, 32), (6, 56), (58, 8), (58, 56), (32, 4)):
            path = QPainterPath(QPointF(x, y))
            path.quadTo(QPointF((x + 32) / 2, (y + 30) / 2 + 4), QPointF(32, 30))
            g.stroke(g.hi(A_GREEN, soft), 2.5)
            p.drawPath(path)
        g.line(32, 30, 32, 60, w=6)
        g.disc(32, 30, 9, 4)
    elif name == "xray":         # see-through: a sheet, what lies behind it showing
        g.line(32, 8, 32, 60, g.hi(A_GREEN, soft), 5)
        g.stroke(w=3.5)
        p.setBrush(QBrush(_with_alpha(QColor(A_RETINA) if g.accents else ink, 110)))
        p.drawPolygon(QPolygonF([QPointF(6, 46), QPointF(18, 20), QPointF(58, 20), QPointF(46, 46)]))
    elif name == "pulse":        # a signal running along a strand
        path = QPainterPath(QPointF(4, 40))
        path.cubicTo(QPointF(20, 20), QPointF(40, 56), QPointF(60, 26))
        g.stroke(w=3.5)
        p.drawPath(path)
        g.fill(g.hi(A_YELLOW))
        p.drawEllipse(QPointF(33, 37), 7, 7)
    elif name == "flash":        # 빛 → 신호: light landing on the retina, the signal leaving along a strand
        for dx in (-13, 0, 13):
            g.line(22 + dx, 5, 22 + dx * 0.35, 24, g.hi(A_YELLOW), 3)
        path = QPainterPath(QPointF(4, 42))
        path.cubicTo(QPointF(20, 26), QPointF(40, 58), QPointF(60, 30))
        g.stroke(w=3.5)
        p.drawPath(path)
        g.fill(g.hi(A_YELLOW))
        p.drawEllipse(QPointF(22, 33), 7, 7)
    elif name == "follow":       # the grain read off the photo: three strands along it
        for dy in (-14, 0, 14):
            path = QPainterPath(QPointF(6, 34 + dy))
            path.cubicTo(QPointF(20, 22 + dy), QPointF(40, 46 + dy), QPointF(56, 30 + dy))
            g.stroke(g.hi(A_GREEN, soft) if dy == 0 else ink, 3.5)
            p.drawPath(path)
    elif name == "sectors":      # Garway-Heath: the ring round the disc cut into its parts
        colors = ("#e57373", "#ba68c8", "#81c784", "#64b5f6", "#ff8a65", "#ffd54f")
        for i, c in enumerate(colors):
            g.fill(QColor(c) if g.accents else _with_alpha(ink, 90 + 25 * (i % 3)))
            p.drawPie(QRectF(6, 6, 52, 52), (90 + i * 60) * 16, 56 * 16)
        g.fill(g.hole)
        p.drawEllipse(QPointF(32, 32), 13, 13)
    elif name == "vfgrid":       # the 24-2 field: a grid of points
        for i in range(5):
            for j in range(5):
                if (i in (0, 4) and j in (0, 4)):
                    continue
                g.fill(blue if j < 2 else g.hi(A_YELLOW, ink))
                p.drawEllipse(QPointF(10 + i * 11, 10 + j * 11), 3.2, 3.2)
    elif name == "fovea":        # the macula: a dark spot in a ring
        g.stroke(g.hi(A_YELLOW), 4)
        p.drawEllipse(QPointF(32, 32), 20, 20)
        g.fill()
        p.drawEllipse(QPointF(32, 32), 7, 7)
    elif name == "align":        # two photos laid on each other, a cross where they meet
        g.stroke(w=3.5)
        p.drawRoundedRect(QRectF(5, 5, 36, 36), 5, 5)
        g.stroke(blue, 3.5)
        p.drawRoundedRect(QRectF(23, 23, 36, 36), 5, 5)
        g.line(32, 24, 32, 40, g.hi(A_YELLOW), 3.5)
        g.line(24, 32, 40, 32, g.hi(A_YELLOW), 3.5)
    elif name == "timeline":     # photos along a line of time
        g.line(4, 52, 60, 52, soft, 3)
        for i, x in enumerate((6.0, 25.0, 44.0)):
            g.stroke(w=3)
            p.setBrush(QBrush(g.hi(A_RETINA, _with_alpha(ink, 60), alpha=120 + 50 * i)))
            p.drawRoundedRect(QRectF(x, 18, 15, 22), 4, 4)
            g.fill()
            p.drawEllipse(QPointF(x + 7.5, 52), 3, 3)
    elif name == "depth_flip":   # the hollow turned inside out: a dip and a rise, arrows between
        path = QPainterPath(QPointF(4, 22))
        path.cubicTo(QPointF(20, 22), QPointF(22, 34), QPointF(32, 34))
        path.cubicTo(QPointF(42, 34), QPointF(44, 22), QPointF(60, 22))
        g.stroke(w=3.5)
        p.drawPath(path)
        path = QPainterPath(QPointF(4, 50))
        path.cubicTo(QPointF(20, 50), QPointF(22, 38), QPointF(32, 38))
        path.cubicTo(QPointF(42, 38), QPointF(44, 50), QPointF(60, 50))
        g.stroke(blue, 3.5)
        p.drawPath(path)


def _tile(p: QPainter, top: QColor, bottom: QColor) -> None:
    """The rounded square under a glyph: a gradient, a light edge along the top, a soft sheen."""
    shape = QPainterPath()
    shape.addRoundedRect(TILE, TILE_RADIUS, TILE_RADIUS)
    grad = QLinearGradient(0, TILE.top(), 0, TILE.bottom())
    grad.setColorAt(0.0, top)
    grad.setColorAt(1.0, bottom)
    p.fillPath(shape, QBrush(grad))
    sheen = QLinearGradient(0, TILE.top(), 0, TILE.center().y())
    sheen.setColorAt(0.0, QColor(255, 255, 255, 46))
    sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.fillPath(shape, QBrush(sheen))
    edge = QLinearGradient(0, TILE.top(), 0, TILE.bottom())
    edge.setColorAt(0.0, QColor(255, 255, 255, 120))
    edge.setColorAt(0.35, QColor(255, 255, 255, 0))
    edge.setColorAt(1.0, QColor(0, 0, 0, 40))
    p.setPen(QPen(QBrush(edge), 1.2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(TILE.adjusted(0.6, 0.6, -0.6, -0.6), TILE_RADIUS - 0.6, TILE_RADIUS - 0.6)


def tile_colors(name: str) -> tuple[QColor, QColor]:
    """The gradient (top, bottom) of the tile under glyph ``name``."""
    key = "purple" if name.startswith("multi") else TILE_OF.get(name, "blue")
    top, bottom = TILES[key]
    return QColor(top), QColor(bottom)


def _flat_tile(p: QPainter, color: QColor) -> None:
    shape = QPainterPath()
    shape.addRoundedRect(TILE, TILE_RADIUS, TILE_RADIUS)
    p.fillPath(shape, QBrush(color))


def _glyph(p: QPainter, name: str, ink: QColor, soft: QColor, hole: QColor, scale: float, k: float,
           dy: float = 0.0, accents: bool = False) -> None:
    p.translate(32, 32 + dy)
    p.scale(scale, scale)
    p.translate(-32, -32)
    _draw(name, _Glyph(p, ink, soft, hole, k, tiled=True, accents=accents))


def _paint(p: QPainter, name: str, look: str) -> None:
    """Glyph ``name`` in look ``look`` on the 64-unit canvas."""
    white = QColor(255, 255, 255)
    if look == "mono":
        _glyph(p, name, MONO_INK, MONO_SOFT, PAGE, 0.92, 1.0)
    elif look == "accent":
        _glyph(p, name, MONO_INK, MONO_SOFT, PAGE, 0.92, 1.0, accents=True)
    elif look == "flat":
        flat = QColor(GROUPS[group_of(name)])
        _flat_tile(p, flat)
        _glyph(p, name, white, _with_alpha(white, 190), flat, 0.74, 1.15)
    else:                                  # "tile": a gradient colour tile, the glyph on it in white
        top, bottom = tile_colors(name)
        _tile(p, top, bottom)
        mid = QColor((top.red() + bottom.red()) // 2, (top.green() + bottom.green()) // 2,
                     (top.blue() + bottom.blue()) // 2)
        # the glyph a little below the middle of the tile is where the eye puts the middle
        _glyph(p, name, white, _with_alpha(white, 175), mid, GLYPH_SCALE, 1.3, dy=0.5)


@lru_cache(maxsize=None)
def _icon(name: str, look: str) -> QIcon:
    pm = QPixmap(S * PX, S * PX)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.scale(PX, PX)
    if look == "plain":
        _draw(name, _Glyph(p, INK, ACCENT, BG, 1.0, tiled=False))
    else:
        _paint(p, name, look)
    p.end()
    return QIcon(pm)


def icon(name: str, plain: bool = False, style: str | None = None) -> QIcon:
    """The icon of ``name``: in the look in use (``set_style``) or in ``style``; ``plain``: the glyph
    alone as a light line drawing, whatever the look."""
    return _icon(name, "plain" if plain else (style or _style))
