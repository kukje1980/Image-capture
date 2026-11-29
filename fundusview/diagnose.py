"""진단 파일 (도움말 → 진단 파일 만들기…): one zip to send with a support request — what program on what
computer, its settings (passwords and server addresses masked), the 오류 기록 of the last days, the
database's check-up (counts only) and the folders it watches.

Never in it: patient names, IDs or birth dates, photos, the database file. The 오류 기록 is already written
without them (``errlog.redact``); the folders it lists are the camera folders, with what lies under them left
out; settings that are not about the program (the last patient opened) are left out.
"""
from __future__ import annotations

import json
import platform
import time
import zipfile
from dataclasses import asdict
from pathlib import Path

from . import __version__, errlog

SECRET = ("share_key", "server_url", "pacs_host", "pacs_ae", "mwl_host", "mwl_ae", "dicom_ae", "dicom_institution")
LEFT_OUT = ("last_patient", "recent_patients", "lens_curves", "ignored_auto_folders")
WHAT = ("프로그램 버전 · Windows 버전 · 그래픽카드", "설정 (암호 · 서버 주소는 가림)", "최근 30일 오류 기록",
        "데이터베이스 점검 결과 (개수만)", "감시 폴더 목록 (그 안의 환자 폴더는 넣지 않음)")
NOT_IN = "들어가지 않는 것: 환자 이름 · ID · 생년월일, 사진, 데이터베이스 파일"


def file_name(day: str | None = None) -> str:
    return f"FundusViewer_진단_{day or time.strftime('%Y-%m-%d')}.zip"


def about(extra: dict | None = None) -> str:
    lines = [f"안저 뷰어 {__version__}", f"{platform.system()} {platform.release()} ({platform.version()})",
             f"Python {platform.python_version()} · {platform.machine()}"]
    try:
        import PySide6
        lines.append(f"PySide6 {PySide6.__version__}")
    except Exception:
        pass
    lines += [f"{k}: {v}" for k, v in (extra or {}).items() if v not in (None, "")]
    lines.append(f"만든 때: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    return "\n".join(lines) + "\n"


def settings_text(settings) -> str:
    """The settings as JSON — secrets masked, what is about patients left out, folders as they are set."""
    d = asdict(settings)
    for k in SECRET:
        if d.get(k):
            d[k] = "(가림)"
    for k in LEFT_OUT:
        d.pop(k, None)
    return json.dumps(d, ensure_ascii=False, indent=2, default=str) + "\n"


def db_text(db) -> str:
    if db is None:
        return "데이터베이스: 서버에 연결된 컴퓨터 — 서버 컴퓨터에서 만드세요\n"
    from . import dbadmin
    try:
        rep = dbadmin.check(db, files=True)
    except Exception as exc:                                       # (a damaged file: say so, do not fail)
        return f"데이터베이스 점검 실패: {errlog.redact(str(exc))}\n"
    lines = [errlog.redact(x) for x in rep.lines()]
    lines.append(f"사진 파일이 없는 항목: {len(rep.missing)}개 (경로는 넣지 않음)")
    return "\n".join(lines) + "\n"


def build(dest: Path, settings, db, *, logs_from: Path, extra: dict | None = None) -> Path:
    """Write the zip at ``dest`` (made anew); returns it."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("1_프로그램과_컴퓨터.txt", about(extra))
        z.writestr("2_설정.json", settings_text(settings))
        z.writestr("3_데이터베이스_점검.txt", db_text(db))
        folders = [f"{'사용' if w.enabled else '끔'}  {w.path}  ({w.profile})" for w in settings.watch_folders]
        z.writestr("4_감시_폴더.txt", "\n".join(folders or ["(없음)"]) + "\n")
        for f in errlog.files(logs_from)[:errlog.KEEP_DAYS]:
            try:
                z.write(f, f"오류기록/{f.name}")
            except OSError:
                pass
        z.writestr("읽어보기.txt", "이 파일에 든 것:\n" + "\n".join(f"· {w}" for w in WHAT) + f"\n\n{NOT_IN}\n")
    part.replace(dest)
    return dest
