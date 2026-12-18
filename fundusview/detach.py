"""망막박리 (추정): where the retina in a photo is detached and how high it stands there, for the 3D eye.

A photo shows no height: this is an estimate, made for explaining (labelled 추정 · 참고용 where shown).
The detached part is a mask on the analysis grid of the photo (every ``step``-th pixel) — suggested
from the photo (:func:`suggest`: a model fitted on photos of detached retinas says whether the photo
shows a detachment and where — ``rdnet.py``, 0.13.71; before, the pale, grey part of the fundus, which a
normal photo has too: the bright middle round the disc) or painted by hand
(:func:`brush`). The height over it (:func:`estimate`) follows what a detachment looks like (0.13.88: the
shape of the detachment in the photo, no longer a smooth dome over the range):

* it bulges as a membrane held at its edge with fluid under it (:func:`membrane`) — steep where it leaves
  the attached retina, highest where it is widest, smooth everywhere (no crease down its middle, as a
  distance from the edge had) — and is held at the ora serrata;
* it stands higher where the photo is paler and less red (more fluid under it: the white of a bullous one);
* its folds are those of the photo: the bright reflexes on the crests of a corrugated detachment (a white
  top-hat — the dark vessels on it are not taken for valleys) and its broader undulation.

The 3D eye lifts its relief sheet by it (``relief.sheet_meshes``), open at the tears, the bare bed
under it. The mask and the tears stay with the photo (``images.meta_json["rd"]``). The web page
(``web3d/app.js``) does the same in the same way.
"""
from __future__ import annotations

import base64
import math
import zlib
from dataclasses import dataclass, field

import numpy as np

from . import imaging, rdnet, relief

MAX_LIFT = 0.42         # 높이 100: the highest place in eye radii (≈ 5 mm)
EYE_RADIUS_MM = 12.0
BULGE = 0.65            # the membrane's height to this power: fuller than a pressed membrane's (a large
                        # detachment is not all crown and a narrow arm of it not flat)
OWN = 0.6               # a separate part's bulge: this much by its own highest place, the rest by the highest of all
PALE = 0.45             # how much of the height the photo's paleness decides
FOLD = 0.35             # the folds of the photo, of the height where they are
FOLD_DEG = 1.0          # … a crest's half-width (the white top-hat's radius)
BEYOND = 0.15           # the detachment goes on beyond the picture's edge this far (of the image circle's radius)
TEAR_DEG = 3.2          # a tear's radius
BRUSH = 0.075           # the brush's radius, of the image circle's
MIN_AREA = 0.012        # a patch smaller than this share of the image circle is no detachment
Z = 3.2                 # how pale (robust z, paleness and loss of red summed) counted as detached (to 0.13.70)
KEPT_V = 2              # a range kept with a photo from 0.13.71 on says so ("v") …
SAME = 0.995            # … one without it that overlaps the photo's pale part this much (IoU) is 0.13.68's own guess
SOFT = 0.40             # the lifted retina's normals, turned this far back to the sphere's (lit gently — but
                        # its folds still shaded: 0.62 to 0.13.87, when it had none to show)
CLOCK_MIN = 0.12        # of an hour's sector detached: that hour counts
MAX_TEARS = 6


@dataclass
class Grid:
    """The photo on the analysis grid: its brightness and how red it is, and the image circle there."""
    lum: np.ndarray
    red: np.ndarray
    step: float
    cx: float
    cy: float
    R: float
    ppd: float                      # pixels of the grid per degree, near the centre
    disc: tuple | None = None       # (x, y) on the grid
    fovea: tuple | None = None
    src: tuple | None = None        # (rgb, circle, tmax_deg): the photo itself, for 자동으로 찾기 (rdnet.find)
    memo: dict = field(default_factory=dict, repr=False, compare=False)   # what is the photo's alone (paleness,
                                                                          # its folds): worked out once a grid

    @property
    def shape(self):
        return self.lum.shape

    def inside(self, k: float = 1.0) -> np.ndarray:
        h, w = self.shape
        yy, xx = np.mgrid[0:h, 0:w]
        return (xx - self.cx) ** 2 + (yy - self.cy) ** 2 <= (k * self.R) ** 2


def grid(rgb: np.ndarray, circle, tmax_deg: float, disc=None, fovea=None) -> Grid:
    small, step = imaging._downsample(rgb, relief.ANALYSIS_SIDE)
    s = small[..., :3].astype(np.float32)
    lum = s[..., 0] * 0.299 + s[..., 1] * 0.587 + s[..., 2] * 0.114
    red = s[..., 0] / (s.sum(axis=2) + 1.0)
    cx, cy, R = (float(v) / step for v in circle)
    return Grid(lum, red, float(step), cx, cy, R, R / max(float(tmax_deg), 1.0),
                None if disc is None else (disc[0] / step, disc[1] / step),
                None if fovea is None else (fovea[0] / step, fovea[1] / step),
                (rgb, tuple(float(v) for v in circle), float(tmax_deg)))


def _disc_zone(g: Grid) -> np.ndarray:
    """Round the optic disc (pale itself): not looked at."""
    h, w = g.shape
    if g.disc is None:
        return np.zeros((h, w), bool)
    yy, xx = np.mgrid[0:h, 0:w]
    return np.hypot(xx - g.disc[0], yy - g.disc[1]) < 2.0 * relief.DISC_R_DEG * g.ppd


def paleness(g: Grid) -> np.ndarray:
    """How pale and how little red each place is against the rest of the fundus (robust z, summed; ≥ 0)."""
    if "pale" not in g.memo:
        g.memo["pale"] = _paleness(g)
    return g.memo["pale"]


def _paleness(g: Grid) -> np.ndarray:
    sg = max(1.5, 1.2 * g.ppd)
    L, Rf = imaging.gaussian_blur(g.lum, sg), imaging.gaussian_blur(g.red, sg)
    disc = _disc_zone(g)
    ref = g.inside(0.93) & (g.lum >= 22) & ~disc
    out = np.zeros(g.shape, np.float32)
    if int(ref.sum()) < 100:
        return out
    mL, mR = float(np.median(L[ref])), float(np.median(Rf[ref]))
    sL = max(4.0, 1.48 * float(np.median(np.abs(L[ref] - mL))))
    sR = max(0.012, 1.48 * float(np.median(np.abs(Rf[ref] - mR))))
    z = np.maximum(0.0, (L - mL) / sL) + np.maximum(0.0, (mR - Rf) / sR)
    ok = g.inside(0.985) & ~disc
    out[ok] = z[ok]
    return out


def suggest(g: Grid) -> np.ndarray | None:
    """자동으로 찾기: the detached part of the photo as one or more large patches (a mask of 0 / 1) — or None
    where the photo shows no detachment. 0.13.71: what a model fitted on photos of detached retinas says
    (``rdnet.find``: first whether the photo shows one at all, then where) — a suggestion to correct by
    hand. (Before: the part paler and less red than the rest, :func:`paleness` — on a normal photo the
    bright middle.)"""
    import cv2
    if g.src is None:
        return None
    rgb, circle, tmax = g.src
    fovea = None if g.fovea is None else (g.fovea[0] * g.step, g.fovea[1] * g.step)
    disc = None if g.disc is None else (g.disc[0] * g.step, g.disc[1] * g.step,
                                        2.0 * relief.DISC_R_DEG * g.ppd * g.step)
    found = rdnet.find(rgb, circle, tmax, centre=fovea, avoid=disc)
    if found is None:
        return None
    mask = found.on_grid(g.shape, g.step)
    mask[~(g.inside(0.985) & ~_disc_zone(g))] = 0.0
    n, labels, stats, _ = cv2.connectedComponentsWithStats((mask > 0.5).astype(np.uint8), connectivity=4)
    keep = MIN_AREA * math.pi * g.R * g.R
    mask = np.zeros(g.shape, np.float32)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= keep:
            mask[labels == i] = 1.0
    if not mask.any():
        return None
    # a place inside it that the model passed over (a tear's bare bed, a vessel) is detached too: holes are filled
    n, labels = cv2.connectedComponents((mask < 0.5).astype(np.uint8), connectivity=4)
    outer = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    mask[(mask < 0.5) & ~np.isin(labels, outer)] = 1.0
    return mask


def finder_problem() -> str:
    """Why 자동으로 찾기 cannot look ("" when it can): the model's file missing, or not read by this OpenCV."""
    return rdnet.problem()


def pale_patches(g: Grid) -> np.ndarray | None:
    """The part of the fundus paler and less red than the rest, as large patches (a mask of 0 / 1; None:
    no such part) — what 자동으로 찾기 took for the detachment up to 0.13.70. Not a detachment finder (a
    normal photo's bright middle is such a part too): kept for the made-up detachment of the demo photo
    (``demo.paint_detachment``), which the tests take their range from, and the one-file web preview."""
    import cv2
    b = (paleness(g) > Z).astype(np.float32)
    r = int(np.clip(round(1.2 * g.ppd), 1, 6))
    b = relief._rank_filter(relief._rank_filter(b, r, np.minimum), r, np.maximum)    # opened: specks go
    b = relief._rank_filter(relief._rank_filter(b, r, np.maximum), r, np.minimum)    # closed: vessels stay in
    n, labels, stats, _ = cv2.connectedComponentsWithStats((b > 0.5).astype(np.uint8), connectivity=4)
    keep = MIN_AREA * math.pi * g.R * g.R
    mask = np.zeros(g.shape, np.float32)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= keep:
            mask[labels == i] = 1.0
    if not mask.any():
        return None
    n, labels = cv2.connectedComponents((mask < 0.5).astype(np.uint8), connectivity=4)
    outer = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    mask[(mask < 0.5) & ~np.isin(labels, outer)] = 1.0
    return mask


def brush(mask: np.ndarray, g: Grid, x: float, y: float, erase: bool = False) -> None:
    """범위 그리기 · 지우개: a round brush at the photo's pixel (x, y), within the image circle."""
    h, w = mask.shape
    yy, xx = np.mgrid[0:h, 0:w]
    dab = ((xx - x / g.step) ** 2 + (yy - y / g.step) ** 2 <= (BRUSH * g.R) ** 2) & g.inside()
    mask[dab] = 0.0 if erase else 1.0


@dataclass
class Info:
    """What is said of the detachment (all of it estimated)."""
    hours: int = 0                   # how many clock hours it covers
    clock: str = ""                  # "9시–12시"
    macula: str | None = None        # "on" · "off" · None (no fovea known)
    top: float = 0.0                 # the highest place, 0…1 (× amount × MAX_LIFT eye radii)
    share: float = 0.0               # of the photographed fundus
    tears: list = field(default_factory=list)    # [(hour, mm from the fovea or None), …]

    def text(self, amount: float) -> str:
        parts = [f"범위 {self.clock or '작음'}" + (f" ({self.hours}시간 · 안저의 {round(self.share * 100)} %)" if self.hours else "")]
        parts.append({"off": "황반 떨어짐", "on": "황반 붙음"}.get(self.macula, "황반 위치 모름"))
        parts.append(f"가장 높은 곳 약 {self.top * amount * MAX_LIFT * EYE_RADIUS_MM:.1f} mm")
        for hour, mm in self.tears:
            parts.append(f"열공 {hour}시" + (f" (황반에서 {mm:.0f} mm)" if mm is not None else ""))
        return " · ".join(parts) + " — 추정 · 참고용"


def _hour(dx, dy):
    """The clock hour of (dx, dy) from the middle, as the examiner sees the fundus: 12 up, 3 at the right."""
    return np.mod(np.round(np.degrees(np.arctan2(dx, -dy)) / 30.0), 12).astype(np.int64)


def clock(mask: np.ndarray, g: Grid) -> tuple[int, str]:
    """The hours the detachment covers, counted round the fovea (else the middle of the picture)."""
    h, w = mask.shape
    ox, oy = g.fovea if g.fovea is not None else (g.cx, g.cy)
    yy, xx = np.mgrid[0:h, 0:w]
    ok = g.inside() & (np.hypot(xx - ox, yy - oy) >= 0.12 * g.R)
    hr = _hour(xx - ox, yy - oy)
    every = np.bincount(hr[ok], minlength=12).astype(np.float64)
    on = np.bincount(hr[ok & (mask > 0.5)], minlength=12).astype(np.float64)
    hit = (every > 0) & (on / np.maximum(every, 1.0) > CLOCK_MIN)
    n = int(hit.sum())
    name = lambda i: f"{12 if i == 0 else i}시"   # noqa: E731
    if n == 0:
        return 0, ""
    if n == 12:
        return 12, "전체 (12시간)"
    runs = []
    for i in range(12):
        if not hit[i] or hit[(i + 11) % 12]:
            continue
        j = i
        while hit[(j + 1) % 12]:
            j = (j + 1) % 12
        runs.append(name(i) if i == j else f"{name(i)}–{name(j)}")
    return n, " · ".join(runs)


@dataclass
class Estimate:
    D: np.ndarray        # the height, 0…1
    G: np.ndarray        # 박리 진행: when each place comes off, 0 (first) … 1
    step: float
    info: Info


MEMBRANE_SIDE = 160     # the membrane is worked out on a grid this wide (it is smooth: the folds come after)


def membrane(free: np.ndarray, iters: int = 90) -> np.ndarray:
    """How a membrane held where ``free`` is False bulges under even pressure: Δu = −1 where ``free``,
    u = 0 elsewhere (the array's own edge: free — the membrane goes on). Smooth, steepest at its hold, highest
    where the free part is widest. Worked out coarse to fine (Jacobi iterations on each level, started from
    the level below), on a grid at most ``MEMBRANE_SIDE`` wide; in units of the grid's pixels squared."""
    import cv2
    h, w = free.shape
    top = max(1.0, max(h, w) / float(MEMBRANE_SIDE))
    levels = [top]
    while max(h, w) / levels[-1] > 24:
        levels.append(levels[-1] * 2.0)
    k = np.float32([[0.0, 0.25, 0.0], [0.25, 0.0, 0.25], [0.0, 0.25, 0.0]])
    u = None
    f = free.astype(np.float32)
    for s in reversed(levels):
        hh, ww = max(3, int(round(h / s))), max(3, int(round(w / s)))
        hold = cv2.resize(f, (ww, hh), interpolation=cv2.INTER_AREA) < 0.5
        load = np.float32(0.25 * (h / hh) * (w / ww))           # (a pixel of this level, in the grid's pixels²)
        u = np.zeros((hh, ww), np.float32) if u is None else cv2.resize(u, (ww, hh), interpolation=cv2.INTER_LINEAR)
        u[hold] = 0.0
        for _ in range(iters):
            u = cv2.filter2D(u, -1, k, borderType=cv2.BORDER_REPLICATE) + load
            u[hold] = 0.0
    return cv2.resize(u, (w, h), interpolation=cv2.INTER_LINEAR)


def _bulge(det: np.ndarray, g: Grid) -> np.ndarray:
    """The detachment's shape without its folds, 0 … 1: the membrane over each part of it, held by the attached
    retina in the picture (beyond the picture's edge the detachment goes on a little), a fuller shape of it
    (``BULGE``), each part by its own highest place and the highest of all (``OWN``)."""
    import cv2
    inside = g.inside()
    near = cv2.distanceTransform((~det).astype(np.uint8), cv2.DIST_L2, 3) <= BEYOND * g.R
    free = (det | (~inside & near)) & g.inside(1.0 + BEYOND)      # (a detachment with no attached retina in
                                                                   # the picture: held beyond its edge)
    u = np.maximum(membrane(free), 0.0) * det
    top = float(u.max())
    if top <= 0.0:
        return np.zeros(det.shape, np.float32)
    n, labels = cv2.connectedComponents(det.astype(np.uint8), connectivity=8)
    out = np.zeros(det.shape, np.float32)
    for i in range(1, n):
        part = labels == i
        own = max(float(u[part].max()), 1e-6)
        out[part] = u[part] / (own ** OWN * top ** (1.0 - OWN))
    return np.power(np.clip(out, 0.0, 1.0), BULGE).astype(np.float32)


def folds(g: Grid, det: np.ndarray) -> np.ndarray:
    """The detachment's folds as the photo shows them, about −0.5 … 1 over it (its mean 0): the bright reflexes
    on the crests (a white top-hat of the brightness: what stands out brighter than its surround within
    ``FOLD_DEG`` — a dark vessel on the detached retina is no valley) and the broader undulation (the
    brightness against its surround, a few degrees wide)."""
    import cv2
    if "folds" not in g.memo:
        lum = g.lum.astype(np.float32)
        r = int(np.clip(round(FOLD_DEG * g.ppd), 2, 9))
        crest = cv2.morphologyEx(lum, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1,) * 2))
        crest = imaging.gaussian_blur(crest, max(0.7, 0.35 * g.ppd))
        wave = imaging.gaussian_blur(lum, max(0.8, 0.8 * g.ppd)) - imaging.gaussian_blur(lum, max(2.5, 3.5 * g.ppd))
        g.memo["folds"] = (crest, wave)
    crest, wave = g.memo["folds"]
    c1 = max(float(np.percentile(crest[det], 97)), 1.0)
    w1 = max(float(np.percentile(np.abs(wave[det]), 95)), 1.0)
    F = 0.6 * np.clip(crest / c1, 0.0, 1.0) + 0.4 * np.clip(wave / w1, -1.0, 1.0)
    return (F - float(F[det].mean())).astype(np.float32)


def estimate(mask: np.ndarray, g: Grid, tears=(), camera=None) -> Estimate | None:
    """The height over the detached part and the order it comes off in (from the first tear — or from
    where it is farthest out — outwards). ``tears``: photo pixels; ``camera``: the photo's
    ``placement.Camera``, for the tears' distance from the fovea. None without a detached part."""
    h, w = mask.shape
    inside = g.inside()
    det = inside & (mask > 0.5)
    if not det.any():
        return None
    m = det
    if "pale_wide" not in g.memo:                # (paleness over a few degrees: the fluid under it, not a fleck)
        g.memo["pale_wide"] = imaging.gaussian_blur(paleness(g), max(1.0, 2.0 * g.ppd))
    pale = g.memo["pale_wide"]
    p0 = float(np.percentile(pale[m], 15))
    p1 = max(float(np.percentile(pale[m], 95)), p0 + 1e-3)
    yy, xx = np.mgrid[0:h, 0:w]
    pale_k = 1.0 - PALE + PALE * np.clip((pale - p0) / (p1 - p0), 0.0, 1.0)
    t = np.clip((np.hypot(xx - g.cx, yy - g.cy) / max(g.R, 1.0) - 0.90) / 0.10, 0.0, 1.0)     # held at the ora
    D = np.where(m, _bulge(det, g) * pale_k * (1.0 + FOLD * folds(g, det)), 0.0) * (1.0 - t * t * (3.0 - 2.0 * t))
    D = np.clip(imaging.gaussian_blur(D.astype(np.float32), max(0.6, 0.25 * g.ppd)), 0.0, 1.0).astype(np.float32)
    if tears:
        ox, oy = tears[0][0] / g.step, tears[0][1] / g.step
    else:
        r2 = np.where(m, (xx - g.cx) ** 2 + (yy - g.cy) ** 2, -1.0)
        oy, ox = np.unravel_index(int(np.argmax(r2)), r2.shape)
    far = np.hypot(xx - ox, yy - oy)
    G = np.where(det, far / max(float(far[m].max()), 1.0), 1.0).astype(np.float32)

    hours, said = clock(mask, g)
    macula = None
    if g.fovea is not None:
        fx, fy = int(np.clip(round(g.fovea[0]), 0, w - 1)), int(np.clip(round(g.fovea[1]), 0, h - 1))
        macula = "off" if mask[fy, fx] > 0.5 else "on"
    info = Info(hours, said, macula, float(D.max()), float(det.sum()) / max(int(inside.sum()), 1))
    ox0, oy0 = (g.fovea if g.fovea is not None else (g.cx, g.cy))
    fd = camera.direction(g.fovea[0] * g.step, g.fovea[1] * g.step) if camera is not None and g.fovea is not None else None
    for tx, ty in tears:
        hr = int(_hour(np.float64(tx / g.step - ox0), np.float64(ty / g.step - oy0)))
        td = camera.direction(tx, ty) if camera is not None else None
        mm = None
        if fd is not None and td is not None:
            mm = float(np.arccos(np.clip(float(np.dot(fd, td)), -1.0, 1.0))) * EYE_RADIUS_MM
        info.tears.append((12 if hr == 0 else hr, mm))
    return Estimate(D, G, g.step, info)


def grow_factor(G: np.ndarray, grow: float) -> np.ndarray:
    """박리 진행 at ``grow`` (0 … 1): how much of its height each place has by then."""
    t = np.clip((grow * 1.3 - G) / 0.3, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def toggle_tear(tears: list, x: float, y: float, circle, tmax_deg: float) -> bool:
    """A click at the photo's pixel (x, y): a tear there — or, on a tear, that tear away. True: added."""
    r = TEAR_DEG * float(circle[2]) / max(float(tmax_deg), 1.0) * 1.3
    for i, (tx, ty) in enumerate(tears):
        if math.hypot(tx - x, ty - y) < r:
            del tears[i]
            return False
    if len(tears) < MAX_TEARS:
        tears.append((float(x), float(y)))
        return True
    return False


# -- kept with the photo (images.meta_json["rd"]) ---------------------------------------------------
def to_meta(meta: dict, mask: np.ndarray | None, tears) -> dict:
    """``meta`` with the detachment in it (or out of it, when there is none)."""
    out = dict(meta)
    if mask is None or not (mask > 0.5).any():
        out.pop("rd", None)
        return out
    h, w = mask.shape
    bits = np.packbits(mask > 0.5)
    out["rd"] = {"w": int(w), "h": int(h), "v": KEPT_V,
                 "mask": base64.b64encode(zlib.compress(bits.tobytes(), 9)).decode("ascii"),
                 "tears": [[round(float(x), 1), round(float(y), 1)] for x, y in tears]}
    return out


def from_meta(meta: dict, shape) -> tuple[np.ndarray | None, list]:
    """The mask (on a grid of ``shape``) and the tears kept in ``meta`` — (None, []) when there are none
    or they are for another grid."""
    rd = (meta or {}).get("rd")
    if not isinstance(rd, dict):
        return None, []
    try:
        w, h = int(rd["w"]), int(rd["h"])
        if (h, w) != tuple(shape):
            return None, []
        bits = np.frombuffer(zlib.decompress(base64.b64decode(rd["mask"])), np.uint8)
        mask = np.unpackbits(bits)[: w * h].reshape(h, w).astype(np.float32)
        tears = [(float(x), float(y)) for x, y in rd.get("tears", [])][:MAX_TEARS]
    except (KeyError, ValueError, TypeError, zlib.error):
        return None, []
    return mask, tears


def stale(meta: dict, g: Grid) -> bool:
    """Is the range kept with the photo only what 자동으로 찾기 took by itself up to 0.13.70 — the pale part
    (:func:`pale_patches`), with no tear marked and not corrected by hand? On a normal photo that was the
    bright middle; such a range is not shown any more but looked for anew (:func:`kept`)."""
    rd = (meta or {}).get("rd")
    mask, tears = from_meta(meta, g.shape)
    if mask is None or tears:
        return False
    try:
        if int(rd.get("v", 1)) >= KEPT_V:
            return False
    except (TypeError, ValueError):
        return False
    old = pale_patches(g)
    if old is None:
        return False
    a, b = mask > 0.5, old > 0.5
    return float((a & b).sum()) >= SAME * float((a | b).sum())


def kept(meta: dict, g: Grid) -> tuple[np.ndarray | None, list]:
    """:func:`from_meta` for the photo's grid — but (None, []) for a :func:`stale` range."""
    if stale(meta, g):
        return None, []
    return from_meta(meta, g.shape)
