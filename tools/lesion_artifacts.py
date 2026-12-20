"""Photo artifacts painted on a fundus drawing — what the lesion model must learn to leave alone (train_lesions.py).

A fundus camera's artifacts look like lesions at a glance, and are told apart by their look:

* **lens / sensor dust** — a soft round blot, darker (or a little brighter) than round it, with no sharp edge,
  0.4 – 2° across: at the same place in every photo of that camera (``fundusview/lesions.py`` checks that too);
* **light reflexes** — the bright sheen of the nerve fibre layer in young eyes (fine bright striations along the
  arcades), the bright central line of a big vessel, a small bright dot on the fovea;
* **rim glare** — a bright, often yellow-white crescent along part of the image circle's edge;
* **eyelash shadow** — a dark, blurred band reaching in from the edge.

``paint(img, M, rs)`` draws a few of them on ``img`` (uint8 RGB, the drawing at 20 px a degree with the image circle
lit and black round it) away from the lesions of ``M`` (the masks, same size) — and returns the new picture and the
mask of where it painted (for the measure). The masks themselves are not changed: an artifact is not a lesion.
"""
from __future__ import annotations

import cv2
import numpy as np

PPD = 20.0


def _circle(img: np.ndarray):
    lit = img.max(axis=2) > 12
    ys, xs = np.nonzero(lit)
    if len(xs) < 100:
        h, w = img.shape[:2]
        return w / 2.0, h / 2.0, min(w, h) / 2.0, lit
    cx, cy = (xs.min() + xs.max()) / 2.0, (ys.min() + ys.max()) / 2.0
    r = max(xs.max() - xs.min(), ys.max() - ys.min()) / 2.0
    return cx, cy, r, lit


def _free(M, x, y, rad) -> bool:
    """No lesion within ``rad`` (+ a margin) of (x, y)."""
    if M is None:
        return True
    h, w = M.shape[:2]
    r = int(rad * 1.6) + 6
    x0, y0, x1, y1 = max(0, int(x) - r), max(0, int(y) - r), min(w, int(x) + r), min(h, int(y) + r)
    return x1 <= x0 or y1 <= y0 or float(M[y0:y1, x0:x1].max()) < 0.05


def _spot(shape, x, y, rad):
    h, w = shape
    yy, xx = np.ogrid[0:h, 0:w]
    d2 = ((xx - x) ** 2 + (yy - y) ** 2) / max(rad, 1.0) ** 2
    return np.exp(-d2 * 1.6).astype(np.float32)


def dust(img, M, rs, lit, cx, cy, r, painted):
    """Soft blots: darker (most) or a little brighter, some a ring (an out-of-focus speck)."""
    out = img.astype(np.float32)
    for _ in range(rs.randint(1, 5)):
        for _try in range(20):
            a, t = rs.uniform(0, 2 * np.pi), np.sqrt(rs.uniform(0, 0.85))
            x, y = cx + np.cos(a) * t * r, cy + np.sin(a) * t * r
            rad = rs.uniform(0.4, 2.0) * PPD / 2.0
            if _free(M, x, y, rad):
                break
        else:
            continue
        g = _spot(img.shape[:2], x, y, rad)
        if rs.rand() < 0.3:                              # a ring: dark edge, paler middle
            g = np.clip(g - 0.8 * _spot(img.shape[:2], x, y, rad * 0.55), 0, 1)
        k = rs.uniform(0.07, 0.25) * (1 if rs.rand() < 0.75 else -0.6)    # dark (or brighter) by this at the middle
        out *= (1.0 - k * g)[..., None]
        painted |= g > 0.25
    return np.clip(out, 0, 255)


def _vessels(img, lit):
    g = img[..., 1].astype(np.uint8)
    bh = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
    v = (bh > max(8.0, np.percentile(bh[lit], 88))) & lit
    v = cv2.morphologyEx(v.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return v


def reflex(img, M, rs, lit, cx, cy, r, painted):
    """Light reflexes: the central bright line of big vessels, the nerve fibre sheen (bright striations along the
    vessels, in a patch), a small foveal dot."""
    out = img.astype(np.float32)
    h, w = img.shape[:2]
    v = _vessels(img, lit)
    big = cv2.morphologyEx(v, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    if big.any() and rs.rand() < 0.8:                   # the central reflex: a thin line inside the big vessels only
        core = cv2.erode(big, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        core = cv2.GaussianBlur(core.astype(np.float32), (0, 0), 0.7)
        gain = rs.uniform(18, 45)
        free = np.ones((h, w), np.float32) if M is None else (cv2.dilate((M.max(axis=2) > 0.05).astype(np.uint8),
                                                                         np.ones((15, 15), np.uint8)) == 0)
        out += (gain * core * free)[..., None] * np.array([1.0, 0.95, 0.8], np.float32)
        painted |= (core * free) > 0.3
    for _ in range(rs.randint(1, 4)):                   # the sheen: striations near vessels in a soft patch
        for _try in range(20):
            a, t = rs.uniform(0, 2 * np.pi), np.sqrt(rs.uniform(0.05, 0.8))
            x, y = cx + np.cos(a) * t * r, cy + np.sin(a) * t * r
            rad = rs.uniform(2.0, 6.0) * PPD / 2.0
            if _free(M, x, y, rad * 0.6):
                break
        else:
            continue
        patch = _spot((h, w), x, y, rad)
        ang = np.arctan2(y - cy, x - cx) + np.pi / 2 + rs.uniform(-0.3, 0.3)    # striations round the middle
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        stripes = 0.5 + 0.5 * np.sin(((xx - x) * np.cos(ang) + (yy - y) * np.sin(ang)) * rs.uniform(0.5, 1.1))
        noise = cv2.GaussianBlur(rs.rand(h, w).astype(np.float32), (0, 0), 1.2)
        sheen = patch * (0.55 * stripes ** 3 + 0.45 * noise)
        out += (rs.uniform(20, 55) * sheen)[..., None] * np.array([1.0, 1.0, 0.85], np.float32)
        painted |= sheen > 0.3
    if rs.rand() < 0.5:                                 # a small bright foveal reflex at the middle (2.5° off the disc-free side)
        x, y = cx + rs.uniform(-0.15, 0.15) * r, cy + rs.uniform(-0.1, 0.1) * r
        rad = rs.uniform(0.12, 0.3) * PPD
        if _free(M, x, y, rad):
            g = _spot((h, w), x, y, rad)
            out += (rs.uniform(40, 90) * g)[..., None]
            painted |= g > 0.3
    return np.clip(out, 0, 255) * lit[..., None]


def rim(img, M, rs, lit, cx, cy, r, painted):
    """A bright crescent along part of the edge (flash glare) or a dark blurred band from the edge (lash)."""
    out = img.astype(np.float32)
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dist = np.hypot(xx - cx, yy - cy)
    ang = np.arctan2(yy - cy, xx - cx)
    a0, span = rs.uniform(-np.pi, np.pi), rs.uniform(0.4, 1.6)
    da = np.abs((ang - a0 + np.pi) % (2 * np.pi) - np.pi)
    along = np.clip(1.0 - da / span, 0, 1) ** 0.7
    if rs.rand() < 0.6:                                 # glare
        width = rs.uniform(1.0, 4.0) * PPD
        g = along * np.clip(1.0 - (r - dist) / width, 0, 1) ** 2
        g = cv2.GaussianBlur(g, (0, 0), 2.0)
        out += (rs.uniform(50, 120) * g)[..., None] * np.array([1.0, 0.95, rs.uniform(0.6, 0.95)], np.float32)
    else:                                               # lash shadow: a curved dark band reaching in
        band = np.zeros((h, w), np.float32)
        x0, y0 = cx + np.cos(a0) * r, cy + np.sin(a0) * r
        L = rs.uniform(3, 9) * PPD
        x1, y1 = x0 - np.cos(a0 + rs.uniform(-0.6, 0.6)) * L, y0 - np.sin(a0 + rs.uniform(-0.6, 0.6)) * L
        cv2.line(band, (int(x0), int(y0)), (int(x1), int(y1)), 1.0, int(rs.uniform(0.8, 2.5) * PPD))
        g = cv2.GaussianBlur(band, (0, 0), rs.uniform(7, 15))
        out *= (1.0 - rs.uniform(0.25, 0.5) * g)[..., None]
    painted |= np.abs(out - img.astype(np.float32)).max(axis=2) > 12
    return np.clip(out, 0, 255) * lit[..., None]


def paint(img: np.ndarray, M: np.ndarray | None, rs: np.random.RandomState, kinds=("dust", "reflex", "rim")):
    """A few artifacts on ``img`` away from the lesions of ``M``: ``(picture, painted mask)``."""
    cx, cy, r, lit = _circle(img)
    painted = np.zeros(img.shape[:2], bool)
    out = img
    use = [k for k in kinds if rs.rand() < 0.75] or [kinds[rs.randint(len(kinds))]]
    for k in use:
        out = {"dust": dust, "reflex": reflex, "rim": rim}[k](out, M, rs, lit, cx, cy, r, painted)
    return np.ascontiguousarray(np.clip(out, 0, 255).astype(np.uint8)), painted
