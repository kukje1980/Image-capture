"""0.13.51 — 사진 관리: 지운 사진 (휴지통) · 삭제 되돌리기 · Delete · Ctrl+A · Shift+클릭 · 날짜 책갈피 메뉴 ·
다른 환자로 옮기기 · 환자 합치기 · 환자 삭제의 두 가지 · ★ 즐겨찾기 · 작업 기록."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_trash_restore_move_and_activity_in_the_database(tmp_path):
    from fundusview.db import Database
    from fundusview.models import ExtractedMeta

    db = Database(tmp_path / "x.db")
    a = db.upsert_patient(ExtractedMeta(patient_id="A1", name="홍길동"))
    b = db.upsert_patient(ExtractedMeta(patient_id="B2", name="김철수"))
    one = db.insert_image(patient_ref=a, file_path="f1", sha256="s1", exam_date="2026-01-01",
                          meta_json={"pins": [1]}, starred=1)
    two = db.insert_image(patient_ref=a, file_path="f2", sha256="s2")
    assert db.trash_images([one, 999]) == 1 and db.count_trash() == 1 and db.get_image(one) is None
    t = db.list_trash()[0]
    assert (t["image_id"], t["patient_id"], t["patient_name"], t["exam_date"]) == (one, "A1", "홍길동", "2026-01-01")
    # back with its number, its patient, its marks and its star
    assert db.restore_trash([t["id"]]) == {"restored": [one], "skipped": 0} and db.count_trash() == 0
    row = db.get_image(one)
    assert row["patient_ref"] == a and row["starred"] == 1 and "pins" in row["meta_json"]
    # the patient deleted with its photos: restoring makes the patient again
    assert db.trash_patient(a) == 2 and db.find_patient("A1") is None and db.count_trash() == 2
    out = db.restore_trash([x["id"] for x in db.list_trash()])
    again = db.find_patient("A1")
    assert sorted(out["restored"]) == [one, two] and again is not None and again["name"] == "홍길동"
    assert len(db.images_for_patient(again["id"])) == 2
    # imported again while it was in the trash: nothing doubled
    db.trash_images([two])
    db.insert_image(patient_ref=b, file_path="f2", sha256="s2")
    assert db.restore_trash([db.list_trash()[0]["id"]]) == {"restored": [], "skipped": 1} and db.count_trash() == 0
    # its number taken meanwhile: a new one
    db.trash_images([one])
    taken = db.insert_image(patient_ref=b, file_path="f3", sha256="s3")
    back = db.restore_trash([db.list_trash()[0]["id"]])["restored"]
    assert len(back) == 1 and db.get_image(back[0])["sha256"] == "s1" and db.get_image(taken)["sha256"] == "s3"
    # 완전히 지우기 · 비우기
    db.trash_images(back)
    assert db.purge_trash([db.list_trash()[0]["id"]]) == 1 and db.purge_trash(None) == 0
    # 옮기기
    ids = [r["id"] for r in db.images_for_patient(b)]
    assert db.move_images(ids, again["id"]) == len(ids) and not db.images_for_patient(b)
    assert db.move_images(ids, 12345) == 0                                   # (no such patient)
    assert db.move_images(ids[:1], None) == 1 and db.count_unassigned() == 1
    # 작업 기록
    db.add_activity("사진 삭제", "A1", "홍길동", 2, "100%_x", "PC-1")
    db.add_activity("DICOM 전송", "B2", "김철수", 1)
    rows = db.list_activity()
    assert [r["action"] for r in rows] == ["DICOM 전송", "사진 삭제"] and rows[1]["host"] == "PC-1"
    assert len(db.list_activity(search="100%_")) == 1 and not db.list_activity(search="없는말")
    assert [r["patient_id"] for r in db.list_activity(search="김철")] == ["B2"]
    db.close()


@pytest.fixture()
def window(tmp_path, demo_dir, import_and_wait):
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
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


def _yes(monkeypatch, asked=None):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *x, **k: (asked.append(x[2]) if asked is not None else None) or QMessageBox.StandardButton.Yes))


def _busiest(db):
    """The patient with the most photos: (ref, ids)."""
    ref = max((p["id"] for p in db.list_patients()), key=lambda r: len(db.images_for_patient(r)))
    return ref, [r["id"] for r in db.images_for_patient(ref)]


def test_delete_goes_to_the_trash_and_comes_back(window, monkeypatch):
    app, w, db = window
    ref, ids = _busiest(db)
    w._select_patient_ref(ref)
    w.show_simple()
    app.processEvents()
    asked = []
    _yes(monkeypatch, asked)
    gone = ids[0]
    w._remove_images([gone])
    assert db.get_image(gone) is None and db.count_trash() == 1 and "휴지통" in asked[-1]
    assert not w.btn_undo_trash.isHidden() and "지웠습니다" in w.lbl_status.text()
    assert all(w.thumbs.item(i).data(0x0100) != gone for i in range(w.thumbs.count()))
    # ↩ 삭제 되돌리기
    assert w.undo_trash() == 1 and db.get_image(gone) is not None and db.count_trash() == 0
    assert w.btn_undo_trash.isHidden() and gone in [r["id"] for r in db.images_for_patient(ref)]
    # 파일 → 지운 사진: 복원 · 완전히 지우기 · 비우기
    w._remove_images(ids[:2])
    dlg = w.open_trash(run=False)
    assert dlg.table.rowCount() == 2 and not dlg.b_restore.isEnabled()
    dlg.table.selectRow(0)
    assert dlg.b_restore.isEnabled() and dlg.restore_picked() == 1 and dlg.table.rowCount() == 1
    dlg.table.selectRow(0)
    assert dlg.purge_picked() == 1 and db.count_trash() == 0 and dlg.empty() == 0
    assert len(db.images_for_patient(ref)) == len(ids) - 1
    acts = [r["action"] for r in db.list_activity()]
    assert acts.count("사진 삭제") == 2 and "사진 복원" in acts and "사진 완전히 지우기" in acts
    log = w.open_activity(run=False)
    assert log.table.rowCount() == len(acts)
    log.search.setText("완전히")
    assert log.table.rowCount() == 1


def test_delete_key_ctrl_a_shift_click_and_the_bookmark_menu(window, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent

    from fundusview.ui.main_window import ALL_DATES, MAX_PICKS

    app, w, db = window
    ref, ids = _busiest(db)
    w._select_patient_ref(ref)
    w.show_simple()
    app.processEvents()
    listed = w._listed_ids()
    assert len(listed) >= 2

    def key(k, mod=Qt.KeyboardModifier.NoModifier):
        w.thumbs.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, mod))
        app.processEvents()

    removed = []
    monkeypatch.setattr(w, "_remove_images", lambda x, **k: removed.append(list(x)))
    # Simple's newest OD | OS are not picked by hand: Delete asks for a pick, and removes nothing
    key(Qt.Key.Key_Delete)
    assert removed == [] and "먼저 고르세요" in w.lbl_status.text()
    # Ctrl+A: the photos of this bookmark, picked by hand
    key(Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    want = listed[:MAX_PICKS]
    assert w._hand_picked_ids() == want and w._tab() == "multi"
    key(Qt.Key.Key_Delete)
    assert removed == [want]
    # Shift+클릭: from the photo clicked last to this one
    w.clear_picks()
    order = [w.thumbs.item(i).data(Qt.ItemDataRole.UserRole) for i in range(w.thumbs.count())]
    w._pick_anchor = order[0]
    assert w.pick_range(order[1]) >= 2 and set(order[:2]) <= set(w._hand_picked_ids())
    # 날짜 책갈피 오른쪽 클릭: the whole exam at once
    book = w._books[0]
    menu = w._build_book_menu(book)
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    n = len(w._listed_ids(book))
    assert texts == [f"{book} — 사진 {n}장", "이 날짜 모두 고르기", f"내보내기 — {n}장…", f"DICOM 전송 — {n}장 (PACS)…",
                     f"다른 환자로 옮기기 — {n}장…", f"★ 즐겨찾기 — {n}장", f"삭제 — {n}장…"]
    w.clear_picks()
    menu.actions()[2].trigger()
    assert w._hand_picked_ids() == w._listed_ids(book)[:MAX_PICKS]
    menu.actions()[-1].trigger()
    assert removed[-1] == w._listed_ids(book)
    assert w._build_book_menu(ALL_DATES).actions()[2].text() == "모두 고르기"


def test_move_photos_and_merge_patients(window, monkeypatch):
    from fundusview.ui.manage_dialogs import PatientPickDialog
    from fundusview.ui.patient_list import UNASSIGNED

    app, w, db = window
    people = sorted(db.list_patients(), key=lambda p: -p["n_images"])
    a, b = people[0], people[1]
    w._select_patient_ref(a["id"])
    w.show_simple()
    app.processEvents()
    ids = [r["id"] for r in db.images_for_patient(a["id"])]
    nb = b["n_images"]
    assert w.move_photos(ids[:2], b["id"]) == 2
    assert len(db.images_for_patient(b["id"])) == nb + 2 and not set(ids[:2]) & set(w._picks)
    assert "옮겼습니다" in w.lbl_status.text() and db.list_activity()[0]["action"] == "사진 옮기기"
    assert w.move_photos(ids[2:3], UNASSIGNED) == 1 and db.count_unassigned() >= 1
    # the window that asks: found by ID, the patient itself left out, 미분류 and a new patient offered
    dlg = PatientPickDialog(db, None, exclude=a["id"], allow_unassigned=True, allow_new=True)
    assert a["id"] not in dlg.refs and dlg.refs[0] == UNASSIGNED and not dlg.b_ok.isEnabled()
    dlg.search.setText(b["patient_id"])
    assert dlg.refs == [b["id"]] and dlg.picked() == b["id"] and dlg.b_ok.isEnabled()
    dlg.new_id.setText("NEW-77")
    dlg.new_name.setText("새 환자")
    dlg._make_new()
    assert dlg.ref == db.find_patient("NEW-77")["id"]
    # 환자 합치기: the one on screen and another — the one kept has all the photos
    total = len(db.images_for_patient(a["id"])) + len(db.images_for_patient(b["id"]))
    assert w.merge_patient(b["id"], keep=b["id"]) == b["id"]
    assert db.get_patient(a["id"]) is None and len(db.images_for_patient(b["id"])) == total
    assert w._patient_ref == b["id"] and db.list_activity()[0]["action"] == "환자 합치기"
    assert not w.patient_list.btn_merge.isHidden()


def test_patient_delete_keeps_or_trashes_the_photos(window, monkeypatch):
    app, w, db = window
    people = sorted(db.list_patients(), key=lambda p: -p["n_images"])
    a, b = people[0], people[1]
    how = []
    monkeypatch.setattr(w, "_ask_delete_patient", lambda p, n: how[-1])
    w._select_patient_ref(a["id"])
    how.append(None)
    w._delete_patient()
    assert db.get_patient(a["id"]) is not None                             # 취소
    before = db.count_unassigned()
    how.append("keep")
    w._delete_patient()
    assert db.get_patient(a["id"]) is None and db.count_unassigned() == before + a["n_images"]
    assert db.count_trash() == 0
    w._select_patient_ref(b["id"])
    how.append("trash")
    w._delete_patient()
    assert db.get_patient(b["id"]) is None and db.count_trash() == b["n_images"]
    assert not w.btn_undo_trash.isHidden()
    assert w.undo_trash() == b["n_images"]                                  # the patient comes back with them
    again = db.find_patient(b["patient_id"])
    assert again is not None and len(db.images_for_patient(again["id"])) == b["n_images"]
    acts = [r["action"] for r in db.list_activity()]
    assert "환자 삭제 (사진은 미분류로)" in acts and "환자 삭제 (사진도 휴지통으로)" in acts


def test_star_marks_and_filters_the_photo_list(window):
    from fundusview.ui.thumbs import STAR_ROLE

    app, w, db = window
    ref, ids = _busiest(db)
    w._select_patient_ref(ref)
    w.show_simple()
    app.processEvents()
    listed = w._listed_ids()
    one = listed[0]
    assert next(a for a in w._build_photo_menu(one).actions() if "즐겨찾기" in a.text()).text() == "★ 즐겨찾기"
    w.toggle_star([one])
    assert db.get_image(one)["starred"] == 1
    item = next(w.thumbs.item(i) for i in range(w.thumbs.count()) if w.thumbs.item(i).data(0x0100) == one)
    assert item.data(STAR_ROLE) is True
    assert next(a for a in w._build_photo_menu(one).actions() if "즐겨찾기" in a.text()).text() == "★ 즐겨찾기 해제"
    # [★만]: only the starred photos are listed
    w.btn_stars.setChecked(True)
    assert w._stars_only and w.act_stars_only.isChecked()
    assert [i for i, _e, _d in w._listed] == [i for i in [r["id"] for r in db.images_for_patient(ref)]
                                              if db.get_image(i)["starred"]] == [one]
    w.act_stars_only.setChecked(False)
    assert not w.btn_stars.isChecked() and len(w._listed) > 1
    w.toggle_star([one])
    assert not db.get_image(one)["starred"]


def test_export_is_written_to_the_activity_log(window, tmp_path):
    app, w, db = window
    ref, ids = _busiest(db)
    w._select_patient_ref(ref)
    out = tmp_path / "out"
    out.mkdir()
    assert len(w.export_photos(ids[:2], dest=str(out))) == 2
    last = db.list_activity()[0]
    assert (last["action"], last["n"], last["patient_id"]) == ("내보내기", 2, db.get_patient(ref)["patient_id"])
    assert str(out) in last["detail"] and last["host"]
