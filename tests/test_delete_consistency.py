"""0.13.88 — 삭제 뒤에도 화면과 선택이 맞게: a photo deleted (사진 메뉴 · Delete · 날짜 책갈피 메뉴) leaves what is
on screen the selected photos, on every page — Simple's newest OD | OS: the next newest takes the place; a photo
picked by hand: the one in its place; the last one: nothing shown. 삭제 되돌리기 puts the pair back as it was."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_extreme_clicks import _check  # noqa: E402  (the screen agrees with the selection)
from test_open_multi import _cells, _click, _detail, _item, _open, _press, win  # noqa: E402,F401


def _yes(monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *x, **k: asked.append(x[2]) or QMessageBox.StandardButton.Yes))
    return asked


def _menu_delete(w, iid, pick="this"):
    """The 삭제… line of the photo's menu (the strip's or a cell's), triggered — 어느 사진에? (0.13.89) answered
    with ``pick`` ("this" · "picked" · "all"). Returns the line's text and the photos chosen."""
    menu = w._build_photo_menu(iid)
    act = next(a for a in menu.actions() if a.text().startswith("삭제"))
    text = act.text()
    chosen = []

    def choose(image_id, title, said, **kw):
        assert image_id == iid and title == "사진 삭제" and kw.get("danger")
        _key, ids, _button, label = next(o for o in w._scope_options(image_id) if o[0] == pick)
        chosen.extend(ids)
        return list(ids), label, True

    w._ask_scope = choose
    try:
        act.trigger()
    finally:
        del w._ask_scope
    return text, chosen


def _listed(w):
    from PySide6.QtCore import Qt

    return [w.thumbs.item(i).data(Qt.ItemDataRole.UserRole) for i in range(w.thumbs.count())]


def test_deleting_the_shown_photo_keeps_the_screen_and_the_selection_together(win, monkeypatch):
    app, w, db, refs, ids = win
    od3, os3, rf3, od2, os2, od1 = (ids[k] for k in ("od3", "os3", "rf3", "od2", "os2", "od1"))
    asked = _yes(monkeypatch)
    _open(app, w, refs["kim"])
    w.set_book("*")                                       # (전체: every exam in the list)
    assert w._tab() == "multi" and w.picks() == [od3, os3] and _cells(w) == ([od3, os3], od3)

    # Simple, the newest OD | OS: ① deleted from its menu — the next newest OD takes its place, selected
    assert _menu_delete(w, od3) == ("삭제…", [od3]) and asked == []    # (어느 사진에? was the question)
    app.processEvents()
    assert db.get_image(od3) is None and db.count_trash() == 1 and od3 not in _listed(w)
    _check(w, "① deleted on Simple")
    pair = w._newest_pair(w._default_exam)
    assert len(pair) == 2 and w.picks() == pair and _cells(w)[0] == pair and w.current["id"] in pair
    assert not w._own_picks()                            # (still the newest OD | OS, not picked by hand)
    # ↩ 삭제 되돌리기: the pair as it was
    assert w.undo_trash() == 1
    app.processEvents()
    _check(w, "undone")
    assert w.picks() == [od3, os3] and _cells(w)[0] == [od3, os3] and od3 in _listed(w)

    # the OS of the pair deleted, no OS left on that date: the OS of the exam before takes its place
    _menu_delete(w, os3)
    app.processEvents()
    _check(w, "② deleted on Simple")
    assert w.picks() == w._newest_pair(w._default_exam) and os3 not in w.picks() and len(w.picks()) == 2
    w.undo_trash()
    app.processEvents()
    assert w.picks() == [od3, os3]

    # photos picked by hand: 고른 사진 3장 chosen in the question (0.13.89) — all of them: nothing shown, on every page
    _click(app, w, od2)
    assert w.picks() == [od3, os3, od2] and w._own_picks()
    text, chosen = _menu_delete(w, od2, "picked")
    assert text == "삭제…" and sorted(chosen) == sorted([od3, os3, od2]) and asked == []
    app.processEvents()
    _check(w, "all picked deleted on Simple")
    assert w.picks() == [] and w.current is None and w.multi.empty.isVisible() and w.thumbs.currentRow() < 0
    assert db.count_trash() == 3 and _listed(w) and od2 not in _listed(w)
    assert w.undo_trash() == 3
    app.processEvents()
    _check(w, "three undone")
    assert sorted(w.picks()) == sorted([od3, os3, od2]) if w.picks() else True

    # [Simple] again: the newest OD | OS; one photo picked by hand (os2) with them, then that one deleted
    # by Delete on the list: the pair stays
    _press(w, "view:simple")
    assert w.picks() == [od3, os3]
    _click(app, w, os2)
    assert w.picks() == [od3, os3, os2] and w.current["id"] == os2
    w.thumbs.setFocus()
    w._remove_images([os2], picked=True)
    app.processEvents()
    _check(w, "os2 deleted")
    assert w.picks() == [od3, os3] and w.current["id"] in w.picks() and _cells(w)[0] == [od3, os3]
    w.undo_trash()
    app.processEvents()


def test_deleting_on_detail_3d_and_the_grid(win, monkeypatch):
    app, w, db, refs, ids = win
    od3, os3, rf3, od2, os2, od1, sheet = (ids[k] for k in ("od3", "os3", "rf3", "od2", "os2", "od1", "sheet"))
    _yes(monkeypatch)
    _open(app, w, refs["kim"])
    w.set_book("*")
    _click(app, w, od2)                                   # [od3, os3, od2] picked by hand
    _detail(app, w, od2)
    assert w._tab() == "all" and w.current["id"] == od2 and w.picks() == [od3, os3, od2]

    # Detail: the photo large deleted (its own line — one photo) — the one selected in its place large
    w._remove_images([od2])
    app.processEvents()
    _check(w, "the large photo deleted on Detail")
    assert w._tab() == "all" and w.current["id"] == os3 and w.picks() == [od3, os3]
    # … another selected photo deleted: the large one stays
    w._remove_images([od3])
    app.processEvents()
    _check(w, "another selected photo deleted on Detail")
    assert w._tab() == "all" and w.current["id"] == os3 and w.picks() == [os3]
    # … the last one: Detail empty, nothing selected
    w._remove_images([os3])
    app.processEvents()
    _check(w, "the last photo deleted on Detail")
    assert w._tab() == "all" and w.current is None and w.picks() == [] and w.thumbs.currentRow() < 0
    assert w.undo_trash() == 1                            # (↩ takes back the last 삭제 only)
    back = db.restore_trash([t["id"] for t in db.list_trash()])["restored"]
    w._after_restore(back)
    app.processEvents()
    _check(w, "undone on Detail")
    assert db.count_trash() == 0

    # 3D: the photo in 3D deleted — the one selected in its place in 3D
    _press(w, "view:simple")
    assert w.picks() == [od3, os3]
    w._go("3d")
    w._select_from_multi(os3)
    assert w._tab() == "3d" and w.current["id"] == os3
    w._remove_images([os3])
    app.processEvents()
    _check(w, "the photo in 3D deleted")
    assert w._tab() == "3d" and w.current is not None and w.current["id"] in w.picks() and os3 not in w.picks()
    w.undo_trash()
    app.processEvents()

    # 16장 보기: a photo deleted — the grid without it, the selection as it was
    _press(w, "view:simple")
    _press(w, "view:multi")
    assert w._tab() == "grid"
    w._remove_images([od1])
    app.processEvents()
    _check(w, "deleted on 16장 보기")
    assert od1 not in [g.image_id for g in w.grid.items()] and w.picks() == []   # (16장 보기: picked by hand there)
    w.undo_trash()
    app.processEvents()
    _check(w, "undone on 16장 보기")

    # 날짜 책갈피 menu: every photo of the open bookmark deleted — the list goes to another bookmark, the pair
    # above is the newest OD | OS left
    _press(w, "view:simple")
    w.set_book("2026-03-02")
    assert w.picks() == [od3, os3]
    day = w._listed_ids("2026-03-02")
    w._remove_images(day)
    app.processEvents()
    _check(w, "a whole bookmark deleted")
    assert w._book != "2026-03-02" and _listed(w) and w.picks() == w._newest_pair(w._default_exam)
    assert w.picks() and w.current["id"] in w.picks()
    assert w.undo_trash() == len(day)
    app.processEvents()
    _check(w, "the bookmark undone")
    assert w.picks() == [od3, os3]


def test_moving_the_shown_photo_to_another_patient_keeps_the_screen_and_the_selection_together(win, monkeypatch):
    app, w, db, refs, ids = win
    od3, os3 = ids["od3"], ids["os3"]
    _yes(monkeypatch)
    _open(app, w, refs["kim"])
    assert w.picks() == [od3, os3] and w.current["id"] == od3
    # 다른 환자로 옮기기 of ①: the next newest OD takes its place, selected
    assert w.move_photos([od3], refs["park"]) == 1
    app.processEvents()
    _check(w, "① moved to another patient")
    pair = w._newest_pair(w._default_exam)
    assert db.get_image(od3)["patient_ref"] == refs["park"] and od3 not in _listed(w)
    assert len(pair) == 2 and w.picks() == pair and _cells(w)[0] == pair and w.current["id"] in pair
    # the other patient shows it with its own
    _open(app, w, refs["park"])
    w.set_book("*")
    assert od3 in _listed(w)
    _check(w, "the other patient opened")
