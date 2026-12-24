"""의심 부위 자동 표시 (0.13.91, lesions.py · ui/spots.py): the learned lesion model, Detail's third pane under 황반 ·
시신경 유두 and the frames on the big photo, the web page's /api/spots.

The photo of these tests (``tests/data/lesions_idrid59.jpg``) is IDRiD_59 of the Indian Diabetic Retinopathy Image
Dataset (IDRiD, doi:10.21227/H25W98, CC BY 4.0 — Porwal et al.), made smaller; its lesions outlined by the dataset's
graders are ``lesions_idrid59_masks.png`` (one bit a kind: MA 1 · HE 2 · EX 4 · SE 8, at half the photo's size). The
model shipped was fitted without this photo (tools/train_lesions.py --hold IDRiD_59)."""
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from fundusview import lesions, rdnet

DATA = Path(__file__).with_name("data")
BITS = {"MA": 1, "HE": 2, "EX": 4, "SE": 8}


def _photo():
    rgb = np.asarray(Image.open(DATA / "lesions_idrid59.jpg").convert("RGB"))
    masks = np.asarray(Image.open(DATA / "lesions_idrid59_masks.png"))
    return rgb, masks


def test_the_model_is_there_and_reads_a_tile():
    assert lesions.problem() == ""
    conf = lesions.config()
    assert conf["kinds"] == [k.key for k in lesions.KINDS]
    assert conf["ppd"] == lesions.PPD
    assert set(conf["thresholds"]) == set(conf["kinds"])
    out = lesions._forward(np.zeros((lesions.SIDE, lesions.SIDE, 3), np.uint8),
                           np.ones((lesions.WINDOW, lesions.WINDOW), bool))
    assert out.shape == (len(lesions.KINDS), lesions.WINDOW, lesions.WINDOW) and np.isfinite(out).all()


def test_the_lesions_of_a_photo_it_has_not_seen_are_found_where_they_are():
    rgb, masks = _photo()
    circle = rdnet.field_of(rgb)
    spots = lesions.find(rgb, circle, 25.0)          # IDRiD: Kowa VX-10α, 50°
    kinds = {s.kind for s in spots}
    assert len(spots) >= 4
    assert {"EX", "SE"} <= kinds                      # the hard exudates and the cotton-wool spots of this photo
    on = 0
    for s in spots:
        x0, y0 = int(s.x // 2), int(s.y // 2)
        x1, y1 = int((s.x + s.w) // 2) + 1, int((s.y + s.h) // 2) + 1
        on += bool(masks[max(0, y0):y1, max(0, x0):x1].any())     # a frame on a lesion (of any kind)
    assert on >= 0.8 * len(spots)
    for s in spots:                                    # frames in photo pixels, on the photo
        assert 0 <= s.score <= 1 and s.w > 0 and s.h > 0
        assert -40 < s.x < rgb.shape[1] and -40 < s.y < rgb.shape[0]


def test_the_disc_is_left_out_and_nothing_is_found_on_the_drawn_fundus():
    rgb, _ = _photo()
    circle = rdnet.field_of(rgb)
    assert lesions.find(rgb, circle, 25.0, avoid=(circle[0], circle[1], 2 * circle[2])) == []
    from fundusview.demo import synth_fundus
    for seed in (3, 11):
        drawn = synth_fundus(eye="OD", fov_deg=45.0, size=(900, 900), seed=seed)
        assert lesions.find(drawn, rdnet.field_of(drawn), 22.5) == []


def test_spots_near_one_another_are_one_place_to_look():
    S = lesions.Spot
    spots = [S("HE", 100, 100, 10, 10, 0.9), S("MA", 115, 105, 5, 5, 0.7), S("EX", 400, 400, 20, 10, 0.95),
             S("SE", 700, 100, 30, 30, 0.6)]
    groups = lesions.groups(spots, gap=12.0)
    assert [len(g) for g in groups] == [1, 2, 1]                # the most certain group first
    assert groups[0][0].kind == "EX"
    assert lesions.describe(groups[1]) == "출혈 · 미세동맥류"
    assert lesions.bounds(groups[1]) == (100, 100, 20, 10)
    (cx, cy), w = lesions.view_rect(groups[1], px_per_deg=10.0)
    assert (cx, cy) == (110, 105) and w == pytest.approx(lesions.VIEW_MIN_DEG * 10.0)
    out = lesions.summary(spots, px_per_deg=10.0)
    assert [g["kind"] for g in out] == ["EX", "HE", "SE"]
    assert out[1]["kinds"] == "출혈 · 미세동맥류" and out[1]["color"] == "#ff28a0" and len(out[1]["spots"]) == 2
    assert lesions.Spot.from_json(out[1]["spots"][0]) == spots[0]
    # a chain of spots each near the next: cut into frames no wider than ``most`` — each still an enlarged view
    chain = [S("EX", 100 + 25 * k, 100, 20, 20, 0.9 - 0.01 * k) for k in range(8)]
    assert len(lesions.groups(chain, gap=12.0)) == 1
    cut = lesions.groups(chain, gap=12.0, most=80.0)
    assert [len(g) for g in cut] == [3, 3, 2] and all(lesions.bounds(g)[2] <= 80.0 for g in cut)
    assert cut[0][0] is chain[0]                                # from the most certain one
    big = [S("EX", 0, 0, 300, 200, 0.9)]                       # a wide field of exudates: shown round its middle
    (cx, cy), w = lesions.view_rect(big, px_per_deg=10.0)
    assert (cx, cy) == (150, 100) and w == pytest.approx(lesions.VIEW_MAX_DEG * 10.0)


def test_the_pane_steps_through_one_place_a_kind():
    """Twenty haemorrhages are marked, one of them enlarged: ◀ ▶ step through the most certain place of each kind;
    a place clicked on the big photo is shown, and ◀ ▶ go on from its kind."""
    S = lesions.Spot
    gs = [[S("HE", 0, 0, 5, 5, 0.95)], [S("EX", 50, 0, 5, 5, 0.9)], [S("HE", 100, 0, 5, 5, 0.85)],
          [S("HE", 150, 0, 5, 5, 0.8)], [S("SE", 200, 0, 5, 5, 0.7)], [S("EX", 250, 0, 5, 5, 0.6)]]
    reps = lesions.representatives(gs)
    assert reps == [0, 1, 4]
    assert lesions.step(reps, gs, 0, 1) == 1 and lesions.step(reps, gs, 4, 1) == 0 and lesions.step(reps, gs, 0, -1) == 4
    assert lesions.step(reps, gs, 3, 1) == 1 and lesions.step(reps, gs, 5, 1) == 4     # from a clicked one: its kind's
    out = lesions.summary([g[0] for g in gs], px_per_deg=1.0)
    assert [g["rep"] for g in out] == [True, True, False, False, True, False]
    assert out[0]["name"] == "출혈"


SAMPLES = Path(lesions.__file__).with_name("sample_photos")


def test_a_detached_retina_is_one_place_shown_first_and_whole():
    """망막박리 (rdnet, the 3D tab's detachment finder) is one more kind: a photo of a detached retina (RFMiD 2.0, from
    the sample library) gets its range as a place, before any lesion, its enlarged view the whole range; a normal
    photo none."""
    def look(name):
        rgb = np.asarray(Image.open(SAMPLES / name).convert("RGB"))
        circle = rdnet.field_of(rgb)
        return rgb, circle, lesions.find(rgb, circle, 25.0)

    rgb, circle, spots = look("rd_rfmid_folds.jpg")
    rd = [s for s in spots if s.kind == "RD"]
    assert rd and spots[0].kind == "RD"                                     # shown first
    assert sum(s.w * s.h for s in rd) > 0.3 * np.pi * circle[2] ** 2         # a large part of the field
    ppd = circle[2] / 25.0
    gs = lesions.groups(spots, lesions.GROUP_DEG * ppd, lesions.GROUP_MAX_DEG * ppd)
    assert gs[0] == [rd[0]]                                                  # a place of its own
    (cx, cy), side = lesions.view_rect(gs[0], ppd)
    assert side >= max(rd[0].w, rd[0].h) > lesions.VIEW_MAX_DEG * ppd       # the whole range, not 10°
    out = lesions.summary(spots, ppd)
    assert out[0]["name"] == "망막박리" and out[0]["kind"] == "RD" and out[0]["rep"] and out[0]["color"] == "#be78ff"
    for name in ("normal_od.jpg", "dr_proliferative.jpg", "amd_soft_drusen.jpg"):
        assert not [s for s in look(name)[2] if s.kind == "RD"], name
    assert lesions.find(rgb, circle, 25.0, kinds=("EX",)) == [s for s in spots if s.kind == "EX"][:lesions.MAX_SPOTS]
    # marked by its outline (a frame round a range as wide as the photo says nothing) — sent to the web page too
    line = rd[0].outline
    assert line and len(line) >= 4 and out[0]["spots"][0]["outline"]
    xs, ys = [p[0] for p in line], [p[1] for p in line]
    assert rd[0].x - 30 <= min(xs) and max(xs) <= rd[0].x + rd[0].w + 30 and rd[0].y - 30 <= min(ys)
    assert lesions.Spot.from_json(rd[0].to_json()).outline == tuple((round(x, 1), round(y, 1)) for x, y in line)
    from PySide6.QtWidgets import QApplication, QGraphicsPathItem, QGraphicsScene
    from fundusview.ui.spots import SpotMarks
    app = QApplication.instance() or QApplication([])  # noqa: F841
    scene = QGraphicsScene(0, 0, rgb.shape[1], rgb.shape[0])
    marks = SpotMarks(scene)
    for style in ("arrow", "box", "corners", "number"):
        marks.show(gs, 0, True, ppd, style=style)
        paths = [it for it in marks.items if isinstance(it, QGraphicsPathItem)]
        assert 0 in marks.outlines and paths[0].path().elementCount() >= len(line), style   # the outline, any look
        assert marks.hit(*line[0], reach=4.0) == 0                     # on the line: taken
        inner = [g for g in gs[1:] if g[0].kind != "RD"]
        if inner:                                                       # a lesion in the range: that one
            cx_, cy_ = inner[0][0].centre
            assert marks.hit(cx_, cy_, reach=4.0) == gs.index(inner[0])


def test_cells_over_the_threshold_are_joined_into_spots():
    P = np.full((10, 10), -5.0, np.float32)
    P[2:4, 2:5] = 3.0
    P[2, 3] = 6.0
    P[8, 8] = 2.5
    got = lesions.spots_from(P, 2.0)
    assert got == [(2, 2, 4, 5, 6.0), (8, 8, 9, 9, 2.5)]
    assert lesions.spots_from(P, 7.0) == []


# -- Detail: the third pane ------------------------------------------------------------------------------------
pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _window(tmp_path, demo_dir, detail_spots=True):
    from fundusview.config import Settings, WatchFolder
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(demo_dir))], watch_on_startup=False,
                 detail_spots=detail_spots)                   # (병변 자동 판정: off until switched on — 0.13.93)
    db = Database(tmp_path / "lib" / "fundus.db")
    return MainWindow(s, db), db


def _wait(app, cond, timeout: float = 10.0) -> None:
    import time
    end = time.time() + timeout
    while not cond() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    assert cond()


def test_detail_frames_the_spots_and_enlarges_them_under_the_macula_and_the_disc(tmp_path, demo_dir, import_and_wait,
                                                                                monkeypatch):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication, QGraphicsPathItem, QGraphicsRectItem

    asked = []

    def fake_find(rgb, circle, tmax, avoid=None, kinds=None):
        asked.append((rgb.shape, tuple(circle), tmax, avoid))
        cx, cy, r = circle
        return [lesions.Spot("HE", cx - 0.5 * r, cy - 0.3 * r, 0.03 * r, 0.03 * r, 0.93),
                lesions.Spot("MA", cx - 0.47 * r, cy - 0.3 * r, 0.01 * r, 0.01 * r, 0.71),
                lesions.Spot("EX", cx + 0.3 * r, cy + 0.35 * r, 0.05 * r, 0.03 * r, 0.88)]

    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)              # the demo photos are small copies
    monkeypatch.setattr(lesions, "find", fake_find)
    app = QApplication.instance() or QApplication([])
    w, db = _window(tmp_path, demo_dir)
    try:
        w.resize(1500, 950)
        w.show()
        app.processEvents()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.patient_list.hide()
        w._go("all")
        app.processEvents()
        assert w._tab() == "all" and w.current is not None
        # the third pane: under 황반 · 시신경 유두, as wide as they are
        heads = w.ov_heads
        assert set(heads) == {"macula", "zoom", "spot"}
        ys = [heads[k].mapTo(w, QPoint(0, 0)).y() for k in ("macula", "zoom", "spot")]
        assert ys == sorted(ys)
        assert abs(w.ov_spot.width() - w.ov_macula.width()) <= 2
        _wait(app, lambda: bool(w._spot_groups))
        assert asked and asked[-1][2] > 0                          # the photo's own field
        row = w.current
        assert asked[-1][3] is not None and asked[-1][3][:2] == (row["disc_x"], row["disc_y"])   # its disc left out
        # two groups: the haemorrhage with the microaneurysm next to it (the more certain), the exudate
        assert len(w._spot_groups) == 2 and [len(g) for g in w._spot_groups] == [2, 1]
        assert heads["spot"].text().startswith("Suspicious 1/2 · #1")
        assert "출혈" not in heads["spot"].text()                      # the names: only when asked (▾)
        w.act_spot_names.trigger()
        assert w.settings.detail_spot_names and heads["spot"].text().startswith("Suspicious 1/2 · #1 · 출혈 · 미세동맥류")
        w.act_spot_names.trigger()
        assert not w.settings.detail_spot_names and "출혈" not in heads["spot"].text()
        assert w.b_spot_prev.isEnabled() and w.b_spot_next.isEnabled()
        # the pane shows the group (enlarged); the big photo is left alone — no marks until [표시]
        app.processEvents()
        (x, y), _ = w._ov_targets["spot"]
        vis = w.ov_spot.mapToScene(w.ov_spot.viewport().rect()).boundingRect()
        assert vis.contains(QPointF(x, y)) and vis.width() < row["width"] / 3
        assert not w.settings.detail_spot_marks and not w.b_spots.isChecked()
        assert w._spot_marks.items and not any(it.isVisible() for it in w._spot_marks.items)
        # [표시]: outlined arrows (no fill) pointing at the places from outside, the one in the pane stronger; small numbers
        w.b_spots.click()
        assert w.settings.detail_spot_marks and w._spot_marks.style == "arrow"
        arrows = [it for it in w._spot_marks.items if isinstance(it, QGraphicsPathItem)]
        assert len(arrows) == 2 and all(a.isVisible() for a in arrows)
        assert all(a.brush().style() == Qt.BrushStyle.NoBrush for a in arrows)         # the outline only
        assert arrows[0].pen().color().alpha() > arrows[1].pen().color().alpha() > 0      # the pane's stronger
        assert arrows[0].pen().widthF() > arrows[1].pen().widthF()
        nums = [t for a in arrows for c in a.childItems() if c.data(0) == "tag" for t in c.childItems()]
        assert [n.text() for n in nums] == ["1", "2"] and all(n.font().pixelSize() <= 11 for n in nums)
        assert all(n.brush().color() == QColor(255, 255, 255) for n in nums)     # white on a see-through tag
        for a, r in zip(arrows, w._spot_marks.rects):              # nothing drawn over the place itself
            box = w.view2d.mapFromScene(r).boundingRect()
            shape = a.deviceTransform(w.view2d.viewportTransform()).map(a.path()).boundingRect().toRect()
            assert not box.adjusted(2, 2, -2, -2).intersects(shape)
        # ▶: the next place
        w.b_spot_next.click()
        assert heads["spot"].text().startswith("Suspicious 2/2 · #2")
        (x2, y2), _ = w._ov_targets["spot"]
        assert (x2, y2) != (x, y)
        # a click on the first place, or on its arrow: that one again — enlarged at the top of the column
        side = w._ov_side
        assert side.indexOf(w._spot_pane) == 2                   # (under 황반 · 시신경 유두 until a number is chosen)
        w.view2d.fit()
        app.processEvents()
        r0 = w._spot_marks.rects[0]
        pos = w.view2d.mapFromScene(r0.center())
        QTest.mouseClick(w.view2d.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
        app.processEvents()
        assert w._spot_index == 0 and heads["spot"].text().startswith("Suspicious 1/2")
        assert side.indexOf(w._spot_pane) == 0 and w._spot_pane.y() < heads["macula"].mapTo(side, QPoint()).y()
        w.b_spot_next.click()
        arrow0 = [it for it in w._spot_marks.items if isinstance(it, QGraphicsPathItem)][0]
        dev = arrow0.deviceTransform(w.view2d.viewportTransform()).map(arrow0.path())
        assert 20 <= max(dev.boundingRect().width(), dev.boundingRect().height()) <= 40    # screen size, any zoom
        QTest.mouseClick(w.view2d.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         dev.boundingRect().center().toPoint())
        app.processEvents()
        assert w._spot_index == 0
        # ▾ the other looks: corner brackets · a thin frame · the numbers only (remembered)
        w.spot_style_acts["corners"].trigger()
        assert w.settings.detail_spot_style == "corners" and w._spot_marks.style == "corners"
        corners = [it for it in w._spot_marks.items if isinstance(it, QGraphicsPathItem)]
        assert len(corners) == 2 and corners[0].path().elementCount() == 12      # four L's of 3 points
        w.spot_style_acts["box"].trigger()
        frames = [it for it in w._spot_marks.items if isinstance(it, QGraphicsRectItem) and it.data(0) != "tag"]
        assert len(frames) == 2 and frames[0].pen().style() == Qt.PenStyle.SolidLine
        assert frames[1].pen().style() == Qt.PenStyle.DashLine and frames[0].pen().widthF() <= 2.0
        w.spot_style_acts["number"].trigger()
        assert [it.data(0) for it in w._spot_marks.items] == ["tag", "tag"]
        for it, r in zip(w._spot_marks.items, w._spot_marks.rects):     # by the place, not on it
            assert not r.adjusted(1, 1, -1, -1).contains(it.pos())
        w.spot_style_acts["arrow"].trigger()
        # the marks are for the screen: not in a copy / saved / printed picture, and still there after one
        shown = w._rendered()
        w._spot_marks.set_visible(False)
        assert shown == w._rendered()
        w._spot_marks.set_visible(True)
        w._rendered()
        assert all(it.isVisible() for it in w._spot_marks.items)
        # [표시] off again: no marks, the pane back under 황반 · 시신경 유두, and a click on the photo is the photo's
        w.b_spots.click()
        assert not w.settings.detail_spot_marks and not any(it.isVisible() for it in w._spot_marks.items)
        assert side.indexOf(w._spot_pane) == 2
        w.b_spot_next.click()
        QTest.mouseClick(w.view2d.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
        app.processEvents()
        assert w._spot_index == 1 and heads["spot"].text().startswith("Suspicious 2/2")
        # the answer is kept: the photo shown again is not read again
        n = len(asked)
        w._fill_overview()
        app.processEvents()
        assert len(asked) == n and len(w._spot_groups) == 2
        # ▾ 병변 자동 판정 off: the pane gone, nothing worked out, where to switch it on said — and it is remembered
        w.act_spot_find.trigger()
        assert not w.settings.detail_spots and not w._spot_marks.items and not w._spot_pane.isVisible()
        assert "설정" in w.lbl_status.text() and not w.ov_spot.has_image()
        w._set_spots(True)                                       # (as 설정 → 화면 · 툴바 does)
        assert w.settings.detail_spots and w._spot_pane.isVisible() and len(w._spot_groups) == 2
        assert w.act_spot_find.isChecked() and w.ov_spot.has_image()
        # off Detail: the marks go with the pane
        w.b_spots.click()
        assert any(it.isVisible() for it in w._spot_marks.items)
        w._go("3d")
        app.processEvents()
        assert not any(it.isVisible() for it in w._spot_marks.items)
    finally:
        w.close()


def test_no_photo_is_judged_until_it_is_switched_on(tmp_path, demo_dir, import_and_wait, monkeypatch):
    """병변 자동 판정 (0.13.93) is an option, off at first: Detail shows 황반 · 시신경 유두 only and no model reads a
    photo; 설정 → 화면 · 툴바 switches it on and off at once, and a settings file of before starts with it off."""
    from PySide6.QtWidgets import QApplication

    from fundusview import diseasenet
    from fundusview.config import Settings
    from fundusview.ui.dialogs import SettingsDialog
    from fundusview.ui.main_window import MainWindow

    read = []
    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)              # the demo photos are small copies
    monkeypatch.setattr(lesions, "find", lambda *a, **k: read.append("places") or [])
    monkeypatch.setattr(lesions, "problem", lambda: read.append("model") or "")
    monkeypatch.setattr(diseasenet, "find", lambda *a, **k: read.append("diseases") or [])
    assert Settings().detail_spots is False
    app = QApplication.instance() or QApplication([])
    w, db = _window(tmp_path, demo_dir, detail_spots=False)
    try:
        w.resize(1400, 900)
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.patient_list.hide()
        w._go("all")
        for _ in range(20):
            app.processEvents()
        assert w.ov_macula.isVisible() and w.ov_zoom.isVisible() and w.ov_macula.has_image()
        assert not w._spot_pane.isVisible() and "spot" not in w._ov_targets and not w._spot_marks.items
        two = w.ov_macula.height()
        assert not read                                        # nothing of it was even loaded

        def by_dialog(on):
            dlg = SettingsDialog(w.settings, w)
            try:
                assert dlg.detail_spots.isChecked() is not on
                dlg.detail_spots.setChecked(on)
                old = webtools.settings_snapshot(w.settings)
                dlg.apply()
                w._settings_applied(old)
            finally:
                dlg.deleteLater()
            app.processEvents()
            assert w.settings.detail_spots is on and w._spot_pane.isVisible() is on

        from fundusview import webtools
        by_dialog(True)
        _wait(app, lambda: w.ov_spot.empty_text == "의심 부위를 찾지 못했습니다")
        assert {"places", "diseases"} <= set(read)
        assert w.ov_macula.height() < two and w.ov_spot.height() > 60
        by_dialog(False)
        n = len(read)
        w._fill_overview()
        app.processEvents()
        assert len(read) == n and w.ov_macula.height() == pytest.approx(two, abs=3)
    finally:
        w.close()
        db.close()
    # a settings file of 0.13.91 · 0.13.92, whose default was on
    from fundusview.db import Database
    s = Settings(library_dir=str(tmp_path / "old"), watch_on_startup=False, ui_version=14, detail_spots=True)
    db = Database(tmp_path / "old" / "fundus.db")
    w = MainWindow(s, db)
    try:
        assert s.detail_spots is False and s.ui_version == MainWindow.UI_VERSION >= 15
    finally:
        w.close()
        db.close()


OFF_PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], asked: 0};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}, deviceScaleFactor: 1});
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('request', r => { if (r.url().includes('/api/spots/')) out.asked++; });
  const panes = () => page.evaluate(() => [...document.querySelectorAll('#closeups .cu')].filter(c => c.offsetParent).map(c => {
    const r = c.getBoundingClientRect(); return [c.id, Math.round(r.height)]; }));
  let step = 'start';
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForSelector('#ptable tbody tr');
    await page.dblclick('#ptable tbody tr[data-ref]:has-text("김민수")');
    await page.waitForSelector('#simple .cell');
    step = 'detail';
    await page.click('[data-key="view:detail"]');
    await page.waitForSelector('#detail:not([hidden])');
    await page.waitForTimeout(800);
    out.off = await panes(); out.askedOff = out.asked;
    out.high = await page.evaluate(() => document.querySelector('#closeups').getBoundingClientRect().height);
    step = 'on';
    await page.evaluate(async () => {
      const d = await (await fetch('/api/tool/admin/settings')).json();
      const body = {...d.values, watch_folders: d.watch_folders, detail_spots: true};
      const r = await fetch('/api/tool/admin/save_settings', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
      if (!r.ok) throw new Error(await r.text());
      window.dispatchEvent(new Event('fv-settings'));
    });
    await page.waitForSelector('#cuSpot:not([hidden])');
    await page.waitForTimeout(800);
    out.on = await panes();
  } catch (e) { out.errors.push(step + ': ' + String(e && e.stack || e)); }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def test_the_web_page_judges_no_photo_until_it_is_switched_on(web_served, web_browser, monkeypatch):
    """The page as the viewer (0.13.93): Detail with 황반 · 시신경 유두 only, /api/spots never asked — and the third
    pane once 설정 → 화면 · 툴바 has 병변 자동 판정 on."""
    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)
    monkeypatch.setattr(lesions, "find", lambda *a, **k: [])
    out = web_browser(OFF_PAGE, web_served.base, timeout=300)
    assert not out["errors"], out
    assert [p[0] for p in out["off"]] == ["", ""] and out["askedOff"] == 0, out
    assert sum(p[1] for p in out["off"]) > 0.9 * out["high"], out        # the two fill the column
    assert [p[0] for p in out["on"]] == ["", "", "cuSpot"] and out["asked"] >= 1, out
    assert web_served.settings.detail_spots is True


def test_detail_says_when_there_is_nothing_to_look_at(tmp_path, demo_dir, import_and_wait, monkeypatch):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)              # the demo photos are small copies
    monkeypatch.setattr(lesions, "find", lambda *a, **k: [])
    app = QApplication.instance() or QApplication([])
    w, db = _window(tmp_path, demo_dir)
    try:
        w.resize(1400, 900)
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.patient_list.hide()
        w._go("all")
        _wait(app, lambda: w.ov_spot.empty_text == "의심 부위를 찾지 못했습니다")
        assert not w._spot_groups and not w._spot_marks.items
        assert not w.b_spot_prev.isEnabled() and not w.b_spot_next.isEnabled()
        assert w.ov_heads["spot"].text().startswith("Suspicious")
    finally:
        w.close()


# -- the web page --------------------------------------------------------------------------------------------
def test_the_web_page_reads_the_spots_of_a_photo(web_served, monkeypatch):
    c = web_served
    rows = [r for p in c.db.list_patients() for r in c.db.images_for_patient(p["id"])]
    row = next(r for r in rows if r["disc_x"] is not None)
    calls = []

    def fake_find(rgb, circle, tmax, avoid=None, kinds=None):
        calls.append((tuple(circle), tmax, avoid))
        cx, cy, r = circle
        return [lesions.Spot("SE", cx, cy - 0.4 * r, 0.06 * r, 0.05 * r, 0.8)]

    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)              # the demo photos are small copies
    monkeypatch.setattr(lesions, "find", fake_find)
    got = c.get(f"/api/spots/{row['id']}")
    assert got["problem"] == "" and len(got["groups"]) == 1
    g = got["groups"][0]
    assert g["kinds"] == "면화반" and g["color"] == "#78e6ff" and len(g["box"]) == 4 and len(g["view"]) == 3
    assert calls[0][2] is not None                       # the disc left out, as the viewer does
    c.get(f"/api/spots/{row['id']}")
    assert len(calls) == 1                               # kept
    # a photo too small to read: the page is told why, the model is not run
    monkeypatch.setattr(lesions, "MIN_PPD", 1e6)
    got = c.get(f"/api/spots/{row['id']}")
    assert got["groups"] == [] and "해상도" in got["problem"] and len(calls) == 1


SPOT_PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}, deviceScaleFactor: 1});
  page.on('pageerror', e => out.errors.push(e.message));
  let step = 'start';
  const pane = () => page.evaluate(() => {
    const cu = document.querySelector('#cuSpot'), others = [...document.querySelectorAll('#closeups .cu')].filter(c => c !== cu);
    const btn = [...cu.querySelectorAll('.cu-head button.cu-3d')];
    const box = cu.getBoundingClientRect(), disc = others[1].getBoundingClientRect(), mac = others[0].getBoundingClientRect();
    return {name: cu.querySelector('.cu-name').textContent, msg: cu.querySelector('.cu-msg').hidden ? '' : cu.querySelector('.cu-msg').textContent,
            steps: btn.slice(0, 2).map(x => x.disabled), on: btn[2].getAttribute('aria-pressed'),
            kept: [localStorage.getItem('fv.spots'), localStorage.getItem('fv.spotMarks')],
            under: box.top >= disc.bottom - 1, top: box.bottom <= mac.top + 1, wide: Math.abs(box.width - disc.width) < 2};
  });
  const big = () => page.evaluate(() => {
    const c = document.querySelector('#detailMain canvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    return {w: c.width, h: c.height, px: Array.from(d.filter((v, i) => i % 4 !== 3))};
  });
  // the marks: where the big photo differs from itself without them, in clusters — each cluster's pixel nearest the
  // photo's middle is an arrow's tip (they point in from outside)
  const marks = (a, m) => {
    const G = 6, gw = Math.ceil(a.w / G), gh = Math.ceil(a.h / G), cell = new Map();
    for (let i = 0; i < a.w * a.h; i++) {
      const k = 3 * i;
      if (Math.abs(a.px[k] - m.px[k]) + Math.abs(a.px[k + 1] - m.px[k + 1]) + Math.abs(a.px[k + 2] - m.px[k + 2]) < 40) continue;
      const x = i % a.w, y = (i / a.w) | 0, key = ((y / G) | 0) * gw + ((x / G) | 0);
      if (!cell.has(key)) cell.set(key, []);
      cell.get(key).push([x, y]);
    }
    const seen = new Set(), out = [], cx = a.w / 2, cy = a.h / 2;
    for (const start of cell.keys()) {
      if (seen.has(start)) continue;
      const todo = [start], pts = [];
      seen.add(start);
      while (todo.length) {
        const k = todo.pop(), gx = k % gw, gy = (k / gw) | 0;
        pts.push(...cell.get(k));
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          const n = (gy + dy) * gw + gx + dx;
          if (gx + dx >= 0 && gx + dx < gw && cell.has(n) && !seen.has(n)) { seen.add(n); todo.push(n); }
        }
      }
      if (pts.length < 30) continue;
      pts.sort((p, q) => Math.hypot(p[0] - cx, p[1] - cy) - Math.hypot(q[0] - cx, q[1] - cy));
      out.push({tip: pts[0], n: pts.length});
    }
    return out;
  };
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForSelector('#ptable tbody tr');
    await page.dblclick('#ptable tbody tr[data-ref]:has-text("김민수")');
    await page.waitForSelector('#simple .cell');
    step = 'detail';
    await page.click('[data-key="view:detail"]');
    await page.waitForSelector('#detail:not([hidden])');
    await page.waitForFunction(() => { const c = document.querySelector('#cuSpot'); return c && /Suspicious \d/.test(c.querySelector('.cu-name').textContent); }, null, {timeout: 30000});
    await page.waitForTimeout(400);
    out.first = await pane();
    const plain = await big();
    step = 'next';
    await page.locator('#cuSpot .cu-step').nth(1).click();
    out.next = await pane();
    await page.locator('#cuSpot .cu-step').nth(0).click();
    step = 'marks';
    await page.click('#cuSpot .cu-toggle');
    await page.waitForTimeout(300);
    out.marks = await pane();
    const shown = await big(), found = marks(shown, plain);
    out.found = found.map(f => f.n);
    const r = await page.evaluate(() => document.querySelector('#detailMain canvas').getBoundingClientRect().toJSON());
    out.picked = [];
    out.beforePick = await pane();
    for (const f of found) {
      await page.mouse.click(r.x + f.tip[0], r.y + f.tip[1]);
      await page.waitForTimeout(150);
      out.picked.push((await pane()).name);
    }
    out.afterPick = await pane();
    step = 'step-from-clicked';
    const two = found.findIndex((f, i) => out.picked[i].endsWith('#2'));
    if (two >= 0) {
      await page.mouse.click(r.x + found[two].tip[0], r.y + found[two].tip[1]);
      await page.waitForTimeout(150);
      await page.locator('#cuSpot .cu-step').nth(1).click();
      out.after = (await pane()).name;
    }
    step = 'names';
    await page.click('#cuSpot .cu-more');
    await page.click('#menu button:has-text("병변 이름 보이기")');
    out.names = (await pane()).name;
    out.namesKept = await page.evaluate(() => localStorage.getItem('fv.spotNames'));
    step = 'style';
    await page.click('#cuSpot .cu-more');
    await page.click('#menu button:has-text("모서리")');
    out.style = await page.evaluate(() => localStorage.getItem('fv.spotStyle'));
    step = 'hide';
    await page.click('#cuSpot .cu-toggle');
    await page.waitForTimeout(300);
    out.hidden = await pane();
    const again = await big();
    out.hiddenDiff = marks(again, plain).length;
    step = 'find off';
    await page.click('#cuSpot .cu-more');
    await page.click('#menu button:has-text("의심 부위 찾기")');
    out.off = await pane();
  } catch (e) { out.errors.push(step + ': ' + String(e && e.stack || e)); }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def test_the_web_page_frames_and_enlarges_the_spots_as_the_viewer(web_served, web_browser, monkeypatch):
    """Detail on the page, as the viewer: a third pane under 황반 · 시신경 유두 stepping through one place a kind
    ("Suspicious 1/2 · #1", no names until asked); the big photo unmarked until [표시] — then outlined arrows,
    a click on one shows that place (a second haemorrhage: "#2"); ▾: the names, the marks' look, finding off."""
    def fake_find(rgb, circle, tmax, avoid=None, kinds=None):
        cx, cy, r = circle
        return [lesions.Spot("HE", cx - 0.5 * r, cy - 0.3 * r, 0.03 * r, 0.03 * r, 0.93),
                lesions.Spot("HE", cx + 0.45 * r, cy - 0.4 * r, 0.03 * r, 0.03 * r, 0.90),
                lesions.Spot("EX", cx + 0.2 * r, cy + 0.45 * r, 0.05 * r, 0.03 * r, 0.88)]

    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)              # the demo photos are small copies
    monkeypatch.setattr(lesions, "find", fake_find)
    web_served.settings.detail_spots = True                   # (병변 자동 판정: an option, 0.13.93)
    out = web_browser(SPOT_PAGE, web_served.base, timeout=300)
    assert not out["errors"], out
    first = out["first"]
    assert first["name"] == "Suspicious 1/2 · #1" and first["msg"] == "", first        # no lesion name by default
    assert first["steps"] == [False, False] and first["on"] == "false" and first["under"] and first["wide"], first
    assert first["kept"][1] is None, first                                              # marks off by default
    assert out["next"]["name"] == "Suspicious 2/2 · #3", out["next"]                    # the second HE is skipped
    assert out["marks"]["on"] == "true" and out["marks"]["kept"][1] == "1", out["marks"]
    assert len(out["found"]) == 3, out                                                  # three marks drawn
    assert out["beforePick"]["under"] and not out["beforePick"]["top"], out["beforePick"]
    assert out["afterPick"]["top"] and not out["afterPick"]["under"], out["afterPick"]  # a number chosen: on top
    assert sorted(out["picked"]) == ["Suspicious #2", "Suspicious 1/2 · #1", "Suspicious 2/2 · #3"], out
    assert out["after"] == "Suspicious 2/2 · #3", out             # ▶ from the clicked HE: the next kind's
    assert out["names"] == "Suspicious 2/2 · #3 · 경성삼출물" and out["namesKept"] == "1", out
    assert out["style"] == "corners", out
    assert out["hidden"]["on"] == "false" and out["hiddenDiff"] == 0, out               # off: the photo alone
    assert out["hidden"]["under"], out["hidden"]                                        # and the pane back below
    off = out["off"]
    assert off["kept"][0] == "0" and "꺼져" in off["msg"] and off["steps"] == [True, True], off


def test_a_small_copy_of_a_photo_is_not_searched(tmp_path, demo_dir, import_and_wait, monkeypatch):
    """The demo photos are small copies (an ultra-wide frame at 3 – 4 px a degree): blown up five times to the
    model's 20 px a degree a microaneurysm is a blur — the pane says why, and the model is not run (it would take
    seconds for nothing). A 45° photo of the same size is searched."""
    from PySide6.QtWidgets import QApplication

    assert lesions.too_coarse(lesions.MIN_PPD) == "" and "해상도" in lesions.too_coarse(3.9)
    asked = []
    monkeypatch.setattr(lesions, "find", lambda *a, **k: asked.append(a) or [])
    app = QApplication.instance() or QApplication([])
    w, db = _window(tmp_path, demo_dir)
    try:
        w.resize(1400, 900)
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w._go("all")
        app.processEvents()
        assert w._spot_ppd < lesions.MIN_PPD
        assert "해상도" in w.ov_spot.empty_text and not w._spot_groups and not w._spot_marks.items
        app.processEvents()
        assert asked == []
    finally:
        w.close()
