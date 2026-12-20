"""Detail의 의심 부위 (0.13.91, ``fundusview/lesions.py``): the places a learned model takes for a lesion, framed on
the big photo and enlarged in a pane under 황반 · 시신경 유두.

* :class:`SpotFinder` reads a photo off the window (a worker thread: 0.1 s for a 45° photo, a few seconds for a
  176° one) and keeps what it found for the photos seen (the model's answer for one photo never changes) — and the
  diseases the photo as a whole is suspected of (``diseasenet``: 병적 근시 · 망막색소변성 · 시신경유두부종);
* :class:`SpotMarks` marks them on the big photo (only when asked — [표시]) — one mark a group of spots
  near one another, in the colour of its most certain kind, numbered as the pane steps through them: outlined
  arrows (default), corner brackets, thin frames or the numbers only — none drawn over the place itself.
"""
from __future__ import annotations

import math
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainterPath, QPainterPathStroker, QPen, QTransform
from PySide6.QtWidgets import QGraphicsPathItem, QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem

from .. import diseasenet, lesions

from ..lesions import GROUP_DEG, GROUP_MAX_DEG, describe, view_rect  # noqa: F401  (main_window takes them from here)

KEEP = 64               # photos whose spots are kept


def kind_color(kind: str) -> QColor:
    k = lesions.KIND.get(kind)
    return QColor(*(k.color if k else (255, 255, 255)))


class SpotFinder(QObject):
    """Finds the spots of photos on a worker thread — ``found(image id, spots, key)`` in the GUI thread."""
    found = Signal(int, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fundus-spots")
        self._done: OrderedDict = OrderedDict()     # key → spots
        self._dx: dict = {}                         # key → the diseases suspected (diseasenet.find)
        self._busy: set = set()

    @staticmethod
    def key(image_id: int, circle, tmax: float, avoid) -> tuple:
        r = lambda v: None if v is None else tuple(round(float(a), 1) for a in v)  # noqa: E731
        return (int(image_id), r(circle), round(float(tmax), 2), r(avoid))

    def known(self, key):
        """The spots kept for ``key`` (None: not looked for yet)."""
        got = self._done.get(key)
        if got is not None:
            self._done.move_to_end(key)
        return got

    def request(self, key, rgb: np.ndarray, circle, tmax: float, avoid) -> bool:
        """Look (once); False when the answer is already kept or being worked out."""
        if key in self._done or key in self._busy:
            return False
        self._busy.add(key)
        self._pool.submit(self._run, key, rgb, circle, tmax, avoid)
        return True

    def _run(self, key, rgb, circle, tmax, avoid) -> None:
        try:
            spots = lesions.find(rgb, circle, tmax, avoid=avoid)
        except Exception:  # noqa: BLE001 — nothing is marked
            spots = []
        try:                          # (the photo-level heads: worked out with the places, on the same thread)
            self._dx[key] = diseasenet.find(rgb, circle, tmax)
        except Exception:  # noqa: BLE001 — nothing is said
            self._dx[key] = []
        try:
            self.found.emit(key[0], spots, key)
        except RuntimeError:          # the window is gone
            pass

    def suspects(self, key) -> list:
        """The diseases the photo of ``key`` is suspected of (``diseasenet.Suspect``, the most certain first)."""
        return list(self._dx.get(key) or [])

    def keep(self, key, spots) -> None:
        self._busy.discard(key)
        self._done[key] = spots
        self._done.move_to_end(key)
        while len(self._done) > KEEP:
            gone, _ = self._done.popitem(last=False)
            self._dx.pop(gone, None)

    def forget(self, image_id: int) -> None:
        for k in [k for k in self._done if k[0] == image_id]:
            del self._done[k]
        for k in [k for k in self._dx if k[0] == image_id]:
            self._dx.pop(k, None)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


STYLES = (("arrow", "화살표 (테두리만)"), ("corners", "모서리"), ("box", "네모 (얇게)"), ("number", "번호만"))
STYLE_KEYS = tuple(k for k, _ in STYLES)
ARROW_PX = 26           # an arrow's length on the screen (whatever the zoom) …
ARROW_GAP = 3           # … its tip this far off the frame: nothing is drawn over the place itself
NUMBER_PX = 10          # the numbers' size on the screen


def _unit(dx: float, dy: float) -> tuple[float, float]:
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-6 else (-math.sqrt(0.5), -math.sqrt(0.5))   # from the upper left


def _edge(r: QRectF, ux: float, uy: float) -> QPointF:
    """Where a ray from the frame's centre along (ux, uy) leaves the frame."""
    hw, hh = r.width() / 2.0, r.height() / 2.0
    t = min(hw / abs(ux) if abs(ux) > 1e-9 else math.inf, hh / abs(uy) if abs(uy) > 1e-9 else math.inf)
    c = r.center()
    return QPointF(c.x() + ux * t, c.y() + uy * t)


class SpotMarks:
    """The marks of the groups on a scene (the big photo's), numbered — drawn so the photo stays readable:

    * ``arrow`` (default): an arrow drawn as its outline only, from outside pointing at the place (from the side away from the
      photo's centre, so it lies towards the edge, not over the macula); its tip stops short of the frame;
    * ``corners``: four short corner brackets round the place; ``box``: a thin frame; ``number``: the number only.

    The group shown in the pane is drawn stronger (solid, more opaque) than the others. Numbers, arrows and
    corner pens keep their screen size whatever the zoom."""

    def __init__(self, scene: QGraphicsScene):
        self.scene = scene
        self.items: list = []
        self.rects: list[QRectF] = []
        self.arrows: list[tuple[QPointF, float, float]] = []      # a group: (tip on its frame, outward ux, uy)
        self.outlines: dict[int, QPainterPath] = {}               # a detached retina's group: its range's outline
        self.style = "arrow"

    def clear(self) -> None:
        for it in self.items:
            try:
                self.scene.removeItem(it)
            except RuntimeError:
                pass
        self.items, self.rects, self.arrows, self.outlines = [], [], [], {}

    def _add(self, item, visible: bool, z: float) -> None:
        item.setZValue(z)
        item.setVisible(visible)
        self.scene.addItem(item)
        self.items.append(item)

    @staticmethod
    def _number(text: str, col: QColor, current: bool, parent=None) -> QGraphicsRectItem:
        """A small tag: the number in white on a see-through dark ground (readable on any fundus colour, a few
        pixels big), edged in the kind's colour; the place in the pane's tag edged in white."""
        font = QFont()
        font.setBold(True)
        font.setPixelSize(NUMBER_PX)
        num = QGraphicsSimpleTextItem(text)
        num.setFont(font)
        num.setBrush(QBrush(QColor(255, 255, 255)))
        b = num.boundingRect()
        tag = QGraphicsRectItem(QRectF(0, 0, b.width() + 4, b.height()), parent)
        tag.setData(0, "tag")
        tag.setBrush(QBrush(QColor(0, 0, 0, 150 if current else 110)))
        edge = QColor(255, 255, 255, 230) if current else QColor(col.red(), col.green(), col.blue(), 200)
        pen = QPen(edge, 1.0)
        pen.setCosmetic(True)
        tag.setPen(pen)
        num.setParentItem(tag)
        num.setPos(2, 0)
        return tag

    def show(self, groups, current: int, visible: bool, px_per_deg: float, style: str = "arrow",
             centre: tuple[float, float] | None = None, names: bool = False) -> None:
        """``centre``: the photo's centre (the arrows come from the side away from it); default the scene's.
        ``names``: the most certain kind's name by the number ("3 출혈"), and the kinds in the tooltip."""
        self.clear()
        self.style = style if style in STYLE_KEYS else "arrow"
        pad = max(0.25 * px_per_deg, 3.0)
        if centre is None:
            c = self.scene.sceneRect().center()
            centre = (c.x(), c.y())
        for i, g in enumerate(groups):
            x, y, w, h = lesions.bounds(g)
            r = QRectF(x - pad, y - pad, w + 2 * pad, h + 2 * pad)
            self.rects.append(r)
            col = kind_color(max(g, key=lambda s: s.score).kind)
            on = i == current
            tip = f"{i + 1}. {describe(g)} (의심 — 확인 필요)" if names else f"{i + 1}. 의심 부위 (확인 필요)"
            label = f"{i + 1} {lesions.KIND[lesions.top_kind(g)].name}" if names else str(i + 1)
            ux, uy = _unit(r.center().x() - centre[0], r.center().y() - centre[1])
            edge = _edge(r, ux, uy)
            self.arrows.append((edge, ux, uy))
            line = next((s.outline for s in g if s.kind == lesions.RD.key and s.outline), None)
            if line:                      # a detached retina: its range's outline, whatever the look (see _outline)
                self._outline(i, line, col, on, label, tip, visible)
                continue
            if self.style == "arrow":
                self._arrow(edge, ux, uy, col, on, label, tip, visible)
                continue
            if self.style == "box":
                item = QGraphicsRectItem(r)
                c = QColor(col)
                c.setAlpha(230 if on else 170)
                pen = QPen(c, 1.8 if on else 1.0, Qt.PenStyle.SolidLine if on else Qt.PenStyle.DashLine)
            elif self.style == "corners":
                item = QGraphicsPathItem(self._corners(r))
                c = QColor(col)
                c.setAlpha(240 if on else 190)
                pen = QPen(c, 2.2 if on else 1.4)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            else:
                item = None
            if item is not None:
                pen.setCosmetic(True)
                item.setPen(pen)
                item.setToolTip(tip)
                self._add(item, visible, 31 if on else 29)
            num = self._number(label, col, on)
            num.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            num.setPos(QPointF(r.right(), r.top()))  # by the frame's corner, off the place itself
            num.setToolTip(tip)
            self._add(num, visible, 32)

    def _outline(self, i: int, line, col: QColor, on: bool, label: str, tip: str, visible: bool) -> None:
        """A detached retina: the outline of its range, thin and dashed (a frame or an arrow round a range as wide as
        the photo says nothing), its number at the top of it."""
        path = QPainterPath(QPointF(*line[0]))
        for x, y in line[1:]:
            path.lineTo(QPointF(x, y))
        path.closeSubpath()
        self.outlines[i] = path
        item = QGraphicsPathItem(path)
        c = QColor(col)
        c.setAlpha(235 if on else 170)
        pen = QPen(c, 1.8 if on else 1.2, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        item.setPen(pen)
        item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        item.setToolTip(tip)
        self._add(item, visible, 30)
        top = min(line, key=lambda p: (p[1], p[0]))
        num = self._number(label, col, on)
        num.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        num.setPos(QPointF(*top))
        num.setToolTip(tip)
        self._add(num, visible, 32)

    @staticmethod
    def _corners(r: QRectF) -> QPainterPath:
        k = max(min(r.width(), r.height()) * 0.28, 1.0)
        path = QPainterPath()
        for (cx, cy, sx, sy) in ((r.left(), r.top(), 1, 1), (r.right(), r.top(), -1, 1),
                                 (r.right(), r.bottom(), -1, -1), (r.left(), r.bottom(), 1, -1)):
            path.moveTo(cx + sx * k, cy)
            path.lineTo(cx, cy)
            path.lineTo(cx, cy + sy * k)
        return path

    def _arrow(self, edge: QPointF, ux: float, uy: float, col: QColor, on: bool, label: str, tip: str,
               visible: bool) -> None:
        """An outlined arrow in screen pixels, its tip ARROW_GAP off ``edge`` and pointing back along (ux, uy)."""
        length = ARROW_PX * (1.15 if on else 1.0)
        head, half, shaft = 10.0, 5.5, 1.6
        # the arrow drawn along +x (tail at 0, tip at length), then turned to point along (-ux, -uy)
        path = QPainterPath()
        path.moveTo(0, -shaft)
        path.lineTo(length - head, -shaft)
        path.lineTo(length - head, -half)
        path.lineTo(length, 0)
        path.lineTo(length - head, half)
        path.lineTo(length - head, shaft)
        path.lineTo(0, shaft)
        path.closeSubpath()
        ang = math.degrees(math.atan2(-uy, -ux))
        tr = QTransform().rotate(ang)
        path = tr.map(path)
        off = ARROW_GAP + length                       # the tail: out from the frame along (ux, uy)
        path.translate(ux * off, uy * off)
        # the outline only — the photo shows through it — in the kind's colour over a faint dark edge (readable on
        # any fundus colour); the place in the pane's a little brighter and thicker
        item = QGraphicsPathItem(path)
        item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        c = QColor(col)
        c.setAlpha(245 if on else 175)
        pen = QPen(c, 1.7 if on else 1.2)
        pen.setCosmetic(True)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        item.setPen(pen)
        halo = QGraphicsPathItem(path, item)
        halo.setFlag(QGraphicsPathItem.GraphicsItemFlag.ItemStacksBehindParent, True)
        hp = QPen(QColor(0, 0, 0, 110 if on else 80), 3.2 if on else 2.6)
        hp.setCosmetic(True)
        hp.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        halo.setPen(hp)
        halo.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        item.setFlag(QGraphicsPathItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        item.setPos(edge)
        item.setToolTip(tip)
        self._add(item, visible, 31 if on else 29)
        num = self._number(label, col, on, parent=item)  # at the tail, beyond it (device pixels, as the arrow)
        b = num.rect()
        tail = off + 4.0
        num.setPos(ux * tail - b.width() / 2.0 + ux * b.width() / 2.0, uy * tail - b.height() / 2.0 + uy * b.height() / 2.0)
        num.setToolTip(tip)

    def set_visible(self, on: bool) -> None:
        for it in self.items:
            it.setVisible(on)

    def hit(self, x: float, y: float, reach: float = 0.0, px: float = 1.0) -> int | None:
        """The group whose frame holds (x, y) — the smallest such (groups can overlap) — or, with the arrows, the
        group whose arrow is under (x, y). ``px``: scene units a screen pixel (1 / zoom)."""
        best, area = None, math.inf
        for i, r in enumerate(self.rects):
            if i in self.outlines:
                continue                  # a detached retina is taken on its outline (below), not all over its range
            rr = r.adjusted(-reach, -reach, reach, reach)
            if rr.contains(QPointF(x, y)) and r.width() * r.height() < area:
                best, area = i, r.width() * r.height()
        if best is not None:
            return best
        for i, path in self.outlines.items():
            stroker = QPainterPathStroker()
            stroker.setWidth(2.0 * max(reach, 6.0 * px))
            if stroker.createStroke(path).contains(QPointF(x, y)):
                return i
        if self.style != "arrow":
            return best
        near, best_d = None, (8.0 * px)
        for i, (edge, ux, uy) in enumerate(self.arrows):
            if i in self.outlines:
                continue                  # (no arrow drawn)
            ax, ay = edge.x() + ux * ARROW_GAP * px, edge.y() + uy * ARROW_GAP * px
            L = ARROW_PX * 1.15 * px
            t = max(0.0, min(L, (x - ax) * ux + (y - ay) * uy))
            d = math.hypot(x - (ax + ux * t), y - (ay + uy * t))
            if d <= best_d:
                near, best_d = i, d
        return near
