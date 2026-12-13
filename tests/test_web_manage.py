"""사진 관리 on the web page (webtools/manage.py — the viewer's main_window and ui/manage_dialogs.py): 삭제 into
지운 사진 (휴지통) and back, 다른 환자로 옮기기, 환자 합치기, 환자 삭제, 환자 입력, ★ 즐겨찾기, 작업 기록 of each
change, 내보내기 and 모의 AF — and a photo number given to a new photo after a 삭제 never showing the
old picture in the browser (the page's pictures are asked again, and told "the same" by their tag)."""
import io
import json
import urllib.error
import urllib.request
import zipfile

import numpy as np
import pytest
from PIL import Image

from fundusview import edits, share, webapi, webtools
from fundusview.config import Settings
from fundusview.db import Database
from fundusview.importer import Importer


@pytest.fixture
def library(tmp_path, demo_dir):
    settings = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.0, share_key="비밀 1234")
    db = Database(settings.library / "fundus.db")
    importer = Importer(db, settings)
    for f in sorted(p for p in demo_dir.rglob("*") if p.is_file()):
        importer.import_file(f, wait=False)
    web = webapi.WebService(db, settings, importer)
    yield db, web, settings, importer
    web.close()
    db.close()


def _call(web, name, method="POST", body=None, query=None, client="10.0.0.7"):
    data = json.dumps(body or {}).encode()
    return webtools.call(web, "manage", name, method, query or {}, data,
                         {"Content-Type": "application/json", "X-Fundus-Client": client})


def _photos(db):
    return [r for p in db.list_patients() for r in db.images_for_patient(p["id"])]


def _color(db):
    return next(r for r in _photos(db) if r["modality"] == "color" and r["circle_r"])


def _activity(db):
    return [dict(r) for r in db.list_activity()]


# -- 삭제 · 되돌리기 · 지운 사진 ----------------------------------------------------------------------------
def test_a_photo_deleted_goes_to_the_trash_and_comes_back(library):
    db, web, _, _ = library
    row = _color(db)
    web.photo(row["id"])
    web._tried.add(row["id"])                                                # (its macula looked for)
    web.render(row["id"], "green", [], 128)
    assert row["id"] in web._tried and any(k[0] == row["id"] for k in web._out)
    out, changed = _call(web, "delete", body={"ids": [row["id"], row["id"], 999999]})
    assert changed and out["n"] == 1 and len(out["trash"]) == 1 and "[↩ 삭제 되돌리기]" in out["text"]
    assert db.get_image(row["id"]) is None and db.count_trash() == 1
    assert row["id"] not in web._tried and not any(k[0] == row["id"] for k in web._out)   # forgotten
    act = _activity(db)[0]
    assert act["action"] == "사진 삭제" and act["n"] == 1 and act["host"] == "웹 10.0.0.7"
    assert act["patient_id"] == db.get_patient(row["patient_ref"])["patient_id"]
    # 지운 사진: its row, and its small picture (only the trash's own)
    t = _call(web, "trash", "GET")[0]
    assert len(t["rows"]) == 1 and t["rows"][0]["reason"] == "삭제" and t["text"].startswith("지운 사진 1장")
    pic, _ = _call(web, "trash_thumb", "GET", query={"id": [str(t["rows"][0]["id"])]})
    assert isinstance(pic, webtools.Reply) and pic.ctype.startswith("image/")
    with pytest.raises(LookupError):
        _call(web, "trash_thumb", "GET", query={"id": ["987654"]})
    # [↩ 삭제 되돌리기]
    back, _ = _call(web, "undo", body={"trash": out["trash"]})
    assert back["restored"] == [row["id"]] and back["text"] == "1장을 되돌렸습니다"
    assert db.get_image(row["id"])["patient_ref"] == row["patient_ref"] and db.count_trash() == 0
    act = _activity(db)[0]
    assert act["action"] == "사진 복원" and act["detail"] == "삭제 되돌리기"
    with pytest.raises(edits.EditError):
        _call(web, "delete", body={"ids": [999999]})


def test_the_trash_window_restores_purges_and_empties(library):
    db, web, _, _ = library
    rows = _photos(db)[:4]
    _call(web, "delete", body={"ids": [r["id"] for r in rows]})
    trash = _call(web, "trash", "GET")[0]["rows"]
    assert len(trash) == 4
    got, _ = _call(web, "restore", body={"trash": [trash[0]["id"]]})
    assert len(got["restored"]) == 1 and got["text"] == "1장을 복원했습니다."
    assert _activity(db)[0]["action"] == "사진 복원"
    n, _ = _call(web, "purge", body={"trash": [trash[1]["id"]]})
    assert n == {"n": 1} and _activity(db)[0]["action"] == "사진 완전히 지우기"
    n, _ = _call(web, "purge", body={"all": True})
    assert n == {"n": 2} and db.count_trash() == 0 and _activity(db)[0]["action"] == "휴지통 비우기"
    assert _call(web, "trash", "GET")[0]["text"] == "지운 사진이 없습니다."
    log = _call(web, "activity", "GET", query={"search": ["복원"]})[0]
    assert log["text"] == "1건" and log["rows"][0]["action"] == "사진 복원" and log["rows"][0]["n"] == "1장"
    assert _call(web, "activity", "GET")[0]["text"] == "4건"


# -- 옮기기 · 합치기 · 환자 삭제 · 환자 입력 · ★ ---------------------------------------------------------------
def test_photos_moved_to_another_patient_or_to_unassigned(library):
    db, web, _, _ = library
    a = max(db.list_patients(), key=lambda p: p["n_images"])
    b = next(p for p in db.list_patients() if p["id"] != a["id"])
    ids = [r["id"] for r in db.images_for_patient(a["id"])][:2]
    out, changed = _call(web, "move", body={"ids": ids, "ref": b["id"]})
    assert changed and out["n"] == 2 and out["text"].startswith(f"사진 2장을 {b['patient_id']}")
    assert all(db.get_image(i)["patient_ref"] == b["id"] for i in ids)
    act = _activity(db)[0]
    assert act["action"] == "사진 옮기기" and act["detail"].endswith(f"→ {_call(web, 'who', 'GET', query={'refs': [str(b['id'])]})[0][str(b['id'])]['who']}")
    out, _ = _call(web, "move", body={"ids": ids[:1], "ref": "none"})
    assert out["n"] == 1 and "★ 미분류" in out["text"] and db.get_image(ids[0])["patient_ref"] is None
    who = _call(web, "who", "GET", query={"refs": ["none," + str(a["id"])]})[0]
    assert who["none"]["who"] == "★ 미분류" and who[str(a["id"])]["who"].startswith(a["patient_id"])
    with pytest.raises(LookupError):
        _call(web, "move", body={"ids": ids, "ref": 987654})


def test_two_patients_merged_keeping_the_one_chosen(library):
    db, web, _, _ = library
    a, b = db.list_patients()[:2]
    na, nb = len(db.images_for_patient(a["id"])), len(db.images_for_patient(b["id"]))
    with pytest.raises(ValueError):
        _call(web, "merge", body={"a": a["id"], "b": b["id"], "keep": 987654})
    out, _ = _call(web, "merge", body={"a": a["id"], "b": b["id"], "keep": b["id"]})
    assert out["keep"] == b["id"] and out["n"] == na and db.get_patient(a["id"]) is None
    assert len(db.images_for_patient(b["id"])) == na + nb and out["text"].startswith("환자를 합쳤습니다 — ")
    assert _activity(db)[0]["action"] == "환자 합치기"


def test_a_patient_deleted_with_or_without_the_photos(library):
    db, web, _, _ = library
    a, b = db.list_patients()[:2]
    na, nb = len(db.images_for_patient(a["id"])), len(db.images_for_patient(b["id"]))
    out, _ = _call(web, "delete_patient", body={"ref": a["id"], "photos": "unassign"})
    assert out["n"] == na and "★ 미분류" in out["text"] and db.get_patient(a["id"]) is None
    assert db.count_unassigned() >= na and _activity(db)[0]["action"] == "환자 삭제 (사진은 미분류로)"
    out, _ = _call(web, "delete_patient", body={"ref": b["id"], "photos": "trash"})
    assert out["n"] == nb and len(out["trash"]) == nb and "지운 사진(휴지통)" in out["text"]
    assert _activity(db)[0]["action"] == "환자 삭제 (사진도 휴지통으로)"
    back, _ = _call(web, "undo", body={"trash": out["trash"]})           # (복원: the patient comes back too)
    assert len(back["restored"]) == nb and db.find_patient(b["patient_id"]) is not None
    with pytest.raises(ValueError):
        _call(web, "delete_patient", body={"ref": db.list_patients()[0]["id"], "photos": "maybe"})


def test_a_patient_typed_in(library):
    db, web, _, _ = library
    out, changed = _call(web, "new_patient", body={"patient_id": " 55501 ", "name": "박하늘", "birth_date": "19800101",
                                                  "sex": "F"})
    p = db.get_patient(out["ref"])
    assert changed and out["created"] and p["patient_id"] == "55501" and p["birth_date"] == "1980-01-01"
    assert out["who"] == "55501 박하늘 (1980-01-01)" and out["n_images"] == 0
    again, _ = _call(web, "new_patient", body={"patient_id": "55501", "name": "다른 이름"})
    assert again["ref"] == out["ref"] and not again["created"] and db.get_patient(out["ref"])["name"] == "박하늘"
    with pytest.raises(edits.EditError):
        _call(web, "new_patient", body={"patient_id": "  "})


def test_stars_on_and_off(library):
    db, web, _, _ = library
    ids = [r["id"] for r in _photos(db)[:3]]
    out, _ = _call(web, "star", body={"ids": ids[:1]})
    assert out["on"] and db.get_image(ids[0])["starred"] == 1 and "[★만]" in out["text"]
    out, _ = _call(web, "star", body={"ids": ids})                       # not all of them yet: on
    assert out["on"] and all(db.get_image(i)["starred"] for i in ids)
    out, _ = _call(web, "star", body={"ids": ids})                       # all of them: off
    assert not out["on"] and out["text"] == "★ 즐겨찾기를 3장에서 뺐습니다"
    p = db.get_patient(db.get_image(ids[0])["patient_ref"]) if db.get_image(ids[0])["patient_ref"] else None
    _call(web, "star", body={"ids": ids[:1], "on": True})
    thumbs = [t for x in web.exams(p["id"] if p else None) for t in x["photos"]]
    assert {t["id"]: t["starred"] for t in thumbs}[ids[0]] is True


# -- 내보내기 -----------------------------------------------------------------------------------------------
def test_photos_exported_with_the_names_of_the_settings(library):
    db, web, settings, _ = library
    settings.export_format, settings.export_name = "png", "{id}_{date}_{eye}"
    row = _color(db)
    p = db.get_patient(row["patient_ref"])
    one, changed = _call(web, "export", body={"ids": [row["id"]]})
    assert not changed and one.ctype == "image/png" and one.data.startswith(b"\x89PNG")
    want = f"{p['patient_id']}_{row['exam_date'].replace('-', '')}_{row['laterality']}.png"
    assert f"filename*=UTF-8''{urllib.request.quote(want)}" in one.headers["Content-Disposition"]
    assert Image.open(io.BytesIO(one.data)).size == (row["width"], row["height"])
    act = _activity(db)[0]
    assert act["action"] == "내보내기" and act["n"] == 1 and want in act["detail"]
    settings.export_format = "jpg"
    ids = [r["id"] for r in _photos(db)[:3]]
    many, _ = _call(web, "export", body={"ids": ids})
    assert many.ctype == "application/zip" and many.headers["X-Export-Count"] == str(len(ids))
    names = zipfile.ZipFile(io.BytesIO(many.data)).namelist()
    assert len(names) == len(ids) == len(set(names)) and all(n.endswith(".jpg") for n in names)
    with pytest.raises(edits.EditError):
        _call(web, "export", body={"ids": [999999]})


# -- 모의 AF · 광각 비교 ------------------------------------------------------------------------------------
def test_pseudo_af_of_a_colour_photo_only(library):
    db, web, _, _ = library
    row = _color(db)
    assert _call(web, "af_check", "GET", query={"id": [str(row["id"])]})[0] == {"ok": True, "text": ""}
    jpeg, _size, _ = web.render(row["id"], "af", [], 256)
    af = np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB")).astype(int)
    plain = np.asarray(Image.open(io.BytesIO(web.render(row["id"], "rgb", [], 256)[0])).convert("RGB")).astype(int)
    assert af.shape == plain.shape and np.abs(af - plain).mean() > 10           # another picture
    assert web.render_tag(row["id"], "af", [], 256) != web.render_tag(row["id"], "rgb", [], 256)
    grey = next((r for r in _photos(db) if r["modality"] not in (None, "", "color", "montage")), None)
    if grey is None:                                                           # (make one: a red-free photo)
        db.update_image(row["id"], modality="redfree")
        grey = db.get_image(row["id"])
    why = _call(web, "af_check", "GET", query={"id": [str(grey["id"])]})[0]
    assert not why["ok"] and why["text"].startswith("모의 AF는 컬러 안저 사진에서만 만듭니다 — 이 사진은 ")
    with pytest.raises(edits.EditError):
        web.render(grey["id"], "af", [], 256)


# -- over the network: the pictures never come back under a number given again ----------------------------
@pytest.fixture
def served(library):
    db, _web, settings, importer = library
    server = share.ShareServer(db, settings, importer, port=0)
    server.start()
    base = f"http://127.0.0.1:{server.port}"
    req = urllib.request.Request(base + "/api/login", json.dumps({"key": "비밀 1234"}).encode(), method="POST")
    cookie = urllib.request.urlopen(req).headers["Set-Cookie"].split(";")[0]
    yield db, server, base, {"Cookie": cookie}
    server.stop()


def _get(url, head):
    return urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=60)


def test_pictures_are_asked_again_and_told_the_same_by_their_tag(served, tmp_path):
    db, server, base, head = served
    row = _color(db)
    for path in (f"/api/file/{row['id']}/thumb", f"/api/file/{row['id']}/view",
                 f"/api/render/{row['id']}?ch=green&ops=&max=256"):
        r = _get(base + path, head)
        tag = r.headers["ETag"]
        assert "no-cache" in r.headers["Cache-Control"] and "max-age" not in r.headers["Cache-Control"] and tag
        r.read()
        with pytest.raises(urllib.error.HTTPError) as he:                    # the one the browser has
            _get(base + path, {**head, "If-None-Match": tag})
        assert he.value.code == 304
    # 삭제 of the newest photo, then its number given to the next photo imported: another tag — the browser
    # takes the new picture
    row = db.get_image(db.newest_image_id())
    tag_before = _get(base + f"/api/file/{row['id']}/thumb", head).headers["ETag"]
    render_before = _get(base + f"/api/render/{row['id']}?ch=rgb&ops=&max=256", head).headers["ETag"]
    req = urllib.request.Request(base + "/api/tool/manage/delete", json.dumps({"ids": [row["id"]]}).encode(),
                                 {**head, "Content-Type": "application/json"}, method="POST")
    out = json.loads(urllib.request.urlopen(req, timeout=60).read())
    assert out["result"]["n"] == 1 and _activity(db)[0]["host"] == "웹 127.0.0.1"
    rgb = np.zeros((300, 400, 3), np.uint8)
    rgb[100:200, 100:300] = (200, 90, 40)
    tmp = tmp_path / "drop" / "again.jpg"
    tmp.parent.mkdir()
    Image.fromarray(rgb).save(tmp, "JPEG")
    res = server.importer.import_file(tmp, wait=False)
    assert res.image_id == row["id"]                   # (SQLite gives the newest row's number out again)
    assert _get(base + f"/api/file/{row['id']}/thumb", head).headers["ETag"] != tag_before
    assert _get(base + f"/api/render/{row['id']}?ch=rgb&ops=&max=256", head).headers["ETag"] != render_before


# -- in a browser: the page as the viewer (0.13.41 – 0.13.61) --------------------------------------------
PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], dialogs: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1280, height: 860}});
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('dialog', d => { out.dialogs.push(d.message()); d.accept(); });
  const msg = () => page.$eval('#stMsg', e => e.textContent);
  try {
    await page.goto(base + '/');
    await page.waitForSelector('#login:not([hidden])');
    await page.fill('#key', '비밀 1234');
    await page.click('#login button');
    await page.waitForSelector('#plw:not([hidden])');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    out.title = await page.title();
    out.ver = await page.$eval('#stVer', e => e.textContent);
    out.sorts = await page.$$eval('#plSorts button', t => t.map(x => x.textContent));
    await page.click('#plSorts button[data-key="name"]');
    out.sortKept = await page.evaluate(() => localStorage.getItem('fv.plSort'));
    // several patients (Ctrl+click) → [전체 보기]
    const rows = await page.$$('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await rows[0].click();
    await rows[1].click({modifiers: ['Control']});
    out.allText = await page.$eval('#plAll', e => e.textContent);
    out.allPhotos = await page.$$eval('#ptable tbody tr.on', t => t.reduce((n, r) => n + +r.cells[7].textContent, 0));
    await page.click('#plAll');
    await page.waitForSelector('.ap-tile');
    out.tiles = await page.$$eval('.ap-tile', t => t.length);
    await page.keyboard.press('Escape');
    // the patient with the most photos
    const best = await page.$$eval('#ptable tbody tr[data-ref]:not([data-ref="none"])',
      t => t.map(r => [r.dataset.ref, +r.cells[7].textContent]).sort((a, b) => b[1] - a[1])[0]);
    await page.dblclick(`#ptable tbody tr[data-ref="${best[0]}"]`);
    await page.waitForFunction(n => document.querySelectorAll('#rows .th').length === n, best[1]);
    out.thumbs = best[1];
    out.tips = await page.$$eval('#cmdbar .tb', t => Object.fromEntries(t.map(x => [x.dataset.key, x.title])));
    out.afShown = await page.$eval('#procbar .tb[data-key="chan:af"]', e => !e.hidden);
    // 광각 비교 on the photo (explain/wide): the words of the viewer's status line, the button lit
    await page.click('#procbar .tb[data-key="wide_compare"]');
    await page.waitForFunction(() => document.querySelector('#stMsg').textContent.startsWith('광각 비교 — '));
    out.wide = [await msg(), await page.$eval('#procbar .tb[data-key="wide_compare"]', e => e.classList.contains('on'))];
    await page.click('#procbar .tb[data-key="wide_compare"]');
    out.wideOff = await page.$eval('#procbar .tb[data-key="wide_compare"]', e => e.classList.contains('on'));
    // the photo list's menu, in the viewer's order
    await (await page.$$('#rows .th'))[0].click({button: 'right'});
    out.menu = await page.$$eval('#menu > button', t => t.map(x => x.textContent));
    await page.keyboard.press('Escape');
    // a range (Shift+click), then Delete — asked once — and [↩ 삭제 되돌리기]
    await (await page.$$('#rows .th'))[0].click();
    await page.waitForTimeout(400);
    await (await page.$$('#rows .th'))[best[1] - 1].click({modifiers: ['Shift']});
    await page.waitForTimeout(400);
    out.picked = await msg();
    await (await page.$$('#rows .th'))[0].dispatchEvent('pointerdown');
    await page.keyboard.press('Delete');
    await page.waitForSelector('#undoTrash:not([hidden])');
    out.deleted = await msg();
    out.left = await page.$$eval('#rows .th', t => t.length);
    await page.click('#undoTrash');
    await page.waitForFunction(n => document.querySelectorAll('#rows .th').length === n, best[1]);
    out.undone = await msg();
    // the date book's menu
    await page.click('#books button[data-book=""]', {button: 'right'});
    out.book = await page.$$eval('#menu > button', t => t.map(x => x.textContent));
    await page.keyboard.press('Escape');
    // 작업 기록
    await page.click('#cmdbar .tb[data-key="settings"] .caret');
    await page.click('#menu button:has-text("작업 기록")');
    await page.waitForSelector('.mg-card .mg-table tbody tr');
    out.log = await page.$$eval('.mg-card .mg-table tbody tr', t => t.map(r => r.cells[1].textContent));
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


def _browser():
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        return None
    ok = subprocess.run([node, "-e", "require('playwright')"], capture_output=True, timeout=60, check=False)
    return node if ok.returncode == 0 else None


def test_the_page_manages_photos_as_the_viewer(served, tmp_path):
    """A browser: the version in the title, the patient list's sort buttons and several patients' [전체 보기],
    the toolbar's short tips, the photo menu in the viewer's order, Shift+click → Delete (asked once) → [↩ 삭제
    되돌리기], the date book's menu and 작업 기록."""
    import subprocess

    from fundusview import __version__

    node = _browser()
    if node is None:
        pytest.skip("node with playwright not installed")
    db, _, base, _ = served
    script = tmp_path / "page.js"
    script.write_text(PAGE, encoding="utf-8")
    out = subprocess.run([node, str(script), base], capture_output=True, text=True, timeout=300, cwd=str(tmp_path),
                         check=False)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert not got["errors"], got["errors"]
    assert got["title"] == f"안저 사진 뷰어 (Fundus Viewer) v{__version__}" and got["ver"] == f"v{__version__}"
    assert got["sorts"] == ["환자 ID순", "최근 방문순", "이름순"] and json.loads(got["sortKept"]) == ["name", True]
    assert got["allText"] == "전체 보기 (2명)" and got["tiles"] == got["allPhotos"] > 0
    assert got["thumbs"] >= 3
    assert got["tips"]["list"] == "환자 목록 (Ctrl+0)" and got["tips"]["input"] == "환자 입력 (Ctrl+N)"
    assert got["tips"]["explain"] == "설명 (F5)" and not got["afShown"]           # (모의 AF: when 설정 says so)
    text, lit = got["wide"]
    if lit:                                                 # (a wide-field photo)
        assert text.endswith("(다시 누르면 끝)") and "45°" in text
    else:
        assert text == "광각 비교 — 초광각으로 찍은 사진에서만 볼 수 있습니다 (이 사진은 일반 화각)"
    assert not got["wideOff"]
    assert got["menu"][:7] == ["삭제…", "수정…", "내보내기…", "DICOM 전송 (PACS)…", "다른 환자로 옮기기…", "★ 즐겨찾기",
                               "전체 선택 해제"]
    n = got["thumbs"]
    assert got["picked"].startswith(f"{n}장 골랐습니다")
    asked = (f"고른 사진 {n}장을 지울까요?\n지운 사진은 설정 ▾ → 지운 사진 (휴지통)에서 복원할 수 있습니다.\n"
             "(원본 파일과 라이브러리 사본은 지우지 않습니다)")
    assert got["dialogs"] == [asked]
    assert got["deleted"].startswith(f"{n}장을 지웠습니다") and got["left"] == 0
    assert got["undone"] == f"{n}장을 되돌렸습니다" and db.count_trash() == 0
    assert got["book"][0] == "모두 고르기" and got["book"][-1] == f"삭제 — {n}장…"
    assert got["log"][:2] == ["사진 복원", "사진 삭제"]


# -- the patient list's buttons (0.13.63) and the big windows' □ (0.13.64), as the viewer's ----------------
LIST_PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1600, height: 1000}});
  page.on('pageerror', e => out.errors.push(e.message));
  const head = () => page.$$eval('.sheet.tw .sheet-head b', t => t.map(x => x.textContent));
  const card = () => page.$$eval('.sheet.tw .tw-card', t => t.map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height), e.className]; }).pop());
  try {
    await page.goto(base + '/');
    await page.waitForSelector('#login:not([hidden])');
    await page.fill('#key', '비밀 1234');
    await page.click('#login button');
    await page.waitForSelector('#plw:not([hidden])');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    out.buttons = await page.$$eval('#plw button[data-icon]', t => t.map(x => [x.id, x.querySelector('.nm')?.textContent,
      x.getAttribute('title'), !!x.querySelector('svg.ic'), Math.round(x.querySelector('svg.ic')?.getBoundingClientRect().width || 0)]));
    out.placeholders = await page.$$eval('#fId, #fName, #fBirth', t => t.map(x => x.getAttribute('placeholder') || ''));
    out.words = await page.$eval('#plw', e => e.innerText);
    out.sortTips = await page.$$eval('#plSorts button', t => t.map(x => x.getAttribute('title') || ''));
    out.noPatient = await page.$eval('#exNone', e => e.innerText.trim());
    out.gone = await page.$$eval('#plCount, #fClear, #recent, #pl3d, #exHead', t => t.length);
    out.headInputs = await page.$$eval('#plw .sheet-head input', t => t.map(x => x.id));
    // the patient with the most photos: its exams under 검사일 ▾, the list dropping out when pressed
    const best = await page.$$eval('#ptable tbody tr[data-ref]:not([data-ref="none"])',
      t => t.map(r => [r.dataset.ref, +r.cells[7].textContent]).sort((a, b) => b[1] - a[1])[0]);
    await page.click(`#ptable tbody tr[data-ref="${best[0]}"]`);
    await page.waitForSelector('#exPick:not([hidden])');
    out.exam0 = await page.$eval('#exPick', e => e.textContent);
    out.popShut = await page.$eval('#exList', e => e.hidden);
    await page.click('#exPick');
    out.popOpen = await page.$eval('#exList', e => !e.hidden);
    out.dates = await page.$$eval('#exList tr[data-date]', t => t.map(r => r.dataset.date));
    await page.click('#exList tr[data-date]:last-child');
    out.picked = {text: await page.$eval('#exPick', e => e.textContent), shut: await page.$eval('#exList', e => e.hidden)};
    await page.click('#exPick');
    await page.click('#ptable thead th');
    out.outside = await page.$eval('#exList', e => e.hidden);
    out.shown = await page.$$eval('#plw .pl-act', t => t.filter(x => !x.hidden).map(x => x.id));
    // Ctrl+L with the patient list in front: 워크리스트 (a big window: – □ ✕ → □ here)
    await page.keyboard.press('Control+l');
    await page.waitForSelector('.sheet.tw .tw-maxbtn');
    out.worklist = await head();
    out.size0 = await card();
    await page.click('.sheet.tw .tw-maxbtn');
    out.size1 = await card();
    out.maxTip = await page.$eval('.sheet.tw .tw-maxbtn', e => e.title);
    await page.dblclick('.sheet.tw .sheet-head b');
    out.size2 = await card();
    await page.click('.sheet.tw .sheet-head .x');
    out.plStill = await page.$eval('#plw', e => !e.hidden);
    await page.click('#plOpen');                                          // (the exam picked: its photos)
    await page.waitForFunction(() => document.querySelector('#plw').hidden);
    out.plGone = true;
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


def test_the_patient_list_buttons_are_pictures_with_their_names(served, tmp_path):
    """As the viewer's 0.13.63: every button of the patient list a picture with its name under it, the balloon
    the name (and key) only, no words in the search boxes, no line of instructions, one short line when there is
    nothing to show; Ctrl+L (워크리스트) with the list in front — and 0.13.64's □ on a big window: the whole page and
    back (also a double click on its title). 0.13.75, as the viewer's: the search boxes beside the title, no count ·
    [지우기] · 최근 본 환자 · [3D], smaller pictures, and 검사일 ▾ dropping the patient's exams out of it."""
    import subprocess

    node = _browser()
    if node is None:
        pytest.skip("node with playwright not installed")
    db, _, base, _ = served
    # the patient with the most photos seen twice: one of its photos on an earlier day (검사일 ▾ has two exams)
    best = max(db.list_patients(), key=lambda p: len(db.images_for_patient(p["id"])))
    db.update_image(db.images_for_patient(best["id"])[-1]["id"], exam_date="2025-01-02")
    script = tmp_path / "list.js"
    script.write_text(LIST_PAGE, encoding="utf-8")
    out = subprocess.run([node, str(script), base], capture_output=True, text=True, timeout=300, cwd=str(tmp_path),
                         check=False)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert not got["errors"], got["errors"]
    want = [("plInput", "환자 입력", "환자 입력 (Ctrl+N)"), ("plWorklist", "워크리스트", "워크리스트 (Ctrl+L)"),
            ("plEdit", "정보 수정", "정보 수정"), ("plMerge", "환자 합치기", "환자 합치기"), ("plDelete", "환자 삭제", "환자 삭제"),
            ("plImport", "사진 가져오기", "사진 가져오기"), ("plAll", "전체 보기", "전체 보기"),
            ("plOpen", "사진 보기", "사진 보기"), ("plClose", "닫기", "닫기 (Esc)")]
    assert [tuple(x[:3]) for x in got["buttons"]] == want
    for bid, _n, _t, svg, px in got["buttons"]:
        assert svg, bid
        if bid not in ("plEdit", "plMerge", "plDelete"):                # (hidden until a patient is chosen)
            assert 20 <= px <= 24, (bid, px)                             # (0.13.75: smaller)
    assert got["placeholders"] == ["", "", ""] and got["sortTips"] == ["", "", ""]
    for hint in ("일부만", "초성 (예", "예: 1958", "한 번 누르기", "Esc: 닫기"):
        assert hint not in got["words"], hint
    assert got["noPatient"] == "환자를 선택하세요"
    assert got["gone"] == 0 and got["headInputs"] == ["fId", "fName", "fBirth"]
    assert got["exam0"].startswith(got["dates"][0]) and " · 최근" in got["exam0"] and got["popShut"]
    assert got["popOpen"] and len(got["dates"]) >= 2 and got["dates"] == sorted(got["dates"], reverse=True)
    assert got["picked"]["text"].startswith(got["dates"][-1]) and got["picked"]["shut"] and got["outside"]
    assert got["shown"] == [b[0] for b in want]                          # (a patient chosen: all of them)
    assert got["worklist"][-1] == "워크리스트" and got["plStill"]
    assert got["size0"][:2] == [1400, 900] and got["size1"][:2] == [1600, 1000] and got["size2"] == got["size0"]
    assert got["maxTip"] == "원래 크기"
    assert got["plGone"]
