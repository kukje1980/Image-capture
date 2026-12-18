"""부드러운 움직임 (motion.py): flicks that settle, a wheel zoom that glides, eased view changes —
in the 2D view and on the 3D eye — and the same end state with the motion switched off."""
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


@pytest.fixture
def live(app):
    """Motion on, with the clock in the test's hands: ``live(seconds)`` lets that much time pass."""
    from fundusview.ui import motion

    t = motion.ticker()
    was, t.manual = motion.enabled(), True
    motion.set_enabled(True)

    def run(seconds: float, dt: float = 1 / 120) -> None:
        for _ in range(int(round(seconds / dt))):
            t.advance(dt)

    yield run
    t.finish_all()
    t.manual = False
    motion.set_enabled(was)


def test_decay_is_a_flick_that_settles(live):
    from fundusview.ui import motion

    moved = []
    d = motion.Decay(lambda dx, dy: moved.append((dx, dy)), tau=0.3, stop_speed=5.0)
    assert d.start(1000.0, -500.0) and d.running()
    live(0.05)
    first = len(moved)
    live(4.0)
    assert not d.running() and len(moved) > first
    xs = [m[0] for m in moved]
    assert all(a >= b > 0 for a, b in zip(xs, xs[1:]))                  # ever slower, never back
    assert sum(xs) == pytest.approx(1000.0 * 0.3, rel=0.02)            # distance = speed × tau
    assert sum(m[1] for m in moved) == pytest.approx(-500.0 * 0.3, rel=0.02)
    assert not d.start(10.0, 0.0) and not d.running()                    # too slow to be a flick
    motion.set_enabled(False)
    assert not d.start(1000.0, 0.0)                                      # off: nothing keeps moving


def test_chase_hands_out_exactly_what_went_in(live):
    from fundusview.ui import motion

    parts = []
    c = motion.Chase(parts.append, half_life=0.05)
    c.add(3.0)
    assert parts == [] and c.running()                                   # nothing jumps
    live(0.05)
    assert sum(parts) == pytest.approx(1.5, rel=0.02)                    # half of it after a half-life
    c.add(1.0)                                                           # more notches while gliding
    live(2.0)
    assert not c.running() and sum(parts) == pytest.approx(4.0, abs=1e-9)
    c.add(2.0)
    c.finish()                                                           # be there now
    assert sum(parts) == pytest.approx(6.0, abs=1e-9) and not c.running()
    motion.set_enabled(False)
    c.add(5.0)
    assert parts[-1] == 5.0 and not c.running()                          # off: at once


def test_tween_eases_and_reports_the_end_once(live):
    from fundusview.ui import motion

    seen, done = [], []
    t = motion.Tween(seen.append, 0.3, done=lambda: done.append(1))
    t.start()
    live(0.15)
    assert t.running() and 0.5 < seen[-1] < 1.0 and seen == sorted(seen)   # fast start, soft landing
    live(0.3)
    assert not t.running() and seen[-1] == 1.0 and done == [1]
    t.finish()
    assert done == [1]
    t.start()
    live(0.05)
    t.finish()
    assert seen[-1] == 1.0 and done == [1, 1]
    motion.set_enabled(False)
    seen.clear()
    t.start()
    assert seen == [1.0] and done == [1, 1, 1]


def test_velocity_of_the_last_moments():
    from fundusview.ui.motion import Velocity

    v = Velocity()
    for i in range(10):
        v.add(i * 10.0, -i * 5.0, t=i * 0.01)                           # 1000 px/s right, 500 up
    vx, vy = v.get(now=0.09)
    assert vx == pytest.approx(1000.0, rel=0.01) and vy == pytest.approx(-500.0, rel=0.01)
    assert v.get(now=0.09 + 0.2) == (0.0, 0.0)                           # rested before letting go
    v.reset()
    assert v.get(now=0.0) == (0.0, 0.0)


def _view(app):
    from fundusview.demo import synth_fundus
    from fundusview.ui.image_view import ImageView

    v = ImageView()
    v.resize(640, 480)
    v.show()
    v.set_rgb(synth_fundus(size=(800, 800)))
    app.processEvents()
    return v


def _wheel(app, widget, pos, notches):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    p = QPointF(pos)
    app.sendEvent(widget, QWheelEvent(p, QPointF(widget.mapToGlobal(pos)), QPoint(0, 0),
                                      QPoint(0, int(120 * notches)), Qt.MouseButton.NoButton,
                                      Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))


def test_2d_wheel_zoom_glides_to_where_a_jump_would_land(app, live):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from fundusview.ui import motion

    v = _view(app)
    try:
        z0 = v.zoom
        at = QPoint(400, 200)
        under = v.mapToScene(at)
        _wheel(app, v.viewport(), at, 3)
        assert v.zoom == z0                                              # nothing jumps
        live(0.05)
        assert z0 < v.zoom < z0 * 1.15 ** 3
        live(1.5)
        assert v.zoom == pytest.approx(z0 * 1.15 ** 3, rel=1e-6)        # the same end as before
        now = v.mapToScene(at)
        assert abs(now.x() - under.x()) < 2 and abs(now.y() - under.y()) < 2   # the cursor's spot stayed
        # a press stops a glide where it is
        _wheel(app, v.viewport(), at, 4)
        live(0.03)
        mid = v.zoom
        QTest.mousePress(v.viewport(), Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, at)
        QTest.mouseRelease(v.viewport(), Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, at)
        live(0.5)
        assert v.zoom == mid
        # 맞춤 eases back to the whole photo
        v.fit(animate=True)
        assert v.zoom == mid
        live(0.1)
        assert z0 < v.zoom < mid
        live(0.5)
        assert v.zoom == pytest.approx(v._fit_zoom()) and v._fit
        # off: the wheel jumps as it always did
        motion.set_enabled(False)
        _wheel(app, v.viewport(), at, 1)
        assert v.zoom == pytest.approx(v._fit_zoom() * 1.15)
    finally:
        v.close()


def test_2d_flick_keeps_sliding_and_stops_at_the_edge(app, live):
    v = _view(app)
    try:
        v._zoom_at(3.0, v.viewport().rect().center())
        h = v.horizontalScrollBar()
        h.setValue((h.minimum() + h.maximum()) // 2)
        start = h.value()
        v._fling_rest = [0.0, 0.0]
        assert v._fling.start(-900.0, 0.0)                               # dragged left and let go
        live(0.1)
        early = h.value()
        assert early > start                                             # the photo keeps going left
        live(3.0)
        assert not v._fling.running() and early < h.value() <= h.maximum()
        assert h.value() - start == pytest.approx(900.0 * v._fling.tau, rel=0.06)
        h.setValue(h.maximum())
        assert v._fling.start(-3000.0, 0.0)
        live(0.05)
        assert not v._fling.running()                                    # the edge: nothing to slide
    finally:
        v.close()


def _eye(app, monkeypatch, detail="detailed"):
    from fundusview.ui.eye3d import EyeView

    e = EyeView()
    e.resize(640, 420)
    e.set_mapping(fov_deg=135.0, fov_type="internal", projection="equidistant")
    e.set_disc("OD", None, None)
    e.detail = detail
    monkeypatch.setattr(e, "isVisible", lambda: True)                    # no OpenGL needed for the motion
    return e


def test_3d_flick_wheel_and_view_glides(app, live, monkeypatch):
    e = _eye(app, monkeypatch)
    yaw0 = e.yaw
    e._drag_kind = "rotate"
    assert e._fling.start(500.0, 0.0)
    live(0.1)
    y1 = e.yaw
    live(3.0)
    turned = (yaw0 - e.yaw) % 360.0
    assert not e.moving() and 0 < (yaw0 - y1) % 360 < turned
    assert turned == pytest.approx(500.0 * 0.4 * e._fling.tau, rel=0.05)   # 0.4° per pixel, as when dragging
    # the wheel: the same distance as three jumps, reached in a glide
    d0 = e.dist
    e._zoom_pos = None
    e._zoom_glide.add(3.0)
    assert e.dist == d0
    live(0.04)
    assert d0 * 0.88 ** 3 < e.dist < d0
    live(1.0)
    assert e.dist == pytest.approx(d0 * 0.88 ** 3, rel=1e-6)
    # a view change takes the short way round and lands exactly
    e.yaw, e.pitch = 350.0, 0.0
    e.glide_to({"yaw": 10.0, "pitch": 5.0, "dist": 2.0, "target": (0.1, 0.0, 0.0)}, duration=0.4)
    live(0.2)
    assert e.yaw > 350.0 or e.yaw < 10.0                                 # through 0°, not back through 180°
    live(0.4)
    assert (e.yaw, e.pitch, e.dist) == (pytest.approx(10.0), pytest.approx(5.0), pytest.approx(2.0))
    assert np.allclose(e.target, (0.1, 0.0, 0.0))
    e.reset_view(animate=True)                                           # 더블클릭 / 0
    live(0.2)
    assert e.moving()
    live(0.6)
    yaw = e.yaw % 360.0                                                  # 처음 보기 = 정면 (0.13.46)
    assert min(yaw, 360.0 - yaw) < 1e-6 and abs(e.pitch) < 1e-6 and e.dist == pytest.approx(e.DIST0)


def test_pano3d_goes_in_as_one_move_with_a_veil(app, live, monkeypatch):
    """0.13.59 파노라마 3D's way in (``journey_play(cine=True)``): from above the 가로 단면 the camera swings
    down while the section closes and goes on in without a stop — it only ever comes nearer, never in a
    jump; the edges darken through the pupil and a light blooms through the lens, and both are gone at the
    retina. A touch on the way stops it there and the veil dies away; the ordinary way in has no veil."""
    e = _eye(app, monkeypatch)
    e.set_pose(**e.section_pose("h"))
    e.section_axis, e.half, e.cut = "h", 1.0, 1.0
    told = []
    e.journey_play(1.0, done=lambda: told.append(1), duration=9.0, cine=True)
    assert e.journey_running() and e.half == 1.0 and e.cut == 1.0        # (nothing pops open or shut)
    dist, speed, vig, glow = [e.dist], [], [], []
    for _ in range(int(9.0 / 0.05) - 2):
        live(0.05)
        speed.append(dist[-1] - e.dist)
        dist.append(e.dist)
        vig.append(e.fx_vignette)
        glow.append(e.fx_glow)
        assert e.cut == 1.0 and e.dark == 0.0
    assert e.mode == "outside" and all(v >= 0.0 for v in speed)           # ever nearer
    moving = speed[4:-12]
    assert min(moving) > 0.002                                          # no stop before the cornea
    assert max(abs(a - b) for a, b in zip(speed, speed[1:])) < 0.012     # no corner, no jump
    assert speed[-1] < 0.25 * max(speed)                                # it lands softly
    assert max(vig) > 0.5 and max(glow) > 0.3 and vig[0] == 0.0 and glow[0] < 1e-6
    assert e.half == 0.0 and abs(e.pitch) < 1e-6
    live(0.3)
    assert told == [1] and e.mode == "inside" and e.in_z == pytest.approx(e.in_depth)
    assert not e.journey_running() and e.journey_on()                   # (the wheel walks back out from here)
    live(2.0)
    assert e.fx_vignette == 0.0 and e.fx_glow == 0.0                     # the light on the retina died away
    e.journey_scrub(0.6)                                                # the 위치 slider afterwards: no veil
    assert e.mode == "outside" and e.fx_vignette == 0.0 and e.fx_glow == 0.0 and e.half == 0.0
    e.journey_end()
    e.set_mode("outside")
    # a touch in the pupil: it stops there (the same place on the ordinary way), the veil fades
    e.set_pose(**e.section_pose("h"))
    e.section_axis, e.half, e.cut = "h", 1.0, 1.0
    e.journey_play(1.0, duration=9.0, cine=True)
    live(4.6)
    at = e.dist
    assert e.fx_vignette > 0.3 and at < 1.3
    e.stop_motion()
    assert not e.journey_running() and e.dist == at and e.journey_on()
    assert e.journey_pose(e.journey_j)["dist"] == pytest.approx(at, abs=1e-4)
    live(0.6)
    assert e.fx_vignette == 0.0 and e.fx_glow == 0.0
    e.journey_end()
    e.set_mode("outside")
    # … and while still swinging down: the section closes, the way is forgotten
    e.set_pose(**e.section_pose("h"))
    e.section_axis, e.half, e.cut = "h", 1.0, 1.0
    e.journey_play(1.0, duration=9.0, cine=True)
    live(0.9)
    assert 0.1 < e.half < 0.9
    e.stop_motion()
    live(0.6)
    assert e.half == 0.0 and e.section_axis == "v" and not e.journey_on() and e.mode == "outside"
    # the ordinary 들어가며 보기: as before, no veil
    e.reset_view()
    e.enter("inside")
    live(4.0)
    assert e.journey_running() and e.fx_vignette == 0.0 and e.fx_glow == 0.0
    e.journey_end()


def test_3d_enters_through_the_pupil_and_back(app, live, monkeypatch):
    """들어가며 보기: from the whole eye in through the cornea, the pupil and the lens to the retina —
    nothing goes dark; a touch stops it where it is; back out the same way."""
    from fundusview.ui import motion

    e = _eye(app, monkeypatch)
    e.cut = 0.25
    seen = []
    e.journeyChanged.connect(seen.append)
    e.enter("inside")
    assert e.mode == "outside" and e.moving() and e.journey_running()
    live(1.6)
    assert e.mode == "outside" and e.cut > 0.9 and e.dark == 0.0        # the eye closes, seen from the front
    assert 0.1 < e.journey_j < 0.5 and e.dist < 3.0 and seen == sorted(seen)
    e.stop_motion()                                                    # a touch: it stops where it is
    j = e.journey_j
    assert not e.moving() and e.mode == "outside" and 0.1 < j < 0.5
    e.journey_scrub(0.62)                                              # (the 위치 slider) in the chamber
    assert e.mode == "outside" and e.dist < 1.12 and e.out_fov > 40.0 and e.dark == 0.0
    e.journey_scrub(1.0)
    assert (e.mode, e.in_fov, e.in_z, e.dark) == ("inside", pytest.approx(e.FOV0), pytest.approx(e.JOURNEY_Z), 0.0)
    # back out — the same way, and at the start view of the eye it ends
    e.enter("outside")
    live(0.3)
    assert e.moving() and e.mode == "outside" and e.journey_j < 1.0
    e.stop_motion()
    motion.set_enabled(False)
    try:
        e.enter("outside")                                             # (부드러운 움직임 off: at once)
        assert not e.moving() and e.mode == "outside" and e.journey_j == 0.0 and not e.journey_on()
        assert e.cut == pytest.approx(0.25) and e.out_fov == 38.0
    finally:
        motion.set_enabled(True)
    # the simple model has no pupil to fly through: a fade through black
    s = _eye(app, monkeypatch, detail="simple")
    s.enter("inside")
    live(0.15)
    assert s.mode == "outside" and 0.0 < s.dark < 1.0
    live(0.6)
    assert (s.mode, s.dark) == ("inside", 0.0) and not s.moving()
    # off: just there
    motion.set_enabled(False)
    s.enter("outside")
    assert (s.mode, s.dark) == ("outside", 0.0) and not s.moving()


def _screen(e, p):
    """Widget position of eye point ``p`` in the current view."""
    from PySide6.QtCore import QPointF

    mvp, _ = e._camera(e.width() / e.height())
    v = mvp @ np.array([p[0], p[1], p[2], 1.0])
    return QPointF((v[0] / v[3] + 1.0) * 0.5 * e.width(), (1.0 - v[1] / v[3]) * 0.5 * e.height())


def _mouse3d(e, kind, pos, button=None):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent

    button = button or Qt.MouseButton.LeftButton
    t = {"press": QEvent.Type.MouseButtonPress, "move": QEvent.Type.MouseMove,
         "release": QEvent.Type.MouseButtonRelease}[kind]
    held = Qt.MouseButton.NoButton if kind == "release" else button
    ev = QMouseEvent(t, pos, pos, button if kind != "move" else Qt.MouseButton.NoButton, held,
                     Qt.KeyboardModifier.NoModifier)
    {"press": e.mousePressEvent, "move": e.mouseMoveEvent, "release": e.mouseReleaseEvent}[kind](ev)


def _click3d(e, pos):
    _mouse3d(e, "press", pos)
    _mouse3d(e, "release", pos)


def _wheel3d(e, notches, pos=None):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    pos = pos or QPointF(e.width() / 2, e.height() / 2)
    e.wheelEvent(QWheelEvent(pos, pos, QPoint(0, 0), QPoint(0, int(round(120 * notches))), Qt.MouseButton.NoButton,
                             Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))


def test_3d_wheel_walks_in_from_the_picked_cornea(app, live, monkeypatch):
    """휠로 들어가기: a click on the cornea picks the anterior segment; the wheel then goes in through the
    cornea, the chamber, the pupil and the lens to the retina (there it comes nearer) and back out to the
    view it started from; on the way a left drag looks around from where one is and a left click brings
    that place to the middle."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QKeyEvent

    from fundusview.ui import eye_model as em
    from fundusview.ui import motion

    from fundusview.ui.eye3d import FRONT_CLEAR_CUT

    e = _eye(app, monkeypatch)
    e.cut = 0.25                                                      # opened 58 % deep, as the tab starts:
    e.reset_view()                                                    # no cornea, no lens — nothing to pick
    assert e.opened() and not e.anterior_at(_screen(e, (0.0, 0.0, 0.6)))
    e.cut = 0.9                                                       # the front cut open a little (< 15 %)
    assert e.cut > FRONT_CLEAR_CUT and not e.opened()
    start = e.pose()
    seen = []
    e.walkChanged.connect(seen.append)
    # the front of the eye: with the front cut open its opening counts; the side of the globe does not
    assert e.anterior_at(_screen(e, (0.0, 0.0, 0.6))) and e.anterior_at(_screen(e, (0.0, 0.0, 1.08)))
    assert not e.anterior_at(_screen(e, (1.0, 0.0, 0.0))) and not e.anterior_at(QPointF(3.0, 3.0))
    _click3d(e, _screen(e, (1.0, 0.0, -0.1)))                            # the side of the eye: nothing picked
    assert not e.walk and seen == []
    _click3d(e, _screen(e, (0.0, 0.0, 0.6)))                             # the front: picked
    assert e.walk and seen == [True] and e._walk_ring_alpha() == 1.0 and e._overlay_wanted()
    assert e.pose() == start and not e.journey_on()                   # (picking moves nothing)
    # the wheel walks in: the eye closes and turns its cornea to you, then along the axis
    _wheel3d(e, 8)
    live(1.0)
    assert e.journey_j == pytest.approx(8 * e.WALK_STEP) and e.mode == "outside" and e.cut == 1.0
    assert (e.yaw, e.pitch, e.dist) == (pytest.approx(0.0, abs=1e-6), pytest.approx(0.0), pytest.approx(1.9))
    assert e._walk_ring_alpha() == 0.0                                # the ring is gone once at the cornea
    _wheel3d(e, 7)
    live(1.0)
    eye, f, *_ = e._view_basis()
    assert em.IRIS_Z < float(np.linalg.norm(eye)) < 1.12              # in the anterior chamber
    # left drag on the way: look around from where one is (the eye point stays)
    _mouse3d(e, "press", QPointF(320, 210))
    _mouse3d(e, "move", QPointF(322, 211))                               # (within a click's slop: nothing yet)
    assert e.walk_yaw == 0.0
    _mouse3d(e, "move", QPointF(260, 180))
    e.stop_motion()
    _mouse3d(e, "release", QPointF(260, 180))
    e.stop_motion()                                                    # (no flick in the test)
    eye2, f2, *_ = e._view_basis()
    assert np.allclose(eye2, eye, atol=1e-9) and e.walk_yaw > 5.0 and e.walk_pitch < -2.0
    assert f2[0] > 0.05 and f2[1] < -0.02 and e.mode == "outside"      # (dragged left and up: looks right and down)
    # left click on the way: what lies under it comes to the middle
    pos = QPointF(200, 300)
    _, want = e._ray(pos)
    _click3d(e, pos)
    live(0.6)
    assert np.allclose(e._view_basis()[1], want, atol=1e-3)
    # on to the retina: the inside view, looking where one looked — a fast turn of the wheel stops there
    _wheel3d(e, 20)
    live(1.5)
    assert e.mode == "inside" and e.journey_j == 1.0 and e.in_fov == pytest.approx(e.FOV0)
    assert (e.in_yaw, e.in_pitch) == (pytest.approx(e.walk_yaw), pytest.approx(e.walk_pitch))
    assert not e.moving()
    _wheel3d(e, 4)                                                      # the next turn comes nearer
    live(1.0)
    assert e.journey_j == 1.0 and e.in_fov == pytest.approx(e.FOV0 * 0.88 ** 4, rel=1e-3)
    _wheel3d(e, -6)                                                     # back: the whole field first (and stops)
    live(1.5)
    assert e.mode == "inside" and e.in_fov == pytest.approx(e.FOV0) and e.journey_j == 1.0
    _wheel3d(e, -2)                                                     # … then out
    live(1.0)
    assert e.journey_j == pytest.approx(1.0 - 2 * e.WALK_STEP, abs=1e-6) and e.mode == "outside"
    _wheel3d(e, -40)                                                    # all the way out: the view it started from
    live(2.0)
    assert e.journey_j == 0.0 and e.mode == "outside" and e.cut == pytest.approx(0.9)
    p = e.pose()
    assert (p["yaw"], p["pitch"], p["dist"]) == (pytest.approx(start["yaw"]), pytest.approx(start["pitch"]),
                                                 pytest.approx(start["dist"]))
    assert np.allclose(p["target"], start["target"]) and (e.walk_yaw, e.walk_pitch) == (0.0, 0.0)
    assert e.walk and e._walk_ring_alpha() == 1.0                     # still picked: the wheel goes in again
    # Esc lets go: the wheel zooms again
    e.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert not e.walk and seen == [True, False]
    d0 = e.dist
    _wheel3d(e, 2)
    live(1.0)
    assert e.dist < d0 and e.journey_j == 0.0
    # picked from the inside view: already on the way (at the retina) — a click centres, the wheel goes out
    e.set_mode("inside")
    e.set_walk(True)
    assert e.on_the_way() and e.journey_j == 1.0
    _, want = e._ray(QPointF(500, 120))
    _click3d(e, QPointF(500, 120))
    live(0.6)
    assert e.walk and e.mode == "inside" and np.allclose(e._view_basis()[1], want, atol=1e-3)
    e.set_walk(False)
    e.set_mode("outside")
    e.reset_view()
    # with 부드러운 움직임 off the wheel steps at once; another view lets the anterior segment go
    motion.set_enabled(False)
    try:
        e.set_walk(True)
        _wheel3d(e, 10)
        assert e.journey_j == pytest.approx(10 * e.WALK_STEP) and not e.moving()
        e.reset_view(animate=False)
        assert not e.walk and not e.journey_on() and e.cut == pytest.approx(0.9)
    finally:
        motion.set_enabled(True)


def test_3d_walk_ring_marks_the_picked_front(app, monkeypatch):
    """The picked anterior segment is ringed — on the rim of the front opening while the eye is cut open,
    on the limbus once it is closed — on screen only, not in a saved picture."""
    from PySide6.QtGui import QColor, QImage, QPainter

    from fundusview.ui import eye_model as em

    e = _eye(app, monkeypatch)
    e.reset_view()

    def ring_at(cut, z):
        e.cut = cut
        img = QImage(e.width(), e.height(), QImage.Format.Format_ARGB32)
        img.fill(QColor(0, 0, 0))
        painter = QPainter(img)
        e._paint_walk_ring(painter, e._camera(e.width() / e.height())[0])
        painter.end()
        r = math.sqrt(1.0 - z * z)
        hits = 0
        for t in np.linspace(0.0, 2 * math.pi, 12, endpoint=False):
            q = _screen(e, (r * math.cos(t), r * math.sin(t), z))
            c = img.pixelColor(int(round(q.x())), int(round(q.y())))
            hits += c.blue() > 150 and c.blue() > c.red() + 60
        return hits

    e.set_walk(True)
    assert ring_at(0.25, 0.25) >= 11                                  # the opening's rim, all round
    assert ring_at(1.0, em.LIMBUS_Z) >= 8                             # the limbus, the side facing the camera
    e._grabbing = True                                                # 화면 저장: without it
    assert e._walk_ring_alpha() == 0.0
    e._grabbing = False
    e.set_walk(False)
    assert e._walk_ring_alpha() == 0.0 and not e._overlay_wanted()


def test_3d_auto_rotate_waits_for_idle_hands(app, live, monkeypatch):
    import time

    e = _eye(app, monkeypatch)
    e.set_auto_rotate(12.0)
    yaw0 = e.yaw
    live(0.5)
    assert e.yaw == yaw0                                                 # just touched: not yet
    e._touched = time.perf_counter() - 10.0                              # left alone for a while
    live(1.0)
    turned = (e.yaw - yaw0) % 360.0
    assert turned == pytest.approx(12.0, rel=0.05)
    e._drag = object()                                                   # a finger on it: it holds still
    held = e.yaw
    live(0.5)
    assert e.yaw == held
    e._drag = None
    e.set_auto_rotate(0.0)
    e._touched = time.perf_counter() - 10.0
    live(0.5)
    assert e.yaw == held and not e._spin.running()


def test_3d_draws_smaller_only_while_moving_on_a_slow_computer(app, monkeypatch):
    e = _eye(app, monkeypatch)
    e._render_ms = 8.0                                                   # a fast frame: always full size
    e._drag = object()
    assert e._pick_scale() == 1.0
    e._render_ms = 60.0                                                  # slow, and moving
    assert e._pick_scale() == 0.5
    e._render_ms = 30.0
    assert e._pick_scale() == 0.65
    e._force_full = True                                                 # a saved picture is sharp
    assert e._pick_scale() == 1.0
    e._drag, e._paint_end = None, 0.0                                    # at rest
    assert e._pick_scale() == 1.0
    e.adaptive = False
    e._drag = object()
    assert e._pick_scale() == 1.0
    e._note_render(10.0, 0.5)                                            # a half-size frame of 10 ms ≈ 40 ms full
    assert math.isclose(e._render_ms, 0.6 * 30.0 + 0.4 * 40.0)


def test_3d_auto_rotate_keeps_the_eye_sharp_on_a_slow_computer(app, live, monkeypatch):
    """0.13.88: 자동 회전 is no motion for the small frames — turning by itself the eye is drawn at full size, and
    after a zoom or a click it is sharpened again though 자동 회전 is on. Before, ``_sharpen`` waited for the spin
    to end, which with 자동 회전 on it never does (it stays on the ticker while it waits for idle hands): on a PC
    where a frame takes more than 22 ms the eye stayed at half size after the wheel or a click, blurred as if
    blown up."""
    import time

    e = _eye(app, monkeypatch)
    e.set_auto_rotate(12.0)
    e._render_ms = 60.0                                                  # a slow frame
    live(0.1)
    e._touched = time.perf_counter() - 10.0                              # left alone: it turns by itself
    live(0.5)
    assert e._spin.running() and e._spin.turning
    e._paint_end = time.perf_counter()                                   # frame after frame …
    assert e._pick_scale() == 1.0                                        # … yet at full size: it is slow enough
    e._drag = object()                                                   # a finger on it: a drag is drawn small
    live(0.05)
    assert not e._spin.turning and e._pick_scale() == 0.5
    e._drag = None
    e._scale = 0.5                                                       # the last frame was small
    e._touched = time.perf_counter()                                     # just let go: the spin waits
    live(0.05)
    assert e._spin.running() and not e._spin.turning
    e._sharpen()
    assert e._force_full and not e._sharp.isActive()                     # sharpened now, not put off
    e._force_full = False
    e._zoom_glide.add(3.0)                                               # the wheel: still gliding — put off
    e._sharpen()
    assert not e._force_full and e._sharp.isActive()
    e._sharp.stop()
    e._zoom_glide.stop()
    e.set_auto_rotate(0.0)
    assert not e._spin.turning


def test_smooth_wheel_scrolls_a_list_in_a_glide(app, live):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QAbstractItemView, QListWidget

    from fundusview.ui import motion

    lw = QListWidget()
    lw.addItems([f"item {i}" for i in range(200)])
    lw.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    lw.resize(200, 300)
    lw.show()
    app.processEvents()
    sw = motion.SmoothWheel(lw, step=100.0)
    bar = lw.verticalScrollBar()
    try:
        _wheel(app, lw.viewport(), QPoint(50, 50), -2)                   # two notches down
        assert bar.value() == 0
        live(0.06)
        assert 0 < bar.value() < 200
        live(1.5)
        assert bar.value() == pytest.approx(200, abs=1)
        _wheel(app, lw.viewport(), QPoint(50, 50), 50)                   # far past the top: stops there
        live(1.5)
        assert bar.value() == 0 and not sw._chase.running()
    finally:
        lw.close()


def test_a_button_held_and_the_wheel_turned_sets_the_depth_not_the_zoom(app):
    """0.13.46: over the 3D eye, the wheel turned with a mouse button held down cuts deeper / closes —
    the eye neither zooms, turns after it nor takes the release for a click."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent, QWheelEvent

    from fundusview.ui.eye3d import EyeView

    e = EyeView()
    e.resize(400, 300)
    got = []
    e.depthWheel.connect(got.append)
    clicks = []
    e._clicked = lambda pos: clicks.append(pos)
    p = QPointF(200, 150)
    L, NoMod = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier

    def wheel(buttons, notches):
        app.sendEvent(e, QWheelEvent(p, e.mapToGlobal(p), QPoint(), QPoint(0, 120 * notches), buttons, NoMod,
                                     Qt.ScrollPhase.NoScrollPhase, False))

    yaw, mag = e.yaw, e.magnification
    app.sendEvent(e, QMouseEvent(QMouseEvent.Type.MouseButtonPress, p, e.mapToGlobal(p), L, L, NoMod))
    wheel(L, 2)
    wheel(L, -1)
    app.sendEvent(e, QMouseEvent(QMouseEvent.Type.MouseMove, p + QPointF(30, 0), e.mapToGlobal(p), L, L, NoMod))
    app.sendEvent(e, QMouseEvent(QMouseEvent.Type.MouseButtonRelease, p, e.mapToGlobal(p), L,
                                 Qt.MouseButton.NoButton, NoMod))
    assert got == [2.0, -1.0] and not clicks
    assert e.yaw == pytest.approx(yaw) and e.magnification == pytest.approx(mag) and not e._fling.running()
    # no button held: the wheel zooms as before
    wheel(Qt.MouseButton.NoButton, 1)
    assert got == [2.0, -1.0] and (e._zoom_glide.running() or e.magnification > mag)
    e.stop_motion()
    # 처음 보기: the eye from the front (정면)
    e.reset_view()
    assert (e.yaw, e.pitch) == (0.0, 0.0)


def test_inside_the_eye_the_right_button_held_shows_the_photo_magnified(app):
    """0.13.46: 내부 보기 — the right button held: a loupe of the photo's own pixels under the mouse
    (it follows the mouse, the wheel sets its 배율); let go: it goes. Outside the eye: no loupe."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent, QWheelEvent

    from fundusview.ui import image_view as iv
    from fundusview.ui.eye3d import EyeView

    h = w = 800
    yy, xx = np.mgrid[0:h, 0:w]
    rgb = np.zeros((h, w, 3), np.uint8)
    rgb[..., 0] = (xx * 255 // w).astype(np.uint8)          # red across, green down: where the loupe looks
    rgb[..., 1] = (yy * 255 // h).astype(np.uint8)
    circle = (w / 2, h / 2, w / 2 - 4)
    e = EyeView()
    e.resize(400, 300)
    e.set_image(rgb, None, circle)
    e.set_landmarks("OD", None, None, circle)
    R, NoMod = Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier
    c = QPointF(200, 150)

    def mouse(kind, pos, buttons):
        app.sendEvent(e, QMouseEvent(kind, pos, e.mapToGlobal(pos), R if kind != QMouseEvent.Type.MouseMove
                                     else Qt.MouseButton.NoButton, buttons, NoMod))

    assert not e.loupe_here()                                # (outside: the right button zooms as before)
    e.set_mode("inside")
    assert e.loupe_here()
    px = e.photo_pixel_at(c)
    assert px is not None
    mouse(QMouseEvent.Type.MouseButtonPress, c, R)
    assert e._loupe.isVisible() or not e._loupe.isHidden()
    img = e._loupe.pixmap().toImage()
    mid = img.pixelColor(img.width() // 2 + 3, img.height() // 2 + 3)
    want = rgb[int(round(px[1])), int(round(px[0]))]
    assert abs(mid.red() - int(want[0])) <= 12 and abs(mid.green() - int(want[1])) <= 12
    at = e._loupe.pos()
    mouse(QMouseEvent.Type.MouseMove, c + QPointF(20, 10), R)
    assert e._loupe.pos() == at + QPoint(20, 10)
    mag = iv.LOUPE["mag"]
    app.sendEvent(e, QWheelEvent(c, e.mapToGlobal(c), QPoint(), QPoint(0, 120), R, NoMod,
                                 Qt.ScrollPhase.NoScrollPhase, False))
    assert iv.LOUPE["mag"] > mag
    iv.LOUPE["mag"] = mag
    mouse(QMouseEvent.Type.MouseButtonRelease, c, Qt.MouseButton.NoButton)
    assert e._loupe.isHidden()
