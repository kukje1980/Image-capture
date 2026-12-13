"""사진 관리 (0.13.51): 지운 사진 (휴지통) · 작업 기록 · 환자 고르기 (옮기기 · 합치기)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .. import edits
from .widgets import window_controls

MOVE_TO_UNASSIGNED = -1          # PatientPickDialog.ref: 미분류 (no patient)


def _when(text: str | None) -> str:
    return (text or "").replace("T", " ")[:16]


def _table(labels: list[str], stretch: int) -> QTableWidget:
    t = QTableWidget(0, len(labels))
    t.setHorizontalHeaderLabels(labels)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return t


class TrashDialog(QDialog):
    """파일 → 지운 사진…: the photos taken out of the list — [복원] puts the picked ones (none picked: nothing)
    back to their patient with their marks and notes, [완전히 지우기] and [휴지통 비우기] let them go
    for good (the files on the disk are never touched)."""

    def __init__(self, db, parent=None, log=None):
        super().__init__(parent)
        self.db, self.log = db, log
        self.restored: list[int] = []                 # image ids put back while the window was open
        self.setWindowTitle("지운 사진 (휴지통)")
        window_controls(self, 900, 520)  # (0.13.73) – □ ✕ · no larger than the screen
        lay = QVBoxLayout(self)
        self.lbl = QLabel("")
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        self.table = _table(["사진", "환자", "검사일", "눈", "지운 시각", "사유"], 5)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setIconSize(QSize(64, 48))
        self.table.itemSelectionChanged.connect(self._sync)
        self.table.itemDoubleClicked.connect(lambda *_: self.restore_picked())
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.b_restore = QPushButton("복원")
        self.b_restore.setObjectName("primary")
        self.b_restore.setToolTip("고른 사진을 원래 환자 · 원래 검사일로 되돌립니다 (핀 · 메모 · 표시도 그대로) — 더블클릭도 같습니다")
        self.b_restore.clicked.connect(self.restore_picked)
        self.b_purge = QPushButton("완전히 지우기")
        self.b_purge.setToolTip("고른 사진을 휴지통에서도 지웁니다 — 되돌릴 수 없습니다 (원본 파일은 지우지 않습니다)")
        self.b_purge.clicked.connect(self.purge_picked)
        self.b_empty = QPushButton("휴지통 비우기")
        self.b_empty.setObjectName("plain")
        self.b_empty.clicked.connect(self.empty)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        for b in (self.b_restore, self.b_purge, self.b_empty):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.fill()

    def fill(self) -> None:
        self.rows = list(self.db.list_trash())
        self.table.clearSelection()          # (the rows are other photos now: nothing stays picked —
        self.table.setCurrentItem(None)      #  with the old current row kept, picking it again unpicked it)
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            who = " ".join(t for t in (r["patient_id"], r["patient_name"]) if t) or "미분류"
            first = QTableWidgetItem("")
            pix = QPixmap(r["thumb_path"] or "")
            if not pix.isNull():
                first.setIcon(QIcon(pix))
            self.table.setItem(i, 0, first)
            for j, v in enumerate((who, r["exam_date"] or "날짜 없음", r["laterality"] or "", _when(r["deleted_at"]),
                                   r["reason"] or ""), 1):
                self.table.setItem(i, j, QTableWidgetItem(v))
            self.table.setRowHeight(i, 54)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, 76)
        self.lbl.setText(f"지운 사진 {len(self.rows)}장 — 고르고 [복원]을 누르면 원래 환자에게 돌아갑니다. "
                         "여기 있는 동안은 원본 파일도 그대로입니다." if self.rows else "지운 사진이 없습니다.")
        self._sync()

    def picked(self) -> list[int]:
        return [self.rows[i]["id"] for i in sorted({x.row() for x in self.table.selectedIndexes()})]

    def _sync(self) -> None:
        some = bool(self.picked())
        self.b_restore.setEnabled(some)
        self.b_purge.setEnabled(some)
        self.b_empty.setEnabled(bool(self.rows))

    def _who(self, ids: list[int]) -> tuple[str, str]:
        rows = [r for r in self.rows if r["id"] in ids]
        names = {(r["patient_id"] or "", r["patient_name"] or "") for r in rows}
        return next(iter(names)) if len(names) == 1 else ("", f"환자 {len(names)}명")

    def restore_picked(self) -> int:
        ids = self.picked()
        if not ids:
            return 0
        who = self._who(ids)
        out = self.db.restore_trash(ids)
        back = list(out.get("restored") or [])
        self.restored += back
        if self.log is not None and (back or out.get("skipped")):
            self.log("사진 복원", who[0], who[1], len(back),
                     f"다시 가져와 이미 있는 사진 {out['skipped']}장" if out.get("skipped") else "")
        self.fill()
        text = f"{len(back)}장을 복원했습니다."
        if out.get("skipped"):
            text += f" {out['skipped']}장은 그사이 다시 가져와 이미 목록에 있습니다."
        self.lbl.setText(text)
        return len(back)

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "완전히 지우기", text) == QMessageBox.StandardButton.Yes

    def purge_picked(self) -> int:
        ids = self.picked()
        if not ids or not self._confirm(f"고른 사진 {len(ids)}장을 휴지통에서도 지울까요?\n되돌릴 수 없습니다 "
                                        "(원본 파일은 지우지 않습니다)."):
            return 0
        who = self._who(ids)
        n = self.db.purge_trash(ids)
        if self.log is not None and n:
            self.log("사진 완전히 지우기", who[0], who[1], n, "")
        self.fill()
        return n

    def empty(self) -> int:
        if not self.rows or not self._confirm(f"휴지통의 사진 {len(self.rows)}장을 모두 지울까요?\n되돌릴 수 없습니다 "
                                              "(원본 파일은 지우지 않습니다)."):
            return 0
        n = self.db.purge_trash(None)
        if self.log is not None and n:
            self.log("휴지통 비우기", "", "", n, "")
        self.fill()
        return n


class ActivityDialog(QDialog):
    """파일 → 작업 기록…: what was removed, put back, moved, merged, exported and sent — when, whose,
    how many, from which computer. To read only: nothing here is changed or taken off."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("작업 기록")
        window_controls(self, 980, 560)  # (0.13.73) – □ ✕ · no larger than the screen
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("찾기 — 작업 (삭제 · 전송 …), 환자 ID · 이름")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.fill)
        top.addWidget(self.search, 1)
        self.lbl = QLabel("")
        top.addWidget(self.lbl)
        lay.addLayout(top)
        self.table = _table(["시각", "작업", "환자", "사진", "내용", "컴퓨터"], 4)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.fill()

    def fill(self, *_) -> None:
        self.rows = list(self.db.list_activity(1000, self.search.text().strip()))
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            who = " ".join(t for t in (r["patient_id"], r["patient_name"]) if t)
            for j, v in enumerate((_when(r["at"]), r["action"], who, f"{r['n']}장" if r["n"] else "",
                                   r["detail"] or "", r["host"] or "")):
                self.table.setItem(i, j, QTableWidgetItem(v))
        self.table.resizeColumnsToContents()
        self.lbl.setText(f"{len(self.rows)}건" if self.rows else "기록이 없습니다")


class PatientPickDialog(QDialog):
    """A patient to move photos to, or to merge a patient into: the patients found by ID · name ·
    생년월일, 미분류 (``allow_unassigned``) and a patient made here (``allow_new``). ``ref`` after
    ``exec()``: ``patients.id`` or ``MOVE_TO_UNASSIGNED``."""

    def __init__(self, db, parent=None, *, title: str = "환자 고르기", text: str = "", exclude=None,
                 allow_unassigned: bool = False, allow_new: bool = False, ok_text: str = "고르기"):
        super().__init__(parent)
        self.db, self.exclude = db, exclude
        self.allow_unassigned = allow_unassigned
        self.ref = None
        self.setWindowTitle(title)
        window_controls(self, 720, 520)  # (0.13.73) – □ ✕ · no larger than the screen
        lay = QVBoxLayout(self)
        if text:
            lbl = QLabel(text)
            lbl.setWordWrap(True)
            lay.addWidget(lbl)
        self.search = QLineEdit()
        self.search.setPlaceholderText("환자 찾기 — ID · 이름 · 생년월일")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.fill)
        lay.addWidget(self.search)
        self.table = _table(["환자 ID", "이름", "생년월일", "성별", "사진", "최근 검사"], 1)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._sync)
        self.table.itemDoubleClicked.connect(lambda *_: self._ok())
        lay.addWidget(self.table, 1)
        self.new_id, self.new_name = QLineEdit(), QLineEdit()
        if allow_new:
            row = QHBoxLayout()
            row.addWidget(QLabel("목록에 없으면 새 환자:"))
            self.new_id.setPlaceholderText("환자 ID")
            self.new_name.setPlaceholderText("이름")
            self.b_new = QPushButton("새 환자로")
            self.b_new.clicked.connect(self._make_new)
            self.new_id.textChanged.connect(self._sync)
            for w in (self.new_id, self.new_name, self.b_new):
                row.addWidget(w)
            lay.addLayout(row)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_ok = QPushButton(ok_text)
        self.b_ok.setObjectName("primary")
        self.b_ok.clicked.connect(self._ok)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        row.addWidget(self.b_ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.fill()
        self.search.setFocus()

    def fill(self, *_) -> None:
        text = self.search.text().strip()
        self.refs: list[int] = []
        entries = []
        if self.allow_unassigned and self.exclude != MOVE_TO_UNASSIGNED and not text:
            entries.append((MOVE_TO_UNASSIGNED, ("★ 미분류", "환자를 정하지 않음", "", "", "", "")))
        for p in self.db.list_patients(text):
            if p["id"] == self.exclude:
                continue
            entries.append((p["id"], (p["patient_id"], p["name"] or "", p["birth_date"] or "",
                                      {"M": "남", "F": "여", "O": "기타"}.get(p["sex"] or "", ""),
                                      f"{p['n_images']}장", p["last_exam"] or "")))
        self.table.setRowCount(len(entries))
        for i, (ref, cells) in enumerate(entries):
            self.refs.append(ref)
            for j, v in enumerate(cells):
                self.table.setItem(i, j, QTableWidgetItem(v))
        self.table.resizeColumnsToContents()
        if len(entries) == 1:
            self.table.selectRow(0)
        self._sync()

    def picked(self):
        rows = sorted({x.row() for x in self.table.selectedIndexes()})
        return self.refs[rows[0]] if rows else None

    def _sync(self) -> None:
        self.b_ok.setEnabled(self.picked() is not None)
        if hasattr(self, "b_new"):
            self.b_new.setEnabled(bool(self.new_id.text().strip()))

    def _ok(self) -> None:
        ref = self.picked()
        if ref is not None:
            self.ref = ref
            self.accept()

    def _make_new(self) -> None:
        try:
            ref, _created = edits.new_patient(self.db, patient_id=self.new_id.text(), name=self.new_name.text())
        except edits.EditError as exc:
            QMessageBox.warning(self, "새 환자", str(exc))
            return
        if ref == self.exclude:
            QMessageBox.information(self, "새 환자", "지금 그 환자입니다.")
            return
        self.ref = ref
        self.accept()
