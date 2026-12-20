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

from . import diseasenet, discpair, edits, imaging, lesions, measure, photos, pins, pseudo_af, review
from .config import Settings, WatchFolder, config_dir
from .models import MODALITY_LABELS, PatientAssign, source_label
from .profiles import get_profile

CHANNELS = ("rgb", "red", "green", "blue", "redfree", "af")    # af: 모의 자가형광 (pseudo_af.py, 0.13.58)
COMPOSED = ("montage", "disc", "glaucoma")      # pictures the viewer made: no retina geometry to measure on
EYE_TEXT = {"OD": "OD (우안)", "OS": "OS (좌안)", "OU": "OU"}
# What is kept in memory for the next requests, by size (0.13.79 — it was three photos and 24 pictures, which
# several browsers looking at different patients pushed out of each other: every photo was decoded again):
RGB_CACHE = 3 * 5736 * 4304 * 3                 # bytes of whole photos: three RetiCam frames (75 MB each) — the same
                                                # memory as before, many more of the smaller cameras' photos
SCREEN_CACHE = 160 * 1024 ** 2                  # bytes of photos decoded at 1/2 · 1/4 · 1/8 for a picture on a screen
OUT_CACHE = 96                                  # rendered pictures kept …
OUT_CACHE_BYTES = 48 * 1024 ** 2                # … up to this many bytes of JPEG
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


def _trim(kept: OrderedDict, budget: int, size_of) -> None:
    """Drop what was used longest ago until ``kept`` holds at most ``budget`` bytes (the newest always stays)."""
    total = sum(size_of(v) for v in kept.values())
    while total > budget and len(kept) > 1:
        total -= size_of(kept.popitem(last=False)[1])


def _target(size: tuple[int, int], max_side: int) -> tuple[int, int] | None:
    """The size of a picture of a photo of ``size`` at most ``max_side`` long — None: the photo's own size."""
    if not max_side or max(size) <= max_side:
        return None
    f = max_side / max(size)
    return max(1, round(size[0] * f)), max(1, round(size[1] * f))


def _covers(rgb: np.ndarray, size: tuple[int, int], max_side: int) -> bool:
    """Pixels decoded smaller (``rgb``) of a photo of ``size`` are enough for a picture ``max_side`` long."""
    want = _target(size, max_side)
    return want is not None and rgb.shape[1] >= want[0] and rgb.shape[0] >= want[1]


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
        self._screen: OrderedDict = OrderedDict()       # image id -> (file key, pixels decoded smaller, its own size)
        self._out: OrderedDict = OrderedDict()          # (…) -> (jpeg, source size, levels)
        self._tried: set[int] = set()                   # photos whose macula was looked for already
        self._spots: OrderedDict = OrderedDict()        # (image id, circle, field, disc) -> 의심 부위 (lesions.find)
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
            self._keep_whole(row["id"], key, rgb)
        return rgb

    def _keep_whole(self, image_id: int, key: tuple, rgb: np.ndarray) -> None:
        """(Under :attr:`_lock`) the whole photo kept as the newest — a smaller decoding of it is no longer needed."""
        self._rgb[image_id] = (key, rgb)
        self._rgb.move_to_end(image_id)
        self._screen.pop(image_id, None)
        _trim(self._rgb, RGB_CACHE, lambda v: v[1].nbytes)

    def _for_screen(self, row, path: str, max_side: int) -> tuple[np.ndarray, tuple[int, int]] | None:
        """The photo's pixels for a picture at most ``max_side`` long (0: as large as it is), and the photo's
        own (width, height). The whole photo when it is in memory already; else a JPEG is decoded straight
        at 1/2, 1/4 or 1/8 of its size when that is still large enough (``imaging.load_for_import``) — a
        25-megapixel frame for a screen in 25–60 ms instead of 190 ms, and a quarter or a sixteenth of the
        memory, so the photos of many browsers stay in memory together (0.13.79)."""
        key = self._file_key(path)
        with self._lock:
            hit = self._rgb.get(row["id"])
            if hit is not None and hit[0] == key:
                self._rgb.move_to_end(row["id"])
                return hit[1], (int(hit[1].shape[1]), int(hit[1].shape[0]))
            hit = self._screen.get(row["id"])
            if max_side and hit is not None and hit[0] == key and _covers(hit[1], hit[2], max_side):
                self._screen.move_to_end(row["id"])
                return hit[1], hit[2]
        if not max_side:
            rgb = self.load(row)
            return None if rgb is None else (rgb, (int(rgb.shape[1]), int(rgb.shape[0])))
        try:
            rgb, w, h = imaging.load_for_import(path, max_side)
        except Exception:
            return None
        with self._lock:
            if rgb.shape[:2] == (h, w):                 # decoded whole (small, or not a JPEG): kept as the photo
                self._keep_whole(row["id"], key, rgb)
            else:
                self._screen[row["id"]] = (key, rgb, (w, h))
                self._screen.move_to_end(row["id"])
                _trim(self._screen, SCREEN_CACHE, lambda v: v[1].nbytes)
        return rgb, (w, h)

    def _row(self, image_id: int):
        row = self.db.get_image(int(image_id))
        if row is None:
            raise LookupError("image")
        return row

    def render(self, image_id: int, channel: str = "rgb", ops=(), max_side: int = 0) -> tuple[bytes, tuple, dict]:
        """The photo with the processing steps ``ops`` (선명 · 향상 …, in order) and the channel filter
        (R · G · B · Red-free) — as the viewer applies them before the tones — as a JPEG, at most
        ``max_side`` pixels long (0: as large as it is). Returns ``(jpeg, (width, height) of the photo
        itself, levels)``; levels = the auto-contrast window and the histogram of what was drawn."""
        row = self._row(image_id)
        channel = channel if channel in CHANNELS else "rgb"
        ops = tuple(o for o in ops if o in imaging.OPS)[:12]
        max_side = max(0, min(int(max_side or 0), 16384))
        path = image_path(row)
        if path is None:
            raise LookupError("file")
        key = (row["id"], self._file_key(path), channel, ops, max_side)
        if channel == "af":                     # (the disc or the macula marked again: worked out again)
            key = key + self._af_key(row)
        with self._lock:
            hit = self._out.get(key)
            if hit is not None:
                self._out.move_to_end(key)
                return hit
        with self._work:
            if channel == "af":                 # (모의 AF looks at the whole photo: can it be made of it)
                rgb = self.load(row)
                got = None if rgb is None else (rgb, (int(rgb.shape[1]), int(rgb.shape[0])))
            else:
                got = self._for_screen(row, path, max_side)
            if got is None:
                raise LookupError("file")
            rgb, size = got
            src = rgb
            want = _target(size, max_side)
            if want is not None:                # (the same size whether decoded whole or smaller)
                src = imaging.shrink(rgb, max_side / max(size), to=want)
            if channel == "af":
                out = self._pseudo_af(row, rgb, imaging.apply_ops(src, ops), size)
            else:
                out = imaging.channel_image(imaging.apply_ops(src, ops), channel)
            result = (_jpeg(out), size, self._levels(out))
        with self._lock:
            self._out[key] = result
            while len(self._out) > OUT_CACHE:
                self._out.popitem(last=False)
            _trim(self._out, OUT_CACHE_BYTES, lambda v: len(v[0]))
        return result

    def shown(self, row, channel: str = "rgb", ops=()) -> np.ndarray:
        """The photo ``row`` full size with the processing steps ``ops`` and the channel filter, as
        :meth:`render` makes it before the tones (the page sets those itself) — what Detail's 유두 3D lays on
        its surface, as the viewer lays the photo as shown. The photo as taken when nothing is applied. (No :attr:`_work` here: the caller holds it.)"""
        channel = channel if channel in CHANNELS else "rgb"
        ops = tuple(o for o in ops if o in imaging.OPS)[:12]
        rgb = self.load(row)
        if rgb is None:
            raise LookupError("file")
        if channel == "rgb" and not ops:
            return rgb
        if channel == "af":
            return self._pseudo_af(row, rgb, imaging.apply_ops(rgb, ops), (int(rgb.shape[1]), int(rgb.shape[0])))
        return imaging.channel_image(imaging.apply_ops(rgb, ops), channel)

    @staticmethod
    def shown_key(row, channel: str = "rgb", ops=()) -> tuple:
        """What :meth:`shown` is made with (a picture made of it is kept under this)."""
        channel = channel if channel in CHANNELS else "rgb"
        ops = tuple(o for o in ops if o in imaging.OPS)[:12]
        if channel == "rgb" and not ops:
            return ()
        return (channel, ops) + (WebService._af_key(row) if channel == "af" else ())

    def render_tag(self, image_id: int, channel: str = "rgb", ops=(), max_side: int = 0) -> str:
        """What :meth:`render` would answer, in a few letters (the page's browser keeps the picture under
        it: a photo number given to a new photo — after 삭제 — is another picture, never the old one)."""
        row = self._row(image_id)
        path = image_path(row)
        if path is None:
            raise LookupError("file")
        parts = (row["id"], self._file_key(path), channel, tuple(ops), int(max_side or 0),
                 self._af_key(row) if channel == "af" else ())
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
                self._screen.pop(i, None)
            for k in [k for k in self._out if k[0] in gone]:
                del self._out[k]
            for k in [k for k in self._spots if k[0] in gone]:
                del self._spots[k]
        self._tried.difference_update(gone)

    SPOTS_KEPT = 64

    def spots(self, image_id: int) -> dict:
        """의심 부위 (lesions.py) of a photo, as Detail's third pane shows them (main_window._spots_look): the groups,
        the most certain first — each with its kinds, frame and the place its enlarged view shows (photo pixels)."""
        row = self._row(image_id)
        if lesions.problem():
            return {"groups": [], "problem": "의심 부위 모델을 읽지 못했습니다"}
        rgb = self.load(row)
        if rgb is None:
            return {"groups": [], "problem": "사진을 읽지 못했습니다"}
        circle, tmax, avoid, ppd = lesions.args_for(row, rgb)
        coarse = lesions.too_coarse(ppd)
        if coarse:
            return {"groups": [], "ppd": round(ppd, 3), "problem": coarse}
        r = (lambda v: None if v is None else tuple(round(float(a), 1) for a in v))  # noqa: E731
        key = (row["id"], r(circle), round(tmax, 2), r(avoid))
        with self._lock:
            got = self._spots.get(key)
        if got is None:
            with self._work:
                spots = lesions.find(rgb, circle, tmax, avoid=avoid)
                try:                    # 질환 의심: the photo as a whole (diseasenet), with the places
                    dx = diseasenet.find(rgb, circle, tmax)
                except Exception:  # noqa: BLE001 — nothing is said
                    dx = []
                got = (spots, dx)
            with self._lock:
                self._spots[key] = got
                while len(self._spots) > self.SPOTS_KEPT:
                    self._spots.popitem(last=False)
        spots, dx = got
        return {"groups": lesions.summary(spots, ppd), "ppd": round(ppd, 3), "problem": "",
                "diseases": [s.to_json() for s in dx]}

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
        # (nothing to look for — most photos: answered at once, not after the photos other browsers are having
        # worked on, which it waited for until 0.13.79)
        if row["id"] not in self._tried and photos.needs_look(row):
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
        guess = photos.field_guess(row)
        if guess is not None:                   # 0.13.82: an unknown camera — the size its disc and macula give
            fov = f"{guess:g}° (황반–유두로 추정)"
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
            "fov_deg": photos.field_of(row), "fov_type": row["fov_type"] or prof.fov_type,
            "projection": row["projection"] or prof.projection, "fov_guess": guess,
            "width": row["width"], "height": row["height"],
            "circle": list(circle) if circle else None, "disc": list(disc) if disc else None,
            "fovea": list(fovea) if fovea else None,
            "disc_px": self._disc_px(row, disc),
            "disc_manual": photos.by_hand(row, "disc"), "fovea_manual": photos.by_hand(row, "fovea"),
            "pins": pin_list, "note": row["note"], "sources": sources, "file_name": name,
            "measurable": geo, "derived": "derived_from" in meta,
            "info": "  ·  ".join(x for x in (eye or "눈 미상", mod, device, fov,
                                             f"{row['width']}×{row['height']}" if row["width"] else "") if x),
        }

    @staticmethod
    def _disc_px(row, disc) -> float | None:
        """The disc's diameter (px) as Detail's 유두 3D and a double click on the disc go by
        (main_window._disc_hit: ``discpair.disc_diameter_px``) — None without a disc or an image circle."""
        if disc is None or not row["circle_r"] or not (row["width"] and row["height"]):
            return None
        prof = get_profile(row["profile"])
        geo = measure.Geometry(row["circle_cx"], row["circle_cy"], row["circle_r"], fov_deg=photos.field_of(row),
                               fov_type=row["fov_type"] or prof.fov_type, projection=row["projection"] or prof.projection,
                               viewpoint=prof.viewpoint, radial_c=prof.radial_c)
        return round(float(discpair.disc_diameter_px(geo, disc, (int(row["width"]), int(row["height"])))), 2)

    # -- measurements -------------------------------------------------------------------------------
    def _geometry(self, row) -> measure.Geometry | None:
        """The eye geometry the length tool measures with (none on a sheet the viewer made, or without
        an image circle)."""
        if not row["circle_r"] or (row["modality"] or "") in COMPOSED:
            return None
        prof = get_profile(row["profile"])
        return measure.Geometry(row["circle_cx"], row["circle_cy"], row["circle_r"],
                                fov_deg=photos.field_of(row), fov_type=row["fov_type"] or prof.fov_type,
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
        fields = {k: values.get(k) for k in allowed if k in values}
        # 0.13.89: ``also`` — the other photos the edit is for (고른 사진 · 전체), which get only the fields ``changed``
        also = [int(i) for i in (values.get("also") or []) if str(i).lstrip("-").isdigit()]
        also = [i for i in dict.fromkeys(also) if i != int(image_id) and self.db.get_image(i) is not None]
        if also:
            changed = [k for k in (values.get("changed") or []) if k in allowed]
            ref = edits.edit_images(self.db, int(image_id), also, changed, **fields)
        else:
            ref = edits.edit_image(self.db, int(image_id), **fields)
        return {"patient_ref": ref, "photo": self.describe(self.db.get_image(int(image_id))), "n": 1 + len(also)}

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
