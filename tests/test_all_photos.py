"""0.13.53 — 환자 목록: the right-click menu without 사진 보기 · 3D로 보기, several patients chosen at once
(Shift+click · Ctrl+click · Ctrl+A) and [전체 보기]: every photo of the chosen ones in a window of its
own (all_photos.py), a double click there opening that photo large in the main window."""
import os
import time

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_review import _library  # noqa: E402  (김영수 8 photos in 3 exams, 박정희 1, 정하늘 none, 1 미분류)


@pytest.fixture
def win(tmp_path):
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    db, refs, ids = _library(tmp_path)
    s = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False, last_patient="",
                 open_view="odos", ui_version=MainWindow.UI_VERSION)      # (환자를 열면: Simple)
    w = MainWindow(s, db)
    w.patient_list.select_delay = 0          # a selection goes through at once (no key stepping here)
    w.show()
    end = time.time() + 20
    while not w.started and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    yield app, w, db, refs, ids
    w.close()
    db.close()


def _click(app, pl, ref, mods=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    r = pl.row_of(ref)
    pos = pl.table.visualItemRect(pl.table.item(r, 1)).center()
    QTest.mouseClick(pl.table.viewport(), Qt.MouseButton.LeftButton, mods or Qt.KeyboardModifier.NoModifier, pos)
    app.processEvents()
    app.processEvents()


def test_the_row_menu_has_no_photo_views(win):
    from fundusview.ui.main_window import UNASSIGNED

    app, w, db, refs, ids = win
    pl = w.patient_list
    texts = [t for t, _slot in pl.menu_actions(refs["kim"])]
    assert texts == ["환자 정보 수정…", "환자 합치기…", "환자 삭제…"]
    assert not any("사진 보기" in t or "3D" in t for t in texts)
    assert pl.menu_actions(UNASSIGNED) == []                 # 미분류: nothing to do to it here — no menu
    # the ways to open the photos are still there: a double click, Enter and the buttons
    assert pl.btn_open.text() == "사진 보기" and pl.btn_3d.text() == "3D"


def test_click_shift_and_ctrl_choose_several_patients(win):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractItemView

    from fundusview.ui.main_window import UNASSIGNED

    app, w, db, refs, ids = win
    pl = w.patient_list
    assert pl.table.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection
    assert pl.refs() == [UNASSIGNED, refs["jung"], refs["kim"], refs["park"]]      # (by ID: J003 K001 P002)
    # one click: that patient alone — in both windows
    _click(app, pl, refs["kim"])
    assert pl.selected_refs() == [refs["kim"]] and w._patient_ref == refs["kim"]
    assert pl.btn_all.isEnabled() and pl.btn_all.text() == "전체 보기"
    assert pl.lbl_exams.text() == "검사 목록 · 3회 · 사진 8장"
    # Ctrl+click: one more; the main window (and the exams) show the one clicked last
    _click(app, pl, refs["park"], Qt.KeyboardModifier.ControlModifier)
    assert pl.selected_refs() == [refs["kim"], refs["park"]] and w._patient_ref == refs["park"]
    assert pl.btn_all.text() == "전체 보기 (2명)" and pl.lbl_exams.text() == "검사 목록 · 1회 · 사진 1장"
    # Ctrl+click again: that one out — the other stays chosen and is the one on screen
    _click(app, pl, refs["park"], Qt.KeyboardModifier.ControlModifier)
    assert pl.selected_refs() == [refs["kim"]] and w._patient_ref == refs["kim"]
    # Shift+click: the patients between as well (from the one clicked before it)
    _click(app, pl, refs["kim"])
    _click(app, pl, UNASSIGNED, Qt.KeyboardModifier.ShiftModifier)
    assert pl.selected_refs() == [UNASSIGNED, refs["jung"], refs["kim"]] and w._patient_ref == UNASSIGNED
    assert pl.btn_all.text() == "전체 보기 (3명)"
    # Ctrl+click after it adds to them, and a Shift+click then goes on from there (Qt's own way)
    _click(app, pl, refs["park"], Qt.KeyboardModifier.ControlModifier)
    assert pl.selected_refs() == [UNASSIGNED, refs["jung"], refs["kim"], refs["park"]]
    # the list read again (an import, an edit): the patients stay chosen
    w.refresh_patients()
    assert pl.selected_refs() == [UNASSIGNED, refs["jung"], refs["kim"], refs["park"]]
    assert w._patient_ref == refs["park"] and pl.current() == refs["park"]
    # a search hides some: [전체 보기] is about those shown; cleared, they are chosen again
    pl.f_name.setText("김")
    pl.refresh()
    assert pl.selected_refs() == [refs["kim"]] and pl.btn_all.text() == "전체 보기"
    pl.btn_clear.click()
    assert pl.selected_refs() == [UNASSIGNED, refs["jung"], refs["kim"], refs["park"]]
    # one plain click: that one alone again
    _click(app, pl, refs["jung"])
    assert pl.selected_refs() == [refs["jung"]] and w._patient_ref == refs["jung"]
    assert not pl.btn_all.isEnabled()                         # (정하늘 has no photos yet)
    # a patient chosen elsewhere (최근 본 환자, a new photo …): that one alone
    w._select_patient_ref(refs["kim"])
    assert pl.selected_refs() == [refs["kim"]] and pl.btn_all.isEnabled()
    # Ctrl+A: all of them (the one on screen stays the one on screen)
    pl.table.setFocus()
    pl.table.selectAll()
    app.processEvents()
    assert pl.selected_refs() == pl.refs() and pl.btn_all.text() == "전체 보기 (4명)"
    assert w._patient_ref == refs["kim"]


def test_double_click_opens_that_patient_among_several(win):
    from PySide6.QtCore import Qt

    app, w, db, refs, ids = win
    pl = w.patient_list
    _click(app, pl, refs["kim"])
    _click(app, pl, refs["park"], Qt.KeyboardModifier.ControlModifier)
    pl.table.doubleClicked.emit(pl.table.model().index(pl.row_of(refs["kim"]), 0))
    app.processEvents()
    assert pl.isHidden() and w._patient_ref == refs["kim"] and w._tab() == "multi"
    assert w.picks() == [ids["od3"], ids["os3"]]
    # Enter: the patient of the row clicked last
    w.show_patient_list()
    _click(app, pl, refs["park"])
    pl._open_selected()
    assert pl.isHidden() and w._patient_ref == refs["park"]


def test_all_photos_shows_every_photo_of_the_chosen_patients(win):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest

    from fundusview.ui import all_photos as A

    app, w, db, refs, ids = win
    pl = w.patient_list
    _click(app, pl, refs["kim"])
    _click(app, pl, refs["park"], Qt.KeyboardModifier.ShiftModifier)
    assert w.all_photos is None                              # (made when first asked for)
    pl.btn_all.click()
    app.processEvents()
    ap = w.all_photos
    assert ap.isVisible() and ap.isWindow() and not ap.isModal() and ap.parent() is w
    assert ap.refs() == [refs["kim"], refs["park"]]
    assert ap.lbl_count.text() == "2명 · 사진 9장" and ap.windowTitle() == "전체 보기 — 김영수 외 1명"
    # patient after patient, each exam newest first with all its photos (no filter: 미상 and sheets too)
    assert ap.sheet.heads() == [("patient", "김영수"), ("exam", "2026-03-02"), ("exam", "2025-12-01"),
                                ("exam", "2025-08-20"), ("patient", "박정희"), ("exam", "2026-03-09")]
    kim = [ids[k] for k in ("od3", "os3", "rf3", "na3", "od2", "os2", "od1", "sheet")]   # (an exam: as taken)
    assert ap.sheet.photos() == [(refs["kim"], i) for i in kim] + [(refs["park"], ids["p_od"])]
    assert {ids["na3"], ids["sheet"]} <= {i for _r, i in ap.sheet.photos()}
    assert A.caption(db.get_image(ids["rf3"])) == "10:45 · Red-free"
    ap.grab()                                                # (paints)

    # a click selects a photo; the keys move it
    rect = ap.sheet.photo_rect(ids["os3"])
    QTest.mouseClick(ap.sheet.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
    assert ap.sheet.current() == ids["os3"]
    order = [i for _r, i in ap.sheet.photos()]
    QTest.keyClick(ap.sheet, Qt.Key.Key_Right)
    assert ap.sheet.current() == order[order.index(ids["os3"]) + 1]
    QTest.keyClick(ap.sheet, Qt.Key.Key_End)
    assert ap.sheet.current() == ids["p_od"]
    QTest.keyClick(ap.sheet, Qt.Key.Key_Home)
    assert ap.sheet.current() == order[0]
    QTest.keyClick(ap.sheet, Qt.Key.Key_Down)                # the row under it, the same column
    below, first = ap.sheet.photo_rect(ap.sheet.current()), ap.sheet.photo_rect(order[0])
    assert below.top() > first.top() and below.left() == first.left()
    QTest.keyClick(ap.sheet, Qt.Key.Key_Up)
    assert ap.sheet.current() == order[0]

    # 크기: 작게 · 보통 · 크게, and Ctrl+wheel
    assert ap.size_key() == "medium" and ap.sheet.cell_width() == 220
    ap.size_buttons["large"].click()
    assert ap.size_key() == "large" and ap.sheet.cell_width() == 320
    vp = ap.sheet.viewport()
    pos = vp.rect().center()
    for delta in (-120, -120):
        ev = QWheelEvent(pos, vp.mapToGlobal(pos), QPoint(0, 0), QPoint(0, delta), Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
        app.sendEvent(vp, ev)
    assert ap.size_key() == "small" and ap.sheet.cell_width() == 150
    assert ap.size_buttons["small"].isChecked()

    # a double click: that photo large in the main window, its patient opened; the windows make way
    ap.sheet.ensure_visible(ids["p_od"])
    rect = ap.sheet.photo_rect(ids["p_od"])
    QTest.mouseDClick(ap.sheet.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
    app.processEvents()
    assert w._patient_ref == refs["park"] and w._tab() == "all" and w.current["id"] == ids["p_od"]
    assert ap.isHidden() and pl.isHidden() and "전체 보기" in w.lbl_status.text()
    # the patient list again: the same patients are still chosen, and [전체 보기] shows them as they were
    w.show_patient_list()
    assert pl.selected_refs() == [refs["kim"], refs["park"]]
    pl.btn_all.click()
    assert ap.isVisible() and ap.refs() == [refs["kim"], refs["park"]] and ap.sheet.current() == ids["p_od"]
    # Enter opens the photo selected
    ap.sheet.set_current(ids["os2"])
    QTest.keyClick(ap.sheet, Qt.Key.Key_Return)
    app.processEvents()
    assert w._patient_ref == refs["kim"] and w._tab() == "all" and w.current["id"] == ids["os2"]
    assert ap.isHidden()


def test_all_photos_follows_the_library(win):
    from PySide6.QtCore import Qt

    from fundusview.models import ExtractedMeta
    from fundusview.ui.main_window import UNASSIGNED

    app, w, db, refs, ids = win
    pl = w.patient_list
    _click(app, pl, UNASSIGNED)
    _click(app, pl, refs["park"], Qt.KeyboardModifier.ControlModifier)
    pl.btn_all.click()
    ap = w.all_photos
    assert ap.sheet.heads()[0] == ("patient", "★ 미분류") and len(ap.sheet.photos()) == 2
    # a new photo of one of them shows up while the window is open
    assert db.upsert_patient(ExtractedMeta(patient_id="P002")) == refs["park"]
    new = db.insert_image(patient_ref=refs["park"], exam_date="2026-04-01", exam_time="09:00:00", laterality="OS",
                          modality="color", file_path="missing.png", sha256="new")
    w.refresh_patients()
    assert (refs["park"], new) in ap.sheet.photos() and ap.lbl_count.text() == "2명 · 사진 3장"
    ap.grab()                                                # (a photo without a thumbnail: painted all the same)
    # a patient deleted: it leaves the window
    db.delete_patient(refs["park"])
    w.refresh_patients()
    assert ap.refs() == [UNASSIGNED] and ap.windowTitle() == "전체 보기 — ★ 미분류"


def test_only_the_photos_in_view_are_read(win):
    """Many photos: the thumbnails are read as they come into view, not all when the window opens."""
    from PySide6.QtCore import Qt

    app, w, db, refs, ids = win
    pl = w.patient_list
    src = db.get_image(ids["od3"])
    for k in range(60):
        db.insert_image(patient_ref=refs["park"], exam_date=f"2024-{1 + k // 10:02d}-{1 + k % 10:02d}",
                        exam_time="10:00:00", laterality="OD" if k % 2 else "OS", modality="color",
                        file_path=src["file_path"], thumb_path=src["thumb_path"], sha256=f"many{k}",
                        width=320, height=300)
    w.refresh_patients()
    _click(app, pl, refs["park"])
    pl.btn_all.click()
    ap = w.all_photos
    ap.resize(900, 600)
    app.processEvents()
    assert len(ap.sheet.photos()) == 61
    ap.grab()
    first = set(ap.sheet._pixmaps)
    assert 0 < len(first) < 30
    bar = ap.sheet.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    ap.grab()
    assert set(ap.sheet._pixmaps) - first                    # the ones further down, read when shown
    last = [i for _r, i in ap.sheet.photos()][-1]
    assert ap.sheet.photo_rect(last).bottom() <= ap.sheet.viewport().height()
    # the window closed with Esc, and the main window closes cleanly with it made
    from PySide6.QtTest import QTest
    QTest.keyClick(ap, Qt.Key.Key_Escape)
    assert ap.isHidden()


def test_a_right_click_on_one_of_several_keeps_them_chosen(win, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from fundusview.ui.patient_list import PatientListWindow

    app, w, db, refs, ids = win
    pl = w.patient_list
    shown = []
    monkeypatch.setattr(PatientListWindow, "_popup",
                        lambda self, menu, gpos: shown.append([x.text() for x in menu.actions()]))
    _click(app, pl, refs["kim"])
    _click(app, pl, refs["park"], Qt.KeyboardModifier.ControlModifier)
    assert w._patient_ref == refs["park"]
    # the right button on 김영수 (chosen): both stay chosen, the menu is about 김영수 — in the main window too
    pos = pl.table.visualItemRect(pl.table.item(pl.row_of(refs["kim"]), 1)).center()
    QTest.mousePress(pl.table.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
    QTest.mouseRelease(pl.table.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
    app.processEvents()
    pl._row_menu(pos)
    assert shown == [["환자 정보 수정…", "환자 합치기…", "환자 삭제…"]]
    assert pl.selected_refs() == [refs["kim"], refs["park"]] and w._patient_ref == refs["kim"]
    # on one not chosen: that one alone
    pos = pl.table.visualItemRect(pl.table.item(pl.row_of(refs["jung"]), 1)).center()
    QTest.mousePress(pl.table.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
    QTest.mouseRelease(pl.table.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
    app.processEvents()
    pl._row_menu(pos)
    assert pl.selected_refs() == [refs["jung"]] and w._patient_ref == refs["jung"] and len(shown) == 2
    # ★ 미분류: no menu at all
    from fundusview.ui.main_window import UNASSIGNED
    pl._row_menu(pl.table.visualItemRect(pl.table.item(pl.row_of(UNASSIGNED), 1)).center())
    assert len(shown) == 2
