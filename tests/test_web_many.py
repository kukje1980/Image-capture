"""0.13.78: the web page open in several places at once (진료실 PC들 · 태블릿 · 환자 화면) does not slow the
server down for each of them — what was measured with eight to twelve browsers on a library of 5 000 patients:

* 환자 목록 is made once per change of the library, not once per browser (every browser asks again after every
  change); a browser whose copy is the same is told "the one you have", and it goes out gzipped;
* a large photo shown on a screen is decoded at 1/2 · 1/4 · 1/8 of its size straight from the JPEG, and the
  photos are kept in memory by their size — several browsers looking at different patients no longer push
  each other's photos out (every one of them was decoded again);
* a photo's description does not wait for the photos other browsers are having worked on."""
import gzip
import io
import json
import threading
import urllib.request

import numpy as np
import pytest
from PIL import Image

from fundusview import demo, imaging, share, webapi
from fundusview.config import Settings
from fundusview.db import Database
from fundusview.importer import Importer
from fundusview.models import ExtractedMeta, PatientAssign


@pytest.fixture
def library(tmp_path, demo_dir):
    settings = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.0, share_key="1234")
    db = Database(settings.library / "fundus.db")
    importer = Importer(db, settings)
    for f in sorted(p for p in demo_dir.rglob("*") if p.is_file()):
        importer.import_file(f, wait=False)
    web = webapi.WebService(db, settings, importer)
    yield db, web, settings, importer
    web.close()
    db.close()


@pytest.fixture
def served(library):
    db, web, settings, importer = library
    server = share.ShareServer(db, settings, importer, port=0)
    server.start()
    base = f"http://127.0.0.1:{server.port}"
    req = urllib.request.Request(base + "/api/login", json.dumps({"key": "1234"}).encode(), method="POST")
    cookie = urllib.request.urlopen(req).headers["Set-Cookie"].split(";")[0]
    yield db, server, base, {"Cookie": cookie}, importer
    server.stop()


def _big_photo(importer, tmp_path, size=(2400, 2000), pid="BIG1", seed=5):
    """A wide-field photo much larger than a screen asks for (a JPEG, as the cameras write)."""
    w, h = size
    rgb = demo.synth_fundus(eye="OD", fov_deg=176.0, projection="radial", size=size, seed=seed,
                            circle=(w / 2.0, h / 2.0, h / 2.0 * 0.97))
    f = tmp_path / f"{pid}.jpg"
    Image.fromarray(rgb).save(f, quality=92)
    res = importer.import_file(f, wait=False, assign=PatientAssign(pid, "큰사진", "1970-01-01", "F"))
    assert res.status == "imported"
    return importer.db.get_image(res.image_id)


def _open(url, head, extra=None):
    return urllib.request.urlopen(urllib.request.Request(url, headers={**head, **(extra or {})}), timeout=60)


# -- 환자 목록: once per change, for every browser -------------------------------------------------------
def test_the_patient_list_is_made_once_per_change_for_every_browser(served, monkeypatch):
    db, server, base, head, _ = served
    for i in range(60):                                   # (enough patients for the list to go out gzipped)
        db.upsert_patient(ExtractedMeta(patient_id=f"P{i:03d}", name=f"환자{i}", birth_date="1980-01-01", sex="M"))
    made = []
    real = db.list_patients
    monkeypatch.setattr(db, "list_patients", lambda *a, **k: made.append(1) or real(*a, **k))

    first = _open(f"{base}/api/patients", head)
    body = first.read()
    tag = first.headers["ETag"]
    assert first.headers["Cache-Control"] == "private, no-cache" and tag
    for _ in range(5):                                    # five more browsers: the same answer, made once
        assert _open(f"{base}/api/patients", head).read() == body
    assert len(made) == 1
    assert {p["id"] for p in json.loads(body)["patients"]} == {r["id"] for r in real()}

    # a browser that has it: "the one you have" (no body)
    with pytest.raises(urllib.error.HTTPError) as he:
        _open(f"{base}/api/patients", head, {"If-None-Match": tag})
    assert he.value.code == 304 and he.value.headers["ETag"] == tag

    # gzipped for a browser that takes it — the same list
    z = _open(f"{base}/api/patients", head, {"Accept-Encoding": "gzip, deflate, br"})
    assert z.headers["Content-Encoding"] == "gzip" and z.headers["ETag"] != tag
    packed = z.read()
    assert gzip.decompress(packed) == body and len(packed) < len(body) / 3
    assert len(made) == 1

    # a change elsewhere (a pin): the library changed, the list did not — made again, still "the one you have"
    row = next(r for p in real() for r in db.images_for_patient(p["id"]))
    db.update_image(row["id"], note="핀")
    with pytest.raises(urllib.error.HTTPError) as he:
        _open(f"{base}/api/patients", head, {"If-None-Match": tag})
    assert he.value.code == 304 and len(made) == 2
    # a change of the list: the new list
    p = real()[0]
    db.update_patient(p["id"], name="새 이름")
    new = _open(f"{base}/api/patients", head, {"If-None-Match": tag})
    assert new.status == 200 and new.headers["ETag"] != tag
    assert any(q["name"] == "새 이름" for q in json.loads(new.read())["patients"])
    # 검사일 기간: kept apart
    period = json.loads(_open(f"{base}/api/patients?start=1900-01-01&end=2999-12-31", head).read())
    assert "examined" in period and "examined" not in json.loads(_open(f"{base}/api/patients", head).read())


# -- a photo for a screen: decoded smaller, kept by its size -------------------------------------------------
def test_a_large_photo_is_decoded_smaller_for_a_screen(library, tmp_path, monkeypatch):
    db, web, _, importer = library
    row = _big_photo(importer, tmp_path)
    full = imaging.load_rgb(webapi.image_path(row))
    decoded = []
    real = imaging.load_for_import
    monkeypatch.setattr(imaging, "load_for_import", lambda *a, **k: decoded.append(a[1]) or real(*a, **k))
    web.forget([row["id"]])

    jpeg, size, levels = web.render(row["id"], "rgb", [], 512)
    assert size == (2400, 2000)                           # (the photo's own size: what the page measures with)
    got = np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB")).astype(int)
    want = imaging.shrink(full, 512 / 2400).astype(int)
    assert got.shape == want.shape and np.abs(got - want).mean() < 2.5     # (the same picture, as a JPEG)
    assert row["id"] not in web._rgb                      # not decoded whole …
    small = web._screen[row["id"]][1]
    assert 512 <= min(small.shape[:2]) and max(small.shape[:2]) < 2400 / 1.9  # … but at 1/2 · 1/4 of its size
    # 선명 · Red-free on the same screen: the same pixels again, no second decode
    web.render(row["id"], "redfree", [], 512)
    web.render(row["id"], "rgb", ["sharpen"], 400)
    assert decoded == [512]
    web.render(row["id"], "rgb", [], 1100)                # (1100 × 917: still within the 1200 × 1000 decoded)
    assert decoded == [512]
    # more than those pixels give, and no smaller decoding is large enough: the whole photo
    web.render(row["id"], "rgb", [], 1300)
    assert decoded == [512, 1300] and web._rgb[row["id"]][1].shape == full.shape
    assert row["id"] not in web._screen                  # (the smaller decoding: not needed any more)
    _, size0, _ = web.render(row["id"], "rgb", [], 0)
    assert size0 == (2400, 2000)
    # once the whole photo is in memory, every screen is made of it (the best there is)
    web.render(row["id"], "green", [], 640)
    assert decoded == [512, 1300]
    # gone (삭제): nothing of it kept
    web.forget([row["id"]])
    assert row["id"] not in web._screen and row["id"] not in web._rgb


def test_a_photo_too_small_to_decode_smaller_is_kept_whole(library):
    db, web, _, _ = library
    row = next(r for p in db.list_patients() for r in db.images_for_patient(p["id"]) if r["width"])
    _, size, _ = web.render(row["id"], "rgb", [], 512)
    assert size == (row["width"], row["height"])
    assert row["id"] in web._rgb or row["id"] in web._screen


def test_whole_photos_are_kept_by_their_size(library, monkeypatch):
    db, web, _, _ = library
    rows = [r for p in db.list_patients() for r in db.images_for_patient(p["id"]) if r["width"]]
    assert len(rows) > 4
    for r in rows:
        assert web.load(r) is not None
    assert len(web._rgb) == len(rows)                    # (small photos: far more than three of them)
    biggest = max(v[1].nbytes for v in web._rgb.values())
    web.forget([r["id"] for r in rows])
    budget = int(biggest * 2.5)                           # (two of them, a little more)
    monkeypatch.setattr(webapi, "RGB_CACHE", budget)
    for r in rows:
        web.load(r)
        assert sum(v[1].nbytes for v in web._rgb.values()) <= budget
        assert next(reversed(web._rgb)) == r["id"]       # (the newest is kept, the oldest went)
    assert 2 <= len(web._rgb) < len(rows)
    monkeypatch.setattr(webapi, "RGB_CACHE", 1)           # the newest always stays
    web.load(rows[0])
    assert list(web._rgb) == [rows[0]["id"]]


# -- a photo's description does not wait for others' work ------------------------------------------------------
def test_a_photos_description_does_not_wait_for_photos_being_worked_on(library):
    db, web, _, _ = library
    row = next(r for p in db.list_patients() for r in db.images_for_patient(p["id"])
               if r["fovea_x"] is not None and r["disc_x"] is not None)
    for _ in range(2):                                    # two photos being worked on (the most there are)
        web._work.acquire()
    try:
        done = []
        t = threading.Thread(target=lambda: done.append(web.photo(row["id"])))
        t.start()
        t.join(timeout=5)
        assert done and done[0][0]["id"] == row["id"]     # answered at once
        # a photo with something to look for (its macula) still takes its turn
        db.update_image(row["id"], fovea_x=None, fovea_y=None)
        waited = []
        t = threading.Thread(target=lambda: waited.append(web.photo(row["id"])))
        t.start()
        t.join(timeout=0.5)
        assert t.is_alive() and not waited
    finally:
        web._work.release()
        web._work.release()
    t.join(timeout=30)
    assert waited and waited[0][0]["fovea"] is not None


# -- several browsers at once ------------------------------------------------------------------------------------
def test_several_browsers_at_once(served, tmp_path, monkeypatch):
    """Eight browsers at the same moment, each opening a patient and its photos at its own screen's size:
    every answer right, the patient list made once."""
    db, server, base, head, importer = served
    big = [_big_photo(importer, tmp_path, size=(1800, 1500), pid=f"BIG{i}", seed=40 + i) for i in range(3)]
    made = []
    real = db.list_patients
    monkeypatch.setattr(db, "list_patients", lambda *a, **k: made.append(1) or real(*a, **k))
    errors, sizes = [], []
    together = threading.Barrier(8, timeout=60)

    def browser(i):
        try:
            r = _open(f"{base}/api/patients", head, {"Accept-Encoding": "gzip"} if i % 2 else None)
            data = r.read()
            lst = json.loads(gzip.decompress(data) if r.headers["Content-Encoding"] == "gzip" else data)
            assert len(lst["patients"]) == db.count_patients()
            together.wait()                               # (all eight have the list before anything else)
            row = big[i % 3]
            exams = json.loads(_open(f"{base}/api/exams/{row['patient_ref']}", head).read())
            assert exams[0]["photos"]
            info = json.loads(_open(f"{base}/api/photo/{row['id']}", head).read())
            assert info["id"] == row["id"]
            m = (256, 512, 1024, 0)[i % 4]
            r = _open(f"{base}/api/render/{row['id']}?ch={('rgb', 'redfree')[i % 2]}&ops=&max={m}", head)
            assert r.headers["X-Source-Size"] == "1800,1500"
            img = Image.open(io.BytesIO(r.read()))
            sizes.append((m, img.size))
            _open(f"{base}/api/file/{row['id']}/thumb", head).read()
        except Exception as exc:                          # (reported below: a thread's assert is not a failure)
            errors.append(f"{i}: {exc!r}")

    threads = [threading.Thread(target=browser, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert not errors, errors
    assert len(sizes) == 8 and len(made) == 1
    for m, (w, h) in sizes:
        assert (w, h) == ((1800, 1500) if m == 0 else (m, round(1500 * m / 1800)))
