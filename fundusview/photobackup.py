"""사진 파일 백업: a copy of the library folder — the photo files, and with them the database's own backups
(``backups/``) — on another disk (an external drive, a NAS).

The database backups of dbadmin.py stay in the library: a broken disk takes them with the photos. This copies
what is new or changed since the last time (a file of the same size and time is left alone), so after the
first copy a week's photos take minutes. Nothing is ever deleted at the destination: a photo removed from the
library stays in the backup.

Not copied: the live database (``fundus.db`` and its ``-wal`` / ``-shm``: a copy of a file being written can be
broken — the newest of ``backups/`` is the database of the copy) and half-written files (``*.part``).
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

REMIND_DAYS = 7
FOLDER = "FundusViewer_사진백업"
LIVE = ("fundus.db", "fundus.db-wal", "fundus.db-shm", "fundus.db-journal")
SKIP_DIRS = ("__pycache__",)


@dataclass
class Plan:
    files: list = field(default_factory=list)   # (source, destination, size) to copy
    total: int = 0                               # files in the library
    total_bytes: int = 0
    new_bytes: int = 0

    @property
    def new(self) -> int:
        return len(self.files)


@dataclass
class Result:
    copied: int = 0
    copied_bytes: int = 0
    failed: list = field(default_factory=list)  # (file name, why)
    stopped: bool = False


def target(dest_dir: str | Path) -> Path:
    """Where the copy goes: a folder of its own under the chosen place (an empty drive stays tidy)."""
    d = Path(dest_dir)
    return d if d.name == FOLDER else d / FOLDER


def _wanted(rel: Path) -> bool:
    if rel.name in LIVE or rel.name.startswith("fundus.db.") or rel.suffix == ".part":
        return False
    return not any(p in SKIP_DIRS for p in rel.parts[:-1])


def plan(library: Path, dest_dir: str | Path) -> Plan:
    """What a copy now would copy (and how much the library holds)."""
    lib, out = Path(library), target(dest_dir)
    p = Plan()
    for root, dirs, names in os.walk(lib):
        here = Path(root)
        try:                                       # (a backup inside the library: never into itself)
            if out == here or out in here.parents:
                dirs[:] = []
                continue
        except OSError:
            pass
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            src = here / n
            rel = src.relative_to(lib)
            if not _wanted(rel):
                continue
            try:
                st = src.stat()
            except OSError:
                continue
            p.total += 1
            p.total_bytes += st.st_size
            dst = out / rel
            try:
                ds = dst.stat()
                if ds.st_size == st.st_size and abs(ds.st_mtime - st.st_mtime) < 2.0:
                    continue
            except OSError:
                pass
            p.files.append((src, dst, st.st_size))
            p.new_bytes += st.st_size
    return p


def copy(p: Plan, progress=None) -> Result:
    """Copy the files of ``p``; ``progress(done, total, name)`` after each — it returns False to stop."""
    r = Result()
    for i, (src, dst, size) in enumerate(p.files):
        if progress is not None and progress(i, p.new, src.name) is False:
            r.stopped = True
            break
        part = dst.with_name(dst.name + ".part")
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, part)
            os.replace(part, dst)
            r.copied += 1
            r.copied_bytes += size
        except OSError as exc:
            r.failed.append((src.name, exc.strerror or str(exc)))
            try:
                part.unlink()
            except OSError:
                pass
    if progress is not None and not r.stopped:
        progress(p.new, p.new, "")
    return r


def same_disk(library: Path, dest_dir: str | Path) -> bool:
    """The destination is on the library's own disk — a broken disk would take both."""
    try:
        d = Path(dest_dir)
        while not d.exists() and d.parent != d:
            d = d.parent
        a, b = os.stat(library), os.stat(d)
    except OSError:
        return False
    if os.name == "nt":
        return Path(library).resolve().drive.lower() == d.resolve().drive.lower()
    return a.st_dev == b.st_dev


def days_since(last: str, today: date | None = None) -> int | None:
    try:
        return ((today or date.today()) - date.fromisoformat(last[:10])).days
    except (TypeError, ValueError):
        return None


def reminder(settings, today: date | None = None) -> str:
    """The line the program shows at start when a copy is due ("": not due, or reminders off)."""
    if not getattr(settings, "photo_backup_remind", True):
        return ""
    if not settings.photo_backup_dir:
        return "사진 파일은 아직 다른 디스크에 백업하지 않았습니다 — 파일 → 데이터베이스 관리 → 사진 파일 백업"
    n = days_since(settings.photo_backup_at, today)
    if n is None:
        return "사진 파일 백업을 아직 한 번도 하지 않았습니다 — 파일 → 데이터베이스 관리 → 사진 파일 백업"
    if n >= REMIND_DAYS:
        return f"사진 파일 백업을 한 지 {n}일 되었습니다 — 파일 → 데이터베이스 관리 → 사진 파일 백업"
    return ""


def size_text(n: int) -> str:
    for unit, k in (("TB", 1 << 40), ("GB", 1 << 30), ("MB", 1 << 20)):
        if n >= k:
            return f"{n / k:.1f} {unit}"
    return f"{max(n, 0) / 1024:.0f} KB"
