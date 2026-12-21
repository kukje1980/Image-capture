"""망막박리 (추정, detach.py): the detached part of a photo, its estimated height, the lifted relief sheet,
and the 3D tab's controls."""
import json
import math
from pathlib import Path

import numpy as np
import pytest

from fundusview import demo, detach, placement, rdnet, relief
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


def test_the_made_up_detachment_is_the_pale_part_and_a_normal_photo_has_none():
    """The demo's painted detachment is no real one: its range is the pale part (detach.pale_patches — what
    자동으로 찾기 took up to 0.13.70). The tests below take their range from it."""
    assert detach.pale_patches(_grid(_photo(False))) is None
    g = _grid(_photo(True))
    mask = detach.pale_patches(g)
    assert mask is not None and set(np.unique(mask)) <= {0.0, 1.0}
    share = mask[g.inside()].mean()
    assert 0.15 < share < 0.40
    h, w = mask.shape
    assert mask[int(g.cy - 0.6 * g.R), int(g.cx - 0.6 * g.R)] == 1.0        # up and temporal: detached
    assert mask[int(g.cy + 0.5 * g.R), int(g.cx + 0.5 * g.R)] == 0.0        # down and nasal: attached
    assert mask[int(g.fovea[1]), int(g.fovea[0])] == 0.0                    # the macula is on


def test_the_height_rises_from_the_edge_and_is_said_as_an_estimate():
    g = _grid(_photo(True))
    mask = detach.pale_patches(g)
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
    mask = detach.pale_patches(g)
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


# -- 0.13.71: 자동으로 찾기 is a finder learned from photos of detached retinas (rdnet.py) ---------------------
RD_PHOTO = Path(__file__).parent / "data" / "rd_jsiec.png"     # a rhegmatogenous detachment (JSIEC; 448 px, 45°):
RD_CIRCLE, RD_TMAX = (224.0, 224.0, 224.0), 22.5                # the disc left, the folds down and right (one of the
#                                                                 photos the model was fitted on: this is a test of the
#                                                                 program's path, not of how good the model is —
#                                                                 docs/detach_learn.md has that)
RD_DISC, RD_FOVEA = (66.0, 220.0), (210.0, 228.0)
SAMPLES = Path(rdnet.__file__).parent / "sample_photos"


def _real() -> np.ndarray:
    from PIL import Image
    return np.asarray(Image.open(RD_PHOTO).convert("RGB"))


def test_the_learned_finder_takes_a_real_detachment_and_no_other_photo():
    import io

    from PIL import Image

    from fundusview import imaging
    assert rdnet.problem() == "" and rdnet.MODEL.stat().st_size < 4_000_000
    rgb = _real()
    found = rdnet.find(rgb, RD_CIRCLE, RD_TMAX)
    assert found is not None and found.score > rdnet.SCORE + 0.5
    assert found.score == pytest.approx(rdnet.photo_score(rgb, RD_CIRCLE, RD_TMAX))
    n = found.cells.shape[0]
    assert n == rdnet.WINDOW
    ys, xs = np.nonzero(found.cells)
    assert xs.mean() > 0.55 * n and ys.mean() > 0.55 * n                  # the folds: down and to the right
    # 자동으로 찾기 (detach.suggest): that range on the photo's grid — the upper left and the disc are on
    g = detach.grid(rgb, RD_CIRCLE, RD_TMAX, disc=RD_DISC, fovea=RD_FOVEA)
    mask = detach.suggest(g)
    assert mask is not None and set(np.unique(mask)) <= {0.0, 1.0} and 0.05 < mask[g.inside()].mean() < 0.55
    at = lambda x, y: mask[int(y / g.step), int(x / g.step)]
    assert at(350, 350) == 1.0 and at(330, 300) == 1.0 and at(120, 120) == 0.0 and at(*RD_DISC) == 0.0
    info = detach.estimate(mask, g).info
    assert 1 <= info.hours <= 9 and info.text(0.55).endswith("추정 · 참고용")
    # the photo as a camera keeps it (JPEG), and turned over: still found, the range with it
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="JPEG", quality=80)
    packed = np.asarray(Image.open(io.BytesIO(buf.getvalue())).convert("RGB"))
    assert rdnet.find(packed, RD_CIRCLE, RD_TMAX) is not None
    turned = rdnet.find(np.ascontiguousarray(rgb[::-1]), RD_CIRCLE, RD_TMAX)
    assert turned is not None and np.nonzero(turned.cells)[0].mean() < 0.45 * n
    # photos without a detachment: nothing — a normal eye, other diseases (photos the model was not fitted
    # on: Wikimedia's), the drawn fundus
    for name in ("normal_od.jpg", "normal_os.jpg", "dr_proliferative.jpg", "dr_prp_laser.jpg", "amd_soft_drusen.jpg",
                 "rvo_central.jpg", "rao_cherry_red_1.jpg", "htn_retinopathy.jpg"):
        photo = np.asarray(Image.open(SAMPLES / name).convert("RGB"))
        c = imaging.detect_circle(photo)
        assert detach.suggest(detach.grid(photo, c, 22.5)) is None, name
        assert rdnet.photo_score(photo, c, 22.5) < rdnet.SCORE - 1.0, name
    assert detach.suggest(_grid(_photo(False))) is None
    # 0.13.84: the drawn fundus with its painted detachment (pale, folded, the upper temporal retina): found
    # there — and only there (0.13.71 took the drawing for nothing). 0.13.92's head (fitted without JSIEC) takes a
    # smaller part of it (24 % of the painted cells, 0.13.84 over 30 %) and still nothing outside it
    painted, plain = _photo(True), _photo(False)
    g = _grid(painted)
    mask = detach.suggest(g)
    assert mask is not None
    changed = np.abs(painted.astype(np.int16) - plain.astype(np.int16)).max(axis=2) > 12
    on = changed[(np.arange(mask.shape[0])[:, None] * g.step).astype(int).clip(0, changed.shape[0] - 1),
                 (np.arange(mask.shape[1])[None, :] * g.step).astype(int).clip(0, changed.shape[1] - 1)]
    assert mask[on].mean() > 0.15 and mask[~on & g.inside()].mean() < 0.02


# 0.13.84: the head was fitted anew on three sets (JSIEC · RFMiD 2.0 · the Eye Disease Image Dataset's detachments
# and healthy eyes), drawn six ways each, colours and camera included; 0.13.92 without JSIEC (its licence is not
# clear — a test set only: rd_jsiec.png is a photo the head has not seen) — docs/detach_learn.md
RD_MORE = ("rd_rfmid_folds.png", "rd_rfmid_total.png", "rd_rfmid_bullous.png")
#                                  RFMiD 2.0 (CC BY 4.0; 448 px, 45°): a dark, bluish camera — folds everywhere ·
#                                  a total detachment, folds round the disc · a bullous fold across the top.
#                                  0.13.71 saw the first two not (scores 2.2 · 2.0) and the third just (3.5).


def _pseudo_colour(rgb: np.ndarray) -> np.ndarray:
    """A colour photo as a two-laser (red · green) scanning picture draws it: no blue, green as strong as red."""
    x = rgb.astype(np.float32)
    out = np.stack([x[..., 0] * 0.7, np.minimum(x[..., 0] * 0.45 + x[..., 1] * 0.5, 255.0), np.zeros_like(x[..., 0])], axis=2)
    out[rgb.max(axis=2) <= rdnet.LIT] = 0
    return out.astype(np.uint8)


def _dull(rgb: np.ndarray) -> np.ndarray:
    """A dull, dark, bluish camera."""
    x = rgb.astype(np.float32)
    x = (x * 0.5 + x.mean(axis=2, keepdims=True) * 0.5) * np.float32([0.75, 0.85, 1.1])
    x = np.power(np.clip(x / 255.0, 0, 1), 1.2) * 255.0 * 0.85
    x[rgb.max(axis=2) <= rdnet.LIT] = 0
    return x.astype(np.uint8)


def test_detachments_from_another_camera_and_in_other_colours_are_found_too():
    from PIL import Image
    for name in RD_MORE:
        rgb = np.asarray(Image.open(RD_PHOTO.with_name(name)).convert("RGB"))
        found = rdnet.find(rgb, RD_CIRCLE, RD_TMAX)
        assert found is not None and found.score > rdnet.SCORE, (name, rdnet.photo_score(rgb, RD_CIRCLE, RD_TMAX))
        g = detach.grid(rgb, RD_CIRCLE, RD_TMAX)
        mask = detach.suggest(g)
        assert mask is not None and 0.05 < mask[g.inside()].mean() < 0.8, name
    rgb = _real()
    n = rdnet.WINDOW
    for how in (_pseudo_colour, _dull):                        # the JSIEC detachment, drawn as other cameras draw
        found = rdnet.find(how(rgb), RD_CIRCLE, RD_TMAX)
        assert found is not None and found.score > rdnet.SCORE, (how.__name__, rdnet.photo_score(how(rgb), RD_CIRCLE, RD_TMAX))
        ys, xs = np.nonzero(found.cells)
        assert xs.mean() > 0.5 * n and ys.mean() > 0.5 * n, how.__name__    # (and at the same place: down and right)
    # the normal eyes, drawn so, are still nothing
    for name in ("normal_od.jpg", "normal_os.jpg"):
        photo = np.asarray(Image.open(SAMPLES / name).convert("RGB"))
        from fundusview import imaging
        c = imaging.detect_circle(photo)
        for how in (_pseudo_colour, _dull):
            assert rdnet.photo_score(how(photo), c, 22.5) < rdnet.SCORE, (name, how.__name__)


def _wide(at=None):
    """A drawn 176° fundus (a normal one) with the real detachment's photo laid in, its middle ``at`` (parts of
    the image circle's radius from the middle) — at the size it has on such a photo."""
    import cv2
    size, circle = (2360, 1772), (1180.0, 886.0, 860.0)
    rgb = demo.synth_fundus(eye="OD", fov_deg=176.0, fov_type="internal", projection="radial", size=size, seed=21,
                            tint=(0.82, 0.45, 0.24), circle=circle)
    if at is not None:
        side = int(round(rdnet.SIDE * 2.0 * circle[2] / (2.0 * TMAX * rdnet.PPD)))
        tile = cv2.resize(_real(), (side, side), interpolation=cv2.INTER_AREA)
        lit = cv2.erode((tile.mean(axis=2) > 20).astype(np.uint8), np.ones((9, 9), np.uint8))
        a = cv2.GaussianBlur(lit.astype(np.float32), (0, 0), 4)[..., None]
        x0 = int(round(circle[0] + at[0] * circle[2] - side / 2))
        y0 = int(round(circle[1] + at[1] * circle[2] - side / 2))
        part = rgb[y0:y0 + side, x0:x0 + side].astype(np.float32)
        rgb[y0:y0 + side, x0:x0 + side] = (part * (1.0 - a) + tile * a).astype(np.uint8)
    return rgb, circle


def test_on_a_wide_photo_the_detachment_is_looked_for_in_every_part_but_not_taken_from_the_middle_alone():
    """A 176° photo is read in 45° windows (the field the model learned): a detachment in the periphery is
    found where it is; a normal wide photo has none — and what looks like one in the posterior pole alone is
    not taken (0.13.68 lifted the bright middle of a normal photo)."""
    fovea, disc = (1180.0, 880.0), (1444.0, 868.0)
    rgb, circle = _wide()
    assert detach.suggest(detach.grid(rgb, circle, TMAX, disc=disc, fovea=fovea)) is None
    for at in ((-0.50, 0.38), (0.30, -0.55)):
        rgb, circle = _wide(at)
        g = detach.grid(rgb, circle, TMAX, disc=disc, fovea=fovea)
        mask = detach.suggest(g)
        assert mask is not None, at
        ys, xs = np.nonzero(mask)
        # the folds lie down and right of the laid-in photo's middle, within it
        mx, my = (xs.mean() - g.cx) / g.R, (ys.mean() - g.cy) / g.R
        assert at[0] < mx < at[0] + 0.26 and at[1] < my < at[1] + 0.26, (at, mx, my)
        assert 0.008 < mask[g.inside()].mean() < 0.06
        assert mask[int(g.fovea[1]), int(g.fovea[0])] == 0.0 and detach.estimate(mask, g).info.macula == "on"
    rgb, circle = _wide((0.0, 0.0))                                           # in the posterior pole only
    assert rdnet.photo_score(rgb, circle, TMAX) > rdnet.SCORE
    assert detach.suggest(detach.grid(rgb, circle, TMAX, disc=disc, fovea=fovea)) is None


def test_without_the_model_nothing_is_found_and_it_is_said_why(monkeypatch, tmp_path):
    assert detach.finder_problem() == ""
    monkeypatch.setattr(rdnet, "_net", None)
    monkeypatch.setattr(rdnet, "_error", "")
    monkeypatch.setattr(rdnet, "MODEL", tmp_path / "none.onnx")
    assert "FileNotFoundError" in rdnet.problem() and detach.finder_problem() == rdnet.problem()
    rgb = _real()
    assert rdnet.find(rgb, RD_CIRCLE, RD_TMAX) is None
    assert detach.suggest(detach.grid(rgb, RD_CIRCLE, RD_TMAX)) is None


def test_the_model_goes_into_the_windows_build():
    spec = (Path(__file__).parents[1] / "fundus_viewer.spec").read_text(encoding="utf-8")
    assert '("fundusview/rd_model", "fundusview/rd_model")' in spec and rdnet.MODEL.parent.name == "rd_model"


def test_a_range_the_old_rule_kept_by_itself_is_looked_for_anew():
    """0.13.68 kept what its 자동으로 찾기 took (the pale part) with the photo at once — on a normal photo the
    bright middle. Such a range, never corrected, is not shown any more (detach.stale); one the user corrected,
    marked a tear on, or that 0.13.71 kept, stays."""
    g = _grid(_photo(True))
    pale = detach.pale_patches(g)
    now = detach.to_meta({}, pale, [])
    assert now["rd"]["v"] == detach.KEPT_V and not detach.stale(now, g)
    assert np.array_equal(detach.kept(now, g)[0], pale)

    def before(mask, tears=()):                                            # as 0.13.68 kept it
        meta = detach.to_meta({"pins": [1]}, mask, list(tears))
        del meta["rd"]["v"]
        return meta

    assert detach.stale(before(pale), g) and detach.kept(before(pale), g) == (None, [])
    assert detach.from_meta(before(pale), g.shape)[0] is not None          # (it is still in the photo's data)
    assert not detach.stale(before(pale, [TEAR]), g)                        # a tear marked on it: the user's
    fixed = pale.copy()
    detach.brush(fixed, g, CIRCLE[0] - 0.6 * CIRCLE[2], CIRCLE[1] - 0.6 * CIRCLE[2], erase=True)   # one dab of 지우개
    assert not detach.stale(before(fixed), g) and np.array_equal(detach.kept(before(fixed), g)[0], fixed)
    drawn = np.zeros(g.shape, np.float32)
    detach.brush(drawn, g, 300.0, 300.0)
    assert not detach.stale(before(drawn), g)
    assert not detach.stale({}, g) and not detach.stale(before(drawn), _grid(_photo(False)))
    assert not detach.stale(before(pale), _grid(_photo(False)))            # (a photo without a pale part)


pytest.importorskip("PySide6")


def test_the_3d_tab_paints_keeps_and_shows_a_detachment(tmp_path, monkeypatch):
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
        # 0.13.71 — what 0.13.68 kept by itself for this photo (the pale part: on a normal photo the bright
        # middle) is not shown: 박리 입체 looks anew, and as the photo shows no detachment it is taken away;
        # 창백한 곳 잡기 takes the pale part when asked for
        from fundusview.ui import main_window as MW
        with monkeypatch.context() as m:
            w.c_rd3d.setChecked(True)
            g0 = eye.detach_grid()[0]
            w.c_rd3d.setChecked(False)
            blob = np.zeros(g0.shape, np.float32)
            for k in range(7):
                detach.brush(blob, g0, (g0.cx + (0.1 * k - 0.3) * g0.R) * g0.step, (g0.cy - 0.3 * g0.R) * g0.step)
            m.setattr(detach, "pale_patches", lambda g: blob.copy() if g.shape == blob.shape else None)
            was = detach.to_meta({}, blob, [])
            del was["rd"]["v"]
            db.update_image(row["id"], meta_json=json.dumps(was))
            other = next(r for r in db.images_for_patient(ref) if r["id"] != row["id"] and r["circle_r"])
            for i in (other["id"], row["id"]):                              # (away and back: read again)
                w.open_large(i)
                w._update_3d()
                app.processEvents()
            assert "rd" in json.loads(w.current["meta_json"])
            said = []
            m.setattr(w._where, "say", lambda text, hold=0.0: said.append(text))
            w.c_rd3d.setChecked(True)
            app.processEvents()
            assert w._rd_now["est"] is None and eye._rd is None and MW.RD_NONE_OLD in said, said
            assert "rd" not in json.loads(db.get_image(row["id"])["meta_json"] or "{}")
            assert w.b_rd_pale.isEnabled() and "0.13.70" in w.b_rd_pale.toolTip()
            w.b_rd_auto.click()
            assert said[-1] == MW.RD_NONE and w._rd_now["est"] is None        # (nothing left to take away)
            w.b_rd_pale.click()
            assert w._rd_now["est"] is not None and np.array_equal(w._rd_now["mask"], blob) and "창백한 곳" in said[-1]
            kept = json.loads(db.get_image(row["id"])["meta_json"])["rd"]
            assert kept["v"] == detach.KEPT_V and not detach.stale({"rd": kept}, g0)
            m.setattr(detach, "finder_problem", lambda: "FileNotFoundError: detach.onnx")
            w.b_rd_auto.click()
            assert said[-1] == MW.RD_NO_MODEL and w._rd_now["est"] is not None   # (the range stays)
            w.b_rd_clear.click()
            w.c_rd3d.setChecked(False)
            assert "rd" not in json.loads(db.get_image(row["id"])["meta_json"] or "{}")
        # off at first: nothing is drawn, the tools wait
        assert not w.c_rd3d.isChecked() and not eye.rd_on and not w.rd_tools["paint"].isEnabled()
        assert w.pop_rd3d is not None and w.b_rd3d.toolTip() == "Retinal Detachment (추정)"
        # 0.13.82: 3D | Detach 3D — two modes of the 3D page; the detachment card is Detach 3D's only
        assert w.b_kind_plain.isChecked() and not w.b_kind_rd.isChecked() and w.b_rd3d.isHidden()
        w.b_kind_rd.click()
        app.processEvents()
        assert w.c_rd3d.isChecked() and w.b_kind_rd.isChecked() and not w.b_rd3d.isHidden()
        assert eye.detail == "detailed"
        w.b_kind_plain.click()
        app.processEvents()
        assert not w.c_rd3d.isChecked() and not eye.rd_on and w.b_rd3d.isHidden() and w.b_kind_plain.isChecked()
        w.c_rd3d.setChecked(True)                       # (the card's switch: the mode follows)
        app.processEvents()
        assert w.b_kind_rd.isChecked() and not w.b_rd3d.isHidden()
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
        assert eye.rd_grow == 1.0 and w.b_rd_play.text() == "▶ Detach 진행"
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


def test_the_whole_field_3d_lifts_the_detached_retina(app, monkeypatch):
    """0.13.62 — 녹내장 분석 → 전체 (전체 안저 3D): [망막박리] lifts the detached part towards the viewer, with the
    range kept with the photo (else the one the photo suggests); the red–cyan picture shows it too."""
    from fundusview import disc3d
    from fundusview.ui.glaucoma_dialog import GlaucomaDialog

    # (the painted detachment is no real one — the learned finder of 0.13.71 rightly passes it by: here the
    # finder is the pale rule the painting was made for)
    monkeypatch.setattr(detach, "suggest", detach.pale_patches)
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
    assert sec["at"] is not None and sec["lo"] <= sec["mark"] <= sec["hi"]   # (0.13.75: through the top itself)
    tab.section_reset()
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
    tab.sw_section.setChecked(False)
    assert tab._section_at is None and not tab.section_through(float(sx), float(sy))      # off: the middle next time
    assert tab.compose().shape == square.shape
    tab.sw_rd.setChecked(False)
    assert np.allclose(tab.whole_heights()[0] * tab.whole_heights()[1], Z0) and tab.hint.text() == ""
    assert "망막박리" not in tab.note()

    # the range and a tear kept with the photo (drawn on the 3D tab): on from the start, the tear down on the wall
    g = _grid(_photo(True))
    meta = detach.to_meta({}, detach.pale_patches(g), [TEAR])
    dlg2 = GlaucomaDialog(_whole_photo(True, meta))
    kept = dlg2.disc
    assert kept.sw_rd.isChecked()
    kept.set_mode("whole")
    est, lift = kept._rd_found()
    assert "열공" in kept.hint.text() and len(est.info.tears) == 1
    k = kept._whole_base()
    tx = int(round((TEAR[0] - k["x0"]) * k["k"])); ty = int(round((TEAR[1] - k["y0"]) * k["k"]))
    assert lift[ty, tx] == pytest.approx(0.0, abs=1e-3) and lift[ty - 60:ty + 60, tx - 60:tx + 60].max() > 0.2

    # a normal photo: nothing found (by the finder itself) — said so, the surface as it was
    monkeypatch.undo()
    dlg3 = GlaucomaDialog(_whole_photo(False))
    none = dlg3.disc
    none.set_mode("whole")
    Zn = none.whole_heights()[0].copy()
    none.sw_rd.setChecked(True)
    assert "찾지 못했습니다" in none.hint.text() and np.allclose(none.whole_heights()[0], Zn)
    assert disc3d.eye_radius_px(768, math.radians(TMAX), "equidistant") == pytest.approx(384 / math.radians(TMAX), rel=0.01)


def test_the_bottom_button_opens_either_3d_of_the_detachment(tmp_path, monkeypatch):
    """박리 3D (0.13.66): on the 영상 처리 toolbar — 안저 입체 (0.13.72: on the photo itself, where it is
    shown — no 녹내장 분석 window any more), or the 3D eye with 박리 입체 on; ▾ chooses, and the button shows the
    one chosen last."""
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
    assert [k for k, *_ in MENUS["rd3d"]] == ["rd3d_whole", "rd3d_eye"]
    assert [x[1] for x in MENUS["rd3d"]] == ["안저 입체", "안구 모양"]        # (0.13.81: the names only)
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
        assert act.isCheckable() and not act.isChecked()
        act.trigger()                                   # the way chosen last: the whole field — on the photo
        app.processEvents()
        pane = w._field3d
        assert not opened and w._tab() == "all" and w._field3d_on and act.isChecked()
        assert pane.host() is w.view2d and pane.isVisible() and pane.geometry() == w.view2d.rect()
        pic = pane.picture()                            # (worked out now, not after the delays)
        eng = pane._engine
        assert pic.shape == (768, 768, 3) and eng.mode == "whole" and eng.sw_rd.isChecked()
        assert eng.photo.image_id == row["id"] and "망막박리" in pane.text()

        menu.actions()[1].trigger()                     # ▾ 안구 모양: the 3D page, 박리 입체 on — and kept
        app.processEvents()
        assert not opened and w._tab() == "3d" and w.c_rd3d.isChecked() and w.eye3d.detail == "detailed"
        assert not w._field3d_on and pane.host() is None and not act.isChecked()    # (the page changed: off the photo)
        assert s.rd3d_way == "eye" and [a.isChecked() for a in menu.actions()] == [False, True]
        w._go("2d")
        w.c_rd3d.setChecked(False)
        act.trigger()                                   # the button: the eye again
        assert not opened and w._tab() == "3d" and w.c_rd3d.isChecked() and not act.isChecked()
        # 0.13.71: the 3D page left, 박리 입체 is off — the plain [3D] shows the eye as it is, not a lifted retina
        w._go("all")
        app.processEvents()
        assert not w.c_rd3d.isChecked() and not w.eye3d.rd_on and not s.rd3d
        w._on_action("view3d")
        app.processEvents()
        assert w._tab() == "3d" and not w.c_rd3d.isChecked() and not w.eye3d.rd_on
        w._go("all")
        s.rd3d = True                                   # (kept on by an older version: not taken up at the start)
        w2 = MainWindow(s, db)
        assert not w2.c_rd3d.isChecked() and not w2.eye3d.rd_on
        w2.close()
        w2.deleteLater()
        menu.actions()[0].trigger()                     # ▾ 안저 입체: from the 3D page — Detail, the photo turned
        app.processEvents()
        assert not opened and s.rd3d_way == "whole" and w._tab() == "all" and w._field3d_on and act.isChecked()
        assert pane.host() is w.view2d and pane.picture().shape == (768, 768, 3)
        act.trigger()                                   # the button again: the flat photo
        assert not w._field3d_on and pane.host() is None and not act.isChecked() and "평면" in w.lbl_status.text()
    finally:
        w.close()
        w.deleteLater()
        db.close()
