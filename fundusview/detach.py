"""망막박리 (추정): where the retina in a photo is detached and how high it stands there, for the 3D eye.

A photo shows no height: this is an estimate, made for explaining (labelled 추정 · 참고용 where shown).
The detached part is a mask on the analysis grid of the photo (every ``step``-th pixel) — suggested
from the photo (:func:`suggest`: a model fitted on photos of detached retinas says whether the photo
shows a detachment and where — ``rdnet.py``, 0.13.69; before, the pale, grey part of the fundus, which a
normal photo has too: the bright middle round the disc) or painted by hand
(:func:`brush`). The height over it (:func:`estimate`) follows what a detachment looks like:

* it rises away from its edge — the retina is held at the edge and at the ora serrata;
* it stands higher where the photo is paler and less red (more fluid under it);
* it ripples where the photo shows folds.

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
L_DEG = 13.0            # how far from the edge the height takes to rise (degrees at the eye's centre)
PALE = 0.45             # how much of the height the photo's paleness decides
FOLD = 0.10             # the folds' ripple
TEAR_DEG = 3.2          # a tear's radius
BRUSH = 0.075           # the brush's radius, of the image circle's
MIN_AREA = 0.012        # a patch smaller than this share of the image circle is no detachment
Z = 3.2                 # how pale (robust z, paleness and loss of red summed) counted as detached (to 0.13.68)
KEPT_V = 2              # a range kept with a photo from 0.13.69 on says so ("v") …
SAME = 0.995            # … one without it that overlaps the photo's pale part this much (IoU) is 0.13.68's own guess
SOFT = 0.62             # the lifted retina's normals, turned this far back to the sphere's (lit gently)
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
    where the photo shows no detachment. 0.13.69: what a model fitted on photos of detached retinas says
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
    no such part) — what 자동으로 찾기 took for the detachment up to 0.13.68. Not a detachment finder (a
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


def estimate(mask: np.ndarray, g: Grid, tears=(), camera=None) -> Estimate | None:
    """The height over the detached part and the order it comes off in (from the first tear — or from
    where it is farthest out — outwards). ``tears``: photo pixels; ``camera``: the photo's
    ``placement.Camera``, for the tears' distance from the fovea. None without a detached part."""
    import cv2
    h, w = mask.shape
    inside = g.inside()
    det = inside & (mask > 0.5)
    if not det.any():
        return None
    # the distance from the attached retina (beyond the picture the detachment goes on)
    src = np.where(inside & ~det, 0, 1).astype(np.uint8)
    dist = cv2.distanceTransform(src, cv2.DIST_L2, 3) if (src == 0).any() else np.full((h, w), 1e6, np.float32)
    pale = paleness(g)
    band = imaging.gaussian_blur(g.lum, max(0.8, 0.6 * g.ppd)) - imaging.gaussian_blur(g.lum, max(2.5, 3.0 * g.ppd))
    m = det & (dist > 0)
    if not m.any():
        return None
    p0 = float(np.percentile(pale[m], 15))
    p1 = max(float(np.percentile(pale[m], 95)), p0 + 1e-3)
    f1 = max(float(np.percentile(np.abs(band[m]), 95)), 1.5)
    yy, xx = np.mgrid[0:h, 0:w]
    dome = 1.0 - np.exp(-np.minimum(dist / g.ppd, 90.0) / L_DEG)
    pale_k = 1.0 - PALE + PALE * np.clip((pale - p0) / (p1 - p0), 0.0, 1.0)
    ripple = FOLD * np.clip(band / f1, -1.0, 1.0)
    t = np.clip((np.hypot(xx - g.cx, yy - g.cy) / max(g.R, 1.0) - 0.90) / 0.10, 0.0, 1.0)     # held at the ora
    D = np.where(m, np.clip(dome * (pale_k + ripple), 0.0, 1.0) * (1.0 - t * t * (3.0 - 2.0 * t)), 0.0)
    D = imaging.gaussian_blur(D.astype(np.float32), max(0.8, 0.5 * g.ppd)).astype(np.float32)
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
    """Is the range kept with the photo only what 자동으로 찾기 took by itself up to 0.13.68 — the pale part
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
