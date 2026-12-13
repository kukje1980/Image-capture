"""파일 → 데이터베이스 관리…: the backups of the library's database, its check-up, going back to a backup
(dbadmin.py does the work)."""
from __future__ import annotations

import os
import shutil
from datetime import date

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox, QProgressDialog, QPushButton, QVBoxLayout)

from .. import dbadmin, photobackup
from . import theme
from .widgets import window_controls


class DatabaseDialog(QDialog):
    def __init__(self, db, settings, parent=None):
        super().__init__(parent)
        self.db, self.settings = db, settings
        self.restore_asked = False                   # 되돌리기 was asked for: the program should start again
        self.setWindowTitle("데이터베이스 관리")
        self.setMinimumSize(620, 600)
        window_controls(self, 680, 640)  # (0.13.70) – □ ✕ · no larger than the screen
        lay = QVBoxLayout(self)
        intro = QLabel("환자 목록과 사진 정보(환자 지정 · 유두 · 황반 위치 · 메모)는 데이터베이스 파일 하나에 들어 있습니다. "
                       "프로그램을 켜는 날마다 한 번 자동으로 백업하고, 최근 "
                       f"{dbadmin.KEEP}개를 보관합니다. 사진 파일은 아래 [사진 파일 백업]으로 다른 디스크에 복사하세요.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.lbl_state = QLabel("")
        self.lbl_state.setWordWrap(True)
        self.lbl_state.setObjectName("dbState")
        lay.addWidget(self.lbl_state)
        row = QHBoxLayout()
        self.b_check = QPushButton("지금 점검")
        self.b_check.setToolTip("데이터베이스 파일이 온전한지, 사진 파일이 제자리에 있는지 확인합니다")
        self.b_check.clicked.connect(self.run_check)
        self.b_backup = QPushButton("지금 백업")
        self.b_backup.setObjectName("primary")
        self.b_backup.clicked.connect(self.run_backup)
        self.b_folder = QPushButton("백업 폴더 열기")
        self.b_folder.clicked.connect(self.open_folder)
        for b in (self.b_check, self.b_backup, self.b_folder):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(QLabel("백업 목록 (최근 것이 위)"))
        self.list = QListWidget()
        self.list.setObjectName("dbBackups")
        self.list.currentRowChanged.connect(lambda _r: self._sync())
        lay.addWidget(self.list, 1)
        self.lbl_note = QLabel("")
        self.lbl_note.setWordWrap(True)
        self.lbl_note.setStyleSheet(f"color:{theme.TEXT3}")
        lay.addWidget(self.lbl_note)
        row = QHBoxLayout()
        self.b_restore = QPushButton("고른 백업으로 되돌리기…")
        self.b_restore.setToolTip("프로그램을 다시 시작할 때 이 백업으로 되돌립니다 — 지금의 데이터베이스는 옆에 보관합니다")
        self.b_restore.clicked.connect(self.ask_restore)
        self.b_cancel = QPushButton("되돌리기 취소")
        self.b_cancel.clicked.connect(self.cancel_restore)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        row.addWidget(self.b_restore)
        row.addWidget(self.b_cancel)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self._build_photo_backup(lay)
        self.fill()
        self.run_check(files=False)

    @property
    def library(self):
        return self.settings.library

    def fill(self) -> None:
        self.backups = [dbadmin.describe(b) for b in dbadmin.list_backups(self.library)]
        self.list.clear()
        for b in self.backups:
            what = (f"환자 {b.patients}명 · 사진 {b.images}장" if b.patients is not None else "읽을 수 없음")
            QListWidgetItem(f"{b.label}    {what}", self.list)
        if self.backups:
            self.list.setCurrentRow(0)
        self._sync()

    def _sync(self) -> None:
        b = self.current()
        self.b_restore.setEnabled(b is not None and b.patients is not None)
        wanted = dbadmin.pending_restore(self.library)
        self.b_cancel.setVisible(wanted is not None)
        if wanted is not None:
            self.lbl_note.setText(f"다음에 프로그램을 시작할 때 백업 「{wanted.name}」으로 되돌립니다.")
        elif not self.backups:
            self.lbl_note.setText("아직 백업이 없습니다 — [지금 백업]을 누르세요.")
        else:
            self.lbl_note.setText("")

    def current(self):
        r = self.list.currentRow()
        return self.backups[r] if 0 <= r < len(self.backups) else None

    def run_check(self, files: bool = True) -> dbadmin.Report:
        rep = dbadmin.check(self.db, files=bool(files))
        color = theme.GREEN if rep.ok else theme.ORANGE
        head = "이상 없음" if rep.ok else "확인이 필요합니다"
        self.lbl_state.setText(f"<b style='color:{color}'>{head}</b><br>" + "<br>".join(rep.lines()))
        self.report = rep
        return rep

    def run_backup(self) -> None:
        try:
            b = dbadmin.backup(self.db, self.library)
        except Exception as exc:
            QMessageBox.warning(self, "백업", f"백업하지 못했습니다.\n{exc}")
            return
        self.fill()
        self.lbl_note.setText(f"백업했습니다: {b.path.name}")

    def open_folder(self) -> None:
        folder = dbadmin.backup_dir(self.library)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def ask_restore(self) -> None:
        b = self.current()
        if b is None:
            return
        ok = QMessageBox.question(
            self, "백업으로 되돌리기",
            f"{b.label}의 백업(환자 {b.patients}명 · 사진 {b.images}장)으로 되돌릴까요?\n\n"
            "그 뒤에 가져온 사진과 고친 환자 정보는 목록에서 사라집니다 (사진 파일은 그대로 남습니다).\n"
            "지금의 데이터베이스는 지우지 않고 옆에 보관합니다.\n프로그램을 다시 시작하면 적용됩니다.")
        if ok != QMessageBox.StandardButton.Yes:
            return
        try:
            dbadmin.backup(self.db, self.library)          # (what there is now, among the backups too)
            dbadmin.request_restore(self.library, b.path)
        except Exception as exc:
            QMessageBox.warning(self, "백업으로 되돌리기", f"되돌리기를 준비하지 못했습니다.\n{exc}")
            return
        self.restore_asked = True
        self.fill()

    def cancel_restore(self) -> None:
        dbadmin.cancel_restore(self.library)
        self.restore_asked = False
        self._sync()

    # -- 사진 파일 백업 (photobackup.py) -------------------------------------------------------------
    def _build_photo_backup(self, lay) -> None:
        """At the bottom, above 되돌리기 · 닫기: where the photos are copied to, when last, and the button."""
        at = lay.count() - 1
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color:{theme.SEP}")
        head = QLabel("<b>사진 파일 백업</b> — 다른 디스크(외장 하드 · NAS)에 사진 폴더 전체를 복사합니다. "
                      "처음 한 번 뒤에는 새로 들어온 사진만 복사합니다. 백업 쪽 파일은 지우지 않습니다.")
        head.setWordWrap(True)
        self.lbl_photo = QLabel("")
        self.lbl_photo.setObjectName("photoBackupState")
        self.lbl_photo.setWordWrap(True)
        self.lbl_photo.setTextFormat(Qt.TextFormat.RichText)
        row = QHBoxLayout()
        self.b_photo_dest = QPushButton("백업할 곳 고르기…")
        self.b_photo_dest.clicked.connect(lambda: self.choose_photo_dest())
        self.b_photo_copy = QPushButton("지금 사진 백업")
        self.b_photo_copy.setObjectName("primary")
        self.b_photo_copy.clicked.connect(lambda: self.run_photo_backup())
        self.c_photo_remind = QCheckBox(f"{photobackup.REMIND_DAYS}일이 지나면 시작할 때 알려 주기")
        self.c_photo_remind.setChecked(bool(self.settings.photo_backup_remind))
        self.c_photo_remind.toggled.connect(self._set_remind)
        row.addWidget(self.b_photo_dest)
        row.addWidget(self.b_photo_copy)
        row.addStretch(1)
        row.addWidget(self.c_photo_remind)
        line2 = QFrame()
        line2.setFrameShape(QFrame.Shape.HLine)
        line2.setStyleSheet(f"color:{theme.SEP}")
        for i, w in enumerate((line, head, self.lbl_photo, row, line2)):
            (lay.insertLayout if isinstance(w, QHBoxLayout) else lay.insertWidget)(at + i, w)
        self.photo_check()

    def _save(self) -> None:
        try:
            self.settings.save()
        except OSError:
            pass

    def _set_remind(self, on: bool) -> None:
        self.settings.photo_backup_remind = bool(on)
        self._save()

    def photo_check(self) -> photobackup.Plan | None:
        """The state line: where to, when last, how much is new."""
        dest = self.settings.photo_backup_dir
        self.b_photo_copy.setEnabled(bool(dest))
        if not dest:
            self.lbl_photo.setText(f"<span style='color:{theme.ORANGE}'><b>아직 백업할 곳을 정하지 않았습니다.</b></span> "
                                   "사진은 지금 이 컴퓨터의 디스크에만 있습니다.")
            return None
        if not os.path.isdir(dest):
            self.lbl_photo.setText(f"<span style='color:{theme.ORANGE}'><b>백업할 곳이 연결되어 있지 않습니다</b></span>"
                                   f" — {dest}<br>외장 하드를 꽂거나 NAS에 연결한 뒤 다시 여세요.")
            self.b_photo_copy.setEnabled(False)
            return None
        p = photobackup.plan(self.library, dest)
        n = photobackup.days_since(self.settings.photo_backup_at)
        when = "아직 한 번도 하지 않음" if n is None else ("오늘" if n == 0 else f"{n}일 전")
        late = n is None or n >= photobackup.REMIND_DAYS
        color = theme.ORANGE if (late and p.new) else theme.GREEN
        lines = [f"백업할 곳: {photobackup.target(dest)}",
                 f"마지막 백업: <b style='color:{color}'>{when}</b>",
                 f"사진 폴더: 파일 {p.total:,}개 · {photobackup.size_text(p.total_bytes)} — "
                 + (f"<b>새로 복사할 파일 {p.new:,}개 · {photobackup.size_text(p.new_bytes)}</b>" if p.new
                    else "모두 백업되어 있습니다")]
        if photobackup.same_disk(self.library, dest):
            lines.append(f"<span style='color:{theme.ORANGE}'>사진 폴더와 같은 디스크입니다 — 디스크가 고장 나면 "
                         "함께 잃습니다. 다른 디스크를 고르세요.</span>")
        self.lbl_photo.setText("<br>".join(lines))
        self.photo_plan = p
        return p

    def choose_photo_dest(self, folder: str | None = None) -> None:
        if folder is None:
            folder = QFileDialog.getExistingDirectory(self, "사진을 백업할 곳 (외장 하드 · NAS)",
                                                      self.settings.photo_backup_dir or "")
            if not folder:
                return
        self.settings.photo_backup_dir = folder
        self._save()
        self.photo_check()

    def run_photo_backup(self, ask: bool = True) -> photobackup.Result | None:
        p = self.photo_check()
        if p is None:
            return None
        if not p.new:
            self.settings.photo_backup_at = date.today().isoformat()
            self._save()
            self.photo_check()
            return photobackup.Result()
        free = None
        try:
            free = shutil.disk_usage(self.settings.photo_backup_dir).free
        except OSError:
            pass
        if free is not None and free < p.new_bytes:
            QMessageBox.warning(self, "사진 파일 백업", f"백업할 곳에 빈 공간이 모자랍니다 "
                                f"(필요 {photobackup.size_text(p.new_bytes)} · 남은 공간 {photobackup.size_text(free)}).")
            return None
        bar = None
        if ask:
            bar = QProgressDialog("사진을 복사하고 있습니다…", "멈추기", 0, max(p.new, 1), self)
            bar.setWindowTitle("사진 파일 백업")
            bar.setWindowModality(Qt.WindowModality.WindowModal)
            bar.setMinimumDuration(300)

        def step(done, total, name):
            if bar is None:
                return True
            bar.setValue(done)
            bar.setLabelText(f"사진을 복사하고 있습니다… {done:,} / {total:,}\n{name}")
            QApplication.processEvents()
            return not bar.wasCanceled()

        r = photobackup.copy(p, step)
        if bar is not None:
            bar.close()
        if not r.stopped and not r.failed:
            self.settings.photo_backup_at = date.today().isoformat()
            self._save()
        self.photo_check()
        msg = f"{r.copied:,}개 파일 ({photobackup.size_text(r.copied_bytes)})을 복사했습니다."
        if r.stopped:
            msg += " 중간에 멈췄습니다 — 다음에 [지금 사진 백업]을 누르면 이어서 복사합니다."
        if r.failed:
            msg += f" 복사하지 못한 파일 {len(r.failed)}개: " + ", ".join(n for n, _ in r.failed[:5])
        self.lbl_note.setText(msg)
        return r
