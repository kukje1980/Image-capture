"""초광각 vs 일반 카메라 (진료실 설명 모드의 장면): how much of a wide-field photo an ordinary 45° fundus camera
takes in one shot — the outline of that field on the photo, and the photo with everything outside it darkened.

The ordinary camera's 45° is the angle at the pupil (external); on the retina, seen from the eye's centre, that
is about 67° (``projection.internal_from_external``). The field is put where an ordinary photo of the posterior
pole is aimed: between the fovea and the optic disc when both are known, else on the one that is, else at the
photo's middle. The outline is drawn through the photo's own projection (``placement.Camera``), so it is the
same retina a 45° camera would show, not a circle of a fixed size.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from . import projection as proj

NORMAL_FOV = 45.0                  # an ordinary fundus camera (external, at the pupil)
WORTH = 1.6                        # the photo's field must be this many times wider to be worth comparing
YELLOW = (255, 214, 10)


def internal_fov(cam) -> float:
    """The photo's field as the angle at the eye's centre (degrees)."""
    if cam.fov_type == "internal":
        return float(cam.fov_deg)
    return proj.internal_from_external(cam.fov_deg, cam.viewpoint)


def normal_internal(cam) -> float:
    return proj.internal_from_external(NORMAL_FOV, cam.viewpoint)


def worth_showing(cam) -> bool:
    """A wide-field photo: an ordinary camera's field is clearly smaller than what it holds."""
    return cam is not None and internal_fov(cam) >= WORTH * normal_internal(cam)


def _unit(v):
    v = np.asarray(v, np.float64)
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else None


def aim(cam, disc=None, fovea=None) -> np.ndarray | None:
    """Where an ordinary photo of the posterior pole is aimed (a direction in the photo's frame)."""
    dirs = [cam.direction(*p) for p in (fovea, disc) if p is not None]
    dirs = [d for d in dirs if d is not None]
    if not dirs:
        d = cam.direction(cam.cx, cam.cy)
        return None if d is None else _unit(d)
    return _unit(np.sum(dirs, axis=0))


def outline(cam, centre: np.ndarray, fov_external: float = NORMAL_FOV, n: int = 180) -> np.ndarray | None:
    """The edge of a ``fov_external`` field aimed at ``centre``, as pixels of the photo (n × 2), or None."""
    c = _unit(centre)
    if c is None:
        return None
    half = math.radians(proj.internal_from_external(fov_external, cam.viewpoint) / 2.0)
    a = np.array([1.0, 0.0, 0.0]) if abs(c[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = _unit(np.cross(c, a))
    v = np.cross(c, u)
    pts = []
    for k in range(n):
        phi = 2.0 * math.pi * k / n
        q = math.cos(half) * c + math.sin(half) * (math.cos(phi) * u + math.sin(phi) * v)
        p = cam.pixel(q)
        if p is not None:
            pts.append(p)
    return np.array(pts, np.float64) if len(pts) >= n * 0.8 else None


def picture(rgb: np.ndarray, pts: np.ndarray, dim: float = 0.28) -> np.ndarray:
    """``rgb`` darkened outside the outline ``pts``, with the outline in yellow."""
    h, w = rgb.shape[:2]
    poly = np.round(pts).astype(np.int32).reshape(-1, 1, 2)
    mask = np.zeros((h, w), np.uint8)
    cv2.fillPoly(mask, [poly], 255)
    out = rgb.astype(np.float32)
    out[mask == 0] *= dim
    out = np.clip(out, 0, 255).astype(np.uint8)
    cv2.polylines(out, [poly], True, YELLOW, max(2, int(round(w / 300))), cv2.LINE_AA)
    return out


def share(pts: np.ndarray, circle) -> float:
    """How much of the photo's circle the outline covers (0…1, by area on the photo)."""
    if pts is None or circle is None:
        return 0.0
    x = pts[:, 0]
    y = pts[:, 1]
    area = 0.5 * abs(float(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))))
    return min(1.0, area / (math.pi * float(circle[2]) ** 2))


def sentence(cam) -> str:
    return (f"일반 안저사진은 노란 원 안(약 {NORMAL_FOV:.0f}°)만 보입니다. 이 장비는 한 번에 망막의 약 "
            f"{internal_fov(cam):.0f}°를 담아, 주변부의 병변까지 한 장에서 확인할 수 있습니다.")
