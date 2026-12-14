"""진료실 설명 모드 (환자 설명 → 진료실 설명 모드 · F5 · 명령 툴바의 [설명]).

**설명 모드**: one window on the whole screen that takes the patient through the photo scene by scene —
① 사진 · 표시한 곳 (the photo, its 병변 핀 by number, and what each is in large letters), ② 초광각 vs 일반 (a
wide-field photo only: the 45° field of an ordinary camera opening out to the whole photo — the 3D 안구
scene went in 0.13.42), 빛이 모이는 곳 · 황반 (the light meets at the macula: on the photo, then on the 3D
eye — macula_show.py; a fundus photo, with OpenGL), 예전 사진과 비교, ③ 질환 설명 (the disease pictures of the 질환 샘플 window, the stages
in large buttons), ④ 환자가 보는 모습 (where the pins lie in what the patient sees; only with pins). ← → or
PageUp · PageDown go from one to the next, a scene's button goes straight to it, Esc ends. Nothing of the
program's window is seen: no menus, no patient list — and no name: the line over the photo says which eye,
the day and the kind of photo only.

(The 환자 모니터 — a second monitor showing only the photo — went in 0.13.35; ``other_screen`` stays for the
대기실 화면.)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QHBoxLayout, QLabel, QListWidget, QPushButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import theme
from .field_overlay import FieldOverlay
from .image_view import ImageView

NUMS = "①②③④⑤⑥⑦⑧⑨⑩"
BIG = 22                     # the letters of the explanations (px)


@dataclass
class Scene:
    key: str
    title: str
    widget: QWidget
    enter: Callable[[], None] | None = None     # when it comes on screen (초광각 vs 일반 plays then)
    leave: Callable[[], None] | None = None     # … and goes


def _big(text: str = "", size: int = BIG, color: str = theme.TEXT, bold: bool = False) -> QLabel:
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setStyleSheet(f"color:{color}; font-size:{size}px; font-weight:{700 if bold else 400}; background:transparent")
    return lb


class PhotoScene(QWidget):
    """① the photo with its pins by number, and beside it what each pin is, in large letters."""

    def __init__(self, rgb: np.ndarray, marks: list[tuple[float, float, str]], caption: str, parent=None):
        super().__init__(parent)
        self.view = ImageView()
        self.view.set_navigator(False)
        self.view.set_rgb(rgb)
        self.view.set_pins([(x, y, "") for x, y, _t in marks])      # (on the photo: the numbers only)
        self.marks = list(marks)
        side = QWidget()
        side.setObjectName("explainSide")
        side.setStyleSheet(f"QWidget#explainSide {{ background:{theme.BG}; }}")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(24, 24, 24, 24)
        sl.setSpacing(14)
        self.lbl_caption = _big(caption, 26, theme.TEXT, True)
        sl.addWidget(self.lbl_caption)
        if marks:
            sl.addWidget(_big("표시한 곳", 18, theme.TEXT3))
            self.lines = []
            for n, (_x, _y, text) in enumerate(marks, 1):
                lb = _big(f"<span style='color:{theme.YELLOW}'>{NUMS[n - 1] if n <= len(NUMS) else n}</span>  {text}")
                lb.setTextFormat(Qt.TextFormat.RichText)
                self.lines.append(lb)
                sl.addWidget(lb)
        else:
            self.lines = []
            sl.addWidget(_big("이 사진에는 표시한 곳(병변 핀)이 없습니다 — 사진의 한 곳을 가리키려면 "
                              "영상 처리 툴바의 [병변 핀]으로 꽂아 두세요.", 17, theme.TEXT3))
        sl.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(side)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(460)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view, 1)
        lay.addWidget(scroll)


class WideScene(QWidget):
    """② 초광각 vs 일반 카메라: the photo as this camera took it, and as an ordinary 45° camera would — only
    the yellow outline's part lit (fieldcompare.py). Two large buttons switch between them.

    With the outline ``pts`` (n×2, photo pixels) the change is drawn, not swapped (0.13.42): a shade lies on
    the photo with a hole of the outline's shape, and the hole grows from the 45° field out to the whole
    photo (and back); the yellow line of the 45° field stays. ``play()`` — when the scene comes on screen —
    starts at the 45° field and widens. ``circle`` — ``(cx, cy, r)``, the photo's round field, when it is
    known — is how far the hole has to open (else: to the photo's corners). Without ``pts`` the two pictures
    are swapped as before."""

    def __init__(self, rgb: np.ndarray, narrow: np.ndarray, words: str, wide_label: str, parent=None,
                 pts: np.ndarray | None = None, circle=None):
        super().__init__(parent)
        self.rgb, self.narrow = rgb, narrow
        self.view = ImageView()
        self.view.set_navigator(False)
        self.view.set_rgb(rgb)
        row = QHBoxLayout()
        row.setContentsMargins(16, 10, 16, 6)
        self.group = QButtonGroup(self)
        self.b_wide = QPushButton(wide_label)
        self.b_narrow = QPushButton("일반 안저카메라로 찍으면 (45°)")
        for b in (self.b_wide, self.b_narrow):
            b.setCheckable(True)
            f = b.font()
            f.setPixelSize(18)
            b.setFont(f)
            b.setMinimumHeight(42)
            self.group.addButton(b)
            row.addWidget(b)
        row.addStretch(1)
        self.b_wide.clicked.connect(lambda: self.show_narrow(False))
        self.b_narrow.clicked.connect(lambda: self.show_narrow(True))
        self.lbl = _big(words, 22)
        self.lbl.setContentsMargins(18, 8, 18, 14)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.lbl)
        self.narrow_on = None
        self.fx = None                          # the shade and the 45° line on the photo (field_overlay.py)
        if pts is not None and len(pts) >= 3:
            self.fx = FieldOverlay(self.view, pts, circle)
        self.show_narrow(False, animate=False)

    @property
    def animated(self) -> bool:
        return self.fx is not None

    @property
    def open(self) -> float:
        """How far the field is open: 0 = the 45° field … 1 = all of it."""
        return self.fx.open if self.fx is not None else (0.0 if self.narrow_on else 1.0)

    def show_narrow(self, on: bool, animate: bool = True) -> None:
        on = bool(on)
        (self.b_narrow if on else self.b_wide).setChecked(True)
        if self.fx is None:
            if on != self.narrow_on:
                self.narrow_on = on
                self.view.set_rgb(self.narrow if on else self.rgb, keep_view=True)
            return
        self.narrow_on = on
        self.fx.go(0.0 if on else 1.0, animate)

    def play(self) -> None:
        """The scene comes on screen: the 45° field alone for a moment, then it opens out to the whole photo."""
        if self.fx is None:
            return
        self.narrow_on = False
        self.b_wide.setChecked(True)
        self.fx.play()

    def stop(self) -> None:
        """The scene goes: whatever was moving is at its end."""
        if self.fx is not None:
            self.fx.finish()


class MaculaScene(QWidget):
    """빛이 모이는 곳 · 황반 (macula_show.py): the 3D page's eye and photo, borrowed while the scene is on
    screen (``holder``) — the light gathers at the macula on the patient's photo, then meets at the fovea
    in the eye cut in half, then the eye turns with the macula and the disc marked on the retina while the
    photo zooms in on the macula. ``b_again`` plays it from the start; a drag on the eye stops it there."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.holder = QWidget()
        self.holder.setObjectName("explainMacula")
        self.holder.setStyleSheet(f"QWidget#explainMacula {{ background:{theme.BLACK}; }}")
        self.hold = QVBoxLayout(self.holder)
        self.hold.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.setContentsMargins(16, 8, 16, 10)
        self.b_again = QPushButton("▶ 처음부터 다시")
        f = self.b_again.font()
        f.setPixelSize(18)
        self.b_again.setFont(f)
        self.b_again.setMinimumHeight(42)
        row.addWidget(self.b_again)
        row.addSpacing(14)
        self.lbl = _big("안구를 끌면 멈추고, 직접 돌려 볼 수 있습니다", 16, theme.TEXT3)
        row.addWidget(self.lbl, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.holder, 1)
        lay.addLayout(row)

    def borrow(self, widget: QWidget) -> None:
        self.hold.addWidget(widget, 1)
        widget.show()

    def has(self, widget: QWidget) -> bool:
        return widget.parent() is self.holder


class CompareScene(QWidget):
    """③ 예전 사진과 비교: the same eye's last earlier photo laid onto today's (changemap.py) — a large slider
    moves the line between 예전 | 지금, and 달라진 곳 colours what is darker (magenta) or brighter (cyan) now.
    The photos are matched the first time the scene is shown (``prepare``: ``(old_warped, new, darker,
    brighter, fit_kind)``), not before."""

    def __init__(self, prepare: Callable[[], tuple], old_label: str, new_label: str, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QCheckBox, QSlider
        self._prepare = prepare
        self.data = None
        self.view = ImageView()
        self.view.set_navigator(False)
        top = QHBoxLayout()
        top.setContentsMargins(16, 10, 16, 6)
        self.lbl_old = _big(old_label, 19, theme.TEXT2, True)
        self.lbl_new = _big(new_label, 19, theme.GREEN, True)
        self.lbl_new.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setValue(500)
        self.slider.setMinimumHeight(36)
        self.slider.valueChanged.connect(lambda _v: self._draw())
        self.c_marks = QCheckBox("달라진 곳 표시")
        f = self.c_marks.font()
        f.setPixelSize(17)
        self.c_marks.setFont(f)
        self.c_marks.toggled.connect(lambda _on: self._draw())
        top.addWidget(self.lbl_old)
        top.addWidget(self.slider, 1)
        top.addWidget(self.lbl_new)
        top.addSpacing(18)
        top.addWidget(self.c_marks)
        self.lbl_note = _big("", 15, theme.TEXT3)
        self.lbl_note.setContentsMargins(18, 4, 18, 10)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.lbl_note)

    def ready(self) -> None:
        """Match the photos (once)."""
        if self.data is not None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.data = self._prepare()
        except Exception as exc:                      # (the earlier photo gone or unreadable: say so, go on)
            self.lbl_note.setText(f"예전 사진과 맞추지 못했습니다 — {exc}")
            self.slider.setEnabled(False)
            self.c_marks.setEnabled(False)
            return
        finally:
            QApplication.restoreOverrideCursor()
        from .. import changemap as CM
        kind = self.data[4]
        self.lbl_note.setText(("두 사진의 혈관을 맞춰 겹쳤습니다. " if kind == "vessels" else
                               "혈관으로 맞추지 못해 유두 · 황반 위치로 겹쳤습니다 — 조금 어긋날 수 있습니다. " if kind == "landmarks" else
                               "두 사진을 맞추지 못했습니다 — 겹친 위치가 다를 수 있습니다. ") + CM.NOTE)
        self._draw(fit=True)

    def _draw(self, fit: bool = False) -> None:
        if self.data is None:
            return
        from .. import changemap as CM
        old, new, darker, brighter, _kind = self.data
        img = CM.swipe(old, new, self.slider.value() / 1000.0)
        if self.c_marks.isChecked():
            img = CM.marked(img, darker, brighter)
        self.view.set_rgb(img, keep_view=not fit)


class DiseaseScene(QWidget):
    """③ the disease pictures (diseases.py): the diseases in a list in large letters on the left, the picture
    with the stage's words beside it."""

    def __init__(self, start: str | None = None, parent=None):
        super().__init__(parent)
        from .. import diseases as D
        from .disease_view import DiseaseExplainPanel

        self.panel = DiseaseExplainPanel()
        for b in (self.panel.b_save, self.panel.b_copy):            # (a screen to look at, not to file)
            b.hide()
        self.list = QListWidget()
        self.list.setObjectName("explainDiseases")
        self.list.setStyleSheet("QListWidget#explainDiseases { font-size:18px; }"
                                "QListWidget#explainDiseases::item { padding:9px 12px; }")
        self.list.setFixedWidth(230)
        self.names = [d.name for d in D.DISEASES]
        self.list.addItems(self.names)
        self.list.currentRowChanged.connect(lambda r: self.panel.set_disease(self.names[r]) if r >= 0 else None)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.list)
        lay.addWidget(self.panel, 1)
        first = start if start in self.names else (self.names[0] if self.names else None)
        if first:
            self.set_disease(first)

    def set_disease(self, name: str) -> None:
        if name in self.names:
            self.list.setCurrentRow(self.names.index(name))
        self.panel.set_disease(name)


class ExplainWindow(QWidget):
    """The 설명 모드 window: the scenes one after another on the whole screen."""
    closed = Signal()
    sceneChanged = Signal(str)

    def __init__(self, scenes: list[Scene], parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("explainMode")
        self.setWindowTitle("진료실 설명 모드")
        self.setStyleSheet(f"QWidget#explainMode {{ background:{theme.BLACK}; }}")
        self.scenes = list(scenes)
        self.index = -1
        self._closing = False
        head = QWidget()
        head.setObjectName("explainHead")
        head.setStyleSheet(f"QWidget#explainHead {{ background:{theme.BG}; }}")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 8, 16, 8)
        hl.setSpacing(8)
        self.group = QButtonGroup(self)
        self.buttons: list[QPushButton] = []
        for i, sc in enumerate(self.scenes):
            b = QPushButton(f"{NUMS[i]}  {sc.title}")
            b.setCheckable(True)
            b.setObjectName("explainScene")
            f = b.font()
            f.setPixelSize(17)
            b.setFont(f)
            b.setMinimumHeight(38)
            b.setMinimumWidth(b.sizeHint().width())          # (six scenes: never cut, the hint gives way)
            b.clicked.connect(lambda _c=False, k=i: self.go(k))
            self.group.addButton(b)
            self.buttons.append(b)
            hl.addWidget(b)
        hl.addStretch(1)
        self.lbl_hint = QLabel("← → 넘기기 · Esc 끝내기")
        self.lbl_hint.setMinimumWidth(0)
        self.lbl_hint.setStyleSheet(f"color:{theme.TEXT3}; font-size:15px")
        hl.addWidget(self.lbl_hint)
        self.b_end = QPushButton("끝내기")
        self.b_end.setMinimumHeight(38)
        self.b_end.clicked.connect(self.close)
        hl.addWidget(self.b_end)
        self.stack = QStackedWidget()
        for sc in self.scenes:
            self.stack.addWidget(sc.widget)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        lay.addWidget(self.stack, 1)
        for keys, fn in ((("Right", "PgDown"), lambda: self.step(1)), (("Left", "PgUp"), lambda: self.step(-1)),
                         (("Esc",), self.close)):
            for k in keys:
                sc = QShortcut(QKeySequence(k), self, activated=fn)
                sc.setContext(Qt.ShortcutContext.WindowShortcut)
        if self.scenes:
            self.go(0)

    @property
    def scene(self) -> Scene | None:
        return self.scenes[self.index] if 0 <= self.index < len(self.scenes) else None

    def keys(self) -> list[str]:
        return [s.key for s in self.scenes]

    def go(self, i: int) -> None:
        i = max(0, min(len(self.scenes) - 1, int(i)))
        if i == self.index:
            self.buttons[i].setChecked(True)
            return
        old = self.scene
        if old is not None and old.leave is not None:
            old.leave()
        self.index = i
        sc = self.scenes[i]
        if sc.enter is not None:
            sc.enter()
        self.stack.setCurrentWidget(sc.widget)
        self.buttons[i].setChecked(True)
        self.sceneChanged.emit(sc.key)

    def step(self, d: int) -> None:
        if self.scenes:
            self.go(self.index + d)

    def show_on(self, screen) -> None:
        if screen is not None:
            self.setGeometry(screen.geometry())
        self.showFullScreen()

    def closeEvent(self, e) -> None:
        if not self._closing:
            self._closing = True
            sc = self.scene
            if sc is not None and sc.leave is not None:
                sc.leave()                   # (the borrowed 3D eye goes back first)
            self.closed.emit()
        super().closeEvent(e)


# -- the second monitor (대기실 화면) -----------------------------------------------------------------------
def other_screen(window: QWidget | None):
    """A monitor that is not the one ``window`` is on (the patient's), or None with one monitor."""
    screens = QApplication.screens()
    if len(screens) < 2:
        return None
    mine = window.screen() if window is not None else QApplication.primaryScreen()
    return next((s for s in screens if s is not mine), None)
