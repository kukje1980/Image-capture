"""A video file written frame by frame (0.13.82: 파노라마 3D → 동영상으로 저장 — the 3D eye's 상하 · 좌우 단면 with
their central angles, made frame by frame from the presentation's timeline, not recorded off the screen).

OpenCV writes it (``opencv-python-headless``, already there for the montage). H.264 where this machine's
OpenCV can (Windows: Media Foundation), else MPEG-4 Part 2 — which Windows' own player, VLC and the web
browsers' players open as well."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover - the montage needs it as well
    cv2 = None


def _tries() -> list[tuple[int, str]]:
    if cv2 is None:
        return []
    out = []
    if sys.platform == "win32" and hasattr(cv2, "CAP_MSMF"):
        out.append((cv2.CAP_MSMF, "H264"))
    out += [(cv2.CAP_FFMPEG, "avc1"), (cv2.CAP_FFMPEG, "mp4v"), (cv2.CAP_ANY, "mp4v")]
    return out


class VideoFile:
    """``with VideoFile(path, fps, (w, h)) as v: v.add(bgr)`` — frames of ``h`` × ``w`` × 3 (BGR, uint8);
    another size is fitted (cropped or padded with black). ``codec`` says what it was written with."""

    def __init__(self, path: str | Path, fps: float, size: tuple[int, int]):
        if cv2 is None:
            raise RuntimeError("OpenCV가 없어 동영상을 만들 수 없습니다")
        w, h = int(size[0]) // 2 * 2, int(size[1]) // 2 * 2       # (even: what the codecs take)
        if w < 16 or h < 16:
            raise ValueError("동영상 크기가 너무 작습니다")
        self.path, self.size, self.codec, self.frames = Path(path), (w, h), "", 0
        self._w = None
        for api, fourcc in _tries():
            try:
                wr = cv2.VideoWriter(str(self.path), api, cv2.VideoWriter_fourcc(*fourcc), float(fps), (w, h), True)
            except cv2.error:
                continue
            if wr.isOpened():
                self._w, self.codec = wr, fourcc
                break
            wr.release()
        if self._w is None:
            raise RuntimeError("이 컴퓨터에서 MP4 동영상을 쓸 수 없습니다 (코덱 없음)")

    def add(self, bgr: np.ndarray) -> None:
        w, h = self.size
        if bgr.shape[0] != h or bgr.shape[1] != w:
            out = np.zeros((h, w, 3), np.uint8)
            hh, ww = min(h, bgr.shape[0]), min(w, bgr.shape[1])
            out[:hh, :ww] = bgr[:hh, :ww, :3]
            bgr = out
        self._w.write(np.ascontiguousarray(bgr[..., :3]))
        self.frames += 1

    def close(self) -> None:
        if self._w is not None:
            self._w.release()
            self._w = None

    def __enter__(self) -> "VideoFile":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def qimage_bgr(img) -> np.ndarray:
    """A QImage as a BGR array (a copy)."""
    from PySide6.QtGui import QImage

    img = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    arr = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w * 3].reshape(h, w, 3)
    return arr[..., ::-1].copy()
