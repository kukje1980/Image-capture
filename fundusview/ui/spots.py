"""Detail의 의심 부위 (0.13.85, ``fundusview/lesions.py``): the places a learned model takes for a lesion, framed on
the big photo and enlarged in a pane under 황반 · 시신경 유두.

* :class:`SpotFinder` reads a photo off the window (a worker thread: 0.1 s for a 45° photo, a few seconds for a
  176° one) and keeps what it found for the photos seen (the model's answer for one photo never changes);
* :class:`SpotMarks` draws the frames on the big photo — one a group of spots near one another, in the colour of
  its most certain kind, numbered as the pane steps through them; the group shown in the pane drawn solid.
"""
from __future__ import annotations

import math
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPen
from PySide6.QtWidgets import QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem

from .. import lesions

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
        try:
            self.found.emit(key[0], spots, key)
        except RuntimeError:          # the window is gone
            pass

    def keep(self, key, spots) -> None:
        self._busy.discard(key)
        self._done[key] = spots
        self._done.move_to_end(key)
        while len(self._done) > KEEP:
            self._done.popitem(last=False)

    def forget(self, image_id: int) -> None:
        for k in [k for k in self._done if k[0] == image_id]:
            del self._done[k]

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class SpotMarks:
    """The frames of the groups on a scene (the big photo's): numbered, the current one solid."""

    def __init__(self, scene: QGraphicsScene):
        self.scene = scene
        self.items: list = []
        self.rects: list[QRectF] = []

    def clear(self) -> None:
        for it in self.items:
            try:
                self.scene.removeItem(it)
            except RuntimeError:
                pass
        self.items, self.rects = [], []

    def show(self, groups, current: int, visible: bool, px_per_deg: float) -> None:
        self.clear()
        pad = max(0.25 * px_per_deg, 3.0)
        font = QFont()
        font.setBold(True)
        font.setPixelSize(max(12, int(round(1.1 * px_per_deg))))
        for i, g in enumerate(groups):
            x, y, w, h = lesions.bounds(g)
            r = QRectF(x - pad, y - pad, w + 2 * pad, h + 2 * pad)
            self.rects.append(r)
            col = kind_color(max(g, key=lambda s: s.score).kind)
            on = i == current
            item = QGraphicsRectItem(r)
            pen = QPen(col, 2.6 if on else 1.4, Qt.PenStyle.SolidLine if on else Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            item.setPen(pen)
            item.setZValue(31 if on else 29)
            item.setVisible(visible)
            item.setToolTip(f"{i + 1}. {describe(g)} (의심 — 확인 필요)")
            self.scene.addItem(item)
            self.items.append(item)
            num = QGraphicsSimpleTextItem(str(i + 1))
            num.setFont(font)
            num.setBrush(QBrush(col))
            outline = QPen(QColor(0, 0, 0, 200), 0)
            num.setPen(outline)
            num.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            num.setPos(QPointF(r.right(), r.top()))
            num.setZValue(32)
            num.setVisible(visible)
            self.scene.addItem(num)
            self.items.append(num)

    def set_visible(self, on: bool) -> None:
        for it in self.items:
            it.setVisible(on)

    def hit(self, x: float, y: float, reach: float = 0.0) -> int | None:
        """The group whose frame holds (x, y) — the smallest such (groups can overlap)."""
        best, area = None, math.inf
        for i, r in enumerate(self.rects):
            rr = r.adjusted(-reach, -reach, reach, reach)
            if rr.contains(QPointF(x, y)) and r.width() * r.height() < area:
                best, area = i, r.width() * r.height()
        return best
