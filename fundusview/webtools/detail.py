"""Detail on the web page (``web/app.js`` · ``web/disc3d.js``): the 시신경 유두 pane turned as a surface — 유두 3D,
the viewer's 0.13.68 (``ui/disc3d_pane.py`` · ``main_window._fill_disc3d``) — answered with the same Qt-free code.

The viewer cuts a square ``FIELD`` disc diameters wide round the photo's disc from the photo as shown (its
processing — Red-free, 대비 … — laid on the surface) and works the shape out of the same square of the photo as
taken (``disc3d.height_one_photo`` by 설정 → 일반 → 유두 모양 한 장 추정); then it turns that surface itself. Here
the server sends the square and the shape (:func:`disc3d_pane`), and the page turns it with WebGL as 녹내장 분석's
3D does (t_glaucoma.js ``Surface`` — the projection of ``disc3d.render``), the tones of the big photo laid on the
texture by the page (the same table). Where a browser has no WebGL the server draws it (:func:`disc3d_frame`).

Nothing is worked out until the page asks — 유두 3D off, Detail costs nothing more. The shape of a few photos is
kept (``SHAPES_KEPT``), as the pane keeps it.
"""
from __future__ import annotations

import base64
import io
import threading
from collections import OrderedDict

import cv2
import numpy as np
from PIL import Image

from . import Reply, action
from .. import disc3d, discpair, webapi
from .glaucoma import _disc_source

# -- the pane's numbers (ui/disc3d_pane.py: that module is Qt's, so they are written here again — a test holds
#    the two the same)
FIELD = 3.5              # the picture is this many disc diameters across (녹내장 분석's 보통)
TEX_PX = 512             # … cut to this many pixels a side
YAW, PITCH = -24.0, 30.0     # the first view: the disc at a slant, the cup's far wall in sight
RELIEF = 1.5             # depth as 녹내장 분석's 깊이 과장 150 %
LIMIT = 65.0             # how far it turns (degrees)
TURN = 0.35              # degrees per pixel dragged
ZOOM, ZOOM_RANGE = 0.92, (0.55, 2.6)
MAX_PX = 900             # a picture drawn by the server: never larger than this
DELAY_MS = 120           # a new photo: asked for once the photos stop changing this long
SHAPES_KEPT = 6          # the shapes of the last photos, kept
BG = (12, 12, 13)        # the pane's own black
NO_DISC = "시신경 유두를 찾지 못했습니다\n큰 사진에서 오른쪽 클릭 → 시신경유두로 지정"
BADGE = "3D · 추정"
TEX_JPEG = 92

_SHAPES: OrderedDict = OrderedDict()     # (photo, file, disc, side, method) → heights
_LOCK = threading.Lock()


def cut(rgb: np.ndarray, cx: float, cy: float, side: float, px: int = TEX_PX) -> np.ndarray:
    """Disc3DView._cut: the square of ``side`` px round ``(cx, cy)`` (black beyond the photo) at ``px`` — cut from
    the array itself: a 25-megapixel photo is not copied whole for it."""
    n = max(8, int(round(side)))
    x0, y0 = int(round(cx - n / 2.0)), int(round(cy - n / 2.0))
    h, w = rgb.shape[:2]
    ax0, ay0, ax1, ay1 = max(x0, 0), max(y0, 0), min(x0 + n, w), min(y0 + n, h)
    out = np.zeros((n, n, 3), np.uint8)
    if ax1 > ax0 and ay1 > ay0:
        part = rgb[ay0:ay1, ax0:ax1]
        out[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0] = part[..., :3] if part.ndim == 3 else part[..., None]
    return cv2.resize(out, (px, px), interpolation=cv2.INTER_AREA if n > px else cv2.INTER_LINEAR)


def _method(req) -> str:
    m = req.str("method") or getattr(req.settings, "disc3d_method", "hybrid")
    return m if m in disc3d.METHODS else "hybrid"


def _ops(req) -> list[str]:
    return [o for o in req.str("ops").split(",") if o]


def _work(req) -> dict | None:
    """What the pane turns for the photo ``id`` (as shown: ``ch`` · ``ops``): the square of the photo, the shape,
    where the square lies on the photo — or None when the photo's disc is not known (``NO_DISC``)."""
    row = req.row("id")
    if row["disc_x"] is None:
        return None
    path = webapi.image_path(row)
    if path is None:
        raise LookupError("file")
    method = _method(req)
    with req.work():
        taken = req.pixels(row)
        size = (int(taken.shape[1]), int(taken.shape[0]))
        disc, geo, *_ = _disc_source(row, size, lambda: taken)
        disc_px = float(discpair.disc_diameter_px(geo, disc, size))
        side = FIELD * max(disc_px, 8.0)
        cx, cy = float(disc[0]), float(disc[1])
        tex = cut(req.web.processed(row, req.str("ch", "rgb"), _ops(req)), cx, cy, side)
        key = (row["id"], webapi.WebService._file_key(path), round(cx, 1), round(cy, 1), round(side, 1), method)
        with _LOCK:
            H = _SHAPES.get(key)
            if H is not None:
                _SHAPES.move_to_end(key)
        if H is None:
            H = np.ascontiguousarray(disc3d.height_one_photo(cut(taken, cx, cy, side), 1.0 / FIELD, method), np.float32)
            with _LOCK:
                _SHAPES[key] = H
                while len(_SHAPES) > SHAPES_KEPT:
                    _SHAPES.popitem(last=False)
    return {"tex": tex, "H": H, "field": (cx - side / 2.0, cy - side / 2.0, side), "disc_px": disc_px,
            "method": method}


def _jpeg(rgb: np.ndarray, quality: int = TEX_JPEG) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(rgb[..., :3])).save(buf, "JPEG", quality=quality, subsampling=0)
    return buf.getvalue()


@action("detail", "disc3d")
def disc3d_pane(req):
    """유두 3D of the photo ``id`` as shown (``ch`` · ``ops``): the square of the photo the surface is laid with (a
    JPEG data URL, ``n`` px — before the tones, which the page lays on as on the big photo), the shape (``heights``:
    float32 little-endian, ``m`` × ``m``, base64), the depth of height -1 in texture pixels, the view's numbers, and
    ``field`` — the square of the photo turned (x, y, side: the yellow frame on the big photo). A photo whose disc is
    not known: ``{"note": NO_DISC}``."""
    found = _work(req)
    if found is None:
        return {"note": NO_DISC}
    H = found["H"]
    return {"n": TEX_PX, "m": int(H.shape[0]), "field": [round(v, 2) for v in found["field"]],
            "disc_px": round(found["disc_px"], 2), "method": found["method"],
            "depth": RELIEF * disc3d.DEPTH_DD * TEX_PX / FIELD, "view_dist": disc3d.VIEW_DIST,
            "view": {"yaw": YAW, "pitch": PITCH, "zoom": ZOOM, "zoom_range": list(ZOOM_RANGE), "limit": LIMIT,
                     "turn": TURN, "delay_ms": DELAY_MS, "bg": list(BG)},
            "badge": BADGE,
            "tex": "data:image/jpeg;base64," + base64.b64encode(_jpeg(found["tex"])).decode("ascii"),
            "heights": base64.b64encode(np.ascontiguousarray(H, "<f4").tobytes()).decode("ascii")}


@action("detail", "disc3d_frame", method="POST")
def disc3d_frame(req):
    """유두 3D drawn by the server (``disc3d.render``, as the viewer's pane draws it) at ``yaw`` · ``pitch`` · ``zoom``,
    ``px`` square — for a browser without WebGL. ``lut``: the tone table of the big photo (256 numbers), laid on the
    photo before it is turned (as the viewer's pane is handed the photo as shown)."""
    found = _work(req)
    if found is None:
        raise LookupError("disc")
    tex = found["tex"]
    lut = req.get("lut")
    if lut is not None:
        table = np.asarray(lut, np.float64)
        if table.shape != (256,) or not np.all(np.isfinite(table)):
            raise ValueError("lut")
        tex = np.clip(np.round(table), 0, 255).astype(np.uint8)[tex]
    yaw = max(-LIMIT, min(LIMIT, req.float("yaw", YAW)))
    pitch = max(-LIMIT, min(LIMIT, req.float("pitch", PITCH)))
    zoom = max(ZOOM_RANGE[0], min(ZOOM_RANGE[1], req.float("zoom", ZOOM)))
    px = max(64, min(MAX_PX, req.int("px", 420)))
    img = disc3d.render(tex, found["H"], RELIEF * disc3d.DEPTH_DD * TEX_PX / FIELD, yaw, pitch, out_px=px, zoom=zoom,
                        perspective=disc3d.VIEW_DIST, background=BG)
    return Reply.jpeg(img, 90)
