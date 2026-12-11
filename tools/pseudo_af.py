"""모의 자가형광 (pseudo-FAF): a colour fundus photo rendered the way an autofluorescence photo of the
same eye would look. A trial — not part of the viewer (docs/pseudo_af.md has what it shows and what
it cannot).

    python tools/pseudo_af.py PHOTO [PHOTO …] [--out DIR] [--pair] [--green] [--fov 45]
                              [--disc X,Y] [--fovea X,Y] [--no-grain]
    python tools/pseudo_af.py --sheet docs/pseudo_af.jpg      # the comparison sheet of docs/pseudo_af.md

A colour photo holds no fluorescence: nothing here is measured. What an AF photo shows is worked out
from what the colour photo does show, by the rules AF photos follow:

* the RPE's lipofuscin glows evenly                      → an even grey ground (the photo's colour and
                                                           its uneven light are taken out)
* blood absorbs the exciting light                       → vessels and haemorrhages black
* the optic disc has no RPE                              → black
* macular pigment absorbs the blue excitation            → the fovea dark, fading over ~1.5 disc diameters
* where the RPE is gone (atrophy, scars: pale, white)    → dark, with a faint bright junction
* pigment clumps block the light                         → dark
* deposits (drusen, flecks: small, soft, yellow)         → a little brighter
* reflected light does not pass the barrier filter       → sheen and reflexes are not shown
* a mean of a few dim frames                             → soft and grainy

What a colour photo does not show, it cannot give: lipofuscin that has changed where the retina still
looks the same (the patterns of early AMD, the ring of retinitis pigmentosa, the tracks of central
serous chorioretinopathy …). The picture is an illustration, not an examination.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fundusview import imaging, placement  # noqa: E402

DISC_FOVEA_DD = 2.65        # disc ↔ fovea, in disc diameters
DISC_RADIUS_DEG = 3.8       # a disc's radius at the eye's centre (as imaging.detect_landmarks takes it)
# how strong each thing is drawn (0 = not at all)
GROUND = 0.44               # the grey of plain retina (of white)
VESSEL, WHITE, DISC = 0.66, 0.82, 0.86          # how much darker: vessels · atrophy and scars · the disc
YELLOW, JUNCTION = 0.40, 0.25                   # how much brighter: deposits · the rim of atrophy
MACULA = {"blue": (0.40, 0.24), "green": (0.16, 0.12)}   # the fovea's core and its wider shade
GRAIN = 0.055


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


def _even(a: np.ndarray, field: np.ndarray, dd: float, window: float = 2.2) -> np.ndarray:
    """``a`` against the retina's own brightness around each place (1 = as bright as the retina there).

    The retina's brightness: what is left when the small things are taken away — dark ones (vessels,
    haemorrhages, pigment: a closing over half a disc diameter) and bright ones (drusen, exudates,
    scars: an opening) — then the local median over ``window`` disc diameters, and a blur. A patch of
    light on the photo larger than the window is followed (and thereby taken out); a plaque of atrophy
    smaller than the window stands out of it. Values are capped first, so that the middle of a plaque
    larger than the window stands out still."""
    h, w = a.shape
    q = min(1.0, 40.0 / dd)                                     # (a disc ≈ 40 px: smooth things, large windows)
    sw, sh = max(8, round(w * q)), max(8, round(h * q))
    s = cv2.resize(a, (sw, sh), interpolation=cv2.INTER_AREA)
    f = cv2.resize(field.astype(np.float32), (sw, sh), interpolation=cv2.INTER_AREA) > 0.5
    if f.sum() < 16:
        return np.ones_like(a)
    v = s[f]
    med = float(np.median(v))
    lo, top = float(np.percentile(v, 5)), max(min(float(np.percentile(v, 90)), 1.6 * med), 2.0)
    c = np.clip(cv2.GaussianBlur(s, (0, 0), 1.0), lo, top)
    c[~f] = med
    se = _ellipse(0.5 * dd * q)
    c = cv2.morphologyEx(cv2.morphologyEx(c, cv2.MORPH_CLOSE, se), cv2.MORPH_OPEN, se)
    c8 = np.clip(np.rint(c * (255.0 / top)), 0, 255).astype(np.uint8)
    k = max(5, int(round(window * dd * q)) | 1)
    k = max(3, min(k, (min(sw, sh) - 1) | 1))
    back = cv2.medianBlur(c8, k).astype(np.float32) * (top / 255.0)
    back = cv2.GaussianBlur(back, (0, 0), max(1.0, 0.45 * dd * q), borderType=cv2.BORDER_REPLICATE)
    back = cv2.resize(back, (w, h), interpolation=cv2.INTER_LINEAR)
    n = a / np.maximum(back, 1.0)
    return n / max(float(np.median(n[field])), 1e-3)            # (plain retina = 1)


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


def pseudo_af(rgb: np.ndarray, *, cam: "placement.Camera | None" = None, disc=None, fovea=None,
              laterality: str | None = None, sure: bool = False, wave: str = "blue", max_side: int = 1600,
              grain: float = 1.0, seed: int = 1, parts: dict | None = None) -> np.ndarray:
    """``rgb`` (uint8 colour fundus photo) as a grey pseudo-autofluorescence photo (uint8, H × W × 3).

    ``cam``: the photo's camera (image circle and field of view — placement.Camera); without one the
    image circle is found and a 45° camera assumed. ``disc`` / ``fovea``: (x, y) pixels, as the viewer
    keeps them for a photo; both None: found here (imaging.detect_landmarks). ``sure``: the disc is
    known to be one (set by hand) — else it is drawn only where a bright blob of a disc's size is.
    ``wave``: "blue" (488 nm: the fovea dark) or "green" (532 nm: macular pigment absorbs less).
    ``grain``: 0 = none. ``parts``: filled with the maps the picture is made of (for looking into it).

    Worked out on the photo reduced to ``max_side`` (an AF photo is soft) and enlarged again."""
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

    nG = _even(_blur(G, 0.6), field, dd)

    # --- 1. vessels: the dark lines a closing fills on the evened green — blacker than in colour.
    #        Lines darker than the *retina*: the retina between two scars or drusen is no vessel, so
    #        the closing runs on the picture with everything brighter than the retina levelled.
    qv = min(1.0, 90.0 / dd)                                # (reduced so that the widest vessel is ~14 px)
    gv = cv2.resize(nG, (max(8, round(w * qv)), max(8, round(h * qv))), interpolation=cv2.INTER_AREA) if qv < 1.0 else nG
    gc = np.minimum(gv, 1.03)
    hat = cv2.morphologyEx(gc, cv2.MORPH_CLOSE, _ellipse(dd * qv * 0.16)) - gc
    filled = gv + hat
    ves = np.clip(hat / 0.22, 0.0, 1.0)
    if qv < 1.0:
        ves = cv2.resize(ves, (w, h), interpolation=cv2.INTER_LINEAR)
        filled = cv2.resize(filled, (w, h), interpolation=cv2.INTER_LINEAR)

    # --- 2. dark in green and not a vessel: haemorrhage, pigment, the macula's own shade (a soft knee:
    #        the retina's fine mottling is hardly shown, and no threshold cuts noise into specks)
    dip = np.clip(1.0 - _blur(filled, 0.012 * dd), 0.0, 1.0)
    dark = np.clip(1.0 - 1.3 * dip * dip / (dip + 0.05), 0.0, 1.0)

    # --- 3. brighter than the retina around (maps of lesions: on the picture with a disc ≈ 48 px)
    q = min(1.0, 48.0 / dd)
    lw, lh = max(8, round(w * q)), max(8, round(h * q))
    small = (lambda a: cv2.resize(a, (lw, lh), interpolation=cv2.INTER_AREA)) if q < 1.0 else (lambda a: a)
    large = (lambda a: cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR)) if q < 1.0 else (lambda a: a)
    d_ = dd * q
    # (against the retina's brightness over a wide window: a plaque a few discs across stands out)
    wide = _even(_blur(G, 0.6), field, dd, 5.5)
    bright = np.clip(small(filled * wide / np.maximum(nG, 1e-3)) - 1.0, 0.0, None)   # (vessels filled: they do not cut a patch up)
    # paler too — green up against red? A patch of light on the photo is brighter in the retina's own colour.
    pale = _blur((bright + 1.0) / np.maximum(small(_even(_blur(R, 0.6), field, dd, 5.5)), 0.3), 0.05 * d_)
    is_pale = smoothstep(pale, 1.15, 1.45) if has_blue else np.ones_like(pale)
    # … large and pale: no RPE (atrophy, scars), or something lying over it → dark
    # (vessels and pigment lying on a plaque do not cut it up: closed first; thin bright things — reflexes — opened away)
    big = cv2.morphologyEx(cv2.morphologyEx(bright, cv2.MORPH_CLOSE, _ellipse(0.16 * d_)), cv2.MORPH_OPEN, _ellipse(0.28 * d_))
    white = cv2.morphologyEx(smoothstep(big, 0.28, 0.80) * is_pale, cv2.MORPH_CLOSE, _ellipse(0.12 * d_))
    # … small, very bright and pale: laser scars, plaques of exudate → dark, less so
    spot = smoothstep(bright, 0.55, 1.1) * (smoothstep(pale, 1.4, 1.7) if has_blue else 1.0)
    white = np.maximum(white, 0.7 * cv2.morphologyEx(spot, cv2.MORPH_OPEN, _ellipse(0.09 * d_)))
    # … small, soft, a little brighter, in the retina's own colour and no bluer: deposits → a little brighter
    yellow = np.zeros_like(bright)
    if has_blue:                                            # (no blue channel: a deposit cannot be told from a reflex)
        blob = bright - cv2.morphologyEx(bright, cv2.MORPH_OPEN, _ellipse(0.5 * d_))
        yellow = smoothstep(blob, 0.05, 0.22) * (1.0 - smoothstep(bright, 0.45, 0.8)) \
            * (1.0 - smoothstep(pale, 1.2, 1.4)) * (1.0 - white)
        blue = _blur(np.clip(small(_even(_blur(B, 1.5), field, dd, 5.5)) - 1.0, 0.0, None), 0.06 * d_)
        yellow *= 1.0 - smoothstep(blue / (_blur(bright, 0.06 * d_) + 0.06), 0.10, 0.40)    # (white: a reflex)
        yellow = cv2.morphologyEx(yellow, cv2.MORPH_OPEN, _ellipse(0.10 * d_))
    white, yellow = large(_blur(white, 0.03 * d_)), large(_blur(yellow, 0.025 * d_))
    rim = np.clip(_blur(white, 0.10 * dd) - white, 0.0, 1.0)               # the junctional zone of atrophy

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    rho = np.hypot(xx - cx, yy - cy) / max(r, 1.0)
    yellow *= 1.0 - smoothstep(rho, 0.86, 0.95)                             # (flare at the rim is no deposit)
    # --- 4. the optic disc: no RPE → black, rim included; nothing bright right around it
    discm = np.zeros((h, w), np.float32)
    rd = None
    if disc is not None:
        lum = _even(_blur(0.3 * R + 0.59 * G + 0.11 * B, 1.0), field, dd)
        rd = _disc_radius(lum, field, disc, rd0) or (rd0 if sure else None)
    if rd is not None:
        t = np.hypot(xx - disc[0], yy - disc[1]) / rd
        discm = 1.0 - smoothstep(t, 0.95, 1.25)
        near = 1.0 - smoothstep(t, 1.5, 2.3)
        yellow *= 1.0 - near
        rim *= 1.0 - near
    # --- 5. macular pigment (absorbs the excitation) and denser melanin: the fovea is dark
    mac = np.ones((h, w), np.float32)
    if fovea is not None:
        t = np.hypot(xx - fovea[0], yy - fovea[1]) / dd
        a1, a2 = MACULA.get(wave, MACULA["blue"])
        mac = 1.0 - a1 * np.exp(-t ** 2 / (2 * 0.30 ** 2)) - a2 * np.exp(-t ** 2 / (2 * 0.85 ** 2))
        mac *= 1.0 + 0.10 * np.exp(-((t - 2.3) / 1.6) ** 2)                # lipofuscin: most around the macula
        yellow *= smoothstep(t, 0.2, 0.4)                                  # (the foveal reflex is no deposit)

    # --- together
    af = GROUND * dark
    af *= 1.0 - VESSEL * ves
    af *= 1.0 - WHITE * white
    af *= 1.0 - DISC * discm
    af *= mac
    af *= 1.0 + YELLOW * yellow + JUNCTION * rim
    af *= 1.0 - 0.22 * np.clip(rho, 0.0, 1.0) ** 2.5                        # less signal towards the rim
    af = _blur(af, 0.5 + 0.0010 * max(h, w))                                # an AF photo is soft …
    if grain:                                                               # … and grainy
        rng = np.random.default_rng(seed)
        af *= 1.0 + _blur(rng.standard_normal((h, w)).astype(np.float32), 0.8) * (GRAIN * grain)
    out = np.clip(af * 255.0 * alpha, 0, 255).astype(np.uint8)
    if k < 1.0:
        out = cv2.resize(out, (W, H), interpolation=cv2.INTER_CUBIC)
    if parts is not None:
        parts.update(green=nG, dark=dark, vessels=ves, white=white, yellow=yellow, disc_mask=discm, macula=mac,
                     junction=rim, disc=disc, fovea=fovea, disc_radius=rd, disc_diameter=dd, scale=k,
                     has_blue=has_blue)
    return cv2.merge([out, out, out])


# ---------------------------------------------------------------------------
# the comparison sheet (docs/pseudo_af.jpg): the program's own sample photos
# ---------------------------------------------------------------------------
SAMPLES = Path(__file__).resolve().parents[1] / "fundusview" / "sample_photos"
SHEET = (   # file, what the pair is to show
    ("normal_od.jpg", "정상 — 혈관 · 유두는 검게, 황반은 어둡게"),
    ("rvo_branch.jpg", "분지 정맥폐쇄 — 출혈은 빛을 막아 검게"),
    ("amd_soft_drusen.jpg", "연성 드루젠 — 조금 밝게"),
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
    a = ap.parse_args(argv)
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
    if not a.sheet and not a.photos:
        ap.print_usage()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
