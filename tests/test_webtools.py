"""The viewer's tools on the web page (webtools: /api/tool/<area>/<action>): an action is asked with GET or
POST, answers JSON or a picture / a file, changes the library and says so, tells the program running the
server through its hooks, and gives the page the words of a value to correct — as the page's tools.js
expects."""
import json
from pathlib import Path

import numpy as np
import pytest

from fundusview import edits, webtools
from fundusview.webtools import Reply, Req


@pytest.fixture
def actions():
    """Actions of a test area, gone again after the test."""
    added = []

    def add(name, fn, **kw):
        webtools.action("zz_test", name, **kw)(fn)
        added.append(("zz_test", name))
    yield add
    for key in added:
        webtools._ACTIONS.pop(key, None)


def test_actions_are_found_by_area_name_and_method(actions):
    actions("hello", lambda req: {"hi": req.str("who", "you")})
    actions("make", lambda req: {"ok": True}, method="POST", write=True)
    actions("both", lambda req: {}, method="ANY")
    assert webtools.find("zz_test", "hello", "GET").method == "GET"
    assert webtools.find("zz_test", "make", "POST").write
    assert webtools.find("zz_test", "both", "POST") and webtools.find("zz_test", "both", "GET")
    for area, name, method in (("zz_test", "hello", "POST"), ("zz_test", "make", "GET"), ("zz_test", "nope", "GET"),
                               ("nowhere", "hello", "GET")):
        with pytest.raises(LookupError):
            webtools.find(area, name, method)
    assert webtools.actions()["zz_test"] == ["both", "hello", "make"]
    result, changed = webtools.call(None, "zz_test", "hello", "GET", {"who": ["의사"]})
    assert result == {"hi": "의사"} and not changed


def test_a_request_reads_the_query_then_the_json_body():
    body = json.dumps({"n": 3, "ids": [4, 5], "flag": True, "name": "황반", "x": 1.5}).encode()
    req = Req(None, {"n": ["7"], "list": ["1,2, 3"], "bad": ["x"], "nan": ["nan"]}, body,
              {"content-type": "application/json"})
    assert req.int("n") == 7                      # the query first
    assert req.ids("ids") == [4, 5] and req.ids("list") == [1, 2, 3] and req.ids("none") == []
    assert req.bool("flag") and not req.bool("other") and req.str("name") == "황반"
    assert req.float("x") == 1.5 and req.int("missing", 9) == 9
    assert req.has("x") and req.has("n") and not req.has("missing")
    for bad in (lambda: req.int("bad"), lambda: req.float("nan"), lambda: req.int("missing"),
                lambda: req.ids("bad")):
        with pytest.raises(ValueError):
            bad()
    # a body that is not JSON is the action's to read (an upload); one that says JSON and is not: 400
    assert Req(None, {}, b"\x89PNG", {"content-type": "image/png"}).json is None
    with pytest.raises(ValueError):
        Req(None, {}, b"{oops", {"content-type": "application/json"}).json


def test_a_picture_or_a_file_as_the_answer():
    rgb = np.zeros((6, 8, 3), np.float32)
    rgb[..., 1] = 300                              # (clipped into bytes)
    png = Reply.png(rgb)
    assert png.ctype == "image/png" and png.data.startswith(b"\x89PNG") and not png.headers
    jpg = Reply.jpeg(np.zeros((6, 8, 4), np.uint8), name="눈.jpg")
    assert jpg.data.startswith(b"\xff\xd8") and jpg.headers["Content-Disposition"].startswith("inline;")
    f = Reply.file(b"%PDF-1.4", "application/pdf", "환자 요약 OD.pdf")
    cd = f.headers["Content-Disposition"]
    assert cd.startswith('attachment; filename="______OD.pdf"') and "filename*=UTF-8''%ED%99%98%EC%9E%90" in cd


def test_the_settings_as_they_were():
    from fundusview.config import Settings

    s = Settings(library_dir="/lib", inbox_dir="/inbox", share_key="k", watch_folders=["/a"])
    snap = webtools.settings_snapshot(s)
    assert snap["lib"] == str(Path("/lib")) and snap["inbox"] == str(Path("/inbox"))   # (\lib on Windows)
    assert snap["watch"] == ["/a"]
    assert snap["share"] == (s.share_mode, s.share_port, "k", s.server_url)
    s.watch_folders.append("/b")
    assert snap["watch"] == ["/a"]                 # (a copy: what they were)


# -- over the network, as the page asks ---------------------------------------------------------------
def test_the_server_answers_the_tools(web_served, actions):
    c = web_served
    row = c.db.list_patients()[0]
    image = c.db.images_for_patient(row["id"])[0]

    def describe(req):
        r = req.row("id")
        return {"id": r["id"], "eye": r["laterality"], "shape": list(req.pixels(r).shape)}
    actions("describe", describe)

    def note(req):
        c.db.update_image(req.int("id"), note=req.str("note"))
        return {"ok": True}
    actions("note", note, method="POST", write=True)
    actions("picture", lambda req: Reply.png(np.full((4, 5, 3), 200, np.uint8)))
    actions("sheet", lambda req: Reply.file(b"%PDF-1.4 test", "application/pdf", "요약.pdf"), method="POST", write=True)

    def strict(req):
        what = req.str("what")
        if what == "edit":
            raise edits.EditError("생년월일은 YYYY-MM-DD 로 적어 주세요")
        if what == "perm":
            raise PermissionError("no")
        if what == "value":
            raise ValueError("bad")
        raise LookupError("image")
    actions("strict", strict, method="ANY")
    hooked = []
    c.server.hooks["zz"] = lambda *a: hooked.append(a)
    actions("hook", lambda req: {"heard": req.hook("zz", 1, "둘"), "nobody": req.hook("missing")}, method="POST")

    assert "zz_test" in c.get("/api/tool")["areas"]
    got = c.get(f"/api/tool/zz_test/describe?id={image['id']}")
    assert got["id"] == image["id"] and got["shape"][2] == 3
    # a change: answered as every change ({result, before, rev}), and the server's window is told
    status, data, _ = c.raw("/api/tool/zz_test/note", {"id": image["id"], "note": "웹에서"})
    answer = json.loads(data)
    assert status == 200 and answer["result"] == {"ok": True} and answer["rev"] != answer["before"]
    assert c.db.get_image(image["id"])["note"] == "웹에서" and c.changes
    status, data, head = c.raw("/api/tool/zz_test/picture")
    assert status == 200 and head["Content-Type"] == "image/png" and data.startswith(b"\x89PNG")
    assert head["Cache-Control"] == "no-store"
    n = len(c.changes)
    status, data, head = c.raw("/api/tool/zz_test/sheet", {})
    assert data.startswith(b"%PDF") and "attachment" in head["Content-Disposition"] and len(c.changes) == n + 1
    # what went wrong, as the page shows it
    status, data, _ = c.raw("/api/tool/zz_test/strict?what=edit")
    assert status == 400 and json.loads(data) == {"error": "생년월일은 YYYY-MM-DD 로 적어 주세요", "user": True}
    assert c.raw("/api/tool/zz_test/strict?what=perm")[0] == 403
    assert c.raw("/api/tool/zz_test/strict?what=value", {})[0] == 400
    assert c.raw("/api/tool/zz_test/strict?what=gone")[0] == 404
    assert c.raw("/api/tool/zz_test/describe?id=999999")[0] == 404
    assert c.raw("/api/tool/zz_test/note")[0] == 404                 # (a POST action asked with GET)
    assert c.raw("/api/tool/zz_test/nothing")[0] == 404
    assert c.raw("/api/tool/ZZ/../share")[0] == 404
    # the program running the server is told
    assert c.post("/api/tool/zz_test/hook") == {"heard": True, "nobody": False} and hooked == [(1, "둘")]
    # and only with the password
    status, _, _ = c.raw(f"/api/tool/zz_test/describe?id={image['id']}", headers={"Cookie": ""})
    assert status == 401


def test_the_tools_page_files_are_served(web_served):
    web = Path(webtools.__file__).parents[1] / "web"
    for name in ("tools.js", "app.js", "app.css"):
        status, data, head = web_served.raw(f"/web/{name}")
        assert status == 200 and data == (web / name).read_bytes()
    assert web_served.raw("/web/tools.js")[2]["Content-Type"].startswith("text/javascript")


def test_the_page_opens_a_tool_and_says_what_is_not_there_yet(web_served, web_browser):
    """The menus of the new commands open (3D · Montage · Glaucoma · 설명 · 설정 ▾); an entry whose area is
    not on the page says so instead of failing; Multi shows the patient's photos 16 to a page."""
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    out.buttons = await page.$$eval('#cmdbar .tb', t => t.map(x => x.dataset.key));
    for (const key of ['glaucoma', 'explain', 'settings', 'montage', 'view3d']) {
      await page.click(`[data-key="${key}"] .caret`);
      await page.waitForSelector('#menu:not([hidden])');
      out['menu_' + key] = await page.$$eval('#menu button', t => t.length);
      await page.keyboard.press('Escape');
      await page.mouse.click(700, 888);
    }
    await page.click('[data-key="view:multi"]');
    await page.waitForSelector('#grid:not([hidden])');
    out.grid = await page.$$eval('#grid .gcell', t => t.length);
    await page.click('#grid .gcell');
    await page.waitForFunction(() => document.querySelector('#grid .gcell.pick'));
    await page.waitForTimeout(300);
    await page.click('[data-key="view:multi"]');
    await page.waitForSelector('#simple:not([hidden])');
    out.multiCells = await page.$$eval('#simple .cell', t => t.length);
    out.multiOn = await page.$eval('[data-key="view:multi"]', e => e.classList.contains('on'));
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base)
    assert not out["errors"], out["errors"]
    assert {"view:multi", "view3d", "montage", "glaucoma", "explain", "settings"} <= set(out["buttons"])
    assert all(out["menu_" + k] >= 2 for k in ("glaucoma", "explain", "settings", "montage", "view3d"))
    assert out["grid"] >= 2 and out["multiCells"] == 1 and out["multiOn"]


def test_a_tools_picture_goes_into_the_patients_record(web_library):
    """A picture a tool made (몽타주 · 디스크 2장 …) is kept next to its photo, as the viewer keeps it."""
    db, web, _, _ = web_library
    row = next(r for p in db.list_patients() for r in db.images_for_patient(p["id"]) if r["laterality"] == "OD")
    req = Req(web, {})
    with req.work():
        rgb = np.zeros((40, 60, 3), np.uint8)
    new = req.add_derived(row, rgb, "녹내장 분석", suffix="녹내장", modality="glaucoma")
    got = db.get_image(new)
    assert got["patient_ref"] == row["patient_ref"] and got["note"] == "녹내장 분석" and got["modality"] == "glaucoma"
    assert json.loads(got["meta_json"])["derived_from"] == row["id"] and (got["width"], got["height"]) == (60, 40)


def test_the_cd_ratio_and_grayscale_tools(web_served, web_browser):
    """더보기 ▾ C/D 비 (길이 · 면적) and 회색조 분석, as the viewer's image_view: the cup, then the disc."""
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(process.argv[2] + '/');
    await page.fill('#key', 'test'); await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.keyboard.press('Control+5');
    await page.waitForSelector('#detail:not([hidden])');
    await page.waitForTimeout(1000);
    const box = await (await page.$('#detailMain canvas')).boundingBox();
    const at = (fx, fy) => [box.x + box.width * fx, box.y + box.height * fy];
    const drag = async (a, c) => { await page.mouse.move(...a); await page.mouse.down(); await page.mouse.move(...c, {steps: 5}); await page.mouse.up(); };
    const msg = () => page.$eval('#stMsg', e => e.innerText);
    const pick = async label => { await page.click('[data-key="more"] .caret'); await page.click(`#menu button:has-text("${label}")`); };
    await pick('C/D 비 (길이)');
    await drag(at(0.40, 0.45), at(0.44, 0.45));
    out.cup = await msg();
    await drag(at(0.40, 0.55), at(0.50, 0.55));
    out.length = await msg();
    await pick('C/D 비 (면적)');
    for (const [x, y] of [[0.40, 0.40], [0.45, 0.40], [0.45, 0.45]]) { await page.mouse.click(...at(x, y)); await page.waitForTimeout(60); }
    await page.mouse.dblclick(...at(0.40, 0.45));
    out.cupArea = await msg();
    for (const [x, y] of [[0.35, 0.35], [0.55, 0.35], [0.55, 0.55]]) { await page.mouse.click(...at(x, y)); await page.waitForTimeout(60); }
    await page.mouse.click(...at(0.35, 0.55));
    await page.keyboard.press('Enter');
    out.area = await msg();
    await pick('회색조');
    await page.mouse.move(...at(0.5, 0.5)); await page.mouse.down();
    out.profile = await msg();
    await page.mouse.up();
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base)
    assert not out["errors"], out["errors"]
    assert out["cup"] == "cup 지름 표시됨 — 이제 disc 지름을 드래그하세요"
    assert out["length"] == "C/D (길이) = 0.40"
    assert out["cupArea"].startswith("cup 면적 ") and out["cupArea"].endswith("— 이제 disc 둘레를 클릭하세요")
    assert out["area"].startswith("C/D (면적) = 0.06") and "지름 환산 0.25" in out["area"]   # (a square ¼ as wide)
    assert out["profile"].startswith("회색조: 줄 y=") and "/ 255 (줄 평균" in out["profile"]


def _new_capture(folder: Path, when: str = "2026-12-03 09:30:00", eye: str = "OS") -> Path:
    """A photo just taken of 이서연 (a patient of the demo library), as the APOLLO camera saves it."""
    from PIL import Image

    from fundusview.demo import _apollo_comment, synth_fundus

    stamp = when.replace("-", "_").replace(" ", "_").replace(":", "_")
    p = folder / "PatientCapture" / "20260212003_이서연" / when[:10].replace("-", "_") / "COLOR" / f"{stamp}.120_MCOLOR.jpg"
    p.parent.mkdir(parents=True, exist_ok=True)
    rgb = synth_fundus(eye=eye, fov_deg=135.0, fov_type="internal", projection="equidistant", size=(544, 574), seed=9)
    Image.fromarray(rgb).save(p, quality=90, comment=_apollo_comment(when, eye, 90, 3007, "20260212003", "이서연").encode())
    return p


def test_the_page_hears_of_new_captures_not_of_edits(web_served, tmp_path):
    """새 영상 자동 표시: /api/rev?after=<id> gives the newest photo id and the photos taken since — an
    edit saved from a photo is not a new capture."""
    db, importer = web_served.db, web_served.server.importer
    assert set(web_served.get("/api/rev")) == {"rev"}                   # (the viewer's own question: unchanged)
    first = web_served.get("/api/rev?after=-1")
    assert first["newest"] == db.newest_image_id() > 0 and first["added"] == []
    assert web_served.get(f"/api/rev?after={first['newest']}")["added"] == []
    importer.import_file(_new_capture(tmp_path / "drop"), wait=False)
    row = next(r for r in db.images_for_patient(db.find_patient("20260212003")["id"]) if r["exam_date"] == "2026-12-03")
    req = Req(web_served.web, {})
    req.add_derived(row, np.zeros((20, 20, 3), np.uint8), "편집 영상")
    got = web_served.get(f"/api/rev?after={first['newest']}")
    assert got["newest"] == db.newest_image_id() > row["id"]
    assert got["added"] == [{"id": row["id"], "patient_ref": row["patient_ref"], "exam_date": "2026-12-03", "laterality": "OS"}]
    assert set(web_served.get("/api/rev?after=x")) == {"rev"}


def test_the_page_opens_a_new_capture_when_asked(web_served, web_browser, tmp_path):
    """보기 ▸ 새 영상 자동 표시 (this browser): a photo taken while another patient is on the screen opens
    its patient — the patient list makes way — and Simple's newest OD | OS show it."""
    import threading
    import time

    def camera():
        for _ in range(600):
            if (tmp_path / "go").exists():
                web_served.server.importer.import_file(_new_capture(tmp_path / "drop"), wait=False)
                return
            time.sleep(0.1)
    t = threading.Thread(target=camera, daemon=True)
    t.start()
    out = web_browser(r"""
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  const out = {errors: []};
  page.on('pageerror', e => out.errors.push(e.message));
  await page.goto(process.argv[2]);
  await page.fill('#key', 'test'); await page.click('#login button');
  await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
  await page.dblclick('#ptable tbody tr:has-text("김민수")');
  await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
  await page.click('[data-key="view"] .caret');
  await page.click('#menu button:has-text("새 영상 자동 표시")');
  out.toastOn = await page.$$eval('.toast', ts => ts.map(t => t.textContent).join(' | '));
  await page.click('[data-key="list"]');                     // the patient list open when the photo comes
  await page.waitForTimeout(5000);                           // (the page has asked once: the newest photo now)
  fs.writeFileSync('go', '');
  await page.waitForFunction(() => document.querySelector('#stPatient').textContent.includes('이서연'), null, {timeout: 30000});
  await page.waitForTimeout(300);
  out.patient = await page.textContent('#stPatient');
  out.listHidden = await page.$eval('#plw', e => e.hidden);
  out.mode = await page.$eval('#simple', e => e.hidden ? 'detail' : 'simple');
  out.toast = await page.$$eval('.toast', ts => ts.map(t => t.textContent).join(' | '));
  out.stored = await page.evaluate(() => localStorage.getItem('fv.follow'));
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base, timeout=180)
    t.join(timeout=5)
    assert out["errors"] == []
    assert "새 사진이 들어오면" in out["toastOn"] and out["stored"] == "1"
    assert "이서연" in out["patient"] and out["listHidden"] and out["mode"] == "simple"
    assert "새 사진이 들어왔습니다 — OS 2026-12-03" in out["toast"]


def test_the_page_follows_the_servers_view_settings(web_served, web_browser, tmp_path):
    """설정 of the server (as its viewer follows them): [Multi] · 16장 보기 only when switched on; a patient
    opens on 16장 보기 and the whole photo list when chosen; the 영상 처리 buttons taken off are not there;
    the photo list says the kind of photo, not the date, when so set — and a change in 설정 is followed."""
    script = r"""
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  const look = async () => ({
    multiShown: await page.$eval('[data-key="view:multi"]', e => !e.hidden),
    blueShown: await page.$eval('#procbar [data-key="chan:blue"]', e => !e.hidden),
    grid: await page.$eval('#grid', e => !e.hidden),
    book: await page.$eval('#books button.on', e => e.textContent),
    dates: await page.$$eval('#rows .th .d', t => t.length),
    kinds: await page.$$eval('#rows .th .m', t => t.length),
    thumbs: await page.$$eval('#rows .th', t => t.length),
  });
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr:has-text("김민수")');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    out.before = await look();
    await page.keyboard.press('Control+2');
    out.toast = await page.$$eval('.toast', t => t.map(x => x.textContent).join(' | '));
    fs.writeFileSync('change', '');                         // the server's 설정 change …
    while (!fs.existsSync('changed')) await page.waitForTimeout(100);
    await page.evaluate(() => window.dispatchEvent(new Event('fv-settings')));   // (as 설정 [확인] tells the page)
    await page.waitForFunction(() => !document.querySelector('[data-key="view:multi"]').hidden);
    await page.click('[data-key="list"]');
    await page.dblclick('#ptable tbody tr:has-text("김민수")');
    await page.waitForSelector('#grid:not([hidden])');
    await page.waitForTimeout(300);
    out.after = await look();
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""
    import threading
    import time

    web_served.settings.multi_view = False                 # (the viewer's first setting; the tests' is on)
    web_served.settings.open_book = "latest"               # (최신 검사 first, then 전체)

    def settle(folder):
        for _ in range(600):
            if (folder / "change").exists():
                s = web_served.settings
                s.multi_view, s.open_view, s.open_book = True, "grid", "all"
                s.hidden_tools, s.thumb_date, s.thumb_kind = ["chan:blue"], False, True
                (folder / "changed").write_text("")
                return
            time.sleep(0.1)
    t = threading.Thread(target=settle, args=(tmp_path,), daemon=True)     # (the script's folder)
    t.start()
    out = web_browser(script, web_served.base)
    assert not out["errors"], out["errors"]
    b, a = out["before"], out["after"]
    assert not b["multiShown"] and b["blueShown"] and not b["grid"] and b["book"] != "전체"
    assert b["dates"] == b["thumbs"] > 0 and b["kinds"] == 0
    assert "Multi · 16장 보기는 설정 → 화면 · 툴바에서 켭니다" in out["toast"]
    assert a["multiShown"] and not a["blueShown"] and a["grid"] and a["book"] == "전체"
    assert a["dates"] == 0 and a["kinds"] == a["thumbs"] > b["thumbs"]
