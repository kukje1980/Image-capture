"""환자 설명 on the web page (webtools/explain.py · web/t_explain*.js): 진료실 설명 모드's scenes, 환자용 한 장
요약, 시야 시뮬레이션, 질환 설명 그림 and 기전, 질환 샘플, 환자 화면 and 대기실 화면 — answered with the program's own
words and pictures (diseases · handout · fieldsim · changemap · samples), the drawings made without Qt as the
viewer draws them with it, and the page opening every one of them without an error."""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import cv2
import numpy as np
import pytest

from fundusview import changemap as CM
from fundusview import diseases as D
from fundusview import fieldcompare as FC
from fundusview import fieldsim as F
from fundusview import handout as H
from fundusview import photos, pins
from fundusview.samples import SampleLibrary
from fundusview.webtools import explain as X

WEB = Path(X.__file__).parents[1] / "web"
API = "/api/tool/explain/"


@pytest.fixture
def c(web_served):
    """The server as the page asks it, the Korean and the spaces of a query written as a browser writes them."""
    raw = web_served.raw
    web_served.raw = lambda path, *a, **k: raw(urllib.parse.quote(path, safe="/?=&%:,"), *a, **k)
    return web_served


def _qt():
    """The viewer's Qt (offscreen), for comparing with what the viewer draws — skipped without it."""
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _photo(c, day="2025-10-14", eye="OD", pinned=((180.0, 330.0, "출혈"), (330.0, 250.0, ""))):
    """김민수's photo of ``eye`` on ``day`` (two earlier exams, the other eye the same day), with these pins."""
    p = next(p for p in c.db.list_patients() if p["patient_id"] == "20260115001")
    row = next(r for r in c.db.images_for_patient(p["id"]) if r["exam_date"] == day and r["laterality"] == eye)
    if pinned is not None:
        meta = pins.to_meta(photos.meta_of(row), [pins.Pin(x, y, note) for x, y, note in pinned])
        c.db.update_image(row["id"], meta_json=meta)
    return c.db.get_image(row["id"])


def _decode(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    assert img is not None
    return img[..., ::-1]


def _picture(c, path) -> np.ndarray:
    status, data, head = c.raw(path)
    assert status == 200, (path, status, data[:200])
    assert head["Content-Type"] in ("image/jpeg", "image/png")
    return _decode(data)


def _user_error(c, path, body=None, headers=None) -> str:
    status, data, _ = c.raw(path, body, headers=headers)
    answer = json.loads(data)
    assert status == 400 and answer["user"], (status, answer)
    return answer["error"]


# -- 질환 설명 그림 · 기전 -------------------------------------------------------------------------------
def test_the_diseases_in_the_programs_words(c):
    got = c.get(API + "diseases")
    assert [d["name"] for d in got["diseases"]] == [d.name for d in D.DISEASES]
    for d, w in zip(D.DISEASES, got["diseases"]):
        assert (w["english"], w["about"], w["symptoms"], w["care"]) == (d.english, d.about, d.symptoms, d.care)
        assert w["stages"] == [{"name": s.name, "text": s.text} for s in d.stages]
        assert w["amsler"] == list(d.amsler) and w["mechanism"] == (d.name in D.MECHANISMS)
    assert got["note_model"] == D.NOTE_MODEL and got["known"] == ", ".join(d.name for d in D.DISEASES)
    # a sample library's disease names the disease it explains (diseases.find), or none
    from fundusview.samples import DEFAULT_DISEASES
    for name in list(DEFAULT_DISEASES) + ["없는 병"]:
        want = D.find(name)
        assert c.get(API + f"find_disease?name={name}")["name"] == (None if want is None else want.name)
    assert c.get(API + "find_disease?name=")["name"] is None


def test_a_disease_picture_in_its_parts(c):
    """The parts the page lays out as disease_view.compose does: the program's pictures and their labels."""
    for d in D.DISEASES:
        for stage in sorted({0, len(d.stages) - 1}):
            pic = D.picture(d.name, stage)
            got = c.get(API + f"disease_parts?name={d.name}&stage={stage}")
            assert (got["name"], got["stage"], got["stage_name"], got["stage_text"]) == (
                d.name, stage, pic.stage_name, pic.stage_text)
            assert got["stages"] == len(d.stages) and got["section_title"] == pic.section_title
            assert got["fundus"] == [pic.fundus.shape[1], pic.fundus.shape[0]]
            assert got["fundus_marks"] == [[float(m.x), float(m.y), m.label] for m in pic.fundus_marks]
            assert got["section_marks"] == [[float(m.x), float(m.y), m.label] for m in pic.section_marks]
            assert got["layer_marks"] == [[float(m.x), float(m.y), m.label] for m in pic.layer_marks]
            assert (got["amsler"] is None) == (pic.amsler is None) and (got["inset"] is None) == (pic.inset is None)
    d = D.BY_NAME["당뇨망막병증"]
    pic = D.picture(d.name, 1)
    fundus = _picture(c, API + f"disease_image?name={d.name}&stage=1&part=fundus")
    assert fundus.shape == pic.fundus.shape and np.abs(fundus.astype(int) - pic.fundus).mean() < 3
    sight = _picture(c, API + f"disease_image?name={d.name}&stage=1&part=sight")
    assert sight.shape == pic.sight.shape
    amd = next(x for x in D.DISEASES if D.picture(x.name, 0).amsler is not None)
    amsler = _picture(c, API + f"disease_image?name={amd.name}&stage=0&part=amsler")
    assert np.array_equal(amsler, D.picture(amd.name, 0).amsler[..., :3])          # (PNG: as it is)
    # out of range: the last stage; nothing there: 404
    assert c.get(API + f"disease_parts?name={d.name}&stage=99")["stage"] == len(d.stages) - 1
    assert c.raw(API + "disease_parts?name=없는 병")[0] == 404
    assert c.raw(API + f"disease_image?name={d.name}&part=nothing")[0] == 404


def test_the_mechanism_is_written_down_for_the_page(c):
    known = {"save", "restore", "pen", "brush", "font", "clip", "translate", "rotate", "scale", "line", "ellipse",
             "rect", "rrect", "fill", "path", "poly", "chord", "arc", "text", "image", "tag"}
    for d in D.DISEASES:
        got = c.get(API + f"mechanism?name={d.name}")
        steps = D.MECHANISMS[d.name]
        assert [(s["title"], s["text"], s["art"]) for s in got["steps"]] == [(s.title, s.text, s.art) for s in steps]
        assert (got["aw"], got["ah"]) == (360.0, 270.0) and got["model"] == "설명용 그림 — 이 환자의 소견이 아닙니다"
        assert got["head"] == ("눈은 어떻게 보나요" if d.name == "정상 안저" else "어떻게 생기나요 (기전)")
        for s in got["steps"]:
            assert s["ops"] and {op[0] for op in s["ops"]} <= known, s["art"]
            assert s["ops"] == json.loads(json.dumps(X._art_ops(s["art"])))
    # the same every time (the drawings' random numbers are seeded)
    X._art_ops.cache_clear()
    again = c.get(API + "mechanism?name=당뇨망막병증")
    assert again == c.get(API + "mechanism?name=당뇨망막병증")
    # a section's picture: the page draws it under the arrows and labels
    nerve = next(a for a in sorted(X.MECH_ARTS) if a.startswith("nerve:"))
    img = _picture(c, API + f"mechanism_picture?art={nerve}")
    assert img.shape == X._section_image(nerve)[0].shape[:2] + (3,)
    assert c.raw(API + "mechanism_picture?art=vessel:leak")[0] == 404
    assert c.raw(API + "mechanism_picture?art=../x")[0] == 404


def _replay(p, ops, MV):
    """What the recorder wrote down, painted again with Qt (as t_explain_paint.js replays it on a canvas)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPainterPath, QPen, QPolygonF

    from fundusview.ui.disease_view import _font
    from fundusview.ui.image_view import to_qimage

    styles = {"none": Qt.PenStyle.NoPen, "solid": Qt.PenStyle.SolidLine, "dash": Qt.PenStyle.DashLine}
    caps = {"butt": Qt.PenCapStyle.FlatCap, "square": Qt.PenCapStyle.SquareCap, "round": Qt.PenCapStyle.RoundCap}
    joins = {"bevel": Qt.PenJoinStyle.BevelJoin, "miter": Qt.PenJoinStyle.MiterJoin, "round": Qt.PenJoinStyle.RoundJoin}

    def path(spec):
        if "diff" in spec:
            return path(spec["diff"][0]).subtracted(path(spec["diff"][1]))
        if "and" in spec:
            return path(spec["and"][0]).intersected(path(spec["and"][1]))
        out = QPainterPath()
        for e in spec["d"]:
            k, v = e[0], e[1:]
            if k == "M":
                out.moveTo(*v)
            elif k == "L":
                out.lineTo(*v)
            elif k == "Q":
                out.quadTo(*v)
            elif k == "C":
                out.cubicTo(*v)
            elif k == "Z":
                out.closeSubpath()
            elif k == "E":
                out.addEllipse(QPointF(v[0], v[1]), v[2], v[3])
            elif k == "R":
                out.addRect(QRectF(*v))
            elif k == "RR":
                out.addRoundedRect(QRectF(*v[:4]), v[4], v[5])
        return out

    for op in ops:
        k, a = op[0], op[1:]
        if k == "save":
            p.save()
        elif k == "restore":
            p.restore()
        elif k == "pen":
            p.setPen(Qt.PenStyle.NoPen if a[0] is None else
                     QPen(QColor(*a[0]), a[1], styles[a[2]], caps[a[3]], joins[a[4]]))
        elif k == "brush":
            p.setBrush(Qt.BrushStyle.NoBrush if a[0] is None else QColor(*a[0]))
        elif k == "font":
            p.setFont(_font(a[0], a[1]))
        elif k == "clip":
            p.setClipPath(path(a[0]))
        elif k == "translate":
            p.translate(a[0], a[1])
        elif k == "rotate":
            p.rotate(a[0])
        elif k == "scale":
            p.scale(a[0], a[1])
        elif k == "line":
            p.drawLine(QPointF(a[0], a[1]), QPointF(a[2], a[3]))
        elif k == "ellipse":
            p.drawEllipse(QPointF(a[0], a[1]), a[2], a[3])
        elif k == "rect":
            p.drawRect(QRectF(*a))
        elif k == "rrect":
            p.drawRoundedRect(QRectF(*a[:4]), a[4], a[5])
        elif k == "fill":
            p.fillRect(QRectF(*a[:4]), QColor(*a[4]))
        elif k == "path":
            p.drawPath(path(a[0]))
        elif k == "poly":
            poly = QPolygonF([QPointF(a[0][i], a[0][i + 1]) for i in range(0, len(a[0]), 2)])
            (p.drawPolygon if a[1] else p.drawPolyline)(poly)
        elif k in ("chord", "arc"):
            (p.drawChord if k == "chord" else p.drawArc)(QRectF(*a[:4]), round(a[4] * 16), round(a[5] * 16))
        elif k == "text":
            p.drawText(QPointF(a[0], a[1]), a[2])
        elif k == "image":
            p.drawImage(QRectF(*a[1:5]), to_qimage(MV._section_image(a[0])[0]))
        elif k == "tag":
            MV._tag(p, a[0], a[1], a[2], at=None if a[3] is None else tuple(a[3]), px=a[4])
        else:
            raise AssertionError(op)


def test_the_mechanism_drawings_are_the_viewers():
    """Every drawing written down without Qt, painted again, is the picture the viewer paints with Qt."""
    _qt()
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

    from fundusview.ui import mechanism_view as MV
    from fundusview.ui.image_view import from_qimage

    def paint(draw):
        img = QImage(720, 540, QImage.Format.Format_RGB888)
        img.fill(QColor(0, 0, 0))
        p = QPainter(img)
        draw(p)
        p.end()
        return from_qimage(img).astype(np.int16)

    def ours(art):
        def draw(p):
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(0, 0, 720, 540), 10, 10)
            p.setClipPath(clip)
            p.scale(2, 2)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            _replay(p, X._art_ops(art), MV)
            p.restore()
        return draw
    assert X.MECH_ARTS == {st.art for steps in D.MECHANISMS.values() for st in steps}
    for art in sorted(X.MECH_ARTS):
        if art.split(":")[0] in ("nerve", "section"):
            assert np.array_equal(X._section_image(art)[0], MV._section_image(art)[0]), art
        theirs = paint(lambda p: MV.draw_art(p, QRectF(0, 0, 720, 540), art))
        mine = paint(ours(art))
        # within a pixel: a font on Windows puts a line of text on the next pixel row when its place
        # differs in the 6th decimal (the maths library there) — a drawing wrong by more is still seen
        pad = np.pad(mine, ((1, 1), (1, 1), (0, 0)), mode="edge")
        diff = np.min([np.abs(theirs - pad[1 + dy:1 + dy + 540, 1 + dx:1 + dx + 720])
                       for dy in (-1, 0, 1) for dx in (-1, 0, 1)], axis=0)
        assert diff.mean() < 0.5 and (diff > 40).mean() < 0.002, (art, diff.mean(), (diff > 40).mean())


# -- 시야 시뮬레이션 -------------------------------------------------------------------------------------
def test_what_the_patient_sees(c):
    row = _photo(c)
    got = c.get(API + f"sight?id={row['id']}")
    rgb = c.web.load(row)
    have = pins.from_meta(photos.meta_of(row))
    _circle, disc, fovea = photos.marks_of(row)
    cam = photos.camera(row)
    centre, how = F.centre_of(cam, fovea=fovea, disc=disc, laterality=row["laterality"], size=(rgb.shape[1], rgb.shape[0]))
    spots = F.spots(have, cam, centre, width=rgb.shape[1])
    assert spots and got["lines"] == "\n".join(F.describe(spots)) and got["half"] == F.half_width(spots)
    assert got["title"] == "이 환자의 시야 시뮬레이션 — 김민수 · ID 20260115001  ·  OD  ·  2025-10-14"
    assert got["warn"] == F.NOTE + " 얼룩의 크기와 진하기는 직접 정한 값입니다."
    assert X.SIGHT_ABOUT[how] in got["how"] and got["size"] == list(F.SIZE_DEG)
    assert got["ascii_stem"] == "20260115001_OD_2025-10-14"
    pic = _picture(c, API + f"sight_picture?id={row['id']}&size=9&depth=60")
    both, _scene = X.sight_picture(rgb, have, centre, spots, size_deg=9.0, depth=0.6)
    assert pic.shape == both.shape and np.array_equal(pic, both)            # (PNG)
    # beyond the sliders: their ends
    edge = _picture(c, API + f"sight_picture?id={row['id']}&size=999&depth=-5")
    assert np.array_equal(edge, X.sight_picture(rgb, have, centre, spots, size_deg=F.SIZE_DEG[1], depth=0.2)[0])
    # a photo without pins says why
    bare = _photo(c, day="2025-07-08", pinned=())
    assert _user_error(c, API + f"sight?id={bare['id']}") == F.NO_PINS
    assert c.raw(API + "sight?id=999999")[0] == 404


def test_what_the_patient_sees_is_the_viewers_window(c):
    """The words and the picture of patient_views.SightDialog, as the viewer opens it for this photo."""
    app = _qt()
    from PySide6.QtWidgets import QLabel

    from fundusview.ui import patient_views as PV

    row = _photo(c)
    rgb = c.web.load(row)
    have, cam, centre, how = X._sight_parts(row, rgb)
    spots = F.spots(have, cam, centre, width=rgb.shape[1])
    for size, depth in ((6.0, 0.85), (12.0, 0.4)):
        assert np.array_equal(X.sight_picture(rgb, have, centre, spots, size_deg=size, depth=depth)[0],
                              PV.sight_picture(rgb, have, centre, spots, size_deg=size, depth=depth)[0])
    got = c.get(API + f"sight?id={row['id']}")
    title = "  ·  ".join(x for x in ("김민수 · ID 20260115001", row["laterality"], row["exam_date"]) if x)
    dlg = PV.SightDialog(rgb, have, cam, centre, how, title_line=title, file_stem=got["stem"])
    try:
        texts = {lb.text() for lb in dlg.findChildren(QLabel)}
        assert dlg.windowTitle() == got["title"]
        assert {got["lines"], got["how"], got["warn"]} <= texts
    finally:
        dlg.close()
        dlg.deleteLater()
        app.processEvents()


# -- 환자용 한 장 요약 -----------------------------------------------------------------------------------
def test_the_handout_page(c):
    row = _photo(c)
    got = c.get(API + f"handout?id={row['id']}")
    assert (got["title"], got["note_model"], got["footer"]) == (H.TITLE, H.NOTE_MODEL, H.FOOTER)
    assert (got["memo_max"], got["memo_lines"], got["marks_max"]) == (H.MEMO_MAX, H.MEMO_LINES, H.MARKS_MAX)
    assert got["patient"] == "김민수 · ID 20260115001" and got["exam"] == "검사일 2025-10-14"
    assert got["stem"] == H.file_stem("20260115001", "2025-10-14") and got["pid"] == "20260115001"
    # the photo, and the other eye's of the same day
    assert [p["caption"] for p in got["photos"]] == ["OD · 2025-10-14 · 컬러", "OS · 2025-10-14 · 컬러"]
    # the pins, in words (pins.where) after the eye
    for (n, text), pin in zip(got["marks"], pins.from_meta(photos.meta_of(row))):
        _circle, disc, fovea = photos.marks_of(row)
        w = pins.where(pin.x, pin.y, photos.camera(row), fovea=fovea, disc=disc, laterality="OD")
        assert text == "오른쪽 눈 — " + w.short + (f" — {pin.note}" if pin.note else "")
    assert [n for n, _t in got["marks"]] == [1, 2]
    assert got["sight"] and got["sight"]["lines"] and got["sight_note"] == F.NOTE
    assert got["device"] and got["diseases"] == [{"name": d.name, "stages": [s.name for s in d.stages]}
                                                 for d in D.DISEASES[1:]]
    for part, size in (("photo0", got["photos"][0]["size"]), ("photo1", got["photos"][1]["size"]),
                       ("sight", got["sight"]["size"])):
        img = _picture(c, API + f"handout_picture?id={row['id']}&part={part}")
        assert [img.shape[1], img.shape[0]] == size
    assert got["logo"] is None and c.raw(API + f"handout_picture?id={row['id']}&part=logo")[0] == 404
    # without pins: no marks, no 시야 part
    bare = _photo(c, day="2025-07-08", pinned=())
    got = c.get(API + f"handout?id={bare['id']}")
    assert got["marks"] == [] and got["sight"] is None


# -- 진료실 설명 모드 -----------------------------------------------------------------------------------
def test_the_scenes_of_explain_mode(c):
    row = _photo(c)
    got = c.get(API + f"scenes?id={row['id']}")
    assert got["caption"] == "오른쪽 눈  ·  2025-10-14  ·  컬러" and got["sight"]
    assert [m["text"] for m in got["marks"]][0].endswith(" — 출혈") and len(got["marks"]) == 2
    assert [(m["x"], m["y"]) for m in got["marks"]] == [(180.0, 330.0), (330.0, 250.0)]
    cam = photos.camera(row)
    assert got["wide"]["sentence"] == FC.sentence(cam) and got["wide"]["label"].startswith("이 장비")
    assert got["smooth"] is True                      # (보기 → 부드러운 움직임: the 45° field opens out slowly)
    # 초광각 vs 일반 (0.13.42): the 45° outline in the photo's pixels and the photo's circle — the page opens a hole
    # of that shape out to the whole photo, the outline staying as a yellow line
    circle, disc, fovea = photos.marks_of(row)
    want = FC.outline(cam, FC.aim(cam, disc=disc, fovea=fovea))
    assert len(got["wide"]["pts"]) == len(want) >= 8
    assert np.abs(np.array(got["wide"]["pts"]) - np.array(want, float)).max() <= 0.06
    assert got["wide"]["circle"] == (None if circle is None else [float(v) for v in circle])
    xs, ys = zip(*got["wide"]["pts"])
    assert 0 < min(xs) < max(xs) < row["width"] and 0 < min(ys) < max(ys) < row["height"]
    # … and by itself, for 광각 비교 on the photo being looked at (0.13.43)
    assert c.get(API + f"wide?id={row['id']}") == got["wide"]
    assert "3d" not in json.dumps(list(got)).lower()           # (no 3D 안구 scene — 0.13.42)
    assert got["compare"]["old"] == "2025-07-08 (예전)" and got["compare"]["new"] == "2025-10-14 (지금)"
    # the photo (its own size said: the pins are in its pixels), and as an ordinary 45° camera takes it
    status, data, head = c.raw(API + f"photo?id={row['id']}")
    assert status == 200 and head["X-Source-Size"] == f"{row['width']},{row['height']}"
    plain = _decode(data)
    narrow = _picture(c, API + f"photo?id={row['id']}&narrow=1")
    assert plain.shape == narrow.shape and np.abs(plain.astype(int) - narrow).mean() > 2
    # 예전 사진과 비교: matched by the vessels (or said how), the earlier one laid on today's
    cmp = c.get(API + f"compare?id={row['id']}")
    assert cmp["how"] in ("vessels", "landmarks", "none") and cmp["note"].endswith(CM.NOTE)
    old = _picture(c, API + f"compare_picture?id={row['id']}&part=old")
    new = _picture(c, API + f"compare_picture?id={row['id']}&part=new")
    marked = _picture(c, API + f"compare_picture?id={row['id']}&part=new&marks=1")
    assert old.shape == new.shape == marked.shape
    # the first exam: nothing earlier; a photo the camera did not take wide: no 초광각 scene
    first = _photo(c, day="2025-07-08", pinned=None)
    got = c.get(API + f"scenes?id={first['id']}")
    assert got["compare"] is None and not got["marks"] and not got["sight"] and "병변 핀" in got["no_pins"]
    assert c.raw(API + f"compare?id={first['id']}")[0] == 404
    narrow_one = next(r for p in c.db.list_patients() for r in c.db.images_for_patient(p["id"])
                      if not FC.worth_showing(photos.camera(r)))
    assert c.get(API + f"scenes?id={narrow_one['id']}")["wide"] is None
    assert c.raw(API + f"photo?id={narrow_one['id']}&narrow=1")[0] == 404
    assert c.raw(API + f"wide?id={narrow_one['id']}")[0] == 404
    # 질환 샘플과 비교's 환자 사진: as the screen shows it
    st = json.dumps({"channel": "green", "invert": True})
    shown = _picture(c, API + f"shown?id={row['id']}&st={st}")
    assert np.abs(shown[..., 0].astype(int) - shown[..., 1]).max() < 8          # (one channel: grey)
    assert c.raw(API + f"shown?id={row['id']}&st=%7Bbad")[0] == 400


# -- 질환 샘플 ---------------------------------------------------------------------------------------
def test_the_sample_library_from_the_page(c):
    row = _photo(c, pinned=None)
    got = c.get(API + f"samples?id={row['id']}")
    lib = SampleLibrary(c.settings.library)
    assert [d["name"] for d in got["diseases"]] == lib.diseases() and got["root"] == str(lib.root)
    assert all(d["count"] == lib.count(d["name"]) for d in got["diseases"]) and sum(d["count"] for d in got["diseases"])
    assert got["patient"] == "OD · 2025-10-14 · 컬러" and ".jpg" in got["exts"]
    for d in got["diseases"]:
        want = D.find(d["name"])
        assert d["explain"] == (None if want is None else want.name)
    # a disease of one's own, a photo sent from the page into it, its words
    assert c.post(API + "sample_disease", {"op": "add", "name": "내 질환"}) == {"name": "내 질환"}
    assert _user_error(c, API + "sample_disease", {"op": "add", "name": "내 질환"}) == "'내 질환'은(는) 이미 있습니다"
    ok, jpg = cv2.imencode(".jpg", np.full((60, 80, 3), 90, np.uint8))
    status, data, _ = c.raw(API + "sample_upload?disease=내 질환&name=눈.jpg", jpg.tobytes(),
                            headers={"Content-Type": "image/jpeg"})
    assert status == 200, data[:300]
    up = json.loads(data)["result"]
    photos_ = c.get(API + "sample_photos?disease=내 질환")["photos"]
    assert [p["key"] for p in photos_] == [up["key"]] and photos_[0]["note"] == ""
    assert _picture(c, API + f"sample_file?key={up['key']}").shape == (60, 80, 3)
    assert _picture(c, API + f"sample_file?key={up['key']}&thumb=1").shape[2] == 3
    assert c.post(API + "sample_note", {"key": up["key"], "note": "증식성"}) == {"note": "증식성"}
    assert SampleLibrary(c.settings.library).note(SampleLibrary(c.settings.library).photos("내 질환")[0]) == "증식성"
    # what is not a photo stays out
    assert _user_error(c, API + "sample_upload?disease=내 질환&name=x.txt", b"hello",
                       headers={"Content-Type": "text/plain"}) == "사진 파일이 아닙니다: x.txt"
    assert _user_error(c, API + "sample_upload?disease=내 질환&name=y.jpg", b"not a jpeg",
                       headers={"Content-Type": "image/jpeg"}) == "사진을 열 수 없습니다: y.jpg"
    # 보고 있는 사진을 샘플로: as the screen shows it, black outside the photo's circle (no name, no ID)
    reg = c.post(API + "register_sample", {"id": row["id"], "disease": "내 질환", "note": "등록", "st": {"channel": "rgb"}})
    assert reg["disease"] == "내 질환" and reg["key"].startswith(reg["key"].split("/")[0] + "/")
    lib = SampleLibrary(c.settings.library)
    saved = [p for p in lib.photos("내 질환") if p.name == reg["name"]][0]
    img = _decode(saved.read_bytes())
    assert img[:3, :3].max() == 0 and img.mean() > 20 and lib.note(saved) == "등록"
    assert _user_error(c, API + "register_sample", {"id": row["id"], "disease": " "}) == "질환 이름을 적으세요"
    # renamed, a photo taken out, the disease gone
    assert c.post(API + "sample_disease", {"op": "rename", "name": "내 질환", "new": "새 이름"}) == {"name": "새 이름"}
    keys = [p["key"] for p in c.get(API + "sample_photos?disease=새 이름")["photos"]]
    assert len(keys) == 2
    assert c.post(API + "sample_remove", {"key": keys[0]}) == {"ok": True}
    assert len(c.get(API + "sample_photos?disease=새 이름")["photos"]) == 1
    assert c.post(API + "sample_disease", {"op": "remove", "name": "새 이름"}) == {"name": None}
    assert "새 이름" not in SampleLibrary(c.settings.library).diseases()
    # only the library's own photos are read
    for bad in ("../fundus.db", "a/b/c", "새 이름/" + keys[1].split("/")[1], "/etc/passwd", "", "./x"):
        assert c.raw(API + f"sample_file?key={bad}")[0] == 404, bad
    assert c.raw(API + "sample_disease", {"op": "drop", "name": "x"})[0] == 400
    # the program's own samples, back again
    some = next(d["name"] for d in c.get(API + "samples")["diseases"] if d["count"])
    first = c.get(API + f"sample_photos?disease={some}")["photos"][0]
    c.post(API + "sample_remove", {"key": first["key"]})
    back = c.post(API + "restore_samples")
    assert back["n"] >= 1 and back["text"] == f"프로그램 기본 샘플 {back['n']}장을 다시 넣었습니다"
    assert c.post(API + "restore_samples") == {"n": 0, "text": "프로그램 기본 샘플이 모두 있습니다"}


def test_the_marks_on_the_samples_from_the_page(c):
    """병변 표시 on the real sample photos (0.13.44, ui/sample_marks.py): each disease's photos for the row at the
    top (ui/sample_bar.py), the marks kept with each sample (samples.marks), changed from the page
    (samples.set_marks — at most 12, cleaned as the viewer cleans them, taken off for good)."""
    got = c.get(API + "samples")
    lib = SampleLibrary(c.settings.library)
    assert got["marks_max"] == 12
    for d in got["diseases"]:
        assert [p["key"] for p in d["photos"]] == [lib._key(p) for p in lib.photos(d["name"])]
        assert len(d["photos"]) == d["count"] and [p["note"] for p in d["photos"]] == [lib.note(p) for p in lib.photos(d["name"])]
    # the program's own samples come with draft marks (x · y fractions of the photo, a name)
    dr = c.get(API + "sample_photos?disease=당뇨망막병증")["photos"]
    assert dr[0]["marks"] == lib.marks(lib.photos("당뇨망막병증")[0]) and len(dr[0]["marks"]) >= 2
    assert all(0 <= m["x"] <= 1 and 0 <= m["y"] <= 1 and m["label"] for m in dr[0]["marks"])
    key = dr[0]["key"]
    # changed from the page: kept as the viewer keeps them
    put = [{"x": 0.25, "y": 0.5, "label": "  출혈   — 작은  점 "}, {"x": 1.7, "y": -0.2, "label": "가장자리"},
           {"x": "bad", "y": 0.1, "label": "버림"}, {"y": 0.3}]
    want = [{"x": 0.25, "y": 0.5, "label": "출혈 — 작은 점"}, {"x": 1.0, "y": 0.0, "label": "가장자리"}]
    assert c.post(API + "sample_marks", {"key": key, "marks": put}) == {"marks": want}
    assert SampleLibrary(c.settings.library).marks(lib.photos("당뇨망막병증")[0]) == want
    assert c.get(API + "sample_photos?disease=당뇨망막병증")["photos"][0]["marks"] == want
    # at most 12 (① … ⑫); all taken off stays taken off (not filled again with the draft)
    many = [{"x": i / 20, "y": 0.5, "label": f"{i}"} for i in range(15)]
    assert [m["label"] for m in c.post(API + "sample_marks", {"key": key, "marks": many})["marks"]] == [str(i) for i in range(12)]
    assert c.post(API + "sample_marks", {"key": key, "marks": []}) == {"marks": []}
    assert c.post(API + "restore_samples")["n"] == 0
    assert c.get(API + "sample_photos?disease=당뇨망막병증")["photos"][0]["marks"] == []
    # only the library's own photos; marks a list
    assert c.raw(API + "sample_marks", {"key": "../fundus.db", "marks": []})[0] == 404
    assert c.raw(API + "sample_marks", {"key": "당뇨망막병증/없는.jpg", "marks": []})[0] == 404
    assert c.raw(API + "sample_marks", {"key": key, "marks": "①"})[0] == 400
    assert c.raw(API + "sample_marks", {"key": key})[0] == 400


# -- 환자 화면 · 대기실 화면 --------------------------------------------------------------------------------
def test_the_patient_screen_is_told_what_the_doctor_shows(c):
    row = _photo(c, pinned=None)
    path = API + "screen"
    assert c.get(path + "?ch=7&since=0&wait=0.2") == {"seq": 0, "state": None}          # (nothing yet)
    st = {"kind": "photo", "id": row["id"], "pins": [[10, 20], [30.5, 40]], "view": [2, 0.4, 0.6, False],
          "words": "김민수"}
    seq = c.post(path, {"ch": "7", "state": st})["seq"]
    got = c.get(path + "?ch=7&since=0")
    assert got == {"seq": seq, "state": {"kind": "photo", "id": row["id"], "pins": [[10.0, 20.0], [30.5, 40.0]],
                                         "view": [2.0, 0.4, 0.6, False]}}                 # (numbers only)
    t0 = time.time()
    assert c.get(path + f"?ch=7&since={seq}&wait=0.3") == {"seq": seq, "state": None}
    assert time.time() - t0 >= 0.25
    # a screen waiting is answered as soon as the doctor's page shows something else
    later = threading.Timer(0.4, lambda: c.post(path, {"ch": "7", "state": {"kind": "none"}}))
    later.start()
    t0 = time.time()
    got = c.get(path + f"?ch=7&since={seq}")
    later.join()
    assert got == {"seq": seq + 1, "state": {"kind": "none"}} and 0.3 < time.time() - t0 < 10
    # 설명 모드's scene: a picture
    ok, jpg = cv2.imencode(".jpg", np.full((40, 60, 3), 128, np.uint8))
    status, data, _ = c.raw(API + "screen_post?ch=7", jpg.tobytes(), headers={"Content-Type": "image/jpeg"})
    assert status == 200
    assert c.get(path + f"?ch=7&since={got['seq']}")["state"] == {"kind": "picture"}
    status, data, head = c.raw(API + "screen_picture?ch=7")
    assert status == 200 and data == jpg.tobytes() and head["Content-Type"] == "image/jpeg"
    assert c.raw(API + "screen_post?ch=7", b"GIF89a", headers={"Content-Type": "image/gif"})[0] == 400
    # other screens are other screens; nothing but a photo or nothing is passed on
    assert c.raw(API + "screen_picture?ch=8")[0] == 404
    c.post(path, {"ch": "8", "state": {"kind": "html", "html": "<b>x</b>"}})
    assert c.get(path + "?ch=8&since=0")["state"] == {"kind": "none"}
    c.post(path, {"ch": "../8", "state": {"kind": "photo", "id": "x"}})
    assert c.get(path + "?ch=8&since=1&wait=0")["state"] == {"kind": "none"}             # ("../8" is "8")


def test_the_waiting_room(c):
    c.settings.clinic_name = "  밝은눈 안과 "
    got = c.get(API + "waiting")
    assert got["slide_ms"] == 9000 and got["clinic"] == "밝은눈 안과"
    slides = X.waiting_slides()
    assert len(got["slides"]) == len(slides) >= 6
    assert got["slides"][0]["title"].startswith("한 번에 망막의 약 ") and got["slides"][-1]["title"] == "안저 검사, 언제 받나요?"
    for s in got["slides"]:
        assert s["note"] and s["text"] and len(s["text"]) <= 201
    first = _picture(c, API + "waiting_picture?i=0")
    assert [first.shape[1], first.shape[0]] == got["slides"][0]["size"]
    assert c.raw(API + f"waiting_picture?i={len(slides)}")[0] == 404


def test_the_waiting_room_is_the_viewers():
    _qt()
    from fundusview.ui import waiting_room as WR

    theirs, mine = WR.slides(), X.waiting_slides()
    assert [(s.title, s.text, s.note, s.accent) for s in theirs] == [
        (s["title"], s["text"], s["note"], s["accent"]) for s in mine]
    assert all(np.array_equal(a.picture, b["picture"]) for a, b in zip(theirs, mine))
    assert X.SLIDE_MS == WR.SLIDE_MS and X.SHOWN == WR.SHOWN and X.WAITING_NOTE == WR.NOTE


# -- the files of the page -------------------------------------------------------------------------------
def test_the_web_tools_do_without_qt():
    code = ("import sys, fundusview.webtools.explain; "
            "bad = [m for m in sys.modules if m.startswith('PySide6') or m.startswith('fundusview.ui')]; "
            "print(bad); sys.exit(1 if bad else 0)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                         cwd=str(Path(X.__file__).parents[2]))
    assert out.returncode == 0, out.stdout + out.stderr


def test_the_page_files(c):
    names = ("t_explain.js", "t_explain_paint.js", "t_explain_screen.js", "t_explain_screen.html", "t_explain.css")
    for name in names:
        status, data, _ = c.raw(f"/web/{name}")
        assert status == 200 and data == (WEB / name).read_bytes(), name
    js = (WEB / "t_explain.js").read_text(encoding="utf-8")
    for fn in ("mode", "handout", "sight", "disease", "samples", "patient_screen", "waiting", "register_sample",
               "restore_samples"):
        assert re.search(rf"^export (async )?function {fn}\(ctx[,)]", js, re.M), fn


# -- the page ------------------------------------------------------------------------------------------
BROWSER = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], ref = process.argv[3], id = process.argv[4], day = process.argv[5];
  const out = {errors: [], steps: []};
  const b = await chromium.launch();
  const ctx = await b.newContext({viewport: {width: +process.argv[6], height: +process.argv[7]}, deviceScaleFactor: 1});
  const page = await ctx.newPage();
  page.on('pageerror', e => out.errors.push(e.message));
  const step = s => out.steps.push(s);
  const closeTop = async () => {
    await page.evaluate(() => { const s = [...document.querySelectorAll('.sheet.tw')].pop(); s?.querySelector('.sheet-head .x')?.click(); });
    await page.waitForTimeout(200);
  };
  const entry = async label => {
    await page.click('[data-key="explain"] .caret');
    await page.waitForSelector('#menu:not([hidden])');
    await page.click(`#menu button:has-text("${label}")`);
  };
  // a canvas with something drawn in it (not all one colour)
  const drawn = sel => page.$eval(sel, c => {
    const g = c.getContext('2d'), d = g.getImageData(0, 0, c.width, c.height).data;
    let lo = 255, hi = 0;
    for (let i = 0; i < d.length; i += 4 * 97) { const v = d[i] + d[i + 1] + d[i + 2]; lo = Math.min(lo, v); hi = Math.max(hi, v); }
    return hi - lo > 60;
  });
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick(`#ptable tbody tr[data-ref="${ref}"]`);
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click(`button:text-is("${day}")`);
    await page.waitForTimeout(400);
    await page.click(`.th[data-id="${id}"]`);
    await page.waitForTimeout(600);
    out.exports = await page.evaluate(async () => Object.keys(await import('/web/t_explain.js')).sort());
    // 진료실 설명 모드 (F5): every scene, ← → and Esc
    await page.keyboard.press('F5');
    await page.waitForSelector('.xp-mode .xp-scene-btn');
    await page.waitForTimeout(1200);
    out.scenes = await page.$$eval('.xp-scene-btn', t => t.map(x => x.textContent));
    out.photoDrawn = await drawn('.xp-scene:not([hidden]) canvas');
    out.pinWords = await page.$$eval('.xp-scene:not([hidden]) .xp-explain-side .xp-big', t => t.map(x => x.textContent));
    for (let i = 1; i < out.scenes.length; i++) {
      await page.keyboard.press('ArrowRight');
      await page.waitForTimeout(1800);
    }
    out.lastOn = await page.$eval('.xp-scene-btn.on', e => e.textContent);
    await page.keyboard.press('ArrowLeft');
    await page.waitForTimeout(400);
    await page.click('.xp-scene-btn:has-text("질환 설명")');
    await page.waitForTimeout(1500);
    out.diseaseDrawn = await drawn('.xp-scene:not([hidden]) .xp-dpanel canvas');
    await page.click('.xp-scene:not([hidden]) .xp-explain-list button:has-text("당뇨망막병증")');
    await page.click('.xp-scene:not([hidden]) .seg button[data-value="mechanism"]');
    await page.waitForTimeout(2500);
    out.mechanismDrawn = await drawn('.xp-scene:not([hidden]) .xp-dpanel canvas');
    step('mode');
    await page.keyboard.press('Escape');
    await page.waitForTimeout(500);
    out.modeLeft = await page.$$eval('.xp-mode', t => t.length);
    // 환자용 한 장 요약
    await entry('환자용 한 장 요약');
    await page.waitForSelector('.xp-split select');
    await page.selectOption('.xp-split select', '당뇨망막병증');
    await page.waitForTimeout(2500);
    out.handoutDrawn = await drawn('.sheet.tw .xp-split canvas');
    out.handoutButtons = await page.$$eval('.sheet.tw .sheet-foot button', t => t.map(x => x.textContent));
    await closeTop();
    step('handout');
    // 환자가 보는 모습
    await entry('환자가 보는 모습');
    await page.waitForSelector('.xp-split');
    await page.waitForTimeout(2000);
    out.sightDrawn = await drawn('.sheet.tw .xp-split canvas');
    await closeTop();
    step('sight');
    // 질환 설명 그림: 질환 샘플과 비교 on its tab 기전 (the stage's picture over the 기전, 0.13.44)
    await entry('질환 설명 그림');
    await page.waitForSelector('.xp-samples .xp-pages .xp-dpanel:not([hidden])');
    await page.waitForTimeout(2500);
    out.panelDrawn = await drawn('.xp-pages .xp-dpanel canvas');
    out.panelTab = await page.$eval('.xp-samples .xp-tabs button.on', e => e.textContent);
    await closeTop();
    step('disease');
    // 질환 샘플과 비교: the diseases in a row at the top, the sample photo with its numbers
    await entry('질환 샘플과 비교');
    await page.waitForSelector('.xp-samples .xp-tile');
    await page.waitForTimeout(2500);
    out.diseases = await page.$$eval('.xp-samples .xp-tile', t => t.length);
    out.sampleTab = await page.$eval('.xp-samples .xp-tabs button.on', e => e.textContent);
    out.sampleDrawn = await drawn('.xp-pages .ip-canvas');
    await closeTop();
    step('samples');
    // 환자 화면: turned on, the patient's page shows the photo
    await entry('환자 화면');
    await page.waitForSelector('.xp-form');
    await page.click('.xp-form .chk input');
    await page.waitForTimeout(800);
    const p2 = await ctx.newPage();
    p2.on('pageerror', e => out.errors.push('screen: ' + e.message));
    await p2.goto(base + '/web/t_explain_screen.html?ch=1');
    await p2.waitForTimeout(3000);
    out.screenDrawn = await p2.$eval('#xpsCanvas', c => {
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let n = 0; for (let i = 0; i < d.length; i += 4 * 53) if (d[i] > 60) n++; return n > 50;
    });
    await closeTop();
    step('screen');
    // 대기실 화면
    await entry('대기실 화면');
    await page.waitForSelector('.xp-waiting', {timeout: 60000});
    await page.waitForTimeout(1000);
    out.waitingOpen = await page.$$eval('.xp-waiting', t => t.length);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(400);
    out.waitingLeft = await page.$$eval('.xp-waiting', t => t.length);
    const p3 = await ctx.newPage();
    p3.on('pageerror', e => out.errors.push('tv: ' + e.message));
    await p3.goto(base + '/web/t_explain_screen.html?waiting=1');
    await p3.waitForTimeout(2500);
    out.tvTitle = await p3.title();
    step('waiting');
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


@pytest.mark.parametrize("size", [(1366, 900), (390, 844)])
def test_the_page_explains(c, web_browser, size):
    row = _photo(c)
    out = web_browser(BROWSER, c.base, str(row["patient_ref"]), str(row["id"]), row["exam_date"], *map(str, size))
    assert not out["errors"], out
    assert {"mode", "handout", "sight", "disease", "samples", "patient_screen", "waiting", "register_sample",
            "restore_samples"} <= set(out["exports"])
    assert out["scenes"] == ["①  사진 · 표시한 곳", "②  초광각 vs 일반", "③  예전 사진과 비교", "④  질환 설명",
                             "⑤  환자가 보는 모습"]                       # (no 3D 안구 — 0.13.42)
    assert out["photoDrawn"] and out["lastOn"] == out["scenes"][-1] and out["modeLeft"] == 0
    assert out["pinWords"][0] == "오른쪽 눈  ·  2025-10-14  ·  컬러" and any("출혈" in t for t in out["pinWords"])
    assert out["diseaseDrawn"] and out["mechanismDrawn"]
    assert out["handoutDrawn"] and out["handoutButtons"] == ["PDF로 저장…", "인쇄…"]
    assert out["sightDrawn"] and out["panelDrawn"] and out["panelTab"] == "기전"
    assert out["diseases"] >= 10 and out["sampleTab"] == "사진" and out["sampleDrawn"]
    assert out["screenDrawn"] and out["waitingOpen"] == 1 and out["waitingLeft"] == 0 and out["tvTitle"] == "대기실 화면"


WIDE_AND_SAMPLES = r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], ref = process.argv[3], id = +process.argv[4], day = process.argv[5], narrowId = +process.argv[6];
  const out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}, deviceScaleFactor: 1});
  page.on('pageerror', e => out.errors.push(e.message));
  const api = path => page.evaluate(p => fetch('/api/tool/explain/' + p).then(r => r.json()), path);
  const D = encodeURIComponent('당뇨망막병증');
  const marksNow = async () => (await api('sample_photos?disease=' + D)).photos[0].marks;
  const opened = () => page.$eval('.xp-wide', e => +e.dataset.open);
  // the wide scene's photo: how bright it is, and how many of its pixels are the yellow 45° line
  const look = () => page.$eval('.xp-scene:not([hidden]) canvas', c => {
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    let sum = 0, yellow = 0;
    for (let i = 0; i < d.length; i += 4) {
      sum += d[i] + d[i + 1] + d[i + 2];
      if (d[i] > 230 && d[i + 1] > 195 && d[i + 1] < 245 && d[i + 2] < 60) yellow++;
    }
    return {mean: sum / (d.length / 4), yellow};
  });
  // where the sample's mark k is on the screen: its number beside the place
  const badge = k => page.evaluate(async k => {
    const PT = await import('/web/t_explain_paint.js');
    const s = document.querySelector('.xp-samples').xp, p = s.pSample, m = s.marks[k];
    const r = p.canvas.getBoundingClientRect(), [x, y] = p.toScreen(m.x * p.W, m.y * p.H), [dx, dy] = PT.markOffset(m.x, m.y, k);
    return [r.left + x + dx, r.top + y + dy];
  }, k);
  const answer = async text => {
    await page.waitForSelector('#dlgAsk[open]');
    out.asked.push(await page.$eval('#dlgAsk [data-title]', e => e.textContent));
    await page.fill('#dlgAsk [data-input]', text);
    await page.click('#dlgAsk button[value="ok"]');
    await page.waitForTimeout(800);
  };
  const tipText = () => page.$eval('.xp-tipbox', e => e.hidden ? '' : e.textContent);
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick(`#ptable tbody tr[data-ref="${ref}"]`);
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);
    await page.click(`button:text-is("${day}")`);
    await page.waitForTimeout(400);
    await page.click(`.th[data-id="${id}"]`);
    await page.waitForTimeout(600);
    // 초광각 vs 일반: the 45° field opening out to the whole photo, the yellow line staying
    await page.keyboard.press('F5');
    await page.waitForSelector('.xp-mode .xp-scene-btn');
    await page.waitForTimeout(800);
    await page.click('.xp-scene-btn:has-text("초광각")');
    await page.waitForTimeout(200);
    out.open0 = await opened();
    out.look0 = await look();
    await page.waitForTimeout(1500);
    out.openMid = await opened();
    await page.waitForFunction(() => document.querySelector('.xp-wide').dataset.open === '1.000', null, {timeout: 6000});
    out.look1 = await look();
    out.buttons = await page.$$eval('.xp-wide .xp-bigbtn', t => t.map(x => x.textContent));
    await page.click('.xp-wide .xp-bigbtn >> nth=1');                       // 일반 안저카메라로 찍으면: back to 45°
    await page.waitForFunction(() => document.querySelector('.xp-wide').dataset.open === '0.000', null, {timeout: 6000});
    out.lookBack = await look();
    await page.keyboard.press('Escape');
    await page.waitForTimeout(500);
    // opened on a scene (the toolbar's 광각 비교): only for a wide-field photo, else said why
    out.wideOpens = await page.evaluate(async id => {
      const m = await import('/web/t_explain.js');
      const said = [];
      const ctx = {say: t => said.push(t), toast: t => said.push(t)};
      const w = await m.mode(ctx, {id, scene: 'wide'});
      const on = document.querySelector('.xp-scene-btn.on')?.textContent;
      w?.close?.();
      return {on, opened: !!w};
    }, id);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(400);
    out.wideRefused = await page.evaluate(async id => {
      const m = await import('/web/t_explain.js');
      const said = [];
      const w = await m.mode({say: t => said.push(t), toast: t => said.push(t)}, {id, scene: 'wide'});
      return {w: w === null, said, modes: document.querySelectorAll('.xp-mode').length};
    }, narrowId);
    // 질환 샘플과 비교 (Ctrl+D): the diseases in a row, a disease's photos under it with the mouse on it
    await page.keyboard.press('Control+d');
    await page.waitForSelector('.xp-samples .xp-tile');
    await page.waitForTimeout(1500);
    await page.hover('.xp-tile[data-name="당뇨망막병증"]');
    await page.waitForTimeout(400);
    out.drop = await page.$$eval('.xp-droplist:not([hidden]) .xp-dropphoto', t => t.length);
    await page.click('.xp-tile[data-name="당뇨망막병증"]');
    await page.waitForTimeout(1500);
    out.on = await page.$eval('.xp-tile.on', e => e.dataset.name);
    const before = await marksNow();
    out.before = before;
    // the mouse on number ①: its name and words beside it
    const [bx, by] = await badge(0);
    await page.mouse.move(bx, by);
    await page.waitForTimeout(300);
    out.markTip = await tipText();
    await page.mouse.move(5, 5);
    await page.waitForTimeout(200);
    out.markTipGone = await tipText();
    // the titles over the photo: 지금 단계 · 증상 · 어떤 병인가요 · 치료 · 관리 — the mouse on one shows its words
    out.titles = await page.$$eval('.xp-wt:not([hidden])', t => t.map(x => x.textContent));
    await page.hover('.xp-wt >> nth=1');
    await page.waitForTimeout(300);
    out.wordTip = await tipText();
    // 샘플 관리 ▾ → 병변 편집: add · drag · rename · delete, kept on the server
    await page.click('.xp-manage');
    await page.waitForSelector('#menu:not([hidden])');
    out.manage = await page.$$eval('#menu button', t => t.map(x => x.textContent));
    await page.click('#menu button:has-text("병변 편집")');
    await page.waitForTimeout(300);
    out.editing = await page.$eval('.xp-pages .ip-canvas', c => c.classList.contains('xp-editing'));
    out.asked = [];
    const free = await page.evaluate(() => {
      const s = document.querySelector('.xp-samples').xp, p = s.pSample, r = p.canvas.getBoundingClientRect();
      const near = (X, Y) => s.marks.some(m => { const [x, y] = p.toScreen(m.x * p.W, m.y * p.H); return Math.hypot(X - x, Y - y) < 60; });
      for (const [fx, fy] of [[0.5, 0.5], [0.3, 0.6], [0.7, 0.4], [0.4, 0.3], [0.6, 0.7]]) {
        const [x, y] = p.toScreen(fx * p.W, fy * p.H);
        if (!near(x, y)) return [r.left + x, r.top + y];
      }
      return null;
    });
    await page.mouse.click(free[0], free[1]);
    await answer('새 병변 — 시험으로 찍은 곳');
    out.added = await marksNow();
    const k = out.added.length - 1;
    const [ax, ay] = await badge(k);
    await page.mouse.move(ax, ay);
    await page.mouse.down();
    await page.mouse.move(ax + 20, ay + 15, {steps: 4});
    await page.mouse.move(ax + 40, ay + 30, {steps: 4});
    await page.mouse.up();
    await page.waitForTimeout(800);
    out.moved = await marksNow();
    const [cx, cy] = await badge(k);
    await page.mouse.dblclick(cx, cy);
    await answer('바뀐 이름');
    out.renamed = (await marksNow())[k];
    const [dx, dy] = await badge(k);
    await page.mouse.click(dx, dy, {button: 'right'});
    await page.waitForSelector('#menu:not([hidden])');
    out.markMenu = await page.$$eval('#menu button', t => t.map(x => x.textContent));
    await page.click('#menu button:has-text("이 병변 표시 삭제")');
    await page.waitForTimeout(800);
    out.after = await marksNow();
    // 기전: the stage's picture over the 기전, the stage from 진행 단계 ▾
    await page.click('.xp-tabs button[data-value="explain"]');
    await page.waitForTimeout(2500);
    out.stages = await page.$$eval('.xp-stage-pick option', t => t.map(x => x.textContent));
    out.stageShown = await page.$eval('.xp-stage-row', e => e.offsetParent !== null);
    out.stepsHidden = await page.$$eval('.xp-step', t => t.every(x => x.offsetParent === null));
    out.tall = await page.evaluate(() => { const c = document.querySelector('.xp-samples').xp.explain.canvas; return c && [c.width, c.height]; });
    // (0.13.78) as wide as its pane, from the top; the wheel takes it down
    const fitNow = () => page.evaluate(() => {
      const v = document.querySelector('.xp-samples').xp.explain.view, [vw, vh] = v._size(), r = v.el.getBoundingClientRect();
      return {wide: v.W * v.s / vw, tall: v.H * v.s > vh + 1, ty: v.ty, x: r.left + r.width / 2, y: r.top + r.height / 2};
    });
    out.fit0 = await fitNow();
    await page.mouse.move(out.fit0.x, out.fit0.y);
    await page.mouse.wheel(0, 240);
    await page.waitForTimeout(300);
    out.fit1 = await fitNow();
    await page.selectOption('.xp-stage-pick', {index: 3});
    await page.waitForTimeout(2000);
    out.stageWord = await page.$eval('.xp-wt', e => e.textContent);
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


def test_the_wide_field_opens_out_and_the_samples_carry_their_marks(c, web_browser):
    """설명 모드's 초광각 vs 일반 (0.13.42): the shade with the 45° hole opens out to the whole photo and comes back,
    the yellow line staying; opened on that scene only for a wide-field photo. 질환 샘플과 비교 (0.13.44): the
    diseases in a row (the mouse on one: its photos), the numbers on the real sample photo (the mouse on one: its
    words), 병변 편집 (add · drag · rename · delete, kept on the server), the titles' words, the 기전 tab."""
    row = _photo(c)
    narrow_one = next(r for p in c.db.list_patients() for r in c.db.images_for_patient(p["id"])
                      if not FC.worth_showing(photos.camera(r)))
    out = web_browser(WIDE_AND_SAMPLES, c.base, str(row["patient_ref"]), str(row["id"]), row["exam_date"],
                      str(narrow_one["id"]))
    assert not out["errors"], out
    # the 45° field first, then the whole photo — brighter, the yellow line there all the time — and back
    assert out["open0"] < 0.2 and 0.05 < out["openMid"] < 1 and out["look1"]["mean"] > out["look0"]["mean"] + 5
    assert min(out["look0"]["yellow"], out["look1"]["yellow"], out["lookBack"]["yellow"]) > 200
    assert abs(out["lookBack"]["mean"] - out["look0"]["mean"]) < 3
    assert out["buttons"][0].startswith("이 장비") and out["buttons"][1] == "일반 안저카메라로 찍으면 (45°)"
    assert out["wideOpens"] == {"on": "②  초광각 vs 일반", "opened": True}
    assert out["wideRefused"] == {"w": True, "modes": 0, "said": [
        "광각 비교 — 초광각으로 찍은 사진에서만 볼 수 있습니다 (이 사진은 일반 화각)"] * 2}
    # the samples: the photos under a disease, the numbers' words
    assert out["drop"] == 3 and out["on"] == "당뇨망막병증"
    first = out["before"][0]["label"]
    name, _, more = first.partition(" — ")
    assert out["markTip"] == "① " + name + more and out["markTipGone"] == ""
    assert [t.split(" — ")[0] for t in out["titles"]] == ["지금 단계", "증상 ▾", "어떤 병인가요 ▾", "치료 · 관리 ▾"]
    assert out["wordTip"].startswith("증상") and len(out["wordTip"]) > 20
    # 병변 편집
    assert out["manage"] == ["사진 추가…", "보고 있는 사진을 샘플로", "설명 고치기…", "이 샘플 삭제…", "병변 편집"] and out["editing"]
    assert out["asked"] == ["병변 추가", "병변 이름"]
    assert out["added"][:-1] == out["before"] and out["added"][-1]["label"] == "새 병변 — 시험으로 찍은 곳"
    k = len(out["before"])
    assert out["moved"][k]["x"] > out["added"][k]["x"] + 0.02 and out["moved"][k]["y"] > out["added"][k]["y"] + 0.02
    assert out["moved"][:k] == out["before"]
    assert out["renamed"]["label"] == "바뀐 이름" and out["markMenu"] == ["이름 바꾸기…", "이 병변 표시 삭제"]
    assert out["after"] == out["before"]
    # 기전
    assert out["stages"] == [s.name for s in D.find("당뇨망막병증").stages] and out["stageShown"] and out["stepsHidden"]
    assert out["tall"][1] > out["tall"][0]                         # (the stage's picture over the 기전)
    f0, f1 = out["fit0"], out["fit1"]                              # (as wide as the pane, from its top; the wheel: down)
    assert 0.97 < f0["wide"] < 0.99 and f0["tall"] and f0["ty"] == 0 and f1["ty"] < -100 and f1["wide"] == f0["wide"]
    assert out["stageWord"] == f"지금 단계 — {out['stages'][3]} ▾"


def test_the_patient_screen_follows_the_doctors_zoom_and_comes_back_after_a_reload(c, web_browser):
    """환자 화면 left on is on again when the doctor's page is opened again (app.js at start), and the
    patient's screen is told where the doctor's view of the photo is: fitted, then zoomed in (app.js
    viewState: zoom × the fit, the centre as fractions of the photo)."""
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  const told = () => page.evaluate(() => fetch('/api/tool/explain/screen?ch=5&since=0').then(r => r.json()));
  try {
    await page.goto(base + '/');
    await page.evaluate(() => localStorage.setItem('fv-patient-screen', JSON.stringify({on: true, ch: '5'})));
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr:has-text("김민수")');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell canvas').length > 0);
    await page.waitForTimeout(1800);
    out.fitted = (await told()).state;
    const box = await (await page.$('#simple .cell canvas')).boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    for (let i = 0; i < 4; i++) { await page.mouse.wheel(0, -240); await page.waitForTimeout(80); }
    await page.waitForTimeout(1800);
    out.zoomed = (await told()).state;
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", c.base)
    assert not out["errors"], out["errors"]
    f, z = out["fitted"], out["zoomed"]
    assert f["kind"] == "photo" and f["view"][3] is True and abs(f["view"][0] - 1) < 0.01
    assert z["kind"] == "photo" and z["id"] == f["id"] and z["view"][3] is False and z["view"][0] > 1.5
    assert 0 < z["view"][1] < 1 and 0 < z["view"][2] < 1
