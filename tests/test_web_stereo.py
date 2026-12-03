"""스테레오 보기 · 청구용 한 장 on the web page (webtools/stereo.py, web/t_stereo.js): every picture and number is
the viewer's — the same cut frames, the same 자동 맞춤 · 기준점, the same pictures of each mode, the same disc
panels and sheet — and what is saved goes into the patient's record as the viewer saves it."""
import io
import json
import os
import types
from urllib.parse import unquote, urlencode

import numpy as np
import pytest
from PIL import Image

from fundusview import discpair, imaging, webtools
from fundusview.webtools import stereo as S

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _same_eye_pair(db):
    """Two color photos of one eye taken the same day, their discs found (the 5-field series)."""
    for p in db.list_patients():
        rows = [r for r in db.images_for_patient(p["id"])
                if r["disc_x"] is not None and r["laterality"] in ("OD", "OS") and r["modality"] == "color"]
        for a in rows:
            for b in rows:
                if a["id"] < b["id"] and a["laterality"] == b["laterality"] and a["exam_date"] == b["exam_date"]:
                    return a, b
    raise AssertionError("no pair")


def _both_eyes(db):
    for p in db.list_patients():
        rows = [r for r in db.images_for_patient(p["id"]) if r["modality"] == "color"]
        od = [r for r in rows if r["laterality"] == "OD"]
        os_ = [r for r in rows if r["laterality"] == "OS"]
        if od and os_:
            return od[0], os_[0]
    raise AssertionError("no OD · OS")


def _call(web, name, query, method="GET", body=b"", headers=None):
    q = {k: [",".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v)] for k, v in query.items()}
    result, _ = webtools.call(web, "stereo", name, method, q, body, headers or {})
    return result


def _png(reply) -> np.ndarray:
    assert reply.ctype == "image/png"
    return np.asarray(Image.open(io.BytesIO(reply.data)).convert("RGB"))


def _viewer():
    """main_window's own helpers (they need nothing of the window)."""
    from fundusview.ui.main_window import MainWindow

    me = types.SimpleNamespace(_glaucoma_eye=MainWindow._glaucoma_eye)
    me._disc_source = lambda row, rgb: MainWindow._disc_source(me, row, rgb)
    return types.SimpleNamespace(source=me._disc_source,
                                 photo=lambda row, rgb: MainWindow._glaucoma_photo(me, row, rgb),
                                 eye=MainWindow._glaucoma_eye)


# -- 스테레오 보기 -----------------------------------------------------------------------------------------
def test_the_stereo_pictures_are_the_viewers(web_library, app):
    """The frames, 자동 맞춤, each mode's picture, the depth line, 기준점 and 맞춤 해제 — as StereoTab has them."""
    from fundusview.ui.glaucoma_dialog import StereoTab

    db, web, _, _ = web_library
    a, b = _same_eye_pair(db)
    v = _viewer()
    pa, pb = v.photo(a, web.load(a)), v.photo(b, web.load(b))
    mine = S.glaucoma_photo(a, web.load(a))
    assert (mine.eye, mine.disc, mine.disc_px, mine.disc_found, mine.when, mine.caption) == \
        (pa.eye, pa.disc, pa.disc_px, pa.disc_found, pa.when, pa.caption)

    st = StereoTab((pa, pb))
    try:
        ids = [a["id"], b["id"]]
        info = _call(web, "pair", {"ids": ids})
        assert info["valid"] and info["eye"] == a["laterality"] and info["same_day"] and info["why"] == ""
        assert [p["caption"] for p in info["photos"]] == [pa.caption, pb.caption]
        for region in ("disc", "full", "wide"):
            st.set_region(region)
            got = _call(web, "align", {"ids": ids, "region": region})
            assert (got["angle"], got["scale"], got["dx"], got["dy"]) == (st.angle, st.scale, st.dx, st.dy)
            assert got["status"] == st.status.text() and got["size"] == [st.a.shape[1], st.a.shape[0]]
            q = {"ids": ids, "region": region, **{k: got[k] for k in ("angle", "scale", "dx", "dy")}}
            for mode in ("wiggle", "sbs", "cross", "ana", "depth"):
                st.set_mode(mode)
                for phase in ((0, 1) if mode == "wiggle" else (0,)):
                    st._phase = phase
                    prof = {} if st._prof_y is None else {"prof_y": st._prof_y}     # (kept from frame to frame)
                    reply = _call(web, "view", {**q, "mode": mode, "phase": phase, **prof})
                    assert np.array_equal(_png(reply), st.compose()), (region, mode, phase)
                if mode == "depth":
                    said = json.loads(unquote(reply.headers["X-Fundus-Info"]))
                    assert said["status"] == st.status.text() and "시차" in said["status"]
            # the profile through a pressed row; 좌우 바꾸기
            st._on_press(st.a.shape[1] / 2, st.a.shape[0] * 0.3)
            st.set_swap(True)
            for mode in ("depth", "sbs", "wiggle"):
                st.set_mode(mode)
                st._phase = 1
                reply = _call(web, "view", {**q, "mode": mode, "phase": 1, "swap": 1, "prof_y": st._prof_y})
                assert np.array_equal(_png(reply), st.compose()), (region, mode, "swap")
            st.set_swap(False)

        # 기준점: a press in 위글 lays the two exactly on each other there
        st.set_region("disc")
        got = _call(web, "align", {"ids": ids, "region": "disc"})
        st.set_mode("wiggle")
        x, y = st.a.shape[1] * 0.42, st.a.shape[0] * 0.55
        st._on_press(x, y)
        ref = _call(web, "reference", {"ids": ids, "region": "disc", "x": x, "y": y,
                                       **{k: got[k] for k in ("angle", "scale", "dx", "dy")}})
        assert ref["status"] == st.status.text()
        assert (ref["dx"], ref["dy"]) == (st.dx, st.dy)
        assert ref["ok"] == (st.ref is not None) and (not ref["ok"] or ref["ref"] == list(st.ref))
        if ref["ok"]:                                      # 자동 맞춤 again keeps the 기준점
            st.auto_align()
            again = _call(web, "align", {"ids": ids, "region": "disc", "ref": ref["ref"]})
            assert (again["dx"], again["dy"], again["status"]) == (st.dx, st.dy, st.status.text())
            st._phase = 0
            st._marking = False                            # (the page draws the mark over the picture)
            reply = _call(web, "view", {"ids": ids, "region": "disc", "mode": "wiggle", "phase": 0,
                                        **{k: again[k] for k in ("angle", "scale", "dx", "dy")}})
            assert np.array_equal(_png(reply), st.compose())
            st._marking = True
        # the sliders: a shift by hand keeps the turn, held within 좌우 ±60 · 상하 ±40
        st.set_offset(100, -100)
        reply = _call(web, "view", {"ids": ids, "region": "disc", "mode": "ana", "angle": st.angle,
                                    "scale": st.scale, "dx": 100, "dy": -100})
        st.set_mode("ana")
        st._marking = False
        assert (st.dx, st.dy) == (60.0, -40.0) and np.array_equal(_png(reply), st.compose())
    finally:
        st._timer.stop()


def test_pairs_that_are_no_stereo_pair_say_why(web_served):
    c = web_served
    od, os_ = _both_eyes(c.db)
    info = c.get(f"/api/tool/stereo/pair?ids={od['id']},{os_['id']}")
    assert not info["valid"] and info["why"] == S.NEED_SAME_EYE and info["eye"] is None
    status, data, _ = c.raw(f"/api/tool/stereo/view?ids={od['id']},{os_['id']}&mode=sbs")
    assert status == 400 and json.loads(data) == {"error": S.NEED_SAME_EYE, "user": True}
    status, data, _ = c.raw(f"/api/tool/stereo/pair?ids={od['id']}")
    assert status == 400 and json.loads(data)["error"] == S.NEED_TWO
    other = next(r for p in c.db.list_patients() if p["id"] != od["patient_ref"]
                 for r in c.db.images_for_patient(p["id"]))
    status, data, _ = c.raw(f"/api/tool/stereo/pair?ids={od['id']},{other['id']}")
    assert status == 400 and json.loads(data)["error"] == "서로 다른 환자의 사진입니다."
    status, data, _ = c.raw(f"/api/tool/stereo/sheet?ids={od['id']},{other['id']}")
    assert status == 400 and json.loads(data)["error"] == "서로 다른 환자의 사진입니다."
    assert c.raw("/api/tool/stereo/pair?ids=999998,999999")[0] == 400
    assert c.raw(f"/api/tool/stereo/view?ids={od['id']},{os_['id']}&mode=nope")[0] == 400
    # an OD · OS pair is no stereo pair, but the 청구용 한 장 takes it (OD left)
    sheet = c.get(f"/api/tool/stereo/sheet?ids={os_['id']},{od['id']}")
    assert [s["eye"] for s in sheet["sources"]] == ["OD", "OS"]
    assert [s["eye_label"] for s in sheet["sources"]] == [discpair.EYE_LABELS["OD"], discpair.EYE_LABELS["OS"]]
    swapped = c.get(f"/api/tool/stereo/sheet?ids={os_['id']},{od['id']}&swap=1")
    assert [s["eye"] for s in swapped["sources"]] == ["OS", "OD"]


# -- 청구용 한 장 ------------------------------------------------------------------------------------------
def test_the_sheet_is_the_viewers(web_library, app):
    """The layout is render_sheet's, each panel is discpair.panel of the viewer's DiscSource (with or without
    the screen's 감마 · 대비 · 밝기 · 필터), the lines are the viewer's."""
    from fundusview.ui.disc_pair import render_sheet

    db, web, _, _ = web_library
    a, b = _same_eye_pair(db)
    v = _viewer()
    lay = S.sheet_layout()
    blank = np.zeros((discpair.PANEL_PX, discpair.PANEL_PX, 3), np.uint8)
    img, rects = render_sheet([blank, blank], ["OD", "OD"], ["", ""], "환자", "끝")
    assert (lay["w"], lay["h"]) == (img.width(), img.height())
    assert lay["panels"] == [[r.x(), r.y(), r.width(), r.height()] for r in rects]

    sheet = _call(web, "sheet", {"ids": [b["id"], a["id"]], "field": "near"})
    srcs = discpair.order_pair(*(v.source(r, web.load(r)) for r in (b, a)))
    assert [s["id"] for s in sheet["sources"]] == [s.image_id for s in srcs]
    assert [s["caption"] for s in sheet["sources"]] == [s.caption for s in srcs]
    assert [s["eye_label"] for s in sheet["sources"]] == [s.eye_label for s in srcs]
    p = db.get_patient(a["patient_ref"])
    assert sheet["patient_line"].startswith(f"{p['name'] or '(이름 없음)'}  ·  ID {p['patient_id']}")
    assert sheet["footer"].endswith("시신경 유두 중심, 유두 지름의 약 2.5배 범위") and sheet["title"] == S.TITLE
    assert sheet["layout"] == lay and sheet["warn"] == ""
    for key in ("near", "normal", "wide"):
        got = _png(_call(web, "panel", {"id": a["id"], "field": key}))
        assert np.array_equal(got, discpair.panel(v.source(a, web.load(a)), key))
    st = {"channel": "green", "bright": 10, "contrast": 120, "gamma": 140, "invert": False, "auto": True,
          "levels": [0, 255], "ops": [], "rot": 1, "flip": False}
    got = _png(_call(web, "panel", {"id": a["id"], "field": "normal", "adj": json.dumps(st)}))

    def adjusted(rgb):                       # main_window._adjusted with that state on screen
        return imaging.tone(imaging.channel_image(rgb, "green"), brightness=10 / 200.0, contrast=1.2, gamma=1.4,
                            invert=False, auto=True, levels=(0, 255))
    assert np.array_equal(got, discpair.panel(v.source(a, web.load(a)), "normal", adjust=adjusted))
    with pytest.raises(ValueError):
        _call(web, "panel", {"id": a["id"], "field": "huge"})


def test_a_click_on_a_panel_is_the_photos_disc(web_served):
    c = web_served
    a, b = _same_eye_pair(c.db)
    v = _viewer()
    src = v.source(a, c.web.load(a))
    x, y = discpair.to_source_point(src, "normal", 0.4, 0.6)
    n = len(c.changes)
    got = c.post("/api/tool/stereo/sheet_disc", {"id": a["id"], "field": "normal", "u": 0.4, "v": 0.6})
    row = c.db.get_image(a["id"])
    assert (row["disc_x"], row["disc_y"]) == pytest.approx((x, y)) and got["disc"] == pytest.approx([x, y])
    assert got["status"] == f"{src.eye_label}: 유두 위치를 고쳤습니다" and len(c.changes) == n + 1
    assert c.web.describe(row)["disc_manual"]
    # the panel is cut round it now
    status, data, _ = c.raw(f"/api/tool/stereo/panel?id={a['id']}&field=normal")
    after = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
    assert status == 200 and np.array_equal(after, discpair.panel(v.source(row, c.web.load(row)), "normal"))
    # a corner beyond the photo stays on it
    c.post("/api/tool/stereo/sheet_disc", {"id": a["id"], "field": "wide", "u": 0.0, "v": 0.0})
    row = c.db.get_image(a["id"])
    assert row["disc_x"] >= 0 and row["disc_y"] >= 0
    assert c.raw("/api/tool/stereo/sheet_disc", {"id": a["id"], "u": 2, "v": 0.5})[0] == 400


def test_what_is_saved_goes_into_the_record_as_the_viewer_saves_it(web_served):
    c = web_served
    a, b = _same_eye_pair(c.db)
    ids = [a["id"], b["id"]]
    info = c.get(f"/api/tool/stereo/pair?ids={a['id']},{b['id']}")
    al = c.get(f"/api/tool/stereo/align?ids={a['id']},{b['id']}")
    body = {"ids": ids, "region": "disc", "mode": "depth", "version": info["version"], "patient_ref": info["patient_ref"],
            **{k: al[k] for k in ("angle", "scale", "dx", "dy")}}
    n = len(c.changes)
    got = c.post("/api/tool/stereo/record", body)
    row = c.db.get_image(got["id"])
    assert got["note"] == "스테레오 깊이 지도" and got["status"] == "환자 기록에 새 사진으로 저장했습니다 — 스테레오 깊이 지도"
    assert row["modality"] == "glaucoma" and row["laterality"] == a["laterality"] and row["note"] == "스테레오 깊이 지도"
    assert row["patient_ref"] == a["patient_ref"] and row["disc_x"] is None and row["circle_r"] is None
    assert row["fov_deg"] is None and json.loads(row["meta_json"])["derived_from"] == ids
    assert (row["width"], row["height"]) == (720, 840) and len(c.changes) == n + 1
    # the photos changed since the page opened them: open it again
    status, data, _ = c.raw("/api/tool/stereo/record", {**body, "version": ["x", "y"]})
    assert status == 400 and json.loads(data)["error"] == "원본 사진 정보가 바뀌었습니다. 분석을 다시 여세요."
    od, os_ = _both_eyes(c.db)
    status, data, _ = c.raw("/api/tool/stereo/record", {**body, "ids": [od["id"], os_["id"]], "version": None,
                                                          "patient_ref": od["patient_ref"]})
    assert status == 400 and "같은 눈" in json.loads(data)["error"]

    # 청구용 한 장: the sheet the page drew, at the sheet's size, as a 디스크 2장 photo
    lay = S.sheet_layout()
    sheet = np.full((lay["h"], lay["w"], 3), 255, np.uint8)
    sheet[100:200, 100:300] = (10, 120, 30)
    buf = io.BytesIO()
    Image.fromarray(sheet).save(buf, "PNG")
    q = urlencode({"ids": f"{b['id']},{a['id']}"})
    status, data, _ = c.raw(f"/api/tool/stereo/sheet_record?{q}", buf.getvalue(), headers={"Content-Type": "image/png"})
    assert status == 200, data
    got = json.loads(data)["result"]
    row = c.db.get_image(got["id"])
    srcs = discpair.order_pair(*(_viewer().source(r, c.web.load(r)) for r in (a, b)))
    eye = a["laterality"]
    assert row["modality"] == "disc" and row["laterality"] == eye and row["note"] == f"디스크 2장 ({eye} · {eye})"
    assert json.loads(row["meta_json"])["derived_from"] == [s.image_id for s in srcs]
    assert row["circle_r"] is None and row["fov_deg"] is None and (row["width"], row["height"]) == (lay["w"], lay["h"])
    assert np.array_equal(c.web.load(row), sheet)                  # (kept as it was drawn)
    od_os = c.get(f"/api/tool/stereo/sheet?ids={od['id']},{os_['id']}")
    assert [s["eye"] for s in od_os["sources"]] == ["OD", "OS"]
    small = io.BytesIO()
    Image.fromarray(sheet[:100, :100]).save(small, "PNG")
    for data in (small.getvalue(), b"not a picture"):
        status, _, _ = c.raw(f"/api/tool/stereo/sheet_record?{q}", data, headers={"Content-Type": "image/png"})
        assert status == 400
    # a 디스크 2장 is no photo of the fundus to analyse
    status, data, _ = c.raw(f"/api/tool/stereo/pair?ids={a['id']},{got['id']}")
    assert status == 400 and json.loads(data)["error"] == "디스크 2장 사진은 분석할 수 없습니다."


# -- the page ---------------------------------------------------------------------------------------------
def test_the_page_shows_the_stereo_window_and_the_sheet(web_served, web_browser):
    """[Glaucoma] ▾ 스테레오 보기: the two photos (chosen in the window when the screen has not two), each mode,
    a 기준점, the frames, the sliders, 맞춤 해제, saving; 청구용 한 장: a click re-cuts a panel and moves the disc,
    the sheet into the record, to a file, to the printer; and the same view as a tab of another window."""
    c = web_served
    a, b = _same_eye_pair(c.db)
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const [base, ref, ida, idb] = process.argv.slice(2), out = {errors: [], steps: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}, acceptDownloads: true});
  page.on('pageerror', e => out.errors.push(e.message));
  const step = s => out.steps.push(s);
  const idle = () => page.waitForFunction(() => [...document.querySelectorAll('.st-busy, .tw-busy')].every(x => x.hidden));
  const status = () => page.$eval('.st-status', e => e.textContent);
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick(`#ptable tbody tr[data-ref="${ref}"]`);
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click('[data-key="glaucoma"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click('#menu button:has-text("스테레오 보기")');
    await page.waitForSelector('.st-card');
    // the window asks which two when the screen has not two of one eye: the two of the test
    await page.waitForSelector('.st-pick:not([hidden]), .st-photo');
    if (!(await page.$('.st-pick:not([hidden])'))) await page.click('.st-card button:has-text("사진 바꾸기")');
    await page.waitForSelector('.st-pick:not([hidden])');
    out.thumbs = await page.$$eval('.st-pick .picker-th', t => t.length);
    while (await page.$('.st-pick .picker-th.on')) await page.click('.st-pick .picker-th.on');
    for (const id of [ida, idb]) await page.click(`.st-pick .picker-th:has(img[src*="/api/file/${id}/"])`);
    await page.click('.st-pick button:has-text("보기")');
    await page.waitForFunction(() => /좌우 .* px/.test(document.querySelector('.st-status').textContent));
    await idle();
    out.aligned = await status();
    step('aligned');
    // 위글: the two in turn
    await page.waitForTimeout(700);
    out.photos = await page.$$eval('.st-photo', t => t.length);
    for (const [m, label] of [['sbs', '평행'], ['cross', '교차'], ['ana', '적청'], ['depth', '깊이']]) {
      await page.click(`.st-card .seg button[data-value="${m}"]`);
      await page.waitForTimeout(400);
      await idle();
    }
    await page.waitForFunction(() => document.querySelector('.st-status').textContent.includes('시차'));
    out.depth = await status();
    const box = await page.$eval('.st-stage canvas', c => { const r = c.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; });
    await page.mouse.click(box[0] + box[2] / 2, box[1] + box[3] * 0.35);         // the profile's row
    await page.waitForTimeout(500);
    step('depth');
    await page.click('.st-card .seg button[data-value="wiggle"]');
    await page.waitForTimeout(500);
    await page.mouse.click(box[0] + box[2] / 2 - 20, box[1] + box[3] / 2 + 15);  // 기준점
    await page.waitForFunction(() => document.querySelector('.st-status').textContent.includes('기준점'));
    out.reference = await status();
    step('reference');
    await page.click('.st-card .seg button[data-value="wide"]');
    await page.waitForFunction(() => /좌우 .* px/.test(document.querySelector('.st-status').textContent));
    await idle();
    step('wide');
    await page.$eval('.st-dx input', i => { i.value = '12.5'; i.dispatchEvent(new Event('input')); });
    await page.waitForTimeout(400);
    out.slider = await page.$eval('.st-dx .sl-out', e => e.textContent);
    await page.click('.st-card .chk input');
    await page.click('.st-card button:has-text("맞춤 해제")');
    out.cleared = await status();
    await page.waitForTimeout(300);
    await idle();
    step('cleared');
    const dl = page.waitForEvent('download');
    await page.click('.sheet-foot button:has-text("파일로 저장")');
    out.download = (await dl).suggestedFilename();
    await page.click('.sheet-foot button:has-text("환자 기록에 저장")');
    await page.waitForFunction(() => document.querySelector('.tw-status').textContent.includes('환자 기록'));
    out.saved = await page.$eval('.tw-status', e => e.textContent);
    step('saved');
    // 청구용 한 장
    await page.click('.st-card button:has-text("청구용 한 장")');
    await page.waitForSelector('.st-sheet');
    await page.waitForFunction(() => document.querySelectorAll('.st-sheet canvas').length && document.querySelector('.st-opts select').options.length === 3);
    await idle();
    out.fields = await page.$$eval('.st-opts select option', o => o.map(x => x.textContent));
    const sb = await page.$eval('.st-sheet canvas', c => { const r = c.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; });
    // the left panel's middle, a little to the right: the sheet is 2156 × 1374, fitted in the pane
    const s = Math.min((sb[2] - 8) / 2156, (sb[3] - 8) / 1374), ox = sb[0] + (sb[2] - 2156 * s) / 2, oy = sb[1] + (sb[3] - 1374 * s) / 2;
    await page.mouse.click(ox + (56 + 500 + 60) * s, oy + (234 + 500 + 40) * s);
    await page.waitForFunction(() => /유두 위치를 고쳤습니다/.test(document.querySelectorAll('.tw-status')[1]?.textContent || ''));
    out.recentred = await page.$$eval('.tw-status', t => t[1].textContent);
    await idle();
    step('recentred');
    await page.selectOption('.st-opts select', 'wide');
    await page.waitForTimeout(300);
    await idle();
    await page.click('.st-opts button:has-text("좌우 바꾸기")');
    await page.waitForTimeout(300);
    await idle();
    await page.click('.st-opts .chk input');
    await page.waitForTimeout(300);
    await idle();
    const foot = page.locator('.tw').last().locator('.sheet-foot');
    const dl2 = page.waitForEvent('download');
    await foot.locator('button:has-text("파일로 저장")').click();
    out.sheetFile = (await dl2).suggestedFilename();
    await foot.locator('button:has-text("환자 기록에 저장")').click();
    await page.waitForFunction(() => /새 사진으로 저장했습니다/.test(document.querySelectorAll('.tw-status')[1]?.textContent || ''));
    step('sheet saved');
    const popup = page.waitForEvent('popup');
    await foot.locator('button:has-text("인쇄")').click();
    const pw = await popup;
    await pw.waitForLoadState();
    out.printed = await pw.$eval('img', i => i.naturalWidth);
    await pw.close();
    await page.keyboard.press('Escape');                     // the sheet closes: the stereo window cuts again
    await page.waitForFunction(() => document.querySelectorAll('.tw').length === 1);
    await page.keyboard.press('Escape');
    await page.waitForFunction(() => document.querySelectorAll('.tw').length === 0);
    step('closed');
    // the same view as a tab of another window (녹내장 분석)
    out.tab = await page.evaluate(async ([ida, idb]) => {
      const m = await import('/web/t_stereo.js');
      const box = document.createElement('div');
      box.style.cssText = 'position:fixed;left:0;top:0;width:1000px;height:700px;display:flex;flex-direction:column;z-index:99';
      document.body.append(box);
      const said = [];
      const ctx = {photos: [], picks: [], current: null, toast: t => said.push(t), fail: e => said.push('fail ' + e.message),
                   reload: () => {}, state: () => null};
      const done = m.tab_stereo(box, ctx, {ids: [+ida, +idb]});
      for (let i = 0; i < 100 && !(box.fvTab.has() && /px/.test(box.querySelector('.st-status').textContent)); i++)
        await new Promise(r => setTimeout(r, 100));
      const r = {has: box.fvTab.has(), ids: box.fvTab.ids(), eye: box.fvTab.eye(), note: box.fvTab.note(),
                 cards: box.querySelectorAll('.st-card').length, said};
      done(); box.remove();
      return r;
    }, [ida, idb]);
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base, str(a["patient_ref"]), str(a["id"]), str(b["id"]))
    assert not out["errors"], (out["errors"], out["steps"])
    assert out["thumbs"] >= 2 and out["photos"] == 2
    assert "좌우" in out["aligned"] and "시차" in out["depth"] and "기준점" in out["reference"]
    assert out["slider"] == "+12.5 px" and out["cleared"] == "맞춤 해제"
    assert out["download"].endswith(".png") and out["download"].isascii()
    assert out["saved"].startswith("환자 기록에 새 사진으로 저장했습니다 — 스테레오")
    assert out["fields"] == ["가깝게 (유두 지름 ×2.5)", "보통 (유두 지름 ×3.5)", "넓게 (유두 지름 ×5)"]
    assert "유두 위치를 고쳤습니다" in out["recentred"]
    assert out["sheetFile"].endswith(".png") and out["sheetFile"].isascii() and out["printed"] == S.sheet_layout()["w"]
    assert out["tab"]["has"] and out["tab"]["ids"] == [a["id"], b["id"]] and out["tab"]["eye"] == a["laterality"]
    assert out["tab"]["cards"] == 5 and out["tab"]["note"].startswith("스테레오 ") and not out["tab"]["said"]
    kinds = [r["modality"] for r in c.db.images_for_patient(a["patient_ref"])]
    assert kinds.count("glaucoma") == 1 and kinds.count("disc") == 1
    sheet = next(r for r in c.db.images_for_patient(a["patient_ref"]) if r["modality"] == "disc")
    assert (sheet["width"], sheet["height"]) == (S.sheet_layout()["w"], S.sheet_layout()["h"])
    assert c.web.describe(c.db.get_image(a["id"]))["disc_manual"] or c.web.describe(c.db.get_image(b["id"]))["disc_manual"]
