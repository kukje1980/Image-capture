"""질환 샘플: sample photos of retinal diseases kept by disease (samples.py), and the window that sets the
patient's photo beside them (질환 샘플 → 질환 샘플과 비교, ui/sample_compare.py)."""
import os

import numpy as np
import pytest
from PIL import Image

from fundusview.samples import DEFAULT_DISEASES, FOLDER, SampleLibrary, folder_name


def _photo(path, color=(180, 90, 50), size=(120, 100)):
    rgb = np.zeros((size[1], size[0], 3), np.uint8)
    rgb[:] = color
    Image.fromarray(rgb).save(path)
    return path


def test_a_new_library_has_the_usual_diseases_and_keeps_them_in_the_library_folder(tmp_path):
    lib = SampleLibrary(tmp_path)
    assert lib.root == tmp_path / FOLDER
    assert lib.diseases() == list(DEFAULT_DISEASES) and "당뇨망막병증" in lib.diseases()
    assert all(lib.count(d) == 0 for d in lib.diseases())
    assert lib.add_disease("  미숙아   망막병증 ") == "미숙아 망막병증"
    assert lib.diseases()[-1] == "미숙아 망막병증"
    with pytest.raises(ValueError):
        lib.add_disease("미숙아 망막병증")                # (already there)
    with pytest.raises(ValueError):
        lib.add_disease("   ")
    # what a file system does not take is not in the folder's name
    assert folder_name('a/b:c*?') == "a_b_c__"
    # the order and the notes are kept for the next time
    again = SampleLibrary(tmp_path)
    assert again.diseases() == lib.diseases()


def test_photos_are_copied_in_under_names_of_their_own_with_notes(tmp_path):
    lib = SampleLibrary(tmp_path / "lib")
    src = _photo(tmp_path / "홍길동_12345_20260301_OD.jpg")
    p1 = lib.add_file("당뇨망막병증", src, note="증식성")
    p2 = lib.add_file("당뇨망막병증", _photo(tmp_path / "x.png", (10, 200, 10)))
    assert p1.parent == lib.root / "당뇨망막병증" and p1.name == "당뇨망막병증_001.jpg"   # nothing of the patient
    assert "홍길동" not in p1.name and "12345" not in p1.name
    assert p2.name == "당뇨망막병증_002.png" and src.exists()                          # copied, not moved
    assert lib.photos("당뇨망막병증") == [p1, p2] and lib.count("당뇨망막병증") == 2
    assert lib.note(p1) == "증식성" and lib.note(p2) == ""
    lib.set_note(p2, "  비증식성 ")
    assert SampleLibrary(tmp_path / "lib").note(p2) == "비증식성"
    with pytest.raises(ValueError):
        lib.add_file("당뇨망막병증", tmp_path / "notes.txt")
    # pixels as shown (a patient's photo taken as a sample)
    p3 = lib.add_rgb("새 질환", np.full((50, 60, 3), 99, np.uint8), "메모")
    assert "새 질환" in lib.diseases() and p3.name == "새 질환_001.jpg" and lib.note(p3) == "메모"
    # renamed: the folder and the notes go along; removed: the photo and its note
    lib.rename_disease("당뇨망막병증", "당뇨망막병증 (DR)")
    moved = lib.photos("당뇨망막병증 (DR)")
    assert len(moved) == 2 and lib.note(moved[0]) == "증식성" and not (lib.root / "당뇨망막병증").exists()
    lib.remove_photo(moved[0])
    assert lib.count("당뇨망막병증 (DR)") == 1 and lib.note(moved[0]) == ""
    lib.remove_disease("당뇨망막병증 (DR)")
    assert "당뇨망막병증 (DR)" not in lib.diseases() and not (lib.root / "당뇨망막병증 (DR)").exists()
    # a folder put there by hand is a disease too
    (lib.root / "포도막염").mkdir()
    _photo(lib.root / "포도막염" / "a.jpg")
    fresh = SampleLibrary(tmp_path / "lib")
    assert "포도막염" in fresh.diseases() and fresh.count("포도막염") == 1


@pytest.fixture
def win(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import fundusview.samples as samples_mod

    # (the program's own samples are tested in test_disease_explain.py: here the library starts empty)
    monkeypatch.setattr(samples_mod, "BUILTIN_DIR", tmp_path / "no builtin samples")
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.ui.main_window import MainWindow
    from test_review import _library

    app = QApplication.instance() or QApplication([])
    db, refs, ids = _library(tmp_path)
    s = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False, last_patient="")
    w = MainWindow(s, db)
    w.patient_list.select_delay = 0
    w.show()
    app.processEvents()
    yield app, w, db, refs, ids, tmp_path
    if w._sample_dlg is not None:
        w._sample_dlg.close()
    w.close()
    db.close()


def test_the_compare_window_sets_a_sample_beside_the_patients_photo(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog, QMessageBox

    app, w, db, refs, ids, tmp_path = win
    w._select_patient_ref(refs["kim"])
    w._select_from_multi(ids["od3"])
    app.processEvents()
    assert w.act_samples.shortcut().toString() == "Ctrl+D"
    w.act_samples.trigger()                                   # 질환 샘플 → 질환 샘플과 비교
    dlg = w._sample_dlg
    app.processEvents()
    assert dlg.isVisible() and dlg.v_patient.has_image() and "OD" in dlg.lbl_patient.text()
    assert dlg.current_disease() == DEFAULT_DISEASES[0] and not dlg.v_sample.has_image()
    assert "샘플 사진이 없습니다" in dlg.lbl_sample.text()

    # register: files (as dropped or picked), shown at once with their number
    dlg.select_disease("당뇨망막병증")
    files = [str(_photo(tmp_path / f"s{k}.jpg", (40 * k, 80, 60), (200 + 40 * k, 160))) for k in range(3)]
    assert dlg.add_files(files) == 3
    assert dlg.strip.count() == 3 and dlg.v_sample.has_image() and dlg.strip.currentRow() == 2
    assert "당뇨망막병증  (3)" in [dlg.diseases.itemText(i) for i in range(dlg.diseases.count())]
    assert "3 / 3" in dlg.lbl_sample.text()
    dlg.b_prev.click()
    assert dlg.strip.currentRow() == 1 and "2 / 3" in dlg.lbl_sample.text()
    dlg.note.setText("비증식성 — 점상 출혈")
    dlg.note.editingFinished.emit()
    assert w.samples.note(dlg._sample) == "비증식성 — 점상 출혈" and "점상 출혈" in dlg.lbl_sample.text()

    # 함께 확대 · 이동: zoom one, the other shows the same part of itself
    dlg.resize(1400, 860)
    app.processEvents()
    v1, v2 = dlg.v_patient, dlg.v_sample
    h, wd = v1._rgb.shape[:2]
    from PySide6.QtCore import QRectF
    v1.zoom_to_rect(QRectF(wd * 0.25, h * 0.25, wd * 0.25, h * 0.25), animate=False)
    app.processEvents()
    a, b = dlg._shown(v1), dlg._shown(v2)
    assert b.center().x() == pytest.approx(a.center().x(), abs=0.05)
    assert b.center().y() == pytest.approx(a.center().y(), abs=0.05)
    assert b.width() < 0.6
    dlg.c_sync.setChecked(False)
    v1.fit()
    app.processEvents()
    assert dlg._shown(v2).width() < 0.6                       # (off: the other stays)

    # the photo on screen as a sample: as shown, black outside its circle, nothing of the patient
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("환자 사진에서", True)))
    dlg.b_take.trigger()
    assert dlg.strip.count() == 4
    saved = dlg._sample
    assert saved.name == "당뇨망막병증_004.jpg" and w.samples.note(saved) == "환자 사진에서"
    px = np.asarray(Image.open(saved))
    assert px[0, 0].max() < 20 and px[-1, -1].max() < 20      # corners (outside the circle): black

    # another photo on screen: the window follows
    w._select_from_multi(ids["os3"])
    app.processEvents()
    assert "OS" in dlg.lbl_patient.text()

    # removing a sample, and a disease with its photos (asked first)
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    dlg.b_remove.trigger()
    assert dlg.strip.count() == 3 and w.samples.count("당뇨망막병증") == 3
    dlg.b_del_disease.trigger()
    assert "당뇨망막병증" not in w.samples.diseases() and dlg.current_disease() != "당뇨망막병증"


def test_registering_the_photo_on_screen_from_the_menu(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    app, w, db, refs, ids, tmp_path = win
    w._select_patient_ref(refs["kim"])
    w._select_from_multi(ids["od3"])
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("황반원공", True)))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("전층 황반원공", True)))
    w.register_sample()
    photos = w.samples.photos("황반원공")
    assert len(photos) == 1 and w.samples.note(photos[0]) == "전층 황반원공"
    assert "황반원공" in w.lbl_status.text()
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("새로운 질환", True)))
    w.register_sample()                                        # a name not there: a new disease
    assert w.samples.count("새로운 질환") == 1


def test_a_name_too_long_for_a_folder_is_refused_and_never_stays_in_the_list(tmp_path):
    """극한 테스트: a 500-letter name made mkdir fail (File name too long) after the name was already
    in the list — from then on every look at the list raised."""
    from fundusview.samples import NAME_MAX

    lib = SampleLibrary(tmp_path)
    before = lib.diseases()
    for bad in ("x" * 500, "가" * (NAME_MAX + 1)):
        with pytest.raises(ValueError):
            lib.add_disease(bad)
        with pytest.raises(ValueError):
            lib.rename_disease(before[0], bad)
    assert lib.diseases() == before and all(lib.count(d) == 0 for d in before)
    longest = "가" * NAME_MAX                                  # the longest name allowed works on disk
    assert lib.add_disease(longest) == longest
    rgb = np.zeros((8, 8, 3), np.uint8)
    assert lib.add_rgb(longest, rgb).is_file() and lib.count(longest) == 1
    # an index written before this check: the name is listed, and counted as empty (no OSError)
    lib._load()["diseases"].append("y" * 500)
    assert lib.count("y" * 500) == 0


# -- 병변 표시 (0.13.44) ---------------------------------------------------------------------------------
def test_marks_are_kept_with_a_sample_and_the_programs_samples_bring_their_own(tmp_path):
    lib = SampleLibrary(tmp_path / "lib")
    p = lib.add_file("당뇨망막병증", _photo(tmp_path / "a.jpg"))
    assert lib.marks(p) == []
    lib.set_marks(p, [{"x": 0.25, "y": 1.7, "label": "  면화반   — 흰 반점 "}, {"x": "bad", "y": 0}, {"y": 0.1}])
    assert lib.marks(p) == [{"x": 0.25, "y": 1.0, "label": "면화반 — 흰 반점"}]   # (cleaned: inside the photo)
    assert SampleLibrary(tmp_path / "lib").marks(p) == lib.marks(p)               # kept
    new = lib.rename_disease("당뇨망막병증", "DR")
    q = lib.photos(new)[0]
    assert lib.marks(q) and lib.marks(q)[0]["label"] == "면화반 — 흰 반점"
    lib.remove_photo(q)
    assert "marks" in lib._load() and not lib._load()["marks"]

    # every one of the program's samples has marks (drafts), inside the photo and with words
    items = SampleLibrary.builtin_list()
    assert len(items) >= 31
    for it in items:
        assert 1 <= len(it["marks"]) <= 12, it["file"]
        assert all(0 <= m["x"] <= 1 and 0 <= m["y"] <= 1 and m["label"].strip() for m in it["marks"]), it["file"]
    lib2 = SampleLibrary(tmp_path / "lib2")
    lib2.install_builtin()
    first = lib2.photos("당뇨망막병증")[0]
    assert len(lib2.marks(first)) >= 3

    # a library that had the samples before they had marks gets them once; marks taken off stay off
    lib2._load()["marks"].clear()
    lib2._save()
    lib3 = SampleLibrary(tmp_path / "lib2")
    assert lib3.marks(first) == [] and lib3.install_builtin() == 0
    assert len(lib3.marks(first)) >= 3
    lib3.set_marks(first, [])
    lib4 = SampleLibrary(tmp_path / "lib2")
    lib4.install_builtin()
    assert lib4.marks(first) == []


def test_marks_on_the_sample_are_shown_and_edited(win, monkeypatch):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest

    from pathlib import Path

    import fundusview.samples as samples_mod

    app, w = win[0], win[1]
    w.samples.install_builtin(Path(samples_mod.__file__).with_name("sample_photos"))   # (the program's own)
    dlg = w.open_samples()
    dlg.resize(1440, 880)
    dlg.c_sync.setChecked(False)
    dlg.select_disease("당뇨망막병증")
    app.processEvents()
    mk, lib, v = dlg.marks, dlg.lib, dlg.v_sample
    saved = lib.marks(dlg._sample)
    assert len(saved) >= 3 and mk.marks() == saved
    assert len(mk._items) == len(saved) and not mk.legend.isVisible()     # nothing over the photo: a number's
    name = saved[0]["label"].partition(" — ")[0]                         # words show with the mouse on it
    at = v.mapFromScene(mk._items[0].pos())
    assert mk._at(at) == 0 and name in mk.tip(0)
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    QApplication.sendEvent(v.viewport(), QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(at), QPointF(v.viewport().mapToGlobal(at)),
                                                     Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                                                     Qt.KeyboardModifier.NoModifier))
    assert mk._tip_k == 0
    pm = v._pix.pixmap()
    assert mk._items[0].pos() == QPointF(saved[0]["x"] * pm.width(), saved[0]["y"] * pm.height())
    dlg.c_marks.setChecked(False)                       # 병변 표시 off: the photo alone
    assert not mk._items
    dlg.c_marks.setChecked(True)
    dlg.strip.setCurrentRow(1)                          # another sample: its own marks
    app.processEvents()
    assert mk.marks() == lib.marks(dlg._sample) != saved

    # 병변 편집: a click adds (its words asked), a drag moves, a double click renames, and all is kept
    said = iter(["새 병변", "고친 이름"])
    mk._ask = lambda title, text: next(said)
    dlg.b_marks.setChecked(True)
    assert mk.editing
    n = len(mk.marks())
    vp = v.viewport()
    at = v.mapFromScene(QPointF(pm.width() * 0.5, pm.height() * 0.08))
    v.set_rgb(v._rgb)                                    # (fit, so that the place is in the viewport)
    mk.set_marks(lib.marks(dlg._sample))
    pm = v._pix.pixmap()
    at = v.mapFromScene(QPointF(pm.width() * 0.5, pm.height() * 0.08))
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=at)
    got = lib.marks(dlg._sample)
    assert len(got) == n + 1 and got[-1]["label"] == "새 병변" and abs(got[-1]["x"] - 0.5) < 0.03
    to = v.mapFromScene(QPointF(pm.width() * 0.3, pm.height() * 0.08))
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=at)
    QTest.mouseMove(vp, at + QPoint(8, 0))
    QTest.mouseMove(vp, to)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=to)
    got = lib.marks(dlg._sample)
    assert len(got) == n + 1 and abs(got[-1]["x"] - 0.3) < 0.03
    QTest.mouseDClick(vp, Qt.MouseButton.LeftButton, pos=to)
    assert lib.marks(dlg._sample)[-1]["label"] == "고친 이름"
    mk.remove(n)
    assert len(lib.marks(dlg._sample)) == n
    dlg.b_marks.setChecked(False)
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=at)     # (not editing: a click adds nothing)
    assert len(lib.marks(dlg._sample)) == n
    dlg.close()


def test_the_diseases_in_a_row_drop_their_photos_and_the_tabs_show_photo_or_mechanism(tmp_path):
    """0.13.44: one tile per disease at the top; the mouse on one with more photos drops them down; a photo
    picked there is shown beside the patient's; over it the tabs 사진 | 기전."""
    from pathlib import Path

    from PySide6.QtWidgets import QApplication, QWidget

    from fundusview import samples as samples_mod
    from fundusview.ui.sample_compare import SampleCompareDialog
    qapp = QApplication.instance() or QApplication([])
    lib = samples_mod.SampleLibrary(tmp_path / "samples")
    lib.install_builtin(Path(samples_mod.__file__).with_name("sample_photos"))
    dlg = SampleCompareDialog(lib)
    dlg.resize(1440, 900)
    dlg.show()
    qapp.processEvents()
    tiles = dlg.bar.tiles()
    assert [t.name for t in tiles] == lib.diseases()
    t = next(t for t in tiles if t.name == "당뇨망막병증")
    assert len(t.paths) == lib.count("당뇨망막병증") > 1
    dlg.bar._hover(t)
    drop = dlg.bar.drop
    assert drop is not None and drop.isVisible()
    photos = drop.findChildren(QWidget, "dropPhoto")
    assert len(photos) == len(t.paths)
    dlg.bar.samplePicked.emit(t.name, str(t.paths[1]))
    qapp.processEvents()
    assert dlg.current_disease() == "당뇨망막병증" and dlg._sample == t.paths[1]
    assert dlg.mode_key() == "compare" and dlg.bar.tiles()[lib.diseases().index("당뇨망막병증")].current
    dlg.bar.hide_drop()
    dlg.bar.diseasePicked.emit("나이관련 황반변성")
    assert dlg.current_disease() == "나이관련 황반변성" and dlg._sample == lib.photos("나이관련 황반변성")[0]
    dlg.seg_explain.click()                              # 기전: the disease explained, stage by stage
    assert dlg.mode_key() == "explain" and dlg.explain.disease.name == "나이관련 황반변성"
    assert not dlg.b_prev.isVisible() and "기전" in dlg.lbl_sample.text() and dlg.explain.both
    assert dlg.stage_pick.isVisible() and dlg.stage_pick.count() == len(dlg.explain.disease.stages)
    dlg.stage_pick.setCurrentIndex(1)
    assert dlg.explain.stage == 1 and dlg.word_cols[0].words.count(dlg.explain.disease.stages[1].name)
    dlg.seg_compare.click()
    assert dlg.mode_key() == "compare" and dlg.b_prev.isVisible()
    dlg.close()


def test_on_a_laptop_screen_every_disease_and_every_title_is_in_sight(tmp_path):
    """0.13.69: the row of diseases shares the window's width — on a window 1280 × 720 (a 1920 × 1080 laptop at
    150 %) all 14 are in sight, no scrolling; on a wide one the tiles are as large as before; only on a window
    too narrow for TILE_MIN does the row scroll. A name's word too wide for its tile is broken where it reads
    well, never cut; every name shows whole. Over the sample, the disease's titles (지금 단계 · 증상 · 어떤 병인가요 · 치료 · 관리) all show."""
    from pathlib import Path

    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtWidgets import QApplication

    from fundusview import samples as samples_mod
    from fundusview.ui import sample_bar as SB
    from fundusview.ui.sample_compare import SampleCompareDialog
    qapp = QApplication.instance() or QApplication([])
    lib = samples_mod.SampleLibrary(tmp_path / "samples")
    lib.install_builtin(Path(samples_mod.__file__).with_name("sample_photos"))
    dlg = SampleCompareDialog(lib)
    dlg.show()
    dlg.select_disease("망막정맥폐쇄")                     # (its titles the longest: 지금 단계 — 분지 정맥폐쇄)
    bar = dlg.bar

    def at(w, h):
        dlg.resize(w, h)
        for _ in range(3):
            qapp.processEvents()
        bar.fit()
        qapp.processEvents()
        return bar.tiles()

    tiles = at(1280, 720)
    assert len(tiles) == len(lib.diseases()) == 14 and bar.fits
    view = bar.scroll.viewport()
    assert bar.scroll.horizontalScrollBar().maximum() == 0
    for t in tiles:                                      # every tile wholly in sight
        assert QRect(t.mapTo(view, QPoint(0, 0)), t.size()).right() <= view.width(), t.name
        assert SB.TILE_MIN.width() <= t.photo.width() < SB.TILE.width()
    assert bar.scroll.height() < SB.TILE.height() + 56 + 12          # (the row is lower: the photos larger)
    # every name wholly in its tile: no wider than it (a long word broken, not cut), on two lines — a third only
    # at 11 px, for a name that goes in two at neither size (the fonts decide: 녹내장 (시신경 유두) 2 on Windows)
    flags = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignHCenter)
    for t in tiles:
        tail = f" {len(t.paths)}" if len(t.paths) > 1 else ""
        fm = SB._name_metrics(t.name_px)
        line = SB._line_h(fm, t.name)
        r = fm.boundingRect(QRect(0, 0, t.lbl.width(), 10_000), flags, t.name_text + tail)
        assert r.width() <= t.lbl.width() and r.height() <= t.lbl.height(), t.name
        assert r.height() <= SB.NAME_LINES * line + 1, t.name
        assert r.height() <= 2 * line + 1 or t.name_px == SB.NAME_PX[-1], t.name
        assert t.name_text.replace(SB.ZWSP, "") == t.name
    # a word too wide for a line breaks before a part of its own where both parts fit
    fm = SB._name_metrics(12)
    room = max(fm.horizontalAdvance("고혈압"), fm.horizontalAdvance("망막병증")) + 1
    assert SB._break_word("고혈압망막병증", fm, room) == "고혈압" + SB.ZWSP + "망막병증"
    # the titles over the sample, all in sight (the English name gives way first)
    words = dlg.words.viewport()

    def titles_in_sight():
        for lb in dlg.word_cols:
            if lb.isVisible():
                assert QRect(lb.mapTo(words, QPoint(0, 0)), lb.size()).right() <= words.width(), lb.text()
        assert "치료" in dlg.word_cols[3].text() and dlg.word_cols[3].isVisible()

    def as_full_as_fits():
        """The line over the sample gave way no more than it had to (how much goes in, the fonts decide)."""
        level, room = dlg.words_level, words.width()
        for k in range(level):
            assert dlg._words_at(k) > room, (k, room)
        assert level == dlg.WORDS_LEVELS - 1 or dlg._words_at(level) <= room, (level, room)
        dlg._fit_words()
        assert dlg.words_level == level
        assert ("Retinal vein occlusion" in dlg.lbl_words.text()) == (level == 0)
        assert ("분지 정맥폐쇄" in dlg.word_cols[0].text()) == (level < 2)
        return level, room

    titles_in_sight()
    narrow = as_full_as_fits()

    tiles = at(1920, 1040)                               # wide: the tiles as large as they were
    assert bar.fits and all(t.photo == SB.TILE for t in tiles)
    titles_in_sight()
    wide = as_full_as_fits()
    assert wide[1] > narrow[1] and wide[0] <= narrow[0]  # (a wider window: as much of the line, or more)

    tiles = at(900, 640)                                 # too narrow: TILE_MIN, and the row scrolls
    assert not bar.fits and all(t.photo == SB.TILE_MIN for t in tiles)
    hbar = bar.scroll.horizontalScrollBar()
    assert hbar.maximum() > 0
    dlg.select_disease(lib.diseases()[-1])               # (the chosen disease is brought into sight)
    qapp.processEvents()
    last = tiles[-1]
    assert QRect(last.mapTo(view, QPoint(0, 0)), last.size()).right() <= view.width()
    dlg.close()
