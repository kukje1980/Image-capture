"""모의 자가형광 (pseudo-FAF): a colour fundus photo rendered the way an autofluorescence photo of the
same eye would look — worked out from how an AF photo comes about. A trial — not part of the viewer
(docs/pseudo_af.md: the model, the papers its numbers are from, what it shows and what it cannot).

    python tools/pseudo_af.py PHOTO [PHOTO …] [--out DIR] [--pair] [--green] [--fov 45]
                              [--disc X,Y] [--fovea X,Y] [--no-grain]
    python tools/pseudo_af.py --sheet docs/pseudo_af.jpg      # the comparison sheet of docs/pseudo_af.md
    python tools/pseudo_af.py --constants                     # what the spectra give (the doc's table)

How an AF photo comes about (blue: a scanning laser at 488 nm, the light above 500 nm kept):

    AF(x) = [ lipofuscin(x) + what glows where no RPE is ] × T(x, 488 nm) × T(x, the glow's own colours)

* the glow is the RPE's lipofuscin: a broad band of 500 … 750 nm around 630 nm. There is least of it
  at the fovea, most 7 … 13° out, less again towards the periphery; none where there is no RPE — the
  optic disc, atrophy, scars.
* T: on the way in and on the way out the light passes what lies in front of the RPE — the macular
  pigment (absorbs the blue excitation: the fovea is dark), blood (vessels, haemorrhages: black) and
  pigment that has moved into the retina (black). What lies behind the RPE — the choroid's pattern —
  does not count. Light the retina reflects does not pass the barrier filter: no sheen, no reflexes.
* the glow is dim: the photo is the mean of some frames, soft and grainy.

A colour photo holds no fluorescence, so nothing here is measured. What the photo does show — how
much blood, pigment and bared sclera lies where — is read from it (in optical densities, the photo's
values made linear), and the AF photo is worked out from that with the absorption spectra of blood,
melanin and macular pigment. What the colour photo does not show it cannot give: lipofuscin that has
changed where the retina still looks the same (the patterns of early AMD, the bright rim of
geographic atrophy, the ring of retinitis pigmentosa, the tracks of central serous
chorioretinopathy …). The picture is an illustration, not an examination.
"""
from __future__ import annotations

import argparse
import functools
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fundusview import imaging, placement  # noqa: E402

# ---------------------------------------------------------------------------
# the numbers (where each is from: docs/pseudo_af.md, "근거" — [n] is its number there; none of the
# papers could be opened in full from where this was written — what was checked how is said there)
# ---------------------------------------------------------------------------
# --- the instrument: excitation (nm), the band of the glow that is kept (nm)
BANDS = {"blue": (488.0, 500.0, 750.0),     # scanning laser: 488 nm, barrier filter 500 nm [1]
         "green": (532.0, 570.0, 780.0)}    # wide-field scanning laser: 532 nm, 570 … 780 nm [2]
# --- lipofuscin
EMISSION = (630.0, 57.0)    # the glow: a peak at ≈ 630 nm, a band of 500 … 750 nm (here: a bell, σ 57 nm) [3]
FOVEA_GLOW = 0.61           # the glow at the fovea ÷ at 7° temporal — without macular pigment (550 nm) [4]
# the eccentricity (°) the glow is greatest at: ≈ 11 temporal, 7 nasal, 13 superior, 9 inferior [4]
#   = 10 + 2·t + 2·s − (t² − s²), (t, s) the direction from the fovea (temporal, superior)
PERIPHERY = 32.0            # beyond its greatest the glow falls off — "decreases toward the periphery" [3];
#                             how fast was not found in a paper: taken as a bell this many degrees wide
#                             (0.74 of its greatest at 30° temporal)
# --- macular pigment: its density at 460 nm, falling off with eccentricity e (°) as 10^(−0.42·e) [5];
#     at the centre 0.5 (0.48 ± 0.16 over a 2° field [6]; 0.5 at 0.5° [7])
MP_PEAK, MP_SLOPE = 0.50, 0.42
# its absorption against that at its peak — the template of [8]; in it 0.776 at 488 nm and 0.199 at
# 516.7 nm (the constants in use for measuring the pigment with two wavelengths: 0.781 and 0.205 [9])
_MP = np.array([(440, 0.819), (450, 0.946), (460, 0.994), (470, 0.851), (480, 0.791), (488, 0.776), (490, 0.763),
                (500, 0.594), (510, 0.344), (520, 0.149), (530, 0.050), (540, 0.013), (550, 0.0)])
# --- blood: molar extinction of haemoglobin, cm⁻¹/M — λ nm, HbO₂, Hb; 150 g/L, 64 500 g/mol [10]
_HB = np.array([
    (450, 62816, 103292), (460, 44480, 23388.8), (470, 33209.2, 16156.4), (480, 26629.2, 14550),
    (488, 24174.8, 15898), (490, 23684.4, 16684), (500, 20932.8, 20862), (510, 20035.2, 25773.6),
    (514, 20429.2, 28100), (520, 24202.4, 31589.6), (530, 39956.8, 39036.4), (532, 43876, 40584),
    (540, 53236, 46592), (550, 43016, 53412), (560, 32613.2, 53788), (570, 44496, 45072),
    (580, 50104, 37020), (590, 14400.8, 28324.4), (600, 3200, 14677.2), (610, 1506, 9443.6),
    (620, 942, 6509.6), (630, 610, 5148.8), (640, 442, 4345.2), (650, 368, 3750.12),
    (660, 319.6, 3226.56), (680, 277.6, 2407.92), (700, 290, 1794.28), (750, 518, 1405.24),
    (800, 816, 761.72)])
HB_MOLAR = 150.0 / 64500.0  # mol of haemoglobin per litre of blood
SATURATION = 0.80           # oxygen: between an artery's and a vein's
# --- melanin: absorption ∝ λ^−3.48 [11]
MELANIN_POWER = -3.48
# --- the colour photo's green channel (taken as a bell: 540 nm, 70 nm wide at half height)
GREEN = (540.0, 70.0)
# --- reading the photo (these are not from papers: measured on / set for the sample photos)
VESSEL_OD_PER_UM = 0.0025   # the density (green, linear light) a photo shows at the middle of a vessel, per µm of
#                             its width — measured on six sample photos, vessels 30 … 130 µm wide; the blood
#                             itself has 0.0083 per µm: a photo shows a third of it (light gets round a vessel)
CHOROID_GREEN = 0.30        # the choroid's pattern: its density in green ÷ in red (a tessellated sample photo)
VESSEL_RED = 0.35           # blood on the retina: its density in red ÷ in green (found on each photo's vessels)
NO_RPE = 0.15               # what glows where there is no RPE (other fluorophores, stray light) — of plain retina;
#                             the disc measures ≈ 0.2 of the parafovea on blue AF photos [12]
DRUSEN = (0.16, 0.06)       # drusen of 60 … 175 µm: the middle 16 % less than around, a ring 6 % more [13]
# --- the picture
DISC_FOVEA_DEG = 15.5       # disc ↔ fovea, degrees of visual angle (as fundusview.glaucoma takes it: ≈ 4.5 mm)
DISC_FOVEA_DD = 2.65        # … and in disc diameters
DISC_RADIUS_DEG = 3.8       # a disc's radius at the eye's centre (as imaging.detect_landmarks takes it)
WHITE = 0.50                # the grey of the brightest plain retina (the instrument stretches its values: not absolute [1])
GRAIN = 0.07                # the mean of 9 … 15 frames [1]: grain of this much of plain retina's grey (set by eye)


# ---------------------------------------------------------------------------
# the spectra: what blood, melanin and macular pigment let through
# ---------------------------------------------------------------------------
def _blood(lam, sat: float = SATURATION):
    """Whole blood's optical density per µm at ``lam`` (nm)."""
    lam = np.clip(np.asarray(lam, np.float64), _HB[0, 0], _HB[-1, 0])
    eps = sat * np.interp(lam, _HB[:, 0], _HB[:, 1]) + (1.0 - sat) * np.interp(lam, _HB[:, 0], _HB[:, 2])
    return eps * HB_MOLAR * 1e-4


def _melanin(lam):
    """Melanin's absorption at ``lam`` against that at the photo's green (540 nm)."""
    return (np.asarray(lam, np.float64) / GREEN[0]) ** MELANIN_POWER


def _macular(lam):
    """Macular pigment's absorption at ``lam`` against that at 460 nm."""
    return np.interp(np.asarray(lam, np.float64), _MP[:, 0], _MP[:, 1], left=_MP[0, 1], right=0.0)


@functools.lru_cache(maxsize=None)
def optics(wave: str = "blue") -> dict:
    """What an absorber in front of the RPE lets through of the AF signal — the excitation on its way
    in times the glow (its band weighed by lipofuscin's emission) on its way out:

    ``blood_um``, ``blood_t``: the transmission of a layer of blood by its thickness (µm);
    ``melanin``: melanin's density for the AF signal per unit of its density at the photo's green;
    ``macular_od``, ``macular_t``: the transmission by the macular pigment's density (at 460 nm);
    ``green_blood``: blood's density per µm as the photo's green channel sees it."""
    exc, lo, hi = BANDS[wave]
    lam = np.arange(lo, hi + 0.5, 1.0)
    e = np.exp(-0.5 * ((lam - EMISSION[0]) / EMISSION[1]) ** 2)
    e /= e.sum()
    d = np.arange(0.0, 601.0, 2.0)
    blood_t = 10.0 ** (-_blood(exc) * d) * (e[None, :] * 10.0 ** (-_blood(lam)[None, :] * d[:, None])).sum(1)
    # (melanin and the pigment are thin: the band's mean density stands for the band)
    melanin = float(_melanin(exc) + (e * _melanin(lam)).sum())
    od = np.arange(0.0, 1.51, 0.01)
    macular_t = 10.0 ** (-_macular(exc) * od) * (e[None, :] * 10.0 ** (-_macular(lam)[None, :] * od[:, None])).sum(1)
    g = np.arange(GREEN[0] - 1.5 * GREEN[1], GREEN[0] + 1.5 * GREEN[1] + 0.5, 1.0)
    s = np.exp(-0.5 * ((g - GREEN[0]) / (GREEN[1] / 2.355)) ** 2)
    return dict(excitation=exc, band=(lo, hi), blood_um=d, blood_t=blood_t, melanin=melanin,
                macular_od=od, macular_t=macular_t, green_blood=float((s * _blood(g)).sum() / s.sum()))


# ---------------------------------------------------------------------------
# reading the photo
# ---------------------------------------------------------------------------
def smoothstep(x, a: float, b: float):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur; a wide one on the picture reduced (as smooth, and never a kernel of thousands)."""
    a = np.ascontiguousarray(a, np.float32)
    sigma = max(0.3, float(sigma))
    k = int(sigma // 3)
    if k >= 2:
        h, w = a.shape[:2]
        small = cv2.resize(a, (max(2, w // k), max(2, h // k)), interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (0, 0), sigma / k, borderType=cv2.BORDER_REPLICATE)
        return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(a, (0, 0), sigma)


def _ellipse(k: float) -> np.ndarray:
    k = max(3, int(round(k)) | 1)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))


def _linear(v):
    """A photo's values (0 … 255, sRGB) as light (0 … 1)."""
    x = np.clip(np.asarray(v, np.float32) / 255.0, 0.0, 1.0)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4).astype(np.float32)


def _levels(a: np.ndarray, field: np.ndarray, dd: float):
    """``a`` reduced (a disc ≈ 40 px) and capped, with the small things taken away two ways — closing
    then opening over half a disc diameter (a field of small bright things becomes one bright plateau)
    and opening then closing (a field of small dark things one dark plateau). → both, the reduced
    field, the cap; None: no field."""
    h, w = a.shape
    q = min(1.0, 40.0 / dd)
    sw, sh = max(8, round(w * q)), max(8, round(h * q))
    s = cv2.resize(a, (sw, sh), interpolation=cv2.INTER_AREA)
    f = cv2.resize(field.astype(np.float32), (sw, sh), interpolation=cv2.INTER_AREA) > 0.5
    if f.sum() < 16:
        return None
    v = s[f]
    med = float(np.median(v))
    lo, top = float(np.percentile(v, 5)), max(min(float(np.percentile(v, 90)), 1.6 * med), 2.0)
    c = np.clip(cv2.GaussianBlur(s, (0, 0), 1.0), lo, top)
    c[~f] = 0.0                                                 # outside the field: as the field is at its rim
    for sigma in (0.3 * dd * q, 1.2 * dd * q):                  # (a photo is dimmer there: not its median)
        m = (c > 0).astype(np.float32)
        near = cv2.GaussianBlur(c, (0, 0), max(1.0, sigma)) / np.maximum(cv2.GaussianBlur(m, (0, 0), max(1.0, sigma)), 1e-3)
        c = np.where((c == 0) & (cv2.GaussianBlur(m, (0, 0), max(1.0, sigma)) > 0.02), near, c)
    c[c == 0] = med
    se = _ellipse(0.5 * dd * q)
    co = cv2.morphologyEx(cv2.morphologyEx(c, cv2.MORPH_CLOSE, se), cv2.MORPH_OPEN, se)
    oc = cv2.morphologyEx(cv2.morphologyEx(c, cv2.MORPH_OPEN, se), cv2.MORPH_CLOSE, se)
    return co, oc, f, top, q


def _between(green: np.ndarray, red: np.ndarray, field: np.ndarray, dd: float) -> np.ndarray | None:
    """Where the retina's brightness is to be read *between* small bright things (1) and not over them
    (0) — a field of laser scars, drusen or exudates: there the level between them is plain retina. It
    is, where it has the photo's own colour (green against red); between haemorrhages it is redder —
    blood — and the level over them is the retina's. Reduced as ``_levels`` has it; None: no field."""
    lg, lr = _levels(green, field, dd), _levels(red, field, dd)
    if lg is None or lr is None:
        return None
    f = lg[2]
    usual = float(np.median((lg[0] / np.maximum(lr[0], 1.0))[f]))
    return smoothstep(lg[1] / np.maximum(lr[1], 1.0) / max(usual, 1e-3), 0.75, 0.90)


def _ground(a: np.ndarray, field: np.ndarray, dd: float, window: float = 2.2, between=None) -> np.ndarray:
    """The retina's own brightness around each place, in the photo's values (``a`` ÷ it = 1 on plain retina).

    What is left when the small things are taken away — dark ones (vessels, haemorrhages, pigment) and
    bright ones (drusen, exudates, scars), see ``_levels``; ``between``: where to read it between the
    bright things (``_between``) — then the local median over ``window`` disc diameters, and a blur. A
    patch of light on the photo larger than the window is followed (and thereby taken out); a plaque of
    atrophy smaller than the window stands out of it. Values are capped first, so that the middle of a
    plaque larger than the window stands out still."""
    h, w = a.shape
    levels = _levels(a, field, dd)
    if levels is None:
        return np.maximum(a, 1.0)
    co, oc, f, top, q = levels
    c = co if between is None else co + (oc - co) * between
    sh, sw = c.shape
    k = max(5, int(round(window * dd * q)) | 1)
    k = max(3, min(k, (min(sw, sh) - 1) | 1))
    back = cv2.medianBlur(np.clip(np.rint(c * (255.0 / top)), 0, 255).astype(np.uint8), k).astype(np.float32) * (top / 255.0)
    back = cv2.GaussianBlur(back, (0, 0), max(1.0, 0.45 * dd * q), borderType=cv2.BORDER_REPLICATE)
    back = np.maximum(cv2.resize(back, (w, h), interpolation=cv2.INTER_LINEAR), 1.0)
    return back * max(float(np.median((a / back)[field])), 1e-3)


def _disc_radius(n: np.ndarray, field: np.ndarray, disc, guess: float) -> float | None:
    """The disc's radius (px) from the bright blob at ``disc``: where the ring's brightness has fallen
    half-way from the disc's to the retina's — within 0.75 … 1.3 × ``guess`` (the size the photo's field
    of view gives a disc). None: no bright blob there — not a disc."""
    h, w = n.shape
    x0, x1 = int(max(0, disc[0] - 3.2 * guess)), int(min(w, disc[0] + 3.2 * guess + 1))
    y0, y1 = int(max(0, disc[1] - 3.2 * guess)), int(min(h, disc[1] + 3.2 * guess + 1))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    yy, xx = np.mgrid[y0:y1, x0:x1]
    d = np.hypot(xx - disc[0], yy - disc[1])
    nn, ff = n[y0:y1, x0:x1], field[y0:y1, x0:x1]
    step = max(1.0, guess / 10.0)
    radii = np.arange(step, 3.0 * guess, step)
    prof = np.full(len(radii), np.nan)
    for i, q in enumerate(radii):
        ring = (d >= q - step) & (d < q) & ff
        if ring.sum() > 6:
            prof[i] = np.percentile(nn[ring], 60)
    inner, outer = prof[radii <= 0.7 * guess], prof[radii >= 2.0 * guess]
    if not np.isfinite(inner).any() or not np.isfinite(outer).any():
        return None
    core, base = float(np.nanmax(inner)), float(np.nanmedian(outer))
    if not core - base > 0.2:
        return None
    below = np.where(prof < base + 0.5 * (core - base))[0]
    rd = radii[below[0]] if len(below) else guess
    return float(np.clip(rd, 0.75 * guess, 1.3 * guess))


def glow(ecc, temporal=0.0, superior=0.0):
    """Lipofuscin's glow on plain retina by eccentricity (°) and direction from the fovea (unit vector:
    temporal, superior) — 1 at 7° temporal; without the macular pigment's shade."""
    ecc = np.asarray(ecc, np.float32)
    top = 10.0 + 2.0 * temporal + 2.0 * superior - (temporal ** 2 - superior ** 2)

    def rise(e, top):
        return 1.0 - np.exp(-(e / (0.36 * top)) ** 1.3)

    base = FOVEA_GLOW * rise(7.0, 11.0) / (1.0 - FOVEA_GLOW * (1.0 - rise(7.0, 11.0)))   # (so that 0° ÷ 7° T is FOVEA_GLOW)
    g = base + (1.0 - base) * rise(ecc, top)
    g = g * np.exp(-(np.maximum(ecc - top, 0.0) / PERIPHERY) ** 2)
    return g / (base + (1.0 - base) * rise(7.0, 11.0))


def pseudo_af(rgb: np.ndarray, *, cam: "placement.Camera | None" = None, disc=None, fovea=None,
              laterality: str | None = None, sure: bool = False, wave: str = "blue", max_side: int = 1600,
              grain: float = 1.0, seed: int = 1, parts: dict | None = None) -> np.ndarray:
    """``rgb`` (uint8 colour fundus photo) as a grey pseudo-autofluorescence photo (uint8, H × W × 3).

    ``cam``: the photo's camera (image circle and field of view — placement.Camera); without one the
    image circle is found and a 45° camera assumed. ``disc`` / ``fovea``: (x, y) pixels, as the viewer
    keeps them for a photo; both None: found here (imaging.detect_landmarks). ``sure``: the disc is
    known to be one (set by hand) — else it is drawn only where a bright blob of a disc's size is.
    ``wave``: "blue" (488 nm excitation: macular pigment darkens the fovea) or "green" (532 nm: it
    hardly does, and blood absorbs more). ``grain``: 0 = none. ``parts``: filled with the maps the
    picture is made of (for looking into it).

    Worked out on the photo reduced to ``max_side`` (an AF photo is soft) and enlarged again."""
    opt = optics(wave)
    H, W = rgb.shape[:2]
    # (the photo's scale, the camera unknown: from a disc and a fovea the caller gives — not from found ones)
    by_eye = cam is None and disc is not None and fovea is not None
    if cam is None:
        cx, cy, r = imaging.detect_circle(rgb)
        cam = placement.Camera(cx, cy, r, 45.0, "external")
    if disc is None and fovea is None:
        d_, f_ = imaging.detect_landmarks(rgb, cam, laterality)
        disc, fovea = (d_ and d_[:2]), (f_ and f_[:2])
    elif fovea is None:
        f_ = imaging.detect_fovea(rgb, cam, disc, laterality)
        fovea = f_ and f_[:2]
    if fovea is None and disc is not None:                  # the macula: where this disc's macula lies
        g = placement.expected_fovea(cam, disc, laterality)
        if g is not None and math.hypot(g[0] - cam.cx, g[1] - cam.cy) < cam.r:
            fovea = g

    k = min(1.0, max_side / max(H, W))
    img = cv2.resize(rgb, (round(W * k), round(H * k)), interpolation=cv2.INTER_AREA) if k < 1.0 else rgb
    h, w = img.shape[:2]
    cx, cy, r = cam.cx * k, cam.cy * k, cam.r * k
    alpha = imaging.fundus_alpha(img, (cx, cy, r)).astype(np.float32) / 255.0
    field = alpha > 0.5
    if field.sum() < 64:
        return np.zeros((H, W, 3), np.uint8)
    f = img.astype(np.float32)
    R, G, B = f[..., 0], f[..., 1], f[..., 2]
    has_blue = float(np.median(B[field])) >= 6.0            # (two-laser SLO photos: no blue channel)

    # --- the photo's scale: a disc's radius in pixels, from the field of view …
    rd0 = r * min(0.25, DISC_RADIUS_DEG / max(math.degrees(cam.tmax), 5.0))
    disc = None if disc is None else (disc[0] * k, disc[1] * k)
    fovea = None if fovea is None else (fovea[0] * k, fovea[1] * k)
    inside = lambda p: p is not None and math.hypot(p[0] - cx, p[1] - cy) < 0.98 * r    # noqa: E731
    if by_eye and inside(disc) and inside(fovea):           # … or, the camera unknown, from the eye's own
        rd0 = math.hypot(disc[0] - fovea[0], disc[1] - fovea[1]) / DISC_FOVEA_DD / 2.0
    rd0 = float(np.clip(rd0, 0.02 * r, 0.6 * r))
    dd = 2.0 * rd0
    deg = DISC_FOVEA_DEG / (DISC_FOVEA_DD * dd)             # degrees of visual angle per pixel

    # --- the photo against the retina's own brightness around each place: as the photo's values
    #     (nG: for telling what a thing is) and as light (a density: for how much of it there is)
    Gs, Rs = _blur(G, 0.6), _blur(R, 0.6)
    between = _between(Gs, Rs, field, dd)
    backG, backR = _ground(Gs, field, dd, between=between), _ground(Rs, field, dd, between=between)
    nG = Gs / backG
    farG, farR = _ground(Gs, field, dd, 5.5, between), _ground(Rs, field, dd, 5.5, between)
    lG = _linear(Gs) / np.maximum(_linear(backG), 1e-4)     # reflectance against plain retina's, green
    lR = _linear(Rs) / np.maximum(_linear(backR), 1e-4)
    # (the photo's dark rim — what is dim and reaches the field's edge — is no haemorrhage)
    dim = ((Gs + Rs < 0.45 * (farG + farR)) | ~field).astype(np.uint8)
    count, label = cv2.connectedComponents(dim, connectivity=8)
    rim = np.zeros(count, bool)
    rim[np.unique(label[~field])] = True
    rim[0] = False
    edge = cv2.distanceTransform((~rim[label]).astype(np.uint8), cv2.DIST_L2, 3)

    # --- 1. things narrower than a sixth of a disc and darker than the retina: vessels (and pigment in
    #        lines) — the density a closing fills. Darker than the *retina*: the retina between two scars
    #        or drusen is no vessel, so the closing runs with everything brighter than the retina levelled.
    qv = min(1.0, 90.0 / dd)                                # (reduced so that the widest vessel is ~14 px)
    vw, vh = max(8, round(w * qv)), max(8, round(h * qv))
    tiny = (lambda a: cv2.resize(a, (vw, vh), interpolation=cv2.INTER_AREA)) if qv < 1.0 else (lambda a: a)
    grow = (lambda a: cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR)) if qv < 1.0 else (lambda a: a)
    se = _ellipse(dd * qv * 0.16)

    def lines(n, level):
        c = np.clip(tiny(n), 0.02, level)
        closed = cv2.morphologyEx(c, cv2.MORPH_CLOSE, se)
        return closed, c

    def long(a):                                            # … what of it is longer than a twelfth of a disc
        best = np.zeros_like(a)                             #     (the retina's grain is not)
        n = max(3, int(round(dd * qv * 0.085)) | 1)
        for i in range(8):
            t = math.pi * i / 8.0
            line = np.zeros((n, n), np.uint8)
            x, y = (n // 2) * math.cos(t), (n // 2) * math.sin(t)
            cv2.line(line, (round(n // 2 - x), round(n // 2 - y)), (round(n // 2 + x), round(n // 2 + y)), 1)
            best = np.maximum(best, cv2.morphologyEx(a, cv2.MORPH_OPEN, line))
        return best

    closed, c = lines(nG, 1.03)
    filled = grow(tiny(nG) + closed - c)                    # the photo with its vessels filled
    closed, c = lines(lG, 1.07)
    fineG = grow(long(np.log10(closed / c)))
    lfilled = grow(tiny(lG) + closed - c)
    closed, c = lines(lR, 1.07)
    fineR = grow(long(np.log10(closed / c)))
    # (the retina's own texture is no vessel — a photo shows a vessel of 30 µm with a density of 0.07:
    #  what is fainter counts only where it hangs on to something that is not)
    faint = (fineG > 0.045).astype(np.uint8)
    count, label = cv2.connectedComponents(faint, connectivity=8)
    keep = np.zeros(count, bool)
    keep[np.unique(label[fineG > 0.085])] = True
    keep[0] = False
    hold = _blur(keep[label].astype(np.float32), 0.8)
    hold *= smoothstep(edge, 0.0, 0.15 * dd)
    fineG, fineR = fineG * hold, fineR * hold
    # --- 2. … and wider: haemorrhage, pigment (a soft knee: the retina's fine mottling is hardly shown,
    #        and no threshold cuts noise into specks)
    wideG = np.clip(-np.log10(np.maximum(_blur(lfilled, 0.012 * dd), 0.02)), 0.0, None)
    wideR = np.clip(-np.log10(np.maximum(_blur(lR, 0.012 * dd), 0.02)), 0.0, None)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ecc = None
    if fovea is not None:                                   # (the macula's own shade is no haemorrhage: what is
        ecc = np.hypot(xx - fovea[0], yy - fovea[1]) * deg  #  dark most of the way round the fovea is taken out —
        edges = np.arange(0.0, 4.26, 0.25)                  #  the fovea's darkness on an AF photo is the model's)
        ring = np.clip(np.digitize(ecc, edges) - 1, 0, len(edges) - 1)
        for od in (wideG, wideR):
            shade = np.zeros(len(edges), np.float32)
            for i in range(len(edges) - 1):
                m = (ring == i) & field
                if m.sum() > 8:
                    shade[i] = float(np.percentile(od[m], 80))
            od -= np.minimum(od, (shade[ring] + 0.15) * (1.0 - smoothstep(ecc, 3.0, 4.25)))
        clear = smoothstep(ecc, 1.0, 2.2)                   # (and no vessel a photo shows lies within a degree of it)
        fineG, fineR = fineG * clear, fineR * clear
    knee = lambda a: a * smoothstep(a, 0.10, 0.22)          # noqa: E731
    wideG, wideR = (knee(a) * smoothstep(edge, 0.05 * dd, 0.40 * dd) for a in (wideG, wideR))
    odG, odR = np.maximum(fineG, wideG), np.maximum(fineR, wideR)
    # --- what of it lies in front of the RPE: blood's and pigment's density, the choroid's pattern
    #     (dark in red, hardly in green) taken out. Blood or pigment: by how dark the thing is in red —
    #     against this photo's own vessels.
    strong = (fineG > 0.08) & field
    red = float(np.clip(np.median(fineR[strong] / fineG[strong]), 0.15, 0.75)) if strong.sum() > 400 else VESSEL_RED
    front = np.clip(odG - CHOROID_GREEN * odR, 0.0, None) / (1.0 - CHOROID_GREEN * red)
    ratio = _blur(odR, 0.01 * dd) / (_blur(odG, 0.01 * dd) + 0.02)
    pigment = smoothstep(ratio, red + 0.20, red + 0.50)
    # (much darker in red than in green and faint in green: the choroid's — it lies behind the RPE)
    front *= 1.0 - smoothstep(ratio, 1.3, 2.0) * (1.0 - smoothstep(_blur(odG, 0.01 * dd), 0.12, 0.25))
    blood_um = front * (1.0 - pigment) / VESSEL_OD_PER_UM   # the thickness of the layer of blood, µm
    melanin_od = front * pigment                            # pigment: its density at the photo's green
    through = np.interp(blood_um, opt["blood_um"], opt["blood_t"]).astype(np.float32)
    through *= 10.0 ** (-opt["melanin"] * melanin_od / (VESSEL_OD_PER_UM / opt["green_blood"]))

    # --- 3. brighter than the retina around (maps of lesions: on the picture with a disc ≈ 48 px)
    q = min(1.0, 48.0 / dd)
    lw, lh = max(8, round(w * q)), max(8, round(h * q))
    small = (lambda a: cv2.resize(a, (lw, lh), interpolation=cv2.INTER_AREA)) if q < 1.0 else (lambda a: a)
    large = (lambda a: cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR)) if q < 1.0 else (lambda a: a)
    d_ = dd * q
    # (against the retina's brightness over a wide window: a plaque a few discs across stands out)
    wide = Gs / farG
    bright = np.clip(small(filled * wide / np.maximum(nG, 1e-3)) - 1.0, 0.0, None)   # (vessels filled: they do not cut a patch up)
    # paler too — green up against red? A patch of light on the photo is brighter in the retina's own colour.
    pale = _blur((bright + 1.0) / np.maximum(small(Rs / farR), 0.3), 0.05 * d_)
    is_pale = smoothstep(pale, 1.15, 1.45) if has_blue else np.ones_like(pale)
    blue = np.zeros_like(bright)
    if has_blue:
        Bs = _blur(B, 1.5)
        blue = _blur(np.clip(small(Bs / _ground(Bs, field, dd, 5.5)) - 1.0, 0.0, None), 0.06 * d_)
    # … large and pale: the sclera shows — no RPE (atrophy, scars), or something white lies over it → no glow
    # (vessels and pigment lying on a plaque do not cut it up: closed first; thin bright things — reflexes — opened away)
    big = cv2.morphologyEx(cv2.morphologyEx(bright, cv2.MORPH_CLOSE, _ellipse(0.16 * d_)), cv2.MORPH_OPEN, _ellipse(0.28 * d_))
    # … or bright with a sharp edge, whatever its colour on this photo (on a dark fundus the sclera shows
    # orange): a step up from the retina just outside it. A patch of light on the photo has no edge.
    is_bare = is_pale
    core = (big > 0.45).astype(np.uint8)
    if core.any():
        grown = cv2.dilate(core, _ellipse(0.3 * d_))
        count, label = cv2.connectedComponents(grown, connectivity=8)
        ring = (grown > 0) & (core == 0)
        mean = lambda m: np.bincount(label[m], weights=bright[m], minlength=count) / np.maximum(np.bincount(label[m], minlength=count), 1)   # noqa: E731
        step = (mean(core > 0) - mean(ring))[label] * (grown > 0)
        is_bare = np.maximum(is_pale, smoothstep(step, 0.30, 0.50) * (smoothstep(pale, 1.05, 1.15) if has_blue else 1.0))
    bare = cv2.morphologyEx(smoothstep(big, 0.28, 0.80) * is_bare, cv2.MORPH_CLOSE, _ellipse(0.12 * d_))
    if parts is not None:
        parts.update(bright=large(bright), pale=large(pale))
    # … small, very bright and pale: laser scars, small scars → less glow
    spot = smoothstep(bright, 0.55, 1.1) * (smoothstep(pale, 1.4, 1.7) if has_blue else 1.0)
    bare = np.maximum(bare, 0.7 * cv2.morphologyEx(spot, cv2.MORPH_OPEN, _ellipse(0.09 * d_)))
    # … small, soft, a little brighter, in the retina's own colour and no bluer: drusen
    yellow = np.zeros_like(bright)
    if has_blue:                                            # (no blue channel: a deposit cannot be told from a reflex)
        blob = bright - cv2.morphologyEx(bright, cv2.MORPH_OPEN, _ellipse(0.5 * d_))
        yellow = smoothstep(blob, 0.05, 0.22) * (1.0 - smoothstep(bright, 0.45, 0.8)) \
            * (1.0 - smoothstep(pale, 1.2, 1.4)) * (1.0 - bare)
        yellow *= 1.0 - smoothstep(blue / (_blur(bright, 0.06 * d_) + 0.06), 0.10, 0.40)    # (white: a reflex)
        yellow = cv2.morphologyEx(yellow, cv2.MORPH_OPEN, _ellipse(0.10 * d_))
    bare, yellow = large(_blur(bare, 0.03 * d_)), large(_blur(yellow, 0.025 * d_))

    rho = np.hypot(xx - cx, yy - cy) / max(r, 1.0)
    yellow *= 1.0 - smoothstep(rho, 0.86, 0.95)                             # (flare at the rim is no deposit)
    # --- 4. the optic disc: no RPE
    discm = np.zeros((h, w), np.float32)
    rd = None
    if disc is not None:
        lum = 0.3 * R + 0.59 * G + 0.11 * B
        lum = _blur(lum, 1.0) / _ground(_blur(lum, 1.0), field, dd)
        rd = _disc_radius(lum, field, disc, rd0) or (rd0 if sure else None)
    if rd is not None:
        t = np.hypot(xx - disc[0], yy - disc[1]) / rd
        discm = 1.0 - smoothstep(t, 0.95, 1.25)
        yellow *= smoothstep(t, 1.5, 2.3)                                   # (nothing bright right around it)
    # --- 5. lipofuscin on plain retina, and the macular pigment in front of it — by eccentricity
    lipo = np.full((h, w), float(glow(20.0)), np.float32)                   # (no fovea known: as the mid-periphery)
    pigment_t = np.ones((h, w), np.float32)
    if fovea is not None:
        ex, ey = (xx - fovea[0]) * deg, (yy - fovea[1]) * deg
        temporal = 0.0
        if disc is not None and abs(fovea[0] - disc[0]) > 1.0:              # (temporal: away from the disc)
            temporal = math.copysign(1.0, fovea[0] - disc[0]) * ex / np.maximum(ecc, 1e-3)
        lipo = glow(ecc, temporal, -ey / np.maximum(ecc, 1e-3)).astype(np.float32)
        pigment_t = np.interp(MP_PEAK * 10.0 ** (-MP_SLOPE * ecc), opt["macular_od"], opt["macular_t"]).astype(np.float32)
        yellow *= smoothstep(ecc, 1.2, 2.4)                                 # (the foveal reflex is no deposit)
    # drusen: the middle a little less, a ring around a little more
    ring = np.clip(_blur(yellow, 0.03 * dd) - yellow, 0.0, 1.0) * 2.0
    lipo = lipo * (1.0 - DRUSEN[0] * yellow + DRUSEN[1] * np.clip(ring, 0.0, 1.0))

    # --- together: what glows × what gets through
    gone = 1.0 - (1.0 - bare) * (1.0 - discm)
    af = (lipo * (1.0 - gone) + NO_RPE * gone) * pigment_t * through
    af *= 1.0 - 0.12 * np.clip(rho, 0.0, 1.0) ** 3                          # the instrument: less light at the rim
    af = _blur(af, 0.5 + 0.0007 * max(h, w))                                # … soft
    if grain:                                                               # … and few photons: grain ∝ √signal,
        rng = np.random.default_rng(seed)                                   #   its size a scanning laser's pixel (≈ 0.04°)
        n = rng.standard_normal((max(8, round(h * deg / 0.04)), max(8, round(w * deg / 0.04)))).astype(np.float32)
        n = cv2.resize(n, (w, h), interpolation=cv2.INTER_LINEAR)
        af = af + n / max(float(n.std()), 1e-3) * (GRAIN * grain) * np.sqrt(np.maximum(af, 0.0))
    out = np.clip(af * (WHITE * 255.0) * alpha, 0, 255).astype(np.uint8)
    if k < 1.0:
        out = cv2.resize(out, (W, H), interpolation=cv2.INTER_CUBIC)
    if parts is not None:
        parts.update(green=nG, vessels=np.clip(fineG / 0.15, 0.0, 1.0), blood_um=blood_um, melanin=melanin_od,
                     through=through, white=bare, yellow=yellow, disc_mask=discm, lipofuscin=lipo,
                     macula=pigment_t, disc=disc, fovea=fovea, disc_radius=rd, disc_diameter=dd, scale=k,
                     degrees_per_pixel=deg, vessel_red=red, has_blue=has_blue)
    return cv2.merge([out, out, out])


# ---------------------------------------------------------------------------
# the comparison sheet (docs/pseudo_af.jpg): the program's own sample photos
# ---------------------------------------------------------------------------
SAMPLES = Path(__file__).resolve().parents[1] / "fundusview" / "sample_photos"
SHEET = (   # file, what the pair is to show
    ("normal_od.jpg", "정상 — 혈관 · 유두는 검게, 황반은 어둡게"),
    ("rvo_branch.jpg", "분지 정맥폐쇄 — 출혈은 빛을 막아 검게"),
    ("amd_soft_drusen.jpg", "연성 드루젠 — 가운데는 조금 어둡게, 둘레는 조금 밝게"),
    ("myopia_patchy_atrophy.jpg", "반점 모양 위축 — RPE가 없는 곳은 검게"),
    ("myopia_crescent.jpg", "유두 주위 위축 — 검게"),
    ("rp_bone_spicules.jpg", "망막색소변성 — 색소는 검게"),
    ("rvo_central.jpg", "중심 정맥폐쇄 — 출혈"),
    ("mh_full_thickness_os.jpg", "황반원공"),
)


def _sample_marks(name: str, w: int, h: int):
    """The disc and the fovea a sample photo is marked with (None: not marked)."""
    disc = fovea = None
    for p in json.loads((SAMPLES / "samples.json").read_text("utf-8"))["photos"]:
        if p["file"] != name:
            continue
        for m in p.get("marks", []):
            label = m["label"]
            if disc is None and label.startswith("시신경 유두"):
                disc = (m["x"] * w, m["y"] * h)
            if fovea is None and (label == "황반" or label.startswith(("황반 —", "황반 중심", "황반원공"))):
                fovea = (m["x"] * w, m["y"] * h)
    return disc, fovea


def sheet(out: Path, cols: int = 2, tile: int = 360) -> None:
    """Colour | pseudo-AF pairs of ``SHEET``, numbered (the notes are in docs/pseudo_af.md)."""
    font = ImageFont.load_default(22)
    cells = []
    for n, (name, _note) in enumerate(SHEET, 1):
        rgb = imaging.load_rgb(SAMPLES / name)
        h, w = rgb.shape[:2]
        disc, fovea = _sample_marks(name, w, h)
        af = pseudo_af(rgb, disc=disc, fovea=fovea, sure=disc is not None)
        pair = Image.fromarray(np.concatenate([rgb, af], axis=1))
        pair.thumbnail((2 * tile, tile), Image.Resampling.LANCZOS)
        cell = Image.new("RGB", (2 * tile, tile), (16, 16, 16))
        cell.paste(pair, ((2 * tile - pair.width) // 2, (tile - pair.height) // 2))
        ImageDraw.Draw(cell).text((8, 4), str(n), fill=(255, 255, 255), font=font, stroke_width=2, stroke_fill=(0, 0, 0))
        cells.append(cell)
    rows = math.ceil(len(cells) / cols)
    page = Image.new("RGB", (cols * 2 * tile + (cols - 1) * 12, rows * tile + (rows - 1) * 12), (16, 16, 16))
    for i, cell in enumerate(cells):
        page.paste(cell, ((i % cols) * (2 * tile + 12), (i // cols) * (tile + 12)))
    page.save(out, quality=88)


def constants() -> str:
    """What the spectra give for each excitation, and the glow by eccentricity (docs/pseudo_af.md quotes it)."""
    out = []
    for wave in BANDS:
        o = optics(wave)
        blood = np.interp([25.0, 50.0, 100.0, 150.0], o["blood_um"], o["blood_t"])
        out += [f"{wave}: excitation {o['excitation']:g} nm, the glow kept {o['band'][0]:g} … {o['band'][1]:g} nm",
                "  a layer of blood 25 / 50 / 100 / 150 µm thick lets through  " + " / ".join(f"{v:.3f}" for v in blood),
                f"  macular pigment of density {MP_PEAK:g} (at 460 nm) lets through  "
                f"{float(np.interp(MP_PEAK, o['macular_od'], o['macular_t'])):.3f}",
                f"  melanin: its density for the AF signal = {o['melanin']:.3f} × its density at {GREEN[0]:g} nm"]
    out.append(f"blood as the photo's green channel sees it: a density of {optics()['green_blood']:.5f} per µm")
    ecc = (0, 1, 2, 4, 7, 11, 15, 20, 30)
    out.append("lipofuscin's glow at " + " / ".join(str(e) for e in ecc) + "° temporal of the fovea (1 at 7°):")
    out.append("  " + " / ".join(f"{float(glow(e, 1.0, 0.0)):.2f}" for e in ecc))
    return "\n".join(out)


def _xy(text: str | None):
    if not text:
        return None
    x, y = (float(v) for v in text.split(","))
    return x, y


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="모의 자가형광: 컬러 안저 사진을 자가형광 사진처럼")
    ap.add_argument("photos", nargs="*", type=Path)
    ap.add_argument("--out", type=Path, help="where the pictures go (default: beside each photo)")
    ap.add_argument("--pair", action="store_true", help="colour | pseudo-AF side by side")
    ap.add_argument("--green", action="store_true", help="green excitation (532 nm): the fovea less dark")
    ap.add_argument("--fov", type=float, help="the camera's field of view in degrees (default: 45)")
    ap.add_argument("--disc", help="the optic disc's centre, X,Y in pixels (default: found)")
    ap.add_argument("--fovea", help="the fovea, X,Y in pixels (default: found)")
    ap.add_argument("--no-grain", action="store_true")
    ap.add_argument("--sheet", type=Path, help="write the comparison sheet of docs/pseudo_af.md here")
    ap.add_argument("--constants", action="store_true", help="print what the absorption spectra give")
    a = ap.parse_args(argv)
    if a.constants:
        print(constants())
    if a.sheet:
        sheet(a.sheet)
        print(a.sheet)
    for path in a.photos:
        rgb = imaging.load_rgb(path)
        cam = None
        if a.fov:
            cx, cy, r = imaging.detect_circle(rgb)
            cam = placement.Camera(cx, cy, r, a.fov, "external")
        af = pseudo_af(rgb, cam=cam, disc=_xy(a.disc), fovea=_xy(a.fovea), sure=bool(a.disc),
                       wave="green" if a.green else "blue", grain=0.0 if a.no_grain else 1.0)
        if a.pair:
            af = np.concatenate([rgb, af], axis=1)
        dest = (a.out or path.parent) / f"{path.stem}_af.jpg"
        dest.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(af).save(dest, quality=92)
        print(dest)
    if not (a.sheet or a.photos or a.constants):
        ap.print_usage()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
