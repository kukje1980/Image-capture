"""0.13.88 — 어느 사진에?: a photo's 삭제 · 수정 · 내보내기 · DICOM 전송 · 다른 환자로 옮기기 · 즐겨찾기 ask which photos
they are for (이 사진만 · 고른 사진 N장 · 전체 N장), and 사진 정보 수정 writes several photos at once: the others get the
fields changed in the window, and only those (edits.edit_images — the viewer and the web page alike)."""
import os

import pytest

from fundusview import edits
from fundusview.db import Database
from fundusview.models import ExtractedMeta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _library(tmp_path):
    db = Database(tmp_path / "x.db")
    a = db.upsert_patient(ExtractedMeta(patient_id="A1", name="홍길동", birth_date="1960-01-02"))
    ids = [db.insert_image(patient_ref=a, file_path=f"f{i}", sha256=f"s{i}", exam_date="2026-01-0" + str(i),
                           laterality=eye, note=f"n{i}") for i, eye in ((1, "OD"), (2, "OS"), (3, "OD"))]
    db.insert_image(patient_ref=None, file_path="u", sha256="u", exam_date="2026-02-01", laterality="OS")
    return db, a, ids


def test_edit_images_writes_only_what_changed_to_the_other_photos(tmp_path):
    db, a, (one, two, three) = _library(tmp_path)
    # the patient of the first photo changed to a new one: every photo goes with it — their own eye · note stay
    ref = edits.edit_images(db, one, [two, three], ["patient_id", "name", "exam_date"],
                            patient_id="B2", name="김철수", birth_date="", sex=None, exam_date="2026-03-03",
                            exam_time="", laterality="OD", modality=None, note="n1")
    b = db.find_patient("B2")
    assert ref == b["id"] and b["name"] == "김철수"
    for i in (one, two, three):
        assert db.get_image(i)["patient_ref"] == b["id"] and db.get_image(i)["exam_date"] == "2026-03-03"
    assert db.get_image(two)["laterality"] == "OS" and db.get_image(two)["note"] == "n2"
    assert db.get_image(three)["note"] == "n3" and not db.images_for_patient(a)
    # the eye changed on the first photo, nothing else: the others keep theirs; a note changed goes to all
    edits.edit_images(db, one, [two, three], ["laterality", "note"], patient_id="B2", name="김철수", birth_date="",
                      sex=None, exam_date="2026-03-03", exam_time="", laterality="OS", modality=None, note="재촬영")
    assert [db.get_image(i)["laterality"] for i in (one, two, three)] == ["OS", "OS", "OS"]
    assert all(db.get_image(i)["note"] == "재촬영" for i in (one, two, three))
    # nothing changed: the others are left as they are (the first is written as the window says)
    edits.edit_images(db, one, [two], [], patient_id="B2", name="김철수", birth_date="", sex=None,
                      exam_date="2026-03-03", exam_time="", laterality="OD", modality=None, note="재촬영")
    assert db.get_image(one)["laterality"] == "OD" and db.get_image(two)["laterality"] == "OS"
    # a name changed with the patient kept: that patient's record; an unassigned photo among the others stays so
    u = next(r["id"] for r in db.images_for_patient(None))
    edits.edit_images(db, one, [u], ["name"], patient_id="B2", name="박영희", birth_date="", sex=None,
                      exam_date="2026-03-03", exam_time="", laterality="OD", modality=None, note="재촬영")
    assert db.find_patient("B2")["name"] == "박영희" and db.get_image(u)["patient_ref"] is None
    # the first photo among the others, a photo that is gone: skipped
    edits.edit_images(db, one, [one, 9999], ["note"], patient_id="B2", name="박영희", birth_date="", sex=None,
                      exam_date="2026-03-03", exam_time="", laterality="OD", modality=None, note="x")
    assert db.get_image(one)["note"] == "x"
    db.close()


def test_the_web_page_edits_several_photos_at_once(web_library):
    db, web, _, _ = web_library
    p = max(db.list_patients(), key=lambda r: len(db.images_for_patient(r["id"])))
    rows = db.images_for_patient(p["id"])
    assert len(rows) >= 2
    first, rest = rows[0], [r["id"] for r in rows[1:]]
    eyes = {r["id"]: r["laterality"] for r in rows}
    out = web.edit_image(first["id"], {"patient_id": p["patient_id"], "name": p["name"], "birth_date": p["birth_date"] or "",
                                       "sex": p["sex"] or "", "exam_date": first["exam_date"], "exam_time": first["exam_time"] or "",
                                       "laterality": first["laterality"] or "", "modality": first["modality"] or "",
                                       "note": "여러 장", "also": rest + [first["id"], "x", 999999], "changed": ["note", "bogus"]})
    assert out["n"] == len(rows) and out["photo"]["note"] == "여러 장"
    for r in rows:
        now = db.get_image(r["id"])
        assert now["note"] == "여러 장" and now["laterality"] == eyes[r["id"]]
    # without ``also`` as before: one photo, n 1
    out = web.edit_image(first["id"], {"note": "하나"})
    assert out["n"] == 1 and db.get_image(rest[0])["note"] == "여러 장"


@pytest.fixture()
def window(tmp_path, demo_dir, import_and_wait):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    w.show()
    import_and_wait(app, w, [demo_dir])
    try:
        yield app, w, db
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()


def _busiest(db):
    ref = max((p["id"] for p in db.list_patients()), key=lambda r: len(db.images_for_patient(r)))
    return ref, [r["id"] for r in db.images_for_patient(ref)]


def test_the_question_and_the_menu_lines(window, monkeypatch):
    """The options follow the picks; each line of the menu asks with its own words and acts on the answer."""
    from fundusview.ui.main_window import ALL_DATES

    app, w, db = window
    ref, ids = _busiest(db)
    assert len(ids) >= 3
    w._select_patient_ref(ref)
    w.show_simple()
    app.processEvents()
    everything = w._listed_ids(ALL_DATES)
    this, other = everything[0], everything[1]
    w._picks, w._default_picks = [other], []
    w._mark_picks()
    opts = w._scope_options(this)
    assert [(o[0], o[2]) for o in opts] == [("this", "이 사진만"), ("picked", "고른 사진 1장"), ("all", f"전체 {len(everything)}장")]
    assert opts[1][1] == [other] and opts[2][1] == everything
    # every photo picked: 고른 사진 would be 전체 — not offered twice
    w._picks = list(everything)
    assert [o[0] for o in w._scope_options(this)] == ["this", "all"]
    w._picks = [other]
    # each line: its question, then what it does with the photos chosen
    asked, done = [], []
    answer = {"key": "all"}

    def choose(iid, title, text, **kw):
        asked.append((title, text))
        if answer["key"] is None:
            return None
        return next((list(o[1]), o[3], True) for o in w._scope_options(iid) if o[0] == answer["key"])
    monkeypatch.setattr(w, "_ask_scope", choose)
    monkeypatch.setattr(w, "export_photos", lambda ids, *a, **k: done.append(("export", list(ids))))
    monkeypatch.setattr(w, "dicom_send", lambda which, *a, ids=None, **k: done.append(("dicom", which, list(ids))))
    monkeypatch.setattr(w, "move_photos", lambda ids, *a, **k: done.append(("move", list(ids))))
    monkeypatch.setattr(w, "toggle_star", lambda ids, on=None: done.append(("star", list(ids), on)))
    monkeypatch.setattr(w, "_remove_images", lambda ids, *a, **k: done.append(("remove", list(ids), k)))
    monkeypatch.setattr(w, "_edit_image", lambda ids=None: done.append(("edit", list(ids or []))))
    menu = w._build_photo_menu(this)
    acts = {a.text(): a for a in menu.actions() if a.text()}
    for line in ("삭제…", "수정…", "내보내기…", "DICOM 전송…", "다른 환자로 옮기기…", "즐겨찾기"):
        acts[line].trigger()
    assert [t for t, _ in asked] == ["사진 삭제", "사진 정보 수정", "내보내기", "DICOM 전송", "다른 환자로 옮기기", "즐겨찾기"]
    assert done == [("remove", everything, {"label": f"전체 {len(everything)}장", "confirmed": True}),
                    ("edit", everything), ("export", everything), ("dicom", "ids", everything),
                    ("move", everything), ("star", everything, True)]
    # 취소: nothing
    answer["key"], done[:] = None, []
    for line in ("삭제…", "수정…", "내보내기…", "DICOM 전송…", "다른 환자로 옮기기…", "즐겨찾기"):
        acts[line].trigger()
    assert done == []
    # the toolbar's 정보 수정 asks too (the photo on screen)
    answer["key"] = "this"
    w._on_action("edit")
    assert done == [("edit", [w.current["id"]])] and asked[-1][0] == "사진 정보 수정"
    # a starred photo: the line says 해제 and the answer turns the star off
    db.update_image(this, starred=1)
    acts = {a.text(): a for a in w._build_photo_menu(this).actions() if a.text()}
    done[:] = []
    acts["즐겨찾기 해제"].trigger()
    assert done == [("star", [this], False)]


def test_the_edit_window_writes_the_other_photos(window):
    """사진 정보 수정 opened for several photos says so, and ``apply`` gives the others the fields changed."""
    from fundusview.ui.dialogs import ImageDialog

    app, w, db = window
    ref, ids = _busiest(db)
    w._select_patient_ref(ref)
    w.show_simple()
    app.processEvents()
    first, others = ids[0], ids[1:]
    eyes = {i: db.get_image(i)["laterality"] for i in ids}
    dlg = ImageDialog(db, db.get_image(first), w, others=len(others))
    assert dlg.lbl_scope.text().startswith(f"{len(ids)}장에 적용") and dlg.changed() == []
    dlg.note.setText("함께 고침")
    dlg.exam_time.setText("10:20:30")
    assert dlg.changed() == ["exam_time", "note"]
    dlg.apply(others)
    for i in ids:
        row = db.get_image(i)
        assert row["note"] == "함께 고침" and row["exam_time"] == "10:20:30" and row["laterality"] == eyes[i]
    # one photo: no line about others
    one = ImageDialog(db, db.get_image(first), w)
    assert not hasattr(one, "lbl_scope")
    one.deleteLater()
    dlg.deleteLater()
