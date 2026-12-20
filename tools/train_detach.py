"""Fit the detachment head of ``fundusview/rdnet.py`` and write ``fundusview/rd_model/detach.onnx``.

    python tools/train_detach.py SET [SET ...] [--cv] [--loo] [--head linear|mlp] [--epochs 20] [--work DIR]
                                 [--review NAME=FILE] [--most NAME=N] [--seeds 1] [--nv-rd N] [--per-group 2]
                                 [--out fundusview/rd_model/detach.onnx] [--write]

What 0.13.92 ships was fitted with (the sets unpacked under ``data/``; ``fd3611`` holds ``other/<class>`` of FD3611
but Media_Hazy, ``hazy`` holds ``other`` = FD3611's Media_Hazy)::

    python tools/train_detach.py "rfmid2=data/rfmid2:rfmid2" \\
        "eye=data/eye_disease/Original Dataset:eyedisease" "fd3611=data/fd3611:folders" "hazy=data/hazy:folders" \\
        "synth=rd_work/synth:synth" --review eye=tools/detach_review_eyedisease.json \\
        --most eye=100 --most fd3611=100 --seeds 9 --nv-rd 7 --head mlp --write

and measured on JSIEC, which it does not learn from (its licence is not clear): the same, with
``"jsiec=data/jsiec/1000images:jsiec" --most jsiec=100`` added and ``--loo`` instead of ``--write`` (the JSIEC line
is the one to read) — ``docs/detach_learn.md``. 0.13.84's head was fitted on JSIEC · RFMiD 2.0 · the Eye Disease
Image Dataset as repacked on GitHub (``twofold``, ``tools/detach_review_gh.json``) and the drawings.

A ``SET`` is ``name=PATH:kind`` — the photos of one source, read as ``kind`` says:

* ``jsiec`` — the unpacked ``1000images`` folder of https://zenodo.org/records/3477553 (JSIEC: 1000 photos in
  39 folders, one a class; ``4.Rhegmatogenous RD`` are the detachments) — **to measure with only** (``--loo``): its
  licence ("Other (Open)") is not clear enough for a model the program ships;
* ``rfmid2`` — the unpacked RFMiD 2.0 of https://zenodo.org/records/7505822 (``Training_set`` · ``Validation_set``
  · ``Test_set`` folders and their label CSVs): ``RD`` and ``GRT`` are detachments; ``RT`` · ``RTR`` · ``RS`` · ``CRS``
  (traction, a tear, retinoschisis, chorioretinitis) are *unsure* and left out of the fit;
* ``eyedisease`` — the ``Original Dataset`` folder of the Eye Disease Image Dataset (doi:10.17632/s9bfhswzjb.1,
  CC BY 4.0): ``Retinal Detachment`` are the detachments (``--review`` with ``tools/detach_review_eyedisease.json``:
  the 125 looked at one by one — 68 clear, the rest left out), the other fundus classes (healthy, diabetic
  retinopathy, glaucoma, myopia, macular scar, CSC, disc edema, retinitis pigmentosa) are not; ``Pterygium`` (the
  eye's front) is skipped;
* ``twofold`` — a folder with ``Train`` and ``Test`` (or none) holding ``Retinal detachment`` and ``Healthy`` folders
  (the Eye Disease Image Dataset's detachment and healthy classes, doi:10.17632/s9bfhswzjb.1, as put together at
  https://github.com/gabyhernandez074-hub/eye_fundus_retinal_detachment);
* ``folders`` — **the hospital's own photos**: a folder with ``rd`` (detachments), ``other`` (everything else)
  and, if wanted, ``unsure`` subfolders of JPEG · PNG files (names: anything);
* ``synth`` — no photos: 240 drawings of a normal fundus the program makes itself (``fundusview.demo.synth_fundus``:
  the waiting room's and the icons' picture, the tests' photo — any eye, tint, field and projection), written to
  PATH as 448 px tiles and all "not detached" — a head fitted on photos alone took these drawings for a
  detachment (0.13.84's first fit), and the program must find nothing on them.

``--cv``: five-fold cross-validation (by photo, near-duplicate copies kept in one fold) instead of writing the
model — what ``docs/detach_learn.md`` reports. ``--loo``: each set judged by a head fitted on the other sets
(how the head does on a camera it has not seen). Without either the head is fitted on every photo and, with
``--write``, written into the model file. ``--work``: where the features are kept between runs (about 6.3 MB a
photo; default ``./rd_work``).

Needs ``onnxruntime`` and ``onnx`` (the features: the backbone of the shipped model file, run fast) and
TensorFlow (``pip install tensorflow-cpu``) for the fitting only — the program runs the written model with OpenCV.

How it is fitted (see rdnet.py for what the model is):

* every photo is drawn as rdnet reads it (the square round its image circle, 448 px), seven times: as it is ·
  mirrored · upside down and 1.25 × larger, colours shifted, JPEG · turned half round and 0.85 × smaller, colours
  shifted, blurred · **in pseudo-colour as a two-laser (red · green) scanning picture** (Optos-like), JPEG ·
  **dull, dark, bluish or hue-shifted as some clinics' cameras draw**, moved off centre (as a 45° window of a
  wider field cuts the circle), JPEG · **hazy: blurred hard and washed out** (media opacity, poor focus), JPEG —
  so the head does not lean on one camera's scale, orientation, tint, sharpness or colour space, nor take haze
  (nor JPEG's blocks) for a detachment;
* the backbone's 576 numbers for each of the 28 × 28 cells; the head's answer for a cell is smoothed with its
  eight lit neighbours' (rdnet.smooth) before the loss;
* the head — linear (one weight a number, as 0.13.71) or a small MLP (576 → 48 → 1, 0.13.84) — by Adam on:
  every cell of a photo without a detachment is "not detached" (cross-entropy on every cell); of a photo with
  one, the mean of the ``--top`` most detachment-like cells must be "detached".
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
from PIL import Image  # noqa: E402

from fundusview import rdnet as R  # noqa: E402

FEAT = "functional_1/block_13_expand_relu/Relu6:0"          # the backbone's last layer in the model file
W_NAME = "functional_1/detached/convolution/ReadVariableOp:0"
B_NAME = "functional_1/detached/Squeeze:0"
VARIANTS = 7
G = R.WINDOW
C = 576
SAME = 0.97             # cell features this alike (cosine): one photo, copied (a set augmented by its makers)
IMAGES = (".jpg", ".jpeg", ".png")


# -- the sets ----------------------------------------------------------------------------------------------
def photos(spec: str, most: int = 0):
    """``[{"path", "label" (1 · 0 · -1 unsure), "src", "cls"}]`` of one ``name=PATH:kind`` — with ``most``, at
    most that many photos of a class without a detachment (evenly picked, the same every run)."""
    name, rest = spec.split("=", 1)
    path, _, kind = rest.rpartition(":")
    if not path:
        path, kind = kind, "folders"
    root = Path(path)
    out = []

    def add(p, label, cls):
        if p.suffix.lower() in IMAGES:
            out.append({"path": str(p), "label": label, "src": name, "cls": cls})

    if kind == "jsiec":
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            for f in sorted(d.iterdir()):
                add(f, int(d.name.startswith("4.")), d.name)
    elif kind == "rfmid2":
        pos, unsure = ("RD", "GRT"), ("RTR", "RS", "RT", "CRS")
        for sub in ("Training_set", "Validation_set", "Test_set"):
            labels = next(root.glob(f"RFMiD_2_{sub.split('_')[0][:5]}*labels.csv"), None)
            if labels is None:
                continue
            for r in csv.DictReader(open(labels, encoding="latin-1")):
                on = [k.strip() for k, v in r.items() if k != "ID" and (v or "").strip() and float(v) > 0]
                for ext in (".jpg", ".JPG", ".png"):
                    p = root / sub / (r["ID"] + ext)
                    if p.exists():
                        add(p, 1 if any(k in on for k in pos) else (-1 if any(k in on for k in unsure) else 0), "+".join(on))
                        break
    elif kind == "twofold":
        for d in sorted(p for p in root.rglob("*") if p.is_dir()):
            low = d.name.lower()
            label = 1 if "detach" in low else (0 if "health" in low or "heathy" in low else None)
            if label is None:
                continue
            for f in sorted(d.iterdir()):
                add(f, label, d.name)
    elif kind == "eyedisease":
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            if d.name.lower().startswith("pterygium"):              # the eye's front, not a fundus
                continue
            for f in sorted(d.iterdir()):
                add(f, int(d.name.lower().startswith("retinal detachment")), d.name)
    elif kind == "synth":
        root.mkdir(parents=True, exist_ok=True)
        for i in range(SYNTH):
            p = root / f"synth_{i:03d}.png"
            if not p.exists():
                Image.fromarray(drawing(i)).save(p)
            add(p, 0, "drawing")
    else:
        for d, label in (("rd", 1), ("other", 0), ("unsure", -1)):
            if (root / d).is_dir():
                for f in sorted((root / d).rglob("*")):
                    add(f, label, d if f.parent == root / d else f"{d}/{f.parent.name}")
    if not out:
        raise SystemExit(f"no photos in {spec}")
    if most:
        by = collections.defaultdict(list)
        for it in out:
            by[(it["cls"], it["label"])].append(it)
        out = []
        for (_cls, label), its in by.items():
            out += its if label == 1 or len(its) <= most else [its[int(k * len(its) / most)] for k in range(most)]
    return name, out


SYNTH = 240


def drawing(i: int) -> np.ndarray:
    """Drawing ``i`` of the ``synth`` set: a fundus the program draws (any eye, tint, field and projection),
    as a 448 px canvas — a 45° … 60° one whole, a wider one as one of its tiles (as rdnet reads a wide field)."""
    import math
    from fundusview import demo, projection as proj
    rs = np.random.RandomState(1000 + i)
    eye = "OD" if rs.rand() < 0.5 else "OS"
    tint = np.array([0.80, 0.40, 0.22]) * rs.uniform(0.75, 1.2, 3)
    if rs.rand() < 0.2:                                           # a dull, bluish or pale camera
        tint = tint * rs.uniform(0.7, 1.0) + rs.uniform(0.0, 0.25)
    tint = tuple(float(t) for t in np.clip(tint, 0.1, 1.0))
    projection = ["equidistant", "radial", "stereographic"][rs.randint(3)]
    fov = [45.0, 50.0, 60.0, 100.0, 135.0, 176.0, 200.0][rs.randint(7)]
    fov_type = "external" if fov <= 60 else "internal"
    if fov <= 60:
        circle = (R.SIDE / 2.0, R.SIDE / 2.0, R.SIDE / 2.0 * rs.uniform(0.9, 0.99))
        rgb = demo.synth_fundus(eye=eye, fov_deg=fov, fov_type=fov_type, projection=projection,
                                size=(R.SIDE, R.SIDE), seed=int(rs.randint(1, 10 ** 6)), tint=tint, circle=circle)
        return rgb
    r = math.degrees(proj.theta_max(fov, fov_type)) * R.PPD       # the circle's radius at the model's scale
    size = int(2 * r) + 16
    circle = (size / 2.0, size / 2.0, r)
    rgb = demo.synth_fundus(eye=eye, fov_deg=fov, fov_type=fov_type, projection=projection,
                            size=(size, size), seed=int(rs.randint(1, 10 ** 6)), tint=tint, circle=circle)
    lit = rgb.mean(axis=2) > R.LIT
    tile = rgb[:R.SIDE, :R.SIDE]
    for _ in range(200):                                          # a 448 px tile, mostly lit
        x0, y0 = rs.randint(0, size - R.SIDE + 1, 2)
        tile = rgb[y0:y0 + R.SIDE, x0:x0 + R.SIDE]
        if lit[y0:y0 + R.SIDE, x0:x0 + R.SIDE].mean() >= 0.6:
            break
    return np.ascontiguousarray(tile)


# -- the drawings --------------------------------------------------------------------------------------------
def square(path) -> np.ndarray:
    rgb = np.asarray(Image.open(path).convert("RGB"))
    if rgb.shape[0] == rgb.shape[1] == R.SIDE:                    # already a canvas (a ``synth`` tile)
        return rgb
    if rgb[0, 0].min() > 235 and rgb[-1, -1].min() > 235:        # a montage on a white sheet: white is not fundus
        rgb = rgb.copy()
        rgb[rgb.min(axis=2) > 235] = 0
    return R.canvas(rgb, R.field_of(rgb), R.FIELD_DEG / 2.0)[0]


def _jitter(out, rs):
    gain = rs.uniform(0.9, 1.1, 3).astype(np.float32)
    gamma = float(rs.uniform(0.85, 1.18))
    x = np.power(np.ascontiguousarray(out).astype(np.float32) / 255.0, gamma) * gain
    return np.clip(x * 255.0, 0, 255).astype(np.uint8)


def _jpeg(out, rs, lo=55, hi=93):
    ok, buf = cv2.imencode(".jpg", out[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, int(rs.randint(lo, hi))])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)[..., ::-1] if ok else out


def pseudo_colour(sq, rs):
    """A colour photo drawn as a two-laser (red · green) picture: no blue, green lifted against red (the pictures
    seen have green at 0.7 … 1.0 of red)."""
    x = sq.astype(np.float32)
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    lit = sq.max(axis=2) > R.LIT
    kr = rs.uniform(0.5, 0.9)
    want = rs.uniform(0.55, 1.1)
    have = (g[lit].mean() + r[lit].mean() * 0.25) / max(r[lit].mean() * kr, 1.0)
    k = want / max(have, 1e-3)
    out = np.stack([r * kr, np.minimum(g * k + r * 0.25 * k, 255.0), b * rs.uniform(0.0, 0.06) + rs.uniform(0, 6)], axis=2)
    out[~lit] = 0
    return np.clip(out, 0, 255).astype(np.uint8)


def dull(sq, rs):
    """A dull, dark, bluish camera — or a hue turned a little."""
    x = sq.astype(np.float32)
    if rs.rand() < 0.6:
        grey = x.mean(axis=2, keepdims=True)
        k = rs.uniform(0.3, 0.7)
        x = x * (1 - k) + grey * k
        x = x * np.float32([rs.uniform(0.6, 0.9), rs.uniform(0.7, 1.0), rs.uniform(0.9, 1.3)])
        x = np.power(np.clip(x / 255.0, 0, 1), rs.uniform(1.0, 1.4)) * 255.0 * rs.uniform(0.75, 1.05)
    else:
        hsv = cv2.cvtColor(sq, cv2.COLOR_RGB2HSV).astype(np.float32)
        hsv[..., 0] = (hsv[..., 0] + rs.uniform(-14, 14)) % 180
        hsv[..., 1] = np.clip(hsv[..., 1] * rs.uniform(0.6, 1.3), 0, 255)
        x = cv2.cvtColor(np.clip(hsv, 0, 255).astype(np.uint8), cv2.COLOR_HSV2RGB).astype(np.float32)
    x[~(sq.max(axis=2) > R.LIT)] = 0
    return np.clip(x, 0, 255).astype(np.uint8)


def hazy(sq, rs):
    """Blurred hard (media opacity, a poor focus) and washed towards its mean colour — so that haze alone is not
    taken for a detachment (the bullous detachments of one set are hazy photos)."""
    lit = sq.max(axis=2) > R.LIT
    x = cv2.GaussianBlur(sq, (0, 0), float(rs.uniform(1.4, 3.2))).astype(np.float32)
    mean = x[lit].mean(axis=0) if lit.any() else np.float32([80, 40, 20])
    k = rs.uniform(0.1, 0.4)
    x = (x * (1 - k) + mean * k * rs.uniform(0.9, 1.3)) * rs.uniform(0.7, 1.05)
    x[~lit] = 0
    return np.clip(x, 0, 255).astype(np.uint8)


def shifted(sq, rs):
    """The square moved off centre (as a 45° window of a wider field cuts the circle)."""
    s = R.SIDE
    dx, dy = int(rs.uniform(-0.22, 0.22) * s), int(rs.uniform(-0.22, 0.22) * s)
    out = np.zeros_like(sq)
    xs0, xs1, ys0, ys1 = max(0, dx), min(s, s + dx), max(0, dy), min(s, s + dy)
    out[ys0:ys1, xs0:xs1] = sq[ys0 - dy:ys1 - dy, xs0 - dx:xs1 - dx]
    return out


def variant(sq: np.ndarray, v: int, seed: int) -> np.ndarray:
    """The ``v``-th drawing of a photo's square (see the module's text)."""
    if v == 0:
        return sq
    rs = np.random.RandomState(seed * 7 + v)
    s = R.SIDE
    if v == 1:
        return np.ascontiguousarray(sq[:, ::-1])
    if v == 2:
        c = int(round(s / 1.25 / 2))
        out = cv2.resize(sq[s // 2 - c:s // 2 + c, s // 2 - c:s // 2 + c][::-1], (s, s), interpolation=cv2.INTER_LINEAR)
        return _jpeg(_jitter(out, rs), rs)
    if v == 3:
        small = int(round(s * 0.85 / 2)) * 2
        out = np.zeros_like(sq)
        o = (s - small) // 2
        out[o:o + small, o:o + small] = cv2.resize(sq[::-1, ::-1], (small, small), interpolation=cv2.INTER_AREA)
        return cv2.GaussianBlur(_jitter(out, rs), (0, 0), float(rs.uniform(0.6, 1.1)))
    if v == 4:
        out = pseudo_colour(sq, rs)
        return _jpeg(np.ascontiguousarray(out[:, ::-1] if rs.rand() < 0.5 else out), rs, 70, 95)
    if v == 5:
        out = dull(sq, rs)
        return _jpeg(shifted(np.ascontiguousarray(out[:, ::-1] if rs.rand() < 0.5 else out), rs), rs)
    rs = np.random.RandomState(seed * 11 + 6)
    out = hazy(sq, rs)
    return _jpeg(np.ascontiguousarray(out[:, ::-1] if rs.rand() < 0.5 else out), rs, 60, 92)


# -- the features --------------------------------------------------------------------------------------------
def backbone_session():
    """onnxruntime on the shipped model file, giving the backbone's features too."""
    import onnx
    import onnxruntime as ort
    m = onnx.load(str(R.MODEL))
    m.graph.output.append(onnx.helper.make_tensor_value_info(FEAT, onnx.TensorProto.FLOAT, None))
    so = ort.SessionOptions()
    so.intra_op_num_threads = max(1, os.cpu_count() or 1)
    return ort.InferenceSession(m.SerializeToString(), so, providers=["CPUExecutionProvider"])


def extract(items, work: Path, name: str):
    """The features of every drawing of every photo (``n × VARIANTS × 784 × 576``, float16, on disk) and the
    cells that show fundus — kept in ``work`` between runs."""
    work.mkdir(parents=True, exist_ok=True)
    fpath, vpath = work / f"{name}.raw.npy", work / f"{name}.valid.npy"
    n = len(items)
    if fpath.exists() and vpath.exists():
        F = np.load(fpath, mmap_mode="r")
        if F.shape[:2] == (n, VARIANTS):
            return F, np.load(vpath)
    s = backbone_session()
    F = np.lib.format.open_memmap(fpath, mode="w+", dtype=np.float16, shape=(n, VARIANTS, G * G, C))
    V = np.zeros((n, VARIANTS, G * G), bool)
    t0 = time.time()
    for i, item in enumerate(items):
        try:
            sq = square(item["path"])
        except Exception as e:  # noqa: BLE001
            print(f"  skipped {item['path']}: {e}")
            continue
        imgs = [variant(sq, v, i) for v in range(VARIANTS)]
        f = s.run([FEAT], {"keras_tensor": np.stack(imgs).astype(np.float32) / 127.5 - 1.0})[0]
        f = np.transpose(f, (0, 2, 3, 1))                                  # (V, 28, 28, 576)
        for v in range(VARIANTS):
            V[i, v] = R.lit_cells(imgs[v]).ravel()
            F[i, v] = f[v].reshape(G * G, C)
        if i % 200 == 0:
            print(f"  {name}: features {i}/{n} ({time.time() - t0:.0f}s)", flush=True)
    F.flush()
    np.save(vpath, V)
    return np.load(fpath, mmap_mode="r"), V


def group_copies(items, F):
    """``items[i]["group"]``: photos that are copies of one another (as a set's makers augment it: mirrored,
    brightened, turned) get one group, by the cosine of their cell features (the mirror image also tried)."""
    n = len(items)
    sel = np.arange(0, G * G, 2)
    X = np.zeros((n, len(sel) * C), np.float32)
    Xm = np.zeros_like(X)
    for i in range(n):
        X[i] = np.asarray(F[i, 0], np.float32)[sel].ravel()
        Xm[i] = np.asarray(F[i, 1], np.float32)[sel].ravel()
    X /= np.linalg.norm(X, axis=1, keepdims=True) + 1e-6
    Xm /= np.linalg.norm(Xm, axis=1, keepdims=True) + 1e-6
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for s in range(0, n, 256):
        S = np.maximum(X[s:s + 256] @ X.T, X[s:s + 256] @ Xm.T)
        for k in range(S.shape[0]):
            S[k, s + k] = 0
        for a, b in zip(*np.nonzero(S > SAME)):
            ra, rb = find(a + s), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    roots = [find(i) for i in range(n)]
    for i, it in enumerate(items):
        it["group"] = roots[i]
    return len(set(roots))


# -- the head ------------------------------------------------------------------------------------------------
def smooth_logits_tf(logit, valid):
    """(B, 784) → each cell's logit with its eight lit neighbours' (rdnet.smooth)."""
    import tensorflow as tf
    L = tf.reshape(logit * valid, (-1, G, G, 1))
    V = tf.reshape(valid, (-1, G, G, 1))
    k = tf.ones((3, 3, 1, 1))
    num = tf.nn.conv2d(L, k, 1, "SAME")
    den = tf.nn.conv2d(V, k, 1, "SAME")
    return tf.reshape(tf.where(V > 0, num / tf.maximum(den, 1e-3), 0.0), (-1, G * G))


class Head:
    """Linear, or 576 → hidden → 1, on standardised features."""

    def __init__(self, kind, mu, sd, hidden=48, seed=0):
        import tensorflow as tf
        self.kind = kind
        self.mu, self.sd = tf.constant(mu, tf.float32), tf.constant(sd, tf.float32)
        rs = np.random.RandomState(seed)
        if kind == "linear":
            self.vars = [tf.Variable(tf.zeros((C,))), tf.Variable(-2.0)]
        else:
            self.vars = [tf.Variable(rs.normal(0, 0.05, (C, hidden)).astype(np.float32)), tf.Variable(tf.zeros((hidden,))),
                         tf.Variable(rs.normal(0, 0.05, (hidden,)).astype(np.float32)), tf.Variable(-2.0)]

    def __call__(self, x):
        import tensorflow as tf
        z = (x - self.mu) / self.sd
        if self.kind == "linear":
            return tf.tensordot(z, self.vars[0], 1) + self.vars[1]
        h = tf.nn.relu(tf.tensordot(z, self.vars[0], 1) + self.vars[1])
        return tf.tensordot(h, self.vars[2], 1) + self.vars[3]

    def l2(self):
        import tensorflow as tf
        return sum(tf.reduce_sum(v * v) for v in self.vars[::2])

    def numpy(self) -> dict:
        """The head on the raw features (the standardising folded in)."""
        mu, sd = self.mu.numpy(), self.sd.numpy()
        if self.kind == "linear":
            w = self.vars[0].numpy() / sd
            return {"kind": "linear", "w": w.astype(np.float32), "b": float(self.vars[1].numpy() - (w * mu).sum())}
        W1 = self.vars[0].numpy() / sd[:, None]
        return {"kind": "mlp", "W1": W1.astype(np.float32), "b1": (self.vars[1].numpy() - mu @ W1).astype(np.float32),
                "w2": self.vars[2].numpy().astype(np.float32), "b2": float(self.vars[3].numpy())}


def apply_head(h: dict, x: np.ndarray) -> np.ndarray:
    if h["kind"] == "linear":
        return x @ h["w"] + h["b"]
    return np.maximum(x @ h["W1"] + h["b1"], 0.0) @ h["w2"] + h["b2"]


def fit(sets, train_idx, kind, top=R.TOP, l2=1e-3, epochs=20, seed=0, lr=2e-3, hidden=48, batch=48, verbose=False, nv=2,
        nv_rd=None, balance=False):
    """``sets``: [(items, F, V)]; ``train_idx``: [(set, photo)]. Each epoch reads ``nv`` of the seven drawings of
    every photo (drawn at random; 20 epochs see each about six times), by blocks of photos in a random order —
    the features do not fit in memory, so the reads are what takes the time."""
    import tensorflow as tf
    rs = np.random.RandomState(seed)
    take = rs.choice(len(train_idx), min(len(train_idx), 300), replace=False)
    x = np.stack([np.asarray(sets[train_idx[t][0]][1][train_idx[t][1], 0], np.float32) for t in take])
    v = np.stack([sets[train_idx[t][0]][2][train_idx[t][1], 0] for t in take])[..., None].astype(np.float32)
    mu = (x * v).sum((0, 1)) / v.sum()
    sd = np.sqrt((((x - mu) ** 2) * v).sum((0, 1)) / v.sum()) + 1e-3
    tf.keras.utils.set_random_seed(seed)
    head = Head(kind, mu, sd, hidden, seed)
    opt = tf.keras.optimizers.Adam(lr)
    y_all = np.array([sets[a][0][j]["label"] for a, j in train_idx], np.float32)
    nv_rd = nv if nv_rd is None else nv_rd
    pw = 0.5 * float((1 - y_all).sum() / max(y_all.sum(), 1.0)) * nv / nv_rd   # the same weight, over more drawings
    K = int(top * G * G)
    wt = {}                                                          # (set, photo): its weight in the loss
    if balance:                                                      # every set's detachments weigh the same in all
        npos = collections.Counter(a for a, j in train_idx if sets[a][0][j]["label"] == 1)
        for a, j in train_idx:
            if sets[a][0][j]["label"] == 1:
                wt[(a, j)] = sum(npos.values()) / (len(npos) * npos[a])

    @tf.function
    def step(xb, vb, yb, wb):
        with tf.GradientTape() as tape:
            logit = smooth_logits_tf(head(xb), vb)
            neg = tf.reduce_sum(tf.nn.softplus(logit) * vb, 1) / tf.maximum(tf.reduce_sum(vb, 1), 1.0)
            best = tf.reduce_mean(tf.math.top_k(logit - 1e4 * (1.0 - vb), k=K).values, 1)
            loss = tf.reduce_mean(wb * ((1 - yb) * neg + yb * pw * tf.nn.softplus(-best))) + l2 * head.l2()
        grads = tape.gradient(loss, head.vars)
        opt.apply_gradients(zip(grads, head.vars))
        return loss

    by_set = collections.defaultdict(list)
    for a, j in train_idx:
        by_set[a].append(j)
    blocks = []
    for a, js in by_set.items():
        js = np.sort(js)
        blocks += [(a, js[s0:s0 + 24]) for s0 in range(0, len(js), 24)]
    for ep in range(epochs):
        order = rs.permutation(len(blocks))
        tot, steps = 0.0, 0
        for g0 in range(0, len(order), 3):
            xs, vs, ys, ws = [], [], [], []
            for bi in order[g0:g0 + 3]:
                a, js = blocks[bi]
                items, F, V = sets[a]
                for j in js:                                  # nv of a photo's drawings an epoch: the disk reads
                    k = nv_rd if items[j]["label"] == 1 else nv
                    for v in rs.choice(F.shape[1], min(k, F.shape[1]), replace=False):
                        xs.append(np.asarray(F[j, v], np.float32)[None])
                        vs.append(V[j, v][None])
                        ys.append(np.full(1, items[j]["label"], np.float32))
                        ws.append(np.full(1, wt.get((a, j), 1.0), np.float32))
            X, Vv, Y, W = (np.concatenate(xs), np.concatenate(vs).astype(np.float32), np.concatenate(ys),
                           np.concatenate(ws))
            perm = rs.permutation(len(X))
            for s0 in range(0, len(perm), batch):
                sel = perm[s0:s0 + batch]
                tot += float(step(tf.constant(X[sel]), tf.constant(Vv[sel]), tf.constant(Y[sel]), tf.constant(W[sel])))
                steps += 1
        if verbose:
            print(f"    epoch {ep + 1}/{epochs}: loss {tot / max(1, steps):.4f}", flush=True)
    return head.numpy()


def fit_many(sets, train_idx, kind, seeds=1, seed=0, verbose=False, **kw):
    """``seeds`` heads fitted from different starts, as one: their mean answer — an MLP's hidden layers side by
    side (48 · ``seeds`` units) and their outputs averaged, a linear head's weights averaged. With few detachments
    to learn from, one fit's answer on a camera it has not seen moves a lot with the start; the mean much less."""
    hs = []
    for k in range(seeds):
        if verbose and seeds > 1:
            print(f"  fit {k + 1}/{seeds}", flush=True)
        hs.append(fit(sets, train_idx, kind, seed=seed + k, verbose=verbose, **kw))
    if len(hs) == 1:
        return hs[0]
    if kind == "linear":
        return {"kind": "linear", "w": np.mean([h["w"] for h in hs], 0).astype(np.float32),
                "b": float(np.mean([h["b"] for h in hs]))}
    return {"kind": "mlp", "W1": np.concatenate([h["W1"] for h in hs], 1), "b1": np.concatenate([h["b1"] for h in hs]),
            "w2": (np.concatenate([np.ravel(h["w2"]) for h in hs]) / len(hs)).astype(np.float32),
            "b2": float(np.mean([h["b2"] for h in hs]))}


def score_photo(h, F, V, j) -> float:
    """rdnet's photo score of photo ``j`` as the program reads it: it and its mirror image averaged."""
    l0 = apply_head(h, np.asarray(F[j, 0], np.float32)).reshape(G, G)
    l1 = apply_head(h, np.asarray(F[j, 1], np.float32)).reshape(G, G)[:, ::-1]
    valid = V[j, 0].reshape(G, G)
    L = 0.5 * (l0 + l1)
    return max((s[0] for s in R.window_scores(R.smooth(np.where(valid, L, 0.0), valid), valid)), default=-1e4)


def auc(y, s):
    pos, neg = s[y == 1], s[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    order = np.argsort(-s)
    rank = np.empty(len(s))
    rank[order] = np.arange(len(s))
    return 1.0 - (rank[y == 1].sum() - len(pos) * (len(pos) - 1) / 2.0) / (len(pos) * len(neg))


def report(tag, y, s, classes=None):
    y, s = np.asarray(y), np.asarray(s)
    print(f"  {tag}: {int((y == 1).sum())} detachments, {int((y == 0).sum())} others — AUC {auc(y, s):.4f}")
    for t in sorted({1.5, 2.0, R.SCORE, R.SCORE_WIDE, 4.0}):
        p, n = s[y == 1], s[y == 0]
        print(f"     score > {t:.1f}: {int((p > t).sum())}/{len(p)} of the detachments found ({100 * (p > t).mean() if len(p) else 0:.1f} %), "
              f"{int((n > t).sum())}/{len(n)} others taken for one ({100 * (n > t).mean() if len(n) else 0:.2f} %)")
    if classes is not None:
        wrong = sorted(np.asarray(classes)[(y == 0) & (s > R.SCORE)])
        print(f"     taken for a detachment at {R.SCORE}: " + (", ".join(map(str, wrong)) or "none"))


# -- the model file --------------------------------------------------------------------------------------------
def export(h: dict, out: Path):
    """The head written into a copy of the model file (the backbone as it is): a linear head replaces the
    numbers of its 1 × 1 convolution; an MLP head replaces that convolution by Conv · Relu · Conv."""
    import onnx
    from onnx import helper, numpy_helper
    m = onnx.load(str(R.MODEL))
    g = m.graph
    inits = {i.name: i for i in g.initializer}
    conv = next(n for n in g.node if n.op_type == "Conv" and (W_NAME in n.input or n.name == "rd_out_conv"))
    if h["kind"] == "linear":
        w, b = h["w"].reshape(1, C, 1, 1).astype(np.float32), np.array([h["b"]], np.float32)
        if W_NAME in inits:
            inits[W_NAME].CopyFrom(numpy_helper.from_array(w, W_NAME))
            inits[B_NAME].CopyFrom(numpy_helper.from_array(b, B_NAME))
        else:                                                      # the file holds an MLP head: back to one convolution
            for n in [n for n in g.node if n.name in ("rd_hidden_conv", "rd_hidden_relu")]:
                g.node.remove(n)
            for name in ("rd_W1", "rd_b1", "rd_w2", "rd_b2"):
                g.initializer.remove(inits[name])
            g.initializer.extend([numpy_helper.from_array(w, W_NAME), numpy_helper.from_array(b, B_NAME)])
            conv.input[0], conv.input[1], conv.input[2] = FEAT, W_NAME, B_NAME
    else:
        H = h["W1"].shape[1]
        for name in ("rd_W1", "rd_b1", "rd_w2", "rd_b2", W_NAME, B_NAME):
            if name in inits:
                g.initializer.remove(inits[name])
        g.initializer.extend([numpy_helper.from_array(np.ascontiguousarray(h["W1"].T.reshape(H, C, 1, 1)).astype(np.float32), "rd_W1"),
                              numpy_helper.from_array(h["b1"].astype(np.float32), "rd_b1"),
                              numpy_helper.from_array(h["w2"].reshape(1, H, 1, 1).astype(np.float32), "rd_w2"),
                              numpy_helper.from_array(np.array([h["b2"]], np.float32), "rd_b2")])
        for n in [n for n in g.node if n.name in ("rd_hidden_conv", "rd_hidden_relu")]:   # the file's MLP head
            g.node.remove(n)
        idx = list(g.node).index(conv)                             # (where its last convolution is, once they are gone)
        final = conv.output[0]
        g.node.remove(conv)
        for k, n in enumerate((helper.make_node("Conv", [FEAT, "rd_W1", "rd_b1"], ["rd_hidden"], name="rd_hidden_conv", kernel_shape=[1, 1]),
                               helper.make_node("Relu", ["rd_hidden"], ["rd_hidden_relu"], name="rd_hidden_relu"),
                               helper.make_node("Conv", ["rd_hidden_relu", "rd_w2", "rd_b2"], [final], name="rd_out_conv", kernel_shape=[1, 1]))):
            g.node.insert(idx + k, n)
    onnx.checker.check_model(m)
    out.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(m, str(out))


def check_written(h: dict, out: Path, sets, allidx, n=8) -> float:
    """The written file, read by OpenCV as the program does, against the fit: the largest difference in a
    photo's score."""
    net = cv2.dnn.readNetFromONNX(np.frombuffer(out.read_bytes(), np.uint8))
    worst = 0.0
    for a, j in allidx[:n]:
        items, F, V = sets[a]
        img = square(items[j]["path"])
        valid = R.lit_cells(img)
        x = (img.astype(np.float32) / 127.5 - 1.0)[None]
        net.setInput(np.ascontiguousarray(x))
        L = np.asarray(net.forward(), np.float32).reshape(G, G)
        got = max((s[0] for s in R.window_scores(R.smooth(np.where(valid, L, 0.0), valid), valid)), default=0.0)
        want = apply_head(h, np.asarray(F[j, 0], np.float32)).reshape(G, G)
        want = max((s[0] for s in R.window_scores(R.smooth(np.where(valid, want, 0.0), valid), valid)), default=0.0)
        worst = max(worst, abs(got - want))
    return worst


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("sets", nargs="+", help="name=PATH:kind (kinds: jsiec, rfmid2, eyedisease, twofold, folders, synth)")
    ap.add_argument("--cv", action="store_true")
    ap.add_argument("--loo", action="store_true")
    ap.add_argument("--head", default="mlp", choices=("linear", "mlp"))
    ap.add_argument("--hidden", type=int, default=48)
    ap.add_argument("--seeds", type=int, default=1, help="the head is the mean of this many fits (default 1)")
    ap.add_argument("--seed", type=int, default=0, help="the first fit's start (the others: the next numbers)")
    ap.add_argument("--balance", action="store_true",
                    help="every set's detachments weigh the same in the loss (a set with few counts as much)")
    ap.add_argument("--work", type=Path, default=Path("rd_work"))
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--top", type=float, default=R.TOP)
    ap.add_argument("--l2", type=float, default=3e-4)
    ap.add_argument("--nv", type=int, default=2, help="drawings of a photo read in one epoch, of 7 (default 2)")
    ap.add_argument("--nv-rd", type=int, default=None,
                    help="… of a detachment photo (default: as --nv) — with few detachments, all seven each epoch "
                         "(their weight in the loss stays the same)")
    ap.add_argument("--out", type=Path, default=R.MODEL)
    ap.add_argument("--write", action="store_true", help="write the fitted head into --out")
    ap.add_argument("--review", action="append", default=[], metavar="NAME=FILE",
                    help="a JSON {file name: rd | not | unsure} that overrides a set's detachment labels — the photos "
                         "judged by eye (tools/detach_review_eyedisease.json for the Eye Disease Image Dataset's "
                         "original photos, tools/detach_review_gh.json for its GitHub repack, whose "
                         "detachment class holds many healthy-looking photos): 'rd' stays a detachment, the rest are "
                         "left out of the fit")
    ap.add_argument("--most", action="append", default=[], metavar="NAME=N",
                    help="at most N photos of one class without a detachment of set NAME (evenly picked, the same "
                         "every run) — for the big sets whose healthy and other classes are thousands of photos: "
                         "the features take 6.3 MB a photo")
    ap.add_argument("--per-group", type=int, default=2, help="at most this many copies of a photo are used (default 2)")
    a = ap.parse_args()
    most = {m.split("=", 1)[0]: int(m.split("=", 1)[1]) for m in a.most}
    reviews = {r.split("=", 1)[0]: json.load(open(r.split("=", 1)[1], encoding="utf-8")) for r in a.review}
    sets, names = [], []
    for spec in a.sets:
        name, items = photos(spec, most.get(spec.split("=", 1)[0], 0))
        for it in items:
            seen = reviews.get(name, {}).get(Path(it["path"]).name)
            if it["label"] == 1 and seen is not None:
                it["label"] = 1 if seen == "rd" else -1
        F, V = extract(items, a.work, name)
        groups = group_copies(items, F)
        print(f"{name}: {len(items)} photos ({groups} once copies are counted once), "
              f"{sum(i['label'] == 1 for i in items)} detachments, {sum(i['label'] == -1 for i in items)} unsure")
        sets.append((items, F, V))
        names.append(name)
    used = collections.Counter()
    allidx = []
    for i, (items, F, V) in enumerate(sets):
        for j in range(len(items)):
            if items[j]["label"] >= 0 and V[j, 0].any() and used[(i, items[j]["group"])] < a.per_group:
                used[(i, items[j]["group"])] += 1
                allidx.append((i, j))
    y = np.array([sets[i][0][j]["label"] for i, j in allidx])
    cls = [sets[i][0][j]["cls"] for i, j in allidx]
    if a.cv:
        groups = np.array([f"{names[i]}:{sets[i][0][j]['group']}" for i, j in allidx])
        ug = np.unique(groups)
        gfold = dict(zip(ug, np.random.RandomState(0).permutation(len(ug)) % 5))
        fold = np.array([gfold[g] for g in groups])
        s = np.zeros(len(allidx))
        for k in range(5):
            h = fit_many(sets, [allidx[i] for i in np.nonzero(fold != k)[0]], a.head, a.seeds, seed=10 * k, top=a.top, l2=a.l2, epochs=a.epochs, hidden=a.hidden, nv=a.nv, nv_rd=a.nv_rd, balance=a.balance)
            for i in np.nonzero(fold == k)[0]:
                s[i] = score_photo(h, sets[allidx[i][0]][1], sets[allidx[i][0]][2], allidx[i][1])
            print(f"  fold {k + 1}/5 done", flush=True)
        np.save(a.work / "cv_scores.npy", s)
        print("five-fold cross-validation (every photo judged by a head that did not see it, nor its copies):")
        report("all", y, s, cls)
        for i, n in enumerate(names):
            m = np.array([si == i for si, _j in allidx])
            report(n, y[m], s[m])
        return
    if a.loo:
        for i, n in enumerate(names):
            h = fit_many(sets, [x for x in allidx if x[0] != i], a.head, a.seeds, seed=a.seed, top=a.top, l2=a.l2, epochs=a.epochs, hidden=a.hidden, nv=a.nv, nv_rd=a.nv_rd, balance=a.balance)
            te = [k for k, x in enumerate(allidx) if x[0] == i]
            s = np.array([score_photo(h, sets[i][1], sets[i][2], allidx[k][1]) for k in te])
            report(f"{n}, judged by a head fitted on the other sets", y[te], s)
        return
    h = fit_many(sets, allidx, a.head, a.seeds, seed=a.seed, top=a.top, l2=a.l2, epochs=a.epochs, hidden=a.hidden, verbose=True, nv=a.nv, nv_rd=a.nv_rd, balance=a.balance)
    s = np.array([score_photo(h, sets[i][1], sets[i][2], j) for i, j in allidx])
    print("on the photos it was fitted on (not a measure of how good it is — see --cv and --loo):")
    report("all", y, s, cls)
    np.savez(a.work / "head.npz", **{k: v for k, v in h.items()})
    if not a.write:
        print(f"the head is in {a.work / 'head.npz'} — run again with --write to put it into {a.out}")
        return
    export(h, a.out)
    R._net, R._error = None, ""
    worst = check_written(h, a.out, sets, allidx)
    print(f"wrote {a.out} ({a.out.stat().st_size / 1e6:.1f} MB) — OpenCV against the fit: off by {worst:.3f} at most")


if __name__ == "__main__":
    main()
