"""Dialogs: image ↔ patient assignment, patient edit, settings."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from .. import edits
from ..config import ACTIONS, Settings, WatchFolder
from ..db import Database
from ..extract.filename_meta import filename_meta
from ..extract.normalize import norm_date
from ..models import FIELD_LABELS, META_FIELDS, MODALITY_LABELS, SOURCE_LABELS, source_label  # noqa: F401
from ..profiles import AUTO, PROFILES, get_profile
from . import brief_tips, theme
from .widgets import window_controls

EYES = [("", "-"), ("OD", "OD (우안)"), ("OS", "OS (좌안)"), ("OU", "OU (양안)")]
SEXES = [("", "-"), ("M", "남"), ("F", "여"), ("O", "기타")]
ACTION_LABELS = {"copy": "복사 (원본 유지)", "move": "이동", "reference": "원본 위치 참조"}


# 설정 → 파일명 · 정보 파일 → 일/월 순서를 알 수 없는 날짜 (Settings.date_order; normalize.DATE_ORDERS)
DATE_ORDER_LABELS = (("auto", "읽지 않음 — 파일 시각을 쓰고 가져오기 기록에 확인 필요 (처음 설정 · 점 10.03.2026은 일.월.연)"),
                     ("dmy", "일/월/연 — 03/10/2026 = 2026년 10월 3일"),
                     ("mdy", "월/일/연 (미국식) — 03/10/2026 = 2026년 3월 10일"))


# 설정 → 일반 → 환자를 열면 (Settings.open_view)
OPEN_VIEWS = (("odos", "Simple — 최신 OD | OS 두 장을 나란히, 아래 사진 목록(날짜 책갈피)에서 미리 보고 클릭으로 고정"),
              ("grid", "16장 보기 — 사진 16장을 한 화면에 (VK-2 방식), 골라서 [Multi]로 고른 사진만 보기"))


# 설정 → 일반 → 환자를 열면 사진 목록은 (Settings.open_book): the 날짜 책갈피 the photo list opens on
OPEN_BOOKS = (("all", "전체 — 모든 검사일의 사진을 한꺼번에, 화면에는 가장 최근 사진 (처음 설정)"),
              ("latest", "최신 검사 — 가장 최근 검사일(오늘 찍었으면 오늘)의 사진만"))


# 설정 → 일반 → 켤 때 창 (Settings.start_window, 0.13.47): how the program's window comes up
START_WINDOWS = (("full", "화면 전체 — 제목 표시줄 · 작업 표시줄까지 가림 (F11: 창 ↔ 화면 전체)"),
                 ("max", "최대화 — 화면을 채우고 작업 표시줄은 보임"),
                 ("normal", "창 — 1600 × 960"))




# 설정 → 일반 → 유두 모양 한 장 추정 (Settings.disc3d_method): 녹내장 분석 → 디스크 C/D · 3D opens on this one
# (its lines of equal depth, the cup put on one of them, and the surface turned in 3D)
DISC3D_METHODS = (("hybrid", "하이브리드 — 경계는 혈관 꺾임, 혈관이 없는 쪽과 바닥 모양은 밝기"),
                  ("vessels", "혈관 꺾임 — 혈관이 꺾이는 곳 = 컵 경계 (색은 쓰지 않음)"),
                  ("pallor", "밝기 — 창백한 곳 = 깊은 곳"))


# 설정 → 일반 → 유두 모양 두 장 스테레오 (Settings.disc3d_stereo_method): … and the stereo depth on this one
DISC3D_STEREO_METHODS = (("parallax_vessels", "시차 + 혈관 꺾임 — 깊이는 시차, 컵 경계는 혈관이 꺾이는 곳"),
                         ("parallax", "시차 — 두 사진의 시차로 계산한 깊이 그대로"))


def _combo(items, current) -> QComboBox:
    cb = QComboBox()
    for key, label in items:
        cb.addItem(label, key)
    i = cb.findData(current or "")
    cb.setCurrentIndex(max(i, 0))
    return cb


class ImageDialog(QDialog):
    """Assign an image to a patient and correct its exam fields. ``others`` (0.13.89, 어느 사진에?): how many
    other photos the edit is for as well — they get the fields changed here, and only those (``apply``)."""

    FIELDS = ("patient_id", "name", "birth_date", "sex", "exam_date", "exam_time", "laterality", "modality", "note")

    def __init__(self, db: Database, image, parent=None, *, others: int = 0):
        super().__init__(parent)
        self.db = db
        self.image = image
        self.others = int(others)
        self.setWindowTitle("사진 정보 수정 · 환자 지정")
        self.setMinimumWidth(520)
        meta = json.loads(image["meta_json"] or "{}")
        sources = meta.get("sources", {})
        patient = db.get_patient(image["patient_ref"]) if image["patient_ref"] else None

        form = QFormLayout()
        self.pid = QComboBox()
        self.pid.setEditable(True)
        ids = [(r["patient_id"], r["name"] or "") for r in db.list_patients()]
        self.pid.addItem("")
        for pid, name in ids:
            self.pid.addItem(f"{pid}", pid)
        self.pid.setCompleter(QCompleter([p for p, _ in ids]))
        self.pid.setCurrentText(patient["patient_id"] if patient else (meta.get("patient_id") or ""))
        self.pid.currentTextChanged.connect(self._fill_patient)
        self.name = QLineEdit(patient["name"] if patient and patient["name"] else (meta.get("name") or ""))
        self.birth = QLineEdit((patient["birth_date"] if patient else None) or (meta.get("birth_date") or ""))
        self.birth.setPlaceholderText("YYYY-MM-DD")
        self.sex = _combo(SEXES, (patient["sex"] if patient else None) or meta.get("sex"))
        self.exam_date = QLineEdit(image["exam_date"] or "")
        self.exam_date.setPlaceholderText("YYYY-MM-DD")
        self.exam_time = QLineEdit(image["exam_time"] or "")
        self.eye = _combo(EYES, image["laterality"])
        self.modality = _combo([("", "-")] + list(MODALITY_LABELS.items()), image["modality"])
        self.note = QLineEdit(image["note"] or "")

        def row(label, w, field):
            src = source_label(sources.get(field))
            if src:
                w.setToolTip(f"추출 근거: {src}")
                label = f"{label}  ·  {src}"
            form.addRow(label, w)

        row("환자 ID", self.pid, "patient_id")
        row("이름", self.name, "name")
        row("생년월일", self.birth, "birth_date")
        row("성별", self.sex, "sex")
        row("검사일", self.exam_date, "exam_date")
        row("검사 시각", self.exam_time, "exam_time")
        row("눈", self.eye, "laterality")
        row("촬영 종류", self.modality, "modality")
        form.addRow("메모", self.note)

        lay = QVBoxLayout(self)
        hint = QLabel("환자 ID를 비우면 ★ 미분류로 남습니다.")
        hint.setStyleSheet(f"color:{theme.TEXT3}")
        lay.addWidget(hint)
        lay.addLayout(form)
        orig = QLabel(f"원본: {image['original_path'] or ''}")
        orig.setWordWrap(True)
        orig.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        orig.setStyleSheet(f"color:{theme.TEXT3}; font-size:11px")
        lay.addWidget(orig)
        if self.others:
            self.lbl_scope = QLabel(f"{self.others + 1}장에 적용 — 여기서 바꾼 항목만 다른 {self.others}장에도 씁니다 "
                                    "(바꾸지 않은 항목은 사진마다 그대로)")
            self.lbl_scope.setWordWrap(True)
            self.lbl_scope.setStyleSheet(f"color:{theme.TEXT2}")
            lay.addWidget(self.lbl_scope)
        self._initial = self.values()
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")     # the blue button
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("확인")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _fill_patient(self, text: str) -> None:
        row = self.db.find_patient(text.strip())
        if row is not None:
            self.name.setText(row["name"] or "")
            self.birth.setText(row["birth_date"] or "")
            i = self.sex.findData(row["sex"] or "")
            self.sex.setCurrentIndex(max(i, 0))

    def _accept(self) -> None:
        for w, kind in ((self.birth, "date"), (self.exam_date, "date")):
            t = w.text().strip()
            if t and not norm_date(t):
                QMessageBox.warning(self, "날짜 형식", f"날짜를 YYYY-MM-DD 형식으로 입력하세요: {t}")
                return
        self.accept()

    def values(self) -> dict:
        """What the window says now (edits.edit_image's keywords)."""
        return {"patient_id": self.pid.currentText(), "name": self.name.text(), "birth_date": self.birth.text(),
                "sex": self.sex.currentData() or None, "exam_date": self.exam_date.text(),
                "exam_time": self.exam_time.text(), "laterality": self.eye.currentData() or None,
                "modality": self.modality.currentData() or None, "note": self.note.text()}

    def changed(self) -> list[str]:
        """The fields changed since the window opened — what the other photos get (``apply``)."""
        now = self.values()
        return [k for k in self.FIELDS if now[k] != self._initial[k]]

    def apply(self, others=()) -> int | None:
        """Write the dialog's values; returns the image's patient ref (edits.edit_image). ``others``: the other
        photos' ids — each gets the fields changed here, the rest as it has them (edits.edit_images)."""
        others = [i for i in others if i != self.image["id"]]
        if others:
            return edits.edit_images(self.db, self.image["id"], others, self.changed(), **self.values())
        return edits.edit_image(self.db, self.image["id"], **self.values())


class PatientDialog(QDialog):
    def __init__(self, db: Database, patient, parent=None):
        super().__init__(parent)
        self.db, self.patient = db, patient
        self.setWindowTitle("환자 정보 수정")
        form = QFormLayout()
        self.pid = QLineEdit(patient["patient_id"])
        self.name = QLineEdit(patient["name"] or "")
        self.birth = QLineEdit(patient["birth_date"] or "")
        self.birth.setPlaceholderText("YYYY-MM-DD")
        self.sex = _combo(SEXES, patient["sex"])
        self.note = QLineEdit(patient["note"] or "")
        for label, w in (("환자 ID", self.pid), ("이름", self.name), ("생년월일", self.birth),
                         ("성별", self.sex), ("메모", self.note)):
            form.addRow(label, w)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")     # the blue button
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("확인")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _accept(self) -> None:
        pid = self.pid.text().strip()
        if not pid:
            QMessageBox.warning(self, "환자 ID", "환자 ID는 비울 수 없습니다.")
            return
        birth = self.birth.text().strip()
        if birth and not norm_date(birth):
            QMessageBox.warning(self, "날짜 형식", "생년월일을 YYYY-MM-DD 형식으로 입력하세요.")
            return
        values = dict(patient_id=pid, name=self.name.text(), birth_date=birth, sex=self.sex.currentData() or None,
                      note=self.note.text())
        try:
            self.merged_into = edits.edit_patient(self.db, self.patient["id"], **values)
        except edits.PatientConflict as exc:
            ok = QMessageBox.question(
                self, "환자 병합",
                f"환자 ID '{pid}' ({exc.other['name'] or '이름 없음'})가 이미 있습니다. 그 환자와 합칠까요?")
            if ok != QMessageBox.StandardButton.Yes:
                return
            self.merged_into = edits.edit_patient(self.db, self.patient["id"], **values, merge=True)
        self.accept()


class PatientInputDialog(QDialog):
    """환자 → 환자 입력 (Ctrl+N · VK-2 INPUT DATA): a patient typed in by hand — ``ref`` is the patient
    to open, ``created`` whether it is new. An ID that is registered already shows that patient (its
    fields are not changed here) and opens it."""

    def __init__(self, db: Database, parent=None, preset: dict | None = None, title: str = "환자 입력",
                 lead: str = ""):
        super().__init__(parent)
        self.db, self.ref, self.created = db, None, False
        self._typed = None                 # what was typed, kept while a registered patient is shown
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        form = QFormLayout()
        self.pid, self.name, self.birth, self.note = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        self.pid.setPlaceholderText("차트 번호 (필수)")
        self.birth.setPlaceholderText("YYYY-MM-DD 또는 19800101")
        self.sex = _combo(SEXES, "")
        for label, w in (("환자 ID", self.pid), ("이름", self.name), ("생년월일", self.birth),
                         ("성별", self.sex), ("메모", self.note)):
            form.addRow(label, w)
        self.lbl_hint = QLabel("")
        self.lbl_hint.setObjectName("caption")
        self.lbl_hint.setWordWrap(True)
        lay = QVBoxLayout(self)
        if lead:                           # (EMR 화면에서 읽은 환자 — 맞는지 확인하세요)
            head = QLabel(lead)
            head.setWordWrap(True)
            lay.addWidget(head)
        lay.addLayout(form)
        lay.addWidget(self.lbl_hint)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.btn_ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.btn_ok.setObjectName("primary")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.pid.textChanged.connect(self._on_id)
        preset = preset or {}
        self._show(preset.get("name"), preset.get("birth_date"), preset.get("sex"), "")
        self.pid.setText(preset.get("patient_id") or "")
        self._on_id(self.pid.text())

    def _fields(self) -> tuple:
        return self.name.text(), self.birth.text(), self.sex.currentData() or "", self.note.text()

    def _show(self, name, birth, sex, note) -> None:
        self.name.setText(name or "")
        self.birth.setText(birth or "")
        self.sex.setCurrentIndex(max(self.sex.findData(sex or ""), 0))
        self.note.setText(note or "")

    def _on_id(self, text: str) -> None:
        """The ID as it is typed: a registered patient is shown as it is (and opened by 확인)."""
        pid = text.strip()
        row = self.db.find_patient(pid) if pid else None
        if row is not None:
            if self._typed is None:
                self._typed = self._fields()
            self._show(row["name"], row["birth_date"], row["sex"], row["note"])
            self.lbl_hint.setText(f"이미 등록된 환자입니다 — [환자 열기]를 누르면 이 환자를 엽니다. "
                                  f"정보를 고치려면 환자 → 환자 정보 수정")
            self.lbl_hint.setStyleSheet(f"color: {theme.ORANGE};")
        else:
            if self._typed is not None:
                self._show(*self._typed)
                self._typed = None
            self.lbl_hint.setText("새 환자로 등록하고 엽니다 — 이어서 [사진 가져오기]로 넣는 사진을 이 환자로 지정할 수 있습니다"
                                  if pid else "환자 ID(차트 번호)를 적으세요. 이름 · 생년월일 · 성별은 비워도 됩니다")
            self.lbl_hint.setStyleSheet("")
        for w in (self.name, self.birth, self.sex, self.note):
            w.setEnabled(row is None)
        self.btn_ok.setText("환자 열기" if row is not None else "등록")
        self.btn_ok.setEnabled(bool(pid))

    def _accept(self) -> None:
        if not self.pid.text().strip():
            QMessageBox.warning(self, "환자 ID", "환자 ID는 비울 수 없습니다.")
            return
        name, birth, sex, note = self._fields()
        try:
            self.ref, self.created = edits.new_patient(self.db, patient_id=self.pid.text(), name=name,
                                                       birth_date=birth, sex=sex or None, note=note)
        except edits.EditError as exc:
            QMessageBox.warning(self, "환자 입력", str(exc))
            return
        self.accept()


def _scrolled(page: QWidget) -> QScrollArea:
    """A page of 설정 in a scroll area of its own (0.13.73): the window can be made as small as a laptop's screen."""
    area = QScrollArea()
    area.setObjectName("settingsPage")
    area.setWidget(page)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    return area


class SettingsDialog(QDialog):
    COLS = ("경로", "카메라 프로필", "하위 폴더", "처리 방식", "폴링(네트워크)", "사용")

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("설정")
        tabs = QTabWidget()

        # -- watch folders ------------------------------------------------------
        w1 = QWidget()
        l1 = QVBoxLayout(w1)
        l1.addWidget(QLabel("사진이 저장되는 폴더를 등록하면, 새 파일이 들어올 때 자동으로 가져옵니다.\n"
                            "RetiCam: 장비 PC의 저장 폴더(예: \\\\장비IP\\D\\reticam, 네트워크면 '폴링' 체크),  "
                            "APOLLO: PatientCapture,  VK-2: Export Tool / DICOM 폴더."))
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        l1.addWidget(self.table)
        btns = QHBoxLayout()
        add = QPushButton("폴더 추가…")
        add.clicked.connect(self._add_folder)
        rem = QPushButton("선택 삭제")
        rem.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        btns.addWidget(add)
        btns.addWidget(rem)
        btns.addStretch()
        l1.addLayout(btns)
        for f in settings.watch_folders:
            self._add_row(f)
        tabs.addTab(w1, "감시 폴더")

        # -- general ------------------------------------------------------------
        w2 = QWidget()
        f2 = QFormLayout(w2)
        lib = QHBoxLayout()
        self.library = QLineEdit(str(settings.library))
        b = QPushButton("찾아보기…")
        b.clicked.connect(self._pick_library)
        lib.addWidget(self.library)
        lib.addWidget(b)
        f2.addRow("라이브러리 폴더 (DB·사본)", lib)
        self.watch_start = QCheckBox("프로그램 시작 시 폴더 감시 시작 (자동 가져오기)")
        self.watch_start.setChecked(settings.watch_on_startup)
        f2.addRow("", self.watch_start)
        self.auto_detect = QCheckBox("장비 폴더 자동 찾기 (RetiCam: reticam·레티캠, APOLLO: MicroClearClient)")
        self.auto_detect.setChecked(settings.auto_detect)
        f2.addRow("", self.auto_detect)
        inbox = QHBoxLayout()
        self.inbox = QLineEdit(str(settings.inbox))
        b2 = QPushButton("찾아보기…")
        b2.clicked.connect(lambda: self._pick_dir(self.inbox, "가져오기 폴더 선택"))
        inbox.addWidget(self.inbox)
        inbox.addWidget(b2)
        f2.addRow("가져오기 폴더 (넣으면 자동으로 가져옴)", inbox)
        self.redetect = False
        b3 = QPushButton("지금 장비 폴더 다시 찾기")
        b3.clicked.connect(self._redetect)
        f2.addRow("", b3)
        self.stable = QDoubleSpinBox()
        self.stable.setRange(0.2, 30)
        self.stable.setSuffix(" 초")
        self.stable.setValue(settings.stable_seconds)
        f2.addRow("파일 쓰기 완료 대기", self.stable)
        self.rescan = QSpinBox()
        self.rescan.setRange(0, 3600)
        self.rescan.setSuffix(" 초 (0 = 끔)")
        self.rescan.setValue(settings.rescan_seconds)
        f2.addRow("누락 확인 재검사 주기", self.rescan)
        self.opengl = _combo([("auto", "자동"), ("desktop", "그래픽카드 OpenGL"),
                              ("software", "소프트웨어 렌더링 (호환 모드)")], settings.opengl)
        f2.addRow("3D 렌더링 (재시작 필요)", self.opengl)
        self.start_window = _combo(START_WINDOWS, settings.start_window)
        self.start_window.setToolTip("프로그램을 켤 때 창의 모양 — 다음에 켤 때부터 적용됩니다\n"
                                     "화면 전체 (처음 설정): 창 제목과 작업 표시줄 없이 화면 전체를 씁니다. 메뉴 줄 오른쪽 끝의\n"
                                     "— (최소화) · ❐ (창으로) · ✕ (종료) 단추, 또는 F11 / 보기 → 화면 전체로 창과 오갑니다.\n"
                                     "최대화: 화면을 채우되 작업 표시줄과 창 제목은 그대로 보입니다.")
        f2.addRow("켤 때 창", self.start_window)
        # (anything but Simple — an older "overview" — is 16장 보기, as the main window reads it)
        self.open_view = _combo(OPEN_VIEWS, "odos" if settings.open_view == "odos" else "grid")
        self.open_view.setToolTip("환자 목록에서 환자를 열 때 처음 나오는 화면\n"
                                  "Simple (처음 설정): 최신 OD(왼쪽) · OS(오른쪽) 두 장 — 아래 사진 목록은 날짜 책갈피로 나뉘고\n"
                                  "(휠로 넘김), 사진에 마우스를 올리면 위에 미리 보이며 클릭하면 고정(번호)됩니다.\n"
                                  "여러 장을 고정하면 그 수만큼 화면이 나뉘고, 다시 클릭하면 빠집니다.\n"
                                  "16장 보기 (VK-2 방식): 사진 16장을 한 화면에 — 클릭해 고르고(번호) 왼쪽 툴바의\n"
                                  "[Multi]를 누르면 고른 사진만 보고, 다시 [Multi]를 누르면 16장으로 돌아옵니다.\n"
                                  "위 큰 사진을 더블클릭하면 그 사진을 크게 봅니다(Detail).")
        f2.addRow("환자를 열면", self.open_view)
        self.open_view.setEnabled(bool(settings.multi_view))     # (16장 보기: 화면 · 툴바 탭에서 켠 뒤에)
        self.open_book = _combo(OPEN_BOOKS, "all" if settings.open_book == "all" else "latest")
        self.open_book.setToolTip("환자를 열 때 아래 사진 목록이 먼저 보여 주는 날짜 책갈피\n"
                                  "전체 (처음 설정): 모든 검사일의 사진을 한 목록에.\n"
                                  "최신 검사: 가장 최근 검사일의 사진만 — 다른 날짜는 책갈피나 휠로 넘깁니다.\n"
                                  "위의 큰 화면에는 어느 쪽이든 가장 최근 OD | OS가 나옵니다.")
        f2.addRow("환자를 열면 사진 목록은", self.open_book)
        self.disc3d_method = _combo(DISC3D_METHODS, settings.disc3d_method)
        self.disc3d_method.setToolTip("녹내장 분석 → 디스크 C/D · 3D와 Detail의 유두 3D에서 사진 한 장의 모양을 이 방법으로 추정합니다\n"
                                      "(하이브리드가 처음 설정) — 등고선 · 컵 자동 맞춤 · 3D로 돌려 보는 표면이 이 모양입니다.\n"
                                      "창에서는 언제나 밝기 · 혈관 꺾임 · 하이브리드를 바꿔 볼 수 있고, [셋 나란히 비교]로 함께\n"
                                      "볼 수 있습니다. 두 장 스테레오에는 쓰이지 않습니다.")
        f2.addRow("유두 모양 한 장 추정", self.disc3d_method)
        self.disc3d_stereo_method = _combo(DISC3D_STEREO_METHODS, settings.disc3d_stereo_method)
        self.disc3d_stereo_method.setToolTip("녹내장 분석 → 디스크 C/D · 3D의 2장 스테레오(같은 날 같은 눈의 두 장)를 처음에 이 방법으로\n"
                                             "그립니다 (시차 + 혈관 꺾임이 처음 설정). 창에서는 언제나 시차 · 시차 + 혈관 꺾임을\n"
                                             "바꿔 볼 수 있고, [둘 나란히 비교]로 함께 볼 수 있습니다.")
        f2.addRow("유두 모양 두 장 스테레오", self.disc3d_stereo_method)
        # what is written on the photos of the photo list (also 보기 → 사진 목록 표시)
        self.thumb_date = QCheckBox("날짜")
        self.thumb_date.setChecked(bool(settings.thumb_date))
        self.thumb_kind = QCheckBox("종류 (컬러 · 몽타주 …)")
        self.thumb_kind.setChecked(bool(settings.thumb_kind))
        thumb_row = QHBoxLayout()
        thumb_row.addWidget(self.thumb_date)
        thumb_row.addWidget(self.thumb_kind)
        thumb_row.addStretch(1)
        f2.addRow("사진 목록의 사진 위에 표시", thumb_row)
        # 병원: at the top of what is printed for patients (환자용 한 장 요약) and the 대기실 화면
        self.clinic_name = QLineEdit(settings.clinic_name)
        self.clinic_name.setPlaceholderText("예: ○○안과의원 — 비워 두면 넣지 않습니다")
        f2.addRow("병원 이름", self.clinic_name)
        self.clinic_info = QLineEdit(settings.clinic_info)
        self.clinic_info.setPlaceholderText("예: 02-000-0000 · 서울시 ○○구")
        f2.addRow("전화 · 주소", self.clinic_info)
        logo_row = QHBoxLayout()
        self.clinic_logo = QLineEdit(settings.clinic_logo)
        self.clinic_logo.setPlaceholderText("로고 그림 파일 (PNG · JPG) — 없으면 이름만")
        b_logo = QPushButton("찾아보기…")
        b_logo.clicked.connect(lambda: self._pick_logo())
        logo_row.addWidget(self.clinic_logo, 1)
        logo_row.addWidget(b_logo)
        f2.addRow("로고", logo_row)
        # 내보내기 (사진 오른쪽 클릭 → 내보내기): the format, the file name and the folder
        from .. import exportphoto
        self.export_format = _combo([(k, f[0]) for k, f in exportphoto.FORMATS.items()],
                                    exportphoto.fmt_key(settings.export_format))
        f2.addRow("내보내기 — 사진 형식", self.export_format)
        self.export_name = QLineEdit(settings.export_name)
        self.export_name.setPlaceholderText(exportphoto.DEFAULT_NAME)
        brief_tips.keep_whole(self.export_name)    # (the words it takes: information, kept whole)
        self.export_name.setToolTip("쓸 수 있는 말: {id} 환자 ID · {name} 이름 · {date} 촬영일 · {time} 촬영 시각 · "
                                    "{eye} OD / OS · {kind} 종류 · {n} 사진 번호\n"
                                    "예: {id}_{name}_{date}_{eye} → 12345_홍길동_20250915_OD.jpg\n"
                                    "같은 이름이 있으면 _2, _3 …을 붙입니다 (덮어쓰지 않음)")
        f2.addRow("내보내기 — 파일 이름", self.export_name)
        ex_row = QHBoxLayout()
        self.export_dir = QLineEdit(settings.export_dir)
        self.export_dir.setPlaceholderText("비워 두면 내보낼 때마다 저장할 곳을 묻습니다")
        b_ex = QPushButton("찾아보기…")
        b_ex.clicked.connect(lambda: self._pick_export_dir())
        ex_row.addWidget(self.export_dir, 1)
        ex_row.addWidget(b_ex)
        f2.addRow("내보내기 — 폴더", ex_row)
        self.check_updates = QCheckBox("켤 때 새 버전이 있는지 확인 (내려받기 페이지만 봅니다 — 설치는 직접)")
        self.check_updates.setChecked(bool(settings.check_updates))
        f2.addRow("새 버전 알림", self.check_updates)
        tabs.addTab(w2, "일반")

        # -- screen · toolbar: what is on the toolbars (0.13.17) -----------------------------------
        from .toolbars import OPTIONAL, PROCBAR
        w7 = QWidget()
        l7 = QVBoxLayout(w7)
        self.multi_view = QCheckBox("Multi · 16장 보기 사용 — 왼쪽 툴바에 [Multi] 단추 (끄면 여러 장은 Simple에서 봅니다)")
        self.multi_view.setToolTip("끔 (처음 설정): 환자를 열면 Simple(최신 OD | OS) — 사진 목록을 클릭해 여러 장을 함께 봅니다.\n"
                                   "켬: [Multi] 단추와 16장 보기를 쓰고, 일반 탭의 「환자를 열면」에서 16장 보기를 고를 수 있습니다.")
        self.multi_view.setChecked(bool(settings.multi_view))
        self.multi_view.toggled.connect(self.open_view.setEnabled)
        l7.addWidget(self.multi_view)
        self.pseudo_af = QCheckBox("모의 자가형광(AF) 단추 사용 (시험) — 영상 처리 툴바의 Red-free 옆에 [모의 AF] 단추")
        self.pseudo_af.setToolTip("켜면 영상 처리 툴바와 영상 처리 메뉴에 [모의 AF]가 생깁니다 — 컬러 안저 사진을 자가형광(AF) 사진처럼 "
                                  "계산해 보여 줍니다.\n실제 AF 사진이 아닙니다: 컬러 사진에 보이지 않는 변화는 나오지 않습니다. 환자 설명 · "
                                  "교육용이며 판독 · 진단에 쓰지 마세요.\n사진에는 「모의 AF」가 적혀 나오고, 환자 기록에 새 사진으로 "
                                  "저장되지 않습니다.")
        self.pseudo_af.setChecked(bool(settings.pseudo_af))
        l7.addWidget(self.pseudo_af)
        self.detail_spots = QCheckBox("병변 자동 판정 사용 — Detail에 의심 부위 · 질환 의심 칸 (진단 아님)")
        self.detail_spots.setToolTip("끔 (처음 설정): Detail에는 황반 · 시신경 유두만 나오고, 사진을 자동으로 판정하지 않습니다.\n"
                                     "켬: 학습한 모델이 망막박리 · 미세동맥류 · 출혈 · 경성삼출물 · 면화반으로 본 곳을 확대하는 "
                                     "[Suspicious] 칸과 질환 의심 한 줄이 나옵니다 — 추정이며 진단이 아닙니다.")
        self.detail_spots.setChecked(bool(settings.detail_spots))
        l7.addWidget(self.detail_spots)
        l7.addWidget(QLabel("아래 영상 처리 툴바에 둘 단추 — 체크를 끄면 툴바와 영상 처리 메뉴에서 빠집니다."))
        grid7 = QGridLayout()
        hidden = set(settings.hidden_tools or ())
        self.tool_checks: dict[str, QCheckBox] = {}
        for i, spec in enumerate(sp for sp in PROCBAR if sp is not None and sp[0] not in OPTIONAL):
            cb = QCheckBox(spec[1])
            cb.setToolTip(spec[2])
            cb.setChecked(spec[0] not in hidden)
            self.tool_checks[spec[0]] = cb
            grid7.addWidget(cb, i // 4, i % 4)
        l7.addLayout(grid7)
        l7.addStretch(1)
        tabs.addTab(w7, "화면 · 툴바")

        # -- sharing (share.py) -----------------------------------------------------
        from .. import share
        w5 = QWidget()
        f5 = QFormLayout(w5)
        self.share_mode = _combo([
            (share.MODE_OFF, "이 컴퓨터에서만 사용"),
            (share.MODE_SERVER, "서버 — 이 컴퓨터의 자료를 다른 컴퓨터와 함께 사용"),
            (share.MODE_CLIENT, "서버에 연결 — 서버 컴퓨터의 자료를 사용")], settings.share_mode)
        f5.addRow("함께 쓰기", self.share_mode)
        self.share_port = QSpinBox()
        self.share_port.setRange(1024, 65535)
        self.share_port.setValue(settings.share_port)
        f5.addRow("포트 (서버)", self.share_port)
        self.server_url = QLineEdit(settings.server_url)
        self.server_url.setPlaceholderText(f"서버 컴퓨터의 주소 — 예: 192.168.0.10:{share.DEFAULT_PORT}")
        self.share_find = QPushButton("서버 찾기")
        self.share_find.setToolTip("같은 네트워크(같은 공유기)에서 서버로 켜진 안저 뷰어를 찾습니다 — 고르면 주소가 채워집니다")
        self.share_find.clicked.connect(self._find_servers)
        # the server's number known for an address (a server found, a connection tried): kept with it
        self._id_for = (share.normalize_url(settings.server_url), settings.server_id)
        url_row = QHBoxLayout()
        url_row.addWidget(self.server_url, 1)
        url_row.addWidget(self.share_find)
        f5.addRow("서버 주소 (연결)", url_row)
        self.share_key = QLineEdit(settings.share_key)
        self.share_key.setPlaceholderText("서버: 비워 두면 자동으로 만듭니다 · 연결: 서버의 접속 암호")
        f5.addRow("접속 암호", self.share_key)
        self.share_test = QPushButton("연결 시험")
        self.share_test.clicked.connect(self._test_share)
        f5.addRow("", self.share_test)
        self.share_info = QLabel()
        self.share_info.setWordWrap(True)
        self.share_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f5.addRow("", self.share_info)
        self.share_mode.currentIndexChanged.connect(self._share_changed)
        self._share_changed()
        tabs.addTab(w5, "공유")

        # -- DICOM (dicomnet.py): PACS 전송 · 워크리스트 ----------------------------------
        from .. import dicomnet
        w6 = QWidget()
        f6 = QFormLayout(w6)
        self.dicom_ae = QLineEdit(settings.dicom_ae)
        self.dicom_ae.setMaxLength(16)
        self.dicom_ae.setPlaceholderText("FUNDUSVIEWER")
        self.dicom_ae.setToolTip("이 프로그램의 이름(AE Title, 16자까지) — PACS와 워크리스트 서버에 등록되어 있어야 합니다")
        f6.addRow("이 프로그램의 AE Title", self.dicom_ae)

        def server(host: str, port: int, ae: str, tip: str):
            row = QHBoxLayout()
            e_host, e_port, e_ae = QLineEdit(host), QSpinBox(), QLineEdit(ae)
            e_host.setPlaceholderText("서버 주소 — 예: 192.168.0.20")
            e_port.setRange(1, 65535)
            e_port.setValue(int(port or 104))
            e_port.setToolTip("포트 (보통 104 또는 11112)")
            e_ae.setMaxLength(16)
            e_ae.setPlaceholderText("서버의 AE Title")
            test = QPushButton("연결 시험")
            test.setToolTip(tip)
            row.addWidget(e_host, 3)
            row.addWidget(QLabel("포트"))
            row.addWidget(e_port)
            row.addWidget(QLabel("AE Title"))
            row.addWidget(e_ae, 2)
            row.addWidget(test)
            return row, e_host, e_port, e_ae, test

        row, self.pacs_host, self.pacs_port, self.pacs_ae, b = server(
            settings.pacs_host, settings.pacs_port, settings.pacs_ae, "PACS에 연결되는지 확인합니다 (C-ECHO)")
        b.clicked.connect(lambda: self._test_dicom(self.pacs_host, self.pacs_port, self.pacs_ae, "PACS"))
        f6.addRow("PACS (사진 전송)", row)
        row, self.mwl_host, self.mwl_port, self.mwl_ae, b = server(
            settings.mwl_host, settings.mwl_port, settings.mwl_ae, "워크리스트 서버에 연결되는지 확인합니다 (C-ECHO)")
        b.clicked.connect(lambda: self._test_dicom(self.mwl_host, self.mwl_port, self.mwl_ae, "워크리스트 서버"))
        f6.addRow("워크리스트 서버", row)
        self.mwl_modality = QLineEdit(settings.mwl_modality)
        self.mwl_modality.setMaxLength(16)
        self.mwl_modality.setPlaceholderText("비우면 모든 검사")
        self.mwl_modality.setToolTip("워크리스트에서 이 Modality의 검사만 조회하고, 전송하는 사진의 Modality로 씁니다\n"
                                     "안저 사진: OP (Ophthalmic Photography) — 병원 전산에서 쓰는 값에 맞추세요 (예: XC · OT)")
        f6.addRow("Modality (검사 종류)", self.mwl_modality)
        self.mwl_own_station = QCheckBox("이 프로그램의 AE Title로 예약된 검사만 조회")
        self.mwl_own_station.setChecked(bool(settings.mwl_own_station))
        f6.addRow("", self.mwl_own_station)
        self.dicom_charset = _combo(list(dicomnet.CHARSETS), settings.dicom_charset)
        f6.addRow("한글 이름 문자셋", self.dicom_charset)
        self.dicom_sop = _combo([("op", "Ophthalmic Photography — PACS가 받지 않으면 Secondary Capture로"),
                                 ("sc", "Secondary Capture (모든 PACS가 받는 일반 영상)")], settings.dicom_sop)
        self.dicom_sop.setToolTip("JPEG · PNG 사진을 어떤 DICOM 영상으로 보낼지 — DICOM 파일로 들어온 사진은 그 파일 그대로 보냅니다")
        f6.addRow("JPEG · PNG 사진은", self.dicom_sop)
        self.dicom_jpeg = QCheckBox("JPEG 사진은 압축된 그대로 전송 (PACS가 받지 않으면 비압축으로)")
        self.dicom_jpeg.setChecked(bool(settings.dicom_jpeg))
        f6.addRow("", self.dicom_jpeg)
        self.dicom_institution = QLineEdit(settings.dicom_institution)
        self.dicom_institution.setPlaceholderText("전송하는 사진에 적을 병원 이름 (Institution Name)")
        f6.addRow("병원 이름", self.dicom_institution)
        self.dicom_info = QLabel("전송: 파일 → DICOM (PACS) · 사진 오른쪽 클릭 → DICOM 전송.  워크리스트: 환자 → 워크리스트 "
                                 "(Ctrl+L).<br>PACS · 워크리스트 서버 쪽에도 이 컴퓨터의 AE Title · IP 주소가 등록되어 있어야 합니다.")
        self.dicom_info.setWordWrap(True)
        self.dicom_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f6.addRow("", self.dicom_info)
        tabs.addTab(w6, "DICOM")

        # -- EMR 연동 (emrlink.py · ui/emr.py): the patient the hospital's EMR hands over -----------------
        from .. import emrlink
        from .emr import SCREEN_MODES
        w8 = QWidget()
        f8 = QFormLayout(w8)
        cmd = " ".join(f'"{c}"' if " " in c else c for c in emrlink.launch_command())
        how = QLabel(
            "병원 EMR이 보고 있는 환자를 이 프로그램으로 넘기는 방법입니다. EMR 업체에 아래 중 되는 것을 알려 주세요 — "
            "넘어온 환자는 등록되고 바로 열립니다 (이미 켜져 있으면 그 창에서).<br>"
            f"<b>① 실행 인자</b> (설정 필요 없음): <code>{cmd} 12345 홍길동 19800101 M</code><br>"
            "&nbsp;&nbsp;&nbsp;&nbsp;또는 <code>--patient-id 12345 --name 홍길동 --birth 19800101 --sex M</code> · "
            "환자 ID만 넘겨도 됩니다<br>"
            "<b>② URL</b>: <code>fundusviewer://open?id=12345&amp;name=홍길동&amp;birth=19800101&amp;sex=M</code> "
            "— 아래 [주소 등록]을 한 번 누른 뒤")
        how.setWordWrap(True)
        how.setTextFormat(Qt.TextFormat.RichText)
        how.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f8.addRow(how)
        url_row = QHBoxLayout()
        self.emr_url_btn = QPushButton("fundusviewer:// 주소 등록")
        self.emr_url_btn.setToolTip("이 Windows 사용자에게 fundusviewer:// 주소를 이 프로그램으로 연결합니다 (관리자 권한 필요 없음)")
        self.emr_url_btn.clicked.connect(lambda: self._emr_register(False))
        self.emr_url_off = QPushButton("등록 지우기")
        self.emr_url_off.clicked.connect(lambda: self._emr_register(True))
        self.emr_url_state = QLabel("")
        url_row.addWidget(self.emr_url_btn)
        url_row.addWidget(self.emr_url_off)
        url_row.addWidget(self.emr_url_state, 1)
        f8.addRow("② URL 주소", url_row)
        self.emr_http_port = QSpinBox()
        self.emr_http_port.setRange(0, 65535)
        self.emr_http_port.setSpecialValueText("쓰지 않음")
        self.emr_http_port.setValue(int(settings.emr_http_port or 0))
        self.emr_http_port.setToolTip("웹 EMR용: http://127.0.0.1:<포트>/open?id=12345&name=홍길동 을 호출하면 그 환자를 엽니다\n"
                                      "이 컴퓨터 안에서만 받습니다 (다른 컴퓨터에서는 접속되지 않음) · 예: 17800")
        f8.addRow("③ 로컬 주소 포트 (웹 EMR)", self.emr_http_port)
        folder_row = QHBoxLayout()
        self.emr_folder = QLineEdit(settings.emr_folder)
        self.emr_folder.setPlaceholderText("EMR이 환자 파일(txt · ini · json · csv · xml)을 쓰는 폴더 — 비우면 쓰지 않음")
        self.emr_folder.setToolTip("파일이 새로 생기거나 다시 쓰이면 그 환자를 엽니다. 내용 예:\n"
                                   "  12345,홍길동,19800101,M\n  또는  차트번호=12345 / 환자명=홍길동 (한 줄에 하나씩)\n"
                                   "  또는  {\"id\": \"12345\", \"name\": \"홍길동\"}")
        b = QPushButton("찾기…")
        b.clicked.connect(self._emr_pick_folder)
        folder_row.addWidget(self.emr_folder, 1)
        folder_row.addWidget(b)
        f8.addRow("④ 환자 파일 폴더", folder_row)
        self.emr_screen = _combo(SCREEN_MODES, settings.emr_screen)
        self.emr_screen.setToolTip("EMR 업체의 도움 없이: EMR 화면에 떠 있는 환자를 읽습니다 — 환자 → EMR 화면에서 환자 읽기 (F9)")
        f8.addRow("⑤ 화면 읽기", self.emr_screen)
        self.emr_window = QLineEdit(settings.emr_window)
        self.emr_window.setPlaceholderText("EMR 창 제목의 일부 (예: 의사랑 · 차트)")
        win_row = QHBoxLayout()
        b = QPushButton("열린 창에서 고르기…")
        b.clicked.connect(self._emr_pick_window)
        win_row.addWidget(self.emr_window, 1)
        win_row.addWidget(b)
        f8.addRow("EMR 창 제목", win_row)
        self.emr_pattern = QLineEdit(settings.emr_pattern)
        self.emr_pattern.setPlaceholderText(r"비우면 자동 (차트번호 · 환자명 · 생년월일 · 성별) — 예: (?P<id>\d+)\s+(?P<name>[가-힣]+)")
        self.emr_pattern.setToolTip("읽은 글자에서 환자를 찾는 정규식 — 묶음 이름: id (필수) · name · birth · sex\n"
                                    "비우면 「차트번호 12345 … 환자명 홍길동」 같은 표기를, 없으면 4 ~ 12자리 숫자와 그 뒤의 한글 이름을 찾습니다")
        f8.addRow("찾는 규칙 (정규식)", self.emr_pattern)
        from .emr import rect_of
        self._emr_rect = rect_of(settings.emr_rect)
        rect_row = QHBoxLayout()
        self.emr_rect_btn = QPushButton("영역 지정…")
        self.emr_rect_btn.setToolTip("글자 인식(OCR)이 읽을 화면 영역 — EMR 화면에서 환자 번호 · 이름이 나오는 곳을 마우스로 끕니다\n"
                                     "EMR 창 제목을 적어 두면 창을 옮겨도 따라갑니다")
        self.emr_rect_btn.clicked.connect(self._emr_pick_rect)
        self.emr_rect_lbl = QLabel("")
        self.emr_test = QPushButton("지금 읽어 보기")
        self.emr_test.clicked.connect(self._emr_test)
        rect_row.addWidget(self.emr_rect_btn)
        rect_row.addWidget(self.emr_rect_lbl, 1)
        rect_row.addWidget(self.emr_test)
        f8.addRow("읽을 영역 (OCR)", rect_row)
        self.emr_auto = QCheckBox("EMR 화면을 계속 지켜보다가 환자가 바뀌면 따라 열기 (2초마다)")
        self.emr_auto.setChecked(bool(settings.emr_auto))
        f8.addRow("", self.emr_auto)
        self.emr_confirm = QCheckBox("화면에서 읽은 환자가 등록되지 않은 환자면 먼저 확인 창을 띄우기 (권장 — 잘못 읽은 번호로 환자가 만들어지지 않게)")
        self.emr_confirm.setChecked(bool(settings.emr_confirm))
        f8.addRow("", self.emr_confirm)
        self.emr_out = QLabel("")
        self.emr_out.setWordWrap(True)
        self.emr_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f8.addRow("", self.emr_out)
        self.emr_screen.currentIndexChanged.connect(self._emr_changed)
        self._emr_changed()
        tabs.addTab(w8, "EMR 연동")

        # -- filename rules -------------------------------------------------------
        w3 = QWidget()
        l3 = QVBoxLayout(w3)
        l3.addWidget(QLabel(
            "추가 파일명 규칙 (정규식, 한 줄에 하나). 이름 있는 그룹: "
            "pid name birth sex date time eye mode seq\n"
            "예) ^(?P<pid>\\d+)_(?P<name>[가-힣]+)_(?P<date>\\d{8})_(?P<eye>OD|OS)"))
        self.patterns = QPlainTextEdit("\n".join(settings.custom_filename_patterns))
        l3.addWidget(self.patterns)
        test = QHBoxLayout()
        self.test_name = QLineEdit()
        self.test_name.setPlaceholderText("파일 이름을 입력해 규칙 시험 (예: 12345_홍길동_20240305_OD.jpg)")
        self.test_profile = QComboBox()
        for key, p in PROFILES.items():
            self.test_profile.addItem(p.name, key)
        test.addWidget(self.test_name, 3)
        test.addWidget(self.test_profile, 2)
        l3.addLayout(test)
        self.test_out = QLabel()
        self.test_out.setWordWrap(True)
        self.test_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        l3.addWidget(self.test_out)
        for sig in (self.test_name.textChanged, self.patterns.textChanged, self.test_profile.currentIndexChanged):
            sig.connect(self._run_test)

        # … the files beside the photos (normalize.configure): the clinic's own key names, and the day and
        # month of 03/10/2026
        l3.addSpacing(12)
        l3.addWidget(QLabel(
            "정보 파일 키 이름 — 사진 옆 같은 이름의 .json · .txt · .xml · .csv (한 줄에 하나: 키 = 항목)\n"
            "항목: 환자 ID · 이름 · 생년월일 · 성별 · 검사일 · 검사 시각 · 눈 · 촬영 종류 · 무시(그 키는 읽지 않음)\n"
            "예) PtNo = 환자 ID      ShotDate = 검사일      Date = 무시"))
        self.sidecar_keys = QPlainTextEdit("\n".join(settings.custom_sidecar_keys))
        self.sidecar_keys.setPlaceholderText("PtNo = 환자 ID\nShotDate = 검사일")
        l3.addWidget(self.sidecar_keys)
        order = QHBoxLayout()
        order.addWidget(QLabel("일/월 순서를 알 수 없는 날짜 (03/10/2026)"))
        self.date_order = QComboBox()
        for key, label in DATE_ORDER_LABELS:
            self.date_order.addItem(label, key)
        self.date_order.setCurrentIndex(max(self.date_order.findData(settings.date_order), 0))
        order.addWidget(self.date_order, 1)
        l3.addLayout(order)
        self.test_sidecar = QLineEdit()
        self.test_sidecar.setPlaceholderText("정보 파일 내용을 입력해 시험 (예: PtNo=12345; ShotDate=03/10/2026; Eye=R)")
        l3.addWidget(self.test_sidecar)
        self.test_sidecar_out = QLabel()
        self.test_sidecar_out.setWordWrap(True)
        self.test_sidecar_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        l3.addWidget(self.test_sidecar_out)
        for sig in (self.test_sidecar.textChanged, self.sidecar_keys.textChanged,
                    self.date_order.currentIndexChanged):
            sig.connect(self._run_sidecar_test)
        self._run_sidecar_test()                  # (key lines saved before that cannot be read: said at once)
        tabs.addTab(w3, "파일명 · 정보 파일")

        # -- profiles (read-only help) ---------------------------------------------
        w4 = QWidget()
        l4 = QVBoxLayout(w4)
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setPlainText("\n\n".join(
            f"[{p.name}]\n  화각 {p.fov_deg:g}° ({'안구 중심각' if p.fov_type == 'internal' else '외부각(동공)'}), "
            f"투영: {p.projection}\n  {p.notes}" for p in PROFILES.values()))
        l4.addWidget(txt)
        tabs.addTab(w4, "카메라 프로필")

        # (0.13.73) each page scrolls: the tallest (일반) needed 703 px — more than a laptop's screen (672 free at
        # 150 %), so the window could not be made that small and [확인] · [취소] were under the taskbar
        for i in range(tabs.count()):
            text, page = tabs.tabText(i), tabs.widget(i)
            tabs.removeTab(i)
            tabs.insertTab(i, _scrolled(page), text)
        tabs.setCurrentIndex(0)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")     # the blue button
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("확인")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        window_controls(self, 940, 760)  # (0.13.73) – □ ✕ · no larger than the screen

    def _add_row(self, f: WatchFolder) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(f.path))
        prof = QComboBox()
        prof.addItem("자동 감지", AUTO)
        for key, p in PROFILES.items():
            prof.addItem(p.name, key)
        prof.setCurrentIndex(max(prof.findData(f.profile), 0))
        self.table.setCellWidget(r, 1, prof)
        for col, val in ((2, f.recursive), (4, f.polling), (5, f.enabled)):
            cb = QCheckBox()
            cb.setChecked(val)
            self.table.setCellWidget(r, col, cb)
        act = QComboBox()
        for a in ACTIONS:
            act.addItem(ACTION_LABELS[a], a)
        act.setCurrentIndex(max(act.findData(f.action), 0))
        self.table.setCellWidget(r, 3, act)

    def _add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "감시할 폴더 선택")
        if d:
            from ..watcher import is_network_path
            low = d.lower()
            profile = ("reticam" if "reticam" in low or "레티캠" in d else
                       "apollo" if "patientcapture" in low or "microclear" in low else AUTO)
            self._add_row(WatchFolder(path=d, profile=profile, polling=is_network_path(d)))

    def _pick_dir(self, edit: QLineEdit, title: str) -> None:
        d = QFileDialog.getExistingDirectory(self, title, edit.text())
        if d:
            edit.setText(d)

    def _redetect(self) -> None:
        """Forget removed auto folders and look again when OK is pressed."""
        self.settings.ignored_auto_folders = []
        self.redetect = True
        QMessageBox.information(self, "장비 폴더", "확인을 누르면 장비 폴더를 다시 찾아 감시 목록에 추가합니다.")

    def accept(self) -> None:
        from .. import autosetup
        msg = autosetup.inbox_problem(self.inbox.text(), self.library.text() or str(self.settings.library))
        if msg:
            QMessageBox.warning(self, "가져오기 폴더", msg)
            self.inbox.setFocus()
            return
        super().accept()

    def _share_changed(self) -> None:
        from .. import share
        mode = self.share_mode.currentData()
        self.share_port.setEnabled(mode == share.MODE_SERVER)
        self.server_url.setEnabled(mode == share.MODE_CLIENT)
        self.share_find.setVisible(mode == share.MODE_CLIENT)
        self.share_key.setEnabled(mode != share.MODE_OFF)
        self.share_test.setVisible(mode == share.MODE_CLIENT)
        if mode == share.MODE_SERVER:
            addr = f"{share.lan_address()}:{self.share_port.value()}"
            text = (f"사진과 데이터베이스는 이 컴퓨터에만 저장됩니다. 다른 컴퓨터는\n"
                    f" · 뷰어: 설정 → 공유 → '서버에 연결', 서버 주소 <b>{addr}</b>\n"
                    f" · 웹 브라우저: 주소창에 <b>http://{addr}</b> (보기 · 메모 · 환자 정보)\n"
                    "로 접속합니다 — 다른 컴퓨터의 [서버 찾기]에는 이 컴퓨터가 나옵니다.\n"
                    "이 컴퓨터의 뷰어가 켜져 있는 동안 접속할 수 있습니다.\n"
                    "처음 켤 때 Windows 방화벽이 물으면 '액세스 허용'을 누르세요. 병원 안 네트워크에서만 쓰세요.")
        elif mode == share.MODE_CLIENT:
            text = ("[서버 찾기]로 같은 네트워크의 서버를 고르고 접속 암호를 넣으세요. 서버 주소가 나중에 바뀌어도\n"
                    "저절로 다시 찾아 연결합니다. 편집한 내용(환자 정보 · 메모 · 몽타주 …)은 서버에 저장되고,\n"
                    "사진 자동 가져오기는 서버 컴퓨터가 합니다 — 이 컴퓨터의 감시 폴더 · 라이브러리 설정은 쓰이지\n"
                    "않습니다. [확인]을 누르면 프로그램을 다시 시작해 적용합니다.")
        else:
            text = "환자와 사진을 이 컴퓨터에서만 봅니다."
        self.share_info.setText(text.replace("\n", "<br>"))

    def _test_share(self) -> None:
        from .. import share
        url = share.normalize_url(self.server_url.text())
        if not url:
            self.share_info.setText("서버 주소를 입력하세요 (예: 192.168.0.10:8765).")
            return
        remote = share.RemoteDatabase(url, self.share_key.text().strip(), timeout=5)
        try:
            info = remote.ping()
            if remote.server_id:
                self._id_for = (url, remote.server_id)
            name = f"「{remote.name}」 " if remote.name else ""
            self.share_info.setText(f"<span style='color:#34d399'>연결되었습니다</span> — {name}{url} "
                                    f"(버전 {info.get('version', '?')})")
        except share.ShareError as exc:
            self.share_info.setText(f"<span style='color:#ff6961'>연결하지 못했습니다</span> — {exc}")
        finally:
            remote.close()

    # -- EMR 연동 --------------------------------------------------------------------------------------
    def emr_settings(self) -> Settings:
        """The EMR 연동 tab as settings of its own ([지금 읽어 보기] tries what is typed, before 확인)."""
        s = Settings()
        self._apply_emr(s)
        return s

    def _apply_emr(self, s: Settings) -> None:
        s.emr_http_port = self.emr_http_port.value()
        s.emr_folder = self.emr_folder.text().strip()
        s.emr_screen = self.emr_screen.currentData()
        s.emr_window = self.emr_window.text().strip()
        s.emr_pattern = self.emr_pattern.text().strip()
        s.emr_rect = ",".join(str(v) for v in self._emr_rect)
        s.emr_auto = self.emr_auto.isChecked()
        s.emr_confirm = self.emr_confirm.isChecked()

    def _emr_changed(self) -> None:
        from .. import emrlink
        mode = self.emr_screen.currentData()
        for w in (self.emr_window, self.emr_pattern, self.emr_auto, self.emr_confirm, self.emr_test):
            w.setEnabled(mode != "off")
        self.emr_rect_btn.setEnabled(mode == "ocr")
        r = self._emr_rect
        self.emr_rect_lbl.setText(f"{r[2]} × {r[3]} (위치 {r[0]}, {r[1]})" if len(r) == 4 else
                                  ("아직 정하지 않음" if mode == "ocr" else ""))
        on = emrlink.url_scheme_registered()
        self.emr_url_state.setText("<span style='color:#34d399'>등록됨</span>" if on else "등록되지 않음")
        self.emr_url_off.setEnabled(on)

    def _emr_register(self, remove: bool) -> None:
        from .. import emrlink
        try:
            emrlink.register_url_scheme(remove=remove)
        except OSError as exc:
            QMessageBox.warning(self, "URL 주소", f"주소를 {'지우지' if remove else '등록하지'} 못했습니다.\n{exc}")
        self._emr_changed()

    def _emr_pick_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "EMR이 환자 파일을 쓰는 폴더", self.emr_folder.text())
        if d:
            self.emr_folder.setText(d)

    def _emr_pick_window(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        from .. import APP_TITLE, emrlink
        titles = [t for t, _r, _x in emrlink.window_texts("", controls=False) if APP_TITLE not in t]
        if not titles:
            QMessageBox.information(self, "EMR 창", "창을 찾지 못했습니다. EMR 창 제목의 일부를 직접 적으세요.")
            return
        title, ok = QInputDialog.getItem(self, "EMR 창", "EMR 창을 고르세요 (환자마다 바뀌는 부분은 지우기)",
                                         titles, 0, False)
        if ok and title:
            self.emr_window.setText(title)

    def _emr_pick_rect(self) -> None:
        from .emr import pick_region
        hide = [w for w in (self, self.parentWidget() and self.parentWidget().window()) if w]
        rect = pick_region(self.emr_settings(), hide)
        if rect:
            self._emr_rect = rect
            self._emr_changed()
            self._emr_test()

    def _emr_test(self) -> None:
        """[지금 읽어 보기]: what is read off the EMR's screen now, and the patient found in it."""
        from html import escape

        from PySide6.QtGui import QGuiApplication

        from .. import emrlink
        from .emr import read_screen
        s = self.emr_settings()
        bad = emrlink.pattern_error(s.emr_pattern)
        if bad:
            self.emr_out.setText(f"<span style='color:#ff6961'>{escape(bad)}</span>")
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            fields, text = read_screen(s)
        finally:
            QGuiApplication.restoreOverrideCursor()
        if fields:
            labels = {"patient_id": "환자 ID", "name": "이름", "birth_date": "생년월일", "sex": "성별"}
            found = " · ".join(f"{labels[k]}: <b>{escape(str(v))}</b>" for k, v in fields.items())
            head = f"<span style='color:#34d399'>찾았습니다</span> — {found}"
        else:
            head = "<span style='color:#ff6961'>환자를 찾지 못했습니다</span>"
        shown = escape(" ⏎ ".join(ln for ln in text.splitlines() if ln.strip())[:400])
        self.emr_out.setText(f"{head}<br><span style='color:#8e8e93'>읽은 글자: {shown}</span>")

    def _find_servers(self) -> None:
        """서버 찾기: the servers on this network — one is filled in, several are offered to choose from."""
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QApplication, QMenu

        from .. import share
        self.share_info.setText("같은 네트워크에서 서버를 찾는 중…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            QApplication.processEvents()
            found = share.discover()
        finally:
            QApplication.restoreOverrideCursor()
        if not found:
            self.share_info.setText(
                "<span style='color:#ff6961'>서버를 찾지 못했습니다</span> — 서버 컴퓨터에서 안저 뷰어가 "
                "<b>서버</b>로 켜져 있는지 확인하세요.<br>다른 네트워크 대역(다른 공유기)에 있으면 찾을 수 없으니 "
                "주소를 직접 입력하세요.")
            return
        if len(found) == 1:
            self._pick_server(found[0])
            return
        menu = QMenu(self)
        for f in found:
            act = menu.addAction(f"{f.name} — {f.address}" + (f"  (버전 {f.version})" if f.version else ""))
            act.triggered.connect(lambda _=False, f=f: self._pick_server(f))
        self.share_info.setText(f"서버 {len(found)}대를 찾았습니다 — 연결할 서버를 고르세요.")
        menu.popup(self.share_find.mapToGlobal(QPoint(0, self.share_find.height())))
        self._server_menu = menu

    def _pick_server(self, f) -> None:
        from .. import share
        self.server_url.setText(f.address)
        self._id_for = (share.normalize_url(f.address), f.id)
        if self.share_key.text().strip():
            self._test_share()
            return
        self.share_info.setText(f"<b>{f.name}</b> ({f.address}) 를 찾았습니다 — 서버의 접속 암호를 넣고 "
                                "[연결 시험]을 눌러 보세요.")

    def dicom_settings(self) -> Settings:
        """The DICOM tab as settings of its own (연결 시험 tries what is typed, before 확인)."""
        s = Settings()
        self._apply_dicom(s)
        return s

    def _apply_dicom(self, s: Settings) -> None:
        s.dicom_ae = self.dicom_ae.text().strip().upper() or "FUNDUSVIEWER"
        s.pacs_host, s.pacs_port, s.pacs_ae = (self.pacs_host.text().strip(), self.pacs_port.value(),
                                               self.pacs_ae.text().strip())
        s.mwl_host, s.mwl_port, s.mwl_ae = (self.mwl_host.text().strip(), self.mwl_port.value(),
                                            self.mwl_ae.text().strip())
        s.mwl_modality = self.mwl_modality.text().strip().upper()
        s.mwl_own_station = self.mwl_own_station.isChecked()
        s.dicom_charset = self.dicom_charset.currentData()
        s.dicom_sop = self.dicom_sop.currentData()
        s.dicom_jpeg = self.dicom_jpeg.isChecked()
        s.dicom_institution = self.dicom_institution.text().strip()

    def _test_dicom(self, host: QLineEdit, port: QSpinBox, ae: QLineEdit, what: str) -> None:
        from .. import dicomnet
        node = dicomnet.Node(host.text().strip(), port.value(), ae.text().strip())
        if not node.ok:
            self.dicom_info.setText(f"{what}의 서버 주소를 입력하세요 (예: 192.168.0.20).")
            return
        try:
            dicomnet.echo(self.dicom_settings(), node, timeout=5)
            self.dicom_info.setText(f"<span style='color:#34d399'>연결되었습니다</span> — {what} {node.label}")
        except dicomnet.DicomError as exc:
            self.dicom_info.setText(f"<span style='color:#ff6961'>연결하지 못했습니다</span> — {what}: {exc}")
        except Exception as exc:
            self.dicom_info.setText(f"<span style='color:#ff6961'>연결하지 못했습니다</span> — {what}: "
                                    f"{type(exc).__name__}: {exc}")

    def _pick_library(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "라이브러리 폴더 선택", self.library.text())
        if d:
            self.library.setText(d)

    def _run_test(self) -> None:
        name = self.test_name.text().strip()
        if not name:
            self.test_out.clear()
            return
        prof = get_profile(self.test_profile.currentData())
        pats = [p for p in self.patterns.toPlainText().splitlines() if p.strip()]
        meta = filename_meta(Path(name if "." in name else name + ".jpg"),
                             pats + list(prof.filename_patterns), id_only=prof.id_only_filenames)
        parts = [f"{FIELD_LABELS[k]}: <b>{getattr(meta, k)}</b>" for k in META_FIELDS if getattr(meta, k)]
        self.test_out.setText(" · ".join(parts) if parts else "<span style='color:#ff6961'>인식된 정보 없음</span>")

    def _run_sidecar_test(self) -> None:
        """정보 파일 키 이름 · 날짜 순서 as they stand in the dialog (not saved yet), on the text typed."""
        from html import escape

        from ..extract.normalize import UNREAD, parse_custom_keys, parse_key_values
        from ..models import ExtractedMeta

        keys, bad = parse_custom_keys(self.sidecar_keys.toPlainText().splitlines())
        lines = []
        if bad:
            lines.append("<span style='color:#ff6961'>알 수 없는 줄(읽지 않음): "
                         + " · ".join(escape(b) for b in bad) + "</span>")
        text = self.test_sidecar.text().strip()
        if text:
            meta = ExtractedMeta()
            parse_key_values(text, meta, "test", custom=keys, order=self.date_order.currentData())
            parts = [f"{FIELD_LABELS[k]}: <b>{escape(str(getattr(meta, k)))}</b>" for k in META_FIELDS if getattr(meta, k)]
            parts += [f"<span style='color:#ff9f0a'>{escape(k)}: {escape(v)}</span>"
                      for k, v in meta.raw.items() if k.startswith(UNREAD)]
            lines.append(" · ".join(parts) if parts else "<span style='color:#ff6961'>인식된 정보 없음</span>")
        self.test_sidecar_out.setText("<br>".join(lines))

    def _pick_logo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "로고 그림", self.clinic_logo.text(), "그림 (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self.clinic_logo.setText(path)

    def _pick_export_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "내보내기 폴더", self.export_dir.text())
        if path:
            self.export_dir.setText(path)

    def apply(self) -> None:
        s = self.settings
        folders = []
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if not item or not item.text().strip():
                continue
            folders.append(WatchFolder(
                path=item.text().strip(),
                profile=self.table.cellWidget(r, 1).currentData(),
                recursive=self.table.cellWidget(r, 2).isChecked(),
                action=self.table.cellWidget(r, 3).currentData(),
                polling=self.table.cellWidget(r, 4).isChecked(),
                enabled=self.table.cellWidget(r, 5).isChecked(),
            ))
        s.watch_folders = folders
        s.library_dir = self.library.text().strip()
        s.watch_on_startup = self.watch_start.isChecked()
        s.auto_detect = self.auto_detect.isChecked()
        s.inbox_dir = self.inbox.text().strip()
        s.stable_seconds = self.stable.value()
        s.rescan_seconds = self.rescan.value()
        s.opengl = self.opengl.currentData()
        s.start_window = self.start_window.currentData()
        s.open_view = self.open_view.currentData()
        s.multi_view = self.multi_view.isChecked()
        s.pseudo_af = self.pseudo_af.isChecked()
        s.detail_spots = self.detail_spots.isChecked()
        s.check_updates = self.check_updates.isChecked()
        s.export_format = self.export_format.currentData()
        s.export_name = self.export_name.text().strip()
        s.export_dir = self.export_dir.text().strip()
        s.clinic_name = self.clinic_name.text().strip()
        s.clinic_info = self.clinic_info.text().strip()
        s.clinic_logo = self.clinic_logo.text().strip()
        s.hidden_tools = [key for key, cb in self.tool_checks.items() if not cb.isChecked()]
        s.open_book = self.open_book.currentData()
        s.disc3d_method = self.disc3d_method.currentData()
        s.disc3d_stereo_method = self.disc3d_stereo_method.currentData()
        s.thumb_date = self.thumb_date.isChecked()
        s.thumb_kind = self.thumb_kind.isChecked()
        s.custom_filename_patterns = [p for p in self.patterns.toPlainText().splitlines() if p.strip()]
        s.custom_sidecar_keys = [p.strip() for p in self.sidecar_keys.toPlainText().splitlines() if p.strip()]
        s.date_order = self.date_order.currentData()
        self._apply_dicom(s)
        self._apply_emr(s)
        from .. import share
        s.share_mode = self.share_mode.currentData()
        s.share_port = self.share_port.value()
        s.server_url = share.normalize_url(self.server_url.text())
        s.server_id = self._id_for[1] if s.server_url == self._id_for[0] else ""   # (learned when it connects)
        s.share_key = self.share_key.text().strip()
        if s.share_mode == share.MODE_SERVER and not s.share_key:
            s.share_key = share.new_key()
        if s.share_mode == share.MODE_CLIENT and not s.server_url:
            s.share_mode = share.MODE_OFF


class FailedImportsDialog(QDialog):
    """파일 → 가져오기 실패 목록: the files whose last import failed — when, which file, why — with
    [다시 시도] (all picked, or all), [폴더 열기] and [목록에서 빼기]."""

    def __init__(self, db, retry=None, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem
        self.db, self.retry = db, retry
        self._Item = QTableWidgetItem
        self.setWindowTitle("가져오기 실패 목록")
        window_controls(self, 980, 460)  # (0.13.73) – □ ✕ · no larger than the screen
        lay = QVBoxLayout(self)
        self.lbl = QLabel("")
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["시각", "파일", "이유"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._sync)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.b_retry = QPushButton("다시 시도")
        self.b_retry.setObjectName("primary")
        self.b_retry.setToolTip("고른 파일(고른 것이 없으면 전부)을 다시 가져옵니다")
        self.b_retry.clicked.connect(self.retry_picked)
        self.b_folder = QPushButton("폴더 열기")
        self.b_folder.clicked.connect(self.open_folder)
        self.b_drop = QPushButton("목록에서 빼기")
        self.b_drop.setToolTip("고른 파일을 목록에서 뺍니다 (파일은 지우지 않습니다 — 다음에 폴더를 검사할 때 다시 시도합니다)")
        self.b_drop.clicked.connect(self.drop_picked)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        for b in (self.b_retry, self.b_folder, self.b_drop):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.fill()

    def fill(self) -> None:
        self.rows = list(self.db.failed_files())
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            when = (r["seen_at"] or "").replace("T", " ")[:16]
            for j, v in enumerate((when, Path(r["path"]).name, r["message"] or "")):
                it = self._Item(v)
                if j == 1:
                    it.setToolTip(r["path"])
                self.table.setItem(i, j, it)
        self.table.resizeColumnToContents(0)
        self.table.setColumnWidth(1, max(self.table.columnWidth(1), 320))
        self.lbl.setText(f"가져오지 못한 사진 {len(self.rows)}장 — 장비가 파일을 다 쓰기 전에 읽었거나, 환자 정보를 읽지 "
                         "못한 경우가 많습니다. [다시 시도]로 다시 가져옵니다." if self.rows
                         else "가져오지 못한 사진이 없습니다.")
        self._sync()

    def picked(self) -> list[str]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.rows[i]["path"] for i in rows]

    def _sync(self) -> None:
        has = bool(self.rows)
        one = bool(self.picked())
        self.b_retry.setEnabled(has and self.retry is not None)
        self.b_folder.setEnabled(one)
        self.b_drop.setEnabled(one)

    def retry_picked(self) -> int:
        paths = self.picked() or [r["path"] for r in self.rows]
        n = self.retry(paths) if self.retry is not None else 0
        self.fill()
        return n

    def drop_picked(self) -> None:
        for p in self.picked():
            self.db.forget_failed(p)
        self.fill()

    def open_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        p = self.picked()
        if p:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(p[0]).parent)))
