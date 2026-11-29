"""자가 점검: what can stop the photos coming in, looked at when the program starts and every hour — and told
only when something is wrong (a ⚠ on the status bar; 점검 이상 없음 shows nothing).

* the disk of the library: less than ``LOW_DISK_GB`` free (with how many photos that still is);
* the 감시 폴더: a folder that is switched on but cannot be reached (a NAS or a camera PC that is off);
* the database: ``PRAGMA quick_check``;
* photos that could not be imported (가져오기 실패 목록).

The folder and disk checks touch the network and may block: :func:`files` is run on a worker thread;
:func:`database` uses the program's own connection and runs where the database is used.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

LOW_DISK_GB = 5.0
PHOTO_MB = 8.0                 # about one photo, to say what the free space is still worth
EVERY_MS = 60 * 60 * 1000


@dataclass
class Finding:
    key: str                   # "disk" · "folder" · "database" · "failed"
    text: str
    path: str = ""


def disk(library: Path, low_gb: float = LOW_DISK_GB) -> Finding | None:
    try:
        free = shutil.disk_usage(str(library if Path(library).exists() else Path(library).parent)).free
    except OSError:
        return None
    gb = free / 1024 ** 3
    if gb >= low_gb:
        return None
    photos = int(free / (PHOTO_MB * 1024 ** 2))
    return Finding("disk", f"사진을 넣을 디스크의 빈 공간이 {gb:.1f} GB입니다 — 사진 약 {photos:,}장분. "
                           "오래된 백업 · 필요 없는 파일을 지우거나, 데이터베이스 관리 → 사진 파일 백업 뒤 정리하세요.",
                   str(library))


def folders(watch_folders) -> list[Finding]:
    out = []
    for w in watch_folders:
        if not w.enabled:
            continue
        try:
            ok = os.path.isdir(w.path)
        except OSError:
            ok = False
        if not ok:
            out.append(Finding("folder", f"감시 폴더 {w.path} 에 연결할 수 없습니다 — 이 폴더의 사진이 들어오지 않습니다. "
                                         "장비 PC · NAS가 켜져 있는지, 네트워크가 연결되어 있는지 확인하세요.", w.path))
    return out


def files(library: Path, watch_folders) -> list[Finding]:
    """The checks that touch disks and the network (a worker thread)."""
    found = [f for f in [disk(library)] if f is not None]
    return found + folders(watch_folders)


def database(db) -> list[Finding]:
    """The database's quick check and the photos that failed (the thread that uses the database)."""
    out = []
    if db is None or not hasattr(db, "failed_files"):
        return out
    try:
        res = db._all("PRAGMA quick_check")
        ok = bool(res) and str(res[0][0]) == "ok"
    except Exception as exc:
        ok, res = False, [(str(exc),)]
    if not ok:
        out.append(Finding("database", "데이터베이스 점검에서 문제가 나왔습니다 — 파일 → 데이터베이스 관리에서 "
                                       "점검하고, 필요하면 백업으로 되돌리세요."))
    n = len(db.failed_files())
    if n:
        out.append(Finding("failed", f"가져오지 못한 사진 {n}장 — 파일 → 가져오기 실패 목록에서 확인하고 다시 시도하세요."))
    return out


def summary(found: list[Finding]) -> str:
    """The status bar's ⚠ (""): nothing to tell."""
    if not found:
        return ""
    return f"⚠ 점검 {len(found)}건" if len(found) > 1 else "⚠ " + {"disk": "디스크 공간 부족", "folder": "감시 폴더 연결 끊김",
                                                                   "database": "데이터베이스 점검", "failed": "가져오기 실패"}[found[0].key]
