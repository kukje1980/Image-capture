"""정보 수정 — a photo given to a patient and its exam fields corrected — and 환자 정보 수정, without Qt:
the viewer's dialogs (ui/dialogs.py) and the web page of the sharing server (webapi.py) write through
these, so an edit means the same on either."""
from __future__ import annotations

from .extract.normalize import norm_date, norm_time
from .models import ExtractedMeta
from .photos import meta_of

EYES = ("OD", "OS", "OU")
SEXES = ("M", "F", "O")


class EditError(ValueError):
    """A value that cannot be written, in words for the user."""


class PatientConflict(Exception):
    """Another patient has the ID asked for: the two may be merged (``merge=True``)."""

    def __init__(self, other):
        super().__init__(other["patient_id"])
        self.other = other


def _date(text: str | None, what: str) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    d = norm_date(text)
    if not d:
        raise EditError(f"{what}을(를) YYYY-MM-DD 형식으로 입력하세요: {text}")
    return d


def edit_image(db, image_id: int, *, patient_id: str = "", name: str | None = None, birth_date: str | None = None,
               sex: str | None = None, exam_date: str | None = None, exam_time: str | None = None,
               laterality: str | None = None, modality: str | None = None, note: str | None = None) -> int | None:
    """Give the photo to the patient ``patient_id`` (registered now when new; an empty ID leaves it 미분류)
    and write its exam fields. A registered patient's name · birth date · sex change only where a value
    is given. Returns the photo's patient ref."""
    birth = _date(birth_date, "생년월일")
    exam = _date(exam_date, "검사일")
    pid = (patient_id or "").strip()
    name = (name or "").strip() or None
    sex = sex if sex in SEXES else None
    ref = None
    if pid:
        existing = db.find_patient(pid)
        if existing is None:
            ref = db.upsert_patient(ExtractedMeta(patient_id=pid, name=name, birth_date=birth, sex=sex))
        else:
            ref = existing["id"]
            changes = {k: v for k, v in (("name", name), ("birth_date", birth), ("sex", sex))
                       if v and v != existing[k]}
            if changes:
                db.update_patient(ref, **changes)
    eye = laterality if laterality in EYES else None
    extra = {}
    now = db.get_image(image_id)
    if now is None:
        raise LookupError("image")
    if eye in ("OD", "OS") and eye != now["laterality"]:
        # the eye stated here is the user's: not a guess the next search for the macula may turn
        # round (as 3D 설정 → 눈 writes it)
        meta = meta_of(now)
        meta.setdefault("sources", {})["laterality"] = "manual"
        extra["meta_json"] = meta
    time = (exam_time or "").strip()
    db.update_image(image_id, patient_ref=ref, **extra, exam_date=exam,
                    exam_time=norm_time(time) if time else None, laterality=eye,
                    modality=(modality or None), note=(note or "").strip() or None)
    return ref


PATIENT_FIELDS = ("patient_id", "name", "birth_date", "sex")
EXAM_FIELDS = ("exam_date", "exam_time", "laterality", "modality", "note")


def edit_images(db, image_id: int, others, changed, **values) -> int | None:
    """정보 수정 on several photos at once (0.13.88 — 고른 사진 · 전체): the photo the window was opened on
    (``image_id``) gets every value of the window, as :func:`edit_image`; each of the ``others`` gets only
    the fields ``changed`` in the window — the rest stays as that photo has it (its own eye, its own exam
    date). A patient typed in (환자 ID) takes every photo; a name · birth date · sex changed on a photo's
    patient changes that patient. Returns the first photo's patient ref."""
    ref = edit_image(db, image_id, **values)
    changed = {k for k in (changed or ()) if k in PATIENT_FIELDS + EXAM_FIELDS}
    for iid in dict.fromkeys(int(i) for i in others):
        if iid == image_id:
            continue
        row = db.get_image(iid)
        if row is None:
            continue
        own = db.get_patient(row["patient_ref"]) if row["patient_ref"] else None
        kw = {}
        if "patient_id" in changed:
            kw.update({k: values.get(k) for k in PATIENT_FIELDS})
        else:
            kw["patient_id"] = own["patient_id"] if own is not None else ""
            kw.update({k: values.get(k) for k in ("name", "birth_date", "sex") if k in changed})
        for k in EXAM_FIELDS:
            kw[k] = values.get(k) if k in changed else row[k]
        edit_image(db, iid, **kw)
    return ref


def new_patient(db, *, patient_id: str, name: str | None = None, birth_date: str | None = None,
                sex: str | None = None, note: str | None = None) -> tuple[int, bool]:
    """환자 → 환자 입력: register the patient typed in by hand — returns ``(ref, created)``.

    An ID that is registered already is that patient (``created`` False): what was typed fills only
    the fields that patient has empty, as an import does — nothing of a registered patient is
    overwritten here (환자 정보 수정 is where it is changed)."""
    pid = (patient_id or "").strip()
    if not pid:
        raise EditError("환자 ID는 비울 수 없습니다.")
    birth = _date(birth_date, "생년월일")
    had = db.find_patient(pid)
    ref = db.upsert_patient(ExtractedMeta(patient_id=pid, name=(name or "").strip() or None, birth_date=birth,
                                          sex=sex if sex in SEXES else None))
    note = (note or "").strip()
    if note and not (had is not None and had["note"]):
        db.update_patient(ref, note=note)
    return ref, had is None


def edit_patient(db, ref: int, *, patient_id: str, name: str | None = None, birth_date: str | None = None,
                 sex: str | None = None, note: str | None = None, merge: bool = False) -> int | None:
    """Write a patient's details. When another patient has the ID asked for: :class:`PatientConflict`,
    or with ``merge`` this patient's photos go to that one and the two become one — returns the ref
    merged into (None: written in place)."""
    pid = (patient_id or "").strip()
    if not pid:
        raise EditError("환자 ID는 비울 수 없습니다.")
    birth = _date(birth_date, "생년월일")
    if db.get_patient(ref) is None:
        raise LookupError("patient")
    other = db.find_patient(pid)
    if other is not None and other["id"] != ref:
        if not merge:
            raise PatientConflict(other)
        db.merge_patients(ref, other["id"])
        return other["id"]
    db.update_patient(ref, patient_id=pid, name=(name or "").strip() or None, birth_date=birth,
                      sex=sex if sex in SEXES else None, note=(note or "").strip() or None)
    return None
