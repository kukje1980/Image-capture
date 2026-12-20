"""학습한 망막박리 찾기 (0.13.71): whether a photo shows a detached retina, and where — learned from photos
of eyes with a retinal detachment, not read off a rule.

Before, 자동으로 찾기 took the part of the fundus paler and less red than the rest (``detach.paleness``).
On a normal photo that is the bright middle round the disc and the macula, so a retina with nothing wrong
was lifted there. What a detached retina looks like on a photo is something else — the corrugated folds,
the grey-olive tone, the dark wavy vessels over it — and that is a pattern to learn, not a threshold.

The model: the first layers of MobileNetV2 (to ``block_13_expand_relu``: 0.6 M weights, trained on
ImageNet, Apache 2.0) read the photo at about 10 pixels a degree and give 576 numbers for every cell of
16 × 16 px (1.6°). A linear head on those says, for each cell, how much it looks like detached retina.
The head was fitted (``tools/train_detach.py``) on the 1000 photos of JSIEC
(https://zenodo.org/records/3477553 — 57 of them rhegmatogenous detachments, 943 other things: normal
eyes, 37 other diseases, blurred photos) as a multiple-instance problem: every cell of a photo without a
detachment is "not detached"; of a photo with one, the most detachment-like third of the cells must be.
``docs/detach_learn.md`` has the numbers (five-fold cross-validation) and what they do not cover.

Reading a photo (:func:`find`):

1. the square round the image circle, drawn at ``PPD`` pixels a degree (a 45° photo: 448 px, as the model
   learned; a 176° photo: 1760 px, read in overlapping tiles of 448 px), and its mirror image — the two
   answers averaged;
2. a photo-level decision on every 45° window of the field: the mean of the most detachment-like 30 % of
   its cells must be over ``SCORE`` (``SCORE_WIDE`` on a wide field, where there are many windows) — else
   nothing is detached, whatever single cells say;
3. the range: the cells over ``CELL_ON`` in and round such windows, as connected patches large enough to
   be one — and on a wide field not a patch that lies in the posterior pole only (a rhegmatogenous
   detachment comes from the periphery).

Run by OpenCV's ``cv2.dnn`` (the program brings OpenCV already): no other library is needed.
An estimate for explaining, as all of 망막박리 (추정): it can miss a detachment (the range is then drawn by
hand) and, more rarely, find one where there is none.
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

FIELD_DEG = 45.0            # the photos the model learned from show about this much …
SIDE = 448                  # … drawn this wide
PPD = SIDE / FIELD_DEG      # pixels a degree the model reads at (≈ 10)
CELL = 16                   # one cell of the answer: 16 × 16 px (1.6°)
WINDOW = SIDE // CELL       # the window of a photo-level decision: 28 cells (45°)
STEP = 4                    # … moved by this many cells over a wider field
TOP = 0.30                  # the share of a window's cells whose mean is its score (as the head was fitted)
VALID = 0.5                 # a window with less fundus than this share of its cells is not judged
SCORE = 2.0                 # a window over this: a detachment (0.13.92's head, fitted without JSIEC, on JSIEC's 986
                            # photos — a camera it has not seen: 35 of 57 detachments, 22 of 929 others, 17 of them
                            # blurred photos; 0.13.84 chose it by cross-validation; docs/detach_learn.md)
SCORE_WIDE = 2.5            # … on a wide field (many windows: 26 of 57 · 14 of 929 there)
WIDE_DEG = 50.0             # a field with this half-angle or more is "wide"
CELL_ON = 0.0               # a cell over this belongs to the range
NEAR = 0.6                  # … in a window whose score is at least this part of the best window's
MIN_CELLS = 24              # a patch smaller than this (≈ 60 square degrees) is no detachment
POLE_DEG = 30.0             # wide field: within this of the fovea (the field's middle) is the posterior pole …
POLE_SHARE = 0.7            # … a patch with this share of its cells there is not taken
LIT = 14.0                  # darker than this (mean of r g b, 0 … 255): not fundus
MARGIN = 6                  # a wider field is read in tiles of SIDE px: the outer cells of each (where it sees
                            # no neighbours) are thrown away
MODEL = Path(__file__).with_name("rd_model") / "detach.onnx"

_lock = threading.Lock()
_net = None
_error = ""


def problem() -> str:
    """Why the model cannot be used ("" when it can) — the file missing, or an OpenCV that cannot read it."""
    _load()
    return _error


def _load():
    global _net, _error
    if _net is None and not _error:
        try:
            if not MODEL.is_file():
                raise FileNotFoundError(str(MODEL))
            # (read from memory: a path with Korean letters is not opened by OpenCV on Windows)
            _net = cv2.dnn.readNetFromONNX(np.frombuffer(MODEL.read_bytes(), np.uint8))
        except Exception as e:  # noqa: BLE001 — whatever it is, 자동으로 찾기 then finds nothing
            _error = f"{type(e).__name__}: {e}"
    return _net


def _forward(tile: np.ndarray) -> np.ndarray:
    """The cell answers (logits, 28 × 28) of one tile (uint8 rgb, ``SIDE`` × ``SIDE``) — always this size:
    the size the model was written for (an older OpenCV reads no other rightly)."""
    net = _load()
    if net is None:
        raise RuntimeError(_error)
    assert tile.shape[:2] == (SIDE, SIDE)
    x = (tile.astype(np.float32) / 127.5 - 1.0)[None]
    with _lock:
        net.setInput(np.ascontiguousarray(x))
        out = net.forward()
    return np.asarray(out, np.float32).reshape(WINDOW, WINDOW)


def _starts(n: int) -> list[int]:
    """Where the tiles of a picture ``n`` px wide begin: evenly, whole cells, each overlapping the next by
    two margins or more."""
    if n <= SIDE:
        return [0]
    count = int(math.ceil((n - SIDE) / float(SIDE - (2 * MARGIN + 1) * CELL))) + 1     # (+ 1: the rounding)
    return sorted({int(round(v / CELL)) * CELL for v in np.linspace(0, n - SIDE, count)})


def cell_logits(img: np.ndarray) -> np.ndarray:
    """The cell answers of a picture of any size (its sides multiples of 32): read in tiles of ``SIDE`` px —
    each tile's rim, where it does not see its neighbours, left out (but at the picture's own edge), and
    where tiles overlap their answers averaged. A tile with nothing lit is not read."""
    h, w = img.shape[:2]
    if h < SIDE or w < SIDE:                        # smaller than a tile: in the middle of a black one
        H, W = max(h, SIDE), max(w, SIDE)
        y0, x0 = (H - h) // 2 // CELL * CELL, (W - w) // 2 // CELL * CELL
        big = np.zeros((H, W, 3), np.uint8)
        big[y0:y0 + h, x0:x0 + w] = img
        return cell_logits(big)[y0 // CELL:(y0 + h) // CELL, x0 // CELL:(x0 + w) // CELL]
    total = np.zeros((h // CELL, w // CELL), np.float32)
    weight = np.zeros_like(total)
    for y0 in _starts(h):
        for x0 in _starts(w):
            tile = img[y0:y0 + SIDE, x0:x0 + SIDE]
            if int(tile.max()) <= LIT:
                continue
            part = _forward(tile)
            a = 0 if y0 == 0 else MARGIN
            b = WINDOW if y0 + SIDE >= h else WINDOW - MARGIN
            c = 0 if x0 == 0 else MARGIN
            d = WINDOW if x0 + SIDE >= w else WINDOW - MARGIN
            cy0, cx0 = y0 // CELL, x0 // CELL
            total[cy0 + a:cy0 + b, cx0 + c:cx0 + d] += part[a:b, c:d]
            weight[cy0 + a:cy0 + b, cx0 + c:cx0 + d] += 1.0
    return total / np.maximum(weight, 1.0)


def canvas(rgb: np.ndarray, circle, tmax_deg: float) -> tuple[np.ndarray, float, float, float]:
    """The photo as the model reads it: the square round the image circle at ``PPD`` pixels a degree
    (black where the photo has nothing) — ``(picture, k, x0, y0)``: a photo pixel (x, y) is at
    ``((x - x0) * k, (y - y0) * k)`` of the picture."""
    cx, cy, R = (float(v) for v in circle)
    side = int(np.clip(round(2.0 * float(tmax_deg) * PPD / 32.0), 4, 96)) * 32      # (128 … 3072 px)
    r = max(1, int(round(R)))
    x0, y0 = int(round(cx)) - r, int(round(cy)) - r
    h, w = rgb.shape[:2]
    sq = np.zeros((2 * r, 2 * r, 3), np.uint8)
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x0 + 2 * r), min(h, y0 + 2 * r)
    if sx1 > sx0 and sy1 > sy0:
        sq[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = rgb[sy0:sy1, sx0:sx1, :3]
    interp = cv2.INTER_AREA if side < 2 * r else cv2.INTER_LINEAR
    return cv2.resize(sq, (side, side), interpolation=interp), side / (2.0 * r), float(x0), float(y0)


def lit_cells(img: np.ndarray) -> np.ndarray:
    """The cells that show fundus: lit, and within the image circle (the picture's inscribed circle)."""
    n = img.shape[0] // CELL
    lit = (img.astype(np.float32).mean(axis=2) > LIT).astype(np.float32)
    share = cv2.resize(lit, (n, n), interpolation=cv2.INTER_AREA)
    yy, xx = np.mgrid[0:n, 0:n]
    c = (n - 1) / 2.0
    return (share > 0.7) & ((xx - c) ** 2 + (yy - c) ** 2 <= (0.985 * n / 2.0) ** 2)


def smooth(L: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Each cell's answer with its eight neighbours' (those that show fundus), as the head was fitted."""
    v = valid.astype(np.float32)
    k = (3, 3)
    num = cv2.blur(L * v, k, borderType=cv2.BORDER_CONSTANT)
    den = cv2.blur(v, k, borderType=cv2.BORDER_CONSTANT)
    return np.where(valid, num / np.maximum(den, 1e-3), 0.0).astype(np.float32)


def window_scores(L: np.ndarray, valid: np.ndarray) -> list[tuple[float, int, int, int]]:
    """``(score, y, x, side)`` of every 45° window: the mean of its ``TOP`` most detachment-like cells
    (a field no wider than the window: the one window)."""
    n = L.shape[0]
    side = min(WINDOW, n)
    k = max(1, int(TOP * side * side))
    lm = np.where(valid, L, -1e4).astype(np.float32)
    at = sorted(set(list(range(0, n - side, STEP)) + [n - side]))
    out = []
    for y in at:
        for x in at:
            v = valid[y:y + side, x:x + side]
            if int(v.sum()) < max(k, VALID * side * side):
                continue
            part = lm[y:y + side, x:x + side].ravel()
            top = np.partition(part, part.size - k)[part.size - k:]
            out.append((float(top.mean()), y, x, side))
    return out


@dataclass
class Found:
    """What :func:`find` found: the cells of the range on the model's picture, and how sure it is."""
    cells: np.ndarray               # bool, n × n
    logit: np.ndarray               # the cells' answers (smoothed)
    score: float                    # the best window's
    k: float                        # photo pixel → picture pixel (see :func:`canvas`)
    x0: float
    y0: float

    def on_grid(self, shape, step: float) -> np.ndarray:
        """The range as a mask (0 / 1, float32) on a grid of every ``step``-th photo pixel."""
        h, w = shape
        soft = cv2.GaussianBlur(self.cells.astype(np.float32), (0, 0), 0.8)
        # grid (gx, gy) → photo (gx · step) → picture → cell
        a = step * self.k / CELL
        m = np.float32([[a, 0.0, -self.x0 * self.k / CELL - 0.5 + 0.5 * a],
                        [0.0, a, -self.y0 * self.k / CELL - 0.5 + 0.5 * a]])
        out = cv2.warpAffine(soft, m, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
        return (out > 0.5).astype(np.float32)


def read(rgb: np.ndarray, circle, tmax_deg: float):
    """``(L, valid, k, x0, y0)``: the smoothed cell answers of a photo (it and its mirror image averaged)
    and the cells that show fundus."""
    img, k, x0, y0 = canvas(rgb, circle, tmax_deg)
    L = 0.5 * (cell_logits(img) + cell_logits(np.ascontiguousarray(img[:, ::-1]))[:, ::-1])
    valid = lit_cells(img)
    return smooth(L, valid), valid, k, x0, y0


def find(rgb: np.ndarray, circle, tmax_deg: float, centre=None, avoid=None) -> Found | None:
    """The detached part of a photo, or None where the model sees no detachment (or cannot be run:
    :func:`problem`). ``centre``: the fovea (photo pixels; default the image circle's middle) — a wide
    field's posterior pole is round it. ``avoid``: ``(x, y, r)`` in photo pixels left out (the optic disc)."""
    if _load() is None:
        return None
    L, valid, k, x0, y0 = read(rgb, circle, tmax_deg)
    n = L.shape[0]
    yy, xx = np.mgrid[0:n, 0:n]
    if avoid is not None:
        ax, ay, ar = ((avoid[0] - x0) * k / CELL, (avoid[1] - y0) * k / CELL, avoid[2] * k / CELL)
        valid = valid & (np.hypot(xx + 0.5 - ax, yy + 0.5 - ay) > ar)
        L = np.where(valid, L, 0.0)
    wide = float(tmax_deg) >= WIDE_DEG
    need = SCORE_WIDE if wide else SCORE
    wins = window_scores(L, valid)
    best = max((w[0] for w in wins), default=-1e4)
    if best <= need:
        return None
    near = np.zeros((n, n), bool)
    for s, y, x, side in wins:
        if s > need and s >= NEAR * best:
            near[y:y + side, x:x + side] = True
    on = ((L > CELL_ON) & valid & near).astype(np.uint8)
    on = cv2.morphologyEx(on, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    on = cv2.morphologyEx(on, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) & valid.astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(on, connectivity=8)
    if centre is None:
        px, py = (n - 1) / 2.0, (n - 1) / 2.0
    else:
        px, py = (centre[0] - x0) * k / CELL - 0.5, (centre[1] - y0) * k / CELL - 0.5
    pole = np.hypot(xx - px, yy - py) * CELL / PPD < POLE_DEG
    cells = np.zeros((n, n), bool)
    for i in range(1, count):
        part = labels == i
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < MIN_CELLS:
            continue
        if wide and float((part & pole).sum()) > POLE_SHARE * area:
            continue                      # in the posterior pole only: not how a detachment lies
        cells |= part
    if not cells.any():
        return None
    return Found(cells, L, float(best), k, x0, y0)


def photo_score(rgb: np.ndarray, circle, tmax_deg: float) -> float:
    """The best window's score of a photo (for tools/train_detach.py and the tests)."""
    L, valid, *_ = read(rgb, circle, tmax_deg)
    return max((w[0] for w in window_scores(L, valid)), default=-1e4)


def field_of(rgb: np.ndarray) -> tuple[float, float, float]:
    """The image circle of a plain fundus photo with a black surround, from its lit part (the photos the
    model was fitted on carry no geometry)."""
    lit = rgb[..., :3].astype(np.float32).mean(axis=2) > LIT
    ys, xs = np.nonzero(lit)
    if len(xs) == 0:
        h, w = rgb.shape[:2]
        return w / 2.0, h / 2.0, min(w, h) / 2.0
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    return (x0 + x1) / 2.0, (y0 + y1) / 2.0, max(x1 - x0, y1 - y0) / 2.0


def _deg(cells: int) -> float:
    return cells * (CELL / PPD) ** 2


assert math.isclose(PPD * FIELD_DEG, SIDE)
