"""병변 표시: numbered marks on a sample photo of a disease, each with its words (0.13.44).

A mark is a point of the photo (x, y as fractions of it) and a label. On the photo it is a small ring on
the place, a short line and a numbered badge *beside* it — the lesion itself stays in sight — at one size
whatever the zoom; the labels are listed in a corner of the view (① … ). With **병변 편집** on: a click on
the photo adds a mark (its words are asked), a drag moves one, a double click renames it, a right click
renames or removes it. The marks of the program's own samples are drafts to be checked by the doctor.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QGraphicsItem, QInputDialog, QLabel, QMenu, QToolTip

from . import theme
from .image_view import ImageView

BADGE = QColor(255, 214, 10)
R = 9                     # the badge's radius (screen pixels)
OFF = 19                  # how far beside the place the badge is
GRAB = 12                 # how near a press takes a mark
MAX = 12


def _offset(x: float, y: float, i: int = 0) -> QPointF:
    """Where the badge is from its place: to a corner that changes from mark to mark (badges of places
    close together stay apart), turned inward near the photo's edge."""
    dx, dy = ((1, -1), (-1, -1), (1, 1), (-1, 1))[i % 4]
    if x > 0.85:
        dx = -1
    elif x < 0.15:
        dx = 1
    if y < 0.15:
        dy = 1
    elif y > 0.85:
        dy = -1
    return QPointF(dx * OFF, dy * OFF)


class MarkItem(QGraphicsItem):
    def __init__(self, n: int, off: QPointF):
        super().__init__()
        self.n, self.off = n, off
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self.setZValue(50)

    def boundingRect(self) -> QRectF:
        return QRectF(-OFF - R - 4, -OFF - R - 4, 2 * (OFF + R + 4), 2 * (OFF + R + 4))

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        d = self.off
        length = (d.x() ** 2 + d.y() ** 2) ** 0.5
        u = QPointF(d.x() / length, d.y() / length)
        a, b = u * 5, d - u * R
        for pen in (QPen(QColor(0, 0, 0, 170), 2.8), QPen(QColor(255, 255, 255, 240), 1.3)):
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawLine(a, b)
            p.drawEllipse(QPointF(0, 0), 4.5, 4.5)             # the place: an open ring (the lesion shows in it)
        p.setPen(QPen(QColor(0, 0, 0, 190), 1.5))
        p.setBrush(BADGE)
        p.drawEllipse(d, R, R)
        f = QFont()
        f.setFamilies(theme.font_families())
        f.setPixelSize(12)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(20, 20, 20))
        p.drawText(QRectF(d.x() - R, d.y() - R, 2 * R, 2 * R), Qt.AlignmentFlag.AlignCenter, str(self.n))


class SampleMarks(QObject):
    """The marks of the sample shown in ``view``."""
    changed = Signal()                     # the user added, moved, renamed or removed a mark
    shown = Signal()                       # the marks on the photo were drawn again (legend_rows changed)

    def __init__(self, view: ImageView, ask=None):
        """``ask(title, text) -> str | None``: asks a mark's words (a dialog, unless given)."""
        super().__init__(view)
        self.view = view
        self._ask = ask or self._ask_dialog
        self._marks: list[dict] = []
        self._items: list[MarkItem] = []
        self._on = True
        self.editing = False
        self._drag: int | None = None
        self._moved = False
        self._press: QPoint | None = None
        self._tip_k: int | None = None
        self.legend = QLabel(view)
        self.legend.setObjectName("markLegend")
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        self.legend.setWordWrap(True)
        self.legend.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.legend.setStyleSheet("QLabel#markLegend { background: rgba(14,14,16,205); color: #f2f2f4; "
                                  "border-radius: 6px; padding: 4px 8px; font-size: 12px; }")
        self.legend.hide()
        self.overlay = True                 # False: the owner lists legend_rows() itself (signal shown)
        view.installEventFilter(self)
        view.viewport().installEventFilter(self)
        view.viewport().setMouseTracking(True)    # (the number's words when the mouse is on it)

    # -- what is shown --------------------------------------------------------------------------------
    def marks(self) -> list[dict]:
        return [dict(m) for m in self._marks]

    def set_marks(self, marks: list[dict]) -> None:
        self._marks = [dict(m) for m in marks][:MAX]
        self._drag = None
        self._rebuild()

    def set_on(self, on: bool) -> None:
        self._on = bool(on)
        self._rebuild()

    def set_editing(self, on: bool) -> None:
        self.editing = bool(on)
        self._drag = None
        self.view.viewport().setCursor(Qt.CursorShape.CrossCursor) if on else self.view.viewport().unsetCursor()
        self._rebuild()

    def _size(self) -> tuple[float, float]:
        pm = self.view._pix.pixmap()
        return float(pm.width()), float(pm.height())

    def _rebuild(self) -> None:
        sc = self.view.scene()
        for it in self._items:
            sc.removeItem(it)
        self._items = []
        w, h = self._size()
        show = (self._on or self.editing) and self.view.has_image()
        if show:
            for i, m in enumerate(self._marks):
                it = MarkItem(i + 1, _offset(m["x"], m["y"], i))
                it.setPos(m["x"] * w, m["y"] * h)
                sc.addItem(it)
                self._items.append(it)
        rows = [f"<span style='color:#ffd60a; font-weight:700'>{'①②③④⑤⑥⑦⑧⑨⑩⑪⑫'[i]}</span>&nbsp; "
                f"{m['label'] or '(이름 없음)'}" for i, m in enumerate(self._marks)]
        if self.editing:
            rows.append("<span style='color:#9a9aa2'>병변 편집 — 사진을 누르면 추가 · 끌면 이동 · 더블클릭: 이름 · "
                        "오른쪽 클릭: 삭제</span>")
        self.legend.setText("<br>".join(rows))
        self.legend.setVisible(show and bool(rows) and self.overlay)
        self._place_legend()
        self.shown.emit()

    def legend_rows(self) -> list[tuple[str, str]]:
        """(number, name) of the marks now shown on the photo, and a hint while editing."""
        if not ((self._on or self.editing) and self.view.has_image()):
            return []
        rows = [(str(i + 1), m["label"] or "(이름 없음)") for i, m in enumerate(self._marks)]
        if self.editing:
            rows.append(("편집", "사진을 누르면 추가 · 끌면 이동 · 더블클릭: 이름 · 오른쪽 클릭: 삭제"))
        return rows

    def _place_legend(self) -> None:
        if not self.legend.isVisible() and not self.legend.text():
            return
        width = max(160, min(self.legend.sizeHint().width() + 24, self.view.width() - 16))
        self.legend.setFixedWidth(width)
        self.legend.setFixedHeight(self.legend.heightForWidth(width))
        self.legend.move(8, self.view.height() - self.legend.height() - 8)

    def tip(self, k: int) -> str:
        """The words shown when the mouse is on mark ``k``: its number, its name, then what is after —."""
        label = self._marks[k]["label"] or "(이름 없음)"
        name, _, more = label.partition(" — ")
        return (f"<div style='font-size:13px'><b><span style='color:#ffd60a'>{'①②③④⑤⑥⑦⑧⑨⑩⑪⑫'[k]}</span> {name}</b>"
                + (f"<br>{more}" if more else "") + "</div>")

    def _hover_tip(self, pos: QPoint, e) -> bool:
        """The mouse on a number (or its ring): its words at once, beside it."""
        k = self._at(pos)
        if k is None:
            if self._tip_k is not None:
                QToolTip.hideText()
                self._tip_k = None
            return False
        if k != self._tip_k or e.type() == QEvent.Type.ToolTip:
            QToolTip.showText(self.view.viewport().mapToGlobal(pos) + QPoint(14, 10), self.tip(k), self.view.viewport())
            self._tip_k = k
        return True

    # -- editing ------------------------------------------------------------------------------------
    def _ask_dialog(self, title: str, text: str) -> str | None:
        s, ok = QInputDialog.getText(self.view, title, "이 병변의 이름 · 설명 (환자에게 읽어 줄 말)", text=text)
        return s.strip() if ok else None

    def _at(self, pos: QPoint) -> int | None:
        """The mark at a place of the viewport (its ring or its badge), or None."""
        w, h = self._size()
        best, near = None, GRAB + 0.0
        for i, m in enumerate(self._marks):
            pt = QPointF(self.view.mapFromScene(QPointF(m["x"] * w, m["y"] * h)))
            for c in (pt, pt + _offset(m["x"], m["y"], i)):
                d = c - QPointF(pos)
                dist = (d.x() ** 2 + d.y() ** 2) ** 0.5
                if dist <= near:
                    best, near = i, dist
        return best

    def _frac(self, pos: QPoint) -> tuple[float, float] | None:
        w, h = self._size()
        if w <= 0 or h <= 0:
            return None
        sp = self.view.mapToScene(pos)
        x, y = sp.x() / w, sp.y() / h
        return (x, y) if 0 <= x <= 1 and 0 <= y <= 1 else None

    def add(self, x: float, y: float, label: str) -> None:
        if len(self._marks) < MAX:
            self._marks.append({"x": x, "y": y, "label": label})
            self._rebuild()
            self.changed.emit()

    def rename(self, i: int) -> None:
        s = self._ask("병변 이름", self._marks[i]["label"])
        if s is not None:
            self._marks[i]["label"] = s
            self._rebuild()
            self.changed.emit()

    def remove(self, i: int) -> None:
        del self._marks[i]
        self._rebuild()
        self.changed.emit()

    def eventFilter(self, obj, e) -> bool:
        t = e.type()
        if obj is self.view:
            if t == QEvent.Type.Resize:
                self._place_legend()
            return False
        if t in (QEvent.Type.MouseMove, QEvent.Type.ToolTip) and self._press is None and self._items:
            if self._hover_tip(e.position().toPoint() if t == QEvent.Type.MouseMove else e.pos(), e):
                return t == QEvent.Type.ToolTip        # (the number's words, not the view's own hint)
        if not self.editing or not self.view.has_image():
            return False
        if t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
            self._drag = self._at(self._press)
            self._moved = False
            return True
        if t == QEvent.Type.MouseMove and self._press is not None:
            pos = e.position().toPoint()
            if self._drag is not None and (self._moved or (pos - self._press).manhattanLength() > 4):
                got = self._frac(pos)
                if got is not None:
                    self._moved = True
                    self._marks[self._drag]["x"], self._marks[self._drag]["y"] = got
                    self._rebuild()
            return True
        if t == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton and self._press is not None:
            pos, drag, moved = e.position().toPoint(), self._drag, self._moved
            near = (pos - self._press).manhattanLength() <= 4
            self._press = self._drag = None
            if drag is not None:
                if moved:
                    self.changed.emit()
            elif near:
                got = self._frac(pos)
                if got is not None and len(self._marks) < MAX:
                    s = self._ask("병변 추가", "")
                    if s is not None:
                        self.add(got[0], got[1], s)
            return True
        if t == QEvent.Type.MouseButtonDblClick and e.button() == Qt.MouseButton.LeftButton:
            i = self._at(e.position().toPoint())
            self._press = self._drag = None
            if i is not None:
                self.rename(i)
            return True
        if t == QEvent.Type.ContextMenu:
            i = self._at(e.pos())
            if i is not None:
                menu = QMenu(self.view)
                a_name = menu.addAction("이름 바꾸기…")
                a_del = menu.addAction("이 병변 표시 삭제")
                got = menu.exec(e.globalPos())
                if got is a_name:
                    self.rename(i)
                elif got is a_del:
                    self.remove(i)
            return True
        return False
