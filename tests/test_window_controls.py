"""0.13.59: 녹내장 분석 can be made smaller — – □ ✕ on its title bar, edges that resize it, and it opens no larger
than the screen (on a laptop at 150 % its [닫기] was under the taskbar)."""
import pytest


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _photo():
    from test_glaucoma import _photo

    return _photo(1)


def test_fit_to_screen_keeps_the_window_on_its_screen(app):
    from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget

    from fundusview.ui.widgets import SCREEN_MARGIN, TITLE_BAR, fit_to_screen

    area = app.primaryScreen().availableGeometry()
    big = QDialog()
    QVBoxLayout(big).addWidget(QWidget())
    fit_to_screen(big, area.width() * 2, area.height() * 2)          # asked for more than the screen
    assert big.width() == area.width() - SCREEN_MARGIN[0] and big.height() == area.height() - SCREEN_MARGIN[1]
    assert area.left() <= big.x() and big.x() + big.width() <= area.right() + 1
    assert area.top() <= big.y() and big.y() + TITLE_BAR + big.height() <= area.bottom() + 1   # its bottom shows
    small = QDialog()
    fit_to_screen(small, 300, 200)                                   # what fits: as asked, in the middle
    assert (small.width(), small.height()) == (300, 200)
    assert abs(small.x() + 150 - area.center().x()) <= 2
    for d in (big, small):
        d.deleteLater()


def test_glaucoma_window_has_minimise_maximise_and_resizes(app):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMainWindow

    from fundusview.ui.glaucoma_dialog import GlaucomaDialog
    from fundusview.ui.widgets import SCREEN_MARGIN

    main = QMainWindow()
    main.resize(700, 500)
    main.show()
    dlg = GlaucomaDialog(_photo(), title_line="t", parent=main)
    try:
        flags = dlg.windowFlags()
        for hint in (Qt.WindowType.WindowMinimizeButtonHint, Qt.WindowType.WindowMaximizeButtonHint,
                     Qt.WindowType.WindowCloseButtonHint):
            assert flags & hint, hint
        assert dlg.isSizeGripEnabled()
        area = main.screen().availableGeometry()
        # 1280 × 880 only where it fits — never taller than the screen (its own minimum aside)
        assert dlg.height() <= max(area.height() - SCREEN_MARGIN[1], dlg.minimumHeight())
        assert dlg.width() <= max(area.width() - SCREEN_MARGIN[0], dlg.minimumWidth())
        # it can be made smaller than it opens, down to what its picture needs
        dlg.show()
        app.processEvents()
        dlg.resize(dlg.minimumWidth(), dlg.minimumHeight())
        app.processEvents()
        assert dlg.height() == dlg.minimumHeight() < 600
        # □: fills the screen and back
        dlg.showMaximized()
        app.processEvents()
        assert dlg.isMaximized()
        dlg.showNormal()
        app.processEvents()
        assert not dlg.isMaximized()
        # –: the whole program goes to the taskbar (the dialog comes back with it), no bar of its own
        dlg.showMinimized()
        for _ in range(3):
            app.processEvents()
        assert main.isMinimized() and not dlg.isMinimized()
    finally:
        dlg.close()
        dlg.deleteLater()
        main.close()
        main.deleteLater()
        app.processEvents()


def test_glaucoma_window_without_a_parent_still_minimises(app):
    """No main window behind it (as in some tests): – is the ordinary one."""
    from fundusview.ui.glaucoma_dialog import GlaucomaDialog

    dlg = GlaucomaDialog(_photo(), title_line="t")
    try:
        dlg.show()
        app.processEvents()
        dlg.showMinimized()
        for _ in range(3):
            app.processEvents()
        assert dlg.isMinimized()
    finally:
        dlg.close()
        dlg.deleteLater()
        app.processEvents()
