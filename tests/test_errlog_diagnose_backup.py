"""오류 기록 (errlog), 진단 파일 (diagnose), 사진 파일 백업 (photobackup)."""
import json
import logging
import os
import sys
import time
import zipfile
from datetime import date
from pathlib import Path

from fundusview import diagnose, errlog, photobackup
from fundusview.config import Settings, WatchFolder


def test_redact_keeps_no_patient_folder_id_or_birth_date():
    s = errlog.redact(r"읽지 못함: C:\Fundus\홍길동_12345678\IMG_0031.jpg (생년월일 1957-03-02, ID 0012345)")
    assert "홍길동" not in s and "12345678" not in s and "1957" not in s and "0012345" not in s
    assert "IMG_0031.jpg" in s
    assert "홍길동" not in errlog.redact("/home/a/홍길동/x.png")


def test_log_writes_a_file_a_day_without_patient_data(tmp_path):
    errlog.install(tmp_path)
    try:
        errlog.error("못 엶: %s", "/photos/김철수/a.jpg")
        try:
            raise ValueError("/photos/김철수/b.jpg 망가짐")
        except ValueError:
            errlog.error("실패", exc_info=sys.exc_info())
        errlog.started("0.0.0", {"그래픽": "auto"})
    finally:
        errlog.uninstall()
    files = errlog.files(tmp_path)
    assert len(files) == 1 and files[0].name == time.strftime("%Y-%m-%d") + errlog.SUFFIX
    text = files[0].read_text(encoding="utf-8")
    assert "김철수" not in text and "a.jpg" in text and "ValueError" in text and "시작 — 안저 뷰어 0.0.0" in text


def test_old_day_files_are_removed(tmp_path):
    logs = errlog.log_dir(tmp_path)
    logs.mkdir()
    for d in ("2026-10-01", "2026-11-20", "2026-11-29"):
        (logs / f"{d}{errlog.SUFFIX}").write_text("x", encoding="utf-8")
    assert errlog.prune(logs, 30, date(2026, 11, 29)) == 1
    assert [f.name[:10] for f in errlog.files(tmp_path)] == ["2026-11-29", "2026-11-20"]


def test_uncaught_exceptions_are_logged_and_passed_on(tmp_path):
    seen = []
    old = sys.excepthook
    sys.excepthook = lambda *a: seen.append(a[0])
    try:
        errlog.install(tmp_path)
        try:
            raise RuntimeError("터짐")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())
    finally:
        errlog.uninstall()
        sys.excepthook = old
    assert seen == [RuntimeError]
    assert "처리되지 않은 오류" in errlog.files(tmp_path)[0].read_text(encoding="utf-8")


def test_database_errors_go_to_the_log(tmp_path):
    from fundusview.db import Database
    errlog.install(tmp_path)
    try:
        db = Database(tmp_path / "fundus.db")
        db.log("error", "가져오기 실패", "/x/박영희/c.jpg")
        db.log("info", "보통 일")
        db.close()
    finally:
        errlog.uninstall()
    text = errlog.files(tmp_path)[0].read_text(encoding="utf-8")
    assert "가져오기 실패" in text and "c.jpg" in text and "박영희" not in text and "보통 일" not in text


def test_diagnostic_zip_has_what_it_says_and_no_secrets(tmp_path):
    from fundusview.db import Database
    s = Settings(library_dir=str(tmp_path / "lib"), share_key="비밀암호", pacs_host="10.0.0.5", last_patient="P123",
                 watch_folders=[WatchFolder(path="D:/Camera", profile="reticam")])
    (tmp_path / "lib").mkdir()
    db = Database(tmp_path / "lib" / "fundus.db")
    errlog.install(tmp_path)
    try:
        errlog.error("예시 오류")
    finally:
        errlog.uninstall()
    out = diagnose.build(tmp_path / diagnose.file_name("2026-11-29"), s, db, logs_from=tmp_path)
    db.close()
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        assert {"1_프로그램과_컴퓨터.txt", "2_설정.json", "3_데이터베이스_점검.txt", "4_감시_폴더.txt", "읽어보기.txt"} <= set(names)
        assert any(n.startswith("오류기록/") for n in names)
        st = json.loads(z.read("2_설정.json"))
        assert st["share_key"] == "(가림)" and st["pacs_host"] == "(가림)" and "last_patient" not in st
        everything = b"".join(z.read(n) for n in names).decode("utf-8")
        assert "비밀암호" not in everything and "10.0.0.5" not in everything and "P123" not in everything
        assert "D:/Camera" in z.read("4_감시_폴더.txt").decode("utf-8")
    assert not list(tmp_path.glob("*.part"))


def _library(tmp_path):
    lib = tmp_path / "lib"
    (lib / "2026" / "P1").mkdir(parents=True)
    (lib / "backups").mkdir()
    (lib / "2026" / "P1" / "a.jpg").write_bytes(b"a" * 100)
    (lib / "backups" / "fundus-20261129-090000.db").write_bytes(b"db")
    for n in ("fundus.db", "fundus.db-wal", "fundus.db-shm", "x.jpg.part"):
        (lib / n).write_bytes(b"live")
    return lib


def test_photo_backup_copies_photos_and_db_backups_but_not_the_live_database(tmp_path):
    lib, dest = _library(tmp_path), tmp_path / "usb"
    dest.mkdir()
    p = photobackup.plan(lib, dest)
    assert p.new == 2 and p.total == 2
    r = photobackup.copy(p)
    out = photobackup.target(dest)
    assert r.copied == 2 and not r.failed
    assert (out / "2026" / "P1" / "a.jpg").read_bytes() == b"a" * 100
    assert (out / "backups" / "fundus-20261129-090000.db").exists()
    assert not (out / "fundus.db").exists() and not list(out.rglob("*.part"))
    assert photobackup.plan(lib, dest).new == 0                     # the second time: nothing new
    (lib / "2026" / "P1" / "b.jpg").write_bytes(b"b")
    assert [s.name for s, _, _ in photobackup.plan(lib, dest).files] == ["b.jpg"]
    (lib / "2026" / "P1" / "a.jpg").unlink()                        # removed in the library: kept in the copy
    photobackup.copy(photobackup.plan(lib, dest))
    assert (out / "2026" / "P1" / "a.jpg").exists()


def test_photo_backup_can_be_stopped_and_goes_on_later(tmp_path):
    lib, dest = _library(tmp_path), tmp_path / "usb"
    r = photobackup.copy(photobackup.plan(lib, dest), lambda done, total, name: done < 1)
    assert r.stopped and r.copied == 1
    assert photobackup.plan(lib, dest).new == 1


def test_a_backup_inside_the_library_never_copies_itself(tmp_path):
    lib = _library(tmp_path)
    p = photobackup.plan(lib, lib)
    photobackup.copy(p)
    assert photobackup.plan(lib, lib).new == 0


def test_reminder_after_seven_days():
    s = Settings()
    assert "아직 다른 디스크에" in photobackup.reminder(s)
    s.photo_backup_dir = "E:/백업"
    assert "한 번도" in photobackup.reminder(s)
    s.photo_backup_at = "2026-11-25"
    assert photobackup.reminder(s, date(2026, 11, 29)) == ""
    assert "7일" in photobackup.reminder(s, date(2026, 12, 2))
    s.photo_backup_remind = False
    assert photobackup.reminder(s, date(2026, 12, 30)) == ""


def test_settings_keep_the_backup_place(tmp_path):
    s = Settings(photo_backup_dir="E:/b", photo_backup_at="2026-11-29")
    s.save(tmp_path / "settings.json")
    t = Settings.load(tmp_path / "settings.json")
    assert (t.photo_backup_dir, t.photo_backup_at, t.photo_backup_remind) == ("E:/b", "2026-11-29", True)


def test_the_database_window_backs_up_the_photos(tmp_path):
    """파일 → 데이터베이스 관리… → 사진 파일 백업: no place yet → says so; a place → what is new, then copies it."""
    from PySide6.QtWidgets import QApplication

    from fundusview.db import Database
    from fundusview.ui.dbadmin_dialog import DatabaseDialog

    QApplication.instance() or QApplication([])
    lib = _library(tmp_path)
    (lib / "fundus.db").unlink()
    db = Database(lib / "fundus.db")
    s = Settings(library_dir=str(lib))
    dlg = DatabaseDialog(db, s)
    try:
        assert "아직 백업할 곳을 정하지 않았습니다" in dlg.lbl_photo.text() and not dlg.b_photo_copy.isEnabled()
        dest = tmp_path / "usb"
        dest.mkdir()
        dlg.choose_photo_dest(str(dest))
        assert s.photo_backup_dir == str(dest) and "새로 복사할 파일 2개" in dlg.lbl_photo.text()
        r = dlg.run_photo_backup(ask=False)
        assert r.copied == 2 and s.photo_backup_at == date.today().isoformat()
        assert "모두 백업되어 있습니다" in dlg.lbl_photo.text() and "오늘" in dlg.lbl_photo.text()
        s.photo_backup_dir = str(tmp_path / "빠진외장하드")
        dlg.photo_check()
        assert "연결되어 있지 않습니다" in dlg.lbl_photo.text() and not dlg.b_photo_copy.isEnabled()
        dlg.c_photo_remind.setChecked(False)
        assert s.photo_backup_remind is False
    finally:
        dlg.deleteLater()
        db.close()


def test_help_menu_makes_the_diagnostic_file(tmp_path):
    from PySide6.QtWidgets import QApplication

    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    QApplication.instance() or QApplication([])
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False), db)
    try:
        helpm = next(a.menu() for a in w.menuBar().actions() if a.text().startswith("도움말"))
        assert any(a.text() == "진단 파일 만들기…" for a in helpm.actions())
        out = w.make_diagnostics(str(tmp_path / "진단.zip"))
        assert out and zipfile.is_zipfile(out) and "진단 파일을 만들었습니다" in w.lbl_status.text()
    finally:
        w.close()
        w.deleteLater()
        db.close()
