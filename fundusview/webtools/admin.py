"""관리 for the web page (t_admin.js) — 설정 · DICOM (PACS) 전송 · DICOM 파일 · 워크리스트 · 가져오기 실패 목록 ·
데이터베이스 관리 (백업 · 점검 · 사진 파일 백업) · 카메라 각도 보정 · 진단 파일 · 감시 폴더 지금 검사 · 프로그램 정보.

The same work as the viewer's windows (ui/dialogs.py SettingsDialog · FailedImportsDialog, ui/dicom_dialogs.py,
ui/dbadmin_dialog.py, ui/calibrate_dialog.py, main_window.make_diagnostics · save_dicom_file · _scan_now), done by
the same Qt-free modules (config, autosetup, dicomnet, dbadmin, photobackup, calibrate, selfcheck, diagnose,
errlog). Where the page cannot do what the window does:

* the folders are the server computer's: typed as text (a browser has no chooser for them) and looked at here
  — a folder that is not there is said in words (EditError);
* 라이브러리 폴더 and 공유 (함께 쓰기 · 포트 · 접속 암호 · 서버 주소) are shown, not changed: they are what the
  server answering the page stands on (a library moved from a browser is an empty one at the server's next
  start, with nobody at the server to see why) — they are changed in the viewer program on the server computer;
  the 접속 암호 is never sent (masked);
* 설정 changed here are applied by the program running the server as its own 설정 dialog applies them (the
  ``settings`` hook), saved here when nothing listens;
* long work (DICOM 전송, 사진 파일 백업) runs on a thread of the server; the page asks how far it got
  (``dicom_job`` · ``photo_job``) and may stop it.

diagnose.py's ``about`` asks PySide6 for its version: the zip is written here without importing it (the server
stays Qt-free) — the same files, the same names.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import date, datetime
from pathlib import Path

from .. import APP_TITLE, __version__, autosetup, edits, exportphoto, profiles
from ..config import ACTIONS, WatchFolder, config_dir
from ..models import FIELD_LABELS, META_FIELDS, MODALITY_LABELS
from . import Reply, action, settings_snapshot

EditError = edits.EditError

# -- what the 설정 dialog offers (ui/dialogs.py — copied: that module is Qt's) ---------------------------------
ACTION_LABELS = {"copy": "복사 (원본 유지)", "move": "이동", "reference": "원본 위치 참조"}
OPENGL = (("auto", "자동"), ("desktop", "그래픽카드 OpenGL"), ("software", "소프트웨어 렌더링 (호환 모드)"))
DATE_ORDER_LABELS = (("auto", "읽지 않음 — 파일 시각을 쓰고 가져오기 기록에 확인 필요 (처음 설정 · 점 10.03.2026은 일.월.연)"),
                     ("dmy", "일/월/연 — 03/10/2026 = 2026년 10월 3일"),
                     ("mdy", "월/일/연 (미국식) — 03/10/2026 = 2026년 3월 10일"))
OPEN_VIEWS = (("odos", "Simple — 최신 OD | OS 두 장을 나란히, 아래 사진 목록(날짜 책갈피)에서 미리 보고 클릭으로 고정"),
              ("grid", "16장 보기 — 사진 16장을 한 화면에 (VK-2 방식), 골라서 [Multi]로 고른 사진만 보기"))
OPEN_BOOKS = (("all", "전체 — 모든 검사일의 사진을 한꺼번에, 화면에는 가장 최근 사진 (처음 설정)"),
              ("latest", "최신 검사 — 가장 최근 검사일(오늘 찍었으면 오늘)의 사진만"))
START_WINDOWS = (("full", "화면 전체 — 제목 표시줄 · 작업 표시줄까지 가림 (F11: 창 ↔ 화면 전체)"),
                 ("max", "최대화 — 화면을 채우고 작업 표시줄은 보임"),
                 ("normal", "창 — 1600 × 960"))
DISC3D_METHODS = (("hybrid", "하이브리드 — 경계는 혈관 꺾임, 혈관이 없는 쪽과 바닥 모양은 밝기"),
                  ("vessels", "혈관 꺾임 — 혈관이 꺾이는 곳 = 컵 경계 (색은 쓰지 않음)"),
                  ("pallor", "밝기 — 창백한 곳 = 깊은 곳"))
DISC3D_STEREO_METHODS = (("parallax_vessels", "시차 + 혈관 꺾임 — 깊이는 시차, 컵 경계는 혈관이 꺾이는 곳"),
                         ("parallax", "시차 — 두 사진의 시차로 계산한 깊이 그대로"))
DICOM_SOPS = (("op", "Ophthalmic Photography — PACS가 받지 않으면 Secondary Capture로"),
              ("sc", "Secondary Capture (모든 PACS가 받는 일반 영상)"))
SHARE_MODES = (("off", "이 컴퓨터에서만 사용"), ("server", "서버 — 이 컴퓨터의 자료를 다른 컴퓨터와 함께 사용"),
               ("client", "서버에 연결 — 서버 컴퓨터의 자료를 사용"))
# 화면 · 툴바 → the buttons of the 영상 처리 툴바 (ui/toolbars.py PROCBAR: key, label, tooltip; None = a gap)
PROCBAR = (
    ("op:sharpen", "선명", "선명하게 (누를 때마다 누적) — ▾ 로 약·강"),
    ("adj:gamma", "감마", "감마 조정 — 그래프(입력 → 출력 곡선)를 클릭하거나 끌어서 (어두운 부분 밝게)"),
    ("op:enhance", "향상", "국소 대비 향상 — 미세 혈관·병변 — ▾ 로 평활화·노이즈 감소"),
    ("adj:contrast", "대비", "대비 조정"),
    ("adj:bright", "밝기", "밝기 조정"),
    ("chan:red", "R 필터", "적색 성분만 (다시 누르면 컬러)"),
    ("chan:green", "G 필터", "녹색 성분만 — 흑백 (다시 누르면 컬러)"),
    ("chan:blue", "B 필터", "청색 성분만 (다시 누르면 컬러)"),
    ("negative", "네거티브", "반전 영상"),
    ("flip_v", "상하반전", "위아래 뒤집기"),
    ("flip_h", "좌우반전", "좌우 뒤집기"),
    ("tool:length", "길이", "드래그해서 길이 측정 (px · 망막 각도 · mm)"),
    ("tool:angle", "각도", "세 점 클릭 (가운데 점이 꼭짓점)"),
    ("tool:pin", "병변 핀", "병변 핀 — 클릭한 곳에 핀 — 시계 방향과 유두에서의 거리가 붙습니다 · 핀을 다시 클릭하면 "
                         "지워집니다 (Ctrl+Z: 되돌리기) · 핀을 오른쪽 클릭: 메모 · 지우기 (▾ 메모 · 골라 지우기 · 모두 지우기 · "
                         "되돌리기) · 3D 안구에도 같은 핀이 보입니다"),
    # 0.13.43: 샘플 — 질환 샘플과 비교; 광각 비교 — on the photo itself
    ("samples", "샘플", "샘플 — 환자 사진과 질환 샘플 사진을 나란히 (Ctrl+D): 왼쪽은 보고 있는 환자 사진, 오른쪽은 고른 질환의 "
                      "실제 샘플 사진과 설명"),
    ("wide_compare", "광각 비교", "광각 비교 — 보고 있는 초광각 사진 위에서: 일반 안저카메라(45°)가 찍는 범위만 보였다가 "
                              "이 장비의 범위로 넓어집니다 (노란 선 = 45° · 다시 누르면 끝 · 초광각 사진에서만)"),
    # 0.13.66: 박리 3D — the detached retina lifted, straight from the photo looked at (▾ which of the two ways);
    # 0.13.72 · 0.13.74 (the page): 전체 안저 입체 on the photo itself, where it is shown — pressed again, the flat photo
    ("rd3d", "박리 3D", "박리 3D (추정) — 보고 있는 사진의 망막박리를 입체로: 누르면 마지막에 고른 방식으로 보입니다 "
                       "(▾ 로 고르기)\n· 전체 안저 입체: 보고 있는 화면에서 바로 — 사진 전체를 돌려 보기 · 적청 안경 · 단면 "
                       "(다시 누르면 평면 사진)\n· 안구 모형: 3D 안구 안에서 들뜬 망막\n"
                       "높이는 사진에서 추정한 값입니다 — 설명용 · 참고용"),
    ("undo", "실행취소", "마지막 처리 되돌리기 (Ctrl+Z) — 병변 핀을 그 뒤에 바꿨으면 핀부터 (지운 핀 되살리기)"),
    ("original", "원본", "모든 처리·조정·측정 해제"),
    None,
    ("chan:redfree", "Red-free", "레드프리 — 녹색 + RNFL 강화 0.9: 신경섬유층·혈관·출혈 "
                                 "(녹내장 분석 → 그린 필터 탭의 레드프리와 같음 · 다시 누르면 컬러)"),
    ("auto", "자동대비", "밝기 범위 자동 맞춤"),
    ("rot_cw", "회전", "오른쪽으로 90° — ▾ 로 왼쪽"),
    ("tool:text", "글자", "클릭한 곳에 글자 입력 (▾ 화살표)"),
)
PROCBAR_KEYS = tuple(spec[0] for spec in PROCBAR if spec is not None)

BOOLS = ("watch_on_startup", "auto_detect", "multi_view", "pseudo_af", "thumb_date", "thumb_kind",
         "check_updates", "mwl_own_station", "dicom_jpeg")
TEXTS = ("clinic_name", "clinic_info", "export_name", "export_dir")
# 내보내기 (사진 오른쪽 클릭 → 내보내기, 0.13.41): the format (exportphoto.FORMATS)
EXPORT_FORMATS = tuple((k, f[0]) for k, f in exportphoto.FORMATS.items())
CHOICES = {"opengl": OPENGL, "start_window": START_WINDOWS, "open_view": OPEN_VIEWS, "open_book": OPEN_BOOKS,
           "disc3d_method": DISC3D_METHODS, "disc3d_stereo_method": DISC3D_STEREO_METHODS,
           "date_order": DATE_ORDER_LABELS, "dicom_sop": DICOM_SOPS, "export_format": EXPORT_FORMATS}
DICOM_FIELDS = ("dicom_ae", "pacs_host", "pacs_port", "pacs_ae", "mwl_host", "mwl_port", "mwl_ae", "mwl_modality",
                "mwl_own_station", "dicom_charset", "dicom_sop", "dicom_jpeg", "dicom_institution")
ON_SERVER = "서버 컴퓨터의 뷰어 프로그램에서 바꿀 수 있습니다"
LOGO = "clinic_logo.png"                          # a logo sent from a browser, kept with the settings


def _say(*lines) -> str:
    return " ".join(x for x in lines if x)


# =============================================================================================================
# 설정
# =============================================================================================================
def _share_info(req) -> dict:
    """설정 → 공유, to be read (the 접속 암호 masked): what the dialog shows."""
    from .. import share

    s = req.settings
    port = getattr(req.server, "port", None) or s.share_port
    addr = f"{share.lan_address()}:{port}"
    if s.share_mode == share.MODE_CLIENT:
        text = ("이 컴퓨터는 서버 컴퓨터의 환자와 사진을 보여 줍니다. 편집한 내용(환자 정보 · 메모 · 몽타주 …)은 서버에 "
                "저장되고, 사진 자동 가져오기는 서버 컴퓨터가 합니다.")
    else:
        text = ("사진과 데이터베이스는 서버 컴퓨터에만 저장됩니다. 다른 컴퓨터는\n"
                f" · 뷰어: 설정 → 공유 → '서버에 연결' → [서버 찾기] (또는 서버 주소 {addr})\n"
                f" · 웹 브라우저: 주소창에 http://{addr}\n"
                "로 접속합니다. 서버 컴퓨터의 뷰어가 켜져 있는 동안 접속할 수 있습니다. 병원 안 네트워크에서만 쓰세요.")
    return {"mode": s.share_mode, "port": int(port), "server_url": s.server_url, "address": addr,
            "key": "●●●●●●" if s.share_key else "", "text": text,
            "note": f"웹 화면을 보내 주는 서버의 설정이라 여기서는 바꾸지 않습니다 — {ON_SERVER}."}


@action("admin", "settings")
def settings(req):
    """설정: every tab of the dialog — the values, and what can be chosen."""
    s = req.settings
    values = {k: getattr(s, k) for k in BOOLS + TEXTS + tuple(CHOICES) + DICOM_FIELDS}
    values.update(inbox_dir=str(s.inbox), stable_seconds=s.stable_seconds, rescan_seconds=s.rescan_seconds,
                  clinic_logo=s.clinic_logo, hidden_tools=list(s.hidden_tools or ()),
                  custom_filename_patterns=list(s.custom_filename_patterns),
                  custom_sidecar_keys=list(s.custom_sidecar_keys),
                  open_view="odos" if s.open_view == "odos" else "grid",
                  open_book="all" if s.open_book == "all" else "latest")
    from .. import dicomnet

    return {
        "values": values,
        "watch_folders": [_folder_dict(f) for f in s.watch_folders],
        "library": str(s.library),
        "library_note": f"라이브러리 폴더는 웹 화면에서 바꾸지 않습니다 — {ON_SERVER} (다시 시작하면 적용).",
        "share": _share_info(req),
        "choices": {**{k: [list(x) for x in v] for k, v in CHOICES.items()},
                    "profiles": [["auto", "자동 감지"]] + [[k, p.name] for k, p in profiles.PROFILES.items()],
                    "test_profiles": [[k, p.name] for k, p in profiles.PROFILES.items()],
                    "actions": [[a, ACTION_LABELS[a]] for a in ACTIONS],
                    "share_modes": [list(x) for x in SHARE_MODES],
                    "charsets": [list(x) for x in dicomnet.CHARSETS],
                    "procbar": [list(x) if x else None for x in PROCBAR]},
        "profiles_text": "\n\n".join(
            f"[{p.name}]\n  화각 {p.fov_deg:g}° ({'안구 중심각' if p.fov_type == 'internal' else '외부각(동공)'}), "
            f"투영: {p.projection}\n  {p.notes}" for p in profiles.PROFILES.values()),
        "server_screen": "서버 컴퓨터의 뷰어 화면에 쓰이는 설정입니다 — 이 웹 화면은 바뀌지 않습니다.",
    }


def _folder_dict(f: WatchFolder) -> dict:
    return {"path": f.path, "profile": f.profile, "recursive": f.recursive, "action": f.action,
            "polling": f.polling, "enabled": f.enabled}


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path)).rstrip("\\/")


@action("admin", "check_folder")
def check_folder(req):
    """A folder typed on the page: is it there on the server, and the camera and 폴링 the dialog would guess for
    it (SettingsDialog._add_folder)."""
    from ..watcher import is_network_path

    path = req.str("path").strip()
    if not path:
        return {"ok": False, "text": ""}
    low = path.lower()
    profile = ("reticam" if "reticam" in low or "레티캠" in path else
               "apollo" if "patientcapture" in low or "microclear" in low else profiles.AUTO)
    ok = os.path.isdir(path)
    return {"ok": ok, "profile": profile, "polling": is_network_path(path),
            "text": "" if ok else "서버 컴퓨터에서 이 폴더를 찾을 수 없습니다"}


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).lower() in ("1", "true", "yes", "on")


def _number(v, lo, hi, default, kind=float):
    try:
        x = kind(float(v))
    except (TypeError, ValueError):
        return default
    if x != x:                                   # NaN
        return default
    return min(max(x, lo), hi)


def _lines(v) -> list[str]:
    if isinstance(v, str):
        v = v.splitlines()
    if not isinstance(v, list):
        return []
    return [str(x) for x in v if isinstance(x, (str, int, float)) and str(x).strip()]


def _choice(name: str, v, default):
    keys = [k for k, _ in CHOICES[name]]
    return v if v in keys else default


def _apply_dicom(s, body: dict) -> None:
    """설정 → DICOM as typed (SettingsDialog._apply_dicom)."""
    from .. import dicomnet

    def text(k, n=64):
        return str(body.get(k) or "").strip()[:n]

    def port(k):
        return int(_number(body.get(k), 1, 65535, 104, int))

    s.dicom_ae = text("dicom_ae", 16).upper() or "FUNDUSVIEWER"
    s.pacs_host, s.pacs_port, s.pacs_ae = text("pacs_host", 255), port("pacs_port"), text("pacs_ae", 16)
    s.mwl_host, s.mwl_port, s.mwl_ae = text("mwl_host", 255), port("mwl_port"), text("mwl_ae", 16)
    s.mwl_modality = text("mwl_modality", 16).upper()
    s.mwl_own_station = _bool(body.get("mwl_own_station"))
    charset = body.get("dicom_charset")
    s.dicom_charset = charset if charset in dict(dicomnet.CHARSETS) else dicomnet.CHARSET_KOREAN
    s.dicom_sop = _choice("dicom_sop", body.get("dicom_sop"), "op")
    s.dicom_jpeg = _bool(body.get("dicom_jpeg", True))
    s.dicom_institution = text("dicom_institution", 64)


def _folders_of(body: dict, old: list[WatchFolder]) -> list[WatchFolder]:
    """감시 폴더 as typed: rows without a folder are left out (as the dialog leaves them); a folder that is new
    must be there on the server — one already on the list may be away for now (a NAS switched off)."""
    known = {_key(f.path) for f in old}
    rows = body.get("watch_folders")
    out: list[WatchFolder] = []
    for d in rows if isinstance(rows, list) else []:
        if not isinstance(d, dict):
            continue
        path = str(d.get("path") or "").strip()
        if not path:
            continue
        if _key(path) not in known and not os.path.isdir(path):
            raise EditError(f"감시 폴더를 서버 컴퓨터에서 찾을 수 없습니다: {path} — 서버 컴퓨터에서 보이는 폴더 경로를 "
                            "적으세요 (예: D:\\reticam, \\\\장비IP\\D\\reticam)")
        prof = d.get("profile")
        act = d.get("action")
        out.append(WatchFolder(path=path, profile=prof if prof in profiles.PROFILES or prof == profiles.AUTO else "auto",
                               recursive=_bool(d.get("recursive", True)), action=act if act in ACTIONS else "copy",
                               polling=_bool(d.get("polling")), enabled=_bool(d.get("enabled", True))))
    return out


@action("admin", "save_settings", method="POST")
def save_settings(req):
    """설정 → 확인: everything checked first (nothing changes when a value is wrong), then set, then applied by the
    program running the server as its own dialog applies them (``settings`` hook) — saved here when nobody
    listens. 라이브러리 and 공유 are not changed from a browser (see the module's words)."""
    from ..importer import configure_reading

    body = req.json if isinstance(req.json, dict) else {}
    s = req.settings
    old = settings_snapshot(s)
    old["web"] = True
    old["view"] = bool(s.multi_view) and s.open_view != "odos"     # (the window's _grid_mode: opens on 16장 보기)
    # -- checked
    folders = _folders_of(body, list(s.watch_folders))
    inbox = str(body.get("inbox_dir", str(s.inbox)) or "").strip()
    msg = autosetup.inbox_problem(inbox, str(s.library))
    if msg:
        raise EditError(msg.replace("\n", " "))
    logo = str(body.get("clinic_logo", s.clinic_logo) or "").strip()
    if logo and not os.path.isfile(logo):
        raise EditError(f"로고 그림 파일을 서버 컴퓨터에서 찾을 수 없습니다: {logo}")
    opengl_before = s.opengl
    # -- set (SettingsDialog.apply)
    s.watch_folders = folders
    s.inbox_dir = inbox
    s.stable_seconds = round(_number(body.get("stable_seconds"), 0.2, 30, s.stable_seconds), 2)
    s.rescan_seconds = int(_number(body.get("rescan_seconds"), 0, 3600, s.rescan_seconds, int))
    for k in BOOLS:
        if k in body and k not in DICOM_FIELDS:
            setattr(s, k, _bool(body[k]))
    for k in TEXTS:
        if k in body:
            setattr(s, k, str(body[k] or "").strip()[:400 if k == "export_dir" else 200])
    s.clinic_logo = logo
    for k in CHOICES:
        if k in body and k not in DICOM_FIELDS:
            setattr(s, k, _choice(k, body[k], getattr(s, k)))
    if "hidden_tools" in body:
        hidden = body["hidden_tools"] if isinstance(body["hidden_tools"], list) else []
        s.hidden_tools = [k for k in PROCBAR_KEYS if k in hidden]
    if "custom_filename_patterns" in body:
        s.custom_filename_patterns = [p for p in _lines(body["custom_filename_patterns"])]
    if "custom_sidecar_keys" in body:
        s.custom_sidecar_keys = [p.strip() for p in _lines(body["custom_sidecar_keys"])]
    if any(k in body for k in DICOM_FIELDS):
        _apply_dicom(s, {**{k: getattr(s, k) for k in DICOM_FIELDS}, **body})
    # -- what _settings_applied does to the folders, done here too (once is all it takes — the window doing it
    # again changes nothing): removed folders are not added back by 장비 폴더 자동 찾기, [지금 장비 폴더 다시 찾기],
    # and the old 가져오기 폴더's place on the list goes to the new one
    redetect = _bool(body.get("redetect"))
    if redetect:
        s.ignored_auto_folders = []
    autosetup.remember_removed(s, old["watch"])
    added = autosetup.apply(s, autosetup.detect(), force=True) if redetect else []
    notes = []
    try:
        if autosetup.change_inbox(s, old["inbox"]) is not None:
            notes.append(f"가져오기 폴더: {s.inbox} — 넣은 사진을 바로 가져옵니다")
    except OSError as e:
        notes.append(f"가져오기 폴더를 만들 수 없습니다: {e}")
    if redetect:
        notes.append(f"장비 폴더 {len(added)}개를 감시 목록에 더했습니다" if added else "새로 찾은 장비 폴더가 없습니다")
    if s.opengl != opengl_before:
        notes.append("3D 렌더링은 서버 컴퓨터의 뷰어를 다시 시작하면 적용됩니다")
    if not req.hook("settings", old):
        configure_reading(s)
        s.save()
    return {"ok": True, "notes": notes, "watch_folders": [_folder_dict(f) for f in s.watch_folders]}


@action("admin", "test_name", method="ANY")
def test_name(req):
    """파일명 규칙 시험 (SettingsDialog._run_test): what a file name says, with the rules as typed."""
    from ..extract.filename_meta import filename_meta

    name = req.str("name").strip()
    if not name:
        return {"fields": [], "bad": []}
    prof = profiles.get_profile(req.str("profile") or "generic")
    pats = _lines(req.get("patterns") or [])
    good, bad = [], []
    for p in pats:
        try:
            re.compile(p)
            good.append(p)
        except re.error as e:
            bad.append(f"{p} ({e})")
    meta = filename_meta(Path(name if "." in name else name + ".jpg"), good + list(prof.filename_patterns),
                         id_only=prof.id_only_filenames)
    return {"fields": [[FIELD_LABELS[k], str(getattr(meta, k))] for k in META_FIELDS if getattr(meta, k)], "bad": bad}


@action("admin", "test_sidecar", method="ANY")
def test_sidecar(req):
    """정보 파일 키 이름 · 날짜 순서 시험 (SettingsDialog._run_sidecar_test), as typed (not saved yet)."""
    from ..extract.normalize import UNREAD, parse_custom_keys, parse_key_values
    from ..models import ExtractedMeta

    keys, bad = parse_custom_keys(_lines(req.get("keys") or []))
    out = {"bad": list(bad), "fields": [], "unread": [], "tried": False}
    text = req.str("text").strip()
    if text:
        order = _choice("date_order", req.str("order"), "auto")
        meta = ExtractedMeta()
        parse_key_values(text, meta, "test", custom=keys, order=order)
        out["tried"] = True
        out["fields"] = [[FIELD_LABELS[k], str(getattr(meta, k))] for k in META_FIELDS if getattr(meta, k)]
        out["unread"] = [[k, str(v)] for k, v in meta.raw.items() if k.startswith(UNREAD)]
    return out


@action("admin", "logo", method="POST")
def logo(req):
    """병원 로고 (설정 → 일반 → 로고): a picture sent from the browser — the dialog's 찾아보기… picks a file of the
    computer it runs on — kept with the settings on the server; its path goes into the field."""
    from PIL import Image

    if not req.body or len(req.body) > 20 * 1024 * 1024:
        raise EditError("그림 파일을 받지 못했습니다 (20 MB까지)")
    try:
        with Image.open(io.BytesIO(req.body)) as img:
            img.load()
            pic = img.convert("RGBA")
    except Exception:
        raise EditError("그림 파일로 읽을 수 없습니다 — PNG · JPG를 고르세요") from None
    pic.thumbnail((1200, 1200))
    dest = config_dir() / LOGO
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    pic.save(part, "PNG")
    os.replace(part, dest)
    return {"path": str(dest)}


# =============================================================================================================
# DICOM: 연결 시험 · 전송 · 파일 · 워크리스트 (dicomnet.py)
# =============================================================================================================
def _network_error(exc: Exception) -> str:
    from .. import dicomnet

    if isinstance(exc, dicomnet.DicomError):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"[:300]


@action("admin", "dicom_echo", method="POST")
def dicom_echo(req):
    """설정 → DICOM → 연결 시험 (C-ECHO) with what is typed, before 확인 (SettingsDialog._test_dicom)."""
    from .. import dicomnet
    from ..config import Settings

    body = req.json if isinstance(req.json, dict) else {}
    s = Settings()
    _apply_dicom(s, body)
    what = "워크리스트 서버" if body.get("what") == "mwl" else "PACS"
    node = dicomnet.worklist_node(s) if body.get("what") == "mwl" else dicomnet.pacs_node(s)
    if not node.ok:
        return {"ok": False, "text": f"{what}의 서버 주소를 입력하세요 (예: 192.168.0.20)."}
    try:
        dicomnet.echo(s, node, timeout=5)
    except Exception as exc:
        return {"ok": False, "text": f"연결하지 못했습니다 — {what}: {_network_error(exc)}"}
    return {"ok": True, "text": f"연결되었습니다 — {what} {node.label}"}


def _sent_note(row) -> str:
    """"2026-11-21 10:15 전송함" when the photo was sent before (ui/dicom_dialogs.sent_note)."""
    try:
        sent = json.loads(row["meta_json"] or "{}").get("dicom_sent")
    except (ValueError, TypeError):
        sent = None
    if not isinstance(sent, dict) or not sent.get("at"):
        return ""
    return f"{str(sent['at'])[:16].replace('T', ' ')} 전송함"


def _photo_label(row) -> str:
    kind = MODALITY_LABELS.get(row["modality"] or "", row["modality"] or "")
    return " ".join(filter(None, (row["laterality"] or "", kind, f"#{row['id']}")))


def _send_items(db, rows):
    """The photos that can be sent, each with what is sent for it (DicomSendDialog._take): ``(rows, items,
    skipped)`` — photos of nobody (미분류) are never sent."""
    from .. import dicomnet

    out_rows, items, skipped, patients = [], [], 0, {}
    for row in rows:
        ref = row["patient_ref"]
        if ref is not None and ref not in patients:
            patients[ref] = db.get_patient(ref)
        patient = patients.get(ref) if ref is not None else None
        if patient is None:
            skipped += 1
            continue
        order = dicomnet.order_of(db.order_for(patient["patient_id"], row["exam_date"] or ""))
        items.append(dicomnet.item_of(row, patient, order, _photo_label(row), path=""))
        out_rows.append(row)
    return out_rows, items, skipped


@action("admin", "dicom_items")
def dicom_items(req):
    """DICOM 전송 window: the photos ``ids`` as its table lists them, and what it says above and below."""
    from .. import dicomnet

    rows, items, skipped = _send_items(req.db, req.rows("ids"))
    node = dicomnet.pacs_node(req.settings)
    table = []
    for row, item in zip(rows, items):
        order = item.order
        table.append({"id": row["id"], "photo": item.label, "patient": " ".join(filter(None, (item.patient_id, item.name))),
                      "date": item.exam_date or "날짜 없음", "accession": order.accession if order else "",
                      "accession_tip": (f"워크리스트의 검사: {order.description or order.accession}" if order else
                                        "워크리스트에서 연 검사가 없습니다 — 환자 ID와 검사일로 전송됩니다"),
                      "state": _sent_note(row)})
    n = len(table)
    if not node.ok:
        head, tone = "PACS가 설정되지 않았습니다 — 설정 → DICOM 에서 서버 주소 · 포트 · AE Title을 입력하세요.", "warn"
    elif not n:
        head, tone = "전송할 사진이 없습니다.", ""
    else:
        head, tone = f"사진 {n}장을 {node.label} 로 전송합니다 (이 프로그램의 AE Title: {dicomnet.own_ae(req.settings)}).", ""
    notes = []
    if skipped:
        notes.append(f"환자가 지정되지 않은 사진 {skipped}장은 전송하지 않습니다 (미분류).")
    again = sum(1 for r in rows if _sent_note(r))
    if again:
        notes.append(f"이미 전송한 사진 {again}장은 다시 보내도 PACS에 한 장으로 남습니다.")
    return {"rows": table, "head": head, "tone": tone, "notes": notes, "can_send": node.ok and n > 0,
            "skipped": skipped}


# -- long work on a thread of the server ----------------------------------------------------------------------
class _Job:
    """DICOM 전송 · 사진 파일 백업 on a thread: how far it got (the page asks), and [중지]."""

    def __init__(self, kind: str):
        self.id = uuid.uuid4().hex
        self.kind = kind
        self.stop = threading.Event()
        self.at = time.time()
        self.done = 0
        self.of = 0
        self.states: dict[int, list] = {}            # DICOM: photo id -> [text, tone]
        self.text = ""                               # what is on its way now
        self.finished = False
        self.head = ""
        self.tone = ""
        self.again = False                           # DICOM: [다시 전송] makes sense

    def answer(self) -> dict:
        return {"job": self.id, "done": self.done, "of": self.of, "states": {str(k): v for k, v in self.states.items()},
                "text": self.text, "finished": self.finished, "head": self.head, "tone": self.tone, "again": self.again}


_JOBS: dict[str, _Job] = {}
_JOBS_LOCK = threading.Lock()
JOB_KEEP = 3600                                  # seconds a finished job is still answered


def _new_job(kind: str) -> _Job:
    job = _Job(kind)
    with _JOBS_LOCK:
        for k in [k for k, j in _JOBS.items() if j.finished and time.time() - j.at > JOB_KEEP]:
            del _JOBS[k]
        if kind == "photo" and any(j.kind == kind and not j.finished for j in _JOBS.values()):
            raise EditError("사진 파일 백업이 이미 진행 중입니다 — 끝난 뒤에 다시 하세요")
        _JOBS[job.id] = job
    return job


def _job_of(req, kind: str) -> _Job:
    job = _JOBS.get(req.str("job"))
    if job is None or job.kind != kind:
        raise LookupError("job")
    return job


def _told(server) -> None:
    """The library changed on a thread of ours: the server's window (and the other computers) are told."""
    fn = getattr(server, "on_change", None)
    if fn is not None:
        try:
            fn()
        except Exception:
            pass


@action("admin", "dicom_send", method="POST")
def dicom_send(req):
    """[전송]: the photos ``ids`` to the PACS over one association, on a thread (DicomSendDialog.start · _run);
    ``dicom_job`` says how far it got."""
    from .. import dicomnet

    rows, items, _ = _send_items(req.db, req.rows("ids"))
    if not items:
        raise EditError("전송할 사진이 없습니다 — 환자를 열고 사진을 고르세요")
    node = dicomnet.pacs_node(req.settings)
    if not node.ok:
        raise EditError("PACS가 설정되지 않았습니다 — 설정 → DICOM 에서 서버 주소 · 포트 · AE Title을 입력하세요.")
    job = _new_job("dicom")
    job.of = len(items)
    job.states = {row["id"]: ["대기 중", "dim"] for row in rows}
    threading.Thread(target=_send_run, args=(job, req.db, req.settings, req.server, rows, items, req.activity),
                     name="fundus-web-dicom", daemon=True).start()
    return job.answer()


def _send_run(job: _Job, db, settings, server, rows, items, log=None) -> None:
    from .. import dicomnet

    node = dicomnet.pacs_node(settings)
    sent = 0

    def progress(done, of, result) -> None:
        nonlocal sent
        if result is None:                       # photo number ``done`` is on its way
            if done < len(rows):
                job.states[rows[done]["id"]] = ["전송 중…", "accent"]
                job.text = items[done].label
            return
        job.done = done
        row = rows[done - 1]
        if result.ok:
            job.states[row["id"]] = ["전송됨" + (f" ({result.message})" if result.message else ""), "ok"]
            _remember(db, row["id"], node, result)
            sent += 1
        else:
            job.states[row["id"]] = [f"실패 — {result.message}", "bad"]

    try:
        for item, row in zip(items, rows):
            path = row["file_path"] or ""
            if not (path and os.path.isfile(path)) and row["original_path"]:
                path = row["original_path"]
            item.path = path
        results, error = dicomnet.send(settings, items, progress, job.stop.is_set), ""
    except Exception as exc:                         # the connection, the network library …
        results, error = None, _network_error(exc)
    try:
        if results is None:
            for row in rows:
                job.states[row["id"]] = ["전송하지 못함", "dim"]
            job.head, job.tone, job.again = f"전송하지 못했습니다 — {error}", "bad", True
            db.log("error", f"DICOM 전송 실패 ({node.label}) — {error}")
            return
        ok = sum(1 for r in results if r.ok)
        failed = len(results) - ok
        left = len(rows) - len(results)          # stopped before these
        for row in rows[len(results):]:
            job.states[row["id"]] = ["보내지 않음 (중지)", "dim"]
        job.head = f"{ok}장을 전송했습니다 — {node.label}" + (f" · 실패 {failed}장" if failed else "") + \
            (f" · 중지 {left}장" if left else "")
        job.tone = "bad" if failed else "ok"
        job.again = bool(failed or left)
        db.log("error" if failed else "info", f"DICOM 전송 ({node.label}) — {ok}장" + (f", 실패 {failed}장" if failed else ""))
        if sent and log is not None:                 # 작업 기록 (main_window.dicom_send)
            log("DICOM 전송", rows[0], sent, f"실패 {failed}장" if failed else "")
    finally:
        job.finished, job.text, job.at = True, "", time.time()
        if sent:
            _told(server)


def _remember(db, image_id: int, node, result) -> None:
    """With the photo: when and where to it was sent (DicomSendDialog._remember)."""
    row = db.get_image(image_id)
    if row is None:
        return
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except (ValueError, TypeError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    meta["dicom_sent"] = {"at": datetime.now().isoformat(timespec="seconds"), "to": node.label,
                          "sop_uid": result.sop_uid}
    db.update_image(image_id, meta_json=meta)


@action("admin", "dicom_job")
def dicom_job(req):
    return _job_of(req, "dicom").answer()


@action("admin", "dicom_stop", method="POST")
def dicom_stop(req):
    """[중지]: the photo on its way is finished, no more."""
    job = _job_of(req, "dicom")
    job.stop.set()
    return job.answer()


@action("admin", "dicom_file")
def dicom_file(req):
    """DICOM (PACS) → 보고 있는 사진을 DICOM 파일로 저장: the file that would be sent (main_window.save_dicom_file)."""
    from .. import dicomnet

    row = req.row("id")
    patient = req.db.get_patient(row["patient_ref"]) if row["patient_ref"] else None
    if patient is None:
        raise EditError("환자가 지정되지 않은 사진입니다 — 먼저 환자를 지정하세요 (정보 수정)")
    order = dicomnet.order_of(req.db.order_for(patient["patient_id"], row["exam_date"] or ""))
    item = dicomnet.item_of(row, patient, order)
    if not (item.path and os.path.isfile(item.path)) and row["original_path"]:
        item.path = row["original_path"]
    stem = Path(row["original_path"] or row["file_path"] or f"photo_{row['id']}").stem
    try:
        with tempfile.TemporaryDirectory(prefix="fundus-dicom-") as tmp:
            data = dicomnet.save_dicom(item, req.settings, Path(tmp) / "photo.dcm").read_bytes()
    except Exception as exc:
        raise EditError(f"DICOM 파일로 저장하지 못했습니다 — {_network_error(exc)}") from None
    return Reply.file(data, "application/dicom", f"{stem}.dcm")


SEX_TEXT = {"M": "남", "F": "여", "O": "기타"}


def _order_state(db, o) -> tuple[str, str]:
    """워크리스트 → 상태 (WorklistDialog._state): a new patient, one registered (photos of the day), a name that
    differs."""
    if not o.patient_id:
        return "환자 ID 없음", "warn"
    row = db.find_patient(o.patient_id)
    if row is None:
        return "새 환자", "ok"
    n = sum(1 for r in db.images_for_patient(row["id"]) if r["exam_date"] == o.date)
    text = f"등록된 환자 · 이 날 사진 {n}장" if n else "등록된 환자"
    have, read = (row["name"] or "").replace(" ", ""), o.name.replace(" ", "")
    if have and read and have != read:
        return f"{text} · 이름이 다릅니다 (등록: {row['name']})", "warn"
    return text, ""


@action("admin", "worklist")
def worklist(req):
    """워크리스트: the orders of a day on the worklist server (WorklistDialog.refresh · _ask · _on_answer)."""
    from .. import dicomnet

    day = req.str("day") or date.today().isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise ValueError("day")
    node = dicomnet.worklist_node(req.settings)
    if not node.ok:
        return {"configured": False, "orders": [], "tone": "warn",
                "text": "워크리스트 서버가 설정되지 않았습니다 — 설정 → DICOM 에서 서버 주소 · 포트 · AE Title을 입력하세요."}
    try:
        orders = dicomnet.find_worklist(req.settings, day)
    except Exception as exc:
        return {"configured": True, "orders": [], "tone": "bad",
                "text": f"워크리스트를 읽지 못했습니다 — {_network_error(exc)}", "node": node.label}
    out = []
    for o in orders:
        state, tone = _order_state(req.db, o)
        out.append({**o.as_dict(), "sex_text": SEX_TEXT.get(o.sex, ""), "state": state, "tone": tone})
    modality = (req.settings.mwl_modality or "").strip().upper()
    what = f" ({modality})" if modality else ""
    text = (f"{day} 예약 검사{what} {len(orders)}건 — {datetime.now():%H:%M:%S} 조회" if orders
            else f"{day}에 예약된 검사{what}가 없습니다.")
    return {"configured": True, "orders": out, "text": text, "tone": "", "node": node.label}


@action("admin", "worklist_open", method="POST", write=True)
def worklist_open(req):
    """[환자 열기]: the patient of the order — registered now if new — and the order kept for that patient and day,
    so the photos of that day are sent under it (WorklistDialog.register)."""
    from .. import dicomnet
    from ..models import ExtractedMeta

    data = req.get("order")
    o = dicomnet.Order.from_dict({k: str(v) for k, v in data.items() if isinstance(v, (str, int, float))}
                                 if isinstance(data, dict) else None)
    if o is None or not o.patient_id.strip():
        raise EditError("환자 ID가 없는 검사입니다")
    ref = req.db.upsert_patient(ExtractedMeta(patient_id=o.patient_id, name=o.name or None,
                                              birth_date=o.birth_date or None, sex=o.sex or None))
    if ref is None:
        raise EditError("환자를 등록하지 못했습니다")
    req.db.save_order(o.as_dict())
    req.db.log("info", f"워크리스트 — {o.patient_id} {o.name} ({o.date} {o.accession})".rstrip())
    n = len(req.db.images_for_patient(ref))
    return {"ref": ref, "photos": n,
            "text": "" if n else (f"워크리스트 환자: {o.patient_id} {o.name or ''} — 아직 사진이 없습니다. "
                                  "[사진 가져오기]로 넣는 사진은 이 환자로 지정할 수 있습니다")}


# =============================================================================================================
# 가져오기 실패 목록 · 가져오기 기록 · 감시 폴더 지금 검사
# =============================================================================================================
@action("admin", "failed")
def failed(req):
    """가져오기 실패 목록 (FailedImportsDialog.fill): when, which file, why."""
    rows = [{"when": (r["seen_at"] or "").replace("T", " ")[:16], "name": Path(r["path"]).name, "path": r["path"],
             "folder": str(Path(r["path"]).parent), "message": r["message"] or ""} for r in req.db.failed_files()]
    text = (f"가져오지 못한 사진 {len(rows)}장 — 장비가 파일을 다 쓰기 전에 읽었거나, 환자 정보를 읽지 못한 경우가 "
            "많습니다. [다시 시도]로 다시 가져옵니다." if rows else "가져오지 못한 사진이 없습니다.")
    return {"rows": rows, "text": text}


def _failed_paths(req) -> list[str]:
    """The files asked for, among those on the list (only those: a browser never names another file of the
    server to be read) — none asked: all of them."""
    listed = [r["path"] for r in req.db.failed_files()]
    asked = req.get("paths")
    if not asked:
        return listed
    asked = set(asked) if isinstance(asked, list) else {str(asked)}
    return [p for p in listed if p in asked]


def _folder_for(settings, path: str) -> WatchFolder | None:
    """The watched folder a file lies in — read as that folder says (watcher.ImportService.folder_for)."""
    best, best_len = None, -1
    np_ = os.path.normcase(os.path.abspath(path))
    for f in settings.watch_folders:
        root = os.path.normcase(os.path.abspath(f.path))
        if (np_ == root or np_.startswith(root.rstrip("\\/") + os.sep)) and len(root) > best_len:
            best, best_len = f, len(root)
    return best


@action("admin", "failed_retry", method="POST", write=True)
def failed_retry(req):
    """[다시 시도]: the files picked (none: all) imported again (main_window._retry_failed), on a thread — what comes
    of them is in the list (and on the screen) when it is done."""
    paths = _failed_paths(req)
    for p in paths:
        req.db.forget_failed(p)
    files = [p for p in paths if os.path.isfile(p)]
    importer = getattr(req.web, "importer", None)
    if files and importer is not None:
        threading.Thread(target=_retry_run, args=(importer, req.settings, req.server, files),
                         name="fundus-web-retry", daemon=True).start()
    return {"n": len(files), "text": f"가져오기를 다시 시도합니다 — {len(files)}장"}


def _retry_run(importer, settings, server, files) -> None:
    import contextlib

    lock = getattr(server, "_import_lock", None) or contextlib.nullcontext()
    for p in files:
        try:
            with lock:
                importer.import_file(p, _folder_for(settings, p), force=True, wait=False)
        except Exception:
            pass                                   # (written in the list again by the importer)
    _told(server)


@action("admin", "failed_drop", method="POST", write=True)
def failed_drop(req):
    """[목록에서 빼기]: off the list (the files are not deleted — the next scan of the folder tries again)."""
    if not req.get("paths"):
        raise EditError("목록에서 뺄 파일을 고르세요")
    paths = _failed_paths(req)
    for p in paths:
        req.db.forget_failed(p)
    return {"n": len(paths)}


@action("admin", "import_log")
def import_log(req):
    """가져오기 기록 (파일 → 가져오기 기록): the newest first."""
    return {"rows": [{"at": (r["at"] or "").replace("T", " "), "level": r["level"], "message": r["message"],
                      "path": r["path"] or ""} for r in req.db.recent_logs(300)]}


@action("admin", "scan", method="POST")
def scan(req):
    """감시 폴더 지금 검사 (main_window._scan_now): asked of the program running the server."""
    if not req.hook("scan"):
        raise EditError("감시 폴더 검사는 서버 컴퓨터의 뷰어 프로그램이 합니다 — 지금은 그 프로그램이 답하지 않습니다")
    n = sum(1 for f in req.settings.watch_folders if f.enabled)
    return {"ok": True, "text": f"감시 폴더 {n}개를 검사합니다 — 새 사진은 가져오는 대로 환자 목록에 나옵니다"}


# =============================================================================================================
# 데이터베이스 관리 (dbadmin.py) · 사진 파일 백업 (photobackup.py)
# =============================================================================================================
def _report(req, files: bool) -> dict:
    from .. import dbadmin

    rep = dbadmin.check(req.db, files=files)
    return {"ok": rep.ok, "head": "이상 없음" if rep.ok else "확인이 필요합니다", "lines": rep.lines()}


def _backups(library) -> list[dict]:
    from .. import dbadmin

    out = []
    for b in dbadmin.list_backups(library):
        b = dbadmin.describe(b)
        out.append({"name": b.path.name, "label": b.label, "patients": b.patients, "images": b.images,
                    "size": b.size})
    return out


def _photo_state(settings) -> dict:
    """사진 파일 백업's state line (DatabaseDialog.photo_check): where to, when last, how much is new."""
    from .. import photobackup

    dest = settings.photo_backup_dir
    out = {"dest": dest, "remind": bool(settings.photo_backup_remind), "remind_days": photobackup.REMIND_DAYS,
           "ready": False, "new": 0}
    if not dest:
        out["lines"] = [["아직 백업할 곳을 정하지 않았습니다. 사진은 지금 서버 컴퓨터의 디스크에만 있습니다.", "warn"]]
        return out
    if not os.path.isdir(dest):
        out["lines"] = [[f"백업할 곳이 연결되어 있지 않습니다 — {dest}", "warn"],
                        ["외장 하드를 꽂거나 NAS에 연결한 뒤 다시 여세요.", ""]]
        return out
    p = photobackup.plan(settings.library, dest)
    n = photobackup.days_since(settings.photo_backup_at)
    when = "아직 한 번도 하지 않음" if n is None else ("오늘" if n == 0 else f"{n}일 전")
    late = n is None or n >= photobackup.REMIND_DAYS
    lines = [[f"백업할 곳: {photobackup.target(dest)}", ""],
             [f"마지막 백업: {when}", "warn" if (late and p.new) else "ok"],
             [f"사진 폴더: 파일 {p.total:,}개 · {photobackup.size_text(p.total_bytes)} — "
              + (f"새로 복사할 파일 {p.new:,}개 · {photobackup.size_text(p.new_bytes)}" if p.new
                 else "모두 백업되어 있습니다"), ""]]
    if photobackup.same_disk(settings.library, dest):
        lines.append(["사진 폴더와 같은 디스크입니다 — 디스크가 고장 나면 함께 잃습니다. 다른 디스크를 고르세요.", "warn"])
    out.update(ready=True, new=p.new, lines=lines)
    return out


def _dbadmin_answer(req, files: bool, note: str = "") -> dict:
    from .. import dbadmin

    wanted = dbadmin.pending_restore(req.settings.library)
    out = {"keep": dbadmin.KEEP, "report": _report(req, files), "backups": _backups(req.settings.library),
           "pending": wanted.name if wanted is not None else None, "photo": _photo_state(req.settings),
           "note": note, "findings": [], "folder": str(dbadmin.backup_dir(req.settings.library))}
    if files:                                    # 자가 점검 (the ⚠ of the viewer's status bar), with the files
        from .. import selfcheck

        found = selfcheck.files(req.settings.library, list(req.settings.watch_folders)) + selfcheck.database(req.db)
        out["findings"] = [{"key": f.key, "text": f.text} for f in found]
    return out


@action("admin", "dbadmin")
def dbadmin_state(req):
    """데이터베이스 관리: the check-up (``files``: also whether the photo files are there — [지금 점검]), the
    backups, a 되돌리기 asked for, 사진 파일 백업."""
    return _dbadmin_answer(req, req.bool("files"))


@action("admin", "db_backup", method="POST")
def db_backup(req):
    """[지금 백업] (DatabaseDialog.run_backup)."""
    from .. import dbadmin

    try:
        b = dbadmin.backup(req.db, req.settings.library)
    except Exception as exc:
        raise EditError(f"백업하지 못했습니다 — {exc}") from None
    return _dbadmin_answer(req, False, f"백업했습니다: {b.path.name}")


def _backup_named(library, name: str):
    from .. import dbadmin

    b = next((b for b in dbadmin.list_backups(library) if b.path.name == name), None)
    if b is None:
        raise LookupError("backup")
    return dbadmin.describe(b)


@action("admin", "db_restore", method="POST")
def db_restore(req):
    """[고른 백업으로 되돌리기]: done when the program on the server starts again — the database of now is kept
    beside it, and is among the backups too (DatabaseDialog.ask_restore)."""
    from .. import dbadmin

    b = _backup_named(req.settings.library, req.str("name"))
    if b.patients is None:
        raise EditError("이 백업 파일은 읽을 수 없습니다 (손상되었거나 이 프로그램의 파일이 아님)")
    try:
        dbadmin.backup(req.db, req.settings.library)        # (what there is now, among the backups too)
        dbadmin.request_restore(req.settings.library, b.path)
    except Exception as exc:
        raise EditError(f"되돌리기를 준비하지 못했습니다 — {exc}") from None
    req.db.log("info", f"백업으로 되돌리기 요청 (웹 화면) — {b.path.name}")
    return _dbadmin_answer(req, False, "서버 컴퓨터의 뷰어 프로그램을 다시 시작하면 고른 백업으로 되돌립니다.")


@action("admin", "db_restore_cancel", method="POST")
def db_restore_cancel(req):
    from .. import dbadmin

    dbadmin.cancel_restore(req.settings.library)
    return _dbadmin_answer(req, False, "되돌리기를 취소했습니다.")


@action("admin", "photo_dest", method="POST")
def photo_dest(req):
    """[백업할 곳 정하기]: a folder of the server computer (an external drive, a NAS) — it must be there."""
    folder = req.str("folder").strip()
    if not folder:
        raise EditError("백업할 곳(폴더)을 적으세요 — 서버 컴퓨터의 외장 하드 · NAS 폴더")
    if not os.path.isdir(folder):
        raise EditError(f"서버 컴퓨터에서 이 폴더를 찾을 수 없습니다: {folder} — 외장 하드를 꽂거나 NAS에 연결한 뒤 "
                        "다시 하세요")
    req.settings.photo_backup_dir = folder
    _save(req.settings)
    return {"photo": _photo_state(req.settings)}


@action("admin", "photo_remind", method="POST")
def photo_remind(req):
    req.settings.photo_backup_remind = req.bool("on")
    _save(req.settings)
    return {"photo": _photo_state(req.settings)}


def _save(settings) -> None:
    try:
        settings.save()
    except OSError:
        pass


@action("admin", "photo_backup", method="POST")
def photo_backup(req):
    """[지금 사진 백업] (DatabaseDialog.run_photo_backup), on a thread: ``photo_job`` says how far it got."""
    from .. import photobackup

    s = req.settings
    if not s.photo_backup_dir or not os.path.isdir(s.photo_backup_dir):
        raise EditError("백업할 곳이 연결되어 있지 않습니다 — 외장 하드를 꽂거나 NAS에 연결한 뒤 다시 하세요")
    p = photobackup.plan(s.library, s.photo_backup_dir)
    if not p.new:
        s.photo_backup_at = date.today().isoformat()
        _save(s)
        return {"job": None, "text": "모두 백업되어 있습니다", "photo": _photo_state(s)}
    try:
        free = shutil.disk_usage(s.photo_backup_dir).free
    except OSError:
        free = None
    if free is not None and free < p.new_bytes:
        raise EditError(f"백업할 곳에 빈 공간이 모자랍니다 (필요 {photobackup.size_text(p.new_bytes)} · 남은 공간 "
                        f"{photobackup.size_text(free)}).")
    job = _new_job("photo")
    job.of = p.new
    threading.Thread(target=_photo_run, args=(job, s, p), name="fundus-web-photobackup", daemon=True).start()
    return {"job": job.id, **job.answer()}


def _photo_run(job: _Job, settings, plan) -> None:
    from .. import photobackup

    def step(done, total, name):
        job.done, job.of, job.text = done, total, name
        return not job.stop.is_set()

    try:
        r = photobackup.copy(plan, step)
        if not r.stopped and not r.failed:
            settings.photo_backup_at = date.today().isoformat()
            _save(settings)
        msg = f"{r.copied:,}개 파일 ({photobackup.size_text(r.copied_bytes)})을 복사했습니다."
        if r.stopped:
            msg += " 중간에 멈췄습니다 — 다음에 [지금 사진 백업]을 누르면 이어서 복사합니다."
        if r.failed:
            msg += f" 복사하지 못한 파일 {len(r.failed)}개: " + ", ".join(n for n, _ in r.failed[:5])
        job.head, job.tone = msg, "bad" if r.failed else "ok"
    except Exception as exc:
        job.head, job.tone = f"사진을 복사하지 못했습니다 — {exc}", "bad"
    finally:
        job.finished, job.text, job.at = True, "", time.time()


@action("admin", "photo_job")
def photo_job(req):
    job = _job_of(req, "photo")
    out = job.answer()
    if job.finished:
        out["photo"] = _photo_state(req.settings)
    return out


@action("admin", "photo_stop", method="POST")
def photo_stop(req):
    job = _job_of(req, "photo")
    job.stop.set()
    return job.answer()


# =============================================================================================================
# 카메라 각도 보정 (calibrate.py)
# =============================================================================================================
def _cameras() -> list[list[str]]:
    return [[p.key, p.name] for p in profiles.PROFILES.values() if p.projection == "radial"]


def _calibration(req, key: str, note: str = "") -> dict:
    """What the photos say of the camera's lens (CalibrationDialog.measure)."""
    from .. import calibrate as cal
    from .. import placement

    cams = _cameras()
    if key not in [k for k, _ in cams]:
        raise ValueError("camera")
    prof = profiles.get_profile(key)
    samples = cal.samples_from_rows(cal.all_rows(req.db), prof)
    res = cal.fit_curve(samples, prof.fov_deg, prof.radial_c, fov_type=prof.fov_type, viewpoint=prof.viewpoint)
    out = {"cameras": cams, "camera": key, "can_reset": profiles.lens_curve(key) is not None, "note": note,
           "intro": "사진 한 장에는 크기를 아는 것이 하나 있습니다 — 황반과 시신경 유두 사이(약 4.5 mm, 안구 중심각 "
                    f"{placement.DISC_FOVEA_DEG:g}°). 눈마다 조금씩 다르지만 같은 카메라로 찍은 여러 환자의 중앙값은 "
                    "카메라의 값입니다. 저장된 사진에서 그 값을 구해 사진 중심부의 각도를 맞춥니다. "
                    "사진 가장자리(화각)는 카메라의 값 그대로 둡니다."}
    if res is None:
        out.update(found=False, changed=False, lines=[[
            f"아직 잴 수 없습니다. 황반과 시신경 유두가 모두 표시된 이 카메라의 사진이 {len(samples)}장입니다 — "
            f"{cal.MIN_PHOTOS}장 이상 필요하고, {cal.GOOD_PHOTOS}장 이상이면 믿을 만합니다. 사진이 더 쌓인 뒤 다시 "
            "열어 주세요.", "warn"]])
        return out
    now = "보정한 값" if profiles.lens_curve(key) is not None else "기본값"
    s0 = cal.centre_scale(prof.fov_deg, res.old_c, prof.fov_type, prof.viewpoint)
    s1 = cal.centre_scale(prof.fov_deg, res.c, prof.fov_type, prof.viewpoint)
    lines = [
        [f"사용한 사진 {res.used}장 (황반 · 유두가 있는 {res.total}장 중 — 다른 사진들과 크게 다른 "
         f"{res.total - res.used}장은 뺌, 황반을 손으로 표시한 사진 {res.by_hand}장)", "strong"],
        [f"황반–유두 각도(중앙값): 지금 {res.before_deg:.1f}° → 보정하면 {res.after_deg:.1f}° "
         f"(기준 {placement.DISC_FOVEA_DEG:g}°)", ""],
        [f"사진 사이의 차이 ±{res.spread_deg:.1f}° · 중앙값의 오차 약 ±{res.error_deg:.1f}°", ""],
        [f"렌즈 곡선: 지금 {res.old_c:.3f} ({now}) → {res.c:.3f}", "strong"],
        [f"사진 가장자리는 {prof.fov_deg:g}° 그대로 · 중심부(반지름의 10%까지): {s0:.1f}° → {s1:.1f}°", ""],
    ]
    if res.few:
        lines.append([f"사진이 {res.used}장뿐이라 값이 대략적입니다 — {cal.GOOD_PHOTOS}장 이상 쌓이면 다시 재 보세요.",
                      "warn"])
    if not res.changed:
        lines.append(["지금 값과 같습니다 — 바꿀 것이 없습니다.", ""])
    out.update(found=True, changed=res.changed, c=res.c, lines=lines)
    return out


@action("admin", "calibration")
def calibration(req):
    cams = _cameras()
    return _calibration(req, req.str("camera") or (cams[0][0] if cams else ""))


@action("admin", "calibration_apply", method="POST")
def calibration_apply(req):
    """[적용] · [기본값으로] (CalibrationDialog._store): the lens curve kept in the settings and used from now on by
    every photo — measured again, from the photos, here (never a number sent by the page)."""
    key = req.str("camera")
    if req.bool("reset"):
        c = None
    else:
        res = _calibration(req, key)
        if not res.get("found"):
            raise EditError("아직 잴 수 없습니다 — 사진이 더 쌓인 뒤 다시 하세요")
        c = res["c"]
    curves = dict(req.settings.lens_curves)
    if c is None:
        curves.pop(key, None)
    else:
        curves[key] = c
    req.settings.lens_curves = curves
    _save(req.settings)
    profiles.set_lens_curves(curves)
    req.hook("lens")                              # (the program on the server: the photo on its screen follows)
    return _calibration(req, key, "기본값으로 되돌렸습니다." if c is None else f"렌즈 곡선 {c:.3f}을(를) 적용했습니다.")


# =============================================================================================================
# 진단 파일 (diagnose.py, without its PySide6 line) · 프로그램 정보
# =============================================================================================================
def _about_text(extra: dict | None = None) -> str:
    """diagnose.about — the Qt version only when the program running the server has it loaded already."""
    import platform

    lines = [f"안저 뷰어 {__version__}", f"{platform.system()} {platform.release()} ({platform.version()})",
             f"Python {platform.python_version()} · {platform.machine()}"]
    qt = sys.modules.get("PySide6")
    if qt is not None and getattr(qt, "__version__", None):
        lines.append(f"PySide6 {qt.__version__}")
    lines += [f"{k}: {v}" for k, v in (extra or {}).items() if v not in (None, "")]
    lines.append(f"만든 때: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    return "\n".join(lines) + "\n"


def diagnostics_zip(settings, db, *, logs_from: Path, extra: dict | None = None) -> bytes:
    """diagnose.build, into memory: the same files under the same names."""
    from .. import diagnose, errlog

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("1_프로그램과_컴퓨터.txt", _about_text(extra))
        z.writestr("2_설정.json", diagnose.settings_text(settings))
        z.writestr("3_데이터베이스_점검.txt", diagnose.db_text(db))
        folders = [f"{'사용' if w.enabled else '끔'}  {w.path}  ({w.profile})" for w in settings.watch_folders]
        z.writestr("4_감시_폴더.txt", "\n".join(folders or ["(없음)"]) + "\n")
        for f in errlog.files(logs_from)[:errlog.KEEP_DAYS]:
            try:
                z.write(f, f"오류기록/{f.name}")
            except OSError:
                pass
        z.writestr("읽어보기.txt", "이 파일에 든 것:\n" + "\n".join(f"· {w}" for w in diagnose.WHAT)
                   + f"\n\n{diagnose.NOT_IN}\n")
    return buf.getvalue()


@action("admin", "diagnostics")
def diagnostics(req):
    """진단 파일 만들기 (main_window.make_diagnostics): a zip for a support request — no patient data in it."""
    from .. import diagnose

    data = diagnostics_zip(req.settings, req.db, logs_from=config_dir(),
                           extra={"그래픽": req.settings.opengl, "공유": req.settings.share_mode,
                                  "만든 곳": "웹 화면 (서버 컴퓨터의 자료)"})
    return Reply.file(data, "application/zip", diagnose.file_name())


@action("admin", "about")
def about(req):
    """프로그램 정보 · 진단 파일 창의 말 · 마우스 · 단축키에 들어가는 가져오기 폴더."""
    from .. import diagnose, share

    port = getattr(req.server, "port", None) or req.settings.share_port
    return {"title": APP_TITLE, "version": __version__,
            "text": "SYSEYE RetiCam 3100 Plus 등 안저 카메라 사진을 자동으로 가져와 보는 뷰어입니다.",
            "server": f"http://{share.lan_address()}:{port}", "inbox": str(req.settings.inbox),
            "what": list(diagnose.WHAT), "not_in": diagnose.NOT_IN, "file": diagnose.file_name()}
