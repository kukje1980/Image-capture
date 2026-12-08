"""내보내기 (0.13.41): a photo of the library written out as a picture file — JPG · PNG · BMP · GIF · TIFF —
under a name made from the patient and the exam (설정 → 일반 → 내보내기: the format, the name and the
folder; without a folder the program asks where each time).

The name is a pattern of plain text and these words in braces::

    {id} 환자 ID   {name} 이름   {date} 촬영일 (YYYYMMDD)   {time} 촬영 시각 (HHMMSS)
    {eye} OD · OS   {kind} 종류 (color · redfree …)   {n} 사진 번호

A word without a value is left out together with the separator before it; a name already taken in the
folder gets _2, _3 … (nothing is written over).
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from PIL import Image

FORMATS = {                      # key: (shown in 설정, Pillow's name, file ending)
    "jpg": ("JPG", "JPEG", ".jpg"),
    "png": ("PNG", "PNG", ".png"),
    "bmp": ("BMP", "BMP", ".bmp"),
    "gif": ("GIF (256색)", "GIF", ".gif"),
    "tif": ("TIFF", "TIFF", ".tif"),
}
DEFAULT_FORMAT = "jpg"
DEFAULT_NAME = "{id}_{date}_{eye}"
WORDS = ("id", "name", "date", "time", "eye", "kind", "n")
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WORD = re.compile(r"([ _\-.]*)\{(\w+)\}")


def fmt_key(key: str | None) -> str:
    return key if key in FORMATS else DEFAULT_FORMAT


def ending(key: str | None) -> str:
    return FORMATS[fmt_key(key)][2]


def values(row, patient=None) -> dict[str, str]:
    """The words of the name for a photo (a row of ``images``) and its patient (None: 미분류)."""
    def get(r, k):
        try:
            return r[k] if r is not None else None
        except (KeyError, IndexError):
            return None
    return {
        "id": str(get(patient, "patient_id") or ""),
        "name": str(get(patient, "name") or ""),
        "date": re.sub(r"\D", "", str(get(row, "exam_date") or "")),
        "time": re.sub(r"\D", "", str(get(row, "exam_time") or ""))[:6],
        "eye": str(get(row, "laterality") or ""),
        "kind": str(get(row, "modality") or ""),
        "n": str(get(row, "id") or ""),
    }


def file_stem(pattern: str | None, vals: dict[str, str]) -> str:
    """The file name without its ending. An empty or unknown word goes with the separator before it."""
    pattern = (pattern or "").strip() or DEFAULT_NAME

    def put(m):
        v = _BAD.sub("", vals.get(m.group(2), "")).strip()
        return m.group(1) + v if v else ""
    stem = _BAD.sub("", _WORD.sub(put, pattern)).strip(" ._-")
    return stem or f"photo_{vals.get('n') or '1'}"


def free_path(folder: str | Path, stem: str, end: str) -> Path:
    """``folder/stem.end``, or with _2, _3 … when that name is taken."""
    folder = Path(folder)
    path, k = folder / f"{stem}{end}", 1
    while path.exists():
        k += 1
        path = folder / f"{stem}_{k}{end}"
    return path


def save(rgb: np.ndarray, path: str | Path, key: str | None = None) -> Path:
    """Write ``rgb`` (H × W × 3, uint8) to ``path`` in the format ``key`` (default: by the file's ending)."""
    path = Path(path)
    if key is None:
        key = next((k for k, f in FORMATS.items() if path.suffix.lower() in (f[2], ".jpeg", ".tiff")
                    and (path.suffix.lower() == f[2] or k in ("jpg", "tif"))), DEFAULT_FORMAT)
        if path.suffix.lower() == ".jpeg":
            key = "jpg"
        elif path.suffix.lower() == ".tiff":
            key = "tif"
    key = fmt_key(key)
    img = Image.fromarray(np.ascontiguousarray(rgb[..., :3]).astype(np.uint8), "RGB")
    path.parent.mkdir(parents=True, exist_ok=True)
    if key == "jpg":
        img.save(path, "JPEG", quality=95, subsampling=0)
    elif key == "gif":
        img.convert("P", palette=Image.Palette.ADAPTIVE, colors=256).save(path, "GIF")
    else:
        img.save(path, FORMATS[key][1])
    return path
