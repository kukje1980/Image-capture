"""Detail on the web page (0.13.70): 유두 3D — the 시신경 유두 pane turned as a surface, as the viewer's 0.13.68
(ui/disc3d_pane.py), the server's answers (webtools/detail.py) held to the viewer's pane itself — and the close-ups
drawn from their own part of the photo at its own size (/api/render with crop), not from the big photo's copy."""
import base64
import io
import json
import os

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _colour_photo(db):
    for p in db.list_patients():
        for r in db.images_for_patient(p["id"]):
            if r["modality"] == "color" and r["laterality"] in ("OD", "OS") and r["disc_x"] is not None and r["circle_r"]:
                return r
    raise AssertionError("no colour photo with its disc")


def _call(web, name, method="GET", query=None, body=None):
    from fundusview import webtools

    q = {k: [str(v)] for k, v in (query or {}).items()}
    data = json.dumps(body).encode() if body is not None else b""
    result, _ = webtools.call(web, "detail", name, method, q, data, {"Content-Type": "application/json"})
    return result


def _decode(jpeg: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB")).astype(int)


def test_the_numbers_are_the_viewers_pane():
    from fundusview.ui import disc3d_pane as viewer
    from fundusview.webtools import detail

    for name in ("FIELD", "TEX_PX", "YAW", "PITCH", "RELIEF", "LIMIT", "TURN", "ZOOM", "ZOOM_RANGE", "MAX_PX",
                 "DELAY_MS", "SHAPES_KEPT", "BG", "NO_DISC", "BADGE"):
        assert getattr(detail, name) == getattr(viewer, name), name


def test_disc3d_answers_what_the_viewers_pane_turns(app, web_library):
    """The square of the photo as shown (Red-free · 선명하게), the shape from the photo as taken, where the square lies
    on the photo (the yellow frame) and the depth — the same as the viewer's Disc3DView for the same photo."""
    from fundusview import discpair, imaging
    from fundusview.ui.disc3d_pane import Disc3DView
    from fundusview.webtools import detail
    from fundusview.webtools.glaucoma import _disc_source

    db, web, settings, _ = web_library
    row = _colour_photo(db)
    got = _call(web, "disc3d", query={"id": row["id"], "ch": "redfree", "ops": "sharpen"})
    rgb = web.load(row)
    shown = imaging.channel_image(imaging.apply_ops(rgb, ("sharpen",)), "redfree")
    disc, geo, *_ = _disc_source(row, (rgb.shape[1], rgb.shape[0]), lambda: rgb)
    size = discpair.disc_diameter_px(geo, disc, (rgb.shape[1], rgb.shape[0]))
    v = Disc3DView()
    v.resize(320, 300)
    try:
        v.set_disc(row["id"], shown, rgb, disc, size, settings.disc3d_method)
        v.show()
        v.flush()
        assert got["field"] == pytest.approx(list(v.field()), abs=0.01)
        H = np.frombuffer(base64.b64decode(got["heights"]), "<f4").reshape(got["m"], got["m"])
        assert np.allclose(H, v._H, atol=1e-6)
        assert got["n"] == v._tex.shape[0] and got["depth"] == pytest.approx(v._depth)
        tex = _decode(base64.b64decode(got["tex"].split(",", 1)[1]))
        assert tex.shape == v._tex.shape and np.abs(tex - v._tex.astype(int)).mean() < 2.5      # (as a JPEG)
        assert got["method"] == settings.disc3d_method and got["badge"] == "3D · 추정"
        view = got["view"]
        assert (view["yaw"], view["pitch"], view["zoom"]) == (detail.YAW, detail.PITCH, detail.ZOOM)
        # drawn by the server (a browser without WebGL): the viewer's own picture at that turn
        frame = _call(web, "disc3d_frame", "POST",
                      body={"id": row["id"], "ch": "redfree", "ops": "sharpen", "yaw": -10, "pitch": 40, "px": 240})
        v.set_view(-10, 40)
        want = v.picture(240)
        assert frame.ctype == "image/jpeg" and np.abs(_decode(frame.data) - want.astype(int)).mean() < 3.0
    finally:
        v.close()
        v.deleteLater()


def test_disc3d_without_a_disc_says_so_and_frames_with_the_tones(web_library):
    from fundusview.webtools import detail

    db, web, _, _ = web_library
    row = _colour_photo(db)
    plain = _decode(_call(web, "disc3d_frame", "POST", body={"id": row["id"], "px": 160}).data)
    dark = _decode(_call(web, "disc3d_frame", "POST", body={"id": row["id"], "px": 160,
                                                            "lut": [v // 2 for v in range(256)]}).data)
    assert plain.shape == (160, 160, 3) and dark.mean() < plain.mean() * 0.8          # the big photo's tones laid on
    with pytest.raises(ValueError):
        _call(web, "disc3d_frame", "POST", body={"id": row["id"], "lut": [1, 2, 3]})
    db.update_image(row["id"], disc_x=None, disc_y=None)
    assert _call(web, "disc3d", query={"id": row["id"]}) == {"note": detail.NO_DISC}
    with pytest.raises(LookupError):
        _call(web, "disc3d_frame", "POST", body={"id": row["id"]})


def test_the_shape_is_worked_out_once_a_photo(web_library, monkeypatch):
    from fundusview import disc3d

    db, web, _, _ = web_library
    row = _colour_photo(db)
    calls = []
    real = disc3d.height_one_photo
    monkeypatch.setattr(disc3d, "height_one_photo", lambda *a, **k: calls.append(a[2]) or real(*a, **k))
    _call(web, "disc3d", query={"id": row["id"], "method": "pallor"})
    _call(web, "disc3d", query={"id": row["id"], "method": "pallor", "ch": "green"})   # other processing: the same shape
    assert calls == ["pallor"]


def test_the_photo_says_its_discs_size(web_library):
    from fundusview import discpair
    from fundusview.webtools.glaucoma import _disc_source

    db, web, _, _ = web_library
    row = _colour_photo(db)
    info, _ = web.photo(row["id"])
    size = (row["width"], row["height"])
    disc, geo, *_ = _disc_source(row, size, lambda: web.load(row))
    assert info["disc_px"] == pytest.approx(discpair.disc_diameter_px(geo, disc, size), abs=0.01)


def test_a_part_of_the_photo_at_its_own_size(web_served):
    """Detail's close-ups: /api/render with crop — the part, cut from the photo through its processing worked out on
    the whole photo (as the viewer's big photo), at its own size (or ``max``), the part sent said in X-Crop."""
    from fundusview import imaging

    db, web = web_served.db, web_served.web
    row = _colour_photo(db)
    rgb = web.load(row)
    status, data, head = web_served.raw(f"/api/render/{row['id']}?ch=green&ops=enhance&max=4096&crop=-20.5,30,200,150.2")
    assert status == 200 and head["X-Crop"] == "0,30,180,151"
    want = imaging.channel_image(imaging.apply_ops(rgb, ("enhance",)), "green")[30:181, 0:180]
    assert np.abs(_decode(data) - want.astype(int)).mean() < 2.5
    status, data, _ = web_served.raw(f"/api/render/{row['id']}?max=64&crop=0,0,400,200")
    assert status == 200 and _decode(data).shape[:2] == (32, 64)                   # (made smaller to send)
    for bad in ("1,2,3", "0,0,0,10", "x,0,5,5", f"{rgb.shape[1] + 5},0,10,10"):
        assert web_served.raw(f"/api/render/{row['id']}?crop={bad}")[0] == 400, bad


DETAIL = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], gl = process.argv[3] === 'gl', shot = process.argv[4], out = {errors: [], crops: []};
  const b = await chromium.launch({args: gl ? ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']
                                            : ['--disable-webgl', '--disable-3d-apis']});
  // (a small window: the big photo is sent smaller than it is, so the close-ups ask for their part)
  const ctx = await b.newContext({viewport: {width: 960, height: 680}});
  const page = await ctx.newPage();
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('request', r => { if (r.url().includes('crop=')) out.crops.push(r.url()); });
  const look = () => page.evaluate(() => {
    const v = document.querySelector('#detailMain .pv').view, p = document.querySelector('.d3')?.pane;
    const d = v.rois && v.rois.disc;
    return {mode: !document.querySelector('#detail').hidden ? 'detail' : 'other',
            on: document.querySelector('.cu-3d').classList.contains('on'),
            shown: !!document.querySelector('.cu-d3') && !document.querySelector('.cu-d3').hidden,
            flat: !document.querySelector('#closeups .cu:last-child .cu-body > canvas').hidden,
            badge: !!p && !p.badge.hidden, note: p ? p.note.textContent : null,
            gl: !!p && !p.gl.hidden, field: p && v.info ? p.field(v.info.id) : null,
            frame: d ? [d.x, d.y, d.w, d.h] : null, disc: v.info && v.info.disc, W: v.W, H: v.H,
            sharp: (document.querySelector('#closeups .cu').closeup.sharp || {}).box || null,
            stored: localStorage.getItem('fv.disc3d')};
  });
  const discAt = () => page.evaluate(() => {
    const v = document.querySelector('#detailMain .pv').view, r = v.canvas.getBoundingClientRect(), [x, y] = v.toScreen(...v.info.disc);
    return [r.left + x, r.top + y, r.left + 30, r.top + 30];
  });
  try {
    await page.goto(base + '/');
    await page.waitForSelector('#login:not([hidden])');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.keyboard.press('Control+5');
    await page.waitForSelector('#detail:not([hidden])');
    await page.waitForFunction(() => document.querySelector('#closeups .cu').closeup.sharp, null, {timeout: 30000});
    out.flat = await look();
    await page.click('.cu-3d');                                   // [유두 3D]
    await page.waitForFunction(() => { const p = document.querySelector('.d3')?.pane; return p && !p.badge.hidden; }, null, {timeout: 60000});
    await page.waitForTimeout(400);
    out.on = await look();
    if (shot) await page.locator('.d3').screenshot({path: shot});
    const box = await page.locator('.d3').boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 + 60, box.y + box.height / 2 + 20, {steps: 4});
    await page.mouse.up();
    out.turned = await page.evaluate(() => { const p = document.querySelector('.d3').pane; return [p.yaw, p.pitch]; });
    await page.mouse.wheel(0, -200);
    out.zoom = await page.evaluate(() => document.querySelector('.d3').pane.zoom);
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, {button: 'right'});
    out.reset = await page.evaluate(() => { const p = document.querySelector('.d3').pane; return [p.yaw, p.pitch, p.zoom]; });
    await page.dblclick('.d3');                                    // the turned disc double-clicked: flat again
    await page.waitForTimeout(200);
    out.off = await look();
    const [dx, dy, ox, oy] = await discAt();
    await page.mouse.dblclick(dx, dy);                             // the disc of the big photo: 3D
    await page.waitForFunction(() => { const p = document.querySelector('.d3')?.pane; return p && !p.badge.hidden; }, null, {timeout: 60000});
    out.bigDisc = await look();
    await page.reload();                                           // kept in this browser
    await page.waitForSelector('#login:not([hidden]), #plw:not([hidden]), #detail:not([hidden])');
    out.reloaded = await page.evaluate(() => localStorage.getItem('fv.disc3d'));
    out.elsewhere = null;
    if (await page.$('#login:not([hidden])')) { await page.fill('#key', 'test'); await page.click('#login button'); }
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.keyboard.press('Control+5');
    await page.waitForFunction(() => { const p = document.querySelector('.d3')?.pane; return p && !p.badge.hidden; }, null, {timeout: 60000});
    out.again = await look();
    const [, , ex, ey] = await discAt();
    await page.mouse.dblclick(ex + 200, ey + 200);                 // not on the disc: Simple, as before
    await page.waitForTimeout(400);
    out.elsewhere = await page.evaluate(() => document.querySelector('#detail').hidden ? 'simple' : 'detail');
    await page.keyboard.press('Control+5');                        // back on Detail, 3D on: a photo without its disc …
    await page.waitForFunction(() => { const p = document.querySelector('.d3')?.pane; return p && !p.badge.hidden; }, null, {timeout: 60000});
    out.noDisc = await page.evaluate(async () => {
      const v = document.querySelector('#detailMain .pv').view, p = document.querySelector('.d3').pane;
      v.setPhoto({...v.info, disc: null}, v.st, {keepView: true});
      await new Promise(r => setTimeout(r, 300));
      return {note: p.note.textContent, badge: !p.badge.hidden, frame: v.rois ? v.rois.disc || null : null};
    });
    out.none = await page.evaluate(async () => {                   // … and none at all (deleted): nothing turned, no loop
      const v = document.querySelector('#detailMain .pv').view, p = document.querySelector('.d3').pane;
      v.setPhoto(null);
      await new Promise(r => setTimeout(r, 300));
      return {note: p.note.textContent, badge: !p.badge.hidden, data: p.data};
    });
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


@pytest.mark.parametrize("gl", ["gl", "nogl"])
def test_disc3d_in_a_browser(web_served, web_browser, tmp_path, gl):
    """The [유두 3D] button in the disc pane's heading (lit), the yellow frame on the big photo = the square turned,
    drag · wheel · right click · double click, a double click on the big photo's disc (elsewhere: Simple, as before),
    kept in the browser — with WebGL, and drawn by the server without it. The close-ups ask for their part of the photo."""
    shot = tmp_path / "pane.png"
    got = web_browser(DETAIL, web_served.base, gl, str(shot))
    assert not got["errors"], got["errors"]
    flat = got["flat"]
    assert flat["mode"] == "detail" and not flat["on"] and flat["flat"] and not flat["shown"]
    assert got["crops"] and flat["sharp"]                                     # the close-ups: their own part
    on = got["on"]
    assert on["on"] and on["shown"] and not on["flat"] and on["badge"] and on["note"] == "" and on["stored"] == "1"
    assert on["gl"] is (gl == "gl")
    x, y, side = on["field"]
    assert side > 0 and abs(x + side / 2 - on["disc"][0]) < 0.6 and abs(y + side / 2 - on["disc"][1]) < 0.6
    fx, fy, fw, fh = on["frame"]                                              # the frame: the square, inside the photo
    assert fw == pytest.approx(min(x + side, on["W"]) - max(x, 0), abs=0.01)
    assert fh == pytest.approx(min(y + side, on["H"]) - max(y, 0), abs=0.01)
    pane = np.asarray(Image.open(shot).convert("RGB")).astype(int)
    assert (np.abs(pane - [12, 12, 13]).sum(axis=2) > 30).mean() > 0.2       # a picture, not the empty pane
    yaw, pitch = got["turned"]
    assert yaw == pytest.approx(-24 + 60 * 0.35) and pitch == pytest.approx(30 - 20 * 0.35)
    assert got["zoom"] > 0.92
    assert got["reset"] == [-24, 30, 0.92]
    off = got["off"]
    assert not off["on"] and off["flat"] and not off["shown"] and off["stored"] == "0"
    assert off["frame"] != on["frame"]                                       # the flat pane's frame again
    assert got["bigDisc"]["on"] and got["bigDisc"]["badge"]
    assert got["reloaded"] == "1" and got["again"]["on"] and got["again"]["badge"]
    assert got["elsewhere"] == "simple"
    assert got["noDisc"] == {"note": "시신경 유두를 찾지 못했습니다\n큰 사진에서 오른쪽 클릭 → 시신경유두로 지정",
                             "badge": False, "frame": None}
    assert got["none"] == {"note": "", "badge": False, "data": None}
