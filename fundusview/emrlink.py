"""EMR 연동 — the patient the hospital's EMR hands over, in the ways an EMR usually can (0.13.38).

A clinic's EMR has no PACS or worklist server; it passes "the patient on screen" to another
program in one of a few plain ways. All of them end in :func:`patient_fields` — a dict with
``patient_id`` and, where given, ``name`` · ``birth_date`` · ``sex``:

* **실행 인자** — ``FundusViewer.exe --patient-id 12345 --name 홍길동 --birth 19800101 --sex M``, or
  just ``FundusViewer.exe 12345 홍길동 19800101 M`` (:func:`parse_words`). A viewer that is already
  open takes the patient over (ui/emr.py: one instance).
* **URL** — ``fundusviewer://open?id=12345&name=홍길동`` (:func:`parse_url`; registered for this user
  by :func:`register_url_scheme`), and the same query at ``http://127.0.0.1:<port>/open?…`` for a web EMR.
* **환자 파일** — the EMR writes a small text file into a folder (:func:`parse_text`: JSON, ``key=value``
  lines, or one line of values).
* **화면 읽기** — the text of the EMR's window (its title and controls: :func:`window_texts`) or of a
  part of the screen read by Windows' own OCR (:func:`ocr_image`), searched with :func:`parse_screen`.

Nothing here needs Qt; the Windows-only parts answer with nothing elsewhere.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from .extract.normalize import norm_date

URL_SCHEME = "fundusviewer"
FIELDS = ("patient_id", "name", "birth_date", "sex")

# the names an EMR may give a field (lower case, without spaces · _ · -)
_ALIASES = {
    "patient_id": ("id", "pid", "patientid", "patid", "patno", "patientno", "chart", "chartno", "chartid",
                   "chartnumber", "mrn", "regno", "hospitalno", "unitno", "ptno", "ptid",
                   "환자id", "환자번호", "환자아이디", "차트번호", "차트no", "차트", "등록번호", "병록번호"),
    "name": ("name", "pname", "patientname", "patname", "ptname", "fullname", "이름", "성명", "환자명", "환자이름",
             "수진자명", "수진자"),
    "birth_date": ("birth", "birthdate", "birthday", "dob", "dateofbirth", "bdate", "생년월일", "생일", "출생일"),
    "sex": ("sex", "gender", "성별"),
}
_KEY_OF = {alias: field for field, names in _ALIASES.items() for alias in names}
_SEX = {"m": "M", "male": "M", "남": "M", "남자": "M", "남성": "M", "1": "M", "3": "M",
        "f": "F", "female": "F", "여": "F", "여자": "F", "여성": "F", "2": "F", "4": "F",
        "o": "O", "other": "O", "기타": "O"}


def _key(text: str) -> str | None:
    return _KEY_OF.get(re.sub(r"[\s_\-.#:]+", "", str(text)).lower())


def _sex(value) -> str | None:
    return _SEX.get(str(value).strip().lower())


def patient_fields(values: dict) -> dict | None:
    """``values`` under whatever names the EMR uses → ``{"patient_id": …, "name": …, "birth_date": …,
    "sex": …}`` (only what was given and could be read); None without a patient ID."""
    out: dict = {}
    for k, v in values.items():
        field = k if k in FIELDS else _key(k)
        if field is None or v is None or field in out:
            continue
        text = re.sub(r"\s+", " ", str(v)).strip().strip("\"'")
        if not text:
            continue
        if field == "birth_date":
            text = norm_date(text, min_year=1900)
        elif field == "sex":
            text = _sex(text)
        if text:
            out[field] = text
    return out if out.get("patient_id") else None


def parse_url(url: str) -> dict | None:
    """``fundusviewer://open?id=12345&name=홍길동&birth=19800101&sex=M`` · ``fundusviewer://12345`` ·
    the path and query of ``http://127.0.0.1:port/open?id=…``."""
    parts = urlsplit(url.strip())
    values = dict(parse_qsl(parts.query, keep_blank_values=False))
    got = patient_fields(values)
    if got is None and not values:                       # fundusviewer://12345 · fundusviewer:12345
        bare = unquote((parts.netloc + parts.path) if parts.scheme else parts.path).strip("/ ")
        bare = re.sub(r"^(open|patient)/", "", bare)
        if bare and bare not in ("open", "patient"):
            got = parse_words([w for w in bare.split("/") if w])
    return got


def parse_words(words: list[str]) -> dict | None:
    """Values without names, the patient ID first: ``12345 홍길동 19800101 M`` — a date is the birth
    date, 남 · 여 · M · F the sex, the rest the name."""
    words = [w.strip() for w in words if w and w.strip()]
    if not words:
        return None
    if len(words) == 1 and re.match(rf"^{URL_SCHEME}:", words[0], re.I):
        return parse_url(words[0])
    out, name = {"patient_id": words[0]}, []
    for w in words[1:]:
        if "birth_date" not in out and re.search(r"\d{4}", w) and norm_date(w, min_year=1900):
            out["birth_date"] = w
        elif "sex" not in out and not w.isdigit() and _sex(w):
            out["sex"] = w
        else:
            name.append(w)
    if name:
        out["name"] = " ".join(name)
    return patient_fields(out)


def decode(data: bytes) -> str:
    """The text of a file an EMR wrote: UTF-8 (with or without a mark) · UTF-16 · else CP949 (한글 Windows)."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    for enc in ("utf-8-sig", "cp949"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_text(text: str) -> dict | None:
    """The patient of a small file: a JSON object, ``key=value`` / ``key: value`` lines (an .ini, with
    or without a ``[section]``), ``<key>value</key>`` tags, or one line of values (``12345,홍길동,…``)."""
    text = text.strip().lstrip("﻿")
    if not text:
        return None
    if text[0] in "{[":
        try:
            raw = json.loads(text)
        except ValueError:
            raw = None
        if isinstance(raw, list) and raw and isinstance(raw[0], dict):
            raw = raw[0]
        if isinstance(raw, dict):
            flat = dict(raw)
            for v in raw.values():                       # {"patient": {"id": …}}
                if isinstance(v, dict):
                    flat = {**v, **flat}
            return patient_fields({k: v for k, v in flat.items() if not isinstance(v, (dict, list))})
    if text[0] == "<":
        tags = dict(re.findall(r"<([^\s<>/?!]+)[^<>]*>\s*([^<>]+?)\s*</\1\s*>", text))
        got = patient_fields(tags)
        if got:
            return got
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    rows = [ln for ln in lines if not ln.startswith(("[", "#", ";"))]
    if not rows:
        return None

    def split(row: str) -> list[str]:
        return [c.strip().strip("\"'") for c in re.split(r"[,\t|;^]", row)]

    cells = split(rows[0])
    if len(rows) > 1 and len(cells) > 1 and all(_key(c) for c in cells if c):   # a header line, a line of values
        return patient_fields(dict(zip(cells, split(rows[1]))))
    pairs = {}
    for ln in rows:
        m = re.match(r"^([^=:\t]{1,30}?)\s*[=:\t]\s*(.*)$", ln)
        if m and _key(m.group(1)):
            pairs.setdefault(m.group(1), m.group(2))
    if pairs:
        return patient_fields(pairs)
    if len(cells) == 1:
        cells = rows[0].split()
    return parse_words(cells)


def read_file(path: str | Path) -> dict | None:
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    return parse_text(decode(data[:65536]))


FILE_SUFFIXES = (".txt", ".ini", ".json", ".csv", ".xml", ".dat", ".inf", ".pat")


# -- 화면 읽기 ----------------------------------------------------------------------------------------------
# without a pattern of the user's: "차트번호 12345 … 이름 홍길동" by its labels, else a number of 4+ digits
# and the first Korean name after it
_LABELLED = {
    "patient_id": r"(?:환자\s*(?:번호|ID|아이디)|차트\s*(?:번호|No\.?|ID)?|등록\s*번호|병록\s*번호|Chart\s*(?:No\.?|ID)?|"
                  r"Patient\s*(?:ID|No\.?)|ID)\s*[:=)\]]?\s*([A-Za-z]{0,3}\d[\w\-]{1,19})",
    "name": r"(?:환자\s*명|수진자\s*명?|성\s*명|이\s*름|Name)\s*[:=)\]]?\s*([가-힣]{2,6}|[A-Za-z][A-Za-z .'\-]{1,40}?)(?![A-Za-z가-힣])(?=\s*(?:[,(\[/|\d]|$))",
    "birth_date": r"(?:생년\s*월일|생\s*일|출생일?|Birth(?:\s*Date)?|DOB)\s*[:=)\]]?\s*(\d{2,4}[-./년 ]?\s?\d{1,2}[-./월 ]?\s?\d{1,2})",
    "sex": r"(?:성\s*별|Sex|Gender)\s*[:=)\]]?\s*(남자?|여자?|남성|여성|M|F|Male|Female)\b",
}
_LOOSE = r"(?<![\d\-./:])(?P<id>\d{4,12})(?![\d\-./:])[^\d가-힣]{0,6}(?P<name>[가-힣]{2,5})?"


def parse_screen(text: str, pattern: str = "") -> dict | None:
    """The patient in a text read off the EMR's window. ``pattern``: a regular expression with the
    groups ``(?P<id>…)`` and optionally ``name`` · ``birth`` · ``sex`` (설정 → EMR 연동); without one,
    the usual labels (차트번호 · 환자명 · 생년월일 · 성별), else the first 4 ~ 12 digit number and the
    Korean name after it. A pattern that cannot be read as one finds nothing."""
    text = re.sub(r"[ \t　]+", " ", text or "")
    if not text.strip():
        return None
    if pattern.strip():
        try:
            m = re.search(pattern.strip(), text, re.I | re.M)
        except re.error:
            return None
        if not m:
            return None
        groups = {k: v for k, v in m.groupdict().items() if v}
        if not groups and m.groups():
            groups = {"id": m.group(1)}
        return patient_fields(groups)
    found = {}
    for field, rx in _LABELLED.items():
        m = re.search(rx, text, re.I | re.M)
        if m:
            found[field] = m.group(1)
    got = patient_fields(found)
    if got:
        return got
    m = re.search(_LOOSE, text)
    return patient_fields({k: v for k, v in m.groupdict().items() if v}) if m else None


def pattern_error(pattern: str) -> str:
    """Why ``pattern`` cannot be used ("" when it can)."""
    if not pattern.strip():
        return ""
    try:
        rx = re.compile(pattern.strip())
    except re.error as exc:
        return f"정규식을 읽을 수 없습니다: {exc}"
    if "id" not in rx.groupindex and rx.groups < 1:
        return "환자 ID를 가리키는 묶음이 없습니다 — (?P<id>\\d+) 처럼 적으세요"
    return ""


def window_texts(match: str, *, controls: bool = True, limit: int = 400) -> list[tuple[str, tuple, list[str]]]:
    """The visible top-level windows whose title contains ``match`` (any case; "": every window with a
    title): ``(title, (left, top, width, height), [texts of its controls])``. Windows only — elsewhere []."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    WM_GETTEXT, WM_GETTEXTLENGTH, SMTO_ABORTIFHUNG = 0x000D, 0x000E, 0x0002
    send = user32.SendMessageTimeoutW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
                     ctypes.POINTER(ctypes.c_size_t)]
    send.restype = ctypes.c_void_p

    def text_of(hwnd) -> str:                 # (a control of another program: asked, with a time limit)
        n = ctypes.c_size_t(0)
        if not send(hwnd, WM_GETTEXTLENGTH, 0, None, SMTO_ABORTIFHUNG, 150, ctypes.byref(n)) or not n.value:
            return ""
        size = min(int(n.value), 2000) + 1
        buf = ctypes.create_unicode_buffer(size)
        got = ctypes.c_size_t(0)
        if not send(hwnd, WM_GETTEXT, size, ctypes.cast(buf, ctypes.c_void_p), SMTO_ABORTIFHUNG, 150,
                    ctypes.byref(got)):
            return ""
        return buf.value.strip()

    def title_of(hwnd) -> str:
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value.strip()

    want = match.strip().lower()
    tops: list = []

    def on_top(hwnd, _l):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            title = title_of(hwnd)
            if title and want in title.lower():
                tops.append((hwnd, title))
        return True

    user32.EnumWindows(proc(on_top), 0)
    out = []
    for hwnd, title in tops:
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        texts: list[str] = []
        if controls:
            def on_child(child, _l):
                if len(texts) >= limit:
                    return False
                if user32.IsWindowVisible(child):
                    t = text_of(child)
                    if t and len(t) <= 200:
                        texts.append(t)
                return True

            user32.EnumChildWindows(hwnd, proc(on_child), 0)
        out.append((title, (r.left, r.top, r.right - r.left, r.bottom - r.top), texts))
    return out


# Windows 10 / 11's own OCR (Windows.Media.Ocr), asked through Windows PowerShell — nothing to install,
# nothing leaves the computer. The language: the user's (한국어 Windows: Korean and the digits).
_OCR_PS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $null = $task.Wait(15000)
    $task.Result
}
$engine = $null
foreach ($tag in @(__LANGS__)) {
    try {
        $lang = New-Object Windows.Globalization.Language($tag)
        if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {
            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
            if ($engine) { break }
        }
    } catch {}
}
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if (-not $engine) { [Console]::Error.WriteLine('NO_OCR_LANGUAGE'); exit 3 }
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($args[0])) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
foreach ($line in $result.Lines) { [Console]::Out.WriteLine($line.Text) }
$stream.Dispose()
"""


class OcrError(RuntimeError):
    pass


def ocr_image(path: str | Path, langs: tuple[str, ...] = ("ko", "en-US"), timeout: float = 25.0) -> str:
    """The text Windows' OCR reads in the picture file ``path`` (a PNG), a line of the picture a line.
    :class:`OcrError` says why it could not (not Windows · no OCR language installed · …)."""
    if sys.platform != "win32":
        raise OcrError("화면 글자 인식(OCR)은 Windows 10 / 11에서만 됩니다")
    script = _OCR_PS.replace("__LANGS__", ", ".join(f"'{t}'" for t in langs))
    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
             f"& {{ {script} }} '{str(Path(path).resolve())}'"],
            capture_output=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OcrError(f"Windows 글자 인식을 실행하지 못했습니다: {exc}") from exc
    err = done.stderr.decode("utf-8", errors="replace")
    if done.returncode == 3 or "NO_OCR_LANGUAGE" in err:
        raise OcrError("Windows에 글자 인식(OCR) 언어가 없습니다 — Windows 설정 → 시간 및 언어 → 언어에서 "
                       "한국어의 「광학 문자 인식」을 설치하세요")
    if done.returncode != 0:
        raise OcrError("Windows 글자 인식이 실패했습니다: " + (err.strip().splitlines() or ["알 수 없는 오류"])[-1][:200])
    text = done.stdout.decode("utf-8", errors="replace")
    # Korean OCR puts a space between every letter of a word: "홍 길 동" → "홍길동" (digits likewise)
    text = re.sub(r"(?<=[가-힣]) (?=[가-힣])", "", text)
    return re.sub(r"(?<=\d) (?=\d)", "", text)


# -- fundusviewer:// --------------------------------------------------------------------------------------
def launch_command() -> list[str]:
    """How this program is started: the exe, or ``python run_viewer.py`` from the source."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "run_viewer.py")]


def register_url_scheme(remove: bool = False) -> None:
    """``fundusviewer://…`` opens this program (for this Windows user: HKCU\\Software\\Classes — no
    administrator needed). ``remove``: taken away again. OSError when the registry cannot be written."""
    if sys.platform != "win32":
        raise OSError("fundusviewer:// 주소 등록은 Windows에서만 됩니다")
    import winreg

    base = rf"Software\Classes\{URL_SCHEME}"
    if remove:
        for sub in (rf"{base}\shell\open\command", rf"{base}\shell\open", rf"{base}\shell", base):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except FileNotFoundError:
                pass
        return
    command = " ".join(f'"{part}"' for part in launch_command()) + ' "%1"'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as k:
        winreg.SetValueEx(k, None, 0, winreg.REG_SZ, "URL:Fundus Viewer")
        winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\shell\open\command") as k:
        winreg.SetValueEx(k, None, 0, winreg.REG_SZ, command)


def url_scheme_registered() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{URL_SCHEME}\shell\open\command") as k:
            value, _ = winreg.QueryValueEx(k, None)
    except OSError:
        return False
    return launch_command()[-1].lower() in str(value).lower()
