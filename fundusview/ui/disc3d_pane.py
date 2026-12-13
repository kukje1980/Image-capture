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

C/D (0.13.69): with the shape, the disc's margin (``glaucoma.find_disc_margin``) and the cup on the shape's line
of equal depth (``disc3d.cup_from_surface``) are found as 녹내장 분석's C/D tab finds them, drawn on the turned
disc (green · yellow) and the vertical C/D written in the corner. By hand: a point of a line is dragged where it
belongs, the line between two points makes the whole line larger or smaller; what was set by hand is the
photo's (``outlined`` — kept by the main window) until [↺ 자동]. The C/D chip hides / shows the lines.
"""
from __future__ import annotations

import math
from collections import OrderedDict

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .. import disc3d
from .. import glaucoma as G
from . import theme
from .image_view import to_qimage

FIELD = 3.5              # the picture is this many disc diameters across (녹내장 분석's 보통)
TEX_PX = 512             # … cut to this many pixels a side (the pane is small: 640 is not needed)
YAW, PITCH = -24.0, 30.0     # the first view: the disc at a slant, the cup's far wall in sight
RELIEF = 1.5             # depth as 녹내장 분석's 깊이 과장 150 %: in a pane this small the hollow reads at a glance
LIMIT = 65.0             # how far it turns (degrees)
TURN = 0.35              # degrees per pixel dragged
ZOOM, ZOOM_RANGE = 1.15, (0.55, 2.6)     # (0.13.69: nearer at first — the disc a third of the pane)
DRAG_PX = 420            # while dragged: drawn at most this large (sharp again when let go)
MAX_PX = 900             # … and never larger than this
DELAY_MS = 120           # a new photo: worked out once the photos stop changing this long
SHAPES_KEPT = 6          # the shapes of the last photos, kept
BG = (12, 12, 13)        # the pane's own black (style.qss: QFrame#ovPane)
NO_DISC = "시신경 유두를 찾지 못했습니다\n큰 사진에서 오른쪽 클릭 → 시신경유두로 지정"
BADGE = "3D · 추정"
GRAB_PX = 10             # C/D: a point of a line is taken this near (px on screen) …
LINE_PX = 7              # … and the line itself this near
SIZE_RANGE = (0.3, 3.0)  # a line dragged: the whole line this much smaller / larger at most
CD_NONE = "컵을 찾지 못함 — 노란 선을 끌어 맞추세요"


def auto_outlines(src: np.ndarray, H: np.ndarray, info: dict | None = None) -> dict:
    """The disc's margin and the cup of the picture ``src`` (cut round the disc, ``FIELD`` disc diameters
    wide) with the shape ``H``, as 녹내장 분석's 자동 맞춤 puts them: ``{"disc", "cup"`` — ``G.RING`` points each,
    pixels of ``src`` — ``"found": {"disc", "cup"}}``. What is not found is an oval of the size expected."""
    n = float(src.shape[0])
    r, c = n / FIELD / 2.0, (n - 1) / 2.0
    margin = G.find_disc_margin(src, 1.0 / FIELD)
    disc = (np.asarray(margin["pts"], np.float64) if margin is not None
            else G.ring({"cx": c, "cy": c, "rx": r * 0.95, "ry": r * 1.05}))
    cup = None
    if (info or {}).get("cup", True):
        kh = H.shape[0] / n
        got = disc3d.cup_from_surface(H, G.moved({"pts": disc}, kh, 0.5 * kh - 0.5, 0.5 * kh - 0.5))
        if got is not None:
            cup = G.ring({"poly": (got[1].astype(np.float64) + 0.5) / kh - 0.5})
    found = {"disc": margin is not None, "cup": cup is not None}
    if cup is None:
        o = G.centre({"pts": disc})
        cup = o + (disc - o) * 0.5
    return {"disc": disc, "cup": np.asarray(cup, np.float64), "found": found}


class Disc3DView(QWidget):
    """The optic disc of one photo as a turned surface. :meth:`set_disc` hands it the photo, its disc and
    the disc's size; the work is done when the view is on screen (and the photos have stopped changing)."""

    activated = Signal()         # double click (Detail: the flat picture again)
    outlined = Signal(int, object)   # C/D lines set by hand: photo id, {"disc", "cup"} (photo px) — None: 자동 again
    looked = Signal()            # the zoom, or the lines shown / hidden, changed (remembered by the window)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(60, 60)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)      # ← → stay the big photo's (the photo before / after)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)                      # (the cursor says what is under it: a line, a chip)
        self.lines_on = True                 # C/D: the two lines drawn (the number is written either way)
        self._image_id = None
        self._auto: dict | None = None       # the lines as found (auto_outlines; texture px)
        self._lines: dict | None = None      # … as they stand: {"disc", "cup"} (texture px)
        self._hand = False                   # set by hand (this photo)
        self._cd: dict | None = None         # glaucoma.cdr_metrics of them
        self._chips: dict = {}               # the chips drawn last: name → QRectF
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
                 disc: tuple[float, float], disc_px: float, method: str = "hybrid",
                 marks: dict | None = None) -> None:
        """The disc at ``disc`` (px), ``disc_px`` across, of photo ``image_id``: ``texture`` (the photo as
        shown — processed, filtered) is laid on the shape worked out from ``shape_from`` (the photo as taken,
        the same size; None: ``texture``). ``marks``: the photo's C/D lines set by hand (``{"disc", "cup"}``,
        ``G.RING`` points each in the photo's pixels; None: as found)."""
        method = method if method in disc3d.METHODS else "hybrid"
        if shape_from is None or shape_from.shape[:2] != texture.shape[:2]:
            shape_from = texture
        side = FIELD * max(float(disc_px), 8.0)
        key = (image_id, round(float(disc[0]), 1), round(float(disc[1]), 1), round(side, 1), method)
        self.method = method
        self._note = ""
        self._field = (float(disc[0]) - side / 2.0, float(disc[1]) - side / 2.0, side)
        self._job = dict(key=key, texture=texture, shape_from=shape_from, disc=disc, side=side,
                         tex_id=(id(texture), texture.shape), marks=marks)
        if self._shown_key == (key, self._job["tex_id"]):
            self._job = None                 # (already so)
            if self._drag is None:
                self._take_marks(marks)
                self.update()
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
        self._image_id = None
        self._auto = self._lines = self._cd = None
        self._hand = False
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
        changed = self.zoom != ZOOM
        self.yaw, self.pitch, self.zoom = YAW, PITCH, ZOOM
        self._render()
        if changed:
            self.looked.emit()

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
        kept = self._shapes.get(job["key"])
        if kept is None:
            src = tex if job["shape_from"] is job["texture"] else self._cut(job["shape_from"], cx, cy, job["side"])
            info: dict = {}
            H = disc3d.height_one_photo(src, 1.0 / FIELD, job["key"][-1], info=info)
            try:
                auto = auto_outlines(src, H, info)
            except Exception:                # (the lines are an extra: the turned disc is shown without)
                auto = None
            self._shapes[job["key"]] = (H, auto)
            while len(self._shapes) > SHAPES_KEPT:
                self._shapes.popitem(last=False)
        else:
            H, auto = kept
            self._shapes.move_to_end(job["key"])
        self._tex, self._H = tex, H
        self._image_id, self._auto = job["key"][0], auto
        self._drag = None
        self._take_marks(job["marks"])
        self._depth = RELIEF * disc3d.DEPTH_DD * TEX_PX / FIELD
        self._shown_key = (job["key"], job["tex_id"])
        self._render()

    # -- C/D: the two lines -------------------------------------------------------------------------------
    def _take_marks(self, marks: dict | None) -> None:
        """The lines as they stand: the photo's own (set by hand, photo px) or as found."""
        self._lines, self._hand = None, False
        if self._auto is None or self._field is None:
            self._cd = None
            return
        x0, y0, side = self._field
        k = TEX_PX / side
        try:
            hand = {w: (np.asarray(marks[w], np.float64).reshape(G.RING, 2) - (x0, y0)) * k - 0.5
                    for w in ("disc", "cup")} if marks else None
        except (KeyError, TypeError, ValueError):
            hand = None
        if hand is not None:
            self._lines, self._hand = hand, True
        else:
            self._lines = {w: self._auto[w].copy() for w in ("disc", "cup")}
        self._measure()

    def _measure(self) -> None:
        try:
            self._cd = G.cdr_metrics({"pts": self._lines["disc"]}, {"pts": self._lines["cup"]})
        except Exception:
            self._cd = None

    def cd(self) -> float | None:
        """The vertical C/D of the lines as they stand — None: nothing shown, or no cup found (and none set)."""
        if self._cd is None or not (self._hand or self._auto["found"]["cup"]):
            return None
        return float(self._cd["vertical"])

    def by_hand(self) -> bool:
        return self._hand

    def marks(self) -> dict | None:
        """The lines as they stand in the photo's pixels (``{"disc", "cup"}``: lists of ``G.RING`` points)."""
        if self._lines is None or self._field is None:
            return None
        x0, y0, side = self._field
        k = side / TEX_PX
        return {w: [[round(float(x), 1), round(float(y), 1)] for x, y in (self._lines[w] + 0.5) * k + (x0, y0)]
                for w in ("disc", "cup")}

    def set_lines(self, disc=None, cup=None) -> None:
        """A line (or both) put by hand — ``G.RING`` points each, in the photo's pixels — and told (``outlined``)."""
        if self._lines is None:
            return
        x0, y0, side = self._field
        for w, pts in (("disc", disc), ("cup", cup)):
            if pts is not None:
                self._lines[w] = (np.asarray(pts, np.float64).reshape(G.RING, 2) - (x0, y0)) * (TEX_PX / side) - 0.5
        self._hand = True
        self._measure()
        self.update()
        self.outlined.emit(self._image_id, self.marks())

    def auto_lines(self) -> None:
        """[↺ 자동]: the lines as found again (what was set by hand is given up)."""
        if self._auto is None or not self._hand:
            return
        self._take_marks(None)
        self.update()
        self.outlined.emit(self._image_id, None)

    def show_lines(self, on: bool) -> None:
        if self.lines_on != bool(on):
            self.lines_on = bool(on)
            self.update()
            self.looked.emit()

    def _square(self) -> tuple[float, float, float]:
        """The picture on the widget: (x, y, side)."""
        side = float(min(self.width(), self.height()))
        return (self.width() - side) / 2.0, (self.height() - side) / 2.0, side

    def _seen(self, pts) -> np.ndarray:
        """Where points of the texture are on the widget, on the turned disc."""
        ox, oy, side = self._square()
        return disc3d.project(pts, self._H, self._depth, self.yaw, self.pitch, n=TEX_PX, out_px=side,
                              zoom=self.zoom, perspective=disc3d.VIEW_DIST) + (ox, oy)

    def _under(self, x: float, y: float):
        """What of the lines is at the widget's ``(x, y)``: ``("pt", line, i)`` · ``("size", line)`` · None —
        the cup's before the disc's (where they run together the inner one is meant)."""
        if self._lines is None or not self.lines_on or self._H is None:
            return None
        best = None
        for w in ("cup", "disc"):
            d = np.hypot(*(self._seen(self._lines[w]) - (x, y)).T)
            i = int(np.argmin(d))
            if d[i] <= GRAB_PX and (best is None or d[i] < best[0]):
                best = (float(d[i]), ("pt", w, i))
        if best is not None:
            return best[1]
        for w in ("cup", "disc"):
            line = self._seen(G.curve({"pts": self._lines[w]}))
            if float(np.hypot(*(line - (x, y)).T).min()) <= LINE_PX:
                return ("size", w)
        return None

    def _chip_at(self, x: float, y: float) -> str | None:
        for name, box in self._chips.items():
            if box.contains(QPointF(x, y)):
                return name
        return None

    def _drag_line(self, x: float, y: float) -> None:
        kind, w = self._drag[0], self._drag[1]
        if kind == "pt":
            ox, oy, side = self._square()
            u = disc3d.unproject(np.array([[x - ox, y - oy]]), self._H, self._depth, self.yaw, self.pitch, n=TEX_PX,
                                 out_px=side, zoom=self.zoom, perspective=disc3d.VIEW_DIST)[0]
            self._lines[w][self._drag[2]] = np.clip(u, 0.0, TEX_PX - 1.0)
        else:                                # the whole line larger / smaller about its middle
            _kind, _w, pts0, mid, seen_mid, d0 = self._drag
            f = math.hypot(x - seen_mid[0], y - seen_mid[1]) / max(d0, 1.0)
            self._lines[w] = mid + (pts0 - mid) * float(np.clip(f, *SIZE_RANGE))
        self._hand = True
        self._measure()
        self.update()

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
            self._paint_cd(p)
        elif self._note:
            self._chips = {}
            f = QFont(self.font())
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(170, 176, 186))
            p.drawText(QRectF(10, 10, self.width() - 20, self.height() - 20),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._note)
        p.end()

    def _paint_cd(self, p: QPainter) -> None:
        """The two lines on the turned disc, and the C/D in the corner (its chips: ``_chips``)."""
        self._chips = {}
        if self._lines is None or self._H is None:
            return
        found = self._hand or self._auto["found"]["cup"]
        if self.lines_on:
            for w, color in (("disc", QColor(theme.GREEN)), ("cup", QColor(theme.YELLOW))):
                line = self._seen(G.curve({"pts": self._lines[w]}))
                poly = QPolygonF([QPointF(float(x), float(y)) for x, y in line])
                pen = QPen(color, 1.8)
                if w == "cup" and not found:
                    pen.setStyle(Qt.PenStyle.DashLine)       # (a guess of its size: not a cup found)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(0, 0, 0, 110), 3.4))    # (on a pale disc too)
                p.drawPolygon(poly)
                p.setPen(pen)
                p.drawPolygon(poly)
                p.setPen(QPen(QColor(0, 0, 0, 170), 1.0))
                p.setBrush(color)
                for x, y in self._seen(self._lines[w]):
                    p.drawEllipse(QPointF(float(x), float(y)), 3.6, 3.6)
        v = self.cd()
        f = QFont(self.font())
        f.setPixelSize(15)
        f.setBold(True)
        p.setFont(f)
        text = f"C/D {v:.2f}" if v is not None else "C/D –"
        box = QRectF(6, 6, p.fontMetrics().horizontalAdvance(text) + 16, 24)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 165))
        p.drawRoundedRect(box, 7, 7)
        p.setPen(QColor(178, 184, 194) if v is None else
                 QColor(theme.RED if v >= 0.7 else theme.ORANGE if v >= 0.5 else theme.GREEN))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        self._chips["cd"] = box
        f.setPixelSize(11)
        f.setBold(False)
        p.setFont(f)
        if self._hand:
            more, name = "직접 · ↺ 자동", "auto"
        elif v is None:
            more, name = CD_NONE, ""
        else:
            more, name = f"자동 · 수평 {self._cd['horizontal']:.2f}", ""
        side = QRectF(box.right() + 5, 9, p.fontMetrics().horizontalAdvance(more) + 12, 18)
        if side.right() > self.width() - 4:                  # (a narrow pane: under the number)
            side.moveTo(6, box.bottom() + 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(side, 6, 6)
        p.setPen(QColor(theme.ORANGE) if v is None else QColor(210, 214, 222))
        p.drawText(side, Qt.AlignmentFlag.AlignCenter, more)
        if name:
            self._chips[name] = side

    # -- the mouse ---------------------------------------------------------------------------------------
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self._tex is not None:
            pos = e.position()
            chip = self._chip_at(pos.x(), pos.y())
            if chip is not None:
                self.auto_lines() if chip == "auto" else self.show_lines(not self.lines_on)
                e.accept()
                return
            hit = self._under(pos.x(), pos.y())
            if hit is not None and hit[0] == "pt":
                self._drag = hit
            elif hit is not None:
                pts0 = self._lines[hit[1]].copy()
                mid = np.asarray(G.centre({"pts": pts0}))
                seen = self._seen(mid[None, :])[0]
                self._drag = ("size", hit[1], pts0, mid, seen, math.hypot(pos.x() - seen[0], pos.y() - seen[1]))
            else:
                self._drag = (pos.x(), pos.y(), self.yaw, self.pitch)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif e.button() == Qt.MouseButton.RightButton:
            self.reset_view()                # (as on the 3D eye: a right click is the first view)
        e.accept()

    def mouseMoveEvent(self, e) -> None:
        pos = e.position()
        if self._drag is None:
            over = self._chip_at(pos.x(), pos.y()) or self._under(pos.x(), pos.y())
            self.setCursor(Qt.CursorShape.PointingHandCursor if over is not None else Qt.CursorShape.OpenHandCursor)
        elif isinstance(self._drag[0], str):
            self._drag_line(pos.x(), pos.y())
        else:
            x0, y0, yaw, pitch = self._drag
            self.set_view(yaw + (pos.x() - x0) * TURN, pitch - (pos.y() - y0) * TURN)
        e.accept()

    def mouseReleaseEvent(self, e) -> None:
        if self._drag is not None and e.button() == Qt.MouseButton.LeftButton:
            line, self._drag = isinstance(self._drag[0], str), None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if line:
                if self._hand:
                    self.outlined.emit(self._image_id, self.marks())
            else:
                self._render()               # sharp again
        e.accept()

    def mouseDoubleClickEvent(self, e) -> None:
        pos = e.position()
        if self._chip_at(pos.x(), pos.y()):
            self.mousePressEvent(e)          # (on a chip: a second click there, not "flat again")
            return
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
            self.looked.emit()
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


__all__ = ["Disc3DView", "FIELD", "YAW", "PITCH", "auto_outlines"]
