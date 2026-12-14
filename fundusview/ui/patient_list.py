"""환자 목록 — a window of its own (VK-2 OPEN LIST · Database List), the first one the program shows.

VK-2 opens a patient from a list of all the patient records, sorted by ID and searched by patient
ID, name or date, whose Last Visit column sorts either way; a double click on a patient opens its
photos. This window is laid out the same way, from top to bottom:

* 환자 목록 and, on the same line, the search boxes 환자 ID · 이름 · 생년월일 (0.13.75: no count of patients, no
  [지우기] — each box has its own ✕), [환자 입력] · [워크리스트]; under them 검사일 (전체 / 오늘 / 최근 7일 / 기간
  from ~ to) and 정렬. Typing filters at once; Enter picks the only match.
* the patient table, the whole width and all the height left — 환자 ID · 이름 · 성별 · 생년월일 · 나이 · 최근 검사 ·
  검사 수 · 영상, sorted by 환자 ID. A click on a column header sorts by that column, a second click the other
  way; 정렬 [환자 ID순 · 최근 방문순 · 이름순] does the usual ones in one click (0.13.52). ★ 미분류 (photos without a
  patient ID) stays on top. No 최근 본 환자 line (0.13.75).
* 검사일 ▾ (0.13.75): one line with the selected patient's selected exam; pressed, all its exams drop out of it
  (one row per exam day, newest first) and a click picks one. No photos here: they are seen in the main window.
* [정보 수정] · [환자 합치기] · [환자 삭제] · [사진 가져오기] … [전체 보기] · [사진 보기] · [닫기] (0.13.75: no [3D]).

(0.13.63) Every button of the window — 환자 입력 · 워크리스트 at the top, the row at the bottom — is a picture
with its name under it (``action_button``; 0.13.75: smaller pictures), and the window has no words of
explanation of its own: no hint in the search boxes, no line of instructions under the table, a balloon with
the name and the key only (what each does is in the 사용설명).

One click on a patient selects it (here and in the main window) and shows its exams; a double
click, Enter or [사진 보기] opens its photos in the main window and puts this window away —
환자 목록 (Ctrl+0) brings it back. The right-click menu has what is done to the patient (정보 수정 ·
합치기 · 삭제), not the ways of looking at its photos (0.13.54: 사진 보기 · 3D로 보기 went: a double click
and the buttons open them).

Several patients can be chosen (0.13.54): Shift+click chooses the patients between as well,
Ctrl+click one more (or one less), Ctrl+A all of them; [전체 보기] (the grid icon) shows every photo
of the chosen ones in a window of its own (all_photos.py). The last one clicked is the patient of
the main window and of the exams.

The current patient is not this window's own: a click only *asks* the main window for a patient
(``patientSelected``); the main window selects it and calls ``set_current`` back, so the list and
the photos always agree. Which patients are chosen besides it is kept here (``_chosen``).
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from PySide6.QtCore import QDate, QEvent, QItemSelection, QItemSelectionModel, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDateEdit, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
    QPushButton, QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from .. import hangul
from .. import review
from ..db import Database
from . import motion, theme
from .icons import icon as line_icon
from .toolbars import short_tip
from .widgets import Segmented, filling, fit_to_screen, segment

UNASSIGNED = -1
SEX_LABEL = {"M": "남", "F": "여", "O": "기타"}
PERIODS = (("all", "전체"), ("today", "오늘"), ("week", "최근 7일"), ("range", "기간"))
# the patient table (VK-2: ID, name, sex, birth date, last visit …)
COLUMNS = ("환자 ID", "이름", "성별", "생년월일", "나이", "최근 검사", "검사 수", "영상")
COL_ID, COL_NAME, COL_SEX, COL_BIRTH, COL_AGE, COL_LAST, COL_EXAMS, COL_IMAGES = range(len(COLUMNS))
NUMERIC = (COL_AGE, COL_EXAMS, COL_IMAGES)
NEWEST_FIRST = (COL_LAST, COL_EXAMS, COL_IMAGES)     # the first click on these sorts the largest first
# 정렬 단추 (0.13.52): the orders asked for most, one click each (the column titles sort too)
SORTS = (("id", "환자 ID순", (COL_ID, True)),
         ("visit", "최근 방문순", (COL_LAST, False)),
         ("name", "이름순", (COL_NAME, True)))
EXAM_COLUMNS = ("검사일", "눈", "사진", "촬영")
EXAM_ROWS = 12             # 검사일 ▾: the exams shown at once (more: it scrolls)
SELECT_DELAY_MS = 150      # stepping through the table with the keys: the patient follows once it pauses
ACTION_ICON_PX = 22        # the pictures of the buttons at the bottom (0.13.63; 0.13.75: smaller, the list gets the room)
HEAD_ICON_PX = 20          # … and of 환자 입력 · 워크리스트 at the top

EMPTY_LIBRARY = (
    "<b style='font-size:15px'>아직 환자가 없습니다</b><br><br>"
    "감시 폴더(<b>문서 › 안저사진 가져오기</b>)에 사진이 들어오면 자동으로 나타납니다.<br>"
    "<b>[사진 가져오기]</b> 또는 이 창에 끌어다 놓기로도 넣습니다.")
EMPTY_MATCH = "조건에 맞는 환자가 없습니다"
NO_PATIENT = "환자를 선택하세요"
NO_PHOTOS = "아직 가져온 사진이 없습니다"
UNASSIGNED_INFO = "환자 ID를 찾지 못한 사진"


def age_on(birth: str | None, on: str | None = None) -> int | None:
    try:
        b = date.fromisoformat(birth)
        d = date.fromisoformat(on) if on else date.today()
    except (TypeError, ValueError):
        return None
    return d.year - b.year - ((d.month, d.day) < (b.month, b.day))


def _natural(text: str) -> tuple:
    """Sort key: the numbers in IDs by value (``P9`` before ``P10``), the rest without case."""
    parts = re.split(r"(\d+)", text.lower())
    return tuple((int(p), p) if i % 2 else p for i, p in enumerate(parts))


def _exam_eyes(rows) -> str:
    eyes = {r["laterality"] for r in rows}
    return " · ".join(e for e in ("OD", "OS", "OU") if e in eyes) or "—"


def action_button(icon: str, text: str, tip: str = "", primary: bool = False, flat: bool = False) -> QToolButton:
    """A button of this window (0.13.63): its picture above its name. The balloon has the name and the key
    only (``short_tip``: "환자 입력 (Ctrl+N)" — ``tip`` gives the key; what it does is the 사용설명's, no
    What's This since 0.13.61). ``primary``: the
    accent colour (사진 보기); ``flat``: no fill until the mouse is on it (the two at the top)."""
    b = QToolButton()
    b.setObjectName("listHead" if flat else "listAction")
    b.setText(text)
    b.setIcon(line_icon(icon, style="accent"))       # (as 녹내장 분석's: colour on the part that says what it is)
    px = HEAD_ICON_PX if flat else ACTION_ICON_PX
    b.setIconSize(QSize(px, px))
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setToolTip(short_tip(text, tip))
    if primary:
        b.setProperty("primary", True)
    return b


class _ExamPopup(QFrame):
    """검사일 ▾ (0.13.75): the exams of the patient, dropped out of the 검사일 button — a click (or Enter on the
    one the arrow keys went to) picks it and the list goes away; Esc · a click elsewhere: away, nothing changed."""

    def __init__(self, owner: QWidget):
        super().__init__(owner, Qt.WindowType.Popup)
        self.setObjectName("examPopup")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        t = self.table = QTableWidget(0, len(EXAM_COLUMNS))
        t.setObjectName("examTable")
        t.setHorizontalHeaderLabels(list(EXAM_COLUMNS))
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(30)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setShowGrid(False)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        t.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        h = t.horizontalHeader()
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col in range(len(EXAM_COLUMNS) - 1):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(len(EXAM_COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)
        t.clicked.connect(lambda _i: self.hide())
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QShortcut(QKeySequence(key), t, context=Qt.ShortcutContext.WidgetShortcut).activated.connect(self.hide)
        lay.addWidget(t)

    def drop_from(self, button: QWidget) -> None:
        """Up under ``button`` (over it when the screen has no room below), as wide as the exams' columns."""
        t = self.table
        t.resizeColumnsToContents()
        cols = sum(t.columnWidth(c) for c in range(t.columnCount() - 1)) + max(t.sizeHintForColumn(t.columnCount() - 1), 60)
        rows = min(t.rowCount(), EXAM_ROWS)
        bar = t.verticalScrollBar().sizeHint().width() if t.rowCount() > EXAM_ROWS else 0
        m = self.layout().contentsMargins()
        w = max(button.width(), cols + bar + 2 * t.frameWidth() + m.left() + m.right() + 24)
        head = max(t.horizontalHeader().sizeHint().height(), t.horizontalHeader().height())
        h = (head + rows * t.verticalHeader().defaultSectionSize() + 2 * t.frameWidth() + m.top() + m.bottom()
             + 6)                                          # (a little slack: no scroll bar for a few exams)
        self.resize(w, h)
        at = button.mapToGlobal(QPoint(0, button.height() + 2))
        screen = button.screen().availableGeometry() if button.screen() else None
        if screen is not None:
            if at.y() + h > screen.bottom():
                at = button.mapToGlobal(QPoint(0, -h - 2))
            at.setX(max(screen.left(), min(at.x(), screen.right() - w)))
        self.move(at)
        self.show()
        rows_sel = t.selectionModel().selectedRows()
        if rows_sel:
            t.scrollTo(rows_sel[0])
        t.setFocus()


class PatientListWindow(QDialog):
    patientSelected = Signal(object)        # UNASSIGNED / patients.id — asks the main window to select
    openRequested = Signal(object, str)     # patient, where: "multi" (사진 보기)
    allRequested = Signal(list)             # 전체 보기: the patients chosen (several: Shift · Ctrl+click)
    examChecked = Signal(str)               # the exam date now selected
    editRequested = Signal()                # 정보 수정
    deleteRequested = Signal()              # 환자 삭제
    mergeRequested = Signal()               # 환자 합치기 (0.13.51)
    importRequested = Signal()              # 사진 가져오기
    inputRequested = Signal()               # 환자 입력 (a patient typed in by hand)
    worklistRequested = Signal()            # 워크리스트 (the day's orders of the worklist server)
    filesDropped = Signal(list)             # files / folders dropped on the window
    shown = Signal(bool)                    # the window came up / went away
    sortChanged = Signal(int, bool)         # the order was changed by hand (the main window keeps it)

    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.setObjectName("patientWindow")
        self.setWindowTitle("환자 목록")
        # a window of its own over the main window (VK-2 OPEN LIST), not modal: the photos stay usable
        self.setWindowFlags(Qt.WindowType.Window)      # the usual title bar: minimise · maximise · close
        self.setModal(False)
        self.setAcceptDrops(True)
        self.setSizeGripEnabled(True)
        self.db = db
        self.today = date.today              # tests set another day
        self.select_delay = SELECT_DELAY_MS  # tests set 0: a selection goes through at once
        self._ref = None                     # the selected patient (the main window's current one)
        self._chosen: list = []              # the patients chosen in the table (Shift · Ctrl+click: several)
        self._exam: str | None = None        # selected exam date
        self._images: list = []
        self._exam_dates: list[str] = []
        self._period = "all"
        self._sort = (COL_ID, True)          # VK-2: sorted by patient ID
        self._placed = False                 # put over the main window the first time it is shown
        self._pending = None                 # the row picked with the keys, sent once the stepping pauses
        self._pressing = False               # the mouse is down on the table (a click: no waiting)
        self._select_timer = QTimer(self, singleShot=True, timeout=self._send_selection)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(8)

        # -- 환자 목록 · 환자 ID · 이름 · 생년월일 · 환자 입력 · 워크리스트: one line (0.13.75 — the patients get the room;
        # no count beside the title, no [지우기]: each box has its own ✕) ---------------------------------
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("환자 목록")
        title.setObjectName("pageTitle")
        head.addWidget(title)
        head.addSpacing(10)
        self._search_timer = QTimer(self, singleShot=True, timeout=self.refresh)
        self.f_id, self.f_name, self.f_birth = QLineEdit(), QLineEdit(), QLineEdit()
        for label, edit in (("환자 ID", self.f_id), ("이름", self.f_name), ("생년월일", self.f_birth)):
            # (0.13.52) large boxes, read from across the room — (0.13.63) nothing written in them: the
            # label beside each says what goes in
            lab = QLabel(label)
            lab.setObjectName("searchKey")
            head.addWidget(lab)
            edit.setObjectName("bigSearch")
            edit.setClearButtonEnabled(True)
            edit.setMinimumWidth(80)                # (they grow with the window; this small, the row fits 800 px)
            edit.setMinimumHeight(44)
            edit.textChanged.connect(lambda: self._search_timer.start(200))
            edit.returnPressed.connect(self._search_enter)
            head.addWidget(edit, 1)
            head.addSpacing(6)
        self.btn_input = action_button("patient_add", "환자 입력", "(Ctrl+N)", flat=True)
        self.btn_input.clicked.connect(self.inputRequested.emit)
        head.addWidget(self.btn_input)
        self.btn_worklist = action_button("worklist", "워크리스트", "(Ctrl+L)", flat=True)
        self.btn_worklist.clicked.connect(self.worklistRequested.emit)
        head.addWidget(self.btn_worklist)
        root.addLayout(head)
        # the keys of the two, here as in the main window (whose shortcuts stay in its own window)
        for seq, signal in (("Ctrl+N", self.inputRequested), ("Ctrl+L", self.worklistRequested)):
            QShortcut(QKeySequence(seq), self).activated.connect(signal.emit)
        line = QHBoxLayout()                        # 검사일 … 정렬
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        lab = QLabel("검사일")
        lab.setObjectName("searchKey")
        line.addWidget(lab)
        self.period_buttons = {k: segment(label) for k, label in PERIODS}
        self.period_buttons["all"].setChecked(True)
        seg = Segmented(list(self.period_buttons.values()))
        seg.setFixedWidth(300)
        for k, b in self.period_buttons.items():
            b.toggled.connect(lambda on, k=k: on and self.set_period(k))
        line.addWidget(seg)
        span = QHBoxLayout()
        span.setSpacing(6)
        self.d_from, self.d_to = QDateEdit(), QDateEdit()
        today = QDate.currentDate()
        for d, value in ((self.d_from, today.addDays(-30)), (self.d_to, today)):
            d.setCalendarPopup(True)
            d.setDisplayFormat("yyyy-MM-dd")
            d.setDate(value)
            d.dateChanged.connect(lambda _: self._period == "range" and self._search_timer.start(200))
        span.addWidget(self.d_from)
        self.lbl_tilde = QLabel("~")
        span.addWidget(self.lbl_tilde)
        span.addWidget(self.d_to)
        span.addStretch(1)
        self.range_w = QWidget()
        self.range_w.setLayout(span)
        span.setContentsMargins(0, 0, 0, 0)
        self.range_w.setVisible(False)              # only with 기간
        line.addWidget(self.range_w)
        line.addStretch(1)
        lab = QLabel("정렬")
        lab.setObjectName("searchKey")
        line.addWidget(lab)
        self.sort_buttons = {k: segment(label) for k, label, _o in SORTS}
        self.sort_seg = Segmented(list(self.sort_buttons.values()))
        self.sort_seg.setFixedWidth(300)
        for k, _l, order in SORTS:
            self.sort_buttons[k].clicked.connect(lambda _c=False, o=order: self.sort_by(*o))
        line.addWidget(self.sort_seg)
        root.addLayout(line)

        # -- the patient table, the whole width and all the height there is ---------------------------
        self.table = QTableWidget(0, len(COLUMNS) + 1)       # + an empty column that takes the spare width
        self.table.setObjectName("patientTable")
        self.table.setHorizontalHeaderLabels(list(COLUMNS) + [""])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        # Shift+click: the patients between as well · Ctrl+click: one more (or one less) · Ctrl+A: all
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        hdr = self.table.horizontalHeader()
        hdr.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hdr.setMinimumSectionSize(24)        # (the empty last column may shrink away)
        for col in range(len(COLUMNS)):      # every column as wide as its text: a long ID never squeezes the name
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(len(COLUMNS), QHeaderView.ResizeMode.Stretch)
        hdr.setSectionsClickable(True)
        hdr.setSortIndicatorShown(True)
        hdr.sectionClicked.connect(self._on_header)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        self.table.viewport().installEventFilter(self)
        self.table.doubleClicked.connect(lambda index: self._open_row(index.row()))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            sc = QShortcut(QKeySequence(key), self.table, context=Qt.ShortcutContext.WidgetShortcut)
            sc.activated.connect(self._open_selected)
        sc = QShortcut(QKeySequence("Ctrl+F"), self)
        sc.activated.connect(self.focus_search)
        self._wheel = motion.SmoothWheel(self.table, step=64.0)
        self.lbl_empty = QLabel(EMPTY_MATCH)
        self.lbl_empty.setObjectName("emptyState")
        self.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty.setWordWrap(True)
        self.list_stack = QStackedWidget()
        self.list_stack.addWidget(self.table)
        self.list_stack.addWidget(self.lbl_empty)
        root.addWidget(self.list_stack, 1)

        # -- 검사일 ▾ (0.13.75): one line under the table — the selected exam; pressed, every exam of the patient
        # drops out of it (검사일 · 눈 · 사진 · 촬영, the newest first) and a click picks one ---------------------
        exam_row = QHBoxLayout()
        exam_row.setContentsMargins(0, 0, 0, 0)
        exam_row.setSpacing(8)
        lab = QLabel("검사일")
        lab.setObjectName("searchKey")
        exam_row.addWidget(lab)
        self.exam_button = QPushButton("")
        self.exam_button.setObjectName("examPick")
        self.exam_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.exam_button.clicked.connect(self.show_exams)
        # no patient / no photos yet: one short line in its place
        self.lbl_exam_empty = QLabel(NO_PATIENT)
        self.lbl_exam_empty.setObjectName("caption")
        self.exam_stack = QStackedWidget()
        self.exam_stack.addWidget(self.exam_button)
        self.exam_stack.addWidget(self.lbl_exam_empty)
        self.exam_stack.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        exam_row.addWidget(self.exam_stack)
        self.lbl_exam_note = QLabel(UNASSIGNED_INFO)       # ★ 미분류: what its photos are
        self.lbl_exam_note.setObjectName("caption")
        exam_row.addWidget(self.lbl_exam_note)
        exam_row.addStretch(1)
        root.addLayout(exam_row)
        self.exam_popup = _ExamPopup(self)
        self.exams = self.exam_popup.table
        self.exams.itemSelectionChanged.connect(self._on_exam_selected)

        # -- buttons (0.13.63: pictures with their names — no line of instructions beside them) ----
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_edit = action_button("patient_edit", "정보 수정")
        self.btn_edit.clicked.connect(self.editRequested.emit)
        self.btn_merge = action_button("patient_merge", "환자 합치기")
        self.btn_merge.clicked.connect(self.mergeRequested.emit)
        self.btn_delete = action_button("patient_delete", "환자 삭제")
        self.btn_delete.clicked.connect(self.deleteRequested.emit)
        self.btn_import = action_button("import", "사진 가져오기")
        self.btn_import.clicked.connect(self.importRequested.emit)
        self.btn_all = action_button("multi9", "전체 보기")
        self.btn_all.clicked.connect(self._request_all)
        self.btn_open = action_button("simple", "사진 보기", primary=True)
        self.btn_open.clicked.connect(lambda: self._request("multi"))
        self.btn_close = action_button("close", "닫기", "(Esc)")
        self.btn_close.clicked.connect(self.hide)
        # what is done to the patient · bringing photos in, then (to the right) the ways of looking, and 닫기
        # (0.13.75: no [3D] — the main window's [3D] opens the photo looked at)
        for b in (self.btn_edit, self.btn_merge, self.btn_delete, self.btn_import):
            row.addWidget(b)
        row.addStretch(1)
        for b in (self.btn_all, self.btn_open, self.btn_close):
            row.addWidget(b)
        root.addLayout(row)
        for b in self.findChildren(QPushButton):     # Enter belongs to the table (open), not to a button
            b.setAutoDefault(False)
            b.setDefault(False)
        self.resize(1280, 800)
        self.refresh()

    # -- the window ---------------------------------------------------------------------------
    def place_over(self, window: QWidget) -> None:
        """The first time: centred over the main window, as large as fits on its screen."""
        if self._placed:
            return
        self._placed = True
        # (0.13.73) as the other windows (fit_to_screen): its title bar counted, so its bottom is never under the
        # taskbar — centred by its contents alone it came down past the screen by the height of the title bar
        fit_to_screen(self, 1280, 800, over=window)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.shown.emit(True)

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self.exam_popup.hide()
        self._select_timer.stop()
        self._send_selection()                 # a patient stepped to just before: it still counts
        self.shown.emit(False)

    def eventFilter(self, obj, e) -> bool:
        if obj is self.table.viewport():
            if e.type() == QEvent.Type.MouseButtonPress:
                self._pressing = True
            elif e.type() == QEvent.Type.MouseButtonRelease:
                # (after the table has had the release: a click on one of several chosen makes it the
                # only one then — still a click, not the keys)
                QTimer.singleShot(0, self, self._released)
        return False

    def _released(self) -> None:
        self._pressing = False

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            # after the drop has returned: the file manager must not wait for the dialog
            QTimer.singleShot(0, lambda: self.filesDropped.emit(paths))

    # -- search -------------------------------------------------------------------------------
    def focus_search(self) -> None:
        self.f_id.setFocus()
        self.f_id.selectAll()

    def clear_search(self) -> None:
        self._search_timer.stop()
        for e in (self.f_id, self.f_name, self.f_birth):
            e.blockSignals(True)
            e.clear()
            e.blockSignals(False)
        self.set_period("all")                 # (reads the list again: once)

    def set_period(self, key: str) -> None:
        if key not in dict(PERIODS):
            return
        self._period = key
        if not self.period_buttons[key].isChecked():
            b = self.period_buttons[key]
            blocked = b.blockSignals(True)     # (its toggled comes back here: the list was read twice)
            b.setChecked(True)
            b.blockSignals(blocked)
        self.range_w.setVisible(key == "range")
        self.refresh()

    def set_range(self, start: date, end: date) -> None:
        """검사일 기간 (from ~ to) — and the period becomes 기간."""
        for d, value in ((self.d_from, start), (self.d_to, end)):
            d.blockSignals(True)
            d.setDate(QDate(value.year, value.month, value.day))
            d.blockSignals(False)
        self.set_period("range")

    def _span(self) -> tuple[str, str] | None:
        """The days of 검사일 (ISO, both included), None for 전체."""
        today = self.today()
        if self._period == "today":
            return today.isoformat(), today.isoformat()
        if self._period == "week":
            return (today - timedelta(days=7)).isoformat(), today.isoformat()
        if self._period == "range":
            a, b = (d.date().toString("yyyy-MM-dd") for d in (self.d_from, self.d_to))
            return (a, b) if a <= b else (b, a)
        return None

    def refresh(self) -> None:
        """Read the patients again (one query) and show those that pass the search, in the chosen order."""
        qid = self.f_id.text().strip().lower()
        qname = self.f_name.text().strip().lower()
        qbirth = re.sub(r"\D", "", self.f_birth.text())
        searching = bool(qid or qname or qbirth)
        patients = self.db.list_patients()
        span = self._span()
        seen = self.db.patients_examined(*span) if span else None
        entries = []
        for r in patients:
            if qid and qid not in (r["patient_id"] or "").lower():
                continue
            if qname and not hangul.matches(r["name"] or "", qname):      # (초성: ㅎㄱㄷ → 홍길동)
                continue
            if qbirth and qbirth not in (r["birth_date"] or "").replace("-", ""):
                continue
            if seen is not None and r["id"] not in seen:
                continue
            age = age_on(r["birth_date"])
            entries.append((r["id"], [r["patient_id"], r["name"] or "", SEX_LABEL.get(r["sex"] or "", ""),
                                      r["birth_date"] or "", "" if age is None else str(age),
                                      r["last_exam"] or "", str(r["n_exams"]), str(r["n_images"])]))
        entries = self._sorted(entries)
        un = self.db.unassigned_summary()
        if un["n_images"] and not searching and (seen is None or None in seen):
            entries.insert(0, (UNASSIGNED, ["★ 미분류", "환자 ID 없음", "", "", "", un["last_exam"] or "",
                                            str(un["n_exams"]), str(un["n_images"])]))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter    # (once, not for every cell)
        with filling(self.table):
            self.table.setRowCount(len(entries))
            for i, (ref, cols) in enumerate(entries):
                for j, value in enumerate(cols):
                    it = QTableWidgetItem(value)
                    it.setData(Qt.ItemDataRole.UserRole, ref)
                    if j in NUMERIC:
                        it.setTextAlignment(right)
                    if ref == UNASSIGNED:
                        it.setForeground(QColor(theme.ORANGE))
                    self.table.setItem(i, j, it)
                filler = QTableWidgetItem("")
                filler.setData(Qt.ItemDataRole.UserRole, ref)
                self.table.setItem(i, len(COLUMNS), filler)
        col, asc = self._sort
        self.table.horizontalHeader().setSortIndicator(
            col, Qt.SortOrder.AscendingOrder if asc else Qt.SortOrder.DescendingOrder)
        self._sync_sort_buttons()
        self._highlight()
        total = len(patients)
        if entries:
            self.list_stack.setCurrentWidget(self.table)
        else:
            library_empty = not searching and span is None and not total and not un["n_images"]
            self.lbl_empty.setText(EMPTY_LIBRARY if library_empty else EMPTY_MATCH)
            self.list_stack.setCurrentWidget(self.lbl_empty)
        self._fill_exams()

    # -- order -----------------------------------------------------------------------------------
    def sort_by(self, col: int, ascending: bool | None = None) -> None:
        """Sort the patients by a column; ``None``: the column's first way (names A→Z, the latest
        exam and the largest counts first), or the other way when it is sorted already."""
        if not 0 <= col < len(COLUMNS):
            return
        if ascending is None:
            cur, asc = self._sort
            ascending = (not asc) if cur == col else col not in NEWEST_FIRST
        changed = self._sort != (col, ascending)
        self._sort = (col, ascending)
        self.refresh()
        if changed:
            self.sortChanged.emit(col, ascending)

    def set_sort(self, col: int, ascending: bool) -> None:
        """The order kept from the last time (no ``sortChanged``)."""
        if 0 <= col < len(COLUMNS) and self._sort != (col, bool(ascending)):
            self._sort = (col, bool(ascending))
            self.refresh()

    def sort_name(self) -> str | None:
        """Which 정렬 단추 the order is ("id" · "visit" · "name"), None for another column."""
        return next((k for k, _l, order in SORTS if order == self._sort), None)

    def _sync_sort_buttons(self) -> None:
        on = self.sort_name()
        group = self.sort_seg.group
        group.setExclusive(False)              # (another column: none of them is lit)
        for k, b in self.sort_buttons.items():
            blocked = b.blockSignals(True)
            b.setChecked(k == on)
            b.blockSignals(blocked)
        group.setExclusive(True)
        self.sort_seg.update()

    def sort_order(self) -> tuple[int, bool]:
        return self._sort

    def _on_header(self, col: int) -> None:
        if col < len(COLUMNS):
            self.sort_by(col)
        else:                                  # the empty column: keep the order (and the arrow)
            c, asc = self._sort
            self.table.horizontalHeader().setSortIndicator(
                c, Qt.SortOrder.AscendingOrder if asc else Qt.SortOrder.DescendingOrder)

    def _sorted(self, entries: list) -> list:
        """By the chosen column (rows without a value last, either way), then by ID."""
        col, asc = self._sort

        def key(entry):
            v = entry[1][col]
            return int(v) if col in NUMERIC else _natural(v)

        filled = [e for e in entries if e[1][col] != ""]
        empty = [e for e in entries if e[1][col] == ""]
        by_id = (lambda e: _natural(e[1][COL_ID]))
        filled.sort(key=by_id)
        filled.sort(key=key, reverse=not asc)        # (stable: equal values stay in ID order)
        empty.sort(key=by_id)
        return filled + empty

    # -- the table -----------------------------------------------------------------------------
    def refs(self) -> list:
        return [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(self.table.rowCount())]

    def row_of(self, ref) -> int:
        return next((r for r, x in enumerate(self.refs()) if x == ref), -1)

    def _row_ref(self, row: int):
        it = self.table.item(row, 0) if row >= 0 else None
        return it.data(Qt.ItemDataRole.UserRole) if it is not None else None

    def selected_refs(self) -> list:
        """The patients chosen in the table (Shift · Ctrl+click: several), in the table's order —
        those the search hides are not among them."""
        return [self._row_ref(r) for r in sorted(i.row() for i in self.table.selectionModel().selectedRows())]

    def _highlight(self) -> None:
        """The chosen patients' rows selected (as far as the search shows them; none chosen: the
        current patient's), the current patient's row the current one."""
        want = set(self._chosen) if self._chosen else ({self._ref} if self._ref is not None else set())
        rows = {r for r, ref in enumerate(self.refs()) if ref in want}
        sm = self.table.selectionModel()
        blocked = self.table.blockSignals(True)
        try:
            if {i.row() for i in sm.selectedRows()} != rows:     # (the same already: Qt's own state kept)
                model, last = self.table.model(), self.table.columnCount() - 1
                sel = QItemSelection()
                for r in sorted(rows):
                    sel.select(model.index(r, 0), model.index(r, last))
                sm.select(sel, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                # made final: a Shift+click afterwards adds the patients between to these, as Qt's own would
                sm.select(QItemSelection(), QItemSelectionModel.SelectionFlag.Select)
            r = self.row_of(self._ref)
            if r >= 0 and self.table.currentIndex().row() != r:
                sm.setCurrentIndex(self.table.model().index(r, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
        finally:
            self.table.blockSignals(blocked)
        self._sync_all()

    def _sync_all(self) -> None:
        """[전체 보기]: on when the chosen patients have photos; it says how many when several."""
        rows = [i.row() for i in self.table.selectionModel().selectedRows()]
        photos = sum(int(self.table.item(r, COL_IMAGES).text() or 0) for r in rows)
        self.btn_all.setEnabled(photos > 0)
        self.btn_all.setText(f"전체 보기 ({len(rows)}명)" if len(rows) > 1 else "전체 보기")

    def _on_row_selected(self) -> None:
        chosen = self.selected_refs()
        self._chosen = chosen
        self._sync_all()
        if not chosen:
            return
        # the patient of the main window (and of the exams): the row clicked last — Ctrl+click took it
        # out: the one on screen while it stays chosen, else the first chosen
        cur = self._row_ref(self.table.currentIndex().row())
        ref = cur if cur in chosen else (self._ref if self._ref in chosen else chosen[0])
        self._pending = ref
        # a click goes through at once; the arrow keys go through when the stepping pauses (every
        # patient passed would otherwise read its photos)
        if self.select_delay <= 0 or self._pressing:
            self._select_timer.stop()
            self._send_selection()
        else:
            self._select_timer.start(self.select_delay)

    def _send_selection(self) -> None:
        ref, self._pending = self._pending, None
        if ref is not None and ref != self._ref:
            self.patientSelected.emit(ref)

    def _search_enter(self) -> None:
        """Enter in a search box: the search at once, and the only match gets selected."""
        self._search_timer.stop()
        self.refresh()
        refs = [r for r in self.refs() if r != UNASSIGNED]
        if len(refs) == 1:
            self.patientSelected.emit(refs[0])
            self.table.setFocus()

    def _open_selected(self) -> None:
        """Enter: the patient of the current row (the one clicked last) opens in the main window."""
        self._open_row(self.table.currentIndex().row())

    def _open_row(self, row: int) -> None:
        """A double click (Enter) on a row: that patient's photos in the main window."""
        ref = self._row_ref(row)
        if ref is None:
            ref = self._ref
        if ref is None:
            return
        self._select_timer.stop()
        self._pending = None
        if ref != self._ref:
            self.patientSelected.emit(ref)
        self._request("multi")

    def _request_all(self) -> None:
        """[전체 보기]: every photo of the chosen patients (none chosen: the one on screen)."""
        refs = self.selected_refs() or ([self._ref] if self._ref is not None else [])
        if refs:
            self.allRequested.emit(refs)

    def menu_actions(self, ref) -> list[tuple[str, object]]:
        """What the right-click menu of a row offers: what is done to the patient — no 사진 보기 · 3D로
        보기 (0.13.54: a double click and the buttons open the photos). ★ 미분류 has none."""
        if ref in (None, UNASSIGNED):
            return []
        return [("환자 정보 수정…", self.editRequested.emit), ("환자 합치기…", self.mergeRequested.emit),
                ("환자 삭제…", self.deleteRequested.emit)]

    def _row_menu(self, pos) -> None:
        r = self.table.rowAt(pos.y())
        if r < 0:
            return
        ref = self._row_ref(r)
        actions = self.menu_actions(ref)
        if not actions:
            return
        if ref != self._ref:
            # a right click on one of several chosen keeps them chosen (Qt left the selection as it
            # was); that patient is the one the menu is about, in the main window too
            if ref not in self.selected_refs():
                self.table.selectRow(r)
            self._select_timer.stop()
            self._pending = ref
            self._send_selection()
        menu = QMenu(self)
        for text, slot in actions:
            menu.addAction(text, slot)
        self._popup(menu, self.table.viewport().mapToGlobal(pos))

    def _popup(self, menu: QMenu, gpos) -> None:
        menu.exec(gpos)                        # (tests put this aside: no waiting for a click)

    def _request(self, where: str) -> None:
        if self._ref is None:
            return
        self.openRequested.emit(self._ref, where)

    # -- the selected patient ------------------------------------------------------------------
    def current(self):
        return self._ref

    def current_exam(self) -> str | None:
        return self._exam

    def exam_dates(self) -> list[str]:
        return list(self._exam_dates)

    def set_current(self, ref, exam: str | None = None) -> None:
        """The main window's patient changed (or its photos did): show it here. The selected exam
        is kept for the same patient while it still exists, else the newest one. One of the patients
        chosen here: they stay chosen; another (a new photo, the EMR …): it alone."""
        if ref != self._ref:
            self._exam = None
        self._ref = ref
        if ref is None:
            self._chosen = []
        elif ref not in self._chosen:
            self._chosen = [ref]
        if exam is not None:
            self._exam = exam
        self._highlight()
        self._fill_exams()

    def set_exam(self, exam_date: str) -> None:
        """Select the exam of ``exam_date`` (사진 보기 opens its photos)."""
        if exam_date in self._exam_dates:
            self.exams.selectRow(self._exam_dates.index(exam_date))    # -> _on_exam_selected

    def _on_exam_selected(self) -> None:
        rows = self.exams.selectionModel().selectedRows()
        if not rows:
            return
        i = rows[0].row()
        self.exam_button.setText(self._exam_text(i))
        d = self._exam_dates[i]
        if d != self._exam:
            self._exam = d
            self.examChecked.emit(d)

    def _exam_text(self, i: int) -> str:
        """검사일 ▾ shows the selected exam as its row in the list reads: date · eyes · kinds of photo."""
        cells = [self.exams.item(i, c).text() for c in (0, 1, 3)]
        return "    ".join(c for c in cells if c) + "    ▾"

    def show_exams(self) -> None:
        """검사일 ▾ pressed: every exam of the patient drops out of it (the selected one lit)."""
        if self._exam_dates:
            self.exam_popup.drop_from(self.exam_button)

    def _fill_exams(self) -> None:
        ref = self._ref
        patient = self.db.get_patient(ref) if ref not in (None, UNASSIGNED) else None
        if ref is not None and ref != UNASSIGNED and patient is None:
            ref = self._ref = None            # deleted or merged away
        have = ref is not None
        self.btn_edit.setVisible(patient is not None)
        self.btn_delete.setVisible(patient is not None)
        self.btn_merge.setVisible(patient is not None)
        self._images = self.db.images_for_patient(None if ref == UNASSIGNED else ref) if have else []
        groups = review.exams(self._images)
        self._exam_dates = [d for d, _ in groups]
        if self._exam not in self._exam_dates:
            self._exam = self._exam_dates[0] if self._exam_dates else None
        self.exams.blockSignals(True)
        self.exams.setRowCount(len(groups))
        for i, (d, rows) in enumerate(groups):
            row = (f"{d or '날짜 없음'}" + ("  · 최근" if i == 0 and d else ""), _exam_eyes(rows),
                   str(len(rows)), review.summary(rows))
            for j, v in enumerate(row):
                it = QTableWidgetItem(v)
                if j == 2:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.exams.setItem(i, j, it)
        self.exams.clearSelection()
        if self._exam in self._exam_dates:
            i = self._exam_dates.index(self._exam)
            self.exams.selectRow(i)
            self.exam_button.setText(self._exam_text(i))
        self.exams.blockSignals(False)
        if not groups:
            self.exam_popup.hide()
        # in place of the exams when there are none: pick a patient, or import its photos
        self.lbl_exam_empty.setText(NO_PATIENT if not have else NO_PHOTOS)
        self.exam_stack.setCurrentWidget(self.exam_button if groups else self.lbl_exam_empty)
        self.lbl_exam_note.setVisible(ref == UNASSIGNED)     # ★ 미분류: its photos have no patient
        self.btn_open.setEnabled(bool(groups))

    def shortcut_photo(self):
        """The photo the main window starts on: the newest of the selected exam."""
        return review.newest_photo(self._images, self._exam)
