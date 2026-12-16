"""극한 테스트 of the sharing server's network (0.13.85): what a limit test found, kept from coming back.

- 환자 목록 kept: answered at once while another browser's list is being made (100 browsers: up to 12 s)
- a connection that says nothing is closed after a while (600 silent connections held 600 threads for good)
- requests that make no sense are told so (4xx), not "서버 오류 500"
- wrong passwords are answered slowly, one at a time (six digits: all of them in three minutes)
- the viewer connected to a server that stopped answering waits once, not twice
- the web page: a server that stopped answering shows "끊김" (it showed "서버 연결" for good), and 몽타주 with
  Simple's OD | OS picked asks for photos of one eye without an error
"""
import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest

from fundusview import share, webapi
from fundusview.config import Settings
from fundusview.db import Database
from fundusview.importer import Importer


@pytest.fixture
def served(tmp_path, demo_dir):
    settings = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.0, share_key="1234")
    db = Database(settings.library / "fundus.db")
    importer = Importer(db, settings)
    for f in sorted(p for p in demo_dir.rglob("*") if p.is_file()):
        importer.import_file(f, wait=False)
    server = share.ShareServer(db, settings, importer, port=0)
    server.start()
    base = f"http://127.0.0.1:{server.port}"
    req = urllib.request.Request(base + "/api/login", json.dumps({"key": "1234"}).encode(), method="POST")
    cookie = urllib.request.urlopen(req).headers["Set-Cookie"].split(";")[0]
    yield db, server, base, {"Cookie": cookie}
    server.stop()
    db.close()


def _ask(base, path, body=None, headers=None):
    req = urllib.request.Request(base + path, body, headers or {}, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_the_kept_patient_list_is_given_while_another_is_being_made(served):
    db, server, base, head = served
    assert _ask(base, "/api/patients", headers=head)[0] == 200
    hold, held = threading.Event(), threading.Event()

    def busy():                                   # another key's list being made (a slow 검사일 search)
        with server._kept_lock:
            held.set()
            hold.wait(10)
    threading.Thread(target=busy, daemon=True).start()
    held.wait(5)
    try:
        t = time.monotonic()
        code, body = _ask(base, "/api/patients", headers=head)
        assert code == 200 and json.loads(body)
        assert time.monotonic() - t < 2.0         # not behind the lock (it is held for 10 s)
    finally:
        hold.set()


def test_a_connection_that_says_nothing_is_closed(served, monkeypatch):
    db, server, base, head = served
    assert 30 <= (share._Handler.timeout or 0) <= 300    # a limit (a browser's idle connection lives longer)
    monkeypatch.setattr(share._Handler, "timeout", 0.5)
    silent = socket.create_connection(("127.0.0.1", server.port))
    half = socket.create_connection(("127.0.0.1", server.port))
    half.sendall(b"GET /api/patients HTTP/1.1\r\nHost: x\r\n")         # a request never finished
    try:
        for s in (silent, half):
            s.settimeout(5)
            t = time.monotonic()
            assert s.recv(100) == b""             # closed by the server
            assert time.monotonic() - t < 4
        assert _ask(base, "/api/patients", headers=head)[0] == 200
    finally:
        silent.close()
        half.close()


def test_the_viewer_goes_on_after_the_server_closed_its_idle_connection(served, monkeypatch):
    db, server, base, head = served
    monkeypatch.setattr(share._Handler, "timeout", 0.3)
    remote = share.RemoteDatabase(base, "1234", db.path.parent / "cache")
    try:
        remote.ping()
        time.sleep(0.8)                           # the kept-open connection closed by the server meanwhile
        assert remote.ping()["auth"] and remote.online
    finally:
        remote.close()


def test_requests_that_make_no_sense_are_not_server_errors(served):
    db, server, base, head = served
    huge = "9" * 25
    assert _ask(base, f"/api/photo/{huge}", headers=head)[0] == 404
    assert _ask(base, f"/api/file/{huge}/file", headers=head)[0] == 404
    assert _ask(base, "/api/db", b"[1, 2]", {**head, "Content-Type": "application/json"})[0] == 400
    for body in (b"[1, 2]", b'{"key": 5}', b'"1234"'):
        assert _ask(base, "/api/login", body)[0] == 400
    assert _ask(base, "/api/login", json.dumps({"key": "1234"}).encode())[0] == 200


def test_wrong_passwords_are_answered_slowly_one_at_a_time(served, monkeypatch):
    db, server, base, head = served
    monkeypatch.setattr(share._Handler, "WRONG_KEY_DELAY", 0.3)
    codes = []

    def guess(k):
        codes.append(_ask(base, "/api/login", json.dumps({"key": f"{k:06d}"}).encode())[0])
    t = time.monotonic()
    guesses = [threading.Thread(target=guess, args=(k,)) for k in range(4)]
    for g in guesses:
        g.start()
    for g in guesses:
        g.join()
    assert codes == [401] * 4 and time.monotonic() - t >= 4 * 0.3 - 0.05
    # a wrong 접속 토큰 waits as well (it is the password, hashed) — no token at all (not logged in yet) does not
    t = time.monotonic()
    pinged = json.loads(_ask(base, "/api/ping", headers={"X-Fundus-Token": "0" * 64})[1])
    assert not pinged["auth"] and time.monotonic() - t >= 0.25
    t = time.monotonic()
    assert not json.loads(_ask(base, "/api/ping")[1])["auth"]
    assert _ask(base, "/api/login", json.dumps({"key": "1234"}).encode())[0] == 200
    assert _ask(base, "/api/patients", headers=head)[0] == 200
    assert time.monotonic() - t < 0.25            # the right password, or none, never waits


def test_the_viewer_waits_once_for_a_server_that_does_not_answer(tmp_path):
    mute = socket.socket()
    mute.bind(("127.0.0.1", 0))
    mute.listen(8)                                # takes connections, never answers (a computer that froze)
    accepted = []
    stop = threading.Event()

    def take():
        mute.settimeout(0.1)
        while not stop.is_set():
            try:
                accepted.append(mute.accept()[0])
            except OSError:
                pass
    threading.Thread(target=take, daemon=True).start()
    remote = share.RemoteDatabase(f"127.0.0.1:{mute.getsockname()[1]}", "1234", tmp_path / "c", timeout=0.6)
    try:
        t = time.monotonic()
        with pytest.raises(share.ShareError):
            remote.request("GET", "/api/rev")
        took = time.monotonic() - t
        assert 0.5 < took < 1.1, took             # once: 0.6 s (before 0.13.85 twice as long, a new connection)
        assert len(accepted) == 1 and not remote.online
    finally:
        stop.set()
        remote.close()
        for c in accepted:
            c.close()
        mute.close()


def test_the_page_tells_a_server_that_stopped_answering(web_served, web_browser):
    """/api/rev never answered (as a server whose computer froze): "끊김" within the 8-second limit, one ask at a
    time (not one more every 4 s); answered again: "서버 연결"."""
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.waitForFunction(() => /서버 연결/.test(document.querySelector('#stConn').textContent), null, {timeout: 10000});
    let hung = true, waiting = 0, most = 0;
    const isRev = r => r.url().includes('/api/rev');
    page.on('request', r => { if (isRev(r)) { waiting++; most = Math.max(most, waiting); } });
    page.on('requestfailed', r => { if (isRev(r)) waiting--; });
    page.on('requestfinished', r => { if (isRev(r)) waiting--; });
    await page.route('**/api/rev*', async route => {
      if (!hung) return route.continue();
      while (hung) await new Promise(r => setTimeout(r, 100));     // (the page gives up on it meanwhile)
      await route.abort().catch(() => {});
    });
    const t0 = Date.now();
    await page.waitForFunction(() => /끊김/.test(document.querySelector('#stConn').textContent), null, {timeout: 20000});
    out.shown = Date.now() - t0;
    await page.waitForTimeout(9000);
    out.most = most;
    hung = false;
    await page.waitForFunction(() => !/끊김/.test(document.querySelector('#stConn').textContent), null, {timeout: 20000});
    out.back = await page.textContent('#stConn');
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base, timeout=120)
    assert not out["errors"], out
    assert out["shown"] < 14000                   # 4 s (the next look) + 8 s (the limit)
    assert out["most"] == 1, out                  # one ask at a time
    assert "서버 연결" in out["back"]


def test_montage_with_both_eyes_picked_asks_for_one_eye(web_served, web_browser):
    """Simple shows OD | OS of 김민수: [Montage] asks for photos of one eye at once — nothing sent to be refused
    (an error in the browser's console), and [몽타주 만들기] off until two are chosen."""
    ref = web_served.db.find_patient("20260115001")["id"]
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], ref = process.argv[3], out = {errors: [], refused: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}});
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('response', r => { if (r.url().includes('/api/tool/montage/open')) out.refused.push(r.status()); });
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick(`#ptable tbody tr[data-ref="${ref}"]`);
    await page.waitForTimeout(800);
    await page.click('[data-key="montage"]');
    await page.waitForSelector('.mt-picker');
    await page.waitForTimeout(300);
    const go = '.mt-card .tw-row button.primary';
    out.status = await page.$eval('.mt-card .tw-status', e => e.textContent);
    out.off = await page.$eval(go, e => e.disabled);
    out.chosen = await page.$$eval('.mt-picker .picker-th.on', t => t.length);
    const n = await page.$$eval('.mt-picker .picker-th', t => t.length);
    out.n = n;
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base, str(ref), timeout=120)
    assert not out["errors"], out
    assert out["refused"] == [], out              # not asked (and refused) first
    assert "섞여" in out["status"] and out["off"] and out["chosen"] == 0, out
