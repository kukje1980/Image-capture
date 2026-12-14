"""0.13.36: the waits and repeated work taken out stay out, and what they hid stays fixed."""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PIL import Image

from fundusview import importer as importer_mod
from fundusview.config import Settings, WatchFolder
from fundusview.db import Database
from fundusview.extract import normalize
from fundusview.importer import Importer, wait_until_stable
from fundusview.models import PatientAssign
from fundusview.watcher import ImportService


def _photo(path, seed=0):
    rgb = np.full((240, 240, 3), [120, 60, 30], np.uint8)
    rgb[100:130, 150:180] = [220, 200, 140]
    rgb[0, 0, 0] = seed
    Image.fromarray(rgb).save(path)
    return path


def test_seen_photo_is_answered_without_the_wait(tmp_path, monkeypatch):
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.05)
    db = Database(tmp_path / "lib" / "fundus.db")
    imp = Importer(db, s)
    src = _photo(tmp_path / "a.png")
    folder = WatchFolder(path=str(tmp_path))
    assert imp.import_file(src, folder).status == "imported"
    waits = []
    monkeypatch.setattr(importer_mod, "wait_until_stable", lambda *a, **k: waits.append(a) or True)
    assert imp.import_file(src, folder).status == "skipped"
    assert waits == []                                   # (noticed again: no wait)
    assert imp.import_file(src, folder, force=True).status in ("duplicate", "imported", "skipped")
    assert len(waits) == 1                               # (asked for again: looked at as a new file)
    db.close()


def test_old_file_is_stable_in_a_moment(tmp_path):
    src = _photo(tmp_path / "old.png")
    old = time.time() - 600
    os.utime(src, (old, old))
    t = time.monotonic()
    assert wait_until_stable(src, 1.5)
    assert time.monotonic() - t < 0.24                   # (was 0.25 s and more: a whole step slept)


def test_confirmed_import_of_a_queued_photo_keeps_its_patient(tmp_path, monkeypatch):
    db = Database(tmp_path / "library.sqlite")
    service = ImportService(db, Settings(library_dir=str(tmp_path / "lib")))
    try:
        service._stop.set()                              # (the worker takes nothing off the queue)
        service._worker.join(timeout=3)
        assign = PatientAssign("777", "Kim")
        service.enqueue(tmp_path / "n.jpg")
        service.enqueue(tmp_path / "n.jpg")              # seen twice by the watcher: once in the queue
        assert service._q.qsize() == 1
        service.enqueue(tmp_path / "n.jpg", None, True, assign)
        assert service._q.qsize() == 2
        service._q.get()
        assert service._q.get()[2:] == (True, assign)
    finally:
        db.close()


def test_custom_keys_are_swapped_in_one_step():
    try:
        normalize.configure(custom_keys=["PtNo = 환자 ID"])
        before = normalize._CUSTOM_KEYS
        assert before
        normalize.configure(custom_keys=["PtNo = 환자 ID", "Nm = 이름"])
        assert before is not normalize._CUSTOM_KEYS and len(before) == 1   # (the old ones were not emptied)
        assert len(normalize._CUSTOM_KEYS) == 2
    finally:
        normalize.configure()
    assert normalize._CUSTOM_KEYS == {}


def test_patient_list_is_read_from_the_index(tmp_path):
    db = Database(tmp_path / "fundus.db")
    plan = " ".join(r["detail"] for r in db._all(
        "EXPLAIN QUERY PLAN SELECT p.*, COUNT(i.id), MAX(i.exam_date), COUNT(DISTINCT i.exam_date)"
        " FROM patients p LEFT JOIN images i ON i.patient_ref = p.id GROUP BY p.id"
        " ORDER BY COALESCE(MAX(i.imported_at), p.updated_at) DESC"))
    assert "COVERING INDEX ix_images_patient_list" in plan
    db.close()


def test_pixmap_is_the_same_picture_and_shared(tmp_path):
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from fundusview.ui.image_view import ImageView, to_pixmap
    rng = np.random.default_rng(3)
    for shape in ((40, 60, 3), (600, 601, 3), (700, 500, 4)):
        rgb = rng.integers(0, 256, shape, dtype=np.uint8)
        plain = np.ascontiguousarray(rgb[..., :3])
        want = QPixmap.fromImage(QImage(plain.data, shape[1], shape[0], 3 * shape[1], QImage.Format.Format_RGB888))
        assert to_pixmap(rgb).toImage() == want.toImage()
    a, b = ImageView(), ImageView()
    rgb = rng.integers(0, 256, (600, 800, 3), dtype=np.uint8)
    a.set_rgb(rgb)
    b.set_rgb(rgb, pixmap=a.pixmap())
    assert b.pixmap().cacheKey() == a.pixmap().cacheKey()             # one pixmap, two views
    other = rng.integers(0, 256, (300, 400, 3), dtype=np.uint8)
    b.set_rgb(other, pixmap=a.pixmap())                               # (not this picture's: its own)
    assert (b.pixmap().width(), b.pixmap().height()) == (400, 300)
    del app


def test_downscale_is_the_size_pillow_gives():
    from fundusview import imaging
    rng = np.random.default_rng(5)
    for h, w, side in ((2400, 1800, 320), (1801, 2999, 500), (3000, 3000, 640), (900, 2000, 96)):
        rgb = rng.integers(0, 256, (h, w, 3), dtype=np.uint8)
        img = Image.fromarray(rgb)
        img.thumbnail((side, side), Image.Resampling.BILINEAR)
        small = imaging.downscale(rgb, side)
        assert small.shape == (img.height, img.width, 3) and small.dtype == np.uint8
        assert abs(float(small.mean()) - float(rgb.mean())) < 1.0
    same = rng.integers(0, 256, (100, 80, 3), dtype=np.uint8)
    assert imaging.downscale(same, 200) is same


def test_static_page_files_are_not_sent_again(tmp_path):
    import urllib.error
    import urllib.request
    from fundusview import share
    settings = Settings(library_dir=str(tmp_path / "lib"), share_key="비밀 1234")
    db = Database(settings.library / "fundus.db")
    server = share.ShareServer(db, settings, Importer(db, settings), port=0)
    server.start()
    try:
        url = f"http://127.0.0.1:{server.port}/web/app.js"
        first = urllib.request.urlopen(url)
        tag, body = first.headers["ETag"], first.read()
        assert tag and body and first.headers["Cache-Control"] == "no-cache"
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(url, headers={"If-None-Match": tag}))
        assert e.value.code == 304 and e.value.read() == b""
        again = urllib.request.urlopen(urllib.request.Request(url, headers={"If-None-Match": '"other"'}))
        assert again.read() == body
    finally:
        server.stop()
        db.close()


def test_a_removed_photo_leaves_nothing_for_the_next_one_with_its_number(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])
    from fundusview.models import ExtractedMeta
    from fundusview.ui.main_window import MainWindow
    monkeypatch.setattr(MainWindow, "_startup", lambda self: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    db = Database(tmp_path / "lib" / "fundus.db")
    ref = db.upsert_patient(ExtractedMeta(patient_id="SYNTHETIC-A", name="Synthetic A"))

    def add(name, colour):
        rgb = np.full((200, 200, 3), colour, np.uint8)
        rgb[80:120, 110:150] = [210, 190, 130]
        path = tmp_path / name
        Image.fromarray(rgb).save(path)
        return db.insert_image(patient_ref=ref, exam_date="2026-10-22", exam_time="12:00:00", modality="color",
                               profile="generic", fov_deg=45, fov_type="external", projection="perspective",
                               width=200, height=200, circle_cx=100, circle_cy=100, circle_r=98, disc_x=140,
                               disc_y=100, fovea_x=100, fovea_y=100, meta_json={}, file_path=str(path),
                               original_path=str(path), sha256=name, laterality="OD"), rgb

    first, _ = add("first.png", [100, 60, 30])
    settings = Settings(library_dir=str(tmp_path / "lib"), watch_on_startup=False, rescan_seconds=0,
                        auto_detect=False, ui_version=MainWindow.UI_VERSION)
    w = MainWindow(settings, db)
    try:
        w.open_patient(ref)
        w.open_large(first)
        w._on_action("chan:redfree", True)
        app.processEvents()
        w._apply_adjust()
        assert any(k[0][1] == first for k in w._prepared_cache)
        w._pin_undo[first] = [[]]
        w._remove_image(first)
        assert not any(k[0][1] == first for k in w._prepared_cache) and first not in w._cache
        assert first not in w._pin_undo and not any(k[0] == first for k in w._proc_cache)
        second, rgb = add("second.png", [30, 90, 160])
        assert second == first                               # (the number is given out again)
        w.refresh_patients()
        w._fill_thumbs()
        w.open_large(second)
        w._apply_adjust()
        from fundusview import imaging
        assert np.array_equal(w.view2d._rgb, imaging.channel_image(rgb, "redfree"))
    finally:
        w.close()


# -- 0.13.80: what a limit test of the web viewer found ------------------------------------------------------
# (a library of 20 000 patients and 12 · 24 · 48-megapixel photos, up to 64 browsers at once)
def _pillow_median(a, size):
    from PIL import ImageFilter
    return np.asarray(Image.fromarray(a).filter(ImageFilter.MedianFilter(size)))


def _pillow_box(a, radius):
    from PIL import ImageFilter
    return np.asarray(Image.fromarray(a).filter(ImageFilter.BoxBlur(radius)))


@pytest.mark.parametrize("shape", [(1, 1, 3), (2, 9, 3), (7, 5, 3), (31, 17, 3), (300, 401, 3), (99, 100)])
def test_noise_reduction_gives_pillows_pixels_to_the_last_one(shape):
    """노이즈 감소 (중간값 · 평균) is OpenCV now: the very same pixels as Pillow's filters gave — edges, tiny
    pictures, grey ones and a view into a larger array included."""
    from fundusview import imaging
    rng = np.random.default_rng(sum(shape))
    for a in (rng.integers(0, 256, shape, dtype=np.uint8),
              rng.integers(0, 256, (shape[0] * 2, shape[1] * 2) + shape[2:], dtype=np.uint8)[::2, ::2]):
        for size in (3, 5):
            assert np.array_equal(imaging.median(a, size), _pillow_median(a, size)), (shape, size)
        for radius in (1, 2):
            assert np.array_equal(imaging.box_blur(a, radius), _pillow_box(a, radius)), (shape, radius)


def test_noise_reduction_of_a_large_photo_is_pillows_and_takes_no_time():
    """A photo 3000 px or more across gets the 5×5 median (and the 5×5 average): 31 s of a 48-megapixel photo with
    Pillow — every other web page waited for the server meanwhile. The same pixels in a fraction of a second."""
    from fundusview import imaging
    rng = np.random.default_rng(5)
    small = rng.integers(0, 256, (40, 3001, 3), dtype=np.uint8)              # (the long side picks the size)
    assert np.array_equal(imaging.apply_op(small, "denoise"), _pillow_median(small, 5))
    assert np.array_equal(imaging.apply_op(small, "denoise_avg"), _pillow_box(small, 2))
    photo = np.repeat(rng.integers(0, 256, (3000, 1000, 1), dtype=np.uint8), 4, axis=1)[:, :4000]
    photo = np.repeat(photo, 3, axis=2)                                         # 12 megapixels
    t0 = time.perf_counter()
    imaging.apply_op(photo, "denoise")
    imaging.apply_op(photo, "denoise_avg")
    assert time.perf_counter() - t0 < 2.0                                       # (Pillow: about 8 s)


def _server(tmp_path):
    from fundusview import share
    settings = Settings(library_dir=str(tmp_path / "lib"), share_key="비밀 1234")
    db = Database(settings.library / "fundus.db")
    return db, share.ShareServer(db, settings, Importer(db, settings), port=0)


def test_many_connections_at_once_wait_in_line_instead_of_being_dropped(tmp_path):
    """The server's queue of connections not yet taken was Python's 5: a browser opens 6 at once, a few pages more
    went past it — refused (Windows) or tried again only a second later (Linux: 17 of 48 connections at once
    waited more than a second). The server here is not taking any: every connection must still get in line."""
    import socket
    db, server = _server(tmp_path)
    socks, got = [], 0
    try:
        assert server.httpd.request_queue_size >= 64
        for _ in range(40):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.5)
            socks.append(s)
            try:
                s.connect(("127.0.0.1", server.port))
                got += 1
            except OSError:
                pass
        assert got == 40
    finally:
        for s in socks:
            s.close()
        server.httpd.server_close()
        db.close()
