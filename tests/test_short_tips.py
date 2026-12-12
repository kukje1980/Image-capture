"""0.13.57: the balloons say the name and the key only, and a right click on the 3D eye puts it back."""
import pytest


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_short_tip_is_the_name_and_its_key():
    from fundusview.ui.toolbars import COMMANDS, PROCESSING, short_tip

    assert short_tip("Detail", "Detail (Ctrl+5) — 사진 한 장을 크게, 오른쪽에 황반과 시신경 유두를 확대해서\n다시 누르면 보던 화면으로") \
        == "Detail (Ctrl+5)"
    assert short_tip("이전", "이전 사진 (PageUp · ←) — 사진 왼쪽 끝의 ◀ 와 같음") == "이전 (PageUp · ←)"
    assert short_tip("선명", "선명하게 (S — 누를 때마다 누적) — ▾ 로 약·강") == "선명 (S)"
    assert short_tip("Red-free", "레드프리 (R) — 녹색 + RNFL 강화 (다시 누르면 컬러)") == "Red-free (R)"
    assert short_tip("❐", "창으로 (F11 — 다시 누르면 화면 전체)") == "❐ (F11)"
    # a key that explains something else, or words in brackets: the name alone
    assert short_tip("병변 핀", "병변 핀 — 클릭한 곳에 핀 (Ctrl+Z: 되돌리기) · 핀을 오른쪽 클릭: 메모") == "병변 핀"
    assert short_tip("R 필터", "적색 성분만 (다시 누르면 컬러)") == "R 필터"
    assert short_tip("C/D", "C/D 비 — ① 드래그 (▾ 면적)") == "C/D"
    assert short_tip("설정", "") == "설정" and short_tip("설정") == "설정"
    # every button: one line, no sentence — at most the name and one bracket
    for spec in COMMANDS + PROCESSING:
        if spec is None:
            continue
        key, label, tip = spec[:3]
        t = short_tip(label, tip)
        assert "\n" not in t and t.startswith(label) and t.count("(") <= 1 and len(t) <= len(label) + 18, (key, t)
        assert "—" not in t and ":" not in t, (key, t)


def test_toolbar_balloons_say_only_the_name_and_key(app, tmp_path, demo_dir):
    """The command and processing toolbars: the balloon is "Detail (Ctrl+5)", the status bar gets nothing,
    and (0.13.61) there is no What's This."""
    from fundusview.config import Settings, WatchFolder
    from fundusview.db import Database
    from fundusview.ui.main_window import MainWindow

    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(demo_dir))], watch_on_startup=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        detail = w.acts["view:all"]
        assert detail.toolTip() == "Detail (Ctrl+5)" and not detail.statusTip()
        assert not detail.whatsThis()
        assert w.acts["view3d"].toolTip() == "3D (Ctrl+3)" and w.acts["fit"].toolTip() == "화면 맞춤"
        assert w.acts["op:sharpen"].toolTip() == "선명 (S)" and w.acts["tool:pin"].toolTip() == "병변 핀"
        for a in w.acts.values():
            assert "\n" not in a.toolTip() and "<br>" not in a.toolTip() and not a.statusTip(), a.text()
            assert not a.whatsThis(), a.text()
        # the 3D eye itself: no balloon, no What's This, no 조작 card (0.13.61)
        assert not w.eye3d.toolTip() and not w.eye3d.whatsThis() and not hasattr(w, "keys3d")
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()


def _mouse(app, e, kind, pos, button, buttons):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QMouseEvent

    app.sendEvent(e, QMouseEvent(kind, pos, e.mapToGlobal(pos), button, buttons, Qt.KeyboardModifier.NoModifier))


def test_3d_right_click_puts_the_eye_back(app, monkeypatch):
    """A right click (no drag) anywhere but on a pin: the start view, as a double click and the 0 key.
    A right drag still zooms, and a right click on a pin still opens that pin's menu."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from fundusview.ui.eye3d import EyeView

    R, NoB = Qt.MouseButton.RightButton, Qt.MouseButton.NoButton
    P, M, Rl = QMouseEvent.Type.MouseButtonPress, QMouseEvent.Type.MouseMove, QMouseEvent.Type.MouseButtonRelease
    e = EyeView()
    e.resize(400, 300)
    c = QPointF(200, 150)

    def turned():
        e.yaw, e.pitch = 40.0, 15.0
        e.dist = e.DIST0 * 0.6
        e._view_changed()

    turned()
    _mouse(app, e, P, c, R, R)
    _mouse(app, e, Rl, c, R, NoB)
    assert (e.yaw, e.pitch, e.dist) == (e.HOME["yaw"], e.HOME["pitch"], e.DIST0)

    turned()                                               # a right drag: zoom, the turn stays
    _mouse(app, e, P, c, R, R)
    _mouse(app, e, M, c + QPointF(0, 30), NoB, R)
    _mouse(app, e, Rl, c + QPointF(0, 30), R, NoB)
    assert (e.yaw, e.pitch) == (40.0, 15.0) and e.dist != e.DIST0 * 0.6

    turned()                                               # on a pin: its menu, the view stays
    opened = []
    e.pinMenu.connect(lambda i, at: opened.append(i))
    monkeypatch.setattr(e, "pin_at", lambda pos: 2)
    _mouse(app, e, P, c, R, R)
    _mouse(app, e, Rl, c, R, NoB)
    assert opened == [2] and (e.yaw, e.pitch) == (40.0, 15.0)
    e.deleteLater()
    app.processEvents()


def test_long_balloons_come_up_as_a_name_only():
    """0.13.61: a balloon of LIMIT letters or more shows its name only (or nothing) — in every window."""
    from fundusview.ui.brief_tips import LIMIT, brief

    assert brief("검사일") == "검사일"
    assert brief("깊이 막대 — 끌어서 안구를 자르는 깊이를 정합니다 (닫힘 = 닫힌 안구, 반대쪽으로 갈수록 깊게) · 막대 위에서 휠로도 조절") \
        == "깊이 막대"
    assert brief("확대 바: 오른쪽으로 끌면 확대, 왼쪽으로 끌면 축소 (화면 가운데를 중심으로)") == "확대 바"
    # no short name at the front, or the button already says it: no balloon
    assert brief("사진의 시신경 유두와 황반을 자동으로 찾아 안구의 제자리에 맞춥니다 (사진을 가져올 때 찾아 둔 것)") == ""
    assert brief("환자 목록 — 환자를 찾아 누르면 그 환자의 사진이 한 화면에 16장씩 나옵니다", "환자 목록") == ""
    assert brief("<b>드래그</b> 회전 · <b>휠</b> 확대") == "드래그 회전 · 휠 확대"
    assert all(len(brief("가" * n + " — " + "나" * 60)) < LIMIT for n in range(1, 60))


def test_the_filter_shows_the_short_name(app, monkeypatch):
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QPushButton, QToolTip

    from fundusview.ui import brief_tips

    brief_tips.install(app)
    shown = []
    monkeypatch.setattr(QToolTip, "showText", lambda pos, text, w=None, *a: shown.append(text))
    b = QPushButton("x")
    b.setToolTip("배율 막대 — 끌어서 확대 · 축소합니다 (화면 가운데를 중심으로) · 막대 위에서 휠로도 조절")
    assert app.sendEvent(b, QHelpEvent(QEvent.Type.ToolTip, QPoint(1, 1), QPoint(1, 1))) is True
    assert shown == ["배율 막대"]
    b.setWhatsThis("긴 설명")
    assert app.sendEvent(b, QHelpEvent(QEvent.Type.WhatsThis, QPoint(1, 1), QPoint(1, 1))) is True
    b.deleteLater()
