"""황반 설명 without OpenGL: the photo's macula (sizes from the camera), the timeline, the photo panel."""
import math
import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _cam(fov=135.0, projection="equidistant"):
    from fundusview import placement
    return placement.Camera(500.0, 500.0, 450.0, fov, "internal", projection)


def _turned(cam, deg_right: float, deg_up: float = 0.0):
    """The pixel ``deg_right`` / ``deg_up`` (at the eye centre) from the field centre."""
    a, b = math.radians(deg_right), math.radians(deg_up)
    q = np.array([math.sin(a) * math.cos(b), math.sin(b), -math.cos(a) * math.cos(b)])
    return cam.pixel(q)


def test_marks_sized_on_the_retina():
    from fundusview import placement
    from fundusview.ui.macula_show import marks_for

    cam = _cam()
    fovea = (500.0, 500.0)
    disc = _turned(cam, placement.DISC_FOVEA_DEG)
    mk = marks_for(cam, fovea, disc, "OD", (1000, 1000))
    assert mk.source == "photo" and mk.fovea == fovea and mk.disc == pytest.approx(disc)
    assert mk.disc_mm == pytest.approx(4.5, abs=0.05)                     # 21.5° on a 12 mm eye
    assert mk.r_macula / mk.r_fovea == pytest.approx(2.75 / 0.75, rel=0.05)
    assert mk.r_disc / mk.r_fovea == pytest.approx(0.9 / 0.75, rel=0.1)
    # the macula is 13.1° across its radius: 450 px for 67.5° (equidistant) → ≈ 88 px
    assert mk.r_macula == pytest.approx(450.0 * 13.13 / 67.5, rel=0.03)
    wide = marks_for(_cam(fov=176.0), fovea, None, "OD", (1000, 1000))
    narrow = marks_for(_cam(fov=50.0), fovea, None, "OD", (1000, 1000))
    assert wide.r_macula < mk.r_macula < narrow.r_macula                  # same 5.5 mm, other field of view


def test_marks_without_a_fovea():
    from fundusview import placement
    from fundusview.ui.macula_show import marks_for

    cam = _cam()
    disc = _turned(cam, placement.DISC_FOVEA_DEG)
    mk = marks_for(cam, None, disc, "OD", (1000, 1000))
    assert mk.source == "disc"                                            # where the disc puts it
    assert mk.fovea == pytest.approx(placement.expected_fovea(cam, disc, "OD"))
    assert mk.disc_mm == pytest.approx(4.5, abs=0.3)
    none = marks_for(None, None, None, None, (800, 600))
    assert none.source == "centre" and none.fovea == (400.0, 300.0) and none.disc is None and none.disc_mm is None
    assert none.r_macula > none.r_fovea > 0 and none.r_disc > 0


def _setup(app, laterality="OD"):
    from fundusview import demo, imaging
    from fundusview.ui.eye3d import EyeView
    from fundusview.ui.macula_show import MaculaShow, marks_for
    from fundusview.ui.slit_scan import ScanPhotoView

    rgb = demo.synth_fundus(eye=laterality, size=(512, 540))
    circle = imaging.detect_circle(rgb)
    alpha = imaging.fundus_alpha(rgb, circle)
    v = EyeView()
    v.set_mapping(fov_deg=135, fov_type="internal", projection="equidistant")
    v.set_disc(laterality, None, circle)
    v.resize(640, 400)
    photo = ScanPhotoView()
    photo.resize(600, 560)
    photo.set_image(rgb, alpha, circle)
    from fundusview import placement
    cam = placement.Camera(*circle, 135.0, "internal", "equidistant")
    disc = imaging.detect_disc(rgb, circle)                               # (x, y, r): marks_for takes x, y
    mk = marks_for(cam, None, disc, laterality, (rgb.shape[1], rgb.shape[0]))
    show = MaculaShow(v, photo)
    return v, photo, show, mk


def test_timeline(app):
    v, photo, show, mk = _setup(app)
    show.start(mk)
    try:
        f = show.frame
        a, b = f(1.0), f(3.0)
        assert a.phase == b.phase == "photo" and a.step == 1
        assert a.dark == 1.0 and a.focus_alpha == 0.0 and a.macula_mark == 0.0     # the photo comes first
        assert 0.0 < a.gather < b.gather and b.marks > 0.0 and b.zoom == 0.0
        s1, s2, s3 = f(5.0), f(7.0), f(9.9)
        assert s1.phase == "section" and s1.step == 2 and s1.dark < 0.5 and s3.dark == 0.0
        assert s1.half == 1.0 and s1.pose == show._side
        assert s1.focus < s2.focus < s3.focus <= 1.0 and s3.focus == pytest.approx(1.0)
        t1, t2 = f(11.5), f(13.8)
        assert t1.phase == t2.phase == "turn" and t2.step == 3
        assert t1.zoom < t2.zoom and t2.macula_mark == pytest.approx(1.0) and t2.xray == pytest.approx(1.0)
        assert t2.focus_alpha == 0.0 and t2.half < 1.0
        e1, e2 = f(15.0), f(18.0)
        assert e1.phase == "spin" and e1.pose["yaw"] != e2.pose["yaw"]
        assert e2.half == show.END_HALF and e2.zoom == 1.0 and e2.macula_mark == 1.0
        assert show.total == show.T_TURN[1]
        # frames are applied to the eye and the photo
        show._apply(t2)
        assert v.macula_mark == pytest.approx(1.0) and v.dark == 0.0 and photo.overlay is not None
        assert photo.src is not None and photo.src.width() < photo._pix.width()   # zoomed in
    finally:
        show.stop()


def test_stop_and_user_takes_over(app):
    v, photo, show, mk = _setup(app)
    stopped = []
    show.stopped.connect(lambda: stopped.append(1))
    show.start(mk)
    show._apply(show.frame(7.0))
    assert v.focus_alpha == 1.0 and v.dark == 0.0
    show.stop()
    assert stopped == [1] and not show.active()
    assert v.focus_alpha == v.focus == v.macula_mark == v.dark == 0.0
    assert v.half == 1.0 and v.xray == 0.0                                # the plain 세로 단면
    assert photo.overlay is None and photo.src is None
    show.start(mk)
    v.interacted.emit()                                                   # the user turns the eye
    assert not show.active() and stopped == [1, 1]
    show.stop()                                                           # nothing more to stop
    assert stopped == [1, 1]


def test_zoom_centres_the_fovea(app):
    _, photo, show, mk = _setup(app)
    show.start(mk)
    try:
        before = photo.widget_point(*mk.fovea)
        k0 = photo.widget_scale()
        show._apply(show.frame(20.0))                                     # zoomed in fully
        c = photo.widget_point(*mk.fovea)
        assert c.x() == pytest.approx(photo.width() / 2, abs=2) and c.y() == pytest.approx(photo.height() / 2, abs=2)
        assert photo.widget_scale() > 1.5 * k0
        assert (before.x(), before.y()) != (c.x(), c.y()) or k0 != photo.widget_scale()
    finally:
        show.stop()


@pytest.mark.parametrize("t", [0.5, 2.0, 3.9, 6.0, 9.0, 12.0, 14.0, 20.0])
def test_photo_panel_paints_every_moment(app, t):
    from PySide6.QtGui import QColor, QImage

    _, photo, show, mk = _setup(app)
    show.start(mk)
    try:
        show._apply(show.frame(t))
        img = QImage(photo.size(), QImage.Format.Format_RGB32)
        img.fill(QColor(0, 0, 0))
        photo.render(img)
        assert not img.isNull()
        if t >= 12.0:                                                     # the fovea ring is gold on the photo
            c = photo.widget_point(*mk.fovea)
            r = mk.r_fovea * photo.widget_scale()
            golds = 0
            for i in range(24):
                a = 2 * math.pi * i / 24
                col = img.pixelColor(int(c.x() + r * math.cos(a)), int(c.y() + r * math.sin(a)))
                golds += col.red() > 200 and col.green() > 140 and col.blue() < 120
            assert golds >= 8
    finally:
        show.stop()


def test_photo_view_mapping_without_zoom(app):
    _, photo, _, _ = _setup(app)
    rect = photo.image_rect()
    x0, y0, s = photo._crop
    corner = photo.widget_point(x0, y0)
    assert corner.x() == pytest.approx(rect.left()) and corner.y() == pytest.approx(rect.top())
    assert photo.widget_scale() == pytest.approx(s * rect.width() / photo._pix.width())
