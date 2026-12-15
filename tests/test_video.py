"""동영상 파일 (fundusview/video.py, 0.13.82): frames written in turn, read back the same number."""
import numpy as np
import pytest


def test_a_video_file_is_written_frame_by_frame(tmp_path):
    cv2 = pytest.importorskip("cv2")
    from fundusview.video import VideoFile

    path = tmp_path / "a.mp4"
    with VideoFile(path, 30, (161, 121)) as v:                 # (odd: made even for the codecs)
        for i in range(12):
            v.add(np.full((120, 160, 3), i * 20, np.uint8))
        v.add(np.zeros((90, 200, 3), np.uint8))                  # another size: fitted
    assert v.size == (160, 120) and v.frames == 13 and v.codec
    cap = cv2.VideoCapture(str(path))
    n = 0
    while cap.read()[0]:
        n += 1
    assert n == 13
    with pytest.raises(ValueError):
        VideoFile(tmp_path / "b.mp4", 30, (8, 8))


def test_a_qimage_becomes_bgr():
    pytest.importorskip("PySide6")
    from PySide6.QtGui import QColor, QImage

    from fundusview.video import qimage_bgr

    img = QImage(7, 3, QImage.Format.Format_ARGB32)
    img.fill(QColor(10, 20, 30))
    a = qimage_bgr(img)
    assert a.shape == (3, 7, 3) and tuple(a[1, 3]) == (30, 20, 10)
