"""Right click on a photo → 시신경유두 · 황반: the place clicked is stored as that photo's disc / macula —
on Simple's large photos too (their lines were not connected: nothing was stored), on Detail's big photo
(Detail's two enlarged panes now follow the new places) and on those two panes themselves."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _right_click(app, view, vpos, line, monkeypatch):
    """A real right press and release on ``view`` at ``vpos`` (viewport); in the menu that opens, ``line``.
    Returns the menu's lines and the place clicked on the photo (in the pixels of the picture the view
    shows, as the view itself took it when the button was let go)."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    from fundusview.ui.image_view import ImageView

    seen, at = [], []
    opened = ImageView._context_menu

    def context_menu(self, gpos, sp):
        at.append((sp.x(), sp.y()))
        return opened(self, gpos, sp)

    def popup(self, menu, gpos):
        seen.append(([a.text() for a in menu.actions() if a.text()], at[-1]))
        next(a for a in menu.actions() if a.text() == line).trigger()

    monkeypatch.setattr(ImageView, "_context_menu", context_menu)
    monkeypatch.setattr(ImageView, "_popup", popup)
    vp = view.viewport()
    for kind, held in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.RightButton),
                       (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(vp, QMouseEvent(kind, QPointF(vpos), QPointF(vp.mapToGlobal(vpos)),
                                               Qt.MouseButton.RightButton, held, Qt.KeyboardModifier.NoModifier))
        app.processEvents()
    assert seen, "no menu opened"
    return seen[-1]


@pytest.fixture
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
    w.resize(1500, 950)
    w.show()
    import_and_wait(app, w, [demo_dir])
    w._select_patient_ref(db.find_patient("20260115001")["id"])          # one OD and one OS photo
    app.processEvents()
    try:
        yield app, w, db
    finally:
        w.close()


def test_simple_large_photo_marks_disc_and_macula(window, monkeypatch):
    from fundusview import imaging

    app, w, db = window
    # a cell shows the photo reduced (1400 / 900 px across): here to half, so its place has to be
    # turned back into the photo's own pixels
    monkeypatch.setattr(w, "_multi_small", lambda row, st, n=None: imaging.downscale(w._load(row), max(
        w._load(row).shape[:2]) // 2))
    w.show_simple()
    app.processEvents()
    assert w._tab() == "multi" and len(w._picks) == 2
    for cell in [c for c in w.multi.cells if c.image_id is not None]:
        iid = cell.image_id
        full_h, full_w = w._load(db.get_image(iid)).shape[:2]
        shown_h, shown_w = cell.view._rgb.shape[:2]
        assert shown_w < full_w                                           # (reduced, as in real use)
        for what, line in (("disc", "Optic Disc"), ("fovea", "Macula")):
            vp = cell.view.viewport().rect().center()
            vp.setX(vp.x() - 20 if what == "disc" else vp.x() + 15)
            lines, (sx, sy) = _right_click(app, cell.view, vp, line, monkeypatch)
            assert lines[-3:] == ["Optic Disc", "Macula", "돋보기"]
            assert 0 < sx < shown_w and 0 < sy < shown_h
            row = db.get_image(iid)
            assert w.current["id"] == iid and cell.selected                # (the right click selected it)
            assert row[f"{what}_x"] == pytest.approx(sx * full_w / shown_w, abs=1e-6)   # (the photo's own
            assert row[f"{what}_y"] == pytest.approx(sy * full_h / shown_h, abs=1e-6)   #  pixels, not the cell's)
            assert w._by_hand(row, what)
            assert "저장했습니다" in w.lbl_status.text()
        # the 3D eye and the big photo take the marks of the photo selected
        assert w.view2d._disc_px[:2] == pytest.approx((row["disc_x"], row["disc_y"]))
        assert w.view2d._fovea_px[:2] == pytest.approx((row["fovea_x"], row["fovea_y"]))


def test_detail_big_photo_and_its_panes(window, monkeypatch):
    app, w, db = window
    iid = w._picks[0]
    w.open_large(iid)
    app.processEvents()
    assert w._tab() == "all"
    view = w.view2d
    # the big photo: stored — and the 시신경 유두 pane moves to the new place (it stayed on the old one,
    # so with 원·시신경 표시 off nothing on screen showed the mark was taken)
    vp = view.viewport().rect().center()
    vp.setX(vp.x() - 40)
    lines, sp = _right_click(app, view, vp, "Optic Disc", monkeypatch)
    assert lines[-3:] == ["Optic Disc", "Macula", "돋보기"]
    row = db.get_image(iid)
    assert (row["disc_x"], row["disc_y"]) == pytest.approx(sp)
    assert w._ov_targets["zoom"][0] == pytest.approx(sp)
    centre = w.ov_zoom.mapToScene(w.ov_zoom.viewport().rect().center())
    assert (centre.x(), centre.y()) == pytest.approx(sp, abs=2.0)
    # the enlarged panes: their own right click marks too (the photo's own pixels, as the big photo)
    pane = w.ov_macula
    vp = pane.viewport().rect().center()
    vp.setY(vp.y() + 10)
    lines, sp = _right_click(app, pane, vp, "Macula", monkeypatch)
    assert lines == ["Optic Disc", "Macula", "돋보기"]
    row = db.get_image(iid)
    assert (row["fovea_x"], row["fovea_y"]) == pytest.approx(sp)
    assert w._ov_targets["macula"][0] == pytest.approx(sp)
    assert w._by_hand(row, "fovea") and w._by_hand(row, "disc")


def test_no_dead_mark_lines_where_nothing_stores_them(window, monkeypatch):
    """A photo outside the main window's views (설명 모드, 샘플 비교, 몽타주 결과 …) has no 시신경유두 · 황반 in
    its menu: nothing there stores them."""
    from PySide6.QtCore import QPoint, QPointF

    from fundusview.ui.image_view import ImageView

    app, w, db = window
    menus = []
    monkeypatch.setattr(ImageView, "_popup", lambda self, menu, gpos: menus.append(menu))
    other = ImageView()
    other.set_rgb(w._load(db.get_image(w._picks[0])))
    other._context_menu(QPoint(0, 0), QPointF(5, 5))
    assert [a.text() for a in menus[-1].actions() if a.text()] == ["돋보기"]
    other.deleteLater()
