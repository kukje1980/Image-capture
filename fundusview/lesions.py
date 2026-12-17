"""의심 부위 자동 표시 (0.13.85): where on a fundus photo a lesion is likely — learned per lesion kind from photos
whose lesions were outlined by hand, not read off a colour rule.

Detail shows the photo large with its macula and optic disc enlarged. This adds the places worth a second look:
each is marked on the big photo (a coloured frame a lesion kind) and enlarged in a pane under 황반 · 시신경 유두.

The model: the same backbone as the detachment finder (``rdnet``: MobileNetV2 to ``block_13_expand_relu``,
ImageNet, Apache 2.0 — unchanged), read at ``PPD`` pixels a degree, so that one cell of its answer is
16 × 16 px = 0.8°. A small head (``tools/train_lesions.py``) on each cell's 576 numbers and the mean of its
3 × 3 neighbours' says, for every lesion kind, how much the cell shows it. It was fitted on the 81 photos of
IDRiD whose microaneurysms, haemorrhages, hard exudates and soft exudates were outlined by hand (CC BY 4.0),
with 168 IDRiD photos without retinopathy and drawings of a normal fundus as photos that show none;
``docs/lesion_learn.md`` has the numbers (five-fold cross-validation) and what they do not cover.

Reading a photo (:func:`find`): the square round the image circle at ``PPD`` (a wide field in tiles of 448 px,
as rdnet), the cells over a kind's threshold joined into spots, the optic disc left out (it is bright and
yellow: not an exudate) — a spot's frame, kind and certainty in photo pixels.

A detached retina (``rdnet``, the learned detachment finder of 3D · 박리 3D) is one more kind, ``RD``: its range as
one place, shown first and whole (its enlarged view is the range, not 10°).

Run by OpenCV's ``cv2.dnn``: no other library. An aid to looking, not a diagnosis — it misses lesions and,
more rarely, marks a place that is normal (a reflex, a vessel crossing, the disc's rim).
"""
from __future__ import annotations

import json
import math
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass(frozen=True)
class Kind:
    key: str            # as the training masks name it (IDRiD: _MA · _HE · _EX · _SE)
    name: str           # 한국어
    english: str
    color: tuple        # the frame's colour (r, g, b)


KINDS = (
    Kind("MA", "미세동맥류", "Microaneurysm", (255, 90, 90)),
    Kind("HE", "출혈", "Haemorrhage", (255, 40, 160)),
    Kind("EX", "경성삼출물", "Hard exudate", (255, 230, 40)),
    Kind("SE", "면화반", "Cotton-wool spot", (120, 230, 255)),
)
# a detached retina: not this model's — rdnet's (the 3D tab's 자동으로 찾기), its range one place to look
RD = Kind("RD", "망막박리", "Retinal detachment", (190, 120, 255))
KIND = {k.key: k for k in (*KINDS, RD)}

PPD = 20.0                  # pixels a degree the head reads at: a 45° photo = 896 px (one cell = 0.8°)
SIDE = 448                  # the model's tile (as rdnet)
CELL = 16
WINDOW = SIDE // CELL       # 28 cells a tile
MARGIN = 6                  # a tile's outer cells, where it does not see its neighbours, thrown away
LIT = 14.0
MAX_SIDE = 4096             # the largest square read (a 200° Optos field at 20 px/° would be 4000)
MODEL = Path(__file__).with_name("rd_model") / "lesions.onnx"
# a cell over its kind's threshold (logit) belongs to a spot — measured: docs/lesion_learn.md
DEFAULT_THRESHOLDS = {"MA": 2.0, "HE": 2.0, "EX": 2.0, "SE": 2.0}
MAX_SPOTS = 40              # at most this many spots a photo (the most certain), for a photo full of them

_lock = threading.Lock()
_net = None
_error = ""
_conf: dict | None = None


def config() -> dict:
    """``{"ppd", "kinds", "thresholds"}`` written next to the model by tools/train_lesions.py."""
    global _conf
    if _conf is None:
        try:
            _conf = json.loads(MODEL.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _conf = {}
        _conf.setdefault("ppd", PPD)
        _conf.setdefault("kinds", [k.key for k in KINDS])
        th = dict(DEFAULT_THRESHOLDS)
        th.update(_conf.get("thresholds") or {})
        _conf["thresholds"] = th
    return _conf


def problem() -> str:
    """Why the model cannot be used ("" when it can)."""
    _load()
    return _error


def _load():
    global _net, _error
    if _net is None and not _error:
        try:
            if not MODEL.is_file():
                raise FileNotFoundError(str(MODEL))
            _net = cv2.dnn.readNetFromONNX(np.frombuffer(MODEL.read_bytes(), np.uint8))
        except Exception as e:  # noqa: BLE001 — whatever it is, nothing is marked
            _error = f"{type(e).__name__}: {e}"
    return _net


# -- the picture the model reads -------------------------------------------------------------------------------
def canvas_side(tmax_deg: float, ppd: float = PPD) -> int:
    return int(np.clip(round(2.0 * float(tmax_deg) * ppd / 32.0), 4, MAX_SIDE // 32)) * 32


def canvas(rgb: np.ndarray, circle, tmax_deg: float, ppd: float = PPD) -> tuple[np.ndarray, float, float, float]:
    """The square round the image circle at ``ppd`` pixels a degree (black where the photo has nothing) —
    ``(picture, k, x0, y0)``: a photo pixel (x, y) is at ``((x - x0) * k, (y - y0) * k)`` of the picture."""
    cx, cy, R = (float(v) for v in circle)
    side = canvas_side(tmax_deg, ppd)
    r = max(1, int(round(R)))
    x0, y0 = int(round(cx)) - r, int(round(cy)) - r
    h, w = rgb.shape[:2]
    sq = np.zeros((2 * r, 2 * r, 3), rgb.dtype)
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x0 + 2 * r), min(h, y0 + 2 * r)
    if sx1 > sx0 and sy1 > sy0:
        sq[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = rgb[sy0:sy1, sx0:sx1, :3]
    interp = cv2.INTER_AREA if side < 2 * r else cv2.INTER_LINEAR
    return cv2.resize(sq, (side, side), interpolation=interp), side / (2.0 * r), float(x0), float(y0)


def lit_cells(img: np.ndarray) -> np.ndarray:
    """The cells that show fundus: lit, and within the picture's inscribed circle."""
    n = img.shape[0] // CELL
    lit = (img[:n * CELL, :n * CELL].astype(np.float32).mean(axis=2) > LIT).astype(np.float32)
    share = cv2.resize(lit, (n, n), interpolation=cv2.INTER_AREA)
    yy, xx = np.mgrid[0:n, 0:n]
    c = (n - 1) / 2.0
    return (share > 0.7) & ((xx - c) ** 2 + (yy - c) ** 2 <= (0.985 * n / 2.0) ** 2)


def _starts(n: int) -> list[int]:
    if n <= SIDE:
        return [0]
    count = int(math.ceil((n - SIDE) / float(SIDE - (2 * MARGIN + 1) * CELL))) + 1
    return sorted({int(round(v / CELL)) * CELL for v in np.linspace(0, n - SIDE, count)})


def _forward(tile: np.ndarray, lit: np.ndarray) -> np.ndarray:
    """(kinds, 28, 28) logits of one 448 px tile and its lit cells (the context mean is over lit cells only)."""
    net = _load()
    if net is None:
        raise RuntimeError(_error)
    x = (tile.astype(np.float32) / 127.5 - 1.0)[None]
    m = lit.astype(np.float32)[None, None]
    with _lock:
        net.setInput(np.ascontiguousarray(x), "keras_tensor")
        net.setInput(np.ascontiguousarray(m), "lit")
        out = net.forward()
    return np.asarray(out, np.float32).reshape(-1, WINDOW, WINDOW)


def cell_logits(img: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """(kinds, n, n) answers of a square picture (side a multiple of 32), read in tiles as rdnet does."""
    h, w = img.shape[:2]
    k = len(config()["kinds"])
    if h < SIDE:
        big = np.zeros((SIDE, SIDE, 3), np.uint8)
        o = (SIDE - h) // 2 // CELL * CELL
        big[o:o + h, o:o + w] = img
        vb = np.zeros((WINDOW, WINDOW), bool)
        vb[o // CELL:o // CELL + valid.shape[0], o // CELL:o // CELL + valid.shape[1]] = valid
        return cell_logits(big, vb)[:, o // CELL:o // CELL + h // CELL, o // CELL:o // CELL + w // CELL]
    total = np.zeros((k, h // CELL, w // CELL), np.float32)
    weight = np.zeros((h // CELL, w // CELL), np.float32)
    for y0 in _starts(h):
        for x0 in _starts(w):
            cy0, cx0 = y0 // CELL, x0 // CELL
            lit = valid[cy0:cy0 + WINDOW, cx0:cx0 + WINDOW]
            if not lit.any():
                continue
            part = _forward(img[y0:y0 + SIDE, x0:x0 + SIDE], lit)
            a = 0 if y0 == 0 else MARGIN
            b = WINDOW if y0 + SIDE >= h else WINDOW - MARGIN
            c = 0 if x0 == 0 else MARGIN
            d = WINDOW if x0 + SIDE >= w else WINDOW - MARGIN
            total[:, cy0 + a:cy0 + b, cx0 + c:cx0 + d] += part[:, a:b, c:d]
            weight[cy0 + a:cy0 + b, cx0 + c:cx0 + d] += 1.0
    return total / np.maximum(weight, 1.0)


def spots_from(P: np.ndarray, thr: float, kind: str = "") -> list[tuple[int, int, int, int, float]]:
    """The spots of one kind's cell answers ``P`` (n × n logits): joined cells over ``thr`` — ``(y0, x0, y1, x1,
    best logit)`` in cells (y1 · x1 past the end), the most certain first."""
    on = (P > thr).astype(np.uint8)
    if not on.any():
        return []
    count, labels, stats, _ = cv2.connectedComponentsWithStats(on, connectivity=8)
    out = []
    for i in range(1, count):
        x, y, w, h = (int(stats[i, j]) for j in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        out.append((y, x, y + h, x + w, float(P[labels == i].max())))
    out.sort(key=lambda s: -s[4])
    return out


# -- what is found ---------------------------------------------------------------------------------------------
@dataclass
class Spot:
    """One place worth a look: its kind (``KINDS``' key), its frame in photo pixels and how sure the model is
    (0 … 1, from the best cell's logit)."""
    kind: str
    x: float
    y: float
    w: float
    h: float
    score: float
    cells: int = 1
    outline: tuple | None = None    # a detached retina's range: its outline, photo pixels ((x, y), …)

    @property
    def centre(self) -> tuple[float, float]:
        return self.x + self.w / 2.0, self.y + self.h / 2.0

    @property
    def label(self) -> str:
        return KIND[self.kind].name if self.kind in KIND else self.kind

    def to_json(self) -> dict:
        out = {"kind": self.kind, "x": round(self.x, 1), "y": round(self.y, 1), "w": round(self.w, 1),
               "h": round(self.h, 1), "score": round(self.score, 3), "cells": self.cells}
        if self.outline:
            out["outline"] = [[round(x, 1), round(y, 1)] for x, y in self.outline]
        return out

    @classmethod
    def from_json(cls, d: dict) -> "Spot":
        line = d.get("outline")
        return cls(str(d["kind"]), float(d["x"]), float(d["y"]), float(d["w"]), float(d["h"]),
                   float(d.get("score", 0.0)), int(d.get("cells", 1)),
                   tuple((float(x), float(y)) for x, y in line) if line else None)


def _sig(v: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, v))))


def find(rgb: np.ndarray, circle, tmax_deg: float, avoid=None, kinds=None) -> list[Spot]:
    """The spots of a photo (none where the model cannot be run: :func:`problem`). ``circle``: the image circle
    ``(cx, cy, r)`` in photo pixels; ``tmax_deg``: its half angle. ``avoid``: ``(x, y, r)`` left out (the optic
    disc). ``kinds``: only these (default all)."""
    if _load() is None or rgb is None:
        return []
    conf = config()
    ppd = float(conf["ppd"])
    img, k, x0, y0 = canvas(rgb, circle, tmax_deg, ppd)
    valid = lit_cells(img)
    n = valid.shape[0]
    if avoid is not None:
        yy, xx = np.mgrid[0:n, 0:n]
        ax, ay, ar = ((avoid[0] - x0) * k / CELL, (avoid[1] - y0) * k / CELL, avoid[2] * k / CELL)
        disc = np.hypot(xx + 0.5 - ax, yy + 0.5 - ay) <= ar
    else:
        disc = np.zeros((n, n), bool)
    Lg = cell_logits(img, valid)
    keys = list(conf["kinds"])
    out = []
    for c, key in enumerate(keys):
        if kinds is not None and key not in kinds:
            continue
        P = np.where(valid & ~disc, Lg[c], -1e4)
        for y0c, x0c, y1c, x1c, best in spots_from(P, float(conf["thresholds"].get(key, 2.0)), key):
            # cells → photo pixels (with half a cell round it: the frame holds the whole lesion)
            px0 = (x0c - 0.5) * CELL / k + x0
            py0 = (y0c - 0.5) * CELL / k + y0
            out.append(Spot(key, px0, py0, (x1c - x0c + 1.0) * CELL / k, (y1c - y0c + 1.0) * CELL / k,
                            _sig(best), (y1c - y0c) * (x1c - x0c)))
    if kinds is None or RD.key in kinds:
        out += detachment(rgb, circle, tmax_deg, avoid)
    out.sort(key=rank)
    return out[:MAX_SPOTS]


def rank(s: Spot) -> tuple:
    """The order places are shown in: a detached retina first (it does not wait), then the most certain."""
    return (s.kind != RD.key, -s.score)


def detachment(rgb: np.ndarray, circle, tmax_deg: float, avoid=None) -> list[Spot]:
    """The detached retina of a photo as places (a spot a patch of its range) — what 박리 3D's 자동으로 찾기 finds
    (``rdnet.find``: first whether the photo shows a detachment at all, then where) — or none."""
    from . import rdnet
    try:
        found = rdnet.find(rgb, circle, tmax_deg, avoid=avoid)
    except Exception:  # noqa: BLE001 — no detachment is marked
        return []
    if found is None:
        return []
    count, labels, stats, _ = cv2.connectedComponentsWithStats(found.cells.astype(np.uint8), connectivity=8)
    unit = rdnet.CELL / found.k                                  # a cell of rdnet's picture, photo pixels
    out = []
    for i in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[i])
        # its outline (marked so: a frame round a range as wide as the photo says nothing), cell corners → photo
        # (smoothed: the cells drawn 4 times finer and blurred, so that it follows the range, not the cells' steps)
        part = cv2.GaussianBlur(np.pad((labels == i).astype(np.float32), 2), (0, 0), 0.8)
        fine = cv2.resize(part, None, fx=4, fy=4, interpolation=cv2.INTER_LINEAR)
        cs, _ = cv2.findContours((fine > 0.5).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        line = None
        if cs:
            c = cv2.approxPolyDP(max(cs, key=cv2.contourArea), 1.5, True).reshape(-1, 2).astype(np.float64)
            # fine pixel u ↔ cell (u + 0.5) / 4 - 0.5 of the padded cells; the cell's centre in the picture
            line = tuple((float(((px + 0.5) / 4.0 - 2.0) * unit + found.x0),
                          float(((py + 0.5) / 4.0 - 2.0) * unit + found.y0)) for px, py in c)
        out.append(Spot(RD.key, x * unit + found.x0, y * unit + found.y0, w * unit, h * unit,
                        _sig(found.score), area, line))
    return out


def groups(spots: list[Spot], gap: float, most: float | None = None) -> list[list[Spot]]:
    """Spots near one another (their frames within ``gap`` photo pixels) as one group — what one enlarged view
    shows: a cluster of microaneurysms and haemorrhages is one place to look, not twenty.

    ``most``: a group's frame grows to at most this (photo pixels) on either side. Without it, spots each within
    ``gap`` of the next chain across half a diabetic fundus into one frame, and its "enlarged" view is the photo.
    A group starts from the most certain spot left and takes in the spots near it while it stays within ``most``;
    a spot bigger than that on its own is a group of its own."""
    order = sorted(range(len(spots)), key=lambda i: rank(spots[i]))
    taken = [False] * len(spots)

    def near(a, b):
        return a.x - gap < b.x + b.w and b.x - gap < a.x + a.w and a.y - gap < b.y + b.h and b.y - gap < a.y + a.h

    out = []
    for i in order:
        if taken[i]:
            continue
        taken[i] = True
        group, members = [spots[i]], [i]
        x0, y0, x1, y1 = spots[i].x, spots[i].y, spots[i].x + spots[i].w, spots[i].y + spots[i].h
        grew = True
        while grew:
            grew = False
            for j in order:
                if taken[j]:
                    continue
                b = spots[j]
                if not any(near(a, b) for a in group):
                    continue
                nx0, ny0 = min(x0, b.x), min(y0, b.y)
                nx1, ny1 = max(x1, b.x + b.w), max(y1, b.y + b.h)
                if most is not None and max(nx1 - nx0, ny1 - ny0) > most:
                    continue
                taken[j] = True
                group.append(b)
                members.append(j)
                x0, y0, x1, y1 = nx0, ny0, nx1, ny1
                grew = True
        out.append([spots[k] for k in sorted(members)])
    return out


def bounds(group: list[Spot]) -> tuple[float, float, float, float]:
    x0 = min(s.x for s in group)
    y0 = min(s.y for s in group)
    x1 = max(s.x + s.w for s in group)
    y1 = max(s.y + s.h for s in group)
    return x0, y0, x1 - x0, y1 - y0


# -- groups: what one enlarged view shows ----------------------------------------------------------------------
GROUP_DEG = 1.2         # spots within this of one another: one place to look (one frame, one enlarged view) …
GROUP_MAX_DEG = 6.0     # … as long as its frame stays within this
VIEW_MIN_DEG = 4.0      # an enlarged view shows at least this much round its spots …
VIEW_PAD = 1.8          # … and its spots' frame this many times over …
VIEW_MAX_DEG = 10.0     # … but no more than this: a wide field of exudates is shown round its middle, enlarged


def describe(group) -> str:
    """The kinds of a group, the most certain first: "출혈 · 미세동맥류"."""
    seen = []
    for s in sorted(group, key=lambda s: -s.score):
        if s.label not in seen:
            seen.append(s.label)
    return " · ".join(seen)


def top_kind(group) -> str:
    """The kind of a group's most certain spot (its colour, its representative's kind)."""
    return max(group, key=lambda s: s.score).kind


def representatives(groups) -> list[int]:
    """The groups the pane steps through: one a kind — the most certain group of each (``groups`` comes most certain
    first). A photo with twenty haemorrhages shows one of them enlarged; the others are marked on the big photo
    and shown when one is clicked."""
    seen, out = set(), []
    for i, g in enumerate(groups):
        k = top_kind(g)
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


def step(reps: list[int], groups, current: int, k: int) -> int:
    """◀ ▶ from ``current``: the next (k = 1) or the previous (k = -1) representative. From a group that is not one
    (clicked on the big photo), from its kind's representative."""
    if not reps:
        return current
    if current in reps:
        pos = reps.index(current)
    else:
        kind = top_kind(groups[current]) if 0 <= current < len(groups) else None
        same = [j for j, r in enumerate(reps) if top_kind(groups[r]) == kind]
        if same:
            pos = same[0]
        else:
            return reps[0] if k > 0 else reps[-1]
    return reps[(pos + k) % len(reps)]


def view_rect(group, px_per_deg: float) -> tuple[tuple[float, float], float]:
    """((x, y) centre, width) of the enlarged view of a group, photo pixels."""
    x, y, w, h = bounds(group)
    if any(s.kind == RD.key for s in group):          # a detached retina: the whole range, a little round it
        return (x + w / 2.0, y + h / 2.0), max(max(w, h) * 1.15, VIEW_MIN_DEG * px_per_deg)
    side = max(min(max(w, h) * VIEW_PAD, VIEW_MAX_DEG * px_per_deg), VIEW_MIN_DEG * px_per_deg)
    return (x + w / 2.0, y + h / 2.0), side


def hex_color(kind: str) -> str:
    c = KIND[kind].color if kind in KIND else (255, 255, 255)
    return "#%02x%02x%02x" % c


def summary(spots: list[Spot], px_per_deg: float) -> list[dict]:
    """The groups of a photo's spots as the web page draws them (as Detail's pane steps through them): ``rep`` the
    ones the pane steps through (:func:`representatives`)."""
    out = []
    gs = groups(spots, GROUP_DEG * px_per_deg, GROUP_MAX_DEG * px_per_deg)
    reps = set(representatives(gs))
    for i, g in enumerate(gs):
        top = max(g, key=lambda s: s.score)
        (cx, cy), w = view_rect(g, px_per_deg)
        out.append({"kinds": describe(g), "kind": top.kind, "name": KIND[top.kind].name, "rep": i in reps,
                    "color": hex_color(top.kind),
                    "score": round(top.score, 3), "box": [round(v, 1) for v in bounds(g)],
                    "view": [round(cx, 1), round(cy, 1), round(w, 1)], "spots": [s.to_json() for s in g]})
    return out


MIN_PPD = 8.0           # a photo with fewer of its own pixels a degree than this is not searched (too_coarse)


def too_coarse(px_per_deg: float) -> str:
    """Why a photo of ``px_per_deg`` (its own pixels a degree, :func:`args_for`) is not searched — "" when it is.

    The model learned from photos of about 85 px a degree, read at 20. A photo of 3 or 4 (a small copy of an
    ultra-wide frame) would be blown up five times over: a microaneurysm is then a pixel's blur, nothing the model
    has seen — and reading the big blurred canvas takes seconds for nothing."""
    if px_per_deg >= MIN_PPD:
        return ""
    return (f"사진의 해상도가 낮아 의심 부위를 찾지 않습니다 "
            f"(1°에 {px_per_deg:.0f} px — {MIN_PPD:.0f} px 이상 필요)")


def args_for(row, rgb: np.ndarray) -> tuple:
    """``(circle, tmax_deg, avoid, px_per_deg)`` of a photo of the library for :func:`find` — its image circle
    (stored, else found), its field's half angle, its optic disc with a margin (left out) and its scale."""
    from . import discpair, imaging, measure, photos
    from . import projection as proj
    from .profiles import get_profile
    circle, disc, _ = photos.marks_of(row)
    if circle is None or not circle[2]:
        circle = imaging.detect_circle(rgb)
    circle = tuple(float(v) for v in circle)
    prof = get_profile(row["profile"])
    fov = photos.field_of(row)
    fov_type = row["fov_type"] or prof.fov_type
    tmax = math.degrees(proj.theta_max(fov, fov_type))
    avoid = None
    if disc is not None:                    # the disc is bright and yellow: no exudate there
        try:
            geo = measure.Geometry(*circle, fov_deg=fov, fov_type=fov_type,
                                   projection=row["projection"] or prof.projection,
                                   viewpoint=prof.viewpoint, radial_c=prof.radial_c)
            size = discpair.disc_diameter_px(geo, disc, (rgb.shape[1], rgb.shape[0]))
            avoid = (float(disc[0]), float(disc[1]), 0.8 * float(size))
        except Exception:  # noqa: BLE001 — the disc is then not left out
            avoid = None
    return circle, tmax, avoid, max(circle[2] / max(tmax, 1.0), 1.0)
