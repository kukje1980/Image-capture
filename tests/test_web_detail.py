"""Detail on the web page (0.13.74): 유두 3D — the 시신경 유두 pane turned as a surface, as the viewer's 0.13.68 · 0.13.70
(ui/disc3d_pane.py: with its C/D lines), the server's answers (webtools/detail.py) held to the viewer's pane itself —
and the close-ups drawn from their own part of the photo at its own size (/api/render with crop), not from the big
photo's copy."""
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
                 "DELAY_MS", "SHAPES_KEPT", "BG", "NO_DISC", "BADGE", "GRAB_PX", "LINE_PX", "SIZE_RANGE", "CD_NONE"):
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
        # C/D: the lines as the pane finds them (texture px), none set by hand
        cd = got["cd"]
        assert v._auto is not None and cd["found"] == v._auto["found"] and got["marks"] is None
        for w in ("disc", "cup"):
            assert np.allclose(cd[w], v._auto[w], atol=0.001), w
        assert got["lines"] == {"grab_px": 10, "line_px": 7, "size_range": [0.3, 3.0], "none": detail.CD_NONE}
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


def test_cd_lines_set_by_hand_are_the_photos(app, web_library):
    """Lines set by hand on the web page are kept with the photo as the viewer keeps them (meta_json["cd"], photo px)
    — sent with the photo again, and what the viewer's pane shows for it; null: as found again."""
    from fundusview import glaucoma as G

    db, web, _, _ = web_library
    row = _colour_photo(db)
    got = _call(web, "disc3d", query={"id": row["id"]})
    x0, y0, side = got["field"]
    k = side / got["n"]
    photo = {w: [[(x + 0.5) * k + x0, (y + 0.5) * k + y0] for x, y in got["cd"][w]] for w in ("disc", "cup")}
    c = np.mean(photo["cup"], axis=0)
    photo["cup"] = [[c[0] + (x - c[0]) * 1.4, c[1] + (y - c[1]) * 1.4] for x, y in photo["cup"]]    # a larger cup
    saved = _call(web, "disc3d_cd", "POST", body={"id": row["id"], "marks": photo})["marks"]
    assert len(saved["disc"]) == len(saved["cup"]) == G.RING
    meta = json.loads(db.get_image(row["id"])["meta_json"])
    assert meta["cd"] == saved and np.allclose(saved["cup"], photo["cup"], atol=0.05)
    again = _call(web, "disc3d", query={"id": row["id"]})
    assert again["marks"] == saved and again["cd"] == got["cd"]          # (the lines as found: the same still)
    for bad in ({"disc": [[1, 2]] * 8}, {"disc": [[1, 2]] * 7, "cup": [[1, 2]] * 8}, {"disc": [[1, "x"]] * 8, "cup": [[1, 2]] * 8},
                [[1, 2]] * 8, "x"):
        with pytest.raises(ValueError):
            _call(web, "disc3d_cd", "POST", body={"id": row["id"], "marks": bad})
    assert json.loads(db.get_image(row["id"])["meta_json"])["cd"] == saved        # (nothing kept of those)
    meta["cd"] = {"disc": "?"}                                                    # (one the pane cannot read: as found)
    db.update_image(row["id"], meta_json=meta)
    assert _call(web, "disc3d", query={"id": row["id"]})["marks"] is None
    db.update_image(row["id"], meta_json={**meta, "cd": saved})
    assert _call(web, "disc3d_cd", "POST", body={"id": row["id"], "marks": None}) == {"marks": None}
    assert "cd" not in json.loads(db.get_image(row["id"])["meta_json"])
    assert _call(web, "disc3d", query={"id": row["id"]})["marks"] is None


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



@pytest.mark.parametrize("ops,turn", [((), (0.62, 0.0, 0.0, 0.62, 17.4, -9.25)),      # smaller than it is, a part off
                                      (("sharpen",), (0.0, 1.62, -1.62, 0.0, 300.5, -60.3)),   # turned 90°, nearer
                                      (("enhance",), (-0.7, 0.0, 0.0, 0.7, 330.2, -40.9))])     # flipped
def test_a_pane_drawn_as_the_viewer_draws_it(app, web_served, ops, turn):
    """뷰어와 같은 화질 (/api/view): the photo through its processing at its own size, drawn through the pane's own
    transform as Qt draws the viewer's big photo (QPainter, SmoothPixmapTransform) — the same picture, to rounding —
    and without loss (PNG)."""
    from PySide6.QtGui import QColor, QImage, QPainter, QTransform

    from fundusview import imaging
    from fundusview.ui.image_view import from_qimage, to_pixmap

    db, web = web_served.db, web_served.web
    row = _colour_photo(db)
    shown = imaging.channel_image(imaging.apply_ops(web.load(row), ops), "green")
    W, H = 420, 300                                          # (the photo: some 540 × 410)
    a, b, c, d, e, f = turn                                  # the photo → the pane (canvas order)
    det = a * d - b * c
    inv = (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)
    status, data, head = web_served.raw(f"/api/view/{row['id']}?ch=green&ops={','.join(ops)}"
                                        f"&view={','.join(repr(v) for v in inv)}&size={W},{H}")
    assert status == 200 and head["Content-Type"] == "image/png" and data[:8] == b"\x89PNG\r\n\x1a\n"
    got = np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).astype(int)
    img = QImage(W, H, QImage.Format.Format_RGB32)
    img.fill(QColor(0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setTransform(QTransform(a, b, c, d, e, f))
    p.drawPixmap(0, 0, to_pixmap(shown))
    p.end()
    want = from_qimage(img)[..., :3].astype(int)
    yy, xx = np.mgrid[0:H, 0:W] + 0.5                         # (the photo's own edge aside: Qt's is its own)
    px, py = inv[0] * xx + inv[2] * yy + inv[4], inv[1] * xx + inv[3] * yy + inv[5]
    inside = (px > 1.5) & (py > 1.5) & (px < shown.shape[1] - 1.5) & (py < shown.shape[0] - 1.5)
    assert inside.mean() > 0.2, inside.mean()
    # Rounding only (Qt and OpenCV weigh the four pixels in fixed point, each its own way): every pixel within 3 levels, nearly
    # all within 1 (the demo photos: max 2–3, ≥ 96 % within 1, mean 0.26–0.63 — which photo is first changes from
    # run to run). Half a pixel off, the same photos differ by 28–189 levels somewhere.
    diff = np.abs(got - want)[inside]
    far = np.argwhere(inside & (np.abs(got - want).max(axis=2) > 3))
    assert diff.max() <= 3 and (diff <= 1).mean() > 0.94 and diff.mean() < 0.8, \
        (diff.mean(), diff.max(), (diff <= 1).mean(), len(far), far[:5].tolist(), shown.shape)
    assert (got[~inside & ((px < -2) | (py < -2))] == 0).all()                     # black off the photo
    for bad in ("view=1,0,0,1,0&size=10,10", "view=0,0,0,0,0,0&size=10,10", "view=1,0,0,1,0,0&size=0,10",
                "view=1,0,0,1,0,0&size=5000,5000", "view=1,0,0,1,nan,0&size=10,10", "view=1,0,0,1,0,0"):
        assert web_served.raw(f"/api/view/{row['id']}?{bad}")[0] == 400, bad



def test_a_pane_drawn_without_opencv_is_the_same(monkeypatch):
    """imaging.warp_affine without OpenCV (PIL): the same map, the same bilinear picture (to rounding)."""
    from fundusview import imaging

    cv2 = pytest.importorskip("cv2")
    a = cv2.GaussianBlur((np.random.default_rng(1).random((200, 260, 3)) * 255).astype(np.uint8), (0, 0), 2)
    for m in ([[1 / 0.62, 0, 3.3], [0, 1 / 0.62, -2.1]], [[0, 0.4, 5.2], [-0.4, 0, 150.7]], [[-1.3, 0, 240.0], [0, 1.3, 10.0]]):
        m = np.array(m)
        want = imaging.warp_affine(a, m, (150, 110)).astype(int)
        with monkeypatch.context() as mp:
            mp.setattr(imaging, "cv2", None)
            got = imaging.warp_affine(a, m, (150, 110)).astype(int)
        yy, xx = np.mgrid[0:110, 0:150]
        sx, sy = m[0, 0] * xx + m[0, 1] * yy + m[0, 2], m[1, 0] * xx + m[1, 1] * yy + m[1, 2]
        inside = (sx > 1) & (sy > 1) & (sx < a.shape[1] - 2) & (sy < a.shape[0] - 2)
        assert got.shape == want.shape and np.abs(got - want)[inside].max() <= 1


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
  page.on('request', r => { if (r.url().includes('crop=') || r.url().includes('/api/view/')) out.crops.push(r.url()); });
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
            sharp: (() => { const c = document.querySelector('#closeups .cu').closeup; return c.exact.got ? 'exact' : (c.sharp || {}).box || null; })(),
            stored: localStorage.getItem('fv.disc3d'), zoom: p ? p.zoom : null, zoomKept: localStorage.getItem('fv.disc3d.zoom')};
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
    await page.waitForFunction(() => { const c = document.querySelector('#closeups .cu').closeup; return c.sharp || c.exact.got; }, null, {timeout: 30000});
    out.flat = await look();
    await page.click('.cu-3d');                                   // [유두 3D]
    await page.waitForFunction(() => { const p = document.querySelector('.d3')?.pane; return p && !p.badge.hidden; }, null, {timeout: 60000});
    await page.waitForTimeout(400);
    out.on = await look();
    if (shot) await page.locator('.d3').screenshot({path: shot});
    const box = await page.locator('.d3').boundingBox();
    await page.mouse.move(box.x + box.width * 0.9, box.y + box.height * 0.85);     // (off the C/D lines: the disc turns)
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.9 + 60, box.y + box.height * 0.85 + 20, {steps: 4});
    await page.mouse.up();
    out.turned = await page.evaluate(() => { const p = document.querySelector('.d3').pane; return [p.yaw, p.pitch]; });
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.wheel(0, -200);
    out.zoom = await page.evaluate(() => document.querySelector('.d3').pane.zoom);
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, {button: 'right'});
    out.reset = await page.evaluate(() => { const p = document.querySelector('.d3').pane; return [p.yaw, p.pitch, p.zoom]; });
    // C/D on the turned disc (the viewer's 0.13.70): where a point of a line (or of the curve between two) is on the
    // screen, and the middle of that line
    // (along: of the curve between two points, the place farthest on the screen from every point — on the line)
    const at = (w, i, along) => page.evaluate(async ([w, i, along]) => {
      const {curve} = await import('/web/t_glaucoma.js');
      const p = document.querySelector('.d3').pane, r = p.el.getBoundingClientRect(), v = p.turned(), pts = p.lines[w];
      const mid = pts.reduce((s, q) => [s[0] + q[0] / pts.length, s[1] + q[1] / pts.length], [0, 0]);
      let pt = pts[i];
      if (along) {
        const dots = v.project([...p.lines.disc, ...p.lines.cup]), line = curve(pts), seen = v.project(line);
        const far = j => Math.min(...dots.map(([x, y]) => Math.hypot(x - seen[j][0], y - seen[j][1])));
        let best = 12;
        for (let j = 12; j < line.length; j += 24) if (far(j) > far(best)) best = j;
        pt = line[best];
      }
      const [[X, Y], [cx, cy]] = v.project([pt, mid]), k = r.width / v.g.W;
      return [r.left + X * k, r.top + Y * k, r.left + cx * k, r.top + cy * k];
    }, [w, i, along]);
    const cdNow = () => page.evaluate(() => {
      const p = document.querySelector('.d3').pane, c = p.over, d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let drawn = 0;
      for (let i = 3; i < d.length; i += 4) if (d[i]) drawn++;
      return {v: p.vertical(), cd: p.cd, hand: p.hand, on: p.linesOn, text: p.cdV.textContent, more: p.cdMore.textContent,
              shown: !p.cdBox.hidden, auto: p.auto, lines: p.lines, marks: p.marks(), id: p.data.id, drawn,
              kept: localStorage.getItem('fv.disc3d.lines'), view: [p.yaw, p.pitch], d3: !document.querySelector('.cu-d3').hidden};
    });
    const drag = async ([x, y, cx, cy], by) => {               // outwards from the line's middle
      const l = Math.hypot(x - cx, y - cy) || 1;
      await page.mouse.move(x, y); await page.mouse.down();
      await page.mouse.move(x + (x - cx) / l * by, y + (y - cy) / l * by, {steps: 5}); await page.mouse.up();
      await page.waitForTimeout(400);
    };
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.wheel(0, -800);                               // (nearer — in this small window the disc is small)
    await page.waitForTimeout(100);
    out.cd0 = await cdNow();
    await drag(await at('cup', 0, false), 14);                    // the cup's top point: the cup taller
    out.cdPoint = await cdNow();
    await drag(await at('disc', 0, true), 20);                    // the disc's line: the whole disc larger
    out.cdSize = await cdNow();
    out.cdSaved = await page.evaluate(async id => {
      const {toolGet} = await import('/web/tools.js');
      return (await toolGet('detail', 'disc3d', {id})).marks;
    }, out.cdSize.id);
    await page.click('.d3-more');                                  // [↺ 자동]
    await page.waitForTimeout(400);
    out.cdAuto = await cdNow();
    await page.click('.d3-v');                                     // [C/D]: the lines hidden
    out.cdHidden = await cdNow();
    await page.dblclick('.d3-v');                                  // (on the chip: two clicks there, not flat)
    out.cdTwice = await cdNow();
    await page.click('.d3-v');
    out.cdShown = await cdNow();
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, {button: 'right'});      // (the first view again)
    await page.dblclick('.d3');                                    // the turned disc double-clicked: flat again
    await page.waitForTimeout(200);
    out.off = await look();
    const [dx, dy, ox, oy] = await discAt();
    await page.mouse.dblclick(dx, dy);                             // the disc of the big photo: 3D
    await page.waitForFunction(() => { const p = document.querySelector('.d3')?.pane; return p && !p.badge.hidden; }, null, {timeout: 60000});
    out.bigDisc = await look();
    const box2 = await page.locator('.d3').boundingBox();
    await page.mouse.move(box2.x + box2.width / 2, box2.y + box2.height / 2);
    await page.mouse.wheel(0, -100);                               // nearer: kept in this browser too
    await page.waitForTimeout(100);
    out.wheeled = await look();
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
    assert got["crops"] and flat["sharp"] == "exact"                          # the close-ups: as the viewer draws them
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
    assert got["zoom"] > 1.15
    assert got["reset"] == [-24, 30, 1.15]
    off = got["off"]
    assert not off["on"] and off["flat"] and not off["shown"] and off["stored"] == "0"
    assert off["frame"] != on["frame"]                                       # the flat pane's frame again
    assert got["bigDisc"]["on"] and got["bigDisc"]["badge"]
    assert got["reloaded"] == "1" and got["again"]["on"] and got["again"]["badge"]
    assert got["wheeled"]["zoomKept"] == "1.288" and got["again"]["zoom"] == pytest.approx(1.288)
    assert got["elsewhere"] == "simple"
    assert got["noDisc"] == {"note": "시신경 유두를 찾지 못했습니다\n큰 사진에서 오른쪽 클릭 → 시신경유두로 지정",
                             "badge": False, "frame": None}
    assert got["none"] == {"note": "", "badge": False, "data": None}
    _cd_in_a_browser(got, web_served.db)


def _cd_in_a_browser(got, db):
    """유두 3D's C/D on the web page: the lines as found and the C/D measured as the viewer measures them; a point
    dragged · the line between two dragged (the disc stays put); kept with the photo; [↺ 자동]; [C/D] hides the lines."""
    from fundusview import glaucoma as G
    from fundusview.webtools import detail

    cd0 = got["cd0"]
    assert cd0["shown"] and cd0["on"] and not cd0["hand"] and cd0["drawn"] > 200 and cd0["kept"] is None
    assert cd0["lines"] == {"disc": cd0["auto"]["disc"], "cup": cd0["auto"]["cup"]}
    want = G.cdr_metrics({"pts": cd0["auto"]["disc"]}, {"pts": cd0["auto"]["cup"]})
    assert cd0["cd"]["vertical"] == pytest.approx(want["vertical"], abs=1e-6)
    assert cd0["cd"]["horizontal"] == pytest.approx(want["horizontal"], abs=1e-6)
    if cd0["auto"]["found"]["cup"]:
        assert cd0["v"] == pytest.approx(want["vertical"]) and cd0["text"] == f"C/D {want['vertical']:.2f}"
        assert cd0["more"] == f"자동 · 수평 {want['horizontal']:.2f}"
    else:
        assert cd0["v"] is None and cd0["text"] == "C/D –" and cd0["more"] == detail.CD_NONE
    point = got["cdPoint"]
    assert point["hand"] and point["more"] == "직접 · ↺ 자동" and point["view"] == [-24, 30]      # (not turned)
    assert point["drawn"] > 200
    assert point["lines"]["cup"][0] != cd0["lines"]["cup"][0] and point["lines"]["cup"][1:] == cd0["lines"]["cup"][1:]
    assert point["lines"]["disc"] == cd0["lines"]["disc"]
    assert point["v"] is not None and point["cd"]["vertical"] > cd0["cd"]["vertical"] + 0.02
    size = got["cdSize"]
    assert size["hand"] and size["view"] == [-24, 30] and size["lines"]["cup"] == point["lines"]["cup"]
    assert all(a != b for a, b in zip(size["lines"]["disc"], point["lines"]["disc"]))
    assert size["v"] < point["v"] - 0.02                                               # (the disc larger)
    assert got["cdSaved"] == size["marks"]                                             # kept with the photo …
    back = got["cdAuto"]
    assert not back["hand"] and back["lines"] == cd0["lines"] and back["v"] == cd0["v"] and back["text"] == cd0["text"]
    assert "cd" not in json.loads(db.get_image(size["id"])["meta_json"] or "{}")       # … until [↺ 자동]
    hidden, twice, shown = got["cdHidden"], got["cdTwice"], got["cdShown"]
    assert not hidden["on"] and hidden["kept"] == "0" and hidden["drawn"] == 0 and hidden["shown"]
    assert not twice["on"] and twice["d3"]                                             # still turned
    assert shown["on"] and shown["kept"] == "1" and shown["drawn"] > 200


EXACT = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], off = process.argv[3] === 'off', out = {errors: [], views: 0, renders: 0};
  const b = await chromium.launch();
  // (on: a screen at 150 % — the canvas has more pixels than the page has points; off: at 100 %, the big photo sent
  // smaller than it is, so the close-ups ask for their part of it)
  const ctx = await b.newContext({viewport: {width: 1000, height: 700}, deviceScaleFactor: off ? 1 : 1.5});
  const page = await ctx.newPage();
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('request', r => { if (r.url().includes('/api/view/')) out.views++; if (r.url().includes('/api/render/')) out.renders++;
                            if (r.url().includes('crop=')) out.crops = (out.crops || 0) + 1; });
  if (off) await page.addInitScript(() => localStorage.setItem('fv.exact', '0'));
  // what a pane put on its canvas where the photo is, and how the photo lies on it (photo → canvas pixels)
  const grab = which => page.evaluate(which => {
    const big = document.querySelector('#detailMain .pv').view, cu = document.querySelector('#closeups .cu').closeup;
    const r = window.devicePixelRatio, p = which === 'big' ? big : cu, v = which === 'big' ? big : cu.view;
    const ex = p.exact.got;
    if (!ex) return null;
    const A = which === 'big' ? big.matrix().map(q => q * r) : cu._matrix(cu.body.clientWidth || 1, cu.body.clientHeight || 1).map(q => q * r);
    const c = document.createElement('canvas');
    c.width = ex.c.width; c.height = ex.c.height;
    c.getContext('2d').drawImage(p.canvas, ex.X0, ex.Y0, c.width, c.height, 0, 0, c.width, c.height);
    return {A, X0: ex.X0, Y0: ex.Y0, id: v.info.id, png: c.toDataURL('image/png'), sig: ex.sig === p.exact.want, r};
  }, which);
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
    if (off) {                                   // (the close-ups: their own part of the photo at its own size, as before)
      await page.waitForFunction(() => document.querySelector('#closeups .cu').closeup.sharp, null, {timeout: 30000});
      await page.waitForTimeout(1000);
      out.got = await page.evaluate(() => [document.querySelector('#detailMain .pv').view.exact.got, document.querySelector('#closeups .cu').closeup.exact.got]);
    } else {
      await page.waitForFunction(() => document.querySelector('#detailMain .pv').view.exact.got && document.querySelector('#closeups .cu').closeup.exact.got,
                                 null, {timeout: 30000});
      await page.waitForTimeout(300);
      out.big = await grab('big');
      out.cu = await grab('cu');
      const box = await page.locator('#detailMain .pv').boundingBox();       // nearer: drawn again once it stands still
      await page.mouse.move(box.x + box.width * 0.45, box.y + box.height * 0.55);
      for (let i = 0; i < 6; i++) { await page.mouse.wheel(0, -120); await page.waitForTimeout(40); }
      out.moving = await page.evaluate(() => { const v = document.querySelector('#detailMain .pv').view; return !!(v.exact.got && v.exact.got.sig === v.exact.want); });
      await page.waitForFunction(() => { const v = document.querySelector('#detailMain .pv').view; return v.exact.got && v.exact.got.sig === v.exact.want; }, null, {timeout: 30000});
      await page.waitForTimeout(300);
      out.near = await grab('big');
      out.s = await page.evaluate(() => document.querySelector('#detailMain .pv').view.s);
    }
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


@pytest.mark.parametrize("way", ["on", "off"])
def test_the_page_draws_its_photos_as_the_viewer(app, web_served, web_browser, way):
    """뷰어와 같은 화질 in a browser (a screen at 150 %): once Detail stands still, what its big photo and its 황반 pane
    put on the screen is what the viewer's Qt draws for that very view — pixel for pixel, the processing worked out
    on the photo at its own size; again after a zoom (drawn from the photo sent smaller while it moves). Off (보기 메뉴):
    nothing of it is asked for."""
    import base64

    from PySide6.QtGui import QColor, QImage, QPainter, QTransform

    from fundusview.ui.image_view import from_qimage, to_pixmap

    got = web_browser(EXACT, web_served.base, way)
    assert not got["errors"], got["errors"]
    assert got["renders"] > 0
    if way == "off":
        assert got["views"] == 0 and got["got"] == [None, None] and got["crops"] > 0
        return
    assert got["views"] >= 3 and not got["moving"] and got["s"] > 0
    for name in ("big", "cu", "near"):
        g = got[name]
        assert g and g["sig"] and g["r"] == 1.5, name
        shown = np.asarray(Image.open(io.BytesIO(base64.b64decode(g["png"].split(",", 1)[1]))).convert("RGB")).astype(int)
        h, w = shown.shape[:2]
        photo = web_served.web.load(web_served.db.get_image(g["id"]))
        a, b, c, d, e, f = g["A"]
        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(QColor(0, 0, 0))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setTransform(QTransform(a, b, c, d, e - g["X0"], f - g["Y0"]))
        p.drawPixmap(0, 0, to_pixmap(photo))
        p.end()
        want = from_qimage(img)[..., :3].astype(int)
        diff = np.abs(shown - want).max(axis=2)
        # (the frames · marks drawn over the photo aside: they are few pixels)
        assert (diff <= 3).mean() > 0.97, (name, (diff <= 3).mean())
        assert np.median(diff) <= 1, name
