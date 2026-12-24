"""Persistent user settings (JSON).

Stored per user in ``%APPDATA%\\FundusViewer\\settings.json`` on Windows,
``~/Library/Application Support/FundusViewer`` on macOS (or
``~/.config/fundusviewer`` elsewhere). ``FUNDUSVIEW_HOME`` overrides the
directory, which keeps tests and portable installs self-contained.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import APP_NAME

# What happens to a source file after it has been imported.
ACTION_COPY = "copy"            # copy into the library, leave the original (default, safe)
ACTION_MOVE = "move"            # move into the library (the drop folder is emptied)
ACTION_REFERENCE = "reference"  # leave in place, the DB points at the original path
ACTIONS = (ACTION_COPY, ACTION_MOVE, ACTION_REFERENCE)


def config_dir() -> Path:
    env = os.getenv("FUNDUSVIEW_HOME")
    if env:
        return Path(env)
    appdata = os.getenv("APPDATA")
    if appdata:  # Windows
        return Path(appdata) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path.home() / ".config" / APP_NAME.lower()


def default_library_dir() -> Path:
    env = os.getenv("FUNDUSVIEW_HOME")
    if env:
        return Path(env) / "Library"
    return Path.home() / "Documents" / f"{APP_NAME}Library"


def default_inbox_dir() -> Path:
    """Folder anyone can drop photos into (USB copies, e-mail attachments ...)."""
    env = os.getenv("FUNDUSVIEW_HOME")
    if env:
        return Path(env) / "Inbox"
    return Path.home() / "Documents" / "안저사진 가져오기"


@dataclass
class WatchFolder:
    path: str
    profile: str = "auto"         # camera profile key (see profiles.py) or "auto"
    recursive: bool = True
    action: str = ACTION_COPY
    polling: bool = False         # use polling (network drives / NAS where change events are unreliable)
    enabled: bool = True


def _coerce(default, value):
    """``value`` of a settings file as the kind of thing its default is — a file edited by hand (or
    written by another version) with "60" for 60, a word for a number, null for a list … must not
    stop the program at start-up or fail every import later. What cannot be read: the default."""
    import math

    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, (int, float)):
        if isinstance(value, bool):
            return default
        try:
            number = float(value)
        except (TypeError, ValueError):
            return default
        if not math.isfinite(number):
            return default
        return int(number) if isinstance(default, int) else number
    if isinstance(default, str):
        return value if isinstance(value, str) else default
    if isinstance(default, list):
        if not isinstance(value, list):
            return list(default)
        return [v for v in value if isinstance(v, str)]
    if isinstance(default, dict):
        return value if isinstance(value, dict) else dict(default)
    return value


def _keep_aside(path: Path) -> None:
    """A settings file that cannot be read is kept as ``settings.json.bad`` (the newest one)."""
    try:
        os.replace(path, path.with_name(path.name + ".bad"))
    except OSError:
        pass



@dataclass
class Settings:
    library_dir: str = ""
    watch_folders: list[WatchFolder] = field(default_factory=list)
    watch_on_startup: bool = True
    # Seconds a new file's size must stay unchanged before it is imported
    # (the capture software may still be writing it).
    stable_seconds: float = 1.5
    # Safety-net rescan interval for missed change events (seconds, 0 = off).
    rescan_seconds: int = 60
    # "auto" | "desktop" | "software" — software = bundled Mesa llvmpipe
    # (opengl32sw.dll), for PCs whose GPU driver lacks OpenGL 2.1.
    opengl: str = "auto"
    # 3D eye: "detailed" (자세히, anatomical — as the web page) or "simple" (간단히, light-weight, for slow PCs;
    # 간단히 | 자세히 in the bar above the 3D eye)
    view3d_detail: str = "detailed"
    panel3d: bool = False           # 3D: the settings beside the eye are open ([설정] in the bar; closed at first)
    # 3D 마우스 휠 (3D 설정 → 마우스 휠 · 설정 → 일반): "zoom" — 커서 쪽으로 확대 (the depth on the 깊이
    # 막대 beside the eye) · "depth" — 자르는 깊이 (내부에서는 확대) · "walk" — 들어가기 (각막 → 망막, 뒤로
    # 나오기)
    wheel3d: str = "zoom"
    # 3D 깊이 막대 · 배율 막대 over the eye: lying ("h") or standing ("v") and where they were dragged to
    # (depth_bar.FloatBar.state(): "" as at first, "h", "v:0.250:0.900" — fractions of the free room)
    depth_bar3d: str = ""
    zoom_bar3d: str = ""
    bars_movable3d: bool = False    # 3D 막대 옮기기: 깊이 · 배율 막대 dragged / laid down by hand (off: fixed)
    bars_shown3d: bool = False      # 3D 막대 보기 (0.13.53): the 깊이 · 배율 막대 over the eye (off: none — 0.13.75 at first)
    # Motion and 3D effects (보기 → 부드러운 움직임; 3D 안구: 입체 조명, 자동 회전)
    smooth_motion: bool = True
    relief3d: bool = False          # 3D 입체 조명 (off: the photo keeps its own brightness, as taken)
    auto_rotate3d: bool = True
    glass3d: int = 80               # 공막 투명도 0 … 100 (0 = the opaque white sclera)
    align3d: bool = True            # 3D: the photo's fovea / disc at their place on the eye (placement.py)
    surface3d: bool = False         # 3D 망막 입체: 표면 높낮이 (the retina raised by its relief, relief.py;
                                    # off: the photo lies smooth on the retina, as taken)
    surface_height3d: int = 45      # … 높이 0 … 100
    rd3d: bool = False              # 3D 망막박리 (추정): 박리 입체 (the detached retina lifted, detach.py)
                                    # (0.13.71: not kept — off when the program starts and when the 3D page is left)
    rd_height3d: int = 55           # … 높이 5 … 100 (100: the highest place about 5 mm)
    rd3d_way: str = "whole"         # 박리 3D 단추 (0.13.66): "whole" 안저 입체 (0.13.72: on the photo) · "eye" 안구 모양 (3D 안구)
    slit_dir3d: str = "down"        # 슬릿 스캔: "down", "up", "right", "left" or "all" (상하좌우)
    pano3d_loop: bool = False  # 파노라마 3D 반복 재생 (0.13.53): over again until the eye is touched
    pano3d_side: bool = True  # 파노라마 3D (0.13.49): the fundus photo beside the eye (False: the eye alone)
    pano3d_axes: str = "h"    # 파노라마 3D 중심각 (0.13.82): "h" 좌우 · "v" 상하 · "hv" 둘 다 (상하 단면, 좌우 단면)
    intro3d: bool = True            # (0.13.46's 3D 소개 — since 0.13.49 its own button, 파노라마 3D: no longer read)
    autofind3d: bool = True         # 3D 사진: the macula and disc found automatically are used (off: only marked ones)
    # 설정 → 일반 → 켤 때 창 (0.13.47): "full" — 화면 전체 (no title bar, the taskbar covered; F11: 창 ↔ 화면 전체),
    # "max" — 최대화 (the taskbar stays) or "normal" — a window of 1600 × 960
    start_window: str = "full"
    # the look this settings file was last used with: a newer one may adopt new defaults once
    ui_version: int = 0
    # Extra user-defined filename regexes tried before the profile patterns.
    custom_filename_patterns: list[str] = field(default_factory=list)
    # 설정 → 파일명 · 정보 파일 → 정보 파일 키 이름: the clinic's own keys in the files beside the photos,
    # "PtNo = 환자 ID" / "ShotDate = 검사일" / "Date = 무시" (normalize.parse_custom_keys)
    custom_sidecar_keys: list[str] = field(default_factory=list)
    # … 일/월 순서를 알 수 없는 날짜 (03/10/2026): "auto" 읽지 않음 (처음 설정) · "dmy" 일/월/연 · "mdy" 월/일/연
    date_order: str = "auto"
    last_patient: str = ""
    # 환자 목록의 정렬 (0.13.52): "열 번호:오름차순(1/0)" — "0:1" 환자 ID순 · "5:0" 최근 방문순 · "1:1" 이름순
    patient_sort: str = "0:1"
    # Photo list under the views: 1 = one line; otherwise by eye — OD row on top, OS row under it
    # (newest first in each; an older 3 means by eye too)
    thumb_rows: int = 2
    # … lowered (보기 → 사진 목록 내리기, the ▼ left of the 날짜 책갈피 · Ctrl+T): only the bookmarks
    # stay, the photos above get the room of its rows; ▲ brings them up again
    thumbs_folded: bool = False
    # … and, lowered, they come up over the photos while the mouse is on the bookmarks' row or on them,
    # going down again when it leaves (보기 → 내린 사진 목록: 마우스를 올리면 보이기)
    thumbs_autoshow: bool = False
    # where the command toolbar is (dragged by the handle at its top): "left", "right", "top" — or "under"
    # (its right-click menu: in a row under the large photos, over the photo list)
    cmdbar_area: str = "left"
    # the look of the toolbar icons (보기 → 아이콘 모양; ui/icons.py STYLES): "accent" 모노 라인 + 포인트 색 (처음 설정) ·
    # "mono" · "flat" · "tile" (the colour tiles of before 0.13.6); one of the looks gone in 0.13.35 is "accent" again
    icon_style: str = "accent"
    # … and what is written on its photos (보기 → 사진 목록 표시): the exam date, the kind of photo
    # (컬러 · 몽타주 …). The eye is said once per row, at its left.
    thumb_date: bool = True
    thumb_kind: bool = False
    # 환자를 열면 (설정 → 일반): "odos" = Simple (처음 설정) — 최신 OD | OS 두 장을 나란히, 아래 사진
    # 목록은 날짜 책갈피로 · "grid" = 16장 보기 (VK-2 방식) — 사진 16장을 한 화면에, 골라서 [Multi]로
    # 고른 사진만 보기. Anything else (an older "overview") is 16장 보기.
    open_view: str = "odos"
    # 환자를 열면 사진 목록은 (설정 → 일반): "all" = 전체 (모든 검사일의 사진, 처음 설정 — 0.13.53) ·
    # "latest" = 가장 최근 검사일의 사진만 — the 날짜 책갈피 the photo list opens on. Either way the
    # newest OD | OS is on screen above it.
    open_book: str = "all"
    # The photos of the list grow toward the mouse like the icons of the Dock of a Mac (보기 → 사진
    # 목록에 마우스를 올리면 미리 보기)
    hover_preview: bool = True
    # The large photos (Simple · Multi · Detail): the loupe under the mouse while it is over the whole
    # photo, not zoomed yet — no button needed (보기 → 큰 사진에 마우스를 올리면 돋보기). Off at first
    # (0.13.2): as before 0.10.16, the loupe is there while the left button is held
    hover_loupe: bool = False
    # … how large: that many times its size in the list (보기 → 미리 보기 배율; peek.SCALES: 1.5 … 3)
    preview_scale: float = 2.0
    # 녹내장 분석 → 디스크 C/D · 3D (설정 → 일반): how one photo's shape is estimated when the window opens —
    # "hybrid" 하이브리드 (처음 설정) · "vessels" 혈관 꺾임 · "pallor" 밝기 (disc3d.METHODS); the tab can switch.
    # Its lines of equal depth, the cup put on one of them and the surface turned in 3D are of that shape
    disc3d_method: str = "hybrid"
    # … and the stereo depth of two photos (설정 → 일반): "parallax_vessels" 시차 + 혈관 꺾임 (처음 설정) ·
    # "parallax" 시차 (disc3d.STEREO_METHODS); the tab can switch
    disc3d_stereo_method: str = "parallax_vessels"
    # Detail's 시신경 유두 pane (0.13.68): the disc turned as a surface (유두 3D — the button in the pane's heading, a
    # double click on it or on the disc of the big photo) or flat as photographed (처음 설정: nothing of the 3D
    # is worked out until it is asked for)
    detail_disc3d: bool = False
    # … how near it is drawn (the wheel; disc3d_pane.ZOOM at first) and whether its C/D lines are drawn (0.13.70)
    detail_disc3d_zoom: float = 1.15
    detail_disc3d_lines: bool = True
    # 병변 자동 판정 (설정 → 화면 · 툴바; 0.13.93: an option, off at first): Detail's 의심 부위 pane (lesions.py) — the
    # places a learned model takes for a lesion, found and framed, and the diseases the photo is suspected of.
    # Off: no pane, and no model reads a photo
    detail_spots: bool = False
    # … and marked on the big photo only when [표시] is on (the photo stays readable), in one of ui/spots.STYLES
    detail_spot_marks: bool = False
    detail_spot_style: str = "arrow"
    detail_spot_names: bool = False      # the lesions' names in the pane's heading and on the marks
    # … and above it (with 병변 자동 판정 on) the diseases the photo as a whole is suspected of (diseasenet.py: 병적 근시 · 망막색소변성 ·
    # 시신경유두부종) — a line of words, nothing drawn on the photo
    detail_diseases: bool = True
    # 카메라 각도 보정 (calibrate.py): the lens curve measured from the photos, {camera profile: radial_c}
    lens_curves: dict[str, float] = field(default_factory=dict)
    montage_fast: bool = False      # 몽타주 빠르게: the saved picture at most 2400 px instead of 4000
    # Automatic import (autosetup.py): an always-watched inbox folder and
    # detection of the capture software's folders at every start.
    inbox_dir: str = ""
    auto_detect: bool = True
    ignored_auto_folders: list[str] = field(default_factory=list)  # removed by the user: never re-added
    # 설정 → 화면 · 툴바 (0.13.17): Simple is the view of several photos — [Multi] and 16장 보기 only when
    # switched on; the 영상 처리 buttons taken off the toolbar (their keys, toolbars.PROCBAR)
    multi_view: bool = False
    hidden_tools: list[str] = field(default_factory=list)
    # … 모의 자가형광 단추 (0.13.58, a trial): the 영상 처리 toolbar's [모의 AF] — a colour photo worked out as an
    # autofluorescence photo of the eye would look (pseudo_af.py; docs/pseudo_af.md). Off: no button
    pseudo_af: bool = False
    # Sharing with other computers (share.py, 설정 → 공유): "off" — this computer only; "server" — this
    # computer holds the database and the photos and answers the others; "client" — the library of
    # the server at ``server_url`` is shown in place of this computer's own
    share_mode: str = "off"
    share_port: int = 8765
    share_key: str = ""             # 접속 암호 (the server's; on a client: the password of its server)
    server_url: str = ""            # client: http://<server>:<port>
    # 서버 찾기 (0.13.50): a server's own number, made once and kept — what it answers "is there a
    # server?" with; a client keeps the number of its server and finds it again by it when the router
    # gave the server another address
    share_id: str = ""              # server: this computer's
    server_id: str = ""             # client: the server's (learned at the first connection)
    # DICOM (dicomnet.py, 설정 → DICOM): this program's own AE title, the PACS photos are sent to
    # (C-STORE) and the worklist server the day's orders are asked from (MWL C-FIND)
    dicom_ae: str = "FUNDUSVIEWER"
    pacs_host: str = ""
    pacs_port: int = 104
    pacs_ae: str = ""
    mwl_host: str = ""
    mwl_port: int = 104
    mwl_ae: str = ""
    mwl_modality: str = "OP"        # the orders asked for, and the Modality of the photos sent ("" = every order)
    mwl_own_station: bool = False   # only the orders scheduled for this program's AE title
    dicom_charset: str = "ISO 2022 IR 149"   # Hangul names: "ISO 2022 IR 149" (KS X 1001) or "ISO_IR 192" (UTF-8)
    dicom_sop: str = "op"           # JPEG / PNG photos go as "op" Ophthalmic Photography or "sc" Secondary Capture
    dicom_jpeg: bool = True         # a JPEG photo is sent as it is (JPEG Baseline) when the PACS takes that
    dicom_institution: str = ""     # Institution Name written into the photos sent
    photo_backup_dir: str = ""      # 사진 파일 백업: where the library is copied to (photobackup.py)
    photo_backup_at: str = ""       # the day of the last copy (YYYY-MM-DD)
    photo_backup_remind: bool = True  # remind at start when the last copy is 7 days old or more
    clinic_name: str = ""           # 병원 이름 · 전화 · 주소 · 로고: at the top of what is printed for patients
    clinic_info: str = ""
    clinic_logo: str = ""
    # 내보내기 (exportphoto.py): the picture format, the file name and the folder ("": ask each time)
    export_format: str = "jpg"      # "jpg" | "png" | "bmp" | "gif" | "tif"
    export_name: str = "{id}_{date}_{eye}"
    export_dir: str = ""
    # 돋보기 (the large photos' right-click menu → 돋보기 ▸ 배율 · 크기): one setting for every photo
    loupe_mag: float = 3.0
    loupe_size: int = 260           # px across
    check_updates: bool = True      # 새 버전 알림: look at the download page at start (updates.py)
    # EMR 연동 (emrlink.py · ui/emr.py): the patient the hospital's EMR hands over. Start arguments and
    # fundusviewer:// need no setting; these are the ways that listen
    emr_http_port: int = 0          # http://127.0.0.1:<port>/open?id=… (0: off)
    emr_folder: str = ""            # the folder the EMR writes a patient file to ("": off)
    emr_screen: str = "off"         # 화면 읽기: "off" | "text" (the EMR window's texts) | "ocr" (a part of the screen)
    emr_window: str = ""            # a part of the EMR window's title
    emr_pattern: str = ""           # a regular expression with (?P<id>…) [name · birth · sex]; "": the usual labels
    emr_rect: str = ""              # OCR: "x,y,w,h" — from the EMR window's corner
    emr_auto: bool = False          # watch the EMR's screen (every 2 s) and follow its patient
    emr_confirm: bool = True        # a patient read off the screen that is not registered yet: ask first

    @property
    def library(self) -> Path:
        return Path(self.library_dir) if self.library_dir else default_library_dir()

    @property
    def inbox(self) -> Path:
        return Path(self.inbox_dir) if self.inbox_dir else default_inbox_dir()

    # -- persistence -------------------------------------------------------
    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or (config_dir() / "settings.json")
        if not path.exists():
            return cls()
        try:
            # utf-8-sig: Windows Notepad saves with a byte order mark — read as plain UTF-8 the file
            # "could not be read", every setting went back to its default and the next save wrote that
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(raw, dict):
                raise ValueError("settings.json is not an object")
        except OSError:
            return cls()
        except ValueError:
            _keep_aside(path)                 # the next save() must not be the end of what was in it
            return cls()
        folders = []
        listed = raw.pop("watch_folders", [])
        for f in listed if isinstance(listed, list) else []:
            if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not f["path"].strip():
                continue                      # (a row without a folder)
            row = WatchFolder(path=f["path"])
            for k, v in f.items():
                if k in WatchFolder.__dataclass_fields__ and k != "path":
                    setattr(row, k, _coerce(getattr(row, k), v))
            folders.append(row)
        defaults = cls()
        known = {k: _coerce(getattr(defaults, k), v) for k, v in raw.items()
                 if k in cls.__dataclass_fields__ and k != "watch_folders"}
        return cls(watch_folders=folders, **known)

    def save(self, path: Path | None = None) -> None:
        path = path or (config_dir() / "settings.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
