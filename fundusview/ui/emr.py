"""EMR 연동 (emrlink.py) in the running viewer: the ways a patient arrives from the hospital's EMR.

:class:`EmrLink` listens — for another start of the program handing its patient over (one
instance), on ``http://127.0.0.1:<port>/open?id=…`` (a web EMR), in a folder the EMR writes a
patient file to, and on the EMR's window (its texts, or a part of the screen read by OCR) — and
says ``received(fields, source)``; the main window registers and opens that patient
(``MainWindow.receive_patient``).
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from urllib.parse import parse_qsl, urlsplit
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtNetwork import QHostAddress, QTcpServer
from PySide6.QtWidgets import QDialog

from .. import emrlink
from .. import APP_TITLE
from ..config import config_dir

SCREEN_MODES = (("off", "쓰지 않음"),
                ("text", "창의 글자 읽기 — EMR 창의 제목과 칸에 적힌 글자를 그대로 (정확함)"),
                ("ocr", "화면 캡처 + 글자 인식(OCR) — 지정한 화면 영역을 Windows가 읽음 (시험 기능)"))
SOURCES = {"args": "실행 인자", "url": "URL", "http": "로컬 주소", "file": "환자 파일", "screen": "EMR 화면"}


def instance_file() -> Path:
    """Where the running viewer of this settings folder says how to reach it (a --home of its own:
    its own): the port it listens on (127.0.0.1 only) and a key made at its start."""
    return config_dir() / "instance.json"


def send_to_running(fields: dict | None, timeout: float = 3.0) -> bool:
    """Hand ``fields`` (None: just "come to the front") to the viewer already running; False when
    none is — this start is the viewer then."""
    import urllib.error
    import urllib.parse
    import urllib.request

    try:
        where = json.loads(instance_file().read_text(encoding="utf-8"))
        port, key = int(where["port"]), str(where["key"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    query = urllib.parse.urlencode({"key": key, **(fields or {})})
    url = f"http://127.0.0.1:{port}/{'open' if fields else 'raise'}?{query}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # (never through a proxy)
    try:
        with opener.open(url, timeout=timeout) as r:
            answer = json.loads(r.read() or b"{}")
    except (OSError, ValueError, urllib.error.URLError):
        return False                                     # (the file of a viewer that is gone)
    return isinstance(answer, dict) and answer.get("ok") is True and answer.get("app") == "FundusViewer"


def _dpr() -> float:
    screen = QGuiApplication.primaryScreen()
    return float(screen.devicePixelRatio()) if screen is not None else 1.0


def rect_of(text) -> list[int]:
    """``settings.emr_rect`` ("x,y,w,h") as four numbers; [] when it is not that."""
    try:
        r = [int(float(v)) for v in str(text or "").split(",")]
    except ValueError:
        return []
    return r if len(r) == 4 else []


def emr_window(settings):
    """The EMR's window (설정 → EMR 연동 → EMR 창 제목): ``(title, (x, y, w, h), texts)`` or None —
    never this program's own window."""
    name = (settings.emr_window or "").strip()
    if not name:
        return None
    for title, rect, texts in emrlink.window_texts(name):
        if APP_TITLE not in title:
            return title, rect, texts
    return None


def screen_rect(settings) -> QRect | None:
    """The part of the screen the OCR reads, in Qt's screen coordinates: ``settings.emr_rect`` is
    kept from the EMR window's corner (so the window may be moved) when that window is known."""
    r = rect_of(settings.emr_rect)
    if len(r) != 4 or r[2] < 8 or r[3] < 8:
        return None
    x, y = int(r[0]), int(r[1])
    win = emr_window(settings)
    if (settings.emr_window or "").strip():
        if win is None:
            return None
        k = _dpr()
        x, y = x + round(win[1][0] / k), y + round(win[1][1] / k)
    return QRect(x, y, int(r[2]), int(r[3]))


def grab(rect: QRect):
    """The pixels of ``rect`` of the screen (a QImage), enlarged for the OCR when the letters are small."""
    screen = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
    if screen is None:
        return None
    geo = screen.geometry()
    pix = screen.grabWindow(0, rect.x() - geo.x(), rect.y() - geo.y(), rect.width(), rect.height())
    img = pix.toImage()
    if img.isNull():
        return None
    if img.height() < 400:                               # (Windows' OCR misses letters under ~20 px)
        k = 3 if img.height() < 120 else 2
        img = img.scaled(img.width() * k, img.height() * k, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return img


def ocr_qimage(img) -> str:
    """The text of a QImage by Windows' OCR; the picture is on disk only while it is read."""
    fd, path = tempfile.mkstemp(suffix=".png", prefix="fv_emr_")
    os.close(fd)
    try:
        if not img.save(path, "PNG"):
            raise emrlink.OcrError("화면 그림을 저장하지 못했습니다")
        return emrlink.ocr_image(path)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def read_screen(settings) -> tuple[dict | None, str]:
    """Read the EMR's screen now, as 설정 → EMR 연동 says: ``(fields or None, the text read — or why
    nothing was)``. Blocks while the OCR works (a second or two)."""
    mode = settings.emr_screen
    if mode == "text":
        win = emr_window(settings)
        if win is None:
            return None, ("EMR 창을 찾지 못했습니다 — 설정 → EMR 연동의 「EMR 창 제목」을 확인하세요"
                          if (settings.emr_window or "").strip() else "설정 → EMR 연동에 「EMR 창 제목」을 적으세요")
        text = "\n".join([win[0], *win[2]])
    elif mode == "ocr":
        rect = screen_rect(settings)
        if rect is None:
            return None, "읽을 화면 영역이 없습니다 — 설정 → EMR 연동 → [영역 지정]으로 정하세요 (EMR 창이 떠 있어야 합니다)"
        img = grab(rect)
        if img is None:
            return None, "화면을 캡처하지 못했습니다"
        try:
            text = ocr_qimage(img)
        except emrlink.OcrError as exc:
            return None, str(exc)
    else:
        return None, "화면 읽기가 꺼져 있습니다 — 설정 → EMR 연동 → 화면 읽기"
    return emrlink.parse_screen(text, settings.emr_pattern), text


class RegionPicker(QDialog):
    """[영역 지정]: a picture of the screen, dimmed; the rectangle dragged on it is the part the OCR reads."""

    def __init__(self, screen, shot, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Dialog)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._shot, self._a, self._b = shot, None, None
        self.rect_picked: QRect | None = None            # in screen coordinates
        self._origin = screen.geometry().topLeft()
        self.setGeometry(screen.geometry())

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.drawPixmap(self.rect(), self._shot)
        p.fillRect(self.rect(), QColor(0, 0, 0, 120))
        r = self._rect()
        if r is not None:
            p.drawPixmap(r, self._shot, QRect(r.topLeft() * self._shot.devicePixelRatio(),
                                              r.size() * self._shot.devicePixelRatio()))
            p.setPen(QPen(QColor("#4da3ff"), 2))
            p.drawRect(r)
        p.setPen(QColor("white"))
        f = p.font()
        f.setPixelSize(18)
        f.setBold(True)
        p.setFont(f)
        p.drawText(self.rect().adjusted(0, 24, 0, 0), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                   "EMR 화면에서 환자 번호 · 이름이 나오는 곳을 마우스로 끌어 네모로 지정하세요   (Esc: 취소)")

    def _rect(self) -> QRect | None:
        if self._a is None or self._b is None:
            return None
        return QRect(self._a, self._b).normalized()

    def mousePressEvent(self, e) -> None:
        self._a = self._b = e.position().toPoint()
        self.update()

    def mouseMoveEvent(self, e) -> None:
        if self._a is not None:
            self._b = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, _e) -> None:
        r = self._rect()
        if r is not None and r.width() >= 8 and r.height() >= 8:
            self.rect_picked = r.translated(self._origin)
            self.accept()
        else:
            self._a = self._b = None
            self.update()


def pick_region(settings, hide: list) -> list | None:
    """Let the user drag the part of the screen to read; ``hide``: this program's windows, made
    see-through meanwhile so the EMR under them is in the picture. Returns ``settings.emr_rect``'s
    form — from the EMR window's corner when that window is known — or None (cancelled)."""
    for w in hide:
        w.setWindowOpacity(0.0)
    QGuiApplication.processEvents()
    time.sleep(0.35)                                     # (Windows fades a window out)
    win = emr_window(settings)
    k = _dpr()
    corner = QPoint(round(win[1][0] / k), round(win[1][1] / k)) if win is not None else None
    screen = (QGuiApplication.screenAt(corner + QPoint(40, 40)) if corner is not None else None) \
        or QGuiApplication.primaryScreen()
    shot = screen.grabWindow(0)
    for w in hide:
        w.setWindowOpacity(1.0)
    dlg = RegionPicker(screen, shot)
    if not dlg.exec() or dlg.rect_picked is None:
        return None
    r = dlg.rect_picked
    if corner is not None and (settings.emr_window or "").strip():
        r = r.translated(-corner)
    return [r.x(), r.y(), r.width(), r.height()]


class EmrLink(QObject):
    received = Signal(dict, str)          # the patient's fields (emrlink.patient_fields) · where from (SOURCES)
    raised = Signal()                     # another start of the program without a patient: come to the front
    note = Signal(str)                    # something to say on the status line

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self._local: QTcpServer | None = None     # (later starts of the program: listen_instance)
        self._inst_key = ""
        self._http: QTcpServer | None = None
        self._http_port = 0
        self._folder, self._seen, self._fresh = "", {}, {}
        self._folder_timer = QTimer(self, interval=1000, timeout=self._scan_folder)
        self._screen_timer = QTimer(self, interval=2000, timeout=self._watch_screen)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="emr-ocr")
        self._ocr = None                  # the OCR at work (a Future)
        self._last_seen = self._last_sent = None
        self._said = ""

    # -- one instance ------------------------------------------------------------------------------------
    def listen_instance(self) -> bool:
        """This viewer takes the patients later starts of the program are given (send_to_running): on a
        port of its own on 127.0.0.1, said with a key in instance_file()."""
        import secrets

        server = QTcpServer(self)
        if not server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0):
            server.deleteLater()
            return False
        self._inst_key = secrets.token_hex(16)
        server.newConnection.connect(lambda: self._on_http(server, self._inst_key))
        self._local = server
        try:
            path = instance_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"port": server.serverPort(), "key": self._inst_key, "pid": os.getpid()}),
                            encoding="utf-8")
        except OSError:
            server.close()
            self._local = None
            return False
        return True

    # -- settings ----------------------------------------------------------------------------------------
    def apply(self) -> None:
        """Listen as the settings say now (at start and after 설정)."""
        s = self.settings
        port = int(s.emr_http_port or 0)
        if port != self._http_port or (port and self._http is None):
            if self._http is not None:
                self._http.close()
                self._http.deleteLater()
                self._http = None
            self._http_port = port
            if port:
                self._http = QTcpServer(self)
                self._http.newConnection.connect(lambda: self._on_http(self._http))
                if not self._http.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), port):
                    self.note.emit(f"EMR 연동: 로컬 주소 127.0.0.1:{port}을 열지 못했습니다 — "
                                   f"{self._http.errorString()} (다른 포트 번호로 바꾸세요)")
                    self._http.deleteLater()
                    self._http = None
        folder = (s.emr_folder or "").strip()
        if folder != self._folder:
            self._folder = folder
            self._seen, self._fresh = self._listing(), {}     # what is in it already is not a new patient
        self._folder_timer.start() if folder else self._folder_timer.stop()
        auto = s.emr_screen in ("text", "ocr") and bool(s.emr_auto)
        if not auto:
            self._last_seen = None
        self._screen_timer.start() if auto else self._screen_timer.stop()

    def stop(self) -> None:
        self._folder_timer.stop()
        self._screen_timer.stop()
        if self._local is not None:
            try:
                instance_file().unlink()
            except OSError:
                pass
        for server in (self._local, self._http):
            if server is not None:
                server.close()
        self._local = self._http = None
        self._pool.shutdown(wait=False, cancel_futures=True)

    # -- http://127.0.0.1:port/open?id=… -----------------------------------------------------------------
    def _on_http(self, server, key: str | None = None) -> None:
        while server is not None and server.hasPendingConnections():
            sock = server.nextPendingConnection()
            buf = bytearray()
            sock.readyRead.connect(lambda sock=sock, buf=buf: self._http_read(sock, buf, key))
            sock.disconnected.connect(sock.deleteLater)
            QTimer.singleShot(5000, sock, sock.abort)     # (a connection that says nothing)

    def _http_read(self, sock, buf: bytearray, key: str | None = None) -> None:
        buf.extend(bytes(sock.readAll()))
        if len(buf) > 65536:
            sock.abort()
            return
        head, sep, body = bytes(buf).partition(b"\r\n\r\n")
        if not sep:
            return
        lines = head.decode("utf-8", errors="replace").split("\r\n")
        try:
            method, target, _ = lines[0].split(" ", 2)
        except ValueError:
            sock.abort()
            return
        length = 0
        for ln in lines[1:]:
            k, _, v = ln.partition(":")
            if k.strip().lower() == "content-length" and v.strip().isdigit():
                length = int(v.strip())
        if len(body) < length:
            return
        status, answer = self.answer_http(method, target, body[:length], key)
        data = json.dumps(answer, ensure_ascii=False).encode("utf-8")
        sock.write((f"HTTP/1.1 {status}\r\nContent-Type: application/json; charset=utf-8\r\n"
                    f"Content-Length: {len(data)}\r\nAccess-Control-Allow-Origin: *\r\n"
                    "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\nAccess-Control-Allow-Headers: *\r\n"
                    "Access-Control-Allow-Private-Network: true\r\nCache-Control: no-store\r\n"
                    "Connection: close\r\n\r\n").encode("ascii") + data)
        sock.disconnectFromHost()

    def answer_http(self, method: str, target: str, body: bytes = b"", key: str | None = None) -> tuple[str, dict]:
        """What a request is answered with; a patient in it is ``received``. The address only opens
        a patient here — nothing of the library is given out through it. ``key``: the request must
        carry it (a later start of this program, on the port of listen_instance)."""
        path = target.split("?", 1)[0].rstrip("/").lower()
        if method == "OPTIONS":
            return "204 No Content", {}
        if key is not None and dict(parse_qsl(urlsplit(target).query)).get("key") != key:
            return "403 Forbidden", {"ok": False}
        if path in ("", "/ping"):
            return "200 OK", {"ok": True, "app": "FundusViewer"}
        if path == "/raise" and key is not None:
            QTimer.singleShot(0, self.raised.emit)
            return "200 OK", {"ok": True, "app": "FundusViewer"}
        if path not in ("/open", "/patient") or method not in ("GET", "POST"):
            return "404 Not Found", {"ok": False, "error": "use /open?id=<patient id>&name=…&birth=…&sex=…"}
        fields = emrlink.parse_url(target)
        if fields is None and body:
            fields = emrlink.parse_text(emrlink.decode(body))
        if fields is None:
            return "400 Bad Request", {"ok": False, "error": "no patient id (id=…)"}
        source = "http" if key is None else "args"
        QTimer.singleShot(0, lambda: self.received.emit(fields, source))
        return "200 OK", {"ok": True, "app": "FundusViewer", **fields}

    # -- 환자 파일 ---------------------------------------------------------------------------------------
    def _listing(self) -> dict:
        out = {}
        try:
            with os.scandir(self._folder) as it:
                for e in it:
                    if e.is_file() and e.name.lower().endswith(emrlink.FILE_SUFFIXES):
                        st = e.stat()
                        out[e.name] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
        return out

    def _scan_folder(self) -> None:
        """A file that is new or written again — and as it was a second ago (written to its end) — is a
        patient; the newest of several is the one opened."""
        if not self._folder:
            return
        now = self._listing()
        ready = [name for name, stamp in now.items()
                 if stamp != self._seen.get(name) and self._fresh.get(name) == stamp]
        self._fresh = {name: stamp for name, stamp in now.items() if stamp != self._seen.get(name)}
        self._seen = {name: stamp for name, stamp in self._seen.items() if name in now}
        for name in sorted(ready, key=lambda n: now[n][0]):
            self._seen[name] = now[name]
            self._fresh.pop(name, None)
            fields = emrlink.read_file(Path(self._folder) / name)
            if fields:
                self.received.emit(fields, "file")
            else:
                self.note.emit(f"EMR 연동: 환자 파일 {name}에서 환자 ID를 찾지 못했습니다")

    # -- 화면 읽기 ---------------------------------------------------------------------------------------
    def _watch_screen(self) -> None:
        """Every two seconds: the patient on the EMR's screen. One that is read the same twice running,
        and is not the one handed over last, is ``received``."""
        s = self.settings
        if s.emr_screen == "text":
            win = emr_window(s)
            self._seen_on_screen(emrlink.parse_screen("\n".join([win[0], *win[2]]), s.emr_pattern)
                                 if win is not None else None)
            return
        if self._ocr is not None:
            if not self._ocr.done():
                return
            job, self._ocr = self._ocr, None
            try:
                self._seen_on_screen(emrlink.parse_screen(job.result(), s.emr_pattern))
            except emrlink.OcrError as exc:
                if str(exc) != self._said:                # (said once, not every two seconds)
                    self._said = str(exc)
                    self.note.emit(f"EMR 연동: {exc}")
            except Exception:                             # noqa: BLE001 — a reading that failed is no patient
                pass
            return
        rect = screen_rect(s)
        img = grab(rect) if rect is not None else None
        if img is None:
            self._last_seen = None
            return
        self._ocr = self._pool.submit(ocr_qimage, img.copy())

    def _seen_on_screen(self, fields: dict | None) -> None:
        key = fields["patient_id"] if fields else None
        again, self._last_seen = key is not None and key == self._last_seen, key
        if again and key != self._last_sent:
            self._last_sent = key
            self.received.emit(fields, "screen")

    def forget_screen(self) -> None:
        """The same patient may be handed over again (the viewer went to another one meanwhile)."""
        self._last_sent = None
