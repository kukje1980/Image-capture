"""전체 보기 (0.13.53) — every photo of the patients chosen in the 환자 목록, in a window of its own.

In the patient list a click chooses one patient; Shift+click chooses the patients between as well,
Ctrl+click one more (or one less), Ctrl+A all of them. [전체 보기] (the grid icon) then shows their
photos here, patient after patient in the list's order: a line naming the patient (이름 · 환자 ID ·
생년월일 · 성별, how many exams and photos), and under it the patient's exams, newest first — the exam
date with what was taken, then its photos side by side, as many to a row as fit.

* a click selects a photo (framed blue); ← → go to the photo before / after, ↑ ↓ to the row above /
  below, Home / End to the first / last;
* a double click (or Enter) opens the photo large in the main window (Detail) — its patient is opened
  there and this window makes way, as the patient list does; [전체 보기] brings it back;
* 크기 작게 · 보통 · 크게 (Ctrl+wheel too).

A photo is read from its stored thumbnail (``images.thumb_path``) only when it comes into view, so
the photos of many patients open at once (with a server, reading ``thumb_path`` fetches the file).
"""
from __future__ import annotations

from bisect import bisect_left
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QDialog, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import review
from ..models import MODALITY_LABELS
from . import motion, theme
from .patient_list import SEX_LABEL, UNASSIGNED, age_on
from .thumbs import paint_eye_badge
from .widgets import Segmented, segment

# the size of a photo: (key, label, width of its cell in pixels)
SIZES = (("small", "작게", 150), ("medium", "보통", 220), ("large", "크게", 320))
DEFAULT_SIZE = "medium"
PHOTO_ASPECT = 0.78          # the photo's place in a cell: this high for its width (fundus photos are ~4:3)
CAPTION_H = 22               # under the photo: its time and kind
GAP = 10                     # between the cells
MARGIN = 16                  # around the whole sheet
PATIENT_H = 46               # a patient's line
EXAM_H = 28                  # an exam's line
ROUND = 10
CACHE_BYTES = 48 * 1024 * 1024    # the thumbnails kept, scaled to the cells (more are read again)
NO_PHOTOS = "고른 환자에게 사진이 없습니다"


@dataclass
class Group:
    """One patient of the sheet: its line and its photos (``images`` rows, newest exam first)."""
    ref: object                  # patients.id / UNASSIGNED (★ 미분류)
    name: str                    # "김영수" · "★ 미분류"
    detail: str                  # "K001 · 1958-03-12 (68세) · 남"
    rows: list


@dataclass
class _Head:
    rect: QRect                  # on the sheet (not the screen: the scroll is added when painting)
    kind: str                    # "patient" / "exam"
    text: str                    # bold, at the left
    detail: str = ""             # after it, quieter
    note: str = ""               # at the right


@dataclass
class _Tile:
    rect: QRect
    ref: object
    row: object                  # the photo's ``images`` row
    image_id: int


def patient_groups(db, refs) -> list[Group]:
    """The patients ``refs`` (in that order) with their photos; patients gone (deleted, merged away) are left out."""
    out = []
    for ref in refs:
        if ref == UNASSIGNED:
            out.append(Group(UNASSIGNED, "★ 미분류", "환자 ID 없음", list(db.images_for_patient(None))))
            continue
        p = db.get_patient(ref)
        if p is None:
            continue
        bits = [p["patient_id"]]
        if p["birth_date"]:
            age = age_on(p["birth_date"])
            bits.append(p["birth_date"] + (f" ({age}세)" if age is not None else ""))
        if p["sex"]:
            bits.append(SEX_LABEL.get(p["sex"], p["sex"]))
        out.append(Group(ref, p["name"] or "(이름 없음)", " · ".join(bits), list(db.images_for_patient(ref))))
    return out


def caption(row) -> str:
    """What a cell says under its photo: the time and the kind ("10:42 · 컬러")."""
    when = (row["exam_time"] or "")[:5]
    kind = MODALITY_LABELS.get(row["modality"] or "", row["modality"] or "")
    return " · ".join(t for t in (when, kind) if t) or "사진"


def _exam_eyes(rows) -> str:
    eyes = {r["laterality"] for r in rows}
    return " · ".join(e for e in ("OD", "OS", "OU") if e in eyes)


class PhotoSheet(QAbstractScrollArea):
    """The photos of several patients, one under another (painted: only what is in view is read)."""

    activated = Signal(object, int)      # (patient ref, image id): a double click / Enter on a photo
    currentChanged = Signal(int)         # the photo selected (image id)
    sizeStep = Signal(int)               # Ctrl+wheel: +1 larger · -1 smaller

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("photoSheet")
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.viewport().setMouseTracking(True)
        self.viewport().setAutoFillBackground(False)
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.viewport().update())
        self._groups: list[Group] = []
        self._cell_w = dict((k, w) for k, _l, w in SIZES)[DEFAULT_SIZE]
        self._heads: list[_Head] = []
        self._tiles: list[_Tile] = []
        self._bottoms: list[int] = []     # the bottom of each tile, in order (to find the ones in view)
        self._height = 0
        self._laid_for = -1               # the width the layout was made for
        self._laid_cw = -1                # … and the width of its cells
        self._current: int | None = None  # image id
        self._hover: int | None = None
        self._pixmaps: OrderedDict[int, QPixmap] = OrderedDict()
        self._paths: dict[int, str | None] = {}
        self._wheel = motion.SmoothWheel(self, step=96.0)
        self._zoom = 0                    # Ctrl+wheel: a trackpad's small steps added up first
        self.viewport().installEventFilter(self)     # (after SmoothWheel's: Ctrl+wheel comes here first)

    # -- what is shown -----------------------------------------------------------------------------
    def set_groups(self, groups: list[Group]) -> None:
        keep = self._current
        self._groups = list(groups)
        self._pixmaps.clear()
        self._paths.clear()
        self._hover = None
        self._relayout(force=True)
        ids = {t.image_id for t in self._tiles}
        self._current = keep if keep in ids else None
        self.viewport().update()

    def groups(self) -> list[Group]:
        return list(self._groups)

    def set_cell_width(self, width: int) -> None:
        if width == self._cell_w:
            return
        anchor = self._current if self._current is not None and self._in_view(self._current) else None
        self._cell_w = width
        self._pixmaps.clear()
        self._relayout(force=True)
        if anchor is not None:
            self.ensure_visible(anchor)
        self.viewport().update()

    def cell_width(self) -> int:
        return self._cell_w

    def photos(self) -> list[tuple[object, int]]:
        """(patient ref, image id) of every photo, in the order shown."""
        return [(t.ref, t.image_id) for t in self._tiles]

    def heads(self) -> list[tuple[str, str]]:
        """(kind, text) of the lines, in the order shown — "patient" / "exam"."""
        return [(h.kind, h.text) for h in self._heads]

    def current(self) -> int | None:
        return self._current

    def set_current(self, image_id: int | None, *, scroll: bool = True) -> None:
        if image_id is not None and self._tile_of(image_id) is None:
            return
        if image_id != self._current:
            self._current = image_id
            self.viewport().update()
            if image_id is not None:
                self.currentChanged.emit(image_id)
        if scroll and image_id is not None:
            self.ensure_visible(image_id)

    def photo_rect(self, image_id: int) -> QRect | None:
        """Where a photo's cell is on the screen (the viewport), None when it is not in the sheet."""
        t = self._tile_of(image_id)
        return t.rect.translated(0, -self.verticalScrollBar().value()) if t is not None else None

    def ensure_visible(self, image_id: int) -> None:
        t = self._tile_of(image_id)
        if t is None:
            return
        bar, h = self.verticalScrollBar(), self.viewport().height()
        top = t.rect.top() - MARGIN
        if t is self._first_of_group(t):          # the first photo of a patient: its line with it
            top = self._head_above(t)
        if top < bar.value():
            bar.setValue(top)
        elif t.rect.bottom() + MARGIN > bar.value() + h:
            bar.setValue(t.rect.bottom() + MARGIN - h)

    def _in_view(self, image_id: int) -> bool:
        t = self._tile_of(image_id)
        y = self.verticalScrollBar().value()
        return t is not None and t.rect.bottom() >= y and t.rect.top() <= y + self.viewport().height()

    def _tile_of(self, image_id: int | None) -> _Tile | None:
        return next((t for t in self._tiles if t.image_id == image_id), None)

    def _first_of_group(self, tile: _Tile) -> _Tile:
        return next(t for t in self._tiles if t.ref == tile.ref)

    def _head_above(self, tile: _Tile) -> int:
        """The top of the patient line over ``tile``'s photos."""
        tops = [h.rect.top() for h in self._heads if h.kind == "patient" and h.rect.top() <= tile.rect.top()]
        return (tops[-1] if tops else tile.rect.top()) - 4

    # -- layout --------------------------------------------------------------------------------------
    def _relayout(self, force: bool = False) -> None:
        width = self.viewport().width()
        if not force and width == self._laid_for:
            return
        self._laid_for = width
        self._heads, self._tiles = [], []
        usable = max(self._cell_w, width - 2 * MARGIN)
        cols = max(1, (usable + GAP) // (self._cell_w + GAP))
        cw = (usable - (cols - 1) * GAP) // cols          # (the size chosen, widened to fill the row)
        ch = round(cw * PHOTO_ASPECT) + CAPTION_H
        if cw != self._laid_cw:                           # the thumbnails were scaled for other cells
            self._laid_cw = cw
            self._pixmaps.clear()
        y = MARGIN
        for gi, g in enumerate(self._groups):
            if gi:
                y += GAP                                     # (a hairline between patients is painted here)
            exams = review.exams(g.rows)
            note = f"검사 {sum(1 for d, _r in exams if d)}회 · 사진 {len(g.rows)}장"
            self._heads.append(_Head(QRect(MARGIN, y, usable, PATIENT_H), "patient", g.name, g.detail, note))
            y += PATIENT_H
            if not g.rows:
                self._heads.append(_Head(QRect(MARGIN, y, usable, EXAM_H), "exam", "사진 없음"))
                y += EXAM_H
            for day, rows in exams:
                eyes = _exam_eyes(rows)
                detail = " · ".join(t for t in (eyes, review.summary(rows)) if t)
                self._heads.append(_Head(QRect(MARGIN, y, usable, EXAM_H), "exam", day or "날짜 없음", detail))
                y += EXAM_H
                for k, row in enumerate(rows):
                    r, c = divmod(k, cols)
                    rect = QRect(MARGIN + c * (cw + GAP), y + r * (ch + GAP), cw, ch)
                    self._tiles.append(_Tile(rect, g.ref, row, row["id"]))
                y += -(-len(rows) // cols) * (ch + GAP)
        self._height = y + MARGIN - (GAP if self._tiles else 0)
        self._bottoms = [t.rect.bottom() for t in self._tiles]
        bar = self.verticalScrollBar()
        bar.setRange(0, max(0, self._height - self.viewport().height()))
        bar.setPageStep(max(1, self.viewport().height()))
        bar.setSingleStep(max(16, ch // 3))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._relayout()
        bar = self.verticalScrollBar()
        bar.setRange(0, max(0, self._height - self.viewport().height()))
        bar.setPageStep(max(1, self.viewport().height()))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._relayout()

    # -- painting ------------------------------------------------------------------------------------
    def _pixmap(self, tile: _Tile, w: int, h: int) -> QPixmap:
        """The photo's thumbnail scaled into ``w`` × ``h`` (kept for a while: scrolling back is quick)."""
        pm = self._pixmaps.get(tile.image_id)
        if pm is not None:
            self._pixmaps.move_to_end(tile.image_id)
            return pm
        if tile.image_id not in self._paths:
            try:                                  # (the stored thumbnail only: a whole photo is too slow here)
                self._paths[tile.image_id] = tile.row["thumb_path"]
            except (KeyError, IndexError, OSError):
                self._paths[tile.image_id] = None
        path = self._paths[tile.image_id]
        pm = QPixmap(path) if path else QPixmap()
        if not pm.isNull():
            dpr = self.devicePixelRatioF()
            pm = pm.scaled(max(1, round(w * dpr)), max(1, round(h * dpr)), Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
        self._pixmaps[tile.image_id] = pm
        cap = max(64, int(CACHE_BYTES / max(1.0, w * h * 4 * self.devicePixelRatioF() ** 2)))
        while len(self._pixmaps) > cap:
            self._pixmaps.popitem(last=False)
        return pm

    def paintEvent(self, e) -> None:
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), QColor(theme.BG))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if not self._tiles and not self._heads:
            p.setPen(QColor(theme.TEXT3))
            p.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, NO_PHOTOS)
            p.end()
            return
        top = self.verticalScrollBar().value()
        bottom = top + self.viewport().height()
        p.translate(0, -top)
        base = QFont(self.font())
        for h in self._heads:
            if h.rect.bottom() < top or h.rect.top() > bottom:
                continue
            self._paint_head(p, h, base)
        for t in self._tiles[bisect_left(self._bottoms, top):]:
            if t.rect.top() > bottom:
                break
            self._paint_tile(p, t, base)
        p.end()

    def _paint_head(self, p: QPainter, h: _Head, base: QFont) -> None:
        r = QRectF(h.rect)
        f = QFont(base)
        if h.kind == "patient":
            if r.top() > MARGIN + 1:                         # a hairline between patients
                p.setPen(QPen(QColor(theme.SEP), 1))
                y = r.top() - GAP / 2
                p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            f.setPixelSize(17)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(theme.ORANGE if h.text.startswith("★") else theme.TEXT))
            fm = p.fontMetrics()
            name = fm.elidedText(h.text, Qt.TextElideMode.ElideRight, int(r.width() * 0.45))
            p.drawText(r.adjusted(0, 0, 0, -6), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, name)
            x = fm.horizontalAdvance(name) + 12
            f2 = QFont(base)
            f2.setPixelSize(13)
            p.setFont(f2)
            p.setPen(QColor(theme.TEXT3))
            fm2 = p.fontMetrics()
            nw = fm2.horizontalAdvance(h.note)
            p.drawText(r.adjusted(0, 0, 0, -7), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, h.note)
            p.setPen(QColor(theme.TEXT2))
            room = int(r.width() - x - nw - 16)
            if room > 20:
                p.drawText(r.adjusted(x, 0, 0, -7), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                           fm2.elidedText(h.detail, Qt.TextElideMode.ElideRight, room))
            return
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT2 if h.detail else theme.TEXT3))
        fm = p.fontMetrics()
        p.drawText(r.adjusted(2, 0, 0, -6), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, h.text)
        if h.detail:
            x = fm.horizontalAdvance(h.text) + 14
            f.setBold(False)
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(theme.TEXT3))
            p.drawText(r.adjusted(x, 0, 0, -7), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                       p.fontMetrics().elidedText(h.detail, Qt.TextElideMode.ElideRight, int(r.width() - x)))

    def _paint_tile(self, p: QPainter, t: _Tile, base: QFont) -> None:
        cell = QRectF(t.rect)
        current, hover = t.image_id == self._current, t.image_id == self._hover
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.FILL if hover else theme.CARD))
        p.drawRoundedRect(cell, ROUND, ROUND)
        area = QRectF(cell.left() + 4, cell.top() + 4, cell.width() - 8, cell.height() - CAPTION_H - 6)
        r = ROUND - 4.0
        p.setBrush(QColor(theme.BLACK))
        p.drawRoundedRect(area, r, r)
        pm = self._pixmap(t, int(area.width()), int(area.height()))
        photo = QRectF(area)
        if not pm.isNull():
            size = pm.deviceIndependentSize()
            s = min(area.width() / size.width(), area.height() / size.height())
            photo = QRectF(0, 0, size.width() * s, size.height() * s)
            photo.moveCenter(area.center())
            shape = QPainterPath()
            shape.addRoundedRect(photo, r, r)
            p.save()
            p.setClipPath(shape, Qt.ClipOperation.IntersectClip)
            p.drawPixmap(photo, pm, QRectF(pm.rect()))
            p.restore()
        else:
            f = QFont(base)
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(theme.TEXT4))
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, "미리 보기 없음")
        paint_eye_badge(p, t.row["laterality"], photo.left() + 5, photo.top() + 5, px=12 if self._cell_w > 160 else 10)
        f = QFont(base)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT if current else theme.TEXT2))
        cap = QRectF(cell.left() + 8, area.bottom() + 1, cell.width() - 16, CAPTION_H)
        p.drawText(cap, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(caption(t.row), Qt.TextElideMode.ElideRight, int(cap.width())))
        if current:                                        # the photo selected: framed in the accent
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.ACCENT), 3))
            p.drawRoundedRect(cell.adjusted(1.5, 1.5, -1.5, -1.5), ROUND - 1.5, ROUND - 1.5)

    # -- mouse and keys ------------------------------------------------------------------------------
    def _tile_at(self, pos) -> _Tile | None:
        y = pos.y() + self.verticalScrollBar().value()
        for t in self._tiles[bisect_left(self._bottoms, y):]:
            if t.rect.top() > y:
                break
            if t.rect.contains(pos.x(), y):
                return t
        return None

    def mousePressEvent(self, e) -> None:
        t = self._tile_at(e.position().toPoint())
        if e.button() == Qt.MouseButton.LeftButton and t is not None:
            self.set_current(t.image_id, scroll=False)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        t = self._tile_at(e.position().toPoint())
        if e.button() == Qt.MouseButton.LeftButton and t is not None:
            self.set_current(t.image_id, scroll=False)
            self.activated.emit(t.ref, t.image_id)
            return
        super().mouseDoubleClickEvent(e)

    def mouseMoveEvent(self, e) -> None:
        t = self._tile_at(e.position().toPoint())
        hover = t.image_id if t is not None else None
        if hover != self._hover:
            self._hover = hover
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if t is not None else Qt.CursorShape.ArrowCursor)
            self.viewport().update()
        super().mouseMoveEvent(e)

    def viewportEvent(self, e) -> bool:
        if e.type() == QEvent.Type.Leave and self._hover is not None:
            self._hover = None
            self.viewport().update()
        return super().viewportEvent(e)

    def eventFilter(self, obj, e) -> bool:
        if (obj is self.viewport() and e.type() == QEvent.Type.Wheel
                and e.modifiers() & Qt.KeyboardModifier.ControlModifier):   # Ctrl+wheel: larger / smaller
            self._zoom += e.angleDelta().y()
            if abs(self._zoom) >= 120:
                self.sizeStep.emit(1 if self._zoom > 0 else -1)
                self._zoom = 0
            e.accept()
            return True
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e) -> None:
        key = e.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            t = self._tile_of(self._current)
            if t is not None:
                self.activated.emit(t.ref, t.image_id)
            e.accept()
            return
        ids = [t.image_id for t in self._tiles]
        if not ids or key not in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
                                  Qt.Key.Key_Home, Qt.Key.Key_End):
            super().keyPressEvent(e)
            return
        e.accept()
        k = ids.index(self._current) if self._current in ids else -1
        if k < 0:                                          # nothing selected yet: the first photo
            self.set_current(ids[0])
            return
        if key == Qt.Key.Key_Home:
            k = 0
        elif key == Qt.Key.Key_End:
            k = len(ids) - 1
        elif key == Qt.Key.Key_Left:
            k = max(0, k - 1)
        elif key == Qt.Key.Key_Right:
            k = min(len(ids) - 1, k + 1)
        else:                                              # the row above / below: the photo nearest in x
            here = self._tiles[k].rect
            rows = sorted({t.rect.top() for t in self._tiles})
            i = rows.index(here.top()) + (1 if key == Qt.Key.Key_Down else -1)
            if 0 <= i < len(rows):
                y = rows[i]
                k = min((j for j, t in enumerate(self._tiles) if t.rect.top() == y),
                        key=lambda j: abs(self._tiles[j].rect.center().x() - here.center().x()))
        self.set_current(ids[k])


class AllPhotosWindow(QDialog):
    """전체 보기: the photos of the patients chosen in the patient list (a window of its own)."""

    photoOpened = Signal(object, int)      # (patient ref, image id): open it large in the main window

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.setObjectName("allPhotosWindow")
        self.setWindowTitle("전체 보기")
        self.setWindowFlags(Qt.WindowType.Window)       # the usual title bar: minimise · maximise · close
        self.setModal(False)
        self.setSizeGripEnabled(True)
        self.db = db
        self._refs: list = []
        self._placed = False
        self._size = DEFAULT_SIZE

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel("전체 보기")
        title.setObjectName("pageTitle")
        head.addWidget(title)
        self.lbl_count = QLabel("")
        self.lbl_count.setObjectName("caption")
        head.addWidget(self.lbl_count)
        head.addStretch(1)
        lab = QLabel("크기")
        lab.setObjectName("searchKey")
        head.addWidget(lab)
        self.size_buttons = {k: segment(label, f"사진 크기: {label} (Ctrl+휠)") for k, label, _w in SIZES}
        self.size_seg = Segmented(list(self.size_buttons.values()), on_card=False)
        self.size_seg.setFixedWidth(210)
        self.size_buttons[self._size].setChecked(True)
        for k, b in self.size_buttons.items():
            b.toggled.connect(lambda on, k=k: on and self.set_size(k))
        head.addWidget(self.size_seg)
        self.btn_close = QPushButton("닫기")
        self.btn_close.setToolTip("전체 보기 창을 닫습니다 (Esc) — 다시 열기: 환자 목록의 [전체 보기]")
        self.btn_close.clicked.connect(self.hide)
        head.addWidget(self.btn_close)
        root.addLayout(head)
        self.sheet = PhotoSheet()
        self.sheet.activated.connect(self.photoOpened.emit)
        self.sheet.sizeStep.connect(self._step_size)
        root.addWidget(self.sheet, 1)
        hint = QLabel("사진 두 번 누르기 / Enter: 주 화면에 크게 · ← → ↑ ↓: 사진 옮겨 가기 · Ctrl+휠: 크기 · Esc: 닫기")
        hint.setObjectName("caption")
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        root.addWidget(hint)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
            b.setDefault(False)
        self.resize(1280, 800)

    # -- the patients -----------------------------------------------------------------------------------
    def set_patients(self, refs) -> None:
        """Show the photos of ``refs`` (patients.id / UNASSIGNED, in the patient list's order). The same
        patients again: the sheet stays where it was (its scroll and the photo selected)."""
        refs = list(dict.fromkeys(refs))
        same = refs == self._refs
        self._refs = refs
        bar = self.sheet.verticalScrollBar()
        at = bar.value() if same else 0
        self.reload()
        bar.setValue(at)

    def reload(self) -> None:
        """Read the patients' photos again (a photo came in, one was deleted, a patient went …)."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            groups = patient_groups(self.db, self._refs)
        finally:
            QApplication.restoreOverrideCursor()
        self._refs = [g.ref for g in groups]
        self.sheet.set_groups(groups)
        n = sum(len(g.rows) for g in groups)
        self.lbl_count.setText(f"{len(groups)}명 · 사진 {n}장")
        first = groups[0].name if groups else ""
        self.setWindowTitle("전체 보기" + (f" — {first}" + (f" 외 {len(groups) - 1}명" if len(groups) > 1 else "")
                                          if groups else ""))

    def refs(self) -> list:
        return list(self._refs)

    # -- size --------------------------------------------------------------------------------------------
    def set_size(self, key: str) -> None:
        """작게 · 보통 · 크게 (``SIZES``)."""
        widths = {k: w for k, _l, w in SIZES}
        if key not in widths:
            return
        self._size = key
        if not self.size_buttons[key].isChecked():
            self.size_buttons[key].setChecked(True)      # (its toggled comes back here: nothing more to do)
        self.sheet.set_cell_width(widths[key])

    def size_key(self) -> str:
        return self._size

    def _step_size(self, step: int) -> None:
        keys = [k for k, _l, _w in SIZES]
        i = max(0, min(len(keys) - 1, keys.index(self._size) + step))
        self.set_size(keys[i])

    # -- the window ------------------------------------------------------------------------------------
    def place_over(self, window: QWidget) -> None:
        """The first time: centred over the main window, as large as fits on its screen."""
        if self._placed:
            return
        self._placed = True
        screen = (window.screen() or QApplication.primaryScreen()).availableGeometry()
        w, h = min(1400, screen.width() - 40), min(900, screen.height() - 60)
        self.resize(w, h)
        centre = window.frameGeometry().center() if window.isVisible() else screen.center()
        x = min(max(screen.left(), centre.x() - w // 2), screen.right() - w)
        y = min(max(screen.top(), centre.y() - h // 2), screen.bottom() - h)
        self.move(x, y)
