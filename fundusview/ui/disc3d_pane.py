"""유두 3D (0.13.68): Detail's 시신경 유두 pane with the disc turned as a surface — ``main_window._build_overview``.

The pane at the bottom right of Detail shows the optic disc flat (an ``ImageView``). With the [유두 3D]
button in its heading, a double click on it, or a double click on the disc of the big photo, the same
pane shows the disc seen at a slant instead (:class:`Disc3DView`): the shape estimated from the photo
the way 녹내장 분석's 3D tab does it (``disc3d.height_one_photo`` — 하이브리드 · 혈관 꺾임 · 밝기, 설정 → 일반),
the photo as processed on screen laid on it. A picture of the shape a viewer expects, not a measurement.

Nothing is worked out until it is asked for, so Detail costs nothing more with it off. On, the shape is
worked out once a photo (about 0.1 s, kept for the last few photos) and a turn is drawn in some 0.05 s
without OpenGL (``disc3d.render``); going through the photos with ◀ ▶ waits until they stop changing
(``DELAY_MS``), and while the disc is dragged round it is drawn smaller (``DRAG_PX``).

Drag: turn · wheel: nearer / farther · right click: the first slant again · double click: flat again.
"""
from __future__ import annotations

from collections import OrderedDict

import cv2
import numpy as np
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from .. import disc3d
from .image_view import to_qimage

FIELD = 3.5              # the picture is this many disc diameters across (녹내장 분석's 보통)
TEX_PX = 512             # … cut to this many pixels a side (the pane is small: 640 is not needed)
YAW, PITCH = -24.0, 30.0     # the first view: the disc at a slant, the cup's far wall in sight
RELIEF = 1.5             # depth as 녹내장 분석's 깊이 과장 150 %: in a pane this small the hollow reads at a glance
LIMIT = 65.0             # how far it turns (degrees)
TURN = 0.35              # degrees per pixel dragged
ZOOM, ZOOM_RANGE = 0.92, (0.55, 2.6)
DRAG_PX = 420            # while dragged: drawn at most this large (sharp again when let go)
MAX_PX = 900             # … and never larger than this
DELAY_MS = 120           # a new photo: worked out once the photos stop changing this long
SHAPES_KEPT = 6          # the shapes of the last photos, kept
BG = (12, 12, 13)        # the pane's own black (style.qss: QFrame#ovPane)
NO_DISC = "시신경 유두를 찾지 못했습니다\n큰 사진에서 오른쪽 클릭 → 시신경유두로 지정"
BADGE = "3D · 추정"


class Disc3DView(QWidget):
    """The optic disc of one photo as a turned surface. :meth:`set_disc` hands it the photo, its disc and
    the disc's size; the work is done when the view is on screen (and the photos have stopped changing)."""

    activated = Signal()         # double click (Detail: the flat picture again)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(60, 60)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)      # ← → stay the big photo's (the photo before / after)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.method = "hybrid"
        self._job: dict | None = None        # what to show, not worked out yet
        self._shown_key = None               # … and what is shown (its texture and shape below)
        self._shapes: OrderedDict = OrderedDict()   # (photo, disc, size, method) → heights
        self._tex: np.ndarray | None = None
        self._H: np.ndarray | None = None
        self._depth = 0.0
        self._field: tuple[float, float, float] | None = None   # (x, y, side) on the photo: what is turned
        self._image = None                   # the picture drawn last (QImage)
        self._note = ""                      # said instead, when there is nothing to turn
        self.yaw, self.pitch, self.zoom = YAW, PITCH, ZOOM
        self._drag = None                    # (x, y, yaw, pitch) where a drag began
        self._work = QTimer(self)
        self._work.setSingleShot(True)
        self._work.setInterval(DELAY_MS)
        self._work.timeout.connect(self._prepare)
        self._redraw = QTimer(self)          # (one drawing for many moves of the mouse)
        self._redraw.setSingleShot(True)
        self._redraw.setInterval(0)
        self._redraw.timeout.connect(self._render)

    # -- what is shown -----------------------------------------------------------------------------------
    def set_disc(self, image_id: int, texture: np.ndarray, shape_from: np.ndarray | None,
                 disc: tuple[float, float], disc_px: float, method: str = "hybrid") -> None:
        """The disc at ``disc`` (px), ``disc_px`` across, of photo ``image_id``: ``texture`` (the photo as
        shown — processed, filtered) is laid on the shape worked out from ``shape_from`` (the photo as taken,
        the same size; None: ``texture``)."""
        method = method if method in disc3d.METHODS else "hybrid"
        if shape_from is None or shape_from.shape[:2] != texture.shape[:2]:
            shape_from = texture
        side = FIELD * max(float(disc_px), 8.0)
        key = (image_id, round(float(disc[0]), 1), round(float(disc[1]), 1), round(side, 1), method)
        self.method = method
        self._note = ""
        self._field = (float(disc[0]) - side / 2.0, float(disc[1]) - side / 2.0, side)
        self._job = dict(key=key, texture=texture, shape_from=shape_from, disc=disc, side=side,
                         tex_id=(id(texture), texture.shape))
        if self._shown_key == (key, self._job["tex_id"]):
            self._job = None                 # (already so)
            return
        if self.isVisible():
            # the same photo (other processing, the method): at once — another photo: once browsing stops
            same = self._shown_key is not None and self._shown_key[0][0] == image_id
            self._work.start(0 if same else DELAY_MS)

    def clear(self, note: str = "") -> None:
        """Nothing to turn (no photo, or ``note``: why not)."""
        self._work.stop()
        self._job = None
        self._shown_key = None
        self._tex = self._H = self._image = None
        self._field = None
        self._note = note
        self.update()

    def has_image(self) -> bool:
        return self._image is not None or self._job is not None

    def pending(self) -> bool:
        """A photo handed in and not worked out yet."""
        return self._job is not None

    def field(self) -> tuple[float, float, float] | None:
        """``(x, y, side)``: the square of the photo (its pixels) that is turned — the frame on the big photo."""
        return self._field

    def reset_view(self) -> None:
        """The first slant (a right click)."""
        self.yaw, self.pitch, self.zoom = YAW, PITCH, ZOOM
        self._render()

    def set_view(self, yaw: float, pitch: float) -> None:
        self.yaw = max(-LIMIT, min(LIMIT, float(yaw)))
        self.pitch = max(-LIMIT, min(LIMIT, float(pitch)))
        self._redraw.start()

    def picture(self, side: int | None = None) -> np.ndarray | None:
        """The disc as turned now, ``side`` pixels square (default: as on screen) — or None."""
        self.flush()
        if self._tex is None:
            return None
        return disc3d.render(self._tex, self._H, self._depth, self.yaw, self.pitch,
                             out_px=int(side or self._side()), zoom=self.zoom, perspective=disc3d.VIEW_DIST,
                             background=BG)

    def flush(self) -> None:
        """Work out what was handed in now (not after ``DELAY_MS``)."""
        if self._job is not None:
            self._work.stop()
            self._prepare()

    # -- the work ----------------------------------------------------------------------------------------
    def _prepare(self) -> None:
        job, self._job = self._job, None
        if job is None:
            return
        cx, cy = job["disc"]
        tex = self._cut(job["texture"], cx, cy, job["side"])
        H = self._shapes.get(job["key"])
        if H is None:
            src = tex if job["shape_from"] is job["texture"] else self._cut(job["shape_from"], cx, cy, job["side"])
            H = disc3d.height_one_photo(src, 1.0 / FIELD, job["key"][-1])
            self._shapes[job["key"]] = H
            while len(self._shapes) > SHAPES_KEPT:
                self._shapes.popitem(last=False)
        else:
            self._shapes.move_to_end(job["key"])
        self._tex, self._H = tex, H
        self._depth = RELIEF * disc3d.DEPTH_DD * TEX_PX / FIELD
        self._shown_key = (job["key"], job["tex_id"])
        self._render()

    @staticmethod
    def _cut(rgb: np.ndarray, cx: float, cy: float, side: float) -> np.ndarray:
        """The square of ``side`` px round ``(cx, cy)`` (black beyond the photo, as ``glaucoma.crop_square``)
        at ``TEX_PX`` — cut from the array itself: a 25-megapixel photo is not copied whole for it."""
        n = max(8, int(round(side)))
        x0, y0 = int(round(cx - n / 2.0)), int(round(cy - n / 2.0))
        h, w = rgb.shape[:2]
        ax0, ay0, ax1, ay1 = max(x0, 0), max(y0, 0), min(x0 + n, w), min(y0 + n, h)
        out = np.zeros((n, n, 3), np.uint8)
        if ax1 > ax0 and ay1 > ay0:
            part = rgb[ay0:ay1, ax0:ax1]
            out[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0] = part[..., :3] if part.ndim == 3 else part[..., None]
        return cv2.resize(out, (TEX_PX, TEX_PX), interpolation=cv2.INTER_AREA if n > TEX_PX else cv2.INTER_LINEAR)

    def _side(self) -> int:
        """The picture's side in device pixels: the pane's shorter side."""
        return max(64, int(round(min(self.width(), self.height()) * self.devicePixelRatioF())))

    def _render(self) -> None:
        self._redraw.stop()
        if self._tex is None:
            self._image = None
            self.update()
            return
        side = min(self._side(), DRAG_PX if self._drag else MAX_PX)
        img = disc3d.render(self._tex, self._H, self._depth, self.yaw, self.pitch, out_px=side, zoom=self.zoom,
                            perspective=disc3d.VIEW_DIST, background=BG)
        self._image = to_qimage(img)
        self.update()

    # -- drawing -----------------------------------------------------------------------------------------
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(*BG))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = float(min(self.width(), self.height()))
        if self._image is not None:
            p.drawImage(QRectF((self.width() - side) / 2.0, (self.height() - side) / 2.0, side, side), self._image)
            f = QFont(self.font())
            f.setPixelSize(11)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(BADGE)
            box = QRectF(6, self.height() - 24, tw + 12, 18)        # (on the photo too: on a dark backing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(QColor(178, 184, 194))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, BADGE)
        elif self._note:
            f = QFont(self.font())
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(170, 176, 186))
            p.drawText(QRectF(10, 10, self.width() - 20, self.height() - 20),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._note)
        p.end()

    # -- the mouse ---------------------------------------------------------------------------------------
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self._tex is not None:
            pos = e.position()
            self._drag = (pos.x(), pos.y(), self.yaw, self.pitch)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif e.button() == Qt.MouseButton.RightButton:
            self.reset_view()                # (as on the 3D eye: a right click is the first view)
        e.accept()

    def mouseMoveEvent(self, e) -> None:
        if self._drag is not None:
            x0, y0, yaw, pitch = self._drag
            pos = e.position()
            self.set_view(yaw + (pos.x() - x0) * TURN, pitch - (pos.y() - y0) * TURN)
        e.accept()

    def mouseReleaseEvent(self, e) -> None:
        if self._drag is not None and e.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._render()                   # sharp again
        e.accept()

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.activated.emit()
        e.accept()

    def wheelEvent(self, e) -> None:
        steps = e.angleDelta().y() / 120.0
        if steps and self._tex is not None:
            self.zoom = max(ZOOM_RANGE[0], min(ZOOM_RANGE[1], self.zoom * 1.12 ** steps))
            self._redraw.start()
        e.accept()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self._tex is not None:
            self._redraw.start()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._job is not None:
            self._work.start(0)

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self._work.stop()                    # (worked out when it is shown again)

    def sizeHint(self) -> QSize:
        return QSize(320, 300)


__all__ = ["Disc3DView", "FIELD", "YAW", "PITCH"]
