"""The pictures on the image-processing buttons (VK-2 style): a small sample fundus photo with the
effect of the button applied — 선명 · 감마 · 향상 · 대비 · 밝기 · R / G / B 필터 · 네거티브 · Red-free ·
자동대비 · 모의 AF · 원본. Qt-free, so the viewer's toolbar (``ui/toolbars.fundus_icon``, which puts
it in its rounded tile) and the web page (``share.py``: ``/icon/fundus/<name>.png``) show the same.

The photo is a synthetic one (``demo.synth_fundus``): no patient's photo is ever on a button.
"""
from __future__ import annotations

import io
from functools import lru_cache

import cv2
import numpy as np

from . import imaging

# what a button can show (the effect's name, as ``toolbars.PROCESSING`` says "fundus:<name>")
NAMES = ("sharpen", "gamma", "enhance", "contrast", "bright", "red", "green", "blue", "redfree", "negative",
         "auto", "af", "original")
SIDE = 72                  # the sample photo, this many pixels across


@lru_cache(maxsize=1)
def sample() -> np.ndarray:
    from .demo import synth_fundus
    return synth_fundus(size=(SIDE, SIDE), circle=(SIDE // 2, SIDE // 2, SIDE // 2 - 2), projection="equidistant",
                        seed=3)


def effect(name: str) -> np.ndarray:
    """The sample photo with effect ``name`` (anything else, 원본 among them: the photo as it is)."""
    rgb = sample()
    if name == "sharpen":
        return imaging.apply_op(imaging.apply_op(rgb, "sharpen_strong"), "sharpen_strong")
    if name == "enhance":
        return imaging.apply_op(rgb, "enhance")
    if name == "gamma":
        return imaging.adjust(rgb, gamma=2.2)
    if name == "contrast":
        return imaging.adjust(rgb, contrast=1.9)
    if name == "bright":
        return imaging.adjust(rgb, brightness=0.3)
    if name in ("red", "green", "blue", "redfree"):
        out = imaging.adjust(rgb, channel=name, auto=True)
        if name in ("red", "blue"):   # VK-2 shows the filter in its colour
            tint = np.array([1.0, 0.25, 0.2] if name == "red" else [0.25, 0.45, 1.0])
            out = (out * tint).clip(0, 255).astype(np.uint8)
        return out
    if name == "negative":
        return imaging.adjust(rgb, invert=True)
    if name == "auto":
        return imaging.adjust(rgb, auto=True)
    if name == "af":                  # 모의 AF: of the sample at twice its size (~0.05 s, once at start)
        from . import pseudo_af
        big = cv2.resize(rgb, (2 * rgb.shape[1], 2 * rgb.shape[0]), interpolation=cv2.INTER_CUBIC)
        return imaging.shrink(pseudo_af.pseudo_af(big, grain=0.0), 0.5, like=rgb)
    return rgb


@lru_cache(maxsize=None)
def png(name: str) -> bytes:
    """``effect(name)`` as a PNG file (the web page's button) — ``KeyError`` for a name not in ``NAMES``."""
    if name not in NAMES:
        raise KeyError(name)
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(effect(name))).save(buf, "PNG")
    return buf.getvalue()
