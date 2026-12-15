"""A photo's places on the retina — its image circle, optic disc and macula (fovea) — and how they are
found, marked by hand and kept. Nothing here touches Qt: the viewer window (ui/main_window.py) and
the web page of the sharing server (webapi.py) both read and write the marks through these functions,
so a photo looks the same on either.

* The disc and the macula are found together (``imaging.detect_landmarks``) the first time a photo is
  shown, and found again once when the way of finding them improved (``imaging.LANDMARKS_VERSION``).
* A place marked by hand (``meta_json["sources"][field] == "manual"``) is never looked for again —
  until 다시 찾기 (:func:`redetect`) drops it.
* An eye that was only guessed (``disc-estimate`` / ``fovea-estimate``) is set from the side of the
  disc the macula is found on.
"""
from __future__ import annotations

import json
from typing import Callable

import numpy as np

from . import imaging, placement
from .profiles import get_profile

Loader = Callable[[object], "np.ndarray | None"]     # an images row -> its pixels (None: unreadable)


def meta_of(row) -> dict:
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except (TypeError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def marks_of(row) -> tuple:
    """Image circle, optic disc and fovea of a photo (pixels; None where not known)."""
    circle = (row["circle_cx"], row["circle_cy"], row["circle_r"]) if row["circle_r"] else None
    disc = (row["disc_x"], row["disc_y"]) if row["disc_x"] is not None else None
    fovea = (row["fovea_x"], row["fovea_y"]) if row["fovea_x"] is not None else None
    return circle, disc, fovea


def camera(row, fov: float | None = None, fov_type: str | None = None,
           projection: str | None = None) -> placement.Camera | None:
    """How the photo maps to directions on the eye: its stored field of view and projection (or the
    profile's — for a photo of an unknown camera the one its own disc and macula give, :func:`field_of`),
    or the ones given (사진 맞춤 of the photo on screen)."""
    if not row["circle_r"]:
        return None
    prof = get_profile(row["profile"])
    return placement.Camera(row["circle_cx"], row["circle_cy"], row["circle_r"],
                            fov if fov is not None else field_of(row),
                            fov_type or row["fov_type"] or prof.fov_type,
                            projection or row["projection"] or prof.projection,
                            prof.viewpoint, prof.radial_c)


# 0.13.82: a photo of an unknown camera (일반 안저카메라, 45° only because nothing else was known) whose
# disc and macula say it is another size — a wide-field photo brought from elsewhere was drawn at 45°, far
# smaller than it is, its disc short of the eye's own disc — is shown at the size its disc and macula give
# (placement.fit_fov: 4.5 mm apart). A photo they put near the default keeps it (one eye's disc–macula
# distance differs from the next by a tenth and more: a 45° photo comes out 41–45°).
FIELD_GUESS_OFF = 0.2                                   # off the default by more than this: the guess
FIELD_GUESS_RANGE = {"external": (15.0, 120.0), "internal": (20.0, 220.0)}
NO_FIELD_GUESS = ("montage", "anterior", "disc", "glaucoma")
UNKNOWN_FIELD_SOURCES = (None, "", "profile")           # a field nobody chose: the profile's default


def field_guess(row) -> float | None:
    """The field of view (whole degrees, in the photo's own convention) a photo of an unknown camera is
    shown with because its disc and macula put it far from the default (``None``: the stored or the
    default field stays — a camera of its own, a field chosen by hand or saved, no disc or macula, a
    sheet the viewer made, or a guess out of reason)."""
    if field_known(row) or not row["circle_r"] or row["disc_x"] is None or row["fovea_x"] is None:
        return None
    if (row["modality"] or "") in NO_FIELD_GUESS:
        return None
    prof = get_profile(row["profile"])
    if meta_of(row).get("sources", {}).get("fov_deg") not in UNKNOWN_FIELD_SOURCES:
        return None                                     # (set by hand or saved: 화각·투영 저장)
    if row["fov_deg"] and abs(float(row["fov_deg"]) - prof.fov_deg) > 0.05:
        return None
    fov_type = row["fov_type"] or prof.fov_type
    cam = placement.Camera(row["circle_cx"], row["circle_cy"], row["circle_r"], prof.fov_deg, fov_type,
                           row["projection"] or prof.projection, prof.viewpoint, prof.radial_c)
    try:
        fov = placement.fit_fov(cam, (row["fovea_x"], row["fovea_y"]), (row["disc_x"], row["disc_y"]))
    except (ValueError, ZeroDivisionError, FloatingPointError):
        return None
    lo, hi = FIELD_GUESS_RANGE.get(fov_type, FIELD_GUESS_RANGE["external"])
    if fov is None or not lo <= fov <= hi or abs(fov / prof.fov_deg - 1.0) <= FIELD_GUESS_OFF:
        return None
    return float(round(fov))


def field_of(row) -> float:
    """The field of view a photo is shown and measured with: the stored one (or the profile's), or for a
    photo of an unknown camera that its disc and macula put elsewhere, :func:`field_guess`."""
    guess = field_guess(row)
    if guess is not None:
        return guess
    return float(row["fov_deg"] or get_profile(row["profile"]).fov_deg)


MAKER_FIELD_SOURCES = ("profile", "user", "manual", "")      # (none of them the camera's own data)


def field_known(row) -> bool:
    """The camera gives the photo's field of view — a camera of its own (RetiCam 176°, APOLLO, VK-2) or
    its data (DICOM) — so it is not taken from the disc and the macula: 황반–유두 거리로 크기 맞춤 is for
    the photos of an unknown camera only (0.13.78: one eye's disc–fovea distance differs from the next by
    a tenth and more, and the RetiCam's 176° came out 156° or 203°)."""
    if (row["profile"] or "generic") != "generic":
        return True
    return meta_of(row).get("sources", {}).get("fov_deg") not in (None, *MAKER_FIELD_SOURCES)


def put_back_reticam_fields(db) -> int:
    """RetiCam 3100 Plus photos whose field of view was set from the disc and the macula (156°, 203° …) put
    back at the camera's own (176°) — its montages (220°) and the older 50° class stay. Returns how many."""
    prof = get_profile("reticam")
    n = 0
    with db.batch():
        for r in db.profile_images(prof.key):
            if (r["modality"] or "") == "montage" or (r["fov_type"] or prof.fov_type) != "internal":
                continue
            if r["fov_deg"] is not None and abs(float(r["fov_deg"]) - prof.fov_deg) > 0.05:
                db.update_image(r["id"], fov_deg=prof.fov_deg)
                n += 1
    return n


def by_hand(row, field: str) -> bool:
    """The disc or the macula was marked by hand (2D right-click or 황반 지정 · 유두 지정)."""
    return meta_of(row).get("sources", {}).get(field) == "manual"


def set_source(db, image_id: int, field: str, source: str | None) -> None:
    """Where a value of the photo came from (``None``: forget it)."""
    row = db.get_image(image_id)
    if row is None:
        return
    meta = meta_of(row)
    sources = meta.setdefault("sources", {})
    if source:
        sources[field] = source
    else:
        sources.pop(field, None)
    db.update_image(image_id, meta_json=meta)


def set_laterality(db, image_id: int, eye: str | None, source: str) -> None:
    row = db.get_image(image_id)
    if row is None:
        return
    meta = meta_of(row)
    meta.setdefault("sources", {})["laterality"] = source
    db.update_image(image_id, laterality=eye, meta_json=meta)


def find_fovea(row, rgb) -> tuple[float, float] | None:
    """The macula beside the photo's disc as stored (None: no disc, no circle, or not a fundus photo)."""
    cam = camera(row)
    if cam is None or row["disc_x"] is None or row["modality"] in ("anterior", "disc", "glaucoma"):
        return None
    found = imaging.detect_fovea(rgb, cam, (row["disc_x"], row["disc_y"]), row["laterality"])
    return None if found is None else (found[0], found[1])


def find_marks(db, row, rgb, circle=None) -> tuple:
    """The disc and the macula of a photo, found together (``imaging.detect_landmarks``: a bright
    lesion is not taken for the disc): ``(disc, fovea)`` in pixels, None where not found. An eye
    that was only guessed is set from the side of the disc the macula is on."""
    prof = get_profile(row["profile"])
    circle = circle or ((row["circle_cx"], row["circle_cy"], row["circle_r"]) if row["circle_r"] else None)
    if circle is None or row["modality"] in ("montage", "anterior"):
        return None, None
    cam = placement.Camera(*circle, row["fov_deg"] or prof.fov_deg, row["fov_type"] or prof.fov_type,
                           row["projection"] or prof.projection, prof.viewpoint, prof.radial_c)
    src = meta_of(row).get("sources", {}).get("laterality")
    guessed = row["laterality"] not in ("OD", "OS") or src in ("disc-estimate", "fovea-estimate")
    disc, found = imaging.detect_landmarks(rgb, cam, None if guessed else row["laterality"],
                                           search=prof.disc_search, reach=prof.disc_reach)
    if row["modality"] in ("disc", "glaucoma"):
        found = None
    if guessed:
        if found is not None and found[3] != row["laterality"]:
            set_laterality(db, row["id"], found[3], "fovea-estimate")
        elif found is None and row["laterality"] not in ("OD", "OS") and disc is not None:
            eye = imaging.laterality_from_disc(disc, circle)
            if eye:
                set_laterality(db, row["id"], eye, "disc-estimate")
    return (disc[:2] if disc else None), (found[:2] if found else None)


def _marks_outdated(row) -> bool:
    """The disc and macula were found the way of an older version (and not marked by hand)."""
    version = meta_of(row).get("landmarks") or 1
    try:
        version = int(version)
    except (TypeError, ValueError):
        version = 1
    hand = by_hand(row, "disc") or by_hand(row, "fovea")
    return bool(version < imaging.LANDMARKS_VERSION and not hand and row["circle_r"]
                and row["modality"] not in ("montage", "anterior"))


def optos_unchecked(row) -> bool:
    """A photo of 일반 안저카메라 (45° only because nothing else was known) imported before it was looked at
    as the Optos photo it may be (0.13.83, :func:`make_optos`) — not one whose field was chosen or saved."""
    if (row["profile"] or "generic") != "generic" or not row["circle_r"]:
        return False
    if (row["modality"] or "") in NO_FIELD_GUESS:
        return False
    if row["fov_deg"] and abs(float(row["fov_deg"]) - get_profile("generic").fov_deg) > 0.05:
        return False
    meta = meta_of(row)
    try:
        if int(meta.get("optos") or 0) >= imaging.OPTOS_CHECK:
            return False
    except (TypeError, ValueError):
        pass
    sources = meta.get("sources") if isinstance(meta.get("sources"), dict) else {}
    return sources.get("fov_deg") in UNKNOWN_FIELD_SOURCES


OPTOS_BY_COLOUR = "Optos 초광각 — 사진의 색(빨강 + 초록, 파랑 없음)과 장비 테두리로 판단"


def circle_of(row, rgb) -> tuple[float, float, float]:
    """The image circle a photo is found with anew (다시 분석): an Optos photo's 200° field (0.13.83), else
    the illuminated circle (``imaging.detect_circle``)."""
    if (row["profile"] or "") == "optos" and (row["modality"] or "") not in NO_FIELD_GUESS:
        wide = imaging.optos_field(rgb, known=True)
        if wide is not None:
            return wide
    return imaging.detect_circle(rgb)


def piece_deg(row) -> float | None:
    """A piece cut out of an Optos photo (its field's centre outside it, ``imaging.optos_circle``): how far
    the middle of the piece lies from the centre of the field (degrees at the eye centre) — None: not one."""
    if (row["profile"] or "") != "optos" or not row["circle_r"] or not row["width"] or not row["height"]:
        return None
    w, h = float(row["width"]), float(row["height"])
    if 0.0 <= row["circle_cx"] <= w and 0.0 <= row["circle_cy"] <= h:
        return None
    cam = camera(row)
    q = cam.direction(w / 2.0, h / 2.0) if cam is not None else None
    return None if q is None else placement.angle_between(q, placement.POLE)


def piece_range(row) -> tuple[float, float] | None:
    """A piece cut out of an Optos photo (:func:`piece_deg`): the nearest and farthest of its retina from the
    centre of the field (degrees at the eye centre; out to the device's rim) — None: not one."""
    if piece_deg(row) is None:
        return None
    cam = camera(row)
    w, h = float(row["width"]), float(row["height"])
    xs, ys = np.meshgrid(np.linspace(0.0, w, 41), np.linspace(0.0, h, 41))
    dirs, inside = cam.directions(xs.ravel(), ys.ravel())
    if not inside.any():
        return None
    ang = np.degrees(np.arccos(np.clip(dirs[inside] @ placement.POLE, -1.0, 1.0)))
    return float(ang.min()), float(ang.max())


def make_optos(db, row, rgb) -> object:
    """0.13.83: a photo of no named camera in an Optos's colours (``imaging.optos_field``) is an Optos photo —
    its 200° field across the frame (or out to the device's rim in a piece cut out of one), not the 45° circle
    it was imported with — and its disc and macula are found again with that field (marks made by hand
    stay). Looked at once (meta ``optos``); returns the row as it is now."""
    meta = meta_of(row)
    meta["optos"] = imaging.OPTOS_CHECK
    wide = imaging.optos_field(rgb, known=imaging.optos_size((row["width"], row["height"])))
    if wide is None:
        db.update_image(row["id"], meta_json=meta)
        return db.get_image(row["id"])
    prof = get_profile("optos")
    meta["profile_name"] = prof.name
    raw = meta.get("raw") if isinstance(meta.get("raw"), dict) else {}
    raw["장비 판단"] = OPTOS_BY_COLOUR
    meta["raw"] = raw
    db.update_image(row["id"], profile=prof.key, fov_deg=prof.fov_deg, fov_type=prof.fov_type,
                    projection=prof.projection, circle_cx=wide[0], circle_cy=wide[1], circle_r=wide[2],
                    meta_json=meta)
    row = db.get_image(row["id"])
    hand_disc, hand_fovea = by_hand(row, "disc"), by_hand(row, "fovea")
    if hand_disc and hand_fovea:
        return row
    if meta.get("sources", {}).get("laterality") in ("disc-estimate", "fovea-estimate"):
        set_laterality(db, row["id"], None, "")         # (told by marks found with the 45° circle: anew)
        row = db.get_image(row["id"])
    disc, fovea = find_marks(db, row, rgb)      # (found with the 45° circle: not kept — nothing found, nothing)
    marks = {}
    if not hand_disc:
        marks.update(disc_x=disc[0] if disc else None, disc_y=disc[1] if disc else None)
    if not hand_fovea:
        marks.update(fovea_x=fovea[0] if fovea else None, fovea_y=fovea[1] if fovea else None)
    meta = meta_of(db.get_image(row["id"]))
    meta["landmarks"] = imaging.LANDMARKS_VERSION
    db.update_image(row["id"], meta_json=meta, **marks)
    return db.get_image(row["id"])


def needs_look(row) -> bool:
    """Whether :func:`ensure_fovea` would look at the photo at all (read its pixels, find a mark). Most
    photos: no — the web page's description of one then waits for no photo being worked on (0.13.79)."""
    return (_marks_outdated(row) or (row["fovea_x"] is None and row["disc_x"] is not None)
            or optos_unchecked(row))


def ensure_fovea(db, row, load: Loader) -> tuple[object, bool]:
    """When a photo is first shown: a photo of no named camera imported before 0.13.83 is looked at as the
    Optos photo it may be (:func:`make_optos`), its disc and macula found the way of an older version are
    found again, together (once; marks made by hand stay), and a photo imported before the fovea was
    looked for gets its fovea. Returns ``(row as it is now, tried)`` — ``tried``: looked at, so the
    caller need not look again this session."""
    rgb = None
    if optos_unchecked(row):
        rgb = load(row)
        if rgb is None:
            return row, True
        row = make_optos(db, row, rgb)
        if row["profile"] == "optos":
            return row, True
    if _marks_outdated(row):
        rgb = load(row) if rgb is None else rgb
        if rgb is None:
            return row, True
        disc, fovea = find_marks(db, row, rgb)
        meta = meta_of(db.get_image(row["id"]))
        meta["landmarks"] = imaging.LANDMARKS_VERSION
        marks = {}
        if disc is not None:                    # (nothing found now: what was found before stays —
            marks = dict(disc_x=disc[0], disc_y=disc[1],                # a photo never loses its disc
                         fovea_x=fovea[0] if fovea else None,           # by being looked at)
                         fovea_y=fovea[1] if fovea else None)
        db.update_image(row["id"], meta_json=meta, **marks)
        return db.get_image(row["id"]), True
    if row["fovea_x"] is not None or row["disc_x"] is None:
        return row, rgb is not None
    rgb = load(row) if rgb is None else rgb
    fovea = find_fovea(row, rgb) if rgb is not None else None
    if fovea is None:
        return row, True
    db.update_image(row["id"], fovea_x=fovea[0], fovea_y=fovea[1])
    return db.get_image(row["id"]), True


def set_disc(db, image_id: int, x: float, y: float, load: Loader, cam: placement.Camera | None = None):
    """Store a photo's optic disc where it was pointed at (marked by hand). A macula that was looked for
    beside the old disc is kept only if it still fits the new one; else it is looked for again."""
    set_source(db, image_id, "disc", "manual")
    db.update_image(image_id, disc_x=x, disc_y=y)
    row = db.get_image(image_id)
    cam = cam or camera(row)
    if cam is not None and row["fovea_x"] is not None and not by_hand(row, "fovea"):
        a, b = cam.direction(row["fovea_x"], row["fovea_y"]), cam.direction(x, y)
        if a is None or b is None or not (12.0 <= placement.angle_between(a, b) <= 32.0):
            db.update_image(image_id, fovea_x=None, fovea_y=None)
            row = db.get_image(image_id)
    if row["fovea_x"] is None:
        rgb = load(row)
        fovea = find_fovea(row, rgb) if rgb is not None else None
        if fovea is not None:
            db.update_image(image_id, fovea_x=fovea[0], fovea_y=fovea[1])
            row = db.get_image(image_id)
    return row


def set_fovea(db, image_id: int, x: float, y: float):
    """Store a photo's macula where it was pointed at (marked by hand)."""
    set_source(db, image_id, "fovea", "manual")
    db.update_image(image_id, fovea_x=x, fovea_y=y)
    return db.get_image(image_id)


def redetect(db, image_id: int, load: Loader, *, circle_too: bool = False):
    """다시 찾기: the marks made by hand are dropped and the disc and the macula found again
    (``circle_too``: the image circle as well — 다시 분석)."""
    row = db.get_image(image_id)
    rgb = load(row) if row is not None else None
    if rgb is None:
        return row
    for field in ("disc", "fovea"):
        set_source(db, image_id, field, None)
    row = db.get_image(image_id)
    if circle_too or not row["circle_r"]:
        circle = circle_of(row, rgb)
        db.update_image(image_id, circle_cx=circle[0], circle_cy=circle[1], circle_r=circle[2])
        row = db.get_image(image_id)
    circle = (row["circle_cx"], row["circle_cy"], row["circle_r"])
    disc, fovea = (find_marks(db, row, rgb, circle) if row["modality"] not in ("montage", "anterior")
                   else (None, None))
    meta = meta_of(db.get_image(image_id))
    meta["landmarks"] = imaging.LANDMARKS_VERSION
    db.update_image(image_id, meta_json=meta, disc_x=disc[0] if disc else None, disc_y=disc[1] if disc else None,
                    fovea_x=fovea[0] if fovea else None, fovea_y=fovea[1] if fovea else None)
    return db.get_image(image_id)
