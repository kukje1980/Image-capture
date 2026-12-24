"""질환 의심 (0.13.91, diseasenet.py): the photo-level heads — 병적 근시 · 망막색소변성 · 시신경유두부종 — on the program's
own sample photos (none of them learned from), the line over Detail's 의심 부위 pane and the web page's /api/spots."""
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from fundusview import diseasenet as D
from fundusview import lesions, rdnet

SAMPLES = Path(D.__file__).with_name("sample_photos")


def _found(name: str) -> list[str]:
    rgb = np.asarray(Image.open(SAMPLES / f"{name}.jpg").convert("RGB"))
    return [s.kind for s in D.find(rgb, rdnet.field_of(rgb), 22.5)]


def test_the_model_is_there_with_a_cut_and_a_scale_a_disease():
    assert D.problem() == ""
    conf = D.config()
    assert conf["kinds"] == [k.key for k in D.KINDS]
    for k in conf["kinds"]:
        q = conf["quantiles"][k]
        assert len(q) == 101 and q == sorted(q)
        assert q[90] <= conf["cuts"][k] <= q[99]                  # 95 % of the learned photos without it under the cut
        assert D.beats(k, q[50]) == pytest.approx(0.5, abs=0.02)
    assert set(conf["trained_on"]["MYOPIA"]) == {"rfmid2", "fd3611"}
    assert all("jsiec" not in v for v in conf["trained_on"].values())   # its licence is not clear: a test only
    out = D.logits(np.zeros((D.SIDE, D.SIDE, 3), np.uint8))
    assert out.shape == (len(D.KINDS),) and np.isfinite(out).all()


def test_the_model_file_gives_what_the_heads_were_fitted_on():
    """The mean over the lit cells and the max, worked out by the model file, are the training's (train/features.py)."""
    import cv2
    rgb = np.asarray(Image.open(SAMPLES / "rp_mid_stage.jpg").convert("RGB"))
    sq = D.square(rgb, rdnet.field_of(rgb))
    net = cv2.dnn.readNetFromONNX(np.frombuffer(rdnet.MODEL.read_bytes(), np.uint8))
    net.setInput((sq.astype(np.float32) / 127.5 - 1.0)[None])
    feat_name = "functional_1/block_13_expand_relu/Relu6:0"
    try:
        f = np.asarray(net.forward(feat_name), np.float32)[0]
    except cv2.error:
        pytest.skip("this OpenCV does not give the backbone's layer by name")
    f = f.reshape(f.shape[0], -1).T if f.shape[0] == 576 else f.reshape(-1, 576)
    lit = rdnet.lit_cells(sq).ravel()
    pooled = np.concatenate([f[lit].mean(0), f[lit].max(0)])
    onnx = pytest.importorskip("onnx")              # (only to read the weights back: not a requirement of the program)
    from onnx import numpy_helper
    init = {i.name: numpy_helper.to_array(i) for i in onnx.load(str(D.MODEL)).graph.initializer}
    want = init["dx_W"].reshape(len(D.KINDS), -1) @ pooled + init["dx_b"]
    assert np.allclose(D.logits(sq), want, atol=1e-3)


@pytest.mark.parametrize("name,kind", [
    ("rp_bone_spicules", "RP"), ("rp_end_stage", "RP"), ("rp_mid_stage", "RP"),
    ("disc_swelling", "DISC_EDEMA"), ("papilledema_severe", "DISC_EDEMA"),
    ("myopia_peripapillary_atrophy", "MYOPIA"), ("myopia_patchy_atrophy", "MYOPIA"),
])
def test_a_sample_of_the_disease_is_suspected_of_it(name, kind):
    assert kind in _found(name)


@pytest.mark.parametrize("name", ["normal_od", "normal_os", "dr_macular_edema", "glaucoma_cupped_disc",
                                  "erm_membrane", "mh_full_thickness", "rvo_branch", "amd_drusen_pigment"])
def test_a_normal_fundus_and_other_diseases_are_not_suspected(name):
    assert _found(name) == []


def test_an_ultra_wide_field_is_not_judged():
    rgb = np.asarray(Image.open(SAMPLES / "rp_end_stage.jpg").convert("RGB"))
    from fundusview import projection as P
    import math
    half = lambda fov, kind: math.degrees(P.theta_max(fov, kind))   # noqa: E731 — as lesions.args_for gives it
    assert D.too_wide(half(45, "external")) == "" and D.too_wide(half(60, "external")) == ""
    assert "광각" in D.too_wide(half(100, "internal")) and "광각" in D.too_wide(half(165, "internal"))
    assert D.find(rgb, rdnet.field_of(rgb), 100.0) == []


def test_the_line():
    assert D.line([]) == ""
    two = [D.Suspect("MYOPIA", 1.0, 0.99), D.Suspect("RP", 0.5, 0.97)]
    assert D.line(two) == "질환 의심: 병적 근시 · 망막색소변성"
    assert two[0].to_json() == {"kind": "MYOPIA", "name": "병적 근시", "score": 1.0, "beats": 0.99}


# -- Detail ----------------------------------------------------------------------------------------------------
def test_detail_says_the_diseases_over_the_pane(tmp_path, demo_dir, import_and_wait, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from test_lesions import _wait, _window

    asked = []
    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)            # the demo photos are small copies
    monkeypatch.setattr(lesions, "find", lambda *a, **k: [])
    monkeypatch.setattr(D, "find", lambda rgb, circle, tmax: asked.append(tmax) or [D.Suspect("RP", 2.0, 0.991)])
    app = QApplication.instance() or QApplication([])
    w, db = _window(tmp_path, demo_dir)
    try:
        w.resize(1400, 900)
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.patient_list.hide()
        w._go("all")
        _wait(app, lambda: w.ov_spot_dx.isVisible())
        assert w.ov_spot_dx.text() == "질환 의심: 망막색소변성" and "99 %" in w.ov_spot_dx.toolTip()
        assert w.ov_spot.empty_text == "의심 부위를 찾지 못했습니다"     # no places: the line still says it
        assert asked
        # ▾ 질환 의심 보이기 off: the line goes (remembered), the places are not touched; on again: back
        assert w.settings.detail_diseases
        w.act_spot_dx.trigger()
        assert not w.settings.detail_diseases and not w.ov_spot_dx.isVisible()
        w.act_spot_dx.trigger()
        assert w.settings.detail_diseases and w.ov_spot_dx.isVisible()
        # ▾ 의심 부위 찾기 off: nothing is worked out — nor said
        w.act_spot_find.trigger()
        assert not w.ov_spot_dx.isVisible()
    finally:
        w.close()


# -- the web page ----------------------------------------------------------------------------------------------
def test_the_web_page_is_told_the_diseases(web_served, monkeypatch):
    c = web_served
    rows = [r for p in c.db.list_patients() for r in c.db.images_for_patient(p["id"])]
    row = rows[0]
    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)
    monkeypatch.setattr(lesions, "find", lambda *a, **k: [])
    monkeypatch.setattr(D, "find", lambda rgb, circle, tmax: [D.Suspect("DISC_EDEMA", 1.5, 0.97)])
    got = c.get(f"/api/spots/{row['id']}")
    assert got["groups"] == [] and got["diseases"] == [
        {"kind": "DISC_EDEMA", "name": "시신경유두부종", "score": 1.5, "beats": 0.97}]


DX_PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], shot = process.argv[3], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}, deviceScaleFactor: 1});
  page.on('pageerror', e => out.errors.push(e.message));
  const dx = () => page.evaluate(() => {
    const d = document.querySelector('#cuSpot .cu-dx');
    return {text: d.hidden ? '' : d.textContent, tip: d.title, shown: !d.hidden && d.getBoundingClientRect().height > 0,
            kept: localStorage.getItem('fv.spotDx')};
  });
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
    await page.waitForFunction(() => { const d = document.querySelector('#cuSpot .cu-dx'); return d && !d.hidden; }, null, {timeout: 30000});
    out.first = await dx();
    if (shot) await page.locator('#closeups').screenshot({path: shot});
    step = 'off';
    await page.click('#cuSpot .cu-more');
    await page.click('#menu button:has-text("질환 의심 보이기")');
    out.off = await dx();
    await page.click('#cuSpot .cu-more');
    await page.click('#menu button:has-text("질환 의심 보이기")');
    out.on = await dx();
  } catch (e) { out.errors.push(step + ': ' + String(e && e.stack || e)); }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def test_the_web_page_says_the_diseases_over_the_pane(web_served, web_browser, monkeypatch):
    import os
    monkeypatch.setattr(lesions, "MIN_PPD", 0.0)
    monkeypatch.setattr(lesions, "find", lambda *a, **k: [])
    monkeypatch.setattr(D, "find", lambda rgb, circle, tmax: [D.Suspect("MYOPIA", 1.2, 0.986)])
    web_served.settings.detail_spots = True                 # (병변 자동 판정: an option, 0.13.93)
    out = web_browser(DX_PAGE, web_served.base, os.environ.get("FV_DX_SHOT", ""), timeout=300)
    assert not out["errors"], out
    assert out["first"]["text"] == "질환 의심: 병적 근시" and out["first"]["shown"], out
    assert "99 %" in out["first"]["tip"] and "진단이 아니며" in out["first"]["tip"], out
    assert out["off"]["text"] == "" and out["off"]["kept"] == "0", out
    assert out["on"]["text"] == "질환 의심: 병적 근시" and out["on"]["kept"] == "1", out
