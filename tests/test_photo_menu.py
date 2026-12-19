"""0.13.41: the photo list's right-click menu — one short list (삭제 · 수정 · 내보내기 · DICOM 전송 · 전체 선택
해제 · Montage · Glaucoma · 환자 설명 · Report), 내보내기 (exportphoto.py), 미리 보기 kept while the menu is
open, and 다시 분석 as a picture button on Detail."""
import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_export_names_and_formats(tmp_path):
    from PIL import Image

    from fundusview import exportphoto as ex

    row = {"id": 7, "exam_date": "2025-09-15", "exam_time": "04:11:09", "laterality": "OD", "modality": "color"}
    vals = ex.values(row, {"patient_id": "P/1", "name": "홍길동"})
    assert ex.file_stem("{id}_{name}_{date}_{time}_{eye}", vals) == "P1_홍길동_20250915_041109_OD"
    assert ex.file_stem("", vals) == "P1_20250915_OD"                       # (the default pattern)
    # a word without a value goes with its separator; nothing left: the photo's number
    assert ex.file_stem("{id}_{date}_{eye}", ex.values({"id": 3, "exam_date": "2025-01-02"}, None)) == "20250102"
    assert ex.file_stem("{id}_{eye}", ex.values({"id": 3}, None)) == "photo_3"
    rgb = (np.random.default_rng(1).random((40, 60, 3)) * 255).astype(np.uint8)
    for key in ex.FORMATS:
        path = ex.save(rgb, ex.free_path(tmp_path, "a", ex.ending(key)), key)
        with Image.open(path) as im:
            assert im.size == (60, 40) and im.format == ex.FORMATS[key][1]
    assert ex.free_path(tmp_path, "a", ".jpg").name == "a_2.jpg"            # (never written over)
    assert ex.fmt_key("webp") == "jpg"
    with Image.open(ex.save(rgb, tmp_path / "b.png")) as im:                # the format by the ending
        assert im.format == "PNG"


def test_photo_menu_export_and_reanalyse(tmp_path, demo_dir, import_and_wait, monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QFileDialog

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.show_simple()
        app.processEvents()
        a, b = w._picks

        def labels(iid):
            menu = w._build_photo_menu(iid)
            assert all(x.menu() is None for x in menu.actions())           # no sub-menus
            return [x.text() for x in menu.actions() if not x.isSeparator()], menu

        # Simple's newest OD | OS are not "picked": nothing to clear
        texts, menu = labels(a)
        # (0.13.55) Glaucoma… first, and no Montage line: an OD | OS cannot make one picture
        assert texts == ["삭제…", "수정…", "내보내기…", "DICOM 전송…", "다른 환자로 옮기기…", "즐겨찾기",
                         "전체 선택 해제",
                         "Glaucoma…", "3D", "3D (2장)", "환자 설명", "Report…"]      # (0.13.43: 3D)
        assert all(not x.icon().isNull() for x in menu.actions() if not x.isSeparator())   # … and small pictures
        assert not next(x for x in menu.actions() if x.text() == "전체 선택 해제").isEnabled()
        # 0.13.89: the lines carry no count any more — which photos is asked (어느 사진에?: 이 사진만 · 고른 사진 ·
        # 전체); the question's options follow the picks. Two pinned by hand: 전체 선택 해제 lets both go
        w._picks, w._default_picks = [b, a], []
        w._mark_picks()
        texts, menu = labels(a)
        assert texts[:7] == ["삭제…", "수정…", "내보내기…", "DICOM 전송…", "다른 환자로 옮기기…", "즐겨찾기", "전체 선택 해제"]
        assert "이 사진만 · 고른 사진 · 전체" in menu.actions()[0].toolTip()
        n_all = len(w._listed_ids("*"))
        keys = lambda iid: [(k, ids) for k, ids, _b, _l in w._scope_options(iid)]              # noqa: E731
        # both picked — and both are every photo of the list: 이 사진만 · 전체 (고른 사진 would be the same photos)
        assert keys(a) == [("this", [a]), ("all", w._listed_ids("*"))] if n_all == 2 else keys(a)[1][0] == "picked"
        assert {r["id"] for r in w._dicom_rows("ids", ids=w._menu_targets(a))} == {a, b}
        # (0.13.49) one picked in the list beside one of Simple's newest OD | OS: only the one picked
        w._picks, w._default_picks = [a, b], [a]
        assert w._menu_targets(b) == [b] and w._menu_targets(a) == [a]
        assert [r["id"] for r in w._dicom_rows("picked")] == [b]
        # (0.13.81 → 0.13.89) 삭제 on a photo not selected: the one selected is an option of the question
        assert w._delete_targets(b) == ([b], True) and w._delete_targets(a) == ([b], True)
        assert keys(a)[:2] == [("this", [a]), ("picked", [b])] and keys(a)[-1][0] == "all"
        assert keys(b) == [("this", [b]), ("all", w._listed_ids("*"))]            # (picked = this one: not twice)
        assert [o[2] for o in w._scope_options(a)] == ["이 사진만", "고른 사진 1장", f"전체 {n_all}장"]
        w._picks, w._default_picks = [a, b], [a, b]
        assert w._delete_targets(a) == ([a], False) and labels(a)[0][0] == "삭제…"   # (none selected: this one)
        assert keys(a) == [("this", [a]), ("all", w._listed_ids("*"))]
        # (0.13.85) Simple's newest kept beside a photo clicked (carried): numbered, so counted with it
        w._picks, w._default_picks, w._carried = [a, b], [], [a]
        assert w._menu_targets(b) == [a, b] and w._delete_targets(a) == ([a, b], True)
        assert {r["id"] for r in w._dicom_rows("picked")} == {a, b}
        w._carried = []
        w._picks, w._default_picks = [b, a], []
        next(x for x in menu.actions() if x.text() == "전체 선택 해제").trigger()
        assert not w._own_picks()
        # two photos of one eye picked: Montage, after Glaucoma…
        eye = {i: db.get_image(i)["laterality"] for i in (a, b)}
        db.update_image(b, laterality=eye[a])
        w._picks, w._default_picks = [a, b], []
        w._mark_picks()
        texts, _menu = labels(a)
        assert texts[texts.index("Glaucoma…") + 1] == "Montage (2장)…" and w.acts["montage"].isEnabled()
        assert w._montage_ready() == (True, False) and "섞여" not in w.acts["montage"].toolTip()
        db.update_image(b, laterality=eye[b])
        w._mark_picks()
        assert w._montage_ready() == (False, True) and not w.acts["montage"].isEnabled()
        assert "Montage (2장)…" not in labels(a)[0] and "섞여" in w.acts["montage"].toolTip()
        w.clear_picks()
        assert not w._own_picks()

        # 내보내기: into the folder of the settings, in its format, under its name — never written over
        out = tmp_path / "out"
        out.mkdir()
        s.export_dir, s.export_format, s.export_name = str(out), "png", "{id}_{date}_{eye}"
        row = db.get_image(a)
        first = w.export_photos([a])
        again = w.export_photos([a])
        assert [p.parent for p in first + again] == [out, out] and first[0].suffix == ".png"
        assert first[0].stem == f"20260115001_{row['exam_date'].replace('-', '')}_{row['laterality']}"
        assert again[0].stem == first[0].stem + "_2" and "내보냈습니다" in w.lbl_status.text()
        both = w.export_photos([a, b])
        assert len(both) == 2 and len(list(out.iterdir())) == 4
        # no folder in the settings (or one that is gone): the window asks — the file for one photo …
        s.export_dir, asked = str(tmp_path / "gone"), []
        monkeypatch.setattr(QFileDialog, "getSaveFileName",
                            lambda *x, **k: asked.append(x[2]) or (str(tmp_path / "picked.bmp"), ""))
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *x, **k: asked.append("dir") or str(out))
        one = w.export_photos([a])
        assert one == [tmp_path / "picked.bmp"] and one[0].exists() and asked[0].endswith(first[0].stem + ".png")
        # … the folder for several; cancelled: nothing
        assert len(w.export_photos([a, b])) == 2 and asked[-1] == "dir"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *x, **k: ("", ""))
        assert w.export_photos([a]) == []

        # 미리 보기: the photos grown under the mouse stay grown while the menu is open
        vp = w.thumbs.viewport()
        w._hover_list(QPoint(40, 10))
        w._peek_grow.finish()
        assert w._dock_at is not None and w._dock_ends[1] == 1.0
        from PySide6.QtCore import QEvent
        w._photo_menu_up = True
        w.eventFilter(vp, QEvent(QEvent.Type.Leave))
        assert w._dock_ends[1] == 1.0                                      # (as it was: not shrinking)
        w._photo_menu_up = False
        w.eventFilter(vp, QEvent(QEvent.Type.Leave))
        assert w._dock_ends[1] == 0.0                                      # the mouse really left: back

        # 다시 분석: a picture button on Detail's big photo, top right
        w.open_large(a)
        app.processEvents()
        btn = w.b_reanalyse
        assert btn.isVisible() and btn.parent() is w.ov_big and not btn.icon().isNull()
        assert btn.x() + btn.width() <= w.ov_big.width() and btn.x() > w.ov_big.width() // 2 and btn.y() < 80
        done = []
        monkeypatch.setattr(w, "_reanalyse", lambda iid: done.append(iid))
        btn.click()
        assert done == [a] and "다시 분석" in w.lbl_status.text()
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()


def test_delete_takes_only_the_photos_picked_in_the_list(tmp_path, demo_dir, import_and_wait, monkeypatch):
    """0.13.49: 삭제 — the photos picked in the photo list (one question for all), not the others shown. 0.13.89:
    the question asks which (이 사진만 · 고른 사진 · 전체) — 고른 사진 chosen here — and is the only question."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        w.show_simple()
        app.processEvents()
        a, b = w._picks
        asked = []
        monkeypatch.setattr(QMessageBox, "question",
                            staticmethod(lambda *x, **k: asked.append(x[2]) or QMessageBox.StandardButton.Yes))
        w._picks, w._default_picks = [a, b], [a]                  # b picked in the list, a Simple's own
        # (0.13.81) the menu opened on a — not selected —: b only, the one selected, chosen in the question (0.13.89)
        scope = []

        def choose(iid, title, text, **kw):
            scope.append((iid, title, text, kw))
            key, ids, _button, label = next(o for o in w._scope_options(iid) if o[0] == "picked")
            return list(ids), label, True
        monkeypatch.setattr(w, "_ask_scope", choose)
        next(x for x in w._build_photo_menu(a).actions() if x.text().startswith("삭제")).trigger()
        assert db.get_image(b) is None and db.get_image(a) is not None
        assert scope[-1][:3] == (a, "사진 삭제", "어느 사진을 지울까요?") and scope[-1][3]["danger"]
        assert asked == []                                        # (the question of 어느 사진에? was the question)
        assert b not in w._picks and "1장을 지웠습니다" in w.lbl_status.text()
        # one photo left in the list: no choice — the question of 삭제 as before, naming the photo
        monkeypatch.undo()
        monkeypatch.setattr(QMessageBox, "question",
                            staticmethod(lambda *x, **k: asked.append(x[2]) or QMessageBox.StandardButton.Yes))
        assert w._scope_options(a) == [("this", [a], "이 사진만", "이 사진")] and w._ask_scope(a, "x", "y") == ([a], "이 사진", False)
        row = db.get_image(a)
        next(x for x in w._build_photo_menu(a).actions() if x.text().startswith("삭제")).trigger()
        assert db.get_image(a) is None and f"이 사진({row['exam_date']} {row['laterality']})을" in asked[-1]
    finally:
        w.close()
