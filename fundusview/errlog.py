"""오류 기록: what went wrong, kept in a file a day for ``KEEP_DAYS`` days, so a problem in the clinic can be
traced afterwards (``diagnose.py`` packs the files for a support request).

What is written: the start of each run (version, system, graphics), errors the program reports
(``Database.log("error", …)`` and ``error()``), and every exception nobody caught (with its traceback).

What is never written: patient names, IDs and birth dates. The program does not put them into these lines,
and ``redact`` takes out what could carry them anyway — the folders of a path (a patient's folder is often
named after the patient: only the file name is kept), numbers of six or more digits (IDs) and dates in the
message (birth dates; the time of the entry is added after that, by the log itself).
"""
from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time
import traceback
from datetime import date, timedelta
from pathlib import Path

KEEP_DAYS = 30
DIR_NAME = "logs"
SUFFIX = "_오류기록.txt"
_LOGGER = "fundusview"
_PATH = re.compile(r"""(?:[A-Za-z]:[\\/]|\\\\|/)(?:[^\s"'<>|:*?\\/]+[\\/])+([^\s"'<>|:*?\\/]*)""")
_DATE = re.compile(r"\b(19|20)\d{2}[-./]?(0[1-9]|1[0-2])[-./]?(0[1-9]|[12]\d|3[01])\b")
_LONG_NUMBER = re.compile(r"\d{6,}")

_installed: dict = {}


def redact(text: str) -> str:
    """``text`` without what could tell who a patient is: a path keeps only its file name (``…\\IMG_0031.jpg``),
    dates and long numbers are masked."""
    text = _PATH.sub(lambda m: "…" + os.sep + m.group(1), str(text))
    text = _DATE.sub("####-##-##", text)
    return _LONG_NUMBER.sub(lambda m: "#" * len(m.group(0)), text)


class _Redacting(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        record = logging.makeLogRecord(record.__dict__)
        record.msg, record.args = redact(record.getMessage()), ()
        if record.exc_info:
            record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)))
            record.exc_info = None
        return super().format(record)


class _DailyFile(logging.Handler):
    """One file a day (``2026-11-29_오류기록.txt``); files older than ``KEEP_DAYS`` are removed."""

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = Path(folder)
        self._day = ""

    def path_for(self, day: str) -> Path:
        return self.folder / f"{day}{SUFFIX}"

    def emit(self, record: logging.LogRecord) -> None:
        try:
            day = time.strftime("%Y-%m-%d", time.localtime(record.created))
            if day != self._day:
                self._day = day
                prune(self.folder)
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.path_for(day), "a", encoding="utf-8") as fh:
                fh.write(self.format(record) + "\n")
        except Exception:
            pass                                                  # (a full disk must not stop the program)


def log_dir(base: Path) -> Path:
    return Path(base) / DIR_NAME


def files(base_or_logs: Path) -> list[Path]:
    """The day files, the newest first."""
    folder = Path(base_or_logs)
    if folder.name != DIR_NAME:
        folder = log_dir(folder)
    try:
        return sorted(folder.glob(f"*{SUFFIX}"), reverse=True)
    except OSError:
        return []


def prune(folder: Path, keep_days: int = KEEP_DAYS, today: date | None = None) -> int:
    """Remove the day files older than ``keep_days``; how many were removed."""
    oldest = ((today or date.today()) - timedelta(days=keep_days)).isoformat()
    gone = 0
    for f in files(folder):
        if f.name[:10] < oldest:
            try:
                f.unlink()
                gone += 1
            except OSError:
                pass
    return gone


def logger() -> logging.Logger:
    return logging.getLogger(_LOGGER)


def install(base: Path) -> Path:
    """Start writing to ``base/logs`` (once a process; again: the new place): the uncaught exceptions of the
    main thread and of other threads go there too. Returns the folder."""
    folder = log_dir(base)
    log = logger()
    old = _installed.get("handler")
    if old is not None:
        log.removeHandler(old)
    handler = _DailyFile(folder)
    handler.setFormatter(_Redacting("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
    _installed["handler"] = handler
    if "excepthook" not in _installed:
        _installed["excepthook"] = sys.excepthook
        _installed["threadhook"] = threading.excepthook

        def hook(kind, value, tb):
            log.error("처리되지 않은 오류: %s", value, exc_info=(kind, value, tb))
            _installed["excepthook"](kind, value, tb)

        def thread_hook(args):
            if args.exc_type is not SystemExit:
                log.error("처리되지 않은 오류 (작업 스레드 %s): %s", getattr(args.thread, "name", "?"), args.exc_value,
                          exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
            _installed["threadhook"](args)
        sys.excepthook = hook
        threading.excepthook = thread_hook
    return folder


def uninstall() -> None:
    """Stop (tests): the hooks as they were."""
    log = logger()
    h = _installed.pop("handler", None)
    if h is not None:
        log.removeHandler(h)
    if "excepthook" in _installed:
        sys.excepthook = _installed.pop("excepthook")
        threading.excepthook = _installed.pop("threadhook")


def info(message: str, *args) -> None:
    logger().info(message, *args)


def error(message: str, *args, exc_info=None) -> None:
    logger().error(message, *args, exc_info=exc_info)


def started(version: str, extra: dict | None = None) -> None:
    """The first line of a run: what program on what system."""
    import platform
    bits = [f"시작 — 안저 뷰어 {version}", f"{platform.system()} {platform.release()}", f"Python {platform.python_version()}"]
    bits += [f"{k} {v}" for k, v in (extra or {}).items() if v]
    info(" · ".join(bits))
