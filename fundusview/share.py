"""Sharing one library between several computers (설정 → 공유).

One computer — the **server** — opens the database and stores the photos, as before. It also
answers the other computers over the local network (HTTP):

* the same viewer on another PC, set to **서버에 연결** (:class:`RemoteDatabase` in place of
  :class:`~fundusview.db.Database`): every view and tool works, the photos are fetched once and
  kept in a local cache, and whatever is edited (환자 정보, 메모, 황반·유두 표시, 몽타주 …) is
  stored on the server;
* a web browser (``http://<server>:<port>/``): the patient list and the photos, with the notes.

Only the server ever opens the SQLite file, so the database cannot be damaged by two computers
writing to a shared folder at once (SQLite on a network share is not safe, WAL even less).

The connection is plain HTTP guarded by one shared password (접속 암호): meant for the network
inside the clinic, not for the internet.
"""
from __future__ import annotations

import gzip
import hashlib
import hmac
import http.client
import io
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import threading
import time
import uuid
import zlib
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import APP_NAME, __version__, edits, fundus_icons, webtools
from .config import Settings, WatchFolder, config_dir
from .importer import ImportResult
from .models import ExtractedMeta, PatientAssign
from .webapi import WebService

DEFAULT_PORT = 8765
DISCOVERY_PORT = 8766            # UDP: "is there a server?" (서버 찾기, :func:`discover`)
MODE_OFF, MODE_SERVER, MODE_CLIENT = "off", "server", "client"

# Database methods another computer may call, and which of them change something.
READS = ("get_patient", "find_patient", "list_patients", "count_patients", "get_image", "image_by_sha",
         "images_for_patient", "count_unassigned", "unassigned_summary", "recent_logs", "patients_named",
         "patients_examined", "order_for", "list_trash", "count_trash", "list_activity")
WRITES = ("upsert_patient", "update_patient", "delete_patient", "merge_patients", "update_image",
          "delete_image", "log", "save_order", "trash_images", "trash_patient", "restore_trash", "purge_trash",
          "move_images", "add_activity")
# Where the files are is the server's own business: another computer never sets a path.
PATH_COLUMNS = ("file_path", "display_path", "thumb_path", "original_path", "sha256")
FILE_KINDS = {"file": "file_path", "display": "display_path", "thumb": "thumb_path"}
CACHE_LIMIT = 4 * 1024 ** 3      # the client's photo cache: the oldest files go beyond this
WEB_DIR = Path(__file__).with_name("web")       # the page a web browser gets (index.html, app.js, app.css)
WEB_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
             ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
             ".jpg": "image/jpeg", ".json": "application/json; charset=utf-8", ".woff2": "font/woff2"}


def token_for(key: str) -> str:
    """What is sent in place of the password (a header must be ASCII; the password may be Korean)."""
    return hashlib.sha256(("fundusview:" + (key or "")).encode("utf-8")).hexdigest()


def new_key() -> str:
    """A password for a server that was given none: six digits, easy to read out."""
    return f"{secrets.randbelow(900000) + 100000}"


def lan_address() -> str:
    """This computer's address on the local network (what the other computers type in)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))        # nothing is sent: it only picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def normalize_url(text: str) -> str:
    """``192.168.0.10`` / ``192.168.0.10:8765`` / ``http://…/`` → ``http://192.168.0.10:8765``."""
    text = (text or "").strip().rstrip("/")
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    try:
        parts = urlsplit(text)
        host, port = parts.hostname or "", parts.port
    except ValueError:                           # "host:abc", a port over 65535, "[::1" …
        return ""
    if not host or host in ("http", "https"):
        return ""
    return f"http://{host}:{port or DEFAULT_PORT}"


# -----------------------------------------------------------------------------------------
# 서버 찾기: a viewer asks the local network "is there a server?" (UDP broadcast); every server
# answers with its number, its computer's name and its port — never the password, nothing of the
# library. The answer's sender is the server's address. A viewer keeps its server's number and,
# when the server stops answering at its address (the router gave it another one), asks for that
# number and follows it (:meth:`RemoteDatabase.relocate`).
# -----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Found:
    """A server that answered :func:`discover`."""
    id: str
    name: str                 # its computer's name
    host: str                 # the address it answered from
    port: int                 # its HTTP port (설정 → 공유 → 포트)
    version: str = ""

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"


def new_server_id() -> str:
    return secrets.token_hex(4).upper()


def _broadcast_targets() -> list[str]:
    """Where "is there a server?" goes: everyone on the local network, each network of a computer on
    more than one (a guess: its /24, x.y.z.255 — a router's usual network), and this computer itself."""
    own = {lan_address()}
    try:
        own.update(a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    out = ["255.255.255.255"]
    for ip in sorted(own):
        parts = ip.split(".")
        if len(parts) == 4 and not ip.startswith(("127.", "169.254.", "0.")):
            out.append(".".join(parts[:3] + ["255"]))
    return out + ["127.0.0.1"]


def _found(data: bytes, host: str) -> Found | None:
    """A server's answer — or None for anything else that came to the port."""
    try:
        r = json.loads(data.decode("utf-8"))
        port = int(r.get("port"))
    except (ValueError, UnicodeDecodeError, TypeError, AttributeError):
        return None
    if (not isinstance(r, dict) or r.get("app") != APP_NAME or r.get("a") != "here"
            or not isinstance(r.get("id"), str) or not r["id"] or not 0 < port < 65536):
        return None
    return Found(r["id"][:32], str(r.get("name") or host)[:64], host, port, str(r.get("version") or "")[:24])


def discover(timeout: float = 1.2, want: str = "", *, port: int | None = None,
             targets: list[str] | None = None) -> list[Found]:
    """The servers that answer on this computer's local network(s) within ``timeout`` seconds, by
    name; ``want``: only the server with that number (it answers, the others keep quiet), and no
    waiting once it has. Never raises: a computer without a network finds nothing."""
    query = json.dumps({"app": APP_NAME, "q": "find", "id": want}).encode("utf-8")
    port = DISCOVERY_PORT if port is None else port
    found: dict[str, Found] = {}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return []
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.bind(("", 0))
        for target in targets or _broadcast_targets():
            try:
                s.sendto(query, (target, port))
            except OSError:                      # a network that is not there (cable out, Wi-Fi off)
                pass
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            s.settimeout(left)
            try:
                data, (host, _) = s.recvfrom(2048)
            except socket.timeout:
                break
            except OSError:                      # Windows: "port unreachable" of an earlier datagram
                time.sleep(0.01)
                continue
            f = _found(data, host)
            if f is None or (want and f.id != want):
                continue
            if f.id not in found or found[f.id].host.startswith("127."):
                found[f.id] = f                  # (the same server by the network rather than by loopback)
            if want:
                break
    except OSError:
        pass
    finally:
        s.close()
    return sorted(found.values(), key=lambda f: (f.name.lower(), f.host))


class _Beacon:
    """The server's side of 서버 찾기: answers "is there a server?" on the UDP port."""

    def __init__(self, server: "ShareServer", port: int):
        self.server = server
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind(("", port))
        except OSError:
            self.sock.close()
            raise
        self.sock.settimeout(0.5)
        self.port = self.sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="fundus-beacon", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)
        self.sock.close()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data, sender = self.sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:                      # closed, or Windows' "port unreachable" of an answer
                if self._stop.is_set():
                    break
                time.sleep(0.05)
                continue
            try:
                q = json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if not isinstance(q, dict) or q.get("app") != APP_NAME or q.get("q") != "find":
                continue
            if q.get("id") and q.get("id") != self.server.id:
                continue                         # asked for another server
            answer = {"app": APP_NAME, "a": "here", "id": self.server.id, "name": self.server.name,
                      "port": self.server.port, "version": __version__}
            try:
                self.sock.sendto(json.dumps(answer, ensure_ascii=False).encode("utf-8"), sender)
            except OSError:
                pass


def _reply(data: bytes) -> dict:
    """A server's answer: a JSON object. Anything else at that address (a router's page, a proxy,
    another program) is not this program's server — said so, not a JSONDecodeError."""
    try:
        reply = json.loads(data)
    except ValueError:
        reply = None
    if not isinstance(reply, dict):
        raise ShareError("이 주소는 안저 사진 뷰어 서버가 아닙니다")
    return reply


def _row(row) -> dict | None:
    return None if row is None else {k: row[k] for k in row.keys()}


def _jsonable(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if hasattr(value, "keys"):                   # sqlite3.Row
        return _row(value)
    if hasattr(value, "item"):                   # numpy scalar
        return value.item()
    return str(value)


# =========================================================================================
# server
# =========================================================================================
class ShareServer:
    """Answers the other computers. ``on_change`` is called (on a server thread) after another
    computer changed something, so the server's own window can show it."""

    def __init__(self, db, settings: Settings, importer=None, *, port: int | None = None,
                 key: str | None = None, on_change: Callable[[], None] | None = None,
                 discovery: int | bool | None = None):
        """``discovery``: the UDP port 서버 찾기 is answered on — by default :data:`DISCOVERY_PORT` for the
        server of the settings' port, none for any other (``port`` given: a test); ``False``: none.
        """
        from .importer import Importer

        self.db = db
        self.settings = settings
        self.importer = importer or Importer(db, settings)
        self.key = settings.share_key if key is None else key
        self.on_change = on_change or (lambda: None)
        # what the web page's tools may ask of the program running the server (its window, or --serve):
        # "settings" (설정 changed on a web page: apply them), "scan" (감시 폴더 지금 검사) … (webtools)
        self.hooks: dict[str, Callable] = {}
        self.boot = uuid.uuid4().hex[:8]
        if not settings.share_id:                # made once, kept with the settings (the caller saves them)
            settings.share_id = new_server_id()
        self.id = settings.share_id
        self.name = socket.gethostname() or "server"
        if discovery is None:
            discovery = DISCOVERY_PORT if port is None else False
        self._discovery = discovery
        self.beacon: _Beacon | None = None
        self._import_lock = threading.Lock()
        self._kept: dict = {}                    # kept_json: key -> (revision, body, tag, gzipped body)
        self._kept_lock = threading.Lock()
        self.web = WebService(db, settings, self.importer)
        server = self

        class Handler(_Handler):
            share = server

        self.httpd = _HTTPServer(("0.0.0.0", settings.share_port if port is None else port), Handler)
        self.port = self.httpd.server_address[1]
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> str:
        return f"http://{lan_address()}:{self.port}"

    @property
    def discovery_port(self) -> int | None:
        """The UDP port 서버 찾기 is answered on; None: not answered (off, or the port was taken)."""
        return self.beacon.port if self.beacon is not None else None

    def _start_beacon(self) -> None:
        if self._discovery is False or self.beacon is not None:
            return
        try:
            self.beacon = _Beacon(self, int(self._discovery))
        except OSError:                          # the port is taken (another server on this computer)
            self.beacon = None
            return
        self.beacon.start()

    def _stop_beacon(self) -> None:
        beacon, self.beacon = self.beacon, None
        if beacon is not None:
            beacon.stop()

    def start(self) -> None:
        self._start_beacon()
        self._thread = threading.Thread(target=self.httpd.serve_forever, name="fundus-share", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_beacon()
        thread, self._thread = self._thread, None
        if thread is None:                       # not started, or stopped already
            return
        self.httpd.shutdown()
        self.httpd.server_close()
        thread.join(timeout=3)
        self.web.close()

    def serve_forever(self) -> None:
        self._start_beacon()
        try:
            self.httpd.serve_forever()
        finally:
            self._stop_beacon()

    def rev(self) -> str:
        return f"{self.boot}:{self.db.revision()}"

    # -- what the handler calls ---------------------------------------------------------------
    def kept_json(self, key: tuple, make: Callable[[], object]) -> tuple[bytes, str, bytes | None]:
        """A JSON answer that is the same for every computer until the library changes, made once per change:
        ``(body, tag, gzipped body or None)``. 환자 목록 — thousands of patients, the database busy for 40 ms
        and nearly 1 MB — is asked again by every browser after every change anywhere (their 4-second look at
        /api/rev): with eight browsers each change kept the database from everyone else for a third of a
        second (0.13.79). The tag is the answer's own, so a change elsewhere (a pin) is "the one you have"."""
        # the answer kept: given at once, without the lock. Before 0.13.86 every browser took the lock first and
        # then waited for the database (for its revision) while holding it — with the database busy for other
        # browsers (photos, exams) the requests for 환자 목록 queued one behind the other: with 100 browsers a
        # page waited 3 s for the list, up to 12 s (극한 테스트)
        rev = self.rev()
        hit = self._kept.get(key)
        if hit is not None and hit[0] == rev:
            return hit[1], hit[2], hit[3]
        with self._kept_lock:                    # (the browsers asking at the same moment wait for the one making it)
            rev = self.rev()
            hit = self._kept.get(key)
            if hit is not None and hit[0] == rev:
                return hit[1], hit[2], hit[3]
            body = json.dumps(make(), ensure_ascii=False).encode("utf-8")
            tag = f'"{zlib.crc32(body):08x}-{len(body):x}"'
            gz = gzip.compress(body, 5, mtime=0) if len(body) > 4096 else None
            self._kept[key] = (rev, body, tag, gz)
            while len(self._kept) > 8:           # (검사일 기간 searches: a few at most)
                self._kept.pop(next(iter(self._kept)))
            return body, tag, gz

    def call(self, method: str, args: list, kwargs: dict):
        if method not in READS and method not in WRITES:
            raise PermissionError(method)
        if method == "upsert_patient":
            meta = args[0] if args else kwargs
            args, kwargs = [ExtractedMeta(**{k: meta.get(k) for k in ("patient_id", "name", "birth_date", "sex")})], {}
        elif method == "update_image":
            kwargs = {k: v for k, v in kwargs.items() if k not in PATH_COLUMNS}
        return _jsonable(getattr(self.db, method)(*args, **kwargs))

    def file_of(self, image_id: int, kind: str) -> Path | None:
        """A file of a photo in the database — the only files that are ever sent."""
        row = self.db.get_image(image_id)
        if row is None:
            return None
        if kind == "view":                       # what a browser can show
            path = row["display_path"] or row["file_path"]
        else:
            path = row[FILE_KINDS[kind]]
        if (not path or not os.path.isfile(path)) and kind in ("file", "view"):
            path = row["original_path"]
        return Path(path) if path and os.path.isfile(path) else None

    def add_derived(self, info: dict, data: bytes) -> int:
        import numpy as np
        from PIL import Image

        row = self.db.get_image(int(info["row_id"]))
        if row is None:
            raise LookupError("image")
        with Image.open(io.BytesIO(data)) as img:
            rgb = np.asarray(img.convert("RGB"))
        fields = {k: v for k, v in (info.get("fields") or {}).items() if k not in PATH_COLUMNS}
        with self._import_lock:
            return self.importer.add_derived(row, rgb, info.get("note") or "편집 영상",
                                             suffix=info.get("suffix") or "편집",
                                             derived_from=info.get("derived_from"), **fields)

    def import_upload(self, name: str, data: bytes, force: bool = True,
                      assign: PatientAssign | None = None) -> ImportResult:
        """A photo sent by another computer (파일 가져오기 there): imported like a dropped file —
        with ``assign``, the patient confirmed there (사진 가져오기 → 환자 정보 확인)."""
        parts = [p for p in re.split(r"[\\/]+", name) if p not in ("", ".", "..")]
        parts = [re.sub(r'[<>:"|?*\x00-\x1f]', "_", p) for p in parts][-4:] or ["image"]
        root = config_dir() / "uploads" / uuid.uuid4().hex
        path = root.joinpath(*parts)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            with self._import_lock:
                res = self.importer.import_file(path, WatchFolder(path=str(root)), force=force, wait=False,
                                                assign=assign)
        finally:
            shutil.rmtree(root, ignore_errors=True)
        res.path = name
        return res


class _HTTPServer(ThreadingHTTPServer):
    """The sharing server's listening socket.

    ``request_queue_size``: how many connections may wait for the server to take them. Python's default is 5:
    a browser opens 6 connections at once to show a patient's photos, and a page or two more — or several
    computers after a photo came in — went past it. On Windows the next connection was refused, on Linux it was
    tried again only after 1 s, then 3 s (a limit test, 0.13.80: 17 of 48 connections made at once waited
    more than a second, 96 at once up to 4.3 s). A waiting connection takes no thread until it is taken."""
    request_queue_size = 128
    daemon_threads = True


def _assign_of(text: str) -> PatientAssign | None:
    """The patient sent along with an uploaded photo (JSON), or None."""
    try:
        d = json.loads(text) if text else None
    except ValueError:
        return None
    if not isinstance(d, dict) or not str(d.get("patient_id") or "").strip():
        return None
    return PatientAssign(**{k: (str(d[k]) if d.get(k) not in (None, "") else None)
                            for k in ("patient_id", "name", "birth_date", "sex")})


class _Handler(BaseHTTPRequestHandler):
    share: ShareServer
    protocol_version = "HTTP/1.1"
    server_version = f"{APP_NAME}/{__version__}"
    # An answer goes out as two writes (the headers, then the body). On a kept-open connection the
    # second waited for the other computer's delayed "received" (Nagle): every request took 40 ms
    # (Linux) to 200 ms (Windows) instead of well under one — a patient's 24 thumbnails a second or more.
    disable_nagle_algorithm = True
    # A connection that sends nothing (a browser's kept-open one left idle, a computer that went away mid-request,
    # a request that never ends) is closed after this long. Until 0.13.86 there was no limit: each kept a thread
    # for good (a limit test: 600 silent connections held 600 threads; 30 uploads that stopped half-way, 30).
    timeout = 120
    # A wrong password (or 접속 토큰) is answered only after this long, one at a time: the password is six digits
    # by default and the server checked about 5 000 guesses a second (all of them in three minutes). A right one
    # never waits.
    WRONG_KEY_DELAY = 0.4
    _wrong_key = threading.Lock()

    def log_message(self, *args) -> None:        # no console in the packaged program
        pass

    # -- plumbing -------------------------------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code: int = 200, headers: dict | None = None) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", headers)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n > 0 else b""

    def _authorized(self) -> bool:
        if (known := getattr(self, "_auth", None)) is not None and known[0] is self.headers:
            return known[1]
        want = token_for(self.share.key)
        got = self.headers.get("X-Fundus-Token") or ""
        if not got:
            m = re.search(r"(?:^|;\s*)fvtoken=([0-9a-f]+)", self.headers.get("Cookie") or "")
            got = m.group(1) if m else ""
        ok = hmac.compare_digest(got, want)
        if not ok and got:                       # a guess (none sent: someone who has not logged in yet)
            self._wrong_wait()
        self._auth = (self.headers, ok)          # asked again in the same request: no second wait
        return ok

    def _wrong_wait(self) -> None:
        with _Handler._wrong_key:
            time.sleep(self.WRONG_KEY_DELAY)

    def _guard(self) -> bool:
        if self._authorized():
            return True
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n > 1_000_000:
            # not read: anyone on the network could have the server hold hundreds of megabytes in
            # memory without the password. The connection ends with the answer instead
            self.close_connection = True
        else:
            self._body()                         # keep the connection in step
        self._json({"error": "unauthorized"}, 401)
        return False

    # -- GET ------------------------------------------------------------------------------------
    def do_GET(self) -> None:
        url = urlsplit(self.path)
        path = url.path
        try:
            if path in ("/", "/index.html"):
                self._static("index.html")
            elif path.startswith("/web/"):
                self._static(path[len("/web/"):])
            elif path.startswith("/icon/fundus/"):          # the processing buttons' pictures (no patient's photo)
                self._fundus_icon(path[len("/icon/fundus/"):])
            elif path == "/api/ping":
                auth = self._authorized()
                self._json({"app": APP_NAME, "version": __version__, "auth": auth,
                            "rev": self.share.rev() if auth else "",
                            "id": self.share.id, "name": self.share.name})
            elif path == "/api/rev":
                if self._guard():
                    self._json(self._rev(parse_qs(url.query)))
            elif path.startswith("/api/file/"):
                if self._guard():
                    self._file(path)
            elif path.startswith("/api/") and self._guard():
                self._web_get(path, parse_qs(url.query))
            elif not path.startswith("/api/"):
                self._json({"error": "not found"}, 404)
        except (BrokenPipeError, ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as exc:
            self._fail(exc)

    do_HEAD = do_GET

    def _static(self, name: str) -> None:
        """A file of the web page (``fundusview/web``, a folder in it at most) — only those, by their plain names."""
        if not re.fullmatch(r"([A-Za-z0-9_-]+/)?[A-Za-z0-9_-]+\.(html|js|css|svg|png|jpg|json|woff2)", name):
            self._json({"error": "not found"}, 404)
            return
        f = WEB_DIR / name
        if not f.is_file():
            self._json({"error": "not found"}, 404)
            return
        # the browser asks every time (no-cache: an updated program shows at once) — and is told "the one
        # you have" unless the file changed, instead of being sent the page's 1.6 MB again at every load
        st = f.stat()
        tag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if self.headers.get("If-None-Match") == tag:
            self.send_response(304)
            self.send_header("ETag", tag)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return
        self._send(200, f.read_bytes(), WEB_TYPES[f.suffix], {"Cache-Control": "no-cache", "ETag": tag})

    def _fundus_icon(self, name: str) -> None:
        """A processing button's picture (fundus_icons: the sample photo with the button's effect, as on the
        viewer's toolbar) — the same for everyone, kept by the browser for a day."""
        m = re.fullmatch(r"([a-z]+)\.png", name)
        if not m or m.group(1) not in fundus_icons.NAMES:
            self._json({"error": "not found"}, 404)
            return
        self._send(200, fundus_icons.png(m.group(1)), "image/png", {"Cache-Control": "max-age=86400"})

    def _rev(self, query: dict) -> dict:
        """Has anything changed? With ``after=<photo id>`` (새 영상 자동 표시 of the web page) also the
        newest photo id and the captures added since (newest first, at most 5: more is a bulk import)."""
        out = {"rev": self.share.rev()}
        after = (query.get("after") or [""])[0]
        if re.fullmatch(r"-?\d{1,12}", after):
            db = self.share.db
            out["newest"] = db.newest_image_id()
            out["added"] = ([{k: r[k] for k in ("id", "patient_ref", "exam_date", "laterality")}
                             for r in db.captures_after(int(after))] if int(after) >= 0 else [])
        return out

    def _web_get(self, path: str, query: dict) -> None:
        """What the web page reads besides the database (webapi.WebService)."""
        web = self.share.web
        q = (lambda k, d="": (query.get(k) or [d])[0])
        if m := re.fullmatch(r"/api/photo/(\d+)", path):
            info, changed = web.photo(int(m.group(1)))
            if changed:
                self._changed()
            self._json(info)
        elif m := re.fullmatch(r"/api/(render|levels)/(\d+)", path):
            ops = [o for o in q("ops").split(",") if o]
            args = (int(m.group(2)), q("ch", "rgb"), ops, int(q("max", "0") or 0))
            if m.group(1) == "render":
                # the browser asks again every time (no-cache) and is told "the one you have" while the photo
                # is the same: a photo number given to a new photo (after 삭제) never shows the old picture
                tag = f'"{web.render_tag(*args)}"'
                if self.headers.get("If-None-Match") == tag:
                    self._not_modified(tag)
                    return
            data, size, levels = web.render(*args)
            if m.group(1) == "levels":
                self._json(levels)
            else:
                self._send(200, data, "image/jpeg", {"Cache-Control": "private, no-cache", "ETag": tag,
                                                     "X-Source-Size": f"{size[0]},{size[1]}"})
        elif m := re.fullmatch(r"/api/spots/(\d+)", path):
            self._json(web.spots(int(m.group(1))))           # 의심 부위 (Detail's third pane)
        elif path == "/api/patients":
            start, end = q("start") or None, q("end") or None
            self._json_kept(("patients", start, end), lambda: web.patients(start, end))
        elif m := re.fullmatch(r"/api/exams/(\d+|none)", path):
            self._json(web.exams(None if m.group(1) == "none" else int(m.group(1))))
        elif path == "/api/tool":
            self._json({"areas": webtools.actions()})
        elif m := re.fullmatch(r"/api/tool/([a-z0-9_]+)/([a-z0-9_]+)", path):
            result, changed = webtools.call(web, m.group(1), m.group(2), "GET", query, b"",
                                            self._tool_headers(), self.share)
            if changed:
                self._changed()
            if isinstance(result, webtools.Reply):
                self._send(200, result.data, result.ctype, {"Cache-Control": "no-store", **result.headers})
            else:
                self._json(result)
        else:
            self._json({"error": "not found"}, 404)

    def _json_kept(self, key: tuple, make: Callable[[], object]) -> None:
        """A JSON answer kept while the library is unchanged (:meth:`ShareServer.kept_json`): "the one you have"
        when the browser's copy is the same, else gzipped for a browser that takes it (a tablet on 와이파이:
        nearly 1 MB of 환자 목록 is 70 KB)."""
        body, tag, gz = self.share.kept_json(key, make)
        zipped = gz is not None and "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
        if zipped:
            tag = tag[:-1] + '-gz"'
        head = {"Cache-Control": "private, no-cache", "ETag": tag, "Vary": "Accept-Encoding"}
        asked = [t.strip().removeprefix("W/") for t in (self.headers.get("If-None-Match") or "").split(",")]
        if tag in asked:
            self.send_response(304)
            for k, v in head.items():
                self.send_header(k, v)
            self.end_headers()
            return
        if zipped:
            head["Content-Encoding"] = "gzip"
        self._send(200, gz if zipped else body, "application/json; charset=utf-8", head)

    def _tool_headers(self) -> dict:
        """The request's headers for a web tool, with the address of the computer asking (작업 기록: 컴퓨터) —
        set here, never taken from the request."""
        head = {k: v for k, v in self.headers.items() if k.lower() != "x-fundus-client"}
        head["X-Fundus-Client"] = str(self.client_address[0]) if self.client_address else ""
        return head

    def _changed(self) -> None:
        try:
            self.share.on_change()
        except Exception:
            pass

    def _not_modified(self, tag: str) -> None:
        self.send_response(304)
        self.send_header("ETag", tag)
        self.send_header("Cache-Control", "private, no-cache")
        self.end_headers()

    def _file(self, path: str) -> None:
        m = re.fullmatch(r"/api/file/(\d+)/(file|display|thumb|view)", path)
        f = self.share.file_of(int(m.group(1)), m.group(2)) if m else None
        if f is None:
            self._json({"error": "not found"}, 404)
            return
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        st = f.stat()
        size = st.st_size
        # asked again every time, answered "the one you have" while it is the same file: a photo number is
        # given to the next photo imported after a 삭제 — its URL must never bring back the old picture
        tag = f'"{int(m.group(1)):x}-{zlib.crc32(str(f).encode("utf-8")):08x}-{st.st_mtime_ns:x}-{size:x}"'
        if self.headers.get("If-None-Match") == tag:
            self._not_modified(tag)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "private, no-cache")
        self.send_header("ETag", tag)
        self.end_headers()
        if self.command != "HEAD":
            with open(f, "rb") as fh:
                shutil.copyfileobj(fh, self.wfile, 256 * 1024)

    # -- POST -----------------------------------------------------------------------------------
    def do_POST(self) -> None:
        url = urlsplit(self.path)
        path, query = url.path, parse_qs(url.query)
        try:
            if path == "/api/login":
                req = json.loads(self._body() or b"{}")
                key = req.get("key") if isinstance(req, dict) else None
                if not isinstance(key, str):
                    raise ValueError("key")
                if hmac.compare_digest(token_for(key), token_for(self.share.key)):
                    self._json({"ok": True}, headers={
                        "Set-Cookie": f"fvtoken={token_for(key)}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000"})
                else:
                    self._wrong_wait()
                    self._json({"ok": False}, 401)
                return
            if path == "/api/logout":            # 나가기 on the web page: the browser forgets the password
                self._body()
                self._json({"ok": True}, headers={
                    "Set-Cookie": "fvtoken=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
                return
            if not self._guard():
                return
            before = self.share.rev()
            if path == "/api/db":
                req = json.loads(self._body())
                if not isinstance(req, dict):
                    raise ValueError("request")
                method = req.get("method") or ""
                result = self.share.call(method, req.get("args") or [], req.get("kwargs") or {})
                changed = method in WRITES and method != "log"
            elif path == "/api/derived":
                info = json.loads(unquote(self.headers.get("X-Fundus-Args") or "%7B%7D"))
                result = self.share.add_derived(info, self._body())
                changed = True
            elif path == "/api/import":
                name = (query.get("name") or ["image"])[0]
                res = self.share.import_upload(name, self._body(), (query.get("force") or ["1"])[0] == "1",
                                               _assign_of((query.get("assign") or [""])[0]))
                result = {"status": res.status, "path": res.path, "message": res.message,
                          "image_id": res.image_id, "patient_ref": res.patient_ref}
                changed = res.status == "imported"
            elif path.startswith("/api/upload"):
                result, changed = self._web_upload(path, query)
            elif path.startswith(("/api/photo/", "/api/patient/")):
                result, changed = self._web_post(path)
            elif m := re.fullmatch(r"/api/tool/([a-z0-9_]+)/([a-z0-9_]+)", path):
                result, changed = webtools.call(self.share.web, m.group(1), m.group(2), "POST", query,
                                                self._body(), self._tool_headers(), self.share)
                if isinstance(result, webtools.Reply):       # a picture, a PDF …: as it is
                    if changed:
                        self._changed()
                    self._send(200, result.data, result.ctype, {"Cache-Control": "no-store", **result.headers})
                    return
            else:
                self._body()
                self._json({"error": "not found"}, 404)
                return
            if changed:          # told before the answer goes out: once the other computer has its
                try:             # answer, the server's window already knows (no race with a reply)
                    self.share.on_change()
                except Exception:
                    pass
            self._json({"result": result, "before": before, "rev": self.share.rev()})
        except (BrokenPipeError, ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as exc:
            self._fail(exc)

    def _web_post(self, path: str):
        """A change made on the web page: ``(result, changed)``."""
        web = self.share.web
        req = json.loads(self._body() or b"{}")
        if not isinstance(req, dict):
            raise ValueError("request")
        if m := re.fullmatch(r"/api/photo/(\d+)/(edit|pins|mark|measure)", path):
            iid, what = int(m.group(1)), m.group(2)
            if what == "edit":
                return web.edit_image(iid, req), True
            if what == "pins":
                return web.set_pins(iid, req.get("pins")), True
            if what == "mark":
                return web.mark(iid, str(req.get("what") or ""), req.get("point")), True
            return web.measure(iid, str(req.get("kind") or ""), req.get("points")), False
        if m := re.fullmatch(r"/api/patient/(\d+)/edit", path):
            result = web.edit_patient(int(m.group(1)), req)
            return result, "conflict" not in result
        raise LookupError(path)

    def _web_upload(self, path: str, query: dict):
        """사진 가져오기 from the browser: a photo sent and read (``/api/upload?name=``), then imported with
        the patient confirmed (``/api/upload/<token>/import``) or dropped (``…/drop``)."""
        web = self.share.web
        if path == "/api/upload":
            return web.upload((query.get("name") or ["image"])[0], self._body()), False
        m = re.fullmatch(r"/api/upload/([0-9a-f]{32})/(import|drop)", path)
        if not m:
            raise LookupError(path)
        req = json.loads(self._body() or b"{}")
        if m.group(2) == "drop":
            web.drop_upload(m.group(1))
            return {"ok": True}, False
        result = web.import_upload(m.group(1), req.get("assign") if isinstance(req, dict) else None)
        return result, result["status"] in ("imported", "assigned")

    def _fail(self, exc: Exception) -> None:
        if isinstance(exc, edits.EditError):            # a value the user can correct: said in words
            try:
                self._json({"error": str(exc), "user": True}, 400, {"Connection": "close"})
            except Exception:
                pass
            self.close_connection = True
            return
        # (OverflowError: a number in the address too big for the database — /api/photo/99999999999999999999)
        code = (403 if isinstance(exc, PermissionError) else 404 if isinstance(exc, (LookupError, OverflowError))
                else 400 if isinstance(exc, (ValueError, TypeError)) else 500)
        try:
            self._json({"error": f"{type(exc).__name__}: {exc}"}, code, {"Connection": "close"})
        except Exception:
            pass
        self.close_connection = True


# =========================================================================================
# client
# =========================================================================================
class ShareError(Exception):
    """The server could not be reached, or refused (``unauthorized``: wrong password)."""

    def __init__(self, message: str, unauthorized: bool = False):
        super().__init__(message)
        self.unauthorized = unauthorized


class RemoteRow(dict):
    """A database row that came from the server. Read like ``sqlite3.Row`` (by name or by number);
    the paths of a photo's files are those of the local copies, fetched when first asked for."""

    def __init__(self, data: dict, remote: "RemoteDatabase"):
        super().__init__(data)
        self._remote = remote

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        value = super().__getitem__(key)
        if value and key in FILE_KINDS.values() and "sha256" in self:
            return self._remote.local_file(self, key)
        return value

    def __hash__(self):
        return hash((self.get("id"), len(self)))


class RemoteDatabase:
    """The server's database, with the methods of :class:`~fundusview.db.Database` the viewer uses.

    When the server cannot be reached, reading gives nothing (an empty list, ``None``, 0) and a
    change is not stored; ``on_error`` is told either way, and for the next few seconds nothing
    is tried again, so the window does not hang on one timeout after another.

    ``server_id``: the server's number (설정 → 공유, learned by :meth:`ping`) — :meth:`relocate` finds the
    server by it when the router gave it another address; ``on_moved`` is then told the new one.
    ``prefetch``: the photos captured since the last look (:meth:`changed`) are fetched into the cache
    in the background, so they open at once when someone opens them.
    """
    RETRY_AFTER = 4.0
    PREFETCH_QUEUE = 20

    def __init__(self, url: str, key: str = "", cache_dir: Path | str | None = None,
                 on_error: Callable[[str], None] | None = None, timeout: float = 20.0, *,
                 server_id: str = "", on_moved: Callable[[str], None] | None = None,
                 discovery_port: int | None = None, prefetch: bool = False):
        self.url = normalize_url(url)
        parts = urlsplit(self.url)
        self.host, self.port = parts.hostname or "", parts.port or DEFAULT_PORT
        self._addr = (self.host, self.port, 0)    # what this thread's kept connection must be to
        self.token = token_for(key)
        self.timeout = timeout
        self.on_error = on_error or (lambda message: None)
        self.on_moved = on_moved or (lambda url: None)
        self.server_id, self.name = server_id or "", ""
        self.discovery_port = DISCOVERY_PORT if discovery_port is None else discovery_port
        self._own_cache = not cache_dir
        self.cache = Path(cache_dir) if cache_dir else self._cache_dir()
        self.path = self.url                      # where the data is (Database.path)
        self._local = threading.local()
        self._lock = threading.Lock()
        self._rev: str | None = None
        self._foreign = False                     # another computer changed something
        self._down_until = 0.0
        self.online = True
        self.prefetch = prefetch
        self._newest: int | None = None           # the newest photo at the last look (changed)
        self._fetch_q: list[int] = []
        self._fetch_wake = threading.Event()
        self._fetch_thread: threading.Thread | None = None
        self._closed = False

    def _cache_dir(self) -> Path:
        """The photo cache: by the server's number when known (it stays when the address changes)."""
        name = f"server_{self.server_id}" if self.server_id else f"{self.host}_{self.port}"
        return config_dir() / "cache" / re.sub(r"[^\w.-]", "_", name)

    # -- transport ------------------------------------------------------------------------------
    def _conn(self, fresh: bool = False) -> http.client.HTTPConnection:
        con = getattr(self._local, "con", None)
        addr = self._addr
        if con is None or fresh or getattr(self._local, "addr", None) != addr:
            if con is not None:
                con.close()
            con = http.client.HTTPConnection(addr[0], addr[1], timeout=self.timeout)
            self._local.con, self._local.addr = con, addr
        return con

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None,
                *, quiet: bool = False) -> tuple[bytes, dict]:
        """One request, on this thread's kept-open connection. Raises :class:`ShareError`."""
        if not quiet and time.monotonic() < self._down_until:
            raise ShareError("서버에 연결할 수 없습니다")
        head = {"X-Fundus-Token": self.token, **(headers or {})}
        last: Exception | None = None
        resp = None
        for attempt in (0, 1):                    # a kept-open connection may have been closed: once more
            try:
                con = self._conn(fresh=attempt == 1)
                con.request(method, path, body=body, headers=head)
                resp = con.getresponse()
                data = resp.read()
                break
            except (OSError, http.client.HTTPException) as exc:
                last, resp = exc, None
                self._local.con = None
                # a kept-open connection the server closed fails at once (reset, closed): tried again on a new
                # one. No answer in time is not tried again — the server is not answering, and until 0.13.86
                # the window waited twice as long (a server that hung: 12 s at a click, not 6)
                if isinstance(exc, TimeoutError):
                    break
        if resp is None:
            self._down_until = time.monotonic() + self.RETRY_AFTER
            self.online = False
            raise ShareError(f"서버({self.host})에 연결할 수 없습니다: {last}")
        self._down_until, self.online = 0.0, True
        if resp.status == 401:
            raise ShareError("접속 암호가 맞지 않습니다", unauthorized=True)
        if resp.status != 200:
            try:
                detail = json.loads(data).get("error", "")
            except ValueError:
                detail = ""
            raise ShareError(f"서버 오류 {resp.status} {detail}".strip())
        return data, dict(resp.getheaders())

    def _post(self, path: str, body: bytes, headers: dict | None = None):
        data, _ = self.request("POST", path, body, headers)
        reply = _reply(data)
        with self._lock:
            if self._rev is not None and reply.get("before") != self._rev:
                self._foreign = True
            self._rev = reply.get("rev")
        return reply.get("result")

    def ping(self) -> dict:
        """Is the server there, and is the password right? Raises :class:`ShareError`. Learns the
        server's number and name (a server older than 0.13.50 has none)."""
        data, _ = self.request("GET", "/api/ping", quiet=True)
        info = _reply(data)
        if info.get("app") != APP_NAME:
            raise ShareError("이 주소는 안저 사진 뷰어 서버가 아닙니다")
        if not info.get("auth"):
            raise ShareError("접속 암호가 맞지 않습니다", unauthorized=True)
        with self._lock:
            self._rev = info.get("rev")
        sid = info.get("id") if isinstance(info.get("id"), str) else ""
        self.name = str(info.get("name") or "")
        if sid and sid != self.server_id:
            self.server_id = sid
            if self._own_cache:                   # the cache follows the number (an older one is kept)
                new = self._cache_dir()
                if new != self.cache:
                    try:
                        if self.cache.is_dir() and not new.exists():
                            self.cache.rename(new)
                    except OSError:
                        pass
                    self.cache = new
        return info

    def changed(self) -> bool:
        """Did another computer (or the server itself) change something since the last look? The
        photos captured since are fetched in the background (``prefetch``)."""
        after = -1 if self._newest is None else self._newest
        try:
            data, _ = self.request("GET", f"/api/rev?after={after}", quiet=True)
        except ShareError:
            return False
        try:
            reply = _reply(data)
        except ShareError:
            return False
        rev = reply.get("rev")
        added = [a.get("id") for a in reply.get("added") or [] if isinstance(a, dict)]
        if isinstance(reply.get("newest"), int):
            self._newest = reply["newest"]
        if self.prefetch and added:
            self._prefetch([i for i in added if isinstance(i, int)])
        with self._lock:
            hit = self._foreign or (self._rev is not None and rev != self._rev)
            self._rev, self._foreign = rev, False
        return hit

    # -- 서버 찾기: the server at another address -----------------------------------------------------
    def _probe(self, host: str, port: int) -> dict | None:
        """The server at ``host:port`` — its ping, with this connection's password — or None."""
        con = http.client.HTTPConnection(host, port, timeout=min(self.timeout, 5.0))
        try:
            con.request("GET", "/api/ping", headers={"X-Fundus-Token": self.token})
            resp = con.getresponse()
            info = _reply(resp.read()) if resp.status == 200 else None
        except (OSError, http.client.HTTPException, ShareError):
            return None
        finally:
            con.close()
        return info if info and info.get("app") == APP_NAME else None

    def relocate(self, timeout: float = 1.5) -> bool:
        """The server does not answer at its address: is it on the network at another one? Found by
        its number (without one — a server older than 0.13.50, or never reached yet — only when exactly
        one server answers and takes this password). True when this connection moved there."""
        found = discover(timeout, self.server_id, port=self.discovery_port)
        if not self.server_id and len(found) != 1:
            return False
        for f in found:
            if (f.host, f.port) == (self.host, self.port):
                return False                      # it is where it was: only busy, or its door shut
            info = self._probe(f.host, f.port)
            if not info or not info.get("auth") or (self.server_id and info.get("id") != self.server_id):
                continue
            self._move(f.host, f.port)
            if not self.server_id:
                self.server_id = f.id
            return True
        return False

    def _move(self, host: str, port: int) -> None:
        with self._lock:
            self.url = self.path = f"http://{host}:{port}"
            self.host, self.port = host, port
            self._addr = (host, port, self._addr[2] + 1)   # every thread's kept connection is made anew
            self._down_until, self.online = 0.0, True
        try:
            self.on_moved(self.url)
        except Exception:
            pass

    # -- 미리 받기: the photos captured since the last look, fetched before anyone opens them ---------------
    def _prefetch(self, ids: list[int]) -> None:
        if self._closed:
            return
        with self._lock:
            for i in ids:
                if i not in self._fetch_q:
                    self._fetch_q.append(i)
            del self._fetch_q[:-self.PREFETCH_QUEUE]   # (a bulk import: only the newest)
            if self._fetch_thread is None:
                self._fetch_thread = threading.Thread(target=self._fetch_loop, name="fundus-prefetch",
                                                      daemon=True)
                self._fetch_thread.start()
        self._fetch_wake.set()

    def _fetch_loop(self) -> None:
        while not self._closed:
            with self._lock:
                iid = self._fetch_q.pop(0) if self._fetch_q else None
                if iid is None:
                    self._fetch_wake.clear()
            if iid is None:
                if not self._fetch_wake.wait(30):
                    with self._lock:              # nothing for a while: the thread ends (a new one starts)
                        if not self._fetch_q:
                            self._fetch_thread = None
                            break
                continue
            if not self.online:
                continue
            row = self._call("get_image", iid, _quiet=True)
            if not row:
                continue
            self.local_file(row, "thumb_path", quiet=True)
            column = "display_path" if dict.get(row, "display_path") else "file_path"
            self.local_file(row, column, quiet=True)
        with self._lock:
            if self._fetch_thread is threading.current_thread():
                self._fetch_thread = None
        self.close()

    # -- database -------------------------------------------------------------------------------
    def _wrap(self, value):
        if isinstance(value, dict):
            return RemoteRow(value, self)
        if isinstance(value, list):
            return [self._wrap(v) for v in value]
        return value

    def _call(self, method: str, *args, _default=None, _quiet=False, **kwargs):
        body = json.dumps({"method": method, "args": _jsonable(list(args)), "kwargs": _jsonable(kwargs)},
                          ensure_ascii=False).encode("utf-8")
        try:
            return self._wrap(self._post("/api/db", body, {"Content-Type": "application/json"}))
        except ShareError as exc:
            write = method in WRITES and method != "log"
            if not _quiet:
                self.on_error(f"{exc} — 변경한 내용이 저장되지 않았습니다" if write else str(exc))
            return _default

    def close(self) -> None:
        """This thread's kept connection. (:meth:`shutdown`: the background fetching too.)"""
        con = getattr(self._local, "con", None)
        if con is not None:
            con.close()
            self._local.con = None

    def shutdown(self) -> None:
        self._closed = True
        self._fetch_wake.set()
        self.close()

    def upsert_patient(self, meta: ExtractedMeta):
        return self._call("upsert_patient", {k: getattr(meta, k) for k in ("patient_id", "name", "birth_date", "sex")})

    def update_patient(self, ref: int, **fields) -> None:
        self._call("update_patient", ref, **fields)

    def get_patient(self, ref: int):
        return self._call("get_patient", ref)

    def find_patient(self, patient_id: str):
        return self._call("find_patient", patient_id)

    def list_patients(self, search: str = ""):
        return self._call("list_patients", search, _default=[])

    def count_patients(self) -> int:
        return self._call("count_patients", _default=0)

    def patients_named(self, name: str):
        return self._call("patients_named", name, _default=[])

    def patients_examined(self, start: str, end: str) -> set:
        return set(self._call("patients_examined", start, end, _default=[]) or [])

    def delete_patient(self, ref: int) -> None:
        self._call("delete_patient", ref)

    def merge_patients(self, from_ref: int, into_ref: int) -> None:
        self._call("merge_patients", from_ref, into_ref)

    def update_image(self, image_id: int, **values) -> None:
        values = {k: v for k, v in values.items() if k not in PATH_COLUMNS}
        if values:
            self._call("update_image", image_id, **values)

    def get_image(self, image_id: int):
        return self._call("get_image", image_id)

    def image_by_sha(self, sha256: str):
        return self._call("image_by_sha", sha256)

    def images_for_patient(self, ref: int | None):
        return self._call("images_for_patient", ref, _default=[])

    def count_unassigned(self) -> int:
        return self._call("count_unassigned", _default=0)

    def unassigned_summary(self):
        return self._call("unassigned_summary",
                          _default=RemoteRow({"n_images": 0, "n_exams": 0, "last_exam": None}, self))

    def delete_image(self, image_id: int) -> None:
        self._call("delete_image", image_id)

    # 지운 사진 · 옮기기 · 작업 기록 (0.13.51)
    def trash_images(self, image_ids, reason: str = "") -> int:
        return self._call("trash_images", list(image_ids), reason, _default=0) or 0

    def trash_patient(self, ref: int, reason: str = "환자 삭제") -> int:
        return self._call("trash_patient", ref, reason, _default=0) or 0

    def list_trash(self):
        return self._call("list_trash", _default=[]) or []

    def count_trash(self) -> int:
        return self._call("count_trash", _default=0) or 0

    def restore_trash(self, trash_ids) -> dict:
        return dict(self._call("restore_trash", list(trash_ids), _default=None) or {"restored": [], "skipped": 0})

    def purge_trash(self, trash_ids=None) -> int:
        return self._call("purge_trash", None if trash_ids is None else list(trash_ids), _default=0) or 0

    def move_images(self, image_ids, ref) -> int:
        return self._call("move_images", list(image_ids), ref, _default=0) or 0

    def add_activity(self, action: str, patient_id: str = "", patient_name: str = "", n: int = 0,
                     detail: str = "", host: str = "") -> None:
        self._call("add_activity", action, patient_id, patient_name, n, detail, host or socket.gethostname())

    def list_activity(self, limit: int = 1000, search: str = ""):
        return self._call("list_activity", limit, search, _default=[]) or []

    def save_order(self, order: dict) -> None:
        self._call("save_order", order)

    def order_for(self, patient_id: str, exam_date: str):
        return self._call("order_for", patient_id, exam_date)

    def log(self, level: str, message: str, path: str = "") -> None:
        self._call("log", level, message, path)

    def recent_logs(self, limit: int = 200):
        return self._call("recent_logs", limit, _default=[])

    def seen_index(self) -> dict:
        return {}

    # -- files ----------------------------------------------------------------------------------
    def local_file(self, row: dict, column: str, quiet: bool = False) -> str:
        """The local copy of a photo's file (fetched on first use; a photo never changes, so a
        copy is good for ever). The path is returned even when the file could not be fetched —
        the viewer then says that the photo cannot be opened, as for a missing file."""
        kind = next(k for k, c in FILE_KINDS.items() if c == column)
        sha = (dict.get(row, "sha256") or "0")[:24]
        server_path = dict.get(row, column) or ""
        if kind == "file":
            name = re.split(r"[\\/]", server_path)[-1] or "image"
            dest = self.cache / "files" / sha / name
        else:
            suffix = os.path.splitext(server_path)[1] or (".jpg" if kind == "thumb" else ".png")
            dest = self.cache / kind / f"{sha}{suffix}"
        if dest.exists():
            return str(dest)
        try:
            data, _ = self.request("GET", f"/api/file/{int(dict.get(row, 'id'))}/{kind}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex[:6]}.part")
            tmp.write_bytes(data)
            os.replace(tmp, dest)
        except (ShareError, OSError) as exc:
            if not quiet and (not isinstance(exc, ShareError) or "404" not in str(exc)):
                self.on_error(str(exc))
        return str(dest)

    def prune_cache(self, limit: int = CACHE_LIMIT) -> None:
        """Keep the photo cache under ``limit`` bytes: the files not used for longest go first."""
        files = []
        for dirpath, _, names in os.walk(self.cache):
            for n in names:
                p = os.path.join(dirpath, n)
                try:
                    st = os.stat(p)
                    files.append((max(st.st_atime, st.st_mtime), st.st_size, p))
                except OSError:
                    pass
        total = sum(f[1] for f in files)
        for _, size, p in sorted(files):
            if total <= limit:
                break
            try:
                os.remove(p)
                total -= size
            except OSError:
                pass


class _RemoteImporter:
    def __init__(self, remote: RemoteDatabase):
        self.db = remote

    def add_derived(self, row, rgb, note: str = "편집 영상", *, suffix: str = "편집", derived_from=None,
                    **fields) -> int:
        """Store an edited picture (편집 영상, 몽타주, 디스크 2장 …) on the server; see
        :meth:`fundusview.importer.Importer.add_derived`."""
        from PIL import Image

        if isinstance(fields.get("meta_json"), str):
            fields["meta_json"] = json.loads(fields["meta_json"] or "{}")
        buf = io.BytesIO()
        Image.fromarray(rgb).save(buf, "PNG", compress_level=3)
        info = {"row_id": row["id"], "note": note, "suffix": suffix,
                "derived_from": _jsonable(derived_from), "fields": _jsonable(fields)}
        head = {"Content-Type": "image/png", "X-Fundus-Args": quote(json.dumps(info, ensure_ascii=False))}
        try:
            return int(self.db._post("/api/derived", buf.getvalue(), head))
        except ShareError as exc:
            self.db.on_error(f"{exc} — 저장하지 못했습니다")
            raise


class RemoteImportService:
    """Stands in for :class:`~fundusview.watcher.ImportService` on a computer connected to a server:
    the server watches the cameras' folders; a file imported here by hand is sent to it."""

    def __init__(self, remote: RemoteDatabase, settings: Settings,
                 on_result: Callable[[ImportResult], None] | None = None,
                 on_status: Callable[[str], None] | None = None):
        import queue

        self.db = remote
        self.settings = settings
        self.importer = _RemoteImporter(remote)
        self.on_result = on_result or (lambda r: None)
        self.on_status = on_status or (lambda s: None)
        self._q: "queue.Queue" = queue.Queue()
        self._n = 0
        self._lock = threading.Lock()
        self._worker = threading.Thread(target=self._run, name="fundus-upload", daemon=True)
        self._worker.start()

    is_watching = False

    @property
    def queued(self) -> int:
        with self._lock:
            return self._n

    def start_watching(self) -> list[str]:
        return []

    def stop_watching(self) -> None:
        pass

    def scan_all(self, full: bool = False) -> int:
        return 0

    def manual_files(self, paths: list[str]) -> list[tuple[str, WatchFolder | None, str]]:
        """As :meth:`ImportService.manual_files <fundusview.watcher.ImportService.manual_files>`, with
        the name each file is sent to the server under (the folder names it is read with)."""
        from .importer import MANUAL_PARENT_LEVELS
        from .watcher import _cheap_candidate

        out: list[tuple[str, WatchFolder | None, str]] = []
        for p in paths:
            if os.path.isdir(p):
                p = os.path.normpath(p)
                base = os.path.dirname(p) or p
                own = WatchFolder(path=base)
                for dirpath, dirnames, filenames in os.walk(p):
                    dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
                    for n in sorted(filenames):
                        fp = os.path.join(dirpath, n)
                        if _cheap_candidate(fp):
                            out.append((fp, own, os.path.relpath(fp, base)))
            elif os.path.isfile(p):
                out.append((p, None, os.path.join(*Path(p).parts[-(MANUAL_PARENT_LEVELS + 1):])))
        return out

    def preview_paths(self, paths: list[str], progress: Callable[[int, int], None] | None = None,
                      cancelled: Callable[[], bool] | None = None) -> list:
        """사진 가져오기 → 환자 정보 확인: what the photos say, read here (nothing is sent yet); a photo
        the server has already is a duplicate."""
        from .importer import is_candidate

        files = self.manual_files(paths)
        items = []
        for i, (fp, folder, _) in enumerate(files):
            if cancelled is not None and cancelled():
                break
            if is_candidate(Path(fp)):
                items.append(self._preview(fp, folder))
            if progress is not None:
                progress(i + 1, len(files))
        return items

    def _preview(self, fp: str, folder: WatchFolder | None):
        from PIL import Image

        from .extract import extract_metadata, is_dicom
        from .importer import MANUAL_PARENT_LEVELS, PreviewItem, configure_reading, describe_error, sha256_of

        configure_reading(self.settings)         # (날짜 순서 · 정보 파일 키 이름 of this computer's 설정)
        path = Path(fp)
        try:
            if path.stat().st_size == 0:
                return PreviewItem(fp, "error", message="빈 파일")
            dup = self.db.image_by_sha(sha256_of(path))
            if dup is None and not is_dicom(path):
                with Image.open(path) as img:        # the header only: is it a picture at all?
                    img.size
            meta, profile = extract_metadata(
                path, folder.profile if folder else "auto", watch_root=Path(folder.path) if folder else None,
                custom_patterns=self.settings.custom_filename_patterns,
                parent_levels=None if folder else MANUAL_PARENT_LEVELS)
            if dup is not None:
                return PreviewItem(fp, "duplicate", meta, profile.name, "이미 가져온 사진",
                                   dup["id"], dup["patient_ref"], folder)
            return PreviewItem(fp, "new", meta, profile.name, folder=folder)
        except Exception as exc:
            return PreviewItem(fp, "error", message=describe_error(exc)[:200])

    def import_items(self, items) -> int:
        """Send the previewed photos to the server, each with the patient confirmed for it — or the
        one read here, so that the server files it where the review showed it."""
        from .importer import MANUAL_PARENT_LEVELS

        jobs = []
        for item, assign in items:
            m = item.meta
            if assign is None and m is not None and (m.patient_id or "").strip():
                assign = PatientAssign(m.patient_id, m.name, m.birth_date, m.sex)
            if item.folder is not None:
                name = os.path.relpath(item.path, item.folder.path)
            else:
                name = os.path.join(*Path(item.path).parts[-(MANUAL_PARENT_LEVELS + 1):])
            jobs.append((item.path, name, assign))
        self._enqueue(jobs)
        return len(jobs)

    def import_paths(self, paths: list[str], force: bool = False) -> int:
        jobs = [(fp, name, None) for fp, _, name in self.manual_files(paths)]
        self._enqueue(jobs)
        return len(jobs)

    def _enqueue(self, jobs) -> None:
        with self._lock:
            self._n += len(jobs)
        for job in jobs:
            self._q.put(job)

    def _run(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                return
            fp, name, assign = item
            with self._lock:
                self._n -= 1
                left = self._n
            self.on_status(f"가져오는 중: {os.path.basename(fp)} (대기 {left})")
            try:
                with open(fp, "rb") as fh:
                    data = fh.read()
                url = f"/api/import?force=1&name={quote(name)}"
                if assign is not None:
                    url += "&assign=" + quote(json.dumps(
                        {k: getattr(assign, k) for k in ("patient_id", "name", "birth_date", "sex")},
                        ensure_ascii=False))
                r = self.db._post(url, data, {"Content-Type": "application/octet-stream"})
                res = ImportResult(r["status"], fp, r.get("message") or "", r.get("image_id"), r.get("patient_ref"))
            except (ShareError, OSError) as exc:
                res = ImportResult("error", fp, str(exc))
            self.on_result(res)
            if self.queued == 0:
                self.on_status("대기 중")

    def shutdown(self) -> None:
        self._q.put(None)
        self._worker.join(timeout=5)


def serve(settings: Settings, db) -> int:
    """``--serve``: the server without a window — watches the folders, imports, and answers the
    other computers until it is stopped (Ctrl+C)."""
    from . import autosetup
    from .profiles import set_lens_curves
    from .watcher import ImportService

    set_lens_curves(settings.lens_curves)           # 카메라 각도 보정: as the window does at its start
    if not settings.share_key or not settings.share_id:
        settings.share_key = settings.share_key or new_key()
        settings.share_id = settings.share_id or new_server_id()
        settings.save()
    if settings.auto_detect:
        autosetup.apply(settings, autosetup.detect())
    service = ImportService(db, settings)
    service.start_watching()
    server = ShareServer(db, settings, service.importer)

    def settings_changed(old: dict) -> None:          # 설정 changed on a web page (webtools.admin)
        from .importer import configure_reading
        configure_reading(settings)
        settings.save()
        if settings.watch_folders and old.get("watch") != list(settings.watch_folders):
            service.stop_watching()
            service.start_watching()

    server.hooks.update(settings=settings_changed,
                        scan=lambda: threading.Thread(target=service.scan_all, kwargs={"full": True},
                                                      name="fundus-scan", daemon=True).start())
    print(f"{APP_NAME} 서버: {server.address}  (접속 암호: {settings.share_key})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.httpd.server_close()
        service.shutdown()
    return 0
