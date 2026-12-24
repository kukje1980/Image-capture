"""0.13.24: 진료실 설명 모드 and the 환자 모니터 (ui/explain_mode.py)."""
import numpy as np
from conftest import _import_and_wait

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
    # every file, not the first patient only: on a slow runner a photo that came in later was followed
    # (새 영상 자동 표시) in the middle of a test — the other eye, with no earlier photo to compare
    _import_and_wait(app, w, [demo / "RetiCam"])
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
        # no [설명] button on the command toolbar: the 환자 설명 menu and F5 open it
        assert "explain" not in w.acts and w.act_explain_mode.shortcut().toString() == "F5"
        assert w.act_explain_mode in w.menu_explain.actions()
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
        assert "3d" not in keys                                  # (0.13.42: no 3D 안구 scene)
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


def test_the_patient_monitor_is_gone(tmp_path):
    """0.13.35: 보기 → 환자 모니터 (a second monitor showing only the photo) went, with its 설정 option; a settings
    file that still has it opens as before."""
    import json

    from fundusview.config import Settings
    from fundusview.ui import explain_mode

    assert not hasattr(Settings(), "patient_monitor") and not hasattr(explain_mode, "PatientScreen")
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"patient_monitor": True, "clinic_name": "국제안과"}), encoding="utf-8")
    assert Settings.load(f).clinic_name == "국제안과"
    app, w, db, row, patient = _window_with_a_photo(tmp_path)
    try:
        texts = [a.text() for m in w.menuBar().actions() if m.menu() for a in m.menu().actions()]
        assert not any("환자 모니터" in t for t in texts) and any(t.startswith("대기실 화면") for t in texts)
        assert not hasattr(w, "act_patient_screen")
    finally:
        w.close()
        w.deleteLater()
        db.close()


def test_an_ordinary_cameras_field_on_a_wide_field_photo():
    """초광각 vs 일반 (fieldcompare.py): 45° at the pupil is ~67° at the eye's centre — on a 176° photo a small
    part round the posterior pole; a 45° photo is not compared with itself."""
    from fundusview import fieldcompare as FC
    from fundusview import placement, profiles

    rc = profiles.get_profile("reticam")
    cam = placement.Camera(1000.0, 1000.0, 900.0, rc.fov_deg, rc.fov_type, rc.projection, rc.viewpoint, rc.radial_c)
    assert FC.worth_showing(cam) and 60 < FC.normal_internal(cam) < 75 and FC.internal_fov(cam) == 176
    pts = FC.outline(cam, FC.aim(cam))
    assert pts is not None and len(pts) == 180
    r = np.hypot(pts[:, 0] - 1000, pts[:, 1] - 1000)
    assert r.max() < 900 and r.std() < 0.05 * r.mean()                   # a ring round the middle, inside the photo
    assert 0.05 < FC.share(pts, (1000, 1000, 900)) < 0.35
    # aimed between the fovea and the disc: the ring's middle lies between them
    pts2 = FC.outline(cam, FC.aim(cam, disc=(1300.0, 1000.0), fovea=(1000.0, 1000.0)))
    assert 1050 < pts2[:, 0].mean() < 1250
    rgb = np.full((2000, 2000, 3), 200, np.uint8)
    out = FC.picture(rgb, pts)
    assert out[1000, 1000].tolist() == [200, 200, 200] and out[100, 1000].max() < 70     # lit inside, dark outside
    assert "45°" in FC.sentence(cam) and "176°" in FC.sentence(cam)
    narrow = placement.Camera(500.0, 500.0, 480.0, 45.0, "external", "perspective")
    assert not FC.worth_showing(narrow) and not FC.worth_showing(None)


def test_explain_mode_shows_the_wide_field_scene_for_a_wide_photo(tmp_path):
    from fundusview.ui.explain_mode import WideScene

    app, w, db, row, patient = _window_with_a_photo(tmp_path)
    try:
        win = w.open_explain_mode()
        app.processEvents()
        assert win.keys()[:2] == ["photo", "wide"]                  # (the demo photos are RetiCam: 176°)
        win.go(1)
        scene = win.scene.widget
        assert isinstance(scene, WideScene) and scene.b_wide.isChecked() and "176°" in scene.lbl.text()
        scene.b_narrow.click()
        assert scene.narrow_on and scene.b_narrow.isChecked()
        assert (scene.narrow != scene.rgb).any()
        scene.b_wide.click()
        assert not scene.narrow_on
        # 0.13.42: drawn, not swapped — a shade with a hole that opens from the 45° field to the whole photo
        assert scene.animated and scene.open == 1.0 and not scene.fx.shade.isVisible() and scene.fx.ring.isVisible()
        scene.show_narrow(True)
        assert scene.open == 0.0 and scene.fx.shade.isVisible()
        at = scene.fx._centre
        from PySide6.QtCore import QPointF
        assert not scene.fx.shade.path().contains(QPointF(float(at[0]), float(at[1])))     # (the 45° field is lit)
        assert scene.fx.shade.path().contains(QPointF(2.0, 2.0))                           # (… a corner is not)
        scene.fx.draw(0.5)
        half = scene.fx.shade.path()
        edge = scene.fx._pts[0] + (scene.fx._pts[0] - at) * 0.2                # just outside the 45° line
        assert not half.contains(QPointF(float(edge[0]), float(edge[1])))   # (half open: lit by now)
        scene.play()                                                     # (no motion in the tests: at its end)
        assert scene.open == 1.0 and not scene.narrow_on and scene.b_wide.isChecked()
        win.close()
        app.processEvents()
    finally:
        w.close()
        w.deleteLater()
        db.close()


def test_wide_compare_on_the_photo_and_the_samples_button(tmp_path):
    """영상 처리 툴바 (0.13.43): 광각 비교 plays on the photo being looked at — no other window; 샘플 opens
    질환 샘플과 비교. (설명 모드 still opens at a scene asked for.)"""
    from fundusview.ui.toolbars import PROCBAR

    app, w, db, row, patient = _window_with_a_photo(tmp_path)
    try:
        keys = [spec[0] for spec in PROCBAR if spec]
        assert keys[keys.index("tool:pin") + 1:][:2] == ["samples", "wide_compare"]
        act = w.acts["wide_compare"]
        assert act.isCheckable() and not act.icon().isNull() and not w.acts["samples"].icon().isNull()
        assert act in w.menu_explain.actions()
        # Simple: on the selected photo's cell, in the cell's (smaller) pixels
        w.show_simple()
        app.processEvents()
        act.trigger()
        app.processEvents()
        assert w._explain is None and w._field_fx is not None and act.isChecked() and w._tab() == "multi"
        fx = w._field_fx[0]
        cell = next(c for c in w.multi.cells if c.image_id == w.current["id"])
        assert fx.view is cell.view and fx.ring.scene() is cell.view.scene()
        assert fx.open == 1.0 and not fx.shade.isVisible() and fx.ring.isVisible()      # (no motion: at its end)
        assert cell.view._pix.pixmap().rect().contains(fx.ring.path().boundingRect().toRect())
        assert "광각 비교" in w.lbl_status.text()
        act.trigger()                                            # again: off the photo
        assert w._field_fx is None and not act.isChecked() and fx.ring.scene() is None
        # Detail: on the big photo; another page takes it off
        w.open_large(w.current["id"])
        app.processEvents()
        assert w.toggle_wide_compare() and w._field_fx[0].view is w.view2d and act.isChecked()
        w.show_simple()
        app.processEvents()
        assert w._field_fx is None and not act.isChecked()
        # a photo of an ordinary camera: nothing, and the status line says why
        w._wide_field = lambda row: None
        act.trigger()
        assert w._field_fx is None and not act.isChecked() and "초광각" in w.lbl_status.text()
        del w._wide_field

        w.acts["samples"].trigger()
        app.processEvents()
        assert w._sample_dlg is not None and w._sample_dlg.isVisible() and w._sample_dlg.mode_key() == "compare"
        w._sample_dlg.close()

        win = w.open_explain_mode("wide")
        app.processEvents()
        assert win is not None and win.scene.key == "wide"
        assert w.open_explain_mode("photo") is win and win.scene.key == "photo"
        win.close()
        app.processEvents()
    finally:
        w.close()
        w.deleteLater()
        db.close()


def test_the_clinic_is_on_the_handout(tmp_path):
    """병원 이름 · 전화 · 로고 (설정 → 일반): at the top of the 환자용 한 장 요약; nothing when not set."""
    import cv2
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtCore import QRectF

    from fundusview import handout as Hd
    from fundusview.ui.patient_views import PAGE_H, PAGE_W, paint_handout

    app, w, db, row, patient = _window_with_a_photo(tmp_path)
    try:
        assert w.clinic() == ("", "", None)
        logo = tmp_path / "logo.png"
        cv2.imwrite(str(logo), np.full((80, 200, 3), (90, 117, 23), np.uint8))
        w.settings.clinic_name, w.settings.clinic_info, w.settings.clinic_logo = "○○안과의원", "02-000-0000", str(logo)
        name, info, rgb = w.clinic()
        assert name == "○○안과의원" and info == "02-000-0000" and rgb.shape[:2] == (80, 200)
        dlg, why = w._build_handout()
        h = dlg.handout()
        assert h.clinic == "○○안과의원" and h.logo is not None

        def page(hh):
            img = QImage(int(PAGE_W), int(PAGE_H), QImage.Format.Format_RGB888)
            img.fill(0xFFFFFF)
            p = QPainter(img)
            paint_handout(p, QRectF(0, 0, PAGE_W, PAGE_H), hh)
            p.end()
            return img
        with_clinic, without = page(h), page(Hd.Handout(**{**h.__dict__, "clinic": "", "logo": None, "clinic_info": ""}))
        c = with_clinic.pixelColor(80, 80)                    # the logo's green at the top left
        d = without.pixelColor(80, 80)
        assert c.green() - c.red() > 60 and d.green() - d.red() < 20       # (without: the title's grey or white)
        dlg.deleteLater()
    finally:
        w.close()
        w.deleteLater()
        db.close()


def test_explain_mode_compares_with_the_eyes_earlier_photo(tmp_path):
    """예전 사진과 비교: with a photo of the same eye from an earlier day — matched when the scene is first shown,
    the slider moves the line, 달라진 곳 colours the change; no earlier photo: no scene."""
    import cv2

    from fundusview.ui.explain_mode import CompareScene

    app, w, db, row, patient = _window_with_a_photo(tmp_path)
    try:
        win = w.open_explain_mode()
        assert "compare" not in win.keys()                       # (the demo eye has one day only)
        win.close()
        app.processEvents()
        # an earlier photo of the same eye: today's with a pale spot that is gone today (today: darker there)
        old_path = tmp_path / "earlier.png"
        old = w._read_photo(row).copy()
        cx, cy, r = int(row["circle_cx"]), int(row["circle_cy"]), int(row["circle_r"])
        cv2.circle(old, (cx + r // 3, cy - r // 4), max(10, r // 20), (250, 225, 170), -1)
        cv2.imwrite(str(old_path), cv2.cvtColor(old, cv2.COLOR_RGB2BGR))
        keep = {k: row[k] for k in row.keys()
                if k not in ("id", "imported_at", "file_path", "sha256", "exam_date", "display_path", "original_path")}
        db.insert_image(**keep, file_path=str(old_path), sha256="earlier", exam_date="2025-09-08")
        win = w.open_explain_mode()
        assert "compare" in win.keys()
        scene = win.scenes[win.keys().index("compare")].widget
        assert isinstance(scene, CompareScene) and scene.data is None    # (not matched before it is shown)
        win.go(win.keys().index("compare"))
        assert scene.data is not None and "2025-09-08" in scene.lbl_old.text()
        _old, _new, darker, brighter, how = scene.data
        assert how in ("vessels", "landmarks") and darker.max() > 0.3                # the new dark spot
        scene.slider.setValue(1000)                                                 # all 예전
        scene.c_marks.setChecked(True)
        assert scene.view.has_image()
        win.close()
        app.processEvents()
    finally:
        w.close()
        w.deleteLater()
        db.close()


def test_the_waiting_room_shows_made_up_pictures_only(tmp_path):
    """대기실 화면: the camera, the comparison, diseases, the advice — pictures the program draws, never the
    library's photos; the clinic's name at the bottom; the slides go on and wrap round."""
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui import waiting_room as WR
    from fundusview.ui.main_window import MainWindow

    QApplication.instance() or QApplication([])
    ss = WR.slides()
    assert ss[0].title.startswith("한 번에 망막의 약 176") and ss[1].title == "일반 안저사진과 비교"
    assert any(x.title == "당뇨망막병증" for x in ss) and ss[-1].title == "안저 검사, 언제 받나요?"
    assert all(x.picture.ndim == 3 and x.note for x in ss)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False,
                            clinic_name="○○안과의원"), db)
    try:
        win = w.open_waiting_room(show=False)
        assert win.clinic == "○○안과의원" and w.open_waiting_room(show=False) is win
        win.resize(1600, 900)
        win.show()
        n = len(win.slides)
        for _ in range(n):
            win.step(1)
            win.grab()                                   # (each slide draws)
        assert win.index == 0
        win.step(-1)
        assert win.index == n - 1
        win.close()
        assert w._waiting is None
    finally:
        w.close()
        w.deleteLater()
        db.close()
