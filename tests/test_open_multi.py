"""설정 → 일반 → 환자를 열면 Simple (the first setting): a patient opens on its newest OD and OS photo
side by side (OD left, OS right), framed in the photo list — and [Simple] puts them back whatever was
pinned. The photo list shows one exam date (날짜 책갈피, test_bookmarks.py; here mostly 전체). From
there Simple follows the clicks on the photo list: a click pins a photo (numbered; the first one stands
alone), a click on a pinned one lets it go, the layout fits the number pinned (1 · 2 · 4 · 6 · 9 · 16;
none pinned: the newest OD | OS again). 16장 보기 (test_photo_grid): a click picks a photo there, [Multi]
shows the picked ones only and [Multi] again goes back to the 16. A double click shows a photo large (Detail), where a click on the
list shows that photo."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_review import _library  # noqa: E402  (one patient seen three times, one once, one never)


@pytest.fixture
def win(tmp_path):
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    db, refs, ids = _library(tmp_path)
    s = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False, last_patient="",
                 open_view="odos", open_book="latest",
                 ui_version=MainWindow.UI_VERSION)      # (최신 검사 · 환자를 열면: Simple)
    w = MainWindow(s, db)
    w.patient_list.select_delay = 0          # a selection goes through at once (no key stepping here)
    w.show()
    # start-up (200 ms, then the folder search in a thread) writes into the status line when it is
    # through: on a slow runner that came in the middle of a test and replaced the text it looked at
    import time
    end = time.time() + 20
    while not w.started and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert w.started
    app.processEvents()
    yield app, w, db, refs, ids
    w.close()
    db.close()


def _open(app, w, ref):
    """Double click the patient on the patient list (window)."""
    pl = w.patient_list
    if pl.isHidden():
        w.show_patient_list()
    row = pl.row_of(ref)
    pl.table.selectRow(row)
    pl.table.doubleClicked.emit(pl.table.model().index(row, 0))
    app.processEvents()


def _item(w, image_id):
    from PySide6.QtCore import Qt

    return next(w.thumbs.item(i) for i in range(w.thumbs.count())
                if w.thumbs.item(i).data(Qt.ItemDataRole.UserRole) == image_id)


def _click(app, w, image_id, double=False):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    pos = w.thumbs.visualItemRect(_item(w, image_id)).center()
    if double:
        QTest.mouseDClick(w.thumbs.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
    else:
        QTest.mouseClick(w.thumbs.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
    app.processEvents()


def _detail(app, w, image_id):
    """Detail of that photo as it is opened now (0.13.88): a double click on its big photo on Simple — a
    photo not on the page is clicked in the list first (it joins the page). (A double click on the list
    is its first click only.)"""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    if w._tab() != "multi" or all(c.image_id != image_id for c in w.multi.cells if c.isVisible()):
        _click(app, w, image_id)
    cell = next(c for c in w.multi.cells if c.isVisible() and c.image_id == image_id)
    QTest.mouseDClick(cell.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    app.processEvents()
    _let_go(app, w)


def _back(app, w):
    """A double click on Detail's big photo: back to Simple."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    QTest.mouseDClick(w.view2d.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(60, 60))
    app.processEvents()
    _let_go(app, w)


def _let_go(app, w):
    """QTest's double click on a widget is the one event, with no release after it: QTest then holds the
    button down for every mouse move sent through the window later (``QTest.mouseMove(w.windowHandle(), …)``
    — the photo list never grows under such a "drag"). The button let go, for the tests that follow."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.mouseRelease(w.view2d.viewport(), Qt.MouseButton.LeftButton)
    app.processEvents()


def _all(w):
    """The 전체 bookmark: the photos of every exam in the list (the pair above stays the newest)."""
    w.set_book("*")


def _press(w, key):
    """A button of the command toolbar (Simple · Multi · Detail · 3D …)."""
    w.tb_cmd.widgetForAction(w.acts[key]).click()


def _pinned(w):
    """How many photos are pinned on Simple (numbered in the photo list; Simple's newest OD | OS are not)."""
    return len(w.picks()) if w._own_picks() else 0


def _lit(w):
    return [k for k in ("view:simple", "view:multi", "view:all", "view3d") if w.acts[k].isChecked()]


def _cells(w):
    """The photos on the multi view's cells, in order (empty cells left out), and the selected one."""
    cells = [c for c in w.multi.cells if c.isVisible() and c.image_id is not None]
    sel = [c.image_id for c in cells if c.selected]
    return [c.image_id for c in cells], (sel[0] if sel else None)


def test_an_empty_simple_on_open_when_set(win, monkeypatch):
    """``OPEN_BLANK`` (0.13.46 — off again since 0.13.49): nothing picked, nothing selected — an empty page;
    a click puts that photo up, [Simple] the newest OD | OS."""
    from fundusview.ui.main_window import MainWindow
    from fundusview.ui.thumbs import PICK_ROLE

    app, w, db, refs, ids = win
    monkeypatch.setattr(MainWindow, "OPEN_BLANK", True)
    _open(app, w, refs["kim"])
    assert w._tab() == "multi" and w.picks() == [] and w.thumbs.currentRow() == -1
    assert not any(c.isVisible() for c in w.multi.cells) and w.BLANK_SIMPLE in w.lbl_status.text()
    assert all(_item(w, i).data(PICK_ROLE) == 0 for i in (ids["od3"], ids["os3"], ids["rf3"]))
    _click(app, w, ids["os3"])
    assert w.picks() == [ids["os3"]] and w.current["id"] == ids["os3"]
    w.show_simple()
    assert w.picks() == [ids["od3"], ids["os3"]]


def test_a_patient_opens_on_simple_with_its_newest_od_and_os(win):
    from fundusview.ui.thumbs import PICK_ROLE, SHOWN

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    # the newest exam's OD | OS, side by side — OD on the left (as the patient faces you), selected
    assert w.patient_list.isHidden() and w._tab() == "multi" and _lit(w) == ["view:simple"]
    assert w.picks() == [ids["od3"], ids["os3"]] and w.multi.count == 2
    assert _cells(w) == ([ids["od3"], ids["os3"]], ids["od3"]) and w.current["id"] == ids["od3"]
    left, right = (c for c in w.multi.cells if c.isVisible())
    assert left.x() < right.x() and abs(left.y() - right.y()) < 3
    assert "OD" in left.label.text() and "OS" in right.label.text() and "Simple — 최신 OD | OS" in w.multi.mode_text
    assert all(c.view.has_image() for c in (left, right)) and not w.multi.empty.isVisible()
    # 화면 분할 is in the menu bar's row on Simple; the two are shown, not pinned (nothing to let go)
    assert w.multi_bar.isVisible() and _pinned(w) == 0 and not w.btn_clear_picks.isVisible()
    # the strip lists the newest exam's photos of a known eye (미상 is under 눈 → 미상); the two shown
    # are framed there — numbered ① ② as picked (0.13.53: OPEN_PICKED)
    assert w._book == "2026-03-02" and w.thumbs.count() == 3
    assert (_item(w, ids["od3"]).data(PICK_ROLE), _item(w, ids["os3"]).data(PICK_ROLE)) == (1, 2)
    assert _item(w, ids["rf3"]).data(PICK_ROLE) == 0

    # an earlier exam checked on the patient list: that exam's OD | OS
    w.show_patient_list()
    w.patient_list.set_exam("2025-12-01")
    w.patient_list.btn_open.click()
    app.processEvents()
    assert w._tab() == "multi" and w.picks() == [ids["od2"], ids["os2"]] and w.current["id"] == ids["od2"]
    assert w._book == "2025-12-01"                          # (the photo list: that exam's bookmark)
    # … and [Simple] shows that exam's OD | OS, too
    _press(w, "view:simple")
    assert w.picks() == [ids["od2"], ids["os2"]]
    # an exam with one eye only: that eye alone, one photo on the whole view
    w.show_patient_list()
    w.patient_list.set_exam("2025-08-20")
    w.patient_list.btn_open.click()
    app.processEvents()
    assert w.picks() == [ids["od1"]] and w.multi.count == 1 and _cells(w)[0] == [ids["od1"]]
    # 3D: the checked exam's photo in 3D; Simple is ready with the same two … (0.13.75: the list has no [3D] —
    # the exam opened, then [3D] on the photo looked at)
    w.show_patient_list()
    w.patient_list.set_exam("2026-03-02")
    w.patient_list.btn_open.click()
    app.processEvents()
    w._select_from_multi(ids["od3"])
    w._go_3d()
    app.processEvents()
    assert w._tab() == "3d" and w.current["id"] == ids["od3"] and w.picks() == [ids["od3"], ids["os3"]]
    assert _lit(w) == ["view3d"]
    # … a click on the list puts that photo in 3D too (0.13.39: each on its own eye) — selected, the other
    # photos selected staying so (0.13.81: before, os3 was let go); a photo selected already joins the 3D, a
    # click on one in 3D takes it out — and lets it go; a double click leaves 3D for Simple with the photos
    # selected before the click
    _click(app, w, ids["rf3"])
    assert w._tab() == "3d2" and w.current["id"] == ids["rf3"] and w.picks() == [ids["od3"], ids["os3"], ids["rf3"]]
    assert w.pair3d.image_ids == [ids["od3"], ids["rf3"]] and _lit(w) == ["view3d"]
    _click(app, w, ids["os3"])
    assert w._tab() == "3d2" and w.pair3d.image_ids == [ids["od3"], ids["rf3"], ids["os3"]]
    assert w.picks() == [ids["od3"], ids["os3"], ids["rf3"]]
    _click(app, w, ids["rf3"])
    assert w._tab() == "3d2" and w.pair3d.image_ids == w.picks() == [ids["od3"], ids["os3"]]
    w._press_photo(ids["rf3"])                # a double click on the list: its first click is taken back
    assert w.pair3d.image_ids == [ids["od3"], ids["os3"], ids["rf3"]]
    w._open_photo(ids["rf3"])
    app.processEvents()
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and not w.pair3d.image_ids
    assert _cells(w)[0] == [ids["od3"], ids["os3"]]
    _press(w, "view3d")                       # Simple's two in 3D; one clicked away: the 3D view of the other
    assert w._tab() == "3d2"
    _click(app, w, ids["os3"])
    assert w._tab() == "3d" and w.current["id"] == ids["od3"] and w.picks() == [ids["od3"]]
    # the one photo in 3D clicked (0.13.81 — before, it stayed): let go — nothing selected, on any page
    _click(app, w, ids["od3"])
    assert w._tab() == "3d" and w.picks() == [] and w.current is None and w.thumbs.currentRow() == -1
    assert w.eye3d._rgba is None                         # (the eye without a photo)
    assert w.lbl_status.text().startswith("선택을 모두 해제했습니다") and w.BLANK_3D in w.lbl_status.text()
    _click(app, w, ids["os3"])                # a click: that photo in 3D, selected
    assert w._tab() == "3d" and w.current["id"] == ids["os3"] and w.picks() == [ids["os3"]]
    _click(app, w, ids["od3"])
    assert w._tab() == "3d2" and w.picks() == [ids["os3"], ids["od3"]]
    _click(app, w, ids["os3"])
    _click(app, w, ids["os3"])
    assert w._tab() == "3d2" and w.pair3d.image_ids == w.picks() == [ids["od3"], ids["os3"]]
    w.pair3d.activated.emit()                 # a double click on one of the eyes: Simple with both
    app.processEvents()
    assert w._tab() == "multi" and _lit(w) == ["view:simple"]
    assert _cells(w)[0] == [ids["od3"], ids["os3"]]
    w._select_from_multi(ids["od3"])
    # from Simple [3D] puts both photos in 3D, side by side (두 장 3D — test_pair3d.py), and back again
    left, right = (c for c in w.multi.cells if c.isVisible())
    QTest_click(right.view.viewport())
    app.processEvents()
    assert w.current["id"] == ids["os3"]
    _press(w, "view3d")
    assert w._tab() == "3d2" and w.current["id"] == ids["os3"] and _lit(w) == ["view3d"]
    assert w.pair3d.image_ids == [ids["od3"], ids["os3"]]
    _press(w, "view3d")
    assert w._tab() == "multi" and _cells(w) == ([ids["od3"], ids["os3"]], ids["os3"])

    # a patient seen for one eye: that photo; 미분류: the same, its newest photo of each eye that is known
    _open(app, w, refs["park"])
    assert w._tab() == "multi" and w.picks() == [ids["p_od"]] and w.multi.count == 1
    from fundusview.ui.main_window import UNASSIGNED
    _open(app, w, UNASSIGNED)
    assert w._tab() == "multi" and w.picks() == [ids["un"]] and w.current["id"] == ids["un"]
    assert _lit(w) == ["view:simple"]
    # … a double click: Detail; a double click on the photo list there: back on Simple, as it was
    w._open_photo(ids["un"])
    assert w._tab() == "all" and w.current["id"] == ids["un"]
    w._press_photo(ids["un"])
    w._open_photo(ids["un"])
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and w.picks() == [ids["un"]]
    w._go("all")
    w._detail_from = ""                       # (Detail opened by itself: a double click goes to Simple too)
    w._leave_detail()
    assert w._tab() == "multi" and _lit(w) == ["view:simple"]
    _press(w, "view:simple")
    assert w._tab() == "multi" and _cells(w) == ([ids["un"]], ids["un"])
    # the eye filter of the strip is kept: OD only
    w.f_eye.setCurrentIndex(w.f_eye.findData("OD"))
    _open(app, w, refs["kim"])
    assert w.picks() == [ids["od3"]]
    w.f_eye.setCurrentIndex(0)

    # one click on a patient in the patient list window: the main window shows its newest OD | OS as well
    w._go("all")
    w.show_patient_list()
    w.patient_list.table.selectRow(w.patient_list.row_of(refs["park"]))
    app.processEvents()
    assert w._patient_ref == refs["park"] and w._tab() == "multi" and w.picks() == [ids["p_od"]]


def QTest_click(widget):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))


def test_simple_follows_the_clicks_and_starts_again_from_the_newest_od_and_os(win):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from fundusview.ui.thumbs import PICK_ROLE

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    od3, os3, rf3, od2, os2, od1 = (ids[k] for k in ("od3", "os3", "rf3", "od2", "os2", "od1"))
    assert w.picks() == [od3, os3] and w.multi.count == 2 and not w._own_picks()

    # a click pins the photo — with the newest OD | OS that were shown (0.13.43: three, in a row; before,
    # the first one stood alone) …
    _click(app, w, rf3)
    assert w.picks() == [od3, os3, rf3] and w.multi.count == 3 and _cells(w) == ([od3, os3, rf3], rf3)
    assert _item(w, rf3).data(PICK_ROLE) == 3 and _item(w, od3).data(PICK_ROLE) == 1 and _pinned(w) == 3
    w._toggle_pick(od3)                                    # the two let go: the one photo alone
    w._toggle_pick(os3)
    assert w.picks() == [rf3] and w.multi.count == 1 and _cells(w) == ([rf3], rf3)
    assert _item(w, rf3).data(PICK_ROLE) == 1 and _item(w, od3).data(PICK_ROLE) == 0
    assert "고정한 사진 1장" in w.multi.mode_text and _pinned(w) == 1 and w.btn_clear_picks.isVisible()
    # … the next ones join it, numbered and selected; the layout grows with them (1 → 2 → 3)
    _click(app, w, os3)
    assert w.picks() == [rf3, os3] and w.multi.count == 2 and _cells(w) == ([rf3, os3], os3)
    w.set_book("2025-12-01")                               # (another bookmark: the pinned ones stay)
    assert w.picks() == [rf3, os3] and _cells(w) == ([rf3, os3], os3)
    _click(app, w, od2)
    assert w.picks() == [rf3, os3, od2] and w.multi.count == 3 and _cells(w) == ([rf3, os3, od2], od2)
    assert _item(w, od2).data(PICK_ROLE) == 3 and "고정한 사진 3장" in w.multi.mode_text
    assert _pinned(w) == 3 and _lit(w) == ["view:simple"]
    # a click on a pinned one lets it go (the selected cell stays)
    w.set_book("2026-03-02")
    _click(app, w, os3)
    assert w.picks() == [rf3, od2] and w.multi.count == 2 and _cells(w) == ([rf3, od2], od2)
    # each photo keeps its own processing: red-free on od2, not on rf3 — and again when it is back
    w._on_action("chan:redfree")
    assert w._channel == "redfree"
    QTest_click(next(c for c in w.multi.cells if c.image_id == rf3).view.viewport())
    app.processEvents()
    assert w.current["id"] == rf3 and w._channel == "rgb"
    QTest_click(next(c for c in w.multi.cells if c.image_id == od2).view.viewport())
    app.processEvents()
    assert w.current["id"] == od2 and w._channel == "redfree"
    w._on_action("chan:redfree", False)

    # the photo clicked in, its big photo double clicked: that photo large (Detail) — selected with the pinned
    # ones (0.13.81: numbered ③; before, it was large with nothing selected) …
    _detail(app, w, od3)
    assert w._tab() == "all" and w.current["id"] == od3 and w.picks() == [rf3, od2, od3] and _lit(w) == ["view:all"]
    assert _item(w, od3).data(PICK_ROLE) == 3
    # … a click on the large one itself lets it go (0.13.81 — before, nothing): the one selected in its place large
    _click(app, w, od3)
    assert w._tab() == "all" and w.current["id"] == od2 and w.picks() == [rf3, od2]
    assert _item(w, od3).data(PICK_ROLE) == 0 and w.lbl_status.text().startswith("선택을 해제했습니다")
    # … on Detail a click on another photo of the list: Simple picking several — the pinned ones, the
    # one that was large and the one clicked (selected)
    _click(app, w, os3)
    assert w._tab() == "multi" and _lit(w) == ["view:simple"]
    assert w.picks() == [rf3, od2, os3] and _cells(w) == ([rf3, od2, os3], os3)
    _click(app, w, os3)                                    # … where more clicks add and take out, as ever
    assert w.picks() == [rf3, od2] and w._tab() == "multi"
    # the newest OD | OS (① ②): the photo large joins them (③), and a click on another photo shows them all on
    # Simple (0.13.81 — before, the two were let go without a click on them)
    _press(w, "view:simple")
    _detail(app, w, rf3)
    assert w._tab() == "all" and w.current["id"] == rf3 and w.picks() == [od3, os3, rf3]
    _click(app, w, od3)
    assert w._tab() == "multi" and w.picks() == [od3, os3, rf3] and _cells(w) == ([od3, os3, rf3], od3)
    assert _pinned(w) == 3
    # … and [Simple] starts again from the newest OD | OS, whatever was pinned
    _press(w, "view:simple")
    assert w._tab() == "multi" and w.picks() == [od3, os3] and _cells(w)[0] == [od3, os3]
    assert "Simple — 최신 OD | OS" in w.multi.mode_text and _pinned(w) == 0
    # the last pinned one let go: the newest OD | OS again
    _click(app, w, rf3)
    assert w.picks() == [od3, os3, rf3] and w._own_picks()
    _click(app, w, rf3)
    assert w.picks() == [od3, os3] and not w._own_picks() and _cells(w)[0] == [od3, os3]
    # a click on one of the two takes that one out, the other stays (0.13.53); [선택 해제]: nothing selected —
    # the empty page, Detail and 3D empty too (0.13.81: before, the newest OD | OS came back, numbered ① ②)
    _click(app, w, os3)
    assert w.picks() == [od3] and w._own_picks()
    _click(app, w, rf3)
    assert w.picks() == [od3, rf3] and w.btn_clear_picks.isVisible()
    w.btn_clear_picks.click()
    app.processEvents()
    assert w.picks() == [] and not w.btn_clear_picks.isVisible() and _cells(w)[0] == [] and w.current is None
    assert w.multi.empty.isVisible() and w.thumbs.currentRow() == -1
    assert all(w.thumbs.item(i).data(PICK_ROLE) == 0 for i in range(w.thumbs.count()))
    _press(w, "view:simple")
    assert w.picks() == [od3, os3] and _cells(w)[0] == [od3, os3]
    # a double click on a cell: that photo large (Detail, 0.13.12) — the photos of Simple as they were
    cell = next(c for c in w.multi.cells if c.image_id == os3)
    QTest.mouseDClick(cell.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    app.processEvents()
    assert w._tab() == "all" and w.current["id"] == os3 and w.picks() == [od3, os3]

    # a patient with one eye's photos: the one photo; a click on another photo adds to it (0.13.43),
    # and a click on a shown photo takes it off again
    w.f_eye.setCurrentIndex(w.f_eye.findData("OD"))
    _open(app, w, refs["kim"])
    assert w.picks() == [od3] and w.multi.count == 1
    _click(app, w, rf3)
    assert w.picks() == [od3, rf3] and w.multi.count == 2 and _cells(w) == ([od3, rf3], rf3)
    _click(app, w, od3)
    assert w.picks() == [rf3] and w.multi.count == 1
    w.f_eye.setCurrentIndex(0)


def test_the_last_photo_picked_clicked_again_leaves_nothing_picked(win):
    """0.13.69: the one photo picked (①) clicked again lets it go — nothing picked, nothing selected: an empty
    Simple page, no number, no frame and no photo of the list selected. Before, the newest OD | OS came back
    at once, numbered: an exam with one eye's photo kept ① whatever was clicked. [Simple] puts the newest
    OD | OS up again; a click on the list puts that photo up (selected) again."""
    from fundusview.ui.thumbs import PICK_ROLE

    app, w, db, refs, ids = win
    od3, os3, rf3, od1 = (ids[k] for k in ("od3", "os3", "rf3", "od1"))
    _open(app, w, refs["kim"])
    w.show_patient_list()
    w.patient_list.set_exam("2025-08-20")                  # an exam with one eye only: that one photo, ①
    w.patient_list.btn_open.click()
    app.processEvents()
    assert w.picks() == [od1] and _item(w, od1).data(PICK_ROLE) == 1 and _cells(w)[0] == [od1]

    def nothing_picked():
        assert w._tab() == "multi" and w.picks() == [] and not w._own_picks() and _lit(w) == ["view:simple"]
        assert all(w.thumbs.item(i).data(PICK_ROLE) == 0 for i in range(w.thumbs.count()))
        assert w.thumbs.currentRow() == -1 and not w.thumbs.selectedItems()
        assert _cells(w)[0] == [] and w.multi.empty.isVisible() and w.BLANK_SIMPLE in w.multi.empty.text()
        assert w.lbl_status.text().startswith("선택을 모두 해제했습니다") and not w.btn_clear_picks.isVisible()
        assert w.current is None                           # (0.13.81: no photo looked at — Detail · 3D empty too)

    _click(app, w, od1)
    nothing_picked()
    _click(app, w, od1)                                    # clicked again: up again, ① and selected
    assert w.picks() == [od1] and _item(w, od1).data(PICK_ROLE) == 1 and _cells(w) == ([od1], od1)
    assert w.thumbs.currentItem() is _item(w, od1)
    _click(app, w, od1)
    nothing_picked()
    # [Simple]: the newest OD | OS again (here the one photo)
    _press(w, "view:simple")
    assert w.picks() == [od1] and _cells(w)[0] == [od1] and _item(w, od1).data(PICK_ROLE) == 1
    # a double click on it: Detail of that photo — its first click (the photo let go) taken back
    w._press_photo(od1)
    assert w.picks() == [] and w.thumbs.currentRow() == -1
    w._open_photo(od1)
    app.processEvents()
    assert w._tab() == "all" and w.current["id"] == od1 and w.picks() == [od1]
    assert w.thumbs.currentItem() is _item(w, od1)
    _press(w, "view:simple")

    # on Detail the photo shown, numbered (① as Simple put it up), clicked again: let go there, too — and Detail
    # is empty, as every page (0.13.81: before, the photo stayed large, and a click on it again did nothing)
    w.open_large(od1)
    app.processEvents()
    assert w._tab() == "all" and _item(w, od1).data(PICK_ROLE) == 1
    w._press_photo(od1)
    assert w._tab() == "all" and w.picks() == [] and _item(w, od1).data(PICK_ROLE) == 0
    assert w.current is None and not w.view2d.has_image() and w.view2d.empty_text == w.BLANK_DETAIL
    assert not w.ov_macula.has_image() and not w.ov_zoom.has_image() and w.thumbs.currentRow() == -1
    assert w.lbl_status.text().startswith("선택을 모두 해제했습니다") and w.BLANK_DETAIL in w.lbl_status.text()
    w._press_photo(od1)                                    # clicked again: large again, ①
    assert w._tab() == "all" and w.picks() == [od1] and w.current["id"] == od1 and w.view2d.has_image()
    assert _item(w, od1).data(PICK_ROLE) == 1 and w.thumbs.currentItem() is _item(w, od1)
    assert w.view2d.empty_text == ""
    _press(w, "view:simple")
    # … a double click there goes back to Simple with the photo as it was picked (its first click taken back)
    w.open_large(od1)
    app.processEvents()
    w._press_photo(od1)
    w._open_photo(od1)
    app.processEvents()
    assert w._tab() == "multi" and w.picks() == [od1] and _cells(w)[0] == [od1]

    # the newest OD | OS (① ②): one clicked away, then the other — nothing picked, not the two again
    w.show_patient_list()
    w.patient_list.set_exam("2026-03-02")
    w.patient_list.btn_open.click()
    app.processEvents()
    assert w.picks() == [od3, os3]
    _click(app, w, os3)
    assert w.picks() == [od3] and _item(w, od3).data(PICK_ROLE) == 1
    _click(app, w, od3)
    nothing_picked()
    _click(app, w, rf3)                                    # a click: that photo alone, ①
    assert w.picks() == [rf3] and _cells(w) == ([rf3], rf3) and _item(w, rf3).data(PICK_ROLE) == 1
    # Multi with one photo: let go — the empty Simple page as well
    w.show_picked()
    app.processEvents()
    assert w._tab() == "multi" and _lit(w) == ["view:multi"] and _cells(w)[0] == [rf3]
    _click(app, w, rf3)
    nothing_picked()
    # [선택 해제]: nothing selected too (0.13.81 — before, the newest OD | OS came back, numbered)
    _click(app, w, rf3)
    w.btn_clear_picks.click()
    app.processEvents()
    nothing_picked()


def test_nothing_selected_is_nothing_shown_on_every_page(win):
    """0.13.81: the photos selected are one selection for Simple · Detail · 3D. The last one let go, on any of
    them: no photo looked at anywhere — [Detail] and [3D] open empty (before, the photo let go on Simple was still
    large there), another 날짜 책갈피 or ← / → put no photo up (before, the list's first came up); a click on the
    list puts that photo up, selected, where it was clicked. On Detail ◀ ▶ pass the selection on: the photo large
    is the photo framed, with its number."""
    from PySide6.QtCore import Qt

    from fundusview.ui.thumbs import PICK_ROLE

    app, w, db, refs, ids = win
    od3, os3, rf3, od2, os2 = (ids[k] for k in ("od3", "os3", "rf3", "od2", "os2"))
    _open(app, w, refs["kim"])
    _all(w)
    _click(app, w, os3)
    _click(app, w, od3)                                    # Simple: the two let go — nothing selected
    assert w.picks() == [] and w.current is None and _cells(w)[0] == [] and w.multi.empty.isVisible()

    def empty_detail():
        assert w._tab() == "all" and w.current is None and w.picks() == [] and w.thumbs.currentRow() == -1
        assert not w.view2d.has_image() and w.view2d.empty_text == w.BLANK_DETAIL
        assert not w.ov_macula.has_image() and not w.ov_zoom.has_image()

    _press(w, "view:all")                                  # [Detail]: empty, saying so
    empty_detail()
    assert w.BLANK_DETAIL in w.lbl_status.text()
    w._step(1)                                             # ← / →: no photo to go on from
    w._on_action("next")
    empty_detail()
    w.set_book("2025-12-01")                               # another bookmark: no photo put up
    empty_detail()
    _all(w)
    empty_detail()
    w._on_action("chan:redfree")                           # (the tools with no photo: nothing to do)
    w._on_action("chan:redfree", False)
    w.open_rd3d("whole")
    assert w.lbl_status.text() == "Detach 3D — 사진을 먼저 고르세요" and not w._field3d_on
    _press(w, "view3d")                                    # [3D]: the eye without a photo
    assert w._tab() == "3d" and w.current is None and w.eye3d._rgba is None and w.BLANK_3D in w.lbl_status.text()
    _press(w, "view3d")                                    # back to Detail, still empty
    empty_detail()

    # a click on the list on the empty Detail: that photo large, selected (①)
    _click(app, w, od2)
    assert w._tab() == "all" and w.current["id"] == od2 and w.picks() == [od2] and w.view2d.has_image()
    assert _item(w, od2).data(PICK_ROLE) == 1 and w.thumbs.currentItem() is _item(w, od2)
    # ◀ ▶: the photo stepped to takes its place among the photos selected, with its number
    row = w.thumbs.currentRow()
    nxt = w.thumbs.item(row + 1).data(Qt.ItemDataRole.UserRole)
    w._step(1)
    assert w.current["id"] == nxt and w.picks() == [nxt] and _item(w, nxt).data(PICK_ROLE) == 1
    assert _item(w, od2).data(PICK_ROLE) == 0
    w._step(-1)
    assert w.current["id"] == od2 and w.picks() == [od2]
    # [Detail] again: Simple, with the photo selected
    _press(w, "view:all")
    assert w._tab() == "multi" and _cells(w) == ([od2], od2) and _lit(w) == ["view:simple"]
    # 3D: the one photo let go there — nothing selected on Simple and Detail either
    _press(w, "view3d")
    assert w._tab() == "3d" and w.current["id"] == od2
    _click(app, w, od2)
    assert w._tab() == "3d" and w.picks() == [] and w.current is None and w.eye3d._rgba is None
    _press(w, "view3d")
    assert w._tab() == "multi" and _cells(w)[0] == [] and w.multi.empty.isVisible()
    _press(w, "view:all")
    empty_detail()
    # a double click on the list on the empty Detail: that photo large, selected (not the newest OD | OS on Simple)
    w._press_photo(os2)
    w._open_photo(os2)
    app.processEvents()
    assert w._tab() == "all" and w.current["id"] == os2 and w.picks() == [os2]
    # from Simple's empty page a click puts the photo up, its big photo double clicked: Detail with that photo
    # selected (before: large, nothing selected)
    _click(app, w, os2)
    empty_detail()
    _press(w, "view:all")
    assert w._tab() == "multi" and w.multi.empty.isVisible()
    _detail(app, w, rf3)
    assert w._tab() == "all" and w.current["id"] == rf3 and w.picks() == [rf3]
    assert _item(w, rf3).data(PICK_ROLE) == 1


def test_simple_with_nothing_picked_and_multi_is_16_photos(win):
    from PySide6.QtCore import Qt

    from fundusview.ui.thumbs import PICK_ROLE

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    od3, os3, rf3, od2, os2, od1 = (ids[k] for k in ("od3", "os3", "rf3", "od2", "os2", "od1"))
    _all(w)                                                # (전체: the photos of every exam in the list)
    strip = w._strip_ids()
    assert len(strip) == 7
    montage = w.tb_cmd.widgetForAction(w.acts["montage"])

    # nothing pinned: the newest OD | OS, no [선택 해제], no numbers in the list
    assert w._tab() == "multi" and w.picks() == [od3, os3] and _lit(w) == ["view:simple"]
    assert w.multi.count == 2 and _cells(w) == ([od3, os3], od3) and w.multi_bar.isVisible()
    assert not w.btn_clear_picks.isVisible() and _pinned(w) == 0
    # (0.13.53: the two numbered ① ② as picked, the others not)
    assert [w.thumbs.item(i).data(PICK_ROLE) for i in range(w.thumbs.count())
            if w.thumbs.item(i).data(Qt.ItemDataRole.UserRole) in (od3, os3)] == [1, 2]
    assert all(w.thumbs.item(i).data(PICK_ROLE) == 0 for i in range(w.thumbs.count())
               if w.thumbs.item(i).data(Qt.ItemDataRole.UserRole) not in (od3, os3))

    # a click on one of the two takes it out (the other stays); a click on another photo adds it — only the
    # picked ones are shown, the clicked one selected; the layout grows with them: 1 → 2 → 3 → 4 → 6
    for iid, picked, count in ((os3, [od3], 1), (os3, [od3, os3], 2), (od2, [od3, os3, od2], 3),
                               (os2, [od3, os3, od2, os2], 4), (od1, [od3, os3, od2, os2, od1], 6)):
        _click(app, w, iid)
        assert w.multi.count == count and _cells(w) == (picked, picked[-1])
        assert _item(w, picked[-1]).data(PICK_ROLE) == len(picked)
    assert w.current["id"] == od1 and "고정한 사진 5장" in w.multi.mode_text
    assert _pinned(w) == 5 and w.btn_clear_picks.isVisible()
    assert not montage.isEnabled() and "섞여" in w.acts["montage"].toolTip()      # (0.13.55: OD and OS — off)
    # its processing is that photo's own: the cells of the others stay as they were
    before = {c.image_id: c.view._rgb.copy() for c in w.multi.cells if c.isVisible() and c.image_id}
    w._on_action("chan:redfree")
    after = {c.image_id: c.view._rgb for c in w.multi.cells if c.isVisible() and c.image_id}
    assert not (after[od1] == before[od1]).all()
    assert all((after[k] == before[k]).all() for k in before if k != od1)

    # a click on a picked photo takes it away; the layout shrinks; the selected cell stays
    _click(app, w, os3)
    assert w.picks() == [od3, od2, os2, od1] and w.multi.count == 4 and _cells(w) == ([od3, od2, os2, od1], od1)
    assert _item(w, os3).data(PICK_ROLE) == 0 and _item(w, od2).data(PICK_ROLE) == 2
    # … the selected one: the photo that comes into its place is selected (and keeps its own processing)
    _click(app, w, od1)
    assert w.picks() == [od3, od2, os2] and _cells(w) == ([od3, od2, os2], os2) and w._channel == "rgb"
    _click(app, w, od1)                                    # back: red-free as it was left
    assert _cells(w) == ([od3, od2, os2, od1], od1) and w._channel == "redfree"
    w._on_action("chan:redfree", False)
    _click(app, w, od1)
    _click(app, w, os2)
    assert w.picks() == [od3, od2] and w.multi.count == 2

    # a double click on a big photo: that photo large (Detail) — the picks stay as they were
    _detail(app, w, od2)
    assert w._tab() == "all" and w.current["id"] == od2 and w.picks() == [od3, od2]
    _back(app, w)                                          # on Detail a double click on the photo shown goes back …
    assert w._tab() == "multi" and w.picks() == [od3, od2] and _cells(w)[0] == [od3, od2]
    _detail(app, w, rf3)                                   # … and from there one not picked, clicked in, opens large too —
    assert w._tab() == "all" and w.current["id"] == rf3 and w.picks() == [od3, od2, rf3]   # selected (0.13.81)
    # on Detail a click on another photo: Simple with it (as a click does); its big photo double clicked: large
    _click(app, w, od3)
    assert w._tab() == "multi" and w.picks() == [od3, od2, rf3]
    _detail(app, w, od3)
    assert w._tab() == "all" and w.current["id"] == od3 and w.picks() == [od3, od2, rf3]

    # [Multi] (from Detail, photos picked): those photos only, Multi lit; [Multi] again: 16장 보기 — every
    # photo, the picked ones still numbered
    _press(w, "view:multi")
    assert w._tab() == "multi" and _lit(w) == ["view:multi"] and _cells(w)[0] == [od3, od2, rf3]
    assert w.multi_bar.isVisible() and "16장 보기로" in w.lbl_status.text()
    _press(w, "view:multi")
    assert w._tab() == "grid" and _lit(w) == [] and not w.multi_bar.isVisible()
    assert len(w.grid.items()) == 7 and w.grid._picks == {od3: 1, od2: 2, rf3: 3}
    assert w.lbl_grid_picks.isVisible() and w.lbl_grid_picks.text().startswith("3장 선택") and montage.isEnabled()
    assert not hasattr(w, "btn_grid_open")                 # ([고른 사진 보기] was the same as [Multi]: gone)
    # a click on 16장 보기 picks there (numbered), again lets it go; [Multi]: the picked ones only
    w.grid.pressed.emit(os2)
    assert w.picks() == [od3, od2, rf3, os2] and w.grid._picks[os2] == 4 and w._tab() == "grid"
    w.grid.pressed.emit(od3)
    assert w.picks() == [od2, rf3, os2] and w.lbl_grid_picks.text().startswith("3장 선택")
    _press(w, "view:multi")
    assert w._tab() == "multi" and _lit(w) == ["view:multi"] and _cells(w)[0] == [od2, rf3, os2]
    _press(w, "view:multi")
    assert w._tab() == "grid" and w.picks() == [od2, rf3, os2]
    # 선택 해제 lets them all go; with nothing picked [Multi] says to pick first and 16장 보기 stays
    w.btn_grid_clear.click()
    assert w.picks() == [] and w.grid._picks == {} and not w.lbl_grid_picks.isVisible() and w._tab() == "grid"
    _press(w, "view:multi")
    assert w._tab() == "grid" and _lit(w) == [] and w.lbl_status.text() == w.PICK_FIRST_HINT
    # Simple's newest OD | OS are not picks of one's own: [Multi] on Simple is 16장 보기, nothing picked
    _press(w, "view:simple")
    assert w.picks() == [od3, os3] and _lit(w) == ["view:simple"]
    _press(w, "view:multi")
    assert w._tab() == "grid" and w.picks() == [] and w.grid._picks == {}
    _press(w, "view:simple")
    _click(app, w, od2)                                    # (pinned by hand, with the two shown: picks, numbered on 16장)
    _click(app, w, os3)                                    # (… one of them let go)
    _press(w, "view:multi")
    assert w._tab() == "grid" and w.grid._picks == {od3: 1, od2: 2}
    _press(w, "view:multi")                                # … and [Multi] shows them
    assert w._tab() == "multi" and _lit(w) == ["view:multi"] and _cells(w)[0] == [od3, od2]


def test_a_double_click_opens_detail_and_another_goes_back(win):
    """Detail: a double click on a photo opens it large, a double click on the big photo goes to Simple
    (the photos picked as they are) wherever Detail was opened from; [Detail] again goes back to the view
    it came from, as it was: Simple · Multi with their photos, 16장 보기, 3D. A double click on the 3D
    eye: Simple, too."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    od3, os3, od2, os2 = ids["od3"], ids["os3"], ids["od2"], ids["os2"]

    def dclick(view):
        QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(60, 60))
        app.processEvents()

    # Simple with three photos pinned: a cell double clicked — Detail with its photo (0.13.12), the big
    # photo double clicked — back; a photo of the list double clicked — Detail; the big photo double
    # clicked — back, the three photos as they were, that photo selected
    _all(w)
    _click(app, w, od2)                                    # (joins the newest OD | OS shown: three, 0.13.43)
    assert w.picks() == [od3, os3, od2] and w._own_picks()
    dclick(next(c for c in w.multi.cells if c.image_id == os3).view)
    assert w._tab() == "all" and w.current["id"] == os3 and _lit(w) == ["view:all"]
    dclick(w.view2d)
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and w.picks() == [od3, os3, od2]
    assert _cells(w) == ([od3, os3, od2], os3)
    # a double click on a photo of the list (0.13.88): its first click only — Detail does not open (QTest's
    # double click sends the double-click event alone: nothing happens); Detail is a double click on a big
    # photo of the page
    _click(app, w, os2, double=True)
    assert w._tab() == "multi" and w.picks() == [od3, os3, od2] and _lit(w) == ["view:simple"]
    _detail(app, w, os3)
    assert w._tab() == "all" and w.current["id"] == os3 and _lit(w) == ["view:all"]
    assert not w.view2d.loupe_on
    dclick(w.view2d)
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and w.picks() == [od3, os3, od2]
    assert _cells(w) == ([od3, os3, od2], os3) and not w.view2d.loupe_on
    # from the photo list the same; ◀ ▶ on Detail in between do not change where it goes back to (they pass the
    # selection on, 0.13.81: the photo stepped to takes od2's place, ③)
    _detail(app, w, od2)
    assert w._tab() == "all" and w.current["id"] == od2
    w._step(1)
    assert w.current["id"] != od2 and w.picks() == [od3, os3, w.current["id"]]
    w._step(-1)
    assert w.current["id"] == od2 and w.picks() == [od3, os3, od2]
    dclick(w.view2d)
    assert w._tab() == "multi" and w.picks() == [od3, os3, od2]
    # 16장 보기 ([Multi] on Simple): a photo double clicked — Simple, the photos picked as they are
    _press(w, "view:multi")
    assert w._tab() == "grid"
    w.grid.activated.emit(od2)
    app.processEvents()
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and w.picks() == [od3, os3, od2]
    # Detail opened from 16장 보기 · from Multi ([Detail]): the big photo double clicked — Simple
    _press(w, "view:multi")
    assert w._tab() == "grid"
    _press(w, "view:all")
    assert w._tab() == "all"
    dclick(w.view2d)
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and w.picks() == [od3, os3, od2]
    _press(w, "view:multi")
    _press(w, "view:multi")
    assert w._tab() == "multi" and _lit(w) == ["view:multi"]
    _press(w, "view:all")
    assert w._tab() == "all" and _lit(w) == ["view:all"]
    dclick(w.view2d)
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and _cells(w)[0] == [od3, os3, od2]
    # [Detail] pressed on 3D, the big photo double clicked: Simple; the 3D eye double clicked: Simple
    w._go("3d")
    _press(w, "view:all")
    assert w._tab() == "all"
    dclick(w.view2d)
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and w.picks() == [od3, os3, od2]
    w._go("3d")
    assert w.eye3d.dblclick_leaves
    QTest.mouseDClick(w.eye3d, Qt.MouseButton.LeftButton, pos=QPoint(60, 60))
    app.processEvents()
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and w.picks() == [od3, os3, od2]
    w._go("3d")
    # with a measuring tool a double click is the tool's (Detail stays)
    _press(w, "view:all")
    w._on_action("tool:length")
    dclick(w.view2d)
    assert w._tab() == "all"
    w._on_action("tool:zoom")
    # [Detail] again (or Ctrl+5): Detail off — back where it was opened from, as a double click; 0.13.75:
    # opened from 3D, the photos 3D was opened from (another view puts 3D away)
    _press(w, "view:all")
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and w.picks() == [od3, os3, od2]
    _press(w, "view:multi")                                # (16장 보기 · the picked photos)
    if w._tab() == "grid":
        _press(w, "view:multi")
    _press(w, "view:all")
    assert w._tab() == "all" and _lit(w) == ["view:all"]
    _press(w, "view:all")
    assert w._tab() == "multi" and _lit(w) == ["view:multi"] and _cells(w)[0] == [od3, os3, od2]
    w._go("grid")
    w.view_acts["all"].trigger()
    assert w._tab() == "all"
    w.view_acts["all"].trigger()
    assert w._tab() == "grid" and _lit(w) == []
    # Multi (the picked photos only): a cell double clicked — Simple, as [Simple]: the newest OD | OS
    _press(w, "view:multi")
    assert w._tab() == "multi" and _lit(w) == ["view:multi"] and _cells(w)[0] == [od3, os3, od2]
    dclick(next(c for c in w.multi.cells if c.image_id == od2).view)
    assert w._tab() == "multi" and _lit(w) == ["view:simple"] and w.picks() == [od3, os3]
    dclick(next(c for c in w.multi.cells if c.image_id == os3).view)       # … and on Simple: Detail
    assert w._tab() == "all" and _lit(w) == ["view:all"] and w.current["id"] == os3


def test_a_new_photo_takes_its_eyes_place(win):
    """새 영상 자동 표시 on Simple: the newest OD | OS again, the new photo selected — unless the photos
    there were changed by hand, then the new photo is shown large."""
    from fundusview.importer import ImportResult
    from fundusview.models import ExtractedMeta

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    assert w.picks() == [ids["od3"], ids["os3"]]
    folder = os.path.dirname(db.get_image(ids["od3"])["file_path"])
    assert db.upsert_patient(ExtractedMeta(patient_id="K001")) == refs["kim"]
    new = db.insert_image(patient_ref=refs["kim"], exam_date="2026-04-01", exam_time="09:00:00", laterality="OS",
                          modality="color", file_path=os.path.join(folder, "p2.png"), sha256="new")
    w._results.append(ImportResult("imported", "new.png", "김영수", image_id=new, patient_ref=refs["kim"]))
    w._flush_results()
    app.processEvents()
    assert w._tab() == "multi" and w.picks() == [ids["od3"], new] and _cells(w) == ([ids["od3"], new], new)
    assert w._book == "2026-04-01" and w._strip_ids() == [new]      # the list: the new photo's bookmark
    assert w.book_bar.tabText(1).startswith("2026-04-01")
    # a photo pinned by hand: it stays; the new photo is shown large — and [Simple] puts the newest
    # OD | OS on the page again
    w._toggle_pick(ids["od3"])                             # (0.13.53: od3 unpicked — the new photo alone)
    assert w.picks() == [new] and w._own_picks()
    new_od = db.insert_image(patient_ref=refs["kim"], exam_date="2026-04-01", exam_time="09:02:00", laterality="OD",
                             modality="color", file_path=os.path.join(folder, "p3.png"), sha256="new_od")
    w._results.append(ImportResult("imported", "new_od.png", "김영수", image_id=new_od, patient_ref=refs["kim"]))
    w._flush_results()
    app.processEvents()
    assert w._tab() == "all" and w.current["id"] == new_od and w.picks() == [new]
    assert w._strip_ids() == [new_od, new]
    _press(w, "view:simple")
    assert w.picks() == [new_od, new] and not w._own_picks()


def test_arrows_at_the_sides_of_a_photo_and_the_arrow_keys(win):
    """◀ ▶ come up at the left / right side of a photo under the mouse and go to the photo before /
    after it, as ← / → do — Detail: of the photo list; Simple (and Multi): in a cell's place the photo of
    the same eye before / after it; ← / → on the photo list go through the photos on the page."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    od3, os3, rf3, od2, os2, od1, sheet = (ids[k] for k in ("od3", "os3", "rf3", "od2", "os2", "od1", "sheet"))
    assert w._strip_ids() == [rf3, od3, os3]                       # the newest exam's bookmark: OD, then OS
    _all(w)                                                        # 전체: every exam
    strip = w._strip_ids()
    assert strip == [rf3, od3, od2, sheet, od1, os3, os2]          # OD newest first, then OS

    def hover(view, side):
        vp = view.viewport()
        x = {"left": 20, "right": vp.width() - 20, "middle": vp.width() // 2}[side]
        QTest.mouseMove(vp, QPoint(x, vp.height() // 2))

    def press(button):
        assert button.isVisible()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        app.processEvents()

    # -- Detail: the big photo double clicked (◀ ▶ there go through the photo list) ---------------------
    _detail(app, w, od3)
    app.processEvents()
    nav = w.nav2d
    before, after = nav.buttons[-1], nav.buttons[1]
    assert w._tab() == "all" and w.current["id"] == od3 and nav.available() == (True, True)
    assert not before.isVisible() and not after.isVisible()      # not until the mouse is at a side
    hover(w.view2d, "right")
    assert after.isVisible() and not before.isVisible()
    assert after.x() > w.view2d.viewport().width() * 0.8          # at the right edge, half way up
    assert abs(after.geometry().center().y() - w.view2d.viewport().height() // 2) <= 2
    hover(w.view2d, "middle")
    assert not before.isVisible() and not after.isVisible()
    hover(w.view2d, "left")
    assert before.isVisible() and not after.isVisible() and before.x() < 40
    press(before)                                                 # ◀: the photo before it
    assert w._tab() == "all" and w.current["id"] == rf3 and w.thumbs.currentRow() == 0
    assert w.picks() == [rf3, os3]                                # (0.13.81: in od3's place, ①, as it is large)
    assert nav.available() == (False, True) and not before.isVisible()   # the first one: nothing before it
    hover(w.view2d, "left")
    assert not before.isVisible()
    hover(w.view2d, "right")
    press(after)
    press(after)
    assert w.current["id"] == od2
    # ← / → on the photo, and on the photo list
    QTest.keyClick(w.view2d, Qt.Key.Key_Right)
    assert w.current["id"] == sheet
    QTest.keyClick(w.view2d, Qt.Key.Key_Left)
    QTest.keyClick(w.view2d, Qt.Key.Key_Left)
    assert w.current["id"] == od3
    QTest.keyClick(w.thumbs, Qt.Key.Key_Right)
    assert w.current["id"] == od2 and w._tab() == "all"
    w._select_from_multi(os2)                                     # the last one: nothing after it
    assert nav.available() == (True, False)
    QTest.keyClick(w.view2d, Qt.Key.Key_Right)
    assert w.current["id"] == os2
    QTest.keyClick(w, Qt.Key.Key_Left)                            # (a key no control took: the window's)
    assert w.current["id"] == os3
    # the photo large was selected in the place of the one before it (0.13.81): od2 last, as ①; os2 was put up
    # without being selected (not by a click): stepping from it passes nothing on
    assert w.picks() == [od2, os3]

    # -- Simple: ◀ ▶ on a cell — in its place the photo of the same eye before / after it (newer / older);
    #    ← / → in the cell the same; ← / → on the photo list go through the photos on it -------------------
    _press(w, "view:simple")
    assert _cells(w)[0] == [od3, os3]
    assert w._eye_ids(od3) == [rf3, od3, od2, sheet, od1] and w._eye_ids(os3) == [os3, os2]
    cells = [c for c in w.multi.cells if c.isVisible() and c.image_id]
    assert cells[0].nav.available() == (True, True)               # OD: rf3 before, od2 after
    assert cells[1].nav.available() == (False, True)              # OS: the newest — nothing before it
    hover(cells[0].view, "right")
    assert cells[0].nav.buttons[1].isVisible() and not cells[0].nav.buttons[-1].isVisible()
    press(cells[0].nav.buttons[1])                                # ▶ on OD: the older OD photo, in its place
    assert _cells(w) == ([od2, os3], od2) and w.picks() == [od2, os3]
    hover(cells[1].view, "right")
    press(cells[1].nav.buttons[1])                                # ▶ on OS
    assert _cells(w) == ([od2, os2], os2) and cells[1].nav.available() == (True, False)
    QTest.keyClick(cells[0].view, Qt.Key.Key_Left)                # ← in the OD cell: back to the newer one
    assert _cells(w) == ([od3, os2], od3)
    hover(cells[0].view, "left")
    press(cells[0].nav.buttons[-1])                               # ◀: the red-free of that day
    assert _cells(w) == ([rf3, os2], rf3) and cells[0].nav.available() == (False, True)
    QTest.keyClick(cells[0].view, Qt.Key.Key_Right)
    # a photo on another cell is passed over: od2 picked too, ▶ on od3 goes to the one after od2
    _click(app, w, od2)
    assert _cells(w) == ([od3, os2, od2], od2)
    cells = [c for c in w.multi.cells if c.isVisible() and c.image_id]
    w._step_cell(od3, 1)
    assert _cells(w) == ([sheet, os2, od2], sheet) and w.picks() == [sheet, os2, od2]
    w._step_cell(sheet, -1)
    assert _cells(w) == ([od3, os2, od2], od3)
    # ← / → on the photo list: through the photos on the page
    QTest.keyClick(w.thumbs, Qt.Key.Key_Right)
    assert _cells(w) == ([od3, os2, od2], os2)
    QTest.keyClick(w.thumbs, Qt.Key.Key_Left)
    assert _cells(w) == ([od3, os2, od2], od3) and w.picks() == [od3, os2, od2]
    # 이전 / 다음 of the toolbar (PageUp · PageDown): as ◀ ▶ on the selected cell — the same eye, in its place
    w._on_action("next")
    assert _cells(w) == ([sheet, os2, od2], sheet) and w.picks() == [sheet, os2, od2] and w._tab() == "multi"
    w._on_action("prev")
    assert _cells(w) == ([od3, os2, od2], od3)
    w._on_action("prev")                                          # (rf3 before od3)
    assert _cells(w) == ([rf3, os2, od2], rf3)
    w._on_action("prev")                                          # nothing before it: stays
    assert _cells(w) == ([rf3, os2, od2], rf3)


@pytest.mark.parametrize("way", ["grid", "odos"])
def test_the_last_patient_comes_back_on_16_photos_or_simple(tmp_path, way):
    """At the start the patient of the last session is behind the patient list — on Simple with its
    newest OD | OS (the first setting: also for settings of before, once), or on 16장 보기 when that
    was chosen — so that closing the list without picking a patient shows that first."""
    import time

    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    db, refs, ids = _library(tmp_path)
    s = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False, last_patient="K001",
                 open_view="grid", ui_version=7 if way == "odos" else MainWindow.UI_VERSION)
    w = MainWindow(s, db)
    assert s.open_view == way and s.ui_version == MainWindow.UI_VERSION       # (7 → 8: Simple, once)
    try:
        w.show()
        end = time.time() + 5
        while w._patient_ref is None and time.time() < end:      # (the start-up runs 200 ms after the window)
            app.processEvents()
            time.sleep(0.01)
        app.processEvents()
        assert w._patient_ref == refs["kim"] and w.patient_list.isVisible()
        if way == "grid":
            assert w._tab() == "grid" and _lit(w) == [] and w.picks() == [] and len(w.grid.items()) == 7
        else:
            assert w._tab() == "multi" and _lit(w) == ["view:simple"]
            assert _cells(w) == ([ids["od3"], ids["os3"]], ids["od3"])
    finally:
        w.close()
        db.close()


def test_no_macula_and_disc_on_simple(win, tmp_path):
    """0.13.34: no [황반 · 디스크] on the Simple · Multi row any more (the owner asked) — a cell is its photo
    alone (the macula and the disc enlarged: on Detail, as before). A double click on a cell's photo opens
    it large (Detail, 0.13.12), and one there goes back. A settings file of before (switched on) still opens."""
    import json

    from PySide6.QtWidgets import QAbstractButton

    from fundusview.config import Settings
    from fundusview.ui.image_view import ImageView

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    od3, os3 = ids["od3"], ids["os3"]
    assert w._tab() == "multi" and w.multi_bar.isVisible()
    names = [b.text() for b in w.multi_bar.findChildren(QAbstractButton)]
    assert not any(k in t for t in names for k in ("황반", "디스크", "Macula", "Optic Disc"))
    cells = [c for c in w.multi.cells if c.isVisible() and c.image_id]
    assert sorted(c.image_id for c in cells) == sorted([od3, os3])
    assert all(c.findChildren(ImageView) == [c.view] for c in cells)
    # a double click on the cell's photo: that photo large (Detail) — and back with a double click there
    os_cell = next(c for c in cells if c.image_id == os3)
    os_cell.view.activated.emit()
    assert w._tab() == "all" and w.current["id"] == os3
    w.view2d.activated.emit()
    assert w._tab() == "multi"
    # settings saved by 0.13.33 or before, with 황반 · 디스크 switched on: read as before, that key left out
    old = tmp_path / "old_settings.json"
    old.write_text(json.dumps({"simple_closeups": True, "open_view": "grid"}), encoding="utf-8")
    s = Settings.load(old)
    assert s.open_view == "grid" and not hasattr(s, "simple_closeups")


def test_the_cell_title_lies_on_the_photo(win):
    """Simple · Multi: a cell's number · OD/OS · date is on its photo's top-left corner, not in a bar above
    it — the photo has the cell's whole height; a click there is the photo's (it selects the cell)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    left, right = (c for c in w.multi.cells if c.isVisible())
    for c in (left, right):
        lab, view = c.label, c.view
        assert lab.isVisible() and lab.parentWidget() is view          # on the photo pane ...
        assert view.y() <= 4 and view.height() >= c.height() - 8        # ... which fills the cell
        assert view.rect().contains(lab.geometry()) and lab.y() < 20
        port = view.viewport()
        assert view.childAt(lab.geometry().center()) is port            # the mouse goes through it
    # a click on the title of the other cell selects it
    QTest.mouseClick(right.view.viewport(), Qt.MouseButton.LeftButton, pos=right.label.geometry().center())
    app.processEvents()
    assert right.selected and w.current["id"] == right.image_id
    # an empty cell has no title
    w.multi.set_count(4)
    app.processEvents()
    empty = [c for c in w.multi.cells if c.isVisible() and c.image_id is None]
    assert empty and not any(c.label.isVisible() for c in empty)


def test_the_photo_being_adjusted_is_framed_in_blue(win):
    """Simple · Multi: the photo the processing toolbar works on (the cell clicked last) is framed in blue
    — the frame only: no 보정 badge after its title (0.13.12)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from fundusview.ui import theme

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    od3, os3 = ids["od3"], ids["os3"]
    cells = [c for c in w.multi.cells if c.isVisible() and c.image_id]
    assert [c.image_id for c in cells] == [od3, os3]

    def framed():
        return [c.image_id for c in w.multi.cells if c.isVisible() and theme.ACCENT.lower() in c.styleSheet().lower()]

    assert [w.current["id"]] == framed()
    assert not any(hasattr(c, "badge") for c in w.multi.cells)
    # a click on the other cell: the frame goes with it (and the processing with it)
    other = next(c for c in cells if c.image_id != w.current["id"])
    QTest.mouseClick(other.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    app.processEvents()
    assert [other.image_id] == [w.current["id"]] == framed()
    _click(app, w, os3)                                    # (0.13.53: os3 unpicked — od3 alone)
    assert [c.image_id for c in w.multi.cells if c.isVisible() and c.image_id] == [od3]


def test_the_version_is_in_sight_in_the_status_bar_and_the_title(win):
    """0.13.45: the program's version at the right end of the status bar, and in the window's title."""
    from fundusview import __version__

    win = win[1]
    assert win.lbl_version.text() == f"v{__version__}"
    assert win.lbl_version.isVisibleTo(win)
    assert win.statusBar().isAncestorOf(win.lbl_version)
    assert f"v{__version__}" in win.windowTitle()


def test_the_exe_and_the_installer_carry_the_version_in_their_properties():
    """0.13.45: FundusViewer.exe gets a version resource (fundus_viewer.spec), the Setup file its
    VersionInfo (installer/FundusViewer.iss) — 속성 → 자세히 shows them."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    spec = (root / "fundus_viewer.spec").read_text(encoding="utf-8")
    assert "version=str(version_file)" in spec and "ProductVersion" in spec
    iss = (root / "installer" / "FundusViewer.iss").read_text(encoding="utf-8")
    assert "VersionInfoVersion={#AppVersion}" in iss
