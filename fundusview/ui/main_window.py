"""Main window — the photos. The program opens with the 환자 목록 window over it (patient_list.py,
VK-2 OPEN LIST): a patient picked there shows here, opened as 설정 → 일반 → 환자를 열면 says — on
Simple, its newest OD | OS (the first setting, v0.10.0), or on 16장 보기, its photos 16 to a screen
(photo_grid.py; a click picks, [Multi] shows the picked ones only and [Multi] again all 16).

The photo list under the photos shows one exam's photos: the 날짜 책갈피 over it (one per exam
date — 전체 at the left, then the newest, which is open first) pick the exam, and so does the wheel over
the list (``set_book``). The photos of the list grow toward the mouse, like the icons of the Dock of a Mac (미리
보기, thumbs.py — the photos of the views stay as they are) and on Simple a click selects it, numbered —
as many photos above as are selected; with none the newest OD | OS of the bookmark's exam. The patient list
is the only one: the command toolbar's [환자 목록], the menu bar's 환자 목록 (Ctrl+0) and 환자 검색
(Ctrl+F) bring that window up; the patient is the same in both windows.

The photo screen is laid out like the Kowa VK-2 capture screen: the Command toolbar on the left
edge (it can be dragged by its top to the right edge or along the top — see toolbars.py for its
order), the Image Processing toolbar along the bottom, the photos between them. The command
toolbar picks the view — Simple · Multi · Detail, 3D — and has Montage and Glaucoma (▾ 디스크 2장);
the photo list (thumbnails: OD row, OS row) lies under the photos, as low as its photos (thumbs.py).

* **16장 보기** (what a patient opens on, the VK-2 MULTI screen): the patient's photos 16 to a
  screen; a click picks one (numbered) or lets it go.
* **Multi**: on — the photos picked on 16장 보기 only, one cell each (the 다중 보기 page, split for
  them: 1 · 2 · 4 · 6 · 9 · 16); [Multi] again — off: back to 16장 보기, the picks still numbered.
* **Simple** (what a patient opens on): [Simple] puts the newest OD (left) and OS (right) on the
  same page; from there a click on the photo list pins a photo (numbered; the first one alone) or
  lets it go and the layout fits the number pinned (``_click_pick``); the last one let go: nothing
  picked, an empty page ([Simple]: the newest OD | OS again — multi_view.py).
* **Detail** (a double click on a photo anywhere): that photo large, with its 황반 and 시신경 유두
  enlarged on the right (where they are is shown by a frame on the big photo) — the disc flat, or turned
  as a surface (유두 3D, disc3d_pane.py: its heading's button, a double click on it or on the big photo's
  disc). ◀ ▶ at its sides and ← / → go through the photo list; a click on the list shows that photo.
* **3D**: the photo shown on the eye model (the icon again: back to the view before).

The 2D view and the 3D eye are moved between Detail and their own pages (like 크게 보기 does for
the 3D eye), so the tools and the 3D state stay the same. 검토 (review_view.py) had its own
timeline … — 검토 and 비교 were taken out in 0.13.14 (not shown since v0.3.0); the 2D page is only
where the 2D view is kept while Detail is not on screen."""
from __future__ import annotations

import json
import math
import os
import time
from collections import OrderedDict
from datetime import date
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QBrush, QColor, QCursor, QDesktopServices, QFont, QIcon, QImage, \
    QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QDockWidget, QDoubleSpinBox,
    QFileDialog, QFrame, QGraphicsRectItem, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QStackedWidget, QStatusBar, QStyle,
    QTabBar, QTableWidget,
    QTableWidgetItem, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget,
)

from .. import APP_TITLE, __version__, autosetup, discpair, imaging, measure, photos, pins, placement, selfcheck, updates
from ..photos import field_of as photo_field
from .. import webtools
from .. import projection as proj
from ..config import Settings
from ..db import Database
from ..importer import ImportResult, configure_reading, safe_component
from ..models import MODALITY_LABELS
from ..profiles import get_profile, set_lens_curves
from ..review import EYES, eye_series
from ..extract.reticam_meta import reticam_size
from ..samples import SampleLibrary
from .. import detach, diseasenet, edits, emrlink, errlog, exportphoto, lesions, pseudo_af, share
from . import emr
from ..watcher import ImportService
from .dialogs import ImageDialog, PatientDialog, PatientInputDialog, SettingsDialog, source_label
from .manage_dialogs import ActivityDialog, PatientPickDialog, TrashDialog
from .dicom_dialogs import DicomSendDialog, WorklistDialog
from .disc_pair import DiscPairDialog
from .disc3d_pane import NO_DISC as DISC3D_NO_DISC, ZOOM_RANGE as DISC3D_ZOOM_RANGE, Disc3DView
from .field3d_pane import Field3DView
from .glaucoma_dialog import GlaucomaDialog, Photo
from . import icons as icon_looks
from .icons import icon as line_icon
from .depth_bar import DepthBar, ZoomBar
from .eye3d import EyeView
from .pair3d import MAX_EYES as MAX_3D, Pair3D
from .histogram import HistogramDialog
from . import brief_tips, motion, theme
from .image_view import TOOL_HINTS, TOOLS, ImageView, from_qimage, to_qimage
from ..montage import span_text as mt_span_text
from .montage_dialog import MontageDialog, MontageSource, confirm_sources
from .edge_nav import EdgeNav
from .keys import IS_MAC, keys
from .multi_view import MultiView
from .sample_compare import SampleCompareDialog
from .peek import SCALES as PEEK_SCALES, scale_name
from .patient_list import SEX_LABEL, UNASSIGNED, PatientListWindow, age_on
from .all_photos import AllPhotosWindow
from .photo_grid import GridPhoto, PhotoGrid
from .landmarks_view import LandmarkPhoto
from .slit_scan import SLIT, ScanPhotoView, SlitScanShow, ViewTween
from .spots import (GROUP_DEG as SPOT_GROUP_DEG, GROUP_MAX_DEG as SPOT_GROUP_MAX_DEG, STYLES as SPOT_STYLES, SpotFinder,
                    SpotMarks, describe as spot_describe, view_rect as spot_view_rect)
from .thumbs import (DATE_ROLE, DockOverlay, EYE_ROLE, KIND_ROLE, PICK_ROLE, SECOND_COLOR, SECOND_ROLE, SHOWN, STAR_ROLE, EyeRail,
                     RowsPopup, ThumbDelegate, ThumbStrip, eye_badge_html, eye_row)
from .toolbars import (CHECKABLE, CMDBAR, COMMANDS, LETTER_KEYS, MEASURE, MENU_HIDDEN, MENUS, OPTIONAL, PROCBAR, PROCESSING,
                       FitToolBar, GammaPopup, SliderPopup, icon_for, short_tip)
from .widgets import DOUBLE_MS, ElidedLabel, FitScrollWidth, Segmented, Switch, card, fit_to_screen, segment
from .widgets import row as setting_row

THUMB_TEXT = Qt.ItemDataRole.UserRole + 1    # a thumbnail's text (date, kind) without the ② mark
SMALL_KEEP = 48                              # reduced photos of the multi cells kept for the next screens
PREPARED_KEEP = 256 << 20                    # bytes of photos kept through their steps and channel filter
UNKNOWN_EYE = "?"                            # 눈 filter: the photos of an unknown eye (미상) — not in 양안
# 3D, a piece cut out of an Optos photo (0.13.83, photos.piece_deg): where it was put, and why there
PIECE_TEXT = ("Optos 사진의 한 조각 — 황반·시신경 유두가 없어 장비 테두리(초록 곡선)로 자리를 찾음: "
              "사진 가운데가 후극에서 {deg:.0f}°")
PIECE_RANGE_TEXT = "망막 범위: 후극에서 {near:.0f}°–{far:.0f}° (Optos 200° 사진의 한 조각)"
SECOND_PICK = QColor(SECOND_COLOR)           # background of the second picked photo (②)
MAX_PICKS = 16                               # photos picked for the multi view (4×4)
# The views (the 보기 menu; the command toolbar has the same as its Simple · Multi · Detail · 3D):
# (key, menu label, shortcut). 16장 보기 (the page "grid", the VK-2 MULTI screen) is where a patient
# opens: photos are picked there. Multi shows the picked ones only, on the 다중 보기 page ("multi"),
# and Multi again goes back to 16장 보기. Simple is the same 다중 보기 page opened on the newest
# OD | OS, taking photos in and out as they are clicked. Detail is the page "all", 3D "3d".
VIEWS = (
    ("simple", "Simple", "Ctrl+1"),
    ("multi", "Multi", "Ctrl+2"),
    ("all", "Detail", "Ctrl+5"),
    ("3d", "3D", "Ctrl+3"),
)
SIMPLE, MULTI = "simple", "multi"            # the view keys of Simple and Multi (both on the 다중 보기 page)
GRID_MODE, SIMPLE_MODE = "grid", "odos"      # Settings.open_view: a patient opens on 16장 보기 · on Simple
# views no longer shown (검토 · 2D 보기 · 비교 — the first and the last taken out in 0.13.14): whatever
# led there stays on Detail, whose big photo is the 2D view with all its tools
GONE_VIEWS = {"review": "all", "2d": "all", "cmp": "all"}
PATIENT_LIST_KEY = "Ctrl+0"                  # the 환자 목록 window
FOLD_KEY = "Ctrl+T"                          # 사진 목록 내리기 · 올리기 (the photo rows under the views)
FOLD_TEXT = ("▼", "▲")   # the button left of the 날짜 책갈피, rows down · up (0.13.53: the arrow only)
THUMB_GRID = (94, 72)                        # 사진 목록(아래): a cell — the photo fills it (a 4:3 photo: 84 × 63),
                                             # the date lies on the photo (thumbs.py)
LATEST = "latest"                            # 날짜 책갈피 of a patient just opened: its newest exam
ALL_DATES = "*"                              # 날짜 책갈피 "전체": the photos of every exam in the list
NO_DATE = ""                                 # … "날짜 없음": the photos without an exam date
PEEK_GROW_S = 0.14                           # 미리 보기: the photos of the list take this long to grow (the Dock)
OV_ZOOM = 4.0                                # 확대 화면: 사진 전체 폭의 1/4 을 칸에 (×4)


def af_labelled(rgb: np.ndarray) -> np.ndarray:
    """A 모의 AF picture with what it is written in its top-left corner (``pseudo_af.LABEL``) — in its
    pixels, so a picture saved, copied or printed from the screen says it too: it is never taken for an
    autofluorescence photo."""
    h, w = rgb.shape[:2]
    img = to_qimage(rgb)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(max(10, round(0.022 * max(w, h))))
    p.setFont(f)
    tw = p.fontMetrics().horizontalAdvance(pseudo_af.LABEL)
    if tw > 0.9 * w:                                  # (a narrow picture: smaller letters)
        f.setPixelSize(max(8, int(f.pixelSize() * 0.9 * w / tw)))
        p.setFont(f)
        tw = p.fontMetrics().horizontalAdvance(pseudo_af.LABEL)
    pad = max(3, f.pixelSize() // 3)
    box = QRectF(pad, pad, tw + 2 * pad, p.fontMetrics().height() + pad)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 180))
    p.drawRoundedRect(box, pad, pad)
    p.setPen(QColor(255, 214, 10))
    p.drawText(box, Qt.AlignmentFlag.AlignCenter, pseudo_af.LABEL)
    p.end()
    return from_qimage(img)


def gl_available() -> bool:
    """Can this PC make an OpenGL context? (offscreen tests and broken drivers cannot —
    then Detail shows a button for the 3D tab instead of starting OpenGL at startup)."""
    if os.getenv("FUNDUSVIEW_NO_GL_PANE") == "1" or QApplication.platformName() in ("offscreen", "minimal"):
        return False
    try:
        from PySide6.QtGui import QOffscreenSurface, QOpenGLContext
        ctx = QOpenGLContext()
        if not ctx.create():
            return False
        surf = QOffscreenSurface()
        surf.setFormat(ctx.format())
        surf.create()
        ok = surf.isValid() and ctx.makeCurrent(surf)
        if ok:
            ctx.doneCurrent()
        return bool(ok)
    except Exception:
        return False


BORDER_IN_FULL_SCREEN = "_q_has_border_in_fullscreen"   # read by Qt's Windows plugin as its window is made
# 망막박리 자동으로 찾기 (0.13.71): what is said when the learned finder takes nothing
RD_NONE = "이 사진은 망막박리로 보이지 않습니다 — 박리가 맞다면 [창백한 곳 잡기]나 범위 그리기로 잡아 주세요"
RD_NONE_OLD = ("이 사진은 망막박리로 보이지 않습니다 — 전 버전이 자동으로 잡아 둔 범위는 지웠습니다 "
               "(박리가 맞다면 [창백한 곳 잡기] · 범위 그리기)")
RD_NO_MODEL = "박리 판별 모델을 읽지 못해 자동으로 찾을 수 없습니다 — [창백한 곳 잡기]나 범위 그리기로 잡아 주세요"


def border_in_full_screen(window: QWidget, platform: str = "") -> bool:
    """Windows: ``window`` keeps a border of one pixel when it is on the whole screen — Qt's
    QWindowsWindow::setHasBorderInFullScreen, which Python cannot call. A window drawn with OpenGL (the
    3D eye) that covers the whole screen without a border is taken by Windows for a game's own screen,
    and the menus, tooltips and the program's other windows (환자 목록, 설정 …) flicker or stay behind it.
    Qt reads the property only when it makes the native window, so before the window is first shown its
    native window is made here, given the property and let go: show() makes it again, with the border
    (the QWindow — and the property — stay). True when that was done."""
    if (platform or QApplication.platformName()) != "windows" or window.isVisible():
        return False
    window.winId()
    handle = window.windowHandle()
    if handle is None or handle.property(BORDER_IN_FULL_SCREEN):
        return False
    handle.setProperty(BORDER_IN_FULL_SCREEN, True)
    handle.destroy()
    return True


class _FullScreen3D(QWidget):
    """Top-level window that holds the 3D eye (and the photo) on the whole screen."""
    closed = Signal()

    def __init__(self):
        super().__init__(None, Qt.WindowType.Window)
        self.setStyleSheet("background: #000;")

    def closeEvent(self, e) -> None:
        self.closed.emit()
        super().closeEvent(e)


class Preloader(QObject):
    """Decodes photos ahead of time on a worker thread — the next and the previous photo of the
    strip — so stepping through an exam never waits for a file (a 24-megapixel JPEG takes 0.3 s)."""
    loaded = Signal(int, object, int)     # image id, RGB array, cache generation

    def __init__(self, parent=None):
        super().__init__(parent)
        from concurrent.futures import ThreadPoolExecutor

        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fundus-preload")
        self.generation = 0
        self._busy: dict[tuple[int, int], object] = {}       # being read: its future
        self.loaded.connect(lambda image_id, _, generation: self._busy.pop((image_id, generation), None))

    def request(self, image_id: int, path: str) -> None:
        key = (image_id, self.generation)
        if key not in self._busy:
            self._busy[key] = self._pool.submit(self._run, image_id, path, self.generation)

    def take(self, image_id: int):
        """The photo that is being read right now, waited for (0.13.43: a photo clicked while the mouse
        over it had it read ahead is not read a second time); None when it is not being read."""
        fut = self._busy.get((image_id, self.generation))
        if fut is None:
            return None
        try:
            return fut.result()
        except Exception:
            return None

    def invalidate(self) -> None:
        self.generation += 1
        self._busy.clear()

    def _run(self, image_id: int, path, generation: int) -> None:
        try:
            if callable(path):             # a photo of a server (share.py): fetched here, off the window
                path = path()
            rgb = imaging.load_rgb(path)
        except Exception:                  # shown (with the reason) when the photo is opened
            rgb = None
        try:
            self.loaded.emit(image_id, rgb, generation)
        except RuntimeError:               # the window is gone
            pass
        return rgb

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class Bridge(QObject):
    """Carries worker-thread callbacks into the GUI thread (queued signals)."""
    result = Signal(object)
    status = Signal(str)
    detected = Signal(object)   # autosetup.detect() result
    shared = Signal()           # another computer changed the shared library (share.py)
    moved = Signal(str)         # the server was found at another address (share.RemoteDatabase.relocate)
    web_settings = Signal(object)   # 설정 changed on a web page (webtools.admin): the settings before
    web_lens = Signal()             # 카메라 각도 보정 applied on a web page: the photo on screen follows
    checked = Signal(object)    # 자가 점검: the findings of the disks and folders (selfcheck.files)
    newer = Signal(str)         # 새 버전 알림: the version on the download page (updates.newer)


class _WhereChip(QLabel):
    """The name of the place passed (들어가며 보기) or of the slit's way, on a pill over the eye's bottom."""

    def __init__(self, eye: QWidget):
        super().__init__(eye)
        self.setObjectName("where3d")
        self.setStyleSheet("#where3d { background: rgba(28, 28, 30, 215); color: #f2f2f7; border-radius: 13px;"
                           " padding: 5px 14px; font-weight: 600; }")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self, singleShot=True, timeout=self.hide)
        eye.installEventFilter(self)
        self.hide()

    def say(self, text: str, hold: float = 0.0) -> None:
        self._timer.stop()
        if not text:
            self.hide()
            return
        self.setText(text)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        if hold > 0.0:
            self._timer.start(int(hold * 1000))

    def _place(self) -> None:
        eye = self.parentWidget()
        self.move(max(8, (eye.width() - self.width()) // 2), max(8, eye.height() - self.height() - 16))

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return False


class _WidthHint(QWidget):
    """A row whose width is set from outside (``want``): the menu bar sizes its corner by the hint."""
    want = 0

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(self.want or hint.width(), hint.height())


class _PatientLabel(ElidedLabel):
    """The patient in the status bar: as wide as its text, up to ``cap`` pixels (then cut with …)."""
    PAD = 14
    cap = 520

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        return QSize(min(self.full_width() + 2, self.cap), super().sizeHint().height())

    minimumSizeHint = sizeHint


def _row_meta(row) -> dict:
    """A photo's ``meta_json`` as a dict ({} when it has none or it cannot be read)."""
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except (TypeError, ValueError, KeyError, IndexError):
        return {}
    return meta if isinstance(meta, dict) else {}


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, db: Database):
        super().__init__()
        self.settings = settings
        brief_tips.install()                         # 0.13.61: every balloon a few words only, no What's This
        from . import image_view as _iv           # 돋보기 배율 · 크기: one setting for every photo
        _iv.LOUPE.update(mag=float(settings.loupe_mag or 3.0), size=int(settings.loupe_size or 260))
        self.db = db
        set_lens_curves(settings.lens_curves)         # 카메라 각도 보정: the measured lens of the camera
        configure_reading(settings)                   # 설정 → 파일명 · 정보 파일: 날짜 순서 · 정보 파일 키 이름
        if not settings.smooth_motion:        # 보기 → 부드러운 움직임 (off: everything changes at once)
            motion.set_enabled(False)
        if settings.ui_version < self.UI_VERSION:     # a new look: its 3D defaults, once
            if settings.ui_version < 3:
                settings.view3d_detail, settings.auto_rotate3d, settings.glass3d = "detailed", True, 80
                settings.autofind3d = True
            if settings.ui_version < 4:
                # 4: the photo as taken — 표면 높낮이 and 입체 조명 stay off until switched on in 망막 입체
                settings.surface3d, settings.relief3d = False, False
            if settings.ui_version < 5:
                # 5: the wheel over the 3D eye zooms; the depth has its own bar beside the eye (깊이 막대)
                settings.wheel3d = "zoom"
            if settings.ui_version < 6:
                # 6: a patient opens on 16장 보기 ([Multi]: the picked photos only, again: back to the 16)
                settings.open_view = GRID_MODE
            # 7: photos of the RetiCam's own size imported as 일반 안저카메라 (45°) are RetiCam (176°) photos
            relabel = settings.ui_version < 7
            # 14: RetiCam 3100 Plus photos given another field from the disc and macula (156°, 203° …): 176°
            refield = settings.ui_version < 14
            if settings.ui_version < 8:
                # 8: a patient opens on Simple — the newest OD | OS, the photo list under it by date
                # (날짜 책갈피), a photo of the list previewed under the mouse and pinned with a click
                settings.open_view = SIMPLE_MODE
            if settings.ui_version < 9:
                # 9: no loupe over the large photos without a button (as before 0.10.16: the left button
                # held) — and the photo list grows like the Dock as soon as the mouse is on it
                settings.hover_loupe, settings.hover_preview = False, True
            if settings.ui_version < 10:
                # 10: the toolbar icons as light grey lines with colour only where it says something
                settings.icon_style = "accent"
            if 0 < settings.ui_version < 11:
                # 11: [Multi] · 16장 보기 only when switched on (설정 → 화면 · 툴바) — kept on where a patient
                # opened on 16장 보기; the 3D bars at their places until 막대 옮기기 is switched on
                settings.multi_view = settings.open_view != SIMPLE_MODE
                settings.bars_movable3d = bool(settings.depth_bar3d or settings.zoom_bar3d)
            if settings.ui_version < 12:
                # 12: a patient opens with the photo list on 전체 (every exam), its newest OD | OS on screen
                settings.open_book = "all"
            if settings.ui_version < 13:
                # 13: no 깊이 · 배율 막대 over the 3D eyes until switched on (the 3D bar's 깊이·배율 막대)
                settings.bars_shown3d = False
            if 0 < settings.ui_version < 15:
                # 15: 병변 자동 판정 (Detail's 의심 부위 · 질환 의심) an option — off until 설정 → 화면 · 툴바 says so
                settings.detail_spots = False
            settings.ui_version = self.UI_VERSION
        else:
            relabel = refield = False
        self.bridge = Bridge()
        # EMR 연동: the patient the hospital's EMR hands over (emrlink.py · ui/emr.py; app.py makes it listen)
        self.emr = emr.EmrLink(settings, self)
        self.emr.received.connect(self.receive_patient)
        self.emr.raised.connect(self._raise_main)
        self.emr.note.connect(lambda text: self.lbl_status.setText(text))
        # 설정 → 공유: connected to a server, the database and the photos are the server's (share.py)
        self.remote = isinstance(db, share.RemoteDatabase)
        if relabel and not self.remote:      # (a viewer of a server: the server's own program does it)
            self._relabel_reticam_copies()
        if refield and not self.remote:
            self._put_back_reticam_fields()
        self.share_server: share.ShareServer | None = None
        self._share_sig = None                # the open patient's photos, as last listed
        self._share_misses = 0                # polls in a row the server did not answer
        if self.remote:
            db.on_error = self.bridge.status.emit
            db.on_moved = self.bridge.moved.emit
            self.bridge.moved.connect(self._on_server_moved)
            self.service = share.RemoteImportService(db, settings, on_result=self.bridge.result.emit,
                                                     on_status=self.bridge.status.emit)
        else:
            self.service = ImportService(db, settings, on_result=self.bridge.result.emit,
                                         on_status=self.bridge.status.emit)
        self.bridge.shared.connect(self._on_shared_change)
        self.bridge.web_settings.connect(lambda old: self._settings_applied(old))
        self.bridge.web_lens.connect(self._lens_changed)
        self.bridge.result.connect(self._on_import_result)
        self.bridge.status.connect(self._on_status)
        self.bridge.detected.connect(self._on_detected)
        self.current = None          # images row
        self._none_chosen = False    # nothing selected by hand: no photo looked at on any page (_show_nothing)
        self.compare = None
        self._patient_ref: int | None = None  # UNASSIGNED / patient id / None
        self._cache: OrderedDict[int, np.ndarray] = OrderedDict()
        self._fovea_tried: set[int] = set()     # photos whose fovea was looked for in this session
        self._preloader = Preloader(self)
        self._preloader.loaded.connect(self._on_preloaded)
        # 의심 부위 (0.13.91): the lesion model reads the photo on Detail off the window
        self._spot_finder = SpotFinder(self)
        self._spot_finder.found.connect(self._on_spots_found)
        self._spot_groups: list = []
        self._spot_index = 0
        self._spot_reps: list[int] = []
        self._spot_key = None
        self._spot_ppd = 10.0
        self._spot_centre = None
        self._spot_dx = []                  # the diseases the photo on Detail is suspected of (diseasenet)
        self._spot_press = None
        self._preload_timer = QTimer(self, singleShot=True, timeout=self._preload_neighbours)
        self._proc_cache: OrderedDict[tuple, np.ndarray] = OrderedDict()
        self._prepared_cache: OrderedDict[tuple, np.ndarray] = OrderedDict()   # (``_prepared``)
        self._ops: list[str] = []            # processing stack (VK-2 image processing toolbar)
        self._levels: tuple[int, int] = (0, 255)
        self._channel, self._auto, self._invert = "rgb", False, False
        self._history: list[dict] = []       # undo snapshots
        # 병변 핀: each photo's pins before each change (꽂기 · 지우기 · 모두 지우기 · 메모) — Ctrl+Z takes the
        # last change back; ``_pin_undo_first``: the last thing done was to the pins (not the processing)
        self._pin_undo: dict[int, list[list]] = {}
        self._pin_undo_first = False
        self._multi_lock = False
        self._filling = False                # the photo list is being filled (its first photo is not a choice)
        self._picks: list[int] = []          # the photos picked, in pick order: on the Simple page (the newest
                                             # OD | OS when [Simple] is pressed), numbered on Multi (16장 보기)
        self._field_fx = None                # 광각 비교 on the photo: (FieldOverlay, image id)
        self._field3d: Field3DView | None = None    # 안저 입체 on the photo (made when first asked for)
        self._field3d_on = False             # … and whether it is on (0.13.72)
        self._default_picks: list[int] = []  # the newest OD | OS Simple was given last (see show_simple)
        self._carried: list[int] = []        # that OD | OS kept beside a photo clicked in the list (0.13.49)
        self._default_exam: str | None = None   # … of this exam (None: the newest)
        self._book: str = LATEST             # 날짜 책갈피: the exam date whose photos the list shows
        self._books: list[str] = []          # … the dates there are, newest first (then 날짜 없음)
        self._listed: list[tuple[int, str, str]] = []   # every photo of the patient through the filters,
                                             # whatever the bookmark: (id, eye, date) in the list's order
        self._export_last = ""               # 내보내기: the folder chosen last (while the program runs)
        self._photo_menu_up = False          # the photo list's right-click menu is open (미리 보기 stays)
        self._peek: int | None = None        # 미리 보기: the photo of the list under the mouse (the largest)
        self._dock_at: tuple[int, int] | None = None   # … the row its photos grow in and the mouse's x there
        self._dock_amp = 0.0                 # … how far they have grown: 0 (as in the list) … 1 (미리 보기 배율)
        self._dock_ends = (0.0, 0.0)         # … and where that is on its way from and to
        self._peek_scale = 2.0
        self._book_wheel = 0.0               # the wheel over the list, until it makes a whole notch
        self._strip_down = (None, 0)         # the last click on it: (photo, when — ms) (``_strip_click``)
        self._strip_press = False            # the left button went down on the photo list (a drag from it)
        self._multi_auto = True              # Simple, nothing picked: 화면 분할 fits the photos of the list
        self._split_via = SIMPLE             # the 다중 보기 page is Simple's or Multi's (which icon is lit,
                                             # what [Multi] does there)
        self._last_view = "grid"             # the view before 3D (the 3D icon again goes back there)
        self._shown_view = ""                # the view on screen (_on_tab) …
        self._detail_from = ""               # … and the one Detail was opened from (a double click goes back)
        self._montage_dlg = None             # the open 몽타주 editor (tests reach it here)
        self._samples: SampleLibrary | None = None   # 질환 샘플 (in the library folder)
        self._sample_dlg: SampleCompareDialog | None = None
        self._pick_pre: tuple | None = None  # (image id, picks, _multi_auto before the click, when) — the
                                             # double click it begins undoes it
        self._per_photo: dict[int, dict] = {}  # processing of each picked photo {"state", "history"}
        self._3d_dirty = True
        self._hold_follow = False            # a bulk import (--demo) must not jump to the workspace
        self._hold_release = False
        self._closing = False
        self._small: OrderedDict[tuple, np.ndarray] = OrderedDict()   # reduced photos of the multi cells (id, side)
        self._list_shown = False             # the 환자 목록 window came up with the main window
        self.started = False                 # _startup and its folder search are through (_on_detected)
        self._full_from = "max"              # 화면 전체 left (F11): back to a maximised window, or a "normal" one
        self._big_from = ""                  # a double click on the menu bar's row made it small from: "full" · "max"
        self.setWindowTitle(f"{APP_TITLE}  v{__version__}")
        self.resize(1600, 960)
        self.setAcceptDrops(True)
        self._build()
        self.refresh_patients()
        QTimer.singleShot(200, self._startup)

    # =====================================================================
    # layout (VK-2: black image area, Command toolbar on the right edge,
    # Image Processing toolbar along the bottom, green text on the image)
    # =====================================================================
    def _act(self, key: str, label: str, tip: str = "", icon: str | None = None, vk: str = "",
             checkable: bool = False) -> QAction:
        a = QAction(label, self)
        tip = keys(tip)
        if icon:
            a.setIcon(icon_for(icon))
            a.setIconVisibleInMenu(False)
            self._icon_acts.append((a, icon))     # (drawn again in another look: _set_icon_style)
        # (the VK-2's own name of the button — ``vk`` — is no longer shown: 0.13.17)
        # 0.13.57: the balloon says the name and the key only ("Detail (Ctrl+5)") and the status bar stays
        # quiet — 0.13.61: and no What's This either (what the button does is in the 사용설명)
        a.setToolTip(short_tip(label, tip))
        a.setCheckable(checkable)
        a.triggered.connect(lambda checked=False, k=key: self._on_action(k, checked if a.isCheckable() else None))
        self._acts_of.setdefault(key, []).append(a)   # (the button and its menu lines: _sync_page_commands)
        return a

    def _make_actions(self) -> None:
        self._icon_acts: list[tuple[QAction, str]] = []
        self._acts_of: dict[str, list[QAction]] = {}     # every action of a key: the toolbar's, the ▾ menus'
        self.settings.icon_style = icon_looks.set_style(self.settings.icon_style)   # 보기 → 아이콘 모양
        self.acts: dict[str, QAction] = {}
        for key, label, tip, ic, vk in COMMANDS:
            self.acts[key] = self._act(key, label, tip, ic, vk, checkable=key in CHECKABLE)
        self._tool_group = QActionGroup(self)
        self._chan_group = QActionGroup(self)
        self._chan_group.setExclusionPolicy(QActionGroup.ExclusionPolicy.ExclusiveOptional)
        for spec in PROCESSING:
            if spec is None:
                continue
            key, label, tip, ic, vk = spec
            checkable = (key in CHECKABLE or key.startswith(("tool:", "chan:", "adj:"))
                         or key in ("op:sharpen", "op:enhance"))   # lit while applied
            a = self._act(key, label, tip, ic, vk, checkable=checkable)
            if key.startswith("tool:"):
                self._tool_group.addAction(a)
            elif key.startswith("chan:"):
                self._chan_group.addAction(a)
            self.acts[key] = a
        self.acts["tool:zoom"].setChecked(True)
        # drop-down entries are plain actions (no check marks in the drop-downs)
        self.menus: dict[str, QMenu] = {}
        for key, items in MENUS.items():
            m = QMenu(self)
            for item in items:
                if item is None:
                    m.addSeparator()
                else:
                    m.addAction(self._act(*item))
            self.menus[key] = m
        self._sync_pano3d_menu()             # (파노라마 3D ▾: the way chosen ticked)
        self._sync_rd3d_menu()               # (박리 3D ▾: the same)
        # 병변 핀 ▾: 골라 지우기 (filled when it opens) before 모두 지우기; the entries are enabled by what
        # the photo on screen has (_sync_pin_actions). The 영상 처리 menu and the 3D ▾ show the same.
        pm = self.menus["tool:pin"]
        self.pin_acts = {item[0]: a for item, a in zip(MENUS["tool:pin"], pm.actions())}
        self.menu_pin_pick = QMenu("핀 골라 지우기", self)
        self.menu_pin_pick.aboutToShow.connect(self._fill_pin_pick)
        pm.insertMenu(self.pin_acts["pin_clear"], self.menu_pin_pick)
        self.acts["captions"] = self._act("captions", "화면 글자 표시", "사진 위 구석에 사진 번호와 눈(OD/OS)을 작게 표시",
                                          checkable=True)
        self.acts["captions"].setChecked(True)
        self.acts["overlay"] = self._act("overlay", "원·시신경 표시", "검출한 영상 원과 시신경 유두 위치 표시",
                                         checkable=True)
        for key, seq in (("prev", "PgUp"), ("next", "PgDown"), ("undo", "Ctrl+Z"), ("search", "Ctrl+F"), ("input", "Ctrl+N"),
                         ("print", "Ctrl+P"), *LETTER_KEYS.items()):
            self.acts[key].setShortcut(QKeySequence(seq))
        # R · A · S · N · O (0.13.36): a box being typed in (환자 검색, a memo) keeps its letters — Qt gives
        # them to the box, not to the shortcut

    def _toolbar(self, name: str, title: str, area, specs, icon_px: int) -> QToolBar:
        tb = QToolBar(title, self)
        tb.setObjectName(name)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(icon_px, icon_px))
        tb.setFloatable(False)
        self.addToolBar(area, tb)
        for spec in specs:
            if spec is None:
                tb.addSeparator()
                continue
            a = self.acts[spec[0]]
            tb.addAction(a)
            if spec[0] in self.menus:
                btn = tb.widgetForAction(a)
                btn.setMenu(self.menus[spec[0]])
                btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        return tb

    def _build_menus(self) -> None:
        mb = self.menuBar()
        A = self.acts
        self.act_worklist = QAction("워크리스트…", self)
        self.act_worklist.setShortcut(QKeySequence("Ctrl+L"))
        self.act_worklist.setStatusTip(keys("워크리스트 서버의 오늘 예약 환자 — 두 번 누르면 그 환자를 엽니다 (Ctrl+L)"))
        self.act_worklist.setToolTip("예약 환자 (Ctrl+L)")
        self.act_worklist.triggered.connect(lambda: self.open_worklist())
        m = mb.addMenu("파일(&F)")
        m.setToolTipsVisible(True)
        for a in self.menus["import"].actions():
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.act_watch)
        m.addAction(self.act_follow)
        m.addAction(self.act_log)
        m.addAction("가져오기 실패 목록…", lambda: self.open_failed())
        m.addAction("지운 사진 (휴지통)…", lambda: self.open_trash()).setToolTip(
            "지운 사진을 보고 복원하거나 완전히 지웁니다")
        m.addAction("작업 기록…", lambda: self.open_activity()).setToolTip(
            "삭제 · 복원 · 옮기기 · 합치기 · 내보내기 · DICOM 전송 — 언제 무엇을 했는지")
        self.act_dbadmin = m.addAction("데이터베이스 관리…", self.open_dbadmin)
        self.act_dbadmin.setToolTip("백업 · 점검")
        self.act_dbadmin.setEnabled(not self.remote)       # (공유: the server's database is the server's)
        m.addSeparator()
        sub = m.addMenu("저장")                       # (0.13.22: the analyses are in 분석, the handout in 환자 설명)
        for a in self.menus["save"].actions():
            sub.addAction(a)
        m.addAction(A["print"])
        m.addSeparator()
        sub = m.addMenu("DICOM (PACS)")              # dicomnet.py: 설정 → DICOM
        sub.addAction("PACS로 전송…", lambda: self.dicom_send("ask"))     # (보낼 범위 is chosen in the window)
        sub.addSeparator()
        sub.addAction("보고 있는 사진을 DICOM 파일로 저장…", self.save_dicom_file)   # (워크리스트: 환자 메뉴 · Ctrl+L)
        m.addAction("원본 폴더 열기", self._open_folder)
        m.addSeparator()
        m.addAction(A["exit"])

        # 환자 목록 (in the 환자 menu; as [환자 목록] on the command toolbar: up, and again away — it only opened
        # before 0.13.14; out of 보기 since 0.13.35)
        self.act_patients = QAction("환자 목록", self)
        self.act_patients.triggered.connect(lambda: self._on_action("list"))
        self.act_patients.setShortcut(QKeySequence(PATIENT_LIST_KEY))
        self.act_patients.setToolTip("환자 목록 창 — 환자를 찾아 누르면 그 환자의 사진이 한 화면에 16장씩 나옵니다")

        m = mb.addMenu("보기(&V)")
        m.setToolTipsVisible(True)
        self.view_acts = {}
        for key, label, shortcut in VIEWS:
            # as the command toolbar's icon (0.13.14): 3D again goes back, and Simple's two go on two eyes
            a = m.addAction(label, lambda k=key: self._show_view(k, toggle=True))
            a.setShortcut(QKeySequence(shortcut))
            if key == MULTI:                       # (0.13.85: the menu says Multi only — the rest here)
                a.setToolTip("고른 사진만 ↔ 16장")
            self.view_acts[key] = a
        m.addAction("대기실 화면 (홍보 슬라이드)…", lambda: self.open_waiting_room()).setToolTip(
            "대기실 TV에 장비 소개 · 일반 사진과 비교 · 질환 그림 · 검진 권고를 차례로 (가상 사진만 — 환자 사진 · 이름은 나오지 않음)")
        # 화면 전체 (0.13.47): the program opens on it (설정 → 일반 → 켤 때 창); F11 goes to a window and back
        self.act_full_screen = m.addAction("화면 전체")
        self.act_full_screen.setCheckable(True)
        self.act_full_screen.setShortcut(QKeySequence("F11"))
        self.act_full_screen.setToolTip("창 제목과 작업 표시줄 없이 화면 전체에 (F11) — 다시 누르면 창으로. "
                                        "켤 때의 모양: 설정 → 일반 → 켤 때 창")
        self.act_full_screen.triggered.connect(lambda on: self.set_full_screen(on))
        m.addSeparator()
        # 사진 목록 ▸ · 툴바 ▸ (0.13.36): their five settings each under one line; 화면 맞춤 · 배율 · 후극부 …
        # are on the command toolbar's [화면 맞춤 ▾] (and the wheel · + − 0 1 · the photo's right click)
        view = m
        m = view.addMenu("사진 목록")
        m.setToolTipsVisible(True)
        self.act_stars_only = m.addAction("★만 보기")
        self.act_stars_only.setCheckable(True)
        self.act_stars_only.setToolTip("즐겨찾기(★)로 표시한 사진만 사진 목록에 — 표시: 사진 오른쪽 클릭 → 즐겨찾기")
        self.act_stars_only.toggled.connect(self.set_stars_only)
        m.addSeparator()
        # 내리기 · 올리기: the photos of the list go down out of sight (the bookmarks and ▲ stay), and up again
        self.act_thumbs_fold = m.addAction("사진 목록 내리기")
        self.act_thumbs_fold.setCheckable(True)
        self.act_thumbs_fold.setChecked(self._strip_folded)
        self.act_thumbs_fold.setShortcut(QKeySequence(FOLD_KEY))
        self.act_thumbs_fold.setToolTip(keys(f"아래 OD · OS 사진 줄을 내려 큰 사진을 더 크게 (날짜 책갈피만 남음) — 날짜 책갈피 줄의 ▲ 또는 "
                                             f"{FOLD_KEY}로 다시 올립니다"))
        self.act_thumbs_fold.toggled.connect(lambda on: self.set_strip_folded(on))
        self.act_thumbs_auto = m.addAction("내린 목록 자동으로 보이기")
        self.act_thumbs_auto.setCheckable(True)
        self.act_thumbs_auto.setChecked(self._strip_auto)
        self.act_thumbs_auto.setToolTip("사진 목록을 내린 동안 아래 날짜 책갈피 줄에 마우스를 올리면 OD · OS 사진 줄이 큰 사진 위로 "
                                        "올라오고, 마우스가 벗어나면 다시 내려갑니다 (큰 사진 크기는 그대로) — 켜면 사진 목록을 내립니다")
        self.act_thumbs_auto.toggled.connect(lambda on: self.set_strip_autoshow(on))
        # the same two on a right click on the 내리기 · 올리기 arrow, left of the bookmarks (0.13.53: the
        # arrow alone — no ▾ beside it)
        fold_menu = QMenu(self.btn_fold)
        fold_menu.addAction(self.act_thumbs_fold)
        fold_menu.addAction(self.act_thumbs_auto)
        fold_menu.setToolTipsVisible(True)
        self._fold_menu = fold_menu
        self.btn_fold.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.btn_fold.customContextMenuRequested.connect(
            lambda pos: fold_menu.exec(self.btn_fold.mapToGlobal(pos)))
        # what is written on the photos of the list, and how they are lined up
        sub = m.addMenu("사진 목록 표시")
        self.act_thumb_date = sub.addAction("날짜")
        self.act_thumb_date.setToolTip("사진 목록의 사진 위(왼쪽 위)에 검사일을 씁니다")
        self.act_thumb_kind = sub.addAction("종류")
        self.act_thumb_kind.setToolTip("사진 목록의 사진 위(왼쪽 아래)에 촬영 종류를 씁니다 (컬러 · 몽타주 …)")
        self.act_thumb_eyes = sub.addAction("눈별로 두 줄")
        self.act_thumb_eyes.setToolTip("위 줄 OD · 아래 줄 OS, 눈은 줄 왼쪽에 한 번만 표시 — 끄면 한 줄 (OD 다음 OS, 사진마다 눈 표시)")
        sub.setToolTipsVisible(True)
        for a, on in ((self.act_thumb_date, self.settings.thumb_date), (self.act_thumb_kind, self.settings.thumb_kind),
                      (self.act_thumb_eyes, self._thumb_rows != 1)):
            a.setCheckable(True)
            a.setChecked(bool(on))
        self.act_thumb_date.toggled.connect(lambda on: self._set_thumb_text(date=on))
        self.act_thumb_kind.toggled.connect(lambda on: self._set_thumb_text(kind=on))
        self.act_thumb_eyes.toggled.connect(lambda on: self._set_thumb_rows(2 if on else 1, save=True))
        self.act_peek = m.addAction("미리 보기")
        self.act_peek.setCheckable(True)
        self.act_peek.setChecked(bool(self.settings.hover_preview))
        self.act_peek.setToolTip("아래 사진 목록에 마우스를 올리면 Mac의 Dock처럼 마우스 아래 사진이 가장 크게, "
                                 "양옆 사진은 점점 작게 커지며 마우스를 따라 움직입니다 (클릭하면 고정)")
        self.act_peek.toggled.connect(self._set_hover_preview)
        sub = m.addMenu("미리 보기 배율")          # how large the photo of the list grows under the mouse
        self._peek_scales = QActionGroup(self)
        self.peek_scale_acts = {}
        for k in PEEK_SCALES:
            a = sub.addAction(scale_name(k))
            a.setCheckable(True)
            self._peek_scales.addAction(a)
            a.triggered.connect(lambda _=False, k=k: self._set_preview_scale(k))
            self.peek_scale_acts[k] = a
        self._set_preview_scale(self.settings.preview_scale, save=False)
        m = view
        self.act_hover_loupe = m.addAction("마우스 돋보기")
        self.act_hover_loupe.setCheckable(True)
        self.act_hover_loupe.setChecked(bool(self.settings.hover_loupe))
        self.act_hover_loupe.setToolTip("Simple · Multi · Detail의 큰 사진에 마우스를 올리면 버튼을 누르지 않아도 그 자리에 "
                                        "돋보기가 나옵니다 (사진 전체가 보일 때 — 휠로 확대한 뒤에는 드래그로 이동)\n"
                                        "처음에는 꺼져 있습니다 — 돋보기는 왼쪽 버튼을 누르고 있는 동안 나옵니다")
        self.act_hover_loupe.toggled.connect(self._set_hover_loupe)
        m = view.addMenu("툴바")
        sub = m.addMenu("아이콘 모양")             # the look of the toolbar icons (icons.STYLES)
        sub.setToolTipsVisible(True)
        self._icon_styles = QActionGroup(self)
        self.icon_style_acts = {}
        for k, label, tip in icon_looks.STYLES:
            a = sub.addAction(label)
            a.setToolTip(tip)
            a.setCheckable(True)
            a.setChecked(k == icon_looks.style())
            self._icon_styles.addAction(a)
            a.triggered.connect(lambda _=False, k=k: self._set_icon_style(k))
            self.icon_style_acts[k] = a
        m.addAction(self.tb_cmd.toggleViewAction())
        sub = m.addMenu("명령 툴바 위치")          # (as the right-click menu of the toolbar)
        self.cmdbar_acts = {}
        for where, label in self.CMDBAR_PLACES:
            a = sub.addAction(label, lambda w=where: self.move_cmdbar(w))
            a.setCheckable(True)
            self.cmdbar_acts[where] = a
        sub.aboutToShow.connect(lambda: [a.setChecked(k == self.cmdbar_where()) for k, a in self.cmdbar_acts.items()])
        m.addAction(self.tb_proc.toggleViewAction())
        m.addSeparator()
        m.addAction("툴바 기본 위치로", self._reset_toolbars)
        m = view
        m.addSeparator()
        m.addAction(A["captions"])
        m.addAction(A["overlay"])
        m.addSeparator()
        self.act_smooth = m.addAction("부드러운 움직임")
        self.act_smooth.setCheckable(True)
        self.act_smooth.setChecked(bool(self.settings.smooth_motion))
        self.act_smooth.setToolTip("확대·회전·화면 전환이 미끄러지듯 이어집니다 (원격 접속 등 느린 화면에서는 끄세요)")
        self.act_smooth.toggled.connect(self._on_smooth)

        m = mb.addMenu("영상 처리(&I)")
        for spec in PROCESSING:
            if spec is None:
                m.addSeparator()
                continue
            key, label = spec[0], spec[1]
            if key in MENU_HIDDEN or key in MEASURE:
                continue
            if key in self.menus:
                sub = m.addMenu(label)
                for a in self.menus[key].actions():
                    if key == "rot_cw" and a.isSeparator():
                        break                        # (상하반전 · 좌우반전 are lines of this menu already)
                    sub.addAction(a)
            else:
                m.addAction(A[key])
        # (컬러 · 감마·대비·밝기 초기화 went in 0.13.36: the lit filter again, each popup's [초기화], 원본 · Ctrl+Z)

        # 측정 (0.13.36): 길이 · 각도 · 병변 핀 · 글자 and taking them away — before, in 영상 처리
        m = mb.addMenu("측정(&M)")
        self.menu_measure = m
        for key in MEASURE:
            if key == "annot_undo":
                m.addSeparator()
                for a in self.menus[key].actions():
                    m.addAction(a)
            elif key in self.menus:
                sub = m.addMenu(next(spec[1] for spec in PROCESSING if spec and spec[0] == key))
                for a in self.menus[key].actions():
                    sub.addAction(a)
            else:
                m.addAction(A[key])

        # 분석: what is done with the photos (0.13.22 — before, in 파일)
        m = mb.addMenu("분석(&A)")
        self.menu_analysis = m
        m.addAction(A["glaucoma"])
        m.addAction(A["discpair"])                   # 스테레오 보기 (고른 두 사진)
        m.setToolTipsVisible(True)
        m.addAction("시간별 비교…", lambda: self.open_glaucoma(start="timeline")).setToolTip(
            "이 눈의 유두 사진 여러 장")
        m.addAction("변화 지도…", lambda: self.open_change_map()).setToolTip("같은 눈의 예전 사진과 겹쳐 보기")
        m.addSeparator()
        m.addAction("몽타주 만들기…", lambda: self.open_montage()).setToolTip("고른 사진을 한 장으로")

        # 환자 설명: what is shown and given to the patient (0.13.22 — before, in 파일 and 질환 샘플)
        m = mb.addMenu("환자 설명(&E)")
        self.menu_explain = m
        self.act_explain_mode = m.addAction("설명 모드", lambda: self.open_explain_mode())
        self.act_explain_mode.setShortcut(QKeySequence("F5"))
        self.act_explain_mode.setToolTip("진료실 설명 모드 (화면 전체) — 사진 · 표시한 곳 → 초광각 vs 일반 → 질환 설명 → 환자가 보는 모습을 화면 전체에 차례로 "
                                         "(F5) — ← → 넘기기 · Esc 끝내기")
        m.addAction(A["wide_compare"])
        sub = m.addMenu("Detach 3D")      # 박리 3D (0.13.66): the toolbar button's two ways
        sub.menuAction().setToolTip("망막박리 추정")
        for a in self.menus["rd3d"].actions():
            sub.addAction(a)
        m.addSeparator()
        m.addAction("Report…", lambda: self.open_handout()).setToolTip("환자용 한 장 요약 (PDF · 인쇄)")
        m.addAction("시야 시뮬레이션…", self.open_sight).setToolTip("환자가 보는 모습")
        m.addSeparator()
        self.act_explain = m.addAction("질환 설명 그림…", self.open_disease_explain)
        self.act_explain.setShortcut(QKeySequence("Ctrl+Shift+D"))
        self.act_explain.setToolTip("고른 질환을 단계별 그림으로 환자에게 설명 (Ctrl+Shift+D)")
        self.act_samples = m.addAction("질환 샘플과 비교…", self.open_samples)
        self.act_samples.setShortcut(QKeySequence("Ctrl+D"))
        self.act_samples.setToolTip("보고 있는 사진을 질환별 샘플 사진과 나란히 비교 (Ctrl+D)")
        m.setToolTipsVisible(True)

        m = mb.addMenu("환자(&P)")
        m.addAction(A["input"])
        self.act_emr_read = m.addAction("EMR 화면에서 환자 읽기", self.read_emr_screen)
        self.act_emr_read.setShortcut(QKeySequence("F9"))
        self.act_emr_read.setToolTip("EMR 프로그램 화면에 떠 있는 환자를 읽어 엽니다 (F9) — 설정 → EMR 연동 → 화면 읽기")
        m.addAction("EMR 연동 설정…", lambda: self._open_settings(tab="EMR 연동"))
        m.addSeparator()
        m.addAction(self.act_patients)
        m.addAction(self.act_worklist)
        m.addAction(A["search"])
        m.addAction(A["edit"])
        m.addAction("환자 정보 수정…", self._edit_patient)
        m.addAction("환자 합치기…", lambda: self.merge_patient()).setToolTip(
            "같은 사람이 두 번 등록되었을 때 — 지금 환자와 고른 환자를 하나로 합칩니다")
        m.addAction("환자 삭제…", self._delete_patient).setToolTip(
            "사진은 미분류로 남길지, 사진도 함께 지울지(휴지통) 고릅니다")

        m = mb.addMenu("설정(&S)")
        m.addAction(A["settings"])
        m.addAction("3D 보기 설정…", self._open_3d_settings)
        m.addAction("카메라 각도 보정…", self.open_calibration)
        # 질환 샘플: the sample photos kept by disease (sample_compare.py) — looking at them is in 환자 설명
        sub = m.addMenu("질환 샘플")
        sub.addAction("이 사진을 샘플로…", self.register_sample).setToolTip("보고 있는 사진을 질환 샘플로 등록")
        sub.setToolTipsVisible(True)
        sub.addSeparator()
        sub.addAction("프로그램 기본 샘플 다시 넣기", self.restore_builtin_samples)
        sub.addAction("질환 샘플 보관 폴더 열기", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.samples.root.mkdir(parents=True, exist_ok=True) or self.samples.root))))

        m = mb.addMenu("도움말(&H)")
        m.addAction("마우스·단축키", self._show_help)
        m.addAction("진단 파일 만들기…", lambda: self.make_diagnostics())
        m.addAction("프로그램 정보", lambda: QMessageBox.about(
            self, APP_TITLE, f"<b>{APP_TITLE}</b><br><b>버전 {__version__}</b><br><br>"
            "SYSEYE RetiCam 3100 Plus 등 안저 카메라 사진을 자동으로 가져와 보는 뷰어입니다."))

    def _build(self) -> None:
        self.act_watch = QAction("폴더 감시 (자동 가져오기)", self, checkable=True)
        self.act_watch.toggled.connect(self._toggle_watch)
        self.act_follow = QAction("새 영상 자동 표시", self, checkable=True)
        self.act_follow.setChecked(True)
        self.act_follow.setToolTip("새 사진이 들어오면 그 환자와 사진을 바로 엽니다")
        self.act_log = QAction("가져오기 기록", self, checkable=True)
        self._make_actions()

        # -- centre: patient line + thumbnails + views ------------------------------
        centre = QWidget()
        cl = self._centre_lay = QVBoxLayout(centre)
        cl.setContentsMargins(4, 6, 4, 0)
        cl.setSpacing(4)
        # the view icons (16장 · Simple · Multi · Detail · 3D · Montage · Glaucoma) sit in the menu bar,
        # right of the menus (see _build_menus), so the photos get their whole row. The patient is
        # named in the status bar; the patient list opens from the tool bar (환자 목록)
        self._centre_lay = cl
        self._line_in_menubar = False
        self._banner_busy = False             # _fit_banner is laying the menu bar out (no re-entry)
        self.top_w = _WidthHint()
        self.top_w.setObjectName("patientLine")
        top = QHBoxLayout(self.top_w)
        top.setContentsMargins(10, 0, 6, 0)
        top.setSpacing(6)
        self._top_lay = top
        self.btn_patients = QPushButton("환자 목록", self)      # (kept for its action; not on screen)
        self.btn_patients.hide()
        self.btn_patients.setObjectName("back")
        self.btn_patients.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_patients.setToolTip(keys(f"환자 목록 창을 엽니다 ({PATIENT_LIST_KEY})"))
        self.btn_patients.clicked.connect(self.show_patient_list)
        self.banner = _PatientLabel("환자를 선택하세요")        # in the status bar (see below)
        self.banner.setObjectName("banner")
        self.banner.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        # the photo filters (검사일 · 눈 · 촬영 종류) are no longer on screen: every photo of the
        # patient is listed. The boxes stay (hidden, on "all") for the code that reads them
        self.f_date = QComboBox(self)
        self.f_date.setMinimumWidth(110)
        self.f_date.currentIndexChanged.connect(self._fill_thumbs)
        self.f_eye = QComboBox(self)
        # 양안 = OD · OS (· OU): photos of an unknown eye (미상) are only under 미상
        for k, v in (("", "양안"), ("OD", "OD (우안)"), ("OS", "OS (좌안)"), (UNKNOWN_EYE, "미상")):
            self.f_eye.addItem(v, k)
        self.f_eye.currentIndexChanged.connect(self._fill_thumbs)
        self.f_mod = QComboBox(self)
        self.f_mod.addItem("전체 종류", "")
        for k, v in MODALITY_LABELS.items():
            self.f_mod.addItem(v, k)
        self.f_mod.currentIndexChanged.connect(self._fill_thumbs)
        for w, tip in ((self.f_date, "검사일"), (self.f_eye, "눈"), (self.f_mod, "촬영 종류")):
            w.setToolTip(tip)
            w.hide()
        # Simple: letting the photos pinned go (how many: their numbers in the photo list)
        self.btn_clear_picks = QToolButton()
        self.btn_clear_picks.setText("선택 해제")
        self.btn_clear_picks.setAutoRaise(True)
        self.btn_clear_picks.setToolTip("고른 사진을 모두 해제 — 고른 사진이 없으면 모든 사진을 보여 줍니다")
        self.btn_clear_picks.clicked.connect(self.clear_picks)
        # the views (Simple · Multi · Detail · 3D), Montage and Glaucoma are on the command toolbar
        self.thumbs = ThumbStrip()                 # OD 위 줄 · OS 아래 줄 (or one line)
        self.thumbs.setObjectName("thumbStrip")
        self.thumbs.setGridSize(QSize(*THUMB_GRID))          # low rows: the height saved goes to the photos
        self.thumbs.setFixedHeight(THUMB_GRID[1] + 10)
        self.thumbs.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.thumbs.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumb_paint = ThumbDelegate(self.thumbs)        # the date · kind on the photo (보기 → 사진 목록 표시)
        self.thumb_paint.show_date = bool(self.settings.thumb_date)
        self.thumb_paint.show_kind = bool(self.settings.thumb_kind)
        self.thumbs.setItemDelegate(self.thumb_paint)
        self.thumbs.setToolTip(keys("마우스를 올리면 Dock처럼 사진들이 커집니다 (미리 보기) · Simple — 클릭: 고정(번호), 다시 클릭하면 빼기\n"
                                    "크게 보기 (Detail): 위 큰 사진을 더블클릭 · Detail — 다른 사진을 클릭: Simple에서 함께 보기 (여러 장 고르기) · "
                                    "3D — 클릭: 그 사진도 3D로 (다시 클릭하면 빼기)\n"
                                    "휠: 이전 / 다음 날짜 책갈피 (Shift+휠: 옆으로 넘기기) · ← →: 이전 / 다음 사진\n"
                                    "Shift+클릭: 사이의 사진 모두 고르기 · Ctrl+A: 이 날짜 모두 고르기 · Delete: 고른 사진 삭제 (휴지통)\n"
                                    "같은 눈의 사진 두 장을 클릭해 고른 뒤 [Glaucoma]: 스테레오 보기 · 경과 비교 · "
                                    "오른쪽 클릭: 환자 지정·다시 분석"))
        self.thumbs.stepped.connect(self._step)
        self.thumbs.removeKey.connect(self._delete_key)            # Delete: 고른 사진 삭제 (0.13.51)
        self.thumbs.selectAllKey.connect(self.pick_all_listed)     # Ctrl+A: 이 날짜의 사진 모두 고르기
        self.eye_rail = EyeRail(self.thumbs)                 # OD · OS, once per row, at its left
        self.thumbs.viewport().installEventFilter(self)
        self.thumbs.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.thumbs.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        # 날짜 책갈피: the list shows the photos of one exam date; the wheel over it goes to the exam
        # before / after (eventFilter). The photo under the mouse is previewed above (미리 보기)
        self.thumbs.setMouseTracking(True)
        self.thumbs.viewport().setMouseTracking(True)
        self._peek_grow = motion.Tween(self._grow_peek, PEEK_GROW_S, done=self._peek_grown)
        self.book_bar = QTabBar()
        self.book_bar.setObjectName("bookBar")
        self.book_bar.setExpanding(False)
        self.book_bar.setDrawBase(False)
        self.book_bar.setUsesScrollButtons(True)
        self.book_bar.setElideMode(Qt.TextElideMode.ElideNone)
        self.book_bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.book_bar.setToolTip("날짜 책갈피 — 누르면 그 검사일의 사진이 아래에 나옵니다 (맨 왼쪽은 전체, 그다음 최근 날짜부터)\n"
                                 "사진 목록 위에서 마우스 휠을 굴려도 넘어갑니다 · ✓: 그 날짜에서 고정한 사진 수")
        self.book_bar.setStyleSheet(
            f"QTabBar#bookBar::tab {{ background:{theme.CARD}; color:{theme.TEXT2}; padding:3px 12px; "
            f"margin:0 2px 0 0; border:1px solid {theme.CARD}; border-bottom:none; "
            "border-top-left-radius:7px; border-top-right-radius:7px; font-size:12px; }"
            f"QTabBar#bookBar::tab:hover {{ color:{theme.TEXT}; }}"
            f"QTabBar#bookBar::tab:selected {{ background:{theme.ACCENT}; color:#ffffff; font-weight:600; "
            f"border-color:{theme.ACCENT}; }}")
        self.book_bar.currentChanged.connect(self._on_book_tab)
        self.book_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.book_bar.customContextMenuRequested.connect(self._book_menu)
        self._stars_only = False             # ★만: the photo list shows the starred photos only
        self._pick_anchor: int | None = None  # the photo clicked last (Shift+클릭 picks from it to the next)
        self._last_trash: list[int] = []     # 지운 사진 of the last 삭제 (되돌리기 on the status bar)
        self.btn_stars = QToolButton()
        self.btn_stars.setObjectName("stripFold")
        self.btn_stars.setAutoRaise(True)
        self.btn_stars.setCheckable(True)
        self.btn_stars.setText("★만")
        self.btn_stars.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_stars.setToolTip("즐겨찾기(★)로 표시한 사진만 보기 — 표시: 사진 오른쪽 클릭 → 즐겨찾기")
        self.btn_stars.toggled.connect(self.set_stars_only)
        # (never what the bookmarks' row is as high as: with it deciding, the row — and with it the photos
        # above — settled a few pixels later on Windows, after Detail's frames had been laid out)
        self.btn_stars.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
        # 내리기 · 올리기: left of the bookmarks (before 전체) — it stays when the photo rows are down;
        # ▾: 마우스를 올리면 보이기 (the rows lowered come up while the mouse is on the bookmarks' row)
        self._strip_folded = bool(getattr(self.settings, "thumbs_folded", False))
        self._strip_auto = bool(getattr(self.settings, "thumbs_autoshow", False))
        self.btn_fold = QToolButton()
        self.btn_fold.setObjectName("stripFold")
        self.btn_fold.setAutoRaise(True)
        self.btn_fold.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_fold.clicked.connect(lambda: self.set_strip_folded(not self._strip_folded))
        self.thumbs.currentItemChanged.connect(self._on_thumb_current)
        self.thumbs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.thumbs.customContextMenuRequested.connect(self._thumb_menu)
        # 16장 보기 (VK-2 방식): the photos of the strip, 16 on one screen — picked the same way
        self.grid = PhotoGrid()
        self.grid.setToolTip(keys("클릭: 고르기(번호) · 다시 클릭: 빼기 · 더블클릭: Simple로 · "
                                  "Ctrl+클릭: 두 번째 사진(②)\n골랐으면 왼쪽 툴바의 [Multi]: 고른 사진만 보기 "
                                  "(다시 [Multi]: 16장으로) · 휠: 다음 / 이전 16장"))
        self.grid.pressed.connect(lambda iid: self._press_photo(iid, stay=True))
        self.grid.activated.connect(self._open_photo)
        self.grid.secondPicked.connect(self._pick_second)
        self.grid.menuRequested.connect(self._photo_menu)
        self.grid.pageChanged.connect(self._sync_grid_bar)
        self._thumb_rows = 1 if getattr(self.settings, "thumb_rows", 2) == 1 else 2   # (applied below, once
        self._sync_picks_ui()                                                         # the menus are there)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("views")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().hide()                # the views are switched with the icons above the photos
        self.view2d = ImageView()
        # (0.13.43: the same menu as a photo of the list — then 시신경유두 · 황반 · 돋보기)
        self.view2d.menuOpening.connect(lambda m: self.current is not None and self._fill_photo_menu(m, self.current["id"]))
        self.view2d.crossfade = True            # the next photo fades in over the last
        self.view2d.click_loupe = True          # not zoomed yet: the left button held shows the loupe
        self.view2d.hover_loupe = bool(self.settings.hover_loupe)   # … and the mouse over it, no button, too
        self.view2d.dblclick_leaves = True      # Detail: a double click goes back where one was (the
        self.view2d.activated.connect(self._to_simple)      # loupe: the 돋보기 tool)
        self.view2d.toggle_captions(True)
        self.nav2d = EdgeNav(self.view2d)       # Detail: ◀ ▶ at the sides of the photo · ← / →
        self.nav2d.stepped.connect(self._step)
        self.view2d.mark_menu = True            # its menu's 시신경유두 · 황반: stored for the photo shown
        self.view2d.discPicked.connect(self._on_disc_picked)
        self.view2d.foveaPicked.connect(self._on_fovea_picked)
        self.view2d.pinPlaced.connect(self._add_pin)             # 병변 핀 (pins.py)
        self.view2d.pinPicked.connect(self._remove_pin)
        self.view2d.pinMenu.connect(self._show_pin_menu)
        self.view2d.measured.connect(self._on_measured)
        self.view2d.hovered.connect(lambda t: self.lbl_hover.setText(t))
        # the 2D page holds view2d — Detail borrows it (see _place_overview)
        self.page2d = QWidget()
        self._lay2d = QVBoxLayout(self.page2d)
        self._lay2d.setContentsMargins(0, 0, 0, 0)
        self._lay2d.addWidget(self.view2d)
        self.page3d = self._build_3d()
        self.page_all = self._build_overview()
        self.tabs.addTab(self.page_all, "Detail")
        self.tabs.addTab(self.page2d, "2D 보기")      # (never shown: where view2d waits while Detail is not on screen)
        self.tabs.addTab(self.page3d, "3D 안구")
        self.multi = MultiView()                 # Simple and Multi
        self.multi.selected.connect(self._select_from_multi)
        self.multi.opened.connect(self._open_cell)
        self.multi.layoutChanged.connect(self._on_multi_layout)
        self.multi.stepped.connect(self._step_cell)
        self.multi.menuRequested.connect(self._cell_menu)
        self.multi.marked.connect(self._on_cell_marked)     # a cell's 시신경유두 · 황반 (right-click menu)
        self.multi.set_hover_loupe(bool(self.settings.hover_loupe))
        self.tabs.addTab(self.multi, "다중 보기")
        self.tabs.addTab(self.grid, "16장 보기")
        # 여러 장 3D: Simple's two photos (or the photos picked), each on its own 3D eye (pair3d.py)
        self.pair3d = Pair3D()
        self.pair3d.glError.connect(lambda msg: self.lbl_status.setText(f"3D를 그릴 수 없습니다: {msg}"))
        self.pair3d.activated.connect(self._to_simple)
        self.pair3d.set_bars_shown(bool(self.settings.bars_shown3d))   # (the 3D tab's 깊이·배율 막대, as it is)
        self.tabs.addTab(self.pair3d, "여러 장 3D")
        self.tabs.setCurrentWidget(self.page_all)
        self._pages = {"all": self.page_all, "2d": self.page2d, "3d": self.page3d,
                       "multi": self.multi, "grid": self.grid, "3d2": self.pair3d}
        self._ov_on = False
        self._set_disc3d(bool(self.settings.detail_disc3d), save=False)    # 유두 3D as it was left
        self.dock = DockOverlay(self.thumbs, centre)     # 미리 보기: the grown row of the list, painted over it
        self.tabs.installEventFilter(self)
        self._tab_fade = motion.Crossfade(self.tabs.findChild(QStackedWidget) or self.tabs)
        self.tabs.tabBar().tabBarClicked.connect(
            lambda i: i != self.tabs.currentIndex() and self._tab_fade.snap())
        self.tabs.currentChanged.connect(self._on_tab)
        # the row right of the menus: on Simple, its 화면 분할 and [선택 해제] (the views themselves are on
        # the command toolbar)
        self.view_bar = QWidget()
        self.view_bar.setObjectName("viewBar")
        vbar = QHBoxLayout(self.view_bar)
        vbar.setContentsMargins(4, 0, 4, 0)
        vbar.setSpacing(4)
        self.multi_bar = QWidget()
        mbar = QHBoxLayout(self.multi_bar)
        mbar.setContentsMargins(0, 0, 0, 0)
        mbar.setSpacing(4)
        mbar.addWidget(self.multi.take_topbar())
        mbar.addWidget(self.btn_clear_picks)
        self.multi_bar.hide()                # shown on Simple (_sync_views)
        vbar.addWidget(self.multi_bar)
        vbar.addStretch(1)
        self._top_lay.addWidget(self.view_bar, 1)     # in the menu bar's row
        # 화면 전체 has no title bar: its 최소화 · 창으로 · 닫기 at the right end of the menu bar's row (0.13.47)
        self.win_btns = QWidget()
        self.win_btns.setObjectName("winButtons")
        wb = QHBoxLayout(self.win_btns)
        wb.setContentsMargins(6, 0, 0, 0)
        wb.setSpacing(2)
        self.win_btn = {}
        for key, text, tip, fn in (
                ("min", "—", "최소화 — 작업 표시줄로 내립니다 (다시 누르면 화면 전체로)", self.showMinimized),
                ("window", "❐", "창으로 (F11 — 다시 누르면 화면 전체)", lambda: self.set_full_screen(False)),
                ("small", "❏", "작은 창으로 — 화면 일부만 차지하는 창이 됩니다 (메뉴 줄의 빈 곳 더블클릭도 같음 · "
                               "다시 더블클릭하면 화면 전체)",
                 lambda: self._to_small_window()),
                ("close", "✕", "프로그램 종료", lambda: self._on_action("exit"))):
            b = QToolButton(self.win_btns)
            b.setObjectName(f"win_{key}")
            b.setText(text)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            wb.addWidget(b)
            self.win_btn[key] = b
        self.win_btns.hide()                      # (shown on the whole screen: _sync_full_screen)
        self._top_lay.addWidget(self.win_btns)
        cl.addWidget(self.tabs, 1)
        # 16장 보기: the grid is the photo list, so the strip's place shows the grid's pages instead
        self.grid_bar = QWidget()
        self.grid_bar.setObjectName("gridBar")
        gb = QHBoxLayout(self.grid_bar)
        gb.setContentsMargins(12, 4, 12, 4)
        gb.setSpacing(8)
        self.btn_grid_prev = QToolButton()
        self.btn_grid_prev.setText("◀ 이전 16장")
        self.btn_grid_next = QToolButton()
        self.btn_grid_next.setText("다음 16장 ▶")
        for b, d in ((self.btn_grid_prev, -1), (self.btn_grid_next, 1)):
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, d=d: self.grid.set_page(self.grid.page() + d))
        self.lbl_grid_page = QLabel("", self)     # the page count: kept up to date, not on screen
        self.lbl_grid_page.hide()
        # how many are picked here — [Multi] (the command toolbar) shows them only — or let go
        self.lbl_grid_picks = QLabel("")
        self.lbl_grid_picks.setObjectName("gridPicks")
        self.btn_grid_clear = QToolButton()
        self.btn_grid_clear.setText("선택 해제")
        self.btn_grid_clear.setAutoRaise(True)
        self.btn_grid_clear.setToolTip("고른 사진을 모두 해제")
        self.btn_grid_clear.clicked.connect(self._clear_grid_picks)
        gb.addWidget(self.btn_grid_prev)
        gb.addWidget(self.btn_grid_next)
        gb.addStretch(1)
        gb.addWidget(self.lbl_grid_picks)
        gb.addWidget(self.btn_grid_clear)
        self.grid_bar.hide()
        # under the photos: the photo list over the whole width, the eye of each row at its left
        # (both straight in this row: a box of their own around them made the photos above settle
        # one round of the event loop later whenever the list changed height)
        strip = self._strip_row = QHBoxLayout()
        strip.setSpacing(0)
        strip.addWidget(self.eye_rail)
        strip.addWidget(self.thumbs, 1)
        strip.addWidget(self.grid_bar, 1)
        strip.setContentsMargins(0, 0, 0, 0)
        self.strip_w = QWidget()         # hidden on the 검토 tab (its timeline lists the photos there)
        books = QVBoxLayout(self.strip_w)            # the 날짜 책갈피 over the list they sort
        books.setContentsMargins(0, 0, 0, 0)
        books.setSpacing(0)
        tabs_row = QHBoxLayout()                     # 내리기 · 올리기, then the bookmarks (전체 first)
        tabs_row.setContentsMargins(0, 0, 0, 0)
        tabs_row.setSpacing(0)
        tabs_row.addWidget(self.btn_fold)
        tabs_row.addWidget(self.book_bar)
        tabs_row.addStretch(1)
        tabs_row.addWidget(self.btn_stars)
        books.addLayout(tabs_row)
        books.addLayout(strip)
        cl.addWidget(self.strip_w)
        # 마우스를 올리면 보이기: the rows lowered come up over the photos from the bookmarks' row
        self.rows_popup = RowsPopup(self.strip_w, centre)
        self.rows_popup.toggled.connect(self._rows_popped)
        self._place_overview(True)       # (the page on top until a patient is opened)

        self.setCentralWidget(centre)
        # the patient list: a window of its own (VK-2 OPEN LIST), the only list of patients
        self.patient_list = PatientListWindow(self.db, self)
        self.patient_list.patientSelected.connect(self._pick_patient)
        self.patient_list.openRequested.connect(self.open_patient)
        self.patient_list.allRequested.connect(self.show_all_photos)
        self.all_photos: AllPhotosWindow | None = None     # 전체 보기 (0.13.54): made when first asked for
        self.patient_list.examChecked.connect(self._on_exam_checked)
        self.patient_list.editRequested.connect(self._edit_patient)
        self.patient_list.deleteRequested.connect(self._delete_patient)
        self.patient_list.mergeRequested.connect(lambda: self.merge_patient())
        try:                                    # the order of the last time (환자 ID순 · 최근 방문순 · …)
            col, asc = (int(x) for x in str(self.settings.patient_sort).split(":"))
            self.patient_list.set_sort(col, bool(asc))
        except (TypeError, ValueError):
            pass
        self.patient_list.sortChanged.connect(self._keep_patient_sort)
        self.patient_list.importRequested.connect(self._import_files)
        self.patient_list.worklistRequested.connect(lambda: self.open_worklist())
        self.patient_list.inputRequested.connect(self.input_patient)
        self.patient_list.filesDropped.connect(self.review_import)
        self.patient_list.shown.connect(lambda on: self.acts["list"].setChecked(on))
        # 미리 보기: the patient list goes away with the mouse resting on the photo list under it
        self.patient_list.shown.connect(lambda on: on or QTimer.singleShot(0, self._grow_under_resting_mouse))

        # -- VK-2 toolbars ---------------------------------------------------------------
        specs = {c[0]: c for c in COMMANDS}
        self.tb_cmd = self._toolbar("cmdbar", "명령 툴바", self.CMDBAR_AREAS.get(self.settings.cmdbar_area,
                                                                             Qt.ToolBarArea.LeftToolBarArea),
                                    [specs[k] for k in CMDBAR], 28)
        # it moves: dragged by the handle (dots) at its top to the right edge or along the top, or put
        # there from its right-click menu; where it is, is remembered
        self.tb_cmd.setMovable(True)
        self.tb_cmd.setAllowedAreas(Qt.ToolBarArea.LeftToolBarArea | Qt.ToolBarArea.RightToolBarArea
                                    | Qt.ToolBarArea.TopToolBarArea)
        self.tb_cmd.setToolTip("명령 툴바 — 맨 위의 점 손잡이를 끌어 오른쪽이나 화면 위쪽으로 옮깁니다 "
                               "(오른쪽 클릭: 위치 고르기 — 큰 사진 아래에도)")
        # a low window: its buttons get smaller rather than its last ones (Glaucoma · 인쇄 · 설정 · 종료)
        # going behind the » at its end
        self.cmd_fit = FitToolBar(self.tb_cmd, 28)
        self.tb_cmd.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tb_cmd.customContextMenuRequested.connect(self._cmdbar_menu)
        self._cmdbar_under = False               # … or in a row under the large photos, over the photo list
        self._cmdbar_parked = False              # (closing: put back in the window's toolbar area, closeEvent)
        if self.settings.cmdbar_area == "under":
            self.move_cmdbar("under")
        self.tb_proc = self._toolbar("procbar", "영상 처리 툴바", Qt.ToolBarArea.BottomToolBarArea, PROCBAR, 30)
        self.tb_proc.visibilityChanged.connect(lambda v: self.acts["tools"].setChecked(v))
        self.acts["tools"].setChecked(True)
        self.acts["list"].setChecked(False)
        self.pop_gamma = GammaPopup("감마", 20, 400, 100, lambda v: f"{v / 100:.2f}", self)
        self.pop_contrast = SliderPopup("대비", 10, 300, 100, lambda v: f"{v}%", self)
        self.pop_bright = SliderPopup("밝기", -100, 100, 0, lambda v: f"{v:+d}", self)
        self.s_gamma, self.s_contrast, self.s_bright = (
            p.slider for p in (self.pop_gamma, self.pop_contrast, self.pop_bright))
        for p in (self.pop_gamma, self.pop_contrast, self.pop_bright):
            p.slider.valueChanged.connect(self._schedule_adjust)
            p.pressed.connect(self._push_history)
        self._build_menus()
        self._apply_buttons()
        mb = self.menuBar()
        self._line_in_menubar = not mb.isNativeMenuBar()
        if self._line_in_menubar:
            mb.setCornerWidget(self.top_w, Qt.Corner.TopRightCorner)
            mb.installEventFilter(self)
        else:                                    # the system's menu bar (Mac): a row of its own
            self._centre_lay.insertWidget(0, self.top_w)
            self.top_w.installEventFilter(self)  # (its empty part: a double click as on the title bar)
        self.acts["captions"].toggled.connect(self.view2d.toggle_captions)
        self.acts["overlay"].toggled.connect(self.view2d.toggle_overlays)

        # -- log dock -------------------------------------------------------------
        self.log = QTableWidget(0, 4)
        self.log.setHorizontalHeaderLabels(["시각", "구분", "내용", "파일"])
        self.log.verticalHeader().setVisible(False)
        self.log.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.log.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.log.doubleClicked.connect(self._open_log_path)
        dock = QDockWidget("가져오기 기록", self)
        dock.setWidget(self.log)
        dock.setObjectName("log")
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        dock.hide()
        self.act_log.toggled.connect(dock.setVisible)
        dock.visibilityChanged.connect(lambda v: (self.act_log.setChecked(v), v and self._fill_log()))

        # -- status bar (VK-2: Image Info | Patient ID | Name | messages) ---------------
        sb = QStatusBar()
        self.lbl_watch = QLabel("감시 꺼짐")
        self.lbl_info = QLabel("")
        self.lbl_info.setObjectName("imageInfo")
        # as wide as its text when there is room, but never what sets the window's smallest width: the photo's
        # line changes as photos are shown (OD (우안) · OS (좌안) …) and the window grew and shrank with it (0.13.75 —
        # once the side-by-side 3D bar lost its buttons, the status bar became the widest part). Its tool tip has it all.
        self.lbl_info.setMinimumWidth(60)
        # what just happened / what to do next: cut with … (the whole text in the tool tip) rather than
        # making the window wider — a long hint must never set the window's smallest width
        self.lbl_status = ElidedLabel("")
        self.lbl_status.PAD = 4
        self.lbl_measure = QLabel("")
        self.lbl_measure.setObjectName("measure")
        self.lbl_measure.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_measure.hide()
        self.lbl_hover = QLabel("", self)         # x, y · RGB under the mouse: not on screen any more
        self.lbl_hover.hide()
        sb.addWidget(self.lbl_watch)
        self.lbl_share = QLabel("")               # server: the address the other computers connect to
        self.lbl_share.setStyleSheet(f"color:{theme.GREEN}; font-weight:600")
        self.lbl_share.hide()
        sb.addWidget(self.lbl_share)
        self._share_busy = False
        self._share_timer = QTimer(self, timeout=self._poll_share)
        sb.addWidget(self.banner)                 # the patient: name · ID · birth date (age) · sex
        sb.addWidget(self.lbl_info)
        sb.addWidget(self.lbl_status, 1)
        # 처리됨 (0.13.36): what is applied to the photo on screen — 선명 · 향상 · 감마 … light no button, so
        # a processed photo (printed, saved) could be taken for the original; pressed: the processing goes
        self.btn_processed = QToolButton(self)
        self.btn_processed.setObjectName("processedChip")
        self.btn_processed.setAutoRaise(True)
        self.btn_processed.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_processed.setStyleSheet(
            f"QToolButton#processedChip {{ background:{theme.ORANGE}; color:#1d1d1f; font-weight:600;"
            f" border:none; border-radius:9px; padding:1px 9px; }}")
        self.btn_processed.clicked.connect(self._processing_off)
        self.btn_processed.hide()
        sb.addPermanentWidget(self.btn_processed)
        sb.addPermanentWidget(self.lbl_measure)
        # 자가 점검 · 새 버전: shown only when there is something to tell (selfcheck.py, updates.py)
        self.btn_check = QToolButton(self)
        self.btn_check.setObjectName("checkAlert")
        self.btn_check.setAutoRaise(True)
        self.btn_check.setStyleSheet(f"QToolButton#checkAlert {{ color:{theme.ORANGE}; font-weight:600; }}")
        self.btn_check.clicked.connect(lambda: self.show_check())
        self.btn_check.hide()
        sb.addPermanentWidget(self.btn_check)
        self.btn_undo_trash = QToolButton(self)      # 삭제 뒤 잠깐: 되돌리기 (0.13.51)
        self.btn_undo_trash.setAutoRaise(True)
        self.btn_undo_trash.setText("↩ 삭제 되돌리기")
        self.btn_undo_trash.setStyleSheet(f"QToolButton {{ color:{theme.ACCENT}; font-weight:600; }}")
        self.btn_undo_trash.setToolTip("방금 지운 사진을 되돌립니다 — 나중에는 파일 → 지운 사진 (휴지통)")
        self.btn_undo_trash.clicked.connect(lambda: self.undo_trash())
        self.btn_undo_trash.hide()
        sb.addPermanentWidget(self.btn_undo_trash)
        self._undo_trash_timer = QTimer(self)
        self._undo_trash_timer.setSingleShot(True)
        self._undo_trash_timer.setInterval(15000)
        self._undo_trash_timer.timeout.connect(self.btn_undo_trash.hide)
        self.btn_update = QToolButton(self)
        self.btn_update.setObjectName("updateAlert")
        self.btn_update.setAutoRaise(True)
        self.btn_update.setStyleSheet(f"QToolButton#updateAlert {{ color:{theme.ACCENT_HI}; font-weight:600; }}")
        self.btn_update.clicked.connect(lambda: self.show_update())
        self.btn_update.hide()
        sb.addPermanentWidget(self.btn_update)
        # 0.13.45: the version always in sight, at the right end of the status bar (also in the title and
        # 도움말 → 프로그램 정보) — on the phone to support, "which version?" is answered at a glance
        self.lbl_version = QLabel(f"v{__version__}", self)
        self.lbl_version.setObjectName("appVersion")
        self.lbl_version.setStyleSheet(f"QLabel#appVersion {{ color:{theme.TEXT2}; padding:0 6px; }}")
        self.lbl_version.setToolTip(f"{APP_TITLE} 버전 {__version__}")
        sb.addPermanentWidget(self.lbl_version)
        self.check_findings: list = []
        self._check_files: list = []
        self.newer_version = ""
        self._check_timer = QTimer(self, timeout=lambda: self.run_check())
        # current 2D magnification; its menu = 화면 맞춤 ▾ (zoom steps)
        # (not on screen any more: the 화면 맞춤 tool has the same menu)
        self.btn_zoom = QToolButton(self)
        self.btn_zoom.hide()
        self.btn_zoom.setText("배율 맞춤")
        self.btn_zoom.setToolTip("2D 배율 — 눌러서 배율 고르기 · +/−/0/1 키")
        self.btn_zoom.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_zoom.setAutoRaise(True)
        self.btn_zoom.setMenu(self.menus["fit"])
        self.view2d.zoomChanged.connect(self._show_zoom)
        self.setStatusBar(sb)

        a = QAction(self)
        a.setShortcut(QKeySequence("Ctrl+C"))
        a.triggered.connect(lambda: self._on_action("copy"))
        self.addAction(a)
        self._adjust_timer = QTimer(self, singleShot=True, timeout=self._apply_adjust)
        self._results: list[ImportResult] = []
        self._result_timer = QTimer(self, singleShot=True, timeout=self._flush_results)
        self._set_thumb_rows(self._thumb_rows)       # the photo list by eye, or one line

    SCAN_TIP = ("슬릿이 고른 방향으로 사진을 훑는 동안 안구에서 같은 망막 위치를 보여 줍니다 — 위아래는 옆에서 본 세로 단면에서 "
                "빛이 동공을 지나 망막에 닿는 모습, 좌우는 앞을 연 안구의 망막 위로 (사진 나란히). 안구를 누르거나 돌리면 멈춥니다.")

    @staticmethod
    def _bar_icon(button: QAbstractButton, name: str, what: str, tip: str = "") -> None:
        """A button of the 3D bar as a picture (0.13.37): its name comes up when the mouse is on it, the
        name first and then what it does."""
        button.setText("")
        button.setIcon(icon_looks.icon(name, style="accent"))
        button.setIconSize(QSize(20, 20))
        button.setAccessibleName(what)
        button.setToolTip(what)               # 0.13.46: only its name when the mouse is on it (0.13.61: no What's This)

    def _popup3d(self, button: QAbstractButton, title: str, *rows: QWidget, on_click: bool = True) -> QFrame:
        """Settings that come up under a picture of the 3D bar (0.13.46): a card in a small window of its
        own, closed by a click anywhere else."""
        pop = QFrame(self, Qt.WindowType.Popup)
        pop.setObjectName("popup3d")
        pop.setStyleSheet(f"QFrame#popup3d {{ background:{theme.BG}; border:1px solid {theme.SEP}; border-radius:10px; }}")
        lay = QVBoxLayout(pop)
        lay.setContentsMargins(10, 8, 10, 10)
        box = card(title, *rows)
        box.setMinimumWidth(300)
        lay.addWidget(box)
        pop.hide()
        if on_click:
            button.clicked.connect(lambda: self._show_popup3d(button, pop))
        return pop

    def _show_popup3d(self, button: QAbstractButton, pop: QFrame) -> None:
        """Under ``button``, its right edge at the button's (kept on the screen)."""
        pop.adjustSize()
        at = button.mapToGlobal(QPoint(button.width(), button.height() + 4))
        x, y = at.x() - pop.width(), at.y()
        scr = button.screen().availableGeometry() if button.screen() else None
        if scr is not None:
            x = max(scr.left(), min(x, scr.right() - pop.width()))
            y = min(y, scr.bottom() - pop.height())
        pop.move(x, y)
        pop.show()
        pop.raise_()

    def _scan_icon_clicked(self) -> None:
        """The bar's 슬릿 스캔: while it runs, 멈춤; else its settings (direction · ▶ 슬릿 스캔) come up."""
        if self._show.playing:
            self._toggle_scan()
        else:
            self._show_popup3d(self.b_scan, self.pop_scan3d)

    def _build_3d(self) -> QWidget:
        """3D tab: the eye, a slim bar with the main choices and actions above it, and the settings in
        grouped cards beside it (each control under the heading it belongs to)."""
        w = QWidget()
        outer = QHBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        main = QWidget()
        lay = QVBoxLayout(main)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QWidget()
        bar.setObjectName("bar3d")
        top = QHBoxLayout(bar)
        top.setContentsMargins(10, 6, 10, 6)
        top.setSpacing(8)

        # -- the look: 간단히 (the light-weight model) or 자세히 (the anatomical one) — in 설정, the card
        # 안구 모형 (0.13.37: off the bar, which keeps the view and the actions) -------------------------
        self._detail_buttons = {}
        for label, key, tip in (("간단히", "simple", "가벼운 기본 모형 — 느린 PC에서도 부드럽게 움직입니다"),
                                ("자세히", "detailed", "실제 해부 구조 — 각막·홍채·수정체·공막 층·외안근")):
            b = segment(label, tip)
            b.clicked.connect(lambda _=False, k=key: self._set_3d_detail(k))
            self._detail_buttons[key] = b
        self.seg_detail = Segmented(list(self._detail_buttons.values()))

        # -- the viewpoint: 외부 | 내부 as two pictures (the eyeball · the retina from inside) -------------
        self.r_out, self.r_in = segment(""), segment("")
        self._bar_icon(self.r_out, "eye_out", "외부", "안구 모형을 바깥에서 봅니다")
        self._bar_icon(self.r_in, "eye_in", "내부", "동공을 지나 안으로 들어가 망막을 바라봅니다 (망막 시점)")
        self.seg_mode = Segmented([self.r_out, self.r_in], on_card=False)
        self.r_out.setChecked(True)
        self.r_out.toggled.connect(self._on_3d_mode)

        # -- how the eye is opened (outside): the front cut, or cut along the photo's vertical
        # meridian and seen from the side; the slider sets the depth of either (right end = closed)
        self.c_view3d = QComboBox(w)            # the choice itself (the two segments show and set it)
        self.c_view3d.hide()
        tips = {"front": "앞부분을 잘라 안쪽 망막을 봅니다 (깊이 막대: 자르는 깊이)",
                "section": "사진의 세로 자오선을 따라 안구를 잘라 옆에서 봅니다 — 공막·맥락막·망막 층, "
                           "홍채·수정체·각막 단면과 화각 (깊이 막대 맨 아래 = 정확히 반)"}
        self._view_buttons = {}
        for label, key in (("앞쪽 절개", "front"), ("세로 단면", "section")):
            self.c_view3d.addItem(label, key)
            self.c_view3d.setItemData(self.c_view3d.count() - 1, tips[key], Qt.ItemDataRole.ToolTipRole)
            b = segment(label, tips[key])
            b.clicked.connect(lambda _=False, k=key: self.c_view3d.setCurrentIndex(self.c_view3d.findData(k)))
            self._view_buttons[key] = b
        self.seg_view = Segmented(list(self._view_buttons.values()))
        self._view_buttons["front"].setChecked(True)
        self.c_view3d.currentIndexChanged.connect(lambda _: (self._sync_view_buttons(),
                                                             self._set_3d_view(self.c_view3d.currentData())))
        self._cut_values = {"front": 25, "section": 0, "inside": self.INSIDE_DEPTH0}
        self.s_cut = QSlider(Qt.Orientation.Horizontal)
        self.s_cut.setRange(-30, 100)
        self.s_cut.setValue(25)
        self.s_cut.setMinimumWidth(120)
        self.s_cut.setToolTip("자르는 깊이 (오른쪽 끝 = 닫힌 안구) — 3D 화면 위의 깊이 막대와 같습니다")
        self.s_cut.valueChanged.connect(self._on_cut)
        self.s_glass = QSlider(Qt.Orientation.Horizontal)
        self.s_glass.setRange(0, 100)
        self.s_glass.setValue(int(self.settings.glass3d))
        self.s_glass.setMinimumWidth(120)
        self.s_glass.setToolTip("공막을 유리처럼 비쳐 보이게 합니다 — 사진이 있는 망막은 진하게 남아, 안구를 돌리면 "
                                "안쪽 망막이 입체로 보입니다 (왼쪽 끝 = 불투명한 흰 공막)")
        self.s_glass.valueChanged.connect(self._on_glass)
        self.c_xray3d = Switch("망막 투시")
        self.c_xray3d.setToolTip("공막·맥락막 바깥 면에 망막의 사진을 그대로 비춰 봅니다 "
                                 "(바깥에서 보므로 좌우가 뒤집혀 보입니다)")
        self.c_xray3d.toggled.connect(self._on_xray)

        # -- 망막 입체: the retina's relief (relief.py) and the light on it -----------------------
        self.c_surface3d = Switch("표면 높낮이")
        self.c_surface3d.setToolTip("혈관은 솟고, 시신경 유두의 함몰(cup)과 황반의 오목(pit)은 파이도록 사진이 얹힌 "
                                    "망막 표면을 실제로 올리고 내립니다 — 돌려 보면 높낮이가 보입니다 (자세히 보기)\n"
                                    "꺼 두면(기본) 촬영한 사진 그대로 망막에 얹습니다")
        self.c_surface3d.setChecked(bool(self.settings.surface3d))
        self.c_surface3d.toggled.connect(self._on_surface)
        self.s_height3d = QSlider(Qt.Orientation.Horizontal)
        self.s_height3d.setRange(0, 100)
        self.s_height3d.setValue(int(self.settings.surface_height3d))
        self.s_height3d.setMinimumWidth(120)
        self.s_height3d.setToolTip("높낮이를 얼마나 크게 보일지 (실제보다 과장해서 보여 줍니다)")
        self.s_height3d.valueChanged.connect(self._on_height)
        self.c_bars3d = Switch("막대 옮기기")
        self.c_bars3d.setToolTip("켜면 깊이 막대 · 배율 막대를 끌어서 옮기고 더블클릭으로 가로 ↔ 세로로 바꿀 수 있습니다 "
                                 "(끄면 제자리에 고정)")
        self.c_bars3d.setChecked(bool(self.settings.bars_movable3d))
        self.c_bars3d.setEnabled(bool(self.settings.bars_shown3d))
        self.c_bars3d.toggled.connect(lambda on: self._set_bars_movable(on))
        # 막대 보기 (0.13.53): the 깊이 · 배율 막대 over the eye, or none (the wheel · +/− still zoom)
        self.c_barsshow3d = Switch("깊이 · 배율 막대 보기")
        self.c_barsshow3d.setToolTip("켜면 3D 안구 위에 깊이 막대 · 배율 막대가 나옵니다 — 끄면 막대 없이 안구만 "
                                     "(확대는 휠 · +/−로 그대로)")
        self.c_barsshow3d.setChecked(bool(self.settings.bars_shown3d))
        self.c_barsshow3d.toggled.connect(lambda on: self.set_bars_shown3d(on))

        # -- effects ---------------------------------------------------------------------------
        self.c_relief3d = Switch("입체 조명")
        self.c_relief3d.setToolTip("표면의 높낮이에 비스듬한 빛을 비춰 혈관과 유두·황반이 도드라져 보이게 합니다 "
                                   "(안구를 돌리면 빛이 따라 움직입니다)\n"
                                   "꺼 두면(기본) 사진의 밝기를 바꾸지 않습니다")
        self.c_relief3d.setChecked(bool(self.settings.relief3d))
        self.c_relief3d.toggled.connect(self._on_relief)
        # 자동 회전: on the bar, as a picture (0.13.37: out of 설정 → 효과)
        self.c_spin3d = QPushButton()
        self.c_spin3d.setObjectName("toggle")
        self.c_spin3d.setCheckable(True)
        self._bar_icon(self.c_spin3d, "spin", "자동 회전",
                       "손을 떼고 있으면 안구가 천천히 돕니다 (만지면 멈췄다가 다시 돕니다)")
        self.c_spin3d.setChecked(bool(self.settings.auto_rotate3d))
        self.c_spin3d.toggled.connect(self._on_spin)
        self.c_fov3d = Switch("화각 표시")
        self.c_fov3d.setToolTip("세로 단면에는 안구 중심에서 잰 화각(선·각도), 다른 보기에는 망막 위 촬영 범위의 경계")
        self.c_fov3d.toggled.connect(self._on_fov_marks)
        self.c_side3d = Switch("사진 나란히")
        self.c_side3d.setToolTip("3D 안구 오른쪽에 사진을 평면으로 함께 보여 줍니다 (검은 바탕)")
        self.c_side3d.toggled.connect(self._on_side_photo)
        # 한 장 | 두 장 (0.13.53): the eye alone, or the photo beside it (사진 나란히) — on the bar, both in
        # 외부 and 내부
        self.r_one3d, self.r_two3d = segment(""), segment("")
        self._bar_icon(self.r_one3d, "view_one", "한 장", "3D 안구만 크게 봅니다")
        self._bar_icon(self.r_two3d, "view_two", "두 장", "3D 안구 오른쪽에 사진을 평면으로 함께 봅니다 (사진 나란히)")
        self.seg_side3d = Segmented([self.r_one3d, self.r_two3d], on_card=False)
        self.r_one3d.setChecked(True)
        self.r_two3d.toggled.connect(lambda on: self.c_side3d.isChecked() != on and self.c_side3d.setChecked(on))
        self.c_side3d.toggled.connect(lambda on: (self.r_two3d if on else self.r_one3d).setChecked(True))

        # -- what is shown -----------------------------------------------------------------------
        self.c_nerve = Switch("시신경")
        self.c_nerve.setChecked(True)
        self.c_nerve.toggled.connect(lambda on: (setattr(self.eye3d, "show_nerve", on), self.eye3d.update()))
        self.c_muscle = Switch("외안근")
        self.c_muscle.setToolTip("네 곧은근과 두 빗근의 부착부(절단면)를 함께 표시")
        self.c_muscle.toggled.connect(lambda on: (setattr(self.eye3d, "show_muscles", on), self.eye3d.update()))
        self.c_grid = Switch("각도 격자")
        self.c_grid.setToolTip("후극에서 10°마다 링 (30°마다 진하게)")
        self.c_grid.toggled.connect(lambda on: (setattr(self.eye3d, "show_grid", on), self.eye3d.update()))
        self.c_adj3d = Switch("영상 처리 적용")
        self.c_adj3d.setToolTip("2D에서 조정한 밝기·대비·필터를 3D의 사진에도 적용 (끄면 찍은 그대로)")
        self.c_adj3d.setChecked(False)
        self.c_adj3d.toggled.connect(lambda _: self._mark_3d_dirty())

        # -- how the photo lies on the retina ------------------------------------------------------
        self.sp_fov = QDoubleSpinBox()
        self.sp_fov.setRange(10, 240)
        self.sp_fov.setDecimals(1)
        self.sp_fov.setSuffix("°")
        self.sp_fov.valueChanged.connect(self._on_mapping)
        self.c_fovtype = QComboBox()
        self.c_fovtype.addItem("안구 중심각", "internal")
        self.c_fovtype.addItem("외부각(동공)", "external")
        self.c_fovtype.currentIndexChanged.connect(self._on_mapping)
        self.c_proj = QComboBox()
        for k in proj.PROJECTIONS:
            self.c_proj.addItem(proj.PROJECTION_LABELS[k], k)
        self.c_proj.currentIndexChanged.connect(self._on_mapping)
        self.sp_roll = QDoubleSpinBox()
        self.sp_roll.setRange(-180, 180)
        self.sp_roll.setSuffix("°")
        self.sp_roll.valueChanged.connect(self._on_mapping)
        for wdg in (self.sp_fov, self.c_fovtype, self.c_proj, self.sp_roll):
            wdg.setFixedWidth(148)
        b_save_map = QPushButton("화각·투영 저장")
        self.b_save_map = b_save_map
        b_save_map.setObjectName("plain")
        b_save_map.setToolTip("이 사진의 화각·투영을 저장해 다음에도 이대로 엽니다")
        b_save_map.clicked.connect(self._save_mapping)
        self.c_align3d = Switch("실제 위치에 맞춤")
        self.c_align3d.setToolTip("사진의 황반을 안구 뒤쪽 한가운데(후극)에, 시신경 유두를 코쪽 제자리에 오도록 사진을 얹습니다 —\n"
                                  "사진 중심이 황반이 아니어도(유두 중심 · 주변부 촬영) 망막의 실제 위치에 놓입니다.\n"
                                  "황반·유두를 잘못 찾았으면 2D 사진에서 오른쪽 클릭으로 직접 지정하세요. 끄면 사진 중심을 후극에 둡니다.")
        self.c_align3d.setChecked(self.settings.align3d)
        self.c_align3d.toggled.connect(self._on_align)
        self.b_fit_fov = QPushButton("황반–유두 거리로 크기 맞춤")
        self.b_fit_fov.setObjectName("plain")
        self.b_fit_fov.setToolTip(self.FIT_FOV_TIP)
        self.b_fit_fov.clicked.connect(self._fit_fov)
        self.lbl_3d = QLabel("")
        self.lbl_3d.setObjectName("caption")
        self.lbl_3d.setWordWrap(True)

        # -- the bar: the main choices on the left, the actions on the right --------------------------
        # 슬릿 스캔: the photo flat next to the eye and the scan presentation
        self.b_scan = QPushButton()
        self.b_scan.setObjectName("bar3dIcon")        # (grey as the other pictures: the blue arrow shows)
        self._bar_icon(self.b_scan, "slit_scan", "슬릿 스캔", self.SCAN_TIP)
        self.b_scan.clicked.connect(self._scan_icon_clicked)
        self.b_full3d = QPushButton()
        self._bar_icon(self.b_full3d, "expand", "크게 보기", "3D 안구와 사진을 화면 전체로 (Esc: 돌아가기 · Space: 슬릿 스캔)")
        self.b_full3d.clicked.connect(self._toggle_full_3d)
        self.eye3d = EyeView()                # (its tool tip and what the wheel does: _set_wheel3d)
        self.eye3d.dblclick_leaves = True     # a double click: Simple (the start view: 0 · [처음 시점])
        self.eye3d.activated.connect(self._to_simple)
        self.eye3d.depthWheel.connect(self._on_depth_wheel)
        self.eye3d.pinPlaced.connect(self._add_pin)              # 병변 핀: a click on the retina (b_pin3d)
        self.eye3d.pinMissed.connect(lambda: self._where.say("핀은 사진이 있는 망막 안쪽에 꽂습니다 — 안구를 열거나 "
                                                             "내부에서 누르세요", hold=2.0))
        self.eye3d.pinPicked.connect(self._remove_pin)           # … a click on a pin: it goes (Ctrl+Z: back)
        self.eye3d.pinMenu.connect(self._show_pin_menu)          # … a right click on a pin: 메모 · 지우기
        self.eye3d.pinHovered.connect(self._on_pin_hover3d)
        self.b_pin3d = QPushButton()                 # 병변 핀: an arrow at a spot (0.13.37: a picture, no words)
        self.b_pin3d.setObjectName("toggle")
        self.b_pin3d.setCheckable(True)
        self._bar_icon(self.b_pin3d, "pin", "병변 핀", keys(
            "켜고 망막을 누르면 그곳을 가리키는 화살표가 꽂힙니다 — 시계 방향과 유두에서의 거리가 붙고, 2D 사진에도 같은 핀이 "
            "보입니다 · 핀을 다시 누르면 지워집니다 (Ctrl+Z: 되돌리기) · 핀을 오른쪽 클릭: 메모 · 지우기 · ▾: 골라 지우기 · "
            "모두 지우기"))
        self.b_pin3d.toggled.connect(self._set_pin_mode3d)
        # -- 망막박리 (추정, detach.py): the detached retina lifted by an estimated height --------------
        self._rd_now: dict | None = None          # the photo on screen: its grid, camera, mask, tears, estimate
        self.b_rd3d = QPushButton()
        self._bar_icon(self.b_rd3d, "detach", "Retinal Detachment (추정)",
                       "사진에서 박리된 범위를 잡고 그곳의 망막을 추정한 높이만큼 들어 올려 보여 줍니다 — 사진 한 장에는 "
                       "높이가 없으므로 설명을 위한 추정입니다 (자세히 보기)")
        self.c_rd3d = Switch("Detach 3D")
        self.c_rd3d.setToolTip("사진이 망막박리로 보이면 박리 범위를 잡고, 그곳의 망막을 추정한 높이만큼 들어 올립니다 "
                               "(박리로 보이지 않으면 아무것도 들어 올리지 않습니다)\n"
                               "높이는 박리 경계에서의 거리 · 사진의 창백한 정도 · 주름으로 추정한 것입니다 (측정 아님)")
        self.settings.rd3d = False           # (0.13.71: on for one visit of the 3D page only — never kept)
        self.c_rd3d.setChecked(False)
        self.c_rd3d.toggled.connect(self._on_rd)
        self.b_rd_auto = QPushButton("자동으로 찾기")
        self.b_rd_auto.setToolTip("실제 망막박리 사진으로 학습한 모델이 이 사진이 박리인지 먼저 판단하고, 박리로 보일 때만 "
                                  "그 범위를 잡습니다 (제안 — 틀리면 그리기 · 지우개로 고칩니다 · 박리가 아니라고 보면 "
                                  "아무것도 잡지 않습니다)")
        self.b_rd_auto.clicked.connect(lambda: self._rd_auto())
        self.b_rd_pale = QPushButton("창백한 곳 잡기")
        self.b_rd_pale.setToolTip("박리가 맞는데 자동으로 찾기가 잡지 못할 때 씁니다 — 사진에서 창백하고 회색인 곳을 범위로 "
                                  "잡습니다 (0.13.70까지의 방식: 정상 사진에서는 밝은 가운데가 잡히므로, 박리가 아닌 곳은 "
                                  "지우개로 지워 주세요)")
        self.b_rd_pale.clicked.connect(self._rd_pale)
        self.rd_tools: dict[str, QPushButton] = {}
        for key, label, tip in (("paint", "범위 그리기", "3D 안구의 망막 위를 끌어 박리된 곳을 칠합니다 (안구를 열거나 내부에서)"),
                                ("erase", "지우개", "3D 안구의 망막 위를 끌어 박리가 아닌 곳을 지웁니다"),
                                ("tear", "열공 지정", "망막에서 열공(찢어진 곳)을 눌러 표시합니다 — 그곳에서 망막이 열리고 아래가 "
                                                  "드러납니다 · 다시 누르면 지워집니다")):
            b = QPushButton(label)
            b.setObjectName("toggle")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.toggled.connect(lambda on, key=key: self._set_rd_tool(key if on else None))
            self.rd_tools[key] = b
        self.b_rd_clear = QPushButton("모두 지우기")
        self.b_rd_clear.setToolTip("이 사진의 박리 범위와 열공을 모두 지웁니다")
        self.b_rd_clear.clicked.connect(self._rd_clear)
        self.s_rd_height = QSlider(Qt.Orientation.Horizontal)
        self.s_rd_height.setRange(5, 100)
        self.s_rd_height.setValue(int(self.settings.rd_height3d))
        self.s_rd_height.setMinimumWidth(120)
        self.s_rd_height.setToolTip("박리가 얼마나 높이 들떠 보일지 (추정한 모양을 이만큼 키웁니다 — 100 = 가장 높은 곳 약 5 mm)")
        self.s_rd_height.valueChanged.connect(self._on_rd_height)
        self.b_rd_play = QPushButton("▶ Detach 진행")
        self.b_rd_play.setToolTip("열공(없으면 가장자리)에서부터 망막이 들떠 퍼지는 모습을 보여 줍니다")
        self.b_rd_play.clicked.connect(self._rd_play)
        self.lbl_rd = QLabel("")
        self.lbl_rd.setWordWrap(True)
        self.lbl_rd.setObjectName("hint")
        self.eye3d.rd_on = bool(self.settings.rd3d)
        self.eye3d.rd_amount = self.settings.rd_height3d / 100.0
        self.eye3d.rdStroke.connect(self._rd_stroke)
        self.eye3d.rdStrokeEnd.connect(self._rd_stroke_end)
        self.eye3d.rdTear.connect(self._rd_tear)
        self.eye3d.rdMissed.connect(lambda: self._where.say("사진이 있는 망막 안쪽에서 합니다 — 안구를 열거나 내부에서 "
                                                            "누르세요", hold=2.0))
        self.eye3d.rdPlayed.connect(lambda: self.b_rd_play.setText("▶ Detach 진행"))
        self.b_pin_menu3d = QPushButton("▾")
        self.b_pin_menu3d.setObjectName("pinMenu3d")
        self.b_pin_menu3d.setStyleSheet("padding: 6px 8px;")
        self.b_pin_menu3d.setToolTip("병변 핀: 메모 · 지우기 · 골라 지우기 · 모두 지우기 (되돌리기: Ctrl+Z)")
        self.menu_pin3d = QMenu(self.b_pin_menu3d)
        for key in ("pin_note", "pin_undo", None, "pin_clear"):
            if key is None:
                self.menu_pin3d.addMenu(self.menu_pin_pick)
            else:
                self.menu_pin3d.addAction(self.pin_acts[key])
        self.b_pin_menu3d.clicked.connect(
            lambda: self.menu_pin3d.exec(self.b_pin_menu3d.mapToGlobal(self.b_pin_menu3d.rect().bottomLeft())))
        self._depth_wheel = 0.0               # (the part of a slider step a fine wheel has not made up yet)
        self.lbl_zoom3d = QLabel("배율 ×1.0", bar)     # (not shown: owned by the bar, so it goes with the window)
        self.lbl_zoom3d.hide()
        self.lbl_zoom3d.setObjectName("hint3d")
        self.lbl_zoom3d.setToolTip("처음 보기 대비 확대 배율 · 0: 처음 보기")
        # 확대 바: ×0.3 … ×16 on a logarithmic scale (the middle of the start view = ×1) — shown over the
        # eye as the 배율 막대 (below); the slider and the label are the value only
        self.s_zoom3d = QSlider(Qt.Orientation.Horizontal, bar)
        self.s_zoom3d.hide()
        self.s_zoom3d.setRange(round(100 * math.log2(self.ZOOM3D[0])), round(100 * math.log2(self.ZOOM3D[1])))
        self.s_zoom3d.setValue(0)
        self.s_zoom3d.setPageStep(50)
        self.s_zoom3d.setFixedWidth(170)
        self.s_zoom3d.setToolTip("확대 바: 오른쪽으로 끌면 확대, 왼쪽으로 끌면 축소 (화면 가운데를 중심으로)")
        self.s_zoom3d.valueChanged.connect(lambda v: self.eye3d.set_magnification(2.0 ** (v / 100.0)))
        self.eye3d.zoomChanged.connect(self._on_zoom3d)
        self.eye3d.glError.connect(self._on_gl_error)
        self.b_inspector = QPushButton()
        self.b_inspector.setObjectName("toggle")
        self.b_inspector.setCheckable(True)
        self.b_inspector.setChecked(bool(self.settings.panel3d))
        self._bar_icon(self.b_inspector, "settings", "설정",
                       "3D 보기 설정 열기 / 닫기 — 안구 모형 (간단히 · 자세히) · 사진 (황반 · 유두 지정) · 시점")
        # 0.13.82: 3D | Detach 3D — the plain eye and the detached retina lifted (an estimate) are two
        # modes of the 3D page; the second chosen here, from the plain one (or with [Detach 3D ▾ 안구 모양])
        self.b_kind_plain = segment("3D", "일반 3D — 안구 모형과 사진")
        self.b_kind_rd = segment("Detach 3D", "망막박리 3D — 사진에서 박리된 범위의 망막을 추정한 높이만큼 들어 "
                                              "올려 보여 줍니다 (추정 · 참고용)")
        self.b_kind_plain.setAccessibleName("3D")
        self.b_kind_rd.setAccessibleName("Detach 3D")
        self.seg_kind3d = Segmented([self.b_kind_plain, self.b_kind_rd], on_card=False)
        self.seg_kind3d.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.b_kind_plain.setChecked(True)
        self.b_kind_plain.clicked.connect(lambda: self.set_detach3d(False))
        self.b_kind_rd.clicked.connect(lambda: self.set_detach3d(True))
        top.addWidget(self.seg_kind3d)
        top.addWidget(self.seg_mode)
        top.addWidget(self.seg_side3d)
        top.addWidget(self.c_spin3d)
        top.addStretch(1)
        # 0.13.46: 사진 맞춤 · 표시 out of 설정, each behind a picture on the bar (its settings come up under
        # it); 화각 표시 a picture of its own, on from the start (the photo's field drawn on the eye)
        self.b_fit3d = QPushButton()
        self._bar_icon(self.b_fit3d, "align", "사진 맞춤", "실제 위치에 맞춤 · 화각 · 화각 기준 · 투영 · 회전")
        self.b_show3d = QPushButton()
        self._bar_icon(self.b_show3d, "nerve", "표시", "시신경 · 외안근 · 각도 격자 · 영상 처리 적용 · 깊이 · 배율 막대 보기 · 막대 옮기기")
        self.b_fov3d = QPushButton()
        self.b_fov3d.setObjectName("toggle")
        self.b_fov3d.setCheckable(True)
        self._bar_icon(self.b_fov3d, "vfgrid", "화각 표시",
                       "켜면 안구 위에 사진의 촬영 범위(화각)가 표시됩니다 — 세로 단면에는 안구 중심에서 잰 화각(선 · 각도)")
        self.b_fov3d.toggled.connect(self.c_fov3d.setChecked)
        self.c_fov3d.toggled.connect(lambda on: (self.b_fov3d.blockSignals(True), self.b_fov3d.setChecked(on),
                                                 self.b_fov3d.blockSignals(False)))
        # 깊이·배율 막대 숨기기 — 표시(b_show3d) 메뉴 안의 체크박스로만 가능하던 것을 바로 누르는
        # 아이콘으로: 켜면 막대가 보이고, 끄면 안구 위 깊이·배율 막대가 화면에서 사라진다 (설정에 기억).
        self.b_bars3d = QPushButton()
        self.b_bars3d.setObjectName("toggle")
        self.b_bars3d.setCheckable(True)
        self.b_bars3d.setChecked(bool(self.settings.bars_shown3d))
        self._bar_icon(self.b_bars3d, "zoom", "깊이·배율 막대",
                       "안구 위에 떠 있는 깊이·배율 막대를 숨기거나 다시 보입니다 — 숨겨도 휠 확대와 "
                       "안구 열기(표시 메뉴)는 그대로 됩니다")
        self.b_bars3d.toggled.connect(self.set_bars_shown3d)
        # 0.13.46: 안구 모형 (간단히 · 자세히, 3D 소개) and 사진 (황반 · 유두 지정) out of 설정 too — the panel
        # beside the eye is gone
        self.b_model3d = QPushButton()
        self._bar_icon(self.b_model3d, "eye_out", "안구 모형")
        self.b_photo3d = QPushButton()
        self._bar_icon(self.b_photo3d, "fovea", "사진")
        top.addWidget(self.b_fit3d)
        top.addWidget(self.b_show3d)
        top.addWidget(self.b_bars3d)
        top.addWidget(self.b_pin3d)
        top.addWidget(self.b_pin_menu3d)
        top.addWidget(self.b_rd3d)
        top.addWidget(self.b_full3d)
        # 0.13.75: 안구 모형 · 사진 · 화각 표시 · 슬릿 스캔 off the bar (kept, unseen, at what they are: 화각 표시 on;
        # 설정 → 3D 보기 설정… still opens 안구 모형; Space in 크게 보기 still runs 슬릿 스캔)
        for b in (self.b_model3d, self.b_photo3d, self.b_fov3d, self.b_scan):
            b.setParent(bar)
            b.hide()
        top.addWidget(self.b_inspector)
        self.b_inspector.hide()               # (0.13.46: nothing is left beside the eye)
        view_row = QWidget()
        vr = QHBoxLayout(view_row)
        vr.setContentsMargins(0, 0, 0, 0)
        vr.setSpacing(6)
        for label, tip, fn in (("정면", "정면에서 보기", lambda: self.eye3d.front_view(animate=True)),
                               ("화면 저장…", "지금 보이는 3D 화면을 그림으로 저장", self._save_3d)):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            vr.addWidget(b, 1)
        self.eye3d.relief = self.RELIEF if self.settings.relief3d else 0.0
        self.eye3d.glass = self.settings.glass3d / 100.0
        self.eye3d.relief_on = bool(self.settings.surface3d)
        self.eye3d.relief_amount = self.settings.surface_height3d / 100.0 * self.HEIGHT_MAX
        self.s_height3d.setEnabled(self.c_surface3d.isChecked())
        self.eye3d.journeyChanged.connect(self._on_journey)
        self._where = _WhereChip(self.eye3d)
        # 깊이 막대: the depth of the cut on a bar over the eye's right edge (the 깊이 slider, where the eye is)
        # 배율 막대: the magnification, the same way. Both float over the eye, see-through, each at its own
        # place (깊이 at the right edge, 배율 at the top left). 막대 옮기기 (표시) lets them be dragged and
        # laid down / stood up by a double click (remembered). The wheel over the eye always zooms.
        self.depth_bar = DepthBar(self.s_cut, self.eye3d)
        self.zoom_bar = ZoomBar(self.s_zoom3d, self.eye3d)
        self._set_bars_movable(bool(self.settings.bars_movable3d), save=False)
        for b in (self.depth_bar, self.zoom_bar):
            b.set_shown(bool(self.settings.bars_shown3d))
        self.depth_bar.placed.connect(self._on_bar_placed)
        self.zoom_bar.placed.connect(self._on_bar_placed)

        # 들어가며 보기: from the whole eye through the cornea, the pupil and the lens to the retina
        self.b_journey = QPushButton("▶ 들어가기")
        self.b_journey.setObjectName("scan3d")
        self.b_journey.setToolTip("안구 전체에서 각막·앞방·동공·수정체·유리체를 지나 망막까지 들어갑니다 "
                                  "(다시 누르면 나옵니다 · 자세히 보기)")
        self.b_journey.clicked.connect(self._play_journey)
        journey_note = QLabel("각막 → 동공 → 수정체 → 망막")
        journey_note.setObjectName("caption")
        journey_row = QWidget()
        jr = QHBoxLayout(journey_row)
        jr.setContentsMargins(0, 0, 0, 0)
        jr.setSpacing(8)
        jr.addWidget(self.b_journey)
        jr.addWidget(journey_note, 1)
        self.s_journey = QSlider(Qt.Orientation.Horizontal)
        self.s_journey.setRange(0, 100)
        self.s_journey.setMinimumWidth(120)
        self.s_journey.setToolTip("왼쪽 끝 = 안구 전체, 오른쪽 끝 = 망막 (끌어서 원하는 곳에서 멈춰 보세요)")
        self.s_journey.valueChanged.connect(self._scrub_journey)
        # 휠로 들어가기: the anterior segment picked (this button, or a click on the cornea of the eye) —
        # then the wheel walks in from the cornea to the retina and back out, a left drag looks around
        self.b_walk = QPushButton("전안부 선택")
        self.b_walk.setObjectName("toggle")
        self.b_walk.setCheckable(True)
        self.b_walk.setToolTip("누르면 전안부가 선택됩니다 — 그동안 마우스 휠을 앞으로 돌리면 각막 → 앞방 → "
                               "동공 → 수정체 → 유리체 → 망막으로 들어가고, 뒤로 돌리면 나옵니다. 들어가는 중에는 왼쪽 "
                               "드래그로 둘러보고, 왼쪽 클릭한 곳이 가운데로 옵니다 (Esc · 다시 누르면 해제)")
        self.b_walk.toggled.connect(self._toggle_walk)
        walk_note = QLabel("휠로 들어가기 · 드래그 둘러보기")
        walk_note.setObjectName("caption")
        walk_row = QWidget()
        wr = QHBoxLayout(walk_row)
        wr.setContentsMargins(0, 0, 0, 0)
        wr.setSpacing(8)
        wr.addWidget(self.b_walk)
        wr.addWidget(walk_note, 1)
        self.eye3d.walkChanged.connect(self._on_walk)

        # 슬릿 스캔: which way the slit crosses the photo
        self._slit_buttons = {}
        for key, label, tip in (("down", "↓", "위에서 아래로 (세로 단면)"), ("up", "↑", "아래에서 위로 (세로 단면)"),
                                ("right", "→", "왼쪽에서 오른쪽으로 (가로 단면 — 좌우 화각)"),
                                ("left", "←", "오른쪽에서 왼쪽으로 (가로 단면 — 좌우 화각)"),
                                ("all", "상하좌우", "위↓ 아래↑ 왼→ 오른← 네 방향을 차례로")):
            b = segment(label, tip)
            b.clicked.connect(lambda _=False, k=key: self._on_slit_dir(k))
            self._slit_buttons[key] = b
        self.seg_slit = Segmented(list(self._slit_buttons.values()))
        self.lbl_slit = QLabel("")
        self.lbl_slit.setObjectName("caption")
        self.lbl_slit.setWordWrap(True)

        # 슬릿 스캔: the button in its card too (as the bar's)
        self.b_scan2 = QPushButton("▶ 슬릿 스캔")
        self.b_scan2.setObjectName("scan3d")
        self.b_scan2.setToolTip(self.SCAN_TIP)
        self.b_scan2.clicked.connect(self._toggle_scan)

        # 사진: the photo on the eye — its device and eye, the disc and the macula found automatically
        # (or marked here), as in the web page
        self.lbl_photo3d = QLabel("")
        self.lbl_photo3d.setObjectName("caption")
        self.lbl_photo3d.setWordWrap(True)
        self.c_device3d = QComboBox()
        for key, label in (("generic", "일반 안저카메라 (45°)"), ("reticam", "RetiCam 3100 Plus (176°)"),
                           ("apollo", "APOLLO (135° · 165°)"), ("kowa_vk2", "Kowa VK-2 (45°)"),
                           ("optos", "Optos 초광각 (200°)")):
            self.c_device3d.addItem(label, key)
        self.c_device3d.setToolTip("장비를 고르면 그 장비의 화각·투영으로 사진을 안구에 얹습니다 (사진 맞춤에서 고칠 수 있음)")
        self.c_device3d.activated.connect(lambda _: self._on_device3d(self.c_device3d.currentData()))
        self.c_eye3d = QComboBox()
        for key, label in (("auto", "자동 (유두 위치로)"), ("OD", "OD · 우안"), ("OS", "OS · 좌안")):
            self.c_eye3d.addItem(label, key)
        self.c_eye3d.setToolTip("이 사진의 눈 — 자동: 시신경 유두와 황반의 위치로 정합니다")
        self.c_eye3d.activated.connect(lambda _: self._on_eye3d(self.c_eye3d.currentData()))
        for wdg in (self.c_device3d, self.c_eye3d):     # (the rest of the row: the names are not cut short)
            wdg.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            wdg.setMinimumContentsLength(8)
            wdg.setMinimumWidth(150)
        self.c_autofind3d = Switch("황반·유두 자동으로 찾기")
        self.c_autofind3d.setToolTip("사진의 시신경 유두와 황반을 자동으로 찾아 안구의 제자리에 맞춥니다 (사진을 가져올 때 "
                                     "찾아 둔 것) — 끄면 직접 지정한 것만 씁니다")
        self.c_autofind3d.setChecked(bool(self.settings.autofind3d))
        self.c_autofind3d.toggled.connect(self._on_autofind3d)
        self.photo3d = LandmarkPhoto()
        self.photo3d.setToolTip("사진 — 유두(노란 원)와 황반(하늘색 원)")
        self.photo3d.picked.connect(self._on_photo3d_picked)
        self.lbl_found3d = QLabel("")
        self.lbl_found3d.setObjectName("caption")
        self.lbl_found3d.setTextFormat(Qt.TextFormat.RichText)
        self.b_mark_fovea = QPushButton("황반 지정")
        self.b_mark_fovea.setToolTip("자동으로 찾은 위치가 틀렸을 때: 사진에서 황반(중심와)을 눌러 정합니다")
        self.b_mark_disc = QPushButton("유두 지정")
        self.b_mark_disc.setToolTip("자동으로 찾은 위치가 틀렸을 때: 사진에서 시신경 유두를 눌러 정합니다")
        for b, what in ((self.b_mark_fovea, "fovea"), (self.b_mark_disc, "disc")):
            b.setObjectName("toggle")              # grey, blue while on (as the page's small buttons)
            b.setCheckable(True)
            b.clicked.connect(lambda on, w=what: self._set_marking3d(w if on else None))
        self.b_redetect3d = QPushButton("다시 찾기")
        self.b_redetect3d.setToolTip("직접 정한 위치를 지우고 자동으로 다시 찾습니다")
        self.b_redetect3d.clicked.connect(self._redetect3d)
        # 고치기: the three side by side, sharing the card's width (0.13.37: the caption beside them made
        # the row wider than the panel — its right end was cut off)
        fix_row = QWidget()
        fix_row.setToolTip("자동으로 찾은 위치가 틀렸을 때 고치기")
        fr = QHBoxLayout(fix_row)
        fr.setContentsMargins(0, 0, 0, 0)
        fr.setSpacing(6)
        for b in (self.b_mark_fovea, self.b_mark_disc, self.b_redetect3d):
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.setMinimumWidth(b.fontMetrics().horizontalAdvance(b.text()) + 14)
            fr.addWidget(b, 1)
        self.lbl_mark3d = QLabel("")
        self.lbl_mark3d.setObjectName("caption")
        self.lbl_mark3d.setWordWrap(True)
        self.lbl_mark3d.setStyleSheet("color: #64d2ff;")
        self.lbl_mark3d.hide()
        self._marking3d: str | None = None


        # -- the settings beside the eye: cards, in the web page's order -----------------------------
        body = QWidget()
        body.setObjectName("inspectorBody")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(12, 10, 12, 12)
        bl.setSpacing(12)

        device_row, eye_row = setting_row("장비", self.c_device3d), setting_row("눈", self.c_eye3d)
        for r in (device_row, eye_row):
            r.layout().setStretch(1, 0)
            r.layout().setStretch(2, 1)
        # 0.13.46: 설정 keeps 안구 모형 · 사진 (the macula · disc fixed by hand) · 시점 (정면 · 화면 저장);
        # 장비 · 눈 · 자동으로 찾기, 망막 입체 (0.13.93: back, under 표시), 들어가며 보기, 안구 열기 and 사진 나란히 went from the screen
        # (kept, unseen, at what they are); the small photo comes up only to point at the macula / disc
        self.photo3d.hide()

        self._unseen3d = QWidget(body)        # (the controls no longer on the screen: their state stays)
        self._unseen3d.hide()
        ul = QVBoxLayout(self._unseen3d)
        for wdg in (view_row, self.lbl_3d, device_row, eye_row, self.c_autofind3d, self.lbl_found3d, journey_row,
                    setting_row("위치", self.s_journey), walk_row, self.seg_view, setting_row("깊이", self.s_cut),
                    setting_row("공막 투명도", self.s_glass), self.c_xray3d, self.c_side3d, self.c_fov3d):
            ul.addWidget(wdg)
        # … what comes up under the bar's pictures: 슬릿 스캔 · 표시 · 사진 맞춤
        self.pop_scan3d = self._popup3d(self.b_scan, "슬릿 스캔", self.seg_slit, self.lbl_slit, self.b_scan2,
                                        on_click=False)
        self.pop_show3d = self._popup3d(self.b_show3d, "표시", self.c_nerve, self.c_muscle, self.c_grid,
                                        self.c_adj3d, self.c_barsshow3d, self.c_bars3d,
                                        self.c_surface3d, setting_row("높이", self.s_height3d), self.c_relief3d)
        self.pop_fit3d = self._popup3d(self.b_fit3d, "사진 맞춤", self.c_align3d, setting_row("화각", self.sp_fov),
                                       setting_row("화각 기준", self.c_fovtype), setting_row("투영", self.c_proj),
                                       setting_row("회전", self.sp_roll), self.b_fit_fov, b_save_map)
        self.b_scan2.clicked.connect(self.pop_scan3d.hide)
        rd_find, rd_range, rd_tear = QWidget(), QWidget(), QWidget()
        for box, buttons in ((rd_find, (self.b_rd_auto, self.b_rd_pale)),
                             (rd_range, (self.rd_tools["paint"], self.rd_tools["erase"])),
                             (rd_tear, (self.rd_tools["tear"], self.b_rd_clear))):
            bl2 = QHBoxLayout(box)
            bl2.setContentsMargins(0, 0, 0, 0)
            for b in buttons:
                bl2.addWidget(b, 1)
        self.pop_rd3d = self._popup3d(self.b_rd3d, "Retinal Detachment (추정)", self.c_rd3d, rd_find, rd_range, rd_tear,
                                      setting_row("높이", self.s_rd_height), self.b_rd_play, self.lbl_rd)
        self._sync_rd()
        self._sync_kind3d()                   # (0.13.82: the card only in Detach 3D)
        self.pop_model3d = self._popup3d(self.b_model3d, "안구 모형", self.seg_detail)
        self.pop_photo3d = self._popup3d(self.b_photo3d, "사진", self.lbl_photo3d, fix_row, self.photo3d,
                                         self.lbl_mark3d)
        bl.addStretch(1)
        self.inspector = QScrollArea()
        self.inspector.setObjectName("inspectorScroll")
        self.inspector.setWidgetResizable(True)
        self.inspector.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inspector.setFrameShape(QFrame.Shape.NoFrame)
        self.inspector.setWidget(body)
        self._inspector_fit = FitScrollWidth(self.inspector, 320)   # (wider when what is in it needs it)
        self.inspector.hide()                 # (0.13.46: everything moved under the bar's pictures)
        self._inspector_wheel = motion.SmoothWheel(self.inspector, step=72.0)

        self.scan_photo = ScanPhotoView()
        self.scan_photo.hide()
        self.split3d = QSplitter(Qt.Orientation.Horizontal)
        self.split3d.setChildrenCollapsible(False)
        self.split3d.addWidget(self.eye3d)
        self.split3d.addWidget(self.scan_photo)
        self.split3d.setStyleSheet("QSplitter::handle { background: #000; }")
        self._show = SlitScanShow(self.eye3d, self.scan_photo, self)
        self._show.finished.connect(self._on_scan_finished)
        self._show.stopped.connect(self._on_scan_stopped)
        self._show.passChanged.connect(self._where.say)
        self._on_slit_dir(self.settings.slit_dir3d if self.settings.slit_dir3d in self._slit_buttons else "down",
                          save=False)
        self._tween = ViewTween(self.eye3d, self)
        self._full3d: QWidget | None = None
        self._explain = None                  # 진료실 설명 모드 (explain_mode.py)
        self._explain_from = ""               # the view it was opened from
        self._set_3d_detail(self.settings.view3d_detail, save=False)
        self._wheel_texts()
        self.c_fov3d.setChecked(True)         # 화각 표시: on from the start (0.13.46 — the bar's picture)
        lay.addWidget(bar)
        self._lay3d = lay
        lay.addWidget(self.split3d, 1)
        outer.addWidget(main, 1)
        outer.addWidget(self.inspector)
        return w

    ZOOM3D = (0.3, 16.0)    # the ends of the 확대 바 (magnification relative to the start view)

    def _on_zoom3d(self, m: float) -> None:
        """The magnification next to the 확대 바, and the bar's handle where the view is."""
        self.lbl_zoom3d.setText(f"배율 ×{m:.1f}")
        self.s_zoom3d.blockSignals(True)
        self.s_zoom3d.setValue(round(100 * math.log2(max(m, 1e-3))))
        self.s_zoom3d.blockSignals(False)
        self.zoom_bar.update()

    def _on_bar_placed(self) -> None:
        """깊이 막대 · 배율 막대 moved, laid down or stood up: remembered."""
        s = self.settings
        state = (self.depth_bar.state(), self.zoom_bar.state())
        if state != (s.depth_bar3d, s.zoom_bar3d):
            s.depth_bar3d, s.zoom_bar3d = state
            s.save()

    def _on_depth_wheel(self, steps: float) -> None:
        """The wheel over the eye (outside): the depth of the cut — forward cuts deeper, back closes."""
        if not self.s_cut.isEnabled():
            return
        self._depth_wheel -= steps * 4.0
        n = int(self._depth_wheel)
        if n == 0:
            return
        self._depth_wheel -= n
        v = max(self.s_cut.minimum(), min(self.s_cut.maximum(), self.s_cut.value() + n))
        if v == self.s_cut.value():
            self._depth_wheel = 0.0
        self.s_cut.setValue(v)
        lo, hi = self.s_cut.minimum(), self.s_cut.maximum()
        if self.r_in.isChecked():
            self._where.say("깊이 — 동공 쪽" if v >= hi else f"깊이 {round(100 * (hi - v) / (hi - lo))}% (망막 쪽으로)",
                            hold=1.0)
            return
        self._where.say("깊이 — 닫힌 안구" if v >= hi else f"깊이 {round(100 * (hi - v) / (hi - lo))}%", hold=1.0)

    def set_bars_shown3d(self, on: bool) -> None:
        """막대 보기 (표시 · 0.13.53): the 깊이 · 배율 막대 over the eye, or none; remembered."""
        on = bool(on)
        for b in (self.depth_bar, self.zoom_bar):
            b.set_shown(on)
        self.pair3d.set_bars_shown(on)           # (여러 장 3D's too)
        if self.c_barsshow3d.isChecked() != on:
            self.c_barsshow3d.blockSignals(True)
            self.c_barsshow3d.setChecked(on)
            self.c_barsshow3d.blockSignals(False)
        # 3D 바의 깊이·배율 막대 아이콘(b_bars3d)도 같은 값으로 — 어느 쪽에서 바꿔도 함께 맞춘다
        bars_btn = getattr(self, "b_bars3d", None)
        if bars_btn is not None and bars_btn.isChecked() != on:
            bars_btn.blockSignals(True)
            bars_btn.setChecked(on)
            bars_btn.blockSignals(False)
        self.c_bars3d.setEnabled(on)
        if self.settings.bars_shown3d != on:
            self.settings.bars_shown3d = on
            self.settings.save()

    def _set_bars_movable(self, on: bool, save: bool = True) -> None:
        """막대 옮기기 (표시): off — 깊이 막대 · 배율 막대 stay at their own places; on — they are dragged over
        the eye and laid down / stood up by a double click, where they were left last."""
        s = self.settings
        for bar, state in ((self.depth_bar, s.depth_bar3d), (self.zoom_bar, s.zoom_bar3d)):
            bar.set_movable(on)
            bar.set_state(state if on else "")
        if save and s.bars_movable3d != bool(on):
            s.bars_movable3d = bool(on)
            s.save()

    def _wheel_texts(self) -> None:
        """The wheel over the eye zooms (0.13.17: always — the depth of the cut is the 깊이 막대's, walking in
        is ▶ 들어가기 · 전안부 선택). 0.13.61: no balloon, no What's This and no 조작 card — how to handle the
        eye is in the 사용설명."""
        self.eye3d.wheel_mode, self.eye3d.pick_walk = "zoom", False
        self.eye3d.setToolTip("")
        self.eye3d.setWhatsThis("")

    def _open_3d_settings(self) -> None:
        """설정 → 3D 보기 설정…: the 3D tab with 안구 모형 open under the bar's pictures."""
        self._go("3d")
        QApplication.processEvents()
        self._show_popup3d(self.b_fit3d, self.pop_model3d)       # (0.13.75: its own picture is off the bar)

    def _sync_view_buttons(self) -> None:
        """The 앞쪽 절개 / 세로 단면 segments show what the (hidden) selector holds."""
        b = self._view_buttons.get(self.c_view3d.currentData())
        if b is not None and not b.isChecked():
            b.setChecked(True)

    def _on_glass(self, v: int) -> None:
        self.settings.glass3d = int(v)
        self.eye3d.glass = v / 100.0
        self.eye3d.update()

    def _reset_toolbars(self) -> None:
        self.move_cmdbar("left")
        self.addToolBar(Qt.ToolBarArea.BottomToolBarArea, self.tb_proc)
        self.tb_proc.setVisible(True)

    # where the command toolbar can be (Settings.cmdbar_area)
    CMDBAR_AREAS = {"left": Qt.ToolBarArea.LeftToolBarArea, "right": Qt.ToolBarArea.RightToolBarArea,
                    "top": Qt.ToolBarArea.TopToolBarArea}

    CMDBAR_PLACES = (("left", "왼쪽에"), ("right", "오른쪽에"), ("top", "화면 위쪽에"), ("under", "큰 사진 아래에"))

    def move_cmdbar(self, where: str) -> None:
        """The command toolbar on the left (as the VK-2), on the right, along the top — or "under":
        in a row under the large photos, over the photo list (there it is not dragged: its right-click
        menu moves it)."""
        tb, lay = self.tb_cmd, self._centre_lay
        if where == "under":
            if not self._cmdbar_under:
                self.removeToolBar(tb)
                tb.setMovable(False)
                tb.setOrientation(Qt.Orientation.Horizontal)
                lay.insertWidget(lay.indexOf(self.strip_w), tb)
                self._cmdbar_under = True
        else:
            area = self.CMDBAR_AREAS.get(where)
            if area is None:
                return
            if self._cmdbar_under:
                lay.removeWidget(tb)
                tb.setMovable(True)
                self._cmdbar_under = False
            self.addToolBar(area, tb)
        tb.setVisible(True)
        tb.setToolTip("명령 툴바 — 오른쪽 클릭: 위치 고르기 (왼쪽 · 오른쪽 · 화면 위쪽 · 큰 사진 아래)" if self._cmdbar_under else
                      "명령 툴바 — 맨 위의 점 손잡이를 끌어 오른쪽이나 화면 위쪽으로 옮깁니다 "
                      "(오른쪽 클릭: 위치 고르기 — 큰 사진 아래에도)")
        self._remember_cmdbar()

    def cmdbar_where(self) -> str:
        """Where the command toolbar is: "left", "right", "top" or "under" (the large photos)."""
        if self._cmdbar_under:
            return "under"
        area = self.toolBarArea(self.tb_cmd)
        return next((k for k, a in self.CMDBAR_AREAS.items() if a == area), "left")

    def _remember_cmdbar(self) -> None:
        where = self.cmdbar_where()
        if self.settings.cmdbar_area != where:
            self.settings.cmdbar_area = where
            try:
                self.settings.save()
            except OSError:
                pass

    def _cmdbar_menu(self, pos) -> None:
        """Right click on the command toolbar: where it goes."""
        menu = QMenu(self)
        here = self.cmdbar_where()
        for where, label in self.CMDBAR_PLACES:
            a = menu.addAction(f"명령 툴바 {label}", lambda w=where: self.move_cmdbar(w))
            a.setCheckable(True)
            a.setChecked(where == here)
        menu.exec(self.tb_cmd.mapToGlobal(pos))

    def _show_help(self) -> None:
        QMessageBox.information(self, "마우스·단축키", keys(
            "<b>사진 보기</b><br>"
            "마우스 확대·축소는 휠로만: 커서 위치를 중심으로 (Mac 트랙패드는 두 손가락 벌리기·오므리기)<br>"
            "왼쪽 드래그: 사진 이동 (길이·각도 같은 도구를 쓰는 중에는 가운데 버튼 드래그)<br>"
            "+/−: 확대·축소 · 0: 화면 맞춤 · 1: 100%<br>"
            "확대하면 오른쪽 위 미니맵에 전체 사진과 보이는 곳이 나옵니다 — 눌러서 이동<br>"
            "화면 맞춤 ▾: 100 · 200 · 400 · 800% · 회전 ▾ — 보고 있는 화면에서 (Simple · Multi: 고른 칸, Detail: 큰 사진, "
            "3D: 화면 맞춤 = 처음 보기) · 길이 · 각도 같은 측정은 Detail의 큰 사진(원본 크기)에서<br>"
            "더블클릭: Simple의 큰 사진은 Detail에서 크게 (아래 사진 목록의 더블클릭은 클릭 한 번과 같음), "
            "그 밖의 화면(Detail의 큰 사진 · Multi · 16장 보기 · 3D)에서는 Simple로 · "
            "돋보기: 사진 전체가 보일 때 왼쪽 버튼을 누르고 있는 동안<br>"
            "오른쪽 클릭: 메뉴 (시신경유두 · 황반 위치 지정, 돋보기 배율 · 크기)<br><br>"
            "<b>3D 안구</b><br>"
            "위 막대: 외부 / 내부 · 자동 회전 · 사진 맞춤 · 표시 · 깊이·배율 막대 · 병변 핀 · 망막박리 · 크게 보기 "
            "(안구 모형 간단히 / 자세히: 설정 메뉴 → 3D 보기 설정…)<br>"
            "<b>깊이 막대 · 배율 막대</b> (3D 화면 위, 반투명): 핸들을 끌거나 막대 위에서 휠 · 제자리에 고정 "
            "(설정 → 표시 → <b>막대 옮기기</b>를 켜면 끌어 옮기기 · 더블클릭으로 가로 ↔ 세로) — 깊이: 닫힘 쪽이 닫힌 안구 "
            "(세로 단면은 맨 아래가 정확히 반)<br>"
            "마우스 휠 — 언제나 <b>확대</b>(커서 쪽으로) · 자르는 깊이는 깊이 막대 · 확대는 배율 막대, 오른쪽 드래그, +/− 로도<br>"
            "표시 → <b>망막 입체</b>: 표면 높낮이 · 높이 · 입체 조명<br>설정 — <b>시점</b>: 정면 · 처음 시점 · 화면 저장 / "
            "<b>들어가며 보기</b>: ▶ 들어가기 · 위치 · 전안부 선택 / <b>안구 열기</b>: 앞쪽 절개 · 세로 단면, 깊이, 공막 투명도, "
            "망막 투시 / <b>슬릿 스캔</b>: 방향 ↓ ↑ → ← · 상하좌우 / <b>효과</b>: 자동 회전 · 화각 표시 · 사진 나란히 / "
            "<b>표시</b>: 시신경 · 외안근 · 각도 격자 · 막대 옮기기 / <b>사진 맞춤</b>: 실제 위치에 맞춤 · 화각 · "
            "투영 · 회전<br>"
            "사진 맞춤 → 실제 위치에 맞춤: 사진의 황반을 안구 뒤쪽 한가운데(후극)에, 시신경 유두를 코쪽 제자리에 "
            "오도록 얹습니다 — 잘못 찾았으면 2D 사진에서 오른쪽 클릭으로 황반·유두를 직접 지정<br>"
            "공막 투명도: 공막이 유리처럼 비쳐 보이고, 사진이 있는 망막은 진하게 그대로 남습니다 "
            "(0 = 흰 공막) — 안구를 돌리면 망막이 안구 속 어디에 있는지 보입니다<br>"
            "크게 보기: 화면 전체 (Space: 슬릿 스캔 · Esc: 돌아가기)<br>"
            "드래그: 회전 (돌리다 놓으면 관성으로 더 돕니다) · 휠: 커서가 가리키는 곳으로 확대 · "
            "가운데 버튼 또는 Shift+드래그: 이동<br>"
            "+/−: 확대·축소 · 오른쪽 클릭 · 0: 처음 보기 (핀 위의 오른쪽 클릭은 그 핀의 메뉴) · 더블클릭: Simple로<br>"
            "망막 입체: 표면 높낮이 — 혈관은 솟고 유두 함몰·황반 오목은 파여 보임, 입체 조명 — 그 높낮이에 비스듬한 빛 · "
            "자동 회전: 손을 떼고 있으면 천천히 돕니다<br>"
            "들어가며 보기 · 내부: 안구 전체에서 각막 → 앞방 → 동공 → 수정체 → 유리체 → 망막까지 끊김 없이 들어갑니다 "
            "(위치 막대로 원하는 곳에서 멈춤)<br>"
            "휠로 들어가기: 설정 → 들어가며 보기 → [전안부 선택]을 누른 동안 "
            "휠 앞으로: 각막 → 앞방 → 동공 → 수정체 → 유리체 → 망막, "
            "뒤로: 나오기 (망막에서는 휠이 커서 쪽으로 더 가까이) · 들어가는 중 왼쪽 드래그: 둘러보기, 왼쪽 클릭: 그곳을 가운데로 · "
            "Esc 또는 [전안부 선택]을 다시 누르면 해제<br>"
            "보기 → 부드러운 움직임: 끄면 확대·회전·전환이 바로 바뀝니다 (원격 접속 등 느린 화면)<br><br>"
            "<b>단축키</b><br>"
            "← / → 또는 PageUp / PageDown: 이전 / 다음 사진 · Ctrl+1: Simple · Ctrl+2: Multi (16장) · Ctrl+3: 3D · "
            "Ctrl+5: Detail · Ctrl+0: 환자 목록 · Ctrl+L: 워크리스트<br>"
            "Ctrl+Z: 처리 · 병변 핀 되돌리기 · Delete: 마지막 측정 (병변 핀: 마지막 핀) 지우기 · Ctrl+C: 화면 복사<br>"
            "사진 목록 — Shift+클릭: 사이의 사진 모두 고르기 · Ctrl+A: 이 날짜 모두 고르기 · Delete: 고른 사진 삭제 (휴지통) · "
            "날짜 책갈피 오른쪽 클릭: 그 날짜 전체를 내보내기 · 전송 · 옮기기 · 삭제<br>"
            "R: Red-free · A: 자동대비 · S: 선명 · N: 네거티브 · O: 원본 (Ctrl+Z로 되살림) — 글자를 쓰는 칸에서는 "
            "글자가 그대로 써집니다<br>"
            "Ctrl+F: 환자 검색 · Ctrl+P: 인쇄 · Ctrl+T: 아래 사진 목록 내리기 / 올리기 (▾: 마우스를 올리면 보이기)<br>"
            "F11: 화면 전체 ↔ 창 (프로그램은 화면 전체로 켜집니다 — 메뉴 줄 오른쪽 끝의 — 최소화 · ❐ 창으로 · ✕ 종료, "
            "설정 → 일반 → 켤 때 창)<br>"
            "메뉴 줄의 빈 곳 더블클릭: 창 제목 줄처럼 — 화면 전체 · 최대화 ↔ 작은 창<br><br>"
            "<b>환자 목록 (따로 뜨는 창, 처음에 나옴)</b><br>"
            "검색 조건: 환자 ID · 이름 · 생년월일 · 검사일(전체 · 오늘 · 최근 7일 · 기간) · 열 제목을 누르면 정렬<br>"
            "환자를 한 번 누르면 아래에 검사 목록, 오른쪽에 환자 정보 · 두 번 누르거나 Enter: 사진 보기 "
            "(설정 → 일반 → 환자를 열면: 16장 보기 · 또는 Simple — 최신 OD | OS 두 장) · Esc: 닫기<br>"
            "다시 열기: 명령 툴바의 [환자 목록] · 보기 → 환자 목록 · Ctrl+0 · 환자 검색(Ctrl+F)<br><br>"
            "<b>명령 툴바 (왼쪽)</b><br>"
            "환자 목록 · 이전 · 다음 · [Simple] · [Multi] · [Detail] (켜진 것이 지금 보기) · 화면 맞춤 · 도구 · [3D] · "
            "[Montage] · [Glaucoma] (▾ 스테레오 보기 · 시간별 비교) · 인쇄 · 설정 · 종료<br>"
            "맨 위의 점 손잡이를 끌면 오른쪽이나 화면 위쪽으로 옮겨집니다 (툴바를 오른쪽 클릭: 위치 고르기, 다음에도 그 자리)<br>"
            "<b>16장 보기</b> (환자를 열면 처음 나오는 화면, VK-2 방식): 이 환자의 사진 16장을 한 화면에 — "
            "클릭: 고르기(번호) · 다시 클릭: 빼기 · 휠 · ◀ ▶: 다음 / 이전 16장<br>"
            "<b>Multi</b>: 16장 보기에서 고른 사진만 한 화면에 (1장 · 2장 · 4칸 · 6칸 … 고른 장수에 맞게) — "
            "<b>다시 누르면 16장 보기로</b> (고른 번호는 그대로, 아래 [선택 해제]로 지움). 칸을 누르면 그 사진만 보정 "
            "(밝기·대비·감마·Red-free·선명하게 …)<br>"
            "<b>Simple</b>: 누를 때마다 최신 OD | OS 두 장 — OD 왼쪽 · OS 오른쪽. 사진 목록을 클릭하면 더하고(번호) "
            "다시 클릭하면 뺍니다 (모두 빼면 모든 사진, 화면 분할로 장수 고르기)<br>"
            "Simple · Multi의 칸 좌우 끝 ◀ ▶ (칸을 누른 뒤 ← →): 그 칸에 같은 눈의 이전 / 다음 사진<br>"
            "<b>Detail</b> (Simple의 큰 사진을 더블클릭): 큰 사진 + 오른쪽에 황반과 시신경 유두 확대 (큰 사진 위 점선 틀이 그 자리). "
            "사진 좌우 끝의 ◀ ▶ 또는 ← → 키: 이전 / 다음 사진 · 사진 목록의 다른 사진을 클릭하면 Simple에서 두 장을 함께 "
            "(더 클릭하면 여러 장 고르기)<br>"
            "칸 제목을 누르거나 칸을 더블클릭하면 큰 사진을 그 쪽으로 확대 · 큰 사진 전체로: 0 · "
            "잘못 찾았으면 큰 사진에서 오른쪽 클릭 → 황반 / 시신경 유두로 지정<br>"
            "<b>3D</b>: 보고 있는 사진을 3D 안구로 — Simple에 두 장이면 두 장 모두, 여러 장 골라 두었으면 한 장 / 모두를 물어봄(9장까지) · "
            "한 번 더 누르면 보던 화면으로 · 여러 장 3D: 안구마다 오른쪽 깊이 막대 · 3D에서 사진 목록의 사진을 클릭하면 그 사진도 3D로(다시 클릭: 빼기), 더블클릭하면 Simple로<br>"
            "<b>질환 샘플</b> (Ctrl+D): 보고 있는 사진과 질환별 샘플 사진을 나란히 — 질환 추가 · 샘플 등록(파일 · 보고 있는 사진) · "
            "설명 · 함께 확대 · 이동<br><br>"
            "<b>사진 목록 (화면 아래)</b><br>"
            "위 줄 OD · 아래 줄 OS (줄마다 최신 사진부터) — 눈은 줄 왼쪽에 한 번만 표시하고, 사진 위에는 날짜만 씁니다<br>"
            "보기 → 사진 목록 표시: 날짜 · 종류(컬러 · 몽타주 …) · 눈별로 두 줄 (끄면 한 줄) · 미상 사진은 눈 고르기 → 미상<br><br>"
            "<b>두 사진 고르기 · 스테레오 보기</b><br>"
            "사진 목록에서 같은 눈의 사진 두 장을 차례로 클릭해 고르고 (몽타주처럼) → [Glaucoma] (스테레오 보기 · 경과 비교) · "
            "[Glaucoma] ▾ 스테레오 보기<br>"
            "스테레오 보기 → 보험 청구용 [청구용 한 장]: 두 사진의 시신경 유두만 확대해 흰 종이 한 장으로 "
            "(전의 디스크 2장 — OD 왼쪽 · OS 오른쪽)<br><br>"
            "<b>여러 컴퓨터에서 함께 쓰기</b><br>"
            "설정 → 공유: 서버(이 컴퓨터의 자료를 함께 쓰기) · 서버에 연결(다른 컴퓨터의 자료 보기) · "
            "웹 브라우저로 http://서버주소:8765<br><br>"
            "<b>사진 가져오기</b><br>"
            f"자동입니다. 레티캠 등 장비 폴더와 가져오기 폴더 [{self.settings.inbox}]를 감시해 "
            "새 사진의 환자 ID·이름을 읽고 환자별로 정리합니다. 폴더는 설정에서 바꾸거나 더할 수 있습니다."
            + ("<br><br><b>맥</b><br>⌘ = Ctrl · 트랙패드: 두 손가락 스크롤 또는 벌리기/오므리기로 확대·축소, "
               "두 손가락 클릭 = 오른쪽 클릭 · PageUp/PageDown = fn+↑/fn+↓ · 지우기 = delete(⌫)"
               if IS_MAC else "")))

    # =====================================================================
    # startup / watching
    # =====================================================================
    def _startup(self) -> None:
        # Automatic import: the inbox + the capture software's folders. Drive
        # probing can block on a disconnected network drive -> worker thread.
        import threading
        if self._closing:                       # closed before the first 200 ms were over
            return
        self._apply_share()
        self.bridge.checked.connect(self._on_checked)
        self.bridge.newer.connect(self._on_newer)
        if not self.remote:                     # (a computer of a server: the server looks after its disks)
            self.run_check()
            self._check_timer.start(selfcheck.EVERY_MS)
        if self.settings.check_updates and not os.getenv("FUNDUSVIEW_NO_UPDATE_CHECK"):
            threading.Thread(target=lambda: self.bridge.newer.emit(updates.newer(__version__)),
                             name="fundus-updates", daemon=True).start()
        if self.remote:                         # the server watches the cameras' folders
            if self.settings.last_patient and self._patient_ref is None:
                self._restore_last_patient()
            self.started = True
            return
        auto = self.settings.auto_detect
        threading.Thread(target=lambda: self.bridge.detected.emit(autosetup.detect() if auto else []),
                         name="fundus-autosetup", daemon=True).start()
        if self.settings.last_patient and self._patient_ref is None:   # (not when one was picked already)
            self._restore_last_patient()

    def _restore_last_patient(self) -> None:
        """The patient of the last session, behind the patient list — on the view a patient opens on
        (Simple: its newest OD | OS), so that closing the list without picking shows that first."""
        self._select_patient_id(self.settings.last_patient)
        if self._patient_ref is not None and self._images():
            self._show_opening()

    def _on_detected(self, found) -> None:
        self.started = True                     # start-up is through: nothing of it changes the status line later
        if self._closing:                       # the answer came after the window (and the database) closed
            return
        added = autosetup.apply(self.settings, found)
        if added:
            try:
                self.settings.save()
            except OSError:
                pass
            names = ", ".join(f.path for f in added)
            self.lbl_status.setText(f"자동으로 감시 폴더 추가: {names}")
            self.db.log("info", f"감시 폴더 자동 추가: {names}")
        if self.settings.watch_folders and self.settings.watch_on_startup:
            if self.act_watch.isChecked():
                self._toggle_watch(True)   # restart with the new folders
            else:
                self.act_watch.setChecked(True)
        if not added:
            from .. import photobackup
            due = photobackup.reminder(self.settings)   # (an empty library has nothing to lose yet)
            if due and self.db.count_patients():
                self.lbl_status.setText(due)

    # -- sharing (설정 → 공유, share.py) -----------------------------------------------------------
    def _apply_share(self) -> None:
        """Start / stop answering the other computers (server), or show where this one is connected."""
        if self.share_server is not None:
            self.share_server.stop()
            self.share_server = None
        if self.remote:
            self.act_watch.setEnabled(False)
            self.lbl_watch.setText(f"● 서버 연결: {self.db.host}")
            self.lbl_watch.setToolTip(f"{self.db.url} 의 자료를 보고 있습니다 (설정 → 공유)\n"
                                      "사진 자동 가져오기는 서버 컴퓨터가 합니다")
            self.lbl_watch.setStyleSheet(f"color:{theme.GREEN}; font-weight:600")
            import threading
            threading.Thread(target=self.db.prune_cache, name="fundus-cache", daemon=True).start()
            self._share_timer.start(3000)
            return
        self.lbl_share.hide()
        if self.settings.share_mode != share.MODE_SERVER:
            return
        fresh = not self.settings.share_key or not self.settings.share_id
        if not self.settings.share_key:
            self.settings.share_key = share.new_key()
        try:
            self.share_server = share.ShareServer(self.db, self.settings, self.service.importer,
                                                  on_change=self.bridge.shared.emit)
            # the web page's 설정 and 감시 폴더 지금 검사 (webtools.admin) — done here, on this window's thread
            self.share_server.hooks.update(settings=self.bridge.web_settings.emit, scan=self._scan_now,
                                           lens=self.bridge.web_lens.emit)
            self.share_server.start()
        except OSError as e:
            self.share_server = None
            self.lbl_status.setText(f"공유를 시작하지 못했습니다 (포트 {self.settings.share_port}): {e}")
            return
        if fresh:                         # the password and the server's number, made just now: kept
            self.settings.save()
        self.lbl_share.setText(f"● 공유 중 {self.share_server.address}")
        found = (f"\n다른 컴퓨터의 [서버 찾기]에는 「{self.share_server.name}」으로 나옵니다"
                 if self.share_server.discovery_port else
                 "\n[서버 찾기]에 답하지 못합니다 (UDP 포트 8766을 다른 프로그램이 쓰는 중) — 주소를 직접 입력하세요")
        self.lbl_share.setToolTip("다른 컴퓨터의 뷰어(설정 → 공유 → 서버에 연결)나 웹 브라우저에서\n"
                                  f"{self.share_server.address} 로 접속합니다 · 접속 암호: {self.settings.share_key}"
                                  + found)
        self.lbl_share.show()

    def _poll_share(self) -> None:
        """Connected to a server: has anything changed there? Asked on a worker thread."""
        if self._closing or self._share_busy:
            return
        self._share_busy = True

        def ask():
            try:
                was = self.db.online
                changed = self.db.changed()
                if not self.db.online:
                    self._share_misses += 1
                    # every few misses: is the server on the network at another address (서버 찾기)?
                    if self._share_misses % 3 == 1 and self.db.relocate():
                        changed = self.db.changed()
                if self.db.online:
                    self._share_misses = 0
                if changed or (self.db.online and not was):
                    self.bridge.shared.emit()
                elif not self.db.online:
                    self.bridge.status.emit(f"서버({self.db.host})에 연결할 수 없습니다 — 다시 연결하는 중")
            except RuntimeError:               # the window is gone
                pass
            finally:
                self._share_busy = False
        import threading
        threading.Thread(target=ask, name="fundus-share-poll", daemon=True).start()

    def _on_server_moved(self, url: str) -> None:
        """The server answered at another address (the router gave it a new one): kept for the next start."""
        if self._closing or not self.remote:
            return
        self.settings.server_url, self.settings.server_id = url, self.db.server_id
        self.settings.save()
        self.lbl_watch.setText(f"● 서버 연결: {self.db.host}")
        self.lbl_watch.setToolTip(f"{self.db.url} 의 자료를 보고 있습니다 (설정 → 공유)\n"
                                  "사진 자동 가져오기는 서버 컴퓨터가 합니다")
        self.lbl_status.setText(f"서버 주소가 바뀌어 {self.db.host} 로 다시 연결했습니다")

    def _photo_sig(self):
        # dict(row) reads metadata without resolving RemoteRow's lazy photo paths.
        patient = (self.db.get_patient(self._patient_ref)
                   if self._patient_ref not in (None, UNASSIGNED) else None)
        return (self._patient_ref, tuple(sorted(dict(patient).items())) if patient is not None else None,
                tuple(tuple(sorted(dict(r).items())) for r in self._images()))

    def _on_shared_change(self) -> None:
        """Another computer changed the library: the patient list, and the open patient's photos
        when they are no longer the ones listed."""
        if self._closing:
            return
        self.refresh_patients()
        if self._patient_ref is not None and self._photo_sig() != self._share_sig:
            pair_ids = list(self.pair3d.image_ids) if self._tab() == "3d2" else []
            compare_id = self.compare["id"] if self.compare is not None else None
            self.compare = None
            self.pair3d.clear()
            self._fovea_tried.clear()
            self._preloader.invalidate()
            self._cache.clear()
            self._small.clear()
            self._proc_cache.clear()
            self._prepared_cache.clear()          # (a photo's number may be another photo's now)
            self._pin_undo.clear()
            # Rebuild the current row, placement and close-ups from the server's metadata;
            # an old queued preload must not put previous pixels back after invalidation.
            self._set_patient(self._patient_ref)
            candidate = self.db.get_image(compare_id) if compare_id is not None else None
            owner = None if self._patient_ref == UNASSIGNED else self._patient_ref
            if candidate is not None and self._patient_ref is not None and candidate["patient_ref"] == owner:
                self.compare = candidate
            self._mark_pair()
            self._refill_multis()
            if pair_ids:
                valid = {r["id"] for r in self._images()}
                if all(i in valid for i in pair_ids):
                    self._open_pair3d(pair_ids)
            self._share_sig = self._photo_sig()

    def _toggle_watch(self, on: bool) -> None:
        if on:
            errors = self.service.start_watching()
            folders = [f.path for f in self.settings.watch_folders if f.enabled]
            self.lbl_watch.setText(f"● 자동 가져오기 ({len(folders)}개 폴더)")
            self.lbl_watch.setToolTip("감시 중인 폴더:\n" + "\n".join(folders))
            self.lbl_watch.setStyleSheet(f"color:{theme.GREEN}; font-weight:600")
            if errors:
                QMessageBox.warning(self, "폴더 감시", "\n".join(errors))
        else:
            self.service.stop_watching()
            self.lbl_watch.setText("자동 가져오기 꺼짐")
            self.lbl_watch.setToolTip("파일 > 폴더 감시 로 다시 켭니다")
            self.lbl_watch.setStyleSheet(f"color:{theme.TEXT3}")

    def _scan_now(self) -> None:
        import threading
        threading.Thread(target=lambda: self.bridge.status.emit(
            f"검사 완료 — 새 파일 {self.service.scan_all(full=True)}개"), daemon=True).start()

    def _import_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self._dialog_parent(), "가져올 사진 파일", "", "영상 (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.dcm);;모든 파일 (*)")
        if files:
            self.review_import(files)

    def _import_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self._dialog_parent(), "가져올 폴더")
        if d:
            self.review_import([d])

    def review_import(self, paths: list[str]) -> int:
        """Photos picked by hand (사진 가져오기, 폴더 가져오기, drag & drop): the patient data
        read from them is shown first (확인 창) — the user confirms it, corrects it, or names
        the patient of photos that do not say — and then they are imported. Returns the
        number of photos queued (0: cancelled, or nothing to import)."""
        from .import_dialog import ImportReviewDialog

        dlg = ImportReviewDialog(self.service, self.db, paths, self._dialog_parent(), current_ref=self._patient_ref)
        if dlg.exec() != ImportReviewDialog.DialogCode.Accepted:
            return 0
        n = self.service.import_items(dlg.result_items())
        self.lbl_status.setText(f"{n}개 파일 가져오기 대기" if n else "새로 가져올 사진이 없습니다")
        return n

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            # after the drop has returned: the file manager must not wait for the dialog
            QTimer.singleShot(0, lambda: self.review_import(paths))

    def open_calibration(self) -> None:
        """설정 → 카메라 각도 보정: the lens curve of the wide-field camera from the photos (calibrate.py)."""
        from .calibrate_dialog import CalibrationDialog

        self._calibration_dlg = dlg = CalibrationDialog(self.db, self.settings, self, on_applied=self._lens_changed)
        dlg.exec()

    def _lens_changed(self) -> None:
        """Another lens curve: the photo on screen, its measurements and the 3D eye follow."""
        if self.current is not None:
            self._show_image(self.current["id"])

    def _open_settings(self, tab: str = "") -> None:
        dlg = SettingsDialog(self.settings, self)
        tabs = dlg.findChild(QTabWidget)
        for i in range(tabs.count() if tabs is not None and tab else 0):
            if tabs.tabText(i) == tab:
                tabs.setCurrentIndex(i)
        if dlg.exec():
            old = webtools.settings_snapshot(self.settings)
            old["view"] = self._grid_mode()
            dlg.apply()
            self._settings_applied(old, redetect=dlg.redetect)

    def _settings_applied(self, old: dict, redetect: bool = False) -> None:
        """After 설정 changed — in the window's dialog, or on a web page (``old``: what they were,
        webtools.settings_snapshot): apply what can be at once, save, and say what needs a restart."""
        old_lib, old_inbox, old_share, before = old["lib"], old["inbox"], old["share"], old["watch"]
        old_view = old.get("view", self._grid_mode())
        configure_reading(self.settings)          # (날짜 순서 · 정보 파일 키 이름: from the next photo)
        self.emr.apply()                          # (EMR 연동: 로컬 주소 · 환자 파일 폴더 · 화면 읽기)
        self._apply_buttons()
        self._set_3d_detail(self.settings.view3d_detail, save=False)
        self._fill_disc3d()                       # (유두 모양 한 장 추정: Detail's 유두 3D too)
        self._set_spots(self.settings.detail_spots)      # (병변 자동 판정: Detail's third pane there or gone)
        self.act_thumb_date.setChecked(bool(self.settings.thumb_date))   # 사진 목록: 날짜 · 종류
        self.act_thumb_kind.setChecked(bool(self.settings.thumb_kind))
        if self._grid_mode() != old_view and self.current is not None:
            self._set_default_picks(self.patient_list.current_exam())   # the other way at once:
            self._show_opening()                                        # Simple (OD | OS) / 16장 보기
        autosetup.remember_removed(self.settings, before)
        if redetect:
            autosetup.apply(self.settings, autosetup.detect(), force=True)   # (the button: asked by hand)
        try:   # a new 가져오기 폴더 is watched at once, the old one no longer
            inbox = autosetup.change_inbox(self.settings, old_inbox)
        except OSError as e:
            inbox = None
            self._settings_note("가져오기 폴더", f"가져오기 폴더를 만들 수 없습니다: {e}", old, warn=True)
        self.settings.save()
        if str(self.settings.library) != old_lib:
            self._settings_note("설정", "라이브러리 폴더 변경은 프로그램을 다시 시작하면 적용됩니다.", old)
        new_share = (self.settings.share_mode, self.settings.share_port, self.settings.share_key,
                     self.settings.server_url)
        if new_share != old_share:
            if old.get("web"):
                # (from a web page: not the server answering it pulled away under it — at the next start)
                self._settings_note("공유", "서버 연결 설정은 프로그램을 다시 시작하면 적용됩니다.", old)
            elif self.remote or self.settings.share_mode == share.MODE_CLIENT:
                self._offer_restart()     # the library is chosen at the start: the program starts again
            else:
                self._apply_share()       # sharing this computer's library: on / off at once
        if self.remote:
            return
        if self.settings.watch_folders:   # importing is automatic: (re)start watching
            if self.act_watch.isChecked():
                self._toggle_watch(True)
            else:
                self.act_watch.setChecked(True)
        if inbox is not None:             # after the restart, whose "폴더 감시 중" would hide it
            self.lbl_status.setText(f"가져오기 폴더: {inbox.path} — 넣은 사진을 바로 가져옵니다")
            self.db.log("info", f"가져오기 폴더 변경: {old_inbox} → {inbox.path}")

    def _offer_restart(self) -> None:
        """설정 → 공유 changed the server this viewer is connected to (or connects it, or ends it): the
        library is chosen when the program starts, so it starts again by itself — when the user says so."""
        if QMessageBox.question(self, "공유", "다시 시작해야 적용됩니다. 지금 다시 시작할까요?") \
                == QMessageBox.StandardButton.Yes:
            QTimer.singleShot(0, self.restart)

    def restart(self) -> None:
        """Close this window and start the program again (app.main does, once the window is closed)."""
        self.restart_requested = True
        if not self.close():              # (closing was stopped: nothing starts again)
            self.restart_requested = False

    def _settings_note(self, title: str, text: str, old: dict, warn: bool = False) -> None:
        """A word after 설정 changed: a message box for this window's own dialog, the status line when the
        change came from a web page (no box pops up on this screen for someone else's change)."""
        if old.get("web"):
            self.lbl_status.setText(f"{title}: {text} (웹 화면에서 바꾼 설정)")
        elif warn:
            QMessageBox.warning(self, title, text)
        else:
            QMessageBox.information(self, title, text)

    def _on_status(self, text: str) -> None:
        self.lbl_status.setText(text)
        if self._hold_follow and text == "대기 중":          # the held import is through
            if self._result_timer.isActive() or self._results:
                self._hold_release = True                    # its last results are still to be shown
            else:
                self._hold_follow = False

    def hold_follow(self) -> None:
        """Do not follow new photos (새 영상 자동 표시) until the import queued next is through —
        ``--demo`` fills the library at startup and the patient list must stay on screen.
        Call it right before ``service.import_paths``."""
        self._hold_follow, self._hold_release = True, False

    _refresh_cost = 0.0     # seconds the last listing of the patients took (see _on_import_result)

    def _on_import_result(self, res: ImportResult) -> None:
        # Coalesce: a first scan can deliver thousands of results.
        self._results.append(res)
        if not self._result_timer.isActive():
            # … and with thousands of patients listing them takes a while: never more than a
            # fifth of the time goes into showing results, the rest is the user's
            self._result_timer.start(int(min(5000, max(300, 5000 * self._refresh_cost))))

    def _flush_results(self) -> None:
        results, self._results = self._results, []
        imported = [r for r in results if r.status in ("imported", "assigned")]
        errors = [r for r in results if r.status == "error"]
        if imported:
            more = f" 외 {len(imported) - 1}건" if len(imported) > 1 else ""
            self.lbl_status.setText(f"새 영상: {imported[-1].message}  ({Path(imported[-1].path).name}){more}")
        elif errors:
            self.lbl_status.setText(f"오류: {Path(errors[-1].path).name} — {errors[-1].message}")
        t0 = time.perf_counter()
        self.refresh_patients()
        self._refresh_cost = time.perf_counter() - t0
        if self.log.isVisible():
            self._fill_log()
        if not imported:
            return
        last = imported[-1]
        target = last.patient_ref if last.patient_ref is not None else UNASSIGNED
        # Follow only live captures, not a bulk import of an existing archive.
        live = self.service.queued <= 2 and len(imported) <= 4
        if self._hold_follow:                      # see hold_follow: wait until that import is through
            live = False
            if self._hold_release:
                self._hold_follow = self._hold_release = False
        if self.act_follow.isChecked() and live:
            self._select_patient_ref(target)
            if self._picks == self._default_picks:
                self._set_default_picks(blank=False)   # not changed by hand: the newest OD | OS, the new one in
            else:
                self._default_exam = None           # … when [Simple] is pressed again
            new = self.db.get_image(last.image_id)
            self._fill_thumbs(select_id=last.image_id,         # … and its date's bookmark
                              book=(new["exam_date"] or NO_DATE) if new is not None else None)
            # the new photo is shown, wherever the windows were: the patient list makes way for it
            self.patient_list.hide()
            self._raise_main()
            if self._tab() == "multi" and last.image_id not in self._picks and self._picks:
                self._go("all")                    # not among Simple's photos (changed by hand, unknown eye …): Detail
        elif any((r.patient_ref if r.patient_ref is not None else UNASSIGNED) == self._patient_ref
                 for r in imported):
            self._fill_dates()
            self._fill_thumbs(select_id=self.current["id"] if self.current else None)

    # =====================================================================
    # patients
    # =====================================================================
    def refresh_patients(self) -> None:
        """List the patients again (after an import, an edit, a deletion). The patient on screen stays —
        unless it is gone (deleted, merged into another): then nobody is."""
        self.patient_list.refresh()
        ref = self._patient_ref
        if ref not in (None, UNASSIGNED) and self.db.get_patient(ref) is None:
            self._set_patient(None)
        if self.all_photos is not None and self.all_photos.isVisible():
            self.all_photos.reload()             # 전체 보기: a new photo in, a patient gone …

    def _select_patient_ref(self, ref) -> None:
        """Make ``ref`` (UNASSIGNED / ``patients.id`` / None) the patient on screen, in both windows."""
        self._set_patient(ref)

    def _pick_patient(self, ref) -> None:
        """A patient was picked in the patient list: the same patient in both windows — here its
        newest OD | OS on Simple, or 16장 보기 in the VK-2 way (3D stays: it shows the OD photo)."""
        if self._closing or ref == self._patient_ref:
            return
        self._select_patient_ref(ref)
        if self._patient_ref == ref and self._tab() != "3d" and (self._picks or self._grid_mode()):
            if not self._grid_mode():
                self._split_via = SIMPLE
            self._go("grid" if self._grid_mode() else "multi")

    def open_patient(self, ref, where: str = "all") -> None:
        """[사진 보기] · double click · Enter in the patient list: the patient's photos here, the
        patient list making way for them. ``where`` "all" / "multi" (사진 보기): as 설정 → 일반 →
        환자를 열면 says — Simple: the newest OD and OS photo of the selected exam side by side, a
        click on the photo list changing the photo of that eye (without photos of a known eye,
        미분류 …: the exam's photo on Detail), or the VK-2 way: 16장 보기 from the exam's photo.
        ``where`` "3d": that photo in 3D."""
        if ref != self._patient_ref:
            self._select_patient_ref(ref)
        if self._patient_ref != ref or not self._images():
            self.lbl_status.setText("이 환자는 아직 사진이 없습니다 — [사진 가져오기]로 사진을 넣으세요")
            return
        self.patient_list.hide()
        self._raise_main()
        self._set_default_picks(self.patient_list.current_exam())
        if where in ("all", "multi"):
            self._show_opening()
            return
        row = self.patient_list.shortcut_photo()      # the selected exam's photo
        if row is not None:
            self._select_from_multi(row["id"])
        self._go(where)

    def _show_opening(self) -> None:
        """The view a patient opens on (설정 → 일반 → 환자를 열면), its photos chosen already
        (``_set_default_picks``): 16장 보기 from the selected exam's photo (the first setting) — or
        Simple, its newest OD | OS; without photos of a known eye that photo on Detail."""
        if not self._grid_mode() and self._picks:
            self._select_from_multi(self._picks[0])
            self._split_via = SIMPLE
            self._refill_multis()
            self._go("multi")
            self._sync_views()               # (opened on Multi's page: the page stays — [Simple] lit, not [Multi])
            self.lbl_status.setText(self.SIMPLE_HINT)
            return
        if not self._grid_mode():            # 0.13.46: Simple with nothing picked — an empty page
            self._show_blank_simple()
            return
        row = self.patient_list.shortcut_photo()      # the selected exam's photo
        if row is not None:
            self._select_from_multi(row["id"])
        self._go("grid" if self._grid_mode() else "all")
        if self._grid_mode():
            self.lbl_status.setText(self.MULTI_HINT)

    # 0.13.53: Simple's newest OD | OS come up as picked — numbered ① ② in the photo list; a click on one of
    # them takes that one out (the other stays), a click on another photo adds it. (Before, the two were only
    # framed, and a click on one of them left that one alone: the clicks seemed to do something else.)
    OPEN_PICKED = True
    OPEN_BLANK = False      # 0.13.49: a patient opens on Simple with its newest OD | OS again (True: an empty page)
    BLANK_SIMPLE = "아래 사진 목록에서 사진을 클릭하면 여기에 나옵니다"

    def _blank_simple(self) -> bool:
        """Simple with nothing picked (and 화면 분할 not chosen by hand): an empty page (0.13.46)."""
        return (self._split_via == SIMPLE and not self._picks and self._multi_auto and not self._grid_mode()
                and self._patient_ref is not None)

    def _show_blank_simple(self) -> None:
        """Simple, nothing chosen: the page empty and no photo of the list selected — a click on the photo
        list puts that photo up (0.13.46)."""
        self._pick_pre = None
        self._split_via = SIMPLE
        self._go("multi")
        self._show_nothing()
        self.lbl_status.setText(f"Simple — {self.BLANK_SIMPLE} (다시 클릭하면 빠집니다 · [Simple]: 최신 OD | OS)")

    # what Detail · 3D say with nothing selected (0.13.81)
    BLANK_DETAIL = "선택한 사진이 없습니다 — 아래 사진 목록에서 사진을 클릭하면 여기에 크게 나옵니다"
    BLANK_3D = "선택한 사진이 없습니다 — 아래 사진 목록에서 사진을 클릭하면 3D로 봅니다"

    def _nothing_shown(self) -> bool:
        """Nothing selected and no photo looked at (``_show_nothing``) — until a photo is put up again."""
        return self._none_chosen and self.current is None

    def _show_nothing(self) -> None:
        """Nothing selected (0.13.81): no photo looked at, on any page — Simple's page empty (``_blank_simple``),
        Detail's big photo and its 황반 · 시신경 유두 empty, the 3D eye without a photo, no photo of the list
        selected — until a photo is clicked (it comes up, selected) or [Simple] puts the newest OD | OS up. Before,
        only Simple went empty: the photo let go stayed large on Detail and in 3D (and came back there from
        Simple's empty page). ``_pick_pre`` stays: the click that let the photo go may begin a double click."""
        prev = self.current
        if prev is not None and prev["id"] in self._picks:
            self._per_photo[prev["id"]] = {"state": self._snapshot(), "history": list(self._history)}
        self._picks, self._default_picks, self._carried, self._multi_auto = [], [], [], True
        self._split_via = SIMPLE                  # (from Multi · Detail · 3D too: the empty Simple page)
        if self._field_fx is not None:
            self._end_field_fx()
        self.current, self._none_chosen = None, True
        if self.compare is not None:              # (② goes with the photo it stood beside)
            self.compare = None
            self._mark_pair()
        self._clear_image_views()
        self.view2d.set_empty_text(self.BLANK_DETAIL)
        self.lbl_3d.setText(self.BLANK_3D)
        self.grid.set_current(None)
        self._mark_picks()
        self._unselect_strip()
        self._refill_multis()
        self.multi.mark_selected(None)
        self._push_pins()
        self._sync_palette()
        self._sync_field3d()
        self._sync_views()

    def _unselect_strip(self) -> None:
        """No photo of the photo list selected (the empty Simple page: nothing chosen)."""
        self._multi_lock = True
        try:
            self.thumbs.setCurrentRow(-1)
            self.thumbs.clearSelection()
        finally:
            self._multi_lock = False

    SIMPLE_HINT = ("Simple — 최신 OD | OS · 아래 사진에 마우스를 올리면 미리 보기, 클릭하면 고정(번호) · 다시 클릭: 빼기 · "
                   "휠: 날짜 책갈피 · 큰 사진을 더블클릭: 크게 보기 (Detail)")
    MULTI_HINT = ("16장 보기 — 사진을 클릭해 고르고(번호) 왼쪽 툴바의 [Multi]를 누르면 고른 사진만 봅니다 "
                  "(다시 [Multi]: 16장으로) · 더블클릭: Simple로 · 휠: 다음 / 이전 16장")
    PICK_FIRST_HINT = "Multi — 먼저 16장 보기에서 사진을 클릭해 고르세요(번호). 그다음 [Multi]를 누르면 고른 사진만 나옵니다"
    DETAIL_HINT = ("Detail — 아래의 다른 사진을 클릭: Simple에서 함께 보기(여러 장 고르기) · "
                   "큰 사진을 더블클릭: Simple로 · [Detail] 다시: 보던 화면으로 · 사진 좌우의 ◀ ▶ 또는 ← → 키: 이전 / 다음 사진")

    def _newest_pair(self, exam: str | None = None) -> list[int]:
        """The patient's newest OD and newest OS photo, OD first (on the left, as the patient
        faces you) — of the exam ``exam``, an eye not taken then from its latest exam before
        (None: the newest exam). Colour photos first (review.eye_photo); the strip's eye and kind
        filters are kept. 미분류 photos too, those whose eye is known (none of them: none)."""
        rows = self._images() if self._patient_ref is not None else []
        want_eye, want_mod = self.f_eye.currentData() or "", self.f_mod.currentData() or ""
        if want_mod:
            rows = [r for r in rows if r["modality"] == want_mod]
        pair = []
        for eye in EYES:
            series = eye_series(rows, eye, exam) if want_eye in ("", eye) else []
            if series:
                pair.append(series[0]["id"])
        return pair

    def _set_default_picks(self, exam: str | None = None, blank: bool = True) -> None:
        """What a patient opens with (설정 → 일반 → 환자를 열면) — Simple: nothing picked, an empty page
        until photos are clicked in the photo list (0.13.46; ``blank`` False — a live capture coming in —:
        its newest OD | OS (``_newest_pair``) of the exam ``exam``); Multi (16장 보기, the VK-2 way): nothing
        picked, the photos are picked there by hand. [Simple] shows the newest OD | OS of ``exam``."""
        picks = [] if self._grid_mode() or (blank and self.OPEN_BLANK) else self._newest_pair(exam)
        self._picks, self._pick_pre, self._multi_auto = picks, None, True
        self._default_picks, self._default_exam = list(picks), exam
        self._carried = []
        self._mark_picks()
        self._fit_multi_count()
        self._sync_views()

    def show_simple(self) -> None:
        """[Simple]: the newest OD | OS side by side — OD on the left, of the exam selected in the
        patient list — whatever was picked before, selected unless the photo on screen is one of
        the two. From there a click on the photo list takes a photo in (numbered) or out again and
        the page is split for them (1 · 2 · 4 · 6 · 9 · 16; none: all the photos). A patient without
        photos of a known eye (미분류 …): the photo on screen alone."""
        picks = self._newest_pair(self._default_exam)
        if not picks and self.current is not None:
            picks = [self.current["id"]]
        self._picks, self._pick_pre, self._multi_auto = picks, None, True
        self._default_picks, self._carried = list(picks), []
        self._split_via = SIMPLE
        self._mark_picks()
        if self._picks and (self.current is None or self.current["id"] not in self._picks):
            self._select_from_multi(self._picks[0])
        self._refill_multis()
        self._go("multi")
        self._sync_views()
        self.lbl_status.setText(self.SIMPLE_HINT)

    def _own_picks(self) -> bool:
        """Photos picked by hand — not Simple's newest OD | OS as [Simple] put them."""
        return bool(self._picks) and self._picks != self._default_picks

    def _numbered(self) -> bool:
        """The photos picked carry their numbers in the photo list: those picked by hand, and (``OPEN_PICKED``,
        0.13.53) Simple's newest OD | OS too — not on 16장 보기, where only the photos picked there are."""
        return self._own_picks() or (self.OPEN_PICKED and bool(self._picks) and self._tab() != "grid")

    def toggle_multi(self) -> None:
        """[Multi]: on — the photos picked on 16장 보기, and only those, on the 다중 보기 page (one cell
        each); on already — off: back to 16장 보기, the picks still numbered there. From Simple: 16장
        보기. From Detail · 3D: the picked photos if there are any, else 16장 보기. Nothing picked on
        16장 보기: it says to pick first."""
        tab = self._tab()
        if tab == "multi":                                  # off (or from Simple: the 16 photos)
            self.show_grid()
        elif self._own_picks():
            self.show_picked()
        elif tab == "grid":
            self._sync_views()                              # (the icon stays out)
            self.lbl_status.setText(self.PICK_FIRST_HINT)
        else:
            self.show_grid()

    def show_picked(self) -> None:
        """Multi on: the photos picked, and only those, on the 다중 보기 page."""
        self._split_via = MULTI
        self.open_picks()

    def show_grid(self) -> None:
        """16장 보기 — the patient's photos, 16 to a screen, from the page with the photo on screen;
        the photos picked are numbered there, and picked or let go with a click. Simple's newest
        OD | OS as [Simple] put them are not picks of one's own: 16장 보기 starts with none."""
        if self._picks and self._picks == self._default_picks:
            self._picks, self._pick_pre, self._multi_auto = [], None, True
            self._mark_picks()
            self._fit_multi_count()
        self._go("grid")
        self._sync_views()
        self.lbl_status.setText(self.MULTI_HINT)

    def _show_view(self, key: str, toggle: bool = False) -> None:
        """A view of the command toolbar or of the 보기 menu: Simple · Multi · Detail · 3D.
        ``toggle`` (the toolbar): 3D again goes back to the view before it. Multi is on / off either
        way (the picked photos only ↔ 16장 보기), and so is Detail (again: the view it was opened from)."""
        if key == SIMPLE:
            self.show_simple()
        elif key == MULTI:
            self.toggle_multi()
        elif key == "all" and self._tab() == "all":
            self._leave_detail()                  # Detail again: off — back to where it was opened from
        elif key == "3d" and toggle:
            self._on_action("view3d")
        else:
            if key == "all" and self.current is None and self._picks:
                self._select_from_multi(self._picks[0])   # (Detail shows a photo selected — from 16장 보기 with
                                                          #  photos picked and none looked at it was empty, 극한 테스트)
            self._go(key)
            if key == "all":
                self.lbl_status.setText(f"Detail — {self.BLANK_DETAIL}" if self._nothing_shown()
                                        else self.DETAIL_HINT)
        self._sync_views()                    # (a click on the lit icon must not put it out)

    def _strip_ids(self) -> list[int]:
        """The photos of the strip (the patient's, through the date · eye · kind filters), in its order."""
        return [self.thumbs.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.thumbs.count())]

    def open_large(self, image_id: int) -> None:
        """That photo large (Detail) — a double click on a photo of the list below. The
        photo list goes to its exam's bookmark (◀ ▶ on Detail go through the list). The photo large is
        selected (0.13.81: numbered — what is on screen is what is selected, and a click on it lets it go;
        before, a photo not picked was large with nothing selected, and a click on it did nothing)."""
        day = next((d for i, _eye, d in self._listed if i == image_id), None)
        if day is not None and self._book not in (ALL_DATES, day):
            self._fill_thumbs(book=day, keep=True)
        self._select_from_multi(image_id)
        self._go("all")
        if image_id not in self._picks:
            self._toggle_pick(image_id, add_to_shown=True)
        self.lbl_status.setText(self.DETAIL_HINT)

    def _to_simple(self) -> None:
        """A double click on Detail's big photo (or a photo of the list there), on the 3D eye or on one
        of 여러 장 3D: Simple — with the photos picked (pinned on Simple, numbered for Multi) as they
        are; none picked: the newest OD | OS, as [Simple] gives."""
        if self._tab() not in ("all", "3d", "3d2", "grid"):
            return
        self._exit_full_3d()
        self._pick_pre = None
        if self.current is None and not self._picks:
            return                                # (no photo: nothing to show there)
        if self._tab() == "3d2":
            self.pair3d.clear()                   # (let go first: open_picks() must not fill the eyes again)
        if self._picks:
            self._split_via = SIMPLE
            self.open_picks()
            self.lbl_status.setText(self.SIMPLE_HINT)
        else:
            self.show_simple()

    def _open_cell(self, image_id: int) -> None:
        """A double click on a cell of the 다중 보기 page: on Multi (the photos numbered in 16장 보기)
        Simple, as [Simple] gives — the newest OD | OS. On Simple the cell's photo large (Detail), as a
        double click on a photo of the list below (0.13.12)."""
        self._pick_pre = None
        if self._split_via == MULTI:
            self.show_simple()
        else:
            self.open_large(image_id)

    def _leave_detail(self) -> None:
        """[Detail] again: back to the view it was opened from, as it was — Simple · Multi with the same
        photos, 16장 보기 (0.13.75: not 3D — opened from 3D, the photos 3D was opened from); opened on Detail
        itself: Simple (or 16장 보기). Nothing selected: Simple's empty page (0.13.81)."""
        if self._tab() != "all":
            return
        back = self._detail_from
        if back == "multi":
            self.open_picks()                     # Simple · Multi, the photos on it as they were
        elif back != "grid" and not self._grid_mode() and (self._picks or self._nothing_shown()):
            self._split_via = SIMPLE              # (0.13.81: Simple with the photos selected — none: its empty page)
            self.open_picks()
        elif back != "grid" and not self._grid_mode() and self._newest_pair(self._default_exam):
            self.show_simple()                    # (opened on Detail itself: Simple, where a patient opens)
            self.lbl_status.setText(self.SIMPLE_HINT)
        else:
            self._go("grid")                      # 16장 보기 (where a patient opens)
            self.lbl_status.setText(self.MULTI_HINT)
        self._sync_views()

    def _raise_main(self) -> None:
        if self.all_photos is not None:          # 전체 보기 makes way for the photos, as the patient list does
            self.all_photos.hide()
        if self.isMinimized():                   # up as it was before: on the whole screen, maximised or a window
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self.show()
        self.raise_()
        self.activateWindow()

    def _on_exam_checked(self, exam_date: str) -> None:
        """Another exam was selected in the patient list (or picked in the timeline): its newest
        OD | OS on Simple unless other photos were put there by hand."""
        if self.patient_list.current() != self._patient_ref:
            return
        self._default_exam = exam_date                 # [Simple]: this exam's newest OD | OS
        if exam_date in self._books and exam_date != self._book:
            self._fill_thumbs(book=exam_date, keep=True)   # the photo list: that exam's bookmark
        if self._tab() == "grid" or (self._grid_mode() and not self._picks):
            # Multi (16장 보기): the page with the exam's newest photo
            first = next((g.image_id for g in self.grid.items()
                          if (self.db.get_image(g.image_id) or {"exam_date": None})["exam_date"] == exam_date), None)
            if first is not None:
                self.grid.show_photo(first)
        elif (self._patient_ref is not None and self._picks
              and self._picks == self._default_picks):
            # Simple, not changed by hand: the newest OD | OS of that exam
            self._picks = self._newest_pair(exam_date)
            self._default_picks, self._pick_pre = list(self._picks), None
            self._mark_picks()
            if self._picks:
                self._select_from_multi(self._picks[0])
            self._refill_multis()

    # -- 전체 보기 (0.13.54) -------------------------------------------------------------------------
    ALL_HINT = "전체 보기에서 연 사진 — 다시 전체 보기: 환자 목록(Ctrl+0)의 [전체 보기]"

    def show_all_photos(self, refs=None) -> None:
        """[전체 보기] of the patient list: every photo of the patients chosen there (Shift · Ctrl+click:
        several), in a window of its own over the photos (all_photos.py)."""
        refs = list(refs) if refs is not None else self.patient_list.selected_refs()
        if not refs:
            return
        win = self.all_photos
        if win is None:
            win = self.all_photos = AllPhotosWindow(self.db, self)
            win.photoOpened.connect(self._open_from_all)
        win.place_over(self)
        win.set_patients(refs)
        win.show()
        win.raise_()
        win.activateWindow()
        win.sheet.setFocus()

    def _open_from_all(self, ref, image_id: int) -> None:
        """A photo double clicked in 전체 보기: its patient here, the photo large (Detail); the windows
        over the photos make way (전체 보기 comes back as it was with the patient list's [전체 보기])."""
        if self._closing:
            return
        if ref != self._patient_ref:
            self._select_patient_ref(ref)
        if self._patient_ref != ref or self.db.get_image(image_id) is None:
            return
        self.patient_list.hide()
        self._raise_main()
        self.open_large(image_id)
        self.lbl_status.setText(self.ALL_HINT)

    # -- the 환자 목록 window ---------------------------------------------------------------------------
    def show_patient_list(self, search: bool = False) -> None:
        """The 환자 목록 window in front ([환자 목록] · Ctrl+0; ``search``: with the cursor in its
        환자 ID box — 환자 검색, Ctrl+F)."""
        pl = self.patient_list
        pl.place_over(self)
        pl.set_current(self._patient_ref)
        pl.show()
        pl.raise_()
        pl.activateWindow()
        if search:
            pl.focus_search()
        else:
            pl.table.setFocus()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self._list_shown:                 # the program opens with the patient list in front
            self._list_shown = True
            QTimer.singleShot(0, lambda: None if self._closing else self.show_patient_list())

    # -- 화면 전체 (0.13.47) ----------------------------------------------------------------
    def show_at_start(self) -> None:
        """The window as 설정 → 일반 → 켤 때 창 says: 화면 전체 (처음 설정) — no title bar, the taskbar covered —,
        최대화 or a window of 1600 × 960."""
        border_in_full_screen(self)              # (Windows: before the first show — F11 later has it too)
        # the size it has as a window (창 · and what 최대화 / 화면 전체 go back to): 1600 × 960 where that fits — on a
        # laptop (1280 × 672 free at 150 %) a window of 1600 × 960 came back larger than the screen, its bottom
        # and its right under the taskbar and off the screen
        fit_to_screen(self, 1600, 960)
        how = self.settings.start_window
        if how == "full":
            self._full_from = "max"              # F11 from there: a maximised window, not a small one
            self.showFullScreen()
        elif how == "max":
            self.showMaximized()
        else:
            self.show()
        self._sync_full_screen()

    def set_full_screen(self, on: bool) -> None:
        """화면 전체 (F11 · 보기 → 화면 전체 · ❐ at the end of the menu bar): the window on the whole screen without
        its title bar and the taskbar — and back to the window it was before (maximised when it opened on the
        whole screen)."""
        if bool(on) != self.isFullScreen():
            if on:
                self._full_from = "max" if self.isMaximized() else "normal"
                self.showFullScreen()
            elif self._full_from == "max":
                self.showMaximized()
            else:
                self.showNormal()
        self._sync_full_screen()

    def _to_small_window(self) -> None:
        """작은 창 (❏ — 화면 전체일 때 메뉴 줄의 ✕ 옆): 화면 전체에서 곧장 보통 크기의 창으로.
        ❐(창으로)는 최대화 창으로 돌아가 여전히 화면을 다 채우므로, 화면 일부만 차지하는
        창을 바로 원할 때 쓴다 — 화면의 80% (최대 1600×960) 크기로 가운데에 놓는다."""
        self._full_from = "normal"
        self.set_full_screen(False)
        if self.isMaximized():
            self.showNormal()
        g = self.screen().availableGeometry()
        # 전체 화면 geometry 가 남아 그대로 화면을 다 덮거나, 반대로 너무 작게 복원되는 경우 정돈 — 크기는 창의 최소 크기
        # 아래로 줄지 않으므로, 줄어든 뒤의 크기로 제목 줄까지 화면 안에 놓는다 (fit_to_screen)
        if (self.width() >= g.width() - 8 or self.height() >= g.height() - 8
                or self.width() < min(900, g.width() // 2) or self.height() < min(600, g.height() // 2)):
            fit_to_screen(self, min(1600, int(g.width() * 0.8)), min(960, int(g.height() * 0.8)))
        else:
            self._keep_on_screen()

    def _title_double_click(self) -> None:
        """메뉴 줄의 빈 곳 더블클릭 — 화면 전체에는 창 제목 줄이 없으므로, 그 자리의 메뉴 줄이 제목 줄처럼:
        화면 전체 · 최대화 → 작은 창 (❏), 작은 창 → 다시 원래대로 (화면 전체 또는 최대화). Windows에서 창 제목 줄을
        더블클릭하면 최대화 ↔ 원래 크기를 오가는 것과 같다."""
        if self.isMinimized():
            return
        if self.isFullScreen() or self.isMaximized():
            self._big_from = "full" if self.isFullScreen() else "max"
            self._to_small_window()
            return
        back = self._big_from or ("full" if self.settings.start_window == "full" else "max")
        self._big_from = ""
        if back == "max":
            self._full_from = "max"
            self.showMaximized()
        else:
            self._full_from = "max"              # F11 from there: a maximised window, as when it opened full
            self.showFullScreen()
        self._sync_full_screen()

    def _on_title_row(self, obj, pos) -> bool:
        """``pos`` (in ``obj``: the menu bar or, with the system's menu bar, the row right of it) is on no menu and
        no control of the row — a place a double click means the window, as on a title bar."""
        child = obj.childAt(pos)
        if child is None:
            # on the menu bar itself: not on a menu. Menus that did not fit (a narrow window, wide letters) are on »
            # but keep their places right of it, under the row's empty part: there they are no menus
            act = obj.actionAt(pos) if obj is self.menuBar() else None
            if act is None:
                return True
            ext = obj.findChild(QToolButton, "qt_menubar_ext_button")
            return bool(ext is not None and ext.isVisible() and obj.actionGeometry(act).right() >= ext.x())
        while child is not None and child is not obj:
            if isinstance(child, (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox, QSlider)):
                return False
            child = child.parentWidget()
        return True

    def _keep_on_screen(self) -> None:
        """A window (not 최대화 · 화면 전체 · 최소화) back from 최대화 · 화면 전체 that is larger than its screen, or
        whose title bar is out of reach — a size kept from a larger screen — is fitted to the screen again. (A window
        the user put partly off the screen on purpose is left where it is.)"""
        if self._closing or not self.isVisible() or self.windowState() & (
                Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen | Qt.WindowState.WindowMinimized):
            return
        screen = self.screen() or QApplication.primaryScreen()
        g = screen.availableGeometry()
        frame = self.frameGeometry()
        if (frame.width() > g.width() or frame.height() > g.height() or frame.top() < g.top()
                or frame.top() > g.bottom() - 40 or frame.left() > g.right() - 80 or frame.right() < g.left() + 80):
            fit_to_screen(self, min(self.width(), 1600), min(self.height(), 960))

    def _sync_full_screen(self) -> None:
        """보기 → 화면 전체 checked, and the window's own 최소화 · 창으로 · 닫기 in the menu bar's row, while the
        window is on the whole screen (also when Windows or the window manager put it there or took it away)."""
        full = self.isFullScreen()
        if self.act_full_screen.isChecked() != full:
            self.act_full_screen.setChecked(full)
        self.win_btns.setVisible(full and self._line_in_menubar)

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange and hasattr(self, "act_full_screen"):
            self._sync_full_screen()
            big = Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen
            # back from 최대화 · 화면 전체 (the title bar's double click, ❐, F11): never larger than the screen
            if e.oldState() & big and not self.windowState() & (big | Qt.WindowState.WindowMinimized):
                QTimer.singleShot(0, self._keep_on_screen)     # (once the window has its size as a window)

    # =====================================================================
    # DICOM: 워크리스트 · PACS 전송 (dicomnet.py, 설정 → DICOM)
    # =====================================================================
    def open_worklist(self) -> WorklistDialog:
        """환자 → 워크리스트 (Ctrl+L): the day's orders of the worklist server in a window of their own."""
        dlg = getattr(self, "_worklist_dlg", None)
        if dlg is None:
            dlg = self._worklist_dlg = WorklistDialog(self.db, self.settings, self)
            dlg.opened.connect(self._on_worklist_patient)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _on_worklist_patient(self, ref) -> None:
        """A patient was opened from the worklist: on screen here — with photos as [사진 보기] shows
        them, without any yet ready for the photos to come (사진 가져오기 offers this patient)."""
        self.refresh_patients()
        self._select_patient_ref(ref)
        patient = self.db.get_patient(ref)
        if patient is None:
            return
        self._worklist_dlg.hide()
        if self._images():
            self.open_patient(ref)
            return
        self.patient_list.hide()
        self._raise_main()
        self.lbl_status.setText(f"워크리스트 환자: {patient['patient_id']} {patient['name'] or ''} — 아직 사진이 "
                                "없습니다. [사진 가져오기]로 넣는 사진은 이 환자로 지정할 수 있습니다")

    DICOM_SCOPES = (("current", "보고 있는 사진"), ("picked", "고른 사진"), ("exam", "이 검사일의 사진"),
                    ("patient", "이 환자의 사진 모두"))

    def _dicom_rows(self, which: str, image_id: int | None = None, ids: list[int] | None = None) -> list:
        """The photos a DICOM 전송 command means: "one" (``image_id``), "current", "picked" (the
        numbered ones; none: the one on screen), "exam" (the day of the photo on screen), "patient"."""
        if which == "one":
            row = self.db.get_image(image_id) if image_id is not None else None
            return [row] if row is not None else []
        if which in ("picked", "ids"):         # (0.13.49: picked in the photo list — not Simple's OD | OS)
            rows = [self.db.get_image(i) for i in (ids if which == "ids" else self._hand_picked_ids()) or []]
            rows = [r for r in rows if r is not None]
            if rows:
                return rows
            which = "current"
        if which == "current":
            return [self.current] if self.current is not None else []
        rows = list(self._images())
        if which == "exam":
            day = self.current["exam_date"] if self.current is not None else self.patient_list.current_exam()
            rows = [r for r in rows if r["exam_date"] == day]
        return rows

    def dicom_send(self, which: str = "current", image_id: int | None = None, *, ids: list[int] | None = None,
                   run: bool = True):
        """파일 → DICOM (PACS) · a photo's right-click menu: the send window for those photos."""
        scopes = None
        if which == "ask":                 # 파일 → DICOM (PACS) → PACS로 전송…: 보낼 범위 in the window
            scopes = [(label, self._dicom_rows(key)) for key, label in self.DICOM_SCOPES]
            if len(self._hand_picked_ids()) < 2:
                scopes = [sc for sc, (key, _) in zip(scopes, self.DICOM_SCOPES) if key != "picked"]
            scopes = [sc for sc in scopes if sc[1]]
            which = "current"
        rows = self._dicom_rows(which, image_id, ids)
        if not rows and scopes:
            rows = scopes[0][1]
        if not rows:
            self.lbl_status.setText("전송할 사진이 없습니다 — 환자를 열고 사진을 고르세요")
            return None
        dlg = DicomSendDialog(self.db, self.settings, rows, self._dialog_parent(), scopes=scopes)
        if run:
            dlg.exec()
            sent = sum(1 for r in dlg.results.values() if r.ok)
            bad = len(dlg.results) - sent
            if dlg.results:
                self._log_activity("DICOM 전송", rows[0], sent, f"실패 {bad}장" if bad else "")
            if sent:
                self.lbl_status.setText(f"DICOM 전송: {sent}장을 PACS로 보냈습니다")
        return dlg

    def open_dbadmin(self, *, run: bool = True):
        """파일 → 데이터베이스 관리…: backups, the check-up, going back to a backup (dbadmin.py)."""
        if self.remote:
            self.lbl_status.setText("서버에 연결된 상태입니다 — 데이터베이스 관리는 서버 컴퓨터에서 합니다")
            return None
        from .dbadmin_dialog import DatabaseDialog
        dlg = DatabaseDialog(self.db, self.settings, self._dialog_parent())
        if run:
            dlg.exec()
            if dlg.restore_asked:
                self.lbl_status.setText("프로그램을 다시 시작하면 고른 백업으로 되돌립니다")
        return dlg

    def make_diagnostics(self, dest: str | None = None) -> str:
        """도움말 → 진단 파일 만들기…: one zip for a support request (diagnose.py) — no patient data in it."""
        from .. import diagnose
        from ..config import config_dir

        if dest is None:
            box = QMessageBox(QMessageBox.Icon.Information, "진단 파일 만들기",
                              f"문의할 때 보내 주세요.\n{diagnose.NOT_IN}", parent=self)
            go = box.addButton("파일 만들기…", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is not go:
                return ""
            start = Path.home() / "Desktop"
            start = start if start.is_dir() else Path.home()
            dest, _ = QFileDialog.getSaveFileName(self, "진단 파일 저장", str(start / diagnose.file_name()), "zip (*.zip)")
            if not dest:
                return ""
        try:
            gl = getattr(self.eye3d, "gl_info", "") if hasattr(self, "eye3d") else ""
            out = diagnose.build(Path(dest), self.settings, None if self.remote else self.db, logs_from=config_dir(),
                                 extra={"그래픽": gl or self.settings.opengl, "공유": self.settings.share_mode})
        except OSError as exc:
            self.lbl_status.setText(f"진단 파일을 만들지 못했습니다 — {exc}")
            return ""
        self.lbl_status.setText(f"진단 파일을 만들었습니다: {out}")
        return str(out)

    def save_dicom_file(self, dest: str | None = None) -> None:
        """파일 → DICOM (PACS) → DICOM 파일로 저장: the photo on screen as the DICOM file that would be sent."""
        from .. import dicomnet

        row = self.current
        if row is None:
            self.lbl_status.setText("저장할 사진이 없습니다")
            return
        patient = self.db.get_patient(row["patient_ref"]) if row["patient_ref"] else None
        if patient is None:
            self.lbl_status.setText("환자가 지정되지 않은 사진입니다 — 먼저 환자를 지정하세요 (사진 정보 수정 · 환자 지정)")
            return
        if dest is None:
            stem = Path(row["original_path"] or row["file_path"]).stem
            dest, _ = QFileDialog.getSaveFileName(self._dialog_parent(), "DICOM 파일로 저장", f"{stem}.dcm",
                                                  "DICOM (*.dcm)")
        if not dest:
            return
        order = dicomnet.order_of(self.db.order_for(patient["patient_id"], row["exam_date"] or ""))
        try:
            dicomnet.save_dicom(dicomnet.item_of(row, patient, order), self.settings, dest)
            self.lbl_status.setText(f"DICOM 파일로 저장했습니다: {dest}")
        except Exception as exc:
            self.lbl_status.setText(f"DICOM 파일로 저장하지 못했습니다 — {exc}")

    def _dialog_parent(self) -> QWidget:
        """A dialog asked for from the patient list opens over it."""
        pl = self.patient_list
        return pl if pl.isVisible() and pl.isActiveWindow() else self

    def _keep_patient_sort(self, col: int, ascending: bool) -> None:
        self.settings.patient_sort = f"{col}:{int(ascending)}"
        self.settings.save()

    def _select_patient_id(self, pid: str) -> None:
        row = self.db.find_patient(pid)
        if row is not None:
            self._select_patient_ref(row["id"])

    def _set_patient(self, ref) -> None:
        """The patient on screen: UNASSIGNED (★ 미분류), a ``patients.id`` or None (nobody)."""
        p = self.db.get_patient(ref) if ref not in (None, UNASSIGNED) else None
        if ref not in (None, UNASSIGNED) and p is None:
            ref = None                         # deleted or merged away
        changed = ref != self._patient_ref
        if changed:
            self.current, self._none_chosen = None, False
            self._clear_image_views(patient=True)
            self.compare = None                # the second pick belongs to the previous patient
            self._picks, self._per_photo, self._pick_pre = [], {}, None   # so do the photos picked
        self._patient_ref = ref
        self.patient_list.set_current(ref)     # the patient list shows the same patient
        if ref is None:
            self.banner.setText("환자를 선택하세요")
        elif ref == UNASSIGNED:
            self.banner.setText("미분류 영상 — 사진 정보 수정 · 환자 지정(오른쪽 클릭)으로 환자를 지정하세요")
        else:
            self.settings.last_patient = p["patient_id"]
            age = age_on(p["birth_date"])
            bits = [p["name"] or "(이름 없음)", p["patient_id"]]
            if p["birth_date"]:
                bits.append(f"{p['birth_date']}" + (f" ({age}세)" if age is not None else ""))
            if p["sex"]:
                bits.append(SEX_LABEL.get(p["sex"], p["sex"]))
            self.banner.setText("  ·  ".join(bits))
        self._fit_banner()
        self._fill_dates()
        if changed:                      # Simple again, the newest OD | OS on it, OD selected
            self._set_default_picks(self.patient_list.current_exam())
            keep = self._picks[0] if self._picks else None
        else:                            # the same patient again (its data edited …): the same photo
            keep = self.current["id"] if self.current is not None else None
        if changed:                      # the list opens on the bookmark of the selected exam (the newest) —
            self._end_peek()             # or on 전체 (설정 → 일반 → 환자를 열면 사진 목록은)
            book = ALL_DATES if self.settings.open_book == "all" else self.patient_list.current_exam() or LATEST
            self._fill_thumbs(select_id=keep, book=book)
        else:
            self._fill_thumbs(select_id=keep)
        if changed:                      # Simple · Multi on screen: this patient's photos, not the last one's
            self._refill_multis()

    def input_patient(self, preset: dict | None = None, *, title: str = "환자 입력", lead: str = "",
                      what: str = "입력한 환자") -> None:
        """환자 → 환자 입력 (Ctrl+N): a patient typed in by hand is registered and on screen — with
        photos as [사진 보기] shows them, without any yet ready for the photos to come (as a
        patient of the worklist). ``preset``: a patient read off the EMR's screen, to be confirmed."""
        dlg = PatientInputDialog(self.db, self._dialog_parent(), preset=preset or None, title=title, lead=lead)
        if not dlg.exec():
            return
        if dlg.created:
            p = self.db.get_patient(dlg.ref)
            self.db.log("info", f"환자 입력 — {p['patient_id']} {p['name'] or ''}".rstrip())
        self._show_entered(dlg.ref, what)

    def _show_entered(self, ref, what: str, note: str = "") -> None:
        """A patient that was typed in or handed over by the EMR: on screen, the window in front."""
        patient = self.db.get_patient(ref)
        if patient is None:
            return
        self.refresh_patients()
        self._select_patient_ref(ref)
        who = f"{patient['patient_id']} {patient['name'] or ''}".rstrip()
        if self._images():
            self.open_patient(ref)
            self._raise_main()
            self.lbl_status.setText(f"{what}: {who}{note}")
            return
        self.patient_list.hide()
        self._raise_main()
        self.lbl_status.setText(f"{what}: {who} — 아직 사진이 없습니다. [사진 가져오기]로 넣는 사진은 "
                                f"이 환자로 지정할 수 있습니다{note}")

    # -- EMR 연동 (emrlink.py · ui/emr.py) ---------------------------------------------------------------
    def receive_patient(self, fields: dict, source: str = "args") -> None:
        """The patient the EMR handed over (``fields``: emrlink.patient_fields; ``source``: a key of
        emr.SOURCES): registered when new — what the EMR says fills only what a registered patient
        has empty — and on screen. A patient read off the screen that is not registered yet is
        shown to be confirmed first (설정 → EMR 연동), for a number read wrong makes no patient."""
        fields = emrlink.patient_fields(fields or {})
        if not fields or getattr(self, "_closing", False):
            return
        if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
            self._emr_waiting = (fields, source)         # a window is being answered: after it
            QTimer.singleShot(1500, self._receive_waiting)
            return
        pid = fields["patient_id"]
        where = emr.SOURCES.get(source, source)
        had = self.db.find_patient(pid)
        if had is not None and had["id"] == self._patient_ref and source == "screen":
            return                                       # (the patient on screen already)
        if had is None and source == "screen" and self.settings.emr_confirm:
            self._raise_main()
            self.input_patient(fields, title="EMR 화면에서 읽은 환자", what="EMR 환자",
                               lead="EMR 화면에서 읽은 환자입니다 — 등록되지 않은 환자이니 번호와 이름이 맞는지 "
                                    "확인하고 [등록]을 누르세요.")
            return
        try:
            ref, created = edits.new_patient(self.db, **fields)
        except edits.EditError as exc:
            self.lbl_status.setText(f"EMR 연동 ({where}): {exc}")
            return
        note = ""
        if created:
            self.db.log("info", f"EMR 연동 ({where}) — 새 환자 {pid} {fields.get('name') or ''}".rstrip())
        elif fields.get("name") and had["name"] and "".join(fields["name"].split()) != "".join(had["name"].split()):
            # the same number under another name: the registered one stays — but it is said
            note = f"   ⚠ EMR의 이름 「{fields['name']}」이 등록된 이름 「{had['name']}」과 다릅니다 — 환자 번호를 확인하세요"
            self.db.log("warning", f"EMR 연동 ({where}) — {pid}: EMR의 이름 {fields['name']} ≠ 등록된 이름 {had['name']}")
        self._show_entered(ref, f"EMR 환자 ({where})", note)

    def _receive_waiting(self) -> None:
        waiting, self._emr_waiting = getattr(self, "_emr_waiting", None), None
        if waiting is not None:
            self.receive_patient(*waiting)

    def read_emr_screen(self) -> None:
        """환자 → EMR 화면에서 환자 읽기 (F9): the patient on the EMR's screen now."""
        if self.settings.emr_screen not in ("text", "ocr"):
            if QMessageBox.question(self, "EMR 화면 읽기", "화면 읽기가 꺼져 있습니다. 설정 → EMR 연동을 열까요?") \
                    == QMessageBox.StandardButton.Yes:
                self._open_settings(tab="EMR 연동")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            fields, text = emr.read_screen(self.settings)
        finally:
            QApplication.restoreOverrideCursor()
        if not fields:
            shown = " ".join(text.split())[:120]
            self.lbl_status.setText("EMR 화면에서 환자를 찾지 못했습니다 — " + (shown or "읽은 글자가 없습니다"))
            return
        self.emr.forget_screen()
        had = self.db.find_patient(fields["patient_id"])
        if had is not None and had["id"] == self._patient_ref:
            self.lbl_status.setText(f"EMR 화면의 환자 {fields['patient_id']} — 지금 보고 있는 환자입니다")
            return
        self.receive_patient(fields, "screen")

    def _edit_patient(self) -> None:
        if self._patient_ref in (None, UNASSIGNED):
            return
        p = self.db.get_patient(self._patient_ref)
        dlg = PatientDialog(self.db, p, self._dialog_parent())
        if dlg.exec():
            target = dlg.merged_into or self._patient_ref
            self.refresh_patients()
            self._select_patient_ref(target)

    def _ask_delete_patient(self, p, n: int) -> str | None:
        """환자 삭제: "keep" (사진은 미분류로) · "trash" (사진도 함께 지우기 — 휴지통) · None (취소)."""
        box = QMessageBox(self._dialog_parent())
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("환자 삭제")
        who = f"{p['patient_id']} {p['name'] or ''}".strip()
        box.setText(f"{who} 환자를 삭제할까요?")
        # (0.13.75) the point only: where the photos go — the rest is the 사용설명's
        box.setInformativeText(f"사진 {n}장은 ★ 미분류로 남기거나 휴지통으로 보냅니다.")
        keep = box.addButton("미분류로 남기기", QMessageBox.ButtonRole.AcceptRole)
        trash = box.addButton("휴지통으로", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        hit = box.clickedButton()
        return "keep" if hit is keep else "trash" if hit is trash else None

    def _delete_patient(self) -> None:
        if self._patient_ref in (None, UNASSIGNED):
            return
        p = self.db.get_patient(self._patient_ref)
        if p is None:
            return
        ids = [r["id"] for r in self.db.images_for_patient(p["id"])]
        how = self._ask_delete_patient(p, len(ids))
        if how is None:
            return
        if how == "trash":
            before = {t["id"] for t in self.db.list_trash()}
            self.db.trash_patient(p["id"])
            for image_id in ids:
                self._forget_photo(image_id)
            self._offer_undo_trash(before)
            self._log_activity("환자 삭제 (사진도 휴지통으로)", p, len(ids))
            text = f"환자를 삭제했습니다 — 사진 {len(ids)}장은 지운 사진(휴지통)에 있습니다"
        else:
            self.db.delete_patient(p["id"])
            self._log_activity("환자 삭제 (사진은 미분류로)", p, len(ids))
            text = f"환자를 삭제했습니다 — 사진 {len(ids)}장은 ★ 미분류에 있습니다"
        self.refresh_patients()
        self.lbl_status.setText(text)

    # =====================================================================
    # thumbnails
    # =====================================================================
    def _images(self):
        if self._patient_ref is None:
            return []
        return self.db.images_for_patient(None if self._patient_ref == UNASSIGNED else self._patient_ref)

    def _fill_dates(self) -> None:
        self.f_date.blockSignals(True)
        self.f_date.clear()
        self.f_date.addItem("전체", "")
        for d in sorted({r["exam_date"] for r in self._images() if r["exam_date"]}, reverse=True):
            self.f_date.addItem(d, d)
        self.f_date.blockSignals(False)

    def _fill_thumbs(self, *_, select_id: int | None = None, book: str | None = None,
                     keep: bool = False) -> None:
        """The photo list (and 16장 보기) of the patient. The list shows the photos of one exam date —
        the 날짜 책갈피 over it (``book``: that one from now on; a patient opens on its newest) —, 16장
        보기 all of them. ``select_id``: the photo to show; ``keep``: only the bookmark changed — the
        photo on screen stays, whether it is in the list now or not."""
        if select_id is not None and self.f_date.findData(
                (self.db.get_image(select_id) or {"exam_date": ""})["exam_date"] or "") < 0:
            self._fill_dates()
        d, eye = self.f_date.currentData() or "", self.f_eye.currentData() or ""
        mod = self.f_mod.currentData() or ""
        self.thumbs.set_dock(None)             # (미리 보기: the row under the mouse grows again below)
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        self.thumbs.blockSignals(False)
        # OD first, then OS, then OU (newest first in each): the strip's rows by eye, and the order of
        # 이전 / 다음 in both layouts
        images = sorted(self._images(), key=lambda r: eye_row(r["laterality"]))

        def dated(r) -> bool:                  # the date and kind filters
            return not (d and r["exam_date"] != d) and not (mod and r["modality"] != mod)

        def known(r) -> bool:
            return r["laterality"] in ("OD", "OS", "OU")

        # 미상 (eye unknown) photos stay out of 양안 — unless they are all there is (no empty strip)
        hide_unknown = eye == "" and any(dated(r) and known(r) for r in images)
        listed = [r for r in images
                  if r["id"] == select_id         # (the photo to show stays, whatever the filters)
                  or not (not dated(r) or (eye in ("OD", "OS") and r["laterality"] != eye)
                          or (eye == UNKNOWN_EYE and known(r)) or (hide_unknown and not known(r))
                          or (self._stars_only and not self._starred(r)))]
        self._listed = [(r["id"], r["laterality"] or "", r["exam_date"] or NO_DATE) for r in listed]
        # 날짜 책갈피: the exam dates there are, newest first (날짜 없음 last)
        self._books = sorted({day for _i, _e, day in self._listed}, reverse=True)
        if book is not None:
            self._book = book
        if self._book not in self._books and (self._book != ALL_DATES or len(self._books) < 2):
            self._book = self._books[0] if self._books else LATEST
        self._fill_books()
        first = None
        target = None
        want = select_id if select_id is not None else (
            self.current["id"] if keep and self.current is not None else None)
        if want is not None and all(i != want for i, _e, _d in self._listed):
            want = None                            # (gone: removed, another patient's)
        grid = []                              # 16장 보기: the same photos, of every date
        self.thumbs.blockSignals(True)
        for r in listed:
            mod_label = MODALITY_LABELS.get(r["modality"] or "", r["modality"] or "")
            when = f"{r['exam_date'] or '날짜 없음'} {(r['exam_time'] or '')[:5]}".strip()
            grid.append(GridPhoto(r["id"], r["thumb_path"], r["laterality"],
                                  " · ".join(t for t in (when, mod_label) if t)))
            if self._book != ALL_DATES and (r["exam_date"] or NO_DATE) != self._book:
                continue                       # (of another bookmark)
            # the photo fills its cell; the date and the kind are painted on it (ThumbDelegate). The
            # item's own text says the same (no field angle) but is not drawn
            text = f"{r['exam_date'] or '날짜 없음'}\n{mod_label}".strip()
            it = QListWidgetItem(QIcon(QPixmap(r["thumb_path"] or "")), text)
            it.setData(Qt.ItemDataRole.UserRole, r["id"])
            it.setSizeHint(QSize(THUMB_GRID[0] - 4, THUMB_GRID[1] - 2))
            it.setData(THUMB_TEXT, text)
            it.setData(DATE_ROLE, r["exam_date"] or "")
            it.setData(KIND_ROLE, mod_label)
            it.setData(EYE_ROLE, r["laterality"] or "")
            it.setData(STAR_ROLE, self._starred(r))
            it.setToolTip(f"{r['exam_date'] or ''} {r['exam_time'] or ''}\n{r['device'] or ''}\n"
                          f"{Path(r['original_path'] or r['file_path']).name}")
            self.thumbs.addItem(it)
            first = first or it
            if r["id"] == want:
                target = it
        self.thumbs.setCurrentRow(-1)
        self.thumbs.blockSignals(False)
        left = {r["id"] for r in images}                   # removed photos leave Simple · Multi
        if any(i not in left for i in self._picks):
            self._picks = [i for i in self._picks if i in left]
            self._per_photo = {k: v for k, v in self._per_photo.items() if k in left}
        self._fit_multi_count()                # (Multi, nothing picked: split for the photos now listed)
        # 16장 보기: the strip's photos newest first, both eyes together (the strip is by eye)
        newest = {r["id"]: k for k, r in enumerate(self._images())}
        grid.sort(key=lambda g: newest.get(g.image_id, 0))
        self.grid.set_items(grid, self.current["id"] if self.current is not None else None)
        shown = self.current is not None and self.current["id"] == want
        if target is not None and keep and shown:
            self.thumbs.blockSignals(True)     # the photo on screen, in the list again: as it is
            self.thumbs.setCurrentItem(target)
            self.thumbs.blockSignals(False)
            self.thumbs.scrollToItem(target)
        elif want is None and self._nothing_shown():
            pass                               # nothing selected (0.13.81): no photo put up — another bookmark,
                                               # the list filled again, … (before, its first photo came up)
        elif target is not None or (want is None and first is not None):
            pick = target or first
            self._filling = True
            try:
                self.thumbs.setCurrentItem(pick)  # -> _on_thumb_current -> _show_image
            finally:
                self._filling = False
            self.thumbs.scrollToItem(pick)
        elif want is not None:                 # a photo of another bookmark: shown, not in the list
            if not (keep and shown):
                self._show_image(want)
        else:
            self._show_image(None)
        self._mark_pair()
        self._fit_thumb_height()
        if self._dock_at is not None:          # 미리 보기: the photos now under the mouse
            self._dock_at_cursor()
        else:                                  # … the mouse resting on the list as it comes up: grown at once
            self._grow_under_resting_mouse()
        if self.remote or self.share_server is not None:
            self._share_sig = self._photo_sig()
        self._mark_picks()
        self._sync_navs()

    # -- 날짜 책갈피: the photo list by exam date -----------------------------------------------------
    def _book_tabs(self) -> list[str]:
        """The bookmarks, left to right: 전체 (with two dates or more), then the exam dates newest first."""
        return ([ALL_DATES] if len(self._books) > 1 else []) + self._books

    @staticmethod
    def _book_name(book: str) -> str:
        return "전체" if book == ALL_DATES else (book or "날짜 없음")

    def _fill_books(self) -> None:
        """The tabs of the 날짜 책갈피 bar for the dates there are, the one shown lit."""
        bar = self.book_bar
        was = bar.blockSignals(True)
        try:
            while bar.count():
                bar.removeTab(0)
            for book in self._book_tabs():
                bar.setTabData(bar.addTab(""), book)
            tabs = self._book_tabs()
            if self._book in tabs:
                bar.setCurrentIndex(tabs.index(self._book))
        finally:
            bar.blockSignals(was)
        self._mark_books()
        self._sync_strip()

    def _mark_books(self) -> None:
        """What a bookmark says: its date, how many photos, and ✓n — the photos pinned from it."""
        count: dict[str, int] = {}
        pins: dict[str, int] = {}
        own = set(self._picks) if self._own_picks() else set()
        for iid, _eye, day in self._listed:
            count[day] = count.get(day, 0) + 1
            if iid in own:
                pins[day] = pins.get(day, 0) + 1
        for k in range(self.book_bar.count()):
            book = self.book_bar.tabData(k)
            n = len(self._listed) if book == ALL_DATES else count.get(book, 0)
            p = len(own) if book == ALL_DATES else pins.get(book, 0)
            self.book_bar.setTabText(k, f"{self._book_name(book)} · {n}장" + (f"  ✓{p}" if p else ""))

    def _on_book_tab(self, i: int) -> None:
        book = self.book_bar.tabData(i)
        if book is not None:
            self.set_book(book)

    def set_book(self, book: str) -> None:
        """Another 날짜 책갈피 (a click on it, the wheel over the photo list): the list shows that
        exam's photos. The photos pinned stay above; with none pinned the newest OD | OS of that
        exam come up (as selecting the exam in the patient list does)."""
        if book == self._book or book not in self._book_tabs():
            return
        self._fill_thumbs(book=book, keep=True)
        self._follow_exam(None if book == ALL_DATES else book)
        self.lbl_status.setText(f"날짜 책갈피: {self._book_name(book)} — 사진에 마우스를 올리면 미리 보기, 클릭하면 고정 · "
                                "휠: 이전 / 다음 날짜")
        if self.thumbs.viewport().underMouse():    # the photos now under the mouse (the wheel, the mouse at rest)
            self._dock_at_cursor()

    def step_book(self, d: int) -> None:
        """The bookmark ``d`` to the right (older) or, negative, to the left (newer; 전체 first)."""
        tabs = self._book_tabs()
        if self._book in tabs:
            self.set_book(tabs[max(0, min(len(tabs) - 1, tabs.index(self._book) + d))])

    def _wheel_books(self, e) -> None:
        """The wheel over the photo list: back (down) — the exam before, forward — the newer one.
        Shift+wheel (or a sideways wheel): the list itself, sideways."""
        d = e.angleDelta()
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier or (d.x() and not d.y()):
            bar = self.thumbs.horizontalScrollBar()
            bar.setValue(bar.value() - (d.y() or d.x()))
            return
        self._book_wheel += d.y() / 120.0
        steps = int(self._book_wheel)
        if steps:
            self._book_wheel -= steps
            self.step_book(-steps)

    def _follow_exam(self, exam: str | None) -> None:
        """Simple with nothing pinned shows the newest OD | OS of the exam of the bookmark (None: of
        all); [Simple] pressed later does too."""
        self._default_exam = exam
        if self._tab() == "grid" or self._patient_ref is None:
            return
        if self._picks and self._picks == self._default_picks:
            pair = self._newest_pair(exam)
            if pair and pair != self._picks:
                self._picks, self._default_picks, self._pick_pre = pair, list(pair), None
                self._mark_picks()
                if self.current is None or self.current["id"] not in pair:
                    self._select_from_multi(pair[0])
                self._refill_multis()

    # -- 미리 보기: the photos of the list grow toward the mouse, like the Dock of a Mac ----------
    PEEK_TABS = ("multi", "all")               # 미리 보기 on Simple · Multi and Detail (the views with the list)

    def _hover_list(self, pos: QPoint | None) -> None:
        """The mouse is there on the photo list (None: it left the list). The photos of the row
        under it grow toward it — the one under the mouse to 미리 보기 배율, those beside it less and
        less — and follow it; off the list they shrink back."""
        row = None
        if pos is not None and self._tab() in self.PEEK_TABS and self.settings.hover_preview:
            row = self.thumbs.row_at(pos.y())
        if row is None:
            if self._dock_at is not None and self._dock_ends[1] != 0.0:
                self._dock_ends = (self._dock_amp, 0.0)
                self._peek_grow.start()
            return
        fresh = self._dock_at is None or self._dock_ends[1] != 1.0
        self._dock_at = (row, pos.x())
        if fresh:
            self._dock_ends = (self._dock_amp, 1.0)
            self._peek_grow.start()
        else:
            self._apply_dock()

    def _grow_peek(self, k: float) -> None:
        self._dock_amp = self._dock_ends[0] + (self._dock_ends[1] - self._dock_ends[0]) * k
        self._apply_dock()

    def _peek_grown(self) -> None:
        if self._dock_ends[1] == 0.0:          # shrunk back: the list as it is
            self._end_peek()

    def _apply_dock(self) -> None:
        """The row under the mouse as grown as it is now; the photo under the mouse is the one
        looked at (``_peek``: the status line says what a click does)."""
        if self._dock_at is None:
            return
        row, x = self._dock_at
        self.thumbs.set_dock(row, x, self._dock_amp * (self._peek_scale - 1.0))
        item = self.thumbs.itemAt(QPoint(x, row * self.thumbs.gridSize().height() + 1))
        peek = item.data(Qt.ItemDataRole.UserRole) if item is not None and self._dock_ends[1] else None
        if peek != self._peek:
            self._peek = peek
            self.dock.update()
            self._preload(peek)               # (0.13.43: read while it is looked at — the click finds it read)
            if peek is not None:
                if self._tab() == "all":
                    what = "클릭하면 이 사진을 봅니다"
                else:
                    own = self._own_picks() and peek in self._picks
                    what = "고정한 사진입니다 — 클릭하면 뺍니다" if own else "이 사진이 맞으면 클릭해서 고정(선택)하세요"
                self.lbl_status.setText(f"미리 보기 — {what} · 마우스를 떼면 닫힙니다")

    def _dock_at_cursor(self) -> None:
        """The list was filled again or moved: the photos under the mouse now (off the list: none grown)."""
        vp = self.thumbs.viewport()
        if vp.underMouse() and self._dock_ends[1]:
            self._peek = None
            self._hover_list(vp.mapFromGlobal(QCursor.pos()))
            self._apply_dock()
        else:
            self._end_peek()

    def _mouse_on_list(self) -> QPoint | None:
        """Where the mouse is on the photo list (its viewport) when it is there and no other window lies
        over it there; None otherwise."""
        vp = self.thumbs.viewport()
        if not vp.isVisible():
            return None
        at = QCursor.pos()
        pos = vp.mapFromGlobal(at)
        if not vp.rect().contains(pos):
            return None
        top = QApplication.widgetAt(at)      # (the 환자 목록 window over it: not on the list)
        return pos if top is vp or (top is not None and vp.isAncestorOf(top)) else None

    def _grow_under_resting_mouse(self) -> None:
        """The photo list came up where the mouse already is (a patient opened, another view, the patient
        list gone from over it): its photos grow like the Dock at once — the mouse need not move first."""
        if self._closing or self._dock_at is not None:
            return
        try:
            pos = self._mouse_on_list()
        except RuntimeError:                 # closing down: the photo list is already gone
            return
        if pos is not None:
            self._hover_list(pos)

    def _thumb_row(self, image_id: int | None) -> int | None:
        """Where that photo is in the list (None: not in it)."""
        return next((i for i in range(self.thumbs.count())
                     if self.thumbs.item(i).data(Qt.ItemDataRole.UserRole) == image_id), None)

    def _end_peek(self) -> None:
        """No preview any more (another view, switched off …): every photo of the list as it is."""
        self._peek = self._dock_at = None
        self._dock_amp, self._dock_ends = 0.0, (0.0, 0.0)
        if getattr(self, "dock", None) is not None:
            self._peek_grow.stop()
            self.thumbs.set_dock(None)

    def _set_icon_style(self, style: str, save: bool = True) -> None:
        """보기 → 아이콘 모양: the toolbar icons in another look (icons.STYLES), at once."""
        self.settings.icon_style = style = icon_looks.set_style(style)
        self.icon_style_acts[style].setChecked(True)
        for a, spec in self._icon_acts:
            a.setIcon(icon_for(spec))
        if save:
            try:
                self.settings.save()
            except OSError:
                pass

    def _set_preview_scale(self, scale: float, save: bool = True) -> None:
        """보기 → 미리 보기 배율: the photo under the mouse grows to ``scale`` times its size in the
        list (one of those offered; anything else: the nearest)."""
        try:
            scale = float(scale)
        except (TypeError, ValueError):
            scale = 2.0
        scale = min(PEEK_SCALES, key=lambda k: abs(k - scale))
        self.settings.preview_scale = self._peek_scale = scale
        self.peek_scale_acts[scale].setChecked(True)
        self._apply_dock()
        if save:
            try:
                self.settings.save()
            except OSError:
                pass

    def _set_hover_preview(self, on: bool) -> None:
        """보기 → 사진 목록에 마우스를 올리면 미리 보기."""
        self.settings.hover_preview = bool(on)
        try:
            self.settings.save()
        except OSError:
            pass
        if not on:
            self._end_peek()

    def _set_hover_loupe(self, on: bool) -> None:
        """보기 → 큰 사진에 마우스를 올리면 돋보기 (Simple · Multi cells, Detail's big photo)."""
        self.settings.hover_loupe = bool(on)
        try:
            self.settings.save()
        except OSError:
            pass
        self.view2d.set_hover_loupe(on)
        self.multi.set_hover_loupe(on)

    def _view_ids(self) -> list[int]:
        """The photos on the Simple · Multi page: the selected ones (none: the newest OD | OS)."""
        return list(self._picks)

    def _on_thumb_current(self, cur, _prev=None) -> None:
        """Another photo of the list is the current one: it is shown."""
        if cur is None:
            return
        self._show_image(cur.data(Qt.ItemDataRole.UserRole))

    # -- the photos picked: on Simple (the 다중 보기 page), numbered on Multi (16장 보기) -------------
    def picks(self) -> list[int]:
        """The photos picked, in pick order: those on the Simple page (none: all the photos)."""
        return list(self._picks)

    def _set_thumb_rows(self, n: int, save: bool = False) -> None:
        """The photo list: 1 = all photos in one scrolling line, the eye on every photo; otherwise
        by eye — OD in the top row, OS in the row under it (OU in a third row when there are any),
        the eye said once at the left of each row (``EyeRail``). 미상: see _fill_thumbs.
        (보기 → 사진 목록 표시 → 눈별로 두 줄)"""
        n = 1 if n == 1 else 2
        self._thumb_rows = n
        self.thumb_paint.show_eye = n == 1
        self.thumbs.set_by_eye(n != 1)
        self._fit_thumb_height()
        self._sync_strip()
        if self.act_thumb_eyes.isChecked() != (n != 1):
            self.act_thumb_eyes.setChecked(n != 1)
        cur = self.thumbs.currentItem()
        if cur is not None:
            self.thumbs.scrollToItem(cur)
        if save:
            self.settings.thumb_rows = n
            try:
                self.settings.save()
            except OSError:
                pass

    def _sync_strip(self) -> None:
        """The photo list and the eyes of its rows (by eye) are on screen together — not on 16장 보기
        (the grid is the photo list there)."""
        on = self._tab() != "grid"
        # 내리기: the photo rows down, the bookmarks stay — with 마우스를 올리면 보이기 the rows wait in the
        # RowsPopup, on screen while it is up
        popup = on and self._strip_folded and self._strip_auto
        self._host_rows(popup)
        rows = on and (not self._strip_folded or popup)
        self.thumbs.setVisible(rows)
        self.book_bar.setVisible(on and self.book_bar.count() > 0)
        self.eye_rail.setVisible(rows and self._thumb_rows != 1)
        self.rows_popup.armed = popup
        if popup:
            self.rows_popup.place()
        self.btn_fold.setVisible(on)
        self.btn_fold.setText(FOLD_TEXT[self._strip_folded])
        self.btn_fold.setToolTip(keys(
            (f"아래 OD · OS 사진 줄을 다시 올려 늘 보이게 합니다 ({FOLD_KEY}) — 지금은 날짜 책갈피 줄에 마우스를 "
             "올리면 잠깐 보입니다" if popup else f"아래 OD · OS 사진 줄을 다시 올립니다 ({FOLD_KEY})")
            if self._strip_folded else
            f"아래 OD · OS 사진 줄을 내려 큰 사진을 더 크게 봅니다 — 날짜 책갈피는 남습니다 ({FOLD_KEY})"
        ) + "\n오른쪽 클릭: 마우스를 올리면 보이기")

    def _host_rows(self, popup: bool) -> None:
        """The photo rows (OD · OS and the eye of each) in their row under the bookmarks, or held by the
        RowsPopup (마우스를 올리면 보이기 with the rows down)."""
        if (self.thumbs.parentWidget() is self.rows_popup) == popup:
            return
        if popup:
            for w in (self.eye_rail, self.thumbs):
                self._strip_row.removeWidget(w)
            self.rows_popup.hold(self.eye_rail, self.thumbs)
        else:
            self.rows_popup.let_go()
            self._strip_row.insertWidget(0, self.eye_rail)
            self._strip_row.insertWidget(1, self.thumbs, 1)

    def _rows_popped(self, up: bool) -> None:
        """마우스를 올리면 보이기: the rows came up over the photos, or went down again."""
        if up:
            cur = self.thumbs.currentItem()
            if cur is not None:
                self.thumbs.scrollToItem(cur)
        else:
            self._end_peek()                    # (미리 보기: the rows are gone from under the mouse)

    def set_strip_autoshow(self, on: bool, save: bool = True) -> None:
        """내린 사진 목록: 마우스를 올리면 보이기 — with the photo rows down, the mouse on the bookmarks'
        row brings them up over the photos (their size stays), and they go down when it leaves. Switched
        on, the rows go down (that is when it does anything). Remembered."""
        on = bool(on)
        changed = on != self._strip_auto
        self._strip_auto = on
        if self.act_thumbs_auto.isChecked() != on:
            was = self.act_thumbs_auto.blockSignals(True)
            self.act_thumbs_auto.setChecked(on)
            self.act_thumbs_auto.blockSignals(was)
        if save and getattr(self.settings, "thumbs_autoshow", None) != on:
            self.settings.thumbs_autoshow = on
            try:
                self.settings.save()
            except OSError:
                pass
        if not changed:
            return
        if on and not self._strip_folded:
            self.set_strip_folded(True, save=save)       # (-> _sync_strip)
        else:
            self._sync_strip()
        self.lbl_status.setText(
            "사진 목록: 날짜 책갈피 줄에 마우스를 올리면 사진 줄이 큰 사진 위로 올라오고, 벗어나면 내려갑니다" if on else
            "사진 목록: 마우스를 올리면 보이기를 껐습니다")

    def set_strip_folded(self, folded: bool, save: bool = True) -> None:
        """사진 목록 내리기 · 올리기: the photo rows under the views (OD · OS) go down out of sight —
        the 날짜 책갈피 and the ▲ left of them stay, and the photos above get the room — or come up
        again. (The ▼ / ▲ left of the bookmarks, 보기 → 사진 목록 내리기, Ctrl+T; remembered.) Down, with
        마우스를 올리면 보이기 on, they come up over the photos while the mouse is on the bookmarks' row."""
        folded = bool(folded)
        if folded != self._strip_folded:
            self._strip_folded = folded
            if folded:
                self._end_peek()                 # (미리 보기: no photos left to grow)
            self._sync_strip()
            if not folded:                       # up again: as high as its rows, the photo shown in sight
                self._fit_thumb_height()
            # the photos above take (or give back) the room at once: the list's box and then the window's
            # layout settle now, not one round of the event loop after the other (a frame of empty strip)
            self.strip_w.layout().activate()
            self._centre_lay.activate()
            if not folded:
                cur = self.thumbs.currentItem()
                if cur is not None:
                    self.thumbs.scrollToItem(cur)
                QTimer.singleShot(0, self._grow_under_resting_mouse)
            self.lbl_status.setText(keys(
                (("사진 목록을 내렸습니다 — 날짜 책갈피 줄에 마우스를 올리면 잠깐 보이고, " if self._strip_auto else
                  "사진 목록을 내렸습니다 — ") + f"날짜 책갈피 왼쪽의 [▲ 사진 목록 올리기] 또는 {FOLD_KEY}로 다시 올립니다")
                if folded else "사진 목록을 올렸습니다"))
        if self.act_thumbs_fold.isChecked() != folded:     # (the menu's check mark: no second round here)
            was = self.act_thumbs_fold.blockSignals(True)
            self.act_thumbs_fold.setChecked(folded)
            self.act_thumbs_fold.blockSignals(was)
        if save and getattr(self.settings, "thumbs_folded", None) != folded:
            self.settings.thumbs_folded = folded
            try:
                self.settings.save()
            except OSError:
                pass

    def _set_thumb_text(self, date: bool | None = None, kind: bool | None = None) -> None:
        """보기 → 사진 목록 표시: the exam date / the kind of photo (컬러 · 몽타주 …) written on the
        photos of the list, or not."""
        if date is not None:
            self.settings.thumb_date = self.thumb_paint.show_date = bool(date)
        if kind is not None:
            self.settings.thumb_kind = self.thumb_paint.show_kind = bool(kind)
        self.thumbs.viewport().update()
        try:
            self.settings.save()
        except OSError:
            pass

    def _fit_thumb_height(self) -> None:
        """One row per eye in the list (only OD photos: one row), or the one line — and room for the
        sideways scroll bar when the photos run past the strip (unless it floats over them)."""
        t = self.thumbs
        rows, cols = t.grid_shape()
        if self._thumb_rows != 1:              # by eye: as high for every bookmark (a date with one eye
            rows = max(rows, len({eye_row(eye) for _i, eye, _d in self._listed}))   # only: a row empty)
        h = rows * t.gridSize().height() + 10
        bar = t.horizontalScrollBar()
        if (cols * t.gridSize().width() > t.viewport().width()
                and not t.style().styleHint(QStyle.StyleHint.SH_ScrollBar_Transient, None, bar)):
            h += bar.sizeHint().height()
        t.setFixedHeight(h)

    def _multi_picks(self) -> list[int]:
        """The photos picked on Simple or Multi (몽타주 is made of these)."""
        return list(self._picks)

    def _toggle_pick(self, image_id: int, add_to_shown: bool = False) -> bool:
        """``image_id`` joins the picked (pinned) photos, or leaves them. Simple's newest OD | OS are
        only what is shown while nothing is pinned: the first photo pinned stands alone, and with
        the last one let go nothing is picked — an empty page (0.13.69; before, the newest OD | OS came
        back, numbered, so the one photo of an exam with one eye could never be let go). [Simple] puts the
        newest OD | OS up again. ``add_to_shown`` (a click on the photo list, 0.13.43): another photo
        clicked while the newest OD | OS are shown joins them — three photos, the two pinned with it
        (one of the two clicked: that one leaves, the other stays)."""
        simple = self._tab() != "grid"
        if simple and self._picks and self._picks == self._default_picks:
            if self.OPEN_PICKED and image_id in self._picks:
                self._default_picks = []               # (0.13.53: picked already — this one leaves, the other stays;
                                                       #  0.13.69: the only one — none left)
            elif add_to_shown and image_id not in self._picks and len(self._picks) < MAX_PICKS:
                self._carried = list(self._default_picks)   # (not clicked, but numbered: 삭제 · 내보내기 count them, 0.13.85)
                self._default_picks = []               # (0.13.43: the two shown stay — the click adds to them)
            else:
                self._picks, self._default_picks = [], []
        if image_id in self._carried:
            self._carried.remove(image_id)
        if image_id in self._picks:
            self._picks.remove(image_id)
            if not self._picks:
                self._multi_auto = True                # all clicked away: nothing picked (0.13.69)
                if simple:
                    self._default_picks, self._carried = [], []
                    if self._tab() == "multi":
                        self._split_via = SIMPLE       # (from Multi too: the empty Simple page)
            elif simple and add_to_shown and self._picks == self._newest_pair(self._default_exam):
                self._default_picks = list(self._picks)   # what was added let go: the two are only shown again
                self._carried = []
        elif len(self._picks) >= MAX_PICKS:
            self.lbl_status.setText(f"한 번에 {MAX_PICKS}장까지 고를 수 있습니다")
            self._refill_multis()
            return False
        else:
            self._picks.append(image_id)
        self._mark_picks()
        if self._picks and self._tab() == "grid":
            self.lbl_status.setText(f"{len(self._picks)}장 골랐습니다 — [Multi]를 누르면 고른 사진만 고른 차례대로 "
                                    "나옵니다 (다시 클릭하면 빠집니다)")
        elif self._picks:
            self.lbl_status.setText(f"{len(self._picks)}장 골랐습니다 — 고른 차례대로 나옵니다 (다시 클릭하면 빠집니다)")
        self._refill_multis()
        return True

    def _click_pick(self, image_id: int) -> None:
        """A plain click on a photo of the strip. The photos selected (numbered, framed in yellow) are one
        selection for every page (0.13.81): a photo on screen clicked is let go — from every page — and a
        photo not selected joins it. On Simple the view follows the clicks: a photo not picked joins it as
        the selected cell, a picked one leaves it, and the layout fits the number picked (1 · 2 · 4 · 6 · 9 ·
        16). On Detail (``_click_detail``) the photo shown is let go — the one selected in its place large,
        none left: Detail empty — and another photo clicked goes to Simple with the two side by side
        (``_detail_to_simple``). On 3D another photo clicked joins the 3D — each on its own eye
        (``_click_3d``, 0.13.39), one in 3D leaves it. The last picked photo clicked again: nothing picked —
        nothing on any page, nothing selected in the list either (``_show_nothing``; Simple: 0.13.69)."""
        if self._tab() == "all":
            self._click_detail(image_id)
            return
        if self._tab() in ("3d", "3d2"):
            self._click_3d(image_id)
            return
        if self._tab() != "multi":
            self._select_from_multi(image_id)
            return
        before = list(self._picks)
        if not self._toggle_pick(image_id, add_to_shown=True):
            return                                     # (as many as fit are picked already)
        if image_id in self._picks:
            target = image_id
        elif self.current is not None and self.current["id"] in self._picks:
            target = self.current["id"]
        elif self._picks:                              # the selected photo left: the one in its place
            target = self._picks[min(before.index(image_id), len(self._picks) - 1)]
        else:
            target = None
        if target is not None and (self.current is None or self.current["id"] != target
                                   or self.thumbs.currentRow() < 0):    # (from the empty page: selected again)
            self._select_from_multi(target)
        n = len(self._picks)
        if not n and self._blank_simple():             # the last one let go: nothing picked, nothing shown —
            self._show_nothing()                       # on Detail · 3D either (0.13.81; from Multi: Simple lit)
            self.lbl_status.setText(f"선택을 모두 해제했습니다 — {self.BLANK_SIMPLE} · [Simple]: 최신 OD | OS")
            return
        name = "Multi" if self._split_via == MULTI else "Simple"
        if not self._own_picks():
            self.lbl_status.setText(self.SIMPLE_HINT if n else self.MULTI_ALL_HINT)
        else:
            self.lbl_status.setText(f"{name} {n}장 고정 — 사진을 클릭하면 더하고, 다시 클릭하면 뺍니다 · "
                                    "큰 사진을 더블클릭: 크게 보기 (Detail)")

    def _click_detail(self, image_id: int) -> None:
        """Detail, a plain click on the photo list (0.13.81 — the photo large is one of the photos selected).
        The photo shown, selected: let go, on every page — the photo selected in its place large; none left:
        nothing selected, Detail empty (``_show_nothing``; before, it stayed large, and a click on it again did
        nothing). The photo shown, not selected: selected. Detail empty: the photo clicked large, selected.
        Another photo: Simple with the two side by side (``_detail_to_simple``)."""
        cur = self.current["id"] if self.current is not None else None
        if cur is not None and cur != image_id:
            self._detail_to_simple(image_id)
            return
        if cur is not None and image_id in self._picks:
            before = list(self._picks)
            self._toggle_pick(image_id)
            n = len(self._picks)
            if not n:
                self._show_nothing()
                self.lbl_status.setText(f"선택을 모두 해제했습니다 — {self.BLANK_DETAIL} · [Simple]: 최신 OD | OS")
                return
            self._select_from_multi(self._picks[min(before.index(image_id), n - 1)])
            self.lbl_status.setText(f"선택을 해제했습니다 — {n}장 고른 상태 · 크게: 그 자리의 사진 (다시 클릭하면 빠집니다)")
            return
        if cur is None and image_id in self._picks:
            pass                                       # (Detail empty, the photo selected already: shown, still
                                                       #  selected — before, the click let it go, 극한 테스트)
        elif not self._toggle_pick(image_id, add_to_shown=True):
            return                                     # (as many as fit are picked already)
        self._select_from_multi(image_id)
        self.lbl_status.setText(f"Detail — {len(self._picks)}장 고른 상태 · 다시 클릭하면 빠집니다 · "
                                "다른 사진을 클릭: Simple에서 함께 보기")

    def _click_3d(self, image_id: int) -> None:
        """3D, and a photo of the list clicked (0.13.39): it joins the photos in 3D, each on its own eye
        (여러 장 3D, up to MAX_3D), and the photos selected if it was not one of them — a photo that is there
        already leaves the 3D and is let go, on every page (0.13.81; one left: the 3D view of that one). The
        one photo in 3D let go (0.13.81 — before, it stayed): the photo selected in its place in 3D; none left:
        nothing selected, the 3D eye without a photo (``_show_nothing``). The other photos selected stay so
        (before 0.13.81 a photo joining let them go). A double click (``_to_simple``) shows the photos selected
        on Simple."""
        if self._tab() == "3d2":
            shown = list(self.pair3d.image_ids)
        else:
            shown = [self.current["id"]] if self.current is not None else []
        if image_id in shown:
            ids = [i for i in shown if i != image_id]
        elif len(shown) >= MAX_3D:
            self.lbl_status.setText(f"3D로는 한 번에 {MAX_3D}장까지 볼 수 있습니다")
            return
        else:
            ids = shown + [image_id]
        pre = self._pick_pre                  # (the click may begin a double click: ``_open_photo``)
        before = (list(self._picks), self._multi_auto, list(self._default_picks), list(self._carried))
        picks = list(self._picks)
        if image_id in shown:                 # let go — from the photos selected, too
            k = picks.index(image_id) if image_id in picks else 0
            if image_id in picks:
                picks.remove(image_id)
            if not ids and picks:             # the one photo in 3D let go: the one selected in its place
                ids = [picks[min(k, len(picks) - 1)]]
        elif image_id not in picks:
            if picks and picks == self._default_picks:
                self._carried = list(self._default_picks)   # (as a click on Simple: the two shown stay beside it)
            picks.append(image_id)
        for i in ids:                         # (the photos in 3D are selected)
            if i not in picks:
                picks.append(i)
        if picks[MAX_PICKS:]:
            self.lbl_status.setText(f"한 번에 {MAX_PICKS}장까지 고를 수 있습니다")
            return
        self._picks, self._multi_auto = picks, True
        self._carried = [i for i in self._carried if i in picks]
        if self._picks != self._default_picks:
            self._default_picks = []
        if not ids:                           # none left: nothing selected — nothing on any page
            if self._tab() == "3d2":
                self._go("3d")
            self._show_nothing()
            self._pick_pre = pre
            self.lbl_status.setText(f"선택을 모두 해제했습니다 — {self.BLANK_3D} · 더블클릭: 사진 보기 (Simple)")
            return
        if len(ids) >= 2:
            if not self._open_pair3d(ids):        # (a photo could not be read: as it was)
                self._picks, self._multi_auto, self._default_picks, self._carried = before
                return
        self._mark_picks()
        self._fit_multi_count()
        keep = self.current["id"] if self.current is not None else None
        self._select_from_multi(image_id if image_id in ids else keep if keep in ids else ids[0])
        if len(ids) == 1:
            self._go("3d")
        self._pick_pre = pre                  # (another view came up: kept for the double click all the same)
        self.lbl_status.setText(f"3D {len(ids)}장 — 사진을 클릭하면 더하고, 다시 클릭하면 뺍니다 · "
                                "더블클릭: 3D를 끝내고 사진 보기 (Simple)")

    def _detail_to_simple(self, image_id: int) -> None:
        """Detail, and another photo of the list clicked: not that photo large, but Simple picking
        several — the photos pinned before (if any), the one that was large and the one clicked, the
        clicked one selected. More clicks add and take out, as ever on Simple."""
        pre = self._pick_pre                  # (the click may begin a double click: ``_open_photo``)
        # the photos selected stay — Simple's newest OD | OS too (0.13.81: they are numbered ① ②, selected as
        # any; before, they were let go here without a click on them)
        picks = list(self._picks)
        if picks and picks == self._default_picks:
            self._carried = list(self._default_picks)    # (as a click on Simple: the two shown stay beside it)
        for iid in (self.current["id"], image_id):
            if iid not in picks and len(picks) < MAX_PICKS:
                picks.append(iid)
        self._picks, self._default_picks, self._multi_auto = picks, [], True
        self._split_via = SIMPLE
        self._mark_picks()
        self.open_picks()
        if image_id in self._picks:
            self._select_from_multi(image_id)
        self._pick_pre = pre                  # (another view came up: kept for the double click all the same)
        self.lbl_status.setText(f"Simple {len(picks)}장 — 사진을 클릭하면 더하고, 다시 클릭하면 뺍니다 · "
                                "큰 사진을 더블클릭: 크게 보기 (Detail)")

    MULTI_ALL_HINT = "모든 사진 · 사진 목록에서 사진을 클릭하면 고른 사진만 모아 봅니다 (다시 클릭하면 빠집니다)"

    def clear_picks(self) -> None:
        """[선택 해제] · 전체 선택 해제: nothing selected — on every page (``_show_nothing``, 0.13.81: Simple's page,
        Detail and 3D empty; before, the newest OD | OS came back, numbered ① ②: 선택 해제 left two photos
        selected). [Simple] puts the newest OD | OS up again."""
        self._per_photo, self._pick_pre = {}, None
        if self._grid_mode():                 # (16장 보기 · Multi: with none picked, all the photos)
            self._picks, self._default_picks, self._carried, self._multi_auto = [], [], [], True
            self._mark_picks()
            self._refill_multis()
            self._sync_views()
            self.lbl_status.setText(self.MULTI_ALL_HINT)
            return
        self._show_nothing()
        self.lbl_status.setText(f"선택을 모두 해제했습니다 — {self.BLANK_SIMPLE} · [Simple]: 최신 OD | OS")

    def _clear_grid_picks(self) -> None:
        """[선택 해제] on Multi (16장 보기): nothing picked; Multi stays on screen."""
        self._picks, self._per_photo, self._pick_pre = [], {}, None
        self._multi_auto = True
        self._mark_picks()
        self._fit_multi_count()
        self.lbl_status.setText("고른 사진을 모두 해제했습니다")

    def _fit_multi_count(self) -> None:
        """The Simple page is split for the photos picked (1 · 2 · 4 · 6 · 9 · 16), with none picked
        for the photos of the list unless 화면 분할 was chosen by hand — without refilling it."""
        ids = self._view_ids()
        if ids:
            self.multi.set_count(MultiView.fit(len(ids)), quiet=True)
        elif self._multi_auto:
            self.multi.set_count(MultiView.fit(max(1, self.thumbs.count())), quiet=True)

    def _refill_multis(self) -> None:
        """The photos of Simple · Multi changed: the page is split for them and filled again when on screen."""
        self._fit_multi_count()
        if self._tab() == "multi":
            self._fill_multi()
        elif self._tab() == "3d2":
            # 여러 장 3D: a photo shown there was taken out (or Simple's two changed) — the eyes show the
            # photos picked now (fewer than two: back to the photos)
            ids, shown = self._picked_ids(), self.pair3d.image_ids
            if ids[:len(shown)] != shown or (len(shown) == 2 and ids != shown):
                if not self._open_pair3d(ids if len(ids) != 2 else None):
                    # leave the 3D page first: open_picks() comes back here, and with the page still
                    # on screen it asked for the 3D again, and again (RecursionError, the page stuck)
                    self._go("multi")
                    self.open_picks()

    def _on_multi_layout(self, _n: int) -> None:
        """화면 분할 chosen by hand: with nothing picked, consecutive photos from the shown one (VK-2)."""
        if not self._picks:
            self._multi_auto = False
        self._fill_multi()

    def open_picks(self) -> None:
        """The 다중 보기 page with the photos picked as they are ([Multi], back from Detail · 3D …), one
        cell each (the photo on screen selected if it is one of them, else the first) — with none
        picked all the photos of the list, as many to a screen as 화면 분할 says. Each cell's photo is
        processed on its own. Simple's or Multi's page, as ``_split_via`` says."""
        n = len(self._picks)
        if n and (self.current is None or self.current["id"] not in self._picks):
            self._select_from_multi(self._picks[0])
        self._refill_multis()
        self._go("multi")                     # -> _on_tab -> _fill_multi (unless it is on screen: filled)
        self._sync_views()
        back = " · 다시 [Multi]: 16장 보기로" if self._split_via == MULTI else ""
        self.lbl_status.setText(f"고른 사진 {n}장 — 칸을 누르면 그 사진만 보정됩니다 (밝기·대비·Red-free·선명하게 …)"
                                f"{back}" if n else
                                f"Simple — {self.BLANK_SIMPLE} · [Simple]: 최신 OD | OS" if self._blank_simple()
                                else self.MULTI_ALL_HINT)

    def _mark_picks(self) -> None:
        """The photos picked are framed in the photo list and on Multi, with their pick number."""
        own = self._numbered()
        for i in range(self.thumbs.count()):
            it = self.thumbs.item(i)
            iid = it.data(Qt.ItemDataRole.UserRole)
            # pinned: its number · Simple's newest OD | OS (nothing pinned): framed only
            it.setData(PICK_ROLE, 0 if iid not in self._picks else
                       self._picks.index(iid) + 1 if own else SHOWN)
        self.grid.set_picks(self._picks)
        self._mark_books()
        self._sync_picks_ui()

    def _sync_picks_ui(self) -> None:
        n = len(self._picks)
        pinned = n if self._own_picks() else 0         # (Simple's newest OD | OS are not pinned)
        self.btn_clear_picks.setVisible(pinned > 0)
        ready, mixed = self._montage_ready()
        act = self.acts["montage"]
        if not hasattr(self, "_montage_tip"):
            self._montage_tip = act.toolTip()
        act.setEnabled(ready)
        act.setToolTip(self._montage_tip + ("\n— 지금은 꺼짐: 고른 사진에 오른쪽 눈과 왼쪽 눈이 섞여 있습니다 "
                                            "(같은 눈의 사진만 고르세요)" if mixed else ""))
        if hasattr(self, "lbl_grid_picks"):    # (built after the first call)
            self.lbl_grid_picks.setText(f"{n}장 선택 — [Multi]: 고른 사진만 보기" if n else "")
            self.lbl_grid_picks.setVisible(n > 0)
            self.btn_grid_clear.setVisible(n > 0)

    def _montage_ready(self) -> tuple[bool, bool]:
        """``(ready, mixed)``: [Montage] can make one picture of the photos picked — two or more, none of the
        other eye — and whether they mix the two eyes (0.13.55: then [Montage] is off and the photo's menu has
        no Montage line; before, Simple's OD | OS made it say only "오른쪽 눈과 왼쪽 눈 사진이 섞여 있습니다", and
        in the menu it stood where Glaucoma… is)."""
        if len(self._picks) < 2:
            return False, False
        eyes = {r["laterality"] for r in (self.db.get_image(i) for i in self._picks) if r is not None}
        mixed = len(eyes & {"OD", "OS"}) > 1
        return not mixed, mixed

    @staticmethod
    def _toned(src: np.ndarray, st: dict) -> np.ndarray:
        """``imaging.tone`` with a saved processing state (see ``_snapshot``), on a picture that has
        been through that state's channel filter already (``_prepared``)."""
        return imaging.tone(src, brightness=st.get("bright", 0) / 200.0, contrast=st.get("contrast", 100) / 100.0,
                            gamma=st.get("gamma", 100) / 100.0, invert=st.get("invert", False),
                            auto=st.get("auto", False), levels=tuple(st.get("levels", (0, 255))))

    def _prepared(self, key: tuple, rgb: np.ndarray, ops, channel: str, row=None) -> np.ndarray:
        """``rgb`` with the processing steps ``ops`` and through the channel filter ``channel`` — kept
        under ``key`` (which photo, which part of it, at which size) for the next adjustments: 감마 · 대비 ·
        밝기 only re-map the tones of this, so a drag on them does not run Red-free's filter (or 선명하게 …)
        over the photo again at every step (a 25-megapixel photo: ~1.5 s each time, before 0.13.28).
        ``row``: the photo ``rgb`` is (or is reduced from) — 모의 AF is worked out with its camera, disc and
        fovea; a photo it cannot be made of (not a colour photo) stays as it is."""
        ops = tuple(ops)
        if channel == "af":
            if row is None or not pseudo_af.can_make(rgb, row["modality"]):
                channel = "rgb"
            else:
                key = key + self._af_key(row)    # (the disc or the macula marked again: worked out again)
        if not ops and channel == "rgb":
            return rgb
        k = (key, ops, channel)
        out = self._prepared_cache.get(k)
        if out is not None:
            self._prepared_cache.move_to_end(k)
            return out
        rgb = np.ascontiguousarray(rgb)
        src = imaging.apply_ops(rgb, ops) if ops else rgb
        out = self._pseudo_af(row, src) if channel == "af" else imaging.channel_image(src, channel)
        self._prepared_cache[k] = out
        size = sum(a.nbytes for a in self._prepared_cache.values())
        while size > PREPARED_KEEP and len(self._prepared_cache) > 1:
            size -= self._prepared_cache.popitem(last=False)[1].nbytes
        return out

    def _af_key(self, row) -> tuple:
        """What a photo's 모의 AF is worked out with: its camera and its marks (as on screen now)."""
        cam = self._photo_camera(row)
        _, disc, fovea = self._marks_of(row)
        return (None if cam is None else (cam.cx, cam.cy, cam.r, cam.fov_deg, cam.fov_type, cam.projection),
                disc, fovea, row["laterality"], self._by_hand(row, "disc"))

    def _pseudo_af(self, row, rgb: np.ndarray) -> np.ndarray:
        """모의 AF of the photo ``row`` — ``rgb`` is it (with its processing steps) or it reduced — with
        what it is written on it (``af_labelled``)."""
        cam = self._photo_camera(row)
        _, disc, fovea = self._marks_of(row)
        size = (row["width"], row["height"]) if row["width"] and row["height"] else None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            out = pseudo_af.for_photo(rgb, cam, disc, fovea, size, laterality=row["laterality"],
                                      sure=self._by_hand(row, "disc"))
        finally:
            QApplication.restoreOverrideCursor()
        return af_labelled(out)

    def _af_off(self) -> None:
        """설정 → 모의 자가형광 단추 turned off: no photo stays a 모의 AF (nor comes back as one with Ctrl+Z)."""
        def plain(st: dict) -> None:
            if st.get("channel") == "af":
                st["channel"] = "rgb"

        for saved in self._per_photo.values():
            plain(saved.get("state", {}))
            for st in saved.get("history") or ():
                plain(st)
        for st in self._history:
            plain(st)
        if self._channel == "af":
            self._channel = "rgb"
            self._apply_adjust()

    def _photo_state(self, image_id: int) -> dict:
        """Processing of a picked photo: live for the one on screen, saved for the others."""
        if self.current is not None and self.current["id"] == image_id:
            return self._snapshot()
        return self._per_photo.get(image_id, {}).get("state", {})

    def _load_state(self, st: dict, history: list | None = None) -> None:
        """Put a saved processing state on the toolbar without redrawing (the caller shows the photo)."""
        sliders = (self.s_bright, self.s_contrast, self.s_gamma)
        for w in sliders:
            w.blockSignals(True)
        self._ops = list(st.get("ops", []))
        self._levels = tuple(st.get("levels", (0, 255)))
        self.s_bright.setValue(st.get("bright", 0))
        self.s_contrast.setValue(st.get("contrast", 100))
        self.s_gamma.setValue(st.get("gamma", 100))
        self._channel = st.get("channel", "rgb")
        self._auto = st.get("auto", False)
        self._invert = st.get("invert", False)
        self._history = list(history or [])
        for w in sliders:
            w.blockSignals(False)
        for pop in (self.pop_gamma, self.pop_contrast, self.pop_bright):
            pop._show(pop.slider.value())

    def _fit_banner(self) -> None:
        """The patient in the status bar: as wide as its text, at most a third of the window. The
        view icons in the menu bar: the whole room right of the menus (so they start beside them)."""
        if not hasattr(self, "top_w") or self._banner_busy:
            return
        cap = max(160, self.width() // 3)
        if self.banner.cap != cap:
            self.banner.cap = cap
            self.banner.updateGeometry()
        if not self._line_in_menubar:
            return
        mb = self.menuBar()
        acts = [a for a in mb.actions() if a.isVisible()]
        menus = mb.actionGeometry(acts[-1]).right() if acts else 0
        w = max(200, mb.width() - menus - 24)
        if self.top_w.want != w:
            self.top_w.want = w              # the menu bar lays its corner out by the size hint
            self.top_w.updateGeometry()
            mb.updateGeometry()
            # lay the corner out again now. The nudge resizes the menu bar, which calls this again
            # from the event filter with one pixel more room: without the guard a line cut to the
            # room (a narrow window, a long name, wider fonts on Windows) grew by a pixel each time
            # and never stopped
            self._banner_busy = True
            try:
                mb.resize(mb.width() + 1, mb.height())
                mb.resize(mb.width() - 1, mb.height())
            finally:
                self._banner_busy = False

    def eventFilter(self, obj, e):
        try:
            self.thumbs.viewport()
        except RuntimeError:                  # closing down: the photo list is already gone
            return False
        if obj is self.menuBar() and e.type() == QEvent.Type.Resize:
            self._fit_banner()
        # the menu bar's row is the title bar of the whole screen: a double click on its empty part makes the
        # window small, and once more as it was (_title_double_click)
        if (e.type() == QEvent.Type.MouseButtonDblClick and e.button() == Qt.MouseButton.LeftButton
                and obj in (self.menuBar(), getattr(self, "top_w", None))
                and self._on_title_row(obj, e.position().toPoint())):
            self._title_double_click()
            return True
        if e.type() == QEvent.Type.Resize and obj is getattr(self, "ov_big", None):
            self._place_reanalyse()
        if (e.type() == QEvent.Type.Resize and self._dock_at is not None
                and obj in (getattr(self, "tabs", None), self.thumbs.viewport())):
            QTimer.singleShot(0, self.dock.follow)             # (once the list is where it is now)
        if obj is self.thumbs.viewport() and e.type() == QEvent.Type.Resize and e.size().width() != e.oldSize().width():
            QTimer.singleShot(0, self._fit_thumb_height)       # wider strip: the scroll bar may go
        # Detail: the two enlarged panes keep their places when they change size
        if (getattr(self, "_ov_on", False) and e.type() == QEvent.Type.Resize
                and obj in (self.ov_zoom.viewport(), self.ov_macula.viewport(), self.ov_spot.viewport())):
            QTimer.singleShot(0, self._ov_apply)
            return False
        # Detail: a click (not a drag) on a 의심 부위 frame of the big photo shows that place in its pane
        if (getattr(self, "_ov_on", False) and obj is self.view2d.viewport()
                and e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
                and e.button() == Qt.MouseButton.LeftButton and not e.modifiers()):
            self._spot_click(e)
        # Detail: a double click on the disc of the big photo turns the 시신경 유두 pane to 3D (and back) —
        # anywhere else on it, back where Detail was opened from (as before)
        if (getattr(self, "_ov_on", False) and e.type() == QEvent.Type.MouseButtonDblClick
                and obj is self.view2d.viewport() and e.button() == Qt.MouseButton.LeftButton
                and not e.modifiers() and self._disc_hit(e.position().toPoint())):
            self._set_disc3d(not self._disc3d_on)
            return True
        if obj is self.thumbs.viewport():
            # the wheel over the photo list: the 날짜 책갈피 before / after
            if e.type() == QEvent.Type.Wheel:
                self._wheel_books(e)
                return True
            # 미리 보기: the photos under the mouse grow like the Dock as soon as it is on the list — when
            # it comes onto it (no move needed), moves over it, until it leaves it
            if (e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
                             QEvent.Type.MouseButtonRelease) and e.button() == Qt.MouseButton.LeftButton):
                self._strip_press = e.type() != QEvent.Type.MouseButtonRelease
            if e.type() == QEvent.Type.MouseMove:
                if self._strip_press and e.buttons() & Qt.MouseButton.LeftButton:
                    return True                # (dragged over the photos: the click decides, not the way)
                if not e.buttons() & ~Qt.MouseButton.LeftButton:
                    # (the left button "held" without a press on the list — the double click on the
                    # patient list that opened the patient, say — is the mouse only on it)
                    self._hover_list(e.position().toPoint())
            elif e.type() == QEvent.Type.Enter:
                self._hover_list(e.position().toPoint())
            elif e.type() == QEvent.Type.Leave and not self._photo_menu_up:
                self._hover_list(None)        # (not for the right-click menu: the photos stay grown under it)
        # Ctrl+click on a thumbnail picks the second photo (②) and leaves the shown one alone
        if (e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                         QEvent.Type.MouseButtonDblClick)
                and obj is self.thumbs.viewport()
                and e.button() == Qt.MouseButton.LeftButton
                and e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            item = self.thumbs.itemAt(e.position().toPoint())
            if item is not None and self._strip_click(e, item.data(Qt.ItemDataRole.UserRole)):
                self._pick_second(item.data(Qt.ItemDataRole.UserRole))
            return True
        # Shift+click (0.13.51): every photo from the one clicked last to this one is picked
        if (e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                         QEvent.Type.MouseButtonDblClick)
                and obj is self.thumbs.viewport()
                and e.button() == Qt.MouseButton.LeftButton
                and e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            item = self.thumbs.itemAt(e.position().toPoint())
            if e.type() == QEvent.Type.MouseButtonPress and item is not None:
                self.thumbs.setFocus(Qt.FocusReason.MouseFocusReason)
                self.pick_range(item.data(Qt.ItemDataRole.UserRole))
            return True
        # plain click = the photo above (Simple: in its eye's place · Multi: it joins / leaves, numbered ·
        # Detail · 3D: shown there). A double click is that one click, nothing more (0.13.88: Detail is
        # a double click on the big photo of Simple · Multi only — on the list, the second click of a
        # double click took a photo just picked out again, or opened Detail unasked). 0.13.94: a photo picked and
        # clicked again to let it go is two clicks, also within the system's double click time (``_strip_click``)
        if (e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                         QEvent.Type.MouseButtonDblClick)
                and obj is self.thumbs.viewport()
                and e.button() == Qt.MouseButton.LeftButton
                and not e.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier)):
            item = self.thumbs.itemAt(e.position().toPoint())
            if item is None:
                return super().eventFilter(obj, e)
            iid = item.data(Qt.ItemDataRole.UserRole)
            if self._strip_click(e, iid):
                self.thumbs.setFocus(Qt.FocusReason.MouseFocusReason)   # (Delete · Ctrl+A are the list's now)
                self._pick_anchor = iid
                self._press_photo(iid)
            return True
        return super().eventFilter(obj, e)

    DOUBLE_MS = DOUBLE_MS                    # two presses closer than this on one photo: a double click

    def _strip_click(self, e, image_id: int) -> bool:
        """The left button went down on that photo of the list: is it a click of its own? The second press of a
        double click is not. Qt calls every press within the system's double click time one (Windows: 500 ms),
        so a photo picked and soon clicked again to let it go stayed picked, now and then (0.13.94): only a press
        within ``DOUBLE_MS`` of the last, on the same photo, is one. The second press of a double click begun
        elsewhere (a button of a window that closed over the list, say) is none, as before. (By the times of the
        events: a click that waited while the program was busy is judged by when it was made.)"""
        if e.type() not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            return False
        last, at = self._strip_down
        if e.type() == QEvent.Type.MouseButtonDblClick:
            since = e.timestamp() - at
            if last is None or since >= QApplication.doubleClickInterval() or (
                    image_id == last and since < self.DOUBLE_MS):
                return False
        self._strip_down = (image_id, e.timestamp())
        return True

    def _press_photo(self, image_id: int, stay: bool = False) -> None:
        """A plain click on a photo of the strip (``_click_pick``) — on Multi (16장 보기, ``stay``)
        it is picked or taken out there. The double click it may begin takes it back
        (``_open_photo``)."""
        self._pick_pre = (image_id, list(self._picks), self._multi_auto, time.monotonic(),
                          list(self._default_picks), self.current["id"] if self.current is not None else None)
        if stay:
            self._toggle_pick(image_id)
        else:
            self._click_pick(image_id)        # (미리 보기 stays: the row is grown while the mouse is on it)

    def _open_photo(self, image_id: int) -> None:
        """A double click on a photo of 16장 보기 (0.13.88: no longer of the strip — there a double click is
        its first click only; Detail is a double click on the big photo of Simple · Multi): on Simple the
        photo large (Detail) — on Detail another photo large there (its first click went to Simple: taken
        back), the photo shown itself Simple; anywhere else (3D, 16장 보기, Multi) Simple, as a double click
        on the view."""
        tab = self._tab()
        pre = self._pick_pre
        # (only the click of this double click: a click on the same photo a while ago stays done)
        recent = pre is not None and time.monotonic() - pre[3] <= QApplication.doubleClickInterval() / 1000.0 + 0.2
        if recent and pre[0] == image_id and (pre[1], pre[2]) != (self._picks, self._multi_auto):
            self._picks, self._multi_auto = list(pre[1]), pre[2]   # the first click of the double click
            self._default_picks = list(pre[4])                     # (Detail: the photo shown let go — 0.13.69)
            self._mark_picks()
            self._fit_multi_count()
        self._pick_pre = None
        if tab == "all":
            was = pre[5] if recent and pre[0] == image_id and len(pre) > 5 else image_id
            if was is None:
                self.open_large(image_id)     # (Detail empty: its first click put it up large — there it stays)
                return
            if was in self._picks and (self.current is None or self.current["id"] != was):
                self._select_from_multi(was)  # (its first click let the photo large go: it is the selected one)
            self._to_simple()
            return
        if tab in ("grid", "3d", "3d2"):          # (3D: with the photos that were in 3D before the click)
            if self.current is None and not self._picks:
                self._select_from_multi(image_id)  # (nothing selected: the photo double clicked is one to show —
            self._to_simple()                     #  before, the double click did nothing, 극한 테스트)
        elif tab == "multi" and self._split_via == MULTI:
            self.show_simple()                # (Multi: Simple, as a double click on one of its cells)
        else:
            self.open_large(image_id)

    def _pick_second(self, image_id: int) -> None:
        """Ctrl+click: toggle ``image_id`` as the second photo next to the shown one."""
        if self.current is None or image_id == self.current["id"]:
            return
        if self.compare is not None and self.compare["id"] == image_id:
            self.compare = None
            self._mark_pair()
            self.lbl_status.setText("두 번째 사진 선택을 해제했습니다")
            return
        self._set_compare(image_id)

    def _mark_pair(self) -> None:
        """Show the second picked photo in the strip: ② and an amber background."""
        cid = self.compare["id"] if self.compare is not None else None
        for i in range(self.thumbs.count()):
            it = self.thumbs.item(i)
            second = cid is not None and it.data(Qt.ItemDataRole.UserRole) == cid
            base = it.data(THUMB_TEXT) or it.text()
            it.setText(f"② {base}" if second else base)
            it.setData(SECOND_ROLE, second)
            it.setData(Qt.ItemDataRole.BackgroundRole, QBrush(SECOND_PICK) if second else None)
        self.grid.set_second(cid)

    def _thumb_menu(self, pos) -> None:
        item = self.thumbs.itemAt(pos)
        if item:
            self._photo_menu(item.data(Qt.ItemDataRole.UserRole), self.thumbs.viewport().mapToGlobal(pos))

    def _photo_menu(self, iid: int, global_pos) -> None:
        """Right click on a photo of the strip or of 16장 보기. The photos grown under the mouse (미리 보기)
        stay as they are while the menu is open (0.13.41: they shrank back under it); when it closes they
        follow the mouse again, or shrink if it is no longer on the list."""
        self._photo_menu_up = True
        try:
            self._build_photo_menu(iid).exec(global_pos)
        finally:
            self._photo_menu_up = False
            self._hover_list(self._mouse_on_list())

    def _build_photo_menu(self, iid: int) -> QMenu:
        """The photo's menu (0.13.41: one short list, no sub-menus): 삭제 · 수정 · 내보내기 · DICOM 전송, then
        전체 선택 해제 · Montage · Glaucoma · 환자 설명 · Report. What it no longer has (스테레오 · 시간별 ·
        변화 지도 · 시야 시뮬레이션 · ② 사진) is in the 분석 · 환자 설명 menus; 다시 분석 is the picture
        button on Detail's big photo."""
        menu = QMenu(self)
        self._fill_photo_menu(menu, iid)
        return menu

    def _fill_photo_menu(self, menu: QMenu, iid: int) -> None:
        """The lines of a photo's menu — the same in the photo list, 16장 보기 and on a large photo of
        Simple · Multi (0.13.43: one menu, with its small pictures)."""
        menu.setToolTipsVisible(True)
        multi = self._multi_picks()
        pinned = multi if self._own_picks() else []
        cur = self.current["id"] if self.current else None
        # 0.13.89: 삭제 · 수정 · 내보내기 · DICOM 전송 · 옮기기 · ★ ask which photos they are for — 이 사진만 · 고른 사진
        # N장 · 전체 N장 (``_ask_scope``) — where the list gives a choice; the lines carry no count any more
        # (0.13.49 – 0.13.85: the photos picked by hand when this was one of them, the count in the line)
        which = " (이 사진만 · 고른 사진 · 전체 중에서 고릅니다)" if len(self._scope_options(iid)) >= 2 else ""
        row = self.db.get_image(iid)
        starred = row is not None and self._starred(row)
        menu.addAction(line_icon("annot_clear"), "삭제…", lambda: self._remove_asked(iid)).setToolTip(
            "지운 사진(휴지통)으로 보냅니다 — 파일 → 지운 사진에서 복원 (원본 파일은 지우지 않습니다) · 사진 목록에서 Delete: 고른 사진"
            + which)
        menu.addAction(line_icon("edit"), "수정…", lambda: (self._show_image(iid), self._edit_image_asked(iid))).setToolTip(
            "사진 정보 수정 · 환자 지정" + which)
        menu.addAction(line_icon("save"), "내보내기…", lambda: self._with_scope(
            iid, "내보내기", "어느 사진을 내보낼까요?", lambda ids: self.export_photos(ids),
            info="형식 · 파일 이름 · 폴더는 설정 → 일반 → 내보내기")).setToolTip(
            "사진 파일로 저장 — 형식 · 파일 이름 · 폴더는 설정 → 일반 → 내보내기" + which)
        menu.addAction(line_icon("import"), "DICOM 전송…", lambda: self._with_scope(
            iid, "DICOM 전송", "어느 사진을 PACS로 보낼까요?", lambda ids: self.dicom_send("ids", ids=ids))).setToolTip(
            "PACS로 보냅니다" + which)
        menu.addAction(line_icon("patient_move"), "다른 환자로 옮기기…", lambda: self._with_scope(
            iid, "다른 환자로 옮기기", "어느 사진을 다른 환자에게 옮길까요?", lambda ids: self.move_photos(ids))).setToolTip(
            "환자를 잘못 넣고 찍은 사진을 맞는 환자에게 옮깁니다" + which)
        menu.addAction(line_icon("star"), "즐겨찾기 해제" if starred else "즐겨찾기", lambda: self._with_scope(
            iid, "즐겨찾기 해제" if starred else "즐겨찾기",
            "어느 사진의 즐겨찾기(★)를 해제할까요?" if starred else "어느 사진을 즐겨찾기(★)로 표시할까요?",
            lambda ids, on=not starred: self.toggle_star(ids, on))).setToolTip(
            "대표 사진으로 표시합니다 — 사진 목록 오른쪽 위 [★만]으로 표시한 사진만 봅니다" + which)
        menu.addSeparator()
        clear = menu.addAction(line_icon("undo"), "전체 선택 해제",
                               lambda: self._clear_grid_picks() if self._tab() == "grid" else self.clear_picks())
        clear.setEnabled(bool(pinned))
        clear.setToolTip("고른 사진을 모두 해제합니다")
        # (0.13.55) Glaucoma… before Montage: always in the same place, however many photos are picked — the
        # Montage line that came before it with two picked was taken for it (and said the eyes were mixed)
        menu.addAction(line_icon("glaucoma"), "Glaucoma…", lambda: self.open_glaucoma(first_id=iid)).setToolTip(
            "녹내장 분석 — 이 사진 한 장으로 (같은 눈의 사진을 한 장 더 골라 두었으면 스테레오 · 경과 비교도 함께)")
        if len(multi) >= 2 and self._montage_ready()[0]:
            menu.addAction(line_icon("montage"), f"Montage ({len(multi)}장)…", lambda: self.open_montage()).setToolTip(
                "고른 사진을 한 장으로 합칩니다 (몽타주)")
        row = self.db.get_image(iid)
        if row is not None and self._montage_definition(row):
            menu.addAction(line_icon("montage"), "Montage 다시 편집…", lambda: self.edit_montage(iid))
        menu.addAction(line_icon("eye3d"), "3D", lambda: self._cell_3d(iid)).setToolTip("이 사진을 3D 안구로")
        ids = self._picked_ids()
        if len(ids) >= 2 and iid in ids:
            n = min(len(ids), MAX_3D)
            menu.addAction(line_icon("eye3d"), f"3D ({n}장)", lambda: self._cell_3d(iid, ids)).setToolTip(
                "화면의 사진을 각각 3D 안구로 나란히")
        menu.addAction(line_icon("explain"), "환자 설명", lambda: (self._show_image(iid) if iid != cur else None,
                                                             self.open_explain_mode())).setToolTip("진료실 설명 모드 (화면 전체 · F5)")
        menu.addAction(line_icon("print"), "Report…", lambda: self.open_handout(iid)).setToolTip(
            "환자용 한 장 요약 — 사진 + 표시한 곳 + 질환 설명 그림 + 의사 메모를 한 장으로 (PDF · 인쇄)")

    def export_photos(self, ids: list[int] | None = None, dest: str | None = None) -> list[Path]:
        """내보내기: the photos ``ids`` (default: the one on screen) written as picture files, as taken —
        in the format, under the name and into the folder of 설정 → 일반 → 내보내기. Without a folder
        there (or when it is gone) Windows' own window asks: where to save one photo, or the folder for
        several. ``dest``: that folder (or, for one photo, the file) without asking. Returns the files."""
        if ids is None:
            ids = [self.current["id"]] if self.current is not None else []
        rows = [r for r in (self.db.get_image(i) for i in ids) if r is not None]
        if not rows:
            self.lbl_status.setText("내보낼 사진이 없습니다")
            return []
        key = exportphoto.fmt_key(self.settings.export_format)
        end = exportphoto.ending(key)

        def stem(row) -> str:
            patient = self.db.get_patient(row["patient_ref"]) if row["patient_ref"] is not None else None
            return exportphoto.file_stem(self.settings.export_name, exportphoto.values(row, patient))

        folder, one_file = None, None
        if dest is not None:
            if len(rows) == 1 and Path(dest).suffix:
                one_file = Path(dest)
            else:
                folder = Path(dest)
        elif self.settings.export_dir and Path(self.settings.export_dir).is_dir():
            folder = Path(self.settings.export_dir)
        else:
            start = self._export_last or str(Path.home() / "Documents")
            if len(rows) == 1:
                filters = [f"{f[0]} (*{f[2]})" for f in exportphoto.FORMATS.values()]
                path, _ = QFileDialog.getSaveFileName(
                    self._dialog_parent(), "내보내기", str(Path(start) / f"{stem(rows[0])}{end}"),
                    ";;".join(filters), filters[list(exportphoto.FORMATS).index(key)])
                if not path:
                    return []
                one_file = Path(path) if Path(path).suffix else Path(path + end)
                self._export_last = str(one_file.parent)
            else:
                path = QFileDialog.getExistingDirectory(self._dialog_parent(), f"내보내기 — {len(rows)}장을 저장할 폴더", start)
                if not path:
                    return []
                folder = Path(path)
                self._export_last = path
        done, failed = [], 0
        for row in rows:
            rgb = self._load(row)
            if rgb is None:
                failed += 1
                continue
            try:
                if one_file is not None:
                    done.append(exportphoto.save(rgb, one_file))          # (the format: by the ending chosen)
                else:
                    done.append(exportphoto.save(rgb, exportphoto.free_path(folder, stem(row), end), key))
            except (OSError, ValueError) as exc:
                failed += 1
                errlog.error("내보내기: %s", type(exc).__name__, exc_info=exc)
        if done:
            self._log_activity("내보내기", rows[0], len(done), str(done[0].parent)
                               + (f" · 실패 {failed}장" if failed else ""))
            where = str(done[0]) if len(done) == 1 else f"{done[0].parent} ({len(done)}장)"
            self.lbl_status.setText(f"내보냈습니다: {where}" + (f" — {failed}장은 저장하지 못했습니다" if failed else ""))
        else:
            self.lbl_status.setText("내보내지 못했습니다 — 폴더에 쓸 수 있는지 확인하세요 (설정 → 일반 → 내보내기)")
        return done

    def _cell_menu(self, iid: int, menu: QMenu) -> None:
        """Right click on a photo of Simple · Multi (the cell is selected by it): what the command
        toolbar does with the photos on screen — 3D · Montage · Glaucoma — at the top of the photo's
        own menu, without going down to the toolbar."""
        self._fill_photo_menu(menu, iid)

    def _cell_run(self, iid: int, fn) -> None:
        """``fn`` with the photo ``iid`` as the one being looked at."""
        if self.current is None or self.current["id"] != iid:
            self._select_from_multi(iid)
        fn()

    def _cell_3d(self, iid: int, ids: list[int] | None = None) -> None:
        """The cell's photo on the 3D eye — or, with ``ids``, each of them on its own eye (여러 장 3D)."""
        if self.current is None or self.current["id"] != iid:
            self._select_from_multi(iid)
        if ids and len(ids) >= 2 and self._open_pair3d(ids[:MAX_3D]):
            return
        self._go("3d")

    # =====================================================================
    # image display
    # =====================================================================
    @staticmethod
    def _image_path(row) -> str | None:
        path = row["display_path"] or row["file_path"]
        if not path or not os.path.exists(path):
            alt = row["original_path"]
            path = alt if alt and os.path.exists(alt) else None
        return path

    def _load(self, row) -> np.ndarray | None:
        if row["id"] in self._cache:
            self._cache.move_to_end(row["id"])
            return self._cache[row["id"]]
        rgb = self._preloader.take(row["id"])          # (being read ahead: that reading, not a second one)
        if rgb is None:
            path = self._image_path(row)
            if path is None:
                return None
            try:
                rgb = imaging.load_rgb(path)
            except Exception as exc:
                self.lbl_status.setText(f"영상을 열 수 없음: {exc}")
                return None
        self._cache_put(row["id"], rgb)
        return rgb

    CACHE_PHOTOS, CACHE_BYTES = 16, 640 * 1024 * 1024    # photos kept read: so many, and no more than this

    def _cache_put(self, image_id: int, rgb: np.ndarray) -> None:
        """(0.13.43: by size — 16 ordinary photos, about 8 of 25 megapixels; before, 6 of any size, so a
        photo picked a moment ago was read from its file again.)"""
        self._cache[image_id] = rgb
        self._cache.move_to_end(image_id)
        while len(self._cache) > 3 and (len(self._cache) > self.CACHE_PHOTOS
                                        or sum(a.nbytes for a in self._cache.values()) > self.CACHE_BYTES):
            self._cache.popitem(last=False)

    def _preload(self, image_id: int | None) -> None:
        """Read a photo ahead on the worker thread (the one the mouse is on in the photo list)."""
        if image_id is None or image_id in self._cache:
            return
        row = self.db.get_image(image_id)
        if row is None:
            return
        if self.remote:
            self._preloader.request(image_id, lambda row=row: self._image_path(row))
            return
        path = self._image_path(row)
        if path is not None:
            self._preloader.request(image_id, path)

    def _preload_neighbours(self) -> None:
        """Read the next and the previous photo of the strip in the background."""
        i = self.thumbs.currentRow()
        if i < 0 or self.current is None:
            return
        for j in (i + 1, i - 1):
            item = self.thumbs.item(j) if 0 <= j < self.thumbs.count() else None
            iid = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
            if iid is None or iid in self._cache:
                continue
            row = self.db.get_image(iid)
            if row is not None and self.remote:
                self._preloader.request(iid, lambda row=row: self._image_path(row))
                continue
            path = self._image_path(row) if row is not None else None
            if path is not None:
                self._preloader.request(iid, path)

    def _on_preloaded(self, image_id: int, rgb, generation: int) -> None:
        if generation != self._preloader.generation or rgb is None or image_id in self._cache:
            return
        self._cache_put(image_id, rgb)
        if self.current is not None and self.current["id"] in self._cache:
            self._cache.move_to_end(self.current["id"])     # the photo on screen stays the newest

    def _clear_image_views(self, *, patient: bool = False) -> None:
        """Remove a photo and its geometry together, including hidden/secondary panels."""
        self._preload_timer.stop()
        self._ov3d_timer.stop()
        self._show.stop()
        self._3d_dirty = False
        for view in (self.view2d, self.ov_macula, self.ov_zoom, self.ov_spot):
            view.set_rgb(None)
            view.set_captions()
            view.geometry = None
            view.set_overlays(None, None, None)
        self.eye3d.set_image(None)
        self.eye3d.set_pins([])
        self._rd_now = None
        self.eye3d.set_detachment(None)
        self.eye3d.set_landmarks(None, None, None, None)
        self.eye3d.field_from_cover = False
        self.scan_photo.set_image(None)
        self.scan_photo.set_scan(None)
        self.photo3d.set_photo(None)
        self.photo3d.set_marks(None, None, None)
        self._set_marking3d(None)
        self.pair3d.clear()
        self.ov_disc3d.clear()
        self._ov_img, self._ov_targets = None, {}
        for roi in self._ov_rois.values():
            roi.setVisible(False)
        self._spots_clear()
        self.lbl_info.setText("")
        self.lbl_info.setToolTip("")
        self.lbl_3d.setText("")
        self.lbl_photo3d.setText("")
        self.lbl_found3d.setText("")
        self.b_fit_fov.setEnabled(False)
        for control in (self.sp_fov, self.c_fovtype, self.c_proj, self.sp_roll, self.b_save_map,
                        self.c_device3d, self.c_eye3d, self.b_mark_fovea, self.b_mark_disc, self.b_redetect3d):
            control.setEnabled(False)
        if patient:
            self.multi.clear()
            self.grid.set_items([], None)
        self._sync_samples()

    def _show_image(self, image_id: int | None) -> None:
        row = self.db.get_image(image_id) if image_id is not None else None
        self.view2d.set_empty_text("")           # (``_show_nothing`` says it; any other photo or none: not)
        self._none_chosen = False
        if self._field_fx is not None and (row is None or row["id"] != self._field_fx[1]):
            self._end_field_fx()
        prev, self.current = self.current, row
        if prev is not None and prev["id"] in self._picks:
            # a photo of Simple · Multi keeps the processing it is left with (its cell shows it so)
            self._per_photo[prev["id"]] = {"state": self._snapshot(), "history": list(self._history)}
        self.grid.set_current(row["id"] if row is not None else None)
        self._sync_navs()
        if row is not None and self.compare is not None and self.compare["id"] == row["id"]:
            # clicked the ② photo: it is shown now, the one shown before becomes ②
            self.compare = prev if prev is not None and prev["id"] != row["id"] else None
            self._mark_pair()
        if row is None:
            self._clear_image_views(patient=True)
            self._sync_field3d()
            return
        if self._load(row) is None:
            self._clear_image_views()
            self._refill_multis()
            self.lbl_info.setText("<span style='color:#ff6961'>파일을 찾을 수 없음</span>")
            self._sync_field3d()
            return
        # processing steps (sharpen, enhance ...) belong to the photo on screen
        self._ops, self._levels, self._history = [], (0, 255), []
        self._pin_undo_first = False          # (its pins' own changes: Ctrl+Z once the processing is undone)
        if row["id"] in self._picks:          # a photo of Simple · Multi keeps its own processing
            saved = self._per_photo.get(row["id"], {})
            self._load_state(saved.get("state", {}), saved.get("history"))
        self.view2d.set_rgb(self._display_rgb(row))
        if self._tab() == "multi":            # (its cell turned with 회전 ▾: Detail's big photo turns as it is
            cell = self._cell_view(row["id"])   # — what 복사 · 저장 · 인쇄 take, 0.13.90)
            if cell is not None:
                self.view2d.set_orientation(cell.orientation())
        self._sync_samples()
        self._sync_palette()
        row = self.current = self._ensure_fovea(row)
        self.view2d.set_overlays(*self._marks_of(row))
        self._fill_info(row)
        self._load_mapping(row)
        self._mark_3d_dirty()
        if self._tab() == "multi" and not self._multi_lock:
            self._fill_multi()
        if self._tab() == "all":
            self._fill_overview(multi=not self._multi_lock)
        self._sync_field3d()                  # 안저 입체 on the screen: this photo turned in its turn
        self._preload_timer.start(180)        # once the browsing pauses: read the neighbours ahead

    # -- 병변 핀 (pins.py): places marked on the photo — "11시 · 유두에서 9 mm" — kept with the photo -----
    def _pins_of(self, row) -> list:
        try:
            return pins.from_meta(json.loads(row["meta_json"] or "{}")) if row is not None else []
        except (TypeError, ValueError):
            return []

    def _pin_where(self, row, pin) -> "pins.Where":
        circle, disc, fovea = self._marks_of(row)
        return pins.where(pin.x, pin.y, self._photo_camera(row), fovea=fovea, disc=disc, laterality=row["laterality"])

    def _pin_texts(self, row) -> list[tuple[float, float, str]]:
        """The photo's pins as the views show them: pixel, and "11시 · 유두에서 9.2 mm" (+ the note)."""
        out = []
        for pin in self._pins_of(row):
            text = self._pin_where(row, pin).short
            out.append((pin.x, pin.y, f"{text} — {pin.note}" if pin.note else text))
        return out

    def _pin_label(self, row, n: int, pin) -> str:
        """A pin as the menus name it: "3  11시 · 유두에서 9.2 mm — 열공"."""
        text = self._pin_where(row, pin).short
        return f"{n}  {text}" + (f" — {pin.note}" if pin.note else "")

    def _push_pins(self) -> None:
        """The pins of the photo on screen: on the big 2D photo and on the 3D eye (numbered alike)."""
        row = self.current
        shown = self._pin_texts(row) if row is not None else []
        notes = [pin.note or "" for pin in self._pins_of(row)] if row is not None else []
        # (0.13.37: an arrow at each, its number by it and the memo if there is one — where it is in its tip)
        self.view2d.set_pins([(x, y, text, note) for (x, y, text), note in zip(shown, notes)])
        self.eye3d.set_pins([(x, y, f"{n}  {note}" if note else str(n))
                             for n, ((x, y, _text), note) in enumerate(zip(shown, notes), 1)])
        self._sync_pin_actions()

    def _sync_pin_actions(self) -> None:
        """병변 핀 ▾ (the toolbar, 영상 처리, the 3D ▾): only what can be done to the photo on screen."""
        row = self.current
        n = len(self._pins_of(row)) if row is not None else 0
        for key in ("pin_note", "pin_undo", "pin_clear"):
            self.pin_acts[key].setEnabled(n > 0)
        self.pin_acts["pin_clear"].setText(f"이 사진의 핀 모두 지우기 ({n}개)" if n else "이 사진의 핀 모두 지우기")
        self.menu_pin_pick.menuAction().setEnabled(n > 0)

    def _fill_pin_pick(self) -> None:
        """병변 핀 ▾ → 핀 골라 지우기: every pin of the photo by its number and place — the one picked goes."""
        m = self.menu_pin_pick
        m.clear()
        row = self.current
        have = self._pins_of(row) if row is not None else []
        for i, pin in enumerate(have):
            m.addAction(self._pin_label(row, i + 1, pin), lambda *_, i=i: self._remove_pin(i))
        if not have:
            m.addAction("이 사진에는 핀이 없습니다").setEnabled(False)

    def _show_pin_menu(self, index: int, gpos) -> None:
        """A right click on a pin (2D or 3D): that pin — its memo, take it away — and the photo's pins."""
        row = self.current
        have = self._pins_of(row) if row is not None else []
        if not 0 <= index < len(have):
            return
        menu = QMenu(self)
        head = menu.addAction(f"핀 {self._pin_label(row, index + 1, have[index])}")
        head.setEnabled(False)
        menu.addSeparator()
        menu.addAction("메모…" if not have[index].note else "메모 고치기…", lambda *_: self._edit_pin_note(index))
        menu.addAction(f"핀 {index + 1} 지우기", lambda *_: self._remove_pin(index))
        menu.addSeparator()
        menu.addAction(self.pin_acts["pin_clear"])
        self._popup_pin_menu(menu, gpos)

    def _popup_pin_menu(self, menu: QMenu, gpos) -> None:
        menu.exec(gpos)
        menu.deleteLater()                    # (its own entries go with it; the shared ▾ ones stay)

    def _store_pins(self, row, new: list, *, undo: bool = True) -> None:
        """Keep ``new`` as the photo's pins; ``undo``: the pins before can be had back (Ctrl+Z)."""
        fresh = self.db.get_image(row["id"])
        if fresh is None:
            return
        old = json.loads(fresh["meta_json"] or "{}")
        if undo:
            stack = self._pin_undo.setdefault(row["id"], [])
            stack.append(pins.from_meta(old))
            del stack[:-self.PIN_UNDO]
            self._pin_undo_first = True
        meta = pins.to_meta(old, new)
        self.db.update_image(row["id"], meta_json=meta)
        if self.current is not None and self.current["id"] == row["id"]:
            self.current = self.db.get_image(row["id"])
            self._push_pins()

    PIN_UNDO = 30                       # changes of a photo's pins Ctrl+Z can take back

    def _add_pin(self, x: float, y: float) -> None:
        row = self.current
        if row is None:
            return
        have = self._pins_of(row)
        if len(have) >= pins.MAX_PINS:
            self.lbl_status.setText(f"한 사진에 핀은 {pins.MAX_PINS}개까지입니다")
            return
        pin = pins.Pin(float(x), float(y))
        said = self._pin_where(row, pin)
        if not said.inside:
            self.lbl_status.setText("사진의 시야(원) 밖에는 핀을 꽂을 수 없습니다")
            return
        self._store_pins(row, have + [pin])
        self.lbl_status.setText(f"핀 {len(have) + 1}: {said.long}")

    def _remove_pin(self, index: int) -> None:
        row = self.current
        have = self._pins_of(row) if row is not None else []
        if 0 <= index < len(have):
            gone = self._pin_label(row, index + 1, have[index])
            del have[index]
            self._store_pins(row, have)
            later = " · 뒤의 핀 번호가 하나씩 당겨졌습니다" if index < len(have) else ""
            self.lbl_status.setText(keys(f"지웠습니다: 핀 {gone}{later} (되돌리기: Ctrl+Z)"))
            if self._tab() == "3d":
                self._where.say(keys(f"핀 {index + 1}{pins.eul(index + 1)} 지웠습니다 — Ctrl+Z: 되돌리기"), hold=2.0)

    def _undo_pins(self) -> bool:
        """Ctrl+Z on the pins: the photo's pins as they were before their last change (a pin taken away
        comes back with its number) — False when there is nothing to take back."""
        row = self.current
        stack = self._pin_undo.get(row["id"]) if row is not None else None
        if not stack:
            return False
        before, now = stack.pop(), self._pins_of(row)
        self._store_pins(row, before, undo=False)
        self._pin_undo_first = bool(stack)
        if len(before) > len(now):
            if len(before) - len(now) == 1:
                n = next((i for i, (a, b) in enumerate(zip(before, now)) if a != b), len(now)) + 1
                text = f"지운 핀 {n}{pins.eul(n)} 되살렸습니다"
            else:
                text = f"지운 핀 {len(before) - len(now)}개를 되살렸습니다"
        elif len(before) < len(now):
            text = "마지막에 꽂은 핀을 뺐습니다"
        else:
            text = "핀 메모를 되돌렸습니다"
        self.lbl_status.setText(text)
        if self._tab() == "3d":
            self._where.say(text, hold=1.6)
        return True

    def _pin_command(self, key: str) -> None:
        """병변 핀 ▾: 마지막 핀에 메모 · 마지막 핀 지우기 · 이 사진의 핀 모두 지우기 (되돌리기: 실행취소 · Ctrl+Z)."""
        row = self.current
        have = self._pins_of(row) if row is not None else []
        if not have:
            self.lbl_status.setText("이 사진에는 핀이 없습니다 — 병변 핀을 누르고 사진을 클릭하세요")
            return
        if key == "pin_undo":
            self._remove_pin(len(have) - 1)
        elif key == "pin_clear":
            self._store_pins(row, [])
            self.lbl_status.setText(keys(f"이 사진의 핀 {len(have)}개를 모두 지웠습니다 (되돌리기: Ctrl+Z)"))
        elif key == "pin_note":
            self._edit_pin_note(len(have) - 1)

    def _edit_pin_note(self, index: int) -> None:
        """A memo on pin ``index`` (empty: none)."""
        row = self.current
        have = self._pins_of(row) if row is not None else []
        if not 0 <= index < len(have):
            return
        text = self._ask_pin_note(have[index].note, index + 1)
        if text is not None and text.strip()[:pins.NOTE_MAX] != have[index].note:
            have[index].note = text.strip()[:pins.NOTE_MAX]
            self._store_pins(row, have)

    def _ask_pin_note(self, old: str = "", n: int | None = None) -> str | None:
        what = f"핀 {n}에" if n else "핀에"
        text, ok = QInputDialog.getText(self, "병변 핀 메모", f"{what} 붙일 메모 (예: 열공, 격자변성, 레이저 예정) — 비우면 메모 없음",
                                        text=old)
        return text if ok else None

    def _on_pin_hover3d(self, index: int) -> None:
        """병변 핀 on, the mouse on a pin of the 3D eye: what a click there does."""
        if index >= 0:
            shown = self._pin_texts(self.current) if self.current is not None else []
            where = f" · {shown[index][2]}" if index < len(shown) else ""
            self._where.say(f"핀 {index + 1}{where} — 누르면 지워집니다 · 오른쪽 클릭: 메모 · 지우기", hold=2.4)

    # -- 망막박리 (추정) ---------------------------------------------------------------------------
    def _push_rd(self) -> None:
        """The detachment of the photo on screen on the 3D eye: its range and tears are kept with the
        photo (``meta_json["rd"]``), the height is estimated from them and the photo (detach.py)."""
        row = self.current
        got = None
        if row is not None and self.c_rd3d.isChecked() and not self._3d_dirty:
            got = self.eye3d.detach_grid()
        if got is None:
            self._rd_now = None
            self.eye3d.set_detachment(None)
            self._sync_rd()
            return
        g, cam = got
        try:
            meta = json.loads(row["meta_json"] or "{}")
        except (TypeError, ValueError):
            meta = {}
        # (a range 0.13.68 took by itself and nobody corrected is not shown: looked for anew — detach.stale)
        old = detach.stale(meta, g)
        mask, tears = (None, []) if old else detach.from_meta(meta, g.shape)
        self._rd_now = {"id": row["id"], "grid": g, "camera": cam, "est": None, "tears": list(tears), "stale": old,
                        "mask": mask if mask is not None else np.zeros(g.shape, np.float32)}
        self._rd_estimate()

    def _rd_estimate(self) -> None:
        st = self._rd_now
        if st is None:
            return
        st["est"] = detach.estimate(st["mask"], st["grid"], st["tears"], st["camera"])
        self.eye3d.set_detachment(st["est"], st["tears"])
        self._sync_rd()

    def _rd_store(self) -> None:
        """Keep the range and the tears with the photo, and estimate the height anew."""
        st = self._rd_now
        if st is None:
            return
        st["stale"] = False                       # (whatever 0.13.68 kept by itself is written over)
        fresh = self.db.get_image(st["id"])
        if fresh is not None:
            try:
                old = json.loads(fresh["meta_json"] or "{}")
            except (TypeError, ValueError):
                old = {}
            self.db.update_image(st["id"], meta_json=detach.to_meta(old, st["mask"], st["tears"]))
            if self.current is not None and self.current["id"] == st["id"]:
                self.current = self.db.get_image(st["id"])
        self._rd_estimate()

    def _sync_rd(self) -> None:
        on, st = self.c_rd3d.isChecked(), self._rd_now
        for w in (self.b_rd_auto, self.b_rd_pale, self.b_rd_clear, self.s_rd_height, *self.rd_tools.values()):
            w.setEnabled(on and st is not None)
        est = st["est"] if st is not None else None
        self.b_rd_play.setEnabled(on and est is not None)
        if not on:
            self.lbl_rd.setText("")
        elif st is None:
            self.lbl_rd.setText("사진이 없습니다")
        elif est is None:
            self.lbl_rd.setText("박리 범위가 없습니다 — 자동으로 찾기 · 범위 그리기")
        else:
            self.lbl_rd.setText(est.info.text(self.eye3d.rd_amount))

    def set_detach3d(self, on: bool) -> None:
        """3D | Detach 3D (0.13.82): the 3D page as the plain eye, or as Detach 3D — the detached retina
        of the photo lifted by an estimated height (in the anatomical eye: 자세히), its tools in the card
        [망막박리 (추정)] of the bar, which only this mode shows."""
        if on and self.current is None:
            self.lbl_status.setText("Detach 3D — 사진을 먼저 고르세요")
            self._sync_kind3d()
            return
        if on and self.eye3d.detail != "detailed":   # (the lifted retina is drawn in the anatomical eye)
            self._set_3d_detail("detailed", save=False)
        if not on and self.eye3d.detail != self.settings.view3d_detail:
            self._set_3d_detail(self.settings.view3d_detail, save=False)    # (the look 3D had before)
        # 0.13.89: Detach 3D starts on its first screen every time and leaves nothing of its last — the eye from
        # the front, outside, closed; no tool under the mouse, no card open, ▶ Detach 진행 at its end — either way
        if bool(on) != self.c_rd3d.isChecked():
            self._first_view3d()
        self.c_rd3d.setChecked(bool(on))              # → _on_rd
        self._sync_kind3d()

    def _first_view3d(self) -> None:
        """The 3D page's first screen (0.13.89, 3D ↔ Detach 3D): the eye from the front, outside, closed as the
        page opens — whatever was turned, zoomed into or entered before; 슬릿 스캔 · 박리 진행 stopped, the range
        tool and the detachment card put away."""
        eye = self.eye3d
        if self._show.playing:
            self._show.stop()
        self._end_intro3d()
        self._tween._finish()
        eye.rd_stop()
        self._set_rd_tool(None)
        if getattr(self, "pop_rd3d", None) is not None and self.pop_rd3d.isVisible():
            self.pop_rd3d.hide()
        if eye.journey_on() or eye.mode != "outside":
            eye.journey_scrub(0.0)
            eye.journey_end()
            if eye.mode != "outside":
                eye.set_mode("outside")
        self.r_out.setChecked(True)               # (the eye is outside already: no way out to play)
        self.seg_mode._anim.stop()
        self.seg_mode._thumb = self.seg_mode._target()     # (the 외부 · 내부 thumb at 외부 at once)
        self.seg_mode.update()
        self._cut_values["front"] = 25
        self._sync_view_combo("front")
        eye.half, eye.cut = 0.0, 0.25
        eye.reset_view()

    def _sync_kind3d(self) -> None:
        """3D | Detach 3D shows the mode the page is in; the detachment card only in Detach 3D."""
        on = self.c_rd3d.isChecked()
        b = self.b_kind_rd if on else self.b_kind_plain
        if not b.isChecked():
            b.blockSignals(True)
            b.setChecked(True)
            b.blockSignals(False)
            self.seg_kind3d._on_toggled(True)
        self.b_rd3d.setVisible(on)
        if not on and getattr(self, "pop_rd3d", None) is not None and self.pop_rd3d.isVisible():
            self.pop_rd3d.hide()

    def _on_rd(self, on: bool) -> None:
        self._sync_kind3d()
        self.settings.rd3d = bool(on)
        self.eye3d.rd_on = bool(on)
        if not on:
            self._set_rd_tool(None)
            self.eye3d.rd_stop()
        self._push_rd()
        if on and self._rd_now is not None and self._rd_now["est"] is None:
            self._rd_auto()                   # nothing kept with this photo yet: looked for
        if on and self.eye3d.detail != "detailed":
            self._where.say("Detach 3D는 자세히 보기에서 보입니다", hold=2.5)
        self.eye3d.update()

    def _on_rd_height(self, v: int) -> None:
        self.settings.rd_height3d = int(v)
        self.eye3d.rd_amount = v / 100.0
        self._sync_rd()
        self.eye3d.update()

    def _rd_auto(self) -> None:
        st = self._rd_now
        if st is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)     # (a wide photo: a second or two)
        try:
            mask = detach.suggest(st["grid"])
        finally:
            QApplication.restoreOverrideCursor()
        if mask is None:
            if detach.finder_problem():
                self._where.say(RD_NO_MODEL, hold=3.5)
            elif st.get("stale"):               # what 0.13.68 kept by itself for this photo: away
                self._rd_store()
                self._where.say(RD_NONE_OLD, hold=4.5)
            else:
                self._where.say(RD_NONE, hold=3.5)
            self._sync_rd()
            return
        st["mask"], st["tears"], st["stale"] = mask, [], False
        self._rd_store()
        self._where.say("박리로 보이는 곳을 범위로 잡았습니다 (추정) — 범위 그리기 · 지우개로 고칩니다", hold=3.0)

    def _rd_pale(self) -> None:
        """창백한 곳 잡기: the pale, grey part of the photo as the range (자동으로 찾기 up to 0.13.70) — for a
        detachment the learned finder does not take; on a normal photo it is the bright middle."""
        st = self._rd_now
        if st is None:
            return
        mask = detach.pale_patches(st["grid"])
        if mask is None:
            self._where.say("창백한 곳을 찾지 못했습니다 — 범위 그리기로 망막 위에 직접 칠해 주세요", hold=3.0)
            return
        st["mask"], st["tears"], st["stale"] = mask, [], False
        self._rd_store()
        self._where.say("창백한 곳을 범위로 잡았습니다 — 박리가 아닌 곳(밝은 가운데 등)은 지우개로 지워 주세요", hold=3.5)

    def _rd_clear(self) -> None:
        st = self._rd_now
        if st is None:
            return
        st["mask"], st["tears"] = np.zeros(st["grid"].shape, np.float32), []
        self._rd_store()

    def _set_rd_tool(self, tool: str | None) -> None:
        for key, b in self.rd_tools.items():
            if b.isChecked() != (key == tool):
                b.blockSignals(True)
                b.setChecked(key == tool)
                b.blockSignals(False)
        if tool and self.b_pin3d.isChecked():
            self.b_pin3d.setChecked(False)    # (one thing at a time under the left button)
        self.eye3d.rd_tool = tool
        say = {"paint": "망막 위를 끌어 박리된 곳을 칠하세요", "erase": "망막 위를 끌어 박리가 아닌 곳을 지우세요",
               "tear": "열공(찢어진 곳)을 누르세요 — 다시 누르면 지워집니다"}.get(tool)
        if say:
            self.pop_rd3d.hide()
            self._where.say(say, hold=2.5)

    def _rd_stroke(self, x: float, y: float) -> None:
        st = self._rd_now
        if st is None or self.eye3d.rd_tool not in ("paint", "erase"):
            return
        detach.brush(st["mask"], st["grid"], x, y, erase=self.eye3d.rd_tool == "erase")
        now = time.perf_counter()
        if now - getattr(self, "_rd_drawn", 0.0) > 0.12:      # shown as it is painted, a few times a second
            self._rd_estimate()
            self._rd_drawn = time.perf_counter()

    def _rd_stroke_end(self) -> None:
        if self._rd_now is not None:
            self._rd_store()

    def _rd_tear(self, x: float, y: float) -> None:
        st = self._rd_now
        if st is None:
            return
        g = st["grid"]
        added = detach.toggle_tear(st["tears"], x, y, (g.cx * g.step, g.cy * g.step, g.R * g.step), g.R / g.ppd)
        self._rd_store()
        self._where.say("열공을 표시했습니다 — 박리 진행은 그곳에서 시작합니다" if added else "열공을 지웠습니다", hold=2.0)

    def _rd_play(self) -> None:
        if self.eye3d.rd_playing():
            self.eye3d.rd_stop()
            return
        if self._rd_now is None or self._rd_now["est"] is None:
            return
        self.pop_rd3d.hide()
        self.b_rd_play.setText("■ 멈춤")
        self.eye3d.rd_play()
        if not self.eye3d.rd_playing():       # (already at its end, or not drawn: 간단히 보기)
            self.b_rd_play.setText("▶ Detach 진행")

    def _set_pin_mode3d(self, on: bool) -> None:
        self.eye3d.pin_mode = bool(on)
        if on and self.eye3d.rd_tool:
            self._set_rd_tool(None)
        if on:
            self._where.say("망막을 누르면 핀이 꽂힙니다 · 핀을 다시 누르면 지워집니다", hold=2.0)

    @staticmethod
    def _marks_of(row) -> tuple:
        """Image circle, optic disc and fovea of a photo (pixels; None where not known)."""
        return photos.marks_of(row)

    def _photo_camera(self, row, *, stored: bool = False) -> placement.Camera | None:
        """How the photo maps to directions: as set in 사진 맞춤 for the photo on screen, else as stored."""
        if stored or self.current is None or row["id"] != self.current["id"]:
            return photos.camera(row)
        return photos.camera(row, self.sp_fov.value(), self.c_fovtype.currentData(), self.c_proj.currentData())

    def _find_fovea(self, row, rgb) -> tuple[float, float] | None:
        return photos.find_fovea(row, rgb)

    def _find_marks(self, row, rgb, circle=None) -> tuple:
        """The disc and the macula of a photo, found together (photos.find_marks)."""
        return photos.find_marks(self.db, row, rgb, circle)

    def _ensure_fovea(self, row):
        """When a photo is first shown: its disc and macula found again where an older version found
        them, or its fovea looked for (photos.ensure_fovea) — once a session."""
        if row["id"] in self._fovea_tried:
            return row
        row, tried = photos.ensure_fovea(self.db, row, self._load)
        if tried:
            self._fovea_tried.add(row["id"])
        return row

    def _fill_info(self, row) -> None:
        meta = json.loads(row["meta_json"] or "{}")
        src = meta.get("sources", {})

        def with_src(text, *fields):
            s = next((source_label(src.get(f)) for f in fields if src.get(f)), "")
            return f"{text}  <span style='color:#8e8e93'>({s})</span>" if s and text and text != "-" else (text or "-")

        p = self.db.get_patient(row["patient_ref"]) if row["patient_ref"] else None
        if p:
            who = with_src(f"{p['patient_id']} {p['name'] or ''}", "patient_id")
        else:
            guess = " ".join(x for x in (meta.get("patient_id"), meta.get("name")) if x)
            who = "<span style='color:#ff6961'>미분류</span>" + (f" — 추출값: {guess}" if guess else "")
        eye = {"OD": "OD (우안)", "OS": "OS (좌안)", "OU": "OU"}.get(row["laterality"] or "", "")
        mod = MODALITY_LABELS.get(row["modality"] or "", row["modality"] or "")
        device = row["device"] or get_profile(row["profile"]).name
        ftype = "안구 중심각" if row["fov_type"] == "internal" else "외부각"
        fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
        guess = photos.field_guess(row)
        if guess is not None:                   # 0.13.82: an unknown camera — the size its disc and macula give
            fov = f"{guess:g}° (황반–유두로 추정)"
        span = (self._montage_definition(row) or {}).get("span")
        if span:                                # a montage made here: what it covers, not its map's circle
            fov = mt_span_text(span)
        name = Path(row["original_path"] or row["file_path"]).name
        # on the photo: only its number and the eye (the patient and the date are in the line above
        # the tabs and in the photo list — no patient data on the picture)
        n, i = self.thumbs.count(), self.thumbs.currentRow()
        self.view2d.set_captions(
            f"{i + 1}/{n}" if n and i >= 0 else "",
            {"OD": "OD (R)", "OS": "OS (L)", "OU": "OU"}.get(row["laterality"] or "", ""))
        # status bar "Image Info"; the tooltip says where every value came from
        self.lbl_info.setText("  ·  ".join(x for x in (eye or "눈 미상", mod, device, fov,
                                                        f"{row['width']}×{row['height']}") if x))
        rows = (("환자", who), ("검사일시", with_src(f"{row['exam_date'] or '-'} {row['exam_time'] or ''}", "exam_date")),
                ("눈", with_src(eye or "-", "laterality")), ("촬영 종류", with_src(mod or "-", "modality")),
                ("장비", with_src(device, "device")),
                ("화각", with_src(f"{fov} ({ftype})" if fov else "-", "fov_deg")), ("파일", name))
        brief_tips.keep_whole(self.lbl_info)
        self.lbl_info.setToolTip("<table>" + "".join(f"<tr><td><b>{k}</b>&nbsp;</td><td>{v}</td></tr>"
                                                     for k, v in rows) + "</table>")

    # -- adjustments -----------------------------------------------------------
    def _adjusted(self, rgb: np.ndarray) -> np.ndarray:
        """Any picture (the disc of 디스크 쌍 …) with the channel filter and tones on screen now."""
        st = self._snapshot()
        channel = "rgb" if st["channel"] == "af" else st["channel"]   # (모의 AF: the photo on screen only)
        return self._toned(imaging.channel_image(rgb, channel), st)

    def _processed(self, row, rgb: np.ndarray | None = None, ops=None) -> np.ndarray | None:
        """Photo with the processing stack applied (cached per image + stack)."""
        ops = tuple(self._ops if ops is None else ops)
        rgb = self._load(row) if rgb is None else rgb
        if rgb is None or not ops:
            return rgb
        key = (row["id"], rgb.shape, ops)
        if key in self._proc_cache:
            self._proc_cache.move_to_end(key)
            return self._proc_cache[key]
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            out = imaging.apply_ops(rgb, ops)
        finally:
            QApplication.restoreOverrideCursor()
        self._proc_cache[key] = out
        while len(self._proc_cache) > 4:
            self._proc_cache.popitem(last=False)
        return out

    def _display_rgb(self, row) -> np.ndarray | None:
        rgb = self._processed(row)
        if rgb is None:
            return None
        st = self._snapshot()
        src = self._prepared(("whole", row["id"], rgb.shape, tuple(self._ops)), rgb, (), st["channel"], row)
        return self._toned(src, st)

    def _schedule_adjust(self, *_):
        """감마 · 대비 · 밝기 moved: the photo follows — redrawn at most every 40 ms while a drag goes on (a
        timer started again at every step waited for the drag to pause, then held the window up)."""
        if not self._adjust_timer.isActive():
            self._adjust_timer.start(40)

    def _apply_adjust(self) -> None:
        self._sync_palette()
        if self.current is None:
            return
        rgb = self._display_rgb(self.current)
        if rgb is not None:
            self.view2d.set_rgb(rgb, keep_view=True)
            if self.c_adj3d.isChecked():
                self._mark_3d_dirty()
            self._sync_samples()
        cid = self.current["id"]
        if cid in self._picks:                # this photo's own processing, kept for the multi view
            self._per_photo[cid] = {"state": self._snapshot(), "history": list(self._history)}
        if self._tab() == "multi":
            if cid in self._picks:            # only this cell changes (keeps every cell's zoom)
                small = self._multi_small(self.current, self._snapshot())
                if small is None or not self.multi.update_cell(cid, small):
                    self._fill_multi()
            else:
                self._fill_multi()
        if self._tab() == "all":
            self._fill_overview()
        self._sync_field3d()                  # (안저 입체: the photo as processed laid on it)

    # -- undo / original (VK-2 [UNDO] / [ORIGINAL]) --------------------------------------
    def _snapshot(self) -> dict:
        return dict(ops=list(self._ops), levels=self._levels, bright=self.s_bright.value(),
                    contrast=self.s_contrast.value(), gamma=self.s_gamma.value(),
                    channel=self._channel, auto=self._auto, invert=self._invert)

    def _push_history(self) -> None:
        self._pin_undo_first = False          # (Ctrl+Z: this processing before the pins' changes)
        snap = self._snapshot()
        if not self._history or self._history[-1] != snap:
            self._history.append(snap)
            del self._history[:-30]

    def _set_adjust_state(self, st: dict) -> None:
        sliders = (self.s_bright, self.s_contrast, self.s_gamma)
        for w in sliders:
            w.blockSignals(True)
        self._ops = list(st.get("ops", []))
        self._levels = tuple(st.get("levels", (0, 255)))
        self.s_bright.setValue(st.get("bright", 0))
        self.s_contrast.setValue(st.get("contrast", 100))
        self.s_gamma.setValue(st.get("gamma", 100))
        self._channel = st.get("channel", "rgb")
        self._auto = st.get("auto", False)
        self._invert = st.get("invert", False)
        for w in sliders:
            w.blockSignals(False)
        for pop in (self.pop_gamma, self.pop_contrast, self.pop_bright):
            pop._show(pop.slider.value())    # value label (signals were blocked)
        self._apply_adjust()

    def _undo(self) -> None:
        """Ctrl+Z: the last processing step — or, when the pins were changed after it (or there is no
        processing to undo), the pins' last change (병변 핀: a pin taken away comes back)."""
        if (self._pin_undo_first or not self._history) and self._undo_pins():
            return
        if not self._history:
            self.lbl_status.setText("되돌릴 처리가 없습니다")
            return
        self._set_adjust_state(self._history.pop())
        self.lbl_status.setText("실행 취소")

    def _original(self) -> None:
        """원본 (O): every processing, turn and measurement off — the processing comes back with Ctrl+Z
        (0.13.36: before, 원본 also forgot what Ctrl+Z had, and O is one key away from typing)."""
        had = bool(self._processing_steps())
        if had:
            self._push_history()
        self._set_adjust_state({})
        self.view2d.reset_orientation()
        cell = self._cell_view(self.current["id"]) if self.current is not None and self._tab() == "multi" else None
        if cell is not None:                  # (its cell, turned with 회전 ▾ on Simple · Multi: 0.13.90)
            cell.reset_orientation()
        self.view2d.clear_annotations()
        self._on_measured("")
        self.lbl_status.setText(keys("원본으로 되돌렸습니다 (처리 되살리기: Ctrl+Z)") if had else "원본으로 되돌렸습니다")

    def _processing_off(self) -> None:
        """The 처리됨 chip pressed: the processing goes (측정 · 핀 · 회전 stay) — Ctrl+Z brings it back."""
        if not self._processing_steps():
            return
        self._push_history()
        self._set_adjust_state({})
        self.lbl_status.setText(keys("처리를 끄고 원본으로 (되살리기: Ctrl+Z)"))

    # the 처리됨 chip's short names (the buttons' own)
    SHORT_OPS = {"sharpen_light": "선명 (약)", "sharpen": "선명", "sharpen_strong": "선명 (강)", "enhance": "향상",
                 "denoise": "노이즈 감소", "equalize": "평활화", "denoise_avg": "노이즈 감소 (평균)"}
    SHORT_CHANNELS = {"red": "R 필터", "green": "G 필터", "blue": "B 필터", "redfree": "Red-free", "af": "모의 AF"}
    CHANNEL_LABELS = {**imaging.CHANNEL_LABELS, "af": "모의 자가형광 (시험)"}

    def _af_possible(self) -> bool:
        """모의 AF can be made of the photo on screen (a colour fundus photo) — else the status line says why."""
        row = self.current
        rgb = self._load(row) if row is not None else None
        if rgb is None:
            self.lbl_status.setText("모의 AF: 보고 있는 사진이 없습니다")
            return False
        if not pseudo_af.can_make(rgb, row["modality"]):
            kind = MODALITY_LABELS.get(row["modality"] or "", "") or "흑백 사진"
            self.lbl_status.setText(f"모의 AF는 컬러 안저 사진에서만 만듭니다 — 이 사진은 {kind}입니다")
            return False
        return True

    def _processing_steps(self, short: bool = False) -> list[str]:
        """What is applied to the photo on screen, in order (선명하게 → Red-free … → 감마 1.20 …); [] = the
        original. ``short``: the buttons' names, one step done again counted (선명 ×2 → Red-free)."""
        if short:
            steps: list[str] = []
            for o in self._ops:
                name = self.SHORT_OPS.get(o, o)
                if steps and steps[-1].split(" ×")[0] == name:
                    n = int(steps[-1].split(" ×")[1]) if " ×" in steps[-1] else 1
                    steps[-1] = f"{name} ×{n + 1}"
                else:
                    steps.append(name)
        else:
            steps = [imaging.OP_LABELS.get(o, o) for o in self._ops]
        if self._channel != "rgb":
            steps.append((self.SHORT_CHANNELS if short else self.CHANNEL_LABELS)[self._channel])
        steps += [label for on, label in ((self._auto, "자동 대비"), (self._invert, "네거티브"),
                                          (self.s_gamma.value() != 100, f"감마 {self.s_gamma.value() / 100:.2f}"),
                                          (self.s_contrast.value() != 100, f"대비 {self.s_contrast.value()}%"),
                                          (self.s_bright.value() != 0, f"밝기 {self.s_bright.value():+d}"),
                                          (tuple(self._levels) != (0, 255),
                                           f"레벨 {self._levels[0]}–{self._levels[1]}")) if on]
        return steps

    def _sync_palette(self) -> None:
        """Light up the toolbar buttons whose effect is on the photo (VK-2 pushed state)."""
        A = self.acts
        for ch in ("red", "green", "blue", "redfree", "af"):
            A[f"chan:{ch}"].setChecked(self._channel == ch)
        A["auto"].setChecked(self._auto)
        A["negative"].setChecked(self._invert)
        A["adj:gamma"].setChecked(self.s_gamma.value() != 100)
        A["adj:contrast"].setChecked(self.s_contrast.value() != 100)
        A["adj:bright"].setChecked(self.s_bright.value() != 0)
        A["op:sharpen"].setChecked(any(o.startswith("sharpen") for o in self._ops))
        A["op:enhance"].setChecked(any(not o.startswith("sharpen") for o in self._ops))
        tool = self.view2d.tool
        A["tool:" + {"cd_area": "cd_length", "arrow": "text"}.get(tool, tool)].setChecked(True)
        steps = self._processing_steps()
        self.tb_proc.setToolTip("적용된 처리: " + (" → ".join(steps) if steps else "없음 (원본)"))
        # 처리됨 chip: the first three steps (the rest as 외 n), × 원본 takes them off
        if steps:
            brief = self._processing_steps(short=True)
            shown = " → ".join(brief[:3]) + (f" 외 {len(brief) - 3}" if len(brief) > 3 else "")
            self.btn_processed.setText(f"처리됨: {shown}   × 원본")
            brief_tips.keep_whole(self.btn_processed)
            self.btn_processed.setToolTip(keys("이 사진에 적용된 처리: " + " → ".join(steps) + "\n누르면 처리만 "
                                               "원본으로 (측정 · 핀 · 회전은 그대로) — Ctrl+Z로 되살립니다"))
        self.btn_processed.setVisible(bool(steps) and self.current is not None)

    # -- toolbar commands (toolbars.py: COMMANDS / PROCESSING / MENUS) -----------------------
    # 0.13.90: the 2D view commands work on the page on screen — the photo looked at, in its cell of Simple ·
    # Multi or as Detail's big photo. Before, each of them went to Detail first: 화면 맞춤 (or 200 %, 회전 …)
    # pressed on Simple showed Detail.
    ZOOMS = {"fit": None, "actual": 1.0, "zoom2": 2.0, "zoom4": 4.0, "zoom8": 8.0}   # 화면 맞춤 ▾
    TURNS = ("rot_cw", "rot_ccw", "flip_h", "flip_v")                              # 회전 ▾ (상하 · 좌우반전)
    # the measuring tools measure on Detail's big photo — the photo at its own size, with lengths in mm (a cell
    # of Simple · Multi shows it reduced): from another page they go there, and the status line says so
    MEASURE_ON_DETAIL = " (Detail의 큰 사진에서 잽니다 — 원본 크기 · mm · [Detail] 다시: 보던 화면으로)"

    def _on_action(self, key: str, checked: bool | None = None) -> None:
        """``checked`` is the new state when a checkable button was clicked, None
        when called from a menu entry or code."""
        v = self.view2d
        if key.startswith("tool:"):
            tool = key[5:]
            if checked is not None and tool == v.tool:   # the lit button again: back to 확대 (wheel · drag),
                tool = "zoom"                            # which has no button (0.13.9) nor menu line (0.13.35)
                self.acts["tool:zoom"].setChecked(True)
            # a measuring tool: Detail's big photo first; 확대 (a lit tool put out) is the mouse as it is on
            # every page — it stays where it is (0.13.90: putting a tool out on Simple showed Detail)
            went = tool != "zoom" and self._tab() != "all"
            if went:
                self._go("all")
            v.set_tool(tool)
            self.lbl_status.setText(f"{TOOLS[tool]} — {TOOL_HINTS[tool]}" + (self.MEASURE_ON_DETAIL if went else ""))
            if self._tab() == "all":
                v.setFocus()
        elif key.startswith("chan:"):
            ch = key[5:]
            if checked is False and ch == self._channel:  # clicked the lit filter again
                ch = "rgb"
            if ch == "af" and not self._af_possible():
                self._sync_palette()                       # (the button goes out again)
                return
            self._push_history()
            self._channel = ch
            self._apply_adjust()
            if ch == "af":
                self.lbl_status.setText(keys("모의 AF — 컬러 사진에서 계산한 그림입니다 (실제 자가형광 사진이 아님 · 판독용 아님) "
                                             "· 다시 누르면 컬러 (Ctrl+Z)"))
        elif key.startswith("op:"):
            self._push_history()
            op = key[3:]
            self._ops.append(op)
            self._apply_adjust()
            self.lbl_status.setText(keys(f"{imaging.OP_LABELS.get(op, op)} 적용 (실행 취소: Ctrl+Z)"))
        elif key.startswith("adj:"):
            self._show_slider(key)
        elif key in ("auto", "negative"):
            self._push_history()
            attr = "_auto" if key == "auto" else "_invert"
            setattr(self, attr, (not getattr(self, attr)) if checked is None else checked)
            self._apply_adjust()
        elif key == "undo":
            self._undo()
        elif key == "original":
            self._original()
        elif key == "histogram":
            self._histogram()
        elif key in self.ZOOMS:
            self._zoom_command(key)
        elif key in self.TURNS:
            self._turn_command(key)
        elif key in ("prev", "next"):
            self._step_shown(-1 if key == "prev" else 1)
        elif key in ("pin_undo", "pin_clear", "pin_note"):
            self._pin_command(key)
        elif key in ("annot_undo", "annot_clear"):
            # the measurements are on Detail's big photo: taken away there, whichever page is on screen
            # (0.13.90 — before, Simple · Multi · 16장 보기 · 3D went to Detail for it)
            had = v.annotation_count
            v.undo_annotation() if key == "annot_undo" else v.clear_annotations()
            if key == "annot_clear":
                self._on_measured("")
            if self._tab() != "all":
                self.lbl_status.setText("지울 측정이 없습니다" if not had else
                                        "Detail의 큰 사진에서 마지막 측정을 지웠습니다" if key == "annot_undo" else
                                        "Detail의 큰 사진에서 측정 · 글자를 모두 지웠습니다")
        elif key == "copy":
            self._copy_view()
        elif key == "save_file":
            self._save_view_file()
        elif key in ("save", "save_record"):
            self._save_view_record()
        elif key == "print":
            self._print_view()
        elif key == "discpair":               # Glaucoma ▾ 스테레오 보기 (the 청구용 한 장 is in it)
            self.open_stereo()
        elif key == "glaucoma":
            self.open_glaucoma()
        elif key == "timeline":
            self.open_glaucoma(start="timeline")
        elif key == "rd3d":                   # 박리 3D (0.13.66): the way chosen last
            self.open_rd3d()
        elif key in ("rd3d_whole", "rd3d_eye"):
            self.open_rd3d(key[5:])
        # -- command toolbar ---------------------------------------------------------
        elif key == "input":                        # 환자 입력 (VK-2 INPUT DATA): a patient typed in by hand
            self.input_patient()
        elif key == "search":                       # 환자 검색: the patient list, the cursor in 환자 ID
            self.show_patient_list(search=True)
        elif key == "list":                         # 환자 목록 (VK-2 OPEN LIST): the window up / away
            if self.patient_list.isHidden() if checked is None else checked:
                self.show_patient_list()
            else:
                self.patient_list.hide()
        elif key == "view3d":                    # 3D, and again: back to the view before it
            if self._pano_on():                  # from 파노라마 3D: the plain 3D eye (the show stops)
                self._pano3d = False
                if self._show.playing:
                    self._show.stop()
                self._sync_views()
            elif self._tab() in ("3d", "3d2"):   # back to the photos (Simple as it was · Multi · Detail)
                self._leave_3d()
            elif self._tab() in ("multi", "grid"):
                self._open_3d_from_picks()       # Simple's two: both; more picked: which of them?
            else:
                self._go_3d()
        elif key == "pano3d":                    # 파노라마 3D (0.13.49): the scan and the way in, on the photo selected
            if self._pano_on():                  # (0.13.75: and again — back to the photos, as [3D] again)
                self._pano3d = False
                if self._show.playing:
                    self._show.stop()
                self._leave_pano3d()             # (the 3D page as [3D] opens it, for the next time)
                self._leave_3d()
            else:
                self.open_pano3d()
        elif key in ("pano3d_side", "pano3d_alone"):
            self.open_pano3d(side=key == "pano3d_side")
        elif key == "pano3d_loop":               # 반복 재생 (0.13.53): on — and it starts; off — the round ends there
            self.set_pano3d_loop(not self.settings.pano3d_loop)
        elif key in ("pano3d_ax_h", "pano3d_ax_v", "pano3d_ax_hv"):   # 중심각 (0.13.82): 좌우 · 상하 · 둘 다
            self.set_pano3d_axes(key[10:])
        elif key == "pano3d_video":              # 동영상으로 저장 (0.13.82)
            self.save_pano3d_video()
        elif key.startswith("view:"):            # Simple · Multi (16장) · Detail
            self._show_view(key[5:], toggle=True)
        elif key == "montage":
            self.open_montage()
        elif key == "samples":
            self.open_samples()
        elif key == "wide_compare":
            self.toggle_wide_compare(checked)
        elif key.startswith("explain:"):         # 병변 표시 · 광각 비교: 설명 모드, at that scene
            self.open_explain_mode(key[8:])
        elif key == "tools":
            self.tb_proc.setVisible(self.tb_proc.isHidden() if checked is None else checked)
        elif key == "edit":
            self._edit_image_asked()
        elif key in ("import", "import_files"):
            self._import_files()
        elif key == "import_dir":
            self._import_dir()
        elif key == "scan":
            self._scan_now()
        elif key == "settings":
            self._open_settings()
        elif key == "exit":
            if QMessageBox.question(self, "종료", "프로그램을 종료할까요? (자동 가져오기도 멈춤)") \
                    == QMessageBox.StandardButton.Yes:
                self.close()
        self._sync_palette()
        self.acts["list"].setChecked(self.patient_list.isVisible())

    def _photo_view(self) -> ImageView | None:
        """The 2D view the photo looked at is on, on the page on screen: Detail's big photo, or the photo's cell
        on Simple · Multi — None on 16장 보기 · 3D (no photo there to zoom or turn) and with no photo looked at."""
        host = self._field3d_host(self.current) if self.current is not None else None
        view = host[0] if host is not None else None
        return view if view is not None and view.has_image() else None

    def _zoom_command(self, key: str) -> None:
        """화면 맞춤 ▾ — 화면에 맞춤 · 100 · 200 · 400 · 800 % — on the page on screen, as the 0 and 1 keys there
        (0.13.90): the photo looked at — on Simple · Multi its cell (framed in blue), on Detail the big photo; on
        3D 화면에 맞춤 is the eye's 처음 보기. 16장 보기 has nothing to fit (the button is off there)."""
        tab = self._tab()
        if tab in ("3d", "3d2"):
            if key == "fit":
                self.eye3d.home() if tab == "3d" else self.pair3d.reset_views()
            else:                                  # (off there: a call from elsewhere)
                self.lbl_status.setText("배율(100 ~ 800%)은 사진에서 — 3D 안구는 휠 · + − 로 확대합니다")
            return
        view = self._photo_view()
        if view is None:
            self.lbl_status.setText("화면 맞춤 — 크게 보고 있는 사진이 없습니다" if tab == "grid" else
                                    "화면 맞춤 — 보고 있는 사진이 없습니다")
            return
        factor = self.ZOOMS[key]
        if factor is None:
            view.fit(animate=True)
            return
        # 100 % = one pixel of the photo to one of the screen, as on Detail's big photo (the photo at its own
        # size): a cell shows it reduced, so it is zoomed by as much more
        if view is not self.view2d:
            whole = self.view2d.pixmap().width() if self.view2d.has_image() else 0
            if not whole and self.current is not None:
                try:
                    whole = int(self.current["width"] or 0)
                except (KeyError, IndexError, TypeError, ValueError):
                    whole = 0
            shown = view.pixmap().width()
            if whole > 0 and shown > 0:
                factor *= whole / shown
        view.zoom_to(factor, animate=True)

    def _turn_command(self, key: str) -> None:
        """회전 ▾ (오른쪽 · 왼쪽 90° · 상하 · 좌우반전) on the photo looked at, on the page on screen (0.13.90 — before,
        Simple · Multi went to Detail first): its cell on Simple · Multi turns, and Detail's big photo with it (the
        same photo — what 복사 · 저장 · 인쇄 take, and what Detail then shows). Off on 16장 보기 · 3D."""
        view = self._photo_view()
        if view is None:
            self.lbl_status.setText("회전 — 사진이 크게 보이는 화면(Simple · Multi · Detail)에서 돌립니다")
            return
        if key in ("rot_cw", "rot_ccw"):
            view.rotate90(key == "rot_cw")
        else:
            view.flip(key == "flip_h")
        if view is not self.view2d:
            self.view2d.set_orientation(view.orientation())   # (one turn for the photo: the cell's)

    def _sync_page_commands(self) -> None:
        """The 2D view commands are on where they have something to work on (0.13.90): 화면 맞춤 · 100 ~ 800 % and
        회전 ▾ on Simple · Multi · Detail; on 3D 화면 맞춤 only (처음 보기); on 16장 보기 none of them — they are out
        (grey), not a way to another page."""
        if not hasattr(self, "_acts_of"):
            return
        tab = self._tab()
        flat = tab in ("multi", "all")
        for key in self.ZOOMS:
            on = flat or (key == "fit" and tab in ("3d", "3d2"))
            for a in self._acts_of.get(key, ()):
                a.setEnabled(on)
        for key in self.TURNS:
            for a in self._acts_of.get(key, ()):
                a.setEnabled(flat)

    def _show_slider(self, key: str) -> None:
        """VK-2 GAMMA / CONTST / BRIGHT: a slider pops up next to the button."""
        pop = {"adj:gamma": self.pop_gamma, "adj:contrast": self.pop_contrast, "adj:bright": self.pop_bright}[key]
        btn = self.tb_proc.widgetForAction(self.acts[key])
        if btn is not None and btn.isVisible():
            pop.adjustSize()
            area = self.toolBarArea(self.tb_proc)
            if area == Qt.ToolBarArea.BottomToolBarArea:
                pos = btn.mapToGlobal(QPoint(0, -pop.height() - 2))
            elif area == Qt.ToolBarArea.RightToolBarArea:
                pos = btn.mapToGlobal(QPoint(-pop.width() - 2, 0))
            else:
                pos = btn.mapToGlobal(QPoint(0, btn.height() + 2))
        else:
            pos = QCursor.pos()
        pop.show_at(pos)

    def _on_measured(self, text: str) -> None:
        self.lbl_measure.setText(text)
        self.lbl_measure.setVisible(bool(text))
        if text:
            self.lbl_status.setText(text)

    def _histogram(self) -> None:
        if self.current is None:
            return
        rgb = self._processed(self.current)
        if rgb is None:
            return
        self._push_history()
        dlg = HistogramDialog(imaging.histogram(rgb), self._levels, self)

        def on_levels(lo, hi):
            self._levels = (lo, hi)
            self._schedule_adjust()

        dlg.levelsChanged.connect(on_levels)
        dlg.exec()

    # -- navigation (VK-2 previous / next) ------------------------------------------------
    def _step(self, d: int) -> None:
        """이전 / 다음 (PageUp · PageDown, ← · →, ◀ ▶ at the sides of a photo): the photo before
        / after the one shown — of the photo list; on Simple with picked photos the picked one
        before / after (the photo list's ← / →; the toolbar's 이전 / 다음: ``_step_shown``)."""
        cur = self.current["id"] if self.current is not None else None
        if self._tab() == "multi" and cur in self._picks:
            ids = list(self._picks)
            k = ids.index(cur) + d
            if 0 <= k < len(ids) and ids[k] != cur:
                self._select_from_multi(ids[k])
            return
        if self._tab() == "grid":              # 16장 보기: through every photo (the list has one exam's)
            ids = [i for i, _eye, _day in self._listed]
            if cur in ids:
                k = ids.index(cur) + d
                if 0 <= k < len(ids) and ids[k] != cur:
                    self._select_from_multi(ids[k])
            return
        if self._nothing_shown():              # nothing selected: no photo to go on from (0.13.81 — before,
            return                             # the list's first photo came up, not selected)
        n = self.thumbs.count()
        if n == 0:
            return
        i = self.thumbs.currentRow() + d
        if 0 <= i < n:
            if self._tab() in ("all", "3d", "3d2"):
                self._pass_pick(self.thumbs.item(i).data(Qt.ItemDataRole.UserRole))
            self.thumbs.setCurrentRow(i)
            if self._tab() == "3d2":           # 여러 장 3D (0.13.88): the photo stepped to takes the place of the one
                self._refill_multis()          # left, in the eyes too (before, only the list's selection moved —
                                               # Detail then showed a photo that was not selected)

    def _pass_pick(self, new: int) -> None:
        """Detail · 3D, ◀ ▶ (← / →, 이전 / 다음): the photo shown is selected — the one stepped to takes its place
        among the photos selected, with its number, as ◀ ▶ on a cell of Simple (0.13.81: what is large is what
        is selected, framed in the list, and Simple shows it in that place; before, the frame stayed on the photo
        left, and a click on it took Detail to Simple). A photo selected already is only shown."""
        cur = self.current["id"] if self.current is not None else None
        if cur is None or new == cur or cur not in self._picks or new in self._picks:
            return
        self._picks[self._picks.index(cur)] = new
        if cur in self._carried:
            self._carried.remove(cur)
        self._pick_pre = None
        self._mark_picks()
        self._fit_multi_count()

    def _eye_ids(self, image_id: int) -> list[int]:
        """The photos of the list of the same eye as ``image_id`` (OD · OS), in the list's order
        (newest first); [] for a photo that is not in the list or of neither eye."""
        photos = [(i, e) for i, e, _day in self._listed]   # (of every 날짜 책갈피)
        eye = next((e for i, e in photos if i == image_id), None)
        return [i for i, e in photos if e == eye] if eye in EYES else []

    def _cell_neighbours(self, image_id: int) -> tuple[int | None, int | None]:
        """For a cell of Simple · Multi: the photo of the same eye before (newer) and after (older)
        ``image_id`` in the photo list, passing over the ones on the other cells."""
        if image_id not in self._picks:
            return None, None
        ids = [i for i in self._eye_ids(image_id) if i == image_id or i not in self._picks]
        if image_id not in ids:
            return None, None
        k = ids.index(image_id)
        return (ids[k - 1] if k > 0 else None), (ids[k + 1] if k + 1 < len(ids) else None)

    def _step_cell(self, image_id: int, d: int) -> None:
        """◀ ▶ at the sides of a cell of Simple · Multi (or ← / → in it): in that cell, in place of its
        photo, the photo of the same eye before / after it (newer / older) — the cell keeps its place
        and number, the photo there is selected with its own processing. With nothing picked (all the
        photos of the list on the page): the photo before / after, as the photo list."""
        if image_id not in self._picks:
            if self.current is None or self.current["id"] != image_id:
                self._select_from_multi(image_id)
            self._step(d)
            return
        new = self._cell_neighbours(image_id)[0 if d < 0 else 1]
        if new is None:
            return
        self._picks[self._picks.index(image_id)] = new
        self._pick_pre = None
        self._mark_picks()
        self._select_from_multi(new)                   # (its own processing, if it was here before)
        if self._tab() == "multi":
            self._fill_multi()
        row = self.db.get_image(new)
        if row is not None:
            self.lbl_status.setText(f"{row['laterality'] or ''} {row['exam_date'] or ''} — ◀ ▶: 같은 눈의 "
                                    "이전 / 다음 사진")

    def _step_shown(self, d: int) -> None:
        """이전 / 다음 of the toolbar (PageUp · PageDown): what ◀ ▶ at the sides of the photo shown do —
        Simple · Multi with picked photos: in the selected cell the photo of the same eye before / after
        it (``_step_cell``); elsewhere the photo before / after of the photo list (``_step``)."""
        cur = self.current["id"] if self.current is not None else None
        if self._tab() == "multi" and cur in self._picks:
            self._step_cell(cur, d)
        else:
            self._step(d)

    def _sync_navs(self) -> None:
        """◀ ▶ are at a photo's sides only where there is a photo to go to: Detail — before / after
        it in the photo list; Simple · Multi — the photo of the same eye before / after it, in its cell."""
        i, n = self.thumbs.currentRow(), self.thumbs.count()
        self.nav2d.set_available(i > 0, 0 <= i < n - 1)
        split = self._tab() == "multi"
        for cell in self.multi.cells:
            before, after = (self._cell_neighbours(cell.image_id) if split and cell.image_id is not None
                             else (None, None))
            cell.nav.set_available(before is not None, after is not None)

    def keyPressEvent(self, e) -> None:
        """← / → not taken by the control with the keyboard: the photo before / after (as PageUp · PageDown)."""
        if (e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self._tab() in ("all", "multi")
                and not e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier):
            self._step(-1 if e.key() == Qt.Key.Key_Left else 1)
            return
        super().keyPressEvent(e)

    # -- output: clipboard / file / patient record / print -----------------------------------
    def _field3d_shown(self) -> bool:
        """안저 입체 is what the screen shows of the photo looked at (its picture worked out)."""
        pane = self._field3d
        return bool(self._field3d_on and pane is not None and pane.host() is not None and pane.has_picture())

    def _rendered(self) -> QImage | None:
        if self.current is None or not self.view2d.has_image():
            return None
        if self._field3d_shown():               # 안저 입체 on the screen: that picture, as it is turned
            return self._field3d.image().copy()
        roi = self._ov_roi.isVisible()          # the 확대 화면 frames are for the screen only
        for item in self._ov_rois.values():
            item.setVisible(False)
        spots = any(it.isVisible() for it in self._spot_marks.items)    # so are the 의심 부위 frames
        self._spot_marks.set_visible(False)
        try:
            return self.view2d.render_image()
        finally:
            self._ov_roi.setVisible(roi)
            self._ov_sync_roi()
            self._spot_marks.set_visible(spots)

    def _copy_view(self) -> None:
        img = self._rendered()
        if img is not None:
            QApplication.clipboard().setImage(img)
            self.lbl_status.setText("클립보드에 복사했습니다 (측정·글자 포함)")

    def _save_view_file(self) -> None:
        img = self._rendered()
        if img is None:
            return
        stem = Path(self.current["original_path"] or self.current["file_path"]).stem
        path, _ = QFileDialog.getSaveFileName(self, "영상 저장", f"{stem}_편집.png",
                                              "PNG (*.png);;JPEG (*.jpg *.jpeg)")
        if path:
            img.save(path, quality=95)
            self.lbl_status.setText(f"저장했습니다: {path}")

    def _save_view_record(self) -> None:
        if self._field3d_shown():             # (an estimate drawn for explaining: not a photo of the record)
            self.lbl_status.setText("안저 입체는 환자 기록에 사진으로 저장하지 않습니다 — 파일 저장 · 복사 · 인쇄는 됩니다 "
                                    "(평면 사진으로 돌아가면 저장됩니다)")
            return
        if self._channel == "af":             # (it would be a photo of the patient's record among the real ones)
            self.lbl_status.setText("모의 AF는 환자 기록에 사진으로 저장하지 않습니다 — 파일 저장 · 복사 · 인쇄는 됩니다 "
                                    "(사진에 「모의 AF」가 적혀 나갑니다)")
            return
        img = self._rendered()
        if img is None:
            return
        rgb = from_qimage(img)
        steps = [imaging.OP_LABELS.get(o, o) for o in self._ops]
        note = "편집 영상" + (f" ({', '.join(steps)})" if steps else "")
        new_id = self.service.importer.add_derived(self.current, rgb, note)
        self.lbl_status.setText("편집 영상을 이 환자 기록에 추가했습니다")
        self._fill_dates()
        self._fill_thumbs(select_id=new_id)

    def _print_view(self) -> None:
        img = self._rendered()
        if img is None:
            return
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        if QPrintDialog(printer, self).exec() != QPrintDialog.DialogCode.Accepted:
            return
        row = self.current
        p = self.db.get_patient(row["patient_ref"]) if row["patient_ref"] else None
        header = "  ·  ".join(x for x in (
            (p["name"] or "") if p else "미분류", p["patient_id"] if p else "",
            (p["birth_date"] or "") if p else "", f"검사일 {row['exam_date'] or '-'} {row['exam_time'] or ''}",
            row["laterality"] or "", row["device"] or "") if x)
        painter = QPainter(printer)
        page = printer.pageLayout().paintRectPixels(printer.resolution())
        f = QFont()
        f.setPointSize(11)
        painter.setFont(f)
        line_h = painter.fontMetrics().height()
        painter.drawText(0, line_h, header)
        area_top = int(line_h * 1.8)
        avail_w, avail_h = page.width(), page.height() - area_top - line_h * 2
        scale = min(avail_w / img.width(), avail_h / img.height())
        tw, th = int(img.width() * scale), int(img.height() * scale)
        painter.drawImage(QRect(int((avail_w - tw) / 2), area_top, tw, th), img)
        painter.setPen(QColor(90, 90, 90))
        painter.drawText(0, area_top + th + line_h * 1.5, f"{APP_TITLE}  ·  {date.today().isoformat()}")
        painter.end()
        self.lbl_status.setText("인쇄를 보냈습니다")

    # -- multi view (VK-2 multiple images) ------------------------------------------------------
    def _multi_label(self, row, rank: int = 0) -> str:
        mod = MODALITY_LABELS.get(row["modality"] or "", "")
        num = f"<b style='color:#ffd60a'>{rank}</b>&nbsp; " if rank else ""
        return (f"{num}{eye_badge_html(row['laterality'])}&nbsp; "
                f"{row['exam_date'] or ''} {row['exam_time'] or ''}&nbsp; {mod}")

    def _small_photo(self, row, side: int) -> np.ndarray | None:
        """The photo at most ``side`` pixels across, for a cell of 다중 보기: from the whole photo when
        it is read already, else read reduced (a JPEG straight at 1/2 … 1/8 of its size), so 16 photos
        come up at once. Kept for the next screens (a photo's pixels never change: edits are new photos)."""
        key = (row["id"], side)
        if key in self._small:
            self._small.move_to_end(key)
            return self._small[key]
        full = self._cache.get(row["id"])
        larger = min((k for k in self._small if k[0] == row["id"] and k[1] >= side), key=lambda k: k[1], default=None)
        if larger is not None:                # (0.13.43: from the reduced copy there is — the layout changed
            small = imaging.downscale(self._small[larger], side)    # to smaller cells: not from the whole photo again)
        elif full is not None:
            small = imaging.downscale(full, side)
        else:
            path = self._image_path(row)
            if path is None:
                return None
            try:
                small = imaging.load_reduced(path, side)
            except Exception as exc:
                self.lbl_status.setText(f"영상을 열 수 없음: {exc}")
                return None
        self._small[key] = small
        while len(self._small) > SMALL_KEEP:
            self._small.popitem(last=False)
        return small

    def _multi_small(self, row, st: dict, n: int | None = None) -> np.ndarray | None:
        """Down-scaled photo for a multi cell with the processing state ``st``."""
        n = self.multi.count if n is None else n
        side = 1400 if n <= 4 else 900
        small = self._small_photo(row, side)
        if small is None:
            return None
        src = self._prepared(("small", row["id"], side), small, st.get("ops", []), st.get("channel", "rgb"), row)
        return self._toned(src, st)

    def _fill_multi(self, target: MultiView | None = None) -> None:
        """Fill the 다중 보기 page, or ``target`` (``_lay_multi``) — and 안저 입체, while it is on, lies on
        the cell the photo looked at has now (the cells were laid out again)."""
        self._lay_multi(target)
        if target is None:
            self._sync_field3d()

    def _lay_multi(self, target: MultiView | None = None) -> None:
        """Fill the 다중 보기 page, or ``target``: Simple's two photos (OD | OS) or the photos picked
        for Multi, each with its own processing; with none, consecutive photos from the shown one
        (VK-2: all of them when 화면 분할 fits the list)."""
        mv = target or self.multi
        if target is None:
            self._end_field_fx()              # (the cells are laid out again)
        ids = self._view_ids() if target is None else list(self._picks)
        if ids:                               # the newest OD | OS · the photos pinned · the one previewed
            n = mv.count
            items = []
            own = self._own_picks()
            for iid in ids[:n]:
                row = self.db.get_image(iid)
                small = self._multi_small(row, self._photo_state(iid), n) if row else None
                if small is None:
                    continue
                label = self._multi_label(row, self._picks.index(iid) + 1 if own and iid in self._picks else 0)
                items.append((iid, label, small))
            more = f" (화면에 {n}장 — 화면 분할을 늘리세요)" if len(self._picks) > n else ""
            pair = self._picks == self._default_picks and len(self._picks) == 2
            mv.set_mode_text("Simple — 최신 OD | OS" if pair else f"고정한 사진 {len(self._picks)}장{more}")
            mv.populate(items, self.current["id"] if self.current else None)
            if target is None:
                self._sync_navs()
                self._turn_cell_as_detail()
            return
        if target is None and self._blank_simple():   # 0.13.46: nothing chosen — nothing shown
            mv.set_mode_text("Simple")
            mv.populate([], None, empty=self.BLANK_SIMPLE)
            self._sync_navs()
            return
        mv.set_mode_text("")
        ids = self._strip_ids()
        if not ids:
            mv.populate([], None, empty="사진이 없습니다" if self._patient_ref is not None else "")
            return
        cur = self.current["id"] if self.current else ids[0]
        start = ids.index(cur) if cur in ids else 0
        n = mv.count
        start = max(0, min(start, len(ids) - n)) if len(ids) > n else 0
        items = []
        st = self._snapshot()                 # (every cell with the processing on screen)
        for iid in ids[start:start + n]:
            row = self.db.get_image(iid)
            small = self._multi_small(row, st, n) if row else None
            if small is None:
                continue
            items.append((iid, self._multi_label(row), small))
        mv.populate(items, cur)
        if target is None:
            self._sync_navs()
            self._turn_cell_as_detail()

    def _cell_view(self, image_id: int | None) -> ImageView | None:
        """The view of the cell of Simple · Multi that shows ``image_id`` (one in the layout); None: no cell does."""
        cell = next((c for c in self.multi.cells if image_id is not None and c.image_id == image_id
                     and not c.isHidden()), None)
        return cell.view if cell is not None and cell.view.has_image() else None

    def _turn_cell_as_detail(self) -> None:
        """The photo looked at is turned in its cell as on Detail's big photo (회전 ▾ there, then back to Simple ·
        Multi — 0.13.90): one turn for the photo on both."""
        view = self._cell_view(self.current["id"] if self.current is not None else None)
        if view is not None:
            view.set_orientation(self.view2d.orientation())

    def _select_from_multi(self, image_id: int) -> None:
        self._multi_lock = True
        try:
            for i in range(self.thumbs.count()):
                if self.thumbs.item(i).data(Qt.ItemDataRole.UserRole) == image_id:
                    self.thumbs.setCurrentRow(i)
                    break
            if self.current is None or self.current["id"] != image_id:
                # a photo hidden by the strip filters — or the list's own photo already, while another
                # one (hidden by the filters) was on screen
                self._show_image(image_id)
        finally:
            self._multi_lock = False
        self.multi.mark_selected(self.current["id"] if self.current else None)

    # -- 3D ----------------------------------------------------------------------
    def _load_mapping(self, row) -> None:
        prof = get_profile(row["profile"])
        for control in (self.sp_fov, self.c_fovtype, self.c_proj, self.sp_roll, self.b_save_map,
                        self.c_device3d, self.c_eye3d, self.b_mark_fovea, self.b_mark_disc, self.b_redetect3d):
            control.setEnabled(True)
        for w in (self.sp_fov, self.c_fovtype, self.c_proj, self.sp_roll):
            w.blockSignals(True)
        self.sp_fov.setValue(photos.field_of(row))     # (0.13.82: an unknown camera — its own size)
        self.c_fovtype.setCurrentIndex(max(self.c_fovtype.findData(row["fov_type"] or prof.fov_type), 0))
        self.c_proj.setCurrentIndex(max(self.c_proj.findData(row["projection"] or prof.projection), 0))
        self.sp_roll.setValue(0)
        for w in (self.sp_fov, self.c_fovtype, self.c_proj, self.sp_roll):
            w.blockSignals(False)
        self._push_mapping()

    def _push_mapping(self) -> None:
        row = self.current
        prof = get_profile(row["profile"]) if row else get_profile(None)
        self.eye3d.set_mapping(fov_deg=self.sp_fov.value(), fov_type=self.c_fovtype.currentData(),
                               projection=self.c_proj.currentData(), viewpoint=prof.viewpoint,
                               roll_deg=self.sp_roll.value(), radial_c=prof.radial_c)
        if row is not None:
            circle, disc, fovea = self._marks_of(row)
            d3, f3 = self._marks_for_3d(row)
            self.eye3d.set_landmarks(row["laterality"], d3, f3, circle, align=self.c_align3d.isChecked())
            # the 2D measurements use the same eye geometry as the 3D view
            self.view2d.geometry = measure.Geometry(
                *circle, fov_deg=self.sp_fov.value(), fov_type=self.c_fovtype.currentData(),
                projection=self.c_proj.currentData(), viewpoint=prof.viewpoint,
                radial_c=prof.radial_c) if circle and (row["modality"] not in ("montage", "disc", "glaucoma")
                                                      or self._montage_definition(row)) else None
        self._push_pins()
        self._push_rd()
        self.lbl_3d.setText(self._placement_text())
        both = row is not None and row["disc_x"] is not None and row["fovea_x"] is not None
        known = row is not None and self._field_known(row)
        self.b_fit_fov.setEnabled(bool(both) and not known)      # (0.13.78: a camera's own field stays)
        self.b_fit_fov.setToolTip(self.FIT_FOV_KNOWN if known else self.FIT_FOV_TIP)
        self._refresh_photo3d()

    def _placement_text(self) -> str:
        """What the 3D view did with the photo: how much retina it covers and where it was put."""
        tmax = math.degrees(self.eye3d.theta_max)
        pl = self.eye3d.placement
        lines = [f"망막 범위: 사진 중심에서 {tmax:.0f}° (안구 중심각 {2 * tmax:.0f}°)"]
        span = self.eye3d.cover_span() if self.eye3d.field_from_cover else None
        if span:                                # a montage: the map is a circle around all its photos
            lines = [f"촬영 범위: {mt_span_text(span)} (안구 중심각, 대략)"]
        row = self.current
        reach = (photos.piece_range(row) if row is not None and not span
                 and abs(self.sp_fov.value() - photo_field(row)) < 0.05 else None)
        if reach is not None:                   # (0.13.83: a piece of an Optos photo — not 100° about its middle)
            lines = [PIECE_RANGE_TEXT.format(near=reach[0], far=reach[1])]
        where = {"fovea": "황반을 안구 뒤쪽 한가운데(후극)에 맞춤",
                 "disc": "황반이 사진에 없어 시신경 유두를 코쪽 제자리에 맞춤",
                 "centre": "황반·시신경 유두를 찾지 못해 사진 중심을 후극에 둠",
                 "off": "사진 중심을 후극에 둠 (실제 위치에 맞춤 꺼짐)"}[pl.by]
        if pl.by in ("fovea", "disc") and pl.offset_deg >= 0.5:
            where += f" — 사진 중심은 후극에서 {pl.offset_deg:.0f}°"
        piece = photos.piece_deg(row) if row is not None else None
        if piece is not None and pl.by in ("centre", "off"):     # (0.13.83: a piece of an Optos photo)
            where = PIECE_TEXT.format(deg=piece)
        lines.append(where)
        guess = photos.field_guess(row) if row is not None else None
        if guess is not None and abs(self.sp_fov.value() - guess) < 0.05:
            lines.append(f"화각을 모르는 사진: 황반–유두 거리로 {guess:g}°로 맞춤 "
                         f"(기본 {get_profile(row['profile']).fov_deg:g}° 대신 — 장비 화각을 알면 사진 맞춤에서 바꾸세요)")
        if pl.distance_deg is not None:
            off = abs(pl.distance_deg / placement.DISC_FOVEA_DEG - 1.0)
            lines.append(f"황반–유두 {pl.distance_deg:.1f}° · {pl.distance_mm:.1f} mm (보통 약 4.5 mm)"
                         + (" — 화각이 실제와 다를 수 있습니다" if off > 0.2 else ""))
        return "\n".join(lines)

    def _on_mapping(self, *_):
        self._push_mapping()

    def _on_align(self, on: bool) -> None:
        self.settings.align3d = bool(on)
        self.settings.save()
        self._push_mapping()

    FIT_FOV_TIP = ("화각을 모르는 사진: 황반과 시신경 유두 사이가 보통 거리(약 4.5 mm)가 되도록 화각을 정합니다\n"
                   "(이 거리는 사람마다 조금 다르므로 대략 맞춰집니다 — 장비의 화각을 알면 그 값을 쓰세요)")
    FIT_FOV_KNOWN = ("이 장비는 화각이 정해져 있어 그대로 씁니다 (예: RetiCam 3100 Plus 176°)\n"
                     "— 황반–유두 거리는 사람마다 달라 사진마다 다른 화각이 나오므로 쓰지 않습니다")

    @staticmethod
    def _field_known(row) -> bool:
        """The photo's field of view is the camera's own (photos.field_known)."""
        return photos.field_known(row)

    def _fit_fov(self) -> None:
        """황반–유두 거리로 크기 맞춤: the field of view that puts the two 4.5 mm apart — for a photo of an
        unknown camera only (0.13.78)."""
        row = self.current
        cam = self._photo_camera(row) if row is not None else None
        if cam is None or row["disc_x"] is None or row["fovea_x"] is None or self._field_known(row):
            return
        fov = placement.fit_fov(cam, (row["fovea_x"], row["fovea_y"]), (row["disc_x"], row["disc_y"]))
        if fov is None:
            self.lbl_status.setText("황반–유두 거리로 화각을 정할 수 없습니다")
            return
        self.sp_fov.setValue(round(fov, 1))        # → _on_mapping
        self.lbl_status.setText(f"화각을 {fov:.1f}°로 맞췄습니다 (황반–유두 4.5 mm 기준) — [화각·투영 저장]으로 저장")

    def _save_mapping(self) -> None:
        if self.current is None or not self.view2d.has_image():
            return
        self.db.update_image(self.current["id"], fov_deg=self.sp_fov.value(),
                             fov_type=self.c_fovtype.currentData(), projection=self.c_proj.currentData())
        photos.set_source(self.db, self.current["id"], "fov_deg", "manual")   # (no longer a guess: 0.13.82)
        self.current = self.db.get_image(self.current["id"])
        self._fill_info(self.current)
        self.lbl_status.setText("이 영상의 화각·투영을 저장했습니다")

    def _on_cut(self, v: int) -> None:
        if self._show.active():               # the user takes over from the presentation
            self._show.stop()
            self.s_cut.blockSignals(True)
            self.s_cut.setValue(v)
            self.s_cut.blockSignals(False)
        if self.r_in.isChecked():             # 0.13.53: 내부 — how deep the eye point sits (동공 … 망막)
            self._cut_values["inside"] = v
            self.eye3d.set_in_depth(self._inside_z(v))
            return
        mode = self.c_view3d.currentData()
        self._cut_values[mode] = v
        if mode == "section":                 # 0: through the axis (half) … 100: closed
            self._tween._finish()
            self.eye3d.half = 1.0 - v / 100.0
        else:
            self.eye3d.cut = v / 100.0 if v < 100 else 1.0
            self.eye3d.cut_changed()          # (opened 15 % or more: the wheel zooms, no way in)
        self.eye3d.update()

    # -- 세로 단면 · 망막 투시 · 슬릿 스캔 -------------------------------------------------
    def _sync_view_combo(self, mode: str) -> None:
        """Show ``mode`` in the selector and its depth on the slider (no signals)."""
        self.c_view3d.blockSignals(True)
        self.c_view3d.setCurrentIndex(max(0, self.c_view3d.findData(mode)))
        self.c_view3d.blockSignals(False)
        self._sync_view_buttons()
        self._sync_cut_slider()

    # 내부 깊이 (0.13.53): the 깊이 막대 inside the eye — 100 (동공) … 0 (망막), at first where the way in ends
    INSIDE_DEPTH0 = 56

    def _inside_z(self, v: int) -> float:
        lo, hi = EyeView.IN_DEPTH
        return lo + (hi - lo) * v / 100.0

    def _sync_cut_slider(self, inside: bool | None = None) -> None:
        """The 깊이 slider (and its bar) for where one looks from: outside the depth of the cut (앞쪽 절개 ·
        세로 단면), inside the eye how deep the eye point sits — the bar is there either way (0.13.53)."""
        inside = self.r_in.isChecked() if inside is None else inside
        mode = "inside" if inside else (self.c_view3d.currentData() or "front")
        self.s_cut.blockSignals(True)
        self.s_cut.setRange(*((-30, 100) if mode == "front" else (0, 100)))
        self.s_cut.setValue(self._cut_values[mode])
        self.s_cut.blockSignals(False)
        self.depth_bar.set_ends(*(("동공", "망막") if inside else ("닫힘", "절반" if mode == "section" else "깊게")))
        if inside:
            self.eye3d.set_in_depth(self._inside_z(self._cut_values["inside"]))
        self.s_cut.setEnabled(True)
        self.depth_bar.update()

    def _set_3d_view(self, mode: str, animate: bool = True) -> None:
        """앞쪽 절개 (front) or 세로 단면 (section), gliding to a fitting camera."""
        self._show.stop()
        self._sync_view_combo(mode)
        eye = self.eye3d
        eye.journey_leave()
        # the front stays closed while the section plane moves; the front cut opens at the end
        eye.cut = 1.0
        if mode == "section":
            goal, half, done = eye.section_pose(), 1.0 - self._cut_values["section"] / 100.0, None
        else:
            goal = None if eye.half < 0.5 else {
                "yaw": 38.0, "pitch": 18.0, "dist": eye.DIST0, "target": (0.0, 0.0, 0.0)}
            half, done = 0.0, lambda: self._on_cut(self.s_cut.value())
        if not self.r_out.isChecked():       # 내부: applies when going back outside
            goal = None
        self._tween.go(goal, half, eye.xray, duration=0.9 if animate else 0.0, done=done)
        self._apply_fov_marks()

    def _on_xray(self, on: bool) -> None:
        if self._show.active():               # stopping syncs the box to the eye: keep the user's choice
            self._show.stop()
            self.c_xray3d.blockSignals(True)
            self.c_xray3d.setChecked(on)
            self.c_xray3d.blockSignals(False)
        self._tween.go(None, self.eye3d.half, 1.0 if on else 0.0, duration=0.6)

    def _apply_fov_marks(self, *_) -> None:
        on = self.c_fov3d.isChecked()
        self._show.show_fov = on
        if self._show.playing:                # the presentation draws its own
            return
        eye = self.eye3d
        eye.fov_sweep = eye.fov_alpha = eye.fov_ring = 1.0 if on else 0.0
        eye.update()

    def _on_fov_marks(self, on: bool) -> None:
        self._apply_fov_marks()

    def _on_side_photo(self, on: bool) -> None:
        if on:
            self._twin_away()                     # (파노라마 3D 상하 + 좌우's second eye: the photo instead)
        self.scan_photo.setVisible(on)
        self.eye3d.black = on or self._full3d is not None
        if on:
            total = max(2, self.split3d.width())
            sizes = [total // 2, total - total // 2]
            self.split3d.setSizes([0] * (self.split3d.count() - 2) + sizes)
        self.eye3d.update()

    def _toggle_scan(self) -> None:
        if self._show.playing:
            self._show.stop()
            return
        self._show.xray_after = self.c_xray3d.isChecked()
        if self.current is None:
            self.lbl_status.setText("사진을 먼저 고르세요")
            return
        if self._tab() != "3d":
            self._go("3d")
        if not self.r_out.isChecked():
            self.r_out.setChecked(True)
        if not self.c_side3d.isChecked() and not self._twin_on():   # (상하 + 좌우: the two eyes instead)
            self.c_side3d.setChecked(True)
        self._tween._finish()
        if self.eye3d.detail != "detailed":   # the presentation shows the realistic eye (not saved as the look)
            self._set_3d_detail("detailed", save=False)
        self._show.show_fov = self.c_fov3d.isChecked()
        if self._show.first().stage in ("section", "hsection"):
            self.eye3d.cut = 1.0              # 세로 · 가로 단면: no front cut
            self._cut_values["section"] = 0
            self._sync_view_combo("section")
        else:                                 # right / left: on the eye opened at the front
            self._cut_values["front"] = 25
            self._sync_view_combo("front")
        self._show.start()
        self._scan_buttons("■ 멈춤")
        self.eye3d.setFocus()
        self.lbl_status.setText("슬릿 스캔 — 안구를 누르거나 돌리면 멈춥니다")

    def _sync_from_eye(self) -> None:
        """After the presentation: 세로 단면 at the eye's depth (or the front cut), 망막 투시 as the eye shows it."""
        if self.eye3d.half > 0.01:
            self._cut_values["section"] = round(100.0 * (1.0 - self.eye3d.half))
            self._sync_view_combo("section")
        else:
            self._cut_values["front"] = round(100.0 * self.eye3d.cut) if self.eye3d.cut < 1.0 else 100
            self._sync_view_combo("front")
        self.c_xray3d.blockSignals(True)
        self.c_xray3d.setChecked(self.eye3d.xray > 0.5)
        self.c_xray3d.blockSignals(False)

    def _scan_buttons(self, text: str) -> None:
        """슬릿 스캔 running (■ 멈춤) or not (▶ 슬릿 스캔): the words on the card's button, the picture on the bar's."""
        self.b_scan2.setText(text)
        if text.startswith("■"):
            self._bar_icon(self.b_scan, "scan_stop", "멈춤", "슬릿 스캔을 멈춥니다 (안구를 누르거나 돌려도 멈춥니다)")
        else:
            self._bar_icon(self.b_scan, "slit_scan", "슬릿 스캔", self.SCAN_TIP)

    def _play_intro3d(self) -> None:
        """3D opened (0.13.46): from outside, the eye cut across (가로 단면, seen from above) with its 좌우
        field of view, the slit crossing the photo and the retina left to right — then the section closes
        and the view goes in through the cornea to look at the retina from inside (내부). A touch stops it."""
        if self._tab() != "3d" or self.current is None or self._show.playing or not self.eye3d.isVisible():
            return
        side = bool(self.settings.pano3d_side)
        self._intro = {"direction": self._show.direction, "side": side}
        axes = self._pano_axes()
        two = axes == "hv"
        self._show.direction, self._show.turn_after = self.PANO_WAYS[axes], False
        self._twin_shown(two)                     # (laid out first: each eye's view is fitted to its pane)
        self._toggle_scan()
        if not side and self.c_side3d.isChecked():
            self.c_side3d.setChecked(False)  # 안구만: the eye on the whole page
        if two and self._show.playing:
            self._twin_play(self._show.started)
        what = ("상하 · 좌우를 두 안구에서 함께 슬릿 스캔한" if two else f"{self.PANO_AXES_TEXT[axes]} 슬릿 스캔")
        self.lbl_status.setText("파노라마 3D" + (" 반복 재생" if self.settings.pano3d_loop else "")
                                + f" — {what} 다음 안구 안으로 들어갑니다 (안구를 누르거나 돌리면 멈춥니다)")

    # 파노라마 3D 중심각 (0.13.82): which section's central angle is shown — 좌우 (가로 단면, as before), 상하
    # (세로 단면) or both at once, each on its own eye: 상하 on a second eye on the left, 좌우 on the 3D eye
    # (which then goes in, as before)
    PANO_AXES = ("h", "v", "hv")
    PANO_WAYS = {"h": "right", "v": "down", "hv": "right"}
    PANO_AXES_TEXT = {"h": "좌우", "v": "상하", "hv": "상하 · 좌우"}
    TWIN_WAY = "down"            # 상하 + 좌우: the second eye's slit (세로 단면, top to bottom)
    TWIN_AWAY_S = 0.6            # … and how long it takes to make room as the 3D eye goes in

    def _twin_eye(self) -> EyeView:
        """The second eye of 파노라마 3D 상하 + 좌우 (made the first time it is wanted): left of the 3D eye,
        the same photo cut 세로 (상하) while the 3D eye is cut 가로 (좌우), the slit over both at once."""
        twin = getattr(self, "eye3d_twin", None)
        if twin is None:
            twin = EyeView()
            twin.hide()
            twin.wheel_mode, twin.pick_walk = "zoom", False
            twin.glError.connect(lambda _msg: twin.hide())
            twin.interacted.connect(self._pano_touched)
            self.split3d.insertWidget(0, twin)
            self.eye3d_twin = twin
            self._show_twin = SlitScanShow(twin, None, self)
            self._show_twin.stopped.connect(self._twin_stopped)
        return twin

    def _twin_on(self) -> bool:
        twin = getattr(self, "eye3d_twin", None)
        return twin is not None and not twin.isHidden()

    def _twin_shown(self, on: bool) -> None:
        """Two eyes side by side (상하 | 좌우) on the 3D page — the photo beside the eye put away meanwhile
        (``_leave_pano3d`` puts it back) — or the 3D eye alone again."""
        if not on:
            self._twin_away()
            return
        twin = self._twin_eye()
        if getattr(self, "_twin_tween", None) is not None:
            self._twin_tween.stop()
        if self.c_side3d.isChecked():
            self.c_side3d.setChecked(False)
        twin.take_photo_from(self.eye3d)
        twin.show()
        total = max(2, self.split3d.width())
        self.split3d.setSizes([total // 2, total - total // 2, 0])

    def _twin_play(self, t0: float | None = None) -> None:
        """The second eye's slit scan, in step with the 3D eye's (started at ``t0``)."""
        twin, show = self.eye3d_twin, self._show_twin
        twin.take_photo_from(self.eye3d)                  # (and its look: 자세히, as the 3D eye's now)
        show.direction, show.turn_after = self.TWIN_WAY, self._show.turn_after
        show.show_fov, show.xray_after = self._show.show_fov, False
        show.start(t0)

    def _twin_stopped(self) -> None:
        """The second eye touched (or stopped): the 3D eye's scan stops too."""
        if self._show.active():
            self._show.stop()

    def _twin_away(self, animate: bool = False) -> None:
        """The second eye put away: at once, or (``animate``, as the 3D eye goes in) its pane narrowing."""
        twin = getattr(self, "eye3d_twin", None)
        if twin is None:
            return
        if self._show_twin.active():
            self._show_twin.stop()
        if getattr(self, "_twin_tween", None) is not None:
            self._twin_tween.stop()
        if twin.isHidden():
            return
        sizes = self.split3d.sizes()
        if not animate or not motion.enabled() or sizes[0] <= 1:
            twin.hide()
            return
        w0, both = sizes[0], sizes[0] + sizes[1]

        def narrow(k: float) -> None:
            w = max(1, int(round(w0 * (1.0 - k))))
            self.split3d.setSizes([w, both - w] + sizes[2:])

        self._twin_tween = motion.Tween(narrow, self.TWIN_AWAY_S, motion.ease_in_out, twin.hide)
        self._twin_tween.start()

    def _pano_axes(self) -> str:
        return self.settings.pano3d_axes if self.settings.pano3d_axes in self.PANO_AXES else "h"

    def set_pano3d_axes(self, axes: str) -> None:
        """중심각: 좌우 (Horizontal) · 상하 (Vertical) · 둘 다 — kept, and played at once (0.13.82)."""
        if axes not in self.PANO_AXES:
            return
        self.settings.pano3d_axes = axes
        self.settings.save()
        self._sync_pano3d_menu()
        self.open_pano3d()

    def _end_intro3d(self) -> bool:
        """The intro's way of the slit and its end are put back as they were; True when it was playing."""
        was = getattr(self, "_intro", None)
        if was is None:
            return False
        self._intro = None
        self._show.direction, self._show.turn_after = was["direction"], True
        if self._twin_on() and self._show_twin.active():
            self._show_twin.stop()                # (상하 + 좌우: the second eye's scan with it)
        return True

    PANO_IN_S = 9.0              # 파노라마 3D: from above the section to the retina, one move (seconds)

    def _intro_inside(self) -> None:
        """The intro's end (0.13.59: one unbroken move): the camera swings down from above the section,
        which closes meanwhile, and goes on in through the pupil and the lens to the retina — the edges of
        the picture dark through the pupil, a warm light through the lens (``EyeView.journey_play`` cine).
        The field of view's rays fade instead of going out. A touch stops it where it is."""
        eye = self.eye3d
        eye.scan = None
        eye.scan_beam = 0.0
        self.scan_photo.set_scan(None)
        self._twin_away(animate=True)             # (상하 + 좌우: the 3D eye goes in on the whole page)
        if self._tab() != "3d" or eye.moving():
            eye.section_axis = "v"
            self._apply_fov_marks()
            self._sync_from_eye()
            return
        started = time.perf_counter()
        self._pano_going_in = True

        def arrived():
            self._pano_going_in = False
            eye.section_axis = "v"
            self._sync_from_eye()
            self._pano_loop_after(started)                 # (반복 재생: again)

        if self.c_fov3d.isChecked():                       # (화각 표시 on: the marks stay)
            self._apply_fov_marks()
        else:
            a0 = eye.fov_alpha

            def fade(k: float) -> None:
                eye.fov_alpha = a0 * (1.0 - k)
                eye.update()

            self._pano_fade = motion.Tween(fade, 0.9, motion.ease_in_out, self._apply_fov_marks)
            self._pano_fade.start()
        eye.journey_play(1.0, done=arrived, duration=self.PANO_IN_S, cine=True)

    def _pano_touched(self) -> None:
        """The eye was touched: 반복 재생 ends with this round; the way in stops (the boxes follow the eye)."""
        self._pano_touch_at = time.perf_counter()
        if getattr(self, "_pano_going_in", False):
            self._pano_going_in = False
            QTimer.singleShot(400, self._pano_settled)     # (after the section has closed: EyeView._fade_veil)

    def _pano_settled(self) -> None:
        if self._tab() == "3d" and not self._show.playing and getattr(self, "_intro", None) is None:
            if self.eye3d.half < 0.5:
                self.eye3d.section_axis = "v"
            self._sync_from_eye()

    def _on_scan_finished(self) -> None:
        """The presentation is over; the eye keeps turning until the user takes over (the 3D intro: it
        goes on into the eye)."""
        self._scan_buttons("▶ 슬릿 스캔")
        if self._end_intro3d():
            self._intro_inside()                 # (the field of view's rays fade on the way)
            return
        self._sync_from_eye()

    def _on_scan_stopped(self) -> None:
        self._end_intro3d()
        self._scan_buttons("▶ 슬릿 스캔")
        self._sync_from_eye()
        self._apply_fov_marks()

    def _toggle_full_3d(self) -> None:
        """The 3D eye (and the photo) on the whole screen, e.g. to explain a photo to a patient."""
        if self._full3d is not None:
            self._exit_full_3d()
            return
        win = _FullScreen3D()
        win.setWindowTitle("3D 안구")
        win.closed.connect(self._exit_full_3d)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.split3d)           # re-parented: the 3D view makes its GL context again
        for key, fn in (("Esc", self._esc_full_3d), ("F11", self._exit_full_3d), ("Space", self._toggle_scan)):
            QShortcut(QKeySequence(key), win, activated=fn)
        self._full3d = win
        self._full3d_note = QLabel("3D 안구를 화면 전체로 보고 있습니다 — Esc 또는 돌아가기 버튼")
        self._full3d_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._full3d_note.setObjectName("hint3d")
        self._lay3d.addWidget(self._full3d_note, 1)
        self.scan_photo.hint = "Space: 슬릿 스캔 · Esc: 돌아가기"
        self.eye3d.black = True
        self._bar_icon(self.b_full3d, "shrink", "돌아가기", "화면 전체에서 원래 창으로 (Esc)")
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            win.setGeometry(screen.geometry())
        win.showFullScreen()
        self.eye3d.setFocus()

    def _esc_full_3d(self) -> None:
        """Esc on the whole screen: 전안부 선택 is let go first (as Esc does on the eye everywhere else —
        the window's shortcut took the key before the eye saw it), the next Esc leaves the whole screen."""
        eye = self.eye3d
        if eye.walk:
            eye.interacted.emit()
            eye.set_walk(False)
            return
        self._exit_full_3d()

    def _exit_full_3d(self) -> None:
        win, self._full3d = self._full3d, None
        if win is None:
            return
        self._full3d_note.deleteLater()
        (self._ov_3d_lay if self._ov_on and self._ov_gl else self._lay3d).addWidget(self.split3d, 1)
        self.split3d.show()
        win.closed.disconnect(self._exit_full_3d)
        win.hide()
        win.deleteLater()
        self.scan_photo.hint = ""
        self.eye3d.black = self.c_side3d.isChecked()
        self._bar_icon(self.b_full3d, "expand", "크게 보기", "3D 안구와 사진을 화면 전체로 (Esc: 돌아가기 · Space: 슬릿 스캔)")

    # -- 2D zoom ---------------------------------------------------------------------
    def _show_zoom(self, z: float) -> None:
        fit = self.view2d._fit
        self.btn_zoom.setText(f"배율 맞춤 ({z * 100:.0f}%)" if fit else f"배율 {z * 100:.0f}%")

    def _set_3d_detail(self, detail: str, save: bool = True) -> None:
        detail = detail if detail in EyeView.DETAILS else "detailed"
        self.eye3d.set_detail(detail)
        self._sync_detail_buttons()
        self.c_muscle.setEnabled(detail == "detailed")     # the simple model has no muscles
        self.c_muscle.setToolTip("네 곧은근과 두 빗근의 부착부(절단면)를 함께 표시"
                                 + ("" if detail == "detailed" else " — 자세히 보기에서"))
        if save and self.settings.view3d_detail != detail:
            self.settings.view3d_detail = detail
            self.settings.save()

    def _sync_detail_buttons(self) -> None:
        """간단히 | 자세히 show the look the eye has (also one taken for a presentation, or after an error)."""
        b = self._detail_buttons.get(self.eye3d.detail)
        if b is not None and not b.isChecked():
            b.setChecked(True)

    def _on_3d_mode(self, outside: bool) -> None:
        self._show.stop()
        self._tween._finish()
        self.c_view3d.setEnabled(outside)
        self.seg_view.setEnabled(outside)
        if not outside and self.c_view3d.currentData() != "front":
            self._sync_view_combo("front")
        self._sync_cut_slider(not outside)    # (the 깊이 막대: 외부 the cut · 내부 the eye point, 0.13.53)
        # 들어가며 보기: in through the cornea, the pupil and the lens / back out (at once when
        # 부드러운 움직임 is off); the simple model fades through black
        self.eye3d.enter("outside" if outside else "inside")

    # -- 들어가며 보기 --------------------------------------------------------------------
    WHERE = ((0.32, "안구 전체 — 각막 쪽으로"), (1.09, "각막 앞"), (0.83, "앞방 — 각막과 홍채 사이 (방수)"),
             (0.785, "동공 — 홍채 가운데"), (0.46, "수정체"), (0.0, "유리체 — 앞에 망막이 보입니다"))

    def _play_journey(self) -> None:
        eye = self.eye3d
        if eye.journey_running():
            eye.stop_motion()                 # stops where it is
            return
        self._show.stop()
        self._tween._finish()
        if eye.detail != "detailed":          # the way in shows the anatomical eye (not saved as the look)
            self._set_3d_detail("detailed", save=False)
        to = 0.0 if eye.journey_j >= 0.999 else 1.0
        eye.journey_play(to, done=eye.journey_end if to == 0.0 else None)

    def _scrub_journey(self, v: int) -> None:
        eye = self.eye3d
        self._show.stop()
        self._tween._finish()
        if eye.detail != "detailed":
            self._set_3d_detail("detailed", save=False)
        eye.journey_scrub(v / 100.0)

    WALK_HINT = "전안부 선택 — 휠을 앞으로 돌리면 각막부터 망막까지 들어갑니다"

    def _toggle_walk(self, on: bool) -> None:
        """[전안부 선택]: the wheel walks in from the cornea (or, let go, does what 마우스 휠 says again)."""
        self.eye3d.set_walk(on)
        self.eye3d.setFocus()

    def _on_walk(self, on: bool) -> None:
        """휠로 들어가기 picked or let go (here, by a click on the cornea, Esc or another view): the button
        and the name chip follow; the way in shows the anatomical eye (not saved as the look)."""
        if self.b_walk.isChecked() != on:
            self.b_walk.blockSignals(True)
            self.b_walk.setChecked(on)
            self.b_walk.blockSignals(False)
        eye = self.eye3d
        if on:
            self._show.stop()
            self._tween._finish()
            if eye.detail != "detailed":
                self._set_3d_detail("detailed", save=False)
            if not eye.on_the_way():
                self._where.say(self.WALK_HINT)
        elif not eye.on_the_way():
            self._where.say("")

    def _on_journey(self, j: float) -> None:
        """The slider, the button, 외부 | 내부 and the name of the place passed follow the way."""
        eye = self.eye3d
        self.s_journey.blockSignals(True)
        self.s_journey.setValue(round(j * 100))
        self.s_journey.blockSignals(False)
        self.b_journey.setText("■ 멈춤" if eye.journey_running() else "◀ 나오기" if j >= 0.999 else "▶ 들어가기")
        inside = j >= 0.999
        if self.r_in.isChecked() != inside:
            for b in (self.r_out, self.r_in):
                b.blockSignals(True)
            (self.r_in if inside else self.r_out).setChecked(True)
            for b in (self.r_out, self.r_in):
                b.blockSignals(False)
            self.c_view3d.setEnabled(not inside)
            self.seg_view.setEnabled(not inside)
            self._sync_cut_slider(inside)
        if j <= 0.001:
            self._where.say(self.WALK_HINT if eye.walk else "")
            return
        if inside:
            self._where.say("망막 — 황반과 시신경 유두 (망막 시점)" + (" · 휠: 더 가까이" if eye.walk else ""), hold=2.5)
            return
        z = float(np.linalg.norm(eye._view_basis()[0]))
        if j < self.WHERE[0][0]:
            self._where.say(self.WHERE[0][1])
            return
        for limit, name in self.WHERE[1:]:
            if z > limit:
                self._where.say(name)
                return

    # -- 슬릿 스캔: the way of the slit ----------------------------------------------------------
    def _on_slit_dir(self, key: str, save: bool = True) -> None:
        self._show.direction = key
        b = self._slit_buttons[key]
        if not b.isChecked():
            b.setChecked(True)
        p = SLIT.get(key)
        self.lbl_slit.setText(f"{p.name} — " + ("가로 단면을 위에서 봅니다 (좌우 화각)" if p.stage == "hsection"
                                                 else "세로 단면을 옆에서 봅니다") if p is not None
                              else "위↓ 아래↑ (세로 단면) 다음 왼→ 오른← (가로 단면) 차례로")
        if save and self.settings.slit_dir3d != key:
            self.settings.slit_dir3d = key
            self.settings.save()
        if self._show.playing:                # playing: again, the new way
            self._show.stop()
            self._toggle_scan()

    # -- 사진: the device, the eye, the disc and the macula (as the web page's 사진 card) -----------------------
    DEVICE_LABELS = {"generic": "45°", "reticam": "RetiCam 176°", "apollo": "APOLLO", "kowa_vk2": "VK-2 45°",
                     "kowa_vk2_id": "VK-2 45°", "optos": "Optos 200°"}

    @staticmethod
    def _by_hand(row, field: str) -> bool:
        """The disc or the macula was marked by hand (2D right-click or 황반 지정 · 유두 지정)."""
        return photos.by_hand(row, field)

    def _set_landmark_source(self, image_id: int, field: str, source: str | None) -> None:
        photos.set_source(self.db, image_id, field, source)

    def _marks_for_3d(self, row) -> tuple:
        """The disc and the macula the 3D eye uses: as found or marked (자동으로 찾기 off: only marked)."""
        _, disc, fovea = self._marks_of(row)
        if not self.c_autofind3d.isChecked():
            disc = disc if self._by_hand(row, "disc") else None
            fovea = fovea if self._by_hand(row, "fovea") else None
        return disc, fovea

    def _refresh_photo3d(self) -> None:
        """The 사진 card: the photo's name, device and eye, the marks on it and where they came from."""
        row = self.current
        if row is None:
            self.lbl_photo3d.setText("")
            self.lbl_found3d.setText("")
            self.photo3d.set_photo(None)
            return
        circle, _, _ = self._marks_of(row)
        disc, fovea = self._marks_for_3d(row)
        self.photo3d.set_marks(circle, disc, fovea)
        eye = {"OD": "우안", "OS": "좌안"}.get(row["laterality"] or "", "")
        name = " · ".join(x for x in ((row["exam_date"] or "")[:10], self.DEVICE_LABELS.get(row["profile"], ""), eye) if x)
        self.lbl_photo3d.setText(name)
        for w in (self.c_device3d, self.c_eye3d):
            w.blockSignals(True)
        i = self.c_device3d.findData("kowa_vk2" if row["profile"] == "kowa_vk2_id" else row["profile"])
        self.c_device3d.setCurrentIndex(i if i >= 0 else 0)
        try:
            src = json.loads(row["meta_json"] or "{}").get("sources", {}).get("laterality")
        except (ValueError, TypeError):
            src = None
        self.c_eye3d.setCurrentIndex(self.c_eye3d.findData(
            row["laterality"] if row["laterality"] in ("OD", "OS") and src not in ("disc-estimate", "fovea-estimate")
            else "auto"))
        for w in (self.c_device3d, self.c_eye3d):
            w.blockSignals(False)

        def part(name, has, hand):
            color, how = (("#64d2ff", "직접 지정") if hand else ("#30d158", "자동으로 찾음")) if has else ("#636366", "없음")
            return f"<span style='color:{color}'>{name} {how}</span>"
        self.lbl_found3d.setText(part("유두", disc is not None, self._by_hand(row, "disc")) + " · "
                                 + part("황반", fovea is not None, self._by_hand(row, "fovea")))

    def _found_text(self) -> str:
        row = self.current
        disc, fovea = self._marks_for_3d(row) if row is not None else (None, None)
        return ("유두와 황반을 자동으로 찾아 제자리에 맞췄습니다" if disc and fovea else
                "유두를 찾았습니다 (황반은 사진에 없거나 찾지 못했습니다 — 유두를 코쪽 제자리에 맞춤)" if disc else
                "유두와 황반을 찾지 못했습니다 — 사진에서 직접 지정할 수 있습니다")

    def _on_autofind3d(self, on: bool) -> None:
        self.settings.autofind3d = bool(on)
        self._push_mapping()
        self.lbl_status.setText(self._found_text() if on else
                                "자동으로 찾기를 껐습니다 — 황반·유두를 직접 지정하거나 사진 중심을 후극에 둡니다")

    def _set_marking3d(self, what: str | None) -> None:
        self._marking3d = what
        self.b_mark_fovea.setChecked(what == "fovea")
        self.b_mark_disc.setChecked(what == "disc")
        self.photo3d.set_picking(what)
        self.photo3d.setVisible(bool(what))       # 0.13.46: the small photo only to point at the macula / disc
        self.lbl_mark3d.setText({"fovea": "위 사진에서 황반(중심와, 어두운 가운데)을 누르세요",
                                 "disc": "위 사진에서 시신경 유두(밝은 원판)의 가운데를 누르세요"}.get(what, ""))
        self.lbl_mark3d.setVisible(bool(what))

    def _on_photo3d_picked(self, x: float, y: float) -> None:
        what = self._marking3d
        self._set_marking3d(None)
        if what == "fovea":
            self._on_fovea_picked(x, y)
            self.lbl_status.setText("황반 위치를 정했습니다 — 3D에서 안구 뒤쪽 한가운데에 맞췄습니다")
        elif what == "disc":
            self._on_disc_picked(x, y)

    def _redetect3d(self) -> None:
        """다시 찾기: the marks made by hand are dropped and the disc and the macula found again."""
        row = self.current
        rgb = self._load(row) if row is not None else None
        if rgb is None:
            return
        self._set_marking3d(None)
        iid = row["id"]
        for field in ("disc", "fovea"):
            self._set_landmark_source(iid, field, None)
        row = self.db.get_image(iid)
        circle = (row["circle_cx"], row["circle_cy"], row["circle_r"]) if row["circle_r"] else imaging.detect_circle(rgb)
        disc, fovea = self._find_marks(row, rgb, circle)
        meta = json.loads(self.db.get_image(iid)["meta_json"] or "{}")
        meta["landmarks"] = imaging.LANDMARKS_VERSION
        self.db.update_image(iid, meta_json=meta)
        self.db.update_image(iid, disc_x=disc[0] if disc else None, disc_y=disc[1] if disc else None,
                             fovea_x=fovea[0] if fovea else None, fovea_y=fovea[1] if fovea else None)
        self._fovea_tried.add(iid)
        if not self.c_autofind3d.isChecked():
            self.c_autofind3d.setChecked(True)             # (→ _push_mapping)
        self.current = self.db.get_image(iid)
        self.view2d.set_overlays(*self._marks_of(self.current))
        self._push_mapping()
        self.lbl_status.setText("직접 정한 위치를 지우고 다시 찾았습니다 — " + self._found_text())

    def _set_laterality(self, image_id: int, eye: str, source: str) -> None:
        photos.set_laterality(self.db, image_id, eye, source)

    def _on_eye3d(self, choice: str) -> None:
        """눈: OD / OS as stated, or 자동 — from the side of the disc the macula is found on."""
        row = self.current
        if row is None:
            return
        iid = row["id"]
        rgb = self._load(row)
        cam = self._photo_camera(row)
        disc = (row["disc_x"], row["disc_y"]) if row["disc_x"] is not None else None
        found = None
        if rgb is not None and cam is not None and disc is not None and not self._by_hand(row, "fovea"):
            found = imaging.detect_fovea(rgb, cam, disc, None if choice == "auto" else choice, with_side=True)
        if choice == "auto":
            eye = found[3] if found is not None else imaging.laterality_from_disc(
                (disc[0], disc[1], 9.0) if disc else None, (row["circle_cx"], row["circle_cy"], row["circle_r"]))
            self._set_laterality(iid, eye, "fovea-estimate" if found is not None else "disc-estimate")
        else:
            self._set_laterality(iid, choice, "manual")
        if found is not None:
            self.db.update_image(iid, fovea_x=found[0], fovea_y=found[1])
        self.current = self.db.get_image(iid)
        self._fill_info(self.current)
        self.view2d.set_overlays(*self._marks_of(self.current))
        self._push_mapping()
        self._fill_thumbs(select_id=iid)

    def _on_device3d(self, key: str) -> None:
        """장비: the device's field of view and projection for this photo (사진 맞춤 shows and keeps them)."""
        prof = get_profile(key)
        for w in (self.sp_fov, self.c_fovtype, self.c_proj):
            w.blockSignals(True)
        self.sp_fov.setValue(prof.fov_deg)
        self.c_fovtype.setCurrentIndex(max(0, self.c_fovtype.findData(prof.fov_type)))
        self.c_proj.setCurrentIndex(max(0, self.c_proj.findData(prof.projection)))
        for w in (self.sp_fov, self.c_fovtype, self.c_proj):
            w.blockSignals(False)
        self._push_mapping()
        self.lbl_status.setText(f"{self.c_device3d.currentText()}의 화각·투영으로 얹었습니다 — [화각·투영 저장]으로 저장")

    # -- 망막 입체 · 단순하게 보기 ---------------------------------------------------------------
    HEIGHT_MAX = 0.08       # 높이 100: the height of +1 in eye radii (≈ 1 mm, the relief exaggerated)

    def _on_surface(self, on: bool) -> None:
        self.settings.surface3d = bool(on)
        self.eye3d.relief_on = bool(on)
        self.s_height3d.setEnabled(on)
        self.eye3d.update()

    def _on_height(self, v: int) -> None:
        self.settings.surface_height3d = int(v)
        self.eye3d.relief_amount = v / 100.0 * self.HEIGHT_MAX
        self.eye3d.update()

    # -- 효과: 입체 조명 · 자동 회전 -----------------------------------------------------------
    RELIEF = 0.6            # strength of 입체 조명
    SPIN = 10.0             # 자동 회전, degrees per second
    UI_VERSION = 15         # 2: the dark look — 자세히, 유리 공막 and 자동 회전 from the start; 3: the 3D tab
                            # as the web page (자세히, 황반·유두 자동으로 찾기); 4: the 3D eye shows the
                            # original photo (망막 입체 — 표면 높낮이 and 입체 조명 — off from the start);
                            # 5: the 3D wheel zooms, the depth is on the 깊이 막대 beside the eye;
                            # 6: a patient opens on 16장 보기; 7: RetiCam-sized 일반 45° photos → RetiCam 176°;
                            # 8: a patient opens on Simple (날짜 책갈피 · 미리 보기 · 클릭으로 고정);
                            # 9: no loupe over the large photos without a button · 미리 보기 on;
                            # 11: [Multi] · 16장 보기 and moving the 3D bars only when switched on;
                            # 12: the photo list opens on 전체, the newest OD | OS on screen;
                            # 13: no 깊이 · 배율 막대 over the 3D eyes until switched on;
                            # 14: RetiCam 3100 Plus photos at the camera's own 176° again (0.13.78);
                            # 15: 병변 자동 판정 off until switched on (0.13.93)

    def _on_relief(self, on: bool) -> None:
        self.settings.relief3d = bool(on)
        self.eye3d.relief = self.RELIEF if on else 0.0
        self.eye3d.update()

    def _on_spin(self, on: bool) -> None:
        self.settings.auto_rotate3d = bool(on)
        self._apply_spin()

    def _on_smooth(self, on: bool) -> None:
        self.settings.smooth_motion = bool(on)
        motion.set_enabled(on)
        self._apply_spin()
        self.lbl_status.setText("부드러운 움직임을 켰습니다" if on else
                                "부드러운 움직임을 껐습니다 — 확대·회전·전환이 바로 바뀝니다")

    def _hand_picked_ids(self) -> list[int]:
        """The photos picked in the photo list (its numbers): those clicked, and (0.13.85) Simple's newest
        OD | OS kept beside them once one was clicked — numbered as they are, they count too (before, the
        menu said 4장 with 5 numbered). Simple's newest OD | OS alone, nothing clicked: none."""
        if self._grid_mode():
            return self._picked_ids()
        return [i for i in self._picked_ids() if i not in self._default_picks]

    def _menu_targets(self, image_id: int) -> list[int]:
        """What a photo's 내보내기 · DICOM 전송 · 옮기기 · ★ acted on up to 0.13.87: the photos picked in the photo
        list when this is one of them, else this photo alone. (0.13.89: asked — ``_ask_scope``.)"""
        hand = self._hand_picked_ids()
        return hand if image_id in hand else [image_id]

    def _delete_targets(self, image_id: int) -> tuple[list[int], bool]:
        """What a photo's 삭제 acted on up to 0.13.87 (0.13.81): the photos selected in the photo list (numbered
        by hand) — only those, however many, one too — whichever photo the menu was opened on; nothing selected
        by hand: the photo the menu was opened on. The flag: the photos selected. (0.13.89: asked — ``_ask_scope``;
        Delete on the photo list still takes the photos selected.)"""
        hand = self._hand_picked_ids()
        return (hand, True) if hand else ([image_id], False)

    # -- 어느 사진에? (0.13.89) -------------------------------------------------------------------------
    def _scope_options(self, image_id: int) -> list[tuple[str, list[int], str, str]]:
        """What a photo's 삭제 · 수정 · 내보내기 · DICOM 전송 · 옮기기 · 즐겨찾기 may be for — ``(key, ids, button, label)``:
        "this" (the photo the menu is on), "picked" (고른 사진: the photos numbered by hand in the photo list,
        when there are any beside this one), "all" (전체: every photo of the patient in the list, when there are
        two or more). One entry: no choice — that photo, unasked. (The web page's scopeOptions is the same.)"""
        all_ids = [i for i in self._listed_ids(ALL_DATES) if self.db.get_image(i) is not None]
        hand = self._hand_picked_ids()
        options = [("this", [image_id], "이 사진만", "이 사진")]
        if hand and hand != [image_id] and set(hand) != set(all_ids):
            options.append(("picked", list(hand), f"고른 사진 {len(hand)}장", f"고른 사진 {len(hand)}장"))
        if len(all_ids) >= 2:
            options.append(("all", list(all_ids), f"전체 {len(all_ids)}장", f"전체 {len(all_ids)}장"))
        return options

    def _ask_scope(self, image_id: int, title: str, text: str, *, danger: bool = False,
                   info: str = "") -> tuple[list[int], str, bool] | None:
        """Which photos — asked in a window with a button for each of ``_scope_options`` (이 사진만 · 고른 사진
        N장 · 전체 N장) and 취소. Returns ``(ids, label, asked)`` — ``asked``: the question was put (for 삭제
        it is the question: not asked again) — or None (취소 · Esc). One option: that photo, unasked."""
        options = self._scope_options(image_id)
        if len(options) == 1:
            return [image_id], "이 사진", False
        box = QMessageBox(self._dialog_parent())
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Icon.Warning if danger else QMessageBox.Icon.Question)
        box.setText(text)
        if info:
            box.setInformativeText(info)
        buttons = {}
        for key, ids, label, said in options:
            b = box.addButton(label, QMessageBox.ButtonRole.AcceptRole)
            buttons[b] = (ids, said)
        box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        for b in box.buttons():                  # (the Mac's message box clipped the longer labels)
            b.setMinimumWidth(b.fontMetrics().horizontalAdvance(b.text()) + 44)
        box.setDefaultButton(next(iter(buttons)))
        box.exec()
        got = buttons.get(box.clickedButton())
        return (list(got[0]), got[1], True) if got else None

    def _with_scope(self, image_id: int, title: str, text: str, fn, *, info: str = "") -> None:
        """``fn(ids)`` for the photos chosen in the question (``_ask_scope``), or nothing (취소)."""
        got = self._ask_scope(image_id, title, text, info=info)
        if got is not None:
            fn(got[0])

    def _remove_asked(self, image_id: int) -> None:
        """삭제… on a photo's menu: which photos (the question is the one asked — 이 사진만 · 고른 사진 · 전체 — the
        trash named in it); one photo in the list: that one, asked as before."""
        got = self._ask_scope(image_id, "사진 삭제", "어느 사진을 지울까요?", danger=True,
                              info="지운 사진은 파일 → 지운 사진 (휴지통)에서 복원할 수 있습니다 (원본 파일은 지우지 않습니다).")
        if got is not None:
            ids, label, asked = got
            self._remove_images(ids, label=label, confirmed=asked)

    def _edit_image_asked(self, image_id: int | None = None) -> None:
        """수정… · 사진 정보 수정 · 환자 지정: which photos, then the window for the one on screen — the others get
        the fields changed there, and only those (edits.edit_images)."""
        if image_id is None:
            image_id = self.current["id"] if self.current is not None else None
        if image_id is None:
            return
        got = self._ask_scope(image_id, "사진 정보 수정", "어느 사진의 정보를 고칠까요?",
                              info="여러 장이면 창에서 바꾼 항목만 다른 사진에도 씁니다 — 바꾸지 않은 항목(눈 · 검사일 …)은 "
                                   "사진마다 그대로입니다.")
        if got is not None:
            self._edit_image(got[0])

    def _picked_ids(self) -> list[int]:
        """The photos picked (Simple's · Multi's numbers) that are still there."""
        return [i for i in self._picks if self.db.get_image(i) is not None]

    def _pair3d_ids(self) -> list[int]:
        """The two photos Simple shows when it shows two (its OD | OS, or two picked ones): [3D] puts
        both on 3D eyes at once."""
        ids = self._picked_ids()
        return ids if len(ids) == 2 else []

    def _ask_3d_which(self, n: int) -> str | None:
        """[3D] with several photos picked: "one" (the photo being looked at), "all" (all of them, each
        on its own 3D eye) or None (neither)."""
        box = QMessageBox(self)
        box.setWindowTitle("3D")
        box.setIcon(QMessageBox.Icon.Question)
        more = f" (한 번에 {MAX_3D}장까지)" if n > MAX_3D else ""
        box.setText(f"고른 사진 {n}장 — 어느 사진을 3D로 볼까요?{more}")
        one = box.addButton("보고 있는 사진만", QMessageBox.ButtonRole.AcceptRole)
        every = box.addButton(f"고른 사진 모두 ({min(n, MAX_3D)}장)", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        for b in box.buttons():                  # (the Mac's message box clipped the longer labels)
            b.setMinimumWidth(b.fontMetrics().horizontalAdvance(b.text()) + 44)
        box.setDefaultButton(every)
        box.exec()
        return {one: "one", every: "all"}.get(box.clickedButton())

    def _open_3d_from_picks(self) -> None:
        """[3D] on Simple, Multi or 16장 보기: Simple's two photos both at once (as ever); with more
        photos picked (or two on Multi · 16장 보기) the question — the photo being looked at in the 3D
        view, or all of them on 3D eyes side by side (up to MAX_3D); otherwise the photo being looked at."""
        ids = self._picked_ids()
        if self._tab() == "multi" and self._split_via != MULTI and len(ids) == 2:
            if self._open_pair3d(ids):
                return
        elif len(ids) >= 2:
            which = self._ask_3d_which(len(ids))
            if which is None:
                self._sync_views()                # (취소: the [3D] the click lit goes out again — 극한 테스트)
                return
            if which == "all" and self._open_pair3d(ids[:MAX_3D]):
                return
        self._go_3d()

    def _go_3d(self) -> None:
        """[3D] to the one photo: the 3D page, as it is (the 좌우 슬릿 스캔 and the way in: 파노라마 3D) —
        but not as 파노라마 3D left it (0.13.53): inside the eye with the photo beside it, the [3D] of
        Detail opened on the retina seen from inside. Then the eye from outside again, closed, as [3D] opens."""
        self._go("3d")
        self._leave_pano3d()
        if self._nothing_shown():                 # (0.13.81: nothing selected — the eye without a photo)
            self.lbl_status.setText(f"3D — {self.BLANK_3D}")

    def _leave_pano3d(self) -> None:
        """What 파노라마 3D did to the 3D page undone: the scan stopped, out of the eye (at once), the photo
        beside it as it was before, the front cut, the first view."""
        before = getattr(self, "_pre_pano", None)
        if before is None:
            return
        self._pre_pano = None
        self._pano3d = False
        if self._show.playing:
            self._show.stop()
        self._end_intro3d()
        self._twin_away()
        eye = self.eye3d
        eye.scan = None
        eye.scan_beam = 0.0
        self.scan_photo.set_scan(None)
        if eye.journey_on() or eye.mode != "outside":
            eye.journey_scrub(0.0)
            eye.journey_end()
            if eye.mode != "outside":
                eye.set_mode("outside")
        eye.section_axis = "v"
        self.r_out.setChecked(True)               # (the eye is outside already: no way out to play)
        self.seg_mode._anim.stop()
        self.seg_mode._thumb = self.seg_mode._target()     # (the 외부 · 내부 thumb at 외부 at once)
        self.seg_mode.update()
        if self.c_side3d.isChecked() != before["side"]:
            self.c_side3d.setChecked(before["side"])
        self._tween._finish()
        self._cut_values["front"] = 25
        self._sync_view_combo("front")
        eye.half, eye.cut = 0.0, 0.25
        eye.reset_view()
        self._sync_views()

    def open_pano3d(self, side: bool | None = None) -> None:
        """파노라마 3D (0.13.49): the selected photo alone on the 3D page — from outside, cut across (가로 단면)
        with its 좌우 field of view, the slit left to right, then in through the cornea. ``side``: the
        fundus photo beside the eye on the right (the setting, ▾ 안저 사진 나란히) or the eye alone."""
        if side is not None and bool(side) != bool(self.settings.pano3d_side):
            self.settings.pano3d_side = bool(side)
            self.settings.save()
        self._sync_pano3d_menu()
        if self.current is None:
            self.lbl_status.setText("파노라마 3D — 사진을 먼저 고르세요")
            return
        if self._show.playing:
            self._show.stop()
        if getattr(self, "_pre_pano", None) is None:       # (what [3D] goes back to: _leave_pano3d)
            self._pre_pano = {"side": self.c_side3d.isChecked()}
        if self._tab() != "3d":
            self._go("3d")
        self._pano3d = True
        if not getattr(self, "_pano_watch", False):       # (반복 재생 stops at a touch of the eye)
            self._pano_watch = True
            self.eye3d.interacted.connect(self._pano_touched)
        self._sync_views()
        QTimer.singleShot(300, self._play_intro3d)

    RD3D_WAYS = ("whole", "eye")

    def _sync_rd3d_menu(self) -> None:
        """박리 3D ▾: the way chosen ticked."""
        way = self.settings.rd3d_way if self.settings.rd3d_way in self.RD3D_WAYS else "whole"
        menu = getattr(self, "menus", {}).get("rd3d")
        for a, key in zip(menu.actions() if menu is not None else (), self.RD3D_WAYS):
            a.setCheckable(True)
            a.setChecked(key == way)

    def open_rd3d(self, way: str | None = None) -> None:
        """박리 3D (0.13.66): the detached retina of the photo looked at, lifted (an estimate — detach.py).
        ``way``: ``"whole"`` — 안저 입체: the whole field turned · 적청 안경 · 단면, on the photo itself
        where it is shown (0.13.72 — before, the 녹내장 분석 window opened at its 전체 안저 3D) · ``"eye"`` — the
        3D page's eye with 박리 입체 on. None: the one chosen last (the setting; ▾ ticks it) — the button, and
        pressed again while the whole field is turned on the screen it shows the flat photo again."""
        again = way is None
        if way in self.RD3D_WAYS and way != self.settings.rd3d_way:
            self.settings.rd3d_way = way
            self.settings.save()
        self._sync_rd3d_menu()
        way = self.settings.rd3d_way if self.settings.rd3d_way in self.RD3D_WAYS else "whole"
        if self.current is None:
            self.lbl_status.setText("Detach 3D — 사진을 먼저 고르세요")
            self._sync_rd3d_lit()
            return
        if way == "eye":
            self._go_3d()
            self.set_detach3d(True)               # (0.13.82: the 3D page in its Detach 3D mode)
            self.lbl_status.setText("Detach 3D — 안구 모양: 높이 · 범위는 3D 막대의 [Retinal Detachment (추정)] 에서 "
                                    "(추정 · 참고용) · 일반 3D: 막대 왼쪽의 [3D]")
            self._sync_rd3d_lit()
            return
        self.toggle_field3d(False if again and self._field3d_on else True)

    # -- 안저 입체, on the screen (0.13.72 — field3d_pane.py): the photo looked at turned where it is shown --
    FIELD3D_NOT = ("anterior", "disc", "glaucoma")     # (as 녹내장 분석: no fundus field to turn)

    def _sync_rd3d_lit(self) -> None:
        """The 박리 3D button: lit while the whole field is turned on the screen."""
        act = getattr(self, "acts", {}).get("rd3d")
        if act is not None and act.isChecked() != self._field3d_on:
            act.setChecked(self._field3d_on)

    def _field3d_host(self, row):
        """Where the photo is shown on this page — ``(its view, its ◀ ▶, what stays over the turned field)``:
        Detail's big photo, or the photo's cell in Simple · Multi. None: nowhere (another page)."""
        key = self._tab()
        if key == "all":
            return self.view2d, self.nav2d, ()
        if key == "multi" and row is not None:
            cell = next((c for c in self.multi.cells if c.image_id == row["id"] and c.isVisible()), None)
            if cell is not None:
                return cell.view, cell.nav, (cell.label,)
        return None

    def toggle_field3d(self, on: bool | None = None) -> bool:
        """안저 입체 (0.13.72: on the photo being looked at, no other window): the whole photographed
        field turned as the inside of the eye — the disc's hollow, the vessels, the retina lifted where the
        photo looks detached (an estimate), 단면 and 적청 안경 in its corner. Simple · Multi: on the selected
        photo's cell; Detail: on the big photo; any other page: Detail first. It stays on from photo to photo
        (each is turned in its turn) until the button is pressed again (✕ · a double click · Esc) or the page
        changes. True while it is on."""
        if on is None:
            on = not self._field3d_on
        if not on:
            self._end_field3d()
            self.lbl_status.setText("Detach 3D — 평면 사진으로 돌아왔습니다")
            return False
        row = self.current
        why = ""
        if row is None:
            why = "사진을 먼저 고르세요"
        elif row["modality"] in self.FIELD3D_NOT:
            why = f"{MODALITY_LABELS[row['modality']]} 사진은 입체로 볼 수 없습니다"
        elif self._load(row) is None:
            why = "영상을 열 수 없습니다"
        if why:
            self._end_field3d()
            self.lbl_status.setText(f"Detach 3D — {why}")
            return False
        if self._field3d_host(row) is None:       # 16장 보기 · 3D: the photo large first
            self._go("all")
        self._end_field_fx()                      # (광각 비교 was on the same photo)
        self._field3d_on = True
        self._sync_field3d()
        self._sync_rd3d_lit()
        if self._field3d_on:
            self.lbl_status.setText("Detach 3D — 안저 입체: 끌어서 돌리기 · 휠: 확대 · 단추를 다시 누르면 평면 사진 "
                                    "(높이는 추정 · 참고용)")
        return self._field3d_on

    def _sync_field3d(self) -> None:
        """안저 입체, while it is on: over the photo looked at where this page shows it, that photo handed
        to it (as taken: the shape and the detachment — as shown: what is laid on the surface). A photo that
        cannot be turned is seen flat (the next one is turned again); no place for it on this page: off."""
        if not self._field3d_on or self._closing:
            return
        row = self.current
        host = self._field3d_host(row)
        if row is None or host is None:
            self._end_field3d()
            return
        view, nav, above = host
        if self._field3d is None:
            self._field3d = Field3DView()
            self._field3d.closed.connect(lambda: self.toggle_field3d(False))
        pane = self._field3d
        taken = self._load(row) if row["modality"] not in self.FIELD3D_NOT else None
        if taken is None or not view.has_image():
            pane.detach()
            return
        method = self.settings.disc3d_method
        key = (row["id"], self._analysis_source_version(row), method)
        pane.attach(view, nav, above)
        pane.set_photo(key, lambda row=row, taken=taken: (self._glaucoma_photo(row, taken), method), view._rgb)

    def _end_field3d(self) -> None:
        """안저 입체 off the photo (the button again, another page): the flat photo is seen again."""
        was, self._field3d_on = self._field3d_on, False
        if self._field3d is not None and (was or self._field3d.host() is not None):
            self._field3d.detach()
        self._sync_rd3d_lit()

    def _sync_pano3d_menu(self) -> None:
        """파노라마 3D ▾: the way chosen ticked."""
        side = bool(self.settings.pano3d_side)
        menu = getattr(self, "menus", {}).get("pano3d")
        acts = [a for a in menu.actions() if not a.isSeparator()] if menu is not None else []
        axes = self._pano_axes()
        for a, on in zip(acts, (side, not side, bool(self.settings.pano3d_loop),
                                axes == "h", axes == "v", axes == "hv")):
            a.setCheckable(True)
            a.setChecked(on)

    PANO_LOOP_PAUSE_MS = 2500    # 반복 재생: the retina seen from inside this long, then from the start again

    def set_pano3d_loop(self, on: bool) -> None:
        """파노라마 3D 반복 재생 (0.13.53): the scan and the way in, over and over (for the waiting room or
        to explain to a patient) until the eye is touched or the 3D page is left. Kept in the settings."""
        self.settings.pano3d_loop = bool(on)
        self.settings.save()
        self._sync_pano3d_menu()
        if on and not (self._pano_on() and (self._show.playing or getattr(self, "_intro", None))):
            self.open_pano3d()
        elif not on:
            self.lbl_status.setText("파노라마 3D 반복 재생을 껐습니다 — 이번 재생이 끝나면 멈춥니다")

    def _pano_loop_after(self, started: float) -> None:
        """The way in has reached the retina: with 반복 재생, a pause, then the round again."""
        if self.settings.pano3d_loop and self._pano_on():
            self.lbl_status.setText("파노라마 3D 반복 재생 — 잠시 뒤 처음부터 다시 (안구를 누르면 멈춥니다)")
            QTimer.singleShot(self.PANO_LOOP_PAUSE_MS, lambda: self._pano_loop_again(started))

    def _pano_loop_again(self, started: float) -> None:
        eye = self.eye3d
        if (not self.settings.pano3d_loop or not self._pano_on() or self._show.playing
                or getattr(self, "_pano_touch_at", 0.0) > started or not eye.isVisible()):
            return                               # touched, left, switched off: it stays where it is
        def again() -> None:                 # (in the dark: out of the eye, the round from its start)
            if not self._pano_on() or getattr(self, "_pano_touch_at", 0.0) > started or self._show.playing:
                self._pano_dark(1.0, 0.0, 0.4)
                return
            eye.journey_leave()
            eye.journey_end()
            self._play_intro3d()
            if self._show.playing:
                eye.dark = 1.0                   # (the show starts lit: dark again, then the light comes up)
            self._pano_dark(1.0, 0.0, 0.7)

        self._pano_dark(0.0, 1.0, 0.45, again)   # 0.13.59: through the dark instead of a jump out of the eye

    def _pano_dark(self, d0: float, d1: float, seconds: float, done=None) -> None:
        """The 3D eye's picture fades to black (1) or back (0)."""
        eye = self.eye3d

        def step(k: float) -> None:
            eye.dark = d0 + (d1 - d0) * k
            eye.update()

        self._pano_dark_tween = motion.Tween(step, seconds, motion.ease_in_out, done)
        self._pano_dark_tween.start()

    def _open_pair3d(self, ids: list[int] | None = None) -> bool:
        """여러 장 3D: each of the photos ``ids`` (default: Simple's two) on its own 3D eye — side by
        side, or in a grid for more than two — with the look of the 3D tab; turned and zoomed like it
        (together unless 함께 움직이기 is off). False when there are not two photos to show. With more
        than two each eye gets the photo reduced (at most 2048 pixels across: lighter, as sharp on a
        smaller eye)."""
        ids = self._pair3d_ids() if ids is None else list(ids)[:MAX_3D]
        if len(ids) < 2:
            return False
        photos = []
        for iid in ids:
            row = self.db.get_image(iid)
            if row is None:
                return False
            row = self._ensure_fovea(row)
            k = 1.0
            rgb = self._small_photo(row, 2048) if len(ids) > 2 and row["width"] else None
            if rgb is not None:
                k = rgb.shape[1] / float(row["width"])     # the marks are in the whole photo's pixels
            else:
                rgb = self._load(row)
            if rgb is None:
                return False
            prof = get_profile(row["profile"])

            def scaled(pt):
                return None if pt is None else tuple(v * k for v in pt)

            circle = (scaled((row["circle_cx"], row["circle_cy"], row["circle_r"])) if row["circle_r"]
                      else imaging.detect_circle(rgb))
            disc, fovea = self._marks_for_3d(row)
            photos.append({
                "id": iid, "label": self._multi_label(row), "rgb": rgb,
                "alpha": imaging.fundus_alpha(rgb, circle), "circle": circle,
                "mapping": dict(fov_deg=photo_field(row), fov_type=row["fov_type"] or prof.fov_type,
                                projection=row["projection"] or prof.projection, viewpoint=prof.viewpoint,
                                roll_deg=0.0, radial_c=prof.radial_c),
                "laterality": row["laterality"], "disc": scaled(disc), "fovea": scaled(fovea),
                "mark_circle": scaled(self._marks_of(row)[0]), "from_cover": row["modality"] == "montage"})
        self.pair3d.copy_look(self.eye3d)
        self.pair3d.set_photos(photos)
        self._go("3d2")
        what = "두 장 3D" if len(photos) == 2 else f"{len(photos)}장 3D"
        self.lbl_status.setText(f"{what} — 드래그: 회전 · 휠: 확대 · 축소 · [3D]를 다시 누르면 사진으로 돌아갑니다")
        return True

    def _mark_3d_dirty(self) -> None:
        self._3d_dirty = True
        if self._tab() == "3d":
            self._update_3d()
        elif self._tab() == "all" and self._ov_gl:
            self._ov3d_timer.start(150)

    def _update_3d(self) -> None:
        self._3d_dirty = False
        self._show.stop()                     # another photo: the presentation was about the last one
        self._twin_away()
        row = self.current
        if row is None:
            # (0.13.81: no photo looked at may be nothing selected, the patient's photos still listed — their
            # 16장 보기 and Simple's page are not emptied with the 3D eye)
            self._clear_image_views(patient=not self._listed)
            return
        rgb = self._load(row)
        if rgb is None:
            self._clear_image_views()
            return
        circle = (row["circle_cx"], row["circle_cy"], row["circle_r"]) if row["circle_r"] else imaging.detect_circle(rgb)
        tex = self._display_rgb(row) if self.c_adj3d.isChecked() else rgb
        alpha = imaging.fundus_alpha(rgb, circle)
        self.eye3d.field_from_cover = row["modality"] == "montage"    # its angle: what it covers, not its map
        self.eye3d.set_image(tex, alpha, circle)
        self.scan_photo.set_image(tex, alpha, circle)
        self.photo3d.set_photo(tex, alpha)
        self._refresh_photo3d()
        self._push_rd()

    def grab_3d(self) -> QImage:
        """The 3D view as on the screen: with 사진 나란히 the eye and the photo side by side.
        (The eye comes from its framebuffer — QWidget.grab would lose the drawn field of view.)"""
        eye = self.eye3d.grabFramebuffer()
        if not self.scan_photo.isVisible() and not self._twin_on():
            return eye
        dpr = eye.devicePixelRatio()
        out = QImage(round(self.split3d.width() * dpr), round(self.split3d.height() * dpr),
                     QImage.Format.Format_RGB32)
        out.setDevicePixelRatio(dpr)
        out.fill(QColor(0, 0, 0))
        p = QPainter(out)
        p.drawImage(self.eye3d.geometry().topLeft(), eye)
        if self._twin_on():                   # (파노라마 3D 상하 + 좌우: the second eye on the left)
            p.drawImage(self.eye3d_twin.geometry().topLeft(), self.eye3d_twin.grabFramebuffer())
        if self.scan_photo.isVisible():
            p.drawPixmap(self.scan_photo.geometry().topLeft(), self.scan_photo.grab())
        p.end()
        return out

    # -- 파노라마 3D → 동영상으로 저장 (0.13.82) -----------------------------------------------------------
    VIDEO_FPS = 30
    VIDEO_TAIL_S = 2.5            # after the turn to the oblique view: the eye turning this long

    def save_pano3d_video(self) -> None:
        """동영상으로 저장…: the selected photo's 상하 단면 and 좌우 단면 at once, each on its own eye with its
        central angle (Vertical · Horizontal), the slit crossing them, then the eyes turned — an MP4 made
        frame by frame (``write_pano3d_video``)."""
        if self.current is None:
            self.lbl_status.setText("파노라마 3D 동영상 — 사진을 먼저 고르세요")
            return
        name = Path(self.current["original_path"] or self.current["file_path"] or "eye").stem
        path, _ = QFileDialog.getSaveFileName(self, "파노라마 3D 동영상 저장", f"{name}_panorama3d.mp4",
                                              "MP4 동영상 (*.mp4)")
        if not path:
            return
        if not path.lower().endswith(".mp4"):
            path += ".mp4"
        from PySide6.QtWidgets import QProgressDialog
        dlg = QProgressDialog("동영상을 만드는 중…", "취소", 0, 100, self)
        dlg.setWindowTitle("파노라마 3D 동영상")
        dlg.setMinimumDuration(0)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)

        def progress(k: float) -> bool:
            dlg.setValue(int(round(100 * k)))
            QApplication.processEvents()
            return not dlg.wasCanceled()

        try:
            done = self.write_pano3d_video(path, progress=progress)
        except (RuntimeError, ValueError, OSError) as e:
            dlg.close()
            QMessageBox.warning(self, "파노라마 3D 동영상", str(e))
            return
        dlg.close()
        if done is None:
            self.lbl_status.setText("파노라마 3D 동영상을 취소했습니다")
            try:
                Path(path).unlink()
            except OSError:
                pass
            return
        self.lbl_status.setText(f"파노라마 3D 동영상을 저장했습니다 — {Path(path).name} ({done:.0f}초, 상하 · 좌우 단면을 두 안구에서 함께)")

    def write_pano3d_video(self, path, *, axes: str = "hv", fps: int | None = None, progress=None) -> float | None:
        """The 파노라마 3D presentation of the selected photo written to ``path`` (MP4) frame by frame: the
        sections of ``axes`` — "hv": 상하 and 좌우 at once, each on its own eye side by side (상하 left) with its
        central angle — the slit across them, then the eyes turned to the oblique view. Not recorded off the
        screen: every frame is the timeline's (``SlitScanShow.frame``) drawn by the 3D view, so it is smooth
        whatever the PC. Returns its length in seconds (None: ``progress(k)`` said stop)."""
        from .. import video
        if self.current is None:
            raise ValueError("사진을 먼저 고르세요")
        if self._tab() != "3d":
            self._go("3d")
        if self._show.active():
            self._show.stop()
        self._end_intro3d()
        eye, show = self.eye3d, self._show
        eye.stop_motion()
        eye.journey_end()
        QApplication.processEvents()
        if self._3d_dirty:
            self._update_3d()
        fps = int(fps or self.VIDEO_FPS)
        axes = axes if axes in self.PANO_AXES else "hv"
        two = axes == "hv"
        was = (show.direction, show.turn_after, self.c_side3d.isChecked(), eye.detail)
        if eye.detail != "detailed":
            self._set_3d_detail("detailed", save=False)
        self._twin_shown(two)
        QApplication.processEvents()              # (the panes laid out: each eye's view fitted to its own)
        eyes = [(eye, show)]
        show.direction, show.turn_after = self.PANO_WAYS[axes], True
        show.prepare()
        show.playing = False                      # (not played: no status lines, no timer)
        if two:
            twin, tshow = self.eye3d_twin, self._show_twin
            twin.take_photo_from(eye)
            tshow.direction, tshow.turn_after, tshow.show_fov = self.TWIN_WAY, True, show.show_fov
            tshow.prepare()
            tshow.playing = False
            eyes.insert(0, (twin, tshow))         # (상하 on the left)
        total = show.total + self.VIDEO_TAIL_S
        n = int(math.ceil(total * fps))
        grabs = [e.grabFramebuffer() for e, _ in eyes]
        x0 = eyes[0][0].geometry().left()
        size = (sum(g.width() for g in grabs), max(g.height() for g in grabs))
        try:
            with video.VideoFile(path, fps, size) as out:
                for i in range(n):
                    frame = QImage(size[0], size[1], QImage.Format.Format_RGB32)
                    frame.fill(QColor(0, 0, 0))
                    p = QPainter(frame)
                    for e, sh in eyes:
                        sh._apply(sh.frame(i / fps))
                        g = e.grabFramebuffer()
                        g.setDevicePixelRatio(1.0)
                        p.drawImage(round((e.geometry().left() - x0) * e.devicePixelRatio()), 0, g)
                    p.end()
                    out.add(video.qimage_bgr(frame))
                    if progress is not None and not progress((i + 1) / n):
                        return None
        finally:
            show.direction, show.turn_after = was[0], was[1]
            show.playing = False
            for e, sh in eyes:
                e.scan = None
                e.scan_beam = 0.0
            if two:
                self._show_twin.playing = False
                self._twin_away()
            if self.c_side3d.isChecked() != was[2]:
                self.c_side3d.setChecked(was[2])
            if eye.detail != was[3]:
                self._set_3d_detail(was[3], save=False)
            if show.photo is not None:
                show.photo.set_scan(None)
            self._apply_fov_marks()
            self._sync_from_eye()
            eye.update()
        return n / fps

    def _save_3d(self) -> None:
        if self._tab() != "3d":
            self._go("3d")
        img = self.grab_3d()
        path, _ = QFileDialog.getSaveFileName(self, "3D 화면 저장", "eye3d.png", "PNG (*.png)")
        if path:
            img.save(path)

    def _on_disc_picked(self, x: float, y: float) -> None:
        if self.current is None:
            return
        self._set_disc(self.current["id"], x, y)
        self.lbl_status.setText("시신경 유두 위치를 저장했습니다 (3D 시신경에 반영)")

    def _set_disc(self, image_id: int, x: float, y: float) -> None:
        """Store a photo's optic disc position, marked by hand (photos.set_disc)."""
        row = photos.set_disc(self.db, image_id, x, y, self._load)
        if self.current is not None and self.current["id"] == image_id:
            self.current = row
            self._marks_changed()

    def _on_fovea_picked(self, x: float, y: float) -> None:
        if self.current is None:
            return
        self.current = photos.set_fovea(self.db, self.current["id"], x, y)
        self._marks_changed()
        self.lbl_status.setText("황반 위치를 저장했습니다 (3D에서 안구 뒤쪽 한가운데에 맞춤)")

    def _marks_changed(self) -> None:
        """The disc or the macula of the photo shown was marked: the marks on the big photo, the 3D eye —
        and Detail's two enlarged panes (황반 · 시신경 유두) on the new places. (They stayed on the old ones:
        with 원·시신경 표시 off, as at first, nothing on screen showed that the mark was taken.)"""
        self.view2d.set_overlays(*self._marks_of(self.current))
        self._push_mapping()
        self._fill_overview()
        self._sync_field3d()                  # (안저 입체: the disc's hollow where it is marked now)

    def _on_cell_marked(self, image_id: int, what: str, fx: float, fy: float) -> None:
        """시신경유두 · 황반 in the right-click menu of a photo of Simple · Multi. The cell shows the photo
        reduced, so the place comes as fractions of it — in the photo's own pixels here. (These two lines of
        the menu were not connected: on Simple's large photos the right click marked nothing.)"""
        row = self.db.get_image(image_id)
        rgb = self._load(row) if row is not None else None
        if rgb is None:
            return
        if self.current is None or self.current["id"] != image_id:
            self._select_from_multi(image_id)        # (the right click selected it already: the same photo)
            if self.current is None or self.current["id"] != image_id:
                return
        h, w = rgb.shape[:2]
        if what == "disc":
            self._on_disc_picked(fx * w, fy * h)
        elif what == "fovea":
            self._on_fovea_picked(fx * w, fy * h)

    # -- the first view: 16장 보기 (the VK-2 way), or Simple (설정 → 일반 → 환자를 열면) ----------------
    def _relabel_reticam_copies(self) -> int:
        """Photos imported as 일반 안저카메라 (45°) — copies that lost the RetiCam data and file name — but of
        the RetiCam's own picture size: RetiCam photos (176°, 안구 중심각, 광각 보정), so 3D, 몽타주 and the
        measurements place them as wide as they were taken. Once (UI 버전 7); returns how many."""
        prof = get_profile("reticam")
        n = 0
        try:
            with self.db.batch():
                for r in self.db.generic_images():
                    if reticam_size((r["width"], r["height"])):
                        self.db.update_image(r["id"], profile=prof.key, fov_deg=prof.fov_deg, fov_type=prof.fov_type,
                                             projection=prof.projection)
                        n += 1
            if n:
                self.db.log("info", f"카메라 다시 확인: RetiCam 크기의 일반 안저카메라(45°) 사진 {n}장 → {prof.name}")
        except Exception as exc:                   # (an old database without these columns …: leave it)
            self.db.log("error", f"카메라 다시 확인 실패: {exc}")
        return n

    def _put_back_reticam_fields(self) -> int:
        """RetiCam 3100 Plus photos whose field was set from the disc and macula (황반–유두 거리로 크기 맞춤:
        156°, 203° …) at the camera's own 176° again. Once (UI 버전 14); returns how many."""
        try:
            n = photos.put_back_reticam_fields(self.db)
            if n:
                self.db.log("info", f"화각 바로잡기: RetiCam 3100 Plus 사진 {n}장 → 176°")
            return n
        except Exception as exc:                   # (an old database …: leave it)
            self.db.log("error", f"화각 바로잡기 실패: {exc}")
            return 0

    def _grid_mode(self) -> bool:
        """A patient opens on 16장 보기 — unless Simple ("odos") was chosen (an older "overview": 16장 보기)."""
        return bool(self.settings.multi_view) and self.settings.open_view != SIMPLE_MODE

    def _apply_buttons(self) -> None:
        """설정 → 화면 · 툴바: [Multi] (and 보기 → Multi, Ctrl+2) only when 16장 보기 · Multi is used; the
        영상 처리 buttons taken off the toolbar are off it (and out of the 영상 처리 menu)."""
        multi = bool(self.settings.multi_view)
        self.acts["view:multi"].setVisible(multi)
        self.view_acts[MULTI].setVisible(multi)
        hidden = set(self.settings.hidden_tools or ())
        for spec in PROCBAR:
            if spec is not None:
                self.acts[spec[0]].setVisible(spec[0] not in hidden)
        for key, option in OPTIONAL.items():  # (0.13.58: 모의 AF — only when 설정 → 화면 · 툴바 says so)
            self.acts[key].setVisible(bool(getattr(self.settings, option, False)))
        if not self.settings.pseudo_af:
            self._af_off()

    def _sync_grid_bar(self) -> None:
        """16장 보기's line: how many photos, which of them are on screen, the page buttons."""
        g = self.grid
        n, pages = len(g.items()), g.pages()
        first, last = g.page_range()
        self.lbl_grid_page.setText(f"사진 {n}장" + (f"  ·  {first}–{last}  ({g.page() + 1} / {pages})"
                                                   if pages > 1 else ""))
        for b, ok in ((self.btn_grid_prev, g.page() > 0), (self.btn_grid_next, g.page() < pages - 1)):
            b.setVisible(pages > 1)
            b.setEnabled(ok)

    # -- tabs by name -----------------------------------------------------------------
    def _tab(self) -> str:
        w = self.tabs.currentWidget()
        return next((k for k, page in getattr(self, "_pages", {}).items() if page is w), "")

    def _go(self, key: str) -> None:
        key = GONE_VIEWS.get(key, key)
        if self.tabs.currentWidget() is not self._pages[key]:
            self._end_field_fx()
            self._tab_fade.snap()             # the page on screen fades into the next
        self.tabs.setCurrentWidget(self._pages[key])

    def _sync_views(self) -> None:
        """The views of the command toolbar: the one on screen is lit — Simple or Multi on the 다중 보기
        page (whichever opened it), none on 16장 보기 (Multi off); 화면 분할 and [선택 해제] are in the
        menu bar's row on that page."""
        key = self._tab()
        split = key == "multi"
        on = {"view:simple": split and self._split_via != MULTI, "view:multi": split and self._split_via == MULTI,
              "view:all": key == "all", "view3d": key in ("3d", "3d2") and not self._pano_on(),
              "pano3d": self._pano_on()}             # (0.13.50: 파노라마 3D lit while it is what the 3D page shows)
        for k, lit in on.items():
            self.acts[k].setChecked(lit)
        self.multi_bar.setVisible(key == "multi")
        self._sync_picks_ui()
        self._sync_navs()
        self._sync_page_commands()

    def _leave_3d(self) -> None:
        """From the 3D page (or 여러 장 3D) back to the photos it was opened from (Simple as it was · Multi ·
        Detail)."""
        if self._last_view == "multi":
            self.open_picks()
        else:
            self._go(self._last_view)

    def _pano_on(self) -> bool:
        """The 3D page was opened by 파노라마 3D (its button is lit, not [3D]'s) — until the page is left
        or [3D] is pressed."""
        return bool(getattr(self, "_pano3d", False)) and self._tab() == "3d"

    def _on_tab(self, i: int) -> None:
        key = self._tab()
        if key != "3d":
            self._pano3d = False
            self._twin_away()                     # (파노라마 3D 상하 + 좌우's second eye)
        if key == "all" and self._shown_view not in ("", "all"):
            # where [Detail] again goes back to — 0.13.75: never 3D (another view puts 3D away): the photos
            # 3D was opened from; 3D opened from Detail itself: where Detail was opened from (0.13.81 — before,
            # Detail → 3D → Detail made [Detail] again go to the newest OD | OS)
            back = self._last_view if self._shown_view in ("3d", "3d2") else self._shown_view
            if back != "all":
                self._detail_from = back
        if key != self._shown_view:
            self._pick_pre = None             # (a click before another view is no double click's first)
        into_grid = (key == "grid") != (self._shown_view == "grid")
        self._shown_view = key
        if into_grid:
            # the numbers in the photo list depend on the page (``_numbered``: none on 16장 보기 for Simple's
            # newest OD | OS) — marked again here: a patient opened or [Simple] pressed on 16장 보기 showed ① ②
            # framed without their numbers (극한 테스트)
            self._mark_picks()
        self._end_field3d()                   # (안저 입체 was on the photo of the page before)
        if self._dock_at is not None and key in self.PEEK_TABS:
            # Simple ↔ Detail with the mouse on the list (a click on a photo of it): the grown row stays as it
            # is. Before, it shrank at once and grew again — the photos jumped under the resting mouse, and the
            # second click of a double click came down on the photo beside the one clicked (극한 테스트)
            self._apply_dock()
            self.dock.update()
        else:
            self._end_peek()                  # (미리 보기 was over the view before — and the mouse resting on
            QTimer.singleShot(0, self._grow_under_resting_mouse)    # the list, it grows on this one at once)
        if key and key not in ("3d", "3d2"):
            self._last_view = key             # where the 3D icon goes back to
        if key != "3d2" and self.pair3d.image_ids:
            self.pair3d.clear()               # (its two photos are let go)
        self._sync_views()
        # 16장 보기 is the photo list itself: its pages take the strip's place
        self._sync_strip()
        self.grid_bar.setVisible(key == "grid")
        if key == "grid":
            self._sync_grid_bar()
        self._fit_banner()
        self._place_overview(key == "all")
        if key != "3d":
            self._show.stop()
            # 박리 입체 (0.13.71): the 3D page left, it is off — [3D] opens the plain eye again, whether 박리 3D
            # or the switch turned it on (before, it stayed on: every [3D] after it showed a lifted retina)
            if getattr(self, "c_rd3d", None) is not None and self.c_rd3d.isChecked():
                self.set_detach3d(False)      # (0.13.82: back to 3D, the look it had)
            self._tween._finish()
        if self._3d_dirty and (key == "3d" or (key == "all" and self._ov_gl)):
            self._update_3d()
        if key == "3d" and self._gl_msg:
            msg, self._gl_msg = self._gl_msg, ""
            QMessageBox.warning(self, "3D", msg)
        if key == "multi":
            self._fill_multi()
        if key == "all":
            self._fill_overview()
            self.view2d.setFocus()            # ← / →: the photo before / after
        self._apply_spin()
        self._tab_fade.play()

    def _apply_spin(self) -> None:
        """자동 회전 turns the eye in the 3D tab only (not the small pane of Detail)."""
        on = self.c_spin3d.isChecked() and self._tab() == "3d"
        self.eye3d.set_auto_rotate(self.SPIN if on else 0.0)

    # -- Detail (모두 보기): 큰 2D + 황반 · 시신경 유두 확대 -------------------------------------
    def _build_overview(self) -> QWidget:
        w = QWidget()
        self.ov_big = QWidget()                          # view2d goes here while Detail is shown
        self._ov_big_lay = QVBoxLayout(self.ov_big)
        self._ov_big_lay.setContentsMargins(0, 0, 0, 0)
        # 다시 분석 (0.13.41: a picture button on Detail's big photo, top right, under the eye — it was in the photo list's
        # right-click menu → 기타): the image circle, the disc and the macula found again
        self.b_reanalyse = QToolButton(self.ov_big)
        self.b_reanalyse.setObjectName("ovTool")
        self.b_reanalyse.setIcon(icon_looks.icon("reanalyse", style="accent"))
        self.b_reanalyse.setIconSize(QSize(22, 22))
        self.b_reanalyse.setFixedSize(36, 36)
        self.b_reanalyse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_reanalyse.setAccessibleName("다시 분석")
        self.b_reanalyse.setToolTip("<b>다시 분석</b><br>이 사진의 원 · 시신경 유두 · 황반을 다시 찾습니다 "
                                    "(직접 지정한 위치는 지워집니다)")
        self.b_reanalyse.clicked.connect(self._reanalyse_shown)
        self.ov_big.installEventFilter(self)
        side = QSplitter(Qt.Orientation.Vertical)       # two equal panes, heights can be dragged
        side.setObjectName("ovSide")
        side.setChildrenCollapsible(False)
        side.setHandleWidth(4)
        # the two places looked at first, enlarged: the macula and the optic disc of the big photo
        self.ov_macula = ImageView()
        self.ov_zoom = ImageView()                       # the disc
        for v, what in ((self.ov_macula, "Macula"), (self.ov_zoom, "Optic Disc")):
            v.set_navigator(False)
            v.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # a small pane:
            v.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)     # move by dragging
            dbl = "Optic Disc 3D로" if v is self.ov_zoom else f"큰 사진을 {what} 쪽으로 확대"
            v.setToolTip(f"{what} 확대 — 휠: 배율 · 드래그: 이동 · 더블클릭: {dbl}\n"
                         "잘못 찾았으면 여기나 큰 사진에서 오른쪽 클릭 → 황반 / 시신경유두로 지정")
            v.zoomChanged.connect(lambda _: self._ov_sync_roi())
            v.horizontalScrollBar().valueChanged.connect(lambda _: self._ov_sync_roi())
            v.verticalScrollBar().valueChanged.connect(lambda _: self._ov_sync_roi())
            # (the big photo's own pixels: the right click → 시신경유두 · 황반 marks it as the big photo does)
            v.mark_menu = True
            v.discPicked.connect(self._on_disc_picked)
            v.foveaPicked.connect(self._on_fovea_picked)
        # 유두 3D (0.13.68): the disc pane shows the disc turned as a surface — worked out only when asked for
        # ([유두 3D] in its heading · a double click on it or on the disc of the big photo); a double click on
        # the turned disc: flat again
        self.ov_zoom.dblclick_leaves = True              # (a double click only says so: it does not fit the pane)
        self.ov_disc3d = Disc3DView()
        self.ov_disc3d.setToolTip("유두 3D — 드래그: 돌리기 · 휠: 배율 · 오른쪽 클릭: 처음 각도 · 더블클릭: 평면으로\n"
                                  "C/D (추정): 초록 선 = 디스크, 노란 선 = 컵 — 점을 끌면 그 점이, 선을 끌면 선 전체가 "
                                  "커지거나 작아집니다 · [C/D] 누르기: 선 숨기기 / 보이기 · [↺ 자동]: 자동으로 되돌리기")
        self.ov_disc3d.activated.connect(lambda: self._set_disc3d(False))
        # C/D on the turned disc (0.13.70): lines set by hand are the photo's (meta_json["cd"]); the zoom and
        # whether the lines are drawn are remembered (설정)
        self.ov_disc3d.zoom = min(max(float(self.settings.detail_disc3d_zoom), DISC3D_ZOOM_RANGE[0]),
                                  DISC3D_ZOOM_RANGE[1])
        self.ov_disc3d.lines_on = bool(self.settings.detail_disc3d_lines)
        self.ov_disc3d.outlined.connect(self._store_disc_cd)
        self._disc3d_look = QTimer(self)                 # (one save for a turn of the wheel)
        self._disc3d_look.setSingleShot(True)
        self._disc3d_look.setInterval(600)
        self._disc3d_look.timeout.connect(self._save_disc3d_look)
        self.ov_disc3d.looked.connect(self._disc3d_look.start)
        self._ov_disc_stack = QStackedWidget()
        self._ov_disc_stack.addWidget(self.ov_zoom)
        self._ov_disc_stack.addWidget(self.ov_disc3d)
        self._disc3d_on = False
        self.ov_3d = QWidget()                           # (the 3D eye stays in its own tab)
        self._ov_3d_lay = QVBoxLayout(self.ov_3d)
        self._ov_3d_lay.setContentsMargins(0, 0, 0, 0)
        self._ov_gl = False
        self._gl_msg = ""
        self._ov3d_timer = QTimer(self)
        self._ov3d_timer.setSingleShot(True)
        self.ov_heads = {}
        self._ov_titles = {"macula": "Macula", "zoom": "Optic Disc"}
        for key, body in (("macula", self.ov_macula), ("zoom", self.ov_zoom)):
            pane = QFrame()
            pane.setObjectName("ovPane")
            v = QVBoxLayout(pane)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(0)
            head = QPushButton(f"{self._ov_titles[key]}   ⤢")
            head.setObjectName("ovHead")
            head.setToolTip(f"큰 사진을 {self._ov_titles[key]} 쪽으로 확대 (큰 사진 전체로: 0 키)")
            head.clicked.connect(lambda _=False, k=key: self._ov_focus(k))
            heading = QWidget()
            row = QHBoxLayout(heading)
            row.setContentsMargins(0, 0, 4, 0)
            row.setSpacing(2)
            row.addWidget(head, 1)
            if key == "zoom":
                # [유두 3D]: the disc pane flat ↔ turned (on: lit)
                b = QToolButton()
                b.setObjectName("ovDisc3d")
                b.setCheckable(True)
                b.setIcon(icon_looks.icon("disc3d", style="accent"))
                b.setIconSize(QSize(22, 22))
                b.setFixedSize(34, 26)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setAccessibleName("Optic Disc 3D")
                b.setToolTip("Optic Disc 3D")
                b.toggled.connect(self._set_disc3d)
                row.addWidget(b)
                self.b_disc3d = b
                body.activated.connect(lambda: self._set_disc3d(True))
                body = self._ov_disc_stack
            else:
                body.activated.connect(lambda k=key: self._ov_focus(k))
            v.addWidget(heading)
            v.addWidget(body, 1)
            body.setMinimumHeight(60)
            body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)   # equal heights
            side.addWidget(pane)
            side.setStretchFactor(side.count() - 1, 1)
            self.ov_heads[key] = head
        self._spot_pane = self._build_spot_pane()
        side.addWidget(self._spot_pane)
        side.setStretchFactor(side.count() - 1, 1)
        self._spot_pane.setVisible(bool(self.settings.detail_spots))   # (0.13.93: 병변 자동 판정 is an option)
        self._ov_side = side
        self.ov_split = QSplitter(Qt.Orientation.Horizontal)
        self.ov_split.setChildrenCollapsible(False)
        self.ov_split.addWidget(self.ov_big)
        self.ov_split.addWidget(side)
        self.ov_split.setStretchFactor(0, 3)
        self.ov_split.setStretchFactor(1, 1)
        self.ov_split.setSizes([900, 340])
        side.setSizes([260, 260, 260])
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.ov_split)
        # where the two panes look: frames on the big photo (macula light blue, disc yellow — as the marks)
        self._ov_rois = {}
        for key, color in (("macula", QColor(80, 220, 255)), ("zoom", QColor(255, 214, 10))):
            roi = QGraphicsRectItem()
            roi.setPen(QPen(color, 0, Qt.PenStyle.DashLine))
            roi.setZValue(30)
            roi.setVisible(False)
            self.view2d.scene().addItem(roi)
            self._ov_rois[key] = roi
        self._ov_roi = self._ov_rois["zoom"]
        self.view2d.viewport().installEventFilter(self)
        for v in (self.ov_macula, self.ov_zoom, self.ov_spot):
            v.viewport().installEventFilter(self)
        self._spot_marks = SpotMarks(self.view2d.scene())
        self._ov_img: int | None = None
        self._ov_targets: dict = {}              # pane -> ((x, y), width) of the place it shows
        self._ov_center = None
        self._ov_press = None
        self._ov_busy = False
        return w

    def _ov_3d_button(self) -> None:
        b = QPushButton("3D 안구 보기 →")
        b.setObjectName("ovOpen3d")
        b.setToolTip("이 PC 에서는 3D 를 작은 화면에 함께 띄우지 않습니다 — 3D 안구 탭에서 봅니다")
        b.clicked.connect(lambda: self._go("3d"))
        self._ov_3d_lay.addWidget(b)

    def _on_gl_error(self, msg: str) -> None:
        self._sync_detail_buttons()           # (자세히 that could not be prepared fell back to 간단히)
        if self.settings.opengl == "software" or os.getenv("FUNDUSVIEW_SOFTWARE_GL") == "1":
            # already the software renderer: the advice below would send the user in a circle
            msg += ("\n\n이미 '소프트웨어 렌더링'으로 켜져 있습니다. 프로그램 폴더에 opengl32sw.dll 이 있는지 "
                    "확인하고, 없으면 프로그램을 다시 설치해 보세요.")
        else:
            msg += "\n\n설정 > 일반 > 3D 렌더링을 '소프트웨어 렌더링'으로 바꾸고 다시 시작해 보세요."
        if self._ov_gl and not self.eye3d._ok and self.split3d.parent() is self.ov_3d:
            # OpenGL failed in the small 3D pane: no pop-up at every start — the pane becomes a
            # button, and the message is shown when the 3D tab is opened
            self._ov_gl = False
            self._lay3d.addWidget(self.split3d, 1)
            self._ov_3d_button()
            self._gl_msg = msg
            return
        QMessageBox.warning(self, "3D", msg)

    def _place_overview(self, on: bool) -> None:
        """Move the 2D view (and the 3D eye) into Detail or back to their own tabs."""
        if on == self._ov_on:
            return
        self._ov_on = on
        if on:
            self._ov_big_lay.addWidget(self.view2d)
            self._place_reanalyse()
            if self._ov_gl and self._full3d is None:
                self._ov_3d_lay.addWidget(self.split3d, 1)
        else:
            self._lay2d.addWidget(self.view2d)
            if self._full3d is None and self.split3d.parent() is self.ov_3d:
                self._lay3d.addWidget(self.split3d, 1)
        self.view2d.show()
        self.split3d.show()
        for key, view in (("macula", self.ov_macula), ("zoom", self.ov_zoom)):
            self._ov_rois[key].setVisible(on and view.has_image())
        self._spot_marks.set_visible(on and bool(self.settings.detail_spots and self.settings.detail_spot_marks))

    def _fill_overview(self, multi: bool = True) -> None:
        """Detail의 작은 화면 둘: 큰 화면과 같은 처리를 한 사진의 황반과 시신경 유두를 확대해서."""
        if not self._ov_on:
            return
        row = self.current
        rgb = self.view2d._rgb if row is not None else None     # what the big view shows now
        shared = self.view2d.pixmap() if rgb is not None else None   # one pixmap for the three views
        self._ov_busy = True                                    # set_rgb fits the view: not a pan
        try:
            for v in (self.ov_macula, self.ov_zoom, self.ov_spot):
                v.set_rgb(rgb, pixmap=shared)
        finally:
            self._ov_busy = False
        if rgb is None:
            self._ov_img, self._ov_targets = None, {}
            for roi in self._ov_rois.values():
                roi.setVisible(False)
            self._spots_clear()
            return
        self._ov_img = row["id"]
        h, w = rgb.shape[:2]
        _, disc, fovea = self._marks_of(row)
        # how much is shown: the macula with its surround, the disc with the vessels leaving it —
        # by the photo's own scale (the disc–fovea distance, about 15°) where both were found
        d = math.hypot(disc[0] - fovea[0], disc[1] - fovea[1]) if disc and fovea else None
        long = max(w, h)
        centre = (w / 2, h / 2)
        self._ov_targets = {"macula": (fovea or centre, 1.5 * d if d else long / 3),
                            "zoom": (disc or centre, 0.85 * d if d else long / OV_ZOOM)}
        for key, found in (("macula", fovea), ("zoom", disc)):
            note = "" if found else "  (찾지 못함 — 사진 가운데)"
            self.ov_heads[key].setText(f"{self._ov_titles[key]}{note}   ⤢")
        self._spots_look(row, rgb)
        self._ov_apply()
        self._fill_disc3d()

    # -- 유두 3D (0.13.68, disc3d_pane.py): Detail's 시신경 유두 pane turned as a surface ------------------------
    def _set_disc3d(self, on: bool, save: bool = True) -> None:
        """[유두 3D] (or a double click on the disc pane · on the disc of the big photo · on the turned disc):
        Detail's 시신경 유두 pane flat ↔ the disc at a slant, as a surface. Remembered (설정): on, every photo
        shown on Detail is turned — off, nothing of it is worked out."""
        on = bool(on)
        self._disc3d_on = on
        if self.b_disc3d.isChecked() != on:
            self.b_disc3d.blockSignals(True)
            self.b_disc3d.setChecked(on)
            self.b_disc3d.blockSignals(False)
        self._ov_disc_stack.setCurrentWidget(self.ov_disc3d if on else self.ov_zoom)
        if save and bool(self.settings.detail_disc3d) != on:
            self.settings.detail_disc3d = on
            try:
                self.settings.save()
            except OSError:
                pass
        if on:
            self._fill_disc3d()
        elif self._ov_on:
            QTimer.singleShot(0, self._ov_apply)      # (the flat pane back on its place)
        if getattr(self, "_ov_on", False):
            self._ov_sync_roi()

    def _fill_disc3d(self) -> None:
        """The turned disc of the photo on Detail (worked out by the pane once it is on screen)."""
        if not (self._disc3d_on and getattr(self, "_ov_on", False)):
            return
        row = self.current
        rgb = self.view2d._rgb if row is not None else None
        if rgb is None:
            self.ov_disc3d.clear()
        elif row["disc_x"] is None:
            self.ov_disc3d.clear(DISC3D_NO_DISC)
        else:
            src = self._disc_source(row, rgb)
            size = discpair.disc_diameter_px(src.geometry, src.disc, (rgb.shape[1], rgb.shape[0]))
            taken = self._cache.get(row["id"])         # the shape from the photo as taken (not its filter)
            marks = _row_meta(row).get("cd")           # the C/D lines set by hand on this photo
            self.ov_disc3d.set_disc(row["id"], rgb, taken, src.disc, size, self.settings.disc3d_method,
                                    marks=marks if isinstance(marks, dict) else None)
        self._ov_sync_roi()

    def _store_disc_cd(self, image_id: int, marks) -> None:
        """유두 3D's C/D lines set by hand are kept with the photo (``meta_json["cd"]``: the disc's and the cup's
        points in the photo's pixels) — None ([↺ 자동]): as found again."""
        fresh = self.db.get_image(image_id)
        if fresh is None:
            return
        meta = _row_meta(fresh)
        if marks is None:
            if "cd" not in meta:
                return
            del meta["cd"]
        else:
            meta["cd"] = marks
        self.db.update_image(image_id, meta_json=meta)
        if self.current is not None and self.current["id"] == image_id:
            self.current = self.db.get_image(image_id)

    def _save_disc3d_look(self) -> None:
        self.settings.detail_disc3d_zoom = round(float(self.ov_disc3d.zoom), 3)
        self.settings.detail_disc3d_lines = bool(self.ov_disc3d.lines_on)
        try:
            self.settings.save()
        except OSError:
            pass

    def _disc_hit(self, pos) -> bool:
        """Detail: is ``pos`` (on the big photo's viewport) on the photo's optic disc (as found or marked)?"""
        row = self.current
        if row is None or row["disc_x"] is None or not self.view2d.has_image() or self.view2d.tool != "zoom":
            return False
        sp = self.view2d.mapToScene(pos)
        rgb = self.view2d._rgb
        try:
            src = self._disc_source(row, rgb)
            size = discpair.disc_diameter_px(src.geometry, src.disc, (rgb.shape[1], rgb.shape[0]))
        except Exception:
            return False
        reach = max(0.75 * size, 12.0 / max(self.view2d.zoom, 1e-6))   # the disc and a little round it
        return math.hypot(sp.x() - row["disc_x"], sp.y() - row["disc_y"]) <= reach

    def _ov_focus(self, key: str) -> None:
        """The big photo zoomed to the place a pane shows (황반 / 시신경 유두), with its surround."""
        if key not in self._ov_targets or not self.view2d.has_image():
            return
        (x, y), w = self._ov_targets[key]
        w *= 2.0
        vw, vh = max(self.view2d.viewport().width(), 1), max(self.view2d.viewport().height(), 1)
        h = w * vh / vw
        self.view2d.zoom_to_rect(QRectF(x - w / 2, y - h / 2, w, h))

    def _ov_apply(self) -> None:
        """Each pane on its place, that place's width across the pane."""
        if not self._ov_on or self._closing:
            return
        from shiboken6 import isValid
        if not (isValid(self.ov_macula) and isValid(self.ov_zoom)):
            return                                 # (asked for by a timer, run after the window was taken down)
        self._ov_busy = True                       # the scroll bars move: keep the asked-for centres
        try:
            for key, view in (("macula", self.ov_macula), ("zoom", self.ov_zoom), ("spot", self.ov_spot)):
                if key not in self._ov_targets or not view.has_image():
                    continue
                (x, y), w = self._ov_targets[key]
                vw, vh = max(view.viewport().width(), 1), max(view.viewport().height(), 1)
                h = w * vh / vw
                view.zoom_to_rect(QRectF(x - w / 2, y - h / 2, w, h), animate=False)
        finally:
            self._ov_busy = False
        self._ov_sync_roi()

    def _ov_sync_roi(self) -> None:
        """큰 사진 위의 틀 = 두 확대 화면에 지금 보이는 곳 (확대 화면을 끌어 옮기면 틀도 따라감) — 유두 3D: 돌려
        보이는 사진의 네모."""
        for key, view in (("macula", self.ov_macula), ("zoom", self.ov_zoom)):
            roi = self._ov_rois[key]
            if not (self._ov_on and view.has_image()):
                roi.setVisible(False)
                continue
            if key == "zoom" and self._disc3d_on:
                f = self.ov_disc3d.field()
                r = (QRectF(f[0], f[1], f[2], f[2]).intersected(QRectF(view._pix.pixmap().rect()))
                     if f is not None else QRectF())
                roi.setRect(r)
                roi.setVisible(not r.isEmpty())
                continue
            vis = view.mapToScene(view.viewport().rect()).boundingRect()
            r = vis.intersected(QRectF(view._pix.pixmap().rect()))
            roi.setRect(r)
            roi.setVisible(not r.isEmpty())

    # -- 의심 부위 (0.13.91, lesions.py · spots.py): Detail's third pane — the places a learned model takes for a
    # lesion (망막박리 · 미세동맥류 · 출혈 · 경성삼출물 · 면화반), framed on the big photo and enlarged here one at a time ----
    SPOT_TITLE = "Suspicious"
    SPOT_NO_MODEL = "의심 부위 모델을 읽지 못했습니다"

    def _build_spot_pane(self) -> QWidget:
        self.ov_spot = ImageView()
        self.ov_spot.set_navigator(False)
        self.ov_spot.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ov_spot.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ov_spot.setToolTip("의심 부위 확대 — 학습한 모델이 망막박리 · 미세동맥류 · 출혈 · 경성삼출물 · 면화반으로 본 곳 (진단 아님 · 확인 필요)\n"
                                "◀ ▶ 또는 큰 사진의 번호 틀 누르기: 다른 곳 · 휠: 배율 · 드래그: 이동 · 더블클릭: 큰 사진을 그곳으로")
        self.ov_spot.zoomChanged.connect(lambda _: self._ov_sync_roi())
        self.ov_spot.activated.connect(lambda: self._ov_focus("spot"))
        self.ov_spot.mark_menu = True
        self.ov_spot.discPicked.connect(self._on_disc_picked)
        self.ov_spot.foveaPicked.connect(self._on_fovea_picked)
        self.ov_spot.set_empty_text("")
        pane = QFrame()
        pane.setObjectName("ovPane")
        v = QVBoxLayout(pane)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        heading = QWidget()
        row = QHBoxLayout(heading)
        row.setContentsMargins(0, 0, 4, 0)
        row.setSpacing(2)
        head = QPushButton(f"{self.SPOT_TITLE}   ⤢")
        head.setObjectName("ovHead")
        head.setToolTip("큰 사진을 이 의심 부위 쪽으로 확대 (큰 사진 전체로: 0 키)")
        head.clicked.connect(lambda: self._ov_focus("spot"))
        row.addWidget(head, 1)
        self.b_spot_prev, self.b_spot_next = QToolButton(), QToolButton()
        for b, text, tip, step in ((self.b_spot_prev, "◀", "앞의 의심 부위", -1), (self.b_spot_next, "▶", "다음 의심 부위", 1)):
            b.setObjectName("ovDisc3d")
            b.setText(text)
            b.setFixedSize(30, 26)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda _=False, k=step: self._spot_step(k))
            row.addWidget(b)
        # [표시 ▾]: the marks on the big photo on / off (off at first: the photo stays readable); ▾ their look,
        # and 병변 자동 판정 as a whole off
        self.b_spots = QToolButton()
        self.b_spots.setObjectName("ovDisc3d")
        self.b_spots.setCheckable(True)
        self.b_spots.setText("표시")
        self.b_spots.setFixedSize(58, 26)
        self.b_spots.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_spots.setToolTip("큰 사진에 의심 부위 표시 켜기 / 끄기 (꺼도 이 칸은 의심 부위를 확대합니다)\n"
                                "▾: 표시 모양 — 화살표 · 모서리 · 네모 · 번호만, 병변 자동 판정 끄기")
        self.b_spots.setAccessibleName("큰 사진에 의심 부위 표시")
        self.b_spots.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.b_spots.setChecked(bool(self.settings.detail_spot_marks))
        self.b_spots.toggled.connect(self._set_spot_marks)
        menu = QMenu(self.b_spots)
        group = QActionGroup(menu)
        group.setExclusive(True)
        self.spot_style_acts = {}
        for key, text in SPOT_STYLES:
            a = menu.addAction(text)
            a.setCheckable(True)
            a.setChecked(key == (self.settings.detail_spot_style or "arrow"))
            a.triggered.connect(lambda _=False, k=key: self._set_spot_style(k))
            group.addAction(a)
            self.spot_style_acts[key] = a
        menu.addSeparator()
        self.act_spot_names = menu.addAction("병변 이름 보이기")
        self.act_spot_names.setCheckable(True)
        self.act_spot_names.setChecked(bool(self.settings.detail_spot_names))
        self.act_spot_names.setToolTip("칸 제목과 큰 사진의 번호 옆에 병변 이름(출혈 · 미세동맥류 …)을 씁니다")
        self.act_spot_names.toggled.connect(self._set_spot_names)
        self.act_spot_dx = menu.addAction("질환 의심 보이기")
        self.act_spot_dx.setCheckable(True)
        self.act_spot_dx.setChecked(bool(self.settings.detail_diseases))
        self.act_spot_dx.setToolTip("칸 위에 사진 전체로 본 질환 의심(병적 근시 · 망막색소변성 · 시신경유두부종)을 한 줄로 씁니다")
        self.act_spot_dx.toggled.connect(self._set_diseases)
        self.act_spot_find = menu.addAction("병변 자동 판정 사용")
        self.act_spot_find.setCheckable(True)
        self.act_spot_find.setChecked(bool(self.settings.detail_spots))
        self.act_spot_find.setToolTip("끄면 이 칸이 없어지고 사진을 자동으로 판정하지 않습니다 — 다시 켜기: 설정 → 화면 · 툴바")
        self.act_spot_find.toggled.connect(self._spots_off_by_menu)
        self.b_spots.setMenu(menu)
        row.addWidget(self.b_spots)
        v.addWidget(heading)
        # 질환 의심 (diseasenet): the photo as a whole — a line of words over the pane, nothing on the photo
        self.ov_spot_dx = QLabel()
        self.ov_spot_dx.setObjectName("ovDx")
        self.ov_spot_dx.setWordWrap(True)
        self.ov_spot_dx.setStyleSheet(f"QLabel#ovDx {{ color: {theme.ORANGE}; font-size: 12px; padding: 1px 8px 3px 8px; }}")
        self.ov_spot_dx.setVisible(False)
        v.addWidget(self.ov_spot_dx)
        v.addWidget(self.ov_spot, 1)
        self.ov_spot.setMinimumHeight(60)
        self.ov_spot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.ov_heads["spot"] = head
        self._ov_titles["spot"] = self.SPOT_TITLE
        return pane

    def _set_spots(self, on: bool) -> None:
        """병변 자동 판정 (설정 → 화면 · 툴바, or ▾ off; remembered; off at first): 의심 부위 found on every photo shown
        on Detail — or nothing of it: no pane, no mark, no model reading the photo."""
        on = bool(on)
        shown = self._spot_pane.isVisibleTo(self._ov_side)
        if self.act_spot_find.isChecked() != on:
            self.act_spot_find.blockSignals(True)
            self.act_spot_find.setChecked(on)
            self.act_spot_find.blockSignals(False)
        if bool(self.settings.detail_spots) != on:
            self.settings.detail_spots = on
            self._save_settings_quietly()
        if shown == on:
            return
        self._spot_pane.setVisible(on)
        if on:
            self._ov_side.setSizes([1000] * self._ov_side.count())     # (the three as high as each other)
        self._spot_marks.set_visible(self._spot_marks_on())
        QTimer.singleShot(0, self._ov_apply)     # the panes' heights changed: each looks at its place again
        if self._ov_on and self.current is not None and self.view2d.has_image():
            self._spots_look(self.current, self.view2d._rgb)

    def _spots_off_by_menu(self, on: bool) -> None:
        self._set_spots(on)
        if not on:
            self.lbl_status.setText("병변 자동 판정을 껐습니다 — 다시 켜기: 설정 → 화면 · 툴바")

    def _set_diseases(self, on: bool) -> None:
        """▾ 질환 의심 보이기 (remembered; on at first)."""
        if bool(self.settings.detail_diseases) != bool(on):
            self.settings.detail_diseases = bool(on)
            self._save_settings_quietly()
        self._spots_show()

    def _set_spot_marks(self, on: bool) -> None:
        """[표시]: the marks on the big photo (remembered). The pane shows the places either way."""
        on = bool(on)
        if self.b_spots.isChecked() != on:
            self.b_spots.blockSignals(True)
            self.b_spots.setChecked(on)
            self.b_spots.blockSignals(False)
        if bool(self.settings.detail_spot_marks) != on:
            self.settings.detail_spot_marks = on
            self._save_settings_quietly()
        if not on:
            self._spot_pane_on_top(False)       # the marks gone: back under 황반 · 시신경 유두
        self._spots_show()

    def _spot_pane_on_top(self, top: bool) -> None:
        """The 의심 부위 pane at the top of the column (a number chosen on the big photo: its place enlarged where
        the eye goes first) or under 황반 · 시신경 유두 (as it starts). The panes' heights stay as they were."""
        side, pane = self._ov_side, self._spot_pane
        at = side.indexOf(pane)
        want = 0 if top else side.count() - 1
        if at == want:
            return
        sizes = side.sizes()
        side.insertWidget(want, pane)
        side.setSizes(sizes)
        QTimer.singleShot(0, self._ov_apply)     # the panes moved: each looks at its place again

    def _set_spot_style(self, key: str) -> None:
        """▾ 화살표 · 모서리 · 네모 · 번호만 (remembered) — and the marks shown, to see it."""
        if key not in self.spot_style_acts:
            return
        self.spot_style_acts[key].setChecked(True)
        if self.settings.detail_spot_style != key:
            self.settings.detail_spot_style = key
            self._save_settings_quietly()
        if not self.settings.detail_spot_marks:
            self._set_spot_marks(True)
        else:
            self._spots_show()

    def _set_spot_names(self, on: bool) -> None:
        """▾ 병변 이름 보이기 (remembered; off at first)."""
        if bool(self.settings.detail_spot_names) != bool(on):
            self.settings.detail_spot_names = bool(on)
            self._save_settings_quietly()
        self._spots_show()

    def _save_settings_quietly(self) -> None:
        try:
            self.settings.save()
        except OSError:
            pass

    def _spot_marks_on(self) -> bool:
        return bool(self._ov_on and self.settings.detail_spots and self.settings.detail_spot_marks)

    def _spots_clear(self) -> None:
        self._spot_groups, self._spot_index, self._spot_key, self._spot_reps = [], 0, None, []
        self._spot_dx = []
        if hasattr(self, "_spot_marks"):
            self._spot_marks.clear()
        self._ov_targets.pop("spot", None)

    def _spots_look(self, row, rgb) -> None:
        """The spots of the photo on Detail: kept from before, or asked of the model (the pane says so)."""
        self._spots_clear()
        if row is None or rgb is None:
            self._spots_show("")
            return
        if not self.settings.detail_spots:           # 병변 자동 판정 off: the pane is not there, nothing is looked for
            self._spots_show("")
            return
        if lesions.problem():
            self._spots_show(self.SPOT_NO_MODEL)
            return
        taken = self._cache.get(row["id"])           # the photo as taken (not its filter), where it is the same size
        src = taken if taken is not None and taken.shape[:2] == rgb.shape[:2] else rgb
        circle, tmax, avoid, self._spot_ppd = lesions.args_for(row, src)
        self._spot_centre = (circle[0], circle[1])
        coarse = lesions.too_coarse(self._spot_ppd)
        if coarse:                                   # a small copy of a photo: nothing the model can read
            self._spots_show(coarse)
            return
        key = SpotFinder.key(row["id"], circle, tmax, avoid)
        self._spot_key = key
        got = self._spot_finder.known(key)
        if got is None:
            self._spot_finder.request(key, src, circle, tmax, avoid)
            self._spots_show("의심 부위를 찾는 중…")
            return
        self._spots_take(got)

    def _on_spots_found(self, image_id: int, spots, key) -> None:
        self._spot_finder.keep(key, spots)
        if key == self._spot_key and self._ov_on and self.current is not None and self.current["id"] == image_id:
            self._spots_take(spots)
            self._ov_apply()

    def _spots_take(self, spots) -> None:
        self._spot_groups = lesions.groups(list(spots), SPOT_GROUP_DEG * self._spot_ppd,
                                           SPOT_GROUP_MAX_DEG * self._spot_ppd)
        self._spot_reps = lesions.representatives(self._spot_groups)    # one a kind: what ◀ ▶ step through
        self._spot_index = self._spot_reps[0] if self._spot_reps else 0
        self._spot_dx = self._spot_finder.suspects(self._spot_key)
        self._spots_show()

    def _spot_step(self, k: int) -> None:
        if not self._spot_groups:
            return
        self._spot_index = lesions.step(self._spot_reps, self._spot_groups, self._spot_index, k)
        self._spots_show()
        self._ov_apply()

    def _spots_show(self, message: str | None = None) -> None:
        """The pane's heading, its view and the frames on the big photo, as the groups and the one chosen are."""
        groups, i, reps = self._spot_groups, self._spot_index, self._spot_reps
        names = bool(self.settings.detail_spot_names)
        many = len(reps) > 1 or (bool(groups) and i not in reps)
        self.b_spot_prev.setEnabled(many)
        self.b_spot_next.setEnabled(many)
        head = self.ov_heads["spot"]
        if groups:
            g = groups[i]
            # a kind's representative: "2/3" of them; a place clicked on the big photo: its number
            where = f"{reps.index(i) + 1}/{len(reps)} · #{i + 1}" if i in reps else f"#{i + 1}"
            head.setText(f"{self.SPOT_TITLE} {where}" + (f" · {spot_describe(g)}" if names else "") + "   ⤢")
            head.setToolTip("큰 사진을 이 의심 부위 쪽으로 확대 — 학습한 모델의 추정입니다 (진단 아님)")
            self._ov_targets["spot"] = spot_view_rect(g, self._spot_ppd)
            self.ov_spot.set_empty_text("")
            if not self.ov_spot.has_image() and self.view2d.has_image():
                self.ov_spot.set_rgb(self.view2d._rgb, pixmap=self.view2d.pixmap())
        else:
            if message is None:
                message = "의심 부위를 찾지 못했습니다" if self._spot_key is not None else ""
            head.setText(f"{self.SPOT_TITLE}   ⤢")
            self._ov_targets.pop("spot", None)
            self.ov_spot.set_rgb(None)
            self.ov_spot.set_empty_text(message)
        self._spots_show_dx()
        self._spot_marks.show(groups, i, self._spot_marks_on(), self._spot_ppd,
                              style=self.settings.detail_spot_style or "arrow", centre=self._spot_centre, names=names)

    def _spots_show_dx(self) -> None:
        """The line of diseases the photo is suspected of (▾ 질환 의심 보이기), hidden when there are none."""
        found = self._spot_dx if self.settings.detail_diseases else []
        self.ov_spot_dx.setText(diseasenet.line(found))
        self.ov_spot_dx.setToolTip(
            "\n".join(f"{s.name}: 이 질환이 없는 학습 사진의 {s.beats * 100:.0f} %보다 높은 점수" for s in found)
            + "\n사진 전체로 본 학습 모델의 추정입니다 — 진단이 아니며, 이 질환이 없는 사진도 약 20장에 1장은 의심으로 나옵니다")
        self.ov_spot_dx.setVisible(bool(found))

    def _spot_click(self, e) -> None:
        """Press and release on one place of the big photo, on a 의심 부위 frame: that one in the pane."""
        pos = e.position().toPoint()
        if e.type() == QEvent.Type.MouseButtonPress:
            self._spot_press = pos
            return
        press, self._spot_press = self._spot_press, None
        if (press is None or not self._spot_groups or not self._spot_marks_on()
                or (pos - press).manhattanLength() > 4):
            return
        sp = self.view2d.mapToScene(pos)
        px = 1.0 / max(self.view2d.zoom, 1e-6)
        hit = self._spot_marks.hit(sp.x(), sp.y(), reach=6.0 * px, px=px)
        if hit is not None:
            self._spot_pane_on_top(True)         # the place chosen: enlarged at the top of the column
            if hit != self._spot_index:
                self._spot_index = hit
                self._spots_show()
                self._ov_apply()

    # -- 질환 샘플 (sample_compare.py, samples.py) ---------------------------------------------------
    @property
    def samples(self) -> SampleLibrary:
        if self._samples is None or self._samples.root.parent != self.settings.library:
            self._samples = SampleLibrary(self.settings.library)
            try:                                 # the program's own samples, the first time
                self._samples.install_builtin()
            except OSError:
                pass
        return self._samples

    def _sample_photo(self, masked: bool = False) -> tuple[np.ndarray, str] | None:
        """The photo on screen as shown (its processing too) and what it is (eye · date · kind) — for the
        질환 샘플 window. ``masked``: black outside the photo's circle (to be kept as a sample: what a camera
        writes there — the patient's name, ID — does not go along)."""
        row = self.current
        rgb = self._display_rgb(row) if row is not None else None
        if rgb is None:
            return None
        if masked:
            circle = self._marks_of(row)[0]
            if circle is None:
                c = imaging.detect_circle(rgb)
                circle = c if c else None
            if circle is not None:
                cx, cy, r = circle
                h, w = rgb.shape[:2]
                yy, xx = np.ogrid[:h, :w]
                rgb = rgb.copy()
                rgb[(xx - cx) ** 2 + (yy - cy) ** 2 > (r * 1.01) ** 2] = 0
        eye = row["laterality"] or ""
        kind = MODALITY_LABELS.get(row["modality"] or "", row["modality"] or "")
        return rgb, " · ".join(t for t in (eye, row["exam_date"] or "", kind) if t)

    def open_samples(self) -> SampleCompareDialog:
        """질환 샘플 → 질환 샘플과 비교 (Ctrl+D): the photo on screen beside sample photos of retinal diseases."""
        dlg = self._sample_dlg
        if dlg is None:
            dlg = self._sample_dlg = SampleCompareDialog(self.samples, self._dialog_parent(),
                                                         take_current=self._sample_photo)
        else:
            dlg.refresh_patient()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def open_disease_explain(self) -> SampleCompareDialog:
        """질환 샘플 → 질환 설명 그림 (Ctrl+Shift+D): the 질환 샘플 window on its 환자 설명 그림 page."""
        dlg = self.open_samples()
        dlg.set_mode("explain")
        return dlg

    def restore_builtin_samples(self) -> None:
        """질환 샘플 → 프로그램 기본 샘플 다시 넣기: the program's samples that were deleted, back."""
        try:
            n = self.samples.restore_builtin()
        except OSError as e:
            QMessageBox.warning(self._dialog_parent(), "질환 샘플", f"넣지 못했습니다: {e}")
            return
        self.lbl_status.setText(f"프로그램 기본 샘플 {n}장을 다시 넣었습니다" if n else "프로그램 기본 샘플이 모두 있습니다")
        if self._sample_dlg is not None:
            self._sample_dlg._fill_diseases()

    def _sync_samples(self) -> None:
        """The 질환 샘플 window, when open, shows the photo on screen now."""
        if self._sample_dlg is not None and self._sample_dlg.isVisible():
            self._sample_dlg.refresh_patient()

    def register_sample(self) -> None:
        """질환 샘플 → 보고 있는 사진을 질환 샘플로 등록: which disease (or a new one), a note; saved as shown,
        black outside the photo's circle, under a name of its own."""
        got = self._sample_photo(masked=True)
        if got is None:
            QMessageBox.information(self._dialog_parent(), "질환 샘플", "사진을 먼저 고르세요.")
            return
        names = self.samples.diseases()
        disease, ok = QInputDialog.getItem(self._dialog_parent(), "보고 있는 사진을 질환 샘플로",
                                           "질환 (새 이름을 적으면 추가됩니다)", names, 0, True)
        if not ok or not disease.strip():
            return
        note, ok = QInputDialog.getText(self._dialog_parent(), "보고 있는 사진을 질환 샘플로",
                                        f"'{disease.strip()}' 샘플의 설명 (비워 두어도 됩니다)\n"
                                        "사진 원 밖(환자 이름 등이 찍히는 곳)은 검게 저장합니다")
        if not ok:
            return
        try:
            path = self.samples.add_rgb(disease.strip(), got[0], note)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self._dialog_parent(), "질환 샘플", f"등록하지 못했습니다: {e}")
            return
        self.lbl_status.setText(f"질환 샘플 '{disease.strip()}'에 등록했습니다 ({path.name}) — 질환 샘플과 비교: Ctrl+D")
        if self._sample_dlg is not None:
            self._sample_dlg._fill_diseases(select=disease.strip())

    # -- compare -------------------------------------------------------------------
    def _set_compare(self, image_id: int) -> None:
        if self.current is not None and image_id == self.current["id"]:
            return
        self.compare = self.db.get_image(image_id)
        self._mark_pair()
        self.lbl_status.setText(keys("두 사진을 골랐습니다 (② = 두 번째) — [Glaucoma] (스테레오 보기 · 경과 비교) · "
                                     "Ctrl+클릭으로 해제"))

    # -- disc pair (디스크 2장 — discpair.py, disc_pair.py) ---------------------------------------
    def _disc_source(self, row, rgb: np.ndarray) -> discpair.DiscSource:
        prof = get_profile(row["profile"])
        circle = ((row["circle_cx"], row["circle_cy"], row["circle_r"]) if row["circle_r"]
                  else imaging.detect_circle(rgb))
        geo = measure.Geometry(*circle, fov_deg=photos.field_of(row),
                               fov_type=row["fov_type"] or prof.fov_type,
                               projection=row["projection"] or prof.projection,
                               viewpoint=prof.viewpoint, radial_c=prof.radial_c)
        eye = row["laterality"] if row["laterality"] in ("OD", "OS") else None
        if row["disc_x"] is not None:
            disc, found = (row["disc_x"], row["disc_y"]), "saved"
            eye = eye or imaging.laterality_from_disc(disc, circle)
        else:
            disc, found = discpair.expected_disc(geo, eye, (rgb.shape[1], rgb.shape[0])), "estimated"
        when = f"{row['exam_date'] or ''} {row['exam_time'] or ''}".strip()
        fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
        caption = "  ·  ".join(x for x in (when or "검사일 미상", row["device"] or prof.name, fov,
                                           MODALITY_LABELS.get(row["modality"] or "", "")) if x)
        return discpair.DiscSource(row["id"], rgb, disc, geo, eye, when, caption, found)

    def _build_disc_pair(self, second_id: int | None = None, first_id: int | None = None, parent=None):
        """``(dialog, "")`` for ``first_id`` (default: the shown photo) and ``second_id`` (default: the ②
        photo, else the other of two photos picked), or ``(None, why not)``."""
        if first_id is None and self.current is None:
            return None, "사진을 고르세요."
        first = self.db.get_image(self.current["id"] if first_id is None else first_id)
        if first is None:
            return None, "사진이 삭제되었습니다. 다시 선택하세요."
        if second_id is None or second_id == first["id"]:
            second_id = self.compare["id"] if self.compare is not None else self._other_pick(first, same_eye=False)
        second = self.db.get_image(second_id) if second_id is not None else None
        if second is None or second["id"] == first["id"]:
            return None, self.NEED_TWO
        if first["patient_ref"] is None or second["patient_ref"] is None:
            return None, "미분류 사진은 쓸 수 없습니다.\n먼저 사진 정보 수정 · 환자 지정으로 환자를 지정하세요."
        if first["patient_ref"] != second["patient_ref"]:
            return None, "서로 다른 환자의 사진입니다."
        for row in (first, second):
            if row["modality"] in ("anterior", "disc", "glaucoma"):
                return None, f"{MODALITY_LABELS[row['modality']]} 사진에서는 시신경 유두를 자를 수 없습니다."
        sources = []
        for row in (first, second):
            rgb = self._load(row)
            if rgb is None:
                return None, f"영상을 열 수 없습니다: {Path(row['original_path'] or row['file_path']).name}"
            sources.append(self._disc_source(row, rgb))
        p = self.db.get_patient(first["patient_ref"])
        dates = [r["exam_date"] for r in (first, second) if r["exam_date"]]
        on = min(dates) if dates else None
        age = age_on(p["birth_date"], on)
        bits = [p["name"] or "(이름 없음)", f"ID {p['patient_id']}"]
        if p["birth_date"]:
            bits.append(p["birth_date"] + (f" ({age}세)" if age is not None else ""))
        if p["sex"]:
            bits.append(SEX_LABEL.get(p["sex"], p["sex"]))
        stem = "_".join(x for x in (p["patient_id"], p["name"] or "", "디스크", on or "") if x)
        dlg = DiscPairDialog(sources, patient_line="  ·  ".join(bits),
                             footer=f"{APP_TITLE}  ·  작성 {date.today().isoformat()}",
                             file_stem=safe_component(stem, "디스크"), save_record=self._save_disc_pair,
                             adjust=self._adjusted, parent=parent or self)
        dlg.discPicked.connect(self._set_disc)
        return dlg, ""

    def _disc_pair(self, second_id: int | None = None, first_id: int | None = None, parent=None) -> None:
        """청구용 한 장 (디스크 2장): opened from 녹내장 분석 → 스테레오 보기 → 보험 청구용."""
        dlg, why = self._build_disc_pair(second_id, first_id, parent)
        if dlg is None:
            QMessageBox.information(parent or self, "청구용 한 장 (디스크 2장)", why)
            return
        dlg.exec()

    NEED_TWO = "같은 눈의 사진 두 장을 고르세요."

    def _other_pick(self, first, same_eye: bool = True) -> int | None:
        """Two photos picked by plain clicks (as for 몽타주) or shown by Simple, ``first`` one of them:
        the other — its pair for 스테레오 보기 · 경과 비교, without a Ctrl+click (②). Only a photo of the
        same patient that can be analysed; ``same_eye``: and of the same eye (Simple's own OD | OS is
        no pair)."""
        ids = self._picked_ids()
        if first is None or len(ids) != 2 or first["id"] not in ids:
            return None
        other = self.db.get_image(ids[0] if ids[1] == first["id"] else ids[1])
        if (other is None or other["patient_ref"] is None or other["patient_ref"] != first["patient_ref"]
                or other["modality"] in ("anterior", "disc", "glaucoma")):
            return None
        if same_eye and (self._glaucoma_eye(first) is None or self._glaucoma_eye(first) != self._glaucoma_eye(other)):
            return None
        return other["id"]

    def _save_disc_pair(self, rgb: np.ndarray, sources) -> int:
        """Store the sheet as a new photo of the patient (modality ``disc``)."""
        rows = [self.db.get_image(s.image_id) for s in sources]
        eyes = [s.eye for s in sources]
        lat = "OU" if set(eyes) == {"OD", "OS"} else (eyes[0] if eyes[0] and eyes[0] == eyes[1] else None)
        note = "디스크 2장 (" + " · ".join(e or "?" for e in eyes) + ")"
        new_id = self.service.importer.add_derived(
            rows[0], rgb, note, suffix="디스크2장", derived_from=[r["id"] for r in rows],
            laterality=lat, modality="disc", fov_deg=None, fov_type=None, projection=None,
            circle_cx=None, circle_cy=None, circle_r=None)
        self.refresh_patients()
        self._fill_dates()
        self._fill_thumbs(select_id=self.current["id"] if self.current else None)
        self.lbl_status.setText("디스크 2장을 이 환자 기록에 저장했습니다")
        return new_id

    # -- glaucoma (녹내장 분석 — glaucoma.py, glaucoma_dialog.py) --------------------------------
    @staticmethod
    def _analysis_source_version(row):
        return tuple(sorted(dict(row).items()))

    @staticmethod
    def _glaucoma_eye(row) -> str | None:
        if row["laterality"] in ("OD", "OS"):
            return row["laterality"]
        if row["disc_x"] is not None and row["circle_r"]:
            return imaging.laterality_from_disc((row["disc_x"], row["disc_y"]),
                                                 (row["circle_cx"], row["circle_cy"], row["circle_r"]))
        return None

    def _glaucoma_photo(self, row, rgb: np.ndarray) -> Photo:
        src = self._disc_source(row, rgb)
        fovea = (row["fovea_x"], row["fovea_y"]) if row["fovea_x"] is not None else None
        return Photo(row["id"], rgb, self._glaucoma_eye(row), src.disc,
                     discpair.disc_diameter_px(src.geometry, src.disc, (rgb.shape[1], rgb.shape[0])),
                     fovea, src.found == "saved", src.when, src.caption,
                     scale_known=bool(src.geometry is not None and src.geometry.r > 0 and src.geometry.fov_deg),
                     geometry=src.geometry, meta=_row_meta(row))

    def _glaucoma_series(self, first, eye: str | None, also=()) -> list:
        """시간별 비교: the photos of ``first``'s patient that show the optic disc of the same eye
        (``timeline.Shot`` — read only when shown). Photos made by the viewer and photos whose disc
        was not found are left out; explicit choices may lack a disc, but must have the same eye."""
        from .. import timeline

        if eye not in ("OD", "OS"):
            return []
        rows = self.db.images_for_patient(first["patient_ref"]) if first["patient_ref"] is not None else [first]
        shots = []
        for row in rows:
            must = row["id"] == first["id"] or row["id"] in also
            if row["modality"] in ("anterior", "disc", "glaucoma", "montage"):
                continue
            row_eye = self._glaucoma_eye(row)
            if row_eye != eye or (not must and row["disc_x"] is None):
                continue
            prof = get_profile(row["profile"])
            fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
            caption = " · ".join(x for x in (fov, MODALITY_LABELS.get(row["modality"] or "", ""),
                                             row["device"] or prof.name) if x)
            when = f"{row['exam_date'] or ''} {row['exam_time'] or ''}".strip()
            shots.append(timeline.Shot(row["id"], when, row_eye, caption,
                                       lambda row=row: self._glaucoma_shot(row),
                                       source_version=self._analysis_source_version(row)))
        return shots

    def _fellow_row(self, first, eye: str | None):
        """The photo of the patient's other eye that OD · OS 비교 shows next to ``first``: one with its disc
        found (not a picture made by the viewer), of the same day if there is one, else the nearest."""
        from .. import fellow

        if first["patient_ref"] is None or eye not in ("OD", "OS"):
            return None
        return fellow.pick(self.db.images_for_patient(first["patient_ref"]), eye, first["exam_date"] or "",
                           eye_of=self._glaucoma_eye,
                           usable=lambda r: (r["disc_x"] is not None and r["id"] != first["id"]
                                             and r["modality"] not in ("anterior", "disc", "glaucoma", "montage")))

    def _glaucoma_shot(self, row) -> Photo | None:
        """Read one photo of the timeline (not into the cache of the photos on screen)."""
        rgb = self._cache.get(row["id"])
        if rgb is None:
            path = self._image_path(row)
            try:
                rgb = imaging.load_rgb(path) if path is not None else None
            except Exception:
                rgb = None
        return self._glaucoma_photo(row, rgb) if rgb is not None else None

    def _build_glaucoma(self, second_id: int | None = None, start: str | None = None,
                        first_id: int | None = None):
        """``(dialog, "")`` for the shown photo (or ``first_id``) — with ``second_id`` (default: the ②
        photo, else the other of two photos of one eye picked by plain clicks) as its pair for stereo
        and progression, and the photos of the same eye for 시간별 비교 (``start="timeline"``: opened
        there; ``start="stereo"``: 스테레오 보기, which needs the two) — or ``(None, why not)``. From Detail
        (0.13.55), with no pair asked for, it opens on 디스크 C/D · 3D of the photo looked at, whatever else
        is picked."""
        if first_id is None and self.current is None:
            return None, "사진을 고르세요."
        if start is None and second_id is None and self._tab() == "all":
            start = "disc"
        first = self.db.get_image(self.current["id"] if first_id is None else first_id)
        if first is None:
            return None, "사진이 삭제되었습니다. 다시 선택하세요."
        if second_id is None or second_id == first["id"]:
            second_id = (self.compare["id"] if self.compare is not None
                         else self._other_pick(first, same_eye=start != "stereo"))
        second = self.db.get_image(second_id) if second_id is not None else None
        rows = [first] + ([second] if second is not None and second["id"] != first["id"] else [])
        if start == "stereo" and len(rows) < 2:
            return None, self.NEED_TWO
        if len(rows) == 2 and first["patient_ref"] is None:
            return None, "여러 사진을 비교하려면 먼저 환자를 지정하세요."
        if len(rows) == 2 and first["patient_ref"] != second["patient_ref"]:
            return None, "서로 다른 환자의 사진입니다."
        photos = []
        for row in rows:
            if row["modality"] in ("anterior", "disc", "glaucoma"):
                return None, f"{MODALITY_LABELS[row['modality']]} 사진은 분석할 수 없습니다."
            rgb = self._load(row)
            if rgb is None:
                return None, f"영상을 열 수 없습니다: {Path(row['original_path'] or row['file_path']).name}"
            photos.append(self._glaucoma_photo(row, rgb))
        p = self.db.get_patient(first["patient_ref"]) if first["patient_ref"] else None
        bits = [p["name"] or "(이름 없음)", f"ID {p['patient_id']}"] if p is not None else ["미분류"]
        bits += [ph.caption for ph in photos]
        stem = "_".join(x for x in (p["patient_id"] if p is not None else "", "녹내장", first["exam_date"] or "") if x)
        prefer = self._multi_picks() if self._own_picks() else ()       # photos picked by hand: those first
        series = self._glaucoma_series(first, photos[0].eye, [r["id"] for r in rows[1:]])
        source_versions = {shot.image_id: shot.source_version for shot in series}
        source_versions.update({row["id"]: self._analysis_source_version(row) for row in rows})

        def save_record(rgb, note, eye, ids):
            return self._save_glaucoma(rgb, note, eye, ids, expected_patient=first["patient_ref"],
                                       expected_sources=source_versions)

        other = self._fellow_row(first, photos[0].eye)                # OD · OS 비교: the other eye's disc photo
        dlg = GlaucomaDialog(photos[0], photos[1] if len(photos) == 2 else None, title_line="  ·  ".join(bits),
                             fellow=(lambda: self._glaucoma_shot(other)) if other is not None else None,
                             file_stem=safe_component(stem, "녹내장"), save_record=save_record, parent=self,
                             series=series,
                             prefer=prefer, start=start, method=self.settings.disc3d_method,
                             stereo_method=self.settings.disc3d_stereo_method,
                             sheet=(lambda parent: self._disc_pair(rows[1]["id"], rows[0]["id"], parent))
                             if len(rows) == 2 else None)
        return dlg, ""

    def open_glaucoma(self, second_id: int | None = None, start: str | None = None,
                      first_id: int | None = None) -> None:
        dlg, why = self._build_glaucoma(second_id, start, first_id)
        if dlg is None:
            QMessageBox.information(self, "스테레오 보기" if start == "stereo" else "녹내장 분석", why)
            return
        dlg.exec()

    # -- 환자 설명 · 경과: 시야 시뮬레이션 · 변화 지도 · 환자용 한 장 요약 (ui/patient_views.py) --------------
    def _patient_bits(self, row) -> tuple[str, str]:
        """``("홍길동 · ID 1234", "1234")`` of a photo's patient ("미분류" · "" without one)."""
        p = self.db.get_patient(row["patient_ref"]) if row["patient_ref"] else None
        if p is None:
            return "미분류", ""
        return f"{p['name'] or '(이름 없음)'} · ID {p['patient_id']}", p["patient_id"] or ""

    def _read_photo(self, row) -> np.ndarray | None:
        """A photo's picture without putting it into the cache of the photos on screen."""
        rgb = self._cache.get(row["id"])
        if rgb is None:
            path = self._image_path(row)
            try:
                rgb = imaging.load_rgb(path) if path is not None else None
            except Exception:
                rgb = None
        return rgb

    def _sight_parts(self, row, rgb):
        """``(pins, camera, where the patient looks, how that was found)`` of a photo, for 시야 시뮬레이션."""
        from .. import fieldsim

        have = self._pins_of(row)
        _circle, disc, fovea = self._marks_of(row)
        cam = self._photo_camera(row)
        centre, how = fieldsim.centre_of(cam, fovea=fovea, disc=disc, laterality=row["laterality"],
                                         size=(rgb.shape[1], rgb.shape[0]))
        return have, cam, centre, how

    def _build_sight(self):
        """``(dialog, "")`` — 이 환자의 시야 시뮬레이션 of the photo on screen and its 병변 핀 — or ``(None, why not)``."""
        from .. import fieldsim
        from .patient_views import SightDialog

        row = self.current
        if row is None:
            return None, "사진을 고르세요."
        rgb = self._load(row)
        if rgb is None:
            return None, "영상을 열 수 없습니다."
        have, cam, centre, how = self._sight_parts(row, rgb)
        if not have:
            return None, fieldsim.NO_PINS
        who, pid = self._patient_bits(row)
        title = "  ·  ".join(x for x in (who, row["laterality"] or "", row["exam_date"] or "") if x)
        stem = safe_component("_".join(x for x in (pid, row["laterality"] or "", row["exam_date"] or "") if x), "시야")
        return SightDialog(rgb, have, cam, centre, how, title_line=title, file_stem=stem, parent=self), ""

    # -- 진료실 설명 모드 · 환자 모니터 (explain_mode.py) ------------------------------------------------
    def _explain_caption(self, row) -> str:
        """Which eye, the day, the kind of photo — never the name (the patient's screen)."""
        eye = {"OD": "오른쪽 눈", "OS": "왼쪽 눈"}.get(row["laterality"] or "", "")
        return "  ·  ".join(x for x in (eye, row["exam_date"] or "", MODALITY_LABELS.get(row["modality"] or "", "")) if x)

    def open_explain_mode(self, scene: str | None = None):
        """진료실 설명 모드: the photo on screen, scene by scene on the whole screen (None: no photo).
        ``scene`` — ``"photo"`` · ``"wide"`` … — is the scene it opens at (영상 처리 툴바의 병변 표시 · 광각 비교);
        None when the photo has no such scene (광각 비교 of a photo that is not wide-field)."""
        from .explain_mode import DiseaseScene, ExplainWindow, PhotoScene, Scene

        if self._explain is not None:
            self._explain.raise_()
            self._explain.activateWindow()
            if scene in self._explain.keys():
                self._explain.go(self._explain.keys().index(scene))
            return self._explain
        row = self.current
        if row is None:
            self.lbl_status.setText("설명할 사진을 먼저 고르세요")
            return None
        rgb = self._load(row)
        if rgb is None:
            self.lbl_status.setText("영상을 열 수 없습니다")
            return None
        marks = self._pin_texts(row)
        scenes = [Scene("photo", "사진 · 표시한 곳", PhotoScene(rgb, marks, self._explain_caption(row)))]
        wide = self._wide_scene(row, rgb)
        if wide is not None:
            scenes.append(Scene("wide", "초광각 vs 일반", wide, wide.play, wide.stop))
        elif scene == "wide":
            self.lbl_status.setText("광각 비교 — 초광각으로 찍은 사진에서만 볼 수 있습니다 (이 사진은 일반 화각)")
            return None
        compare = self._compare_scene(row, rgb)
        if compare is not None:
            scenes.append(Scene("compare", "예전 사진과 비교", compare, compare.ready))
        start = None
        if self._sample_dlg is not None:
            start = getattr(getattr(self._sample_dlg, "explain", None), "disease", None)
            start = getattr(start, "name", None)
        scenes.append(Scene("disease", "질환 설명", DiseaseScene(start)))
        sight, _why = self._build_sight()
        if sight is not None:
            sight.setWindowFlags(Qt.WindowType.Widget)
            for b in sight.findChildren(QPushButton):
                if b.text() in ("닫기", "그림 저장…", "클립보드로 복사"):     # (a screen to look at)
                    b.hide()
            scenes.append(Scene("sight", "환자가 보는 모습", sight))
        self._explain_from = self._tab()
        win = ExplainWindow(scenes)
        win.closed.connect(self._explain_closed)
        self._explain = win
        win.show_on(self.screen() or QApplication.primaryScreen())
        if scene in win.keys():
            win.go(win.keys().index(scene))
        self.lbl_status.setText("진료실 설명 모드 — ← → 넘기기 · Esc 끝내기")
        return win

    def _earlier_photo(self, row):
        """The same eye's last photo taken on an earlier day (None: none, or not a photo to compare)."""
        if row["patient_ref"] is None or row["modality"] in ("anterior", "disc", "glaucoma", "montage"):
            return None
        eye = self._glaucoma_eye(row)
        if eye not in ("OD", "OS"):
            return None
        day = row["exam_date"] or ""
        earlier = [r for r in self.db.images_for_patient(row["patient_ref"])
                   if r["id"] != row["id"] and r["modality"] not in ("anterior", "disc", "glaucoma", "montage")
                   and self._glaucoma_eye(r) == eye and (r["exam_date"] or "") < day and r["exam_date"]]
        return max(earlier, key=lambda r: (r["exam_date"], r["exam_time"] or "", r["id"])) if earlier else None

    def _compare_scene(self, row, rgb):
        """설명 모드 — 예전 사진과 비교 (changemap.py), when the eye has a photo of an earlier day; else None."""
        from .. import changemap as CM
        from .explain_mode import CompareScene

        old_row = self._earlier_photo(row)
        if old_row is None:
            return None

        def prepare():
            old = self._read_photo(old_row)
            if old is None:
                raise OSError("예전 사진을 열 수 없습니다")
            oc, od, of = self._marks_of(old_row)
            nc, nd, nf = self._marks_of(row)
            fit = CM.register(old, rgb, old_circle=oc, new_circle=nc, old_marks=(od, of), new_marks=(nd, nf))
            warped, there = CM.applied(old, fit, rgb.shape)
            darker, brighter = CM.difference(rgb, warped, there)
            return warped, rgb, darker, brighter, fit.how

        return CompareScene(prepare, f"{old_row['exam_date']} (예전)", f"{row['exam_date'] or ''} (지금)")

    def _wide_field(self, row):
        """``(camera, the 45° outline in the photo's pixels, the photo's circle)`` of a wide-field photo
        (fieldcompare.py); None for any other, or when the field cannot be placed."""
        from .. import fieldcompare as FC

        cam = self._photo_camera(row)
        if not FC.worth_showing(cam) or photos.piece_deg(row) is not None:   # (a piece of an Optos photo:
            return None                                                     #  the 45° field is not in it)
        circle, disc, fovea = self._marks_of(row)
        centre = FC.aim(cam, disc=disc, fovea=fovea)
        pts = FC.outline(cam, centre) if centre is not None else None
        return None if pts is None else (cam, pts, circle)

    def _wide_scene(self, row, rgb):
        """설명 모드 ② — 초광각 vs 일반 카메라 (fieldcompare.py), for a wide-field photo only; else None."""
        from .. import fieldcompare as FC
        from .explain_mode import WideScene

        field = self._wide_field(row)
        if field is None:
            return None
        cam, pts, circle = field
        prof = get_profile(row["profile"])
        name = row["device"] or prof.name
        label = f"이 장비{(' — ' + name) if name else ''} (약 {FC.internal_fov(cam):.0f}°)"
        return WideScene(rgb, FC.picture(rgb, pts), FC.sentence(cam), label, pts=pts, circle=circle)

    def toggle_wide_compare(self, on: bool | None = None) -> bool:
        """광각 비교 (0.13.43: on the photo being looked at, no other window): the field of an ordinary 45°
        camera alone, then it opens out to all this camera took; the 45° line stays until the button is
        pressed again, another photo is shown or the page changes. Simple · Multi: on the selected photo's
        cell; else on the big 2D photo. False when it is not shown (off, or not a wide-field photo)."""
        from .. import fieldcompare as FC
        from .field_overlay import FieldOverlay

        if on is None:
            on = self._field_fx is None
        self._end_field_fx()
        if not on:
            return False
        row = self.current
        field = self._wide_field(row) if row is not None else None
        if field is None:
            self.lbl_status.setText("설명할 사진을 먼저 고르세요" if row is None else
                                    "광각 비교 — 초광각으로 찍은 사진에서만 볼 수 있습니다 (이 사진은 일반 화각)")
            return False
        cam, pts, circle = field
        view = None
        if self._tab() == "multi":
            view = next((c.view for c in self.multi.cells if c.image_id == row["id"] and c.isVisible()), None)
        if view is None:
            if self._tab() not in ("2d", "all"):
                self._go("2d")
            view = self.view2d
        if not view.has_image():
            return False
        full = self._load(row)
        k = view._pix.pixmap().width() / float(full.shape[1] if full is not None else (row["width"] or 1))
        fx = FieldOverlay(view, pts * k, None if circle is None else tuple(float(v) * k for v in circle))
        self._field_fx = (fx, row["id"])
        self.acts["wide_compare"].setChecked(True)
        fx.play()
        self.lbl_status.setText(f"광각 비교 — {FC.sentence(cam)} (다시 누르면 끝)")
        return True

    def _end_field_fx(self) -> None:
        """광각 비교 off the photo (another photo, another page, the button again)."""
        fx, self._field_fx = self._field_fx, None
        if fx is not None:
            fx[0].remove()
        act = self.acts.get("wide_compare")
        if act is not None and act.isChecked():
            act.setChecked(False)

    def _explain_closed(self) -> None:
        win, self._explain = self._explain, None
        if win is not None:
            win.deleteLater()
        if self._closing:
            return
        if self._explain_from and self._explain_from != self._tab():
            self._go(self._explain_from)
        self.lbl_status.setText("설명 모드를 마쳤습니다")

    def open_waiting_room(self, show: bool = True):
        """보기 → 대기실 화면: the slides (waiting_room.py) on the second monitor if there is one, else here."""
        from .explain_mode import other_screen
        from .waiting_room import WaitingRoom

        if getattr(self, "_waiting", None) is not None:
            self._waiting.raise_()
            return self._waiting
        win = WaitingRoom(self.settings.clinic_name.strip())
        win.closed.connect(lambda: setattr(self, "_waiting", None))
        self._waiting = win
        if show:
            win.start(other_screen(self) or self.screen())
            self.lbl_status.setText("대기실 화면을 켰습니다 — 그 화면에서 Esc 또는 두 번 클릭으로 끕니다")
        return win

    def open_sight(self) -> None:
        dlg, why = self._build_sight()
        if dlg is None:
            QMessageBox.information(self, "시야 시뮬레이션", why)
            return
        dlg.exec()

    def _build_change_map(self, image_id: int | None = None):
        """``(dialog, "")`` — 변화 지도 of the photo on screen (or ``image_id``) with the photos of the same eye
        taken on other days — or ``(None, why not)``."""
        from .patient_views import ChangeDialog, Shot

        if image_id is None and self.current is None:
            return None, "사진을 고르세요."
        first = self.db.get_image(self.current["id"] if image_id is None else image_id)
        if first is None:
            return None, "사진이 삭제되었습니다. 다시 선택하세요."
        skip = ("anterior", "disc", "glaucoma", "montage")
        if first["modality"] in skip:
            return None, f"{MODALITY_LABELS[first['modality']]} 사진은 비교할 수 없습니다."
        if first["patient_ref"] is None:
            return None, "예전 사진과 비교하려면 먼저 환자를 지정하세요."
        eye = self._glaucoma_eye(first)
        if eye not in ("OD", "OS"):
            return None, "어느 눈(OD · OS)인지 모르는 사진입니다 — 사진 정보 수정에서 눈을 정하세요."

        def shot(row) -> Shot:
            circle, disc, fovea = self._marks_of(row)
            fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
            caption = " · ".join(x for x in (fov, MODALITY_LABELS.get(row["modality"] or "", "")) if x)
            when = f"{row['exam_date'] or ''} {row['exam_time'] or ''}".strip()
            return Shot(row["id"], when, caption, lambda row=row: self._read_photo(row), circle, disc, fovea)

        others = [r for r in self.db.images_for_patient(first["patient_ref"])
                  if r["id"] != first["id"] and r["modality"] not in skip and self._glaucoma_eye(r) == eye
                  and (r["exam_date"] or "") != (first["exam_date"] or "")]
        if not others:
            return None, f"이 환자의 {eye} 사진 중 다른 날짜에 찍은 것이 없습니다."
        mine = shot(first)
        shots = sorted((shot(r) for r in others), key=lambda s: (s.when, s.image_id), reverse=True)
        start = next((i for i, s in enumerate(shots) if s.when < mine.when), 0)      # the last one before it
        who, pid = self._patient_bits(first)
        stem = safe_component("_".join(x for x in (pid, eye, first["exam_date"] or "") if x), "변화")
        return ChangeDialog(mine, shots, start=start, title_line=f"{who}  ·  {eye}", file_stem=stem, parent=self), ""

    def open_change_map(self, image_id: int | None = None) -> None:
        dlg, why = self._build_change_map(image_id)
        if dlg is None:
            QMessageBox.information(self, "변화 지도", why)
            return
        dlg.exec()

    def clinic(self) -> tuple:
        """설정 → 일반 → 병원: (name, phone · address, logo RGB or None) for what is printed for patients."""
        s = self.settings
        logo = None
        if s.clinic_logo and os.path.isfile(s.clinic_logo):
            try:
                logo = imaging.downscale(imaging.load_rgb(s.clinic_logo), 600)
            except Exception:
                logo = None
        return (s.clinic_name.strip(), s.clinic_info.strip(), logo)

    def _build_handout(self, image_id: int | None = None):
        """``(dialog, "")`` — 환자용 한 장 요약 of the photo on screen (or ``image_id``): with the other eye's
        photo of the same day and, where the photo has 병변 핀, where they lie in what the patient sees — or
        ``(None, why not)``."""
        from .. import fieldsim, handout
        from .. import glaucoma as G
        from .patient_views import HandoutDialog, pinned_photo

        if image_id is None and self.current is None:
            return None, "사진을 고르세요."
        row = self.db.get_image(self.current["id"] if image_id is None else image_id)
        if row is None:
            return None, "사진이 삭제되었습니다. 다시 선택하세요."
        rgb = self._read_photo(row)
        if rgb is None:
            return None, "영상을 열 수 없습니다."

        def caption(r) -> str:
            kind = MODALITY_LABELS.get(r["modality"] or "", "")
            return " · ".join(x for x in (r["laterality"] or "", r["exam_date"] or "", kind) if x)

        sight = None
        have, cam, centre, _how = self._sight_parts(row, rgb)
        shown = imaging.downscale(rgb, 1400)
        if have:
            found = fieldsim.spots(have, cam, centre, width=rgb.shape[1])
            if found:
                sight = (fieldsim.simulate(G.sample_scene(600), found), fieldsim.describe(found))
            shown = pinned_photo(rgb, have, centre, shown.shape[0])
        photos = [(shown, caption(row))]
        other = self._fellow_row(row, self._glaucoma_eye(row))
        if other is not None and (other["exam_date"] or "") == (row["exam_date"] or ""):
            other_rgb = self._read_photo(other)
            if other_rgb is not None:
                photos.append((imaging.downscale(other_rgb, 1400), caption(other)))
        who, pid = self._patient_bits(row)
        stem = safe_component(handout.file_stem(pid, row["exam_date"]), "설명자료")
        # 0.13.22: the line on the camera, and the marked places in words (numbered as on the photo)
        prof = get_profile(row["profile"])
        device = handout.device_sentence(row["device"] or prof.name, photo_field(row),
                                         row["fov_type"] or prof.fov_type)
        eye = {"OD": "오른쪽 눈", "OS": "왼쪽 눈"}.get(self._glaucoma_eye(row) or "", "")
        marks = []
        for n, pin in enumerate(have, 1):
            said = self._pin_where(row, pin)
            text = said.short + (f" — {pin.note}" if pin.note else "")
            marks.append((n, f"{eye} — {text}" if eye else text))
        dlg = HandoutDialog(who, f"검사일 {row['exam_date'] or '-'}", photos, sight=sight, file_stem=stem, clinic=self.clinic(),
                            device=device, marks=marks, parent=self)
        return dlg, ""

    def open_handout(self, image_id: int | None = None) -> None:
        dlg, why = self._build_handout(image_id)
        if dlg is None:
            QMessageBox.information(self, "환자용 한 장 요약", why)
            return
        dlg.exec()

    def _stereo_ids(self, second_id: int | None = None) -> tuple[int | None, int | None]:
        """``(first, second)`` for 스테레오 보기: ``second_id`` or the ② photo with the shown one — else
        the two photos picked, also where none of them is the one looked at (16장 보기)."""
        if second_id is None and self.compare is None:
            ids = self._picked_ids()
            if len(ids) == 2 and (self.current is None or self.current["id"] not in ids):
                return ids[0], ids[1]
        return None, second_id

    def open_stereo(self, second_id: int | None = None) -> None:
        """[Glaucoma] ▾ 스테레오 보기: 녹내장 분석 on its 스테레오 보기 tab with the two photos picked (plain
        clicks, as for 몽타주) — the 청구용 한 장 (전의 디스크 2장) is in that tab."""
        first_id, second_id = self._stereo_ids(second_id)
        self.open_glaucoma(second_id, "stereo", first_id)

    def _save_glaucoma(self, rgb: np.ndarray, note: str, eye: str | None, image_ids,
                       *, expected_patient=..., expected_sources=None) -> int:
        """Store an analysis picture as a new photo of the patient (modality ``glaucoma``)."""
        rows = [self.db.get_image(i) for i in image_ids]
        if not rows or any(row is None for row in rows):
            raise ValueError("원본 사진이 없거나 삭제되었습니다. 분석을 다시 여세요.")
        refs = {row["patient_ref"] for row in rows}
        if len(refs) != 1 or (expected_patient is not ... and refs != {expected_patient}):
            raise ValueError("사진의 환자 소속이 바뀌었습니다. 분석을 다시 여세요.")
        if expected_sources is not None and any(
                self._analysis_source_version(row) != expected_sources.get(row["id"]) for row in rows):
            raise ValueError("원본 사진 정보가 바뀌었습니다. 분석을 다시 여세요.")
        if len(rows) > 1:
            eyes = {self._glaucoma_eye(row) for row in rows}
            if None in refs or eye not in ("OD", "OS") or eyes != {eye}:
                raise ValueError("같은 눈(OD 또는 OS)이 확인된 사진만 함께 저장할 수 있습니다.")
        new_id = self.service.importer.add_derived(
            rows[0], rgb, note, suffix="녹내장", derived_from=[r["id"] for r in rows],
            laterality=eye if eye in ("OD", "OS") else None, modality="glaucoma",
            fov_deg=None, fov_type=None, projection=None, circle_cx=None, circle_cy=None, circle_r=None,
            disc_x=None, disc_y=None, fovea_x=None, fovea_y=None)
        self.refresh_patients()
        self._fill_dates()
        self._fill_thumbs(select_id=self.current["id"] if self.current else None)
        self.lbl_status.setText("녹내장 분석 화면을 이 환자 기록에 저장했습니다")
        return new_id

    # -- montage (몽타주 — montage.py, montage_dialog.py) ----------------------------------------
    @staticmethod
    def _montage_definition(row) -> dict | None:
        """The arrangement of a montage made here (None for photos and for a device's montage)."""
        if row["modality"] != "montage":
            return None
        try:
            d = json.loads(row["meta_json"] or "{}").get("montage")
        except (ValueError, AttributeError):
            return None
        return d if isinstance(d, dict) and d.get("shots") else None

    def _montage_source(self, row, rgb: np.ndarray) -> MontageSource:
        prof = get_profile(row["profile"])
        circle = ((row["circle_cx"], row["circle_cy"], row["circle_r"]) if row["circle_r"]
                  else imaging.detect_circle(rgb))
        label = row["exam_time"] or row["exam_date"] or Path(row["original_path"] or row["file_path"]).stem
        if row["exam_date"] and row["exam_time"]:
            label = f"{row['exam_date'][5:]} {row['exam_time'][:8]}"
        return MontageSource(
            row["id"], rgb, imaging.fundus_alpha(rgb, circle), circle,
            fov_deg=photos.field_of(row), fov_type=row["fov_type"] or prof.fov_type,
            projection=row["projection"] or prof.projection, viewpoint=prof.viewpoint, radial_c=prof.radial_c,
            label=label, disc=(row["disc_x"], row["disc_y"]) if row["disc_x"] is not None else None,
            laterality=row["laterality"] if row["laterality"] in ("OD", "OS") else None)

    def _montage_sources(self, ids: list[int]):
        """``(sources, "")`` for the photos ``ids``, or ``(None, why not)``."""
        if len(ids) < 2:
            return None, ("사진을 두 장 이상 고르세요.\n\n[Simple]의 사진 목록이나 [Multi](16장)에서 같은 눈의 사진을 "
                          "차례로 클릭해 번호를 붙인 뒤 [Montage]를 누르세요.")
        rows = [self.db.get_image(i) for i in ids]
        if any(r is None for r in rows):
            return None, "몽타주에 쓰인 사진 가운데 목록에서 지워진 것이 있습니다."
        if len({r["patient_ref"] for r in rows}) > 1:
            return None, "서로 다른 환자의 사진입니다."
        for r in rows:
            if r["modality"] in ("anterior", "disc", "glaucoma"):
                return None, f"{MODALITY_LABELS[r['modality']]} 사진은 몽타주에 쓸 수 없습니다."
        sources = []
        for r in rows:
            rgb = self._load(r)
            if rgb is None:
                return None, f"영상을 열 수 없습니다: {Path(r['original_path'] or r['file_path']).name}"
            sources.append(self._montage_source(r, rgb))
        return sources, ""

    def _montage_stem(self, row) -> str:
        p = self.db.get_patient(row["patient_ref"]) if row["patient_ref"] is not None else None
        bits = [p["patient_id"], p["name"] or ""] if p is not None else []
        bits += ["몽타주", row["laterality"] or "", row["exam_date"] or ""]
        return safe_component("_".join(x for x in bits if x), "몽타주")

    def open_montage(self, ids: list[int] | None = None, definition: dict | None = None) -> None:
        """몽타주 편집기 for the photos picked for Multi (or ``ids``; ``definition`` = a saved arrangement)."""
        if ids is None:
            ids = self._multi_picks()
        sources, why = self._montage_sources(ids)
        if sources is None:
            QMessageBox.information(self, "몽타주", why)
            return
        if not confirm_sources(self, sources):
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            dlg = MontageDialog(sources, file_stem=self._montage_stem(self.db.get_image(ids[0])),
                                save_record=self._save_montage, definition=definition,
                                fast=bool(getattr(self.settings, "montage_fast", False)),
                                on_fast=self._set_montage_fast,
                                relief3d=self.settings.relief3d, surface3d=self.settings.surface3d, parent=self)
        finally:
            QApplication.restoreOverrideCursor()
        self._montage_dlg = dlg
        try:
            dlg.exec()
        finally:
            self._montage_dlg = None
            dlg.deleteLater()

    def _set_montage_fast(self, on: bool) -> None:
        """몽타주 창의 '빠르게 저장' — remembered for the next montage."""
        self.settings.montage_fast = bool(on)
        self.settings.save()

    def edit_montage(self, image_id: int) -> None:
        row = self.db.get_image(image_id)
        d = self._montage_definition(row) if row is not None else None
        if d is None:
            return
        self.open_montage([s.get("image_id") for s in d["shots"]], definition=d)

    def _save_montage(self, res) -> int:
        """Store a montage (``montage_dialog.MontageResult``) as a new photo of the patient: modality
        몽타주, its eye geometry (equidistant, internal field of view) for the 3D view and measurements,
        and the arrangement for 다시 편집."""
        ids = [i for i in res.image_ids if i is not None]
        rows = [self.db.get_image(i) for i in ids]
        ref_id = res.definition["shots"][res.definition.get("ref", 0)].get("image_id")
        base = next((r for r in rows if r["id"] == ref_id), rows[0])
        meta = json.loads(base["meta_json"] or "{}")
        meta.update(derived_from=ids, montage=res.definition)
        cx, cy, r = res.geom.circle()
        new_id = self.service.importer.add_derived(
            base, res.rgb, f"몽타주 {len(ids)}장 ({mt_span_text(res.span)})", suffix="몽타주", derived_from=ids,
            laterality=res.laterality or base["laterality"], modality="montage", fov_deg=res.fov_deg,
            fov_type="internal", projection="equidistant", circle_cx=cx, circle_cy=cy, circle_r=r,
            disc_x=res.disc[0] if res.disc else None, disc_y=res.disc[1] if res.disc else None, meta_json=meta)
        self.refresh_patients()
        self._fill_dates()
        self._fill_thumbs(select_id=self.current["id"] if self.current else None)
        self.lbl_status.setText(f"몽타주({len(ids)}장)를 이 환자 기록에 저장했습니다 — 썸네일을 더블클릭하면 2D, "
                                "3D 안구 탭에서 안구 위에 볼 수 있습니다")
        return new_id

    # -- edit / misc -------------------------------------------------------------------
    def _edit_image(self, ids: list[int] | None = None) -> None:
        """사진 정보 수정 · 환자 지정 for the photo on screen; ``ids`` (0.13.89, 어느 사진에?): the other photos among
        them get the fields changed in the window, and only those (their own eye · exam date stay)."""
        if self.current is None:
            return
        iid = self.current["id"]
        others = [i for i in dict.fromkeys(ids or ()) if i != iid and self.db.get_image(i) is not None]
        dlg = ImageDialog(self.db, self.current, self, others=len(others))
        if dlg.exec():
            ref = dlg.apply(others)
            for i in others:
                self._forget_photo(i)
            self.refresh_patients()
            self._select_patient_ref(ref if ref is not None else UNASSIGNED)
            self._fill_dates()
            self._fill_thumbs(select_id=iid)
            if others:
                changed = dlg.changed()
                self.lbl_status.setText(f"사진 {len(others) + 1}장의 정보를 고쳤습니다"
                                        + ("" if changed else " — 바뀐 항목이 없습니다"))

    def _open_folder(self) -> None:
        if self.current is None:
            return
        for p in (self.current["original_path"], self.current["file_path"]):
            if p and os.path.exists(p):
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(p).parent)))
                return
        QMessageBox.information(self, "원본 폴더", "원본 파일이 더 이상 없습니다.")

    def _reanalyse(self, image_id: int) -> None:
        row = self.db.get_image(image_id)
        rgb = self._load(row) if row else None
        if rgb is None:
            return
        circle = photos.circle_of(row, rgb)
        # found again: what is written below is no longer "marked by hand" (as 3D 설정 → [다시 찾기]) —
        # left so, the found places counted as the user's own and were never looked for again
        for field in ("disc", "fovea"):
            self._set_landmark_source(image_id, field, None)
        row = self.db.get_image(image_id)
        disc, fovea = (self._find_marks(row, rgb, circle) if row["modality"] not in ("montage", "anterior")
                       else (None, None))
        meta = json.loads(self.db.get_image(image_id)["meta_json"] or "{}")
        meta["landmarks"] = imaging.LANDMARKS_VERSION
        self.db.update_image(image_id, circle_cx=circle[0], circle_cy=circle[1], circle_r=circle[2], meta_json=meta,
                             disc_x=disc[0] if disc else None, disc_y=disc[1] if disc else None,
                             fovea_x=fovea[0] if fovea else None, fovea_y=fovea[1] if fovea else None)
        self._fovea_tried.add(image_id)
        self._show_image(image_id)

    def _reanalyse_shown(self) -> None:
        """[다시 분석] on Detail: the photo on screen."""
        if self.current is None:
            return
        self._reanalyse(self.current["id"])
        self.lbl_status.setText("다시 분석했습니다 — 원 · 시신경 유두 · 황반을 다시 찾았습니다")

    def _place_reanalyse(self) -> None:
        """The 다시 분석 button at the top right of Detail's big photo, over it."""
        b = self.b_reanalyse
        b.move(max(0, self.ov_big.width() - b.width() - 12), 46)     # (under the eye written there: OD (R))
        b.raise_()

    def _forget_photo(self, image_id: int) -> None:
        """Everything kept of a photo that is gone. The next photo imported may get its number (the
        database gives the newest row's number out again): with the removed photo's filtered or
        sharpened picture still kept under that number, Red-free on the new photo showed the old one."""
        self._preloader.invalidate()               # (a read of it under way must not bring it back)
        self._cache.pop(image_id, None)
        for cache, of in ((self._small, lambda k: k[0]), (self._proc_cache, lambda k: k[0]),
                          (self._prepared_cache, lambda k: k[0][1])):
            for key in [k for k in cache if of(k) == image_id]:
                del cache[key]
        self._fovea_tried.discard(image_id)
        self._pin_undo.pop(image_id, None)
        self._per_photo.pop(image_id, None)

    def _remove_image(self, image_id: int) -> None:
        self._remove_images([image_id])

    def _remove_images(self, image_ids: list[int], picked: bool | None = None, *, label: str | None = None,
                       confirmed: bool = False) -> None:
        """삭제: these photos into 지운 사진 (휴지통, 0.13.51 — the files stay; 파일 → 지운 사진 puts them
        back) — the photos selected in the photo list (Delete), or those chosen in the question of 삭제… on a
        photo's menu (``_remove_asked``, 0.13.89). ``picked``: the photos selected (the question says so, and
        which photo when it is one — 0.13.81); ``label``: how that question named them ("전체 12장");
        ``confirmed``: asked already there — not again."""
        ids = [i for i in dict.fromkeys(image_ids) if self.db.get_image(i) is not None]
        if not ids:
            return
        if picked is None:
            picked = len(ids) >= 2
        what = f"{label}을" if label else f"고른 사진 {len(ids)}장을" if picked else "이 사진을"
        if len(ids) == 1:
            r = self.db.get_image(ids[0])
            which = " ".join(x for x in (r["exam_date"] or "", r["laterality"] or "") if x)
            if which:
                what = what[:-1] + f"({which})을"
        if not confirmed:
            ok = QMessageBox.question(self, "사진 삭제",
                                      f"{what} 지울까요?\n휴지통에서 복원할 수 있습니다.")
            if ok != QMessageBox.StandardButton.Yes:
                return
        first = self.db.get_image(ids[0])
        before = {t["id"] for t in self.db.list_trash()}
        self.db.trash_images(ids, "삭제")
        gone = set(ids)
        for image_id in ids:
            self._forget_photo(image_id)
        if self.compare is not None and self.compare["id"] in gone:
            self.compare = None
        self._log_activity("사진 삭제", first, len(ids))
        self.refresh_patients()
        self._photos_left(gone)
        self._offer_undo_trash(before)
        self.lbl_status.setText(f"{len(ids)}장을 지웠습니다 — 오른쪽 아래 [↩ 삭제 되돌리기] 또는 파일 → 지운 사진 (휴지통)에서 복원")

    def _photos_left(self, gone: set) -> None:
        """Photos that are gone from the patient (삭제 · 다른 환자로 옮기기): what is on screen stays what is
        selected, on every page (0.13.88 — before, the list's first photo came up as the current one, not
        selected: Simple showed ② alone with another photo lit in the list, Detail a photo that was not
        selected). Simple's newest OD | OS (not changed by hand): the next newest takes the place of the one
        gone. Photos picked by hand: the one gone leaves them — the photo looked at, if it was that one, is the
        one selected in its place (as a click that lets it go). None left: nothing selected, nothing shown."""
        old = list(self._picks)
        default = bool(old) and old == self._default_picks and not self._grid_mode()
        cur = self.current["id"] if self.current is not None else None
        self._picks = [i for i in old if i not in gone]
        self._default_picks = [i for i in self._default_picks if i not in gone]
        self._carried = [i for i in self._carried if i not in gone]
        if default and any(i in gone for i in old):
            self._picks = self._newest_pair(self._default_exam)
            self._default_picks, self._carried = list(self._picks), []
        if cur in gone:
            k = old.index(cur) if cur in old else 0
            cur = self._picks[min(k, len(self._picks) - 1)] if self._picks else None
        elif cur is not None and cur not in self._picks and self._picks:
            cur = self._picks[0]                     # (a photo looked at without being selected: never, 0.13.81)
        if cur is None and self._tab() != "grid":
            self._show_nothing()                     # (the last photo selected gone: nothing shown, as let go)
            self._fill_thumbs()
            return
        self._fill_thumbs(select_id=cur, keep=cur is None)
        if cur is not None and (self.current is None or self.current["id"] != cur):
            self._select_from_multi(cur)
        self._mark_picks()
        self._refill_multis()

    # -- 사진 관리 (0.13.51): 휴지통 · 되돌리기 · 옮기기 · 합치기 · ★ · 여러 장 고르기 · 작업 기록 -----------
    @staticmethod
    def _starred(row) -> bool:
        try:
            return bool(row["starred"])
        except (KeyError, IndexError):          # (공유: a server older than 0.13.51)
            return False

    def _log_activity(self, action: str, of=None, n: int = 0, detail: str = "") -> None:
        """One line of 작업 기록. ``of``: a patient's row, a photo's row (its patient), or None (the patient
        on screen)."""
        import socket
        p = None
        try:
            if of is not None and "patient_id" in of.keys():
                p = of
            elif of is not None:
                p = self.db.get_patient(of["patient_ref"]) if of["patient_ref"] is not None else None
            elif self._patient_ref not in (None, UNASSIGNED):
                p = self.db.get_patient(self._patient_ref)
            self.db.add_activity(action, p["patient_id"] if p else "", (p["name"] or "") if p else "", n, detail,
                                 socket.gethostname())
        except Exception as exc:                # (a record that cannot be written never stops the work)
            errlog.error("작업 기록: %s", type(exc).__name__, exc_info=exc)

    def _offer_undo_trash(self, before: set) -> None:
        self._last_trash = [t["id"] for t in self.db.list_trash() if t["id"] not in before]
        self.btn_undo_trash.setVisible(bool(self._last_trash))
        if self._last_trash:
            self._undo_trash_timer.start()

    def undo_trash(self) -> int:
        """[↩ 삭제 되돌리기]: the photos of the last 삭제 back where they were."""
        ids, self._last_trash = self._last_trash, []
        self.btn_undo_trash.hide()
        if not ids:
            return 0
        back = list(self.db.restore_trash(ids).get("restored") or [])
        if back:
            self._log_activity("사진 복원", self.db.get_image(back[0]), len(back), "삭제 되돌리기")
        self._after_restore(back)
        self.lbl_status.setText(f"{len(back)}장을 되돌렸습니다")
        return len(back)

    def _after_restore(self, image_ids: list[int]) -> None:
        self.refresh_patients()
        if self._patient_ref is not None:
            self._fill_dates()
            if self._picks and self._picks == self._default_picks and not self._grid_mode():
                pair = self._newest_pair(self._default_exam)   # (0.13.88: Simple's newest OD | OS — a photo
                if pair != self._picks:                        #  of the pair back from the trash is up again)
                    self._picks, self._default_picks, self._carried = pair, list(pair), []
                    self._fill_thumbs(select_id=pair[0] if self.current is None or self.current["id"] not in pair
                                      else self.current["id"])
                    self._mark_picks()
                    self._refill_multis()
                    return
            self._fill_thumbs(keep=True)

    def open_trash(self, run: bool = True):
        """파일 → 지운 사진 (휴지통)…"""
        dlg = TrashDialog(self.db, self._dialog_parent(), log=lambda a, pid, name, n, d: self.db.add_activity(
            a, pid, name, n, d, __import__("socket").gethostname()))
        if run:
            dlg.exec()
            if dlg.restored:
                self._after_restore(dlg.restored)
                self.lbl_status.setText(f"{len(dlg.restored)}장을 복원했습니다")
        return dlg

    def open_activity(self, run: bool = True):
        """파일 → 작업 기록…"""
        dlg = ActivityDialog(self.db, self._dialog_parent())
        if run:
            dlg.exec()
        return dlg

    def _who(self, ref) -> str:
        if ref in (None, UNASSIGNED):
            return "★ 미분류"
        p = self.db.get_patient(ref)
        if p is None:
            return "?"
        return " ".join(t for t in (p["patient_id"], p["name"] or "", f"({p['birth_date']})" if p["birth_date"] else "") if t)

    def move_photos(self, image_ids: list[int], ref=None) -> int:
        """다른 환자로 옮기기: the photos ``image_ids`` to another patient — asked for in a window (found by
        ID · name, 미분류, or made there), then once more with both patients named. ``ref``
        (``patients.id`` / UNASSIGNED): there without asking."""
        rows = [r for r in (self.db.get_image(i) for i in dict.fromkeys(image_ids)) if r is not None]
        if not rows:
            self.lbl_status.setText("옮길 사진이 없습니다")
            return 0
        here = rows[0]["patient_ref"] if rows[0]["patient_ref"] is not None else UNASSIGNED
        if ref is None:
            dlg = PatientPickDialog(self.db, self._dialog_parent(), title="다른 환자로 옮기기",
                                    text=f"사진 {len(rows)}장을 옮길 환자 (지금: {self._who(here)})",
                                    exclude=here, allow_unassigned=True, allow_new=True, ok_text="옮기기")
            if not dlg.exec() or dlg.ref is None:
                return 0
            ref = dlg.ref
            ok = QMessageBox.question(self._dialog_parent(), "다른 환자로 옮기기",
                                      f"사진 {len(rows)}장을 옮길까요?\n"
                                      f"{self._who(here)} → {self._who(ref)}")
            if ok != QMessageBox.StandardButton.Yes:
                return 0
        if ref == here:
            return 0
        n = self.db.move_images([r["id"] for r in rows], None if ref == UNASSIGNED else ref)
        if not n:
            return 0
        self._log_activity("사진 옮기기", rows[0] if here != UNASSIGNED else None if ref == UNASSIGNED else
                           self.db.get_patient(ref), n, f"{self._who(here)} → {self._who(ref)}")
        gone = {r["id"] for r in rows}
        for image_id in gone:
            self._forget_photo(image_id)             # (0.13.88: as 삭제 — its pictures are not this patient's)
        if self.compare is not None and self.compare["id"] in gone:
            self.compare = None
        self.refresh_patients()
        self._fill_dates()
        self._photos_left(gone)                      # (0.13.88: what is on screen stays what is selected)
        self.lbl_status.setText(f"사진 {n}장을 {self._who(ref)} 환자로 옮겼습니다")
        return n

    def _ask_merge(self, a, b):
        """환자 합치기: which of the two stays — its ``patients.id``, or None (취소)."""
        def line(p) -> str:
            n = len(self.db.images_for_patient(p["id"]))
            return f"{self._who(p['id'])} — 사진 {n}장"
        box = QMessageBox(self._dialog_parent())
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("환자 합치기")
        box.setText("어느 환자를 남길까요?")
        box.setInformativeText(f"①  {line(a)}\n②  {line(b)}\n\n사진은 남는 환자로 모입니다. 되돌릴 수 없습니다.")
        first = box.addButton("① 남기기", QMessageBox.ButtonRole.AcceptRole)
        second = box.addButton("② 남기기", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        hit = box.clickedButton()
        return a["id"] if hit is first else b["id"] if hit is second else None

    def merge_patient(self, other=None, keep=None) -> int | None:
        """환자 → 환자 합치기…: the patient on screen and another become one (같은 사람이 두 번 등록된 때).
        ``other`` · ``keep`` (``patients.id``): without asking. Returns the patient that stayed."""
        if self._patient_ref in (None, UNASSIGNED):
            self.lbl_status.setText("환자 합치기 — 합칠 환자를 먼저 여세요")
            return None
        a = self.db.get_patient(self._patient_ref)
        if a is None:
            return None
        if other is None:
            dlg = PatientPickDialog(self.db, self._dialog_parent(), title="환자 합치기",
                                    text=f"{self._who(a['id'])} 환자와 합칠 환자",
                                    exclude=a["id"], ok_text="다음")
            if not dlg.exec() or dlg.ref is None:
                return None
            other = dlg.ref
        b = self.db.get_patient(other)
        if b is None or b["id"] == a["id"]:
            return None
        if keep is None:
            keep = self._ask_merge(a, b)
            if keep is None:
                return None
        gone = b if keep == a["id"] else a
        n = len(self.db.images_for_patient(gone["id"]))
        detail = f"{self._who(gone['id'])} → {self._who(keep)}"
        self.db.merge_patients(gone["id"], keep)
        self._log_activity("환자 합치기", self.db.get_patient(keep), n, detail)
        self.refresh_patients()
        self._select_patient_ref(keep)
        self._fill_dates()
        self._fill_thumbs()
        self.lbl_status.setText(f"환자를 합쳤습니다 — {detail} (사진 {n}장)")
        return keep

    def toggle_star(self, image_ids: list[int], on: bool | None = None) -> None:
        """★ 즐겨찾기: on these photos, or off when all of them have it (``on``: as said)."""
        rows = [r for r in (self.db.get_image(i) for i in dict.fromkeys(image_ids)) if r is not None]
        if not rows:
            return
        if on is None:
            on = not all(self._starred(r) for r in rows)
        ids = {r["id"] for r in rows}
        for image_id in ids:
            self.db.update_image(image_id, starred=1 if on else 0)
        if self.current is not None and self.current["id"] in ids:
            self.current = self.db.get_image(self.current["id"]) or self.current
        if self._stars_only:
            self._fill_thumbs(keep=True)
        else:
            for i in range(self.thumbs.count()):
                it = self.thumbs.item(i)
                if it.data(Qt.ItemDataRole.UserRole) in ids:
                    it.setData(STAR_ROLE, bool(on))
            self.thumbs.viewport().update()
        self.lbl_status.setText(f"★ 즐겨찾기 {len(ids)}장 — 사진 목록 오른쪽 위 [★만]으로 표시한 사진만 봅니다" if on
                                else f"★ 즐겨찾기를 {len(ids)}장에서 뺐습니다")

    def set_stars_only(self, on: bool) -> None:
        """[★만] · 보기 → 사진 목록 → ★ 표시한 사진만 보기."""
        on = bool(on)
        if on == self._stars_only:
            return
        self._stars_only = on
        for w in (self.btn_stars, self.act_stars_only):
            was = w.blockSignals(True)
            w.setChecked(on)
            w.blockSignals(was)
        self._fill_thumbs(keep=True)
        if on and not self._listed:
            self.lbl_status.setText("★ 표시한 사진이 없습니다 — 사진 오른쪽 클릭 → 즐겨찾기로 표시하세요")
        else:
            self.lbl_status.setText("★ 표시한 사진만 봅니다" if on else "모든 사진을 봅니다")

    def _listed_ids(self, book: str | None = None) -> list[int]:
        """The photos of a 날짜 책갈피 (default: the one shown) in the list's order."""
        book = self._book if book is None else book
        return [i for i, _e, day in self._listed if book == ALL_DATES or day == book]

    def pick_many(self, image_ids: list[int]) -> int:
        """These photos join the photos picked by hand (up to MAX_PICKS) and come up together —
        Ctrl+A · Shift+클릭 · 날짜 책갈피 → 이 날짜 모두 고르기. Returns how many are picked now."""
        picks = list(self._hand_picked_ids())
        asked = [i for i in dict.fromkeys(image_ids) if self.db.get_image(i) is not None]
        left_out = 0
        for i in asked:
            if i in picks:
                continue
            if len(picks) >= MAX_PICKS:
                left_out += 1
                continue
            picks.append(i)
        if not picks:
            return 0
        self._picks, self._default_picks, self._carried = picks, [], []
        self._multi_auto, self._pick_pre = True, None
        self._mark_picks()
        if self._tab() == "grid":
            self._fit_multi_count()
        else:
            self._split_via = SIMPLE
            self.open_picks()
        text = f"{len(picks)}장 골랐습니다 — 오른쪽 클릭: 삭제 · 내보내기 · DICOM 전송 · 다른 환자로 옮기기 · Delete: 삭제"
        if left_out:
            text = (f"한 번에 {MAX_PICKS}장까지 고를 수 있어 {left_out}장은 빠졌습니다 — 그 날짜 전체는 날짜 책갈피를 "
                    "오른쪽 클릭해 한꺼번에 내보내기 · 전송 · 옮기기 · 삭제할 수 있습니다")
        self.lbl_status.setText(text)
        return len(picks)

    def pick_all_listed(self) -> int:
        """Ctrl+A on the photo list: every photo of the 날짜 책갈피 shown."""
        return self.pick_many(self._listed_ids())

    def pick_range(self, image_id: int) -> int:
        """Shift+클릭: the photos from the one clicked last to this one, in the list's order."""
        order = [self.thumbs.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.thumbs.count())]
        if image_id not in order:
            return 0
        anchor = self._pick_anchor if self._pick_anchor in order else image_id
        a, b = sorted((order.index(anchor), order.index(image_id)))
        return self.pick_many(order[a:b + 1])

    def _delete_key(self) -> None:
        """Delete on the photo list: the photos picked there, after asking (a measurement · a pin is
        Delete on the large photo, as before)."""
        ids = self._hand_picked_ids()
        if not ids:
            self.lbl_status.setText("Delete — 지울 사진을 사진 목록에서 먼저 고르세요 (측정 · 핀 지우기는 큰 사진을 누른 뒤 Delete)")
            return
        self._remove_images(ids, picked=True)

    def _build_book_menu(self, book: str) -> QMenu:
        """Right click on a 날짜 책갈피: every photo of that exam at once — 고르기 · 내보내기 · DICOM 전송 ·
        옮기기 · ★ · 삭제 (more than can be picked, too)."""
        ids = self._listed_ids(book)
        n, name = len(ids), self._book_name(book)
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        head = menu.addAction(f"{name} — 사진 {n}장")
        head.setEnabled(False)
        menu.addSeparator()
        act = menu.addAction(line_icon("multi4"), "이 날짜 모두 고르기" if book != ALL_DATES else "모두 고르기",
                             lambda: (self.set_book(book), self.pick_many(ids)))
        act.setToolTip(f"화면에 함께 띄웁니다 (한 번에 {MAX_PICKS}장까지) — 사진 목록에서 Ctrl+A")
        menu.addSeparator()
        menu.addAction(line_icon("save"), f"내보내기 ({n}장)…", lambda: self.export_photos(list(ids)))
        menu.addAction(line_icon("import"), f"DICOM 전송 ({n}장)…", lambda: self.dicom_send("ids", ids=list(ids))).setToolTip(
            "PACS로 보냅니다")
        menu.addAction(line_icon("patient_move"), f"다른 환자로 옮기기 ({n}장)…", lambda: self.move_photos(list(ids)))
        menu.addAction(line_icon("star"), f"즐겨찾기 ({n}장)", lambda: self.toggle_star(list(ids), True))
        menu.addSeparator()
        menu.addAction(line_icon("annot_clear"), f"삭제 ({n}장)…", lambda: self._remove_images(list(ids)))
        for a in menu.actions()[2:]:
            a.setEnabled(n > 0)
        return menu

    def _book_menu(self, pos) -> None:
        k = self.book_bar.tabAt(pos)
        book = self.book_bar.tabData(k) if k >= 0 else None
        if book is not None:
            self._build_book_menu(book).exec(self.book_bar.mapToGlobal(pos))

    # -- 자가 점검 · 가져오기 실패 · 새 버전 (selfcheck.py, updates.py) ----------------------------------
    def run_check(self, wait: bool = False) -> None:
        """The checks: disks and folders on a worker thread (they may block on a network), the database here."""
        import threading
        lib, folders = self.settings.library, list(self.settings.watch_folders)
        if wait:
            self._on_checked(selfcheck.files(lib, folders))
            return
        threading.Thread(target=lambda: self.bridge.checked.emit(selfcheck.files(lib, folders)),
                         name="fundus-selfcheck", daemon=True).start()

    def _on_checked(self, found) -> None:
        if self._closing:
            return
        self._check_files = list(found)
        self._show_findings()

    def _show_findings(self) -> None:
        found = self._check_files + (selfcheck.database(self.db) if not self.remote else [])
        before = {f.text for f in self.check_findings}
        self.check_findings = found
        text = selfcheck.summary(found)
        self.btn_check.setText(text)
        brief_tips.keep_whole(self.btn_check)
        self.btn_check.setToolTip("\n\n".join(f.text for f in found) + ("\n\n눌러서 자세히" if found else ""))
        self.btn_check.setVisible(bool(found))
        for f in found:
            if f.text not in before and f.key != "failed":
                self.db.log("warn", f"자가 점검 — {f.text}", f.path)

    def show_check(self) -> None:
        """⚠ on the status bar: what was found, and the way to each."""
        found = self.check_findings
        if not found:
            return
        box = QMessageBox(QMessageBox.Icon.Warning, "자가 점검", "\n\n".join(f"· {f.text}" for f in found),
                          parent=self._dialog_parent())
        b_failed = box.addButton("가져오기 실패 목록…", QMessageBox.ButtonRole.ActionRole) \
            if any(f.key == "failed" for f in found) else None
        b_db = box.addButton("데이터베이스 관리…", QMessageBox.ButtonRole.ActionRole) \
            if any(f.key in ("database", "disk") for f in found) else None
        b_again = box.addButton("다시 점검", QMessageBox.ButtonRole.ActionRole)
        box.addButton("닫기", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        hit = box.clickedButton()
        if hit is b_failed and b_failed is not None:
            self.open_failed()
        elif hit is b_db and b_db is not None:
            self.open_dbadmin()
        elif hit is b_again:
            self.run_check()

    def open_failed(self, run: bool = True):
        """파일 → 가져오기 실패 목록: the files whose import failed — try again, open their folder, take off."""
        from .dialogs import FailedImportsDialog

        dlg = FailedImportsDialog(self.db, retry=self._retry_failed, parent=self._dialog_parent())
        if run:
            dlg.exec()
            self._show_findings()
        return dlg

    def _retry_failed(self, paths: list[str]) -> int:
        for p in paths:
            self.db.forget_failed(p)
        n = self.service.import_paths([p for p in paths if os.path.exists(p)], force=True)
        self.lbl_status.setText(f"가져오기를 다시 시도합니다 — {n}장")
        return n

    def _on_newer(self, version: str) -> None:
        if self._closing or not version:
            return
        self.newer_version = version
        self.btn_update.setText(f"새 버전 {version}")
        self.btn_update.setToolTip(f"새 버전 {version}이 있습니다 (지금 {__version__}) — 눌러서 내려받기 · 변경 내역")
        self.btn_update.show()

    def show_update(self) -> None:
        box = QMessageBox(QMessageBox.Icon.Information, "새 버전",
                          f"새 버전 {self.newer_version}이 있습니다 (지금 {__version__}).\n"
                          "설정 · 사진은 그대로 남습니다.", parent=self._dialog_parent())
        b_get = box.addButton("내려받기", QMessageBox.ButtonRole.AcceptRole)
        b_notes = box.addButton("바뀐 것 보기", QMessageBox.ButtonRole.ActionRole)
        box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is b_get:
            QDesktopServices.openUrl(QUrl(updates.DOWNLOAD))
        elif box.clickedButton() is b_notes:
            QDesktopServices.openUrl(QUrl(updates.PAGE))

    def _fill_log(self) -> None:
        rows = self.db.recent_logs(300)
        self.log.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, v in enumerate((r["at"].replace("T", " "), r["level"], r["message"], r["path"] or "")):
                it = QTableWidgetItem(v)
                if r["level"] == "error":
                    it.setForeground(QColor(theme.RED))
                self.log.setItem(i, j, it)
        self.log.resizeColumnToContents(0)

    def _open_log_path(self, index) -> None:
        it = self.log.item(index.row(), 3)
        if it and it.text() and os.path.exists(it.text()):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(it.text()).parent)))

    def closeEvent(self, e):
        self._closing = True
        from . import image_view as _iv
        if (self.settings.loupe_mag, self.settings.loupe_size) != (_iv.LOUPE["mag"], _iv.LOUPE["size"]):
            self.settings.loupe_mag, self.settings.loupe_size = _iv.LOUPE["mag"], _iv.LOUPE["size"]
            try:
                self.settings.save()
            except OSError:
                pass
        self.emr.stop()
        self._show.stop()
        if self._field3d is not None:         # (안저 입체: off the photo, what it worked out let go)
            self._field3d_on = False
            self._field3d.detach()
            self._field3d.clear()
        if self._explain is not None:
            self._explain.close()
        if getattr(self, "_waiting", None) is not None:
            self._waiting.close()
        self._exit_full_3d()
        if not self._cmdbar_parked:
            self.settings.cmdbar_area = self.cmdbar_where()   # the command toolbar where it was dragged to
        if self._cmdbar_under:
            # under the large photos it is a child of the central widget: taken down with the window
            # there, Qt crashed removing its actions (segmentation fault on exit). Back to the window's
            # own toolbar area for that — where it is shown next time is what was saved above
            self._cmdbar_parked = True
            self._centre_lay.removeWidget(self.tb_cmd)
            self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, self.tb_cmd)
            self.tb_cmd.hide()
            self._cmdbar_under = False
        try:
            self.settings.save()
        except OSError:
            pass
        self._preload_timer.stop()
        pl = self.patient_list
        for t in (pl._search_timer, pl._select_timer, self._result_timer, self._share_timer, self._adjust_timer):
            t.stop()                           # nothing reads the database after it is closed
        pl._pending = None
        pl.hide()
        if self.all_photos is not None:
            self.all_photos.hide()
        if self.share_server is not None:
            self.share_server.stop()
            self.share_server = None
        self._preloader.shutdown()
        self._spot_finder.shutdown()
        self.service.shutdown()
        super().closeEvent(e)
