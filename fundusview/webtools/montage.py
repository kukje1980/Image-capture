"""몽타주 on the web page — 몽타주 만들기 · 다시 편집 (``ui/montage_dialog.py``, ``ui/flat_montage_dialog.py``).

The page keeps the arrangement — every photo's rotation on the eye, its field of view, which photos are
in, the centre photo — and draws the 반투명 겹치기 itself while a photo is dragged (t_montage.js: the
geometry of montage.py in JavaScript). The server does what needs the pixels or takes time, with
montage.py and flat_montage.py as the viewer does: 자동 합치기, 기준점 맞추기, the middle of the photos
(지도 중심), the 촬영 범위, the 완성 preview, the montage at full detail and its record (modality 몽타주 with
its arrangement for 다시 편집 — the viewer opens it again as the page does, and the other way round).

Every request carries the arrangement (``state``) and the photos (``ids``); the server keeps only copies:
the photos' working copies (``montage.WORK_SIDE``), what 자동 합치기 left out of a photo (glare, flare: a
``mask`` token in the arrangement, so 되돌리기 on the page brings the photo back as it was), 자동 합치기's
answers, and the jobs. Long work runs as a job (``job``): its progress in words, then its answer; a
finished montage stays with its job until it is saved (``save``), downloaded (``file``) or printed
(``picture``).

What the dialogs do between their widgets is written here again without Qt, with the dialogs' names,
constants and numbers (FULL_SIZE, FAST_SIZE, PREVIEW_SIZE, _centre_map, auto_fov_deg, span, _final_job,
_disc_on, result, _save_montage of the main window …), so a montage made on the page is the one the viewer
makes from the same photos and arrangement.
"""
from __future__ import annotations

import dataclasses
import io
import json
import math
import os
import secrets
import threading
import time
import zlib
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from .. import APP_TITLE
from .. import flat_montage as fm
from .. import imaging
from .. import montage as mt
from .. import photos
from .. import projection as proj
from ..edits import EditError
from ..models import MODALITY_LABELS
from ..profiles import get_profile
from ..webapi import image_path
from . import Reply, action

# montage_dialog.py
NUMBERS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯"
FULL_SIZE = 4000               # the saved montage, at most this many pixels across
FAST_SIZE = 2400               # … with 빠르게 저장
PREVIEW_SIZE = 1400            # 완성 preview
# flat_montage_dialog.py (수동 합치기)
FLAT_FULL_SIZE = 4000
FLAT_PREVIEW_SIZE = 1400

MAX_PHOTOS = 32                # photos of one montage (the page's chooser offers 16)
WORK_CACHE = 12                # working copies kept (a 1600-px photo: ~10 MB)
MASK_CACHE = 64                # glare / flare masks of 자동 합치기 kept (compressed)
AUTO_CACHE = 8                 # 자동 합치기 answers kept
JOB_CACHE = 6                  # jobs kept …
JOB_PICTURES = 2               # … with at most this many montages at full detail
JOB_TTL = 3600.0

FOV_TYPES = ("external", "internal")
CENTRES = ("ref", "middle")
DELETED = "몽타주에 쓰인 사진 가운데 목록에서 지워진 것이 있습니다."

_lock = threading.Lock()
_work: OrderedDict = OrderedDict()     # (id, path, size, mtime, circle) -> (circle, working copy)
_masks: OrderedDict = OrderedDict()    # token -> (shape, zlib alpha, zlib cut | None)
_autos: OrderedDict = OrderedDict()    # (ids, arrangement) -> answer of 자동 합치기
_jobs: OrderedDict = OrderedDict()     # token -> _Job


def number(k: int) -> str:
    return NUMBERS[k] if k < len(NUMBERS) else f"({k + 1})"


def _remember(cache: OrderedDict, key, value, size: int) -> None:
    with _lock:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > size:
            cache.popitem(last=False)


# =====================================================================================================
# the photos
# =====================================================================================================
@dataclass
class _Source:
    """montage_dialog.MontageSource without the pixels (read again for the saved montage)."""
    row: object
    image_id: int
    circle: tuple
    fov_deg: float
    fov_type: str
    projection: str
    viewpoint: float
    radial_c: float
    label: str
    disc: tuple | None
    laterality: str | None


def _name(row) -> str:
    return Path(row["original_path"] or row["file_path"] or "").name


def _label(row) -> str:
    """main_window._montage_source: when it was taken."""
    label = row["exam_time"] or row["exam_date"] or Path(row["original_path"] or row["file_path"] or "").stem
    if row["exam_date"] and row["exam_time"]:
        label = f"{row['exam_date'][5:]} {row['exam_time'][:8]}"
    return label


def _photo(req, row) -> tuple[_Source, mt.Shot]:
    """A photo as the montage editor has it: ``main_window._montage_source`` (its circle, field of view,
    projection, disc, eye) and its working copy (``Shot.from_photo``, as MontageDialog makes it)."""
    path = image_path(row)
    if path is None:
        raise EditError(f"영상을 열 수 없습니다: {_name(row)}")
    try:
        st = os.stat(path)
        stamp = (st.st_size, st.st_mtime)
    except OSError:
        stamp = (0, 0.0)
    circle_row = (row["circle_cx"], row["circle_cy"], row["circle_r"]) if row["circle_r"] else None
    key = (row["id"], path, *stamp, circle_row)
    with _lock:
        hit = _work.get(key)
        if hit is not None:
            _work.move_to_end(key)
    if hit is None:
        with req.work():                                   # (never called while a job holds it)
            rgb = req.web.load(row)
            if rgb is None:
                raise EditError(f"영상을 열 수 없습니다: {_name(row)}")
            circle = circle_row if circle_row else imaging.detect_circle(rgb)
            shot = mt.Shot.from_photo(rgb, imaging.fundus_alpha(rgb, circle), circle, fov_deg=0.0)   # (geometry: below)
            shot.edge_image()                              # (kept with it: the same for every arrangement)
        hit = (tuple(circle), shot)
        _remember(_work, key, hit, WORK_CACHE)
    circle, shot = hit
    prof = get_profile(row["profile"])
    src = _Source(row, row["id"], circle, fov_deg=photos.field_of(row),
                  fov_type=row["fov_type"] or prof.fov_type, projection=row["projection"] or prof.projection,
                  viewpoint=prof.viewpoint, radial_c=prof.radial_c, label=_label(row),
                  disc=(row["disc_x"], row["disc_y"]) if row["disc_x"] is not None else None,
                  laterality=row["laterality"] if row["laterality"] in ("OD", "OS") else None)
    return src, _copy(shot, fov_deg=src.fov_deg, fov_type=src.fov_type, projection=src.projection,
                      viewpoint=src.viewpoint, radial_c=src.radial_c, image_id=src.image_id, label=src.label)


def _rows(req, ids) -> list:
    """The photos of a montage, checked as ``main_window._montage_sources`` and ``confirm_sources``."""
    if len(ids) < 2:
        raise EditError("사진을 두 장 이상 고르세요.\n\n[Simple]의 사진 목록이나 [Multi](16장)에서 같은 눈의 사진을 "
                        "차례로 클릭해 번호를 붙인 뒤 [Montage]를 누르세요.")
    if len(ids) > MAX_PHOTOS:
        raise EditError(f"몽타주에는 사진을 {MAX_PHOTOS}장까지 쓸 수 있습니다.")
    rows = []
    for i in ids:
        try:
            r = req.db.get_image(int(i))
        except (TypeError, ValueError):
            r = None
        if r is None:
            raise EditError(DELETED)
        rows.append(r)
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("ids: the same photo twice")
    if len({r["patient_ref"] for r in rows}) > 1:
        raise EditError("서로 다른 환자의 사진입니다.")
    for r in rows:
        if r["modality"] in ("anterior", "disc", "glaucoma"):
            raise EditError(f"{MODALITY_LABELS[r['modality']]} 사진은 몽타주에 쓸 수 없습니다.")
    eyes = {r["laterality"] for r in rows if r["laterality"] in ("OD", "OS")}
    if len(eyes) > 1:
        raise EditError("오른쪽 눈과 왼쪽 눈 사진이 섞여 있습니다.\n같은 눈의 사진만 고르세요.")
    return rows


def _photos(req, ids) -> tuple[list, list[tuple[_Source, mt.Shot]]]:
    rows = _rows(req, ids)
    return rows, [_photo(req, r) for r in rows]


def montage_definition(row) -> dict | None:
    """main_window._montage_definition: the arrangement of a montage made by the viewer (or this page)."""
    if row is None or row["modality"] != "montage":
        return None
    try:
        d = json.loads(row["meta_json"] or "{}").get("montage")
    except (ValueError, AttributeError):
        return None
    return d if isinstance(d, dict) and d.get("shots") else None


# =====================================================================================================
# what 자동 합치기 left out of a photo (montage.mask_artifacts): kept here, named in the arrangement
# =====================================================================================================
def _keep_mask(alpha: np.ndarray, cut: np.ndarray | None) -> str:
    token = secrets.token_hex(8)
    a = np.ascontiguousarray(alpha, np.uint8)
    c = None if cut is None else zlib.compress(np.ascontiguousarray(cut, np.uint8).tobytes(), 3)
    _remember(_masks, token, (a.shape, zlib.compress(a.tobytes(), 3), c), MASK_CACHE)
    return token


def _has_mask(token) -> bool:
    with _lock:
        return not token or str(token) in _masks


def _mask(token) -> tuple[np.ndarray, np.ndarray | None] | None:
    if not token:
        return None
    with _lock:
        hit = _masks.get(str(token))
        if hit is not None:
            _masks.move_to_end(str(token))
    if hit is None:
        return None
    shape, a, c = hit
    alpha = np.frombuffer(zlib.decompress(a), np.uint8).reshape(shape).copy()
    cut = None if c is None else np.frombuffer(zlib.decompress(c), np.uint8).reshape(shape).copy()
    return alpha, cut


# =====================================================================================================
# the arrangement the page sends
# =====================================================================================================
@dataclass
class _State:
    """What MontageDialog holds besides the pictures: every photo's placement (``shots``: Shot.to_json and
    its ``mask``), the centre photo, 지도 중심, the photos included, 밝기 맞추기, 몽타주 화각 (자동 or the
    value), 빠르게 저장 — and whether the centre photo was chosen (자동 합치기 then keeps it)."""
    shots: list
    ref: int = 0
    centre: str = "ref"
    included: list = dataclasses.field(default_factory=list)
    brightness: bool = True
    auto_fov: bool = True
    mfov: float = 20.0
    ref_chosen: bool = False
    fast: bool = False


def _num(v, name: str) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: not a number") from None
    if not math.isfinite(f):
        raise ValueError(f"{name}: not a number")
    return f


def _shot_in(d) -> dict:
    if not isinstance(d, dict):
        raise ValueError("shot")
    r = d.get("R")
    g = d.get("gain") if d.get("gain") is not None else [1.0, 1.0, 1.0]
    if not isinstance(r, list) or len(r) != 9 or not isinstance(g, list) or len(g) != 3:
        raise ValueError("shot: R / gain")
    sh = d.get("shade") if d.get("shade") is not None else [0.0, 0.0, 0.0]
    if not isinstance(sh, list) or len(sh) != 3:
        raise ValueError("shot: shade")
    out = {"R": [_num(x, "R") for x in r], "gain": [_num(x, "gain") for x in g],
           "shade": [min(max(_num(x, "shade"), -20.0), 20.0) for x in sh],
           "fov_deg": _num(d.get("fov_deg"), "fov_deg"), "fov_type": str(d.get("fov_type") or "external"),
           "projection": str(d.get("projection") or "perspective"),
           "fov_scale": _num(d.get("fov_scale", 1.0) or 1.0, "fov_scale"),
           "radial_c": _num(d.get("radial_c", proj.DEFAULT_RADIAL_C), "radial_c"),
           "mask": str(d["mask"]) if d.get("mask") else None}
    if out["projection"] not in proj.PROJECTIONS:
        raise ValueError("shot: projection")
    if not 0.0 < out["fov_deg"] <= 360.0 or not 0.2 < out["fov_scale"] < 5.0:
        raise ValueError("shot: field of view")
    return out


def _state(req, n: int) -> _State:
    st = req.get("state")
    if not isinstance(st, dict) or not isinstance(st.get("shots"), list) or len(st["shots"]) != n:
        raise ValueError("state")
    inc = st.get("included")
    inc = list(range(n)) if inc is None else inc
    if not isinstance(inc, list):
        raise ValueError("state: included")
    try:
        included = sorted({int(k) for k in inc if 0 <= int(k) < n})
        ref = int(st.get("ref") or 0)
    except (TypeError, ValueError):
        raise ValueError("state: included / ref") from None
    if not 0 <= ref < n:
        raise ValueError("state: ref")
    mfov = st.get("mfov")
    mfov = 20.0 if mfov is None else round(min(max(_num(mfov, "mfov"), 20.0), 340.0), 1)
    return _State([_shot_in(d) for d in st["shots"]], ref=ref,
                  centre=st.get("centre") if st.get("centre") in CENTRES else "ref", included=included,
                  brightness=bool(st.get("brightness", True)), auto_fov=bool(st.get("auto_fov", True)), mfov=mfov,
                  ref_chosen=bool(st.get("ref_chosen")), fast=bool(st.get("fast")))


def _apply(base: mt.Shot, d: dict) -> mt.Shot:
    """The working copy placed as the page has it."""
    s = _copy(base, R=np.asarray(d["R"], np.float64).reshape(3, 3), gain=np.asarray(d["gain"], np.float64),
              shade=np.asarray(d["shade"], np.float64),
              fov_deg=d["fov_deg"], fov_type=d["fov_type"], projection=d["projection"], fov_scale=d["fov_scale"],
              radial_c=d["radial_c"])
    m = _mask(d.get("mask"))
    if m is not None:
        s.alpha, s.cut, s._edge = m[0], m[1], None
    return s


def _shots(entries, st: _State) -> list[mt.Shot]:
    return [_apply(base, d) for (_, base), d in zip(entries, st.shots)]


def _shots_out(shots: list[mt.Shot], masks: list) -> list[dict]:
    out = []
    for s, m in zip(shots, masks):
        d = s.to_json()
        d["mask"] = m
        out.append(d)
    return out


def _state_out(shots, masks, st: _State) -> dict:
    return {"shots": _shots_out(shots, masks), "ref": st.ref, "centre": st.centre, "included": list(st.included),
            "brightness": st.brightness, "auto_fov": st.auto_fov, "mfov": st.mfov, "ref_chosen": st.ref_chosen,
            "fast": st.fast}


def _copy(s: mt.Shot, **changes) -> mt.Shot:
    """``dataclasses.replace`` keeping the distances from the edge worked out already (the same pixels)."""
    c = dataclasses.replace(s, **changes)
    if c.alpha is s.alpha and c.circle == s.circle:
        c._edge = s._edge
    return c


def _clone(shots: list[mt.Shot]) -> list[mt.Shot]:
    """montage_dialog._clone: copies the work may change (the pictures are shared, read-only)."""
    return [_copy(s, R=s.R.copy(), gain=s.gain.copy(), shade=s.shade.copy()) for s in shots]


# -- MontageDialog without its widgets -------------------------------------------------------------
def _centre_map(shots, st: _State) -> bool:
    """지도 중심 = 사진들의 한가운데: the middle of the included photos to the centre of the map."""
    if st.centre != "middle":
        return False
    return mt.recentre_between(shots, st.included)


def _active(shots, st: _State) -> list[mt.Shot]:
    return [shots[k] for k in st.included]


def auto_fov_deg(shots, st: _State) -> float:
    """The montage's field of view (internal) from the photos it covers."""
    act = _active(shots, st)
    return 2.0 * math.degrees(mt.coverage_angle(act)) if act else 0.0


def montage_fov(shots, st: _State) -> float:
    return auto_fov_deg(shots, st) if st.auto_fov else st.mfov


def span(shots, st: _State) -> tuple[float, float]:
    """What the photos cover across and down — on the eye as the 3D view shows it."""
    a = auto_fov_deg(shots, st)
    k = montage_fov(shots, st) / a if a > 0 else 1.0
    h, v = mt.shots_span(_active(shots, st))
    return h * k, v * k


def laterality(entries, st: _State) -> str | None:
    eyes = {entries[k][0].laterality for k in st.included} - {None, ""}
    return eyes.pop() if len(eyes) == 1 else None


def _disc_on(entries, st: _State, geom: mt.MapGeometry, shots, idx) -> tuple[float, float] | None:
    """The optic disc on the montage, from the photos that know where theirs is (the centre photo first)."""
    order = sorted(range(len(idx)), key=lambda i: idx[i] != st.ref)
    for i in order:
        disc = entries[idx[i]][0].disc
        if disc is not None:
            return mt.disc_on_map(shots[i], disc, geom)
    return None


def _range(shots, st: _State) -> dict:
    a = auto_fov_deg(shots, st)
    f = montage_fov(shots, st)
    sp = span(shots, st)
    text = mt.span_text(sp)
    return {"auto_fov": a, "fov": f, "span": list(sp), "span_text": text,
            "range": f"촬영 범위: {text} (안구 중심각)" + ("" if st.auto_fov else f"\n3D에는 지도 전체를 {f:.0f}°로 입힙니다")}


@dataclass
class _Result:
    """montage_dialog.MontageResult: what 환자 기록에 저장 stores."""
    rgb: np.ndarray
    geom: mt.MapGeometry
    fov_deg: float
    span: tuple
    disc: tuple | None
    definition: dict
    image_ids: list
    laterality: str | None
    flat: bool = False


# =====================================================================================================
# jobs: long work, asked about by the page
# =====================================================================================================
class _Job:
    def __init__(self, kind: str):
        self.id = secrets.token_hex(12)
        self.kind = kind
        self.text = ""
        self.answer = None          # JSON for the page
        self.result = None          # pixels: an rgb array or a _Result
        self.error: str | None = None
        self.user = False
        self.done = threading.Event()
        self.at = time.time()

    def say(self, text: str) -> None:
        self.text = text


def _start(req, kind: str, fn) -> dict:
    """Run ``fn(job)`` (→ the answer) on a thread of its own, the heavy part as the server's photos are
    worked on (``req.work()``); the page asks ``job`` how far it is."""
    job = _Job(kind)
    now = time.time()
    with _lock:
        for key in [k for k, j in _jobs.items() if now - j.at > JOB_TTL and j.done.is_set()]:
            del _jobs[key]
        _jobs[job.id] = job
        pictures = 0
        for key in reversed(list(_jobs)):
            j = _jobs[key]
            if isinstance(j.result, _Result) or (j.kind in ("final", "flat_final") and j.result is not None):
                pictures += 1
                if pictures > JOB_PICTURES:
                    del _jobs[key]
        while len(_jobs) > JOB_CACHE:
            old = next((k for k, j in _jobs.items() if j.done.is_set()), next(iter(_jobs)))
            del _jobs[old]

    def run():
        try:
            with req.work():
                job.answer = fn(job)
        except EditError as exc:
            job.error, job.user = str(exc), True
        except Exception as exc:  # reported to the page, as the viewer says it
            job.error = f"{type(exc).__name__}: {exc}"
        finally:
            job.done.set()

    threading.Thread(target=run, name=f"montage-{kind}", daemon=True).start()
    return {"job": job.id}


def _job(req, done: bool = True) -> _Job:
    with _lock:
        job = _jobs.get(req.str("job"))
    if job is None:
        raise LookupError("job")
    if done and (not job.done.is_set() or job.error or job.result is None):
        raise LookupError("job")
    return job


@action("montage", "job")
def job_state(req):
    """How far a job is: ``{done, text}``, then its answer (``result``) or what went wrong (``error``)."""
    job = _job(req, done=False)
    wait = min(max(req.float("wait", 0.0), 0.0), 60.0)
    if wait:
        job.done.wait(wait)
    out = {"done": job.done.is_set(), "text": job.text, "kind": job.kind}
    if out["done"]:
        if job.error:
            out["error"], out["user"] = job.error, job.user
        else:
            out["result"] = job.answer
    return out


# =====================================================================================================
# the actions: the editor
# =====================================================================================================
def _photo_out(src: _Source, base: mt.Shot) -> dict:
    h, w = base.alpha.shape
    return {"id": src.image_id, "label": src.label, "laterality": src.laterality, "w": w, "h": h,
            "circle": [float(v) for v in base.circle], "scale": float(base.scale), "viewpoint": float(src.viewpoint),
            "fov_deg": float(src.fov_deg), "fov_type": src.fov_type, "projection": src.projection,
            "radial_c": float(src.radial_c), "disc": None if src.disc is None else [float(v) for v in src.disc]}


def _stem(row, patient) -> str:
    """main_window._montage_stem, for a download (letters and digits: a browser keeps those)."""
    bits = [patient["patient_id"]] if patient is not None else []
    bits += ["montage", row["laterality"] or "", (row["exam_date"] or "").replace("-", "")]
    return "_".join(x for x in bits if x)


def _flat_start(entries, d: dict) -> dict:
    """FlatMontageDialog with a saved arrangement: every photo, placed as it was."""
    fresh = [base for _, base in entries]
    n = len(fresh)
    rhos = fm.unit_radii(fresh)
    places = fm.spread(rhos, 0)
    for pl, sd in zip(places, d.get("shots", [])):
        sd = sd if isinstance(sd, dict) else {}
        pl.x, pl.y = float(sd.get("x", 0.0)), float(sd.get("y", 0.0))
        pl.angle = float(sd.get("angle", 0.0))
    try:
        base = max(0, min(int(d.get("ref") or 0), n - 1))
    except (TypeError, ValueError):
        base = 0
    inc = d.get("included")
    return {"ids": [src.image_id for src, _ in entries], "rhos": rhos,
            "places": [[p.x, p.y, p.angle] for p in places], "base": base,
            "included": [k for k in range(n) if inc is None or k in inc],
            "brightness": bool(d.get("brightness", True)), "selected": 1 if n > 1 and base == 0 else 0,
            "loaded": True}


@action("montage", "open", method="POST")
def open_montage(req):
    """몽타주 편집기 for the photos ``ids`` — or ``id``, a montage to edit again (다시 편집: its photos and
    arrangement). The photos, the arrangement to start from, and whether to run 자동 합치기 first."""
    definition = None
    if req.has("id"):
        row = req.row("id")
        definition = montage_definition(row)
        if definition is None:
            raise EditError("다시 편집할 배치가 없는 사진입니다 — 이 프로그램에서 만든 몽타주만 다시 편집할 수 있습니다.")
        ids = [s.get("image_id") if isinstance(s, dict) else None for s in definition["shots"]]
    else:
        ids = req.ids("ids")
    rows, entries = _photos(req, ids)
    n = len(entries)
    flat = definition if definition and definition.get("flat") else None
    if flat is not None:            # made by 수동 합치기: that editor opens with it
        definition = None
    shots = [_copy(base, R=np.eye(3), gain=np.ones(3)) for _, base in entries]
    st = _State([], included=list(range(n)))
    if definition:
        for s, d in zip(shots, definition.get("shots", [])):
            if isinstance(d, dict):
                s.apply_json(d)
        try:
            st.ref = max(0, min(int(definition.get("ref") or 0), n - 1))
        except (TypeError, ValueError):
            st.ref = 0
        st.ref_chosen = True
        st.centre = definition.get("centre") if definition.get("centre") in CENTRES else "ref"
        inc = definition.get("included")
        st.included = [k for k in range(n) if inc is None or k in inc]
        st.brightness = bool(definition.get("brightness", True))
        if definition.get("auto_fov") is False and definition.get("fov_deg"):
            st.auto_fov = False
            st.mfov = round(min(max(float(definition["fov_deg"]), 20.0), 340.0), 1)
    else:
        mt.spread(shots, 0)
    st.fast = bool(getattr(req.settings, "montage_fast", False))
    patient = req.db.get_patient(rows[0]["patient_ref"]) if rows[0]["patient_ref"] is not None else None
    out = {"ids": [src.image_id for src, _ in entries], "photos": [_photo_out(src, b) for src, b in entries],
           "state": _state_out(shots, [None] * n, st), "loaded": bool(definition), "flat": None,
           "auto": definition is None and flat is None and n >= 2,
           "stem": _stem(rows[0], patient), "eye": laterality(entries, st),
           "patient": None if patient is None else {"patient_id": patient["patient_id"], "name": patient["name"],
                                                    "birth_date": patient["birth_date"]},
           "exam_date": rows[0]["exam_date"], "exam_time": rows[0]["exam_time"], "device": rows[0]["device"],
           "app": APP_TITLE,
           "projections": [[k, proj.PROJECTION_LABELS[k]] for k in proj.PROJECTIONS]}
    out.update(_range(shots, st))
    if flat is not None:
        out["flat"] = _flat_start(entries, flat)
    return out


@action("montage", "layer")
def layer(req):
    """A photo's working copy for the page to draw with: ``kind`` "rgb" (JPEG), "alpha" (PNG: what shows the
    retina — with ``mask``, what 자동 합치기 left of it) or "flat" (PNG: 수동 합치기's, cut to the image circle)."""
    _, base = _photo(req, req.row("id"))
    kind = req.str("kind", "rgb")
    if kind == "rgb":
        return Reply.jpeg(base.rgb, 92)
    if kind == "flat":
        return Reply.png(fm.mask(base))
    m = _mask(req.str("mask"))
    return Reply.png(m[0] if m is not None and m[0].shape == base.alpha.shape else base.alpha)


@action("montage", "centre", method="POST")
def centre(req):
    """지도 중심 = 사진들의 한가운데 after a change (가운데 사진 · 포함 · 지도 중심)."""
    ids = req.ids("ids")
    rows, entries = _photos(req, ids)
    st = _state(req, len(entries))
    shots = _shots(entries, st)
    moved = _centre_map(shots, st)
    out = {"moved": moved, "state": _state_out(shots, [d["mask"] for d in st.shots], st)}
    out.update(_range(shots, st))
    return out


@action("montage", "info", method="POST")
def info(req):
    """촬영 범위 and the montage's field of view (몽타주 화각 자동) for the arrangement as it is."""
    rows, entries = _photos(req, req.ids("ids"))
    st = _state(req, len(entries))
    return _range(_shots(entries, st), st)


def _auto_key(ids, st: _State):
    return (tuple(ids), json.dumps(st.shots, sort_keys=True), st.ref, tuple(st.included), st.ref_chosen, st.centre,
            st.brightness)


@action("montage", "auto", method="POST")
def auto(req):
    """자동 합치기 (a job): the photos placed from the vessels they share, as MontageDialog.auto_align and
    _auto_done do — the answer is the new arrangement and the words of the report."""
    ids = req.ids("ids")
    rows, entries = _photos(req, ids)
    st = _state(req, len(entries))
    idx = list(st.included)
    if len(idx) < 2:
        raise EditError("사진을 두 장 이상 포함하세요")
    key = _auto_key(ids, st)

    def run(job):
        with _lock:
            hit = _autos.get(key)
        if hit is not None and all(_has_mask(d.get("mask")) for d in hit["state"]["shots"]):
            return json.loads(json.dumps(hit))
        shots = _shots(entries, st)
        masks = [d["mask"] for d in st.shots]
        ref = st.ref if st.ref in idx else idx[0]
        work = _clone([shots[k] for k in idx])
        r = idx.index(ref)
        rep = mt.auto_align(work, r, progress=job.say)
        if st.brightness and len(rep.placed) >= 2:
            job.say("밝기 맞추는 중")
            mt.match_gains([work[k] for k in rep.placed])
        for k, w in zip(idx, work):
            s = shots[k]
            s.R, s.fov_scale, s.gain, s.shade = w.R, w.fov_scale, w.gain, w.shade
            s.projection, s.fov_deg, s.radial_c = w.projection, w.fov_deg, w.radial_c
            if w.alpha is not s.alpha:
                s.alpha, s.cut, s._edge = w.alpha, w.cut, None
                masks[k] = _keep_mask(w.alpha, w.cut)
        placed = [idx[k] for k in rep.placed]
        if not st.ref_chosen and len(placed) >= 3:      # the middle photo becomes the centre
            mid = mt.most_central(shots, placed)
            if mid != st.ref:
                st.ref = mid
                mt.recentre(shots, mid)
        _centre_map(shots, st)
        answer = {"state": _state_out(shots, masks, st), "text": "자동 합치기: " + rep.text(),
                  "error": bool(rep.unplaced), "placed": placed}
        answer.update(_range(shots, st))
        _remember(_autos, key, json.loads(json.dumps(answer)), AUTO_CACHE)
        return answer

    return _start(req, "auto", run)


@action("montage", "points", method="POST")
def points(req):
    """기준점으로 맞추기: photo ``moving`` placed from points clicked on it (``mu``, working-copy pixels) and on
    photo ``anchor`` (``au``) — MontageDialog.align_by_points."""
    ids = req.ids("ids")
    rows, entries = _photos(req, ids)
    n = len(entries)
    st = _state(req, n)
    k, a = req.int("moving"), req.int("anchor")
    if not (0 <= k < n and 0 <= a < n) or k == a:
        raise ValueError("moving / anchor")
    try:
        mu = np.asarray(req.get("mu") or [], np.float64).reshape(-1, 2)
        au = np.asarray(req.get("au") or [], np.float64).reshape(-1, 2)
    except (TypeError, ValueError):
        raise ValueError("points") from None
    if not (np.isfinite(mu).all() and np.isfinite(au).all()):
        raise ValueError("points")
    shots = _shots(entries, st)
    try:
        err = mt.align_points(shots[k], mu, shots[a], au)
    except ValueError as exc:
        return {"ok": False, "text": str(exc), "error": True}
    _centre_map(shots, st)
    warn = err > 1.0
    out = {"ok": True, "state": _state_out(shots, [d["mask"] for d in st.shots], st),
           "text": f"기준점 {len(mu)}쌍으로 맞췄습니다 · 가장 큰 어긋남 {err:.2f}°"
                   + (" — 잘못 찍은 점이 있는지 확인하세요" if warn else ""), "error": warn}
    out.update(_range(shots, st))
    return out


@action("montage", "preview", method="POST")
def preview(req):
    """완성 미리보기 (a job): the blended montage at PREVIEW_SIZE (``picture?job=``), as _schedule_preview —
    with what the 3D view needs of it."""
    ids = req.ids("ids")
    rows, entries = _photos(req, ids)
    st = _state(req, len(entries))
    if not st.included:
        raise EditError("사진을 한 장 이상 포함하세요")

    def run(job):
        shots = _shots(entries, st)
        moved = _centre_map(shots, st)                  # photos dragged since: the map follows them
        act = _clone(_active(shots, st))
        if not st.brightness:
            for s in act:
                s.gain, s.shade = np.ones(3), np.zeros(3)
        job.say("완성 미리보기를 그리는 중")
        geom = mt.map_for(act, max_size=PREVIEW_SIZE)
        rgb, alpha, geom = mt.render(act, geom)
        job.result = rgb
        rng = _range(shots, st)
        out = {"moved": moved, "state": _state_out(shots, [d["mask"] for d in st.shots], st), "size": geom.size,
               "text": f"완성 미리보기 · {len(act)}장 · 촬영 범위 {rng['span_text']}",
               "circle": list(geom.circle()), "disc": _disc_on(entries, st, geom, _active(shots, st), st.included),
               "laterality": laterality(entries, st)}
        out.update(rng)
        return out

    return _start(req, "preview", run)


@action("montage", "final", method="POST")
def final(req):
    """The montage at full detail from the original photos (a job) — MontageDialog._final_job: for 환자 기록에
    저장 (``save``), 파일로 저장 (``file``) and 인쇄 (``picture``)."""
    ids = req.ids("ids")
    rows, entries = _photos(req, ids)
    st = _state(req, len(entries))
    if not st.included:
        raise EditError("사진을 한 장 이상 포함하세요")

    def run(job):
        shots = _shots(entries, st)
        moved = _centre_map(shots, st)                  # photos dragged since the map was last centred
        idx = list(st.included)
        gains = st.brightness
        full = []
        for n, k in enumerate(idx):
            job.say(f"원본 사진을 읽는 중 ({n + 1}/{len(idx)})")
            s, src = shots[k], entries[k][0]
            rgb = req.pixels(src.row)
            a = imaging.fundus_alpha(rgb, src.circle)     # MontageSource.alpha
            a = mt.full_alpha(s, a)                      # glare and flare stay out of the saved montage too
            full.append(dataclasses.replace(s, rgb=rgb, alpha=a, circle=tuple(src.circle), scale=1.0,
                                            R=s.R.copy(), gain=s.gain.copy() if gains else np.ones(3),
                                            shade=s.shade.copy() if gains else np.zeros(3)))
        fov, lat = round(montage_fov(shots, st), 1), laterality(entries, st)
        definition = mt.definition(shots, st.ref) | {
            "included": idx, "auto_fov": st.auto_fov, "brightness": gains, "fov_deg": fov, "centre": st.centre}
        image_ids = [shots[k].image_id for k in idx]
        size = FAST_SIZE if st.fast else FULL_SIZE
        geom = mt.map_for(full, max_size=size)
        rgb, cover, geom = mt.render(full, geom, progress=lambda f: job.say(f"몽타주를 그리는 중 {int(f * 100)}%"))
        sp = tuple(round(x, 1) for x in mt.coverage_span(cover, math.radians(fov) / 2.0))
        definition["span"] = list(sp)
        job.result = _Result(rgb=rgb, geom=geom, fov_deg=fov, span=sp,
                             disc=_disc_on(entries, st, geom, full, idx), definition=definition,
                             image_ids=image_ids, laterality=lat)
        return {"moved": moved, "state": _state_out(shots, [d["mask"] for d in st.shots], st), "size": geom.size,
                "w": int(rgb.shape[1]), "h": int(rgb.shape[0]), "span": list(sp), "span_text": mt.span_text(sp),
                "fov": fov, "count": len(image_ids)}

    return _start(req, "final", run)


# =====================================================================================================
# 수동 합치기 (flat_montage_dialog.py)
# =====================================================================================================
@dataclass
class _Flat:
    """FlatMontageDialog's arrangement: where each photo lies (``places``: x, y, angle), the one at the back,
    the photos included and 밝기 맞추기."""
    places: list
    base: int
    included: list
    brightness: bool


def _flat_state(req, n: int) -> _Flat:
    raw = req.get("places")
    if not isinstance(raw, list) or len(raw) != n:
        raise ValueError("places")
    places = []
    for p in raw:
        if not isinstance(p, list) or len(p) != 3:
            raise ValueError("places")
        places.append(fm.Placement(_num(p[0], "x"), _num(p[1], "y"), _num(p[2], "angle")))
    inc = req.get("included")
    inc = list(range(n)) if inc is None else inc
    try:
        included = sorted({int(k) for k in inc if 0 <= int(k) < n})
        base = int(req.get("base") or 0)
    except (TypeError, ValueError):
        raise ValueError("included / base") from None
    if not 0 <= base < n:
        raise ValueError("base")
    if not included:
        raise EditError("사진을 한 장 이상 포함하세요")
    return _Flat(places, base, included, req.bool("brightness", True))


def _fresh(entries) -> list[mt.Shot]:
    """FlatMontageDialog's own copies of the photos (as they are: no placement on the eye)."""
    return [_copy(base, R=np.eye(3), gain=np.ones(3)) for _, base in entries]


def _flat_gains(shots, rhos, fl: _Flat) -> None:
    """FlatMontageDialog._gains: brightness matched over the photos included, or left as it is."""
    for s in shots:
        s.gain = np.ones(3)
    idx = fl.included
    if fl.brightness and len(idx) > 1:
        fm.match_gains([shots[k] for k in idx], [rhos[k] for k in idx], [fl.places[k] for k in idx])


def _flat_base(fl: _Flat) -> int:
    """The photo at the back: the one chosen, or the first one included when that is left out."""
    return fl.base if fl.base in fl.included or not fl.included else fl.included[0]


@action("montage", "flat_open", method="POST")
def flat_open(req):
    """수동 합치기 from the editor: the photos included, flattened where they lie on the eye
    (``flat_montage.from_sphere`` around the centre photo, which goes to the back)."""
    ids = req.ids("ids")
    rows, entries = _photos(req, ids)
    st = _state(req, len(entries))
    idx = list(st.included)
    if not idx:
        raise EditError("사진을 한 장 이상 포함하세요")
    shots = _shots(entries, st)
    ref = idx.index(st.ref) if st.ref in idx else 0
    places = fm.from_sphere([shots[k] for k in idx], ref)
    rhos = fm.unit_radii([entries[k][1] for k in idx])
    return {"ids": [entries[k][0].image_id for k in idx], "rhos": rhos,
            "places": [[p.x, p.y, p.angle] for p in places], "base": ref, "included": list(range(len(idx))),
            "brightness": True, "selected": 1 if len(idx) > 1 else 0, "loaded": False}


@action("montage", "flat_preview", method="POST")
def flat_preview(req):
    """완성 (저장될 모습) of 수동 합치기 (a job): the photos blended as they lie, cut to what they cover."""
    ids = req.ids("ids")
    rows, entries = _photos(req, ids)
    fl = _flat_state(req, len(entries))

    def run(job):
        shots = _fresh(entries)
        rhos = fm.unit_radii(shots)
        _flat_gains(shots, rhos, fl)
        idx = fl.included
        job.say("완성 미리보기를 그리는 중")
        rgb, cover, _ = fm.render([shots[k] for k in idx], [rhos[k] for k in idx], [fl.places[k] for k in idx],
                                  max_side=FLAT_PREVIEW_SIZE)
        rgb = fm.crop(rgb, cover)[0]
        job.result = rgb
        return {"w": int(rgb.shape[1]), "h": int(rgb.shape[0]),
                "text": f"완성 미리보기 · {len(idx)}장 — 저장하면 이 모습 그대로 (원본 해상도로) 저장됩니다"}

    return _start(req, "flat_preview", run)


def _flat_definition(shots, fl: _Flat) -> dict:
    return {"version": 1, "flat": True, "ref": _flat_base(fl), "included": list(fl.included),
            "brightness": fl.brightness,
            "shots": [{"image_id": s.image_id, "x": p.x, "y": p.y, "angle": p.angle} for s, p in zip(shots, fl.places)]}


@action("montage", "flat_final", method="POST")
def flat_final(req):
    """수동 합치기's picture from the original photos (a job) — FlatMontageDialog.render_final: ``square`` on
    the square map of a montage around the photo at the back (환자 기록에 저장: ``result``), else cut to what
    the photos cover (파일로 저장 · 인쇄)."""
    ids = req.ids("ids")
    rows, entries = _photos(req, ids)
    fl = _flat_state(req, len(entries))
    square = req.bool("square")

    def run(job):
        shots = _fresh(entries)
        rhos = fm.unit_radii(shots)
        idx = fl.included
        rh, places = [rhos[k] for k in idx], [fl.places[k] for k in idx]
        b = _flat_base(fl)
        rect = fm.square_around(rh, places, idx.index(b)) if square else None
        _flat_gains(shots, rhos, fl)
        full = []
        for n, k in enumerate(idx):
            job.say(f"원본 사진을 읽는 중 ({n + 1}/{len(idx)})")
            s, src = shots[k], entries[k][0]
            rgb = req.pixels(src.row)
            a = imaging.fundus_alpha(rgb, src.circle)
            full.append(dataclasses.replace(s, rgb=rgb, alpha=a, circle=tuple(src.circle), scale=1.0,
                                            gain=s.gain.copy()))
        rgb, cover, (x0, y0, k) = fm.render(full, rh, places, max_side=FLAT_FULL_SIZE, rect=rect,
                                            progress=lambda f: job.say(f"합친 사진을 그리는 중 {int(f * 100)}%"))
        if not square:
            rgb, cover, (le, to) = fm.crop(rgb, cover)
            job.result = rgb
            return {"w": int(rgb.shape[1]), "h": int(rgb.shape[0]), "count": len(idx)}
        # FlatMontageDialog.result: the picture on a square map, with the angle that map spans (roughly)
        n = min(rgb.shape[:2])
        rgb, cover = np.ascontiguousarray(rgb[:n, :n]), cover[:n, :n]
        angle = min(math.radians(170.0), n / 2.0 / k * shots[0].tmax)
        geom = mt.MapGeometry(n, angle)
        sp = tuple(round(v, 1) for v in mt.coverage_span(cover, angle))
        disc = entries[b][0].disc
        if disc is not None:
            m = fm.matrix(entries[b][0].circle, rhos[b], fl.places[b], k, x0, y0)
            disc = tuple(float(v) for v in m @ np.array([disc[0], disc[1], 1.0]))
        eyes = {entries[i][0].laterality for i in idx} - {None, ""}
        fov = round(2 * math.degrees(angle), 1)
        d = _flat_definition(shots, fl) | {"span": list(sp), "fov_deg": fov}
        job.result = _Result(rgb=rgb, geom=geom, fov_deg=fov, span=sp, disc=disc, definition=d,
                             image_ids=[shots[i].image_id for i in idx],
                             laterality=eyes.pop() if len(eyes) == 1 else None, flat=True)
        return {"w": n, "h": n, "size": n, "span": list(sp), "span_text": mt.span_text(sp), "count": len(idx)}

    return _start(req, "flat_final", run)


# =====================================================================================================
# the montage made: into the patient's record, as a file, as a picture
# =====================================================================================================
def save_montage(req, res: _Result) -> int:
    """main_window._save_montage: a new photo of the patient — modality 몽타주, its eye geometry
    (equidistant, internal field of view) for the 3D view and measurements, and the arrangement for
    다시 편집."""
    ids = [i for i in res.image_ids if i is not None]
    rows = [req.db.get_image(i) for i in ids]
    if not rows or any(r is None for r in rows):
        raise EditError(DELETED)
    ref_id = res.definition["shots"][res.definition.get("ref", 0)].get("image_id")
    base = next((r for r in rows if r["id"] == ref_id), rows[0])
    meta = json.loads(base["meta_json"] or "{}")
    meta.update(derived_from=ids, montage=res.definition)
    cx, cy, r = res.geom.circle()
    return req.add_derived(
        base, res.rgb, f"몽타주 {len(ids)}장 ({mt.span_text(res.span)})", suffix="몽타주", derived_from=ids,
        laterality=res.laterality or base["laterality"], modality="montage", fov_deg=res.fov_deg,
        fov_type="internal", projection="equidistant", circle_cx=cx, circle_cy=cy, circle_r=r,
        disc_x=res.disc[0] if res.disc else None, disc_y=res.disc[1] if res.disc else None, meta_json=meta)


@action("montage", "save", method="POST", write=True)
def save(req):
    """환자 기록에 저장: the montage a ``final`` (or a square ``flat_final``) job made, as a new photo."""
    job = _job(req)
    res = job.result
    if not isinstance(res, _Result):
        raise ValueError("job: not a montage for the record")
    new_id = save_montage(req, res)
    n = len([i for i in res.image_ids if i is not None])
    if res.flat:
        text = f"환자 기록에 합친 사진을 저장했습니다 ({res.geom.size}×{res.geom.size})"
    else:
        text = (f"환자 기록에 몽타주를 저장했습니다 ({res.geom.size}×{res.geom.size}, "
                f"촬영 범위 {mt.span_text(res.span)}) — 3D 안구에서도 볼 수 있습니다")
    return {"id": new_id, "text": text, "count": n, "size": res.geom.size}


def _pixels(job: _Job) -> np.ndarray:
    return job.result.rgb if isinstance(job.result, _Result) else job.result


@action("montage", "picture")
def picture(req):
    """A job's picture (완성 미리보기, the montage) — at most ``max`` pixels across (0: as it is)."""
    rgb = _pixels(_job(req))
    side = req.int("max", 0)
    h, w = rgb.shape[:2]
    if side > 0 and max(h, w) > side:
        k = side / max(h, w)
        rgb = mt.cv2.resize(rgb, (max(1, round(w * k)), max(1, round(h * k))), interpolation=mt.cv2.INTER_AREA)
    return Reply.png(rgb) if req.str("fmt") == "png" else Reply.jpeg(rgb, 92)


@action("montage", "file")
def file(req):
    """파일로 저장: a job's montage as PNG or JPEG (``fmt`` "png" | "jpg")."""
    rgb = _pixels(_job(req))
    jpg = req.str("fmt", "png").lower() in ("jpg", "jpeg")
    buf = io.BytesIO()
    if jpg:
        Image.fromarray(np.ascontiguousarray(rgb)).save(buf, "JPEG", quality=95)
    else:
        Image.fromarray(np.ascontiguousarray(rgb)).save(buf, "PNG", compress_level=6)
    stem = "".join(c for c in req.str("name") or "" if c.isascii() and (c.isalnum() or c in "._-")) or "montage"
    return Reply.file(buf.getvalue(), "image/jpeg" if jpg else "image/png", f"{stem}.{'jpg' if jpg else 'png'}")
