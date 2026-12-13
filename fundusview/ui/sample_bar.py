"""질환 샘플 창 위쪽의 질환 줄: one tile per disease (its first sample photo and its name), left to right.

Resting the mouse on a disease with more than one photo drops its photos down under it (a list that
closes again once the mouse has left both); a click on a tile picks the disease (its first photo), a
click on a dropped photo picks that photo.

The tiles share the row's width (0.13.69): as large as ``TILE`` on a wide window, smaller on a laptop's
screen so that every disease is in sight (14 on a window 1280 wide) — only below ``TILE_MIN`` does the row
scroll (the wheel moves it then). A name takes the tile's width on at most two lines: a word wider than the
tile is broken where it reads well (고혈압 | 망막병증), and only a name that will not go in two lines at 12 px
is set at 11 px. The small copies of the photos are made for the screen's pixels (sharp at 125 · 150 %).
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QFont, QFontMetrics, QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .. import imaging
from . import theme
from .image_view import to_qimage

TILE = QSize(112, 84)          # a disease's photo in the row, at its largest (a wide window)
TILE_MIN = QSize(64, 48)       # … at its smallest: past that the row scrolls (0.13.69)
DROP = QSize(132, 99)          # a photo in the list dropped under it
GAP = 4                        # between two tiles
BORDER = 2                     # a tile's frame (blue on the chosen disease)
NAME_PX = (12, 11)             # a tile's name: 12 px, 11 px when 12 needs more than two lines
NAME_LINES = 3                 # the most lines a name takes (the rest is in its tooltip)
# a word of a name too wide for the tile is broken before one of these where both parts fit (고혈압|망막병증)
BREAK_BEFORE = ("망막", "황반", "맥락", "유두", "시신경", "병증", "변성", "폐쇄", "부종")
ZWSP = "\u200b"                # (a place to break a line, unseen)
SOURCE_SIDE = 320              # the photo as read once, for its small copies (DROP at 2× and more)
_DPR_CHANGE = getattr(QEvent.Type, "DevicePixelRatioChange", None)      # (Qt 6.6+)


class _Thumbs:
    """Small copies of the sample photos: each photo read once, its copies made for the screen's pixels."""

    def __init__(self) -> None:
        self._source: dict[str, QImage | None] = {}
        self._cache: dict[tuple[str, int, int, float], QPixmap] = {}

    def _read(self, path: Path) -> QImage | None:
        key = str(path)
        if key not in self._source:
            try:
                self._source[key] = to_qimage(imaging.load_reduced(path, SOURCE_SIDE))
            except Exception:                   # (an unreadable file: an empty place)
                self._source[key] = None
        return self._source[key]

    def get(self, path: Path, size: QSize, dpr: float = 1.0) -> QPixmap:
        """The photo filling ``size`` (its middle, cut to the size's shape), sharp at ``dpr``."""
        dpr = max(1.0, round(float(dpr), 2))
        key = (str(path), size.width(), size.height(), dpr)
        pm = self._cache.get(key)
        if pm is None:
            w, h = max(1, round(size.width() * dpr)), max(1, round(size.height() * dpr))
            img = self._read(path)
            if img is None or img.isNull():
                pm = QPixmap(w, h)
                pm.fill(Qt.GlobalColor.black)
            else:
                img = img.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                 Qt.TransformationMode.SmoothTransformation)
                pm = QPixmap.fromImage(img.copy((img.width() - w) // 2, (img.height() - h) // 2, w, h))
            pm.setDevicePixelRatio(dpr)
            self._cache[key] = pm
        return pm

    def keep_only(self, *sizes: QSize) -> None:
        """Forget the copies of other sizes (the tiles were made smaller or larger)."""
        keep = {(s.width(), s.height()) for s in sizes}
        self._cache = {k: v for k, v in self._cache.items() if (k[1], k[2]) in keep}

    def forget(self) -> None:
        self._source.clear()
        self._cache.clear()


def _name_metrics(px: int) -> QFontMetrics:
    """The tiles' name as the label sets it: the program's font, ``px``, semibold."""
    f = QFont(QGuiApplication.font())
    f.setPixelSize(px)
    f.setWeight(QFont.Weight.DemiBold)
    return QFontMetrics(f)


def _line_h(fm: QFontMetrics, text: str = "가") -> int:
    """A line of ``text`` as Qt sets it: as tall as the tallest font its letters are drawn in (the Korean
    letters may come from a font taller than the program's own)."""
    one = fm.boundingRect(QRect(0, 0, 100_000, 1_000), int(Qt.AlignmentFlag.AlignLeft), text or "가").height()
    return max(1, fm.lineSpacing(), fm.height(), one)


def _break_word(word: str, fm: QFontMetrics, width: int, tail: str = "") -> str:
    """A word too wide for a line, with a place to break it: where both parts fit, before a part of its own
    (BREAK_BEFORE) if it can, else the most even; a word too long for two lines, between any two letters.
    (Qt breaks Korean at spaces only: 고혈압망막병증 would be cut.) ``tail``: what follows the word on its line."""
    best = None
    for i in range(1, len(word)):
        a, b = word[:i], word[i:]
        wa, wb = fm.horizontalAdvance(a), fm.horizontalAdvance(b + tail)
        key = (max(wa, wb) > width, not b.startswith(BREAK_BEFORE), max(wa, wb))
        if best is None or key < best[0]:
            best = (key, i)
    if best is None:
        return word
    if best[0][0]:
        return ZWSP.join(word)
    return word[:best[1]] + ZWSP + word[best[1]:]


def fit_name(name: str, count: int, width: int) -> tuple[int, str, int]:
    """A tile's name in ``width``: (its size in px, the name with its places to break, its lines). 12 px on at
    most two lines where it goes (a long word broken), else 11 px; a name that goes in neither takes up to
    NAME_LINES lines at 11 px."""
    tail = f" {count}" if count > 1 else ""
    flags = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignHCenter)
    width = max(1, width)
    got = None
    for px in NAME_PX:
        fm = _name_metrics(px)
        words = name.split(" ")
        for split in (False, True):
            text = name
            if split:
                text = " ".join(_break_word(w, fm, width, tail if k == len(words) - 1 else "")
                                if fm.horizontalAdvance(w) > width else w for k, w in enumerate(words))
            r = fm.boundingRect(QRect(0, 0, width, 10_000), flags, text + tail)
            lines = max(1, round(r.height() / _line_h(fm, name)))
            got = (px, text, min(lines, NAME_LINES))
            if r.width() <= width and lines <= 2:
                return got
            if text == name and all(fm.horizontalAdvance(w) <= width for w in words):
                break                         # (no word to break: three lines at this size)
    return got


class _Tile(QFrame):
    """One disease: its photo, its name and how many photos it has."""

    def __init__(self, bar: "DiseaseBar", name: str, paths: list[Path]):
        super().__init__()
        self.bar, self.name, self.paths = bar, name, paths
        self.setObjectName("diseaseTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.v = QVBoxLayout(self)
        self.v.setSpacing(3)
        self.pic = QLabel()
        if not paths:
            self.pic.setText("사진 없음")
            self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.pic.setStyleSheet(f"background: {theme.BLACK}; color: {theme.TEXT4}; font-size: 11px;")
        self.v.addWidget(self.pic, 0, Qt.AlignmentFlag.AlignHCenter)
        self.lbl = QLabel()
        self.lbl.setTextFormat(Qt.TextFormat.RichText)
        self.lbl.setWordWrap(True)
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.v.addWidget(self.lbl, 0, Qt.AlignmentFlag.AlignHCenter)
        self.setToolTip(f"{name} — 샘플 {len(paths)}장" + (" (마우스를 대면 사진들이 아래로 나옵니다)" if len(paths) > 1 else ""))
        self.photo, self.dpr, self.name_px, self.name_text = QSize(), 0.0, 0, None    # (DiseaseBar.fit sizes it)
        self.set_name(NAME_PX[0], name)
        self.set_current(False)

    def set_name(self, px: int, text: str) -> None:
        """The name at ``px``, as ``text`` (the name with its places to break: fit_name)."""
        if (px, text) == (self.name_px, self.name_text):
            return
        if px != self.name_px:
            self.lbl.setStyleSheet(f"font-size: {px}px; font-weight: 600;")     # (read from across the room)
        self.name_px, self.name_text = px, text
        more = f" <span style='color:{theme.YELLOW}'>{len(self.paths)}</span>" if len(self.paths) > 1 else ""
        self.lbl.setText(f"<span style='color:{theme.TEXT}'>{text}</span>{more}")

    def set_size(self, photo: QSize, pad: int, name_h: int, dpr: float = 1.0) -> None:
        """The photo ``photo`` large (made for ``dpr``) with ``pad`` around it, the name under it ``name_h``
        high in the tile's whole width (0.13.69)."""
        self.v.setContentsMargins(0, pad, 0, 4)
        self.setFixedWidth(photo.width() + 2 * (pad + BORDER))
        if (photo, dpr) != (self.photo, self.dpr):
            self.photo, self.dpr = photo, dpr
            self.pic.setFixedSize(photo)
            if self.paths:
                self.pic.setPixmap(self.bar.thumbs.get(self.paths[0], photo, dpr))
        self.lbl.setFixedSize(photo.width() + 2 * pad - 2, name_h)

    def set_current(self, on: bool) -> None:
        self.current = on
        line = theme.ACCENT if on else "transparent"
        back = theme.FILL if on else theme.CARD
        self.setStyleSheet(f"QFrame#diseaseTile {{ background: {back}; border: {BORDER}px solid {line}; border-radius: 8px; }}")

    def enterEvent(self, e) -> None:
        self.bar._hover(self)
        super().enterEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.bar.hide_drop()
            self.bar.diseasePicked.emit(self.name)
        super().mouseReleaseEvent(e)


class _DropPhoto(QFrame):
    """A photo in the list dropped under a disease."""

    def __init__(self, bar: "DiseaseBar", name: str, path: Path, k: int, n: int, note: str, current: bool):
        super().__init__()
        self.bar, self.name, self.path = bar, name, path
        self.setObjectName("dropPhoto")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        h = QHBoxLayout(self)
        h.setContentsMargins(4, 4, 8, 4)
        h.setSpacing(8)
        pic = QLabel()
        pic.setFixedSize(DROP)
        pic.setPixmap(bar.thumbs.get(path, DROP, bar.devicePixelRatioF()))
        h.addWidget(pic)
        lbl = QLabel(f"<b>{k} / {n}</b><br><span style='color:{theme.TEXT2}'>{note}</span>")
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setWordWrap(True)
        lbl.setFixedWidth(150)
        lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        lbl.setStyleSheet("font-size: 12px;")
        h.addWidget(lbl)
        line = theme.ACCENT if current else "transparent"
        self.setStyleSheet(f"QFrame#dropPhoto {{ border: 2px solid {line}; border-radius: 6px; }}"
                           f"QFrame#dropPhoto:hover {{ background: {theme.FILL}; }}")

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.bar.hide_drop()
            self.bar.samplePicked.emit(self.name, str(self.path))
        super().mouseReleaseEvent(e)


class DiseaseBar(QWidget):
    diseasePicked = Signal(str)
    samplePicked = Signal(str, str)          # disease, the photo's path

    def __init__(self, note=lambda p: "", parent=None):
        super().__init__(parent)
        self.setObjectName("diseaseBar")
        self.thumbs = _Thumbs()
        self._note = note
        self._tiles: list[_Tile] = []
        self._current: str | None = None
        self._sample: Path | None = None
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().installEventFilter(self)        # (the wheel moves a row too long for the window)
        self.inner = QWidget()
        self.row = QHBoxLayout(self.inner)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(GAP)
        self.row.addStretch(1)
        self.scroll.setWidget(self.inner)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.scroll, 1)
        self.scroll.setFixedHeight(TILE.height() + 56 + 12)
        self.fits = True                                         # every disease in sight (no scrolling)
        self._fit_at: tuple | None = None
        self._fit_soon = QTimer(self)                            # (once a resize has settled)
        self._fit_soon.setSingleShot(True)
        self._fit_soon.setInterval(0)
        self._fit_soon.timeout.connect(self.fit)
        self.drop: QFrame | None = None
        self._drop_tile: _Tile | None = None
        self._watch = QTimer(self)
        self._watch.setInterval(120)
        self._watch.timeout.connect(self._check_mouse)

    # -- the tiles ----------------------------------------------------------------------------------
    def set_diseases(self, items: list[tuple[str, list[Path]]], current: str | None, sample: Path | None = None) -> None:
        self.hide_drop()
        for t in self._tiles:
            self.row.removeWidget(t)
            t.deleteLater()
        self._tiles = [_Tile(self, name, paths) for name, paths in items]
        for i, t in enumerate(self._tiles):
            self.row.insertWidget(i, t)
        self._fit_at = None
        self.fit()
        self.set_current(current, sample)

    # -- the tiles' size: as large as the row's width lets every disease be in sight (0.13.69) ----------
    def tile_size(self, width: int | None = None) -> tuple[QSize, int]:
        """The photo of a tile and the space around it, for a row ``width`` wide (the bar's own width)."""
        n = len(self._tiles)
        width = self.scroll.width() if width is None else width
        each = (width - GAP * (n - 1)) // n if n else TILE.width()
        pad = 6 if each - 2 * (6 + BORDER) >= 96 else 4
        w = max(TILE_MIN.width(), min(TILE.width(), each - 2 * (pad + BORDER)))
        return QSize(w, round(w * TILE.height() / TILE.width())), pad

    def fit(self) -> None:
        """Size the tiles to the row's width: every disease in sight where it can be (TILE_MIN at least)."""
        if not self._tiles:
            return
        width = self.scroll.width()
        dpr = self.devicePixelRatioF()
        at = (width, len(self._tiles), dpr)
        if at == self._fit_at:
            return
        self._fit_at = at
        photo, pad = self.tile_size(width)
        names = [fit_name(t.name, len(t.paths), photo.width() + 2 * pad - 2) for t in self._tiles]
        name_h = max(max(2, lines) * _line_h(_name_metrics(px), t.name) + 2
                     for t, (px, _, lines) in zip(self._tiles, names))
        self.inner.setUpdatesEnabled(False)
        try:
            for t, (px, text, _) in zip(self._tiles, names):
                t.set_name(px, text)
                t.set_size(photo, pad, name_h, dpr)
        finally:
            self.inner.setUpdatesEnabled(True)
        self.thumbs.keep_only(photo, DROP)
        n = len(self._tiles)
        row_w = n * (photo.width() + 2 * (pad + BORDER)) + GAP * (n - 1)
        self.fits = row_w <= width
        tile_h = self._tiles[0].sizeHint().height()
        bar = 0 if self.fits else self.scroll.horizontalScrollBar().sizeHint().height()
        self.scroll.setFixedHeight(tile_h + bar + 2)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if e.size().width() != e.oldSize().width():
            self._fit_soon.start()

    def eventFilter(self, obj, e) -> bool:
        if obj is self.scroll.viewport() and e.type() == QEvent.Type.Wheel and not self.fits:
            d = e.angleDelta()
            step = d.y() if abs(d.y()) > abs(d.x()) else d.x()
            hbar = self.scroll.horizontalScrollBar()
            hbar.setValue(hbar.value() - step)
            return True
        return super().eventFilter(obj, e)

    def tiles(self) -> list[_Tile]:
        return list(self._tiles)

    def set_current(self, name: str | None, sample: Path | None = None) -> None:
        self._current, self._sample = name, sample
        for t in self._tiles:
            t.set_current(t.name == name)
            if t.name == name:
                self.scroll.ensureWidgetVisible(t, 8, 0)

    def forget_thumbs(self) -> None:
        self.thumbs.forget()

    # -- the photos dropped under a disease -----------------------------------------------------------
    def _hover(self, tile: _Tile) -> None:
        if self._drop_tile is tile and self.drop is not None:
            return
        self.hide_drop()
        if len(tile.paths) > 1:
            self.show_drop(tile)

    def show_drop(self, tile: _Tile) -> None:
        win = self.window()
        drop = QFrame(win)
        drop.setObjectName("diseaseDrop")
        drop.setStyleSheet(f"QFrame#diseaseDrop {{ background: {theme.CARD}; border: 1px solid {theme.FILL2}; "
                           "border-radius: 8px; }")
        v = QVBoxLayout(drop)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(4)
        n = len(tile.paths)
        for k, p in enumerate(tile.paths, 1):
            note = self._note(p) or ""
            v.addWidget(_DropPhoto(self, tile.name, p, k, n, note, tile.name == self._current and p == self._sample))
        drop.adjustSize()
        at = tile.mapTo(win, QPoint(0, tile.height() + 2))
        x = max(4, min(at.x(), win.width() - drop.width() - 4))
        drop.setGeometry(x, at.y(), drop.width(), min(drop.height(), win.height() - at.y() - 4))
        drop.show()
        drop.raise_()
        self.drop, self._drop_tile = drop, tile
        self._watch.start()

    def hide_drop(self) -> None:
        self._watch.stop()
        if self.drop is not None:
            self.drop.hide()
            self.drop.deleteLater()
        self.drop, self._drop_tile = None, None

    def _check_mouse(self) -> None:
        """Close the dropped list once the mouse is on neither it nor its disease."""
        if self.drop is None or self._drop_tile is None:
            return self.hide_drop()
        at = QCursor.pos()
        tile = self._drop_tile
        on_tile = QRect(tile.mapToGlobal(QPoint(0, 0)), tile.size()).adjusted(0, 0, 0, 6).contains(at)
        on_drop = QRect(self.drop.mapToGlobal(QPoint(0, 0)), self.drop.size()).contains(at)
        if not (on_tile or on_drop):
            self.hide_drop()

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.Hide:
            self.hide_drop()
        elif e.type() == _DPR_CHANGE:             # (the window moved to a screen of other scaling)
            self._fit_soon.start()
        return super().event(e)
