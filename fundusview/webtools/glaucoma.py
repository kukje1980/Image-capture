"""녹내장 분석 on the web page (``web/t_glaucoma.js``): the viewer's 녹내장 분석 window
(``ui/glaucoma_dialog.py``) answered with the same Qt-free code — ``glaucoma``, ``disc3d``, ``discpair``.

The window's tabs, as the viewer has them:

* **디스크 C/D · 3D** — the photo cut round its disc, the disc and cup outlines (eight points each) fitted on it
  (``auto_fit`` · ``fit_cup``), the C/D, the rim (ISNT · DDLS) and how the shape was estimated (밝기 · 혈관 꺾임 ·
  하이브리드, or the parallax of two photos of one day); and the same lines on the disc turned as a surface (the
  page turns it itself — WebGL — on the heights and the texture sent from here; what is saved is
  ``disc3d.render``'s picture, as in the viewer) — and 전체 안저 3D, the whole photographed field turned as the eye's
  bowl with the disc's hollow in it (the page turns the bowl and the hollow by their sliders: ``whole_parts``).
  :class:`DiscCore` is the arithmetic of ``DiscTab`` without its widgets: the page keeps the tab's state (the
  outlines, the choices) and sends it with each request.
* **그린 필터** — the whole photo through the green filter, red-free or as taken; findings marked on it are named
  by clock hour, Garway-Heath sector and the visual field they match (``glaucoma.sector_info``).
* **경과 비교** — an earlier and a later photo of one eye cut round their discs, laid on each other (``find_turn`` ·
  ``find_shift``) and flicked, mixed or compared (``diff_map``).
* **환자 설명** — the stages of glaucoma, a model (``glaucoma.explain_picture``).

스테레오 보기 · 시간별 비교 · OD · OS 비교 are other areas' tabs (stereo · compare). What a tab shows is saved into
the patient's record as the viewer saves it (``main_window._save_glaucoma``): a new photo, modality "glaucoma".

The parts of the window's code that live in its Qt widgets are written here again without Qt, with the
viewer's names, constants and words: ``_disc_source`` · ``_glaucoma_photo`` · ``_glaucoma_eye`` ·
``_build_glaucoma`` · ``_save_glaucoma`` (main_window.py) and ``DiscTab`` · ``WideTab`` · ``_PairTab`` ·
``ProgressTab`` · ``ExplainTab`` (glaucoma_dialog.py).
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image

from . import Reply, action
from .. import detach, disc3d, discpair, imaging, measure, relief, webapi
from .. import glaucoma as G
from ..edits import EditError
from ..models import MODALITY_LABELS
from ..profiles import get_profile
from ..timeline import common_eye

# -- the viewer's words and numbers (ui/glaucoma_dialog.py) --------------------------------------------------
NEED_PAIR = ("사진 두 장이 필요합니다.\n\n사진 목록에서 같은 눈의 사진 두 장을 차례로 클릭해 고른 뒤 (몽타주처럼)\n"
             "[Glaucoma]를 다시 누르세요.")
NEED_ONE = "분석할 사진이 없습니다."
NEED_SAME_EYE = "같은 눈(OD 또는 OS)이 확인된 사진 두 장이 필요합니다.\n다른 눈이나 눈 미상 사진은 한 장씩 분석하세요."
REGIONS = (("disc", "유두 주변", 5.0), ("wide", "넓게", 10.0), ("full", "사진 전체", 0.0))
PAIR_PX = 720
PAIR_LIMIT = 60.0                 # _PairTab.LIMIT_X · LIMIT_Y
DISC_FIELDS = (("near", "가깝게", 2.5), ("normal", "보통", 3.5), ("wide", "넓게", 5.0))
DT_EST_FIELD = 3.5
DT_SPREAD = 0.10
DT_STATE = {"auto": "자동", "hand": "직접", "none": "못 찾음", "default": "기본 크기"}
S3_ONE = "사진 한 장의 밝기로 추정한 모양입니다 (창백한 곳 = 깊은 곳). 실제 깊이를 잰 것이 아닙니다."
S3_SPREAD = 0.10
S3_METHODS = (("pallor", "밝기", "창백한 곳 = 깊은 곳"),
              ("vessels", "혈관 꺾임", "혈관이 지나는 모양(꺾임 · 몰림)으로 읽은 컵 경계 — 색은 쓰지 않음"),
              ("hybrid", "하이브리드", "혈관 모양과 밝기를 함께 읽은 경계, 바닥 모양은 밝기"))
S3_METHOD_NAMES = {k: name for k, name, _ in S3_METHODS}
S3_STEREO_METHODS = (("parallax", "시차", "두 사진의 시차로 계산한 깊이 그대로"),
                     ("parallax_vessels", "시차 + 혈관 꺾임",
                      "깊이는 시차, 컵 경계는 혈관이 꺾이는 곳 (꺾임이 없는 쪽은 시차 그대로)"))
S3_STEREO_NAMES = {k: name for k, name, _ in S3_STEREO_METHODS}
S3_COMPARE_PX = 420
S3_GAP = 8
BEND_USED = (63, 224, 255)
BEND_INNER = (255, 92, 200)
DISC_RGB, CUP_RGB = (0x30, 0xD1, 0x58), (0xFF, 0xD6, 0x0A)       # theme.GREEN · theme.YELLOW
WHOLE_MESH = 512         # 전체 안저 3D: the side of the surface the page turns (the viewer solves it on disc3d.SOLVE_PX)
WHOLE_LINE = (2, 1)      # … the C/D lines over its picture: cv2's widths nearest the viewer's pens (3.4 · 1.7 px)
RD_SHADE = 0.24          # 망막박리 on the whole field (glaucoma_dialog.RD_SHADE): the lifted retina's slope lights the photo
RD_HEIGHT = 55           # … 박리 높이 (추정) at first
WD_KINDS = ["RNFL 결손", "디스크 출혈", "기타"]
WD_LOOKS = ("green", "redfree", "color")
WD_NAMES = {"green": "그린 필터", "redfree": "레드프리", "color": "컬러"}
PG_MODES = ("flick", "blend", "diff")
SKIP = ("anterior", "disc", "glaucoma")            # pictures that are no photo of the retina to analyse
NOT_SERIES = ("anterior", "disc", "glaucoma", "montage")
TEX_JPEG = 92
SAVE_MAX = 40 * 1024 ** 2                          # a picture sent to be saved
SAVE_SIDE = 8000


# -- the photos ---------------------------------------------------------------------------------------------
@dataclass
class Photo:
    """One photo of the window (glaucoma_dialog.Photo) — and what its cached work stands on (``key``). Its
    pixels are read when first asked for (``load``): most requests are answered from what is cached."""
    image_id: int
    load: Callable[[], np.ndarray] = field(repr=False)
    eye: str | None
    disc: tuple[float, float]
    disc_px: float
    fovea: tuple[float, float] | None = None
    disc_found: bool = True
    when: str = ""
    caption: str = ""
    scale_known: bool = False
    key: tuple = ()
    size: tuple[int, int] = (0, 0)        # (width, height)
    geometry: object | None = field(default=None, repr=False)    # measure.Geometry (전체 안저 3D)
    meta: dict | None = field(default=None, repr=False)          # the photo's meta_json (its detachment kept in "rd")
    _rgb: np.ndarray | None = field(default=None, repr=False)

    @property
    def rgb(self) -> np.ndarray:
        if self._rgb is None:
            self._rgb = self.load()
        return self._rgb

    @property
    def day(self) -> str:
        return self.when[:10]


def eye_of(row) -> str | None:
    """main_window._glaucoma_eye: the photo's eye, or where its disc lies in the image circle."""
    if row["laterality"] in ("OD", "OS"):
        return row["laterality"]
    if row["disc_x"] is not None and row["circle_r"]:
        return imaging.laterality_from_disc((row["disc_x"], row["disc_y"]),
                                            (row["circle_cx"], row["circle_cy"], row["circle_r"]))
    return None


def version(row) -> str:
    """main_window._analysis_source_version, as a short word the page hands back when it saves."""
    return hashlib.sha1(repr(tuple(sorted(dict(row).items()))).encode("utf-8")).hexdigest()[:20]


def _disc_source(row, size: tuple[int, int], pixels: Callable[[], np.ndarray]):
    """main_window._disc_source: ``(disc, geometry, when, caption, found)`` of a photo ``size`` (w, h) large."""
    prof = get_profile(row["profile"])
    circle = ((row["circle_cx"], row["circle_cy"], row["circle_r"]) if row["circle_r"]
              else imaging.detect_circle(pixels()))
    geo = measure.Geometry(*circle, fov_deg=row["fov_deg"] or prof.fov_deg,
                           fov_type=row["fov_type"] or prof.fov_type,
                           projection=row["projection"] or prof.projection,
                           viewpoint=prof.viewpoint, radial_c=prof.radial_c)
    eye = row["laterality"] if row["laterality"] in ("OD", "OS") else None
    if row["disc_x"] is not None:
        disc, found = (row["disc_x"], row["disc_y"]), "saved"
    else:
        disc, found = discpair.expected_disc(geo, eye, size), "estimated"
    when = f"{row['exam_date'] or ''} {row['exam_time'] or ''}".strip()
    fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
    caption = "  ·  ".join(x for x in (when or "검사일 미상", row["device"] or prof.name, fov,
                                       MODALITY_LABELS.get(row["modality"] or "", "")) if x)
    return disc, geo, when, caption, found


def _row_meta(row) -> dict:
    """main_window._row_meta: a photo's ``meta_json`` as a dict ({} when it has none or it cannot be read)."""
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except (TypeError, ValueError, KeyError, IndexError):
        return {}
    return meta if isinstance(meta, dict) else {}


def make_photo(req, row) -> Photo:
    """main_window._glaucoma_photo. The size is the row's (the pixels' at import) — read from the file only
    when the row does not have it."""
    got: list = []

    def pixels() -> np.ndarray:
        if not got:
            got.append(req.pixels(row))
        return got[0]
    size = (int(row["width"] or 0), int(row["height"] or 0))
    if not (size[0] > 0 and size[1] > 0):
        size = (pixels().shape[1], pixels().shape[0])
    disc, geo, when, caption, found = _disc_source(row, size, pixels)
    fovea = (row["fovea_x"], row["fovea_y"]) if row["fovea_x"] is not None else None
    path = webapi.image_path(row)
    if path is None:
        raise LookupError("file")
    key = (row["id"], version(row), webapi.WebService._file_key(path))
    return Photo(row["id"], pixels, eye_of(row), (float(disc[0]), float(disc[1])),
                 float(discpair.disc_diameter_px(geo, disc, size)), fovea, found == "saved", when, caption,
                 scale_known=bool(geo is not None and geo.r > 0 and geo.fov_deg), key=key, size=size, geometry=geo,
                 meta=_row_meta(row))


def _analysable(row) -> None:
    if row["modality"] in SKIP:
        raise EditError(f"{MODALITY_LABELS[row['modality']]} 사진은 분석할 수 없습니다.")


def _photos(req, key: str = "ids", n: int = 2) -> list[Photo]:
    """The photos ``key`` names (the first one the photo looked at), as the window was opened with them."""
    rows = req.rows(key)[:n]
    if not rows:
        raise ValueError(key)
    for row in rows:
        _analysable(row)
    if len(rows) == 2 and rows[0]["patient_ref"] != rows[1]["patient_ref"]:
        raise EditError("서로 다른 환자의 사진입니다.")
    return [make_photo(req, row) for row in rows]


# -- what the work keeps (a few photos' textures and shapes) ----------------------------------------------------
_CACHE: OrderedDict = OrderedDict()
_CACHE_MAX = 64
_LOCK = threading.Lock()


def _cached(key, make):
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    value = make()
    with _LOCK:
        _CACHE[key] = value
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return value


def _jpeg(rgb: np.ndarray, quality: int = TEX_JPEG) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(rgb[..., :3])).save(buf, "JPEG", quality=quality, subsampling=0)
    return buf.getvalue()


def _pts(a, nd: int = 2) -> list:
    return np.round(np.asarray(a, np.float64), nd).tolist()


def _place(v) -> tuple[float, float] | None:
    """A place the page sent (``[x, y]`` or ``"x,y"`` — 단면's point, texture pixels); None: none or not a place."""
    if v is None or v == "":
        return None
    try:
        x, y = (float(t) for t in (v.split(",") if isinstance(v, str) else v))
    except (TypeError, ValueError):
        return None
    return (x, y) if math.isfinite(x) and math.isfinite(y) else None


def _outline(v, what: str) -> dict | None:
    """An outline the page sent: its ``G.RING`` points."""
    if v is None or v == "":
        return None
    try:
        if isinstance(v, str):                     # (a GET request's JSON)
            v = json.loads(v)
        a = np.asarray(v, np.float64).reshape(-1, 2)
    except (TypeError, ValueError):
        raise ValueError(what) from None
    if len(a) != G.RING or not np.isfinite(a).all():
        raise ValueError(what)
    return {"pts": a}


# -- 디스크 C/D · 3D ----------------------------------------------------------------------------------------------
def s3_status(method: str, info: dict) -> str:
    """glaucoma_dialog.s3_status: what the one-photo shape of ``method`` stands on."""
    if method == "pallor":
        return S3_ONE
    b = info.get("bends") or {}
    k = len(b.get("r", ()))
    dots = f"꺾임 {k}곳은 점으로 표시" if k else "뚜렷한 꺾임은 찾지 못함"
    if method == "vessels":
        if not info.get("cup"):
            return ("혈관을 충분히 찾지 못했습니다 — 디스크가 작게 찍혔거나 흐린 사진입니다. 그림의 오목한 곳은 자리만 "
                    "채운 것입니다. [밝기]나 [하이브리드]로 보세요.")
        return (f"혈관이 지나는 모양으로 읽은 컵 경계입니다 ({dots}) — 전문가가 경계를 표시한 사진으로 맞춘 추정입니다. "
                "색은 쓰지 않으며 깊이는 정해 둔 모양입니다 — 실제 깊이를 잰 것이 아닙니다.")
    if not info.get("support"):
        return "혈관도 창백한 곳도 뚜렷하지 않아 [밝기]와 같은 모양입니다. " + S3_ONE
    return (f"경계는 혈관이 지나는 모양과 밝기를 함께 읽은 것 ({dots} — 전문가가 경계를 표시한 사진으로 맞춘 추정), "
            "바닥 모양은 밝기로 추정한 모양입니다. 실제 깊이를 잰 것이 아닙니다.")


def _texs(photos: list[Photo], factor: float) -> list:
    """DiscTab._texs: the photos cut round their discs, ``factor`` disc diameters wide, at ``disc3d.TEX_PX`` —
    the second moved onto the first."""
    def make():
        size = np.empty((disc3d.TEX_PX, disc3d.TEX_PX, 3), np.uint8)
        out = []
        for ph in photos:
            crop, _, _ = G.crop_square(ph.rgb, *ph.disc, factor * ph.disc_px)
            out.append(np.ascontiguousarray(G.match_size(crop, size)))
        if len(out) == 2:
            out[1] = np.ascontiguousarray(G.shifted(out[1], *G.find_shift(out[0], out[1])))
        return out
    return _cached(("tex", tuple(p.key for p in photos), factor), make)


class DiscCore:
    """DiscTab without its widgets: the picture, the two outlines, the shape and what is said of them. The page
    keeps the state (``field`` · ``source`` · ``method`` · ``stereo_method`` · ``flip`` · ``level`` (%) · ``eye`` ·
    the outlines and where they stand); every request builds one of these on it."""

    def __init__(self, photo: Photo | None, second: Photo | None = None, *, field: str = "normal",
                 source: str = "a", method: str = "hybrid", stereo_method: str = "parallax_vessels",
                 flip: bool = False, level: float = disc3d.CUP_LEVEL * 100, eye: str | None = None):
        self.photo = photo
        self.photos = [photo] if photo is not None else []
        if photo is not None and second is not None and common_eye((photo, second)) is not None:
            self.photos.append(second)
        self.same_eye = len(self.photos) == 2
        self.follow_up = self.same_eye and len({p.day for p in self.photos if p.day}) == 2
        self.stereo_ok = self.same_eye and not self.follow_up
        self.source = "stereo" if source == "stereo" and self.stereo_ok else "a"
        self.method = method if method in disc3d.METHODS else "hybrid"
        self.stereo_method = stereo_method if stereo_method in disc3d.STEREO_METHODS else "parallax_vessels"
        self.flip = bool(flip)
        self.level = float(min(80.0, max(10.0, round(float(level) / 5.0) * 5.0)))     # (the slider: 10…80, by 5)
        self.eye_key = eye if eye in ("OD", "OS") else None
        self.field = field if field in {k for k, _, _ in DISC_FIELDS} else "normal"
        self.state = {"disc": "default", "cup": "default"}
        self.img = self.disc = self.cup = None
        self._by: dict | None = None                     # each way's vertical C/D (report)
        if photo is not None:
            self._frame()

    # -- the picture and the outlines
    def _factor(self, field: str | None = None) -> float:
        return {k: f for k, _, f in DISC_FIELDS}[field or self.field]

    def _frame(self) -> None:
        ph, factor = self.photo, self._factor()

        def make():
            crop, _, _ = G.crop_square(ph.rgb, *ph.disc, factor * ph.disc_px)
            return G.fit(crop, 800)
        self.img = _cached(("img", ph.key, factor), make)

    @property
    def side(self) -> int:
        return int(self.img.shape[0]) if self.img is not None else 0

    def moved_from(self, old_field: str, old_side: float) -> None:
        """set_field: the outlines (in the picture of ``old_field``, ``old_side`` px) to the same places in this one."""
        k = (self._factor(old_field) / float(old_side)) * (self.side / self._factor())
        sh = self.side / 2.0 - float(old_side) / 2.0 * k
        self.disc, self.cup = G.moved(self.disc, k, sh, sh), G.moved(self.cup, k, sh, sh)

    def start(self) -> None:
        """What the tab does when it opens: a stereo pair's parallax (unless the two are no pair after all), the
        outlines at a disc's size, then — a photo whose disc was found — where the photo puts them."""
        if self.stereo_ok:
            found = self._surface("stereo")
            if found is not None and found[1].get("reliable", True):
                self.source = "stereo"
        self.reset_outlines()
        if self.photo.disc_found:
            self.auto_fit()

    def manual_fit(self) -> None:
        self.reset_outlines()
        self.state = {"disc": "hand", "cup": "hand"}

    def reset_outlines(self) -> None:
        side = float(self.side)
        r, c = side / self._factor() / 2.0, side / 2.0
        self.disc = {"pts": G.ring({"cx": c, "cy": c, "rx": r * 0.95, "ry": r * 1.05})}
        self.cup = {"pts": G.ring({"cx": c, "cy": c, "rx": r * 0.45, "ry": r * 0.50})}
        self.state = {"disc": "default", "cup": "default"}

    def disc_mm(self) -> float | None:
        if self.photo is None or self.disc is None or not self.photo.scale_known:
            return None
        tall = float(np.ptp(G.curve(self.disc)[:, 1]))
        return discpair.DISC_DIAMETER_MM * tall / (float(self.side) / self._factor())

    def metrics(self) -> dict | None:
        return G.cdr_metrics(self.disc, self.cup, self.eye_key or "OD", self.disc_mm()) if self.disc else None

    # -- the shape
    def _to_tex(self) -> tuple[float, float]:
        side = float(self.side)
        k = (self._factor() / side) * (disc3d.TEX_PX / DT_EST_FIELD)
        return k, (disc3d.TEX_PX - 1) / 2.0 - side / 2.0 * k

    def _to_display(self) -> tuple[float, float]:
        side = float(self.side)
        k = disc3d.TEX_PX / side
        return k, (disc3d.TEX_PX - 1) / 2.0 - side / 2.0 * k

    def _on_surface(self, e: dict, n: int) -> dict:
        k, sh = self._to_tex()
        kh = n / disc3d.TEX_PX
        return G.moved(e, k * kh, (sh + 0.5) * kh - 0.5, (sh + 0.5) * kh - 0.5)

    def _off_surface(self, pts, n: int) -> np.ndarray:
        k, sh = self._to_tex()
        kh = n / disc3d.TEX_PX
        return ((np.asarray(pts, np.float64) + 0.5) / kh - 0.5 - sh) / k

    def current_method(self, source: str | None = None) -> str:
        return self.stereo_method if (source or self.source) == "stereo" else self.method

    def family(self) -> tuple:
        return S3_STEREO_METHODS if self.source == "stereo" else S3_METHODS

    def method_name(self) -> str:
        if self.source == "stereo":
            return "스테레오 " + S3_STEREO_NAMES[self.stereo_method]
        return S3_METHOD_NAMES[self.method]

    def _surface(self, source: str | None = None, method: str | None = None,
                 factor: float = DT_EST_FIELD) -> tuple[np.ndarray, dict] | None:
        source = source or self.source
        if self.photo is None or (source != "a" and len(self.photos) < 2):
            return None
        if source == "stereo" and not self.stereo_ok:
            return None
        method = method or self.current_method(source)
        flip = source == "stereo" and self.flip
        photos = self.photos if source != "a" else self.photos[:1]
        key = ("surface", tuple(p.key for p in self.photos) if source != "a" else (self.photo.key,),
               factor, source, method, flip)

        def make():
            tex, frac = _texs(self.photos if source != "a" else photos, factor), 1.0 / factor
            if source == "stereo":
                draw = disc3d.height_stereo_vessels if method == "parallax_vessels" else disc3d.height_from_stereo
                return draw(tex[0], tex[1], frac, flip=flip)
            info: dict = {}
            return disc3d.height_one_photo(tex[source == "b"], frac, method, info=info), info
        return _cached(key, make)

    def cup_line(self, method: str | None = None, level: float | None = None,
                 source: str | None = None) -> np.ndarray | None:
        if self.img is None or self.disc is None:
            return None
        found = self._surface(source, method)
        if found is None:
            return None
        H, info = found
        if not info.get("cup", True) or not info.get("reliable", True):
            return None
        level = self.level / 100.0 if level is None else level
        found = disc3d.cup_from_surface(H, self._on_surface(self.disc, H.shape[0]), level)
        return self._off_surface(found[1], H.shape[0]) if found else None

    def auto_fit(self) -> None:
        if self.img is None:
            return
        found = G.find_disc_margin(_texs(self.photos[:1], DT_EST_FIELD)[0], 1.0 / DT_EST_FIELD)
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

    def shape_text(self) -> tuple[str, bool]:
        """DiscTab._shape_text."""
        found = self._surface()
        if found is None:
            return "", False
        info = found[1]
        if self.source != "stereo":
            return s3_status(self.method, info), self.method == "vessels" and not info.get("cup")
        px = info.get("parallax", 0.0)
        text = f"두 사진의 시차로 계산한 깊이입니다 (최대 시차 {px:.1f} px · 상대값, 길이 아님)."
        if not info.get("enough", True):
            return (f"시차 부족 ({px:.1f} px) — 깊이가 믿을 만하지 않습니다. 두 사진 사이를 더 벌려 다시 찍거나 "
                    "[사진 한 장]으로 보세요.", True)
        if not info.get("reliable", True):
            return ("두 사진이 스테레오 쌍으로 맞지 않아 깊이가 믿을 만하지 않습니다 — [사진 한 장]으로 보세요.", True)
        if self.stereo_method == "parallax_vessels":
            b = info.get("bends") or {}
            found = f"꺾임 {len(b.get('r', ()))}곳 · 혈관 {b.get('vessels', 0)}개"
            if info.get("support"):
                text += (f" 컵 경계는 혈관이 꺾이는 곳입니다 ({found} · 경계의 {info['support']:.0%}, "
                         "두 사진 모두에서 찾은 꺾임일수록 무겁게) — 꺾임이 없는 쪽은 시차 그대로.")
            elif info.get("no_hollow"):
                text += (f" 혈관 꺾임({found})은 찾았지만 시차에서 그 안쪽이 오목하지 않아 쓰지 않았습니다 "
                         "([시차]와 같은 모양).")
            else:
                text += f" 혈관 꺾임을 찾지 못해 ({found}) [시차]와 같은 모양입니다."
        return text, False

    def contours(self) -> list:
        if self.img is None or self.disc is None:
            return []
        found = self._surface()
        if found is None or not found[1].get("cup", True) or not found[1].get("reliable", True):
            return []
        H = found[0]
        levels = sorted(set(disc3d.CONTOUR_LEVELS) | {round(self.level / 100.0, 3)})
        return [(lv, self._off_surface(edge, H.shape[0])) for lv, edge in
                disc3d.depth_contours(H, self._on_surface(self.disc, H.shape[0]), levels)]

    def by_method(self, lines: dict | None = None) -> dict:
        if self.img is None or self.disc is None:
            return {}
        out = {}
        for m, _, _ in self.family():
            line = lines[m] if lines is not None and m in lines else self.cup_line(m)
            out[m] = G.cdr_metrics(self.disc, {"poly": line})["vertical"] if line is not None else None
        return out

    def both(self) -> dict | None:
        if not self.same_eye or self.img is None or self.disc is None:
            return None
        v = {}
        for src in ("a", "b", "stereo"):
            line = self.cup_line(source=src)
            v[src] = G.cdr_metrics(self.disc, {"poly": line})["vertical"] if line is not None else None
        ab = [x for x in (v["a"], v["b"]) if x is not None]
        v["mean"] = sum(ab) / 2 if len(ab) == 2 else None
        v["spread"] = abs(ab[0] - ab[1]) if len(ab) == 2 else None
        days = [p.day for p in self.photos]
        v["days"] = None
        if days[0] and days[1] and days[0] != days[1]:
            old, new = ("a", "b") if days[0] < days[1] else ("b", "a")
            v["days"] = {"old": old, "new": new, "old_day": min(days), "new_day": max(days),
                         "change": v[new] - v[old] if len(ab) == 2 else None}
        return v

    def bends(self, method: str | None = None) -> tuple[np.ndarray, np.ndarray]:
        none = np.zeros((0, 2)), np.zeros(0, bool)
        if self.img is None:
            return none
        for source, m in ((self.source, method or self.current_method()), ("a", "hybrid")):
            found = self._surface(source, m)
            b = found[1].get("bends") if found is not None else None
            if b is not None and len(b["weight"]):
                break
        else:
            return none
        k, sh = self._to_tex()
        return (b["xy"] * disc3d.TEX_PX - sh) / k, b["weight"] >= 0.4 * float(b["weight"].max())

    def heights(self, method: str | None = None) -> np.ndarray | None:
        """The surface turned in 3D: the shape chosen (or ``method``'s of the source chosen), on the field shown."""
        found = self._surface(self.source, method, factor=self._factor())
        return None if found is None else found[0]

    def depth_px(self, depth: float) -> float:
        return depth / 100.0 * disc3d.DEPTH_DD * disc3d.TEX_PX / self._factor()

    def image_ids(self, three: bool = False, flicker: bool = False) -> list[int]:
        if self.photo is None:
            return []
        if self.source == "stereo" or (three and flicker and self.same_eye):
            return [p.image_id for p in self.photos]
        return [self.photo.image_id]

    # -- what is said (the cards of the tab): runs of [text, style] the page lays out --------------------------
    def report(self, full: bool = True) -> dict | None:
        """DiscTab._report · _report_auto · _both_text, the words and numbers as the viewer writes them. Styles:
        "" · "b" bold · "dim" · "green" · "orange" · "red" · "yellow" (and "b-…": bold in that colour)."""
        m = self.metrics()
        if not m:
            return None
        v = m["vertical"]
        band = ("0.7 이상", "red") if v >= 0.7 else ("0.5~0.7", "orange") if v >= 0.5 else ("0.5 미만", "green")
        out = {"v": f"{v:.2f}", "band": list(band),
               "ratio": [["수직", f"{v:.2f}", "수평", f"{m['horizontal']:.2f}"],
                         ["면적", f"{m['area']:.2f}", "림 면적", f"{(1 - m['area']) * 100:.0f}%"]]}
        mm = self.disc_mm()
        out["mm"] = None
        if mm is not None:
            size = "작은 디스크" if mm < G.DISC_SMALL_MM else "큰 디스크" if mm > G.DISC_LARGE_MM else "평균 크기"
            out["mm"] = f"디스크 {mm:.1f} mm · {size} · 정상 평균 C/D {G.expected_cdr(mm):.2f}"
        narrow = m["narrow"]
        where = f"{narrow['hour']}시" + (f" ({G.RIM_NAMES[narrow['name']]})" if self.eye_key else "")
        gone = f" · 림 없음 {narrow['absent']:.0f}°" if narrow["absent"] else ""
        tail = [[["가장 얇은 림 ", ""], [where, "b"], [f" · {narrow['ratio']:.2f}{gone}", ""]],
                [["DDLS ", ""], [f"{m['ddls']}단계", "b"]] + ([[" (디스크 크기 반영)", "dim"]] if mm is not None else [])]
        if self.eye_key is None:
            out["rim"] = {"rows": [], "verdict": [["눈(OD/OS)을 확인해야 ISNT를 봅니다", "orange"]], "tail": tail}
        else:
            rim = m["rim"]

            def cell(k):
                return [f"{k} {G.RIM_NAMES[k]}", "경계 밖" if rim[k] < 0 else f"{rim[k]:.3f}"]
            verdict = ([["ISNT 어긋남", "b-orange"], [" — " + ", ".join(m["isnt"]), ""]] if m["isnt"]
                       else [["ISNT 순서 유지", "b-green"]])
            out["rim"] = {"rows": [cell(a) + cell(b) for a, b in (("I", "IT"), ("S", "ST"), ("N", "IN"), ("T", "SN"))],
                          "verdict": verdict, "tail": tail}
        level = f"{self.level:.0f}%"

        def part(name, color, key, auto):
            state = self.state[key]
            word = auto if state == "auto" else DT_STATE[state]
            return [["●", color], [" ", ""], [f"{name} {word}", "orange" if state in ("none", "default") else ""]]
        out["state"] = (part("디스크", "green", "disc", "자동") + [["   ", ""]]
                        + part("컵", "yellow", "cup", f"{self.method_name()} {level}"))
        out["state_tip"] = ("초록 선(디스크) · 노란 선(컵)이 선 자리 — 자동: 사진에서 찾음 · 직접: 손으로 옮김 · "
                            "못 찾음: 뚜렷하지 않음")
        if not full:
            return out
        lines = {mk: self.cup_line(mk) for mk, _, _ in self.family()}
        by = self.by_method(lines)
        out["values"] = [[f"{by[k]:.2f}" if by.get(k) is not None else "–", k == self.current_method()]
                         for k, _, _ in self.family()] if by else []
        out["values_tip"] = f"{'깊이' if self.source == 'stereo' else '추정'} 방식별 수직 C/D (등고선 {level})"
        got = [x for x in by.values() if x is not None]
        out["spread"] = (f"방식마다 {max(got) - min(got):.2f} 차이 — 꺾임 점을 보고 직접 맞추세요"
                         if len(got) >= 2 and max(got) - min(got) > DT_SPREAD else None)
        out["both"] = self.both_lines()
        out["by_method"] = dict(by)
        out["lines"] = {k: (_pts(x) if x is not None else None) for k, x in lines.items()}
        self._by = by
        return out

    def both_lines(self) -> list:
        """DiscTab._both_text: lines of runs (none with one photo)."""
        v = self.both()
        if not v:
            return []

        def cell(key, name):
            text = f"{name} {v[key]:.2f}" if v[key] is not None else f"{name} –"
            return [text, "b" if key == self.source else ""]
        if v["days"]:
            d = v["days"]
            line = [cell(d["old"], d["old_day"]), [" → ", ""], cell(d["new"], d["new_day"])]
            if d["change"] is not None:
                big = abs(d["change"]) > S3_SPREAD
                line += [["  ", ""], [f"{d['change']:+.2f}", "b-orange" if big else "b"]]
                if not big:
                    line.append([" (오차 범위 안)", "dim"])
            return [line]
        first = []
        for i, (k, n) in enumerate((("a", "사진 ①"), ("b", "사진 ②"), ("stereo", "스테레오"))):
            if i:
                first.append([" · ", ""])
            first.append(cell(k, n))
        out = [first]
        if v["mean"] is not None:
            line = [["두 사진 평균 ", ""], [f"{v['mean']:.2f}", "b"], [f" (차이 {v['spread']:.2f})", ""]]
            if v["spread"] > S3_SPREAD:
                line.append([" — 차이가 큽니다", "orange"])
            out.append(line)
        return out

    def _both_note(self) -> str:
        v = self.both()
        if not v or v["mean"] is None:
            return ""
        if v["days"]:
            d = v["days"]
            return f" ({d['old_day']} {v[d['old']]:.2f} → {d['new_day']} {v[d['new']]:.2f})"
        return f" (두 사진 평균 {v['mean']:.2f})"

    def note(self, three: bool = False, comparing: bool = False, nerve: bool = False,
             by: dict | None = None, whole: bool = False, rd: bool = False) -> str:
        """DiscTab.note: the line the saved picture is kept with (``whole``: 전체 안저 3D)."""
        m = self.metrics()
        if not three and not whole:
            if not m:
                return "녹내장 분석 — C/D"
            return f"녹내장 분석 — 수직 C/D {m['vertical']:.2f}" + (" (2장 스테레오)" if self.source == "stereo" else "")
        stereo = self.source == "stereo"
        if whole:
            fov = self.whole_fov()
            kind = "2장 스테레오" if stereo else f"1장 추정 · {S3_METHOD_NAMES[self.method]}"
            return (f"녹내장 분석 — 전체 안저 3D ({f'{fov:g}° · ' if fov else ''}유두 {kind})"
                    + (f" · 수직 C/D {m['vertical']:.2f}" if m else "") + (" · 망막박리 높이 추정 표시" if rd else ""))
        if comparing:
            v = by if by is not None else self.by_method()
            return ("녹내장 분석 — 유두 3D " + ("(2장 스테레오 · 둘 나란히)" if stereo else "(1장 추정 · 셋 나란히)")
                    + " · 수직 C/D " + " · ".join(f"{name} {v[k]:.2f}" if v.get(k) is not None else f"{name} –"
                                                 for k, name, _ in self.family()))
        if stereo:
            kind = "(2장 스테레오)" if self.stereo_method == "parallax" else "(2장 스테레오 · 혈관 꺾임)"
        else:
            kind = "(1장 추정)" if self.method == "pallor" else f"(1장 추정 · {S3_METHOD_NAMES[self.method]})"
        return ("녹내장 분석 — 유두 3D " + kind + (f" · 수직 C/D {m['vertical']:.2f}" if m else "")
                + self._both_note() + (" · 시신경 다발 그림 표시" if nerve else ""))

    # -- the nerve behind the disc (3D) and the picture of the surface ------------------------------------------
    def temporal(self, i: int = 0) -> float:
        ph = self.photos[i]
        if ph.fovea is not None and ph.disc is not None:
            dx, dy = ph.fovea[0] - ph.disc[0], ph.fovea[1] - ph.disc[1]
            if math.hypot(dx, dy) > ph.disc_px:
                return math.atan2(dy, dx)
        return 0.0 if ph.eye == "OS" else math.pi

    def fibres(self, i: int, strands: int, depth: float, read: bool, rnfl: bool):
        """DiscTab.fibres: (the strands, the photo with those over the retina drawn on it, the disc outline in
        the texture's pixels), or None."""
        H = self.heights()
        if H is None or self.disc is None:
            return None
        i = i if i < len(self.photos) else 0
        k, sh = self._to_display()
        disc, cup = G.moved(self.disc, k, sh, sh), G.moved(self.cup, k, sh, sh)
        factor = self._factor()
        depth_px = self.depth_px(depth)
        key = ("fibres", tuple(p.key for p in self.photos), i, self.source, self.current_method(), self.flip,
               self.field, G.curve(disc).round(2).tobytes(), G.curve(cup).round(2).tobytes(), int(strands),
               depth_px, read, rnfl)

        def make():
            tex = _texs(self.photos, factor)[i]
            fld = (_cached(("fibre_field", tuple(p.key for p in self.photos), factor, i),
                           lambda: disc3d.fibre_field(tex, 1.0 / factor)) if read else None)
            paths = disc3d.fibre_paths(disc, cup, H, depth_px, disc3d.TEX_PX, int(strands), self.temporal(i), fld,
                                       tex.sum(axis=2) > 60)
            return paths, (disc3d.fibres_on_texture(tex, paths) if rnfl else tex)
        paths, drawn = _cached(key, make)
        return paths, drawn, disc

    def texture3d(self, i: int = 0, method: str | None = None, *, lines: bool = True, bends: bool = True,
                  nerve=None, pulse_t: float | None = None, rnfl: bool = True, wave: bool = True) -> np.ndarray:
        """DiscTab._texture3d: the photo to lay on the surface with the lines (the ones fitted, or ``method``'s
        own line of equal depth), the bends, and the nerve's strands and signals when shown (``wave``: 빛 → 신호)."""
        tex = _texs(self.photos, self._factor())[i if i < len(self.photos) else 0]
        if nerve:
            tex = nerve[1]
            if pulse_t is not None:
                if wave:                                   # 빛 → 신호: the light, then one wave down every strand
                    flat, _deep, flash = disc3d.wave_pulses(nerve[0], pulse_t, rnfl)
                    tex = disc3d.lit(tex, flash)
                elif rnfl:                                 # signals of their own, each strand's where it is
                    heads = disc3d.pulses(nerve[0], pulse_t)[0]
                    flat = np.c_[heads, np.ones(len(heads), np.float32)]
                else:
                    flat = np.zeros((0, 3), np.float32)
                if len(flat):
                    tex = tex.copy()
                for x, y, k in flat:                       # (0.13.57: a dark rim — seen on the fundus)
                    c = (int(round(x * 8)), int(round(y * 8)))
                    r = 26 * (0.55 + 0.45 * float(k))
                    cv2.circle(tex, c, int(round(r + 14)), disc3d.HALO_RGB, -1, cv2.LINE_AA, shift=3)
                    cv2.circle(tex, c, int(round(r)), tuple(int(v * (0.5 + 0.5 * float(k))) for v in (255, 250, 215)),
                               -1, cv2.LINE_AA, shift=3)
        drawn = []
        if lines and self.disc is not None:
            cup = G.curve(self.cup) if method is None else self.cup_line(method)
            drawn = [(G.curve(self.disc), DISC_RGB)] + ([(cup, CUP_RGB)] if cup is not None else [])
        pts, used = self.bends(method) if bends else (np.zeros((0, 2)), np.zeros(0, bool))
        if not drawn and not len(pts):
            return tex
        tex = tex.copy()
        k, sh = self._to_display()
        for line_pts, col in drawn:
            line = [np.round((np.asarray(line_pts) * k + sh) * 8).astype(np.int32)]
            cv2.polylines(tex, line, True, (20, 20, 20), 4, cv2.LINE_AA, shift=3)
            cv2.polylines(tex, line, True, col, 2, cv2.LINE_AA, shift=3)
        for (x, y), main in zip(np.asarray(pts) * k + sh, used):
            c = (int(round(x * 8)), int(round(y * 8)))
            cv2.circle(tex, c, 7 * 8, (20, 20, 20), 3, cv2.LINE_AA, shift=3)
            cv2.circle(tex, c, 7 * 8, BEND_USED if main else BEND_INNER, 2, cv2.LINE_AA, shift=3)
        return tex

    def compose(self, yaw: float, pitch: float, *, depth: float = 100.0, light: bool = True,
                contours: bool = True, lines: bool = True, bends: bool = True, anaglyph: bool = False,
                compare: bool = False, phase: int | None = None, nerve: dict | None = None) -> np.ndarray | None:
        """DiscTab.compose: the surface as turned (``yaw`` · ``pitch``), as the viewer draws it. ``phase``: the
        photo laid on it while the two flick (깜빡임: 0 ①, 1 ②; None: not flicking). ``nerve``: {strands, read, rnfl, xray, pulse,
        wave, t} when shown."""
        H = self.heights() if self.img is not None else None
        if H is None:
            return None
        flicker = phase in (0, 1) and self.same_eye
        i = int(phase) if flicker else 0
        bends = bends and not flicker                    # (the bends are of photo ①: not while the two flick)
        depth_px = self.depth_px(depth)
        kw = dict(light=1.0 if light else 0.0, contours=contours, perspective=disc3d.VIEW_DIST)
        draw = disc3d.anaglyph if anaglyph else disc3d.render
        if compare:
            views = [draw(self.texture3d(i, key, lines=lines, bends=bends), self.heights(key), depth_px, yaw, pitch,
                          out_px=S3_COMPARE_PX, **kw) for key, _, _ in self.family()]
            gap = np.zeros((S3_COMPARE_PX, S3_GAP, 3), np.uint8)
            row = [views[0]]
            for v in views[1:]:
                row += [gap, v]
            return np.hstack(row)
        fib = None
        if nerve:
            fib = self.fibres(i, int(nerve.get("strands", 150)), depth, bool(nerve.get("read", True)),
                              bool(nerve.get("rnfl", True)))
        t = float(nerve.get("t", 0.0)) if nerve and nerve.get("pulse") else None
        rnfl, wave = (bool(nerve.get("rnfl", True)), bool(nerve.get("wave", True))) if nerve else (True, True)
        tex = self.texture3d(i, lines=lines, bends=bends, nerve=fib, pulse_t=t, rnfl=rnfl, wave=wave)
        if fib:
            dots = (None if t is None else disc3d.wave_pulses(fib[0], t, rnfl)[1] if wave
                    else disc3d.pulses(fib[0], t, rnfl)[1])
            kw.update(behind=disc3d.fibres_behind(fib[0], fib[2], depth_px, disc3d.TEX_PX, dots),
                      sheet_alpha=0.62 if nerve.get("xray", True) else 1.0)
        return draw(tex, H, depth_px, yaw, pitch, **kw)

    # -- 전체 안저 3D (DiscTab._whole_*): the whole photographed field turned, the disc's hollow in it ---------
    def whole_circle(self):
        """The photographed field ``(cx, cy, r)`` and its geometry (None: not known — a circle round the whole
        photo then, the surface kept flat)."""
        geo = self.photo.geometry
        if geo is not None and getattr(geo, "r", 0) and geo.r > 0:
            return (float(geo.cx), float(geo.cy), float(geo.r)), geo
        h, w = self.photo.rgb.shape[:2]
        return (w / 2.0, h / 2.0, math.hypot(w, h) / 2.0), None

    def whole_flat(self) -> str | None:
        """Why the whole field is shown flat (its angle not known), or None."""
        geo = self.photo.geometry
        known = geo is not None and getattr(geo, "r", 0) and geo.r > 0 and geo.fov_deg
        return None if known else "화각을 알 수 없는 사진 — 곡면 없이 평면으로 봅니다"

    def whole_fov(self) -> float | None:
        return None if self.whole_flat() is not None else float(self.photo.geometry.fov_deg)

    def whole_base(self) -> dict:
        """DiscTab._whole_base: the whole field cut square, the eye's bowl at 100 % and the vessels on it."""
        ph = self.photo

        def make():
            circle, geo = self.whole_circle()
            n = disc3d.WHOLE_PX
            flat = self.whole_flat() is not None
            tex, k, x0, y0 = disc3d.whole_square(ph.rgb, circle, n, wall=not flat)   # (0.13.77: the eye wall beyond the frame)
            bowl = (np.zeros((n, n), np.float32) if flat else
                    disc3d.eye_bowl(n, geo.tmax, geo.projection, geo.viewpoint, geo.radial_c))
            v, step = relief.vessels(ph.rgb, circle, 45.0 if flat else math.degrees(geo.tmax))
            q = np.arange(n, dtype=np.float32)
            mx = ((q + 0.5) / k - 0.5 + x0 + 0.5) / step - 0.5
            my = ((q + 0.5) / k - 0.5 + y0 + 0.5) / step - 0.5
            vt = cv2.remap(v, np.repeat(mx[None, :], n, 0), np.repeat(my[:, None], n, 1), cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
            eye_px = (n / 2.0 / math.radians(45.0) if flat else       # (flat: as a 90° field would have it)
                      disc3d.eye_radius_px(n, geo.tmax, geo.projection, geo.viewpoint, geo.radial_c))
            return {"tex": tex, "k": k, "x0": x0, "y0": y0, "bowl": bowl, "vessels": vt, "eye_px": eye_px,
                    "size": (int(ph.rgb.shape[1]), int(ph.rgb.shape[0]))}     # (the photo it was cut from: w, h)
        return _cached(("whole", ph.key), make)

    # -- 망막박리 (추정) on the whole field (DiscTab._rd_*, 0.13.62): the retina lifted where the photo shows it detached
    def whole_rd(self) -> tuple:
        """DiscTab._rd_found: ``(estimate or None, lift 0…1 on the whole field's texture or None)`` — the range and
        the tears kept with the photo (drawn on the 3D tab), else what the photo suggests. A tear: the retina down
        on the wall there."""
        ph = self.photo

        def make():
            b = self.whole_base()
            circle, geo = self.whole_circle()
            tmax = math.degrees(geo.tmax) if self.whole_fov() else 45.0
            g = detach.grid(ph.rgb, circle, tmax, ph.disc if ph.disc_found else None, ph.fovea)
            mask, tears = detach.kept(ph.meta or {}, g)
            if mask is None:
                mask, tears = detach.suggest(g), []
            est = detach.estimate(mask, g, tears) if mask is not None else None
            lift = None
            if est is not None:
                D = est.D.astype(np.float32).copy()
                yy, xx = np.mgrid[0:D.shape[0], 0:D.shape[1]].astype(np.float32)
                rad = detach.TEAR_DEG * g.ppd
                for tx, ty in tears:
                    d = np.hypot(xx - tx / g.step, yy - ty / g.step)
                    D *= np.clip((d - 0.6 * rad) / max(0.8 * rad, 1e-3), 0.0, 1.0)
                n, k = b["tex"].shape[0], b["k"]
                q = np.arange(n, dtype=np.float32)               # the texture's pixels → the photo's → the grid's
                mx = ((q + 0.5) / k - 0.5 + b["x0"] + 0.5) / est.step - 0.5
                my = ((q + 0.5) / k - 0.5 + b["y0"] + 0.5) / est.step - 0.5
                lift = cv2.remap(D, np.repeat(mx[None, :], n, 0), np.repeat(my[:, None], n, 1), cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
            return est, lift
        return _cached(("whole_rd", ph.key), make)

    def rd_saved(self) -> bool:
        """The photo keeps a detachment drawn on the 3D tab (망막박리 is on at first then)."""
        return isinstance((self.photo.meta or {}).get("rd"), dict)

    def rd_px(self, height: float) -> float:
        """Texture pixels for a lift of 1 at 박리 높이 ``height`` (100 = the highest place about 5 mm)."""
        return height / 100.0 * detach.MAX_LIFT * self.whole_base()["eye_px"]

    def rd_shade_unit(self) -> np.ndarray | None:
        """The slope the photo is lit along (DiscTab._rd_texture) for a lift of one texture pixel: the shade at
        박리 높이 h is ``1 + RD_SHADE · tanh(1.6 · rd_px(h) · this / √2)`` (blurring and the slope are linear)."""
        lift = self.whole_rd()[1]
        if lift is None:
            return None

        def make():
            z = cv2.GaussianBlur(lift, (0, 0), 2.0)
            gy, gx = np.gradient(z)
            return (gx + gy).astype(np.float32)
        return _cached(("whole_rd_shade", self.photo.key), make)

    def rd_texture(self, tex: np.ndarray, height: float) -> np.ndarray:
        """DiscTab._rd_texture: the photo lit along the lifted retina's own slopes (from the upper left, whichever
        way the field is turned) — the rise is seen from the front too."""
        lift = self.whole_rd()[1]
        if lift is None:
            return tex
        z = cv2.GaussianBlur(lift * self.rd_px(height), (0, 0), 2.0)
        gy, gx = np.gradient(z)
        shade = (1.0 + RD_SHADE * np.tanh(1.6 * (gx + gy) / math.sqrt(2.0)))[..., None]
        return np.clip(tex.astype(np.float32) * shade, 0, 255).astype(np.uint8)

    def rd_json(self) -> dict:
        """What the page says of the detachment (detach.Info — its text made there at 박리 높이), and where the
        retina stands highest (단면 goes through it at first)."""
        est, lift = self.whole_rd()
        b = self.whole_base()
        out = {"found": est is not None, "saved": self.rd_saved(), "eye_px": b["eye_px"],
               "mm": detach.EYE_RADIUS_MM / b["eye_px"] if self.whole_fov() else None, "peak": None, "info": None}
        if est is not None:
            i = est.info
            out["info"] = {"hours": i.hours, "clock": i.clock, "macula": i.macula, "top": float(i.top),
                           "share": float(i.share), "tears": [[int(h), None if mm is None else float(mm)] for h, mm in i.tears],
                           "max_lift": detach.MAX_LIFT, "eye_mm": detach.EYE_RADIUS_MM}
        if lift is not None and float(lift.max()) > 0.0:
            y, x = np.unravel_index(int(np.argmax(lift)), lift.shape)
            out["peak"] = [int(x), int(y)]
        return out

    def rd_text(self, height: float) -> str:
        """DiscTab._rd_text (with 망막박리 on)."""
        est = self.whole_rd()[0]
        if est is None:
            return "망막박리: 박리로 보이는 곳을 찾지 못했습니다 — 3D 탭의 [망막박리 (추정)]에서 범위를 그려 주세요"
        return "망막박리 " + est.info.text(height / 100.0)

    def section(self, angle: float, depth: float = 100.0, curve: float = 100.0, rd: float | None = None,
                at=None) -> dict:
        """DiscTab.section: the whole field along the line of 단면 — ``retina`` and ``wall`` (texture pixels towards
        the viewer; they part where the retina is detached), ``x`` (texture pixels along the line), ``mm`` (a
        texture pixel in mm at the eye's 12 mm radius; None: the field's angle is not known), ``at`` (the place
        pressed — ``at``: texture pixels, None: the line through the middle — as a distance along the line), the
        stretch shown enlarged ``lo`` … ``hi``, ``mark`` · ``spot`` (where its height is told: along the line, on the
        texture) and ``focus`` (its middle on the texture) — 0.13.75."""
        H, depth_px = self.whole_heights(depth, curve, rd)
        b = self.whole_base()
        wall = self.whole_heights(depth, curve)
        pts = disc3d.section_points(b["tex"].shape[0], angle, None, at)
        if pts[0, 0] > pts[-1, 0]:                               # (the photo's left on the left)
            pts = pts[::-1].copy()
        along = None if at is None else float(np.hypot(at[0] - pts[0, 0], at[1] - pts[0, 1]))
        retina = disc3d.section_heights(H * depth_px, pts)
        under = np.minimum(disc3d.section_heights(wall[0] * wall[1], pts), retina)
        x = np.hypot(pts[:, 0] - pts[0, 0], pts[:, 1] - pts[0, 1])
        mm = detach.EYE_RADIUS_MM / b["eye_px"] if self.whole_fov() else None
        lo, hi, mark = disc3d.section_stretch(x, retina - under, along, mm)
        mid = (lo + hi) // 2
        return {"x": x, "retina": retina, "wall": under, "at": along, "mm": mm, "lo": lo, "hi": hi, "mark": mark,
                "focus": (float(pts[mid, 0]), float(pts[mid, 1])), "spot": (float(pts[mark, 0]), float(pts[mark, 1]))}

    def whole_box(self, factor: float) -> tuple[float, float, float]:
        b, ph = self.whole_base(), self.photo
        side = max(8, int(round(factor * ph.disc_px)))
        x0, y0 = int(round(ph.disc[0] - side / 2.0)), int(round(ph.disc[1] - side / 2.0))
        return (x0 - b["x0"]) * b["k"], (y0 - b["y0"]) * b["k"], side * b["k"]

    def _whole_h_px(self, depth: float) -> float:
        b = self.whole_base()
        return depth / 100.0 * disc3d.DEPTH_DD * self.photo.disc_px * b["k"] * disc3d.WHOLE_RELIEF

    def whole_heights(self, depth: float = 100.0, curve: float = 100.0,
                      rd: float | None = None) -> tuple[np.ndarray, float]:
        """DiscTab.whole_heights: the whole field's surface ``(H, depth_px)`` at 깊이 과장 ``depth`` and 안구 곡면
        ``curve`` (%) — with the detached retina lifted at 박리 높이 ``rd`` (None: 망막박리 off)."""
        found = self._surface(factor=DT_EST_FIELD)
        b = self.whole_base()
        lift = self.whole_rd()[1] if rd is not None else None
        return disc3d.whole_surface(b["bowl"] * (curve / 100.0), found[0] if found else None,
                                    self.whole_box(DT_EST_FIELD), self._whole_h_px(depth), b["vessels"],
                                    None if lift is None else lift * self.rd_px(rd))

    def whole_parts(self, m: int = disc3d.WHOLE_PX) -> tuple[np.ndarray, np.ndarray, float]:
        """What the page turns (``m``² of the texture): the bowl at 100 % (texture pixels), the disc's shape and the
        vessels at 깊이 과장 100 % (texture pixels), and the bowl's top — the surface at ``depth`` · ``curve`` % is
        ``curve · bowl + depth · relief - curve · top / 2`` (``whole_surface`` before it is scaled to 1)."""
        found = self._surface(factor=DT_EST_FIELD)
        b = self.whole_base()
        stereo = self.source == "stereo"
        key = ("whole_parts", tuple(p.key for p in self.photos) if stereo else (self.photo.key,), self.source,
               self.current_method(), stereo and self.flip, m)

        def make():
            rel = disc3d.whole_relief(disc3d.WHOLE_PX, found[0] if found else None, self.whole_box(DT_EST_FIELD),
                                      self._whole_h_px(100.0), b["vessels"])
            bowl = b["bowl"]
            if m != disc3d.WHOLE_PX:
                bowl = cv2.resize(bowl, (m, m), interpolation=cv2.INTER_AREA)
                rel = cv2.resize(rel, (m, m), interpolation=cv2.INTER_AREA)
            return np.ascontiguousarray(bowl, np.float32), np.ascontiguousarray(rel, np.float32), float(b["bowl"].max())
        return _cached(key, make)

    def to_whole(self) -> tuple[float, float, float]:
        """``(k, sx, sy)``: a point p of the picture (2D's pixels) lies at ``p · k + (sx, sy)`` of the whole field."""
        x, y, side = self.whole_box(self._factor())
        s = side / float(self.side)
        return s, x + 0.5 * s - 0.5, y + 0.5 * s - 0.5

    def texture_whole(self, lines: bool = False, rd: float | None = None, section: float | None = None,
                      at=None, depth: float = 100.0, curve: float = 100.0) -> np.ndarray:
        """The whole field to lay on its surface — lit along a detachment's slopes (``rd``: 박리 높이), 단면's place
        on it (``section``: its direction; ``at``: the place it goes through, texture pixels; None: the middle — a
        yellow dot where its height is told, 0.13.75: no line), the C/D lines on it for red–cyan glasses
        (``lines``)."""
        tex = self.whole_base()["tex"]
        if rd is not None:
            tex = self.rd_texture(tex, rd)
        if section is not None:                          # (DiscTab._section_texture)
            tex = tex.copy()
            c = tuple(int(round(v * 8)) for v in self.section(section, depth, curve, rd, at)["spot"])
            cv2.circle(tex, c, 7 * 8, (20, 20, 20), -1, cv2.LINE_AA, shift=3)
            cv2.circle(tex, c, 5 * 8, (255, 214, 10), -1, cv2.LINE_AA, shift=3)
        if not lines or self.disc is None:
            return tex
        tex = tex.copy()
        k, sx, sy = self.to_whole()
        for line_pts, col in ((G.curve(self.disc), DISC_RGB), (G.curve(self.cup), CUP_RGB)):
            line = [np.round((np.asarray(line_pts) * k + (sx, sy)) * 8).astype(np.int32)]
            cv2.polylines(tex, line, True, (20, 20, 20), 2, cv2.LINE_AA, shift=3)
            cv2.polylines(tex, line, True, col, 1, cv2.LINE_AA, shift=3)
        return tex

    def compose_whole(self, yaw: float, pitch: float, *, depth: float = 100.0, curve: float = 100.0,
                      light: bool = True, lines: bool = True, anaglyph: bool = False, rd: float | None = None,
                      section: float | None = None, at=None) -> np.ndarray:
        """DiscTab._compose_whole with ``_whole_lines`` over it (the picture 전체 saves): the C/D lines where the
        turned field shows them, thin and even (in the texture for red–cyan glasses); the detached retina lifted at
        박리 높이 ``rd`` and the line of 단면 (``section``, through ``at``) on the field — the page draws 단면 itself
        under it."""
        H, depth_px = self.whole_heights(depth, curve, rd)
        draw = disc3d.whole_anaglyph if anaglyph else disc3d.whole_render
        out = draw(self.texture_whole(lines and anaglyph, rd, section, at, depth, curve), H, depth_px, yaw, pitch,
                   light=1.0 if light else 0.0, perspective=disc3d.VIEW_DIST)
        if lines and not anaglyph and self.disc is not None:
            out = np.ascontiguousarray(out)
            k, sx, sy = self.to_whole()
            for e, col in ((self.disc, DISC_RGB), (self.cup, CUP_RGB)):
                seen = disc3d.project(G.curve(e) * k + (sx, sy), H, depth_px, yaw, pitch, disc3d.WHOLE_PX,
                                      perspective=disc3d.VIEW_DIST)
                line = [np.round(seen * 8).astype(np.int32)]
                cv2.polylines(out, line, True, (17, 17, 17), WHOLE_LINE[0], cv2.LINE_AA, shift=3)
                cv2.polylines(out, line, True, col, WHOLE_LINE[1], cv2.LINE_AA, shift=3)
        return out


def _disc_core(req, op_start: bool = False) -> DiscCore:
    photos = _photos(req)
    eye = req.get("eye")                                 # (not given: the photo's own, as the tab opens)
    core = DiscCore(photos[0], photos[1] if len(photos) > 1 else None, field=req.str("field", "normal"),
                    source=req.str("source", "a"), method=req.str("method", "hybrid"),
                    stereo_method=req.str("stereo_method", "parallax_vessels"), flip=req.bool("flip"),
                    level=req.float("level", disc3d.CUP_LEVEL * 100),
                    eye=photos[0].eye if eye is None else str(eye) or None)
    disc, cup = _outline(req.get("disc"), "disc"), _outline(req.get("cup"), "cup")
    if disc is not None and cup is not None:
        core.disc, core.cup = disc, cup
        state = req.get("state")
        if isinstance(state, str) and state:
            try:
                state = json.loads(state)
            except ValueError:
                raise ValueError("state") from None
        if isinstance(state, dict):
            core.state = {k: state.get(k) if state.get(k) in DT_STATE else "default" for k in ("disc", "cup")}
    elif not op_start:
        core.reset_outlines()
    return core


def _bends_json(pts, used) -> dict:
    return {"xy": _pts(pts), "main": [bool(x) for x in used]}


@action("glaucoma", "disc", method="POST")
def disc(req):
    """디스크 C/D: the tab's state in, what it shows out. ``op``: ``start`` (the tab opens: the source, the
    outlines where the photo puts them), ``field`` (another field: the outlines from ``old_field`` · ``old_side``),
    ``auto`` (자동 맞춤), ``cup`` (컵 → 등고선 · the 컵 기준 깊이 moved), ``manual`` (처음부터 직접), ``shape`` (another
    way to the shape: the cup onto its line when ``refit``), ``report`` (the outlines as they are — ``light``:
    while a point is dragged, the numbers of the outlines only)."""
    op = req.str("op", "report")
    with req.work():
        core = _disc_core(req, op_start=op == "start")
        if op == "start":
            core.start()
        elif op == "field":
            if req.get("disc") is not None and req.has("old_field") and req.float("old_side", 0) > 0:
                old = req.str("old_field")
                if old not in {k for k, _, _ in DISC_FIELDS}:
                    raise ValueError("old_field")
                core.moved_from(old, req.float("old_side"))
            else:
                core.reset_outlines()
                if core.photo.disc_found:
                    core.auto_fit()
        elif op == "auto":
            core.auto_fit()
        elif op == "cup":
            core.fit_cup()
        elif op == "manual":
            core.manual_fit()
        elif op == "shape":
            if req.bool("refit"):
                core.fit_cup()
        elif op != "report":
            raise ValueError("op")
        light = op == "report" and req.bool("light")
        out = {"side": core.side, "field": core.field, "source": core.source, "state": dict(core.state),
               "disc": _pts(core.disc["pts"]), "cup": _pts(core.cup["pts"]),
               "same_eye": core.same_eye, "stereo_ok": core.stereo_ok, "follow_up": core.follow_up,
               "report": core.report(full=not light)}
        if not light:
            text, warn = core.shape_text()
            out["shape"] = {"text": text, "warn": warn}
            out["contours"] = [[lv, _pts(p)] for lv, p in core.contours()]
            out["bends"] = _bends_json(*core.bends())
            out["family_bends"] = {k: _bends_json(*core.bends(k)) for k, _, _ in core.family()}
            out["notes"] = {"2d": core.note(), "3d": core.note(True), "3d_nerve": core.note(True, nerve=True),
                            "3d_compare": core.note(True, comparing=True, by=core._by), "whole": core.note(whole=True),
                            "whole_rd": core.note(whole=True, rd=True)}
        return out


@action("glaucoma", "disc_image")
def disc_image(req):
    """디스크 C/D's picture: the photo cut round its disc, ``field`` disc diameters wide (at most 800 px — the
    pixels the outlines are in), as the viewer shows and saves it (PNG)."""
    with req.work():
        photo = _photos(req, n=1)[0]
        return Reply.png(DiscCore(photo, field=req.str("field", "normal")).img)


def _heights_reply(H: np.ndarray) -> Reply:
    return Reply(np.ascontiguousarray(H, "<f4").tobytes(), "application/octet-stream",
                 {"X-Size": str(int(H.shape[0]))})


@action("glaucoma", "disc_tex")
def disc_tex(req):
    """The photo (``i`` 0: ①, 1: ② laid on ①) cut round its disc at the field shown, ``disc3d.TEX_PX`` square — what
    the 3D view lays on its surface (the page draws the lines on it)."""
    with req.work():
        photos = _photos(req)
        if len(photos) == 2 and common_eye(photos) is None:
            photos = photos[:1]
        factor = {k: f for k, _, f in DISC_FIELDS}.get(req.str("field", "normal"), 3.5)
        texs = _texs(photos, factor)
        return Reply.jpeg(texs[min(max(req.int("i", 0), 0), len(texs) - 1)], TEX_JPEG)


@action("glaucoma", "disc_heights")
def disc_heights(req):
    """The surface the 3D view turns (the shape chosen, or ``of``'s — 나란히 — of the source chosen) on the field
    shown: float32 heights, n × n (n in the X-Size header)."""
    with req.work():
        core = _disc_core(req)
        of = req.str("of") or None
        if of is not None and of not in {k for k, _, _ in core.family()}:
            raise ValueError("of")
        H = core.heights(of)
        if H is None:
            raise LookupError("surface")
        return _heights_reply(H)


@action("glaucoma", "disc_nerve", method="POST")
def disc_nerve(req):
    """시신경 다발 보기: the strands for the outlines as fitted (``disc3d.fibre_paths``) — over the retina drawn on
    the texture (a JPEG data URL, ``rnfl``), behind the disc as lines the page draws under the sheet."""
    with req.work():
        core = _disc_core(req)
        i = req.int("i", 0)
        found = core.fibres(i, min(disc3d.FIBRE_MAX, max(0, req.int("strands", 150))), req.float("depth", 100.0),
                            req.bool("read", True), req.bool("rnfl", True))
        if found is None:
            raise LookupError("surface")
        paths, drawn, disc_out = found
        (cx, cy), rad = G.centre(disc_out), disc3d._mean_radius(disc_out)
        a = np.linspace(0.0, 2.0 * math.pi, 49)
        depth_px = core.depth_px(req.float("depth", 100.0))
        ring = np.stack([cx + np.cos(a) * rad * disc3d.BUNDLE * 1.1, cy + np.sin(a) * rad * disc3d.BUNDLE * 1.1,
                         np.full(49, -depth_px - 0.09 * disc3d.TEX_PX / 2.0)], axis=1)
        return {"paths": [{"retina": _pts(p["retina"]), "read": [bool(x) for x in p["read"]],
                           "behind": _pts(p["behind"]), "seed": [float(x) for x in p["seed"]]} for p in paths],
                "ring": _pts(ring), "count": len(paths), "share": disc3d.read_share(paths),
                "tex": "data:image/jpeg;base64," + base64.b64encode(_jpeg(drawn)).decode("ascii")}


@action("glaucoma", "disc_render", method="POST")
def disc_render(req):
    """The surface as the viewer draws it (``disc3d.render`` / ``anaglyph``, 나란히 side by side) at the angles the
    page shows — what 3D saves, copies and prints (and what the page shows where it has no WebGL)."""
    with req.work():
        core = _disc_core(req)
        nerve = req.get("nerve")
        phase = req.get("phase")
        if req.bool("whole"):                            # 전체 안저 3D
            rd, section = req.get("rd"), req.get("section")
            out = core.compose_whole(req.float("yaw", -22.0), req.float("pitch", 14.0),
                                     depth=req.float("depth", 100.0), curve=min(100.0, max(0.0, req.float("curve", 100.0))),
                                     light=req.bool("light", True), lines=req.bool("lines", True),
                                     anaglyph=req.bool("anaglyph"),
                                     rd=None if rd in (None, "") else min(100.0, max(5.0, float(rd))),
                                     section=None if section in (None, "") else float(section) % 180.0,
                                     at=_place(req.get("at")))
            return Reply.png(out) if req.bool("png") else Reply.jpeg(out, 92)
        out = core.compose(req.float("yaw", -22.0), req.float("pitch", 14.0), depth=req.float("depth", 100.0),
                           light=req.bool("light", True), contours=req.bool("contours", True),
                           lines=req.bool("lines", True), bends=req.bool("bends", True),
                           anaglyph=req.bool("anaglyph"), compare=req.bool("compare"),
                           phase=int(phase) if phase not in (None, "") else None,
                           nerve=nerve if isinstance(nerve, dict) else None)
        if out is None:
            raise LookupError("surface")
        return Reply.png(out) if req.bool("png") else Reply.jpeg(out, 92)


@action("glaucoma", "disc_whole", method="POST")
def disc_whole(req):
    """전체 안저 3D: where the picture's points lie on the whole field (``to`` = k, sx, sy: p · k + (sx, sy)), the
    field's angle (``fov``; None: not known) and why it is shown flat (``flat``; None: it is not). ``frame``: how
    the field was cut from the photo (``disc3d.whole_square`` — a pixel p of the photo, ``w`` × ``h``, at
    ``(p - (x0, y0)) · k`` of the texture; the field's circle ``cx, cy, r`` on the photo): the page cuts the photo
    as its screen shows it (processed) the same way (전체 안저 입체 on the main screen, 0.13.74)."""
    with req.work():
        core = _disc_core(req)
        fov = core.whole_fov()
        base = core.whole_base()
        (cx, cy, r), _geo = core.whole_circle()
        w, h = base["size"]
        return {"to": [float(v) for v in core.to_whole()], "fov": fov, "flat": core.whole_flat(), "n": disc3d.WHOLE_PX,
                "mm": detach.EYE_RADIUS_MM / base["eye_px"] if fov else None,     # (단면: mm a texture pixel)
                "frame": {"k": float(base["k"]), "x0": int(base["x0"]), "y0": int(base["y0"]), "cx": float(cx),
                          "cy": float(cy), "r": float(r), "w": int(w), "h": int(h)}}


@action("glaucoma", "disc_whole_tex")
def disc_whole_tex(req):
    """전체 안저 3D: the whole photographed field cut square (``disc3d.whole_square``), ``disc3d.WHOLE_PX`` square."""
    with req.work():
        photo = _photos(req, n=1)[0]
        return Reply.jpeg(DiscCore(photo).whole_base()["tex"], TEX_JPEG)


@action("glaucoma", "disc_whole_rd")
def disc_whole_rd(req):
    """전체 안저 3D · 망막박리 (추정): the lift (0…1) of the detached retina and the slope the photo is lit along for a
    lift of one texture pixel (``DiscCore.rd_shade_unit``), float32 m × m each (m in X-Size; zeros when none is
    found), and what is said of it in X-Info (JSON: ``DiscCore.rd_json``)."""
    with req.work():
        core = DiscCore(_photos(req, n=1)[0])
        m = min(disc3d.WHOLE_PX, max(64, req.int("px", WHOLE_MESH)))
        lift, shade = core.whole_rd()[1], core.rd_shade_unit()
        if lift is None:
            lift = shade = np.zeros((m, m), np.float32)
        elif m != disc3d.WHOLE_PX:
            lift = cv2.resize(lift, (m, m), interpolation=cv2.INTER_AREA)
            shade = cv2.resize(shade, (m, m), interpolation=cv2.INTER_AREA)
        data = np.ascontiguousarray(lift, "<f4").tobytes() + np.ascontiguousarray(shade, "<f4").tobytes()
        return Reply(data, "application/octet-stream",
                     {"X-Size": str(m), "X-Info": json.dumps(core.rd_json(), ensure_ascii=True)})


@action("glaucoma", "disc_whole_heights")
def disc_whole_heights(req):
    """전체 안저 3D: the surface the page turns, in two parts (``DiscCore.whole_parts``), float32 m × m each, the
    bowl first (m in X-Size, the bowl's top in X-Top) — the page makes the surface of 깊이 과장 · 안구 곡면 from
    them as the sliders move."""
    with req.work():
        core = _disc_core(req)
        m = min(disc3d.WHOLE_PX, max(64, req.int("px", WHOLE_MESH)))
        bowl, rel, top = core.whole_parts(m)
        return Reply(np.concatenate([bowl.ravel(), rel.ravel()]).astype("<f4").tobytes(), "application/octet-stream",
                     {"X-Size": str(m), "X-Top": repr(top)})


# -- the window ---------------------------------------------------------------------------------------------
def _other_pick(first, other):
    """main_window._other_pick for a photo picked with ``first``: of the same patient, one to analyse, of the
    same eye — else None."""
    if (other is None or other["patient_ref"] is None or other["patient_ref"] != first["patient_ref"]
            or other["modality"] in SKIP):
        return None
    if eye_of(first) is None or eye_of(first) != eye_of(other):
        return None
    return other


def _earlier(db, row):
    """main_window._earlier_photo: the same eye's last photo of an earlier day (None: none)."""
    if row["patient_ref"] is None or row["modality"] in NOT_SERIES:
        return None
    eye = eye_of(row)
    if eye not in ("OD", "OS"):
        return None
    day = row["exam_date"] or ""
    earlier = [r for r in db.images_for_patient(row["patient_ref"])
               if r["id"] != row["id"] and r["modality"] not in NOT_SERIES
               and eye_of(r) == eye and (r["exam_date"] or "") < day and r["exam_date"]]
    return max(earlier, key=lambda r: (r["exam_date"], r["exam_time"] or "", r["id"])) if earlier else None


def _photo_json(ph: Photo, row) -> dict:
    w, h = ph.size
    k = G.fit_scale((h, w))
    return {"id": ph.image_id, "eye": ph.eye, "day": ph.day, "when": ph.when, "caption": ph.caption,
            "disc_found": ph.disc_found, "scale_known": ph.scale_known, "version": version(row),
            "rd": isinstance((ph.meta or {}).get("rd"), dict),          # (망막박리 drawn on the 3D tab: on at first)
            "exam_date": row["exam_date"],
            "wide": {"w": max(1, round(w * k)) if k < 1 else w, "h": max(1, round(h * k)) if k < 1 else h,
                     "disc": [ph.disc[0] * k, ph.disc[1] * k] if ph.disc_found else None,
                     "fovea": [ph.fovea[0] * k, ph.fovea[1] * k] if ph.fovea is not None else None}}


@action("glaucoma", "open")
def open_(req):
    """The window for the photo ``id`` (main_window._build_glaucoma) — with ``second`` (the ② photo) or ``pick``
    (the other of two photos picked, taken only when it is of the same patient and eye) as its pair: the photos,
    the line over the tabs, the tab to start on, and what 경과 비교 may choose from (the patient's photos of each
    eye). Why it cannot open, in words (EditError)."""
    db = req.db
    first = req.row("id")
    second = None
    if req.int("second", 0) and req.int("second") != first["id"]:
        second = db.get_image(req.int("second"))
        if second is None:
            raise EditError("사진이 삭제되었습니다. 다시 선택하세요.")
    elif req.int("pick", 0) and req.int("pick") != first["id"]:
        second = _other_pick(first, db.get_image(req.int("pick")))
    rows = [first] + ([second] if second is not None else [])
    if len(rows) == 2 and first["patient_ref"] is None:
        raise EditError("여러 사진을 비교하려면 먼저 환자를 지정하세요.")
    if len(rows) == 2 and first["patient_ref"] != second["patient_ref"]:
        raise EditError("서로 다른 환자의 사진입니다.")
    photos = []
    with req.work():
        for row in rows:
            _analysable(row)
            if req.web.load(row) is None:
                raise EditError(f"영상을 열 수 없습니다: {Path(row['original_path'] or row['file_path']).name}")
            photos.append(make_photo(req, row))
    p = db.get_patient(first["patient_ref"]) if first["patient_ref"] else None
    bits = [p["name"] or "(이름 없음)", f"ID {p['patient_id']}"] if p is not None else ["미분류"]
    bits += [ph.caption for ph in photos]
    pair = len(photos) == 2 and common_eye(photos) is not None
    same_day = pair and bool(photos[0].day) and photos[0].day == photos[1].day
    eyes = {}
    if first["patient_ref"] is not None:
        for r in db.images_for_patient(first["patient_ref"]):
            if r["modality"] not in NOT_SERIES:
                eyes[str(r["id"])] = eye_of(r)
    earlier = _earlier(db, first)
    return {"photos": [_photo_json(ph, r) for ph, r in zip(photos, rows)], "title": "  ·  ".join(bits),
            "stem": "_".join(x for x in (p["patient_id"] if p is not None else "", "glaucoma",
                                        first["exam_date"] or "") if x),
            "patient": first["patient_ref"], "pair": pair, "same_day": same_day,
            "start": ("stereo" if same_day else "progress") if pair else "disc",
            "method": req.settings.disc3d_method if req.settings.disc3d_method in disc3d.METHODS else "hybrid",
            "stereo_method": (req.settings.disc3d_stereo_method
                              if req.settings.disc3d_stereo_method in disc3d.STEREO_METHODS else "parallax_vessels"),
            "eyes": eyes, "earlier": earlier["id"] if earlier is not None else None,
            "level": disc3d.CUP_LEVEL * 100, "fibre_max": disc3d.FIBRE_MAX, "tex_px": disc3d.TEX_PX,
            "depth_dd": disc3d.DEPTH_DD, "view_dist": disc3d.VIEW_DIST, "whole_px": disc3d.WHOLE_PX,
            "whole_trim": disc3d.WHOLE_TRIM, "whole_wall": [disc3d.WHOLE_WALL, disc3d.WHOLE_WALL_TINT],
            "whole_back": [disc3d.WHOLE_BACK, disc3d.WHOLE_BACK_MEAN, disc3d.WHOLE_BACK_GREY, disc3d.WHOLE_BACK_EDGE]}


# -- 그린 필터 ---------------------------------------------------------------------------------------------------
@action("glaucoma", "wide_image")
def wide_image(req):
    """WideTab.picture: the whole photo (``glaucoma.fit``) through the filter — ``look`` green · redfree (RNFL 대비
    강화 ``k``) · color."""
    row = req.row("id")
    _analysable(row)
    look = req.str("look", "green")
    look = look if look in WD_LOOKS else "green"
    k = round(min(3.0, max(0.0, req.float("k", 1.5))), 1)
    with req.work():
        src = _cached(("wide", row["id"], version(row)), lambda: G.fit(req.pixels(row)))
        if look == "green":
            out = imaging.adjust(src, channel="green")
        elif look == "redfree":
            out = G.enhance_wide(src, True, k)
        else:
            out = src
        return Reply.jpeg(out, 92)


def _point(v, what):
    try:
        x, y = float(v[0]), float(v[1])
    except (TypeError, ValueError, IndexError):
        raise ValueError(what) from None
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(what)
    return x, y


@action("glaucoma", "wide_info", method="POST")
def wide_info(req):
    """WideTab._changed and _overlay's geometry: for the disc and fovea marked, the eye and the disc–fovea angle,
    each finding's clock hour · sector · distance · matching field, the Garway-Heath sectors and the 24-2 points."""
    disc = _point(req.get("disc"), "disc") if req.get("disc") else None
    fovea = _point(req.get("fovea"), "fovea") if req.get("fovea") else None
    if not (disc and fovea) or math.hypot(disc[0] - fovea[0], disc[1] - fovea[1]) < 1e-6:
        return {"ready": False}
    marks = req.get("marks") or []
    if not isinstance(marks, list):
        raise ValueError("marks")
    ax = G.axes(disc, fovea)
    ang = G.disc_fovea_angle(disc, fovea)
    found = []
    for k, m in enumerate(marks[:200], 1):
        x, y = _point(m, "marks")
        kind = str(m[2]) if len(m) > 2 and str(m[2]) in WD_KINDS else WD_KINDS[0]
        f = G.sector_info(disc, fovea, (x, y))
        found.append({"title": f"{k}. {kind} · {f['hour']}시 방향", "sector": f"{f['sector']} 구역, 유두에서 {f['dd']:.1f} DD",
                      "field": f"대응 시야: {f['field']}"})
    return {"ready": True, "eye": "OD" if ax["od"] else "OS",
            "geo": f"{'OD (우안)' if ax['od'] else 'OS (좌안)'}  ·  유두–황반 각 {abs(ang):.1f}° {'아래' if ang >= 0 else '위'}",
            "findings": found,
            "sectors": [[name, list(rgb), _pts(pts)] for name, rgb, pts in G.sector_polygons(disc, fovea)],
            "vf": [[round(x, 2), round(y, 2), bool(up)] for x, y, up in G.vf_points(disc, fovea)]}


# -- 경과 비교 ---------------------------------------------------------------------------------------------------
def _pair_frame(ph: Photo, region: str) -> np.ndarray:
    """_PairTab.frame."""
    factor = {k: f for k, _, f in REGIONS}[region]
    if not factor:
        return G.fit(ph.rgb)
    crop, _, _ = G.crop_square(ph.rgb, *ph.disc, factor * ph.disc_px)
    return G.match_size(crop, np.empty((PAIR_PX, PAIR_PX, 3), np.uint8))


def _pair(req):
    """The two photos of 경과 비교 (the earlier one first — ProgressTab) cut to ``region``: (photos, a, b)."""
    photos = _photos(req)
    if len(photos) != 2:
        raise EditError(NEED_PAIR)
    if common_eye(photos) is None:
        raise EditError(NEED_SAME_EYE)
    photos = sorted(photos, key=lambda ph: (ph.when or "", ph.image_id))
    region = req.str("region", "disc")
    region = region if region in {k for k, _, _ in REGIONS} else "disc"

    def make():
        a = _pair_frame(photos[0], region)
        return a, G.match_size(_pair_frame(photos[1], region), a)
    a, b = _cached(("pair", photos[0].key, photos[1].key, region), make)
    return photos, region, a, b


def _px(v: float) -> str:
    return f"{v:+.1f} px".replace(".0 px", " px")


def _offset(req) -> tuple[float, float, float, float]:
    lim = PAIR_LIMIT
    angle, scale = req.float("angle", 0.0), req.float("scale", 1.0)
    if not (-45.0 <= angle <= 45.0) or not (0.5 <= scale <= 2.0):
        raise ValueError("turn")
    return angle, scale, max(-lim, min(lim, req.float("dx", 0.0))), max(-lim, min(lim, req.float("dy", 0.0)))


def _turned(b, angle, scale, dx, dy):
    """_PairTab.set_offset: the second photo turned, sized and shifted onto the first."""
    if abs(angle) > 1e-6 or abs(scale - 1.0) > 1e-6:
        return G.turned(b, angle, scale, dx, dy)
    return G.shifted(b, dx, dy)


@action("glaucoma", "pair")
def pair(req):
    """경과 비교: the two photos in the order of time, and 자동 맞춤 (_PairTab.auto_align) — the turn, size and shift
    that lay the later one on the earlier one, with the line the tab says it in."""
    with req.work():
        photos, region, a, b = _pair(req)
        found = _cached(("pair_fit", photos[0].key, photos[1].key, region), lambda: G.find_turn(a, b))
        if found is not None and abs(found[2]) <= PAIR_LIMIT and abs(found[3]) <= PAIR_LIMIT:
            angle, scale, dx, dy = found
        else:
            angle, scale = 0.0, 1.0
            dx, dy = G.find_shift(a, b)
        dx, dy = max(-PAIR_LIMIT, min(PAIR_LIMIT, dx)), max(-PAIR_LIMIT, min(PAIR_LIMIT, dy))
        turn = (f" · 회전 {angle:+.1f}° · 크기 {scale * 100:.1f}%"
                if abs(angle) >= 0.05 or abs(scale - 1) >= 0.0005 else "")
        return {"ids": [p.image_id for p in photos], "region": region, "size": [int(a.shape[1]), int(a.shape[0])],
                "angle": float(angle), "scale": float(scale), "dx": float(dx), "dy": float(dy),
                "status": f"좌우 {_px(dx)} · 상하 {_px(dy)}{turn}", "eye": common_eye(photos),
                "versions": {str(p.image_id): p.key[1] for p in photos},
                "dates": f"{photos[0].day or '날짜 미상'}  →  {photos[1].day or '날짜 미상'}",
                "note": "녹내장 분석 — 경과 비교" + (f" ({' → '.join(p.day for p in photos if p.day)})"
                                                if any(p.day for p in photos) else "")}


@action("glaucoma", "pair_image")
def pair_image(req):
    """경과 비교's pictures: ``what`` a (the earlier) · b (the later, laid on it by ``angle`` · ``scale`` · ``dx`` ·
    ``dy``) · blend (``mix`` 0…100) · diff (변화 지도) — ProgressTab.compose."""
    what = req.str("what", "a")
    with req.work():
        _photos_, _region, a, b = _pair(req)
        if what == "a":
            return Reply.jpeg(a, 92)
        bs = _turned(b, *_offset(req))
        if what == "b":
            return Reply.jpeg(bs, 92)
        if what == "blend":
            return Reply.jpeg(G.blend(a, bs, min(100.0, max(0.0, req.float("mix", 50.0))) / 100), 92)
        if what == "diff":
            return Reply.jpeg(G.diff_map(a, bs), 92)
        raise ValueError("what")


# -- 환자 설명 ---------------------------------------------------------------------------------------------------
@action("glaucoma", "explain")
def explain(req):
    """ExplainTab's words: the stages, a sentence for each, the C/D and field of the schematic, the model note."""
    return {"stages": list(G.STAGES), "text": list(G.STAGE_TEXT),
            "cd": [f"모식도의 C/D 약 {G.STAGE_CUP[i]:.1f} · 남은 시야(예시) 약 {round(G.STAGE_FIELD[i] * 100)}%"
                   for i in range(len(G.STAGES))],
            "model": G.NOTE_MODEL, "notes": [f"녹내장 환자 설명 — {s} (설명용 모형)" for s in G.STAGES]}


@action("glaucoma", "explain_image")
def explain_image(req):
    """ExplainTab's picture of a stage: the schematic disc beside what the patient sees (glaucoma.explain_picture)."""
    stage = max(0, min(len(G.STAGES) - 1, req.int("stage", 0)))
    with req.work():
        scene = _cached(("scene", 600), lambda: G.sample_scene(600))
        return Reply.png(_cached(("explain", stage), lambda: G.explain_picture(stage, 600, scene)))


# -- 환자 기록에 저장 ---------------------------------------------------------------------------------------------
@action("glaucoma", "save", method="POST", write=True)
def save(req):
    """환자 기록에 저장 (GlaucomaDialog.save_to_record → main_window._save_glaucoma): the picture the tab shows (the
    body: PNG or JPEG) as a new photo of the patient, modality "glaucoma", next to the photos it was made of
    (``ids``) — only while they are as the window found them (``versions``, ``patient``)."""
    ids = req.ids("ids")
    if not ids:
        raise EditError("저장할 분석 화면이 없습니다")
    rows = [req.db.get_image(i) for i in ids]
    if any(r is None for r in rows):
        raise EditError("저장하지 못했습니다 — 원본 사진이 없거나 삭제되었습니다. 분석을 다시 여세요.")
    refs = {r["patient_ref"] for r in rows}
    expected = req.get("patient")
    if len(refs) != 1 or (req.has("patient") and refs != {None if expected in (None, "", "none") else int(expected)}):
        raise EditError("저장하지 못했습니다 — 사진의 환자 소속이 바뀌었습니다. 분석을 다시 여세요.")
    versions = req.get("versions")
    if isinstance(versions, str) and versions:
        try:
            versions = json.loads(versions)
        except ValueError:
            raise ValueError("versions") from None
    if isinstance(versions, dict) and any(version(r) != versions.get(str(r["id"])) for r in rows):
        raise EditError("저장하지 못했습니다 — 원본 사진 정보가 바뀌었습니다. 분석을 다시 여세요.")
    eye = req.str("eye") or None
    if len(rows) > 1:
        if eye not in ("OD", "OS"):
            raise EditError(NEED_SAME_EYE)
        if None in refs or {eye_of(r) for r in rows} != {eye}:
            raise EditError("저장하지 못했습니다 — 같은 눈(OD 또는 OS)이 확인된 사진만 함께 저장할 수 있습니다.")
    data = req.body
    if not data or len(data) > SAVE_MAX:
        raise ValueError("picture")
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in ("PNG", "JPEG") or max(img.size) > SAVE_SIDE:
                raise ValueError("picture")
            rgb = np.asarray(img.convert("RGB"))
    except (OSError, Image.DecompressionBombError):
        raise ValueError("picture") from None
    note = req.str("note", "녹내장 분석")[:300] or "녹내장 분석"
    new_id = req.add_derived(rows[0], rgb, note, suffix="녹내장", derived_from=[r["id"] for r in rows],
                             laterality=eye if eye in ("OD", "OS") else None, modality="glaucoma",
                             fov_deg=None, fov_type=None, projection=None, circle_cx=None, circle_cy=None,
                             circle_r=None, disc_x=None, disc_y=None, fovea_x=None, fovea_y=None)
    return {"id": new_id, "note": note, "said": f"환자 기록에 새 사진으로 저장했습니다 — {note}"}
