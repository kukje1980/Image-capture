"""Multi-image view (VK-2 "Multiple Images": 1 / 2 / 4 / 6 / 9 / 16 on screen) — the page of both
Simple and Multi.

Simple: two cells, the patient's newest OD (left) and OS (right) photo — a click on the photo
list puts a photo in its eye's place, and ◀ ▶ at the sides of a cell (``EdgeNav``; ← / →) step
through that eye's photos. Multi: the cells show the photos picked in the photo list (plain
click, in pick order) and the layout follows the number picked — or, with nothing picked,
consecutive photos of the current patient starting at the shown one (down-scaled for speed).
Click a cell to select it: the info panel, the other views and the image-processing toolbar
follow, and the processing applies to that photo only (화면 맞춤 · 배율 · 회전 too, 0.13.90). Double-click
opens it large (Detail) on Simple, and goes to Simple on Multi.
Each cell can be zoomed (wheel) and panned (drag) on its own. A right click selects the cell and
opens its menu, with the main window's entries (3D · Montage · Glaucoma …) first (``menuRequested``),
then 시신경유두 · 황반: the place clicked becomes that photo's disc / macula (``marked``).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout,
                               QWidget)

from . import theme
from .edge_nav import EdgeNav
from .image_view import ImageView
from .widgets import RoundCorners

LAYOUTS = {1: (1, 1), 2: (1, 2), 3: (1, 3), 4: (2, 2), 6: (2, 3), 9: (3, 3), 16: (4, 4)}
HEAD_MARGIN = 8                 # the cell's title: this far from the photo pane's top-left corner
HEAD_BG = "rgba(0, 0, 0, 150)"  # … on a dark see-through pill, readable on the retina too


class _Cell(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.Box)
        self.setLineWidth(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)
        self.view = ImageView()
        self.view.click_loupe = True        # not zoomed yet: the left button held shows the loupe
        self.view.round.hide()              # (the cell is round, its frame and photo together)
        self.nav = EdgeNav(self.view)       # ◀ ▶ at its sides (Simple; nowhere to go until told)
        # the cell's title (number · OD/OS · date · kind): on the photo, in its top-left corner — no bar of
        # its own above it, so the photo has the cell's whole height (set_head). Clicks, the wheel and drags
        # go through it to the photo.
        self.label = QLabel(self.view)      # (over the viewport, not in it: a scrolled photo takes the
                                            # viewport's own children along)
        self.label.setObjectName("cellHead")
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.label.setStyleSheet(f"QLabel#cellHead {{ background: {HEAD_BG}; color: {theme.TEXT}; border: none; "
                                 "border-radius: 6px; padding: 2px 7px; font-size: 12px; }")
        self.label.hide()
        # (the photo the processing toolbar works on: framed in blue — select)
        lay.addWidget(self.view, 1)
        self.image_id: int | None = None
        self.round = RoundCorners(self, width=1)   # the cell's corners are round, and so is its frame (0.13.75: 1 px)
        self.select(False)

    def set_head(self, html: str) -> None:
        """The title on the photo's top-left corner ('' : none)."""
        lab = self.label
        lab.setText(html)
        lab.adjustSize()
        lab.move(HEAD_MARGIN, HEAD_MARGIN)
        lab.setVisible(bool(html))
        lab.raise_()

    def select(self, on: bool) -> None:
        """The cell whose photo the processing toolbar works on (the one clicked last): framed in blue."""
        on = bool(on)
        if getattr(self, "selected", None) is on:
            return                          # (as it is: a style sheet set again is polished again, 0.5 ms a cell)
        self.selected = on
        self.setStyleSheet("QFrame { border: 1px solid %s; }" % (theme.ACCENT if on else theme.CARD))
        self.round.set_border(theme.ACCENT if on else theme.CARD)


class MultiView(QWidget):
    selected = Signal(int)
    opened = Signal(int)
    layoutChanged = Signal(int)
    stepped = Signal(int, int)          # (the photo of a cell, -1 / +1): ◀ ▶ at its sides · ← / →
    menuRequested = Signal(int, object)  # (the photo of a cell, its right-click QMenu to put entries in)
    # the menu's 시신경유두 · 황반 on a cell: (its photo, "disc" / "fovea", x, y as fractions of the photo —
    # the cell shows it reduced, so not in the photo's own pixels)
    marked = Signal(int, str, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.topbar = QWidget()
        top = QHBoxLayout(self.topbar)
        top.setContentsMargins(4, 4, 4, 0)
        top.addWidget(QLabel("화면 분할"))
        self.combo = QComboBox()
        for n in LAYOUTS:
            self.combo.addItem(f"{n}장", n)
        self.combo.setCurrentIndex(2)
        self.combo.currentIndexChanged.connect(lambda _: self.layoutChanged.emit(self.count))
        top.addWidget(self.combo)
        self.mode_text = ""                  # '고른 사진 3장' — shown in the combo's tooltip
        self._tip()
        self.grid = QGridLayout()
        self.grid.setSpacing(3)
        # nothing picked any more: what to do, where the cells were
        self.empty = QLabel("")
        self.empty.setObjectName("multiEmpty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet(f"color:{theme.TEXT3}; font-size:15px; padding:24px")
        self.empty.hide()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.topbar)
        lay.addLayout(self.grid, 1)
        lay.addWidget(self.empty, 1)
        self.cells: list[_Cell] = []
        self.hover_loupe = False             # the loupe under the mouse over a whole photo (set_hover_loupe)

    @property
    def count(self) -> int:
        return int(self.combo.currentData())

    def set_count(self, n: int, quiet: bool = False) -> None:
        """``quiet``: no ``layoutChanged`` (the caller fills the cells itself)."""
        i = self.combo.findData(n)
        if i < 0:
            return
        was = self.combo.blockSignals(quiet or self.combo.signalsBlocked())
        try:
            self.combo.setCurrentIndex(i)
        finally:
            self.combo.blockSignals(was)

    @staticmethod
    def fit(n: int) -> int:
        """The smallest layout that holds ``n`` photos (3 → 4 · 5 → 6 · 7 → 9 …, at most 16)."""
        return next((k for k in LAYOUTS if k >= n), max(LAYOUTS))

    def populate(self, items, current_id: int | None, empty: str = "") -> None:
        """``items`` = list of ``(image_id, label, rgb)`` (already processed). With no items and
        an ``empty`` text, that text is shown instead of the cells."""
        hint = not items and bool(empty)
        self.empty.setText(empty if hint else "")
        self.empty.setVisible(hint)
        rows, cols = LAYOUTS[self.count]
        while len(self.cells) < rows * cols:
            cell = _Cell()
            cell.view.hover_loupe = self.hover_loupe
            cell.view.clicked.connect(lambda c=cell: self._select(c))
            cell.view.activated.connect(lambda c=cell: c.image_id is not None and self.opened.emit(c.image_id))
            # (a cell out of the layout keeps its last photo: ← → there — the keyboard left in it — went on from
            #  that photo, not on screen, 극한 테스트)
            cell.nav.stepped.connect(lambda d, c=cell: c.image_id is not None and c.isVisible()
                                     and self.stepped.emit(c.image_id, d))
            cell.view.menuOpening.connect(lambda m, c=cell: self._menu(c, m))
            cell.view.mark_menu = True
            cell.view.discPicked.connect(lambda x, y, c=cell: self._mark(c, "disc", x, y))
            cell.view.foveaPicked.connect(lambda x, y, c=cell: self._mark(c, "fovea", x, y))
            self.cells.append(cell)
        for cell in self.cells:
            self.grid.removeWidget(cell)
            cell.hide()
        for i in range(rows * cols):
            cell = self.cells[i]
            self.grid.addWidget(cell, i // cols, i % cols)
            cell.setVisible(not hint)
            if i < len(items):
                iid, label, rgb = items[i]
                # the same photo in the same cell (another cell changed): its zoom and place stay
                same = (cell.image_id == iid and cell.view._rgb is not None
                        and cell.view._rgb.shape == rgb.shape)
                cell.image_id = iid
                cell.set_head(label)
                cell.view.set_rgb(rgb, keep_view=same)
                cell.select(iid == current_id)
            else:
                cell.image_id = None
                cell.set_head("")
                cell.view.set_rgb(None)
                cell.select(False)
                cell.nav.set_available(False, False)
        self._keep_focus_in_sight(rows * cols)
        for r in range(4):
            self.grid.setRowStretch(r, 1 if r < rows else 0)
        for c in range(4):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)

    def _keep_focus_in_sight(self, shown: int) -> None:
        """The keyboard was in a cell the layout has no room for now (fewer photos, or the page shown again
        with Qt giving the focus back to the cell it had): it goes to the selected cell (else the first one,
        else this view) — the arrow keys work on a photo on screen."""
        fw = QApplication.focusWidget()
        gone = next((c for c in self.cells[shown:] if fw is not None and (fw is c or c.isAncestorOf(fw))), None)
        if gone is None:
            return
        live = [c for c in self.cells[:shown] if c.isVisible() and c.image_id is not None]
        to = next((c for c in live if c.selected), live[0] if live else None)
        (to.view if to is not None else self).setFocus(Qt.FocusReason.OtherFocusReason)

    def take_topbar(self) -> QWidget:
        """The 화면 분할 row, out of this view — the main window shows it in its own top row,
        next to the 3D · Montage · Glaucoma buttons."""
        self.layout().removeWidget(self.topbar)
        self.topbar.layout().setContentsMargins(0, 0, 0, 0)
        return self.topbar

    def clear(self) -> None:
        """Drop every cell's pixels, including cells hidden by a smaller layout."""
        self.populate([], None)
        for cell in self.cells:
            cell.image_id = None
            cell.set_head("")
            cell.view.set_rgb(None)
            cell.select(False)

    def set_mode_text(self, text: str) -> None:
        """'고른 사진 3장' (picked photos) or '' (consecutive photos from the shown one)."""
        self.mode_text = text
        self._tip()

    def _tip(self) -> None:
        # (0.13.90: a double click on a cell is no 화면 맞춤 — Simple: that photo large (Detail), Multi: Simple;
        #  the cell is fitted with 0 or [화면 맞춤])
        tip = ("화면 분할 — 휠: 확대·축소 · 드래그: 이동 · 클릭: 선택 · 0 또는 [화면 맞춤]: 고른 칸 맞춤 · "
               "더블클릭: 크게 보기 (Detail) — Multi에서는 Simple로")
        self.combo.setToolTip(f"{self.mode_text}\n{tip}" if self.mode_text else tip)

    def set_hover_loupe(self, on: bool) -> None:
        """보기 → 큰 사진에 마우스를 올리면 돋보기: over a whole photo (not zoomed) the loupe, no button."""
        self.hover_loupe = bool(on)
        for cell in self.cells:
            cell.view.set_hover_loupe(on)

    def update_cell(self, image_id: int, rgb) -> bool:
        """Show new pixels for one photo, keeping that cell's zoom and position."""
        for cell in self.cells:
            if cell.image_id == image_id and cell.isVisible():
                cell.view.set_rgb(rgb, keep_view=True)
                return True
        return False

    def mark_selected(self, image_id: int | None) -> None:
        for c in self.cells:
            c.select(c.image_id is not None and c.image_id == image_id)

    def _menu(self, cell: _Cell, menu) -> None:
        """Right click on a cell's photo: it is the selected one now, and the main window puts its
        entries (3D · Montage · Glaucoma …) at the top of the menu."""
        if cell.image_id is None:
            return
        if not cell.selected:
            self._select(cell)
        self.menuRequested.emit(cell.image_id, menu)

    def _mark(self, cell: _Cell, what: str, x: float, y: float) -> None:
        """시신경유두 · 황반 picked in a cell's menu: where, as fractions of the photo (``marked``)."""
        rgb = cell.view._rgb
        if cell.image_id is None or rgb is None:
            return
        h, w = rgb.shape[:2]
        self.marked.emit(cell.image_id, what, x / max(w, 1), y / max(h, 1))

    def _select(self, cell: _Cell) -> None:
        if cell.image_id is None:
            return
        for c in self.cells:
            c.select(c is cell)
        self.selected.emit(cell.image_id)
