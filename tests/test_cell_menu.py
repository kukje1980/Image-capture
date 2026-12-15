"""Right click on a photo of Simple · Multi: the cell is selected and its menu starts with what the
command toolbar does with the photos on screen — 3D · Montage · Glaucoma · Detail."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_right_click_on_a_cell_offers_3d_montage_glaucoma(tmp_path, demo_dir, import_and_wait, monkeypatch):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtWidgets import QApplication

    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.ui.image_view import ImageView
    from fundusview.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05, rescan_seconds=0,
                 watch_on_startup=False, auto_detect=False)
    db = Database(tmp_path / "lib" / "fundus.db")
    w = MainWindow(s, db)
    try:
        w.show()
        import_and_wait(app, w, [demo_dir])
        w._select_patient_ref(db.find_patient("20260115001")["id"])       # one OD and one OS photo
        w.show_simple()
        app.processEvents()
        assert w._tab() == "multi" and len(w._picks) == 2
        cells = [c for c in w.multi.cells if c.image_id is not None]
        other = next(c for c in cells if c.image_id != w.current["id"])

        menus = []
        monkeypatch.setattr(ImageView, "_popup", lambda self, menu, gpos: menus.append(menu))   # (no waiting)
        other.view._context_menu(QPoint(0, 0), QPointF(5, 5))
        app.processEvents()
        menu = menus[-1]
        assert w.current["id"] == other.image_id and other.selected            # the right click selects it
        acts = {a.text(): a for a in menu.actions() if a.text()}
        texts = list(acts)
        # 0.13.43: the lines of the photo list's menu, each with its small picture — then the large photo's own
        # 0.13.55: Glaucoma… first; no Montage line for an OD | OS on screen (it could only say they are mixed)
        assert texts == ["삭제…", "수정…", "내보내기…", "DICOM 전송 (PACS)…", "다른 환자로 옮기기…", "★ 즐겨찾기",
                         "전체 선택 해제",
                         "Glaucoma…", "3D", "3D — 화면의 사진 2장", "환자 설명", "Report…", "Optic Disc", "Macula", "돋보기"]
        assert all(not a.icon().isNull() for a in acts.values())
        assert texts[:12] == [a.text() for a in w._build_photo_menu(other.image_id).actions() if a.text()]
        assert not w.acts["montage"].isEnabled() and "섞여" in w.acts["montage"].toolTip()
        # 돋보기 ▸ 배율 · 크기: one setting for every photo, kept in the settings when the window closes
        from fundusview.ui import image_view as IV
        loupe = {a.text(): a for a in acts["돋보기"].menu().actions() if a.text() and not a.isSeparator()}
        assert {"2배", "3배", "8배", "작게", "보통", "크게", "아주 크게"} <= set(loupe)
        assert loupe["3배"].isChecked() and loupe["보통"].isChecked()
        loupe["6배"].trigger()
        loupe["크게"].trigger()
        assert (w.view2d.loupe_mag, w.view2d.loupe_size) == (6.0, 360) == (other.view.loupe_mag, other.view.loupe_size)
        assert IV.LOUPE == {"mag": 6.0, "size": 360}

        opened = []
        monkeypatch.setattr(w, "open_montage", lambda *a, **k: opened.append("montage"))
        monkeypatch.setattr(w, "open_glaucoma", lambda *a, **k: opened.append(("glaucoma", k)))
        acts["Glaucoma…"].trigger()
        assert opened == [("glaucoma", {"first_id": other.image_id})]

        acts["3D — 화면의 사진 2장"].trigger()                                   # both on 3D eyes
        app.processEvents()
        assert w._tab() == "3d2" and w.pair3d.image_ids == w._picks
        w._on_action("view3d")                                                 # [3D] again: back
        app.processEvents()
        assert w._tab() == "multi"
        acts["3D"].trigger()
        app.processEvents()
        assert w._tab() == "3d" and w.current["id"] == other.image_id
        w._on_action("view3d")
        app.processEvents()

        # the big photo of Detail: the same menu
        w.open_large(other.image_id)
        app.processEvents()
        w.view2d._context_menu(QPoint(0, 0), QPointF(5, 5))
        big = [a.text() for a in menus[-1].actions() if a.text()]
        assert big[0] == "삭제…" and big[-3:] == ["Optic Disc", "Macula", "돋보기"] and "3D" in big
        assert not any(t in big for t in ("화면에 맞춤", "100% 크기", "마지막 측정 지우기", "미니맵 표시 (확대했을 때)"))
        w.show_simple()
        app.processEvents()

        # the photo list's menu: 녹내장 분석… on every photo — one photo is enough (no ② photo needed), and
        # it is that photo that is analysed (an OD | OS pair on screen is not taken as a pair)
        shown = []
        opened.clear()
        cur, away = w.current["id"], next(i for i in w._picks if i != w.current["id"])
        monkeypatch.setattr(w, "open_glaucoma", lambda *a, **k: opened.append(k))
        def every(menu):                    # (0.13.22: 분석 ▸ · 환자 설명 ▸ · 기타 ▸ sub-menus)
            for x in menu.actions():
                yield x
                if x.menu() is not None:
                    yield from every(x.menu())
        for iid in (cur, away):
            menu = w._build_photo_menu(iid)
            shown.append([x.text() for x in every(menu)])
            next(x for x in every(menu) if x.text() == "Glaucoma…").trigger()        # (0.13.41: its name there)
            assert shown[-1].count("Glaucoma…") == 1 and not any("(" in t and "사진과" in t for t in shown[-1])
        assert not any("스테레오" in t for t in shown[-1] + shown[-2])     # (0.13.41: in the 분석 menu only)
        assert opened == [{"first_id": cur}, {"first_id": away}]
        dlg, why = w._build_glaucoma(first_id=away)       # the window itself: built from that one photo
        assert dlg is not None and why == ""
        geo = dlg.disc.photo.geometry                     # (0.13.56: the field's circle and angle — 전체 안저 3D)
        assert geo is not None and geo.r > 0 and geo.fov_deg
        dlg.deleteLater()
        w.close()                                         # the 돋보기 setting is kept
        assert (s.loupe_mag, s.loupe_size) == (6.0, 360)
    finally:
        w.close()
