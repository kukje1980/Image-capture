"""The 3D eye renders every mode with real OpenGL (CI: Mesa llvmpipe under Xvfb).

Skipped where no OpenGL context can be created (QT_QPA_PLATFORM=offscreen has
none); FUNDUSVIEW_REQUIRE_GL=1 turns that skip into a failure. A shader that
does not compile always fails.
"""
import math
import os
import time

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("OpenGL")


def _settle(app, seconds: float = 0.3) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


@pytest.fixture(scope="module")
def eye():
    from PySide6.QtWidgets import QApplication

    from fundusview import demo, imaging
    from fundusview.ui.eye3d import EyeView

    app = QApplication.instance() or QApplication([])
    v = EyeView()
    errors: list[str] = []
    v.glError.connect(errors.append)
    v.resize(400, 300)
    v.show()
    _settle(app)
    if errors:
        pytest.fail(errors[0])
    if not (v.isValid() and v._ok):
        if os.getenv("FUNDUSVIEW_REQUIRE_GL") == "1":
            pytest.fail("no OpenGL context")
        pytest.skip("no OpenGL context on this platform")
    rgb = demo.synth_fundus(eye="OD", size=(512, 540))
    circle = imaging.detect_circle(rgb)
    v.set_image(rgb, imaging.fundus_alpha(rgb, circle), circle)
    v.set_mapping(fov_deg=135, fov_type="internal", projection="equidistant")
    v.set_disc("OD", None, circle)
    yield v, app, errors
    v.close()


PLAIN = dict(half=0.0, xray=0.0, scan=None, scan_dim=1.0, scan_beam=1.0, fov_sweep=0.0, fov_alpha=0.0,
             fov_ring=0.0, black=False, show_nerve=True, relief=0.0, simple=0.0, dark=0.0, glass=0.0,
             focus=0.0, focus_alpha=0.0, macula_mark=0.0)


def _render(eye, detail="detailed", **state):
    v, app, errors = eye
    v.set_detail(detail)
    v.reset_view()
    v.mode, v.cut, v.show_muscles = "outside", 1.0, False
    for k, val in {**PLAIN, **state}.items():
        if k == "pose":
            v.set_pose(**val)
        else:
            setattr(v, k, val)
    v.update()
    _settle(app, 0.2)
    assert not errors, errors
    img = v.grabFramebuffer()
    v._last_img = img
    return lambda fx, fy: img.pixelColor(int(fx * (img.width() - 1)), int(fy * (img.height() - 1))).getRgb()[:3]


def _screen(v, p) -> tuple[int, int]:
    """The pixel of the last frame object point ``p`` is drawn at."""
    import numpy as np

    img = v._last_img
    w, h = img.width(), img.height()
    q = v._camera(w / h)[0] @ np.array([p[0], p[1], p[2], 1.0], np.float32)
    return int(round((q[0] / q[3] + 1) / 2 * (w - 1))), int(round((1 - q[1] / q[3]) / 2 * (h - 1)))


def _at(v, p, r: int = 0):
    """Mean colour of the last frame around the screen position of object point ``p``."""
    import numpy as np

    img = v._last_img
    x, y = _screen(v, p)
    cs = [img.pixelColor(x + dx, y + dy).getRgb()[:3]
          for dx in range(-r, r + 1) for dy in range(-r, r + 1)]
    return tuple(sum(c[i] for c in cs) / len(cs) for i in range(3))


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_closed_eye_front(eye, detail):
    px = _render(eye, detail, yaw=0.0, pitch=0.0, dist=3.3)
    # the pupil is not black: the retina behind it is seen through it — the photo's macula (fundus orange)
    samples = [px(0.5 + dx, 0.5 + dy) for dx in (-0.03, 0.03) for dy in (-0.03, 0.03)]
    r, g, b = (sum(c[i] for c in samples) / len(samples) for i in range(3))
    assert r > g > b and r > 90
    r, g, b = px(0.5 + 0.11, 0.5)                      # iris stroma, nasal of the pupil
    assert r > b + 15 and r > g
    assert min(px(0.5, 0.17)) > 150                    # sclera above the cornea, lit
    assert sum(px(0.02, 0.02)) < 150                   # dark studio background


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_cut_open_eye_shows_the_retina(eye, detail):
    px = _render(eye, detail, cut=0.25, yaw=38.0, pitch=18.0, dist=3.3)
    samples = [px(0.5 + dx, 0.5 + dy) for dx in (-0.05, 0.0, 0.05) for dy in (-0.05, 0.0, 0.05)]
    r, g, b = (sum(c[i] for c in samples) / len(samples) for i in range(3))
    assert r > g > b and r > 80                        # fundus orange inside the eye cup


def test_opened_15_percent_deep_no_lens_iris_or_cornea_hides_the_retina(eye):
    """깊이 막대 at 15 % or more: the lens (and its zonules), the iris and the cornea are left out, so the
    opened eye shows its inside unhidden; less deep they are there as ever."""
    from fundusview.ui.eye3d import FRONT_CLEAR_CUT

    v = eye[0]
    front = dict(yaw=0.0, pitch=0.0, dist=3.3)
    near_pole = (0.18, 0.12, -0.95)                           # on the photo, seen through the pupil

    def seen(cut):
        _render(eye, "detailed", cut=cut, pose=front, show_nerve=False)
        return _at(v, near_pole, 2)

    shallow, deep, deepest = seen(FRONT_CLEAR_CUT + 0.03), seen(FRONT_CLEAR_CUT - 0.03), seen(-0.2)
    assert max(abs(a - c) for a, c in zip(deep, deepest)) <= 6     # nothing in front of the photo now …
    assert max(abs(a - c) for a, c in zip(shallow, deep)) > 12     # … where the iris and the lens were
    assert FRONT_CLEAR_CUT == pytest.approx(1.0 - 1.3 * 0.15)  # (15 % on the 깊이 막대: 100 − 0.15 × 130)


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_the_retina_beyond_the_photo_is_white_not_made_up(eye, detail):
    """사진 밖: with a photo (135° here) the retina it does not show is plain white, solid — no orange
    fundus pattern made up there, nothing laid over the photo (it keeps its colours); without a photo
    the eye model's own orange fundus as ever."""
    import math

    v = eye[0]

    def on_wall(theta, az):
        t, a = math.radians(theta), math.radians(az)
        return (math.sin(t) * math.cos(a) * 0.97, math.sin(t) * math.sin(a) * 0.97, -math.cos(t) * 0.97)

    _render(eye, detail, cut=0.25, yaw=38.0, pitch=18.0, dist=3.3)
    r, g, b = _at(v, on_wall(0, 0), 1)                 # the posterior pole: the photo, as it is
    assert r > g + 40 > b + 40
    for theta in (85, 100):                            # beyond the photo's 67.5°: white (shaded), not orange
        r, g, b = _at(v, on_wall(theta, 180), 1)
        assert min(r, g, b) > 120 and max(r, g, b) - min(r, g, b) < 20
    try:
        v.set_image(None)
        _render(eye, detail, cut=0.25, yaw=38.0, pitch=18.0, dist=3.3)
        r, g, b = _at(v, on_wall(85, 180), 1)          # no photo: the model's orange fundus
        assert r > g + 20 and r > 60
    finally:                                           # (the module's photo back)
        from fundusview import demo, imaging

        rgb = demo.synth_fundus(eye="OD", size=(512, 540))
        circle = imaging.detect_circle(rgb)
        v.set_image(rgb, imaging.fundus_alpha(rgb, circle), circle)


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_inside_view_looks_at_the_posterior_pole(eye, detail):
    px = _render(eye, detail, mode="inside", in_yaw=0.0, in_pitch=0.0, in_fov=85.0)
    r, g, b = px(0.5, 0.5)
    assert r > g > b


@pytest.mark.parametrize("detail", ["simple", "detailed"])
@pytest.mark.parametrize("cut", [-0.3, 0.5, 0.7, 0.81, 0.86, 0.95])
def test_every_section_renders(eye, cut, detail):
    px = _render(eye, detail, cut=cut, yaw=30.0, pitch=20.0, dist=3.0)
    assert len({px(x / 10, 0.5) for x in range(1, 10)}) > 3


def test_left_eye_and_muscles(eye):
    v = eye[0]
    v.set_disc("OS", None, None)
    px = _render(eye, show_muscles=True, yaw=150.0, pitch=25.0, dist=3.6)
    assert len({px(x / 10, y / 10) for x in range(2, 9) for y in range(2, 9)}) > 10
    v.set_disc("OD", None, None)


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_zoomed_onto_the_retina(eye, detail):
    from PySide6.QtCore import QPointF
    v, app, _ = eye
    v.set_detail(detail)
    v.reset_view()
    v.mode, v.cut = "outside", 0.25
    pos = QPointF(v.width() * 0.6, v.height() * 0.45)
    for _ in range(14):
        v.zoom_at(1.0, pos)
    assert v.magnification > 5
    v.update()
    _settle(app, 0.2)
    img = v.grabFramebuffer()
    r, g, b = img.pixelColor(int(0.6 * (img.width() - 1)), int(0.45 * (img.height() - 1))).getRgb()[:3]
    assert r > g > b and r > 60                        # close up, the fundus fills the view


# -- 세로 단면 · 망막 투시 · 슬릿 스캔 -------------------------------------------------------
@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_section_view(eye, detail):
    """The eye cut in half and seen from the side: wall section, far retina, black background."""
    import numpy as np

    from fundusview.ui import eye_model as em
    v = eye[0]
    _render(eye, detail, half=1.0, black=True, pose=v.section_pose())
    k = v.half_plane()[0]
    m = v.meridian()
    # in the section plane, top of the wall: the sclera is a thin white line there (0.10.9: a third of
    # what it was, about a pixel at this size) — the brightest pixel around its place …
    # … so it is looked at from close by, where it is a few pixels wide on any graphics card
    _render(eye, detail, half=1.0, black=True, pose={**v.section_pose(), "dist": 1.0, "target": tuple(m * 0.97)})
    img, c = v._last_img, _screen(v, m * (1.0 - em.SCLERA_T / 2))
    sclera = max((img.pixelColor(c[0] + dx, c[1] + dy).getRgb()[:3] for dx in (-1, 0, 1) for dy in (-1, 0, 1)), key=min)
    _render(eye, detail, half=1.0, black=True, pose=v.section_pose())
    assert min(sclera) > 150                                          # white sclera, as in a real eye
    choroid = _at(v, m * (1.0 - em.SCLERA_T - em.CHOROID_T / 2))      # under it: the dark red choroid
    assert choroid[0] > choroid[2] + 20 and sum(choroid) < sum(sclera) * 0.6
    retina = _at(v, em.R_RET * np.array([k[0] * 0.75, 0.3, -0.59]), 2)    # the far wall, in the photo
    assert retina[0] > retina[1] > retina[2] and retina[0] > 60
    lens = _at(v, (0.0, 0.0, em.LENS_EQ_Z), 1)                          # lens in section: translucent,
    assert 25 < sum(lens) / 3 < 200 and lens[0] >= lens[2]               # the yellowish nucleus
    assert sum(v._last_img.pixelColor(2, 2).getRgb()[:3]) < 10         # plain black background


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_slit_scan_and_field_of_view(eye, detail):
    import numpy as np

    from fundusview.ui import eye_model as em
    v = eye[0]
    _render(eye, detail, half=1.0, black=True, scan=0.5, fov_sweep=0.6, fov_alpha=1.0, pose=v.section_pose())
    k = v.half_plane()[0]
    m = v.meridian()
    up = _at(v, em.R_RET * np.array([k[0] * 0.75, 0.45, -0.48]), 2)     # superior: already scanned
    down = _at(v, em.R_RET * np.array([k[0] * 0.75, -0.45, -0.48]), 2)  # inferior: not yet
    assert sum(down) < 0.6 * sum(up)
    t0, t1 = v.field_on_meridian()
    th = 0.5 * (t0 + t1) + 0.6 * 0.5 * (t1 - t0)                        # where the ray is, 0.6 of the way open
    at_ray = 0.5 * em.R_RET * (math.sin(th) * m - math.cos(th) * np.array([0, 0, 1.0]))
    ray = _at(v, at_ray)
    assert ray[2] > ray[0] + 60                                         # cyan field-of-view ray, opening
    # (0.13.78) opened all the way, the number there: the rays are gone (and no arc between them)
    _render(eye, detail, half=1.0, black=True, scan=0.5, fov_sweep=1.0, fov_alpha=1.0, pose=v.section_pose())
    for t in (th, t1, 0.5 * (t0 + t1) + 0.6 * (t1 - t0) / 2):
        gone = _at(v, 0.5 * em.R_RET * (math.sin(t) * m - math.cos(t) * np.array([0, 0, 1.0])))
        assert not gone[2] > gone[0] + 60, (t, gone)
    arc = _at(v, 0.2 * (math.sin(0.5 * (t0 + t1)) * m - math.cos(0.5 * (t0 + t1)) * np.array([0, 0, 1.0])))
    assert not arc[2] > arc[0] + 60, arc
    _render(eye, detail, half=1.0, black=True, scan=0.2, fov_alpha=0.0, pose=v.section_pose())
    th, side = v.scan_theta(0.2)
    hit = em.R_RET * (math.sin(th) * side * m - math.cos(th) * np.array([0, 0, 1.0]))
    beam = _at(v, 0.5 * (hit + np.array([0.0, 0.0, em.IRIS_Z])))       # half way along the beam
    assert beam[0] > beam[2] + 80                                       # orange slit light
    # the overlay leaves the GL state clean for the next plain frame
    px = _render(eye, detail, yaw=0.0, pitch=0.0, dist=3.3)
    r, g, b = px(0.5 + 0.11, 0.5)
    assert r > b + 15 and r > g
    assert min(px(0.5, 0.17)) > 150


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_macula_light_and_marks(eye, detail):
    """황반 설명: on the section, parallel light through the pupil and the lens meets at the fovea (warm
    light between the lens and the fovea, a bright spot on it); on the opened eye, the macula, the fovea
    and the disc are marked on the retina; the overlay leaves the GL state clean."""
    import numpy as np

    from fundusview.ui import eye_model as em
    v = eye[0]
    f = v.fovea_dir()
    mid = 0.5 * (em.R_RET * f + np.array([0.0, 0.0, em.LENS_BACK_Z]))      # half way from the lens to the fovea
    _render(eye, detail, half=1.0, black=True, focus=1.0, focus_alpha=1.0, pose=v.section_pose())
    light, spot = _at(v, mid, 1), _at(v, em.R_RET * f, 1)
    _render(eye, detail, half=1.0, black=True, focus=1.0, focus_alpha=0.0, pose=v.section_pose())
    plain, plain_spot = _at(v, mid, 1), _at(v, em.R_RET * f, 1)
    # warm light where there was none (the section's vitreous is pale: the light is told by its colour)
    assert light[0] > light[2] + 60 and (light[0] - light[2]) > (plain[0] - plain[2]) + 60
    assert sum(spot) > sum(plain_spot) + 120 and min(spot) > 150           # a bright spot at the fovea
    _render(eye, detail, half=1.0, black=True, focus=0.3, focus_alpha=1.0, pose=v.section_pose())
    early = _at(v, mid, 1)
    assert early[0] - early[2] < light[0] - light[2] - 60                  # not there yet: the light comes in

    end = dict(half=0.62, xray=1.0, black=True, pose=v.showcase_pose())
    _render(eye, detail, macula_mark=1.0, **end)
    marked = _at(v, em.R_RET * 0.996 * f, 1)
    _render(eye, detail, macula_mark=0.0, **end)
    unmarked = _at(v, em.R_RET * 0.996 * f, 1)
    assert sum(marked) > sum(unmarked) + 120                               # the fovea glows on the retina
    # the overlay leaves the GL state clean for the next plain frame
    px = _render(eye, detail, yaw=0.0, pitch=0.0, dist=3.3)
    r, g, b = px(0.5 + 0.11, 0.5)
    assert r > b + 15 and r > g
    assert min(px(0.5, 0.17)) > 150


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_xray_shows_the_retina_on_the_globe(eye, detail):
    # from behind, below-right of the key light's highlight and away from the nerve
    back = dict(yaw=180.0, pitch=0.0, dist=3.3)
    assert min(_render(eye, detail, pose=back, show_nerve=False)(0.6, 0.62)) > 150   # the sclera
    r, g, b = _render(eye, detail, xray=1.0, pose=back, show_nerve=False)(0.6, 0.62)  # 망막 투시: the fundus
    assert r > g > b and b < 120


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_the_white_beside_the_photo_is_a_veil_with_the_glass_sclera(eye, detail):
    """사진 밖 + 공막 투명도: in the opened eye the white of the far wall beside the photo lets the dark
    backdrop through (the more, the higher 공막 투명도); the photo itself stays as solid as ever."""
    v = eye[0]

    def on_wall(theta, az):
        t, a = math.radians(theta), math.radians(az)
        return (math.sin(t) * math.cos(a) * 0.97, math.sin(t) * math.sin(a) * 0.97, -math.cos(t) * 0.97)

    seen = {}
    for glass in (0.0, 0.8, 1.0):
        _render(eye, detail, cut=0.25, yaw=38.0, pitch=18.0, dist=3.3, glass=glass)
        seen[glass] = (_at(v, on_wall(0, 0), 1), _at(v, on_wall(90, 180), 1))
    solid, some, full = (seen[g][1] for g in (0.0, 0.8, 1.0))
    assert min(solid) > 120                                            # 0: the solid white of before
    assert sum(solid) > sum(some) + 90 and sum(some) > sum(full) + 20  # … thinner and thinner
    assert max(some) - min(some) < 30                                  # still a neutral white veil
    for glass in (0.8, 1.0):                                           # the photo: untouched
        assert max(abs(a - c) for a, c in zip(seen[0.0][0], seen[glass][0])) <= 6


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_glass_sclera_keeps_the_photographed_retina_solid(eye, detail):
    """공막 투명도: the shell turns to glass; where there is a photo the retina stays solid and in
    full colour, beside it the inside of the eye shows through (frosted at 60 %, clear at 100 %)."""
    import numpy as np

    back, side = dict(yaw=180.0, pitch=0.0, dist=3.3), dict(yaw=90.0, pitch=0.0, dist=3.3)
    assert min(_render(eye, detail, pose=back, show_nerve=False)(0.6, 0.62)) > 150      # 0 %: the white sclera
    some = _render(eye, detail, pose=back, show_nerve=False, glass=0.6)(0.6, 0.62)
    full = _render(eye, detail, pose=back, show_nerve=False, glass=1.0)(0.6, 0.62)
    r, g, b = some
    assert r > g + 50 and g > b and b < 100                          # the fundus, seen from behind …
    assert max(abs(a - c) for a, c in zip(some, full)) <= 6          # … as solid at 60 % as at 100 %
    # beside the photo: the inside of the eye shows through — without a photo the model's darker fundus,
    # so how clear the glass is can be told (with a photo the inside beside it is white, as the sclera)
    v = eye[0]
    try:
        v.set_image(None)
        white = _render(eye, detail, pose=side, show_nerve=False)(0.36, 0.5)
        frost = _render(eye, detail, pose=side, show_nerve=False, glass=0.6)(0.36, 0.5)
        clear = _render(eye, detail, pose=side, show_nerve=False, glass=1.0)(0.36, 0.5)
        assert sum(white) > sum(frost) + 60 and sum(frost) > sum(clear) + 60
    finally:
        from fundusview import demo, imaging

        rgb = demo.synth_fundus(eye="OD", size=(512, 540))
        circle = imaging.detect_circle(rgb)
        v.set_image(rgb, imaging.fundus_alpha(rgb, circle), circle)
    look = dict(mode="inside", in_yaw=0.0, in_pitch=0.0, in_fov=60.0)                   # from inside: no glass
    _render(eye, detail, **look)
    plain = _frame(eye)
    _render(eye, detail, glass=0.6, **look)
    assert np.abs(_frame(eye) - plain).max() <= 2


def test_a_turned_photo_is_drawn_where_it_was_taken(eye):
    """실제 위치에 맞춤: the same retina photographed straight and with the camera turned — with the
    turned photo's fovea and disc marked, the eye looks the same from inside; without, it does not."""
    import numpy as np

    from fundusview import demo, imaging, placement
    from fundusview import projection as proj

    v = eye[0]
    look = dict(mode="inside", in_yaw=0.0, in_pitch=0.0, in_fov=70.0)
    disc_eye = np.array(proj.sphere_point(math.radians(math.hypot(21.0, 1.5)), math.atan2(1.5, 21.0)))

    def show(gaze, align, **state):
        rgb = demo.synth_fundus(eye="OD", size=(512, 540), gaze=gaze)
        circle = imaging.detect_circle(rgb)
        v.set_image(rgb, imaging.fundus_alpha(rgb, circle), circle)
        r = demo.gaze_rotation(*gaze) if gaze else np.eye(3)
        cam = v.photo_camera(circle)
        v.set_landmarks("OD", cam.pixel(r.T @ disc_eye), cam.pixel(r.T @ placement.POLE), circle, align=align)
        _render(eye, **state)
        return _frame(eye)

    try:
        straight = show(None, True, **look)
        assert v.placement.offset_deg < 0.5
        placed = show((14.0, 6.0), True, **look)
        assert v.placement.by == "fovea" and v.placement.offset_deg == pytest.approx(15.2, abs=0.6)
        assert placement.angle_between(v.disc_dir, disc_eye) < 1.0            # the nerve: behind the photo's disc
        unplaced = show((14.0, 6.0), False, **look)
        assert v.placement.by == "off"
        # around the fovea and the disc (the middle of the view) the eye looks as with the straight photo
        h, w = placed.shape[:2]
        mid = (slice(h // 4, 3 * h // 4), slice(w // 3, 5 * w // 6))
        same, moved = np.abs(placed[mid] - straight[mid]).mean(), np.abs(unplaced[mid] - straight[mid]).mean()
        assert same < 4.0 and moved > 2.0 * same
        # from behind, through the glass sclera: the retina and the nerve where they were
        back = dict(pose=dict(yaw=180.0, pitch=0.0, dist=3.3), glass=0.8)
        a, b, c = show(None, True, **back), show((14.0, 6.0), True, **back), show((14.0, 6.0), False, **back)
        assert np.abs(b - a).mean() < 6.0 and np.abs(c - a).mean() > 2.5 * np.abs(b - a).mean()
        # from outside, through the glass sclera, plain (단순하게 보기) and the field edge: all of them draw
        for state in (dict(pose=dict(yaw=180.0, pitch=0.0, dist=3.3), glass=0.8), dict(cut=0.25, simple=1.0),
                      dict(cut=0.25, fov_ring=1.0, yaw=38.0, pitch=18.0), dict(half=1.0, fov_alpha=1.0, fov_sweep=1.0)):
            for detail in ("simple", "detailed"):
                show((14.0, 6.0), True)
                px = _render(eye, detail, **state)
                assert len({px(x / 10, y / 10) for x in range(2, 9) for y in range(2, 9)}) > 8
        t0, t1 = v.field_on_meridian()                                        # the field, shifted with the photo
        assert t1 - t0 == pytest.approx(2 * v.theta_max, rel=0.08) and abs(0.5 * (t0 + t1)) > math.radians(3.0)
        th, side = v.scan_theta(0.5)                                          # the middle row: off the pole now
        assert th > math.radians(3.0)
    finally:                                                                   # the module's photo back
        rgb = demo.synth_fundus(eye="OD", size=(512, 540))
        circle = imaging.detect_circle(rgb)
        v.set_image(rgb, imaging.fundus_alpha(rgb, circle), circle)
        v.set_landmarks("OD", None, None, circle, align=True)


def test_section_and_xray_together(eye):
    """The end of the 슬릿 스캔 presentation: opened off the axis, coats see-through."""
    v = eye[0]
    for detail in ("simple", "detailed"):
        px = _render(eye, detail, half=0.62, xray=1.0, black=True, pose=v.showcase_pose())
        assert len({px(x / 10, y / 10) for x in range(2, 9) for y in range(2, 9)}) > 20


def _frame(eye):
    """The last rendered frame as an integer RGB array."""
    from fundusview.ui.image_view import from_qimage

    return from_qimage(eye[0]._last_img).astype(int)


@pytest.mark.parametrize("detail", ["simple", "detailed"])
def test_relief_lighting_brings_out_the_vessels(eye, detail):
    """입체 조명: vessel edges get a lit and a shaded side; the retina between them stays as it was."""
    import numpy as np

    look = dict(mode="inside", in_yaw=0.0, in_pitch=0.0, in_fov=60.0)
    _render(eye, detail, **look)
    plain = _frame(eye)
    _render(eye, detail, relief=0.8, **look)
    lit = _frame(eye)
    changed = np.abs(lit - plain).max(axis=2) > 12
    assert 0.004 < changed.mean() < 0.5
    assert (lit - plain)[changed].max() > 12 and (lit - plain)[changed].min() < -12   # highlights and shadows
    assert abs(lit.mean() - plain.mean()) < 4                                         # not brighter overall


def test_relief_sheet_raises_the_retina(eye):
    """망막 높낮이: over the photographed field a fine mesh raised by the retina's relief (vessels up, the
    disc's cup and the foveal pit down), the wall open beneath it; off, the retina is the plain sphere."""
    import numpy as np

    from fundusview.ui import eye_model as em

    from fundusview import demo, imaging

    v = eye[0]
    look = dict(mode="inside", in_yaw=0.0, in_pitch=0.0, in_fov=60.0)
    rgb = demo.synth_fundus(eye="OD", size=(512, 540))                 # the module's photo, its disc and fovea found
    circle = imaging.detect_circle(rgb)
    disc = imaging.detect_disc(rgb, circle, disc_frac=0.06, search=0.5)
    fovea = imaging.detect_fovea(rgb, v.photo_camera(circle), disc[:2], "OD")
    v.set_landmarks("OD", disc[:2], fovea[:2] if fovea is not None else None, circle)
    try:
        v.relief_on, v.relief_amount = False, 0.05
        _render(eye, **look)
        flat = _frame(eye)
        assert not v.relief_sheet_on()
        v.relief_on = True
        _render(eye, **look)
        raised = _frame(eye)
        mesh = v._meshes["relief"]
        assert mesh is not None and v.relief_sheet_on()
        changed = np.abs(raised - flat).max(axis=2) > 10
        assert 0.002 < changed.mean() < 0.6                    # the vessels and the disc, not the whole retina
        assert abs(raised.mean() - flat.mean()) < 6
        # the heights: the photographed retina is inside the sphere (raised) and behind it (cup, pit)
        H, step = v._hmap
        assert H.max() > 0.3 and H.min() < -0.4
        v.relief_on = False
        _render(eye, detail="simple", **look)                  # the simple model has no sheet
        assert not v.relief_sheet_on()
        assert em.R_RET > 0.0
    finally:
        v.relief_on, v.relief_amount = True, 0.036
        v.set_landmarks("OD", None, None, circle)


def test_simple_look_keeps_the_retina(eye):
    """단순하게 보기: the coats, the iris and the lens look plain; the retina from inside is unchanged."""
    import numpy as np

    v = eye[0]
    front = dict(pose=dict(yaw=0.0, pitch=0.0, dist=3.3), glass=0.8)
    _render(eye, simple=0.0, **front)
    detailed = _frame(eye)
    _render(eye, simple=1.0, **front)
    plain = _frame(eye)
    assert np.abs(plain - detailed).mean() > 2.0               # the iris and the sclera's vessels are gone
    look = dict(mode="inside", in_yaw=0.0, in_pitch=0.0, in_fov=60.0)
    _render(eye, simple=0.0, **look)
    a = _frame(eye)
    _render(eye, simple=1.0, **look)
    b = _frame(eye)
    assert np.abs(b - a).mean() < 1.5                          # the photographed retina stays as it is
    v.simple = 0.0


def test_walking_in_sees_the_retina_through_the_pupil(eye):
    """들어가며 보기: at the cornea, in the chamber and in the lens the retina shows in the middle (the
    pupil is not dark); at the end the inside view."""
    v, app, errors = eye
    _render(eye, cut=0.25)
    lens, drawn = v._meshes["lens"], []
    draw = lens.draw
    lens.draw = lambda gl: (drawn.append(1), draw(gl))[1]
    try:
        for j in (0.45, 0.62, 0.72, 0.9):
            v.journey_scrub(j)
            v.update()
            _settle(app, 0.2)
            del drawn[:]
            v._last_img = v.grabFramebuffer()
            assert not drawn, j                                       # no lens over the photo: its own colours
            r, g, b = v._last_img.pixelColor(v.width() // 2, v.height() // 2).getRgb()[:3]
            assert not errors and r > 60 and r > b, (j, r, g, b)      # the orange retina, not black
            assert v.mode == "outside"
        v.journey_scrub(1.0)
        assert v.mode == "inside" and v.in_z == pytest.approx(v.JOURNEY_Z)
        v.journey_end()
        v.set_mode("outside")
        _render(eye, cut=0.9)
        assert drawn                                                  # (from outside the lens is there)
    finally:
        lens.draw = draw
        v.journey_end()
        v.set_mode("outside")


def test_pano3d_veil_darkens_the_edges_and_lights_the_middle(eye):
    """0.13.59: the veil of 파노라마 3D's way in — ``fx_vignette`` darkens the corners and leaves the
    middle, ``fx_glow`` brightens the middle; without them the picture is as it was."""
    v, app, errors = eye
    try:
        px = _render(eye, mode="inside")
        mid, corner = px(0.5, 0.5), px(0.03, 0.05)
        px = _render(eye, mode="inside", fx_vignette=0.8)
        assert sum(px(0.03, 0.05)) < 0.5 * sum(corner) and sum(px(0.5, 0.5)) >= sum(mid) - 6
        px = _render(eye, mode="inside", fx_glow=0.4)
        assert sum(px(0.5, 0.5)) > sum(mid) + 40 and not errors
    finally:
        v.fx_vignette = v.fx_glow = 0.0
        v.set_mode("outside")


def test_walking_in_by_the_wheel_looks_around(eye):
    """휠로 들어가기: with the anterior segment picked its ring goes over the picture (on screen; a saved
    picture is without it) and the next frames are drawn as before; on the way one looks around from where
    one is; at the retina the inside view."""
    import numpy as np

    v, app, errors = eye
    _render(eye, cut=0.25)
    try:
        v.set_walk(True)
        v.update()
        _settle(app, 0.2)                                       # (drawn with the ring)
        v._last_img = v.grabFramebuffer()
        saved = _frame(eye)
        v.set_walk(False)
        v._last_img = v.grabFramebuffer()
        assert not errors and np.abs(_frame(eye) - saved).max() <= 2          # 화면 저장: no ring
        v.set_walk(True)
        v.walk_by(15)                                           # in the anterior chamber
        v.update()
        _settle(app, 0.2)
        v._last_img = v.grabFramebuffer()
        straight = _frame(eye)
        r, g, b = v._last_img.pixelColor(v.width() // 2, v.height() // 2).getRgb()[:3]
        assert v.mode == "outside" and r > 60 and r > b                       # the retina through the pupil
        eye_point = v._view_basis()[0]
        v._walk_look(-0.45 * v.height(), 0.0)                   # a left drag: look to the side
        v.update()
        _settle(app, 0.2)
        v._last_img = v.grabFramebuffer()
        assert not errors and np.allclose(v._view_basis()[0], eye_point)     # from the same place
        assert np.abs(_frame(eye) - straight).mean() > 8.0                   # … something else in view
        v.walk_by(25)
        assert v.mode == "inside" and v.in_yaw == pytest.approx(v.walk_yaw)
        v.update()
        _settle(app, 0.2)
        assert not errors
    finally:
        v.journey_end()
        v.set_mode("outside")
    assert not v.walk


def test_dark_fades_the_picture_to_black(eye):
    """The simple model's way in goes through black."""
    px = _render(eye, "detailed", cut=0.25, yaw=38.0, pitch=18.0, dist=3.3)
    bright = px(0.5, 0.5)
    px = _render(eye, "detailed", cut=0.25, yaw=38.0, pitch=18.0, dist=3.3, dark=0.5)
    dim = px(0.5, 0.5)
    assert all(abs(d - b / 2) < 12 for d, b in zip(dim, bright))
    px = _render(eye, "detailed", cut=0.25, dark=1.0)
    assert all(sum(px(x / 4, y / 4)) == 0 for x in range(5) for y in range(5))


def test_moving_on_a_slow_computer_draws_small_then_sharp(eye):
    """A frame that takes too long is drawn at half size while the eye moves — and sharp again
    as soon as it rests (a saved picture is always sharp)."""
    import numpy as np
    from PySide6.QtCore import QPointF

    v, app, errors = eye
    _render(eye, "detailed", cut=0.25, yaw=38.0, pitch=18.0, dist=3.3)
    sharp = _frame(eye)
    try:
        v._render_ms = 90.0                     # as on a PC without a graphics card …
        v._drag = QPointF(1.0, 1.0)             # … while the eye is dragged
        v.update()
        _settle(app, 0.1)
        assert not errors and v._scale == 0.5 and v._fbo is not None
        assert (v._fbo.width(), v._fbo.height()) == (max(16, int(v.width() * v.devicePixelRatioF() * 0.5)),
                                                     max(16, int(v.height() * v.devicePixelRatioF() * 0.5)))
        v._drag = None
        _settle(app, 0.5)                       # let go: one more frame at full size
        assert v._scale == 1.0
        v._drag = QPointF(1.0, 1.0)
        v._last_img = v.grabFramebuffer()       # 화면 저장 while moving: sharp
        assert v._scale == 1.0
        assert np.abs(_frame(eye) - sharp).mean() < 1.0
    finally:
        v._drag, v._render_ms = None, 0.0


def test_3d_view_and_its_full_screen(tmp_path, demo_dir, import_and_wait):
    """With OpenGL: the 3D eye is in the 3D view only (모두 보기 shows the photo, its macula and its
    disc), goes to 크게 보기 and back without losing its place."""
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings, WatchFolder
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow, gl_available

    app = QApplication.instance() or QApplication([])
    if not gl_available():
        if os.getenv("FUNDUSVIEW_REQUIRE_GL") == "1":
            pytest.fail("no OpenGL context")
        pytest.skip("no OpenGL context on this platform")
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(demo_dir))], watch_on_startup=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)

    def inside(widget, ancestor):
        while widget is not None and widget is not ancestor:
            widget = widget.parentWidget()
        return widget is ancestor

    try:
        w.resize(1400, 900)
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        _settle(app, 0.5)
        # 모두 보기 has no 3D pane any more: the eye stays in the 3D view, made when it is first shown
        assert w._tab() == "all" and not w._ov_gl and inside(w.eye3d, w.page3d)
        w.tb_cmd.widgetForAction(w.acts["view3d"]).click()
        _settle(app)
        assert w._tab() == "3d" and inside(w.eye3d, w.page3d)
        assert w.eye3d._ok and not w._3d_dirty               # the photo is on the eye
        w._toggle_full_3d()                                   # 크게 보기 ...
        _settle(app)
        assert inside(w.eye3d, w._full3d)
        w._exit_full_3d()                                     # ... comes back to the 3D view
        _settle(app)
        assert inside(w.eye3d, w.page3d) and w.eye3d._ok
        w.tb_cmd.widgetForAction(w.acts["view:all"]).click()
        _settle(app)
        assert w._tab() == "all" and inside(w.eye3d, w.page3d)
    finally:
        w.close()
        db.close()


def test_the_photos_pins_are_drawn_on_the_retina_and_hidden_behind_the_coats(eye):
    """병변 핀: a pin of the photo is a pink dot where its pixel is on the retina — seen with the eye open
    or from inside, not through the closed eye's coats."""
    v, app, errors = eye
    circle = v._marks[2]
    try:
        v.set_pins([(circle[0], circle[1], "1  황반 중심")])          # the middle of the photo: the posterior pole
        v.set_detail("detailed")
        v.reset_view()
        v.set_mode("inside")
        v.update()
        _settle(app, 0.2)
        assert not errors, errors
        img = v.grabFramebuffer()
        pts = v.pin_points()
        assert len(pts) == 1
        # looking at the posterior pole from inside: the dot is in the middle of the picture
        cx, cy = img.width() // 2, img.height() // 2
        pink = 0
        for dx in range(-14, 15):
            for dy in range(-14, 15):
                r, g, b = img.pixelColor(cx + dx, cy + dy).getRgb()[:3]
                pink += r > 200 and 60 < g < 140 and 100 < b < 190
        assert pink > 20, pink
        # the closed eye from the front: the retina is behind the coats — no dot
        v.set_mode("outside")
        v.cut = 1.0
        v.reset_view()
        v.update()
        _settle(app, 0.2)
        img = v.grabFramebuffer()
        pink = 0
        for x in range(0, img.width(), 2):
            for y in range(0, img.height(), 2):
                r, g, b = img.pixelColor(x, y).getRgb()[:3]
                pink += r > 235 and 80 < g < 105 and 125 < b < 150
        assert pink < 4, pink
    finally:
        v.set_pins([])


def test_the_pin_labels_text_is_not_sheared_by_the_photos_texture_upload(eye):
    """The photo's texture goes up with GL_UNPACK_ALIGNMENT 1; QPainter's glyph cache (the 병변 핀
    labels) counts on GL's default 4 — left at 1, a glyph whose width is not a multiple of 4 comes out
    as slanted hatching ("유두에서 10.8 mm" unreadable on the eye)."""
    v, app, errors = eye
    circle = v._marks[2]
    try:
        v.set_image(v._rgba[..., :3].copy(), v._rgba[..., 3].copy(), circle)   # (a new upload in this paint)
        v.set_pins([(circle[0], circle[1], "1  황반 중심 · 유두에서 10.8 mm — 열공")])
        v.set_mode("inside")
        v.reset_view()
        v.update()
        _settle(app, 0.2)
        assert not errors, errors
        v.makeCurrent()
        try:
            assert int(v.gl.glGetIntegerv(v.gl.GL_UNPACK_ALIGNMENT)) == 4
        finally:
            v.doneCurrent()
    finally:
        v.set_pins([])


def test_past_the_frame_of_a_cut_off_image_circle_is_no_photo(eye):
    """A wide-field photo whose image circle the frame cuts off (RetiCam: above and below): past the
    picture's edge the retina shows 사진 밖 — not the photo's last row drawn out into streaks (0.13.37)."""
    v, app, errors = eye
    saved = (v._rgba[..., :3].copy(), v._rgba[..., 3].copy(), v._marks[2])
    w, h = 400, 200
    rgb = np.zeros((h, w, 3), np.uint8)
    rgb[:] = (30, 200, 60)                                   # a green photo …
    circle = (w / 2, 0.0, 0.45 * w)                          # … whose circle's upper half is off the frame
    try:
        v.set_image(rgb, np.full((h, w), 255, np.uint8), circle)
        v.set_disc("OD", None, circle)
        v.set_detail("detailed")
        v.set_mode("inside")                                 # looking at the middle of the circle: the edge
        v.reset_view()
        v.update()
        _settle(app, 0.3)
        assert not errors, errors
        img = v.grabFramebuffer()

        def green(y0, y1):
            n = g = 0
            for x in range(img.width() // 2 - 60, img.width() // 2 + 60, 3):
                for y in range(y0, y1, 3):
                    r_, g_, b_ = img.pixelColor(x, y).getRgb()[:3]
                    n += 1
                    g += g_ > r_ + 40 and g_ > b_ + 40
            return g / n

        c = img.height() // 2
        up, down = green(c - 60, c - 12), green(c + 12, c + 60)
        # one side of the edge is the photo, the other no photo (it was the edge's green drawn on)
        assert max(up, down) > 0.6 and min(up, down) < 0.05, (up, down)
    finally:
        v.set_image(saved[0], saved[1], saved[2])
        v.set_disc("OD", None, saved[2])
        v.set_mode("outside")


def test_main_window_on_the_whole_screen_keeps_a_border_on_windows(tmp_path):
    """Windows (CI: the windows platform, Qt's software OpenGL): the main window opens on the whole screen
    (0.13.47) with a border of one pixel (WS_BORDER) — without one, Windows takes an OpenGL window over the
    whole screen for a game's own screen, and menus and the program's other windows stay behind it. It keeps
    the border, and the whole screen, after it was minimised and brought up again."""
    import ctypes

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    if QApplication.platformName() != "windows":
        pytest.skip("the border is the Windows platform's")
    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.main_window import BORDER_IN_FULL_SCREEN, MainWindow

    w = MainWindow(Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, auto_detect=False,
                            multi_view=False), Database(tmp_path / "lib" / "fundus.db"))
    w.setMinimumSize(320, 240)               # (a runner's screen can be smaller than the window's toolbars)
    # (Qt's windows are WS_POPUP with or without a title bar: the title bar is WS_CAPTION = WS_BORDER | WS_DLGFRAME)
    WS_BORDER, WS_CAPTION, WS_MAXIMIZE = 0x00800000, 0x00C00000, 0x01000000

    def style() -> int:
        return ctypes.windll.user32.GetWindowLongW(int(w.winId()), -16) & 0xFFFFFFFF     # GWL_STYLE

    try:
        w.show_at_start()
        _settle(app, 1.0)
        assert w.windowHandle().property(BORDER_IN_FULL_SCREEN) is True
        assert w.isFullScreen() and style() & WS_CAPTION == WS_BORDER, hex(style())   # a border, no title bar
        w.showMinimized()
        _settle(app, 0.5)
        w._raise_main()
        _settle(app, 0.5)
        assert w.isFullScreen() and style() & WS_CAPTION == WS_BORDER, hex(style())
        w.set_full_screen(False)                 # F11: a maximised window with its title bar
        _settle(app, 0.5)
        assert w.isMaximized() and not w.isFullScreen(), hex(style())
        assert style() & WS_CAPTION == WS_CAPTION and style() & WS_MAXIMIZE, hex(style())   # its title bar again
    finally:
        w.close()
        w.db.close()
        _settle(app, 0.2)


def test_macula_scene_in_the_explain_mode(tmp_path, demo_dir, import_and_wait):
    """진료실 설명 모드 → 빛이 모이는 곳 · 황반: the scene borrows the 3D page's eye and photo and plays on
    the photo shown (its fovea); 처음부터 다시 plays it again; another scene or 끝내기 gives the eye back
    and ends it. Outside the scene it gives way to the slit scan; a new photo ends it."""
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings, WatchFolder
    from fundusview.db import Database
    from fundusview.ui.explain_mode import MaculaScene
    from fundusview.ui.main_window import MainWindow, gl_available

    app = QApplication.instance() or QApplication([])
    if not gl_available():
        if os.getenv("FUNDUSVIEW_REQUIRE_GL") == "1":
            pytest.fail("no OpenGL context")
        pytest.skip("no OpenGL context on this platform")
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(demo_dir))], watch_on_startup=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    win = None
    try:
        w.resize(1400, 900)
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])
        _settle(app, 0.5)
        show = w._macula
        touches = []                                                          # why it stopped, if it does
        w.eye3d.interacted.connect(lambda: touches.append(1))
        win = w.open_explain_mode()
        keys = win.keys()
        assert "macula" in keys and keys.index("macula") > keys.index("photo")
        i = keys.index("macula")
        scene = win.scenes[i].widget
        assert isinstance(scene, MaculaScene) and not show.active()          # (nothing plays before it is shown)
        # Checked right after each step, and the presentation's clock is set by hand: on a CI Mac without a
        # GPU any wait for events renders frames for seconds, long enough for the whole presentation.
        win.go(i)
        assert scene.has(w.split3d) and show.playing and show.active()
        assert w.scan_photo.overlay is not None and not w.scan_photo.isHidden()   # the photo beside the eye
        row = w.current
        if row["fovea_x"] is not None:                                        # the photo's own fovea
            assert show.marks.source == "photo" and show.marks.fovea == pytest.approx((row["fovea_x"], row["fovea_y"]))
        show._t0 = time.monotonic() - 2.0                                     # two seconds in:
        show._tick()
        assert show.active(), f"stopped early: touches={len(touches)}, photo={w.current['id']}/{w._macula_photo}"
        assert w.eye3d.dark > 0.95 and w.eye3d.focus_alpha == 0.0             # the photo comes first, the eye dark
        show._t0 = time.monotonic() - 8.0                                     # eight: the eye, the light coming in
        show._tick()
        assert w.eye3d.dark == 0.0 and w.eye3d.focus_alpha == 1.0 and 0.0 < w.eye3d.focus < 1.0
        show._t0 = time.monotonic() - (show.total + 1.0)                      # … to the end: only turning now
        show._tick()
        assert show.active() and not show.playing
        scene.b_again.click()                                                 # 처음부터 다시
        assert show.playing and time.monotonic() - show._t0 < 1.0
        win.step(1 if i + 1 < len(keys) else -1)                              # another scene: the eye goes back
        assert not show.active() and not scene.has(w.split3d) and w.scan_photo.overlay is None
        assert w.scan_photo.src is None and w.eye3d.dark == 0.0
        win.go(i)                                                             # back again: from the start
        assert scene.has(w.split3d) and show.playing
        win.close()                                                           # 끝내기: the eye goes back too
        assert not show.active() and not scene.has(w.split3d)
        win = None
        _settle(app, 0.3)
        assert w.split3d.parent() in (w._lay3d.parentWidget(), w.ov_3d)      # home on the 3D page
        assert w._play_macula() and show.playing                              # (as the scene starts it)
        w._toggle_scan()                                                      # the slit scan takes over
        assert not show.active() and w._show.playing and w.eye3d.macula_mark == 0.0
        assert w._play_macula() and show.playing and not w._show.active()     # and gives way again
        w._update_3d()                                                        # the same photo drawn again
        assert show.active()                                                  # … goes on
        others = [r["id"] for r in db.images_for_patient(w.current["patient_ref"]) if r["id"] != w.current["id"]]
        assert others
        w._show_image(others[0])                                              # another photo: it ends
        _settle(app, 0.2)
        assert not show.active() and w.scan_photo.src is None and w.scan_photo.overlay is None
    finally:
        if win is not None:
            win.close()
        w._macula.stop()
        w._show.stop()
        w.close()
        db.close()
