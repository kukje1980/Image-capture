"""The viewer in a web browser (share.py serves ``fundusview/web``; webapi.py answers it): the page asks
the server for a photo as the viewer shows it, for its numbers (길이 · 핀 위치), and makes the viewer's
edits (정보 수정 · 환자 정보 · 핀 · 황반/유두 지정 · 사진 가져오기) — all with the viewer's own code."""
import io
import json
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from fundusview import imaging, share, webapi
from fundusview.config import Settings
from fundusview.db import Database
from fundusview.importer import Importer

WEB = Path(webapi.__file__).with_name("web")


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


def _color_photo(db):
    for p in db.list_patients():
        for r in db.images_for_patient(p["id"]):
            if r["modality"] == "color" and r["laterality"] in ("OD", "OS") and r["circle_r"]:
                return r
    raise AssertionError("no colour photo with an image circle")


def _decode(jpeg: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB")).astype(int)


# -- the photo as the viewer shows it ----------------------------------------------------------
def test_the_tone_table_is_the_viewers():
    src = np.tile(np.arange(256, dtype=np.uint8), (2, 1))
    src = np.stack([src] * 3, axis=-1)
    for b, c, g, inv, lo, hi in [(0, 1, 1, False, 0, 255), (0.2, 1.4, 0.6, False, 0, 255),
                                 (-0.3, 0.5, 2.5, True, 0, 255), (0, 1, 1, False, 31.5, 212.25)]:
        table = webapi.tone_table(b, c, g, inv, lo, hi)
        want = imaging.tone(src, brightness=b, contrast=c, gamma=g, invert=inv, levels=(lo, hi))[0, :, 0]
        assert table == want.tolist()


def test_the_pages_tone_table_is_the_same_table():
    """util.js draws 감마 · 대비 · 밝기 · 네거티브 · 레벨 with its own copy of the table: the same numbers."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    cases = [(0, 1, 1, False, 0, 255), (0.2, 1.4, 0.6, False, 0, 255), (-0.5, 3, 0.2, True, 0, 255),
             (0.5, 0.1, 4, False, 0, 255), (0, 1, 1.37, False, 12.4, 230.9), (0.115, 1.85, 0.45, True, 40, 41)]
    script = ("import {toneTable} from %s; const cases = %s; "
              "console.log(JSON.stringify(cases.map(c => Array.from(toneTable(...c)))));"
              % (json.dumps((WEB / "util.js").as_uri()), json.dumps(cases)))
    out = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    for case, got in zip(cases, json.loads(out.stdout)):
        assert got == webapi.tone_table(*case), case


def test_a_photo_is_rendered_with_the_viewers_processing(library):
    db, web, _, _ = library
    row = _color_photo(db)
    rgb = web.load(row)
    jpeg, size, levels = web.render(row["id"], "green", ["sharpen", "enhance"])
    assert size == (rgb.shape[1], rgb.shape[0])
    want = imaging.channel_image(imaging.apply_ops(rgb, ("sharpen", "enhance")), "green")
    got = _decode(jpeg)
    assert got.shape == want.shape and np.abs(got - want).mean() < 2.5          # (as a JPEG)
    assert len(levels["hist"]) == 3 and len(levels["hist"][0]) == 256 and 0 <= levels["auto"][0] < levels["auto"][1]
    small, size2, _ = web.render(row["id"], "rgb", [], 128)
    assert size2 == size and max(_decode(small).shape[:2]) <= 128                # smaller to send, measured as it is
    assert web.render(row["id"], "rgb", [], 128)[0] is small                    # kept for the next request
    # what is not a channel or a step is not done
    plain, _, _ = web.render(row["id"], "nonsense", ["rm -rf", "sharpen_light"])
    assert np.abs(_decode(plain) - imaging.apply_ops(rgb, ("sharpen_light",))).mean() < 2.5
    with pytest.raises(LookupError):
        web.render(999999)


def test_the_photo_described_its_marks_and_measurements(library):
    db, web, _, _ = library
    row = _color_photo(db)
    info, _ = web.photo(row["id"])
    assert info["id"] == row["id"] and info["laterality"] == row["laterality"]
    assert info["patient"]["patient_id"] and info["width"] and info["measurable"]
    assert info["disc"] and info["circle"] and info["info"].startswith(webapi.EYE_TEXT[row["laterality"]])
    x0, y0 = info["disc"]
    text = web.measure(row["id"], "length", [[x0, y0], [x0 + 100, y0]])["text"]
    assert "px" in text and "°" in text and "mm" in text                      # px · retina angle · mm, as the viewer
    assert web.measure(row["id"], "angle", [[0, 0], [10, 0], [10, 10]])["text"] == "각도 90.0°"
    assert web.measure(row["id"], "area", [[0, 0], [10, 0], [10, 10], [0, 10]])["area"] == 100
    for bad in (("length", [[0, 0]]), ("angle", [[0, 0], [1, "x"], [2, 2]]), ("volume", [[0, 0]]),
                ("length", [[0, 0], [float("nan"), 1]])):
        with pytest.raises(ValueError):
            web.measure(row["id"], *bad)


def test_pins_are_kept_with_the_photo_as_the_viewer_keeps_them(library):
    from fundusview import pins

    db, web, _, _ = library
    row = _color_photo(db)
    x0, y0 = web.photo(row["id"])[0]["disc"]
    info = web.set_pins(row["id"], [{"x": x0 + 60, "y": y0 - 40, "note": "출혈"}, {"x": x0 - 30, "y": y0}])
    assert [p["note"] for p in info["pins"]] == ["출혈", ""]
    assert "시" in info["pins"][0]["short"] and "유두" in info["pins"][0]["long"]
    kept = pins.from_meta(json.loads(db.get_image(row["id"])["meta_json"]))      # what the viewer reads
    assert [(round(p.x), round(p.y), p.note) for p in kept] == [(round(x0 + 60), round(y0 - 40), "출혈"),
                                                               (round(x0 - 30), round(y0), "")]
    many = [{"x": i, "y": i, "note": "가" * 200} for i in range(100)] + [{"x": "x"}, None, {"y": 3}]
    info = web.set_pins(row["id"], many)
    assert len(info["pins"]) == pins.MAX_PINS and len(info["pins"][0]["note"]) == pins.NOTE_MAX
    assert web.set_pins(row["id"], [])["pins"] == []


def test_the_disc_and_macula_set_by_hand_and_found_again(library):
    db, web, _, _ = library
    row = _color_photo(db)
    info, _ = web.photo(row["id"])
    disc, fovea = info["disc"], info["fovea"]
    moved = web.mark(row["id"], "fovea", [fovea[0] + 9, fovea[1] - 5])
    assert moved["fovea"] == pytest.approx([fovea[0] + 9, fovea[1] - 5]) and moved["fovea_manual"]
    moved = web.mark(row["id"], "disc", [disc[0] + 4, disc[1]])
    assert moved["disc"] == pytest.approx([disc[0] + 4, disc[1]]) and moved["disc_manual"]
    again = web.mark(row["id"], "redetect")
    assert not again["disc_manual"] and not again["fovea_manual"]
    assert again["disc"] == pytest.approx(disc, abs=3)
    for what, point in (("disc", None), ("fovea", ["a", 1]), ("nothing", [1, 1])):
        with pytest.raises(ValueError):
            web.mark(row["id"], what, point)


# -- patients, exams and edits -----------------------------------------------------------------
def test_the_patient_list_and_the_exams(library):
    db, web, _, _ = library
    lst = web.patients()
    assert {r["id"] for r in lst["patients"]} == {r["id"] for r in db.list_patients()}
    assert lst["unassigned"]["n_images"] == db.count_unassigned() and "examined" not in lst
    some = web.patients("1900-01-01", "2999-12-31")
    assert set(some["examined"]) == db.patients_examined("1900-01-01", "2999-12-31")
    json.dumps(some)                                                            # (the page gets it as JSON)
    p = max(db.list_patients(), key=lambda r: r["n_exams"])
    exams = web.exams(p["id"])
    assert [x["date"] for x in exams] == sorted((x["date"] for x in exams), reverse=True)
    assert sum(len(x["photos"]) for x in exams) == len(db.images_for_patient(p["id"]))
    shown = 0
    for pt in db.list_patients():                          # the photo each eye opens with: of that exam, that eye
        for x in web.exams(pt["id"]):
            for eye in ("OD", "OS"):
                pick = x[eye.lower()]
                if pick is not None:
                    shown += 1
                    assert eye in x["eyes"] and {t["id"]: t["laterality"] for t in x["photos"]}[pick] == eye
    assert shown
    assert sum(len(x["photos"]) for x in web.exams(None)) == db.count_unassigned()


def test_info_edits_with_the_viewers_rules(library):
    from fundusview import edits

    db, web, _, _ = library
    row = _color_photo(db)
    other = next(p for p in db.list_patients() if p["id"] != row["patient_ref"])
    with pytest.raises(edits.EditError) as e:
        web.edit_image(row["id"], {"patient_id": other["patient_id"], "exam_date": "2026-13-45"})
    assert "검사일" in str(e.value)
    eye = "OS" if row["laterality"] == "OD" else "OD"                        # (the other eye: a change)
    out = web.edit_image(row["id"], {"patient_id": other["patient_id"], "laterality": eye, "note": "재촬영"})
    assert out["patient_ref"] == other["id"] and out["photo"]["laterality"] == eye
    assert out["photo"]["note"] == "재촬영" and out["photo"]["sources"]["laterality"] == "직접 입력"
    out = web.edit_image(row["id"], {"patient_id": ""})                       # 미분류
    assert out["patient_ref"] is None and db.get_image(row["id"])["patient_ref"] is None

    a, b = db.list_patients()[:2]
    clash = web.edit_patient(a["id"], {"patient_id": b["patient_id"], "name": a["name"]})
    assert clash == {"conflict": {"id": b["id"], "patient_id": b["patient_id"], "name": b["name"]}}
    assert db.get_patient(a["id"]) is not None                                # nothing changed yet
    n = len(db.images_for_patient(a["id"])) + len(db.images_for_patient(b["id"]))
    merged = web.edit_patient(a["id"], {"patient_id": b["patient_id"], "name": a["name"], "merge": True})
    assert merged["merged_into"] == b["id"] and db.get_patient(a["id"]) is None
    assert len(db.images_for_patient(b["id"])) == n
    assert web.edit_patient(b["id"], {"patient_id": b["patient_id"], "name": "새 이름", "birth_date": "19600304"}) \
        == {"merged_into": None}
    assert db.get_patient(b["id"])["birth_date"] == "1960-03-04"
    with pytest.raises(edits.EditError):
        web.edit_patient(b["id"], {"patient_id": " "})


def test_photos_uploaded_from_the_browser_are_read_then_imported(library, tmp_path):
    db, web, _, _ = library
    rgb = np.zeros((90, 120, 3), np.uint8)
    rgb[30:60, 40:80] = (180, 60, 30)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, "JPEG")
    # a folder picked in the browser: its names are read as the import reads a watched folder's
    item = web.upload("77001_홍길동/20260401_OD.jpg", buf.getvalue())
    assert item["status"] == "new" and item["meta"]["patient_id"] == "77001" and item["meta"]["name"] == "홍길동"
    assert item["meta"]["exam_date"] == "2026-04-01" and item["meta"]["laterality"] == "OD"
    done = web.import_upload(item["token"], None)
    assert done["status"] == "imported" and db.get_patient(done["patient_ref"])["patient_id"] == "77001"
    with pytest.raises(LookupError):                                          # once only
        web.import_upload(item["token"], None)
    # a loose photo: given to a patient in the browser
    rgb[5:15, 5:15] = (10, 200, 10)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, "PNG")
    item = web.upload("../../loose.png", buf.getvalue())
    assert item["status"] == "new" and item["name"] == "loose.png"            # (no way out of its folder)
    done = web.import_upload(item["token"], {"patient_id": "77002", "name": "김철수", "birth_date": "19700102"})
    p = db.find_patient("77002")
    assert done["status"] == "imported" and p["name"] == "김철수" and p["birth_date"] == "1970-01-02"
    # the same photo again, nothing that is a photo, a photo dropped
    again = web.upload("again.png", buf.getvalue())
    assert again["status"] == "duplicate" and again["image_id"] == done["image_id"]
    web.drop_upload(again["token"])
    assert web.upload("x.jpg", b"")["status"] == "error"
    assert web.upload("notes.txt", b"hello")["status"] == "error"
    assert web.upload("broken.jpg", b"\xff\xd8 not really")["status"] == "error"
    assert not [p for p in (share.config_dir() / "uploads").glob("*")]       # nothing is left behind


# -- over the network ----------------------------------------------------------------------------
@pytest.fixture
def served(library):
    db, web, settings, importer = library
    changes = []
    server = share.ShareServer(db, settings, importer, port=0, on_change=lambda: changes.append(1))
    server.start()
    base = f"http://127.0.0.1:{server.port}"
    req = urllib.request.Request(base + "/api/login", json.dumps({"key": "비밀 1234"}).encode(), method="POST")
    cookie = urllib.request.urlopen(req).headers["Set-Cookie"].split(";")[0]
    yield db, server, base, {"Cookie": cookie}, changes
    server.stop()


def _get(url, head=None):
    return urllib.request.urlopen(urllib.request.Request(url, headers=head or {}), timeout=60)


def _post(url, body, head=None):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, data, head or {}, method="POST"),
                                             timeout=60).read())


def test_the_page_goes_into_the_built_program():
    spec = (Path(__file__).parents[1] / "fundus_viewer.spec").read_text(encoding="utf-8")
    assert '("fundusview/web", "fundusview/web")' in spec
    assert 'collect_submodules("fundusview.webtools")' in spec    # imported by name, so not seen by the analysis
    assert {"index.html", "app.js", "view.js", "util.js", "app.css"} <= {f.name for f in WEB.iterdir()}


def test_the_page_and_only_its_files_are_served(served):
    _, _, base, _, _ = served
    page = _get(base + "/").read().decode("utf-8")
    assert '<script type="module" src="/web/app.js">' in page
    for name in ("app.js", "view.js", "util.js", "app.css"):
        r = _get(f"{base}/web/{name}")
        assert r.read() == (WEB / name).read_bytes() and r.headers["Content-Type"].startswith(("text/javascript", "text/css"))
    for bad in ("/web/../share.py", "/web/%2e%2e/share.py", "/web/app.py", "/web/.hidden.js", "/web/sub/app.js",
                "/share.py", "/fundus.db"):
        with pytest.raises(urllib.error.HTTPError) as he:
            _get(base + bad)
        assert he.value.code == 404, bad


def test_the_page_asks_with_the_password_only(served):
    db, _, base, head, _ = served
    row = _color_photo(db)
    for path in (f"/api/photo/{row['id']}", f"/api/render/{row['id']}", "/api/patients", "/api/exams/none"):
        with pytest.raises(urllib.error.HTTPError) as he:
            _get(base + path)
        assert he.value.code == 401, path
    with pytest.raises(urllib.error.HTTPError) as he:
        _post(f"{base}/api/photo/{row['id']}/pins", {"pins": []})
    assert he.value.code == 401
    # 나가기: the browser is told to forget the password
    r = urllib.request.urlopen(urllib.request.Request(base + "/api/logout", b"", head, method="POST"))
    assert "Max-Age=0" in r.headers["Set-Cookie"] and r.headers["Set-Cookie"].startswith("fvtoken=;")


def test_the_page_reads_and_edits_through_the_server(served):
    db, _, base, head, changes = served
    row = _color_photo(db)
    info = json.loads(_get(f"{base}/api/photo/{row['id']}", head).read())
    assert info["id"] == row["id"] and info["disc"]
    r = _get(f"{base}/api/render/{row['id']}?ch=redfree&ops=sharpen,enhance&max=256", head)
    assert r.headers["Content-Type"] == "image/jpeg"
    assert r.headers["X-Source-Size"] == f"{row['width']},{row['height']}"
    assert max(Image.open(io.BytesIO(r.read())).size) <= 256
    levels = json.loads(_get(f"{base}/api/levels/{row['id']}?ch=redfree&ops=sharpen,enhance&max=256", head).read())
    assert len(levels["hist"]) == 3 and len(levels["auto"]) == 2
    lst = json.loads(_get(f"{base}/api/patients?start=1900-01-01&end=2999-12-31", head).read())
    assert len(lst["patients"]) == db.count_patients() and "examined" in lst
    assert json.loads(_get(f"{base}/api/exams/{row['patient_ref']}", head).read())[0]["photos"]

    before = db.revision()
    x, y = info["disc"]
    got = _post(f"{base}/api/photo/{row['id']}/pins", {"pins": [{"x": x + 50, "y": y, "note": "드루젠"}]}, head)
    assert got["result"]["pins"][0]["note"] == "드루젠" and got["rev"] != got["before"] and changes
    assert db.revision() > before
    text = _post(f"{base}/api/photo/{row['id']}/measure", {"kind": "length", "points": [[x, y], [x + 80, y]]}, head)
    assert "mm" in text["result"]["text"]
    with pytest.raises(urllib.error.HTTPError) as he:                       # a value to correct: said in words
        _post(f"{base}/api/photo/{row['id']}/edit", {"exam_date": "어제"}, head)
    assert he.value.code == 400
    err = json.loads(he.value.read())
    assert err["user"] and "YYYY-MM-DD" in err["error"]
    edited = _post(f"{base}/api/photo/{row['id']}/edit", {"note": "웹에서"}, head)["result"]
    assert edited["photo"]["note"] == "웹에서" and db.get_image(row["id"])["note"] == "웹에서"
    a, b = db.list_patients()[:2]
    clash = _post(f"{base}/api/patient/{a['id']}/edit", {"patient_id": b["patient_id"]}, head)["result"]
    assert clash["conflict"]["id"] == b["id"] and db.get_patient(a["id"]) is not None
    for bad in (f"/api/photo/{row['id']}/delete", "/api/photo/x/pins", "/api/patient/1/merge"):
        with pytest.raises(urllib.error.HTTPError) as he:
            _post(base + bad, {}, head)
        assert he.value.code == 404, bad
    with pytest.raises(urllib.error.HTTPError) as he:
        _get(f"{base}/api/render/999999", head)
    assert he.value.code == 404


def test_a_photo_uploaded_and_imported_from_the_page(served):
    db, _, base, head, _ = served
    rgb = np.zeros((90, 120, 3), np.uint8)
    rgb[30:60, 40:80] = (120, 160, 30)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, "JPEG")
    up = _post(f"{base}/api/upload?name=" + urllib.request.quote("88001_이영희/20260501_OS.jpg"), buf.getvalue(), head)
    item = up["result"]
    assert item["status"] == "new" and item["meta"]["patient_id"] == "88001" and item["meta"]["laterality"] == "OS"
    done = _post(f"{base}/api/upload/{item['token']}/import", {"assign": {"patient_id": "88002", "name": "이영희"}},
                 head)["result"]
    assert done["status"] == "imported" and db.find_patient("88002") is not None      # as confirmed in the browser
    assert db.find_patient("88001") is None
    with pytest.raises(urllib.error.HTTPError) as he:
        _post(f"{base}/api/upload/{'0' * 32}/import", {}, head)
    assert he.value.code == 404


# -- the page in a browser -----------------------------------------------------------------------
def _browser():
    node = shutil.which("node")
    if node is None:
        return None
    ok = subprocess.run([node, "-e", "require('playwright')"], capture_output=True, timeout=60)
    return node if ok.returncode == 0 else None


SMOKE = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1280, height: 860}});
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(base + '/');
    await page.waitForSelector('#login:not([hidden])');
    await page.fill('#key', '비밀 1234');
    await page.click('#login button');
    await page.waitForSelector('#plw:not([hidden])');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    out.rows = await page.$$eval('#ptable tbody tr', t => t.length);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    out.cells = await page.$$eval('#simple .cell', c => c.length);
    out.patient = await page.$eval('#stPatient', e => e.innerText);
    await page.keyboard.press('Control+5');
    await page.waitForSelector('#detail:not([hidden])');
    await page.click('[data-key="chan:redfree"]');
    await page.click('[data-key="tool:pin"]');
    const box = await (await page.$('#detailMain canvas')).boundingBox();
    await page.waitForTimeout(800);
    await page.mouse.click(box.x + box.width * 0.55, box.y + box.height * 0.4);
    await page.waitForFunction(() => document.querySelector('#stMsg').innerText.startsWith('핀을 꽂았습니다'));
    out.pin = await page.$eval('#stMsg', e => e.innerText);
    await page.click('[data-key="tool:length"]');
    await page.mouse.move(box.x + box.width * 0.3, box.y + box.height * 0.5);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.5, {steps: 4});
    await page.mouse.up();
    await page.waitForFunction(() => document.querySelector('#stMsg').innerText.includes('px'));
    out.length = await page.$eval('#stMsg', e => e.innerText);
    out.lit = await page.$$eval('#procbar .tb.on', t => t.map(x => x.dataset.key));
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


def test_the_page_works_in_a_browser(served, tmp_path):
    """A browser logs in, opens a patient (Simple: OD | OS), goes to Detail, filters the photo, puts a pin
    and measures a length — the numbers coming from the server."""
    node = _browser()
    if node is None:
        pytest.skip("node with playwright not installed")
    db, _, base, _, _ = served
    script = tmp_path / "smoke.js"
    script.write_text(SMOKE, encoding="utf-8")
    out = subprocess.run([node, str(script), base], capture_output=True, text=True, timeout=240,
                         cwd=str(tmp_path))
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert not got["errors"], got["errors"]
    assert got["rows"] >= 2 and got["cells"] in (1, 2)
    assert "유두에서" in got["pin"] and "mm" in got["length"]
    assert set(got["lit"]) >= {"chan:redfree", "tool:length"}
    pinned = [r for p in db.list_patients() for r in db.images_for_patient(p["id"]) if '"pins"' in (r["meta_json"] or "")]
    assert len(pinned) == 1


LET_GO = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1280, height: 860}});
  page.on('pageerror', e => out.errors.push(e.message));
  const look = () => page.evaluate(() => ({
    cells: document.querySelectorAll('#simple .cell').length,
    picks: [...document.querySelectorAll('#rows .th.pick')].map(t => +t.dataset.id),
    cur: document.querySelectorAll('#rows .th.cur').length,
    empty: document.querySelector('#empty').hidden ? null : document.querySelector('#empty').innerText,
    msg: document.querySelector('#stMsg').innerText}));
  const click = async id => { await page.click(`#rows .th[data-id="${id}"]`); await page.waitForTimeout(450); };
  try {
    await page.goto(base + '/');
    await page.waitForSelector('#login:not([hidden])');
    await page.fill('#key', '비밀 1234');
    await page.click('#login button');
    await page.waitForSelector('#plw:not([hidden])');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    out.opened = await look();
    for (const id of out.opened.picks) await click(id);      // the newest OD | OS clicked away, one by one
    out.none = await look();
    const first = +(await page.$eval('#rows .th', t => t.dataset.id));
    await click(first);
    out.one = await look();
    await click(first);                                       // the one photo picked, clicked again
    out.again = await look();
    await page.keyboard.press('Control+1');                   // [Simple]: the newest OD | OS
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    out.simple = await look();
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


def test_the_last_photo_picked_clicked_again_leaves_nothing_picked_in_a_browser(served, tmp_path):
    """As the viewer's 0.13.69: on Simple the last photo picked clicked again lets it go — nothing picked, nothing
    selected, an empty page saying what to do (before, the newest OD | OS came back, numbered, at once); a click
    puts a photo up again and [Simple] the newest OD | OS."""
    node = _browser()
    if node is None:
        pytest.skip("node with playwright not installed")
    script = tmp_path / "let_go.js"
    script.write_text(LET_GO, encoding="utf-8")
    out = subprocess.run([node, str(script), served[2]], capture_output=True, text=True, timeout=240,
                         cwd=str(tmp_path))
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert not got["errors"], got["errors"]
    opened = got["opened"]
    assert opened["picks"] and opened["cells"] == len(opened["picks"]) and opened["empty"] is None
    for blank in (got["none"], got["again"]):
        assert blank["cells"] == 0 and blank["picks"] == [] and blank["cur"] == 0
        assert blank["empty"].startswith("아래 사진 목록에서 사진을 클릭하면 여기에 나옵니다")
        assert blank["msg"].startswith("선택을 모두 해제했습니다")
    one = got["one"]
    assert one["cells"] == 1 and len(one["picks"]) == 1 and one["cur"] == 1 and one["empty"] is None
    simple = got["simple"]
    assert simple["picks"] == opened["picks"] and simple["cells"] == len(opened["picks"]) and simple["empty"] is None


QUICK = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], simple: [], grid: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1280, height: 860}});
  page.setDefaultTimeout(20000);
  page.on('pageerror', e => out.errors.push(e.message));
  // (the page's own state, to begin each round with nothing selected)
  await page.route('**/app.js*', async r => {
    const f = await r.fetch();
    await r.fulfill({response: f, body: await f.text() + '\n;window.T = {S, render};'});
  });
  try {
    await page.goto(base + '/');
    await page.waitForSelector('#login:not([hidden])');
    await page.fill('#key', '비밀 1234');
    await page.click('#login button');
    await page.waitForSelector('#plw:not([hidden])');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    out.ids = (await page.$$eval('#rows .th', t => t.map(x => +x.dataset.id))).slice(0, 2);
    for (const [mode, sel] of [['simple', '#rows .th'], ['grid', '.gcell']])
      for (const [gap, hold] of [[60, 60], [170, 120]]) {       // (170 + 120: the button down as the first click's wait ends)
        await page.evaluate(m => { const {S, render} = window.T; Object.assign(S, {picks: [], defaultPicks: [], current: null, mode: m}); render(); }, mode);
        await page.waitForTimeout(500);
        const at = [];
        for (const id of out.ids) { const r = await (await page.$(`${sel}[data-id="${id}"]`)).boundingBox(); at.push([r.x + r.width / 2, r.y + r.height / 2]); }
        await page.mouse.click(...at[0]);
        await page.waitForTimeout(gap);
        await page.mouse.move(...at[1]);
        await page.mouse.down();
        await page.waitForTimeout(hold);
        await page.mouse.up();
        await page.waitForTimeout(450);
        out[mode].push(await page.evaluate(() => [...window.T.S.picks]));
      }
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


def test_two_photos_clicked_quickly_are_both_picked_in_a_browser(served, tmp_path):
    """0.13.94: a click on the photo list · 16장 보기 waits a moment (it may be a double click). A click on another
    photo meanwhile took the first one back, and one whose button was down as the wait ended was lost."""
    node = _browser()
    if node is None:
        pytest.skip("node with playwright not installed")
    script = tmp_path / "quick.js"
    script.write_text(QUICK, encoding="utf-8")
    out = subprocess.run([node, str(script), served[2]], capture_output=True, text=True, timeout=240,
                         cwd=str(tmp_path))
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert not got["errors"], got["errors"]
    assert len(got["ids"]) == 2
    assert got["simple"] == [got["ids"]] * 2 and got["grid"] == [got["ids"]] * 2


CLICKS = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1280, height: 860}});
  page.setDefaultTimeout(20000);
  page.on('pageerror', e => out.errors.push(e.message));
  await page.route('**/app.js*', async r => {
    const f = await r.fetch();
    await r.fulfill({response: f, body: await f.text() + '\n;window.T = {S, PL, render, loadPatients, openPatient, dv: () => detailView};'});
  });
  const quick = async (x, y, n = 2) => {                       // (n clicks, as a mouse makes them: the 2nd a double click)
    await page.mouse.move(x, y);
    for (let k = 1; k <= n; k++) { await page.mouse.down({clickCount: k}); await page.mouse.up({clickCount: k}); await page.waitForTimeout(60); }
    await page.waitForTimeout(500);
  };
  const mid = async s => { const r = await (await page.$(s)).boundingBox(); return [r.x + r.width / 2, r.y + r.height / 2]; };
  const show = async o => { await page.evaluate(o => { Object.assign(window.T.S, {defaultPicks: [], split: 0, tool: 'pan'}, o); return window.T.render(); }, o); await page.waitForTimeout(500); };
  try {
    await page.goto(base + '/');
    await page.waitForSelector('#login:not([hidden])');
    await page.fill('#key', '비밀 1234');
    await page.click('#login button');
    await page.waitForSelector('#plw:not([hidden])');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    const row = '#ptable tbody tr[data-ref]:not([data-ref="none"])';
    // the list drawn anew by a change elsewhere while the button is down on a patient · on a photo
    out.ref = +(await page.getAttribute(row, 'data-ref'));
    await page.evaluate(() => { window.T.PL.sel = null; });
    await page.mouse.move(...await mid(row));
    await page.mouse.down();
    await page.evaluate(() => { window.T.loadPatients(); });
    await page.waitForTimeout(400);
    await page.mouse.up();
    await page.waitForTimeout(200);
    out.sel = await page.evaluate(() => window.T.PL.sel);
    await page.dblclick(row);
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    const ids = out.ids = await page.$$eval('#rows .th', t => t.map(x => +x.dataset.id));
    await show({mode: 'simple', picks: [ids[0]], current: ids[0]});
    await page.mouse.move(...await mid(`#rows .th[data-id="${ids[1]}"]`));
    await page.mouse.down();
    await page.evaluate(() => { window.T.openPatient(window.T.S.ref, {keep: true}); });
    await page.waitForTimeout(400);
    await page.mouse.up();
    await page.waitForTimeout(700);
    out.picks = await page.evaluate(() => [...window.T.S.picks]);
    // ✕ clicked twice: the cell goes, and the second click is no double click on the photo that took its place
    await show({mode: 'simple', picks: ids.slice(0, 2), current: ids[0]});
    await page.hover('#simple .cell');
    await quick(...await mid('#simple .cell .x'));
    out.x = await page.evaluate(() => [window.T.S.mode, window.T.S.picks.length]);
    // ▶ clicked quickly past the last photo (2 · 4 clicks); a double click there afterwards leaves Detail
    out.nav = [];
    for (const n of [2, 4]) {
      await show({mode: 'detail', picks: [ids[0]], current: ids[0]});
      for (let k = 0; k < 12; k++) {                            // (to the last photo but one)
        const last = await page.evaluate(() => { const v = window.T.dv(); v.navR.click(); return new Promise(r => setTimeout(() => r(!v.navR.classList.contains('show')), 150)); });
        if (last) break;
      }
      await page.evaluate(() => { window.T.dv().navL.click(); });
      await page.waitForTimeout(400);
      const at = await page.evaluate(() => { const v = window.T.dv(), r = v.navR.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, v.navR.classList.contains('show')]; });
      await quick(at[0], at[1], n);
      out.nav.push([at[2], await page.evaluate(() => [window.T.S.mode, window.T.dv().navR.classList.contains('show')])]);
      if (n === 4) { await page.waitForTimeout(600); await quick(at[0], at[1]); out.nav.push(await page.evaluate(() => window.T.S.mode)); }
    }
    // two pins put in before the first is saved · a double click by habit: one pin
    await page.route('**/pins', async r => { await new Promise(f => setTimeout(f, 300)); await r.continue(); });
    await show({mode: 'detail', picks: [ids[0]], current: ids[0], tool: 'pin'});
    const c = await page.evaluate(() => { const r = window.T.dv().canvas.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
    const pins = () => page.evaluate(() => window.T.dv().info.pins.length);
    out.pins = [await pins()];
    await page.mouse.click(c[0] - 60, c[1]);
    await page.waitForTimeout(100);
    await page.mouse.click(c[0] + 60, c[1]);
    await page.waitForTimeout(1200);
    out.pins.push(await pins());
    await quick(c[0], c[1] + 90);
    await page.waitForTimeout(700);
    out.pins.push(await pins());
    await page.mouse.click(c[0], c[1] + 90);                     // (clicked again: out)
    await page.waitForTimeout(800);
    out.pins.push(await pins());
    // a change elsewhere lets go of what is known of the photo: a pin put in just then keeps the others
    await page.evaluate(() => { window.T.S.infos.clear(); });
    await page.mouse.click(c[0], c[1] - 90);
    await page.waitForTimeout(1200);
    out.pins.push(await pins());
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


def test_no_click_is_lost_or_taken_for_a_double_click_in_a_browser(served, tmp_path):
    """0.13.95: a list drawn anew by a change elsewhere while the button was down on it lost the click; ▶ up to the
    last photo and ✕ clicked quickly left the page (the next click came down on the photo, a double click); a pin
    put in before the one before was saved took that one away."""
    node = _browser()
    if node is None:
        pytest.skip("node with playwright not installed")
    script = tmp_path / "clicks.js"
    script.write_text(CLICKS, encoding="utf-8")
    out = subprocess.run([node, str(script), served[2]], capture_output=True, text=True, timeout=240,
                         cwd=str(tmp_path))
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert not got["errors"], got["errors"]
    assert got["sel"] == got["ref"] and got["picks"] == got["ids"][:2]
    assert got["x"] == ["simple", 1]
    assert got["nav"] == [[True, ["detail", False]]] * 2 + ["simple"]
    n = got["pins"][0]
    assert got["pins"] == [n, n + 2, n + 3, n + 2, n + 3]


DETAIL_LET_GO = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1280, height: 860}});
  page.on('pageerror', e => out.errors.push(e.message));
  const look = () => page.evaluate(() => ({
    detail: !document.querySelector('#detail').hidden,
    simple: document.querySelectorAll('#simple .cell').length,
    picks: [...document.querySelectorAll('#rows .th.pick')].map(t => +t.dataset.id),
    cur: [...document.querySelectorAll('#rows .th.cur')].map(t => +t.dataset.id),
    empty: document.querySelector('#empty').hidden ? null : document.querySelector('#empty').innerText,
    msg: document.querySelector('#stMsg').innerText}));
  const th = id => `#rows .th[data-id="${id}"]`;
  const click = async id => { await page.click(th(id)); await page.waitForTimeout(450); };
  try {
    await page.goto(base + '/');
    await page.waitForSelector('#login:not([hidden])');
    await page.fill('#key', '비밀 1234');
    await page.click('#login button');
    await page.waitForSelector('#plw:not([hidden])');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    out.opened = await look();
    out.ids = await page.$$eval('#rows .th', t => t.map(x => +x.dataset.id));
    const [a, c] = out.opened.picks;
    await page.dblclick(th(a));                                // Detail: the photo, selected as it was
    await page.waitForTimeout(450);
    out.large = await look();
    await click(a);                                            // the photo shown clicked again: it lets go
    out.letGo = await look();
    await click(c);                                            // … the last one: nothing selected, Detail empty
    out.none = await look();
    await click(out.ids[0]);                                   // a click on empty Detail: that photo, selected
    out.one = await look();
    await page.keyboard.press('ArrowRight');                   // ▶: the next photo takes its place (its number)
    await page.waitForTimeout(450);
    out.next = await look();
    // the mouse on a photo of the list: its frame only — nothing grows, nothing is loaded large (0.13.81)
    const size = id => page.$eval(th(id) + ' img', i => { const r = i.getBoundingClientRect(); return [r.width, r.height]; });
    const before = await size(out.ids[0]);
    await page.hover(th(out.ids[0]));
    await page.waitForTimeout(200);
    out.hover = {same: JSON.stringify(before) === JSON.stringify(await size(out.ids[0])),
                 grown: await page.$$eval('.dock, .dock-th', d => d.length),
                 frame: await page.$eval(th(out.ids[0]) + ' .ph', e => getComputedStyle(e).boxShadow)};
    await page.click(th(out.ids[0]), {button: 'right'});       // a photo not selected: 삭제 asks which (0.13.89)
    out.del = await page.$eval('#menu', m => m.innerText.split('\n')[0]);
    await page.click('#menu >> text=삭제…');
    await page.waitForSelector('#dlgChoice[open]');
    out.scope = await page.$$eval('#dlgChoice [data-buttons] button', b => b.map(x => x.innerText));
    await page.keyboard.press('Escape');                       // (nothing deleted)
    await page.waitForTimeout(200);
    out.kept = await page.$$eval('#rows .th', t => t.length);
    await page.click(th(out.ids[0]), {button: 'right'});
    await page.click('#menu >> text=전체 선택 해제');
    await page.waitForTimeout(450);
    out.cleared = await look();
    await page.keyboard.press('Control+5');                    // [Detail] with nothing selected: Detail, empty
    await page.waitForTimeout(450);
    out.detail = await look();
    await page.keyboard.press('Control+1');                    // [Simple]: the newest OD | OS again
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    out.simple = await look();
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


def test_detail_shows_only_the_photos_selected_in_a_browser(served, tmp_path):
    """As the viewer's 0.13.81: the photo put up on Detail is one of the photos selected; clicked again it lets go
    of it (the photo in its place comes up), the last one — nothing selected, Detail empty saying what to do; a
    click there puts the photo up, selected; ▶ passes its number on; 전체 선택 해제 and [Detail] leave Detail
    empty and [Simple] puts the newest OD | OS up again. The mouse on the photo list changes a photo's frame only
    (nothing grows), and 삭제 asks which photos (0.13.89) — the one selected among them whichever photo its menu is on."""
    node = _browser()
    if node is None:
        pytest.skip("node with playwright not installed")
    script = tmp_path / "detail_let_go.js"
    script.write_text(DETAIL_LET_GO, encoding="utf-8")
    out = subprocess.run([node, str(script), served[2]], capture_output=True, text=True, timeout=240,
                         cwd=str(tmp_path))
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert not got["errors"], got["errors"]
    a, c = got["opened"]["picks"]
    ids = got["ids"]
    assert got["large"]["detail"] and got["large"]["picks"] == [a, c] and got["large"]["cur"] == [a]
    assert got["letGo"]["detail"] and got["letGo"]["picks"] == [c] and got["letGo"]["cur"] == [c]
    assert got["letGo"]["msg"].startswith("선택을 해제했습니다")
    for blank in (got["none"], got["cleared"], got["detail"]):
        assert not blank["detail"] and blank["picks"] == [] and blank["cur"] == []
        assert blank["empty"].startswith("선택한 사진이 없습니다")
    assert got["none"]["msg"].startswith("선택을 모두 해제했습니다")
    one = got["one"]
    assert one["detail"] and one["picks"] == [ids[0]] and one["cur"] == [ids[0]] and one["empty"] is None
    assert got["next"]["picks"] == [ids[1]] and got["next"]["cur"] == [ids[1]]
    assert got["hover"]["same"] and got["hover"]["grown"] == 0 and got["hover"]["frame"] not in ("", "none")
    # (0.13.89) 삭제 asks which photos: this one, the one selected (the menu was on another), all of the list
    assert got["del"] == "삭제…"
    assert got["scope"] == ["이 사진만", "고른 사진 1장", f"전체 {len(ids)}장", "취소"] and got["kept"] == len(ids)
    simple = got["simple"]
    assert simple["picks"] == [a, c] and simple["simple"] == 2 and simple["empty"] is None
