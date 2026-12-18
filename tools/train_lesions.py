"""Fit the lesion heads of ``fundusview/lesions.py`` and write ``fundusview/rd_model/lesions.onnx`` (+ ``lesions.json``).

    python tools/train_lesions.py SET [SET ...] [--cv] [--ppd 20] [--epochs 12] [--hidden 64] [--work DIR] [--write]

What 0.13.88 ships was fitted with (IDRiD's segmentation part, and its "no retinopathy" photos)::

    python tools/train_lesions.py "idrid=data/IDRiD/A. Segmentation:idridseg" \\
        "idrid0=data/IDRiD_data:negatives" "synth=80:synth" --write

(``--cv`` instead of ``--write`` for the measurements of ``docs/lesion_learn.md``.)

A ``SET`` is ``name=PATH:kind``:

* ``idridseg`` — the ``A. Segmentation`` folder of the Indian Diabetic Retinopathy Image Dataset (IDRiD,
  doi:10.21227/H25W98, CC BY 4.0): ``1. Original Images`` and ``2. All Segmentation Groundtruths`` (their
  ``a. Training Set`` · ``b. Testing Set``), a mask a lesion kind (``_MA`` · ``_HE`` · ``_EX`` · ``_SE``);
* ``negatives`` — a folder (searched through) of photos with none of the lesions: every cell is "none";
* ``masks`` — **the hospital's own photos**: a folder of photos (``x.jpg``) with, next to each, a mask a lesion
  kind it shows (``x_HE.png`` …; white = the lesion) — a photo without masks counts as showing none;
* ``synth`` — PATH is a count: drawings of a normal fundus the program makes itself (``demo.synth_fundus``) — the
  program must find nothing on its own waiting-room picture.

How (see lesions.py for what the model is):

* each photo is drawn as lesions.py reads it — the square round its image circle at ``--ppd`` pixels a degree —
  and, with its masks moved alike, five more times: mirrored · upside down 1.2 × larger, colours shifted, JPEG ·
  turned half round 0.85 × smaller, blurred a little · dull, dark, bluish or hue-turned, moved off centre, JPEG ·
  as a two-laser (red · green) picture, JPEG (the colour changes are tools/train_detach.py's);
* every cell (16 × 16 px of the drawing) gets, for each lesion kind, "shows it" when the mask covers
  ``POS_SHARE`` of the cell (a microaneurysm: any of it), "does not" when the mask does not touch it — cells
  with a little of a lesion in them are left out of the loss;
* the head (the backbone's 576 numbers of a cell and the mean of its 3 × 3 neighbours' → ``--hidden`` → one
  answer a kind) is fitted by Adam on the cross-entropy, a lesion kind's positive cells weighted up to a
  quarter of its negatives.

``--cv``: five-fold cross-validation by photo — every number of the report from heads that did not see the photo.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
from PIL import Image  # noqa: E402

from fundusview import lesions as L  # noqa: E402
from fundusview import rdnet as R  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_detach as TD  # noqa: E402  (the colour changes)
import lesion_artifacts as ART  # noqa: E402  (dust · reflexes · rim glare · lash shadow)

FEAT = TD.FEAT
C = 576
KINDS = [k.key for k in L.KINDS]          # ("MA", "HE", "EX", "SE")
POS_SHARE = {"MA": 0.0, "HE": 0.04, "EX": 0.02, "SE": 0.04}
VARIANTS = 7                              # 6: the photo with artifacts painted on (lesion_artifacts.py)
ARTIFACTS = 6
NEG_KEEP = 0.35                           # the share of a lesion-free photo's cells kept (they are many and alike)
IMAGES = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")
IDRID_DIRS = {"MA": "1. Microaneurysms", "HE": "2. Haemorrhages", "EX": "3. Hard Exudates", "SE": "4. Soft Exudates"}


# -- the sets ----------------------------------------------------------------------------------------------
def photos(spec: str):
    """``[{"path", "masks": {kind: path}, "src", "neg"}]`` of one ``name=PATH:kind``."""
    name, rest = spec.split("=", 1)
    path, _, kind = rest.rpartition(":")
    root = Path(path)
    out = []
    if kind == "idridseg":
        for part in ("a. Training Set", "b. Testing Set"):
            for f in sorted((root / "1. Original Images" / part).glob("*.jpg")):
                masks = {}
                for k, d in IDRID_DIRS.items():
                    m = root / "2. All Segmentation Groundtruths" / part / d / f"{f.stem}_{k}.tif"
                    if m.exists():
                        masks[k] = str(m)
                out.append({"path": str(f), "masks": masks, "src": name, "neg": False, "fov": 50.0})
    elif kind == "negatives":
        for f in sorted(root.rglob("*")):
            if f.suffix.lower() in IMAGES:
                out.append({"path": str(f), "masks": {}, "src": name, "neg": True, "fov": 50.0})
    elif kind == "masks":
        for f in sorted(root.rglob("*")):
            if f.suffix.lower() not in IMAGES or any(f.stem.endswith("_" + k) for k in KINDS):
                continue
            masks = {k: str(m) for k in KINDS for m in [next(f.parent.glob(f"{f.stem}_{k}.*"), None)] if m}
            out.append({"path": str(f), "masks": masks, "src": name, "neg": not masks, "fov": 45.0})
    elif kind == "synth":
        out = [{"path": f"synth:{i}", "masks": {}, "src": name, "neg": True, "fov": 50.0} for i in range(int(path))]
    else:
        raise SystemExit(f"unknown kind {kind!r}")
    return out


def _mask(path) -> np.ndarray:
    m = np.asarray(Image.open(path))
    if m.ndim == 3:
        m = m[..., :3].max(axis=2)
    return (m > 0).astype(np.uint8)


def _synth(i: int, side: int) -> np.ndarray:
    from fundusview import demo
    rs = np.random.RandomState(5000 + i)
    tint = np.array([0.80, 0.40, 0.22]) * rs.uniform(0.75, 1.2, 3)
    if rs.rand() < 0.2:
        tint = tint * rs.uniform(0.7, 1.0) + rs.uniform(0.0, 0.25)
    tint = tuple(float(t) for t in np.clip(tint, 0.1, 1.0))
    return demo.synth_fundus(eye="OD" if rs.rand() < 0.5 else "OS", fov_deg=50.0, fov_type="external",
                             projection=["equidistant", "radial", "stereographic"][rs.randint(3)],
                             size=(side, side), seed=int(rs.randint(1, 10 ** 6)), tint=tint,
                             circle=(side / 2.0, side / 2.0, side / 2.0 * rs.uniform(0.9, 0.99)))


def drawn(item, ppd: float):
    """The photo's square at ``ppd`` (uint8 rgb) and its masks moved alike (float32, the share of each pixel
    covered; one channel a kind of ``KINDS``)."""
    tmax = item["fov"] / 2.0
    if item["path"].startswith("synth:"):
        side = L.canvas_side(tmax, ppd)
        return _synth(int(item["path"].split(":")[1]), side), np.zeros((side, side, len(KINDS)), np.float32)
    rgb = np.asarray(Image.open(item["path"]).convert("RGB"))
    circle = R.field_of(rgb)
    img, k, x0, y0 = L.canvas(rgb, circle, tmax, ppd)
    side = img.shape[0]
    M = np.zeros((side, side, len(KINDS)), np.float32)
    for c, kind in enumerate(KINDS):
        if kind in item["masks"]:
            m = _mask(item["masks"][kind]).astype(np.float32)
            M[..., c] = L.canvas(m[..., None].repeat(3, axis=2) * 255, circle, tmax, ppd)[0][..., 0] / 255.0
    return img, M


# -- the drawings: geometry on the photo and its masks, colour on the photo --------------------------------
def _geo(img, M, flip_x=False, turn=False, scale=1.0, dx=0, dy=0):
    s = img.shape[0]
    a = np.float32([[scale * (-1 if flip_x else 1), 0, 0], [0, scale, 0]])
    if turn:
        a = a * np.float32([[-1], [-1]])
    c = (s - 1) / 2.0
    a[0, 2] = c - a[0, 0] * c - a[0, 1] * c + dx
    a[1, 2] = c - a[1, 0] * c - a[1, 1] * c + dy
    out = cv2.warpAffine(img, a, (s, s), flags=cv2.INTER_LINEAR, borderValue=0)
    Mo = np.stack([cv2.warpAffine(np.ascontiguousarray(M[..., i]), a, (s, s), flags=cv2.INTER_LINEAR, borderValue=0)
                   for i in range(M.shape[2])], axis=2)
    return out, Mo


def variant(img, M, v: int, seed: int):
    if v == 0:
        return img, M
    rs = np.random.RandomState(seed * 13 + v)
    if v == ARTIFACTS:                    # the same photo with a camera's artifacts: none of them a lesion
        out, _ = ART.paint(img, M, rs)
        return TD._jpeg(out, rs, 80, 95), M
    s = img.shape[0]
    if v == 1:
        return _geo(img, M, flip_x=True)
    if v == 2:
        out, Mo = _geo(img, M, turn=False, scale=1.2)
        out, Mo = out[::-1], Mo[::-1]
        return TD._jpeg(TD._jitter(np.ascontiguousarray(out), rs), rs), np.ascontiguousarray(Mo)
    if v == 3:
        out, Mo = _geo(img, M, turn=True, scale=0.85)
        return cv2.GaussianBlur(TD._jitter(out, rs), (0, 0), float(rs.uniform(0.5, 0.9))), Mo
    if v == 4:
        out = TD.dull(img, rs)
        dx, dy = (int(rs.uniform(-0.18, 0.18) * s) for _ in range(2))
        out, Mo = _geo(out, M, flip_x=rs.rand() < 0.5, dx=dx, dy=dy)
        return TD._jpeg(out, rs), Mo
    out = TD.pseudo_colour(img, rs)
    out, Mo = _geo(out, M, flip_x=rs.rand() < 0.5)
    return TD._jpeg(out, rs, 70, 95), Mo


def cell_targets(M: np.ndarray) -> np.ndarray:
    """(n·n, kinds): 1 shows it, 0 does not, -1 left out."""
    n = M.shape[0] // L.CELL
    share = M[:n * L.CELL, :n * L.CELL].reshape(n, L.CELL, n, L.CELL, -1)
    mean, peak = share.mean(axis=(1, 3)), share.max(axis=(1, 3))
    T = np.full(mean.shape, -1.0, np.float32)
    for c, kind in enumerate(KINDS):
        t = POS_SHARE[kind]
        if t == 0.0:
            on = peak[..., c] >= 0.3
        else:
            on = mean[..., c] >= t
        T[..., c][on] = 1.0
        T[..., c][peak[..., c] < 0.05] = 0.0
    return T.reshape(n * n, -1)


# -- the features --------------------------------------------------------------------------------------------
def backbone_session():
    """onnxruntime on the backbone of the shipped detachment model, any picture size."""
    import onnx
    import onnxruntime as ort
    m = onnx.load(str(R.MODEL))
    g = m.graph
    keep = []
    for node in g.node:
        keep.append(node)
        if FEAT in node.output:
            break
    del g.node[:]
    g.node.extend(keep)
    del g.output[:]
    g.output.extend([onnx.helper.make_tensor_value_info(FEAT, onnx.TensorProto.FLOAT, None)])
    for d in g.input[0].type.tensor_type.shape.dim[1:3]:
        d.ClearField("dim_value")
        d.dim_param = "hw"
    used = {i for node in g.node for i in node.input}
    inits = [x for x in g.initializer if x.name in used]
    del g.initializer[:]
    g.initializer.extend(inits)
    so = ort.SessionOptions()
    so.intra_op_num_threads = max(1, os.cpu_count() or 1)
    return ort.InferenceSession(m.SerializeToString(), so, providers=["CPUExecutionProvider"]), g.input[0].name


def with_context(F: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """(n, n, 576) → (n, n, 1152): each cell's numbers and the mean of its 3 × 3 lit neighbours' (as the model
    file does it: lesions.onnx's AveragePool over the features times the lit mask)."""
    v = valid.astype(np.float32)[..., None]
    P = np.pad(F * v, ((1, 1), (1, 1), (0, 0)))
    n0, n1 = F.shape[:2]
    num = sum(P[dy:dy + n0, dx:dx + n1] for dy in range(3) for dx in range(3)) / 9.0
    return np.concatenate([F, num], axis=2)


def extract(items, ppd: float, work: Path, tag: str):
    """Features (context included) of the kept cells of every drawing, with their targets — on disk in ``work``."""
    work.mkdir(parents=True, exist_ok=True)
    meta_p = work / f"{tag}.json"
    if meta_p.exists():
        meta = json.loads(meta_p.read_text())
        if meta.get("n") == len(items) and meta.get("ppd") == ppd:
            return _open(work, tag, meta)
    sess, inp = backbone_session()
    chunks_T, chunks_I = [], []
    raw = open(work / f"{tag}.X.raw", "wb")          # (written as it comes: the features do not fit in memory)
    rows = 0
    rs = np.random.RandomState(0)
    t0 = time.time()
    for i, item in enumerate(items):
        try:
            img0, M0 = drawn(item, ppd)
        except Exception as e:  # noqa: BLE001
            print(f"  skipped {item['path']}: {e}")
            continue
        nv = VARIANTS if not item["neg"] else 4
        for v in range(nv):
            vv = v if not item["neg"] else (0, 4, 5, ARTIFACTS)[v]
            img, M = variant(img0, M0, vv, i)
            f = sess.run(None, {inp: (img.astype(np.float32) / 127.5 - 1.0)[None]})[0][0]
            f = np.transpose(f, (1, 2, 0))
            n = f.shape[0]
            valid = L.lit_cells(img)[:n, :n]
            T = cell_targets(M)
            keep = valid.ravel().copy()
            if item["neg"]:
                keep &= rs.rand(n * n) < NEG_KEEP
            X = with_context(f, valid).reshape(n * n, -1)[keep].astype(np.float16)
            raw.write(X.tobytes())
            rows += len(X)
            chunks_T.append(T[keep])
            chunks_I.append(np.stack([np.full(keep.sum(), i), np.full(keep.sum(), vv),
                                      np.nonzero(keep)[0], np.full(keep.sum(), n)], axis=1).astype(np.int32))
        if i % 20 == 0:
            print(f"  {tag}: {i}/{len(items)} ({time.time() - t0:.0f}s)", flush=True)
    raw.close()
    np.save(work / f"{tag}.T.npy", np.concatenate(chunks_T))
    np.save(work / f"{tag}.I.npy", np.concatenate(chunks_I))
    meta = {"n": len(items), "ppd": ppd, "rows": rows, "dim": 2 * C}
    meta_p.write_text(json.dumps(meta))
    return _open(work, tag, meta)


def _open(work: Path, tag: str, meta: dict):
    X = np.memmap(work / f"{tag}.X.raw", dtype=np.float16, mode="r", shape=(meta["rows"], meta["dim"]))
    return X, np.load(work / f"{tag}.T.npy"), np.load(work / f"{tag}.I.npy"), meta


# -- the head (numpy: Adam on a two-layer net) --------------------------------------------------------------
class Head:
    def __init__(self, d, hidden, k, mu, sd, seed=0):
        rs = np.random.RandomState(seed)
        self.mu, self.sd = mu.astype(np.float32), sd.astype(np.float32)
        self.P = {"W1": rs.normal(0, np.sqrt(2.0 / d), (d, hidden)).astype(np.float32),
                  "b1": np.zeros(hidden, np.float32),
                  "W2": rs.normal(0, np.sqrt(1.0 / hidden), (hidden, k)).astype(np.float32),
                  "b2": np.full(k, -3.0, np.float32)}
        self.m = {a: np.zeros_like(b) for a, b in self.P.items()}
        self.v = {a: np.zeros_like(b) for a, b in self.P.items()}
        self.t = 0

    def forward(self, x):
        z = (x - self.mu) / self.sd
        h = np.maximum(z @ self.P["W1"] + self.P["b1"], 0.0)
        return z, h, h @ self.P["W2"] + self.P["b2"]

    def step(self, x, T, w, lr, l2):
        z, h, o = self.forward(x)
        p = 1.0 / (1.0 + np.exp(-np.clip(o, -30, 30)))
        m = (T >= 0).astype(np.float32)
        g = (p - np.maximum(T, 0)) * m * w / max(len(x), 1)
        G = {"W2": h.T @ g + l2 * self.P["W2"], "b2": g.sum(0)}
        dh = (g @ self.P["W2"].T) * (h > 0)
        G["W1"] = z.T @ dh + l2 * self.P["W1"]
        G["b1"] = dh.sum(0)
        self.t += 1
        for a in self.P:
            self.m[a] = 0.9 * self.m[a] + 0.1 * G[a]
            self.v[a] = 0.999 * self.v[a] + 0.001 * G[a] ** 2
            mh = self.m[a] / (1 - 0.9 ** self.t)
            vh = self.v[a] / (1 - 0.999 ** self.t)
            self.P[a] -= lr * mh / (np.sqrt(vh) + 1e-8)

    def logits(self, x):
        out = []
        for s in range(0, len(x), 65536):
            out.append(self.forward(np.asarray(x[s:s + 65536], np.float32))[2])
        return np.concatenate(out) if out else np.zeros((0, len(KINDS)), np.float32)

    def raw(self) -> dict:
        """The head on the raw features (the standardising folded in)."""
        W1 = self.P["W1"] / self.sd[:, None]
        return {"W1": W1, "b1": self.P["b1"] - self.mu @ W1, "W2": self.P["W2"], "b2": self.P["b2"]}


def fit(X, T, rows, hidden=64, epochs=12, lr=1e-3, l2=1e-4, seed=0, batch=4096, verbose=False, negw=None,
        posk=0.25):
    rs = np.random.RandomState(seed)
    rows = np.asarray(rows)
    sample = np.asarray(X[np.sort(rs.choice(rows, min(len(rows), 200000), replace=False))], np.float32)
    mu, sd = sample.mean(0), sample.std(0) + 1e-3
    head = Head(X.shape[1], hidden, T.shape[1], mu, sd, seed)
    Tt = T[rows]
    pos = (Tt == 1).sum(0).astype(np.float32)
    neg = (Tt == 0).sum(0).astype(np.float32)
    pw = np.minimum(neg / np.maximum(pos, 1.0) * posk, 50.0).astype(np.float32)
    block = 262144
    for ep in range(epochs):
        order = rs.permutation(len(rows))
        t0 = time.time()
        for b0 in range(0, len(order), block):
            idx = np.sort(rows[order[b0:b0 + block]])
            xb = np.asarray(X[idx], np.float32)
            tb = T[idx]
            sh = rs.permutation(len(idx))
            for s in range(0, len(idx), batch):
                j = sh[s:s + batch]
                w = np.where(tb[j] == 1, pw, 1.0).astype(np.float32)
                if negw is not None:                  # a lesion-free photo's cells count more (kept sparsely)
                    w *= negw[idx[j]][:, None]
                head.step(xb[j], tb[j], w, lr * (0.5 ** (ep // 5)), l2)
        if verbose:
            print(f"    epoch {ep + 1}/{epochs} ({time.time() - t0:.0f}s)", flush=True)
    return head


# -- measuring -----------------------------------------------------------------------------------------------
def auc(y, s):
    o = np.argsort(s)
    r = np.empty(len(s))
    r[o] = np.arange(1, len(s) + 1)
    n1 = int(y.sum())
    n0 = len(y) - n1
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / max(n1 * n0, 1))


def ap(y, s):
    o = np.argsort(-s)
    y = y[o]
    tp = np.cumsum(y)
    prec = tp / np.arange(1, len(y) + 1)
    return float((prec * y).sum() / max(y.sum(), 1))


def grid(values, I_rows, n):
    g = np.full((n, n), -1e4, np.float32)
    g.ravel()[I_rows[:, 2]] = values
    return g


def spots_report(items, I, T, logit, thr: dict, variant: int = 0):
    """Per kind: lesions found (cell components of the truth touched by a spot) · spots that touch the truth
    (of any kind) · spots on lesion-free photos — on one drawing of the photos judged (0: as taken,
    ARTIFACTS: with artifacts painted on)."""
    out = {}
    v0 = I[:, 1] == variant
    photos_ = sorted(set(I[v0, 0].tolist()))
    for c, kind in enumerate(KINDS):
        found = total = hit = spots = neg_spots = neg_photos = 0
        for i in photos_:
            r = np.nonzero(v0 & (I[:, 0] == i))[0]
            if len(r) == 0:
                continue
            n = int(I[r[0], 3])
            P = grid(logit[r, c], I[r], n)
            on = L.spots_from(P, thr[kind], kind)
            truth = grid(T[r, c], I[r], n) == 1
            anyt = np.zeros_like(truth)
            for cc in range(len(KINDS)):
                anyt |= grid(T[r, cc], I[r], n) >= 0.5
            if items[i]["neg"]:
                neg_photos += 1
                neg_spots += len(on)
                continue
            cnt, lab = cv2.connectedComponents(truth.astype(np.uint8), connectivity=8)
            seen = np.zeros((n, n), bool)
            for box in on:
                y0, x0, y1, x1 = box[:4]
                seen[y0:y1, x0:x1] = True
                spots += 1
                hit += bool(anyt[max(0, y0 - 1):y1 + 1, max(0, x0 - 1):x1 + 1].any())
            for k in range(1, cnt):
                total += 1
                found += bool(seen[lab == k].any())
        out[kind] = {"lesions": total, "found": found, "spots": spots, "true_spots": hit,
                     "neg_photos": neg_photos, "neg_spots": neg_spots}
    return out


def main() -> None:
    ap_ = argparse.ArgumentParser()
    ap_.add_argument("sets", nargs="+")
    ap_.add_argument("--ppd", type=float, default=L.PPD)
    ap_.add_argument("--hidden", type=int, default=64)
    ap_.add_argument("--epochs", type=int, default=12)
    ap_.add_argument("--work", default="lesion_work")
    ap_.add_argument("--cv", action="store_true")
    ap_.add_argument("--folds", type=int, default=5)
    ap_.add_argument("--write", action="store_true")
    ap_.add_argument("--out", default=str(L.MODEL))
    ap_.add_argument("--negw", type=float, default=1.0, help="weight of a lesion-free photo's cells")
    ap_.add_argument("--posk", type=float, default=0.25, help="positive cells weighted up to this share of the negatives")
    ap_.add_argument("--hold", default="IDRiD_59",
                     help="photos (file names without extension, comma separated) left out of the written model: the "
                          "tests' photo (tests/data/lesions_idrid59.jpg) is one it has not seen")
    ap_.add_argument("--tag", default="", help="a name for this run's cross-validation files")
    ap_.add_argument("--no-artifacts", action="store_true",
                     help="leave the drawings with artifacts out of the training (they are still judged with --cv)")
    ap_.add_argument("--thr", default="", help="kind=logit,… the spot thresholds written (default: from --cv's file)")
    a = ap_.parse_args()
    items = []
    for spec in a.sets:
        got = photos(spec)
        print(f"{spec.split('=')[0]}: {len(got)} photos ({sum(not g['neg'] for g in got)} with lesions)")
        items += got
    tag = f"lesions_{int(a.ppd)}_{len(items)}_v{VARIANTS}"
    X, T, I, _ = extract(items, a.ppd, Path(a.work), tag)
    print(f"cells: {len(X)} · features {X.shape[1]}")
    negw = np.where(np.array([it["neg"] for it in items])[I[:, 0]], a.negw, 1.0).astype(np.float32)
    for c, k in enumerate(KINDS):
        print(f"  {k}: {(T[:, c] == 1).sum()} positive · {(T[:, c] == 0).sum()} negative cells")
    train_rows = np.ones(len(I), bool) if not a.no_artifacts else I[:, 1] != ARTIFACTS
    if a.cv:
        rs = np.random.RandomState(1)
        fold = rs.permutation(len(items)) % a.folds
        logit = np.zeros((len(X), len(KINDS)), np.float32)
        for f in range(a.folds):
            tr = np.nonzero((fold[I[:, 0]] != f) & train_rows)[0]
            te = np.nonzero(fold[I[:, 0]] == f)[0]
            t0 = time.time()
            head = fit(X, T, tr, a.hidden, a.epochs, negw=negw, posk=a.posk)
            logit[te] = head.logits(X[te])
            print(f"  fold {f + 1}/{a.folds} ({time.time() - t0:.0f}s)", flush=True)
        v0 = I[:, 1] == 0
        res = {"ppd": a.ppd, "kinds": {}}
        for c, k in enumerate(KINDS):
            m = v0 & (T[:, c] >= 0)
            y = T[m, c]
            res["kinds"][k] = {"auc": auc(y, logit[m, c]), "ap": ap(y, logit[m, c])}
            print(f"{k}: cell AUC {res['kinds'][k]['auc']:.3f} · AP {res['kinds'][k]['ap']:.3f}")
        table = {}
        for t in (-1.0, 0.0, 1.0, 2.0, 3.0, 4.0):
            rep = spots_report(items, I, T, logit, {k: t for k in KINDS})
            table[t] = rep
            print(f"threshold {t:+.1f}: " + " | ".join(
                f"{k} found {r['found']}/{r['lesions']} · true spots {r['true_spots']}/{r['spots']} · "
                f"on {r['neg_photos']} clean photos {r['neg_spots']}" for k, r in rep.items()))
        res["spots"] = {str(t): v for t, v in table.items()}
        art = {}
        for t in (1.0, 2.0, 3.0):
            rep = spots_report(items, I, T, logit, {k: t for k in KINDS}, variant=ARTIFACTS)
            art[str(t)] = rep
            print(f"with artifacts, threshold {t:+.1f}: " + " | ".join(
                f"{k} found {r['found']}/{r['lesions']} · true spots {r['true_spots']}/{r['spots']} · "
                f"on {r['neg_photos']} clean photos {r['neg_spots']}" for k, r in rep.items()))
        res["artifacts"] = art
        Path(a.work, f"{tag}{a.tag}.cv.json").write_text(json.dumps(res, indent=1))
        np.save(Path(a.work, f"{tag}{a.tag}.cvlogit.npy"), logit)
        return
    hold = {h for h in a.hold.split(",") if h}
    held = np.array([Path(it["path"]).stem in hold for it in items])
    print(f"left out: {int(held.sum())} photo(s)")
    head = fit(X, T, np.nonzero(~held[I[:, 0]] & train_rows)[0], a.hidden, a.epochs, verbose=True, negw=negw, posk=a.posk)
    thr = dict(L.DEFAULT_THRESHOLDS)
    for part in filter(None, a.thr.split(",")):
        k, v = part.split("=")
        thr[k] = float(v)
    if a.write:
        export(head.raw(), Path(a.out), a.ppd, thr)
        print(f"written {a.out}")


def export(h: dict, out: Path, ppd: float, thr: dict) -> None:
    """The backbone of the detachment model with the lesion head after it: input a 448 px tile (NHWC, as rdnet),
    output (1, kinds, 28, 28) logits. The 3 × 3 neighbourhood mean is an AveragePool of the features times the lit
    mask — the mask a second input (1, 1, 28, 28), as cv2.dnn cannot derive it."""
    import onnx
    from onnx import helper, numpy_helper
    m = onnx.load(str(R.MODEL))
    g = m.graph
    keep = []
    for node in g.node:
        keep.append(node)
        if FEAT in node.output:
            break
    del g.node[:]
    g.node.extend(keep)
    used = {i for node in g.node for i in node.input}
    inits = [x for x in g.initializer if x.name in used]
    del g.initializer[:]
    g.initializer.extend(inits)
    del g.output[:]
    W1, b1, W2, b2 = (np.asarray(h[k], np.float32) for k in ("W1", "b1", "W2", "b2"))
    H = W1.shape[1]
    W1a, W1b = W1[:C], W1[C:]
    g.input.append(helper.make_tensor_value_info("lit", onnx.TensorProto.FLOAT, [1, 1, L.WINDOW, L.WINDOW]))
    g.initializer.extend([
        numpy_helper.from_array(np.ascontiguousarray(W1a.T.reshape(H, C, 1, 1)), "ls_W1a"),
        numpy_helper.from_array(np.ascontiguousarray(W1b.T.reshape(H, C, 1, 1)), "ls_W1b"),
        numpy_helper.from_array(b1, "ls_b1"),
        numpy_helper.from_array(np.ascontiguousarray(W2.T.reshape(-1, H, 1, 1)), "ls_W2"),
        numpy_helper.from_array(b2, "ls_b2"),
        numpy_helper.from_array(np.full((1, 1, 3, 3), 1.0 / 9.0, np.float32), "ls_box"),
    ])
    nodes = [
        helper.make_node("Mul", [FEAT, "lit"], ["ls_masked"], name="ls_masked"),
        # the 3 × 3 sum / 9 of the lit cells' features (zero outside), as cv2.blur with a constant border
        helper.make_node("AveragePool", ["ls_masked"], ["ls_ctx"], name="ls_ctx", kernel_shape=[3, 3],
                         pads=[1, 1, 1, 1], strides=[1, 1], count_include_pad=1),
        helper.make_node("Conv", [FEAT, "ls_W1a"], ["ls_ha"], name="ls_ha", kernel_shape=[1, 1]),
        helper.make_node("Conv", ["ls_ctx", "ls_W1b", "ls_b1"], ["ls_hb"], name="ls_hb", kernel_shape=[1, 1]),
        helper.make_node("Add", ["ls_ha", "ls_hb"], ["ls_h"], name="ls_h"),
        helper.make_node("Relu", ["ls_h"], ["ls_hr"], name="ls_hr"),
        helper.make_node("Conv", ["ls_hr", "ls_W2", "ls_b2"], ["lesions"], name="ls_out", kernel_shape=[1, 1]),
    ]
    g.node.extend(nodes)
    g.output.extend([helper.make_tensor_value_info("lesions", onnx.TensorProto.FLOAT, [1, len(KINDS), L.WINDOW, L.WINDOW])])
    g.input[0].type.tensor_type.shape.dim[0].ClearField("dim_param")
    g.input[0].type.tensor_type.shape.dim[0].dim_value = 1
    onnx.checker.check_model(m)
    out.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(m, str(out))
    out.with_suffix(".json").write_text(json.dumps({"ppd": ppd, "kinds": KINDS, "thresholds": thr}, indent=1) + "\n")


if __name__ == "__main__":
    main()
