"""질환 샘플과 비교: the patient's photo (as on screen) beside a sample photo of a retinal disease.

The window keeps the sample photos by disease (samples.py): the diseases in a row at the top (each its
first photo; the mouse on one drops its photos down — ui/sample_bar.py), the patient's photo and the
chosen sample side by side. Register a sample from a file (사진 추가 · or drop files on the window) or take the patient's photo
on screen as one (보고 있는 사진을 샘플로 — saved as shown, black outside the photo's circle, where cameras
write the patient's name, and under a name of its own: nothing of the patient goes with it); each sample
has a note (설명). Under the photos, the disease in words (what it is · 증상 · 치료 — **질환 설명 함께**). With **함께 확대 · 이동** on, zooming or moving one photo
does the same on the other (by the part of the photo shown), so the same place of both is seen.

The program's own samples (samples.py, ``sample_photos/``) show who made them and under what licence.
The tab **기전** over the sample shows in its place the chosen disease explained, stage by stage, with
drawn pictures (ui/disease_view.py) — to talk it through with the patient.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
                               QListView, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSplitter,
                               QStackedWidget, QToolButton, QToolTip, QVBoxLayout, QWidget)

from .. import diseases as D
from .. import imaging
from ..samples import PHOTO_EXTS, SampleLibrary
from . import theme
from .disease_view import DiseaseExplainPanel
from .image_view import ImageView, to_qimage
from .sample_bar import DiseaseBar
from .sample_marks import SampleMarks
from .widgets import Segmented, segment, window_controls

THUMB = QSize(132, 100)
PATH_ROLE = Qt.ItemDataRole.UserRole
NAME_ROLE = Qt.ItemDataRole.UserRole + 1


class _HoverTitle(QLabel):
    """A title of the disease's words (증상 · 치료 …): the words show under it while the mouse is on it."""

    def __init__(self):
        super().__init__()
        self.setObjectName("wordTitle")
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setCursor(Qt.CursorShape.WhatsThisCursor)
        self.setContentsMargins(10, 4, 10, 4)
        self.setStyleSheet(f"QLabel#wordTitle {{ background: {theme.CARD}; border-radius: 8px; color: {theme.TEAL};"
                           " font-weight: 700; font-size: 13px; }"
                           f"QLabel#wordTitle:hover {{ background: {theme.FILL}; }}")
        self.words = ""

    def set_words(self, title: str, words: str) -> None:
        self.setText(f"{title} ▾")
        self.words = words

    def tip(self) -> str:
        return f"<div style='width:420px'>{self.words}</div>"

    def enterEvent(self, e) -> None:
        if self.words:
            QToolTip.showText(self.mapToGlobal(QPoint(0, self.height() + 4)), self.tip(), self)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        QToolTip.hideText()
        super().leaveEvent(e)


class SampleCompareDialog(QDialog):
    def __init__(self, library: SampleLibrary, parent=None, take_current=None):
        """``take_current(masked=False)`` → ``(rgb, text)`` of the patient's photo on screen (as shown;
        ``masked``: black outside its circle, for a sample), or None."""
        super().__init__(parent)
        self.setObjectName("sampleCompare")
        self.setWindowTitle("질환 샘플과 비교")
        window_controls(self, 1440, 880)  # (0.13.64) – □ ✕ · no larger than the screen
        self.setAcceptDrops(True)
        self.lib = library
        self._take_current = take_current
        self._sample: Path | None = None
        self._syncing = False

        # -- the diseases: a drop-down over the sample (0.13.44 — the list on the left went: the photos are
        # wider), and ⋯ for adding · renaming · deleting a disease --------------------------------------
        self.diseases = QComboBox()
        self.diseases.setObjectName("diseasePick")
        self.diseases.setToolTip("질환 — 고르면 그 질환의 샘플 사진이 나옵니다 (괄호: 샘플 장수)")
        self.diseases.setMinimumWidth(230)
        self.diseases.setMaxVisibleItems(20)
        self.diseases.currentIndexChanged.connect(lambda _: self._disease_changed())
        self.b_disease_menu = QToolButton()
        self.b_disease_menu.setText("⋯")
        self.b_disease_menu.setToolTip("질환 추가 · 이름 바꾸기 · 삭제")
        self.b_disease_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        dm = QMenu(self.b_disease_menu)
        self.b_add_disease = dm.addAction("질환 추가…")
        self.b_add_disease.triggered.connect(self._add_disease)
        self.b_rename = dm.addAction("이름 바꾸기…")
        self.b_rename.triggered.connect(self._rename_disease)
        self.b_del_disease = dm.addAction("이 질환 삭제…")
        self.b_del_disease.setToolTip("이 질환과 그 샘플 사진을 모두 지웁니다")
        self.b_del_disease.triggered.connect(self._remove_disease)
        dm.addSeparator()
        where = dm.addAction(f"보관 폴더: {library.root}")
        where.setEnabled(False)
        self.b_disease_menu.setMenu(dm)
        self.pick_row = QWidget()
        pr = QHBoxLayout(self.pick_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(4)
        pr.addWidget(self.diseases)
        pr.addWidget(self.b_disease_menu)

        # -- the two photos ---------------------------------------------------------------------------
        def pane(head: QLabel, view: ImageView) -> QWidget:
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(2)
            head.setObjectName("sampleHead")
            head.setTextFormat(Qt.TextFormat.RichText)
            v.addWidget(head)
            v.addWidget(view, 1)
            return w

        self.lbl_patient = QLabel("환자 사진")
        self.v_patient = ImageView()
        self.lbl_sample = QLabel("샘플")
        self.v_sample = ImageView()
        for v in (self.v_patient, self.v_sample):
            v.set_navigator(False)
            v.zoomChanged.connect(lambda _=None, v=v: self._follow(v))
            v.horizontalScrollBar().valueChanged.connect(lambda _=None, v=v: self._follow(v))
            v.verticalScrollBar().valueChanged.connect(lambda _=None, v=v: self._follow(v))
        self.v_patient.setToolTip("환자 사진 (주 화면에 보이는 대로) — 휠: 배율 · 드래그: 이동")
        self.v_sample.setToolTip("질환 샘플 — 휠: 배율 · 드래그: 이동 · 사진 파일을 끌어다 놓으면 이 질환에 추가")
        # 0.13.44: 병변 표시 — numbered marks on the sample (ui/sample_marks.py), kept with the sample
        self.marks = SampleMarks(self.v_sample)
        self.marks.overlay = False                    # the names are listed under the photos, not over the sample
        self.marks.changed.connect(self._save_marks)
        self.marks.shown.connect(self._fill_marks)
        photos = QSplitter(Qt.Orientation.Horizontal)
        photos.setChildrenCollapsible(False)
        photos.addWidget(pane(self.lbl_patient, self.v_patient))
        # 0.13.44: over the disease's photo, two tabs — 사진 (the sample photo) | 기전 (the disease explained,
        # stage by stage: ui/disease_view.py) — and ◀ ▶ for its other photos
        self.explain = DiseaseExplainPanel()
        self.explain.scroll.hide()                    # (its words are over it; its stage a drop-down beside the tabs)
        self.explain.stages.hide()
        self.explain.both = True                      # 단계별 그림 and 기전 on one screen, one over the other
        self.explain.kinds.hide()
        self.explain_page = QWidget()
        self.explain_lay = QVBoxLayout(self.explain_page)
        self.explain_lay.setContentsMargins(0, 0, 0, 0)
        self.explain_lay.setSpacing(4)
        self.explain_lay.addWidget(self.explain, 1)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.v_sample)
        self.pages.addWidget(self.explain_page)
        self.seg_compare = segment("사진", "고른 질환의 실제 샘플 사진 (병변 번호)")
        self.seg_explain = segment("기전", "고른 질환을 단계별 그림 · 기전으로 설명 (환자에게 보여 주기)")
        self.mode = Segmented([self.seg_compare, self.seg_explain], on_card=False)
        self.mode.setFixedWidth(170)
        self.seg_compare.setChecked(True)
        self.seg_compare.clicked.connect(lambda: self.set_mode("compare"))
        self.seg_explain.clicked.connect(lambda: self.set_mode("explain"))
        self.b_prev = QToolButton()
        self.b_prev.setText("◀")
        self.b_prev.setToolTip("이 질환의 이전 사진")
        self.b_prev.clicked.connect(lambda: self._step(-1))
        self.b_next = QToolButton()
        self.b_next.setText("▶")
        self.b_next.setToolTip("이 질환의 다음 사진")
        self.b_next.clicked.connect(lambda: self._step(1))
        sample_pane = QWidget()
        sv = QVBoxLayout(sample_pane)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(2)
        self.lbl_sample.setObjectName("sampleHead")
        self.lbl_sample.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_sample.setWordWrap(True)             # (a long note must not widen its half of the window)
        self.lbl_sample.setMinimumWidth(10)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self.sample_head = head
        head.addWidget(self.mode, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.b_prev, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.b_next, 0, Qt.AlignmentFlag.AlignTop)
        self.lbl_stage_row = QLabel("진행 단계")
        self.stage_pick = QComboBox()
        self.stage_pick.setToolTip("설명 그림의 진행 단계")
        self.stage_pick.setMinimumWidth(170)
        self.stage_pick.currentIndexChanged.connect(lambda k: self._pick_stage(k) if k >= 0 else None)
        head.addWidget(self.lbl_stage_row, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.stage_pick, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.lbl_sample, 1)
        sv.addLayout(head)
        self.sample_v = sv
        sv.addWidget(self.pages, 1)
        photos.addWidget(sample_pane)
        photos.setSizes([600, 600])
        photos.setStretchFactor(0, 1)
        photos.setStretchFactor(1, 1)
        self.photos = photos
        # 0.13.44: the two photos have the whole width; the disease's drawn picture is a low strip under them
        # (what the patient sees · the retina cut through — no drawn fundus: the real photo is above it)
        self.side_explain = self.explain              # (one picture: on the 기전 tab)
        self.explain_pane = self.explain

        # -- the disease's photos, under the sample -------------------------------------------------
        self.strip = QListWidget()
        self.strip.setObjectName("sampleStrip")
        self.strip.setViewMode(QListView.ViewMode.IconMode)
        self.strip.setFlow(QListView.Flow.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setMovement(QListView.Movement.Static)
        self.strip.setIconSize(THUMB)
        self.strip.setFixedHeight(THUMB.height() + 34)
        self.strip.setSpacing(4)
        self.strip.currentItemChanged.connect(lambda cur, _: self._show_sample(cur))
        srow = QHBoxLayout()                          # (the disease's photos: chosen from the row at the top now)
        srow.addWidget(self.strip, 1)

        self.note = QLineEdit()
        self.note.setPlaceholderText("이 샘플의 설명 (예: 증식성 — 시신경 유두 신생혈관)")
        self.note.editingFinished.connect(self._save_note)
        # 0.13.44: adding · removing samples and editing the marks are seldom used while seeing a patient —
        # they are in one menu (샘플 관리 ▾), not buttons along the bottom
        self.b_manage = QToolButton()
        self.b_manage.setText("샘플 관리")
        self.b_manage.setToolTip("사진 추가 · 보고 있는 사진을 샘플로 · 샘플 삭제 · 병변 편집")
        self.b_manage.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        sm = QMenu(self.b_manage)
        sm.setToolTipsVisible(True)
        self.b_add = sm.addAction("사진 추가…")
        self.b_add.setToolTip("사진 파일을 이 질환의 샘플로 (창에 끌어다 놓아도 됩니다)")
        self.b_add.triggered.connect(self._add_files)
        self.b_take = sm.addAction("보고 있는 사진을 샘플로")
        self.b_take.setToolTip("주 화면의 사진(보이는 대로)을 이 질환의 샘플로 — 환자 이름·ID·날짜는 남지 않습니다")
        self.b_take.triggered.connect(self._take)
        self.b_take.setEnabled(take_current is not None)
        self.b_remove = sm.addAction("이 샘플 삭제…")
        self.b_remove.triggered.connect(self._remove_sample)
        sm.addSeparator()
        self.b_manage.setMenu(sm)
        self.c_sync = QCheckBox("함께 확대 · 이동")
        self.c_sync.setChecked(True)
        self.c_sync.setToolTip("켜면 한쪽 사진을 확대하거나 옮길 때 다른 쪽도 같은 곳을 같은 크기로 보여 줍니다")
        brow = QHBoxLayout()
        brow.addWidget(QLabel("설명"))
        brow.addWidget(self.note, 1)
        brow.addWidget(self.c_sync)
        self.c_marks = QCheckBox("병변 표시")
        self.c_marks.setChecked(True)
        self.c_marks.setToolTip("샘플 사진 위에 병변 번호(① ② …)와 그 이름을 보여 줍니다")
        self.c_marks.toggled.connect(self.marks.set_on)
        self.b_marks = sm.addAction("병변 편집")
        self.b_marks.setCheckable(True)
        self.b_marks.setToolTip("켜고 샘플 사진을 누르면 병변 표시 추가 · 끌면 이동 · 더블클릭: 이름 · 오른쪽 클릭: 삭제\n"
                                "(기본 샘플의 표시는 초안입니다 — 확인하고 고쳐 쓰세요)")
        self.b_marks.toggled.connect(self.marks.set_editing)
        brow.addWidget(self.c_marks)
        self.c_explain = QCheckBox("질환 설명 함께")
        self.c_explain.setChecked(True)
        self.c_explain.setToolTip("켜면 사진 옆에 그 질환의 설명 그림(단계별 · 기전), 사진 아래에 설명 글(어떤 병인지 · 증상 · 치료)이 함께 나옵니다")
        self.c_explain.toggled.connect(self._show_side_explain)
        brow.addWidget(self.c_explain)
        brow.addWidget(self.b_manage)

        # the disease in words (what it is · 증상 · 치료 · this stage) under the patient's photo, the disease's
        # sample photos under the sample, the picture's stages under the picture
        self.lbl_words = QLabel()
        self.lbl_words.setWordWrap(False)
        self.lbl_words.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_words.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.lbl_words.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                               Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self._words_more = False                      # 0.13.44: 지금 단계 · 증상 first; 자세히 ▾ shows the rest
        self.lbl_words.linkActivated.connect(self._toggle_words)
        # 0.13.44: the words side by side across the width — 지금 단계 · 증상 · 어떤 병인가요 · 치료 · 관리
        # 0.13.44: only the titles in sight; the mouse on one shows its words under it
        self.word_cols = [_HoverTitle() for _ in range(4)]
        words_box = QWidget()
        wv = QVBoxLayout(words_box)
        wv.setContentsMargins(0, 0, 0, 0)
        wv.setSpacing(4)
        cols = QHBoxLayout()                          # the name, then 지금 단계 · 증상 · 어떤 병인가요 · 치료 · 관리
        cols.setSpacing(6)
        cols.addWidget(self.lbl_words)
        for lb in self.word_cols:
            cols.addWidget(lb)
        cols.addStretch(1)
        wv.addLayout(cols)
        self.word_row = cols
        self.words = QScrollArea()
        self.words.setObjectName("sampleWords")
        self.words.setWidget(words_box)
        self.words.setWidgetResizable(True)
        self.words.setFrameShape(QScrollArea.Shape.NoFrame)
        self.words.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._stage_title = ""
        self.words_level = 0                          # how much of the line over the sample gave way (_fit_words)
        self.words.installEventFilter(self)           # (narrower: fewer words in the titles — _fit_words)
        self.lbl_words.setContentsMargins(4, 2, 8, 2)
        self.stage_box = QWidget()                    # (the disease's photos as a list, out of sight: the row
        gb = QVBoxLayout(self.stage_box)              # at the top chooses them)
        gb.setContentsMargins(0, 0, 0, 0)
        gb.addLayout(srow)
        self.strip_box = self.stage_box
        self.stage_buttons: list[QPushButton] = []
        # 0.13.44: the names of the numbered marks, in the band (so nothing covers the sample photo)
        self.lbl_marks = QLabel()
        self.lbl_marks.setObjectName("sampleMarkNames")
        self.lbl_marks.setWordWrap(True)
        self.lbl_marks.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_marks.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.lbl_marks.setContentsMargins(8, 4, 8, 4)
        self.lbl_marks.setStyleSheet(f"QLabel#sampleMarkNames {{ background: {theme.CARD}; border-radius: 8px; }}")
        self.lbl_marks.setFixedWidth(270)
        # 0.13.44: the disease in words over its photo (right, at the top — under the tabs), not under the photos;
        # the names of the numbered marks show when the mouse is on a number (no list under the photos)
        self.words.setFixedHeight(40)
        self.sample_v.insertWidget(1, self.words)
        self.lbl_marks.hide()
        band = QHBoxLayout()
        band.addWidget(self.lbl_marks)
        self.stage_box.hide()
        self.explain.stageChanged.connect(self._stage_changed)

        # 0.13.44: the diseases, left to right at the top — each its first photo; the mouse on one drops its
        # photos down under it (ui/sample_bar.py)
        self.bar = DiseaseBar(note=self.lib.note)
        self.bar.diseasePicked.connect(self._pick_disease)
        self.bar.samplePicked.connect(self._pick_sample)
        barrow = QHBoxLayout()
        barrow.setSpacing(6)
        barrow.addWidget(self.bar, 1)
        barrow.addWidget(self.b_disease_menu, 0, Qt.AlignmentFlag.AlignTop)
        self.pick_row.hide()                          # (the drop-down stays as the choice, out of sight)

        compare = QWidget()
        rl = QVBoxLayout(compare)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addLayout(barrow)
        rl.addWidget(photos, 1)
        rl.addLayout(band)
        rl.addLayout(brow)

        lay = QVBoxLayout(self)
        lay.addWidget(compare, 1)

        self._fill_diseases()
        self.refresh_patient()
        self._fill_words()

    # -- 샘플과 비교 | 환자 설명 그림 ----------------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        """``"compare"``: the sample photo (탭 사진); ``"explain"``: the disease explained (탭 기전)."""
        explain = mode == "explain"
        (self.seg_explain if explain else self.seg_compare).setChecked(True)
        self.pages.setCurrentWidget(self.explain_page if explain else self.v_sample)
        for w in (self.b_prev, self.b_next):
            w.setVisible(not explain)
        for w in (self.lbl_stage_row, self.stage_pick):
            w.setVisible(explain and self.stage_pick.count() > 1)
        if explain:
            self.explain.set_disease(self.current_disease())
        self._show_sample_head()
        self._fill_words()

    def _pick_disease(self, name: str) -> None:
        self.select_disease(name)

    def _pick_sample(self, name: str, path: str) -> None:
        """A photo dropped down under a disease: that photo, on the 사진 tab."""
        self.select_disease(name)
        self.select_sample(Path(path))
        self.set_mode("compare")

    def select_sample(self, path: Path) -> None:
        for i in range(self.strip.count()):
            if Path(self.strip.item(i).data(PATH_ROLE)) == path:
                self.strip.setCurrentRow(i)
                return

    def _show_side_explain(self, on: bool) -> None:
        self._fill_words()

    def _fill_words(self) -> None:
        """The chosen disease in words under the photos, side by side: 지금 단계 · 증상 · 어떤 병인가요 · 치료."""
        on = self.c_explain.isChecked()
        name = self.current_disease()
        d = D.find(name)
        ex = self.explain                              # (the stage chosen on the 기전 tab)
        self.words.setVisible(on)
        if on:
            ex.set_disease(name)
            names = [st.name for st in d.stages] if d is not None else []
            if [self.stage_pick.itemText(i) for i in range(self.stage_pick.count())] != names:
                self.stage_pick.blockSignals(True)
                self.stage_pick.clear()
                self.stage_pick.addItems(names)
                self.stage_pick.blockSignals(False)
            stage_on = len(names) > 1 and self.mode_key() == "explain"
            self.lbl_stage_row.setVisible(stage_on)
            self.stage_pick.setVisible(stage_on)
            if 0 <= ex.stage < len(names):
                self.stage_pick.blockSignals(True)
                self.stage_pick.setCurrentIndex(ex.stage)
                self.stage_pick.blockSignals(False)
        if d is None:
            self.lbl_words.setText("")
            for lb in self.word_cols:
                lb.hide()
            return
        head = f"<span style='color:{theme.TEAL}; font-weight:700; font-size:13px'>"
        body = "<div style='font-size:13px; line-height:130%'>"
        k = ex.stage
        st = d.stages[k] if len(d.stages) > 1 and 0 <= k < len(d.stages) else None
        cols = [(f"지금 단계 — {st.name}" if st else "", st.text if st else ""),
                ("증상", d.symptoms), ("어떤 병인가요", d.about), ("치료 · 관리", d.care)]
        for lb, (title, text) in zip(self.word_cols, cols):
            lb.setVisible(bool(text))
            lb.set_words(title, f"{body}{head}{title}</span><br>{text}</div>")
        self._stage_title = cols[0][0]
        self._fit_words()

    WORDS_LEVELS = 3

    def _fit_words(self, room: int | None = None) -> None:
        """The disease's name and the titles of its words on one line over the sample, every title in sight
        (0.13.69): where the line is too narrow (a laptop's screen), the English name goes first, then the
        stage's name after 지금 단계 (it is in the words under that title). ``room``: the line's width (its
        viewport's, unless it is being resized to that)."""
        if D.find(self.current_disease()) is None:
            return
        room = self.words.viewport().width() if room is None else room
        for level in range(self.WORDS_LEVELS):
            if self._words_at(level) <= room:
                break
        self.words_level = level

    def _words_at(self, level: int) -> int:
        """The line over the sample set as at ``level`` — 0: all of it · 1: without the English name · 2: and
        지금 단계 without its stage's name —, and how wide it is then."""
        d = D.find(self.current_disease())
        if d is None:
            return 0
        english = f"&nbsp; <span style='color:{theme.TEXT3}; font-size:13px'>{d.english}</span>" if level < 1 else ""
        self.lbl_words.setText(f"<b style='font-size:16px'>{d.name}</b>{english}")
        self.lbl_words.setToolTip("" if english else d.english)
        if self._stage_title:
            self.word_cols[0].setText(f"{self._stage_title if level < 2 else '지금 단계'} ▾")
        self.word_row.invalidate()                    # (its size as the new words make it, now)
        return self.words.widget().sizeHint().width()

    def eventFilter(self, obj, e) -> bool:
        if obj is self.words and e.type() == QEvent.Type.Resize:
            self._fit_words(e.size().width())      # (its viewport is not yet resized: NoFrame, the same width)
        return super().eventFilter(obj, e)

    def _pick_stage(self, k: int) -> None:
        self.explain.set_stage(k)

    def _toggle_words(self, href: str) -> None:
        self._words_more = href == "more"
        self._fill_words()

    def _fill_marks(self) -> None:
        """The names of the numbered marks on the sample, beside the words."""
        rows = self.marks.legend_rows()               # (kept as text; the names show on the numbers themselves)
        badge = "background:#ffd60a; color:#1c1c1e; font-weight:700"
        self.lbl_marks.setText(
            f"<div style='font-size:12px; line-height:118%'><b>사진의 병변</b><br>" +
            "<br>".join(f"<span style='{badge}'>&nbsp;{n}&nbsp;</span>&nbsp; {t}" for n, t in rows) + "</div>")

    def _stage_changed(self, _k: int) -> None:
        self._fill_words()

    def mode_key(self) -> str:
        return "explain" if self.pages.currentWidget() is self.explain_page else "compare"

    # -- the patient's photo ---------------------------------------------------------------------
    def refresh_patient(self) -> None:
        """The patient's photo on screen in the main window (as shown there)."""
        got = self._take_current() if self._take_current else None
        if got is None:
            self.v_patient.set_rgb(None)
            self.lbl_patient.setText("환자 사진 — 주 화면에서 사진을 고르세요")
            return
        rgb, text = got
        self.set_patient_photo(rgb, text)

    def set_patient_photo(self, rgb: np.ndarray | None, text: str = "") -> None:
        keep = self.v_patient.has_image() and rgb is not None and self.v_patient._rgb is not None \
            and self.v_patient._rgb.shape == rgb.shape
        self.v_patient.set_rgb(rgb, keep_view=keep)
        self.lbl_patient.setText(f"<b>환자 사진</b>  {text}" if text else "<b>환자 사진</b>")
        if not keep:
            QTimer.singleShot(0, self, lambda: self._follow(self.v_sample))

    # -- diseases ----------------------------------------------------------------------------------
    def current_disease(self) -> str | None:
        k = self.diseases.currentIndex()
        return self.diseases.itemData(k) if k >= 0 else None

    def _fill_diseases(self, select: str | None = None) -> None:
        select = select or self.current_disease()
        self.diseases.blockSignals(True)
        self.diseases.clear()
        for name in self.lib.diseases():
            n = self.lib.count(name)
            self.diseases.addItem(f"{name}  ({n})" if n else name, name)
        self.diseases.blockSignals(False)
        names = self.lib.diseases()
        if not names:
            self._fill_samples()
            self._fill_bar()
            return
        if select not in names:   # the first one with photos, else the first
            select = next((d for d in names if self.lib.count(d)), names[0])
        self.diseases.setCurrentIndex(names.index(select))
        self._fill_samples()
        self._fill_bar()

    def _fill_bar(self) -> None:
        self.bar.set_diseases([(n, self.lib.photos(n)) for n in self.lib.diseases()], self.current_disease(), self._sample)

    def _disease_changed(self) -> None:
        self._fill_samples()
        if self.mode_key() == "explain":       # (drawn only when it is looked at)
            self.explain.set_disease(self.current_disease())
        self._show_sample_head()
        self._fill_words()

    def select_disease(self, name: str) -> None:
        names = self.lib.diseases()
        if name in names:
            self.diseases.setCurrentIndex(names.index(name))

    def _ask_name(self, title: str, text: str = "") -> str | None:
        name, ok = QInputDialog.getText(self, title, "질환 이름", text=text)
        return name.strip() if ok and name.strip() else None

    def _add_disease(self) -> None:
        name = self._ask_name("질환 추가")
        if name is None:
            return
        try:
            name = self.lib.add_disease(name)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "질환 추가", str(e))
            return
        self._fill_diseases(select=name)

    def _rename_disease(self) -> None:
        old = self.current_disease()
        if old is None:
            return
        new = self._ask_name("질환 이름 바꾸기", old)
        if new is None or new == old:
            return
        try:
            new = self.lib.rename_disease(old, new)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "질환 이름 바꾸기", str(e))
            return
        self._fill_diseases(select=new)

    def _remove_disease(self) -> None:
        name = self.current_disease()
        if name is None:
            return
        n = self.lib.count(name)
        more = f"\n샘플 사진 {n}장도 함께 지워집니다." if n else ""
        if QMessageBox.question(self, "질환 삭제", f"'{name}'을(를) 지울까요?{more}") != QMessageBox.StandardButton.Yes:
            return
        try:
            self.lib.remove_disease(name)
        except OSError as e:
            QMessageBox.warning(self, "질환 삭제", str(e))
        self._fill_diseases()

    def _sync_counts(self) -> None:
        for i in range(self.diseases.count()):
            name = self.diseases.itemData(i)
            n = self.lib.count(name)
            self.diseases.setItemText(i, f"{name}  ({n})" if n else name)
        self.bar.forget_thumbs()
        self._fill_bar()

    # -- the disease's samples ---------------------------------------------------------------------
    def _fill_samples(self, select: Path | None = None) -> None:
        disease = self.current_disease()
        self.strip.blockSignals(True)
        self.strip.clear()
        paths = self.lib.photos(disease) if disease else []
        for p in paths:
            it = QListWidgetItem(p.stem.rsplit("_", 1)[-1])
            it.setData(PATH_ROLE, str(p))
            note = self.lib.note(p)
            it.setToolTip(note or p.name)
            try:
                it.setIcon(QIcon(QPixmap.fromImage(to_qimage(imaging.load_reduced(p, 2 * THUMB.width())))))
            except Exception:                  # (an unreadable file: listed, without a picture)
                pass
            self.strip.addItem(it)
        self.strip.blockSignals(False)
        for b in (self.b_add, self.b_take, self.b_rename, self.b_del_disease):
            b.setEnabled(disease is not None and (b is not self.b_take or self._take_current is not None))
        if paths:
            k = next((i for i, p in enumerate(paths) if select is not None and p == select), 0)
            self.strip.setCurrentRow(k)
            self._show_sample(self.strip.item(k))
        else:
            self._show_sample(None)

    def _show_sample(self, item: QListWidgetItem | None) -> None:
        disease = self.current_disease() or ""
        paths = [Path(self.strip.item(i).data(PATH_ROLE)) for i in range(self.strip.count())]
        path = Path(item.data(PATH_ROLE)) if item is not None else None
        self._sample = path
        self.b_remove.setEnabled(path is not None)
        self.note.setEnabled(path is not None)
        self.b_marks.setEnabled(path is not None)
        self.marks.set_marks([])
        self.b_prev.setEnabled(path is not None and paths.index(path) > 0)
        self.b_next.setEnabled(path is not None and paths.index(path) < len(paths) - 1)
        if path is None:
            self.bar.set_current(disease or None)
            self.v_sample.set_rgb(None)
            self.note.setText("")
            self._head(f"<b>{disease}</b> — 샘플 사진이 없습니다. [사진 추가…] · 파일을 끌어다 놓기 · "
                                    "[보고 있는 사진을 샘플로]로 등록하세요" if disease else "샘플")
            return
        try:
            rgb = imaging.load_rgb(path)
        except Exception as e:
            self.v_sample.set_rgb(None)
            self._head(f"<b>{disease}</b> — 사진을 열 수 없습니다: {e}")
            return
        self.v_sample.set_rgb(rgb)
        self.marks.set_marks(self.lib.marks(path))
        note = self.lib.note(path)
        self.note.setText(note)
        k = paths.index(path) + 1
        credit = self.lib.credit(path)
        self._head(f"<b>{disease}</b>  {k} / {len(paths)}" + (f"  —  {note}" if note else "") +
                                (f"<br><span style='color:{theme.TEXT3}; font-size:11px'>출처: {credit}</span>"
                                 if credit else ""))
        self.bar.set_current(disease, path)
        QTimer.singleShot(0, self, lambda: self._follow(self.v_patient))

    def _head(self, text: str) -> None:
        self._photo_head = text
        self._show_sample_head()

    def _show_sample_head(self) -> None:
        """Over the photo: which photo of the disease · its note; on the 기전 tab: the disease."""
        if self.mode_key() == "explain":
            d = self.current_disease() or ""
            self.lbl_sample.setText(f"<span style='color:{theme.TEXT2}'>단계별 그림 · 기전 — 진행 단계를 골라 설명</span>")
        else:
            self.lbl_sample.setText(getattr(self, "_photo_head", "샘플"))

    def _save_marks(self) -> None:
        if self._sample is not None:
            self.lib.set_marks(self._sample, self.marks.marks())

    def _step(self, d: int) -> None:
        k = self.strip.currentRow() + d
        if 0 <= k < self.strip.count():
            self.strip.setCurrentRow(k)

    def _save_note(self) -> None:
        if self._sample is None:
            return
        self.lib.set_note(self._sample, self.note.text())
        it = self.strip.currentItem()
        if it is not None:
            it.setToolTip(self.note.text().strip() or self._sample.name)
        self._show_sample(it)

    # -- registering -----------------------------------------------------------------------------
    def add_files(self, files: list[str]) -> int:
        disease = self.current_disease()
        if disease is None or not files:
            return 0
        added, bad, last = 0, [], None
        for f in files:
            try:
                last = self.lib.add_file(disease, f)
                added += 1
            except (ValueError, OSError) as e:
                bad.append(f"{Path(f).name}: {e}")
        self._sync_counts()
        self._fill_samples(select=last)
        if bad:
            QMessageBox.warning(self, "사진 추가", "추가하지 못한 파일:\n" + "\n".join(bad[:10]))
        return added

    def _add_files(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(PHOTO_EXTS))
        files, _ = QFileDialog.getOpenFileNames(self, f"'{self.current_disease()}' 샘플 사진", "",
                                                f"영상 ({exts});;모든 파일 (*)")
        self.add_files(files)

    def _take(self) -> None:
        disease = self.current_disease()
        got = self._take_current() if self._take_current else None
        if disease is None or got is None:
            QMessageBox.information(self, "샘플로 등록", "주 화면에서 사진을 먼저 고르세요.")
            return
        rgb, _ = self._take_current(masked=True) or got
        note, ok = QInputDialog.getText(self, "보고 있는 사진을 샘플로", f"'{disease}' 샘플의 설명 (비워 두어도 됩니다)\n"
                                        "사진 원 밖(환자 이름 등이 찍히는 곳)은 검게 저장합니다")
        if not ok:
            return
        path = self.lib.add_rgb(disease, rgb, note)
        self._sync_counts()
        self._fill_samples(select=path)

    def _remove_sample(self) -> None:
        if self._sample is None:
            return
        if QMessageBox.question(self, "샘플 삭제", "이 샘플 사진을 지울까요?") != QMessageBox.StandardButton.Yes:
            return
        k = self.strip.currentRow()
        self.lib.remove_photo(self._sample)
        self._sync_counts()
        paths = self.lib.photos(self.current_disease() or "")
        self._fill_samples(select=paths[min(k, len(paths) - 1)] if paths else None)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls() and self.current_disease() is not None:
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        files = [f for f in files if Path(f).suffix.lower() in PHOTO_EXTS]
        if files:
            self.add_files(files)
            e.acceptProposedAction()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._halve()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        QTimer.singleShot(0, self, self._halve)

    def _halve(self) -> None:
        """The patient's photo and the disease's: half and half of the width."""
        w = sum(self.photos.sizes())
        if w > 0:
            self.photos.setSizes([w // 2, w - w // 2])

    # -- 함께 확대 · 이동 ----------------------------------------------------------------------------
    @staticmethod
    def _shown(view: ImageView) -> QRectF | None:
        """The part of the photo shown, as fractions of the photo (0 … 1)."""
        if not view.has_image() or view._rgb is None:
            return None
        h, w = view._rgb.shape[:2]
        r = view.mapToScene(view.viewport().rect()).boundingRect()
        return QRectF(r.x() / w, r.y() / h, r.width() / w, r.height() / h)

    def _follow(self, src: ImageView) -> None:
        """The other photo shows the same part of itself as ``src`` (함께 확대 · 이동)."""
        if self._syncing or not self.c_sync.isChecked():
            return
        dst = self.v_sample if src is self.v_patient else self.v_patient
        part = self._shown(src)
        if part is None or not dst.has_image() or dst._rgb is None:
            return
        h, w = dst._rgb.shape[:2]
        self._syncing = True
        try:
            if not src.zoomed_in():        # the whole photo on one side: the whole photo on the other, as
                dst.fit()                  # large as its place allows (0.13.44 — not its empty margins too)
                return
            dst.zoom_to_rect(QRectF(part.x() * w, part.y() * h, part.width() * w, part.height() * h), animate=False)
        finally:
            self._syncing = False
