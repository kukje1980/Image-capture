"""What the web page of the sharing server (share.py, ``fundusview/web/``) asks of the server beyond the
database: a photo as the viewer shows it, its processing, measurements, pins and marks, the edits of
정보 수정, and photos uploaded from the browser.

The page is the viewer's screen drawn by a browser, so it asks the server for everything the viewer
works out with numpy — the same code (``imaging``, ``measure``, ``pins``, ``photos``, ``edits``) runs
for either, and a photo, a measurement or a pin reads the same on both. What the browser does itself
is drawing: zoom, the tone curve (a 256-entry table, :func:`tone_table` — the same table as
``imaging.tone``), turning and flipping, and the annotations.

Nothing here touches Qt or HTTP: :class:`WebService` is called by the request handler of share.py.
"""
from __future__ import annotations

import io
import math
import os
import re
import shutil
import threading
import time
import uuid
import zlib
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PIL import Image

from . import discpair, edits, imaging, measure, photos, pins, pseudo_af, review
from .config import Settings, WatchFolder, config_dir
from .models import MODALITY_LABELS, PatientAssign, source_label
from .profiles import get_profile

CHANNELS = ("rgb", "red", "green", "blue", "redfree", "af")    # af: 모의 자가형광 (pseudo_af.py, 0.13.58)
COMPOSED = ("montage", "disc", "glaucoma")      # pictures the viewer made: no retina geometry to measure on
EYE_TEXT = {"OD": "OD (우안)", "OS": "OS (좌안)", "OU": "OU"}
RGB_CACHE = 3                                   # full-size photos kept in memory (a 25 MP photo: 75 MB)
OUT_CACHE = 24                                  # rendered pictures kept
FULL_CACHE = 2                                  # … a full-size photo through its processing (close-ups · 유두 3D · view)
CROP_MAX = 4096                                 # a part of a photo (crop): sent at most this long
VIEW_MAX_PX = 4096 * 4096                       # a pane's picture as the viewer draws it (view): at most this many pixels
VIEW_PNG_LEVEL = 1                              # … sent as a PNG (nothing lost): quick to make, a little larger
UPLOAD_TTL = 30 * 60                            # an uploaded photo not imported is dropped after this
UPLOAD_MAX = 400 * 1024 ** 2


def tone_table(brightness: float = 0.0, contrast: float = 1.0, gamma: float = 1.0, invert: bool = False,
               lo: float = 0.0, hi: float = 255.0) -> list[int]:
    """The table ``imaging.tone`` looks every channel up in (the page draws with the same one)."""
    lut = imaging._lut(brightness, contrast, gamma, lo, hi)
    if invert:
        lut = 255 - lut
    return [int(v) for v in lut]


def _jpeg(rgb: np.ndarray, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(rgb)).save(buf, "JPEG", quality=quality, subsampling=0)
    return buf.getvalue()


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _get(row, key):
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def _point(p) -> tuple[float, float]:
    if not isinstance(p, (list, tuple)) or len(p) != 2:
        raise ValueError("point")
    x, y = _num(p[0]), _num(p[1])
    if x is None or y is None:
        raise ValueError("point")
    return x, y


def af_refusal(row, rgb) -> str:
    """Why no 모의 AF can be made of a photo (main_window._af_possible) — "" when it can."""
    if rgb is None:
        return "모의 AF: 보고 있는 사진이 없습니다"
    if not pseudo_af.can_make(rgb, row["modality"]):
        kind = MODALITY_LABELS.get(row["modality"] or "", "") or "흑백 사진"
        return f"모의 AF는 컬러 안저 사진에서만 만듭니다 — 이 사진은 {kind}입니다"
    return ""


def image_path(row) -> str | None:
    """The file a photo is read from: its viewable copy, else the stored file, else the original."""
    path = row["display_path"] or row["file_path"]
    if not path or not os.path.exists(path):
        alt = row["original_path"]
        path = alt if alt and os.path.exists(alt) else None
    return path


class WebService:
    def __init__(self, db, settings: Settings, importer=None):
        self.db = db
        self.settings = settings
        self.importer = importer
        self._lock = threading.RLock()
        self._work = threading.BoundedSemaphore(2)     # at most two photos worked on at once (memory)
        self._rgb: OrderedDict = OrderedDict()          # image id -> (file key, pixels)
        self._out: OrderedDict = OrderedDict()          # (…) -> (jpeg, source size, levels)
        self._full: OrderedDict = OrderedDict()         # (…) -> a photo through its processing, full size
        self._tried: set[int] = set()                   # photos whose macula was looked for already
        self._uploads: dict[str, dict] = {}

    # -- pixels ---------------------------------------------------------------------------------
    @staticmethod
    def _file_key(path: str) -> tuple:
        try:
            st = os.stat(path)
            return path, st.st_size, st.st_mtime
        except OSError:
            return path, 0, 0.0

    def load(self, row) -> np.ndarray | None:
        """A photo's pixels (kept for the next few requests)."""
        path = image_path(row)
        if path is None:
            return None
        key = self._file_key(path)
        with self._lock:
            hit = self._rgb.get(row["id"])
            if hit is not None and hit[0] == key:
                self._rgb.move_to_end(row["id"])
                return hit[1]
        try:
            rgb = imaging.load_rgb(path)
        except Exception:
            return None
        with self._lock:
            self._rgb[row["id"]] = (key, rgb)
            while len(self._rgb) > RGB_CACHE:
                self._rgb.popitem(last=False)
        return rgb

    def _row(self, image_id: int):
        row = self.db.get_image(int(image_id))
        if row is None:
            raise LookupError("image")
        return row

    def processed(self, row, channel: str = "rgb", ops=()) -> np.ndarray:
        """The photo ``row`` through the processing steps ``ops`` and the channel filter, at its own size — what
        :meth:`render` sends at ``max_side`` 0 (as the viewer's big photo before its tones: ``_display_rgb``).
        Kept for the next request (Detail's two close-ups and 유두 3D cut their parts from one)."""
        channel = channel if channel in CHANNELS else "rgb"
        ops = tuple(o for o in ops if o in imaging.OPS)[:12]
        rgb = self.load(row)
        if rgb is None:
            raise LookupError("file")
        if channel == "rgb" and not ops:
            return rgb                              # (the photo itself: nothing to work out, nothing to keep)
        path = image_path(row)
        key = (row["id"], self._file_key(path) if path else None, channel, ops)
        if channel == "af":
            key = key + self._af_key(row)
        with self._lock:
            hit = self._full.get(key)
            if hit is not None:
                self._full.move_to_end(key)
                return hit
        out = self._process(row, rgb, rgb, channel, ops)
        with self._lock:
            self._full[key] = out
            while len(self._full) > FULL_CACHE:
                self._full.popitem(last=False)
        return out

    def _process(self, row, rgb: np.ndarray, src: np.ndarray, channel: str, ops) -> np.ndarray:
        """``src`` (``rgb``, the photo, maybe reduced) through the steps ``ops`` and the channel filter."""
        if channel == "af":
            return self._pseudo_af(row, rgb, imaging.apply_ops(src, ops), (int(rgb.shape[1]), int(rgb.shape[0])))
        return imaging.channel_image(imaging.apply_ops(src, ops), channel)

    @staticmethod
    def _crop_box(crop, size: tuple[int, int]) -> tuple[int, int, int, int] | None:
        """``crop`` (x, y, w, h in the photo's pixels) as whole pixels inside a photo of ``size`` — None: all of it."""
        if crop is None:
            return None
        try:
            x, y, w, h = (float(v) for v in crop)
        except (TypeError, ValueError):
            raise ValueError("crop") from None
        if not all(math.isfinite(v) for v in (x, y, w, h)) or w <= 0 or h <= 0:
            raise ValueError("crop")
        x0, y0 = max(0, int(math.floor(x))), max(0, int(math.floor(y)))
        x1, y1 = min(size[0], int(math.ceil(x + w))), min(size[1], int(math.ceil(y + h)))
        if x1 - x0 < 1 or y1 - y0 < 1:
            raise ValueError("crop")
        return x0, y0, x1 - x0, y1 - y0

    def render(self, image_id: int, channel: str = "rgb", ops=(), max_side: int = 0,
               crop=None) -> tuple[bytes, tuple, dict]:
        """The photo with the processing steps ``ops`` (선명 · 향상 …, in order) and the channel filter
        (R · G · B · Red-free) — as the viewer applies them before the tones — as a JPEG, at most
        ``max_side`` pixels long (0: as large as it is). Returns ``(jpeg, (width, height) of the photo
        itself, levels)``; levels = the auto-contrast window and the histogram of what was drawn.

        ``crop`` (x, y, w, h — the photo's pixels): only that part, cut from the photo at its own size (the
        processing worked out on the whole photo, as the viewer does) — Detail's close-ups, sharp however small
        the big photo was sent; ``levels["crop"]`` is the part sent (inside the photo, whole pixels)."""
        row = self._row(image_id)
        channel = channel if channel in CHANNELS else "rgb"
        ops = tuple(o for o in ops if o in imaging.OPS)[:12]
        max_side = max(0, min(int(max_side or 0), 16384))
        path = image_path(row)
        if path is None:
            raise LookupError("file")
        box = None
        if crop is not None:
            size0 = (int(row["width"] or 0), int(row["height"] or 0))
            if not (size0[0] > 0 and size0[1] > 0):
                rgb0 = self.load(row)
                if rgb0 is None:
                    raise LookupError("file")
                size0 = (int(rgb0.shape[1]), int(rgb0.shape[0]))
            box = self._crop_box(crop, size0)
            max_side = min(max_side or CROP_MAX, CROP_MAX)
        key = (row["id"], self._file_key(path), channel, ops, max_side, box)
        if channel == "af":                     # (the disc or the macula marked again: worked out again)
            key = key + self._af_key(row)
        with self._lock:
            hit = self._out.get(key)
            if hit is not None:
                self._out.move_to_end(key)
                return hit
        with self._work:
            rgb = self.load(row)
            if rgb is None:
                raise LookupError("file")
            size = (int(rgb.shape[1]), int(rgb.shape[0]))
            if box is not None:
                x, y, w, h = self._crop_box(box, size)
                out = np.ascontiguousarray(self.processed(row, channel, ops)[y:y + h, x:x + w])
                if max(w, h) > max_side:
                    out = imaging.shrink(out, max_side / max(w, h))
                levels = {"crop": [x, y, w, h]}
            else:
                src = rgb
                if max_side and max(size) > max_side:
                    src = imaging.shrink(rgb, max_side / max(size))
                out = self._process(row, rgb, src, channel, ops)
                levels = self._levels(out)
            result = (_jpeg(out), size, levels)
        with self._lock:
            self._out[key] = result
            while len(self._out) > OUT_CACHE:
                self._out.popitem(last=False)
        return result

    def view_picture(self, image_id: int, channel: str = "rgb", ops=(), view=None, size=None) -> bytes:
        """뷰어와 같은 화질 (0.13.73): a pane of the web page drawn as the viewer draws its photo — the photo through its
        processing at its own size (:meth:`processed`, as the viewer's big photo before its tones) drawn into a
        picture of ``size`` (w, h) pixels through ``view``: six numbers (a, b, c, d, e, f) taking a point of the
        picture (pixel (i, j) the square from (i, j) to (i + 1, j + 1)) to the photo's, x = a·u + c·v + e,
        y = b·u + d·v + f — every pixel's centre sampled bilinearly, as Qt draws a pixmap with SmoothPixmapTransform
        (ui/image_view.py); black off the photo. A PNG: nothing lost on the way. The page lays the tones on it and
        puts it on the screen pixel for pixel."""
        row = self._row(image_id)
        try:
            a, b, c, d, e, f = (float(v) for v in view)
            w, h = (int(v) for v in size)
        except (TypeError, ValueError):
            raise ValueError("view") from None
        if not all(math.isfinite(v) for v in (a, b, c, d, e, f)) or abs(a * d - b * c) < 1e-12:
            raise ValueError("view")
        if not (0 < w <= 16384 and 0 < h <= 16384 and w * h <= VIEW_MAX_PX):
            raise ValueError("size")
        with self._work:
            rgb = self.processed(row, channel, ops)
            m = np.array([[a, c, 0.5 * (a + c) + e - 0.5], [b, d, 0.5 * (b + d) + f - 0.5]], np.float64)
            out = imaging.warp_affine(np.ascontiguousarray(rgb), m, (w, h))
        buf = io.BytesIO()
        Image.fromarray(np.ascontiguousarray(out[..., :3])).save(buf, "PNG", compress_level=VIEW_PNG_LEVEL)
        return buf.getvalue()

    def render_tag(self, image_id: int, channel: str = "rgb", ops=(), max_side: int = 0, crop=None) -> str:
        """What :meth:`render` would answer, in a few letters (the page's browser keeps the picture under
        it: a photo number given to a new photo — after 삭제 — is another picture, never the old one)."""
        row = self._row(image_id)
        path = image_path(row)
        if path is None:
            raise LookupError("file")
        parts = (row["id"], self._file_key(path), channel, tuple(ops), int(max_side or 0),
                 self._af_key(row) if channel == "af" else (), None if crop is None else tuple(crop))
        return f"{zlib.crc32(repr(parts).encode('utf-8')):08x}-{row['id']:x}"

    @staticmethod
    def _af_key(row) -> tuple:
        """What a photo's 모의 AF is worked out with: its camera and its marks."""
        cam = photos.camera(row)
        _, disc, fovea = photos.marks_of(row)
        return (None if cam is None else (cam.cx, cam.cy, cam.r, cam.fov_deg, cam.fov_type, cam.projection),
                disc, fovea, row["laterality"], photos.by_hand(row, "disc"), row["modality"])

    @staticmethod
    def _pseudo_af(row, full: np.ndarray, src: np.ndarray, size) -> np.ndarray:
        """모의 AF of the photo ``row`` (main_window._pseudo_af): ``src`` is it with its processing steps, maybe
        reduced from ``full`` (``size`` its own size). A photo it cannot be made of: :class:`EditError` with
        the reason, as the viewer's status line says it (the page writes the label 「모의 AF …」 on it)."""
        why = af_refusal(row, full)
        if why:
            raise edits.EditError(why)
        cam = photos.camera(row)
        _, disc, fovea = photos.marks_of(row)
        return pseudo_af.for_photo(src, cam, disc, fovea, size, laterality=row["laterality"],
                                   sure=photos.by_hand(row, "disc"))

    def af_check(self, image_id: int) -> dict:
        """[모의 AF] pressed: can it be made of this photo? ``{"ok": True}`` or ``{"ok": False, "text": why}``."""
        row = self._row(image_id)
        why = af_refusal(row, self.load(row))
        return {"ok": not why, "text": why or ""}

    def forget(self, image_ids) -> None:
        """Everything kept of photos that are gone (삭제 · 휴지통): their number may be given to the next photo
        imported — main_window._forget_photo."""
        gone = {int(i) for i in image_ids}
        with self._lock:
            for i in gone:
                self._rgb.pop(i, None)
            for cache in (self._out, self._full):
                for k in [k for k in cache if k[0] in gone]:
                    del cache[k]
        self._tried.difference_update(gone)

    @staticmethod
    def _levels(rgb: np.ndarray) -> dict:
        """The window 자동대비 stretches (``imaging.tone``) and the histogram (히스토그램 · 레벨)."""
        sample = imaging.luminance(rgb[::4, ::4].astype(np.float32))
        sample = sample[sample > 8]
        lo, hi = 0.0, 255.0
        if sample.size > 100:
            lo, hi = float(np.percentile(sample, 1.0)), float(np.percentile(sample, 99.5))
        return {"auto": [round(lo, 3), round(hi, 3)], "hist": imaging.histogram(rgb).astype(int).tolist()}

    # -- a photo as the screen shows it ------------------------------------------------------------
    def photo(self, image_id: int) -> tuple[dict, bool]:
        """Everything the page shows of a photo besides its pixels. The first time a photo is shown its
        disc and macula may be looked for (as in the viewer): ``changed`` says the library changed."""
        row = self._row(image_id)
        changed = False
        if row["id"] not in self._tried:
            before = (row["disc_x"], row["disc_y"], row["fovea_x"], row["fovea_y"], row["laterality"],
                      row["meta_json"])
            with self._work:
                row, tried = photos.ensure_fovea(self.db, row, self.load)
            if tried:
                self._tried.add(row["id"])
            changed = before != (row["disc_x"], row["disc_y"], row["fovea_x"], row["fovea_y"],
                                 row["laterality"], row["meta_json"])
        return self.describe(row), changed

    def describe(self, row) -> dict:
        meta = photos.meta_of(row)
        src = meta.get("sources", {}) if isinstance(meta.get("sources"), dict) else {}
        prof = get_profile(row["profile"])
        p = self.db.get_patient(row["patient_ref"]) if row["patient_ref"] else None
        circle, disc, fovea = photos.marks_of(row)
        cam = photos.camera(row)
        pin_list = []
        for pin in pins.from_meta(meta):
            w = pins.where(pin.x, pin.y, cam, fovea=fovea, disc=disc, laterality=row["laterality"])
            pin_list.append({"x": pin.x, "y": pin.y, "note": pin.note, "short": w.short, "long": w.long})
        mod = MODALITY_LABELS.get(row["modality"] or "", row["modality"] or "")
        device = row["device"] or prof.name
        fov = f"{row['fov_deg']:g}°" if row["fov_deg"] else ""
        eye = EYE_TEXT.get(row["laterality"] or "", "")
        sources = {k: source_label(v) for k, v in src.items() if isinstance(v, str)}
        name = Path(row["original_path"] or row["file_path"] or "").name
        geo = self._geometry(row) is not None
        return {
            "id": row["id"], "patient_ref": row["patient_ref"],
            "patient": None if p is None else {k: p[k] for k in ("id", "patient_id", "name", "birth_date", "sex",
                                                                 "note")},
            "guess": {k: meta.get(k) for k in ("patient_id", "name", "birth_date", "sex") if meta.get(k)},
            "exam_date": row["exam_date"], "exam_time": row["exam_time"], "laterality": row["laterality"],
            "modality": row["modality"], "modality_label": mod, "device": device,
            "fov_deg": row["fov_deg"] or prof.fov_deg, "fov_type": row["fov_type"] or prof.fov_type,
            "projection": row["projection"] or prof.projection,
            "width": row["width"], "height": row["height"],
            "circle": list(circle) if circle else None, "disc": list(disc) if disc else None,
            "disc_px": self._disc_px(row, disc),
            "fovea": list(fovea) if fovea else None,
            "disc_manual": photos.by_hand(row, "disc"), "fovea_manual": photos.by_hand(row, "fovea"),
            "pins": pin_list, "note": row["note"], "sources": sources, "file_name": name,
            "measurable": geo, "derived": "derived_from" in meta,
            "info": "  ·  ".join(x for x in (eye or "눈 미상", mod, device, fov,
                                             f"{row['width']}×{row['height']}" if row["width"] else "") if x),
        }

    @staticmethod
    def _disc_px(row, disc) -> float | None:
        """The optic disc's expected diameter (px) at ``disc`` (discpair.disc_diameter_px — main_window._disc_hit,
        유두 3D's square): by the photo's projection where its image circle is known."""
        if not disc:
            return None
        prof = get_profile(row["profile"])
        geo = None
        if row["circle_r"]:
            geo = measure.Geometry(row["circle_cx"], row["circle_cy"], row["circle_r"],
                                   fov_deg=row["fov_deg"] or prof.fov_deg, fov_type=row["fov_type"] or prof.fov_type,
                                   projection=row["projection"] or prof.projection, viewpoint=prof.viewpoint,
                                   radial_c=prof.radial_c)
        size = (int(row["width"] or 0), int(row["height"] or 0))
        try:
            return round(float(discpair.disc_diameter_px(geo, disc, size if size[0] > 0 and size[1] > 0 else None)), 2)
        except (ValueError, ZeroDivisionError):
            return None

    # -- measurements -------------------------------------------------------------------------------
    def _geometry(self, row) -> measure.Geometry | None:
        """The eye geometry the length tool measures with (none on a sheet the viewer made, or without
        an image circle)."""
        if not row["circle_r"] or (row["modality"] or "") in COMPOSED:
            return None
        prof = get_profile(row["profile"])
        return measure.Geometry(row["circle_cx"], row["circle_cy"], row["circle_r"],
                                fov_deg=row["fov_deg"] or prof.fov_deg, fov_type=row["fov_type"] or prof.fov_type,
                                projection=row["projection"] or prof.projection, viewpoint=prof.viewpoint,
                                radial_c=prof.radial_c)

    def measure(self, image_id: int, kind: str, points) -> dict:
        """길이 · 각도 · 면적 as the viewer writes them."""
        row = self._row(image_id)
        pts = [_point(p) for p in (points or [])][:64]
        if kind == "length" and len(pts) == 2:
            return {"text": measure.describe_length(pts[0], pts[1], self._geometry(row))}
        if kind == "angle" and len(pts) == 3:
            return {"text": f"각도 {measure.angle_deg(*pts):.1f}°"}
        if kind == "area" and len(pts) >= 3:
            return {"text": f"면적 {measure.polygon_area(pts):.0f} px²", "area": measure.polygon_area(pts)}
        if kind == "where" and len(pts) == 1:
            _, disc, fovea = photos.marks_of(row)
            w = pins.where(*pts[0], photos.camera(row), fovea=fovea, disc=disc, laterality=row["laterality"])
            return {"text": w.long, "short": w.short}
        raise ValueError(kind)

    # -- pins and marks ----------------------------------------------------------------------------
    def set_pins(self, image_id: int, items) -> dict:
        """The photo's pins, all of them as they are now (the page adds, notes and takes away)."""
        row = self._row(image_id)
        new = []
        for d in (items or [])[:pins.MAX_PINS]:
            if not isinstance(d, dict):
                continue
            x, y = _num(d.get("x")), _num(d.get("y"))
            if x is None or y is None:
                continue
            new.append(pins.Pin(x, y, str(d.get("note") or "")[:pins.NOTE_MAX]))
        meta = pins.to_meta(photos.meta_of(row), new)
        self.db.update_image(row["id"], meta_json=meta)
        return self.describe(self.db.get_image(row["id"]))

    def mark(self, image_id: int, what: str, point=None) -> dict:
        """황반 · 유두 지정 (``point``), or 다시 찾기 (``what`` = "redetect")."""
        row = self._row(image_id)
        with self._work:
            if what == "disc":
                row = photos.set_disc(self.db, row["id"], *_point(point), self.load)
            elif what == "fovea":
                row = photos.set_fovea(self.db, row["id"], *_point(point))
            elif what == "redetect":
                row = photos.redetect(self.db, row["id"], self.load)
            elif what == "reanalyse":
                row = photos.redetect(self.db, row["id"], self.load, circle_too=True)
            else:
                raise ValueError(what)
        self._tried.add(row["id"])
        return self.describe(row)

    # -- patients and exams -------------------------------------------------------------------------
    def patients(self, start: str | None = None, end: str | None = None) -> dict:
        """The patient list (환자 목록 창): every patient with its counts, the 미분류 row, and — with a
        검사일 기간 — which patients were photographed then (the page searches and sorts)."""
        rows = [{k: r[k] for k in ("id", "patient_id", "name", "birth_date", "sex", "note", "n_images",
                                    "last_exam", "n_exams")} for r in self.db.list_patients()]
        un = self.db.unassigned_summary()
        out = {"patients": rows, "unassigned": {k: un[k] for k in ("n_images", "n_exams", "last_exam")}}
        if start and end:
            seen = self.db.patients_examined(min(start, end), max(start, end))
            out["examined"] = [r for r in seen]
        return out

    def exams(self, ref: int | None) -> list[dict]:
        """검사 목록 of a patient (None: 미분류): per exam date, newest first, its photos as the screen lists them."""
        rows = self.db.images_for_patient(ref)
        out = []
        for d, group in review.exams(rows):
            eyes = {r["laterality"] for r in group}
            out.append({
                "date": d, "eyes": " · ".join(e for e in ("OD", "OS", "OU") if e in eyes) or "—",
                "summary": review.summary(group),
                "od": (review.eye_photo(group, "OD") or {"id": None})["id"],
                "os": (review.eye_photo(group, "OS") or {"id": None})["id"],
                "photos": [self.thumb(r) for r in group],
            })
        return out

    @staticmethod
    def thumb(row) -> dict:
        return {"id": row["id"], "exam_date": row["exam_date"], "exam_time": row["exam_time"],
                "laterality": row["laterality"], "modality": row["modality"],
                "modality_label": MODALITY_LABELS.get(row["modality"] or "", row["modality"] or ""),
                "fov_deg": row["fov_deg"], "note": row["note"], "width": row["width"], "height": row["height"],
                "starred": bool(_get(row, "starred"))}

    def edit_image(self, image_id: int, values: dict) -> dict:
        self._row(image_id)
        allowed = ("patient_id", "name", "birth_date", "sex", "exam_date", "exam_time", "laterality",
                   "modality", "note")
        ref = edits.edit_image(self.db, int(image_id), **{k: values.get(k) for k in allowed if k in values})
        return {"patient_ref": ref, "photo": self.describe(self.db.get_image(int(image_id)))}

    def edit_patient(self, ref: int, values: dict) -> dict:
        allowed = ("patient_id", "name", "birth_date", "sex", "note")
        try:
            merged = edits.edit_patient(self.db, int(ref), **{k: values.get(k) for k in allowed},
                                        merge=bool(values.get("merge")))
        except edits.PatientConflict as exc:
            return {"conflict": {"id": exc.other["id"], "patient_id": exc.other["patient_id"],
                                 "name": exc.other["name"]}}
        return {"merged_into": merged}

    # -- 사진 가져오기 from the browser ----------------------------------------------------------------
    def _sweep_uploads(self) -> None:
        now = time.time()
        with self._lock:
            old = [t for t, u in self._uploads.items() if now - u["at"] > UPLOAD_TTL]
            for t in old:
                shutil.rmtree(self._uploads.pop(t)["root"], ignore_errors=True)

    def upload(self, name: str, data: bytes) -> dict:
        """A photo sent by the browser, kept until it is imported (:meth:`import_upload`): what it says —
        the patient, the exam, the eye — read the way 사진 가져오기 reads a file (환자 정보 확인)."""
        from .extract import extract_metadata, is_dicom
        from .importer import MANUAL_PARENT_LEVELS, configure_reading, describe_error, is_candidate, sha256_of

        self._sweep_uploads()
        if len(data) > UPLOAD_MAX:
            raise ValueError("too large")
        parts = [p for p in re.split(r"[\\/]+", name or "") if p not in ("", ".", "..")]
        parts = [re.sub(r'[<>:"|?*\x00-\x1f]', "_", p) for p in parts][-(MANUAL_PARENT_LEVELS + 1):] or ["image"]
        token = uuid.uuid4().hex
        root = config_dir() / "uploads" / token
        path = root.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        item = {"token": token, "name": "/".join(parts), "status": "new", "message": ""}
        try:
            if not data:
                item.update(status="error", message="빈 파일")
            elif not is_candidate(path):
                item.update(status="error", message="사진 파일이 아닙니다")
            else:
                configure_reading(self.settings)
                dup = self.db.image_by_sha(sha256_of(path))
                if dup is None and not is_dicom(path):
                    with Image.open(path) as img:         # the header only: is it a picture at all?
                        img.size
                # read as the import will read it: the folders sent along (a folder picked in the browser)
                # are the folder names of a watched folder rooted at the upload
                meta, profile = extract_metadata(path, "auto", watch_root=root,
                                                 custom_patterns=self.settings.custom_filename_patterns)
                item["meta"] = {k: getattr(meta, k) for k in ("patient_id", "name", "birth_date", "sex", "exam_date",
                                                              "exam_time", "laterality", "modality")}
                item["sources"] = {k: source_label(v) for k, v in meta.sources.items()}
                item["profile"] = profile.name
                if dup is not None:
                    item.update(status="duplicate", message="이미 가져온 사진", image_id=dup["id"],
                                patient_ref=dup["patient_ref"])
        except Exception as exc:
            item.update(status="error", message=describe_error(exc)[:200])
        if item["status"] == "error":
            shutil.rmtree(root, ignore_errors=True)
        else:
            with self._lock:
                self._uploads[token] = {"at": time.time(), "root": root, "path": path, "name": item["name"]}
        return item

    def import_upload(self, token: str, assign: dict | None) -> dict:
        """Import an uploaded photo — with ``assign``, as the patient confirmed in the browser."""
        with self._lock:
            up = self._uploads.pop(str(token), None)
        if up is None:
            raise LookupError("upload")
        a = None
        if isinstance(assign, dict) and str(assign.get("patient_id") or "").strip():
            a = PatientAssign(**{k: (str(assign[k]).strip() if assign.get(k) not in (None, "") else None)
                                 for k in ("patient_id", "name", "birth_date", "sex")})
            if a.birth_date:
                from .extract.normalize import norm_date
                a.birth_date = norm_date(a.birth_date) or None
        try:
            if self.importer is None:
                raise LookupError("importer")
            res = self.importer.import_file(up["path"], WatchFolder(path=str(up["root"])), force=True, wait=False,
                                            assign=a)
        finally:
            shutil.rmtree(up["root"], ignore_errors=True)
        return {"status": res.status, "message": res.message, "image_id": res.image_id,
                "patient_ref": res.patient_ref, "name": up["name"]}

    def drop_upload(self, token: str) -> None:
        with self._lock:
            up = self._uploads.pop(str(token), None)
        if up is not None:
            shutil.rmtree(up["root"], ignore_errors=True)

    def close(self) -> None:
        with self._lock:
            tokens = list(self._uploads)
        for t in tokens:
            self.drop_upload(t)
