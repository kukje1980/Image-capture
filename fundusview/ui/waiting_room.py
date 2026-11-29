"""대기실 화면 (보기 → 대기실 화면): slides for a TV in the waiting room — what the camera takes in one shot, how
much more than an ordinary fundus photo, a few eye diseases, and when to have the fundus examined.

Only pictures the program makes itself are shown: a synthetic fundus (``demo.synth_fundus``) and the disease
pictures of ``diseases.py`` — never a photo of the library, never a name. The slides go on by themselves
(``SLIDE_MS``); ← → step, Esc (or a double click) ends. With a second monitor it opens there, else on this one.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QShortcut
from PySide6.QtWidgets import QWidget

from .. import diseases as D
from .. import fieldcompare as FC
from .. import imaging, placement
from ..profiles import get_profile
from . import theme
from .image_view import to_qimage

SLIDE_MS = 9000
SHOWN = ("당뇨망막병증", "나이관련 황반변성", "녹내장 (시신경 유두)", "망막박리")
NOTE = "설명용 모형 그림입니다."      # (diseases.NOTE_MODEL speaks of "this patient": nobody's here)


@dataclass
class Slide:
    title: str
    text: str
    picture: np.ndarray
    note: str = ""                 # small, under the text (설명용 그림입니다)
    accent: str = ""               # a line in colour (the advice)


def _sample():
    """A synthetic wide-field fundus as the program's own camera takes it, and its camera."""
    from .. import demo
    prof = get_profile("reticam")
    rgb = demo.synth_fundus(eye="OD", fov_deg=prof.fov_deg, fov_type=prof.fov_type, projection=prof.projection,
                            size=(1200, 1200), seed=11)
    cx, cy, r = imaging.detect_circle(rgb)
    cam = placement.Camera(cx, cy, r, prof.fov_deg, prof.fov_type, prof.projection, prof.viewpoint, prof.radial_c)
    return rgb, cam


def _short(text: str, n: int = 150) -> str:
    text = " ".join(text.split())
    if len(text) <= n:
        return text
    cut = text[:n]
    stop = max(cut.rfind(". "), cut.rfind("다."))
    return cut[:stop + 2].strip() if stop > n // 2 else cut.rstrip() + "…"


def slides() -> list[Slide]:
    rgb, cam = _sample()
    fov = FC.internal_fov(cam)
    out = [Slide(f"한 번에 망막의 약 {fov:.0f}°",
                 "초광각 안저카메라는 망막의 넓은 범위를 한 번에 촬영합니다. 가운데의 황반과 시신경부터 망막의 "
                 "주변부까지 한 장의 사진에서 확인할 수 있습니다.", rgb,
                 note="그림은 설명용 가상 사진입니다.")]
    pts = FC.outline(cam, FC.aim(cam))
    if pts is not None:
        out.append(Slide("일반 안저사진과 비교",
                         f"노란 원 안이 일반 안저카메라(45°)가 한 번에 담는 범위입니다. 그 바깥의 주변부에서 생기는 "
                         "망막박리 · 망막열공 · 당뇨망막병증의 변화도 한 장에서 함께 봅니다.", FC.picture(rgb, pts),
                         note="그림은 설명용 가상 사진입니다."))
    for name in SHOWN:
        d = D.BY_NAME.get(name)
        if d is None:
            continue
        pic = D.picture(name, min(1, len(d.stages) - 1))
        out.append(Slide(name, _short(d.about), pic.fundus, note=NOTE,
                         accent=("증상: " + _short(d.symptoms, 90)) if d.symptoms and d.symptoms != "—" else ""))
    normal = D.BY_NAME["정상 안저"]
    out.append(Slide("안저 검사, 언제 받나요?", _short(normal.care, 200), D.picture("정상 안저").fundus,
                     accent="눈이 불편하지 않아도 망막의 병은 조용히 진행할 수 있습니다.", note=NOTE))
    return out


class WaitingRoom(QWidget):
    """The slides on a whole screen: picture on the left, the words on the right, the clinic at the bottom."""
    closed = Signal()

    def __init__(self, clinic: str = "", parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("waitingRoom")
        self.setWindowTitle("대기실 화면")
        self.clinic = clinic
        self.slides = slides()
        self.index = 0
        self.timer = QTimer(self, timeout=lambda: self.step(1))
        self.timer.setInterval(SLIDE_MS)
        for key, fn in (("Right", lambda: self.step(1, by_hand=True)), ("Left", lambda: self.step(-1, by_hand=True)),
                        ("Esc", self.close)):
            QShortcut(QKeySequence(key), self, activated=fn)
        self._images = [to_qimage(np.ascontiguousarray(s.picture)) for s in self.slides]

    def start(self, screen=None) -> None:
        if screen is not None:
            self.setGeometry(screen.geometry())
        self.showFullScreen()
        self.timer.start()

    def step(self, d: int, by_hand: bool = False) -> None:
        self.index = (self.index + d) % len(self.slides)
        if by_hand:
            self.timer.start()               # (a slide chosen by hand stays its whole time)
        self.update()

    def mouseDoubleClickEvent(self, e) -> None:
        self.close()

    def closeEvent(self, e) -> None:
        self.timer.stop()
        self.closed.emit()
        super().closeEvent(e)

    @staticmethod
    def _font(px: float, bold: bool = False) -> QFont:
        f = QFont()
        f.setFamilies(theme.font_families())
        f.setPixelSize(max(8, int(px)))
        f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
        return f

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
                         | QPainter.RenderHint.TextAntialiasing)
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), QColor(12, 16, 22))
        s, img = self.slides[self.index], self._images[self.index]
        u = min(W / 1600.0, H / 900.0)              # (laid out for 1600 × 900, scaled to the screen)
        pad = 60 * u
        # the picture: left half, as large as fits
        box = QRectF(pad, pad, W * 0.5 - 1.5 * pad, H - 2.6 * pad)
        k = min(box.width() / img.width(), box.height() / img.height())
        w, h = img.width() * k, img.height() * k
        rect = QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h)
        path = QPainterPath()
        path.addRoundedRect(rect, 14 * u, 14 * u)
        p.save()
        p.setClipPath(path)
        p.drawImage(rect, img)
        p.restore()
        # the words: right half
        x = W * 0.5 + 0.5 * pad
        tw = W - x - pad
        y = pad + 40 * u
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap)
        for text, px, color, bold, gap in ((s.title, 52, theme.TEXT, True, 34), (s.text, 30, theme.TEXT2, False, 30),
                                           (s.accent, 30, theme.GREEN, True, 30), (s.note, 20, theme.TEXT3, False, 0)):
            if not text:
                continue
            p.setFont(self._font(px * u, bold))
            p.setPen(QColor(color))
            r = p.boundingRect(QRectF(x, y, tw, H), flags, text)
            p.drawText(QRectF(x, y, tw, H), flags, text)
            y += r.height() + gap * u
        # the bottom: the clinic, and where in the slides it is
        by = H - 1.1 * pad
        if self.clinic:
            p.setFont(self._font(28 * u, True))
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(pad, by - 20 * u, W * 0.5, 44 * u), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       self.clinic)
        n = len(self.slides)
        dot, gap = 12 * u, 22 * u
        x0 = W - pad - n * gap
        for i in range(n):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.TEXT if i == self.index else theme.FILL2))
            p.drawEllipse(QRectF(x0 + i * gap, by - dot / 2, dot, dot))
        p.end()
