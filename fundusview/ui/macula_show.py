"""황반 설명: where the light meets — first on the patient's photo, then on the 3D eye.

``MaculaShow`` plays a short presentation on an ``EyeView`` and the photo beside it
(``ScanPhotoView``), for explaining a fundus photo to a patient:

1. before the eye is shown, light gathers on the photo and comes to a point at the fovea —
   the macula (황반) is where the light that enters the eye is focused;
2. the eye fades in, cut in half along the photo's vertical meridian (세로 단면): parallel light
   enters through the pupil and the lens and meets at the fovea — the same place, on the eye;
3. the eye turns to the oblique view of the opened eye (the outer coats see-through) with the
   macula, the fovea and the optic disc marked on the retina, while the photo zooms in on the
   macula with its size (fovea ≈ 1.5 mm, macula ≈ 5.5 mm) and its distance from the disc;
4. the eye keeps turning slowly until the user takes over.

The fovea and the disc are the photo's own (found on import or marked by hand); a photo without a
fovea gets the place its disc gives (``placement.expected_fovea``). Ring sizes come from the
photo's field of view and projection (``placement.Camera``) — on a wide-field photo the macula is
small, on a 45° photo large. The timeline is a pure function of time (``frame``), so it is tested
without OpenGL.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QRadialGradient

from .. import placement
from .eye3d import EyeView
from .slit_scan import lerp, lerp_pose, ramp

GOLD = QColor(EyeView.MACULA_COLOR)
TEAL = QColor(EyeView.DISC_COLOR)
LIGHT = QColor(EyeView.FOCUS_COLOR)

# the caption of each step: (title, line)
STEPS = {
    1: ("① 빛이 모이는 곳 — 황반", "눈에 들어온 빛은 망막의 한가운데, 황반에 모입니다"),
    2: ("② 3D 안구에서", "빛은 각막 · 동공 · 수정체를 지나 황반의 가운데(중심와)에 맺힙니다"),
    3: ("③ 환자의 황반", "작은 원이 중심와(약 1.5 mm) — 가장 또렷하게 보는 곳, 점선이 황반(약 5.5 mm)"),
}


# -- the photo's macula -------------------------------------------------------------
@dataclass
class MaculaMarks:
    """The macula on a photo, in the pixels of the photo as given to ``ScanPhotoView.set_image``."""
    fovea: tuple[float, float]
    disc: tuple[float, float] | None
    r_fovea: float                   # ring radii (pixels): fovea · macula · disc
    r_macula: float
    r_disc: float
    disc_mm: float | None            # fovea ↔ disc along the retina
    source: str                      # "photo" (its fovea) · "disc" (where the disc puts it) · "centre"


def _ring_px(cam: placement.Camera, centre, radius_mm: float) -> float | None:
    """Radius in pixels of a circle of ``radius_mm`` on the retina around ``centre`` (median over the
    circle: the projection stretches a wide-field photo toward its edge)."""
    q = cam.direction(*centre)
    if q is None:
        return None
    c = q / np.linalg.norm(q)
    u = np.cross(c, (0.0, 1.0, 0.0)) if abs(c[1]) < 0.9 else np.cross(c, (1.0, 0.0, 0.0))
    u = u / np.linalg.norm(u)
    v = np.cross(c, u)
    a = radius_mm / placement.EYE_RADIUS_MM
    out = []
    for t in np.linspace(0.0, 2.0 * math.pi, 16, endpoint=False):
        px = cam.pixel(math.cos(a) * c + math.sin(a) * (math.cos(t) * u + math.sin(t) * v))
        if px is not None:
            out.append(math.hypot(px[0] - centre[0], px[1] - centre[1]))
    return float(np.median(out)) if out else None


def marks_for(cam: placement.Camera | None, fovea, disc, laterality: str | None,
              size: tuple[int, int]) -> MaculaMarks:
    """The macula of a photo: its fovea (else the one its disc gives, else the field centre), and the
    fovea · macula · disc rings sized on the retina by the photo's camera."""
    w, h = size
    source = "photo"
    fovea = None if fovea is None else (float(fovea[0]), float(fovea[1]))     # (x, y[, r]) → (x, y)
    disc = None if disc is None else (float(disc[0]), float(disc[1]))
    if fovea is None and cam is not None and disc is not None:
        fovea, source = placement.expected_fovea(cam, disc, laterality), "disc"
    if fovea is None:
        fovea, source = ((cam.cx, cam.cy) if cam is not None else (w / 2.0, h / 2.0)), "centre"
    fovea = (float(fovea[0]), float(fovea[1]))
    rf = rm = rd = mm = None
    if cam is not None:
        rf = _ring_px(cam, fovea, EyeView.FOVEA_MM)
        rm = _ring_px(cam, fovea, EyeView.MACULA_MM)
        rd = _ring_px(cam, disc, EyeView.DISC_MM) if disc is not None else None
        if disc is not None:
            a, b = cam.direction(*fovea), cam.direction(*disc)
            if a is not None and b is not None:
                mm = math.radians(placement.angle_between(a, b)) * placement.EYE_RADIUS_MM
    if rm is None:                    # no camera: a 45° photo's proportions
        rm = 0.11 * min(w, h)
    rf = rf or rm * EyeView.FOVEA_MM / EyeView.MACULA_MM
    rd = rd or rm * EyeView.DISC_MM / EyeView.MACULA_MM
    return MaculaMarks(fovea, disc, float(rf), float(rm), float(rd), mm, source)


# -- drawing on the photo -----------------------------------------------------------
def _font(px: float, bold: bool = True) -> QFont:
    f = QFont()
    f.setPixelSize(max(9, round(px)))
    f.setBold(bold)
    return f


def _pill(p: QPainter, text: str, anchor: QPointF | None, at: QPointF, color: QColor, px: float, alpha: float,
          bounds: QRectF | None = None) -> None:
    """A name in a coloured box at ``at``, with a line to ``anchor``; kept inside ``bounds``."""
    if alpha <= 0.01:
        return
    f = _font(px)
    w, h = QFontMetricsF(f).horizontalAdvance(text) + px * 1.1, px * 1.75
    box = QRectF(at.x() - w / 2, at.y() - h / 2, w, h)
    if bounds is not None:
        b = bounds.adjusted(6, 6, -6, -6)
        box.moveLeft(min(max(box.left(), b.left()), b.right() - w))
        box.moveTop(min(max(box.top(), b.top()), b.bottom() - h))
    a = int(255 * min(1.0, alpha))
    c = QColor(color)
    c.setAlpha(a)
    if anchor is not None:
        p.setPen(QPen(QColor(0, 0, 0, a // 2), 3.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(box.center(), anchor)
        p.setPen(QPen(c, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(box.center(), anchor)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(anchor, 3.6, 3.6)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c)
    p.drawRoundedRect(box, h / 2, h / 2)
    p.setFont(f)
    p.setPen(QColor(10, 16, 22, a))
    p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


def _ring(p: QPainter, c: QPointF, r: float, color: QColor, alpha: float, width: float, dashed: bool = False) -> None:
    if alpha <= 0.01 or r <= 0.5:
        return
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(0, 0, 0, int(110 * alpha)), width + 2.4))
    p.drawEllipse(c, r, r)
    col = QColor(color)
    col.setAlphaF(min(1.0, alpha))
    p.setPen(QPen(col, width, Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawEllipse(c, r, r)


def _glow(p: QPainter, c: QPointF, r: float, alpha: float) -> None:
    if alpha <= 0.01 or r <= 0.5:
        return
    g = QRadialGradient(c, r)
    g.setColorAt(0.0, QColor(255, 255, 245, int(250 * alpha)))
    g.setColorAt(0.25, QColor(255, 222, 140, int(210 * alpha)))
    g.setColorAt(1.0, QColor(255, 200, 110, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(c, r, r)


def paint_photo(p: QPainter, view, f: MFrame, mk: MaculaMarks, clock: float) -> None:
    """The photo's part of the presentation: light gathering at the fovea, the rings and names, the
    caption of the step. ``view`` is the ``ScanPhotoView`` (its zoom is already applied)."""
    rect = view.image_rect()
    if rect.isEmpty():
        return
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    k = view.widget_scale()
    fv = view.widget_point(*mk.fovea)
    rf, rm = mk.r_fovea * k, mk.r_macula * k
    px = max(12.0, min(rect.width(), rect.height()) / 38.0)          # letter size for this panel
    p.save()
    p.setClipRect(rect)
    gather = f.gather * (1.0 - f.zoom)
    if gather > 0.0:                          # the rest of the retina dims as the light gathers
        far = max(rect.width(), rect.height())
        g = QRadialGradient(fv, far)
        hole = min(0.95, rm * 1.25 / far)
        g.setColorAt(0.0, QColor(0, 0, 0, 0))
        g.setColorAt(hole, QColor(0, 0, 0, 0))
        g.setColorAt(min(1.0, hole + 0.25), QColor(0, 0, 0, int(140 * gather)))
        g.setColorAt(1.0, QColor(0, 0, 0, int(180 * gather)))
        p.fillRect(rect, g)
        flow = clock * 0.45 + f.gather * 1.6        # rings and grains of light, all moving in to the fovea
        r0, r1 = 0.55 * min(rect.width(), rect.height()), 0.4 * rf
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(4):
            u = (flow + i / 4.0) % 1.0
            c = QColor(LIGHT)
            c.setAlphaF(min(1.0, (0.35 + 0.65 * u) * (1.0 - u) * 2.2 * gather))
            p.setPen(QPen(c, 2.0 + 3.0 * u))
            rr = r0 * (1.0 - u) + r1 * u
            p.drawEllipse(fv, rr, rr)
        p.setPen(Qt.PenStyle.NoPen)
        for j in range(28):
            ang = j * 2.399963
            u = (flow * 0.8 + j * 0.37) % 1.0
            rr = r0 * 1.05 * (1.0 - u) + r1 * u
            p.setBrush(QColor(255, 236, 190, int(220 * u * gather)))
            p.drawEllipse(QPointF(fv.x() + rr * math.cos(ang), fv.y() + rr * math.sin(ang)), 2.4, 2.4)
    pulse = 0.88 + 0.12 * math.sin(clock * 3.0)
    _glow(p, fv, max(rf * 2.2, px) * pulse, ramp(f.gather, 0.45, 0.85) * (1.0 - 0.45 * f.zoom))
    m = f.marks
    _ring(p, fv, rm, GOLD, m, 2.2, dashed=True)
    _ring(p, fv, rf, GOLD, m, 2.6)
    dc = None
    if mk.disc is not None:
        dc = view.widget_point(*mk.disc)
        _ring(p, dc, mk.r_disc * k * 1.05, TEAL, m * (1.0 - 0.6 * f.zoom), 2.2)
    p.restore()
    near = 1.0 - ramp(f.zoom, 0.0, 0.5)                    # names of the whole photo · then the sizes
    close = ramp(f.zoom, 0.5, 1.0)
    up = -1.0 if fv.y() > rect.center().y() - rect.height() * 0.15 else 1.0
    _pill(p, "황반 — 빛이 모이는 곳", QPointF(fv.x(), fv.y() + up * rm),
          QPointF(fv.x(), fv.y() + up * (rm + px * 2.4)), GOLD, px * 1.15, m * near, rect)
    if dc is not None and rect.contains(dc):
        _pill(p, "시신경 유두", QPointF(dc.x(), dc.y() - mk.r_disc * k), QPointF(dc.x(), dc.y() - mk.r_disc * k - px * 2.2),
              TEAL, px, m * near * 0.95, rect)
    if close > 0.0:
        d = 0.7071
        _pill(p, "중심와 · 약 1.5 mm", QPointF(fv.x() + rf * d, fv.y() - rf * d),
              QPointF(fv.x() + rm * 0.62, fv.y() - rm * 0.72), GOLD, px * 1.1, close, rect)
        _pill(p, "황반 · 약 5.5 mm", QPointF(fv.x() - rm * d, fv.y() + rm * d),
              QPointF(fv.x() - rm * d, fv.y() + rm * d + px * 2.4), GOLD, px * 1.1, close, rect)
        if dc is not None:                    # toward the disc, with the distance along the retina
            ang = math.atan2(dc.y() - fv.y(), dc.x() - fv.x())
            reach = min(rm * 1.9, 0.46 * min(rect.width(), rect.height()))
            s0 = QPointF(fv.x() + math.cos(ang) * rm * 1.08, fv.y() + math.sin(ang) * rm * 1.08)
            e0 = QPointF(fv.x() + math.cos(ang) * reach, fv.y() + math.sin(ang) * reach)
            col = QColor(TEAL)
            col.setAlphaF(close)
            p.setPen(QPen(col, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(s0, e0)
            for s in (0.43, -0.43):
                p.drawLine(e0, QPointF(e0.x() - 14 * math.cos(ang + s), e0.y() - 14 * math.sin(ang + s)))
            text = "시신경 유두 쪽" + (f" · 약 {mk.disc_mm:.1f} mm" if mk.disc_mm else "")
            mid = QPointF((s0.x() + e0.x()) / 2, (s0.y() + e0.y()) / 2)
            _pill(p, text, mid, QPointF(mid.x(), mid.y() + (px * 2.6 if mid.y() < fv.y() + 1 else -px * 2.6)),
                  TEAL, px * 0.95, close, rect)
    _caption(p, view, f.step, px)


def _caption(p: QPainter, view, step: int, px: float) -> None:
    """The step's title and line in a box at the top left; the line wraps on a narrow panel."""
    title, line = STEPS.get(step, ("", ""))
    if not title:
        return
    tf, lf = _font(px * 1.45), _font(px * 0.95, bold=False)
    tm, lm = QFontMetricsF(tf), QFontMetricsF(lf)
    room = max(px * 8.0, view.width() - 4.0 * px)                      # text width the panel allows
    tw = min(room, max(tm.horizontalAdvance(title), lm.horizontalAdvance(line)) + 1.0)
    flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap)
    th = tm.boundingRect(QRectF(0, 0, tw, 1e4), flags, title).height()
    lh = lm.boundingRect(QRectF(0, 0, tw, 1e4), flags, line).height()
    box = QRectF(px, px, tw + 2.0 * px, th + lh + px * 1.6)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(8, 13, 18, 200))
    p.drawRoundedRect(box, px * 0.7, px * 0.7)
    p.setFont(tf)
    p.setPen(GOLD)
    p.drawText(QRectF(box.left() + px, box.top() + px * 0.6, tw, th), flags, title)
    p.setFont(lf)
    p.setPen(QColor(226, 232, 240))
    p.drawText(QRectF(box.left() + px, box.top() + px * 0.6 + th + px * 0.3, tw, lh), flags, line)


# -- the presentation ---------------------------------------------------------------
@dataclass
class MFrame:
    """Everything the presentation sets at one moment."""
    pose: dict
    half: float
    xray: float
    dark: float           # the eye hidden (0 … 1): the photo comes first
    focus: float          # light through the pupil to the fovea, on the section
    focus_alpha: float
    macula_mark: float    # rings on the 3D retina
    gather: float         # the photo: light gathering at the fovea
    marks: float          # the photo: rings and names
    zoom: float           # the photo: 0 whole … 1 the macula
    step: int             # caption 1 · 2 · 3
    phase: str


class MaculaShow(QObject):
    """Plays the 황반 설명 presentation on an ``EyeView`` and a ``ScanPhotoView``."""

    finished = Signal()          # the timeline is over (the eye keeps turning)
    stopped = Signal()           # the user took over, or stop() was called

    T_PHOTO = 4.4                # 1. the photo: the light gathers at the macula (the eye still dark)
    T_SECTION = (4.4, 10.4)      # 2. the eye fades in, cut in half: light through the pupil to the fovea
    T_TURN = (10.4, 14.4)        # 3. to the oblique view, the macula marked; the photo zooms in
    END_HALF = 0.62              # as the slit scan ends: the section plane 40 % of the radius off the axis
    SPIN_RATE = 12.0             # °/s afterwards

    def __init__(self, eye, photo=None, parent=None):
        super().__init__(parent)
        self.eye, self.photo = eye, photo
        self.marks: MaculaMarks | None = None
        self._timer = QTimer(self, interval=16, timeout=self._tick)
        self._t0 = 0.0
        self._start_pose: dict = {}
        self._start_half = self._start_xray = 0.0
        self._side: dict = {}
        self._end: dict = {}
        self._last: MFrame | None = None
        self.playing = False
        eye.interacted.connect(self._on_user)

    @property
    def total(self) -> float:
        return self.T_TURN[1]

    def active(self) -> bool:
        return self._timer.isActive()

    def start(self, marks: MaculaMarks | None) -> None:
        eye = self.eye
        eye.stop_motion()                     # a flick, a glide or 들어가며 보기 in progress ends here
        eye.journey_end()
        if eye.walk:
            eye.set_walk(False)
        eye.mode, eye.out_fov = "outside", 38.0
        eye.section_axis = "v"                # 세로 단면: the light comes in from the side, as in the photo
        self.marks = marks
        self._start_pose = eye.pose()
        self._start_half, self._start_xray = eye.half, eye.xray
        self._side, self._end = eye.section_pose("v"), eye.showcase_pose("v")
        if self.photo is not None:
            self.photo.set_scan(None)
            self.photo.overlay = self._paint_photo
        self._t0 = time.monotonic()
        self.playing = True
        self._apply(self.frame(0.0))
        self._timer.start()

    def stop(self) -> None:
        """Stop where it is: the plain 세로 단면 before the turn, the opened see-through eye after it."""
        if not self._timer.isActive():
            return
        self._timer.stop()
        was_playing, self.playing = self.playing, False
        t = time.monotonic() - self._t0
        eye = self.eye
        eye.dark = eye.focus = eye.focus_alpha = eye.macula_mark = 0.0
        if was_playing and t < self.T_TURN[0]:
            eye.half, eye.xray = 1.0, 0.0
        else:
            eye.half, eye.xray = self.END_HALF, 1.0
        eye.update()
        if self.photo is not None:
            self.photo.overlay, self.photo.src = None, None
            self.photo.update()
        self._last = None
        self.stopped.emit()

    def _on_user(self) -> None:
        if self._timer.isActive():
            self.stop()

    def frame(self, t: float) -> MFrame:
        """The presentation at time ``t`` (seconds from the start)."""
        side, end = self._side, self._end
        if t < self.T_PHOTO:                                      # 1. the photo first
            k = ramp(t, 0.4, 1.2)                                 # the eye turns to the side while it goes dark
            return MFrame(lerp_pose(self._start_pose, side, k), lerp(self._start_half, 1.0, k),
                          lerp(self._start_xray, 0.0, k), ramp(t, 0.0, 0.6), 0.0, 0.0, 0.0,
                          ramp(t, 0.3, 3.4), ramp(t, 2.6, 3.6), 0.0, 1, "photo")
        t0, t1 = self.T_SECTION
        if t < t1:                                                # 2. the eye: the light meets at the fovea
            return MFrame(side, 1.0, 0.0, 1.0 - ramp(t, t0, t0 + 0.8), ramp(t, t0 + 0.7, t0 + 4.0), 1.0, 0.0,
                          lerp(1.0, 0.45, ramp(t, t0, t0 + 1.0)), 1.0, 0.0, 2, "section")   # the eye now leads
        t0, t1 = self.T_TURN
        if t < t1:                                                # 3. the macula on the retina · on the photo
            return MFrame(lerp_pose(side, end, ramp(t, t0, t1)),
                          lerp(1.0, self.END_HALF, ramp(t, t0 + 0.3, t1 - 0.6)), ramp(t, t0, t0 + 1.8), 0.0,
                          1.0, 1.0 - ramp(t, t0, t0 + 0.8), ramp(t, t0 + 1.4, t0 + 2.8),
                          0.45, 1.0, ramp(t, t0 + 0.4, t0 + 3.0), 3, "turn")
        ts = t - t1                                               # 4. keep turning, gently speeding up
        spin = self.SPIN_RATE * (ts - 1.5 * (1.0 - math.exp(-ts / 1.5)))
        return MFrame(dict(end, yaw=(end["yaw"] + spin) % 360.0), self.END_HALF, 1.0, 0.0, 1.0, 0.0, 1.0,
                      0.45, 1.0, 1.0, 3, "spin")

    def zoom_rect(self, zoom: float) -> QRectF | None:
        """The part of the photo's pixmap shown: all of it (0) … a square around the macula (1)."""
        photo, mk = self.photo, self.marks
        if photo is None or mk is None or not photo.has_image() or zoom <= 0.0:
            return None
        full = QRectF(photo._pix.rect())
        c = photo.pixmap_point(*mk.fovea)
        half = 2.3 * mk.r_macula * photo._crop[2]
        goal = QRectF(c.x() - half, c.y() - half, 2 * half, 2 * half)
        k = min(1.0, zoom)
        return QRectF(lerp(full.left(), goal.left(), k), lerp(full.top(), goal.top(), k),
                      lerp(full.width(), goal.width(), k), lerp(full.height(), goal.height(), k))

    def _apply(self, f: MFrame) -> None:
        eye = self.eye
        eye.half, eye.xray, eye.dark = f.half, f.xray, f.dark
        eye.focus, eye.focus_alpha, eye.macula_mark = f.focus, f.focus_alpha, f.macula_mark
        eye.fov_sweep = eye.fov_alpha = eye.fov_ring = 0.0    # (화각 표시 waits: its angle would cover the light)
        p = f.pose
        eye.yaw, eye.pitch, eye.dist = p["yaw"], p["pitch"], p["dist"]
        eye.target = np.asarray(p["target"], np.float64)
        eye.update()
        self._last = f
        if self.photo is not None:
            self.photo.src = self.zoom_rect(f.zoom)
            self.photo.update()

    def _paint_photo(self, painter: QPainter, view) -> None:
        if self._last is not None and self.marks is not None:
            paint_photo(painter, view, self._last, self.marks, time.monotonic() - self._t0)

    def _tick(self) -> None:
        t = time.monotonic() - self._t0
        self._apply(self.frame(t))
        if self.playing and t >= self.total:
            self.playing = False
            self.finished.emit()
