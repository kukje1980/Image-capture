"""전체 안저 입체, 보고 있는 화면에서 (0.13.72 — ui/field3d_pane.py): 박리 3D's whole field turned on the photo
itself — Detail's big photo, the photo's cell in Simple · Multi — not in the 녹내장 분석 window."""
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_detach import _whole_photo  # noqa: E402  (a 176° photo, a detachment painted on it or not)

from fundusview import detach  # noqa: E402


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _pump(app, seconds: float = 0.05) -> None:
    t = time.time()
    while time.time() - t < seconds:
        app.processEvents()
        time.sleep(0.005)


def test_the_pane_draws_the_dialogs_own_whole_field_over_its_host(app, monkeypatch):
    """The pane lies over the photo's view, as large as it, and shows what 녹내장 분석's 전체 안저 3D shows: the
    detached retina lifted, 단면, the red–cyan picture — turned with the mouse, flat again with a double click."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from fundusview.ui import field3d_pane as F
    from fundusview.ui.glaucoma_dialog import DiscTab
    from fundusview.ui.image_view import ImageView

    # (the painted detachment is no real one: the finder here is the pale rule the painting was made for)
    monkeypatch.setattr(detach, "suggest", detach.pale_patches)
    photo = _whole_photo(True)
    host = ImageView()
    host.resize(900, 640)
    host.set_rgb(photo.rgb)
    host.show()
    pane = F.Field3DView()
    closed = []
    pane.closed.connect(lambda: closed.append(1))
    made = []

    def make(ph=photo):
        made.append(ph.image_id)
        return ph, "hybrid"

    try:
        pane.attach(host)
        app.processEvents()
        assert pane.parentWidget() is host and pane.host() is host and pane.geometry() == host.rect()
        assert pane.isVisible() and pane.focusPolicy() == Qt.FocusPolicy.NoFocus       # (← → stay the photo's)
        host.resize(1000, 700)
        app.processEvents()
        assert pane.geometry() == host.rect()                    # it follows the photo's view
        pane.set_photo((1, "a", "hybrid"), make)
        assert pane.pending() and not pane.has_picture() and pane.text() == F.MAKING and not made
        pane.flush()                                             # (else: once the photos have stopped changing)
        assert made == [1] and not pane.pending() and pane.found() is True
        text = pane.text()
        assert text.startswith("망막박리 범위 ") and text.endswith("추정 · 참고용")
        assert pane.rock and pane.b_rock.isChecked() and pane._rock.isActive()         # 흔들기, as the window opens
        assert not pane.s_height.isHidden() and pane.s_turn.isHidden()                 # 박리 높이: a detachment to lift

        # the same picture as the window's 전체 안저 3D, turned alike — and the retina is lifted in it
        pane.set_view(-20.0, 12.0)
        assert not pane.rock and not pane.b_rock.isChecked() and not pane._rock.isActive()
        pic = pane.picture()
        tab = DiscTab(photo)
        tab.set_mode("whole")
        tab.set_view(-20.0, 12.0)
        plain = tab.compose()
        tab.sw_rd.setChecked(True)
        assert pic.shape == (768, 768, 3) and np.array_equal(pic, tab.compose())
        assert np.abs(pic.astype(int) - plain.astype(int)).mean() > 0.5
        tab.deleteLater()

        # 박리 높이 · 적청 안경
        pane.set_height(100)
        assert pane.s_height.value() == 20 and np.abs(pane.picture().astype(int) - pic.astype(int)).mean() > 0.1
        pane.set_height(55)
        assert np.array_equal(pane.picture(), pic)
        pane.b_ana.click()
        glasses = pane.picture()
        assert pane.ana and np.abs(glasses[..., 0].astype(int) - glasses[..., 2].astype(int)).mean() > 1.0
        pane.b_ana.click()
        assert not pane.ana and np.array_equal(pane.picture(), pic)

        # 단면: under the field, drawn for the pane's own width — a click puts the cut through that place
        pane.b_section.click()
        eng = pane._engine
        assert pane.section and eng.sw_section.isChecked() and pane.picture().shape == (768 + 260, 768, 3)
        strip = pane._strip
        assert strip is not None and strip.width() == pane.width() and F.STRIP[1] <= strip.height() <= F.STRIP[2]
        assert not pane.s_turn.isHidden() and pane.s_turn.value() * 5 == eng.s_section.value() >= 95   # through the top
        # 0.13.75: the field nearer, the stretch 단면 enlarges in the middle of it (the field never over 단면)
        room = pane.height() - strip.height()
        assert pane.zoom == F.FOCUS_ZOOM and pane._focused
        sec, found = eng.section(), eng.whole_heights()
        from fundusview import disc3d
        px, py = disc3d.project(np.float64([sec["focus"]]), found[0], found[1], *eng._shown, disc3d.WHOLE_PX,
                                perspective=disc3d.VIEW_DIST)[0] + 0.5
        f = pane._frame()
        assert f[0] + px * f[2] == pytest.approx(pane.width() / 2, abs=2) and f[1] + py * f[2] == pytest.approx(room / 2, abs=2)
        assert eng._section_at is not None                       # (through the highest lift, as it was turned on)
        eng.section_reset()
        mid = QPoint(int(f[0] + 384 * f[2]), int(f[1] + 384 * f[2]))
        assert 0 <= mid.y() < room and eng._section_at is None
        QTest.mouseClick(pane, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, mid + QPoint(60, -40))
        assert eng._section_at is not None and pane.angles() == (-20.0, 12.0)   # (a click turns nothing)
        at = eng._section_at
        QTest.mouseClick(pane, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(pane.width() // 2, pane.height() - strip.height() // 2))
        assert eng._section_at == at                             # (on 단면 itself: nothing)
        pane.set_turn(30)
        assert eng.s_section.value() == 30 and pane.s_turn.value() == 6
        pane.b_section.click()
        assert not pane.section and pane._strip is None and pane.picture().shape == (768, 768, 3)
        assert pane.zoom == 1.0 and not pane._focused            # (the field as it was before 단면)

        # the mouse: a drag turns · the wheel brings it nearer · a right click: the first view · a double click: flat
        f = pane._frame()
        mid = QPoint(int(f[0] + 384 * f[2]), int(f[1] + 384 * f[2]))
        QTest.mousePress(pane, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, mid)
        for dx in (20, 40, 60):
            QTest.mouseMove(pane, mid + QPoint(dx, -dx // 2))
        QTest.mouseRelease(pane, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, mid + QPoint(60, -30))
        yaw, pitch = pane.angles()
        assert yaw > -20.0 + 5 and pitch > 12.0 + 2 and pane.view == (yaw, pitch)
        assert not np.array_equal(pane.picture(), pic)
        wheel = QWheelEvent(QPointF(mid), QPointF(pane.mapToGlobal(mid)), QPoint(0, 0), QPoint(0, 240),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        before = pane.to_picture(mid.x(), mid.y())
        QApplication.sendEvent(pane, wheel)
        assert pane.zoom == pytest.approx(F.ZOOM_STEP ** 2) and pane._frame()[2] > f[2]
        assert pane.to_picture(mid.x(), mid.y()) == pytest.approx(before, abs=0.01)     # the place under the cursor stays
        QTest.mouseClick(pane, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, mid)
        assert pane.zoom == 1.0 and pane.angles() == pytest.approx(pane._first) and not pane.rock
        pane.b_rock.click()                                      # 흔들기 again
        assert pane.rock and pane._rock.isActive()
        a0 = pane.angles()
        time.sleep(0.2)
        pane._swing()
        assert pane.angles() != a0
        assert not closed
        QTest.mouseDClick(pane, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, mid)
        QTest.keyClick(host, Qt.Key.Key_Escape)
        pane.b_close.click()
        assert len(closed) == 3

        # the photo as the screen shows it is what is laid on the surface — the same engine, only the picture cut again
        green = photo.rgb.copy()
        green[..., 0] = 0
        green[..., 2] = 0
        small = np.ascontiguousarray(green[::2, ::2])            # (a cell shows a smaller copy)
        pane.set_view(0.0, 0.0)
        whole = pane.picture()
        pane.set_photo((1, "a", "hybrid"), make, small)
        assert pane.pending()
        seen = pane.picture()
        assert made == [1] and pane._engine is eng and len(pane._engines) == 1
        assert seen[..., 0].max() < 40 and seen[..., 2].max() < 40 and seen[..., 1].max() > 100
        lit = (whole.sum(axis=2) > 60) & (seen.sum(axis=2) > 20)
        assert lit.mean() > 0.3 and np.abs(seen[..., 1][lit].astype(int) - whole[..., 1][lit].astype(int)).mean() < 12
        pane.set_photo((1, "a", "hybrid"), make, small)
        assert not pane.pending()                                # (as it is: nothing to do)
        pane.set_photo((1, "a", "hybrid"), make, None)
        assert np.array_equal(pane.picture(), whole)             # the photo as taken again

        # another photo: its own engine, once the photos stop changing — the one before is kept, there and back
        other = _whole_photo(False)
        other.image_id = 2
        pane.set_photo((2, "a", "hybrid"), lambda: make(other))
        assert pane.pending() and not pane.has_picture() and pane._engine is None
        pane.flush()
        assert made == [1, 2] and pane._engine is not eng and pane._engine.photo is other
        assert pane.found() is False and "찾지 못했습니다" in pane.text() and pane.s_height.isHidden()
        assert pane._engine.yaw == 0.0 and not pane._engine.sw_auto.isChecked()        # (turned as the one before was left)
        pane.set_photo((1, "a", "hybrid"), make)
        pane.flush()
        assert made == [1, 2] and pane._engine is eng and pane.found() is True
        pane.set_photo((3, "a", "hybrid"), lambda: make(other))
        pane.flush()
        assert len(pane._engines) == F.ENGINES_KEPT == 2 and (2, "a", "hybrid") not in pane._engines

        pane.detach()
        assert pane.host() is None and pane.parentWidget() is None and not pane.isVisible()
        assert not pane._rock.isActive() and not pane.pending()
        pane.clear()
        assert not pane._engines and not pane.has_picture()
    finally:
        pane.detach()
        pane.clear()
        pane.deleteLater()
        host.deleteLater()


def test_the_whole_field_is_turned_on_the_screen_being_looked_at(tmp_path):
    """박리 3D → 전체 안저 입체: on Detail's big photo, on the selected cell of Simple, Detail first from any other
    page — it follows the photo and its processing, and the button again (✕ · another page) shows the flat photo."""
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.demo import write_demo_folder
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.resize(1400, 900)
        w.show()
        folder = tmp_path / "demo"
        write_demo_folder(folder)
        w.service.import_paths([str(folder / "RetiCam")])

        def both_eyes_in() -> bool:
            return any({r["laterality"] for r in db.images_for_patient(p["id"]) if r["circle_r"] and r["disc_x"]
                        is not None} >= {"OD", "OS"} for p in db.list_patients())

        t = time.time()
        while time.time() - t < 60 and not both_eyes_in():
            app.processEvents()
            time.sleep(0.02)
        _pump(app, 1.0)
        ref = next(p["id"] for p in db.list_patients()
                   if {r["laterality"] for r in db.images_for_patient(p["id"])} >= {"OD", "OS"})
        rows = [r for r in db.images_for_patient(ref) if r["circle_r"] and r["disc_x"] is not None]
        row = rows[0]
        # a detachment drawn by hand on the 3D tab, kept with the first photo
        rgb = w._load(row)
        geo = w._disc_source(row, rgb).geometry
        g = detach.grid(rgb, (geo.cx, geo.cy, geo.r), math.degrees(geo.tmax), (row["disc_x"], row["disc_y"]), None)
        blob = np.zeros(g.shape, np.float32)
        for k in range(9):
            for j in range(4):
                detach.brush(blob, g, (g.cx + (0.12 * k - 0.5) * g.R) * g.step, (g.cy - (0.35 + 0.12 * j) * g.R) * g.step)
        db.update_image(row["id"], meta_json=json.dumps(detach.to_meta(json.loads(row["meta_json"] or "{}"), blob, [])))
        w._select_patient_ref(ref)
        w.patient_list.hide()
        w.open_large(rows[1]["id"])
        w.open_large(row["id"])
        _pump(app, 0.3)
        act = w.acts["rd3d"]
        assert w._tab() == "all" and w._field3d is None and not w._field3d_on

        # Detail: over the big photo — the photo list, the tools and ◀ ▶ stay
        act.trigger()
        pane = w._field3d
        assert w._field3d_on and act.isChecked() and "전체 안저 입체" in w.lbl_status.text()
        assert pane.host() is w.view2d and pane.geometry() == w.view2d.rect() and pane._nav is w.nav2d
        assert w._tab() == "all" and not w.thumbs.isHidden()
        pane.flush()
        eng = pane._engine
        assert eng.photo.image_id == row["id"] and pane.found() is True and pane.text().startswith("망막박리 범위 ")
        assert w._field3d_shown() and w._rendered().width() == 768       # 복사 · 저장 · 인쇄: the turned picture
        w._save_view_record()
        assert "환자 기록에 사진으로 저장하지 않습니다" in w.lbl_status.text()
        # its processing: laid on the same surface (nothing worked out again)
        w._on_action("chan:redfree")
        app.processEvents()
        assert pane.pending() or pane._laid is w.view2d._rgb
        seen = pane.picture()
        assert pane._engine is eng and pane._laid is w.view2d._rgb and len(pane._engines) == 1
        lit = seen.sum(axis=2) > 60
        assert np.abs(seen[..., 0][lit].astype(int) - seen[..., 2][lit].astype(int)).mean() < 2     # (grey)
        w._on_action("chan:redfree")
        # another photo of the list (→ · a click): turned in its turn — no detachment on that one
        w.open_large(rows[1]["id"])
        assert w.current["id"] == rows[1]["id"] and w._tab() == "all" and w._field3d_on and pane.host() is w.view2d
        assert pane.pending() and not pane.has_picture()          # (worked out once the photos stop changing)
        pane.flush()
        assert pane._engine.photo.image_id == rows[1]["id"] and pane.found() is False
        assert "찾지 못했습니다" in pane.text()
        w.open_large(row["id"])
        pane.flush()
        assert pane._engine is eng                                # (there and back: kept)
        # ✕: the flat photo — and the button is no longer lit
        pane.b_close.click()
        assert not w._field3d_on and pane.host() is None and not act.isChecked() and not w._field3d_shown()
        assert w._rendered().width() == w.view2d._rgb.shape[1]

        # Simple: on the selected photo's cell (its title stays over it) — another cell chosen, on that one
        w._on_action("view:simple")
        _pump(app, 0.3)
        assert w._tab() == "multi"
        cells = [c for c in w.multi.cells if c.isVisible() and c.image_id is not None]
        assert len(cells) == 2
        mine = next(c for c in cells if c.image_id == w.current["id"])
        act.trigger()
        assert w._tab() == "multi" and w._field3d_on and pane.host() is mine.view and pane._nav is mine.nav
        assert pane.geometry() == mine.view.rect() and mine.label.isVisible()
        kids = mine.view.children()
        assert kids.index(mine.label) > kids.index(pane)          # (the cell's title over the turned field)
        pane.flush()
        assert pane._engine.photo.image_id == mine.image_id and pane.picture().shape == (768, 768, 3)
        other = next(c for c in cells if c is not mine)
        w._select_from_multi(other.image_id)
        app.processEvents()
        assert w.current["id"] == other.image_id and pane.host() is other.view
        pane.flush()
        assert pane._engine.photo.image_id == other.image_id
        # another page: off the photo
        w._on_action("view:all")
        _pump(app, 0.3)
        assert w._tab() == "all" and not w._field3d_on and pane.host() is None and not act.isChecked()

        # from a page that shows no large photo (16장 보기): Detail first
        w._go("grid")
        _pump(app, 0.3)
        assert w._tab() == "grid"
        w.open_rd3d("whole")
        assert w._tab() == "all" and w._field3d_on and pane.host() is w.view2d
        w.open_rd3d("whole")                                      # (▾ → the same way again: it stays)
        assert w._field3d_on
        act.trigger()                                             # the button again: flat
        assert not w._field3d_on and "평면" in w.lbl_status.text()

        # a photo with no fundus field to turn: said, not on
        db.update_image(w.current["id"], modality="anterior")
        w.current = db.get_image(w.current["id"])
        act.trigger()
        assert not w._field3d_on and not act.isChecked() and "입체로 볼 수 없습니다" in w.lbl_status.text()
        _pump(app, 0.4)                                           # (what the page changes left to do, before it closes)
    finally:
        w.close()
        w.deleteLater()
        db.close()
