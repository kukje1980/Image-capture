"""0.13.38: 환자 → 환자 입력 (Ctrl+N · the first button of the command toolbar · [환자 입력] of the patient
list): a patient typed in by hand (edits.new_patient · ui/dialogs.PatientInputDialog)."""
import pytest

from fundusview import edits
from fundusview.db import Database


def test_new_patient_registers_and_never_overwrites_a_registered_one(tmp_path):
    db = Database(tmp_path / "fundus.db")
    ref, created = edits.new_patient(db, patient_id=" 1001 ", name="홍길동", birth_date="19800102", sex="M")
    p = db.get_patient(ref)
    assert created and (p["patient_id"], p["name"], p["birth_date"], p["sex"]) == ("1001", "홍길동", "1980-01-02", "M")
    # the same ID again: that patient — the empty fields are filled, the others stay
    again, created = edits.new_patient(db, patient_id="1001", name="다른이름", birth_date="1990-01-01", note="메모")
    p = db.get_patient(again)
    assert again == ref and not created
    assert (p["name"], p["birth_date"], p["note"]) == ("홍길동", "1980-01-02", "메모")
    assert len(db.list_patients()) == 1
    with pytest.raises(edits.EditError):
        edits.new_patient(db, patient_id="  ")
    with pytest.raises(edits.EditError):
        edits.new_patient(db, patient_id="1002", birth_date="어제")
    assert db.find_patient("1002") is None


def test_input_patient_from_the_toolbar_menu_and_patient_list(tmp_path, demo_dir, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.ui import dialogs
    from fundusview.ui.main_window import MainWindow
    from fundusview.ui.toolbars import CMDBAR

    app = QApplication.instance() or QApplication([])
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(Settings(library_dir=str(tmp_path / "lib"), watch_folders=[], watch_on_startup=False,
                            auto_detect=False), db)
    try:
        w.show()
        # start-up (200 ms, then the folder search in a thread) adds the Inbox even with no folder found and
        # writes "자동으로 감시 폴더 추가" into the status line when it is through: on a slow runner (Windows CI)
        # that came after the patient was put in and replaced the text looked at below — wait for it first
        import time
        end = time.time() + 20
        while not w.started and time.time() < end:
            app.processEvents()
            time.sleep(0.01)
        assert w.started
        app.processEvents()
        # the icon (the first of the command toolbar), the menu line and the key are one action
        a = w.acts["input"]
        assert CMDBAR[0] == "input" and not w.tb_cmd.widgetForAction(a).icon().isNull()
        menu = next(m for m in w.menuBar().actions() if m.text().startswith("환자("))
        assert menu.menu().actions()[0] is a and a.shortcut().toString() == "Ctrl+N"

        typed = {}

        def fake_exec(dlg):                    # what the user does in the window
            dlg.pid.setText(typed["id"])
            if dlg.name.isEnabled():
                dlg.name.setText(typed.get("name", ""))
                dlg.birth.setText(typed.get("birth", ""))
            typed["ok"], typed["editable"] = dlg.btn_ok.text(), dlg.name.isEnabled()
            typed["shown"] = dlg.name.text()
            dlg._accept()
            return dlg.result()

        monkeypatch.setattr(dialogs.PatientInputDialog, "exec", fake_exec)
        typed.update(id="7001", name="김영희", birth="1975.3.5")
        a.trigger()
        app.processEvents()
        p = db.find_patient("7001")
        assert p is not None and (p["name"], p["birth_date"]) == ("김영희", "1975-03-05")
        assert typed["ok"] == "등록" and w._patient_ref == p["id"]
        assert "김영희" in w.banner.text() and "7001" in w.lbl_status.text()

        # a registered ID: that patient is shown (not editable here) and opened — nothing is written over
        w._set_patient(None)
        typed.update(id="7001", name="엉뚱한이름")
        w.patient_list.btn_input.click()
        app.processEvents()
        assert typed["ok"] == "환자 열기" and not typed["editable"] and typed["shown"] == "김영희"
        assert db.find_patient("7001")["name"] == "김영희" and w._patient_ref == p["id"]
        assert len(db.list_patients()) == 1
    finally:
        w.close()
        app.processEvents()
