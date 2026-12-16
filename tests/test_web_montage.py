"""몽타주 on the web page (webtools/montage.py · web/t_montage.js): for the same photos the same montage as the
viewer's editor (ui/montage_dialog.py · flat_montage_dialog.py), stored as the viewer stores it
(main_window._save_montage), and 다시 편집 from either side."""
import dataclasses
import json
import os
import time
from types import SimpleNamespace

import numpy as np
import pytest

from fundusview import montage as mt, webtools
from fundusview.edits import EditError
from fundusview.webtools import Req
from fundusview.webtools import montage as wm

pytest.importorskip("cv2")


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _web(web, action, body=None, *, method="POST", **query):
    res, _ = webtools.call(web, "montage", action, method, {k: [str(v)] for k, v in query.items()},
                           json.dumps(body or {}).encode(), {"content-type": "application/json"})
    return res


def _job(web, started):
    """The answer of a job (자동 합치기 · 미리보기 · the montage)."""
    while True:
        r = _web(web, "job", method="GET", job=started["job"], wait=60)
        if r["done"]:
            assert "error" not in r, r
            return r["result"]


def _wait(app, cond, timeout=120.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


def _series(db):
    """The 5-field 45° series of one eye (demo: D0001240, OD)."""
    ref = db.find_patient("D0001240")["id"]
    return ref, [r["id"] for r in db.images_for_patient(ref) if r["modality"] != "montage"]


def _sources(web, db, ids):
    """The photos as the viewer's main window hands them to its montage editor."""
    from fundusview.ui.main_window import MainWindow

    return [MainWindow._montage_source(None, row, web.load(row)) for row in (db.get_image(i) for i in ids)]


def _desktop_save(db, importer, res) -> int:
    """main_window._save_montage, without the window around it."""
    from fundusview.ui.main_window import MainWindow

    fake = SimpleNamespace(db=db, service=SimpleNamespace(importer=importer), refresh_patients=lambda: None,
                           _fill_dates=lambda: None, _fill_thumbs=lambda **_: None, current=None,
                           lbl_status=SimpleNamespace(setText=lambda _: None))
    return MainWindow._save_montage(fake, res)


def _same_record(db, a, b):
    """Two saved montages are the same record but for their ids and files."""
    ra, rb = db.get_image(a), db.get_image(b)
    for k in ("patient_ref", "laterality", "modality", "fov_type", "projection", "note", "width", "height",
              "exam_date"):
        assert ra[k] == rb[k], k
    for k in ("fov_deg", "circle_cx", "circle_cy", "circle_r"):
        assert ra[k] == pytest.approx(rb[k], abs=1e-6), k
    for k in ("disc_x", "disc_y"):
        assert (ra[k] is None) == (rb[k] is None) and (ra[k] is None or ra[k] == pytest.approx(rb[k], abs=0.5)), k
    ma, mb = json.loads(ra["meta_json"]), json.loads(rb["meta_json"])
    assert ma["derived_from"] == mb["derived_from"]
    da, dm = ma["montage"], mb["montage"]
    assert set(da) == set(dm)
    for k in set(da) - {"shots"}:
        assert da[k] == pytest.approx(dm[k], abs=1e-6) if isinstance(da[k], float) else da[k] == dm[k], k
    for x, y in zip(da["shots"], dm["shots"]):
        assert set(x) == set(y)
        for k in x:
            assert np.allclose(x[k], y[k], atol=1e-6) if not isinstance(x[k], str) else x[k] == y[k], k


def _rs(state):
    return [np.asarray(s["R"]).reshape(3, 3) for s in state["shots"]]


def test_the_web_montage_is_the_viewers(app, web_library):
    """자동 합치기 → 완성 → 환자 기록에 저장 on the page and in the viewer's editor: the same arrangement, the
    same words, the same record; each side opens the other's montage again (다시 편집)."""
    from fundusview.ui.montage_dialog import MontageDialog

    db, web, settings, importer = web_library
    ref, ids = _series(db)
    assert len(ids) == 5
    # the page: open (the photos spread round the first), then 자동 합치기
    o = _web(web, "open", {"ids": ids})
    assert o["auto"] and not o["loaded"] and o["eye"] == "OD" and o["ids"] == ids
    assert o["stem"].isascii() and o["stem"].startswith("D0001240_montage_OD")
    srcs = _sources(web, db, ids)
    dlg = MontageDialog(srcs, auto=False)
    try:
        for p, s in zip(o["photos"], dlg.shots):                 # the working copies are the editor's
            assert (p["h"], p["w"]) == s.alpha.shape and np.allclose(p["circle"], s.circle)
            assert p["label"] == s.label and p["fov_deg"] == s.fov_deg and p["projection"] == s.projection
        assert all(np.allclose(a, s.R, atol=1e-9) for a, s in zip(_rs(o["state"]), dlg.shots))
        assert o["range"] == dlg.lbl_range.text()
    finally:
        dlg.close()
        dlg.deleteLater()
    auto = _job(web, _web(web, "auto", {"ids": ids, "state": o["state"]}))
    dlg = MontageDialog(srcs)                                    # the viewer: 자동 합치기 when it opens
    try:
        _wait(app, lambda: dlg._job is None and not dlg._busy_on)
        assert auto["text"] == dlg.status.text() and "5/5장" in auto["text"] and not auto["error"]
        st = auto["state"]
        assert st["ref"] == dlg.ref
        for d, s in zip(st["shots"], dlg.shots):
            assert np.allclose(d["R"], s.R.ravel(), atol=1e-6) and d["fov_scale"] == pytest.approx(s.fov_scale)
            assert np.allclose(d["gain"], s.gain, atol=1e-6) and d["projection"] == s.projection
            assert np.allclose(d["shade"], s.shade, atol=1e-6)        # the camera's vignetting, taken out alike
        assert any(np.any(s.shade) for s in dlg.shots)
        assert auto["range"] == dlg.lbl_range.text()
        # 완성 미리보기
        pre = _job(web, _web(web, "preview", {"ids": ids, "state": st}))
        assert pre["text"].startswith("완성 미리보기 · 5장 · 촬영 범위 가로 약") and pre["laterality"] == "OD"
        # the montage and the record
        fin = _web(web, "final", {"ids": ids, "state": st})
        got = _job(web, fin)
        res = dlg._final_job()(lambda *_: None)
        assert (got["w"], got["h"]) == res.rgb.shape[1::-1] and got["fov"] == pytest.approx(res.fov_deg)
        job = wm._jobs[fin["job"]]
        assert np.abs(job.result.rgb.astype(int) - res.rgb.astype(int)).mean() < 0.5
        saved = _web(web, "save", {"job": fin["job"]})
        assert saved["text"].startswith("환자 기록에 몽타주를 저장했습니다 (") and saved["count"] == 5
        mine = _desktop_save(db, importer, res)
        _same_record(db, saved["id"], mine)
        new = db.get_image(saved["id"])
        assert (new["modality"], new["patient_ref"], new["fov_type"]) == ("montage", ref, "internal")
        # 파일로 저장 · 인쇄: the same picture
        f = _web(web, "file", method="GET", job=fin["job"], fmt="png", name="x y_몽타주")
        assert f.ctype == "image/png" and f.data[:4] == b"\x89PNG" and f.headers["Content-Disposition"].isascii()
        assert _web(web, "picture", method="GET", job=fin["job"], max=600).ctype.startswith("image/")
    finally:
        dlg.close()
        dlg.deleteLater()
    # 다시 편집: the page opens the viewer's montage, the viewer the page's — as they were left
    for montage_id in (saved["id"], mine):
        again = _web(web, "open", {"id": montage_id})
        assert again["loaded"] and not again["auto"] and again["ids"] == ids and again["flat"] is None
        d = json.loads(db.get_image(montage_id)["meta_json"])["montage"]
        view = MontageDialog(_sources(web, db, ids), auto=False, definition=d)
        try:
            assert again["state"]["ref"] == view.ref and again["state"]["ref_chosen"]
            assert all(np.allclose(a, s.R, atol=1e-9) for a, s in zip(_rs(again["state"]), view.shots))
            assert again["range"] == view.lbl_range.text()
        finally:
            view.close()
            view.deleteLater()
    # a photo that is not a montage made here has nothing to edit again
    with pytest.raises(EditError, match="다시 편집할 배치가 없는"):
        _web(web, "open", {"id": ids[0]})


def test_points_and_the_flat_montage_as_the_viewer(app, web_library):
    """기준점으로 맞추기 moves a photo as montage.align_points does; 수동 합치기 starts where the photos lie and
    is saved as the viewer's FlatMontageDialog saves it, and opens again."""
    from fundusview import flat_montage as fm
    from fundusview.ui.flat_montage_dialog import FlatMontageDialog

    db, web, settings, importer = web_library
    _, ids = _series(db)
    ids = ids[:3]
    o = _web(web, "open", {"ids": ids})
    st = _job(web, _web(web, "auto", {"ids": ids, "state": o["state"]}))["state"]
    # 기준점: four spots of photo ② and where the arrangement puts them on photo ①, then ② turned away
    req = Req(web, {}, json.dumps({"state": st}).encode(), {"content-type": "application/json"})
    rows, entries = wm._photos(req, ids)
    shots = wm._shots(entries, wm._state(req, len(ids)))
    k, a = 1, 0
    s, t = shots[k], shots[a]
    mid = s.centre() + t.centre()                               # where the two overlap
    u, v, _ = s.pixels((mid / np.linalg.norm(mid) @ s.R)[None])
    off = 0.1 * s.circle[2]
    mu = np.array([u[0], v[0]]) + np.array([[off, 0], [-off, off], [0, -off], [0.5 * off, 0.7 * off]])
    u, v, rho = t.pixels(s.dirs(mu) @ s.R.T @ t.R)
    assert np.all(rho < 0.95)
    au = np.stack([u, v], 1)
    turned = json.loads(json.dumps(st))
    moved = dataclasses.replace(s, R=s.R.copy())
    mt.roll_about(moved, 4.0)
    turned["shots"][k]["R"] = moved.R.ravel().tolist()
    p = _web(web, "points", {"ids": ids, "state": turned, "moving": k, "anchor": a, "mu": mu.tolist(), "au": au.tolist()})
    assert p["ok"] and not p["error"] and p["text"].startswith("기준점 4쌍으로 맞췄습니다 · 가장 큰 어긋남 ")
    expect = dataclasses.replace(moved, R=moved.R.copy())
    err = mt.align_points(expect, mu, t, au)
    assert p["text"] == f"기준점 4쌍으로 맞췄습니다 · 가장 큰 어긋남 {err:.2f}°"
    assert np.allclose(_rs(p["state"])[k], expect.R, atol=1e-6)
    bad = _web(web, "points", {"ids": ids, "state": st, "moving": k, "anchor": a, "mu": mu[:1].tolist(),
                               "au": au[:1].tolist()})
    assert not bad["ok"] and bad["error"]
    # 수동 합치기 from the arrangement: the places of flat_montage.from_sphere
    fl = _web(web, "flat_open", {"ids": ids, "state": st})
    places = fm.from_sphere([shots[i] for i in st["included"]], st["included"].index(st["ref"]))
    assert fl["ids"] == ids and fl["base"] == st["ref"]
    assert np.allclose(fl["places"], [[q.x, q.y, q.angle] for q in places], atol=1e-9)
    body = {"ids": fl["ids"], "places": fl["places"], "base": fl["base"], "included": fl["included"], "brightness": True}
    pre = _job(web, _web(web, "flat_preview", body))
    assert pre["text"] == "완성 미리보기 · 3장 — 저장하면 이 모습 그대로 (원본 해상도로) 저장됩니다"
    fin = _web(web, "flat_final", {**body, "square": True})
    _job(web, fin)
    saved = _web(web, "save", {"job": fin["job"]})
    assert saved["text"].startswith("환자 기록에 합친 사진을 저장했습니다 (")
    dlg = FlatMontageDialog(_sources(web, db, ids), places=places)
    try:
        dlg.canvas.base = fl["base"]
        dlg.c_base.setCurrentIndex(fl["base"])
        mine = _desktop_save(db, importer, dlg.result())
    finally:
        dlg.close()
        dlg.deleteLater()
    _same_record(db, saved["id"], mine)
    again = _web(web, "open", {"id": saved["id"]})
    assert again["flat"] is not None and np.allclose(again["flat"]["places"], fl["places"])
    assert again["flat"]["base"] == fl["base"] and not again["auto"]


def test_what_the_page_is_refused(web_library):
    """The viewer's reasons, word for word (main_window._montage_sources · confirm_sources)."""
    db, web, _, _ = web_library
    _, ids = _series(db)
    with pytest.raises(EditError, match="사진을 두 장 이상 고르세요"):
        _web(web, "open", {"ids": ids[:1]})
    other = db.images_for_patient(db.find_patient("D0001234")["id"])[0]["id"]
    with pytest.raises(EditError, match="서로 다른 환자의 사진입니다"):
        _web(web, "open", {"ids": [ids[0], other]})
    km = db.find_patient("20260115001")["id"]
    both = [r["id"] for r in db.images_for_patient(km)][:2]
    with pytest.raises(EditError, match="오른쪽 눈과 왼쪽 눈 사진이 섞여 있습니다"):
        _web(web, "open", {"ids": both})
    o = _web(web, "open", {"ids": ids[:2]})
    st = o["state"]
    st["included"] = [0]
    with pytest.raises(EditError, match="사진을 두 장 이상 포함하세요"):
        _web(web, "auto", {"ids": ids[:2], "state": st})


def test_the_page_makes_a_montage(web_served, web_browser):
    """In the browser: pick the photos, 자동 합치기, drag a photo and undo it, 완성 · 3D, save into the record
    — then 다시 편집 on a phone-sized screen; no errors on the page."""
    db = web_served.db
    ref, ids = _series(db)
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], ref = process.argv[3], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  const status = () => page.$eval('.mt-card .tw-status', e => e.textContent);
  const waitStatus = re => page.waitForFunction(r => new RegExp(r).test(document.querySelector('.mt-card .tw-status').textContent),
                                                re, {timeout: 120000});
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick(`#ptable tbody tr[data-ref="${ref}"]`);
    await page.waitForTimeout(500);
    await page.click('[data-key="montage"]');
    await page.waitForSelector('.mt-card');
    if (await page.$('.mt-picker')) {
      const n = await page.$$eval('.mt-picker .picker-th', t => t.length);
      for (let i = 0; i < n; i++) {
        if (!await page.$eval(`.mt-picker .picker-th >> nth=${i}`, e => e.classList.contains('on')))
          await page.click(`.mt-picker .picker-th >> nth=${i}`);
      }
      await page.click('.mt-card .tw-row button.primary');
    }
    await page.waitForSelector('.mt-canvas canvas');
    await waitStatus('자동 합치기:');
    out.auto = await status();
    out.items = await page.$$eval('.mt-item', t => t.length);
    out.range = await page.$eval('.mt-range', e => e.textContent);
    // drag the photo in the middle, then 되돌리기
    const box = await (await page.$('.mt-canvas canvas')).boundingBox();
    const x = box.x + box.width / 2, y = box.y + box.height / 2;
    await page.mouse.move(x, y); await page.mouse.down();
    await page.mouse.move(x + 60, y + 20, {steps: 8}); await page.mouse.up();
    await page.waitForTimeout(700);
    out.dragged = await page.$eval('.mt-range', e => e.textContent);
    await page.click('.mt-side button:has-text("되돌리기")');
    await page.waitForTimeout(700);
    out.undone = await page.$eval('.mt-range', e => e.textContent);
    await page.click('text=색으로 구분');
    await page.selectOption('.mt-side select >> nth=3', 'middle');
    await page.waitForTimeout(800);
    await page.click('.tw-tabs button[data-key="done"]');
    await waitStatus('완성 미리보기 ·');
    await page.click('.tw-tabs button[data-key="eye"]');
    await page.waitForTimeout(800);
    await page.click('.tw-tabs button[data-key="edit"]');
    await page.click('.mt-card .sheet-foot button:has-text("환자 기록에 저장")');
    await waitStatus('환자 기록에 몽타주를 저장했습니다');
    out.saved = await status();
    out.shown3d = await page.$eval('.mt-card .sheet-foot button:has-text("3D 안구에서 보기")', e => !e.hidden);
    await page.click('.mt-card .sheet-head .x');
    await page.setViewportSize({width: 390, height: 844});
    await page.waitForTimeout(800);
    out.current = await page.evaluate(() => document.querySelector('#stInfo')?.textContent || '');
    await page.click('[data-key="montage"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click('#menu button:has-text("다시 편집")');
    await page.waitForSelector('.mt-canvas canvas');
    await waitStatus('저장된 몽타주 배치를 불러왔습니다');
    out.again = await page.$$eval('.mt-item', t => t.length);
  } catch (e) {
    out.errors.push('step: ' + e.message);
    out.toasts = await page.$$eval('.toast', t => t.map(x => x.textContent));
  }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base, str(ref))
    assert not out["errors"], out
    assert out["auto"].startswith("자동 합치기: 5/5장") and out["items"] == 5
    assert out["range"].startswith("촬영 범위: 가로 약") and out["undone"] == out["range"]
    assert out["saved"].startswith("환자 기록에 몽타주를 저장했습니다") and out["shown3d"] and out["again"] == 5
    made = [r for r in db.images_for_patient(ref) if r["modality"] == "montage"]
    assert len(made) == 1 and sorted(json.loads(made[0]["meta_json"])["derived_from"]) == sorted(ids)
