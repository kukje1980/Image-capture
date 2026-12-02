"""Sidecars (``IMG_1.json`` / ``.txt`` beside ``IMG_1.jpg``): they leave the 가져오기 폴더 with their
photo (left behind, one was read for the next photo of the same name — the wrong patient), an old one
is not read there, one that comes after its photo still gives it its patient, and the spellings of
keys and values devices and record systems write."""
import json
import os
import time
from pathlib import Path

import pytest
from PIL import Image

from fundusview.config import ACTION_COPY, ACTION_MOVE, Settings, WatchFolder
from fundusview.db import Database
from fundusview.demo import synth_fundus
from fundusview.extract import extract_metadata
from fundusview.extract.normalize import norm_date, norm_eye, norm_sex, parse_key_values
from fundusview.importer import LATE_SIDECAR_SECONDS, STALE_SIDECAR_SECONDS, Importer
from fundusview.models import ExtractedMeta
from fundusview.watcher import ImportService

_FUNDUS = None


def photo(path: Path, mark: int = 0) -> Path:
    """A small fundus photo at ``path``; ``mark`` makes its content (and SHA) its own."""
    global _FUNDUS
    if _FUNDUS is None:
        img = synth_fundus(eye="OD", fov_deg=45, fov_type="external", size=(260, 260), seed=3)
        _FUNDUS = img if isinstance(img, Image.Image) else Image.fromarray(img)
    img = _FUNDUS.copy()
    for x in range(48):
        img.putpixel((x, 3), ((mark * 37) % 256, (mark // 7) % 256, 200))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, quality=95)
    return path


def sidecar(path: Path, **fields) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fields, ensure_ascii=False), encoding="utf-8")
    return path


def who(db: Database, image_id: int):
    row = db.get_image(image_id)
    p = db.get_patient(row["patient_ref"]) if row["patient_ref"] is not None else None
    return p["patient_id"] if p is not None else None


@pytest.fixture()
def lib(tmp_path):
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.0, rescan_seconds=0)
    db = Database(tmp_path / "lib" / "fundus.db")
    yield s, db, tmp_path
    db.close()


def inbox(tmp_path: Path, action=ACTION_MOVE) -> tuple[Path, WatchFolder]:
    drop = tmp_path / "inbox"
    drop.mkdir(parents=True, exist_ok=True)
    return drop, WatchFolder(path=str(drop), action=action)


# -- 1. a sidecar leaves the 가져오기 폴더 with its photo ---------------------------------
def test_a_sidecar_leaves_the_inbox_with_its_photo_and_is_kept_in_the_record(lib):
    s, db, tmp = lib
    drop, folder = inbox(tmp)
    sidecar(drop / "IMG_0001.json", PatientID="10001", PatientName="첫환자", Eye="OD")
    r = Importer(db, s).import_file(photo(drop / "IMG_0001.jpg", 1), folder, wait=False)
    assert r.status == "imported" and who(db, r.image_id) == "10001"
    assert list(drop.iterdir()) == []                                    # an empty inbox: all of it imported
    kept = json.loads(db.get_image(r.image_id)["meta_json"])["sidecars"]
    assert json.loads(kept["IMG_0001.json"])["PatientName"] == "첫환자"


def test_the_next_photo_of_the_same_name_does_not_get_the_last_ones_patient(lib):
    """A camera counting from IMG_0001 again: the photo that comes without a sidecar went to the
    patient of the last IMG_0001.json left in the folder."""
    s, db, tmp = lib
    drop, folder = inbox(tmp)
    imp = Importer(db, s)
    sidecar(drop / "IMG_0001.json", PatientID="10001", PatientName="첫환자")
    imp.import_file(photo(drop / "IMG_0001.jpg", 1), folder, wait=False)
    r = imp.import_file(photo(drop / "IMG_0001.jpg", 2), folder, wait=False)
    assert r.status == "imported" and who(db, r.image_id) is None       # 미분류, not 10001


def test_a_sidecar_much_older_than_its_photo_is_not_read_in_the_inbox(lib):
    s, db, tmp = lib
    drop, folder = inbox(tmp)
    old = sidecar(drop / "IMG_0002.json", PatientID="20002", PatientName="옛날")
    t = time.time() - STALE_SIDECAR_SECONDS - 600
    os.utime(old, (t, t))
    r = Importer(db, s).import_file(photo(drop / "IMG_0002.jpg", 3), folder, wait=False)
    assert who(db, r.image_id) is None and not old.exists()
    assert any("오래된 정보 파일" in row["message"] for row in db.recent_logs())
    # … but in a camera's own folder (copied from, never emptied) it is the photo's own
    drop2, folder2 = inbox(tmp / "camera", ACTION_COPY)
    old2 = sidecar(drop2 / "IMG_0003.json", PatientID="30003")
    os.utime(old2, (t, t))
    r2 = Importer(db, s).import_file(photo(drop2 / "IMG_0003.jpg", 4), folder2, wait=False)
    assert who(db, r2.image_id) == "30003" and old2.exists()


def test_a_camera_folder_keeps_its_sidecars(lib):
    s, db, tmp = lib
    drop, folder = inbox(tmp, ACTION_COPY)
    side = sidecar(drop / "IMG_0004.json", PatientID="40004")
    r = Importer(db, s).import_file(photo(drop / "IMG_0004.jpg", 5), folder, wait=False)
    assert who(db, r.image_id) == "40004" and side.exists() and (drop / "IMG_0004.jpg").exists()
    assert "sidecars" not in json.loads(db.get_image(r.image_id)["meta_json"])


def test_a_photo_sent_again_leaves_the_inbox_with_its_sidecar(lib):
    s, db, tmp = lib
    drop, folder = inbox(tmp)
    imp = Importer(db, s)
    first = imp.import_file(photo(tmp / "src" / "50005_오오_20260310_OD.jpg", 6), wait=False)
    again = drop / "IMG_0005.jpg"
    again.write_bytes((tmp / "src" / "50005_오오_20260310_OD.jpg").read_bytes())
    sidecar(drop / "IMG_0005.json", PatientID="50005")
    r = imp.import_file(again, folder, wait=False)
    assert r.status == "duplicate" and r.image_id == first.image_id
    assert list(drop.iterdir()) == []


def test_a_sidecar_two_photos_share_stays_for_the_second(lib):
    s, db, tmp = lib
    drop, folder = inbox(tmp)
    imp = Importer(db, s)
    sidecar(drop / "IMG_0006.json", PatientID="60006")
    photo(drop / "IMG_0006.jpg", 7)
    img = Image.open(drop / "IMG_0006.jpg")
    img.putpixel((0, 0), (1, 2, 3))
    img.save(drop / "IMG_0006.png")
    a = imp.import_file(drop / "IMG_0006.jpg", folder, wait=False)
    assert (drop / "IMG_0006.json").exists()                            # the .png still to be read with it
    b = imp.import_file(drop / "IMG_0006.png", folder, wait=False)
    assert who(db, a.image_id) == who(db, b.image_id) == "60006" and list(drop.iterdir()) == []


# -- 3. a sidecar that comes after its photo ---------------------------------------------
@pytest.mark.parametrize("action", [ACTION_MOVE, ACTION_COPY])
def test_a_late_sidecar_gives_its_photo_the_patient(lib, action):
    s, db, tmp = lib
    drop, folder = inbox(tmp, action)
    imp = Importer(db, s)
    r = imp.import_file(photo(drop / "IMG_0007.jpg", 8), folder, wait=False)
    row = db.get_image(r.image_id)
    assert who(db, r.image_id) is None and json.loads(row["meta_json"])["sources"]["exam_date"] == "file-time"
    side = sidecar(drop / "IMG_0007.json", PatientID="70007", PatientName="늦은도착", BirthDate="1960-05-01",
                   ExamDate="2026-03-10", Eye="OS")
    res = imp.apply_sidecar(side, folder)
    assert res is not None and res.status == "assigned" and res.image_id == r.image_id
    row = db.get_image(r.image_id)
    assert who(db, r.image_id) == "70007" and db.find_patient("70007")["birth_date"] == "1960-05-01"
    assert (row["exam_date"], row["exam_time"], row["laterality"]) == ("2026-03-10", None, "OS")
    meta = json.loads(row["meta_json"])
    assert meta["sources"]["laterality"] == "sidecar.json" and meta["late_sidecar"] == "IMG_0007.json"
    assert side.exists() == (action == ACTION_COPY)                   # the inbox: it leaves, kept in the record
    assert ("sidecars" in meta) == (action == ACTION_MOVE)
    assert any("늦게 온 정보 파일" in r["message"] for r in db.recent_logs())


def test_a_late_sidecar_never_moves_a_photo_to_another_patient(lib):
    s, db, tmp = lib
    drop, folder = inbox(tmp)
    imp = Importer(db, s)
    r = imp.import_file(photo(drop / "80008_정해진_20260310_OD.jpg", 9), folder, wait=False)
    side = sidecar(drop / "80008_정해진_20260310_OD.json", PatientID="99999", ExamDate="2025-01-01")
    res = imp.apply_sidecar(side, folder)
    assert res.status == "skipped" and who(db, r.image_id) == "80008"
    assert db.get_image(r.image_id)["exam_date"] == "2026-03-10" and db.find_patient("99999") is None
    assert any("바꾸지 않음" in row["message"] and row["level"] == "warn" for row in db.recent_logs())


def test_a_sidecar_is_not_given_to_an_older_photo_of_that_name(lib):
    """Long after: another delivery that reuses the name — the sidecar waits for its own photo."""
    s, db, tmp = lib
    drop, folder = inbox(tmp)
    imp = Importer(db, s)
    r = imp.import_file(photo(drop / "IMG_0009.jpg", 10), folder, wait=False)
    side = sidecar(drop / "IMG_0009.json", PatientID="90009")
    assert imp.apply_sidecar(side, folder, noticed=time.time() + LATE_SIDECAR_SECONDS + 60) is None
    assert who(db, r.image_id) is None and side.exists()
    # its own photo, there before the sidecar is looked at: the photo reads it, not the older one
    photo(drop / "IMG_0009.jpg", 11)
    assert imp.apply_sidecar(side, folder) is None and who(db, r.image_id) is None
    r2 = imp.import_file(drop / "IMG_0009.jpg", folder, wait=False)
    assert who(db, r2.image_id) == "90009" and who(db, r.image_id) is None and not side.exists()


def test_a_sidecar_read_with_its_photo_is_not_applied_again(lib):
    s, db, tmp = lib
    drop, folder = inbox(tmp, ACTION_COPY)
    imp = Importer(db, s)
    side = sidecar(drop / "IMG_0010.json", PatientID="10010")
    r = imp.import_file(photo(drop / "IMG_0010.jpg", 12), folder, wait=False)
    res = imp.apply_sidecar(side, folder, noticed=time.time() - 30)     # noticed before the photo came in
    assert res is None and who(db, r.image_id) == "10010"


def test_the_watcher_gives_a_late_sidecar_to_its_photo(tmp_path):
    drop = tmp_path / "inbox"
    drop.mkdir()
    s = Settings(library_dir=str(tmp_path / "lib"), stable_seconds=0.2, rescan_seconds=0,
                 watch_folders=[WatchFolder(path=str(drop), action=ACTION_MOVE)])
    db = Database(tmp_path / "lib" / "fundus.db")
    results = []
    svc = ImportService(db, s, on_result=results.append)
    try:
        assert svc.start_watching() == []
        time.sleep(0.6)
        photo(drop / "IMG_0011.jpg", 13)
        deadline = time.time() + 20
        while not any(r.status == "imported" for r in results) and time.time() < deadline:
            time.sleep(0.05)
        image_id = next(r.image_id for r in results if r.status == "imported")
        assert who(db, image_id) is None
        sidecar(drop / "IMG_0011.json", PatientID="11011", PatientName="늦게옴")
        while not any(r.status == "assigned" for r in results) and time.time() < deadline:
            time.sleep(0.05)
        assert who(db, image_id) == "11011" and list(drop.iterdir()) == []
    finally:
        svc.shutdown()
        db.close()


def test_sidecars_there_before_the_first_scan_are_not_late_ones(lib):
    s, db, tmp = lib
    drop, folder = inbox(tmp, ACTION_COPY)
    imp = Importer(db, s)
    r = imp.import_file(photo(drop / "IMG_0012.jpg", 14), folder, wait=False)
    sidecar(drop / "IMG_0012.json", PatientID="12012")
    s.watch_folders = [folder]
    svc = ImportService(db, s)
    try:
        svc.scan_folder(folder, full=True)
        assert svc._sidecar_due == {}
        sidecar(drop / "IMG_0012.json", PatientID="12012", PatientName="바뀜")
        os.utime(drop / "IMG_0012.json", (time.time() + 5, time.time() + 5))
        svc.scan_folder(folder, full=True)
        assert list(svc._sidecar_due) == [os.path.normpath(str(drop / "IMG_0012.json"))]
    finally:
        svc.shutdown()
    assert who(db, r.image_id) is None


# -- 2. spellings ---------------------------------------------------------------------
@pytest.mark.parametrize("raw,expected", [
    ("03/10/2026", None), ("10/03/2026", None), ("03-10-2026", None),     # day / month cannot be told apart
    ("25/03/2026", "2026-03-25"), ("03/25/2026", "2026-03-25"), ("03/03/2026", "2026-03-03"),
    ("05.03.2024", "2024-03-05"), ("25/03/2026 10:00", "2026-03-25"),
])
def test_a_date_is_not_guessed_when_day_and_month_cannot_be_told_apart(raw, expected):
    assert norm_date(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("오른눈", "OD"), ("왼눈", "OS"), ("Rt.", "OD"), ("R(우)", "OD"), ("OD(우안)", "OD"), ("Right eye", "OD"),
    ("오른쪽 눈", "OD"), ("L / 좌안", "OS"), ("R/L", None), ("OD 12345", None), ("우안 사진", None),
])
def test_eye_spellings(raw, expected):
    assert norm_eye(raw) == expected


def test_sex_spellings():
    assert norm_sex("여(F)") == "F" and norm_sex("M (남)") == "M" and norm_sex("1") is None
    m = ExtractedMeta()
    parse_key_values("PatientID=1; Sex=2", m, "t")                     # a number under a sex key: ISO 5218
    assert m.sex == "F"


@pytest.mark.parametrize("key,value,field,expected", [
    ("ExamDateTime", "2026-03-10 10:15:30", "exam_date", "2026-03-10"),
    ("AcquisitionDateTime", "20260310101530.125+0900", "exam_time", "10:15:30"),
    ("촬영일시", "2026-03-10 10:15", "exam_date", "2026-03-10"),
    ("검사일시", "2026.03.10", "exam_date", "2026-03-10"),
    ("StudyDateTime", "2026-03-10T10:15:30", "exam_time", "10:15:30"),
    ("EyeSide", "OS", "laterality", "OS"), ("안구", "우안", "laterality", "OD"),
    ("RegNo", "A-77", "patient_id", "A-77"), ("환자등록번호", "77", "patient_id", "77"),
])
def test_key_spellings_in_a_sidecar(tmp_path, key, value, field, expected):
    p = photo(tmp_path / "IMG_0001.jpg")
    sidecar(tmp_path / "IMG_0001.json", **{key: value})
    meta, _ = extract_metadata(p, watch_root=tmp_path)
    assert getattr(meta, field) == expected and meta.sources[field].startswith("sidecar")


def test_a_bare_date_key_does_not_win_over_the_exam_date(tmp_path):
    p = photo(tmp_path / "IMG_0001.jpg")
    sidecar(tmp_path / "IMG_0001.json", Date="2026-12-01", ExamDate="2026-03-10")   # export day first
    meta, _ = extract_metadata(p, watch_root=tmp_path)
    assert meta.exam_date == "2026-03-10"
    m = ExtractedMeta()
    parse_key_values("Date: 2026-12-01\n촬영일: 2026-03-10", m, "t")
    assert m.exam_date == "2026-03-10"


def test_an_unread_exam_date_is_said_in_the_log(lib):
    s, db, tmp = lib
    drop, folder = inbox(tmp)
    sidecar(drop / "IMG_0013.json", PatientID="13013", ExamDate="03/10/2026")
    r = Importer(db, s).import_file(photo(drop / "IMG_0013.jpg", 15), folder, wait=False)
    row = db.get_image(r.image_id)
    assert json.loads(row["meta_json"])["sources"]["exam_date"] == "file-time"
    assert any("03/10/2026" in r["message"] and r["level"] == "warn" for r in db.recent_logs())


# -- 설정 → 파일명 · 정보 파일: the clinic's own key names, the day and month of 03/10/2026 ----------
def test_custom_key_lines():
    from fundusview.extract.normalize import parse_custom_keys

    keys, bad = parse_custom_keys(["PtNo = 환자 ID", "Shot_Date: 검사일", "# 메모", "", "촬영 눈 → 눈",
                                   "Date = 무시", "Foo = 키", "아무 말"])
    assert keys == {"ptno": "patient_id", "shotdate": "exam_date", "촬영눈": "laterality", "date": ""}
    assert bad == ["Foo = 키", "아무 말"]


def test_the_clinics_own_keys_are_read(lib):
    s, db, tmp = lib
    s.custom_sidecar_keys = ["PtNo = 환자 ID", "PtName = 이름", "ShotDate = 검사일", "Date = 무시", "WhichEye = 눈"]
    drop, folder = inbox(tmp, ACTION_COPY)
    sidecar(drop / "IMG_0020.json", PtNo="20020", PtName="키설정", Date="2026-12-01", ShotDate="2026-03-10",
            WhichEye="좌안")
    r = Importer(db, s).import_file(photo(drop / "IMG_0020.jpg", 20), folder, wait=False)
    row = db.get_image(r.image_id)
    assert who(db, r.image_id) == "20020" and db.find_patient("20020")["name"] == "키설정"
    assert (row["exam_date"], row["laterality"]) == ("2026-03-10", "OS")
    # without them: 미분류, and the export's own Date taken for the exam date
    s.custom_sidecar_keys = []
    sidecar(drop / "IMG_0021.json", PtNo="20021", Date="2026-12-01")
    r2 = Importer(db, s).import_file(photo(drop / "IMG_0021.jpg", 21), folder, wait=False)
    assert who(db, r2.image_id) is None and db.get_image(r2.image_id)["exam_date"] == "2026-12-01"


@pytest.mark.parametrize("order,expected", [("dmy", "2026-10-03"), ("mdy", "2026-03-10"), ("auto", None)])
def test_the_day_and_month_order_the_clinic_set(lib, order, expected):
    s, db, tmp = lib
    s.date_order = order
    drop, folder = inbox(tmp, ACTION_COPY)
    sidecar(drop / "IMG_0022.json", PatientID="22022", ExamDate="03/10/2026", BirthDate="05/01/1960")
    r = Importer(db, s).import_file(photo(drop / "IMG_0022.jpg", 22), folder, wait=False)
    row = db.get_image(r.image_id)
    source = json.loads(row["meta_json"])["sources"]["exam_date"]
    if expected is None:
        assert source == "file-time" and db.find_patient("22022")["birth_date"] is None
    else:
        assert row["exam_date"] == expected and source == "sidecar.json"
        assert db.find_patient("22022")["birth_date"] == ("1960-01-05" if order == "dmy" else "1960-05-01")
    # unambiguous dates are read the same whatever was set; dots are day first unless 월/일/연 was set
    assert norm_date("25/03/2026", order=order) == "2026-03-25" == norm_date("03/25/2026", order=order)
    assert norm_date("05.03.2024", order=order) == ("2024-05-03" if order == "mdy" else "2024-03-05")


def test_the_settings_are_kept(tmp_path):
    s = Settings(custom_sidecar_keys=["PtNo = 환자 ID"], date_order="mdy")
    s.save(tmp_path / "settings.json")
    back = Settings.load(tmp_path / "settings.json")
    assert back.custom_sidecar_keys == ["PtNo = 환자 ID"] and back.date_order == "mdy"
    (tmp_path / "old.json").write_text(json.dumps({"stable_seconds": 2}), encoding="utf-8")
    old = Settings.load(tmp_path / "old.json")              # a settings file from before: as at first
    assert old.custom_sidecar_keys == [] and old.date_order == "auto"


def test_the_settings_tab_tries_and_saves_them():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from fundusview.ui.dialogs import SettingsDialog

    QApplication.instance() or QApplication([])
    s = Settings(custom_sidecar_keys=["Foo = 키"])
    dlg = SettingsDialog(s)
    try:
        assert "알 수 없는 줄" in dlg.test_sidecar_out.text() and "Foo = 키" in dlg.test_sidecar_out.text()
        dlg.sidecar_keys.setPlainText("PtNo = 환자 ID\nShotDate = 검사일")
        dlg.test_sidecar.setText("PtNo=12345; ShotDate=03/10/2026; Eye=R")
        out = dlg.test_sidecar_out.text()
        assert "12345" in out and "읽지 못한 검사일" in out and "03/10/2026" in out and "알 수 없는 줄" not in out
        dlg.date_order.setCurrentIndex(dlg.date_order.findData("mdy"))
        out = dlg.test_sidecar_out.text()
        assert "2026-03-10" in out and "읽지 못한" not in out
        from fundusview.extract.normalize import norm_date as current
        assert current("03/10/2026") is None                # only tried: nothing changes until 확인
        dlg.apply()
        assert s.custom_sidecar_keys == ["PtNo = 환자 ID", "ShotDate = 검사일"] and s.date_order == "mdy"
    finally:
        dlg.deleteLater()
