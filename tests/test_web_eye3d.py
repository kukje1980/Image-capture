"""3D 안구 보기 on the web page (webtools/eye3d.py · web/t_eye3d*.js): the server gives the page what the
viewer gives its 3D eye — the photo's field of view, projection, eye, marks and pins, its alpha mask and
its heights — and the eye's shaders, model and textures sit in static files built from the program's
own (rebuilt with ``python -m fundusview.webtools.eye3d``). In a browser the 3D window opens, draws, and
puts the photo where the viewer puts it (or says in Korean that WebGL 2 is missing)."""
import base64
import io
import json
import math
import zlib

import numpy as np
import pytest
from PIL import Image

from fundusview import photos, placement
from fundusview import relief as rl
from fundusview.profiles import get_profile
from fundusview.webtools import eye3d as e3w


def _rows(db):
    return [r for p in db.list_patients() for r in db.images_for_patient(p["id"])]


def _marked(db):
    """A photo with an image circle, a disc and a macula."""
    return next(r for r in _rows(db) if r["circle_r"] and r["disc_x"] is not None and r["fovea_x"] is not None)


# -- what the page is given ----------------------------------------------------------------------
def test_the_mapping_is_what_the_viewer_gives_its_3d_eye(web_served):
    c = web_served
    rows = _rows(c.db)
    got = c.get("/api/tool/eye3d/mapping?ids=" + ",".join(str(r["id"]) for r in rows[:9]))["photos"]
    assert [m["id"] for m in got] == [r["id"] for r in rows[:9]]
    for m in got:
        row = c.db.get_image(m["id"])
        prof = get_profile(row["profile"])
        cam = photos.camera(row)
        circle, disc, fovea = photos.marks_of(row)
        # set_mapping: the photo's own field of view and projection, else its camera's (_push_mapping)
        assert m["fov_deg"] == pytest.approx(cam.fov_deg) and m["fov_type"] == cam.fov_type
        assert m["projection"] == cam.projection
        assert (m["viewpoint"], m["radial_c"]) == pytest.approx((prof.viewpoint, prof.radial_c))
        # set_landmarks: the eye, the circle, the disc and the macula in the photo's pixels
        assert m["laterality"] == (row["laterality"] if row["laterality"] in ("OD", "OS") else None)
        assert m["circle"] == pytest.approx(list(circle), abs=1e-3)
        assert m["disc"] == (None if disc is None else pytest.approx(list(disc), abs=1e-3))
        assert m["fovea"] == (None if fovea is None else pytest.approx(list(fovea), abs=1e-3))
        assert m["disc_manual"] == photos.by_hand(row, "disc") and m["fovea_manual"] == photos.by_hand(row, "fovea")
        assert (m["width"], m["height"]) == (row["width"], row["height"])
        assert m["eye_choice"] in ("auto", "OD", "OS") and m["name"].startswith((row["exam_date"] or "")[:10])
    # one photo by id; a photo that is not there: 404
    one = c.get(f"/api/tool/eye3d/mapping?id={rows[0]['id']}")["photos"]
    assert len(one) == 1 and one[0]["id"] == rows[0]["id"]
    assert c.raw("/api/tool/eye3d/mapping?id=999999")[0] == 404


def test_the_pins_come_numbered_as_the_viewer_writes_them(web_served):
    c = web_served
    row = _marked(c.db)
    cx, cy = row["circle_cx"], row["circle_cy"]
    info = c.post(f"/api/photo/{row['id']}/pins", {"pins": [{"x": cx + 10, "y": cy, "note": ""},
                                                              {"x": cx, "y": cy + 20, "note": "출혈"}]})
    m = c.get(f"/api/tool/eye3d/mapping?id={row['id']}")["photos"][0]
    assert [(p["x"], p["y"]) for p in m["pins"]] == [(p["x"], p["y"]) for p in info["pins"]]
    assert m["pins"][0]["text"] == f"1  {info['pins'][0]['short']}"
    assert m["pins"][1]["text"] == f"2  {info['pins'][1]['short']} — 출혈" and m["pins"][1]["note"] == "출혈"


def test_the_settings_start_from_the_viewers(web_served):
    c = web_served
    got = c.get("/api/tool/eye3d/settings")
    s = c.settings
    for k in e3w.SETTINGS:
        assert got["settings"][k] == getattr(s, k), k
    assert [d["key"] for d in got["devices"]] == [k for k, _ in e3w.DEVICES]
    for d in got["devices"]:
        p = get_profile(d["key"])
        assert (d["fov_deg"], d["fov_type"], d["projection"]) == (p.fov_deg, p.fov_type, p.projection)
    from fundusview import projection as proj
    assert [k for k, _ in got["projections"]] == list(proj.PROJECTIONS)


def test_the_alpha_mask_is_as_large_as_the_photo_the_page_gets(web_served):
    c = web_served
    row = _marked(c.db)
    for side in (256, 4096):
        status, png, head = c.raw(f"/api/tool/eye3d/alpha?id={row['id']}&max={side}")
        assert status == 200 and head["Content-Type"] == "image/png"
        a = np.asarray(Image.open(io.BytesIO(png)))
        status, jpg, _ = c.raw(f"/api/render/{row['id']}?max={side}")
        assert status == 200
        assert a.shape[:2] == Image.open(io.BytesIO(jpg)).size[::-1]
        assert a.ndim == 2 and a.max() == 255 and a.min() == 0          # the retina in, the black around out
        h, w = a.shape
        assert a[h // 2, w // 2] == 255 and a[0, 0] == 0


def test_the_heights_are_the_viewers(web_served):
    c = web_served
    row = _marked(c.db)
    disc, fovea = (row["disc_x"], row["disc_y"]), (row["fovea_x"], row["fovea_y"])
    tmax = 22.5
    got = c.get(f"/api/tool/eye3d/relief?id={row['id']}&tmax={tmax}&disc={disc[0]},{disc[1]}"
                f"&fovea={fovea[0]},{fovea[1]}")
    q = np.frombuffer(zlib.decompress(base64.b64decode(got["heights"])), "<u2").reshape(got["h"], got["w"])
    rgb = c.web.load(row)
    circle, _, _ = photos.marks_of(row)
    v, step = rl.vessels(rgb, circle, tmax)
    want = rl.height_map(v, step, circle, tmax, disc, fovea, rl.disc_shape(rgb, circle, tmax, disc))
    assert got["step"] == step and q.shape == want.shape
    assert np.abs(q / 65535.0 * 2.0 - 1.0 - np.clip(want, -1, 1)).max() < 1e-4
    shade = np.frombuffer(zlib.decompress(base64.b64decode(got["shade"])), np.uint8).reshape(got["h"], got["w"], 4)
    assert (shade == rl.shading(want, circle[2] / step / tmax)).all()          # what 입체 조명 reads of them
    # without the marks; and what is not a field of view or a point: 400
    assert c.get(f"/api/tool/eye3d/relief?id={row['id']}&tmax={tmax}")["w"] == got["w"]
    for bad in ("tmax=0", "tmax=nan", f"tmax={tmax}&disc=1", f"tmax={tmax}&fovea=x,y"):
        assert c.raw(f"/api/tool/eye3d/relief?id={row['id']}&{bad}")[0] == 400, bad


def test_a_photos_span_as_the_caption_says_it(web_served):
    c = web_served
    row = _marked(c.db)
    got = c.get(f"/api/tool/eye3d/span?id={row['id']}&tmax=22.5")
    assert len(got["span"]) == 2 and all(s >= 0 for s in got["span"])
    assert got["text"] == "" or "°" in got["text"]


# -- what the page changes -------------------------------------------------------------------------
def test_the_field_of_view_and_projection_are_kept(web_served):
    c = web_served
    row = _marked(c.db)
    got = c.post("/api/tool/eye3d/save_mapping", {"id": row["id"], "fov_deg": 52.5, "fov_type": "external",
                                                  "projection": row["projection"] or "equidistant"})
    assert got["text"] == "이 영상의 화각·투영을 저장했습니다"
    assert (got["photo"]["fov_deg"], got["photo"]["fov_type"]) == (52.5, "external")
    after = c.db.get_image(row["id"])
    assert (after["fov_deg"], after["fov_type"]) == (52.5, "external")
    assert c.changes                                          # the program is told
    for bad in ({"fov_deg": 0.5, "fov_type": "internal", "projection": "equidistant"},
                {"fov_deg": 45, "fov_type": "outer", "projection": "equidistant"},
                {"fov_deg": 45, "fov_type": "internal", "projection": "fisheye?"}):
        assert c.raw("/api/tool/eye3d/save_mapping", {"id": row["id"], **bad})[0] == 400, bad


def test_the_eye_is_set_or_found_again(web_served):
    c = web_served
    row = _marked(c.db)
    other = "OS" if row["laterality"] == "OD" else "OD"
    got = c.post("/api/tool/eye3d/eye", {"id": row["id"], "eye": other})["photo"]
    assert got["laterality"] == other and got["eye_choice"] == other
    assert photos.meta_of(c.db.get_image(row["id"]))["sources"]["laterality"] == "manual"
    got = c.post("/api/tool/eye3d/eye", {"id": row["id"], "eye": "auto"})["photo"]
    assert got["eye_choice"] == "auto" and got["laterality"] in ("OD", "OS")
    assert photos.meta_of(c.db.get_image(row["id"]))["sources"]["laterality"] in ("fovea-estimate", "disc-estimate")
    assert c.raw("/api/tool/eye3d/eye", {"id": row["id"], "eye": "OU"})[0] == 400


def test_the_detachment_is_estimated_and_kept_as_the_viewer_does(web_served, monkeypatch):
    """망막박리 (추정) (0.13.60): the range and the tears are kept with the photo (meta_json["rd"], detach.to_meta),
    the height is detach.estimate's — 자동으로 찾기, a painted range, a tear marked and taken away, 모두 지우기."""
    from fundusview import detach
    c = web_served
    row = _marked(c.db)
    disc, fovea = [row["disc_x"], row["disc_y"]], [row["fovea_x"], row["fovea_y"]]
    q = {"id": row["id"], "tmax": 22.5, "disc": disc, "fovea": fovea}
    got = c.get(f"/api/tool/eye3d/rd?id={row['id']}&tmax=22.5&disc={disc[0]},{disc[1]}&fovea={fovea[0]},{fovea[1]}")
    rgb = c.web.load(row)
    circle, _, _ = photos.marks_of(row)
    g = detach.grid(rgb, circle, 22.5, tuple(disc), tuple(fovea))
    assert (got["h"], got["w"]) == g.shape and got["step"] == g.step and got["R"] == pytest.approx(g.R)
    assert not got["found"] and got["est"] is None and got["mask"] == ""
    # a range painted on the page (as detach.brush would): estimated, kept with the photo
    mask = np.zeros(g.shape, np.float32)
    for k in range(6):
        detach.brush(mask, g, (g.cx + g.R * (0.35 + 0.05 * k)) * g.step, g.cy * g.step)
    sent = detach.to_meta({}, mask, [])["rd"]["mask"]
    got = c.post("/api/tool/eye3d/rd_edit", {**q, "op": "set", "mask": sent, "tears": [], "store": True})
    prof = get_profile(row["profile"])
    cam = placement.Camera(circle[0], circle[1], circle[2], row["fov_deg"] or prof.fov_deg, row["fov_type"] or prof.fov_type,
                           row["projection"] or prof.projection, float(prof.viewpoint), float(prof.radial_c))
    want = detach.estimate(mask, g, [], cam)
    D = np.frombuffer(zlib.decompress(base64.b64decode(got["est"]["D"])), "<u2").reshape(g.shape) / 65535.0
    assert np.abs(D - want.D).max() < 1e-4
    assert got["est"]["info"]["clock"] == want.info.clock and got["est"]["info"]["top"] == pytest.approx(want.info.top)
    kept, tears = detach.from_meta(photos.meta_of(c.db.get_image(row["id"])), g.shape)
    assert kept is not None and (kept == mask).all() and tears == [] and c.changes
    # a tear where it is detached: marked — and at the same place again, taken away
    x, y = (g.cx + g.R * 0.5) * g.step, g.cy * g.step
    got = c.post("/api/tool/eye3d/rd_edit", {**q, "op": "tear", "mask": sent, "tears": [], "x": x, "y": y})
    assert got["added"] and len(got["tears"]) == 1
    want = detach.estimate(mask, g, [(x, y)], cam).info.tears       # (the hour and mm from the macula)
    assert [t[0] for t in got["est"]["info"]["tears"]] == [h for h, _ in want]
    assert got["est"]["info"]["tears"][0][1] == pytest.approx(want[0][1], abs=1e-6)
    assert detach.from_meta(photos.meta_of(c.db.get_image(row["id"])), g.shape)[1] == [(round(x, 1), round(y, 1))]
    got = c.post("/api/tool/eye3d/rd_edit", {**q, "op": "tear", "mask": sent, "tears": got["tears"], "x": x + 1, "y": y})
    assert not got["added"] and got["tears"] == []
    back = c.get(f"/api/tool/eye3d/rd?id={row['id']}&tmax=22.5&disc={disc[0]},{disc[1]}&fovea={fovea[0]},{fovea[1]}")
    assert back["found"] and back["mask"] == sent
    # 자동으로 찾기: what detach.suggest finds (or nothing: what was kept stays); 모두 지우기: nothing kept
    got = c.post("/api/tool/eye3d/rd_edit", {**q, "op": "auto"})
    assert got["found"] == (detach.suggest(g) is not None)
    assert got["found"] is False and got["no_model"] is False and got["dropped"] is False   # (no detachment in it)
    assert photos.meta_of(c.db.get_image(row["id"]))["rd"]["v"] == detach.KEPT_V              # (what was kept stays)
    got = c.post("/api/tool/eye3d/rd_edit", {**q, "op": "clear"})
    assert got["est"] is None and "rd" not in photos.meta_of(c.db.get_image(row["id"]))
    # 0.13.71 — 창백한 곳 잡기 ("pale"): the pale part of the photo (자동으로 찾기 up to 0.13.70), kept when there is one
    got = c.post("/api/tool/eye3d/rd_edit", {**q, "op": "pale"})
    pale = detach.pale_patches(g)
    assert got["found"] == (pale is not None)
    monkeypatch.setattr(detach, "pale_patches", lambda grid: mask.copy() if grid.shape == mask.shape else None)
    got = c.post("/api/tool/eye3d/rd_edit", {**q, "op": "pale"})
    assert got["found"] and got["mask"] == sent and got["est"] is not None
    assert photos.meta_of(c.db.get_image(row["id"]))["rd"]["v"] == detach.KEPT_V
    # … and what 0.13.68 kept by itself (the pale part, untouched): not shown — 자동으로 찾기 takes it away when
    # the photo shows no detachment (but not when the model could not be read)
    was = detach.to_meta({}, mask, [])
    del was["rd"]["v"]
    c.db.update_image(row["id"], meta_json=json.dumps(was))
    back = c.get(f"/api/tool/eye3d/rd?id={row['id']}&tmax=22.5&disc={disc[0]},{disc[1]}&fovea={fovea[0]},{fovea[1]}")
    assert not back["found"] and back["mask"] == "" and back["est"] is None
    with monkeypatch.context() as m:
        m.setattr(detach, "finder_problem", lambda: "FileNotFoundError: detach.onnx")
        got = c.post("/api/tool/eye3d/rd_edit", {**q, "op": "auto"})
        assert not got["found"] and got["no_model"] and not got["dropped"]
        assert "rd" in photos.meta_of(c.db.get_image(row["id"]))
    got = c.post("/api/tool/eye3d/rd_edit", {**q, "op": "auto"})
    assert not got["found"] and got["dropped"] and not got["no_model"] and got["est"] is None
    assert "rd" not in photos.meta_of(c.db.get_image(row["id"]))
    for bad in ({"op": "grow"}, {"op": "set", "mask": "AAAA"}, {"op": "tear"}, {"op": "set", "tmax": 0}):
        assert c.raw("/api/tool/eye3d/rd_edit", {**q, **bad})[0] == 400, bad


# -- the static files ----------------------------------------------------------------------------------
def test_the_shaders_are_rewritten_for_webgl2():
    src = "#version 120\nattribute vec3 a_pos;\nvarying vec2 v_uv;\nvoid main(){gl_ClipVertex=vec4(0.);}\n"
    vs = e3w.to_es300(src, "vs")
    assert vs.startswith("#version 300 es\n") and "in vec3 a_pos;" in vs and "out vec2 v_uv;" in vs
    assert "gl_ClipVertex" not in vs and "#version 120" not in vs
    fs = e3w.to_es300("varying vec2 v_uv;\nuniform sampler2D t;\nvoid main(){gl_FragColor=texture2D(t,v_uv);}\n", "fs")
    assert "in vec2 v_uv;" in fs and "fragColor_=texture(t,v_uv)" in fs and "out vec4 fragColor_;" in fs


def test_the_static_files_are_served(web_served):
    c = web_served
    for name in [e3w.DATA_FILE, *e3w.TEXTURES.values(), "t_eye3d.js", "t_eye3d_gl.js", "t_eye3d_eye.js",
                 "t_eye3d_ui.js", "t_eye3d.css"]:
        status, data, _ = c.raw(f"/web/{name}")
        assert status == 200 and data, name
    d = json.loads((e3w.WEB_DIR / e3w.DATA_FILE).read_text(encoding="utf-8"))
    shaders = json.loads(_inflate(d["shaders_z"]))
    assert d["textures"] == e3w.TEXTURES and set(shaders) == set(e3w.PROGRAMS)
    for s in shaders.values():
        assert s["vs"].startswith("#version 300 es\n") and s["fs"].startswith("#version 300 es\n")
    k = d["model"]["consts"]
    assert k["DISC_FOVEA_DEG"] == placement.DISC_FOVEA_DEG and k["EYE_RADIUS_MM"] == placement.EYE_RADIUS_MM
    # small enough to send: the model and its textures together under 0.8 MB
    total = sum((e3w.WEB_DIR / n).stat().st_size for n in [e3w.DATA_FILE, *e3w.TEXTURES.values()])
    assert total < 800_000, total


def _inflate(s: str) -> bytes:
    import zlib

    return zlib.decompress(base64.b64decode(s))


def _muscles(m: dict) -> dict:
    """The muscle mesh as the page unpacks it (t_eye3d_gl.js musclesOf)."""
    def summed(raw, dtype, k, bits):
        d = np.frombuffer(raw, dtype).astype(np.int64).reshape(k, m["n"])
        v = np.cumsum(d, axis=1) & ((1 << bits) - 1)
        v = np.where(v >= 1 << (bits - 1), v - (1 << bits), v)
        return v.T
    nrm = summed(_inflate(m["nrm"]), "i1", 3, 8).astype(np.float64)
    return {"pos": summed(_inflate(m["pos"]), "<i2", 3, 16) * m["scale"] / 32767,
            "nrm": nrm / np.linalg.norm(nrm, axis=1, keepdims=True),
            "uv": np.frombuffer(_inflate(m["uv"]), "<f4").reshape(-1, 2),
            "idx": np.cumsum(np.frombuffer(_inflate(m["idx"]), "<i4"))}


def _same_data(disk, now, where=""):
    """``t_eye3d_data.json`` (disk) is what :func:`e3w.data` gives now (now), within rounding."""
    hint = f"{where or 'data'}: run python -m fundusview.webtools.eye3d"
    if isinstance(now, dict):
        assert isinstance(disk, dict) and set(disk) == set(now), hint
        for k in now:
            if k == "shaders_z":
                assert json.loads(_inflate(disk[k])) == json.loads(_inflate(now[k])), hint
            elif k == "zonules":
                a, b = (np.frombuffer(base64.b64decode(x), "<f4") for x in (disk[k], now[k]))
                assert a.shape == b.shape and np.abs(a - b).max() < 1e-5, hint
            elif k == "muscles":
                a, b = _muscles(disk[k]), _muscles(now[k])
                assert a["pos"].shape == b["pos"].shape and np.abs(a["pos"] - b["pos"]).max() < 1e-4, hint
                assert np.einsum("ij,ij->i", a["nrm"], b["nrm"]).min() > math.cos(math.radians(2.0)), hint
                assert a["uv"].shape == b["uv"].shape and np.abs(a["uv"] - b["uv"]).max() < 1e-5, hint
                assert np.array_equal(a["idx"], b["idx"]), hint
            else:
                _same_data(disk[k], now[k], f"{where}.{k}")
    elif isinstance(now, list):
        assert isinstance(disk, list) and len(disk) == len(now), hint
        for i, (a, b) in enumerate(zip(disk, now)):
            _same_data(a, b, f"{where}[{i}]")
    elif isinstance(now, float):
        assert isinstance(disk, (int, float)) and abs(disk - now) <= 1e-6 * max(1.0, abs(now)), hint
    else:
        assert disk == now, hint


def test_the_data_file_is_the_programs_eye():
    """``t_eye3d_data.json`` and the textures are made from ``ui/eye3d.py`` · ``ui/eye_model.py``: after a
    change there, run ``python -m fundusview.webtools.eye3d``."""
    pytest.importorskip("PySide6")
    from fundusview.ui import eye_model as em

    on_disk = (e3w.WEB_DIR / e3w.DATA_FILE).read_text(encoding="utf-8")
    d = json.loads(on_disk)
    # the same model as the program makes now — to the last rounding: the maths library and zlib of another
    # system (Windows) can differ in the 7th decimal or pack the same bytes differently
    _same_data(d, json.loads(e3w.data_text()))
    assert d["texture_version"] == em.TEXTURE_VERSION
    assert json.loads(_inflate(d["shaders_z"])) == e3w.shaders()
    # the muscles, packed small, are the program's within half a micrometre (and a degree of normal)
    mus, got = em.muscle_mesh("OD"), _muscles(d["model"]["muscles"])
    assert np.abs(got["pos"] - np.asarray(mus.pos).reshape(-1, 3)).max() < 2e-5
    assert np.einsum("ij,ij->i", got["nrm"], np.asarray(mus.nrm).reshape(-1, 3)).min() > math.cos(math.radians(1.0))
    uv = np.asarray(mus.uv, np.float32).reshape(-1, 2)
    assert got["uv"].shape == uv.shape and np.abs(got["uv"] - uv).max() < 1e-5
    assert np.array_equal(got["idx"], np.asarray(mus.idx).ravel())
    tex = em.load_textures(None)
    sizes = {"iris": tex["iris"].shape[:2], "iris_a": tex["iris"].shape[:2], "scl_a": tex["sclera_a"].shape[:2],
             "scl_p": tex["sclera_p"].shape[:2], "peri": tex["periphery"].shape[:2]}
    for unit, name in e3w.TEXTURES.items():
        assert Image.open(e3w.WEB_DIR / name).size[::-1] == tuple(sizes[unit]), name


def test_the_server_never_needs_qt():
    """Serving never imports PySide6: the 3D eye's static data is made beforehand."""
    import subprocess
    import sys

    code = ("import sys; import fundusview.webtools.eye3d as m; m.photo_mapping; "
            "print(any(k.startswith('PySide6') for k in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip() == "False"


# -- in a browser ----------------------------------------------------------------------------------
def test_the_3d_window_opens_and_puts_the_photo_where_the_viewer_does(web_served, web_browser):
    c = web_served
    marked = [r for r in _rows(c.db) if r["circle_r"] and r["disc_x"] is not None][:4]
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], ids = JSON.parse(process.argv[3]), out = {errors: []};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click('[data-key="view3d"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click('#menu button:has-text("3D — 보고 있는 사진")');
    await page.waitForSelector('.e3 .e3-canvas, .e3 .e3-nogl', {timeout: 60000});
    await page.waitForFunction(() => { const v = document.querySelector('.e3 .tw-busy'); return !v || v.hidden; }, null, {timeout: 90000});
    out.nogl = await page.$$eval('.e3 .e3-nogl', t => t.map(x => x.textContent));
    out.want = await page.evaluate(async () => (await import('/web/t_eye3d_gl.js')).NO_WEBGL);
    out.title = await page.$eval('.e3 .sheet-head b', e => e.textContent);
    out.bar = await page.$$eval('.e3 .e3-top button[aria-label]', t => t.map(x => [x.getAttribute('aria-label'), !!x.querySelector('svg'), x.title.split('\n')[0]]));
    if (!out.nogl.length) {
      // the canvas is drawn (not all one colour)
      out.drawn = await page.$eval('.e3 .e3-canvas', c => {
        const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
        let lo = 255, hi = 0;
        for (let i = 0; i < d.length; i += 4 * 97) { lo = Math.min(lo, d[i]); hi = Math.max(hi, d[i]); }
        return hi - lo;
      });
      // 0.13.46: what was 3D 보기 설정 comes up under the bar's pictures, one at a time
      out.cards = await page.$$eval('.e3 .e3-pop h4', t => t.map(x => x.textContent));
      out.side = [];
      out.side.push(await page.$eval('.e3 .e3-side', e => e.hidden));
      await page.click('.e3 .e3-top button[aria-label="두 장"]');
      out.side.push(await page.$eval('.e3 .e3-side', e => e.hidden));
      await page.click('.e3 .e3-top button[aria-label="한 장"]');
      out.side.push(await page.$eval('.e3 .e3-side', e => e.hidden));
      out.fovOn = await page.$$eval('.e3 .e3-top button[aria-label="화각 표시"]', t => t.length);   // (0.13.75: gone — always on)
      await page.click('.e3 .e3-top button[aria-label="사진 맞춤"]');
      out.open = await page.$$eval('.e3 .e3-pop:not([hidden]) h4', t => t.map(x => x.textContent));
      out.caption = await page.$eval('.e3 .e3-pop:not([hidden]) .e3-caption', e => e.textContent);
      out.fitBtn = await page.$eval('.e3 .e3-pop:not([hidden]) >> button:has-text("황반–유두 거리로 크기 맞춤")',
        e => ({disabled: e.disabled, title: e.title}));
      await page.click('.e3 .e3-top button[aria-label="표시"]');
      out.open.push(...await page.$$eval('.e3 .e3-pop:not([hidden]) h4', t => t.map(x => x.textContent)));
      out.shows = await page.$$eval('.e3 .e3-pop:not([hidden]) label', t => t.map(x => x.textContent));
      // 깊이 · 배율 막대 보기 (0.13.75: off at first — no bar over the eye); on — both; off — none; on again
      out.bars = [await page.$$eval('.e3 .e3-bar', t => t.filter(x => !x.hidden).length)];
      await page.click('.e3 .e3-top button[aria-label="깊이·배율 막대"]');
      out.bars.push(await page.$$eval('.e3 .e3-bar', t => t.filter(x => !x.hidden).length));
      await page.click('.e3 .e3-top button[aria-label="깊이·배율 막대"]');
      out.bars.push(await page.$$eval('.e3 .e3-bar', t => t.filter(x => !x.hidden).length));
      await page.click('.e3 .e3-top button[aria-label="깊이·배율 막대"]');   // (on again: the depth bar is used below)
      out.bars.push(await page.$$eval('.e3 .e3-bar', t => t.filter(x => !x.hidden).length));
      // the page's placement of each photo (t_eye3d_gl.js), to hold against the viewer's
      out.places = await page.evaluate(async ids => {
        const g = await import('/web/t_eye3d_gl.js');
        const res = [];
        for (const id of ids) {
          const m = (await (await fetch('/api/tool/eye3d/mapping?id=' + id)).json()).photos[0];
          const c = m.circle;
          const cam = new g.Camera(c[0], c[1], c[2], m.fov_deg, m.fov_type, m.projection, m.viewpoint, m.radial_c);
          const pl = g.place(cam, {fovea: m.fovea, disc: m.disc, lat: m.laterality, align: true});
          res.push({id, by: pl.by, distance: pl.distanceDeg, offset: pl.offsetDeg,
                    tmax: g.deg(g.thetaMax(m.fov_deg, m.fov_type, m.viewpoint)),
                    fit: m.fovea && m.disc ? g.fitFov(cam, m.fovea, m.disc) : null, known: m.field_known});
        }
        return res;
      }, ids);
      // the muscle mesh as the page unpacked it (sums, to hold against the file's)
      out.muscles = await page.evaluate(async () => {
        const mm = (await import('/web/t_eye3d_gl.js')).data().model.muscleMesh, sum = a => a.reduce((s, v) => s + v, 0);
        return {n: mm.pos.length / 3, pos: sum(mm.pos), nrm: sum(mm.nrm), uv: sum(mm.uv), idx: sum(mm.idx), max: Math.max(...mm.idx)};
      });
      // 외안근: drawn without errors
      await page.click('.e3 .e3-top button[aria-label="표시"]');
      await page.click('.e3 .e3-pop:not([hidden]) label:has-text("외안근")');
      await page.waitForTimeout(300);
      await page.keyboard.press('Escape');                       // (what came up goes; the window stays)
      out.popsOpen = await page.$$eval('.e3 .e3-pop:not([hidden])', t => t.length);
      // 깊이 막대: the wheel over it closes the eye
      const bar = await page.$('.e3 .e3-bar:not(.lying)');
      const bb = await bar.boundingBox();
      await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2);
      for (let i = 0; i < 25; i++) await page.mouse.wheel(0, 100);   // (4 a notch: 25 → 100)
      await page.waitForTimeout(300);
      out.depth = await page.$eval('.e3 .e3-bar:not(.lying) .e3-bar-val', e => e.textContent);
      // 내부 (0.13.53): the depth bar is where the eye point sits — 동공 at the top, 망막 at the bottom
      await page.click('.e3 .e3-top button[aria-label="내부"]');
      await page.waitForFunction(() => document.querySelector('.e3 .e3-bar:not(.lying) .e3-bar-start').textContent === '동공', null, {timeout: 30000});
      out.inside = await page.$$eval('.e3 .e3-bar:not(.lying) .e3-bar-end', t => t.map(x => x.textContent));
      await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2);
      for (let i = 0; i < 20; i++) await page.mouse.wheel(0, 100);   // (back: toward the pupil)
      await page.waitForTimeout(300);
      out.insideTop = await page.$eval('.e3 .e3-bar:not(.lying) .e3-bar-val', e => e.textContent);
      // in a given box (진료실 설명 모드)
      out.mounted = await page.evaluate(async id => {
        const m = await import('/web/t_eye3d.js');
        const box = document.createElement('div');
        box.style.cssText = 'position:fixed;left:0;top:0;width:240px;height:240px';
        document.body.append(box);
        const h = await m.mountEye(box, {}, {id, detail: 'simple'});
        const had = !!h.eye && box.querySelectorAll('canvas').length === 1;
        h.dispose();
        const gone = box.querySelectorAll('canvas').length === 0;
        box.remove();
        return had && gone;
      }, ids[0]);
    }
    await page.click('.e3 .sheet-head .x');
    out.closed = !(await page.$('.e3'));
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", c.base, json.dumps([r["id"] for r in marked]))
    assert not out["errors"], out["errors"]
    assert out["title"] == "3D 안구" and out["closed"]
    # (0.13.46) the bar all pictures, each named (only) when the mouse is on it — no panel beside the eye
    # (0.13.75: 안구 모형 · 사진 · 화각 표시 · 슬릿 스캔 left the bar, as in the viewer)
    assert [n for n, _svg, _first in out["bar"]] == ["외부", "내부", "한 장", "두 장", "자동 회전", "사진 맞춤",
                                                     "표시", "깊이·배율 막대", "병변 핀", "Retinal Detachment (추정)", "크게 보기"]
    assert all(svg and first == n for n, svg, first in out["bar"]), out["bar"]
    if out["nogl"]:                                       # no WebGL 2 here: said in Korean, nothing broken
        assert out["nogl"] == [out["want"]] and "WebGL 2" in out["want"]
        return
    assert out["drawn"] > 30
    assert out["cards"] == ["안구 모형", "사진", "사진 맞춤", "표시", "Retinal Detachment (추정)", "슬릿 스캔"]
    assert out["open"] == ["사진 맞춤", "표시"]                   # (one at a time)
    assert out["popsOpen"] == 0 and out["fovOn"] == 0              # 화각 표시: no button (always on)
    assert out["side"] == [True, False, True]                      # 한 장 | 두 장
    assert out["shows"] == ["시신경", "외안근", "각도 격자", "영상 처리 적용", "깊이 · 배율 막대 보기", "막대 옮기기",
                            "표면 높낮이", "높이45", "입체 조명"]        # (망막 입체: here since 0.13.93)
    assert out["bars"] == [0, 2, 0, 2]
    assert out["caption"].startswith("망막 범위: 사진 중심에서 ")
    # (0.13.78) 황반–유두 거리로 크기 맞춤: not for a camera whose field is its own (RetiCam 176°, as the viewer)
    fit = out["fitBtn"]
    assert fit["title"].startswith("화각을 모르는 사진") or (fit["title"].startswith("이 장비는 화각이 정해져") and fit["disabled"])
    assert out["depth"] == "닫힘" and out["mounted"]
    assert out["inside"] == ["동공", "망막"] and out["insideTop"] == "동공"
    want = _muscles(json.loads((e3w.WEB_DIR / e3w.DATA_FILE).read_text(encoding="utf-8"))["model"]["muscles"])
    got = out["muscles"]
    assert got["n"] == len(want["pos"]) and got["max"] == int(want["idx"].max())
    assert got["idx"] == int(want["idx"].sum())
    for k in ("pos", "nrm", "uv"):
        assert got[k] == pytest.approx(float(want[k].astype(np.float64).sum()), rel=1e-5, abs=1e-2), k
    for got in out["places"]:
        row = c.db.get_image(got["id"])
        circle, disc, fovea = photos.marks_of(row)
        cam = photos.camera(row)
        pl = placement.place(cam, fovea=fovea, disc=disc, laterality=row["laterality"], align=True)
        assert got["by"] == pl.by, got
        assert got["known"] == photos.field_known(row), got
        assert got["offset"] == pytest.approx(pl.offset_deg, abs=0.05)
        assert got["tmax"] == pytest.approx(math.degrees(cam.tmax), abs=1e-3)
        if pl.distance_deg is not None:
            assert got["distance"] == pytest.approx(pl.distance_deg, abs=0.05)
            want = placement.fit_fov(cam, fovea, disc)
            assert (got["fit"] is None) == (want is None)
            if want is not None:
                assert got["fit"] == pytest.approx(want, abs=0.05)


def test_pano3d_scans_across_then_goes_into_the_eye(web_served, web_browser):
    """파노라마 3D (0.13.49 · 0.13.59) from the main bar: the 3D window opens on the photo looked at, the slit
    crosses the photo left to right on 가로 단면 (seen from above), then the view goes on into the eye — at
    the retina the 깊이 막대 is where the eye point sits (동공 · 망막). ▾: 안저 사진 나란히 / 안구만 / 반복 재생."""
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click('[data-key="pano3d"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    out.menu = await page.$$eval('#menu button', t => t.map(x => x.textContent.trim()));
    await page.keyboard.press('Escape');
    await page.click('[data-key="pano3d"]');
    await page.waitForSelector('.e3 .e3-canvas, .e3 .e3-nogl', {timeout: 60000});
    out.nogl = await page.$$eval('.e3 .e3-nogl', t => t.length);
    if (!out.nogl) {
      await page.evaluate(() => {
        window.__where = [];
        const w = document.querySelector('.e3 .e3-where');
        new MutationObserver(() => { if (!w.hidden && w.textContent && window.__where[window.__where.length - 1] !== w.textContent) window.__where.push(w.textContent); })
          .observe(w, {childList: true, characterData: true, subtree: true, attributes: true});
      });
      await page.waitForFunction(() => document.querySelector('.e3 .e3-bar:not(.lying) .e3-bar-start').textContent === '동공', null, {timeout: 90000});
      out.where = await page.evaluate(() => window.__where);
      out.side = await page.$eval('.e3 .e3-side', e => !e.hidden);
      out.status = await page.$eval('.e3 .tw-status', e => e.textContent);
      out.inside = await page.$eval('.e3 .e3-top button[aria-label="내부"]', e => e.classList.contains('on'));
    }
    await page.click('.e3 .sheet-head .x');
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base)
    assert not out["errors"], out["errors"]
    assert [t.lstrip("✓ ").strip() for t in out["menu"]][:3] == ["안저 사진 나란히", "안구만", "반복 재생"], out["menu"]
    if out["nogl"]:
        return
    assert "슬릿 — 왼쪽에서 오른쪽으로 · 가로 단면" in out["where"], out["where"]
    assert any(w.startswith("망막 — 황반과 시신경 유두") for w in out["where"]), out["where"]
    assert out["side"] and out["inside"]                       # (안저 사진 나란히: the photo beside the eye)


def test_pano3d_both_sections_play_at_once_on_two_eyes(web_served, web_browser):
    """파노라마 3D ▾ 중심각: 상하 + 좌우 (0.13.82): a second eye left of the first — 상하 (세로 단면) there, 좌우 on
    the first — the slit over both at once; then the first goes in on the whole window."""
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(base + '/');
    await page.evaluate(() => localStorage.clear());
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click('[data-key="pano3d"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    out.menu = await page.$$eval('#menu button', t => t.map(x => x.textContent.trim()));
    await page.click('#menu button:has-text("상하 + 좌우")');
    await page.waitForSelector('.e3 .e3-canvas, .e3 .e3-nogl', {timeout: 60000});
    out.nogl = await page.$$eval('.e3 .e3-nogl', t => t.length);
    if (!out.nogl) {
      await page.waitForSelector('.e3 .e3-twin:not([hidden]) canvas.e3-canvas', {timeout: 60000});
      out.views = await page.$$eval('.e3 .e3-stage > .e3-view', vs => vs.filter(v => !v.hidden).map(v => {
        const r = v.getBoundingClientRect();
        return [v.classList.contains('e3-twin'), Math.round(r.left), Math.round(r.width)];
      }));
      out.side = await page.$eval('.e3 .e3-side', e => !e.hidden);
      out.status = await page.$eval('.e3 .tw-status', e => e.textContent);
      // the slit (orange) on both eyes at the same time
      await page.waitForFunction(() => {
        const orange = c => {
          const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
          let n = 0;
          for (let i = 0; i < d.length; i += 4 * 5) if (d[i] > 190 && d[i + 1] > 60 && d[i + 1] < 175 && d[i + 2] < 90) n++;
          return n;
        };
        const cs = [...document.querySelectorAll('.e3 .e3-stage > .e3-view:not([hidden]) canvas.e3-canvas')];
        return cs.length === 2 && cs.every(c => orange(c) > 15);
      }, null, {timeout: 90000, polling: 150});
      out.both = true;
      // the way in: the second eye goes, the first takes the window
      await page.waitForFunction(() => document.querySelector('.e3 .e3-twin').hidden, null, {timeout: 90000});
      out.after = await page.$$eval('.e3 .e3-stage > .e3-view', vs => vs.filter(v => !v.hidden).length);
    }
    await page.click('.e3 .sheet-head .x');
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base)
    assert not out["errors"], out["errors"]
    items = [t.lstrip("✓ ").strip() for t in out["menu"]]
    assert "중심각: 상하 + 좌우 (두 안구에 함께)" in items and "동영상으로 저장… — 상하 · 좌우 단면을 두 안구에" in items, items
    if out["nogl"]:
        return
    (twin, x0, w0), (main, x1, w1) = out["views"]
    assert twin and not main and x0 < x1 and abs(w0 - w1) <= 2           # 상하 on the left, the same size
    assert not out["side"] and "두 안구에서 함께" in out["status"], out["status"]
    assert out["both"] and out["after"] == 1


def test_the_detachment_is_lifted_painted_and_played_on_the_eye(web_served, web_browser):
    """망막박리 (추정) in 3D (0.13.60): 박리 입체 on (nothing kept: 자동으로 찾기), 모두 지우기, the range painted on
    the retina inside the eye (kept with the photo, the eye drawn anew), a tear marked, ▶ Detach 진행 — and what
    is said of it as detach.Info.text says it. 돋보기 inside the eye (0.13.46): the right button held."""
    from fundusview import detach
    c = web_served
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], where: []};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  const note = () => page.$eval('.e3 .e3-rd-note', e => e.textContent);
  const shot = () => page.$eval('.e3 .e3-canvas', c => {
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    let s = 0;
    for (let i = 0; i < d.length; i += 4 * 13) s += d[i] + 2 * d[i + 1] + 3 * d[i + 2];
    return s;
  });
  const pop = async () => { if (!(await page.$('.e3 .e3-pop:not([hidden]) .e3-rd-note'))) await page.click('.e3 .e3-top button[aria-label="Retinal Detachment (추정)"]'); };
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click('[data-key="view3d"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click('#menu button:has-text("3D — 보고 있는 사진")');
    await page.waitForSelector('.e3 .e3-canvas, .e3 .e3-nogl', {timeout: 60000});
    await page.waitForFunction(() => { const v = document.querySelector('.e3 .tw-busy'); return !v || v.hidden; }, null, {timeout: 90000});
    out.nogl = await page.$$eval('.e3 .e3-nogl', t => t.length);
    // detach.Info.text, as the page says it
    out.text = await page.evaluate(async () => (await import('/web/t_eye3d.js')).rdText(
      {hours: 3, clock: "9시–11시", macula: "off", top: 0.8, share: 0.123, tears: [[10, 4.6], [2, null]]}, 0.55));
    if (!out.nogl) {
      await page.evaluate(() => {
        const w = document.querySelector('.e3 .e3-where');
        window.__where = [];
        new MutationObserver(() => { if (!w.hidden && w.textContent) window.__where.push(w.textContent); })
          .observe(w, {childList: true, characterData: true, subtree: true, attributes: true});
      });
      // 0.13.82: 3D | Detach 3D — the plain 3D has no detachment card; Detach 3D chosen on the bar
      out.plainRd = await page.$eval('.e3 .e3-top button[aria-label="Retinal Detachment (추정)"]', e => e.hidden);
      out.off = await note();
      await page.click('.e3 .e3-kind button:has-text("Detach 3D")');
      await page.waitForFunction(() => /^범위 |^박리 범위가 없습니다/.test(document.querySelector('.e3 .e3-rd-note').textContent), null, {timeout: 60000});
      out.kind = await page.$$eval('.e3 .e3-kind button.on', t => t.map(x => x.textContent));
      await page.click('.e3 .e3-top button[aria-label="Retinal Detachment (추정)"]');
      out.rows = await page.$$eval('.e3 .e3-pop:not([hidden]) button, .e3 .e3-pop:not([hidden]) label', t => t.map(x => x.textContent.trim()));
      out.auto = await note();
      await page.click('.e3 .e3-pop:not([hidden]) button:has-text("모두 지우기")');
      await page.waitForFunction(() => document.querySelector('.e3 .e3-rd-note').textContent.startsWith('박리 범위가 없습니다'), null, {timeout: 30000});
      out.cleared = await note();
      out.playOff = await page.$eval('.e3 .e3-pop:not([hidden]) button:has-text("Detach 진행")', e => e.disabled);
      // 내부: the retina before the eye
      await page.keyboard.press('Escape');
      await page.click('.e3 .e3-top button[aria-label="내부"]');
      await page.waitForFunction(() => document.querySelector('.e3 .e3-bar:not(.lying) .e3-bar-start').textContent === '동공', null, {timeout: 30000});
      await page.waitForTimeout(800);
      const cb = await (await page.$('.e3 .e3-canvas')).boundingBox(), cx = cb.x + cb.width / 2, cy = cb.y + cb.height / 2;
      // 돋보기: the right button held inside the eye — the wheel (held) sets its 배율; let go, it goes
      await page.mouse.move(cx, cy);
      await page.mouse.down({button: 'right'});
      out.loupe = [await page.$eval('.e3 .e3-loupe', e => e.style.display)];
      await page.mouse.wheel(0, -300);
      await page.mouse.move(cx + 30, cy + 10);
      out.loupe.push(await page.$eval('.e3 .e3-loupe', e => e.style.display));
      await page.mouse.up({button: 'right'});
      out.loupe.push(await page.$eval('.e3 .e3-loupe', e => e.style.display));
      // 범위 그리기: dragged over the retina
      await pop();
      await page.click('.e3 .e3-pop:not([hidden]) button:has-text("범위 그리기")');
      out.toolPop = await page.$$eval('.e3 .e3-pop:not([hidden])', t => t.length);
      out.cursor = await page.$eval('.e3 .e3-canvas', e => e.style.cursor);
      const before = await shot();
      await page.mouse.move(cx - 70, cy);
      await page.mouse.down();
      for (let i = 0; i <= 14; i++) { await page.mouse.move(cx - 70 + 10 * i, cy + (i % 3) * 6); await page.waitForTimeout(40); }
      await page.mouse.up();
      await page.mouse.dblclick(cx, cy);                          // (0.13.95: dabbed twice — it left the 3D for Simple)
      await page.waitForTimeout(300);
      out.stays = await page.$$eval('.e3 .e3-canvas', t => t.length);
      await pop();
      await page.waitForFunction(() => document.querySelector('.e3 .e3-rd-note').textContent.startsWith('범위 '), null, {timeout: 30000});
      out.painted = await note();
      await page.keyboard.press('Escape');
      await page.waitForTimeout(500);
      out.changed = (await shot()) !== before;
      // 열공 지정: a click on the retina
      await pop();
      await page.click('.e3 .e3-pop:not([hidden]) button:has-text("열공 지정")');
      await page.mouse.click(cx, cy);
      await page.waitForFunction(() => window.__where.some(t => t.startsWith('열공을 표시했습니다')), null, {timeout: 30000});
      await pop();
      await page.waitForFunction(() => document.querySelector('.e3 .e3-rd-note').textContent.includes('열공 '), null, {timeout: 30000});
      out.torn = await note();
      // ▶ 박리 진행: ■ 멈춤 while it plays, then back
      await page.click('.e3 .e3-pop:not([hidden]) button:has-text("Detach 진행")');
      out.playing = await page.$eval('.e3 .e3-pop button:has-text("멈춤"), .e3 .e3-pop button:has-text("Detach 진행")', e => e.textContent);
      await page.waitForFunction(() => [...document.querySelectorAll('.e3 .e3-pop button')].some(b => b.textContent === '▶ Detach 진행'), null, {timeout: 30000});
      out.where = await page.evaluate(() => window.__where);
    }
    await page.click('.e3 .sheet-head .x');
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", c.base)
    assert not out["errors"], out["errors"]
    info = detach.Info(3, "9시–11시", "off", 0.8, 0.123, [(10, 4.6), (2, None)])
    assert out["text"] == info.text(0.55)
    if out["nogl"]:
        return
    assert out["rows"] == ["Detach 3D", "자동으로 찾기", "창백한 곳 잡기", "범위 그리기", "지우개", "열공 지정", "모두 지우기",
                           "높이55", "▶ Detach 진행"]
    assert out["off"] == "" and out["auto"] and out["plainRd"] is True and out["kind"] == ["Detach 3D"]
    assert out["cleared"] == "박리 범위가 없습니다 — 자동으로 찾기 · 범위 그리기" and out["playOff"]
    assert out["loupe"] == ["block", "block", "none"]
    assert out["toolPop"] == 0 and out["cursor"] == "crosshair"
    assert out["stays"] == 1
    assert "망막 위를 끌어 박리된 곳을 칠하세요" in out["where"]
    assert out["painted"].startswith("범위 ") and out["painted"].endswith(" — 추정 · 참고용") and out["changed"]
    assert " · 열공 " in out["torn"] and out["playing"] == "■ 멈춤"
    # kept with the photo as the viewer keeps it: the range, the tear
    kept = [photos.meta_of(r)["rd"] for r in _rows(c.db) if "rd" in photos.meta_of(r)]
    assert len(kept) == 1 and len(kept[0]["tears"]) == 1 and kept[0]["mask"]


def test_quick_clicks_with_the_pin_on_stay_in_3d(web_served, web_browser):
    """0.13.95: 병변 핀 on the eye: two quick clicks were a double click and closed the 3D window; a pin put in
    before the one before was saved took that one away."""
    c = web_served
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], pins: []};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await b.newPage({viewport: {width: 1100, height: 760}});
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('response', async r => { if (r.url().endsWith('/pins')) out.pins.push((await r.json()).result.pins.length); });
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click('[data-key="view3d"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click('#menu button:has-text("3D — 보고 있는 사진")');
    await page.waitForSelector('.e3 .e3-canvas, .e3 .e3-nogl', {timeout: 60000});
    await page.waitForFunction(() => { const v = document.querySelector('.e3 .tw-busy'); return !v || v.hidden; }, null, {timeout: 90000});
    out.nogl = await page.$$eval('.e3 .e3-nogl', t => t.length);
    if (!out.nogl) {
      await page.click('.e3 .e3-top button[aria-label="내부"]');
      await page.waitForFunction(() => document.querySelector('.e3 .e3-bar:not(.lying) .e3-bar-start').textContent === '동공', null, {timeout: 30000});
      await page.waitForTimeout(800);
      await page.click('.e3 .e3-top button[aria-label="병변 핀"]');
      const cb = await (await page.$('.e3 .e3-canvas')).boundingBox(), cx = cb.x + cb.width / 2, cy = cb.y + cb.height / 2;
      const saved = n => page.waitForFunction(() => true).then(async () => { for (let i = 0; i < 60 && out.pins.length < n; i++) await page.waitForTimeout(100); await page.waitForTimeout(500); });
      await page.mouse.dblclick(cx, cy);                         // (a double click by habit: one pin)
      await saved(1);
      await page.route('**/pins', async r => { await new Promise(f => setTimeout(f, 600)); await r.continue(); });
      await page.mouse.click(cx - 70, cy);
      await page.mouse.click(cx + 70, cy);
      await saved(3);
      out.stays = await page.$$eval('.e3 .e3-canvas', t => t.length);
    }
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", c.base)
    assert not out["errors"], out["errors"]
    if out["nogl"]:
        return
    n = out["pins"][0]
    assert out["pins"] == [n, n + 1, n + 2] and out["stays"] == 1


def test_without_webgl2_the_page_says_so_in_korean(web_served, web_browser):
    """A browser without WebGL 2 (or with it turned off): the 3D window says why, in Korean."""
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  await page.addInitScript(() => {
    const get = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (kind, ...a) { return kind === 'webgl2' ? null : get.call(this, kind, ...a); };
    if (window.OffscreenCanvas) {
      const og = OffscreenCanvas.prototype.getContext;
      OffscreenCanvas.prototype.getContext = function (kind, ...a) { return kind === 'webgl2' ? null : og.call(this, kind, ...a); };
    }
  });
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click('[data-key="view3d"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click('#menu button:has-text("3D — 보고 있는 사진")');
    await page.waitForSelector('.e3 .e3-nogl', {timeout: 30000});
    out.nogl = await page.$$eval('.e3 .e3-nogl', t => t.map(x => x.textContent));
    out.want = await page.evaluate(async () => (await import('/web/t_eye3d_gl.js')).NO_WEBGL);
    await page.click('.e3 .sheet-head .x');
    out.closed = !(await page.$('.e3'));
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base)
    assert not out["errors"], out["errors"]
    assert out["nogl"] == [out["want"]] and out["closed"]
    assert out["want"].startswith("이 브라우저에서는 WebGL 2를 쓸 수 없어 3D 안구를 그릴 수 없습니다")


def test_the_relief_is_switched_on_from_the_show_menu(web_served, web_browser):
    """망막 입체 (0.13.93, back on the screen under 표시): 입체 조명 and 표면 높낮이 each change the photo on the eye — the
    heights asked of the server only then, once —, and off again it is the photo as taken."""
    import os
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], shot = process.argv[3], out = {errors: [], asked: 0};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await b.newPage({viewport: {width: 1100, height: 760}});
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error') out.errors.push(m.text()); });
  page.on('request', r => { if (r.url().includes('/api/tool/eye3d/relief')) out.asked++; });
  let step = 'open';
  const grab = async name => {
    await page.waitForTimeout(900);
    if (shot) await page.locator('.e3 .e3-canvas').screenshot({path: `${shot}/web_${name}.png`});
    return page.$eval('.e3 .e3-canvas', c => Array.from(c.getContext('2d').getImageData(0, 0, c.width, c.height).data.filter((v, i) => i % 28 === 0)));
  };
  const diff = (a, z) => a.reduce((s, v, i) => s + (Math.abs(v - z[i]) > 6 ? 1 : 0), 0) / a.length;
  const flip = async text => {
    await page.click('.e3 .e3-top button[aria-label="표시"]');
    await page.click(`.e3 .e3-pop:not([hidden]) label:has-text("${text}")`);
    await page.click('.e3 .e3-top button[aria-label="표시"]');
  };
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click('[data-key="view3d"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click('#menu button:has-text("3D — 보고 있는 사진")');
    await page.waitForSelector('.e3 .e3-canvas, .e3 .e3-nogl', {timeout: 60000});
    await page.waitForTimeout(1500);
    out.nogl = (await page.$$('.e3 .e3-nogl')).length;
    if (!out.nogl) {
      step = 'still';
      if (await page.$eval('.e3 .e3-top button[aria-label="자동 회전"]', e => e.classList.contains('on'))) await page.click('.e3 .e3-top button[aria-label="자동 회전"]');
      await page.click('.e3 .e3-top button[aria-label="내부"]');
      let plain = await grab('plain');
      for (let i = 0; i < 40; i++) {      // (on the way in: until the eye stands still)
        const next = await grab('plain');
        out.noise = diff(plain, next); plain = next;
        if (out.noise < 0.002) break;
      }
      out.askedOff = out.asked;
      step = 'light';
      await flip('입체 조명');
      const lit = await grab('light');
      out.lit = diff(plain, lit);
      step = 'surface';
      await flip('표면 높낮이');
      out.raised = diff(lit, await grab('raised'));
      out.askedOn = out.asked;
      step = 'off';
      await flip('입체 조명'); await flip('표면 높낮이');
      out.back = diff(plain, await grab('back'));
    }
  } catch (e) { out.errors.push(step + ': ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base, os.environ.get("FV_RELIEF_SHOT", ""))
    assert not out["errors"], out
    if out["nogl"]:
        return
    assert out["noise"] < 0.002 and out["askedOff"] == 0, out
    assert out["lit"] > 0.01 and out["raised"] > 0.002, out
    assert out["askedOn"] == 1 and out["back"] < 0.002, out
