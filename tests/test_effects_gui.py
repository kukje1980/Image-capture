"""Main window: photos are read ahead while browsing, and the 3D effects (망막 입체 · 단순하게 보기 ·
입체 조명 · 자동 회전 · 들어가며 보기 · 슬릿 방향) and 보기 → 부드러운 움직임 do what their controls say;
the 3D bar is pictures and 설정 fits beside the eye."""
import os
import time

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _wait(app, cond, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_browsing_reads_ahead_and_effects_follow_their_controls(app, tmp_path, demo_dir, import_and_wait):
    from PySide6.QtCore import Qt

    from fundusview.config import Settings, WatchFolder
    from fundusview.db import Database
    from fundusview.ui import motion
    from fundusview.ui.main_window import MainWindow

    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(demo_dir))], watch_on_startup=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    was = motion.enabled()
    try:
        w.resize(1500, 950)
        w.show()
        import_and_wait(app, w, [demo_dir / "RetiCam"])
        w._select_patient_ref(db.find_patient("PID20260310-0A1B2C3D")["id"])
        app.processEvents()
        ids = [w.thumbs.item(i).data(Qt.ItemDataRole.UserRole) for i in range(w.thumbs.count())]
        assert len(ids) == 3
        # -- reading ahead: showing the middle photo brings its two neighbours into memory
        w._go("2d")                                           # (모두 보기 reads its four photos itself)
        w.thumbs.setCurrentRow(0)
        app.processEvents()
        w._preload_timer.stop()
        _wait(app, lambda: not w._preloader._busy)
        w._cache.clear()
        w.thumbs.setCurrentRow(1)
        assert w.current["id"] == ids[1] and set(w._cache) == {ids[1]}
        assert _wait(app, lambda: {ids[0], ids[2]} <= set(w._cache))
        assert next(reversed(w._cache)) == ids[1]            # the photo on screen stays the newest
        before = {k: id(v) for k, v in w._cache.items()}
        w.thumbs.setCurrentRow(2)                             # stepping on: no file is read again
        assert id(w._load(db.get_image(ids[2]))) == before[ids[2]]
        # -- 3D effects
        eye = w.eye3d
        w._go("3d")
        app.processEvents()
        assert not w.c_relief3d.isChecked() and eye.relief == 0.0        # off from the start: the photo as taken
        w.c_relief3d.setChecked(True)
        assert eye.relief == w.RELIEF and s.relief3d is True
        w.c_relief3d.setChecked(False)
        assert eye.relief == 0.0 and s.relief3d is False
        w.c_relief3d.setChecked(True)
        # 자동 회전: on from the start, turning in the 3D tab only
        assert w.c_spin3d.isChecked() and eye.auto_rotate == w.SPIN
        w.c_spin3d.setChecked(False)
        assert eye.auto_rotate == 0.0 and s.auto_rotate3d is False
        w.c_spin3d.setChecked(True)
        assert eye.auto_rotate == w.SPIN and s.auto_rotate3d is True
        w._go("2d")
        assert eye.auto_rotate == 0.0
        w._go("3d")
        assert eye.auto_rotate == w.SPIN
        w.c_spin3d.setChecked(False)
        # 공막 투명도: the glass sclera
        assert eye.glass == pytest.approx(0.8) and w.s_glass.value() == 80
        w.s_glass.setValue(0)
        assert eye.glass == 0.0 and s.glass3d == 0
        w.s_glass.setValue(60)
        assert eye.glass == pytest.approx(0.6) and s.glass3d == 60
        # the two opening modes are one choice, shown by its segments
        assert w._view_buttons["front"].isChecked() and w.c_view3d.currentData() == "front"
        w._view_buttons["section"].click()
        w._tween._finish()
        assert w.c_view3d.currentData() == "section" and eye.half > 0.0
        w._view_buttons["front"].click()
        w._tween._finish()
        assert w.c_view3d.currentData() == "front" and eye.half == 0.0
        # 0.13.46: nothing beside the eye — 설정 → 3D 보기 설정… opens 안구 모형 (0.13.75: under the bar's pictures)
        assert not w.inspector.isVisible() and not w.b_inspector.isVisible()
        w._open_3d_settings()
        assert w.pop_model3d.isVisible() and w.pop_model3d.isAncestorOf(w.seg_detail) and not w.inspector.isVisible()
        w.pop_model3d.hide()
        # (0.13.37) the bar is pictures, each named first in its tip (자동 회전 on it, out of 설정 → 효과);
        # 간단히 | 자세히 in 설정 → 안구 모형; nothing in 설정 cut off on the right
        from PySide6.QtWidgets import QAbstractButton, QWidget
        bar, body = w.findChild(QWidget, "bar3d"), w.inspector.widget()
        shown = [b for b in bar.findChildren(QAbstractButton) if b.isVisibleTo(bar) and b.text() != "▾"]
        assert {b.accessibleName() for b in shown} == {"외부", "내부", "자동 회전", "사진 맞춤", "표시",
                                                       "깊이·배율 막대", "병변 핀", "크게 보기",
                                                       "한 장", "두 장",   # (0.13.53: 한 장 | 두 장)
                                                       "3D", "Detach 3D"}  # (0.13.82: the card of Detach 3D in it only)
        assert not w.b_rd3d.isVisibleTo(bar) and w.b_kind_plain.isChecked()
        # 0.13.75: 안구 모형 · 사진 · 화각 표시 · 슬릿 스캔 off the bar — kept, unseen, at what they are
        for gone in (w.b_model3d, w.b_photo3d, w.b_fov3d, w.b_scan):
            assert bar.isAncestorOf(gone) and not gone.isVisibleTo(bar)
        # 0.13.46: 설정 holds 안구 모형 · 사진 (황반 · 유두 지정) · 시점 only; 표시 · 사진 맞춤 · 슬릿 스캔 come up
        # under their pictures; 화각 표시 is on from the start
        for gone in (w.c_device3d, w.c_autofind3d, w.c_surface3d, w.b_journey, w.s_journey, w.seg_view, w.s_glass,
                     w.c_xray3d, w.c_side3d, w.c_fov3d):
            assert not gone.isVisibleTo(body)
        assert not w.photo3d.isVisibleTo(body) and w.b_fov3d.isChecked() and w.c_fov3d.isChecked()
        texts = [b.text() for b in body.findChildren(QAbstractButton) if b.isVisibleTo(body)]
        assert not texts                                   # (시점 · 조작 gone too)
        w.b_photo3d.click()
        assert w.pop_photo3d.isVisible() and w.pop_photo3d.isAncestorOf(w.photo3d)
        w.pop_photo3d.hide()
        w.b_show3d.click()
        assert w.pop_show3d.isVisible() and w.pop_show3d.isAncestorOf(w.c_grid)
        for back in (w.c_surface3d, w.s_height3d, w.c_relief3d):        # 망막 입체: to be switched on here (0.13.93)
            assert back.isVisible() and w.pop_show3d.isAncestorOf(back)
        w.pop_show3d.hide()
        w.b_fit3d.click()
        assert w.pop_fit3d.isVisible() and w.pop_fit3d.isAncestorOf(w.sp_fov)
        w.pop_fit3d.hide()
        w.b_scan.click()                                   # 슬릿 스캔: its settings first (▶ starts it)
        assert w.pop_scan3d.isVisible() and w.pop_scan3d.isAncestorOf(w.b_scan2) and not w._show.playing
        w.pop_scan3d.hide()
        w.b_fov3d.click()
        assert not w.c_fov3d.isChecked() and w.eye3d.fov_ring == 0.0
        w.b_fov3d.click()
        assert w.c_fov3d.isChecked()
        for b in shown:
            if b in (w.b_kind_plain, w.b_kind_rd):       # 0.13.82: 3D | Detach 3D — the two modes named in words
                assert b.text() == b.accessibleName()
                continue
            assert not b.text() and not b.icon().isNull() and b.toolTip() == b.accessibleName()
        assert bar.isAncestorOf(w.c_spin3d) and not body.isAncestorOf(w.c_spin3d)
        assert w.pop_model3d.isAncestorOf(w.seg_detail)
        w._scan_buttons("■ 멈춤")                       # 슬릿 스캔 running: the bar's picture is 멈춤
        assert w.b_scan.accessibleName() == "멈춤" and w.b_scan2.text() == "■ 멈춤"
        w._scan_buttons("▶ 슬릿 스캔")
        assert w.b_scan.accessibleName() == "슬릿 스캔" and w.b_scan2.text() == "▶ 슬릿 스캔"
        # the wheel over the eye zooms from the start and leaves the depth alone (that is the 깊이 막대's)
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent

        def wheel(notches, mods=Qt.KeyboardModifier.NoModifier):
            pos = QPointF(eye.width() / 2, eye.height() / 2)
            eye.wheelEvent(QWheelEvent(pos, QPointF(eye.mapToGlobal(pos.toPoint())), QPoint(0, 0),
                                       QPoint(0, int(notches * 120)), Qt.MouseButton.NoButton, mods,
                                       Qt.ScrollPhase.NoScrollPhase, False))

        eye.reset_view()
        cut0, mag0 = w.s_cut.value(), eye.magnification
        assert s.wheel3d == "zoom" and eye.wheel_mode == "zoom"
        wheel(2)
        assert w.s_cut.value() == cut0 and eye.magnification > mag0
        eye.reset_view()
        # 확대 바: the magnification on a logarithmic bar, both ways
        assert w.s_zoom3d.value() == 0 and w.lbl_zoom3d.text() == "배율 ×1.0"
        w.s_zoom3d.setValue(100)
        assert eye.magnification == pytest.approx(2.0, rel=0.02) and w.lbl_zoom3d.text() == "배율 ×2.0"
        w.s_zoom3d.setValue(-100)
        assert eye.magnification == pytest.approx(0.5, rel=0.02)
        eye.reset_view()
        assert w.s_zoom3d.value() == 0
        # 망막 입체: 표면 높낮이 off from the start — the original photo, smooth on the retina
        assert not w.c_surface3d.isChecked() and not eye.relief_on and not eye.relief_sheet_on()
        assert not w.s_height3d.isEnabled() and s.surface3d is False
        w.c_surface3d.setChecked(True)                    # switched on: its height on the slider
        assert eye.relief_on and eye._hmap is not None and s.surface3d is True      # (the heights, from the photo)
        assert w.s_height3d.isEnabled()
        assert eye.relief_amount == pytest.approx(s.surface_height3d / 100.0 * w.HEIGHT_MAX)
        w.s_height3d.setValue(80)
        assert eye.relief_amount == pytest.approx(0.8 * w.HEIGHT_MAX) and s.surface_height3d == 80
        w.c_surface3d.setChecked(False)
        assert not eye.relief_on and not eye.relief_sheet_on() and s.surface3d is False and not w.s_height3d.isEnabled()
        w.c_surface3d.setChecked(True)
        # (단순하게 보기 is gone — 0.13.17: 간단히 | 자세히 is the one choice — the eye is never drawn plain)
        motion.set_enabled(False)
        assert not hasattr(w, "c_simple3d") and eye.simple == 0.0
        # 사진 card (as the web page): the photo with its disc and macula, where they came from
        row = w.current
        assert w.photo3d._pix is not None and w.photo3d.disc is not None
        assert "자동으로 찾음" in w.lbl_found3d.text() and w.c_autofind3d.isChecked()
        assert w.c_device3d.currentData() == "reticam" and w.c_eye3d.currentData() in ("OD", "OS", "auto")
        disc0 = (row["disc_x"], row["disc_y"])
        w.b_photo3d.click()                                   # (사진: under its picture)
        w.b_mark_disc.click()                                 # 유두 지정: a click on the photo marks it
        assert w.photo3d.picking == "disc" and w.lbl_mark3d.isVisible()
        p = w.photo3d.to_widget(disc0[0] + 30.0, disc0[1])
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        ev = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(p), QPointF(p), Qt.MouseButton.LeftButton,
                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        w.photo3d.mousePressEvent(ev)
        assert w.photo3d.picking is None and not w.b_mark_disc.isChecked()
        assert w.current["disc_x"] == pytest.approx(disc0[0] + 30.0, abs=3.0) and "유두 직접 지정" in w.lbl_found3d.text()
        w.c_autofind3d.setChecked(False)                      # only marked places: the disc stays, the macula goes
        assert eye._marks[0] is not None and eye._marks[1] is None and s.autofind3d is False
        w.b_redetect3d.click()                                # 다시 찾기: the hand marks dropped, found again
        assert w.c_autofind3d.isChecked() and "유두 자동으로 찾음" in w.lbl_found3d.text()
        assert w.current["disc_x"] == pytest.approx(disc0[0], abs=4.0)
        w._on_device3d("generic")                             # 장비: its field of view and projection
        assert w.sp_fov.value() == 45.0 and w.c_proj.currentData() == "perspective"
        w._on_device3d("reticam")
        # 사진 펼치기 is gone
        assert not hasattr(w, "b_unwrap") and not hasattr(eye, "unwrap")
        # 들어가며 보기: in through the pupil to the retina, and back out (at once with motion off)
        assert w.b_journey.text() == "▶ 들어가기" and w.s_journey.value() == 0
        w.b_journey.click()
        assert eye.mode == "inside" and w.r_in.isChecked() and w.s_journey.value() == 100
        assert w.b_journey.text() == "◀ 나오기" and eye.dark == 0.0
        w.b_journey.click()
        assert eye.mode == "outside" and w.r_out.isChecked() and w.s_journey.value() == 0
        w.s_journey.setValue(62)                              # stopped in the anterior chamber
        assert eye.mode == "outside" and eye.journey_j == pytest.approx(0.62) and eye.dist < 1.12
        assert w._where.isVisible() and "앞방" in w._where.text()
        eye.reset_view(animate=True)                          # 처음 시점: an ordinary view takes over
        assert not eye.journey_on() and eye.out_fov == 38.0 and eye.cut == pytest.approx(0.25)
        # 휠로 들어가기: [전안부 선택] (or a click on the cornea) — the wheel walks in, the chip says how
        look = s.view3d_detail
        w._set_3d_detail("simple", save=False)
        assert not w.b_walk.isChecked() and not eye.walk
        w.b_walk.click()
        assert eye.walk and eye.detail == "detailed" and s.view3d_detail == look   # (not saved as the look)
        assert w._where.isVisible() and w._where.text() == w.WALK_HINT
        eye.walk_by(15)                                       # (motion off: at once) in the anterior chamber
        assert w.s_journey.value() == 60 and "앞방" in w._where.text() and w.r_out.isChecked()
        eye.walk_by(20)                                       # to the retina: 내부
        assert eye.mode == "inside" and w.r_in.isChecked() and w.s_journey.value() == 100
        assert "망막" in w._where.text() and "휠" in w._where.text()
        eye.walk_by(-40)                                      # all the way out: still picked
        assert eye.mode == "outside" and w.s_journey.value() == 0 and w._where.text() == w.WALK_HINT
        assert eye.walk and w.b_walk.isChecked()
        w.b_walk.click()                                      # let go: the wheel zooms again
        assert not eye.walk and not w._where.isVisible()
        eye.set_walk(True)                                    # (a click on the cornea) the button follows
        assert w.b_walk.isChecked()
        eye.reset_view(animate=True)                          # another view lets it go
        assert not eye.walk and not w.b_walk.isChecked()
        # 슬릿 스캔: the way of the slit, remembered
        assert w._show.direction == "down" and w._slit_buttons["down"].isChecked()
        w._slit_buttons["right"].click()
        assert w._show.direction == "right" and s.slit_dir3d == "right" and "가로 단면" in w.lbl_slit.text()
        w._slit_buttons["all"].click()
        assert w._show.passes() == ("down", "up", "right", "left")
        w._slit_buttons["down"].click()
        motion.set_enabled(True)
        # -- 보기 → 부드러운 움직임
        assert w.act_smooth.isChecked() and s.smooth_motion is True
        w.act_smooth.setChecked(False)
        assert not motion.enabled() and s.smooth_motion is False
        w.act_smooth.setChecked(True)
        assert motion.enabled() and s.smooth_motion is True
        assert w.view2d.crossfade
    finally:
        motion.set_enabled(was)
        w.close()


def test_smooth_motion_setting_is_kept(tmp_path):
    from fundusview.config import Settings

    s = Settings(library_dir=str(tmp_path / "lib"))
    assert (s.smooth_motion, s.auto_rotate3d, s.glass3d) == (True, True, 80)
    assert (s.surface3d, s.relief3d) == (False, False)      # 3D: the photo as taken until 망막 입체 is switched on
    assert s.view3d_detail == "detailed"


def test_3d_shows_the_original_photo_until_relief_is_switched_on(app, tmp_path):
    """표면 높낮이 and 입체 조명 are off from the start. A settings file of the earlier look (they were on
    by default) adopts that once; switching them on afterwards is kept."""
    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    def open_window(s):
        w = MainWindow(s, Database(tmp_path / "lib" / "fundus.db"))
        try:
            return (w.c_surface3d.isChecked(), w.c_relief3d.isChecked(), w.eye3d.relief_on, w.eye3d.relief,
                    w.s_height3d.isEnabled())
        finally:
            w.close()

    # a settings file written by the look before (UI version 3: 표면 높낮이 · 입체 조명 on, 공막 투명도 chosen)
    old = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False,
                   ui_version=3, surface3d=True, relief3d=True, glass3d=40, view3d_detail="simple")
    assert open_window(old) == (False, False, False, 0.0, False)
    assert (old.ui_version, old.surface3d, old.relief3d) == (MainWindow.UI_VERSION, False, False)
    assert (old.glass3d, old.view3d_detail) == (40, "simple")          # nothing else of theirs is touched

    # switched on by the user afterwards: kept at the next start
    old.surface3d, old.relief3d = True, True
    assert open_window(old) == (True, True, True, MainWindow.RELIEF, True)
    assert (old.surface3d, old.relief3d) == (True, True)

    # a first start (no settings file yet)
    new = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False)
    assert open_window(new) == (False, False, False, 0.0, False)
    assert (new.view3d_detail, new.auto_rotate3d, new.glass3d, new.autofind3d) == ("detailed", True, 80, True)
    assert new.wheel3d == "zoom"

    # UI version 4: the wheel was 깊이 — it zooms now (the depth has its bar), once; 망막 입체 as they had it
    v4 = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False,
                  ui_version=4, wheel3d="depth", surface3d=True, relief3d=True)
    assert open_window(v4) == (True, True, True, MainWindow.RELIEF, True)
    assert (v4.ui_version, v4.wheel3d) == (MainWindow.UI_VERSION, "zoom")
    v4.wheel3d = "depth"                                               # chosen again afterwards: kept
    open_window(v4)
    assert v4.wheel3d == "depth"


def test_3d_depth_bar_beside_the_eye(app, tmp_path, demo_dir, import_and_wait):
    """깊이 막대: a vertical bar over the eye's right edge sets the depth of the cut — drag it (top: 닫힘,
    down: deeper), press on it, or turn the wheel over it. It is the 깊이 slider of the settings panel shown
    where the eye is: one value, its range (세로 단면: down to 절반), and only while outside the eye."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui import depth_bar
    from fundusview.ui.main_window import MainWindow

    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0, watch_on_startup=False,
                 auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.resize(1500, 950)
        w.show()
        import_and_wait(app, w, [demo_dir / "RetiCam"])
        w._select_patient_ref(db.find_patient("PID20260310-0A1B2C3D")["id"])
        w.patient_list.hide()
        w._go("3d")
        app.processEvents()
        eye, bar = w.eye3d, w.depth_bar
        # 0.13.75: hidden at first — the bar's 깊이·배율 막대 shows them (remembered)
        assert s.bars_shown3d is False and not w.b_bars3d.isChecked() and not bar.isVisible()
        w.b_bars3d.click()
        app.processEvents()
        assert s.bars_shown3d is True and w.b_bars3d.isChecked()
        # on the eye, at its right edge, half way down; it says what the depth is
        assert bar.parentWidget() is eye and bar.isVisible()
        g = bar.geometry()
        assert g.right() == eye.width() - depth_bar.MARGIN - 1 and abs(g.center().y() - eye.height() // 2) <= 1
        assert w.s_cut.value() == 25 and bar.text() == f"{round(100 * 75 / 130)}%" and bar.bottom_text == "깊게"
        # dragged to the top: the closed eye; to the bottom: the deepest cut — the eye follows
        x = g.width() // 2
        y0, y1 = bar._track()
        QTest.mousePress(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, round(bar.handle_y())))
        QTest.mouseMove(bar, QPoint(x, int(y0) - 30))
        assert w.s_cut.value() == 100 and eye.cut == 1.0 and bar.text() == "닫힘"
        QTest.mouseMove(bar, QPoint(x, int(y1) + 30))
        QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, int(y1) + 30))
        assert w.s_cut.value() == -30 and eye.cut == pytest.approx(-0.3) and bar.text() == "100%"
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(x, round((y0 + y1) / 2)))          # a press half way: half the depth
        assert w.s_cut.value() == 35 and bar.handle_y() == pytest.approx((y0 + y1) / 2, abs=2)

        def wheel(notches):
            pos = QPointF(x, (y0 + y1) / 2)
            bar.wheelEvent(QWheelEvent(pos, QPointF(bar.mapToGlobal(pos.toPoint())), QPoint(0, 0),
                                       QPoint(0, int(notches * 120)), Qt.MouseButton.NoButton,
                                       Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))

        mag = eye.magnification
        wheel(-2)                                                    # down: deeper (the handle goes down)
        assert w.s_cut.value() == 27 and eye.magnification == pytest.approx(mag)
        wheel(3)
        assert w.s_cut.value() == 39
        w.s_cut.setValue(25)                                         # the panel's slider moves the bar
        assert bar.fraction() == pytest.approx(75 / 130)
        # 세로 단면: from closed down to through the axis (절반)
        w._view_buttons["section"].click()
        w._tween._finish()
        assert bar.bottom_text == "절반" and (w.s_cut.minimum(), w.s_cut.value()) == (0, 0) and bar.text() == "100%"
        w._view_buttons["front"].click()
        w._tween._finish()
        assert bar.bottom_text == "깊게" and w.s_cut.value() == 25
        # 0.13.53: inside the eye the bar is there too — how deep the eye point sits (동공 … 망막)
        w.r_in.setChecked(True)
        app.processEvents()
        eye.set_mode("inside")
        assert bar.isVisible() and (bar.max_text, bar.min_text) == ("동공", "망막")
        assert w.s_cut.value() == w.INSIDE_DEPTH0 and eye.in_z == pytest.approx(0.35, abs=0.01)
        w.s_cut.setValue(100)
        assert eye.in_z == pytest.approx(0.95) and bar.text() == "동공"
        w.s_cut.setValue(0)
        assert eye.in_z == pytest.approx(-0.4)
        w.r_out.setChecked(True)
        app.processEvents()
        assert bar.isVisible() and (bar.max_text, bar.min_text) == ("닫힘", "깊게") and w.s_cut.value() == 25
        assert eye.cut == pytest.approx(0.25)
        # … and both bars off (표시 → 깊이 · 배율 막대 보기), kept; on again
        w.c_barsshow3d.setChecked(False)
        app.processEvents()
        assert not bar.isVisible() and not w.zoom_bar.isVisible() and not s.bars_shown3d
        assert not w.c_bars3d.isEnabled()
        w.r_in.setChecked(True)
        app.processEvents()
        assert not bar.isVisible()
        w.r_out.setChecked(True)
        w.c_barsshow3d.setChecked(True)
        app.processEvents()
        assert bar.isVisible() and w.zoom_bar.isVisible() and s.bars_shown3d
        # the window resized: the bar stays at the eye's right edge
        w.resize(1200, 800)
        app.processEvents()
        assert bar.geometry().right() == eye.width() - depth_bar.MARGIN - 1
    finally:
        w.close()
        db.close()


def _wheel(widget, pos, notches):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    widget.wheelEvent(QWheelEvent(QPointF(pos), QPointF(widget.mapToGlobal(pos)), QPoint(0, 0),
                                  QPoint(0, int(notches * 120)), Qt.MouseButton.NoButton,
                                  Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))


def _window_on_3d(app, tmp_path, demo_dir, import_and_wait, **settings):
    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0, watch_on_startup=False,
                 auto_detect=False, **settings)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    w.resize(1500, 950)
    w.show()
    import_and_wait(app, w, [demo_dir / "RetiCam"])
    w._select_patient_ref(db.find_patient("PID20260310-0A1B2C3D")["id"])
    w.patient_list.hide()
    w._go("3d")
    app.processEvents()
    w.b_bars3d.click()                       # (0.13.75: the 깊이 · 배율 막대 hidden until shown)
    app.processEvents()
    return s, db, w


def test_3d_bars_stay_in_place_until_they_may_be_moved(app, tmp_path, demo_dir, import_and_wait):
    """깊이 막대 · 배율 막대 float over the 3D eye at their own places (0.13.17): a drag or a double click on
    one does not move it. 표시 → 막대 옮기기 on: a double click lays one down or stands it up, a drag by
    anything but its track moves it (remembered). The wheel over a bar does that bar's thing either way."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    s, db, w = _window_on_3d(app, tmp_path, demo_dir, import_and_wait)
    try:
        eye, depth, zoom = w.eye3d, w.depth_bar, w.zoom_bar
        # at first: 배율 lying at the top left, 깊이 standing at the right — no ☑ 휠 on either, not movable
        assert zoom.parentWidget() is eye and zoom.isVisible() and not zoom.vertical() and depth.vertical()
        assert not zoom.checkable and not depth.checkable and zoom._check_rect() is None
        assert not zoom.movable and not depth.movable and not w.c_bars3d.isChecked() and s.bars_movable3d is False
        assert zoom.width() > 3 * zoom.height() and zoom.geometry().left() < 40 and zoom.geometry().top() < 40
        assert "끌어 옮기기" not in zoom.toolTip()
        # the wheel over the 배율 막대 magnifies; its handle drags too
        eye.reset_view()
        cut0 = w.s_cut.value()
        _wheel(zoom, zoom.rect().center(), 2)
        assert eye.magnification > 1.1 and w.s_cut.value() == cut0 and zoom.text() == f"×{eye.magnification:.1f}"
        a, b = zoom._track()
        QTest.mouseClick(zoom, left, none, QPoint(int(b), zoom.height() // 2))       # its right end: the largest
        assert w.s_zoom3d.value() == w.s_zoom3d.maximum() and eye.magnification == pytest.approx(16.0, rel=0.03)
        eye.reset_view()
        # fixed: a double click does not lay it down, a drag by its title does not move it
        home = (depth.geometry(), zoom.geometry())
        QTest.mouseDClick(depth, left, none, QPoint(depth.width() // 2, 16))
        QTest.mousePress(zoom, left, none, QPoint(70, 14))
        QTest.mouseMove(zoom, QPoint(70 + 300, 14 + 200))
        QTest.mouseRelease(zoom, left, none, QPoint(70 + 300, 14 + 200))
        assert depth.vertical() and (depth.geometry(), zoom.geometry()) == home
        assert (s.depth_bar3d, s.zoom_bar3d) == ("", "")
        # 막대 옮기기 on: a double click lays the 깊이 막대 down (the value as it was), another stands it up
        w.c_bars3d.setChecked(True)
        assert zoom.movable and depth.movable and s.bars_movable3d is True and "끌어 옮기기" in zoom.toolTip()
        cut = w.s_cut.value()
        QTest.mouseDClick(depth, left, none, QPoint(depth.width() // 2, 16))
        assert not depth.vertical() and depth.width() > 3 * depth.height() and s.depth_bar3d.startswith("h")
        a, b = depth._track()
        QTest.mouseClick(depth, left, none, QPoint(int(b), depth.height() // 2))            # lying: the right end is 닫힘
        assert w.s_cut.value() == 100 and depth.text() == "닫힘"
        w.s_cut.setValue(cut)
        QTest.mouseDClick(depth, left, none, QPoint(int(a) + 20, depth.height() // 2))
        assert depth.vertical() and w.s_cut.value() == cut                                  # leaves the depth alone
        # dragged by its title: it goes where it is put, stays inside the eye, and is remembered
        QTest.mousePress(zoom, left, none, QPoint(70, 14))
        QTest.mouseMove(zoom, QPoint(70 + 300, 14 + 200))
        QTest.mouseRelease(zoom, left, none, QPoint(70 + 300, 14 + 200))
        g = zoom.geometry()
        assert abs(g.left() - 314) <= 2 and abs(g.top() - 214) <= 2 and s.zoom_bar3d.startswith("h:")
        assert eye.rect().contains(g)
        state = (s.depth_bar3d, s.zoom_bar3d)
        # 막대 옮기기 off again: back at their places (where they were put is kept for the next time it is on)
        w.c_bars3d.setChecked(False)
        assert (depth.geometry(), zoom.geometry()) == home and (s.depth_bar3d, s.zoom_bar3d) == state
        w.c_bars3d.setChecked(True)
        assert abs(zoom.geometry().left() - 314) <= 2
    finally:
        w.close()
        db.close()
    # the next time: where they were left
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        assert (w.depth_bar.state(), w.zoom_bar.state()) == state and not w.zoom_bar.vertical()
    finally:
        w.close()
        db.close()


def test_3d_wheel_always_zooms(app, tmp_path, demo_dir, import_and_wait):
    """The wheel over the 3D eye zooms toward the cursor — always (0.13.17: no 마우스 휠 choice, no ☑ 휠, a
    click on the cornea picks nothing). The depth is the 깊이 막대's; 전안부 선택 (들어가며 보기) is the one way
    to walk in with the wheel, until it is let go."""
    from PySide6.QtCore import QPoint

    from fundusview.ui.dialogs import SettingsDialog
    from test_motion import _screen

    s, db, w = _window_on_3d(app, tmp_path, demo_dir, import_and_wait,
                             wheel3d="depth")                           # (an older choice: not used)
    try:
        eye = w.eye3d
        centre = QPoint(eye.width() // 2, eye.height() // 2)
        assert eye.wheel_mode == "zoom" and not eye.pick_walk
        assert not hasattr(w, "seg_wheel3d") and not hasattr(w, "c_walkclick3d")
        dlg = SettingsDialog(s, w)
        assert not hasattr(dlg, "wheel3d") and not hasattr(dlg, "walk_click3d")
        dlg.deleteLater()
        # (0.13.57: no balloon over the eye · 0.13.61: no What's This, no 조작 card)
        assert not eye.toolTip() and not eye.whatsThis() and not hasattr(w, "keys3d")
        eye.reset_view()
        cut0, mag0 = w.s_cut.value(), eye.magnification
        _wheel(eye, centre, 2)
        assert w.s_cut.value() == cut0 and eye.magnification > mag0 and not eye.walk
        eye.reset_view()
        # a click on the cornea of the closed eye picks nothing: the wheel goes on zooming
        w.s_cut.setValue(100)
        front = _screen(eye, (0.0, 0.0, 0.6))
        assert eye.anterior_at(front)
        eye._clicked(front)
        assert not eye.walk and not w.b_walk.isChecked()
        # 전안부 선택: the wheel walks in from the cornea and back out, until it is let go
        w.b_walk.setChecked(True)
        assert eye.walk
        _wheel(eye, centre, 3)
        assert eye.journey_j == pytest.approx(3 * eye.WALK_STEP)
        _wheel(eye, centre, -3)
        assert eye.journey_j == pytest.approx(0.0, abs=1e-6)
        w.b_walk.setChecked(False)
        assert not eye.walk
        mag0 = eye.magnification
        _wheel(eye, centre, 2)
        assert eye.magnification > mag0
    finally:
        w.close()
        db.close()


def test_multi_and_16_are_an_option_off_at_first(app, tmp_path, demo_dir, import_and_wait):
    """0.13.17: Simple is the view of several photos. [Multi] (보기 → Multi · Ctrl+2) and 16장 보기 are there
    only with 설정 → 화면 · 툴바 → Multi · 16장 보기 사용 on — off, a patient opens on Simple whatever 환자를
    열면 says; the 영상 처리 buttons unchecked there leave the toolbar. An older setting that opened on 16장
    보기 keeps the option on."""
    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.dialogs import SettingsDialog
    from fundusview.ui.main_window import GRID_MODE, MainWindow

    def settings(**kw):
        return Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                        watch_on_startup=False, auto_detect=False, **kw)

    assert settings(multi_view=False).multi_view is False
    s = settings(multi_view=False, open_view=GRID_MODE, ui_version=MainWindow.UI_VERSION)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.resize(1400, 900)
        w.show()
        import_and_wait(app, w, [demo_dir / "RetiCam"])
        assert not w.acts["view:multi"].isVisible() and not w.view_acts["multi"].isVisible()
        assert w.tb_cmd.widgetForAction(w.acts["view:multi"]).isHidden()
        assert not w._grid_mode()
        w._select_patient_ref(db.find_patient("PID20260310-0A1B2C3D")["id"])
        app.processEvents()
        assert w._tab() != "grid"                       # Simple, although 환자를 열면 says 16장 보기
        # the settings window: the option, and the buttons of the 영상 처리 toolbar
        dlg = SettingsDialog(s, w)
        assert not dlg.multi_view.isChecked() and not dlg.open_view.isEnabled()
        assert "tool:cd_length" not in dlg.tool_checks and dlg.tool_checks["negative"].isChecked()
        dlg.multi_view.setChecked(True)
        assert dlg.open_view.isEnabled()
        dlg.tool_checks["negative"].setChecked(False)
        dlg.apply()
        dlg.deleteLater()
        assert s.multi_view is True and s.hidden_tools == ["negative"]
        w._apply_buttons()
        assert w.acts["view:multi"].isVisible() and w.view_acts["multi"].isVisible() and w._grid_mode()
        assert not w.acts["negative"].isVisible() and w.acts["chan:redfree"].isVisible()
        assert "tool:cd_length" not in [a.data() for a in w.tb_proc.actions()]
        assert w.tb_proc.widgetForAction(w.acts["tool:cd_length"]) is None      # C/D: Glaucoma → 디스크 C/D
    finally:
        w.close()
        db.close()
    # an older setting (before 11) that opened on 16장 보기: the option stays on; one on Simple: off
    for view, on in ((GRID_MODE, True), ("odos", False)):
        old = settings(multi_view=False, open_view=view, ui_version=10)
        db = Database(tmp_path / f"lib{on}" / "fundus.db")
        w = MainWindow(old, db)
        try:
            assert old.multi_view is on and old.ui_version == MainWindow.UI_VERSION
        finally:
            w.close()
            db.close()


def test_pano3d_scans_left_to_right_and_goes_in(app, tmp_path, demo_dir, import_and_wait):
    """0.13.49: [파노라마 3D] — from outside, 가로 단면 with the 좌우 field of view, the slit left to right, then
    in through the cornea (내부); ▾ the photo beside the eye or the eye alone. [3D] just opens the eye. The
    slit's way chosen before is kept; a touch stops it."""
    from PySide6.QtCore import Qt

    from fundusview.config import Settings, WatchFolder
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(demo_dir))], watch_on_startup=False)
    assert s.pano3d_side
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.resize(1400, 900)
        w.show()
        import_and_wait(app, w, [demo_dir / "RetiCam"])
        w._select_patient_ref(db.find_patient("PID20260310-0A1B2C3D")["id"])
        app.processEvents()
        w.thumbs.setCurrentRow(0)
        w._on_slit_dir("down")
        w._go("all")                                                           # (Detail: one photo)
        w._on_action("view3d")                                                 # [3D]: the eye, nothing plays
        _wait(app, lambda: False, timeout=0.6)
        assert w._tab() == "3d" and not w._show.playing
        w._go("all")
        w._on_action("pano3d")
        assert _wait(app, lambda: w._show.playing, timeout=5.0)
        assert w.scan_photo.isVisible()                                        # (the photo on the right)
        assert w.acts["pano3d"].isChecked() and not w.acts["view3d"].isChecked()   # (0.13.50: its button lit)
        show, eye = w._show, w.eye3d
        assert show.direction == "right" and not show.turn_after and show.first().stage == "hsection"
        mid = show.frame(sum(show.T_SCAN) / 2)
        assert mid.phase == "scan" and mid.half == 1.0 and mid.fov_alpha == 1.0
        # all scanned: the section closes, the eye turns to the front, then in
        show._timer.stop()
        show._apply(show.frame(show.total))
        show.playing = False
        show.finished.emit()
        assert show.direction == "down" and show.turn_after                    # as the viewer had it
        # (0.13.59: one move from above the section into the eye — here, without motion, there at once)
        assert not w._tween.active() and eye.mode == "inside"
        assert eye.journey_on() and eye.section_axis == "v" and eye.half == 0.0
        assert eye.fx_vignette == 0.0 and eye.fx_glow == 0.0 and eye.dark == 0.0
        eye.journey_end()
        # a touch while it plays: it stops, nothing goes in
        w._play_intro3d()
        assert show.playing
        eye.interacted.emit()
        assert not show.playing and show.direction == "down" and show.turn_after
        # ▾ 안구만: the same, without the photo beside the eye (kept for the next time, ticked in the menu)
        w._on_action("pano3d_alone")
        assert _wait(app, lambda: show.playing, timeout=5.0)
        assert not s.pano3d_side and not w.scan_photo.isVisible()
        # (안저 사진 나란히 · 안구만 · 반복 재생 · 중심각 좌우 · 상하 · 둘 다 · 동영상으로 저장)
        ticks = [a.isChecked() for a in w.menus["pano3d"].actions() if not a.isSeparator()]
        assert ticks == [False, True, False, True, False, False, False]
        show.stop()
        # 0.13.82 ▾ 중심각 상하 + 좌우: each on its own eye at once — 상하 (세로 단면) on a second eye on the
        # left, 좌우 on the 3D eye — kept and ticked; a touch stops both
        assert s.pano3d_axes == "h"
        w._on_action("pano3d_ax_hv")
        assert _wait(app, lambda: show.playing, timeout=5.0)
        twin, tshow = w.eye3d_twin, w._show_twin
        assert s.pano3d_axes == "hv" and show.direction == "right" and show.first().stage == "hsection"
        assert w._twin_on() and tshow.playing and tshow.direction == "down" and tshow.first().stage == "section"
        assert tshow.started == show.started and not w.scan_photo.isVisible()            # (in step)
        assert w.split3d.indexOf(twin) == 0 and twin.geometry().right() < eye.geometry().left()
        assert abs(twin.width() - eye.width()) <= 2 and twin._rgba is eye._rgba
        assert "두 안구에서 함께" in w.lbl_status.text()
        ticks = [a.isChecked() for a in w.menus["pano3d"].actions() if not a.isSeparator()]
        assert ticks[3:6] == [False, False, True]
        twin.interacted.emit()                                                 # the second eye touched
        assert not show.playing and not tshow.playing and show.direction == "down"
        w._on_action("pano3d_ax_hv")                                           # to its end: the 3D eye goes in
        assert _wait(app, lambda: show.playing, timeout=5.0) and tshow.playing
        show._timer.stop()
        show._apply(show.frame(show.total))
        show.playing = False
        show.finished.emit()
        assert not tshow.active() and eye.journey_on()
        assert _wait(app, lambda: not w._twin_on(), timeout=3.0)               # (its pane narrows away)
        eye.journey_end()
        w._on_action("pano3d_ax_v")                                            # 상하 alone: one eye, down
        assert _wait(app, lambda: show.playing, timeout=5.0)
        assert show.direction == "down" and not show.turn_after and not w._twin_on()
        show.stop()
        w.set_pano3d_axes("h")
        assert _wait(app, lambda: show.playing, timeout=5.0) and show.direction == "right"
        show.stop()
        w._on_action("view3d")                                                 # [3D] from it: the plain eye
        assert w._tab() == "3d" and w.acts["view3d"].isChecked() and not w.acts["pano3d"].isChecked()
        w._go("all")
        assert not w.acts["pano3d"].isChecked() and not w.acts["view3d"].isChecked()
        # 0.13.53: played to its end (in the eye, the photo beside it), then Detail → [3D]: the plain eye
        # from outside again, the photo beside it as before — nothing of the panorama left
        side_before = w.c_side3d.isChecked()
        w._on_action("pano3d_side")
        assert _wait(app, lambda: show.playing, timeout=5.0) and w.scan_photo.isVisible()
        show._timer.stop()
        show._apply(show.frame(show.total))
        show.playing = False
        show.finished.emit()
        eye.journey_scrub(1.0)
        eye.journey_end()
        assert eye.mode == "inside" or w.r_in.isChecked()
        w._go("all")
        w._on_action("view3d")
        app.processEvents()
        assert w._tab() == "3d" and w.acts["view3d"].isChecked() and not w.acts["pano3d"].isChecked()
        assert eye.mode == "outside" and w.r_out.isChecked() and not eye.journey_on()
        assert eye.scan is None and w.c_side3d.isChecked() == side_before and w._pre_pano is None
    finally:
        w.close()
        db.close()


def test_panorama_3d_plays_over_again_until_touched(monkeypatch):
    """파노라마 3D ▾ → 반복 재생 (0.13.53): the round is played again after the way in reaches the retina, until
    the eye is touched or the setting is switched off — kept in the settings, ticked in the ▾."""
    from fundusview.config import Settings
    from fundusview.ui import main_window as mw
    from fundusview.ui.toolbars import MENUS

    assert not Settings().pano3d_loop
    assert "pano3d_loop" in [m[0] for m in MENUS["pano3d"] if m]

    class Eye:
        dark = 0.0
        def __init__(self):
            self.left = 0
        def isVisible(self):
            return True
        def update(self):
            pass
        def journey_leave(self):
            self.left += 1
        def journey_end(self):
            pass

    class Show:
        playing = False

    class Fake:
        PANO_LOOP_PAUSE_MS = 0
        def __init__(self):
            self.settings = Settings(pano3d_loop=True)
            self.settings.save = lambda: None
            self.eye3d, self._show, self.on, self.played = Eye(), Show(), True, 0
            self.lbl_status = type("L", (), {"setText": lambda self, t: None})()
        def _pano_on(self):
            return self.on
        def _play_intro3d(self):
            self.played += 1
        _pano_dark = mw.MainWindow._pano_dark
    f = Fake()
    mw.MainWindow._pano_loop_again(f, started=10.0)
    assert f.played == 1 and f.eye3d.left == 1                         # again, from outside
    assert f.eye3d.dark == 0.0                                         # (through the dark, and lit again)
    f._pano_touch_at = 11.0                                            # touched after the round began: it stays
    mw.MainWindow._pano_loop_again(f, started=10.0)
    assert f.played == 1
    f._pano_touch_at = 0.0
    f.settings.pano3d_loop = False                                     # switched off: it stays
    mw.MainWindow._pano_loop_again(f, started=10.0)
    f.settings.pano3d_loop, f.on = True, False                         # the 3D page left: it stays
    mw.MainWindow._pano_loop_again(f, started=10.0)
    assert f.played == 1
