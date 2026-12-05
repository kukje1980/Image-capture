"""Folder watching and the background import queue.

* ``watchdog`` delivers create / modify / move events (ReadDirectoryChangesW
  on Windows, FSEvents on macOS) for local folders.
* Folders flagged ``polling`` (network shares such as the APOLLO
  ``PatientCapture`` SMB share, mapped drives, NAS) are scanned every
  ``POLL_SECONDS`` instead — change events over SMB are unreliable.
* A periodic rescan of every folder is the safety net for missed events and
  for files that arrived while the viewer was closed.
* Files already handled are remembered as ``path -> (size, mtime)`` (preloaded
  from the DB). Network polls inspect file signatures even in unchanged
  directories; periodic full scans recover missed native change events.
  Other incremental scans can skip directories with an unchanged mtime.
* One worker thread imports files in arrival order. Callbacks run on that
  thread — the GUI wraps them in Qt signals.
* Sidecars (``IMG_1.json`` beside ``IMG_1.jpg``) that appear are handed to
  :meth:`Importer.apply_sidecar` a little later (``SIDECAR_GRACE`` + the
  stable time) on the same worker: one that came after its photo still gives
  it its patient. Those already there at the first scan of a session are not.
"""
from __future__ import annotations

import os
import posixpath
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from .config import Settings, WatchFolder
from .db import Database
from .extract.embedded_meta import SIDECAR_EXTS
from .importer import Importer, ImportResult, PreviewItem, is_candidate
from .models import PatientAssign
from .profiles import IMAGE_EXTS

POLL_SECONDS = 10
# A sidecar is looked at this long (+ the stable time) after it last changed: written before its photo,
# that photo is there by then, imports and reads it itself.
SIDECAR_GRACE = 2.0


def _cheap_candidate(path: str) -> bool:
    ext = os.path.splitext(path)[1].lower()
    return ext in IMAGE_EXTS or ext == ""


def _is_sidecar(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in SIDECAR_EXTS


# macOS file systems whose change events do not report other computers' writes
_MAC_NET_FS = {"smbfs", "afpfs", "nfs", "webdav", "cifs", "ftp"}


def mac_network_mounts(mount_output: str | None = None) -> list[str]:
    """Mount points of network shares, from ``mount`` output such as
    ``//user@nas/share on /Volumes/share (smbfs, nodev, nosuid, mounted by me)``."""
    if mount_output is None:
        try:
            mount_output = subprocess.run(["/sbin/mount"], capture_output=True, text=True,
                                          timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return []
    points = []
    for line in mount_output.splitlines():
        m = re.match(r".+? on (.+) \(([^,)]+)", line)
        if m and m.group(2).strip() in _MAC_NET_FS:
            points.append(m.group(1))
    return points


def is_network_path(path: str, mounts: list[str] | None = None) -> bool:
    """UNC path, a mapped network drive (Windows) or a folder on a network
    share mounted under macOS (``mounts`` overrides the live mount table)."""
    if path.startswith(("\\\\", "//")):
        return True
    if sys.platform == "darwin" or mounts is not None:
        p = posixpath.normpath(path)   # macOS paths are POSIX paths
        for mp in (mac_network_mounts() if mounts is None else mounts):
            mp = mp.rstrip("/")
            if p == mp or p.startswith(mp + "/"):
                return True
        return False
    if sys.platform == "win32" and len(path) >= 2 and path[1] == ":":
        try:
            import ctypes
            DRIVE_REMOTE = 4
            return ctypes.windll.kernel32.GetDriveTypeW(path[:2] + "\\") == DRIVE_REMOTE
        except Exception:
            return False
    return False


class ImportService:
    def __init__(self, db: Database, settings: Settings,
                 on_result: Callable[[ImportResult], None] | None = None,
                 on_status: Callable[[str], None] | None = None):
        self.db = db
        self.settings = settings
        self.importer = Importer(db, settings)
        self.on_result = on_result or (lambda r: None)
        self.on_status = on_status or (lambda s: None)
        self._q: queue.Queue = queue.Queue()
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        self._known: dict[str, tuple[int, float]] = db.seen_index()
        self._dir_mtime: dict[str, tuple[float, float]] = {}  # dir -> (mtime, listed at)
        self._empty: dict[str, float] = {}   # files found empty -> mtime: left alone until they change
        # sidecars: (size, mtime) last seen; those waiting to be looked at -> (due, folder, first noticed);
        # folders scanned once this session (the sidecars found then are not late)
        self._sidecar_seen: dict[str, tuple[int, float]] = {}
        self._sidecar_due: dict[str, tuple[float, WatchFolder, float]] = {}
        self._baseline: set[str] = set()
        self._scan_lock = threading.Lock()
        self._observers: list = []
        self._poll_folders: list[WatchFolder] = []
        self._watching = threading.Event()
        self._stop = threading.Event()
        self._timers: list[threading.Thread] = []
        self._worker = threading.Thread(target=self._run, name="fundus-import", daemon=True)
        self._worker.start()

    # -- queue ---------------------------------------------------------------
    def enqueue(self, path: str | Path, folder: WatchFolder | None = None, force: bool = False,
                assign: PatientAssign | None = None) -> None:
        p = os.path.normpath(str(path))
        with self._lock:
            # (queued already: once is enough — but not for an import the user confirmed, with the
            # patient it was given: that one was dropped, and the photo came in unassigned)
            if p in self._pending and not force and assign is None:
                return
            self._pending.add(p)
        self._q.put((p, folder, force, assign))

    @property
    def queued(self) -> int:
        with self._lock:
            return len(self._pending)

    def sidecar_changed(self, path: str | Path, folder: WatchFolder) -> None:
        """A sidecar appeared or changed: looked at once it has been quiet for a moment (each change
        moves that on), by the worker, after the photos queued before it."""
        p = os.path.normpath(str(path))
        now = time.time()
        due = now + SIDECAR_GRACE + max(0.0, float(self.settings.stable_seconds))
        try:
            st = os.stat(p)
            self._sidecar_seen[p] = (st.st_size, st.st_mtime)
        except OSError:
            pass
        with self._lock:
            noticed = self._sidecar_due[p][2] if p in self._sidecar_due else now
            self._sidecar_due[p] = (due, folder, noticed)

    def _due_sidecars(self) -> None:
        now = time.time()
        with self._lock:
            due = [(p, f, n) for p, (t, f, n) in self._sidecar_due.items() if t <= now]
            for p, _f, _n in due:
                del self._sidecar_due[p]
        for p, folder, noticed in due:
            if self._stop.is_set():
                return
            try:
                res = self.importer.apply_sidecar(p, folder, noticed)
                if res is not None and res.status == "assigned":
                    self.on_result(res)
            except Exception as exc:  # never let the worker die
                self.on_status(f"정보 파일 확인 오류: {os.path.basename(p)} — {exc}")

    def _run(self) -> None:
        while not self._stop.is_set():
            self._due_sidecars()
            try:
                p, folder, force, assign = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            if p is None:
                break
            with self._lock:
                self._pending.discard(p)
            try:
                self.on_status(f"가져오는 중: {os.path.basename(p)} (대기 {self.queued})")
                res = self.importer.import_file(p, folder, force=force, assign=assign)
                try:
                    st = os.stat(p)
                    if res.status != "pending":  # pending = still being written: retry later
                        self._known[p] = (st.st_size, st.st_mtime)
                    elif st.st_size == 0:        # … but an empty file only once it has changed
                        self._empty[p] = st.st_mtime
                except OSError:  # moved into the library
                    pass
                if res.status not in ("skipped", "pending") or force:
                    self.on_result(res)
            except Exception as exc:  # never let the worker die
                self.on_result(ImportResult("error", p, str(exc)))
            if self.queued == 0:
                self.on_status("대기 중")

    # -- folders -------------------------------------------------------------
    def folder_for(self, path: str) -> WatchFolder | None:
        best, best_len = None, -1
        np_ = os.path.normcase(os.path.abspath(path))
        for f in self.settings.watch_folders:
            root = os.path.normcase(os.path.abspath(f.path))
            if (np_ == root or np_.startswith(root.rstrip("\\/") + os.sep)) and len(root) > best_len:
                best, best_len = f, len(root)
        return best

    def scan_folder(self, folder: WatchFolder, full: bool = False) -> int:
        """Enqueue files in ``folder`` that are new or changed since last seen.

        ``full`` lists every directory again (first scan of a session, manual
        "지금 검사"); otherwise directories with an unchanged mtime are skipped.
        """
        n = 0
        root = folder.path
        if not os.path.isdir(root):
            return 0
        # (the first scan of a folder this session: its sidecars were there already — not late ones)
        first = os.path.normcase(os.path.abspath(root)) not in self._baseline
        with self._scan_lock:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")] if folder.recursive else []
                try:
                    mt = os.stat(dirpath).st_mtime
                except OSError:
                    continue
                prev = self._dir_mtime.get(dirpath)
                # Skip only if unchanged *and* settled well before the last
                # listing (FAT/exFAT timestamps have 2 s resolution).
                # A write to an existing file does not change its directory's mtime. Network
                # polling has no event stream to catch it, so always inspect file signatures.
                if not full and not folder.polling and prev is not None and prev[0] == mt and mt < prev[1] - 3:
                    continue
                self._dir_mtime[dirpath] = (mt, time.time())
                for name in filenames:
                    p = os.path.normpath(os.path.join(dirpath, name))
                    if _is_sidecar(p):
                        self._scan_sidecar(p, folder, first)
                        continue
                    if not _cheap_candidate(p):
                        continue
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    if self._known.get(p) == (st.st_size, st.st_mtime):
                        continue
                    if st.st_size == 0 and self._empty.get(p) == st.st_mtime:
                        continue                 # still the empty file a failed copy left behind
                    if is_candidate(Path(p)):
                        self.enqueue(p, folder)
                        n += 1
            self._baseline.add(os.path.normcase(os.path.abspath(root)))
        return n

    def _scan_sidecar(self, p: str, folder: WatchFolder, first: bool) -> None:
        try:
            st = os.stat(p)
        except OSError:
            return
        sig = (st.st_size, st.st_mtime)
        if self._sidecar_seen.get(p) == sig:
            return
        if first:                                 # there before this session looked: not a late one
            self._sidecar_seen[p] = sig
        else:
            self.sidecar_changed(p, folder)

    def scan_all(self, full: bool = False) -> int:
        return sum(self.scan_folder(f, full) for f in self.settings.watch_folders if f.enabled)

    def manual_files(self, paths: list[str]) -> list[tuple[str, WatchFolder | None]]:
        """The files a manual import of ``paths`` (files and / or folders: menu, drag & drop)
        takes, each with the folder settings it is read with.

        A file inside a watched folder is read as that folder says. A picked folder is read from
        its parent, so its own name counts (``12345_홍길동``); a picked file has no folder — the
        importer then reads its nearest folder names."""
        out: list[tuple[str, WatchFolder | None]] = []
        for p in paths:
            if os.path.isdir(p):
                p = os.path.normpath(p)
                own = WatchFolder(path=os.path.dirname(p) or p)
                for dirpath, dirnames, filenames in os.walk(p):
                    dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
                    for name in sorted(filenames):
                        fp = os.path.join(dirpath, name)
                        if _cheap_candidate(fp) and not self.importer._in_library(Path(fp)):
                            out.append((fp, self.folder_for(fp) or own))
            elif os.path.isfile(p):
                out.append((p, self.folder_for(p)))
        return out

    def preview_paths(self, paths: list[str], progress: Callable[[int, int], None] | None = None,
                      cancelled: Callable[[], bool] | None = None) -> list[PreviewItem]:
        """What a manual import of ``paths`` would read — nothing is stored (see ``Importer.preview``).
        Files that are not pictures are left out."""
        files = self.manual_files(paths)
        items: list[PreviewItem] = []
        for i, (fp, folder) in enumerate(files):
            if cancelled is not None and cancelled():
                break
            if is_candidate(Path(fp)):
                items.append(self.importer.preview(fp, folder))
            if progress is not None:
                progress(i + 1, len(files))
        return items

    def import_items(self, items: list[tuple[PreviewItem, PatientAssign | None]]) -> int:
        """Import previewed photos as the user confirmed them (each with the patient named for it)."""
        for item, assign in items:
            self.enqueue(item.path, item.folder, True, assign)
        return len(items)

    def import_paths(self, paths: list[str], force: bool = False,
                     assign: dict[str, PatientAssign] | None = None) -> int:
        """Manual import of files and/or folders (drag & drop, menu). ``assign``: the patient
        the user named for a file (by the path :meth:`preview_paths` gave)."""
        assign = assign or {}
        files = self.manual_files(paths)
        for fp, folder in files:
            self.enqueue(fp, folder, force, assign.get(fp))
        return len(files)

    # -- watching ------------------------------------------------------------
    @property
    def is_watching(self) -> bool:
        return self._watching.is_set()

    def start_watching(self) -> list[str]:
        """Start observers / pollers; returns error messages for folders that failed."""
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers import Observer

        self.stop_watching()
        service = self
        errors: list[str] = []

        class Handler(FileSystemEventHandler):
            def __init__(self, folder: WatchFolder):
                self.folder = folder

            def _maybe(self, path: str) -> None:
                if _is_sidecar(path):
                    if os.path.isfile(path):
                        service.sidecar_changed(path, self.folder)
                elif _cheap_candidate(path) and os.path.isfile(path):
                    service.enqueue(path, self.folder)

            def on_created(self, event):
                if not event.is_directory:
                    self._maybe(event.src_path)

            def on_modified(self, event):
                if not event.is_directory:
                    self._maybe(event.src_path)

            def on_moved(self, event):  # Export Tool writes *.tmp then renames
                if not event.is_directory:
                    self._maybe(event.dest_path)

        for f in self.settings.watch_folders:
            if not f.enabled:
                continue
            if not os.path.isdir(f.path):
                errors.append(f"폴더 없음: {f.path}")
                continue
            if f.polling:
                self._poll_folders.append(f)
                continue
            obs = Observer()
            try:
                obs.schedule(Handler(f), f.path, recursive=f.recursive)
                obs.start()
                self._observers.append(obs)
            except Exception as exc:
                errors.append(f"{f.path}: {exc}")
        if not (self._observers or self._poll_folders):
            self.on_status("감시할 폴더 없음")
            return errors
        self._watching.set()
        self._start_loop("fundus-poll", POLL_SECONDS, lambda: [self.scan_folder(f) for f in self._poll_folders],
                         first=lambda: self.scan_all(full=True))
        if self.settings.rescan_seconds > 0:
            self._start_loop("fundus-rescan", self.settings.rescan_seconds, lambda: self.scan_all(full=True))
        self.on_status("폴더 감시 중")
        return errors

    def _start_loop(self, name: str, every: float, fn, first=None) -> None:
        generation = self._watching

        def loop():
            if first is not None:
                first()
            while not self._stop.is_set() and generation.is_set():
                if self._stop.wait(every) or not generation.is_set():
                    break
                try:
                    fn()
                except Exception as exc:
                    self.on_status(f"폴더 검사 오류: {exc}")

        t = threading.Thread(target=loop, name=name, daemon=True)
        t.start()
        self._timers.append(t)

    def stop_watching(self) -> None:
        self._watching.clear()
        self._watching = threading.Event()  # old loops see their own (cleared) event and exit
        observers, self._observers = self._observers, []
        if observers:
            # watchdog's stop() waits for its reader thread without a timeout. On Windows an
            # observer stopped right after it started can miss the cancel and sit in
            # ReadDirectoryChangesW until something changes in that folder, so never wait for
            # it here (the GUI thread restarts watching from the settings dialog).
            def stop_all():
                for obs in observers:
                    try:
                        obs.stop()
                        obs.join(timeout=3)
                    except Exception:
                        pass
            threading.Thread(target=stop_all, name="fundus-watch-stop", daemon=True).start()
        self._poll_folders = []
        self._timers = []

    def shutdown(self) -> None:
        self.stop_watching()
        self._stop.set()
        self._q.put((None, None, False, None))
        self._worker.join(timeout=5)
