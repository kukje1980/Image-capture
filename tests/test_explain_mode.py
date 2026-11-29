"""0.13.24: 진료실 설명 모드 and the 환자 모니터 (ui/explain_mode.py)."""
import time

import numpy as np

from fundusview import pins


def _window_with_a_photo(tmp_path, **kw):
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.demo import write_demo_folder
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False, **kw)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    w.resize(1400, 900)
    w.show()
    demo = tmp_path / "demo"
    write_demo_folder(demo)
    w.service.import_paths([str(demo / "RetiCam")])
    t = time.time()
    while time.time() - t < 30 and not db.list_patients():
        app.processEvents()
        time.sleep(0.02)
    for _ in range(80):
        app.processEvents()
        time.sleep(0.01)
    patient = db.list_patients()[0]
    w._select_patient_ref(patient["id"])
    w.patient_list.hide()
    row = next(r for r in db.images_for_patient(patient["id"]) if r["circle_r"] and r["disc_x"] is not None)
    w.open_large(row["id"])
    app.processEvents()
    return app, w, db, row, patient


def test_explain_mode_goes_through_the_scenes_and_shows_no_name(tmp_path):
    from fundusview.ui.explain_mode import ExplainWindow, PhotoScene

    app, w, db, row, patient = _window_with_a_photo(tmp_path)
    try:
        assert w.acts["explain"] is not None and w.act_explain_mode.shortcut().toString() == "F5"
        cx, cy, r = row["circle_cx"], row["circle_cy"], row["circle_r"]
        w._store_pins(w.current, [pins.Pin(cx + 0.2 * r, cy - 0.3 * r, "출혈")])
        before = w._tab()
        win = w.open_explain_mode()
        app.processEvents()
        assert isinstance(win, ExplainWindow) and win.isVisible()
        keys = win.keys()
        assert keys[0] == "photo" and "disease" in keys and "sight" in keys    # (a pin: 환자가 보는 모습 too)
        photo = win.scenes[0].widget
        assert isinstance(photo, PhotoScene) and len(photo.lines) == 1 and "출혈" in photo.lines[0].text()
        texts = " ".join(lb.text() for lb in win.findChildren(type(photo.lbl_caption)))
        assert patient["name"] not in texts and (patient["patient_id"] or "§") not in texts
        assert ("오른쪽 눈" in photo.lbl_caption.text()) or ("왼쪽 눈" in photo.lbl_caption.text())
        assert w.open_explain_mode() is win                      # (asked again: the same one)
        for _ in keys[1:]:
            win.step(1)
            app.processEvents()
        assert win.scene.key == keys[-1]
        win.step(1)
        assert win.scene.key == keys[-1]                         # (the last stays the last)
        if "3d" in keys:                                         # the 3D eye is borrowed and given back
            win.go(keys.index("3d"))
            assert w.split3d.window() is win
            win.go(0)
            assert w.split3d.window() is w
        win.go(keys.index("disease"))
        scene = win.scene.widget
        name = scene.names[-1]
        scene.set_disease(name)
        assert scene.panel.disease.name == name and scene.list.currentRow() == len(scene.names) - 1 and scene.panel.b_save.isHidden()
        win.close()
        app.processEvents()
        assert w._explain is None and w._tab() == before and w.split3d.window() is w
    finally:
        w.close()
        w.deleteLater()
        db.close()


def test_explain_mode_needs_a_photo(tmp_path):
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    QApplication.instance() or QApplication([])
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False), db)
    try:
        assert w.open_explain_mode() is None and "사진을 먼저 고르세요" in w.lbl_status.text()
    finally:
        w.close()
        w.deleteLater()
        db.close()


def test_patient_monitor_is_an_option_off_at_first(tmp_path, monkeypatch):
    from fundusview.config import Settings
    from fundusview.ui import explain_mode

    assert Settings().patient_monitor is False
    app, w, db, row, patient = _window_with_a_photo(tmp_path)
    try:
        assert not w.act_patient_screen.isChecked() and w._patient_screen is None
        # one monitor: the option on does nothing but say so
        monkeypatch.setattr(explain_mode, "other_screen", lambda _w: None)
        w.set_patient_monitor(True)
        assert w.settings.patient_monitor and w.act_patient_screen.isChecked()
        assert w._patient_screen is None and "두 번째 모니터가 연결되어 있지 않습니다" in w.lbl_status.text()
        # a second monitor: the photo on it, pins by number, no names
        monkeypatch.setattr(explain_mode, "other_screen", lambda _w: app.primaryScreen())
        w._sync_patient_screen()
        ps = w._patient_screen
        assert ps is not None and ps.isVisible() and ps.timer.isActive()
        ps.tick()
        assert ps.mode == "photo" and ps.view.has_image() and ps.stack.currentWidget() is ps.view
        cx, cy, r = row["circle_cx"], row["circle_cy"], row["circle_r"]
        w._store_pins(w.current, [pins.Pin(cx, cy - 0.3 * r, "출혈")])
        ps.tick()
        assert len(ps.view._pins) == 1 and ps.view._pins[0][2] == ""       # (the number only)
        # 설명 모드: what is shown is mirrored
        win = w.open_explain_mode()
        app.processEvents()
        ps.tick()
        assert ps.mode == "mirror"
        win.close()
        app.processEvents()
        ps.tick()
        assert ps.mode == "photo"
        # off again: gone, and remembered
        w.set_patient_monitor(False)
        assert not ps.isVisible() and not ps.timer.isActive() and w.settings.patient_monitor is False
    finally:
        w.close()
        w.deleteLater()
        db.close()


def test_patient_screen_is_black_with_nothing_to_show():
    from PySide6.QtWidgets import QApplication

    from fundusview.ui.explain_mode import PatientScreen

    QApplication.instance() or QApplication([])
    shown = [("none",)]
    ps = PatientScreen(lambda: shown[0])
    try:
        ps.tick()
        assert ps.stack.currentWidget() is ps.blank
        rgb = np.zeros((200, 300, 3), np.uint8)
        shown[0] = ("photo", 1, lambda: rgb, (), None)
        ps.tick()
        assert ps.stack.currentWidget() is ps.view
        shown[0] = ("broken",)
        ps.follow = lambda: 1 / 0                                 # (an error: black, not a crash)
        ps.tick()
        assert ps.stack.currentWidget() is ps.blank
    finally:
        ps.deleteLater()
