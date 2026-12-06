"""0.13.37: EMR 연동 — the patient the hospital's EMR hands over (emrlink.py · ui/emr.py):
start arguments · fundusviewer:// · http://127.0.0.1 · a patient file · the EMR's screen."""
import json
import os
import sys
import time

import pytest

from fundusview import emrlink as E
from fundusview.db import Database

HONG = {"patient_id": "12345", "name": "홍길동", "birth_date": "1980-01-01", "sex": "M"}


def test_values_in_a_row_and_under_the_names_an_emr_uses():
    assert E.parse_words(["12345", "홍길동", "19800101", "M"]) == HONG
    assert E.parse_words(["12345", "남", "1980.1.1", "홍길동"]) == HONG
    assert E.parse_words(["12345"]) == {"patient_id": "12345"}
    assert E.parse_words([]) is None and E.parse_words(["", " "]) is None
    assert E.patient_fields({"차트번호": " 12345 ", "환자명": "홍길동", "생년월일": "800101", "성별": "남자"}) == HONG
    assert E.patient_fields({"Chart_No": "7", "PName": "Kim", "DOB": "나중에", "Gender": "?"}) == {"patient_id": "7", "name": "Kim"}
    assert E.patient_fields({"name": "홍길동"}) is None            # no ID: no patient


def test_url():
    assert E.parse_url("fundusviewer://open?id=12345&name=%ED%99%8D%EA%B8%B8%EB%8F%99&birth=19800101&sex=M") == HONG
    assert E.parse_url("fundusviewer://open?id=12345&name=홍길동&birth=1980-01-01&sex=남") == HONG
    assert E.parse_url("fundusviewer://12345/") == {"patient_id": "12345"}
    assert E.parse_url("fundusviewer:open/A-77") == {"patient_id": "A-77"}
    assert E.parse_url("/open?chartno=55") == {"patient_id": "55"}
    assert E.parse_url("fundusviewer://open") is None and E.parse_url("fundusviewer://open?name=x") is None
    assert E.parse_words(["FundusViewer://open?id=9"]) == {"patient_id": "9"}     # what Windows starts the exe with


@pytest.mark.parametrize("text", [
    '{"id": "12345", "name": "홍길동", "birth": "1980-01-01", "sex": "M"}',
    '{"patient": {"ChartNo": "12345", "Name": "홍길동", "Birth": "19800101", "Sex": "남"}}',
    "[PATIENT]\n차트번호=12345\n환자명=홍길동\n생년월일=1980.01.01\n성별=남\n",
    "ID: 12345\r\nName: 홍길동\r\nBirth: 1980/01/01\r\nSex: M\r\n",
    "12345,홍길동,19800101,M",
    "12345|홍길동|1980-01-01|남",
    "id\tname\tbirth\tsex\n12345\t홍길동\t19800101\tM",
    "<patient><PatientID>12345</PatientID><Name>홍길동</Name><Birth>19800101</Birth><Sex>M</Sex></patient>",
])
def test_patient_file_forms(text):
    assert E.parse_text(text) == HONG


def test_patient_file_encodings(tmp_path):
    for i, enc in enumerate(("utf-8", "utf-8-sig", "cp949", "utf-16")):
        f = tmp_path / f"p{i}.txt"
        f.write_bytes("12345,홍길동,19800101,M".encode(enc))
        assert E.read_file(f) == HONG, enc
    assert E.read_file(tmp_path / "none.txt") is None and E.parse_text("") is None
    assert E.parse_text("# 주석뿐") is None


def test_screen_text():
    title = "의사랑 - [진료실]  차트번호: 12345  환자명: 홍길동 (남/45세)  생년월일 1980-01-01  성별: 남"
    assert E.parse_screen(title) == HONG
    assert E.parse_screen("진료실 - 12345 홍길동 (M/45)") == {"patient_id": "12345", "name": "홍길동"}
    # a date or a telephone number is not a chart number
    assert E.parse_screen("접수 2026-12-06  010-1234-5678") is None
    assert E.parse_screen("") is None and E.parse_screen("대기 환자 없음") is None
    rx = r"No\s*(?P<id>\d+)\s*/\s*(?P<name>\S+)"
    assert E.parse_screen("진료 No 778 / 김영희 님", rx) == {"patient_id": "778", "name": "김영희"}
    assert E.parse_screen("진료 12345 홍길동", rx) is None        # the user's rule, and nothing else
    assert E.parse_screen("진료 778", r"진료 (\d+)") == {"patient_id": "778"}
    assert E.parse_screen("진료 778", "((") is None
    assert E.pattern_error("((") and E.pattern_error("abc") and not E.pattern_error(rx) and not E.pattern_error("")


def test_not_windows_answers_with_nothing(tmp_path):
    if sys.platform == "win32":
        pytest.skip("Windows")
    assert E.window_texts("") == []
    with pytest.raises(E.OcrError):
        E.ocr_image(tmp_path / "x.png")
    with pytest.raises(OSError):
        E.register_url_scheme()
    assert not E.url_scheme_registered()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_reads_window_texts():
    """On Windows: a window of another kind than Qt's (a plain Win32 one, as an EMR's) is found by its
    title, with its place on the screen."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                       wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    WS_VISIBLE, WS_POPUP = 0x10000000, 0x80000000
    hwnd = user32.CreateWindowExW(0, "STATIC", "EMRTEST 차트번호: 24680 환자명: 홍길동", WS_VISIBLE | WS_POPUP,
                                  40, 50, 320, 60, None, None, None, None)
    assert hwnd
    try:
        found = E.window_texts("emrtest", controls=False)
        assert found, [t for t, _r, _x in E.window_texts("", controls=False)]
        title, rect, _texts = found[0]
        assert E.parse_screen(title) == {"patient_id": "24680", "name": "홍길동"}
        assert rect == (40, 50, 320, 60)
        assert E.window_texts("no such window 987654") == []
    finally:
        user32.DestroyWindow(hwnd)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_ocr_reads_a_picture(tmp_path):
    """On Windows: a picture of a chart number is read by Windows' OCR where a language for it is
    installed (said in the skip when not)."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (900, 160), "white")
    ImageDraw.Draw(img).text((60, 40), "Chart No 24680", fill="black", font=ImageFont.truetype("arial.ttf", 64))
    assert (np.asarray(img)[..., 0] < 100).sum() > 2000            # (the letters are in the picture)
    path = tmp_path / "ocr.png"
    img.save(path)
    try:
        text = E.ocr_image(path)
    except E.OcrError as exc:
        pytest.skip(f"OCR: {exc}")
    assert E.parse_screen(text) == {"patient_id": "24680"}, repr(text)


# -- the running viewer ------------------------------------------------------------------------------------
def _window(tmp_path, **settings):
    from fundusview.config import Settings
    from fundusview.ui.main_window import MainWindow

    db = Database(tmp_path / "lib" / "fundus.db")
    s = Settings(library_dir=str(tmp_path / "lib"), watch_folders=[], watch_on_startup=False, **settings)
    return MainWindow(s, db), db


def _wait(app, cond, timeout=6.0):
    end = time.time() + timeout
    while not cond() and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    return cond()


def test_handed_over_patient_is_registered_and_opened(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from fundusview.ui import dialogs

    app = QApplication.instance() or QApplication([])
    w, db = _window(tmp_path)
    try:
        w.show()
        w.receive_patient(dict(HONG), "args")
        p = db.find_patient("12345")
        assert p is not None and (p["name"], p["birth_date"], p["sex"]) == ("홍길동", "1980-01-01", "M")
        assert w._patient_ref == p["id"] and "홍길동" in w.banner.text() and "EMR 환자 (실행 인자)" in w.lbl_status.text()
        # the same number under another name: the registered patient stays as it is, and it is said
        w.receive_patient({"patient_id": "12345", "name": "김철수"}, "file")
        assert db.find_patient("12345")["name"] == "홍길동" and "⚠" in w.lbl_status.text()
        # under names of the EMR's own, with a blank filled in
        w.receive_patient({"patient_id": "777"}, "url")
        w.receive_patient({"id": "777", "name": "이영희"}, "http")
        assert db.find_patient("777")["name"] == "이영희" and w._patient_ref == db.find_patient("777")["id"]
        w.receive_patient({"name": "번호없음"}, "http")            # no ID: nothing
        assert len(db.list_patients()) == 2

        # read off the screen: a registered patient opens at once; one that is not is asked first
        w.receive_patient({"patient_id": "12345"}, "screen")
        assert w._patient_ref == p["id"]
        asked = []

        def fake_exec(dlg):
            asked.append((dlg.windowTitle(), dlg.pid.text(), dlg.name.text()))
            return 0                                             # 취소
        monkeypatch.setattr(dialogs.PatientInputDialog, "exec", fake_exec)
        w.receive_patient({"patient_id": "99999", "name": "오독"}, "screen")
        assert asked == [("EMR 화면에서 읽은 환자", "99999", "오독")] and db.find_patient("99999") is None
        w.settings.emr_confirm = False
        w.receive_patient({"patient_id": "99999", "name": "오독"}, "screen")
        assert db.find_patient("99999") is not None and len(asked) == 1
    finally:
        w.close()
        app.processEvents()


def test_second_start_hands_its_patient_to_the_running_viewer(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from fundusview.ui import emr

    monkeypatch.setenv("FUNDUSVIEW_HOME", str(tmp_path / "home"))
    app = QApplication.instance() or QApplication([])
    assert not emr.send_to_running(HONG)                          # nobody is running
    w, db = _window(tmp_path)
    try:
        w.show()
        assert w.emr.listen_instance()

        def start(fields):                    # (another start of the program: not this thread's event loop)
            import threading
            out = []
            t = threading.Thread(target=lambda: out.append(emr.send_to_running(fields)))
            t.start()
            assert _wait(app, lambda: not t.is_alive(), 10)
            return out[0]

        assert start(HONG)
        assert _wait(app, lambda: db.find_patient("12345") is not None)
        assert w._patient_ref == db.find_patient("12345")["id"]
        # only with the key of this viewer's start
        port = json.loads(emr.instance_file().read_text(encoding="utf-8"))["port"]
        assert w.emr.answer_http("GET", "/open?id=666&key=wrong", b"", w.emr._inst_key)[0].startswith("403")
        assert port and db.find_patient("666") is None
        assert start(None)                                        # a start without a patient: to the front
        _wait(app, lambda: False, 0.2)
        assert len(db.list_patients()) == 1
    finally:
        w.close()
        app.processEvents()
    assert not emr.send_to_running(HONG) and not emr.instance_file().exists()   # closed: no longer listening


def test_local_address_and_patient_folder(tmp_path):
    import socket
    import threading
    import urllib.parse
    import urllib.request

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    drop = tmp_path / "emr"
    drop.mkdir()
    (drop / "old.txt").write_text("555,예전환자", encoding="utf-8")   # there before: not a new patient
    w, db = _window(tmp_path, emr_http_port=port, emr_folder=str(drop))
    try:
        w.show()
        w.emr.apply()
        got = {}

        def call(path, data=None):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", data=data, timeout=5) as r:
                    got[path] = (r.status, json.loads(r.read() or b"{}"), r.headers.get("Access-Control-Allow-Origin"))
            except urllib.error.HTTPError as exc:
                got[path] = (exc.code, json.loads(exc.read() or b"{}"), None)

        def ask(path, data=None):
            t = threading.Thread(target=call, args=(path, data))
            t.start()
            assert _wait(app, lambda: not t.is_alive())
            return got[path]

        q = urllib.parse.urlencode({"id": "12345", "name": "홍길동", "birth": "19800101", "sex": "M"})
        status, body, cors = ask("/open?" + q)
        assert status == 200 and body["ok"] and body["patient_id"] == "12345" and cors == "*"
        assert _wait(app, lambda: db.find_patient("12345") is not None)
        assert db.find_patient("12345")["name"] == "홍길동"
        assert ask("/ping")[0] == 200 and ask("/open")[0] == 400 and ask("/library")[0] == 404
        assert ask("/patient", data='{"chartno": "888", "name": "박"}'.encode())[0] == 200
        assert _wait(app, lambda: db.find_patient("888") is not None)

        # 환자 파일: a file written into the folder (CP949, as a 한글 Windows EMR writes)
        w.emr._folder_timer.setInterval(50)
        assert db.find_patient("555") is None
        (drop / "patient.ini").write_bytes("[PATIENT]\r\n차트번호=4242\r\n환자명=최민수\r\n".encode("cp949"))
        assert _wait(app, lambda: db.find_patient("4242") is not None)
        assert db.find_patient("4242")["name"] == "최민수" and w._patient_ref == db.find_patient("4242")["id"]
        time.sleep(0.05)
        (drop / "patient.ini").write_bytes("[PATIENT]\r\n차트번호=4243\r\n환자명=정다은\r\n성별=여\r\n".encode("cp949"))
        os.utime(drop / "patient.ini", (time.time() + 2, time.time() + 2))     # (written again)
        assert _wait(app, lambda: db.find_patient("4243") is not None)
        assert db.find_patient("555") is None

        # the port given up in 설정: nobody answers there any more
        w.settings.emr_http_port = 0
        w.emr.apply()
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
    finally:
        w.close()
        app.processEvents()


def test_watching_the_screen_takes_a_patient_read_twice(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from fundusview.ui import emr

    app = QApplication.instance() or QApplication([])
    w, db = _window(tmp_path, emr_screen="text", emr_window="의사랑", emr_auto=True, emr_confirm=False)
    title = {"t": "의사랑 - 대기"}
    monkeypatch.setattr(emr.emrlink, "window_texts", lambda match, **k: [(title["t"], (0, 0, 800, 600), [])])
    try:
        w.show()
        w.emr.apply()
        assert w.emr._screen_timer.isActive()
        w.emr._screen_timer.stop()                                # (the test ticks by hand)
        w.emr._watch_screen()
        title["t"] = "의사랑 - 차트번호 2468 환자명 한지민"
        w.emr._watch_screen()
        assert db.find_patient("2468") is None                    # read once: not yet
        w.emr._watch_screen()
        p = db.find_patient("2468")
        assert p is not None and p["name"] == "한지민" and w._patient_ref == p["id"]
        w._set_patient(None)
        w.emr._watch_screen()
        assert w._patient_ref is None                             # the same patient is not pushed again
        # [EMR 화면에서 환자 읽기] (F9) reads now
        w.read_emr_screen()
        assert w._patient_ref == p["id"]
        fields, text = emr.read_screen(w.settings)
        assert fields["patient_id"] == "2468" and "의사랑" in text
        assert w.act_emr_read.shortcut().toString() == "F9"
    finally:
        w.close()
        app.processEvents()


def test_settings_tab_and_start_arguments(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QTabWidget

    from fundusview.config import Settings
    from fundusview.ui.dialogs import SettingsDialog

    app = QApplication.instance() or QApplication([])
    s = Settings(library_dir=str(tmp_path / "lib"))
    dlg = SettingsDialog(s)
    tabs = dlg.findChild(QTabWidget)
    assert "EMR 연동" in [tabs.tabText(i) for i in range(tabs.count())]
    dlg.emr_http_port.setValue(17800)
    dlg.emr_folder.setText(str(tmp_path))
    dlg.emr_screen.setCurrentIndex(dlg.emr_screen.findData("ocr"))
    dlg.emr_window.setText("차트")
    dlg.emr_pattern.setText("((")
    dlg._emr_rect = [10, 20, 300, 40]
    dlg._emr_test()
    assert "정규식" in dlg.emr_out.text()
    dlg.emr_pattern.setText(r"(?P<id>\d+)")
    dlg.apply()
    assert (s.emr_http_port, s.emr_folder, s.emr_screen, s.emr_window, s.emr_rect) == \
        (17800, str(tmp_path), "ocr", "차트", "10,20,300,40")
    path = tmp_path / "settings.json"
    s.save(path)
    again = Settings.load(path)
    assert again.emr_rect == "10,20,300,40" and again.emr_pattern == r"(?P<id>\d+)" and again.emr_confirm
    dlg.deleteLater()
    app.processEvents()
