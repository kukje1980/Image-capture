"""망막 높낮이 (relief.py): the shape of the retina under a photo — raised vessels, the disc's cup, the
foveal pit — and the fine mesh the 3D eye builds from it."""
import math

import cv2
import numpy as np
import pytest

from fundusview import demo, imaging, placement, relief
from fundusview import projection as proj


@pytest.fixture(scope="module")
def photo():
    rgb = demo.synth_fundus(eye="OD", fov_deg=45.0, size=(700, 700), fov_type="external", projection="perspective")
    circle = imaging.detect_circle(rgb)
    tmax = math.degrees(proj.theta_max(45.0, "external"))
    disc = imaging.detect_disc(rgb, circle, disc_frac=min(0.25, 3.8 / tmax))
    cam = placement.Camera(*circle, 45.0, "external", "perspective")
    fovea = imaging.detect_fovea(rgb, cam, disc[:2], "OD")
    return rgb, circle, tmax, disc[:2], fovea[:2], cam


def test_vessels_stand_up_the_cup_and_pit_go_down(photo):
    rgb, circle, tmax, disc, fovea, _ = photo
    v, step = relief.vessels(rgb, circle, tmax)
    assert v.shape == (math.ceil(rgb.shape[0] / step), math.ceil(rgb.shape[1] / step))
    assert 0.0 <= v.min() and v.max() <= 1.0
    # vessels are thin dark lines: the strong part is a small share of the field, darker than the rest
    g = rgb[::int(step), ::int(step), 1].astype(float)
    strong = v > 0.5
    assert 0.01 < strong.mean() < 0.2 and g[strong].mean() < g[~strong].mean()
    H = relief.height_map(v, step, circle, tmax, disc, fovea)
    at = lambda p: H[int(p[1] / step), int(p[0] / step)]      # noqa: E731
    assert at(disc) < -0.5                                      # the cup's floor
    assert at(fovea) < -0.3                                     # the pit
    assert H.max() > 0.3 and -1.0 <= H.min() and H.max() <= 1.0
    cx, cy, r = circle                                          # flat at the edge of the image circle
    assert abs(H[int(cy / step), min(H.shape[1] - 1, int((cx + 0.99 * r) / step))]) < 0.05
    no_marks = relief.height_map(v, step, circle, tmax)
    assert at(disc) < no_marks[int(disc[1] / step), int(disc[0] / step)] - 0.5


def test_what_the_light_reads_of_the_heights():
    """relief.shading: the slopes to the photo's right and top and the hollows, the same for a photo of any size."""
    assert (relief.shading(np.zeros((40, 50), np.float32), 10.0) == (128, 128, 128, 255)).all()       # flat: level
    y, x = np.mgrid[0:121, 0:121].astype(np.float32)
    r = np.hypot(x - 60, y - 60)
    pit = relief.shading(-np.exp(-(r / 12) ** 2), 10.0)
    assert pit.dtype == np.uint8 and pit.shape == (121, 121, 4)
    assert pit[60, 60, 2] < 100 and abs(int(pit[60, 60, 0]) - 128) <= 1                          # a hollow, level at its floor
    assert pit[60, 70, 0] > 150 and pit[60, 50, 0] < 106                     # rising to the right of it, falling on the left
    assert pit[50, 60, 1] > 150 and pit[70, 60, 1] < 106                     # … and up the photo above it
    y, x = np.mgrid[0:241, 0:241].astype(np.float32)
    big = relief.shading(-np.exp(-(np.hypot(x - 120, y - 120) / 24) ** 2), 20.0)
    assert np.abs(big[::2, ::2].astype(int) - pit).max() <= 4                # twice the pixels: the same light


def test_grain_and_the_frame_are_no_relief(photo):
    """0.13.93: a noisy photo is as smooth between its vessels as a clean one, and one cut off by its frame
    ends flat, without a ridge along the cut."""
    rgb, circle, tmax, disc, fovea, _ = photo
    clean, step = relief.vessels(rgb, circle, tmax)
    noise = np.random.default_rng(3).normal(0.0, 5.0, rgb.shape[:2] + (1,))
    lit = rgb.max(axis=2, keepdims=True) > 20
    noisy, _ = relief.vessels(np.clip(rgb + noise * lit, 0, 255).astype(np.uint8), circle, tmax)
    strong = clean > 0.5
    far = cv2.dilate((clean > 0.02).astype(np.uint8), np.ones((9, 9), np.uint8)) == 0
    assert far.mean() > 0.3 and (noisy[far] > 0.1).mean() < 0.01
    assert noisy[strong].mean() > 0.4                                        # its vessels still stand up
    cut = rgb.copy()
    top = int(circle[1] - 0.6 * circle[2])
    cut[:top] = 0
    v, _ = relief.vessels(cut, circle, tmax)
    row = int(top / step)
    assert v[:row].max() < 0.01 and v[row:row + 3].mean() < 0.05


def test_the_disc_has_its_own_shape(photo):
    """relief.disc_shape: the cup as wide as the photo shows it — and none read off a disc shown too small."""
    rgb, circle, tmax, disc, fovea, _ = photo
    sh = relief.disc_shape(rgb, circle, tmax, disc)
    S, (x, y, side) = sh
    assert S.shape[0] == S.shape[1] and x < disc[0] < x + side and y < disc[1] < y + side
    v, step = relief.vessels(rgb, circle, tmax)
    H = relief.height_map(v, step, circle, tmax, disc, fovea, sh)
    far = relief.height_map(v, step, circle, tmax, None, fovea)
    yy, xx = np.mgrid[0:H.shape[0], 0:H.shape[1]] * step
    out = (xx < x - step) | (xx > x + side + step) | (yy < y - step) | (yy > y + side + step)
    assert np.allclose(H[out], far[out]) and (far - H)[~out].max() > 0.5        # the disc's place only, sunk
    assert relief.disc_shape(rgb, circle, tmax, None) is None
    small = rgb[::6, ::6].copy()
    assert relief.disc_shape(small, tuple(c / 6 for c in circle), tmax, (disc[0] / 6, disc[1] / 6)) is None


def test_sheet_follows_the_photo_on_the_eye(photo):
    rgb, circle, tmax, disc, fovea, cam = photo
    v, step = relief.vessels(rgb, circle, tmax)
    H = relief.height_map(v, step, circle, tmax, disc, fovea)
    pl = placement.place(cam, fovea=fovea, disc=disc, laterality="OD")
    R, A = 0.9, 0.05
    pos, nrm, idx = relief.sheet_mesh(H, step, circle, cam, pl.matrix, A, R, n=96)
    rad = np.linalg.norm(pos, axis=1)
    assert rad.min() >= R - A - 1e-4 and rad.max() <= R + A + 1e-4
    assert rad.min() < R - 0.2 * A and rad.max() > R + 0.5 * A          # raised and sunk
    d = pos / rad[:, None]
    assert (np.sum(nrm * -d, axis=1) > 0.0).all()                       # normals into the eye
    assert idx.dtype == np.uint32 and len(idx) % 3 == 0 and idx.max() < len(pos)
    # the fovea's direction on the sheet: the posterior pole (the photo was placed by its fovea)
    pole = np.array(placement.POLE)
    nearest = d[np.argmax(d @ pole)]
    assert placement.angle_between(nearest, pole) < 2.0


def test_a_sheet_without_relief_lies_on_the_sphere(photo):
    """No heights (망막 입체 off, 박리 3D on): the sheet is the retina itself, whatever was kept from before."""
    rgb, circle, tmax, disc, fovea, cam = photo
    pl = placement.place(cam, fovea=fovea, disc=disc, laterality="OD")
    v, step = relief.vessels(rgb, circle, tmax)
    H = relief.height_map(v, step, circle, tmax, disc, fovea)
    first = relief.sheet_mesh(H, step, circle, cam, pl.matrix, 0.05, 0.9, n=64)
    flat = relief.sheet_mesh(None, 1.0, circle, cam, pl.matrix, 0.05, 0.9, n=64)
    assert np.allclose(np.linalg.norm(flat[0], axis=1), 0.9, atol=1e-5) and (flat[2] == first[2]).all()
    again = relief.sheet_mesh(H, step, circle, cam, pl.matrix, 0.05, 0.9, n=64)
    assert (again[0] == first[0]).all() and (again[1] == first[1]).all()
