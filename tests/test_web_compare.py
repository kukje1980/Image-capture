"""비교 on the web page (webtools/compare.py · web/t_compare.js): 시간별 비교 · 변화 지도 · OD · OS 비교 answer
what the viewer's windows show — the same photos, fits, pictures and numbers — and are saved into the
patient's record as the viewer saves them."""
import base64
import io
import json
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from fundusview import changemap as C
from fundusview import photos
from fundusview import timeline as T
from fundusview import webtools
from fundusview.edits import EditError
from fundusview.webtools import compare as W


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def ask(web, name, verb="GET", body=None, **q):
    query = {}
    for k, v in q.items():
        if isinstance(v, dict):
            v = json.dumps(v)
        elif isinstance(v, (list, tuple)):
            v = ",".join(map(str, v))
        query[k] = [str(v)]
    raw = json.dumps(body).encode() if body is not None else b""
    head = {"Content-Type": "application/json"} if body is not None else None
    res, _ = webtools.call(web, "compare", name, verb, query, raw, head)
    return res


def pixels(reply) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(reply.data)).convert("RGB"))


def png_url(rgba: np.ndarray) -> str:
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


@pytest.fixture
def kim(web_library):
    """The patient with earlier exams: (db, web, patient, OD photos oldest first)."""
    db, web, _, _ = web_library
    W.forget()
    p = max(db.list_patients(), key=lambda p: len(db.images_for_patient(p["id"])))
    od = sorted((r for r in db.images_for_patient(p["id"]) if r["laterality"] == "OD" and r["modality"] not in W.SKIP),
                key=lambda r: (r["exam_date"], r["id"]))
    assert len(od) >= 3
    yield db, web, p, od
    W.forget()


def qphoto(web, row):
    """The viewer's Photo of a row (glaucoma_dialog.Photo), read as the server reads it."""
    from dataclasses import asdict

    from fundusview.ui.glaucoma_dialog import Photo

    return Photo(**asdict(W.glaucoma_photo(row, web.load(row))))


# -- the photos of an analysis, as the viewer's main window picks them --------------------------------
def test_the_photos_are_those_the_viewer_picks(app, kim):
    from fundusview.ui.main_window import MainWindow as MW

    db, web, p, od = kim
    fake = SimpleNamespace(db=db, _glaucoma_eye=MW._glaucoma_eye, _analysis_source_version=MW._analysis_source_version,
                           _glaucoma_shot=lambda row: None)
    fake._disc_source = lambda row, rgb: MW._disc_source(fake, row, rgb)
    for row in db.images_for_patient(p["id"]):
        assert W.glaucoma_eye(row) == MW._glaucoma_eye(row)
    first = od[-1]
    want = MW._glaucoma_series(fake, first, "OD")
    got = W.glaucoma_series(db, first, "OD")
    assert [(s.image_id, s.when, s.eye, s.caption) for s in got] == [(s.image_id, s.when, s.eye, s.caption) for s in want]
    rgb = web.load(first)
    a, b = W.glaucoma_photo(first, rgb), MW._glaucoma_photo(fake, first, rgb)
    for k in ("image_id", "eye", "disc", "disc_px", "fovea", "disc_found", "when", "caption", "scale_known"):
        assert getattr(a, k) == getattr(b, k), k
    assert W.fellow_row(db, first, "OD")["id"] == MW._fellow_row(fake, first, "OD")["id"]


# -- 시간별 비교 ---------------------------------------------------------------------------------------
def test_timeline_shows_what_the_viewers_tab_shows(app, kim):
    from fundusview.ui.timeline_tab import TimelineTab

    db, web, p, od = kim
    first = od[-1]
    got = ask(web, "timeline", id=first["id"])
    assert [s["id"] for s in got["shots"]] == [r["id"] for r in od] and got["eye"] == "OD" and got["need"] == ""
    assert got["title"].endswith("  ·  OD") and got["max"] == T.MAX_PHOTOS and got["frame"] == T.FRAME_PX
    shots = [T.Shot(s["id"], s["when"], s["eye"], s["caption"], lambda i=s["id"]: qphoto(web, db.get_image(i)))
             for s in got["shots"]]
    tab = TimelineTab(shots, current_id=first["id"])
    assert tab.checked == got["checked"]
    tab.ensure_loaded()
    ids = got["checked"]
    lay = ask(web, "timeline_lay", ids=ids, region="near", aligned=1)
    assert lay["shown"] == [s.image_id for s in tab.shown()] and lay["ref"] == tab.reference().image_id
    for i in lay["shown"]:
        assert lay["fits"][str(i)]["text"] == tab.fit_of(i).text() and lay["fits"][str(i)]["how"] == tab.fit_of(i).how

    def same(params, note=None):
        want = tab.compose()
        have = pixels(ask(web, "timeline_picture", ids=ids, fmt="png", **params))
        assert have.shape == want.shape and np.array_equal(have, want), params
        if note is not None:
            assert note == tab.note()

    second = lay["shown"][1]
    tab.select(second)
    tab.set_nudge(3.5, -2.0)                                          # moved by hand
    nudge = {second: [3.5, -2.0]}
    base = dict(region="near", aligned=1, nudge=nudge, sel=second)
    same({**base, "mode": "grid"})
    one = pixels(ask(web, "timeline_frame", id=second, ref=lay["ref"], region="near", aligned=1, dx=3.5, dy=-2, fmt="png"))
    assert np.array_equal(one, tab._laid[second])
    tab.set_mode("overlay")
    tab.set_pos(0.35)
    same({**base, "mode": "overlay", "pos": 0.35, "sel": tab.selected})
    tab.set_mode("flick")
    tab._phase = 1
    same({**base, "mode": "flick", "show": tab._sequence()[1].image_id})
    tab.set_mode("diff")
    tab.select(lay["shown"][-1])
    same({**base, "mode": "diff", "sel": lay["shown"][-1]})
    tab.set_region("wide")                                            # cut wider, not laid by the vessels
    tab.set_aligned(False)
    same({"region": "wide", "aligned": 0, "mode": "diff", "sel": lay["shown"][-1]})


def test_timeline_says_why_not(kim):
    db, web, p, od = kim
    def alone(q, r):                     # the only photo of that eye of the patient (whatever discs are found)
        return sum(1 for x in db.images_for_patient(q["id"])
                   if x["laterality"] == r["laterality"] and x["modality"] not in W.SKIP) == 1
    single = next(r for q in db.list_patients() if q["id"] != p["id"] for r in db.images_for_patient(q["id"])
                  if r["laterality"] in ("OD", "OS") and r["modality"] not in W.SKIP and alone(q, r))
    got = ask(web, "timeline", id=single["id"])
    assert got["need"] == W.NEED and got["checked"] == []
    with pytest.raises(EditError, match="사진이 삭제되었습니다. 다시 선택하세요."):
        ask(web, "timeline", id=999999)
    os_ = next(r for r in db.images_for_patient(p["id"]) if r["laterality"] == "OS")
    with pytest.raises(EditError, match="같은 눈"):
        ask(web, "timeline_lay", ids=[od[0]["id"], os_["id"]])


# -- 변화 지도 -----------------------------------------------------------------------------------------
def test_changemap_shows_what_the_viewers_window_shows(app, kim):
    from fundusview.ui.patient_views import ChangeDialog, Shot

    db, web, p, od = kim
    first = od[-1]
    got = ask(web, "changemap", id=first["id"])

    def shot(row):
        circle, disc, fovea = photos.marks_of(row)
        s = W._change_shot(row)
        return Shot(row["id"], s["when"], s["caption"], lambda row=row: web.load(row), circle, disc, fovea)
    others = [shot(db.get_image(s["id"])) for s in got["others"]]
    assert [s.image_id for s in others] == [r["id"] for r in reversed(od[:-1])] and got["start"] == 0
    dlg = ChangeDialog(shot(first), others, start=got["start"], title_line=got["title"])
    other = got["others"][got["start"]]["id"]
    pair = ask(web, "changemap_pair", id=first["id"], other=other, sens=5)
    assert pair["fit"] == dlg.lbl_fit.text() and pair["sides"] == dlg.lbl_sides.text() and not pair["failed"]
    s = max(1.0, 1.0 / dlg.view.scale())
    for at in (0.5, 0.3):
        dlg.set_at(at)
        want = dlg.picture()
        have = pixels(ask(web, "changemap_picture", id=first["id"], other=other, sens=5, marked=1, at=at, lw=s))
        assert have.shape == want.shape
        x = round(at * want.shape[1])
        away = np.ones(want.shape[1], bool)
        away[max(0, x - int(3 * s) - 2):x + int(3 * s) + 3] = False
        assert np.array_equal(have[:, away], want[:, away])               # the photos exactly; the line nearly
        assert np.abs(have[:, ~away].astype(int) - want[:, ~away]).mean() < 25
    dlg.s_sens.set(8)
    dlg._marks()
    assert ask(web, "changemap_pair", id=first["id"], other=other, sens=8)["fit"] == dlg.lbl_fit.text()
    dlg.c_mark.setChecked(False)
    dlg.set_at(0.0)
    plain = pixels(ask(web, "changemap_picture", id=first["id"], other=other, sens=8, marked=0, at=0.0, lw=s))
    assert np.array_equal(plain[:, 6:], dlg.picture()[:, 6:])
    new = pixels(ask(web, "changemap_image", id=first["id"], other=other, which="new", marked=0))
    assert new.shape == dlg._new.shape and max(new.shape[:2]) <= W.SHOW_PX
    assert np.abs(new.astype(int) - dlg._new).mean() < 2                  # (a JPEG)
    assert got["note"] == C.NOTE and got["sensitivity"] == list(C.SENSITIVITY)


def test_changemap_says_why_not(kim):
    db, web, p, od = kim
    single = next(r for q in db.list_patients() if q["id"] != p["id"] for r in db.images_for_patient(q["id"])
                  if r["laterality"] in ("OD", "OS") and r["modality"] not in W.SKIP and r["patient_ref"] is not None)
    with pytest.raises(EditError, match=f"이 환자의 {single['laterality']} 사진 중 다른 날짜에 찍은 것이 없습니다."):
        ask(web, "changemap", id=single["id"])
    with pytest.raises(EditError, match="비교할 같은 눈의 다른 날짜 사진이 없습니다"):
        ask(web, "changemap_pair", id=od[-1]["id"], other=od[-1]["id"])


# -- OD · OS 비교 --------------------------------------------------------------------------------------
def test_fellow_shows_what_the_viewers_tab_shows(app, kim):
    from fundusview.ui.fellow_tab import FellowTab
    from fundusview.ui.glaucoma_dialog import DiscTab

    db, web, p, od = kim
    first = od[-1]
    got = ask(web, "fellow", id=first["id"], method="hybrid", other_method="hybrid")
    mine = DiscTab(qphoto(web, first), method="hybrid")
    other_row = W.fellow_row(db, first, "OD")
    tab = FellowTab(mine, qphoto(web, other_row), method="hybrid")
    tab.refresh()
    assert got["ok"] and got["other"]["id"] == other_row["id"] and got["eye"] == "OD" and got["other_eye"] == "OS"
    assert np.allclose(got["disc"], mine.disc["pts"], atol=0.01) and np.allclose(got["cup"], mine.cup["pts"], atol=0.01)
    cds = tab.cds()
    for r in got["rows"]:
        assert r["vertical"] == pytest.approx(cds[r["eye"]]["vertical"], abs=1e-9)
        assert r["area"] == pytest.approx(cds[r["eye"]]["area"], abs=1e-9)
        assert r["here"] == (r["eye"] == "OD")
    assert got["note"] == tab.note() and got["diff"] == pytest.approx(tab.diff) and got["said"] == tab.flagged
    assert (got["width"], got["height"]) == tab._pics[0].shape[1::-1]
    q = dict(id=first["id"], method="hybrid", other_method="hybrid")
    for mode, flip, t in (("side", 0, 50), ("flick", 1, 50), ("blend", 0, 35)):
        tab.modes.set(mode)
        tab.s_blend.set(t)
        tab._mode_changed()
        tab._flip = bool(flip)
        want = tab.compose()
        have = pixels(ask(web, "fellow_picture", mode=mode, flip=flip, t=t, **q))
        assert have.shape == want.shape, mode
        assert np.abs(have.astype(int) - want).mean() < 3, mode         # (the lines drawn by OpenCV, not Qt)

    # this eye's lines as 디스크 C/D has them: moved, another field
    mine.set_field("wide")
    pts = mine.disc["pts"] * 1.0
    pts[:, 0] += 2.0
    mine.disc = {**mine.disc, "pts": pts}
    tab.refresh()
    moved = ask(web, "fellow", field="wide", disc=json.dumps(pts.tolist()), cup=json.dumps(mine.cup["pts"].tolist()), **q)
    assert moved["field"] == "wide" and moved["rows"][0]["vertical"] == pytest.approx(tab.cds()["OD"]["vertical"], abs=1e-6)
    assert moved["rows"][1]["vertical"] == pytest.approx(tab.cds()["OS"]["vertical"], abs=1e-6)


def test_fellow_without_the_other_eye(kim):
    db, web, p, od = kim
    single = next(r for q in db.list_patients() if q["id"] != p["id"] for r in db.images_for_patient(q["id"])
                  if r["modality"] not in W.SKIP and r["disc_x"] is not None
                  and W.fellow_row(db, r, W.glaucoma_eye(r)) is None)
    got = ask(web, "fellow", id=single["id"])
    assert not got["ok"] and got["none"] == W.NONE_TEXT
    with pytest.raises(LookupError):
        ask(web, "fellow_picture", id=single["id"])


# -- 환자 기록에 저장 ----------------------------------------------------------------------------------
def test_saved_into_the_record_as_the_viewer_saves(kim):
    db, web, p, od = kim
    ids = [r["id"] for r in od]
    versions = {str(r["id"]): W.version(r) for r in od}
    state = dict(kind="timeline", ids=ids, region="near", aligned=1, nudge={}, mode="grid", pos=0, sel=ids[-1])
    L = T.sheet([np.zeros((8, 8, 3), np.uint8)] * len(ids))[0].shape
    over = np.zeros((L[0], L[1], 4), np.uint8)
    over[5:15, 5:15] = (255, 0, 0, 255)                              # the page's writing (the dates)
    before = len(db.images_for_patient(p["id"]))
    res = ask(web, "save", "POST", {**state, "overlay": png_url(over), "patient_ref": p["id"], "versions": versions})
    want_note = f"녹내장 분석 — 시간별 비교 나란히 ({od[0]['exam_date']} → {od[-1]['exam_date']}, {len(ids)}장)"
    assert res["note"] == want_note and res["said"] == f"환자 기록에 새 사진으로 저장했습니다 — {want_note}"
    new = db.get_image(res["id"])
    assert len(db.images_for_patient(p["id"])) == before + 1
    assert new["modality"] == "glaucoma" and new["laterality"] == "OD" and new["note"] == want_note
    assert new["patient_ref"] == p["id"] and (new["height"], new["width"]) == L[:2]
    assert json.loads(new["meta_json"])["derived_from"] == ids
    assert all(new[k] is None for k in ("circle_r", "disc_x", "fovea_x", "fov_deg", "projection"))
    rgb = web.load(new)
    assert tuple(rgb[10, 10]) == (255, 0, 0) and tuple(rgb[30, 30]) != (255, 0, 0)

    # OD · OS 비교: kept with the eye being analysed
    res = ask(web, "save", "POST", {"kind": "fellow", "id": od[-1]["id"], "mode": "side", "patient_ref": p["id"],
                                    "versions": {str(od[-1]["id"]): W.version(od[-1])}})
    new = db.get_image(res["id"])
    assert res["note"].startswith("녹내장 분석 — OD · OS 비교 (수직 C/D OD ") and new["laterality"] == "OD"
    assert json.loads(new["meta_json"])["derived_from"] == [od[-1]["id"]]

    # not when the photos changed since the window was opened
    with pytest.raises(EditError, match="원본 사진 정보가 바뀌었습니다. 분석을 다시 여세요."):
        ask(web, "save", "POST", {**state, "patient_ref": p["id"], "versions": {**versions, str(ids[0]): "x"}})
    with pytest.raises(EditError, match="사진의 환자 소속이 바뀌었습니다. 분석을 다시 여세요."):
        ask(web, "save", "POST", {**state, "patient_ref": p["id"] + 1000, "versions": versions})
    with pytest.raises(ValueError):
        ask(web, "save", "POST", {**state, "overlay": "data:image/png;base64,AAAA"})
    with pytest.raises(ValueError):
        ask(web, "save", "POST", {**state, "overlay": png_url(over[:10])})


def test_pictures_stay_small_and_caches_bounded(kim):
    db, web, p, od = kim
    for r in od:
        ask(web, "timeline_frame", id=r["id"], region="wide")
    assert len(W._frames) <= W.FRAMES_KEPT and len(W._pairs) <= W.PAIRS_KEPT and len(W._discs) <= W.DISCS_KEPT
    img = pixels(ask(web, "timeline_picture", ids=[r["id"] for r in od], mode="grid"))
    assert max(img.shape[:2]) <= 2200
    assert max(pixels(ask(web, "fellow_picture", id=od[-1]["id"])).shape[:2]) <= 1600


# -- the page -----------------------------------------------------------------------------------------
def test_the_page_compares(web_served, web_browser):
    """시간별 비교 · 변화 지도 · OD · OS 비교 open from the 녹내장 menu, their controls work, the dates are
    written as timeline.py writes them, and 환자 기록에 저장 adds a photo."""
    days = [("2025-01-31", "2025-02-28"), ("2024-02-29", "2025-02-28"), ("2020-05-05", "2020-05-05"),
            ("2026-01-15", "2025-07-08"), ("2019-03-02", "2024-09-30"), ("", "2020-01-01"), ("2023-01-10", "2023-02-09")]
    marks = [["2019-03-02", "2021-06-15", "2026-03-01"], ["2020-01-01", "", "2021-01-01"], ["2020-01-01", "2020-01-01"]]
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], days = JSON.parse(process.argv[3]), marks = JSON.parse(process.argv[4]);
  const out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  const menuItem = async text => {
    await page.click('[data-key="glaucoma"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click(`#menu button:has-text("${text}")`);
  };
  const idle = async () => {
    await page.waitForTimeout(250);
    await page.waitForFunction(() => [...document.querySelectorAll('.cmp-busy')].every(x => x.hidden), null, {timeout: 60000});
    await page.waitForTimeout(250);
  };
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    const m = await page.evaluate(async ([days, marks]) => {
      const m = await import('/web/t_compare.js');
      return {gaps: days.map(([a, b]) => m.intervalText(a, b)), marks: marks.map(d => m.timeMarks(d)),
              sheets: [1, 3, 4, 7, 12].map(n => { const L = m.sheetLayout(n); return [L.H, L.W, L.cells]; })};
    }, [days, marks]);
    Object.assign(out, m);
    await page.dblclick(`#ptable tbody tr[data-ref="${process.argv[5]}"]`);
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);

    // 시간별 비교
    await menuItem('시간별 비교');
    await page.waitForSelector('.cmp .cmp-row');
    await idle();
    out.tlRows = await page.$$eval('.cmp-row', t => t.map(x => x.textContent));
    out.tlSpan = await page.$eval('.cmp-card .cmp-note', e => e.textContent);
    for (const mode of ['overlay', 'flick', 'diff', 'grid']) {
      await page.click(`.seg button[data-value="${mode}"]`);
      await idle();
    }
    await page.click('.cmp-row:nth-child(2) span');
    await page.waitForTimeout(200);
    out.tlStatus = await page.$eval('.cmp-card:nth-child(3) .cmp-note', e => e.textContent);
    await page.$eval('.cmp-card:nth-child(3) .sl input', e => { e.value = 4; e.dispatchEvent(new Event('input')); });
    await idle();
    out.tlMoved = await page.$eval('.cmp-card:nth-child(3) .cmp-note', e => e.textContent);
    await page.click('.seg button[data-value="disc"]');
    await idle();
    await page.click('.cmp-chip:has-text("혈관에 맞춤")');
    await idle();
    await page.click('button:has-text("처음과 최근")');
    await idle();
    out.tlCount = await page.$eval('.cmp-card:nth-child(2) .cmp-note', e => e.textContent);
    await page.click('.sheet-foot button:has-text("파일로 저장")');
    await page.waitForSelector('#menu:not([hidden])');
    const [file] = await Promise.all([page.waitForEvent('download'), page.click('#menu button:has-text("PNG")')]);
    out.tlFile = file.suggestedFilename();
    await page.click('.sheet-foot button:has-text("환자 기록에 저장")');
    await page.waitForFunction(() => /새 사진으로 저장했습니다/.test(document.querySelector('.tw-status').textContent), null, {timeout: 60000});
    out.tlSaved = await page.$eval('.tw-status', e => e.textContent);
    await page.click('.tw .x');

    // 변화 지도
    await menuItem('변화 지도');
    await page.waitForSelector('.cmp select option', {state: 'attached'});
    await idle();
    out.cmFit = await page.$eval('.cmp-card .cmp-note:nth-of-type(2)', e => e.textContent);
    const bb = await (await page.$('.tw .ip-canvas')).boundingBox();
    await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2);
    await page.mouse.down();
    await page.mouse.move(bb.x + bb.width * 0.2, bb.y + bb.height / 2, {steps: 4});
    await page.mouse.up();
    await page.click('.chk input');
    await idle();
    await page.$eval('.cmp-card .sl input', e => { e.value = 9; e.dispatchEvent(new Event('change')); });
    await idle();
    out.cmFit9 = await page.$eval('.cmp-card .cmp-note:nth-of-type(2)', e => e.textContent);
    await page.click('.sheet-foot button:has-text("그림 저장")');
    await page.waitForSelector('#menu:not([hidden])');
    const [pic] = await Promise.all([page.waitForEvent('download'), page.click('#menu button:has-text("PNG")')]);
    out.cmFile = pic.suggestedFilename();
    await page.click('.tw .x');

    // OD · OS 비교
    await menuItem('OD · OS 비교');
    await page.waitForSelector('.cmp-report table');
    await idle();
    out.fellow = await page.$eval('.cmp-report', e => e.innerText);
    for (const mode of ['flick', 'blend', 'side']) {
      await page.click(`.seg button[data-value="${mode}"]`);
      await page.waitForTimeout(150);
      out['hint_' + mode] = await page.$eval('.cmp-hint', e => e.textContent);
    }
    await page.click('.tw .x');

    // the tabs of 녹내장 분석 (another area's window draws them into its own box)
    out.tabs = await page.evaluate(async id => {
      const m = await import('/web/t_compare.js');
      const ctx = {current: id, picks: [], reload: async () => {}, menu: () => {}};
      const until = async f => { for (let i = 0; i < 400 && !f(); i++) await new Promise(r => setTimeout(r, 100)); };
      const quiet = box => [...box.querySelectorAll('.cmp-busy')].every(x => x.hidden);
      const mount = () => {
        const box = document.createElement('div');
        box.style.cssText = 'position:fixed;inset:0;display:flex;flex-direction:column;z-index:50;background:#000';
        document.body.append(box);
        return box;
      };
      const a = mount(), stopA = m.tab_timeline(a, ctx, {id});
      await until(() => a.compare && a.compare.imageIds().length >= 2 && quiet(a));
      const ca = await a.compare.picture();
      const tl = {ids: a.compare.imageIds(), eye: a.compare.eye(), note: a.compare.note(), size: [ca.width, ca.height]};
      stopA(); a.remove();
      const b = mount(), stopB = m.tab_fellow(b, ctx, {mine: {id, field: 'wide'}});
      await until(() => b.querySelector('.cmp-report table') && quiet(b));
      const cb = await b.compare.picture();
      const fl = {ids: b.compare.imageIds(), eye: b.compare.eye(), note: b.compare.note(), size: [cb.width, cb.height]};
      await b.compare.refresh({mine: {id, field: 'near'}});
      await until(() => quiet(b));
      fl.near = (await b.compare.picture()).width;
      stopB(); b.remove();
      return {tl, fl};
    }, +process.argv[6]);
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base, json.dumps(days), json.dumps(marks), str(_kim_ref(web_served.db)), str(_latest_od(web_served.db)))
    assert not out["errors"], out["errors"]
    assert out["gaps"] == [T.interval_text(a, b) for a, b in days]
    assert all(np.allclose(a, T.time_marks(d)) for a, d in zip(out["marks"], marks))
    for n, (h, w, cells) in zip([1, 3, 4, 7, 12], out["sheets"]):
        img, want = T.sheet([np.zeros((8, 8, 3), np.uint8)] * n)
        assert (h, w) == img.shape[:2] and [tuple(c) for c in cells] == want
    assert len(out["tlRows"]) == 3 and "기준일" in out["tlRows"][0] and out["tlSpan"].startswith("3장 · ")
    assert out["tlStatus"].startswith("선택: ") and "자동 맞춤" in out["tlStatus"]
    assert "손으로 좌우 +4 px, 상하 +0 px" in out["tlMoved"]
    assert out["tlCount"].startswith("2장 보는 중 · 표시하지 않은 사진 1장")
    assert out["tlSaved"].startswith("환자 기록에 새 사진으로 저장했습니다 — 녹내장 분석 — 시간별 비교 나란히")
    assert "일치점" in out["cmFit"] and "표시된 넓이" in out["cmFit9"]
    assert "OD" in out["fellow"] and "수직 C/D 차이" in out["fellow"]
    assert out["hint_side"] == "OD  |  OS" and out["hint_blend"] == "OD 위에 OS(좌우 뒤집음)를 50% 겹침"
    assert out["hint_flick"] in ("지금: OD", "지금: OS (좌우 뒤집음)")
    assert out["tlFile"].endswith(".png") and out["tlFile"].isascii() and "_glaucoma_" in out["tlFile"]
    assert out["cmFile"].endswith("_changemap.png") and out["cmFile"].isascii()
    db = web_served.db
    ref = _kim_ref(db)
    assert sum(r["modality"] == "glaucoma" for r in db.images_for_patient(ref)) == 1
    tl, fl = out["tabs"]["tl"], out["tabs"]["fl"]
    assert len(tl["ids"]) == 3 and tl["eye"] == "OD" and tl["note"].startswith("녹내장 분석 — 시간별 비교 나란히")
    assert tl["size"] == list(T.sheet([np.zeros((8, 8, 3), np.uint8)] * 3)[0].shape[1::-1])
    assert fl["ids"] == [_latest_od(db)] and fl["eye"] == "OD" and fl["note"].startswith("녹내장 분석 — OD · OS 비교 (수직 C/D")
    assert fl["size"][0] > fl["size"][1] and fl["near"] > 0


def _kim_ref(db) -> int:
    return max(db.list_patients(), key=lambda p: len(db.images_for_patient(p["id"])))["id"]


def _latest_od(db) -> int:
    od = [r for r in db.images_for_patient(_kim_ref(db)) if r["laterality"] == "OD" and r["modality"] not in W.SKIP]
    return max(od, key=lambda r: (r["exam_date"], r["id"]))["id"]


def test_the_web_tools_stay_without_qt():
    import ast
    from pathlib import Path

    src = Path(W.__file__).read_text(encoding="utf-8")
    names = {a.name for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    mods = {n.module or "" for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)}
    assert not any("PySide" in x or "Qt" in x for x in names | mods) and not any(m.startswith("ui") for m in mods)
    js = (Path(W.__file__).parents[1] / "web" / "t_compare.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "document.write" not in js         # (text goes in with el(…, {text}))
    for entry in ("timeline", "changemap", "fellow", "tab_timeline", "tab_fellow"):
        assert f"function {entry}(" in js
