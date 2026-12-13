"""화면 전체 (0.13.47): the program opens on the whole screen — 설정 → 일반 → 켤 때 창 (화면 전체 · 최대화 · 창),
F11 / 보기 → 화면 전체 between it and a window, and the window's own 최소화 · 창으로 · 종료 at the end of the
menu bar's row while it has no title bar."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

T = "/api/tool/admin/"


def _settle(app, rounds: int = 5) -> None:
    for _ in range(rounds):
        app.processEvents()


@pytest.fixture
def window(tmp_path):
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    made = []

    def make(**kw):
        s = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False, **kw)
        w = MainWindow(s, Database(tmp_path / "lib" / "fundus.db"))
        # the offscreen screen of the tests is 800 × 800, narrower than the window's toolbars with [Multi]
        # (935 px): Qt would widen the window past the screen — and so take it off the whole screen
        w.setMinimumSize(320, 240)
        made.append(w)
        return w
    yield make, app
    for w in made:
        w.close()
        w.db.close()
    _settle(app)


def test_the_program_opens_on_the_whole_screen_and_f11_goes_to_a_window_and_back(window):
    from fundusview.config import Settings

    assert Settings().start_window == "full"                        # 처음 설정: 화면 전체
    make, app = window
    w = make()
    w.show_at_start()
    _settle(app)
    assert w.isFullScreen() and w.act_full_screen.isChecked()
    assert w.act_full_screen.shortcut().toString() == "F11"
    assert w.win_btns.isVisible() and w.win_btns.isAncestorOf(w.win_btn["close"])   # no title bar: its buttons
    assert w.top_w.isAncestorOf(w.win_btns)                                          # … in the menu bar's row
    w.act_full_screen.trigger()                                     # F11: a window — maximised (it opened full)
    _settle(app)
    assert not w.isFullScreen() and w.isMaximized() and not w.act_full_screen.isChecked()
    assert not w.win_btns.isVisible()
    w.act_full_screen.trigger()                                     # F11 again: the whole screen
    _settle(app)
    assert w.isFullScreen() and w.act_full_screen.isChecked() and w.win_btns.isVisible()
    w.win_btn["window"].click()                                     # ❐ 창으로
    _settle(app)
    assert not w.isFullScreen() and w.isMaximized() and not w.win_btns.isVisible()


def test_a_window_set_to_open_as_a_window_comes_back_as_one(window):
    make, app = window
    w = make(start_window="normal")
    w.show_at_start()
    _settle(app)
    assert not w.isFullScreen() and not w.isMaximized() and not w.act_full_screen.isChecked()
    assert not w.win_btns.isVisible()
    size = w.size()
    w.set_full_screen(True)
    _settle(app)
    assert w.isFullScreen() and w.act_full_screen.isChecked()
    w.set_full_screen(False)
    _settle(app)
    assert not w.isFullScreen() and not w.isMaximized() and w.size() == size


def test_maximised_at_start(window):
    make, app = window
    w = make(start_window="max")
    w.show_at_start()
    _settle(app)
    assert w.isMaximized() and not w.isFullScreen() and not w.win_btns.isVisible()
    w.set_full_screen(True)
    _settle(app)
    w.set_full_screen(False)
    _settle(app)
    assert w.isMaximized() and not w.isFullScreen()


def test_minimised_from_the_whole_screen_comes_back_on_it(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    make, app = window
    w = make()
    w.show_at_start()
    _settle(app)
    w.win_btn["min"].click()                                        # — 최소화
    _settle(app)
    assert w.isMinimized()
    w._raise_main()                                                 # (a patient handed over by the EMR)
    _settle(app)
    assert w.isFullScreen() and not w.isMinimized() and w.win_btns.isVisible()
    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *a, **k: asked.append(a[1:3]) or QMessageBox.StandardButton.No))
    w.win_btn["close"].click()                                      # ✕: asks first, as [종료] does
    _settle(app)
    assert asked and asked[0][0] == "종료" and w.isVisible()


def test_the_border_on_windows_is_given_before_the_first_show(window):
    """Windows keeps a border of one pixel on a window on the whole screen only when Qt's property is on
    its QWindow as the native window is made: made, given and let go before the first show — the QWindow
    stays, and the window is shown on the whole screen as usual."""
    from fundusview.ui.main_window import BORDER_IN_FULL_SCREEN, border_in_full_screen

    make, app = window
    w = make()
    assert not border_in_full_screen(w)                             # another platform (offscreen): nothing
    assert border_in_full_screen(w, platform="windows")
    handle = w.windowHandle()
    assert handle is not None and handle.property(BORDER_IN_FULL_SCREEN) is True
    assert not border_in_full_screen(w, platform="windows")         # once
    w.show_at_start()
    _settle(app)
    assert w.windowHandle() is handle and handle.property(BORDER_IN_FULL_SCREEN) is True
    assert w.isFullScreen() and w.isVisible() and w.menuBar().isVisible()
    shown = make()
    shown.show()
    _settle(app)
    assert not border_in_full_screen(shown, platform="windows")    # shown already: left alone


def test_the_setting_in_the_dialog_and_in_an_old_settings_file(window, tmp_path):
    import json

    from fundusview.config import Settings
    from fundusview.ui.dialogs import START_WINDOWS, SettingsDialog

    make, app = window
    w = make()
    dlg = SettingsDialog(w.settings, w)
    items = [dlg.start_window.itemData(i) for i in range(dlg.start_window.count())]
    assert items == [k for k, _ in START_WINDOWS] == ["full", "max", "normal"]
    assert dlg.start_window.currentData() == "full"
    dlg.start_window.setCurrentIndex(items.index("max"))
    dlg.apply()
    assert w.settings.start_window == "max"
    dlg.deleteLater()
    old = tmp_path / "settings.json"                                # written before 0.13.47: 화면 전체
    old.write_text(json.dumps({"clinic_name": "○○안과"}), encoding="utf-8")
    assert Settings.load(old).start_window == "full"


def test_the_setting_on_the_web_page(web_served):
    from fundusview.ui.dialogs import START_WINDOWS
    from fundusview.webtools import admin

    c, s = web_served, web_served.settings
    assert admin.START_WINDOWS == START_WINDOWS                     # (copied: dialogs.py is Qt's)
    d = c.get(T + "settings")
    assert d["values"]["start_window"] == s.start_window == "full"
    assert [k for k, _ in d["choices"]["start_window"]] == ["full", "max", "normal"]
    c.post(T + "save_settings", {**d["values"], "watch_folders": d["watch_folders"], "start_window": "normal"})
    assert s.start_window == "normal"
    c.post(T + "save_settings", {**d["values"], "watch_folders": d["watch_folders"], "start_window": "huge"})
    assert s.start_window == "normal"                               # not one of the three: left as it was


def _double_click_title_row(w, app):
    """A double click on the empty part of the menu bar's row (right of the menus)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    bar = w.view_bar
    pos = QPoint(bar.width() - 6, bar.height() // 2)
    assert bar.childAt(pos) is None                                 # (nothing there: no button, no menu)
    QTest.mouseDClick(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
    _settle(app)


def _on_screen(w) -> bool:
    area = w.screen().availableGeometry()
    return (w.width() < area.width() and w.height() < area.height() and area.left() <= w.x()
            and w.x() + w.width() <= area.right() + 1 and area.top() <= w.y() and w.y() + w.height() <= area.bottom() + 1)


def test_a_double_click_on_the_menu_bar_row_makes_the_whole_screen_a_small_window_and_back(window):
    """0.13.70: the whole screen has no title bar — its menu bar's row is the title bar: a double click on its empty
    part makes it a small window (as ❏), and a double click again puts it back on the whole screen — as a double
    click on a window's title bar in Windows goes between 최대화 and its own size."""
    make, app = window
    w = make()
    w.show_at_start()
    _settle(app)
    assert w.isFullScreen()
    _double_click_title_row(w, app)
    assert not w.isFullScreen() and not w.isMaximized() and not w.act_full_screen.isChecked()
    assert not w.win_btns.isVisible() and _on_screen(w)              # a window smaller than the screen, all on it
    _double_click_title_row(w, app)
    assert w.isFullScreen() and w.act_full_screen.isChecked() and w.win_btns.isVisible()
    w.act_full_screen.trigger()                                     # F11 from there: a maximised window, as at first
    _settle(app)
    assert w.isMaximized() and not w.isFullScreen()


def test_a_double_click_on_the_row_of_a_maximised_window_makes_it_small_and_back(window):
    make, app = window
    w = make(start_window="max")
    w.show_at_start()
    _settle(app)
    assert w.isMaximized()
    _double_click_title_row(w, app)
    assert not w.isMaximized() and not w.isFullScreen() and _on_screen(w)
    _double_click_title_row(w, app)
    assert w.isMaximized() and not w.isFullScreen()                  # back as it was: maximised, not full


def test_a_double_click_on_a_menu_or_a_button_of_the_row_is_not_the_title_bar(window):
    from PySide6.QtCore import QPoint

    make, app = window
    w = make()
    w.show_at_start()
    _settle(app)
    mb = w.menuBar()
    first = next(a for a in mb.actions() if a.isVisible())
    assert not w._on_title_row(mb, mb.actionGeometry(first).center())                  # 파일 · 보기 …: a menu
    close = w.win_btn["close"]
    assert not w._on_title_row(mb, close.mapTo(mb, close.rect().center()))             # ✕: a button
    assert w._on_title_row(mb, w.view_bar.mapTo(mb, QPoint(w.view_bar.width() - 6, w.view_bar.height() // 2)))
    assert w.isFullScreen()


def test_the_window_opens_and_comes_back_no_larger_than_the_screen(window):
    """1600 × 960 only where it fits: on a laptop (1280 × 672 free at 150 %) the window — and what 최대화 went back
    to with a double click on its title bar — was larger than the screen."""
    from fundusview.ui.widgets import SCREEN_MARGIN

    make, app = window
    w = make(start_window="normal")
    w.show_at_start()
    _settle(app)
    area = w.screen().availableGeometry()
    assert w.width() <= min(1600, area.width() - SCREEN_MARGIN[0])
    assert w.height() <= min(960, area.height() - SCREEN_MARGIN[1]) and _on_screen(w)
    m = make(start_window="max")
    m.show_at_start()
    _settle(app)
    m.showNormal()                                                  # the title bar's double click on a maximised one
    _settle(app)
    assert not m.isMaximized() and _on_screen(m)


def test_the_row_right_of_the_menus_is_the_title_bar_also_when_the_menus_do_not_fit(window):
    """A narrow window or wider letters (Windows' fonts on the 800 px screen of the tests; a small window on a laptop):
    the menus that do not fit go to » but keep their places under the row right of the menus — that row's empty
    part is still the title bar, » still a button."""
    make, app = window
    w = make()
    w.show_at_start()
    _settle(app)
    mb = w.menuBar()
    font = mb.font()
    font.setPointSizeF(font.pointSizeF() * 1.6)
    mb.setFont(font)
    _settle(app)
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtTest import QTest

    bar = w.view_bar
    empty = QRect(bar.mapTo(mb, bar.rect().topLeft()), bar.size())             # the row's empty part, in the menu bar
    under = [mb.actionGeometry(a).intersected(empty) for a in mb.actions() if a.isVisible()]
    under = [r for r in under if not r.isEmpty()]
    assert under                                                       # a menu gone to » lies under the empty part
    spot = under[0].center()
    assert mb.actionAt(spot) is not None and bar.childAt(bar.mapFrom(mb, spot)) is None
    assert w._on_title_row(mb, spot)
    ext = mb.findChild(QToolButton_type(), "qt_menubar_ext_button")
    assert ext is not None and ext.isVisible()
    assert not w._on_title_row(mb, ext.geometry().center())                            # »: a button
    QTest.mouseDClick(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, bar.mapFrom(mb, spot))
    _settle(app)
    assert not w.isFullScreen() and not w.isMaximized()


def QToolButton_type():
    from PySide6.QtWidgets import QToolButton

    return QToolButton
