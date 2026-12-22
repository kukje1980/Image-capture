"""3D 안구 보기 for the web page (``web/t_eye3d*.js``): the viewer's 3D tab — the eye of ``ui/eye3d.py``
with the controls of ``ui/main_window.py`` — in a browser.

The page draws the eye itself (WebGL 2). What it draws with is the program's own and does not change
with the photos: the shaders of ``ui/eye3d.py`` (GLSL 1.20, written again for WebGL 2), the eye model
of ``ui/eye_model.py`` (its dimensions, the profiles the meshes are turned from, the zonules, the
muscles) and its textures. :func:`build_data` writes them once into static files of ``web/`` —
``t_eye3d_data.json`` and the ``t_eye3d_*.jpg / png`` textures — as ``web3d/build.py`` does for the
3D page (``ui/eye3d.py`` needs PySide6: it is imported only there, never while serving).

What the server answers is about a photo, as the viewer works it out before it gives the photo to the
eye (``_update_3d`` · ``_push_mapping`` · ``_refresh_photo3d``):

* ``mapping``  — what ``EyeView.set_mapping`` / ``set_landmarks`` / ``set_pins`` are given: the field of
  view, its kind and the projection (the photo's, else its camera's), the camera's viewpoint and lens
  curve, the eye, the image circle, the disc and the macula (and whether they were marked by hand),
  the pins; with the 사진 card's name line and a montage's span;
* ``alpha``    — the photo's alpha mask (``imaging.fundus_alpha``) at the size of the texture;
* ``relief``   — the heights of 망막 높낮이 (``relief.vessels`` · ``relief.height_map``);
* ``settings`` — the 3D settings of the viewer (the page keeps its own, starting from these), the
  devices of the 장비 list;
* ``save_mapping`` (화각·투영 저장) and ``eye`` (눈: 자동 · OD · OS) — the 3D tab's changes to a photo;
* ``rd`` · ``rd_edit`` — 망막박리 (추정) (0.13.60, ``detach.py``): the range and the tears kept with the
  photo (``meta_json["rd"]``), the height estimated from them and the photo, as ``_push_rd`` · ``_rd_store``.

The disc and the macula are marked with ``/api/photo/<id>/mark`` and the pins kept with
``/api/photo/<id>/pins``, as on the 2D page.
"""
from __future__ import annotations

import base64
import io
import json
import math
import re
import threading
import zlib
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PIL import Image

from .. import detach, imaging, photos, placement
from .. import projection as proj
from .. import relief as rl
from ..montage import coverage_span, span_text
from ..profiles import get_profile
from . import Reply, action

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
DATA_FILE = "t_eye3d_data.json"
TEXTURES = {   # unit name → file (the iris: its colour and its alpha apart — a JPEG is far smaller)
    "iris": "t_eye3d_iris.jpg", "iris_a": "t_eye3d_iris_a.jpg", "scl_a": "t_eye3d_scl_a.jpg",
    "scl_p": "t_eye3d_scl_p.jpg", "peri": "t_eye3d_peri.jpg",
}

# 장비 (the 사진 card), as the viewer lists them: key, label
DEVICES = (("generic", "일반 안저카메라 (45°)"), ("reticam", "RetiCam 3100 Plus (176°)"),
           ("apollo", "APOLLO (135° · 165°)"), ("kowa_vk2", "Kowa VK-2 (45°)"), ("optos", "Optos 초광각 (200°)"))
# the photo's name line of the 사진 card (main_window.DEVICE_LABELS)
DEVICE_LABELS = {"generic": "45°", "reticam": "RetiCam 176°", "apollo": "APOLLO", "kowa_vk2": "VK-2 45°",
                 "kowa_vk2_id": "VK-2 45°", "optos": "Optos 200°"}
EYE_TEXT = {"OD": "우안", "OS": "좌안"}
MAX_TEXTURE = 4096        # EyeView.set_image: at most 4096 pixels across on the eye

# the viewer's 3D settings (config.Settings) the page starts from
SETTINGS = ("view3d_detail", "panel3d", "wheel3d", "bars_movable3d", "relief3d", "auto_rotate3d", "glass3d",
            "align3d", "surface3d", "surface_height3d", "slit_dir3d", "autofind3d", "smooth_motion",
            "bars_shown3d", "pano3d_side", "pano3d_loop", "pano3d_axes", "rd3d", "rd_height3d")


# -- a photo on the eye ---------------------------------------------------------------------------
def _xy(v) -> list | None:
    return None if v is None else [round(float(x), 3) for x in v]


def _laterality_source(row) -> str | None:
    src = photos.meta_of(row).get("sources", {})
    return src.get("laterality") if isinstance(src, dict) else None


def photo_mapping(web, row, info: dict | None = None) -> dict:
    """What the viewer gives the 3D eye for the photo ``row`` (``_update_3d`` · ``_push_mapping`` ·
    ``_refresh_photo3d`` · ``_push_pins``): sizes and marks in the photo's own pixels."""
    prof = get_profile(row["profile"])
    circle, disc, fovea = photos.marks_of(row)
    mark_circle = circle
    if not circle:                       # (as _update_3d: the circle found in the pixels)
        rgb = web.load(row)
        if rgb is not None:
            circle = tuple(float(v) for v in imaging.detect_circle(rgb))
    fov = photos.field_of(row)
    fov_type = row["fov_type"] or prof.fov_type
    projection = row["projection"] or prof.projection
    lat = row["laterality"] if row["laterality"] in ("OD", "OS") else None
    src = _laterality_source(row)
    pins = []
    for n, p in enumerate((info or {}).get("pins", []), 1):
        text = p["short"] + (f" — {p['note']}" if p.get("note") else "")
        pins.append({"x": p["x"], "y": p["y"], "note": p.get("note") or "", "short": p["short"],
                     "long": p.get("long", ""), "text": f"{n}  {text}"})
    montage = (row["modality"] or "") == "montage"
    name = " · ".join(x for x in ((row["exam_date"] or "")[:10], DEVICE_LABELS.get(row["profile"], ""),
                                  EYE_TEXT.get(row["laterality"] or "", "")) if x)
    return {
        "id": row["id"], "width": row["width"], "height": row["height"],
        # set_mapping
        "fov_deg": fov, "fov_type": fov_type, "projection": projection,
        "fov_guess": photos.field_guess(row), "fov_default": float(prof.fov_deg),   # (0.13.82: _placement_text)
        "piece_deg": photos.piece_deg(row),                     # (0.13.83: a piece of an Optos photo)
        "piece_range": list(photos.piece_range(row) or []) or None,
        "viewpoint": float(prof.viewpoint), "radial_c": float(prof.radial_c), "roll_deg": 0.0,
        # set_landmarks (the page leaves out what was found automatically when 자동으로 찾기 is off)
        "laterality": lat, "circle": _xy(circle), "mark_circle": _xy(mark_circle),
        "disc": _xy(disc), "fovea": _xy(fovea),
        "disc_manual": photos.by_hand(row, "disc"), "fovea_manual": photos.by_hand(row, "fovea"),
        # the 사진 card
        "name": name, "profile": row["profile"],
        "device": "kowa_vk2" if row["profile"] == "kowa_vk2_id" else (row["profile"] or "generic"),
        "eye_choice": lat if lat and src not in ("disc-estimate", "fovea-estimate") else "auto",
        "stored": {"fov_deg": row["fov_deg"], "fov_type": row["fov_type"], "projection": row["projection"]},
        # a montage: its angle is what it covers, not its map (field_from_cover)
        "field_from_cover": montage,
        # the camera's own field: not set from the disc and the macula (0.13.78, photos.field_known)
        "field_known": photos.field_known(row),
        "modality": row["modality"] or "", "modality_label": (info or {}).get("modality_label", ""),
        "exam_date": row["exam_date"] or "", "exam_time": row["exam_time"] or "",
        "pins": pins,
        "patient_ref": row["patient_ref"],
    }


@action("eye3d", "mapping")
def mapping(req):
    """GET ?id=12 or ?ids=12,15 — the photos as the 3D eye takes them (:func:`photo_mapping`)."""
    ids = req.ids("ids") or [req.int("id")]
    out = []
    for iid in ids[:9]:
        info, _ = req.web.photo(iid)          # (the macula looked for once, as the viewer does)
        row = req.db.get_image(iid)
        if row is None:
            raise LookupError("image")
        out.append(photo_mapping(req.web, row, info))
    return {"photos": out}


@action("eye3d", "alpha")
def alpha(req):
    """GET ?id=12&max=4096 — the photo's alpha mask (``imaging.fundus_alpha``: 255 on the retina, 0 on the
    black around it), as large as ``/api/render/<id>?max=`` makes the photo (a grey PNG)."""
    row = req.row("id")
    side = max(64, min(req.int("max", MAX_TEXTURE), 8192))
    with req.work():
        rgb = req.web.load(row)
        if rgb is None:
            raise LookupError("file")
        circle, _, _ = photos.marks_of(row)
        if not circle:
            circle = imaging.detect_circle(rgb)
        a = imaging.fundus_alpha(rgb, circle)
        h, w = a.shape[:2]
        if max(h, w) > side:
            a = imaging.shrink(a, side / max(h, w))
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(a.astype(np.uint8)), "L").save(buf, "PNG", compress_level=3)
    return Reply(buf.getvalue(), "image/png")


_VESSELS: OrderedDict = OrderedDict()     # (id, file, tmax) → [(vessels, step), (disc, its shape)]: kept while one looks
_VESSELS_LOCK = threading.Lock()


def _point(req, key: str):
    v = req.get(key)
    if v in (None, ""):
        return None
    try:
        x, y = (float(t) for t in (v if isinstance(v, list) else str(v).split(",")))
    except (TypeError, ValueError):
        raise ValueError(f"{key}: not a point") from None
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(f"{key}: not a point")
    return x, y


@action("eye3d", "relief")
def relief(req):
    """GET ?id=12&tmax=88&disc=x,y&fovea=x,y — 망막 높낮이: the retina's heights under the photo
    (``relief.height_map`` of ``relief.vessels`` and ``relief.disc_shape``, as ``EyeView._hmap``) for the
    photo's field (``tmax``: degrees from its centre to its edge) and the marks the eye uses, on the analysis
    grid: every ``step``-th pixel of the photo. ``heights``: −1…1 as 16-bit numbers (little-endian);
    ``shade``: what 입체 조명 reads of them (``relief.shading``, RGBA) — both deflated, base64."""
    row = req.row("id")
    tmax = req.float("tmax")
    if not 0.5 <= tmax <= 150:
        raise ValueError("tmax: out of range")
    disc, fovea = _point(req, "disc"), _point(req, "fovea")
    circle, _, _ = photos.marks_of(row)
    with req.work():
        rgb = req.web.load(row)
        if rgb is None:
            raise LookupError("file")
        if not circle:
            circle = imaging.detect_circle(rgb)
        key = (row["id"], row["file_path"], round(tmax, 1))
        with _VESSELS_LOCK:
            hit = _VESSELS.get(key)
        if hit is None:
            hit = [rl.vessels(rgb, circle, tmax), ("", None)]       # … and the disc's shape, for its mark
            with _VESSELS_LOCK:
                _VESSELS[key] = hit
                while len(_VESSELS) > 6:
                    _VESSELS.popitem(last=False)
        (v, step), (at, shape) = hit
        if at != disc:
            shape = rl.disc_shape(rgb, circle, tmax, disc)
            hit[1] = (disc, shape)
        H = rl.height_map(v, step, circle, tmax, disc, fovea, shape)
        shade = rl.shading(H, circle[2] / step / max(tmax, 1.0))
    q = np.round((np.clip(H, -1.0, 1.0) * 0.5 + 0.5) * 65535.0).astype("<u2")
    return {"w": int(H.shape[1]), "h": int(H.shape[0]), "step": float(step),
            "heights": _z(q.tobytes(), 3), "shade": _z(shade.tobytes(), 3)}


@action("eye3d", "settings")
def settings(req):
    """GET — the viewer's 3D settings (each browser keeps its own changes, starting from these), the
    devices of the 장비 list with their field of view and projection, the projections."""
    s = req.settings
    values = {k: getattr(s, k) for k in SETTINGS if hasattr(s, k)}
    devices = []
    for key, label in DEVICES:
        p = get_profile(key)
        devices.append({"key": key, "label": label, "fov_deg": float(p.fov_deg), "fov_type": p.fov_type,
                        "projection": p.projection})
    return {"settings": values, "devices": devices,
            "projections": [[k, proj.PROJECTION_LABELS[k]] for k in proj.PROJECTIONS]}


@action("eye3d", "save_mapping", method="POST", write=True)
def save_mapping(req):
    """POST {id, fov_deg, fov_type, projection} — 화각·투영 저장: the photo opens like this from now on."""
    row = req.row("id")
    fov = req.float("fov_deg")
    fov_type = req.str("fov_type")
    projection = req.str("projection")
    if not 1.0 <= fov <= 300.0 or fov_type not in ("internal", "external") or projection not in proj.PROJECTIONS:
        raise ValueError("mapping: out of range")
    req.db.update_image(row["id"], fov_deg=fov, fov_type=fov_type, projection=projection)
    photos.set_source(req.db, row["id"], "fov_deg", "manual")     # (no longer a guess: 0.13.82)
    row = req.db.get_image(row["id"])
    info, _ = req.web.photo(row["id"])
    return {"photo": photo_mapping(req.web, row, info), "text": "이 영상의 화각·투영을 저장했습니다"}


@action("eye3d", "eye", method="POST", write=True)
def eye(req):
    """POST {id, eye: "auto" | "OD" | "OS", fov_deg?, fov_type?, projection?} — 눈 (the 사진 card, as
    ``_on_eye3d``): as stated, or 자동 — from the side of the disc the macula is found on (the field of
    view as 사진 맞춤 has it, when given)."""
    row = req.row("id")
    choice = req.str("eye")
    if choice not in ("auto", "OD", "OS"):
        raise ValueError("eye: auto, OD or OS")
    iid = row["id"]
    with req.work():
        rgb = req.web.load(row)
        cam = None
        if row["circle_r"]:
            fov = req.float("fov_deg", 0.0) or None
            cam = photos.camera(row, fov, req.str("fov_type") or None, req.str("projection") or None)
        disc = (row["disc_x"], row["disc_y"]) if row["disc_x"] is not None else None
        found = None
        if rgb is not None and cam is not None and disc is not None and not photos.by_hand(row, "fovea"):
            found = imaging.detect_fovea(rgb, cam, disc, None if choice == "auto" else choice, with_side=True)
        if choice == "auto":
            side = found[3] if found is not None else imaging.laterality_from_disc(
                (disc[0], disc[1], 9.0) if disc else None, (row["circle_cx"], row["circle_cy"], row["circle_r"]))
            photos.set_laterality(req.db, iid, side, "fovea-estimate" if found is not None else "disc-estimate")
        else:
            photos.set_laterality(req.db, iid, choice, "manual")
        if found is not None:
            req.db.update_image(iid, fovea_x=found[0], fovea_y=found[1])
    row = req.db.get_image(iid)
    info, _ = req.web.photo(iid)
    return {"photo": photo_mapping(req.web, row, info)}


@action("eye3d", "span")
def span(req):
    """GET ?id=12&tmax=88 — a montage: what it covers across and down (안구 중심각, roughly) for the
    field ``tmax`` (degrees from the map's centre to its edge), as the 3D tab's caption says it."""
    row = req.row("id")
    tmax = req.float("tmax")
    with req.work():
        rgb = req.web.load(row)
        if rgb is None:
            raise LookupError("file")
        circle, _, _ = photos.marks_of(row)
        if not circle:
            circle = imaging.detect_circle(rgb)
        a = imaging.fundus_alpha(rgb, circle)
        s = coverage_span(a, math.radians(tmax), circle)
    return {"span": [float(s[0]), float(s[1])], "text": span_text(s) if s[0] or s[1] else ""}


# -- 망막박리 (추정): main_window._push_rd · _rd_auto · _rd_store · _rd_tear, detach.py -------------------------
_GRIDS: OrderedDict = OrderedDict()       # (id, file, tmax, disc, fovea) → (detach.Grid, circle)
_GRIDS_LOCK = threading.Lock()


def _rd_grid(req, row):
    """The photo on the analysis grid (``EyeView.detach_grid``) for the field and the marks the eye has, and
    the photo's camera as 사진 맞춤 has it (for the tears' distance from the macula)."""
    tmax = req.float("tmax")
    if not 0.5 <= tmax <= 150:
        raise ValueError("tmax: out of range")
    disc, fovea = _point(req, "disc"), _point(req, "fovea")
    circle, _, _ = photos.marks_of(row)
    key = (row["id"], row["file_path"], round(tmax, 2), disc, fovea)
    with _GRIDS_LOCK:
        hit = _GRIDS.get(key)
    if hit is None:
        rgb = req.web.load(row)
        if rgb is None:
            raise LookupError("file")
        if not circle:
            circle = tuple(float(v) for v in imaging.detect_circle(rgb))
        hit = (detach.grid(rgb, circle, tmax, disc, fovea), circle)
        with _GRIDS_LOCK:
            _GRIDS[key] = hit
            while len(_GRIDS) > 4:
                _GRIDS.popitem(last=False)
    g, circle = hit
    prof = get_profile(row["profile"])
    fov = req.float("fov_deg", 0.0) or photos.field_of(row)
    fov_type = req.str("fov_type") or row["fov_type"] or prof.fov_type
    projection = req.str("projection") or row["projection"] or prof.projection
    if fov_type not in ("internal", "external") or projection not in proj.PROJECTIONS or not 1.0 <= fov <= 300.0:
        raise ValueError("mapping: out of range")
    cam = placement.Camera(circle[0], circle[1], circle[2], fov, fov_type, projection, float(prof.viewpoint),
                           float(prof.radial_c), req.float("roll", 0.0))
    return g, cam


def _z16(a: np.ndarray) -> str:
    """0…1 values as 16-bit numbers (little-endian), deflated, base64."""
    return _z(np.round(np.clip(a, 0.0, 1.0) * 65535.0).astype("<u2").tobytes())


def _rd_reply(g, mask, tears, cam, **extra) -> dict:
    """The detachment as the page draws it: the grid, the range (as kept: ``detach.to_meta``) and the tears,
    and the estimate — the height ``D`` and 박리 진행's order ``G`` on the grid, and what is said of it."""
    est = detach.estimate(mask, g, tears, cam) if mask is not None else None
    kept = detach.to_meta({}, mask, tears).get("rd", {})
    h, w = g.shape
    out = {"w": int(w), "h": int(h), "step": float(g.step), "cx": float(g.cx), "cy": float(g.cy), "R": float(g.R),
           "ppd": float(g.ppd), "mask": kept.get("mask", ""), "tears": [[round(float(x), 1), round(float(y), 1)] for x, y in tears],
           "est": None, "brush": detach.BRUSH, "max_lift": detach.MAX_LIFT, "tear_deg": detach.TEAR_DEG,
           "soft": detach.SOFT, "eye_mm": detach.EYE_RADIUS_MM, **extra}
    if est is not None:
        i = est.info
        out["est"] = {"D": _z16(est.D), "G": _z16(est.G), "step": float(est.step),
                      "info": {"hours": i.hours, "clock": i.clock, "macula": i.macula, "top": float(i.top),
                               "share": float(i.share), "tears": [[int(hr), None if mm is None else float(mm)] for hr, mm in i.tears]}}
    return out


def _rd_mask(req, g):
    """The range the page sends (``detach.to_meta``'s form) on the grid — None when there is none."""
    raw = req.get("mask")
    if not raw:
        return None
    h, w = g.shape
    mask, _ = detach.from_meta({"rd": {"w": w, "h": h, "mask": raw, "tears": []}}, g.shape)
    if mask is None:
        raise ValueError("mask: not for this photo")
    return mask


def _rd_tears(req) -> list:
    out = []
    for t in (req.get("tears") or [])[: detach.MAX_TEARS]:
        x, y = (float(v) for v in t)
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("tears: not points")
        out.append((x, y))
    return out


@action("eye3d", "rd")
def rd(req):
    """GET ?id=12&tmax=88&disc=x,y&fovea=x,y&fov_deg&fov_type&projection&roll — the detachment kept with the
    photo, on the analysis grid, with its estimate (``found``: something is kept)."""
    row = req.row("id")
    with req.work():
        g, cam = _rd_grid(req, row)
        mask, tears = detach.kept(photos.meta_of(row), g)        # (not what 0.13.68 took by itself: detach.stale)
        return _rd_reply(g, mask, tears, cam, found=mask is not None)


@action("eye3d", "rd_edit", method="POST", write=True)
def rd_edit(req):
    """POST {id, tmax, disc, fovea, fov_deg, fov_type, projection, roll, op, mask, tears, x, y, store} — 자동으로
    찾기 ("auto"), 창백한 곳 잡기 ("pale"), 모두 지우기 ("clear"), the range painted (``mask``, "set") or a tear at (x, y) ("tear":
    marked, or taken away when one is there). Kept with the photo (``store``, as at the end of a stroke)."""
    row = req.row("id")
    op = req.str("op")
    if op not in ("auto", "pale", "clear", "set", "tear"):
        raise ValueError("op: auto, pale, clear, set or tear")
    extra = {}
    with req.work():
        g, cam = _rd_grid(req, row)
        mask, tears = _rd_mask(req, g), _rd_tears(req)
        store = req.bool("store", True)
        if op == "auto":
            found = detach.suggest(g)
            extra["found"] = found is not None
            if found is None:
                extra["no_model"] = bool(detach.finder_problem())     # (not "no detachment": it could not look)
                # what 0.13.68 kept by itself for this photo goes away (the page shows none of it: ``rd``)
                extra["dropped"] = not extra["no_model"] and detach.stale(photos.meta_of(req.db.get_image(row["id"])), g)
                store = extra["dropped"]
                if store:
                    mask, tears = None, []
            else:
                mask, tears = found, []
        elif op == "pale":                # 창백한 곳 잡기: the pale part (자동으로 찾기 up to 0.13.70)
            found = detach.pale_patches(g)
            extra["found"] = found is not None
            if found is None:
                store = False
            else:
                mask, tears = found, []
        elif op == "clear":
            mask, tears = None, []
        elif op == "tear":
            x, y = req.float("x"), req.float("y")
            extra["added"] = detach.toggle_tear(tears, x, y, (g.cx * g.step, g.cy * g.step, g.R * g.step), g.R / g.ppd)
        if store:
            fresh = req.db.get_image(row["id"])
            req.db.update_image(row["id"], meta_json=detach.to_meta(photos.meta_of(fresh), mask, tears))
        return _rd_reply(g, mask, tears, cam, **extra)


# -- the static data: shaders, eye model, textures (made again with ``python -m fundusview.webtools.eye3d``) --
PROGRAMS = {          # as EyeView.initializeGL composes them
    "bg": (("BG_VERT",), ("BG_FRAG",)),
    "sclera": (("VERT",), ("COMMON", "SCLERA_LIB", "MAPPING_LIB", "RETINA_LIB", "SCLERA_FRAG")),
    "cornea": (("VERT",), ("COMMON", "SCLERA_LIB", "IRIS_LIB", "MAPPING_LIB", "RETINA_LIB", "CORNEA_FRAG")),
    "wall": (("VERT",), ("COMMON", "MAPPING_LIB", "RETINA_LIB", "WALL_FRAG")),
    "tissue": (("VERT",), ("COMMON", "IRIS_LIB", "WALL_LAYERS_LIB", "TISSUE_FRAG")),
    "clear": (("VERT",), ("COMMON", "CLEAR_FRAG")),
    "section": (("VERT",), ("COMMON", "WALL_LAYERS_LIB", "SECTION_FRAG")),
    "simple_eye": (("VERT",), ("MAPPING_LIB", "SIMPLE_EYE_FRAG")),
    "simple_solid": (("VERT",), ("SIMPLE_SOLID_FRAG",)),
    "fade": (("BG_VERT",), ("FADE_FRAG",)),
    "veil": (("BG_VERT",), ("VEIL_FRAG",)),    # 파노라마 3D's way in: the dark edges and the light (0.13.59)
}


def to_es300(src: str, stage: str) -> str:
    """GLSL 1.20 → GLSL ES 3.00 (WebGL 2): the same code, the newer spelling (as web3d/build.py)."""
    src = src.replace("#version 120\n", "")
    src = "\n".join(line for line in src.splitlines() if "gl_ClipVertex" not in line)   # no clip planes:
    src = re.sub(r"\btexture2D\s*\(", "texture(", src)                                 # the shaders discard
    if stage == "vs":
        src = re.sub(r"\battribute\b", "in", src)
        src = re.sub(r"\bvarying\b", "out", src)
    else:
        src = re.sub(r"\bvarying\b", "in", src)
        src = src.replace("gl_FragColor", "fragColor_")
        src = "out vec4 fragColor_;\n" + src
    return "#version 300 es\nprecision highp float;\nprecision highp int;\nprecision highp sampler2D;\n" + src


def _b64(a: np.ndarray, dtype) -> str:
    return base64.b64encode(np.ascontiguousarray(a, dtype).tobytes()).decode("ascii")


def _z(data: bytes, level: int = 9) -> str:
    """Bytes deflated (zlib: the browser's DecompressionStream("deflate")), as base64."""
    return base64.b64encode(zlib.compress(data, level)).decode("ascii")


def _planes(q: np.ndarray, dtype) -> bytes:
    """Integers (n × k) as k planes of differences from the value before, wrapped to ``dtype`` (the page
    adds them up again with the same wrap): neighbouring vertices are near, the differences small."""
    d = np.diff(q.T.astype(np.int64), axis=1, prepend=0)
    return np.ascontiguousarray(d).astype(dtype).tobytes()


MUSCLE_SCALE = 1.25       # the muscles' coordinates are within ±1.25 (eye radius 1): 16-bit steps of 0.5 µm


def _muscles(mus) -> dict:
    """The muscle mesh small: positions in 16 and normals in 8 bits, every attribute and the indices as
    differences, deflated (≈ 110 kB instead of 580 kB)."""
    pos = np.asarray(mus.pos, np.float64).reshape(-1, 3)
    assert np.abs(pos).max() < MUSCLE_SCALE
    nrm = np.asarray(mus.nrm, np.float64).reshape(-1, 3)
    idx = np.asarray(mus.idx, np.int64).ravel()
    return {"n": int(len(pos)), "scale": MUSCLE_SCALE,
            "pos": _z(_planes(np.round(pos / MUSCLE_SCALE * 32767).astype(np.int64), "<i2")),
            "nrm": _z(_planes(np.round(nrm * 127).astype(np.int64), "i1")),
            "uv": _z(np.ascontiguousarray(mus.uv, "<f4").tobytes()),
            "idx": _z(np.diff(idx, prepend=0).astype("<i4").tobytes())}


def _profile(em, r, z, normals=None) -> dict:
    nr, nz = normals if normals is not None else em._profile_normals(r, z)
    return {k: [round(float(x), 7) for x in v] for k, v in (("r", r), ("z", z), ("nr", nr), ("nz", nz))}


def shaders() -> dict:
    """The programs of ``ui/eye3d.py`` for WebGL 2: {name: {vs, fs}} (needs PySide6)."""
    from ..ui import eye3d as e3

    return {name: {"vs": to_es300(e3._glsl(*(getattr(e3, p) for p in vs)), "vs"),
                   "fs": to_es300(e3._glsl(*(getattr(e3, p) for p in fs)), "fs")}
            for name, (vs, fs) in PROGRAMS.items()}


def data() -> dict:
    """The shaders and the eye model, as the page builds the eye from them (needs PySide6: the
    shaders are in ``ui/eye3d.py``). What is large goes deflated (``shaders_z``, the muscles)."""
    from ..ui import eye3d as e3
    from ..ui import eye_model as em

    consts = {k: float(getattr(em, k)) for k in (
        "MM", "SCLERA_T", "CHOROID_T", "RETINA_T", "R_RET", "LIMBUS_Z", "LIMBUS_R", "LIMBUS_ALPHA",
        "LIMBUS_INNER_R", "CORNEA_CENTER_Z", "CORNEA_R", "N_AQUEOUS", "IRIS_Z", "IRIS_BACK_Z", "IRIS_ROOT_R",
        "PUPIL_R", "LENS_R", "LENS_EQ_Z", "LENS_FRONT_H", "LENS_BACK_H", "LENS_FRONT_Z", "LENS_BACK_Z",
        "ORA_THETA", "Z_ORA", "CILIARY_PROCESSES", "PROCESS_HEIGHT", "NERVE_R")}
    consts["PLICATA_Z0"], consts["PLICATA_Z1"] = (float(v) for v in em.PLICATA_Z)
    consts["DEFAULT_VIEWPOINT"] = float(proj.DEFAULT_VIEWPOINT)
    consts["DEFAULT_RADIAL_C"] = float(proj.DEFAULT_RADIAL_C)
    consts["DISC_FOVEA_DEG"] = float(placement.DISC_FOVEA_DEG)
    consts["DISC_TILT_DEG"] = float(placement.DISC_TILT_DEG)
    consts["EYE_RADIUS_MM"] = float(placement.EYE_RADIUS_MM)
    consts["FRONT_CLEAR_CUT"] = float(e3.FRONT_CLEAR_CUT)

    # inner wall (inner_wall_mesh): the retina band and the ciliary band — and the coarser one drawn while
    # the eye moves on a slow computer (inner_wall_mesh(28, 30, 216, 96))
    def wall(n_post, n_ant, seg_post, seg_ant):
        th = np.linspace(0.0, em.ORA_THETA, n_post + 1)
        za = np.linspace(em.Z_ORA, em.IRIS_BACK_Z, n_ant + 1)[1:]
        z = np.concatenate([-em.R_RET * np.cos(th), za])
        r = np.concatenate([em.R_RET * np.sin(th), em.wall_base_radius(za)])
        nr, nz = em._profile_normals(r, z)
        nr[: n_post + 1], nz[: n_post + 1] = -np.sin(th), np.cos(th)
        k = n_post + 1
        return {"post": _profile(em, r[:k], z[:k], (nr[:k], nz[:k])),
                "ant": _profile(em, r[k - 1:], z[k - 1:], (nr[k - 1:], nz[k - 1:])),
                "seg_post": seg_post, "seg_ant": seg_ant}
    iris = []
    for rr, zz in ((np.linspace(em.IRIS_ROOT_R, em.PUPIL_R, 24), np.full(24, em.IRIS_BACK_Z)),
                   (np.full(6, em.PUPIL_R), np.linspace(em.IRIS_BACK_Z, em.IRIS_Z, 6)),
                   (np.linspace(em.PUPIL_R, em.IRIS_ROOT_R, 48), np.full(48, em.IRIS_Z))):
        iris.append(_profile(em, rr, zz))
    t = np.linspace(0.0, 1.0, 12)
    angle = _profile(em, em.IRIS_ROOT_R + (em.LIMBUS_INNER_R - em.IRIS_ROOT_R) * t,
                     em.IRIS_Z + (em.LIMBUS_Z - em.IRIS_Z) * (t ** 0.8))
    lr, lz, lnr, lnz = em.lens_profile()
    zb = np.linspace(em.Z_ORA, em.IRIS_BACK_Z, 129)                 # wall_base_radius for the cut rims
    zon = em.zonule_lines()
    model = {
        "consts": consts,
        "wall": wall(64, 56, 180, 432), "wall_lo": wall(28, 30, 216, 96),
        "iris": iris, "angle": angle, "lens": _profile(em, lr, lz, (lnr, lnz)),
        "wall_base": {"z": [round(float(v), 7) for v in zb], "r": [round(float(v), 7) for v in em.wall_base_radius(zb)]},
        "zonules": _b64(zon.pos, np.float32),
        "muscles": _muscles(em.muscle_mesh("OD")),
        "units": dict(e3._UNITS),
        "dist0": float(e3.EyeView.DIST0), "fov0": float(e3.EyeView.FOV0),
    }
    # the shaders deflated: {program: {vs, fs}} as JSON (a sixth of the text)
    text = json.dumps(shaders(), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return {"version": 2, "shaders_z": _z(text.encode("utf-8")), "model": model, "textures": dict(TEXTURES),
            "texture_version": int(em.TEXTURE_VERSION),
            "projections": list(proj.PROJECTIONS), "projection_labels": dict(proj.PROJECTION_LABELS)}


def data_text() -> str:
    """:func:`data` as the file holds it."""
    return json.dumps(data(), ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"


def texture_files() -> dict[str, bytes]:
    """The model's textures as the page loads them: file name → bytes (``eye_model.load_textures``)."""
    from ..ui import eye_model as em

    tex = em.load_textures(None)

    def save(img: Image.Image, fmt: str, **kw) -> bytes:
        buf = io.BytesIO()
        img.save(buf, fmt, **kw)
        return buf.getvalue()
    iris = np.asarray(tex["iris"])
    return {TEXTURES["iris"]: save(Image.fromarray(np.ascontiguousarray(iris[..., :3])), "JPEG", quality=90),
            # (the alpha is the iris' translucency, soft all over: a JPEG is within a few levels of it)
            TEXTURES["iris_a"]: save(Image.fromarray(np.ascontiguousarray(iris[..., 3]), "L"), "JPEG", quality=90),
            TEXTURES["scl_a"]: save(Image.fromarray(tex["sclera_a"]), "JPEG", quality=86),
            TEXTURES["scl_p"]: save(Image.fromarray(tex["sclera_p"]), "JPEG", quality=86),
            TEXTURES["peri"]: save(Image.fromarray(tex["periphery"]), "JPEG", quality=86)}


def build_data(out_dir: Path = WEB_DIR, textures: bool = True) -> list[Path]:
    """Write ``t_eye3d_data.json`` (and the textures) into ``out_dir`` (the page's folder)."""
    out_dir = Path(out_dir)
    paths = [out_dir / DATA_FILE]
    paths[0].write_text(data_text(), encoding="utf-8")
    if textures:
        for name, blob in texture_files().items():
            (out_dir / name).write_bytes(blob)
            paths.append(out_dir / name)
    return paths


if __name__ == "__main__":      # python -m fundusview.webtools.eye3d  (after a change to the 3D eye)
    for p in build_data():
        print(f"{p} ({p.stat().st_size / 1e3:.0f} kB)")
