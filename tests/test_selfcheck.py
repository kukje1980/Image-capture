"""자가 점검 (selfcheck.py) · 가져오기 실패 목록 · 새 버전 알림 (updates.py)."""
from collections import namedtuple

from fundusview import selfcheck, updates
from fundusview.config import Settings, WatchFolder


def test_disk_space_is_told_only_when_low(tmp_path, monkeypatch):
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(selfcheck.shutil, "disk_usage", lambda p: Usage(100 << 30, 90 << 30, 10 << 30))
    assert selfcheck.disk(tmp_path) is None
    monkeypatch.setattr(selfcheck.shutil, "disk_usage", lambda p: Usage(100 << 30, 97 << 30, 3 << 30))
    f = selfcheck.disk(tmp_path)
    assert f.key == "disk" and "3.0 GB" in f.text and "장분" in f.text


def test_an_unreachable_watch_folder_is_told_a_switched_off_one_is_not(tmp_path):
    there = WatchFolder(path=str(tmp_path))
    gone = WatchFolder(path=str(tmp_path / "NAS_꺼짐"))
    off = WatchFolder(path=str(tmp_path / "안씀"), enabled=False)
    found = selfcheck.folders([there, gone, off])
    assert [f.path for f in found] == [gone.path] and "연결할 수 없습니다" in found[0].text
    assert selfcheck.summary(found) == "⚠ 감시 폴더 연결 끊김"
    assert selfcheck.summary(found * 2) == "⚠ 점검 2건" and selfcheck.summary([]) == ""


def test_failed_imports_are_listed_and_counted(tmp_path):
    from fundusview.db import Database
    db = Database(tmp_path / "fundus.db")
    try:
        assert selfcheck.database(db) == []
        db.mark_seen(str(tmp_path / "a.jpg"), 10, 1.0, "error", None, "파일을 읽을 수 없음")
        db.mark_seen(str(tmp_path / "b.jpg"), 10, 1.0, "imported", 1, "")
        found = selfcheck.database(db)
        assert [f.key for f in found] == ["failed"] and "1장" in found[0].text
        assert [r["path"] for r in db.failed_files()] == [str(tmp_path / "a.jpg")]
        db.forget_failed(str(tmp_path / "b.jpg"))                # (only failed ones are taken off)
        assert db.seen(str(tmp_path / "b.jpg")) is not None
        db.forget_failed(str(tmp_path / "a.jpg"))
        assert db.failed_files() == [] and selfcheck.database(db) == []
    finally:
        db.close()


def test_newer_version_from_the_release_notes():
    notes = "## 안저 사진 뷰어\\n\\n### 버전 0.13.30 — 무엇\\n…\\n### 버전 0.13.29 — 그 전"
    assert updates.version_in(notes) == "0.13.30"
    assert updates.newer("0.13.24", lambda: notes) == "0.13.30"
    assert updates.newer("0.13.30", lambda: notes) == "" and updates.newer("0.14.0", lambda: notes) == ""
    assert updates.parse("0.13.9") < updates.parse("0.13.10")

    def offline():
        raise OSError("no network")
    assert updates.newer("0.13.24", offline) == "" and updates.newer("0.13.24", lambda: "") == ""
    assert Settings().check_updates is True


def test_the_window_shows_the_findings_and_the_failed_list(tmp_path):
    from PySide6.QtWidgets import QApplication

    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    QApplication.instance() or QApplication([])
    db = Database(tmp_path / "lib" / "fundus.db")
    s = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False,
                 watch_folders=[WatchFolder(path=str(tmp_path / "NAS_꺼짐"))])
    w = MainWindow(s, db)
    try:
        w.run_check(wait=True)
        assert not w.btn_check.isHidden() and "감시 폴더" in w.btn_check.text()
        bad = tmp_path / "bad.jpg"
        bad.write_bytes(b"not a photo")
        db.mark_seen(str(bad), 11, bad.stat().st_mtime, "error", None, "영상을 읽을 수 없음")
        w.run_check(wait=True)
        assert w.btn_check.text() == "⚠ 점검 2건" and {f.key for f in w.check_findings} == {"folder", "failed"}
        dlg = w.open_failed(run=False)
        assert dlg.table.rowCount() == 1 and dlg.table.item(0, 1).text() == "bad.jpg" and "읽을 수 없음" in dlg.table.item(0, 2).text()
        tried = []
        dlg.retry = lambda paths: tried.extend(paths) or len(paths)
        dlg.retry_picked()                                       # nothing picked: all of them
        assert tried == [str(bad)]
        dlg.table.selectRow(0)
        dlg.drop_picked()
        assert db.failed_files() == [] and dlg.table.rowCount() == 0
        s.watch_folders = []
        w.run_check(wait=True)
        assert w.btn_check.isHidden()                            # nothing wrong: nothing shown
        w._on_newer("9.9.9")
        assert not w.btn_update.isHidden() and "9.9.9" in w.btn_update.text()
    finally:
        w.close()
        w.deleteLater()
        db.close()
