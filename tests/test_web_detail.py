"""Detail's 유두 3D and 박리 3D's 전체 안저 입체 on the web page (webtools/detail.py · web/t_disc3d.js ·
web/t_field3d.js): the square turned, the shape, the C/D lines found and set by hand are the viewer's
(disc_detail, ui/disc3d_pane.py); the surface carries the photo as the page shows it (its processing); the lines
set by hand are kept with the photo as the viewer keeps them."""
import io
import json

import numpy as np
import pytest
from PIL import Image

from fundusview import disc3d, disc_detail, discpair, imaging, photos
from fundusview.webtools import Req
from fundusview.webtools import glaucoma as W

T = "/api/tool/detail/"


def _disc_rows(db):
    rows = [r for p in db.list_patients() for r in db.images_for_patient(p["id"])]
    return sorted((r for r in rows if r["disc_x"] is not None and r["modality"] not in W.SKIP), key=lambda r: r["id"])


def _picture(data) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).astype(np.int16)


def _field(req, row):
    size = (row["width"], row["height"])
    disc, geo, *_ = W._disc_source(row, size, lambda: req.pixels(row))
    return disc_detail.field_of(disc, discpair.disc_diameter_px(geo, disc, size)), disc


def test_the_disc_turned_is_the_viewers(web_served):
    """The square, the shape and the lines found are what the viewer's pane works out for the photo."""
    c = web_served
    row = _disc_rows(c.db)[0]
    req = Req(c.web, {})
    fld, disc = _field(req, row)
    r = c.get(f"{T}disc?id={row['id']}")
    assert r["field"] == pytest.approx(fld, abs=0.01) and r["m"] > 16
    assert r["tex_px"] == disc_detail.TEX_PX and r["depth"] == pytest.approx(disc_detail.depth_px())
    assert r["view_dist"] == disc3d.VIEW_DIST and r["marks"] is None
    src = disc_detail.cut(req.pixels(row), disc[0], disc[1], fld[2])
    H, auto = disc_detail.shape(src, c.settings.disc3d_method)
    status, data, head = c.raw(f"{T}disc_heights?id={row['id']}")
    assert status == 200 and int(head["X-Size"]) == H.shape[0]
    assert np.allclose(np.frombuffer(data, "<f4").reshape(H.shape), H, atol=1e-6)
    if auto is None:
        assert r["auto"] is None
    else:
        assert np.allclose(r["auto"]["disc"], auto["disc"], atol=0.006)
        assert np.allclose(r["auto"]["cup"], auto["cup"], atol=0.006)
        assert r["auto"]["found"] == auto["found"]


def test_no_disc_marked_says_so(web_served):
    c = web_served
    row = _disc_rows(c.db)[0]
    c.db.update_image(row["id"], disc_x=None, disc_y=None)
    r = c.get(f"{T}disc?id={row['id']}")
    assert r == {"field": None, "note": disc_detail.NO_DISC}
    status, _data, _ = c.raw(f"{T}disc_tex?id={row['id']}")
    assert status == 404


def test_the_texture_is_the_photo_as_the_page_shows_it(web_served):
    """As taken it is the photo cut round its disc; with a filter and a processing step it is that photo, as the
    viewer lays the photo as shown (Disc3DView.set_disc's texture)."""
    c = web_served
    row = _disc_rows(c.db)[0]
    req = Req(c.web, {})
    fld, _disc = _field(req, row)
    x0, y0, side = fld
    rgb = req.pixels(row)
    plain = _picture(c.raw(f"{T}disc_tex?id={row['id']}")[1])
    want = disc_detail.cut(rgb, x0 + side / 2, y0 + side / 2, side).astype(np.int16)
    assert plain.shape == (disc_detail.TEX_PX, disc_detail.TEX_PX, 3) and np.abs(plain - want).mean() < 3
    green = _picture(c.raw(f"{T}disc_tex?id={row['id']}&ch=green&ops=enhance")[1])
    shown = imaging.channel_image(imaging.apply_ops(rgb, ("enhance",)), "green")
    want = disc_detail.cut(shown, x0 + side / 2, y0 + side / 2, side).astype(np.int16)
    assert np.abs(green - want).mean() < 3 and np.abs(green - plain).mean() > 5
    assert np.abs(green[..., 0] - green[..., 1]).max() <= 3        # (the G filter: grey)


def test_the_lines_set_by_hand_are_kept_as_the_viewer_keeps_them(web_served):
    c = web_served
    row = _disc_rows(c.db)[0]
    r = c.get(f"{T}disc?id={row['id']}")
    disc = np.asarray(r["auto"]["disc"]) if r["auto"] else None
    if disc is None:
        pytest.skip("no lines found on this photo")
    mid = disc.mean(axis=0)
    cup = mid + (disc - mid) * 0.6
    before = len(c.changes)
    assert c.post(f"{T}disc_cd", {"id": row["id"], "disc": disc.tolist(), "cup": cup.tolist()}) == {"ok": True, "hand": True}
    assert len(c.changes) == before + 1                           # (the other computers are told)
    kept = photos.meta_of(c.db.get_image(row["id"]))["cd"]
    assert kept == disc_detail.to_photo({"disc": disc, "cup": cup}, r["field"])
    again = c.get(f"{T}disc?id={row['id']}")
    assert np.allclose(again["marks"]["cup"], cup, atol=0.25) and np.allclose(again["marks"]["disc"], disc, atol=0.25)
    # [↺ 자동]: taken away (the rest of meta_json stays)
    assert c.post(f"{T}disc_cd", {"id": row["id"], "auto": True}) == {"ok": True, "hand": False}
    assert "cd" not in photos.meta_of(c.db.get_image(row["id"]))
    assert c.get(f"{T}disc?id={row['id']}")["marks"] is None
    status, data, _ = c.raw(f"{T}disc_cd", {"id": row["id"], "disc": [[1, 2]], "cup": cup.tolist()})
    assert status == 400


def test_the_whole_field_carries_the_photo_as_shown(web_served):
    """전체 안저 입체 in place: the whole field's texture with the page's filter — the same frame as taken."""
    c = web_served
    row = _disc_rows(c.db)[0]
    plain = _picture(c.raw(f"/api/tool/glaucoma/disc_whole_tex?ids={row['id']}")[1])
    green = _picture(c.raw(f"/api/tool/glaucoma/disc_whole_tex?ids={row['id']}&ch=green")[1])
    assert plain.shape == green.shape == (disc3d.WHOLE_PX, disc3d.WHOLE_PX, 3)
    assert np.abs(green[..., 1] - plain[..., 1]).mean() < 3        # (the same frame: green is green)
    assert np.abs(green[..., 0] - green[..., 1]).max() <= 3


def test_the_area_is_listed(web_served):
    assert {"disc", "disc_heights", "disc_tex", "disc_cd"} <= set(web_served.get("/api/tool")["areas"]["detail"])
    assert json.dumps(disc_detail.NO_DISC, ensure_ascii=False)


def test_the_processing_buttons_show_the_viewers_pictures(web_served):
    """The 영상 처리 buttons show the sample photo with their effect, as the viewer's toolbar does (fundus_icons:
    the same pictures) — open to anyone (no patient's photo), a name not one of them is not found."""
    import urllib.error
    import urllib.request

    from fundusview import fundus_icons
    from fundusview.ui import toolbars

    c = web_served
    assert toolbars._effect is fundus_icons.effect                              # (the viewer draws the same)
    for name in ("sharpen", "red", "negative", "original"):
        with urllib.request.urlopen(f"{c.base}/icon/fundus/{name}.png") as r:   # (no password)
            assert r.headers["Content-Type"] == "image/png"
            got = np.asarray(Image.open(io.BytesIO(r.read())).convert("RGB"))
        assert np.array_equal(got, fundus_icons.effect(name)), name
    for bad in ("nope.png", "sharpen.jpg", "../app.js"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"{c.base}/icon/fundus/{bad}")
        assert e.value.code == 404


DETAIL_PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await b.newPage({viewport: {width: 1366, height: 900}, deviceScaleFactor: 1});
  page.on('pageerror', e => out.errors.push(e.message));
  let step = 'start';
  const msg = () => page.$eval('#stMsg', e => e.textContent);
  const pane = () => page.evaluate(() => {
    const p = document.querySelector('.d3-pane'), b = document.querySelector('.cu-3d');
    return {shown: !!(p && p.offsetParent), pressed: b && b.getAttribute('aria-pressed'), kept: localStorage.getItem('fv.disc3d'),
            canvas: !!(document.querySelector('#closeups canvas.cu-canvas, #closeups .cu-body > canvas') || {}).offsetParent,
            cd: p && p.pane ? p.pane.cdValue() : null, note: p && p.pane ? p.pane.note : null};
  });
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForSelector('#ptable tbody tr');
    await page.dblclick('#ptable tbody tr[data-ref]:has-text("김민수")');
    await page.waitForSelector('#simple .cell');
    step = 'simple';                                       // the cells as the viewer's: the title, the one worked on framed
    out.simple = await page.evaluate(() => ({heads: [...document.querySelectorAll('#simple .cell-head')].map(h => h.textContent.trim()),
      on: document.querySelectorAll('#simple .cell.on').length, badge: !!document.querySelector('#simple .cell-head .eye-badge.OD'),
      books: [...document.querySelectorAll('#books button[data-book]')].map(x => getComputedStyle(x, '::after').content),
      fundus: [...document.querySelectorAll('#procbar .tb .ic.fundus img')].map(i => i.getAttribute('src'))}));
    step = 'detail';
    await page.click('[data-key="view:detail"]');
    await page.waitForSelector('#detail:not([hidden])');
    await page.waitForTimeout(800);
    out.head = await page.$$eval('#closeups .cu-go', t => t.map(x => x.textContent.replace(/\s+/g, ' ').trim()));
    out.before = await pane();
    step = 'disc3d';
    await page.click('.cu-3d');
    await page.waitForFunction(() => { const p = document.querySelector('.d3-pane'); return p && p.pane && (p.pane.cdValue() !== null || p.pane.note); }, null, {timeout: 60000});
    out.on = await pane();
    step = 'kept';                                         // remembered: on again on the next visit
    await page.reload();
    await page.waitForSelector('#ptable tbody tr');
    await page.dblclick('#ptable tbody tr[data-ref]:has-text("김민수")');
    await page.waitForSelector('#simple .cell');
    await page.click('[data-key="view:detail"]');
    await page.waitForFunction(() => { const p = document.querySelector('.d3-pane'); return p && p.offsetParent && p.pane && (p.pane.cdValue() !== null || p.pane.note); }, null, {timeout: 60000});
    out.again = await pane();
    step = 'flat';                                         // a double click on it: the flat close-up again
    const r = await page.$eval('.d3-pane', e => { const b = e.getBoundingClientRect(); return [b.x + 12, b.y + b.height - 12]; });
    await page.mouse.dblclick(r[0], r[1]);
    await page.waitForTimeout(300);
    out.flat = await pane();
    step = 'field3d';                                      // 박리 3D: over the big photo; Esc: the flat photo
    await page.click('#procbar [data-key="rd3d"]', {position: {x: 10, y: 10}});
    await page.waitForSelector('#detailMain .f3:not([hidden])', {timeout: 30000});
    await page.waitForFunction(() => { const f = document.querySelector('.f3'); return f.pane.hasPicture() || /WebGL|만들 수 없습니다/.test(f.pane.note); }, null, {timeout: 90000});
    out.field = await page.evaluate(() => { const f = document.querySelector('.f3'); return {pic: f.pane.hasPicture(), id: f.pane.id, note: f.pane.note}; });
    out.fieldMsg = await msg();
    await page.click('#cmdbar [data-key="save"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click('#menu button:has-text("환자 기록")');
    await page.waitForTimeout(300);
    out.record = await msg();
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
    await page.waitForTimeout(300);
    out.esc = await page.evaluate(() => !!document.querySelector('.f3:not([hidden])'));
  } catch (e) { out.errors.push(step + ': ' + String(e && e.stack || e)); }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def test_detail_turns_the_disc_and_the_whole_field_as_the_viewer(web_served, web_browser):
    """On the page as in the viewer: Simple's cells carry their title (OD/OS badge · when · kind) and the one worked
    on is framed; the bookmarks say how many photos; the 영상 처리 buttons show their pictures. Detail's 시신경 유두
    close-up turns in 3D with its button (C/D worked out, kept for the next visit, a double click flat again); 박리 3D
    turns the whole field over the big photo — not saved to the patient's record as a photo — and Esc ends it."""
    c = web_served
    out = web_browser(DETAIL_PAGE, c.base, timeout=400)
    assert not out["errors"], out
    s = out["simple"]
    assert s["heads"] and all("컬러" in h for h in s["heads"]) and s["on"] == 1 and s["badge"], s
    assert all("장" in x for x in s["books"]), s["books"]
    assert "/icon/fundus/sharpen.png" in s["fundus"] and "/icon/fundus/original.png" in s["fundus"], s["fundus"]
    assert out["head"][0].startswith("황반") and out["head"][1].startswith("시신경 유두"), out["head"]
    assert out["before"]["pressed"] == "false" and not out["before"]["shown"]
    on = out["on"]
    assert on["shown"] and on["pressed"] == "true" and on["kept"] == "1", on
    assert on["cd"] is None or 0 < on["cd"] < 1, on
    assert out["again"]["shown"] and out["again"]["pressed"] == "true"
    assert not out["flat"]["shown"] and out["flat"]["pressed"] == "false" and out["flat"]["kept"] == "0"
    f = out["field"]
    assert f["pic"] or f["note"], f
    assert out["fieldMsg"].startswith("박리 3D — 전체 안저 입체")
    if f["pic"]:
        assert out["record"].startswith("전체 안저 입체는 환자 기록에 사진으로 저장하지 않습니다"), out["record"]
    assert not out["esc"]
