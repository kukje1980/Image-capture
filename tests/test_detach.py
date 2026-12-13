"""망막박리 (추정, detach.py): the detached part of a photo, its estimated height, the lifted relief sheet,
and the 3D tab's controls."""
import json
import math

import numpy as np
import pytest

from fundusview import demo, detach, placement, relief
from fundusview import projection as proj

SIZE, CIRCLE = (1180, 886), (590.0, 443.0, 443.0 * 0.97)
TMAX = math.degrees(proj.theta_max(176.0, "internal"))
TEAR = (CIRCLE[0] - 0.36 * CIRCLE[2], CIRCLE[1] - 0.60 * CIRCLE[2])     # where paint_detachment puts it


def _photo(detached: bool):
    rgb = demo.synth_fundus(eye="OD", fov_deg=176.0, fov_type="internal", projection="radial", size=SIZE, seed=21,
                            tint=(0.82, 0.45, 0.24), circle=CIRCLE)
    return demo.paint_detachment(rgb, CIRCLE) if detached else rgb


def _grid(rgb):
    return detach.grid(rgb, CIRCLE, TMAX, disc=(722.0, 434.0), fovea=(590.0, 440.0))


def test_the_pale_part_is_suggested_and_a_normal_photo_has_none():
    assert detach.suggest(_grid(_photo(False))) is None
    g = _grid(_photo(True))
    mask = detach.suggest(g)
    assert mask is not None and set(np.unique(mask)) <= {0.0, 1.0}
    share = mask[g.inside()].mean()
    assert 0.15 < share < 0.40
    h, w = mask.shape
    assert mask[int(g.cy - 0.6 * g.R), int(g.cx - 0.6 * g.R)] == 1.0        # up and temporal: detached
    assert mask[int(g.cy + 0.5 * g.R), int(g.cx + 0.5 * g.R)] == 0.0        # down and nasal: attached
    assert mask[int(g.fovea[1]), int(g.fovea[0])] == 0.0                    # the macula is on


def test_the_height_rises_from_the_edge_and_is_said_as_an_estimate():
    g = _grid(_photo(True))
    mask = detach.suggest(g)
    cam = placement.Camera(*CIRCLE, 176.0, "internal", "radial")
    est = detach.estimate(mask, g, [TEAR], cam)
    D = est.D
    assert D.shape == mask.shape and 0.3 < D.max() <= 1.0 and D.min() >= 0.0
    assert D[(mask < 0.5) & g.inside(0.8)].max() < 0.12                      # only where it is detached (blurred edge)
    import cv2
    away = cv2.distanceTransform(np.where(g.inside() & (mask < 0.5), 0, 1).astype(np.uint8), cv2.DIST_L2, 3) / g.ppd
    det = (mask > 0.5) & g.inside(0.85)
    edge, deep = D[det & (away < 3.0)].mean(), D[det & (away > 15.0)].mean()   # degrees from the attached retina
    assert deep > 2.0 * edge and deep > 0.4
    assert D[int(g.cy - 0.70 * g.R), int(g.cx - 0.69 * g.R)] < 0.25 * D.max()   # held at the ora
    assert est.G.min() >= 0.0 and est.G.max() <= 1.0
    ty, tx = int(TEAR[1] / g.step), int(TEAR[0] / g.step)
    assert est.G[ty, tx] < 0.05                                             # 박리 진행 starts at the tear
    assert detach.grow_factor(est.G, 0.0).max() == 0.0 and detach.grow_factor(est.G, 1.0)[mask > 0.5].min() == 1.0
    info = est.info
    assert info.macula == "on" and 3 <= info.hours <= 5 and "시" in info.clock
    assert info.tears and info.tears[0][0] in (10, 11) and 8 < info.tears[0][1] < 16
    said = info.text(0.55)
    assert "황반 붙음" in said and "mm" in said and "열공" in said and said.endswith("추정 · 참고용")
    # the macula under it: said so
    detach.brush(mask, g, 590.0, 440.0)
    assert detach.estimate(mask, g).info.macula == "off"
    assert detach.estimate(np.zeros_like(mask), g) is None


def test_brush_tears_and_what_is_kept_with_the_photo():
    g = _grid(_photo(False))
    mask = np.zeros(g.shape, np.float32)
    detach.brush(mask, g, 300.0, 300.0)
    n = int(mask.sum())
    assert n > 50 and mask[int(300 / g.step), int(300 / g.step)] == 1.0
    detach.brush(mask, g, 5.0, 5.0)                                         # outside the image circle: nothing
    assert int(mask.sum()) == n
    tears = []
    assert detach.toggle_tear(tears, 300.0, 300.0, CIRCLE, TMAX) and len(tears) == 1
    assert not detach.toggle_tear(tears, 304.0, 302.0, CIRCLE, TMAX) and tears == []    # on it: away
    tears = [(300.0, 300.0)]
    meta = detach.to_meta({"pins": [1]}, mask, tears)
    assert meta["pins"] == [1] and json.loads(json.dumps(meta)) == meta
    back, t2 = detach.from_meta(meta, g.shape)
    assert np.array_equal(back, mask) and t2 == [(300.0, 300.0)]
    assert detach.from_meta(meta, (10, 10)) == (None, [])                    # another grid: not this photo's
    assert detach.from_meta({"rd": {"w": 1}}, g.shape) == (None, [])
    detach.brush(mask, g, 300.0, 300.0, erase=True)
    assert "rd" not in detach.to_meta(meta, mask, [])


def test_the_relief_sheet_is_lifted_off_its_bed_and_open_at_the_tear():
    g = _grid(_photo(True))
    mask = detach.suggest(g)
    est = detach.estimate(mask, g, [TEAR])
    cam = placement.Camera(*CIRCLE, 176.0, "internal", "radial")
    H = np.zeros(g.shape, np.float32)
    flat, none = relief.sheet_meshes(H, g.step, CIRCLE, cam, np.eye(3), 0.0, 0.9, 96)
    assert none is None
    lift = relief.Lift(est.D, est.step, 0.55 * detach.MAX_LIFT, (TEAR,), detach.TEAR_DEG * CIRCLE[2] / TMAX)
    (pos, nrm, idx), bed = relief.sheet_meshes(H, g.step, CIRCLE, cam, np.eye(3), 0.0, 0.9, 96, lift)
    r = np.linalg.norm(pos, axis=1)
    assert r.max() <= 0.9 + 1e-5 and r.min() < 0.9 - 0.3 * 0.55 * detach.MAX_LIFT    # lifted into the eye
    assert np.allclose(np.linalg.norm(nrm, axis=1), 1.0, atol=1e-4)
    assert len(idx) < len(flat[2])                                          # open at the tear
    assert bed is not None and np.allclose(np.linalg.norm(bed[0], axis=1), 0.902, atol=1e-4) and len(bed[2]) > 0
    assert len(bed[2]) < len(flat[2])                                       # only under the lifted part
    assert relief.sheet_mesh(H, g.step, CIRCLE, cam, np.eye(3), 0.0, 0.9, 96)[0].shape == flat[0].shape


pytest.importorskip("PySide6")


def test_the_3d_tab_paints_keeps_and_shows_a_detachment(tmp_path):
    import time

    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.demo import write_demo_folder
    from fundusview.ui import icons
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    assert not icons.icon("detach", style="accent").isNull()
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    assert s.rd3d is False and s.rd_height3d == 55
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.resize(1500, 950)
        w.show()
        folder = tmp_path / "demo"
        write_demo_folder(folder)
        w.service.import_paths([str(folder / "RetiCam")])

        def both_eyes_in() -> bool:
            return any({r["laterality"] for r in db.images_for_patient(p["id"]) if r["circle_r"] and r["disc_x"]
                        is not None} >= {"OD", "OS"} for p in db.list_patients())

        t = time.time()
        while time.time() - t < 60 and not both_eyes_in():
            app.processEvents()
            time.sleep(0.02)
        for _ in range(100):
            app.processEvents()
            time.sleep(0.01)
        ref = db.list_patients()[0]["id"]
        w._select_patient_ref(ref)
        w.patient_list.hide()
        row = next(r for r in db.images_for_patient(ref) if r["circle_r"] and r["disc_x"] is not None)
        w.open_large(row["id"])
        w._update_3d()
        app.processEvents()
        eye = w.eye3d
        # off at first: nothing is drawn, the tools wait
        assert not w.c_rd3d.isChecked() and not eye.rd_on and not w.rd_tools["paint"].isEnabled()
        assert w.pop_rd3d is not None and w.b_rd3d.toolTip() == "망막박리 (추정)"
        w.c_rd3d.setChecked(True)
        app.processEvents()
        assert s.rd3d and eye.rd_on and w.rd_tools["paint"].isEnabled()
        assert w._rd_now is not None and w._rd_now["est"] is None            # a normal photo: nothing found
        assert "범위가 없습니다" in w.lbl_rd.text() and not w.b_rd_play.isEnabled()
        assert "rd" not in json.loads(db.get_image(row["id"])["meta_json"] or "{}")
        # 범위 그리기: the brush dragged over the retina (the eye's own signals)
        w.rd_tools["paint"].setChecked(True)
        assert eye.rd_tool == "paint" and not w.rd_tools["erase"].isChecked()
        cx, cy, r = row["circle_cx"], row["circle_cy"], row["circle_r"]
        for k in range(12):
            eye.rdStroke.emit(cx - (0.75 - 0.03 * k) * r, cy - 0.45 * r)
            eye.rdStroke.emit(cx - (0.75 - 0.03 * k) * r, cy - 0.30 * r)
        eye.rdStrokeEnd.emit()
        kept = json.loads(db.get_image(row["id"])["meta_json"])["rd"]
        assert kept["w"] > 0 and kept["mask"] and kept["tears"] == []
        est = w._rd_now["est"]
        assert est is not None and est.D.max() > 0.1 and eye._rd is est
        assert "추정 · 참고용" in w.lbl_rd.text() and "황반 붙음" in w.lbl_rd.text() and w.b_rd_play.isEnabled()
        assert eye.detail != "detailed" or eye.rd_active() or eye._tex is None
        # 높이: only how high it is shown
        before = w.lbl_rd.text()
        w.s_rd_height.setValue(100)
        assert eye.rd_amount == 1.0 and s.rd_height3d == 100 and w.lbl_rd.text() != before
        # 열공 지정: a click on the retina; again on it: away
        w.rd_tools["tear"].setChecked(True)
        assert eye.rd_tool == "tear" and not w.rd_tools["paint"].isChecked()
        eye.rdTear.emit(cx - 0.6 * r, cy - 0.4 * r)
        assert len(json.loads(db.get_image(row["id"])["meta_json"])["rd"]["tears"]) == 1 and "열공" in w.lbl_rd.text()
        assert len(eye._rd_tears) == 1
        # 병변 핀 and the detachment's tools: one at a time
        w.b_pin3d.setChecked(True)
        assert eye.rd_tool is None and not w.rd_tools["tear"].isChecked()
        w.rd_tools["erase"].setChecked(True)
        assert not w.b_pin3d.isChecked() and eye.rd_tool == "erase"
        # another photo has none; back: it is there again
        other = next(r for r in db.images_for_patient(ref) if r["id"] != row["id"] and r["circle_r"])
        w.open_large(other["id"])
        w._update_3d()
        app.processEvents()
        assert w._rd_now["id"] == other["id"] and w._rd_now["est"] is None and eye._rd is None
        w.open_large(row["id"])
        w._update_3d()
        app.processEvents()
        assert w._rd_now["id"] == row["id"] and w._rd_now["est"] is not None and len(w._rd_now["tears"]) == 1
        # ▶ 박리 진행 (animations end at once in the tests): at its end, whole again
        w.b_rd_play.click()
        assert eye.rd_grow == 1.0 and w.b_rd_play.text() == "▶ 박리 진행"
        # 모두 지우기 · off
        w.b_rd_clear.click()
        assert "rd" not in json.loads(db.get_image(row["id"])["meta_json"]) and eye._rd is None
        w.c_rd3d.setChecked(False)
        assert not eye.rd_on and eye.rd_tool is None and w._rd_now is None and w.lbl_rd.text() == ""
    finally:
        w.close()


def _whole_photo(detached: bool, meta=None):
    from fundusview import discpair, measure
    from fundusview.ui.glaucoma_dialog import Photo

    rgb = _photo(detached)
    geo = measure.Geometry(*CIRCLE, fov_deg=176, fov_type="internal", projection="radial")
    disc = (722.0, 434.0)
    return Photo(1, rgb, "OD", disc, discpair.disc_diameter_px(geo, disc, SIZE), (590.0, 440.0), True,
                 "2026-12-12 10:00:00", "176°", True, geo, meta)


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_the_whole_field_3d_lifts_the_detached_retina(app):
    """0.13.62 — 녹내장 분석 → 전체 (전체 안저 3D): [망막박리] lifts the detached part towards the viewer, with the
    range kept with the photo (else the one the photo suggests); the red–cyan picture shows it too."""
    from fundusview import disc3d
    from fundusview.ui.glaucoma_dialog import GlaucomaDialog

    dlg = GlaucomaDialog(_whole_photo(True))
    tab = dlg.disc
    assert not tab.sw_rd.isChecked() and not tab.sw_rd.isEnabled()         # nothing kept: off · 전체 only
    tab.set_mode("whole")
    tab.set_view(0, 0)
    assert tab.sw_rd.isEnabled() and not tab.s_rd.isVisibleTo(tab.panel)
    H0, d0 = tab.whole_heights()
    Z0, plain = H0 * d0, tab.compose()
    tab.sw_rd.setChecked(True)
    assert tab.s_rd.isVisibleTo(tab.panel) and tab.s_rd.value() == 55
    H1, d1 = tab.whole_heights()
    up = H1 * d1 - Z0
    b = tab._whole_base()
    n = b["tex"].shape[0]
    top = 0.55 * detach.MAX_LIFT * b["eye_px"]
    assert up.min() > -1e-3 and 0.5 * top < up.max() <= top + 1e-3         # towards the viewer, at most 높이
    at = lambda fx, fy: up[int(n / 2 + fy * n / 2), int(n / 2 + fx * n / 2)]
    assert at(-0.5, -0.5) > 0.3 * top and at(0.5, 0.5) == pytest.approx(0.0, abs=1e-3)
    assert at(0.0, 0.0) == pytest.approx(0.0, abs=1e-3)                    # the macula is on
    text = tab.hint.text()
    assert text.startswith("망막박리 범위 ") and "황반 붙음" in text and text.endswith("추정 · 참고용")
    assert "망막박리 높이 추정 표시" in tab.note()
    lifted = tab.compose()
    assert lifted.shape == plain.shape and np.abs(lifted.astype(int) - plain.astype(int)).mean() > 0.5
    tab.s_rd.set(100)
    assert (tab.whole_heights()[0] * tab.whole_heights()[1] - Z0).max() == pytest.approx(
        up.max() * 100 / 55, rel=1e-3)
    tab.sw_ana.setChecked(True)
    glasses = tab.compose()
    assert np.abs(glasses[..., 0].astype(int) - glasses[..., 2].astype(int)).mean() > 1.0
    tab.sw_ana.setChecked(False)

    # 단면: the field cut through its middle under the picture — the retina off the wall where it is detached
    assert tab.sw_section.isEnabled() and not tab.s_section.isVisibleTo(tab.panel)
    tab.s_rd.set(55)
    square = tab.compose()
    tab.sw_section.setChecked(True)
    assert tab.s_section.isVisibleTo(tab.panel) and 95 <= tab.s_section.value() <= 175   # through the top: up and temporal
    cut = tab.compose()
    assert cut.shape == (square.shape[0] + 260, square.shape[1], 3)
    sec = tab.section()
    gap = sec["retina"] - sec["wall"]
    half = len(gap) // 2
    assert gap.min() >= 0 and gap[:half].max() > 0.5 * top and gap[half + 20:].max() < 1.0   # the photo's left: lifted
    assert gap.max() * sec["mm"] == pytest.approx(gap.max() / b["eye_px"] * 12.0)
    tab.s_section.set(0)                                                  # the horizontal: below the detachment
    assert (tab.section()["retina"] - tab.section()["wall"]).max() < gap.max()

    # 0.13.65 — a click on the picture puts the cut through that place (its direction kept); a drag turns as before
    from fundusview import disc3d as d3
    tab.sw_auto.setChecked(False)
    tab.set_view(-20, 10)
    tab.s_section.set(150)
    tab.compose()
    middle = tab.section()
    assert middle["at"] is None and tab._section_at is None
    H, depth = tab._whole_shown
    want = (n / 2 - 0.30 * n, n / 2 - 0.22 * n)                           # a place on the detached part
    sx, sy = d3.project(np.float64([want]), H, depth, -20, 10, n, perspective=d3.VIEW_DIST)[0] + 0.5
    tab._press(float(sx), float(sy))
    tab._move(float(sx) + 2, float(sy) + 1)                               # (the hand trembles: still a click)
    tab._release()
    assert tab._section_at == pytest.approx(want, abs=1.5) and (tab.yaw, tab.pitch) == (-20, 10)
    there = tab.section()
    line = d3.section_points(n, 150, through=tab._section_at)
    assert np.hypot(*(line[0] - (n - 1) / 2)) == pytest.approx(np.hypot(*(line[-1] - (n - 1) / 2)), abs=1.0)  # edge to edge
    u, w = (line[-1] - line[0]).astype(float), np.float64(want) - line[0]
    off = (u[0] * w[1] - u[1] * w[0]) / np.hypot(*u)
    assert abs(off) < 1.5 and 0 < there["at"] < there["x"][-1]            # through the place, the place marked
    i = int(np.searchsorted(there["x"], there["at"]))
    assert (there["retina"] - there["wall"])[i] > 0.2 * top               # lifted there
    assert len(there["x"]) == len(middle["x"]) and there["x"][-1] < middle["x"][-1]   # a chord: shorter than the diameter
    assert not np.array_equal(tab.compose(), cut)
    tab._press(float(sx), float(sy))
    tab._move(float(sx) + 60, float(sy))                                  # a drag: the field turns, the cut stays
    tab._release()
    assert tab.yaw == pytest.approx(-20 + 18) and tab._section_at == pytest.approx(want, abs=1.5)
    assert not tab.section_through(n + 40.0, 10.0) and not tab.section_through(2.0, 2.0)   # off the field: no
    # 평행 · 교차 (0.13.69): the two eyes' pictures side by side, 단면 under both; a click on either cuts there
    tab.sw_cross.setChecked(True)
    pair = tab.compose()
    assert pair.shape == (cut.shape[0], 2 * n + d3.STEREO_GAP, 3)
    H, depth = tab._whole_shown
    for slot, eye_yaw in enumerate(d3.stereo_slots("cross", tab.yaw)):
        cx, cy = d3.project(np.float64([want]), H, depth, eye_yaw, tab.pitch, n, perspective=d3.VIEW_DIST)[0] + 0.5
        tab._section_at = None
        assert tab.section_through(float(cx) + slot * (n + d3.STEREO_GAP), float(cy))
        assert tab._section_at == pytest.approx(want, abs=1.5)
    assert not tab.section_through(n + d3.STEREO_GAP / 2, float(cy))          # the gap between: no
    tab.sw_cross.setChecked(False)
    tab.sw_section.setChecked(False)
    assert tab._section_at is None and not tab.section_through(float(sx), float(sy))      # off: the middle next time
    assert tab.compose().shape == square.shape
    tab.sw_rd.setChecked(False)
    assert np.allclose(tab.whole_heights()[0] * tab.whole_heights()[1], Z0) and tab.hint.text() == ""
    assert "망막박리" not in tab.note()

    # the range and a tear kept with the photo (drawn on the 3D tab): on from the start, the tear down on the wall
    g = _grid(_photo(True))
    meta = detach.to_meta({}, detach.suggest(g), [TEAR])
    dlg2 = GlaucomaDialog(_whole_photo(True, meta))
    kept = dlg2.disc
    assert kept.sw_rd.isChecked()
    kept.set_mode("whole")
    est, lift = kept._rd_found()
    assert "열공" in kept.hint.text() and len(est.info.tears) == 1
    k = kept._whole_base()
    tx = int(round((TEAR[0] - k["x0"]) * k["k"])); ty = int(round((TEAR[1] - k["y0"]) * k["k"]))
    assert lift[ty, tx] == pytest.approx(0.0, abs=1e-3) and lift[ty - 60:ty + 60, tx - 60:tx + 60].max() > 0.2

    # a normal photo: nothing found — said so, the surface as it was
    dlg3 = GlaucomaDialog(_whole_photo(False))
    none = dlg3.disc
    none.set_mode("whole")
    Zn = none.whole_heights()[0].copy()
    none.sw_rd.setChecked(True)
    assert "찾지 못했습니다" in none.hint.text() and np.allclose(none.whole_heights()[0], Zn)
    assert disc3d.eye_radius_px(768, math.radians(TMAX), "equidistant") == pytest.approx(384 / math.radians(TMAX), rel=0.01)


def test_the_bottom_button_opens_either_3d_of_the_detachment(tmp_path, monkeypatch):
    """박리 3D (0.13.66): on the 영상 처리 toolbar — straight to 전체 안저 3D with [망막박리] on, or to the 3D
    eye with 박리 입체 on; ▾ chooses, and the button opens the one chosen last."""
    import time

    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.demo import write_demo_folder
    from fundusview.ui import glaucoma_dialog
    from fundusview.ui.main_window import MainWindow
    from fundusview.ui.toolbars import MENUS, PROCBAR

    app = QApplication.instance() or QApplication([])
    keys = [spec[0] for spec in PROCBAR if spec]
    assert keys[keys.index("wide_compare") + 1] == "rd3d"
    assert [k for k, _label in MENUS["rd3d"]] == ["rd3d_whole", "rd3d_eye"]
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    assert s.rd3d_way == "whole"
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.resize(1400, 900)
        w.show()
        act, menu = w.acts["rd3d"], w.menus["rd3d"]
        assert not act.icon().isNull() and w.tb_proc.widgetForAction(act).menu() is menu
        assert [a.isChecked() for a in menu.actions()] == [True, False]
        w.open_rd3d()                                   # no photo yet: said, nothing opened
        assert "사진을 먼저" in w.lbl_status.text()
        folder = tmp_path / "demo"
        write_demo_folder(folder)
        w.service.import_paths([str(folder / "RetiCam")])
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

        opened = []
        monkeypatch.setattr(glaucoma_dialog.GlaucomaDialog, "exec", lambda self: opened.append(self))
        act.trigger()                                   # the way chosen last: the whole field
        dlg = opened[-1]
        assert dlg.tabs.currentWidget() is dlg.disc and dlg.disc.mode == "whole" and dlg.disc.sw_rd.isChecked()
        assert dlg.disc.photo.image_id == row["id"]
        dlg.deleteLater()

        menu.actions()[1].trigger()                     # ▾ 안구 모형: the 3D page, 박리 입체 on — and kept
        app.processEvents()
        assert len(opened) == 1 and w._tab() == "3d" and w.c_rd3d.isChecked() and w.eye3d.detail == "detailed"
        assert s.rd3d_way == "eye" and [a.isChecked() for a in menu.actions()] == [False, True]
        w._go("2d")
        w.c_rd3d.setChecked(False)
        act.trigger()                                   # the button: the eye again
        assert len(opened) == 1 and w._tab() == "3d" and w.c_rd3d.isChecked()
        menu.actions()[0].trigger()
        assert len(opened) == 2 and s.rd3d_way == "whole" and opened[-1].disc.mode == "whole"
        opened[-1].deleteLater()
    finally:
        w.close()
        w.deleteLater()
        db.close()
