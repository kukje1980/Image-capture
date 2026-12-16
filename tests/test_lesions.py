"""의심 부위 자동 표시 (0.13.85, lesions.py · ui/spots.py): the learned lesion model, Detail's third pane under 황반 ·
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


def _window(tmp_path, demo_dir):
    from fundusview.config import Settings, WatchFolder
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(demo_dir))], watch_on_startup=False)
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
    from PySide6.QtWidgets import QApplication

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
        assert heads["spot"].text().startswith("Suspicious 1/2 · 출혈 · 미세동맥류")
        assert w.b_spot_prev.isEnabled() and w.b_spot_next.isEnabled()
        # the pane shows the group (enlarged), the frames are on the big photo — the first one solid
        app.processEvents()
        (x, y), _ = w._ov_targets["spot"]
        vis = w.ov_spot.mapToScene(w.ov_spot.viewport().rect()).boundingRect()
        assert vis.contains(QPointF(x, y)) and vis.width() < row["width"] / 3
        frames = [it for it in w._spot_marks.items if hasattr(it, "rect")]
        assert len(frames) == 2 and all(f.isVisible() for f in frames)
        assert frames[0].pen().style() == Qt.PenStyle.SolidLine and frames[1].pen().style() == Qt.PenStyle.DashLine
        # ▶: the next place
        w.b_spot_next.click()
        assert heads["spot"].text().startswith("Suspicious 2/2 · 경성삼출물")
        (x2, y2), _ = w._ov_targets["spot"]
        assert (x2, y2) != (x, y)
        # a click on the first frame of the big photo: that one again
        w.view2d.fit()
        app.processEvents()
        r0 = w._spot_marks.rects[0]
        pos = w.view2d.mapFromScene(r0.center())
        QTest.mouseClick(w.view2d.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
        app.processEvents()
        assert w._spot_index == 0 and heads["spot"].text().startswith("Suspicious 1/2")
        # the frames are for the screen: not in a copy / saved / printed picture, and still there after one
        shown = w._rendered()
        w._spot_marks.set_visible(False)
        assert shown == w._rendered()
        w._spot_marks.set_visible(True)
        w._rendered()
        assert all(it.isVisible() for it in w._spot_marks.items)
        # the answer is kept: the photo shown again is not read again
        n = len(asked)
        w._fill_overview()
        app.processEvents()
        assert len(asked) == n and len(w._spot_groups) == 2
        # [표시] off: no frames, nothing worked out, the pane says so — and it is remembered
        w.b_spots.click()
        assert not w.settings.detail_spots and not w._spot_marks.items
        assert "꺼져" in w.ov_spot.empty_text and not w.ov_spot.has_image()
        w.b_spots.click()
        assert w.settings.detail_spots and len(w._spot_groups) == 2
        # off Detail: the frames go with the pane
        w._go("3d")
        app.processEvents()
        assert not any(it.isVisible() for it in w._spot_marks.items)
    finally:
        w.close()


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
    const cu = [...document.querySelectorAll('#closeups .cu')][2];
    const btn = [...cu.querySelectorAll('.cu-head button.cu-3d')];
    const box = cu.getBoundingClientRect(), disc = [...document.querySelectorAll('#closeups .cu')][1].getBoundingClientRect();
    return {name: cu.querySelector('.cu-name').textContent, msg: cu.querySelector('.cu-msg').hidden ? '' : cu.querySelector('.cu-msg').textContent,
            steps: btn.slice(0, 2).map(x => x.disabled), on: btn[2].getAttribute('aria-pressed'), kept: localStorage.getItem('fv.spots'),
            under: box.top >= disc.bottom - 1, wide: Math.abs(box.width - disc.width) < 2};
  });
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
    await page.waitForFunction(() => { const c = [...document.querySelectorAll('#closeups .cu')][2]; return c && /Suspicious \d/.test(c.querySelector('.cu-name').textContent); }, null, {timeout: 30000});
    out.first = await pane();
    step = 'next';
    await page.click('#closeups .cu:nth-child(3) .cu-step:nth-of-type(2)');
    out.next = await pane();
    step = 'off';
    await page.click('#closeups .cu:nth-child(3) .cu-toggle');
    out.off = await pane();
    step = 'on';
    await page.click('#closeups .cu:nth-child(3) .cu-toggle');
    out.on = await pane();
  } catch (e) { out.errors.push(step + ': ' + String(e && e.stack || e)); }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def test_the_web_page_frames_and_enlarges_the_spots_as_the_viewer(web_served, web_browser, monkeypatch):
    """Detail on the page: a third pane under 황반 · 시신경 유두 — "Suspicious 1/2 · 출혈", ◀ ▶ to the next place,
    [표시] off (remembered by the browser) says so, on again shows them."""
    def fake_find(rgb, circle, tmax, avoid=None, kinds=None):
        cx, cy, r = circle
        return [lesions.Spot("HE", cx - 0.5 * r, cy - 0.3 * r, 0.03 * r, 0.03 * r, 0.93),
                lesions.Spot("EX", cx + 0.3 * r, cy + 0.35 * r, 0.05 * r, 0.03 * r, 0.88)]

    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)              # the demo photos are small copies
    monkeypatch.setattr(lesions, "find", fake_find)
    out = web_browser(SPOT_PAGE, web_served.base, timeout=300)
    assert not out["errors"], out
    first = out["first"]
    assert first["name"].startswith("Suspicious 1/2 · 출혈") and first["msg"] == "", first
    assert first["steps"] == [False, False] and first["on"] == "true" and first["under"] and first["wide"], first
    assert out["next"]["name"].startswith("Suspicious 2/2 · 경성삼출물"), out["next"]
    off = out["off"]
    assert off["on"] == "false" and off["kept"] == "0" and "꺼져" in off["msg"] and off["steps"] == [True, True], off
    assert out["on"]["name"].startswith("Suspicious 1/2") or out["on"]["name"].startswith("Suspicious 2/2"), out["on"]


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
