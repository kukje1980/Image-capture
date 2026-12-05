"""Normalisation of the many spellings capture software uses for dates, sex,
eye (laterality) and imaging mode, plus a tolerant ``key: value`` parser for
free text (EXIF comments, sidecar .txt/.ini/.xml files)."""
from __future__ import annotations

import re
from datetime import date, datetime

_HANGUL = re.compile(r"[가-힣]")


def has_hangul(s: str) -> bool:
    return bool(_HANGUL.search(s or ""))


# -- what the clinic set (설정 → 파일명 · 정보 파일; Settings.date_order · custom_sidecar_keys) ---------
# The day and month of a date written with the year last (03/10/2026): "auto" — 05.03.2024 (dots) day
# first, with / or - not read when both could be the month; "dmy" / "mdy" — always day / month first.
DATE_ORDERS = ("auto", "dmy", "mdy")
_DATE_ORDER = "auto"
# Key names of the clinic's own records: normalised key -> field ("" = the key is not read)
_CUSTOM_KEYS: dict[str, str] = {}

# What a custom key may be set to (설정 → 파일명 · 정보 파일 → 정보 파일 키 이름): the words → field
_FIELD_WORDS = {
    "patient_id": ("환자id", "환자번호", "id", "patientid", "pid"),
    "name": ("이름", "환자이름", "성명", "name"),
    "birth_date": ("생년월일", "birthdate", "birth"),
    "sex": ("성별", "sex"),
    "exam_date": ("검사일", "촬영일", "검사일시", "촬영일시", "examdate", "date"),
    "exam_time": ("검사시각", "촬영시각", "시각", "examtime", "time"),
    "laterality": ("눈", "좌우", "laterality", "eye"),
    "modality": ("촬영종류", "종류", "modality"),
    "device": ("장비", "device"),
    "description": ("설명", "메모", "description"),
    "": ("무시", "읽지않음", "ignore", "-"),
}
_FIELD_OF_WORD = {w: f for f, words in _FIELD_WORDS.items() for w in words}
_KEY_LINE = re.compile(r"^\s*(?P<key>.+?)\s*(?:=|→|->|:)\s*(?P<field>.+?)\s*$")


def _norm_key(key: str) -> str:
    return re.sub(r"[\s_.\-/]", "", key).lower()


def parse_custom_keys(lines) -> tuple[dict[str, str], list[str]]:
    """``({key: field}, lines not understood)`` of ``키 = 항목`` lines (``PtNo = 환자 ID``,
    ``ShotDate = 검사일``, ``Date = 무시``); empty lines and ``#`` notes are left out."""
    keys: dict[str, str] = {}
    bad: list[str] = []
    for line in lines or ():
        if not isinstance(line, str) or not line.strip() or line.strip().startswith("#"):
            continue
        m = _KEY_LINE.match(line)
        field = _FIELD_OF_WORD.get(re.sub(r"\s+", "", m.group("field")).lower()) if m else None
        key = _norm_key(m.group("key")) if m else ""
        if field is None or not key:
            bad.append(line.strip())
        else:
            keys[key] = field
    return keys, bad


def configure(date_order: str = "auto", custom_keys=()) -> list[str]:
    """Read dates and keys as the clinic set (설정 → 파일명 · 정보 파일) from now on; returns the key lines
    that could not be read. ``configure()`` goes back to the first settings."""
    global _DATE_ORDER, _CUSTOM_KEYS
    _DATE_ORDER = date_order if date_order in DATE_ORDERS else "auto"
    keys, bad = parse_custom_keys(custom_keys)
    _CUSTOM_KEYS = keys            # (replaced in one step: another thread reading a file never sees them empty)
    return bad


def norm_date(s: str | None, *, min_year: int = 1900, max_year: int = 2100,
              order: str | None = None) -> str | None:
    """Return ``YYYY-MM-DD`` for the usual spellings, else ``None``.

    Accepts YYYYMMDD, YYYY-MM-DD / . / / / _ separators, EXIF
    ``YYYY:MM:DD[ hh:mm:ss]``, DICOM DA and ISO datetimes. Two-digit years
    (YYMMDD) are only accepted when ``min_year`` allows it. ``order``: the day and month of
    ``03/10/2026`` (``DATE_ORDERS``; default: as :func:`configure` set).
    """
    order = _DATE_ORDER if order is None else order
    if not s:
        return None
    s = str(s).strip()
    k = re.match(r"^(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일?", s)   # 2024년 3월 5일
    m = re.match(r"^(\d{4})[-./:_ ]?(\d{1,2})[-./:_ ]?(\d{1,2})(?:$|[ T_\-]?\d)", s)
    if k:
        y, mo, d = (int(g) for g in k.groups())
    elif m and (len(s) >= 8 or re.match(r"^\d{4}\D", s)):
        y, mo, d = (int(g) for g in m.groups())
    else:
        # YYMMDD, and YY.MM.DD / YY-MM-DD as written by hand in Korea
        m = re.match(r"^(\d{2})(\d{2})(\d{2})$", s) or re.match(r"^(\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})\.?$", s)
        if not m:
            m2 = re.match(r"^(\d{1,2})([./-])(\d{1,2})\2(\d{4})(?:$|[ T])", s)   # DD.MM.YYYY · MM/DD/YYYY
            if not m2:
                return None
            a, sep, b, y = int(m2.group(1)), m2.group(2), int(m2.group(3)), int(m2.group(4))
            if a == b or a > 12 >= b:                   # 25/03/2024: day first
                d, mo = a, b
            elif b > 12 >= a:                           # 03/25/2024: month first (US)
                mo, d = a, b
            elif order == "mdy":                        # 03/10/2026 as the clinic said: March 10
                mo, d = a, b
            elif order == "dmy" or sep == ".":          # … 3 October; 05.03.2024 is written day first (Europe)
                d, mo = a, b
            else:                                       # 03/10/2026: 3 October or March 10 — not guessed
                return None
        else:
            yy, mo, d = (int(g) for g in m.groups())
            y = 2000 + yy if yy <= (datetime.now().year % 100) else 1900 + yy
    if not (min_year <= y <= max_year):
        return None
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def norm_time(s: str | None) -> str | None:
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r"^(\d{1,2})[:\-._]?(\d{2})(?:[:\-._]?(\d{2}))?", s)
    if not m:
        return None
    h, mi, se = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if h > 23 or mi > 59 or se > 59:
        return None
    return f"{h:02d}:{mi:02d}:{se:02d}"


_SEX = {
    "M": "M", "MALE": "M", "남": "M", "남자": "M", "남성": "M",
    "F": "F", "FEMALE": "F", "W": "F", "여": "F", "여자": "F", "여성": "F",
    "O": "O", "OTHER": "O",
}


def _one_meaning(s: str, table: dict, filler: frozenset = frozenset()) -> str | None:
    """``s`` as one entry of ``table`` — also written twice or with punctuation, ``R(우)``,
    ``OD(우안)``, ``Rt.``, ``여(F)``: every word means the same (``filler`` words aside), or nothing."""
    t = str(s).strip().upper()
    if t in table:
        return table[t]
    words = [w for w in re.split(r"[^0-9A-Z가-힣]+", t) if w and w not in filler]
    meanings = {table.get(w) for w in words}
    return meanings.pop() if len(meanings) == 1 and None not in meanings else None


def norm_sex(s: str | None) -> str | None:
    if not s:
        return None
    return _one_meaning(s, _SEX)


_EYE = {
    "OD": "OD", "R": "OD", "RE": "OD", "RIGHT": "OD", "RT": "OD", "우": "OD", "우안": "OD", "오른쪽": "OD",
    "오른눈": "OD", "오른쪽눈": "OD", "우측": "OD",
    "OS": "OS", "L": "OS", "LE": "OS", "LEFT": "OS", "LT": "OS", "좌": "OS", "좌안": "OS", "왼쪽": "OS",
    "왼눈": "OS", "왼쪽눈": "OS", "좌측": "OS",
    "OU": "OU", "B": "OU", "BOTH": "OU", "양안": "OU",
}
_EYE_FILLER = frozenset(("EYE", "SIDE", "눈"))      # "Right eye", "오른쪽 눈"


def norm_eye(s: str | None) -> str | None:
    if not s:
        return None
    return _one_meaning(s, _EYE, _EYE_FILLER)


_MODALITY = {
    "COLOR": "color", "COLOUR": "color", "COL": "color", "RGB": "color", "CF": "color", "컬러": "color",
    "MCOLOR": "color",
    "RF": "redfree", "REDFREE": "redfree", "RED-FREE": "redfree", "RED_FREE": "redfree", "GREEN": "redfree",
    "AF": "af", "FAF": "af", "AUTOFLUORESCENCE": "af", "자가형광": "af",
    "FA": "fa", "FAG": "fa", "FFA": "fa", "형광": "fa",
    "ICG": "icg", "ICGA": "icg",
    "IR": "ir", "NIR": "ir", "INFRARED": "ir", "적외선": "ir",
    "ANT": "anterior", "ANTERIOR": "anterior", "전안부": "anterior",
    "MONTAGE": "montage", "MOSAIC": "montage", "PANORAMA": "montage", "몽타주": "montage",
}


def norm_modality(s: str | None) -> str | None:
    if not s:
        return None
    return _MODALITY.get(str(s).strip().upper())


def clean_name(s: str | None) -> str | None:
    """DICOM-style ``Family^Given`` -> ``Family Given``; trims padding/odd chars."""
    if not s:
        return None
    s = str(s).replace("^", " ").replace("\x00", " ")
    s = re.sub(r"\s+", " ", s).strip(" _-.,")
    if re.fullmatch(r"[가-힣]{1,2} [가-힣]{1,4}", s):  # 박^지호 -> 박지호
        s = s.replace(" ", "")
    return s or None


# ---------------------------------------------------------------------------
# key: value text
# ---------------------------------------------------------------------------
_KEYMAP = {
    "patient_id": ("patientid", "pid", "id", "patid", "chartno", "chart", "chartnumber", "mrn",
                   "환자번호", "등록번호", "차트번호", "환자id", "patientno", "patientnumber",
                   "regno", "registrationno", "registrationnumber", "chartid", "환자등록번호", "차트no"),
    "name": ("patientname", "name", "patient", "patname", "fullname", "이름", "성명", "환자명", "환자이름"),
    "_last": ("lastname", "familyname", "surname", "성"),
    "_first": ("firstname", "givenname", "이름(名)"),
    "birth_date": ("birthdate", "birthday", "dob", "dateofbirth", "birth", "patientbirthdate", "생년월일", "생일"),
    "sex": ("sex", "gender", "patientsex", "성별"),
    # (a date with its time, "2026-03-10 10:15:30" / 20260310101530: the time is taken from it too)
    "exam_date": ("examdate", "studydate", "date", "capturedate", "acquisitiondate", "shootingdate",
                  "contentdate", "검사일", "촬영일", "검사일자", "촬영일자",
                  "examdatetime", "studydatetime", "acquisitiondatetime", "capturedatetime", "contentdatetime",
                  "shootingdatetime", "datetimeoriginal", "datetime", "검사일시", "촬영일시", "검사날짜", "촬영날짜"),
    "exam_time": ("examtime", "studytime", "time", "capturetime", "acquisitiontime", "촬영시각", "검사시각", "촬영시간"),
    "laterality": ("eye", "laterality", "imagelaterality", "side", "lr", "눈", "좌우", "안",
                   "eyeside", "whicheye", "안구", "눈구분", "좌우구분", "좌우안"),
    "modality": ("mode", "modality", "type", "imagetype", "filter", "촬영종류", "촬영모드"),
    "device": ("device", "camera", "model", "equipment", "장비", "장비명"),
    "description": ("comment", "comments", "description", "memo", "note", "비고", "메모"),
}
_KEYLOOKUP = {alias: f for f, aliases in _KEYMAP.items() for alias in aliases}
# Words that also turn up in text that has nothing to do with a patient ("id=5" in a URL, an
# XMP packet's ``id``, "Name: Sunset", "Type: screenshot"). In free text inside a picture file
# (``strict``) they only count when the text reads as a patient record — see parse_key_values.
_GENERIC_KEYS = frozenset((
    "id", "pid", "name", "patient", "fullname", "chart", "birth", "date", "time", "side", "lr", "안", "성",
    "type", "mode", "filter", "model", "device", "camera", "equipment", "comment", "comments",
    "description", "memo", "note", "lastname", "firstname", "surname", "sex", "gender", "눈", "이름",
))
_PATIENT_FIELDS = ("patient_id", "name", "_last", "_first", "birth_date", "sex")
_KV = re.compile(r"(?P<key>[A-Za-z가-힣][A-Za-z가-힣0-9 _.()/-]{0,30}?)\s*[:=]\s*(?P<val>[^;\n\r|&]*)")


def canonical_key(key: str, custom: dict[str, str] | None = None) -> str | None:
    """The field ``key`` names: the clinic's own key names first (``custom``, default: as
    :func:`configure` set; a key set to 무시 names none), then the known ones."""
    k = _norm_key(key)
    custom = _CUSTOM_KEYS if custom is None else custom
    if k in custom:
        return custom[k] or None
    return _KEYLOOKUP.get(k)


def is_generic_key(key: str) -> bool:
    return re.sub(r"[\s_.\-/]", "", key).lower() in _GENERIC_KEYS


def valid_patient_id(value: str | None) -> bool:
    """A value that can be a chart number: short, one word, no URL / path / sentence."""
    v = re.sub(r"\s+", "", value or "")
    return bool(v) and len(v) <= 32 and re.fullmatch(r"[\w\-.#+]+", v) is not None \
        and v.lower() not in ("none", "null", "unknown", "anonymous", "n/a", "na", "test", "0")


def valid_person_name(value: str | None) -> bool:
    """A value that can be a person's name: no digits-only, no ``key: value`` / URL remains."""
    v = (value or "").strip()
    return bool(v) and len(v) <= 40 and not re.search(r"[:=/\\@<>{}\[\]|;]|\d{3}", v) \
        and re.search(r"[^\W\d_]", v) is not None


# Keys that say only "date" / "time": read after the ones that say which date (ExamDate, 촬영일 …),
# so an export's own time stamp next to them does not become the exam date.
_WEAK_KEYS = frozenset(("date", "time", "datetime"))

# A date written that could not be read: kept in ``meta.raw`` under this label (+ the field's name), so
# the import can say the exam date it used instead came from the file's time.
UNREAD = "읽지 못한 "
_DATE_LABELS = {"exam_date": "검사일", "birth_date": "생년월일"}
# Sex as a number in a record (ISO 5218, and the 7th digit of a Korean resident number): 1 · 3 male,
# 2 · 4 female. Only for a value under a sex key — never a number found elsewhere.
_SEX_CODES = {"1": "M", "3": "M", "2": "F", "4": "F"}


def weak_key(key: str) -> bool:
    return re.sub(r"[\s_.\-/]", "", key).lower() in _WEAK_KEYS


def apply_field(meta, field: str, value: str, source: str, *, order: str | None = None) -> None:
    """Normalise ``value`` for ``field`` and store it on ``meta`` if empty. ``order``: see
    :func:`norm_date`."""
    value = (value or "").strip().strip('"').strip()
    if not value:
        return
    if field in _DATE_LABELS and getattr(meta, field) is None:
        day = norm_date(value, min_year=1990, order=order) if field == "exam_date" else norm_date(value, order=order)
        if day is None:                 # 03/10/2026 (day and month cannot be told apart), 2026-13-45 …
            meta.raw.setdefault(UNREAD + _DATE_LABELS[field], value[:60])
    if field == "birth_date":
        meta.set(field, norm_date(value, order=order), source)
    elif field == "exam_date":
        meta.set(field, norm_date(value, min_year=1990, order=order), source)
        if not meta.exam_time and meta.exam_date:
            # "2024-03-05 10:22:01", and run together as in DICOM: 20240305102201(.123+0900)
            m = re.search(r"[ T](\d{1,2}:\d{2}(?::\d{2})?)", value) or \
                re.match(r"^\d{8}[T ]?(\d{6}|\d{4})(?!\d)", value)
            if m:
                meta.set("exam_time", norm_time(m.group(1)), source)
    elif field == "exam_time":
        meta.set(field, norm_time(value), source)
    elif field == "sex":
        meta.set(field, _SEX_CODES.get(value) or norm_sex(value), source)
    elif field == "laterality":
        meta.set(field, norm_eye(value), source)
    elif field == "modality":
        meta.set(field, norm_modality(value), source)
    elif field == "name":
        meta.set(field, clean_name(value), source)
    elif field == "patient_id":
        meta.set(field, re.sub(r"\s+", "", value), source)
    else:
        meta.set(field, value, source)


def parse_key_values(text: str, meta, source: str, *, strict: bool = False,
                     custom: dict[str, str] | None = None, order: str | None = None) -> int:
    """Pull recognised ``key: value`` / ``key=value`` pairs out of ``text``.

    Returns the number of fields filled. Split family/given names are joined.

    ``strict`` is for free text found *inside* a picture file (EXIF, comments, XMP), which is
    often not about a patient at all: a patient id or name has to look like one, and a common
    word used as the key ("id", "name" …) only counts when the text reads as a patient record —
    an unmistakable key (``PatientID``, ``환자번호`` …) or at least two different patient fields.
    """
    if not text:
        return 0
    before = sum(1 for v in meta.sources)
    parts: dict[str, str] = {}
    pairs = []
    for m in _KV.finditer(text):
        field = canonical_key(m.group("key"), custom)
        if not field:
            continue
        val = m.group("val").strip().strip('"').strip()
        if strict and ((field == "patient_id" and not valid_patient_id(val))
                       or (field in ("name", "_last", "_first") and not valid_person_name(val))):
            continue
        pairs.append((field, val, is_generic_key(m.group("key")), weak_key(m.group("key"))))
    pairs.sort(key=lambda p: p[3])                  # "Date:" after "촬영일:" (a stable sort)
    pairs = [p[:3] for p in pairs]
    if strict:
        patient = {f for f, v, _ in pairs if f in _PATIENT_FIELDS and v}
        record = any(f in _PATIENT_FIELDS and not generic for f, _, generic in pairs) or len(patient) >= 2
        if not record:
            pairs = [(f, v, g) for f, v, g in pairs if f not in _PATIENT_FIELDS]
    for field, val, _generic in pairs:
        if field.startswith("_"):
            parts[field] = val
        else:
            apply_field(meta, field, val, source, order=order)
    if parts and not meta.name:
        apply_field(meta, "name", " ".join(p for p in (parts.get("_last"), parts.get("_first")) if p), source,
                    order=order)
    return sum(1 for v in meta.sources) - before
