"""Application entry point.

    python -m fundusview [--home DIR] [--demo]

``--home`` keeps settings + library in one folder (portable / USB use);
``--demo`` fills an empty library with synthetic, de-identified sample
photos so the viewer can be tried without a camera.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import APP_NAME, APP_TITLE, __version__


def _apply_opengl_mode(mode: str) -> None:
    from PySide6.QtCore import QCoreApplication, Qt

    if mode == "software" or os.getenv("FUNDUSVIEW_SOFTWARE_GL") == "1":
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
    elif mode == "desktop":
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_UseDesktopOpenGL)
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)


def relaunch_command() -> list[str]:
    """How this program was started: the program file of the packaged program, or Python with the same
    script or ``-m fundusview`` and the same options."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *sys.argv[1:]]
    orig = list(getattr(sys, "orig_argv", None) or [])
    if len(orig) > 1:
        return [sys.executable, *orig[1:]]
    return [sys.executable, *sys.argv]


def relaunch() -> None:
    """Start this program again, on its own (this one is ending)."""
    import subprocess

    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")   # a packaged program's own new start
    kwargs = {"creationflags": 0x00000008 | 0x00000200} if sys.platform == "win32" else {"start_new_session": True}
    try:                                       # (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        subprocess.Popen(relaunch_command(), env=env, close_fds=True, cwd=os.getcwd(), **kwargs)
    except OSError as exc:
        print(f"{APP_TITLE}: 다시 시작하지 못했습니다 — {exc}", file=sys.stderr)


def _connect(settings):
    """The library of the server this computer is connected to (설정 → 공유). When the server does
    not answer the user chooses: try again, open this computer's own library for now (``None``),
    or quit (``False``)."""
    from PySide6.QtWidgets import QMessageBox

    from .share import RemoteDatabase, ShareError

    while True:
        remote = RemoteDatabase(settings.server_url, settings.share_key, timeout=6,
                                server_id=settings.server_id, prefetch=True)
        try:
            try:
                remote.ping()
            except ShareError as exc:
                # not there: the router may have given the server another address — found by its number
                if exc.unauthorized or not remote.relocate():
                    raise
                remote.ping()
            remote.timeout = 20
            remote.close()
            if (settings.server_url, settings.server_id) != (remote.url, remote.server_id):
                settings.server_url, settings.server_id = remote.url, remote.server_id
                settings.save()
            return remote
        except ShareError as exc:
            box = QMessageBox(QMessageBox.Icon.Warning, APP_TITLE,
                              f"서버 {settings.server_url} 에 연결하지 못했습니다.\n{exc}\n\n"
                              "서버 컴퓨터에서 뷰어가 켜져 있는지, 주소와 접속 암호가 맞는지 확인하세요.\n"
                              "(설정 → 공유 에서 바꿀 수 있습니다)")
            retry = box.addButton("다시 시도", QMessageBox.ButtonRole.AcceptRole)
            local = box.addButton("이 컴퓨터의 자료로 열기", QMessageBox.ButtonRole.ActionRole)
            box.addButton("끝내기", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is local:
                return None
            if box.clickedButton() is not retry:
                return False


def _open_library(settings, gui: bool):
    """This computer's library. A database file that cannot be read (damaged by a power cut, a
    disk error, another program's file under its name) used to end the program without a word:
    now the user is told and may start an empty library — the damaged file is kept beside it
    (``fundus.db.corrupt-날짜``), never deleted, and the photos themselves are not touched. None:
    not opened."""
    import sqlite3
    import time

    from .db import Database

    from . import dbadmin

    path = settings.library / "fundus.db"
    try:
        settings.library.mkdir(parents=True, exist_ok=True)
        kept, why = dbadmin.apply_pending(settings.library, path)   # 되돌리기 asked for before the last exit
        db = Database(path)
        if kept is not None:
            db.log("info", f"데이터베이스를 백업으로 되돌렸습니다 — 전의 파일: {kept.name}")
        elif why:
            db.log("error", f"데이터베이스를 백업으로 되돌리지 못했습니다: {why}")
        dbadmin.auto_backup(db, settings.library)      # the day's first start (never raises)
        return db
    except (sqlite3.Error, OSError) as exc:
        text = (f"라이브러리를 열 수 없습니다.\n{path}\n{exc}\n\n"
                "데이터베이스 파일이 손상되었거나 다른 프로그램의 파일입니다.")
        if not gui:
            print(text, file=sys.stderr)
            return None
        if isinstance(exc, OSError) or not path.is_file():
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(None, APP_TITLE, text + "\n\n설정의 라이브러리 폴더를 확인하세요.")
            return None
    from PySide6.QtWidgets import QMessageBox

    # the newest backup that can be read (dbadmin.py: one is made by itself every day)
    good = next((b for b in dbadmin.list_backups(settings.library) if dbadmin.sound(b.path)), None)
    back_text = (f"\n\n가장 최근 백업({good.label})으로 되돌릴 수 있습니다 — 그 뒤에 한 환자 지정 · 수정은 "
                 "다시 해야 하지만 사진 파일은 그대로입니다." if good else "")
    box = QMessageBox(QMessageBox.Icon.Critical, APP_TITLE,
                      text + back_text + "\n\n손상된 파일을 옆에 보관하고 빈 라이브러리로 시작할 수도 있습니다. "
                                         "사진 파일은 그대로 있으며, 사진 폴더를 다시 가져오면 목록이 만들어집니다.")
    back = box.addButton(f"백업으로 되돌리기 ({good.label})", QMessageBox.ButtonRole.AcceptRole) if good else None
    fresh = box.addButton("보관하고 새로 시작", QMessageBox.ButtonRole.DestructiveRole if good
                          else QMessageBox.ButtonRole.AcceptRole)
    box.addButton("끝내기", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if back is not None and box.clickedButton() is back:
        try:
            dbadmin.restore(path, good.path)           # (the damaged file is kept beside it)
            return Database(path)
        except (sqlite3.Error, OSError, ValueError) as exc:
            QMessageBox.critical(None, APP_TITLE, f"백업으로 되돌리지 못했습니다.\n{exc}")
            return None
    if box.clickedButton() is not fresh:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    try:
        for tail in ("", "-wal", "-shm"):
            part = path.with_name(path.name + tail)
            if part.exists():
                os.replace(part, path.with_name(f"{path.name}.corrupt-{stamp}{tail}"))
        return Database(path)
    except (sqlite3.Error, OSError) as exc:
        QMessageBox.critical(None, APP_TITLE, f"새 라이브러리를 만들지 못했습니다.\n{exc}")
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fundusview", description=APP_TITLE)
    ap.add_argument("--home", help="settings + library folder (portable mode)")
    ap.add_argument("--demo", action="store_true", help="add synthetic demo photos to an empty library")
    ap.add_argument("--serve", action="store_true",
                    help="share the library with other computers without opening a window (share.py)")
    # EMR 연동 (emrlink.py): the patient the hospital's EMR starts the program with — an ID alone or with
    # the name · birth date · sex, named or in a row, or a fundusviewer:// address
    ap.add_argument("--patient-id", "--id", "--pid", dest="patient_id", help="open (register when new) this patient")
    ap.add_argument("--name", dest="patient_name", help="the patient's name")
    ap.add_argument("--birth", "--dob", dest="patient_birth", help="the patient's birth date (YYYYMMDD)")
    ap.add_argument("--sex", "--gender", dest="patient_sex", help="M / F (남 / 여)")
    ap.add_argument("patient", nargs="*", help="12345 [name] [birth date] [sex], or fundusviewer://open?id=12345&name=…")
    args = ap.parse_args(argv)
    from . import emrlink
    handed = emrlink.patient_fields({"patient_id": args.patient_id, "name": args.patient_name,
                                     "birth_date": args.patient_birth, "sex": args.patient_sex})
    handed = handed or emrlink.parse_words(args.patient)
    if args.home:
        os.environ["FUNDUSVIEW_HOME"] = str(Path(args.home).resolve())

    from . import errlog
    from .config import Settings, config_dir
    errlog.install(config_dir())                      # 오류 기록 (errlog.py): what goes wrong, a file a day
    settings = Settings.load()
    if args.serve:
        from .share import serve
        db = _open_library(settings, gui=False)
        if db is None:
            return 1
        try:
            return serve(settings, db)
        finally:
            db.close()
    _apply_opengl_mode(settings.opengl)

    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    from .ui import emr
    if (handed or args.patient or args.patient_id) and emr.send_to_running(handed):   # (before Qt starts)
        return 0                      # the viewer that is open already shows this patient
    from .ui import gui_gc
    gui_gc.install(app)               # reference cycles (closed windows among them) freed on this thread only
    from .ui import theme
    from .ui.icon import qicon
    app.setWindowIcon(qicon())
    theme.apply(app)                  # the dark look: style, palette, fonts, stylesheet, window frames

    from .ui.main_window import MainWindow

    db = _connect(settings) if settings.share_mode == "client" and settings.server_url else None
    if db is False:                   # no server, and the user chose to quit
        return 1
    if db is None:                    # this computer's own library
        db = _open_library(settings, gui=True)
        if db is None:                # the library's database cannot be read, and the user chose to quit
            return 1
    errlog.started(__version__, {"그래픽": settings.opengl, "공유": settings.share_mode})
    win = MainWindow(settings, db)
    if args.demo and not db.list_patients() and db.count_unassigned() == 0:
        from .config import config_dir
        from .demo import write_demo_folder
        demo_dir = config_dir() / "demo_drop"  # outside the library (the importer ignores the library)
        write_demo_folder(demo_dir, montage=True, history=True)
        win.hold_follow()             # the patient list stays in front while the demo comes in
        win.service.import_paths([str(demo_dir)])
    win.show_at_start()               # 화면 전체 (설정 → 일반 → 켤 때 창; F11: 창 ↔ 화면 전체)
    win.emr.listen_instance()         # later starts with a patient hand it to this window
    win.emr.apply()                   # 로컬 주소 · 환자 파일 폴더 · 화면 읽기, as 설정 → EMR 연동 says
    if handed:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, lambda: win.receive_patient(handed, "args"))
    code = app.exec()
    getattr(db, "shutdown", db.close)()
    if getattr(win, "restart_requested", False):    # 설정 → 공유: connected to another server (or none)
        relaunch()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
