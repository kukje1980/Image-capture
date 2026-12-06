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
    # 0.13.39: the download is one installer with its version in its name
    assert updates.download_url("0.13.39").endswith("/fundus-viewer-latest/FundusViewer-0.13.39-Setup.exe")
    assert updates.download_url("") == updates.PAGE and updates.download_url("최신") == updates.PAGE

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


def test_choseong_search():
    from fundusview import hangul
    assert hangul.initials("홍길동") == "ㅎㄱㄷ"
    assert hangul.matches("홍길동", "ㅎㄱㄷ") and hangul.matches("홍길동", "길ㄷ") and hangul.matches("홍 길동", "ㄱㄷ")
    assert hangul.matches("홍길동", "홍길동") and hangul.matches("John Smith", "smith")
    assert not hangul.matches("홍길동", "ㄱㅎ") and not hangul.matches("한기동", "ㅎㄱㄷㅇ")
    assert hangul.matches("한기동", "ㅎㄱㄷ") and hangul.matches("아무나", "")


def test_patient_list_finds_by_initials_and_keeps_recent_patients(tmp_path):
    from PySide6.QtWidgets import QApplication

    from fundusview.db import Database
    from fundusview.models import ExtractedMeta
    from fundusview.ui.main_window import MainWindow

    QApplication.instance() or QApplication([])
    db = Database(tmp_path / "lib" / "fundus.db")
    refs = {}
    for pid, name, birth in (("P1", "홍길동", "1957-03-02"), ("P2", "한기동", "1971-11-20"), ("P3", "김민수", "1960-01-05")):
        refs[pid] = db.upsert_patient(ExtractedMeta(patient_id=pid, name=name, birth_date=birth))
    s = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False)
    w = MainWindow(s, db)
    try:
        pl = w.patient_list
        pl.f_name.setText("ㅎㄱㄷ")
        pl.refresh()
        names = {pl.table.item(i, 1).text() for i in range(pl.table.rowCount())}
        assert names == {"홍길동", "한기동"}
        pl.f_name.setText("")
        pl.f_birth.setText("0302")
        pl.refresh()
        assert [pl.table.item(i, 1).text() for i in range(pl.table.rowCount())] == ["홍길동"]
        pl.f_birth.setText("")
        assert pl.recent_row.isHidden()
        for pid in ("P3", "P2", "P1"):
            w._select_patient_ref(refs[pid])
        assert s.recent_patients == ["P1", "P2", "P3"]
        assert [b.text() for b in pl.recent_buttons] == ["한기동", "김민수"]      # (not the one open now)
        pl.recent_buttons[1].click()
        QApplication.processEvents()
        assert w._patient_ref == refs["P3"] and s.recent_patients[0] == "P3"
        from fundusview import diagnose
        assert "recent_patients" not in diagnose.settings_text(s)
    finally:
        w.close()
        w.deleteLater()
        db.close()
