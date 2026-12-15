"""File -> database import.

For each candidate file:

1. wait until the capture software has finished writing it (size/mtime
   stable for ``stable_seconds`` and the file opens for reading),
2. skip it if it was already handled (seen-file index) or its SHA-256 is
   already in the library (the same photo exported twice),
3. extract patient / exam metadata (``extract``) and analyse the image
   (fundus circle, optic disc, eye from the disc side if nothing said),
4. copy / move it into the library ``images/<환자ID>/<검사일>/`` (or keep it in
   place), write a thumbnail and — for DICOM — a viewable PNG,
5. create / complete the patient and insert the image row.

Files without a patient id are kept as 미분류 (unassigned) for the user to
assign; nothing is guessed.

Sidecars (``IMG_1.json`` / ``.txt`` / ``.xml`` … beside ``IMG_1.jpg``):

* in a folder photos are *moved* out of (the 가져오기 폴더), a photo's sidecars leave with it —
  their text is kept in the photo's record. Left behind, they were read for the next photo of
  the same name (a camera counting from IMG_0001 again), which went to the wrong patient;
* there, a sidecar much older than its photo (``STALE_SIDECAR_SECONDS``) is not read: it is
  from an earlier delivery;
* a sidecar that comes *after* its photo (:meth:`Importer.apply_sidecar`) gives its patient to
  the photo imported from that name just before, if that one went to 미분류.

Photos picked by hand (사진 가져오기, drag & drop) are first *previewed*
(:meth:`Importer.preview`: the same extraction, no image analysis) so the user
sees which patient each one goes to and can name the patient of those that do
not say (:class:`~fundusview.models.PatientAssign`).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PIL import Image

from . import imaging, photos, placement
from .config import ACTION_MOVE, ACTION_REFERENCE, Settings, WatchFolder
from .db import Database
from .extract import extract_metadata, is_dicom
from .extract.embedded_meta import find_sidecars, images_of_sidecar, is_sidecar, read_sidecar, sidecar_meta
from .extract.normalize import UNREAD, configure
from .models import FIELD_LABELS, ExtractedMeta, PatientAssign
from .profiles import IGNORED_EXTS, IMAGE_EXTS, get_profile


@dataclass
class ImportResult:
    status: str            # imported / duplicate / assigned (an unassigned duplicate got its patient)
                           # / skipped / pending / error
    path: str
    message: str = ""
    image_id: int | None = None
    patient_ref: int | None = None


# Folder names read for a photo picked by hand (no watched root): …/12345_홍길동/2026-03-01/IMG_1.jpg
MANUAL_PARENT_LEVELS = 2


@dataclass
class PreviewItem:
    """What importing ``path`` would do — shown before the import (사진 가져오기 → 확인 창)."""
    path: str
    status: str                       # new / duplicate (already in the library) / error
    meta: ExtractedMeta = field(default_factory=ExtractedMeta)
    profile_name: str = ""
    message: str = ""
    image_id: int | None = None       # duplicate: the photo it already is
    patient_ref: int | None = None    # duplicate: that photo's patient (None = 미분류)
    folder: WatchFolder | None = None  # the folder settings it was read with (and is imported with)


def apply_assign(meta: ExtractedMeta, assign: PatientAssign | None) -> ExtractedMeta:
    """The patient the user named wins over what the file says (which is kept in ``raw``)."""
    if assign is None or not (assign.patient_id or "").strip():
        return meta
    other = meta.patient_id not in (None, "", assign.patient_id.strip())
    for name in ("patient_id", "name", "birth_date", "sex"):
        value = getattr(assign, name)
        value = value.strip() if isinstance(value, str) else value
        have = getattr(meta, name)
        if value and value != have:
            if have:
                meta.raw[f"파일의 {FIELD_LABELS[name]}"] = str(have)
            setattr(meta, name, value)
            meta.sources[name] = "user"
        elif other and not value and have:      # another patient: the file's name / birth date are not theirs
            meta.raw[f"파일의 {FIELD_LABELS[name]}"] = str(have)
            setattr(meta, name, None)
            meta.sources.pop(name, None)
    return meta


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


_WINDOWS_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?$", re.IGNORECASE)


def safe_component(s: str, fallback: str = "_") -> str:
    """``s`` as a file / folder name every file system takes: no separators or control
    characters, no name Windows reserves (a patient id ``CON`` or ``NUL``), at most 80
    characters — cut in the stem, so a long file name keeps its extension."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s or "").strip(" .")
    if len(s) > 80:
        stem, dot, ext = s.rpartition(".")
        s = stem[:80 - len(ext) - 1].rstrip(" .") + "." + ext if dot and 0 < len(ext) <= 8 and stem else s[:80]
        s = s.strip(" .")
    if _WINDOWS_RESERVED.match(s):
        s = "_" + s
    return s or fallback


def describe_error(exc: BaseException) -> str:
    """An import failure in the user's words, the technical message after it."""
    kind, text = type(exc).__name__, str(exc)
    if kind in ("DecompressionBombError", "DecompressionBombWarning"):
        said = "사진이 너무 큽니다 (4억 화소 초과)"
    elif kind == "UnidentifiedImageError":
        said = "사진 파일이 아니거나 손상된 파일입니다"
    elif "truncated" in text.lower() or "Truncated" in text:
        said = "끝까지 저장되지 않은 사진입니다 (파일 손상)"
    elif "pixel data" in text.lower() or "Pixel Data" in text or kind == "InvalidDicomError":
        said = "DICOM 영상을 읽을 수 없습니다"
    elif isinstance(exc, PermissionError):
        said = "파일을 열 권한이 없거나 다른 프로그램이 쓰고 있습니다"
    elif isinstance(exc, OSError) and getattr(exc, "errno", None) == 28:
        said = "디스크에 남은 공간이 없습니다"
    elif isinstance(exc, MemoryError):
        said = "메모리가 부족합니다"
    else:
        return f"{kind}: {text}"
    return f"{said} — {kind}: {text}"


def is_candidate(path: Path) -> bool:
    name = path.name
    if name.startswith((".", "~$")) or name.lower() in ("thumbs.db", "desktop.ini"):
        return False
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return True
    if ext in IGNORED_EXTS:
        return False
    # DICOM from PACS / VK-2 exports often has no extension.
    return ext == "" and is_dicom(path)


OLD_FILE_SECONDS = 30.0     # last written this long ago: not a file still being copied in

# In a folder photos are moved out of: a sidecar this much older than its photo is left from an earlier
# delivery of a photo of the same name, and is not read.
STALE_SIDECAR_SECONDS = 3600.0
# A sidecar that comes after its photo is given to the photo imported from that name at most this long
# before it came (and only if that one went to 미분류): an older one is another delivery.
LATE_SIDECAR_SECONDS = 300.0
# Sources of a value that only stands in for what a file did not say: a late sidecar may replace them.
GUESSED_SOURCES = ("file-time", "disc-estimate", "fovea-estimate")
SIDECAR_KEEP_CHARS = 65_536     # a sidecar taken out of the 가져오기 폴더: this much of it is kept in the record


def wait_until_stable(path: Path, seconds: float, timeout: float = 180.0) -> bool:
    """True once the file stopped changing and can be opened.

    A file that stays empty is given up soon (False: tried again when it changes) — a failed
    copy leaves such files behind, and waiting the whole ``timeout`` for each of them would hold
    up every photo queued after it."""
    deadline = time.monotonic() + timeout
    empty_deadline = time.monotonic() + min(max(2 * seconds, 0.3), 3.0)
    last = None
    stable_since = time.monotonic()
    while time.monotonic() < deadline:
        try:
            st = path.stat()
            sig = (st.st_size, st.st_mtime_ns)
        except OSError:
            return False
        now = time.monotonic()
        step = min(0.25, max(seconds / 4, 0.05))
        if last is None and st.st_size > 0 and time.time() - st.st_mtime >= max(seconds, OLD_FILE_SECONDS):
            # a file nobody has written to for a while (a folder of older photos, the first look at a
            # camera's folder): looked at once more after a moment instead of waiting ``seconds`` —
            # thousands of photos took 1.65 s each
            # (the moment is the sleep itself, and the next look finds it stable whatever the clock's
            # step — Windows counts in 16 ms: measured there the moment came out short, and a whole
            # step of 0.25 s more was slept for every photo)
            last, stable_since = sig, now - seconds
            step = min(seconds, 0.1)
        elif sig != last:
            last, stable_since = sig, now
        elif st.st_size == 0:
            if now >= empty_deadline:
                return False
        elif now - stable_since >= seconds:
            try:
                with open(path, "rb") as f:  # still locked by the writer on Windows?
                    f.read(1)
                return True
            except OSError:
                stable_since = now
        time.sleep(step)
    return False


_IMPORT_LOCK = threading.RLock()


def configure_reading(settings: Settings) -> list[str]:
    """Dates and keys read as 설정 → 파일명 · 정보 파일 says (날짜 순서 · 정보 파일 키 이름), from now on — every
    import does this first, so a change there counts from the next photo. Returns the key lines that
    could not be read."""
    return configure(settings.date_order, settings.custom_sidecar_keys)


class Importer:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    @property
    def library(self) -> Path:
        return self.settings.library

    def _in_library(self, path: Path) -> bool:
        try:
            path.resolve().relative_to(self.library.resolve())
            return True
        except (ValueError, OSError):
            return False

    def _sidecars(self, path: Path, folder: WatchFolder | None) -> tuple[list[Path], list[Path]]:
        """``(read, stale)``: the sidecars of ``path`` to read and — in a folder photos are moved out
        of — those much older than the photo, left from an earlier photo of the same name (not read)."""
        found = find_sidecars(path)
        if not found or folder is None or folder.action != ACTION_MOVE:
            return found, []
        try:
            taken = path.stat().st_mtime
        except OSError:
            return found, []
        read, stale = [], []
        for side in found:
            try:
                old = taken - side.stat().st_mtime > STALE_SIDECAR_SECONDS
            except OSError:
                continue
            (stale if old else read).append(side)
        return read, stale

    def _extract(self, path: Path, folder: WatchFolder | None, assign: PatientAssign | None = None,
                 sidecars: list[Path] | None = None):
        """``(meta, profile)`` of a file: a watched folder gives its profile and root, a photo
        picked by hand is read with its nearest folder names. ``sidecars``: those to read (default:
        as :meth:`_sidecars` says)."""
        if sidecars is None:
            sidecars = self._sidecars(path, folder)[0]
        meta, profile = extract_metadata(
            path, folder.profile if folder else "auto", watch_root=Path(folder.path) if folder else None,
            custom_patterns=self.settings.custom_filename_patterns,
            parent_levels=None if folder else MANUAL_PARENT_LEVELS, sidecars=sidecars)
        return apply_assign(meta, assign), profile

    @staticmethod
    def _keep_sidecars(info: dict, files: list[Path]) -> None:
        """The text of sidecars taken out of the 가져오기 폴더, kept in the photo's record (``meta_json``)."""
        kept = info.setdefault("sidecars", {})
        for side in files:
            try:
                kept[side.name] = read_sidecar(side)[:SIDECAR_KEEP_CHARS]
            except OSError:
                pass
        if not kept:
            info.pop("sidecars")

    def _take_out(self, path: Path, files: list[Path], spath: str) -> None:
        """Remove sidecars of ``path`` from a folder photos are moved out of — not one another photo
        there still has to be read with (``IMG_1.jpg`` and ``IMG_1.png`` share ``IMG_1.json``)."""
        for side in files:
            others = False
            for cand in images_of_sidecar(side):
                try:
                    if cand.exists() and not (path.exists() and os.path.samefile(cand, path)):
                        others = True
                        break
                except OSError:
                    continue
            if others:
                continue
            try:
                side.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                self.db.log("warn", f"가져온 사진의 정보 파일 {side.name}을(를) 지우지 못함 — {exc}", spath)

    def _date_warning(self, meta: ExtractedMeta, spath: str) -> None:
        """An exam date that was written but could not be read (``03/10/2026``): the file's time was
        used in its place — said in the log, so it is checked."""
        unread = meta.raw.get(UNREAD + FIELD_LABELS["exam_date"])
        if unread and meta.sources.get("exam_date") == "file-time":
            self.db.log("warn", f"검사일 '{unread}'을(를) 읽지 못해 파일 시각({meta.exam_date})으로 넣음 — 확인 필요"
                                " (일/월 순서를 알 수 없는 날짜는 짐작하지 않습니다)", spath)

    def preview(self, path: Path | str, folder: WatchFolder | None = None) -> PreviewItem:
        """What :meth:`import_file` would read from ``path`` — nothing is stored."""
        configure_reading(self.settings)
        path = Path(path)
        spath = str(path)
        try:
            if not path.is_file() or not is_candidate(path) or self._in_library(path):
                return PreviewItem(spath, "error", message="지원하지 않는 파일")
            st = path.stat()
            if st.st_size == 0:
                return PreviewItem(spath, "error", message="빈 파일")
            image_id = self.db.seen_image(spath, st.st_size, st.st_mtime)
            dup = self.db.get_image(image_id) if image_id is not None else None
            if dup is None:
                dup = self.db.image_by_sha(sha256_of(path))
            if dup is None and not is_dicom(path):
                with Image.open(path) as img:        # the header only: is it a picture at all?
                    img.size
            meta, profile = self._extract(path, folder)
            if dup is not None:
                return PreviewItem(spath, "duplicate", meta, profile.name, "이미 가져온 사진",
                                   dup["id"], dup["patient_ref"], folder)
            return PreviewItem(spath, "new", meta, profile.name, folder=folder)
        except Exception as exc:
            return PreviewItem(spath, "error", message=describe_error(exc)[:200])

    def import_file(self, path: Path | str, folder: WatchFolder | None = None, *,
                    force: bool = False, wait: bool = True,
                    assign: PatientAssign | None = None) -> ImportResult:
        configure_reading(self.settings)
        path = Path(path)
        spath = str(path)
        if not path.is_file() or not is_candidate(path) or self._in_library(path):
            return ImportResult("skipped", spath, "지원하지 않는 파일")
        def done(st) -> ImportResult | None:
            seen = self.db.seen(spath)
            if (not force and seen is not None and seen["size"] == st.st_size
                    and abs((seen["mtime"] or 0) - st.st_mtime) < 1e-3 and seen["status"] != "error"):
                return ImportResult("skipped", spath, "이미 처리됨", seen["image_id"])
            return None

        if wait and not force:
            # a photo taken in already, noticed again (a folder watcher tells of one file several times):
            # answered before the wait — it held the one import worker ``stable_seconds`` for nothing
            try:
                res = done(path.stat())
            except OSError:
                res = None
            if res is not None:
                return res
        if wait and not wait_until_stable(path, self.settings.stable_seconds):
            return ImportResult("pending", spath, "파일 쓰기가 끝나지 않음 (다음 검사에서 재시도)")
        st = path.stat()
        res = done(st)
        if res is not None:
            return res
        try:
            # one photo at a time, whoever asks (the watcher's worker, a photo sent by another
            # computer, a second service): two imports of the same photo both found it "new", and the
            # one that lost at the database took the files of the one that won away with its own
            with _IMPORT_LOCK:
                return self._import(path, folder, st, assign)
        except Exception as exc:  # keep the watcher alive on any bad file
            msg = describe_error(exc)
            self.db.mark_seen(spath, st.st_size, st.st_mtime, "error", None, msg[:500])
            self.db.log("error", f"가져오기 실패 — {msg}", spath)
            return ImportResult("error", spath, msg)

    def _import(self, path: Path, folder: WatchFolder | None, st: os.stat_result,
                assign: PatientAssign | None = None) -> ImportResult:
        spath = str(path)
        digest = sha256_of(path)
        dup = self.db.image_by_sha(digest)
        sidecars, stale = self._sidecars(path, folder)
        if dup is not None:
            return self._duplicate(path, folder, st, dup, assign, sidecars, stale)

        meta, profile = self._extract(path, folder, assign, sidecars)
        if stale:
            meta.raw["쓰지 않은 오래된 정보 파일"] = ", ".join(s.name for s in stale)

        # The photo as the analysis needs it: a large JPEG is decoded reduced (its full size is
        # ``w`` × ``h``); what is found is scaled back to the photo's own pixels below.
        needs_display = is_dicom(path) or path.suffix.lower() in (".tif", ".tiff", "")
        if needs_display:
            rgb = imaging.load_rgb(path)
            h, w = rgb.shape[:2]
        else:
            rgb, w, h = imaging.load_for_import(path)
        fx, fy = w / rgb.shape[1], h / rgb.shape[0]
        circle = imaging.detect_circle(rgb)
        if meta.modality not in ("montage", "anterior") and (
                profile.key == "optos" or (profile.key == "generic"
                                           and meta.sources.get("fov_deg") in photos.UNKNOWN_FIELD_SOURCES)):
            # 0.13.83: an Optos photo — its data name the device, or a photo of no named camera has an Optos's
            # colours (red + green, no blue): its 200° field across the frame, not 일반 안저카메라's 45° circle
            wide = imaging.optos_field(rgb, known=profile.key == "optos" or imaging.optos_size((w, h)))
            if wide is not None:
                circle = wide
                if profile.key != "optos":
                    profile = get_profile("optos")
                    meta.fov_deg, meta.fov_type, meta.projection = profile.fov_deg, profile.fov_type, None
                    meta.raw["장비 판단"] = photos.OPTOS_BY_COLOUR
        disc = fovea = None             # together they say where the photo lies on the eye (3D)
        guessed = not meta.laterality and meta.modality not in ("montage", "anterior")
        if meta.modality not in ("montage", "anterior"):
            cam = placement.Camera(*circle, meta.fov_deg or profile.fov_deg, meta.fov_type or profile.fov_type,
                                   meta.projection or profile.projection, profile.viewpoint,
                                   get_profile(profile.key).radial_c)   # (the measured lens curve)
            # the disc and the macula are found together (a bright lesion is not taken for the disc). An
            # eye the file does not name: the macula is looked for on both sides of the disc, and the
            # side it is on (temporal of the disc) tells the eye better than where the disc lies
            disc, found = imaging.detect_landmarks(rgb, cam, None if guessed else meta.laterality,
                                                   search=profile.disc_search, reach=profile.disc_reach)
            if guessed:
                meta.set("laterality", imaging.laterality_from_disc(disc, circle), "disc-estimate")
            if found is not None:
                fovea = found[:3]
                if guessed and found[3] != meta.laterality:
                    meta.laterality = found[3]
                    meta.sources["laterality"] = "fovea-estimate"
        if (fx, fy) != (1.0, 1.0):      # back to the photo's own pixels
            circle = (circle[0] * fx, circle[1] * fy, circle[2] * (fx + fy) / 2)
            disc = (disc[0] * fx, disc[1] * fy, *disc[2:]) if disc is not None else None
            fovea = (fovea[0] * fx, fovea[1] * fy, *fovea[2:]) if fovea is not None else None

        # -- store the file -------------------------------------------------
        pid_dir = safe_component(meta.patient_id or "", "_미분류")
        date_dir = meta.exam_date or "날짜없음"
        dest_dir = self.library / "images" / pid_dir / date_dir
        action = folder.action if folder else "copy"
        made: list[Path] = []           # files written here: removed again if the import fails
        try:
            if action == ACTION_REFERENCE:
                stored = path
            else:
                dest_dir.mkdir(parents=True, exist_ok=True)
                stored = dest_dir / safe_component(path.name, "image")
                if stored.exists():
                    stored = dest_dir / f"{stored.stem}_{digest[:8]}{stored.suffix}"
                made.append(stored)
                shutil.copy2(spath, stored)     # a moved file leaves its folder only once it is registered
            display = None
            if needs_display:
                display = self.library / "display" / f"{digest[:24]}.png"
                display.parent.mkdir(parents=True, exist_ok=True)
                made.append(display)
                Image.fromarray(rgb).save(display, compress_level=1)
            thumb = self.library / "thumbs" / f"{digest[:24]}.jpg"
            thumb.parent.mkdir(parents=True, exist_ok=True)
            made.append(thumb)
            imaging.thumbnail(rgb).save(thumb, quality=88)

            # -- database (one commit) ---------------------------------------------
            with self.db.batch():
                patient_ref = self._patient_of(meta, spath)
                meta_dict = meta.as_dict()
                meta_dict["profile_name"] = profile.name
                meta_dict["source_file"] = spath
                meta_dict["landmarks"] = imaging.LANDMARKS_VERSION
                meta_dict["optos"] = imaging.OPTOS_CHECK      # (looked at as an Optos may be: photos.optos_unchecked)
                if action == ACTION_MOVE:       # its sidecars leave the folder with it (below): kept here
                    self._keep_sidecars(meta_dict, sidecars + stale)
                image_id = self._insert(meta, profile, meta_dict, patient_ref, stored, display, thumb, spath,
                                        digest, w, h, circle, disc, fovea)
                # A moved file no longer exists at its source path; index the source
                # path anyway so a rescan of a "reference" folder does not re-import.
                self.db.mark_seen(spath, st.st_size, st.st_mtime, "imported", image_id)
                who = f"{meta.patient_id} {meta.name or ''}".strip() if meta.patient_id else "미분류"
                self.db.log("info", f"가져옴 — {who} · {meta.exam_date or '-'} · {meta.laterality or '-'} "
                                    f"· {profile.name}", spath)
                if stale:
                    self.db.log("warn", "같은 이름의 오래된 정보 파일 " + ", ".join(s.name for s in stale)
                                + "은(는) 예전 사진의 것으로 보고 읽지 않음 — 확인 필요", spath)
                self._date_warning(meta, spath)
        except BaseException:
            for f in made:                      # nothing half-imported stays in the library
                try:
                    f.unlink()
                except OSError:
                    pass
            raise
        if action == ACTION_MOVE:
            try:
                os.remove(spath)
            except OSError as exc:              # still open in the capture software: it stays, already imported
                self.db.log("warn", f"가져온 뒤 원본을 지우지 못함 — {exc}", spath)
            self._take_out(path, sidecars + stale, spath)
        return ImportResult("imported", spath, who, image_id, patient_ref)

    def _patient_of(self, meta: ExtractedMeta, spath: str) -> int | None:
        """The patient row of ``meta`` (made or completed), ``None`` = 미분류."""
        if not meta.patient_id:
            return None
        if meta.name:
            existing = self.db.find_patient(meta.patient_id)
            if existing is not None and existing["name"] and \
                    existing["name"].replace(" ", "").lower() != meta.name.replace(" ", "").lower():
                # Same id, different name: two devices numbering patients
                # differently, or a typo at capture — make it visible.
                meta.raw["이름 불일치"] = f"파일: {meta.name} / 등록: {existing['name']}"
                self.db.log("warn", f"환자 ID {meta.patient_id}: 파일의 이름 '{meta.name}' ≠ 등록된 이름 "
                                    f"'{existing['name']}' — 확인 필요", spath)
        return self.db.upsert_patient(meta)

    def _duplicate(self, path: Path, folder: WatchFolder | None, st: os.stat_result, dup,
                   assign: PatientAssign | None, sidecars: list[Path] | None = None,
                   stale: list[Path] | None = None) -> ImportResult:
        """The same photo again. One that lies in 미분류 gets the patient this copy names (the
        user picked it once more and said whose it is, or it came again with its data).

        In a folder photos are moved out of, the copy and its sidecars leave it too — the photo is in
        the library already (left there, a sidecar was read for the next photo of the same name)."""
        spath = str(path)
        sidecars, stale = (list(sidecars or []), list(stale or [])) if sidecars is not None \
            else self._sidecars(path, folder)
        result = None
        if dup["patient_ref"] is None:
            try:
                meta, _profile = self._extract(path, folder, assign, sidecars)
            except Exception:
                meta = apply_assign(ExtractedMeta(), assign)
            if meta.patient_id:
                with self.db.batch():
                    ref = self._patient_of(meta, spath)
                    changes: dict = {"patient_ref": ref}
                    if folder is not None and folder.action == ACTION_MOVE and (sidecars or stale):
                        info = self._meta_of(dup)
                        self._keep_sidecars(info, sidecars + stale)
                        changes["meta_json"] = info
                    self.db.update_image(dup["id"], **changes)
                    self.db.mark_seen(spath, st.st_size, st.st_mtime, "duplicate", dup["id"])
                    who = f"{meta.patient_id} {meta.name or ''}".strip()
                    self.db.log("info", f"미분류였던 영상 #{dup['id']} → 환자 {who}", spath)
                result = ImportResult("assigned", spath, who, dup["id"], ref)
        if result is None:
            with self.db.batch():
                self.db.mark_seen(spath, st.st_size, st.st_mtime, "duplicate", dup["id"])
                self.db.log("info", f"중복 파일 — 이미 등록된 영상 #{dup['id']}", spath)
            result = ImportResult("duplicate", spath, "중복", dup["id"], dup["patient_ref"])
        if folder is not None and folder.action == ACTION_MOVE and os.path.isfile(dup["file_path"] or ""):
            try:
                os.remove(spath)
            except OSError as exc:
                self.db.log("warn", f"이미 가져온 사진을 가져오기 폴더에서 지우지 못함 — {exc}", spath)
            self._take_out(path, sidecars + stale, spath)
        return result

    def apply_sidecar(self, side: Path | str, folder: WatchFolder | None = None,
                      noticed: float | None = None) -> ImportResult | None:
        """A sidecar that came after its photo (noticed at ``noticed``).

        The photo imported from that name at most ``LATE_SIDECAR_SECONDS`` before gets the patient
        the sidecar names if it went to 미분류, and the values that only stood in for what the file did
        not say (검사일 from the file's time, the eye from the photo) are taken from the sidecar. A
        photo that has its patient keeps it — another one in the sidecar is a warning, not a move.

        ``None``: not a late sidecar — its photo is still to be imported (and reads it then), it was
        imported after the sidecar came, or longer ago (another delivery of that name)."""
        configure_reading(self.settings)
        side = Path(side)
        noticed = time.time() if noticed is None else noticed
        if not is_sidecar(side) or not side.is_file():
            return None
        with _IMPORT_LOCK:
            return self._apply_sidecar(side, folder, noticed)

    def _apply_sidecar(self, side: Path, folder: WatchFolder | None, noticed: float) -> ImportResult | None:
        names = {os.path.normcase(p.name): p for p in images_of_sidecar(side)}
        try:
            here = [side.parent / n for n in os.listdir(side.parent) if os.path.normcase(n) in names]
        except OSError:
            return None
        for photo in here:                       # still to be imported (or changed since): it reads the sidecar
            try:
                st = photo.stat()
            except OSError:
                continue
            if photo.is_file() and self.db.seen_image(str(photo), st.st_size, st.st_mtime) is None:
                return None
        want = {os.path.normcase(os.path.normpath(str(p))) for p in names.values()}
        rows = [r for r in self.db.images_from([os.path.normpath(str(p)) for p in names.values()])
                if os.path.normcase(os.path.normpath(r["original_path"] or "")) in want]
        if not rows:
            return None
        row = rows[0]
        try:
            imported = datetime.fromisoformat(row["imported_at"]).timestamp()
        except (TypeError, ValueError):
            return None
        if not noticed - LATE_SIDECAR_SECONDS <= imported <= noticed + 1.0:
            return None
        try:
            meta = sidecar_meta(Path(row["original_path"]), [side])
        except Exception:
            return None
        sspath, info = str(side), self._meta_of(row)
        sources = info.setdefault("sources", {})
        moving = folder is not None and folder.action == ACTION_MOVE
        changes: dict = {}
        for name in ("exam_date", "exam_time", "laterality", "modality"):
            value = getattr(meta, name)
            if value and value != row[name] and (not row[name] or sources.get(name) in GUESSED_SOURCES):
                changes[name] = value
                info[name] = value
                sources[name] = meta.sources.get(name, "sidecar")
        if "exam_date" in changes and "exam_time" not in changes and sources.get("exam_time") == "file-time":
            changes["exam_time"] = info["exam_time"] = None      # (the file's time of another day)
            sources.pop("exam_time", None)

        ref = row["patient_ref"]
        have = self.db.get_patient(ref) if ref is not None else None
        other = bool(meta.patient_id and have is not None and have["patient_id"] != meta.patient_id)
        if other:                                # a photo is never moved to another patient by a file
            changes = {}
            self.db.log("warn", f"늦게 온 정보 파일 {side.name}: 사진 #{row['id']}은(는) 이미 환자 "
                                f"{have['patient_id']}(으)로 들어가 있어 바꾸지 않음 (정보 파일: {meta.patient_id}) "
                                "— 확인 필요", sspath)
        assign = not other and ref is None and bool(meta.patient_id)
        applied = bool(changes) or assign
        if applied or moving:
            try:
                info.setdefault("raw", {})[side.name] = read_sidecar(side)[:300]
            except OSError:
                pass
            if moving:                           # its photo has left the folder: so does it, kept in the record
                self._keep_sidecars(info, [side])
            if applied:
                info["late_sidecar"] = side.name
            with self.db.batch():
                if assign:
                    ref = changes["patient_ref"] = self._patient_of(meta, sspath)
                    for name in ("patient_id", "name", "birth_date", "sex"):
                        if getattr(meta, name):
                            info[name] = getattr(meta, name)
                            sources[name] = meta.sources.get(name, "sidecar")
                self.db.update_image(row["id"], meta_json=info, **changes)
                p = self.db.get_patient(ref) if ref is not None else None
                who = f"{p['patient_id']} {p['name'] or ''}".strip() if p is not None else "미분류"
                if applied:
                    done = ", ".join(FIELD_LABELS.get(k, k) for k in changes if k != "patient_ref")
                    self.db.log("info", f"늦게 온 정보 파일 {side.name} → 영상 #{row['id']}: "
                                        + (f"미분류 → 환자 {who}" if assign else f"환자 {who}")
                                        + (f" · {done}" if done else ""), sspath)
        if moving:
            self._take_out(Path(row["original_path"]), [side], sspath)
        if not applied:
            return ImportResult("skipped", sspath, "늦게 온 정보 파일", row["id"], ref)
        return ImportResult("assigned", sspath, who, row["id"], ref)

    @staticmethod
    def _meta_of(row) -> dict:
        try:
            info = json.loads(row["meta_json"] or "{}")
        except (ValueError, TypeError):
            info = {}
        return info if isinstance(info, dict) else {}

    def _insert(self, meta, profile, meta_dict, patient_ref, stored, display, thumb, spath, digest, w, h,
                circle, disc, fovea) -> int:
        return self.db.insert_image(
            patient_ref=patient_ref, exam_date=meta.exam_date, exam_time=meta.exam_time,
            laterality=meta.laterality, modality=meta.modality, device=meta.device,
            profile=profile.key, fov_deg=meta.fov_deg, fov_type=meta.fov_type,
            projection=meta.projection or profile.projection, file_path=str(stored),
            display_path=str(display) if display else None, thumb_path=str(thumb),
            original_path=spath, sha256=digest, width=w, height=h,
            circle_cx=circle[0], circle_cy=circle[1], circle_r=circle[2],
            disc_x=disc[0] if disc else None, disc_y=disc[1] if disc else None,
            fovea_x=fovea[0] if fovea else None, fovea_y=fovea[1] if fovea else None,
            meta_json=meta_dict,
        )

    def _newest_exam(self, image_ids, fallback: tuple) -> tuple:
        """``(exam_date, exam_time)`` of the newest of the photos ``image_ids`` — the list's own order
        (date, then time; a missing one counts as the oldest) — or ``fallback`` when none is found."""
        best = None
        for i in image_ids:
            try:
                r = self.db.get_image(int(i))
            except (TypeError, ValueError):
                r = None
            if r is None:
                continue
            key = (r["exam_date"] or "", r["exam_time"] or "")
            if best is None or key > best[0]:
                best = (key, (r["exam_date"], r["exam_time"]))
        return best[1] if best is not None else fallback

    def add_derived(self, row, rgb, note: str = "편집 영상", *, suffix: str = "편집", derived_from=None,
                    **fields) -> int:
        """Store an edited copy (VK-2 "Save Edited Image") next to ``row`` in the
        same patient record; the original photo is untouched. ``fields`` override
        the image row's values (e.g. ``modality`` of a composed sheet)."""
        import io
        import json

        # Encode and analyse before creating any files, so failures leave no partial record.
        buf = io.BytesIO()
        Image.fromarray(rgb).save(buf, "PNG", compress_level=3)
        data = buf.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        thumb_buf = io.BytesIO()
        imaging.thumbnail(rgb).save(thumb_buf, "JPEG", quality=88)
        circle = imaging.detect_circle(rgb)
        meta = json.loads(row["meta_json"] or "{}")
        meta["derived_from"] = row["id"] if derived_from is None else derived_from
        h, w = rgb.shape[:2]
        # 0.13.57: a picture made of several photos (몽타주 · 디스크 2장 · 녹내장 분석 …) takes the exam date and
        # time of the NEWEST of them, not of the reference photo — the list is in exam order (newest first,
        # the newest id first among equals), so it comes up at the head of those photos instead of between
        # them. (An edited copy of one photo stays beside its original, as before.)
        exam_date, exam_time = row["exam_date"], row["exam_time"]
        if isinstance(derived_from, (list, tuple)) and len(derived_from) > 1:
            exam_date, exam_time = self._newest_exam(derived_from, (exam_date, exam_time))
            # 재료 중 최신 시각만으로는 부족하다: 재료 이후에 찍은 사진이 있으면 합성본(스테레오·
            # 디스크 2장 등)이 목록 '중간'에 끼어 보인다. 같은 검사일 전체의 가장 늦은 시각을 받으면
            # 정렬(exam_time DESC, id DESC)에서 그 날짜 그룹의 맨 앞(최신)에 온다. 검사일 자체는
            # 재료의 날짜를 유지 — 옛날 사진으로 만든 합성본이 오늘 날짜 그룹으로 튀지 않도록.
            latest = self.db.latest_exam_time(row["patient_ref"], exam_date)
            if latest and (exam_time or "") < latest:
                exam_time = latest
        values = dict(
            patient_ref=row["patient_ref"], exam_date=exam_date, exam_time=exam_time,
            laterality=row["laterality"], modality=row["modality"], device=row["device"], profile=row["profile"],
            fov_deg=row["fov_deg"], fov_type=row["fov_type"], projection=row["projection"],
            width=w, height=h, circle_cx=circle[0], circle_cy=circle[1], circle_r=circle[2],
            meta_json=meta, note=note,
        )
        values.update(fields)
        if "circle_r" not in fields and values.get("profile") == "optos":
            values.update(zip(("circle_cx", "circle_cy", "circle_r"), photos.circle_of(values, rgb)))
        # Existing sha256 values and their unique index stay intact. New derived records use
        # a unique record identity there and retain the actual file hash in content_sha256. Physical
        # equality alone must never return a record belonging to another patient/eye/exam.
        storage_fields = {"file_path", "display_path", "thumb_path", "original_path", "sha256", "content_sha256"}
        identity_values = {k: v for k, v in values.items() if k not in storage_fields}
        identity = hashlib.sha256(("derived-v1:" + digest + ":" + uuid.uuid4().hex).encode("ascii")).hexdigest()

        def existing_record():
            # Compare the current values too: a previous derived record may have been moved
            # to another patient or had its eye/exam corrected since it was first saved.
            for candidate in self.db.derived_with_content(digest):
                current = dict(candidate)
                try:
                    current["meta_json"] = json.loads(current["meta_json"] or "{}")
                except (ValueError, TypeError):
                    continue
                if all(current.get(key) == value for key, value in identity_values.items()):
                    return candidate
            return None

        patient = self.db.get_patient(values["patient_ref"]) if values["patient_ref"] else None
        pid_dir = safe_component(patient["patient_id"] if patient else "", "_미분류")
        dest_dir = self.library / "images" / pid_dir / (values["exam_date"] or "날짜없음")
        stem = Path(row["original_path"] or row["file_path"]).stem
        made: list[Path] = []
        kept = False
        try:
            dup = existing_record()
            if dup is not None:
                return dup["id"]
            stored = _write_new_file(dest_dir, safe_component(f"{stem}_{suffix}")[:48], ".png", data)
            made.append(stored)
            thumb = _write_new_file(self.library / "thumbs", identity[:24], ".jpg", thumb_buf.getvalue())
            made.append(thumb)
            values.update(file_path=str(stored), display_path=None, thumb_path=str(thumb),
                          original_path=str(stored), sha256=identity, content_sha256=digest)
            # Recheck under the write lock after I/O: another sharing thread may have saved
            # the same scoped record while these files were being prepared.
            with self.db.batch():
                dup = existing_record()
                if dup is not None:
                    return dup["id"]
                image_id = self.db.insert_image(**values)
                self.db.log("info", f"편집 영상 저장 — 원본 #{row['id']} → #{image_id}", str(stored))
            kept = True
            return image_id
        finally:
            if not kept:
                for path in made:
                    try:
                        path.unlink()
                    except OSError:
                        pass


def _write_new_file(directory: Path, prefix: str, suffix: str, data: bytes) -> Path:
    """Publish a complete file under an exclusively reserved name; clean up on failure."""
    directory.mkdir(parents=True, exist_ok=True)
    final_fd, final_name = tempfile.mkstemp(prefix=prefix + "_", suffix=suffix, dir=directory)
    os.close(final_fd)
    final = Path(final_name)
    pending: Path | None = None
    try:
        fd, name = tempfile.mkstemp(prefix="." + final.name + ".", suffix=".part", dir=directory)
        pending = Path(name)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, final)  # only our own exclusive reservation is replaced
        return final
    except BaseException:
        for path in (pending, final):
            if path is not None:
                try:
                    path.unlink()
                except OSError:
                    pass
        raise
