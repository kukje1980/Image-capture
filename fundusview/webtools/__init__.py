"""The viewer's tools for the web page — 분석 · 3D · 환자 설명 · 관리 — answered by the sharing server.

share.py routes ``/api/tool/<area>/<action>`` (GET and POST) here. Every area is a module of this
package (``glaucoma.py``, ``stereo.py``, ``compare.py``, ``montage.py``, ``eye3d.py``, ``explain.py``,
``admin.py``, ``manage.py``, ``detail.py``) whose actions
are registered with :func:`action`::

    from . import action, Reply

    @action("glaucoma", "cd")
    def cd(req):                       # GET /api/tool/glaucoma/cd?id=12
        row = req.row("id")
        ...
        return {"cd": 0.42}            # a dict: sent as JSON

    @action("glaucoma", "sheet", method="POST", write=True)
    def sheet(req):                    # POST, changes the library: the other computers are told
        ...
        return Reply.png(rgb)          # a picture

An action is given a :class:`Req` (the query, the body, the server's :class:`~fundusview.webapi.WebService`)
and returns a dict (JSON) or a :class:`Reply` (bytes of a type). It raises ``LookupError`` for what is
not there (404), ``ValueError`` / ``TypeError`` for a bad request (400), ``PermissionError`` (403), and
:class:`fundusview.edits.EditError` for a value the user can correct — its words are shown on the page.

Like webapi.py, nothing here touches Qt: the viewer's own Qt-free modules (glaucoma, discpair, disc3d,
montage, timeline, changemap, fellow, fieldsim, handout, diseases, disease_art, samples, dicomnet …) do
the work, so a picture or a number reads the same in the browser as in the viewer.
"""
from __future__ import annotations

import importlib
import io
import json
import math
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from PIL import Image

# the areas, in the order the page's menus show them (each a module of this package)
AREAS = ("glaucoma", "stereo", "compare", "montage", "eye3d", "explain", "admin", "manage", "detail")

_ACTIONS: dict[tuple[str, str], "_Action"] = {}
_loaded = False


@dataclass
class _Action:
    fn: Callable
    method: str
    write: bool


def action(area: str, name: str, *, method: str = "GET", write: bool = False):
    """Register ``fn(req)`` as ``/api/tool/<area>/<name>``. ``method`` "GET", "POST" or "ANY";
    ``write`` = it changes the library (the other computers and the server's window are told)."""
    def deco(fn):
        _ACTIONS[(area, name)] = _Action(fn, method.upper(), write)
        return fn
    return deco


def load() -> list[str]:
    """Import every area module that is there; returns the areas available."""
    global _loaded
    if not _loaded:
        for area in AREAS:
            try:
                importlib.import_module(f"{__name__}.{area}")
            except ModuleNotFoundError as exc:
                if exc.name != f"{__name__}.{area}":
                    raise
        _loaded = True
    return sorted({a for a, _ in _ACTIONS})


def find(area: str, name: str, method: str) -> _Action:
    load()
    act = _ACTIONS.get((area, name))
    if act is None or (act.method != "ANY" and act.method != method):
        raise LookupError(f"{area}/{name}")
    return act


def actions() -> dict[str, list[str]]:
    """What the page may ask: area → its actions (``/api/tool`` answers this)."""
    load()
    out: dict[str, list[str]] = {}
    for (area, name) in sorted(_ACTIONS):
        out.setdefault(area, []).append(name)
    return out


# -- a request ----------------------------------------------------------------------------------
@dataclass
class Req:
    """What an action is asked: the query string, the body, and the server."""
    web: object                                   # webapi.WebService (.db, .settings, .importer, .load(row))
    query: dict = field(default_factory=dict)     # parse_qs: name → [values]
    body: bytes = b""
    headers: dict = field(default_factory=dict)   # names in lower case ("content-type")
    server: object = None                         # share.ShareServer (its .hooks), None in tests
    _json: object = None

    @property
    def db(self):
        return self.web.db

    @property
    def settings(self):
        return self.web.settings

    # the query
    def has(self, key: str) -> bool:
        return bool(self.query.get(key)) or (isinstance(self.json, dict) and key in self.json)

    def get(self, key: str, default=None):
        """A value of the query, else of the JSON body."""
        if self.query.get(key):
            return self.query[key][0]
        if isinstance(self.json, dict) and key in self.json:
            return self.json[key]
        return default

    def str(self, key: str, default: str = "") -> str:
        v = self.get(key)
        return default if v is None else str(v)

    def int(self, key: str, default: int | None = None) -> int:
        v = self.get(key)
        if v is None or v == "":
            if default is None:
                raise ValueError(f"{key} missing")
            return default
        try:
            return int(v)
        except (TypeError, ValueError):
            raise ValueError(f"{key}: not a number") from None

    def float(self, key: str, default: float | None = None) -> float:
        v = self.get(key)
        if v is None or v == "":
            if default is None:
                raise ValueError(f"{key} missing")
            return default
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{key}: not a number") from None
        if not math.isfinite(f):
            raise ValueError(f"{key}: not a number")
        return f

    def bool(self, key: str, default: bool = False) -> bool:
        v = self.get(key)
        if v is None or v == "":
            return default
        if isinstance(v, bool):
            return v
        return str(v).lower() in ("1", "true", "yes", "on")

    def ids(self, key: str = "ids") -> list[int]:
        """A list of ids: ``?ids=3,5,8`` or a JSON list."""
        v = self.get(key)
        if v is None or v == "":
            return []
        items = v if isinstance(v, list) else str(v).split(",")
        try:
            return [int(x) for x in items if str(x).strip() != ""]
        except (TypeError, ValueError):
            raise ValueError(f"{key}: not ids") from None

    @property
    def json(self):
        if self._json is None and self.body and (self.headers.get("content-type") or "").startswith("application/json"):
            try:
                self._json = json.loads(self.body)
            except ValueError:
                raise ValueError("body: not JSON") from None
        return self._json

    # the library
    def row(self, key: str = "id"):
        """The photo ``key`` names (LookupError when there is none)."""
        row = self.db.get_image(self.int(key))
        if row is None:
            raise LookupError("image")
        return row

    def rows(self, key: str = "ids") -> list:
        out = []
        for i in self.ids(key):
            r = self.db.get_image(i)
            if r is None:
                raise LookupError("image")
            out.append(r)
        return out

    def pixels(self, row) -> np.ndarray:
        """A photo's pixels (RGB uint8), as the viewer loads them."""
        rgb = self.web.load(row)
        if rgb is None:
            raise LookupError("file")
        return rgb

    def work(self):
        """``with req.work():`` around heavy pixel work — at most two at once on the server (memory), as
        the page's photos are rendered (webapi.WebService._work)."""
        return self.web._work

    def add_derived(self, row, rgb: np.ndarray, note: str, *, suffix: str = "편집", derived_from=None,
                    **fields) -> int:
        """A picture a tool made (몽타주 · 디스크 2장 · 녹내장 분석 한 장 …) into the patient's record next to
        ``row``, as the viewer saves it (importer.add_derived); returns the new photo's id. ``fields``:
        columns of the new row (modality="montage", laterality, meta_json …)."""
        import contextlib

        importer = getattr(self.web, "importer", None)
        if importer is None:
            raise PermissionError("no importer")
        lock = getattr(self.server, "_import_lock", None) or contextlib.nullcontext()
        with lock:
            return importer.add_derived(row, np.ascontiguousarray(_u8(rgb)[..., :3]), note, suffix=suffix,
                                        derived_from=derived_from, **fields)

    @property
    def host(self) -> str:
        """작업 기록's 컴퓨터 for what a web page did: "웹 <the address of the computer asking>" (share.py sets
        it; a test has none)."""
        addr = str(self.headers.get("x-fundus-client") or "").strip()
        return f"웹 {addr}" if addr else "웹"

    def activity(self, action: str, of=None, n: int = 0, detail: str = "") -> None:
        """One line of 작업 기록 (main_window._log_activity): ``of`` a patient's row, a photo's row (its
        patient) or None. A record that cannot be written never stops the work."""
        try:
            p = None
            if of is not None and "patient_id" in of.keys():
                p = of
            elif of is not None and of["patient_ref"] is not None:
                p = self.db.get_patient(of["patient_ref"])
            self.db.add_activity(action, p["patient_id"] if p else "", (p["name"] or "") if p else "", n, detail,
                                 self.host)
        except Exception:
            pass

    def hook(self, name: str, *args) -> bool:
        """Tell the program running the server (its window, or ``--serve``): ``hooks[name](*args)``.
        False when nothing listens (a test, or the server has no such hook)."""
        hooks = getattr(self.server, "hooks", None) or {}
        fn = hooks.get(name)
        if fn is None:
            return False
        fn(*args)
        return True


# -- an answer that is not JSON -----------------------------------------------------------------
@dataclass
class Reply:
    data: bytes
    ctype: str
    headers: dict = field(default_factory=dict)

    @staticmethod
    def png(rgb: np.ndarray, *, name: str | None = None) -> "Reply":
        buf = io.BytesIO()
        Image.fromarray(np.ascontiguousarray(_u8(rgb))).save(buf, "PNG", compress_level=3)
        return Reply(buf.getvalue(), "image/png", _named(name))

    @staticmethod
    def jpeg(rgb: np.ndarray, quality: int = 90, *, name: str | None = None) -> "Reply":
        buf = io.BytesIO()
        img = np.ascontiguousarray(_u8(rgb))
        if img.ndim == 3 and img.shape[2] == 4:
            img = img[..., :3]
        Image.fromarray(img).save(buf, "JPEG", quality=quality, subsampling=0)
        return Reply(buf.getvalue(), "image/jpeg", _named(name))

    @staticmethod
    def file(data: bytes, ctype: str, name: str | None = None) -> "Reply":
        return Reply(data, ctype, _named(name, attachment=True))


def _u8(a: np.ndarray) -> np.ndarray:
    if a.dtype == np.uint8:
        return a
    return np.clip(a, 0, 255).astype(np.uint8)


def _named(name: str | None, attachment: bool = False) -> dict:
    if not name:
        return {}
    from urllib.parse import quote
    kind = "attachment" if attachment else "inline"
    ascii_name = "".join(c if c.isascii() and (c.isalnum() or c in "._-") else "_" for c in name)
    return {"Content-Disposition": f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"}


def settings_snapshot(settings) -> dict:
    """What 설정 were before they change (the window's ``_settings_applied`` compares): library, 가져오기
    폴더, sharing, watched folders."""
    return {"lib": str(settings.library), "inbox": str(settings.inbox),
            "share": (settings.share_mode, settings.share_port, settings.share_key, settings.server_url),
            "watch": list(settings.watch_folders)}


def call(web, area: str, name: str, method: str, query: dict, body: bytes = b"", headers=None, server=None):
    """Run an action: ``(result, changed)`` — result a dict or a :class:`Reply`."""
    act = find(area, name, method)
    req = Req(web, query or {}, body or b"", {str(k).lower(): v for k, v in dict(headers or {}).items()}, server)
    return act.fn(req), act.write
