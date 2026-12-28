"""2D image viewer with VK-2 style tools.

Mouse
  * **only the wheel zooms** (at the cursor; a Mac trackpad pinch the same) — no
    drag changes the zoom.
  * **a left drag moves the photo** (확대/축소, the starting tool in every view, and
    이동); the middle button moves it with any tool. A right click opens the menu.
  * **a double click turns the loupe on** (확대/축소 · 이동 tools, views with
    ``dblclick_loupe``: 비교): it follows the mouse — through drags and zooms too —
    until the next double click or Esc. With ``dblclick_leaves`` (Detail's big photo) a
    double click only says so (``activated``: Detail is left); elsewhere it fits.
  * with ``hover_loupe`` (Simple · Multi cells, Detail's big photo) the loupe is under the mouse
    whenever it is over the whole photo (not zoomed yet), no button needed.
  * left button depends on the active tool: 확대/축소 · 이동 (default, above),
    길이 / 각도 / C/D 비 (길이·면적) measurements, 글자 / 화살표+글자 annotations, 병변 핀.

Zooming in shows a mini-map (미니맵) in the top-right corner: the whole photo
with the visible part framed; click or drag in it to move there. Keys: + / −
zoom at the cursor, 0 fit, 1 100%. ``zoom_to_rect`` zooms onto a region
(e.g. the posterior pole or one periphery of an ultra-wide-field photo).

Lengths are shown in pixels and — through the image's eye geometry
(``measure.Geometry``) — in retinal degrees and millimetres. Flips and
rotation are view transforms, so measurements and annotations stay attached
to the image; labels are counter-rotated to stay readable.
"""
from __future__ import annotations

import math
import sys

import numpy as np
from PySide6.QtCore import QEvent, QLineF, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction, QBrush, QColor, QCursor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform,
)
from PySide6.QtWidgets import (
    QGraphicsEllipseItem, QGraphicsItem, QGraphicsLineItem, QGraphicsOpacityEffect,
    QGraphicsPathItem, QGraphicsPixmapItem,
    QGraphicsPolygonItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QInputDialog, QLabel, QMenu,
    QWidget,
)

from .. import measure
from ..imaging import cv2 as _cv2
from . import motion
from .widgets import DOUBLE_MS, RoundCorners, pin_arrow, pin_tail, to_segment

TOOLS = {
    "zoom": "확대/축소", "length": "길이 측정", "angle": "각도 측정",
    "cd_length": "C/D 비 (길이)", "cd_area": "C/D 비 (면적)", "text": "글자 입력", "arrow": "화살표+글자",
    "pin": "병변 핀",
}
TOOL_HINTS = {
    "pin": "클릭한 곳에 핀 — 시계 방향과 유두에서의 거리가 붙습니다 · 핀을 다시 클릭하면 지워집니다 "
           "(Ctrl+Z: 되돌리기) · 핀을 오른쪽 클릭: 메모 · 지우기",
    # (0.13.90: not 더블클릭: 돋보기 — a double click goes to another view on every page; the loupe is the left
    #  button held down while the whole photo is shown)
    "zoom": "휠: 확대·축소 (커서 위치 중심) · 드래그: 이동 · 왼쪽 버튼을 누르고 있으면 돋보기 · 0: 화면 맞춤",
    "length": "드래그해서 길이 측정 (px · 망막 각도 · mm)",
    "angle": "세 점 클릭 (가운데 점이 꼭짓점)",
    "cd_length": "① 시신경 함몰(cup) 지름을 드래그 → ② 유두(disc) 지름을 드래그",
    "cd_area": "① cup 둘레를 클릭(최대 12점, 더블클릭/Enter로 닫기) → ② disc 둘레",
    "text": "클릭한 곳에 글자 입력",
    "arrow": "드래그해서 화살표 → 글자 입력",
}
YELLOW, CYAN = QColor(255, 214, 64), QColor(110, 215, 255)
CAPTION = QColor(242, 242, 247, 225)   # the labels on the photo (photo number, eye): quiet, not the VK-2 green


def to_qimage(rgb: np.ndarray) -> QImage:
    rgb = np.ascontiguousarray(rgb[..., :3], dtype=np.uint8)
    h, w = rgb.shape[:2]
    img = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888)
    return img.copy()  # own the buffer


def to_pixmap(rgb: np.ndarray) -> QPixmap:
    """A pixmap of the array (converted straight from the array's memory: no intermediate copy).

    A pixmap is kept as 32-bit pixels, and Qt turns 24-bit RGB into them on one core — 30 ms of a
    20-megapixel photo, at every step of a 감마 · 대비 · 밝기 drag. OpenCV writes the 32-bit pixels
    on every core, straight into an image Qt owns, which the pixmap then takes as it is (half the time)."""
    rgb = np.ascontiguousarray(rgb[..., :3], dtype=np.uint8)
    h, w = rgb.shape[:2]
    if _cv2 is not None and w * h >= 250_000 and sys.byteorder == "little":
        img = QImage(w, h, QImage.Format.Format_RGB32)          # (memory order B, G, R, 255)
        if not img.isNull():
            stride = img.bytesPerLine()
            dst = np.frombuffer(img.bits(), np.uint8, count=stride * h).reshape(h, stride // 4, 4)[:, :w]
            if np.may_share_memory(_cv2.cvtColor(rgb, _cv2.COLOR_RGB2BGRA, dst=dst), dst):
                del dst                                         # (no array on the image's memory any more)
                return QPixmap.fromImage(img)
    return QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888))


def from_qimage(img: QImage) -> np.ndarray:
    """``uint8`` RGB array of a QImage (any format)."""
    img = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    arr = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w * 3]
    return np.array(arr.reshape(h, w, 3))      # a copy: the image's memory goes away with it


class _Navigator(QWidget):
    """Mini-map: the whole photo (as oriented on screen) with the visible part framed.

    Click or drag in it to centre the view there. Shown only while zoomed in.
    """

    BORDER = 3

    def __init__(self, view: "ImageView"):
        super().__init__(view.viewport())
        self.view = view
        self._thumb = QPixmap()
        self._key = None
        self._k = 1.0
        self._br = QRectF()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("미니맵: 전체 사진에서 지금 보는 곳 · 클릭·드래그: 그곳으로 이동")
        self.hide()

    def rebuild(self, side: int) -> None:
        """New thumbnail when the photo, its orientation or the mini-map size changed."""
        v = self.view
        pm = v._pix.pixmap()
        key = (pm.cacheKey(), v._rot, v._fh, v._fv, side)
        if key == self._key:
            return
        self._key = key
        t = v._orient()
        self._br = t.mapRect(QRectF(pm.rect()))
        self._k = side / max(self._br.width(), self._br.height(), 1.0)
        small = pm.scaled(max(1, round(pm.width() * self._k)), max(1, round(pm.height() * self._k)),
                          Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self._thumb = small.transformed(t)
        self.resize(self._thumb.width() + 2 * self.BORDER, self._thumb.height() + 2 * self.BORDER)

    def to_nav(self, sp: QPointF) -> QPointF:
        q = self.view._orient().map(sp) - self._br.topLeft()
        return QPointF(q.x() * self._k + self.BORDER, q.y() * self._k + self.BORDER)

    def from_nav(self, pos: QPointF) -> QPointF:
        q = QPointF((pos.x() - self.BORDER) / self._k, (pos.y() - self.BORDER) / self._k) + self._br.topLeft()
        return self.view._orient().inverted()[0].map(q)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 120), 1))
        p.setBrush(QColor(10, 12, 14, 200))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        p.setOpacity(0.75)
        p.drawPixmap(self.BORDER, self.BORDER, self._thumb)
        p.setOpacity(1.0)
        vis = self.view.mapToScene(self.view.viewport().rect())
        poly = QPolygonF([self.to_nav(vis.at(i)) for i in range(vis.count())])
        p.setPen(QPen(QColor(255, 214, 10), 1.6))
        p.setBrush(QColor(255, 214, 10, 40))
        p.drawPolygon(poly)
        p.end()

    def mousePressEvent(self, e):
        self.view.centerOn(self.from_nav(e.position()))

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self.view.centerOn(self.from_nav(e.position()))

    def wheelEvent(self, e):
        e.ignore()          # the viewport zooms (with the position mapped to it)


# 돋보기 (0.13.43): one setting for every photo — the right-click menu's 돋보기 ▸ 배율 · 크기 (kept in the
# settings by the main window)
LOUPE = {"mag": 3.0, "size": 260}
LOUPE_MAGS = (2, 3, 4, 6, 8)
LOUPE_SIZES = (("작게", 180), ("보통", 260), ("크게", 360), ("아주 크게", 480))


class ImageView(QGraphicsView):
    discPicked = Signal(float, float)
    foveaPicked = Signal(float, float)
    zoomChanged = Signal(float)
    measured = Signal(str)       # result of a measurement
    hovered = Signal(str)        # pixel / retinal position under the cursor
    clicked = Signal()           # any left press (multi-view selection)
    activated = Signal()         # double click
    stepped = Signal(int)        # ← (-1) / → (+1) while ``step_keys``: the photo before / after
    pinPlaced = Signal(float, float)   # 병변 핀: a click on the photo (image pixel)
    pinPicked = Signal(int)            # … on the pin of that index (it goes) · Delete: the last one
    pinMenu = Signal(int, QPoint)      # a right click on a pin (any tool): its index, where (global) — 메모 · 지우기
    menuOpening = Signal(object)  # the right-click QMenu, still empty: the owner puts its own entries first

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.round = RoundCorners(self)      # every pane of a photo has round corners (hide it where the
                                             # pane lies in a frame that is round itself: a cell of Simple)
        self.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.setBackgroundBrush(QBrush(QColor("#111316")))
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setMouseTracking(True)
        self._pix = QGraphicsPixmapItem()
        self._pix.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene().addItem(self._pix)
        self._circle = QGraphicsEllipseItem()
        self._circle.setPen(QPen(QColor(80, 200, 255, 160), 0, Qt.PenStyle.DashLine))
        self._circle.setVisible(False)
        self._circle.setZValue(5)
        self.scene().addItem(self._circle)
        self._disc = QGraphicsEllipseItem()
        self._disc.setPen(QPen(QColor(255, 220, 60, 220), 0))
        self._disc.setVisible(False)
        self._disc.setZValue(5)
        self.scene().addItem(self._disc)
        self._fovea = QGraphicsEllipseItem()
        self._fovea.setPen(QPen(QColor(100, 210, 255, 230), 0))
        self._fovea.setVisible(False)
        self._fovea.setZValue(5)
        self.scene().addItem(self._fovea)
        self.show_overlays = False
        self.show_captions = False
        self._captions = ("", "", "", "")
        self._circle_px = None
        self._disc_px = None
        self._fovea_px = None
        self._rgb: np.ndarray | None = None
        self.geometry: measure.Geometry | None = None
        # view state
        self._zoom, self._rot, self._fh, self._fv, self._fit = 1.0, 0, False, False, True
        # (0.13.78) 맞춤 as wide as the view — a tall picture from its top, the wheel scrolling it up and down
        # (Ctrl + wheel: the zoom), a scroll bar beside it (질환 샘플 → 기전)
        self.fit_width = False
        # tools (a plain left drag moves the photo until another tool is picked; the wheel zooms)
        self.tool = "zoom"
        self._press_ms = 0               # when the last press was made (the event's own time)
        self._drag: dict | None = None
        self._annots: list[list[QGraphicsItem]] = []   # one entry per finished annotation
        self._pins: list[tuple[float, float, str]] = []   # 병변 핀 (pins.py): pixel and what is written by it
        self._pin_items: list[QGraphicsItem] = []
        self._labels: list[QGraphicsItem] = []   # (kept upright and unmirrored as the photo turns)
        self._work: list[QGraphicsItem] = []           # in-progress items
        self._pts: list[QPointF] = []
        self._cd: dict = {}
        self._rubber: QGraphicsLineItem | None = None
        self._loupe = QLabel(self.viewport())
        self._loupe.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._loupe.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._loupe.setStyleSheet("background: transparent; border: none;")
        self._loupe.hide()
        self.dblclick_loupe = False      # 확대/축소 · 이동: a double click turns a loupe on that follows the mouse
        self.click_loupe = False         # … the left button held on the whole photo (not zoomed): the loupe
        self.hover_loupe = False         # … the mouse over the whole photo (not zoomed), no button: the loupe
        self._mouse_in = False           # the mouse is over the view (``hover_loupe``)
        self.dblclick_leaves = False     # 확대/축소 · 이동: a double click is only reported (Detail: back where one was)
        self.step_keys = False           # ← / → ask for the photo before / after (``stepped``) instead of scrolling
        # the right-click menu's 시신경유두 · 황반 (``discPicked`` · ``foveaPicked``): only where the owner stores
        # them — the main window's photos. Elsewhere (설명 모드, 샘플 비교, 몽타주 결과 …) they did nothing.
        self.mark_menu = False
        self._loupe_on = False
        self._mouse_at = QPoint()        # last mouse position in the viewport (the loupe follows it)
        self.show_navigator = True
        self._nav = _Navigator(self)
        # motion: the wheel's zoom glides, a flicked photo keeps sliding, 맞춤 / 100 % ease in
        self._wheel_at = QPoint()
        self._wheel_scene = QPointF()
        self._wheel = motion.Chase(self._wheel_part, half_life=0.05)
        self._vel = motion.Velocity()
        self._fling = motion.Decay(self._fling_move, tau=0.33)
        self._fling_rest = [0.0, 0.0]
        self._glide = motion.Tween(self._glide_to, 0.28)
        self._glide_ends: tuple | None = None
        self.crossfade = False                      # another photo fades in over the last one
        self._fade_lab: QLabel | None = None
        self._fade = motion.Tween(self._fade_to, 0.16, done=self._fade_done)
        self._restore_cursor()

    # =====================================================================
    # image
    # =====================================================================
    def has_image(self) -> bool:
        return not self._pix.pixmap().isNull()

    def stop_motion(self) -> None:
        """End every running glide where it is (a new photo, a new gesture)."""
        self._wheel.stop()
        self._fling.stop()
        self._glide.stop()

    def _start_crossfade(self) -> None:
        """Keep the picture on screen as a fading layer over the new photo."""
        if self._fade_lab is None:
            lab = QLabel(self.viewport())
            lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            eff = QGraphicsOpacityEffect(lab)
            lab.setGraphicsEffect(eff)
            self._fade_lab = lab
        lab = self._fade_lab
        self._fade.stop()
        lab.hide()
        self._hide_loupe()                             # not part of the fading picture
        lab.setPixmap(self.viewport().grab())
        lab.setGeometry(self.viewport().rect())
        lab.graphicsEffect().setOpacity(1.0)
        lab.show()
        lab.raise_()
        self._fade.start()

    def _fade_to(self, k: float) -> None:
        if self._fade_lab is not None:
            self._fade_lab.graphicsEffect().setOpacity(max(0.0, 1.0 - k))

    def _fade_done(self) -> None:
        if self._fade_lab is not None:
            self._fade_lab.hide()
            self._fade_lab.setPixmap(QPixmap())

    def set_rgb(self, rgb: np.ndarray | None, *, keep_view: bool = False, pixmap: QPixmap | None = None) -> None:
        """``pixmap``: ``rgb`` as a pixmap, where another view shows the same picture already (:meth:`pixmap`)
        — the two share it instead of each converting the photo again."""
        if (not keep_view and self.crossfade and rgb is not None and motion.enabled() and self.isVisible()
                and self.has_image()):
            self._start_crossfade()
        if not keep_view:
            self.stop_motion()
            self.clear_annotations()
            self.set_pins([])                 # (another photo: its own pins are given after it)
            self._rot, self._fh, self._fv = 0, False, False
        self._rgb = rgb
        if rgb is None:
            self._fade.stop()
            self._fade_done()
            self.geometry = None
            self._pix.setPixmap(QPixmap())
            self._circle.setVisible(False)
            self._disc.setVisible(False)
            self._fovea.setVisible(False)
            self._update_navigator()
            self._hide_loupe()
            return
        if pixmap is None or pixmap.isNull() or (pixmap.width(), pixmap.height()) != rgb.shape[1::-1]:
            pixmap = to_pixmap(rgb)
        self._pix.setPixmap(pixmap)
        self.scene().setSceneRect(QRectF(self._pix.pixmap().rect()))
        if not keep_view:
            self.fit()
        self._update_navigator()
        self._refresh_loupe()                          # the loupe shows the new photo

    def pixmap(self) -> QPixmap:
        """The picture on screen as a pixmap (null with no picture), for a view that shows the same."""
        return self._pix.pixmap()

    def set_overlays(self, circle, disc, fovea=None) -> None:
        self._circle_px, self._disc_px, self._fovea_px = circle, disc, fovea
        self._update_overlays()

    def _update_overlays(self) -> None:
        if self._circle_px:
            cx, cy, r = self._circle_px
            self._circle.setRect(cx - r, cy - r, 2 * r, 2 * r)
        if self._disc_px:
            x, y = self._disc_px[:2]
            r = (self._circle_px[2] if self._circle_px else 500) * 0.06
            self._disc.setRect(x - r, y - r, 2 * r, 2 * r)
        if self._fovea_px:
            x, y = self._fovea_px[:2]
            r = (self._circle_px[2] if self._circle_px else 500) * 0.025
            self._fovea.setRect(x - r, y - r, 2 * r, 2 * r)
        self._circle.setVisible(self.show_overlays and bool(self._circle_px))
        self._disc.setVisible(self.show_overlays and bool(self._disc_px))
        self._fovea.setVisible(self.show_overlays and bool(self._fovea_px))

    def toggle_overlays(self, on: bool) -> None:
        self.show_overlays = on
        self._update_overlays()

    # -- small labels in the corners of the photo (photo number, eye) ----------
    def set_captions(self, top_left: str = "", top_right: str = "", bottom_left: str = "",
                     bottom_right: str = "") -> None:
        self._captions = (top_left, top_right, bottom_left, bottom_right)
        self.viewport().update()

    def toggle_captions(self, on: bool) -> None:
        self.show_captions = on
        self.viewport().update()
        self._update_navigator()

    # what the view says in its middle while it has no photo (Detail with nothing selected, 0.13.81)
    empty_text = ""

    def set_empty_text(self, text: str) -> None:
        if text != self.empty_text:
            self.empty_text = text
            self.viewport().update()

    def _paint_empty(self) -> None:
        p = QPainter(self.viewport())
        f = QFont(self.font())
        f.setPixelSize(max(13, min(17, self.viewport().height() // 36)))
        p.setFont(f)
        p.setPen(QColor(160, 160, 168))
        p.drawText(self.viewport().rect().adjusted(24, 24, -24, -24),
                   int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), self.empty_text)
        p.end()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.empty_text and not self.has_image():
            self._paint_empty()
            return
        if not (self.show_captions and any(self._captions) and self.has_image()):
            return
        p = QPainter(self.viewport())
        f = QFont(self.font())
        f.setPixelSize(max(12, min(18, self.viewport().height() // 40)))
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        r = self.viewport().rect().adjusted(10, 6, -10, -6)
        flags = (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                 Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                 Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                 Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        for text, flag in zip(self._captions, flags):
            if not text:
                continue
            p.setPen(QColor(0, 0, 0, 170))       # shadow keeps it legible on bright retina
            p.drawText(r.translated(1, 1), int(flag), text)
            p.setPen(CAPTION)
            p.drawText(r, int(flag), text)
        p.end()

    @property
    def _side(self) -> float:
        pm = self._pix.pixmap()
        return float(max(pm.width(), pm.height(), 1))

    # =====================================================================
    # view transform: zoom · flips · rotation
    # =====================================================================
    def _orient(self) -> QTransform:
        t = QTransform()
        t.scale(-1 if self._fh else 1, -1 if self._fv else 1)  # screen-space flips ...
        t.rotate(self._rot)                                    # ... after the rotation
        return t

    def _apply(self) -> None:
        t = QTransform()
        t.scale(self._zoom * (-1 if self._fh else 1), self._zoom * (-1 if self._fv else 1))
        t.rotate(self._rot)
        self.setTransform(t)
        inv = self._orient().inverted()[0]
        for lab in self._labels:  # keep text upright and unmirrored
            lab.setTransform(inv)
        self._update_navigator()
        if self._drag is None:
            self._refresh_loupe()

    # -- mini-map -------------------------------------------------------------------
    def zoomed_in(self) -> bool:
        """True while part of the photo is outside the view."""
        if not self.has_image():
            return False
        vis = self.mapToScene(self.viewport().rect()).boundingRect().adjusted(-1, -1, 1, 1)
        return not vis.contains(QRectF(self._pix.pixmap().rect()))

    def set_navigator(self, on: bool) -> None:
        self.show_navigator = on
        self._update_navigator()

    def _update_navigator(self) -> None:
        nav = getattr(self, "_nav", None)         # scrolling can start before __init__ ends
        if nav is None:
            return
        vw, vh = self.viewport().width(), self.viewport().height()
        side = int(min(170, 0.3 * min(vw, vh)))
        if not (self.show_navigator and side >= 60 and self.zoomed_in()):
            nav.hide()
            return
        nav.rebuild(side)
        top = 44 if self.show_captions else 10            # below the top-right caption
        nav.move(vw - nav.width() - 10, top)
        nav.show()
        nav.update()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self._update_navigator()
        if getattr(self, "_drag", None) is None:   # a slide after a flick, the mini-map, linked views
            self._refresh_loupe()

    def zoom_to_rect(self, rect: QRectF, animate: bool = True) -> None:
        """Zoom so ``rect`` (image pixels) fills the view, centred on it (gliding there unless
        ``animate`` is off)."""
        if not self.has_image() or rect.width() <= 0 or rect.height() <= 0:
            return
        br = self._orient().mapRect(rect)
        vw, vh = max(self.viewport().width(), 1), max(self.viewport().height(), 1)
        z = max(0.02, min(40.0, min(vw / br.width(), vh / br.height()) * 0.97))
        if animate and motion.enabled() and self.isVisible():
            self._glide_view(z, rect.center(), fit=False)
            return
        self.stop_motion()
        self._zoom, self._fit = z, False
        self._apply()
        self.centerOn(rect.center())
        self.zoomChanged.emit(self._zoom)

    @property
    def zoom(self) -> float:
        return self._zoom

    def _fit_zoom(self) -> float:
        br = self._orient().mapRect(QRectF(self._pix.pixmap().rect()))
        vw, vh = max(self.viewport().width(), 1), max(self.viewport().height(), 1)
        if self.fit_width:
            tall = br.height() * max(self.width(), 1) / br.width() * 0.98 > vh + 1   # (the scroll bar's room counted)
            want = Qt.ScrollBarPolicy.ScrollBarAlwaysOn if tall else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if self.verticalScrollBarPolicy() != want:
                self.setVerticalScrollBarPolicy(want)
                vw = max(self.viewport().width(), 1)
            if self.horizontalScrollBarPolicy() != Qt.ScrollBarPolicy.ScrollBarAlwaysOff:
                self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            return max(1e-3, vw / br.width() * 0.98)
        return max(1e-3, min(vw / br.width(), vh / br.height()) * 0.98)

    def fit(self, animate: bool = False) -> None:
        """Show the whole photo. ``animate``: glide there (a double click, the 맞춤 command)."""
        if not self.has_image():
            return
        if animate and motion.enabled() and self.isVisible():
            self._glide_view(self._fit_zoom(), QRectF(self._pix.pixmap().rect()).center(), fit=True)
            return
        self.stop_motion()
        self._zoom = self._fit_zoom()
        self._apply()
        self.centerOn(self._pix)
        if self.fit_width:                                   # (from the top)
            self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())
        self._fit = True
        self.zoomChanged.emit(self._zoom)

    def zoom_to(self, factor: float, vpos: QPoint | None = None, animate: bool = False) -> None:
        vpos = vpos if vpos is not None else self.viewport().rect().center()
        if animate and motion.enabled() and self.isVisible() and self.has_image():
            factor = max(0.02, min(40.0, factor))
            # the point under ``vpos`` stays there: the centre the view ends on follows from it
            c0 = self.mapToScene(self.viewport().rect().center())
            sp = self.mapToScene(vpos)
            centre = sp + (c0 - sp) * (self._zoom / factor)
            self._glide_view(factor, centre, fit=False)
            return
        self._zoom_at(factor, vpos)

    # -- motion ---------------------------------------------------------------------
    def _glide_view(self, zoom: float, centre: QPointF, *, fit: bool) -> None:
        """Ease the view to ``zoom`` with ``centre`` (scene) in the middle."""
        self.stop_motion()
        c0 = self.mapToScene(self.viewport().rect().center())
        self._glide_ends = (self._zoom, c0, float(zoom), QPointF(centre), fit)
        self._fit = False
        self._glide.start(0.30)

    def _glide_to(self, k: float) -> None:
        if self._glide_ends is None or not self.has_image():
            return
        z0, c0, z1, c1, fit = self._glide_ends
        # zoom changes evenly on the scale the eye sees (ratios), the centre with it
        self._zoom = z0 * (z1 / z0) ** k if z0 > 0 and z1 > 0 else z1
        f = (self._zoom - z0) / (z1 - z0) if abs(z1 - z0) > 1e-12 else k
        self._apply()
        self.centerOn(c0 + (c1 - c0) * f)
        if k >= 1.0:
            self._zoom = z1
            self._apply()
            self.centerOn(c1)
            self._fit = fit
        self.zoomChanged.emit(self._zoom)

    def _wheel_part(self, steps: float) -> None:
        """A share of the wheel's notches: zoom about the photo point that was under the cursor."""
        z = max(0.02, min(40.0, self._zoom * 1.15 ** steps))
        self._zoom_about(z, self._wheel_scene, self._wheel_at)

    def _zoom_about(self, z: float, sp: QPointF, vpos: QPoint) -> None:
        """Zoom to ``z`` keeping scene point ``sp`` under viewport position ``vpos``."""
        if not self.has_image():
            return
        self._zoom, self._fit = z, False
        self._apply()
        d = self.mapFromScene(sp) - vpos
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + d.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + d.y())
        self.zoomChanged.emit(z)

    def _fling_move(self, dx: float, dy: float) -> None:
        """The photo keeps sliding after a flick (whole pixels; the rest is carried over)."""
        self._fling_rest[0] += dx
        self._fling_rest[1] += dy
        ix, iy = int(self._fling_rest[0]), int(self._fling_rest[1])
        self._fling_rest[0] -= ix
        self._fling_rest[1] -= iy
        h, v = self.horizontalScrollBar(), self.verticalScrollBar()
        hx, vy = h.value(), v.value()
        h.setValue(hx - ix)
        v.setValue(vy - iy)
        if (ix or iy) and h.value() == hx and v.value() == vy:
            self._fling.stop()                         # the edge of the photo: nothing left to slide

    def _zoom_at(self, z: float, vpos: QPoint) -> None:
        if not self.has_image():
            return
        self._glide.stop()
        self._fling.stop()
        self._zoom_about(max(0.02, min(40.0, z)), self.mapToScene(vpos), vpos)

    def pinch(self, value: float, vpos: QPoint) -> None:
        """One trackpad pinch step (macOS): ``value`` is the relative change
        in scale (+0.05 = 5 % larger), centred on the fingers."""
        self._zoom_at(self._zoom * (1.0 + value), vpos)

    def viewportEvent(self, e):
        # spread / pinch two fingers on a Mac trackpad = zoom where they are
        if (e.type() == QEvent.Type.NativeGesture
                and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture):
            self.pinch(e.value(), e.position().toPoint())
            return True
        if e.type() == QEvent.Type.Leave and hasattr(self, "_loupe"):
            self._mouse_in = False
            if self._drag is None:
                self._hide_loupe()                     # back when the mouse comes in again
        return super().viewportEvent(e)

    def rotate90(self, clockwise: bool = True) -> None:
        self._rot = (self._rot + (90 if clockwise else -90)) % 360
        self.fit() if self._fit else self._apply()

    def flip(self, horizontal: bool) -> None:
        if horizontal:
            self._fh = not self._fh
        else:
            self._fv = not self._fv
        self.fit() if self._fit else self._apply()

    def reset_orientation(self) -> None:
        self._rot, self._fh, self._fv = 0, False, False
        self.fit()

    def orientation(self) -> tuple[int, bool, bool]:
        """How the photo is turned on screen: (degrees clockwise, flipped left-right, flipped up-down)."""
        return self._rot, self._fh, self._fv

    def set_orientation(self, turn) -> None:
        """Turn the photo as ``turn`` (an ``orientation()`` — of another view showing the same photo:
        Simple's cell and Detail's big photo turn together, 0.13.90)."""
        rot, fh, fv = int(turn[0]) % 360, bool(turn[1]), bool(turn[2])
        if (rot, fh, fv) == (self._rot, self._fh, self._fv):
            return
        self._rot, self._fh, self._fv = rot, fh, fv
        self.fit() if self._fit else self._apply()

    def sync_from(self, other: "ImageView") -> None:
        """Copy zoom / orientation / scroll from ``other`` (compare views)."""
        self._zoom, self._rot, self._fh, self._fv, self._fit = (other._zoom, other._rot, other._fh,
                                                                 other._fv, other._fit)
        self._apply()
        self.horizontalScrollBar().setValue(other.horizontalScrollBar().value())
        self.verticalScrollBar().setValue(other.verticalScrollBar().value())

    def view_state(self) -> tuple[float, float, float, bool] | None:
        """Where the view is, independent of the photo's size in pixels: (zoom relative to
        화면 맞춤, centre x, centre y as fractions of the photo, whole photo shown)."""
        if not self.has_image():
            return None
        pm = self._pix.pixmap()
        c = self.mapToScene(self.viewport().rect().center())
        return (self._zoom / self._fit_zoom(), c.x() / max(pm.width(), 1), c.y() / max(pm.height(), 1), self._fit)

    def set_view_state(self, state) -> None:
        """Take over a ``view_state`` (of this or another view — linked views, a photo swapped in place)."""
        if state is None or not self.has_image():
            return
        rel, cx, cy, fit = state
        if fit:
            if not self._fit or abs(self._zoom - self._fit_zoom()) > 1e-9:
                self.fit()
            return
        self.stop_motion()
        pm = self._pix.pixmap()
        self._zoom, self._fit = max(0.02, min(40.0, rel * self._fit_zoom())), False
        self._apply()
        self.centerOn(QPointF(cx * pm.width(), cy * pm.height()))
        self.zoomChanged.emit(self._zoom)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._fit and self.fit_width:                     # (as far down as it was)
            v = self.verticalScrollBar()
            span = v.maximum() - v.minimum()
            part = (v.value() - v.minimum()) / span if span > 0 else 0.0
            self.fit()
            v.setValue(round(v.minimum() + part * (v.maximum() - v.minimum())))
        elif self._fit:
            self.fit()
        self._update_navigator()

    # =====================================================================
    # tools
    # =====================================================================
    def set_tool(self, tool: str) -> None:
        self._cancel_work()
        self.set_loupe(False)
        self.tool = tool if tool in TOOLS else "zoom"
        self._restore_cursor()
        self._refresh_loupe()

    def _restore_cursor(self) -> None:
        cursors = {"zoom": Qt.CursorShape.OpenHandCursor, "text": Qt.CursorShape.IBeamCursor}
        self._set_cursor(cursors.get(self.tool, Qt.CursorShape.CrossCursor))

    def _set_cursor(self, shape: Qt.CursorShape) -> None:
        """The mouse pointer over the photo — none while the loupe is on screen: the loupe is under the
        mouse and its cross marks the spot (the hand in its middle hid what it magnified)."""
        self.viewport().setCursor(Qt.CursorShape.BlankCursor if not self._loupe.isHidden() else shape)

    def _hide_loupe(self) -> None:
        if self._loupe.isHidden():
            return
        self._loupe.hide()
        if self._drag is not None and self._drag.get("kind") == "pan":
            self._set_cursor(Qt.CursorShape.ClosedHandCursor)
        else:
            self._restore_cursor()

    def _pen(self, color: QColor = YELLOW) -> QPen:
        pen = QPen(color, max(2.0, self._side / 700))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        return pen

    def _label(self, text: str, pos: QPointF, color: QColor = YELLOW) -> QGraphicsSimpleTextItem:
        lab = QGraphicsSimpleTextItem(text)
        f = QFont()
        f.setPixelSize(int(max(14, min(140, self._side / 55))))
        f.setBold(True)
        lab.setFont(f)
        lab.setBrush(QBrush(color))
        outline = QPen(QColor(0, 0, 0, 220), max(1.0, f.pixelSize() / 14))
        lab.setPen(outline)
        lab.setPos(pos)
        lab.setZValue(20)
        lab.setTransform(self._orient().inverted()[0])
        self.scene().addItem(lab)
        self._labels.append(lab)
        return lab

    def _add(self, item: QGraphicsItem) -> QGraphicsItem:
        item.setZValue(15)
        self.scene().addItem(item)
        return item

    def _finish(self, items: list[QGraphicsItem], text: str | None = None) -> None:
        self._annots.append(items)
        self._work = []
        if text:
            self.measured.emit(text)

    def _cancel_work(self) -> None:
        for it in self._work + ([self._rubber] if self._rubber else []):
            if it.scene():
                self.scene().removeItem(it)
            if it in self._labels:
                self._labels.remove(it)
        self._work, self._pts, self._cd, self._rubber = [], [], {}, None

    # -- 병변 핀: they stay with the photo (not cleared with the measurements) -----------------------------
    # 0.13.37: each a plain arrow whose tip is on the place, coming from the upper right as the photo is
    # seen (whatever its turn), its number at the tail (and the memo, if one was written) — where it is
    # (clock hour · distance from the disc) in its tip, not written on the photo
    PIN_COLOR = QColor(255, 92, 138)

    def _pin_radius(self) -> float:
        return max(5.0, self._side / 130.0)

    def _pin_tail(self, x: float, y: float) -> QPointF:
        """The tail of the arrow of the pin at (x, y), in image pixels (up and right of it on screen)."""
        d = self._orient().inverted()[0].map(pin_tail(self._pin_radius()))
        return QPointF(x + d.x(), y + d.y())

    def pin_at(self, x: float, y: float) -> int | None:
        """The pin under the image point — on its arrow, or round its tip (the nearest), or None."""
        best, at = None, self._pin_radius() * 1.5
        for i, (px, py, _text) in enumerate(self._pins):
            d = to_segment(QPointF(x, y), QPointF(px, py), self._pin_tail(px, py))
            if d <= at:
                best, at = i, d
        return best

    def set_pins(self, pins) -> None:
        """Show these pins: ``[(x, y, text[, label]), …]`` — each an arrow pointing at (x, y), numbered,
        with ``label`` (a memo) beside the number and ``text`` (where it is) in its tip."""
        for it in self._pin_items:
            if it.scene():
                self.scene().removeItem(it)
            if it in self._labels:
                self._labels.remove(it)
        self._pin_items = []
        given = [tuple(p) for p in (pins or [])] if self.has_image() else []
        self._pins = [(float(p[0]), float(p[1]), str(p[2])) for p in given]
        r = self._pin_radius()
        inv = self._orient().inverted()[0]
        shape = pin_arrow(r)          # tip at the place, the tail up and right
        size = int(max(14, min(140, self._side / 55)))
        for n, ((x, y, text), p) in enumerate(zip(self._pins, given), 1):
            label = str(p[3]) if len(p) > 3 and p[3] else ""
            tip = f"핀 {n} · {text}" if text else f"핀 {n}"
            arrow = QGraphicsPathItem(shape)
            pen = QPen(QColor(0, 0, 0, 200), max(1.0, r / 5))
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            arrow.setPen(pen)
            arrow.setBrush(QBrush(self.PIN_COLOR))
            arrow.setPos(x, y)
            arrow.setTransform(inv)
            arrow.setZValue(18)
            arrow.setToolTip(tip)
            self.scene().addItem(arrow)
            self._labels.append(arrow)             # (kept upright as the photo turns, as the words)
            # the number (and memo) at the tail, on the arrow: it turns with it
            lab = QGraphicsSimpleTextItem(f"{n}  {label}" if label else str(n), arrow)
            f = QFont()
            f.setPixelSize(size)
            f.setBold(True)
            lab.setFont(f)
            lab.setBrush(QBrush(QColor(255, 255, 255)))
            lab.setPen(QPen(QColor(0, 0, 0, 220), max(1.0, size / 14)))
            tail = pin_tail(r)
            lab.setPos(tail.x() + 0.35 * r, tail.y() - 0.95 * size)
            lab.setToolTip(tip)
            self._pin_items.append(arrow)

    def undo_annotation(self) -> None:
        if self._work:
            self._cancel_work()
            return
        if self._annots:
            for it in self._annots.pop():
                if it.scene():
                    self.scene().removeItem(it)
                if it in self._labels:
                    self._labels.remove(it)

    def clear_annotations(self) -> None:
        self._cancel_work()
        while self._annots:
            self.undo_annotation()

    @property
    def annotation_count(self) -> int:
        return len(self._annots)

    def _length_text(self, a: QPointF, b: QPointF) -> str:
        return measure.describe_length((a.x(), a.y()), (b.x(), b.y()), self.geometry)

    def _arrow_head(self, a: QPointF, b: QPointF, color: QColor) -> QGraphicsPolygonItem:
        ang = math.atan2(b.y() - a.y(), b.x() - a.x())
        size = max(10.0, self._side / 90)
        p1 = QPointF(b.x() - size * math.cos(ang - 0.45), b.y() - size * math.sin(ang - 0.45))
        p2 = QPointF(b.x() - size * math.cos(ang + 0.45), b.y() - size * math.sin(ang + 0.45))
        head = QGraphicsPolygonItem(QPolygonF([b, p1, p2]))
        head.setBrush(QBrush(color))
        head.setPen(self._pen(color))
        return self._add(head)

    def _ask_text(self, title: str) -> str | None:
        text, ok = QInputDialog.getText(self, title, "글자:")
        return text.strip() if ok and text.strip() else None

    # -- loupe -------------------------------------------------------------------
    @property
    def loupe_mag(self) -> float:
        return LOUPE["mag"]

    @loupe_mag.setter
    def loupe_mag(self, m: float) -> None:
        LOUPE["mag"] = float(m)

    @property
    def loupe_size(self) -> int:
        return LOUPE["size"]

    @loupe_size.setter
    def loupe_size(self, px: int) -> None:
        LOUPE["size"] = int(px)

    @property
    def loupe_on(self) -> bool:
        """The double-click loupe is on (it follows the mouse)."""
        return self._loupe_on

    def set_loupe(self, on: bool, vpos: QPoint | None = None) -> None:
        """Turn the double-click loupe on (at ``vpos``, else where the mouse last was) or off."""
        self._loupe_on = bool(on) and self.has_image()
        if vpos is not None:
            self._mouse_at = QPoint(vpos)
        if self._loupe_on:
            self._show_loupe(self._mouse_at)
        else:
            self._hide_loupe()

    def set_hover_loupe(self, on: bool) -> None:
        """The loupe under the mouse while it is over the whole photo (not zoomed), no button held."""
        self.hover_loupe = bool(on)
        if not on and not self._loupe_on and self._drag is None:
            self._hide_loupe()
        self._refresh_loupe()

    def _hover_loupe_now(self) -> bool:
        """``hover_loupe``: the mouse is on the photo, all of it on screen, with 확대/축소 · 이동."""
        return (self.hover_loupe and self._mouse_in and self._fit and self.tool == "zoom"
                and self.isEnabled() and self._pix.sceneBoundingRect().contains(self.mapToScene(self._mouse_at)))

    def _refresh_loupe(self) -> None:
        """The double-click loupe — and the one of ``hover_loupe`` — shows what is under the mouse now
        (after a zoom, a move, a new photo)."""
        if not (getattr(self, "_loupe_on", False) or getattr(self, "hover_loupe", False)):
            return
        if self._drag is not None and self._drag.get("kind") == "loupe":
            return                                     # (held down: it shows itself)
        if (self.has_image() and self.viewport().rect().contains(self._mouse_at)
                and (self._loupe_on or self._hover_loupe_now())):
            self._show_loupe(self._mouse_at)
        else:
            self._hide_loupe()

    def _show_loupe(self, vpos: QPoint) -> None:
        size, mag = self.loupe_size, self.loupe_mag
        sp = self.mapToScene(vpos)
        half = size / 2.0 / (self._zoom * mag)
        src = QRectF(sp.x() - half, sp.y() - half, 2 * half, 2 * half)
        pm = self._pix.pixmap()
        piece = QPixmap(max(1, int(src.width())), max(1, int(src.height())))
        piece.fill(QColor("#111316"))
        p = QPainter(piece)
        p.drawPixmap(QRectF(0, 0, src.width(), src.height()), pm, src)
        p.end()
        piece = piece.transformed(self._orient(), Qt.TransformationMode.SmoothTransformation)
        piece = piece.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        out = QPixmap(size, size)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addEllipse(1, 1, size - 2, size - 2)
        p.setClipPath(path)
        p.drawPixmap(0, 0, piece)
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 200), 2))
        p.drawEllipse(1, 1, size - 2, size - 2)
        p.setPen(QPen(QColor(255, 255, 255, 120), 1))
        c = size / 2
        p.drawLine(QPointF(c - 8, c), QPointF(c + 8, c))
        p.drawLine(QPointF(c, c - 8), QPointF(c, c + 8))
        p.end()
        self._loupe.setPixmap(out)
        self._loupe.resize(size, size)
        self._loupe.move(vpos.x() - size // 2, vpos.y() - size // 2)
        self._loupe.show()
        self._loupe.raise_()                           # over a photo still fading out
        self.viewport().setCursor(Qt.CursorShape.BlankCursor)   # (the hand no longer in its middle)


    # =====================================================================
    # mouse
    # =====================================================================
    def wheelEvent(self, e):
        if not self.has_image():
            return
        steps = e.angleDelta().y() / 120.0
        if self.fit_width and self._fit and not (e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            v = self.verticalScrollBar()                     # (as wide as the view: the wheel scrolls)
            v.setValue(v.value() - round(steps * 90))
            return
        if self._drag and self._drag.get("kind") == "loupe":
            self.loupe_mag = max(1.5, min(10.0, self.loupe_mag * (1.15 ** steps)))
            self._show_loupe(e.position().toPoint())
            return
        self._glide.stop()
        self._fling.stop()
        self._wheel_at = self._mouse_at = e.position().toPoint()
        self._wheel_scene = self.mapToScene(self._wheel_at)
        self._wheel.add(steps)                        # the view glides after the notches

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        btn = e.button()
        self._press_ms = e.timestamp()
        self.stop_motion()                            # a touch stops whatever was gliding
        self._mouse_at = pos
        self._vel.reset()
        self._vel.add(pos.x(), pos.y())
        if btn == Qt.MouseButton.RightButton:
            self._drag = {"kind": "menu", "start": pos, "moved": False}   # the menu, unless it is dragged
            return
        if btn == Qt.MouseButton.MiddleButton:
            self._drag = {"kind": "pan", "last": pos}
            self._set_cursor(Qt.CursorShape.ClosedHandCursor)
            return
        if btn != Qt.MouseButton.LeftButton or not self.has_image():
            return super().mousePressEvent(e)
        self.clicked.emit()
        sp = self.mapToScene(pos)
        t = self.tool
        if t == "zoom" and self.click_loupe and self._fit:
            # the whole photo on screen (not zoomed yet — nothing to move): held down, the loupe,
            # following the mouse; the wheel meanwhile changes its power
            self._drag = {"kind": "loupe"}
            self._show_loupe(pos)
        elif t == "zoom":                             # 확대/축소 · 이동: a drag moves the photo (the wheel zooms)
            self._drag = {"kind": "pan", "last": pos}
            self._set_cursor(Qt.CursorShape.ClosedHandCursor)
        elif t in ("length", "arrow", "cd_length"):
            color = CYAN if (t == "cd_length" and not self._cd.get("cup")) else YELLOW
            line = QGraphicsLineItem(QLineF(sp, sp))
            line.setPen(self._pen(color))
            self._add(line)
            self._work.append(line)
            self._drag = {"kind": "line", "a": sp, "item": line, "color": color}
        elif t == "angle":
            self._angle_click(sp)
        elif t == "cd_area":
            self._poly_click(sp)
        elif t == "text":
            text = self._ask_text("글자 입력")
            if text:
                self._finish([self._label(text, sp)])
        elif t == "pin" and self.has_image() and self._pix.sceneBoundingRect().contains(sp):
            i = self.pin_at(sp.x(), sp.y())
            if i is None:
                self.pinPlaced.emit(sp.x(), sp.y())
            else:
                self.pinPicked.emit(i)

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        self._mouse_at = pos
        self._mouse_in = True
        sp = self.mapToScene(pos)
        d = self._drag
        if d is None:
            self._hover(sp)
            self._refresh_loupe()
            if self._rubber is not None and self._pts:
                self._rubber.setLine(QLineF(self._pts[-1], sp))
            return super().mouseMoveEvent(e)
        kind = d["kind"]
        if kind == "menu":
            if (pos - d["start"]).manhattanLength() > 3:
                d["moved"] = True
        elif kind == "pan":
            delta = pos - d["last"]
            d["last"] = pos
            self._vel.add(pos.x(), pos.y())
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
        elif kind == "loupe":
            self._show_loupe(pos)
        elif kind == "line":
            d["item"].setLine(QLineF(d["a"], sp))
            if self.tool == "length":
                self.measured.emit(self._length_text(d["a"], sp))
        self._refresh_loupe()                         # the loupe stays under the mouse

    def mouseReleaseEvent(self, e):
        d, self._drag = self._drag, None
        pos = e.position().toPoint()
        if d and d["kind"] == "pan":
            self._fling_rest = [0.0, 0.0]
            self._fling.start(*self._vel.get())       # let go while moving: it slides on and settles
            self._restore_cursor()
        if d is None:
            return super().mouseReleaseEvent(e)
        kind = d["kind"]
        sp = self.mapToScene(pos)
        if kind == "menu" and not d["moved"]:
            self._context_menu(e.globalPosition().toPoint(), sp)
        elif kind == "loupe":
            self._hide_loupe()
            self._refresh_loupe()                     # (``hover_loupe``: it stays under the mouse)
        elif kind == "line":
            self._line_done(d["a"], sp, d["item"], d["color"])
        e.accept()

    def mouseDoubleClickEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            self.mousePressEvent(e)                  # (only the left button double clicks)
            return
        if self.tool == "cd_area" and len(self._pts) >= 3:
            self._close_polygon()
            return
        if self.tool in ("length", "arrow", "cd_length") or (
                self.tool == "pin" and e.timestamp() - self._press_ms >= DOUBLE_MS):
            # 0.13.95: a press of its own — a line begun soon after a click there was not drawn, a pin clicked
            # again to take it away stayed (Qt calls every press within the system's time a double click)
            self.mousePressEvent(e)
            return
        if self.tool in ("angle", "cd_area", "text", "pin"):
            return
        if self.dblclick_leaves and self.tool == "zoom":
            pass                                                         # (the window leaves the view)
        elif self.dblclick_loupe and self.tool == "zoom" and self.has_image():
            self.set_loupe(not self._loupe_on, e.position().toPoint())   # the loupe on / off
        else:
            self.fit(animate=True)
        self.activated.emit()

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key.Key_Escape:
            self._cancel_work()
            self.set_loupe(False)
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.tool == "cd_area" and len(self._pts) >= 3:
            self._close_polygon()
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.tool == "pin" and self._pins and not self._work:
            self.pinPicked.emit(len(self._pins) - 1)  # 병변 핀: the last pin goes
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.undo_annotation()
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            at = self.viewport().mapFromGlobal(QCursor.pos())
            if not self.viewport().rect().contains(at):
                at = self.viewport().rect().center()
            self._glide.stop()
            self._fling.stop()
            self._wheel_at, self._wheel_scene = at, self.mapToScene(at)
            self._wheel.add((1 if k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal) else -1) * math.log(1.25) / math.log(1.15))
        elif k == Qt.Key.Key_0:
            self.fit(animate=True)
        elif k == Qt.Key.Key_1:
            self.zoom_to(1.0, animate=True)
        elif (k in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self.step_keys
              and not e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier):
            self.stepped.emit(-1 if k == Qt.Key.Key_Left else 1)
        else:
            super().keyPressEvent(e)

    def _hover(self, sp: QPointF) -> None:
        if self._rgb is None:
            return
        if self.tool == "pin":                        # 병변 핀: the pin under the mouse is the one a click takes away
            i = self.pin_at(sp.x(), sp.y())
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if i is not None
                                      else Qt.CursorShape.CrossCursor)
            if i is not None:
                where = f" · {self._pins[i][2]}" if self._pins[i][2] else ""   # (not written on the photo)
                self.hovered.emit(f"핀 {i + 1}{where} — 클릭: 지우기 · 오른쪽 클릭: 메모 · 지우기")
                return
        h, w = self._rgb.shape[:2]
        x, y = int(sp.x()), int(sp.y())
        if not (0 <= x < w and 0 <= y < h):
            return
        r, g, b = (int(v) for v in self._rgb[y, x][:3])
        txt = f"x {x}, y {y} · RGB {r},{g},{b}"
        if self.geometry is not None:
            p = self.geometry.to_sphere(sp.x(), sp.y())
            if p is not None:
                txt += f" · 후극에서 {math.degrees(math.acos(max(-1.0, min(1.0, -p[2])))):.1f}°"
        self.hovered.emit(txt)

    # -- measurement completion ------------------------------------------------------
    def _line_done(self, a: QPointF, b: QPointF, item: QGraphicsLineItem, color: QColor) -> None:
        if QLineF(a, b).length() * self._zoom < 4:  # a click, not a drag
            self._work.remove(item)
            self.scene().removeItem(item)
            return
        mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
        if self.tool == "length":
            text = self._length_text(a, b)
            self._finish([item, self._label(text, mid)], f"길이: {text}")
        elif self.tool == "arrow":
            head = self._arrow_head(a, b, color)
            text = self._ask_text("화살표 글자")
            items = [item, head] + ([self._label(text, a)] if text else [])
            self._finish(items)
        elif self.tool == "cd_length":
            if "cup" not in self._cd:
                self._cd["cup"] = (QLineF(a, b).length(), item)
                self.measured.emit("cup 지름 표시됨 — 이제 disc 지름을 드래그하세요")
                return
            cup_len, cup_item = self._cd.pop("cup")
            ratio = cup_len / max(QLineF(a, b).length(), 1e-6)
            text = f"C/D (길이) = {ratio:.2f}"
            self._finish([cup_item, item, self._label(text, b)], text)

    def _angle_click(self, sp: QPointF) -> None:
        self._pts.append(sp)
        dot = QGraphicsEllipseItem(sp.x() - 3, sp.y() - 3, 6, 6)
        dot.setPen(self._pen())
        self._work.append(self._add(dot))
        if len(self._pts) >= 2:
            seg = QGraphicsLineItem(QLineF(self._pts[-2], self._pts[-1]))
            seg.setPen(self._pen())
            self._work.append(self._add(seg))
        if self._rubber is None:
            self._rubber = QGraphicsLineItem()
            pen = self._pen()
            pen.setStyle(Qt.PenStyle.DashLine)
            self._rubber.setPen(pen)
            self._add(self._rubber)
        if len(self._pts) == 3:
            a, v, c = self._pts
            deg = measure.angle_deg((a.x(), a.y()), (v.x(), v.y()), (c.x(), c.y()))
            text = f"각도 {deg:.1f}°"
            items = self._work + [self._label(text, v)]
            self.scene().removeItem(self._rubber)
            self._rubber, self._pts = None, []
            self._finish(items, text)

    def _poly_click(self, sp: QPointF) -> None:
        stage = "disc" if "cup" in self._cd else "cup"
        color = CYAN if stage == "cup" else YELLOW
        self._pts.append(sp)
        tmp = self._cd.setdefault("tmp", [])
        dot = QGraphicsEllipseItem(sp.x() - 3, sp.y() - 3, 6, 6)
        dot.setPen(self._pen(color))
        tmp.append(self._add(dot))
        if len(self._pts) >= 2:
            seg = QGraphicsLineItem(QLineF(self._pts[-2], self._pts[-1]))
            seg.setPen(self._pen(color))
            tmp.append(self._add(seg))
        self._work = [it for it in self._work if it not in tmp] + tmp
        if self._rubber is None:
            self._rubber = QGraphicsLineItem()
            pen = self._pen(color)
            pen.setStyle(Qt.PenStyle.DashLine)
            self._rubber.setPen(pen)
            self._add(self._rubber)
        if len(self._pts) >= 12:
            self._close_polygon()

    def _close_polygon(self) -> None:
        stage = "disc" if "cup" in self._cd else "cup"
        color = CYAN if stage == "cup" else YELLOW
        pts = [(p.x(), p.y()) for p in self._pts]
        for it in self._cd.pop("tmp", []):  # this polygon's vertex dots / edges
            self.scene().removeItem(it)
            if it in self._work:
                self._work.remove(it)
        if self._rubber is not None:
            self.scene().removeItem(self._rubber)
        poly = QGraphicsPolygonItem(QPolygonF(self._pts))
        poly.setPen(self._pen(color))
        fill = QColor(color)
        fill.setAlpha(40)
        poly.setBrush(QBrush(fill))
        self._add(poly)
        self._pts, self._rubber = [], None
        area = measure.polygon_area(pts)
        if stage == "cup":
            self._cd["cup"] = (area, poly)
            self.measured.emit(f"cup 면적 {area:.0f} px² — 이제 disc 둘레를 클릭하세요")
            self._work.append(poly)
            return
        cup_area, cup_poly = self._cd.pop("cup")
        ratio = cup_area / max(area, 1e-6)
        text = f"C/D (면적) = {ratio:.2f}  (지름 환산 {math.sqrt(ratio):.2f})"
        top = min(pts, key=lambda p: p[1])
        self._finish([cup_poly, poly, self._label(text, QPointF(*top))], text)

    # -- menu ----------------------------------------------------------------------------
    def _context_menu(self, gpos: QPoint, sp: QPointF) -> None:
        if not self.has_image():
            return
        i = self.pin_at(sp.x(), sp.y())
        if i is not None:                             # on a 병변 핀: that pin's menu (메모 · 지우기)
            self.pinMenu.emit(i, gpos)
            return
        menu = QMenu(self)
        self.menuOpening.emit(menu)                   # (a cell of Simple · Multi: 3D · Montage · Glaucoma …)
        if not menu.isEmpty():
            menu.addSeparator()
        from .icons import icon as line_icon
        if self.mark_menu:
            act = QAction(line_icon("nerve"), "Optic Disc", menu)
            act.setToolTip("클릭한 곳을 시신경 유두로 지정합니다 (3D 시신경 위치)")
            act.triggered.connect(lambda: self.discPicked.emit(sp.x(), sp.y()))
            menu.addAction(act)
            act = QAction(line_icon("fovea"), "Macula", menu)
            act.setToolTip("클릭한 곳을 황반(중심와)으로 지정합니다 (3D에서 안구 뒤쪽 한가운데)")
            act.triggered.connect(lambda: self.foveaPicked.emit(sp.x(), sp.y()))
            menu.addAction(act)
        # (0.13.43: 화면에 맞춤 · 100% · 측정 지우기 · 미니맵 went — the toolbar · 측정 menu have them, the 미니맵 is
        #  always there when zoomed in)
        sub = menu.addMenu(line_icon("search"), "돋보기")
        sub.addSection("배율")
        for m in LOUPE_MAGS:
            a = QAction(f"{m}배", sub, checkable=True)
            a.setChecked(abs(self.loupe_mag - m) < 0.01)
            a.triggered.connect(lambda _=False, m=m: setattr(self, "loupe_mag", float(m)))
            sub.addAction(a)
        sub.addSection("크기")
        for name, px in LOUPE_SIZES:
            a = QAction(name, sub, checkable=True)
            a.setChecked(self.loupe_size == px)
            a.triggered.connect(lambda _=False, px=px: setattr(self, "loupe_size", int(px)))
            sub.addAction(a)
        self._popup(menu, gpos)

    def _popup(self, menu: QMenu, gpos: QPoint) -> None:
        menu.exec(gpos)

    # =====================================================================
    # export
    # =====================================================================
    def render_image(self) -> QImage:
        """The displayed (adjusted, oriented) image with its annotations, at full resolution."""
        pm = self._pix.pixmap()
        rect = QRectF(pm.rect())
        o = self._orient()
        br = o.mapRect(rect)
        img = QImage(int(round(br.width())), int(round(br.height())), QImage.Format.Format_RGB888)
        img.fill(QColor(0, 0, 0))
        p = QPainter(img)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.setTransform(o * QTransform.fromTranslate(-br.left(), -br.top()))
        self.scene().render(p, rect, rect)
        p.end()
        return img
