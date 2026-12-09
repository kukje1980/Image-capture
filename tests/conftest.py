import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Keep settings / inbox / library of every test out of the real home folder.
os.environ["FUNDUSVIEW_HOME"] = tempfile.mkdtemp(prefix="fundusview-test-")
# Animations finish at once (the same end state, no waiting); tests of the motion itself switch
# it on and step the clock by hand (``motion`` fixture in test_motion.py).
os.environ["FUNDUSVIEW_NO_MOTION"] = "1"
# 새 버전 알림 asks GitHub at start: never from the tests (updates.newer is tested with a stand-in)
os.environ["FUNDUSVIEW_NO_UPDATE_CHECK"] = "1"


@pytest.fixture(autouse=True)
def _multi_view_on(monkeypatch):
    """[Multi] · 16장 보기 are an option since 0.13.17 (설정 → 화면 · 툴바, off at first). The tests of those
    views were written with them on: here a ``Settings`` made without saying so has the option on. A test
    of the first setting passes ``multi_view=False`` itself."""
    from fundusview.config import Settings

    init = Settings.__init__

    def with_multi(self, *args, **kwargs):
        kwargs.setdefault("multi_view", True)
        init(self, *args, **kwargs)
    monkeypatch.setattr(Settings, "__init__", with_multi)


@pytest.fixture(autouse=True)
def _simple_opens_on_the_newest_pair(request, monkeypatch):
    """Since 0.13.46 a patient opens on Simple with nothing picked (an empty page). The tests of the
    views beyond were written with its newest OD | OS up: here they open that way; a test of the empty
    page is marked ``blank_simple``."""
    if request.node.get_closest_marker("blank_simple") is None:
        try:
            from fundusview.ui.main_window import MainWindow
        except ImportError:
            return
        monkeypatch.setattr(MainWindow, "OPEN_BLANK", False)


def pytest_configure(config):
    config.addinivalue_line("markers", "blank_simple: a patient opens on an empty Simple (0.13.46)")


@pytest.fixture(autouse=True)
def _reading_as_at_first():
    """설정 → 파일명 · 정보 파일 (날짜 순서 · 정보 파일 키 이름) holds for the whole program once an import
    or the window set it: back to the first settings after each test, so none reads with another's."""
    yield
    from fundusview.extract.normalize import configure
    configure()


@pytest.fixture(autouse=True)
def _no_blocking_message_boxes(monkeypatch):
    """A message box waits for a click that never comes on a headless runner, so one shown
    by mistake hung the whole CI job until its time limit. Here every QMessageBox.warning /
    information / critical / question is recorded, answers at once (No / Ok), and fails the
    test with its text. A test that expects a box patches QMessageBox itself (that wins)."""
    try:
        from PySide6.QtWidgets import QMessageBox
    except ImportError:
        yield
        return
    shown = []
    for name in ("warning", "information", "critical", "question"):
        def box(*args, _name=name, **kwargs):
            shown.append(f"{_name}: " + " / ".join(str(a) for a in args[1:3]))
            return QMessageBox.StandardButton.No if _name == "question" else QMessageBox.StandardButton.Ok
        monkeypatch.setattr(QMessageBox, name, staticmethod(box))
    yield
    assert not shown, "message box shown during the test (it would hang the CI): " + "; ".join(shown)


def _collect_on_the_gui_thread() -> None:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    if QApplication.instance() is not None:
        from fundusview.ui import gui_gc
        gui_gc.install()
        gui_gc.collect()


@pytest.fixture(autouse=True)
def _gui_thread_gc():
    """As the program does (fundusview/ui/gui_gc.py, installed by app.main): once a QApplication
    exists, reference cycles are collected on this thread only, here between tests and on the
    event loop's timer. Windows an earlier test left in a cycle are then never destroyed on a
    worker thread of a later test: that hung the bulk import of test_import_stress (a reader
    holding the database lock waited in ~QWidget for this thread, which waited for the lock)."""
    _collect_on_the_gui_thread()
    yield
    _collect_on_the_gui_thread()


@pytest.fixture(scope="session")
def demo_dir(tmp_path_factory):
    from fundusview.demo import write_demo_folder

    root = tmp_path_factory.mktemp("demo_drop")
    write_demo_folder(root, small=True)
    return root


def _import_and_wait(app, window, paths, timeout: float = 60.0) -> int:
    """Import ``paths`` through the window's service and wait until every file is processed
    and the coalesced results are on screen.

    Waiting for a patient to appear is not enough: on a slow runner the worker is still
    importing the rest, and a late result re-selects the patient / photo in the middle of a
    test. The worker reports "가져오는 중: …" before each file and "대기 중" when the queue
    is empty, so count those instead of sleeping.
    """
    import time

    statuses: list[str] = []
    window.bridge.status.connect(statuses.append)
    try:
        n = window.service.import_paths([str(p) for p in paths])
        deadline = time.time() + timeout
        while time.time() < deadline:
            app.processEvents()
            started = sum(s.startswith("가져오는 중") for s in statuses)
            if (started >= n and statuses and statuses[-1] == "대기 중"
                    and not window._result_timer.isActive() and not window._results):
                app.processEvents()
                return n
            time.sleep(0.02)
        raise AssertionError(f"import of {n} files did not finish in {timeout:.0f} s (status: {statuses[-3:]})")
    finally:
        window.bridge.status.disconnect(statuses.append)


@pytest.fixture
def import_and_wait():
    """``import_and_wait(app, window, paths)`` — see :func:`_import_and_wait`."""
    return _import_and_wait


def pytest_sessionfinish(session, exitstatus):
    """The windows still alive when the tests are over are taken down here, in order, while the
    QApplication still exists. Left to the interpreter's shutdown they are destroyed in any order —
    now and then after the objects they hold ("QObject: shared QObject was deleted directly"), and the
    process died (exit 139 / 1) after every test had passed, failing the CI job."""
    try:
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    app = QApplication.instance()
    if app is None:
        return
    import gc

    for w in QApplication.topLevelWidgets():
        w.close()
        w.deleteLater()
    for _ in range(3):
        gc.collect()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()


# -- the web page's tools (tests/test_webtools.py, tests/test_web_<area>.py) ---------------------------
@pytest.fixture(scope="session")
def history_dir(tmp_path_factory):
    """The demo drop folder with two earlier exams of one patient (both eyes) and a 5-field 45° series of
    one eye: enough for 시간별 비교 · 변화 지도 · 몽타주 · 스테레오."""
    from fundusview.demo import write_demo_folder

    root = tmp_path_factory.mktemp("demo_history")
    write_demo_folder(root, small=True, history=True, montage=True)
    return root


@pytest.fixture(scope="session")
def _web_library_made(tmp_path_factory, history_dir):
    """Those photos imported once (finding the circle · disc · macula of each takes a while — on a slow
    computer seconds a test): the library folder, copied for each test by ``web_library``."""
    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.importer import Importer

    lib = tmp_path_factory.mktemp("web_library") / "lib"
    settings = Settings(library_dir=str(lib), stable_seconds=0.0, share_key="test")
    db = Database(lib / "fundus.db")
    importer = Importer(db, settings)
    for f in sorted(p for p in history_dir.rglob("*") if p.is_file()):
        importer.import_file(f, wait=False)
    db.close()
    return lib


@pytest.fixture
def web_library(tmp_path, _web_library_made):
    """A library of those photos and the sharing server's WebService on it: (db, web, settings, importer) —
    a copy of its own for each test (the stored paths moved to the copy)."""
    import shutil

    from fundusview import webapi
    from fundusview.config import Settings
    from fundusview.db import Database
    from fundusview.importer import Importer

    lib = tmp_path / "lib"
    shutil.copytree(_web_library_made, lib, ignore=shutil.ignore_patterns("fundus.db-wal", "fundus.db-shm"))
    settings = Settings(library_dir=str(lib), stable_seconds=0.0, share_key="test")
    db = Database(lib / "fundus.db")
    old, new = str(_web_library_made), str(lib)
    with db.batch():
        for col in ("file_path", "display_path", "thumb_path"):
            db._exec(f"UPDATE images SET {col} = ? || substr({col}, ?) WHERE substr({col}, 1, ?) = ?",
                     (new, len(old) + 1, len(old), old))
    importer = Importer(db, settings)
    web = webapi.WebService(db, settings, importer)
    yield db, web, settings, importer
    web.close()
    db.close()


class WebClient:
    """The sharing server as the page asks it (logged in)."""

    def __init__(self, db, web, settings, server, base, head):
        self.db, self.web, self.settings, self.server, self.base, self.head = db, web, settings, server, base, head
        self.changes: list = []

    def raw(self, path, body=None, *, method=None, headers=None):
        """(status, bytes, headers) — errors too."""
        import json as _json
        import urllib.error
        import urllib.request

        data = None if body is None else body if isinstance(body, bytes) else _json.dumps(body).encode()
        head = dict(self.head, **(headers or {}))
        if body is not None and not isinstance(body, bytes):
            head.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + path, data, head, method=method or ("GET" if body is None else "POST"))
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, r.read(), dict(r.headers.items())
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers.items())

    def get(self, path):
        import json as _json
        status, data, _ = self.raw(path)
        assert status == 200, (path, status, data[:300])
        return _json.loads(data)

    def post(self, path, body=None):
        """A POST's answer, unwrapped (its "result")."""
        import json as _json
        status, data, _ = self.raw(path, {} if body is None else body)
        assert status == 200, (path, status, data[:300])
        return _json.loads(data)["result"]


@pytest.fixture
def web_served(web_library):
    """The sharing server on ``web_library``, logged in: a :class:`WebClient` (.get · .post · .raw, .changes
    counts the changes the server reported, .server.hooks to listen as the program does)."""
    import json as _json
    import urllib.request

    from fundusview import share

    db, web, settings, importer = web_library
    server = share.ShareServer(db, settings, importer, port=0)
    client = None
    server.on_change = lambda: client.changes.append(1)
    server.start()
    base = f"http://127.0.0.1:{server.port}"
    req = urllib.request.Request(base + "/api/login", _json.dumps({"key": "test"}).encode(), method="POST")
    cookie = urllib.request.urlopen(req).headers["Set-Cookie"].split(";")[0]
    client = WebClient(db, server.web, settings, server, base, {"Cookie": cookie})
    yield client
    server.stop()


@pytest.fixture
def web_browser(tmp_path):
    """Run a Playwright script (Node) against the page: ``web_browser(script, base) -> dict`` (the JSON the
    script prints last). Skips without node + playwright. The script gets the server's address as
    process.argv[2]; the password is "test"."""
    import json as _json
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None or subprocess.run([node, "-e", "require('playwright')"], capture_output=True,
                                      timeout=60).returncode != 0:
        pytest.skip("node with playwright not installed")

    def run(script: str, *args: str, timeout: int = 300) -> dict:
        path = tmp_path / "browser.js"
        path.write_text(script, encoding="utf-8")
        out = subprocess.run([node, str(path), *args], capture_output=True, text=True, timeout=timeout,
                             cwd=str(tmp_path))
        assert out.returncode == 0, out.stderr[-3000:]
        return _json.loads(out.stdout.strip().splitlines()[-1])
    return run
