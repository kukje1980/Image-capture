"""망막 높낮이: the shape of the retinal surface under a fundus photo, for the 3D eye.

A photo shows the retina's colour, not its shape. This gives the shape a viewer expects:

* the vessels stand up from the surface: thin dark lines, found as a black top-hat of the green
  channel (a closing fills them in; what it filled is the vessel). 0.13.93: measured against the
  brightness round them and against the photo's own grain, and only what runs on as a line — the grain
  and small dark specks no longer roughen the retina;
* the optic disc has its cup: the shape the disc's own 3D estimates from the photo
  (:func:`disc_shape`, 0.13.93 — a wide cup is wide here too), or, where the photo shows the disc too
  small for that, a bowl in its middle and a slightly raised rim around it;
* the fovea is a pit with a slightly thicker rim around it.

Heights run from -1 (the cup's floor) to about +1, 0 on the sphere; the 3D eye scales them
(``EyeView.relief_amount``) and builds a fine mesh over the photographed field from them
(:func:`sheet_mesh`). 입체 조명 lights the photo by :func:`shading`: their slopes and hollows as one
texture. The web page (``web3d/app.js``) does the same in the same way.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from . import imaging
from . import projection as proj

ANALYSIS_SIDE = 512     # the longer side (pixels) the disc, the fovea and a detachment are looked for on (detach.py)
RELIEF_SIDE = 768       # … and the height map's: a wide field's vessels are thinner than a pixel at 512
VESSEL_H = 0.5          # a vessel's top
VESSEL_NOISE = 2.5      # a vessel is darker than its surround by this many times the photo's own grain …
VESSEL_MIN = 0.04       # … and the strongest ones by at least this share of the brightness there
VESSEL_RUN_DEG = 2.0    # a dark place shorter than this is a speck, not a vessel
CUP_H = -1.0            # the cup's floor
CUP_FRAC = 0.45         # cup radius / disc radius
DISC_R_DEG = 3.8        # disc radius as an angle at the eye's centre (as imaging.detect_disc expects it)
DISC_RIM_H = 0.22       # the neuroretinal rim, raised a little
DISC_MIN_PX = 40        # the disc across fewer photo pixels than this: no shape is read off it
PIT_H = -0.42           # the foveal pit's floor
PIT_R_DEG = 3.7         # foveal pit radius (≈ 0.75 mm)
PIT_RIM_H = 0.10        # the thicker retina around the pit
SHEET_N = 256           # the relief sheet: vertices across the image circle
LIT = 14                # a pixel darker than this (its brightest channel) is no retina: the camera's black frame
SLOPE_K = 0.55          # shading: a rise of 1 per degree is this steep (then x / √(1 + x²))
HOLLOW_DEG = 1.1        # shading: a hollow is lower than the mean height this far round it
HOLLOW_K = 1.6          # … by this much for the darkest


def _rank_filter(a: np.ndarray, r: int, fn) -> np.ndarray:
    """A square max (``np.maximum``) or min (``np.minimum``) filter of half-size ``r``, edges repeated."""
    out = a
    for axis in (0, 1):
        pad = [(r, r) if ax == axis else (0, 0) for ax in (0, 1)]
        p = np.pad(out, pad, mode="edge")
        n = out.shape[axis]
        acc = None
        for k in range(2 * r + 1):
            sl = [slice(None), slice(None)]
            sl[axis] = slice(k, k + n)
            v = p[tuple(sl)]
            acc = v.copy() if acc is None else fn(acc, v, out=acc)
        out = acc
    return out


def _small(rgb: np.ndarray, max_side: int) -> tuple[np.ndarray, float]:
    """Every ``step``-th pixel of the photo, each the mean of its surround (thin vessels stay whole)."""
    step = max(1, int(math.ceil(max(rgb.shape[:2]) / max_side)))
    if step == 1:
        return rgb[..., :3], 1.0
    k = step | 1
    return cv2.blur(np.ascontiguousarray(rgb[..., :3]), (k, k), borderType=cv2.BORDER_REPLICATE)[::step, ::step], float(step)


def _morph(a: np.ndarray, r: int, op) -> np.ndarray:
    """:func:`_rank_filter` of whole numbers of pixels in C (a square of half-size ``r``, edges repeated)."""
    return op(a, np.ones((2 * r + 1, 2 * r + 1), np.uint8), borderType=cv2.BORDER_REPLICATE)


def vessels(rgb: np.ndarray, circle, tmax_deg: float) -> tuple[np.ndarray, float]:
    """Vessel strength 0…1 on the analysis grid (every ``step``-th pixel) and that step. 0 where the photo
    shows no retina and at its edge (a photo cut off by its frame ends flat, not in a ridge)."""
    small, step = _small(rgb, RELIEF_SIDE)
    cx, cy, R = (float(v) / step for v in circle)
    ppd = R / max(tmax_deg, 1.0)                         # pixels per degree, near the centre
    r = int(np.clip(round(ppd * 0.6), 2, 14))            # half the widest vessel (≈ 0.6°) and a bit
    h, w = small.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    field = (((xx - cx) ** 2 + (yy - cy) ** 2 <= (0.985 * R) ** 2) & (small.max(axis=2) > LIT)).astype(np.float32)
    field = _morph(_morph(field, r, cv2.dilate), r, cv2.erode)      # (a dark vessel is not the frame)
    field[:2], field[-2:], field[:, :2], field[:, -2:] = 0.0, 0.0, 0.0, 0.0
    field = _morph(field, r, cv2.erode)
    inside = field > 0.5
    if inside.sum() < 50:
        return np.zeros((h, w), np.float32), step
    g = cv2.GaussianBlur(small[..., 1].astype(np.float32), (0, 0), max(0.6, 0.12 * r))
    closed = _morph(_morph(g, r, cv2.dilate), r, cv2.erode)
    th = (closed - g) / np.maximum(closed, 20.0)         # as a share of the brightness there: the dim edge too
    mid = float(np.median(th[inside]))
    grain = 1.4826 * float(np.median(np.abs(th[inside] - mid)))
    lo = mid + VESSEL_NOISE * grain
    hi = max(float(np.percentile(th[inside], 99.0)), lo + VESSEL_MIN)
    v = np.clip((th - lo) / (hi - lo), 0.0, 1.0) * inside
    # what runs on as a line: a patch reaching less than VESSEL_RUN_DEG is grain or a speck
    n, labels, stats, _ = cv2.connectedComponentsWithStats((v > 0.08).astype(np.uint8), connectivity=8)
    reach = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    keep = reach >= max(VESSEL_RUN_DEG * ppd, 3.0 * r)
    keep[0] = False
    v = np.sqrt(v * keep[labels])                        # (a fine vessel is lower than a wide one, not gone)
    v = cv2.GaussianBlur(v.astype(np.float32), (0, 0), max(0.7, r * 0.33))
    return np.clip(v * cv2.GaussianBlur(field, (0, 0), max(0.7, r * 0.4)), 0.0, 1.0).astype(np.float32), step


def _bowl(x: np.ndarray) -> np.ndarray:
    """1 at the centre, 0 from x = 1 on, smooth (a raised cosine)."""
    return 0.5 * (1.0 + np.cos(np.pi * np.clip(x, 0.0, 1.0)))


def disc_shape(rgb: np.ndarray, circle, tmax_deg: float, disc) -> tuple | None:
    """The optic disc's own shape as the disc's 3D estimates it from the photo (``disc3d.height_hybrid``):
    ``(heights -1…1, (x, y, side) of the photo)`` — None where the photo shows it too small to read."""
    from . import disc3d, disc_detail

    across = 2.0 * DISC_R_DEG * float(circle[2]) / max(tmax_deg, 1.0)
    if disc is None or across < DISC_MIN_PX:
        return None
    x, y, side = disc_detail.field_of((disc[0], disc[1]), across)
    crop = disc_detail.cut(rgb, disc[0], disc[1], side)
    return disc3d.height_one_photo(crop, 1.0 / disc_detail.FIELD, "hybrid"), (x, y, side)


def height_map(vessel: np.ndarray, step: float, circle, tmax_deg: float,
               disc=None, fovea=None, shape=None) -> np.ndarray:
    """Heights (-1…1) on the analysis grid: the vessels, the disc (its own ``shape``, :func:`disc_shape`, or
    a cup and rim), the foveal pit."""
    h, w = vessel.shape
    cx, cy, R = (float(v) / step for v in circle)
    ppd = R / max(tmax_deg, 1.0)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    H = VESSEL_H * vessel
    if shape is not None:
        S, (x, y, side) = shape
        k = side / S.shape[0] / step                     # the shape's pixels on the grid
        M = np.float64([[k, 0.0, x / step + 0.5 * k - 0.5 / step], [0.0, k, y / step + 0.5 * k - 0.5 / step]])
        S = cv2.GaussianBlur(S, (0, 0), 0.4 / k) if k < 0.8 else S
        H = H + cv2.warpAffine(S, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=0.0)
    elif disc is not None:
        rd = DISC_R_DEG * ppd
        dist = np.hypot(xx - disc[0] / step, yy - disc[1] / step)
        H = H + CUP_H * _bowl(dist / (CUP_FRAC * rd)) + DISC_RIM_H * np.exp(-((dist - 0.9 * rd) / (0.28 * rd)) ** 2)
    if fovea is not None:
        rp = PIT_R_DEG * ppd
        dist = np.hypot(xx - fovea[0] / step, yy - fovea[1] / step)
        H = H + PIT_H * _bowl(dist / rp) + PIT_RIM_H * np.exp(-((dist - 1.35 * rp) / (0.45 * rp)) ** 2)
    t = np.clip((np.hypot(xx - cx, yy - cy) / max(R, 1.0) - 0.88) / 0.12, 0.0, 1.0)
    taper = 1.0 - t * t * (3.0 - 2.0 * t)              # flat again at the edge of the image circle
    return np.clip(H * taper, -1.0, 1.0).astype(np.float32)


def shading(H: np.ndarray, ppd: float) -> np.ndarray:
    """What 입체 조명 reads of the heights, as an RGBA8 texture on their grid (``ppd``: its pixels per degree):
    R, G — the slope to the photo's right and to its top (128: level); B — how far the place lies under
    (< 128: a hollow, darker) or over its surround. Worked out once here: the shader reads one pixel of it
    where it read eight, and the light is as strong on a photo of any size."""
    ppd = max(float(ppd), 1e-3)
    h = np.pad(H, 1, mode="edge")
    gx = 0.5 * (h[1:-1, 2:] - h[1:-1, :-2]) * ppd * SLOPE_K
    gy = 0.5 * (h[:-2, 1:-1] - h[2:, 1:-1]) * ppd * SLOPE_K
    n = 127.0 / np.sqrt(1.0 + gx * gx + gy * gy)
    over = np.clip((H - cv2.GaussianBlur(H, (0, 0), max(0.7, HOLLOW_DEG * ppd))) * HOLLOW_K, -1.0, 1.0)
    out = np.full(H.shape + (4,), 255, np.uint8)
    out[..., 0] = np.round(128.0 + gx * n)
    out[..., 1] = np.round(128.0 + gy * n)
    out[..., 2] = np.round(128.0 + 127.0 * over)
    return out


def _sample(H: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Bilinear heights at grid coordinates (x, y), 0 outside."""
    return cv2.remap(np.ascontiguousarray(H, np.float32), x.astype(np.float32), y.astype(np.float32),
                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0.0).astype(np.float64)


@dataclass
class Lift:
    """망막박리 (detach.py): the sheet lifted off its bed — ``height`` 0…1 on a grid of every ``step``-th
    pixel, ``k`` the height of 1 in model units, open within ``tear_r`` pixels of each of ``tears``
    (photo pixels); ``soft``: its normals turned this far back to the sphere's (its slopes are steep:
    lit more gently than the fine relief, or its far side goes black)."""
    height: np.ndarray
    step: float
    k: float
    tears: tuple = ()
    tear_r: float = 0.0
    soft: float = 0.62


def sheet_mesh(H: np.ndarray, step: float, circle, camera, place: np.ndarray, amount: float, radius: float,
               n: int = SHEET_N):
    """The relief sheet: a fine mesh over the photographed field, raised by the heights.

    ``camera`` is the photo's :class:`placement.Camera` (its field, projection and roll), ``place``
    the 3×3 matrix from the photo's frame to the eye (``Placement.matrix``), ``amount`` the height
    of +1 in model units, ``radius`` the retina's. Returns (positions, normals, triangle indices);
    normals point into the eye, as the inner wall's do.
    """
    return sheet_meshes(H, step, circle, camera, place, amount, radius, n)[0]


def _tris(quad: np.ndarray) -> np.ndarray:
    n = quad.shape[0] + 1
    i0 = (np.arange(n - 1)[:, None] * n + np.arange(n - 1)[None, :])[quad]
    return np.stack([i0, i0 + n, i0 + 1, i0 + 1, i0 + n, i0 + n + 1], axis=1).ravel().astype(np.uint32)


def _quads(v: np.ndarray, how) -> np.ndarray:
    return how(how(v[:-1, :-1], v[1:, :-1]), how(v[:-1, 1:], v[1:, 1:]))


@lru_cache(maxsize=4)
def _sheet_base(tmax: float, projection: str, viewpoint: float, radial_c: float, roll_deg: float,
                place: bytes, n: int) -> tuple:
    """What a sheet has whatever its heights: (a, b — where each vertex is on the image circle —, the
    vertices on it, their directions in the eye (n, n, 3), the whole quads and their triangles). Kept: 높이
    and 박리 진행 change the heights only (0.13.93)."""
    s = np.linspace(-1.03, 1.03, n)
    a, b = np.meshgrid(s, s)                            # a: to the photo's right, b: up
    rr = np.hypot(a, b)
    keep = rr <= 1.03
    th = tmax * rr                                      # (beyond the field: on, evenly)
    lut_r = np.linspace(0.0, 1.0, 257)
    lut_t = np.array([proj.theta_of_rho(float(x), tmax, projection, viewpoint, c=radial_c) for x in lut_r])
    th = np.where(rr <= 1.0, np.interp(rr, lut_r, lut_t), th)
    phi = np.arctan2(b, a) - math.radians(roll_deg)
    q = np.stack([np.sin(th) * np.cos(phi), np.sin(th) * np.sin(phi), -np.cos(th)], axis=-1)
    d = q @ np.frombuffer(place, np.float64).reshape(3, 3).T             # the photo's frame → the eye
    whole = _quads(keep, np.logical_and)
    out = (a, b, keep, d, whole, _tris(whole))
    for v in out:
        v.setflags(write=False)
    return out


def _unit_rows(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.sqrt(np.einsum("...i,...i", v, v)), 1e-12)[..., None]


def sheet_meshes(H: np.ndarray | None, step: float, circle, camera, place: np.ndarray, amount: float, radius: float,
                 n: int = SHEET_N, lift: Lift | None = None):
    """:func:`sheet_mesh` and, with a ``lift`` (a detachment), the bed the retina came off: the sheet
    stands off the wall by the lift and is open at the tears; the bed lies a little behind where the
    retina lay, under the lifted part and the tears. Returns (sheet, bed), each (positions, normals,
    triangle indices); bed is None without a lifted part. ``H`` None (or ``amount`` 0): no relief."""
    cx, cy, R = (float(v) for v in circle)
    a, b, keep, d, whole, tris = _sheet_base(float(camera.tmax), camera.projection, float(camera.viewpoint),
                                             float(camera.radial_c), float(camera.roll_deg),
                                             np.asarray(place, np.float64).tobytes(), int(n))
    px = cx + a * R                                     # pixels, then the height grid
    py = cy - b * R
    r = np.full((n, n), float(radius))
    if H is not None and amount != 0.0:
        gap = 2.06 * R / (n - 1) / step                 # the grid's pixels between two vertices: finer ridges
        G = cv2.GaussianBlur(H, (0, 0), 0.45 * gap) if gap > 1.2 else H       # would come out as beads
        r -= amount * np.where(keep, _sample(G, px / step, py / step), 0.0)
    up = hole = None
    if lift is not None:
        up = np.where(keep, lift.k * _sample(lift.height, px / lift.step, py / lift.step), 0.0)
        r -= up
        hole = np.zeros((n, n), bool)
        for tx, ty in lift.tears:
            hole |= np.hypot(px - tx, py - ty) < lift.tear_r
        hole &= keep
    P = d * r[..., None]
    du = np.empty_like(P)
    dv = np.empty_like(P)
    du[:, 1:-1] = P[:, 2:] - P[:, :-2]
    du[:, 0], du[:, -1] = P[:, 1] - P[:, 0], P[:, -1] - P[:, -2]
    dv[1:-1] = P[2:] - P[:-2]
    dv[0], dv[-1] = P[1] - P[0], P[-1] - P[-2]
    nrm = _unit_rows(np.cross(du, dv))
    nrm *= np.where(np.einsum("...i,...i", nrm, d) > 0.0, -1.0, 1.0)[..., None]     # into the eye
    if lift is not None:
        t = np.clip(up / 0.02, 0.0, 1.0)
        soft = (lift.soft * t * t * (3.0 - 2.0 * t))[..., None]
        nrm = _unit_rows(nrm * (1.0 - soft) - d * soft)
    open_ = _quads(hole, np.logical_or) if hole is not None and hole.any() else None
    flat = lambda v: v.reshape(-1, 3).astype(np.float32)                    # noqa: E731
    sheet = (flat(P), flat(nrm), tris if open_ is None else _tris(whole & ~open_))
    bed = None
    if lift is not None:
        under = _quads(up > 0.004, np.logical_or)
        under = whole & (under if open_ is None else under | open_)
        if under.any():
            bed = (flat(d * (radius + 0.002)), flat(-d), _tris(under))
    return sheet, bed
