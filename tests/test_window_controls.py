"""0.13.64: 녹내장 분석 and the other large windows can be made smaller — – □ ✕ on their title bars, edges that
resize them, and they open no larger than the screen (on a laptop at 150 % 녹내장 분석's [닫기] was under the taskbar)."""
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
        # –: the whole program goes to the taskbar (the dialog comes back with it), no bar of its own — it is
        # modal, as ``exec`` makes it
        dlg.hide()
        dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
        dlg.show()
        app.processEvents()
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


def _has_controls(dlg) -> None:
    from PySide6.QtCore import Qt

    from fundusview.ui.widgets import SCREEN_MARGIN

    for hint in (Qt.WindowType.WindowMinimizeButtonHint, Qt.WindowType.WindowMaximizeButtonHint,
                 Qt.WindowType.WindowCloseButtonHint):
        assert dlg.windowFlags() & hint, (type(dlg).__name__, hint)
    assert dlg.isSizeGripEnabled(), type(dlg).__name__
    area = dlg.screen().availableGeometry()
    assert dlg.height() <= max(area.height() - SCREEN_MARGIN[1], dlg.minimumHeight()), type(dlg).__name__
    assert dlg.width() <= max(area.width() - SCREEN_MARGIN[0], dlg.minimumWidth()), type(dlg).__name__


def test_the_other_large_windows_have_them_too(app, tmp_path):
    """몽타주 · 점 맞추기 · 변화 지도 · 질환 샘플과 비교 (and 디스크 2장 · 시야 시뮬레이션 · 환자용 요약 · 수동 합치기,
    made the same way) opened at up to 1440 × 900 — larger than a laptop's screen."""
    from pathlib import Path

    from fundusview import samples as samples_mod
    from fundusview.ui.montage_dialog import MontageDialog, PointPairDialog
    from fundusview.ui.patient_views import ChangeDialog, Shot
    from fundusview.ui.sample_compare import SampleCompareDialog
    from test_montage_gui import _sources

    lib = samples_mod.SampleLibrary(tmp_path / "samples")
    lib.install_builtin(Path(samples_mod.__file__).with_name("sample_photos"))
    montage = MontageDialog(_sources(), auto=False)
    made = [montage, PointPairDialog(montage.shots, 1, [0], montage),
            ChangeDialog(Shot(1, "2026-01-02", "", lambda: None), [Shot(2, "2026-01-01", "", lambda: None)]),
            SampleCompareDialog(lib)]
    try:
        for dlg in made:
            _has_controls(dlg)
    finally:
        for dlg in reversed(made):
            dlg.deleteLater()
        app.processEvents()


def test_a_window_that_is_not_modal_goes_down_on_its_own(app, tmp_path):
    """질환 샘플과 비교 is no modal dialog: – puts it alone on the taskbar, the main window stays as it was."""
    from pathlib import Path

    from PySide6.QtWidgets import QMainWindow

    from fundusview import samples as samples_mod
    from fundusview.ui.sample_compare import SampleCompareDialog

    lib = samples_mod.SampleLibrary(tmp_path / "samples")
    lib.install_builtin(Path(samples_mod.__file__).with_name("sample_photos"))
    main = QMainWindow()
    main.show()
    dlg = SampleCompareDialog(lib, main)
    try:
        dlg.show()
        app.processEvents()
        assert not dlg.isModal()
        dlg.showMinimized()
        for _ in range(3):
            app.processEvents()
        assert dlg.isMinimized() and not main.isMinimized()
    finally:
        dlg.close()
        dlg.deleteLater()
        main.close()
        main.deleteLater()
        app.processEvents()


def test_a_window_whose_contents_grew_is_fitted_again_when_shown(app):
    """Sized before its contents were made (patient_views · sample_compare): if they need more than the screen
    left it, the first show puts it back on the screen."""
    from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget

    from fundusview.ui.widgets import TITLE_BAR, window_controls

    area = app.primaryScreen().availableGeometry()
    dlg = QDialog()
    window_controls(dlg, 4000, 4000)
    dlg.move(area.right() - 50, area.bottom() - 50)               # (as if its contents had pushed it off)
    QVBoxLayout(dlg).addWidget(QWidget())
    try:
        dlg.show()
        app.processEvents()
        assert dlg.x() + dlg.width() <= area.right() + 1 and dlg.y() + dlg.height() + TITLE_BAR <= area.bottom() + 1
    finally:
        dlg.close()
        dlg.deleteLater()
        app.processEvents()


# a 15.6" laptop at 150 %: 1920 × 1080 → 1280 × 720, less the taskbar (48)
LAPTOP = (1280, 672)


def _fits_a_laptop(dlg) -> None:
    from fundusview.ui.widgets import TITLE_BAR

    dlg.layout().activate()
    least = dlg.minimumSizeHint().expandedTo(dlg.minimumSize())
    name = type(dlg).__name__
    assert least.width() <= LAPTOP[0] - 16, (name, least.width())
    assert least.height() + TITLE_BAR <= LAPTOP[1], (name, least.height())


def test_every_large_window_can_be_as_small_as_a_laptops_screen(app, tmp_path):
    """Opening no larger than the screen is not enough if the window cannot be that small: 몽타주 needed
    955 px of height (its side panel — it scrolls now) and 1336 of width (its one-line hint — it wraps now),
    디스크 2장 664 px of height (its preview's minimum)."""
    from pathlib import Path

    from fundusview import discpair, imaging, measure
    from fundusview import samples as samples_mod
    from fundusview.demo import synth_fundus
    from fundusview.ui.disc_pair import DiscPairDialog
    from fundusview.ui.flat_montage_dialog import FlatMontageDialog
    from fundusview.ui.glaucoma_dialog import GlaucomaDialog
    from fundusview.ui.montage_dialog import MontageDialog, PointPairDialog
    from fundusview.ui.patient_views import ChangeDialog, Shot
    from fundusview.ui.sample_compare import SampleCompareDialog
    from test_montage_gui import _sources

    lib = samples_mod.SampleLibrary(tmp_path / "samples")
    lib.install_builtin(Path(samples_mod.__file__).with_name("sample_photos"))
    discs = []
    for eye in ("OD", "OS"):
        circle = (200, 200, 190)
        rgb = synth_fundus(eye=eye, fov_deg=45, fov_type="external", projection="perspective", size=(400, 400),
                           circle=circle, seed=4)
        geo = measure.Geometry(*circle, fov_deg=45, fov_type="external", projection="perspective")
        disc = imaging.detect_disc(rgb, circle) or (130.0 if eye == "OS" else 270.0, 200.0, 20.0)
        discs.append(discpair.DiscSource(1 + len(discs), rgb, disc[:2], geo, eye))
    montage = MontageDialog(_sources(), auto=False)
    made = [montage, PointPairDialog(montage.shots, 1, [0], montage),
            FlatMontageDialog(montage.sources[:2]),
            GlaucomaDialog(_photo(), title_line="t"),
            DiscPairDialog(discs, patient_line="p", footer="f", file_stem="s"),
            ChangeDialog(Shot(1, "2026-01-02", "", lambda: None), [Shot(2, "2026-01-01", "", lambda: None)]),
            SampleCompareDialog(lib)]
    try:
        for dlg in made:
            _fits_a_laptop(dlg)
    finally:
        for dlg in reversed(made):
            dlg.deleteLater()
        app.processEvents()


def test_the_list_windows_have_them_too_and_fit_a_laptop(app, tmp_path):
    """0.13.73: 설정 · 가져오기 실패 목록 · 지운 사진 · 작업 기록 · 환자 고르기 · 워크리스트 · PACS 전송 · 데이터베이스 관리 ·
    사진 가져오기 확인 · 히스토그램 — – □ ✕ (a double click on the title bar: 화면 가득 ↔ 원래 크기) and no larger
    than the screen. 설정 needed 703 px of height (its 일반 page) — more than a laptop's 672: its pages scroll now."""
    import numpy as np

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.dbadmin_dialog import DatabaseDialog
    from fundusview.ui.dialogs import FailedImportsDialog, SettingsDialog
    from fundusview.ui.dicom_dialogs import DicomSendDialog, WorklistDialog
    from fundusview.ui.histogram import HistogramDialog
    from fundusview.ui.import_dialog import ImportReviewDialog
    from fundusview.ui.manage_dialogs import ActivityDialog, PatientPickDialog, TrashDialog
    from fundusview.watcher import ImportService

    s = Settings(library_dir=str(tmp_path / "lib"))
    db = Database(tmp_path / "lib" / "fundus.db")
    empty = tmp_path / "empty"
    empty.mkdir()
    made = [SettingsDialog(s), FailedImportsDialog(db), TrashDialog(db), ActivityDialog(db), PatientPickDialog(db),
            WorklistDialog(db, s), DicomSendDialog(db, s, []), DatabaseDialog(db, s),
            ImportReviewDialog(ImportService(db, s), db, [str(empty)]),
            HistogramDialog(np.ones((3, 256)), (0, 255))]
    try:
        for dlg in made:
            _has_controls(dlg)
            _fits_a_laptop(dlg)
    finally:
        for dlg in reversed(made):
            dlg.close()
            dlg.deleteLater()
        app.processEvents()
        db.close()


def test_the_settings_pages_scroll(app, tmp_path):
    """설정's pages are each in a scroll area, so the window is no taller than its tabs and buttons need — the
    tests and the program still find every page by its tab and every setting by its name."""
    from PySide6.QtWidgets import QScrollArea, QTabWidget

    from fundusview.config import Settings
    from fundusview.ui.dialogs import SettingsDialog

    dlg = SettingsDialog(Settings(library_dir=str(tmp_path / "lib")))
    try:
        tabs = dlg.findChild(QTabWidget)
        names = [tabs.tabText(i) for i in range(tabs.count())]
        assert names[:2] == ["감시 폴더", "일반"] and "EMR 연동" in names and tabs.currentIndex() == 0
        assert all(isinstance(tabs.widget(i), QScrollArea) for i in range(tabs.count()))
        general = tabs.widget(names.index("일반")).widget()
        assert general.isAncestorOf(dlg.start_window)
    finally:
        dlg.deleteLater()
        app.processEvents()


def test_the_patient_list_and_all_photos_open_whole_on_the_screen(app, tmp_path):
    """환자 목록 · 전체 사진 보기 were centred by their contents alone: on a laptop their bottom came down past the
    screen by the height of the title bar. Now as the other windows (fit_to_screen)."""
    from PySide6.QtWidgets import QMainWindow

    from fundusview.db import Database
    from fundusview.ui.all_photos import AllPhotosWindow
    from fundusview.ui.patient_list import PatientListWindow
    from fundusview.ui.widgets import TITLE_BAR

    db = Database(tmp_path / "fundus.db")
    main = QMainWindow()
    main.resize(700, 500)
    main.show()
    made = [PatientListWindow(db, main), AllPhotosWindow(db, main)]
    try:
        area = main.screen().availableGeometry()
        for win in made:
            win.place_over(main)
            assert area.left() <= win.x() and win.x() + win.width() <= area.right() + 1, type(win).__name__
            assert area.top() <= win.y() and win.y() + win.height() + TITLE_BAR <= area.bottom() + 1, type(win).__name__
            flags = win.windowFlags()
            assert flags & Qt_hint("WindowMaximizeButtonHint") and flags & Qt_hint("WindowMinimizeButtonHint")
    finally:
        for win in made:
            win.close()
            win.deleteLater()
        main.close()
        main.deleteLater()
        app.processEvents()
        db.close()


def Qt_hint(name: str):
    from PySide6.QtCore import Qt

    return getattr(Qt.WindowType, name)
