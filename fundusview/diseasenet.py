"""질환 의심 (0.13.91): whether a fundus photo as a whole looks like one of three diseases — 병적 근시 · 망막색소변성 ·
시신경유두부종 — learned from labelled photos of five public sets, not read off a colour rule.

Detail's 의심 부위 pane shows the places of lesions (``lesions``); this adds, above them, the diseases a photo is
suspected of: a line "질환 의심: 병적 근시". Only these three: they were the ones that held on photos of a camera and a
clinic the heads had not learned from (fundus-datasets ``train/RESULTS.md``: AUC 0.90 … 0.97 on each set left out).
Glaucoma, maculopathy, DR, vein occlusion and CSC did not, and are not said.

The model: the same backbone as the detachment finder (``rdnet``: MobileNetV2 to ``block_13_expand_relu``,
ImageNet, Apache 2.0 — unchanged) on the 448 px square round the photo's image circle (the whole circle, as the
photos learned from were drawn); its 576 numbers a cell, the mean and the max over the cells that show fundus
(1,152), and a logistic regression a disease (``tools/train_diseases.py``). A photo is "suspected" when its score is
over what 95 % of the learned photos without that disease (other diseases among them) score.

Run by OpenCV's ``cv2.dnn``: no other library. An aid, not a diagnosis — it misses, and about one photo in twenty
without the disease is suspected of it (more on a camera unlike those learned from).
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
    key: str
    name: str           # 한국어
    english: str


KINDS = (
    Kind("MYOPIA", "병적 근시", "Pathologic myopia"),
    Kind("RP", "망막색소변성", "Retinitis pigmentosa"),
    Kind("DISC_EDEMA", "시신경유두부종", "Optic disc edema"),
)
KIND = {k.key: k for k in KINDS}

SIDE = 448                  # the square the model reads (the whole image circle)
CELL = 16
WINDOW = SIDE // CELL       # 28 cells
LIT = 14.0                  # darker than this (mean of r g b): not fundus
MIN_LIT = 20                # fewer lit cells than this: the means over all cells (as the heads were fitted)
# a wider field than this, at the eye's centre (as ``lesions.args_for`` gives it: a 45° camera is 71°, a 60° one 94°),
# is not judged — an ultra-wide frame: none such was learned from
MAX_FIELD_DEG = 95.0
MODEL = Path(__file__).with_name("rd_model") / "diseases.onnx"

_lock = threading.Lock()
_net = None
_error = ""
_conf: dict | None = None


def config() -> dict:
    """``{"kinds", "cuts", "quantiles", …}`` written next to the model by tools/train_diseases.py."""
    global _conf
    if _conf is None:
        try:
            _conf = json.loads(MODEL.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _conf = {}
        _conf.setdefault("kinds", [k.key for k in KINDS])
        _conf.setdefault("cuts", {})
        _conf.setdefault("quantiles", {})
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
            # (read from memory: a path with Korean letters is not opened by OpenCV on Windows)
            _net = cv2.dnn.readNetFromONNX(np.frombuffer(MODEL.read_bytes(), np.uint8))
        except Exception as e:  # noqa: BLE001 — whatever it is, nothing is said
            _error = f"{type(e).__name__}: {e}"
    return _net


def square(rgb: np.ndarray, circle) -> np.ndarray:
    """The square round the image circle, ``SIDE`` px (black where the photo has nothing)."""
    from . import rdnet
    return rdnet.canvas(rgb, circle, rdnet.FIELD_DEG / 2.0)[0]


def lit_cells(img: np.ndarray) -> np.ndarray:
    from . import rdnet
    return rdnet.lit_cells(img)


def logits(img: np.ndarray) -> np.ndarray:
    """The heads' logits (one a kind of ``config()["kinds"]``) of a ``SIDE`` px square."""
    net = _load()
    if net is None:
        raise RuntimeError(_error)
    assert img.shape[:2] == (SIDE, SIDE)
    lit = lit_cells(img).astype(np.float32)
    if lit.sum() <= MIN_LIT:
        lit = np.ones_like(lit)
    litw = lit * (lit.size / lit.sum())                 # the mean over the lit cells as a mean over all
    x = (img.astype(np.float32) / 127.5 - 1.0)[None]
    with _lock:
        net.setInput(np.ascontiguousarray(x), "keras_tensor")
        net.setInput(np.ascontiguousarray(lit[None, None]), "lit")
        net.setInput(np.ascontiguousarray(litw[None, None]), "litw")
        out = net.forward()
    return np.asarray(out, np.float32).ravel()


@dataclass(frozen=True)
class Suspect:
    """A disease a photo is suspected of: its key, its score (logit) and the share of the learned photos without it
    that score lower (0 … 1)."""
    kind: str
    score: float
    beats: float

    @property
    def name(self) -> str:
        return KIND[self.kind].name if self.kind in KIND else self.kind

    def to_json(self) -> dict:
        return {"kind": self.kind, "name": self.name, "score": round(self.score, 3), "beats": round(self.beats, 3)}


def beats(kind: str, score: float) -> float:
    """The share (0 … 1) of the learned photos without ``kind`` that score under ``score``."""
    q = config()["quantiles"].get(kind)
    if not q:
        return float("nan")
    return float(np.interp(score, q, np.linspace(0.0, 1.0, len(q))))


def too_wide(tmax_deg: float) -> str:
    """Why a photo of half angle ``tmax_deg`` (at the eye's centre) is not judged — "" when it is."""
    if 2.0 * float(tmax_deg) <= MAX_FIELD_DEG:
        return ""
    return "광각 사진은 질환 의심을 판정하지 않습니다 — 화각 약 60° 이하의 사진만 학습했습니다"


def scores(rgb: np.ndarray, circle) -> dict[str, float]:
    """Every head's score of a photo (``circle``: its image circle ``(cx, cy, r)``, photo pixels)."""
    keys = list(config()["kinds"])
    return dict(zip(keys, (float(v) for v in logits(square(rgb, circle)))))


def find(rgb: np.ndarray, circle, tmax_deg: float) -> list[Suspect]:
    """The diseases a photo is suspected of, the most certain first — none where the model cannot be run
    (:func:`problem`) or the field is too wide (:func:`too_wide`)."""
    if rgb is None or _load() is None or too_wide(tmax_deg):
        return []
    cuts = config()["cuts"]
    out = []
    for k, s in scores(rgb, circle).items():
        if k in cuts and s > float(cuts[k]):
            out.append(Suspect(k, s, beats(k, s)))
    out.sort(key=lambda v: (-(v.beats if not math.isnan(v.beats) else 0.0), -v.score))
    return out


def line(found: list[Suspect]) -> str:
    """"질환 의심: 병적 근시 · 시신경유두부종" — or "" when none."""
    return ("질환 의심: " + " · ".join(s.name for s in found)) if found else ""
