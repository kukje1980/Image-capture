"""녹내장 분석 on the web page (webtools/glaucoma.py · web/t_glaucoma.js): for the same photos the window shows
the viewer's numbers, outlines, words and pictures (glaucoma_dialog); what it saves goes into the patient's
record as the viewer saves it; and the page opens it and works its controls without an error."""
import io
import json
import re
import types
import urllib.parse

import numpy as np
import pytest
from PIL import Image

from fundusview import disc3d
from fundusview import glaucoma as G
from fundusview.webtools import Req
from fundusview.webtools import glaucoma as W

T = "/api/tool/glaucoma/"


# -- helpers -----------------------------------------------------------------------------------------------
def _patient_rows(db, patient_id):
    p = next(p for p in db.list_patients() if p["patient_id"] == patient_id)
    return sorted(db.images_for_patient(p["id"]), key=lambda r: (r["exam_date"] or "", r["exam_time"] or "", r["id"]))


def _kim(db, eye="OD"):
    """김민수's photos of one eye (three days), the earliest first."""
    return [r for r in _patient_rows(db, "20260115001") if r["laterality"] == eye]


def _series(db):
    """One eye's photos of one day (the 5-field series: a same-day pair)."""
    return _patient_rows(db, "D0001240")


def _picture(data) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).astype(np.int16)


def _png_bytes(rgb) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.asarray(rgb, np.uint8)).save(buf, "PNG")
    return buf.getvalue()


def _words(html: str) -> list[str]:
    """The words a label shows (its HTML without the tags)."""
    text = re.sub(r"<br\s*/?>", " ", html)
    text = re.sub(r"<[^>]+>", " ", text).replace("&nbsp;", " ")
    return text.split()


def _near(a, b) -> bool:
    """Points as the server sends them (two decimals) and as the viewer has them."""
    a, b = np.asarray(a, np.float64).ravel(), np.asarray(b, np.float64).ravel()
    return a.shape == b.shape and bool(np.allclose(a, b, rtol=0, atol=0.0051))


def _sync(tab, r) -> None:
    """The viewer's outlines set to the points the server sent (as the page holds them) before the next step."""
    tab.disc, tab.cup = {"pts": np.array(r["disc"], np.float64)}, {"pts": np.array(r["cup"], np.float64)}


def _run_words(runs) -> list[str]:
    return " ".join(t for t, _ in runs).split()


def _q(**kw) -> str:
    return urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in kw.items()})


@pytest.fixture
def desk():
    """The viewer's window (glaucoma_dialog) and the photos as main_window hands them to it."""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from fundusview.ui import glaucoma_dialog as GD
    from fundusview.ui.main_window import MainWindow

    def photo(row, rgb):
        stub = types.SimpleNamespace()
        stub._disc_source = lambda r, x: MainWindow._disc_source(stub, r, x)
        stub._glaucoma_eye = MainWindow._glaucoma_eye
        return MainWindow._glaucoma_photo(stub, row, rgb)
    return types.SimpleNamespace(GD=GD, photo=photo)


# -- the photos and the window -----------------------------------------------------------------------------
def test_the_photos_are_the_viewers(web_library, desk):
    """make_photo is main_window._glaucoma_photo: the disc, its size, the eye, the line under the title."""
    db, web, _, _ = web_library
    req = Req(web, {})
    rows = _kim(db) + _series(db)[:2] + [r for r in _patient_rows(db, "D0009876")]
    for row in rows:
        ph = W.make_photo(req, row)
        d = desk.photo(row, req.pixels(row))
        assert (ph.image_id, ph.eye, ph.disc_found, ph.when, ph.caption, ph.scale_known) == \
            (d.image_id, d.eye, d.disc_found, d.when, d.caption, d.scale_known)
        assert np.allclose(ph.disc, d.disc) and ph.disc_px == pytest.approx(d.disc_px)
        assert ph.fovea == d.fovea and np.array_equal(ph.rgb, d.rgb)


def test_the_window_opens_on_the_photo_and_its_pair(web_served):
    c = web_served
    old, mid, new = _kim(c.db)
    os_new = _kim(c.db, "OS")[-1]
    one = c.get(f"{T}open?id={new['id']}")
    assert [p["id"] for p in one["photos"]] == [new["id"]] and one["start"] == "disc" and not one["pair"]
    assert one["title"].startswith("김민수  ·  ID 20260115001  ·  2026-01-15 10:20:31")
    assert one["earlier"] == mid["id"] and one["eyes"][str(old["id"])] == "OD"
    assert one["stem"] == "20260115001_glaucoma_2026-01-15"
    # a photo picked with it: of the same eye, a pair (another day: 경과 비교 first) — of the other eye, not
    two = c.get(f"{T}open?id={new['id']}&pick={old['id']}")
    assert [p["id"] for p in two["photos"]] == [new["id"], old["id"]] and two["pair"] and two["start"] == "progress"
    assert c.get(f"{T}open?id={new['id']}&pick={os_new['id']}")["photos"][1:] == []
    a, b = _series(c.db)[:2]
    same = c.get(f"{T}open?id={a['id']}&second={b['id']}")
    assert same["same_day"] and same["start"] == "stereo"
    other = next(r for r in _patient_rows(c.db, "D0009876"))
    status, data, _ = c.raw(f"{T}open?id={new['id']}&second={other['id']}")
    assert status == 400 and json.loads(data)["error"] == "서로 다른 환자의 사진입니다."


# -- 디스크 C/D · 3D ----------------------------------------------------------------------------------------------
def _same_report(r, tab):
    """The words and numbers of the web's report are the viewer's labels."""
    assert r["report"]["v"] == tab.lbl_v.text()
    assert [t for t, _ in r["report"]["values"]] == tab.values.texts()
    ratio = sum(r["report"]["ratio"], []) + ([r["report"]["mm"]] if r["report"]["mm"] else [])
    assert " ".join(ratio).split() + sum((_run_words(x) for x in r["report"]["both"]), []) == \
        _words(tab.lbl_ratio.text())
    state = _run_words(r["report"]["state"]) + (r["report"]["spread"] or "").split()
    assert state == _words(tab.lbl_state.text())
    rim = r["report"]["rim"]
    assert " ".join(sum(rim["rows"], [])).split() + _run_words(rim["verdict"]) + \
        sum((_run_words(x) for x in rim["tail"]), []) == _words(tab.lbl_rim.text())
    assert [r["shape"]["text"], r["shape"]["warn"]] == list(tab._shape_text())


@pytest.mark.parametrize("which", ["one", "follow_up", "same_day"])
def test_the_disc_tab_finds_and_measures_as_the_viewer(web_served, desk, which):
    c = web_served
    req = Req(c.web, {})
    if which == "one":
        rows = [_kim(c.db)[-1]]
    elif which == "follow_up":
        rows = [_kim(c.db)[-1], _kim(c.db)[0]]
    else:
        rows = _series(c.db)[:2][::-1]
    ids = [r["id"] for r in rows]
    photos = [desk.photo(r, req.pixels(r)) for r in rows]
    tab = desk.GD.DiscTab(photos[0], photos[1] if len(photos) > 1 else None, view="2d")     # (2D first, 3D below)
    r = c.post(T + "disc", {"op": "start", "ids": ids})
    assert r["source"] == tab.source and r["state"] == tab.state and r["side"] == tab.img.shape[0]
    assert _near(r["disc"], tab.disc["pts"]) and _near(r["cup"], tab.cup["pts"])
    assert r["same_eye"] == (len(rows) == 2) and r["follow_up"] == (which == "follow_up")
    _same_report(r, tab)
    assert r["notes"]["2d"] == tab.note()
    lines = tab.contours()
    assert len(r["contours"]) == len(lines)
    assert all(a[0] == b[0] and _near(a[1], b[1]) for a, b in zip(r["contours"], lines))
    xy, used = tab.bends()
    assert _near(r["bends"]["xy"], xy) and r["bends"]["main"] == [bool(x) for x in used]
    # the picture: the photo cut round its disc
    status, data, head = c.raw(f"{T}disc_image?ids={ids[0]}")
    assert status == 200 and head["Content-Type"] == "image/png"
    assert np.array_equal(_picture(data), tab.img)
    state = {"disc": r["disc"], "cup": r["cup"], "state": r["state"]}

    # a point moved by hand: the numbers of the outlines as they are now
    disc = np.array(r["disc"])
    disc[0] = disc[0] + (0, -12)
    tab.disc, tab.cup = {"pts": disc.copy()}, {"pts": np.array(r["cup"], np.float64)}
    tab.state["disc"] = "hand"
    tab._changed()
    moved = c.post(T + "disc", {"op": "report", "ids": ids, "disc": disc.tolist(), "cup": r["cup"],
                                "state": {"disc": "hand", "cup": r["state"]["cup"]}})
    assert moved["state"]["disc"] == "hand" and moved["report"]["v"] == tab.lbl_v.text()
    _same_report(moved, tab)
    light = c.post(T + "disc", {"op": "report", "light": True, "ids": ids, "disc": disc.tolist(), "cup": r["cup"]})
    assert light["report"]["v"] == tab.lbl_v.text() and "values" not in light["report"] and "contours" not in light
    # 자동 맞춤 · another field · another way to the shape · 처음부터 직접
    tab.auto_fit()
    auto = c.post(T + "disc", {"op": "auto", "ids": ids, "disc": disc.tolist(), "cup": r["cup"]})
    assert _near(auto["disc"], tab.disc["pts"]) and auto["state"] == tab.state
    _same_report(auto, tab)
    _sync(tab, auto)
    tab.set_field("wide")
    wide = c.post(T + "disc", {"op": "field", "ids": ids, "field": "wide", "old_field": "normal",
                               "old_side": auto["side"], "disc": auto["disc"], "cup": auto["cup"],
                               "state": auto["state"]})
    assert wide["side"] == tab.img.shape[0] and _near(wide["disc"], tab.disc["pts"])
    _same_report(wide, tab)
    _sync(tab, wide)
    tab.set_method("pallor")
    shape = c.post(T + "disc", {"op": "shape", "refit": True, "ids": ids, "field": "wide", "method": "pallor",
                                "disc": wide["disc"], "cup": wide["cup"], "state": wide["state"]})
    assert _near(shape["cup"], tab.cup["pts"]) and shape["state"] == tab.state
    _same_report(shape, tab)
    tab.manual_fit()
    manual = c.post(T + "disc", {"op": "manual", "ids": ids, "field": "wide", "method": "pallor"})
    assert manual["state"] == tab.state == {"disc": "hand", "cup": "hand"}
    assert _near(manual["disc"], tab.disc["pts"])

    # 3D: the surface turned, as the viewer draws it (and the page's WebGL turns these heights)
    tab.set_field("normal")
    tab.set_method("hybrid")
    tab.set_outlines({"pts": np.array(state["disc"])}, {"pts": np.array(state["cup"])})
    tab.state = dict(state["state"])
    for sw in (tab.sw_lines, tab.sw_contour, tab.sw_bends):        # (the page draws them all: the viewer's icons on)
        sw.setChecked(True)
    tab.set_mode("3d")
    tab.sw_auto.setChecked(False)
    tab.set_view(-22, 14)
    status, data, head = c.raw(f"{T}disc_heights?{_q(ids=','.join(map(str, ids)), **state)}")
    n = int(head["X-Size"])
    H = np.frombuffer(data, "<f4").reshape(n, n)
    assert status == 200 and np.array_equal(H, tab.heights().astype(np.float32))
    status, data, _ = c.raw(T + "disc_render", {"ids": ids, "yaw": -22, "pitch": 14, "png": True, **state})
    assert status == 200 and np.array_equal(_picture(data), tab.compose())
    three = c.post(T + "disc", {"op": "report", "ids": ids, **state})
    assert three["notes"]["3d"] == tab.note()
    if which == "same_day":           # 깜빡임: the same surface, ② laid on it
        assert tab._flickering() is False and c.raw(f"{T}disc_tex?ids={ids[0]},{ids[1]}&i=1")[0] == 200


def test_the_nerve_strands_are_the_viewers(web_served, desk):
    """시신경 다발 보기: the strands and the share read from the photo."""
    c = web_served
    row = _kim(c.db)[-1]
    tab = desk.GD.DiscTab(desk.photo(row, Req(c.web, {}).pixels(row)))
    r = c.post(T + "disc", {"op": "start", "ids": [row["id"]]})
    _sync(tab, r)
    tab.set_mode("3d")
    tab.sw_nerve.setChecked(True)
    paths, _drawn, _disc = tab.fibres()
    got = c.post(T + "disc_nerve", {"ids": [row["id"]], "disc": r["disc"], "cup": r["cup"], "state": r["state"],
                                    "strands": tab.s_strands.value()})
    assert got["count"] == len(paths) and got["share"] == pytest.approx(disc3d.read_share(paths))
    assert all(_near(a["behind"], b["behind"]) for a, b in zip(got["paths"], paths))
    assert got["tex"].startswith("data:image/jpeg;base64,")


@pytest.mark.parametrize("wave", [True, False])
def test_the_nerve_picture_is_the_viewers(web_served, desk, monkeypatch, wave):
    """시신경 다발 + 신호 (0.13.57): what 3D saves with the nerve shown — 빛 → 신호 (the light on the retina and one
    wave down every strand, the dots with their dark rims) or each strand's own signal — is the viewer's."""
    c = web_served
    row = _kim(c.db)[-1]
    tab = desk.GD.DiscTab(desk.photo(row, Req(c.web, {}).pixels(row)))
    r = c.post(T + "disc", {"op": "start", "ids": [row["id"]]})
    _sync(tab, r)
    tab.set_mode("3d")
    tab.sw_auto.setChecked(False)
    tab.set_view(-22, 14)
    tab.sw_nerve.setChecked(True)
    tab.sw_wave.setChecked(wave)
    t = 0.9                                     # (빛 → 신호: the light fading, the wave on its way over the retina)
    monkeypatch.setattr(desk.GD.time, "monotonic", lambda: tab._t0 + t)
    want = tab.compose()
    assert wave is False or disc3d.light_wave(t)[0] > 0.3
    nerve = {"strands": tab.s_strands.value(), "read": tab.sw_read.isChecked(), "rnfl": tab.sw_rnfl.isChecked(),
             "xray": tab.sw_xray.isChecked(), "pulse": True, "wave": wave, "t": t}
    status, data, _ = c.raw(T + "disc_render", {"ids": [row["id"]], "disc": r["disc"], "cup": r["cup"], "state": r["state"],
                                                "yaw": -22, "pitch": 14, "png": True, "lines": False, "contours": False,
                                                "bends": False, "nerve": nerve})
    got = _picture(data)
    assert status == 200 and got.shape == want.shape
    assert np.abs(got.astype(float) - want.astype(float)).mean() < 0.5
    nerve["pulse"] = False
    status, data, _ = c.raw(T + "disc_render", {"ids": [row["id"]], "disc": r["disc"], "cup": r["cup"], "state": r["state"],
                                                "yaw": -22, "pitch": 14, "png": True, "lines": False, "contours": False,
                                                "bends": False, "nerve": nerve})
    still = _picture(data)
    assert np.abs(got.astype(float) - still.astype(float)).mean() > 0.05      # (the signals and the light are drawn)



def test_the_detachment_on_the_whole_field_is_the_viewers(web_library, desk, monkeypatch):
    """전체 안저 3D · 망막박리 (추정) and 단면 (0.13.62): the lift the page lays on the whole field, the photo lit along
    its slopes, the line of 단면 on it, the side view along it, what is said of it and the picture saved — the viewer's."""
    from fundusview import demo, detach
    monkeypatch.setattr(detach, "suggest", detach.pale_patches)      # (a painted detachment: the pale rule finds it)
    db, web, _, _ = web_library
    req = Req(web, {})
    row = _kim(db)[-1]
    circle = (row["circle_cx"], row["circle_cy"], row["circle_r"])
    rgb = demo.paint_detachment(req.pixels(row), circle)
    ph = W.make_photo(req, row)
    ph._rgb, ph.key = rgb, ph.key + ("painted",)
    core = W.DiscCore(ph)
    tab = desk.GD.DiscTab(desk.photo(row, rgb))
    tab.set_mode("whole")
    assert not tab.sw_rd.isChecked() and not core.rd_saved()            # (nothing drawn on the 3D tab: off at first)
    tab.sw_rd.setChecked(True)
    est, lift = core.whole_rd()
    want_est, want_lift = tab._rd_found()
    assert est is not None and np.array_equal(lift, want_lift)
    info = core.rd_json()
    assert info["found"] and info["info"]["clock"] == want_est.info.clock and info["eye_px"] == tab._whole_base()["eye_px"]
    assert core.rd_text(tab.s_rd.value()) == tab._rd_text() and tab.s_rd.value() == W.RD_HEIGHT
    H, depth = core.whole_heights(100, 100, W.RD_HEIGHT)
    want_H, want_depth = tab.whole_heights()
    assert depth == pytest.approx(want_depth) and np.allclose(H, want_H, atol=1e-6)
    # the photo lit along the lift's slopes — as the page lights it from the slope of a lift of one pixel
    tex = core.texture_whole(False, W.RD_HEIGHT)
    assert np.array_equal(tex, tab._rd_texture(tab._whole_base()["tex"]))
    shade = 1.0 + W.RD_SHADE * np.tanh(1.6 * core.rd_px(W.RD_HEIGHT) * core.rd_shade_unit() / np.sqrt(2.0))
    page = np.clip(core.whole_base()["tex"].astype(np.float32) * shade[..., None], 0, 255)
    assert np.abs(page - tex).max() < 1.01                               # (uint8: cut, not rounded)
    # 단면: through where the retina stands highest at first, the line on the photo, the side view along it
    tab.sw_section.setChecked(True)
    x, y = info["peak"]
    c = (lift.shape[0] - 1) / 2.0
    a = min(175, int(round((np.degrees(np.arctan2(-(y - c), x - c)) % 180.0) / 5.0)) * 5 % 180)
    assert tab.s_section.value() == a and tab._section_at == (x, y)       # (0.13.75: through the top itself)
    assert np.array_equal(core.texture_whole(False, W.RD_HEIGHT, a, (x, y)), tab._texture_whole())
    got, want = core.section(a, 100, 100, W.RD_HEIGHT, (x, y)), tab.section()
    for k in ("x", "retina", "wall"):
        assert np.allclose(got[k], want[k], atol=1e-3), k
    assert all(got[k] == want[k] for k in ("lo", "hi", "mark")) and got["spot"] == pytest.approx(want["spot"])
    assert got["mm"] == pytest.approx(want["mm"]) and (got["retina"] - got["wall"]).max() > 1.0
    # the picture saved: the field turned (the page draws 단면 under it)
    tab.set_view(-22, 14)
    tab.sw_auto.setChecked(False)
    out = core.compose_whole(-22, 14, lines=False, rd=W.RD_HEIGHT, section=a, at=(x, y))
    seen = tab.compose()
    assert seen.shape[0] == out.shape[0] + desk.GD.SECTION_H and np.array_equal(out, seen[:out.shape[0]])
    # 0.13.65: a click puts the cut through that place (its direction kept) — a yellow dot there, its place along the line
    n = disc3d.WHOLE_PX
    assert tab.section_through(n * 0.3, n * 0.62) and tab._section_at is not None
    at = tab._section_at
    assert np.array_equal(core.texture_whole(False, W.RD_HEIGHT, a, at), tab._texture_whole())
    got, want = core.section(a, 100, 100, W.RD_HEIGHT, at), tab.section()
    for k in ("x", "retina", "wall"):
        assert np.allclose(got[k], want[k], atol=1e-3), k
    assert want["at"] is not None and got["at"] == pytest.approx(want["at"])
    assert not np.allclose(got["retina"], core.section(a, 100, 100, W.RD_HEIGHT)["retina"])   # (not the middle's line)
    tab.sw_auto.setChecked(False)
    out = core.compose_whole(-22, 14, lines=False, rd=W.RD_HEIGHT, section=a, at=at)
    seen = tab.compose()
    assert np.array_equal(out, seen[:out.shape[0]])
    tab.sw_section.setChecked(False)
    tab.sw_section.setChecked(True)
    assert tab._section_at is None                                      # ([단면] off and on: the middle again)
    core.disc, core.cup = {"pts": np.array(tab.disc["pts"])}, {"pts": np.array(tab.cup["pts"])}
    assert core.note(whole=True, rd=True) == tab.note() and tab.note().endswith(" · 망막박리 높이 추정 표시")


def test_the_whole_field_is_the_viewers(web_served, desk):
    """전체 안저 3D: where the lines lie on the whole field, the surface the page turns (its two parts make the
    viewer's at any 깊이 과장 · 안구 곡면), the picture saved and its note."""
    c = web_served
    row = _kim(c.db)[-1]
    req = Req(c.web, {})
    tab = desk.GD.DiscTab(desk.photo(row, req.pixels(row)))
    r = c.post(T + "disc", {"op": "start", "ids": [row["id"]]})
    _sync(tab, r)
    tab.state = dict(r["state"])
    tab.sw_lines.setChecked(True)
    tab.set_mode("whole")
    tab.sw_auto.setChecked(False)
    tab.set_view(-22, 14)
    state = {"disc": r["disc"], "cup": r["cup"], "state": r["state"]}
    info = c.post(T + "disc_whole", {"ids": [row["id"]], **state})
    assert np.allclose(info["to"], tab._to_whole()) and info["flat"] == tab._whole_flat() is None
    assert info["fov"] == tab._whole_base()["fov"] and info["n"] == disc3d.WHOLE_PX
    # 0.13.74: how the field was cut from the photo (the page cuts the photo as its screen shows it the same way)
    f, rgb = info["frame"], req.pixels(row)
    (cx, cy, cr), _geo = tab._whole_circle()
    tex, k, x0, y0 = disc3d.whole_square(rgb, (cx, cy, cr), disc3d.WHOLE_PX)
    assert (f["k"], f["cx"], f["cy"], f["r"]) == pytest.approx((k, cx, cy, cr)) and (f["x0"], f["y0"]) == (x0, y0)
    assert (f["w"], f["h"]) == (rgb.shape[1], rgb.shape[0])
    assert np.array_equal(tex, tab._whole_base()["tex"])
    status, data, head = c.raw(f"{T}disc_whole_heights?ids={row['id']}&px={disc3d.WHOLE_PX}")
    m, top = int(head["X-Size"]), float(head["X-Top"])
    bowl, rel = np.frombuffer(data, "<f4").reshape(2, m, m)
    H, depth = tab.whole_heights()
    assert status == 200 and m == disc3d.WHOLE_PX and np.allclose(bowl + rel - 0.5 * top, H * depth, atol=2e-3)
    tab.s_depth.set(150)
    tab.s_curve.set(40)
    H, depth = tab.whole_heights()
    assert np.allclose(0.4 * bowl + 1.5 * rel - 0.2 * top, H * depth, atol=2e-3)
    small = c.raw(f"{T}disc_whole_heights?ids={row['id']}")
    assert int(small[2]["X-Size"]) == W.WHOLE_MESH and len(small[1]) == 2 * 4 * W.WHOLE_MESH ** 2
    # the picture: the viewer's surface, the lines over it as the viewer draws them
    ask = {"ids": [row["id"]], "whole": True, "yaw": -22, "pitch": 14, "depth": 150, "curve": 40, "png": True, **state}
    status, data, _ = c.raw(T + "disc_render", {**ask, "lines": False})
    assert status == 200 and np.array_equal(_picture(data), tab.compose())
    status, data, _ = c.raw(T + "disc_render", ask)
    tab._draw()
    got, shown, bare = _picture(data), tab.render().astype(np.int16), tab.compose().astype(np.int16)
    assert np.abs(got - shown).mean() < 0.08 < np.abs(got - bare).mean()
    status, data, _ = c.raw(T + "disc_render", {**ask, "anaglyph": True})
    tab.sw_ana.setChecked(True)
    assert np.array_equal(_picture(data), tab.compose())
    assert c.post(T + "disc", {"op": "report", "ids": [row["id"]], **state})["notes"]["whole"] == tab.note()
    status, data, _ = c.raw(f"{T}disc_whole_tex?ids={row['id']}")
    assert status == 200 and np.abs(_picture(data) - tab._whole_base()["tex"]).mean() < 2.5


# -- 그린 필터 · 경과 비교 · 환자 설명 ---------------------------------------------------------------------------
def test_the_green_filter_and_its_findings(web_served, desk):
    c = web_served
    row = _kim(c.db)[-1]
    tab = desk.GD.WideTab(desk.photo(row, Req(c.web, {}).pixels(row)))
    info = c.get(f"{T}open?id={row['id']}")["photos"][0]["wide"]
    assert [info["w"], info["h"]] == [tab.src.shape[1], tab.src.shape[0]]
    assert np.allclose(info["disc"], tab.disc) and np.allclose(info["fovea"], tab.fovea)
    for look in ("green", "redfree", "color"):
        tab.look = look
        status, data, _ = c.raw(f"{T}wide_image?id={row['id']}&look={look}&k=1.5")
        assert status == 200 and np.abs(_picture(data) - tab.picture()).mean() < 2.5, look
    tab.marks = [(info["disc"][0] + 40, info["disc"][1] - 60, "RNFL 결손"), (info["disc"][0] - 30, info["disc"][1] + 50, "디스크 출혈")]
    tab._changed()
    got = c.post(T + "wide_info", {"disc": info["disc"], "fovea": info["fovea"], "marks": [list(m) for m in tab.marks]})
    assert got["ready"] and got["geo"] == tab.lbl_geo.text()
    assert sum((f"{f['title']} {f['sector']} {f['field']}".split() for f in got["findings"]), []) == \
        _words(tab.lbl_list.text())
    assert [s[0] for s in got["sectors"]] == [s[0] for s in G.sector_polygons(info["disc"], info["fovea"])]
    assert len(got["vf"]) == len(G.vf_points(info["disc"], info["fovea"]))
    assert c.post(T + "wide_info", {"disc": info["disc"]}) == {"ready": False}


def test_progress_lays_the_later_photo_on_the_earlier_one(web_served, desk):
    c = web_served
    old, new = _kim(c.db)[0], _kim(c.db)[-1]
    req = Req(c.web, {})
    tab = desk.GD.ProgressTab([desk.photo(r, req.pixels(r)) for r in (new, old)])
    got = c.get(f"{T}pair?ids={new['id']},{old['id']}")
    assert got["ids"] == [old["id"], new["id"]] and got["status"] == tab.status.text()
    assert (got["angle"], got["scale"], got["dx"], got["dy"]) == pytest.approx((tab.angle, tab.scale, tab.dx, tab.dy))
    assert got["dates"] == tab.lbl_dates.text() and got["note"] == tab.note()
    q = f"ids={new['id']},{old['id']}&angle={got['angle']}&scale={got['scale']}&dx={got['dx']}&dy={got['dy']}"
    status, data, _ = c.raw(f"{T}pair_image?what=a&{q}")
    assert np.abs(_picture(data) - tab.a).mean() < 2.5
    tab.set_mode("diff")
    status, data, _ = c.raw(f"{T}pair_image?what=diff&{q}")
    assert np.abs(_picture(data) - tab.compose()).mean() < 2.5
    tab.set_mode("blend")
    status, data, _ = c.raw(f"{T}pair_image?what=blend&mix=50&{q}")
    assert np.abs(_picture(data) - tab.compose()).mean() < 2.5
    other_eye = _kim(c.db, "OS")[-1]
    status, data, _ = c.raw(f"{T}pair?ids={new['id']},{other_eye['id']}")
    assert status == 400 and json.loads(data)["error"] == W.NEED_SAME_EYE


def test_the_patient_explanation_is_the_viewers(web_served, desk):
    c = web_served
    tab = desk.GD.ExplainTab()
    words = c.get(T + "explain")
    assert words["stages"] == list(G.STAGES) and words["model"] == G.NOTE_MODEL
    for i in range(len(G.STAGES)):
        tab.set_stage(i)
        assert words["text"][i] == tab.lbl_text.text() and words["cd"][i] == tab.lbl_cd.text()
        assert words["notes"][i] == tab.note()
    status, data, _ = c.raw(f"{T}explain_image?stage=2")
    assert status == 200 and np.array_equal(_picture(data), G.explain_picture(2, 600, G.sample_scene(600)))


# -- 환자 기록에 저장 ---------------------------------------------------------------------------------------------
def test_the_picture_is_saved_into_the_record(web_served):
    c = web_served
    old, new = _kim(c.db)[0], _kim(c.db)[-1]
    info = c.get(f"{T}open?id={new['id']}&second={old['id']}")
    versions = {str(p["id"]): p["version"] for p in info["photos"]}
    pic = _png_bytes(np.full((30, 40, 3), 90))

    def save(**kw):
        params = {"ids": f"{new['id']},{old['id']}", "note": "녹내장 분석 — 경과 비교", "eye": "OD",
                  "patient": info["patient"], "versions": versions}
        params.update(kw)
        return c.raw(f"{T}save?{_q(**params)}", pic)
    n = len(c.changes)
    status, data, _ = save()
    assert status == 200, data
    got = json.loads(data)["result"]
    assert got["said"] == "환자 기록에 새 사진으로 저장했습니다 — 녹내장 분석 — 경과 비교" and len(c.changes) > n
    row = c.db.get_image(got["id"])
    assert row["modality"] == "glaucoma" and row["laterality"] == "OD" and row["patient_ref"] == new["patient_ref"]
    assert json.loads(row["meta_json"])["derived_from"] == [new["id"], old["id"]] and (row["width"], row["height"]) == (40, 30)
    # it is not analysed again
    status, data, _ = c.raw(f"{T}open?id={got['id']}")
    assert status == 400 and json.loads(data)["error"] == "녹내장 분석 사진은 분석할 수 없습니다."
    # only while the photos are as the window found them
    status, data, _ = save(versions={str(new["id"]): "x", str(old["id"]): versions[str(old["id"])]})
    assert status == 400 and "원본 사진 정보가 바뀌었습니다" in json.loads(data)["error"]
    status, data, _ = save(patient="none")
    assert status == 400 and "환자 소속이 바뀌었습니다" in json.loads(data)["error"]
    status, data, _ = save(eye="")
    assert status == 400 and json.loads(data)["error"] == W.NEED_SAME_EYE
    other_eye = _kim(c.db, "OS")[-1]
    status, data, _ = save(ids=f"{new['id']},{other_eye['id']}", versions="")
    assert status == 400 and "같은 눈(OD 또는 OS)이 확인된 사진만" in json.loads(data)["error"]
    assert save()[0] == 200 and c.raw(f"{T}save?ids={new['id']}", b"not a picture")[0] == 400
    assert c.raw(f"{T}save?ids={new['id']}")[0] in (400, 404)


def test_bad_values_are_refused(web_served):
    c = web_served
    row = _kim(c.db)[-1]
    assert c.raw(T + "disc", {"op": "nothing", "ids": [row["id"]]})[0] == 400
    assert c.raw(T + "disc", {"op": "report", "ids": [row["id"]], "disc": [[1, 2]], "cup": [[1, 2]]})[0] == 400
    assert c.raw(T + "disc", {"op": "report", "ids": [999999]})[0] == 404
    assert c.raw(f"{T}disc_heights?ids={row['id']}&of=zzz")[0] == 400
    assert c.raw(f"{T}pair_image?what=b&ids={row['id']},{_kim(c.db)[0]['id']}&angle=90")[0] == 400
    assert c.raw(T + "wide_info", {"disc": ["a", 1], "fovea": [1, 2]})[0] == 400


# -- the page -----------------------------------------------------------------------------------------------
PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], console: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}, deviceScaleFactor: 1});
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error') out.console.push(m.text()); });
  const tab = () => page.evaluate(() => document.querySelector('.sheet.tw').glaucoma);
  const disc = (fn) => page.evaluate(fn);
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForSelector('#ptable tbody tr');
    await page.dblclick('#ptable tbody tr[data-ref]:has-text("김민수")');
    await page.waitForSelector('#simple .cell');
    await page.waitForTimeout(500);
    await page.click('[data-key="glaucoma"]');
    await page.waitForSelector('.gl .gl-split');
    await page.waitForFunction(() => { const t = document.querySelector('.sheet.tw').glaucoma; return t && t.ctl.disc && t.ctl.disc.res; }, null, {timeout: 60000});
    await page.waitForTimeout(500);
    // it opens on 3D, rocking, the photo alone: the lines off, the cards on the right hidden until 설정
    out.first = await disc(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
      return {mode: d.mode, on: d.on, side: d.sideEl.hidden, badge: d.badge.hidden, strands: d.strands,
              strip: [...d.strip.querySelectorAll('.gl-tool')].map(b => [b.textContent, b.classList.contains('on'), b.disabled])}; });
    out.tabs = await page.$$eval('.gl .tw-tabs button', t => t.map(x => [x.dataset.key, x.textContent]));
    out.foot = await page.$$eval('.gl .sheet-foot button', t => t.map(x => x.textContent));
    out.open = await disc(() => { const g = document.querySelector('.sheet.tw').glaucoma, d = g.ctl.disc;
      return {ids: g.info.photos.map(p => p.id), v: d.lblV.textContent, disc: d.disc, cup: d.cup, state: d.state, side: d.side}; });
    // the outlines' own sums, as glaucoma.py does them
    out.js = await page.evaluate(async () => {
      const m = await import('/web/t_glaucoma.js'), d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
      const mid = m.centre(d.disc);
      return {curve: m.curve(d.disc), centre: [mid, m.centre(d.cup)],
              turns: [[0, [mid[0] + 3, mid[1] - 80]], [2, [mid[0] - 40, mid[1] - 5]], [5, d.disc[4]]].map(([i, p]) => [i, p, m.inTurn(d.disc, i, p, mid)]),
              fix: [0.125, 0.375, 2.5, -0.125, 1.005, 0.6650000000000001].map(v => [v, m.fix(v, 2), m.fix(v, 0)])};
    });
    // 2D, the C/D lines shown: a point dragged up
    await page.click('.gl .gl-tool[data-value="2d"]');
    await page.click('.gl .gl-tool:has-text("C/D 선")');
    await page.waitForTimeout(500);
    out.badge = await disc(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc; return [d.badge.hidden, d.badge.textContent]; });
    const at = await disc(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc, p = d.disc[0];
      const [X, Y] = d.pane.toScreen(p[0], p[1]); const r = d.pane.canvas.getBoundingClientRect(); return [r.left + X, r.top + Y]; });
    await page.mouse.move(at[0], at[1]);
    await page.mouse.down();
    for (let k = 1; k <= 5; k++) { await page.mouse.move(at[0], at[1] - 5 * k); await page.waitForTimeout(40); }
    await page.mouse.up();
    await page.waitForFunction(() => document.querySelector('.sheet.tw').glaucoma.ctl.disc.state.disc === 'hand');
    await page.waitForTimeout(1500);
    out.dragged = await disc(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
      return {v: d.lblV.textContent, disc: d.disc, cup: d.cup, state: d.state, values: [...d.values.children].map(x => x.textContent)}; });
    // 설정 → 넓게, then 3D
    await page.click('.gl .gl-tool:has-text("설정")');
    await page.click('.gl .seg button:text("넓게")');
    await page.waitForFunction(() => document.querySelector('.sheet.tw').glaucoma.ctl.disc.st.field === 'wide');
    await page.waitForTimeout(1500);
    out.wide = await disc(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc; return {side: d.side, field: d.st.field}; });
    await page.click('.gl .gl-tool[data-value="3d"]');
    await page.waitForTimeout(3000);
    out.three = await page.evaluate(async () => {
      const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
      d.on.auto = false; d.chAuto.set(false); d.setView(-22, 14); d.restart();
      for (let k = 0; k < 60 && d.waiting; k++) await new Promise(r => setTimeout(r, 100));
      await new Promise(r => setTimeout(r, 300));
      const webgl = !!(d.surface && d.surface.gl);
      if (!webgl) return {webgl, shown: !d.flat3d.hidden};
      d.draw3d();
      const load = async u => { const i = new Image(); i.src = u; await i.decode(); return i; };
      const [gi, bi] = [await load(d.canvas3d.toDataURL('image/png')), await load(d.back3d.toDataURL('image/png'))];
      const p = d.renderParams(); p.png = true;
      const resp = await fetch('/api/tool/glaucoma/disc_render', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(p)});
      const srv = await createImageBitmap(await resp.blob());
      const w = srv.width, h = srv.height, c = document.createElement('canvas'); c.width = w; c.height = h;
      const g = c.getContext('2d'); g.drawImage(bi, 0, 0, w, h); g.drawImage(gi, 0, 0, w, h);
      const a = g.getImageData(0, 0, w, h).data;
      g.clearRect(0, 0, w, h); g.drawImage(srv, 0, 0);
      const s = g.getImageData(0, 0, w, h).data;
      let sum = 0, big = 0;
      for (let i = 0; i < a.length; i += 4) {
        const e = (Math.abs(a[i] - s[i]) + Math.abs(a[i + 1] - s[i + 1]) + Math.abs(a[i + 2] - s[i + 2])) / 3;
        sum += e; if (e > 40) big++;
      }
      return {webgl, mean: sum / (w * h), big: big / (w * h)};
    });
    // 3D: a point of the lines dragged on the turned surface stays under the cursor
    if (out.three.webgl) {
      const p0 = await disc(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
        d.setView(-24, 16); d.draw3d();
        const [X, Y] = d.view3().project([d.disc[2]])[0], r = d.stage.getBoundingClientRect(), [ow] = d.outSize();
        return {at: [r.left + (X + 0.5) / ow * r.width, r.top + (Y + 0.5) / ow * r.height], k: r.width / ow, before: d.disc[2]}; });
      await page.mouse.move(p0.at[0], p0.at[1]);
      await page.mouse.down();
      for (let k = 1; k <= 6; k++) { await page.mouse.move(p0.at[0] + 3 * k, p0.at[1] - 2 * k); await page.waitForTimeout(40); }
      const to = [p0.at[0] + 18, p0.at[1] - 12];
      out.drag3 = await page.evaluate(to => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
        const [X, Y] = d.view3().project([d.disc[2]])[0], r = d.stage.getBoundingClientRect(), [ow] = d.outSize();
        return {seen: [r.left + (X + 0.5) / ow * r.width, r.top + (Y + 0.5) / ow * r.height], to, held: !!d.drag, state: d.state.disc,
                disc: d.disc, auto: d.on.auto}; }, to);
      await page.mouse.up();
      await page.waitForTimeout(800);
      out.drag3.v = await disc(() => document.querySelector('.sheet.tw').glaucoma.ctl.disc.lblV.textContent);
      out.drag3.before = p0.before;
    }
    // 전체 안저 3D: the whole field turned — WebGL draws what the server draws
    await page.click('.gl .gl-tool[data-value="whole"]');
    await page.waitForFunction(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc; return d.drawnWhole || !d.flat3d.hidden; }, null, {timeout: 60000});
    out.whole = await page.evaluate(async () => {
      const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
      d.setView(-22, 14);
      await new Promise(r => setTimeout(r, 300));
      const webgl = !!(d.surface && d.surface.gl);
      const tools = [...d.strip.querySelectorAll('.gl-tool')].map(b => [b.textContent, b.disabled]);
      if (!webgl) return {webgl, tools};
      d.draw3d();
      const load = async u => { const i = new Image(); i.src = u; await i.decode(); return i; };
      const [gi, fi] = [await load(d.canvas3d.toDataURL('image/png')), await load(d.front3d.toDataURL('image/png'))];
      const p = d.renderParams(); p.png = true;
      const resp = await fetch('/api/tool/glaucoma/disc_render', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(p)});
      const srv = await createImageBitmap(await resp.blob());
      const w = srv.width, h = srv.height, c = document.createElement('canvas'); c.width = w; c.height = h;
      const g = c.getContext('2d'); g.fillStyle = '#000'; g.fillRect(0, 0, w, h); g.drawImage(gi, 0, 0, w, h); g.drawImage(fi, 0, 0, w, h);
      const a = g.getImageData(0, 0, w, h).data;
      g.clearRect(0, 0, w, h); g.drawImage(srv, 0, 0);
      const s = g.getImageData(0, 0, w, h).data;
      let sum = 0, big = 0;
      for (let i = 0; i < a.length; i += 4) {
        const e = (Math.abs(a[i] - s[i]) + Math.abs(a[i + 1] - s[i + 1]) + Math.abs(a[i + 2] - s[i + 2])) / 3;
        sum += e; if (e > 40) big++;
      }
      // 0.13.78: turned far, the back of the retina beyond the near rim — where the page draws it, as the server does
      d.setView(-60, 10);
      await new Promise(r => setTimeout(r, 300));
      const shot = async () => {
        d.draw3d();
        const [gl, fr] = [await load(d.canvas3d.toDataURL('image/png')), await load(d.front3d.toDataURL('image/png'))];
        g.clearRect(0, 0, w, h); g.fillStyle = '#000'; g.fillRect(0, 0, w, h); g.drawImage(gl, 0, 0, w, h); g.drawImage(fr, 0, 0, w, h);
        return g.getImageData(0, 0, w, h).data;
      };
      const far = await shot(), keep = d.info.whole_back;
      d.info.whole_back = null;
      const z = await shot();
      d.info.whole_back = keep;
      const q = d.renderParams(); q.png = true;
      const r2 = await fetch('/api/tool/glaucoma/disc_render', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(q)});
      g.clearRect(0, 0, w, h); g.drawImage(await createImageBitmap(await r2.blob()), 0, 0);
      const s2 = g.getImageData(0, 0, w, h).data;
      let nb = 0, eb = 0, lb = 0, li = 0, ni = 0, all = 0;
      for (let i = 0; i < far.length; i += 4) {
        const lit = (far[i] + far[i + 1] + far[i + 2]) / 3;
        all += (Math.abs(far[i] - s2[i]) + Math.abs(far[i + 1] - s2[i + 1]) + Math.abs(far[i + 2] - s2[i + 2])) / 3;
        if (Math.abs(far[i] - z[i]) + Math.abs(far[i + 1] - z[i + 1]) + Math.abs(far[i + 2] - z[i + 2]) > 30) {
          nb++; lb += lit;
          eb += (Math.abs(far[i] - s2[i]) + Math.abs(far[i + 1] - s2[i + 1]) + Math.abs(far[i + 2] - s2[i + 2])) / 3;
        } else if (lit > 10) { ni++; li += lit; }
      }
      d.setView(-22, 14);
      return {webgl, tools, mean: sum / (w * h), big: big / (w * h), size: [w, h], note: d.noteText(), ids: d.imageIds(),
              curve: !d.sCurve.hidden, card: !d.card3d.hidden, back: {part: nb / (w * h), err: eb / Math.max(nb, 1),
              lit: lb / Math.max(nb, 1), inside: li / Math.max(ni, 1), mean: all / (w * h)}};
    });
    await page.click('.gl .gl-tool[data-value="3d"]');
    await page.click('.gl .gl-tool:has-text("시신경 다발")');
    await page.waitForFunction(() => /가닥/.test(document.querySelector('.sheet.tw').glaucoma.ctl.disc.lblNerve.textContent), null, {timeout: 60000});
    out.nerve = await disc(() => document.querySelector('.sheet.tw').glaucoma.ctl.disc.lblNerve.textContent);
    // 그린 필터: a finding marked on the photo
    await page.click('.gl .tw-tabs button[data-key="wide"]');
    await page.waitForFunction(() => { const w = document.querySelector('.sheet.tw').glaucoma.ctl.wide; return w && w.bmp && w.geo.ready; }, null, {timeout: 60000});
    const spot = await disc(() => { const w = document.querySelector('.sheet.tw').glaucoma.ctl.wide;
      const [X, Y] = w.pane.toScreen(w.disc[0] + 40, w.disc[1] - 60); const r = w.pane.canvas.getBoundingClientRect(); return [r.left + X, r.top + Y]; });
    await page.mouse.click(spot[0], spot[1]);
    await page.waitForFunction(() => document.querySelector('.sheet.tw').glaucoma.ctl.wide.geo.findings.length === 1);
    out.wideTab = await disc(() => { const w = document.querySelector('.sheet.tw').glaucoma.ctl.wide;
      return {geo: w.lblGeo.textContent, list: w.list.textContent, marks: w.marks, disc: w.disc, fovea: w.fovea}; });
    // 경과 비교: the earlier photo of the eye, laid on
    await page.click('.gl .tw-tabs button[data-key="progress"]');
    await page.waitForFunction(() => { const p = document.querySelector('.sheet.tw').glaucoma.ctl.progress; return p && p.pair && /좌우/.test(p.status.textContent); }, null, {timeout: 60000});
    out.progress = await disc(() => { const p = document.querySelector('.sheet.tw').glaucoma.ctl.progress;
      return {ids: p.pair.ids, status: p.status.textContent, dates: p.lblDates.textContent}; });
    await page.click('.gl .seg button:text("변화 지도")');
    await page.waitForTimeout(800);
    // 시간별 비교 · OD · OS 비교: the compare area's tabs (this eye's lines go to OD · OS) — or what is not there yet
    for (const key of ['timeline', 'fellow']) {
      await page.click(`.gl .tw-tabs button[data-key="${key}"]`);
      await page.waitForFunction(k => { const g = document.querySelector('.sheet.tw').glaucoma, c = g.ctl[k];
        const pane = [...document.querySelectorAll('.gl .tw-pane')].find(p => !p.hidden);
        return (c && c.cmp && c.cmp.imageIds().length && c.cmp.note()) || (pane && /아직 웹 화면에 없습니다/.test(pane.textContent)); }, key, {timeout: 60000});
      out[key] = await page.evaluate(k => { const g = document.querySelector('.sheet.tw').glaucoma, c = g.ctl[k];
        return c && c.cmp ? {note: c.cmp.note(), ids: c.cmp.imageIds(), v: g.ctl.disc.lblV.textContent} : {missing: true}; }, key);
    }
    // 환자 설명
    await page.click('.gl .tw-tabs button[data-key="explain"]');
    await page.waitForFunction(() => { const e = document.querySelector('.sheet.tw').glaucoma.ctl.explain; return e && e.cStages; });
    await page.click('.gl .seg button:text("중기")');
    await page.waitForTimeout(800);
    out.explain = await disc(() => { const e = document.querySelector('.sheet.tw').glaucoma.ctl.explain; return {stage: e.stage, text: e.text.textContent, cd: e.cd.textContent}; });
    await page.click('.gl button:text("환자 기록에 저장")');
    await page.waitForTimeout(500);
    out.explainSave = await page.$eval('.gl .tw-status', e => e.textContent);
    // back to the disc: saved into the record
    await page.click('.gl .tw-tabs button[data-key="disc"]');
    await page.waitForTimeout(1000);
    await page.click('.gl button:text("환자 기록에 저장")');
    await page.waitForFunction(() => /저장했습니다/.test(document.querySelector('.gl .tw-status').textContent), null, {timeout: 60000});
    out.saved = await page.$eval('.gl .tw-status', e => e.textContent);
    // a phone
    await page.setViewportSize({width: 390, height: 844});
    await page.waitForTimeout(800);
    out.phone = await page.evaluate(() => { const s = document.querySelector('.gl .gl-side').getBoundingClientRect(), m = document.querySelector('.gl .gl-main').getBoundingClientRect();
      return {side: [s.left, s.top, s.width], main: [m.left, m.top, m.width, m.height], scroll: document.documentElement.scrollWidth}; });
    await page.click('.gl .sheet-head .x');
    await page.waitForTimeout(300);
    out.closed = await page.$('.gl') === null;
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


def test_the_page_opens_the_window_and_works_it(web_served, web_browser):
    c = web_served
    out = web_browser(PAGE, c.base, timeout=400)
    assert not out["errors"], out["errors"]
    # (stereo · 시간별 비교 · OD·OS 비교 come from their own areas; a missing one is a 404 of its module only)
    assert all("404" in m or "Failed to load resource" in m for m in out["console"]), out["console"]
    assert [k for k, _ in out["tabs"]] == ["disc", "wide", "stereo", "progress", "timeline", "fellow", "explain"]
    assert [t for _, t in out["tabs"]] == ["디스크 C/D · 3D", "그린 필터", "스테레오 보기", "경과 비교", "시간별 비교",
                                          "OD · OS 비교", "환자 설명"]
    assert out["foot"][:2] == ["환자 기록에 저장", "파일로 저장…"] and "인쇄" in out["foot"]
    # (as the viewer's 0.13.55) 3D rocking, the photo alone, the cards hidden; the column of picture buttons
    f = out["first"]
    assert f["mode"] == "3d" and f["side"] and f["badge"] and f["strands"] == 12
    assert {k: f["on"][k] for k in ("auto", "light", "lines", "contour", "bends", "nerve", "panel")} == \
        {"auto": True, "light": True, "lines": False, "contour": False, "bends": False, "nerve": False, "panel": False}
    assert [t for t, _, _ in f["strip"]] == ["2D", "3D", "전체", "흔들기", "입체 조명", "C/D 선", "등고선", "꺾임 점",
                                             "시신경 다발", "망막박리", "단면", "설정"]
    assert [t for t, on, _ in f["strip"] if on] == ["3D", "흔들기", "입체 조명"]
    assert [t for t, _, d in f["strip"] if d] == ["망막박리", "단면"]                  # (전체 안저 3D's own)
    assert out["badge"][0] is False and re.fullmatch(r"C/D \d\.\d\d", out["badge"][1])
    # the numbers it opened with are the server's (the viewer's: test_the_disc_tab_finds_…)
    ids = out["open"]["ids"]
    first = c.post(T + "disc", {"op": "start", "ids": ids})
    assert out["open"]["v"] == first["report"]["v"] and np.allclose(out["open"]["disc"], first["disc"])
    # its own sums are glaucoma.py's
    js = out["js"]
    assert np.allclose(js["curve"], G.curve({"pts": np.array(out["open"]["disc"])}), atol=1e-6)
    assert np.allclose(js["centre"][0], G.centre({"pts": np.array(out["open"]["disc"])}), atol=1e-6)
    assert np.allclose(js["centre"][1], G.centre({"pts": np.array(out["open"]["cup"])}), atol=1e-6)
    for v, two, zero in js["fix"]:
        assert (two, zero) == (f"{v:.2f}", f"{v:.0f}"), v
    try:
        from fundusview.ui.glaucoma_dialog import DiscTab
    except ImportError:
        DiscTab = None
    if DiscTab is not None:
        pts = np.array(out["open"]["disc"])
        for i, p, got in js["turns"]:
            assert np.allclose(got, DiscTab._in_turn(pts, i, p, js["centre"][0]), atol=1e-6)
    # a point dragged by hand: 직접, and the numbers of the outline as it is now
    d = out["dragged"]
    assert d["state"]["disc"] == "hand" and d["disc"][0][1] < out["open"]["disc"][0][1]
    now = c.post(T + "disc", {"op": "report", "ids": ids, "disc": d["disc"], "cup": d["cup"], "state": d["state"]})
    assert d["v"] == now["report"]["v"] and d["values"] == [t for t, _ in now["report"]["values"]]
    assert out["wide"]["field"] == "wide" and out["wide"]["side"] > out["open"]["side"]
    # 3D: WebGL draws what the server draws (or the server's picture is shown)
    three = out["three"]
    if three["webgl"]:
        assert three["mean"] < 4 and three["big"] < 0.03, three
    else:
        assert three["shown"]
    if three["webgl"]:                                     # a point dragged on the turned surface: under the cursor
        d3 = out["drag3"]
        assert d3["held"] and d3["state"] == "hand" and not d3["auto"], d3
        assert np.hypot(*np.subtract(d3["seen"], d3["to"])) < 1.5, d3
        assert np.hypot(*np.subtract(d3["disc"][2], d3["before"])) > 3
        now = c.post(T + "disc", {"op": "report", "ids": ids, "field": "wide", "disc": d3["disc"], "cup": out["dragged"]["cup"]})
        assert d3["v"] == now["report"]["v"]
    w3 = out["whole"]
    assert dict((t, dis) for t, dis in w3["tools"])["시신경 다발"] and not dict(w3["tools"])["C/D 선"]
    assert not dict(w3["tools"])["망막박리"] and not dict(w3["tools"])["단면"]     # (전체 안저 3D's own)
    if w3["webgl"]:
        assert w3["size"] == [disc3d.WHOLE_PX] * 2 and w3["curve"] and w3["card"]
        assert w3["mean"] < 3 and w3["big"] < 0.02, w3
        b = w3["back"]                                   # (the bowl's outside, beyond its near rim: dimmer than inside)
        assert b["part"] > 0.002 and b["err"] < 12 and 15 < b["lit"] < b["inside"] and b["mean"] < 4, b
        assert w3["note"].startswith("녹내장 분석 — 전체 안저 3D (") and w3["ids"] == ids[:1]
    assert re.search(r"가닥 \d+", out["nerve"])
    # 그린 필터: the finding named as the viewer names it
    w = out["wideTab"]
    info = c.post(T + "wide_info", {"disc": w["disc"], "fovea": w["fovea"], "marks": w["marks"]})
    assert w["geo"] == info["geo"] and w["list"].startswith(info["findings"][0]["title"])
    assert w["marks"][0][2] == "RNFL 결손"
    # 경과 비교: the eye's earlier photo, laid on as the server finds it
    p = out["progress"]
    pair = c.get(f"{T}pair?ids={','.join(map(str, p['ids']))}")
    assert p["status"] == pair["status"] and p["dates"] == pair["dates"] and len(p["ids"]) == 2
    if not out["timeline"].get("missing"):
        assert len(out["timeline"]["ids"]) >= 2 and "시간별 비교" in out["timeline"]["note"]
    if not out["fellow"].get("missing"):                   # this eye as 디스크 C/D has it now
        assert out["fellow"]["ids"] == ids[:1] and f"OD {out['fellow']['v']}" in out["fellow"]["note"]
    e = out["explain"]
    words = c.get(T + "explain")
    assert e["stage"] == 2 and e["text"] == words["text"][2] and e["cd"] == words["cd"][2]
    assert out["explainSave"].startswith("환자 설명 그림은 설명용 모형이라")
    # saved: a new photo of the patient, the disc as shown
    assert out["saved"].startswith("환자 기록에 새 사진으로 저장했습니다 — 녹내장 분석")
    made = [r for p in c.db.list_patients() for r in c.db.images_for_patient(p["id"]) if r["modality"] == "glaucoma"]
    assert len(made) == 1 and json.loads(made[0]["meta_json"])["derived_from"] == ids[:1]
    # on a phone: one column, nothing wider than the screen
    ph = out["phone"]
    assert ph["scroll"] <= 390 and ph["side"][1] >= ph["main"][1] + ph["main"][3] - 1 and ph["main"][2] <= 390
    assert out["closed"]


RD_PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], console: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}, deviceScaleFactor: 1});
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error') out.console.push(m.text()); });
  let step = 'start';
  const limit = (p, what) => { step = what; return Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error('stuck: ' + what)), 90000))]); };
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForSelector('#ptable tbody tr');
    await page.dblclick('#ptable tbody tr[data-ref]:has-text("김민수")');
    await page.waitForSelector('#simple .cell');
    await page.waitForTimeout(500);
    await page.click('[data-key="glaucoma"]');
    await page.waitForSelector('.gl .gl-split');
    await page.waitForFunction(() => { const t = document.querySelector('.sheet.tw').glaucoma; return t && t.ctl.disc && t.ctl.disc.res; }, null, {timeout: 60000});
    out.id = await page.evaluate(() => document.querySelector('.sheet.tw').glaucoma.info.photos[0].id);
    out.before = await page.evaluate(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
      return {rd: d.on.rd, tools: [...d.strip.querySelectorAll('.gl-tool')].filter(b => /망막박리|단면/.test(b.textContent)).map(b => [b.textContent, b.disabled])}; });
    await page.click('.gl .gl-tool[data-value="whole"]');
    await page.click('.gl .gl-tool:has-text("망막박리")');
    await page.waitForFunction(() => /망막박리 범위/.test(document.querySelector('.sheet.tw').glaucoma.ctl.disc.hint.textContent), null, {timeout: 90000});
    await page.click('.gl .gl-tool:has-text("단면")');
    await page.waitForTimeout(800);
    out.rd = await limit(page.evaluate(async () => {
      const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
      d.on.auto = false; d.setView(-22, 14);
      await new Promise(r => setTimeout(r, 300));
      d.draw3d();
      const n = d.info.whole_px, s = d.section(d.W.get(d.wKey()));
      const load = async u => { const i = new Image(); i.src = u; await i.decode(); return i; };
      const [gi, fi] = [await load(d.canvas3d.toDataURL('image/png')), await load(d.front3d.toDataURL('image/png'))];
      const p = d.renderParams(); p.png = true;
      const resp = await fetch('/api/tool/glaucoma/disc_render', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(p)});
      const srv = await createImageBitmap(await resp.blob());
      const w = srv.width, h = srv.height, c = document.createElement('canvas'); c.width = w; c.height = h;
      const k = gi.width / n, g = c.getContext('2d');
      g.fillStyle = '#000'; g.fillRect(0, 0, w, h);
      g.drawImage(gi, 0, 0, n * k, n * k, 0, 0, w, h); g.drawImage(fi, 0, 0, n * k, n * k, 0, 0, w, h);
      const a = g.getImageData(0, 0, w, h).data;
      g.clearRect(0, 0, w, h); g.drawImage(srv, 0, 0);
      const t = g.getImageData(0, 0, w, h).data;
      let sum = 0, big = 0;
      for (let i = 0; i < a.length; i += 4) {
        const e = (Math.abs(a[i] - t[i]) + Math.abs(a[i + 1] - t[i + 1]) + Math.abs(a[i + 2] - t[i + 2])) / 3;
        sum += e; if (e > 40) big++;
      }
      const pic = await d.picture();
      return {mean: sum / (w * h), big: big / (w * h), size: [w, h], stage: [gi.width, gi.height], angle: d.sectionAngle,
              params: {rd: p.rd, section: p.section}, hint: d.hint.textContent, note: d.noteText(),
              sliders: [!d.sRd.hidden, !d.sSection.hidden], section: {x: s.x, retina: s.retina, wall: s.wall, mm: s.mm},
              picture: [pic.canvas.width, pic.canvas.height], pnote: pic.note};
    }), 'compare');
    // 0.13.65: a press that does not move puts the cut through that place; a drag turns the field as before
    const d0 = () => document.querySelector('.sheet.tw').glaucoma.ctl.disc;
    const spot = async (fx, fy) => page.evaluate(([fx, fy]) => {
      const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc, r = d.stage.getBoundingClientRect(), [ow, oh] = d.outSize();
      const n = d.info.whole_px;
      return [r.left + fx * n / ow * r.width, r.top + fy * n / oh * r.height];
    }, [fx, fy]);
    out.peakSeen = await page.evaluate(async () => {        // (where the retina stands highest, as it is seen: a height to say)
      const m = await import(new URL('/web/t_glaucoma.js', location.href).href);
      const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc, n = d.info.whole_px, r = d.rdShown();
      const [x, y] = m.turnedView(m.rotation(...d.shown), n, n, d.info.view_dist, d.wholeZ(d.W.get(d.wKey()))).project([r.peak])[0];
      return [(x + 0.5) / n, (y + 0.5) / n];
    });
    const [cx, cy] = await spot(...out.peakSeen);
    await page.mouse.move(cx, cy); await page.mouse.down(); await page.mouse.move(cx + 2, cy + 1); await page.mouse.up();
    await page.waitForTimeout(400);
    out.clicked = await limit(page.evaluate(async () => {
      const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc, said = [];
      const fill = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function (t, ...rest) { said.push(String(t)); return fill.call(this, t, ...rest); };
      try { d.draw3d(); } finally { CanvasRenderingContext2D.prototype.fillText = fill; }
      const s = d.section(d.W.get(d.wKey())), p = d.renderParams();
      return {at: d.sectionAt, shown: d.shown, yaw: d.yaw, pitch: d.pitch, auto: d.on.auto, along: s.at, params: {section: p.section, at: p.at},
              section: {x: s.x, retina: s.retina, wall: s.wall}, said: said.filter(t => /여기 약/.test(t))};
    }), 'click');
    const [dx, dy] = await spot(0.55, 0.45);
    await page.mouse.move(dx, dy); await page.mouse.down(); await page.mouse.move(dx + 40, dy + 10, {steps: 4}); await page.mouse.up();
    await page.waitForTimeout(300);
    out.dragged = await page.evaluate(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc; return {at: d.sectionAt, yaw: d.yaw, pitch: d.pitch}; });
    await page.click('.gl .gl-tool:has-text("단면")');
    await page.click('.gl .gl-tool:has-text("단면")');
    await page.waitForTimeout(300);
    out.again = await page.evaluate(() => document.querySelector('.sheet.tw').glaucoma.ctl.disc.sectionAt);
    out.tips = await page.evaluate(() => { const d = document.querySelector('.sheet.tw').glaucoma.ctl.disc;
      return [d.chSection.title, d.sSection.title]; });
  } catch (e) { out.errors.push(String(e && e.stack || e)); }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def test_the_page_lifts_the_detachment_and_cuts_the_section(web_served, web_browser, monkeypatch):
    """전체 안저 3D · [망막박리] · [단면] on the page: the lift WebGL turns is the server's (the viewer's) picture, the
    side view along the line is DiscTab.section, the words under the picture are the viewer's, and what is saved
    has 단면 under the field."""
    from fundusview import demo, detach
    monkeypatch.setattr(detach, "suggest", detach.pale_patches)      # (a painted detachment: the pale rule finds it)
    c = web_served
    req = Req(c.web, {})
    for row in _patient_rows(c.db, "20260115001"):              # (김민수's photos, a detachment painted on each)
        circle = (row["circle_cx"], row["circle_cy"], row["circle_r"])
        rgb = demo.paint_detachment(req.pixels(row), circle)
        for col in ("file_path", "display_path"):
            if row[col]:
                Image.fromarray(rgb).save(row[col], format=Image.open(row[col]).format)
    out = web_browser(RD_PAGE, c.base, timeout=300)
    assert not out["errors"] and not out["console"], out
    assert out["before"] == {"rd": False, "tools": [["망막박리", True], ["단면", True]]}
    r = out["rd"]
    row = c.db.get_image(out["id"])
    core = W.DiscCore(W.make_photo(Req(c.web, {}), row))
    info = core.rd_json()
    x, y = info["peak"]
    k = (disc3d.WHOLE_PX - 1) / 2.0
    angle = min(175, int(round((np.degrees(np.arctan2(-(y - k), x - k)) % 180.0) / 5.0)) * 5 % 180)
    assert r["angle"] == angle and r["params"] == {"rd": W.RD_HEIGHT, "section": angle} and r["sliders"] == [True, True]
    assert r["hint"] == core.rd_text(W.RD_HEIGHT)
    assert r["note"].endswith(" · 망막박리 높이 추정 표시") and r["pnote"] == r["note"]
    assert r["stage"][1] > r["stage"][0] and r["picture"] == [disc3d.WHOLE_PX, disc3d.WHOLE_PX + 260]
    assert r["mean"] < 3.0 and r["big"] < 0.02, r                 # (WebGL's mesh of 512 · the server's of 768)
    want = core.section(angle, 100, 100, W.RD_HEIGHT, (x, y))           # (0.13.75: through the top itself)
    for key in ("x", "retina", "wall"):
        got = np.asarray(r["section"][key])
        assert got.shape == want[key].shape and np.abs(got - want[key]).mean() < 0.5, key
    assert r["section"]["mm"] == pytest.approx(want["mm"])
    # 0.13.65: the press (moved 2 px: still a click) put the cut through the place seen there — disc3d.unproject of
    # the field as it was shown; the side view along that line is DiscTab.section's, the place said in yellow
    k = out["clicked"]
    assert k["auto"] is False and k["at"] is not None and k["params"]["section"] == angle
    n = disc3d.WHOLE_PX
    H, depth = core.whole_heights(100, 100, W.RD_HEIGHT)
    yaw, pitch = k["shown"]
    fx, fy = out["peakSeen"]
    u, v = disc3d.unproject(np.float64([[fx * n - 0.5, fy * n - 0.5]]), H, depth, yaw, pitch, n,
                            perspective=disc3d.VIEW_DIST)[0]
    assert np.hypot(k["at"][0] - u, k["at"][1] - v) < 3.0, (k["at"], (u, v))
    assert k["params"]["at"] == pytest.approx(k["at"], abs=1e-3)
    want = core.section(angle, 100, 100, W.RD_HEIGHT, tuple(k["at"]))
    for key in ("x", "retina", "wall"):
        got = np.asarray(k["section"][key])
        assert got.shape == want[key].shape and np.abs(got - want[key]).mean() < 0.5, key
    assert k["along"] == pytest.approx(want["at"], abs=1e-3)
    i = min(int(np.searchsorted(want["x"], want["at"])), len(want["x"]) - 1)
    gap = want["retina"][i] - want["wall"][i]
    assert gap > 0.75 and k["said"] == [f"여기 약 {gap * want['mm']:.1f} mm"], (k["said"], gap)
    assert np.hypot(k["at"][0] - info["peak"][0], k["at"][1] - info["peak"][1]) < 4.0
    g = out["dragged"]                                             # (a drag: turned, the cut where it was)
    assert g["at"] == k["at"] and g["yaw"] != k["yaw"]
    assert out["again"] is None                                    # ([단면] off and on: through the middle again)
    assert out["tips"][1] == "단면: 자르는 선의 방향 — 0°: 가로 · 90°: 세로 (자르는 곳은 사진을 눌러 정합니다)"


RD3D_PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], console: []};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await b.newPage({viewport: {width: 1366, height: 900}, deviceScaleFactor: 1});
  page.on('pageerror', e => out.errors.push(e.message));
  let step = 'start';
  const msg = () => page.$eval('#stMsg', e => e.textContent);
  const menuOf = async sel => {
    await page.click(sel);
    await page.waitForSelector('#menu:not([hidden])');
    return page.$$eval('#menu button', t => t.map(x => [x.textContent.trim(), x.classList.contains('on'), x.classList.contains('sub')]));
  };
  const eye = async () => {                                // the 3D window 박리 3D opened: its 박리 입체 · 안구 모양
    await page.waitForSelector('.e3 .e3-canvas, .e3 .e3-nogl', {timeout: 60000});
    // (박리 입체 looks for the detachment first — the learned finder of 0.13.71 takes a moment — and then it is said)
    await page.waitForFunction(() => document.querySelector('.e3 .e3-nogl') || /안구 모양: 높이/.test(document.querySelector('#stMsg').textContent), null, {timeout: 120000});
    await page.waitForFunction(() => { const v = document.querySelector('.e3 .tw-busy'); return !v || v.hidden; }, null, {timeout: 90000});
    await page.waitForTimeout(600);
    const r = await page.evaluate(() => {
      const rd = [...document.querySelectorAll('.e3 label.chk')].find(l => l.textContent.trim() === 'Detach 3D');
      const seg = [...document.querySelectorAll('.e3 .seg button[data-value="detailed"]')];
      return {rd: rd ? rd.querySelector('input').checked : null, detailed: seg.length ? seg.some(x => x.classList.contains('on')) : null,
              nogl: document.querySelectorAll('.e3 .e3-nogl').length, n: document.querySelectorAll('.e3').length};
    });
    r.msg = await msg();
    await page.click('.e3 .sheet-head .x');
    await page.waitForFunction(() => !document.querySelector('.e3'));
    return r;
  };
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForSelector('#ptable tbody tr');
    if (await page.$eval('#procbar', e => e.hidden)) await page.click('[data-key="tools"]');
    out.keys = await page.$$eval('#procbar .tb', t => t.map(x => x.dataset.key));
    out.button = await page.$eval('#procbar [data-key="rd3d"]', e => [e.textContent.replace('▾', '').trim(), e.title, !!e.querySelector('svg'), !!e.querySelector('.caret')]);
    out.clear = await page.$$eval('#procbar .tb.has-menu', t => t.map(x => {      // (the name not under its ▾)
      const a = x.querySelector('span').getBoundingClientRect(), k = x.querySelector('.caret').getBoundingClientRect();
      return a.right <= k.left + 0.5;
    }));
    await page.keyboard.press('Escape');
    step = 'no photo';
    await page.click('#procbar [data-key="rd3d"]', {position: {x: 10, y: 10}});
    out.none = await msg();
    step = 'patient';
    await page.click('[data-key="list"]');
    await page.waitForSelector('#ptable tbody tr[data-ref]:has-text("김민수")', {state: 'visible'});
    await page.dblclick('#ptable tbody tr[data-ref]:has-text("김민수")');
    await page.waitForSelector('#simple .cell');
    await page.waitForTimeout(500);
    out.menu = await menuOf('#procbar [data-key="rd3d"] .caret');
    await page.click('#menu button:has-text("안구 모양")');
    step = 'eye';
    out.eye = await eye();
    out.way = await page.evaluate(() => localStorage.getItem('fv.rd3dWay'));
    out.menu2 = await menuOf('#procbar [data-key="rd3d"] .caret');
    await page.keyboard.press('Escape'); await page.mouse.click(5, 300);
    await page.click('#procbar [data-key="rd3d"]', {position: {x: 10, y: 10}});
    step = 'eye again';
    out.again = await eye();
    step = 'explain';
    out.explain = await menuOf('[data-key="explain"] .caret');
    await page.hover('#menu button.sub:has-text("Detach 3D (망막박리 추정)")');
    await page.waitForTimeout(200);
    out.sub = await page.$$eval('.menu:not(#menu):not([hidden]) button', t => t.map(x => [x.textContent.trim(), x.classList.contains('on')]));
    await page.click('.menu:not(#menu):not([hidden]) button:has-text("안저 입체")');
    step = 'whole';                                        // (0.13.74: on the photo itself — no window opened)
    await page.waitForFunction(() => { const e = document.querySelector('.f3'); return e && e.f3.drawn && e.f3.found() !== null; }, null, {timeout: 120000});
    out.whole = await page.evaluate(() => {
      const e = document.querySelector('.f3'), d = e.f3.tab;
      return {mode: d.mode, rd: d.on.rd, on: !!e.closest('#simple .cell, #detailMain'), windows: document.querySelectorAll('.sheet.tw').length,
              way: localStorage.getItem('fv.rd3dWay'), lit: document.querySelector('#procbar [data-key="rd3d"]').classList.contains('on'),
              pill: e.querySelector('.f3-pill').textContent};
    });
    out.wholeMsg = await msg();
    step = 'whole again';                                  // the button again: the flat photo
    await page.click('#procbar [data-key="rd3d"]', {position: {x: 10, y: 10}});
    await page.waitForFunction(() => !document.querySelector('.f3'));
    out.flat = {lit: await page.$eval('#procbar [data-key="rd3d"]', e => e.classList.contains('on')), msg: await msg()};
  } catch (e) { out.errors.push(step + ': ' + String(e && e.stack || e)); }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def test_the_bottom_button_opens_either_3d_of_the_detachment(web_served, web_browser):
    """박리 3D (0.13.66) on the page: the 영상 처리 툴바's button after 광각 비교 shows the photo looked at lifted — ▾
    안저 입체 (0.13.74: the whole field turned on the photo itself, no window — the button lit, pressed again the
    flat photo) or 안구 모양 (the 3D window's anatomical eye with 박리 입체 on); the way chosen is ticked and kept, the
    button opens it; the same two under 설명 ▾ → 망막박리 입체로 보기 (추정); without a photo it says so."""
    from fundusview.webtools import admin as A
    c = web_served
    out = web_browser(RD3D_PAGE, c.base, timeout=400)
    assert not out["errors"], out
    keys = out["keys"]
    assert keys[keys.index("wide_compare") + 1] == "rd3d"
    procbar = [x[0] for x in A.PROCBAR if x]
    assert procbar[procbar.index("wide_compare") + 1] == "rd3d"                 # (설정 → 화면 · 툴바: it can be taken off)
    assert out["button"] == ["Detach 3D", "Detach 3D", True, True] and all(out["clear"]), out["clear"]
    assert out["none"] == "Detach 3D — 사진을 먼저 고르세요"
    whole, eye = "안저 입체", "안구 모양"         # (0.13.81: the names only)
    assert [m[:2] for m in out["menu"]] == [[whole, True], [eye, False]]
    if not out["eye"]["nogl"]:
        assert out["eye"]["rd"] is True and out["eye"]["detailed"] is True and out["eye"]["n"] == 1
        assert out["eye"]["msg"] == "Detach 3D — 안구 모양: 높이 · 범위는 3D 막대의 [Retinal Detachment (추정)] 에서 (추정 · 참고용) · 일반 3D: 막대 왼쪽의 [3D]"
        assert out["again"]["rd"] is True                                       # (the button: the way chosen last)
    assert out["way"] == "eye" and [m[:2] for m in out["menu2"]] == [[whole, False], [eye, True]]
    sub = [m for m in out["explain"] if m[0] == "Detach 3D (망막박리 추정)"]
    assert sub and sub[0][2] and [m[0] for m in out["explain"]].index(sub[0][0]) == \
        [m[0] for m in out["explain"]].index("광각 비교 (초광각 사진 위에서)") + 1
    assert out["sub"] == [[whole, False], [eye, True]]
    w = out["whole"]
    assert w["mode"] == "whole" and w["rd"] is True and w["on"] and w["windows"] == 0 and w["lit"], w   # (on the photo)
    assert w["way"] == "whole" and w["pill"].startswith("안저 입체 · 추정")
    assert out["wholeMsg"] == ("Detach 3D — 안저 입체: 끌어서 돌리기 · 휠: 확대 · 단추를 다시 누르면 평면 사진 "
                               "(높이는 추정 · 참고용)")
    assert out["flat"] == {"lit": False, "msg": "Detach 3D — 평면 사진으로 돌아왔습니다"}
    assert "보고 있는 화면에서 바로" in out["button"][1] or out["button"][1] == "Detach 3D"     # (the short balloon)
    tip = next(x[2] for x in A.PROCBAR if x and x[0] == "rd3d")
    assert "안저 입체: 보고 있는 화면에서 바로" in tip and "다시 누르면 평면 사진" in tip


# -- 안저 입체 on the main screen (0.13.74 — the viewer's 0.13.72) ------------------------------------------------
FIELD_PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], console: []};
  const b = await chromium.launch({args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const ctx = await b.newContext({viewport: {width: 1366, height: 900}, deviceScaleFactor: 1, acceptDownloads: true});
  const page = await ctx.newPage();
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error') out.console.push(m.text()); });
  let step = 'start';
  const msg = () => page.$eval('#stMsg', e => e.textContent);
  const lit = () => page.$eval('#procbar [data-key="rd3d"]', e => e.classList.contains('on'));
  const press = () => page.click('#procbar [data-key="rd3d"]', {position: {x: 10, y: 10}});
  const ready = (id = null) => page.waitForFunction(want => {
    const e = document.querySelector('.f3'), p = e && e.f3;
    return !!p && p.drawn && (want === null || p.id === want) && p.found() !== null && !p.tab.waiting;
  }, id, {timeout: 120000});
  const gone = () => page.waitForFunction(() => !document.querySelector('.f3'));
  const state = () => page.evaluate(() => {
    const e = document.querySelector('.f3');
    if (!e) return null;
    const p = e.f3, t = p.tab, cell = e.closest('.cell');
    return {host: e.closest('#detailMain') ? 'detail' : cell ? 'cell' : 'other', over: e.previousElementSibling.className,
            under: e.nextElementSibling.className, id: p.id, drawn: p.drawn, found: p.found(),
            pill: e.querySelector('.f3-pill').textContent, note: e.querySelector('.f3-note').hidden,
            rock: p.rock, height: p.height, zoom: p.zoom, view: p.view,
            tab: t && {mode: t.mode, rd: t.on.rd, auto: t.on.auto, section: t.on.section, ana: t.on.ana, rdHeight: t.rdHeight,
                       angle: t.sectionAngle, at: t.sectionAt, yaw: t.yaw, pitch: t.pitch, gl: !!(t.surface && t.surface.gl),
                       transform: t.stage.style.transform, stage: [t.stage.clientWidth, t.stage.clientHeight], below: t.sectionBelow()},
            box: [e.clientWidth, e.clientHeight], strips: e.querySelectorAll('canvas.f3-strip').length,
            bar: [...e.querySelectorAll('.f3-bar > *')].map(x => [x.dataset.k, !x.hidden, x.classList.contains('on')]),
            windows: document.querySelectorAll('.sheet.tw').length,
            reanalyse: document.querySelector('#detailMain .reanalyse') ? getComputedStyle(document.querySelector('#detailMain .reanalyse')).display : null};
  });
  const centre = async () => { const r = await page.$eval('.f3 .gl-stage', e => { const b = e.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; }); return r; };
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForSelector('#ptable tbody tr');
    if (await page.$eval('#procbar', e => e.hidden)) await page.click('[data-key="tools"]');
    await page.keyboard.press('Escape');
    await page.click('[data-key="list"]');
    await page.waitForSelector('#ptable tbody tr[data-ref]:has-text("김민수")', {state: 'visible'});
    await page.dblclick('#ptable tbody tr[data-ref]:has-text("김민수")');
    await page.waitForSelector('#simple .cell');
    await page.waitForTimeout(600);

    step = 'on';                                            // Simple: on the selected photo's cell
    await press();
    await ready();
    out.on = await state();
    out.said = await msg();
    out.lit = await lit();

    step = 'turn';                                          // a drag turns it (흔들기 stops) · the wheel · a right click
    let [x, y] = await centre();
    await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + 30, y + 5, {steps: 3}); await page.mouse.move(x + 60, y + 10, {steps: 3}); await page.mouse.up();
    await page.waitForTimeout(150);
    out.turned = await state();
    await page.mouse.move(x + 40, y + 20);
    await page.mouse.wheel(0, -200);
    await page.waitForTimeout(150);
    out.near = await state();
    out.nearStage = await page.$eval('.f3 .gl-stage', e => e.getBoundingClientRect().width);
    await page.mouse.click(x + 40, y + 20, {button: 'right'});
    await page.waitForTimeout(150);
    out.first = await state();
    out.menuShown = await page.$eval('#menu', e => !e.hidden);

    step = 'click';                                         // 0.13.78: no 단면 here — a click on the field cuts nothing
    [x, y] = await centre();
    await page.mouse.click(x + 25, y - 15);
    await page.waitForTimeout(150);
    out.click = await state();

    step = 'height';                                        // 높이
    await page.$eval('.f3 [data-k="height"] input', e => { e.value = 80; e.dispatchEvent(new Event('input')); });
    await page.waitForTimeout(200);
    out.high = await state();

    step = 'picture';                                       // 복사 · 파일 · 인쇄: the turned field
    out.picture = await page.evaluate(async () => {
      const p = document.querySelector('.f3').f3, c = await p.picture(), n = p.tab.info.whole_px, q = c.width / n;
      const g = c.getContext('2d'), mid = g.getImageData(c.width >> 1, c.width >> 1, 1, 1).data;
      return {size: [c.width, c.height], q, n, mid: [...mid]};
    });
    await page.click('[data-key="save"]', {position: {x: 10, y: 10}});
    await page.waitForTimeout(200);
    out.refused = await msg();
    await page.click('[data-key="save"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    const [dl] = await Promise.all([page.waitForEvent('download'), page.click('#menu button:has-text("파일로 저장")')]);
    out.file = dl.suggestedFilename();

    step = 'next';                                          // another photo: turned in its turn, as it was left
    const before = out.high.id;
    await page.keyboard.press('ArrowRight');
    await page.waitForFunction(old => { const e = document.querySelector('.f3'); return e && e.f3.id !== null && e.f3.id !== old; }, before, {timeout: 30000});
    await ready();
    out.next = await state();
    step = 'flat';                                          // a photo that cannot be turned: seen flat, still on
    await page.keyboard.press('ArrowRight');
    await gone();
    await page.waitForTimeout(400);
    out.flat = {lit: await lit(), pane: !!(await page.$('.f3')), msg: await msg()};
    await page.keyboard.press('ArrowLeft');
    await ready(out.next.id);
    out.back = await state();

    step = 'look';                                          // the photo as processed is laid on the field
    const look = () => page.evaluate(() => {
      const p = document.querySelector('.f3').f3, t = p.tab, n = t.info.whole_px, look = p.opts.look(p.id);
      const key = JSON.parse(t.surface.texs.get('whole').key)[2];
      if (!look) return {key, look: null};
      const info = t.WI.get(t.wiKey()), tex0 = t.WT.get('tex');
      const a = document.createElement('canvas'); a.width = a.height = n;
      const ga = a.getContext('2d', {willReadFrequently: true}); ga.drawImage(tex0, 0, 0, n, n);
      const A = ga.getImageData(0, 0, n, n).data;
      const B = t.textureWhole(tex0, info, false, null, look).getContext('2d').getImageData(0, 0, n, n).data;
      const f = info.frame, cx = (f.cx - f.x0 + 0.5) * f.k - 0.5, cy = (f.cy - f.y0 + 0.5) * f.k - 0.5, R = f.r * f.k;
      let din = 0, nin = 0, outside = 0;
      for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
        const d = Math.hypot(x - cx, y - cy), i = 4 * (y * n + x);
        if (d < R - 4) { din += Math.abs(255 - B[i + 1] - A[i + 1]); nin++; }       // (네거티브: 255 − the photo as taken)
        else if (d > R + 4) outside = Math.max(outside, B[i], B[i + 1], B[i + 2]);
      }
      return {key, look: look.key, inside: din / nin, outside, n: nin};
    });
    out.plain = await look();
    await page.keyboard.press('n');
    await page.waitForFunction(() => { const p = document.querySelector('.f3').f3; return !!p.opts.look(p.id); });
    await page.waitForTimeout(300);
    out.negative = await look();
    await page.keyboard.press('n');
    await page.waitForFunction(() => { const p = document.querySelector('.f3').f3; return !p.opts.look(p.id); });
    await page.waitForTimeout(300);
    out.plainAgain = await look();

    step = 'esc';                                           // Esc: the flat photo again
    await page.keyboard.press('Escape');
    await gone();
    out.esc = {lit: await lit(), msg: await msg()};
    await page.keyboard.press('ArrowRight');                // (the photo that cannot be turned)
    await page.waitForTimeout(500);
    await press();
    await page.waitForTimeout(300);
    out.cannot = {msg: await msg(), lit: await lit(), pane: !!(await page.$('.f3'))};
    await page.keyboard.press('ArrowLeft');
    await page.waitForTimeout(500);

    step = 'detail';                                        // Detail: on the big photo
    await page.click('[data-key="view:detail"]');
    await page.waitForTimeout(500);
    out.detailBefore = {pane: !!(await page.$('.f3')), lit: await lit()};
    await press();
    await ready();
    out.detail = await state();
    [x, y] = await centre();
    await page.mouse.dblclick(x, y);                        // a double click: off
    await gone();
    out.dbl = {lit: await lit(), msg: await msg(), mode: await page.$eval('#detail', e => !e.hidden),
               reanalyse: await page.$eval('#detailMain .reanalyse', e => getComputedStyle(e).display)};
    step = 'page';                                          // another page: off
    await press();
    await ready();
    await page.click('[data-key="view:simple"]');
    await gone();
    out.page = {lit: await lit(), simple: await page.$eval('#simple', e => !e.hidden)};
    step = 'grid';                                          // 16장 보기: Detail first
    await page.click('[data-key="view:multi"]');
    await page.waitForSelector('#grid:not([hidden])');
    await press();
    await ready();
    out.grid = await state();
    out.gridMode = await page.$eval('#detail', e => !e.hidden);
    await page.click('.f3 [data-k="close"]');               // ✕
    await gone();
    out.closed = {lit: await lit(), msg: await msg()};
  } catch (e) { out.errors.push(step + ': ' + String(e && e.stack || e)); }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def test_the_whole_field_is_turned_on_the_screen_itself(web_served, web_browser, monkeypatch):
    """안저 입체 on the page's own screen (0.13.74, as the viewer's 0.13.72): [박리 3D] turns the photo looked at
    where it is shown — the selected cell of Simple, Detail's big photo (16장 보기: Detail first) — and no window
    opens. The picture is 디스크 C/D · 3D's 전체 안저 3D with the detachment lifted (the server's words under it) — its
    buttons 흔들기 · 높이 · ✕ (0.13.78: no 단면, no 적청 안경); a drag turns it, the wheel brings it nearer, a right click
    is the first view. What
    is chosen stays from photo to photo; a photo that cannot be turned is seen flat; the photo's processing is laid
    on the field; 저장 gives the turned picture as a file, never into the record; the button again, ✕, a double
    click, Esc or another page: the flat photo."""
    from fundusview import demo, detach
    monkeypatch.setattr(detach, "suggest", detach.pale_patches)      # (a painted detachment: the pale rule finds it)
    c = web_served
    req = Req(c.web, {})
    rows = _patient_rows(c.db, "20260115001")
    for row in rows:                                                 # (김민수's photos, a detachment painted on each)
        circle = (row["circle_cx"], row["circle_cy"], row["circle_r"])
        rgb = demo.paint_detachment(req.pixels(row), circle)
        for col in ("file_path", "display_path"):
            if row[col]:
                Image.fromarray(rgb).save(row[col], format=Image.open(row[col]).format)
    od = _kim(c.db)                                                  # (OD: the earliest first)
    c.db._exec("UPDATE images SET modality = 'anterior' WHERE id = ?", (od[0]["id"],))   # (no fundus field to turn)
    out = web_browser(FIELD_PAGE, c.base, timeout=500)
    assert not out["errors"] and not out["console"], out
    badge = "안저 입체 · 추정"

    def core_of(image_id):
        return W.DiscCore(W.make_photo(Req(c.web, {}), c.db.get_image(image_id)))

    def text(image_id, height=W.RD_HEIGHT):
        return f"{badge}  —  {core_of(image_id).rd_text(height)}"

    # on: over the photo of the selected cell (the captions and ◀ ▶ stay over it), the button lit, no window
    on = out["on"]
    assert on["host"] == "cell" and on["id"] == od[-1]["id"] and on["windows"] == 0 and out["lit"], on
    assert on["over"] == "pv-canvas" and on["under"].startswith("pv-cap") and on["drawn"] and on["note"]
    assert out["said"] == ("Detach 3D — 안저 입체: 끌어서 돌리기 · 휠: 확대 · 단추를 다시 누르면 평면 사진 "
                           "(높이는 추정 · 참고용)")
    t = on["tab"]
    assert t["mode"] == "whole" and t["rd"] is True and t["auto"] is True and t["gl"], t
    assert on["found"] is True and on["pill"] == text(on["id"])
    assert on["rock"] is True and on["height"] == W.RD_HEIGHT and on["zoom"] == 1
    assert t["stage"][0] == t["stage"][1] == min(on["box"])          # (the field: square, as large as the pane allows)
    wide = on["box"][0] >= 520                                       # 0.13.78: 흔들기 · 높이 · ✕ — no 단면, no 적청 안경
    assert wide and on["bar"] == [["rock", True, True], ["height", True, False], ["close", True, False]]
    assert t["section"] is False and t["ana"] is False and t["below"] is False and on["strips"] == 0

    # a drag turns it (흔들기 stops) · the wheel: nearer, about the cursor · a right click: the first view
    d = out["turned"]
    assert d["rock"] is False and d["tab"]["auto"] is False and d["bar"][0] == ["rock", True, False]
    assert d["tab"]["yaw"] != pytest.approx(-22, abs=1) and d["view"] == [d["tab"]["yaw"], d["tab"]["pitch"]]
    near = out["near"]
    assert near["zoom"] == pytest.approx(1.15) and "scale(1.15)" in near["tab"]["transform"]
    assert out["nearStage"] == pytest.approx(1.15 * near["tab"]["stage"][0], rel=0.01)
    first = out["first"]
    assert first["zoom"] == 1 and first["tab"]["transform"] == "" and first["view"] == [-22, 14] and not out["menuShown"]
    assert (first["tab"]["yaw"], first["tab"]["pitch"]) == (-22, 14) and first["rock"] is False

    # a click on the field (no drag): nothing cut, nothing nearer
    click = out["click"]
    assert click["tab"]["section"] is False and click["tab"]["at"] is None and click["zoom"] == 1 and click["strips"] == 0

    # 높이
    high = out["high"]
    assert high["height"] == 80 == high["tab"]["rdHeight"] and high["pill"] == text(on["id"], 80)
    assert high["tab"]["ana"] is False

    # the picture given while it is on: the field at its own pixels — a file, never the record
    pic = out["picture"]
    assert pic["n"] == disc3d.WHOLE_PX and pic["size"] == [round(pic["n"] * pic["q"])] * 2
    assert max(pic["mid"][:3]) > 40
    assert out["refused"] == ("안저 입체는 환자 기록에 사진으로 저장하지 않습니다 — 파일 저장 · 복사 · 인쇄는 됩니다 "
                              "(평면 사진으로 돌아가면 저장됩니다)")
    assert out["file"].endswith("_3d.png")
    assert len(_patient_rows(c.db, "20260115001")) == len(rows)

    # another photo: turned in its turn, as the one before was left
    nxt = out["next"]
    assert nxt["id"] == od[-2]["id"] and nxt["host"] == "cell" and nxt["found"] is True and nxt["pill"] == text(nxt["id"], 80)
    assert (nxt["rock"], nxt["height"]) == (False, 80)
    assert not nxt["tab"]["section"] and not nxt["tab"]["ana"] and nxt["tab"]["rdHeight"] == 80 and not nxt["tab"]["auto"]
    # … one that cannot be turned is seen flat (still on), the one after it is turned again
    assert out["flat"]["lit"] is True and out["flat"]["pane"] is False
    assert out["back"]["id"] == od[-2]["id"] and out["back"]["found"] is True

    # the photo as the screen shows it is laid on the field (네거티브: 255 − the photo), cut as the server cut it
    assert out["plain"] == {"key": "", "look": None} == out["plainAgain"]
    neg = out["negative"]
    assert neg["look"] and neg["key"] == neg["look"] and neg["n"] > 100000
    assert neg["inside"] < 6.0 and neg["outside"] == 0, neg

    # Esc · a photo that cannot be turned · Detail · a double click · another page · 16장 보기 · ✕
    assert out["esc"] == {"lit": False, "msg": "Detach 3D — 평면 사진으로 돌아왔습니다"}
    assert out["cannot"] == {"msg": "Detach 3D — 전안부 사진은 입체로 볼 수 없습니다", "lit": False, "pane": False}
    assert out["detailBefore"] == {"pane": False, "lit": False}
    det = out["detail"]
    assert det["host"] == "detail" and det["id"] == od[-2]["id"] and det["reanalyse"] == "none" and det["windows"] == 0
    assert (det["rock"], det["height"]) == (False, 80) and det["found"] is True and det["strips"] == 0
    dbl = out["dbl"]                                                 # (still Detail; 다시 분석 is back on the flat photo)
    assert dbl["lit"] is False and dbl["msg"] == "Detach 3D — 평면 사진으로 돌아왔습니다" and dbl["mode"] is True
    assert dbl["reanalyse"] != "none"
    assert out["page"] == {"lit": False, "simple": True}
    assert out["grid"]["host"] == "detail" and out["gridMode"] is True
    assert out["closed"] == {"lit": False, "msg": "Detach 3D — 평면 사진으로 돌아왔습니다"}


# -- the eye wall beyond the photo's frame (0.13.77) ----------------------------------------------------------------
WALL_PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const [base, file, frame] = process.argv.slice(2), out = {errors: []};
  const png = require('fs').readFileSync(file).toString('base64');
  const b = await chromium.launch();
  const page = await (await b.newContext()).newPage();
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(base + '/');
    out.wall = await page.evaluate(async ([png, frame]) => {
      const m = await import(new URL('/web/t_glaucoma.js', location.href).href);
      const img = new Image(); img.src = 'data:image/png;base64,' + png; await img.decode();
      const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
      c.getContext('2d').drawImage(img, 0, 0);
      const f = JSON.parse(frame), half = document.createElement('canvas');   // (the look may be a smaller copy)
      half.width = img.width / 2; half.height = img.height / 2;
      half.getContext('2d').drawImage(img, 0, 0, half.width, half.height);
      return [m.wallColour(c, f, f.wall), m.wallColour(half, f, f.wall)];
    }, [png, frame]);
  } catch (e) { out.errors.push(String(e && e.stack || e)); }
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def test_the_page_lays_the_viewers_eye_wall_beyond_the_frame(web_served, web_browser, tmp_path):
    """The page cuts the photo as its screen shows it the viewer's way (t_glaucoma.js ``textureWhole``): beyond a frame
    lower than the field, the eye wall of ``disc3d.wall_colour`` — the same colour from the photo or a smaller copy;
    the server says how (``whole_wall``) and lays it on its own texture."""
    from fundusview.demo import synth_fundus
    circle = (360.0, 270.0, 345.0)                                   # (taller than the frame, as RetiCam's 176°)
    rgb = synth_fundus(eye="OS", fov_deg=176, fov_type="internal", projection="radial", size=(720, 540),
                       circle=circle, seed=5)
    png = tmp_path / "tall.png"
    Image.fromarray(rgb).save(png, "PNG")
    c = web_served
    row = _kim(c.db)[-1]
    wall = c.get(f"{T}open?id={row['id']}")["whole_wall"]
    frame = {"w": 720, "h": 540, "cx": circle[0], "cy": circle[1], "r": circle[2],
             "wall": [disc3d.WHOLE_WALL, disc3d.WHOLE_WALL_TINT]}
    out = web_browser(WALL_PAGE, c.base, str(png), json.dumps(frame))
    assert not out["errors"], out["errors"]
    want = np.array(disc3d.wall_colour(rgb, circle))
    for got in out["wall"]:
        assert np.abs(np.array([int(v) for v in re.findall(r"\d+", got)]) - want).max() <= 3, (got, want)
    assert wall == [disc3d.WHOLE_WALL, disc3d.WHOLE_WALL_TINT]
