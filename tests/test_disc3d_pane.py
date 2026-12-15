"""유두 3D (0.13.68): Detail's 시신경 유두 pane turned as a surface — the [유두 3D] button in its heading, a double
click on it or on the disc of the big photo; nothing of it worked out until asked for (disc3d_pane.py)."""
import os
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SAMPLE = Path(__file__).resolve().parents[1] / "fundusview" / "sample_photos" / "glaucoma_cupped_disc.jpg"


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _settle(app, seconds: float = 0.05) -> None:
    import time
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def test_disc3d_icon_is_drawn_in_every_look(app):
    from fundusview.ui import icons

    assert icons.group_of("disc3d") == "exam" and "disc3d" in icons.TILE_OF
    for look, _name, _tip in icons.STYLES:
        img = icons.icon("disc3d", style=look).pixmap(64, 64).toImage()
        assert not img.isNull()
        assert sum(img.pixelColor(x, y).alpha() > 0 for x in range(0, 64, 2) for y in range(0, 64, 2)) > 60, look


def test_the_view_works_out_nothing_until_shown_and_turns(app, monkeypatch):
    from fundusview import disc3d, imaging
    from fundusview.ui import disc3d_pane
    from fundusview.ui.disc3d_pane import FIELD, PITCH, YAW, Disc3DView

    calls = []
    real = disc3d.height_one_photo
    monkeypatch.setattr(disc3d, "height_one_photo", lambda *a, **k: calls.append(a[2]) or real(*a, **k))
    rgb = imaging.load_rgb(SAMPLE)
    v = Disc3DView()
    v.resize(360, 300)
    try:
        v.set_disc(7, rgb, rgb, (600.0, 500.0), 280.0, "pallor")
        assert v.pending() and calls == []                     # hidden: nothing worked out
        assert v.field() == pytest.approx((600 - FIELD * 140, 500 - FIELD * 140, FIELD * 280))
        v.show()
        v.flush()
        assert calls == ["pallor"] and not v.pending() and v.has_image()
        a = v.picture(160)
        assert a.shape == (160, 160, 3) and a.std() > 5        # the photo on the sheet, not an empty square
        assert (v.yaw, v.pitch) == (YAW, PITCH) and PITCH >= 20  # at a slant
        v.set_view(10, 5)
        b = v.picture(160)
        assert not np.array_equal(a, b)
        v.set_view(500, -500)                                  # turned at most so far
        assert (v.yaw, v.pitch) == (disc3d_pane.LIMIT, -disc3d_pane.LIMIT)
        v.reset_view()
        assert (v.yaw, v.pitch) == (YAW, PITCH) and np.array_equal(v.picture(160), a)
        # the same photo again (another processing): no new shape; the shape is kept per photo
        v.set_disc(7, rgb.copy(), rgb, (600.0, 500.0), 280.0, "pallor")
        v.flush()
        assert calls == ["pallor"]
        # nothing to turn: a note says why
        v.clear("유두 없음")
        assert not v.has_image() and v.picture() is None and v.field() is None
    finally:
        v.close()


def _window(tmp_path, demo_dir, **kw):
    from fundusview.config import Settings, WatchFolder
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(demo_dir))], watch_on_startup=False, **kw)
    db = Database(tmp_path / "lib" / "fundus.db")
    return MainWindow(s, db), db


def test_detail_disc_pane_turns_on_the_button_and_double_clicks(app, tmp_path, demo_dir, import_and_wait,
                                                                 monkeypatch):
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtTest import QTest

    from fundusview import disc3d

    calls = []
    real = disc3d.height_one_photo
    monkeypatch.setattr(disc3d, "height_one_photo", lambda *a, **k: calls.append(a[2]) or real(*a, **k))
    w, db = _window(tmp_path, demo_dir)
    try:
        assert w.settings.detail_disc3d is False                 # off at first
        w.resize(1500, 950)
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.patient_list.hide()
        w._go("all")
        _settle(app)
        assert w._tab() == "all"
        # off: the flat disc, and nothing of the 3D worked out — not on the next photo either
        assert w._ov_disc_stack.currentWidget() is w.ov_zoom and not w.b_disc3d.isChecked()
        assert w.b_disc3d.toolTip() == "Optic Disc 3D" and not w.b_disc3d.icon().isNull()
        w._on_action("next")
        w._on_action("prev")
        _settle(app, 0.3)
        assert calls == []

        # [유두 3D]: the pane turns the disc of the photo shown (the shape as set in 설정 → 일반) — remembered
        w.b_disc3d.click()
        assert w._disc3d_on and w._ov_disc_stack.currentWidget() is w.ov_disc3d and w.settings.detail_disc3d
        w.ov_disc3d.flush()
        assert calls == [w.settings.disc3d_method] and w.ov_disc3d.has_image()
        row = w.current
        disc = QPointF(row["disc_x"], row["disc_y"])
        x, y, side = w.ov_disc3d.field()
        assert QRectF(x, y, side, side).contains(disc)
        roi = w._ov_rois["zoom"]                                  # the frame on the big photo: what is turned
        assert roi.isVisible() and roi.rect().contains(disc)
        assert abs(roi.rect().center().x() - disc.x()) < 2 or roi.rect().width() < side
        assert w.ov_disc3d.picture(96) is not None

        # the next photo: its own disc (once the photos stop changing)
        w._on_action("next")
        assert w.current["id"] != row["id"] and w.ov_disc3d.pending()
        w.ov_disc3d.flush()
        assert len(calls) == 2
        nx, ny, _ = w.ov_disc3d.field()
        assert QRectF(nx, ny, side, side).contains(QPointF(w.current["disc_x"], w.current["disc_y"]))

        # a double click on the turned disc: flat again · on the flat pane: turned again
        QTest.mouseDClick(w.ov_disc3d, Qt.MouseButton.LeftButton, pos=w.ov_disc3d.rect().center())
        assert not w._disc3d_on and w._ov_disc_stack.currentWidget() is w.ov_zoom and not w.b_disc3d.isChecked()
        assert not w.settings.detail_disc3d
        QTest.mouseDClick(w.ov_zoom.viewport(), Qt.MouseButton.LeftButton, pos=w.ov_zoom.viewport().rect().center())
        assert w._disc3d_on and w.b_disc3d.isChecked() and w._tab() == "all"

        # a double click on the disc of the big photo: flat ↔ turned, Detail stays —
        pos = w.view2d.mapFromScene(QPointF(w.current["disc_x"], w.current["disc_y"]))
        QTest.mouseDClick(w.view2d.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        assert not w._disc3d_on and w._tab() == "all"
        QTest.mouseDClick(w.view2d.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        assert w._disc3d_on and w._tab() == "all"
        # … anywhere else on it: back where Detail was opened from, as before
        h, wd = w.view2d._rgb.shape[:2]
        far = QPointF(wd - w.current["disc_x"], h * 0.75)
        QTest.mouseDClick(w.view2d.viewport(), Qt.MouseButton.LeftButton, pos=w.view2d.mapFromScene(far))
        assert w._tab() != "all"
    finally:
        w.close()
        db.close()


def test_disc3d_comes_back_on_and_says_when_there_is_no_disc(app, tmp_path, demo_dir, import_and_wait):
    w, db = _window(tmp_path, demo_dir, detail_disc3d=True)
    try:
        w.resize(1400, 900)
        w.show()
        assert w.b_disc3d.isChecked() and w._ov_disc_stack.currentWidget() is w.ov_disc3d
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.patient_list.hide()
        w._go("all")
        _settle(app)
        w.ov_disc3d.flush()
        assert w.ov_disc3d.has_image()
        # a photo whose disc is not known: no surface, a note how to mark it
        db.update_image(w.current["id"], disc_x=None, disc_y=None)
        w.current = db.get_image(w.current["id"])
        w._fill_overview()
        assert not w.ov_disc3d.has_image() and "시신경유두로 지정" in w.ov_disc3d._note
        assert not w._ov_rois["zoom"].isVisible()
    finally:
        w.close()
        db.close()


def test_cd_is_found_drawn_and_set_by_hand(app):
    """0.13.70: the turned disc carries the C/D — found with the shape, its lines dragged by hand."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from fundusview import glaucoma as G
    from fundusview import imaging
    from fundusview.ui.disc3d_pane import ZOOM, Disc3DView

    rgb = imaging.load_rgb(SAMPLE)
    circle = imaging.detect_circle(rgb)
    x, y, _ = imaging.detect_disc(rgb, circle)
    told, looked = [], []
    v = Disc3DView()
    v.outlined.connect(lambda i, m: told.append((i, m)))
    v.looked.connect(lambda: looked.append(1))
    v.resize(520, 480)
    try:
        assert ZOOM > 1.0 and v.zoom == ZOOM                    # nearer than at first (0.13.68: 0.92)
        v.show()
        v.set_disc(3, rgb, rgb, (x, y), 0.22 * circle[2], "hybrid")
        v.flush()
        auto = v.cd()
        assert auto is not None and 0.3 < auto < 0.9 and not v.by_hand()      # a cupped disc
        m = v.marks()
        assert len(m["disc"]) == len(m["cup"]) == G.RING
        v.grab()
        assert set(v._chips) == {"cd"} and v._beside == ""      # (0.13.78: the number alone, no 자동 · 수평 beside it)

        def at(p):
            return QPoint(int(round(p[0])), int(round(p[1])))

        # a point of the cup dragged outwards: the cup is larger there, and it is told (the photo's own now)
        seen = v._seen(v._lines["cup"])
        top = int(np.argmin(seen[:, 1]))
        QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=at(seen[top]))
        QTest.mouseMove(v, at(seen[top] + (0, -25)))
        QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=at(seen[top] + (0, -25)))
        assert v.by_hand() and v.cd() > auto + 0.02
        assert told and told[-1][0] == 3 and told[-1][1] == v.marks()
        assert (v.yaw, v.pitch) == (-24.0, 30.0)                # (the disc was not turned by it)
        hand = v.cd()

        # the line between two points dragged away from its middle: the whole cup larger
        line = v._seen(G.curve({"pts": v._lines["cup"]}))
        pts = v._seen(v._lines["cup"])
        far = max(range(len(line)), key=lambda i: np.hypot(*(pts - line[i]).T).min())
        mid = v._seen(np.asarray(G.centre({"pts": v._lines["cup"]}))[None, :])[0]
        out = line[far] + (line[far] - mid) * 0.3
        QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=at(line[far]))
        QTest.mouseMove(v, at(out))
        QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=at(out))
        assert v.cd() > hand + 0.03

        # [↺ 자동]: as found again
        v.grab()
        assert "auto" in v._chips and v._beside == "직접 · ↺ 자동"
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=v._chips["auto"].center().toPoint())
        assert not v.by_hand() and v.cd() == pytest.approx(auto) and told[-1] == (3, None)

        # the C/D chip: the lines hidden / shown (the number stays) · hidden: a drag there turns the disc
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=v._chips["cd"].center().toPoint())
        assert not v.lines_on and looked and v.cd() == pytest.approx(auto)
        assert v._under(*v._seen(v._lines["cup"])[0]) is None
        v.show_lines(True)

        # the photo's own lines handed in (as kept by the window): shown as set by hand
        mine = v.marks()
        mine["cup"] = [[x + (px - x) * 0.5, y + (py - y) * 0.5] for px, py in mine["disc"]]
        v.set_disc(3, rgb, rgb, (x, y), 0.22 * circle[2], "hybrid", marks=mine)
        assert v.by_hand() and v.cd() == pytest.approx(0.5, abs=0.02)
        v.set_disc(3, rgb, rgb, (x, y), 0.22 * circle[2], "hybrid", marks={"disc": 1})     # (not lines: as found)
        assert not v.by_hand() and v.cd() == pytest.approx(auto)
    finally:
        v.close()


def test_hand_set_cd_is_kept_with_the_photo_and_the_zoom_remembered(app, tmp_path, demo_dir, import_and_wait):
    import json

    w, db = _window(tmp_path, demo_dir, detail_disc3d=True, detail_disc3d_zoom=1.4, detail_disc3d_lines=False)
    try:
        w.resize(1400, 900)
        w.show()
        assert w.ov_disc3d.zoom == pytest.approx(1.4) and not w.ov_disc3d.lines_on      # as left
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.patient_list.hide()
        w._go("all")
        _settle(app)
        v = w.ov_disc3d
        v.flush()
        first = w.current["id"]
        assert v.has_image() and not v.by_hand()
        assert "cd" not in json.loads(db.get_image(first)["meta_json"] or "{}")

        # the cup put by hand: kept with the photo — there again after another photo, and in a new shape
        m = v.marks()
        cx, cy = np.mean(m["disc"], axis=0)
        v.set_lines(cup=[[cx + (px - cx) * 0.6, cy + (py - cy) * 0.6] for px, py in m["disc"]])
        assert v.by_hand() and v.cd() == pytest.approx(0.6, abs=0.02)
        kept = json.loads(db.get_image(first)["meta_json"])["cd"]
        assert kept == v.marks() and w.current["meta_json"] == db.get_image(first)["meta_json"]
        w._on_action("next")
        v.flush()
        assert w.current["id"] != first and not v.by_hand()
        w._on_action("prev")
        v.flush()
        assert w.current["id"] == first and v.by_hand() and v.cd() == pytest.approx(0.6, abs=0.02)

        # [↺ 자동]: the photo has none of its own any more
        v.auto_lines()
        assert not v.by_hand() and "cd" not in json.loads(db.get_image(first)["meta_json"])

        # the zoom and the lines' switch are remembered
        v.zoom = 1.25
        v.show_lines(True)
        w._save_disc3d_look()
        assert w.settings.detail_disc3d_zoom == pytest.approx(1.25) and w.settings.detail_disc3d_lines
    finally:
        w.close()
        db.close()
