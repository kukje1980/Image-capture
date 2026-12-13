"""Fit the detachment model of ``fundusview/rdnet.py`` and write ``fundusview/rd_model/detach.onnx``.

    python tools/train_detach.py PATH [--cv] [--work DIR] [--epochs 40] [--top 0.3] [--l2 0.001]

``PATH``: the unpacked ``1000images`` folder of https://zenodo.org/records/3477553 (JSIEC: 1000 fundus
photos in 39 folders, one a class; ``4.Rhegmatogenous RD`` are the detachments). ``--cv``: five-fold
cross-validation (by photo) instead of writing the model — what ``docs/detach_learn.md`` reports.
``--work``: where the features are kept between runs (about 4 GB; default ``./rd_work``).

Needs TensorFlow (``pip install tensorflow-cpu``) for the fitting and the export only — the program runs
the written model with OpenCV. The ImageNet weights of MobileNetV2 are fetched by Keras.

How it is fitted (see rdnet.py for what the model is):

* every photo is drawn as rdnet reads it (the square round its image circle, 448 px), four times: as it
  is · mirrored · upside down and 1.25 × larger · turned half round and 0.85 × smaller — the last three
  with their colours and brightness shifted a little, two of them squeezed as a JPEG at that size and one
  blurred, so the head does not lean on one camera's scale, orientation, tint or sharpness (nor take
  JPEG's blocks for folds: without this a photo saved small lost half its score);
* the backbone's 576 numbers for each of the 28 × 28 cells, each with its eight neighbours (rdnet.smooth);
* the head — one weight a number — by Adam on: every cell of a photo without a detachment is "not
  detached" (cross-entropy on every cell); of a photo with one, the mean of the ``--top`` most
  detachment-like cells must be "detached".
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
from PIL import Image  # noqa: E402

from fundusview import rdnet as R  # noqa: E402

LAYER = "block_13_expand_relu"
RD_CLASS = "4."
VARIANTS = 4
G = R.SIDE // R.CELL


def photos(root: Path):
    """``[(path, class name, is a detachment)]`` of the JSIEC folder."""
    out = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        for f in sorted(d.iterdir()):
            if f.suffix.lower() in (".jpg", ".jpeg", ".png"):
                out.append((f, d.name, d.name.startswith(RD_CLASS)))
    return out


def variant(sq: np.ndarray, v: int, seed: int) -> np.ndarray:
    """The ``v``-th drawing of a photo's square (see the module's text)."""
    if v == 0:
        return sq
    rs = np.random.RandomState(seed * 7 + v)
    s = R.SIDE
    if v == 1:
        out = sq[:, ::-1]
    elif v == 2:
        c = int(round(s / 1.25 / 2))
        out = cv2.resize(sq[s // 2 - c:s // 2 + c, s // 2 - c:s // 2 + c][::-1], (s, s), interpolation=cv2.INTER_LINEAR)
    else:
        small = int(round(s * 0.85 / 2)) * 2
        out = np.zeros_like(sq)
        o = (s - small) // 2
        out[o:o + small, o:o + small] = cv2.resize(sq[::-1, ::-1], (small, small), interpolation=cv2.INTER_AREA)
    gain = rs.uniform(0.9, 1.1, 3).astype(np.float32)
    gamma = float(rs.uniform(0.85, 1.18))
    x = np.power(np.ascontiguousarray(out).astype(np.float32) / 255.0, gamma) * gain
    out = np.clip(x * 255.0, 0, 255).astype(np.uint8)
    if v == 3:                               # a soft photo
        return cv2.GaussianBlur(out, (0, 0), float(rs.uniform(0.6, 1.1)))
    # a photo kept small and squeezed: JPEG's blocks at the size the model reads are not folds
    ok, buf = cv2.imencode(".jpg", out[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, int(rs.randint(55, 93))])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)[..., ::-1] if ok else out


def backbone():
    import tensorflow as tf
    base = tf.keras.applications.MobileNetV2(weights="imagenet", include_top=False, input_shape=(R.SIDE, R.SIDE, 3))
    return tf.keras.Model(base.input, base.get_layer(LAYER).output)


def smooth_features(f: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """rdnet.smooth on the features (the head is linear: the same as on its answers)."""
    v = valid.astype(np.float32)
    p = np.pad(f * v[..., None], ((1, 1), (1, 1), (0, 0)))
    pv = np.pad(v, 1)
    num = sum(p[dy:dy + G, dx:dx + G] for dy in range(3) for dx in range(3))
    den = sum(pv[dy:dy + G, dx:dx + G] for dy in range(3) for dx in range(3))
    return num / np.maximum(den, 1e-3)[..., None]


def extract(items, work: Path):
    """The smoothed features of every drawing (a memmap ``n × VARIANTS × G·G × 576``, float16) and the
    cells that show fundus."""
    work.mkdir(parents=True, exist_ok=True)
    fpath, vpath = work / "features.npy", work / "valid.npy"
    n = len(items)
    if fpath.exists() and vpath.exists():
        F = np.load(fpath, mmap_mode="r")
        if F.shape[:2] == (n, VARIANTS):
            return F, np.load(vpath)
    net = backbone()
    C = net.output_shape[3]
    F = np.lib.format.open_memmap(fpath, mode="w+", dtype=np.float16, shape=(n, VARIANTS, G * G, C))
    V = np.zeros((n, VARIANTS, G * G), bool)
    for i, (path, _cls, _rd) in enumerate(items):
        rgb = np.asarray(Image.open(path).convert("RGB"))
        sq = R.canvas(rgb, R.field_of(rgb), R.FIELD_DEG / 2.0)[0]
        assert sq.shape[0] == R.SIDE
        imgs = [variant(sq, v, i) for v in range(VARIANTS)]
        f = net.predict(np.stack(imgs).astype(np.float32) / 127.5 - 1.0, verbose=0)
        for v in range(VARIANTS):
            valid = R.lit_cells(imgs[v])
            V[i, v] = valid.ravel()
            F[i, v] = smooth_features(f[v], valid).reshape(G * G, C)
        if i % 100 == 0:
            print(f"  features {i}/{n}", flush=True)
    F.flush()
    np.save(vpath, V)
    return np.load(fpath, mmap_mode="r"), V


def fit(F, V, y, idx, top: float, l2: float, epochs: int, seed: int = 0):
    """The head on the photos ``idx`` (all their drawings): ``(w, b)`` on the raw features."""
    import tensorflow as tf
    C = F.shape[3]
    K = int(top * G * G)
    rs = np.random.RandomState(seed)
    take = rs.choice(idx, min(len(idx), 200), replace=False)
    x = np.asarray(F[np.sort(take), 0], np.float32)
    v = V[np.sort(take), 0][..., None].astype(np.float32)
    mu = (x * v).sum((0, 1)) / v.sum()
    sd = np.sqrt((((x - mu) ** 2) * v).sum((0, 1)) / v.sum()) + 1e-3
    tf.keras.utils.set_random_seed(seed)
    w, b = tf.Variable(tf.zeros((C,))), tf.Variable(-2.0)
    opt = tf.keras.optimizers.Adam(2e-3)
    pairs = np.array([(i, k) for i in idx for k in range(VARIANTS)])
    yy = y[pairs[:, 0]].astype(np.float32)
    pw = 0.5 * float((1 - yy).sum() / max(yy.sum(), 1.0))
    mu_t, sd_t = tf.constant(mu, tf.float32), tf.constant(sd, tf.float32)

    @tf.function
    def step(xb, vb, yb):
        with tf.GradientTape() as tape:
            logit = tf.tensordot((xb - mu_t) / sd_t, w, 1) + b
            neg = tf.reduce_sum(tf.nn.softplus(logit) * vb, 1) / tf.maximum(tf.reduce_sum(vb, 1), 1.0)
            best = tf.reduce_mean(tf.math.top_k(logit - 1e4 * (1.0 - vb), k=K).values, 1)
            loss = tf.reduce_mean((1 - yb) * neg + yb * pw * tf.nn.softplus(-best)) + l2 * tf.reduce_sum(w * w)
        grads = tape.gradient(loss, [w, b])
        opt.apply_gradients(zip(grads, [w, b]))
        return loss

    for _ep in range(epochs):
        order = rs.permutation(len(pairs))
        for s in range(0, len(order), 64):
            sel = pairs[np.sort(order[s:s + 64])]
            xb = np.stack([F[i, k] for i, k in sel]).astype(np.float32)
            vb = np.stack([V[i, k] for i, k in sel]).astype(np.float32)
            step(tf.constant(xb), tf.constant(vb), tf.constant(y[sel[:, 0]].astype(np.float32)))
    wn = w.numpy() / sd
    return wn.astype(np.float32), float(b.numpy() - (wn * mu).sum())


def score(F, V, i: int, w, b) -> float:
    """rdnet's photo-level score of photo ``i`` as it is (its one 45° window)."""
    logit = (np.asarray(F[i, 0], np.float32) @ w + b).reshape(G, G)
    valid = V[i, 0].reshape(G, G)
    return max((s[0] for s in R.window_scores(np.where(valid, logit, 0.0), valid)), default=-1e4)


def report(y, s, classes, names):
    neg, pos = s[y == 0], s[y == 1]
    order = np.argsort(-s)
    rank = np.empty(len(s))
    rank[order] = np.arange(len(s))
    auc = 1.0 - (rank[y == 1].sum() - len(pos) * (len(pos) - 1) / 2.0) / (len(pos) * len(neg))
    print(f"photos: {len(pos)} detachments, {len(neg)} others — AUC {auc:.4f}")
    for t in sorted({1.5, 2.0, R.SCORE, R.SCORE_WIDE, 4.0}):
        print(f"  score > {t:.1f}: {100 * (pos > t).mean():5.1f} % of the detachments found, "
              f"{(neg > t).sum()} of {len(neg)} others taken for one ({100 * (neg > t).mean():.2f} %)")
    wrong = [names[c] for c in classes[(y == 0) & (s > R.SCORE)]]
    print(f"  taken for a detachment at {R.SCORE}: " + (", ".join(sorted(wrong)) or "none"))


def export(w, b, out: Path):
    """The backbone and the head as one ONNX file (a 448 px picture in, 28 × 28 cell answers out — rdnet
    gives it tiles of that size only)."""
    import tensorflow as tf
    net = backbone()
    head = tf.keras.layers.Conv2D(1, 1, name="detached")
    model = tf.keras.Model(net.input, head(net.output))
    head.set_weights([w.reshape(1, 1, -1, 1), np.array([b], np.float32)])
    model.predict(np.zeros((1, R.SIDE, R.SIDE, 3), np.float32), verbose=0)
    out.parent.mkdir(parents=True, exist_ok=True)
    model.export(str(out), format="onnx", verbose=False)
    return model


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("path", type=Path)
    ap.add_argument("--cv", action="store_true")
    ap.add_argument("--work", type=Path, default=Path("rd_work"))
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--top", type=float, default=R.TOP)
    ap.add_argument("--l2", type=float, default=1e-3)
    ap.add_argument("--out", type=Path, default=R.MODEL)
    a = ap.parse_args()
    items = photos(a.path)
    names = sorted({c for _p, c, _r in items})
    classes = np.array([names.index(c) for _p, c, _r in items])
    y = np.array([int(r) for _p, _c, r in items])
    print(f"{len(items)} photos, {int(y.sum())} detachments")
    F, V = extract(items, a.work)
    if a.cv:
        s = np.zeros(len(y))
        rs = np.random.RandomState(0)
        fold = np.zeros(len(y), int)
        for cls in (0, 1):
            idx = rs.permutation(np.nonzero(y == cls)[0])
            fold[idx] = np.arange(len(idx)) % 5
        for k in range(5):
            w, b = fit(F, V, y, np.nonzero(fold != k)[0], a.top, a.l2, a.epochs, seed=k)
            for i in np.nonzero(fold == k)[0]:
                s[i] = score(F, V, i, w, b)
            print(f"  fold {k + 1}/5 done", flush=True)
        np.save(a.work / "cv_scores.npy", s)
        report(y, s, classes, names)
        return
    w, b = fit(F, V, y, np.arange(len(y)), a.top, a.l2, a.epochs)
    s = np.array([score(F, V, i, w, b) for i in range(len(y))])
    print("on the photos it was fitted on (not a measure of how good it is — see --cv):")
    report(y, s, classes, names)
    export(w, b, a.out)
    # the written file, read by OpenCV as the program does, must say the same
    R._net, R._error = None, ""
    worst = 0.0
    for i in list(np.nonzero(y == 1)[0][:6]) + list(np.nonzero(y == 0)[0][:6]):
        rgb = np.asarray(Image.open(items[i][0]).convert("RGB"))
        img = R.canvas(rgb, R.field_of(rgb), R.FIELD_DEG / 2.0)[0]
        valid = R.lit_cells(img)
        got = max(x[0] for x in R.window_scores(R.smooth(R.cell_logits(img), valid), valid))
        worst = max(worst, abs(got - s[i]))
    print(f"wrote {a.out} ({a.out.stat().st_size / 1e6:.1f} MB) — OpenCV against the fit: off by {worst:.3f} at most")


if __name__ == "__main__":
    main()
