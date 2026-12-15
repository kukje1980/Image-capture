"""0.13.83 — Optos (초광각 SLO) photos brought from elsewhere: told by their colours (a red and a green laser, no
blue) or their frame (3900 × 3072), shown with their 200° field instead of 일반 안저카메라's 45°; a piece cut out
of one is put where the device's rim in it says. Ordinary photos stay as they were."""
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from fundusview import demo, imaging, photos, placement
from fundusview.db import Database
from fundusview.profiles import get_profile

SAMPLES = Path(__file__).resolve().parents[1] / "fundusview" / "sample_photos"
PIECE = SAMPLES / "rd_horseshoe_tear.jpg"        # Optos: a piece at the rim (the device's green arc on its right)
NO_RIM = SAMPLES / "rd_round_hole.jpg"           # Optos: a piece of mid-periphery, no rim in it
OPTOS_FRAME = (780, 614)                         # 3900 × 3072 made smaller


def _optos_like(eye="OD", size=OPTOS_FRAME) -> np.ndarray:
    """A synthetic Optos frame: the 200° field across the frame's width, red + green, no blue."""
    w, h = size
    rgb = demo.synth_fundus(eye=eye, fov_deg=200.0, fov_type="internal", projection="equidistant", size=size,
                            circle=(w / 2.0, h / 2.0, w / 2.0), tint=(0.80, 0.62, 0.0))
    rgb = rgb.copy()
    rgb[..., 2] = 0
    return rgb


def test_an_optos_is_told_by_its_colours_and_no_other_camera_is():
    assert imaging.optos_colour(imaging.load_rgb(PIECE)) and imaging.optos_colour(imaging.load_rgb(NO_RIM))
    assert imaging.optos_colour(_optos_like())
    for f in sorted(SAMPLES.glob("*.jpg")):
        if f not in (PIECE, NO_RIM):
            assert not imaging.optos_colour(imaging.load_rgb(f)), f.name   # (amd_geographic_atrophy: no blue, red)
    grey = imaging.load_rgb(SAMPLES / "normal_od.jpg").mean(axis=2, keepdims=True).repeat(3, axis=2).astype(np.uint8)
    assert not imaging.optos_colour(grey)
    assert imaging.optos_size((3900, 3072)) and not imaging.optos_size((4000, 3000))


def test_the_field_of_a_frame_and_of_a_piece_cut_out_of_one():
    # a whole frame: centred, as wide as the frame
    assert imaging.optos_circle(_optos_like()) == pytest.approx((390.0, 307.0, 390.0))
    # a piece: the circle through the device's rim — its centre far to the left of the piece, larger than it
    rgb = imaging.load_rgb(PIECE)
    h, w = rgb.shape[:2]
    cx, cy, r = imaging.optos_circle(rgb)
    assert cx < 0 and 0 < cy < 1.5 * h and r > max(w, h)
    rim = [(x, y) for y in range(0, h, 40) for x in [int(np.flatnonzero(imaging.luminance(
        rgb[y].astype(np.float32)) > 15)[-1])] if x < w - 10]
    assert len(rim) > 10 and all(abs(np.hypot(x - cx, y - cy) - r) < 0.02 * r for x, y in rim)
    # a piece with no rim in it: where it lies, nothing says
    assert imaging.optos_circle(imaging.load_rgb(NO_RIM)) is None
    assert imaging.optos_field(imaging.load_rgb(SAMPLES / "normal_od.jpg")) is None


def _lib(tmp_path):
    from fundusview.config import Settings
    from fundusview.importer import Importer
    s = Settings(library_dir=str(tmp_path / "lib"))
    db = Database(tmp_path / "lib" / "fundus.db")
    return db, Importer(db, s)


def _placed(row):
    cam = photos.camera(row)
    fovea = (row["fovea_x"], row["fovea_y"]) if row["fovea_x"] is not None else None
    disc = (row["disc_x"], row["disc_y"]) if row["disc_x"] is not None else None
    return cam, placement.place(cam, fovea=fovea, disc=disc, laterality=row["laterality"])


def test_an_optos_photo_is_imported_with_its_200_degree_field(tmp_path):
    db, imp = _lib(tmp_path)
    drop = tmp_path / "drop"
    drop.mkdir()
    Image.fromarray(_optos_like("OD")).save(drop / "optos_od.png")
    shutil.copy(PIECE, drop / PIECE.name)
    shutil.copy(NO_RIM, drop / NO_RIM.name)
    shutil.copy(SAMPLES / "normal_od.jpg", drop / "normal_od.jpg")
    try:
        rows = {}
        for f in sorted(drop.iterdir()):
            rows[f.stem] = db.get_image(imp.import_file(f).image_id)
        optos = get_profile("optos")
        # a whole frame: the Optos, its field across the frame, its disc nasal and its macula in the middle
        row = rows["optos_od"]
        assert (row["profile"], row["fov_deg"], row["fov_type"], row["projection"]) == \
            ("optos", 200.0, "internal", "equidistant")
        assert (row["circle_cx"], row["circle_cy"], row["circle_r"]) == pytest.approx((390.0, 307.0, 390.0))
        assert photos.meta_of(row)["raw"]["장비 판단"] == photos.OPTOS_BY_COLOUR
        assert photos.meta_of(row)["profile_name"] == optos.name and photos.field_known(row)
        assert row["laterality"] == "OD" and row["disc_x"] > 390.0 and row["fovea_x"] is not None
        cam, pl = _placed(row)
        assert pl.by == "fovea" and pl.distance_deg == pytest.approx(21.0, abs=4.0)
        assert photos.piece_deg(row) is None
        # the piece at the rim: put out in the periphery, where the rim says — no disc or macula made up in it
        row = rows["rd_horseshoe_tear"]
        assert row["profile"] == "optos" and row["circle_cx"] < 0 and row["circle_r"] > row["width"]
        assert row["disc_x"] is None and row["fovea_x"] is None and row["laterality"] is None
        cam, pl = _placed(row)
        mid = pl.matrix @ cam.direction(row["width"] / 2, row["height"] / 2)
        assert pl.by == "centre" and 65.0 < placement.angle_between(mid, placement.POLE) < 95.0
        assert photos.piece_deg(row) == pytest.approx(placement.angle_between(mid, placement.POLE), abs=0.5)
        # a piece with no rim, and an ordinary photo: as before (일반 안저카메라)
        for name in ("rd_round_hole", "normal_od"):
            row = rows[name]
            assert row["profile"] == "generic" and photos.field_of(row) == 45.0, name
            assert photos.meta_of(row)["optos"] == imaging.OPTOS_CHECK       # (looked at: not again)
            assert not photos.needs_look(row) or row["fovea_x"] is None
        normal = rows["normal_od"]
        assert (normal["circle_cx"], normal["circle_cy"], normal["circle_r"]) == pytest.approx(
            imaging.detect_circle(imaging.load_rgb(SAMPLES / "normal_od.jpg")))
    finally:
        db.close()


def test_optos_photos_imported_before_are_put_right_once_when_first_shown(tmp_path):
    """A photo imported before 0.13.83 as 일반 안저카메라 (45°, the circle and the marks found with it): looked at
    once, when first shown — an Optos photo gets its field and its marks anew (those made by hand stay); a
    field chosen by hand, another camera, an ordinary photo: as they were."""
    db = Database(tmp_path / "fundus.db")
    rgb = imaging.load_rgb(PIECE)
    c = imaging.detect_circle(rgb)

    def add(name, src=PIECE, img=rgb, circle=c, **kw):
        vals = dict(patient_ref=None, exam_date="2024-01-01", laterality="OS", modality="color",
                    file_path=str(src), sha256=name, width=img.shape[1], height=img.shape[0], profile="generic",
                    fov_deg=45.0, fov_type="external", projection="perspective", circle_cx=circle[0],
                    circle_cy=circle[1], circle_r=circle[2], disc_x=340.0, disc_y=544.0, fovea_x=574.0,
                    fovea_y=547.0, meta_json={"sources": {"fov_deg": "profile", "laterality": "fovea-estimate"},
                                              "landmarks": imaging.LANDMARKS_VERSION})
        vals.update(kw)
        return db.insert_image(**vals)

    normal_rgb = imaging.load_rgb(SAMPLES / "normal_od.jpg")
    old = add("old")
    hand = add("hand", meta_json={"sources": {"fov_deg": "profile", "disc": "manual", "laterality": "manual"},
                                  "landmarks": imaging.LANDMARKS_VERSION})
    chosen = add("chosen", meta_json={"sources": {"fov_deg": "manual"}, "landmarks": imaging.LANDMARKS_VERSION})
    other = add("other", profile="kowa_vk2")
    normal = add("normal", src=SAMPLES / "normal_od.jpg", img=normal_rgb, circle=imaging.detect_circle(normal_rgb),
                 disc_x=979.0, disc_y=594.0, fovea_x=600.0, fovea_y=606.0, laterality="OD")
    looked = []

    def load(row):
        looked.append(row["id"])
        return normal_rgb if row["id"] == normal else rgb

    try:
        assert [photos.needs_look(db.get_image(i)) for i in (old, hand, chosen, other, normal)] == \
            [True, True, False, False, True]
        for i in (old, hand, chosen, other, normal):
            photos.ensure_fovea(db, db.get_image(i), load)
        row = db.get_image(old)
        assert (row["profile"], row["fov_deg"], row["fov_type"], row["projection"]) == \
            ("optos", 200.0, "internal", "equidistant")
        assert row["circle_cx"] < 0 and row["disc_x"] is None and row["fovea_x"] is None
        assert row["laterality"] is None                       # (told by the macula found with the 45° circle)
        assert photos.piece_deg(row) == pytest.approx(81.0, abs=8.0)
        near, far = photos.piece_range(row)                    # its retina: from its edge nearest the pole to the rim
        assert 35.0 < near < photos.piece_deg(row) < far and far == pytest.approx(100.0, abs=1.0)
        row = db.get_image(hand)                               # the disc marked by hand stays, and its eye
        assert row["profile"] == "optos" and (row["disc_x"], row["disc_y"]) == (340.0, 544.0)
        assert row["laterality"] == "OS" and row["fovea_x"] is None
        for i in (chosen, other):
            row = db.get_image(i)
            assert row["profile"] in ("generic", "kowa_vk2") and row["circle_r"] == pytest.approx(c[2])
        row = db.get_image(normal)
        assert row["profile"] == "generic" and row["fov_deg"] == 45.0 and row["disc_x"] == 979.0
        assert looked == [old, hand, normal]
        # once: not looked at as an Optos again (the disc marked by hand: its macula is looked for, as ever)
        assert not any(photos.optos_unchecked(db.get_image(i)) for i in (old, hand, chosen, other, normal))
        assert not any(photos.needs_look(db.get_image(i)) for i in (old, chosen, other, normal))
        # 다시 분석 of an Optos photo finds its field again, not a 45° circle
        circle = photos.circle_of(db.get_image(old), rgb)
        assert circle[0] < 0 and circle[2] > rgb.shape[1]
        assert photos.circle_of(db.get_image(normal), normal_rgb) == pytest.approx(imaging.detect_circle(normal_rgb))
        assert photos.piece_range(db.get_image(normal)) is None
    finally:
        db.close()


def test_the_viewer_and_the_web_page_say_where_a_piece_lies(tmp_path, import_and_wait):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from fundusview import webapi
    from fundusview.config import Settings
    from fundusview.ui.main_window import PIECE_RANGE_TEXT, PIECE_TEXT, MainWindow
    from fundusview.ui.patient_list import UNASSIGNED
    from fundusview.webtools import eye3d as web_eye3d

    app = QApplication.instance() or QApplication([])
    drop = tmp_path / "drop"
    drop.mkdir()
    shutil.copy(PIECE, drop / PIECE.name)
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0, watch_on_startup=False,
                 share_key="test")
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.resize(1500, 950)
        w.show()
        import_and_wait(app, w, [drop / PIECE.name])
        w._select_patient_ref(UNASSIGNED)
        app.processEvents()
        row = db.get_image(db.newest_image_id())
        w._show_image(row["id"])
        app.processEvents()
        assert w.c_device3d.currentData() == "optos" and w.sp_fov.value() == 200.0
        text = w.lbl_3d.text()
        piece = photos.piece_deg(row)
        assert PIECE_TEXT.format(deg=piece) in text and "황반·시신경 유두를 찾지 못해" not in text
        near, far = photos.piece_range(row)
        assert PIECE_RANGE_TEXT.format(near=near, far=far) in text and "사진 중심에서 100°" not in text
        assert "Optos 초광각 (200°)" in w.lbl_info.text()
        # the web page is given the same (t_eye3d.js captionText)
        web = webapi.WebService(db, s, None)
        try:
            m = web_eye3d.photo_mapping(web, row)
            assert m["piece_deg"] == pytest.approx(piece) and m["fov_deg"] == 200.0 and m["profile"] == "optos"
            assert m["piece_range"] == pytest.approx([near, far])
            assert ("optos", "Optos 초광각 (200°)") in web_eye3d.DEVICES
        finally:
            web.close()
    finally:
        w.close()
        db.close()
    app.processEvents()


def test_the_web_page_says_where_a_piece_lies_as_the_viewer_does(web_served, web_browser):
    """t_eye3d.js captionText: the piece's retina from the pole to the rim, and where its middle lies —
    not 망막 범위 100° about its middle nor 황반·시신경 유두를 찾지 못해 (as _placement_text)."""
    from fundusview.importer import Importer

    c = web_served
    Importer(c.db, c.settings).import_file(PIECE, wait=False)
    row = c.db.get_image(c.db.newest_image_id())
    assert row["profile"] == "optos"
    near, far = photos.piece_range(row)
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], id = +process.argv[3], out = {errors: []};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.evaluate(async id => {
      const m = await import('/web/t_eye3d.js');
      const post = async (url, body) => (await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                          body: JSON.stringify(body)})).json();
      await m.view({current: id, shown: [id], mode: 'detail', toast() {}, say() {}, menu() {}, ask() {}, reload() {},
                    post, state: () => null}, {id});
    }, id);
    await page.waitForSelector('.e3 .e3-canvas, .e3 .e3-nogl', {timeout: 60000});
    out.nogl = await page.$$eval('.e3 .e3-nogl', t => t.length);
    if (!out.nogl) {
      await page.waitForFunction(() => { const v = document.querySelector('.e3 .tw-busy'); return !v || v.hidden; }, null, {timeout: 90000});
      await page.click('.e3 .e3-top button[aria-label="사진 맞춤"]');
      out.caption = await page.$eval('.e3 .e3-pop:not([hidden]) .e3-caption', e => e.innerText);
    }
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", c.base, str(row["id"]))
    assert not out["errors"], out["errors"]
    if out["nogl"]:
        return
    lines = out["caption"].splitlines()
    assert lines[0] == f"망막 범위: 후극에서 {near:.0f}°–{far:.0f}° (Optos 200° 사진의 한 조각)", lines
    assert lines[1].startswith("Optos 사진의 한 조각 — ") and lines[1].endswith(f"후극에서 {photos.piece_deg(row):.0f}°")
