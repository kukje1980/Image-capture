"""관리 on the web page (fundusview/webtools/admin.py · fundusview/web/t_admin.js): 설정 · DICOM (PACS) ·
워크리스트 · 가져오기 실패 목록 · 데이터베이스 관리 · 카메라 각도 보정 · 진단 파일 · 감시 폴더 지금 검사 ·
프로그램 정보 — the server's answers, and each window opened on the page."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

import pytest

from fundusview.config import config_dir

T = "/api/tool/admin/"


@pytest.fixture
def kept_settings_file():
    """설정 saved by a test (no program listening: the action saves them) — the file as it was afterwards."""
    path = config_dir() / "settings.json"
    before = path.read_bytes() if path.exists() else None
    yield path
    if before is None:
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(before)


def _error(client, path, body=None):
    status, data, _ = client.raw(path, body)
    return status, json.loads(data)


def _values(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _values(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _values(v)
    else:
        yield obj


def _wait(fn, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError("timed out")


def _photos_with_patient(db):
    return db._all("SELECT * FROM images WHERE patient_ref IS NOT NULL ORDER BY id")


# =============================================================================================================
# 설정
# =============================================================================================================
def test_settings_round_trip_and_the_program_is_told_what_they_were(web_served, tmp_path):
    c, s = web_served, web_served.settings
    d = c.get(T + "settings")
    assert d["library"] == str(s.library) and d["share"]["key"] != s.share_key
    assert s.share_key not in list(_values(d))                       # the 접속 암호 never goes to the page
    assert d["choices"]["profiles"][0][0] == "auto" and d["share"]["key"] == "●●●●●●"
    told = []
    c.server.hooks["settings"] = told.append
    cam = tmp_path / "reticam"
    cam.mkdir()
    before_watch = [f.path for f in s.watch_folders]
    share = (s.share_mode, s.share_port, s.share_key, s.server_url)
    body = {**d["values"], "watch_folders": d["watch_folders"] + [
                {"path": str(cam), "profile": "reticam", "recursive": True, "action": "copy", "polling": False,
                 "enabled": True}],
            "clinic_name": "○○안과의원", "stable_seconds": 3.5, "date_order": "dmy", "thumb_kind": False,
            "pseudo_af": True,
            "hidden_tools": ["negative", "no-such-button"], "custom_sidecar_keys": ["PtNo = 환자 ID"],
            "pacs_host": "10.0.0.9", "pacs_port": "11112", "pacs_ae": "PACS", "dicom_ae": "fundus",
            # what the page may not change — sent anyway
            "share_key": "hacked", "share_mode": "client", "server_url": "http://elsewhere:8765",
            "library_dir": str(tmp_path / "other")}
    r = c.post(T + "save_settings", body)
    assert r["ok"]
    assert len(told) == 1
    old = told[0]
    assert old["web"] is True and old["lib"] == str(s.library) and old["share"] == share
    assert [f.path for f in old["watch"]] == before_watch and "view" in old
    assert s.clinic_name == "○○안과의원" and s.stable_seconds == 3.5 and s.date_order == "dmy"
    assert s.thumb_kind is False and s.hidden_tools == ["negative"]
    assert d["values"]["pseudo_af"] is False and s.pseudo_af is True      # 모의 자가형광 단추 (0.13.58)
    assert s.custom_sidecar_keys == ["PtNo = 환자 ID"]
    assert (s.pacs_host, s.pacs_port, s.pacs_ae, s.dicom_ae) == ("10.0.0.9", 11112, "PACS", "FUNDUS")
    assert str(cam) in [f.path for f in s.watch_folders]
    assert (s.share_mode, s.share_port, s.share_key, s.server_url) == share        # 공유: not from a browser
    assert str(s.library) == old["lib"]
    again = c.get(T + "settings")
    assert again["values"]["clinic_name"] == "○○안과의원"
    assert any(f["path"] == str(cam) and f["profile"] == "reticam" for f in again["watch_folders"])


def test_export_settings_and_the_procbar_of_the_viewer(web_served):
    """설정 → 일반 → 내보내기 (형식 · 파일 이름 · 폴더, 0.13.41) is set from the page; the 영상 처리 툴바's 샘플 · 광각
    비교 (0.13.43) are among the buttons that can be hidden, in the viewer's order."""
    from fundusview import exportphoto

    c, s = web_served, web_served.settings
    d = c.get(T + "settings")
    assert [k for k, _ in d["choices"]["export_format"]] == list(exportphoto.FORMATS)
    keys = [x[0] for x in d["choices"]["procbar"] if x]
    assert keys.index("tool:pin") < keys.index("samples") < keys.index("wide_compare") < keys.index("undo")
    assert "chan:af" not in keys                     # (모의 AF: its own check box, as ui/dialogs — toolbars.OPTIONAL)
    r = c.post(T + "save_settings", {**d["values"], "export_format": "png", "export_name": "{id}_{eye}",
                                     "export_dir": "", "hidden_tools": ["wide_compare"]})
    assert r["ok"] and (s.export_format, s.export_name) == ("png", "{id}_{eye}") and s.hidden_tools == ["wide_compare"]
    assert c.get(T + "settings")["values"]["export_name"] == "{id}_{eye}"


def test_settings_are_saved_when_no_program_listens(web_served, kept_settings_file):
    from fundusview.config import Settings

    c = web_served
    d = c.get(T + "settings")
    c.post(T + "save_settings", {**d["values"], "watch_folders": d["watch_folders"], "clinic_info": "02-000-0000"})
    assert Settings.load(kept_settings_file).clinic_info == "02-000-0000"


def test_a_folder_the_server_does_not_have_is_said_and_nothing_changes(web_served, tmp_path):
    c, s = web_served, web_served.settings
    d = c.get(T + "settings")
    told = []
    c.server.hooks["settings"] = told.append
    gone = tmp_path / "no" / "such" / "folder"
    status, j = _error(c, T + "save_settings", {**d["values"], "clinic_name": "바뀌면 안 됨", "watch_folders":
                                                  d["watch_folders"] + [{"path": str(gone)}]})
    assert status == 400 and j["user"] and "찾을 수 없습니다" in j["error"]
    assert s.clinic_name != "바뀌면 안 됨" and not told
    inside = s.library / "inbox"
    status, j = _error(c, T + "save_settings", {**d["values"], "inbox_dir": str(inside),
                                                  "watch_folders": d["watch_folders"]})
    assert status == 400 and "라이브러리" in j["error"]
    looked = c.get(T + "check_folder?path=" + quote(str(gone)))
    assert looked["ok"] is False and looked["text"]
    cam = tmp_path / "MicroClearClient"
    cam.mkdir()
    looked = c.get(T + "check_folder?path=" + quote(str(cam)))
    assert looked["ok"] and looked["profile"] == "apollo"


def test_the_file_name_rules_and_the_sidecar_keys_are_tried(web_served):
    c = web_served
    r = c.post(T + "test_name", {"name": "12345_홍길동_20240305_OD.jpg", "profile": "generic",
                                 "patterns": [r"^(?P<pid>\d+)_(?P<name>[가-힣]+)_(?P<date>\d{8})_(?P<eye>OD|OS)", "(bad"]})
    got = dict(r["fields"])
    assert "12345" in got.values() and "홍길동" in got.values()
    assert len(r["bad"]) == 1 and r["bad"][0].startswith("(bad")
    r = c.post(T + "test_sidecar", {"keys": ["PtNo = 환자 ID", "nonsense"], "order": "dmy",
                                    "text": "PtNo=777; ShotDate=03/10/2026"})
    assert r["bad"] and r["tried"] and "777" in dict(r["fields"]).values()


# =============================================================================================================
# DICOM
# =============================================================================================================
def test_the_dicom_file_is_the_one_the_viewer_writes(web_served, tmp_path):
    pytest.importorskip("pydicom")
    from fundusview import dicomnet

    c, db = web_served, web_served.db
    for row in _photos_with_patient(db)[:2]:
        status, data, head = c.raw(T + f"dicom_file?id={row['id']}")
        assert status == 200 and head["Content-Type"] == "application/dicom"
        assert "attachment" in head["Content-Disposition"]
        patient = db.get_patient(row["patient_ref"])
        order = dicomnet.order_of(db.order_for(patient["patient_id"], row["exam_date"] or ""))
        want = dicomnet.save_dicom(dicomnet.item_of(row, patient, order), c.settings, tmp_path / "want.dcm")
        assert data == want.read_bytes()
    status, j = _error(c, T + "dicom_file?id=999999")
    assert status == 404


def test_dicom_send_runs_on_the_server_and_the_photos_remember_it(web_served, monkeypatch):
    from fundusview import dicomnet

    c, s, db = web_served, web_served.settings, web_served.db
    ids = [r["id"] for r in _photos_with_patient(db)[:3]]
    q = T + "dicom_items?ids=" + ",".join(map(str, ids))
    r = c.get(q)
    assert not r["can_send"] and "설정되지 않았습니다" in r["head"]
    status, j = _error(c, T + "dicom_send", {"ids": ids})
    assert status == 400 and j["user"]
    s.pacs_host, s.pacs_port, s.pacs_ae = "127.0.0.1", 11112, "PACS"
    sent = []

    def fake_send(settings, items, progress=None, cancelled=None, timeout=15.0):
        out = []
        for i, item in enumerate(items):
            progress(i, len(items), None)
            sent.append(item.image_id)
            res = dicomnet.SendResult(item.image_id, i != 1, "" if i != 1 else "거부됨", f"1.2.3.{i}")
            out.append(res)
            progress(i + 1, len(items), res)
        return out

    monkeypatch.setattr(dicomnet, "send", fake_send)
    r = c.get(q)
    assert r["can_send"] and len(r["rows"]) == 3 and all(x["patient"] for x in r["rows"])
    job = c.post(T + "dicom_send", {"ids": ids})
    done = _wait(lambda: (lambda j: j if j["finished"] else None)(c.get(T + "dicom_job?job=" + job["job"])))
    assert sent == ids and done["done"] == 3
    assert done["states"][str(ids[0])][1] == "ok" and done["states"][str(ids[1])][1] == "bad"
    assert done["again"] and "실패 1장" in done["head"]
    meta = json.loads(db.get_image(ids[0])["meta_json"])
    assert meta["dicom_sent"]["sop_uid"] == "1.2.3.0"
    assert "dicom_sent" not in json.loads(db.get_image(ids[1])["meta_json"] or "{}")
    assert c.changes                                   # the screens were told
    status, _, _ = c.raw(T + "dicom_job?job=nope")
    assert status == 404


def test_the_worklist_and_opening_its_patient(web_served, monkeypatch):
    from fundusview import dicomnet

    c, s, db = web_served, web_served.settings, web_served.db
    r = c.get(T + "worklist?day=2026-12-03")
    assert r["configured"] is False and r["orders"] == []
    s.mwl_host, s.mwl_port, s.mwl_ae = "127.0.0.1", 11112, "MWL"
    order = dicomnet.Order(patient_id="WL-0001", name="홍길동", pn="Hong^Gildong=홍^길동", birth_date="1950-01-02",
                           sex="M", date="2026-12-03", time="09:30:00", modality="OP", accession="A123",
                           description="Fundus photo", physician="김의사")
    monkeypatch.setattr(dicomnet, "find_worklist", lambda settings, day, *a, **k: [order] if day == "2026-12-03" else [])
    r = c.get(T + "worklist?day=2026-12-03")
    assert r["configured"] and len(r["orders"]) == 1
    o = r["orders"][0]
    assert o["state"] == "새 환자" and o["sex_text"] == "남" and o["accession"] == "A123"
    opened = c.post(T + "worklist_open", {"order": o})
    p = db.find_patient("WL-0001")
    assert p is not None and opened["ref"] == p["id"] and p["name"] == "홍길동"
    kept = dicomnet.order_of(db.order_for("WL-0001", "2026-12-03"))
    assert kept.accession == "A123" and kept.pn == "Hong^Gildong=홍^길동"
    assert c.get(T + "worklist?day=2026-12-03")["orders"][0]["state"].startswith("등록된 환자")
    assert c.get(T + "worklist?day=2026-12-04")["orders"] == []
    status, _ = _error(c, T + "worklist?day=../../etc")
    assert status == 400
    status, j = _error(c, T + "worklist_open", {"order": {"name": "이름만"}})
    assert status == 400 and j["user"]


def test_dicom_echo_says_what_is_missing(web_served):
    r = web_served.post(T + "dicom_echo", {"what": "pacs", "pacs_host": "", "pacs_port": 104, "pacs_ae": ""})
    assert r["ok"] is False and "서버 주소" in r["text"]


# =============================================================================================================
# 가져오기 실패 목록 · 가져오기 기록 · 감시 폴더 지금 검사
# =============================================================================================================
def test_the_failed_list_is_retried_and_dropped_only_for_files_on_it(web_served, tmp_path):
    c, db = web_served, web_served.db
    bad = tmp_path / "broken.jpg"
    bad.write_bytes(b"\xff\xd8 not a photo")
    other = tmp_path / "elsewhere" / "gone.jpg"
    db.mark_seen(str(bad), bad.stat().st_size, bad.stat().st_mtime, "error", None, "사진을 읽을 수 없습니다")
    db.mark_seen(str(other), 10, 0.0, "error", None, "파일이 없습니다")
    r = c.get(T + "failed")
    assert {x["path"] for x in r["rows"]} == {str(bad), str(other)} and "2장" in r["text"]
    assert {x["folder"] for x in r["rows"]} == {str(bad.parent), str(other.parent)}
    status, j = _error(c, T + "failed_drop", {"paths": []})
    assert status == 400 and j["user"]
    assert c.post(T + "failed_drop", {"paths": [str(other), "/etc/passwd"]})["n"] == 1
    assert [x["path"] for x in c.get(T + "failed")["rows"]] == [str(bad)]
    assert c.post(T + "failed_retry", {"paths": ["/etc/passwd"]})["n"] == 0     # never a file not on the list
    n = len(c.changes)
    assert c.post(T + "failed_retry", {"paths": [str(bad)]})["n"] == 1
    _wait(lambda: len(c.changes) >= n + 2)              # (the answer, and the thread when it is through)
    assert [x["path"] for x in c.get(T + "failed")["rows"]] == [str(bad)]       # failed again: back on the list
    log = c.get(T + "import_log")["rows"]
    assert log and {"at", "level", "message", "path"} <= set(log[0])


def test_scan_asks_the_program_running_the_server(web_served):
    c = web_served
    status, j = _error(c, T + "scan", {})
    assert status == 400 and j["user"]
    asked = []
    c.server.hooks["scan"] = lambda: asked.append(1)
    r = c.post(T + "scan", {})
    assert asked == [1] and r["ok"] and "검사합니다" in r["text"]


# =============================================================================================================
# 데이터베이스 관리 · 사진 파일 백업
# =============================================================================================================
def test_database_check_backup_and_going_back(web_served):
    from fundusview import dbadmin

    c, lib = web_served, web_served.settings.library
    d = c.get(T + "dbadmin")
    assert d["report"]["ok"] and d["keep"] == dbadmin.KEEP and d["folder"] == str(dbadmin.backup_dir(lib))
    d = c.get(T + "dbadmin?files=1")
    assert any("모두 제자리에" in x for x in d["report"]["lines"]) and isinstance(d["findings"], list)
    d = c.post(T + "db_backup", {})
    assert len(d["backups"]) == 1 and d["note"].startswith("백업했습니다")
    b = d["backups"][0]
    assert b["patients"] > 0 and b["images"] > 0
    d = c.post(T + "db_restore", {"name": b["name"]})
    assert d["pending"] == b["name"] and dbadmin.pending_restore(lib).name == b["name"]
    assert len(d["backups"]) == 2                       # (what there was, among the backups too)
    d = c.post(T + "db_restore_cancel", {})
    assert d["pending"] is None and dbadmin.pending_restore(lib) is None
    status, _ = _error(c, T + "db_restore", {"name": "../fundus.db"})
    assert status == 404


def test_photo_backup_to_a_folder_of_the_server(web_served, tmp_path, kept_settings_file):
    c = web_served
    d = c.get(T + "dbadmin")
    assert not d["photo"]["ready"] and d["photo"]["lines"][0][1] == "warn"
    status, j = _error(c, T + "photo_dest", {"folder": str(tmp_path / "not-plugged-in")})
    assert status == 400 and j["user"]
    dest = tmp_path / "usb"
    dest.mkdir()
    p = c.post(T + "photo_dest", {"folder": str(dest)})["photo"]
    assert p["ready"] and p["new"] > 0 and p["dest"] == str(dest)
    job = c.post(T + "photo_backup", {})
    assert job["job"]
    done = _wait(lambda: (lambda j: j if j["finished"] else None)(c.get(T + "photo_job?job=" + job["job"])))
    assert done["tone"] == "ok" and "복사했습니다" in done["head"] and done["photo"]["new"] == 0
    assert any(dest.rglob("*.jpg"))
    again = c.post(T + "photo_backup", {})
    assert again["job"] is None and again["text"] == "모두 백업되어 있습니다"
    assert c.post(T + "photo_remind", {"on": False})["photo"]["remind"] is False


# =============================================================================================================
# 카메라 각도 보정 · 진단 파일 · 프로그램 정보
# =============================================================================================================
def test_calibration_measures_from_the_photos_and_goes_back_to_the_default(web_served, kept_settings_file):
    from fundusview import profiles

    c, s = web_served, web_served.settings
    d = c.get(T + "calibration")
    assert d["cameras"] and d["camera"] == d["cameras"][0][0] and d["lines"] and d["intro"]
    key = d["camera"]
    try:
        if d["found"]:
            r = c.post(T + "calibration_apply", {"camera": key})
            assert s.lens_curves[key] == pytest.approx(d["c"]) and profiles.lens_curve(key) is not None
        else:
            status, j = _error(c, T + "calibration_apply", {"camera": key})
            assert status == 400 and j["user"]
            s.lens_curves = {key: 1.234}
            profiles.set_lens_curves(s.lens_curves)
        r = c.post(T + "calibration_apply", {"camera": key, "reset": True})
        assert key not in s.lens_curves and profiles.lens_curve(key) is None and not r["can_reset"]
        assert r["note"] == "기본값으로 되돌렸습니다."
        status, _ = _error(c, T + "calibration?camera=nonsense")
        assert status == 400
    finally:
        profiles.set_lens_curves({})


def test_the_diagnostics_file_is_the_viewers_and_holds_no_patient(web_served, tmp_path):
    from fundusview import diagnose

    c, db = web_served, web_served.db
    status, data, head = c.raw(T + "diagnostics")
    assert status == 200 and head["Content-Type"] == "application/zip"
    assert "filename=" in head["Content-Disposition"]
    got = zipfile.ZipFile(io.BytesIO(data))
    want = zipfile.ZipFile(diagnose.build(tmp_path / "d.zip", c.settings, db, logs_from=config_dir()))
    assert sorted(got.namelist()) == sorted(want.namelist())
    text = "".join(got.read(n).decode("utf-8", "replace") for n in got.namelist())
    people = db._all("SELECT patient_id, name FROM patients")
    assert people
    for p in people:
        assert p["patient_id"] not in text and (not p["name"] or p["name"] not in text)
    assert "웹 화면" in got.read("1_프로그램과_컴퓨터.txt").decode()
    a = c.get(T + "about")
    assert a["what"] == list(diagnose.WHAT) and a["version"] and a["server"].startswith("http://")


def test_the_admin_tools_never_load_qt():
    """The sharing server stays Qt-free (as webapi.py): the admin actions, the diagnostics zip among them."""
    code = ("import sys, tempfile, pathlib\n"
            "from fundusview.webtools import admin\n"
            "from fundusview.config import Settings\n"
            "from fundusview.db import Database\n"
            "d = pathlib.Path(tempfile.mkdtemp())\n"
            "s = Settings(library_dir=str(d / 'lib'))\n"
            "db = Database(s.library / 'fundus.db')\n"
            "assert admin.diagnostics_zip(s, db, logs_from=d)\n"
            "db.close()\n"
            "print('PySide6' in sys.modules)\n")
    env = dict(os.environ)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, env=env,
                         cwd=str(Path(__file__).resolve().parents[1]))
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "False"


# =============================================================================================================
# the page: every window of 설정 ▾ (and 가져오기 ▾ → 감시 폴더 지금 검사)
# =============================================================================================================
def test_every_admin_window_opens_on_the_page(web_served, web_browser, kept_settings_file):
    web_served.server.hooks["scan"] = lambda: None
    out = web_browser(r"""
const { chromium } = require('playwright');
(async () => {
  const base = process.argv[2], out = {errors: [], titles: {}, downloads: [], toasts: []};
  const b = await chromium.launch();
  const page = await b.newPage({viewport: {width: 1366, height: 900}, acceptDownloads: true});
  page.on('pageerror', e => out.errors.push(e.message));
  page.on('dialog', d => d.accept());
  const menu = async (key, label) => {
    await page.click(`[data-key="${key}"] .caret`);
    await page.waitForSelector('#menu:not([hidden])');
    await page.locator('#menu button', {hasText: label}).first().click();
  };
  const win = async () => {
    await page.waitForSelector('.sheet.tw .tw-card');
    await page.waitForFunction(() => { const v = document.querySelector('.sheet.tw .tw-busy'); return v && v.hidden; });
    await page.waitForTimeout(250);
    return page.$eval('.sheet.tw .sheet-head b', e => e.textContent);
  };
  const close = async () => { await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('.sheet.tw')); };
  const toast = async re => {
    const h = await page.waitForFunction(re => [...document.querySelectorAll('.toast')].map(t => t.textContent).find(t => new RegExp(re).test(t)), re);
    out.toasts.push(await h.jsonValue());
  };
  try {
    await page.goto(base + '/');
    await page.fill('#key', 'test');
    await page.click('#login button');
    await page.waitForFunction(() => document.querySelectorAll('#ptable tbody tr').length > 1);
    await page.dblclick('#ptable tbody tr[data-ref]:not([data-ref="none"])');
    await page.waitForFunction(() => document.querySelectorAll('#simple .cell').length > 0);

    // 설정: every tab, then 확인
    await menu('settings', '설정…');
    out.titles.settings = await win();
    out.tabs = await page.$$eval('.sheet.tw .tw-tabs button', t => t.map(x => x.textContent));
    for (const t of out.tabs) { await page.click(`.tw-tabs button:has-text("${t}")`); await page.waitForTimeout(150); }
    out.watchRows = await page.$$eval('.adm-watch tbody tr', t => t.length);
    out.shareKey = await page.$$eval('.tw-pane input[readonly]', t => t.map(x => x.value));
    await page.click('.sheet.tw .tw-tabs button:has-text("파일명")');
    await page.fill('.tw-pane:not([hidden]) input[placeholder^="파일 이름"]', '12345_홍길동_20240305_OD.jpg');
    await page.waitForSelector('.adm-field');
    await page.click('.sheet.tw .sheet-foot button.primary');
    await page.waitForFunction(() => !document.querySelector('.sheet.tw'));
    await toast('설정을 저장했습니다|가져오기 폴더');

    await menu('settings', 'PACS로 전송');
    out.titles.dicom_send = await win();
    out.sendRows = await page.$$eval('.adm-send tbody tr', t => t.length);
    out.sendDisabled = await page.$eval('.sheet.tw .sheet-foot button.primary', e => e.disabled);
    await close();

    await menu('settings', 'DICOM 파일로 저장');
    const dl = await page.waitForEvent('download');
    out.downloads.push(dl.suggestedFilename());

    await menu('settings', '워크리스트');
    out.titles.worklist = await win();
    await page.waitForFunction(() => /설정되지 않았습니다/.test(document.querySelector('.sheet.tw .adm-line').textContent));
    await close();

    await menu('settings', '가져오기 실패 목록');
    out.titles.failed = await win();
    await page.click('.sheet.tw .tw-tabs button:has-text("가져오기 기록")');
    await page.waitForSelector('.adm-log tbody tr');
    await close();

    await menu('settings', '데이터베이스 관리');
    out.titles.dbadmin = await win();
    await page.click('.sheet.tw button:has-text("지금 백업")');
    await page.waitForSelector('.adm-item');
    await page.click('.sheet.tw button:has-text("지금 점검")');
    await page.waitForFunction(() => /제자리에/.test(document.querySelector('.adm-state').textContent));
    await page.click('.sheet.tw button:has-text("고른 백업으로 되돌리기")');
    await page.waitForFunction(() => /되돌립니다/.test(document.querySelector('.sheet.tw').textContent));
    await page.click('.sheet.tw button:has-text("되돌리기 취소")');
    await page.waitForTimeout(300);
    await close();

    await menu('settings', '카메라 각도 보정');
    out.titles.calibration = await win();
    out.calLines = await page.$$eval('.adm-state .adm-line', t => t.length);
    await close();

    await menu('settings', '다시 분석');
    await page.waitForFunction(() => /다시 분석했습니다/.test(document.body.textContent));

    await menu('settings', '진단 파일');
    out.titles.diagnostics = await win();
    const [dz] = await Promise.all([page.waitForEvent('download'), page.click('.sheet.tw .sheet-foot button.primary')]);
    out.downloads.push(dz.suggestedFilename());
    await page.waitForFunction(() => !document.querySelector('.sheet.tw'));

    await menu('settings', '프로그램 정보');
    out.titles.about = await win();
    await page.click('.sheet.tw .tw-tabs button:has-text("프로그램 정보")');
    await page.waitForFunction(() => /버전/.test(document.querySelector('.adm-about').textContent));
    await close();

    await menu('import', '감시 폴더 지금 검사');
    await toast('검사합니다');
  } catch (e) { out.errors.push('step: ' + e.message); }
  console.log(JSON.stringify(out));
  await b.close();
})();
""", web_served.base)
    assert not out["errors"], out["errors"]
    assert out["titles"] == {"settings": "설정", "dicom_send": "DICOM 전송 (PACS)", "worklist": "워크리스트",
                             "failed": "가져오기 실패 목록", "dbadmin": "데이터베이스 관리",
                             "calibration": "카메라 각도 보정", "diagnostics": "진단 파일 만들기",
                             "about": "마우스 · 단축키 · 프로그램 정보"}
    assert len(out["tabs"]) == 7 and out["watchRows"] >= 1
    assert "test" not in out["shareKey"]                            # the 접속 암호, masked
    assert out["sendRows"] >= 1 and out["sendDisabled"]             # (no PACS set up)
    assert out["downloads"][0].endswith(".dcm") and out["downloads"][1].startswith("FundusViewer_")
    assert all(n.isascii() for n in out["downloads"])
    assert out["calLines"] >= 1
    assert len(out["toasts"]) == 2
