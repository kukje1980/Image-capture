"""질환 샘플 창 위쪽의 질환 줄: one tile per disease (its first sample photo and its name), left to right.

Resting the mouse on a disease with more than one photo drops its photos down under it (a list that
closes again once the mouse has left both); a click on a tile picks the disease (its first photo), a
click on a dropped photo picks that photo.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .. import imaging
from . import theme
from .image_view import to_qimage

TILE = QSize(88, 66)           # a disease's photo in the row (0.13.78: smaller — the photos below have the room)
DROP = QSize(132, 99)          # a photo in the list dropped under it


class _Thumbs:
    """Small copies of the sample photos, made once."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, int], QPixmap] = {}

    def get(self, path: Path, size: QSize) -> QPixmap:
        key = (str(path), size.width())
        pm = self._cache.get(key)
        if pm is None:
            try:
                pm = QPixmap.fromImage(to_qimage(imaging.load_reduced(path, 2 * size.width())))
                pm = pm.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                               Qt.TransformationMode.SmoothTransformation)
                x, y = (pm.width() - size.width()) // 2, (pm.height() - size.height()) // 2
                pm = pm.copy(x, y, size.width(), size.height())
            except Exception:                   # (an unreadable file: an empty place)
                pm = QPixmap(size)
                pm.fill(Qt.GlobalColor.black)
            self._cache[key] = pm
        return pm

    def forget(self) -> None:
        self._cache.clear()


class _Tile(QFrame):
    """One disease: its photo, its name and how many photos it has."""

    def __init__(self, bar: "DiseaseBar", name: str, paths: list[Path]):
        super().__init__()
        self.bar, self.name, self.paths = bar, name, paths
        self.setObjectName("diseaseTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(TILE.width() + 10)
        v = QVBoxLayout(self)
        v.setContentsMargins(5, 5, 5, 3)
        v.setSpacing(2)
        self.pic = QLabel()
        self.pic.setFixedSize(TILE)
        if paths:
            self.pic.setPixmap(bar.thumbs.get(paths[0], TILE))
        else:
            self.pic.setText("사진 없음")
            self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.pic.setStyleSheet(f"background: {theme.BLACK}; color: {theme.TEXT4}; font-size: 11px;")
        v.addWidget(self.pic)
        more = f" <span style='color:{theme.YELLOW}'>{len(paths)}</span>" if len(paths) > 1 else ""
        self.lbl = QLabel(f"<span style='color:{theme.TEXT}'>{name}</span>{more}")
        self.lbl.setTextFormat(Qt.TextFormat.RichText)
        self.lbl.setWordWrap(True)
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
        self.lbl.setFixedHeight(30)                                   # (two lines)
        v.addWidget(self.lbl)
        self.setToolTip(f"{name} — 샘플 {len(paths)}장" + (" (마우스를 대면 사진들이 아래로 나옵니다)" if len(paths) > 1 else ""))
        self.set_current(False)

    def set_current(self, on: bool) -> None:
        self.current = on
        line = theme.ACCENT if on else "transparent"
        back = theme.FILL if on else theme.CARD
        self.setStyleSheet(f"QFrame#diseaseTile {{ background: {back}; border: 2px solid {line}; border-radius: 8px; }}")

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
        pic.setPixmap(bar.thumbs.get(path, DROP))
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
        self.inner = QWidget()
        self.row = QHBoxLayout(self.inner)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(6)
        self.row.addStretch(1)
        self.scroll.setWidget(self.inner)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.scroll, 1)
        self.scroll.setFixedHeight(TILE.height() + 48 + 12)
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
        self.set_current(current, sample)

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
        return super().event(e)
