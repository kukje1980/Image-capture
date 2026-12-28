"""안저 입체, 보고 있는 화면에서 (0.13.72): the photo looked at turned as the inside of the eye — in its own
place on the screen (``main_window.toggle_field3d``; the bottom bar's 박리 3D → 안저 입체).

Before, that way of 박리 3D opened the 녹내장 분석 window at its 전체 안저 3D. Now the same picture is drawn
where the photo is: a :class:`Field3DView` lies over the photo's own view — Detail's big photo, or the photo's
cell in Simple · Multi (a child of that ``ImageView``, as large as it). The photo list, the toolbars and ◀ ▶
stay as they are; another photo chosen is turned in its turn, and the button again (the ✕ here, a double
click, Esc) shows the flat photo.

The picture is 녹내장 분석's own, so the two never differ: a ``DiscTab`` that is never shown
(:class:`_Engine`) works it out — the whole photographed field on the eye's bowl, the disc's hollow, the
vessels as low ridges, the retina lifted where the photo looks detached (``detach.py`` · ``rdnet.py``: an
estimate) — and hands each picture over instead of showing it. What the
screen shows of the photo (its processing, a filter) is what is laid on the surface; the shape and the
detachment are read from the photo as taken.

The work is done once the photos have stopped changing (``DELAY_MS``): the turned field first, then the
detachment (the finder: about a second, once a photo). The photos before are kept (``ENGINES_KEPT``), so going
back to one costs nothing; its processing changed, only the picture laid on the surface is cut again.

(0.13.81) The pictures are drawn in a thread of their own (``_frames``) and the finder looks in another
(``_finder``): the screen never waits for them — 흔들기 and a drag go on, the photo list and ◀ ▶ answer at once,
and a picture asked for while one is being drawn replaces any that waited (the last one counts). While the
field is dragged it is drawn a little smaller (``DRAG_PX``), and never larger than the pane shows it; 복사 ·
저장 · 인쇄 (:meth:`Field3DView.picture`) get the engine's own full picture.

Drag: turn · wheel: nearer / farther · right click: the first view again · double click · Esc: flat again.
(0.13.78) The pane's own buttons are 흔들기 · 박리 높이 · ✕ alone: 단면 and 적청 안경 are 녹내장 분석's (its 전체
안저 3D), not the screen's — and turned, the back of the retina is seen beyond the bowl's near rim
(``disc3d.whole_render``).
"""
from __future__ import annotations

import math
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QSlider, QToolButton, QWidget

from .. import disc3d
from .glaucoma_dialog import DiscTab
from .icons import icon
from .image_view import to_qimage

DELAY_MS = 150           # a new photo: worked out once the photos stop changing this long
LIFT_MS = 30             # … and its detachment looked at this often until the finder (a thread) has answered
ROCK_MS = 60             # 흔들기: a picture asked for this often (drawn in a thread, the last one asked counts)
ENGINES_KEPT = 4         # the photos worked out last, kept (there and back costs nothing)
DRAG_PX = 576            # a picture while the field is dragged: at most this wide (then the full one again)
MIN_PX = 256             # … and never smaller than this, however small the pane
ZOOM_RANGE = (1.0, 6.0)  # the wheel: from the whole picture to this many times nearer
ZOOM_STEP = 1.15
BG = (0, 0, 0)           # the black round the turned field (the picture's own: no seam at its sides)
BADGE = "안저 입체 · 추정"
MAKING = "입체로 만드는 중…"
FINDING = "망막박리로 보이는 곳을 찾는 중…"
FAILED = "이 사진은 입체로 만들 수 없습니다"
KEYS = "끌기: 돌리기 · 휠: 확대 · 오른쪽 클릭: 처음 모습 · 더블클릭: 평면으로"
SMALL = 520              # a pane narrower than this (a cell of many): the buttons alone, no sliders
TIPS = {
    "rock": "흔들기 — 저절로 좌우로 조금씩 돌립니다 (끌면 멈춥니다)",
    "height": "박리 높이 (추정) — 들뜬 망막을 얼마나 높게 보일지",
    "close": "평면 사진으로 (Esc · 더블클릭 · Detach 3D 단추를 다시)",
}


_POOLS: dict = {}


def _pool(name: str) -> ThreadPoolExecutor:
    """One thread each for the pictures and for the finder (made when first needed)."""
    if name not in _POOLS:
        _POOLS[name] = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"field3d-{name}")
    return _POOLS[name]


class _Relay(QObject):
    """A thread's answer brought to the screen's thread (a queued signal)."""
    framed = Signal(int, object, object)     # ticket, the size drawn (None: full), the future


class _Engine(DiscTab):
    """녹내장 분석's 디스크 탭, never shown: its 전체 안저 3D is drawn for the pane — every picture it would
    show is handed to ``out`` instead, as a job (:meth:`frame`) the pane draws in a thread."""

    _out = None
    _own = True                  # the picture on the surface is the photo as taken (``lay``)

    def __init__(self, photo, method: str = "hybrid"):
        super().__init__(photo, method=method, view="2d")        # (2D: nothing turned until the pane asks)

    # (never shown: the C/D numbers and the words on the shape — its side panel — are not worked out)
    def _report(self) -> None:
        pass

    def _shape_text(self) -> tuple[str, bool]:
        return "", False

    def _draw(self) -> None:
        if self._out is not None and self._turning():
            self._out(self.frame())

    def frame(self):
        """:meth:`compose` as a job: what it reads of the tab (the surface, the photo laid on it, the angles) is
        read now, on the screen's thread; ``job(px)`` draws the picture ``px`` wide (None: the engine's own size)
        from those alone — in a thread. None: nothing to draw."""
        if self.mode != "whole" or self.sw_ana.isChecked() or self.sw_section.isChecked():
            img = self.compose()                                 # (not the pane's: drawn here, as the tab does)
            return None if img is None else (lambda px=None: img)
        found = self.whole_heights()
        if found is None:
            return None
        yaw, pitch = self._angles()
        self._shown, self._whole_shown = (yaw, pitch), found
        tex, (H, depth) = self._texture_whole(), found
        light = 1.0 if self.sw_light.isChecked() else 0.0

        def job(px=None):
            return disc3d.whole_render(tex, H, depth, yaw, pitch, out_px=px, light=light,
                                       perspective=disc3d.VIEW_DIST)
        return job

    def lay(self, shown: np.ndarray | None) -> None:
        """``shown``: the photo as the screen shows it (processed, perhaps a smaller copy) — laid on the field
        instead of the photo as taken (None: the photo as taken). The same frame is cut from it, so the surface
        under it fits."""
        taken = self.photo.rgb
        k = 1.0
        if shown is None or shown is taken:
            if self._own:
                return                                           # (as it is)
            shown = taken
        else:
            th, tw = taken.shape[:2]
            h, w = shown.shape[:2]
            k = w / float(tw)
            if abs(h / float(th) - k) > 0.02 * k:                # (another shape: not this photo's frame)
                shown, k = taken, 1.0
        if shown.ndim == 2:
            shown = cv2.cvtColor(shown, cv2.COLOR_GRAY2RGB)
        base = self._whole_base()
        (cx, cy, r), _geo = self._whole_circle()
        base["tex"] = disc3d.whole_square(np.ascontiguousarray(shown[..., :3]), (cx * k, cy * k, r * k),
                                          base["tex"].shape[0], wall=self._whole_flat() is None)[0]
        self._own = shown is taken
        self._rd_tex = None                                       # (the lit copy was of the texture before)


class Field3DView(QWidget):
    """The whole field of one photo turned, laid over the photo's own view (:meth:`attach`). :meth:`set_photo`
    hands it what to show; the work is done when it is on screen and the photos have stopped changing."""

    closed = Signal()            # ✕ · a double click · Esc: the flat photo again

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("field3d")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)              # ← → stay the photo's (the one before / after)
        self.setMouseTracking(True)                              # (◀ ▶ come up at the sides as on the photo)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._host: QWidget | None = None
        self._nav = None                     # the host's ◀ ▶ (EdgeNav)
        self._above: tuple = ()              # the host's own children that stay over this (a cell's title)
        self._job: dict | None = None        # what to show, not worked out yet
        self._key = None                     # … and what is shown
        self._engine: _Engine | None = None
        self._engines: OrderedDict = OrderedDict()               # key → _Engine (the last few photos)
        self._laid = None                    # the picture laid on the engine shown (the photo as on screen)
        self._pic: np.ndarray | None = None  # the picture drawn last
        self._image = None                   # … as a QImage
        self._n = disc3d.WHOLE_PX            # … the engine's own size of it (what the pane lays out)
        self._relay = _Relay(self)
        self._relay.framed.connect(self._framed)
        self._ticket = 0                     # pictures asked for (each its number) …
        self._have = 0                       # … the number of the one shown, and its size (None: full)
        self._have_px: int | None = None
        self._last = None                    # (number, job) asked for last
        self._drawing = False                # a picture being drawn in the thread
        self._next = None                    # (number, job, size) to draw after it — the last one asked
        self._finding = None                 # (engine, future): the finder looking in its thread
        self._note = ""                      # said while there is no picture (being made)
        self._busy = ""                      # said under the picture (the detachment being looked for)
        self._first: tuple[float, float] = (-22.0, 14.0)
        # what stays as it is from one photo to the next
        self.rock, self.lift_h = True, 55.0
        self.view: tuple[float, float] | None = None             # (yaw, pitch) once turned by hand
        self.zoom = 1.0
        self._pan = QPointF(0.0, 0.0)        # the picture's middle off the pane's (pixels)
        self._held = False                   # the left button down on the picture
        self._work = QTimer(self)
        self._work.setSingleShot(True)
        self._work.timeout.connect(self._prepare)
        self._lift = QTimer(self)
        self._lift.setSingleShot(True)
        self._lift.setInterval(LIFT_MS)
        self._lift.timeout.connect(self._find)
        self._rock = QTimer(self)
        self._rock.setInterval(ROCK_MS)
        self._rock.timeout.connect(self._swing)
        # the pane's own buttons, in its top right corner
        self.bar = QWidget(self)
        self.bar.setObjectName("field3dBar")
        self.bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.bar.setCursor(Qt.CursorShape.ArrowCursor)
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(4, 4, 4, 4)
        row.setSpacing(4)
        self.b_rock = self._button("rock", "흔들기", TIPS["rock"], True)
        self.s_height = self._slider(1, 20, round(self.lift_h / 5.0), "박리 높이 (추정)", TIPS["height"])
        self.l_height = self._label("높이", self.s_height)
        self.b_close = self._button("close", "평면으로", TIPS["close"], False)
        for w in (self.b_rock, self.l_height, self.s_height, self.b_close):      # (0.13.78: no 단면 · 적청 안경 here)
            row.addWidget(w)
        self.b_rock.setChecked(True)
        self.b_rock.toggled.connect(self.set_rock)
        self.s_height.valueChanged.connect(lambda v: self.set_height(v * 5.0))
        self.b_close.clicked.connect(self.closed)
        self.hide()

    def _label(self, text: str, of: QSlider) -> QLabel:
        """A slider's name before it (shown with it)."""
        lab = QLabel(text, self.bar)
        lab.setObjectName("field3dLabel")
        lab.setToolTip(of.toolTip())
        lab.hide()
        return lab

    def _slider(self, lo: int, hi: int, value: int, name: str, tip: str) -> QSlider:
        sl = QSlider(Qt.Orientation.Horizontal, self.bar)
        sl.setObjectName("field3dSlider")
        sl.setRange(lo, hi)                                      # (5 … 100 by 5: 녹내장 분석's 박리 높이)
        sl.setValue(value)
        sl.setFixedWidth(88)
        sl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        sl.setCursor(Qt.CursorShape.PointingHandCursor)
        sl.setAccessibleName(name)
        sl.setToolTip(tip)
        sl.hide()
        return sl

    def _button(self, name: str, text: str, tip: str, checkable: bool) -> QToolButton:
        b = QToolButton(self.bar)
        b.setObjectName("field3dTool")
        b.setIcon(icon(name, style="accent"))
        b.setIconSize(QSize(20, 20))
        b.setFixedSize(34, 30)
        b.setCheckable(checkable)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setAccessibleName(text)
        b.setToolTip(tip)
        return b

    # -- where it lies -----------------------------------------------------------------------------------
    def attach(self, host: QWidget, nav=None, above=()) -> None:
        """Over ``host`` (an ``ImageView``), as large as it. ``nav``: its ◀ ▶ — they come up over this too.
        ``above``: children of the host that stay over this."""
        if self._host is not host:
            self.detach()
            self._host = host
            host.installEventFilter(self)
            self.setParent(host)
        self._nav, self._above = nav, tuple(above)
        self.setGeometry(host.rect())
        self.show()
        self._stack()

    def _stack(self) -> None:
        self.raise_()
        ring = getattr(self._host, "round", None)                # (the pane's round corners over it)
        for w in (ring,) + self._above:
            if w is not None and not w.isHidden():
                w.raise_()

    def detach(self) -> None:
        """Off the photo (the flat photo is seen again). What was worked out is kept for a while."""
        self._work.stop()
        self._lift.stop()
        self._rock.stop()
        self._job = None
        self._finding = None                 # (what it finds is kept by its engine all the same)
        self._busy = ""
        self._held = False
        host, self._host = self._host, None
        self._nav, self._above = None, ()
        self.hide()
        if host is not None:
            try:
                host.removeEventFilter(self)
            except RuntimeError:                                 # (the view is gone)
                pass
            self.setParent(None)

    def host(self) -> QWidget | None:
        return self._host

    def eventFilter(self, obj, e) -> bool:
        if obj is self._host:
            t = e.type()
            if t == QEvent.Type.Resize:
                self.setGeometry(obj.rect())
            elif t == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape and self.isVisible():
                self.closed.emit()
                return True
        return False

    # -- what is shown -----------------------------------------------------------------------------------
    def set_photo(self, key, make, shown: np.ndarray | None = None) -> None:
        """Photo ``key`` — ``(image id, …)``, whatever tells one state of the photo from another: ``make()``
        gives ``(glaucoma_dialog.Photo, the method of the disc's shape)`` when it is worked out. ``shown``: the
        photo as the screen shows it, laid on the surface (None: as taken). The photo already shown with other
        processing is drawn again at once; another photo once the photos have stopped changing."""
        if key == self._key and self._engine is not None:
            if shown is self._laid and self._job is None:
                self._run()                                      # (as it is)
                return
            self._job = dict(key=key, make=make, shown=shown)
            if self.isVisible():
                self._work.start(0)
            return
        same = self._key is not None and key[0] == self._key[0]
        self._job = dict(key=key, make=make, shown=shown)
        if not same:                                             # another photo: not the one before, turned
            self._lift.stop()
            self._rock.stop()
            if self._engine is not None:
                self._engine._out = None
            self._engine, self._key, self._laid = None, None, None
            self._drop()
            self._note, self._busy = MAKING, ""
            self.update()
        if self.isVisible():
            self._work.start(0 if same else DELAY_MS)

    def clear(self) -> None:
        """Nothing shown, nothing kept."""
        self._work.stop()
        self._lift.stop()
        self._rock.stop()
        self._job = None
        self._engine, self._key, self._laid = None, None, None
        for eng in self._engines.values():
            eng._out = None
            eng.deleteLater()
        self._engines.clear()
        self._drop()
        self._note = self._busy = ""
        self.update()

    def _drop(self, keep: bool = False) -> None:
        """No picture (``keep``: the one shown stays until the next is drawn) — and none of those asked for
        before comes up (another photo, nothing)."""
        self._ticket += 1
        self._have, self._have_px = self._ticket, None
        self._last = self._next = None
        self._finding = None
        if not keep:
            self._pic = self._image = None

    def pending(self) -> bool:
        """A photo handed in and not worked out yet (or its detachment not looked for yet)."""
        return self._job is not None or self._lift.isActive() or self._finding is not None

    def flush(self) -> None:
        """Work out what was handed in now (not after the delays, not in the threads): the photo, its
        detachment, and the picture as asked last — the engine's own, full size."""
        if self._job is not None:
            self._work.stop()
            self._prepare()
        if self._lift.isActive() or self._finding is not None:
            self._lift.stop()
            f, self._finding = self._finding, None
            if f is not None:
                try:
                    f[1].result()
                except Exception:                                # (looked for again here: it says why)
                    pass
            self._find()
        self._settle()

    def _settle(self) -> None:
        """The picture asked for last, drawn now (here) at the engine's own size, unless it is on the screen."""
        last = self._last
        if last is None or (self._have == last[0] and self._have_px is None):
            return
        self._next = None
        self._show(last[0], None, last[1](None))

    def has_picture(self) -> bool:
        return self._pic is not None

    def picture(self) -> np.ndarray | None:
        """The picture as turned now (the engine's own pixels: 768 wide) — or None."""
        self.flush()
        return self._pic

    def image(self):
        """… as a QImage (what 복사 · 저장 · 인쇄 give while this is shown)."""
        self.flush()
        return self._image

    def found(self) -> bool | None:
        """Was a detachment found on the photo shown? (None: not looked for yet.)"""
        eng = self._engine
        if eng is None or not eng.sw_rd.isChecked():
            return None
        return eng._rd_found()[0] is not None

    def text(self) -> str:
        """What is said under the picture (the detachment as estimated, or that none was found)."""
        if self._busy:
            return self._busy
        eng = self._engine
        return eng.hint.text() if eng is not None else self._note

    def angles(self) -> tuple[float, float]:
        eng = self._engine
        return tuple(eng._shown) if eng is not None else (self.view or self._first)

    # -- the work ----------------------------------------------------------------------------------------
    def _prepare(self) -> None:
        job, self._job = self._job, None
        if job is None:
            return
        key, shown = job["key"], job["shown"]
        eng = self._engines.get(key)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if eng is None:
                try:
                    photo, method = job["make"]()
                    eng = _Engine(photo, method)
                except Exception:                                # (the file gone, a photo that cannot be read)
                    if self._engine is not None:
                        self._engine._out = None
                    self._engine, self._key, self._laid = None, None, None
                    self._pic = self._image = None
                    self._note, self._busy = FAILED, ""
                    self._rock.stop()
                    self.update()
                    return
                self._first = (eng.yaw, eng.pitch)
                blk = eng.sw_rd.blockSignals(True)               # (the detachment: after the field is seen)
                eng.sw_rd.setChecked(False)
                eng.sw_rd.blockSignals(blk)
                self._engines[key] = eng
                while len(self._engines) > ENGINES_KEPT:
                    _k, old = self._engines.popitem(last=False)
                    old._out = None
                    old.deleteLater()
            else:
                self._engines.move_to_end(key)
            if self._engine is not None and self._engine is not eng:
                self._engine._out = None
            if eng is not self._engine or shown is not self._laid:
                eng.lay(shown)
            if eng is not self._engine:
                self._drop(keep=True)                            # (the pictures of the engine before: not now)
            self._engine, self._key, self._laid = eng, key, shown
            self._note = ""
            if not eng.sw_rd.isChecked() and eng._rd is None and (self._finding is None or self._finding[0] is not eng):
                eng._whole_base()                                # (read here: the finder only looks)
                self._finding = (eng, _pool("finder").submit(eng._rd_found))
            eng._out = self._took
            self._apply(eng)
            if eng.mode != "whole":
                eng.set_mode("whole")                            # (draws: the turned field, no detachment yet)
            else:
                eng._draw()
        finally:
            QApplication.restoreOverrideCursor()
        if eng.sw_rd.isChecked():
            self._run()
        else:
            self._busy = FINDING
            self.update()
            self._lift.start()
            self._run()                                          # (흔들기 goes on while the finder looks)

    def _apply(self, eng: _Engine) -> None:
        """The pane's state on an engine (as the photo before was left)."""
        eng._out, out = None, eng._out                           # (one picture at the end, not one a switch)
        try:
            eng.sw_auto.setChecked(self.rock)
            if self.view is not None:
                eng.yaw, eng.pitch = self.view
            eng.s_rd.set(self.lift_h)
        finally:
            eng._out = out

    def _find(self) -> None:
        """The detachment of the photo shown: looked for (the finder, in its thread — until it has answered this
        looks again in a moment), the retina lifted there."""
        eng = self._engine
        f = self._finding
        if eng is not None and f is not None and f[0] is eng and not f[1].done():
            self._lift.start()                                   # (still looking)
            return
        self._finding = None
        self._busy = ""
        if eng is None:
            return
        eng._out = None                                          # (one picture at the end, not one a switch)
        try:
            eng.sw_rd.setChecked(True)                           # (what the finder found: kept by the engine)
        finally:
            eng._out = self._took
        eng._sync_hint()
        eng._draw()
        self._run()

    def _run(self) -> None:
        """흔들기 goes while the pane is seen and has a field to swing."""
        eng = self._engine
        if eng is not None and eng.sw_auto.isChecked() and self.isVisible() and self._job is None:
            self._rock.start()
        else:
            self._rock.stop()
        self._sync()

    def _swing(self) -> None:
        eng = self._engine
        if eng is None or not eng.sw_auto.isChecked() or not self.isVisible():
            self._rock.stop()
            return
        if QApplication.applicationState() != Qt.ApplicationState.ApplicationActive:
            return                                               # (another window in front: it rests)
        eng._draw()                          # (asked: cheap — drawn in the thread, the last one asked counts)

    # -- the pictures, drawn in a thread ---------------------------------------------------------------
    def _px(self) -> int | None:
        """How wide to draw the next picture: as wide as the pane shows the field (its own screen pixels), at
        most the engine's own size (None) — a little smaller while it is dragged."""
        side = min(self.width(), self.height()) * self.zoom * max(1.0, float(self.devicePixelRatioF()))
        px = int(math.ceil(side))
        if self._held:
            px = min(px, DRAG_PX)
        return None if px >= disc3d.WHOLE_PX else max(MIN_PX, px)

    def _took(self, job) -> None:
        """A picture asked for (``job``: :meth:`_Engine.frame`'s) — drawn in the thread; while one is being drawn
        it waits, and a later one asked for takes its place."""
        self._ticket += 1
        if job is None:
            self._last = self._next = None
            self._show(self._ticket, None, None)
            return
        self._last = (self._ticket, job)
        ask = (self._ticket, job, self._px())
        if self._drawing:
            self._next = ask
        else:
            self._draw_in_thread(*ask)

    def _draw_in_thread(self, ticket: int, job, px) -> None:
        self._drawing = True
        relay = self._relay

        def done(f, ticket=ticket, px=px):
            try:
                relay.framed.emit(ticket, px, f)
            except RuntimeError:                                 # (the pane is gone)
                pass
        _pool("frames").submit(job, px).add_done_callback(done)

    def _framed(self, ticket: int, px, f) -> None:
        self._drawing = False
        try:
            img = f.result()
        except Exception:                                        # (a picture that could not be drawn: the next)
            img = None
        if ticket > self._have and img is not None:
            self._show(ticket, px, img)
        ask, self._next = self._next, None
        if ask is not None:
            self._draw_in_thread(*ask)
        elif (self._last is not None and self._have == self._last[0] and self._have_px is not None
              and not self._held and px != self._px()):
            self._draw_in_thread(self._last[0], self._last[1], self._px())    # (held still: as wide as it is shown)

    def _show(self, ticket: int, px, img: np.ndarray | None) -> None:
        self._have, self._have_px = ticket, px
        self._pic = img
        self._image = to_qimage(img) if img is not None else None
        self.update()

    def _sync(self) -> None:
        """The buttons as the engine is."""
        eng = self._engine
        if self.b_rock.isChecked() != self.rock:
            blk = self.b_rock.blockSignals(True)
            self.b_rock.setChecked(self.rock)
            self.b_rock.blockSignals(blk)
        lifted = eng is not None and eng.sw_rd.isChecked() and eng._rd_found()[0] is not None
        wide = self.width() >= SMALL
        for w in (self.s_height, self.l_height):
            w.setVisible(lifted and wide)
        self._place_bar()

    # -- what the buttons do ---------------------------------------------------------------------------------
    def set_rock(self, on: bool) -> None:
        self.rock = bool(on)
        eng = self._engine
        if eng is not None:
            if not on:
                self.view = tuple(eng._shown)                    # (held as it is on the screen)
                eng.yaw, eng.pitch = self.view
            eng.sw_auto.setChecked(self.rock)
        self._run()

    def set_height(self, value: float) -> None:
        self.lift_h = float(min(100.0, max(5.0, round(value / 5.0) * 5.0)))
        if self.s_height.value() != round(self.lift_h / 5.0):
            blk = self.s_height.blockSignals(True)
            self.s_height.setValue(round(self.lift_h / 5.0))
            self.s_height.blockSignals(blk)
        eng = self._engine
        if eng is not None and eng.s_rd.value() != self.lift_h:
            eng.s_rd.set(self.lift_h)
            eng._sync_hint()
            eng._draw()

    def set_view(self, yaw: float, pitch: float) -> None:
        """Turned to these angles (흔들기 stops)."""
        self.rock = False
        self.view = (float(yaw), float(pitch))
        eng = self._engine
        if eng is not None:
            eng.set_view(yaw, pitch)
            self.view = (eng.yaw, eng.pitch)
        self._run()

    def reset_view(self) -> None:
        """The first view (a right click): the whole picture, the first slant."""
        self.zoom, self._pan = 1.0, QPointF(0.0, 0.0)
        self.set_view(*self._first)

    # -- drawing -----------------------------------------------------------------------------------------
    def _frame(self) -> tuple[float, float, float] | None:
        """``(x, y, scale)``: where the turned field's corner lies on the pane and a pixel of it in pane pixels
        (the field is the engine's square)."""
        if self._image is None:
            return None
        n = float(self._n)                   # (drawn smaller or not: laid out as the engine's own picture)
        room = self.height()
        s = min(self.width() / n, max(room, 1) / n) * self.zoom
        return (self.width() - n * s) / 2.0 + self._pan.x(), (room - n * s) / 2.0 + self._pan.y(), s

    def to_picture(self, x: float, y: float) -> tuple[float, float] | None:
        f = self._frame()
        return None if f is None else ((x - f[0]) / f[2], (y - f[1]) / f[2])

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(*BG))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = self._frame()
        font = QFont(self.font())
        font.setPixelSize(12)
        p.setFont(font)
        if f is not None:
            x, y, s = f
            n, w, h = self._n, self._image.width(), self._image.height()
            p.drawImage(QRectF(x, y, n * s, n * s * h / max(w, 1)), self._image, QRectF(0, 0, w, h))
            said = self.text()
            line = BADGE + (f"  —  {said}" if said else "")
            fm = p.fontMetrics()
            line = fm.elidedText(line, Qt.TextElideMode.ElideRight, max(self.width() - 40, 40))
            box = QRectF(8, self.height() - 28, min(fm.horizontalAdvance(line) + 16, self.width() - 16), 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 165))                     # (on the photo too: on a dark backing)
            p.drawRoundedRect(box, 7, 7)
            p.setPen(QColor(214, 219, 226))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, line)
        elif self._note:
            p.setPen(QColor(170, 176, 186))
            p.drawText(QRectF(10, 10, self.width() - 20, self.height() - 20),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._note)
        p.end()

    def _place_bar(self) -> None:
        self.bar.adjustSize()
        self.bar.move(max(4, self.width() - self.bar.width() - 10), 8)
        self.bar.raise_()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._sync()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._place_bar()
        if self._job is not None:
            self._work.start(0)
        else:
            self._run()

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self._work.stop()                    # (worked out when it is shown again)
        self._rock.stop()

    # -- the mouse ---------------------------------------------------------------------------------------
    def mousePressEvent(self, e) -> None:
        eng = self._engine
        if e.button() == Qt.MouseButton.LeftButton and eng is not None and self._image is not None:
            at = self.to_picture(e.position().x(), e.position().y())
            self._held = True
            eng._press(*at)                  # (it stops swinging: held as it is on the screen)
            self.rock = False
            self.view = (eng.yaw, eng.pitch)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._run()
        elif e.button() == Qt.MouseButton.RightButton and eng is not None:
            self.reset_view()                # (as on the 3D eye: a right click is the first view)
        e.accept()

    def mouseMoveEvent(self, e) -> None:
        eng = self._engine
        if self._held and eng is not None:
            at = self.to_picture(e.position().x(), e.position().y())
            if at is not None:
                eng._move(*at)
                self.view = (eng.yaw, eng.pitch)
        elif self._nav is not None and self._host is not None:   # ◀ ▶ at the sides, as on the flat photo
            port = self._nav.view.viewport()
            self._nav._refresh(port.mapFrom(self._host, e.position().toPoint()))
        e.accept()

    def mouseReleaseEvent(self, e) -> None:
        eng = self._engine
        if self._held and e.button() == Qt.MouseButton.LeftButton:
            self._held = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if eng is not None:
                eng._release()
                self.view = (eng.yaw, eng.pitch)
                if self._have_px != self._px() and not eng.sw_auto.isChecked():
                    eng._draw()                  # (drawn smaller while dragged: as wide as it is shown again)
        e.accept()

    def mouseDoubleClickEvent(self, e) -> None:
        if self._nav is not None and self._nav.takes(e, e.position().toPoint()):
            e.accept()                       # (◀ ▶ clicked quickly up to the last photo: no double click here)
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self._held = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.closed.emit()
        e.accept()

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        if self._nav is not None:
            QTimer.singleShot(0, self._nav, self._nav._settle)

    def wheelEvent(self, e) -> None:
        steps = e.angleDelta().y() / 120.0
        f = self._frame()
        if steps and f is not None:
            at = e.position()
            px, py = (at.x() - f[0]) / f[2], (at.y() - f[1]) / f[2]      # the place under the cursor stays there
            self.zoom = max(ZOOM_RANGE[0], min(ZOOM_RANGE[1], self.zoom * ZOOM_STEP ** steps))
            self._pan = QPointF(0.0, 0.0)
            if self.zoom > ZOOM_RANGE[0]:
                x0, y0, s = self._frame()
                self._pan = QPointF(at.x() - px * s - x0, at.y() - py * s - y0)
            self.update()
        e.accept()

    def sizeHint(self) -> QSize:
        return QSize(640, 520)


__all__ = ["Field3DView", "BADGE", "FINDING", "MAKING"]
