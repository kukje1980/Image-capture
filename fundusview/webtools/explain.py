"""환자 설명 on the web page (t_explain.js): 진료실 설명 모드 · 환자용 한 장 요약 · 시야 시뮬레이션 · 질환 설명 그림 ·
질환 샘플 · 환자 화면 · 대기실 화면 — the viewer's explain_mode.py, patient_views.py, disease_view.py,
mechanism_view.py, sample_compare.py and waiting_room.py, answered with the viewer's own Qt-free modules
(fieldsim, fieldcompare, changemap, handout, diseases, disease_art, samples, pins, photos).

What the viewer draws with QPainter is drawn by the browser (canvas 2D, the same sizes, colours and words):
the page asks here for the parts — the pictures numpy makes (a disease's fundus · section · sight, the
simulated scene, the photo with its numbered pins) and the words — and lays them out as the viewer does.
Two drawings are written again here without Qt:

* ``pinned_photo`` · ``sight_picture`` (ui/patient_views.py — cv2 already);
* the 기전 drawings (ui/mechanism_view.py): the same code, drawing into :class:`_Recorder` — a stand-in
  for QPainter that writes down what is drawn (lines, ellipses, paths, labels …) for the page to draw on a
  canvas. Its random numbers are numpy's, as in the viewer, so the blood cells lie where they lie there.

환자 화면: the page of the doctor posts what it shows (``screen``), the patient's screen — a second window,
or a tablet logged in with the same password — asks for it (``screen?since=`` waits for the next change).
Nothing here changes the photo library: the sample photos live in a folder of their own (samples.py).
"""
from __future__ import annotations

import colorsys
import json
import math
import re
import tempfile
import threading
import time
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .. import changemap as CM
from .. import disease_art as A
from .. import diseases as D
from .. import fieldcompare as FC
from .. import fieldsim as F
from .. import glaucoma as G
from .. import handout as H
from .. import imaging, photos, pins
from ..edits import EditError
from ..models import MODALITY_LABELS
from ..profiles import get_profile
from ..samples import MARKS_MAX, NAME_MAX, PHOTO_EXTS, SampleLibrary, folder_name
from . import Reply, action

SHOW_MAX = 2400               # a photo sent to the page for showing: at most this long
EYE_WORDS = {"OD": "오른쪽 눈", "OS": "왼쪽 눈"}
NOT_COMPARED = ("anterior", "disc", "glaucoma", "montage")


# ==================================================================================================
# a little memory: what took long to make, kept for the next requests of the same page
# ==================================================================================================
_memo: OrderedDict = OrderedDict()
_memo_lock = threading.Lock()


def _memo_get(key, make, keep: int = 8):
    with _memo_lock:
        hit = _memo.get(key)
        if hit is not None:
            _memo.move_to_end(key)
            return hit
    value = make()
    with _memo_lock:
        _memo[key] = value
        while len(_memo) > keep:
            _memo.popitem(last=False)
    return value


def _row_key(web, row) -> tuple:
    """What a picture made of a photo depends on (another version of the row: made again)."""
    return (id(web), row["id"], tuple(row[k] for k in row.keys()) if hasattr(row, "keys") else tuple(row))


# ==================================================================================================
# a photo as the viewer's window knows it (main_window.py's helpers, without Qt)
# ==================================================================================================
def _side(row) -> str | None:
    """OD · OS of a photo: as stored, else from the side its disc is on (main_window._glaucoma_eye)."""
    if row["laterality"] in ("OD", "OS"):
        return row["laterality"]
    if row["disc_x"] is not None and row["circle_r"]:
        return imaging.laterality_from_disc((row["disc_x"], row["disc_y"]),
                                            (row["circle_cx"], row["circle_cy"], row["circle_r"]))
    return None


def _pins_of(row) -> list:
    return pins.from_meta(photos.meta_of(row))


def _where(row, pin):
    _circle, disc, fovea = photos.marks_of(row)
    return pins.where(pin.x, pin.y, photos.camera(row), fovea=fovea, disc=disc, laterality=row["laterality"])


def _pin_texts(row) -> list[tuple[float, float, str]]:
    """The photo's pins as the views show them: pixel, and "11시 · 유두에서 9.2 mm" (+ the note)."""
    out = []
    for pin in _pins_of(row):
        text = _where(row, pin).short
        out.append((pin.x, pin.y, f"{text} — {pin.note}" if pin.note else text))
    return out


def _patient_bits(db, row) -> tuple[str, str]:
    """``("홍길동 · ID 1234", "1234")`` of a photo's patient ("미분류" · "" without one)."""
    p = db.get_patient(row["patient_ref"]) if row["patient_ref"] else None
    if p is None:
        return "미분류", ""
    return f"{p['name'] or '(이름 없음)'} · ID {p['patient_id']}", p["patient_id"] or ""


def _explain_caption(row) -> str:
    """Which eye, the day, the kind of photo — never the name (the patient's screen)."""
    eye = EYE_WORDS.get(row["laterality"] or "", "")
    return "  ·  ".join(x for x in (eye, row["exam_date"] or "", MODALITY_LABELS.get(row["modality"] or "", "")) if x)


def _caption(row) -> str:
    kind = MODALITY_LABELS.get(row["modality"] or "", "")
    return " · ".join(x for x in (row["laterality"] or "", row["exam_date"] or "", kind) if x)


def _sight_parts(row, rgb):
    """``(pins, camera, where the patient looks, how that was found)`` of a photo, for 시야 시뮬레이션."""
    have = _pins_of(row)
    _circle, disc, fovea = photos.marks_of(row)
    cam = photos.camera(row)
    centre, how = F.centre_of(cam, fovea=fovea, disc=disc, laterality=row["laterality"],
                              size=(rgb.shape[1], rgb.shape[0]))
    return have, cam, centre, how


def _fellow_row(db, first, eye: str | None):
    """The photo of the other eye (main_window._fellow_row): its disc found, of the same day if there is one."""
    from .. import fellow

    if first["patient_ref"] is None or eye not in ("OD", "OS"):
        return None
    return fellow.pick(db.images_for_patient(first["patient_ref"]), eye, first["exam_date"] or "", eye_of=_side,
                       usable=lambda r: (r["disc_x"] is not None and r["id"] != first["id"]
                                         and r["modality"] not in NOT_COMPARED))


def _earlier_photo(db, row):
    """The same eye's last photo taken on an earlier day (None: none, or not a photo to compare)."""
    if row["patient_ref"] is None or row["modality"] in NOT_COMPARED:
        return None
    eye = _side(row)
    if eye not in ("OD", "OS"):
        return None
    day = row["exam_date"] or ""
    earlier = [r for r in db.images_for_patient(row["patient_ref"])
               if r["id"] != row["id"] and r["modality"] not in NOT_COMPARED
               and _side(r) == eye and (r["exam_date"] or "") < day and r["exam_date"]]
    return max(earlier, key=lambda r: (r["exam_date"], r["exam_time"] or "", r["id"])) if earlier else None


def _small(rgb: np.ndarray, side: int = SHOW_MAX) -> tuple[np.ndarray, float]:
    """``rgb`` at most ``side`` long, and the factor it was made smaller by."""
    k = min(1.0, side / float(max(rgb.shape[:2])))
    if k >= 1.0:
        return rgb, 1.0
    return cv2.resize(rgb, (max(1, round(rgb.shape[1] * k)), max(1, round(rgb.shape[0] * k))),
                      interpolation=cv2.INTER_AREA), k


def _state(req) -> dict:
    """The processing the page shows a photo with (view.js newState): ``st`` as JSON."""
    st = req.get("st")
    if isinstance(st, str):
        try:
            st = json.loads(st) if st else {}
        except ValueError:
            raise ValueError("st") from None
    return st if isinstance(st, dict) else {}


def _shown(rgb: np.ndarray, st: dict) -> np.ndarray:
    """The photo as the main screen shows it (main_window._display_rgb): processing steps, channel filter,
    tones — not turned (turning is the view's)."""
    ops = [o for o in (st.get("ops") or []) if o in imaging.OPS][:12]
    channel = st.get("channel") if st.get("channel") in ("rgb", "red", "green", "blue", "redfree") else "rgb"
    out = imaging.channel_image(imaging.apply_ops(rgb, ops), channel)

    def num(key, default):
        try:
            v = float(st.get(key, default))
        except (TypeError, ValueError):
            return default
        return v if math.isfinite(v) else default
    levels = st.get("levels") if isinstance(st.get("levels"), list) and len(st.get("levels")) == 2 else [0, 255]
    try:
        levels = (int(levels[0]), int(levels[1]))
    except (TypeError, ValueError):
        levels = (0, 255)
    return imaging.tone(out, brightness=num("bright", 0) / 200.0, contrast=num("contrast", 100) / 100.0,
                        gamma=num("gamma", 100) / 100.0, invert=bool(st.get("invert")), auto=bool(st.get("auto")),
                        levels=levels)


def _masked(row, rgb: np.ndarray) -> np.ndarray:
    """Black outside the photo's circle (main_window._sample_photo(masked=True)): what a camera writes there —
    the patient's name, ID — does not go along."""
    circle = photos.marks_of(row)[0]
    if circle is None:
        c = imaging.detect_circle(rgb)
        circle = c if c else None
    if circle is not None:
        cx, cy, r = circle
        h, w = rgb.shape[:2]
        yy, xx = np.ogrid[:h, :w]
        rgb = rgb.copy()
        rgb[(xx - cx) ** 2 + (yy - cy) ** 2 > (r * 1.01) ** 2] = 0
    return rgb


# ==================================================================================================
# 시야 시뮬레이션 (ui/patient_views.py — pinned_photo · sight_picture, cv2 already)
# ==================================================================================================
def pinned_photo(rgb: np.ndarray, pin_list, centre, height: int) -> np.ndarray:
    """The photo ``height`` pixels high with its pins numbered and a cross where the patient looks."""
    k = height / rgb.shape[0]
    out = cv2.resize(rgb, (max(1, round(rgb.shape[1] * k)), height), interpolation=cv2.INTER_AREA).copy()
    t = max(1, height // 260)
    if centre is not None:
        c, arm = (int(centre[0] * k), int(centre[1] * k)), max(6, height // 40)
        for color, thick in (((0, 0, 0), t + 2), ((255, 255, 255), t)):
            cv2.line(out, (c[0] - arm, c[1]), (c[0] + arm, c[1]), color, thick, cv2.LINE_AA)
            cv2.line(out, (c[0], c[1] - arm), (c[0], c[1] + arm), color, thick, cv2.LINE_AA)
    r = max(7, height // 45)
    for n, pin in enumerate(pin_list, 1):
        p = (int(pin.x * k), int(pin.y * k))
        cv2.circle(out, p, r, (0, 0, 0), -1, cv2.LINE_AA)
        cv2.circle(out, p, r - 2, (255, 214, 10), -1, cv2.LINE_AA)
        scale = r / 16.0
        (tw, th), _b = cv2.getTextSize(str(n), cv2.FONT_HERSHEY_SIMPLEX, scale, max(1, t))
        cv2.putText(out, str(n), (p[0] - tw // 2, p[1] + th // 2), cv2.FONT_HERSHEY_SIMPLEX, scale, (20, 20, 20),
                    max(1, t), cv2.LINE_AA)
    return out


def sight_picture(rgb: np.ndarray, pin_list, centre, spots, *, size_deg: float, depth: float,
                  scene_w: int = 900) -> tuple[np.ndarray, np.ndarray]:
    """``(both, scene)``: the pinned photo beside the simulated scene (one picture), and the scene alone."""
    scene = F.simulate(G.sample_scene(scene_w), spots, size_deg=size_deg, depth=depth)
    photo = pinned_photo(rgb, pin_list, centre, scene.shape[0])
    gap = 14
    both = np.zeros((scene.shape[0], photo.shape[1] + gap + scene.shape[1], 3), np.uint8)
    both[:, :photo.shape[1]] = photo
    both[:, photo.shape[1] + gap:] = scene
    return both, scene


SIGHT_ABOUT = {"fovea": "사진에서 찾은 황반(중심와)", "expected": "유두 위치로 짐작한 황반 자리",
               "image": "사진 가운데 (황반 · 유두 위치를 몰라서)"}


def _sight_of(req):
    """``(row, rgb, pins, centre, spots, how)`` of the photo asked — the words when it has no pins."""
    row = req.row("id")
    rgb = req.pixels(row)
    have, cam, centre, how = _sight_parts(row, rgb)
    if not have:
        raise EditError(F.NO_PINS)
    return row, rgb, have, centre, F.spots(have, cam, centre, width=rgb.shape[1]), how


@action("explain", "sight")
def sight(req):
    """이 환자의 시야 시뮬레이션: the words of the window (patient_views.SightDialog)."""
    row, _rgb, have, _centre, spots, how = _sight_of(req)
    half = F.half_width(spots)
    lines = F.describe(spots)
    gone = len(have) - len(spots)
    if gone:
        lines.append(f"핀 {gone}개는 사진의 시야 밖이라 그리지 않았습니다")
    who, pid = _patient_bits(req.db, row)
    title = "  ·  ".join(x for x in (who, row["laterality"] or "", row["exam_date"] or "") if x)
    stem = "_".join(x for x in (pid, row["laterality"] or "", row["exam_date"] or "") if x) or "시야"
    return {
        "title": "이 환자의 시야 시뮬레이션" + (f" — {title}" if title else ""),
        "lines": "\n".join(lines) if lines else "핀이 없습니다",
        "how": (f"왼쪽: 사진과 병변 핀 (흰 십자 = 환자가 보는 곳 — {SIGHT_ABOUT[how]}). 오른쪽: 환자가 보는 풍경 "
                f"(가로 {half * 2:.0f}°). 망막의 위쪽 병변은 시야의 아래쪽에 나타납니다."),
        "warn": F.NOTE + " 얼룩의 크기와 진하기는 직접 정한 값입니다.",
        "size": list(F.SIZE_DEG), "depth": [20, 100, 85, 5], "stem": stem, "half": half,
        "ascii_stem": "_".join(x for x in (pid, row["laterality"] or "", row["exam_date"] or "") if x),
    }


@action("explain", "sight_picture")
def sight_picture_action(req):
    """The picture of 시야 시뮬레이션: the photo with its pins beside the scene (얼룩 크기 ``size``°, 진하기 ``depth``%)."""
    _row, rgb, have, centre, spots, _how = _sight_of(req)
    size = min(F.SIZE_DEG[1], max(F.SIZE_DEG[0], req.float("size", F.SIZE_DEG[2])))
    depth = min(100.0, max(20.0, req.float("depth", 85.0)))
    with req.work():
        both, _scene = sight_picture(rgb, have, centre, spots, size_deg=size, depth=depth / 100.0)
    return Reply.png(both)


# ==================================================================================================
# 환자용 한 장 요약 (main_window._build_handout · patient_views.HandoutDialog): the parts of the page
# ==================================================================================================
def _clinic(settings) -> tuple:
    """설정 → 일반 → 병원: (name, phone · address, logo RGB or None)."""
    import os

    logo = None
    if settings.clinic_logo and os.path.isfile(settings.clinic_logo):
        try:
            logo = imaging.downscale(imaging.load_rgb(settings.clinic_logo), 600)
        except Exception:
            logo = None
    return settings.clinic_name.strip(), settings.clinic_info.strip(), logo


def _handout(req, row) -> dict:
    """What goes on the page of ``row`` (the pictures as arrays, the words), made once a while."""
    def make():
        rgb = req.pixels(row)
        sight = None
        have, cam, centre, _how = _sight_parts(row, rgb)
        shown = imaging.downscale(rgb, 1400)
        with req.work():
            if have:
                found = F.spots(have, cam, centre, width=rgb.shape[1])
                if found:
                    sight = (F.simulate(G.sample_scene(600), found), F.describe(found))
                shown = pinned_photo(rgb, have, centre, shown.shape[0])
        pics = [(shown, _caption(row))]
        other = _fellow_row(req.db, row, _side(row))
        if other is not None and (other["exam_date"] or "") == (row["exam_date"] or ""):
            other_rgb = req.web.load(other)
            if other_rgb is not None:
                pics.append((imaging.downscale(other_rgb, 1400), _caption(other)))
        who, pid = _patient_bits(req.db, row)
        prof = get_profile(row["profile"])
        device = H.device_sentence(row["device"] or prof.name, photos.field_of(row),
                                   row["fov_type"] or prof.fov_type)
        eye = EYE_WORDS.get(_side(row) or "", "")
        marks = []
        for n, pin in enumerate(have, 1):
            text = _where(row, pin).short + (f" — {pin.note}" if pin.note else "")
            marks.append((n, f"{eye} — {text}" if eye else text))
        clinic, info, logo = _clinic(req.settings)
        return {"patient": who, "exam": f"검사일 {row['exam_date'] or '-'}", "photos": pics, "sight": sight,
                "stem": H.file_stem(pid, row["exam_date"]), "pid": pid, "day": row["exam_date"] or "",
                "device": device, "marks": marks, "clinic": clinic, "clinic_info": info, "logo": logo}
    s = req.settings
    return _memo_get(("handout", _row_key(req.web, row), s.clinic_name, s.clinic_info, s.clinic_logo), make)


@action("explain", "handout")
def handout(req):
    """환자용 한 장 요약 of the photo ``id``: the words of the page and of the window; the pictures are
    ``handout_picture?part=photo0|photo1|sight|logo``."""
    row = req.row("id")
    h = _handout(req, row)
    size = lambda a: None if a is None else [int(a.shape[1]), int(a.shape[0])]   # noqa: E731
    return {
        "patient": h["patient"], "exam": h["exam"], "stem": h["stem"], "pid": h["pid"], "day": h["day"],
        "photos": [{"caption": c, "size": size(a)} for a, c in h["photos"]],
        "sight": None if h["sight"] is None else {"lines": list(h["sight"][1]), "size": size(h["sight"][0])},
        "device": h["device"], "marks": [[n, t] for n, t in h["marks"]],
        "clinic": h["clinic"], "clinic_info": h["clinic_info"], "logo": size(h["logo"]),
        "title": H.TITLE, "note_model": H.NOTE_MODEL, "footer": H.FOOTER, "memo_max": H.MEMO_MAX,
        "memo_lines": H.MEMO_LINES, "marks_max": H.MARKS_MAX, "sight_note": F.NOTE,
        "diseases": [{"name": d.name, "stages": [st.name for st in d.stages]} for d in D.DISEASES[1:]],
    }


@action("explain", "handout_picture")
def handout_picture(req):
    row = req.row("id")
    h = _handout(req, row)
    part = req.str("part")
    if part in ("photo0", "photo1"):
        i = int(part[-1])
        if i >= len(h["photos"]):
            raise LookupError(part)
        return Reply.jpeg(h["photos"][i][0], 94)
    if part == "sight" and h["sight"] is not None:
        return Reply.png(h["sight"][0])
    if part == "logo" and h["logo"] is not None:
        return Reply.png(h["logo"])
    raise LookupError(part)


# ==================================================================================================
# 진료실 설명 모드 (main_window.open_explain_mode · explain_mode.py): what each scene needs
# ==================================================================================================
def _wide(row):
    """초광각 vs 일반 (fieldcompare.py — main_window._wide_field · _wide_scene) for a wide-field photo:
    ``(camera, outline, label, sentence, circle)`` or None. The outline: the 45° field's edge in the photo's
    pixels; circle: the photo's round field ``(cx, cy, r)`` when known (how far the field opens out)."""
    cam = photos.camera(row)
    if not FC.worth_showing(cam) or photos.piece_deg(row) is not None:   # (a piece of an Optos photo)
        return None
    circle, disc, fovea = photos.marks_of(row)
    centre = FC.aim(cam, disc=disc, fovea=fovea)
    pts = FC.outline(cam, centre) if centre is not None else None
    if pts is None:
        return None
    prof = get_profile(row["profile"])
    name = row["device"] or prof.name
    label = f"이 장비{(' — ' + name) if name else ''} (약 {FC.internal_fov(cam):.0f}°)"
    return cam, pts, label, FC.sentence(cam), circle


def _wide_words(row) -> dict | None:
    """What the page draws 초광각 vs 일반 with (explain_mode.WideScene · field_overlay.FieldOverlay): the two
    buttons' words, the 45° outline (photo pixels) and the photo's circle — the page lays a shade with a hole of
    the outline's shape on the photo and opens it out (0.13.42)."""
    wide = _wide(row)
    if wide is None:
        return None
    _cam, pts, label, sentence, circle = wide
    return {"label": label, "sentence": sentence, "pts": [[round(float(x), 1), round(float(y), 1)] for x, y in pts],
            "circle": None if circle is None else [float(v) for v in circle]}


@action("explain", "wide")
def wide(req):
    """광각 비교 of the photo ``id`` (a wide-field photo — else 404): the 45° outline and the words, for drawing
    it on the photo being looked at (main_window.toggle_wide_compare, 0.13.43)."""
    got = _wide_words(req.row("id"))
    if got is None:
        raise LookupError("wide")
    return got


@action("explain", "scenes")
def scenes(req):
    """The scenes of 설명 모드 for the photo ``id``: ① 사진 · 표시한 곳 (its caption and pins) · 초광각 vs 일반 (a
    wide-field photo: the 45° field opening out — 0.13.42) · 예전 사진과 비교 (an earlier photo of the eye) · 질환 설명 ·
    환자가 보는 모습 (with pins). (The 3D 안구 scene went in 0.13.42.) ``smooth``: 보기 → 부드러운 움직임."""
    row = req.row("id")
    marks = [{"x": x, "y": y, "text": t} for x, y, t in _pin_texts(row)]
    old = _earlier_photo(req.db, row)
    return {
        "id": row["id"], "caption": _explain_caption(row), "marks": marks,
        "width": row["width"], "height": row["height"], "smooth": bool(getattr(req.settings, "smooth_motion", True)),
        "wide": _wide_words(row),
        "compare": None if old is None else {"old_id": old["id"], "old": f"{old['exam_date']} (예전)",
                                             "new": f"{row['exam_date'] or ''} (지금)"},
        "sight": bool(marks), "no_pins": ("이 사진에는 표시한 곳(병변 핀)이 없습니다 — 사진의 한 곳을 가리키려면 "
                                          "영상 처리 툴바의 [병변 핀]으로 꽂아 두세요."),
    }


@action("explain", "photo")
def photo(req):
    """A photo as 설명 모드 shows it (the photo itself, at most ``SHOW_MAX`` long); ``narrow=1``: as an ordinary
    45° camera would have taken it (초광각 vs 일반 — the yellow outline's part lit)."""
    row = req.row("id")
    rgb = req.pixels(row)
    with req.work():
        small, k = _small(rgb)
        if req.bool("narrow"):
            wide = _wide(row)
            if wide is None:
                raise LookupError("wide")
            small = FC.picture(small, wide[1] * k)
    out = Reply.jpeg(small, 92)
    out.headers["X-Source-Size"] = f"{rgb.shape[1]},{rgb.shape[0]}"     # (the pins are in the photo's own pixels)
    return out


@action("explain", "shown")
def shown(req):
    """The photo ``id`` as the main screen shows it (``st``: its processing) — 질환 샘플과 비교's 환자 사진."""
    row = req.row("id")
    rgb = req.pixels(row)
    with req.work():
        small, _k = _small(rgb)
        out = _shown(small, _state(req))
    return Reply.jpeg(out, 92)


def _compare(req, row):
    """예전 사진과 비교: ``(old_warped, new, darker, brighter, how, old_row)`` at most ``SHOW_MAX`` long."""
    old_row = _earlier_photo(req.db, row)
    if old_row is None:
        raise LookupError("earlier")

    def make():
        old = req.web.load(old_row)
        if old is None:
            raise EditError("예전 사진과 맞추지 못했습니다 — 예전 사진을 열 수 없습니다")
        rgb = req.pixels(row)
        oc, od, of = photos.marks_of(old_row)
        nc, nd, nf = photos.marks_of(row)
        with req.work():
            fit = CM.register(old, rgb, old_circle=oc, new_circle=nc, old_marks=(od, of), new_marks=(nd, nf))
            warped, there = CM.applied(old, fit, rgb.shape)
            darker, brighter = CM.difference(rgb, warped, there)
            new_s, _k = _small(rgb)
            old_s = cv2.resize(warped, (new_s.shape[1], new_s.shape[0]), interpolation=cv2.INTER_AREA)
        return old_s, new_s, darker, brighter, fit.how, old_row
    return _memo_get(("compare", _row_key(req.web, row), _row_key(req.web, old_row)), make, keep=6)


@action("explain", "compare")
def compare(req):
    """예전 사진과 비교 (설명 모드): the earlier photo laid onto today's — how they were matched."""
    row = req.row("id")
    _o, _n, _d, _b, kind, old_row = _compare(req, row)
    return {"how": kind, "old": f"{old_row['exam_date']} (예전)", "new": f"{row['exam_date'] or ''} (지금)",
            "note": ("두 사진의 혈관을 맞춰 겹쳤습니다. " if kind == "vessels" else
                     "혈관으로 맞추지 못해 유두 · 황반 위치로 겹쳤습니다 — 조금 어긋날 수 있습니다. " if kind == "landmarks" else
                     "두 사진을 맞추지 못했습니다 — 겹친 위치가 다를 수 있습니다. ") + CM.NOTE}


@action("explain", "compare_picture")
def compare_picture(req):
    """``part=old|new`` of 예전 사진과 비교, ``marks=1``: with 달라진 곳 coloured (changemap.marked)."""
    row = req.row("id")
    old, new, darker, brighter, _how, _old_row = _compare(req, row)
    img = old if req.str("part") == "old" else new
    if req.bool("marks"):
        img = CM.marked(img, darker, brighter)
    return Reply.jpeg(img, 92)


# ==================================================================================================
# 기전 그림 (ui/mechanism_view.py) without Qt: the same drawing code, drawing into a recorder — the page
# draws what it wrote down on a canvas (t_explain_paint.js, replay). The stand-ins below take the
# QPainter calls the drawings make, by the same names.
# ==================================================================================================
def _r(v: float) -> float:
    return round(float(v), 3)


def _xy(args) -> tuple[float, float]:
    if len(args) == 1:
        a = args[0]
        return (a.x(), a.y()) if isinstance(a, QPointF) else (float(a[0]), float(a[1]))
    return float(args[0]), float(args[1])


class QPointF:
    """A point (QPointF's stand-in)."""
    __slots__ = ("_x", "_y")

    def __init__(self, x=0.0, y=0.0):
        if isinstance(x, QPointF):
            x, y = x._x, x._y
        self._x, self._y = float(x), float(y)

    def x(self) -> float:
        return self._x

    def y(self) -> float:
        return self._y

    def __add__(self, o):
        return QPointF(self._x + o._x, self._y + o._y)

    def __sub__(self, o):
        return QPointF(self._x - o._x, self._y - o._y)

    def __mul__(self, k):
        return QPointF(self._x * k, self._y * k)

    __rmul__ = __mul__

    def __truediv__(self, k):
        return QPointF(self._x / k, self._y / k)

    def manhattanLength(self) -> float:
        return abs(self._x) + abs(self._y)


class QRectF:
    """A rectangle (QRectF's stand-in): x, y, width, height."""
    __slots__ = ("_x", "_y", "_w", "_h")

    def __init__(self, x=0.0, y=0.0, w=0.0, h=0.0):
        self._x, self._y, self._w, self._h = float(x), float(y), float(w), float(h)

    def left(self) -> float:
        return self._x

    def top(self) -> float:
        return self._y

    def width(self) -> float:
        return self._w

    def height(self) -> float:
        return self._h

    def right(self) -> float:
        return self._x + self._w

    def bottom(self) -> float:
        return self._y + self._h

    def topLeft(self) -> QPointF:
        return QPointF(self._x, self._y)

    def center(self) -> QPointF:
        return QPointF(self._x + self._w / 2, self._y + self._h / 2)

    def spec(self) -> list:
        return [_r(self._x), _r(self._y), _r(self._w), _r(self._h)]


class QColor:
    """A colour (QColor's stand-in): red, green, blue, alpha 0 … 255; darker · lighter as Qt makes them
    (through HSV: the value divided or multiplied by the factor)."""
    __slots__ = ("r", "g", "b", "a")

    def __init__(self, r=0, g=0, b=0, a=255):
        if isinstance(r, QColor):
            r, g, b, a = r.r, r.g, r.b, r.a
        self.r, self.g, self.b, self.a = int(r), int(g), int(b), int(a)

    def red(self) -> int:
        return self.r

    def green(self) -> int:
        return self.g

    def blue(self) -> int:
        return self.b

    def alpha(self) -> int:
        return self.a

    def setAlpha(self, a: int) -> None:
        self.a = int(a)

    def _value(self, k: float) -> "QColor":
        h, s, v = colorsys.rgb_to_hsv(self.r / 255.0, self.g / 255.0, self.b / 255.0)
        v *= k
        if v > 1.0:                               # (lighter past white: less saturated, as Qt does)
            s = max(0.0, s - (v - 1.0))
            v = 1.0
        r, g, b = colorsys.hsv_to_rgb(h, s, v)
        return QColor(round(r * 255), round(g * 255), round(b * 255), self.a)

    def darker(self, factor: int = 200) -> "QColor":
        return self.lighter(10000 / factor) if factor < 100 else self._value(100.0 / factor)

    def lighter(self, factor: int = 150) -> "QColor":
        return self.darker(10000 / factor) if factor < 100 else self._value(factor / 100.0)

    def spec(self) -> list:
        return [self.r, self.g, self.b, self.a]


class Qt:
    """The few enums the drawings use (in the page's canvas words)."""
    class PenStyle:
        NoPen, SolidLine, DashLine = "none", "solid", "dash"

    class PenCapStyle:
        FlatCap, SquareCap, RoundCap = "butt", "square", "round"

    class PenJoinStyle:
        BevelJoin, MiterJoin, RoundJoin = "bevel", "miter", "round"

    class BrushStyle:
        NoBrush = None


class QPen:
    """A pen (QPen's stand-in): Qt's defaults — square caps, bevelled joins."""

    def __init__(self, color, width: float = 1.0, style: str = Qt.PenStyle.SolidLine,
                 cap: str = Qt.PenCapStyle.SquareCap, join: str = Qt.PenJoinStyle.BevelJoin):
        self.color, self.width, self.style, self.cap, self.join = QColor(color), float(width), style, cap, join


def QPolygonF(points) -> list:                    # noqa: N802 — a polygon: its points
    return [QPointF(p) for p in points]


def _bezier_point(b, t: float) -> tuple[float, float]:
    """QBezier::pointAt."""
    m = 1.0 - t
    out = []
    for k in (0, 1):
        a = b[0][k] * m + b[1][k] * t
        c = b[1][k] * m + b[2][k] * t
        d = b[2][k] * m + b[3][k] * t
        a = a * m + c * t
        c = c * m + d * t
        out.append(a * m + c * t)
    return out[0], out[1]


def _bezier_length(b, error: float = 0.01) -> float:
    """QBezier::length: the control polygon split in halves until it lies within ``error`` of the chord."""
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = b
    ln = math.hypot(x2 - x1, y2 - y1) + math.hypot(x3 - x2, y3 - y2) + math.hypot(x4 - x3, y4 - y3)
    chord = math.hypot(x4 - x1, y4 - y1)
    if ln - chord > error:
        cx, cy = (x2 + x3) * 0.5, (y2 + y3) * 0.5
        l2 = ((x1 + x2) * 0.5, (y1 + y2) * 0.5)
        r3 = ((x3 + x4) * 0.5, (y3 + y4) * 0.5)
        l3 = ((l2[0] + cx) * 0.5, (l2[1] + cy) * 0.5)
        r2 = ((r3[0] + cx) * 0.5, (r3[1] + cy) * 0.5)
        mid = ((l3[0] + r2[0]) * 0.5, (l3[1] + r2[1]) * 0.5)
        return _bezier_length(((x1, y1), l2, l3, mid), error) + _bezier_length((mid, r2, r3, (x4, y4)), error)
    return ln


class QPainterPath:
    """A path (QPainterPath's stand-in): what it is made of, for the page; and a point and the angle at a
    share of its length, measured as Qt measures them (``_tube`` puts its blood cells by them)."""

    def __init__(self, start=None):
        self.el: list = []
        self._start = (0.0, 0.0)
        if start is not None:
            self.moveTo(start)

    def moveTo(self, *a) -> None:
        x, y = _xy(a)
        self.el.append(["M", x, y])
        self._start = (x, y)

    def lineTo(self, *a) -> None:
        self.el.append(["L", *_xy(a)])

    def quadTo(self, *a) -> None:
        c, end = (_xy(a[:2]), _xy(a[2:])) if len(a) == 4 else (_xy(a[:1]), _xy(a[1:]))
        self.el.append(["Q", *c, *end])

    def cubicTo(self, *a) -> None:
        pts = [_xy(a[:1]), _xy(a[1:2]), _xy(a[2:])] if len(a) == 3 else [a[0:2], a[2:4], a[4:6]]
        self.el.append(["C", *pts[0], *pts[1], *pts[2]])

    def closeSubpath(self) -> None:
        self.el.append(["Z"])

    def addEllipse(self, c, rx: float, ry: float) -> None:
        self.el.append(["E", c.x(), c.y(), rx, ry])

    def addRect(self, rect: QRectF) -> None:
        self.el.append(["R", *rect.spec()])

    def addRoundedRect(self, rect: QRectF, rx: float, ry: float) -> None:
        self.el.append(["RR", *rect.spec(), rx, ry])

    def subtracted(self, other) -> "_Region":
        return _Region("diff", self, other)

    def intersected(self, other) -> "_Region":
        return _Region("and", self, other)

    def spec(self) -> dict:
        return {"d": [[e[0], *(_r(v) for v in e[1:])] for e in self.el]}

    # -- measured as Qt does (QPainterPath::length · bezierAtT · pointAtPercent · angleAtPercent) --------
    def _pieces(self) -> list:
        out, cur = [], (0.0, 0.0)
        for e in self.el:
            if e[0] == "M":
                cur = (e[1], e[2])
            elif e[0] == "L":
                end = (e[1], e[2])
                d = (end[0] - cur[0], end[1] - cur[1])
                b = (cur, (cur[0] + d[0] / 3, cur[1] + d[1] / 3), (cur[0] + 2 * d[0] / 3, cur[1] + 2 * d[1] / 3), end)
                out.append((b, math.hypot(*d)))
                cur = end
            elif e[0] in ("Q", "C"):
                if e[0] == "Q":                       # (Qt keeps a quadratic as the cubic it is)
                    c, end = (e[1], e[2]), (e[3], e[4])
                    c1 = (cur[0] + 2 / 3 * (c[0] - cur[0]), cur[1] + 2 / 3 * (c[1] - cur[1]))
                    c2 = (end[0] + 2 / 3 * (c[0] - end[0]), end[1] + 2 / 3 * (c[1] - end[1]))
                else:
                    c1, c2, end = (e[1], e[2]), (e[3], e[4]), (e[5], e[6])
                b = (cur, c1, c2, end)
                out.append((b, _bezier_length(b)))
                cur = end
        return out

    def _at(self, t: float):
        pieces = self._pieces()
        total = sum(ln for _b, ln in pieces)
        cur = 0.0
        for i, (b, ln) in enumerate(pieces):
            if i == len(pieces) - 1 or (cur + ln) / total >= t:
                return b, (total * t - cur) / ln
            cur += ln
        raise ValueError("empty path")

    def pointAtPercent(self, t: float) -> QPointF:
        b, real = self._at(t)
        return QPointF(*_bezier_point(b, min(1.0, max(0.0, real))))

    def angleAtPercent(self, t: float) -> float:
        b, t = self._at(t)

        def slope(a, b_, c, d):
            return 3 * t * t * (d - 3 * c + 3 * b_ - a) + 6 * t * (c - 2 * b_ + a) + 3 * (b_ - a)
        dx = slope(b[0][0], b[1][0], b[2][0], b[3][0])
        dy = slope(b[0][1], b[1][1], b[2][1], b[3][1])
        theta = math.degrees(math.atan2(-dy, dx))
        theta = theta + 360 if theta < 0 else theta
        return 0.0 if abs(theta - 360) < 1e-9 else theta


class _Region:
    """One path less another, or the part two have in common (QPainterPath.subtracted · intersected)."""

    def __init__(self, op: str, a, b):
        self.op, self.a, self.b = op, a, b

    def subtracted(self, other) -> "_Region":
        return _Region("diff", self, other)

    def intersected(self, other) -> "_Region":
        return _Region("and", self, other)

    def spec(self) -> dict:
        return {self.op: [self.a.spec(), self.b.spec()]}


def _font(px: float, bold: bool = False) -> tuple:
    return (float(px), bool(bold))


class QPainter:
    """The recorder: what the drawings paint, written down — ``ops``, short lists the page draws
    (t_explain_paint.js ``replay``)."""

    def __init__(self):
        self.ops: list = []

    def _add(self, *op) -> None:
        self.ops.append([op[0], *(_r(v) if isinstance(v, float) else v for v in op[1:])])

    def save(self) -> None:
        self._add("save")

    def restore(self) -> None:
        self._add("restore")

    def setRenderHint(self, *_a) -> None:
        pass

    def setPen(self, pen) -> None:
        if pen is None or pen == Qt.PenStyle.NoPen:
            self._add("pen", None)
            return
        if isinstance(pen, QColor):
            pen = QPen(pen)
        self._add("pen", pen.color.spec(), pen.width, pen.style, pen.cap, pen.join)

    def setBrush(self, brush) -> None:
        self._add("brush", None if brush is None else QColor(brush).spec())

    def setFont(self, font) -> None:
        self._add("font", float(font[0]), bool(font[1]))

    def setClipPath(self, path) -> None:
        self._add("clip", path.spec())

    def translate(self, *a) -> None:
        self._add("translate", *_xy(a))

    def rotate(self, deg: float) -> None:
        self._add("rotate", float(deg))

    def scale(self, sx: float, sy: float) -> None:
        self._add("scale", float(sx), float(sy))

    def drawLine(self, a, b) -> None:
        self._add("line", a.x(), a.y(), b.x(), b.y())

    def drawEllipse(self, c, rx: float, ry: float) -> None:
        self._add("ellipse", c.x(), c.y(), float(rx), float(ry))

    def drawRect(self, rect: QRectF) -> None:
        self._add("rect", *rect.spec())

    def drawRoundedRect(self, rect: QRectF, rx: float, ry: float) -> None:
        self._add("rrect", *rect.spec(), float(rx), float(ry))

    def fillRect(self, rect: QRectF, color) -> None:
        self._add("fill", *rect.spec(), QColor(color).spec())

    def drawPath(self, path) -> None:
        self._add("path", path.spec())

    def drawPolygon(self, poly) -> None:
        self._add("poly", [_r(v) for q in poly for v in (q.x(), q.y())], True)

    def drawPolyline(self, poly) -> None:
        self._add("poly", [_r(v) for q in poly for v in (q.x(), q.y())], False)

    def drawChord(self, rect: QRectF, start: int, span: int) -> None:
        self._add("chord", *rect.spec(), start / 16.0, span / 16.0)

    def drawArc(self, rect: QRectF, start: int, span: int) -> None:
        self._add("arc", *rect.spec(), start / 16.0, span / 16.0)

    def drawText(self, at, text: str) -> None:
        self._add("text", at.x(), at.y(), str(text))

    def drawImage(self, rect: QRectF, key: str) -> None:
        self._add("image", key, *rect.spec())


# -- the drawings (ui/mechanism_view.py, as they are there; ``_tag`` measures its words: the page draws it) --
AW, AH = 360.0, 270.0                 # a drawing's box (design units)
TISSUE = QColor(240, 196, 182)
WALL = QColor(232, 148, 138)
BLOOD = QColor(168, 26, 34)
VBLOOD = QColor(118, 18, 30)
RBC = QColor(214, 56, 56)
EXU = QColor(250, 220, 110)
FLUID = QColor(118, 170, 222)
VEGF = QColor(80, 205, 120)
PRESS = QColor(255, 80, 70)
LIGHT = QColor(255, 226, 92)
WHITE = QColor(250, 248, 244)


def _c(rgb) -> QColor:
    return QColor(*[int(v) for v in rgb])


# -- drawing helpers -------------------------------------------------------------------------------
def _arrow(p: QPainter, a, b, color: QColor = PRESS, width: float = 3.5, head: float = 11) -> None:
    a, b = QPointF(*a), QPointF(*b)
    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    ang = math.atan2(b.y() - a.y(), b.x() - a.x())
    tip = b
    base = QPointF(b.x() - head * 0.8 * math.cos(ang), b.y() - head * 0.8 * math.sin(ang))
    p.drawLine(a, base)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    left = QPointF(b.x() - head * math.cos(ang - 0.45), b.y() - head * math.sin(ang - 0.45))
    right = QPointF(b.x() - head * math.cos(ang + 0.45), b.y() - head * math.sin(ang + 0.45))
    p.drawPolygon(QPolygonF([tip, left, right]))


def _smooth(points) -> QPainterPath:
    pts = [QPointF(*q) for q in points]
    path = QPainterPath(pts[0])
    if len(pts) == 2:
        path.lineTo(pts[1])
        return path
    for i in range(1, len(pts) - 1):
        mid = (pts[i] + pts[i + 1]) / 2
        path.quadTo(pts[i], mid)
    path.lineTo(pts[-1])
    return path


def _tube(p: QPainter, points, r: float, wall: float, blood: QColor = BLOOD, wall_col: QColor = WALL,
          cells: int = 14, seed: int = 1, rbc: QColor = RBC) -> QPainterPath:
    """A vessel along ``points``: the wall, the blood, the red cells in it."""
    path = _smooth(points)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(wall_col.darker(115), 2 * r + 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(wall_col, 2 * r, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)
    if r - wall > 0.5:
        p.setPen(QPen(blood, 2 * (r - wall), Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)
    rng = np.random.default_rng(seed)
    lum = r - wall
    for k in range(cells):
        t = (k + rng.uniform(0.1, 0.9)) / cells
        pt = path.pointAtPercent(t)
        ang = path.angleAtPercent(t)
        off = rng.uniform(-0.45, 0.45) * lum
        rad = math.radians(ang + 90)
        c = QPointF(pt.x() + off * math.cos(rad), pt.y() - off * math.sin(rad))
        p.save()
        p.translate(c)
        p.rotate(-ang + rng.uniform(-25, 25))
        p.setPen(QPen(rbc.darker(130), 1))
        p.setBrush(rbc)
        p.drawEllipse(QPointF(0, 0), lum * 0.42, lum * 0.26)
        p.setBrush(rbc.darker(118))
        p.drawEllipse(QPointF(0, 0), lum * 0.18, lum * 0.10)
        p.restore()
    return path


def _tissue(p: QPainter, color: QColor = TISSUE, seed: int = 3) -> None:
    p.fillRect(QRectF(0, 0, AW, AH), color)
    rng = np.random.default_rng(seed)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color.darker(108))
    for _ in range(60):                               # cell nuclei, faint
        p.drawEllipse(QPointF(rng.uniform(0, AW), rng.uniform(0, AH)), rng.uniform(2.5, 4.5), rng.uniform(2, 3.5))


def _dots(p: QPainter, cx, cy, n, spread, r, color: QColor, seed=5) -> None:
    rng = np.random.default_rng(seed)
    p.setPen(QPen(color.darker(140), 0.8))
    p.setBrush(color)
    for _ in range(n):
        p.drawEllipse(QPointF(cx + rng.normal(0, spread), cy + rng.normal(0, spread * 0.7)), r * rng.uniform(0.6, 1.2),
                      r * rng.uniform(0.6, 1.2))


def _fluffy(p: QPainter, cx, cy, s, color: QColor = WHITE) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    c = QColor(color)
    for k, (dx, dy, f) in enumerate(((0, 0, 1.0), (-0.6, 0.15, 0.7), (0.6, 0.1, 0.75), (0.1, -0.45, 0.65), (0.2, 0.45, 0.6))):
        c.setAlpha(200 if k == 0 else 170)
        p.setBrush(c)
        p.drawEllipse(QPointF(cx + dx * s, cy + dy * s), s * f * 0.75, s * f * 0.6)


def _hexagon(p: QPainter, cx, cy, r, color: QColor) -> None:
    pts = [QPointF(cx + r * math.cos(math.radians(60 * k + 30)), cy + r * math.sin(math.radians(60 * k + 30))) for k in range(6)]
    p.setPen(QPen(color.darker(160), 1.2))
    p.setBrush(color)
    p.drawPolygon(QPolygonF(pts))


def _cross(p: QPainter, cx, cy, s=9, color: QColor = PRESS) -> None:
    p.setPen(QPen(color, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(cx - s, cy - s), QPointF(cx + s, cy + s))
    p.drawLine(QPointF(cx - s, cy + s), QPointF(cx + s, cy - s))


def _variable_vessel(p: QPainter, x0, x1, y, radius, blood: QColor, wall_col: QColor = WALL, seed: int = 4) -> None:
    """A straight vessel whose radius changes along it (``radius(x)``), with its blood cells."""
    xs = np.linspace(x0, x1, 120)
    for col, inset in ((wall_col.darker(115), -1.0), (wall_col, 0.0), (blood, 6.0)):
        top = [QPointF(x, y - max(0.0, radius(x) - inset)) for x in xs]
        bot = [QPointF(x, y + max(0.0, radius(x) - inset)) for x in xs[::-1]]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF(top + bot))
    rng = np.random.default_rng(seed)
    rbc = QColor(170, 40, 46)
    for x in np.arange(x0 + 8, x1, 17):
        lum = radius(x) - 6
        if lum < 6:
            continue
        p.save()
        p.translate(QPointF(x + rng.uniform(-4, 4), y + rng.uniform(-0.45, 0.45) * lum))
        p.rotate(rng.uniform(-25, 25))
        p.setPen(QPen(rbc.darker(130), 1))
        p.setBrush(rbc)
        p.drawEllipse(QPointF(0, 0), lum * 0.42, lum * 0.26)
        p.restore()


# -- vessels --------------------------------------------------------------------------------------
def _vessel(p: QPainter, state: str) -> None:
    _tissue(p)
    if state == "sugar":
        _tube(p, [(-10, 140), (180, 128), (370, 140)], 46, 11, cells=12, seed=2)
        rng = np.random.default_rng(4)
        for k in range(11):                           # glucose in the blood
            _hexagon(p, rng.uniform(20, 340), 132 + rng.uniform(-18, 18), 6.5, QColor(255, 255, 255, 230))
        for k, x in enumerate((35, 95, 155, 215, 275, 335)):     # pericytes on the wall; some gone
            for top in (True, False):
                y = (128 + (140 - 128) * abs(x - 180) / 190) + (-50 if top else 50)
                gone = (top and x in (155, 275)) or (not top and x == 215)
                if gone:
                    p.setPen(QPen(QColor(120, 90, 140), 1.5, Qt.PenStyle.DashLine))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                else:
                    p.setPen(QPen(QColor(110, 70, 130), 1.2))
                    p.setBrush(QColor(176, 130, 196))
                p.drawEllipse(QPointF(x, y), 15, 6.5)
        _tag(p, 95, 22, "혈관주위세포", at=(95, 78))
        _tag(p, 262, 22, "줄어든 혈관주위세포", at=(275, 78))
        _tag(p, 178, 245, "혈당(포도당) ↑ · 약해진 벽", at=(200, 150))
    elif state == "leak":
        _tube(p, [(-10, 165), (180, 160), (370, 168)], 40, 10, cells=12, seed=3)
        p.setPen(QPen(WALL.darker(115), 2))
        p.setBrush(WALL)
        p.drawEllipse(QPointF(175, 106), 32, 30)       # the microaneurysm
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(BLOOD)
        p.drawEllipse(QPointF(175, 110), 22, 22)
        p.drawRect(QRectF(160, 112, 30, 30))
        _dots(p, 80, 70, 14, 16, 4.2, EXU, seed=6)
        _dots(p, 300, 82, 10, 14, 4.0, EXU, seed=7)
        _dots(p, 240, 60, 7, 12, 5.0, RBC, seed=8)
        p.setBrush(QColor(FLUID.red(), FLUID.green(), FLUID.blue(), 150))
        for dx, dy in ((-40, 55), (-55, 30), (55, 40), (30, 10)):
            p.drawEllipse(QPointF(175 + dx, 106 + dy - 40), 7, 9)
        for a, b in (((150, 128), (115, 92)), ((205, 125), (235, 92)), ((260, 140), (292, 108))):
            _arrow(p, a, b, QColor(255, 255, 255, 220), 2.5, 9)
        _tag(p, 175, 50, "미세혈관류", at=(175, 85))
        _tag(p, 70, 30, "경성 삼출물", at=(80, 66))
        _tag(p, 292, 30, "새어 나온 피 (출혈)", at=(244, 58))
        _tag(p, 120, 238, "새어 나온 물 → 부종")
    elif state == "blocked":
        p.fillRect(QRectF(205, 0, AW - 205, AH), QColor(196, 196, 210))
        _tissue_overlay = QColor(150, 160, 190, 90)
        p.fillRect(QRectF(205, 0, AW - 205, AH), _tissue_overlay)
        _tube(p, [(-10, 140), (190, 140)], 40, 10, cells=8, seed=4)
        _tube(p, [(205, 140), (370, 140)], 30, 9, blood=QColor(230, 196, 196), wall_col=QColor(222, 190, 186), cells=0)
        p.setPen(QPen(QColor(150, 120, 110), 1.5))
        p.setBrush(QColor(246, 236, 220))
        p.drawRoundedRect(QRectF(186, 104, 26, 72), 10, 10)    # the plug
        _fluffy(p, 290, 62, 34)
        p.setFont(_font(20, True))
        for x, y in ((250, 215), (320, 205)):
            p.setPen(QColor(90, 100, 140))
            p.drawText(QPointF(x - 12, y + 7), "O₂")
            _cross(p, x, y, 13, QColor(220, 60, 60, 200))
        _tag(p, 199, 38, "막힌 곳", at=(199, 104))
        _tag(p, 290, 112, "면화반", at=(290, 82))
        _tag(p, 110, 235, "피가 가지 않음 → 산소 부족 (허혈)", px=12)
    elif state == "vegf":
        p.fillRect(QRectF(0, 0, AW, 120), QColor(205, 205, 222))
        _tube(p, [(-10, 215), (180, 212), (370, 218)], 36, 9, cells=10, seed=5)
        rng = np.random.default_rng(9)
        for k, x0 in enumerate((110, 150, 195, 240, 270)):
            pts = [(x0, 180)]
            for j in range(6):
                pts.append((pts[-1][0] + rng.normal(0, 12), pts[-1][1] - 20))
            path = _smooth(pts)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(150, 20, 28), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(path)
            p.setPen(QPen(QColor(226, 66, 66), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(path)
            if k in (1, 3):
                _dots(p, pts[-1][0], pts[-1][1] - 4, 6, 7, 4, RBC, seed=k)
        rng = np.random.default_rng(10)
        p.setPen(QPen(VEGF.darker(150), 1))
        p.setBrush(VEGF)
        for _ in range(16):
            p.drawEllipse(QPointF(rng.uniform(15, 345), rng.uniform(20, 110)), 4, 4)
        _arrow(p, (60, 60), (100, 150), VEGF.darker(115), 3, 10)
        _arrow(p, (320, 50), (280, 150), VEGF.darker(115), 3, 10)
        _tag(p, 70, 22, "VEGF (자라라는 신호)")
        _tag(p, 255, 22, "산소가 모자란 망막")
        _tag(p, 210, 150, "약한 신생혈관", at=(196, 140))
        _tag(p, 270, 95, "쉽게 터짐", at=(240, 82))
    elif state in ("crossing", "backup"):
        if state == "crossing":
            _variable_vessel(p, -10, 370, 160, lambda x: 32 - 17 * math.exp(-((x - 180) / 34) ** 2), VBLOOD)
            c = (180, 150)
        else:
            _variable_vessel(p, -10, 118, 168, lambda x: 28 - 14 * math.exp(-((x - 92) / 26) ** 2), VBLOOD)
            _tube(p, [(110, 168), (170, 150), (230, 186), (290, 150), (370, 172)], 40, 8, blood=VBLOOD, cells=10, seed=6,
                  rbc=QColor(170, 40, 46))
            c = (92, 158)
        # the artery crossing over the vein (a thick, stiff wall)
        x0 = c[0]
        _tube(p, [(x0 - 110, -10), (x0, c[1] - 8), (x0 + 110, 280)], 26, 10, blood=QColor(204, 42, 42),
              wall_col=QColor(246, 214, 200), cells=6, seed=7)
        p.setPen(QPen(QColor(255, 255, 255, 170), 1.6, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(*c), 58, 50)
        if state == "crossing":
            _arrow(p, (180, 84), (180, 128), PRESS, 4, 12)
            _tag(p, 285, 40, "굳고 두꺼운 동맥", at=(225, 70))
            _tag(p, 300, 222, "눌린 정맥", at=(205, 168))
            _tag(p, 75, 232, "같은 막에 싸인 교차 부위", at=(140, 185))
        else:
            p.setPen(QPen(QColor(70, 20, 20), 1))
            p.setBrush(QColor(90, 24, 28))
            p.drawRoundedRect(QRectF(80, 154, 30, 26), 8, 8)  # the clot
            rng = np.random.default_rng(12)
            for _ in range(9):                         # blood out of the swollen vein
                x, y = rng.uniform(140, 350), rng.choice([rng.uniform(70, 105), rng.uniform(205, 250)])
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(170, 24, 30, 220))
                p.drawEllipse(QPointF(x, y), rng.uniform(10, 18), rng.uniform(4, 7))
            _arrow(p, (340, 120), (250, 120), QColor(255, 255, 255, 230), 2.5, 9)
            _cross(p, 132, 128, 8, QColor(255, 255, 255))
            _tag(p, 95, 228, "혈전", at=(95, 168))
            _tag(p, 260, 30, "피가 빠지지 못해 부푼 정맥", at=(260, 140))
            _tag(p, 300, 250, "새어 나온 피", at=(300, 230))
    elif state == "embolus":
        _tube(p, [(-10, 140), (150, 140), (240, 70), (370, 30)], 30, 9, cells=6, seed=8)
        _tube(p, [(150, 140), (240, 200), (370, 236)], 30, 9, cells=10, seed=9)
        p.fillRect(QRectF(205, 0, AW - 205, 110), QColor(246, 240, 232, 150))
        _tube(p, [(212, 96), (240, 70), (370, 30)], 21, 1, blood=QColor(238, 214, 210), wall_col=QColor(232, 200, 192), cells=0)
        _tube(p, [(-10, 140), (150, 140)], 30, 9, cells=6, seed=8)
        poly = QPolygonF([QPointF(x, y) for x, y in ((190, 108), (205, 94), (218, 100), (214, 116), (200, 122))])
        p.setPen(QPen(QColor(200, 170, 60), 1.5))
        p.setBrush(QColor(252, 236, 150))
        p.drawPolygon(poly)
        _arrow(p, (70, 112), (140, 112), QColor(255, 255, 255, 230), 2.5, 9)
        _tag(p, 150, 40, "색전 (걸린 조각)", at=(205, 108))
        _tag(p, 300, 110, "피가 가지 않는 가지")
        _tag(p, 290, 250, "막히지 않은 가지", at=(300, 220))
    elif state == "source":
        p.fillRect(QRectF(0, 0, AW, AH), QColor(236, 200, 186))
        _tube(p, [(-10, 190), (370, 190)], 62, 14, cells=16, seed=10)
        path = QPainterPath()
        path.moveTo(60, 141)
        path.cubicTo(110, 158, 190, 160, 250, 141)
        path.closeSubpath()
        p.setPen(QPen(QColor(200, 170, 60), 1.5))
        p.setBrush(QColor(250, 226, 120))
        p.drawPath(path)                               # the plaque on the wall
        p.drawEllipse(QPointF(262, 164), 9, 7)        # a piece breaking off
        _arrow(p, (275, 158), (318, 92), QColor(255, 255, 255, 235), 3, 11)
        p.setPen(QPen(QColor(60, 60, 60), 2))       # the eye it goes to
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QPointF(322, 48), 28, 18)
        p.setBrush(QColor(90, 140, 190))
        p.drawEllipse(QPointF(322, 48), 11, 11)
        p.setBrush(QColor(20, 20, 20))
        p.drawEllipse(QPointF(322, 48), 4.5, 4.5)
        _tag(p, 140, 108, "죽상경화 찌꺼기 (플라크)", at=(150, 150))
        _tag(p, 230, 82, "떨어진 조각 → 눈으로")
        _tag(p, 70, 250, "경동맥 (목의 큰 혈관)")
    elif state == "thick":
        _tube(p, [(-10, 64), (370, 64)], 28, 6, cells=8, seed=11)
        _tube(p, [(-10, 190), (370, 190)], 44, 25, wall_col=QColor(244, 206, 192), cells=8, seed=12)
        p.setPen(QPen(QColor(220, 170, 156), 1.2))
        p.drawLine(QPointF(0, 190 - 32), QPointF(AW, 190 - 32))
        p.drawLine(QPointF(0, 190 + 32), QPointF(AW, 190 + 32))
        for x in (70, 180, 290):
            _arrow(p, (x, 190), (x, 168), PRESS, 3, 9)
            _arrow(p, (x, 190), (x, 212), PRESS, 3, 9)
        _tag(p, 72, 18, "정상 동맥")
        _tag(p, 250, 18, "높은 혈압이 오래가면 ↓")
        _tag(p, 120, 125, "두꺼워진 벽", at=(130, 154))
        _tag(p, 270, 252, "좁아진 통로", at=(250, 196))
    elif state == "burst":
        _tube(p, [(-10, 205), (370, 205)], 42, 20, wall_col=QColor(244, 206, 192), cells=8, seed=13)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(TISSUE)
        p.drawRect(QRectF(160, 160, 28, 26))           # the break in the wall
        p.setBrush(BLOOD)
        p.drawRect(QRectF(164, 170, 20, 20))
        rng = np.random.default_rng(14)
        for _ in range(16):
            x, y = 174 + rng.normal(0, 22), 140 - abs(rng.normal(0, 40))
            p.setBrush(QColor(176, 26, 32, 220))
            p.drawEllipse(QPointF(x, y), rng.uniform(4, 9), rng.uniform(3, 6))
        _fluffy(p, 300, 70, 32)
        _dots(p, 70, 80, 12, 14, 4, EXU, seed=15)
        p.setBrush(QColor(FLUID.red(), FLUID.green(), FLUID.blue(), 150))
        for x, y in ((240, 135), (110, 135), (255, 110)):
            p.drawEllipse(QPointF(x, y), 7, 9)
        for x in (60, 290):
            _arrow(p, (x, 205), (x, 178), PRESS, 3, 9)
        _tag(p, 174, 30, "터진 혈관 → 출혈", at=(174, 110))
        _tag(p, 300, 120, "면화반", at=(300, 90))
        _tag(p, 62, 42, "경성 삼출물", at=(70, 76))
        _tag(p, 175, 255, "혈압이 갑자기 아주 높을 때")


# -- the eye from the side ----------------------------------------------------------------------------
def _eye_body(p: QPainter, cx: float, cy: float, rx: float, ry: float, nerve=True) -> None:
    """Sclera, choroid, retina, vitreous; the cornea, iris and lens in front (left); the nerve behind."""
    if nerve:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(236, 220, 196))
        p.drawRoundedRect(QRectF(cx + rx - 8, cy - 2, AW - (cx + rx) + 20, 34), 10, 10)
        p.setBrush(QColor(214, 190, 166))
        p.drawRect(QRectF(cx + rx - 8, cy + 10, AW - (cx + rx) + 20, 4))
    p.setPen(QPen(QColor(200, 196, 190), 2))
    p.setBrush(QColor(246, 244, 238))
    p.drawEllipse(QPointF(cx, cy), rx, ry)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(178, 52, 46))
    p.drawEllipse(QPointF(cx, cy), rx - 7, ry - 7)
    p.setBrush(QColor(238, 160, 150))
    p.drawEllipse(QPointF(cx, cy), rx - 11, ry - 11)
    p.setBrush(QColor(206, 222, 236))
    p.drawEllipse(QPointF(cx, cy), rx - 15, ry - 15)
    # the front: cornea, aqueous, iris, lens, ciliary body
    front = cx - rx
    p.setBrush(QColor(206, 222, 236))
    p.setPen(QPen(QColor(150, 190, 220), 2.5))
    p.drawChord(QRectF(front - 22, cy - ry * 0.52, 60, ry * 1.04), 90 * 16, 180 * 16)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(206, 222, 236))
    p.drawRect(QRectF(front + 3, cy - ry * 0.5, 22, ry * 1.0))
    p.setBrush(QColor(110, 80, 60))
    p.drawRoundedRect(QRectF(front + 22, cy - ry * 0.55, 6, ry * 0.36), 3, 3)
    p.drawRoundedRect(QRectF(front + 22, cy + ry * 0.19, 6, ry * 0.36), 3, 3)
    p.setBrush(QColor(176, 90, 80))
    p.drawEllipse(QPointF(front + 32, cy - ry * 0.58), 8, 12)
    p.drawEllipse(QPointF(front + 32, cy + ry * 0.58), 8, 12)
    p.setPen(QPen(QColor(200, 190, 150), 1.5))
    p.setBrush(QColor(250, 240, 200, 230))
    p.drawEllipse(QPointF(front + 44, cy), 13, ry * 0.36)


def _eye(p: QPainter, state: str) -> None:
    p.fillRect(QRectF(0, 0, AW, AH), QColor(34, 38, 48))
    cx, cy, R = 170.0, 135.0, 110.0
    if state == "long":
        p.setPen(QPen(QColor(255, 255, 255, 150), 1.6, Qt.PenStyle.DashLine))
        _eye_body(p, cx + 25, cy, R + 25, R - 8)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 190), 2, Qt.PenStyle.DashLine))
        p.drawEllipse(QPointF(cx, cy), R - 8, R - 8)
        front = cx - R
        for y in (cy - 40, cy, cy + 40):
            p.setPen(QPen(LIGHT, 2))
            p.drawLine(QPointF(0, y), QPointF(front + 44, y))
            p.drawLine(QPointF(front + 44, y), QPointF(cx + R - 20, cy))
            p.drawLine(QPointF(cx + R - 20, cy), QPointF(cx + 2 * R - 12, cy + (y - cy) * 0.55))
        _arrow(p, (cx + 2 * R - 30, cy - 70), (cx + 2 * R - 8, cy - 70), QColor(255, 255, 255), 3, 9)
        _tag(p, cx + R - 20, cy - 108, "정상 길이 (점선)", at=(cx + R - 10, cy - 60))
        _tag(p, 120, 254, "초점이 망막 앞에 맺힘", at=(cx + R - 20, cy))
        _tag(p, 300, 238, "늘어나 얇아진 벽", at=(cx + 2 * R - 20, cy + 50))
        return
    if state == "brain":
        ecx, ecy, er = 70.0, 168.0, 56.0
        p.setPen(QPen(QColor(250, 210, 200), 1.5))
        p.setBrush(QColor(242, 196, 190))
        p.drawRoundedRect(QRectF(214, 16, 150, 200), 70, 70)        # the brain
        p.setPen(QPen(QColor(200, 140, 140), 2))
        for k in range(5):
            p.drawArc(QRectF(230 + 12 * k, 40 + 20 * k, 90, 50), 20 * 16, 140 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(FLUID)
        p.drawRect(QRectF(ecx + er - 6, ecy - 14, 230 - (ecx + er), 28))   # the sheath with CSF
        _eye_body(p, ecx, ecy, er, er, nerve=False)
        p.setBrush(QColor(236, 220, 196))
        p.drawRect(QRectF(ecx + er - 6, ecy - 8, 230 - (ecx + er), 16))
        p.setBrush(QColor(246, 176, 160))
        p.drawEllipse(QPointF(ecx + er - 13, ecy), 9, 12)            # the swollen disc
        for (x, y), (dx, dy) in (((290, 110), (0, -36)), ((290, 110), (36, 10)), ((290, 110), (-30, 30)), ((290, 110), (14, 44))):
            _arrow(p, (x, y), (x + dx, y + dy), PRESS, 3.5, 10)
        for x in (205, 165):
            _arrow(p, (x, ecy - 22), (x - 30, ecy - 22), QColor(255, 255, 255, 230), 2.5, 8)
            _arrow(p, (x, ecy + 22), (x - 30, ecy + 22), QColor(255, 255, 255, 230), 2.5, 8)
        _tag(p, 290, 236, "뇌압 ↑")
        _tag(p, 150, 120, "시신경 집의 뇌척수액", at=(170, ecy - 12))
        _tag(p, 60, 252, "부은 유두", at=(ecx + er - 13, ecy + 10))
        return
    _eye_body(p, cx, cy, R, R)
    back = cx + R
    if state == "light":
        for y in (cy - 46, cy, cy + 46):
            p.setPen(QPen(LIGHT, 2.2))
            p.drawLine(QPointF(0, y), QPointF(cx - R + 44, y))
            p.drawLine(QPointF(cx - R + 44, y), QPointF(back - 14, cy))
        p.setBrush(LIGHT)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(back - 14, cy), 5, 5)
        _tag(p, 34, 40, "각막", at=(cx - R - 12, cy - 40))
        _tag(p, 110, 245, "수정체", at=(cx - R + 44, cy + 30))
        _tag(p, 270, 30, "망막 (황반)", at=(back - 14, cy - 4))
        _tag(p, 320, 200, "시신경", at=(back + 30, cy + 16))
    elif state == "iop":
        front = cx - R
        for sgn in (-1, 1):
            path = QPainterPath(QPointF(front + 34, cy + sgn * R * 0.58))
            path.cubicTo(QPointF(front + 30, cy + sgn * 20), QPointF(front + 10, cy + sgn * 10),
                         QPointF(front + 6, cy + sgn * R * 0.42))
            p.setPen(QPen(QColor(120, 200, 255), 2.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            _cross(p, front + 8, cy + sgn * R * 0.47, 6)
        for ang in (-50, -25, 0, 25, 50):
            a = math.radians(ang)
            _arrow(p, (cx + 20 * math.cos(a), cy + 20 * math.sin(a)), (cx + (R - 26) * math.cos(a), cy + (R - 26) * math.sin(a)),
                   PRESS, 3.2, 10)
        _tag(p, 62, 22, "배출구가 막힘", at=(front + 8, cy - R * 0.47))
        _tag(p, 72, 250, "방수 (눈 속 물)", at=(front + 20, cy + 30))
        _tag(p, 168, 82, "안압 ↑")
        _tag(p, 318, 210, "눌리는 시신경", at=(back - 6, cy + 10))
    elif state in ("pvd", "rdfluid"):
        if state == "pvd":
            p.setPen(QPen(QColor(160, 200, 240), 1.5))
            p.setBrush(QColor(150, 190, 232, 150))
            p.drawEllipse(QPointF(cx - 18, cy + 6), R - 40, R - 34)    # the shrunken gel
            p.setPen(QPen(QColor(150, 190, 232), 2))
            for k in range(4):
                p.drawLine(QPointF(cx + 44 + 6 * k, cy - 66 + 4 * k), QPointF(cx + 62 + 6 * k, cy - 92 + 2 * k))
            rng = np.random.default_rng(3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(60, 60, 80, 200))
            for _ in range(7):
                p.drawEllipse(QPointF(cx - 30 + rng.normal(0, 30), cy + rng.normal(0, 30)), 3, 2)
            _arrow(p, (cx + 54, cy - 70), (cx + 30, cy - 40), QColor(255, 255, 255), 2.5, 9)
            _tag(p, 130, 250, "줄어든 유리체", at=(cx - 18, cy + 60))
            _tag(p, 310, 238, "떨어진 틈 (묽은 물)", at=(back - 26, cy + 30))
            _tag(p, 290, 22, "아직 붙어 당기는 곳", at=(cx + 66, cy - 92))
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(FLUID)
            path = QPainterPath()
            path.addEllipse(QPointF(cx, cy), R - 12, R - 12)
            inner = QPainterPath()
            inner.addEllipse(QPointF(cx + 6, cy + 30), R - 14, R - 5)
            p.drawPath(path.subtracted(inner).intersected(_quadrant(cx, cy, R)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(238, 160, 150), 5))
            p.drawArc(QRectF(cx + 6 - (R - 14), cy + 30 - (R - 5), 2 * (R - 14), 2 * (R - 5)), 22 * 16, 82 * 16)
            _arrow(p, (cx + 14, cy - 60), (cx + 40, cy - 92), QColor(255, 255, 255), 2.5, 9)
            _tag(p, 90, 22, "열공", at=(cx + 30, cy - 86))
            _tag(p, 318, 34, "망막 밑으로 들어간 물", at=(cx + 80, cy - 62))
            _tag(p, 150, 252, "들뜬 망막 — 시야가 커튼처럼 가려짐", px=12)


def _quadrant(cx, cy, R) -> QPainterPath:
    q = QPainterPath()
    q.addRect(QRectF(cx - 10, cy - R - 10, R + 20, R * 0.9))
    return q


# -- the optic nerve head, the retina (sections) ------------------------------------------------------
_SEC_W, _SEC_H = 480, 360


def _section_image(state: str) -> tuple[np.ndarray, A.Section]:
    kind, key = state.split(":")
    through = "disc" if kind == "nerve" else "fovea"
    s = A.Section(width=_SEC_W, height=_SEC_H, through=through)
    x = s.x
    g = lambda c, w: np.exp(-((x - c) / w) ** 2).astype(np.float32)   # noqa: E731
    if through == "fovea":                     # close up: a wider, gentler foveal pit
        pit = g(0.5, 0.10)
        shoulder = np.exp(-((np.abs(x - 0.5) - 0.17) / 0.06) ** 2).astype(np.float32)
        s.inner_t = (0.15 * (1 - 0.8 * pit) + 0.025 * shoulder).astype(np.float32)
        s.nfl_t = ((0.028 + 0.04 * np.clip((x - 0.5) / 0.5, 0, 1)) * (1 - 0.9 * pit)).astype(np.float32)
    if kind == "nerve":
        s.disc_cup = {"healthy": 0.3, "pressed": 0.5, "lost": 0.85, "stasis": 0.15, "swollen": 0.0}[key]
        s.nfl_scale = {"healthy": 1.0, "pressed": 0.85, "lost": 0.3, "stasis": 1.2, "swollen": 1.5}[key]
        s.disc_swell = {"stasis": 0.4, "swollen": 1.0}.get(key, 0.0)
    elif key == "drusen":
        s.sub_rpe = 0.035 * g(0.32, 0.03) + 0.05 * g(0.47, 0.035) + 0.04 * g(0.64, 0.03)
    elif key == "ga":
        loss = np.clip((0.17 - np.abs(x - 0.5)) / 0.03, 0, 1).astype(np.float32)
        s.pr_loss, s.rpe_loss = loss, loss
        s.outer_t = s.outer_t * (1 - 0.3 * loss)
        s.sub_rpe = 0.03 * g(0.22, 0.025) + 0.03 * g(0.8, 0.025)
    elif key == "cnv":
        s.sub_rpe = (0.08 * np.clip(1 - ((x - 0.5) / 0.09) ** 2, 0, 1) ** 0.6).astype(np.float32)
        s.sub_rpe_color = (150, 140, 110)
        s.sub_ret = (0.06 * np.clip(1 - ((x - 0.5) / 0.22) ** 2, 0, 1) ** 0.7).astype(np.float32)
    elif key == "edema":
        s.inner_t = s.inner_t + 0.12 * g(0.5, 0.18)
        s.cysts = [(0.42, 0.55, 0.03, 0.05), (0.5, 0.45, 0.025, 0.06), (0.58, 0.6, 0.03, 0.05), (0.65, 0.5, 0.02, 0.04)]
    elif key == "ischemic":
        s.inner_t = s.inner_t * 1.35
    elif key == "tear":
        s.hole = np.abs(x - 0.42) < 0.018
        s.sub_ret = (0.04 * np.clip((0.40 - x) / 0.1, 0, 1)).astype(np.float32)
    elif key == "vmt":
        s.inner_t = s.inner_t + 0.03 * g(0.5, 0.05)
    elif key == "split":
        s.inner_t = s.inner_t + 0.06 * g(0.5, 0.06)
        s.cysts = [(0.5, 0.45, 0.03, 0.08)]
    elif key == "hole":
        hole = np.abs(x - 0.5) < 0.045
        s.hole = hole
        s.inner_t = s.inner_t + 0.07 * (g(0.445, 0.04) + g(0.555, 0.04))
        s.outer_t = np.where(hole, 0, s.outer_t).astype(np.float32)
        s.cysts = [(0.43, 0.5, 0.014, 0.06), (0.57, 0.5, 0.014, 0.06)]
    elif key in ("erm_cells", "erm_pull", "erm_wrinkle"):
        amp = {"erm_cells": 0.0, "erm_pull": 0.008, "erm_wrinkle": 0.018}[key]
        thick = {"erm_cells": 0.0, "erm_pull": 0.04, "erm_wrinkle": 0.11}[key]
        s.inner_t = (s.inner_t + thick * g(0.5, 0.2) + amp * np.sin(x * 70)).astype(np.float32)
    elif key in ("pachy", "leak", "csc"):
        s.choroid_t = np.full_like(s.choroid_t, 0.24)
        if key in ("leak", "csc"):
            s.sub_rpe = 0.03 * g(0.58, 0.015)
            s.sub_rpe_color = (90, 110, 136)
        s.sub_ret = {"pachy": 0 * x, "leak": 0.02 * g(0.55, 0.08), "csc": 0.09 * np.clip(1 - ((x - 0.5) / 0.24) ** 2, 0, 1) ** 0.6}[key].astype(np.float32)
        s.sub_ret_color = (86, 104, 128)
    elif key in ("thin", "crack"):
        s.bow = (0.10 * g(0.5, 0.42) - 0.10 * math.exp(-(0.5 / 0.42) ** 2)).astype(np.float32)
        s.choroid_t = np.full_like(s.choroid_t, 0.055)
        s.inner_t = s.inner_t * 0.8
        if key == "crack":
            gap = np.abs(x - 0.5) < 0.02
            s.rpe_loss = gap.astype(np.float32)
            s.sub_rpe = (0.04 * np.clip(1 - ((x - 0.5) / 0.05) ** 2, 0, 1) ** 0.6).astype(np.float32)
            s.sub_rpe_color = (150, 120, 100)
            s.pr_loss = (np.clip(1 - np.abs(x - 0.25) / 0.06, 0, 1) ** 0.3).astype(np.float32)
    if key == "ischemic":
        def pale(img, sec):
            H = sec.H
            lv = sec.levels
            yy = (np.arange(H, dtype=np.float32) / H)[:, None]
            m = ((yy >= lv["surface"][None, :]) & (yy < lv["outer_top"][None, :])).astype(np.float32)[..., None] * 0.75
            img[:] = img * (1 - m) + np.float32([246, 240, 232]) * m
        s.extras.append(pale)
    img = s.draw()
    return img, s


def _lv(s: A.Section, key: str, x: float) -> float:
    """A level of the section (fraction of its height) at ``x`` — in design units."""
    i = int(np.clip(x, 0, 1) * (len(s.x) - 1))
    v = float(s.y_surface[i]) if key == "surface" else float(s.levels[key][i])
    return v * AH


def _section(p: QPainter, state: str) -> None:
    img, s = _section_image(state)
    p.drawImage(QRectF(0, 0, AW, AH), state)                     # (the page asks for the picture: mechanism_picture)
    kind, key = state.split(":")
    X = lambda f: f * AW                                # noqa: E731
    if kind == "nerve":
        top = _lv(s, "surface", 0.5)
        if key == "healthy":
            _arrow(p, (X(0.5), AH * 0.62), (X(0.5), AH * 0.95), LIGHT, 3, 10)
            _tag(p, X(0.2), _lv(s, "surface", 0.2) - 30, "신경섬유", at=(X(0.22), _lv(s, "surface", 0.22) + 4))
            _tag(p, X(0.72), top - 34, "시신경 유두", at=(X(0.56), top + 6))
            _tag(p, X(0.75), AH * 0.86, "시신경 → 뇌")
        elif key == "pressed":
            for dx in (-0.05, 0.0, 0.05):
                _arrow(p, (X(0.5 + dx), top - 70), (X(0.5 + dx), top - 8), PRESS, 4, 12)
            _tag(p, X(0.2), 30, "안압")
            _tag(p, X(0.8), AH * 0.66, "뒤로 밀리는 사상판", at=(X(0.58), AH * 0.66))
            _tag(p, X(0.22), _lv(s, "surface", 0.2) + 46, "눌린 신경섬유 · 혈관", at=(X(0.4), _lv(s, "surface", 0.38) + 10))
        elif key == "lost":
            _tag(p, X(0.2), _lv(s, "surface", 0.2) - 30, "줄어든 신경섬유", at=(X(0.22), _lv(s, "surface", 0.22) + 3))
            _tag(p, X(0.75), top - 50, "커진 함몰 (컵)", at=(X(0.53), top + 4))
        elif key in ("stasis", "swollen"):
            if key == "stasis":
                for x in (0.37, 0.63):
                    _arrow(p, (X(x), AH * 0.98), (X(x), AH * 0.70), FLUID, 3.5, 11)
                _dots(p, X(0.5), AH * 0.62, 18, 14, 3, QColor(255, 170, 60), seed=4)
                _tag(p, X(0.2), AH * 0.9, "뇌척수액 압력", at=(X(0.36), AH * 0.85))
                _tag(p, X(0.8), AH * 0.55, "막힌 축삭 수송", at=(X(0.53), AH * 0.62))
                _tag(p, X(0.5), top - 36, "붓기 시작한 유두", at=(X(0.5), top + 4))
            else:
                _tag(p, X(0.5), max(16, top - 30), "부풀어 솟은 유두", at=(X(0.5), top + 4))
                _tag(p, X(0.16), _lv(s, "surface", 0.15) - 30, "부은 신경섬유", at=(X(0.2), _lv(s, "surface", 0.2) + 4))
                _tag(p, X(0.82), AH * 0.82, "오래가면 위축")
        return
    surf = lambda f: _lv(s, "surface", f)            # noqa: E731
    if key == "drusen":
        _tag(p, X(0.47), _lv(s, "rpe_top", 0.47) + 52, "드루젠 (쌓인 노폐물)", at=(X(0.47), _lv(s, "rpe_top", 0.47) + 10))
        _tag(p, X(0.85), _lv(s, "rpe_top", 0.85) - 30, "색소상피", at=(X(0.85), _lv(s, "rpe_top", 0.85) + 2))
        _tag(p, X(0.15), _lv(s, "pr_top", 0.15) - 26, "시세포", at=(X(0.15), _lv(s, "pr_top", 0.15) + 6))
        _tag(p, X(0.2), AH * 0.12, "나이 · 흡연 · 유전")
    elif key == "ga":
        _tag(p, X(0.5), _lv(s, "pr_top", 0.5) - 46, "없어진 시세포 · 색소상피", at=(X(0.5), _lv(s, "pr_top", 0.5) + 2))
        _tag(p, X(0.22), _lv(s, "rpe_top", 0.22) + 50, "드루젠", at=(X(0.22), _lv(s, "rpe_top", 0.22) + 6))
    elif key == "cnv":
        _arrow(p, (X(0.5), _lv(s, "choroid_bottom", 0.5) - 6), (X(0.5), _lv(s, "rpe_top", 0.5) + 12), PRESS, 4, 12)
        rng = np.random.default_rng(6)
        p.setPen(QPen(VEGF.darker(150), 1))
        p.setBrush(VEGF)
        for _ in range(10):
            p.drawEllipse(QPointF(X(rng.uniform(0.3, 0.7)), _lv(s, "pr_top", 0.5) + rng.uniform(-30, 0)), 3.5, 3.5)
        _tag(p, X(0.2), _lv(s, "choroid_bottom", 0.2) - 10, "맥락막")
        _tag(p, X(0.78), _lv(s, "rpe_top", 0.62) + 50, "브루크막을 뚫은 신생혈관", at=(X(0.55), _lv(s, "rpe_top", 0.55) + 18))
        _tag(p, X(0.27), surf(0.27) - 34, "새어 나온 액체 · 피", at=(X(0.32), _lv(s, "pr_bot", 0.32) + 4))
        _tag(p, X(0.75), 22, "VEGF (자라라는 신호)")
    elif key == "edema":
        for x in (0.3, 0.7):
            _arrow(p, (X(x), surf(x) + 10), (X(0.5 + (x - 0.5) * 0.4), surf(0.5) + 40), FLUID, 3, 10)
        _tag(p, X(0.5), surf(0.5) - 34, "황반부종 (고인 물)", at=(X(0.5), surf(0.5) + 34))
        _tag(p, X(0.2), 22, "막힌 정맥에서 새어 나온 물")
    elif key == "ischemic":
        _tag(p, X(0.3), surf(0.3) - 36, "피를 못 받은 안쪽 층 (하얗게 부음)", at=(X(0.3), surf(0.3) + 14))
        _tag(p, X(0.7), _lv(s, "choroid_bottom", 0.7) + 22, "바깥층은 맥락막이 먹여 살림", at=(X(0.7), _lv(s, "pr_top", 0.7)))
    elif key == "tear":
        x0 = 0.42
        p.setPen(QPen(QColor(224, 170, 160), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(X(x0 + 0.02), surf(x0 + 0.03)), QPointF(X(x0 + 0.08), surf(x0) - 40))
        p.setPen(QPen(QColor(170, 190, 214), 2))
        for k in range(4):
            p.drawLine(QPointF(X(x0 + 0.08), surf(x0) - 40), QPointF(X(0.6 + 0.1 * k), 16))
        _arrow(p, (X(x0 + 0.08), surf(x0) - 42), (X(x0 + 0.13), surf(x0) - 80), PRESS, 3.5, 11)
        _tag(p, X(0.82), 46, "유리체가 당김")
        _tag(p, X(0.22), _lv(s, "rpe_top", 0.3) + 34, "열공 (찢어진 망막)", at=(X(x0), _lv(s, "rpe_top", x0) - 6))
    elif key in ("vmt", "split", "hole"):
        if key != "hole":
            for side in (-1, 1):
                pts = [(X(0.5 + side * 0.5 * t), surf(0.5) - 6 - 90 * t ** 0.8) for t in np.linspace(0, 1, 24)]
                p.setPen(QPen(QColor(170, 190, 214), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(_smooth(pts))
            _arrow(p, (X(0.5), surf(0.5) - 8), (X(0.5), surf(0.5) - 60), PRESS, 4, 12)
            _tag(p, X(0.18), 30, "줄어드는 유리체")
            if key == "vmt":
                _tag(p, X(0.78), surf(0.5) - 40, "중심와를 당기는 힘", at=(X(0.52), surf(0.5) - 30))
            else:
                _tag(p, X(0.78), surf(0.62) + 70, "갈라진 중심와 (물주머니)", at=(X(0.52), surf(0.5) + 22))
        else:
            p.setPen(QPen(QColor(170, 190, 214), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(_smooth([(0, 40), (X(0.5), 70), (AW, 40)]))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(226, 176, 166))
            p.drawEllipse(QPointF(X(0.5), 76), 16, 8)
            _arrow(p, (X(0.44), surf(0.4) + 30), (X(0.38), surf(0.4) + 30), QColor(255, 255, 255), 2.5, 8)
            _arrow(p, (X(0.56), surf(0.6) + 30), (X(0.62), surf(0.6) + 30), QColor(255, 255, 255), 2.5, 8)
            _tag(p, X(0.78), 82, "떨어진 덮개", at=(X(0.53), 76))
            _tag(p, X(0.5), _lv(s, "rpe_top", 0.5) + 36, "전층 원공 (구멍)", at=(X(0.5), _lv(s, "rpe_top", 0.5) - 8))
    elif key.startswith("erm"):
        pts = [(X(f), surf(f) - 5) for f in np.linspace(0.15, 0.85, 50)]
        p.setPen(QPen(QColor(252, 252, 248), 3 if key != "erm_cells" else 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(_smooth(pts))
        if key == "erm_cells":
            _dots(p, X(0.5), surf(0.5) - 10, 12, 40, 3.2, QColor(255, 255, 255), seed=2)
            _tag(p, X(0.5), surf(0.5) - 56, "망막 표면에 자란 세포 · 얇은 막", at=(X(0.5), surf(0.5) - 8))
        elif key == "erm_pull":
            for a, b in (((0.18, 0.30)), ((0.82, 0.70))):
                _arrow(p, (X(a), surf(a) - 22), (X(b), surf(b) - 22), PRESS, 4, 12)
            _tag(p, X(0.5), surf(0.5) - 60, "막이 수축하며 당김")
        else:
            _tag(p, X(0.3), surf(0.3) - 44, "주름진 망막", at=(X(0.33), surf(0.33)))
            _tag(p, X(0.72), _lv(s, "pr_top", 0.62) + 60, "두꺼워지고 흐트러진 망막", at=(X(0.58), _lv(s, "outer_top", 0.58)))
    elif key in ("pachy", "leak", "csc"):
        _tag(p, X(0.22), _lv(s, "choroid_bottom", 0.22) - 22, "넓어진 맥락막 혈관" if key == "pachy" else "두꺼운 맥락막")
        if key == "pachy":
            for x in (0.35, 0.65):
                _arrow(p, (X(x), _lv(s, "choroid_bottom", x) - 10), (X(x), _lv(s, "bruch", x) + 10), FLUID, 3, 10)
            _tag(p, X(0.72), 26, "스트레스 · 스테로이드")
        else:
            x0 = 0.58
            _arrow(p, (X(x0), _lv(s, "choroid_bottom", x0) - 12), (X(x0), _lv(s, "pr_bot", x0) - 2), FLUID.lighter(115), 4, 12)
            _tag(p, X(0.82), _lv(s, "rpe_top", x0) + 44, "새는 곳 (색소상피)", at=(X(x0 + 0.02), _lv(s, "rpe_top", x0)))
            if key == "csc":
                _tag(p, X(0.32), surf(0.32) - 40, "망막 밑에 고인 액체", at=(X(0.36), _lv(s, "pr_bot", 0.36) + 6))
    elif key in ("thin", "crack"):
        y = _lv(s, "choroid_bottom", 0.5) + 30
        _arrow(p, (X(0.42), y), (X(0.12), y - 26), QColor(255, 255, 255), 3, 10)
        _arrow(p, (X(0.58), y), (X(0.88), y - 26), QColor(255, 255, 255), 3, 10)
        if key == "thin":
            _tag(p, X(0.5), 26, "늘어난 눈벽")
            _tag(p, X(0.25), _lv(s, "choroid_bottom", 0.25) - 34, "얇아진 맥락막 · 망막", at=(X(0.28), _lv(s, "bruch", 0.28) + 4))
        else:
            _tag(p, X(0.75), _lv(s, "rpe_top", 0.6) - 50, "래커 균열 → 신생혈관", at=(X(0.51), _lv(s, "rpe_top", 0.5) + 4))
            _tag(p, X(0.22), surf(0.25) - 34, "위축", at=(X(0.25), _lv(s, "pr_top", 0.25) + 4))


# -- photoreceptors ----------------------------------------------------------------------------------
def _cells(p: QPainter, state: str) -> None:
    p.fillRect(QRectF(0, 0, AW, AH), QColor(34, 38, 48))
    p.fillRect(QRectF(0, 0, AW, 58), QColor(240, 200, 186))
    p.fillRect(QRectF(0, 58, AW, 52), QColor(222, 170, 164))
    rng = np.random.default_rng(7)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(176, 110, 120))
    for _ in range(40):
        p.drawEllipse(QPointF(rng.uniform(0, AW), rng.uniform(64, 104)), 5, 4)
    p.setBrush(QColor(200, 140, 150))
    for _ in range(9):
        p.drawEllipse(QPointF(rng.uniform(10, AW - 10), rng.uniform(14, 44)), 9, 7)
    # the RPE, Bruch, the choroid
    p.fillRect(QRectF(0, 222, AW, 26), QColor(98, 50, 32))
    p.setPen(QPen(QColor(70, 34, 20), 1.5))
    for x in range(0, int(AW), 30):
        p.drawLine(QPointF(x, 222), QPointF(x, 248))
    p.fillRect(QRectF(0, 248, AW, AH - 248), QColor(170, 46, 40))
    rods_gone = {"healthy": 0.0, "gene": 0.0, "rods": 0.6, "late": 1.0}[state]
    cones_left = {"late": 0.45}.get(state, 1.0)
    rng = np.random.default_rng(11)
    x = 8.0
    k = 0
    while x < AW - 6:
        cone = k % 3 == 2
        if cone:
            if rng.random() < cones_left:
                h = 70 if state != "late" else 46
                poly = QPolygonF([QPointF(x - 7, 222), QPointF(x + 7, 222), QPointF(x + 3, 222 - h), QPointF(x - 3, 222 - h)])
                p.setPen(QPen(QColor(150, 130, 50), 1))
                p.setBrush(QColor(236, 204, 110))
                p.drawPolygon(poly)
                p.drawLine(QPointF(x, 222 - h), QPointF(x, 110))
        else:
            if rng.random() >= rods_gone:
                p.setPen(QPen(QColor(90, 110, 150), 1))
                p.setBrush(QColor(150, 170, 206))
                p.drawRoundedRect(QRectF(x - 4, 130, 8, 92), 3, 3)
                p.setPen(QPen(QColor(110, 130, 170), 0.8))
                for yy in range(134, 220, 6):
                    p.drawLine(QPointF(x - 3, yy), QPointF(x + 3, yy))
                p.setPen(QPen(QColor(150, 170, 206), 1.2))
                p.drawLine(QPointF(x, 130), QPointF(x, 110))
            elif rods_gone < 1.0 and rng.random() < 0.5:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(120, 120, 130))
                p.drawRoundedRect(QRectF(x - 3, 190, 6, 32), 2, 2)        # a stub
        x += 13
        k += 1
    if state == "healthy":
        for x in (60, 180, 300):
            _arrow(p, (x, 6), (x, 120), LIGHT, 3, 10)
        _tag(p, 90, 150, "막대세포 (어두운 곳)", at=(73, 170))
        _tag(p, 262, 150, "원뿔세포 (색 · 글자)", at=(255, 180))
        _tag(p, 280, 236, "색소상피")
        _tag(p, 120, 30, "빛")
        _tag(p, 240, 30, "신호 → 신경섬유 → 뇌")
    else:
        if state == "gene":
            cx, cy = 300, 32
            p.setPen(QPen(QColor(120, 200, 255), 2.4))
            for t0 in (0, math.pi):
                pts = [QPointF(cx - 40 + i * 4, cy + 14 * math.sin(i * 0.5 + t0)) for i in range(21)]
                p.drawPolyline(QPolygonF(pts))
            p.setPen(QPen(QColor(255, 255, 255, 180), 1.4))
            for i in range(0, 21, 3):
                p.drawLine(QPointF(cx - 40 + i * 4, cy + 14 * math.sin(i * 0.5)), QPointF(cx - 40 + i * 4, cy + 14 * math.sin(i * 0.5 + math.pi)))
            p.setPen(QPen(PRESS, 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx + 6, cy), 9, 16)
            _tag(p, 110, 32, "유전자 이상 → 시세포 단백질 이상", at=(cx - 6, cy))
            _tag(p, 180, 170, "아직은 시세포가 남아 있음")
        if state in ("rods", "late"):
            _dots(p, 120, 160 if state == "rods" else 120, 6 if state == "rods" else 16, 40 if state == "rods" else 70, 4,
                  QColor(30, 20, 16), seed=3)
            _arrow(p, (240, 220), (240, 150), QColor(255, 255, 255), 2.5, 9)
            _tag(p, 110, 150 if state == "late" else 120, "망막으로 옮겨 가는 색소", at=(120, 150 if state == "rods" else 110))
            if state == "rods":
                _tag(p, 280, 130, "줄어든 막대세포 → 야맹증", at=(230, 200))
                _tag(p, 290, 200, "원뿔세포는 남음")
            else:
                _tag(p, 270, 120, "원뿔세포도 줄어듦 → 터널 시야", at=(256, 190))



def _tag(p: QPainter, x: float, y: float, text: str, at=None, px: float = 12.5) -> None:
    """A label centred on (x, y); ``at``: a point it points to (a line and a dot) — the page measures the words
    with its font and draws it as the viewer does (kept inside the drawing's box)."""
    p._add("tag", float(x), float(y), str(text), None if at is None else [_r(at[0]), _r(at[1])], float(px))


_section_image = lru_cache(maxsize=32)(_section_image)       # (a section's picture: made once, for both asks)
MECH_ARTS = {st.art for steps in D.MECHANISMS.values() for st in steps}


@lru_cache(maxsize=96)
def _art_ops(art: str) -> list:
    """The drawing ``kind:state`` in its AW × AH box, written down (draw_art without the clip and the scaling:
    the page does those)."""
    kind, state = art.split(":")
    p = QPainter()
    if kind == "vessel":
        _vessel(p, state)
    elif kind == "eye":
        _eye(p, state)
    elif kind in ("nerve", "section"):
        _section(p, art)
    elif kind == "cells":
        _cells(p, state)
    else:
        raise LookupError(art)
    return p.ops


# ==================================================================================================
# 질환 설명 그림 (ui/disease_view.py): the words, the parts of a picture, 기전
# ==================================================================================================
def _disease_of(req):
    d = D.find(req.str("name"))
    if d is None:
        raise LookupError("disease")
    return d


@action("explain", "diseases")
def diseases(req):
    """The diseases explained (diseases.DISEASES): the words of the panel, their stages, whether 기전 is drawn."""
    return {
        "diseases": [{"name": d.name, "english": d.english, "about": d.about, "symptoms": d.symptoms, "care": d.care,
                      "stages": [{"name": s.name, "text": s.text} for s in d.stages], "amsler": list(d.amsler),
                      "mechanism": d.name in D.MECHANISMS} for d in D.DISEASES],
        "note_model": D.NOTE_MODEL, "known": ", ".join(x.name for x in D.DISEASES),
    }


@action("explain", "find_disease")
def find_disease(req):
    """The disease a sample-library name means (diseases.find), or null."""
    d = D.find(req.str("name"))
    return {"name": None if d is None else d.name}


def _picture_of(req):
    d = _disease_of(req)
    stage = max(0, min(len(d.stages) - 1, req.int("stage", 0)))
    with req.work():
        return D.picture(d.name, stage)


@action("explain", "disease_parts")
def disease_parts(req):
    """One explanation picture's parts (diseases.picture) — sizes, the numbered findings and the labels; the
    pictures are ``disease_image?part=fundus|section|sight|amsler|inset``. The page lays them out as
    disease_view.compose does."""
    pic = _picture_of(req)
    size = lambda a: None if a is None else [int(a.shape[1]), int(a.shape[0])]   # noqa: E731
    marks = lambda ms: [[float(m.x), float(m.y), m.label] for m in ms]          # noqa: E731
    return {
        "name": pic.disease.name, "english": pic.disease.english, "stage": pic.stage, "stage_name": pic.stage_name,
        "stage_text": pic.stage_text, "stages": len(pic.disease.stages), "section_title": pic.section_title,
        "fundus": size(pic.fundus), "fundus_marks": marks(pic.fundus_marks), "section": size(pic.section),
        "section_marks": marks(pic.section_marks), "layer_marks": marks(pic.layer_marks), "sight": size(pic.sight),
        "amsler": size(pic.amsler), "inset": size(pic.inset),
        "inset_box": None if pic.inset_box is None else [float(v) for v in pic.inset_box],
    }


@action("explain", "disease_image")
def disease_image(req):
    pic = _picture_of(req)
    part = req.str("part")
    img = {"fundus": pic.fundus, "section": pic.section, "sight": pic.sight, "amsler": pic.amsler,
           "inset": pic.inset}.get(part)
    if img is None:
        raise LookupError(part)
    return Reply.png(img) if part == "amsler" else Reply.jpeg(img, 94)


@action("explain", "mechanism")
def mechanism(req):
    """기전 of a disease (mechanism_view.compose_mechanism): its steps, each with its drawing written down
    (``ops``, for t_explain_paint.js) — a section's picture is ``mechanism_picture?art=``."""
    d = _disease_of(req)
    steps = D.MECHANISMS.get(d.name)
    if not steps:
        raise LookupError("mechanism")
    with req.work():
        out = [{"title": st.title, "text": st.text, "art": st.art, "ops": _art_ops(st.art)} for st in steps]
    return {"name": d.name, "english": d.english, "aw": AW, "ah": AH, "steps": out,
            "head": "눈은 어떻게 보나요" if d.name == "정상 안저" else "어떻게 생기나요 (기전)",
            "model": "설명용 그림 — 이 환자의 소견이 아닙니다"}


@action("explain", "mechanism_picture")
def mechanism_picture(req):
    art = req.str("art")
    if art not in MECH_ARTS or art.split(":")[0] not in ("nerve", "section"):
        raise LookupError(art)
    with req.work():
        img, _s = _section_image(art)
    return Reply.png(img)


# ==================================================================================================
# 질환 샘플 (samples.py · ui/sample_compare.py · main_window.register_sample): the sample photos by disease
# ==================================================================================================
_lib_lock = threading.RLock()
_installed: set = set()
UPLOAD_MAX = 80 * 1024 * 1024          # a sample photo sent from the page: at most this many bytes


def _samples(req) -> SampleLibrary:
    """The library's sample folder — read afresh each time (the viewer's window may have changed it); the
    program's own samples go in the first time, as the viewer does (main_window.samples)."""
    lib = SampleLibrary(req.settings.library)
    root = str(lib.root)
    with _lib_lock:
        if root not in _installed:
            _installed.add(root)
            try:
                lib.install_builtin()
            except OSError:
                pass
    return lib


def _sample_path(lib: SampleLibrary, key: str) -> Path:
    """The sample photo ``key`` ("폴더/파일") names — only one of the sample library's own photos."""
    parts = str(key or "").split("/")
    if len(parts) != 2 or not all(parts) or any(x in ("..", ".") for x in parts):
        raise LookupError("sample")
    for d in lib.diseases():
        if folder_name(d) == parts[0]:
            for p in lib.photos(d):
                if p.name == parts[1]:
                    return p
    raise LookupError("sample")


def _patient_photo_text(row) -> str:
    """What the patient's photo is (main_window._sample_photo): eye · day · kind — never the name."""
    kind = MODALITY_LABELS.get(row["modality"] or "", row["modality"] or "")
    return " · ".join(t for t in (row["laterality"] or "", row["exam_date"] or "", kind) if t)


@action("explain", "samples")
def samples(req):
    """The diseases of the sample library (how many photos each, the disease picture each has, and their photos
    — key · note — for the row of diseases at the top of the window, ui/sample_bar.py) and where it is kept;
    ``id``: what the patient's photo is."""
    lib = _samples(req)
    with _lib_lock:
        out = []
        for name in lib.diseases():
            d = D.find(name)
            paths = lib.photos(name)
            out.append({"name": name, "count": len(paths), "explain": None if d is None else d.name,
                        "photos": [{"key": lib._key(p), "note": lib.note(p)} for p in paths]})
    patient = None
    if req.has("id"):
        row = req.db.get_image(req.int("id"))
        patient = None if row is None else _patient_photo_text(row)
    return {"diseases": out, "root": str(lib.root), "patient": patient, "name_max": NAME_MAX,
            "exts": sorted(PHOTO_EXTS), "marks_max": MARKS_MAX}


@action("explain", "sample_photos")
def sample_photos(req):
    """A disease's sample photos, in the order they were added: their key, number, note, who made them, and
    their 병변 표시 (samples.marks — ``{x, y, label}``, x · y as fractions of the photo)."""
    lib = _samples(req)
    disease = req.str("disease")
    with _lib_lock:
        return {"photos": [{"key": lib._key(p), "n": p.stem.rsplit("_", 1)[-1], "name": p.name, "note": lib.note(p),
                            "credit": lib.credit(p), "marks": lib.marks(p)} for p in lib.photos(disease)]}


@action("explain", "sample_marks", method="POST")
def sample_marks(req):
    """병변 표시 of a sample photo (``marks``: ``[{x, y, label}]``, at most 12) — kept with the sample
    (samples.set_marks; an empty list stays: the marks taken off do not come back). The marks as kept."""
    lib = _samples(req)
    path = _sample_path(lib, req.str("key"))
    marks = req.get("marks")
    if not isinstance(marks, list):
        raise ValueError("marks")
    with _lib_lock:
        lib.set_marks(path, marks)
        return {"marks": lib.marks(path)}


@action("explain", "sample_file")
def sample_file(req):
    """A sample photo (JPEG, at most ``SHOW_MAX`` long); ``thumb=1``: small, for the row under it."""
    lib = _samples(req)
    path = _sample_path(lib, req.str("key"))
    try:
        with req.work():
            if req.bool("thumb"):
                rgb = imaging.load_reduced(path, 264)
            else:
                rgb, _k = _small(imaging.load_rgb(path))
    except Exception as e:                       # (an unreadable file: said, as the viewer does)
        raise EditError(f"사진을 열 수 없습니다: {e}") from None
    if rgb.ndim == 2:
        rgb = np.dstack([rgb] * 3)
    return Reply.jpeg(rgb[..., :3], 90)


@action("explain", "sample_disease", method="POST")
def sample_disease(req):
    """질환 추가 · 이름 바꾸기 · 삭제 (``op`` add · rename · remove) — the name it has now."""
    lib = _samples(req)
    op, name = req.str("op"), req.str("name").strip()
    if op not in ("add", "rename", "remove"):
        raise ValueError("op")
    try:
        with _lib_lock:
            if op == "add":
                return {"name": lib.add_disease(name)}
            if op == "rename":
                return {"name": lib.rename_disease(name, req.str("new").strip())}
            lib.remove_disease(name)
            return {"name": None}
    except (ValueError, OSError) as e:
        raise EditError(str(e)) from None


@action("explain", "sample_upload", method="POST")
def sample_upload(req):
    """A photo file sent from the page (the body; ``name`` its file name) into the disease ``disease`` — as
    사진 추가… does (samples.add_file): copied in under a name of its own."""
    lib = _samples(req)
    disease, name = req.str("disease").strip(), Path(req.str("name") or "photo.jpg").name
    ext = Path(name).suffix.lower()
    if ext not in PHOTO_EXTS:
        raise EditError(f"사진 파일이 아닙니다: {name}")
    if not disease:
        raise EditError("질환 이름을 적으세요")
    if not req.body or len(req.body) > UPLOAD_MAX:
        raise EditError(f"사진을 열 수 없습니다: {name}")
    with tempfile.TemporaryDirectory(prefix="fv-sample-") as tmp:
        src = Path(tmp) / ("upload" + ext)
        src.write_bytes(req.body)
        try:
            imaging.load_reduced(src, 64)        # (a photo at all: a file that is not one stays out)
        except Exception:
            raise EditError(f"사진을 열 수 없습니다: {name}") from None
        try:
            with _lib_lock:
                dst = lib.add_file(disease, src)
        except (ValueError, OSError) as e:
            raise EditError(str(e)) from None
    return {"key": lib._key(dst), "name": dst.name}


@action("explain", "sample_note", method="POST")
def sample_note(req):
    """설명 of a sample photo (empty: none)."""
    lib = _samples(req)
    path = _sample_path(lib, req.str("key"))
    with _lib_lock:
        lib.set_note(path, req.str("note"))
        return {"note": lib.note(path)}


@action("explain", "sample_remove", method="POST")
def sample_remove(req):
    """샘플 삭제: the photo and its note."""
    lib = _samples(req)
    path = _sample_path(lib, req.str("key"))
    with _lib_lock:
        lib.remove_photo(path)
    return {"ok": True}


@action("explain", "register_sample", method="POST")
def register_sample(req):
    """보고 있는 사진을 질환 샘플로 (main_window.register_sample · 샘플 창의 [보고 있는 사진을 샘플로]): the photo
    ``id`` as shown (``st``: its processing on the screen), black outside its circle — where cameras write the
    patient's name — under a name of its own, with ``note``."""
    row = req.row("id")
    disease = req.str("disease").strip()
    if not disease:
        raise EditError("질환 이름을 적으세요")
    rgb = req.pixels(row)
    with req.work():
        shown = _masked(row, _shown(rgb, _state(req)))
    lib = _samples(req)
    try:
        with _lib_lock:
            path = lib.add_rgb(disease, shown, req.str("note"))
    except (ValueError, OSError) as e:
        raise EditError(f"등록하지 못했습니다: {e}") from None
    return {"disease": disease, "name": path.name, "key": lib._key(path)}


@action("explain", "restore_samples", method="POST")
def restore_samples(req):
    """프로그램 기본 샘플 다시 넣기: the program's samples that were deleted, back — how many."""
    lib = _samples(req)
    try:
        with _lib_lock:
            n = lib.restore_builtin()
    except OSError as e:
        raise EditError(f"넣지 못했습니다: {e}") from None
    return {"n": n, "text": f"프로그램 기본 샘플 {n}장을 다시 넣었습니다" if n else "프로그램 기본 샘플이 모두 있습니다"}


# ==================================================================================================
# 환자 화면 (as the program's 환자 모니터 was until 0.13.35): what the doctor's page shows, passed on to the patient's screen — a
# second browser window, a tablet, a TV — by 화면 번호. The doctor's page posts each change; the patient's
# page asks with the number it has seen and is answered when there is a newer one (or after a while).
# ==================================================================================================
SCREEN_WAIT = 25.0                     # a patient's screen waits at most this long for a change (seconds)
_screens: dict = {}
_screens_cond = threading.Condition()


def _channel(req) -> tuple:
    ch = re.sub(r"[^0-9A-Za-z_-]", "", req.str("ch") or "1")[:16] or "1"
    return (id(req.web), ch)


def _screen_state(st) -> dict:
    """What a patient's screen may be told: a photo (its id, the pins' places — numbers only, no words — and
    where the doctor's view is), a picture the doctor's page sent, or nothing (black)."""
    if not isinstance(st, dict):
        return {"kind": "none"}
    if st.get("kind") == "photo":
        try:
            pins = [[float(x), float(y)] for x, y in (st.get("pins") or [])[:64]]
            view = st.get("view")
            view = ([float(v) for v in view[:3]] + [bool(view[3])]) if isinstance(view, list) and len(view) >= 4 else None
            return {"kind": "photo", "id": int(st["id"]), "pins": pins, "view": view}
        except (TypeError, ValueError, KeyError):
            return {"kind": "none"}
    return {"kind": "none"}


def _screen_set(key, state: dict, picture: bytes | None = None) -> int:
    with _screens_cond:
        seq = (_screens.get(key) or {"seq": 0})["seq"] + 1
        _screens[key] = {"seq": seq, "state": state, "picture": picture}
        _screens_cond.notify_all()
        return seq


@action("explain", "screen", method="ANY")
def screen(req):
    """GET ``?ch=&since=``: what the screen ``ch`` shows, once it is newer than ``since`` (or after
    ``SCREEN_WAIT`` s: ``state`` null) — ``{seq, state}``. POST ``{ch, state}`` (the doctor's page): the screen
    shows ``state`` now (a picture comes with ``screen_post``)."""
    key = _channel(req)
    if req.body:
        return {"seq": _screen_set(key, _screen_state(req.get("state")))}
    since = req.int("since", 0)
    deadline = time.time() + min(SCREEN_WAIT, max(0.0, req.float("wait", SCREEN_WAIT)))
    with _screens_cond:
        while True:
            cur = _screens.get(key)
            if cur is not None and cur["seq"] != since:
                return {"seq": cur["seq"], "state": cur["state"]}
            left = deadline - time.time()
            if left <= 0:
                return {"seq": since, "state": None}
            _screens_cond.wait(left)


@action("explain", "screen_post", method="POST")
def screen_post(req):
    """The picture the screen ``ch`` shows (a JPEG, the body): 설명 모드's scene as the doctor sees it."""
    if not req.body or len(req.body) > 12 * 1024 * 1024 or not req.body.startswith(b"\xff\xd8"):
        raise ValueError("picture")
    return {"seq": _screen_set(_channel(req), {"kind": "picture"}, bytes(req.body))}


@action("explain", "screen_picture")
def screen_picture(req):
    with _screens_cond:
        cur = _screens.get(_channel(req))
        data = cur.get("picture") if cur else None
    if not data:
        raise LookupError("picture")
    return Reply(data, "image/jpeg")


# ==================================================================================================
# 대기실 화면 (ui/waiting_room.py — its slides, Qt-free there already: written here again without the window)
# ==================================================================================================
SLIDE_MS = 9000
SHOWN = ("당뇨망막병증", "나이관련 황반변성", "녹내장 (시신경 유두)", "망막박리")
WAITING_NOTE = "설명용 모형 그림입니다."      # (diseases.NOTE_MODEL speaks of "this patient": nobody's here)


def _waiting_sample():
    """A synthetic wide-field fundus as the program's own camera takes it, and its camera."""
    from .. import demo, placement
    prof = get_profile("reticam")
    rgb = demo.synth_fundus(eye="OD", fov_deg=prof.fov_deg, fov_type=prof.fov_type, projection=prof.projection,
                            size=(1200, 1200), seed=11)
    cx, cy, r = imaging.detect_circle(rgb)
    cam = placement.Camera(cx, cy, r, prof.fov_deg, prof.fov_type, prof.projection, prof.viewpoint, prof.radial_c)
    return rgb, cam


def _short(text: str, n: int = 150) -> str:
    text = " ".join(text.split())
    if len(text) <= n:
        return text
    cut = text[:n]
    stop = max(cut.rfind(". "), cut.rfind("다."))
    return cut[:stop + 2].strip() if stop > n // 2 else cut.rstrip() + "…"


@lru_cache(maxsize=1)
def waiting_slides() -> list:
    """The slides (waiting_room.slides): ``[{title, text, note, accent, picture}]``."""
    def slide(title, text, picture, note="", accent=""):
        return {"title": title, "text": text, "picture": picture, "note": note, "accent": accent}
    rgb, cam = _waiting_sample()
    fov = FC.internal_fov(cam)
    out = [slide(f"한 번에 망막의 약 {fov:.0f}°",
                 "초광각 안저카메라는 망막의 넓은 범위를 한 번에 촬영합니다. 가운데의 황반과 시신경부터 망막의 "
                 "주변부까지 한 장의 사진에서 확인할 수 있습니다.", rgb,
                 note="그림은 설명용 가상 사진입니다.")]
    pts = FC.outline(cam, FC.aim(cam))
    if pts is not None:
        out.append(slide("일반 안저사진과 비교",
                         "노란 원 안이 일반 안저카메라(45°)가 한 번에 담는 범위입니다. 그 바깥의 주변부에서 생기는 "
                         "망막박리 · 망막열공 · 당뇨망막병증의 변화도 한 장에서 함께 봅니다.", FC.picture(rgb, pts),
                         note="그림은 설명용 가상 사진입니다."))
    for name in SHOWN:
        d = D.BY_NAME.get(name)
        if d is None:
            continue
        pic = D.picture(name, min(1, len(d.stages) - 1))
        out.append(slide(name, _short(d.about), pic.fundus, note=WAITING_NOTE,
                         accent=("증상: " + _short(d.symptoms, 90)) if d.symptoms and d.symptoms != "—" else ""))
    normal = D.BY_NAME["정상 안저"]
    out.append(slide("안저 검사, 언제 받나요?", _short(normal.care, 200), D.picture("정상 안저").fundus,
                     accent="눈이 불편하지 않아도 망막의 병은 조용히 진행할 수 있습니다.", note=WAITING_NOTE))
    return out


@action("explain", "waiting")
def waiting(req):
    """대기실 화면: the slides' words (their pictures: ``waiting_picture?i=``), the clinic, how long a slide stays."""
    with req.work():
        slides = waiting_slides()
    return {"slides": [{"title": s["title"], "text": s["text"], "note": s["note"], "accent": s["accent"],
                        "size": [int(s["picture"].shape[1]), int(s["picture"].shape[0])]} for s in slides],
            "clinic": req.settings.clinic_name.strip(), "slide_ms": SLIDE_MS}


@action("explain", "waiting_picture")
def waiting_picture(req):
    with req.work():
        slides = waiting_slides()
    i = req.int("i", 0)
    if not 0 <= i < len(slides):
        raise LookupError("slide")
    return Reply.jpeg(slides[i]["picture"], 92)
