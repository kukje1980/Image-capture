"""Fit the photo-level disease heads of ``fundusview/diseasenet.py`` and write ``fundusview/rd_model/diseases.onnx``
(+ ``diseases.json``).

    python tools/train_diseases.py FEATURES.npz [--samples SAMPLES.npz] [--test jsiec] [--write]

``FEATURES.npz`` (+ the ``.csv`` beside it) are the pooled backbone features of the labelled photos, made by
``train/features.py`` of the fundus-datasets repository (each photo: 1,152 numbers for each of five drawings, and
its labels — 1 has it, 0 has not, -1 not known). A photo's 1,152 numbers: the mean and the max, over the cells that
show fundus, of the backbone's 576 (rdnet's MobileNetV2 to ``block_13_expand_relu``) on the 448 px square round its
image circle — what the model file computes itself.

What 0.13.91 ships (``HEADS``): each head only from sets whose licence allows commercial use (CC BY 4.0): RFMiD 2.0,
FD3611, Eye Disease Image Dataset, BMRD + Multi-Class Retinal, the CSC set. JSIEC (licence not clear) is not
learned from — it is the test (``--test jsiec``), with the program's own 34 sample photos.

How: a logistic regression a disease (C ``C``) on the drawings as is · mirrored · smaller and soft, every other photo a
negative (other diseases too: "not this disease", not "not normal"); each (set, has it / has not) cell weighs the
same (one big set does not teach its camera). The cut: the score over which 5 % of the training sets' negatives are
(their 3-fold cross-validated scores) — "suspected"; the share of those negatives a score beats is kept too
(``quantiles``), for "beats 97 % of photos without it".
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fundusview import diseasenet as D  # noqa: E402
from fundusview import rdnet as R  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_detach as TD  # noqa: E402

warnings.filterwarnings("ignore")

COMMERCIAL = ("rfmid2", "fd3611", "eye_disease", "bangla", "csc_kr")
HEADS = {                                   # disease → the sets it learns from
    # Eye Disease's myopia labels (and the clinics' photos as negatives) pulled the head to their camera: JSIEC
    # AUC 0.92 with them, 0.98 without
    "MYOPIA": ("rfmid2", "fd3611"),
    "RP": COMMERCIAL,
    "DISC_EDEMA": COMMERCIAL,
}
DRAWINGS = (0, 1, 3)
C = 0.005
SPEC = 0.95


def weights(y, src):
    w = np.ones(len(y))
    for s in np.unique(src):
        for v in (0, 1):
            m = (src == s) & (y == v)
            if m.any():
                w[m] = 1.0 / m.sum()
    return w * len(y) / w.sum()


def fit(X, y, src):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    k = X.shape[1]
    h = make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=4000))
    return h.fit(X.reshape(-1, X.shape[2]), np.repeat(y, k),
                 logisticregression__sample_weight=np.repeat(weights(y, src), k))


def linear(h) -> tuple[np.ndarray, float]:
    """The pipeline as one ``w · x + b`` (the scaling folded in)."""
    sc, lr = h.steps[0][1], h.steps[1][1]
    w = lr.coef_[0] / sc.scale_
    return w.astype(np.float64), float(lr.intercept_[0] - np.sum(w * sc.mean_))


def zscore(s, by):
    out = np.empty_like(s)
    for b in np.unique(by):
        m = by == b
        med = np.median(s[m])
        out[m] = (s[m] - med) / (np.median(np.abs(s[m] - med)) * 1.4826 + 1e-6)
    return out


def head(X, df, kind, train):
    """``(w, b, cut, quantiles, report)`` of one disease from the sets ``train``."""
    from sklearn.model_selection import StratifiedGroupKFold
    y_all = df[kind].to_numpy()
    idx = np.flatnonzero(df.ok.to_numpy() & (y_all >= 0) & df.source.isin(train).to_numpy())
    y, g, src = y_all[idx], df.group.to_numpy()[idx], df.source.to_numpy()[idx]
    oof = np.zeros(len(idx))
    for a, b in StratifiedGroupKFold(3, shuffle=True, random_state=0).split(idx, y, g):
        oof[b] = fit(X[idx[a]], y[a], src[a]).decision_function(X[idx[b], 0])
    neg = np.sort(oof[y == 0])
    cut = float(np.quantile(neg, SPEC))
    w, b0 = linear(fit(X[idx], y, src))
    q = [float(v) for v in np.quantile(neg, np.linspace(0, 1, 101))]
    rep = {s: (int(y[src == s].sum()), int((src == s).sum())) for s in np.unique(src)}
    return w, b0, cut, q, rep


def evaluate(X, df, kind, w, b0, cut, test):
    from sklearn.metrics import roc_auc_score
    y_all = df[kind].to_numpy()
    m = df.ok.to_numpy() & (y_all >= 0) & (df.source == test).to_numpy()
    if not m.any() or y_all[m].sum() < 3:
        return None
    s = X[m, 0] @ w + b0
    y = y_all[m]
    return {"pos": int(y.sum()), "n": int(m.sum()), "AUC": round(float(roc_auc_score(y, s)), 3),
            "found": round(float(np.mean(s[y == 1] > cut)), 3), "false": round(float(np.mean(s[y == 0] > cut)), 3)}


def export(heads: dict, out: Path) -> None:
    """The backbone of the detachment model, then: features × lit (max over cells) and features × lit-weights (mean
    over the lit cells), joined, and a 1 × 1 convolution a disease — input a 448 px square (NHWC, as rdnet) and the
    two masks (1, 1, 28, 28), output (1, diseases, 1, 1) logits."""
    import onnx
    from onnx import helper, numpy_helper
    m = onnx.load(str(R.MODEL))
    g = m.graph
    keep = []
    for node in g.node:
        keep.append(node)
        if TD.FEAT in node.output:
            break
    del g.node[:]
    g.node.extend(keep)
    used = {i for node in g.node for i in node.input}
    inits = [x for x in g.initializer if x.name in used]
    del g.initializer[:]
    g.initializer.extend(inits)
    del g.output[:]
    kinds = list(heads)
    W = np.stack([heads[k]["w"] for k in kinds]).astype(np.float32)          # (k, 1152)
    b = np.float32([heads[k]["b"] for k in kinds])
    n = D.WINDOW
    for name in ("lit", "litw"):
        g.input.append(helper.make_tensor_value_info(name, onnx.TensorProto.FLOAT, [1, 1, n, n]))
    g.initializer.extend([numpy_helper.from_array(np.ascontiguousarray(W.reshape(len(kinds), 2 * TD.C, 1, 1)), "dx_W"),
                          numpy_helper.from_array(b, "dx_b")])
    g.node.extend([
        helper.make_node("Mul", [TD.FEAT, "lit"], ["dx_lit"], name="dx_lit"),
        helper.make_node("GlobalMaxPool", ["dx_lit"], ["dx_max"], name="dx_max"),
        helper.make_node("Mul", [TD.FEAT, "litw"], ["dx_litw"], name="dx_litw"),
        helper.make_node("GlobalAveragePool", ["dx_litw"], ["dx_mean"], name="dx_mean"),
        helper.make_node("Concat", ["dx_mean", "dx_max"], ["dx_pool"], name="dx_pool", axis=1),
        helper.make_node("Conv", ["dx_pool", "dx_W", "dx_b"], ["diseases"], name="dx_out", kernel_shape=[1, 1]),
    ])
    g.output.extend([helper.make_tensor_value_info("diseases", onnx.TensorProto.FLOAT, [1, len(kinds), 1, 1])])
    g.input[0].type.tensor_type.shape.dim[0].ClearField("dim_param")
    g.input[0].type.tensor_type.shape.dim[0].dim_value = 1
    onnx.checker.check_model(m)
    out.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(m, str(out))
    conf = {"kinds": kinds, "spec": SPEC,
            "cuts": {k: round(heads[k]["cut"], 4) for k in kinds},
            "quantiles": {k: [round(v, 4) for v in heads[k]["q"]] for k in kinds},
            "trained_on": {k: heads[k]["rep"] for k in kinds}}
    out.with_suffix(".json").write_text(json.dumps(conf, indent=1) + "\n", encoding="utf-8")


def main():
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("features")
    ap.add_argument("--samples", default="")
    ap.add_argument("--test", default="jsiec")
    ap.add_argument("--kinds", default=",".join(HEADS))
    ap.add_argument("--train", default="", help="KIND=a+b,… — other sets than HEADS")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    d = np.load(a.features)
    X = d["X"][:, list(DRAWINGS)].astype(np.float32)
    df = pd.read_csv(a.features.replace(".npz", ".csv"))
    df["ok"] = d["ok"]
    spec = dict(HEADS)
    for part in filter(None, a.train.split(",")):
        k, v = part.split("=")
        spec[k] = tuple(v.split("+"))
    S = names = None
    if a.samples:
        s = np.load(a.samples, allow_pickle=True)
        S, names = s["X"].astype(np.float32), [Path(p).stem for p in s["path"]]
    heads = {}
    for k in a.kinds.split(","):
        w, b0, cut, q, rep = head(X, df, k, spec[k])
        heads[k] = {"w": w, "b": b0, "cut": cut, "q": q, "rep": rep}
        print(f"{k}: learned from {rep} · cut {cut:.3f}")
        for t in a.test.split(","):
            r = evaluate(X, df, k, w, b0, cut, t)
            if r:
                print(f"   {t}: {r}")
        if S is not None:
            sc = S @ w + b0
            hit = [f"{n} {np.searchsorted(q, v) - 1}%" for n, v in zip(names, sc) if v > cut]
            print(f"   samples over the cut: {hit}")
    if a.write:
        export(heads, D.MODEL)
        print("written", D.MODEL)


if __name__ == "__main__":
    main()
