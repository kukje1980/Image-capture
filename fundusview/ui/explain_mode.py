"""진료실 설명 모드 (환자 설명 → 진료실 설명 모드 · F5 · 명령 툴바의 [설명]) and the 환자 모니터 (설정 → 화면 · 툴바).

**설명 모드**: one window on the whole screen that takes the patient through the photo scene by scene —
① 사진 · 표시한 곳 (the photo, its 병변 핀 by number, and what each is in large letters), ② 3D 안구 (the
program's own 3D eye, turned by hand), ③ 질환 설명 (the disease pictures of the 질환 샘플 window, the stages
in large buttons), ④ 환자가 보는 모습 (where the pins lie in what the patient sees; only with pins). ← → or
PageUp · PageDown go from one to the next, a scene's button goes straight to it, Esc ends. Nothing of the
program's window is seen: no menus, no patient list — and no name: the line over the photo says which eye,
the day and the kind of photo only.

**환자 모니터**: where a second monitor faces the patient, a window on the whole of it that shows only the photo
the doctor looks at (with the pins, numbers only), zoomed and moved as on the doctor's screen; the 3D eye
while the doctor's screen shows it, the 설명 모드 while it is on. With nothing to show it is black. It is an
option (most exam rooms have one monitor): off at first.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QHBoxLayout, QLabel, QListWidget, QPushButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import theme
from .image_view import ImageView

NUMS = "①②③④⑤⑥⑦⑧⑨⑩"
BIG = 22                     # the letters of the explanations (px)


@dataclass
class Scene:
    key: str
    title: str
    widget: QWidget
    enter: Callable[[], None] | None = None     # when it comes on screen (the 3D eye is borrowed then)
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
    the yellow outline's part lit (fieldcompare.py). Two large buttons switch between them."""

    def __init__(self, rgb: np.ndarray, narrow: np.ndarray, words: str, wide_label: str, parent=None):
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
        self.show_narrow(False)

    def show_narrow(self, on: bool) -> None:
        on = bool(on)
        (self.b_narrow if on else self.b_wide).setChecked(True)
        if on == self.narrow_on:
            return
        self.narrow_on = on
        self.view.set_rgb(self.narrow if on else self.rgb, keep_view=True)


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


# -- 환자 모니터 ------------------------------------------------------------------------------------------
def other_screen(window: QWidget | None):
    """A monitor that is not the one ``window`` is on (the patient's), or None with one monitor."""
    screens = QApplication.screens()
    if len(screens) < 2:
        return None
    mine = window.screen() if window is not None else QApplication.primaryScreen()
    return next((s for s in screens if s is not mine), None)


class PatientScreen(QWidget):
    """The window on the patient's monitor. ``follow`` says each tick what to show:
    ``("photo", key, rgb_or_loader, pins, view_state)`` · ``("mirror", widget)`` · ``("none",)``."""

    TICK_MS = 120

    def __init__(self, follow: Callable[[], tuple], parent=None):
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("patientScreen")
        self.setWindowTitle("환자 모니터")
        self.setStyleSheet(f"QWidget#patientScreen {{ background:{theme.BLACK}; }}")
        self.follow = follow
        self.view = ImageView()
        self.view.set_navigator(False)
        self.view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mirror = QLabel()
        self.mirror.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mirror.setStyleSheet(f"background:{theme.BLACK}")
        self.blank = QLabel()
        self.blank.setStyleSheet(f"background:{theme.BLACK}")
        self.stack = QStackedWidget()
        for w in (self.blank, self.view, self.mirror):
            self.stack.addWidget(w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)
        self.mode = "none"
        self._key = None
        self._pins = None
        self._state = None
        self.timer = QTimer(self)
        self.timer.setInterval(self.TICK_MS)
        self.timer.timeout.connect(self.tick)

    def start(self, screen) -> None:
        if screen is not None:
            self.setGeometry(screen.geometry())
        self.showFullScreen()
        self.tick()
        self.timer.start()

    def stop(self) -> None:
        self.timer.stop()
        self.hide()

    def tick(self) -> None:
        try:
            what = self.follow()
        except Exception:                    # (the window is closing, a photo is gone: black, try again)
            what = ("none",)
        kind = what[0] if what else "none"
        if kind == "photo":
            _k, key, rgb, pins, state = what
            if key != self._key:
                rgb = rgb() if callable(rgb) else rgb
                self.view.set_rgb(rgb)
                self._key, self._pins, self._state = key, None, None
            if pins != self._pins:
                self.view.set_pins([(x, y, "") for x, y, *_ in pins])
                self._pins = pins
            if state is not None and state != self._state:
                self.view.set_view_state(state)
                self._state = state
            self.stack.setCurrentWidget(self.view if self.view.has_image() else self.blank)
        elif kind == "mirror":
            widget = what[1]
            pm = widget.grab() if widget is not None and widget.isVisible() else QPixmap()
            if pm.isNull():
                self.stack.setCurrentWidget(self.blank)
            else:
                self.mirror.setPixmap(pm.scaled(self.mirror.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation))
                self.stack.setCurrentWidget(self.mirror)
            self._key = None
        else:
            self.stack.setCurrentWidget(self.blank)
            self._key = None
        self.mode = kind
