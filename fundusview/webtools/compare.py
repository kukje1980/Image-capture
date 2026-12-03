"""비교 on the web page (``web/t_compare.js``): 시간별 비교 · 변화 지도 · OD · OS 비교.

* **시간별 비교** (``timeline.py``; the viewer's ``ui/timeline_tab.py``): the disc photos of one eye over the
  years, cut to the same retinal field and laid onto the oldest one. The page asks for the photos of the eye
  (``timeline``), has the checked ones read and laid (``timeline_lay``), shows each laid frame
  (``timeline_frame``) — side by side, faded, flicked — and the change map of two (``timeline_picture``).
* **변화 지도** (``changemap.py``; ``ui/patient_views.ChangeDialog``): an earlier photo of the same eye laid on
  the newer one, what is darker or brighter in colour, a line to swipe between them.
* **OD · OS 비교** (``fellow.py``; ``ui/fellow_tab.py``): this eye's disc with its C/D lines next to the other
  eye's, side by side or over each other (the fellow turned left ↔ right).

What the viewer's windows work out inside Qt widgets is written here again without Qt, with the same names,
constants and numbers: the photos of an analysis (``main_window._glaucoma_series`` · ``_fellow_row`` ·
``_disc_source`` · ``_glaucoma_photo`` · ``_save_glaucoma``), the lines of 디스크 C/D (``glaucoma_dialog.DiscTab``:
``set_field`` · ``auto_fit`` · ``fit_cup`` · ``metrics`` · ``render_2d``, its drawing done here with OpenCV), the
pictures of the tabs (``TimelineTab.compose`` · ``FellowTab.compose`` · ``ChangeDialog``). Expensive results
(the frames, the registrations, the discs' surfaces) are kept in small caches.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .. import changemap as C
from .. import disc3d, discpair, imaging, measure, photos
from .. import fellow as F
from .. import glaucoma as G
from .. import timeline as T
from ..edits import EditError
from ..models import MODALITY_LABELS
from ..profiles import get_profile
from . import Reply, action

AREA = "compare"
SKIP = ("anterior", "disc", "glaucoma", "montage")       # pictures the viewer made, and the front of the eye

# -- the viewer's words and numbers (ui/glaucoma_dialog.py · timeline_tab.py · fellow_tab.py · patient_views.py)
NEED_SAME_EYE = "같은 눈(OD 또는 OS)이 확인된 사진 두 장이 필요합니다.\n다른 눈이나 눈 미상 사진은 한 장씩 분석하세요."
NEED = ("시간별로 비교할 사진이 없습니다.\n\n같은 환자 · 같은 눈의 사진이 두 장 이상 있어야 합니다\n"
        "(시신경 유두가 찍힌 사진 — 가져올 때 유두를 찾은 사진).")
TL_MODES = [("grid", "나란히", "모든 사진을 시간순으로 한 화면에 — 왼쪽 위가 가장 오래된 사진, 누르면 선택(파란 테두리)"),
            ("overlay", "겹치기", "겹쳐 놓고 시간 슬라이더로 한 사진에서 다음 사진으로 — 달라지는 곳이 변화"),
            ("flick", "넘겨 보기", "제자리에서 차례로 (깜빡임) — 움직이거나 나타나는 곳이 변화"),
            ("diff", "변화 지도", "처음 사진과 선택한 사진의 밝기 차이를 분홍색으로 (조명 차이도 잡히니 넘겨 보기로 확인)")]
FELLOW_MODES = (("side", "나란히", "OD 왼쪽 · OS 오른쪽 — 찍은 그대로"),
                ("flick", "깜빡임", "반대쪽 눈을 좌우로 뒤집어 같은 자리에서 번갈아"),
                ("blend", "겹치기", "반대쪽 눈을 좌우로 뒤집어 반투명하게 겹쳐서"))
FLICK_MS = 700
NONE_TEXT = "반대쪽 눈의 유두 사진이 없습니다 — 두 눈을 모두 찍은 환자에서 비교할 수 있습니다"
DISC_FIELDS = (("near", "가깝게", 2.5), ("normal", "보통", 3.5), ("wide", "넓게", 5.0))
DT_EST_FIELD = 3.5       # the shape the lines stand on is estimated on this field (disc diameters)
DISC_COLOR, CUP_COLOR = (0x30, 0xD1, 0x58), (0xFF, 0xD6, 0x0A)        # theme.GREEN · theme.YELLOW
CONTOUR_RGB = (100, 210, 255)
BEND_USED = (63, 224, 255)       # a bend the margin goes through (the outermost of its vessel)
BEND_INNER = (255, 92, 200)      # a vessel's other bends (down the wall: onto the floor)
INK = (0x11, 0x11, 0x11)
SHOW_PX = 1500           # 변화 지도: a photo is shown (and compared) at most this large
SAVE_MAX = 64 * 1024 ** 2

# the caches (one server, a few people looking): bounded, oldest out
_LOCK = threading.RLock()
FRAMES_KEPT = 36         # 시간별 비교: disc-centred frames (720² each), by photo and region
FITS_KEPT = 512
PAIRS_KEPT = 3           # 변화 지도: two photos laid on each other (≤ 1500 px each)
DISCS_KEPT = 4           # OD · OS 비교: a disc's pictures and surfaces
_frames: OrderedDict = OrderedDict()
_fits: OrderedDict = OrderedDict()
_pairs: OrderedDict = OrderedDict()
_discs: OrderedDict = OrderedDict()


def _kept(cache: OrderedDict, key, make, limit: int):
    with _LOCK:
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
    value = make()
    with _LOCK:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > limit:
            cache.popitem(last=False)
    return value


def forget() -> None:
    """Empty the caches (tests)."""
    with _LOCK:
        for c in (_frames, _fits, _pairs, _discs):
            c.clear()


# =====================================================================================================
# the photos of an analysis (main_window: _glaucoma_eye · _disc_source · _glaucoma_photo · _glaucoma_series)
# =====================================================================================================
@dataclass
class Photo:
    """One photo of an analysis (``glaucoma_dialog.Photo``)."""
    image_id: int
    rgb: np.ndarray | None
    eye: str | None
    disc: tuple[float, float]
    disc_px: float
    fovea: tuple[float, float] | None = None
    disc_found: bool = True
    when: str = ""
    caption: str = ""
    scale_known: bool = False

    @property
    def day(self) -> str:
        return self.when[:10]


def version(row) -> str:
    """What a photo's row says now, in short (``main_window._analysis_source_version``): an analysis is saved
    only while its photos are as they were when it was opened."""
    return hashlib.sha1(repr(tuple(sorted(dict(row).items()))).encode("utf-8")).hexdigest()[:16]


def glaucoma_eye(row) -> str | None:
    if row["laterality"] in ("OD", "OS"):
        return row["laterality"]
    if row["disc_x"] is not None and row["circle_r"]:
        return imaging.laterality_from_disc((row["disc_x"], row["disc_y"]),
                                            (row["circle_cx"], row["circle_cy"], row["circle_r"]))
    return None


def disc_source(row, rgb: np.ndarray) -> discpair.DiscSource:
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
    when = f"{row['exam_date'] or ''} {row['exam_time'] or ''}".strip()
    fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
    caption = "  ·  ".join(x for x in (when or "검사일 미상", row["device"] or prof.name, fov,
                                       MODALITY_LABELS.get(row["modality"] or "", "")) if x)
    return discpair.DiscSource(row["id"], rgb, disc, geo, eye, when, caption, found)


def glaucoma_photo(row, rgb: np.ndarray) -> Photo:
    src = disc_source(row, rgb)
    fovea = (row["fovea_x"], row["fovea_y"]) if row["fovea_x"] is not None else None
    return Photo(row["id"], rgb, glaucoma_eye(row), src.disc,
                 discpair.disc_diameter_px(src.geometry, src.disc, (rgb.shape[1], rgb.shape[0])),
                 fovea, src.found == "saved", src.when, src.caption,
                 scale_known=bool(src.geometry is not None and src.geometry.r > 0 and src.geometry.fov_deg))


def _read(req, row) -> np.ndarray | None:
    try:
        return req.web.load(row)
    except Exception:
        return None


def _shot(row) -> T.Shot:
    """A photo of 시간별 비교 (``_glaucoma_series``: its caption, when it was taken)."""
    prof = get_profile(row["profile"])
    fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
    caption = " · ".join(x for x in (fov, MODALITY_LABELS.get(row["modality"] or "", ""),
                                     row["device"] or prof.name) if x)
    when = f"{row['exam_date'] or ''} {row['exam_time'] or ''}".strip()
    return T.Shot(row["id"], when, glaucoma_eye(row), caption)


def glaucoma_series(db, first, eye: str | None, also=()) -> list:
    """시간별 비교: the photos of ``first``'s patient that show the optic disc of the same eye. Photos made by
    the viewer and photos whose disc was not found are left out; explicit choices may lack a disc, but must
    have the same eye."""
    if eye not in ("OD", "OS"):
        return []
    rows = db.images_for_patient(first["patient_ref"]) if first["patient_ref"] is not None else [first]
    shots = []
    for row in rows:
        must = row["id"] == first["id"] or row["id"] in also
        if row["modality"] in SKIP:
            continue
        if glaucoma_eye(row) != eye or (not must and row["disc_x"] is None):
            continue
        shots.append(_shot(row))
    return shots


def fellow_row(db, first, eye: str | None):
    """The photo of the patient's other eye that OD · OS 비교 shows next to ``first``."""
    if first["patient_ref"] is None or eye not in ("OD", "OS"):
        return None
    return F.pick(db.images_for_patient(first["patient_ref"]), eye, first["exam_date"] or "",
                  eye_of=glaucoma_eye,
                  usable=lambda r: (r["disc_x"] is not None and r["id"] != first["id"]
                                    and r["modality"] not in SKIP))


def patient_bits(db, row) -> tuple[str, str]:
    """``("홍길동 · ID 1234", "1234")`` of a photo's patient ("미분류" · "" without one)."""
    p = db.get_patient(row["patient_ref"]) if row["patient_ref"] else None
    if p is None:
        return "미분류", ""
    return f"{p['name'] or '(이름 없음)'} · ID {p['patient_id']}", p["patient_id"] or ""


def _first(req, key: str = "id"):
    try:
        return req.row(key)
    except LookupError:
        raise EditError("사진이 삭제되었습니다. 다시 선택하세요.") from None


def _analysable(row) -> None:
    if row["modality"] in ("anterior", "disc", "glaucoma"):
        raise EditError(f"{MODALITY_LABELS[row['modality']]} 사진은 분석할 수 없습니다.")


# =====================================================================================================
# 시간별 비교
# =====================================================================================================
@action(AREA, "timeline")
def timeline(req):
    """The photos of the eye of photo ``id`` (``prefer``: photos picked by hand): ``{shots, checked, …}`` —
    ``shots`` oldest first, ``checked`` those shown at first (``timeline.pick_default``)."""
    first = _first(req)
    _analysable(first)
    eye = glaucoma_eye(first)
    ordered = T.in_order(glaucoma_series(req.db, first, eye))
    current = next((s for s in ordered if s.image_id == first["id"]), None)
    eye = current.eye if current is not None else T.common_eye(ordered)
    shots = [s for s in ordered if s.eye == eye] if eye in ("OD", "OS") else []
    checked = T.pick_default(shots, first["id"], T.MAX_PHOTOS, tuple(req.ids("prefer"))) if len(shots) >= 2 else []
    who, pid = patient_bits(req.db, first)
    rows = {s.image_id: req.db.get_image(s.image_id) for s in shots}
    return {
        "id": first["id"], "eye": eye, "patient_ref": first["patient_ref"], "title": f"{who}  ·  {eye or '눈 미상'}",
        "stem": "_".join(x for x in (pid, "glaucoma", first["exam_date"] or "") if x),
        "shots": [{"id": s.image_id, "when": s.when, "day": s.day, "eye": s.eye, "caption": s.caption,
                   "version": version(rows[s.image_id])} for s in shots],
        "checked": checked, "need": NEED if len(shots) < 2 else "", "placeholder": NEED,     # (nothing checked)
        "max": T.MAX_PHOTOS, "limit": T.LIMIT, "regions": [list(r) for r in T.REGIONS], "modes": TL_MODES,
        "frame": T.FRAME_PX,
    }


def _region(req) -> str:
    region = req.str("region", "near")
    if region not in {k for k, _, _ in T.REGIONS}:
        raise ValueError("region")
    return region


def _tl_rows(req, ids) -> list:
    """The photos asked for, oldest first: one patient, one eye, photos that can be analysed."""
    rows = []
    for i in ids[:T.MAX_PHOTOS]:
        row = req.db.get_image(int(i))
        if row is None:
            raise EditError("원본 사진이 없거나 삭제되었습니다. 분석을 다시 여세요.")
        rows.append(row)
    if len({r["patient_ref"] for r in rows}) > 1:
        raise EditError("서로 다른 환자의 사진입니다.")
    if len({glaucoma_eye(r) for r in rows}) > 1:
        raise EditError(NEED_SAME_EYE)
    for r in rows:
        _analysable(r)
    order = {s.image_id: n for n, s in enumerate(T.in_order([_shot(r) for r in rows]))}
    return sorted(rows, key=lambda r: order[r["id"]])


def _frame(req, row, region: str) -> np.ndarray | None:
    """The photo cut round its disc for ``region`` (720², ``timeline.frames_of``) — None: it cannot be read."""
    key = (row["id"], version(row), region)
    with _LOCK:
        if key in _frames:
            _frames.move_to_end(key)
            return _frames[key]
    rgb = _read(req, row)
    if rgb is None:
        return None
    with req.work():
        photo = glaucoma_photo(row, rgb)
        frames = T.frames_of(rgb, photo.disc, photo.disc_px)
    with _LOCK:
        for k, f in frames.items():                       # (all three: a photo is read once)
            _frames[(row["id"], key[1], k)] = f
            _frames.move_to_end((row["id"], key[1], k))
        _frames.move_to_end(key)
        while len(_frames) > FRAMES_KEPT:
            _frames.popitem(last=False)
    return frames[region]


def _fit(req, row, ref_row, region: str, frame: np.ndarray, ref_frame: np.ndarray, refit: bool = False) -> T.Fit:
    """How the photo is laid onto the reference in this region (``TimelineTab.fit_of``: found once, kept)."""
    key = (row["id"], version(row), ref_row["id"], version(ref_row), region)
    if refit:
        with _LOCK:
            _fits.pop(key, None)

    def make():
        with req.work():
            return T.register(ref_frame, frame)
    return _kept(_fits, key, make, FITS_KEPT)


def _fit_dict(fit: T.Fit) -> dict:
    return {"how": fit.how, "angle": fit.angle, "scale": fit.scale, "dx": fit.dx, "dy": fit.dy, "text": fit.text()}


def _nudges(req) -> dict:
    """``{image id: (dx, dy)}`` — the hand's corrections of the region shown."""
    v = req.get("nudge")
    if isinstance(v, str):
        try:
            v = json.loads(v) if v else {}
        except ValueError:
            raise ValueError("nudge") from None
    out = {}
    for k, d in (v or {}).items():
        try:
            dx, dy = float(d[0]), float(d[1])
        except (TypeError, ValueError, IndexError, KeyError):
            raise ValueError("nudge") from None
        if math.isfinite(dx) and math.isfinite(dy):
            out[int(k)] = (float(np.clip(dx, -T.LIMIT, T.LIMIT)), float(np.clip(dy, -T.LIMIT, T.LIMIT)))
    return out


@action(AREA, "timeline_lay")
def timeline_lay(req):
    """Read the photos ``ids`` (the checked ones) and lay them onto the oldest one that can be read, in
    ``region`` (``aligned``: by their vessels): ``{shown, failed, ref, fits}`` (``TimelineTab.ensure_loaded``)."""
    region, aligned = _region(req), req.bool("aligned", True)
    rows = _tl_rows(req, req.ids("ids"))
    frames, failed = {}, []
    for row in rows:
        f = _frame(req, row, region)
        if f is None:
            failed.append(row["id"])
        else:
            frames[row["id"]] = f
    shown = [r for r in rows if r["id"] in frames]
    ref = shown[0] if shown else None
    fits = {}
    for row in shown[1:]:
        fit = _fit(req, row, ref, region, frames[row["id"]], frames[ref["id"]]) if aligned else T.Fit()
        fits[str(row["id"])] = _fit_dict(fit)
    if ref is not None:
        fits[str(ref["id"])] = _fit_dict(T.Fit())
    return {"shown": [r["id"] for r in shown], "failed": failed, "ref": ref["id"] if ref is not None else None,
            "fits": fits, "region": region, "aligned": aligned}


def _laid(req, rows, region: str, aligned: bool, nudges: dict, refit=()) -> tuple[list, dict, dict]:
    """``(rows shown, {id: frame as laid}, {id: Fit})`` (``TimelineTab._lay``)."""
    frames = {}
    for row in rows:
        f = _frame(req, row, region)
        if f is not None:
            frames[row["id"]] = f
    shown = [r for r in rows if r["id"] in frames]
    laid, fits = {}, {}
    ref = shown[0] if shown else None
    for row in shown:
        raw = frames[row["id"]]
        if row is ref:
            laid[row["id"]], fits[row["id"]] = raw, T.Fit()
            continue
        fit = (_fit(req, row, ref, region, raw, frames[ref["id"]], row["id"] in refit) if aligned else T.Fit())
        fits[row["id"]] = fit
        laid[row["id"]] = T.applied(raw, fit, nudges.get(row["id"], (0.0, 0.0)))
    return shown, laid, fits


@action(AREA, "timeline_frame")
def timeline_frame(req):
    """One photo's frame as it is laid (``id``; onto ``ref``, in ``region``, ``aligned``, moved ``dx`` · ``dy``
    by hand) — a JPEG (``fmt=png``: a PNG)."""
    region, aligned = _region(req), req.bool("aligned", True)
    row = _first(req)
    raw = _frame(req, row, region)
    if raw is None:
        raise LookupError("file")
    ref_id = req.int("ref", row["id"])
    nudge = (float(np.clip(req.float("dx", 0.0), -T.LIMIT, T.LIMIT)), float(np.clip(req.float("dy", 0.0), -T.LIMIT, T.LIMIT)))
    if ref_id == row["id"]:
        out = raw
    else:
        ref_row = _first(req, "ref")
        _tl_rows(req, [row["id"], ref_row["id"]])                # (one patient, one eye)
        ref = _frame(req, ref_row, region)
        if ref is None:
            raise LookupError("file")
        fit = _fit(req, row, ref_row, region, raw, ref, req.bool("refit")) if aligned else T.Fit()
        out = T.applied(raw, fit, nudge)
    return Reply.png(out) if req.str("fmt") == "png" else Reply.jpeg(out, 92)


def _timeline_state(req):
    """What the page shows (``ids`` · ``region`` · ``aligned`` · ``nudge`` · ``mode`` · ``pos`` · ``sel`` ·
    ``show`` · ``two``): ``(rows shown, laid frames, fits, the picture, note)`` (``TimelineTab.compose`` ·
    ``note``)."""
    region, aligned = _region(req), req.bool("aligned", True)
    mode = req.str("mode", "grid")
    if mode not in {m[0] for m in TL_MODES}:
        raise ValueError("mode")
    rows = _tl_rows(req, req.ids("ids"))
    shown, laid, fits = _laid(req, rows, region, aligned, _nudges(req))
    if not shown:
        return shown, laid, fits, None, ""
    ids = [r["id"] for r in shown]
    frames = [laid[i] for i in ids]
    sel = req.int("sel", ids[-1])
    with req.work():
        if mode == "grid":
            img, _cells = T.sheet(frames)
        elif mode == "overlay":
            img = T.crossfade(frames, req.float("pos", 0.0))
        elif mode == "flick":
            show = req.int("show", ids[0])
            img = laid[show] if show in laid else frames[0]
        else:
            pair = ids if len(ids) < 2 else [ids[0], next((i for i in ids[1:] if i == sel), ids[-1])]
            img = laid[pair[0]] if len(pair) < 2 else G.diff_map(laid[pair[0]], laid[pair[1]])
    shots = T.in_order([_shot(r) for r in shown])
    days = [s.day for s in shots if s.day]
    span = f"{days[0]} → {days[-1]}, " if len(days) >= 2 else ""
    name = {m[0]: m[1] for m in TL_MODES}[mode]
    note = f"녹내장 분석 — 시간별 비교 {name} ({span}{len(shots)}장)"
    return shown, laid, fits, np.ascontiguousarray(img), note


@action(AREA, "timeline_picture")
def timeline_picture(req):
    """The picture of the mode shown, as the viewer composes it (before its dates are written on): a JPEG,
    ``fmt=png`` a PNG."""
    _shown, _laid_, _fits_, img, _note = _timeline_state(req)
    if img is None:
        raise LookupError("file")
    return Reply.png(img) if req.str("fmt") == "png" else Reply.jpeg(img, 92)


# =====================================================================================================
# 변화 지도
# =====================================================================================================
def _change_shot(row) -> dict:
    fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
    caption = " · ".join(x for x in (fov, MODALITY_LABELS.get(row["modality"] or "", "")) if x)
    when = f"{row['exam_date'] or ''} {row['exam_time'] or ''}".strip()
    return {"id": row["id"], "when": when, "day": when[:10], "caption": caption,
            "label": f"{when[:10] or '날짜 없음'}  {caption}".strip()}


def _change_rows(req):
    """``(first, eye, the other photos of that eye on other days)`` — or the words why not
    (``main_window._build_change_map``)."""
    first = _first(req)
    if first["modality"] in SKIP:
        raise EditError(f"{MODALITY_LABELS[first['modality']]} 사진은 비교할 수 없습니다.")
    if first["patient_ref"] is None:
        raise EditError("예전 사진과 비교하려면 먼저 환자를 지정하세요.")
    eye = glaucoma_eye(first)
    if eye not in ("OD", "OS"):
        raise EditError("어느 눈(OD · OS)인지 모르는 사진입니다 — 정보 수정에서 눈을 정하세요.")
    others = [r for r in req.db.images_for_patient(first["patient_ref"])
              if r["id"] != first["id"] and r["modality"] not in SKIP and glaucoma_eye(r) == eye
              and (r["exam_date"] or "") != (first["exam_date"] or "")]
    if not others:
        raise EditError(f"이 환자의 {eye} 사진 중 다른 날짜에 찍은 것이 없습니다.")
    return first, eye, others


@action(AREA, "changemap")
def changemap(req):
    """The photos 변화 지도 of photo ``id`` can compare with (the same eye, other days; newest first) and the
    one chosen at first (the last one before it)."""
    first, eye, others = _change_rows(req)
    mine = _change_shot(first)
    shots = sorted((_change_shot(r) for r in others), key=lambda s: (s["when"], s["id"]), reverse=True)
    start = next((i for i, s in enumerate(shots) if s["when"] < mine["when"]), 0)
    who, pid = patient_bits(req.db, first)
    return {"id": first["id"], "eye": eye, "title": f"{who}  ·  {eye}", "current": mine, "others": shots,
            "start": start, "stem": "_".join(x for x in (pid, eye, first["exam_date"] or "") if x),
            "sensitivity": list(C.SENSITIVITY), "note": C.NOTE, "darker": list(C.DARKER), "brighter": list(C.BRIGHTER)}


def _fitted(rgb: np.ndarray, side: int = SHOW_PX) -> tuple[np.ndarray, float]:
    """``patient_views._fit``: at most ``side`` long."""
    k = side / float(max(rgb.shape[:2]))
    if k >= 1.0:
        return rgb, 1.0
    return cv2.resize(rgb, (max(1, round(rgb.shape[1] * k)), max(1, round(rgb.shape[0] * k))),
                      interpolation=cv2.INTER_AREA), k


def _change_pair(req) -> dict:
    """The two photos of ``id`` and ``other`` laid on each other — the older onto the newer
    (``ChangeDialog._compare``), kept for the next questions."""
    first, _eye, others = _change_rows(req)
    other = next((r for r in others if r["id"] == req.int("other")), None)
    if other is None:
        raise EditError("비교할 같은 눈의 다른 날짜 사진이 없습니다")
    mine, theirs = _change_shot(first), _change_shot(other)
    (older, old_row), (newer, new_row) = sorted(((mine, first), (theirs, other)), key=lambda s: (s[0]["when"], s[0]["id"]))
    key = (old_row["id"], version(old_row), new_row["id"], version(new_row))

    def make():
        a, b = _read(req, old_row), _read(req, new_row)
        if a is None or b is None:
            return {"failed": True, "older": older, "newer": newer}
        with req.work():
            (a, ka), (b, kb) = _fitted(a), _fitted(b)

            def at(row, k):
                circle, disc, fovea = photos.marks_of(row)
                scale = lambda p: None if p is None else tuple(v * k for v in p)      # noqa: E731
                return scale(circle), (scale(disc), scale(fovea))
            (ca, ma), (cb, mb) = at(old_row, ka), at(new_row, kb)
            fit = C.register(a, b, old_circle=ca, new_circle=cb, old_marks=ma, new_marks=mb)
            old, both = C.applied(a, fit, b.shape)
        return {"failed": False, "older": older, "newer": newer, "fit": fit, "old": old, "both": both, "new": b,
                "maps": {}, "lock": threading.Lock()}
    return _kept(_pairs, key, make, PAIRS_KEPT)


def _sens(req) -> int:
    return int(min(C.SENSITIVITY[1], max(C.SENSITIVITY[0], req.int("sens", C.SENSITIVITY[2]))))


def _change_maps(req, pair: dict, sens: int):
    with pair["lock"]:
        if sens not in pair["maps"]:
            with req.work():
                pair["maps"][sens] = C.difference(pair["new"], pair["old"], pair["both"], sens)
        return pair["maps"][sens]


@action(AREA, "changemap_pair")
def changemap_pair(req):
    """How the two were laid on each other and what is marked at ``sens`` (``ChangeDialog._marks``)."""
    pair = _change_pair(req)
    sides = f"왼쪽: {pair['older']['day'] or '예전'}  ·  오른쪽: {pair['newer']['day'] or '새 사진'}"
    if pair["failed"]:
        return {"failed": True, "fit": "사진을 읽지 못했습니다", "sides": sides}
    dark, bright = C.changed_share(*_change_maps(req, pair, _sens(req)), pair["both"])
    fit = pair["fit"]
    said = fit.text
    if fit.how != "none":
        said += f"\n표시된 넓이: 어두워짐 {dark * 100:.1f}% · 밝아짐 {bright * 100:.1f}%"
    h, w = pair["new"].shape[:2]
    return {"failed": False, "fit": said, "how": fit.how, "inliers": fit.inliers, "darker": dark, "brighter": bright,
            "sides": sides, "older": pair["older"], "newer": pair["newer"], "width": w, "height": h}


def _change_images(req, pair: dict, marked: bool) -> tuple[np.ndarray, np.ndarray]:
    old, new = pair["old"], pair["new"]
    if marked:
        maps = _change_maps(req, pair, _sens(req))
        with req.work():
            old, new = C.marked(old, *maps), C.marked(new, *maps)
    return old, new


@action(AREA, "changemap_image")
def changemap_image(req):
    """The older photo laid on the newer one (``which=old``) or the newer one (``new``), marked in colour
    (``marked``) at ``sens`` — a JPEG."""
    pair = _change_pair(req)
    if pair["failed"]:
        raise LookupError("file")
    old, new = _change_images(req, pair, req.bool("marked", True))
    return Reply.jpeg(old if req.str("which") == "old" else new, 92)


def swipe_line(img: np.ndarray, at: float, s: float) -> np.ndarray:
    """``ChangeDialog._overlay``: the line at ``at`` of the width — dark, then white over it — ``s`` image
    pixels for each screen pixel (at least 1)."""
    h, w = img.shape[:2]
    x = at * w
    ink = _Ink(img)
    ink.lines([[(x, 0.0), (x, float(h))]], (0, 0, 0), 4 * s, alpha=160 / 255, closed=False)
    ink.lines([[(x, 0.0), (x, float(h))]], (255, 255, 255), 1.6 * s, closed=False)
    return ink.result()


@action(AREA, "changemap_picture")
def changemap_picture(req):
    """What the window shows (``ChangeDialog.picture``): left of the line at ``at`` the older photo, right of it
    the newer one, marked (``marked``) at ``sens`` — a PNG (``fmt=jpg``: a JPEG); ``lw``: image pixels per
    screen pixel for the line."""
    pair = _change_pair(req)
    if pair["failed"]:
        raise LookupError("file")
    old, new = _change_images(req, pair, req.bool("marked", True))
    at = float(min(1.0, max(0.0, req.float("at", 0.5))))
    with req.work():
        out = swipe_line(C.swipe(old, new, at), at, max(1.0, min(req.float("lw", 1.0), 50.0)))
    who = req.str("stem") or "change"
    return Reply.jpeg(out, 95, name=f"{who}_changemap.jpg") if req.str("fmt") == "jpg" \
        else Reply.png(out, name=f"{who}_changemap.png")


# =====================================================================================================
# 디스크 C/D of one photo, without Qt (glaucoma_dialog.DiscTab) — for OD · OS 비교
# =====================================================================================================
SS = 2                   # the lines are drawn this much finer, then brought down to the picture (smooth, any width)


class _Ink:
    """What QPainter draws over a picture in the viewer — lines, rings, dots and letters, smooth and with
    their transparency — drawn here with OpenCV."""

    def __init__(self, rgb: np.ndarray):
        self.out = rgb.astype(np.float32)
        self.h, self.w = rgb.shape[:2]

    def _mask(self) -> np.ndarray:
        return np.zeros((self.h * SS, self.w * SS), np.uint8)

    def _lay(self, mask: np.ndarray, color, alpha: float = 1.0) -> None:
        if not mask.any():
            return
        m = cv2.resize(mask, (self.w, self.h), interpolation=cv2.INTER_AREA).astype(np.float32) * (alpha / 255.0)
        self.out += (np.float32(color) - self.out) * m[..., None]

    @staticmethod
    def _xy(pts) -> np.ndarray:
        """Picture coordinates (Qt's: 0 the left edge of the first pixel) on the fine grid, 4 bits of fraction."""
        return np.round((np.asarray(pts, np.float64).reshape(-1, 2) * SS - 0.5) * 16).astype(np.int32)

    @staticmethod
    def _thick(width: float) -> int:
        return max(1, int(round(width * SS)))

    @staticmethod
    def _dashes(pts: np.ndarray, width: float, closed: bool) -> list:
        """Qt's dash line: dashes four widths long, gaps of two."""
        p = np.asarray(pts, np.float64).reshape(-1, 2)
        if closed:
            p = np.vstack([p, p[:1]])
        seg = np.hypot(*np.diff(p, axis=0).T)
        at = np.concatenate([[0.0], np.cumsum(seg)])
        dash, gap = 4.0 * width, 2.0 * width
        out, s = [], 0.0
        while s < at[-1]:
            e = min(at[-1], s + dash)
            ts = np.concatenate([[s], at[(at > s) & (at < e)], [e]])
            out.append(np.stack([np.interp(ts, at, p[:, 0]), np.interp(ts, at, p[:, 1])], axis=1))
            s = e + gap
        return out

    def lines(self, polys, color, width: float, alpha: float = 1.0, closed: bool = True, dash: bool = False) -> None:
        mask = self._mask()
        pieces = []
        for pts in polys:
            if len(pts) < 2:
                continue
            if dash:
                pieces += [(q, False) for q in self._dashes(pts, width, closed)]
            else:
                pieces.append((pts, closed))
        for pts, c in pieces:
            cv2.polylines(mask, [self._xy(pts)], c, 255, self._thick(width), cv2.LINE_AA, 4)
        self._lay(mask, color, alpha)

    def rings(self, centres, r: float, color, width: float, alpha: float = 1.0) -> None:
        mask = self._mask()
        for c in centres:
            (x, y), = self._xy([c])
            cv2.circle(mask, (int(x), int(y)), int(round(r * SS * 16)), 255, self._thick(width), cv2.LINE_AA, 4)
        self._lay(mask, color, alpha)

    def dots(self, centres, r: float, color, alpha: float = 1.0) -> None:
        mask = self._mask()
        for c in centres:
            (x, y), = self._xy([c])
            cv2.circle(mask, (int(x), int(y)), int(round(r * SS * 16)), 255, -1, cv2.LINE_AA, 4)
        self._lay(mask, color, alpha)

    def letters(self, items, px: float, color, alpha: float = 1.0) -> None:
        """``items``: ``[(text, (x, y) of the middle)]`` in bold letters ``px`` pixels high (an em)."""
        mask = self._mask()
        font = cv2.FONT_HERSHEY_DUPLEX
        thick = max(1, int(round(px * SS / 9.0)))
        (_, cap), _ = cv2.getTextSize("S", font, 1.0, thick)
        scale = 0.72 * px * SS / max(cap, 1)
        for text, (x, y) in items:
            if not text:
                continue
            (tw, th), _ = cv2.getTextSize(text, font, scale, thick)
            org = (int(round(x * SS - tw / 2.0)), int(round(y * SS + th / 2.0)))
            cv2.putText(mask, text, org, font, scale, 255, thick, cv2.LINE_AA)
        self._lay(mask, color, alpha)

    def result(self) -> np.ndarray:
        return np.clip(self.out + 0.5, 0, 255).astype(np.uint8)


class Disc:
    """The disc of one photo as 디스크 C/D shows it (``glaucoma_dialog.DiscTab``, one photo, 2D): cut ``field``
    disc diameters wide, its margin (green) and cup (yellow) as ``G.RING`` points each — put where the photo
    shows them (``auto_fit``) or handed in — the lines of equal depth of its shape (``method``) and where its
    vessels bend. The photo itself is not kept: the three fields' pictures and the shape's texture are."""

    def __init__(self, photo: Photo, method: str = "hybrid"):
        self.image_id, self.photo_eye, self.disc_found = photo.image_id, photo.eye, photo.disc_found
        self.scale_known, self.when, self.caption = photo.scale_known, photo.when, photo.caption
        self.eye_key = photo.eye if photo.eye in ("OD", "OS") else None
        self.method = method if method in disc3d.METHODS else "hybrid"
        self.level = round(disc3d.CUP_LEVEL * 100 / 5) * 5 / 100.0      # (컵 기준 깊이: the slider's steps of 5 %)
        self.field = "normal"
        self.img = self.disc = self.cup = None
        self.state = {"disc": "default", "cup": "default"}
        self.letters_on = True
        self._imgs = {}
        for key, _, factor in DISC_FIELDS:
            crop, _, _ = G.crop_square(photo.rgb, *photo.disc, factor * photo.disc_px)
            self._imgs[key] = G.fit(crop, 800)
        size = np.empty((disc3d.TEX_PX, disc3d.TEX_PX, 3), np.uint8)
        crop, _, _ = G.crop_square(photo.rgb, *photo.disc, DT_EST_FIELD * photo.disc_px)
        self._tex = {DT_EST_FIELD: [np.ascontiguousarray(G.match_size(crop, size))]}
        self._surfaces: dict = {}
        self.set_field("normal")

    def copy(self) -> "Disc":
        """The same disc with lines of its own (the pictures and shapes shared)."""
        d = object.__new__(Disc)
        d.__dict__.update(self.__dict__)
        d.state = dict(self.state)
        d.disc = {"pts": self.disc["pts"].copy()} if self.disc is not None else None
        d.cup = {"pts": self.cup["pts"].copy()} if self.cup is not None else None
        return d

    # -- the picture and the outlines (DiscTab.set_field · reset_outlines · set_outlines · metrics)
    @staticmethod
    def factor(field: str) -> float:
        return {k: f for k, _, f in DISC_FIELDS}[field]

    def set_field(self, field: str) -> None:
        old = (self.factor(self.field), float(self.img.shape[0])) if self.img is not None else None
        self.field = field
        factor = self.factor(field)
        self.img = self._imgs[field]
        side = float(self.img.shape[0])
        if old is not None and self.disc is not None:             # the same places in the new picture
            k = (old[0] / old[1]) * (side / factor)
            sh = side / 2.0 - old[1] / 2.0 * k
            self.disc, self.cup = G.moved(self.disc, k, sh, sh), G.moved(self.cup, k, sh, sh)
        else:
            self.reset_outlines()
            if self.disc_found:
                self.auto_fit()

    def reset_outlines(self) -> None:
        side = float(self.img.shape[0])
        r, c = side / self.factor(self.field) / 2.0, side / 2.0
        self.disc = {"pts": G.ring({"cx": c, "cy": c, "rx": r * 0.95, "ry": r * 1.05})}
        self.cup = {"pts": G.ring({"cx": c, "cy": c, "rx": r * 0.45, "ry": r * 0.50})}
        self.state = {"disc": "default", "cup": "default"}

    def set_outlines(self, disc: dict, cup: dict) -> None:
        self.state = {"disc": "hand", "cup": "hand"}
        self.disc, self.cup = {"pts": G.ring(disc)}, {"pts": G.ring(cup)}

    def disc_mm(self) -> float | None:
        if self.disc is None or not self.scale_known:
            return None
        tall = float(np.ptp(G.curve(self.disc)[:, 1]))
        return discpair.DISC_DIAMETER_MM * tall / (float(self.img.shape[0]) / self.factor(self.field))

    def metrics(self) -> dict | None:
        return G.cdr_metrics(self.disc, self.cup, self.eye_key or "OD", self.disc_mm()) if self.disc else None

    # -- the shape (DiscTab._to_tex · _on_surface · _off_surface · _surface · cup_line · auto_fit · fit_cup)
    def _to_tex(self) -> tuple[float, float]:
        side = float(self.img.shape[0])
        k = (self.factor(self.field) / side) * (disc3d.TEX_PX / DT_EST_FIELD)
        return k, (disc3d.TEX_PX - 1) / 2.0 - side / 2.0 * k

    def _on_surface(self, e: dict, n: int) -> dict:
        k, sh = self._to_tex()
        kh = n / disc3d.TEX_PX
        return G.moved(e, k * kh, (sh + 0.5) * kh - 0.5, (sh + 0.5) * kh - 0.5)

    def _off_surface(self, pts, n: int) -> np.ndarray:
        k, sh = self._to_tex()
        kh = n / disc3d.TEX_PX
        return ((np.asarray(pts, np.float64) + 0.5) / kh - 0.5 - sh) / k

    def surface(self, method: str | None = None, factor: float = DT_EST_FIELD) -> tuple[np.ndarray, dict]:
        method = method or self.method
        key = (factor, "a", method, False)
        if key not in self._surfaces:
            info: dict = {}
            self._surfaces[key] = (disc3d.height_one_photo(self._tex[factor][0], 1.0 / factor, method, info=info), info)
        return self._surfaces[key]

    def cup_line(self, method: str | None = None, level: float | None = None) -> np.ndarray | None:
        if self.img is None or self.disc is None:
            return None
        H, info = self.surface(method)
        if not info.get("cup", True) or not info.get("reliable", True):
            return None
        level = self.level if level is None else level
        found = disc3d.cup_from_surface(H, self._on_surface(self.disc, H.shape[0]), level)
        return self._off_surface(found[1], H.shape[0]) if found else None

    def auto_fit(self) -> None:
        found = G.find_disc_margin(self._tex[DT_EST_FIELD][0], 1.0 / DT_EST_FIELD)
        if found is not None:
            k, sh = self._to_tex()
            self.disc = {"pts": (found["pts"] - sh) / k}
        self.state["disc"] = "auto" if found is not None else "none"
        self.fit_cup()

    def fit_cup(self) -> bool:
        line = self.cup_line()
        if line is not None:
            self.cup = {"pts": G.ring({"poly": line})}
        self.state["cup"] = "auto" if line is not None else "none"
        return line is not None

    def contours(self) -> list:
        """``DiscTab.contours``: ``[(level, (k, 2) picture pixels), …]``."""
        if self.img is None or self.disc is None:
            return []
        H, info = self.surface()
        if not (info.get("cup", True) and info.get("reliable", True)):
            return []
        levels = sorted(set(disc3d.CONTOUR_LEVELS) | {round(self.level, 3)})
        return [(lv, self._off_surface(edge, H.shape[0])) for lv, edge in
                disc3d.depth_contours(H, self._on_surface(self.disc, H.shape[0]), levels)]

    def bends(self) -> tuple[np.ndarray, np.ndarray]:
        """``DiscTab.bends``: where the vessels bend, and whether each is its vessel's outermost bend."""
        none = np.zeros((0, 2)), np.zeros(0, bool)
        if self.img is None:
            return none
        for m in (self.method, "hybrid"):
            b = self.surface(m)[1].get("bends")
            if b is not None and len(b["weight"]):
                break
        else:
            return none
        k, sh = self._to_tex()
        return (b["xy"] * disc3d.TEX_PX - sh) / k, b["weight"] >= 0.4 * float(b["weight"].max())

    # -- drawing (DiscTab.render_2d · _overlay, at the picture's own size)
    def render_2d(self, contours: bool = True, bends: bool = True) -> np.ndarray | None:
        if self.img is None or self.disc is None:
            return None
        u = self.img.shape[1] / 600
        ink = _Ink(self.img)
        if contours:                                               # the lines of equal depth, the cup's dashed
            lines = self.contours()
            ink.lines([p for lv, p in lines if abs(lv - self.level) >= 1e-6], CONTOUR_RGB, 1.0 * u, alpha=120 / 255)
            ink.lines([p for lv, p in lines if abs(lv - self.level) < 1e-6], CONTOUR_RGB, 1.8 * u, alpha=240 / 255,
                      dash=True)
        if bends:
            xy, main = self.bends()
            ink.rings(xy, 6.5 * u, (20, 20, 20), 3.4 * u)
            ink.rings(xy[main], 6.5 * u, BEND_USED, 1.7 * u)
            ink.rings(xy[~main], 6.5 * u, BEND_INNER, 1.7 * u)
        for e, col in ((self.cup, CUP_COLOR), (self.disc, DISC_COLOR)):
            curve = G.curve(e)
            ink.lines([curve], (0, 0, 0), 4.2 * u, alpha=130 / 255)    # (seen on a pale cup too)
            ink.lines([curve], col, 2.2 * u)
        for e, col in ((self.cup, CUP_COLOR), (self.disc, DISC_COLOR)):
            ink.dots(e["pts"], 5.5 * u + 0.75 * u, INK)
            ink.dots(e["pts"], 5.5 * u - 0.75 * u, col)
        mid = G.centre(self.disc)                                  # the middles: the disc's a ring, the cup's a dot
        ink.rings([mid], 9.5 * u, INK, 4.4 * u)
        ink.rings([mid], 9.5 * u, DISC_COLOR, 2.4 * u)
        ink.dots([G.centre(self.cup)], 4.5 * u + 0.75 * u, INK)
        ink.dots([G.centre(self.cup)], 4.5 * u - 0.75 * u, CUP_COLOR)
        if self.letters_on:
            names = G.ring_names(self.eye_key) if self.eye_key else ("S", "", "?", "", "I", "", "?", "")
            items = []
            for i in (0, 2, 4, 6):
                x, y = self.disc["pts"][i]
                d = math.hypot(x - mid[0], y - mid[1]) or 1.0
                items.append((names[i], (x + (x - mid[0]) / d * 17 * u, y + (y - mid[1]) / d * 17 * u)))
            px = max(8, round(15 * u))
            ink.letters([(t, (x + 1.2 * u, y + 1.2 * u)) for t, (x, y) in items], px, (0, 0, 0), alpha=200 / 255)
            ink.letters(items, px, (255, 255, 255))
        return ink.result()


def _disc_of(req, row, method: str) -> Disc | None:
    """The disc of a photo, auto-fitted at 보통 (kept: the shapes take a while) — None: it cannot be read."""
    key = (row["id"], version(row), method)

    def make():
        rgb = _read(req, row)
        if rgb is None:
            return None
        with req.work():
            return Disc(glaucoma_photo(row, rgb), method)
    d = _kept(_discs, key, make, DISCS_KEPT)
    if d is None:
        with _LOCK:
            _discs.pop(key, None)
    return d


# =====================================================================================================
# OD · OS 비교
# =====================================================================================================
def _points(v) -> np.ndarray | None:
    if v is None or v == "":
        return None
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            raise ValueError("outline") from None
    try:
        p = np.asarray(v, np.float64).reshape(-1, 2)
    except (TypeError, ValueError):
        raise ValueError("outline") from None
    if len(p) < 3 or len(p) > 400 or not np.isfinite(p).all():
        raise ValueError("outline")
    return p


def _method(req, key: str = "method") -> str:
    m = req.str(key) or getattr(req.settings, "disc3d_method", "hybrid")
    return m if m in disc3d.METHODS else "hybrid"


def _fellow(req) -> dict:
    """This eye's disc (``id``: its lines as 디스크 C/D has them — ``disc`` · ``cup`` points in the picture of
    ``field``, ``eye``, ``method``, ``level``, ``contours`` · ``bends`` — or as fitted at first) and the other
    eye's (``FellowTab.refresh``)."""
    first = _first(req)
    _analysable(first)
    method = _method(req)
    base = _disc_of(req, first, method)
    if base is None:
        name = Path(first["original_path"] or first["file_path"] or "").name
        raise EditError(f"영상을 열 수 없습니다: {name}")
    mine = base.copy()
    eye = req.str("eye", "\0")
    if eye != "\0":
        mine.eye_key = eye if eye in ("OD", "OS") else None
    field = req.str("field", "normal")
    if field not in {k for k, _, _ in DISC_FIELDS}:
        raise ValueError("field")
    if field != mine.field:
        mine.set_field(field)
    if req.has("level"):
        level = round(float(np.clip(req.float("level"), 0.10, 0.80)) * 20) / 20
        if abs(level - mine.level) > 1e-9:
            mine.level = level
            mine.fit_cup()
    disc, cup = _points(req.get("disc")), _points(req.get("cup"))
    if disc is not None and cup is not None:
        mine.set_outlines({"pts": disc} if len(disc) == G.RING else {"poly": disc},
                          {"pts": cup} if len(cup) == G.RING else {"poly": cup})
    out = {"first": first, "mine": mine, "other": None, "other_row": None,
           "contours": req.bool("contours", True), "bends": req.bool("bends", True)}
    if mine.eye_key not in ("OD", "OS"):
        return out
    other_row = fellow_row(req.db, first, mine.eye_key)
    if other_row is None:
        return out
    if req.has("other") and req.int("other") != other_row["id"]:
        raise EditError("반대쪽 눈의 사진이 바뀌었습니다. 다시 여세요.")
    o = _disc_of(req, other_row, _method(req, "other_method"))
    if o is None or o.photo_eye != F.other_eye(mine.eye_key):
        return out
    other = o.copy()
    if other.field != mine.field:
        other.set_field(mine.field)               # the same number of disc diameters in both
    out.update(other=other, other_row=other_row)
    return out


def _fellow_pictures(state: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """``(this eye, the other eye, the other eye turned left ↔ right without its letters)`` of one size."""
    mine, other = state["mine"], state["other"]
    if other is None:
        return None
    a = mine.render_2d(state["contours"], state["bends"])
    b = other.render_2d()
    other.letters_on = False                         # the one turned left ↔ right: no S · N · I · T on it
    try:
        plain = other.render_2d()
    finally:
        other.letters_on = True
    if a is None or b is None or plain is None:
        return None
    return a, G.match_size(b, a), F.mirrored(G.match_size(plain, a))


def _cds(state: dict) -> dict:
    mine, other = state["mine"], state["other"]
    out = {"OD": None, "OS": None}
    if mine.eye_key in out:
        out[mine.eye_key] = mine.metrics()
        if other is not None:
            out[F.other_eye(mine.eye_key)] = other.metrics()
    return out


def fellow_note(cds: dict) -> str:
    bits = [f"{e} {cds[e]['vertical']:.2f}" for e in ("OD", "OS") if cds[e]]
    return "녹내장 분석 — OD · OS 비교" + (f" (수직 C/D {' · '.join(bits)})" if bits else "")


def _outline(e) -> list:
    return np.round(np.asarray(e["pts"], np.float64), 2).tolist() if e is not None else None


@action(AREA, "fellow")
def fellow(req):
    """Both eyes' C/D and their difference (``FellowTab._report``), the pictures' size and what they are."""
    state = _fellow(req)
    mine, other, first = state["mine"], state["other"], state["first"]
    cds = _cds(state)
    diff, said = F.compare(*(cds[e]["vertical"] if cds[e] else None for e in ("OD", "OS")))
    rows = []
    for e in ("OD", "OS"):
        x = cds[e]
        rows.append({"eye": e, "here": e == mine.eye_key,
                     "vertical": x["vertical"] if x else None, "area": x["area"] if x else None})
    who, pid = patient_bits(req.db, first)
    other_row = state["other_row"]
    h = w = int(mine.img.shape[0])
    return {
        "id": first["id"], "eye": mine.eye_key, "other_eye": F.other_eye(mine.eye_key),
        "ok": other is not None, "none": "" if other is not None else NONE_TEXT,
        "title": f"{who}  ·  {mine.eye_key or '눈 미상'}", "patient_ref": first["patient_ref"],
        "stem": "_".join(x for x in (pid, "glaucoma", first["exam_date"] or "") if x),
        "version": version(first), "rows": rows, "diff": diff, "said": said, "asymmetry": F.ASYMMETRY,
        "note": fellow_note(cds), "field": mine.field, "method": mine.method, "level": mine.level,
        "disc": _outline(mine.disc), "cup": _outline(mine.cup), "state": mine.state,
        "warn": "" if mine.disc_found else "⚠ 유두를 찾지 못해 예상 위치입니다",
        "other": None if other_row is None or other is None else {
            "id": other_row["id"], "day": (other_row["exam_date"] or ""), "caption": other.caption,
            "eye": other.photo_eye},
        "mine": {"caption": mine.caption, "day": mine.when[:10]},
        "width": w, "height": h, "modes": FELLOW_MODES, "flick_ms": FLICK_MS,
    }


def _fellow_compose(pics, eye: str | None, mode: str, flip: bool, t: float) -> np.ndarray:
    """``FellowTab.compose``."""
    a, b, turned = pics
    if mode == "side":
        od, os_ = (a, b) if eye == "OD" else (b, a)
        return F.side_by_side(od, os_)
    if mode == "flick":
        return turned if flip else a
    return F.blend(a, turned, t)


@action(AREA, "fellow_image")
def fellow_image(req):
    """One of the pictures: ``which`` = ``a`` (this eye, with its lines), ``b`` (the other eye) or ``turned``
    (the other eye turned left ↔ right) — a JPEG."""
    state = _fellow(req)
    with req.work():
        pics = _fellow_pictures(state)
    if pics is None:
        raise LookupError("fellow")
    which = {"a": 0, "b": 1, "turned": 2}.get(req.str("which", "a"))
    if which is None:
        raise ValueError("which")
    return Reply.jpeg(pics[which], 95)


def _fellow_mode(req) -> tuple[str, bool, float]:
    mode = req.str("mode", "side")
    if mode not in {m[0] for m in FELLOW_MODES}:
        raise ValueError("mode")
    t = round(float(np.clip(req.float("t", 50.0), 0.0, 100.0)) / 5) * 5 / 100.0
    return mode, req.bool("flip"), t


@action(AREA, "fellow_picture")
def fellow_picture(req):
    """The picture of the mode (``mode`` side · flick (``flip``: the other eye now) · blend (``t`` %)), as the
    tab shows it — a PNG (``fmt=jpg``: a JPEG)."""
    state = _fellow(req)
    mode, flip, t = _fellow_mode(req)
    with req.work():
        pics = _fellow_pictures(state)
        if pics is None:
            raise LookupError("fellow")
        img = _fellow_compose(pics, state["mine"].eye_key, mode, flip, t)
    return Reply.jpeg(img, 95) if req.str("fmt") == "jpg" else Reply.png(img)


# =====================================================================================================
# 환자 기록에 저장 (GlaucomaDialog.save_to_record · main_window._save_glaucoma)
# =====================================================================================================
def _overlay_rgba(data) -> np.ndarray | None:
    """The page's writing over the picture (the dates of 시간별 비교): a PNG with transparency (a data URL)."""
    if not data:
        return None
    if not isinstance(data, str):
        raise ValueError("overlay")
    raw = data.split(",", 1)[1] if data.startswith("data:") else data
    try:
        blob = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("overlay") from None
    if len(blob) > SAVE_MAX or not blob.startswith(b"\x89PNG"):
        raise ValueError("overlay")
    try:
        with Image.open(io.BytesIO(blob)) as img:
            if img.width * img.height > 40_000_000:
                raise ValueError("overlay")
            return np.asarray(img.convert("RGBA"))
    except (OSError, Image.DecompressionBombError):
        raise ValueError("overlay") from None


def with_overlay(rgb: np.ndarray, rgba: np.ndarray | None) -> np.ndarray:
    """``rgb`` with the page's writing laid over it (the same size)."""
    if rgba is None:
        return rgb
    if rgba.shape[:2] != rgb.shape[:2]:
        raise ValueError("overlay size")
    a = rgba[..., 3:4].astype(np.float32) / 255.0
    out = rgb.astype(np.float32) * (1.0 - a) + rgba[..., :3].astype(np.float32) * a
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def save_glaucoma(req, rgb: np.ndarray, note: str, eye: str | None, image_ids, *, expected_patient=...,
                  expected_sources=None) -> int:
    """Store an analysis picture as a new photo of the patient (modality ``glaucoma``)."""
    rows = [req.db.get_image(int(i)) for i in image_ids]
    if not rows or any(row is None for row in rows):
        raise EditError("원본 사진이 없거나 삭제되었습니다. 분석을 다시 여세요.")
    refs = {row["patient_ref"] for row in rows}
    if len(refs) != 1 or (expected_patient is not ... and refs != {expected_patient}):
        raise EditError("사진의 환자 소속이 바뀌었습니다. 분석을 다시 여세요.")
    if expected_sources is not None and any(version(row) != expected_sources.get(str(row["id"])) for row in rows):
        raise EditError("원본 사진 정보가 바뀌었습니다. 분석을 다시 여세요.")
    if len(rows) > 1:
        eyes = {glaucoma_eye(row) for row in rows}
        if None in refs or eye not in ("OD", "OS") or eyes != {eye}:
            raise EditError("같은 눈(OD 또는 OS)이 확인된 사진만 함께 저장할 수 있습니다.")
    return req.add_derived(
        rows[0], rgb, note, suffix="녹내장", derived_from=[r["id"] for r in rows],
        laterality=eye if eye in ("OD", "OS") else None, modality="glaucoma",
        fov_deg=None, fov_type=None, projection=None, circle_cx=None, circle_cy=None, circle_r=None,
        disc_x=None, disc_y=None, fovea_x=None, fovea_y=None)


def _versions(req) -> dict | None:
    v = req.get("versions")
    if v is None:
        return None
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            raise ValueError("versions") from None
    if not isinstance(v, dict):
        raise ValueError("versions")
    return {str(k): str(x) for k, x in v.items()}


@action(AREA, "save", method="POST", write=True)
def save(req):
    """환자 기록에 저장: the picture of 시간별 비교 (``kind=timeline``: its state as ``timeline_picture`` takes it,
    ``overlay`` the dates the page writes on it) or of OD · OS 비교 (``kind=fellow``: as ``fellow_picture``) as a
    new photo of the patient, as the viewer saves it. ``patient_ref`` · ``versions``: the patient and the
    photos as they were when the window was opened."""
    kind = req.str("kind")
    if kind == "timeline":
        shown, _laid_, _fits_, img, note = _timeline_state(req)
        if img is None:
            raise EditError("저장할 분석 화면이 없습니다")
        rgb = with_overlay(img, _overlay_rgba(req.get("overlay")))
        ids = [r["id"] for r in shown]
        eyes = {glaucoma_eye(r) for r in shown}
        eye = eyes.pop() if len(eyes) == 1 else None
    elif kind == "fellow":
        state = _fellow(req)
        mode, flip, t = _fellow_mode(req)
        with req.work():
            pics = _fellow_pictures(state)
            if pics is None:
                raise EditError("저장할 분석 화면이 없습니다")
            rgb = _fellow_compose(pics, state["mine"].eye_key, mode, flip, t)
        note = fellow_note(_cds(state))
        ids, eye = [state["first"]["id"]], state["mine"].eye_key   # (kept with the eye being analysed)
    else:
        raise ValueError("kind")
    if len(ids) > 1 and eye not in ("OD", "OS"):
        raise EditError(NEED_SAME_EYE)
    expected = req.get("patient_ref", ...)             # (absent: not checked · null: 미분류)
    if expected is not ... and expected is not None:
        expected = req.int("patient_ref")
    new_id = save_glaucoma(req, rgb, note, eye, ids, expected_patient=expected, expected_sources=_versions(req))
    return {"id": new_id, "note": note, "said": f"환자 기록에 새 사진으로 저장했습니다 — {note}"}
