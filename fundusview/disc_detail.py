"""유두 3D (Detail, 0.13.68 · 0.13.70) without Qt: what the turned disc pane works out — the viewer's
``ui/disc3d_pane.py`` and the web page (``webtools/glaucoma.py`` · ``web/t_disc3d.js``) both take it from here,
so the shape, the C/D lines and the numbers are the same in the program and in a browser.

The disc of a photo is cut square round it, ``FIELD`` disc diameters wide, at ``TEX_PX`` (:func:`cut`); the
shape is estimated from that cut as 녹내장 분석's 3D tab does it (``disc3d.height_one_photo``); the disc's
margin and the cup on the shape's line of equal depth are found as its C/D tab's 자동 맞춤 finds them
(:func:`auto_outlines`). Lines set by hand are kept with the photo in the photo's own pixels
(``meta_json["cd"]``: :func:`to_photo` · :func:`from_photo`).
"""
from __future__ import annotations

import cv2
import numpy as np

from . import disc3d
from . import glaucoma as G

FIELD = 3.5              # the picture is this many disc diameters across (녹내장 분석's 보통)
TEX_PX = 512             # … cut to this many pixels a side (the pane is small: 640 is not needed)
YAW, PITCH = -24.0, 30.0     # the first view: the disc at a slant, the cup's far wall in sight
RELIEF = 1.5             # depth as 녹내장 분석's 깊이 과장 150 %: in a pane this small the hollow reads at a glance
LIMIT = 65.0             # how far it turns (degrees)
TURN = 0.35              # degrees per pixel dragged
ZOOM, ZOOM_RANGE = 1.15, (0.55, 2.6)     # (0.13.70: nearer at first — the disc a third of the pane)
ZOOM_STEP = 1.12         # the wheel: one notch nearer / farther
DRAG_PX = 420            # while dragged: drawn at most this large (sharp again when let go)
MAX_PX = 900             # … and never larger than this
DELAY_MS = 120           # a new photo: worked out once the photos stop changing this long
SHAPES_KEPT = 6          # the shapes of the last photos, kept
BG = (12, 12, 13)        # the pane's own black (style.qss: QFrame#ovPane)
NO_DISC = "시신경 유두를 찾지 못했습니다\n큰 사진에서 오른쪽 클릭 → 시신경유두로 지정"
BADGE = "3D · 추정"
GRAB_PX = 10             # C/D: a point of a line is taken this near (px on screen) …
LINE_PX = 7              # … and the line itself this near
SIZE_RANGE = (0.3, 3.0)  # a line dragged: the whole line this much smaller / larger at most
CD_NONE = "컵을 찾지 못함 — 노란 선을 끌어 맞추세요"
TIP = ("유두 3D — 드래그: 돌리기 · 휠: 배율 · 오른쪽 클릭: 처음 각도 · 더블클릭: 평면으로\n"
       "C/D (추정): 초록 선 = 디스크, 노란 선 = 컵 — 점을 끌면 그 점이, 선을 끌면 선 전체가 "
       "커지거나 작아집니다 · [C/D] 누르기: 선 숨기기 / 보이기 · [↺ 자동]: 자동으로 되돌리기")


def field_of(disc: tuple[float, float], disc_px: float) -> tuple[float, float, float]:
    """``(x, y, side)``: the square of the photo (its pixels) that is turned — the frame on the big photo."""
    side = FIELD * max(float(disc_px), 8.0)
    return float(disc[0]) - side / 2.0, float(disc[1]) - side / 2.0, side


def depth_px() -> float:
    """The depth of height -1 on the turned disc, in texture pixels."""
    return RELIEF * disc3d.DEPTH_DD * TEX_PX / FIELD


def cut(rgb: np.ndarray, cx: float, cy: float, side: float) -> np.ndarray:
    """The square of ``side`` px round ``(cx, cy)`` (black beyond the photo, as ``glaucoma.crop_square``)
    at ``TEX_PX`` — cut from the array itself: a 25-megapixel photo is not copied whole for it."""
    n = max(8, int(round(side)))
    x0, y0 = int(round(cx - n / 2.0)), int(round(cy - n / 2.0))
    h, w = rgb.shape[:2]
    ax0, ay0, ax1, ay1 = max(x0, 0), max(y0, 0), min(x0 + n, w), min(y0 + n, h)
    out = np.zeros((n, n, 3), np.uint8)
    if ax1 > ax0 and ay1 > ay0:
        part = rgb[ay0:ay1, ax0:ax1]
        out[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0] = part[..., :3] if part.ndim == 3 else part[..., None]
    return cv2.resize(out, (TEX_PX, TEX_PX), interpolation=cv2.INTER_AREA if n > TEX_PX else cv2.INTER_LINEAR)


def auto_outlines(src: np.ndarray, H: np.ndarray, info: dict | None = None) -> dict:
    """The disc's margin and the cup of the picture ``src`` (cut round the disc, ``FIELD`` disc diameters
    wide) with the shape ``H``, as 녹내장 분석's 자동 맞춤 puts them: ``{"disc", "cup"`` — ``G.RING`` points each,
    pixels of ``src`` — ``"found": {"disc", "cup"}}``. What is not found is an oval of the size expected."""
    n = float(src.shape[0])
    r, c = n / FIELD / 2.0, (n - 1) / 2.0
    margin = G.find_disc_margin(src, 1.0 / FIELD)
    disc = (np.asarray(margin["pts"], np.float64) if margin is not None
            else G.ring({"cx": c, "cy": c, "rx": r * 0.95, "ry": r * 1.05}))
    cup = None
    if (info or {}).get("cup", True):
        kh = H.shape[0] / n
        got = disc3d.cup_from_surface(H, G.moved({"pts": disc}, kh, 0.5 * kh - 0.5, 0.5 * kh - 0.5))
        if got is not None:
            cup = G.ring({"poly": (got[1].astype(np.float64) + 0.5) / kh - 0.5})
    found = {"disc": margin is not None, "cup": cup is not None}
    if cup is None:
        o = G.centre({"pts": disc})
        cup = o + (disc - o) * 0.5
    return {"disc": disc, "cup": np.asarray(cup, np.float64), "found": found}


def shape(src: np.ndarray, method: str = "hybrid") -> tuple[np.ndarray, dict | None]:
    """The surface of the cut ``src`` (``method``: 설정 → 일반 → 유두 모양 한 장 추정) and its C/D lines as found
    (None where they could not be: the turned disc is shown without)."""
    info: dict = {}
    H = disc3d.height_one_photo(src, 1.0 / FIELD, method if method in disc3d.METHODS else "hybrid", info=info)
    try:
        auto = auto_outlines(src, H, info)
    except Exception:                # (the lines are an extra: the turned disc is shown without)
        auto = None
    return H, auto


def from_photo(marks, fld: tuple[float, float, float]) -> dict | None:
    """The photo's own lines (``meta_json["cd"]``: ``G.RING`` points each in the photo's pixels) in the
    texture's pixels — None when there are none (or they cannot be read)."""
    if not marks:
        return None
    x0, y0, side = fld
    k = TEX_PX / side
    try:
        return {w: (np.asarray(marks[w], np.float64).reshape(G.RING, 2) - (x0, y0)) * k - 0.5 for w in ("disc", "cup")}
    except (KeyError, TypeError, ValueError):
        return None


def to_photo(lines: dict, fld: tuple[float, float, float]) -> dict:
    """Lines in the texture's pixels → the photo's pixels, as they are kept (``meta_json["cd"]``)."""
    x0, y0, side = fld
    k = side / TEX_PX
    return {w: [[round(float(x), 1), round(float(y), 1)] for x, y in (np.asarray(lines[w], np.float64) + 0.5) * k + (x0, y0)]
            for w in ("disc", "cup")}


def cd_colour(v: float | None) -> str:
    """The C/D number's colour: under 0.5 green · 0.5 to 0.7 orange · 0.7 and over red (none: grey)."""
    if v is None:
        return "#b2b8c2"
    return "#ff453a" if v >= 0.7 else "#ff9f0a" if v >= 0.5 else "#30d158"


__all__ = ["FIELD", "TEX_PX", "YAW", "PITCH", "RELIEF", "LIMIT", "ZOOM", "ZOOM_RANGE", "NO_DISC", "BADGE", "CD_NONE",
           "field_of", "depth_px", "cut", "auto_outlines", "shape", "from_photo", "to_photo", "cd_colour"]
