"""유두 3D (3D 입체): the optic disc as a surface that can be turned — ``ui/glaucoma_dialog.py``.

A photo gives the disc's colour, the surface needs its shape. Two ways to a shape:

* one photo (:func:`height_from_photo`) — an **estimate from brightness**: the cup is the pale
  part of the disc, so the paler the deeper; the rim stands a little above the retina and the
  vessels a little above the surface. A picture of the shape a viewer expects, not a measurement;
* two photos of the same disc from slightly different positions (:func:`height_from_stereo`) —
  the **parallax** between them (``glaucoma.disparity``): what moves more is deeper. Relative
  depth, not a length.

:func:`render` then draws the photo on that surface seen from any direction — an exact view of
the height field (nearer parts hide farther ones), computed without OpenGL. It is the photo that is
seen: its own colours and its own light (:func:`shade` adds only what turning it changes), at the
depth a real cup has — the front view is the photo as it was taken.

Heights run from -1 (deepest) to about +1, 0 = the retina around the disc; x right, y down.

The **nerve behind the disc** (시신경 다발) is a picture to explain with, not a finding: strands run over
the retina into the disc, across the rim and out behind as one bundle (:func:`fibre_paths`). Where
the photo shows the stripes of the nerve fibre layer their direction is read off it
(:func:`fibre_field`) and the strands follow it; elsewhere they follow the usual course.
"""
from __future__ import annotations

import hashlib
import math

import cv2
import numpy as np

from . import cuplearn
from . import glaucoma as G

TEX_PX = 640             # side of the disc-centred texture (and of the picture drawn from it)
DEPTH_DD = 0.4           # depth of height -1 at 100 %: 0.4 disc diameters — about a deep cup's (0.7 mm)
RIM_H = 0.16             # the neuroretinal rim / peripapillary retina, raised a little
VESSEL_H = 0.07          # a vessel's top: about half its width above the surface it lies on
CUP_GAMMA = 2.2          # one photo: depth against pallor (1 = the whole pale disc is the hollow)
SOLVE_PX = 320           # render: side of the grid the visible surface is solved on
MIN_PARALLAX_PX = 1.0    # stereo: less parallax than this (at the analysis width) is no depth
SHADE = 0.8              # shade: how much a slope's turn to or from the viewer lightens / darkens it
SHADE_RANGE = (0.75, 1.14)       # … and never more than this (the photo keeps its own colours)
MIN_VIEW_Z = 0.5         # shade: the viewer is never lower over the photo's plane than this
VIEW_DIST = 3.0          # the 3D tab's camera: this many sides of the picture away (a slight perspective)


def _smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _radius(n: int, disc_frac: float) -> np.ndarray:
    """Distance from the centre of an ``n``² picture in disc radii."""
    c = (n - 1) / 2.0
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    return np.hypot(xx - c, yy - c) / max(disc_frac * n / 2.0, 1.0)


def _edge_taper(n: int) -> np.ndarray:
    """1 inside, 0 at the border of the picture (the sheet lies flat where it ends)."""
    t = np.minimum(np.arange(n), np.arange(n)[::-1]).astype(np.float32) / max(n * 0.06, 1.0)
    w = _smoothstep(t)
    return np.minimum(w[:, None], w[None, :])


def _pallor(crop: np.ndarray, disc_frac: float, n: int) -> dict:
    """What a one-photo shape stands on: the picture at ``n``², the disc radius ``rd`` (px), the
    distance from the disc's centre in disc radii ``r`` and that centre ``(x, y)`` (px) — the
    middle of the pale patch, when the disc sits a little off the picture's centre — and the
    pallor ``cup`` (0…1, the palest part 1), or a shallow stand-in when ``seen`` is False.

    The cup: brightness of green + blue (vessels closed out, smoothed) between the level of the
    rim and the brightest part of the disc.
    """
    small = cv2.resize(crop, (n, n), interpolation=cv2.INTER_AREA).astype(np.float32)
    rd = max(disc_frac * n / 2.0, 2.0)                         # disc radius (px)
    pale = 0.6 * small[..., 1] + 0.4 * small[..., 2]
    k = 2 * max(1, int(round(rd * 0.16))) + 1                   # wider than a vessel
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    closed = cv2.morphologyEx(pale, cv2.MORPH_CLOSE, kernel)
    smooth = cv2.GaussianBlur(closed, (0, 0), rd * 0.10)
    r = _radius(n, disc_frac)
    centre = ((n - 1) / 2.0, (n - 1) / 2.0)
    # the disc may sit a little off the picture's centre: measure from the pale patch itself
    w = np.clip(smooth - float(np.median(smooth)), 0.0, None) ** 2 * (r < 1.5)
    if float(w.sum()) > 0.0:
        yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
        mx, my = float((w * xx).sum() / w.sum()), float((w * yy).sum() / w.sum())
        if math.hypot(mx - (n - 1) / 2.0, my - (n - 1) / 2.0) < 1.3 * rd:
            r = np.hypot(xx - mx, yy - my) / rd
            centre = (mx, my)
    ring = (r > 0.85) & (r < 1.3)
    inside = r < 0.75
    lo = float(np.median(smooth[ring])) if ring.any() else float(smooth.mean())
    hi = float(np.percentile(smooth[inside], 99.0)) if inside.any() else lo
    seen = hi - lo > 6.0
    if seen:                                                    # a pale cup stands out from the rim
        # the whole disc is paler than the retina, the cup paler still: deep only towards the palest
        # part, so that the rim slopes in and the cup is not the disc cut out
        cup = np.clip((smooth - lo) / (hi - lo), 0.0, 1.0) ** CUP_GAMMA
    else:                                                       # no cup to see: a shallow bowl
        cup = 0.35 * _smoothstep(1.0 - r / 0.45)
    return {"small": small, "rd": rd, "r": r, "centre": centre, "cup": cup, "seen": seen, "n": n}


def _pallor_depth(p: dict) -> np.ndarray:
    """The pallor as a hollow (0…1 down, 1 at the deepest where a cup was seen): only inside the
    disc, with walls that slope rather than a cliff."""
    cup, r, rd = p["cup"], p["r"], p["rd"]
    window = 1.0 - _smoothstep((r - 0.9) / 0.25)                # only inside the disc
    bowl = cv2.GaussianBlur(cup * window, (0, 0), rd * 0.09)    # walls that slope, not a cliff
    return bowl / max(float(bowl.max()), 0.5) * float((cup * window).max())


def _finish(H: np.ndarray, p: dict) -> np.ndarray:
    """The vessels on top of the surface ``H``, smoothed, flat at the picture's border."""
    n, rd = p["n"], p["rd"]
    g = p["small"][..., 1]
    vk = 2 * max(1, int(round(rd * 0.09))) + 1
    hat = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (vk, vk)))
    top = float(np.percentile(hat, 99.5))
    if top > 4.0:                                               # (below a sixth of the darkest: grain, not vessels)
        # as high all along a vessel, whatever its darkness from place to place: a rounded ridge, not beads
        H = H + VESSEL_H * cv2.GaussianBlur(_smoothstep((hat / top - 0.15) / 0.30), (0, 0), 1.4)
    H = cv2.GaussianBlur(H, (0, 0), max(0.8, rd * 0.035))
    return np.clip(H * _edge_taper(n), -1.0, 1.0).astype(np.float32)


def height_from_photo(crop: np.ndarray, disc_frac: float, n: int = 256, info: dict | None = None) -> np.ndarray:
    """Estimated heights (``n``², -1…1) of a square picture centred on the optic disc, whose
    disc is ``disc_frac`` of the picture's side across — from its brightness (밝기): the paler,
    the deeper. ``info`` (a dict) is told ``"cup"``: whether a pale cup was seen (False: the
    hollow is only a stand-in, nothing to measure).

    The cup: the pallor (``_pallor``). Around it the rim, and the vessels on top.
    """
    p = _pallor(crop, disc_frac, n)
    if info is not None:
        info["cup"] = p["seen"]
    H = -_pallor_depth(p) + RIM_H * np.exp(-((p["r"] - 1.0) / 0.3) ** 2)
    return _finish(H, p)


# -- one photo: the cup's margin where the vessels bend (혈관 꺾임) ---------------------------------
# A vessel on the disc lies on the tissue. Where the rim falls away into the cup it goes down the
# wall too, and seen from the front that stretch is foreshortened: the vessel seems to turn (or
# to step aside, "bayoneting") at the cup's margin. Those turns mark the margin whatever the colour
# — in glaucoma the hollow is often wider than the pale part. They say where the wall is, not how
# deep the floor lies.
METHODS = ("pallor", "vessels", "hybrid")    # one photo: 밝기 · 혈관 꺾임 · 하이브리드
BEND_DISC_PX = 170       # the disc's diameter (px) the vessels are traced at
BEND_TURN = 30.0         # a vessel turning more than this (degrees) over a short stretch is a bend
BEND_R = (0.25, 0.92)    # bends counted between these radii (disc radii): not the trunk, not the arcades
BEND_MIN_WEIGHT = 1.2    # fewer bends than this (weighted): no margin from the vessels
WALL = 0.20              # the cup's wall: this wide (disc radii), centred on the margin
FLOOR = 0.60             # the hollow at its margin's foot (of the deepest), the rest by the floor's shape


def _odd(x: float) -> int:
    return 2 * max(1, int(round(x / 2.0))) + 1


# the eight neighbours P2…P9 (N, NE, E, SE, S, SW, W, NW) of a pixel as the bits of one number
_NEIGHBOURS = np.float32([[128, 1, 2], [64, 0, 4], [32, 16, 8]])
_BITS = (np.arange(256)[:, None] >> np.arange(8)) & 1             # P2 … P9 of each number
_CROSSINGS = ((_BITS == 0) & (np.roll(_BITS, -1, axis=1) == 1)).sum(1)   # 0 → 1 going round


def _neighbour_code(img: np.ndarray) -> np.ndarray:
    return cv2.filter2D(img.astype(np.float32), -1, _NEIGHBOURS, borderType=cv2.BORDER_CONSTANT).astype(np.int32)


def _thin(mask: np.ndarray) -> np.ndarray:
    """Zhang–Suen thinning of a boolean mask: lines one pixel wide along its middle."""
    b = _BITS.sum(1)
    p2, p4, p6, p8 = _BITS[:, 0], _BITS[:, 2], _BITS[:, 4], _BITS[:, 6]
    base = (b >= 2) & (b <= 6) & (_CROSSINGS == 1)
    lut = (base & (p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0),
           base & (p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0))
    img = mask.astype(np.uint8)
    while True:
        changed = False
        for step in lut:
            gone = (img > 0) & step[_neighbour_code(img)]
            if gone.any():
                img[gone] = 0
                changed = True
        if not changed:
            return img > 0


_STEPS4 = ((0, 1), (1, 0), (0, -1), (-1, 0))
_STEPS8 = _STEPS4 + ((1, 1), (1, -1), (-1, 1), (-1, -1))


def _trace(ys: np.ndarray, xs: np.ndarray) -> np.ndarray:
    """The pixels of one thin line in order along it (as (k, 2) x, y), from one end."""
    left = set(zip(ys.tolist(), xs.tolist()))
    def neighbours(p):
        return [(p[0] + dy, p[1] + dx) for dy, dx in _STEPS8 if (p[0] + dy, p[1] + dx) in left]
    start = next((p for p in left if len(neighbours(p)) == 1), next(iter(left)))
    path = [start]
    left.discard(start)
    while True:
        y, x = path[-1]
        nxt = next(((y + dy, x + dx) for dy, dx in _STEPS4 if (y + dy, x + dx) in left), None)
        if nxt is None:                                         # (a straight neighbour first: no corner skipped)
            nxt = next(((y + dy, x + dx) for dy, dx in _STEPS8 if (y + dy, x + dx) in left), None)
        if nxt is None:
            return np.float32([(x, y) for y, x in path])
        path.append(nxt)
        left.discard(nxt)


_BENDS_SEEN: dict = {}    # the last few ``find_bends`` (혈관 꺾임 and 하이브리드 ask for the same photo's)


def find_bends(crop: np.ndarray, disc_frac: float, centre: tuple[float, float] | None = None) -> dict:
    """``_find_bends``, remembered for the last few pictures."""
    key = (hashlib.blake2b(np.ascontiguousarray(crop).tobytes(), digest_size=16).digest(), crop.shape,
           round(float(disc_frac), 6), None if centre is None else (round(centre[0], 4), round(centre[1], 4)))
    if key not in _BENDS_SEEN:
        if len(_BENDS_SEEN) >= 8:
            _BENDS_SEEN.pop(next(iter(_BENDS_SEEN)))
        _BENDS_SEEN[key] = _find_bends(crop, disc_frac, centre)
    return _BENDS_SEEN[key]


def _find_bends(crop: np.ndarray, disc_frac: float, centre: tuple[float, float] | None = None) -> dict:
    """Where the vessels on the disc bend, in a square picture centred on the disc (``disc_frac``
    of its side across; the disc's ``centre`` as fractions of the side, the middle if None).

    Returns ``{"xy": (k, 2) as fractions of the side, "r": disc radii from the centre, "theta":
    radians (x right, y down), "turn": degrees, "weight", "vessels": how many vessels bend}``.
    One vessel can bend twice (down the wall, then onto the floor): its outermost bend — the top
    of the wall, the cup's margin — counts in full, the others a little.
    """
    m = int(np.clip(round(BEND_DISC_PX / max(disc_frac, 1e-3)), 128, 768))       # (a small disc: traced larger)
    img = cv2.resize(crop, (m, m), interpolation=cv2.INTER_AREA if m <= crop.shape[0] else cv2.INTER_CUBIC)
    rd = disc_frac * m / 2.0
    cx, cy = ((m - 1) / 2.0, (m - 1) / 2.0) if centre is None else (centre[0] * m, centre[1] * m)
    yy, xx = np.mgrid[0:m, 0:m].astype(np.float32)
    r = np.hypot(xx - cx, yy - cy) / max(rd, 1.0)
    k = _odd(0.26 * rd)                                         # wider than the widest vessel on the disc
    ball = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))

    def darker(ch: int) -> np.ndarray:
        """How much darker than around it (on the pale disc or not), in one colour."""
        g = img[..., ch].astype(np.float32)
        g = cv2.morphologyEx(g, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        g = cv2.GaussianBlur(g, (0, 0), 0.8)                    # (the light reflex along an artery, the grain)
        shut = cv2.morphologyEx(g, cv2.MORPH_CLOSE, ball)
        return (shut - g) / np.maximum(shut, 20.0)

    hat, red = darker(1), darker(0)
    # a vessel is dark in green but red in red; pigment (round the disc, in the rim) is dark in both
    roi = (r < 1.35) & (img.max(axis=2) > 20) & ~((red > 0.08) & (red > 0.5 * hat))
    empty = {"xy": np.zeros((0, 2), np.float32), "r": np.zeros(0), "theta": np.zeros(0), "turn": np.zeros(0),
             "weight": np.zeros(0), "vessels": 0}
    if roi.sum() < 50:
        return empty
    vals = hat[roi]
    level = max(0.05, float(np.percentile(vals, 82)), 0.22 * float(np.percentile(vals, 99.5)))
    # a faint stretch counts where it carries on from a clear one (a thin vessel on the pale cup)
    vessel = ((hat > 0.6 * level) & roi).astype(np.uint8)
    vessel = cv2.morphologyEx(vessel, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(vessel, connectivity=8)
    clear = np.zeros(count, bool)
    clear[np.unique(labels[(hat > level) & (vessel > 0)])] = True
    drop = (stats[:, cv2.CC_STAT_AREA] < max(12, 0.5 * rd)) | ~clear
    drop[0] = True
    vessel[drop[labels]] = 0
    if not vessel.any():
        return empty
    width = cv2.distanceTransform(vessel, cv2.DIST_L2, 3)       # half the vessel's width, inside it
    skel = _thin(vessel > 0)
    junction = skel & (_CROSSINGS[_neighbour_code(skel)] >= 3)  # three ways out: a branch or a crossing
    # a line bends where it meets another, whatever the depth: no bend counts near a branch
    off_junction = cv2.distanceTransform((~junction).astype(np.uint8), cv2.DIST_L2, 3)
    junction = cv2.dilate(junction.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    lines = (skel & ~junction).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(lines, connectivity=8)
    step = max(4, int(round(0.12 * rd)))                        # the stretch a turn is measured over
    order = np.argsort(labels.ravel(), kind="stable")
    starts = np.searchsorted(labels.ravel()[order], np.arange(count + 1))
    typical = float(np.median(width[skel])) if skel.any() else 1.0
    out = []
    vessels = 0
    shortest = max(2 * step + 3, int(round(0.45 * rd)))         # (a fleck of pigment, a stub: not a vessel)
    for i in range(1, count):
        if stats[i, cv2.CC_STAT_AREA] < shortest:
            continue
        idx = order[starts[i]:starts[i + 1]]
        path = _trace(idx // m, idx % m)
        if len(path) < shortest or float(hat[idx // m, idx % m].mean()) < level:
            continue                                            # (a faint wandering line: grain, not a vessel)
        pad = np.pad(path, ((3, 3), (0, 0)), mode="edge")
        kern = np.exp(-0.5 * (np.arange(-3, 4) / 1.3) ** 2)
        kern /= kern.sum()
        sm = np.stack([np.convolve(pad[:, j], kern, mode="valid") for j in (0, 1)], axis=1)
        v1 = sm[step:-step] - sm[:-2 * step]
        v2 = sm[2 * step:] - sm[step:-step]
        l1, l2 = np.hypot(*v1.T), np.hypot(*v2.T)
        cosang = (v1 * v2).sum(1) / np.maximum(l1 * l2, 1e-6)
        turn = np.degrees(np.arccos(np.clip(cosang, -1.0, 1.0)))
        turn[(l1 < 0.6 * step) | (l2 < 0.6 * step)] = 0.0
        found = []
        for j in range(len(turn)):
            lo, hi = max(0, j - step // 2), min(len(turn), j + step // 2 + 1)
            if turn[j] >= BEND_TURN and turn[j] == turn[lo:hi].max():
                x, y = sm[j + step]
                rr = math.hypot(x - cx, y - cy) / max(rd, 1.0)
                py, px = int(round(min(max(y, 0), m - 1))), int(round(min(max(x, 0), m - 1)))
                if BEND_R[0] <= rr <= BEND_R[1] and off_junction[py, px] >= 1.5 * step:
                    wv = float(width[py, px])
                    w = min(1.5, 0.3 + (turn[j] - BEND_TURN) / 30.0) * float(np.clip(math.sqrt(max(wv, 0.5) / max(typical, 0.5)), 0.5, 1.4))
                    found.append((x, y, rr, math.atan2(y - cy, x - cx), float(turn[j]), w))
        if found:
            vessels += 1
            outer = max(range(len(found)), key=lambda q: found[q][2])
            for q, f in enumerate(found):
                out.append((*f[:5], f[5] if q == outer else 0.35 * f[5]))
    if not out:
        return empty
    a = np.float64(out)
    return {"xy": (a[:, :2] / m).astype(np.float32), "r": a[:, 2], "theta": a[:, 3], "turn": a[:, 4],
            "weight": a[:, 5], "vessels": vessels}


def margin_from_bends(bends: dict, k: int = 360) -> tuple[np.ndarray, np.ndarray] | None:
    """The cup's margin through the bends: its radius (disc radii) at ``k`` angles round the disc
    (from +x towards +y), a smooth closed curve (a Fourier series to the second order, nearer a
    circle where the bends are few), and how well the bends back it there (0…1). None: too few
    bends to speak of. A bend far off the curve the others agree on is let go."""
    th, rr, w0 = bends["theta"], bends["r"], bends["weight"]
    if float(w0.sum()) < BEND_MIN_WEIGHT or bends["vessels"] < 2:
        return None
    def design(t):
        return np.stack([np.ones_like(t), np.cos(t), np.sin(t), np.cos(2 * t), np.sin(2 * t)], axis=1)
    A = design(th)
    ridge = np.diag([1e-6, 0.8, 0.8, 1.6, 1.6])                  # (few bends: nearer a circle)
    w = w0.copy()
    for _ in range(5):
        coef = np.linalg.solve(A.T @ (A * w[:, None]) + ridge, A.T @ (w * rr))
        res = rr - A @ coef
        s = max(0.06, 1.4826 * float(np.median(np.abs(res))))
        u = res / (3.5 * s)
        w = w0 * np.where(np.abs(u) < 1.0, (1.0 - u * u) ** 2, 0.0)
        if float(w.sum()) < 0.5 * BEND_MIN_WEIGHT:
            return None
    grid = np.linspace(0.0, 2.0 * math.pi, k, endpoint=False)
    radius = np.clip(design(grid) @ coef, 0.15, 0.97)
    gap = np.angle(np.exp(1j * (grid[:, None] - th[None, :])))  # (angle from each bend, -π…π)
    support = 1.0 - np.exp(-(w[None, :] * np.exp(-(gap / 0.45) ** 2)).sum(1) / 0.8)
    return radius.astype(np.float32), support.astype(np.float32)


def _polar(p: dict) -> np.ndarray:
    n = p["n"]
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    return np.arctan2(yy - p["centre"][1], xx - p["centre"][0])


def _around(values: np.ndarray, angle: np.ndarray) -> np.ndarray:
    """``values`` at ``len(values)`` angles round the disc, read at each pixel's ``angle``."""
    k = len(values)
    pos = (angle % (2.0 * math.pi)) / (2.0 * math.pi) * k
    i0 = np.floor(pos).astype(np.int32) % k
    t = pos - np.floor(pos)
    return (values[i0] * (1.0 - t) + values[(i0 + 1) % k] * t).astype(np.float32)


def _walled(p: dict, radius: np.ndarray, floor: np.ndarray) -> np.ndarray:
    """A hollow (0…1 down) whose wall is centred on the margin ``radius`` (at angles round the
    disc): ``FLOOR`` at the foot of the wall, the rest by ``floor`` (0…1) — so the margin lies
    at about ``CUP_LEVEL`` of the depth, where ``cup_from_surface`` reads it."""
    r = p["r"]
    edge = _around(radius, _polar(p))
    inside = _smoothstep((WALL / 2.0 - (r - edge)) / WALL)
    D = inside * (FLOOR + (1.0 - FLOOR) * np.clip(floor, 0.0, 1.0))
    return D / max(float(D.max()), 1e-6)


DISC_SIZE = (0.6, 1.6)   # a disc margin found this much smaller or larger than expected is not believed


def learned_margin(crop: np.ndarray, disc_frac: float, p: dict, which: str, k: int = 360) -> np.ndarray:
    """The cup's margin as ``cuplearn`` reads it off the photo (0.13.21): its radius (disc radii, as
    ``p["r"]`` counts them) at ``k`` angles round ``p["centre"]``. ``which``: ``"vessels"`` — by the
    vessel pattern alone, ``"both"`` — with the brightness. The disc the reach is a part of is the margin
    the photo shows (``glaucoma.find_disc_margin``); where none stands out, a disc of the expected size
    round the pale patch."""
    side, n = float(crop.shape[0]), p["n"]
    expected = disc_frac * side / 2.0
    cx, cy = (p["centre"][0] + 0.5) * side / n - 0.5, (p["centre"][1] + 0.5) * side / n - 0.5
    found = G.find_disc_margin(crop, disc_frac)
    curve = G.curve({"pts": found["pts"]}) if found is not None else None
    if curve is not None:
        size = float(np.hypot(*(curve - curve.mean(axis=0)).T).mean()) / max(expected, 1.0)
        if not DISC_SIZE[0] <= size <= DISC_SIZE[1]:
            curve = None
    if curve is None:
        t = np.linspace(0.0, 2.0 * math.pi, 96, endpoint=False)
        curve = np.stack([cx + expected * np.cos(t), cy + expected * np.sin(t)], axis=1)
    cup = cuplearn.cup_curve(crop, curve, which)
    ang = np.arctan2(cup[:, 1] - cy, cup[:, 0] - cx)
    rad = np.hypot(cup[:, 0] - cx, cup[:, 1] - cy) / max(expected, 1.0)
    order = np.argsort(ang)
    grid = np.linspace(0.0, 2.0 * math.pi, k, endpoint=False)
    want = np.where(grid > math.pi, grid - 2.0 * math.pi, grid)
    out = np.interp(want, np.concatenate([ang[order] - 2 * math.pi, ang[order], ang[order] + 2 * math.pi]),
                    np.tile(rad[order], 3))
    return np.clip(out, 0.12, 0.97).astype(np.float32)


BEND_TRUST = 1.0         # where bends back a margin of their own, it counts this much against the learned one


VESSELS_SHOWN = 0.003    # less of the disc than this under vessels: none to read a pattern from


def _vessels_shown(crop: np.ndarray, disc_frac: float, bends: dict) -> bool:
    """Are there vessels on the disc to go by at all (a blank or washed-out picture has none)?"""
    if bends["vessels"] > 0:
        return True
    m = 160
    g = cv2.resize(crop[..., 1], (m, m), interpolation=cv2.INTER_AREA).astype(np.float32)
    rd = disc_frac * m / 2.0
    k = _odd(0.26 * rd)
    shut = cv2.morphologyEx(cv2.GaussianBlur(g, (0, 0), 0.8), cv2.MORPH_CLOSE,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    hat = (shut - g) / np.maximum(shut, 20.0)
    on = _radius(m, disc_frac) < 1.0
    return float((hat[on] > 0.06).mean()) > VESSELS_SHOWN


def _with_bends(radius: np.ndarray, bends: dict) -> np.ndarray:
    """The learned margin, drawn towards the margin through the bends where enough bends back one
    (``margin_from_bends``: its support, 0…1 round the disc)."""
    margin = margin_from_bends(bends, len(radius)) if BEND_TRUST > 0 else None
    if margin is None:
        return radius
    w = BEND_TRUST * margin[1]
    return (w * margin[0] + (1.0 - w) * radius).astype(np.float32)


def height_from_vessels(crop: np.ndarray, disc_frac: float, n: int = 256, info: dict | None = None) -> np.ndarray:
    """Heights (``n``², -1…1) with the cup's margin where the vessels say (혈관 꺾임) — the colour is not
    used. Since 0.13.21 the margin is read off the vessel pattern all round the disc by a model fitted
    to expert outlines (``learned_margin``, ``cuplearn.py``): the single bends a rule can pick out
    (``find_bends`` — still shown as dots) are too few and too loose to carry it alone. The floor is a
    plain bowl: the vessels say where the wall is, not how deep. ``info`` is told ``"cup"`` (True),
    ``"bends"`` and ``"support"`` (1: the whole margin is backed)."""
    p = _pallor(crop, disc_frac, n)
    bends = find_bends(crop, disc_frac, (p["centre"][0] / n, p["centre"][1] / n))
    radius = _with_bends(learned_margin(crop, disc_frac, p, "vessels"), bends)
    edge = _around(radius, _polar(p))
    D = _walled(p, radius, 1.0 - (p["r"] / np.maximum(edge, 0.05)) ** 2)
    shown = _vessels_shown(crop, disc_frac, bends)
    if not shown:                                               # nothing to go by: a shallow stand-in
        D = 0.35 * _smoothstep(1.0 - p["r"] / 0.45) * (1.0 - _smoothstep((p["r"] - 0.9) / 0.25))
    if info is not None:
        info.update(cup=shown, bends=bends, support=1.0 if shown else 0.0, learned=True)
    H = -D + RIM_H * np.exp(-((p["r"] - 1.0) / 0.3) ** 2) * (1.0 - np.clip(D / FLOOR, 0.0, 1.0))
    return _finish(H, p)


def height_hybrid(crop: np.ndarray, disc_frac: float, n: int = 256, info: dict | None = None) -> np.ndarray:
    """Heights (``n``², -1…1) from both (하이브리드): the cup's margin where the vessel pattern and the
    brightness together put it (``learned_margin`` — fitted to expert outlines, 0.13.21), its floor
    shaped by the pallor (the paler, the deeper). ``info``: ``"cup"``, ``"bends"`` (shown as dots),
    ``"support"`` as ``height_from_vessels``."""
    p = _pallor(crop, disc_frac, n)
    bends = find_bends(crop, disc_frac, (p["centre"][0] / n, p["centre"][1] / n))
    radius = _with_bends(learned_margin(crop, disc_frac, p, "both"), bends)
    edge = _around(radius, _polar(p))
    hollow = 1.0 - (p["r"] / np.maximum(edge, 0.05)) ** 2
    floor = hollow
    if p["seen"]:
        pale = _pallor_depth(p)
        within = _smoothstep((WALL / 2.0 - (p["r"] - edge)) / WALL) > 0.5
        top = float(pale[within].max()) if within.any() else 0.0
        if top > 0.05:
            floor = 0.5 * hollow + 0.5 * pale / top
    D = _walled(p, radius, floor)
    shown = bool(p["seen"]) or _vessels_shown(crop, disc_frac, bends)
    if not shown:                                               # neither pallor nor vessels: as the brightness
        D = _pallor_depth(p)
    if info is not None:
        info.update(cup=shown, bends=bends, support=1.0 if shown else 0.0, learned=True)
    H = -D + RIM_H * np.exp(-((p["r"] - 1.0) / 0.3) ** 2) * (1.0 - np.clip(D / FLOOR, 0.0, 1.0))
    if not shown:
        H = -D + RIM_H * np.exp(-((p["r"] - 1.0) / 0.3) ** 2)
    return _finish(H, p)


def height_one_photo(crop: np.ndarray, disc_frac: float, method: str = "pallor", n: int = 256,
                     info: dict | None = None) -> np.ndarray:
    """One photo's surface by ``method`` (``METHODS``): 밝기 · 혈관 꺾임 · 하이브리드."""
    if method == "vessels":
        return height_from_vessels(crop, disc_frac, n, info)
    if method == "hybrid":
        return height_hybrid(crop, disc_frac, n, info)
    return height_from_photo(crop, disc_frac, n, info)


def height_from_stereo(a: np.ndarray, b: np.ndarray, disc_frac: float, n: int = 256,
                       flip: bool = False) -> tuple[np.ndarray, dict]:
    """Heights (``n``², -1…1) from the parallax between two registered pictures of one disc, and
    ``{"parallax": px at the analysis width, "flipped", "enough" (parallax to speak of), "reliable"
    (… and the retina around the disc came out flat: the two are a stereo pair)}``.

    Which photo was taken from the left is not known, so the sign is chosen so that the middle
    of the disc is the deep part (``flip`` turns it over). The level and tilt of the retina
    around the disc (a leftover shift between the photos) are taken out.
    """
    disp = -G.disparity(a, b, width=240, max_d=12)             # positive = towards the viewer
    disp = cv2.resize(disp, (n, n), interpolation=cv2.INTER_CUBIC)
    r = _radius(n, disc_frac)
    m = max(4, n // 16)
    core = np.zeros((n, n), bool)
    core[m:n - m, m:n - m] = True
    around = core & (r > 1.25)
    if around.sum() >= 50:                                      # the retina's plane: level and tilt
        yy, xx = np.nonzero(around)
        A = np.stack([xx, yy, np.ones_like(xx)], axis=1).astype(np.float64)
        coef, *_ = np.linalg.lstsq(A, disp[around].astype(np.float64), rcond=None)
        gy, gx = np.mgrid[0:n, 0:n]
        disp = disp - (coef[0] * gx + coef[1] * gy + coef[2]).astype(np.float32)
    else:
        disp = disp - float(np.median(disp[core]))
    middle = core & (r < 0.5)
    flipped = bool(middle.any() and float(disp[middle].mean()) > 0.0)
    if flipped != bool(flip):
        disp = -disp
    parallax = float(np.percentile(np.abs(disp[core]), 99.5))     # (disparity is in pixels of its own 240 grid)
    H = disp / max(float(np.percentile(np.abs(disp[core]), 99.5)), 1e-6)
    H = cv2.GaussianBlur(H, (0, 0), n / 90.0)
    # a stereo pair of a disc: the retina around it is flat, the middle is the hollow. Two photos
    # that are not such a pair (another gaze, another day's framing) give bumps everywhere instead.
    noise = float(disp[around].std()) if around.sum() >= 50 else 0.0
    signal = abs(float(disp[middle].mean())) if middle.any() else 0.0
    enough = parallax >= MIN_PARALLAX_PX
    info = {"parallax": parallax, "flipped": flipped, "enough": enough, "noise": noise, "signal": signal,
            "reliable": enough and noise <= 0.5 * signal}
    return np.clip(H * _edge_taper(n), -1.0, 1.0).astype(np.float32), info



STEREO_METHODS = ("parallax", "parallax_vessels")    # two photos: 시차 · 시차 + 혈관 꺾임


def merge_bends(*found: dict) -> dict:
    """The bends of several photos of one disc (registered onto each other) as one ``find_bends``:
    each photo's bends weigh ``1/len(found)`` — a bend both photos show counts in full, one only
    one of them shows by half — and ``vessels`` is the most any one photo has."""
    k = max(1, len(found))
    keep = [b for b in found if len(b["r"])]
    if not keep:
        return found[0] if found else _find_bends(np.zeros((8, 8, 3), np.uint8), 0.3)
    out = {key: np.concatenate([b[key] for b in keep]) for key in ("xy", "r", "theta", "turn", "weight")}
    out["weight"] = out["weight"] / k
    out["vessels"] = max(b["vessels"] for b in found)
    return out


def height_stereo_vessels(a: np.ndarray, b: np.ndarray, disc_frac: float, n: int = 256,
                          flip: bool = False) -> tuple[np.ndarray, dict]:
    """Two photos (시차 + 혈관 꺾임): the depth from their parallax (``height_from_stereo``), the cup's
    margin where the vessels bend (``find_bends`` in both photos, ``merge_bends``). Where vessels
    bend, the hollow's wall stands there and its floor follows the parallax; round the rest of the
    disc, and wherever the surface rises, the parallax alone. No bends, or no hollow in the parallax
    inside their margin (a raised disc, or 깊이 뒤집기): the parallax surface itself.
    Returns ``(heights, info)``: ``height_from_stereo``'s info with ``"bends"``, ``"support"`` and
    ``"no_hollow"`` (bends found, but the parallax shows nothing deep where they put the cup)."""
    H, info = height_from_stereo(a, b, disc_frac, n, flip)
    bends = merge_bends(find_bends(a, disc_frac), find_bends(b, disc_frac))
    margin = margin_from_bends(bends)
    info = {**info, "bends": bends, "support": float(margin[1].mean()) if margin is not None else 0.0,
            "no_hollow": False}
    if margin is None:
        return H, info
    radius, support = margin
    frame = {"n": n, "r": _radius(n, disc_frac), "centre": ((n - 1) / 2.0, (n - 1) / 2.0)}
    angle = _polar(frame)
    edge = _around(radius, angle)
    deep = np.clip(-H, 0.0, None)                               # the parallax's hollow (0…1 down)
    within = _smoothstep((WALL / 2.0 - (frame["r"] - edge)) / WALL) > 0.5
    top = float(deep[within].max()) if within.any() else 0.0
    if top < 0.2:                                               # the bends place the wall of a hollow the
        return H, {**info, "support": 0.0, "no_hollow": True}   # parallax shows — here it shows none
    hollow = 1.0 - (frame["r"] / np.maximum(edge, 0.05)) ** 2
    floor = 0.5 * hollow + 0.5 * deep / top
    walled = _walled(frame, radius, floor)
    c = _around(support, angle)
    # where the bends say: the parallax's hollow swapped for the walled one (what rises stays)
    out = H + c * (deep - walled)
    return np.clip(out * _edge_taper(n), -1.0, 1.0).astype(np.float32), info

CUP_LEVEL = 0.30         # the cup's margin: this part of the way down to its deepest point
MIN_CUP_DEPTH = 0.12     # a hollow shallower than this (of height 1) is no cup to measure


def outline_points(e: dict, k: int = 120) -> np.ndarray:
    """``k`` points round an outline (``glaucoma.curve``), as (k, 2) x, y — an ellipse or four quarter
    ellipses at even angles from +x towards +y, any other outline evenly along its length."""
    if "pts" not in e and "poly" not in e:
        return G._on_reach(e, np.linspace(0.0, 2.0 * math.pi, k, endpoint=False))
    p = G.curve(e)
    seg = np.hypot(*(np.roll(p, -1, axis=0) - p).T)
    at = np.concatenate([[0.0], np.cumsum(seg)])
    want = np.linspace(0.0, at[-1], k, endpoint=False)
    closed = np.vstack([p, p[:1]])
    return np.stack([np.interp(want, at, closed[:, 0]), np.interp(want, at, closed[:, 1])], axis=1)


CONTOUR_UP = 2           # lines of equal depth are traced on a grid this much finer than the surface


def _depths(H: np.ndarray, disc: dict) -> tuple[np.ndarray, tuple[int, int], float] | None:
    """The surface inside the ``disc`` outline (pixels of ``H``) on the finer grid (outside: +inf), its
    deepest point there and that depth — or None when no hollow there is deep enough to be a cup."""
    n = H.shape[0]
    m = n * CONTOUR_UP
    inside = np.zeros((m, m), np.uint8)
    pts = (G.curve(disc) + 0.5) * CONTOUR_UP - 0.5
    cv2.fillPoly(inside, [np.round(pts * 4).astype(np.int32)], 1, shift=2)
    if not inside.any():
        return None
    Hs = cv2.GaussianBlur(H, (0, 0), max(1.0, n / 200.0))        # (a vessel across the cup is not its margin)
    Hs = cv2.resize(Hs, (m, m), interpolation=cv2.INTER_CUBIC)
    deep = np.where(inside > 0, Hs, np.inf).astype(np.float32)
    iy, ix = np.unravel_index(int(np.argmin(deep)), deep.shape)
    bottom = float(deep[iy, ix])
    if bottom > -MIN_CUP_DEPTH:
        return None
    return deep, (int(iy), int(ix)), bottom


def _contour_at(deep: np.ndarray, at: tuple[int, int], bottom: float, level: float) -> np.ndarray | None:
    """The line where the hollow holding ``at`` is ``level`` of the way down to ``bottom``: (k, 2) points
    in pixels of the surface — traced half a grid step out (on the line, not just inside it), then evened
    out to a smooth closed line (``glaucoma.evened``)."""
    mask = (deep <= float(np.clip(level, 0.02, 0.98)) * bottom).astype(np.uint8)
    _, labels = cv2.connectedComponents(mask, connectivity=4)
    mask = (labels == labels[at]).astype(np.uint8)
    # a cup is a round hollow: a thin tongue running out of it (along a vessel, towards one bend) is not
    k = 2 * int(round(0.09 * math.sqrt(float(mask.sum())))) + 1
    if k >= 3:
        opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        if opened[at]:
            _, labels = cv2.connectedComponents(opened, connectivity=4)
            mask = (labels == labels[at]).astype(np.uint8)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    p = max(contours, key=len).reshape(-1, 2).astype(np.float64)
    if len(p) >= 7:                                              # (the grid's stairs evened out)
        p = sum(np.roll(p, s, axis=0) for s in range(-2, 3)) / 5.0
    c = p.mean(axis=0)
    d = np.maximum(np.hypot(*(p - c).T), 1e-6)[:, None]
    p = p + (p - c) / d * 0.5                                    # (the pixels' edge, not their centres)
    p = (p + 0.5) / CONTOUR_UP - 0.5
    return G.evened(p).astype(np.float32)                         # (a smooth closed line: a cup's margin)


def cup_from_surface(H: np.ndarray, disc: dict, level: float = CUP_LEVEL) -> tuple[dict, np.ndarray] | None:
    """The cup read off the surface ``H`` along a line of equal depth (등고선): the hollow inside the
    ``disc`` outline (in pixels of ``H``) that lies deeper than ``level`` of the way from the retina's
    level down to the deepest point — the one piece of it that holds that point. Returns its outline
    (``{"poly": …}``, so that ``glaucoma.cdr_metrics`` takes it) and its margin as (k, 2) points, or None
    when there is no hollow to speak of.

    An estimate as good as the surface: from one photo that is the pale part of the disc, from a
    stereo pair the part the parallax puts deepest."""
    found = _depths(H, disc)
    if found is None:
        return None
    edge = _contour_at(*found, level)
    if edge is None or len(edge) < 3:
        return None
    return {"poly": edge.astype(np.float64)}, edge


CONTOUR_LEVELS = tuple(round(0.1 * i, 1) for i in range(1, 10))   # 등고선: every tenth of the way down


def depth_contours(H: np.ndarray, disc: dict, levels=CONTOUR_LEVELS) -> list:
    """The lines of equal depth of the hollow inside the ``disc`` outline (pixels of ``H``): ``[(level,
    (k, 2) points), …]`` for each ``level`` of the way down to the deepest point (the cup at ``level``
    is what ``cup_from_surface`` reads) — none when there is no hollow."""
    found = _depths(H, disc)
    if found is None:
        return []
    out = []
    for lv in levels:
        edge = _contour_at(*found, lv)
        if edge is not None and len(edge) >= 3:
            out.append((float(lv), edge))
    return out


def rotation(yaw_deg: float, pitch_deg: float) -> np.ndarray:
    """View rotation: yaw turns about the vertical axis, pitch about the horizontal one."""
    a, b = math.radians(yaw_deg), math.radians(pitch_deg)
    ry = np.array([[math.cos(a), 0.0, math.sin(a)], [0.0, 1.0, 0.0], [-math.sin(a), 0.0, math.cos(a)]])
    rx = np.array([[1.0, 0.0, 0.0], [0.0, math.cos(b), -math.sin(b)], [0.0, math.sin(b), math.cos(b)]])
    return rx @ ry


def shade(tex: np.ndarray, H: np.ndarray, depth_px: float, R: np.ndarray, strength: float = 1.0,
          contours: bool = False) -> np.ndarray:
    """The photo as it was taken, with the little the view adds: a slope turned towards the viewer is
    a touch lighter, one turned away a touch darker (and lines of equal height when ``contours``).

    The photo was lit along the camera's axis, and that light is in it already — a pale cup is pale,
    not a dark pit. So nothing is shaded from the front (the front view is the photo itself), and
    turned, only what the turn changes: as if the examiner's light went round with them. Kept within
    ``SHADE_RANGE``: the photo keeps its own colours.
    """
    n = tex.shape[0]
    Hf = cv2.resize(H, (n, n), interpolation=cv2.INTER_CUBIC) if H.shape[0] != n else H
    out = tex.astype(np.float32)
    if strength > 0.0 and depth_px > 0.0:
        z = cv2.GaussianBlur(Hf * depth_px, (0, 0), max(0.8, n / 256.0))
        gx = cv2.Sobel(z, cv2.CV_32F, 1, 0, ksize=3) / 8.0
        gy = cv2.Sobel(z, cv2.CV_32F, 0, 1, ksize=3) / 8.0
        v = R.T @ np.array([0.0, 0.0, 1.0])                      # towards the viewer, in the photo's frame
        if v[2] < MIN_VIEW_Z:                                    # turned far: as from MIN_VIEW_Z over the sheet
            xy = float(np.hypot(v[0], v[1]))
            v = np.array([v[0] / xy * math.sqrt(1.0 - MIN_VIEW_Z ** 2), v[1] / xy * math.sqrt(1.0 - MIN_VIEW_Z ** 2),
                          MIN_VIEW_Z])
        # how much more (or less) the surface faces the viewer than it faced the camera
        turn = -(gx * v[0] + gy * v[1]) / (float(v[2]) * np.sqrt(gx * gx + gy * gy + 1.0))
        out *= np.clip(1.0 + strength * SHADE * turn, *SHADE_RANGE)[..., None]
    if contours:
        lv = Hf * 8.0                                                         # 8 lines from 0 to the deepest
        d = np.abs(lv - np.round(lv))
        grad = np.hypot(cv2.Sobel(lv, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(lv, cv2.CV_32F, 0, 1, ksize=3)) / 8.0
        line = np.clip(1.0 - d / np.maximum(grad * 1.2, 1e-4), 0.0, 1.0) * (np.abs(Hf) > 0.04)
        tint = np.where((Hf < 0)[..., None], np.float32([90, 190, 255]), np.float32([255, 170, 90]))
        out = out * (1.0 - 0.75 * line[..., None]) + tint * (0.75 * line[..., None])
    return np.clip(out, 0, 255).astype(np.uint8)


def render(tex: np.ndarray, H: np.ndarray, depth_px: float, yaw_deg: float = 0.0, pitch_deg: float = 0.0,
           out_px: int | None = None, zoom: float = 0.86, light: float = 1.0, contours: bool = False,
           background=(0, 0, 0), perspective: float = 0.0, behind: dict | None = None,
           sheet_alpha: float = 1.0) -> np.ndarray:
    """The square photo ``tex`` on the surface ``H`` (heights -1…1, ``depth_px`` texture pixels
    for 1, towards the viewer) seen turned by ``yaw`` / ``pitch``, as an ``out_px``² RGB picture.

    Orthographic view of a height field: a point (x, y, h) lands at A·(x, y) + h·d, that is the
    photo's plane moved by ``h`` along one direction e = A⁻¹d, then the affine A. Turned so that
    e runs along the rows, each row is solved on its own: the first point (the highest one) whose
    moved place reaches a pixel is what is seen there.

    ``perspective``: the camera this many sides of the picture away (0: none, parallel rays) — the
    near side of the turned sheet is then larger than the far one, as a thing in front of the eye is.
    The sheet's own depth sets the size (the relief's height on it is small against the distance).

    ``behind`` (:func:`fibres_behind`) is drawn under the sheet — seen beside it, and through it
    when ``sheet_alpha`` < 1 (with the same ``perspective`` as the sheet).
    """
    n = tex.shape[0]
    out_px = out_px or n
    R = rotation(yaw_deg, pitch_deg)
    Hf = cv2.resize(H, (n, n), interpolation=cv2.INTER_CUBIC) if H.shape[0] != n else H
    src = shade(tex, Hf, depth_px, R, light, contours)
    A, d = R[:2, :2], R[:2, 2]
    Ainv = np.linalg.inv(A)
    e = Ainv @ d
    k = float(np.hypot(*e))
    phi = math.atan2(e[1], e[0]) if k > 1e-9 else 0.0
    cs, sn = math.cos(phi), math.sin(phi)
    # the rows are solved on a coarser grid (``q`` of the texture): the surface is smooth
    q = min(1.0, SOLVE_PX / n)
    m = max(8, int(round(n * q)))
    q = m / n
    Hq = cv2.resize(Hf, (m, m), interpolation=cv2.INTER_AREA) if m != n else Hf
    reach = k * depth_px * q                                    # pixels (of that grid) a height of 1 moves
    pad = int(math.ceil(reach)) + 3
    D = int(math.ceil(m * math.sqrt(2.0))) + 2 * pad
    cm, cc = (m - 1) / 2.0, (D - 1) / 2.0
    # the photo's plane → the frame where e is the +x axis (a turn by -phi about the centre)
    M1 = np.float64([[cs, sn, cc - cs * cm - sn * cm], [-sn, cs, cc + sn * cm - cs * cm]])
    Hrot = cv2.warpAffine(Hq, M1, (D, D), flags=cv2.INTER_LINEAR, borderValue=0.0)
    f = np.arange(D, dtype=np.float64)[None, :] + reach * Hrot.astype(np.float64)
    g = np.maximum.accumulate(f, axis=1)
    big = 4.0 * D
    rows = np.arange(D, dtype=np.float64)[:, None] * big
    idx = np.searchsorted((g + rows).ravel(), (np.arange(D, dtype=np.float64)[None, :] + rows).ravel(),
                          side="left").reshape(D, D) - np.arange(D)[:, None] * D
    ok = (idx > 0) & (idx < D)
    i1 = np.clip(idx, 1, D - 1)
    f0 = np.take_along_axis(f, i1 - 1, axis=1)
    f1 = np.take_along_axis(f, i1, axis=1)
    t = (np.arange(D)[None, :] - f0) / np.maximum(f1 - f0, 1e-9)
    sx = np.where(ok, i1 - 1 + np.clip(t, 0.0, 1.0), -1e4).astype(np.float32)
    # output pixel → the photo's plane → that frame → the point seen there → texture
    ct, co = (n - 1) / 2.0, (out_px - 1) / 2.0
    s = out_px * zoom / n
    oy, ox = np.mgrid[0:out_px, 0:out_px].astype(np.float64)
    px, py = (ox - co) / s, (oy - co) / s
    if perspective > 0.0:                                       # a pixel of the camera's picture → where its
        zc = R[2, :2] @ Ainv                                    # ray meets the sheet, as the parallel view has it
        near = (perspective * n) / np.maximum(perspective * n + zc[0] * px + zc[1] * py, 1e-6)
        px, py = px * near, py * near
    ux = Ainv[0, 0] * px + Ainv[0, 1] * py                      # (texture pixels from the centre)
    uy = Ainv[1, 0] * px + Ainv[1, 1] * py
    rx = (cc + q * (cs * ux + sn * uy)).astype(np.float32)
    ry = cc + q * (-sn * ux + cs * uy)
    ry32 = ry.astype(np.float32)
    seen = cv2.remap(sx, rx, ry32, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=-1e4)
    hit = cv2.remap(ok.astype(np.float32), rx, ry32, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
    seen[hit < 0.999] = -1e6                                    # beside the sheet: the background, not a mix
    qx, qy = (seen - cc) / q, (ry - cc) / q
    tx = (ct + cs * qx - sn * qy).astype(np.float32)
    ty = (ct + sn * qx + cs * qy).astype(np.float32)
    out = cv2.remap(src, tx, ty, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                    borderValue=tuple(int(v) for v in background))
    if not behind:
        return out
    back = np.empty_like(out)
    back[:] = tuple(int(v) for v in background)
    _draw_behind(back, behind, R, n, out_px, zoom, perspective)
    on = ((seen > -1e5) & (tx > -0.5) & (tx < n - 0.5) & (ty > -0.5) & (ty < n - 0.5))[..., None]    # where the photo is
    a = float(np.clip(sheet_alpha, 0.0, 1.0))
    sheet = out if a >= 1.0 else cv2.addWeighted(out, a, back, 1.0 - a, 0.0)
    return np.where(on, sheet, back)


def _height_at(H: np.ndarray, pts: np.ndarray, n: int) -> np.ndarray:
    """The surface ``H`` (any size) at points of the ``n``-pixel texture (bilinear; 0 off the sheet)."""
    m = H.shape[0]
    at = (np.asarray(pts, np.float64).reshape(-1, 2) + 0.5) * (m / n) - 0.5
    k = len(at)
    if k == 0:
        return np.zeros(0)
    w = min(k, 4096)                                             # (rows of a map: remap takes < 32767 a side)
    mx = np.zeros(-(-k // w) * w, np.float32)
    my = np.zeros_like(mx)
    mx[:k], my[:k] = at[:, 0], at[:, 1]
    return cv2.remap(np.ascontiguousarray(H, np.float32), mx.reshape(-1, w), my.reshape(-1, w), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=0.0).ravel()[:k].astype(np.float64)


def _view(n: int, yaw_deg: float, pitch_deg: float, out_px: int | None, zoom: float):
    R = rotation(yaw_deg, pitch_deg)
    out_px = out_px or n
    return R, R[:2, :2], R[:2, 2], out_px, out_px * zoom / n, (out_px - 1) / 2.0, (n - 1) / 2.0


def project(pts: np.ndarray, H: np.ndarray, depth_px: float, yaw_deg: float, pitch_deg: float, n: int = TEX_PX,
            out_px: int | None = None, zoom: float = 0.86, perspective: float = 0.0) -> np.ndarray:
    """Where points of the texture ((k, 2), ``n`` px) are seen in the picture :func:`render` draws with the
    same arguments ((k, 2) pixels of the ``out_px`` picture) — the handles of the lines on the turned disc."""
    pts = np.asarray(pts, np.float64).reshape(-1, 2)
    R, A, d, out_px, s, co, ct = _view(n, yaw_deg, pitch_deg, out_px, zoom)
    h = _height_at(H, pts, n) * depth_px
    p = (pts - ct) @ A.T + h[:, None] * d[None, :]               # the parallel view (as render solves it)
    if perspective > 0.0:                                        # … seen by the camera: the near side larger
        zc = R[2, :2] @ np.linalg.inv(A)
        p = p / np.maximum(1.0 - (p @ zc) / (perspective * n), 1e-6)[:, None]
    return co + s * p


def unproject(xy: np.ndarray, H: np.ndarray, depth_px: float, yaw_deg: float, pitch_deg: float, n: int = TEX_PX,
              out_px: int | None = None, zoom: float = 0.86, perspective: float = 0.0, iters: int = 24) -> np.ndarray:
    """The point of the texture ((k, 2), ``n`` px) seen at pixels ``xy`` ((k, 2)) of the picture
    :func:`render` draws with the same arguments — the inverse of :func:`project` on the surface facing the
    viewer (a handle dragged over the turned disc).

    The ray through a pixel meets the sheet where ``u = flat - h(u) · depth_px · e``: one unknown, the height
    ``t`` there. Where a wall of the hollow is seen nearly edge-on the ray meets it more than once; the one
    seen is the highest (as :func:`render` takes the first along ``e``). So the ray is walked down from the
    top in half-pixel steps to the first meeting, then that step is halved ``iters`` times (0.13.56: a
    fixed-point step went to another meeting there, or did not settle)."""
    xy = np.asarray(xy, np.float64).reshape(-1, 2)
    R, A, d, out_px, s, co, ct = _view(n, yaw_deg, pitch_deg, out_px, zoom)
    Ainv = np.linalg.inv(A)
    p = (xy - co) / s
    if perspective > 0.0:
        zc = R[2, :2] @ Ainv
        p = p * ((perspective * n) / np.maximum(perspective * n + p @ zc, 1e-6))[:, None]
    flat = p @ Ainv.T                                            # where the photo's plane is seen there …
    e = Ainv @ d                                                 # … and the step back along the sheet per height
    ke = float(np.hypot(*e))
    Hf = np.asarray(H, np.float64)
    hi = max(float(Hf.max()), 0.0) * depth_px                    # (0: off the sheet)
    lo = min(float(Hf.min()), 0.0) * depth_px
    if ke * (hi - lo) < 0.25 or len(flat) == 0:                  # facing: the relief moves nothing
        return flat - (_height_at(H, flat + ct, n) * depth_px)[:, None] * e[None, :] + ct

    def miss(t):                                                 # the surface's height over the ray's, there
        u = flat[:, None, :] - t[..., None] * e
        h = _height_at(H, (u + ct).reshape(-1, 2), n).reshape(t.shape) * depth_px
        return h - t

    step = 0.5 / ke                                              # half a texture pixel along the sheet
    ts = (hi + 1e-6) - np.arange(int(math.ceil((hi - lo) / step)) + 2) * step
    g = miss(np.broadcast_to(ts, (len(flat), len(ts))))          # < 0 above the surface (the top: all)
    j = np.argmax(g >= 0.0, axis=1)                              # the first step down into it (the last: always)
    a, b = ts[np.maximum(j - 1, 0)], ts[j]
    for _ in range(iters):
        mid = 0.5 * (a + b)
        under = miss(mid[:, None])[:, 0] >= 0.0
        a, b = np.where(under, a, mid), np.where(under, mid, b)
    t = 0.5 * (a + b)
    return flat - t[:, None] * e[None, :] + ct


def anaglyph(tex: np.ndarray, H: np.ndarray, depth_px: float, yaw_deg: float, pitch_deg: float,
             eye_deg: float = 3.0, **kw) -> np.ndarray:
    """The surface for red–cyan glasses: the view of each eye, ``2 · eye_deg`` apart."""
    left = render(tex, H, depth_px, yaw_deg - eye_deg, pitch_deg, **kw)
    right = render(tex, H, depth_px, yaw_deg + eye_deg, pitch_deg, **kw)
    return G.anaglyph(left, right)



# -- 전체 안저 3D (0.13.56): the whole photographed field turned as one surface ------------------------
# The disc's own 3D shows 3.5 disc diameters. A wide-field photo (176°) shows nearly half the eye: seen
# whole and turned, the retina is the inside of a bowl — the posterior pole deepest, the periphery towards
# the viewer — with the disc's hollow where the photo has the disc, and the vessels over it. The bowl is
# the camera's (its field of view and projection: no estimate); the disc's hollow is the shape the disc's
# own 3D estimates, raised ``WHOLE_RELIEF`` times more to be seen from afar.
WHOLE_PX = 768           # side of the whole field's texture (and of the picture drawn from it)
WHOLE_RELIEF = 1.5       # the disc's hollow and the vessels: this much deeper than in the disc's own 3D
WHOLE_VESSEL_H = 0.14    # a vessel's ridge over the retina (of the disc's height 1)
WHOLE_LEDGE = 6.0        # beyond the field: level this far (texture px), then down over as much again
WHOLE_TRIM = 2.5         # the picture cut this far (texture px) inside the field's edge, as it is seen
# (0.13.77) A wide field is often taller than the photo (RetiCam 176°: its top and bottom are not in the frame). That
# part of the bowl was black — the background's own colour: the field looked cut straight across, and turned, the
# unseen black wall came in front of the photo. It is the eye wall now: the field's mean colour, darker and greyer —
# the bowl whole, and plainly no photo there.
WHOLE_WALL = 0.45        # the eye wall where the field was not photographed: the field's mean colour this much as bright
WHOLE_WALL_TINT = 0.35   # … with this much of its colour (the rest grey)
# (0.13.78) Turned, only the inside of the bowl was drawn — through its rim, an ellipse: a flat picture squeezed, not
# a thing turning. The bowl has an outside too: on the near side, beyond the rim, the back of the retina is seen now —
# the photo through it (the same place of the photo, from behind) half-way to the field's mean colour (the photo's
# dark edge is its light falling off, not the retina's colour), a little greyer, and darker towards its edge as a
# round thing is.
WHOLE_BACK = 1.0         # the back of the retina (the bowl seen from outside): this much as bright
WHOLE_BACK_MEAN = 0.6    # … this much of it the field's mean colour (the rest the photo there)
WHOLE_BACK_GREY = 0.2    # … this much of that grey
WHOLE_BACK_EDGE = 0.65   # … and where it turns away from the viewer (its edge), this much of that again


def wall_colour(rgb: np.ndarray, circle) -> tuple[int, int, int]:
    """The eye wall's colour (:data:`WHOLE_WALL`) for the field ``(cx, cy, r)`` of ``rgb`` — the photo as the screen
    shows it, processed or not: its mean inside the field (black left out: a frame's corners, words), darker and
    greyer. The web page works it out the same way (t_glaucoma.js ``wallColour``)."""
    cx, cy, r = (float(v) for v in circle)
    h, w = rgb.shape[:2]
    step = max(1, int(round(max(h, w) / 256.0)))
    ys, xs = np.arange(step // 2, h, step), np.arange(step // 2, w, step)
    px = rgb[ys[:, None], xs[None, :], :3].astype(np.float32)
    inside = np.hypot(xs[None, :] - cx, ys[:, None] - cy) <= 0.95 * r
    px = px[inside & (px.max(axis=2) > 10.0)]
    mean = px.mean(axis=0) if len(px) else np.float32([90.0, 90.0, 90.0])
    wall = WHOLE_WALL * (WHOLE_WALL_TINT * mean + (1.0 - WHOLE_WALL_TINT) * float(mean.mean()))
    return tuple(int(round(float(v))) for v in np.clip(wall, 0.0, 255.0))


def whole_square(rgb: np.ndarray, circle, n: int = WHOLE_PX, wall: bool = True) -> tuple[np.ndarray, float, int, int]:
    """The photographed field — the circle ``(cx, cy, r)`` of the photo — cut square round it at ``n``²:
    ``(texture, k, x0, y0)``, a pixel p of the photo at ``(p - (x0, y0)) · k`` of the texture (pixel edges:
    ``(p - x0 + 0.5) · k - 0.5`` for pixel centres). Black outside the field; inside it, beyond the photo's frame,
    the eye wall (:func:`wall_colour`) — ``wall=False`` (a field shown flat, its angle not known: the circle is only
    round the photo): black there too."""
    cx, cy, r = (float(v) for v in circle)
    crop, x0, y0 = G.crop_square(rgb, cx, cy, 2.0 * r)
    if wall:
        h, w = rgb.shape[:2]
        side = crop.shape[0]
        ya, yb, xa, xb = max(0, -y0), min(side, h - y0), max(0, -x0), min(side, w - x0)
        if (ya, yb, xa, xb) != (0, side, 0, side):               # (the field goes beyond the frame)
            framed = np.empty_like(crop)
            framed[:] = wall_colour(rgb, circle)
            if ya < yb and xa < xb:
                framed[ya:yb, xa:xb] = crop[ya:yb, xa:xb]
            crop = framed
    tex = cv2.resize(crop, (n, n), interpolation=cv2.INTER_AREA if crop.shape[0] >= n else cv2.INTER_LINEAR)
    k = n / float(crop.shape[0])
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    tex[np.hypot(xx - ((cx - x0 + 0.5) * k - 0.5), yy - ((cy - y0 + 0.5) * k - 0.5)) > r * k] = 0
    return np.ascontiguousarray(tex), k, x0, y0


def eye_bowl(n: int, tmax: float, projection: str, viewpoint: float | None = None,
             radial_c: float | None = None) -> np.ndarray:
    """The retina's depth towards the viewer (texture pixels, ``n``²) in a square whose inscribed circle is
    the photographed field, half-field ``tmax`` (radians) in ``projection``: the inside of the eye seen from
    the front — 0 at the posterior pole, rising to the edge of the field; beyond the field (no photo there)
    back down at once, out of the way. The eye's radius is the photo's own scale at the pole (an arc there as
    long as the photo shows it)."""
    from . import projection as proj

    d = proj.DEFAULT_VIEWPOINT if viewpoint is None else viewpoint
    c = proj.DEFAULT_RADIAL_C if radial_c is None else radial_c
    th = np.linspace(0.0, tmax, 721)
    rr = np.array([proj.rho(float(t), tmax, projection, d, c=c) for t in th])
    rr = np.maximum.accumulate(rr)                              # (monotonic, for the look-up)
    half = n / 2.0
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float64)
    r = np.hypot(xx - (n - 1) / 2.0, yy - (n - 1) / 2.0) / half
    theta = np.interp(np.minimum(r, 1.0), rr, th)
    k0 = rr[1] / th[1] if rr[1] > 0 else 1.0                     # the field's radii per radian at the pole
    bowl = half * k0 * (1.0 - np.cos(theta))                    # (the eye's radius: half · k0 pixels)
    ledge = WHOLE_LEDGE * n / WHOLE_PX                           # (black: a drop there shows nothing stretched)
    return (bowl * np.clip((1.0 + 2.0 * ledge / half - r) * half / ledge, 0.0, 1.0)).astype(np.float32)


def eye_radius_px(n: int, tmax: float, projection: str, viewpoint: float | None = None,
                  radial_c: float | None = None) -> float:
    """The eye's radius in texture pixels, as :func:`eye_bowl` has it (the photo's own scale at the pole)."""
    from . import projection as proj

    d = proj.DEFAULT_VIEWPOINT if viewpoint is None else viewpoint
    c = proj.DEFAULT_RADIAL_C if radial_c is None else radial_c
    t = tmax / 720.0
    r = proj.rho(float(t), tmax, projection, d, c=c)
    return n / 2.0 * (r / t if r > 0 else 1.0)


def whole_surface(bowl: np.ndarray, disc_H: np.ndarray | None, disc_box, h_px: float,
                  vessels: np.ndarray | None = None, lift: np.ndarray | None = None) -> tuple[np.ndarray, float]:
    """The whole field's surface for :func:`render`: ``(H, depth_px)`` (heights -1…1, ``depth_px`` texture
    pixels for 1) — the eye's ``bowl`` (texture pixels, :func:`eye_bowl`, any scale of it), the disc's
    shape ``disc_H`` (-1…1, the disc's own 3D) laid on the square ``disc_box`` = ``(x, y, side)`` of the
    texture with ``h_px`` pixels for its 1, and the ``vessels`` (0…1, the texture's size) as low ridges
    round it (the disc's shape has its own). ``lift`` (texture pixels, the texture's size): a detached
    retina's height over the wall, towards the viewer (망막박리 추정 — detach.py)."""
    Z = bowl.astype(np.float32) + whole_relief(bowl.shape[0], disc_H, disc_box, h_px, vessels)
    if lift is not None:
        Z += lift.astype(np.float32)
    Z -= 0.5 * float(bowl.max())                                # (turned about the bowl's middle: it stays in view)
    depth = max(float(np.abs(Z).max()), 1.0)
    return (Z / depth).astype(np.float32), depth


def whole_relief(n: int, disc_H: np.ndarray | None, disc_box, h_px: float,
                 vessels: np.ndarray | None = None) -> np.ndarray:
    """What :func:`whole_surface` lays on the bowl (texture pixels, ``n``²): the disc's shape and the vessels'
    ridges — ``h_px`` times one surface (the web page turns the bowl and this by their own amounts)."""
    Z = np.zeros((n, n), np.float32)
    outside = np.ones((n, n), np.float32)
    if disc_H is not None and disc_box is not None and h_px > 0.0:
        x, y, side = (float(v) for v in disc_box)
        flags = cv2.INTER_AREA if side < disc_H.shape[0] else cv2.INTER_LINEAR
        small = cv2.resize(disc_H.astype(np.float32), (max(2, round(side)),) * 2, interpolation=flags)
        sc = side / small.shape[0]                              # (the box's pixel edges on the texture's)
        M = np.float64([[sc, 0.0, x + 0.5 * sc - 0.5], [0.0, sc, y + 0.5 * sc - 0.5]])
        Z += h_px * cv2.warpAffine(small, M, (n, n), flags=cv2.INTER_LINEAR, borderValue=0.0)
        inner = cv2.resize(_edge_taper(64), small.shape[::-1], interpolation=cv2.INTER_LINEAR)
        outside -= cv2.warpAffine(inner, M, (n, n), flags=cv2.INTER_LINEAR, borderValue=0.0)
    if vessels is not None and h_px > 0.0:
        Z += h_px * WHOLE_VESSEL_H * vessels.astype(np.float32) * np.clip(outside, 0.0, 1.0)
    return Z


def section_points(n: int, angle_deg: float, count: int | None = None, through=None) -> np.ndarray:
    """The points (x, y — texture pixels) of the line across the whole field, ``angle_deg`` anticlockwise from
    the horizontal as the photo is seen, from one edge of the field to the other — through the field's
    middle, or through the point ``through`` (texture pixels; one outside the field: taken to its edge)."""
    c, half = (n - 1) / 2.0, n / 2.0 - 0.5 - WHOLE_TRIM * n / WHOLE_PX
    a = math.radians(angle_deg)
    ux, uy = math.cos(a), -math.sin(a)
    qx, qy = (0.0, 0.0) if through is None else (float(through[0]) - c, float(through[1]) - c)
    r = math.hypot(qx, qy)
    if r > 0.98 * half:                                          # (a chord there would be a point)
        qx, qy = qx * 0.98 * half / r, qy * 0.98 * half / r
    b = qx * ux + qy * uy
    root = math.sqrt(max(b * b - (qx * qx + qy * qy - half * half), 0.0))
    t = np.linspace(-b - root, -b + root, count or n)
    return np.stack([c + qx + t * ux, c + qy + t * uy], axis=1).astype(np.float32)


def section_heights(Z: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """``Z`` along the points of :func:`section_points`."""
    return cv2.remap(Z.astype(np.float32), pts[None, :, 0].copy(), pts[None, :, 1].copy(), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE)[0]


SECTION_OFF_PX = 0.75   # 단면: the retina this far (texture px) off the wall is detached there
SECTION_PAD_MM = 1.5    # … the enlarged stretch: the detached run and at least so much either side
SECTION_SPAN_MM = 8.0   # … nothing detached: so long a stretch round the place


def section_stretch(x: np.ndarray, gap: np.ndarray, at: float | None, mm: float | None) -> tuple[int, int, int]:
    """단면, enlarged (0.13.75): ``(lo, hi, mark)`` — the indices of the stretch along the line to show (the
    detached run the place ``at`` — along the line, None: the middle — is in, else the highest run, and a little
    either side; nothing detached: ``SECTION_SPAN_MM`` round the place) and the one its height is told at (the
    place, else the highest). ``gap``: the retina off the wall (texture px), ``mm``: a texture px in mm (None:
    not known)."""
    k = len(x)
    i_at = int(np.clip(np.searchsorted(x, at), 0, k - 1)) if at is not None else k // 2
    off = gap > SECTION_OFF_PX
    if off.any():
        idx = np.flatnonzero(off)
        runs = np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)
        run = next((r for r in runs if r[0] <= i_at <= r[-1]), None)
        if run is None:
            run = max(runs, key=lambda r: float(gap[r].max()))
        lo, hi = int(run[0]), int(run[-1])
        pad = max(0.35 * (hi - lo), (SECTION_PAD_MM / mm) if mm else 0.04 * k, 6.0)
    else:
        lo = hi = i_at
        pad = (SECTION_SPAN_MM / 2.0 / mm) if mm else 0.12 * k
    lo, hi = max(int(lo - pad), 0), min(int(hi + pad), k - 1)
    if hi - lo < 8:
        lo, hi = max(0, i_at - 4), min(k - 1, i_at + 4)
    if at is not None and lo <= i_at <= hi:
        mark = i_at
    elif off[lo:hi + 1].any():
        mark = lo + int(np.argmax(gap[lo:hi + 1]))
    else:
        mark = (lo + hi) // 2
    return lo, hi, mark


def back_mean(tex: np.ndarray) -> np.ndarray:
    """The field's mean colour as the back of the retina takes it (:data:`WHOLE_BACK_MEAN`): of the texture, black
    left out (beyond the field). The web page works it out the same way (t_glaucoma.js ``backMean``)."""
    step = max(1, tex.shape[0] // 128)
    px = tex[step // 2::step, step // 2::step, :3].reshape(-1, 3).astype(np.float32)
    px = px[px.max(axis=1) > 10.0]
    return px.mean(axis=0) if len(px) else np.float32([90.0, 90.0, 90.0])


_BACK_KEPT: tuple = ()   # ((tex, H, depth_px, (gx, gy, colour)), …): what whole_back_texture reads of a surface that
                         # does not change as it turns — worked out once a surface, not once a picture (0.13.81)


def _back_parts(tex: np.ndarray, H: np.ndarray, depth_px: float) -> tuple:
    """The slopes (gx, gy) of the surface and the photo's colour as the back of the retina takes it — the parts of
    :func:`whole_back_texture` that do not depend on how the field is turned (the last two surfaces kept: the
    picture drawn in turn, from a thread or not)."""
    global _BACK_KEPT
    for t, h, d, parts in _BACK_KEPT:
        if t is tex and h is H and d == depth_px:
            return parts
    n = tex.shape[0]
    Hf = cv2.resize(H, (n, n), interpolation=cv2.INTER_CUBIC) if H.shape[0] != n else H
    z = cv2.GaussianBlur(Hf * depth_px, (0, 0), max(0.8, n / 256.0))
    gx = cv2.Sobel(z, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy = cv2.Sobel(z, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    c = tex[..., :3].astype(np.float32)
    c = c * (1.0 - WHOLE_BACK_MEAN) + back_mean(tex) * WHOLE_BACK_MEAN
    grey = c @ np.float32([0.299, 0.587, 0.114])
    c = c * (1.0 - WHOLE_BACK_GREY) + grey[..., None] * WHOLE_BACK_GREY
    parts = (gx, gy, c, np.sqrt(gx * gx + gy * gy + 1.0))
    _BACK_KEPT = ((tex, H, depth_px, parts),) + _BACK_KEPT[:1]
    return parts


def whole_back_texture(tex: np.ndarray, H: np.ndarray, depth_px: float, R: np.ndarray) -> np.ndarray:
    """The photo as the back of the retina shows it (float32, the texture's size): half-way to the field's mean
    colour, a little greyer (:data:`WHOLE_BACK`…), and darker the more the surface there turns away from the viewer —
    the slopes as :func:`shade` reads them. The web page's fragment shader does the same (t_glaucoma.js)."""
    gx, gy, c, norm = _back_parts(tex, H, depth_px)
    v = R[2]                                                     # towards the viewer, in the photo's frame
    facing = np.abs(float(v[2]) - gx * float(v[0]) - gy * float(v[1])) / norm
    return c * (WHOLE_BACK * (WHOLE_BACK_EDGE + (1.0 - WHOLE_BACK_EDGE) * facing))[..., None]


def _whole_back(tex: np.ndarray, H: np.ndarray, depth_px: float, yaw_deg: float, pitch_deg: float, out_px: int,
                zoom: float, perspective: float, rad: float):
    """The outside of the bowl as the turned view shows it: ``(rgb float32, cover 0…1)`` of the ``out_px`` picture,
    or None when none of it can be seen (facing). The field — the texture within ``rad`` pixels of its middle — is
    a shell, not the solid :func:`render` solves: a ray that passes under its near rim meets it from outside, at
    the first place the shell comes down to the ray. Solved row by row in :func:`render`'s frame (e along the
    rows): the shell at i is seen at f(i) = i + reach · h(i), and a ray at X below the rim's f meets it at the first
    i where f has come down to X."""
    n = tex.shape[0]
    R = rotation(yaw_deg, pitch_deg)
    A, d = R[:2, :2], R[:2, 2]
    Ainv = np.linalg.inv(A)
    e = Ainv @ d
    k = float(np.hypot(*e))
    Hf = cv2.resize(H, (n, n), interpolation=cv2.INTER_CUBIC) if H.shape[0] != n else H
    q = min(1.0, SOLVE_PX / n)
    m = max(8, int(round(n * q)))
    q = m / n
    reach = k * depth_px * q
    if reach * float(Hf.max() - Hf.min()) < 0.5:                 # (facing, or flat: no wall to see from outside)
        return None
    phi = math.atan2(e[1], e[0])
    cs, sn = math.cos(phi), math.sin(phi)
    Hq = cv2.resize(Hf, (m, m), interpolation=cv2.INTER_AREA) if m != n else Hf
    pad = int(math.ceil(reach)) + 3
    D = int(math.ceil(m * math.sqrt(2.0))) + 2 * pad
    cm, cc = (m - 1) / 2.0, (D - 1) / 2.0
    M1 = np.float64([[cs, sn, cc - cs * cm - sn * cm], [-sn, cs, cc + sn * cm - cs * cm]])
    Hrot = cv2.warpAffine(Hq, M1, (D, D), flags=cv2.INTER_LINEAR, borderValue=0.0)
    cols = np.arange(D, dtype=np.float64)
    X = cols[None, :]
    f = X + reach * Hrot.astype(np.float64)
    inside = np.hypot(X - cc, cols[:, None] - cc) <= rad * q     # the field's disc (turned about its middle: itself)
    low = np.minimum.accumulate(np.where(inside, f, 4.0 * D), axis=1)   # the lowest f so far along the row
    rows = cols[:, None] * (8.0 * D)
    idx = np.searchsorted((rows - low).ravel(), (rows - X).ravel(),     # the first i where it is down to X
                          side="left").reshape(D, D) - np.arange(D)[:, None] * D
    i1 = np.clip(idx, 1, D - 1)
    on = (idx >= 1) & (idx < D) & np.take_along_axis(inside, i1, axis=1)
    before = np.take_along_axis(inside, i1 - 1, axis=1)
    f0 = np.take_along_axis(f, i1 - 1, axis=1)
    f1 = np.take_along_axis(f, i1, axis=1)
    ok = on & before                                             # under the near rim: onto the shell from outside
    sx = i1 - 1 + np.clip((f0 - X) / np.maximum(f0 - f1, 1e-9), 0.0, 1.0)
    rim = on & ~before & (X - f1 < 1.5)                          # just over the rim: the rim itself (no gap between
    sx = np.where(rim, i1, sx)                                   # the outside and the inside the caller lays over it)
    ok |= rim
    okf = ok.astype(np.float32)
    # output pixel → the photo's plane → that frame (as render)
    ct, co = (n - 1) / 2.0, (out_px - 1) / 2.0
    s = out_px * zoom / n
    oy, ox = np.mgrid[0:out_px, 0:out_px].astype(np.float64)
    px, py = (ox - co) / s, (oy - co) / s
    if perspective > 0.0:
        zc = R[2, :2] @ Ainv
        near = (perspective * n) / np.maximum(perspective * n + zc[0] * px + zc[1] * py, 1e-6)
        px, py = px * near, py * near
    ux = Ainv[0, 0] * px + Ainv[0, 1] * py
    uy = Ainv[1, 0] * px + Ainv[1, 1] * py
    rx = (cc + q * (cs * ux + sn * uy)).astype(np.float32)
    ry = cc + q * (-sn * ux + cs * uy)
    ry32 = ry.astype(np.float32)
    cover = cv2.remap(okf, rx, ry32, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
    if float(cover.max()) <= 0.0:
        return None
    seen = cv2.remap((sx * ok).astype(np.float32), rx, ry32, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                     borderValue=0.0) / np.maximum(cover, 1e-6)  # (among the places that are the shell's only)
    qx, qy = (seen - cc) / q, (ry - cc) / q
    tx = (ct + cs * qx - sn * qy).astype(np.float32)
    ty = (ct + sn * qx + cs * qy).astype(np.float32)
    rgb = cv2.remap(whole_back_texture(tex, H, depth_px, R), tx, ty, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return rgb, cover[..., None]


def whole_render(tex: np.ndarray, H: np.ndarray, depth_px: float, yaw_deg: float = 0.0, pitch_deg: float = 0.0,
                 out_px: int | None = None, zoom: float = 0.86, background=(0, 0, 0), perspective: float = 0.0,
                 **kw) -> np.ndarray:
    """:func:`render` of the whole field (:func:`whole_surface`), cut at the field's edge as it is seen —
    the rows that only graze the high rim would smear it outwards. Beyond the rim on the near side, the outside of
    the bowl: the back of the retina (0.13.78 — :func:`whole_back_texture`)."""
    n = tex.shape[0]
    out_px = out_px or n
    img = render(tex, H, depth_px, yaw_deg, pitch_deg, out_px=out_px, zoom=zoom, background=background,
                 perspective=perspective, **kw)
    a = np.linspace(0.0, 2.0 * math.pi, 361)[:-1]
    c, rad = (n - 1) / 2.0, n / 2.0 - 0.5 - WHOLE_TRIM * n / WHOLE_PX     # (inside the rim's ragged rows)
    rim = np.stack([c + rad * np.cos(a), c + rad * np.sin(a)], axis=1)
    seen = project(rim, H, depth_px, yaw_deg, pitch_deg, n, out_px, zoom, perspective)
    mask = np.zeros((out_px, out_px), np.uint8)
    cv2.fillPoly(mask, [np.round(seen * 8).astype(np.int32)], 255, cv2.LINE_AA, shift=3)
    w = (mask.astype(np.float32) / 255.0)[..., None]
    bg = np.float32(background)
    back = _whole_back(tex, H, depth_px, yaw_deg, pitch_deg, out_px, zoom, perspective, rad)
    under = bg if back is None else back[0] * back[1] + bg * (1.0 - back[1])
    return (img.astype(np.float32) * w + under * (1.0 - w)).astype(np.uint8)


def whole_anaglyph(tex: np.ndarray, H: np.ndarray, depth_px: float, yaw_deg: float, pitch_deg: float,
                   eye_deg: float = 3.0, **kw) -> np.ndarray:
    """:func:`anaglyph` of the whole field."""
    left = whole_render(tex, H, depth_px, yaw_deg - eye_deg, pitch_deg, **kw)
    right = whole_render(tex, H, depth_px, yaw_deg + eye_deg, pitch_deg, **kw)
    return G.anaglyph(left, right)

# -- the nerve behind the disc (a picture to explain with) ----------------------------------------
FIBRE_MAX = 300          # strands at most
FIBRE_STEP = 0.045       # a step over the retina, of half the picture
FIBRE_STEPS = 44
FIELD_MIN = 0.2          # the photo's stripes: less sure of their direction than this is not read
BUNDLE = 0.56            # the bundle's width against the disc's
STRAND_RGB = (255, 242, 200)
READ_RGB = (95, 240, 192)        # a stretch whose direction was read off the photo
HALO_RGB = (34, 20, 12)          # 0.13.57: the dark rim under a strand and a signal — seen on a pale or orange fundus
_GOLDEN = 0.6180339887


def _seeds() -> np.ndarray:
    """The strands' fixed traits, (FIBRE_MAX, 6): angle round the disc, the rim it needs, place in
    the bundle, place across the rim, phase, speed. Any first part of them is spread evenly."""
    rng = np.random.default_rng(11)
    i = np.arange(FIBRE_MAX)
    a = ((i * _GOLDEN + rng.random(FIBRE_MAX) * 0.004) % 1.0) * 2.0 * math.pi
    return np.stack([a, rng.random(FIBRE_MAX), 0.25 + 0.75 * np.sqrt(rng.random(FIBRE_MAX)), rng.random(FIBRE_MAX),
                     rng.random(FIBRE_MAX) * 2.0 * math.pi, 0.16 + 0.12 * rng.random(FIBRE_MAX)], axis=1)


SEEDS = _seeds()


def _wrap(a: float) -> float:
    return math.atan2(math.sin(a), math.cos(a))


def fibre_field(tex: np.ndarray, disc_frac: float, m: int = 128) -> np.ndarray:
    """The direction of the nerve fibre layer's stripes in a disc-centred photo, as (``m``, ``m``, 2):
    (cos 2θ, sin 2θ) · confidence, θ the direction along the stripes (mod 180°), confidence 0…1.

    Green channel with the vessels taken out, the fine stripes kept, and the direction they agree
    on around each place (a structure tensor). Sure only where stripes are seen: mostly in the
    arching bundles above and below the disc of a sharp photo, hardly anywhere in a wide one."""
    n = tex.shape[0]
    k = max(disc_frac * n / 2.0, 4.0) / 86.0                    # (the sizes below are for a disc 172 px across)
    out = np.zeros((m, m, 2), np.float32)
    fov = (tex.sum(axis=2) > 60).astype(np.uint8)
    e = 2 * max(1, int(round(12 * k))) + 1
    fov = cv2.erode(fov, np.ones((e, e), np.uint8))
    if not fov.any():
        return out
    cl = cv2.createCLAHE(3.0, (8, 8)).apply(np.ascontiguousarray(tex[..., 1]))
    hk = 2 * max(2, int(round(8 * k))) + 1
    hat = cv2.morphologyEx(cl, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (hk, hk)))
    lo, top = np.percentile(hat[fov > 0], (86, 99.5))
    ves = (hat > max(float(lo), 0.25 * float(top))).astype(np.uint8)      # (a vessel is dark, a stripe faint)
    dk = 2 * max(1, int(round(3 * k))) + 1
    ves = cv2.dilate(ves, np.ones((dk, dk), np.uint8))
    flat = cv2.inpaint(cl, ves, max(3.0, 7.0 * k), cv2.INPAINT_TELEA).astype(np.float32)
    bp = cv2.GaussianBlur(flat, (0, 0), 1.5 * k) - cv2.GaussianBlur(flat, (0, 0), 5.0 * k)
    gx = cv2.Sobel(bp, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(bp, cv2.CV_32F, 0, 1, ksize=3)
    wk = 2 * max(2, int(round(6 * k))) + 1                     # (a vessel's shoulder runs along it: not a stripe)
    near = cv2.dilate(ves, np.ones((wk, wk), np.uint8))
    w = ((near == 0) & (fov > 0) & (_radius(n, disc_frac) > 1.2)).astype(np.float32)
    s = 16.0 * k
    ws = cv2.GaussianBlur(w, (0, 0), s)

    def mean(a):
        return cv2.GaussianBlur(a * w, (0, 0), s) / np.maximum(ws, 1e-3)
    jxx, jyy, jxy = mean(gx * gx), mean(gy * gy), mean(gx * gy)
    coh = np.sqrt((jxx - jyy) ** 2 + 4.0 * jxy ** 2) / np.maximum(jxx + jyy, 1e-6)
    coh = coh * np.clip((ws - 0.3) * 3.0, 0.0, 1.0)           # (little but vessels around: not to be read)
    a2 = np.arctan2(2.0 * jxy, jxx - jyy) + math.pi           # twice the direction along the stripes
    out[..., 0] = cv2.resize(np.cos(a2) * coh, (m, m), interpolation=cv2.INTER_AREA)
    out[..., 1] = cv2.resize(np.sin(a2) * coh, (m, m), interpolation=cv2.INTER_AREA)
    return out


def _spline(pts: np.ndarray, k: int) -> np.ndarray:
    """``k`` points along the smooth curve through ``pts`` (Catmull–Rom)."""
    p = np.vstack([pts[:1], pts, pts[-1:]])
    u = np.linspace(0.0, len(pts) - 1.0, k)
    i = np.minimum(u.astype(int), len(pts) - 2)
    t = (u - i)[:, None]
    p0, p1, p2, p3 = p[i], p[i + 1], p[i + 2], p[i + 3]
    return 0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (3 * (p1 - p2) + p3 - p0) * t ** 3)


def _mean_radius(e: dict) -> float:
    """The radius of the circle as large as the outline."""
    return math.sqrt(G.area(e) / math.pi)


def fibre_paths(disc: dict, cup: dict, H: np.ndarray, depth_px: float, n: int = TEX_PX, count: int = 150,
                temporal: float = math.pi, field: np.ndarray | None = None, mask: np.ndarray | None = None) -> list:
    """The strands of the nerve for a disc and cup outline (texture pixels of an ``n``² picture) on
    the surface ``H``: each ``{"retina": (k, 2) x, y from far out to the rim, "read": (k,) bool —
    direction read off the photo there, "behind": (j, 3) x, y, z from the rim down and out behind
    (z in pixels, towards the viewer), "seed": its row of SEEDS}``.

    A strand leaves the rim at its angle: straight on the nasal side, arching towards ``temporal``
    (the direction of the macula from the disc, radians, y down) elsewhere, and along the stripes
    of ``field`` (:func:`fibre_field`) where they are sure. It is drawn only while the rim that way
    is wide enough — the thinner the rim, the fewer strands. ``mask`` (``n``², bool): where the
    photo is; a strand ends at its edge."""
    half = n / 2.0
    hq = H.shape[0]
    fm = field.shape[0] if field is not None else 0

    def h_at(x, y):
        return float(H[int(np.clip(round(y * (hq - 1) / (n - 1)), 0, hq - 1)),
                       int(np.clip(round(x * (hq - 1) / (n - 1)), 0, hq - 1))])

    dcx, dcy = G.centre(disc)                                   # (any outline: an ellipse, the C/D tab's 8 points …)
    lines = {id(disc): G.curve(disc), id(cup): G.curve(cup)}

    def at(e, a):                                               # where the ray from the disc's middle leaves ``e``
        r = G.reach(lines[id(e)], (dcx, dcy), a)
        return dcx + r * math.cos(a), dcy + r * math.sin(a)
    rad = _mean_radius(disc)
    z_l = -depth_px - 0.09 * half                               # the lamina: under the cup's floor
    length, step = 1.0 * half, FIBRE_STEP * half
    nasal = temporal + math.pi

    def axis(t):
        return (dcx + 0.34 * half * t * t * math.cos(nasal), dcy + 0.05 * half * t * t, z_l - length * t)
    out = []
    for seed in SEEDS[:int(np.clip(count, 0, FIBRE_MAX))]:
        a, need, rho, across, phase, _speed = (float(v) for v in seed)
        pd, pc = at(disc, a), at(cup, a)
        rd = math.hypot(pd[0] - dcx, pd[1] - dcy)
        rc = math.hypot(pc[0] - dcx, pc[1] - dcy)
        if max(0.0, 1.0 - rc / max(rd, 1e-6)) < 0.06 + need * 0.5:      # the rim's share of the radius this way
            continue
        mix = 0.3 + 0.5 * across
        sx, sy = pc[0] + (pd[0] - pc[0]) * mix, pc[1] + (pd[1] - pc[1]) * mix
        # over the retina, outwards from the rim
        th, x, y = _wrap(a), sx, sy
        arch = min(1.0, max(0.0, (abs(_wrap(a - nasal)) - 0.7) / 0.5))
        pts, read = [], []
        for i in range(FIBRE_STEPS):
            if not (2 <= x <= n - 3 and 2 <= y <= n - 3) or (mask is not None and not mask[int(y), int(x)]):
                break
            pts.append((x, y))
            th += 1.25 * arch * math.sin(temporal - th) * FIBRE_STEP + 0.012 * math.sin(i * 0.5 + phase)
            hit = False
            if fm:
                fx, fy = field[int(np.clip(round(y * (fm - 1) / (n - 1)), 0, fm - 1)),
                               int(np.clip(round(x * (fm - 1) / (n - 1)), 0, fm - 1))]
                if math.hypot(fx, fy) > FIELD_MIN:
                    d = _wrap(0.5 * math.atan2(fy, fx) - th)
                    if abs(d) > math.pi / 2:                     # (a direction mod 180°: the way the strand runs)
                        d = _wrap(d + math.pi)
                    if abs(d) < 0.9:
                        th += d * 0.6
                        hit = True
            read.append(hit)
            x += math.cos(th) * step
            y += math.sin(th) * step
        # from the rim down to the lamina and out behind
        h0 = h_at(sx, sy) * depth_px
        tx, ty = dcx + math.cos(a) * rad * BUNDLE * rho, dcy + math.sin(a) * rad * BUNDLE * rho
        ctl = [(sx, sy, h0), (sx + (tx - sx) * 0.35, sy + (ty - sy) * 0.35, min(h0, 0.0) * 0.5 + z_l * 0.55), (tx, ty, z_l)]
        for t in (0.1, 0.28, 0.5, 0.75, 1.0):
            b = a + 0.22 * math.sin(t * 3.0 + phase)
            r = rad * rho * BUNDLE * (1.0 + 0.3 * min(1.0, t * 5.0))
            ox, oy, oz = axis(t)
            ctl.append((ox + math.cos(b) * r, oy + math.sin(b) * r, oz))
        out.append({"retina": np.float32(pts[::-1]).reshape(-1, 2), "read": np.array(read[::-1], bool),
                    "behind": _spline(np.float64(ctl), 28).astype(np.float32), "seed": seed})
    return out


def read_share(paths: list) -> float:
    """The part of the strands' way over the retina whose direction was read off the photo (0…1)."""
    total = sum(len(p["read"]) for p in paths)
    return sum(int(p["read"].sum()) for p in paths) / total if total else 0.0


def fibres_on_texture(tex: np.ndarray, paths: list) -> np.ndarray:
    """The photo with the strands over the retina drawn on it: fainter far out, bright at the disc;
    the stretches read off the photo in their own colour. 0.13.57: each strand lies in a dark rim
    (:data:`HALO_RGB`) a little wider than itself, and is a little wider and stronger than before — a
    thin pale line on an orange fundus was hard to see; the rim makes it read on any background."""
    n = tex.shape[0]
    alpha = np.zeros((n, n), np.uint8)
    halo = np.zeros((n, n), np.uint8)
    col = np.empty((n, n, 3), np.uint8)
    col[:] = STRAND_RGB
    w = max(2, int(round(n / 400)))
    for p in paths:
        pts = p["retina"]
        k = len(pts)
        if k < 2:
            continue
        q = np.round(pts * 8).astype(np.int32)
        for lo, hi, a in ((0, k // 3 + 1, 120), (k // 3, 2 * k // 3 + 1, 175), (2 * k // 3, k, 235)):
            if hi - lo >= 2:
                cv2.polylines(halo, [q[lo:hi]], False, int(a * 0.7), w + 3, cv2.LINE_AA, shift=3)
                cv2.polylines(alpha, [q[lo:hi]], False, a, w, cv2.LINE_AA, shift=3)
        run = []
        for i in range(k + 1):                                   # the stretches read off the photo
            if i < k and p["read"][i]:
                run.append(q[i])
                continue
            if len(run) >= 3:
                cv2.polylines(col, [np.int32(run)], False, READ_RGB, w + 2, cv2.LINE_8, shift=3)
                cv2.polylines(halo, [np.int32(run)], False, 165, w + 3, cv2.LINE_AA, shift=3)
                cv2.polylines(alpha, [np.int32(run)], False, 235, w, cv2.LINE_AA, shift=3)
            run = []
    out = tex.astype(np.float32)
    h = (halo.astype(np.float32) / 255.0)[..., None]             # the rim first, the strand over it
    out = out * (1.0 - h) + np.float32(HALO_RGB) * h
    a = (alpha.astype(np.float32) / 255.0)[..., None]
    return (out * (1.0 - a) + col.astype(np.float32) * a).astype(np.uint8)


def pulses(paths: list, t: float, on_retina: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """Where each strand's signal is at time ``t`` (seconds): on its way over the retina, (k, 2)
    x, y, or behind the disc, (j, 3) x, y, z."""
    flat, deep = [], []
    for p in paths:
        head = len(p["retina"]) if on_retina else 0
        total = head + len(p["behind"])
        s = ((t * p["seed"][5] * 0.7 + p["seed"][1]) % 1.0) * (total - 4)
        i = int(s)
        f = s - i
        if i + 1 < head:
            flat.append(p["retina"][i] * (1 - f) + p["retina"][i + 1] * f)
        else:
            j = min(max(i - head, 0), len(p["behind"]) - 2)
            deep.append(p["behind"][j] * (1 - f) + p["behind"][j + 1] * f)
    return np.float32(flat).reshape(-1, 2), np.float32(deep).reshape(-1, 3)


WAVE_S = 5.0             # 빛 → 신호 (0.13.57): one round — the light on the retina, then the signal out the nerve
WAVE_TAIL = 3            # fainter dots behind the head of a signal
_LIT: dict = {}          # (the falloff of the light over the picture, by its side)


def light_wave(t: float) -> tuple[float, float | None]:
    """빛 → 신호 at time ``t`` (seconds): how bright the light on the retina is (0…1), and where the signal
    is on its way — 0 far out on the retina … 1 the end of the nerve — or None before it has left.
    A round (:data:`WAVE_S`): the light comes (0 … 0.1 of it), the signal leaves as it fades (0.1 … 0.3),
    and is out of the nerve by 0.95; then it starts again."""
    u = (t % WAVE_S) / WAVE_S
    if u < 0.1:
        flash = u / 0.1
    elif u < 0.3:
        flash = 1.0 - (u - 0.1) / 0.2
    else:
        flash = 0.0
    s = None if u < 0.1 else min(1.0, (u - 0.1) / 0.85)
    return flash * flash * (3.0 - 2.0 * flash), s


def wave_pulses(paths: list, t: float, on_retina: bool = True) -> tuple[np.ndarray, np.ndarray, float]:
    """빛 → 신호: the signals of every strand at time ``t`` — all at the same place on their way, a head
    and :data:`WAVE_TAIL` fainter dots behind it — as (k, 3) x, y, weight on the retina and (j, 4) x, y, z,
    weight behind the disc (weight 1 = a head, less behind it), and how bright the light on the retina
    is (0…1). Without ``on_retina`` the way is the part behind the disc alone (as :func:`pulses`)."""
    flash, s = light_wave(t)
    flat, deep = [], []
    if s is not None:
        for p in paths:
            retina = p["retina"] if on_retina else p["retina"][:0]
            head, behind = len(retina), p["behind"]
            total = head + len(behind)
            if total < 2:
                continue
            for d in range(WAVE_TAIL + 1):
                sd = s - 0.035 * d
                if sd < 0.0:
                    break
                pos = sd * (total - 1)
                i, f = int(pos), pos - int(pos)
                k = 1.0 - d / (WAVE_TAIL + 1.0)
                if i + 1 < head:
                    x, y = retina[i] * (1 - f) + retina[i + 1] * f
                    flat.append((x, y, k))
                elif len(behind) >= 2:
                    j = min(max(i - head, 0), len(behind) - 2)
                    x, y, z = behind[j] * (1 - f) + behind[j + 1] * f
                    deep.append((x, y, z, k))
    return np.float32(flat).reshape(-1, 3), np.float32(deep).reshape(-1, 4), flash


def lit(tex: np.ndarray, flash: float) -> np.ndarray:
    """The photo under the light (빛 → 신호): brighter by ``flash`` (0…1), most in the middle of the picture."""
    if flash <= 0.0:
        return tex
    n = tex.shape[0]
    fall = _LIT.get(n)
    if fall is None:
        yy, xx = np.mgrid[0:n, 0:n]
        r = np.hypot(xx - (n - 1) / 2.0, yy - (n - 1) / 2.0) / (n / 2.0)
        fall = _LIT[n] = np.clip(1.15 - 0.6 * r, 0.3, 1.0).astype(np.float32)[..., None]
    a = 0.5 * float(flash) * fall
    return (tex.astype(np.float32) * (1.0 - a) + 255.0 * a).astype(np.uint8)


def fibres_behind(paths: list, disc: dict, depth_px: float, n: int = TEX_PX, dots: np.ndarray | None = None) -> dict:
    """What :func:`render` draws under the sheet: the strands from the rim out behind, the ring of
    the lamina they pass, and the signals on them (``dots``, (j, 3))."""
    (cx, cy), rad = G.centre(disc), _mean_radius(disc)
    a = np.linspace(0.0, 2.0 * math.pi, 49)
    ring = np.stack([cx + np.cos(a) * rad * BUNDLE * 1.1, cy + np.sin(a) * rad * BUNDLE * 1.1,
                     np.full(49, -depth_px - 0.09 * n / 2.0)], axis=1).astype(np.float32)
    return {"lines": [p["behind"] for p in paths], "ring": ring,
            "dots": dots if dots is not None else np.zeros((0, 3), np.float32)}


_FADE = np.float32([(255, 242, 196), (241, 223, 174), (185, 154, 106), (58, 44, 32), (0, 0, 0)])   # along a strand


def _draw_behind(img: np.ndarray, behind: dict, R: np.ndarray, n: int, out_px: int, zoom: float,
                 perspective: float = 0.0) -> None:
    """Draw the nerve into ``img`` as :func:`render` sees it: farther strands first."""
    ct, co, s = (n - 1) / 2.0, (out_px - 1) / 2.0, out_px * zoom / n
    A, d = R[:2, :2], R[:2, 2]

    def screen(p):                                              # (k, 3) → (k, 2) pixels, and how near each is
        xy = (p[:, :2] - ct) @ A.T + p[:, 2:3] * d[None, :]
        near = (p[:, :2] - ct) @ R[2, :2] + p[:, 2] * R[2, 2]
        if perspective > 0.0:                                   # (the camera of :func:`render`: nearer is larger)
            xy = xy * (perspective * n / np.maximum(perspective * n - near, 1e-6))[:, None]
        return co + s * xy, near
    w = max(2, int(round(out_px / 400)))                        # (0.13.57: as the strands on the retina)
    lines = []
    for p in behind.get("lines", ()):
        q, near = screen(p)
        lines.append((float(near.mean()), q))
    ring = behind.get("ring")
    if ring is not None and len(ring):
        cv2.polylines(img, [np.round(screen(ring)[0] * 8).astype(np.int32)], True, (150, 156, 166), w + 1, cv2.LINE_AA, shift=3)
    stops = (0.0, 0.6, 0.86, 0.96, 1.0)
    for _, q in sorted(lines, key=lambda v: v[0]):
        k = len(q)
        qi = np.round(q * 8).astype(np.int32)
        cv2.polylines(img, [qi], False, HALO_RGB, w + 3, cv2.LINE_AA, shift=3)    # its dark rim (seen through the sheet)
        for lo in range(0, k - 1, 4):
            t = (lo + 2) / (k - 1)
            c = [float(np.interp(t, stops, _FADE[:, ch])) for ch in range(3)]
            cv2.polylines(img, [qi[lo:lo + 5]], False, c, w, cv2.LINE_AA, shift=3)
    dots = behind.get("dots")
    if dots is not None and len(dots):
        dots = np.asarray(dots, np.float32)
        weight = dots[:, 3] if dots.shape[1] > 3 else np.ones(len(dots), np.float32)   # (빛 → 신호: a head and its tail)
        for (x, y), k in zip(np.round(screen(dots[:, :3])[0] * 8).astype(np.int32), weight):
            r = (w + 1) * (0.55 + 0.45 * float(k))
            cv2.circle(img, (int(x), int(y)), int(round((r + 2) * 8)), HALO_RGB, -1, cv2.LINE_AA, shift=3)
            cv2.circle(img, (int(x), int(y)), int(round(r * 8)), tuple(int(c * (0.5 + 0.5 * float(k))) for c in (255, 250, 215)),
                       -1, cv2.LINE_AA, shift=3)
