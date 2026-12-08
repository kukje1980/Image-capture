"""광각 비교: the field of an ordinary 45° camera opening out to the whole wide-field photo, drawn on an
``ImageView`` (0.13.42 in the 설명 모드's 초광각 vs 일반 scene; 0.13.43 on the photo being looked at too).

A shade lies on the photo with a hole of the 45° outline's shape (fieldcompare.outline); the hole grows
from that field out to the whole photo, or back. The outline itself stays as a yellow line."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsPathItem

from . import motion

WIDEN, SHRINK, HOLD = 2.0, 0.9, 0.6        # seconds: opening out · closing in · 45° alone before it opens


class FieldOverlay:
    """``pts``: the 45° outline (n×2, pixels of the picture ``view`` shows — scale them first when the
    view shows a smaller copy); ``circle``: ``(cx, cy, r)``, the photo's round field in the same pixels
    when known — how far the hole has to open (else: to the picture's corners)."""

    def __init__(self, view, pts: np.ndarray, circle=None, done=None):
        self.view = view
        self._done = done
        pts = self._pts = np.asarray(pts, dtype=float)
        rect = self._rect = QRectF(view._pix.pixmap().rect())
        self._centre = pts.mean(axis=0)
        corners = np.array([[0, 0], [rect.width(), 0], [rect.width(), rect.height()], [0, rect.height()]], dtype=float)
        far = float(np.linalg.norm(corners - self._centre, axis=1).max())
        if circle is not None:
            far = min(far, float(np.hypot(circle[0] - self._centre[0], circle[1] - self._centre[1]) + circle[2]))
        near = float(np.linalg.norm(pts - self._centre, axis=1).min())
        self._reach = max(1.0, 1.05 * far / max(near, 1.0))      # the hole this many times as large: nothing shaded
        scene = view.scene()
        self.shade = QGraphicsPathItem()
        self.shade.setPen(QPen(Qt.PenStyle.NoPen))
        self.shade.setBrush(QBrush(QColor(0, 0, 0, 184)))        # (as fieldcompare.picture: 0.28 of the light left)
        self.shade.setZValue(50)
        scene.addItem(self.shade)
        self.ring = QGraphicsPathItem()
        pen = QPen(QColor(255, 220, 0), 3)
        pen.setCosmetic(True)
        self.ring.setPen(pen)
        self.ring.setZValue(51)
        ring = QPainterPath()
        ring.addPolygon(QPolygonF([QPointF(float(x), float(y)) for x, y in pts]))
        ring.closeSubpath()
        self.ring.setPath(ring)
        scene.addItem(self.ring)
        self.open = 1.0                         # how far the field is open: 0 = the 45° field … 1 = all of it
        self._from = self._to = 1.0
        self._tween = motion.Tween(self._tick, WIDEN, motion.ease_in_out, done=self._ended)
        self.draw(1.0)

    def draw(self, k: float) -> None:
        """The shade with its hole ``k`` of the way open (0: the 45° field, 1: no shade)."""
        self.open = k = min(1.0, max(0.0, float(k)))
        if k >= 1.0:
            self.shade.setVisible(False)
            return
        scale = self._reach ** k                                  # (even steps to the eye: the hole doubles, doubles…)
        hole = self._centre + (self._pts - self._centre) * scale
        path, cut = QPainterPath(), QPainterPath()
        path.addRect(self._rect)
        cut.addPolygon(QPolygonF([QPointF(float(x), float(y)) for x, y in hole]))
        cut.closeSubpath()
        self.shade.setPath(path.subtracted(cut))                  # (nothing of it outside the photo)
        self.shade.setVisible(True)

    def _tick(self, t: float) -> None:
        self.draw(self._from + (self._to - self._from) * t)

    def _ended(self) -> None:
        if self._done is not None:
            self._done()

    def running(self) -> bool:
        return self._tween.running()

    def go(self, to: float, animate: bool = True) -> None:
        """Open (1) or close (0) from where it is."""
        self._tween.stop()
        self._from, self._to = self.open, float(to)
        if not animate or self._from == self._to:
            self.draw(self._to)
            return
        self._tween._easing = motion.ease_in_out
        self._tween.start((WIDEN if to >= 0.5 else SHRINK) * abs(self._to - self._from))

    def play(self) -> None:
        """The 45° field alone for a moment, then it opens out to the whole photo."""
        self._tween.stop()
        self.draw(0.0)
        self._from, self._to = 0.0, 1.0
        total = HOLD + WIDEN
        hold = HOLD / total
        self._tween._easing = lambda t: motion.ease_in_out(max(0.0, (t - hold) / (1.0 - hold)))
        self._tween.start(total)

    def finish(self) -> None:
        self._tween.finish()

    def remove(self) -> None:
        """Off the photo (the view may be gone already)."""
        self._tween.stop()
        for item in (self.shade, self.ring):
            try:
                if item.scene() is not None:
                    item.scene().removeItem(item)
            except RuntimeError:
                pass
