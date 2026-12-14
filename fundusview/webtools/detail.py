"""Detail's 유두 3D on the web page (0.13.68 · 0.13.70, ``web/t_disc3d.js``): the 시신경 유두 pane turned as a
surface, its C/D lines found on it and set by hand — the work ``disc_detail`` does for the viewer's
``ui/disc3d_pane.py``, so the shape, the lines and the numbers are the same in the program and in a browser.

The page asks :func:`disc` (the square turned, the lines, why not), then the surface (:func:`disc_heights`)
and the photo cut round its disc as it shows it (:func:`disc_tex`: its processing steps and filter — the
tones the page sets itself); the lines set by hand are kept with the photo (:func:`disc_cd`,
``meta_json["cd"]`` in the photo's own pixels, as the viewer keeps them).
"""
from __future__ import annotations

import numpy as np

from . import Reply, action
from .. import disc3d, disc_detail, discpair, photos, webapi
from .. import glaucoma as G
from .glaucoma import _cached, _disc_source, _heights_reply, _jpeg

AREA = "detail"
TEX_JPEG = 92


def _ops(req) -> tuple:
    v = req.get("ops")
    items = v if isinstance(v, list) else str(v or "").split(",")
    return tuple(str(o) for o in items if str(o))


def _square(req, row):
    """``(field, disc)``: the square of the photo turned (``disc_detail.field_of``) — None: no disc marked."""
    if row["disc_x"] is None:
        return None
    size = (int(row["width"] or 0), int(row["height"] or 0))
    if not (size[0] > 0 and size[1] > 0):
        rgb = req.pixels(row)
        size = (int(rgb.shape[1]), int(rgb.shape[0]))
    disc, geo, *_ = _disc_source(row, size, lambda: req.pixels(row))
    return disc_detail.field_of(disc, discpair.disc_diameter_px(geo, disc, size)), (float(disc[0]), float(disc[1]))


def _method(req) -> str:
    m = req.settings.disc3d_method
    return m if m in disc3d.METHODS else "hybrid"


def _file(row) -> tuple:
    path = webapi.image_path(row)
    if path is None:
        raise LookupError("file")
    return webapi.WebService._file_key(path)


def _shape(req, row, fld, disc, method):
    """The surface and the lines found on it, from the photo as taken (Disc3DView._prepare) — kept."""
    key = ("detail_disc", row["id"], _file(row), round(disc[0], 1), round(disc[1], 1), round(fld[2], 1), method)

    def make():
        src = disc_detail.cut(req.pixels(row), disc[0], disc[1], fld[2])
        return disc_detail.shape(src, method)
    return _cached(key, make)


def _pts(a) -> list:
    return np.round(np.asarray(a, np.float64), 2).tolist()


@action(AREA, "disc")
def disc(req):
    """유두 3D of photo ``id``: ``{"field": [x, y, side]`` (the square of the photo turned — the frame on the big
    photo), ``"auto"`` (the lines as found: ``disc`` · ``cup`` points in the texture's pixels, ``found``) or None,
    ``"marks"`` (the photo's own lines, set by hand, in the texture's pixels) or None, the surface's size
    ``"m"``, and what the page turns it with — or ``{"field": None, "note": why}`` (no disc marked)."""
    row = req.row("id")
    with req.work():
        sq = _square(req, row)
        if sq is None:
            return {"field": None, "note": disc_detail.NO_DISC}
        fld, at = sq
        method = _method(req)
        H, auto = _shape(req, row, fld, at, method)
    marks = photos.meta_of(row).get("cd")
    mine = disc_detail.from_photo(marks if isinstance(marks, dict) else None, fld)
    return {"field": [round(v, 2) for v in fld], "disc": [round(v, 2) for v in at], "method": method,
            "m": int(H.shape[0]), "tex_px": disc_detail.TEX_PX, "depth": disc_detail.depth_px(),
            "view_dist": disc3d.VIEW_DIST,
            "auto": None if auto is None else {"disc": _pts(auto["disc"]), "cup": _pts(auto["cup"]),
                                               "found": {k: bool(v) for k, v in auto["found"].items()}},
            "marks": None if mine is None else {w: _pts(mine[w]) for w in ("disc", "cup")}}


@action(AREA, "disc_heights")
def disc_heights(req):
    """The surface 유두 3D turns: float32 heights (-1…1), m × m (m in X-Size)."""
    row = req.row("id")
    with req.work():
        sq = _square(req, row)
        if sq is None:
            raise LookupError("disc")
        H, _auto = _shape(req, row, sq[0], sq[1], _method(req))
        return _heights_reply(H)


@action(AREA, "disc_tex")
def disc_tex(req):
    """The photo cut round its disc (the square :func:`disc` names), ``disc_detail.TEX_PX`` square — as the page
    shows it: its processing steps ``ops`` and filter ``ch`` (the tones the page sets on it itself)."""
    row = req.row("id")
    ch, ops = req.str("ch", "rgb"), _ops(req)
    with req.work():
        sq = _square(req, row)
        if sq is None:
            raise LookupError("disc")
        (x0, y0, side), _at = sq
        key = ("detail_tex", row["id"], _file(row), round(x0, 1), round(y0, 1), round(side, 1),
               req.web.shown_key(row, ch, ops))
        tex = _cached(key, lambda: disc_detail.cut(req.web.shown(row, ch, ops), x0 + side / 2.0, y0 + side / 2.0, side))
        return Reply(_jpeg(tex, TEX_JPEG), "image/jpeg")


def _ring(v, what: str) -> np.ndarray:
    try:
        a = np.asarray(v, np.float64).reshape(G.RING, 2)
    except (TypeError, ValueError):
        raise ValueError(what) from None
    if not np.all(np.isfinite(a)):
        raise ValueError(what)
    return np.clip(a, -disc_detail.TEX_PX, 2 * disc_detail.TEX_PX)


@action(AREA, "disc_cd", method="POST", write=True)
def disc_cd(req):
    """POST {id, disc, cup}: 유두 3D's C/D lines set by hand (``G.RING`` points each, the texture's pixels) kept
    with the photo (``meta_json["cd"]``, the photo's pixels — main_window._store_disc_cd); {id, auto: true}
    ([↺ 자동]): taken away, the lines as found again."""
    row = req.row("id")
    sq = _square(req, row)
    if sq is None:
        raise LookupError("disc")
    fresh = req.db.get_image(row["id"])
    meta = photos.meta_of(fresh)
    if req.bool("auto"):
        if "cd" not in meta:
            return {"ok": True, "hand": False}
        del meta["cd"]
        req.db.update_image(row["id"], meta_json=meta)
        return {"ok": True, "hand": False}
    lines = {w: _ring(req.get(w), w) for w in ("disc", "cup")}
    meta["cd"] = disc_detail.to_photo(lines, sq[0])
    req.db.update_image(row["id"], meta_json=meta)
    return {"ok": True, "hand": True}

