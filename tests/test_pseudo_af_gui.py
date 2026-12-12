"""설정 → 화면 · 툴바 → 모의 자가형광(AF) 단추 (0.13.57, a trial): off at first — no button; on — [모의 AF] on the
영상 처리 toolbar beside Red-free, a grey 모의 AF of a colour photo with what it is written on it."""
import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_the_option_brings_the_button_and_the_button_a_labelled_pseudo_af(tmp_path, demo_dir, import_and_wait):
    from PySide6.QtWidgets import QApplication

    from fundusview import pseudo_af
    from fundusview.config import Settings, WatchFolder
    from fundusview.db import Database
    from fundusview.ui.dialogs import SettingsDialog
    from fundusview.ui.main_window import MainWindow, af_labelled
    from fundusview.ui.toolbars import OPTIONAL

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(demo_dir))], watch_on_startup=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        app.processEvents()
        assert w.current["modality"] in pseudo_af.KINDS and w.view2d.has_image()
        # -- off at first: no button (toolbar, menu), and 설정 shows the option, not a toolbar check of its own
        assert s.pseudo_af is False and OPTIONAL == {"chan:af": "pseudo_af"}
        assert not w.acts["chan:af"].isVisible() and w.acts["chan:redfree"].isVisible()
        procs = w.tb_proc.actions()
        assert procs.index(w.acts["chan:af"]) == procs.index(w.acts["chan:redfree"]) + 1     # beside Red-free
        dlg = SettingsDialog(s, w)
        assert not dlg.pseudo_af.isChecked() and "chan:af" not in dlg.tool_checks
        dlg.pseudo_af.setChecked(True)
        dlg.apply()
        dlg.deleteLater()
        assert s.pseudo_af is True
        w._apply_buttons()
        assert w.acts["chan:af"].isVisible()
        # -- pressed: a grey 모의 AF of the colour photo, 「모의 AF」 written on it; again: colour
        orig = w.view2d._rgb.copy()
        w._on_action("chan:af", True)
        assert w._channel == "af" and w.acts["chan:af"].isChecked() and not w.acts["chan:redfree"].isChecked()
        assert "실제 자가형광 사진이 아님" in w.lbl_status.text()
        assert w._processing_steps(short=True) == ["모의 AF"]
        shown = w.view2d._rgb
        h, wd = shown.shape[:2]
        mid = shown[h // 3:2 * h // 3, wd // 3:2 * wd // 3].astype(int)
        assert (mid[..., 0] == mid[..., 1]).all() and (mid[..., 1] == mid[..., 2]).all()     # grey
        corner = shown[:h // 12, :wd // 2].astype(int)
        assert (np.abs(corner[..., 0] - corner[..., 2]) > 100).any()                  # the amber label
        plain = pseudo_af.for_photo(orig, w._photo_camera(w.current), *w._marks_of(w.current)[1:],
                                    (w.current["width"], w.current["height"]), laterality=w.current["laterality"],
                                    sure=w._by_hand(w.current, "disc"))
        assert (shown == af_labelled(plain)).all()
        # 감마 · 밝기 over it: the 모의 AF is not worked out again (kept)
        n = len(w._prepared_cache)
        w._apply_adjust()
        assert len(w._prepared_cache) == n
        # not into the patient's record as a photo
        before = len(db.images_for_patient(w.current["patient_ref"]))
        w._save_view_record()
        assert "환자 기록에 사진으로 저장하지 않습니다" in w.lbl_status.text()
        assert len(db.images_for_patient(w.current["patient_ref"])) == before
        # Ctrl+Z: back to colour; the button again: 모의 AF; it once more: colour
        w._on_action("undo", True)
        assert w._channel == "rgb" and (w.view2d._rgb == orig).all()
        w._on_action("chan:af", True)
        w._on_action("chan:af", False)
        assert w._channel == "rgb" and not w.acts["chan:af"].isChecked()
        # -- a photo that is not a colour photo: nothing made, the status line says why
        db.update_image(w.current["id"], modality="redfree")
        w.current = db.get_image(w.current["id"])
        w._on_action("chan:af", True)
        assert w._channel == "rgb" and not w.acts["chan:af"].isChecked()
        assert "컬러 안저 사진에서만" in w.lbl_status.text()
        db.update_image(w.current["id"], modality="color")
        w.current = db.get_image(w.current["id"])
        # -- the option turned off with a 모의 AF on screen: back to colour, the button gone
        w._on_action("chan:af", True)
        assert w._channel == "af"
        s.pseudo_af = False
        w._apply_buttons()
        assert w._channel == "rgb" and not w.acts["chan:af"].isVisible() and (w.view2d._rgb == orig).all()
        assert all(st.get("channel") != "af" for st in w._history)
    finally:
        w.close()
        db.close()


def test_the_label_fits_a_small_and_a_narrow_picture():
    from PySide6.QtWidgets import QApplication

    from fundusview.ui.main_window import af_labelled

    QApplication.instance() or QApplication([])
    for shape in ((600, 600, 3), (900, 160, 3), (40, 40, 3)):
        grey = np.full(shape, 90, np.uint8)
        out = af_labelled(grey)
        assert out.shape == grey.shape and (out != grey).any()
        assert (out[-2:] == grey[-2:]).all()                       # the bottom: the picture as it was
