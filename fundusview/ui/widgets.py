"""Controls in the manner of a phone's settings: a switch that slides, a segmented control whose
selection glides to the next segment, and grouped cards of labelled rows.

They keep the plain Qt interfaces — ``Switch`` is a ``QCheckBox`` (``isChecked`` / ``setChecked`` /
``toggled``), the segments are ordinary checkable buttons — so code and tests use them like the
widgets they replace.
"""
from __future__ import annotations

from contextlib import contextmanager

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QButtonGroup, QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QLayout,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from . import brief_tips, motion, theme

# two presses closer than this (ms) on one thing are a double click where a second click of its own means something
# (a photo let go, a pin taken away): Qt calls every press within the system's time one — Windows: 500 ms
DOUBLE_MS = 250


# -- a window of its own: as large as fits, and – □ ✕ on its title bar (0.13.64) ------------------------
SCREEN_MARGIN = (40, 60)       # left free round a window put on the screen: its frame, the title bar, a little air
TITLE_BAR = 32                 # (a window is put by its frame: room for the title bar above its contents)


def fit_to_screen(window: QWidget, width: int, height: int, over: QWidget | None = None) -> None:
    """Size ``window`` to ``width`` × ``height`` — or as much of it as fits on the screen of ``over`` (the window
    it opens from; else its own screen) — and centre it over ``over``. A window larger than the screen hid its
    bottom under the taskbar: 녹내장 분석 at 1280 × 880 on a laptop of 1920 × 1080 at 150 % (1280 × 672 free)
    could neither be made smaller nor reach its [닫기]."""
    screen = (over.screen() if over is not None else None) or window.screen() or QApplication.primaryScreen()
    area = screen.availableGeometry()
    if window.layout() is not None:
        window.layout().activate()                    # (its minimum size known before it is sized)
    window.resize(min(width, area.width() - SCREEN_MARGIN[0]), min(height, area.height() - SCREEN_MARGIN[1]))
    w, h = window.width(), window.height()           # (never under the window's own minimum)
    centre = over.frameGeometry().center() if over is not None and over.isVisible() else area.center()
    x = min(max(area.left(), centre.x() - w // 2), area.right() - w)
    y = min(max(area.top(), centre.y() - (h + TITLE_BAR) // 2), area.bottom() - h - TITLE_BAR)
    window.move(max(area.left(), x), max(area.top(), y))


def _owner(window: QWidget) -> QWidget | None:
    """The window ``window`` opens over (its parent's window), None for one on its own."""
    parent = window.parentWidget()
    owner = parent.window() if parent is not None else None
    return owner if owner is not window else None


class _WindowKeeper(QObject):
    """What ``window_controls`` keeps an eye on.

    * – on a **modal** dialog (opened with ``exec``) puts the **whole program** on the taskbar: Windows hides a
      window's dialogs with it and brings them back with it. Left alone, the dialog would shrink to a small bar
      of its own at the bottom of the screen, the main window locked behind it. A dialog that is not modal
      (질환 샘플과 비교) goes down on its own: the main window stays usable.
    * The first time it is shown, a window whose contents grew larger than its screen after it was sized
      (``window_controls`` is called where the window had its fixed size, sometimes before its contents are
      made) is fitted again, so its bottom never hides under the taskbar."""

    def __init__(self, parent: QWidget, width: int, height: int):
        super().__init__(parent)
        self._asked = (width, height)
        self._shown = False

    def eventFilter(self, obj, e) -> bool:
        t = e.type()
        if t == QEvent.Type.WindowStateChange and obj.isMinimized() and obj.isModal():
            owner = _owner(obj)
            if owner is not None:
                def instead():
                    obj.setWindowState(obj.windowState() & ~Qt.WindowState.WindowMinimized)
                    owner.showMinimized()
                QTimer.singleShot(0, obj, instead)        # (not inside its own state change)
        elif t == QEvent.Type.Show and not self._shown:
            self._shown = True
            screen = obj.screen() or QApplication.primaryScreen()
            area = screen.availableGeometry()
            if obj.width() > area.width() or obj.height() + TITLE_BAR > area.height() \
                    or obj.x() + obj.width() > area.right() + 1 or obj.y() + obj.height() + TITLE_BAR > area.bottom() + 1:
                fit_to_screen(obj, *self._asked, over=_owner(obj))
        return False


def window_controls(dialog: QDialog, width: int, height: int) -> None:
    """A dialog that is a window of its own (0.13.64): **– □ ✕** on its title bar (Windows gives a dialog ✕
    alone) — □ fills the screen and puts it back, a double click on the title bar too; its edges and the grip
    in its corner make it smaller or larger; – on a modal one puts the program away (``_WindowKeeper``) — and
    it opens as large as fits on the screen, ``width`` × ``height`` where that fits (``fit_to_screen``)."""
    dialog.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
    dialog.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
    dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, True)
    dialog.setSizeGripEnabled(True)
    dialog.installEventFilter(_WindowKeeper(dialog, width, height))
    fit_to_screen(dialog, width, height, over=_owner(dialog))


@contextmanager
def filling(table):
    """Fill ``table`` inside this block. Columns that size themselves to their contents are
    measured once at the end instead of after every cell — with them, setting the cells of
    300 patients one by one took ten seconds and grew with the square of the list."""
    from PySide6.QtWidgets import QHeaderView

    hdr = table.horizontalHeader()
    auto = [c for c in range(hdr.count()) if hdr.sectionResizeMode(c) == QHeaderView.ResizeMode.ResizeToContents]
    blocked = table.blockSignals(True)
    table.setUpdatesEnabled(False)
    for c in auto:
        hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
    try:
        yield table
    finally:
        for c in auto:
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        table.setUpdatesEnabled(True)
        table.blockSignals(blocked)


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t), round(a.alpha() + (b.alpha() - a.alpha()) * t))


class Switch(QCheckBox):
    """An on/off switch whose knob slides. ``trailing``: the label on the left and the switch at the
    right edge (a row of settings); otherwise the switch first, then the label."""

    TRACK_W, TRACK_H = 38, 22

    def __init__(self, text: str = "", parent=None, trailing: bool = True):
        super().__init__(text, parent)
        self.trailing = trailing
        self._t = 0.0
        self._ends = (0.0, 0.0)
        self._anim = motion.Tween(self._slide, 0.18, motion.ease_out)
        self.toggled.connect(self._on_toggled)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding if trailing else QSizePolicy.Policy.Minimum,
                           QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        w = self.TRACK_W + (fm.horizontalAdvance(self.text()) + 10 if self.text() else 0)
        return QSize(w, max(self.TRACK_H + 6, fm.height() + 10))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def _on_toggled(self, on: bool) -> None:
        self._ends = (self._t, 1.0 if on else 0.0)
        self._anim.start()

    def _slide(self, k: float) -> None:
        a, b = self._ends
        self._t = a + (b - a) * k
        self.update()

    def track_rect(self) -> QRectF:
        y = (self.height() - self.TRACK_H) / 2.0
        x = self.width() - self.TRACK_W if self.trailing else 0.0
        return QRectF(x, y, self.TRACK_W, self.TRACK_H)

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isEnabled()
        r = self.track_rect()
        track = _mix(QColor("#39393d"), QColor(theme.GREEN), self._t)
        if not on:
            track.setAlphaF(0.45)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 4.0
        x = r.left() + 2.0 + self._t * (r.width() - d - 4.0)
        p.setBrush(QColor(0, 0, 0, 50))                       # the knob's soft shadow
        p.drawEllipse(QRectF(x, r.top() + 3.0, d, d))
        p.setBrush(QColor("#ffffff") if on else QColor("#aeaeb2"))
        p.drawEllipse(QRectF(x, r.top() + 2.0, d, d))
        if self.text():
            p.setPen(QColor(theme.TEXT if on else theme.TEXT4))
            if self.trailing:
                box = QRectF(0, 0, r.left() - 8, self.height())
            else:
                box = QRectF(r.right() + 8, 0, self.width() - r.right() - 8, self.height())
            p.drawText(box, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())
        p.end()


class Segmented(QFrame):
    """One choice out of a few, side by side on a track; the selected segment lies on a lighter
    thumb that glides to the next. The segments are the given checkable buttons (made exclusive)."""

    def __init__(self, buttons: list[QAbstractButton], parent=None, on_card: bool = True):
        super().__init__(parent)
        self.on_card = on_card
        self.buttons = list(buttons)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(0)
        for b in self.buttons:
            b.setCheckable(True)
            b.setObjectName("segment")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.group.addButton(b)
            lay.addWidget(b, 1)
            b.toggled.connect(self._on_toggled)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._thumb = QRectF()
        self._ends = (QRectF(), QRectF())
        self._anim = motion.Tween(self._glide, 0.22, motion.ease_out)
        self.setStyleSheet(
            "QPushButton#segment { background: transparent; border: 0; border-radius: 6px; padding: 4px 10px;"
            f" color: {theme.TEXT2}; font-weight: 400; }}"
            f"QPushButton#segment:hover:!checked {{ color: {theme.TEXT}; }}"
            "QPushButton#segment:checked { background: transparent; color: #ffffff; font-weight: 600; }"
            f"QPushButton#segment:disabled {{ color: {theme.TEXT4}; background: transparent; }}")

    def _target(self) -> QRectF:
        b = self.group.checkedButton()
        return QRectF(b.geometry()) if b is not None else QRectF()

    def _on_toggled(self, on: bool) -> None:
        if not on:
            return
        self._ends = (QRectF(self._thumb), self._target())
        if self._ends[0].isEmpty() or not self.isVisible():
            self._thumb = self._ends[1]
            self.update()
            return
        self._anim.start()

    def _glide(self, k: float) -> None:
        a, b = self._ends
        self._thumb = QRectF(a.x() + (b.x() - a.x()) * k, a.y() + (b.y() - a.y()) * k,
                             a.width() + (b.width() - a.width()) * k, a.height() + (b.height() - a.height()) * k)
        self.update()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._anim.stop()
        self._thumb = self._target()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._thumb = self._target()

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#1c1c1e" if self.on_card else theme.CARD))
        p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        if not self._thumb.isEmpty():
            t = self._thumb
            p.setBrush(QColor(0, 0, 0, 60))
            p.drawRoundedRect(t.translated(0, 1), 6, 6)
            p.setBrush(QColor(theme.FILL3 if self.isEnabled() else theme.FILL))
            p.drawRoundedRect(t, 6, 6)
        p.end()


def segment(text: str, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setCheckable(True)
    if tip:
        b.setToolTip(tip)
    return b


class FlowLayout(QLayout):
    """A row of controls that wraps onto the next line when the window is too narrow for it —
    a bar laid out with this never forces the window wider than its widest control."""

    def __init__(self, parent=None, margins=(10, 6, 10, 6), spacing: int = 6):
        super().__init__(parent)
        self._items: list = []
        self._lines = 1
        self.setContentsMargins(*margins)
        self.setSpacing(spacing)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._place(rect, True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def rows(self) -> int:
        """Lines the controls take at the current width (tests, screenshots)."""
        return self._lines

    def _place(self, rect: QRect, move: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        gap = self.spacing()
        x, y, line_h, lines = area.x(), area.y(), 0, 1
        line: list = []

        def flush() -> None:                      # centre the line's controls on its height
            for item, ix in line:
                h = item.sizeHint().height()
                item.setGeometry(QRect(QPoint(ix, y + (line_h - h) // 2), item.sizeHint()))

        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            if x + hint.width() > area.right() + 1 and line_h > 0:
                if move:
                    flush()
                line = []
                x, y, line_h, lines = area.x(), y + line_h + gap, 0, lines + 1
            line.append((item, x))
            x += hint.width() + gap
            line_h = max(line_h, hint.height())
        if move:
            flush()
            self._lines = lines
        return y + line_h - rect.y() + m.bottom()


def vline(height: int = 20) -> QFrame:
    """A short vertical hairline between groups of a bar."""
    f = QFrame()
    f.setObjectName("vline")
    f.setFixedSize(1, height)
    return f


def hairline() -> QFrame:
    f = QFrame()
    f.setObjectName("hairline")
    f.setFixedHeight(1)
    return f


def row(label: str, widget: QWidget, tip: str = "") -> QWidget:
    """A settings row: the name on the left, its control on the right."""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lab = QLabel(label)
    lab.setObjectName("rowLabel")
    lay.addWidget(lab)
    lay.addStretch(1)
    lay.addWidget(widget)
    if tip:
        w.setToolTip(tip)
    w.label = lab
    return w


class FitScrollWidth(QObject):
    """A side panel (a scroll area of cards) at least ``width`` wide, and wider when what is in it needs
    more — room kept for the vertical scroll bar — so that nothing in it is cut off on the right (wider
    letters, as Windows' fonts, or a row that grew). Followed as the contents change."""

    EVENTS = (QEvent.Type.LayoutRequest, QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.Show)

    def __init__(self, area: QScrollArea, width: int):
        super().__init__(area)
        self.area, self.base = area, int(width)
        area.widget().installEventFilter(self)
        self.fit()

    def need(self) -> int:
        """The width the contents need, with the scroll bar and the frame."""
        body = self.area.widget()
        bar = self.area.verticalScrollBar()
        return body.minimumSizeHint().width() + max(bar.sizeHint().width(), bar.width() if bar.isVisible() else 0) \
            + 2 * self.area.frameWidth()

    def fit(self) -> None:
        w = max(self.base, self.need())
        if self.area.width() != w or self.area.minimumWidth() != w:
            self.area.setFixedWidth(w)

    def eventFilter(self, obj, e) -> bool:
        if e.type() in self.EVENTS:
            self.fit()
        return False


PIN_LENGTH = 5.0           # 병변 핀: an arrow's length, in units of its size


def pin_arrow(size: float) -> QPainterPath:
    """병변 핀 as drawn on a photo and on the 3D eye (0.13.37): an arrow with its tip at (0, 0), coming
    from the upper right — ``PIN_LENGTH`` × ``size`` long, its head about two ``size`` long."""
    length, head, half, shaft = size * PIN_LENGTH, size * 2.1, size * 0.95, size * 0.34
    path = QPainterPath(QPointF(0, 0))
    for x, y in ((head, -half), (head, -shaft), (length, -shaft), (length, shaft), (head, shaft), (head, half)):
        path.lineTo(x, y)
    path.closeSubpath()
    return QTransform().rotate(-45).map(path)


def pin_tail(size: float) -> QPointF:
    """Where the tail of :func:`pin_arrow` is (from its tip)."""
    k = size * PIN_LENGTH / 2 ** 0.5
    return QPointF(k, -k)


def to_segment(p: QPointF, a: QPointF, b: QPointF) -> float:
    """How far ``p`` is from the segment ``a`` – ``b``."""
    dx, dy = b.x() - a.x(), b.y() - a.y()
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / n))
    return ((p.x() - a.x() - t * dx) ** 2 + (p.y() - a.y() - t * dy) ** 2) ** 0.5


def card(title: str, *rows: QWidget, lines: bool = True) -> QWidget:
    """A titled group of rows on a rounded card (hairlines between the rows)."""
    box = QWidget()
    outer = QVBoxLayout(box)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(4)
    if title:
        t = QLabel(title)
        t.setObjectName("cardTitle")
        outer.addWidget(t)
    frame = QFrame()
    frame.setObjectName("card")
    inner = QVBoxLayout(frame)
    inner.setContentsMargins(12, 8, 12, 8)
    inner.setSpacing(6)
    for i, r in enumerate(rows):
        if i and lines:
            inner.addWidget(hairline())
        inner.addWidget(r)
    outer.addWidget(frame)
    box.frame = frame
    return box


def knob_center(sw: Switch) -> QPointF:
    """Where the switch's knob is drawn (tests)."""
    r = sw.track_rect()
    d = r.height() - 4.0
    return QPointF(r.left() + 2.0 + sw._t * (r.width() - d - 4.0) + d / 2, r.center().y())


class ElidedLabel(QLabel):
    """One line of plain text, cut with … where it does not fit (the whole text in the tool tip)
    instead of making its row — and the window — wider."""
    PAD = 16                     # the stylesheet's padding, both sides

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full = ""
        brief_tips.keep_whole(self)           # (its balloon is the whole text that does not fit)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full = text or ""
        self.setToolTip(self._full)
        self._elide()

    def text(self) -> str:
        return self._full

    def full_width(self) -> int:
        self.ensurePolished()
        return self.fontMetrics().horizontalAdvance(self._full) + self.PAD

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self) -> None:
        self.ensurePolished()
        QLabel.setText(self, self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight,
                                                           max(0, self.width() - self.PAD)))


class RoundCorners(QWidget):
    """Round corners for a rectangular pane (a big photo, a cell of photos): this lies over ``host``,
    lets the mouse through, and paints over its four corners what is around the pane (``outside``) —
    and, with ``border``, a round frame of that colour on its edge. The pane itself stays an ordinary
    rectangle underneath (a view that scrolls cannot be clipped round any cheaper)."""

    RADIUS = 12

    def __init__(self, host: QWidget, radius: int | None = None, outside: str | None = None,
                 border: str | None = None, width: int = 2):
        super().__init__(host)
        self.radius = self.RADIUS if radius is None else int(radius)
        self.outside = QColor(outside) if outside else None      # None: the window's own colour
        self.border = QColor(border) if border else None
        self.width_ = width
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        host.installEventFilter(self)
        self.setGeometry(host.rect())
        self.show()
        self.raise_()

    def set_border(self, color: str | None) -> None:
        self.border = QColor(color) if color else None
        self.update()

    def eventFilter(self, obj, e):
        if obj is self.parentWidget():
            if e.type() == QEvent.Type.Resize:
                self.setGeometry(obj.rect())
            if e.type() in (QEvent.Type.Resize, QEvent.Type.ChildAdded, QEvent.Type.Show):
                self.raise_()                 # (over whatever the pane shows)
        return False

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = float(min(self.radius, self.width() / 5, self.height() / 5))     # (a small pane: less round)
        ears, inner = QPainterPath(), QPainterPath()
        ears.addRect(QRectF(self.rect()))
        inner.addRoundedRect(QRectF(self.rect()), r, r)
        p.fillPath(ears.subtracted(inner), self.outside or self.palette().color(self.backgroundRole()))
        if self.border is not None:
            h = self.width_ / 2
            p.setPen(QPen(self.border, self.width_))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(h, h, -h, -h), r - h, r - h)
        p.end()
