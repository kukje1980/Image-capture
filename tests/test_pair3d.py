"""두 장 3D (pair3d.py): [3D] on Simple with two photos puts both photos on 3D eyes side by side,
which turn and zoom together; [3D] again goes back to the photos."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_3d_on_the_two_photo_view_shows_both_eyes(tmp_path, demo_dir, import_and_wait):
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.show()
        import_and_wait(app, w, [demo_dir])
        ref = db.find_patient("20260115001")["id"]            # one OD and one OS photo
        w._select_patient_ref(ref)
        w.show_simple()
        app.processEvents()
        assert w._tab() == "multi" and len(w._picks) == 2
        b3d = w.tb_cmd.widgetForAction(w.acts["view3d"])      # [3D] on the command toolbar
        w.eye3d.glass = 0.4                                   # the look of the 3D tab is taken over
        b3d.click()
        app.processEvents()
        pair = w.pair3d
        assert w._tab() == "3d2" and b3d.isChecked() and pair.image_ids == w._picks
        assert all(c.isVisible() for c in pair.cells) and all(e._rgba is not None for e in pair.eyes)
        eyes = {e.laterality for e in pair.eyes}
        assert eyes == {"OD", "OS"} and all(e.glass == pytest.approx(0.4) for e in pair.eyes)
        assert all(e.wheel_mode == "zoom" and e.detail == w.eye3d.detail for e in pair.eyes)
        assert all(("OD" in t or "OS" in t) for t in (lab.text() for lab in pair.labels))
        # 0.13.75: each photo named over its eye at the top left; no 처음 보기 · 정면 · how-to line; the bars hidden
        assert all(lab.parentWidget() is e and lab.isVisible() and lab.x() < 20 and lab.y() < 20
                   for lab, e in zip(pair.labels, pair.eyes))
        assert not hasattr(pair, "b_home") and not hasattr(pair, "b_front") and not hasattr(pair, "hint")
        assert not s.bars_shown3d and not pair.bars_shown
        assert not any(b.isVisible() for b in pair.depth_bars + pair.zoom_bars)
        assert all(e.wheel_mode == "zoom" for e in pair.eyes)
        w.set_bars_shown3d(True)                              # (the 3D bar's 깊이·배율 막대: shown on these too)
        assert pair.bars_shown and all(b.isVisible() for b in pair.depth_bars + pair.zoom_bars)
        assert all(lab.y() >= z.geometry().bottom() for lab, z in zip(pair.labels, pair.zoom_bars))
        assert w._last_view == "multi"                        # where the 3D icon goes back to

        # zooming / turning one eye moves the other the same way (함께 움직이기)
        a, b = pair.eyes
        start = b.magnification
        a.interacted.emit()
        a.set_magnification(2.5)
        a.yaw += 40
        pair._sync()
        assert b.magnification == pytest.approx(a.magnification) and b.magnification > start * 1.5
        assert b.yaw == pytest.approx(a.yaw) and b.pitch == pytest.approx(a.pitch)
        b.interacted.emit()                                   # … and the other way round
        b.set_magnification(1.2)
        pair._sync()
        assert a.magnification == pytest.approx(b.magnification)
        pair.c_link.setChecked(False)                         # off: each on its own
        assert not pair._follow.isActive()
        pair.c_link.setChecked(True)
        pair.reset_views()
        assert all(e.magnification == pytest.approx(1.0) for e in pair.eyes)

        # 깊이 막대 at each eye's right edge, from the 3D tab's depth; with 함께 움직이기 all eyes are cut
        # so deep, off only the one whose bar moved
        bars = pair.depth_bars
        assert len(bars) == 2 and all(bar.isVisible() and bar.parentWidget() is e for bar, e in zip(bars, pair.eyes))
        assert all(bar.geometry().right() > e.width() * 0.8 for bar, e in zip(bars, pair.eyes))
        assert all(d.value() == w.s_cut.value() for d in pair.depths)
        assert all(e.cut == pytest.approx(w.eye3d.cut) for e in pair.eyes)
        bars[0]._set_from_y(bars[0]._track()[1])              # the bottom: the deepest cut
        assert all(d.value() == -30 for d in pair.depths) and all(e.cut == pytest.approx(-0.3) for e in pair.eyes)
        assert bars[1].text() == "100%"
        pair.c_link.setChecked(False)
        bars[1]._set_from_y(bars[1]._track()[0])              # the top: closed — that eye only
        assert a.cut == pytest.approx(-0.3) and b.cut == 1.0 and bars[1].text() == "닫힘"
        pair.c_link.setChecked(True)
        pair.set_depth(25)
        assert all(e.cut == pytest.approx(0.25) for e in pair.eyes)

        # 배율 막대 at each eye's top left, lying, with ☑ 휠 checked (the wheel magnifies at first); it shows
        # the eye's magnification and sets it — the other eye follows
        zooms = pair.zoom_bars
        assert len(zooms) == 2 and all(z.isVisible() and z.parentWidget() is e for z, e in zip(zooms, pair.eyes))
        assert all(not z.vertical() and z.geometry().left() < 40 and z.geometry().top() < 40 for z in zooms)
        assert all(z.checked for z in zooms) and not any(d.checked for d in bars) and not pair.top_strip.isVisible()
        pair.zooms[0].setValue(100)                           # ×2
        pair._sync()
        assert a.magnification == pytest.approx(2.0, rel=0.02) and b.magnification == pytest.approx(a.magnification)
        assert zooms[0].text() == "×2.0" and zooms[1].text() == "×2.0"
        pair.reset_views()
        assert all(z.value() == 0 for z in pair.zooms)
        # ☑ 휠 on a 깊이 막대: the wheel over the eyes cuts deeper (both eyes); back on 배율 it magnifies
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.mouseClick(bars[1], Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         bars[1]._check_rect().center().toPoint())
        assert pair.wheel_mode == "depth" and all(d.checked for d in bars) and not any(z.checked for z in zooms)
        assert all(e.wheel_mode == "depth" for e in pair.eyes)
        a.depthWheel.emit(2.0)                                # two notches forward
        assert all(d.value() == 25 - 8 for d in pair.depths) and all(e.cut == pytest.approx(0.17) for e in pair.eyes)
        QTest.mouseClick(zooms[0], Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         zooms[0]._check_rect().center().toPoint())
        assert pair.wheel_mode == "zoom" and all(e.wheel_mode == "zoom" for e in pair.eyes)
        assert all(z.checked for z in zooms) and not any(d.checked for d in bars)
        pair.set_depth(25)

        b3d.click()                                           # 3D again: the two photos
        app.processEvents()
        assert w._tab() == "multi" and len(w._picks) == 2 and not b3d.isChecked()
        assert pair.image_ids == [] and all(e._rgba is None for e in pair.eyes)

        # one photo on screen (Detail): the 3D icon opens the 3D tab as before
        w._go("all")
        b3d.click()
        app.processEvents()
        assert w._tab() == "3d"
    finally:
        w.close()
        db.close()


def test_3d_with_more_photos_picked_asks_one_or_all(tmp_path, demo_dir, import_and_wait, monkeypatch):
    """[3D] with several photos picked — on Multi (16장), or more than two on Simple — asks: the photo
    being looked at (the 3D view), or all of them, each on its own 3D eye (2 × 2, 2 × 3, 3 × 3 — up to
    nine), moving together. [3D] again goes back where it came from. Simple's two go to 3D at once."""
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow
    from fundusview.ui.pair3d import MAX_EYES, grid_shape

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    asked = []
    answer = ["all"]
    monkeypatch.setattr(w, "_ask_3d_which", lambda n: (asked.append(n), answer[0])[1])
    try:
        w.show()
        import_and_wait(app, w, [demo_dir])
        ref = max((p["id"] for p in db.list_patients()), key=lambda r: len(db.images_for_patient(r)))
        w._select_patient_ref(ref)
        app.processEvents()
        photos = [r["id"] for r in db.images_for_patient(ref)]
        assert len(photos) >= 3
        b3d = w.tb_cmd.widgetForAction(w.acts["view3d"])

        # Multi (16장) with three picked: asked; all — three eyes, 2 × 2, the picked ones in order
        w.tb_cmd.widgetForAction(w.acts["view:multi"]).click()
        for iid in photos[:3]:
            w.grid.pressed.emit(iid)
        assert w._tab() == "grid" and w.picks() == photos[:3]
        b3d.click()
        app.processEvents()
        pair = w.pair3d
        assert asked == [3] and w._tab() == "3d2" and pair.image_ids == photos[:3]
        assert all(c.isVisible() for c in pair.cells[:3]) and not any(c.isVisible() for c in pair.cells[3:])
        assert len(pair.eyes) == 3                                    # (eyes are made as photos come)
        assert all(e._rgba is not None for e in pair.eyes[:3]) and grid_shape(3) == (2, 2)
        # … moving together: the eye moved leads, the other two follow
        a, b, c = pair.eyes[:3]
        b.interacted.emit()
        b.set_magnification(2.0)
        b.yaw += 30
        pair._sync()
        assert a.yaw == pytest.approx(b.yaw) and c.yaw == pytest.approx(b.yaw)
        assert c.magnification == pytest.approx(b.magnification)
        b3d.click()                                                   # [3D] again: back to Multi
        app.processEvents()
        assert w._tab() == "grid" and pair.image_ids == [] and w.picks() == photos[:3]

        # the photo being looked at: the 3D view
        answer[0] = "one"
        b3d.click()
        app.processEvents()
        assert asked == [3, 3] and w._tab() == "3d" and w.current["id"] in photos
        b3d.click()
        assert w._tab() == "grid"
        # neither: nothing changes
        answer[0] = None
        b3d.click()
        assert w._tab() == "grid" and asked == [3, 3, 3]

        # Simple with its two: both at once, no question; with three pinned: the question
        answer[0] = "all"
        w.tb_cmd.widgetForAction(w.acts["view:simple"]).click()
        if len(w.picks()) == 2:
            b3d.click()
            app.processEvents()
            assert w._tab() == "3d2" and len(asked) == 3 and pair.image_ids == w.picks()
            b3d.click()
            assert w._tab() == "multi"
        for iid in photos[:3]:                                        # (the first one pinned stands alone)
            w._toggle_pick(iid)
        extra, n = photos[2], len(w.picks())
        assert n == 3
        b3d.click()
        app.processEvents()
        assert asked[-1] == n and w._tab() == "3d2" and pair.image_ids == w.picks()[:MAX_EYES]
        b3d.click()
        assert w._tab() == "multi" and w.picks()[-1] == extra

        # more than two: each eye gets the photo reduced, its marks scaled with it
        real = w._small_photo
        monkeypatch.setattr(w, "_small_photo", lambda row, side: real(row, side)[::2, ::2])
        w._open_pair3d(photos[:3])
        row = db.get_image(photos[0])
        k = pair.eyes[0]._rgba.shape[1] / row["width"]
        assert 0.4 < k < 0.6
        circle = pair.eyes[0]._marks[2]
        assert circle is None or circle[2] == pytest.approx(row["circle_r"] * k, rel=0.02)

        # up to four eyes: each with its own 깊이 막대 · 배율 막대; more: none over the eyes — the wheel
        # magnifies, and one 깊이 막대 lying above the eyes cuts all of them
        from fundusview.ui.pair3d import BARS_MAX
        assert BARS_MAX == 4
        w._open_pair3d((photos * 5)[:5])                                  # (0.13.75: no bars at first — none above)
        app.processEvents()
        assert not pair.top_strip.isVisible() and not any(b.isVisible() for b in pair.depth_bars + pair.zoom_bars)
        w.set_bars_shown3d(True)
        w._open_pair3d((photos * 4)[:4])
        app.processEvents()
        assert all(bar.isVisible() for bar in pair.depth_bars[:4] + pair.zoom_bars[:4])
        assert not pair.top_strip.isVisible() and not pair.top_depth_bar.isVisible()
        pair.set_wheel("depth")
        w._open_pair3d((photos * 5)[:5])
        app.processEvents()
        assert len(pair.image_ids) == 5 and grid_shape(5) == (2, 3)
        assert not any(bar.isVisible() for bar in pair.depth_bars + pair.zoom_bars)
        assert all(e.wheel_mode == "zoom" for e in pair.eyes)             # (whatever ☑ 휠 was)
        top = pair.top_depth_bar
        assert pair.top_strip.isVisible() and top.isVisible() and not top.vertical() and not top.checkable
        assert top.parentWidget() is pair.top_strip and pair.top_strip.rect().contains(top.geometry())
        assert pair.top_strip.geometry().bottom() < pair.cells[0].geometry().top()   # above the eyes
        assert pair.depth_all.value() == w.s_cut.value()
        pair.c_link.setChecked(False)                                     # (all of them, linked or not)
        pair.depth_all.setValue(60)
        assert all(e.cut == pytest.approx(0.6) for e in pair.eyes[:5]) and top.text() == "31%"
        pair.c_link.setChecked(True)
        g = top.geometry()
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        QTest.mouseDClick(top, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(30, 10))
        assert not top.vertical() and top.geometry() == g                 # it stays as it is
        w._open_pair3d(photos[:3])                                        # fewer again: the bars are back
        app.processEvents()
        assert all(bar.isVisible() for bar in pair.depth_bars[:3] + pair.zoom_bars[:3])
        assert not pair.top_strip.isVisible() and all(e.wheel_mode == "depth" for e in pair.eyes[:3])
        assert all(d.value() == w.s_cut.value() for d in pair.depths)
    finally:
        w.close()
        db.close()


def test_the_3d_question_itself(tmp_path):
    """The question [3D] asks: the photo being looked at, all the photos picked (at most nine), or cancel."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    w = MainWindow(Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False),
                   Database(tmp_path / "lib" / "fundus.db"))
    seen = []

    def answer(text):
        def press():
            box = QApplication.activeModalWidget()
            seen.append((box.text(), [b.text() for b in box.buttons()]))
            # every label fits its button (the Mac's message box clipped the longer ones)
            assert all(b.minimumWidth() >= b.fontMetrics().horizontalAdvance(b.text()) + 20 for b in box.buttons())
            next(b for b in box.buttons() if b.text().startswith(text)).click()
        QTimer.singleShot(0, press)

    try:
        answer("고른 사진 모두")
        assert w._ask_3d_which(4) == "all"
        assert "4장" in seen[-1][0] and sorted(seen[-1][1]) == sorted(["보고 있는 사진만", "고른 사진 모두 (4장)", "취소"])
        answer("보고 있는 사진만")
        assert w._ask_3d_which(12) == "one"
        assert "9장까지" in seen[-1][0] and "고른 사진 모두 (9장)" in seen[-1][1]
        answer("취소")
        assert w._ask_3d_which(3) is None
    finally:
        w.close()


def test_leaving_two_up_3d_when_its_photos_cannot_be_shown_does_not_recurse(tmp_path, demo_dir, import_and_wait,
                                                                           monkeypatch):
    """극한 테스트 (무작위 조작): on 두 장 3D the photos changed and the 3D could not be opened again
    (fewer than two photos, a photo that cannot be read …) — the way back to the photos asked for
    the 3D again while its page was still on screen, without end (RecursionError, the page stuck)."""
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.show_simple()
        app.processEvents()
        assert w._open_pair3d() and w._tab() == "3d2"
        calls = []
        monkeypatch.setattr(w, "_open_pair3d", lambda ids=None: calls.append(ids) or False)
        w._picks = list(reversed(w._picks))                 # the photos of the page changed
        w._refill_multis()
        app.processEvents()
        assert len(calls) == 1 and w._tab() == "multi"      # asked once, then back to the photos
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()


def test_ctrl_3_in_the_view_menu_does_what_the_3d_icon_does(tmp_path, demo_dir, import_and_wait):
    """보기 → 3D (Ctrl+3) only opened the 3D of the photo on screen; the icon — as its tooltip says of
    Ctrl+3 too — puts Simple's two photos on two eyes, and again goes back to the view before."""
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.show_simple()
        app.processEvents()
        act = w.view_acts["3d"]
        assert act.shortcut().toString() == "Ctrl+3" and len(w._picks) == 2
        act.trigger()
        app.processEvents()
        assert w._tab() == "3d2" and w.pair3d.image_ids == w._picks          # both photos, as the icon
        act.trigger()                                                          # again: back to Simple
        app.processEvents()
        assert w._tab() == "multi"
        w._go("all")
        act.trigger()
        assert w._tab() == "3d"
        act.trigger()
        assert w._tab() == "all"
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()


def test_esc_on_the_whole_screen_lets_the_anterior_segment_go_first(tmp_path, demo_dir, import_and_wait):
    """3D 크게 보기: the window's Esc took the key before the eye — 전안부 선택 could not be let go
    there with Esc as everywhere else; it left the whole screen instead."""
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w._go("3d")
        w._toggle_full_3d()
        assert w._full3d is not None
        w.eye3d.set_walk(True)
        w._esc_full_3d()                                  # the first Esc: 전안부 선택 off, the screen stays
        assert not w.eye3d.walk and w._full3d is not None
        w._esc_full_3d()                                  # the next: back from the whole screen
        assert w._full3d is None
    finally:
        w._exit_full_3d()
        w.close()
        w.deleteLater()
        app.processEvents()
