"""The 2D view commands work on the page on screen (0.13.90). Before, [화면 맞춤] — and 100 ~ 800 %, 회전 ▾, a lit
measuring tool put out, 측정 지우기 — went to Detail first from Simple · Multi · 16장 보기 · 3D: pressed on Simple,
화면 맞춤 showed Detail.

* 화면 맞춤 ▾ · 회전 ▾ on Simple · Multi: the selected cell (its 100 % is a pixel of the photo, as on Detail);
  the big photo of Detail turns with the cell (the same photo — 복사 · 저장 · 인쇄 take it), and back.
* 3D: 화면 맞춤 is the eye's 처음 보기 (the 0 key); the zoom steps and 회전 are off there and on 16장 보기.
* The measuring tools still measure on Detail's big photo (its own size, mm) — the status line says so; putting a
  lit one out and 측정 지우기 stay where they are."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_open_multi import _open, _press, win  # noqa: E402,F401  (the fixture)


def _simple(app, w, refs):
    _open(app, w, refs["kim"])
    w.show_simple()
    app.processEvents()
    assert w._tab() == "multi"
    return w._cell_view(w.current["id"])


def _proc(w, key):
    """A button of the 영상 처리 toolbar (회전 · 길이 …)."""
    w.tb_proc.widgetForAction(w.acts[key]).click()


def _menu(w, key):
    """The ▾ line of ``key`` (화면 맞춤 ▾ · 회전 ▾ …)."""
    return next(a for a in w._acts_of[key] if a is not w.acts.get(key))


def test_fit_on_simple_fits_the_selected_cell_and_stays(win):
    app, w, db, refs, ids = win
    cell = _simple(app, w, refs)
    other = next(c.view for c in w.multi.cells if not c.isHidden() and c.view is not cell and c.view.has_image())
    cell.zoom_to(3.0)
    other.zoom_to(3.0)
    assert not cell._fit
    _press(w, "fit")
    app.processEvents()
    assert w._tab() == "multi"                                   # (was: Detail)
    assert cell._fit and abs(cell.zoom - cell._fit_zoom()) < 1e-6
    assert not other._fit and abs(other.zoom - 3.0) < 1e-6       # (the cell not selected stays as it was)


def test_zoom_steps_on_simple_are_pixels_of_the_photo(win):
    app, w, db, refs, ids = win
    cell = _simple(app, w, refs)
    _menu(w, "zoom2").trigger()
    app.processEvents()
    assert w._tab() == "multi"
    k = w.view2d.pixmap().width() / cell.pixmap().width()        # (a cell shows the photo reduced)
    assert abs(cell.zoom - 2.0 * k) < 1e-6
    _menu(w, "fit").trigger()
    assert w._tab() == "multi" and cell._fit


def test_fit_on_detail_is_the_big_photo(win):
    app, w, db, refs, ids = win
    _open(app, w, refs["kim"])
    w.open_large(ids["od3"])
    w.view2d.zoom_to(4.0)
    _press(w, "fit")
    assert w._tab() == "all" and w.view2d._fit


def test_turn_on_simple_turns_the_cell_and_detail_with_it(win):
    app, w, db, refs, ids = win
    cell = _simple(app, w, refs)
    others = [c.view for c in w.multi.cells if not c.isHidden() and c.view is not cell and c.view.has_image()]
    _proc(w, "rot_cw")
    app.processEvents()
    assert w._tab() == "multi"                                   # (was: Detail)
    assert cell.orientation() == (90, False, False)
    assert w.view2d.orientation() == (90, False, False)          # (복사 · 저장 · 인쇄 take the photo so)
    assert all(v.orientation() == (0, False, False) for v in others)
    _menu(w, "flip_h").trigger()
    assert cell.orientation() == (90, True, False) == w.view2d.orientation()
    # Detail shows it turned; turned again there, Simple's cell follows
    _press(w, "view:all")
    app.processEvents()
    assert w._tab() == "all" and w.view2d.orientation() == (90, True, False)
    _proc(w, "rot_cw")
    assert w.view2d.orientation() == (180, True, False)
    _press(w, "view:all")                                        # (again: back to Simple)
    app.processEvents()
    assert w._tab() == "multi"
    assert w._cell_view(w.current["id"]).orientation() == (180, True, False)
    # 원본: the turn goes from both
    w._on_action("original")
    assert w._cell_view(w.current["id"]).orientation() == (0, False, False) == w.view2d.orientation()


def test_selecting_another_cell_gives_detail_that_cells_turn(win):
    app, w, db, refs, ids = win
    cell = _simple(app, w, refs)
    first = w.current["id"]
    _proc(w, "rot_cw")
    other = next(c for c in w.multi.cells if not c.isHidden() and c.image_id not in (None, first))
    w.multi._select(other)
    app.processEvents()
    assert w.current["id"] == other.image_id and w.view2d.orientation() == (0, False, False)
    w.multi._select(next(c for c in w.multi.cells if c.image_id == first))
    app.processEvents()
    assert w.view2d.orientation() == (90, False, False) == cell.orientation()


def test_16_photos_and_3d_have_the_commands_that_work_there(win, monkeypatch):
    app, w, db, refs, ids = win
    _simple(app, w, refs)
    assert w.acts["fit"].isEnabled() and w.acts["rot_cw"].isEnabled() and _menu(w, "zoom4").isEnabled()
    w.show_grid()
    app.processEvents()
    assert w._tab() == "grid"
    assert not w.acts["fit"].isEnabled() and not _menu(w, "zoom4").isEnabled()
    assert not w.acts["rot_cw"].isEnabled() and not _menu(w, "flip_v").isEnabled()
    w._on_action("fit")                                          # (a call all the same: nowhere else)
    w._on_action("rot_cw")
    assert w._tab() == "grid"
    homes = []
    monkeypatch.setattr(w.eye3d, "home", lambda: homes.append(1))
    w._go("3d")
    app.processEvents()
    assert w.acts["fit"].isEnabled() and _menu(w, "fit").isEnabled()
    assert not _menu(w, "zoom2").isEnabled() and not w.acts["rot_cw"].isEnabled()
    _press(w, "fit")
    assert w._tab() == "3d" and homes == [1]                     # 처음 보기, as the 0 key (was: Detail)
    w.show_simple()
    app.processEvents()
    assert w.acts["fit"].isEnabled() and w.acts["rot_cw"].isEnabled()


def test_measuring_tools_go_to_detail_and_say_so_but_putting_one_out_stays(win):
    app, w, db, refs, ids = win
    _simple(app, w, refs)
    _proc(w, "tool:length")
    app.processEvents()
    assert w._tab() == "all" and w.view2d.tool == "length"
    assert "Detail의 큰 사진에서 잽니다" in w.lbl_status.text()
    _press(w, "view:all")                                        # back to Simple, 길이 still lit
    app.processEvents()
    assert w._tab() == "multi" and w.acts["tool:length"].isChecked()
    _proc(w, "tool:length")                                      # put out: 확대, here (was: Detail)
    app.processEvents()
    assert w._tab() == "multi" and w.view2d.tool == "zoom"


def test_erasing_measurements_does_not_change_the_page(win):
    app, w, db, refs, ids = win
    _simple(app, w, refs)
    w._on_action("annot_undo")
    assert w._tab() == "multi" and w.lbl_status.text() == "지울 측정이 없습니다"
    w._on_action("annot_clear")
    assert w._tab() == "multi"
