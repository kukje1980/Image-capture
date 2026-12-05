"""스테레오 보기 · 청구용 한 장 (디스크 2장) on the web page — the viewer's ``ui/glaucoma_dialog.py``
(``StereoTab``) and ``ui/disc_pair.py`` (``DiscPairDialog``), answered with the same Qt-free code
(``glaucoma.py``, ``discpair.py``), so a picture reads the same in the browser as in the viewer.

스테레오 보기: two photos of one disc, each cut around its disc to the same retinal field (or whole),
registered — 자동 맞춤 (a turn, a size and a shift from matched vessel points), 좌우 · 상하 by hand, a 기준점
where the two lie exactly on each other — and shown as 위글 (the page alternates the two pictures), 평행 ·
교차 (side by side), 적청 (red–cyan) or 깊이 지도 (the disparity). The page holds the alignment (angle,
scale, dx, dy) and asks for every picture with it; here only a few cut frames are kept.

청구용 한 장: the two discs on a white sheet (보험 청구용). The panels are cut here (``discpair.panel``); the
page lays the sheet out with the numbers of :func:`sheet_layout` (``disc_pair.render_sheet``'s) — its own
fonts write the Korean — and sends it back to be kept in the patient's record.

What only the viewer's Qt widgets held is written out again here, with the same names and numbers:
``main_window._disc_source`` · ``_glaucoma_eye`` · ``_glaucoma_photo`` · ``_save_glaucoma`` ·
``_build_disc_pair`` · ``_save_disc_pair``, ``StereoTab`` (frame, set_offset, auto_align, set_reference,
compose) and ``render_sheet``'s layout.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import quote

import numpy as np
from PIL import Image

from .. import APP_TITLE, discpair, imaging, measure, photos
from .. import glaucoma as G
from ..edits import EditError
from ..importer import safe_component
from ..models import MODALITY_LABELS
from ..profiles import get_profile
from . import Reply, action

# -- the viewer's words and numbers (glaucoma_dialog.py, main_window.py, disc_pair.py) ----------------
NEED_TWO = ("사진 두 장을 고르세요.\n\n사진 목록에서 같은 눈의 사진 두 장을 차례로 클릭해 고른 뒤 (몽타주처럼) "
            "[Glaucoma] 또는 [Glaucoma] ▾ 스테레오 보기를 누르세요.")
NEED_SAME_EYE = "같은 눈(OD 또는 OS)이 확인된 사진 두 장이 필요합니다.\n다른 눈이나 눈 미상 사진은 한 장씩 분석하세요."
GONE = "사진이 삭제되었습니다. 다시 선택하세요."
NO_PATIENT = "여러 사진을 비교하려면 먼저 환자를 지정하세요."
TWO_PATIENTS = "서로 다른 환자의 사진입니다."
UNASSIGNED = "미분류 사진은 쓸 수 없습니다.\n먼저 사진 정보 수정 · 환자 지정으로 환자를 지정하세요."
NOT_ANALYSED = ("anterior", "disc", "glaucoma")        # pictures that are no photo of the fundus to analyse

# what a pair tab shows of each photo: (key, label, width in disc diameters — 0: the whole photo)
REGIONS = (("disc", "유두 주변", 5.0), ("wide", "넓게", 10.0), ("full", "사진 전체", 0.0))
PAIR_PX = 720            # side of a disc-centred crop in the pair tabs
LIMIT_X, LIMIT_Y = 60.0, 40.0    # StereoTab: 좌우 · 상하 (px)
ST_MODES = [("wiggle", "위글", "두 장 번갈아 · 누른 곳 = 기준점"),
            ("sbs", "평행", "평행법 · 입체경"),
            ("cross", "교차", "교차법"),
            ("ana", "적청", "적청 안경 · 누른 곳 = 기준점"),
            ("depth", "깊이", "파랑 = 깊음 · 빨강 = 솟음 · 누른 곳 단면")]
ST_NAMES = {"wiggle": "위글", "sbs": "나란히(평행)", "cross": "나란히(교차)", "ana": "적청", "depth": "깊이 지도"}
WIGGLE_HZ = (1, 10, 5)   # 위글 속도: lowest, highest, at first (Hz)

# 청구용 한 장 (disc_pair.py)
TITLE = "시신경 유두 사진 (Optic Disc Photographs)"
INK, MUTED, RULE = (20, 24, 28), (92, 100, 108), (176, 182, 188)
SEX_LABEL = {"M": "남", "F": "여", "O": "기타"}             # patient_list.SEX_LABEL
CHANNELS = ("rgb", "red", "green", "blue", "redfree")


def _px(v: float) -> str:
    return f"{v:+.1f} px".replace(".0 px", " px")


def age_on(birth: str | None, on: str | None = None) -> int | None:
    """patient_list.age_on."""
    try:
        b = date.fromisoformat(birth)
        d = date.fromisoformat(on) if on else date.today()
    except (TypeError, ValueError):
        return None
    return d.year - b.year - ((d.month, d.day) < (b.month, b.day))


def _clamp(v: float, lim: float) -> float:
    return max(-lim, min(lim, float(v)))


# -- a photo as the viewer hands it to its windows (main_window.py) ------------------------------------
@dataclass
class Photo:
    """glaucoma_dialog.Photo: one photo handed to the stereo view."""
    image_id: int
    rgb: np.ndarray | None
    eye: str | None                    # OD / OS / None (unknown)
    disc: tuple[float, float]          # optic disc centre (px) — detected, picked or the expected place
    disc_px: float                     # disc diameter there (px), from the photo's geometry
    fovea: tuple[float, float] | None = None
    disc_found: bool = True            # False: ``disc`` is only where it should be
    when: str = ""                     # "YYYY-MM-DD HH:MM:SS"
    caption: str = ""
    scale_known: bool = False

    @property
    def day(self) -> str:
        return self.when[:10]


def disc_source(row, rgb: np.ndarray) -> discpair.DiscSource:
    """main_window._disc_source: the photo as the 청구용 한 장 cuts it."""
    prof = get_profile(row["profile"])
    circle = ((row["circle_cx"], row["circle_cy"], row["circle_r"]) if row["circle_r"]
              else imaging.detect_circle(rgb))
    geo = measure.Geometry(*circle, fov_deg=row["fov_deg"] or prof.fov_deg,
                           fov_type=row["fov_type"] or prof.fov_type,
                           projection=row["projection"] or prof.projection,
                           viewpoint=prof.viewpoint, radial_c=prof.radial_c)
    eye = row["laterality"] if row["laterality"] in ("OD", "OS") else None
    if row["disc_x"] is not None:
        disc, found = (row["disc_x"], row["disc_y"]), "saved"
        eye = eye or imaging.laterality_from_disc(disc, circle)
    else:
        disc, found = discpair.expected_disc(geo, eye, (rgb.shape[1], rgb.shape[0])), "estimated"
    when, caption = _caption(row)
    return discpair.DiscSource(row["id"], rgb, disc, geo, eye, when, caption, found)


def _caption(row) -> tuple[str, str]:
    """``(when, the line under the photo)`` of _disc_source: date · device · field · kind."""
    prof = get_profile(row["profile"])
    when = f"{row['exam_date'] or ''} {row['exam_time'] or ''}".strip()
    fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
    caption = "  ·  ".join(x for x in (when or "검사일 미상", row["device"] or prof.name, fov,
                                       MODALITY_LABELS.get(row["modality"] or "", "")) if x)
    return when, caption


def glaucoma_eye(row) -> str | None:
    """main_window._glaucoma_eye."""
    if row["laterality"] in ("OD", "OS"):
        return row["laterality"]
    if row["disc_x"] is not None and row["circle_r"]:
        return imaging.laterality_from_disc((row["disc_x"], row["disc_y"]),
                                            (row["circle_cx"], row["circle_cy"], row["circle_r"]))
    return None


def glaucoma_photo(row, rgb: np.ndarray) -> Photo:
    """main_window._glaucoma_photo."""
    src = disc_source(row, rgb)
    fovea = (row["fovea_x"], row["fovea_y"]) if row["fovea_x"] is not None else None
    return Photo(row["id"], rgb, glaucoma_eye(row), src.disc,
                 discpair.disc_diameter_px(src.geometry, src.disc, (rgb.shape[1], rgb.shape[0])),
                 fovea, src.found == "saved", src.when, src.caption,
                 scale_known=bool(src.geometry is not None and src.geometry.r > 0 and src.geometry.fov_deg))


def common_eye(eyes) -> str | None:
    """timeline.common_eye: the one confirmed eye of both, or None."""
    eyes = set(eyes)
    return next(iter(eyes)) if len(eyes) == 1 and eyes <= {"OD", "OS"} else None


def _file_name(row) -> str:
    return Path(row["original_path"] or row["file_path"] or "").name


def _version(row) -> str:
    """main_window._analysis_source_version, as a short token the page hands back when it saves."""
    return hashlib.sha1(repr(tuple(sorted(dict(row).items()))).encode("utf-8")).hexdigest()[:16]


def _file_key(row) -> tuple:
    from ..webapi import image_path

    path = image_path(row)
    try:
        st = os.stat(path) if path else None
    except OSError:
        st = None
    return (path, st.st_size if st else 0, st.st_mtime if st else 0.0)


def _patient(db, ref):
    return db.get_patient(ref) if ref is not None else None


# -- the pair ----------------------------------------------------------------------------------------
def _pair_rows(req) -> list:
    """The two photos of ``ids`` for 스테레오 보기 (main_window._build_glaucoma, start="stereo")."""
    ids = req.ids("ids")
    if len(ids) != 2 or ids[0] == ids[1]:
        raise EditError(NEED_TWO)
    rows = [req.db.get_image(i) for i in ids]
    if any(r is None for r in rows):
        raise EditError(GONE)
    first, second = rows
    if first["patient_ref"] is None:
        raise EditError(NO_PATIENT)
    if first["patient_ref"] != second["patient_ref"]:
        raise EditError(TWO_PATIENTS)
    for row in rows:
        if row["modality"] in NOT_ANALYSED:
            raise EditError(f"{MODALITY_LABELS[row['modality']]} 사진은 분석할 수 없습니다.")
    return rows


def _load(req, row) -> np.ndarray:
    rgb = req.web.load(row)
    if rgb is None:
        raise EditError(f"영상을 열 수 없습니다: {_file_name(row)}")
    return rgb


def _title_line(db, rows, captions) -> str:
    p = _patient(db, rows[0]["patient_ref"])
    bits = [p["name"] or "(이름 없음)", f"ID {p['patient_id']}"] if p is not None else ["미분류"]
    return "  ·  ".join(bits + list(captions))


def _ascii_stem(*parts) -> str:
    s = "_".join(str(x) for x in parts if x)
    return "".join(c if c.isascii() and (c.isalnum() or c in "-_.") else "_" for c in s) or "fundus"


# the cut frames of a pair (a few pairs: the pages looking at them), the auto-alignment found for them,
# the second photo laid on the first, and the disparity of what is shown
_lock = threading.Lock()
_frames: OrderedDict = OrderedDict()       # key -> Frames
_found: OrderedDict = OrderedDict()        # key -> auto alignment (angle, scale, dx, dy)
_moved: OrderedDict = OrderedDict()        # (key, angle, scale, dx, dy) -> the second photo as it lies
_disp: OrderedDict = OrderedDict()         # (key, angle, scale, dx, dy, swap) -> disparity
KEEP_FRAMES, KEEP_MOVED = 4, 8


def _keep(cache: OrderedDict, key, value, n: int):
    with _lock:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > n:
            cache.popitem(last=False)
    return value


def _hit(cache: OrderedDict, key):
    with _lock:
        v = cache.get(key)
        if v is not None:
            cache.move_to_end(key)
        return v


@dataclass
class Frames:
    """The two photos cut to the same frame (``_PairTab.set_region``): ``a`` the first, ``b`` the second
    (before it is laid on the first)."""
    key: tuple
    a: np.ndarray
    b: np.ndarray
    photos: tuple                      # the two Photo (without their pixels)


def frame(photo: Photo, region: str) -> np.ndarray:
    """_PairTab.frame: the photo cut around its disc to ``region``'s field (or whole)."""
    factor = {k: f for k, _, f in REGIONS}[region]
    if not factor:
        return G.fit(photo.rgb)
    crop, _, _ = G.crop_square(photo.rgb, *photo.disc, factor * photo.disc_px)
    return G.match_size(crop, np.empty((PAIR_PX, PAIR_PX, 3), np.uint8))


def _region(req) -> str:
    region = req.str("region", "disc")
    if region not in {k for k, _, _ in REGIONS}:
        raise ValueError("region")
    return region


def frames(req, rows=None, region: str | None = None) -> Frames:
    rows = rows or _pair_rows(req)
    region = region or _region(req)
    key = (tuple(r["id"] for r in rows), region, tuple(_version(r) for r in rows),
           tuple(_file_key(r) for r in rows))
    hit = _hit(_frames, key)
    if hit is not None:
        return hit
    with req.work():
        ph = [glaucoma_photo(r, _load(req, r)) for r in rows]
        a = frame(ph[0], region)
        b = G.match_size(frame(ph[1], region), a)
    for p in ph:
        p.rgb = None
    return _keep(_frames, key, Frames(key, a, b, tuple(ph)), KEEP_FRAMES)


def _alignment(req) -> tuple[float, float, float, float]:
    angle, scale = req.float("angle", 0.0), req.float("scale", 1.0)
    if not (abs(angle) <= 45 and 0.5 <= scale <= 2.0):
        raise ValueError("alignment")
    return angle, scale, _clamp(req.float("dx", 0.0), LIMIT_X), _clamp(req.float("dy", 0.0), LIMIT_Y)


def laid(req, fr: Frames, angle: float, scale: float, dx: float, dy: float) -> np.ndarray:
    """_PairTab.set_offset: the second photo turned, sized and shifted onto the first (``_bs``)."""
    key = (fr.key, angle, scale, dx, dy)
    hit = _hit(_moved, key)
    if hit is not None:
        return hit
    with req.work():
        if abs(angle) > 1e-6 or abs(scale - 1.0) > 1e-6:
            bs = G.turned(fr.b, angle, scale, dx, dy)
        else:
            bs = G.shifted(fr.b, dx, dy)
    return _keep(_moved, key, bs, KEEP_MOVED)


def _turn_text(angle: float, scale: float) -> str:
    return (f" · 회전 {angle:+.1f}° · 크기 {scale * 100:.1f}%"
            if abs(angle) >= 0.05 or abs(scale - 1) >= 0.0005 else "")


def reference(req, fr: Frames, angle, scale, dx, dy, x: float, y: float) -> dict:
    """_PairTab.set_reference: the shift that lays the two exactly on each other at (x, y) of the first."""
    bs = laid(req, fr, angle, scale, dx, dy)
    with req.work():
        found = G.match_point(fr.a, bs, x, y)
    if found is None:
        return {"ok": False, "dx": dx, "dy": dy, "status": "기준점을 찾지 못함 — 혈관이 갈라지는 곳을 누르세요"}
    return {"ok": True, "ref": [float(x), float(y)], "dx": _clamp(dx + found[0], LIMIT_X),
            "dy": _clamp(dy + found[1], LIMIT_Y), "status": f"기준점 ({x:.0f}, {y:.0f})"}


def _ref(req) -> tuple[float, float] | None:
    v = req.get("ref")
    if v in (None, "", []):
        return None
    items = v if isinstance(v, list) else str(v).split(",")
    try:
        x, y = (float(t) for t in items)
    except (TypeError, ValueError):
        raise ValueError("ref") from None
    return x, y


def compose(req, fr: Frames, angle, scale, dx, dy, mode: str, swap: bool, phase: int,
            prof_y: float | None) -> tuple[np.ndarray, dict]:
    """StereoTab.compose (without the 기준점 mark — the page draws it over the picture): the picture of
    ``mode`` and, for 깊이 지도, what the status line says."""
    bs = laid(req, fr, angle, scale, dx, dy)
    a, b = (bs, fr.a) if swap else (fr.a, bs)
    if mode == "wiggle":
        return (b if phase else a), {}
    with req.work():
        if mode == "sbs":
            return G.side_by_side(a, b), {}
        if mode == "cross":
            return G.side_by_side(b, a), {}
        if mode == "ana":
            return G.anaglyph(a, b), {}
        key = (fr.key, angle, scale, dx, dy, bool(swap))
        disp = _hit(_disp, key)
        if disp is None:
            disp = _keep(_disp, key, G.disparity(a, b), KEEP_MOVED)
        h, w = a.shape[:2]
        y = h / 2 if prof_y is None else prof_y
        img = G.depth_overlay(a, disp)
        img[int(min(h - 1, max(0, y))), ::2] = (255, 255, 255)
        deep, high = G.disparity_range(disp, w)
        status = (f"시차 부족 ({deep:.1f} px) — 두 사진 사이를 더 벌려 다시 찍으세요" if deep < 2
                  else f"컵 최대 시차 {deep:.1f} px (상대값)")
        out = np.vstack([img, G.depth_profile(disp, y, h, w)])
    return out, {"status": status, "deep": round(deep, 3), "high": round(high, 3)}


def _view_args(req):
    mode = req.str("mode", "wiggle")
    if mode not in ST_NAMES:
        raise ValueError("mode")
    prof = req.get("prof_y")
    return mode, req.bool("swap"), 1 if req.int("phase", 0) else 0, (None if prof in (None, "") else req.float("prof_y"))


# -- 스테레오 보기 --------------------------------------------------------------------------------------
@action("stereo", "pair")
def pair(req):
    """The two photos of ``ids`` as 스테레오 보기 takes them: whether they are a pair of one eye (else why
    not), the line above the window, and what the page needs to save."""
    rows = _pair_rows(req)
    for r in rows:
        if req.web.load(r) is None:
            raise EditError(f"영상을 열 수 없습니다: {_file_name(r)}")
    eyes = [glaucoma_eye(r) for r in rows]
    eye = common_eye(eyes)
    out = []
    for r, e in zip(rows, eyes):
        when, caption = _caption(r)
        out.append({"id": r["id"], "eye": e, "when": when, "caption": caption, "disc_found": r["disc_x"] is not None})
    p = _patient(req.db, rows[0]["patient_ref"])
    same_day = bool(rows[0]["exam_date"]) and rows[0]["exam_date"] == rows[1]["exam_date"]
    return {
        "ids": [r["id"] for r in rows], "valid": eye is not None, "why": "" if eye is not None else NEED_SAME_EYE,
        "eye": eye, "same_day": same_day, "photos": out, "patient_ref": rows[0]["patient_ref"],
        "title_line": _title_line(req.db, rows, [o["caption"] for o in out]),
        "version": [_version(r) for r in rows],
        "file_name": _ascii_stem(p["patient_id"] if p is not None else "", "stereo", rows[0]["exam_date"] or ""),
        "regions": [list(r) for r in REGIONS], "modes": [list(m) for m in ST_MODES], "names": ST_NAMES,
        "limits": [LIMIT_X, LIMIT_Y], "wiggle_hz": list(WIGGLE_HZ),
    }


def _need_valid(rows):
    if common_eye(glaucoma_eye(r) for r in rows) is None:
        raise EditError(NEED_SAME_EYE)


@action("stereo", "align")
def align(req):
    """자동 맞춤 (_PairTab.auto_align): the turn, size and shift that lay the second photo on the first
    (matched vessel points; a shift alone where too few agree) — then the 기준점 (``ref``), if one is
    set, exactly. Also what a new frame (``region``) starts with."""
    rows = _pair_rows(req)
    _need_valid(rows)
    fr = frames(req, rows)
    found = _hit(_found, fr.key)
    if found is None:
        with req.work():
            t = G.find_turn(fr.a, fr.b)
            if t is not None and abs(t[2]) <= LIMIT_X and abs(t[3]) <= LIMIT_Y:
                found = (float(t[0]), float(t[1]), float(t[2]), float(t[3]))
            else:
                dx, dy = G.find_shift(fr.a, fr.b)
                found = (0.0, 1.0, float(dx), float(dy))
        _keep(_found, fr.key, found, KEEP_FRAMES)
    angle, scale, dx, dy = found
    dx, dy = _clamp(dx, LIMIT_X), _clamp(dy, LIMIT_Y)
    out = {"angle": angle, "scale": scale, "dx": dx, "dy": dy, "ref": None,
           "status": f"좌우 {_px(dx)} · 상하 {_px(dy)}{_turn_text(angle, scale)}",
           "size": [int(fr.a.shape[1]), int(fr.a.shape[0])]}
    ref = _ref(req)
    if ref is not None:
        got = reference(req, fr, angle, scale, dx, dy, *ref)
        out.update(dx=got["dx"], dy=got["dy"], status=got["status"], ref=list(ref))   # (kept where not found)
    return out


@action("stereo", "reference")
def set_reference(req):
    """기준점 (_PairTab.set_reference): ``x``, ``y`` of the first photo's frame, with the alignment as it is."""
    rows = _pair_rows(req)
    _need_valid(rows)
    fr = frames(req, rows)
    x, y = req.float("x"), req.float("y")
    if not (0 <= x < fr.a.shape[1] and 0 <= y < fr.a.shape[0]):
        raise ValueError("outside")
    return reference(req, fr, *_alignment(req), x, y)


@action("stereo", "view")
def view(req):
    """The picture of a mode (StereoTab.compose): ``mode`` wiggle (``phase`` 0 · 1: the two in turn) · sbs ·
    cross · ana · depth (``prof_y``: the row of its profile), ``swap`` = 좌우 바꾸기. For 깊이 지도 the
    status line comes along in the ``X-Fundus-Info`` header (JSON, percent-encoded)."""
    rows = _pair_rows(req)
    _need_valid(rows)
    fr = frames(req, rows)
    mode, swap, phase, prof_y = _view_args(req)
    rgb, info = compose(req, fr, *_alignment(req), mode, swap, phase, prof_y)
    reply = Reply.png(rgb)
    reply.headers["X-Fundus-Info"] = quote(json.dumps({**info, "size": [int(rgb.shape[1]), int(rgb.shape[0])]}))
    return reply


@action("stereo", "record", method="POST", write=True)
def record(req):
    """환자 기록에 저장 (GlaucomaDialog.save_to_record → main_window._save_glaucoma): the picture shown, as a
    new photo of the patient (modality ``glaucoma``); ``version`` · ``patient_ref`` are the pair's as the
    page opened it."""
    ids = req.ids("ids")
    rows = [req.db.get_image(i) for i in ids]
    if len(ids) != 2 or any(r is None for r in rows):
        raise EditError("원본 사진이 없거나 삭제되었습니다. 분석을 다시 여세요.")
    refs = {r["patient_ref"] for r in rows}
    if len(refs) != 1 or (req.has("patient_ref") and refs != {req.int("patient_ref")}):
        raise EditError("사진의 환자 소속이 바뀌었습니다. 분석을 다시 여세요.")
    version = req.get("version")
    if version is not None and list(version if isinstance(version, list) else str(version).split(",")) \
            != [_version(r) for r in rows]:
        raise EditError("원본 사진 정보가 바뀌었습니다. 분석을 다시 여세요.")
    eye = common_eye(glaucoma_eye(r) for r in rows)
    if None in refs or eye not in ("OD", "OS"):
        raise EditError("같은 눈(OD 또는 OS)이 확인된 사진만 함께 저장할 수 있습니다.")
    rows = _pair_rows(req)
    fr = frames(req, rows)
    mode, swap, phase, prof_y = _view_args(req)
    rgb, _ = compose(req, fr, *_alignment(req), mode, swap, phase, prof_y)
    note = "스테레오 " + ST_NAMES[mode]
    new_id = req.add_derived(
        rows[0], rgb, note, suffix="녹내장", derived_from=[r["id"] for r in rows],
        laterality=eye, modality="glaucoma",
        fov_deg=None, fov_type=None, projection=None, circle_cx=None, circle_cy=None, circle_r=None,
        disc_x=None, disc_y=None, fovea_x=None, fovea_y=None)
    return {"id": new_id, "note": note, "status": f"환자 기록에 새 사진으로 저장했습니다 — {note}"}


# -- 청구용 한 장 (디스크 2장) ---------------------------------------------------------------------------
def sheet_layout(panel_px: int = discpair.PANEL_PX) -> dict:
    """disc_pair.render_sheet's sheet: its size and where each thing is — ``[x, y, w, h]`` boxes, text
    written left-aligned and centred in its box's height (font px, bold), rules ``[x0, y, x1]``."""
    m, gap = 56, 44
    w = 2 * panel_px + gap + 2 * m
    y_pat = m + 52
    y_rule = y_pat + 40 + 16
    y_label = y_rule + 20
    y_panel = y_label + 50
    y_cap = y_panel + panel_px + 8
    y_rule2 = y_cap + 44 + 12
    h = y_rule2 + 12 + 30 + 34
    xs = [m + i * (panel_px + gap) for i in range(2)]
    return {
        "w": w, "h": h, "panel_px": panel_px,
        "title": {"box": [m, m, w - 2 * m, 52], "px": 40, "bold": True},
        "patient": {"box": [m, y_pat, w - 2 * m, 40], "px": 28, "bold": False},
        "labels": [{"box": [x, y_label, panel_px, 50], "px": 34, "bold": True} for x in xs],
        "panels": [[x, y_panel, panel_px, panel_px] for x in xs],
        "captions": [{"box": [x, y_cap, panel_px, 44], "px": 24, "bold": False} for x in xs],
        "footer": {"box": [m, y_rule2 + 12, w - 2 * m, 30], "px": 20, "bold": False},
        "rules": [[m, y_rule, w - m], [m, y_rule2, w - m]], "rule_px": 2,
        "ink": list(INK), "muted": list(MUTED), "rule": list(RULE),
    }


def _sheet_rows(req) -> list:
    """The two photos of the 청구용 한 장 (main_window._build_disc_pair)."""
    ids = req.ids("ids")
    if len(ids) != 2 or ids[0] == ids[1]:
        raise EditError(NEED_TWO)
    rows = [req.db.get_image(i) for i in ids]
    if any(r is None for r in rows):
        raise EditError(GONE)
    if rows[0]["patient_ref"] is None or rows[1]["patient_ref"] is None:
        raise EditError(UNASSIGNED)
    if rows[0]["patient_ref"] != rows[1]["patient_ref"]:
        raise EditError(TWO_PATIENTS)
    for row in rows:
        if row["modality"] in NOT_ANALYSED:
            raise EditError(f"{MODALITY_LABELS[row['modality']]} 사진에서는 시신경 유두를 자를 수 없습니다.")
    return rows


def sheet_sources(req, rows) -> list:
    """The two DiscSource in the sheet's order (discpair.order_pair: OD left, else the older first),
    turned round with ``swap`` (좌우 바꾸기)."""
    srcs = list(discpair.order_pair(*(disc_source(r, _load(req, r)) for r in rows)))
    if req.bool("swap"):
        srcs.reverse()
    return srcs


def _field(req) -> str:
    key = req.str("field", "normal")
    if key not in discpair.FIELD_FACTOR:
        raise ValueError("field")
    return key


def _patient_line(db, rows) -> tuple[str, str, str]:
    p = db.get_patient(rows[0]["patient_ref"])
    dates = [r["exam_date"] for r in rows if r["exam_date"]]
    on = min(dates) if dates else None
    age = age_on(p["birth_date"], on)
    bits = [p["name"] or "(이름 없음)", f"ID {p['patient_id']}"]
    if p["birth_date"]:
        bits.append(p["birth_date"] + (f" ({age}세)" if age is not None else ""))
    if p["sex"]:
        bits.append(SEX_LABEL.get(p["sex"], p["sex"]))
    stem = "_".join(x for x in (p["patient_id"], p["name"] or "", "디스크", on or "") if x)
    return "  ·  ".join(bits), safe_component(stem, "디스크"), _ascii_stem(p["patient_id"], "disc", on or "")


@action("stereo", "sheet")
def sheet(req):
    """청구용 한 장 (DiscPairDialog.rerender): what is written on the sheet and where — the page draws it,
    the panels from :func:`panel`. ``ids`` the two photos, ``swap`` 좌우 바꾸기, ``field`` 범위."""
    rows = _sheet_rows(req)
    key = _field(req)
    with req.work():
        srcs = sheet_sources(req, rows)
    line, stem, ascii_name = _patient_line(req.db, rows)
    footer = (f"{APP_TITLE}  ·  작성 {date.today().isoformat()}  ·  시신경 유두 중심, 유두 지름의 약 "
              f"{discpair.FIELD_FACTOR[key]:g}배 범위")
    guessed = [s.eye_label for s in srcs if s.found == "estimated"]
    return {
        "title": TITLE, "patient_line": line, "footer": footer, "file_stem": stem, "file_name": ascii_name,
        "sources": [{"id": s.image_id, "eye": s.eye, "eye_label": s.eye_label, "caption": s.caption,
                     "found": s.found, "disc": [float(s.disc[0]), float(s.disc[1])]} for s in srcs],
        "warn": (f"{', '.join(guessed)}: 유두를 찾지 못해 예상 위치로 잘랐습니다 — 사진에서 유두 중심을 클릭하세요"
                 if guessed else ""),
        "fields": [[k, f"{label} (유두 지름 ×{f:g})", f] for k, label, f in discpair.FIELDS],
        "layout": sheet_layout(),
    }


def _adjust(req):
    """``adj``: the main screen's 감마 · 대비 · 밝기 · 필터 of the photo looked at (main_window._adjusted:
    the channel filter, then the tones) — None for the original colours."""
    st = req.get("adj")
    if st in (None, ""):
        return None
    if not isinstance(st, dict):
        try:
            st = json.loads(st)
        except (TypeError, ValueError):
            raise ValueError("adj") from None
    if not isinstance(st, dict):
        raise ValueError("adj")
    channel = st.get("channel") if st.get("channel") in CHANNELS else "rgb"
    try:
        bright = min(max(float(st.get("bright", 0)), -200.0), 200.0)
        contrast = min(max(float(st.get("contrast", 100)), 0.0), 300.0)
        gamma = min(max(float(st.get("gamma", 100)), 20.0), 500.0)
        lv = st.get("levels") or (0, 255)
        levels = (min(max(int(lv[0]), 0), 255), min(max(int(lv[1]), 0), 255))
    except (TypeError, ValueError, IndexError):
        raise ValueError("adj") from None
    invert, auto = bool(st.get("invert")), bool(st.get("auto"))

    def adjust(rgb: np.ndarray) -> np.ndarray:
        return imaging.tone(imaging.channel_image(rgb, channel), brightness=bright / 200.0,
                            contrast=contrast / 100.0, gamma=gamma / 100.0, invert=invert, auto=auto,
                            levels=levels)
    return adjust


@action("stereo", "panel")
def panel(req):
    """One disc panel of the sheet (discpair.panel): ``id``, ``field``, ``adj`` (화면 조정 적용)."""
    row = req.row("id")
    if row["modality"] in NOT_ANALYSED:
        raise EditError(f"{MODALITY_LABELS[row['modality']]} 사진에서는 시신경 유두를 자를 수 없습니다.")
    key, adjust = _field(req), _adjust(req)
    with req.work():
        out = discpair.panel(disc_source(row, _load(req, row)), key, adjust=adjust)
    return Reply.png(out)


@action("stereo", "sheet_disc", method="POST", write=True)
def sheet_disc(req):
    """A click on a panel (DiscPairDialog.recentre): ``u``, ``v`` (0…1) of photo ``id``'s panel at ``field``
    becomes its disc — re-cut there and stored as the photo's disc (main_window._set_disc)."""
    row = req.row("id")
    key = _field(req)
    u, v = req.float("u"), req.float("v")
    if not (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
        raise ValueError("outside")
    with req.work():
        src = disc_source(row, _load(req, row))
        x, y = discpair.to_source_point(src, key, u, v)
        h, w = src.rgb.shape[:2]
        x, y = min(max(x, 0.0), w - 1.0), min(max(y, 0.0), h - 1.0)
        photos.set_disc(req.db, row["id"], x, y, req.web.load)
    return {"id": row["id"], "disc": [x, y], "status": f"{src.eye_label}: 유두 위치를 고쳤습니다"}


@action("stereo", "sheet_record", method="POST", write=True)
def sheet_record(req):
    """환자 기록에 저장 (DiscPairDialog.save_to_record → main_window._save_disc_pair): the sheet the page drew
    (a PNG of :func:`sheet_layout`'s size, the body) as a new photo of the patient (modality ``disc``)."""
    rows = _sheet_rows(req)
    lay = sheet_layout()
    try:
        img = Image.open(io.BytesIO(req.body))
        if img.format != "PNG" or img.size != (lay["w"], lay["h"]):
            raise ValueError("sheet")
        rgb = np.asarray(img.convert("RGB"))
    except (OSError, SyntaxError) as exc:
        raise ValueError("sheet") from exc
    with req.work():
        srcs = sheet_sources(req, rows)
    for s in srcs:
        s.rgb = None
    rows = [req.db.get_image(s.image_id) for s in srcs]
    eyes = [s.eye for s in srcs]
    lat = "OU" if set(eyes) == {"OD", "OS"} else (eyes[0] if eyes[0] and eyes[0] == eyes[1] else None)
    note = "디스크 2장 (" + " · ".join(e or "?" for e in eyes) + ")"
    new_id = req.add_derived(
        rows[0], rgb, note, suffix="디스크2장", derived_from=[r["id"] for r in rows],
        laterality=lat, modality="disc", fov_deg=None, fov_type=None, projection=None,
        circle_cx=None, circle_cy=None, circle_r=None)
    return {"id": new_id, "note": note, "status": "환자 기록에 새 사진으로 저장했습니다"}
