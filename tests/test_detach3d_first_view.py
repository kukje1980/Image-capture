"""0.13.88 — Detach 3D starts on its first screen every time: the eye from the front, outside, closed; nothing of the
screen it was left on (turned, zoomed into, entered, a tool under the mouse, the card open) comes back — and [3D]
again (Detach 3D off) puts the plain eye on its first screen too."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture()
def window(tmp_path, demo_dir, import_and_wait):
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    w.show()
    import_and_wait(app, w, [demo_dir])
    try:
        yield app, w, db
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()


def _home(eye) -> bool:
    return (eye.mode == "outside" and not eye.journey_on() and abs(eye.yaw) < 1e-6 and abs(eye.pitch) < 1e-6
            and abs(eye.dist - eye.DIST0) < 1e-6 and abs(eye.cut - 0.25) < 1e-6)


def _mess_up(w) -> None:
    """The screen as a user leaves it: turned, zoomed, inside the eye, a range tool, the card open."""
    eye = w.eye3d
    eye.yaw, eye.pitch, eye.dist = 40.0, -15.0, 1.7
    eye.set_mode("inside")
    w._set_rd_tool("paint")
    w.pop_rd3d.show()


def test_detach_3d_begins_on_the_first_screen_and_leaves_nothing_behind(window):
    app, w, db = window
    w._select_patient_ref(db.find_patient("20260115001")["id"])
    w.show_simple()
    app.processEvents()
    w._go_3d()
    app.processEvents()
    eye = w.eye3d
    assert not w.c_rd3d.isChecked()
    # the plain eye turned and entered, then Detach 3D: its first screen
    eye.yaw, eye.pitch, eye.dist = 40.0, -15.0, 1.7
    eye.set_mode("inside")
    w.set_detach3d(True)
    app.processEvents()
    assert w.c_rd3d.isChecked() and _home(eye) and w.r_out.isChecked() and eye.rd_tool is None
    assert w._cut_values["front"] == 25 and w.c_view3d.currentData() == "front"
    # left turned, zoomed, inside, with the range tool and the card: [3D] puts it all away — the plain eye from the front
    _mess_up(w)
    assert eye.mode == "inside" and eye.rd_tool == "paint" and w.pop_rd3d.isVisible()
    w.set_detach3d(False)
    app.processEvents()
    assert not w.c_rd3d.isChecked() and _home(eye) and eye.rd_tool is None and not w.pop_rd3d.isVisible()
    # … and Detach 3D again, from a plain eye left askew: the first screen again, not the one it was left on
    eye.yaw, eye.dist = -70.0, 6.0
    w.set_detach3d(True)
    app.processEvents()
    assert _home(eye) and w.c_rd3d.isChecked()
    # the same mode asked for again (the toolbar's Detach 3D ▾ 안구 모양 while it is on): the screen is not reset
    eye.yaw = 25.0
    w.set_detach3d(True)
    assert abs(eye.yaw - 25.0) < 1e-6 and w.c_rd3d.isChecked()
    # the toolbar's 박리 3D → 안구 모양 opens the 3D page in Detach 3D on its first screen
    w.show_simple()
    app.processEvents()
    eye.yaw = 33.0
    w.open_rd3d("eye")
    app.processEvents()
    assert w._tab() == "3d" and w.c_rd3d.isChecked() and _home(eye)
