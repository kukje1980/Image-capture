"""극한 테스트 — clicks (0.13.86): the mouse as a person moves it, through the window (Qt itself tells a click
from a double click), on the photo list, the views and the command toolbar. What it found:

* a double click on a photo of the list on Detail opened the photo *beside* it: the first click went to Simple,
  the page change shrank the grown row (미리 보기) under the resting mouse and grew it again, and the second
  click came down on another photo;
* a patient opened, or [Simple] pressed, on 16장 보기: Simple's newest OD | OS framed without their ① ②;
* [3D] with three photos picked and the question cancelled: [3D] stayed lit on Simple;
* 16장 보기 with nothing selected: a double click on a photo did nothing;
* [Detail] from 16장 보기 with a photo picked and none looked at: Detail empty — and a click on the photo
  showed it but let it go;
* a patient opened on Multi's page: Simple shown, [Multi] lit;
* back on Simple with fewer cells, the keyboard stayed in a cell out of the layout: ← → went on from its
  old photo, not on screen (the photo adjusted was then one not shown).

The last test runs random mouse work (a fixed seed) and checks after every step what is on screen against
what is selected."""
import os
import random

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_open_multi import _all, _item, _let_go, _open, _press, win  # noqa: E402,F401  (the fixture)


def _win_pos(w, widget, pos):
    return widget.mapTo(w, pos)


def _under(w, pos):
    from PySide6.QtCore import Qt

    it = w.thumbs.itemAt(pos)
    return it.data(Qt.ItemDataRole.UserRole) if it is not None else None


def _hover(app, w, pos):
    from PySide6.QtTest import QTest

    QTest.mouseMove(w.windowHandle(), _win_pos(w, w.thumbs.viewport(), pos))
    app.processEvents()


def test_a_double_click_on_a_grown_photo_is_a_click_on_that_photo(win):
    """0.13.88: a double click on the photo list is its first click only (Detail is a double click on a big
    photo of Simple · Multi) — and the click goes to the photo grown under the mouse, not the one beside it."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    app, w, db, refs, ids = win
    w.resize(1400, 900)
    _open(app, w, refs["kim"])
    _all(w)
    app.processEvents()
    w.open_large(ids["od3"])
    assert w._tab() == "all" and w.current["id"] == ids["od3"]
    _let_go(app, w)                 # (a double click QTest sent to a widget in an earlier test: button held)
    t, vp = w.thumbs, w.thumbs.viewport()
    y = t.gridSize().height() // 2                         # (the OD row)
    # a place where the grown row has another photo under the mouse than the row as it is laid out (near the
    # start of the row the grown photos only move right)
    spot = None
    for x in range(2, vp.width(), 3):
        _hover(app, w, QPoint(x, y))
        grown = _under(w, QPoint(x, y))
        flat = t.indexAt(QPoint(x, y))
        flat = t.model().data(flat, Qt.ItemDataRole.UserRole) if flat.isValid() else None
        if grown not in (None, ids["od3"]) and flat is not None and grown != flat:
            spot = QPoint(x, y)
            break
    assert spot is not None and t.dock_row() == 0
    aimed = _under(w, spot)
    QTest.mouseDClick(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      _win_pos(w, vp, spot))
    app.processEvents()
    # on Detail a click on another photo: Simple with it, selected (was: Detail of the photo beside it)
    assert w._tab() == "multi" and w.current["id"] == aimed and aimed in w.picks()
    assert t.dock_row() == 0 and _under(w, spot) == aimed             # the row stayed grown under the mouse


def test_the_newest_od_and_os_keep_their_numbers_after_16_photos(win):
    from fundusview.ui.thumbs import PICK_ROLE

    app, w, db, refs, ids = win
    od3, os3 = ids["od3"], ids["os3"]
    _open(app, w, refs["kim"])
    assert (_item(w, od3).data(PICK_ROLE), _item(w, os3).data(PICK_ROLE)) == (1, 2)
    _press(w, "view:multi")
    assert w._tab() == "grid"
    _open(app, w, refs["kim"])                              # a patient opened on 16장 보기
    assert w._tab() == "multi" and w.picks() == [od3, os3]
    assert (_item(w, od3).data(PICK_ROLE), _item(w, os3).data(PICK_ROLE)) == (1, 2)    # (was: -1, framed only)
    _press(w, "view:multi")
    _press(w, "view:simple")                                # [Simple] on 16장 보기
    assert (_item(w, od3).data(PICK_ROLE), _item(w, os3).data(PICK_ROLE)) == (1, 2)


def test_the_3d_question_cancelled_leaves_simple_lit(win, monkeypatch):
    from fundusview.ui.main_window import MainWindow

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    w._click_pick(ids["rf3"])
    assert len(w.picks()) == 3
    monkeypatch.setattr(MainWindow, "_ask_3d_which", lambda self, n: None)
    _press(w, "view3d")
    assert w._tab() == "multi"
    assert [k for k in ("view:simple", "view3d") if w.acts[k].isChecked()] == ["view:simple"]


def test_a_patient_opened_on_multi_lights_simple(win):
    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    w._click_pick(ids["rf3"])
    _press(w, "view:multi")                                  # (Simple: 16장 보기, then [Multi]: the picked ones)
    _press(w, "view:multi")
    assert w._tab() == "multi" and w._split_via == "multi" and w.acts["view:multi"].isChecked()
    _open(app, w, refs["kim"])
    assert w._tab() == "multi" and w._split_via == "simple"
    assert [k for k in ("view:simple", "view:multi") if w.acts[k].isChecked()] == ["view:simple"]   # (was: Multi)


def test_the_arrow_keys_stay_on_the_photos_on_screen_when_a_cell_went_out(win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    od3, os3 = ids["od3"], ids["os3"]
    cell = next(c for c in w.multi.cells if c.image_id == os3)
    QTest.mouseClick(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _win_pos(w, cell.view.viewport(), cell.view.viewport().rect().center()))
    app.processEvents()
    assert cell.view.hasFocus() and w.current["id"] == os3
    _press(w, "view:multi")                                  # 16장 보기: one photo picked, double click: Simple
    iid, at = _grid_spot(w)
    for double in (False, True):
        (QTest.mouseDClick if double else QTest.mouseClick)(
            w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _win_pos(w, w.grid, at))
        app.processEvents()
    assert w._tab() == "multi" and len(w.picks()) == 1 and not cell.isVisible()
    QTest.keyClick(w.windowHandle(), Qt.Key.Key_Right)
    app.processEvents()
    assert w.current["id"] in w.picks()                       # (was: the photo after os3, not on screen)


def _grid_spot(w, image_id=None):
    from PySide6.QtCore import QPoint

    g = w.grid
    for y in range(20, g.height(), 20):
        for x in range(20, g.width(), 20):
            k = g._id_at(QPoint(x, y))
            if k is not None and image_id in (None, k):
                return k, QPoint(x, y)
    return None, None


def test_a_double_click_on_16_photos_with_nothing_selected_goes_to_simple(win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    w.clear_picks()
    _press(w, "view:multi")
    assert w._tab() == "grid" and w.current is None and w.picks() == []
    iid, at = _grid_spot(w)
    QTest.mouseDClick(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      _win_pos(w, w.grid, at))
    app.processEvents()
    assert w._tab() == "multi" and w.picks() == [ids["od3"], ids["os3"]]     # (was: nothing happened)


def test_detail_from_16_photos_shows_the_photo_picked_and_a_click_keeps_it(win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    w.clear_picks()
    _press(w, "view:multi")
    iid, at = _grid_spot(w)
    QTest.mouseClick(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _win_pos(w, w.grid, at))
    app.processEvents()
    assert w.picks() == [iid] and w.current is None
    _press(w, "view:all")
    assert w._tab() == "all" and w.current["id"] == iid and w.picks() == [iid]   # (was: Detail empty)
    # Detail empty with the photo picked (as it was before): a click shows it, and it stays picked
    w.current, w._none_chosen = None, True
    w._click_detail(iid)
    assert w.current["id"] == iid and w.picks() == [iid]                        # (was: shown, let go)


def _mouse(vp, kind, pos, at, mods=None):
    """A left button event of the list as Qt sends it, made at ``at`` ms."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    typ = {"press": QEvent.Type.MouseButtonPress, "release": QEvent.Type.MouseButtonRelease,
           "double": QEvent.Type.MouseButtonDblClick}[kind]
    held = Qt.MouseButton.NoButton if kind == "release" else Qt.MouseButton.LeftButton
    e = QMouseEvent(typ, QPointF(pos), QPointF(vp.mapToGlobal(pos)), Qt.MouseButton.LeftButton, held,
                    mods or Qt.KeyboardModifier.NoModifier)
    e.setTimestamp(at)
    QApplication.sendEvent(vp, e)


def test_a_photo_picked_and_soon_clicked_again_is_let_go(win):
    """0.13.94: Qt calls the second of two clicks within the system's double click time (Windows: 500 ms) a double
    click; the list took every one of them for nothing, so a photo picked and soon clicked again stayed picked."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    vp, at = w.thumbs.viewport(), 100_000

    def two(first, second, gap, mods=None):
        nonlocal at
        at += 5000
        for iid, kind, t in ((first, "press", at), (second, "double", at + gap)):
            pos = w.thumbs.visualItemRect(_item(w, iid)).center()
            _mouse(vp, kind, pos, t, mods)
            _mouse(vp, "release", pos, t + 50, mods)
            app.processEvents()

    rf3, od3 = ids["rf3"], ids["od3"]
    slow = QApplication.doubleClickInterval() - 1       # (the last moment Qt calls it a double click)
    assert slow > w.DOUBLE_MS
    for gap, left in ((120, [rf3]), (w.DOUBLE_MS - 1, [rf3]), (w.DOUBLE_MS, []), (slow, [])):
        w.clear_picks()
        two(rf3, rf3, gap)
        assert w.picks() == left, f"{gap} ms"
    w.clear_picks()
    two(rf3, od3, 100)                                  # another photo: always a click of its own
    assert w.picks() == [rf3, od3]
    w._select_from_multi(od3)
    two(rf3, rf3, slow, Qt.KeyboardModifier.ControlModifier)      # Ctrl+click: ② on, and off again
    assert w.compare is None
    two(rf3, rf3, 100, Qt.KeyboardModifier.ControlModifier)
    assert w.compare is not None and w.compare["id"] == rf3
    w.clear_picks()                                     # a double click begun elsewhere: nothing, as before
    _mouse(vp, "double", w.thumbs.visualItemRect(_item(w, rf3)).center(), at + 5000)
    assert w.picks() == []


def test_a_click_between_two_photos_of_the_list_takes_the_photo_of_that_cell(win):
    """0.13.94: in a row not grown (3D, 미리 보기 off) the few pixels between two photos did nothing."""
    from PySide6.QtCore import QPoint

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    t = w.thumbs
    t.set_dock(None)
    for i in range(t.count()):
        cell = t.cell_rect(i)
        assert not cell.isEmpty()
        for x in range(cell.left(), cell.right() + 1):
            for y in (cell.top(), cell.center().y(), cell.bottom()):
                assert t.itemAt(QPoint(x, y)) is t.item(i), (i, x, y)
    last = t.cell_rect(t.count() - 1)
    assert t.itemAt(QPoint(last.right() + 5, last.center().y())) is None         # (past the row's last photo)


# -- random mouse work ---------------------------------------------------------------------------------------
def test_quick_clicks_of_the_tools_on_the_big_photo_count(win):
    """0.13.95: a press soon after a click on the same place is a double click to Qt, and the tools took it for
    nothing: a line begun there was not drawn, a pin clicked again to take it away stayed."""
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    w.open_large(ids["od3"])
    _let_go(app, w)
    v, vp = w.view2d, w.view2d.viewport()
    a = vp.rect().center()
    b, left = a + QPoint(90, 30), Qt.MouseButton.LeftButton
    v._ask_text = lambda *_: "글자"
    for tool in ("length", "arrow", "cd_length"):
        v.set_tool(tool)
        n = len(v._annots)
        for kind, pos, at in (("press", a, 0), ("release", a, 60), ("double", a, 300)):
            _mouse(vp, kind, pos, 100_000 + at)
        QApplication.sendEvent(vp, QMouseEvent(QEvent.Type.MouseMove, QPointF(b), QPointF(vp.mapToGlobal(b)),
                                               Qt.MouseButton.NoButton, left, Qt.KeyboardModifier.NoModifier))
        _mouse(vp, "release", b, 100_600)
        assert ("cup" in v._cd) if tool == "cd_length" else len(v._annots) == n + 1, tool
    got = []
    v.set_tool("pin")
    v.pinPlaced.connect(lambda *_: got.append("in"))
    v.pinPicked.connect(lambda *_: got.append("out"))
    # closer than 250 ms: a double click, one click — the pin in; then out and in again
    for t0, gap, want in ((200_000, 120, ["in"]), (210_000, w.DOUBLE_MS, ["out", "in"])):
        got.clear()
        for kind, at in (("press", 0), ("release", 60), ("double", gap), ("release", gap + 60)):
            _mouse(vp, kind, a, t0 + at)
            app.processEvents()
        assert got == want, gap


def test_the_arrow_clicked_quickly_up_to_the_last_photo_stays_on_detail(win):
    """0.13.95: ▶ goes away at the last photo; the next quick click came down on the photo as the second of a
    double click — Detail was left for Simple. (A double click made there afterwards still leaves it.)"""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    app, w, db, refs, ids = win
    w.resize(1400, 900)
    _open(app, w, refs["kim"])
    _all(w)
    w.open_large(ids["od3"])
    _let_go(app, w)
    nav, vp, left, none = w.nav2d, w.view2d.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    at = _win_pos(w, vp, QPoint(vp.width() - 30, vp.height() // 2))
    for _ in range(20):                                 # up to the last photo but one
        QTest.mouseMove(w.windowHandle(), at)
        app.processEvents()
        nav.stepped.emit(1)
        if not nav.available()[1]:
            break
    nav.stepped.emit(-1)
    QTest.mouseMove(w.windowHandle(), at)
    nav._refresh(vp.mapFrom(w, at))
    app.processEvents()
    assert nav.buttons[1].isVisible() and nav.available()[1]
    QTest.mouseDClick(w.windowHandle(), left, none, at)
    app.processEvents()
    assert not nav.available()[1] and w._tab() == "all"
    QTest.mouseDClick(w.windowHandle(), left, none, at)
    app.processEvents()
    assert w._tab() == "multi"


def test_quick_clicks_on_the_3d_eye_do_not_leave_it_while_a_tool_is_on(win):
    """0.13.95: 병변 핀 · 범위 그리기 · 지우개 · 열공 지정: two quick clicks were a double click, and 3D was left for
    Simple; so did the right button pressed twice (a right click: the start view)."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    from fundusview.ui.eye3d import EyeView

    eye, got, pins = EyeView(), [], []
    eye.resize(400, 400)
    eye.dblclick_leaves = True
    eye.photo_pixel_at = lambda _p: (5.0, 5.0)
    eye.pin_at = lambda _p: 0 if pins else None
    for name in ("pinPlaced", "pinPicked", "activated", "rdStroke", "rdTear"):
        getattr(eye, name).connect(lambda *_, n=name: got.append(n))
    eye.pinPlaced.connect(lambda *_: pins.append(1))
    at = 100_000

    def two(gap, button=Qt.MouseButton.LeftButton):
        nonlocal at
        got.clear()
        pins.clear()
        at += 5000
        for typ, t in ((QEvent.Type.MouseButtonPress, 0), (QEvent.Type.MouseButtonRelease, 50),
                       (QEvent.Type.MouseButtonDblClick, gap), (QEvent.Type.MouseButtonRelease, gap + 50)):
            held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else button
            e = QMouseEvent(typ, QPointF(200, 200), QPointF(200, 200), button, held, Qt.KeyboardModifier.NoModifier)
            e.setTimestamp(at + t)
            QApplication.sendEvent(eye, e)
        return list(got)

    eye.pin_mode = True
    assert two(120) == ["pinPlaced"] and two(300) == ["pinPlaced", "pinPicked"]
    eye.pin_mode = False
    for tool in ("paint", "erase"):
        eye.rd_tool = tool
        assert two(120) == ["rdStroke"] * 2
    eye.rd_tool = "tear"
    assert two(120) == ["rdTear"] and two(300) == ["rdTear"] * 2
    eye.rd_tool = None
    assert two(300, Qt.MouseButton.RightButton) == []
    assert two(300) == ["activated"]                    # (no tool on: a double click leaves, as before)


def test_the_wheel_box_of_a_bar_takes_every_click(win):
    """0.13.95: ☑ 휠 on the 깊이 막대 clicked twice quickly stayed on."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QSlider, QWidget

    from fundusview.ui.depth_bar import DepthBar

    host, got = QWidget(), []
    host.resize(500, 500)
    slider = QSlider(host)
    slider.hide()
    slider.setRange(-30, 100)
    bar = DepthBar(slider, host, checkable=True)
    bar.checkToggled.connect(lambda on: (got.append(on), bar.set_checked(on)))
    host.show()
    QTest.mouseDClick(host.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      bar.mapTo(host, bar._check_rect().center().toPoint()))
    assert got == [True, False]
    host.close()


def _check(w, what):
    """What is on screen agrees with what is selected (the photo list's numbers, Simple's cells, Detail,
    the toolbar, the photo list's selection)."""
    from PySide6.QtCore import Qt

    from fundusview.ui.thumbs import PICK_ROLE

    tab, picks = w._tab(), list(w._picks)
    cur = w.current["id"] if w.current is not None else None
    assert len(picks) == len(set(picks)), what
    numbered = w._numbered()
    for i in range(w.thumbs.count()):
        it = w.thumbs.item(i)
        iid, k = it.data(Qt.ItemDataRole.UserRole), it.data(PICK_ROLE)
        if iid in picks:
            assert k and (not numbered or k == picks.index(iid) + 1), f"{what}: {iid} marked {k}, picks {picks}"
        else:
            assert not k, f"{what}: {iid} marked {k}, picks {picks}"
    lit = [k for k in ("view:simple", "view:multi", "view:all", "view3d") if w.acts[k].isChecked()]
    want = {"multi": ["view:multi" if w._split_via == "multi" else "view:simple"], "all": ["view:all"],
            "3d": ["view3d"], "3d2": ["view3d"], "grid": []}.get(tab)
    assert want is None or lit == want, f"{what}: page {tab}, lit {lit}"
    if tab == "multi" and picks:
        cells = [c.image_id for c in w.multi.cells if c.isVisible() and c.image_id is not None]
        assert cells == picks and cur in picks, f"{what}: cells {cells}, picks {picks}, current {cur}"
    if tab == "all":
        assert (cur is None) == (not picks) and (cur is None or cur in picks), f"{what}: Detail {cur}, picks {picks}"
    if tab == "3d2":
        assert set(w.pair3d.image_ids) <= set(picks), what
    if cur is not None and tab != "grid":
        row = w._thumb_row(cur)
        assert row is None or w.thumbs.currentRow() == row, f"{what}: current {cur}, list row {w.thumbs.currentRow()}"
    if cur is None and tab != "grid":
        assert w.thumbs.currentRow() < 0, what


@pytest.mark.parametrize("seed", [3, 5])
def test_random_mouse_work_keeps_the_screen_and_the_selection_together(win, monkeypatch, seed):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from fundusview.ui.main_window import MainWindow

    app, w, db, refs, ids = win
    rng = random.Random(seed)
    monkeypatch.setattr(MainWindow, "_ask_3d_which", lambda self, n: rng.choice(["one", "all", None]))
    w.resize(1400, 900)
    _open(app, w, refs["kim"])
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    win_ = w.windowHandle()

    def strip_photo(double):
        t = w.thumbs
        items = [t.item(i) for i in range(t.count())]
        if not items or not t.isVisible():
            return "no photos"
        it = rng.choice(items)
        iid = it.data(Qt.ItemDataRole.UserRole)
        at = t.visualItemRect(it).center()
        _hover(app, w, at)
        if _under(w, at) != iid:                              # (grown: where the photo is now)
            for x in sorted(range(0, t.viewport().width(), 3), key=lambda x: abs(x - at.x())):
                _hover(app, w, QPoint(x, at.y()))
                if _under(w, QPoint(x, at.y())) == iid:
                    at = QPoint(x, at.y())
                    break
        before = (w._tab(), list(w._picks), w.current["id"] if w.current is not None else None, w._split_via)
        (QTest.mouseDClick if double else QTest.mouseClick)(win_, left, none, _win_pos(w, t.viewport(), at))
        app.processEvents()
        if double and before[0] == "multi":                   # (0.13.88: a double click on the list is a click —
            assert w._tab() == "multi", f"double click {iid} on Simple"   # never Detail)
        return f"{'double ' if double else ''}click {iid} on {before[0]}"

    def grid_photo(double):
        iid, at = _grid_spot(w)
        if at is None:
            return "grid: no photos"
        (QTest.mouseDClick if double else QTest.mouseClick)(win_, left, none, _win_pos(w, w.grid, at))
        app.processEvents()
        return f"grid {'double ' if double else ''}click {iid}"

    def photo(double=False):
        return grid_photo(double) if w._tab() == "grid" else strip_photo(double)

    def button():
        key = rng.choice(["view:simple", "view:simple", "view:all", "view3d", "view:multi"])
        b = w.tb_cmd.widgetForAction(w.acts[key])
        if b is None or not b.isVisible() or not b.isEnabled():
            return f"{key} hidden"
        QTest.mouseClick(win_, left, none, _win_pos(w, b, b.rect().center()))
        app.processEvents()
        return f"[{key}]"

    def cell(double=False):
        cells = [c for c in w.multi.cells if c.isVisible() and c.image_id is not None]
        if w._tab() != "multi" or not cells:
            return photo(double)
        c = rng.choice(cells)
        vp = c.view.viewport()
        (QTest.mouseDClick if double else QTest.mouseClick)(win_, left, none, _win_pos(w, vp, vp.rect().center()))
        app.processEvents()
        return f"cell {'double ' if double else ''}click {c.image_id}"

    def other():
        k = rng.random()
        if k < 0.3 and w.btn_clear_picks.isVisible():
            w.btn_clear_picks.click()
            return "선택 해제"
        if k < 0.6 and w.book_bar.isVisible() and w.book_bar.count() > 1:
            i = rng.randrange(w.book_bar.count())
            QTest.mouseClick(win_, left, none, _win_pos(w, w.book_bar, w.book_bar.tabRect(i).center()))
            return f"bookmark {i}"
        if k < 0.9:
            QTest.keyClick(win_, rng.choice([Qt.Key.Key_Left, Qt.Key.Key_Right]))
            return "arrow"
        _open(app, w, refs[rng.choice(["kim", "kim", "park"])])
        return "patient opened"

    steps = [(lambda: photo(False), 30), (lambda: photo(True), 12), (lambda: cell(False), 8),
             (lambda: cell(True), 4), (button, 14), (other, 12)]
    acts, weights = zip(*steps)
    trail = []                                 # (the last steps before a failure, printed with it)
    for n in range(120):
        what = f"step {n}: " + rng.choices(acts, weights)[0]()
        app.processEvents()
        trail.append(f"{what} -> {w._tab()}, current {w.current['id'] if w.current else None}, picks {w._picks}")
        try:
            _check(w, what)
        except AssertionError:
            print("\n".join(trail[-12:]))
            raise
